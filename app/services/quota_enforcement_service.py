"""Quota Enforcement and Document Metering Service.

Monitors monthly bill allowances, decrements rollover booster packs, tracks real-time usage,
and enforces soft/hard quota boundaries during F-AP bill ingestion.
"""

from datetime import datetime, timezone
from typing import Dict, Any, Tuple, Optional
from sqlmodel import Session, select

from app.models.db_models import (
    Organization,
    ClientOrganization,
    get_utc_now,
)
from app.utils.logging import get_logger

logger = get_logger("quota_enforcement_service")


class QuotaEnforcementService:
    """Service to track document usage, check quota availability, and alert on quota thresholds."""

    @classmethod
    def resolve_organization(cls, db: Session, client_or_org_id: str) -> Optional[Organization]:
        """Resolves the billing parent Organization given a client slug or organization ID."""
        org = db.get(Organization, client_or_org_id)
        if org:
            return org

        client = db.get(ClientOrganization, client_or_org_id)
        if client and client.organization_id:
            parent_org = db.get(Organization, client.organization_id)
            if parent_org:
                return parent_org

        # Fallback to the first available organization
        return db.exec(select(Organization)).first()

    @classmethod
    def get_quota_status(cls, db: Session, client_or_org_id: str) -> Dict[str, Any]:
        """Calculates current billing quota, processed document count, and remaining allowance."""
        org = cls.resolve_organization(db, client_or_org_id)
        if not org:
            return {
                "organization_id": "default",
                "plan_tier": "starter",
                "subscription_status": "ACTIVE",
                "monthly_allowance": 200,
                "monthly_processed": 0,
                "topup_balance": 0,
                "standard_remaining": 200,
                "total_remaining": 200,
                "usage_percentage": 0.0,
                "is_over_quota": False,
                "warning_needed": False,
                "renewal_date": None,
            }

        allowance = org.monthly_document_allowance or 200
        processed = org.monthly_documents_processed or 0
        topup = org.topup_document_balance or 0

        std_remaining = max(0, allowance - processed)
        total_remaining = std_remaining + topup
        usage_pct = round((processed / allowance * 100), 1) if allowance > 0 else 100.0

        is_over = total_remaining <= 0
        warning_needed = (usage_pct >= 80.0 and usage_pct < 100.0)

        renewal_str = org.current_period_end.strftime("%Y-%m-%d") if org.current_period_end else None

        return {
            "organization_id": org.id,
            "organization_name": org.name,
            "plan_tier": (org.plan_tier or "starter").lower(),
            "subscription_status": (org.subscription_status or "ACTIVE").upper(),
            "monthly_allowance": allowance,
            "monthly_processed": processed,
            "topup_balance": topup,
            "standard_remaining": std_remaining,
            "total_remaining": total_remaining,
            "usage_percentage": usage_pct,
            "is_over_quota": is_over,
            "warning_needed": warning_needed,
            "renewal_date": renewal_str,
            "overage_rate_per_doc": org.overage_rate_per_doc or 0.90,
        }

    @classmethod
    def check_ingestion_permitted(cls, db: Session, client_or_org_id: str) -> Tuple[bool, str]:
        """Verifies if an inbound bill can be accepted for processing based on subscription quota."""
        status = cls.get_quota_status(db, client_or_org_id)
        sub_status = status["subscription_status"]

        if sub_status in ("CANCELED", "SUSPENDED"):
            return False, f"Subscription is {sub_status}. Please renew your plan to resume bill processing."

        if status["is_over_quota"]:
            # Check for grace buffer (allow up to 5 bills or 5% buffer before hard stopping)
            allowance = status["monthly_allowance"]
            processed = status["monthly_processed"]
            emergency_buffer = max(5, int(allowance * 0.05))
            if (processed - allowance) < emergency_buffer:
                return True, "Emergency buffer active. Please purchase a booster pack soon."
            return False, "Monthly bill allowance and booster packs exhausted. Purchase a booster pack to continue."

        return True, "Quota verified."

    @classmethod
    def record_processed_bill(cls, db: Session, client_or_org_id: str, count: int = 1) -> Dict[str, Any]:
        """Increments processed bill count, decrements booster top-up if over standard allowance,
        and alerts controller when reaching threshold limits.
        """
        org = cls.resolve_organization(db, client_or_org_id)
        if not org:
            return {"status": "skipped", "message": "No organization found"}

        allowance = org.monthly_document_allowance or 200
        current_processed = org.monthly_documents_processed or 0
        topup = org.topup_document_balance or 0

        new_processed = current_processed + count
        org.monthly_documents_processed = new_processed

        # If beyond standard monthly allowance, consume from rollover booster pack
        if new_processed > allowance and topup > 0:
            excess = new_processed - allowance
            deduct = min(topup, count)
            org.topup_document_balance = max(0, topup - deduct)

        db.add(org)
        db.commit()
        db.refresh(org)

        # Evaluate threshold alerts
        usage_pct = (new_processed / allowance * 100) if allowance > 0 else 100.0
        remaining_total = max(0, allowance - new_processed) + (org.topup_document_balance or 0)

        if usage_pct >= 80.0 and usage_pct < 85.0:
            cls._send_quota_warning(org, int(usage_pct), remaining_total)
        elif new_processed == allowance and (org.topup_document_balance or 0) == 0:
            cls._send_quota_exhausted(org)

        return {
            "status": "success",
            "organization_id": org.id,
            "monthly_processed": org.monthly_documents_processed,
            "topup_balance": org.topup_document_balance,
            "remaining_total": remaining_total,
        }

    @classmethod
    def _send_quota_warning(cls, org: Organization, pct: int, remaining: int):
        try:
            from app.services.telegram_service import TelegramService
            tg = TelegramService()
            msg = (
                f"<b>Quota Alert: 80% Limit Reached</b>\n\n"
                f"<b>Organization:</b> {org.name}\n"
                f"<b>Usage:</b> {pct}% of included monthly bills used.\n"
                f"<b>Remaining:</b> {remaining} bills remaining.\n\n"
                f"<i>To prevent processing delays, top up with a rollover booster pack.</i>"
            )
            # Safe call
            import asyncio
            try:
                loop = asyncio.get_running_loop()
                loop.create_task(tg.send_message(chat_id="default", text=msg))
            except RuntimeError:
                pass
        except Exception as e:
            logger.warning(f"Could not send quota warning: {e}")

    @classmethod
    def _send_quota_exhausted(cls, org: Organization):
        try:
            from app.services.telegram_service import TelegramService
            tg = TelegramService()
            msg = (
                f"<b>Attention: Monthly Bill Quota Exhausted</b>\n\n"
                f"<b>Organization:</b> {org.name}\n"
                f"Your included monthly bill allowance has been reached.\n\n"
                f"<i>Add a 250-slip rollover booster pack via your client billing tab to continue automated 3-way matching without delay.</i>"
            )
            import asyncio
            try:
                loop = asyncio.get_running_loop()
                loop.create_task(tg.send_message(chat_id="default", text=msg))
            except RuntimeError:
                pass
        except Exception as e:
            logger.warning(f"Could not send quota exhausted alert: {e}")
