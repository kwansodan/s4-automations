"""Autonomous Accounting Agents API, Multi-Tenant Email & WhatsApp Webhooks & Agent Comms Endpoints."""

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Request, Response, UploadFile, File, Form
from pydantic import BaseModel, Field
from sqlmodel import Session, select
from sqlalchemy.orm.attributes import flag_modified

from app.api.deps import (
    get_accessible_client_ids,
    require_admin_user,
    verify_client_access,
)
from app.config import settings
from app.db.session import get_db_session, get_engine
from app.models.db_models import AgentMessage, ClientKnowledgeEntry, ClientOrganization, StagedTransaction
from app.services.agent_comms_service import AgentCommsService
from app.services.audit_service import AuditService
from app.services.client_knowledge_service import ClientKnowledgeService
from app.services.whatsapp_service import WhatsAppService, normalize_phone
from app.utils.logging import get_logger

logger = get_logger("api.agents")

router = APIRouter(prefix="/agents", tags=["Autonomous Accounting Agents & Multi-Channel Comms"])


class InboundEmailWebhookPayload(BaseModel):
    from_email: Optional[str] = Field(default=None, description="Sender email address")
    sender: Optional[str] = Field(default=None, description="Alternative sender field (Mailjet/SendGrid)")
    to_email: Optional[str] = Field(default=None, description="Dedicated agent email address")
    recipient: Optional[str] = Field(default=None, description="Alternative recipient field")
    subject: Optional[str] = Field(default="")
    text: Optional[str] = Field(default=None, description="Plain text email body")
    body_text: Optional[str] = Field(default=None)
    html: Optional[str] = Field(default=None)
    client_id: Optional[str] = Field(default=None)
    agent_id: Optional[str] = Field(default=None)
    attachments: List[Dict[str, Any]] = Field(default_factory=list)


class DirectAgentMessagePayload(BaseModel):
    channel: str = Field(default="IN_APP", description="IN_APP, EMAIL, or WHATSAPP")
    sender_address: Optional[str] = Field(default=None, description="Sender email or phone number")
    subject: Optional[str] = Field(default=None)
    message: str = Field(description="Question, command, or knowledge rule for the agent")
    attachments: List[Dict[str, Any]] = Field(default_factory=list)
    send_external_reply: bool = Field(default=False)




class ExecuteAgentGoalPayload(BaseModel):
    goal: str = Field(
        default="Run autonomous cycle: scan storage, apply learned knowledge rules, approve verified items, and check anomalies.",
        description="Natural-language objective or autonomous close directive",
    )
    month: Optional[str] = Field(default=None)
    year: Optional[int] = Field(default=None)
    autonomy_override: Optional[str] = Field(
        default=None,
        description="Optional override: copilot, semi_autonomous, full_autonomous",
    )
    explicit_human_command: bool = Field(
        default=True,
        description="Whether this goal represents an authorized accountant directive",
    )


class UpdateAgentAutonomyPayload(BaseModel):
    autonomy_level: Optional[str] = Field(
        default=None,
        description="copilot, semi_autonomous, or full_autonomous",
    )
    schedule_frequency: Optional[str] = Field(
        default=None,
        description="hourly, every_6_hours, daily_morning, daily_evening, weekly, monthly_cutoff, manual",
    )
    auto_approve_threshold: Optional[float] = Field(default=None, ge=0.0, le=1.0)
    auto_apply_knowledge: Optional[bool] = Field(default=None)
    auto_query_anomalies: Optional[bool] = Field(default=None)
    proactive_SLA_reminders: Optional[bool] = Field(default=None)


class HeartbeatTriggerPayload(BaseModel):
    client_id: Optional[str] = Field(default=None)
    force: bool = Field(default=False)
    month: Optional[str] = Field(default=None)
    year: Optional[int] = Field(default=None)



# -------------------------------------------------------------------------
# 1. Public Inbound Email & WhatsApp Webhooks (Multi-Tenant SaaS)
# -------------------------------------------------------------------------

async def _parse_inbound_email_request(request: Request) -> Dict[str, Any]:
    """Parses JSON or multipart/form-data inbound email webhooks (Mailjet Parse v3, SendGrid, JSON)."""
    import base64 as _b64
    import json as _json

    ct = (request.headers.get("content-type") or "").lower()
    raw_data: Dict[str, Any] = {}
    multipart_attachments: List[Dict[str, Any]] = []
    if "multipart" in ct or "form" in ct:
        form = await request.form()
        for k, v in form.items():
            if isinstance(v, (str, int, float)):
                raw_data[k] = v
            elif hasattr(v, "read"):
                try:
                    file_bytes = await v.read()
                    multipart_attachments.append({
                        "filename": getattr(v, "filename", None) or f"{k}.bin",
                        "content_type": getattr(v, "content_type", None) or "application/octet-stream",
                        "content_bytes": file_bytes,
                        "size_bytes": len(file_bytes),
                    })
                except Exception as att_err:
                    logger.warning(f"Failed reading multipart email attachment '{k}': {att_err}")
    else:
        try:
            raw_data = await request.json()
        except Exception:
            raw_data = {}

    from email.utils import getaddresses, parseaddr

    raw_sender = str(
        raw_data.get("from_email")
        or raw_data.get("from")
        or raw_data.get("sender")
        or raw_data.get("From")
        or raw_data.get("Sender")
        or "accountant@service4gh.com"
    ).strip()
    _, parsed_sender = parseaddr(raw_sender)
    sender = (parsed_sender or raw_sender).strip().lower()

    raw_recipient = str(
        raw_data.get("to_email")
        or raw_data.get("to")
        or raw_data.get("recipient")
        or raw_data.get("To")
        or raw_data.get("Recipient")
        or ""
    ).strip()
    parsed_recipients = [addr.strip().lower() for _, addr in getaddresses([raw_recipient]) if addr and "@" in addr]
    agent_domain = (settings.AGENT_EMAIL_DOMAIN or "agents.service4gh.com").strip().lower()
    recipient = next((r for r in parsed_recipients if agent_domain in r), parsed_recipients[0] if parsed_recipients else raw_recipient)
    subject = str(raw_data.get("subject") or raw_data.get("Subject") or "Agent Inquiry").strip()
    html_fallback = raw_data.get("html") or raw_data.get("Html-part") or ""
    body_text = str(
        raw_data.get("text")
        or raw_data.get("body_text")
        or raw_data.get("Text-part")
        or raw_data.get("stripped-text")
        or raw_data.get("plain")
        or html_fallback
        or subject
    ).strip()

    raw_attachments = raw_data.get("Attachments") or raw_data.get("attachments") or []
    if isinstance(raw_attachments, str):
        try:
            raw_attachments = _json.loads(raw_attachments)
        except Exception:
            raw_attachments = []
    if not isinstance(raw_attachments, list):
        raw_attachments = []

    normalized_attachments: List[Dict[str, Any]] = []
    for att in raw_attachments:
        if not isinstance(att, dict):
            continue
        b64 = (
            att.get("Content")
            or att.get("content")
            or att.get("Base64Content")
            or att.get("content_base64")
            or att.get("data_base64")
        )
        raw_bytes = att.get("content_bytes")
        if not raw_bytes and b64 and isinstance(b64, str):
            try:
                raw_bytes = _b64.b64decode(b64)
            except Exception as b64_err:
                logger.warning(f"Failed decoding base64 email attachment: {b64_err}")
        normalized_attachments.append({
            "filename": att.get("Name") or att.get("Filename") or att.get("filename") or att.get("name") or "attachment.bin",
            "content_type": att.get("ContentType") or att.get("content_type") or "application/octet-stream",
            "content_bytes": raw_bytes,
            "size_bytes": len(raw_bytes) if raw_bytes else att.get("size_bytes", 0),
        })

    # Mailjet Parse v3 JSON also uses Parts[] + top-level Attachment1, Attachment2, ...
    import re as _re
    parts_meta: Dict[str, Dict[str, str]] = {}
    raw_parts = raw_data.get("Parts") or []
    if isinstance(raw_parts, str):
        try:
            raw_parts = _json.loads(raw_parts)
        except Exception:
            raw_parts = []
    for part in (raw_parts if isinstance(raw_parts, list) else []):
        if not isinstance(part, dict):
            continue
        ref = str(part.get("ContentRef") or "").strip()
        if not ref:
            continue
        p_headers = part.get("Headers") or {}
        if isinstance(p_headers, dict):
            ct_vals = p_headers.get("Content-Type") or p_headers.get("content-type") or []
            cd_vals = p_headers.get("Content-Disposition") or p_headers.get("content-disposition") or []
            ct_str = ct_vals[0] if isinstance(ct_vals, list) and ct_vals else str(ct_vals or "")
            cd_str = cd_vals[0] if isinstance(cd_vals, list) and cd_vals else str(cd_vals or "")
            fname_m = _re.search(r'filename="?([^";]+)"?', cd_str, _re.I) or _re.search(r'name="?([^";]+)"?', ct_str, _re.I)
            ctype = ct_str.split(";")[0].strip() if ct_str else "application/octet-stream"
            parts_meta[ref] = {
                "filename": fname_m.group(1).strip() if fname_m else f"{ref}.bin",
                "content_type": ctype or "application/octet-stream",
            }

    for k, v in raw_data.items():
        if _re.match(r"^Attachment\d+$", str(k), _re.I) and isinstance(v, str) and v.strip():
            try:
                raw_bytes = _b64.b64decode(v.strip())
                meta = parts_meta.get(str(k), {})
                normalized_attachments.append({
                    "filename": meta.get("filename") or f"{k}.bin",
                    "content_type": meta.get("content_type") or "application/octet-stream",
                    "content_bytes": raw_bytes,
                    "size_bytes": len(raw_bytes),
                })
            except Exception as part_err:
                logger.warning(f"Failed decoding Mailjet {k} attachment: {part_err}")

    normalized_attachments.extend(multipart_attachments)

    raw_headers = raw_data.get("headers") or raw_data.get("Headers") or {}
    if isinstance(raw_headers, str):
        try:
            raw_headers = _json.loads(raw_headers)
        except Exception:
            raw_headers = {}
    normalized_headers: Dict[str, str] = {}
    if isinstance(raw_headers, dict):
        normalized_headers = {str(k).lower(): str(v) for k, v in raw_headers.items()}
    elif isinstance(raw_headers, list):
        for h in raw_headers:
            if isinstance(h, dict):
                k = h.get("Name") or h.get("name") or h.get("key")
                v = h.get("Value") or h.get("value")
                if k:
                    normalized_headers[str(k).lower()] = str(v)
    for rk, rv in request.headers.items():
        if str(rk).lower() not in normalized_headers:
            normalized_headers[str(rk).lower()] = str(rv)

    incoming_msg_id = (
        normalized_headers.get("message-id")
        or normalized_headers.get("message_id")
        or str(raw_data.get("Message-ID") or raw_data.get("Message-Id") or "")
    )
    if incoming_msg_id and "message-id" not in normalized_headers:
        normalized_headers["message-id"] = incoming_msg_id

    return {
        "raw_data": raw_data,
        "sender": sender,
        "recipient": recipient,
        "subject": subject,
        "body_text": body_text,
        "attachments": normalized_attachments,
        "headers": normalized_headers,
    }


async def _run_inbound_email_in_background(
    client_id: str,
    agent: Dict[str, Any],
    sender_address: str,
    recipient_address: str,
    body_text: str,
    subject: str,
    attachments: List[Dict[str, Any]],
    headers: Dict[str, Any],
) -> None:
    """Executes inbound email processing in a dedicated background DB session so Mailjet never times out."""
    try:
        with Session(get_engine(), expire_on_commit=False) as bg_db:
            bg_client = bg_db.exec(select(ClientOrganization).where(ClientOrganization.id == client_id)).first()
            if not bg_client:
                logger.warning(f"Background email processor could not find client '{client_id}'.")
                return
            result = await AgentCommsService.process_inbound_agent_message(
                session=bg_db,
                client=bg_client,
                agent=agent,
                channel="EMAIL",
                sender_address=sender_address,
                recipient_address=recipient_address,
                body_text=body_text,
                subject=subject,
                attachments=attachments,
                headers=headers,
                send_external_reply=True,
            )
            logger.info(
                f"Background inbound email processed for client='{client_id}' agent='{agent.get('id')}': "
                f"status={result.get('status')} delivery={result.get('delivery')}"
            )
    except Exception as bg_err:
        logger.error(f"Background inbound email processing failed for client='{client_id}': {bg_err}", exc_info=True)


def _parse_raw_rfc5322_email(
    raw_bytes: bytes,
    envelope_from: str = "",
    envelope_to: str = "",
    request_headers: Optional[Dict[str, str]] = None,
) -> Dict[str, Any]:
    """Parses a raw RFC-5322 (.eml) email stream (e.g. from Cloudflare Email Worker)."""
    import email
    import email.policy
    from email.utils import getaddresses, parseaddr

    msg = email.message_from_bytes(raw_bytes or b"", policy=email.policy.default)

    raw_sender = (envelope_from or str(msg.get("From") or msg.get("Sender") or "")).strip()
    _, parsed_sender = parseaddr(raw_sender)
    sender = (parsed_sender or raw_sender or "accountant@service4gh.com").strip().lower()

    agent_domain = (settings.AGENT_EMAIL_DOMAIN or "agents.service4gh.com").strip().lower()
    raw_to_candidates: List[str] = []
    if envelope_to and "@" in envelope_to:
        raw_to_candidates.append(envelope_to.strip())
    for hdr in ("To", "Delivered-To", "X-Original-To", "Cc"):
        val = msg.get(hdr)
        if val:
            raw_to_candidates.append(str(val))
    parsed_recipients = [
        addr.strip().lower()
        for _, addr in getaddresses(raw_to_candidates)
        if addr and "@" in addr
    ]
    recipient = next(
        (r for r in parsed_recipients if agent_domain in r),
        parsed_recipients[0] if parsed_recipients else (envelope_to or "").strip().lower(),
    )

    subject = str(msg.get("Subject") or "Agent Inquiry").strip()

    plain_parts: List[str] = []
    html_parts: List[str] = []
    attachments: List[Dict[str, Any]] = []

    for part in msg.walk():
        if part.is_multipart():
            continue
        content_type = (part.get_content_type() or "application/octet-stream").lower()
        disposition = (part.get_content_disposition() or "").lower()
        filename = part.get_filename()

        is_attachment = bool(
            filename
            or disposition == "attachment"
            or (content_type not in ("text/plain", "text/html") and not content_type.startswith("text/"))
        )
        if is_attachment:
            payload_bytes = part.get_payload(decode=True) or b""
            if not isinstance(payload_bytes, (bytes, bytearray)):
                payload_bytes = str(payload_bytes).encode("utf-8", errors="replace")
            attachments.append({
                "filename": filename or f"attachment_{len(attachments) + 1}.bin",
                "content_type": content_type,
                "content_bytes": bytes(payload_bytes),
                "size_bytes": len(payload_bytes),
            })
            continue

        try:
            text_val = part.get_content()
        except Exception:
            raw_part = part.get_payload(decode=True) or b""
            text_val = raw_part.decode(part.get_content_charset() or "utf-8", errors="replace")

        if isinstance(text_val, bytes):
            text_val = text_val.decode("utf-8", errors="replace")
        if content_type == "text/plain" and str(text_val).strip():
            plain_parts.append(str(text_val).strip())
        elif content_type == "text/html" and str(text_val).strip():
            html_parts.append(str(text_val).strip())

    body_text = "\n\n".join(plain_parts).strip() or "\n\n".join(html_parts).strip() or subject

    normalized_headers: Dict[str, str] = {}
    for k, v in msg.items():
        normalized_headers[str(k).lower()] = str(v)
    if request_headers:
        for rk, rv in request_headers.items():
            if str(rk).lower() not in normalized_headers:
                normalized_headers[str(rk).lower()] = str(rv)

    return {
        "raw_data": {},
        "sender": sender,
        "recipient": recipient,
        "subject": subject,
        "body_text": body_text,
        "attachments": attachments,
        "headers": normalized_headers,
    }


async def _dispatch_inbound_email(
    parsed: Dict[str, Any],
    background_tasks: BackgroundTasks,
    db: Session,
    client_id_hint: Optional[str] = None,
    agent_id_hint: Optional[str] = None,
) -> Dict[str, Any]:
    """Resolves the target agent and dispatches inbound email processing (async in live prod)."""
    logger.info(
        f"Inbound email webhook received: sender='{parsed['sender']}' recipient='{parsed['recipient']}' "
        f"subject='{parsed['subject'][:80]}' attachments={len(parsed['attachments'])}"
    )

    try:
        client, agent = AgentCommsService.resolve_agent_by_email(
            session=db,
            recipient_email=parsed["recipient"],
            subject=parsed["subject"],
            body_text=parsed["body_text"],
            client_id_hint=client_id_hint,
            agent_id_hint=agent_id_hint,
        )
    except ValueError as e:
        logger.warning(f"Inbound email could not be routed (recipient='{parsed['recipient']}'): {e}")
        try:
            AuditService.log(
                client_id="platform",
                action="INBOUND_EMAIL_UNROUTABLE",
                actor_email=parsed["sender"],
                details={
                    "recipient": parsed["recipient"],
                    "subject": parsed["subject"][:120],
                    "attachments_count": len(parsed["attachments"]),
                    "reason": str(e),
                },
                source_type="email_webhook",
                source_identifier=parsed["recipient"] or "unknown",
            )
        except Exception:
            pass
        return {
            "success": False,
            "status": "UNROUTABLE_RECIPIENT",
            "recipient": parsed["recipient"],
            "detail": str(e),
        }

    resolved_recipient = parsed["recipient"] or str(agent.get("agent_email"))
    is_live_prod = (not settings.MOCK_MODE) and (settings.ENVIRONMENT != "test")
    if is_live_prod:
        background_tasks.add_task(
            _run_inbound_email_in_background,
            client_id=client.id,
            agent=agent,
            sender_address=parsed["sender"],
            recipient_address=resolved_recipient,
            body_text=parsed["body_text"],
            subject=parsed["subject"],
            attachments=parsed["attachments"],
            headers=parsed["headers"],
        )
        return {
            "success": True,
            "status": "QUEUED",
            "client_id": client.id,
            "agent_id": agent.get("id"),
            "recipient": resolved_recipient,
            "attachments_count": len(parsed["attachments"]),
        }

    result = await AgentCommsService.process_inbound_agent_message(
        session=db,
        client=client,
        agent=agent,
        channel="EMAIL",
        sender_address=parsed["sender"],
        recipient_address=resolved_recipient,
        body_text=parsed["body_text"],
        subject=parsed["subject"],
        attachments=parsed["attachments"],
        headers=parsed["headers"],
        send_external_reply=True,
    )
    logger.info(
        f"Inbound email processed for client='{client.id}' agent='{agent.get('id')}': "
        f"status={result.get('status')} delivery={result.get('delivery')}"
    )
    return {"success": True, "status": "PROCESSED", **result}


def _verify_inbound_email_webhook_secret(request: Request) -> None:
    """Verifies X-S4-Webhook-Secret on inbound email webhooks when configured."""
    import hmac as _hmac

    expected_secret = (settings.INBOUND_EMAIL_WEBHOOK_SECRET or "").strip()
    if expected_secret:
        provided_secret = (request.headers.get("x-s4-webhook-secret") or "").strip()
        if not provided_secret or not _hmac.compare_digest(provided_secret, expected_secret):
            raise HTTPException(status_code=401, detail="Invalid or missing X-S4-Webhook-Secret header")


@router.post("/webhooks/email/raw", summary="Raw RFC-5322 Inbound Email Webhook (Cloudflare Email Worker)")
async def inbound_raw_agent_email_webhook(
    request: Request,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db_session),
) -> Dict[str, Any]:
    """
    Receives raw RFC-5322 (.eml) email streams forwarded by Cloudflare Email Worker
    for any dedicated Agent email address (e.g. paulux-salon-1.f-ap@agents.service4gh.com).
    """
    _verify_inbound_email_webhook_secret(request)

    raw_bytes = await request.body()
    parsed = _parse_raw_rfc5322_email(
        raw_bytes=raw_bytes,
        envelope_from=request.headers.get("x-envelope-from") or "",
        envelope_to=request.headers.get("x-envelope-to") or "",
        request_headers=dict(request.headers),
    )
    return await _dispatch_inbound_email(parsed=parsed, background_tasks=background_tasks, db=db)


@router.post("/webhooks/email", summary="Inbound Email Webhook for Dedicated Agent Email Addresses")
async def inbound_agent_email_webhook(
    request: Request,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db_session),
) -> Dict[str, Any]:
    """
    Receives inbound emails sent to any Agent's dedicated email address
    (e.g. paulux-salon-1.f-ap@agents.service4gh.com).
    Supports JSON payloads, Mailjet Parse API, SendGrid Inbound Parse, and form-data.
    """
    _verify_inbound_email_webhook_secret(request)
    parsed = await _parse_inbound_email_request(request)
    raw_data = parsed["raw_data"]
    return await _dispatch_inbound_email(
        parsed=parsed,
        background_tasks=background_tasks,
        db=db,
        client_id_hint=raw_data.get("client_id"),
        agent_id_hint=raw_data.get("agent_id"),
    )


@router.post("/webhooks/email/{client_id}", summary="Tenant-Dedicated Inbound Email Webhook")
async def inbound_tenant_email_webhook(
    client_id: str,
    request: Request,
    db: Session = Depends(get_db_session),
) -> Dict[str, Any]:
    """Receives inbound emails dedicated to a specific client tenant organization."""
    return await _handle_dedicated_email_inbound(request=request, db=db, client_id=client_id, agent_id=None)


@router.post("/webhooks/email/{client_id}/{agent_id}", summary="Agent-Dedicated Inbound Email Webhook")
async def inbound_specific_agent_email_webhook(
    client_id: str,
    agent_id: str,
    request: Request,
    db: Session = Depends(get_db_session),
) -> Dict[str, Any]:
    """Receives inbound emails dedicated to a specific agent instance within a tenant."""
    return await _handle_dedicated_email_inbound(request=request, db=db, client_id=client_id, agent_id=agent_id)


async def _handle_dedicated_email_inbound(
    request: Request,
    db: Session,
    client_id: str,
    agent_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Helper for routing tenant and agent dedicated email webhooks."""
    _verify_inbound_email_webhook_secret(request)
    parsed = await _parse_inbound_email_request(request)

    try:
        client, agent = AgentCommsService.resolve_agent_by_email(
            session=db,
            recipient_email=parsed["recipient"],
            subject=parsed["subject"],
            body_text=parsed["body_text"],
            client_id_hint=client_id,
            agent_id_hint=agent_id,
        )
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))

    result = await AgentCommsService.process_inbound_agent_message(
        session=db,
        client=client,
        agent=agent,
        channel="EMAIL",
        sender_address=parsed["sender"],
        recipient_address=parsed["recipient"] or str(agent.get("agent_email")),
        body_text=parsed["body_text"],
        subject=parsed["subject"],
        attachments=parsed["attachments"],
        headers=parsed["headers"],
        send_external_reply=True,
    )
    return {"success": True, "status": "PROCESSED", **result}



@router.get("/webhooks/whatsapp", summary="Meta WhatsApp Cloud API Global Webhook Verification")
async def verify_global_whatsapp_webhook(
    request: Request,
    db: Session = Depends(get_db_session),
):
    """Handles Meta WhatsApp Cloud API GET subscription verification handshake."""
    params = request.query_params
    hub_mode = params.get("hub.mode")
    hub_token = params.get("hub.verify_token")
    hub_challenge = params.get("hub.challenge")

    # Check if any tenant has registered this verify token
    clients = db.exec(select(ClientOrganization)).all()
    matched_tenant_token = None
    for c in clients:
        wa_cfg = (c.custom_config or {}).get("whatsapp_config") or {}
        t_tok = wa_cfg.get("whatsapp_verify_token")
        if t_tok and hub_token and t_tok.strip() == hub_token.strip():
            matched_tenant_token = t_tok
            break

    ok, challenge_out = WhatsAppService.verify_webhook_handshake(
        hub_mode=hub_mode,
        hub_verify_token=hub_token,
        hub_challenge=hub_challenge,
        tenant_verify_token=matched_tenant_token,
    )
    if not ok:
        raise HTTPException(status_code=403, detail=challenge_out)
    return Response(content=challenge_out, media_type="text/plain")


@router.get("/webhooks/whatsapp/{client_id}", summary="Tenant-Dedicated WhatsApp Webhook Verification")
async def verify_tenant_whatsapp_webhook(
    client_id: str,
    request: Request,
    db: Session = Depends(get_db_session),
):
    """
    Handles Meta WhatsApp Cloud API GET subscription verification for a specific SaaS client's
    own WhatsApp Business number.
    """
    client = db.exec(select(ClientOrganization).where(ClientOrganization.id == client_id)).first()
    tenant_token = None
    if client:
        wa_cfg = (client.custom_config or {}).get("whatsapp_config") or {}
        tenant_token = wa_cfg.get("whatsapp_verify_token")

    params = request.query_params
    ok, challenge_out = WhatsAppService.verify_webhook_handshake(
        hub_mode=params.get("hub.mode"),
        hub_verify_token=params.get("hub.verify_token"),
        hub_challenge=params.get("hub.challenge"),
        tenant_verify_token=tenant_token,
    )
    if not ok:
        raise HTTPException(status_code=403, detail=challenge_out)
    return Response(content=challenge_out, media_type="text/plain")


@router.post("/webhooks/whatsapp", summary="Global Multi-Tenant Inbound WhatsApp Webhook")
async def inbound_global_whatsapp_webhook(
    request: Request,
    db: Session = Depends(get_db_session),
) -> Dict[str, Any]:
    """
    Receives inbound WhatsApp messages from Meta Cloud API, Twilio, or direct JSON payloads.
    Automatically routes to the right client & agent by inspecting:
      1. The receiving business WhatsApp number / phone_number_id (for users who connected their own WhatsApp number).
      2. The @routing_tag in the message body (for users on the platform shared gateway).
      3. The sender's registered phone number in ClientContact / FirmTeamMember.
    """
    return await _handle_whatsapp_inbound(request=request, db=db, client_id_hint=None)


@router.post("/webhooks/whatsapp/{client_id}", summary="Tenant-Dedicated Inbound WhatsApp Webhook")
async def inbound_tenant_whatsapp_webhook(
    client_id: str,
    request: Request,
    db: Session = Depends(get_db_session),
) -> Dict[str, Any]:
    """
    Receives inbound WhatsApp messages on a tenant's dedicated webhook callback URL
    (/api/v1/agents/webhooks/whatsapp/{client_id}).
    """
    return await _handle_whatsapp_inbound(request=request, db=db, client_id_hint=client_id)


async def _handle_whatsapp_inbound(
    request: Request,
    db: Session,
    client_id_hint: Optional[str] = None,
) -> Dict[str, Any]:
    wa_secret = (settings.WHATSAPP_APP_SECRET or "").strip()
    if wa_secret:
        import hashlib as _hashlib
        import hmac as _hmac

        raw_wa_body = await request.body()
        sig_header = (request.headers.get("x-hub-signature-256") or "").strip()
        expected_sig = "sha256=" + _hmac.new(
            wa_secret.encode("utf-8"), raw_wa_body, _hashlib.sha256
        ).hexdigest()
        if not sig_header or not _hmac.compare_digest(sig_header, expected_sig):
            raise HTTPException(status_code=401, detail="Invalid or missing X-Hub-Signature-256 header")

    ct = (request.headers.get("content-type") or "").lower()
    raw_payload: Dict[str, Any] = {}
    multipart_attachments: List[Dict[str, Any]] = []
    if "multipart" in ct or "form" in ct:
        form = await request.form()
        for k, v in form.items():
            if isinstance(v, (str, int, float)):
                raw_payload[k] = v
            elif hasattr(v, "read"):
                try:
                    file_bytes = await v.read()
                    multipart_attachments.append({
                        "filename": getattr(v, "filename", None) or f"{k}.bin",
                        "content_type": getattr(v, "content_type", None) or "application/octet-stream",
                        "content_bytes": file_bytes,
                    })
                except Exception as att_err:
                    logger.warning(f"Failed reading multipart WhatsApp attachment '{k}': {att_err}")
    else:
        try:
            raw_payload = await request.json()
        except Exception:
            raw_payload = {}

    parsed_messages = WhatsAppService.parse_inbound_webhook_payload(raw_payload)
    if not parsed_messages and multipart_attachments:
        parsed_messages = [{
            "from_phone": raw_payload.get("from_phone") or raw_payload.get("From") or "+233240000000",
            "to_phone": raw_payload.get("to_phone") or raw_payload.get("To"),
            "text": str(raw_payload.get("text") or raw_payload.get("Body") or ""),
            "client_id": client_id_hint or raw_payload.get("client_id"),
            "agent_id": raw_payload.get("agent_id"),
            "attachments": [],
        }]
    if not parsed_messages:
        return {"status": "IGNORED", "reason": "No actionable message events in webhook payload", "results": []}

    results: List[Dict[str, Any]] = []
    for idx_msg, item in enumerate(parsed_messages):
        eff_client_hint = client_id_hint or item.get("client_id")
        eff_agent_hint = item.get("agent_id")
        recipient_id_or_phone = item.get("phone_number_id") or item.get("to_phone")
        try:
            client, agent = AgentCommsService.resolve_agent_by_whatsapp(
                session=db,
                sender_phone=item.get("from_phone") or "",
                recipient_phone_or_id=recipient_id_or_phone,
                message_text=item.get("text") or "",
                client_id_hint=eff_client_hint,
                agent_id_hint=eff_agent_hint,
            )
        except ValueError as e:
            raise HTTPException(status_code=404, detail=str(e))

        msg_attachments = list(item.get("attachments") or [])
        if idx_msg == 0 and multipart_attachments:
            msg_attachments.extend(multipart_attachments)

        processed = await AgentCommsService.process_inbound_agent_message(
            session=db,
            client=client,
            agent=agent,
            channel="WHATSAPP",
            sender_address=normalize_phone(item.get("from_phone")) or "+233240000000",
            recipient_address=normalize_phone(item.get("to_phone")) or str(agent.get("whatsapp_phone_number") or settings.WHATSAPP_PLATFORM_NUMBER),
            body_text=item.get("text") or "",
            subject=None,
            attachments=msg_attachments,
            send_external_reply=True,
        )
        results.append(processed)

    return {
        "success": True,
        "status": "PROCESSED",
        "messages_processed": len(results),
        "processed_count": len(results),
        "primary_result": results[0] if results else None,
        "results": results,
    }


@router.post("/webhooks/telegram", summary="Global Telegram Bot Webhook")
async def inbound_global_telegram_webhook(
    request: Request,
    db: Session = Depends(get_db_session),
) -> Dict[str, Any]:
    """Receives inbound Telegram messages and callback queries."""
    return await _handle_telegram_inbound(request=request, db=db, client_id_hint=None)


@router.post("/webhooks/telegram/{client_id}", summary="Tenant Telegram Bot Webhook")
async def inbound_tenant_telegram_webhook(
    client_id: str,
    request: Request,
    db: Session = Depends(get_db_session),
) -> Dict[str, Any]:
    """Receives inbound Telegram messages routed to a specific tenant."""
    return await _handle_telegram_inbound(request=request, db=db, client_id_hint=client_id)


async def _handle_telegram_inbound(
    request: Request,
    db: Session,
    client_id_hint: Optional[str] = None,
) -> Dict[str, Any]:
    tg_secret = (settings.TELEGRAM_WEBHOOK_SECRET or "").strip()
    if tg_secret:
        import hmac as _hmac

        provided_tg = (request.headers.get("x-telegram-bot-api-secret-token") or "").strip()
        if not provided_tg or not _hmac.compare_digest(provided_tg, tg_secret):
            raise HTTPException(status_code=401, detail="Invalid or missing X-Telegram-Bot-Api-Secret-Token header")

    from app.services.telegram_service import TelegramService
    from app.services.agentic_brain_service import AgenticBrainService
    tg = TelegramService()

    try:
        update = await request.json()
    except Exception:
        update = {}

    if not isinstance(update, dict):
        return {"ok": True, "status": "IGNORED"}

    # Handle inline button callbacks (e.g. 1-tap mobile approval/hold)
    callback_query = update.get("callback_query")
    if callback_query and isinstance(callback_query, dict):
        cb_id = str(callback_query.get("id", ""))
        cb_data = str(callback_query.get("data", ""))
        msg = callback_query.get("message", {}) or {}
        chat_id = msg.get("chat", {}).get("id")

        if cb_data.startswith("fap_approve:"):
            staged_id_str = cb_data.split(":", 1)[1]
            staged = db.exec(select(StagedTransaction).where(StagedTransaction.id == int(staged_id_str) if staged_id_str.isdigit() else staged_id_str)).first()
            if staged:
                staged.status = "APPROVED"
                db.add(staged)
                db.commit()
                meta = staged.metadata_json or {}
                bill_num = meta.get("bill_number") or staged.accounting_ref_id or staged.id
                vnd_name = meta.get("vendor_name") or staged.item_or_description or "Vendor"
                await tg.answer_callback_query(cb_id, text=f"Bill #{bill_num} Approved!", show_alert=False)
                if chat_id:
                    await tg.send_message(
                        chat_id,
                        f"<b>Approval Confirmed:</b> Vendor Bill #{bill_num} for {vnd_name} ({staged.total_amount:,.2f}) approved by AP Controller."
                    )
                return {"ok": True, "action": "approved", "staged_id": staged_id_str}

        elif cb_data.startswith("fap_hold:"):
            staged_id_str = cb_data.split(":", 1)[1]
            staged = db.exec(select(StagedTransaction).where(StagedTransaction.id == int(staged_id_str) if staged_id_str.isdigit() else staged_id_str)).first()
            if staged:
                staged.status = "PENDING"
                meta = dict(staged.metadata_json or {})
                meta["hold_reason"] = "AP Controller placed on hold via Telegram."
                staged.metadata_json = meta
                db.add(staged)
                db.commit()
                bill_num = meta.get("bill_number") or staged.accounting_ref_id or staged.id
                vnd_name = meta.get("vendor_name") or staged.item_or_description or "Vendor"
                await tg.answer_callback_query(cb_id, text=f"Bill #{bill_num} Placed on Hold.", show_alert=True)
                if chat_id:
                    await tg.send_message(
                        chat_id,
                        f"<b>Held for Review:</b> Vendor Bill #{bill_num} for {vnd_name} placed on hold."
                    )
                return {"ok": True, "action": "hold", "staged_id": staged_id_str}

        await tg.answer_callback_query(cb_id, text="Action received.")
        return {"ok": True, "action": "acknowledged"}

    # Handle standard messages (text or document/photo attachments)
    message = update.get("message")
    if not message or not isinstance(message, dict):
        return {"ok": True, "status": "NO_MESSAGE"}

    chat = message.get("chat", {}) or {}
    chat_id = chat.get("id")
    text = message.get("text") or message.get("caption") or ""
    sender_user = message.get("from", {}) or {}
    sender_name = sender_user.get("first_name") or sender_user.get("username") or str(chat_id)

    # 1. Handle conversational space binding command: /bind <client_id> <space_type> [party_id]
    clean_text = text.strip()
    if clean_text.startswith("/bind"):
        parts = clean_text.split()
        if len(parts) >= 3:
            b_client_id = parts[1].strip()
            b_space_type = parts[2].strip().upper()
            b_party = parts[3].strip() if len(parts) >= 4 else None
            valid_spaces = ["VENDOR_SPACE", "CUSTOMER_SPACE", "INTERNAL_CONTROLLER_SPACE", "EXTERNAL_AUDITOR_SPACE"]
            if b_space_type not in valid_spaces:
                await tg.send_message(
                    chat_id,
                    f"Invalid space type. Must be one of: {', '.join(valid_spaces)}"
                )
                return {"ok": False, "error": "Invalid space type"}
            from app.models.db_models import TelegramSpaceBinding
            binding = db.exec(
                select(TelegramSpaceBinding).where(TelegramSpaceBinding.chat_id == str(chat_id).strip())
            ).first()
            if not binding:
                binding = TelegramSpaceBinding(chat_id=str(chat_id).strip(), client_id=b_client_id)
            binding.client_id = b_client_id
            binding.space_type = b_space_type
            binding.linked_party_id = b_party
            binding.space_title = chat.get("title") or f"{b_client_id} Space"
            binding.is_active = True
            db.add(binding)
            db.commit()
            await tg.send_message(
                chat_id,
                f"Space successfully bound to client '<b>{b_client_id}</b>' as <b>{b_space_type}</b>."
            )
            return {"ok": True, "action": "bound", "client_id": b_client_id, "space_type": b_space_type}
        else:
            await tg.send_message(
                chat_id,
                "Usage: <code>/bind &lt;client_id&gt; &lt;space_type&gt; [party_id]</code>\nValid Spaces: VENDOR_SPACE, CUSTOMER_SPACE, INTERNAL_CONTROLLER_SPACE, EXTERNAL_AUDITOR_SPACE"
            )
            return {"ok": False, "error": "Invalid /bind command format"}

    # Check for document or photo
    doc = message.get("document")
    photos = message.get("photo")

    file_bytes: Optional[bytes] = None
    filename = "invoice.pdf"
    mime_type = "application/pdf"

    if doc and isinstance(doc, dict):
        file_id = doc.get("file_id")
        filename = doc.get("file_name") or f"doc_{file_id}.pdf"
        mime_type = doc.get("mime_type") or "application/pdf"
        if file_id:
            file_bytes, _ = await tg.download_file(file_id)
    elif photos and isinstance(photos, list) and len(photos) > 0:
        best_photo = photos[-1]
        file_id = best_photo.get("file_id")
        filename = f"photo_{file_id}.jpg"
        mime_type = "image/jpeg"
        if file_id:
            file_bytes, _ = await tg.download_file(file_id)

    # Resolve client and agent
    try:
        client, agent = AgentCommsService.resolve_agent_by_telegram(
            session=db,
            chat_id=chat_id,
            message_text=text,
            client_id_hint=client_id_hint,
        )
    except Exception as e:
        logger.warning(f"Telegram agent resolution notice: {e}")
        if chat_id:
            await tg.send_message(chat_id, f"Could not route message to a registered client: {e}")
        return {"ok": False, "error": str(e)}

    # Enforce strict silence if the resolved agent is deactivated
    is_ag_active = agent.get("is_active", agent.get("active", True))
    try:
        from app.models.db_models import AccountingAgent as _AA
        db_ag = db.exec(
            select(_AA).where(_AA.id == str(agent.get("id") or ""), _AA.client_id == client.id)
        ).first()
        if db_ag is not None:
            is_ag_active = bool(db_ag.is_active)
    except Exception:
        pass

    if is_ag_active is False:
        logger.info(f"Ignored Telegram inbound for deactivated agent '{agent.get('id')}' on client '{client.id}'.")
        return {"ok": True, "status": "IGNORED_DEACTIVATED_AGENT"}

    # If document/photo was provided, process as Vendor Invoice with F-AP Agent
    if file_bytes:
        res = await AgenticBrainService.execute_tool(
            db=db,
            client=client,
            agent=agent,
            tool_name="process_and_post_vendor_invoice",
            tool_input={
                "file_bytes": file_bytes,
                "filename": filename,
                "mime_type": mime_type,
                "telegram_chat_id": chat_id,
            },
        )
        return {"ok": True, "result": res}

    # Text-only inquiry
    processed = await AgentCommsService.process_inbound_agent_message(
        session=db,
        client=client,
        agent=agent,
        channel="TELEGRAM",
        sender_address=str(chat_id),
        recipient_address=agent.get("telegram_bot_username") or "TelegramBot",
        body_text=text,
        subject=None,
        attachments=None,
        send_external_reply=True,
    )
    return {"ok": True, "result": processed}


# -------------------------------------------------------------------------
# 2. Admin-Authenticated Agent Discovery, Messaging & WhatsApp Setup
# -------------------------------------------------------------------------

@router.get("", summary="List All Autonomous Accounting Agents Across Clients")
async def list_all_agents(
    client_id: Optional[str] = Query(default=None),
    organization_id: Optional[str] = Query(default=None),
    db: Session = Depends(get_db_session),
    _admin: dict = Depends(require_admin_user),
) -> Dict[str, Any]:
    """Returns all configured agents across clients (or for a specific client) with communication & knowledge stats."""
    AgentCommsService.ensure_table(db)
    ClientKnowledgeService.ensure_table(db)

    stmt = select(ClientOrganization)
    if client_id and client_id.upper() != "ALL":
        verify_client_access(db, _admin, client_id, allow_missing_for_platform_admin=True)
        stmt = stmt.where(ClientOrganization.id == client_id)
    else:
        allowed_clients = get_accessible_client_ids(db, _admin, organization_id)
        if allowed_clients is not None:
            if not allowed_clients:
                return {"total_agents": 0, "agents": []}
            stmt = stmt.where(ClientOrganization.id.in_(sorted(allowed_clients)))
    clients = db.exec(stmt).all()

    agents_out: List[Dict[str, Any]] = []
    for c in clients:
        synced_agents = AgentCommsService.sync_client_agents_list(c)
        kb_entries = ClientKnowledgeService.list_knowledge(db, client_id=c.id, active_only=True)
        msgs = db.exec(select(AgentMessage).where(AgentMessage.client_id == c.id)).all()

        for ag in synced_agents:
            ag_id = ag.get("id")
            ag_kb_count = sum(1 for k in kb_entries if k.agent_id in ("ALL", None, "", ag_id))
            ag_msg_count = sum(1 for m in msgs if m.agent_id == ag_id)
            agents_out.append({
                **ag,
                "client_id": c.id,
                "client_name": c.name,
                "knowledge_count": ag_kb_count,
                "messages_count": ag_msg_count,
            })

    return {
        "total_agents": len(agents_out),
        "agents": agents_out,
    }


@router.post("/heartbeat", summary="Trigger Autonomous Multi-Frequency Agent Heartbeat & Watchdog Sweep")
async def trigger_agents_heartbeat(
    payload: Optional[HeartbeatTriggerPayload] = None,
    client_id: Optional[str] = Query(default=None),
    force: Optional[bool] = Query(default=None),
    db: Session = Depends(get_db_session),
    _admin: dict = Depends(require_admin_user),
) -> Dict[str, Any]:
    """
    Evaluates all active autonomous agents across clients (or for a single client)
    against their configured schedule_frequency, executes due ReAct autonomous cycles,
    and checks SLA clarification timeouts.
    """
    from app.services.agentic_brain_service import AgenticBrainService

    eff_client = client_id or (payload.client_id if payload else None)
    allowed_clients = None
    if eff_client:
        verify_client_access(db, _admin, eff_client, allow_missing_for_platform_admin=True)
    else:
        allowed_clients = get_accessible_client_ids(db, _admin)

    eff_force = bool(force if force is not None else (payload.force if payload else False))
    eff_month = payload.month if payload else None
    eff_year = payload.year if payload else None

    return await AgenticBrainService.run_due_agents_heartbeat(
        db=db,
        client_id=eff_client,
        force=eff_force,
        month=eff_month,
        year=eff_year,
        allowed_client_ids=allowed_clients,
    )


@router.get("/{client_id}/{agent_id}/messages", summary="Get Multi-Channel Conversation History for an Agent")
async def list_agent_messages(
    client_id: str,
    agent_id: str,
    channel: Optional[str] = Query(default=None, description="EMAIL, TELEGRAM, IN_APP, or ALL"),
    limit: int = Query(default=100, ge=1, le=500),
    db: Session = Depends(get_db_session),
    _admin: dict = Depends(require_admin_user),
) -> Dict[str, Any]:
    """Returns chronological Email, Telegram, and In-App messages for a specific Agent (or ALL agents on a client)."""
    verify_client_access(db, _admin, client_id, allow_missing_for_platform_admin=True)
    AgentCommsService.ensure_table(db)
    from app.api.v1.clients import get_client_id_aliases
    aliases = get_client_id_aliases(client_id) or [client_id]

    stmt = select(AgentMessage).where(AgentMessage.client_id.in_(aliases))
    if agent_id and agent_id.upper() != "ALL":
        stmt = stmt.where(AgentMessage.agent_id == agent_id)
    if channel and channel.upper() != "ALL":
        stmt = stmt.where(AgentMessage.channel == channel.upper())

    rows = db.exec(stmt.order_by(AgentMessage.id.asc()).limit(limit)).all()
    return {
        "client_id": client_id,
        "agent_id": agent_id,
        "total": len(rows),
        "count": len(rows),
        "messages": [r.model_dump() for r in rows],
    }


@router.post("/{client_id}/{agent_id}/message", summary="Send or Simulate a Message to an Agent via Email, Telegram, or In-App")
async def send_message_to_agent(
    client_id: str,
    agent_id: str,
    payload: DirectAgentMessagePayload,
    db: Session = Depends(get_db_session),
    admin: dict = Depends(require_admin_user),
) -> Dict[str, Any]:
    """
    Allows an accountant or user to communicate with a specific Agent via IN_APP, EMAIL, or TELEGRAM,
    triggering the Gemini AI Engine, learning any taught rules, and returning the AI response.
    """
    client = verify_client_access(db, admin, client_id)

    agents = AgentCommsService.sync_client_agents_list(client)
    target_agent = next((a for a in agents if a.get("id") == agent_id), None)
    if not target_agent:
        if agents:
            target_agent = agents[0]
        else:
            target_agent = AgentCommsService.enrich_agent_metadata(
                client.id,
                {"id": agent_id or f"agent_{client.id}_ar", "name": "Primary Accounting Agent", "section": "AR"},
                client.custom_config,
            )

    ch = (payload.channel or "IN_APP").upper()
    sender = payload.sender_address or (
        admin.get("email", "accountant@service4gh.com")
        if ch in ("EMAIL", "IN_APP")
        else "telegram_user"
    )
    recipient = (
        str(target_agent.get("agent_email"))
        if ch == "EMAIL"
        else str(target_agent.get("telegram_chat_id") or "telegram_chat")
        if ch == "TELEGRAM"
        else str(target_agent.get("name"))
    )

    result = await AgentCommsService.process_inbound_agent_message(
        session=db,
        client=client,
        agent=target_agent,
        channel=ch,
        sender_address=sender,
        recipient_address=recipient,
        body_text=payload.message,
        subject=payload.subject,
        attachments=payload.attachments,
        send_external_reply=payload.send_external_reply,
    )
    return result


@router.post("/{client_id}/{agent_id}/execute-goal", summary="Execute Natural-Language Goal or Autonomous ReAct Cycle")
async def execute_agent_goal(
    client_id: str,
    agent_id: str,
    payload: ExecuteAgentGoalPayload,
    db: Session = Depends(get_db_session),
    admin: dict = Depends(require_admin_user),
) -> Dict[str, Any]:
    """
    Runs the true agentic ReAct loop (Perceive -> Plan -> Act -> Verify -> Learn)
    for any natural-language goal or autonomous close cycle on the specified agent.
    """
    from app.services.agentic_brain_service import AUTONOMY_LEVELS, AgenticBrainService

    if payload.autonomy_override and payload.autonomy_override not in AUTONOMY_LEVELS:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid autonomy_override '{payload.autonomy_override}'. Allowed: {', '.join(AUTONOMY_LEVELS)}",
        )

    verify_client_access(db, admin, client_id, allow_missing_for_platform_admin=True)
    client, agent = AgenticBrainService.resolve_client_and_agent(db, client_id=client_id, agent_id=agent_id)
    if not client or not agent:
        raise HTTPException(status_code=404, detail=f"Client '{client_id}' or agent '{agent_id}' not found.")
    verify_client_access(db, admin, client.id)

    run_data = await AgenticBrainService.plan_and_execute_goal(
        db=db,
        client=client,
        agent=agent,
        goal=payload.goal,
        trigger_type="MANUAL_UI",
        trigger_source=admin.get("email", "accountant@service4gh.com"),
        month=payload.month,
        year=payload.year,
        autonomy_override=payload.autonomy_override,
        explicit_human_command=payload.explicit_human_command,
    )
    return {"success": True, "run": run_data}


@router.get("/{client_id}/{agent_id}/runs", summary="List Agent Reasoning & Autonomous Execution Runs")
async def list_agent_runs(
    client_id: str,
    agent_id: str,
    limit: int = Query(default=30, ge=1, le=200),
    db: Session = Depends(get_db_session),
    _admin: dict = Depends(require_admin_user),
) -> Dict[str, Any]:
    """Returns historical ReAct reasoning traces and tool execution telemetry for an agent."""
    from app.services.agentic_brain_service import AgenticBrainService

    verify_client_access(db, _admin, client_id, allow_missing_for_platform_admin=True)
    runs = AgenticBrainService.list_runs(db=db, client_id=client_id, agent_id=agent_id, limit=limit)
    return {
        "client_id": client_id,
        "agent_id": agent_id,
        "count": len(runs),
        "runs": runs,
    }


@router.patch("/{client_id}/{agent_id}/autonomy", summary="Update Agent Autonomy Level & Watchdog Policies")
async def update_agent_autonomy_policy(
    client_id: str,
    agent_id: str,
    payload: UpdateAgentAutonomyPayload,
    db: Session = Depends(get_db_session),
    admin: dict = Depends(require_admin_user),
) -> Dict[str, Any]:
    """Updates an autonomous agent's autonomy_level, schedule_frequency, approval thresholds, and reactive settings."""
    from app.services.agentic_brain_service import AUTONOMY_LEVELS, AgenticBrainService

    if payload.autonomy_level is not None and payload.autonomy_level not in AUTONOMY_LEVELS:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid autonomy_level '{payload.autonomy_level}'. Allowed: {', '.join(AUTONOMY_LEVELS)}",
        )

    verify_client_access(db, admin, client_id, allow_missing_for_platform_admin=True)
    client, existing_agent = AgenticBrainService.resolve_client_and_agent(db, client_id=client_id, agent_id=agent_id)
    if not client:
        raise HTTPException(status_code=404, detail=f"Client '{client_id}' not found.")
    verify_client_access(db, admin, client.id)

    agents_list = AgentCommsService.sync_client_agents_list(client)
    updated_agent = None
    for idx, ag in enumerate(agents_list):
        if str(ag.get("id")) == str(agent_id):
            ag_copy = dict(ag)
            if payload.autonomy_level is not None:
                ag_copy["autonomy_level"] = payload.autonomy_level
            if payload.schedule_frequency is not None:
                ag_copy["schedule_frequency"] = payload.schedule_frequency
            if payload.auto_approve_threshold is not None:
                ag_copy["auto_approve_threshold"] = float(payload.auto_approve_threshold)
            if payload.auto_apply_knowledge is not None:
                ag_copy["auto_apply_knowledge"] = payload.auto_apply_knowledge
            if payload.auto_query_anomalies is not None:
                ag_copy["auto_query_anomalies"] = payload.auto_query_anomalies
            if payload.proactive_SLA_reminders is not None:
                ag_copy["proactive_SLA_reminders"] = payload.proactive_SLA_reminders
            updated_agent = AgentCommsService.enrich_agent_metadata(client.id, ag_copy, client.custom_config)
            agents_list[idx] = updated_agent
            break

    if updated_agent is None:
        raise HTTPException(status_code=404, detail=f"Agent '{agent_id}' not found on client '{client_id}'.")

    client.agents = agents_list
    client.pipelines = agents_list
    client.updated_at = datetime.now(timezone.utc)
    flag_modified(client, "agents")
    flag_modified(client, "pipelines")
    db.add(client)
    db.commit()

    AuditService.log(
        client_id=client.id,
        action="AGENT_AUTONOMY_POLICY_UPDATED",
        actor_email=admin.get("email", "admin"),
        details={
            "agent_id": agent_id,
            "autonomy_level": updated_agent.get("autonomy_level"),
            "schedule_frequency": updated_agent.get("schedule_frequency"),
            "auto_approve_threshold": updated_agent.get("auto_approve_threshold"),
        },
    )

    return {"success": True, "agent": updated_agent}


@router.post("/{client_id}/f-ap/process-invoice", summary="Direct Vendor Invoice Processing for F-AP Agent")
async def process_vendor_invoice_upload(
    client_id: str,
    file: UploadFile = File(...),
    erp_platform: Optional[str] = Form(default="zoho"),
    apply_wht: bool = Form(default=True),
    is_service: bool = Form(default=False),
    country_code: Optional[str] = Form(default="GH"),
    db: Session = Depends(get_db_session),
    _admin: dict = Depends(require_admin_user),
) -> Dict[str, Any]:
    """Uploads a vendor invoice PDF or image directly to the F-AP Agent for OCR, statutory tax audit, deduplication, and ERP bill creation."""
    from app.services.agentic_brain_service import AgenticBrainService

    verify_client_access(db, _admin, client_id, allow_missing_for_platform_admin=True)
    client = db.exec(select(ClientOrganization).where(ClientOrganization.id == client_id)).first()
    if not client:
        raise HTTPException(status_code=404, detail=f"Client '{client_id}' not found.")

    file_bytes = await file.read()
    if not file_bytes:
        raise HTTPException(status_code=400, detail="Uploaded file is empty.")

    agent = None
    for ag in (client.agents or []) + (client.pipelines or []):
        if ag.get("section") in ("F_AP", "AP") or ag.get("entity_type") in ("ap_vendor_bill", "ap_invoice"):
            agent = ag
            break
    if not agent:
        agent = {
            "id": f"agent_{client.id}_f_ap",
            "name": "Forwarding AP Agent",
            "section": "F_AP",
        }

    res = await AgenticBrainService.execute_tool(
        db=db,
        client=client,
        agent=agent,
        tool_name="process_and_post_vendor_invoice",
        tool_input={
            "file_bytes": file_bytes,
            "filename": file.filename or "vendor_invoice.pdf",
            "mime_type": file.content_type or "application/pdf",
            "erp_platform": erp_platform or "zoho",
            "apply_wht": apply_wht,
            "is_service": is_service,
            "country_code": country_code or "GH",
        },
    )
    return res

