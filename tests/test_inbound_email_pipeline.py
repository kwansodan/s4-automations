"""Tests for Mailjet Parse v3 inbound email normalization, agent email resolution, and DNS/Parse Route readiness."""

import base64
import io
import uuid
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app.config import settings
from app.db.session import get_engine, init_db
from app.main import app
from app.models.db_models import AccountingAgent, AgentMessage, ClientOrganization, Organization
from app.services.mailjet_service import MailjetService


@pytest.fixture(autouse=True)
def ensure_db_seeded():
    init_db()


def test_mailjet_parse_json_payload_resolves_client_name_slug_and_decodes_content_attachment():
    """Mailjet Parse v3 JSON payload with Content/Name/Text-part resolves client by name slug and decodes attachment."""
    suffix = uuid.uuid4().hex[:6]
    client_id = f"cli_paulux_{suffix}"
    agent_id = f"agt_paulux_fap_{suffix}"
    org_id = f"org_paulux_{suffix}"
    recipient = f"paulux-salon-{suffix}.f-ap@agents.service4gh.com"
    pdf_bytes = b"%PDF-1.4 fake vendor bill bytes"
    b64_pdf = base64.b64encode(pdf_bytes).decode("ascii")

    with Session(get_engine()) as session:
        session.add(Organization(id=org_id, name=f"Paulux Firm {suffix}", slug=org_id, is_active=True))
        session.flush()
        session.add(
            ClientOrganization(
                id=client_id,
                organization_id=org_id,
                name=f"Paulux Salon {suffix}",
                industry="Beauty & Wellness",
                description="Salon client",
                accounting_software="zoho_books",
                is_active=True,
            )
        )
        session.add(
            AccountingAgent(
                id=agent_id,
                client_id=client_id,
                organization_id=org_id,
                template_id="f-ap",
                name="Accounts Payable (F-AP) Agent",
                section="AP",
                category="Accounts Payable",
                agent_email=f"other-{suffix}.f-ap@agents.service4gh.com",
                is_active=True,
            )
        )
        session.commit()

    client = TestClient(app)
    payload = {
        "Sender": "supplier@example.com",
        "Recipient": recipient,
        "Subject": "Vendor Bill #INV-9001",
        "Text-part": "Please find attached our invoice.",
        "Html-part": "<p>Please find attached our invoice.</p>",
        "Attachments": [
            {
                "Name": "paulux_bill.pdf",
                "ContentType": "application/pdf",
                "Content": b64_pdf,
            }
        ],
    }

    with patch("app.services.agent_comms_service.AgentCommsService.process_inbound_agent_message", new=AsyncMock(return_value={"status": "PROCESSED"})) as mock_proc:
        res = client.post("/api/v1/agents/webhooks/email", json=payload)
        assert res.status_code == 200, res.text
        data = res.json()
        assert data["success"] is True
        mock_proc.assert_awaited_once()
        call_kwargs = mock_proc.call_args.kwargs
        assert call_kwargs["client"].id == client_id
        assert call_kwargs["agent"]["id"] == agent_id
        assert len(call_kwargs["attachments"]) == 1
        assert call_kwargs["attachments"][0]["filename"] == "paulux_bill.pdf"
        assert call_kwargs["attachments"][0]["content_bytes"] == pdf_bytes


def test_mailjet_multipart_payload_and_exact_agent_email_lookup():
    """Multipart form-data with file upload resolves exact AccountingAgent.agent_email in DB."""
    suffix = uuid.uuid4().hex[:6]
    client_id = f"cli_mp_{suffix}"
    agent_id = f"agt_mp_fap_{suffix}"
    exact_email = f"mp-{suffix}.f-ap@agents.service4gh.com"

    with Session(get_engine()) as session:
        session.add(
            ClientOrganization(
                id=client_id,
                organization_id="service_4_limited",
                name=f"Multipart Salon {suffix}",
                industry="Services",
                description="Multipart test",
                accounting_software="zoho_books",
                is_active=True,
            )
        )
        session.add(
            AccountingAgent(
                id=agent_id,
                client_id=client_id,
                organization_id="service_4_limited",
                template_id="f-ap",
                name="F-AP Agent",
                section="AP",
                agent_email=exact_email,
                is_active=True,
            )
        )
        session.commit()

    client = TestClient(app)
    with patch("app.services.agent_comms_service.AgentCommsService.process_inbound_agent_message", new=AsyncMock(return_value={"status": "PROCESSED"})) as mock_proc:
        res = client.post(
            "/api/v1/agents/webhooks/email",
            data={
                "From": "vendor@example.com",
                "Recipient": exact_email,
                "Subject": "Bill PDF",
                "Text-part": "Attached bill",
            },
            files={"attachment1": ("invoice.png", io.BytesIO(b"png-bytes-123"), "image/png")},
        )
        assert res.status_code == 200, res.text
        assert res.json()["success"] is True
        call_kwargs = mock_proc.call_args.kwargs
        assert call_kwargs["client"].id == client_id
        assert call_kwargs["agent"]["id"] == agent_id
        assert call_kwargs["attachments"][0]["filename"] == "invoice.png"
        assert call_kwargs["attachments"][0]["content_bytes"] == b"png-bytes-123"


def test_unroutable_recipient_returns_200_structured_status():
    """Unknown recipient returns 200 UNROUTABLE_RECIPIENT instead of 404 so Mailjet does not retry spam."""
    client = TestClient(app)
    res = client.post(
        "/api/v1/agents/webhooks/email",
        json={
            "Sender": "someone@example.com",
            "Recipient": f"nonexistent-{uuid.uuid4().hex[:8]}.f-ap@agents.service4gh.com",
            "Subject": "Hello",
            "Text-part": "Test",
        },
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["success"] is False
    assert body["status"] == "UNROUTABLE_RECIPIENT"


@pytest.mark.asyncio
async def test_mailjet_inbound_readiness_detects_missing_mx_and_ready_state():
    """MailjetService.check_inbound_email_readiness reports DNS_MX_MISSING vs READY accurately."""
    with (
        patch.object(settings, "MOCK_MODE", False),
        patch.object(settings, "MAILJET_API_KEY", "mj_key"),
        patch.object(settings, "MAILJET_SECRET_KEY", "mj_sec"),
        patch.object(MailjetService, "_lookup_mx_records", return_value=[]),
    ):
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {"Data": []}
        with patch("httpx.AsyncClient.get", new=AsyncMock(return_value=mock_resp)):
            res_missing = await MailjetService.check_inbound_email_readiness(
                "agents.service4gh.com",
                "https://aut.service4gh.com/api/v1/agents/webhooks/email",
            )
            assert res_missing["mx_configured"] is False
            assert res_missing["parse_route_configured"] is False
            assert res_missing["status"] == "DNS_MX_MISSING"

    with (
        patch.object(settings, "MOCK_MODE", False),
        patch.object(settings, "MAILJET_API_KEY", "mj_key"),
        patch.object(settings, "MAILJET_SECRET_KEY", "mj_sec"),
        patch.object(MailjetService, "_lookup_mx_records", return_value=["parse.mailjet.com"]),
    ):
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {
            "Data": [
                {
                    "ID": 42,
                    "Email": "*@agents.service4gh.com",
                    "Url": "https://aut.service4gh.com/api/v1/agents/webhooks/email",
                }
            ]
        }
        with patch("httpx.AsyncClient.get", new=AsyncMock(return_value=mock_resp)):
            res_ready = await MailjetService.check_inbound_email_readiness(
                "agents.service4gh.com",
                "https://aut.service4gh.com/api/v1/agents/webhooks/email",
            )
            assert res_ready["mx_configured"] is True
            assert res_ready["parse_route_configured"] is True
            assert res_ready["status"] == "READY"
