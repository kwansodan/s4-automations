"""Tests verifying RBAC privilege separation for s4bookkeeping@service4gh.com.

Ensures s4bookkeeping@service4gh.com:
1. Is strictly scoped as an Organization Administrator for Service 4 Limited Company.
2. Does NOT have platform super-admin privileges.
3. Is purged from PlatformAdminUser table if previously seeded.
4. Is rejected with 403 Forbidden on all /api/v1/admin/* platform endpoints.
5. Retains full access to Service 4 Limited Company sub-clients (ANR Group, Opera Square, Polaris).
"""

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app.config import settings
from app.db.session import get_engine, init_db
from app.main import app
from app.models.db_models import (
    ClientOrganization,
    FirmTeamMember,
    Organization,
    PlatformAdminUser,
    UserOrganizationMembership,
)
from app.services.auth_service import AuthService


@pytest.fixture(autouse=True)
def ensure_db_seeded():
    init_db()


def test_s4bookkeeping_not_in_platform_admin_emails():
    """Verify s4bookkeeping is NOT in PLATFORM_ADMIN_EMAILS settings."""
    admin_emails = settings.get_platform_admin_emails()
    assert "s4bookkeeping@service4gh.com" not in admin_emails
    assert "cdanso@service4gh.com" in admin_emails


def test_auth_service_is_platform_admin_check():
    """Verify AuthService.is_platform_admin returns False for s4bookkeeping and True for cdanso."""
    assert AuthService.is_platform_admin("s4bookkeeping@service4gh.com") is False
    assert AuthService.is_platform_admin("cdanso@service4gh.com") is True


def test_platform_admin_user_table_purged():
    """Verify s4bookkeeping is purged from PlatformAdminUser table."""
    with Session(get_engine()) as db:
        record = db.exec(
            select(PlatformAdminUser).where(PlatformAdminUser.email == "s4bookkeeping@service4gh.com")
        ).first()
        assert record is None, "s4bookkeeping@service4gh.com must not exist in PlatformAdminUser table"

        # Root admin cdanso exists or is authorized
        root_record = db.exec(
            select(PlatformAdminUser).where(PlatformAdminUser.email == "cdanso@service4gh.com")
        ).first()
        assert root_record is not None, "cdanso@service4gh.com must exist in PlatformAdminUser table"


def test_s4bookkeeping_seeded_as_org_admin_for_service4_limited():
    """Verify s4bookkeeping is seeded as an ADMIN under Service 4 Limited Company."""
    with Session(get_engine()) as db:
        # Check Organization exists
        s4_org = db.exec(
            select(Organization).where(
                Organization.id.in_(["service_4_limited_company", "service_4_limited"])
            )
        ).first()
        assert s4_org is not None, "Service 4 Limited Company organization must exist"

        # Check UserOrganizationMembership
        membership = db.exec(
            select(UserOrganizationMembership).where(
                UserOrganizationMembership.user_email == "s4bookkeeping@service4gh.com",
                UserOrganizationMembership.organization_id == s4_org.id,
            )
        ).first()
        assert membership is not None, "Membership must exist for s4bookkeeping in Service 4 Limited Company"
        assert membership.role == "ADMIN"

        # Check FirmTeamMember
        team_member = db.exec(
            select(FirmTeamMember).where(
                FirmTeamMember.email == "s4bookkeeping@service4gh.com",
                FirmTeamMember.organization_id == s4_org.id,
            )
        ).first()
        assert team_member is not None, "FirmTeamMember record must exist for s4bookkeeping"
        assert team_member.role == "ADMIN"


def test_s4bookkeeping_auth_token_profile():
    """Verify token generation assigns role=ADMIN, is_platform_admin=False, and is_org_admin=True."""
    # Authenticate with master password
    login_res = AuthService.login_with_password("s4bookkeeping@service4gh.com", "test-master-password")
    assert login_res["success"] is True
    assert login_res["status"] == "AUTHENTICATED"
    assert "access_token" in login_res

    user = login_res["user"]
    assert user["email"] == "s4bookkeeping@service4gh.com"
    assert user["is_platform_admin"] is False
    assert user["is_org_admin"] is True
    assert user["role"] == "ADMIN"

    # Validate decoded token claims
    token = login_res["access_token"]
    payload = AuthService.validate_token(token)
    assert payload is not None
    assert payload["email"] == "s4bookkeeping@service4gh.com"
    assert payload["is_platform_admin"] is False
    assert payload["is_org_admin"] is True


def test_s4bookkeeping_rejected_from_platform_admin_endpoints():
    """Verify calling /api/v1/admin/* returns 403 Forbidden when authenticated as s4bookkeeping."""
    client = TestClient(app)
    saved_overrides = dict(app.dependency_overrides)
    app.dependency_overrides.clear()
    try:
        login_res = AuthService.login_with_password("s4bookkeeping@service4gh.com", "test-master-password")
        assert login_res["success"] is True
        token = login_res["access_token"]
        headers = {"Authorization": f"Bearer {token}"}

        # Platform Admin Overview
        res_overview = client.get("/api/v1/admin/overview", headers=headers)
        assert res_overview.status_code == 403
        assert "Platform Super-Admin privileges required" in res_overview.json()["detail"]

        # Platform Config
        res_config = client.get("/api/v1/config", headers=headers)
        assert res_config.status_code == 403

        # Platform System Migrate
        res_migrate = client.post("/api/v1/system/migrate", headers=headers)
        assert res_migrate.status_code == 403

        # Platform Billing Overview
        res_billing = client.get("/api/v1/billing/overview", headers=headers)
        assert res_billing.status_code == 403
    finally:
        app.dependency_overrides.update(saved_overrides)


def test_s4bookkeeping_can_access_service4_limited_subclients():
    """Verify s4bookkeeping has access to Service 4 Limited Company sub-clients."""
    client = TestClient(app)
    saved_overrides = dict(app.dependency_overrides)
    app.dependency_overrides.clear()
    try:
        login_res = AuthService.login_with_password("s4bookkeeping@service4gh.com", "test-master-password")
        assert login_res["success"] is True
        token = login_res["access_token"]
        headers = {"Authorization": f"Bearer {token}"}

        with Session(get_engine()) as db:
            s4_org = db.exec(
                select(Organization).where(
                    Organization.id.in_(["service_4_limited_company", "service_4_limited"])
                )
            ).first()
            assert s4_org is not None
            org_id = s4_org.id

        # List clients for organization
        res = client.get(f"/api/clients?organization_id={org_id}", headers=headers)
        assert res.status_code == 200
        clients = res.json()
        assert isinstance(clients, list)
        client_ids = [c["id"] for c in clients]
        assert "anr_group" in client_ids or "opera_square" in client_ids or "polaris" in client_ids
    finally:
        app.dependency_overrides.update(saved_overrides)


def test_env_override_simulation_cannot_grant_platform_admin():
    """Verify that even if environment variables in Coolify contain s4bookkeeping, it is stripped and rejected."""
    orig_emails = settings.PLATFORM_ADMIN_EMAILS
    orig_auth = settings.AUTH_EMAIL
    try:
        settings.PLATFORM_ADMIN_EMAILS = "s4bookkeeping@service4gh.com, otheradmin@service4gh.com"
        settings.AUTH_EMAIL = "s4bookkeeping@service4gh.com"

        # get_platform_admin_emails must unconditionally discard s4bookkeeping
        admin_emails = settings.get_platform_admin_emails()
        assert "s4bookkeeping@service4gh.com" not in admin_emails
        assert "otheradmin@service4gh.com" in admin_emails

        # is_platform_admin must return False
        assert AuthService.is_platform_admin("s4bookkeeping@service4gh.com") is False
    finally:
        settings.PLATFORM_ADMIN_EMAILS = orig_emails
        settings.AUTH_EMAIL = orig_auth


def test_schema_migration_purges_platform_admin_user_table():
    """Verify run_schema_migrations raw SQL step actively deletes s4bookkeeping from PlatformAdminUser table."""
    from app.db.session import run_schema_migrations

    # Manually inject s4bookkeeping into table to simulate stale database state
    with Session(get_engine()) as db:
        db.add(
            PlatformAdminUser(
                email="s4bookkeeping@service4gh.com",
                name="Stale Admin",
                is_active=True,
                is_root=False,
            )
        )
        db.commit()

    # Run migrations
    run_schema_migrations(get_engine())

    # Assert s4bookkeeping has been deleted
    with Session(get_engine()) as db:
        stale_record = db.exec(
            select(PlatformAdminUser).where(PlatformAdminUser.email == "s4bookkeeping@service4gh.com")
        ).first()
        assert stale_record is None, "Migration must delete s4bookkeeping from PlatformAdminUser table"
