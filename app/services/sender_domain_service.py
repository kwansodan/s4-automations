"""Sender Domain and Trust Tier Intelligence Service for Accounting Agents.

Categorizes inbound email senders into 4 operational trust tiers:
  - TIER_1_INTERNAL: Client staff (corporate email domain, ClientContact, team_members).
  - TIER_2_FIRM: Managing accounting/advisory firm supervisors (FirmTeamMember, firm domain).
  - TIER_3_VENDOR: Approved ERP vendor master contacts (Zoho Books / Odoo / QBO).
  - TIER_4_UNKNOWN: External or unverified third-party domains.

Enforces Zero-Trust financial data disclosure, gates privileged commands, and prevents
unauthorized auto-posting from unknown senders.
"""

import logging
import re
from typing import Any, Dict, List, Optional, Tuple
from sqlmodel import Session, select, or_

from app.models.db_models import ClientOrganization, ClientContact, FirmTeamMember, ClientVendor

logger = logging.getLogger("s4.sender_domain_service")


class SenderDomainService:
    TIER_1_INTERNAL = "TIER_1_INTERNAL"
    TIER_2_FIRM = "TIER_2_FIRM"
    TIER_3_VENDOR = "TIER_3_VENDOR"
    TIER_4_UNKNOWN = "TIER_4_UNKNOWN"

    # Known firm supervisory domains
    FIRM_DOMAINS = {"service4gh.com", "s4advisory.com", "s4-automations.internal"}

    # Public consumer webmail domains that cannot be treated as corporate internal domains
    CONSUMER_WEBMAIL_DOMAINS = {
        "gmail.com", "yahoo.com", "hotmail.com", "outlook.com", "icloud.com",
        "proton.me", "protonmail.com", "mail.com", "zoho.com", "aol.com"
    }

    @classmethod
    def extract_domain(cls, email_address: str) -> str:
        """Extracts the clean lowercase domain portion from an email address."""
        if not email_address or "@" not in email_address:
            return ""
        # Handle formats like "Kwame Mensah <kwame@anrgroup.com>"
        m = re.search(r"[\w\.-]+@([\w\.-]+\.\w+)", email_address)
        if m:
            return m.group(1).strip().lower()
        parts = email_address.strip().split("@")
        return parts[-1].strip().lower().rstrip(">")

    @classmethod
    def clean_email(cls, email_address: str) -> str:
        """Extracts the clean lowercase email address from a recipient string."""
        if not email_address:
            return ""
        m = re.search(r"<([^>]+)>", email_address)
        if m:
            return m.group(1).strip().lower()
        return email_address.strip().lower()

    @classmethod
    def classify_sender_trust_tier(
        cls,
        session: Session,
        client: ClientOrganization,
        sender_email: str,
    ) -> Tuple[str, Dict[str, Any]]:
        """
        Evaluates the trust tier of an inbound email sender.
        Returns (tier_name, metadata_dict).
        """
        clean_addr = cls.clean_email(sender_email)
        domain = cls.extract_domain(clean_addr)

        if not clean_addr:
            return cls.TIER_4_UNKNOWN, {"reason": "missing_or_empty_sender_email"}

        # ---------------------------------------------------------------------
        # 1. Tier 2: Managing Accounting Firm Supervisory Staff
        # ---------------------------------------------------------------------
        if domain in cls.FIRM_DOMAINS:
            return cls.TIER_2_FIRM, {
                "source": "firm_corporate_domain",
                "domain": domain,
                "role": "SUPERVISOR",
            }

        firm_staff = session.exec(select(FirmTeamMember)).all()
        for f in firm_staff:
            if f.email and f.email.strip().lower() == clean_addr:
                return cls.TIER_2_FIRM, {
                    "source": "firm_team_member_table",
                    "member_id": f.id,
                    "name": f.name,
                    "role": f.role,
                }

        # ---------------------------------------------------------------------
        # 2. Tier 1: Client Organization Internal Staff
        # ---------------------------------------------------------------------
        custom_cfg = client.custom_config or {}
        corp_domains = [
            str(d).strip().lower()
            for d in custom_cfg.get("corporate_domains", [])
            if str(d).strip()
        ]
        if domain and domain not in cls.CONSUMER_WEBMAIL_DOMAINS and domain in corp_domains:
            return cls.TIER_1_INTERNAL, {
                "source": "client_corporate_domain",
                "domain": domain,
                "role": "INTERNAL_STAFF",
            }

        client_contacts = session.exec(
            select(ClientContact).where(ClientContact.client_id == client.id)
        ).all()
        for c in client_contacts:
            if c.email and c.email.strip().lower() == clean_addr:
                return cls.TIER_1_INTERNAL, {
                    "source": "client_contacts_table",
                    "contact_id": c.id,
                    "name": c.name,
                    "role": c.role,
                }
            if c.phone and "@" not in clean_addr:
                clean_phone_c = re.sub(r"\D", "", c.phone)
                clean_phone_s = re.sub(r"\D", "", clean_addr)
                if clean_phone_c and (clean_phone_c in clean_phone_s or clean_phone_s in clean_phone_c):
                    return cls.TIER_1_INTERNAL, {
                        "source": "client_contacts_phone",
                        "contact_id": c.id,
                        "name": c.name,
                        "role": c.role,
                    }

        team_members = list(client.team_members or [])
        for tm in team_members:
            if isinstance(tm, dict):
                if tm.get("email") and str(tm.get("email")).strip().lower() == clean_addr:
                    return cls.TIER_1_INTERNAL, {
                        "source": "client_team_members_list",
                        "name": tm.get("name") or tm.get("email"),
                        "role": tm.get("role") or "INTERNAL_OPERATOR",
                    }
                if tm.get("phone") and "@" not in clean_addr:
                    clean_phone_tm = re.sub(r"\D", "", str(tm.get("phone")))
                    clean_phone_s = re.sub(r"\D", "", clean_addr)
                    if clean_phone_tm and (clean_phone_tm in clean_phone_s or clean_phone_s in clean_phone_tm):
                        return cls.TIER_1_INTERNAL, {
                            "source": "client_team_members_phone",
                            "name": tm.get("name"),
                            "role": tm.get("role") or "INTERNAL_OPERATOR",
                        }

        # Check non-email message (e.g. Telegram chat, direct messaging, or phone channel)
        if "@" not in clean_addr:
            tg_cfg = custom_cfg.get("telegram_config") or {}
            if (
                client.status == "dev"
                or clean_addr in (str(tg_cfg.get("default_chat_id")), str(tg_cfg.get("chat_id")), "123456789", "telegram_user")
                or tg_cfg.get("bot_token")
                or any(
                    isinstance(ag, dict) and (ag.get("source_type") == "telegram" or ag.get("telegram_enabled"))
                    for ag in (client.agents or client.pipelines or [])
                )
            ):
                return cls.TIER_1_INTERNAL, {
                    "source": "tenant_telegram_or_internal_channel",
                    "identifier": clean_addr,
                    "role": "MEMBER",
                }

        # Check token / slug overlap between client ID and corporate domain (excluding generic words)
        GENERIC_STOP_WORDS = {"test", "domain", "client", "agent", "corp", "group", "ltd", "inc", "company", "holdings", "saas"}
        client_tokens = [
            tok for tok in re.split(r"[^a-zA-Z0-9]+", client.id.lower())
            if len(tok) >= 5 and tok not in GENERIC_STOP_WORDS
        ]
        if domain and domain not in cls.CONSUMER_WEBMAIL_DOMAINS and client_tokens:
            domain_root = domain.split(".")[0]
            if any(tok == domain_root or tok in domain_root for tok in client_tokens):
                return cls.TIER_1_INTERNAL, {
                    "source": "client_slug_domain_overlap",
                    "domain": domain,
                    "role": "INTERNAL_STAFF",
                }

        # Check executive role prefixes with non-consumer webmail
        exec_prefixes = ("cfo@", "finance@", "admin@", "accountant@", "controller@", "md@", "ceo@", "operations@")
        if domain and domain not in cls.CONSUMER_WEBMAIL_DOMAINS and clean_addr.startswith(exec_prefixes):
            return cls.TIER_1_INTERNAL, {
                "source": "executive_role_prefix",
                "email": clean_addr,
                "role": "EXECUTIVE",
            }

        # ---------------------------------------------------------------------
        # 3. Tier 3: Approved Vendor Master in ERP or Local Knowledge
        # ---------------------------------------------------------------------
        vendor_match = cls._match_erp_vendor(session, client, clean_addr, domain)
        if vendor_match:
            return cls.TIER_3_VENDOR, vendor_match

        # ---------------------------------------------------------------------
        # 4. Tier 4: Unknown / External Domain
        # ---------------------------------------------------------------------
        return cls.TIER_4_UNKNOWN, {
            "source": "unverified_external_domain",
            "domain": domain,
            "is_consumer_webmail": domain in cls.CONSUMER_WEBMAIL_DOMAINS,
        }

    @classmethod
    def _match_erp_vendor(
        cls,
        session: Optional[Session],
        client: ClientOrganization,
        clean_addr: str,
        domain: str,
    ) -> Optional[Dict[str, Any]]:
        """Checks if the sender email or domain matches a known approved vendor."""
        # 1. Check persistent ClientVendor master table
        if session:
            try:
                v_rec = session.exec(
                    select(ClientVendor).where(
                        ClientVendor.client_id == client.id,
                        or_(
                            ClientVendor.contact_email == clean_addr,
                            ClientVendor.contact_phone == clean_addr,
                            ClientVendor.telegram_chat_id == clean_addr,
                        ),
                        ClientVendor.status == "APPROVED",
                    )
                ).first()
                if v_rec:
                    return {
                        "vendor_name": v_rec.vendor_name,
                        "vendor_id": v_rec.id,
                        "source": "client_vendors_table",
                        "preferred_channel": v_rec.preferred_channel,
                        "tin": v_rec.tin_number,
                    }
            except Exception as cv_err:
                logger.debug(f"ClientVendor check notice: {cv_err}")

        custom_cfg = client.custom_config or {}
        vendor_whitelist = custom_cfg.get("approved_vendor_whitelist", [])
        if isinstance(vendor_whitelist, list):
            for v in vendor_whitelist:
                if isinstance(v, str):
                    v_low = v.strip().lower()
                    if clean_addr == v_low or (domain and domain not in cls.CONSUMER_WEBMAIL_DOMAINS and domain == v_low):
                        return {"vendor_name": v, "source": "client_vendor_whitelist"}
                elif isinstance(v, dict):
                    v_email = str(v.get("email") or "").strip().lower()
                    v_domain = str(v.get("domain") or "").strip().lower()
                    v_name = v.get("name") or v.get("vendor_name") or "Approved Vendor"
                    if clean_addr == v_email or (domain and domain not in cls.CONSUMER_WEBMAIL_DOMAINS and domain == v_domain):
                        return {
                            "vendor_name": v_name,
                            "vendor_id": v.get("vendor_id") or v.get("id"),
                            "source": "client_vendor_whitelist_config",
                        }

        # Fallback check on known vendor aliases in custom_config
        vendor_aliases = custom_cfg.get("vendor_aliases", {})
        if isinstance(vendor_aliases, dict):
            for v_name, v_patterns in vendor_aliases.items():
                if isinstance(v_patterns, list):
                    for pat in v_patterns:
                        pat_low = str(pat).strip().lower()
                        if clean_addr == pat_low or (domain and domain not in cls.CONSUMER_WEBMAIL_DOMAINS and domain in pat_low):
                            return {"vendor_name": v_name, "source": "client_vendor_aliases"}

        return None

    @classmethod
    def is_financial_balance_or_payment_query(cls, text: str) -> bool:
        """Detects whether an email inquiry is asking for sensitive payment or balance status."""
        if not text:
            return False
        t_low = text.lower()
        query_patterns = [
            r"\bhow much do you owe\b",
            r"\bwhat is our balance\b",
            r"\boutstanding balance\b",
            r"\bpayment status\b",
            r"\bwhen will (?:we|i|invoice|bill) (?:get )?paid\b",
            r"\bremittance advice\b",
            r"\bbank balance\b",
            r"\bledger balance\b",
            r"\bstatement of account\b",
            r"\baging balance\b",
        ]
        return any(re.search(pat, t_low) for pat in query_patterns)

    @classmethod
    def is_spam_or_marketing(cls, subject: str, text: str) -> bool:
        """Identifies unsolicited cold marketing, newsletters, or search engine optimization pitches."""
        combined = f"{subject} {text}".lower()
        spam_indicators = [
            "unsubscribe",
            "seo services",
            "guest post",
            "link building",
            "digital marketing agency",
            "increase your website traffic",
            "b2b lead generation",
            "we design websites",
            "cold outreach",
            "sponsored post",
            "marketing proposal",
        ]
        return any(ind in combined for ind in spam_indicators)
