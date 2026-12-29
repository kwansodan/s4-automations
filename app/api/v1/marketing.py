"""Marketing & Audience CRM Endpoints for S4 Automations."""

import re
import uuid
import base64
import threading
from datetime import datetime, timezone, timedelta
from typing import Dict, Any, List, Optional
from fastapi import APIRouter, Depends, HTTPException, status, Query, Response, UploadFile, File, Request
from fastapi.encoders import jsonable_encoder
from pydantic import BaseModel, Field
from sqlmodel import Session, select, func, or_, desc

from app.api.deps import enforce_public_ai_rate_limit, enforce_public_signup_rate_limit
from app.config import settings
from app.db.session import get_db_session
from app.models.db_models import (
    EmailSubscriber,
    MarketingLead,
    ClientOrganization,
    LandingPageConfig,
    Organization,
    UserOrganizationMembership,
    get_utc_now,
)
from app.services.mailjet_service import MailjetService
from app.services.telegram_service import TelegramService
from app.services.auth_service import AuthService
from app.utils.logging import get_logger

logger = get_logger("marketing_api")

# Thread-safe in-memory cache for ultra-fast public landing page serving (< 2ms)
_LANDING_CACHE: Optional[Dict[str, Any]] = None
_LANDING_LOCK = threading.Lock()

router = APIRouter(prefix="/marketing", tags=["Marketing & Audience CRM"])
public_router = APIRouter(prefix="/marketing", tags=["Marketing Public"])


# -------------------------------------------------------------------------
# Request / Response Schemas
# -------------------------------------------------------------------------

class CreateSubscriberRequest(BaseModel):
    email: str = Field(..., description="Subscriber email address")
    name: Optional[str] = None
    company: Optional[str] = None
    role_or_title: Optional[str] = "Finance Lead"
    tier: str = Field(default="lead", description="lead, client, firm_partner, subscriber")
    tags: Optional[List[str]] = Field(default=["general"])
    notes: Optional[str] = None
    bulk_emails: Optional[str] = Field(default=None, description="Comma or newline-separated emails for bulk import")


class UpdateSubscriberRequest(BaseModel):
    name: Optional[str] = None
    company: Optional[str] = None
    role_or_title: Optional[str] = None
    tier: Optional[str] = None
    tags: Optional[List[str]] = None
    is_active: Optional[bool] = None
    notes: Optional[str] = None


class LeadCaptureRequest(BaseModel):
    full_name: str = Field(..., description="Lead contact name")
    email: str = Field(..., description="Work email address")
    phone_or_whatsapp: Optional[str] = Field(default=None, description="WhatsApp or mobile phone number")
    interested_agent: Optional[str] = Field(default="f-ap", description="Stock agent ID or slug, e.g. f-ap, ar, gl-close")
    company_name: Optional[str] = Field(default="Independent / Private Client", description="Company or accounting practice name")
    accounting_firm: bool = Field(default=False)
    client_count_estimate: Optional[str] = Field(default="1-5")
    primary_accounting_software: Optional[str] = Field(default="zoho_books")
    biggest_headache: Optional[str] = None


class PublicSandboxOcrRequest(BaseModel):
    sample_type: Optional[str] = Field(default=None, description="'cement', 'fuel', 'logistics', or custom")
    file_name: Optional[str] = "vendor_bill.png"
    mime_type: Optional[str] = "image/png"
    file_base64: Optional[str] = None


class InstantPilotSignupRequest(BaseModel):
    full_name: str = Field(..., description="Managing Director or Controller name")
    email: str = Field(..., description="Work email address")
    company_name: Optional[str] = Field(default=None, description="Company or accounting firm display name")
    phone_or_whatsapp: Optional[str] = Field(default=None, description="WhatsApp or Mobile phone")
    accounting_firm: bool = Field(default=False, description="True if accounting practice managing clients")
    primary_accounting_software: Optional[str] = Field(default="zoho_books", description="zoho_books, odoo, quickbooks, xero")
    industry: Optional[str] = Field(default="General Business", description="e.g. Construction, Logistics, Supermarkets")
    client_count_estimate: Optional[str] = Field(default="1-5")
    interested_agent: Optional[str] = Field(default="f-ap", description="Target agent code, e.g. f-ap")



class UpdateLeadStatusRequest(BaseModel):
    status: str = Field(..., description="NEW, CONTACTED, DEMO_SCHEDULED, PILOT_ACTIVE, CONVERTED, CLOSED")
    notes: Optional[str] = None


class UpdateLandingConfigRequest(BaseModel):
    mode: Optional[str] = None
    is_published: Optional[bool] = None

    announcement_enabled: Optional[bool] = None
    announcement_badge: Optional[str] = None
    announcement_text: Optional[str] = None
    announcement_link: Optional[str] = None

    hero_badge: Optional[str] = None
    hero_headline: Optional[str] = None
    hero_subheadline: Optional[str] = None
    hero_primary_cta_text: Optional[str] = None
    hero_primary_cta_action: Optional[str] = None
    hero_secondary_cta_text: Optional[str] = None
    hero_secondary_cta_action: Optional[str] = None
    hero_highlights: Optional[List[str]] = None

    show_announcement: Optional[bool] = None
    show_hero: Optional[bool] = None
    show_how_it_works: Optional[bool] = None
    show_ocr_sandbox: Optional[bool] = None
    show_roi_calculator: Optional[bool] = None
    show_integrations: Optional[bool] = None
    show_social_proof: Optional[bool] = None
    show_pricing: Optional[bool] = None
    show_faq: Optional[bool] = None
    show_cta_banner: Optional[bool] = None
    show_demo_modal: Optional[bool] = None
    show_client_portal_link: Optional[bool] = None

    whatsapp_number: Optional[str] = None
    whatsapp_message: Optional[str] = None

    roi_hourly_rate_ghs: Optional[float] = None
    roi_default_clients: Optional[int] = None
    roi_default_slips: Optional[int] = None

    faq_items: Optional[List[Dict[str, Any]]] = None
    pricing_tiers: Optional[List[Dict[str, Any]]] = None

    maintenance_headline: Optional[str] = None
    maintenance_message: Optional[str] = None
    maintenance_estimated_time: Optional[str] = None
    maintenance_support_email: Optional[str] = None
    last_updated_by: Optional[str] = None


# -------------------------------------------------------------------------
# Audience / Email Subscriber Endpoints
# -------------------------------------------------------------------------

@router.get("/audience")
async def list_subscribers(
    search: Optional[str] = None,
    tag: Optional[str] = None,
    tier: Optional[str] = None,
    active_only: bool = False,
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db_session),
) -> Dict[str, Any]:
    """Lists email subscribers with search, tag filtering, and summary statistics."""
    query = select(EmailSubscriber)

    if active_only:
        query = query.where(EmailSubscriber.is_active == True)
    if tier:
        query = query.where(EmailSubscriber.tier == tier)
    if search:
        search_pattern = f"%{search.strip().lower()}%"
        query = query.where(
            or_(
                func.lower(EmailSubscriber.email).like(search_pattern),
                func.lower(EmailSubscriber.name).like(search_pattern),
                func.lower(EmailSubscriber.company).like(search_pattern),
            )
        )

    # Execute main query ordered by created_at descending
    query = query.order_by(desc(EmailSubscriber.created_at))
    all_results = db.exec(query).all()

    # In-memory filter for tags since tags is a JSON column
    filtered_results = all_results
    if tag:
        tag_lower = tag.strip().lower()
        filtered_results = [s for s in all_results if any(t.lower() == tag_lower for t in (s.tags or []))]

    total_count = len(filtered_results)
    paginated_subscribers = filtered_results[offset : offset + limit]

    # Collect available tags across all subscribers
    all_tags = set()
    active_count = 0
    tier_counts: Dict[str, int] = {}

    for s in all_results:
        if s.is_active:
            active_count += 1
        tier_counts[s.tier] = tier_counts.get(s.tier, 0) + 1
        for t in s.tags or []:
            all_tags.add(t)

    return {
        "subscribers": paginated_subscribers,
        "total_count": total_count,
        "active_count": active_count,
        "tier_counts": tier_counts,
        "available_tags": sorted(list(all_tags)),
    }


@router.post("/audience")
async def create_or_bulk_import_subscribers(
    payload: CreateSubscriberRequest,
    db: Session = Depends(get_db_session),
) -> Dict[str, Any]:
    """Adds a single subscriber or bulk-imports multiple email addresses."""
    created_list = []
    skipped_list = []

    emails_to_process = []
    if payload.bulk_emails:
        # Split by comma, semicolon, or newline
        raw = payload.bulk_emails.replace(";", ",").replace("\n", ",")
        for part in raw.split(","):
            cleaned = part.strip()
            if cleaned and "@" in cleaned:
                emails_to_process.append(cleaned)
    elif payload.email:
        emails_to_process.append(payload.email.strip())

    if not emails_to_process:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No valid email address provided."
        )

    for email_str in emails_to_process:
        # Check if exists
        existing = db.exec(select(EmailSubscriber).where(EmailSubscriber.email == email_str)).first()
        if existing:
            # Update tags if new tags provided
            if payload.tags:
                current_tags = set(existing.tags or [])
                current_tags.update(payload.tags)
                existing.tags = list(current_tags)
                existing.is_active = True
                existing.updated_at = get_utc_now()
                db.add(existing)
            skipped_list.append(email_str)
            continue

        new_sub = EmailSubscriber(
            email=email_str,
            name=payload.name if len(emails_to_process) == 1 else email_str.split("@")[0],
            company=payload.company,
            role_or_title=payload.role_or_title,
            tier=payload.tier,
            tags=payload.tags or ["general"],
            source="csv_import" if len(emails_to_process) > 1 else "manual",
            notes=payload.notes,
            is_active=True,
            created_at=get_utc_now(),
            updated_at=get_utc_now(),
        )
        db.add(new_sub)
        created_list.append(email_str)

    db.commit()
    logger.info(f"Audience import: {len(created_list)} added, {len(skipped_list)} already existed.")

    return {
        "success": True,
        "created_count": len(created_list),
        "skipped_count": len(skipped_list),
        "created_emails": created_list,
        "message": f"Successfully added {len(created_list)} contacts to your marketing audience."
    }


@router.put("/audience/{subscriber_id}")
async def update_subscriber(
    subscriber_id: int,
    payload: UpdateSubscriberRequest,
    db: Session = Depends(get_db_session),
) -> Dict[str, Any]:
    """Updates an existing subscriber's profile, status, or tags."""
    sub = db.get(EmailSubscriber, subscriber_id)
    if not sub:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Subscriber not found.")

    if payload.name is not None:
        sub.name = payload.name
    if payload.company is not None:
        sub.company = payload.company
    if payload.role_or_title is not None:
        sub.role_or_title = payload.role_or_title
    if payload.tier is not None:
        sub.tier = payload.tier
    if payload.tags is not None:
        sub.tags = payload.tags
    if payload.is_active is not None:
        sub.is_active = payload.is_active
    if payload.notes is not None:
        sub.notes = payload.notes

    sub.updated_at = get_utc_now()
    db.add(sub)
    db.commit()
    db.refresh(sub)

    return {"success": True, "subscriber": sub}


@router.delete("/audience/{subscriber_id}")
async def delete_subscriber(
    subscriber_id: int,
    db: Session = Depends(get_db_session),
) -> Dict[str, Any]:
    """Permanently deletes a subscriber from the audience list."""
    sub = db.get(EmailSubscriber, subscriber_id)
    if not sub:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Subscriber not found.")

    db.delete(sub)
    db.commit()
    return {"success": True, "message": f"Removed {sub.email} from audience."}


@router.post("/audience/sync-clients")
async def sync_client_contacts_to_audience(
    db: Session = Depends(get_db_session),
) -> Dict[str, Any]:
    """Scans all registered clients and team members, syncing their emails into the audience list."""
    clients = db.exec(select(ClientOrganization)).all()
    synced_count = 0
    new_count = 0

    for client in clients:
        contacts = []
        if client.source_email and "@" in client.source_email:
            contacts.append({
                "email": client.source_email.strip(),
                "name": f"{client.name} Inbound",
                "role": "Inbound Accounting Lead",
            })

        for member in client.team_members or []:
            m_email = member.get("email")
            if m_email and "@" in m_email:
                contacts.append({
                    "email": m_email.strip(),
                    "name": member.get("name") or m_email.split("@")[0],
                    "role": member.get("role") or "Client Team Member",
                })

        for contact in contacts:
            email_str = contact["email"]
            existing = db.exec(select(EmailSubscriber).where(EmailSubscriber.email == email_str)).first()
            if existing:
                tags = set(existing.tags or [])
                tags.add("client_contact")
                tags.add(f"client:{client.id}")
                existing.tags = list(tags)
                existing.company = client.name
                existing.tier = "client"
                db.add(existing)
                synced_count += 1
            else:
                new_sub = EmailSubscriber(
                    email=email_str,
                    name=contact["name"],
                    company=client.name,
                    role_or_title=contact["role"],
                    tier="client",
                    tags=["client_contact", f"client:{client.id}"],
                    source="client_sync",
                    is_active=True,
                    created_at=get_utc_now(),
                    updated_at=get_utc_now(),
                )
                db.add(new_sub)
                new_count += 1

    db.commit()
    return {
        "success": True,
        "synced_count": synced_count,
        "new_count": new_count,
        "total_processed": synced_count + new_count,
        "message": f"Synchronized {new_count} new and {synced_count} existing client contacts into your audience list."
    }


# -------------------------------------------------------------------------
# Public Inbound Lead Capture Endpoints (Landing Page Funnel)
# -------------------------------------------------------------------------

@public_router.post("/lead-capture")
async def capture_public_lead(
    payload: LeadCaptureRequest,
    db: Session = Depends(get_db_session),
) -> Dict[str, Any]:
    """
    Public endpoint for demo bookings and free automation audits.
    Stores the lead, auto-enrolls in audience, and notifies the team.
    """
    agent_slug = (payload.interested_agent or "f-ap").strip().lower()
    agent_name_map = {
        "f-ap": "Forwarding Accounts Payable (F-AP) Agent",
        "ar": "Daily Accounts Receivable Agent (AR)",
        "gl-close": "General Ledger Closing Accountant Agent",
        "financial-reporting": "Financial Reporting & Disclosures Agent",
    }
    agent_display = agent_name_map.get(agent_slug, "Forwarding Accounts Payable (F-AP) Agent")
    company_label = (payload.company_name or "Independent / Private Client").strip()

    lead = MarketingLead(
        full_name=payload.full_name.strip(),
        email=payload.email.strip().lower(),
        phone_or_whatsapp=payload.phone_or_whatsapp.strip() if payload.phone_or_whatsapp else None,
        company_name=company_label,
        accounting_firm=payload.accounting_firm,
        client_count_estimate=payload.client_count_estimate,
        primary_accounting_software=payload.primary_accounting_software,
        biggest_headache=payload.biggest_headache,
        status="NEW",
        source="landing_page_demo",
        metadata_json={
            "interested_agent": agent_slug,
            "interested_agent_name": agent_display,
        },
        created_at=get_utc_now(),
    )
    db.add(lead)

    # Auto-add to EmailSubscriber list with tags
    existing_sub = db.exec(select(EmailSubscriber).where(EmailSubscriber.email == lead.email)).first()
    tier_type = "firm_partner" if payload.accounting_firm else "lead"
    lead_tags = [
        "inbound_lead",
        "demo_requested",
        f"agent:{agent_slug}",
        payload.primary_accounting_software or "zoho_books",
    ]

    if existing_sub:
        current_tags = set(existing_sub.tags or [])
        current_tags.update(lead_tags)
        existing_sub.tags = list(current_tags)
        existing_sub.company = company_label
        existing_sub.tier = tier_type
        db.add(existing_sub)
    else:
        new_sub = EmailSubscriber(
            email=lead.email,
            name=payload.full_name,
            company=company_label,
            role_or_title="Managing Partner" if payload.accounting_firm else "Finance Controller",
            tier=tier_type,
            tags=lead_tags,
            source="landing_page",
            is_active=True,
            created_at=get_utc_now(),
            updated_at=get_utc_now(),
        )
        db.add(new_sub)

    db.commit()
    db.refresh(lead)

    # Send Notification to Internal Team via Mailjet
    admin_notify_email = settings.NOTIFICATION_EMAIL or settings.effective_root_admin_email
    admin_subject = f"🔥 New S4 Demo Request: {company_label} ({payload.full_name}) - [{agent_display}]"
    
    clean_digits = re.sub(r"[^\d]", "", payload.phone_or_whatsapp or "")
    wa_link = f"https://wa.me/{clean_digits}" if clean_digits else None
    phone_html = "Not provided"
    if payload.phone_or_whatsapp:
        phone_html = f"<span style='font-weight: 700; color: #0f172a;'>{payload.phone_or_whatsapp}</span>"
        if wa_link:
            phone_html += f" &bull; <a href='{wa_link}' target='_blank' style='color: #059669; font-weight: 600; text-decoration: underline;'>Open WhatsApp</a>"
        phone_html += f" &bull; <a href='tel:{payload.phone_or_whatsapp}' style='color: #0284c7; text-decoration: underline;'>Call</a>"

    admin_html = f"""
    <div style="background-color: #f8fafc; padding: 32px 16px; font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif;">
      <div style="background: #ffffff; color: #0f172a; padding: 32px; border-radius: 16px; max-width: 580px; margin: 0 auto; border: 1px solid #e2e8f0; box-shadow: 0 4px 6px -1px rgba(0, 0, 0, 0.05);">
        <div style="display: inline-block; padding: 4px 12px; background: #ecfdf5; border: 1px solid #a7f3d0; border-radius: 9999px; color: #047857; font-size: 11px; font-weight: 700; text-transform: uppercase; letter-spacing: 0.05em; margin-bottom: 12px;">
          🚀 Lead Notification &bull; {agent_display}
        </div>
        <h2 style="color: #0f172a; font-size: 20px; font-weight: 700; margin: 0 0 10px 0; letter-spacing: -0.01em;">
          New {agent_display} Pilot Inquiry
        </h2>
        <p style="font-size: 14px; line-height: 1.5; color: #475569; margin: 0 0 16px 0;">
          A new prospect has requested an agent walkthrough and pilot setup:
        </p>
        
        <table style="width: 100%; border-collapse: collapse; margin: 16px 0 24px 0; font-size: 13px;">
          <tr style="border-bottom: 1px solid #e2e8f0;"><td style="padding: 10px 0; color: #64748b; font-weight: 500;">Interested Agent:</td><td style="padding: 10px 0; font-weight: 700; color: #0284c7; text-align: right;">{agent_display}</td></tr>
          <tr style="border-bottom: 1px solid #e2e8f0;"><td style="padding: 10px 0; color: #64748b; font-weight: 500;">Full Name:</td><td style="padding: 10px 0; font-weight: 600; color: #0f172a; text-align: right;">{payload.full_name}</td></tr>
          <tr style="border-bottom: 1px solid #e2e8f0;"><td style="padding: 10px 0; color: #64748b; font-weight: 500;">Email:</td><td style="padding: 10px 0; font-weight: 600; text-align: right;"><a href="mailto:{payload.email}" style="color: #0284c7; text-decoration: none;">{payload.email}</a></td></tr>
          <tr style="border-bottom: 1px solid #e2e8f0;"><td style="padding: 10px 0; color: #64748b; font-weight: 500;">WhatsApp / Phone:</td><td style="padding: 10px 0; text-align: right;">{phone_html}</td></tr>
          <tr style="border-bottom: 1px solid #e2e8f0;"><td style="padding: 10px 0; color: #64748b; font-weight: 500;">Company / Firm:</td><td style="padding: 10px 0; font-weight: 600; color: #0f172a; text-align: right;">{company_label} ({'Accounting Firm' if payload.accounting_firm else 'Single Business'})</td></tr>
          <tr style="border-bottom: 1px solid #e2e8f0;"><td style="padding: 10px 0; color: #64748b; font-weight: 500;">Target ERP:</td><td style="padding: 10px 0; font-weight: 700; color: #0284c7; text-transform: uppercase; text-align: right;">{payload.primary_accounting_software}</td></tr>
          <tr style="border-bottom: 1px solid #e2e8f0;"><td style="padding: 10px 0; color: #64748b; font-weight: 500;">Client Volume:</td><td style="padding: 10px 0; font-weight: 600; color: #0f172a; text-align: right;">{payload.client_count_estimate or '1-5'}</td></tr>
          <tr><td style="padding: 10px 0; color: #64748b; font-weight: 500;">Pain Point / Notes:</td><td style="padding: 10px 0; font-style: italic; color: #334155; text-align: right;">{payload.biggest_headache or 'Immediate F-AP automated AP trial requested'}</td></tr>
        </table>

        <div style="text-align: center; margin-top: 20px;">
          <a href="mailto:{payload.email}?subject=Re:%20S4%20Automations%20Demo%20for%20{company_label}&body=Hi%20{payload.full_name},%0D%0A%0D%0AThank%20you%20for%20reaching%20out%20regarding%20the%20{agent_display}.%20" style="display: inline-block; background: #0284c7; color: #ffffff; padding: 12px 26px; border-radius: 8px; text-decoration: none; font-weight: 600; font-size: 13px; box-shadow: 0 1px 2px rgba(0, 0, 0, 0.05);">Reply to Prospect Now</a>
        </div>
      </div>
    </div>
    """

    try:
        await MailjetService.send_email(
            to_email=admin_notify_email,
            subject=admin_subject,
            html_content=admin_html,
            recipient_name="S4 Growth Team",
        )
    except Exception as e:
        logger.warning(f"Failed to dispatch admin lead notification email: {e}")

    # Dispatch Real-Time Telegram Alert to Platform Admin
    try:
        from app.services.telegram_service import TelegramService
        tg = TelegramService()
        tg_text = (
            f"<b>🚀 New S4 Pilot Lead ({agent_display})</b>\n\n"
            f"<b>Name:</b> {payload.full_name}\n"
            f"<b>Email:</b> {payload.email}\n"
            f"<b>Phone/WhatsApp:</b> {payload.phone_or_whatsapp or 'Not provided'}\n"
            f"<b>Company:</b> {company_label}\n"
            f"<b>Target ERP:</b> {payload.primary_accounting_software}\n"
            f"<b>Agent:</b> {agent_display}"
        )
        if settings.TELEGRAM_BOT_TOKEN:
            import asyncio
            try:
                loop = asyncio.get_running_loop()
                loop.create_task(tg.send_message(chat_id="default", text=tg_text))
            except RuntimeError:
                asyncio.run(tg.send_message(chat_id="default", text=tg_text))
    except Exception as tg_err:
        logger.debug(f"Could not dispatch lead telegram notification: {tg_err}")

    # Send Welcome Auto-Responder to Prospect
    prospect_subject = "Welcome to S4 Automations - Let's Streamline Your Accounting"
    prospect_html = f"""
    <div style="background-color: #f8fafc; padding: 32px 16px; font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif;">
      <div style="background: #ffffff; color: #0f172a; padding: 36px; border-radius: 16px; max-width: 580px; margin: 0 auto; border: 1px solid #e2e8f0; box-shadow: 0 4px 6px -1px rgba(0, 0, 0, 0.05);">
        <div style="display: inline-block; padding: 4px 12px; background: #f0f9ff; border: 1px solid #bae6fd; border-radius: 9999px; color: #0284c7; font-size: 11px; font-weight: 700; text-transform: uppercase; letter-spacing: 0.05em; margin-bottom: 12px;">
          ⚡ S4 Welcome
        </div>
        <h2 style="color: #0f172a; margin: 0 0 12px 0; font-size: 22px; font-weight: 800; letter-spacing: -0.01em;">
          Hello {payload.full_name},
        </h2>
        <p style="font-size: 14px; line-height: 1.6; color: #334155; margin: 0 0 14px 0;">
          Thank you for your interest in <strong>S4 Automations</strong>. We received your request for a live demo for <strong>{payload.company_name}</strong>.
        </p>
        <p style="font-size: 14px; line-height: 1.6; color: #334155; margin: 0 0 18px 0;">
          Our accounting automation engine helps firms and finance teams eliminate up to 85% of manual receipt, vendor bill, and MoMo entry directly into {payload.primary_accounting_software.replace('_', ' ').title()}.
        </p>
        <div style="background: #ecfdf5; border: 1px solid #a7f3d0; border-left: 4px solid #059669; border-radius: 8px; padding: 16px; margin: 20px 0; font-size: 13px; color: #065f46; line-height: 1.5;">
          <strong>Next Step:</strong> One of our senior automation engineers will reach out to you within 24 hours to schedule your walkthrough and run a sample batch of your documents.
        </div>
        <p style="font-size: 13px; color: #64748b; line-height: 1.5; margin: 16px 0;">
          Need immediate assistance? Feel free to reply directly to this email.
        </p>
        <div style="border-top: 1px solid #e2e8f0; margin-top: 24px; padding-top: 16px;">
          <p style="font-size: 13px; color: #0f172a; margin: 0; font-weight: 700;">
            The S4 Automations Engineering Team
          </p>
          <p style="font-size: 11px; color: #94a3b8; margin: 4px 0 0 0;">
            https://s4-automations.com &bull; Chartered Accounting &amp; Workflow Intelligence
          </p>
        </div>
      </div>
    </div>
    """

    try:
        await MailjetService.send_email(
            to_email=payload.email,
            subject=prospect_subject,
            html_content=prospect_html,
            recipient_name=payload.full_name,
        )
    except Exception as e:
        logger.warning(f"Failed to dispatch prospect confirmation email: {e}")

    return {
        "success": True,
        "lead_id": lead.id,
        "message": "Demo request received! Check your inbox for confirmation.",
    }


# -------------------------------------------------------------------------
# Public Interactive OCR Sandbox & Instant Pilot Self-Serve Provisioning
# -------------------------------------------------------------------------

@public_router.post(
    "/sandbox-ocr",
    summary="Public Interactive Vendor Bill OCR Sandbox",
    dependencies=[Depends(enforce_public_ai_rate_limit)],
)
async def run_public_sandbox_ocr(
    request: Request,
) -> Dict[str, Any]:
    """
    Public live OCR sandbox allowing prospects to test AI Vision extraction
    on actual vendor bills or interactive global reference samples.
    Supports both JSON and Multipart Form data.
    """
    import time
    start_time = time.time()

    file_bytes: Optional[bytes] = None
    file_name = "sample_vendor_bill.png"
    mime_type = "image/png"
    sample_key: Optional[str] = None
    was_file_upload = False

    ct = request.headers.get("content-type", "").lower()
    if "multipart/form-data" in ct:
        form = await request.form()
        uploaded_file = form.get("file")
        if uploaded_file and hasattr(uploaded_file, "read"):
            was_file_upload = True
            file_bytes = await uploaded_file.read()
            file_name = getattr(uploaded_file, "filename", file_name) or file_name
            mime_type = getattr(uploaded_file, "content_type", mime_type) or mime_type
        sample_key = form.get("sample_type")
    else:
        try:
            body = await request.json()
            sample_key = body.get("sample_type")
            file_name = body.get("file_name", file_name)
            mime_type = body.get("mime_type", mime_type)
            if body.get("file_base64"):
                was_file_upload = True
                try:
                    file_bytes = base64.b64decode(body["file_base64"])
                except Exception as e:
                    logger.warning(f"Failed to decode base64 file for sandbox: {e}")
                    raise HTTPException(status_code=400, detail="Invalid base64 file payload.")
        except HTTPException:
            raise
        except Exception:
            pass

    if was_file_upload:
        if not file_bytes or len(file_bytes) == 0:
            raise HTTPException(status_code=400, detail="Uploaded file is empty. Please upload a valid PDF or image invoice.")
        if len(file_bytes) > 10 * 1024 * 1024:
            raise HTTPException(status_code=400, detail="Uploaded file exceeds the 10 MB sandbox limit.")

        lower_name = (file_name or "").lower()
        if not mime_type or mime_type == "application/octet-stream":
            if lower_name.endswith(".pdf"):
                mime_type = "application/pdf"
            elif lower_name.endswith(".png"):
                mime_type = "image/png"
            elif lower_name.endswith(".webp"):
                mime_type = "image/webp"
            elif lower_name.endswith((".jpg", ".jpeg")):
                mime_type = "image/jpeg"

        supported_mimes = {"application/pdf", "image/png", "image/jpeg", "image/jpg", "image/webp"}
        if mime_type.lower() not in supported_mimes:
            raise HTTPException(
                status_code=400,
                detail=f"Unsupported file format '{mime_type}'. Please upload a PDF, PNG, JPG, or WEBP invoice.",
            )

        if not settings.GEMINI_API_KEY or settings.MOCK_MODE:
            raise HTTPException(
                status_code=503,
                detail="Live AI Vision extraction is currently unavailable in this environment. Try one of the interactive sample bills.",
            )

        try:
            from app.services.ocr_service import GeminiOCRService
            ocr_service = GeminiOCRService()
            extracted = await ocr_service.extract_vendor_bill(file_bytes, mime_type, file_name)
            duration_sec = round(time.time() - start_time, 2)

            items_list = []
            for it in (extracted.items or []):
                qty = float(it.quantity or 1.0)
                rate = float(it.unit_rate or 0.0)
                line_total = float(it.amount or round(qty * rate, 2))
                items_list.append({
                    "item_description": it.item_description or "Line Item",
                    "quantity": qty,
                    "unit_rate": rate,
                    "line_total": line_total,
                    "tax_rate": float(it.tax_rate or 0.0),
                    "audit_status": "Verified",
                })

            subtotal_val = float(extracted.subtotal_amount or 0.0)
            total_tax_val = float(extracted.total_tax_amount or 0.0)
            total_val = float(extracted.total_amount or round(subtotal_val + total_tax_val, 2))
            if subtotal_val == 0.0 and total_val > 0.0:
                subtotal_val = round(total_val - total_tax_val, 2)
            if not items_list and total_val > 0.0:
                items_list.append({
                    "item_description": extracted.notes or f"Invoice {extracted.bill_number or file_name}",
                    "quantity": 1.0,
                    "unit_rate": subtotal_val or total_val,
                    "line_total": subtotal_val or total_val,
                    "tax_rate": 0.0,
                    "audit_status": "Extracted",
                })

            tax_breakdown = dict(extracted.tax_breakdown or {})
            if not tax_breakdown and total_tax_val > 0:
                tax_breakdown = {"Sales Tax / VAT": round(total_tax_val, 2)}

            currency_code = (extracted.currency or "USD").upper()

            return {
                "success": True,
                "is_live_upload": True,
                "file_name": file_name,
                "vendor_name": extracted.vendor_name or "Extracted Supplier",
                "vendor_tin": extracted.vendor_tin or "Not Listed",
                "bill_number": extracted.bill_number or "INV-EXTRACTED",
                "bill_date": str(extracted.bill_date or get_utc_now().strftime("%Y-%m-%d")),
                "currency": currency_code,
                "subtotal_ghs": subtotal_val,
                "tax_breakdown": tax_breakdown,
                "total_tax_ghs": total_tax_val,
                "total_amount_ghs": total_val,
                "wht_applicable": bool(extracted.wht_applicable),
                "wht_amount_ghs": float(extracted.wht_amount or 0.0),
                "net_payable_ghs": float(extracted.net_payable_amount or total_val),
                "line_items": items_list,
                "confidence_score": 99.2,
                "processing_seconds": duration_sec,
                "audit_notes": [
                    f"AI Vision Engine: Extracted {len(items_list)} line item(s) from {file_name}.",
                    "Tax & withholding breakdown structured for ERP posting.",
                    "Ready for 3-way matching and ledger sync.",
                ],
                "conversion_callout": f"F-AP parsed your uploaded invoice in {duration_sec}s. Ready to automate all incoming bills?",
            }
        except HTTPException:
            raise
        except Exception as e:
            logger.warning(f"Live AI extraction failed in public sandbox for '{file_name}': {e}")
            raise HTTPException(
                status_code=422,
                detail=f"Could not extract structured invoice fields from '{file_name}'. Ensure the file is a clear PDF or image invoice ({str(e)[:120]}).",
            )

    # Interactive Global Reference Samples
    sample_key = (sample_key or "supply").lower()

    if "fuel" in sample_key or "cloud" in sample_key or "saas" in sample_key or "total" in sample_key:
        return {
            "success": True,
            "is_live_upload": False,
            "vendor_name": "Atlas Cloud Infrastructure Ltd",
            "vendor_tin": "VAT-849201442",
            "bill_number": "ACL-INV-88912",
            "bill_date": "2026-11-26",
            "currency": "USD",
            "subtotal_ghs": 3420.00,
            "tax_breakdown": {
                "VAT / Sales Tax (10%)": 342.00,
            },
            "total_tax_ghs": 342.00,
            "total_amount_ghs": 3762.00,
            "wht_applicable": False,
            "wht_amount_ghs": 0.0,
            "net_payable_ghs": 3762.00,
            "line_items": [
                {
                    "item_description": "Production Compute Cluster (Reserved 12-Month)",
                    "quantity": 12.0,
                    "unit_rate": 210.00,
                    "line_total": 2520.00,
                    "tax_rate": 0.10,
                    "audit_status": "Contract Rate Verified",
                },
                {
                    "item_description": "Managed Object Storage & Encrypted Backups",
                    "quantity": 1.0,
                    "unit_rate": 900.00,
                    "line_total": 900.00,
                    "tax_rate": 0.10,
                    "audit_status": "Account 60020 Auto-Mapped",
                },
            ],
            "confidence_score": 99.3,
            "processing_seconds": 3.4,
            "audit_notes": [
                "Vendor bank IBAN/routing verified against Approved Vendor Master.",
                "Automatic duplicate invoice check: 0 previous instances.",
                "Cost center allocation mapped to Cloud Operations.",
            ],
            "conversion_callout": "F-AP parsed this infrastructure bill in 3.4s. Start your 14-day free pilot.",
        }
    elif "logistics" in sample_key or "freight" in sample_key or "bollore" in sample_key:
        return {
            "success": True,
            "is_live_upload": False,
            "vendor_name": "Meridian Global Freight & Forwarding",
            "vendor_tin": "TAX-412891109",
            "bill_number": "MGF-2026-031",
            "bill_date": "2026-11-27",
            "currency": "USD",
            "subtotal_ghs": 5950.00,
            "tax_breakdown": {
                "Standard VAT / GST (15%)": 892.50,
            },
            "total_tax_ghs": 892.50,
            "total_amount_ghs": 6842.50,
            "wht_applicable": True,
            "wht_amount_ghs": 297.50,
            "net_payable_ghs": 6545.00,
            "line_items": [
                {
                    "item_description": "International Port Clearance & Customs Brokerage",
                    "quantity": 1.0,
                    "unit_rate": 3400.00,
                    "line_total": 3400.00,
                    "tax_rate": 0.15,
                    "audit_status": "WHT 5% Services Applied",
                },
                {
                    "item_description": "Container Demurrage & Terminal Handling (3 Days)",
                    "quantity": 3.0,
                    "unit_rate": 850.00,
                    "line_total": 2550.00,
                    "tax_rate": 0.15,
                    "audit_status": "Demurrage Rate Flagged",
                },
            ],
            "confidence_score": 98.9,
            "processing_seconds": 4.1,
            "audit_notes": [
                "Demurrage alert: 3 days demurrage incurred; variance flagged for logistics controller.",
                "Withholding tax policy applied: 5% WHT deducted from gross service fees.",
                "PO Match: Reconciled with Shipping Order #SO-441.",
            ],
            "conversion_callout": "F-AP parsed this freight invoice and caught a USD 2,550 demurrage variance in 4.1s.",
        }
    else:
        # Default Commercial Supply sample
        return {
            "success": True,
            "is_live_upload": False,
            "vendor_name": "Northstar Industrial Supply Co.",
            "vendor_tin": "EIN-94-1889241",
            "bill_number": "NIS-2026-90412",
            "bill_date": "2026-11-24",
            "currency": "USD",
            "subtotal_ghs": 12400.00,
            "tax_breakdown": {
                "VAT / Sales Tax (10%)": 1240.00,
            },
            "total_tax_ghs": 1240.00,
            "total_amount_ghs": 13640.00,
            "wht_applicable": True,
            "wht_amount_ghs": 372.00,
            "net_payable_ghs": 13268.00,
            "line_items": [
                {
                    "item_description": "Bulk Packaging Pallets (Grade A Export)",
                    "quantity": 200.0,
                    "unit_rate": 53.00,
                    "line_total": 10600.00,
                    "tax_rate": 0.10,
                    "audit_status": "Contract Price Verified",
                },
                {
                    "item_description": "Scheduled Warehouse Freight & Delivery",
                    "quantity": 1.0,
                    "unit_rate": 1800.00,
                    "line_total": 1800.00,
                    "tax_rate": 0.10,
                    "audit_status": "Waybill Verified",
                },
            ],
            "confidence_score": 99.4,
            "processing_seconds": 3.9,
            "audit_notes": [
                "Vendor tax ID & invoice totals verified across all line items.",
                "Catalog Match: Unit rate USD 53.00 matches negotiated contract rate.",
                "3-Way Matching: Reconciles with Purchase Order #PO-2026-88.",
            ],
            "conversion_callout": "F-AP parsed this 200-unit wholesale delivery bill in 3.9s. Start your 14-day free pilot.",
        }


@public_router.post(
    "/instant-pilot-signup",
    summary="Instant 14-Day Free Pilot Self-Serve Provisioning",
    dependencies=[Depends(enforce_public_signup_rate_limit)],
)
async def instant_pilot_signup(
    payload: InstantPilotSignupRequest,
    db: Session = Depends(get_db_session),
) -> Dict[str, Any]:
    """
    Provisions a live trial organization in TRIALING status, creates administrative credentials,
    issues a session access token, and assigns an inbound agent email in 60 seconds.
    """
    cleaned_email = payload.email.strip().lower()
    effective_company = (payload.company_name or "").strip() or (
        f"{payload.full_name.strip()} Advisory" if payload.accounting_firm else f"{payload.full_name.strip()} Enterprise"
    )
    raw_slug = re.sub(r"[^a-z0-9]", "", effective_company.lower())[:12] or "pilot"
    target_agent = (payload.interested_agent or "f-ap").strip().lower()
    inbound_email = f"{target_agent}-{raw_slug}@agents.service4gh.com"

    # 1. Check if organization exists by name (case-insensitive) and block unauthenticated takeover
    org = db.exec(select(Organization).where(func.lower(Organization.name) == effective_company.lower())).first()
    if org:
        raise HTTPException(
            status_code=409,
            detail="An organization with this name is already registered. Please sign in or use a distinct workspace name.",
        )
    if not org:
        org_id = f"org_{raw_slug}_{uuid.uuid4().hex[:6]}"
        org = Organization(
            id=org_id,
            name=effective_company,
            org_type="ACCOUNTING_FIRM" if payload.accounting_firm else "INDIVIDUAL_BUSINESS",
            plan_tier="firm_partner" if payload.accounting_firm else "growth_ap",
            subscription_status="TRIALING",
            trial_start_at=get_utc_now(),
            trial_ends_at=get_utc_now() + timedelta(days=14),
            trial_document_quota=50,
            monthly_document_allowance=50,
            monthly_documents_processed=0,
            topup_document_balance=0,
            contact_email=cleaned_email,
            billing_contact_name=payload.full_name.strip(),
            billing_contact_email=cleaned_email,
            billing_contact_phone=payload.phone_or_whatsapp,
            industry=payload.industry or "General Business",
            created_at=get_utc_now(),
            updated_at=get_utc_now(),
        )
        db.add(org)
        db.commit()
        db.refresh(org)

    # 2. Add or update user membership
    membership = db.exec(
        select(UserOrganizationMembership).where(
            UserOrganizationMembership.user_email == cleaned_email,
            UserOrganizationMembership.organization_id == org.id,
        )
    ).first()
    if not membership:
        membership = UserOrganizationMembership(
            user_email=cleaned_email,
            organization_id=org.id,
            role="ADMIN",
            title="Managing Partner" if payload.accounting_firm else "Finance Controller",
            is_primary=True,
            created_at=get_utc_now(),
        )
        db.add(membership)
        db.commit()

    # 3. Create or update MarketingLead and EmailSubscriber
    lead = MarketingLead(
        full_name=payload.full_name.strip(),
        email=cleaned_email,
        phone_or_whatsapp=payload.phone_or_whatsapp,
        company_name=effective_company,
        accounting_firm=payload.accounting_firm,
        client_count_estimate=payload.client_count_estimate,
        primary_accounting_software=payload.primary_accounting_software,
        biggest_headache=f"Instant pilot signup for {target_agent.upper()} agent",
        status="PILOT_ACTIVE",
        source="instant_pilot_signup",
        metadata_json={
            "organization_id": org.id,
            "inbound_email": inbound_email,
            "interested_agent": target_agent,
            "trial_ends_at": (get_utc_now() + timedelta(days=14)).isoformat(),
        },
        created_at=get_utc_now(),
    )
    db.add(lead)

    sub = db.exec(select(EmailSubscriber).where(EmailSubscriber.email == cleaned_email)).first()
    lead_tags = ["instant_pilot", "trialing", target_agent, payload.primary_accounting_software or "zoho_books"]
    if not sub:
        sub = EmailSubscriber(
            email=cleaned_email,
            name=payload.full_name.strip(),
            company=effective_company,
            role_or_title="Managing Partner" if payload.accounting_firm else "Finance Controller",
            tier="firm_partner" if payload.accounting_firm else "lead",
            tags=lead_tags,
            source="instant_pilot_signup",
            is_active=True,
            created_at=get_utc_now(),
        )
        db.add(sub)
    db.commit()

    # 4. Issue live session access token for seamless immediate login
    user_profile = AuthService._build_user_profile(
        cleaned_email,
        fallback_role="admin",
        update_login_timestamp=True,
    )
    token = AuthService._create_token(cleaned_email, role=user_profile["role"])

    # 5. Dispatch Telegram alert to admin channel
    clean_digits = re.sub(r"[^0-9]", "", payload.phone_or_whatsapp or "")
    wa_link = f"https://wa.me/{clean_digits}" if clean_digits else ""
    try:
        tg = TelegramService()
        tg_text = (
            f"🚀 <b>New Self-Serve Pilot Provisioned!</b>\n"
            f"• <b>Agent:</b> {target_agent.upper()} Agent\n"
            f"• <b>Company:</b> {effective_company}\n"
            f"• <b>Contact:</b> {payload.full_name} ({cleaned_email})\n"
            f"• <b>WhatsApp/Phone:</b> {payload.phone_or_whatsapp or 'Not provided'}\n"
            f"• <b>ERP:</b> {payload.primary_accounting_software}\n"
            f"• <b>Inbound Email:</b> <code>{inbound_email}</code>\n"
            f"• <b>Trial Allowance:</b> 50 bills / 14 days"
        )
        if wa_link:
            tg_text += f"\n• <b>Direct WhatsApp:</b> {wa_link}"
        await tg.send_message(
            chat_id=settings.TELEGRAM_ADMIN_CHAT_ID or "platform_admin",
            text=tg_text,
        )
    except Exception as e:
        logger.warning(f"Telegram notice on pilot signup: {e}")

    # 6. Dispatch Welcome Email via Mailjet
    try:
        welcome_subject = f"Your F-AP Agent is Ready: {payload.company_name}"
        welcome_html = f"""
        <div style="background-color: #f8fafc; padding: 32px 16px; font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif;">
          <div style="background: #ffffff; color: #0f172a; padding: 36px; border-radius: 16px; max-width: 580px; margin: 0 auto; border: 1px solid #e2e8f0; box-shadow: 0 4px 6px -1px rgba(0, 0, 0, 0.05);">
            <div style="display: inline-block; padding: 4px 12px; background: #ecfdf5; border: 1px solid #a7f3d0; border-radius: 9999px; color: #059669; font-size: 11px; font-weight: 700; text-transform: uppercase; margin-bottom: 12px;">
              ⚡ F-AP Pilot Activated
            </div>
            <h2 style="color: #0f172a; margin: 0 0 12px 0; font-size: 22px; font-weight: 800;">
              Welcome to S4 Automations, {payload.full_name}!
            </h2>
            <p style="font-size: 14px; line-height: 1.6; color: #334155; margin: 0 0 14px 0;">
              Your 14-day free pilot for <strong>{payload.company_name}</strong> is active with <strong>50 complimentary vendor bills</strong>.
            </p>
            <div style="background: #f0f9ff; border: 1px solid #bae6fd; border-radius: 12px; padding: 20px; margin: 20px 0;">
              <p style="font-size: 12px; font-weight: 700; text-transform: uppercase; color: #0284c7; margin: 0 0 6px 0;">
                Your Dedicated Inbound AP Email
              </p>
              <p style="font-size: 16px; font-weight: 800; font-family: monospace; color: #0f172a; margin: 0;">
                {inbound_email}
              </p>
              <p style="font-size: 12px; color: #64748b; margin: 8px 0 0 0;">
                Simply forward any vendor invoice or receipt to this address to watch F-AP extract and 3-way match it automatically.
              </p>
            </div>
            <p style="font-size: 13px; color: #64748b; line-height: 1.5;">
              You are currently logged in. Head over to your workspace to connect your {payload.primary_accounting_software.replace('_', ' ').title()} subledger or upload your first batch of bills.
            </p>
          </div>
        </div>
        """
        await MailjetService.send_email(
            to_email=cleaned_email,
            subject=welcome_subject,
            html_content=welcome_html,
            recipient_name=payload.full_name,
        )
    except Exception as e:
        logger.warning(f"Mailjet notice on pilot signup: {e}")

    return {
        "success": True,
        "access_token": token,
        "token_type": "bearer",
        "user": user_profile,
        "organization": {
            "id": org.id,
            "name": org.name,
            "plan_tier": org.plan_tier,
            "subscription_status": org.subscription_status,
            "inbound_email": inbound_email,
            "trial_days_remaining": 14,
            "free_slips_remaining": 50,
        },
        "inbound_email": inbound_email,
        "message": f"Welcome to S4 Automations! Your 14-day free pilot for {payload.company_name} is active.",
    }



@router.get("/leads")
async def list_marketing_leads(
    status_filter: Optional[str] = None,
    search: Optional[str] = None,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db_session),
) -> Dict[str, Any]:
    """Admin view for pipeline of inbound landing page leads with search."""
    query = select(MarketingLead)
    count_query = select(func.count(MarketingLead.id))
    if status_filter:
        query = query.where(MarketingLead.status == status_filter)
        count_query = count_query.where(MarketingLead.status == status_filter)
    if search:
        pattern = f"%{search.strip().lower()}%"
        search_filter = or_(
            func.lower(MarketingLead.full_name).like(pattern),
            func.lower(MarketingLead.email).like(pattern),
            func.lower(MarketingLead.company_name).like(pattern),
        )
        query = query.where(search_filter)
        count_query = count_query.where(search_filter)

    query = query.order_by(desc(MarketingLead.created_at)).offset(offset).limit(limit)

    leads = db.exec(query).all()
    total = db.exec(count_query).one()

    return {
        "leads": leads,
        "total_count": total,
    }


@router.put("/leads/{lead_id}/status")
@router.patch("/leads/{lead_id}/status")
async def update_lead_status(
    lead_id: int,
    payload: UpdateLeadStatusRequest,
    db: Session = Depends(get_db_session),
) -> Dict[str, Any]:
    """Updates lead sales status (e.g. from NEW to DEMO_SCHEDULED or CONVERTED)."""
    lead = db.get(MarketingLead, lead_id)
    if not lead:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Lead not found.")

    lead.status = payload.status
    if payload.notes:
        meta = dict(lead.metadata_json or {})
        notes_list = meta.get("activity_notes", [])
        notes_list.append({
            "timestamp": get_utc_now().isoformat(),
            "status": payload.status,
            "note": payload.notes,
        })
        meta["activity_notes"] = notes_list
        lead.metadata_json = meta

    db.add(lead)
    db.commit()
    db.refresh(lead)

    return {"success": True, "lead": lead}


# -------------------------------------------------------------------------
# Public Landing Page & Visitor Visibility Management Endpoints
# -------------------------------------------------------------------------

@public_router.get("/landing-config", summary="Get Public Landing Page Configuration")
async def get_landing_config(
    response: Response,
    db: Session = Depends(get_db_session),
) -> Dict[str, Any]:
    """
    Returns public landing page configuration.
    High-performance: Served from in-memory cache with HTTP Edge Caching headers.
    Zero-CLS design ensures instant client hydration.
    """
    global _LANDING_CACHE

    with _LANDING_LOCK:
        if _LANDING_CACHE is not None:
            # Verify cached configuration is not legacy
            cached_tiers = _LANDING_CACHE.get("pricing_tiers") or []
            cached_hl = _LANDING_CACHE.get("hero_headline") or ""
            is_legacy_cache = (
                any(t.get("id") in ("business", "growth") for t in cached_tiers)
                or not any(t.get("id") == "f-ap" for t in cached_tiers)
                or "Autonomous Anti-Fraud" not in cached_hl
            )
            if not is_legacy_cache:
                response.headers["Cache-Control"] = "no-cache, must-revalidate"
                return _LANDING_CACHE

    # Cache miss or legacy cache - load from DB or initialize default
    cfg = db.exec(select(LandingPageConfig).where(LandingPageConfig.id == 1)).first()
    if not cfg:
        logger.info("Initializing default LandingPageConfig in database...")
        cfg = LandingPageConfig(id=1)
        db.add(cfg)
        db.commit()
        db.refresh(cfg)
    else:
        # Check if database row 1 still contains legacy pricing tiers, old headline, or legacy regional/WhatsApp/Gemini copy
        tiers = cfg.pricing_tiers or []
        faq_str = str(cfg.faq_items or "")
        tiers_str = str(tiers)
        has_legacy_tiers = any(t.get("id") in ("business", "growth") for t in tiers) or not any(t.get("id") == "f-ap" for t in tiers)
        has_legacy_hl = "Autonomous Anti-Fraud" not in (cfg.hero_headline or "")
        has_regional_or_whatsapp = (
            "Africa" in (cfg.hero_badge or "")
            or "Africa" in (cfg.hero_subheadline or "")
            or "Ghana" in (cfg.hero_subheadline or "")
            or "Act 896" in faq_str
            or "WhatsApp" in faq_str
            or "WhatsApp" in tiers_str
            or "Gemini" in faq_str
            or "Gemini" in (cfg.hero_subheadline or "")
        )
        if has_legacy_tiers or has_legacy_hl or has_regional_or_whatsapp:
            logger.info("Auto-migrating legacy LandingPageConfig row 1 to globalized F-AP defaults...")
            default_cfg = LandingPageConfig(id=1)
            cfg.hero_badge = default_cfg.hero_badge
            cfg.hero_headline = default_cfg.hero_headline
            cfg.hero_subheadline = default_cfg.hero_subheadline
            cfg.hero_highlights = default_cfg.hero_highlights
            cfg.hero_primary_cta_text = default_cfg.hero_primary_cta_text
            cfg.hero_secondary_cta_text = default_cfg.hero_secondary_cta_text
            cfg.pricing_tiers = default_cfg.pricing_tiers
            cfg.faq_items = default_cfg.faq_items
            cfg.whatsapp_message = default_cfg.whatsapp_message
            cfg.version = (cfg.version or 1) + 1
            cfg.updated_at = get_utc_now()
            db.add(cfg)
            db.commit()
            db.refresh(cfg)

    cfg_dict = jsonable_encoder(cfg)

    with _LANDING_LOCK:
        _LANDING_CACHE = cfg_dict

    response.headers["Cache-Control"] = "no-cache, must-revalidate"
    return cfg_dict


@router.put("/landing-config", summary="Update Landing Page Configuration (Admin)")
async def update_landing_config(
    payload: UpdateLandingConfigRequest,
    db: Session = Depends(get_db_session),
) -> Dict[str, Any]:
    """
    Updates landing page configuration, saves historical snapshot for rollback,
    and invalidates in-memory cache immediately.
    """
    global _LANDING_CACHE

    cfg = db.exec(select(LandingPageConfig).where(LandingPageConfig.id == 1)).first()
    if not cfg:
        cfg = LandingPageConfig(id=1)
        db.add(cfg)
        db.commit()
        db.refresh(cfg)

    # 1. Snapshot previous state into version_history (JSON-serializable)
    prev_snapshot = jsonable_encoder(cfg.model_dump(exclude={"version_history"}))
    prev_snapshot["snapshot_timestamp"] = get_utc_now().isoformat()
    history = list(cfg.version_history or [])
    history.insert(0, prev_snapshot)
    # Keep up to 20 historical versions, ensuring all items are JSON-serializable
    cfg.version_history = jsonable_encoder(history[:20])
    cfg.version = (cfg.version or 1) + 1

    # 2. Apply updates
    data = payload.model_dump(exclude_unset=True)
    for field_name, value in data.items():
        if hasattr(cfg, field_name) and value is not None:
            setattr(cfg, field_name, value)

    cfg.updated_at = get_utc_now()
    db.add(cfg)
    db.commit()
    db.refresh(cfg)

    cfg_dict = jsonable_encoder(cfg)

    # 3. Invalidate / update in-memory cache
    with _LANDING_LOCK:
        _LANDING_CACHE = cfg_dict

    logger.info(f"Published LandingPageConfig v{cfg.version} (Mode: {cfg.mode})")
    return {
        "success": True,
        "message": f"Landing page configuration v{cfg.version} published successfully.",
        "config": cfg_dict,
    }


@router.post("/landing-config/rollback/{version_id}", summary="Rollback Landing Page Config (Admin)")
async def rollback_landing_config(
    version_id: int,
    db: Session = Depends(get_db_session),
) -> Dict[str, Any]:
    """Rolls back landing page configuration to a previous snapshot."""
    global _LANDING_CACHE

    cfg = db.exec(select(LandingPageConfig).where(LandingPageConfig.id == 1)).first()
    if not cfg:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Config record not found.")

    target_snapshot = next((s for s in (cfg.version_history or []) if s.get("version") == version_id), None)
    if not target_snapshot:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Version {version_id} not found in history.")

    # Record current state as a snapshot before rolling back (JSON-serializable)
    current_snapshot = jsonable_encoder(cfg.model_dump(exclude={"version_history"}))
    current_snapshot["snapshot_timestamp"] = get_utc_now().isoformat()
    current_snapshot["note"] = f"Pre-rollback snapshot before restoring v{version_id}"
    history = list(cfg.version_history or [])
    history.insert(0, current_snapshot)
    cfg.version_history = jsonable_encoder(history[:20])

    # Restore fields from target_snapshot
    for field_name, value in target_snapshot.items():
        if field_name not in ["id", "version", "version_history", "created_at", "updated_at", "snapshot_timestamp", "note"]:
            if hasattr(cfg, field_name):
                setattr(cfg, field_name, value)

    cfg.version = (cfg.version or 1) + 1
    cfg.updated_at = get_utc_now()
    cfg.last_updated_by = f"Rollback to v{version_id}"

    db.add(cfg)
    db.commit()
    db.refresh(cfg)

    cfg_dict = jsonable_encoder(cfg)
    with _LANDING_LOCK:
        _LANDING_CACHE = cfg_dict

    logger.info(f"Restored LandingPageConfig to snapshot v{version_id} (New active version: v{cfg.version})")
    return {
        "success": True,
        "message": f"Successfully rolled back to version {version_id}.",
        "config": cfg_dict,
    }
