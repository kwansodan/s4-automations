"""Integration tests for Inbound Email Triage, Loop Prevention, and Security Shield."""

import pytest
from unittest.mock import AsyncMock, patch
from sqlmodel import Session, select

from app.db.session import get_engine
from app.models.db_models import ClientOrganization, AgentMessage, AuditLog
from app.services.agent_comms_service import AgentCommsService
from app.services.telegram_service import TelegramService


@pytest.fixture
def triage_test_setup():
    """Sets up a test client with F-AP agent and configured Telegram chat."""
    client_id = "triage_shield_client"
    with Session(get_engine()) as db:
        # Clean previous test records
        for msg in db.exec(select(AgentMessage).where(AgentMessage.client_id == client_id)).all():
            db.delete(msg)
        for log in db.exec(select(AuditLog).where(AuditLog.client_id == client_id)).all():
            db.delete(log)

        client = db.get(ClientOrganization, client_id)
        if not client:
            client = ClientOrganization(
                id=client_id,
                name="Triage Shield Client Ltd",
                industry="Accounting & Advisory",
                currency="GHS",
                status="active",
                custom_config={
                    "telegram_config": {
                        "default_chat_id": "123456789",
                        "chat_id": "123456789",
                    },
                    "approved_vendor_whitelist": ["Stanbic Supplies", "Acme Hardware Ltd"],
                },
                agents=[
                    {
                        "id": "agent_triage_f_ap",
                        "name": "Triage F-AP Agent",
                        "section": "F_AP",
                        "agent_email": "triage-shield-client.fap@agents.service4gh.com",
                        "is_active": True,
                    }
                ],
            )
            db.add(client)
        else:
            client.custom_config = {
                "telegram_config": {
                    "default_chat_id": "123456789",
                    "chat_id": "123456789",
                },
                "approved_vendor_whitelist": ["Stanbic Supplies", "Acme Hardware Ltd"],
            }
            client.agents = [
                {
                    "id": "agent_triage_f_ap",
                    "name": "Triage F-AP Agent",
                    "section": "F_AP",
                    "agent_email": "triage-shield-client.fap@agents.service4gh.com",
                    "is_active": True,
                }
            ]
            db.add(client)
        db.commit()
        db.refresh(client)
        agent = client.agents[0]
        return client, agent


@pytest.mark.asyncio
async def test_triage_suppress_bounce_and_prevent_loop(triage_test_setup):
    client, agent = triage_test_setup

    with Session(get_engine()) as db:
        res = await AgentCommsService.process_inbound_agent_message(
            session=db,
            client=client,
            agent=agent,
            channel="EMAIL",
            sender_address="mailer-daemon@googlemail.com",
            recipient_address=agent["agent_email"],
            subject="Delivery Status Notification (Failure)",
            body_text="Your message could not be delivered to the recipient.",
            headers={"Auto-Submitted": "auto-replied"},
            send_external_reply=True,
        )

        assert res["status"] == "SUPPRESSED_LOOP"
        assert res["reply_text"] == ""

        # Verify no outbound email was recorded
        outbound = db.exec(
            select(AgentMessage).where(
                AgentMessage.client_id == client.id,
                AgentMessage.direction == "OUTBOUND",
                AgentMessage.recipient_address == "mailer-daemon@googlemail.com",
            )
        ).all()
        assert len(outbound) == 0

        # Verify audit log
        audit = db.exec(
            select(AuditLog).where(
                AuditLog.client_id == client.id,
                AuditLog.action == "BOUNCE_LOOP_PREVENTED",
            )
        ).first()
        assert audit is not None


@pytest.mark.asyncio
async def test_triage_bec_bank_modification_alert_and_notice(triage_test_setup):
    client, agent = triage_test_setup

    with patch.object(TelegramService, "send_bec_fraud_alert", new_callable=AsyncMock) as mock_tg:
        mock_tg.return_value = {"ok": True}

        with Session(get_engine()) as db:
            res = await AgentCommsService.process_inbound_agent_message(
                session=db,
                client=client,
                agent=agent,
                channel="EMAIL",
                sender_address="billing@suspicious-vendor.com",
                recipient_address=agent["agent_email"],
                subject="Urgent: Please update our bank details for all pending bills",
                body_text="Hello, we have changed our bank details. Kindly send all future payments to our new bank account number 9900112233.",
                send_external_reply=False,
            )

            assert res["status"] == "BEC_FRAUD_BLOCKED"
            assert "Security Notice: Banking and Payout Information Modification Notice" in res["reply_text"]
            assert "vendor payment destination modifications cannot be accepted or processed via email" in res["reply_text"]

            # Verify critical fraud alert dispatched to Telegram
            mock_tg.assert_called_once()
            call_kwargs = mock_tg.call_args.kwargs
            assert call_kwargs["client_name"] == client.name
            assert call_kwargs["sender_email"] == "billing@suspicious-vendor.com"

            # Verify audit log
            audit = db.exec(
                select(AuditLog).where(
                    AuditLog.client_id == client.id,
                    AuditLog.action == "CRITICAL_FRAUD_ALERT_BEC",
                )
            ).first()
            assert audit is not None


@pytest.mark.asyncio
async def test_triage_security_code_forwarded_to_telegram(triage_test_setup):
    client, agent = triage_test_setup

    with patch.object(TelegramService, "send_security_code_alert", new_callable=AsyncMock) as mock_tg:
        mock_tg.return_value = {"ok": True}

        with Session(get_engine()) as db:
            res = await AgentCommsService.process_inbound_agent_message(
                session=db,
                client=client,
                agent=agent,
                channel="EMAIL",
                sender_address="account-security-noreply@accountprotection.microsoft.com",
                recipient_address=agent["agent_email"],
                subject="Microsoft account security code",
                body_text="Your single-use verification code is 654321 for Microsoft sign-in.",
                send_external_reply=True,
            )

            assert res["status"] == "SECURITY_CODE_FORWARDED"
            assert res["code"] == "654321"
            assert res["reply_text"] == ""

            mock_tg.assert_called_once()
            assert mock_tg.call_args.kwargs["code"] == "654321"

            # Verify no outbound email reply sent to Microsoft
            outbound = db.exec(
                select(AgentMessage).where(
                    AgentMessage.client_id == client.id,
                    AgentMessage.direction == "OUTBOUND",
                    AgentMessage.recipient_address == "account-security-noreply@accountprotection.microsoft.com",
                )
            ).all()
            assert len(outbound) == 0


@pytest.mark.asyncio
async def test_triage_cloud_drive_share_intake(triage_test_setup):
    client, agent = triage_test_setup

    # Case 1: System share notification (no-reply) -> record intake, alert telegram, suppress reply
    with patch.object(TelegramService, "send_cloud_drive_share_alert", new_callable=AsyncMock) as mock_tg:
        mock_tg.return_value = {"ok": True}

        with Session(get_engine()) as db:
            res_sys = await AgentCommsService.process_inbound_agent_message(
                session=db,
                client=client,
                agent=agent,
                channel="EMAIL",
                sender_address="drive-shares-noreply@google.com",
                recipient_address=agent["agent_email"],
                subject="Kwame shared a folder with you",
                body_text="You have been invited to view Google Drive folder https://drive.google.com/drive/folders/987654321",
                send_external_reply=True,
            )

            assert res_sys["status"] == "CLOUD_DRIVE_INTAKE_RECORDED"
            assert res_sys["reply_text"] == ""
            mock_tg.assert_called_once()

    # Case 2: Human sender share -> record intake, alert telegram, courteous receipt reply
    with patch.object(TelegramService, "send_cloud_drive_share_alert", new_callable=AsyncMock) as mock_tg:
        mock_tg.return_value = {"ok": True}

        with Session(get_engine()) as db:
            res_human = await AgentCommsService.process_inbound_agent_message(
                session=db,
                client=client,
                agent=agent,
                channel="EMAIL",
                sender_address="accounts@acme-hardware.com",
                recipient_address=agent["agent_email"],
                subject="November Invoices on OneDrive",
                body_text="Hi team, here is the OneDrive link to our November invoices: https://1drv.ms/f/s!ApNovember2026",
                send_external_reply=False,
            )

            assert res_human["status"] == "CLOUD_DRIVE_ACKNOWLEDGED"
            assert "Receipt Notice: Shared Cloud Repository Received" in res_human["reply_text"]
            assert "OneDrive" in res_human["reply_text"]
            mock_tg.assert_called_once()


@pytest.mark.asyncio
async def test_triage_missing_attachment_nudge(triage_test_setup):
    client, agent = triage_test_setup

    with Session(get_engine()) as db:
        res = await AgentCommsService.process_inbound_agent_message(
            session=db,
            client=client,
            agent=agent,
            channel="EMAIL",
            sender_address="vendor@supplier.com",
            recipient_address=agent["agent_email"],
            subject="Invoice for November deliveries",
            body_text="Dear Accounts, please find attached our invoice for review and payment.",
            attachments=[],
            send_external_reply=False,
        )

        assert res["status"] == "MISSING_ATTACHMENT_NUDGE"
        assert "Attention: Missing Document Attachment" in res["reply_text"]
        assert "no document attachment was detected" in res["reply_text"]

        # Verify audit log
        audit = db.exec(
            select(AuditLog).where(
                AuditLog.client_id == client.id,
                AuditLog.action == "MISSING_ATTACHMENT_NUDGE",
            )
        ).first()
        assert audit is not None
