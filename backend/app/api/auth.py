from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy.orm import Session

from backend.app.core.deps import CurrentUser, get_current_user, require_permission
from backend.app.core.security import (
    create_access_token,
    generate_api_key,
    hash_password,
    verify_password,
)
from backend.app.database.base import utcnow
from backend.app.database.init_db import ensure_roles
from backend.app.database.session import get_db
from backend.app.models import Organization, OrganizationApiKey, Role, User
from backend.app.services.audit import record_audit_log

router = APIRouter(prefix="/auth", tags=["Authentication & RBAC"])


class RegisterOrgRequest(BaseModel):
    organization_name: str = Field(min_length=2, max_length=200)
    organization_slug: str = Field(min_length=2, max_length=120)
    country_code: str = Field(default="IN", max_length=8)
    admin_full_name: str = Field(min_length=2, max_length=200)
    admin_email: EmailStr
    admin_password: str = Field(min_length=8, max_length=128)


class LoginRequest(BaseModel):
    email: EmailStr
    password: str
    organization_slug: Optional[str] = None


class CreateApiKeyRequest(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    scopes: list[str] = Field(default_factory=lambda: ["workforce_events:write"])


@router.post("/register", status_code=status.HTTP_201_CREATED)
def register_organization(
    body: RegisterOrgRequest,
    request: Request,
    db: Session = Depends(get_db),
):
    slug = body.organization_slug.strip().lower().replace(" ", "-")
    if db.query(Organization).filter(Organization.slug == slug).first():
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Organization slug '{slug}' already exists.",
        )

    roles = ensure_roles(db)
    org = Organization(
        name=body.organization_name.strip(),
        slug=slug,
        country_code=body.country_code.upper(),
    )
    db.add(org)
    db.flush()

    user = User(
        organization_id=org.id,
        role_id=roles["admin"].id,
        email=body.admin_email.lower(),
        full_name=body.admin_full_name.strip(),
        hashed_password=hash_password(body.admin_password),
    )
    db.add(user)
    db.commit()
    db.refresh(user)

    token = create_access_token(subject=user.id, org_id=org.id, role="admin")
    record_audit_log(
        db,
        organization_id=org.id,
        actor_user_id=user.id,
        actor_role="admin",
        action="org.registered",
        resource_type="organization",
        resource_id=org.id,
        ip_address=request.client.host if request.client else None,
        details={"slug": org.slug},
    )
    return {
        "access_token": token,
        "token_type": "bearer",
        "user": {
            "id": user.id,
            "email": user.email,
            "full_name": user.full_name,
            "role": "admin",
            "organization_id": org.id,
            "organization_name": org.name,
            "organization_slug": org.slug,
        },
    }


@router.post("/login")
def login(body: LoginRequest, request: Request, db: Session = Depends(get_db)):
    q = db.query(User).filter(User.email == body.email.lower(), User.is_active.is_(True))
    if body.organization_slug:
        org = db.query(Organization).filter(Organization.slug == body.organization_slug.lower()).first()
        if not org:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid credentials.")
        q = q.filter(User.organization_id == org.id)
    user = q.first()
    if not user or not verify_password(body.password, user.hashed_password):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid email or password.")

    role = db.query(Role).filter(Role.id == user.role_id).first()
    org = db.query(Organization).filter(Organization.id == user.organization_id).first()
    if not role or not org or not org.is_active:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Account unavailable.")

    user.last_login_at = utcnow()
    db.commit()

    token = create_access_token(subject=user.id, org_id=org.id, role=role.name)
    record_audit_log(
        db,
        organization_id=org.id,
        actor_user_id=user.id,
        actor_role=role.name,
        action="user.login",
        resource_type="user",
        resource_id=user.id,
        ip_address=request.client.host if request.client else None,
    )
    return {
        "access_token": token,
        "token_type": "bearer",
        "user": {
            "id": user.id,
            "email": user.email,
            "full_name": user.full_name,
            "role": role.name,
            "permissions": role.permissions_json,
            "organization_id": org.id,
            "organization_name": org.name,
            "organization_slug": org.slug,
        },
    }


@router.get("/me")
def get_me(current_user: CurrentUser = Depends(get_current_user)):
    return {
        "id": current_user.user.id,
        "email": current_user.user.email,
        "full_name": current_user.user.full_name,
        "role": current_user.role_name,
        "permissions": current_user.permissions,
        "organization_id": current_user.organization_id,
        "organization_name": current_user.organization.name,
        "organization_slug": current_user.organization.slug,
        "payroll_authorized": current_user.organization.payroll_authorized,
    }


@router.post("/api-keys", status_code=status.HTTP_201_CREATED)
def create_event_api_key(
    body: CreateApiKeyRequest,
    current_user: CurrentUser = Depends(require_permission("manage_api_keys")),
    db: Session = Depends(get_db),
):
    raw_key, key_hash = generate_api_key("tiq_evt_")
    record = OrganizationApiKey(
        organization_id=current_user.organization_id,
        name=body.name.strip(),
        key_prefix=raw_key[:14],
        key_hash=key_hash,
        scopes_json=body.scopes,
        is_active=True,
    )
    db.add(record)
    db.commit()
    record_audit_log(
        db,
        organization_id=current_user.organization_id,
        actor_user_id=current_user.id,
        actor_role=current_user.role_name,
        action="api_key.created",
        resource_type="organization_api_key",
        resource_id=record.id,
        details={"name": record.name, "scopes": record.scopes_json},
    )
    return {
        "id": record.id,
        "name": record.name,
        "key_prefix": record.key_prefix,
        "api_key": raw_key,
        "warning": "Store this API key securely now. It will not be displayed again.",
    }


@router.get("/api-keys")
def list_event_api_keys(
    current_user: CurrentUser = Depends(require_permission("manage_api_keys")),
    db: Session = Depends(get_db),
):
    keys = (
        db.query(OrganizationApiKey)
        .filter(OrganizationApiKey.organization_id == current_user.organization_id)
        .order_by(OrganizationApiKey.created_at.desc())
        .all()
    )
    return [
        {
            "id": k.id,
            "name": k.name,
            "key_prefix": k.key_prefix,
            "scopes": k.scopes_json,
            "is_active": k.is_active,
            "last_used_at": k.last_used_at.isoformat() if k.last_used_at else None,
            "created_at": k.created_at.isoformat(),
        }
        for k in keys
    ]
