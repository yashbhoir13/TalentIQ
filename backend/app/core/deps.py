from __future__ import annotations

from typing import Optional

from fastapi import Depends, Header, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from backend.app.core.security import decode_access_token, hash_api_key
from backend.app.database.base import utcnow
from backend.app.database.session import get_db
from backend.app.models import Organization, OrganizationApiKey, Role, User

bearer_scheme = HTTPBearer(auto_error=False)


class CurrentUser:
    def __init__(self, user: User, role: Role, organization: Organization):
        self.user = user
        self.role = role
        self.organization = organization
        self.id = user.id
        self.organization_id = user.organization_id
        self.role_name = role.name
        self.permissions = role.permissions_json or {}

    def has_permission(self, permission: str) -> bool:
        return bool(self.permissions.get(permission, False))


def get_current_user(
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> CurrentUser:
    if not credentials or credentials.scheme.lower() != "bearer":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required. Provide a Bearer access token.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    payload = decode_access_token(credentials.credentials)
    if not payload:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired access token.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    user_id = payload.get("sub")
    org_id = payload.get("org_id")
    if not user_id or not org_id:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Malformed token payload.",
        )

    user = (
        db.query(User)
        .filter(
            User.id == user_id,
            User.organization_id == org_id,
            User.is_active.is_(True),
        )
        .first()
    )
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User not found or inactive.",
        )
    role = db.query(Role).filter(Role.id == user.role_id).first()
    org = (
        db.query(Organization)
        .filter(Organization.id == user.organization_id, Organization.is_active.is_(True))
        .first()
    )
    if not role or not org:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Organization or role unavailable.",
        )
    return CurrentUser(user=user, role=role, organization=org)


def require_permission(permission: str):
    def _dependency(current_user: CurrentUser = Depends(get_current_user)) -> CurrentUser:
        if not current_user.has_permission(permission):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Permission denied: requires '{permission}'.",
            )
        return current_user

    return _dependency


def get_event_collector_org(
    request: Request,
    x_api_key: Optional[str] = Header(default=None, alias="X-API-Key"),
    db: Session = Depends(get_db),
) -> Organization:
    """Authenticate an authorized organization sending events via X-API-Key."""
    if not x_api_key:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing X-API-Key header for event collector.",
        )
    hashed = hash_api_key(x_api_key)
    api_key = (
        db.query(OrganizationApiKey)
        .filter(
            OrganizationApiKey.key_hash == hashed,
            OrganizationApiKey.is_active.is_(True),
        )
        .first()
    )
    if not api_key:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or revoked API key.",
        )
    if api_key.expires_at and api_key.expires_at < utcnow():
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="API key has expired.",
        )
    scopes = api_key.scopes_json or []
    if scopes and "workforce_events:write" not in scopes and "*" not in scopes:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="API key lacks 'workforce_events:write' scope.",
        )
    org = (
        db.query(Organization)
        .filter(Organization.id == api_key.organization_id, Organization.is_active.is_(True))
        .first()
    )
    if not org:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Organization inactive or not found.",
        )
    api_key.last_used_at = utcnow()
    db.commit()
    return org
