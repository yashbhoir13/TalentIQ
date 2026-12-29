from __future__ import annotations

from sqlalchemy.orm import Session

from backend.app.core.config import get_settings
from backend.app.core.security import hash_password
from backend.app.database.base import Base
from backend.app.database.session import engine
from backend.app.database.views import create_analytical_views
from backend.app.models import Organization, Role, User

DEFAULT_ROLES: list[dict[str, object]] = [
    {
        "name": "admin",
        "description": "Organization administrator with full access to integrations, RBAC, and analytics.",
        "permissions_json": {
            "read_analytics": True,
            "read_employee_pii": True,
            "read_payroll": True,
            "manage_integrations": True,
            "manage_users": True,
            "run_sql_lab": True,
            "train_ml": True,
            "manage_api_keys": True,
            "export_reports": True,
        },
    },
    {
        "name": "hr_manager",
        "description": "HR Manager with access to workforce, recruitment, attendance, and attrition analytics.",
        "permissions_json": {
            "read_analytics": True,
            "read_employee_pii": True,
            "read_payroll": False,
            "manage_integrations": False,
            "manage_users": False,
            "run_sql_lab": True,
            "train_ml": True,
            "manage_api_keys": False,
            "export_reports": True,
        },
    },
    {
        "name": "analyst",
        "description": "People Analytics Specialist with masked aggregate access and SQL Lab.",
        "permissions_json": {
            "read_analytics": True,
            "read_employee_pii": False,
            "read_payroll": False,
            "manage_integrations": False,
            "manage_users": False,
            "run_sql_lab": True,
            "train_ml": True,
            "manage_api_keys": False,
            "export_reports": True,
        },
    },
    {
        "name": "executive_viewer",
        "description": "Executive read-only access to high-level KPIs and forecasts.",
        "permissions_json": {
            "read_analytics": True,
            "read_employee_pii": False,
            "read_payroll": False,
            "manage_integrations": False,
            "manage_users": False,
            "run_sql_lab": False,
            "train_ml": False,
            "manage_api_keys": False,
            "export_reports": False,
        },
    },
]


def ensure_roles(db: Session) -> dict[str, Role]:
    roles_by_name: dict[str, Role] = {}
    for spec in DEFAULT_ROLES:
        role = db.query(Role).filter(Role.name == spec["name"]).first()
        if not role:
            role = Role(
                name=str(spec["name"]),
                description=str(spec["description"]),
                permissions_json=dict(spec["permissions_json"]),  # type: ignore[arg-type]
            )
            db.add(role)
            db.flush()
        roles_by_name[role.name] = role
    db.commit()
    return roles_by_name


def bootstrap_org_from_env(db: Session) -> None:
    """Only creates an organization/admin when explicit env vars are supplied.
    Never creates fake employee or recruitment records.
    """
    settings = get_settings()
    if not (
        settings.bootstrap_org_name
        and settings.bootstrap_org_slug
        and settings.bootstrap_admin_email
        and settings.bootstrap_admin_password
    ):
        return

    roles = ensure_roles(db)
    org = (
        db.query(Organization)
        .filter(Organization.slug == settings.bootstrap_org_slug)
        .first()
    )
    if not org:
        org = Organization(
            name=settings.bootstrap_org_name,
            slug=settings.bootstrap_org_slug,
        )
        db.add(org)
        db.flush()

    existing_user = (
        db.query(User)
        .filter(
            User.organization_id == org.id,
            User.email == settings.bootstrap_admin_email.lower(),
        )
        .first()
    )
    if not existing_user:
        user = User(
            organization_id=org.id,
            role_id=roles["admin"].id,
            email=settings.bootstrap_admin_email.lower(),
            full_name="Organization Admin",
            hashed_password=hash_password(settings.bootstrap_admin_password),
        )
        db.add(user)
    db.commit()


def init_database() -> None:
    Base.metadata.create_all(bind=engine)
    create_analytical_views(engine)
    with Session(engine) as db:
        ensure_roles(db)
        bootstrap_org_from_env(db)
