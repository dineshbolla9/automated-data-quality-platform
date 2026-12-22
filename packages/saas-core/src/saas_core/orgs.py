"""Organisation, membership, invitation, API key, audit and account-deletion endpoints."""

from __future__ import annotations

import secrets
import uuid
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi_users.password import PasswordHelper
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from saas_core.audit import audit, request_ip
from saas_core.emailer import EmailDeliveryError
from saas_core.models import ApiKey, AuditEvent, Invitation, Membership, Organization, Role, User
from saas_core.rbac import API_KEY_ROLES, OrgContext, can_assign

if TYPE_CHECKING:
    from saas_core.core import Core

INVITATION_DAYS = 7


class OrgIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)


class OrgOut(BaseModel):
    id: uuid.UUID
    name: str
    plan: str
    role: Role
    created_at: datetime


class MemberOut(BaseModel):
    user_id: uuid.UUID
    email: str
    full_name: str
    role: Role
    joined_at: datetime


class RoleIn(BaseModel):
    role: Role


class InviteIn(BaseModel):
    email: EmailStr
    role: Role = Role.VIEWER


class InviteOut(BaseModel):
    id: uuid.UUID
    email: str
    role: Role
    created_at: datetime
    expires_at: datetime
    accepted_at: datetime | None


class AcceptIn(BaseModel):
    token: str = Field(min_length=10, max_length=200)


class ApiKeyIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    role: Role = Role.VIEWER


class ApiKeyOut(BaseModel):
    id: uuid.UUID
    name: str
    prefix: str
    role: Role
    created_at: datetime
    last_used_at: datetime | None
    revoked_at: datetime | None


class ApiKeyCreated(ApiKeyOut):
    key: str


class AuditOut(BaseModel):
    id: int
    action: str
    actor_user_id: uuid.UUID | None
    actor_api_key_id: uuid.UUID | None
    target_type: str | None
    target_id: str | None
    ip: str | None
    details: dict
    created_at: datetime


class DeleteAccountIn(BaseModel):
    password: str = Field(min_length=1, max_length=128)


def build_router(core: Core) -> APIRouter:
    from saas_core.core import API_KEY_PREFIX, hash_secret, not_found

    r = APIRouter(prefix="/api", tags=["organisations"])
    session_dep = Depends(core.db.session)
    user_dep = Depends(core.auth.current_user)

    def _act(ctx: OrgContext) -> dict:
        return {"org_id": ctx.org_id, "user_id": ctx.user_id, "api_key_id": ctx.api_key_id}

    async def _org_out(session: AsyncSession, org_id: uuid.UUID, user_id: uuid.UUID) -> OrgOut:
        row = (
            await session.execute(
                select(Organization, Membership.role)
                .join(Membership, Membership.org_id == Organization.id)
                .where(Organization.id == org_id, Membership.user_id == user_id)
            )
        ).one()
        org, role = row
        return OrgOut(id=org.id, name=org.name, plan=org.plan, role=Role(role), created_at=org.created_at)

    async def _owner_count(session: AsyncSession, org_id: uuid.UUID) -> int:
        return (await session.execute(select(func.count()).where(Membership.org_id == org_id, Membership.role == Role.OWNER.value))).scalar_one()

    async def _delete_org(session: AsyncSession, org_id: uuid.UUID) -> None:
        for hook in core.org_deletion_hooks:
            await hook(session, org_id)
        await session.execute(delete(Organization).where(Organization.id == org_id))

    # ---- organisations --------------------------------------------------------------------------

    @r.post("/orgs", response_model=OrgOut, status_code=201)
    async def create_org(body: OrgIn, request: Request, user: User = user_dep, session: AsyncSession = session_dep):
        org = Organization(name=body.name.strip())
        session.add(org)
        await session.flush()
        session.add(Membership(org_id=org.id, user_id=user.id, role=Role.OWNER.value))
        audit(session, "org.created", org_id=org.id, user_id=user.id, target_type="org", target_id=org.id, ip=request_ip(request))
        await session.commit()
        return await _org_out(session, org.id, user.id)

    @r.get("/orgs", response_model=list[OrgOut])
    async def list_orgs(user: User = user_dep, session: AsyncSession = session_dep):
        rows = (
            await session.execute(
                select(Organization, Membership.role)
                .join(Membership, Membership.org_id == Organization.id)
                .where(Membership.user_id == user.id)
                .order_by(Organization.created_at)
            )
        ).all()
        return [OrgOut(id=o.id, name=o.name, plan=o.plan, role=Role(role), created_at=o.created_at) for o, role in rows]

    @r.get("/orgs/{org_id}", response_model=OrgOut)
    async def get_org(ctx: OrgContext = Depends(core.org_context("org:read")), session: AsyncSession = session_dep):
        org = await session.get(Organization, ctx.org_id)
        return OrgOut(id=org.id, name=org.name, plan=org.plan, role=ctx.role, created_at=org.created_at)

    @r.patch("/orgs/{org_id}", response_model=OrgOut)
    async def rename_org(
        body: OrgIn, request: Request, ctx: OrgContext = Depends(core.org_context("org:update")), session: AsyncSession = session_dep
    ):
        org = await session.get(Organization, ctx.org_id)
        old = org.name
        org.name = body.name.strip()
        audit(session, "org.renamed", **_act(ctx), target_type="org", target_id=org.id, details={"from": old, "to": org.name}, ip=request_ip(request))
        await session.commit()
        return OrgOut(id=org.id, name=org.name, plan=org.plan, role=ctx.role, created_at=org.created_at)

    @r.delete("/orgs/{org_id}", status_code=204)
    async def delete_org(request: Request, ctx: OrgContext = Depends(core.org_context("org:delete")), session: AsyncSession = session_dep):
        audit(session, "org.deleted", **_act(ctx), target_type="org", target_id=ctx.org_id, ip=request_ip(request))
        await _delete_org(session, ctx.org_id)
        await session.commit()
        return Response(status_code=204)

    # ---- members --------------------------------------------------------------------------------

    @r.get("/orgs/{org_id}/members", response_model=list[MemberOut])
    async def list_members(ctx: OrgContext = Depends(core.org_context("members:read")), session: AsyncSession = session_dep):
        rows = (
            await session.execute(
                select(Membership, User)
                .join(User, User.id == Membership.user_id)
                .where(Membership.org_id == ctx.org_id)
                .order_by(Membership.created_at)
            )
        ).all()
        return [MemberOut(user_id=u.id, email=u.email, full_name=u.full_name, role=Role(m.role), joined_at=m.created_at) for m, u in rows]

    async def _membership(session: AsyncSession, org_id: uuid.UUID, user_id: uuid.UUID) -> Membership:
        m = (await session.execute(select(Membership).where(Membership.org_id == org_id, Membership.user_id == user_id))).scalar_one_or_none()
        if m is None:
            raise not_found()
        return m

    @r.patch("/orgs/{org_id}/members/{user_id}", response_model=MemberOut)
    async def change_role(
        user_id: uuid.UUID,
        body: RoleIn,
        request: Request,
        ctx: OrgContext = Depends(core.org_context("members:manage")),
        session: AsyncSession = session_dep,
    ):
        m = await _membership(session, ctx.org_id, user_id)
        current = Role(m.role)
        if not can_assign(ctx.role, current, body.role):
            raise HTTPException(403, "Only an owner can grant or remove the owner role")
        if current == Role.OWNER and body.role != Role.OWNER and await _owner_count(session, ctx.org_id) <= 1:
            raise HTTPException(409, "An organisation must keep at least one owner")
        m.role = body.role.value
        audit(
            session,
            "member.role_changed",
            **_act(ctx),
            target_type="user",
            target_id=user_id,
            details={"from": current.value, "to": body.role.value},
            ip=request_ip(request),
        )
        await session.commit()
        u = await session.get(User, user_id)
        return MemberOut(user_id=u.id, email=u.email, full_name=u.full_name, role=body.role, joined_at=m.created_at)

    @r.delete("/orgs/{org_id}/members/{user_id}", status_code=204)
    async def remove_member(
        user_id: uuid.UUID, request: Request, ctx: OrgContext = Depends(core.org_context("org:read")), session: AsyncSession = session_dep
    ):
        m = await _membership(session, ctx.org_id, user_id)
        leaving_self = ctx.user_id == user_id
        if not leaving_self:
            if not ctx.can("members:manage"):
                raise HTTPException(403, "Your role does not allow this action")
            if not can_assign(ctx.role, Role(m.role), Role.VIEWER):
                raise HTTPException(403, "Only an owner can remove an owner")
        if Role(m.role) == Role.OWNER and await _owner_count(session, ctx.org_id) <= 1:
            raise HTTPException(409, "An organisation must keep at least one owner")
        await session.delete(m)
        audit(
            session, "member.left" if leaving_self else "member.removed", **_act(ctx), target_type="user", target_id=user_id, ip=request_ip(request)
        )
        await session.commit()
        return Response(status_code=204)

    # ---- invitations ----------------------------------------------------------------------------

    def _invite_out(i: Invitation) -> InviteOut:
        return InviteOut(id=i.id, email=i.email, role=Role(i.role), created_at=i.created_at, expires_at=i.expires_at, accepted_at=i.accepted_at)

    @r.post("/orgs/{org_id}/invitations", response_model=InviteOut, status_code=201)
    async def invite(
        body: InviteIn, request: Request, ctx: OrgContext = Depends(core.org_context("members:manage")), session: AsyncSession = session_dep
    ):
        if not can_assign(ctx.role, None, body.role):
            raise HTTPException(403, "Only an owner can invite another owner")
        email = body.email.lower()
        existing = (
            await session.execute(
                select(Membership).join(User, User.id == Membership.user_id).where(Membership.org_id == ctx.org_id, func.lower(User.email) == email)
            )
        ).scalar_one_or_none()
        if existing is not None:
            raise HTTPException(409, "This person is already a member")
        token = secrets.token_urlsafe(32)
        inv = Invitation(
            org_id=ctx.org_id,
            email=email,
            role=body.role.value,
            token_hash=hash_secret(token),
            invited_by=ctx.user_id,
            expires_at=datetime.now(UTC) + timedelta(days=INVITATION_DAYS),
        )
        session.add(inv)
        org = await session.get(Organization, ctx.org_id)
        audit(
            session,
            "invitation.created",
            **_act(ctx),
            target_type="invitation",
            target_id=inv.id,
            details={"email": email, "role": body.role.value},
            ip=request_ip(request),
        )
        await session.commit()
        link = f"{core.settings.app_base_url}/invitations/accept?token={token}"
        try:
            await core.emailer.send(
                email,
                f"You have been invited to {org.name}",
                f"You have been invited to join {org.name} as {body.role.value}.\n\n"
                f"Sign in or create an account with this e-mail address, then open:\n{link}\n\n"
                f"The invitation expires in {INVITATION_DAYS} days.",
            )
        except EmailDeliveryError:
            raise HTTPException(
                502,
                "The invitation was saved, but the e-mail could not be sent. Revoke it under Invitations and invite again once mail is working.",
            ) from None
        return _invite_out(inv)

    @r.get("/orgs/{org_id}/invitations", response_model=list[InviteOut])
    async def list_invites(ctx: OrgContext = Depends(core.org_context("members:manage")), session: AsyncSession = session_dep):
        rows = (await session.execute(select(Invitation).where(Invitation.org_id == ctx.org_id).order_by(Invitation.created_at.desc()))).scalars()
        return [_invite_out(i) for i in rows]

    @r.delete("/orgs/{org_id}/invitations/{invitation_id}", status_code=204)
    async def revoke_invite(
        invitation_id: uuid.UUID, request: Request, ctx: OrgContext = Depends(core.org_context("members:manage")), session: AsyncSession = session_dep
    ):
        inv = await session.get(Invitation, invitation_id)
        if inv is None or inv.org_id != ctx.org_id:
            raise not_found()
        await session.delete(inv)
        audit(session, "invitation.revoked", **_act(ctx), target_type="invitation", target_id=invitation_id, ip=request_ip(request))
        await session.commit()
        return Response(status_code=204)

    @r.post("/invitations/accept", response_model=OrgOut)
    async def accept_invite(body: AcceptIn, request: Request, user: User = user_dep, session: AsyncSession = session_dep):
        inv = (await session.execute(select(Invitation).where(Invitation.token_hash == hash_secret(body.token)))).scalar_one_or_none()
        now = datetime.now(UTC)
        if inv is None or inv.accepted_at is not None or inv.expires_at < now:
            raise HTTPException(400, "This invitation is invalid or has expired")
        if inv.email != user.email.lower():
            raise HTTPException(403, "This invitation was sent to a different e-mail address")
        already = (
            await session.execute(select(Membership).where(Membership.org_id == inv.org_id, Membership.user_id == user.id))
        ).scalar_one_or_none()
        if already is None:
            session.add(Membership(org_id=inv.org_id, user_id=user.id, role=inv.role))
        inv.accepted_at = now
        audit(session, "invitation.accepted", org_id=inv.org_id, user_id=user.id, target_type="invitation", target_id=inv.id, ip=request_ip(request))
        await session.commit()
        return await _org_out(session, inv.org_id, user.id)

    # ---- API keys -------------------------------------------------------------------------------

    def _key_out(k: ApiKey) -> dict:
        return dict(
            id=k.id, name=k.name, prefix=k.prefix, role=Role(k.role), created_at=k.created_at, last_used_at=k.last_used_at, revoked_at=k.revoked_at
        )

    @r.post("/orgs/{org_id}/api-keys", response_model=ApiKeyCreated, status_code=201)
    async def create_key(
        body: ApiKeyIn, request: Request, ctx: OrgContext = Depends(core.org_context("apikeys:manage")), session: AsyncSession = session_dep
    ):
        if body.role not in API_KEY_ROLES:
            raise HTTPException(422, "API keys can have the viewer, analyst or admin role")
        if not can_assign(ctx.role, None, body.role):
            raise HTTPException(403, "Your role does not allow this action")
        prefix = secrets.token_hex(6)
        raw = f"{API_KEY_PREFIX}_{prefix}_{secrets.token_urlsafe(32)}"
        key = ApiKey(org_id=ctx.org_id, name=body.name, prefix=prefix, key_hash=hash_secret(raw), role=body.role.value, created_by=ctx.user_id)
        session.add(key)
        await session.flush()
        audit(
            session,
            "apikey.created",
            **_act(ctx),
            target_type="api_key",
            target_id=key.id,
            details={"name": body.name, "role": body.role.value},
            ip=request_ip(request),
        )
        await session.commit()
        return ApiKeyCreated(**_key_out(key), key=raw)

    @r.get("/orgs/{org_id}/api-keys", response_model=list[ApiKeyOut])
    async def list_keys(ctx: OrgContext = Depends(core.org_context("apikeys:manage")), session: AsyncSession = session_dep):
        rows = (await session.execute(select(ApiKey).where(ApiKey.org_id == ctx.org_id).order_by(ApiKey.created_at))).scalars()
        return [ApiKeyOut(**_key_out(k)) for k in rows]

    @r.delete("/orgs/{org_id}/api-keys/{key_id}", status_code=204)
    async def revoke_key(
        key_id: uuid.UUID, request: Request, ctx: OrgContext = Depends(core.org_context("apikeys:manage")), session: AsyncSession = session_dep
    ):
        key = await session.get(ApiKey, key_id)
        if key is None or key.org_id != ctx.org_id:
            raise not_found()
        if key.revoked_at is None:
            key.revoked_at = datetime.now(UTC)
            audit(session, "apikey.revoked", **_act(ctx), target_type="api_key", target_id=key_id, ip=request_ip(request))
            await session.commit()
        return Response(status_code=204)

    # ---- audit log ------------------------------------------------------------------------------

    @r.get("/orgs/{org_id}/audit", response_model=list[AuditOut])
    async def list_audit(
        ctx: OrgContext = Depends(core.org_context("audit:read")),
        limit: int = Query(100, ge=1, le=500),
        before_id: int | None = Query(None),
        session: AsyncSession = session_dep,
    ):
        q = select(AuditEvent).where(AuditEvent.org_id == ctx.org_id)
        if before_id is not None:
            q = q.where(AuditEvent.id < before_id)
        rows = (await session.execute(q.order_by(AuditEvent.id.desc()).limit(limit))).scalars()
        return [
            AuditOut(
                id=e.id,
                action=e.action,
                actor_user_id=e.actor_user_id,
                actor_api_key_id=e.actor_api_key_id,
                target_type=e.target_type,
                target_id=e.target_id,
                ip=e.ip,
                details=e.details,
                created_at=e.created_at,
            )
            for e in rows
        ]

    # ---- account deletion -----------------------------------------------------------------------

    @r.post("/me/delete", status_code=204)
    async def delete_account(body: DeleteAccountIn, request: Request, response: Response, user: User = user_dep, session: AsyncSession = session_dep):
        """Delete the caller's account. Organisations where they are the only member are deleted too."""
        verified, _new_hash = PasswordHelper().verify_and_update(body.password, user.hashed_password)
        if not verified:
            raise HTTPException(400, "Password is incorrect")
        memberships = (await session.execute(select(Membership).where(Membership.user_id == user.id))).scalars().all()
        to_delete: list[uuid.UUID] = []
        for m in memberships:
            members = (await session.execute(select(func.count()).where(Membership.org_id == m.org_id))).scalar_one()
            if members == 1:
                to_delete.append(m.org_id)
            elif m.role == Role.OWNER.value and await _owner_count(session, m.org_id) <= 1:
                raise HTTPException(409, "You are the only owner of an organisation with other members. Make someone else an owner first.")
        for org_id in to_delete:
            audit(
                session,
                "org.deleted",
                org_id=org_id,
                user_id=user.id,
                target_type="org",
                target_id=org_id,
                details={"reason": "sole member deleted their account"},
                ip=request_ip(request),
            )
            await _delete_org(session, org_id)
        audit(session, "account.deleted", user_id=user.id, target_type="user", target_id=user.id, ip=request_ip(request))
        await session.execute(delete(User).where(User.id == user.id))
        await session.commit()
        response.delete_cookie("session")
        return Response(status_code=204, headers=response.headers)

    return r
