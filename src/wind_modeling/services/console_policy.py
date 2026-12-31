"""单进程管理策略。只持久化相对部署配置的差异。"""
import hashlib
import json
from threading import RLock

from pydantic import ValidationError

from ..db.repositories.site_settings import SiteSettingsRepository
from ..guard_settings import Security
from .admission import audit
from .rate_limit import RateLimiter

KEY = "security.overrides"
LOCK = RLock()
ROLES = ("guest", "user", "admin")


def fields(policy):
    result = {}
    for key, value in policy.model_dump().items():
        if key in ROLES:
            result.update({f"{key}.{k}": v for k, v in value.items()})
        elif type(value) is int:
            result[key] = value
    return result


def merged(base, changes):
    data = base.model_dump()
    allowed = fields(base)
    for key, value in changes.items():
        if key not in allowed or type(value) is not int or not 0 <= value <= (36500 if key == "audit_days" else 10_000_000):
            raise ValueError(f"无效参数 {key}")
        role, _, name = key.partition(".")
        if name:
            data[role][name] = value
        else:
            data[key] = value
    try:
        return Security.model_validate(data)
    except ValidationError as exc:
        error = exc.errors()[0]
        raise ValueError(".".join(error["loc"]) + " " + error["msg"]) from exc


def initialize(ctx):
    ctx.security_base = ctx.settings.security
    with ctx.db.read_session() as session:
        raw = SiteSettingsRepository().get_many(session, [KEY]).get(KEY, "{}")
    if raw != "{}":
        apply(ctx, merged(ctx.security_base, json.loads(raw)))


def apply(ctx, policy):
    old = ctx.settings.security
    ctx.settings.security = policy
    for action in ("login", "register"):
        def pair(p):
            return getattr(p, action + "_attempts"), getattr(p, action + "_seconds")
        if pair(old) != pair(policy):
            setattr(ctx, action + "_limiter", RateLimiter(*pair(policy)))
    if ctx.backends.get("local"):
        ctx.backends["local"].set_policy(policy)


def snapshot(ctx):
    with LOCK:
        base = fields(ctx.security_base)
        current = fields(ctx.settings.security)
        revision = hashlib.sha256(json.dumps([base, current], sort_keys=True).encode()).hexdigest()
        return dict(base=base, values=current, revision=revision)


def save(ctx, actor, revision, changes):
    with LOCK:
        state = snapshot(ctx)
        if revision != state["revision"]:
            raise ValueError("配置已更新，请重新加载")
        policy = merged(ctx.settings.security, changes)
        delta = {k: v for k, v in fields(policy).items() if state["base"][k] != v}
        with ctx.db.write_session() as session:
            SiteSettingsRepository().set_many(session, {KEY: json.dumps(delta)})
        apply(ctx, policy)
        audit.info("security updated by=%s changes=%s", actor.user_id, changes)
        return snapshot(ctx)
