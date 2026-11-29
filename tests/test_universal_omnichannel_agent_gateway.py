"""Integration and unit tests for Universal Omni-Channel Agent Gateway,
Mailjet Subdomain Parse, Space-Aware Telegram, Vendor Master DB, and Admin Stock Catalog."""

import pytest
from unittest.mock import AsyncMock, patch
from sqlmodel import Session, select

from app.db.session import get_engine
from app.models.db_models import (
    ClientOrganization,
    ClientVendor,
    TelegramSpaceBinding,
    AgentMessage,
    AuditLog,
    StagedTransaction,
)
from app.services.agent_comms_service import AgentCommsService
from app.services.agentic_brain_service import AgenticBrainService
from app.api.v1.admin import STOCK_AGENT_CATALOG, DeployAgentPayload, ImportVendorsCsvPayload


@pytest.fixture
def omni_gateway_fixture():
    """Sets up a test client with approved vendor master and initial state."""
    client_id = "omni_test_client"
    with Session(get_engine()) as db:
        # Clean previous test records
        for v in db.exec(select(ClientVendor).where(ClientVendor.client_id == client_id)).all():
            db.delete(v)
        for b in db.exec(select(TelegramSpaceBinding).where(TelegramSpaceBinding.client_id == client_id)).all():
            db.delete(b)
        for msg in db.exec(select(AgentMessage).where(AgentMessage.client_id == client_id)).all():
            db.delete(msg)
        for log in db.exec(select(AuditLog).where(AuditLog.client_id == client_id)).all():
            db.delete(log)
        for st in db.exec(select(StagedTransaction).where(StagedTransaction.client_id == client_id)).all():
            db.delete(st)

        client = db.get(ClientOrganization, client_id)
        if not client:
            client = ClientOrganization(
                id=client_id,
                name="Omni Gateway Client Ltd",
                industry="Accounting & Advisory",
                currency="GHS",
                status="active",
                custom_config={
                    "telegram_config": {"default_chat_id": "-10099887766"},
                },
                agents=[
                    {
                        "id": "agent_omni_f_ap",
                        "name": "Omni F-AP Agent",
                        "section": "F_AP",
                        "agent_email": "omni-test-client.f-ap@agents.service4gh.com",
                        "is_active": True,
                    },
                    {
                        "id": "agent_omni_ar",
                        "name": "Omni Daily AR Agent",
                        "section": "AR",
                        "agent_email": "omni-test-client.ar@agents.service4gh.com",
                        "is_active": True,
                    },
                ],
            )
            db.add(client)
        else:
            client.agents = [
                {
                    "id": "agent_omni_f_ap",
                    "name": "Omni F-AP Agent",
                    "section": "F_AP",
                    "agent_email": "omni-test-client.f-ap@agents.service4gh.com",
                    "is_active": True,
                },
                {
                    "id": "agent_omni_ar",
                    "name": "Omni Daily AR Agent",
                    "section": "AR",
                    "agent_email": "omni-test-client.ar@agents.service4gh.com",
                    "is_active": True,
                },
            ]
            db.add(client)

        # Seed approved vendor with genuine bank account
        vendor = ClientVendor(
            client_id=client_id,
            vendor_name="Trusted Supplies Ltd",
            tin_number="C0099887711",
            bank_name="Ecobank Ghana",
            bank_branch="Ridge",
            account_number="144100998877",
            account_name="Trusted Supplies Ltd",
            momo_number="0244001122",
            momo_network="MTN",
            default_wht_rate=0.03,
            payment_terms="Net 14",
            contact_email="billing@trustedsupplies.com",
            contact_phone="+233244001122",
            preferred_channel="TELEGRAM",
            telegram_chat_id="-10055443322",
            status="APPROVED",
        )
        db.add(vendor)
        db.commit()

    return client_id


def test_stock_agent_catalog_definition():
    """Verifies that the stock agent catalog contains all 5 specialized agents with capabilities."""
    assert len(STOCK_AGENT_CATALOG) == 5
    template_ids = [t["template_id"] for t in STOCK_AGENT_CATALOG]
    assert "f-ap" in template_ids
    assert "ar" in template_ids
    assert "bank-recon" in template_ids
    assert "gl-accountant" in template_ids
    assert "financial-reporting" in template_ids

    fap = next(t for t in STOCK_AGENT_CATALOG if t["template_id"] == "f-ap")
    assert fap["section"] == "AP"
    assert fap["requires_vendor_master"] is True
    assert "process_and_post_vendor_invoice" in fap["default_tools"]


def test_resolve_agent_by_virtual_subdomain_and_plus_addressing(omni_gateway_fixture):
    """Verifies virtual subdomain email parsing and plus-addressing resolution."""
    client_id = omni_gateway_fixture
    with Session(get_engine()) as db:
        # 1. Standard virtual subdomain address: {client-slug}.{agent-slug}@agents.service4gh.com
        client, agent = AgentCommsService.resolve_agent_by_email(
            session=db,
            recipient_email="omni-test-client.f-ap@agents.service4gh.com",
        )
        assert client.id == client_id
        assert str(agent.get("section", "")).upper() in ("F_AP", "AP")

        # 2. Plus-addressed email: omni-test-client.f-ap+urgent-invoice@agents.service4gh.com
        client2, agent2 = AgentCommsService.resolve_agent_by_email(
            session=db,
            recipient_email="omni-test-client.f-ap+urgent-invoice@agents.service4gh.com",
        )
        assert client2.id == client_id
        assert agent2.get("id") == agent.get("id")

        # 3. Daily AR agent virtual address
        client3, agent3 = AgentCommsService.resolve_agent_by_email(
            session=db,
            recipient_email="omni-test-client.ar@agents.service4gh.com",
        )
        assert client3.id == client_id
        assert str(agent3.get("section", "")).upper() == "AR"


def test_telegram_space_binding_resolution(omni_gateway_fixture):
    """Verifies that Telegram space bindings correctly enforce Segregation of Duties."""
    client_id = omni_gateway_fixture
    with Session(get_engine()) as db:
        # Register a VENDOR_SPACE binding
        v_binding = TelegramSpaceBinding(
            client_id=client_id,
            chat_id="-10099881122",
            space_type="VENDOR_SPACE",
            space_title="ANR Vendor Submissions Space",
            is_active=True,
        )
        db.add(v_binding)

        # Register an INTERNAL_CONTROLLER_SPACE binding
        c_binding = TelegramSpaceBinding(
            client_id=client_id,
            chat_id="-10099883344",
            space_type="INTERNAL_CONTROLLER_SPACE",
            space_title="ANR Finance Controllers Space",
            is_active=True,
        )
        db.add(c_binding)
        db.commit()

        # Resolve vendor space -> should resolve to F-AP Agent
        client_v, agent_v = AgentCommsService.resolve_agent_by_telegram(
            session=db,
            chat_id="-10099881122",
            message_text="Submitting invoice INV-2026-99",
        )
        assert client_v.id == client_id
        assert str(agent_v.get("section", "")).upper() in ("F_AP", "AP")

        # Resolve controller space -> should also resolve properly
        client_c, agent_c = AgentCommsService.resolve_agent_by_telegram(
            session=db,
            chat_id="-10099883344",
            message_text="Status of month-end close",
        )
        assert client_c.id == client_id


@pytest.mark.asyncio
async def test_vendor_bank_fraud_shield_mismatch(omni_gateway_fixture):
    """Verifies that an invoice listing a mismatched bank account is blocked by the bank fraud shield."""
    client_id = omni_gateway_fixture
    with Session(get_engine()) as db:
        client = db.get(ClientOrganization, client_id)
        f_ap_agent = next(a for a in client.agents if str(a.get("section", "")).upper() in ("F_AP", "AP"))

        # Invoice with mismatched bank account number (attack / spoofing attempt)
        fraudulent_args = {
            "vendor_name": "Trusted Supplies Ltd",
            "bill_number": "INV-2026-FRAUD-01",
            "bill_date": "2026-11-29",
            "total_amount": 4500.0,
            "bank_name": "Ecobank Ghana",
            "bank_account_number": "999999999999",  # Does NOT match 144100998877 in ClientVendor
            "erp_platform": "zoho",
            "sender_email": "attacker@compromised-domain.com",
        }

        # Mock OCR extraction to return the fraudulent bank details
        with patch("app.services.ocr_service.GeminiOCRService.extract_vendor_bill") as mock_ocr:
            from app.models.schemas import OCRAPBillExtraction, OCRAPBillItem
            mock_ocr.return_value = OCRAPBillExtraction(
                vendor_name="Trusted Supplies Ltd",
                bill_number="INV-2026-FRAUD-01",
                bill_date="2026-11-29",
                currency="GHS",
                total_amount=4500.0,
                bank_name="Ecobank Ghana",
                bank_account_number="999999999999",
                items=[OCRAPBillItem(item_description="Office Stationery", quantity=1.0, unit_rate=4500.0, amount=4500.0)],
            )

            res = await AgenticBrainService.execute_tool(
                db=db,
                client=client,
                agent=f_ap_agent,
                tool_name="process_and_post_vendor_invoice",
                tool_input=fraudulent_args,
            )

            assert res.get("status") == "CRITICAL_BANK_FRAUD_RISK"
            assert "bank fraud risk" in res.get("message", "").lower()
            assert res.get("bank_check", {}).get("status") == "MISMATCH_ALERT"

            # Check audit trail
            audit_log = db.exec(
                select(AuditLog)
                .where(AuditLog.client_id == client_id, AuditLog.action == "CRITICAL_BANK_FRAUD_RISK_BLOCKED")
            ).first()
            assert audit_log is not None


@pytest.mark.asyncio
async def test_party_elected_channel_routing(omni_gateway_fixture):
    """Verifies that replies to a party that elected Telegram are dispatched via Telegram."""
    client_id = omni_gateway_fixture
    with Session(get_engine()) as db:
        client = db.get(ClientOrganization, client_id)
        f_ap_agent = next(a for a in client.agents if str(a.get("section", "")).upper() in ("F_AP", "AP"))

        # Sender is the trusted vendor who elected TELEGRAM
        with patch("app.services.telegram_service.TelegramService.send_message", new_callable=AsyncMock) as mock_tg:
            mock_tg.return_value = {"ok": True, "result": {"message_id": 12345}}

            res = await AgentCommsService.process_inbound_agent_message(
                session=db,
                client=client,
                agent=f_ap_agent,
                channel="EMAIL",
                sender_address="billing@trustedsupplies.com",
                recipient_address="omni-test-client.f-ap@agents.service4gh.com",
                body_text="What is the payment status of our approved invoices?",
                subject="Payment inquiry",
                send_external_reply=True,
            )

            assert res.get("success") is True
            # Telegram should be called because Trusted Supplies Ltd has preferred_channel = "TELEGRAM"
            assert mock_tg.called
            call_chat_id = mock_tg.call_args[1].get("chat_id")
            assert call_chat_id == "-10055443322"
