"""Automated tests for platform scoping, multi-ERP connections, billing RBAC, catalog isolation, and org deduplication."""

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app.db.session import deduplicate_organizations, get_engine, init_db
from app.main import app
from app.models.db_models import (
    AccountingAgent,
    ClientOrganization,
    Organization,
    UserOrganizationMembership,
)
from app.services.auth_service import AuthService


@pytest.fixture(autouse=True)
def ensure_db_seeded():
    init_db()


def _auth_headers(email: str) -> dict:
    login_res = AuthService.login_with_password(email, "test-master-password")
    assert login_res["success"] is True, f"Login failed for {email}: {login_res}"
    return {"Authorization": f"Bearer {login_res['access_token']}"}


def test_org_admin_can_access_customer_billing_without_403():
    """Org admin (non-super-admin) can fetch client billing status & payments, while platform billing remains 403."""
    client = TestClient(app)
    saved_overrides = dict(app.dependency_overrides)
    app.dependency_overrides.clear()
    try:
        headers = _auth_headers("s4bookkeeping@service4gh.com")

        # Self-service client billing status should succeed (200)
        res_status = client.get("/api/v1/billing/client-status/anr_group", headers=headers)
        assert res_status.status_code == 200, res_status.text
        data = res_status.json()
        assert data["quota"]["organization_id"] == "service_4_limited"

        # Self-service payments list scoped to org should succeed (200)
        res_payments = client.get("/api/v1/billing/payments", headers=headers)
        assert res_payments.status_code == 200, res_payments.text
        assert "payments" in res_payments.json()

        # Platform-wide billing overview must still be forbidden (403)
        res_overview = client.get("/api/v1/billing/overview", headers=headers)
        assert res_overview.status_code == 403
    finally:
        app.dependency_overrides.update(saved_overrides)


def test_deduplicate_organizations_consolidates_service4_duplicates():
    """Duplicate Service 4 Limited Company rows merge cleanly into canonical service_4_limited."""
    with Session(get_engine()) as session:
        # Insert an artificial duplicate org and attach a child client + membership to it
        dup_id = "service_4_limited_company"
        if not session.get(Organization, dup_id):
            session.add(
                Organization(
                    id=dup_id,
                    name="Service 4 Limited Company",
                    org_type="ACCOUNTING_FIRM",
                    billing_email="dup@service4gh.com",
                    topup_credits_balance=25.0,
                )
            )
            session.commit()

        dup_client_id = "temp_dup_child_client"
        if not session.get(ClientOrganization, dup_client_id):
            session.add(
                ClientOrganization(
                    id=dup_client_id,
                    organization_id=dup_id,
                    name="Temp Dup Child Client",
                    industry="Testing",
                )
            )
            session.commit()

        summary = deduplicate_organizations(session)
        assert summary["merged_count"] >= 1

        # Duplicate row must be gone; canonical row must remain
        assert session.get(Organization, dup_id) is None
        canonical = session.get(Organization, "service_4_limited")
        assert canonical is not None

        # Child client must have been re-linked to canonical org
        relinked_client = session.get(ClientOrganization, dup_client_id)
        assert relinked_client is not None
        assert relinked_client.organization_id == "service_4_limited"

        # Clean up test child client
        session.delete(relinked_client)
        session.commit()


def test_admin_create_organization_rejects_duplicate_firm_name():
    """Creating a second organization with the same normalized name returns 400 Bad Request."""
    client = TestClient(app)
    saved_overrides = dict(app.dependency_overrides)
    app.dependency_overrides.clear()
    try:
        headers = _auth_headers("cdanso@service4gh.com")
        res = client.post(
            "/api/v1/admin/organizations",
            headers=headers,
            json={
                "name": "  service 4 limited company  ",
                "org_type": "ACCOUNTING_FIRM",
                "billing_email": "another@service4gh.com",
            },
        )
        assert res.status_code == 400, res.text
        assert "already exists" in res.json()["detail"].lower()
    finally:
        app.dependency_overrides.update(saved_overrides)


def test_subscriber_multi_platform_accounting_connections():
    """Subscriber entity can connect Zoho, QuickBooks, Xero, Wave, and Sage simultaneously."""
    client = TestClient(app)
    saved_overrides = dict(app.dependency_overrides)
    app.dependency_overrides.clear()
    try:
        headers = _auth_headers("s4bookkeeping@service4gh.com")
        org_id = "service_4_limited"

        # List all 5 supported platforms
        res_list = client.get(f"/api/v1/oauth/organization/{org_id}/connections", headers=headers)
        assert res_list.status_code == 200, res_list.text
        platforms = {c["platform"] for c in res_list.json()["connections"]}
        assert platforms == {"zoho_books", "quickbooks_online", "xero", "wave", "sage_business_cloud"}

        # Connect Wave Accounting and Sage Accounting simultaneously
        res_wave = client.post(
            f"/api/v1/oauth/organization/{org_id}/connections/wave",
            headers=headers,
            json={"business_id": "wave_biz_001", "business_name": "Wave Demo Ltd", "access_token": "tok_wave"},
        )
        assert res_wave.status_code == 200, res_wave.text
        assert res_wave.json()["connection"]["is_connected"] is True

        res_sage = client.post(
            f"/api/v1/oauth/organization/{org_id}/connections/sage_business_cloud",
            headers=headers,
            json={"business_id": "sage_biz_001", "business_name": "Sage Demo Ltd", "access_token": "tok_sage"},
        )
        assert res_sage.status_code == 200, res_sage.text
        assert res_sage.json()["connection"]["is_connected"] is True

        # Verify both show connected in list
        res_after = client.get(f"/api/v1/oauth/organization/{org_id}/connections", headers=headers)
        assert res_after.status_code == 200
        by_plat = {c["platform"]: c for c in res_after.json()["connections"]}
        assert by_plat["wave"]["is_connected"] is True
        assert by_plat["wave"]["business_id"] == "wave_biz_001"
        assert by_plat["sage_business_cloud"]["is_connected"] is True
        assert by_plat["sage_business_cloud"]["business_id"] == "sage_biz_001"

        # Disconnect both to restore clean state
        assert client.delete(f"/api/v1/oauth/organization/{org_id}/connections/wave", headers=headers).status_code == 200
        assert (
            client.delete(f"/api/v1/oauth/organization/{org_id}/connections/sage_business_cloud", headers=headers).status_code
            == 200
        )
    finally:
        app.dependency_overrides.update(saved_overrides)


def test_catalog_strict_client_isolation():
    """GET /api/v1/catalog must not leak anr_group items when client_id is omitted or belongs to another client."""
    client = TestClient(app)
    saved_overrides = dict(app.dependency_overrides)
    app.dependency_overrides.clear()
    try:
        headers = _auth_headers("s4bookkeeping@service4gh.com")

        # Omitting client_id returns empty items (no legacy ANR Group leak)
        res_no_client = client.get("/api/v1/catalog", headers=headers)
        assert res_no_client.status_code == 200, res_no_client.text
        payload_none = res_no_client.json()
        assert payload_none["items"] == []
        assert payload_none["items_count"] == 0

        # Nonexistent client_id is properly rejected with 404 (never falls back to ANR Group)
        res_other = client.get("/api/v1/catalog?client_id=nonexistent_client_xyz", headers=headers)
        assert res_other.status_code == 404
    finally:
        app.dependency_overrides.update(saved_overrides)


def test_available_agents_returns_popularity_and_top3_unsubscribed():
    """GET /api/v1/clients/{cid}/available-agents returns subscriber_count, popularity_rank, and top_recommended_unsubscribed."""
    client = TestClient(app)
    saved_overrides = dict(app.dependency_overrides)
    app.dependency_overrides.clear()
    try:
        headers = _auth_headers("s4bookkeeping@service4gh.com")
        res = client.get("/api/v1/clients/anr_group/available-agents", headers=headers)
        assert res.status_code == 200, res.text
        data = res.json()
        assert "available_agents" in data
        assert "top_recommended_unsubscribed" in data

        for item in data["available_agents"]:
            assert "subscriber_count" in item
            assert "popularity_rank" in item

        top3 = data["top_recommended_unsubscribed"]
        assert len(top3) <= 3
        for item in top3:
            assert item["is_active_for_client"] is False
    finally:
        app.dependency_overrides.update(saved_overrides)
