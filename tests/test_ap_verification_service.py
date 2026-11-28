"""Unit test suite for APVerificationService (West African statutory taxes, WHT, deduplication, bank fraud)."""

import pytest
from app.services.ap_verification_service import APVerificationService
from app.models.db_models import StagedTransaction
from datetime import datetime, timezone


def test_compute_ghana_taxes_and_wht():
    """Validates Ghana statutory tax calculation (NHIL 2.5%, GETFund 2.5%, COVID 1%, VAT 15%, WHT 3% goods / 5% services)."""
    subtotal = 1000.0

    # Goods with TIN (3% WHT)
    res_goods = APVerificationService.compute_west_african_taxes_and_wht(
        country_code="GH",
        subtotal=subtotal,
        is_service=False,
        vendor_has_tin=True,
        apply_wht=True,
    )
    assert res_goods["country_code"] == "GH"
    assert res_goods["subtotal"] == 1000.0
    assert res_goods["taxes"]["NHIL"] == 25.0
    assert res_goods["taxes"]["GETFund"] == 25.0
    assert res_goods["taxes"]["COVID-19"] == 10.0
    # VAT base = 1000 + 60 = 1060; VAT 15% = 159.0
    assert res_goods["taxes"]["VAT"] == 159.0
    assert res_goods["total_tax"] == 219.0
    assert res_goods["gross_total"] == 1219.0
    assert res_goods["wht_applicable"] is True
    assert res_goods["wht_rate_percent"] == 3.0
    assert res_goods["wht_amount"] == 30.0
    assert res_goods["net_payable"] == 1189.0

    # Services with TIN (5% WHT)
    res_services = APVerificationService.compute_west_african_taxes_and_wht(
        country_code="GH",
        subtotal=subtotal,
        is_service=True,
        vendor_has_tin=True,
        apply_wht=True,
    )
    assert res_services["wht_rate_percent"] == 5.0
    assert res_services["wht_amount"] == 50.0
    assert res_services["net_payable"] == 1169.0

    # Services without TIN (7.5% WHT penalty rate)
    res_no_tin = APVerificationService.compute_west_african_taxes_and_wht(
        country_code="GH",
        subtotal=subtotal,
        is_service=True,
        vendor_has_tin=False,
        apply_wht=True,
    )
    assert res_no_tin["wht_rate_percent"] == 7.5
    assert res_no_tin["wht_amount"] == 75.0
    assert res_no_tin["net_payable"] == 1144.0


def test_compute_nigeria_taxes_and_wht():
    """Validates Nigeria statutory tax calculation (VAT 7.5%, WHT 5% goods / 10% services)."""
    subtotal = 10000.0

    res = APVerificationService.compute_west_african_taxes_and_wht(
        country_code="NG",
        subtotal=subtotal,
        is_service=True,
        vendor_has_tin=True,
        apply_wht=True,
    )
    assert res["country_code"] == "NG"
    assert res["taxes"]["VAT"] == 750.0
    assert res["gross_total"] == 10750.0
    assert res["wht_rate_percent"] == 10.0
    assert res["wht_amount"] == 1000.0
    assert res["net_payable"] == 9750.0


def test_compute_ohada_taxes_and_wht():
    """Validates OHADA/UEMOA statutory tax calculation (TVA 18%, WHT 5% services / 2% goods)."""
    subtotal = 50000.0

    res = APVerificationService.compute_west_african_taxes_and_wht(
        country_code="CI",
        subtotal=subtotal,
        is_service=False,
        vendor_has_tin=True,
        apply_wht=True,
    )
    assert res["country_code"] == "CI"
    assert res["taxes"]["TVA"] == 9000.0
    assert res["gross_total"] == 59000.0
    assert res["wht_rate_percent"] == 2.0
    assert res["wht_amount"] == 1000.0
    assert res["net_payable"] == 58000.0


def test_multi_vector_duplicate_detection():
    """Verifies that duplicate documents, bill numbers, and amounts are prevented."""
    from sqlmodel import Session, select
    from app.db.session import get_engine
    from app.models.db_models import ClientOrganization

    sample_bytes = b"Sample Invoice Binary PDF Data"
    file_hash = APVerificationService.calculate_file_hash(sample_bytes)
    client_id = "test_fap_dedup_client"

    with Session(get_engine()) as db_session:
        client = db_session.get(ClientOrganization, client_id)
        if not client:
            client = ClientOrganization(id=client_id, name="Test Dedup Client", organization_id="s4_advisory", industry="Commercial Accounting")
            db_session.add(client)
            db_session.commit()

        # Clean existing test records
        for old in db_session.exec(select(StagedTransaction).where(StagedTransaction.client_id == client_id)).all():
            db_session.delete(old)
        db_session.commit()

        # Insert existing processed record
        existing = StagedTransaction(
            client_id=client_id,
            batch_id="batch_fap_dedup_001",
            transaction_date="2026-11-28",
            item_or_description="Vendor Bill: TotalEnergies Ghana PLC",
            source_file_name="invoice_nov2026.pdf",
            pipeline_type="F_AP",
            total_amount=4500.0,
            status="INVOICED",
            accounting_ref_id="bill_12345",
            confidence_score=0.95,
            created_at=datetime.now(timezone.utc),
            metadata_json={
                "vendor_name": "TotalEnergies Ghana PLC",
                "bill_number": "INV-2026-001",
                "file_hash": file_hash,
            },
        )
        db_session.add(existing)
        db_session.commit()

        # Vector 1: SHA-256 duplicate match
        is_dup1, reason1, _ = APVerificationService.check_duplicate_bill(
            db=db_session,
            client_id=client_id,
            vendor_name="Other Vendor Name",
            bill_number="DIFF-999",
            total_amount=999.0,
            file_bytes=sample_bytes,
        )
        assert is_dup1 is True
        assert "Duplicate invoice document" in reason1

        # Vector 2: Normalized vendor and bill number match
        is_dup2, reason2, _ = APVerificationService.check_duplicate_bill(
            db=db_session,
            client_id=client_id,
            vendor_name="Total Energies Ghana",
            bill_number="inv 2026 001",
            total_amount=1200.0,
            file_bytes=b"Completely different bytes",
        )
        assert is_dup2 is True
        assert "Duplicate bill number" in reason2

        # Non-duplicate should pass cleanly
        is_dup3, reason3, _ = APVerificationService.check_duplicate_bill(
            db=db_session,
            client_id=client_id,
            vendor_name="MTN Ghana Business",
            bill_number="MTN-8888",
            total_amount=250.0,
            file_bytes=b"Fresh new invoice",
        )
        assert is_dup3 is False
        assert reason3 == ""


def test_vendor_bank_detail_verification():
    """Verifies bank account and MoMo detail fraud detection."""
    master_profile = {
        "bank_name": "Ecobank Ghana",
        "bank_account_number": "001122334455",
        "momo_number": "0244112233",
    }

    # Verified match
    v_ok = APVerificationService.verify_vendor_bank_details(
        extracted_bank="Ecobank",
        extracted_account_num="0011-2233-4455",
        extracted_momo=None,
        known_vendor_profile=master_profile,
    )
    assert v_ok["status"] == "VERIFIED"
    assert v_ok["requires_review"] is False

    # Mismatch alert (fraud risk)
    v_alert = APVerificationService.verify_vendor_bank_details(
        extracted_bank="Absa Bank",
        extracted_account_num="998877665544",
        extracted_momo=None,
        known_vendor_profile=master_profile,
    )
    assert v_alert["status"] == "MISMATCH_ALERT"
    assert v_alert["requires_review"] is True
    assert "mismatch" in v_alert["message"].lower()

    # New account notice
    v_new = APVerificationService.verify_vendor_bank_details(
        extracted_bank="CalBank",
        extracted_account_num="12345678",
        extracted_momo=None,
        known_vendor_profile=None,
    )
    assert v_new["status"] in ("UNVERIFIED", "NEW_ACCOUNT_NOTICE")


def test_2_way_po_matching():
    """Verifies purchase order 2-way matching and variance tolerance."""
    po_data = {"po_number": "PO-9001", "total_amount": 1000.0}

    # Within 5% tolerance
    match_ok = APVerificationService.match_purchase_order(
        po_number="PO-9001",
        invoice_total=1030.0,
        po_data=po_data,
        tolerance_percent=5.0,
    )
    assert match_ok["matched"] is True

    # Exceeding tolerance (> 5% and > GHS 50)
    match_fail = APVerificationService.match_purchase_order(
        po_number="PO-9001",
        invoice_total=1250.0,
        po_data=po_data,
        tolerance_percent=5.0,
    )
    assert match_fail["matched"] is False
    assert "variance alert" in match_fail["message"].lower()
