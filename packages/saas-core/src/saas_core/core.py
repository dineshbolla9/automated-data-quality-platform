"""The `Core` object wires settings, database, auth, RBAC and middleware into a FastAPI app."""

from __future__ import annotations

import hashlib
import hmac
import logging
import uuid
from collections.abc import Awaitable, Callable
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Path, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import JSONResponse

from saas_core.auth import SESSION_COOKIE, Auth
from saas_core.db import Database
from saas_core.emailer import Emailer, SmtpEmailer
from saas_core.models import ApiKey, Membership, Role, User
from saas_core.ratelimit import RateLimiter, client_ip, too_many
from saas_core.rbac import OrgContext
from saas_core.settings import CoreSettings

log = logging.getLogger(__name__)

API_KEY_HEADER = "x-api-key"
CSRF_HEADER = "x-csrf-protection"
API_KEY_PREFIX = "sk"
UNSAFE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}
RATE_LIMITED_AUTH_PATHS = {
    "/api/auth/login",
    "/api/auth/register",
    "/api/auth/forgot-password",
    "/api/auth/reset-password",
    "/api/auth/request-verify-token",
    "/api/auth/verify",
}

OrgDeletionHook = Callable[[AsyncSession, uuid.UUID], Awaitable[None]]


def hash_secret(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def not_found() -> HTTPException:
    return HTTPException(status_code=404, detail="Not found")


class Core:
    def __init__(self, settings: CoreSettings, emailer: Emailer | None = None) -> None:
        self.settings = settings
        self.db = Database(settings.database_url)
        self.emailer = emailer or SmtpEmailer(settings)
        self.limiter = RateLimiter()
        self.auth = Auth(settings, self.db, self.emailer, self.limiter)
        self.org_deletion_hooks: list[OrgDeletionHook] = []

    # ---- dependencies -------------------------------------------------------------------------

    async def _resolve_api_key(self, session: AsyncSession, raw: str) -> ApiKey | None:
        parts = raw.split("_", 2)
        if len(parts) != 3 or parts[0] != API_KEY_PREFIX:
            return None
        key = (await session.execute(select(ApiKey).where(ApiKey.prefix == parts[1], ApiKey.revoked_at.is_(None)))).scalar_one_or_none()
        if key is None or not hmac.compare_digest(key.key_hash, hash_secret(raw)):
            return None
        now = datetime.now(UTC)
        if key.last_used_at is None or now - key.last_used_at > timedelta(minutes=1):
            key.last_used_at = now
            await session.commit()
        return key

    def org_context(self, permission: str):
        """Dependency: authenticate (session cookie or API key), check membership and permission."""
        core = self

        async def dependency(
            request: Request,
            org_id: uuid.UUID = Path(...),
            user: User | None = Depends(core.auth.optional_user),
            session: AsyncSession = Depends(core.db.session),
        ) -> OrgContext:
            raw_key = request.headers.get(API_KEY_HEADER)
            if raw_key:
                key = await core._resolve_api_key(session, raw_key)
                if key is None:
                    raise HTTPException(status_code=401, detail="Invalid API key")
                if key.org_id != org_id:
                    raise not_found()
                ctx = OrgContext(org_id=org_id, role=Role(key.role), api_key=key)
                principal = f"key:{key.id}"
            elif user is not None:
                membership = (
                    await session.execute(select(Membership).where(Membership.org_id == org_id, Membership.user_id == user.id))
                ).scalar_one_or_none()
                if membership is None:
                    raise not_found()
                ctx = OrgContext(org_id=org_id, role=Role(membership.role), user=user)
                principal = f"user:{user.id}"
            else:
                raise HTTPException(status_code=401, detail="Not authenticated")

            wait = core.limiter.hit(f"api:{principal}", core.settings.api_rate_limit, core.settings.rate_limit_window_seconds)
            if wait:
                raise HTTPException(status_code=429, detail="Too many requests", headers={"Retry-After": "60"})
            if not ctx.can(permission):
                raise HTTPException(status_code=403, detail="Your role does not allow this action")
            return ctx

        return dependency

    # ---- app factory ---------------------------------------------------------------------------

    def create_app(self, title: str, routers: list[APIRouter], version: str = "0.1.0") -> FastAPI:
        from saas_core.orgs import build_router as build_org_router

        @asynccontextmanager
        async def lifespan(_app: FastAPI):
            yield
            await self.db.dispose()

        app = FastAPI(
            title=title,
            version=version,
            lifespan=lifespan,
            docs_url="/api/docs" if self.settings.environment != "production" else None,
            redoc_url=None,
            openapi_url="/api/openapi.json" if self.settings.environment != "production" else None,
        )
        app.add_middleware(SecurityMiddleware, core=self)
        for router, prefix in self.auth.routers():
            app.include_router(router, prefix=prefix, tags=["auth"])
        app.include_router(build_org_router(self))
        for router in routers:
            app.include_router(router)

        @app.get("/api/health", tags=["meta"])
        async def health() -> dict:
            return {"status": "ok"}

        return app


class SecurityMiddleware(BaseHTTPMiddleware):
    """Auth-endpoint rate limiting, CSRF defence for cookie sessions, security headers."""

    def __init__(self, app, core: Core) -> None:
        super().__init__(app)
        self.core = core

    async def dispatch(self, request: Request, call_next):
        s = self.core.settings
        path = request.url.path
        if request.method == "POST" and path in RATE_LIMITED_AUTH_PATHS:
            ip = client_ip(request, s.trusted_proxy)
            wait = self.core.limiter.hit(f"auth:{ip}", s.auth_rate_limit, s.rate_limit_window_seconds)
            if wait:
                return too_many(wait)

        # Cookie-authenticated state changes must carry a custom header. Browsers cannot send a
        # custom header cross-site without a CORS preflight, which this API never grants.
        if (
            request.method in UNSAFE_METHODS
            and SESSION_COOKIE in request.cookies
            and API_KEY_HEADER not in request.headers
            and request.headers.get(CSRF_HEADER) != "1"
        ):
            return JSONResponse({"detail": "Missing CSRF protection header"}, status_code=403)

        response = await call_next(request)
        if getattr(request.state, "email_delivery_failed", False):
            response.headers["X-Email-Delivery"] = "failed"
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        if not path.startswith("/api/docs"):
            # The API returns JSON and file downloads, never pages: nothing may load or frame from it. The
            # interactive docs (development only) load Swagger UI from a CDN, so they are the one exemption.
            response.headers.setdefault("Content-Security-Policy", "default-src 'none'; frame-ancestors 'none'")
        if path.startswith("/api/") and not path.startswith("/api/docs"):
            response.headers.setdefault("Cache-Control", "no-store")
        if s.cookie_secure:
            response.headers.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
        return response
