"""Unit test suite for OdooService (JSON-RPC vendor bill creation and ir.attachment archiving)."""

import pytest
from app.services.odoo_service import OdooService


@pytest.mark.asyncio
async def test_odoo_service_authentication_and_vendors():
    """Verifies that OdooService can authenticate and fetch vendors."""
    odoo = OdooService()
    uid = await odoo.authenticate()
    assert uid > 0

    vendors = await odoo.fetch_vendors()
    assert isinstance(vendors, list)
    assert len(vendors) > 0
    assert any("TotalEnergies" in v.get("name", "") for v in vendors)


@pytest.mark.asyncio
async def test_odoo_service_create_vendor_bill_and_attach():
    """Verifies that OdooService creates a vendor bill and attaches original document."""
    odoo = OdooService()

    line_items = [
        {"item_description": "Diesel Fuel Supply (1,000L)", "quantity": 1000, "unit_rate": 14.50},
        {"item_description": "Delivery & Environmental Fee", "quantity": 1, "unit_rate": 250.00},
    ]

    bill_res = await odoo.create_vendor_bill(
        vendor_name="TotalEnergies Ghana PLC",
        bill_number="TE-INV-2026-999",
        invoice_date="2026-11-28",
        line_items=line_items,
        due_date="2026-12-28",
        notes="Urgent generator refuel",
        vendor_tin="C0001234567",
        currency_code="GHS",
    )

    assert bill_res["success"] is True
    assert bill_res["status"] == "draft"
    assert bill_res["platform"] == "Odoo ERP"
    assert bill_res["bill_number"] == "TE-INV-2026-999"
    assert bill_res["total"] == 14750.00
    assert bill_res["bill_id"] != ""

    # Attach document
    sample_pdf = b"%PDF-1.4 Mock Vendor Invoice For TotalEnergies"
    att_res = await odoo.attach_document(
        bill_id=bill_res["bill_id"],
        file_bytes=sample_pdf,
        filename="TotalEnergies_INV_2026_999.pdf",
        mimetype="application/pdf",
    )

    assert att_res["success"] is True
    assert att_res["status"] == "attached"
    assert att_res["res_model"] == "account.move"
    assert att_res["res_id"] == bill_res["bill_id"]
    assert att_res["attachment_id"] != ""
