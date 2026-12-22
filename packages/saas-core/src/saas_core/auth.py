"""Accounts and sessions via fastapi-users.

* Passwords: Argon2 (fastapi-users default), policy enforced in `validate_password`.
* Sessions: an opaque token in an HttpOnly, SameSite=Lax cookie, backed by the
  `access_tokens` table, so logout and password reset revoke it server-side.
* Login requires a verified e-mail address.
* Verification and reset tokens are signed, short-lived JWTs issued by the library.
"""

from __future__ import annotations

import contextlib
import uuid
from typing import Any

from fastapi import Depends, Request
from fastapi_users import BaseUserManager, FastAPIUsers, InvalidPasswordException, UUIDIDMixin, schemas
from fastapi_users.authentication import AuthenticationBackend, CookieTransport
from fastapi_users.authentication.strategy.db import DatabaseStrategy
from fastapi_users_db_sqlalchemy import SQLAlchemyUserDatabase
from fastapi_users_db_sqlalchemy.access_token import SQLAlchemyAccessTokenDatabase
from pydantic import Field
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession

from saas_core.audit import audit, request_ip
from saas_core.db import Database
from saas_core.emailer import EmailDeliveryError, Emailer
from saas_core.models import AccessToken, User
from saas_core.ratelimit import RateLimiter
from saas_core.settings import CoreSettings

SESSION_COOKIE = "session"
MIN_PASSWORD = 12
MAX_PASSWORD = 128


class UserRead(schemas.BaseUser[uuid.UUID]):
    full_name: str = ""


class UserCreate(schemas.BaseUserCreate):
    full_name: str = Field(default="", max_length=200)


class UserUpdate(schemas.BaseUserUpdate):
    full_name: str | None = Field(default=None, max_length=200)


class Auth:
    """Wires fastapi-users to the core database, e-mailer, audit log and limiter."""

    def __init__(self, settings: CoreSettings, db: Database, emailer: Emailer, limiter: RateLimiter) -> None:
        self.settings = settings
        self.db = db
        self.emailer = emailer
        self.limiter = limiter
        core = self

        class UserManager(UUIDIDMixin, BaseUserManager[User, uuid.UUID]):
            reset_password_token_secret = settings.secret_key
            verification_token_secret = settings.secret_key
            reset_password_token_lifetime_seconds = 3600
            verification_token_lifetime_seconds = 24 * 3600

            @property
            def session(self) -> AsyncSession:
                return self.user_db.session  # type: ignore[attr-defined]

            async def validate_password(self, password: str, user: Any) -> None:
                if len(password) < MIN_PASSWORD:
                    raise InvalidPasswordException(reason=f"Password must be at least {MIN_PASSWORD} characters.")
                if len(password) > MAX_PASSWORD:
                    raise InvalidPasswordException(reason=f"Password must be at most {MAX_PASSWORD} characters.")
                email = getattr(user, "email", "") or ""
                local = email.split("@")[0].lower()
                if len(local) >= 4 and local in password.lower():
                    raise InvalidPasswordException(reason="Password must not contain your e-mail address.")

            async def authenticate(self, credentials):  # type: ignore[override]
                email = (credentials.username or "").strip().lower()
                if core.limiter.hit(f"login-email:{email}", 10, 900):
                    return None  # per-account throttle; reported as bad credentials to avoid enumeration
                user = await super().authenticate(credentials)
                if user is None:
                    audit(self.session, "auth.login_failed", details={"email": email})
                    await self.session.commit()
                return user

            async def on_after_register(self, user: User, request: Request | None = None) -> None:
                audit(self.session, "auth.registered", user_id=user.id, ip=request_ip(request))
                await self.session.commit()
                # Only the sign-up response may say that the mail failed: the person is typing their own address.
                # The resend endpoint must answer identically for known and unknown addresses (no enumeration).
                self._report_mail_failure = True
                await self.request_verify(user, request)

            async def on_after_request_verify(self, user: User, token: str, request: Request | None = None) -> None:
                link = f"{settings.app_base_url}/verify?token={token}"
                try:
                    await core.emailer.send(
                        user.email,
                        "Confirm your e-mail address",
                        f"Confirm your e-mail address to activate your account:\n\n{link}\n\n"
                        "The link expires in 24 hours. If you did not sign up, ignore this message.",
                    )
                except EmailDeliveryError:
                    # The account exists and can ask for a new link, so this is not a server error.
                    if getattr(self, "_report_mail_failure", False) and request is not None:
                        request.state.email_delivery_failed = True

            async def on_after_verify(self, user: User, request: Request | None = None) -> None:
                audit(self.session, "auth.verified", user_id=user.id, ip=request_ip(request))
                await self.session.commit()

            async def on_after_login(self, user: User, request: Request | None = None, response=None) -> None:
                audit(self.session, "auth.login", user_id=user.id, ip=request_ip(request))
                await self.session.commit()

            async def on_after_forgot_password(self, user: User, token: str, request: Request | None = None) -> None:
                link = f"{settings.app_base_url}/reset-password?token={token}"
                audit(self.session, "auth.password_reset_requested", user_id=user.id, ip=request_ip(request))
                await self.session.commit()
                # If mail is down, answer exactly as when the address is unknown: a failure here must not reveal that
                # the account exists. The emailer has already logged the failure for operators.
                with contextlib.suppress(EmailDeliveryError):
                    await core.emailer.send(
                        user.email,
                        "Reset your password",
                        f"Use this link to choose a new password:\n\n{link}\n\n"
                        "The link expires in 1 hour. If you did not ask for this, ignore this message.",
                    )

            async def on_after_reset_password(self, user: User, request: Request | None = None) -> None:
                # Revoke every existing session after a password reset.
                await self.session.execute(delete(AccessToken).where(AccessToken.user_id == user.id))
                audit(self.session, "auth.password_reset", user_id=user.id, ip=request_ip(request))
                await self.session.commit()

        self.UserManager = UserManager

        async def get_user_db(session: AsyncSession = Depends(db.session)):
            yield SQLAlchemyUserDatabase(session, User)

        async def get_access_token_db(session: AsyncSession = Depends(db.session)):
            yield SQLAlchemyAccessTokenDatabase(session, AccessToken)

        async def get_user_manager(user_db=Depends(get_user_db)):
            yield UserManager(user_db)

        def get_strategy(access_token_db=Depends(get_access_token_db)) -> DatabaseStrategy:
            return DatabaseStrategy(access_token_db, lifetime_seconds=settings.session_lifetime_seconds)

        transport = CookieTransport(
            cookie_name=SESSION_COOKIE,
            cookie_max_age=settings.session_lifetime_seconds,
            cookie_secure=settings.cookie_secure,
            cookie_httponly=True,
            cookie_samesite="lax",
        )
        self.backend = AuthenticationBackend(name="session", transport=transport, get_strategy=get_strategy)
        self.users = FastAPIUsers[User, uuid.UUID](get_user_manager, [self.backend])
        self.get_user_manager = get_user_manager
        self.current_user = self.users.current_user(active=True, verified=True)
        self.optional_user = self.users.current_user(active=True, verified=True, optional=True)

    def routers(self):
        u = self.users
        return [
            (u.get_auth_router(self.backend, requires_verification=True), "/api/auth"),
            (u.get_register_router(UserRead, UserCreate), "/api/auth"),
            (u.get_verify_router(UserRead), "/api/auth"),
            (u.get_reset_password_router(), "/api/auth"),
            (u.get_users_router(UserRead, UserUpdate, requires_verification=True), "/api/users"),
        ]
