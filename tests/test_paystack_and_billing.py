"""Tests for Paystack payment gateway integration, customer self-service billing, and quota metering."""

import pytest
import hmac
import hashlib
import json
from datetime import datetime, timedelta, timezone
from sqlmodel import Session, select
from fastapi.testclient import TestClient

from app.main import app
from app.db.session import get_engine
from app.models.db_models import (
    Organization,
    ClientOrganization,
    CustomerPaymentRecord,
)
from app.services.paystack_service import PaystackService
from app.services.quota_enforcement_service import QuotaEnforcementService


@pytest.fixture
def billing_test_org():
    """Sets up a test organization and client organization for billing verification."""
    with Session(get_engine()) as db:
        org_id = f"test_org_{int(datetime.now().timestamp())}"
        org = Organization(
            id=org_id,
            name="Alpha Freight & Logistics Ltd",
            org_type="INDIVIDUAL_BUSINESS",
            plan_tier="starter",
            subscription_status="ACTIVE",
            base_price=850.0,
            currency="GHS",
            monthly_document_allowance=200,
            monthly_documents_processed=50,
            topup_document_balance=25,
            topup_purchased_total=25,
            current_period_start=datetime.now(timezone.utc),
            current_period_end=datetime.now(timezone.utc) + timedelta(days=20),
            billing_contact_email="finance@alphafreight.com",
            billing_contact_name="Finance Director",
            is_active=True,
        )
        db.add(org)

        client_id = f"client_{org_id}"
        client = ClientOrganization(
            id=client_id,
            organization_id=org_id,
            name="Alpha Freight Workspace",
            industry="Logistics & Supply Chain",
            status="live",
            accounting_software="zoho_books",
            source_type="google_drive",
        )
        db.add(client)
        db.commit()

        yield org_id, client_id

        # Teardown
        db.exec(select(CustomerPaymentRecord).where(CustomerPaymentRecord.organization_id == org_id))
        for pmt in db.exec(select(CustomerPaymentRecord).where(CustomerPaymentRecord.organization_id == org_id)).all():
            db.delete(pmt)
        db.delete(client)
        db.delete(org)
        db.commit()


@pytest.mark.asyncio
async def test_paystack_initialize_transaction(billing_test_org):
    org_id, _ = billing_test_org
    res = await PaystackService.initialize_transaction(
        email="billing@alphafreight.com",
        amount_ghs=300.0,
        metadata={"organization_id": org_id, "payment_type": "BOOSTER_PACK", "slips_count": 250},
    )
    assert res["status"] == "success"
    assert "authorization_url" in res
    assert "reference" in res
    assert res["reference"].startswith("S4-PAY-")


def test_paystack_webhook_signature_verification(monkeypatch):
    test_secret = "sk_test_mock_secret_key_12345"
    monkeypatch.setattr(PaystackService, "get_secret_key", lambda: test_secret)

    payload = b'{"event":"charge.success","data":{"reference":"REF123"}}'
    valid_sig = hmac.new(test_secret.encode("utf-8"), payload, hashlib.sha512).hexdigest()

    assert PaystackService.verify_webhook_signature(payload, valid_sig) is True
    assert PaystackService.verify_webhook_signature(payload, "invalid_signature_hex") is False


def test_paystack_process_booster_pack_charge(billing_test_org):
    org_id, _ = billing_test_org

    event_data = {
        "reference": f"REF_BOOSTER_{int(datetime.now().timestamp())}",
        "amount": 30000,  # 300 GHS in pesewas
        "currency": "GHS",
        "channel": "mobile_money",
        "metadata": {
            "organization_id": org_id,
            "payment_type": "BOOSTER_PACK",
            "slips_count": 250,
        },
    }

    with Session(get_engine()) as db:
        res = PaystackService.process_successful_charge(db, event_data)
        assert res["status"] == "success"
        assert res["payment_type"] == "BOOSTER_PACK"

        # Verify booster balance incremented
        org = db.get(Organization, org_id)
        assert org.topup_document_balance == 25 + 250
        assert org.topup_purchased_total == 25 + 250

        # Verify payment record
        pmt = db.exec(
            select(CustomerPaymentRecord).where(CustomerPaymentRecord.transaction_reference == event_data["reference"])
        ).first()
        assert pmt is not None
        assert pmt.payment_status == "PAID"
        assert pmt.amount == 300.0
        assert pmt.payment_channel == "MTN_MOMO"


def test_paystack_process_subscription_renewal_charge(billing_test_org):
    org_id, _ = billing_test_org

    event_data = {
        "reference": f"REF_SUB_{int(datetime.now().timestamp())}",
        "amount": 195000,  # 1,950 GHS in pesewas
        "currency": "GHS",
        "channel": "card",
        "metadata": {
            "organization_id": org_id,
            "payment_type": "SUBSCRIPTION",
            "plan_tier": "growth",
        },
    }

    with Session(get_engine()) as db:
        res = PaystackService.process_successful_charge(db, event_data)
        assert res["status"] == "success"
        assert res["payment_type"] == "SUBSCRIPTION"

        # Verify plan upgraded and period renewed
        org = db.get(Organization, org_id)
        assert org.plan_tier == "growth"
        assert org.subscription_status == "ACTIVE"
        assert org.monthly_document_allowance == 750
        assert org.monthly_documents_processed == 0


def test_quota_enforcement_status_and_metering(billing_test_org):
    org_id, client_id = billing_test_org

    with Session(get_engine()) as db:
        status = QuotaEnforcementService.get_quota_status(db, client_id)
        assert status["organization_id"] == org_id
        assert status["monthly_allowance"] == 200
        assert status["monthly_processed"] == 50
        assert status["standard_remaining"] == 150
        assert status["topup_balance"] == 25
        assert status["total_remaining"] == 175
        assert status["usage_percentage"] == 25.0
        assert status["is_over_quota"] is False

        # Ingestion permission check
        permitted, msg = QuotaEnforcementService.check_ingestion_permitted(db, client_id)
        assert permitted is True

        # Record 10 bills processed
        rec = QuotaEnforcementService.record_processed_bill(db, client_id, count=10)
        assert rec["status"] == "success"
        assert rec["monthly_processed"] == 60


def test_billing_api_client_status_endpoint(billing_test_org):
    _, client_id = billing_test_org
    client = TestClient(app)

    resp = client.get(f"/api/v1/billing/client-status/{client_id}")
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "success"
    assert "quota" in data
    assert len(data["booster_options"]) >= 3
    assert len(data["available_plans"]) >= 3


def test_billing_api_checkout_session_endpoint(billing_test_org):
    org_id, _ = billing_test_org
    client = TestClient(app)

    payload = {
        "organization_id": org_id,
        "email": "cfo@alphafreight.com",
        "payment_type": "BOOSTER_PACK",
        "booster_pack_id": "starter_booster",
        "slips_count": 250,
        "amount_ghs": 300.0,
    }
    resp = client.post("/api/v1/billing/checkout-session", json=payload)
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "success"
    assert "authorization_url" in data
    assert "reference" in data
