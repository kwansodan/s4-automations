"""Tests for Public OCR Sandbox and Instant Self-Serve Pilot Onboarding."""

import pytest
from fastapi.testclient import TestClient
from app.main import app
from app.db.session import init_db
from app.services.auth_service import AuthService


@pytest.fixture(autouse=True)
def setup_db():
    init_db()


def test_public_sandbox_ocr_cement_sample():
    client = TestClient(app)
    res = client.post("/api/marketing/sandbox-ocr", json={"sample_type": "cement"})
    assert res.status_code == 200
    data = res.json()
    assert data["success"] is True
    assert "Northstar" in data["vendor_name"]
    assert data["subtotal_ghs"] > 0
    assert "VAT / Sales Tax (10%)" in data["tax_breakdown"]
    assert data["total_amount_ghs"] > data["subtotal_ghs"]
    assert len(data["line_items"]) >= 2
    assert "F-AP parsed this" in data["conversion_callout"]


def test_public_sandbox_ocr_fuel_sample():
    client = TestClient(app)
    res = client.post("/api/marketing/sandbox-ocr", json={"sample_type": "fuel"})
    assert res.status_code == 200
    data = res.json()
    assert data["success"] is True
    assert "Atlas Cloud" in data["vendor_name"]
    assert data["subtotal_ghs"] == 3420.0
    assert data["total_amount_ghs"] == 3762.0
    assert data["processing_seconds"] > 0


def test_public_sandbox_ocr_logistics_sample():
    client = TestClient(app)
    res = client.post("/api/marketing/sandbox-ocr", json={"sample_type": "logistics"})
    assert res.status_code == 200
    data = res.json()
    assert data["success"] is True
    assert "Meridian Global Freight" in data["vendor_name"]
    assert data["wht_applicable"] is True
    assert data["wht_amount_ghs"] > 0


def test_instant_pilot_signup_self_serve():
    client = TestClient(app)
    payload = {
        "full_name": "Kofi Mensah",
        "email": "kofi.mensah@ghanafreight.com",
        "company_name": "Ghana Freight & Logistics Ltd",
        "phone_or_whatsapp": "+233244112233",
        "accounting_firm": False,
        "primary_accounting_software": "zoho_books",
        "industry": "Haulage & Logistics",
        "client_count_estimate": "1",
    }
    res = client.post("/api/marketing/instant-pilot-signup", json=payload)
    assert res.status_code == 200
    data = res.json()
    assert data["success"] is True
    assert "access_token" in data
    assert data["organization"]["subscription_status"] == "TRIALING"
    assert data["organization"]["free_slips_remaining"] == 50
    assert "ap-ghanafreight" in data["inbound_email"]

    # Validate issued session token
    user = AuthService.validate_token(data["access_token"])
    assert user is not None
    assert user["email"] == "kofi.mensah@ghanafreight.com"
