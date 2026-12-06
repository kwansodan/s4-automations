"""Mailjet Email Service (REST API v3.1 & SMTP) for S4 Automations."""

import smtplib
import httpx
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from typing import Dict, Any, Optional, List

from app.config import settings
from app.utils.logging import get_logger

logger = get_logger("mailjet_service")


class MailjetService:
    """Dispatches emails via Mailjet REST API v3.1 with SMTP fallback."""

    MAILJET_API_URL = "https://api.mailjet.com/v3.1/send"

    @classmethod
    def is_configured(cls) -> bool:
        """Checks if either Mailjet API keys or SMTP credentials are configured."""
        has_api_keys = bool(settings.MAILJET_API_KEY and settings.MAILJET_SECRET_KEY)
        has_smtp = bool(settings.SMTP_USER and settings.SMTP_PASSWORD)
        return has_api_keys or has_smtp

    @classmethod
    async def send_email(
        cls,
        to_email: str,
        subject: str,
        html_content: str,
        text_content: Optional[str] = None,
        recipient_name: Optional[str] = None,
        from_name: Optional[str] = None,
        reply_to_email: Optional[str] = None,
        reply_to_name: Optional[str] = None,
        in_reply_to: Optional[str] = None,
        references: Optional[str] = None,
    ) -> bool:
        """
        Sends an email using Mailjet REST API v3.1 (preferred) or SMTP fallback.
        Supports custom From display names, Reply-To addresses, and threading headers.
        """
        # 0. Mock mode handler
        if settings.MOCK_MODE:
            logger.info(f"[MOCK] Dispatched email with subject '{subject}' to {to_email} (Reply-To: {reply_to_email})")
            return True

        # 1. Try Mailjet REST API v3.1 if API keys are provided
        if settings.MAILJET_API_KEY and settings.MAILJET_SECRET_KEY and not settings.MOCK_MODE:
            try:
                from email.utils import parseaddr

                parsed_to_name, parsed_to_email = parseaddr(to_email or "")
                clean_to_email = (parsed_to_email or to_email or "").strip()
                clean_to_name = recipient_name or parsed_to_name or clean_to_email.split("@")[0]

                parsed_rt_name, parsed_rt_email = parseaddr(reply_to_email or "")
                clean_reply_to = (parsed_rt_email or reply_to_email or "").strip() if reply_to_email else None

                message_obj: Dict[str, Any] = {
                    "From": {
                        "Email": settings.MAILJET_FROM_EMAIL or settings.effective_root_admin_email,
                        "Name": from_name or settings.MAILJET_FROM_NAME or "S4 Automations Security",
                    },
                    "To": [
                        {
                            "Email": clean_to_email,
                            "Name": clean_to_name,
                        }
                    ],
                    "Subject": subject,
                    "TextPart": text_content or subject,
                    "HTMLPart": html_content,
                }

                if clean_reply_to:
                    message_obj["ReplyTo"] = {
                        "Email": clean_reply_to,
                        "Name": reply_to_name or parsed_rt_name or from_name or "Accounting Agent",
                    }

                headers_dict: Dict[str, str] = {}
                if in_reply_to:
                    headers_dict["In-Reply-To"] = in_reply_to
                if references:
                    headers_dict["References"] = references
                if headers_dict:
                    message_obj["Headers"] = headers_dict

                payload = {"Messages": [message_obj]}

                async with httpx.AsyncClient(timeout=10.0) as client:
                    response = await client.post(
                        cls.MAILJET_API_URL,
                        auth=(settings.MAILJET_API_KEY, settings.MAILJET_SECRET_KEY),
                        json=payload,
                    )
                    if response.status_code == 400 and "ReplyTo" in message_obj:
                        logger.warning(f"Mailjet v3.1 rejected ReplyTo '{clean_reply_to}' ({response.text[:250]}). Retrying without ReplyTo...")
                        retry_msg = dict(message_obj)
                        retry_msg.pop("ReplyTo", None)
                        response = await client.post(
                            cls.MAILJET_API_URL,
                            auth=(settings.MAILJET_API_KEY, settings.MAILJET_SECRET_KEY),
                            json={"Messages": [retry_msg]},
                        )

                if response.status_code in [200, 201]:
                    logger.info(f"Dispatched email to {clean_to_email} via Mailjet REST API v3.1 (Status: {response.status_code})")
                    return True
                else:
                    logger.warning(f"Mailjet REST API returned error status {response.status_code}: {response.text}. Attempting SMTP fallback...")
            except Exception as e:
                logger.error(f"Mailjet REST API error: {e}. Attempting SMTP fallback...")

        # 2. Fallback to Mailjet SMTP (in-v3.mailjet.com:587)
        smtp_user = settings.SMTP_USER or settings.MAILJET_API_KEY
        smtp_pass = settings.SMTP_PASSWORD or settings.MAILJET_SECRET_KEY
        smtp_host = settings.SMTP_HOST or "in-v3.mailjet.com"

        if smtp_user and smtp_pass and not settings.MOCK_MODE:
            try:
                msg = MIMEMultipart("alternative")
                msg["Subject"] = subject
                from_addr = settings.SMTP_FROM or settings.MAILJET_FROM_EMAIL or settings.effective_root_admin_email
                msg["From"] = f"{from_name} <{from_addr}>" if from_name else from_addr
                msg["To"] = to_email

                if reply_to_email:
                    msg["Reply-To"] = f"{reply_to_name} <{reply_to_email}>" if reply_to_name else reply_to_email
                if in_reply_to:
                    msg["In-Reply-To"] = in_reply_to
                if references:
                    msg["References"] = references

                if text_content:
                    msg.attach(MIMEText(text_content, "plain"))
                msg.attach(MIMEText(html_content, "html"))

                with smtplib.SMTP(smtp_host, settings.SMTP_PORT) as server:
                    server.starttls()
                    server.login(smtp_user, smtp_pass)
                    server.sendmail(from_addr, [to_email], msg.as_string())

                logger.info(f"Dispatched email to {to_email} via Mailjet SMTP ({smtp_host})")
                return True
            except Exception as e:
                logger.error(f"Mailjet SMTP delivery failed: {e}")
                return False

        logger.info(f"Mailjet credentials not configured in .env. Email with subject '{subject}' logged to server.")
        return False

    @classmethod
    async def send_login_otp(cls, to_email: str, otp_code: str) -> bool:
        """Sends branded passwordless login OTP email via Mailjet."""
        subject = f"⚡ Your S4 Automations Login Code: {otp_code}"
        
        html_content = f"""
        <!DOCTYPE html>
        <html>
        <head>
          <meta charset="utf-8">
          <meta name="viewport" content="width=device-width, initial-scale=1.0">
          <title>{subject}</title>
        </head>
        <body style="margin: 0; padding: 0; font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif; background-color: #f8fafc; color: #0f172a;">
          <table width="100%" border="0" cellspacing="0" cellpadding="0" style="background-color: #f8fafc; padding: 40px 10px;">
            <tr>
              <td align="center">
                <table width="100%" max-width="500px" style="max-width: 500px; background-color: #ffffff; border: 1px solid #e2e8f0; border-radius: 16px; padding: 36px; box-shadow: 0 4px 6px -1px rgba(0, 0, 0, 0.05);">
                  <tr>
                    <td align="left">
                      <div style="display: inline-block; padding: 6px 14px; background: #f0f9ff; border: 1px solid #bae6fd; border-radius: 9999px; color: #0284c7; font-size: 12px; font-weight: 600; margin-bottom: 20px;">
                        ⚡ S4 Automations Security
                      </div>
                      <h2 style="color: #0f172a; font-size: 22px; font-weight: 700; margin: 0 0 10px 0; letter-spacing: -0.02em;">
                        Verification Code
                      </h2>
                      <p style="color: #475569; font-size: 14px; line-height: 1.6; margin: 0 0 24px 0;">
                        Use this 6-digit one-time password (OTP) to securely access the S4 Multi-Client Accounting Suite:
                      </p>
                      
                      <div style="background-color: #f8fafc; border: 1px solid #cbd5e1; border-radius: 12px; padding: 22px; text-align: center; margin: 0 0 24px 0;">
                        <span style="font-family: 'JetBrains Mono', 'SF Mono', Menlo, monospace; font-size: 36px; font-weight: 800; letter-spacing: 10px; color: #0284c7;">
                          {otp_code}
                        </span>
                      </div>

                      <p style="color: #64748b; font-size: 12px; line-height: 1.5; margin: 0 0 16px 0;">
                        ⏳ <strong>Expires in 10 minutes.</strong> If you did not request this login code, please disregard this email.
                      </p>
                      <hr style="border: 0; border-top: 1px solid #e2e8f0; margin: 24px 0;" />
                      <p style="color: #94a3b8; font-size: 11px; margin: 0; text-align: center;">
                        Protected by S4 Multi-Client Accounting Automation • Service4GH
                      </p>
                    </td>
                  </tr>
                </table>
              </td>
            </tr>
          </table>
        </body>
        </html>
        """
        text_content = f"Your S4 Automations verification code is: {otp_code}. It expires in 10 minutes."
        return await cls.send_email(to_email, subject, html_content, text_content)

    MAILJET_PARSE_ROUTE_URL = "https://api.mailjet.com/v3/REST/parseroute"

    @classmethod
    def _lookup_mx_records(cls, domain: str) -> List[str]:
        """Looks up MX hostnames via dnspython, nslookup, or Google DNS-over-HTTPS fallback."""
        clean_domain = (domain or "").strip().lower()
        if not clean_domain:
            return []
        try:
            import dns.resolver  # type: ignore
            answers = dns.resolver.resolve(clean_domain, "MX", lifetime=3.0)
            hosts = [str(r.exchange).rstrip(".").lower() for r in answers if getattr(r, "exchange", None)]
            if hosts:
                return sorted(set(hosts))
        except Exception:
            pass

        try:
            import re
            import subprocess
            proc = subprocess.run(
                ["nslookup", "-type=mx", clean_domain],
                capture_output=True,
                text=True,
                timeout=4,
            )
            output = (proc.stdout or "") + "\n" + (proc.stderr or "")
            matches = re.findall(r"mail exchanger\s*=\s*([^\s\r\n]+)", output, flags=re.IGNORECASE)
            hosts = [m.rstrip(".").lower() for m in matches if m]
            if hosts:
                return sorted(set(hosts))
        except Exception:
            pass

        try:
            resp = httpx.get(
                "https://dns.google/resolve",
                params={"name": clean_domain, "type": "MX"},
                timeout=4.0,
            )
            if resp.status_code == 200:
                answers = (resp.json() or {}).get("Answer") or []
                hosts: List[str] = []
                for ans in answers:
                    if ans.get("type") == 15 and ans.get("data"):
                        parts = str(ans["data"]).strip().split()
                        host = parts[-1].rstrip(".").lower()
                        if host:
                            hosts.append(host)
                return sorted(set(hosts))
        except Exception as e:
            logger.debug(f"MX DoH lookup failed for {clean_domain}: {e}")
        return []

    @classmethod
    async def check_inbound_email_readiness(cls, domain: str, webhook_url: str) -> Dict[str, Any]:
        """Verifies DNS MX routing and inbound gateway readiness (Cloudflare Email Routing or Mailjet Parse)."""
        clean_domain = (domain or settings.AGENT_EMAIL_DOMAIN or "agents.service4gh.com").strip().lower()
        clean_webhook = (webhook_url or "").strip()
        provider = (settings.INBOUND_EMAIL_PROVIDER or "cloudflare").strip().lower()

        mx_records = cls._lookup_mx_records(clean_domain)
        if provider == "cloudflare":
            expected_mx = "route1.mx.cloudflare.net"
            mx_configured = any("mx.cloudflare.net" in mx for mx in mx_records)
            return {
                "provider": "cloudflare",
                "domain": clean_domain,
                "expected_mx": expected_mx,
                "mx_records": mx_records,
                "mx_configured": mx_configured,
                "parse_route_configured": True,
                "parse_route_url": clean_webhook,
                "parse_route_email": f"*@{clean_domain}",
                "parse_route_id": None,
                "all_parse_routes": [],
                "error": None if mx_configured else f"Waiting for Cloudflare Email Routing MX records (*.mx.cloudflare.net) on {clean_domain}.",
                "status": "READY" if mx_configured else "DNS_MX_MISSING",
                "mock_mode": bool(settings.MOCK_MODE),
            }

        mx_configured = any("mailjet.com" in mx or "sendgrid" in mx or "cloudflare" in mx for mx in mx_records)

        parse_route_configured = False
        parse_route_url: Optional[str] = None
        parse_route_email: Optional[str] = None
        parse_route_id: Optional[Any] = None
        parse_error: Optional[str] = None
        all_parse_routes: List[Dict[str, Any]] = []

        if settings.MOCK_MODE:
            return {
                "provider": "mailjet",
                "domain": clean_domain,
                "expected_mx": "parse.mailjet.com",
                "mx_records": mx_records,
                "mx_configured": mx_configured,
                "parse_route_configured": False,
                "parse_route_url": None,
                "parse_route_email": None,
                "parse_route_id": None,
                "all_parse_routes": [],
                "status": "READY" if mx_configured else "DNS_MX_MISSING",
                "mock_mode": True,
            }

        if settings.MAILJET_API_KEY and settings.MAILJET_SECRET_KEY:
            try:
                async with httpx.AsyncClient(timeout=10.0) as client:
                    resp = await client.get(
                        cls.MAILJET_PARSE_ROUTE_URL,
                        auth=(settings.MAILJET_API_KEY, settings.MAILJET_SECRET_KEY),
                    )
                if resp.status_code == 200:
                    data = resp.json() or {}
                    routes = data.get("Data") or []
                    all_parse_routes = [
                        {
                            "id": r.get("ID"),
                            "email": str(r.get("Email") or "").strip(),
                            "url": str(r.get("Url") or "").strip(),
                            "api_key": r.get("APIKey"),
                        }
                        for r in routes
                    ]
                    fallback_route: Optional[Dict[str, Any]] = None
                    for r in routes:
                        r_email = str(r.get("Email") or "").strip().lower()
                        r_url = str(r.get("Url") or "").strip()
                        if f"@{clean_domain}" in r_email:
                            parse_route_configured = True
                            parse_route_url = r_url
                            parse_route_email = r_email
                            parse_route_id = r.get("ID")
                            break
                        if clean_webhook and r_url == clean_webhook and fallback_route is None:
                            fallback_route = r
                    if not parse_route_configured and fallback_route is not None:
                        parse_route_url = str(fallback_route.get("Url") or "").strip()
                        parse_route_email = str(fallback_route.get("Email") or "").strip().lower()
                        parse_route_id = fallback_route.get("ID")
                        parse_error = (
                            f"Existing Mailjet route is bound to '{parse_route_email}' instead of '*@{clean_domain}'."
                        )
                else:
                    parse_error = f"Mailjet Parse API HTTP {resp.status_code}"
            except Exception as e:
                parse_error = str(e)
        else:
            parse_error = "MAILJET_API_KEY or MAILJET_SECRET_KEY not configured"

        overall_status = (
            "READY"
            if (mx_configured and parse_route_configured)
            else ("DNS_MX_MISSING" if not mx_configured else "PARSE_ROUTE_MISSING")
        )
        return {
            "domain": clean_domain,
            "expected_mx": "parse.mailjet.com",
            "mx_records": mx_records,
            "mx_configured": mx_configured,
            "parse_route_configured": parse_route_configured,
            "parse_route_url": parse_route_url,
            "parse_route_email": parse_route_email,
            "parse_route_id": parse_route_id,
            "all_parse_routes": all_parse_routes,
            "error": parse_error,
            "status": overall_status,
        }

    @classmethod
    async def send_email_diagnostic(cls, to_email: str) -> Dict[str, Any]:
        """Sends a diagnostic test email via Mailjet v3.1 and returns exact HTTP status and response."""
        from email.utils import parseaddr

        _, parsed_to = parseaddr(to_email or "")
        clean_to = (parsed_to or to_email or "").strip()
        from_email = settings.MAILJET_FROM_EMAIL or settings.effective_root_admin_email
        if settings.MOCK_MODE:
            return {"success": True, "mock_mode": True, "status_code": 200, "to_email": clean_to, "from_email": from_email, "response_text": "Mock dispatched"}
        if not (settings.MAILJET_API_KEY and settings.MAILJET_SECRET_KEY):
            return {"success": False, "status_code": None, "to_email": clean_to, "from_email": from_email, "response_text": "MAILJET_API_KEY or MAILJET_SECRET_KEY not configured"}

        payload = {
            "Messages": [
                {
                    "From": {"Email": from_email, "Name": settings.MAILJET_FROM_NAME or "S4 Automations"},
                    "To": [{"Email": clean_to, "Name": clean_to.split("@")[0]}],
                    "Subject": "S4 Automations Outbound Email Diagnostic",
                    "TextPart": "This is a live Mailjet v3.1 diagnostic email from S4 Automations.",
                    "HTMLPart": "<p>This is a live <strong>Mailjet v3.1</strong> diagnostic email from S4 Automations.</p>",
                }
            ]
        }
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.post(
                cls.MAILJET_API_URL,
                auth=(settings.MAILJET_API_KEY, settings.MAILJET_SECRET_KEY),
                json=payload,
            )
        return {
            "success": resp.status_code in (200, 201),
            "status_code": resp.status_code,
            "to_email": clean_to,
            "from_email": from_email,
            "response_text": resp.text[:400],
        }

    @classmethod
    async def ensure_parse_route(cls, domain: str, webhook_url: str) -> Dict[str, Any]:
        """Creates or updates a Mailjet Parse Route for *@<domain> pointing to webhook_url."""
        clean_domain = (domain or settings.AGENT_EMAIL_DOMAIN or "agents.service4gh.com").strip().lower()
        clean_webhook = (webhook_url or "").strip()
        if not clean_webhook:
            raise ValueError("webhook_url is required")

        if not (settings.MAILJET_API_KEY and settings.MAILJET_SECRET_KEY):
            raise ValueError("MAILJET_API_KEY and MAILJET_SECRET_KEY must be configured to provision Mailjet Parse Route.")

        readiness = await cls.check_inbound_email_readiness(clean_domain, clean_webhook)
        if readiness.get("parse_route_configured") and readiness.get("parse_route_url") == clean_webhook:
            readiness["provisioned"] = True
            return readiness

        auth = (settings.MAILJET_API_KEY, settings.MAILJET_SECRET_KEY)
        async with httpx.AsyncClient(timeout=10.0) as client:
            if readiness.get("parse_route_configured") and readiness.get("parse_route_id"):
                resp = await client.put(
                    f"{cls.MAILJET_PARSE_ROUTE_URL}/{readiness['parse_route_id']}",
                    auth=auth,
                    json={"Url": clean_webhook},
                )
            else:
                resp = await client.post(
                    cls.MAILJET_PARSE_ROUTE_URL,
                    auth=auth,
                    json={"Email": f"*@{clean_domain}", "Url": clean_webhook},
                )

        if resp.status_code not in (200, 201, 304):
            raise RuntimeError(f"Mailjet Parse Route API error ({resp.status_code}): {resp.text[:300]}")

        updated = await cls.check_inbound_email_readiness(clean_domain, clean_webhook)
        updated["provisioned"] = True
        return updated
