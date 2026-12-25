"""Autonomous Accounting Agent Communication & AI Response Engine (Email, WhatsApp & In-App)."""

import re
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple
from sqlmodel import Session, select, or_
from sqlalchemy.orm.attributes import flag_modified

from app.config import settings
from app.models.db_models import (
    AgentMessage,
    BankTransaction,
    ClientContact,
    ClientKnowledgeEntry,
    ClientOrganization,
    FirmTeamMember,
    StagedTransaction,
)
from app.services.client_knowledge_service import ClientKnowledgeService
from app.services.mailjet_service import MailjetService
from app.services.whatsapp_service import WhatsAppService, normalize_phone
from app.services.audit_service import AuditService
from app.utils.logging import get_logger

logger = get_logger("agent_comms")


def slugify_token(text: str) -> str:
    """Converts an arbitrary string into a clean lowercase alphanumeric/underscore slug."""
    cleaned = re.sub(r"[^a-zA-Z0-9]+", "_", (text or "").strip().lower()).strip("_")
    return cleaned or "agent"


class AgentCommsService:
    """
    Coordinates multi-channel communication (Dedicated Email, Multi-Tenant WhatsApp, and In-App)
    with client-specific Autonomous Accounting Agents powered by the Gemini AI Engine.
    """

    @staticmethod
    def ensure_table(session: Session) -> None:
        """Ensures the agent_messages table exists in SQLite/PostgreSQL."""
        try:
            engine = session.get_bind()
            AgentMessage.__table__.create(engine, checkfirst=True)
        except Exception as e:
            logger.debug(f"ensure_table notice for agent_messages: {e}")

    @classmethod
    def format_default_agent_email(
        cls,
        client_id: str,
        agent_id: str,
        agent_name: str,
        section: str = "AR",
        tenant_code: Optional[str] = None,
    ) -> str:
        """Generates a deterministic, globally unique dedicated email address for an agent instance across tenants."""
        domain = settings.AGENT_EMAIL_DOMAIN or "agents.service4gh.com"
        clean_tenant = re.sub(r"[^a-z0-9]", "", (tenant_code or "sub").lower())[:8] or "sub"
        c_slug = slugify_token(client_id).replace("_", "-")[:16]
        uid_short = re.sub(r"[^a-z0-9]", "", client_id.lower())[:4] or "0000"
        clean_sec = "f-ap" if section.upper() in ("F_AP", "AP") else slugify_token(section or "ar").replace("_", "-")
        return f"{clean_tenant}-{c_slug}-{uid_short}.{clean_sec}@{domain}"

    @classmethod
    def enrich_agent_metadata(
        cls,
        client_id: str,
        agent_data: Dict[str, Any],
        client_custom_config: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """
        Ensures an agent (pipeline) dictionary has complete Agent Identity & Multi-Channel fields:
          - id, name, section, entity_type
          - agent_email (dedicated email address per agent instance)
          - telegram_enabled, telegram_bot_username, telegram_chat_id
          - telegram_webhook_url, email_webhook_url
        """
        enriched = dict(agent_data or {})
        agent_id = str(enriched.get("id") or f"agent_{int(datetime.now(timezone.utc).timestamp())}")
        enriched["id"] = agent_id
        section = str(enriched.get("section") or enriched.get("pipeline_type") or "AR").upper()
        enriched["section"] = section
        agent_name = str(enriched.get("name") or f"{section} Accounting Agent")
        enriched["name"] = agent_name

        custom_cfg = client_custom_config or {}
        tenant_code = (
            custom_cfg.get("tenant_id")
            or custom_cfg.get("tenant_code")
            or custom_cfg.get("organization_id")
            or "sub"
        )

        if not enriched.get("agent_email"):
            enriched["agent_email"] = cls.format_default_agent_email(
                client_id, agent_id, agent_name, section, tenant_code=tenant_code
            )

        enriched.setdefault("autonomy_level", "semi_autonomous")
        enriched.setdefault("schedule_frequency", "daily_morning")
        if enriched.get("auto_approve_threshold") is None:
            enriched["auto_approve_threshold"] = 0.92
        enriched.setdefault("auto_apply_knowledge", True)
        enriched.setdefault("auto_query_anomalies", False)
        enriched.setdefault("proactive_SLA_reminders", True)

        telegram_cfg = custom_cfg.get("telegram_config") or {}
        enriched["telegram_enabled"] = bool(enriched.get("telegram_enabled", True))
        enriched["telegram_bot_username"] = (
            enriched.get("telegram_bot_username")
            or telegram_cfg.get("bot_username")
            or settings.TELEGRAM_BOT_USERNAME
        )
        enriched["telegram_chat_id"] = (
            enriched.get("telegram_chat_id")
            or telegram_cfg.get("default_chat_id")
            or ""
        )

        base_url = (settings.APP_BASE_URL or "https://aut.service4gh.com").rstrip("/")
        enriched["telegram_webhook_url"] = f"{base_url}/api/v1/agents/webhooks/telegram/{client_id}"
        enriched["email_webhook_url"] = f"{base_url}/api/v1/agents/webhooks/email"
        return enriched

    @classmethod
    def sync_client_agents_list(
        cls, client: ClientOrganization, session: Optional[Session] = None
    ) -> List[Dict[str, Any]]:
        """
        Synchronizes `client.agents` and `client.pipelines`, enriching every agent instance
        with its dedicated email address and WhatsApp configuration, and keeping the canonical
        `accounting_agents` table in sync.
        """
        from app.models.db_models import AccountingAgent

        db_records: List[AccountingAgent] = []
        if session is not None:
            try:
                db_records = session.exec(
                    select(AccountingAgent).where(AccountingAgent.client_id == client.id)
                ).all()
            except Exception:
                db_records = []

        # Merge database records with in-memory JSON list
        raw_list = list(client.agents or client.pipelines or [])
        seen_ids = set()
        merged_items: List[Dict[str, Any]] = []

        for rec in db_records:
            rec_dict = rec.model_dump(mode="json")
            if rec.config_metadata:
                rec_dict.update({k: v for k, v in rec.config_metadata.items() if k not in rec_dict or not rec_dict[k]})
            rec_id = str(rec_dict.get("id"))
            if rec_id and rec_id not in seen_ids:
                seen_ids.add(rec_id)
                merged_items.append(rec_dict)

        for item in raw_list:
            if isinstance(item, dict):
                i_id = str(item.get("id") or item.get("pipeline_id") or "")
                if i_id and i_id not in seen_ids:
                    seen_ids.add(i_id)
                    merged_items.append(item)
                    if session is not None:
                        try:
                            existing_row = session.get(AccountingAgent, i_id)
                            if existing_row is None:
                                # Persist newly found agent to accounting_agents table inside a savepoint
                                sec = str(item.get("section") or item.get("pipeline_type") or "AR").upper()
                                ag_name = str(item.get("name") or f"{client.name} {sec} Agent")
                                is_pipe = i_id.startswith("pipe_")
                                with session.begin_nested():
                                    new_row = AccountingAgent(
                                        id=i_id,
                                        client_id=client.id,
                                        organization_id=client.organization_id,
                                        name=ag_name,
                                        short_name=item.get("short_name") or ag_name,
                                        section=sec,
                                        is_stock_template=False,
                                        template_id=item.get("template_id"),
                                        description=item.get("description") or item.get("human_instructions"),
                                        badge=item.get("badge") or ("Client Pipeline" if is_pipe else "Custom Agent"),
                                        source_type=item.get("source_type") or "email",
                                        source_identifier=item.get("source_identifier") or item.get("folder_id"),
                                        schedule=item.get("schedule") or "Daily @ 08:00 UTC",
                                        human_instructions=item.get("human_instructions"),
                                        agent_email=item.get("agent_email"),
                                        is_active=bool(item.get("is_active", item.get("active", True))),
                                        config_metadata=item,
                                    )
                                    session.add(new_row)
                                session.commit()
                        except Exception:
                            try:
                                session.rollback()
                            except Exception:
                                pass

        enriched_list = [
            cls.enrich_agent_metadata(client.id, item, client.custom_config)
            for item in merged_items
            if isinstance(item, dict)
        ]
        client.agents = enriched_list
        client.pipelines = enriched_list
        return enriched_list

    @classmethod
    def resolve_agent_by_email(
        cls,
        session: Session,
        recipient_email: str,
        subject: Optional[str] = None,
        body_text: Optional[str] = None,
        client_id_hint: Optional[str] = None,
        agent_id_hint: Optional[str] = None,
    ) -> Tuple[ClientOrganization, Dict[str, Any]]:
        """
        Resolves a target (ClientOrganization, agent_dict) from an inbound email address
        (e.g. 'anr-group.daily-slips@agents.service4gh.com' or 'bills@anrgroup.com').
        """
        clients = session.exec(select(ClientOrganization)).all()
        if not clients:
            raise ValueError("No client organizations registered.")

        clean_to = (recipient_email or "").strip().lower()
        # Extract email inside angle brackets if formatted as "Name <addr@domain>"
        m_angle = re.search(r"<([^>]+)>", clean_to)
        if m_angle:
            clean_to = m_angle.group(1).strip().lower()

        from app.models.db_models import AccountingAgent
        from sqlalchemy import func

        # 0. Explicit hints if provided
        if client_id_hint:
            for c in clients:
                if c.id == client_id_hint:
                    agents = cls.sync_client_agents_list(c, session=session)
                    if agent_id_hint:
                        for ag in agents:
                            if ag.get("id") == agent_id_hint:
                                return c, ag
                    if agents:
                        return c, agents[0]

        # 0b. Direct AccountingAgent table lookup on exact agent_email
        if clean_to:
            try:
                db_ag = session.exec(
                    select(AccountingAgent).where(
                        func.lower(AccountingAgent.agent_email) == clean_to,
                        AccountingAgent.is_stock_template == False,
                    )
                ).first()
                if db_ag and db_ag.client_id:
                    matched_client = next((c for c in clients if c.id == db_ag.client_id), None)
                    if matched_client:
                        agents = cls.sync_client_agents_list(matched_client, session=session)
                        for ag in agents:
                            if ag.get("id") == db_ag.id:
                                return matched_client, ag
            except Exception:
                pass

        # 1. Exact match on agent_email or source_identifier across all clients
        for c in clients:
            agents = cls.sync_client_agents_list(c, session=session)
            for ag in agents:
                ag_email = str(ag.get("agent_email") or "").strip().lower()
                src_id = str(ag.get("source_identifier") or "").strip().lower()
                if clean_to and clean_to in (ag_email, src_id):
                    return c, ag

        # 2. Local-part prefix matching: e.g. "{client_slug}.{agent_slug}@..." or "{client_slug}+{agent_slug}@..."
        local_part = clean_to.split("@")[0] if "@" in clean_to else clean_to
        base_local = local_part.split("+")[0] if "+" in local_part else local_part
        if "." in base_local:
            prefix_client, prefix_agent = base_local.split(".", 1)
            norm_c = slugify_token(prefix_client)
            norm_c_base = re.sub(r"_[0-9]+$", "", norm_c)
            norm_a = slugify_token(prefix_agent)
            for c in clients:
                cid_slug = slugify_token(c.id)
                cname_slug = slugify_token(c.name)
                cid_base = re.sub(r"_[0-9]+$", "", cid_slug)
                cname_base = re.sub(r"_[0-9]+$", "", cname_slug)
                if (
                    cid_slug == norm_c
                    or cname_slug == norm_c
                    or (norm_c_base and (cid_base == norm_c_base or cname_base == norm_c_base))
                    or norm_c in cid_slug
                    or norm_c in cname_slug
                    or (cname_slug and cname_slug in norm_c)
                ):
                    agents = cls.sync_client_agents_list(c, session=session)
                    for ag in agents:
                        if (
                            norm_a in slugify_token(ag.get("id", ""))
                            or norm_a in slugify_token(ag.get("name", ""))
                            or norm_a == slugify_token(ag.get("section", ""))
                            or (norm_a in ("ap", "f-ap", "f_ap", "bills", "invoices") and str(ag.get("section", "")).upper() in ("AP", "F_AP"))
                            or (norm_a in ("ar", "slips", "sales") and str(ag.get("section", "")).upper() in ("AR", "DAILY_SLIPS"))
                            or (norm_a in ("bank", "treasury", "recon") and str(ag.get("section", "")).upper() == "BANK")
                            or (norm_a in ("gl", "closing") and str(ag.get("section", "")).upper() == "GL")
                            or (norm_a in ("fr", "reports") and str(ag.get("section", "")).upper() == "FR")
                        ):
                            return c, ag

                    # Intent fallback if agent not matched directly by slug
                    combined_text = f"{subject or ''} {body_text or ''}".lower()
                    if any(k in combined_text for k in ["bill", "vendor", "payable", "supplier", "wht"]):
                        ap_ag = next((a for a in agents if str(a.get("section", "")).upper() in ("AP", "F_AP")), None)
                        if ap_ag:
                            return c, ap_ag
                    if any(k in combined_text for k in ["slip", "delivery note", "customer", "waybill"]):
                        ar_ag = next((a for a in agents if str(a.get("section", "")).upper() in ("AR", "DAILY_SLIPS")), None)
                        if ar_ag:
                            return c, ar_ag
                    if any(k in combined_text for k in ["bank", "statement", "momo", "reconcil"]):
                        bank_ag = next((a for a in agents if str(a.get("section", "")).upper() == "BANK"), None)
                        if bank_ag:
                            return c, bank_ag
                    if agents:
                        return c, agents[0]

        # 3. Match client.source_email or client_id/name in recipient address
        for c in clients:
            if (
                (c.source_email and c.source_email.strip().lower() == clean_to)
                or (slugify_token(c.id) in slugify_token(local_part))
                or (slugify_token(c.name) in slugify_token(local_part))
            ):
                agents = cls.sync_client_agents_list(c, session=session)
                if agents:
                    return c, agents[0]

        # 4. Fallback only if recipient address was empty/unspecified
        if not clean_to:
            primary_client = clients[0]
            agents = cls.sync_client_agents_list(primary_client)
            if not agents:
                default_ag = cls.enrich_agent_metadata(
                    primary_client.id,
                    {"id": f"agent_{primary_client.id}_ar", "name": "Primary Accounting Agent", "section": "AR"},
                    primary_client.custom_config,
                )
                return primary_client, default_ag
            return primary_client, agents[0]

        # 5. Quarantine unrecognized addresses in multi-tenant SaaS environments
        raise ValueError(f"Unrecognized agent recipient email address: '{recipient_email}'. No registered agent matches this inbox.")

    @classmethod
    def resolve_agent_by_whatsapp(
        cls,
        session: Session,
        sender_phone: str,
        recipient_phone_or_id: Optional[str],
        message_text: str,
        client_id_hint: Optional[str] = None,
        agent_id_hint: Optional[str] = None,
    ) -> Tuple[ClientOrganization, Dict[str, Any]]:
        """
        Resolves a target (ClientOrganization, agent_dict) for an inbound WhatsApp message:
          1. Explicit client_id_hint / agent_id_hint (from per-tenant webhook URL).
          2. Dedicated Tenant WhatsApp Business Number match (matching recipient phone_number_id or phone number).
          3. @routing_tag prefix in message_text (e.g. '@anr_group.daily_slips').
          4. Sender phone match against ClientContact or FirmTeamMember or recent AgentMessage history.
        """
        clients = session.exec(select(ClientOrganization)).all()
        if not clients:
            raise ValueError("No client organizations registered.")

        clean_sender = normalize_phone(sender_phone)
        clean_recipient = normalize_phone(recipient_phone_or_id)
        raw_recipient_id = str(recipient_phone_or_id or "").strip()
        text_low = (message_text or "").strip().lower()

        def pick_agent_for_client(c: ClientOrganization, ag_hint: Optional[str] = None) -> Dict[str, Any]:
            agents = cls.sync_client_agents_list(c)
            if ag_hint:
                for ag in agents:
                    if (
                        ag.get("id") == ag_hint
                        or slugify_token(ag.get("section", "")) == slugify_token(ag_hint)
                        or slugify_token(ag_hint) in slugify_token(ag.get("name", ""))
                    ):
                        return ag
            # Also check if message text mentions AR, AP, or Bank
            for ag in agents:
                sec = str(ag.get("section") or "").upper()
                if sec == "BANK" and any(k in text_low for k in ["bank", "momo", "reconcil", "debit", "statement"]):
                    return ag
                if sec == "AP" and any(k in text_low for k in ["vendor", "bill", "payable", "supplier", "expense"]):
                    return ag
                if sec == "AR" and any(k in text_low for k in ["invoice", "customer", "slip", "receivable", "laundry"]):
                    return ag
            if agents:
                return agents[0]
            return cls.enrich_agent_metadata(
                c.id,
                {"id": f"agent_{c.id}_ar", "name": "Primary Accounting Agent", "section": "AR"},
                c.custom_config,
            )

        # 1. Explicit client_id_hint (e.g. from /api/v1/agents/webhooks/whatsapp/{client_id})
        if client_id_hint:
            for c in clients:
                if c.id == client_id_hint:
                    return c, pick_agent_for_client(c, agent_id_hint)

        # 2. Match @routing_tag in message text (e.g. "@anr_group.daily_slips ...")
        tag_match = re.search(r"@([a-zA-Z0-9_\-]+(?:\.[a-zA-Z0-9_\-]+)?)", message_text or "")
        if tag_match:
            tag_val = tag_match.group(0).lower()
            tag_body = tag_match.group(1).lower()
            for c in clients:
                agents = cls.sync_client_agents_list(c)
                for ag in agents:
                    r_tag = str(ag.get("whatsapp_routing_tag") or "").lower()
                    if r_tag == tag_val or slugify_token(ag.get("id", "")) == slugify_token(tag_body):
                        return c, ag
                if slugify_token(c.id) in slugify_token(tag_body):
                    part_after = tag_body.split(".", 1)[1] if "." in tag_body else None
                    return c, pick_agent_for_client(c, part_after)

        # 3. Dedicated Tenant WhatsApp Business Number match (SaaS BYOWN mode)
        if raw_recipient_id or clean_recipient:
            for c in clients:
                custom_cfg = c.custom_config or {}
                wa_cfg = custom_cfg.get("whatsapp_config") or {}
                cfg_phone = normalize_phone(wa_cfg.get("whatsapp_phone_number"))
                cfg_pid = str(wa_cfg.get("whatsapp_phone_number_id") or "").strip()

                agents = cls.sync_client_agents_list(c)
                for ag in agents:
                    ag_phone = normalize_phone(ag.get("whatsapp_phone_number"))
                    ag_pid = str(ag.get("whatsapp_phone_number_id") or "").strip()
                    if ag.get("whatsapp_mode") in ("dedicated_meta", "dedicated_twilio"):
                        if (ag_pid and ag_pid == raw_recipient_id) or (
                            ag_phone and clean_recipient and ag_phone == clean_recipient
                        ):
                            return c, ag

                if (cfg_pid and cfg_pid == raw_recipient_id) or (
                    cfg_phone and clean_recipient and cfg_phone == clean_recipient
                ):
                    return c, pick_agent_for_client(c, agent_id_hint)

        # 4. Match sender_phone against ClientContact or recent conversation history
        if clean_sender:
            contacts = session.exec(select(ClientContact)).all()
            for ct in contacts:
                if normalize_phone(ct.phone) == clean_sender:
                    for c in clients:
                        if c.id == ct.client_id:
                            return c, pick_agent_for_client(c, agent_id_hint)

            cls.ensure_table(session)
            last_msg = session.exec(
                select(AgentMessage)
                .where(AgentMessage.channel == "WHATSAPP")
                .where(AgentMessage.sender_address == clean_sender)
                .order_by(AgentMessage.id.desc())
            ).first()
            if last_msg:
                for c in clients:
                    if c.id == last_msg.client_id:
                        return c, pick_agent_for_client(c, last_msg.agent_id)

        # 5. Default fallback
        primary_client = clients[0]
        return primary_client, pick_agent_for_client(primary_client, agent_id_hint)

    @classmethod
    def resolve_agent_by_telegram(
        cls,
        session: Session,
        chat_id: str or int,
        message_text: str = "",
        client_id_hint: Optional[str] = None,
        agent_id_hint: Optional[str] = None,
    ) -> Tuple[ClientOrganization, Dict[str, Any]]:
        """Resolves target (ClientOrganization, agent_dict) for inbound Telegram messages."""
        clients = session.exec(select(ClientOrganization)).all()
        if not clients:
            raise ValueError("No client organizations registered.")

        # 0. Check registered TelegramSpaceBinding
        from app.models.db_models import TelegramSpaceBinding
        str_chat_id = str(chat_id).strip()
        binding = session.exec(
            select(TelegramSpaceBinding).where(
                TelegramSpaceBinding.chat_id == str_chat_id,
                TelegramSpaceBinding.is_active == True,
            )
        ).first()
        if binding:
            matched_c = next((c for c in clients if c.id == binding.client_id), None)
            if matched_c:
                agents = cls.sync_client_agents_list(matched_c)
                if binding.space_type == "VENDOR_SPACE":
                    ag = next((a for a in agents if str(a.get("section", "")).upper() in ("F_AP", "AP")), None)
                    if ag:
                        return matched_c, ag
                elif binding.space_type == "CUSTOMER_SPACE":
                    ag = next((a for a in agents if str(a.get("section", "")).upper() in ("AR", "DAILY_SLIPS")), None)
                    if ag:
                        return matched_c, ag
                elif binding.space_type == "EXTERNAL_AUDITOR_SPACE":
                    ag = next((a for a in agents if str(a.get("section", "")).upper() in ("FR", "GL")), None)
                    if ag:
                        return matched_c, ag
                for ag in agents:
                    if str(ag.get("section", "")).upper() in ("F_AP", "AP"):
                        return matched_c, ag
                if agents:
                    return matched_c, agents[0]

        # 1. Explicit hint
        if client_id_hint:
            for c in clients:
                if c.id == client_id_hint:
                    agents = cls.sync_client_agents_list(c)
                    if agent_id_hint:
                        for ag in agents:
                            if ag.get("id") == agent_id_hint:
                                return c, ag
                    for ag in agents:
                        if str(ag.get("section", "")).upper() in ("F_AP", "AP"):
                            return c, ag
                    if agents:
                        return c, agents[0]

        # 2. Match chat_id in telegram_config
        str_chat_id = str(chat_id).strip()
        for c in clients:
            tg_cfg = (c.custom_config or {}).get("telegram_config") or {}
            saved_chat = str(tg_cfg.get("default_chat_id") or tg_cfg.get("chat_id") or "").strip()
            if saved_chat and saved_chat == str_chat_id:
                agents = cls.sync_client_agents_list(c)
                for ag in agents:
                    if str(ag.get("section", "")).upper() in ("F_AP", "AP"):
                        return c, ag
                if agents:
                    return c, agents[0]

        # 3. Routing tag e.g. @anr_group
        text_low = message_text.lower()
        for c in clients:
            if slugify_token(c.id) in slugify_token(text_low) or slugify_token(c.name) in slugify_token(text_low):
                agents = cls.sync_client_agents_list(c)
                for ag in agents:
                    if str(ag.get("section", "")).upper() in ("F_AP", "AP"):
                        return c, ag
                if agents:
                    return c, agents[0]

        # 4. Fallback to primary client
        primary_client = clients[0]
        agents = cls.sync_client_agents_list(primary_client)
        for ag in agents:
            if str(ag.get("section", "")).upper() in ("F_AP", "AP"):
                return primary_client, ag
        if agents:
            return primary_client, agents[0]

        default_ag = cls.enrich_agent_metadata(
            primary_client.id,
            {"id": f"agent_{primary_client.id}_f_ap", "name": "Forwarding AP Agent", "section": "F_AP"},
            primary_client.custom_config,
        )
        return primary_client, default_ag

    # =========================================================================
    # Cross-Domain Classification, Trust Gating, and Handover Routing
    # =========================================================================
    AR_DOCUMENT_KEYWORDS = [
        "delivery note", "delivery notes", "sales slip", "sales slips", "waybill", "waybills",
        "dispatch note", "dispatch notes", "dispatch slip", "dispatch slips", "customer invoice",
        "tally sheet", "tally sheets", "customer order", "goods delivery", "delivered to",
        "received by customer", "driver name", "vehicle reg", "vehicle number", "trip sheet",
        "daily slips", "daily slip", "customer slip", "customer delivery",
    ]

    AP_DOCUMENT_KEYWORDS = [
        "tax invoice", "vendor invoice", "vendor bill", "bill to", "supplier invoice",
        "purchase order", "wht", "withholding tax", "tin", "bank details", "payment terms",
        "commercial invoice", "proforma invoice", "vendor statement",
    ]

    BANK_DOCUMENT_KEYWORDS = [
        "bank statement", "account statement", "momo statement", "transaction statement",
        "opening balance", "closing balance", "credit alert",
    ]

    @classmethod
    def classify_inbound_payload_domain(
        cls,
        subject: str = "",
        body_text: str = "",
        attachments: Optional[List[Dict[str, Any]]] = None,
    ) -> Tuple[str, float, str]:
        """
        Classifies the accounting domain of an inbound payload:
        Returns (domain: "AR" | "AP" | "BANK" | "GL" | "UNKNOWN", confidence: float, reason: str).
        """
        text_content = f"{subject or ''} {body_text or ''}".lower()

        att_filenames = []
        for att in (attachments or []):
            if isinstance(att, dict):
                fname = str(att.get("filename") or att.get("file_name") or att.get("name") or "").lower()
                if fname:
                    att_filenames.append(fname)
        combined_files = " ".join(att_filenames)

        ar_score = 0
        ap_score = 0
        bank_score = 0

        for kw in cls.AR_DOCUMENT_KEYWORDS:
            if kw in text_content:
                ar_score += 2
            if kw in combined_files:
                ar_score += 3

        for fname in att_filenames:
            if re.search(r"\b(?:dn|slip|waybill|delivery|dispatch)[\-_0-9]", fname):
                ar_score += 3

        for kw in cls.AP_DOCUMENT_KEYWORDS:
            if kw in text_content:
                ap_score += 2
            if kw in combined_files:
                ap_score += 3

        for fname in att_filenames:
            if re.search(r"\b(?:inv|bill|po|tax)[\-_0-9]", fname):
                ap_score += 2

        for kw in cls.BANK_DOCUMENT_KEYWORDS:
            if kw in text_content:
                bank_score += 2
            if kw in combined_files:
                bank_score += 3

        if bank_score > ar_score and bank_score > ap_score and bank_score >= 2:
            return "BANK", 0.95, "Detected bank statement or treasury transaction document."
        if ar_score > ap_score and ar_score >= 2:
            return "AR", 0.94, f"Detected customer delivery note or sales slip (score: {ar_score})."
        if ap_score > ar_score and ap_score >= 2:
            return "AP", 0.93, f"Detected vendor invoice or bill (score: {ap_score})."

        return "UNKNOWN", 0.5, "Ambiguous document content."

    @classmethod
    def find_active_agent_for_section(
        cls,
        client: ClientOrganization,
        target_section: str,
    ) -> Optional[Dict[str, Any]]:
        """Finds the primary active agent for a given section (e.g. 'AR', 'F_AP', 'BANK', 'GL')."""
        raw_agents = cls.sync_client_agents_list(client)
        target_norm = target_section.upper()
        for ag in raw_agents:
            if not isinstance(ag, dict):
                continue
            sec = str(ag.get("section") or ag.get("pipeline_type") or "").upper()
            is_act = ag.get("is_active", True) is not False and ag.get("active", True) is not False
            if is_act:
                if target_norm == "AR" and sec in ("AR", "DAILY_SLIPS"):
                    return ag
                if target_norm in ("F_AP", "AP") and sec in ("F_AP", "AP"):
                    return ag
                if sec == target_norm:
                    return ag
        return None

    @classmethod
    async def dispatch_cross_agent_handover(
        cls,
        session: Session,
        client: ClientOrganization,
        source_agent: Dict[str, Any],
        target_agent: Dict[str, Any],
        sender_address: str,
        subject: str,
        body_text: str,
        attachments: List[Dict[str, Any]],
        channel: str,
        inbound_msg: Optional[AgentMessage] = None,
        send_external_reply: bool = True,
    ) -> Dict[str, Any]:
        """
        Executes Option A (Automatic Cross-Agent Handover):
        Transfers customer sales slips from F-AP to the active Daily AR Agent,
        stages the records, logs audit trails, and notifies the sender.
        """
        from app.services.agentic_brain_service import AgenticBrainService, sanitize_no_em_dash
        from app.services.audit_service import AuditService

        target_name = str(target_agent.get("name") or "Daily AR Agent")
        target_email = str(target_agent.get("agent_email") or "")
        source_name = str(source_agent.get("name") or "F-AP Agent")
        source_email = str(source_agent.get("agent_email") or "")

        # 1. Update inbound message metadata
        if inbound_msg:
            inbound_msg.ai_metadata = dict(inbound_msg.ai_metadata or {})
            inbound_msg.ai_metadata.update({
                "cross_agent_handover": True,
                "source_agent_id": source_agent.get("id"),
                "target_agent_id": target_agent.get("id"),
                "target_agent_name": target_name,
                "target_section": "AR",
                "handover_reason": "AR_SALES_SLIP_DETECTED",
            })
            flag_modified(inbound_msg, "ai_metadata")
            session.add(inbound_msg)
            session.commit()

        # 2. Immutable Audit Trail
        AuditService.log(
            client_id=client.id,
            action="CROSS_AGENT_HANDOVER",
            actor_email=sender_address,
            details={
                "source_agent_id": source_agent.get("id"),
                "source_section": source_agent.get("section"),
                "target_agent_id": target_agent.get("id"),
                "target_section": "AR",
                "target_agent_name": target_name,
                "attachments_count": len(attachments or []),
                "filenames": [
                    att.get("filename") or att.get("name")
                    for att in (attachments or [])
                    if isinstance(att, dict)
                ],
            },
            source_type="agent_comms",
            source_identifier=str(inbound_msg.id if inbound_msg else ""),
        )

        # 3. Dispatch execution to the Daily AR Agent runtime
        goal = f"Cross-domain handover from {source_name}: Ingest and stage {len(attachments or [])} customer delivery note(s)/sales slip(s) from {sender_address}."
        agent_run = None
        try:
            agent_run = await AgenticBrainService.plan_and_execute_goal(
                db=session,
                client=client,
                agent=target_agent,
                goal=goal,
                trigger_type="CROSS_AGENT_HANDOVER",
                trigger_source=f"f_ap_agent:{source_agent.get('id')}",
                attachments=attachments or [],
                explicit_human_command=True,
            )
        except Exception as err:
            logger.warning(f"Handover execution notice on {target_name}: {err}")

        # 4. Sender Notification
        reply_subject = (
            f"Re: {subject} [Handed over to {target_name}]"
            if subject and not subject.lower().startswith("re:")
            else f"Re: {subject}" if subject else f"[{target_name}] Handover Confirmation for {client.name}"
        )
        reply_body = (
            f"Notice: Automatic Handover to {target_name}\n\n"
            f"Dear Sender,\n\n"
            f"We received your message with {len(attachments or [])} attachment(s).\n\n"
            f"This inbox ({source_email or 'F-AP Agent'}) is dedicated to Accounts Payable (Vendor Invoices & Bills). "
            f"The attached document(s) have been recognized as Customer Sales Slips / Delivery Notes (Accounts Receivable).\n\n"
            f"To maintain statutory Segregation of Duties and ensure prompt processing, your request has been automatically routed to your organization's {target_name} for staging in the AR pipeline.\n\n"
            f"- Target Agent: {target_name}\n"
            f"- Status: Staged in AR Pipeline for Customer Invoicing\n"
            f"- Direct AR Email: {target_email or 'Available in client portal'}\n\n"
            f"For future customer sales slips, please send them directly to the {target_name}."
        )
        reply_body = sanitize_no_em_dash(reply_body)

        # 5. Record Outbound Message
        outbound_msg = AgentMessage(
            client_id=client.id,
            agent_id=source_agent.get("id"),
            agent_name=source_name,
            channel=channel,
            direction="OUTBOUND",
            sender_address=source_email or "ap@service4gh.com",
            recipient_address=sender_address,
            subject=reply_subject,
            body_text=reply_body,
            ai_metadata={
                "cross_agent_handover": True,
                "target_agent_id": target_agent.get("id"),
                "target_agent_name": target_name,
                "target_section": "AR",
            },
        )
        session.add(outbound_msg)
        session.commit()

        # 6. External transport dispatch
        if send_external_reply:
            if channel == "EMAIL" and "@" in sender_address:
                html_reply = cls._format_email_reply_html(
                    client_name=client.name,
                    agent_name=source_name,
                    agent_email=source_email,
                    reply_text=reply_body,
                )
                await MailjetService.send_email(
                    to_email=sender_address,
                    subject=reply_subject,
                    html_content=html_reply,
                    text_content=reply_body,
                )
            elif channel == "TELEGRAM":
                from app.services.telegram_service import TelegramService
                tg = TelegramService()
                await tg.send_message(chat_id=sender_address, text=reply_body)
            elif channel == "WHATSAPP":
                custom_cfg = client.custom_config or {}
                wa_cfg = dict(custom_cfg.get("whatsapp_config") or {})
                if source_agent.get("whatsapp_phone_number"):
                    wa_cfg["whatsapp_phone_number"] = source_agent.get("whatsapp_phone_number")
                if source_agent.get("whatsapp_phone_number_id"):
                    wa_cfg["whatsapp_phone_number_id"] = source_agent.get("whatsapp_phone_number_id")
                await WhatsAppService.send_message(
                    to_phone=sender_address,
                    message_text=reply_body,
                    tenant_whatsapp_config=wa_cfg,
                )

        return {
            "success": True,
            "status": "HANDED_OVER",
            "client_id": client.id,
            "agent_id": source_agent.get("id"),
            "target_agent_id": target_agent.get("id"),
            "target_section": "AR",
            "reply_text": reply_body,
            "agent_run": agent_run,
            "channel": channel,
        }

    @classmethod
    async def send_sod_boundary_rejection(
        cls,
        session: Session,
        client: ClientOrganization,
        agent: Dict[str, Any],
        target_domain: str,
        sender_address: str,
        subject: str,
        attachments: List[Dict[str, Any]],
        channel: str,
        inbound_msg: Optional[AgentMessage] = None,
        send_external_reply: bool = True,
    ) -> Dict[str, Any]:
        """
        Sends a Segregation of Duties boundary rejection notice when an AR document
        arrives at the F-AP agent but no active Daily AR Agent exists.
        """
        from app.services.agentic_brain_service import sanitize_no_em_dash
        from app.services.audit_service import AuditService

        agent_name = str(agent.get("name") or "F-AP Agent")
        agent_email = str(agent.get("agent_email") or "")

        if inbound_msg:
            inbound_msg.ai_metadata = dict(inbound_msg.ai_metadata or {})
            inbound_msg.ai_metadata.update({
                "sod_rejection": True,
                "target_domain": target_domain,
                "reason": "NO_ACTIVE_AR_AGENT",
            })
            flag_modified(inbound_msg, "ai_metadata")
            session.add(inbound_msg)
            session.commit()

        AuditService.log(
            client_id=client.id,
            action="CROSS_DOMAIN_REJECTION",
            actor_email=sender_address,
            details={
                "source_agent_id": agent.get("id"),
                "source_section": agent.get("section"),
                "target_domain": target_domain,
                "reason": "NO_ACTIVE_AR_AGENT",
                "attachments_count": len(attachments or []),
            },
            source_type="agent_comms",
            source_identifier=str(inbound_msg.id if inbound_msg else ""),
        )

        reply_subject = (
            f"Re: {subject} [Segregation of Duties Notice]"
            if subject and not subject.lower().startswith("re:")
            else f"Re: {subject}" if subject else f"Segregation of Duties Notice for {client.name}"
        )
        reply_body = (
            "Attention: Segregation of Duties Notice - Accounts Payable Boundary\n\n"
            "Dear Sender,\n\n"
            f"We received your message with {len(attachments or [])} attachment(s).\n\n"
            f"This inbox ({agent_email or 'F-AP Agent'}) is strictly dedicated to Accounts Payable (Vendor Invoices & Bills). "
            "The attached document appears to be a Customer Sales Slip or Delivery Note (Accounts Receivable).\n\n"
            "Under statutory accounting controls and Segregation of Duties (SoD), the F-AP Agent cannot generate customer sales invoices. "
            "Furthermore, your organization does not currently have an active Daily AR Agent configured.\n\n"
            "Action Required: Please forward these documents directly to your internal sales or billing team, "
            "or contact your organization administrator to activate the Daily AR Agent."
        )
        reply_body = sanitize_no_em_dash(reply_body)

        outbound_msg = AgentMessage(
            client_id=client.id,
            agent_id=agent.get("id"),
            agent_name=agent_name,
            channel=channel,
            direction="OUTBOUND",
            sender_address=agent_email or "ap@service4gh.com",
            recipient_address=sender_address,
            subject=reply_subject,
            body_text=reply_body,
            ai_metadata={
                "sod_rejection": True,
                "target_domain": target_domain,
                "reason": "NO_ACTIVE_AR_AGENT",
            },
        )
        session.add(outbound_msg)
        session.commit()

        if send_external_reply:
            if channel == "EMAIL" and "@" in sender_address:
                html_reply = cls._format_email_reply_html(
                    client_name=client.name,
                    agent_name=agent_name,
                    agent_email=agent_email,
                    reply_text=reply_body,
                )
                await MailjetService.send_email(
                    to_email=sender_address,
                    subject=reply_subject,
                    html_content=html_reply,
                    text_content=reply_body,
                )
            elif channel == "TELEGRAM":
                from app.services.telegram_service import TelegramService
                tg = TelegramService()
                await tg.send_message(chat_id=sender_address, text=reply_body)
            elif channel == "WHATSAPP":
                custom_cfg = client.custom_config or {}
                wa_cfg = dict(custom_cfg.get("whatsapp_config") or {})
                if agent.get("whatsapp_phone_number"):
                    wa_cfg["whatsapp_phone_number"] = agent.get("whatsapp_phone_number")
                if agent.get("whatsapp_phone_number_id"):
                    wa_cfg["whatsapp_phone_number_id"] = agent.get("whatsapp_phone_number_id")
                await WhatsAppService.send_message(
                    to_phone=sender_address,
                    message_text=reply_body,
                    tenant_whatsapp_config=wa_cfg,
                )

        return {
            "success": True,
            "status": "REJECTED_SOD",
            "client_id": client.id,
            "agent_id": agent.get("id"),
            "target_domain": target_domain,
            "reply_text": reply_body,
            "channel": channel,
        }

    @classmethod
    async def send_zero_trust_disclosure_denial(
        cls,
        session: Session,
        client: ClientOrganization,
        agent: Dict[str, Any],
        sender_address: str,
        subject: str,
        channel: str,
        inbound_msg: Optional[AgentMessage] = None,
        send_external_reply: bool = True,
    ) -> Dict[str, Any]:
        """
        Enforces Zero-Trust financial data privacy: denies disclosure of balances,
        payment dates, or account details to unverified senders.
        """
        from app.services.agentic_brain_service import sanitize_no_em_dash
        from app.services.audit_service import AuditService

        agent_name = str(agent.get("name") or "F-AP Agent")
        agent_email = str(agent.get("agent_email") or "")

        if inbound_msg:
            inbound_msg.ai_metadata = dict(inbound_msg.ai_metadata or {})
            inbound_msg.ai_metadata.update({
                "blocked_zero_trust": True,
                "reason": "UNVERIFIED_FINANCIAL_INQUIRY",
            })
            flag_modified(inbound_msg, "ai_metadata")
            session.add(inbound_msg)
            session.commit()

        AuditService.log(
            client_id=client.id,
            action="UNVERIFIED_FINANCIAL_INQUIRY_BLOCKED",
            actor_email=sender_address,
            details={
                "source_agent_id": agent.get("id"),
                "sender": sender_address,
                "subject": subject,
            },
            source_type="agent_comms",
            source_identifier=str(inbound_msg.id if inbound_msg else ""),
        )

        reply_subject = (
            f"Re: {subject} [Verification Required]"
            if subject and not subject.lower().startswith("re:")
            else f"Re: {subject}" if subject else f"Verification Notice for {client.name}"
        )
        reply_body = (
            "Security Notice: Verification Required for Financial Data\n\n"
            "Dear Sender,\n\n"
            "We received your inquiry regarding account balances, payment status, or financial records.\n\n"
            "Under our Zero-Trust financial data protection policy, confidential ledger balances and payment details "
            "can only be provided to verified vendor contacts or authorized organizational personnel.\n\n"
            "Action Required: If you are an authorized representative of an approved vendor or client stakeholder, "
            "please contact your designated account manager or submit your query through the official client portal."
        )
        reply_body = sanitize_no_em_dash(reply_body)

        outbound_msg = AgentMessage(
            client_id=client.id,
            agent_id=agent.get("id"),
            agent_name=agent_name,
            channel=channel,
            direction="OUTBOUND",
            sender_address=agent_email or "ap@service4gh.com",
            recipient_address=sender_address,
            subject=reply_subject,
            body_text=reply_body,
            ai_metadata={
                "blocked_zero_trust": True,
                "reason": "UNVERIFIED_FINANCIAL_INQUIRY",
            },
        )
        session.add(outbound_msg)
        session.commit()

        if send_external_reply:
            if channel == "EMAIL" and "@" in sender_address:
                html_reply = cls._format_email_reply_html(
                    client_name=client.name,
                    agent_name=agent_name,
                    agent_email=agent_email,
                    reply_text=reply_body,
                )
                await MailjetService.send_email(
                    to_email=sender_address,
                    subject=reply_subject,
                    html_content=html_reply,
                    text_content=reply_body,
                )
            elif channel == "TELEGRAM":
                from app.services.telegram_service import TelegramService
                tg = TelegramService()
                await tg.send_message(chat_id=sender_address, text=reply_body)
            elif channel == "WHATSAPP":
                custom_cfg = client.custom_config or {}
                wa_cfg = dict(custom_cfg.get("whatsapp_config") or {})
                if agent.get("whatsapp_phone_number"):
                    wa_cfg["whatsapp_phone_number"] = agent.get("whatsapp_phone_number")
                if agent.get("whatsapp_phone_number_id"):
                    wa_cfg["whatsapp_phone_number_id"] = agent.get("whatsapp_phone_number_id")
                await WhatsAppService.send_message(
                    to_phone=sender_address,
                    message_text=reply_body,
                    tenant_whatsapp_config=wa_cfg,
                )

        return {
            "success": True,
            "status": "BLOCKED_ZERO_TRUST",
            "client_id": client.id,
            "agent_id": agent.get("id"),
            "reply_text": reply_body,
            "channel": channel,
        }

    @classmethod
    async def _dispatch_triage_reply(
        cls,
        session: Session,
        client: ClientOrganization,
        agent: Dict[str, Any],
        sender_address: str,
        channel: str,
        reply_subject: str,
        reply_body: str,
        ai_metadata: Dict[str, Any],
        send_external_reply: bool = True,
    ) -> AgentMessage:
        """Helper to create and dispatch an outbound triage reply via Email, Telegram, or WhatsApp."""
        from app.services.agentic_brain_service import sanitize_no_em_dash

        agent_name = str(agent.get("name") or "Accounting Agent")
        agent_email = str(agent.get("agent_email") or "agent@service4gh.com")
        clean_body = sanitize_no_em_dash(reply_body)

        outbound_msg = AgentMessage(
            client_id=client.id,
            agent_id=agent.get("id"),
            agent_name=agent_name,
            channel=channel,
            direction="OUTBOUND",
            sender_address=agent_email,
            recipient_address=sender_address,
            subject=reply_subject,
            body_text=clean_body,
            ai_metadata=ai_metadata,
        )
        session.add(outbound_msg)
        session.commit()

        if send_external_reply:
            if channel == "EMAIL" and "@" in sender_address:
                html_reply = cls._format_email_reply_html(
                    client_name=client.name,
                    agent_name=agent_name,
                    agent_email=agent_email,
                    reply_text=clean_body,
                )
                await MailjetService.send_email(
                    to_email=sender_address,
                    subject=reply_subject,
                    html_content=html_reply,
                    text_content=clean_body,
                )
            elif channel == "TELEGRAM":
                from app.services.telegram_service import TelegramService
                tg = TelegramService()
                await tg.send_message(chat_id=sender_address, text=clean_body)
            elif channel == "WHATSAPP":
                custom_cfg = client.custom_config or {}
                wa_cfg = dict(custom_cfg.get("whatsapp_config") or {})
                if agent.get("whatsapp_phone_number"):
                    wa_cfg["whatsapp_phone_number"] = agent.get("whatsapp_phone_number")
                if agent.get("whatsapp_phone_number_id"):
                    wa_cfg["whatsapp_phone_number_id"] = agent.get("whatsapp_phone_number_id")
                await WhatsAppService.send_message(
                    to_phone=sender_address,
                    message_text=clean_body,
                    tenant_whatsapp_config=wa_cfg,
                )

        return outbound_msg

    @classmethod
    async def process_inbound_agent_message(
        cls,
        session: Session,
        client: ClientOrganization,
        agent: Dict[str, Any],
        channel: str,
        sender_address: str,
        recipient_address: str,
        body_text: str,
        subject: Optional[str] = None,
        attachments: Optional[List[Dict[str, Any]]] = None,
        headers: Optional[Dict[str, Any]] = None,
        send_external_reply: bool = True,
    ) -> Dict[str, Any]:
        """
        Processes an inbound message (Email, WhatsApp, or In-App) directed to a specific Agent:
          1. Records the inbound AgentMessage.
          2. Runs the EmailTriageService security shield (loop prevention, BEC detection, cloud drive share, missing attachments).
          3. Evaluates sender trust tiers and enforces Zero-Trust protections.
          4. Reroutes cross-domain documents (Option A: AR Handover).
          5. Extracts & persists any new client-specific knowledge rules if the message teaches the agent.
          6. Resolves/updates any matching open clarification request if the sender is answering a query.
          7. Assembles live financial context (AR/AP/Bank transactions + client knowledge base).
          8. Generates an intelligent response via Gemini AI (with rich data-grounded fallback).
          9. Dispatches the reply via Email or WhatsApp and records the outbound AgentMessage.
        """
        cls.ensure_table(session)
        ClientKnowledgeService.ensure_table(session)

        norm_channel = (channel or "IN_APP").upper()
        agent_id = str(agent.get("id") or "agent_default")
        agent_name = str(agent.get("name") or "Accounting Agent")
        section = str(agent.get("section") or "AR").upper()

        # Enforce strict silence for deactivated agents across Email, Telegram, and external channels
        is_agent_active = agent.get("is_active", agent.get("active", True))
        try:
            from app.models.db_models import AccountingAgent as _AA
            db_ag = session.exec(
                select(_AA).where(_AA.id == agent_id, _AA.client_id == client.id)
            ).first()
            if db_ag is not None:
                is_agent_active = bool(db_ag.is_active)
        except Exception:
            pass

        if is_agent_active is False:
            logger.info(
                f"Ignored {norm_channel} message for deactivated agent '{agent_name}' ({agent_id}) on client '{client.id}'."
            )
            return {
                "success": False,
                "status": "IGNORED_DEACTIVATED_AGENT",
                "message": f"Agent '{agent_name}' is deactivated and does not respond to {norm_channel} messages.",
                "agent_id": agent_id,
                "client_id": client.id,
            }

        clean_body = re.sub(r"^@[a-zA-Z0-9_\-.]+\s*", "", (body_text or "").strip()).strip()
        if not clean_body:
            clean_body = (body_text or "Status inquiry").strip()

        # 1. Persist Inbound Message (strip raw binary bytes from DB JSON column while preserving in-memory bytes for tool ingestion)
        safe_db_attachments: List[Dict[str, Any]] = []
        for att in (attachments or []):
            if not isinstance(att, dict):
                continue
            safe_att = {}
            for ak, av in att.items():
                if isinstance(av, (bytes, bytearray)):
                    safe_att["size_bytes"] = len(av)
                elif ak in ("content_base64", "data_base64", "base64") and isinstance(av, str) and len(av) > 4096:
                    safe_att["has_base64"] = True
                    safe_att["size_bytes"] = len(av)
                else:
                    safe_att[ak] = av
            safe_db_attachments.append(safe_att)

        inbound_msg = AgentMessage(
            client_id=client.id,
            agent_id=agent_id,
            agent_name=agent_name,
            channel=norm_channel,
            direction="INBOUND",
            sender_address=sender_address,
            recipient_address=recipient_address,
            subject=subject,
            body_text=body_text or clean_body,
            attachments=safe_db_attachments,
            ai_metadata={"section": section},
        )
        session.add(inbound_msg)
        session.commit()
        session.refresh(inbound_msg)

        # 1b. Sender Trust Tier Evaluation & Zero-Trust Security Gating
        from app.services.sender_domain_service import SenderDomainService
        trust_tier, tier_meta = SenderDomainService.classify_sender_trust_tier(session, client, sender_address)
        if norm_channel == "EMAIL" and trust_tier in (
            SenderDomainService.TIER_1_INTERNAL,
            SenderDomainService.TIER_2_FIRM,
        ):
            norm_hdrs = {str(k).lower(): str(v).lower() for k, v in (headers or {}).items()}
            auth_res = norm_hdrs.get("authentication-results", "") + " " + norm_hdrs.get("received-spf", "")
            if any(tok in auth_res for tok in ("dmarc=fail", "spf=fail", "dkim=fail")):
                logger.warning(
                    f"Downgrading claimed internal sender '{sender_address}' to TIER_4_UNKNOWN due to failed email auth headers."
                )
                tier_meta = dict(tier_meta or {})
                tier_meta["original_trust_tier"] = trust_tier
                tier_meta["sender_auth_downgraded"] = True
                trust_tier = SenderDomainService.TIER_4_UNKNOWN
        inbound_msg.ai_metadata = dict(inbound_msg.ai_metadata or {})
        inbound_msg.ai_metadata.update({
            "sender_trust_tier": trust_tier,
            "sender_tier_meta": tier_meta,
        })
        flag_modified(inbound_msg, "ai_metadata")
        session.add(inbound_msg)
        session.commit()

        # 1c. Inbound Email Triage, Loop Prevention, and Security Shield
        from app.services.email_triage_service import EmailTriageService, EmailTriageCategory
        triage_res = EmailTriageService.classify_inbound_email(
            sender=sender_address,
            recipient=recipient_address,
            subject=subject or "",
            body_text=clean_body,
            headers=headers,
            attachments=attachments,
        )
        inbound_msg.ai_metadata["triage_category"] = triage_res.category.value
        inbound_msg.ai_metadata["triage_metadata"] = triage_res.metadata
        flag_modified(inbound_msg, "ai_metadata")
        session.add(inbound_msg)
        session.commit()

        # A. Bounce / Out-of-Office Loop Prevention
        if triage_res.category == EmailTriageCategory.BOUNCE_OR_AUTOREPLY:
            inbound_msg.ai_metadata["suppressed_loop"] = True
            inbound_msg.ai_metadata["action"] = "LOOP_PREVENTED"
            flag_modified(inbound_msg, "ai_metadata")
            session.add(inbound_msg)
            session.commit()
            AuditService.log(
                client_id=client.id,
                action="BOUNCE_LOOP_PREVENTED",
                actor_email=sender_address,
                details=triage_res.metadata,
                source_type="agent_comms",
                source_identifier=str(inbound_msg.id),
            )
            return {
                "success": True,
                "client_id": client.id,
                "agent_id": agent_id,
                "status": "SUPPRESSED_LOOP",
                "message": "Automated system autoreply or mail delivery bounce suppressed to prevent runaway mail loops.",
                "reply_text": "",
            }

        # B. Critical Business Email Compromise (BEC) Fraud Shield
        if triage_res.category == EmailTriageCategory.VENDOR_BANK_CHANGE_REQUEST:
            inbound_msg.ai_metadata["is_bec_risk"] = True
            inbound_msg.ai_metadata["action"] = "BEC_FRAUD_ALERT_DISPATCHED"
            flag_modified(inbound_msg, "ai_metadata")
            session.add(inbound_msg)
            session.commit()
            AuditService.log(
                client_id=client.id,
                action="CRITICAL_FRAUD_ALERT_BEC",
                actor_email=sender_address,
                details={
                    "sender": sender_address,
                    "matched_patterns": triage_res.metadata.get("matched_patterns"),
                    "preview": clean_body[:250],
                },
                source_type="agent_comms",
                source_identifier=str(inbound_msg.id),
            )
            from app.services.telegram_service import TelegramService
            tg = TelegramService()
            tg_cfg = (client.custom_config or {}).get("telegram_config") or {}
            chat_id = tg_cfg.get("default_chat_id") or tg_cfg.get("chat_id")
            if chat_id:
                vendor_display = tier_meta.get("vendor_name") or sender_address
                await tg.send_bec_fraud_alert(
                    chat_id=chat_id,
                    client_name=client.name,
                    vendor_name=vendor_display,
                    sender_email=sender_address,
                    requested_changes=clean_body[:300],
                )
            reply_sub = (
                f"Re: {subject} [Urgent: Banking Security Notice]"
                if subject and not subject.lower().startswith("re:")
                else f"Re: {subject}" if subject else f"Banking Security Notice for {client.name}"
            )
            reply_body = (
                "Security Notice: Banking and Payout Information Modification Notice\n\n"
                "Dear Sender,\n\n"
                "We received a request regarding updating banking details, account numbers, or Mobile Money payout information.\n\n"
                "For audit and banking security, vendor payment destination modifications cannot be accepted or processed via email. "
                "Our controller will contact your authorized representative via registered phone channels to execute dual-factor verification.\n\n"
                "If this was submitted in error, please disregard this notice."
            )
            await cls._dispatch_triage_reply(
                session=session,
                client=client,
                agent=agent,
                sender_address=sender_address,
                channel=norm_channel,
                reply_subject=reply_sub,
                reply_body=reply_body,
                ai_metadata={"blocked_bec_risk": True, "triage_category": "VENDOR_BANK_CHANGE_REQUEST"},
                send_external_reply=send_external_reply,
            )
            return {
                "success": True,
                "client_id": client.id,
                "agent_id": agent_id,
                "status": "BEC_FRAUD_BLOCKED",
                "message": "Business Email Compromise attempt blocked. Critical fraud alert sent to Controller.",
                "reply_text": reply_body,
            }

        # C. Service Security Code / OTP Forwarding
        if triage_res.category == EmailTriageCategory.SERVICE_SECURITY_CODE:
            inbound_msg.ai_metadata["action"] = "SECURITY_CODE_FORWARDED"
            inbound_msg.ai_metadata["security_code"] = triage_res.metadata.get("code")
            flag_modified(inbound_msg, "ai_metadata")
            session.add(inbound_msg)
            session.commit()
            AuditService.log(
                client_id=client.id,
                action="SECURITY_CODE_RECEIVED",
                actor_email=sender_address,
                details=triage_res.metadata,
                source_type="agent_comms",
                source_identifier=str(inbound_msg.id),
            )
            from app.services.telegram_service import TelegramService
            tg = TelegramService()
            tg_cfg = (client.custom_config or {}).get("telegram_config") or {}
            chat_id = tg_cfg.get("default_chat_id") or tg_cfg.get("chat_id")
            if chat_id:
                await tg.send_security_code_alert(
                    chat_id=chat_id,
                    client_name=client.name,
                    service_name=triage_res.metadata.get("service_name", "Service Verification"),
                    code=triage_res.metadata.get("code", ""),
                    sender=sender_address,
                )
            return {
                "success": True,
                "client_id": client.id,
                "agent_id": agent_id,
                "status": "SECURITY_CODE_FORWARDED",
                "code": triage_res.metadata.get("code"),
                "service_name": triage_res.metadata.get("service_name"),
                "reply_text": "",
            }

        # D. Cloud Storage Repository Share Invite
        if triage_res.category == EmailTriageCategory.CLOUD_DRIVE_INVITE:
            inbound_msg.ai_metadata["action"] = "CLOUD_DRIVE_RECORDED"
            inbound_msg.ai_metadata["cloud_drive"] = triage_res.metadata
            flag_modified(inbound_msg, "ai_metadata")
            session.add(inbound_msg)
            session.commit()
            AuditService.log(
                client_id=client.id,
                action="CLOUD_DRIVE_SHARED",
                actor_email=sender_address,
                details=triage_res.metadata,
                source_type="agent_comms",
                source_identifier=str(inbound_msg.id),
            )
            from app.services.telegram_service import TelegramService
            tg = TelegramService()
            tg_cfg = (client.custom_config or {}).get("telegram_config") or {}
            chat_id = tg_cfg.get("default_chat_id") or tg_cfg.get("chat_id")
            if chat_id:
                await tg.send_cloud_drive_share_alert(
                    chat_id=chat_id,
                    client_name=client.name,
                    inviter=sender_address,
                    folder_name=triage_res.metadata.get("provider", "Cloud Storage"),
                    drive_url=triage_res.metadata.get("primary_url", ""),
                    provider=triage_res.metadata.get("provider", "Cloud Storage"),
                )
            if triage_res.suppress_reply:
                return {
                    "success": True,
                    "client_id": client.id,
                    "agent_id": agent_id,
                    "status": "CLOUD_DRIVE_INTAKE_RECORDED",
                    "provider": triage_res.metadata.get("provider"),
                    "reply_text": "",
                }
            reply_sub = (
                f"Re: {subject} [Cloud Storage Receipt]"
                if subject and not subject.lower().startswith("re:")
                else f"Re: {subject}" if subject else f"Cloud Storage Receipt for {client.name}"
            )
            reply_body = (
                "Receipt Notice: Shared Cloud Repository Received\n\n"
                "Dear Sender,\n\n"
                f"We have received your invitation to the shared {triage_res.metadata.get('provider', 'cloud storage')} repository. "
                "Our finance operations team has been notified to review the shared files.\n\n"
                "Tip: For instant automated intake and immediate booking, you may also email PDF, JPG, or PNG invoice files directly as attachments to this email address."
            )
            await cls._dispatch_triage_reply(
                session=session,
                client=client,
                agent=agent,
                sender_address=sender_address,
                channel=norm_channel,
                reply_subject=reply_sub,
                reply_body=reply_body,
                ai_metadata={"cloud_drive_ack": True, "triage_category": "CLOUD_DRIVE_INVITE"},
                send_external_reply=send_external_reply,
            )
            return {
                "success": True,
                "client_id": client.id,
                "agent_id": agent_id,
                "status": "CLOUD_DRIVE_ACKNOWLEDGED",
                "reply_text": reply_body,
            }

        # E. Missing Invoice Attachment Nudge
        if triage_res.category == EmailTriageCategory.VENDOR_MISSING_ATTACHMENT:
            inbound_msg.ai_metadata["action"] = "MISSING_ATTACHMENT_NUDGE"
            flag_modified(inbound_msg, "ai_metadata")
            session.add(inbound_msg)
            session.commit()
            AuditService.log(
                client_id=client.id,
                action="MISSING_ATTACHMENT_NUDGE",
                actor_email=sender_address,
                details=triage_res.metadata,
                source_type="agent_comms",
                source_identifier=str(inbound_msg.id),
            )
            reply_sub = (
                f"Re: {subject} [Missing Attachment Notice]"
                if subject and not subject.lower().startswith("re:")
                else f"Re: {subject}" if subject else f"Missing Attachment Notice for {client.name}"
            )
            reply_body = (
                "Attention: Missing Document Attachment\n\n"
                "Dear Sender,\n\n"
                "We received your email regarding invoice submission, but no document attachment was detected.\n\n"
                "Please reply to this email with your invoice attached in PDF, JPG, or PNG format so our AP system can process it immediately."
            )
            await cls._dispatch_triage_reply(
                session=session,
                client=client,
                agent=agent,
                sender_address=sender_address,
                channel=norm_channel,
                reply_subject=reply_sub,
                reply_body=reply_body,
                ai_metadata={"missing_attachment_nudge": True, "triage_category": "VENDOR_MISSING_ATTACHMENT"},
                send_external_reply=send_external_reply,
            )
            return {
                "success": True,
                "client_id": client.id,
                "agent_id": agent_id,
                "status": "MISSING_ATTACHMENT_NUDGE",
                "reply_text": reply_body,
            }

        # F. Unsolicited Spam & Cold Outreach (silently quarantined with ZERO outbound reply)
        if (
            triage_res.category == EmailTriageCategory.SPAM_OR_PHISHING
            or (trust_tier == SenderDomainService.TIER_4_UNKNOWN and SenderDomainService.is_spam_or_marketing(subject or "", clean_body))
        ):
            inbound_msg.ai_metadata["is_spam"] = True
            inbound_msg.ai_metadata["action"] = "QUARANTINED_NO_REPLY"
            flag_modified(inbound_msg, "ai_metadata")
            session.add(inbound_msg)
            session.commit()
            AuditService.log(
                client_id=client.id,
                action="SPAM_QUARANTINED",
                actor_email=sender_address,
                details={"subject": subject, "sender": sender_address},
                source_type="agent_comms",
                source_identifier=str(inbound_msg.id),
            )
            logger.info(f"Quarantined unsolicited marketing/spam from {sender_address} with zero outbound reply.")
            return {
                "success": True,
                "client_id": client.id,
                "agent_id": agent_id,
                "status": "QUARANTINED_SPAM",
                "message": "Message identified as unsolicited spam/marketing and silently quarantined.",
                "reply_text": "",
            }

        # G. Tier 4 (External / Unknown Domain) Zero-Trust Financial Inquiry Denial
        if trust_tier == SenderDomainService.TIER_4_UNKNOWN:
            if SenderDomainService.is_financial_balance_or_payment_query(clean_body) or triage_res.category == EmailTriageCategory.VENDOR_PAYMENT_INQUIRY:
                return await cls.send_zero_trust_disclosure_denial(
                    session=session,
                    client=client,
                    agent=agent,
                    sender_address=sender_address,
                    subject=subject or "",
                    channel=norm_channel,
                    inbound_msg=inbound_msg,
                    send_external_reply=send_external_reply,
                )


        # 1c. Cross-Domain Routing (Option A: Automatic Handover of Customer Delivery Notes / Slips)
        if section in ("F_AP", "AP"):
            detected_domain, conf, reason = cls.classify_inbound_payload_domain(
                subject=subject or "",
                body_text=clean_body,
                attachments=attachments,
            )
            if detected_domain == "AR":
                ar_agent = cls.find_active_agent_for_section(client, "AR")
                if ar_agent:
                    return await cls.dispatch_cross_agent_handover(
                        session=session,
                        client=client,
                        source_agent=agent,
                        target_agent=ar_agent,
                        sender_address=sender_address,
                        subject=subject or "",
                        body_text=clean_body,
                        attachments=attachments or [],
                        channel=norm_channel,
                        inbound_msg=inbound_msg,
                        send_external_reply=send_external_reply,
                    )
                else:
                    return await cls.send_sod_boundary_rejection(
                        session=session,
                        client=client,
                        agent=agent,
                        target_domain="AR",
                        sender_address=sender_address,
                        subject=subject or "",
                        attachments=attachments or [],
                        channel=norm_channel,
                        inbound_msg=inbound_msg,
                        send_external_reply=send_external_reply,
                    )

        # 2. Check for Conversational Teaching / Knowledge Instructions (Requires Tier 1 or Tier 2)
        learned_entries: List[ClientKnowledgeEntry] = []
        if cls._looks_like_teaching_instruction(clean_body, subject):
            if trust_tier == SenderDomainService.TIER_4_UNKNOWN:
                from app.services.agentic_brain_service import sanitize_no_em_dash
                unauth_reply = sanitize_no_em_dash(
                    "Notice: Conversational knowledge teaching and ledger rules can only be configured by "
                    "authorized internal client personnel or managing accounting supervisors."
                )
                return {
                    "success": False,
                    "status": "UNAUTHORIZED_TEACHING_ATTEMPT",
                    "client_id": client.id,
                    "agent_id": agent_id,
                    "reply_text": unauth_reply,
                    "learned_rules": [],
                }
            teach_source = (
                "EMAIL_TEACHING"
                if norm_channel == "EMAIL"
                else "WHATSAPP_TEACHING"
                if norm_channel == "WHATSAPP"
                else "MANUAL_UI"
            )
            learned_entries = await ClientKnowledgeService.teach_from_natural_language(
                session=session,
                client_id=client.id,
                raw_text=clean_body,
                agent_id=agent_id,
                section=section,
                source=teach_source,
                actor=sender_address,
            )

        # 3. Check if sender is answering an open Information Request
        clarification_updated = cls._try_match_and_update_open_query(
            session=session,
            client_id=client.id,
            sender_address=sender_address,
            body_text=clean_body,
            attachments=attachments or [],
        )

        # 3b. True Agentic Action & Attachment Auto-Ingestion Execution
        from app.services.agentic_brain_service import AgenticBrainService, sanitize_no_em_dash

        has_attachments = bool(attachments)
        is_action_cmd = AgenticBrainService.looks_like_actionable_command(
            clean_body, has_attachments=has_attachments
        )
        agent_run: Optional[Dict[str, Any]] = None

        if has_attachments or is_action_cmd:
            trigger_type = (
                "ATTACHMENT_INGEST"
                if (has_attachments and not AgenticBrainService.looks_like_actionable_command(clean_body, has_attachments=False))
                else (
                    "EMAIL_COMMAND"
                    if norm_channel == "EMAIL"
                    else "WHATSAPP_COMMAND"
                    if norm_channel == "WHATSAPP"
                    else "MANUAL_UI"
                )
            )
            # Release any pending row locks before running multi-turn brain execution
            try:
                session.commit()
            except Exception:
                session.rollback()
            is_verified_internal_human = (
                norm_channel == "IN_APP"
                or trust_tier in (
                    SenderDomainService.TIER_1_INTERNAL,
                    SenderDomainService.TIER_2_FIRM,
                )
            )
            effective_goal = (
                (clean_body or f"Process {len(attachments or [])} inbound attachment(s)")
                if is_verified_internal_human
                else (
                    f"Ingest and validate {len(attachments or [])} attached accounting document(s) only"
                    if has_attachments
                    else (clean_body or "")[:500]
                )
            )
            try:
                agent_run = await AgenticBrainService.plan_and_execute_goal(
                    db=session,
                    client=client,
                    agent=agent,
                    goal=effective_goal,
                    trigger_type=trigger_type,
                    trigger_source=sender_address,
                    attachments=attachments or [],
                    explicit_human_command=is_verified_internal_human,
                )
                logger.info(
                    f"Agentic brain finished for client='{client.id}' agent='{agent_id}': "
                    f"run_id={(agent_run or {}).get('run_id')} actions={(agent_run or {}).get('actions_taken_count')}"
                )
            except Exception as brain_err:
                logger.warning(f"Agentic command execution notice on {norm_channel}: {brain_err}")
                try:
                    session.rollback()
                except Exception:
                    pass
        elif learned_entries:
            # Pure teaching instruction: reactively apply newly taught rules across existing unmapped items
            try:
                inferred_sec = (
                    "BANK"
                    if any((e.category or "").upper() == "COA_MAPPING_RULE" for e in learned_entries)
                    else section
                )
                react_res = await AgenticBrainService.on_reactive_event(
                    db=session,
                    client_id=client.id,
                    event_type="KNOWLEDGE_TAUGHT",
                    event_payload={"section": inferred_sec, "learned_count": len(learned_entries)},
                    agent_id=agent_id,
                )
                agent_run = (react_res or {}).get("run")
            except Exception as react_err:
                logger.warning(f"Reactive knowledge application notice: {react_err}")
                try:
                    session.rollback()
                except Exception:
                    pass

        # 4. Assemble Live Ledger Context + Client Knowledge Prompt
        ledger_context = cls._gather_live_agent_context(session, client, agent)
        knowledge_prompt = ClientKnowledgeService.build_agent_knowledge_prompt(
            session=session,
            client_id=client.id,
            agent_id=agent_id,
            section=section,
            record_usage=True,
        )

        # Commit any pending writes before external LLM/email HTTP calls to avoid holding DB locks
        try:
            session.commit()
        except Exception:
            session.rollback()

        # 5. Generate AI Response
        reply_text = await cls._generate_ai_agent_reply(
            client=client,
            agent=agent,
            channel=norm_channel,
            sender_address=sender_address,
            subject=subject,
            user_message=clean_body,
            ledger_context=ledger_context,
            knowledge_prompt=knowledge_prompt,
            learned_entries=learned_entries,
            clarification_updated=clarification_updated,
        )

        if agent_run and (agent_run.get("actions_taken_count", 0) > 0 or agent_run.get("reasoning_steps")):
            step_lines = []
            for st in (agent_run.get("reasoning_steps") or []):
                t_name = st.get("tool_name", "tool")
                out_sum = st.get("tool_output_summary", "")
                st_flag = st.get("status", "SUCCESS")
                if st_flag in ("SUCCESS", "AWAITING_HUMAN") and out_sum:
                    step_lines.append(f"- [{t_name}] ({st_flag}): {out_sum}")
            if step_lines and (has_attachments or is_action_cmd or agent_run.get("items_categorized", 0) > 0 or agent_run.get("items_auto_approved", 0) > 0):
                receipt_block = "\n\nAutonomous Execution Receipt (Run ID: " + str(agent_run.get("run_id", "")) + "):\n" + "\n".join(step_lines)
                reply_text = f"{reply_text}{receipt_block}"

        reply_text = sanitize_no_em_dash(reply_text)

        # 6. Dispatch External Reply (Email, Telegram, WhatsApp) respecting Party Channel Election
        delivery_info: Dict[str, Any] = {"dispatched": False, "channel": norm_channel}
        reply_subject = f"Re: {subject}" if subject and not subject.lower().startswith("re:") else (
            subject or f"[{agent_name}] Update for {client.name}"
        )

        # Check party election in ClientVendor master
        target_channel = norm_channel
        sender_phone: Optional[str] = None
        sender_chat_id: Optional[str] = None

        from app.models.db_models import ClientVendor
        matched_vendor = session.exec(
            select(ClientVendor).where(
                ClientVendor.client_id == client.id,
                or_(
                    ClientVendor.contact_email == sender_address,
                    ClientVendor.contact_phone == sender_address,
                    ClientVendor.telegram_chat_id == sender_address,
                ),
            )
        ).first()

        if matched_vendor and matched_vendor.preferred_channel:
            pref = matched_vendor.preferred_channel.upper()
            if pref == "TELEGRAM" and (matched_vendor.telegram_chat_id or norm_channel == "TELEGRAM"):
                target_channel = "TELEGRAM"
                sender_chat_id = matched_vendor.telegram_chat_id or sender_address
            elif pref == "WHATSAPP" and (matched_vendor.contact_phone or norm_channel == "WHATSAPP"):
                target_channel = "WHATSAPP"
                sender_phone = matched_vendor.contact_phone or sender_address
            elif pref == "EMAIL" and (matched_vendor.contact_email or "@" in sender_address):
                target_channel = "EMAIL"

        msg_id_header = (headers or {}).get("message-id")
        ref_header = (headers or {}).get("references") or msg_id_header
        reply_to_email = str(agent.get("agent_email") or recipient_address)
        from_display_name = f"{agent_name} ({client.name})"

        if send_external_reply:
            if target_channel == "EMAIL" and ("@" in sender_address or (matched_vendor and matched_vendor.contact_email)):
                target_email = sender_address if "@" in sender_address else (matched_vendor.contact_email if matched_vendor else sender_address)
                html_reply = cls._format_email_reply_html(
                    client_name=client.name,
                    agent_name=agent_name,
                    agent_email=reply_to_email,
                    reply_text=reply_text,
                    learned_entries=learned_entries,
                )
                sent_ok = await MailjetService.send_email(
                    to_email=target_email,
                    subject=reply_subject,
                    html_content=html_reply,
                    text_content=reply_text,
                    from_name=from_display_name,
                    reply_to_email=reply_to_email,
                    in_reply_to=msg_id_header,
                    references=ref_header,
                )
                logger.info(f"Inbound email reply dispatch for client='{client.id}' to='{target_email}': sent_ok={sent_ok}")
                delivery_info = {"dispatched": sent_ok, "channel": "EMAIL", "to": target_email}
            elif target_channel == "WHATSAPP":
                custom_cfg = client.custom_config or {}
                wa_cfg = dict(custom_cfg.get("whatsapp_config") or {})
                if agent.get("whatsapp_mode"):
                    wa_cfg["whatsapp_mode"] = agent.get("whatsapp_mode")
                if agent.get("whatsapp_phone_number"):
                    wa_cfg["whatsapp_phone_number"] = agent.get("whatsapp_phone_number")
                if agent.get("whatsapp_phone_number_id"):
                    wa_cfg["whatsapp_phone_number_id"] = agent.get("whatsapp_phone_number_id")
                dest_phone = sender_phone or sender_address
                wa_res = await WhatsAppService.send_message(
                    to_phone=dest_phone,
                    message_text=reply_text,
                    tenant_whatsapp_config=wa_cfg,
                )
                delivery_info = {"dispatched": wa_res.get("delivered", True), "channel": "WHATSAPP", **wa_res}
            elif target_channel == "TELEGRAM":
                from app.services.telegram_service import TelegramService
                tg = TelegramService()
                dest_chat = sender_chat_id or sender_address
                tg_res = await tg.send_message(
                    chat_id=dest_chat,
                    text=reply_text,
                )
                delivery_info = {"dispatched": tg_res.get("ok", True), "channel": "TELEGRAM", **tg_res}

        # 7. Persist Outbound AI Message
        outbound_meta: Dict[str, Any] = {
            "section": section,
            "learned_knowledge_ids": [e.id for e in learned_entries if e.id is not None],
            "learned_knowledge_titles": [e.title for e in learned_entries],
            "clarification_updated": clarification_updated,
            "delivery": delivery_info,
            "ledger_snapshot": {
                "total_items": ledger_context.get("total_items", 0),
                "pending_count": ledger_context.get("pending_count", 0),
                "total_amount_ghs": ledger_context.get("total_amount_ghs", 0.0),
            },
        }
        if agent_run is not None:
            outbound_meta["agent_run"] = agent_run

        import json as _json_mod
        outbound_meta = _json_mod.loads(_json_mod.dumps(outbound_meta, default=lambda o: o.isoformat() if hasattr(o, "isoformat") else str(o)))

        outbound_msg = AgentMessage(
            client_id=client.id,
            agent_id=agent_id,
            agent_name=agent_name,
            channel=norm_channel,
            direction="OUTBOUND",
            sender_address=recipient_address,
            recipient_address=sender_address,
            subject=reply_subject if norm_channel == "EMAIL" else None,
            body_text=reply_text,
            attachments=[],
            ai_metadata=outbound_meta,
        )
        inbound_msg.ai_metadata = dict(inbound_msg.ai_metadata or {})
        inbound_msg.ai_metadata["delivery_dispatched"] = bool(delivery_info.get("dispatched"))
        inbound_msg.ai_metadata["delivery_channel"] = delivery_info.get("channel")
        inbound_msg.ai_metadata["delivery_to"] = delivery_info.get("to")
        flag_modified(inbound_msg, "ai_metadata")
        session.add(inbound_msg)

        session.add(outbound_msg)
        session.commit()
        session.refresh(outbound_msg)

        learned_dumped = [e.model_dump(mode="json") for e in learned_entries]
        return {
            "success": True,
            "client_id": client.id,
            "client_name": client.name,
            "agent_id": agent_id,
            "agent_name": agent_name,
            "agent_email": agent.get("agent_email"),
            "channel": norm_channel,
            "inbound_message": inbound_msg.model_dump(mode="json"),
            "outbound_message": outbound_msg.model_dump(mode="json"),
            "reply_text": reply_text,
            "learned_knowledge": learned_dumped,
            "learned_rules": learned_dumped,
            "clarification_updated": clarification_updated,
            "delivery": delivery_info,
            "agent_run": agent_run,
            "status": "PROCESSED",
        }

    @staticmethod
    def _looks_like_teaching_instruction(body_text: str, subject: Optional[str] = None) -> bool:
        """Detects whether a message contains a rule, alias, or instruction meant to teach the agent."""
        combined = f"{subject or ''} {body_text or ''}".lower()
        teaching_keywords = [
            "remember",
            "always map",
            "always categorize",
            "always use",
            "whenever",
            "from now on",
            "rule:",
            "teach:",
            "note that",
            "shorthand",
            "refers to",
            "maps to",
            "categorize ",
            "map all ",
            "map ",
            "price ",
            "treat ",
            "alias",
            "rate for ",
            "price for ",
        ]
        return any(kw in combined for kw in teaching_keywords)

    @staticmethod
    def _try_match_and_update_open_query(
        session: Session,
        client_id: str,
        sender_address: str,
        body_text: str,
        attachments: List[Dict[str, Any]],
    ) -> Optional[Dict[str, Any]]:
        """
        If the sender has an active CLARIFICATION_REQUESTED transaction on this client and
        their message explains it, records the response on the transaction.
        """
        from app.api.v1.clients import get_client_id_aliases
        aliases = get_client_id_aliases(client_id) or [client_id]
        clean_sender = (sender_address or "").strip().lower()
        if not clean_sender or len(body_text.strip()) < 4:
            return None

        # Check BankTransaction with CLARIFICATION_REQUESTED where recipient_email matches or mentioned in text
        bank_txs = session.exec(
            select(BankTransaction)
            .where(BankTransaction.client_id.in_(aliases))
            .where(BankTransaction.status == "CLARIFICATION_REQUESTED")
            .order_by(BankTransaction.transaction_date.desc())
        ).all()

        now_utc = datetime.now(timezone.utc)
        now_iso = now_utc.isoformat()

        for tx in bank_txs:
            meta = dict(tx.metadata_json or {})
            rec_email = str(meta.get("recipient_email") or "").strip().lower()
            desc_words = [w.lower() for w in re.findall(r"[a-zA-Z]{4,}", tx.description or "")]
            mentioned = any(w in body_text.lower() for w in desc_words[:3]) if desc_words else False
            if (rec_email and rec_email == clean_sender) or mentioned:
                tx.client_explanation = body_text
                if attachments:
                    tx.client_attachments = attachments
                tx.status = "CLIENT_ANSWERED"
                tx.response_date = now_utc
                tx.updated_at = now_utc
                history = list(meta.get("query_history") or [])
                history.append({
                    "sender": "client",
                    "text": body_text,
                    "timestamp": now_iso,
                    "attachments": attachments,
                })
                meta["query_history"] = history
                meta["query_status"] = "CLIENT_ANSWERED"
                tx.metadata_json = meta
                flag_modified(tx, "metadata_json")
                session.add(tx)
                session.commit()
                return {"item_key": f"BANK:{tx.id}", "description": tx.description, "amount": tx.amount}

        # Check MonthEndCloseChecklist for open controller inquiries
        from app.models.db_models import MonthEndCloseChecklist
        checklists = session.exec(
            select(MonthEndCloseChecklist)
            .where(MonthEndCloseChecklist.client_id.in_(aliases))
            .where(MonthEndCloseChecklist.status.in_(["IN_PROGRESS", "NEEDS_REVIEW", "DRAFT", "PREFLIGHT_COMPLETED"]))
            .order_by(MonthEndCloseChecklist.updated_at.desc())
        ).all()

        for cl in checklists:
            steps = list(cl.steps or [])
            step_modified = False
            matched_step_title = ""
            for step in steps:
                inq_status = step.get("inquiry_status")
                target_email = str(step.get("target_email") or "").strip().lower()
                target_phone = str(step.get("target_phone") or "").strip()
                step_title = str(step.get("title") or "").lower()
                step_cat = str(step.get("category") or "").lower()
                step_id = str(step.get("step_id") or "").lower()

                is_sender_match = (
                    (target_email and target_email == clean_sender)
                    or (target_phone and normalize_phone(target_phone) == normalize_phone(sender_address))
                )
                words = [w for w in re.findall(r"[a-zA-Z]{4,}", step_title) if w not in ("check", "audit", "verify", "reconcile")]
                is_content_match = (
                    step_id in body_text.lower()
                    or any(w in body_text.lower() for w in words[:4])
                    or (step_cat in body_text.lower())
                )
                if inq_status == "SENT" and (is_sender_match or is_content_match or len(steps) == 1):
                    step["inquiry_status"] = "ANSWERED"
                    step["inquiry_response"] = body_text
                    step["inquiry_answered_at"] = now_iso
                    prev_findings = step.get("findings_summary") or ""
                    step["findings_summary"] = (
                        f"{prev_findings}\n\n[Controller Response via {sender_address}]: {body_text}".strip()
                    )
                    if step.get("status") == "BLOCKED":
                        step["status"] = "IN_PROGRESS"
                    matched_step_title = step.get("title") or step_id
                    step_modified = True
                    break

            if step_modified:
                cl.steps = [dict(s) for s in steps]
                cl.updated_at = now_utc
                flag_modified(cl, "steps")
                session.add(cl)
                session.commit()
                session.refresh(cl)
                logger.info(
                    f"Controller reply applied to MonthEndCloseChecklist '{cl.checklist_id}' step '{matched_step_title}'."
                )
                return {
                    "item_key": f"GL_CHECKLIST:{cl.checklist_id}",
                    "description": f"Month-End Close inquiry answered for {cl.period_month} {cl.period_year}: {matched_step_title}",
                    "amount": 0.0,
                }

        return None

    @classmethod
    def _gather_live_agent_context(
        cls,
        session: Session,
        client: ClientOrganization,
        agent: Dict[str, Any],
    ) -> Dict[str, Any]:
        """Gathers live transaction statistics and recent items for this client and agent."""
        from app.api.v1.clients import get_client_id_aliases
        aliases = get_client_id_aliases(client.id) or [client.id]
        section = str(agent.get("section") or "AR").upper()

        if section == "BANK":
            txs = session.exec(
                select(BankTransaction)
                .where(BankTransaction.client_id.in_(aliases))
                .order_by(BankTransaction.transaction_date.desc())
            ).all()
            unmapped = [t for t in txs if t.status == "UNMAPPED"]
            queried = [t for t in txs if t.status == "CLARIFICATION_REQUESTED"]
            answered = [t for t in txs if t.status == "CLIENT_ANSWERED"]
            mapped = [t for t in txs if t.status in ("MAPPED", "POSTED")]
            total_amt = round(sum(float(t.amount or 0.0) for t in txs), 2)
            sample_lines = [
                f"{t.transaction_date}: {t.description} | GHS {float(t.amount or 0.0):,.2f} ({t.transaction_type}) | Account: {t.bank_account_name or 'Bank'} | Status: {t.status}"
                for t in txs[:12]
            ]
            return {
                "section": "BANK",
                "total_items": len(txs),
                "pending_count": len(unmapped) + len(queried),
                "unmapped_count": len(unmapped),
                "awaiting_client_count": len(queried),
                "client_answered_count": len(answered),
                "approved_or_mapped_count": len(mapped),
                "total_amount_ghs": total_amt,
                "sample_transactions": sample_lines,
            }

        # AR, AP, or GL StagedTransaction rows
        staged = session.exec(
            select(StagedTransaction)
            .where(StagedTransaction.client_id.in_(aliases))
            .where(StagedTransaction.pipeline_type == section)
            .order_by(StagedTransaction.transaction_date.desc(), StagedTransaction.id.desc())
        ).all()
        pending = [s for s in staged if not s.approved and s.status not in ("APPROVED", "INVOICED", "BILLED")]
        approved = [s for s in staged if s.approved or s.status in ("APPROVED", "INVOICED", "BILLED")]
        discrepancies = [s for s in staged if float(s.discrepancy_amount or 0.0) > 0]
        queried = [
            s for s in staged
            if str((s.metadata_json or {}).get("query_status") or "").upper() in ("CLARIFICATION_REQUESTED", "CLIENT_ANSWERED")
        ]
        total_amt = round(sum(float(s.total_amount or 0.0) for s in staged), 2)
        party_label = "Vendor" if section == "AP" else "Customer"
        sample_lines = []
        for s in staged[:12]:
            meta = s.metadata_json or {}
            party = meta.get("vendor_name") if section == "AP" else (meta.get("customer_name") or meta.get("reconciled_customer_name") or s.source_file_name)
            sample_lines.append(
                f"{s.transaction_date}: {s.item_or_description} | {party_label}: {party} | GHS {float(s.total_amount or 0.0):,.2f} | Status: {s.status}"
            )

        return {
            "section": section,
            "total_items": len(staged),
            "pending_count": len(pending),
            "approved_or_mapped_count": len(approved),
            "discrepancy_count": len(discrepancies),
            "active_queries_count": len(queried),
            "total_amount_ghs": total_amt,
            "sample_transactions": sample_lines,
        }

    @classmethod
    async def _generate_ai_agent_reply(
        cls,
        client: ClientOrganization,
        agent: Dict[str, Any],
        channel: str,
        sender_address: str,
        subject: Optional[str],
        user_message: str,
        ledger_context: Dict[str, Any],
        knowledge_prompt: str,
        learned_entries: List[ClientKnowledgeEntry],
        clarification_updated: Optional[Dict[str, Any]],
    ) -> str:
        """
        Generates a response from the autonomous accounting agent using the Gemini AI Engine,
        with a deterministic data-grounded fallback when running offline or in test mode.
        """
        agent_name = str(agent.get("name") or "Accounting Agent")
        section = str(agent.get("section") or "AR").upper()
        sample_tx_block = "\n".join(f"- {ln}" for ln in ledger_context.get("sample_transactions", [])) or "- No transactions staged yet."
        learned_block = (
            "\n".join(f"- [{e.category}] {e.title}: {e.rule_content}" for e in learned_entries)
            if learned_entries
            else "None in this message."
        )

        system_prompt = f"""
You are "{agent_name}", an autonomous AI Accounting Agent for client "{client.name}" ({client.industry}) running on S4 Automations.
Your specialization section is: {section} ({agent.get('entity_type', section)}).
Your dedicated agent email is: {agent.get('agent_email')}.
Communication Channel: {channel}.
Sender: {sender_address}.

### Live Ledger Summary for {client.name} ({section}):
- Total Transactions Tracked: {ledger_context.get('total_items', 0)}
- Total Value: GHS {ledger_context.get('total_amount_ghs', 0.0):,.2f}
- Pending Review / Unmapped: {ledger_context.get('pending_count', 0)}
- Approved / Categorized: {ledger_context.get('approved_or_mapped_count', 0)}
- Flagged Discrepancies: {ledger_context.get('discrepancy_count', 0)}

### Recent Transactions in {section} Queue:
{sample_tx_block}

{knowledge_prompt or '### Client-Specific Knowledge Base: No custom rules stored yet.'}

### Newly Learned Knowledge from This Message:
{learned_block}

### Instructions:
1. Respond directly, accurately, and professionally as {agent_name} for {client.name}.
2. Ground your answer in the Live Ledger Summary, Recent Transactions, and Client-Specific Knowledge Base above.
3. For AR (Accounts Receivable), always refer to the party as "Customer". For AP (Accounts Payable), always refer to the party as "Vendor".
4. If new knowledge rules were learned from the user's message, explicitly confirm the rule(s) you saved to {client.name}'s knowledge base.
5. Keep the response concise and well-structured for {channel}. Do not use em dashes.
"""

        if settings.GEMINI_API_KEY and not settings.MOCK_MODE:
            try:
                import asyncio as _asyncio
                from google import genai
                ai_client = genai.Client(api_key=settings.GEMINI_API_KEY)
                resp = await _asyncio.wait_for(
                    _asyncio.to_thread(
                        ai_client.models.generate_content,
                        model=settings.GEMINI_MODEL or "gemini-2.5-flash",
                        contents=f"{system_prompt}\n\nUser Message ({subject or 'Direct Message'}):\n{user_message}",
                    ),
                    timeout=25.0,
                )
                if resp and resp.text:
                    return resp.text.strip().replace("\u2014", "-")
            except Exception as e:
                logger.warning(f"Gemini agent response fallback triggered: {e}")

        # Deterministic, context-grounded AI response synthesizer
        parts: List[str] = [
            f"Hello from {agent_name} ({client.name} - {section} Agent)."
        ]

        if learned_entries:
            rule_Summaries = "; ".join(f"'{e.title}'" for e in learned_entries)
            parts.append(
                f"I have learned and saved {len(learned_entries)} new client-specific rule(s) into {client.name}'s Knowledge Base: {rule_Summaries}. I will automatically apply this knowledge to future extractions, categorizations, and responses."
            )

        if clarification_updated:
            parts.append(
                f"Thank you. I have recorded your clarification for transaction '{clarification_updated.get('description')}' (GHS {float(clarification_updated.get('amount') or 0.0):,.2f}) and marked it as Client Answered for accountant review."
            )

        # Check if the user asked about a term covered by the client's knowledge base
        active_kb = ClientKnowledgeService.list_knowledge(
            session=Session(
                bind=None  # We already have knowledge_prompt string
            ) if False else None,  # Use knowledge_prompt directly below
            client_id=client.id,
        ) if False else []

        if knowledge_prompt:
            # Find any matching lines in knowledge_prompt relevant to words in user_message
            msg_words = [w.lower() for w in re.findall(r"[a-zA-Z0-9]{3,}", user_message) if w.lower() not in {"what", "how", "the", "for", "and", "are", "can", "you", "tell", "about", "status", "please"}]
            matched_kb_lines = []
            for ln in knowledge_prompt.splitlines():
                if ln.startswith("- [") and any(w in ln.lower() for w in msg_words):
                    matched_kb_lines.append(ln[2:])
            if matched_kb_lines:
                parts.append(
                    "Based on " + client.name + "'s Knowledge Base: " + " | ".join(matched_kb_lines[:3])
                )

        total_items = ledger_context.get("total_items", 0)
        total_amt = float(ledger_context.get("total_amount_ghs", 0.0))
        pending_cnt = ledger_context.get("pending_count", 0)
        approved_cnt = ledger_context.get("approved_or_mapped_count", 0)

        parts.append(
            f"Current {section} Ledger Summary for {client.name}: {total_items} transaction(s) totaling GHS {total_amt:,.2f} ({pending_cnt} pending review, {approved_cnt} approved/mapped)."
        )

        samples = ledger_context.get("sample_transactions") or []
        if samples:
            msg_words = [w.lower() for w in re.findall(r"[a-zA-Z0-9]{3,}", user_message)]
            matching_samples = [s for s in samples if any(w in s.lower() for w in msg_words)]
            selected_samples = matching_samples[:3] if matching_samples else samples[:3]
            parts.append("Recent items: " + " ; ".join(selected_samples))

        return "\n\n".join(parts).replace("\u2014", "-")

    @staticmethod
    def _format_email_reply_html(
        client_name: str,
        agent_name: str,
        agent_email: str,
        reply_text: str,
        learned_entries: Optional[List[ClientKnowledgeEntry]] = None,
    ) -> str:
        """Formats a clean HTML email body for outbound agent replies."""
        paragraphs = "".join(
            f"<p style='margin: 0 0 12px 0; color: #1e293b; font-size: 14px; line-height: 1.6;'>{p}</p>"
            for p in reply_text.split("\n\n")
            if p.strip()
        )
        learned_badge = ""
        if learned_entries:
            items_html = "".join(
                f"<li style='margin-bottom: 4px;'><strong>{e.title}</strong> ({e.category})</li>"
                for e in learned_entries
            )
            learned_badge = f"""
            <div style="background: #f0fdf4; border: 1px solid #bbf7d0; border-radius: 10px; padding: 12px 16px; margin: 16px 0;">
                <div style="font-size: 11px; font-weight: 700; color: #15803d; text-transform: uppercase; margin-bottom: 6px;">
                    New Client Knowledge Saved ({len(learned_entries)})
                </div>
                <ul style="margin: 0; padding-left: 18px; color: #166534; font-size: 13px;">{items_html}</ul>
            </div>
            """

        return f"""
        <div style="background-color: #f8fafc; padding: 28px 16px; font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;">
            <div style="max-width: 600px; margin: 0 auto; background: #ffffff; border: 1px solid #e2e8f0; border-radius: 14px; padding: 28px;">
                <div style="display: inline-block; padding: 4px 12px; background: #e0f2fe; color: #0369a1; border-radius: 9999px; font-size: 11px; font-weight: 700; margin-bottom: 14px;">
                    {agent_name} &bull; {client_name}
                </div>
                {paragraphs}
                {learned_badge}
                <hr style="border: 0; border-top: 1px solid #e2e8f0; margin: 20px 0;" />
                <div style="font-size: 11px; color: #64748b;">
                    Dedicated Agent Address: <strong>{agent_email}</strong> &bull; Powered by S4 Automations AI Engine
                </div>
            </div>
        </div>
        """
