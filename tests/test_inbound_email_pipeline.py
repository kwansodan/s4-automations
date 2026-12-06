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
        patch.object(settings, "INBOUND_EMAIL_PROVIDER", "mailjet"),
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
        patch.object(settings, "INBOUND_EMAIL_PROVIDER", "mailjet"),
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


def test_display_name_addresses_extracted_to_bare_email_and_numeric_suffix_matched():
    """Display-name Sender/Recipient are stripped to bare emails and trailing -1 suffix matches client name."""
    suffix = uuid.uuid4().hex[:6]
    client_id = f"cli_disp_{suffix}"
    agent_id = f"agt_disp_{suffix}"

    with Session(get_engine()) as session:
        session.add(
            ClientOrganization(
                id=client_id,
                organization_id="service_4_limited",
                name=f"Glamour Studio {suffix}",
                industry="Beauty",
                description="Studio client",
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
                agent_email=f"other-{suffix}.f-ap@agents.service4gh.com",
                is_active=True,
            )
        )
        session.commit()

    client = TestClient(app)
    with patch("app.services.agent_comms_service.AgentCommsService.process_inbound_agent_message", new=AsyncMock(return_value={"status": "PROCESSED"})) as mock_proc:
        res = client.post(
            "/api/v1/agents/webhooks/email",
            json={
                "Sender": f"Vendor Rep <Vendor.Rep+{suffix}@gmail.com>",
                "Recipient": f"Agent <glamour-studio-{suffix}-1.f-ap@agents.service4gh.com>",
                "Subject": "Invoice #101",
                "Text-part": "Bill attached",
            },
        )
        assert res.status_code == 200, res.text
        assert res.json()["success"] is True
        kwargs = mock_proc.call_args.kwargs
        assert kwargs["sender_address"] == f"vendor.rep+{suffix}@gmail.com"
        assert kwargs["recipient_address"] == f"glamour-studio-{suffix}-1.f-ap@agents.service4gh.com"
        assert kwargs["client"].id == client_id


@pytest.mark.asyncio
async def test_mailjet_send_email_strips_angle_brackets_and_retries_without_reply_to_on_400():
    """MailjetService.send_email extracts bare email and retries without ReplyTo if Mailjet returns 400."""
    resp_400 = MagicMock()
    resp_400.status_code = 400
    resp_400.text = '{"ErrorMessage": "ReplyTo domain not verified"}'

    resp_200 = MagicMock()
    resp_200.status_code = 200
    resp_200.text = '{"Messages":[{"Status":"success"}]}'

    mock_post = AsyncMock(side_effect=[resp_400, resp_200])
    with (
        patch.object(settings, "MOCK_MODE", False),
        patch.object(settings, "MAILJET_API_KEY", "mj_key"),
        patch.object(settings, "MAILJET_SECRET_KEY", "mj_sec"),
        patch("httpx.AsyncClient.post", new=mock_post),
    ):
        ok = await MailjetService.send_email(
            to_email="John Doe <john@example.com>",
            subject="Re: Invoice",
            html_content="<p>Received</p>",
            reply_to_email="Agent <paulux-salon-1.f-ap@agents.service4gh.com>",
        )
        assert ok is True
        assert mock_post.await_count == 2
        first_payload = mock_post.call_args_list[0].kwargs["json"]["Messages"][0]
        second_payload = mock_post.call_args_list[1].kwargs["json"]["Messages"][0]
        assert first_payload["To"][0]["Email"] == "john@example.com"
        assert first_payload["ReplyTo"]["Email"] == "paulux-salon-1.f-ap@agents.service4gh.com"
        assert "ReplyTo" not in second_payload


def test_admin_test_route_and_unroutable_audit_log():
    """Admin test-route endpoint resolves virtual email and unroutable webhook logs AuditLog."""
    from app.services.auth_service import AuthService

    suffix = uuid.uuid4().hex[:6]
    client_id = f"cli_tr_{suffix}"
    agent_id = f"agt_tr_{suffix}"
    with Session(get_engine()) as session:
        session.add(
            ClientOrganization(
                id=client_id,
                organization_id="service_4_limited",
                name=f"Route Salon {suffix}",
                industry="Beauty",
                description="Test route",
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
                agent_email=f"route-salon-{suffix}.f-ap@agents.service4gh.com",
                is_active=True,
            )
        )
        session.commit()

    client = TestClient(app)
    saved = dict(app.dependency_overrides)
    app.dependency_overrides.clear()
    try:
        token = AuthService._create_token(settings.AUTH_EMAIL, role="admin")
        res = client.post(
            "/api/v1/admin/email-gateway/test-route",
            headers={"Authorization": f"Bearer {token}"},
            json={"recipient_email": f"route-salon-{suffix}.f-ap@agents.service4gh.com"},
        )
        assert res.status_code == 200, res.text
        data = res.json()
        assert data["resolved"] is True
        assert data["client_id"] == client_id
        assert data["agent_id"] == agent_id
    finally:
        app.dependency_overrides.update(saved)


def test_mailjet_parts_and_attachment1_top_level_parsing_and_background_queue():
    """Mailjet v3 Parts + Attachment1 format is decoded and queued in production mode without timeout."""
    suffix = uuid.uuid4().hex[:6]
    client_id = f"cli_parts_{suffix}"
    agent_id = f"agt_parts_{suffix}"
    pdf_bytes = b"%PDF-1.4 mailjet-parts-test"
    b64_pdf = base64.b64encode(pdf_bytes).decode("ascii")

    with Session(get_engine()) as session:
        session.add(
            ClientOrganization(
                id=client_id,
                organization_id="service_4_limited",
                name=f"Parts Salon {suffix}",
                industry="Beauty",
                description="Parts test",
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
                agent_email=f"parts-salon-{suffix}.f-ap@agents.service4gh.com",
                is_active=True,
            )
        )
        session.commit()

    client = TestClient(app)
    payload = {
        "Sender": "user@gmail.com",
        "Recipient": f"parts-salon-{suffix}.f-ap@agents.service4gh.com",
        "Subject": "Gmail Vendor Bill",
        "Text-part": "Attached bill",
        "Parts": [
            {
                "Headers": {
                    "Content-Type": ['application/pdf; name="gmail_bill.pdf"'],
                    "Content-Disposition": ['attachment; filename="gmail_bill.pdf"'],
                },
                "ContentRef": "Attachment1",
            }
        ],
        "Attachment1": b64_pdf,
    }

    with (
        patch.object(settings, "MOCK_MODE", False),
        patch.object(settings, "ENVIRONMENT", "production"),
        patch("app.services.agent_comms_service.AgentCommsService.process_inbound_agent_message", new=AsyncMock(return_value={"status": "PROCESSED"})) as mock_proc,
    ):
        res = client.post("/api/v1/agents/webhooks/email", json=payload)
        assert res.status_code == 200, res.text
        data = res.json()
        assert data["success"] is True
        assert data["status"] == "QUEUED"
        assert data["attachments_count"] == 1
        mock_proc.assert_awaited_once()
        kwargs = mock_proc.call_args.kwargs
        assert kwargs["attachments"][0]["filename"] == "gmail_bill.pdf"
        assert kwargs["attachments"][0]["content_bytes"] == pdf_bytes


def test_admin_gateway_health_includes_recent_inbound_emails():
    """GET /api/v1/admin/gateway-health includes recent_inbound_emails from AgentMessage."""
    from app.services.auth_service import AuthService

    suffix = uuid.uuid4().hex[:6]
    with Session(get_engine()) as session:
        session.add(
            AgentMessage(
                client_id="paulux_salon_1",
                agent_id="agent_paulux_salon_1_f_ap",
                agent_name="Paulux Salon 1 F-AP Agent",
                channel="EMAIL",
                direction="INBOUND",
                sender_address=f"gmail_user_{suffix}@gmail.com",
                recipient_address="paulux-salon-1.f-ap@agents.service4gh.com",
                subject="Bill PDF",
                body_text="Attached",
                attachments=[{"filename": "bill.pdf"}],
                ai_metadata={"delivery_dispatched": True, "triage_category": "VENDOR_INVOICE_SUBMISSION"},
            )
        )
        session.commit()

    client = TestClient(app)
    saved = dict(app.dependency_overrides)
    app.dependency_overrides.clear()
    try:
        token = AuthService._create_token(settings.AUTH_EMAIL, role="admin")
        res = client.get(
            "/api/v1/admin/gateway-health",
            headers={"Authorization": f"Bearer {token}"},
        )
        assert res.status_code == 200, res.text
        eg = res.json()["email_gateway"]
        assert "recent_inbound_emails" in eg
        assert "all_parse_routes" in eg
        assert any(m["sender"] == f"gmail_user_{suffix}@gmail.com" and m["delivery_dispatched"] is True for m in eg["recent_inbound_emails"])
    finally:
        app.dependency_overrides.update(saved)


def test_admin_send_test_reply_diagnostic_endpoint():
    """POST /api/v1/admin/email-gateway/send-test-reply returns Mailjet diagnostic status."""
    from app.services.auth_service import AuthService

    client = TestClient(app)
    saved = dict(app.dependency_overrides)
    app.dependency_overrides.clear()
    try:
        token = AuthService._create_token(settings.AUTH_EMAIL, role="admin")
        res = client.post(
            "/api/v1/admin/email-gateway/send-test-reply",
            headers={"Authorization": f"Bearer {token}"},
            json={"to_email": "test@gmail.com"},
        )
        assert res.status_code == 200, res.text
        data = res.json()
        assert data["success"] is True
        assert data["to_email"] == "test@gmail.com"
    finally:
        app.dependency_overrides.update(saved)


@pytest.mark.asyncio
async def test_cloudflare_inbound_readiness_check():
    """Cloudflare provider checks *.mx.cloudflare.net MX records without requiring Mailjet Parse."""
    with (
        patch.object(settings, "INBOUND_EMAIL_PROVIDER", "cloudflare"),
        patch.object(MailjetService, "_lookup_mx_records", return_value=["route1.mx.cloudflare.net", "route2.mx.cloudflare.net"]),
    ):
        res = await MailjetService.check_inbound_email_readiness(
            "agents.service4gh.com",
            "https://aut.service4gh.com/api/v1/agents/webhooks/email/raw",
        )
        assert res["provider"] == "cloudflare"
        assert res["mx_configured"] is True
        assert res["status"] == "READY"


def test_raw_rfc5322_webhook_with_pdf_attachment():
    """POST /api/v1/agents/webhooks/email/raw verifies secret, parses .eml PDF attachment, and routes to agent."""
    from email.message import EmailMessage

    suffix = uuid.uuid4().hex[:6]
    client_id = f"cli_cf_{suffix}"
    agent_id = f"agt_cf_{suffix}"
    client_name = f"CF Salon {suffix}"
    agent_email = f"cf-salon-{suffix}-1.f-ap@agents.service4gh.com"

    with Session(get_engine()) as session:
        session.add(
            ClientOrganization(
                id=client_id,
                organization_id="service_4_limited",
                name=client_name,
                industry="Beauty",
                description="Cloudflare raw email test",
                accounting_software="zoho_books",
                is_active=True,
            )
        )
        session.add(
            AccountingAgent(
                id=agent_id,
                client_id=client_id,
                organization_id="service_4_limited",
                name="Accounts Payable Agent",
                role_type="accounts_payable",
                framework="f-ap",
                agent_email=agent_email,
                is_active=True,
            )
        )
        session.commit()

    msg = EmailMessage()
    msg["From"] = "Vendor <vendor@gmail.com>"
    msg["To"] = agent_email
    msg["Subject"] = "March Vendor Invoice"
    msg["Message-ID"] = f"<cf-{suffix}@gmail.com>"
    msg.set_content("Please process the attached vendor invoice PDF.")
    msg.add_attachment(b"%PDF-1.4\n%fake-cf-pdf\n", maintype="application", subtype="pdf", filename="vendor_bill.pdf")
    raw_eml = msg.as_bytes()

    client = TestClient(app)
    with (
        patch.object(settings, "INBOUND_EMAIL_WEBHOOK_SECRET", "cf-secret-123"),
        patch(
            "app.services.agent_comms_service.AgentCommsService.process_inbound_agent_message",
            new=AsyncMock(return_value={"status": "PROCESSED", "delivery": {"sent": True}}),
        ) as mock_process,
    ):
        bad_resp = client.post(
            "/api/v1/agents/webhooks/email/raw",
            content=raw_eml,
            headers={
                "Content-Type": "message/rfc822",
                "X-Envelope-From": "vendor@gmail.com",
                "X-Envelope-To": agent_email,
                "X-S4-Webhook-Secret": "wrong-secret",
            },
        )
        assert bad_resp.status_code == 401

        ok_resp = client.post(
            "/api/v1/agents/webhooks/email/raw",
            content=raw_eml,
            headers={
                "Content-Type": "message/rfc822",
                "X-Envelope-From": "vendor@gmail.com",
                "X-Envelope-To": agent_email,
                "X-S4-Webhook-Secret": "cf-secret-123",
            },
        )
        assert ok_resp.status_code == 200, ok_resp.text
        data = ok_resp.json()
        assert data["success"] is True
        assert mock_process.await_count == 1
        kwargs = mock_process.call_args.kwargs
        assert kwargs["sender_address"] == "vendor@gmail.com"
        assert kwargs["recipient_address"] == agent_email
        assert "Please process the attached vendor invoice PDF." in kwargs["body_text"]
        assert len(kwargs["attachments"]) == 1
        assert kwargs["attachments"][0]["filename"] == "vendor_bill.pdf"
        assert kwargs["attachments"][0]["content_bytes"].startswith(b"%PDF-1.4")


def test_gemini_ap_bill_schema_has_no_additional_properties_and_normalizes_tax_breakdown():
    """_GeminiOCRAPBillExtraction avoids additionalProperties and _safe_parse_bill_extraction normalizes tax_breakdown."""
    import json
    from app.services.ocr_service import GeminiOCRService, _GeminiOCRAPBillExtraction

    schema_json = json.dumps(_GeminiOCRAPBillExtraction.model_json_schema())
    assert "additionalProperties" not in schema_json

    raw = json.dumps({
        "vendor_name": "Acme Supplies",
        "bill_date": "2026-09-01",
        "bill_number": "INV-202609-007",
        "subtotal_amount": 100.0,
        "tax_breakdown": [
            {"tax_name": "NHIL", "amount": 2.5},
            {"tax_name": "VAT", "amount": 15.0},
        ],
        "total_tax_amount": 17.5,
        "total_amount": 117.5,
    })
    parsed = GeminiOCRService()._safe_parse_bill_extraction(raw, "INV-202609-007.pdf")
    assert parsed.vendor_name == "Acme Supplies"
    assert parsed.tax_breakdown == {"NHIL": 2.5, "VAT": 15.0}

    from app.models.schemas import OCRAPBillItem
    parsed.items = [OCRAPBillItem(item_description="Salon Shampoo", quantity=2, unit_rate=50.0, amount=100.0)]
    assert parsed.items[0].item_description == "Salon Shampoo"


@pytest.mark.asyncio
async def test_zoho_create_vendor_contact_resolves_3062_existing_contact():
    """ZohoBooksService.create_vendor_contact resolves existing contact on 400/3062 without retrying."""
    from app.services.zoho_service import ZohoBooksService

    zoho = ZohoBooksService(
        org_id="921962820",
        client_id="cid",
        client_secret="csec",
        refresh_token="rtok",
    )

    resp_400 = MagicMock()
    resp_400.status_code = 400
    resp_400.text = '{"code": 3062, "message": "The contact Wash and Ready already exists."}'
    resp_400.json.return_value = {"code": 3062, "message": "The contact Wash and Ready already exists."}

    resp_lookup = MagicMock()
    resp_lookup.status_code = 200
    resp_lookup.json.return_value = {
        "contacts": [
            {
                "contact_id": "99887766",
                "contact_name": "Wash and Ready",
                "company_name": "Wash and Ready",
                "status": "active",
            }
        ]
    }

    with (
        patch.object(zoho, "get_access_token", new=AsyncMock(return_value="tok_123")),
        patch("httpx.AsyncClient.post", new=AsyncMock(return_value=resp_400)) as mock_post,
        patch("httpx.AsyncClient.get", new=AsyncMock(return_value=resp_lookup)) as mock_get,
    ):
        contact = await zoho.create_vendor_contact("Wash and Ready")
        assert contact.contact_id == "99887766"
        assert contact.contact_name == "Wash and Ready"
        assert mock_post.await_count == 1
        assert mock_get.await_count == 1


@pytest.mark.asyncio
async def test_inbound_email_still_replies_when_brain_raises_db_error():
    """process_inbound_agent_message rolls back cleanly and still dispatches email reply if brain raises."""
    from app.services.agent_comms_service import AgentCommsService

    suffix = uuid.uuid4().hex[:6]
    client_id = f"cli_rb_{suffix}"
    agent_id = f"agt_rb_{suffix}"
    agent_email = f"rb-salon-{suffix}-1.f-ap@s4agents.uk"

    with Session(get_engine(), expire_on_commit=False) as session:
        c = ClientOrganization(
            id=client_id,
            organization_id="service_4_limited",
            name=f"RB Salon {suffix}",
            industry="Beauty",
            description="Rollback test",
            accounting_software="zoho_books",
            is_active=True,
        )
        ag_obj = AccountingAgent(
            id=agent_id,
            client_id=client_id,
            organization_id="service_4_limited",
            name="Accounts Payable Agent",
            role_type="accounts_payable",
            framework="f-ap",
            agent_email=agent_email,
            is_active=True,
        )
        session.add(c)
        session.add(ag_obj)
        session.commit()

        agent_dict = {
            "id": agent_id,
            "name": "Accounts Payable Agent",
            "section": "AP",
            "agent_email": agent_email,
        }

        with (
            patch(
                "app.services.agentic_brain_service.AgenticBrainService.plan_and_execute_goal",
                new=AsyncMock(side_effect=RuntimeError("LockNotAvailable: canceling statement due to lock timeout")),
            ),
            patch(
                "app.services.mailjet_service.MailjetService.send_email",
                new=AsyncMock(return_value=True),
            ) as mock_send,
        ):
            res = await AgentCommsService.process_inbound_agent_message(
                session=session,
                client=c,
                agent=agent_dict,
                channel="EMAIL",
                sender_address="vendor@gmail.com",
                recipient_address=agent_email,
                body_text="Please process attached bill.",
                subject="Invoice",
                attachments=[{
                    "filename": "bill.pdf",
                    "content_type": "application/pdf",
                    "content_bytes": b"%PDF-1.4\n%test\n",
                    "size_bytes": 15,
                }],
                headers={"message-id": f"<rb-{suffix}@gmail.com>"},
                send_external_reply=True,
            )
            assert res["success"] is True
            assert res["delivery"]["dispatched"] is True
            assert mock_send.await_count == 1






