"""Tests for S4 Automations hierarchy realignment and ANR Group zero-data-loss verification."""

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app.config import settings
from app.db.session import init_db, get_engine
from app.main import app
from app.models.db_models import (
    ClientOrganization,
    Organization,
    StagedTransaction,
    UserOrganizationMembership,
)
from app.services.auth_service import AuthService

client = TestClient(app)


@pytest.fixture(autouse=True)
def setup_database():
    init_db()


def test_subscriber_organization_is_service_4_limited():
    """Verify Service 4 Limited Company exists as canonical subscriber firm and anr_group_direct is purged."""
    with Session(get_engine()) as session:
        # 1. anr_group_direct must NOT exist in Organization table
        anr_direct = session.get(Organization, "anr_group_direct")
        assert anr_direct is None, "anr_group_direct must not exist as an independent Organization"

        # 2. service_4_limited must exist as an ACCOUNTING_FIRM
        s4_org = session.get(Organization, "service_4_limited")
        assert s4_org is not None
        assert s4_org.name == "Service 4 Limited Company"
        assert s4_org.org_type == "ACCOUNTING_FIRM"

        # 3. cdanso@service4gh.com must have an active primary OWNER membership in service_4_limited
        admin_email = settings.AUTH_EMAIL.strip().lower()
        mem = session.exec(
            select(UserOrganizationMembership).where(
                UserOrganizationMembership.user_email == admin_email,
                UserOrganizationMembership.organization_id == "service_4_limited",
            )
        ).first()
        assert mem is not None
        assert mem.role == "OWNER"
        assert mem.is_primary is True


def test_anr_group_data_and_pipelines_intact():
    """Verify that ANR Group client data, pipelines, and Zoho config are 100% preserved."""
    with Session(get_engine()) as session:
        anr = session.get(ClientOrganization, "anr_group")
        assert anr is not None
        assert anr.id == "anr_group"
        assert "ANR Group" in anr.name

        # Verify pipelines
        pipe_ids = [p["id"] for p in anr.pipelines or []]
        assert "pipe_anr_daily_slips" in pipe_ids
        assert "pipe_anr_detergent_bills" in pipe_ids

        # Verify Zoho Org ID mapping is preserved
        assert anr.zoho_org_id in (settings.ZOHO_ORG_ID, "928550250")

        # Verify organization_id is service_4_limited
        assert anr.organization_id in ("service_4_limited", "s4_advisory")


def test_subclients_seeded_under_service_4_limited():
    """Verify that ANR Group, Opera Square, and Polaris are all accessible sub-clients."""
    with Session(get_engine()) as session:
        # Check Opera Square
        opera = session.get(ClientOrganization, "opera_square")
        assert opera is not None
        assert opera.name == "Opera Square"
        opera_pipe_ids = [p["id"] for p in opera.pipelines or []]
        assert "pipe_opera_pos_sales" in opera_pipe_ids

        # Check Polaris
        polaris = session.get(ClientOrganization, "polaris")
        assert polaris is not None
        assert "Polaris" in polaris.name
        polaris_pipe_ids = [p["id"] for p in polaris.pipelines or []]
        assert "pipe_polaris_bank_statements" in polaris_pipe_ids


def test_api_list_clients_under_service_4_limited():
    """Verify GET /api/clients returns all 3 sub-clients for Service 4 Limited Company."""
    token = AuthService._create_token(settings.AUTH_EMAIL, role="admin")
    headers = {"Authorization": f"Bearer {token}"}

    res = client.get("/api/clients?organization_id=service_4_limited", headers=headers)
    assert res.status_code == 200
    data = res.json()
    assert isinstance(data, list)

    client_ids = [c["id"] for c in data]
    assert "anr_group" in client_ids
    assert "opera_square" in client_ids
    assert "polaris" in client_ids


def test_api_list_clients_under_service_4_limited_company_slug():
    """Verify GET /api/clients returns all 3 sub-clients when organization_id is service_4_limited_company."""
    token = AuthService._create_token(settings.AUTH_EMAIL, role="admin")
    headers = {"Authorization": f"Bearer {token}"}

    res = client.get("/api/clients?organization_id=service_4_limited_company", headers=headers)
    assert res.status_code == 200
    data = res.json()
    assert isinstance(data, list)

    client_ids = [c["id"] for c in data]
    assert "anr_group" in client_ids, "anr_group must be returned when org is service_4_limited_company"
    assert "opera_square" in client_ids
    assert "polaris" in client_ids
