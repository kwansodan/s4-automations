"""Inbound Email Triage, Cloud Storage Intake, and Security Shield Service.

Classifies incoming emails into operational, security, and document categories:
  - BOUNCE_OR_AUTOREPLY: Suppresses replies to mailer-daemons and auto-submitted messages to prevent mail loops.
  - SPAM_OR_PHISHING: Identifies unsolicited marketing pitches and link building campaigns.
  - CLOUD_DRIVE_INVITE: Detects OneDrive, SharePoint, Google Drive, and Dropbox file/folder sharing links.
  - VENDOR_BANK_CHANGE_REQUEST: Detects Business Email Compromise (BEC) attempts to alter banking/MoMo details.
  - VENDOR_MISSING_ATTACHMENT: Identifies emails promising attached bills/invoices where no file was attached.
  - SERVICE_SECURITY_CODE: Extracts 2FA / OTP security verification codes and pushes them to Telegram.
  - VENDOR_PAYMENT_INQUIRY: Identifies queries asking for payment status or account balance.
  - VENDOR_INVOICE_SUBMISSION: Standard invoice/bill submission with file attachments.
  - GENERAL_CONVERSATION: Normal human correspondence and operational clarifications.
"""

import enum
import logging
import re
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field

logger = logging.getLogger("s4.email_triage_service")


class EmailTriageCategory(str, enum.Enum):
    BOUNCE_OR_AUTOREPLY = "BOUNCE_OR_AUTOREPLY"
    SPAM_OR_PHISHING = "SPAM_OR_PHISHING"
    CLOUD_DRIVE_INVITE = "CLOUD_DRIVE_INVITE"
    VENDOR_BANK_CHANGE_REQUEST = "VENDOR_BANK_CHANGE_REQUEST"
    VENDOR_MISSING_ATTACHMENT = "VENDOR_MISSING_ATTACHMENT"
    SERVICE_SECURITY_CODE = "SERVICE_SECURITY_CODE"
    VENDOR_PAYMENT_INQUIRY = "VENDOR_PAYMENT_INQUIRY"
    VENDOR_INVOICE_SUBMISSION = "VENDOR_INVOICE_SUBMISSION"
    GENERAL_CONVERSATION = "GENERAL_CONVERSATION"


class EmailTriageResult(BaseModel):
    category: EmailTriageCategory
    confidence: float = 1.0
    reason: str
    metadata: Dict[str, Any] = Field(default_factory=dict)
    suppress_reply: bool = False


class EmailTriageService:
    # -------------------------------------------------------------------------
    # 1. Bounce and Autoreply Loop Prevention Patterns
    # -------------------------------------------------------------------------
    BOUNCE_SENDER_PATTERNS = (
        "mailer-daemon@",
        "postmaster@",
        "auto-reply@",
    )

    BOUNCE_SUBJECT_PATTERNS = [
        r"^undeliverable:",
        r"^delivery status notification",
        r"^out of office",
        r"^automatic reply",
        r"^undelivered mail returned to sender",
        r"^failure notice",
        r"^auto:",
        r"\bfailed delivery\b",
        r"\bmail delivery failed\b",
    ]

    # -------------------------------------------------------------------------
    # 2. Cloud Drive Sharing Patterns
    # -------------------------------------------------------------------------
    CLOUD_DRIVE_DOMAINS = (
        "sharepointonline.com",
        "onedrive.com",
        "google.com",
        "dropbox.com",
        "box.com",
    )

    CLOUD_DRIVE_URL_PATTERNS = [
        (r"https?://(?:[a-zA-Z0-9\-]+\.)?1drv\.ms/[^\s\"'>]+", "OneDrive"),
        (r"https?://(?:[a-zA-Z0-9\-]+\.)?sharepoint\.com/[^\s\"'>]+", "SharePoint"),
        (r"https?://(?:docs|drive)\.google\.com/[^\s\"'>]+", "Google Drive"),
        (r"https?://(?:www\.)?dropbox\.com/(?:s|sh|scl)/[^\s\"'>]+", "Dropbox"),
        (r"https?://(?:[a-zA-Z0-9\-]+\.)?app\.box\.com/s/[^\s\"'>]+", "Box"),
    ]

    # -------------------------------------------------------------------------
    # 3. BEC (Business Email Compromise) Bank Modification Patterns
    # -------------------------------------------------------------------------
    BEC_PATTERNS = [
        r"\bchange (?:our )?bank(?:ing)? (?:details|account|info)\b",
        r"\bnew bank account\b",
        r"\bupdate (?:our )?banking (?:details|information)\b",
        r"\bupdate payment (?:details|destination)\b",
        r"\bnew account number\b",
        r"\bchange (?:our )?momo (?:number|details)\b",
        r"\bnew momo (?:number|account)\b",
        r"\bnew sort code\b",
        r"\bnew iban\b",
        r"\bnouveau compte bancaire\b",
        r"\bchanger nos coordonn[eé]es bancaires\b",
    ]

    # -------------------------------------------------------------------------
    # 4. Missing Attachment Detection Keywords
    # -------------------------------------------------------------------------
    MISSING_ATTACHMENT_KEYWORDS = [
        "find attached",
        "attached invoice",
        "attached bill",
        "enclosed invoice",
        "enclosed bill",
        "see attached",
        "attached is",
        "attached are",
        "ci-joint la facture",
        "ci-joint",
        "veuillez trouver ci-joint",
        "attached please find",
        "please find attached",
        "attached pdf",
    ]

    # -------------------------------------------------------------------------
    # 5. Service Security Codes / OTP Patterns
    # -------------------------------------------------------------------------
    SECURITY_CODE_SENDERS = (
        "microsoft",
        "google",
        "zoho",
        "odoo",
        "mailjet",
        "sendgrid",
        "twilio",
        "aws",
        "github",
        "meta",
        "apple",
        "intuit",
    )

    SECURITY_CODE_SUBJECT_KEYWORDS = [
        "verification code",
        "security code",
        "single-use code",
        "one-time password",
        "your otp",
        "code de verification",
        "code de vérification",
        "password reset code",
    ]

    @classmethod
    def detect_bounce_or_autoreply(
        cls,
        sender: str,
        subject: str,
        headers: Optional[Dict[str, Any]] = None,
        body_text: str = "",
    ) -> Optional[Dict[str, Any]]:
        """
        Detects if an inbound email is an automated NDR, bounce, or out-of-office autoreply.
        Returns a dictionary with detection reasons, or None.
        """
        s_low = (sender or "").strip().lower()
        sub_low = (subject or "").strip().lower()
        hdr = {str(k).lower(): str(v).lower() for k, v in (headers or {}).items()}

        # 1. Header checks (RFC 3834 / standard mail systems)
        auto_submitted = hdr.get("auto-submitted", "")
        if auto_submitted and auto_submitted != "no":
            return {"trigger": "header_auto_submitted", "value": auto_submitted}

        x_autoreply = hdr.get("x-autoreply", "")
        if x_autoreply == "yes":
            return {"trigger": "header_x_autoreply", "value": x_autoreply}

        if "x-failed-recipients" in hdr:
            return {"trigger": "header_x_failed_recipients", "value": hdr["x-failed-recipients"]}

        # 2. Sender checks
        for b_pat in cls.BOUNCE_SENDER_PATTERNS:
            if s_low.startswith(b_pat) or f"<{b_pat}" in s_low:
                return {"trigger": "sender_prefix", "value": b_pat}

        # 3. Subject checks
        for pat in cls.BOUNCE_SUBJECT_PATTERNS:
            if re.search(pat, sub_low):
                return {"trigger": "subject_bounce_pattern", "value": pat}

        # 4. Bulk autoreply body signals
        if (
            "i am currently out of the office" in body_text.lower()
            or "i will be out of the office" in body_text.lower()
            or "auto-generated message" in body_text.lower()
        ):
            return {"trigger": "body_autoreply_phrase", "value": "out_of_office_text"}

        return None

    @classmethod
    def extract_cloud_drive_links(
        cls,
        subject: str = "",
        body_text: str = "",
        sender: str = "",
    ) -> Optional[Dict[str, Any]]:
        """
        Detects cloud storage file or folder share links (OneDrive, SharePoint, Google Drive, Dropbox, Box).
        Returns metadata including URLs and provider names, or None.
        """
        combined = f"{subject} {body_text}"
        found_links: List[Dict[str, str]] = []

        for pat, provider in cls.CLOUD_DRIVE_URL_PATTERNS:
            matches = re.findall(pat, combined)
            for m in matches:
                clean_url = m.rstrip(".,;)>\"'")
                found_links.append({"url": clean_url, "provider": provider})

        s_low = sender.lower()
        is_cloud_sender = any(cd in s_low for cd in cls.CLOUD_DRIVE_DOMAINS)
        is_share_phrase = (
            "shared a folder" in combined.lower()
            or "shared a file" in combined.lower()
            or "shared with you" in combined.lower()
            or "invited you to" in combined.lower()
            or "access onedrive" in combined.lower()
            or "view file" in combined.lower()
        )

        if found_links or (is_cloud_sender and is_share_phrase):
            primary_url = found_links[0]["url"] if found_links else ""
            primary_provider = found_links[0]["provider"] if found_links else "Cloud Storage"
            return {
                "provider": primary_provider,
                "primary_url": primary_url,
                "all_links": found_links,
                "sender": sender,
                "is_system_noreply": "no-reply" in s_low or "noreply" in s_low,
            }

        return None

    @classmethod
    def detect_bank_modification_request(
        cls,
        subject: str = "",
        body_text: str = "",
    ) -> Optional[Dict[str, Any]]:
        """
        Detects Business Email Compromise (BEC) attempts where a sender asks to
        update, change, or redirect vendor bank accounts, sort codes, or Mobile Money numbers.
        """
        combined = f"{subject} {body_text}".lower()
        matched_patterns = []
        for pat in cls.BEC_PATTERNS:
            if re.search(pat, combined):
                matched_patterns.append(pat)

        if matched_patterns:
            return {
                "is_bec_risk": True,
                "matched_patterns": matched_patterns,
                "alert_level": "CRITICAL_FRAUD_RISK",
            }
        return None

    @classmethod
    def detect_missing_attachment_intent(
        cls,
        subject: str = "",
        body_text: str = "",
        attachments: Optional[List[Dict[str, Any]]] = None,
    ) -> bool:
        """
        Returns True if the message promises an attached bill or invoice but the attachments list is empty.
        """
        if attachments and len(attachments) > 0:
            return False

        combined = f"{subject} {body_text}".lower()
        return any(kw in combined for kw in cls.MISSING_ATTACHMENT_KEYWORDS)

    @classmethod
    def extract_service_security_code(
        cls,
        sender: str = "",
        subject: str = "",
        body_text: str = "",
    ) -> Optional[Dict[str, Any]]:
        """
        Detects single-use verification codes / OTPs sent by third-party services
        (e.g. Microsoft, Google, Zoho, Odoo) and extracts the numeric or alphanumeric code.
        """
        combined_subject = subject.lower()
        combined_body = body_text

        # Must have an OTP or verification subject/phrase
        has_security_keyword = any(kw in combined_subject for kw in cls.SECURITY_CODE_SUBJECT_KEYWORDS) or any(
            kw in combined_body.lower() for kw in cls.SECURITY_CODE_SUBJECT_KEYWORDS
        )
        if not has_security_keyword:
            return None

        # Look for 4 to 8 digit code
        code_matches = re.findall(r"\b([0-9]{4,8})\b", combined_body)
        if not code_matches:
            # Fallback for alphanumeric codes like "ABC-1234"
            code_matches = re.findall(r"\b([A-Z0-9]{3,4}-[A-Z0-9]{3,4})\b", combined_body)

        if code_matches:
            service_name = "Service Verification"
            s_low = sender.lower()
            for s in cls.SECURITY_CODE_SENDERS:
                if s in s_low or s in combined_subject:
                    service_name = s.capitalize()
                    break

            return {
                "code": code_matches[0],
                "service_name": service_name,
                "sender": sender,
            }
        return None

    @classmethod
    def classify_inbound_email(
        cls,
        sender: str,
        recipient: str,
        subject: str,
        body_text: str,
        headers: Optional[Dict[str, Any]] = None,
        attachments: Optional[List[Dict[str, Any]]] = None,
    ) -> EmailTriageResult:
        """
        Performs exhaustive triage classification on an inbound email.
        Evaluates categories in order of security and loop suppression priority:
          1. BOUNCE_OR_AUTOREPLY
          2. VENDOR_BANK_CHANGE_REQUEST (BEC Alert)
          3. SERVICE_SECURITY_CODE (2FA Forward)
          4. CLOUD_DRIVE_INVITE (OneDrive/SharePoint/Google Drive)
          5. SPAM_OR_PHISHING
          6. VENDOR_MISSING_ATTACHMENT
          7. VENDOR_INVOICE_SUBMISSION (Valid documents attached)
          8. VENDOR_PAYMENT_INQUIRY
          9. GENERAL_CONVERSATION
        """
        # 1. Loop Prevention: Bounce, Mailer-Daemon, Out-of-Office Autoreply
        bounce_info = cls.detect_bounce_or_autoreply(
            sender=sender,
            subject=subject,
            headers=headers,
            body_text=body_text,
        )
        if bounce_info:
            return EmailTriageResult(
                category=EmailTriageCategory.BOUNCE_OR_AUTOREPLY,
                confidence=1.0,
                reason=f"Detected system autoreply or mail delivery bounce via {bounce_info.get('trigger')}.",
                metadata=bounce_info,
                suppress_reply=True,
            )

        # 2. Critical Security: Business Email Compromise (BEC) Bank Account Alteration
        bec_info = cls.detect_bank_modification_request(subject=subject, body_text=body_text)
        if bec_info:
            return EmailTriageResult(
                category=EmailTriageCategory.VENDOR_BANK_CHANGE_REQUEST,
                confidence=0.98,
                reason="Detected high-risk request to alter vendor banking, account number, or Mobile Money payout details.",
                metadata=bec_info,
                suppress_reply=False,
            )

        # 3. Security OTP / Verification Code Forwarding
        security_code_info = cls.extract_service_security_code(
            sender=sender,
            subject=subject,
            body_text=body_text,
        )
        if security_code_info:
            return EmailTriageResult(
                category=EmailTriageCategory.SERVICE_SECURITY_CODE,
                confidence=0.95,
                reason=f"Detected single-use verification code from {security_code_info.get('service_name')}.",
                metadata=security_code_info,
                suppress_reply=True,
            )

        # 4. Cloud Storage Share Invite (OneDrive, SharePoint, Google Drive, Dropbox)
        cloud_drive_info = cls.extract_cloud_drive_links(
            subject=subject,
            body_text=body_text,
            sender=sender,
        )
        if cloud_drive_info:
            suppress = bool(cloud_drive_info.get("is_system_noreply"))
            return EmailTriageResult(
                category=EmailTriageCategory.CLOUD_DRIVE_INVITE,
                confidence=0.95,
                reason=f"Detected cloud drive repository invitation from {cloud_drive_info.get('provider')}.",
                metadata=cloud_drive_info,
                suppress_reply=suppress,
            )

        # 5. Spam, Link Building, and Cold Outreach
        from app.services.sender_domain_service import SenderDomainService
        if SenderDomainService.is_spam_or_marketing(subject or "", body_text or ""):
            return EmailTriageResult(
                category=EmailTriageCategory.SPAM_OR_PHISHING,
                confidence=0.92,
                reason="Identified unsolicited marketing proposal, link building pitch, or cold sales outreach.",
                metadata={"sender": sender},
                suppress_reply=True,
            )

        # 6. Missing Attachment Intent
        if cls.detect_missing_attachment_intent(
            subject=subject,
            body_text=body_text,
            attachments=attachments,
        ):
            return EmailTriageResult(
                category=EmailTriageCategory.VENDOR_MISSING_ATTACHMENT,
                confidence=0.94,
                reason="Sender explicitly referenced attached invoice or bill, but zero file attachments were detected.",
                metadata={"expected_attachment": True},
                suppress_reply=False,
            )

        # 7. Document Attached: Vendor Invoice Submission
        has_file_attachments = bool(attachments and len(attachments) > 0)
        if has_file_attachments:
            return EmailTriageResult(
                category=EmailTriageCategory.VENDOR_INVOICE_SUBMISSION,
                confidence=0.96,
                reason=f"Inbound payload includes {len(attachments or [])} file attachment(s) for processing.",
                metadata={"attachments_count": len(attachments or [])},
                suppress_reply=False,
            )

        # 8. Financial Query: Payment Status or Ledger Balance Inquiry
        if SenderDomainService.is_financial_balance_or_payment_query(body_text or ""):
            return EmailTriageResult(
                category=EmailTriageCategory.VENDOR_PAYMENT_INQUIRY,
                confidence=0.90,
                reason="Identified inquiry regarding payment schedule, bill status, or account statement.",
                metadata={"is_balance_query": True},
                suppress_reply=False,
            )

        # 9. General Conversational Inquiry
        return EmailTriageResult(
            category=EmailTriageCategory.GENERAL_CONVERSATION,
            confidence=0.85,
            reason="Standard correspondence or operational query.",
            metadata={},
            suppress_reply=False,
        )
