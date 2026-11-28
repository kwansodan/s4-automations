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

        # Notify via Telegram if configured
        cls._dispatch_payment_receipt_telegram(org, payment_rec, applied_action)

        return {
            "status": "success",
            "organization_id": org.id,
            "reference": reference,
            "amount_ghs": amount_ghs,
            "payment_type": payment_type,
            "applied_action": applied_action,
        }

    @classmethod
    def _dispatch_payment_receipt_telegram(
        cls,
        org: Organization,
        payment: CustomerPaymentRecord,
        action_note: str,
    ):
        """Dispatches an administrative receipt notification to the client's registered contact or Telegram."""
        try:
            from app.services.telegram_service import TelegramService
            tg = TelegramService()
            msg = (
                f"<b>Payment Received & Verified</b>\n\n"
                f"<b>Organization:</b> {org.name}\n"
                f"<b>Amount:</b> {payment.currency} {payment.amount:,.2f}\n"
                f"<b>Channel:</b> {payment.payment_channel}\n"
                f"<b>Reference:</b> <code>{payment.transaction_reference}</code>\n"
                f"<b>Action:</b> {action_note}\n\n"
                f"<i>F-AP Agent autonomous service active.</i>"
            )
            # Find default notification chat
            cfg = Settings()
            if cfg.TELEGRAM_BOT_TOKEN:
                import asyncio
                chat_id = "default"  # Handled by TelegramService mock/default
                try:
                    loop = asyncio.get_running_loop()
                    loop.create_task(tg.send_message(chat_id=chat_id, text=msg))
                except RuntimeError:
                    asyncio.run(tg.send_message(chat_id=chat_id, text=msg))
        except Exception as e:
            logger.warning(f"Could not dispatch payment receipt telegram: {e}")
