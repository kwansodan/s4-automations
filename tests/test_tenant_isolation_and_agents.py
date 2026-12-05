"""Tests for strict tenant isolation, live OCR sandbox upload, and agent deactivation lifecycle."""

import io
import uuid
from datetime import timedelta
from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session

from app.config import settings
from app.db.session import get_engine, init_db
from app.main import app
from app.models.db_models import (
    AccountingAgent,
    ClientOrganization,
    Organization,
    UserOrganizationMembership,
    get_utc_now,
)
from app.models.schemas import OCRAPBillExtraction
from app.services.agent_comms_service import AgentCommsService
from app.services.auth_service import AuthService


@pytest.fixture(autouse=True)
def ensure_db_seeded():
    init_db()


def _auth_headers(email: str) -> dict:
    login_res = AuthService.login_with_password(email, "test-master-password")
    assert login_res["success"] is True, f"Login failed for {email}: {login_res}"
    return {"Authorization": f"Bearer {login_res['access_token']}"}


def test_non_service4_user_cannot_see_service4_clients_or_bank_requests():
    """External user with no Service 4 membership sees [] clients, 403 on anr_group, and empty bank requests."""
    ext_email = f"isolated_{uuid.uuid4().hex[:8]}@example.com"
    ext_org_id = f"org_isolated_{uuid.uuid4().hex[:6]}"
    with Session(get_engine()) as session:
        session.add(
            Organization(
                id=ext_org_id,
                name="Isolated External Firm",
                slug=ext_org_id,
                is_active=True,
            )
        )
        session.flush()
        session.add(
            UserOrganizationMembership(
                user_email=ext_email,
                organization_id=ext_org_id,
                role="ADMIN",
                is_primary=True,
            )
        )
        session.commit()

    # Also verify a user with zero memberships does not fall back to s4_advisory
    zero_email = f"nomembership_{uuid.uuid4().hex[:8]}@example.com"
    assert AuthService.get_user_organizations(zero_email) == (None, [])

    client = TestClient(app)
    saved_overrides = dict(app.dependency_overrides)
    app.dependency_overrides.clear()
    try:
        headers = _auth_headers(ext_email)

        res_clients = client.get("/api/v1/clients", headers=headers)
        assert res_clients.status_code == 200, res_clients.text
        assert res_clients.json() == []

        res_anr = client.get("/api/v1/clients/anr_group", headers=headers)
        assert res_anr.status_code == 403

        res_cat = client.get("/api/v1/catalog?client_id=anr_group", headers=headers)
        assert res_cat.status_code == 403

        res_bank = client.get("/api/v1/bank/requests", headers=headers)
        assert res_bank.status_code == 200, res_bank.text
        bank_data = res_bank.json()
        assert bank_data["items"] == []
        assert bank_data.get("by_client", {}) == {}
        assert "anr_group" not in str(bank_data)
    finally:
        app.dependency_overrides.update(saved_overrides)


def test_sandbox_ocr_upload_calls_extract_vendor_bill_and_surfaces_errors():
    """Live OCR sandbox must call extract_vendor_bill for uploaded files and return 422 on failure."""
    client = TestClient(app)

    fake_extraction = OCRAPBillExtraction(
        vendor_name="Northwind Industrial Supplies",
        vendor_tin="TIN-998877",
        bill_number="INV-NW-2026-01",
        bill_date="2026-10-15",
        due_date="2026-11-14",
        currency="USD",
        subtotal=1000.0,
        vat_amount=150.0,
        nhil_amount=0.0,
        getfund_amount=0.0,
        total_amount=1150.0,
        wht_applicable=False,
        wht_rate=0.0,
        wht_amount=0.0,
        line_items=[{"description": "Industrial Valves", "quantity": 10, "unit_price": 100.0, "total": 1000.0}],
    )

    with (
        patch.object(settings, "MOCK_MODE", False),
        patch.object(settings, "GEMINI_API_KEY", "test-sandbox-key"),
        patch("app.services.ocr_service.GeminiOCRService.extract_vendor_bill", new=AsyncMock(return_value=fake_extraction)) as mock_extract,
    ):
        res_ok = client.post(
            "/api/marketing/sandbox-ocr",
            files={"file": ("invoice.png", io.BytesIO(b"fake-png-bytes"), "image/png")},
        )
        assert res_ok.status_code == 200, res_ok.text
        body = res_ok.json()
        assert body["vendor_name"] == "Northwind Industrial Supplies"
        assert body["currency"] == "USD"
        assert body["total_amount_ghs"] == 1150.0
        mock_extract.assert_awaited_once()

    with (
        patch.object(settings, "MOCK_MODE", False),
        patch.object(settings, "GEMINI_API_KEY", "test-sandbox-key"),
        patch("app.services.ocr_service.GeminiOCRService.extract_vendor_bill", new=AsyncMock(side_effect=RuntimeError("unreadable image"))),
    ):
        res_err = client.post(
            "/api/marketing/sandbox-ocr",
            files={"file": ("bad.png", io.BytesIO(b"bad-bytes"), "image/png")},
        )
        assert res_err.status_code == 422
        assert "unreadable image" in res_err.json()["detail"]


@pytest.mark.asyncio
async def test_agent_deactivation_credits_prorata_and_blocks_all_channels():
    """Deactivating an agent credits pro-rata balance and blocks Email, Telegram, and Drive."""
    suffix = uuid.uuid4().hex[:6]
    org_id = f"org_life_{suffix}"
    client_id = f"cli_life_{suffix}"
    agent_id = f"agt_life_{suffix}"
    email_addr = f"life_{suffix}@example.com"
    now = get_utc_now()

    with Session(get_engine()) as session:
        session.add(
            Organization(
                id=org_id,
                name="Lifecycle Firm",
                slug=org_id,
                billing_credit_balance_ghs=0.0,
                is_active=True,
            )
        )
        session.flush()
        session.add(
            UserOrganizationMembership(
                user_email=email_addr,
                organization_id=org_id,
                role="ADMIN",
                is_primary=True,
            )
        )
        session.add(
            ClientOrganization(
                id=client_id,
                organization_id=org_id,
                name="Lifecycle Client",
                industry="Services",
                description="Lifecycle test client",
                accounting_software="zoho_books",
                is_active=True,
            )
        )
        session.add(
            AccountingAgent(
                id=agent_id,
                client_id=client_id,
                template_id="f-ap",
                name="F-AP Agent",
                category="AP",
                inbound_email=f"life-{suffix}.f-ap@agents.service4gh.com",
                telegram_bot_token="123456:FAKE_TOKEN",
                is_active=True,
                billing_cycle="MONTHLY",
                billing_period_start=now - timedelta(days=15),
                billing_period_end=now + timedelta(days=15),
                monthly_rate_ghs=300.0,
                prorated_credit_ghs=0.0,
            )
        )
        session.commit()

    client = TestClient(app)
    saved_overrides = dict(app.dependency_overrides)
    app.dependency_overrides.clear()
    try:
        headers = _auth_headers(email_addr)
        res_deact = client.post(f"/api/v1/clients/{client_id}/agents/{agent_id}/deactivate", headers=headers)
        assert res_deact.status_code == 200, res_deact.text
        deact_data = res_deact.json()
        assert deact_data["is_active"] is False
        assert deact_data["billing"]["prorated_credit_ghs"] > 0.0

        with Session(get_engine()) as session:
            org_row = session.get(Organization, org_id)
            assert org_row.billing_credit_balance_ghs > 0.0

        # 1. Email webhook must ignore deactivated agent
        with Session(get_engine()) as session:
            client_row = session.get(ClientOrganization, client_id)
            agent_row = session.get(AccountingAgent, agent_id)
            email_res = await AgentCommsService.process_inbound_agent_message(
                session=session,
                client=client_row,
                agent={"id": agent_row.id, "name": agent_row.name, "is_active": agent_row.is_active},
                channel="EMAIL",
                sender_address="vendor@example.com",
                recipient_address=f"life-{suffix}.f-ap@agents.service4gh.com",
                body_text="Please pay",
                subject="Invoice",
            )
            assert email_res["status"] == "IGNORED_DEACTIVATED_AGENT"

        # 2. Telegram webhook must ignore deactivated agent
        tg_res = client.post(
            f"/api/v1/agents/webhooks/telegram/{client_id}",
            json={"message": {"chat": {"id": 999}, "from": {"first_name": "Test"}, "text": "hi"}},
        )
        assert tg_res.status_code == 200, tg_res.text
        assert tg_res.json()["status"] == "IGNORED_DEACTIVATED_AGENT"

        # 3. Drive pipeline must skip deactivated client
        from types import SimpleNamespace
        from app.workflows.client_strategy_pipeline import client_strategy_pipeline

        pipeline_fn = getattr(client_strategy_pipeline, "_handler", None) or getattr(client_strategy_pipeline, "fn", client_strategy_pipeline)
        drive_res = await pipeline_fn(
            SimpleNamespace(event=SimpleNamespace(data={"client_id": client_id, "month": "October", "year": 2026}), step=None)
        )
        assert drive_res["status"] == "COMPLETED_AGENT_DEACTIVATED"

        # Reactivate restores is_active=True
        res_react = client.post(f"/api/v1/clients/{client_id}/agents/{agent_id}/reactivate", headers=headers)
        assert res_react.status_code == 200, res_react.text
        assert res_react.json()["is_active"] is True
    finally:
        app.dependency_overrides.update(saved_overrides)
