"""在路由解析上传表单前限制请求频率、请求大小，并记录审计摘要。"""
from hashlib import sha256

from starlette.requests import Request
from starlette.responses import JSONResponse

from ..services.admission import audit
from ..services.rate_limit import RateLimiter


class Ingress:
    def __init__(self, app, policy):
        self.app = app
        self.policy = policy
        self.limiter = RateLimiter(policy.api_minute, 60)
        self.submissions = RateLimiter(policy.ip_minute, 60) if policy.ip_minute else None
        self.max_bytes = policy.request_kib * 1024

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        request = Request(scope)
        path = scope["path"].removeprefix(scope.get("root_path", ""))
        if not path.startswith("/api/"):
            return await self.app(scope, receive, send)
        ip = request.client.host if request.client else "unknown"

        async def report(message):
            if message["type"] == "http.response.start":
                status = message["status"]
                if status >= 400 or scope["method"] not in ("GET", "HEAD"):
                    route = getattr(scope.get("route"), "path", "unmatched")
                    audit.info("method=%s route=%s status=%d client=%s", scope["method"],
                               route, status, sha256(ip.encode()).hexdigest()[:16])
            await send(message)

        ctx = getattr(scope["app"].state, "ctx", None) if scope.get("app") else None
        policy = ctx.settings.security if ctx else self.policy
        if policy is not self.policy:
            if policy.api_minute != self.policy.api_minute:
                self.limiter = RateLimiter(policy.api_minute, 60)
            if policy.ip_minute != self.policy.ip_minute:
                self.submissions = RateLimiter(policy.ip_minute, 60) if policy.ip_minute else None
            self.max_bytes = policy.request_kib * 1024
            self.policy = policy
        if not self.limiter.allow(ip):
            return await JSONResponse({"detail": "请求过于频繁", "code": "api_rate"},
                                      429)(scope, receive, report)
        path = path.rstrip("/")
        if (scope["method"] == "POST" and self.submissions
                and (path == "/api/v1/jobs" or (path.startswith("/api/v1/jobs/") and path.endswith("/retry")))
                and not self.submissions.allow(ip)):
            return await JSONResponse({"detail": "提交过于频繁", "code": "submit_rate"},
                                      429)(scope, receive, report)
        if scope["method"] == "POST" and path == "/api/v1/jobs":
            length = request.headers.get("content-length", "")
            if not length.isdecimal() or len(length) > 18 or "transfer-encoding" in request.headers:
                return await JSONResponse({"detail": "需要明确的上传长度", "code": "length_required"},
                                          411)(scope, receive, report)
            if int(length) > self.max_bytes:
                return await JSONResponse({"detail": "上传请求过大", "code": "body_limit"},
                                          413)(scope, receive, report)
        await self.app(scope, receive, report)
