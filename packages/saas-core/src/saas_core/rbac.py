"""Role-based access control and tenant scoping.

Every organisation-scoped endpoint takes `org_id` from the path and resolves an
`OrgContext` through `Core.org_context(permission)`. The context exists only if
the caller is a member of that organisation (or holds an API key issued by it);
otherwise the response is 404, so callers cannot probe for other tenants' ids.
Product code must filter every query by `ctx.org_id`.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from saas_core.models import ApiKey, Role, User

# Permissions are additive from viewer upwards.
_VIEWER = {"org:read", "members:read", "data:read"}
_ANALYST = _VIEWER | {"data:write"}
_ADMIN = _ANALYST | {"org:update", "members:manage", "apikeys:manage", "audit:read", "workspace:manage"}
_OWNER = _ADMIN | {"org:delete", "billing:manage"}

PERMISSIONS: dict[Role, frozenset[str]] = {
    Role.VIEWER: frozenset(_VIEWER),
    Role.ANALYST: frozenset(_ANALYST),
    Role.ADMIN: frozenset(_ADMIN),
    Role.OWNER: frozenset(_OWNER),
}

# Machine credentials can never administer people, credentials, billing or the organisation itself.
API_KEY_FORBIDDEN = frozenset({"members:manage", "apikeys:manage", "org:delete", "billing:manage", "org:update"})
API_KEY_ROLES = (Role.VIEWER, Role.ANALYST, Role.ADMIN)

RANK = {Role.VIEWER: 0, Role.ANALYST: 1, Role.ADMIN: 2, Role.OWNER: 3}


@dataclass(frozen=True)
class OrgContext:
    org_id: uuid.UUID
    role: Role
    user: User | None = None
    api_key: ApiKey | None = None

    @property
    def user_id(self) -> uuid.UUID | None:
        return self.user.id if self.user else None

    @property
    def api_key_id(self) -> uuid.UUID | None:
        return self.api_key.id if self.api_key else None

    def can(self, permission: str) -> bool:
        if self.api_key is not None and permission in API_KEY_FORBIDDEN:
            return False
        return permission in PERMISSIONS[self.role]


def can_assign(actor: Role, current: Role | None, new: Role) -> bool:
    """Admins manage analysts and viewers (and other admins); only owners grant or remove ownership."""
    if actor == Role.OWNER:
        return True
    if actor != Role.ADMIN:
        return False
    return new != Role.OWNER and current != Role.OWNER
