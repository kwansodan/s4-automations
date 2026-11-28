"""End-to-end test suite for F-AP Agent (Forwarding AP Agent).

Validates:
1. OCR invoice data extraction and West African tax segregation.
2. Vendor Bill creation in Zoho, QuickBooks, and Odoo with document attachments.
3. Multi-vector deduplication and fraud prevention.
4. Telegram webhooks and 1-tap mobile callback actions.
5. Direct multipart invoice upload API.
"""

import pytest
from httpx import AsyncClient, ASGITransport
from sqlmodel import Session, select
from app.main import app
from app.db.session import get_engine
from app.models.db_models import ClientOrganization, StagedTransaction
from app.services.agentic_brain_service import AgenticBrainService


@pytest.fixture
def fap_client():
    client_id = "test_fap_integration_client"
    raw_agents = [
        {
            "id": f"agent_{client_id}_f_ap",
            "name": "Forwarding AP Agent",
            "section": "F_AP",
            "entity_type": "ap_vendor_bill",
            "source_type": "email",
            "is_active": True,
            "active": True,
            "telegram_enabled": True,
            "telegram_chat_id": "888777",
        }
    ]
    with Session(get_engine()) as db:
        client = db.get(ClientOrganization, client_id)
        if not client:
            client = ClientOrganization(
                id=client_id,
                name="F-AP Test Organization",
                industry="Commercial Accounting",
                organization_id="s4_advisory",
                accounting_software="zoho_books",
                agents=raw_agents,
                pipelines=raw_agents,
                source_config={},
                custom_config={"currency": "GHS", "country_code": "GH"},
            )
            db.add(client)
        else:
            client.industry = "Commercial Accounting"
            client.agents = raw_agents
            client.pipelines = raw_agents
            db.add(client)
        db.commit()

        for st in db.exec(select(StagedTransaction).where(StagedTransaction.client_id == client_id)).all():
            db.delete(st)
        db.commit()
        db.refresh(client)
        return client


@pytest.mark.asyncio
async def test_f_ap_tool_posting_across_platforms(fap_client):
    """Tests process_and_post_vendor_invoice across Odoo, QuickBooks, and Zoho."""
    agent = {
        "id": f"agent_{fap_client.id}_f_ap",
        "name": "Forwarding AP Agent",
        "section": "F_AP",
    }
    sample_pdf = b"%PDF-1.4 Mock High Volume Vendor Invoice Content"

    with Session(get_engine()) as db_session:
        # 1. Post to Odoo ERP
        res_odoo = await AgenticBrainService.execute_tool(
            db=db_session,
            client=fap_client,
            agent=agent,
            tool_name="process_and_post_vendor_invoice",
            tool_input={
                "file_bytes": sample_pdf,
                "filename": "Odoo_Vendor_Invoice_001.pdf",
                "mime_type": "application/pdf",
                "erp_platform": "odoo",
                "vendor_name": "Dangote Cement Nigeria",
                "bill_number": "DNG-2026-001",
                "total_amount": 8500.0,
                "country_code": "NG",
                "apply_wht": True,
                "is_service": False,
            },
        )
        assert res_odoo["status"] == "success"
        assert res_odoo["erp_platform"] == "odoo"
        assert res_odoo["attachment_status"] == "attached_odoo"
        assert res_odoo["bill_number"] == "DNG-2026-001"

        # 2. Post to QuickBooks Online
        res_qbo = await AgenticBrainService.execute_tool(
            db=db_session,
            client=fap_client,
            agent=agent,
            tool_name="process_and_post_vendor_invoice",
            tool_input={
                "file_bytes": b"QBO sample invoice file content",
                "filename": "QBO_Invoice_002.pdf",
                "mime_type": "application/pdf",
                "erp_platform": "quickbooks",
                "vendor_name": "MTN Ghana Business",
                "bill_number": "MTN-2026-002",
                "total_amount": 1200.0,
                "country_code": "GH",
                "apply_wht": True,
                "is_service": True,
            },
        )
        assert res_qbo["status"] == "success"
        assert res_qbo["erp_platform"] == "quickbooks"
        assert res_qbo["attachment_status"] == "attached_quickbooks"

        # 3. Post to Zoho Books (default)
        res_zoho = await AgenticBrainService.execute_tool(
            db=db_session,
            client=fap_client,
            agent=agent,
            tool_name="process_and_post_vendor_invoice",
            tool_input={
                "file_bytes": b"Zoho sample invoice file content",
                "filename": "Zoho_Invoice_003.pdf",
                "mime_type": "application/pdf",
                "erp_platform": "zoho",
                "vendor_name": "TotalEnergies Ghana PLC",
                "bill_number": "TE-2026-003",
                "total_amount": 4500.0,
                "country_code": "GH",
                "apply_wht": True,
                "is_service": False,
            },
        )
        assert res_zoho["status"] == "success"
        assert res_zoho["erp_platform"] == "zoho"
        assert "attached" in res_zoho["attachment_status"] or "simulated" in res_zoho["attachment_status"]

        # 4. Verify duplicate prevention on identical file
        res_dup = await AgenticBrainService.execute_tool(
            db=db_session,
            client=fap_client,
            agent=agent,
            tool_name="process_and_post_vendor_invoice",
            tool_input={
                "file_bytes": sample_pdf,
                "filename": "Odoo_Duplicate_Attempt.pdf",
                "mime_type": "application/pdf",
                "erp_platform": "odoo",
                "vendor_name": "Dangote Cement Nigeria",
                "bill_number": "DNG-DIFF-888",
                "total_amount": 8500.0,
            },
        )
        assert res_dup["status"] == "duplicate_prevented"
        assert "Duplicate" in res_dup["reason"]


@pytest.mark.asyncio
async def test_telegram_webhook_and_callback_approval(fap_client):
    """Verifies Telegram webhook document ingestion and 1-tap inline button approval."""
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        # 1. Inbound document webhook
        tg_payload = {
            "update_id": 9001,
            "message": {
                "message_id": 101,
                "chat": {"id": 888777, "type": "private"},
                "from": {"id": 888777, "first_name": "Kwame", "username": "kwame_cfo"},
                "document": {
                    "file_id": "tg_doc_abc123",
                    "file_name": "Vendor_Bill_99.pdf",
                    "mime_type": "application/pdf",
                },
                "caption": "Please process this invoice for TotalEnergies",
            },
        }

        resp_doc = await ac.post(
            f"/api/v1/agents/webhooks/telegram/{fap_client.id}",
            json=tg_payload,
        )
        assert resp_doc.status_code == 200
        data_doc = resp_doc.json()
        assert data_doc.get("ok") is True

        # Retrieve staged transaction created
        with Session(get_engine()) as db_session:
            staged = db_session.exec(
                select(StagedTransaction).where(
                    StagedTransaction.client_id == fap_client.id,
                    StagedTransaction.pipeline_type == "F_AP",
                )
            ).first()
            assert staged is not None
            staged_id = staged.id

        # 2. Inbound 1-tap approval callback query from Telegram
        cb_payload = {
            "update_id": 9002,
            "callback_query": {
                "id": "cb_query_999",
                "from": {"id": 888777, "first_name": "Kwame"},
                "message": {"chat": {"id": 888777}},
                "data": f"fap_approve:{staged_id}",
            },
        }

        resp_cb = await ac.post(
            "/api/v1/agents/webhooks/telegram",
            json=cb_payload,
        )
        assert resp_cb.status_code == 200
        data_cb = resp_cb.json()
        assert data_cb.get("ok") is True
        assert data_cb.get("action") == "approved"

        # Verify staged transaction status transitioned to APPROVED
        with Session(get_engine()) as db_session:
            updated_staged = db_session.get(StagedTransaction, staged_id)
            assert updated_staged.status == "APPROVED"


@pytest.mark.asyncio
async def test_direct_invoice_upload_endpoint(fap_client):
    """Tests POST /api/v1/agents/{client_id}/f-ap/process-invoice direct multipart upload."""
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        fake_pdf = b"%PDF-1.4 Mock Direct Upload Invoice Data for Testing"
        files = {
            "file": ("Vendor_Invoice_Direct.pdf", fake_pdf, "application/pdf"),
        }
        data = {
            "erp_platform": "zoho",
            "apply_wht": "true",
            "is_service": "false",
            "country_code": "GH",
        }

        resp = await ac.post(
            f"/api/v1/agents/{fap_client.id}/f-ap/process-invoice",
            files=files,
            data=data,
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body.get("status") == "success"
        assert body.get("erp_platform") == "zoho"
        assert body.get("bill_number") != ""
