"""Tests for F-AP Agent commercial readiness, vendor master, and billing."""

import csv
import io
import pytest
from unittest.mock import patch, MagicMock
from fastapi.testclient import TestClient
from sqlmodel import Session, select
from app.main import app
from app.db.session import init_db, get_engine
from app.models.db_models import (
    Organization,
    ClientOrganization,
    ClientVendor,
    MarketingLead,
    EmailSubscriber,
    StagedTransaction,
)
from app.services.auth_service import AuthService
from app.services.paystack_service import PaystackService


@pytest.fixture(autouse=True)
def setup_db():
    init_db()


def test_public_lead_capture_with_interested_agent():
    """Verify lead capture accepts interested_agent and optional company name."""
    client = TestClient(app)
    payload = {
        "full_name": "Ama Osei",
        "email": "ama.osei@oseiconsulting.com",
        "phone_or_whatsapp": "+233201122334",
        "interested_agent": "f-ap",
        "accounting_firm": True,
    }
    with patch("app.services.telegram_service.TelegramService.send_message") as mock_tg:
        mock_tg.return_value = True
        res = client.post("/api/marketing/lead-capture", json=payload)
        assert res.status_code == 200
        data = res.json()
        assert data["success"] is True

    with Session(get_engine()) as db:
        lead = db.exec(select(MarketingLead).where(MarketingLead.email == "ama.osei@oseiconsulting.com")).first()
        assert lead is not None
        assert lead.full_name == "Ama Osei"
        assert lead.metadata_json.get("interested_agent") == "f-ap"


def test_instant_pilot_signup_with_agent_and_fallback_company():
    """Verify instant pilot signup generates inbound email based on interested_agent."""
    client = TestClient(app)
    with Session(get_engine()) as db:
        for existing_org in db.exec(select(Organization).where(Organization.name == "Kwesi Darko Enterprise")).all():
            db.delete(existing_org)
        db.commit()
    payload = {
        "full_name": "Kwesi Darko",
        "email": "kwesi.darko@darkogroup.com",
        "phone_or_whatsapp": "+233244998877",
        "accounting_firm": False,
        "interested_agent": "f-ap",
    }
    with patch("app.services.telegram_service.TelegramService.send_message") as mock_tg:
        mock_tg.return_value = True
        res = client.post("/api/marketing/instant-pilot-signup", json=payload)
        assert res.status_code == 200
        data = res.json()
        assert data["success"] is True
        assert "access_token" in data
        assert "f-ap-kwesi" in data["inbound_email"]
        assert data["organization"]["subscription_status"] == "TRIALING"
        assert data["organization"]["free_slips_remaining"] == 50


def test_agent_checkout_session_initialization():
    """Verify Paystack checkout session defaults amount to GHS 500 for AGENT_SUBSCRIPTION."""
    client = TestClient(app)
    with Session(get_engine()) as db:
        org = db.get(Organization, "test_org_checkout")
        if not org:
            org = Organization(
                id="test_org_checkout",
                name="Test Org Checkout",
                plan_tier="growth",
                contact_email="test.checkout@org.com",
            )
            db.add(org)
            db.commit()

    with patch("app.services.paystack_service.PaystackService.initialize_transaction") as mock_paystack:
        mock_paystack.return_value = {
            "status": "success",
            "authorization_url": "https://checkout.paystack.com/test-ref",
            "access_code": "code_123",
            "reference": "ref_123",
        }

        payload = {
            "organization_id": "test_org_checkout",
            "payment_type": "AGENT_SUBSCRIPTION",
            "agent_template_id": "f-ap",
            "client_id": "test_org_checkout",
            "amount_ghs": 500.0,
        }
        res = client.post("/api/v1/billing/checkout-session", json=payload)
        assert res.status_code == 200
        data = res.json()
        assert data["authorization_url"] == "https://checkout.paystack.com/test-ref"
        mock_paystack.assert_called_once()
        _, kwargs = mock_paystack.call_args
        assert kwargs["amount_ghs"] == 500.0
        assert kwargs["metadata"]["payment_type"] == "AGENT_SUBSCRIPTION"
        assert kwargs["metadata"]["agent_template_id"] == "f-ap"


def test_vendor_master_sync_and_bank_flag():
    """Verify ERP vendor sync flags records with pending bank details."""
    client = TestClient(app)
    admin_token = AuthService._create_token("s4bookkeeping@service4gh.com", role="admin")
    headers = {"Authorization": f"Bearer {admin_token}"}

    with Session(get_engine()) as db:
        # Clean up any leftover vendors for test isolation
        for old_v in db.exec(select(ClientVendor).where(ClientVendor.client_id == "client_vendor_test")).all():
            db.delete(old_v)
        test_client = db.get(ClientOrganization, "client_vendor_test")
        if not test_client:
            test_client = ClientOrganization(
                id="client_vendor_test",
                name="Client Vendor Test Ltd",
                industry="Accounting & Advisory",
                status="active",
                zoho_org_id="zoho_org_test_123",
            )
            db.add(test_client)
        db.commit()

    mock_erp_vendors = [
        {"vendor_name": "Ghacem Cement Depot", "tin": "C00012345", "contact_id": "cnt_1"},
        {"vendor_name": "TotalEnergies Fuel", "tin": "C00067890", "contact_id": "cnt_2"},
    ]

    with patch("app.services.zoho_service.ZohoBooksService.fetch_active_vendors", return_value=mock_erp_vendors):
        res = client.post("/api/v1/clients/client_vendor_test/vendors/sync-from-erp", headers=headers)
        assert res.status_code == 200
        data = res.json()
        assert data["success"] is True
        assert data["synced_count"] == 2
        assert data["pending_bank_count"] == 2

    # Check vendor listing
    res_list = client.get("/api/v1/clients/client_vendor_test/vendors", headers=headers)
    assert res_list.status_code == 200
    list_data = res_list.json()
    assert list_data["total"] == 2
    assert list_data["pending_bank_count"] == 2
    for v in list_data["vendors"]:
        assert v["bank_details_pending"] is True


def test_vendor_bank_details_upsert():
    """Verify updating vendor bank account clears pending bank details flag."""
    client = TestClient(app)
    admin_token = AuthService._create_token("s4bookkeeping@service4gh.com", role="admin")
    headers = {"Authorization": f"Bearer {admin_token}"}

    with Session(get_engine()) as db:
        # Clean up and seed exactly 2 vendors with pending bank details for isolation
        for old_v in db.exec(select(ClientVendor).where(ClientVendor.client_id == "client_vendor_test")).all():
            db.delete(old_v)
        test_client = db.get(ClientOrganization, "client_vendor_test")
        if not test_client:
            test_client = ClientOrganization(
                id="client_vendor_test",
                name="Client Vendor Test Ltd",
                industry="Accounting & Advisory",
                status="active",
                zoho_org_id="zoho_org_test_123",
            )
            db.add(test_client)
        db.add(ClientVendor(client_id="client_vendor_test", vendor_name="Ghacem Cement Depot"))
        db.add(ClientVendor(client_id="client_vendor_test", vendor_name="TotalEnergies Fuel"))
        db.commit()

    payload = {
        "vendor_name": "Ghacem Cement Depot",
        "bank_name": "Ecobank Ghana",
        "bank_account_number": "1441009876543",
        "bank_branch": "Tema Main",
    }
    res = client.post("/api/v1/clients/client_vendor_test/vendors", headers=headers, json=payload)
    assert res.status_code == 200
    data = res.json()
    assert data["success"] is True
    assert data["vendor"]["bank_account_number"] == "1441009876543"

    # Re-fetch vendor list and verify flag
    res_list = client.get("/api/v1/clients/client_vendor_test/vendors", headers=headers)
    list_data = res_list.json()
    assert list_data["pending_bank_count"] == 1
    ghacem = next(v for v in list_data["vendors"] if v["vendor_name"] == "Ghacem Cement Depot")
    assert ghacem["bank_details_pending"] is False


def test_vendor_csv_import_and_template():
    """Verify CSV template download and CSV bulk import."""
    client = TestClient(app)
    admin_token = AuthService._create_token("s4bookkeeping@service4gh.com", role="admin")
    headers = {"Authorization": f"Bearer {admin_token}"}

    with Session(get_engine()) as db:
        test_client = db.get(ClientOrganization, "client_vendor_test")
        if not test_client:
            test_client = ClientOrganization(
                id="client_vendor_test",
                name="Client Vendor Test Ltd",
                industry="Accounting & Advisory",
                status="active",
                zoho_org_id="zoho_org_test_123",
            )
            db.add(test_client)
            db.commit()

    # 1. Download template
    res_tpl = client.get("/api/v1/clients/client_vendor_test/vendors/template-csv", headers=headers)
    assert res_tpl.status_code == 200
    assert "vendor_name" in res_tpl.text
    assert "account_number" in res_tpl.text
    assert "tin_number" in res_tpl.text

    # 2. Bulk import CSV
    csv_content = (
        "vendor_name,tin,bank_name,bank_account_number,bank_branch,momo_number\n"
        "Bollore Transport,C00099999,Stanbic Bank,9040001234567,Airport City,\n"
        "Local Artisan Supplies,C00088888,,,,,0244001122\n"
    )
    res_import = client.post(
        "/api/v1/clients/client_vendor_test/vendors/import-csv",
        headers=headers,
        json={"csv_content": csv_content},
    )
    assert res_import.status_code == 200
    import_data = res_import.json()
    assert import_data["success"] is True
    assert import_data["imported_count"] == 2


def test_gra_wht_monthly_schedule_export():
    """Verify GRA Withholding Tax Schedule under Act 896 CSV export."""
    client = TestClient(app)
    admin_token = AuthService._create_token("s4bookkeeping@service4gh.com", role="admin")
    headers = {"Authorization": f"Bearer {admin_token}"}

    with Session(get_engine()) as db:
        test_client = db.get(ClientOrganization, "client_vendor_test")
        if not test_client:
            test_client = ClientOrganization(
                id="client_vendor_test",
                name="Client Vendor Test Ltd",
                industry="Accounting & Advisory",
                status="active",
                zoho_org_id="zoho_org_test_123",
            )
            db.add(test_client)
            db.commit()

        # Create staged AP transaction with WHT
        tx = StagedTransaction(
            client_id="client_vendor_test",
            batch_id="batch_wht_001",
            pipeline_type="AP",
            entity_type="ap_vendor_bill",
            transaction_date="2026-01-15",
            source_file_name="test_bill.pdf",
            item_or_description="Legal & Professional Advisory Services",
            total_amount=10000.0,
            status="APPROVED",
            metadata_json={
                "vendor_name": "Ghacem Cement Depot",
                "vendor_tin": "C00012345",
                "invoice_number": "BILL-TEST-2026-001",
                "tax_breakdown": {
                    "wht_applicable": True,
                    "wht_rate": 0.05,
                    "wht_amount": 500.0,
                    "wht_nature": "Supply of Services",
                },
            },
        )
        db.add(tx)
        db.commit()

    res = client.get("/api/v1/clients/client_vendor_test/reports/wht-schedule?month=2026-01", headers=headers)
    assert res.status_code == 200
    assert "text/csv" in res.headers["content-type"]
    reader = csv.reader(io.StringIO(res.text))
    rows = list(reader)
    assert len(rows) >= 6

    # Locate table header
    header_idx = next(i for i, r in enumerate(rows) if len(r) > 1 and "Vendor TIN" in r)
    header = rows[header_idx]
    assert "Vendor TIN" in header
    assert "Gross Bill Amount (GHS)" in header
    assert "WHT Deducted (GHS)" in header
    assert "Net Paid to Vendor (GHS)" in header

    # Check row data
    data_row = rows[header_idx + 1]
    assert "Ghacem Cement Depot" in data_row[1]
    assert "C00012345" in data_row[2]
    assert "10,000.00" in data_row[6]
    assert "500.00" in data_row[8]
    assert "9,500.00" in data_row[9]
