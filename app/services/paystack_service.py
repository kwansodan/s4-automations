"""Paystack Payment Gateway Integration Service.

Handles checkout session initialization, Mobile Money / Card payment collection,
transaction verification, and webhook event processing for subscriptions and booster packs.
"""

import hmac
import hashlib
import json
from datetime import datetime, timedelta, timezone
from typing import Dict, Any, Optional
import httpx

from sqlmodel import Session, select
from app.config import Settings
from app.models.db_models import (
    Organization,
    CustomerPaymentRecord,
    get_utc_now,
)
from app.utils.logging import get_logger

logger = get_logger("paystack_service")


class PaystackService:
    """Service providing Paystack API integrations for subscriptions and booster packs."""

    @classmethod
    def get_secret_key(cls) -> Optional[str]:
        cfg = Settings()
        return cfg.PAYSTACK_SECRET_KEY

    @classmethod
    def get_public_key(cls) -> Optional[str]:
        cfg = Settings()
        return cfg.PAYSTACK_PUBLIC_KEY

    @classmethod
    def is_configured(cls) -> bool:
        cfg = Settings()
        return bool(cfg.PAYSTACK_SECRET_KEY and cfg.PAYSTACK_SECRET_KEY.startswith(("sk_live_", "sk_test_")))

    @classmethod
    async def initialize_transaction(
        cls,
        email: str,
        amount_ghs: float,
        metadata: Dict[str, Any],
        callback_url: Optional[str] = None,
        currency: str = "GHS",
    ) -> Dict[str, Any]:
        """Initializes a Paystack transaction for checkout with Mobile Money or Card."""
        cfg = Settings()
        amount_pesewas = int(round(amount_ghs * 100))
        ref = metadata.get("reference") or f"S4-PAY-{datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S')}-{metadata.get('organization_id', 'org')[:6]}"

        if not cls.is_configured() or cfg.MOCK_MODE:
            logger.info(f"[Paystack MOCK] Initializing transaction for {email}, amount {currency} {amount_ghs:,.2f}, ref {ref}")
            mock_url = f"{cfg.APP_BASE_URL}/billing/mock-checkout?ref={ref}&amount={amount_ghs}&org={metadata.get('organization_id')}"
            return {
                "status": "success",
                "authorization_url": mock_url,
                "access_code": f"mock_code_{ref}",
                "reference": ref,
                "is_mock": True,
            }

        headers = {
            "Authorization": f"Bearer {cfg.PAYSTACK_SECRET_KEY}",
            "Content-Type": "application/json",
        }
        payload = {
            "email": email,
            "amount": amount_pesewas,
            "currency": currency.upper(),
            "reference": ref,
            "metadata": metadata,
            "channels": ["mobile_money", "card", "bank_transfer"],
        }
        if callback_url:
            payload["callback_url"] = callback_url

        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                resp = await client.post(
                    f"{cfg.PAYSTACK_BASE_URL}/transaction/initialize",
                    json=payload,
                    headers=headers,
                )
                res_data = resp.json()
                if resp.status_code == 200 and res_data.get("status"):
                    data = res_data.get("data") or {}
                    return {
                        "status": "success",
                        "authorization_url": data.get("authorization_url"),
                        "access_code": data.get("access_code"),
                        "reference": data.get("reference") or ref,
                        "is_mock": False,
                    }
                else:
                    err_msg = res_data.get("message") or f"HTTP {resp.status_code}"
                    logger.error(f"Paystack initialize error: {err_msg}")
                    return {"status": "error", "message": err_msg}
        except Exception as e:
            logger.error(f"Failed to call Paystack initialize endpoint: {e}")
            return {"status": "error", "message": str(e)}

    @classmethod
    async def verify_transaction(cls, reference: str) -> Dict[str, Any]:
        """Verifies a transaction status directly with Paystack API."""
        cfg = Settings()

        if reference.startswith("S4-MOCK-") or not cls.is_configured() or cfg.MOCK_MODE:
            logger.info(f"[Paystack MOCK] Verifying transaction {reference}")
            return {
                "status": True,
                "data": {
                    "reference": reference,
                    "status": "success",
                    "amount": 30000,
                    "currency": "GHS",
                    "channel": "mobile_money",
                    "paid_at": datetime.now(timezone.utc).isoformat(),
                    "customer": {"email": "mock-customer@company.com"},
                    "metadata": {"organization_id": "s4_advisory", "payment_type": "BOOSTER_PACK", "slips_count": 250},
                },
            }

        headers = {
            "Authorization": f"Bearer {cfg.PAYSTACK_SECRET_KEY}",
        }
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                resp = await client.get(
                    f"{cfg.PAYSTACK_BASE_URL}/transaction/verify/{reference}",
                    headers=headers,
                )
                return resp.json()
        except Exception as e:
            logger.error(f"Failed calling Paystack verify endpoint for {reference}: {e}")
            return {"status": False, "message": str(e)}

    @classmethod
    def verify_webhook_signature(cls, payload_bytes: bytes, signature: Optional[str]) -> bool:
        """Validates that incoming webhook was signed by Paystack secret key using HMAC-SHA512."""
        if not signature:
            return False
        secret = cls.get_secret_key() or ""
        if not secret:
            return False
        computed = hmac.new(secret.encode("utf-8"), payload_bytes, hashlib.sha512).hexdigest()
        return hmac.compare_digest(computed, signature)

    @classmethod
    def process_successful_charge(
        cls,
        db: Session,
        event_data: Dict[str, Any],
    ) -> Dict[str, Any]:
        """Processes a successful Paystack charge and updates Organization subscription or booster pack."""
        reference = event_data.get("reference") or f"REF-{int(datetime.now().timestamp())}"
        amount_pesewas = event_data.get("amount") or 0
        amount_ghs = round(float(amount_pesewas) / 100.0, 2)
        currency = (event_data.get("currency") or "GHS").upper()
        channel = str(event_data.get("channel") or "mobile_money").upper()
        if "MOBILE" in channel or "MOMO" in channel:
            payment_channel = "MTN_MOMO"
        elif "CARD" in channel:
            payment_channel = "CARD"
        else:
            payment_channel = "BANK_DEPOSIT"

        metadata = event_data.get("metadata") or {}
        org_id = metadata.get("organization_id")
        payment_type = (metadata.get("payment_type") or "SUBSCRIPTION").upper()

        if not org_id:
            logger.warning(f"Paystack charge {reference} received with no organization_id in metadata")
            return {"status": "error", "message": "Missing organization_id in metadata"}

        org = db.get(Organization, org_id)
        if not org:
            logger.error(f"Organization {org_id} not found when processing charge {reference}")
            return {"status": "error", "message": f"Organization {org_id} not found"}

        now = get_utc_now()
        period_str = now.strftime("%B %Y")

        # Create or update CustomerPaymentRecord
        existing_payment = db.exec(
            select(CustomerPaymentRecord).where(CustomerPaymentRecord.transaction_reference == reference)
        ).first()

        if existing_payment:
            payment_rec = existing_payment
            payment_rec.payment_status = "PAID"
            payment_rec.paid_at = now
        else:
            payment_rec = CustomerPaymentRecord(
                organization_id=org.id,
                invoice_number=f"S4-INV-{now.strftime('%Y%m')}-{org.id[:6].upper()}",
                amount=amount_ghs,
                currency=currency,
                period_covered=period_str,
                payment_status="PAID",
                payment_channel=payment_channel,
                payment_type=payment_type,
                transaction_reference=reference,
                paid_at=now,
                admin_notes=f"Automated Paystack charge verified via channel {payment_channel}",
            )
            db.add(payment_rec)

        applied_action = ""
        if payment_type == "BOOSTER_PACK":
            slips_count = int(metadata.get("slips_count") or 250)
            org.topup_document_balance = (org.topup_document_balance or 0) + slips_count
            org.topup_purchased_total = (org.topup_purchased_total or 0) + slips_count
            applied_action = f"Added {slips_count} rollover booster slips. New balance: {org.topup_document_balance}"
            logger.info(f"Booster pack applied for {org.id}: +{slips_count} slips")
        elif payment_type == "AGENT_SUBSCRIPTION":
            agent_slug = str(metadata.get("agent_template_id") or "f-ap").lower()
            client_slug = str(metadata.get("client_id") or org.id)
            from app.models.db_models import ClientOrganization, AccountingAgent
            from sqlalchemy.orm.attributes import flag_modified

            # Update client organization custom config with active agent subscription
            client = db.get(ClientOrganization, client_slug)
            if client:
                cfg_dict = dict(client.custom_config or {})
                cfg_dict[f"{agent_slug}_subscription"] = {
                    "status": "ACTIVE",
                    "paid_at": now.isoformat(),
                    "expires_at": (now + timedelta(days=30)).isoformat(),
                    "amount_ghs": amount_ghs,
                    "reference": reference,
                }
                client.custom_config = cfg_dict
                flag_modified(client, "custom_config")
                db.add(client)

            # Activate matching agent record if present
            agent_rec = db.exec(
                select(AccountingAgent).where(
                    AccountingAgent.client_id == client_slug,
                    AccountingAgent.template_id == agent_slug,
                )
            ).first()
            if agent_rec:
                agent_rec.is_active = True
                agent_rec.billing_cycle = "MONTHLY"
                agent_rec.billing_period_start = now
                agent_rec.billing_period_end = now + timedelta(days=30)
                agent_rec.deactivated_at = None
                agent_rec.monthly_rate_ghs = float(amount_ghs or 500.0)
                agent_rec.prorated_credit_ghs = 0.0
                agent_rec.updated_at = now
                db.add(agent_rec)

            applied_action = f"Activated {agent_slug.upper()} Agent monthly subscription (GHS {amount_ghs:.2f}) until {(now + timedelta(days=30)).strftime('%Y-%m-%d')}"
            logger.info(f"Agent subscription verified for {client_slug}: {agent_slug}")
        else:
            # Subscription renewal or upgrade
            target_tier = str(metadata.get("plan_tier") or org.plan_tier or "growth").lower()
            org.plan_tier = target_tier
            org.subscription_status = "ACTIVE"
            org.current_period_start = now
            org.current_period_end = now + timedelta(days=30)
            org.monthly_documents_processed = 0
            if target_tier == "starter":
                org.monthly_document_allowance = 200
            elif target_tier == "growth":
                org.monthly_document_allowance = 750
            elif target_tier == "scale":
                org.monthly_document_allowance = 2500
            applied_action = f"Activated {target_tier.upper()} plan until {org.current_period_end.strftime('%Y-%m-%d')}"
            logger.info(f"Subscription renewed for {org.id}: Tier {target_tier}")

        org.updated_at = now
        db.add(org)
        db.commit()
        db.refresh(org)

        # Notify via Telegram and Mailjet
        cls._dispatch_payment_receipt_notifications(org, payment_rec, applied_action)

        return {
            "status": "success",
            "organization_id": org.id,
            "reference": reference,
            "amount_ghs": amount_ghs,
            "payment_type": payment_type,
            "applied_action": applied_action,
        }

    @classmethod
    def _dispatch_payment_receipt_notifications(
        cls,
        org: Organization,
        payment: CustomerPaymentRecord,
        action_note: str,
    ):
        """Dispatches real-time payment notifications to Platform Admin via Telegram and Mailjet."""
        cfg = Settings()

        # 1. Dispatch Telegram Alert
        try:
            from app.services.telegram_service import TelegramService
            tg = TelegramService()
            msg = (
                f"<b>💰 Payment Verified & Received</b>\n\n"
                f"<b>Organization:</b> {org.name}\n"
                f"<b>Amount:</b> {payment.currency} {payment.amount:,.2f}\n"
                f"<b>Channel:</b> {payment.payment_channel}\n"
                f"<b>Reference:</b> <code>{payment.transaction_reference}</code>\n"
                f"<b>Invoice #:</b> <code>{payment.invoice_number}</code>\n"
                f"<b>Action:</b> {action_note}\n\n"
                f"<i>F-AP Agent accounting service live.</i>"
            )
            if cfg.TELEGRAM_BOT_TOKEN:
                import asyncio
                chat_id = "default"
                try:
                    loop = asyncio.get_running_loop()
                    loop.create_task(tg.send_message(chat_id=chat_id, text=msg))
                except RuntimeError:
                    asyncio.run(tg.send_message(chat_id=chat_id, text=msg))
        except Exception as e:
            logger.warning(f"Could not dispatch payment receipt telegram: {e}")

        # 2. Dispatch Mailjet Admin & Customer Receipt Email
        try:
            from app.services.mailjet_service import MailjetService
            import asyncio
            admin_email = cfg.NOTIFICATION_EMAIL or cfg.effective_root_admin_email
            subject = f"💰 Payment Received: {org.name} ({payment.currency} {payment.amount:,.2f})"
            html = f"""
            <div style="background-color: #f8fafc; padding: 32px 16px; font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif;">
              <div style="background: #ffffff; color: #0f172a; padding: 32px; border-radius: 16px; max-width: 580px; margin: 0 auto; border: 1px solid #e2e8f0; box-shadow: 0 4px 6px -1px rgba(0, 0, 0, 0.05);">
                <div style="display: inline-block; padding: 4px 12px; background: #ecfdf5; border: 1px solid #a7f3d0; border-radius: 9999px; color: #047857; font-size: 11px; font-weight: 700; text-transform: uppercase; letter-spacing: 0.05em; margin-bottom: 12px;">
                  💰 Verified Payment
                </div>
                <h2 style="color: #0f172a; font-size: 20px; font-weight: 700; margin: 0 0 10px 0;">
                  Customer Payment Verified
                </h2>
                <p style="font-size: 14px; color: #475569; margin: 0 0 16px 0;">
                  A successful payment has been verified via Paystack:
                </p>
                <table style="width: 100%; border-collapse: collapse; font-size: 13px; margin-bottom: 20px;">
                  <tr style="border-bottom: 1px solid #e2e8f0;"><td style="padding: 8px 0; color: #64748b;">Organization:</td><td style="padding: 8px 0; font-weight: 700; text-align: right;">{org.name}</td></tr>
                  <tr style="border-bottom: 1px solid #e2e8f0;"><td style="padding: 8px 0; color: #64748b;">Invoice #:</td><td style="padding: 8px 0; font-family: monospace; text-align: right;">{payment.invoice_number}</td></tr>
                  <tr style="border-bottom: 1px solid #e2e8f0;"><td style="padding: 8px 0; color: #64748b;">Amount:</td><td style="padding: 8px 0; font-weight: 700; color: #059669; text-align: right;">{payment.currency} {payment.amount:,.2f}</td></tr>
                  <tr style="border-bottom: 1px solid #e2e8f0;"><td style="padding: 8px 0; color: #64748b;">Channel:</td><td style="padding: 8px 0; text-align: right;">{payment.payment_channel}</td></tr>
                  <tr style="border-bottom: 1px solid #e2e8f0;"><td style="padding: 8px 0; color: #64748b;">Reference:</td><td style="padding: 8px 0; font-family: monospace; text-align: right;">{payment.transaction_reference}</td></tr>
                  <tr><td style="padding: 8px 0; color: #64748b;">Provisioned Action:</td><td style="padding: 8px 0; font-weight: 600; text-align: right;">{action_note}</td></tr>
                </table>
              </div>
            </div>
            """
            try:
                loop = asyncio.get_running_loop()
                loop.create_task(MailjetService.send_email(to_email=admin_email, subject=subject, html_content=html, recipient_name="S4 Finance"))
            except RuntimeError:
                asyncio.run(MailjetService.send_email(to_email=admin_email, subject=subject, html_content=html, recipient_name="S4 Finance"))
        except Exception as e:
            logger.warning(f"Could not dispatch payment receipt email: {e}")
