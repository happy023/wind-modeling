"""文档访问统计，独立存储，避免占用任务数据库写锁。"""
import hmac
import logging
import secrets
import sqlite3
from contextlib import closing
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from ipaddress import ip_address
from pathlib import Path
from threading import Lock

_SCHEMA = Lock()

from sqlalchemy import func, select

from ..db.models import JobRow, UserRow

ZONE = timezone(timedelta(hours=8))
log = logging.getLogger(__name__)


@lru_cache(maxsize=1)
def locator():
    try:
        import geoip2fast
        path = Path(geoip2fast.__file__).with_name("geoip2fast.dat.gz")
        return geoip2fast.GeoIP2Fast(geoip2fast_data_file=str(path))
    except Exception:
        log.exception("地区库加载失败")
        return None


def region(ip):
    try:
        if ip_address(ip).is_global and (geo := locator()):
            code = geo.lookup(ip).country_code
            if len(code) == 2 and code.isalpha():
                return code.upper()
    except ValueError:
        pass
    return "unknown"


def connect(directory):
    path = directory / "visits.sqlite3"
    if not path.exists():
        path.touch(mode=0o600, exist_ok=True)
    db = sqlite3.connect(path, timeout=2)
    db.execute("""CREATE TABLE IF NOT EXISTS visits(
        day TEXT, visitor BLOB, region TEXT, pv INTEGER, PRIMARY KEY(day,visitor))""")
    db.execute("CREATE TABLE IF NOT EXISTS seed(id INTEGER PRIMARY KEY, key BLOB)")
    with _SCHEMA:
        if "ip" not in {row[1] for row in db.execute("PRAGMA table_info(visits)")}:
            db.execute("ALTER TABLE visits ADD COLUMN ip TEXT")
    return db


def record(directory, ip):
    try:
        today = datetime.now(ZONE).date()
        country = region(ip)
        with closing(connect(directory)) as db, db:
            db.execute("INSERT OR IGNORE INTO seed VALUES(1,?)", (secrets.token_bytes(32),))
            key = db.execute("SELECT key FROM seed").fetchone()[0]
            visitor = hmac.digest(key, ip.encode(), "sha256")[:16]
            try:
                address = str(ip_address(ip))
            except ValueError:
                address = None
            db.execute("""INSERT INTO visits(day,visitor,region,pv,ip) VALUES(?,?,?,1,?)
                ON CONFLICT(day,visitor) DO UPDATE SET pv=pv+1, ip=excluded.ip""",
                       (today.isoformat(), visitor, country, address))
    except Exception:
        log.exception("访问统计写入失败")


def report(ctx, days):
    today = datetime.now(ZONE).date()
    start = today - timedelta(days=days - 1) if days else today.replace(year=1970, month=1, day=1)
    since = datetime.combine(start, datetime.min.time(), tzinfo=ZONE)
    with closing(connect(ctx.settings.data_dir)) as db:
        args = (start.isoformat(),)
        totals = "sum(pv), count(distinct visitor) FROM visits WHERE day >= ?"
        pv, uv = db.execute("SELECT " + totals, args).fetchone()
        daily = {d: (p, u) for d, p, u in db.execute("SELECT day," + totals + " GROUP BY day", args)}
        countries = db.execute("SELECT region," + totals + " GROUP BY region ORDER BY 3 DESC", args).fetchall()
    with ctx.db.read_session() as session:
        users = session.scalar(select(func.count()).select_from(UserRow))
        new = session.scalar(select(func.count()).select_from(UserRow).where(UserRow.created_at >= since))

        def counts(column):
            return session.execute(select(column, func.count()).where(
                JobRow.created_at >= since).group_by(column)).all()

        states = dict(counts(JobRow.status))
        versions = [[v or "—", n] for v, n in counts(JobRow.requested_version)]
    trend = []
    if not days:
        start = datetime.fromisoformat(min(daily, default=today.isoformat())).date()
        days = (today - start).days + 1
    for i in range(days):
        day = (start + timedelta(days=i)).isoformat()
        trend.append([day, *daily.get(day, (0, 0))])
    return dict(pv=pv or 0, uv=uv, trend=trend, regions=countries, users=users,
                new=new, states=states, versions=versions, geo=locator() is not None)


def addresses(directory, days, page):
    start = (datetime.now(ZONE).date() - timedelta(days=days - 1)).isoformat() if days else ""
    with closing(connect(directory)) as db:
        rows = db.execute("""SELECT ip, region, sum(pv), count(*), max(day)
            FROM visits WHERE day >= ? AND ip IS NOT NULL GROUP BY ip
            ORDER BY max(day) DESC, sum(pv) DESC, ip LIMIT 21 OFFSET ?""",
                          (start, (page - 1) * 20)).fetchall()
    return {"rows": rows[:20], "more": len(rows) > 20}
