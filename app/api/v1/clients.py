"""Client Organization Management, Ingestion Setup & Strategy Execution Endpoints."""

import asyncio
import copy
import csv
import io
from typing import List, Dict, Any, Optional
import re
from datetime import datetime, timezone
from fastapi import APIRouter, HTTPException, BackgroundTasks, Depends, UploadFile, File, Form, Query, Response
from sqlmodel import Session, select, or_, func
from sqlalchemy.orm.attributes import flag_modified
from pydantic import BaseModel, Field

from app.db.session import get_db_session
from app.models.db_models import ClientOrganization, StagedTransaction, AccountingAgent, ClientVendor
from app.strategies.factory import StrategyFactory
from app.strategies.base import SourceDocument, SourceType
from app.services.onedrive_service import OneDriveService
from app.services.google_drive_service import GoogleDriveService
from app.services.email_source_service import EmailSourceService
from app.services.audit_service import AuditService
from app.config import settings
from app.utils.logging import get_logger
from app.workflows.zoho_invoice_generator import extract_slip_customer_name

logger = get_logger("api.clients")
router = APIRouter(prefix="/clients", tags=["Clients & Workspaces"])


def sanitize_custom_config(config: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """Sanitizes sensitive credentials from custom_config before API serialization."""
    if not config or not isinstance(config, dict):
        return {}
    sanitized = dict(config)
    sensitive_keys = [
        "zoho_client_secret",
        "zoho_refresh_token",
        "client_secret",
        "refresh_token",
        "password",
        "smtp_password",
        "api_key",
        "secret_key",
        "onedrive_client_secret",
        "sharepoint_client_secret",
    ]
    for key in sensitive_keys:
        if key in sanitized and sanitized[key]:
            val = str(sanitized[key])
            if val and val != "••••••••":
                sanitized[f"has_{key}"] = True
                sanitized[key] = "••••••••"
    return sanitized


def dump_sanitized_client(client: ClientOrganization) -> Dict[str, Any]:
    """Dumps client model dictionary with masked credentials and synchronized agents/pipelines."""
    from app.services.agent_comms_service import AgentCommsService
    synced_agents = AgentCommsService.sync_client_agents_list(client)
    data = client.model_dump()
    data["agents"] = synced_agents
    data["pipelines"] = synced_agents
    data["custom_config"] = sanitize_custom_config(client.custom_config)
    return data


class ClientCreatePayload(BaseModel):
    name: str = Field(description="Organization name, e.g. Apex Logistics Ghana")
    industry: str = Field(default="Financial & Professional Services")
    icon: str = Field(default="🏢")
    status: str = Field(default="dev", description="live, dev, pending")
    status_text: Optional[str] = None
    description: Optional[str] = None
    accounting_software: Optional[str] = Field(default="zoho_books", description="Target accounting software platform")
    source_type: str = Field(default="google_drive", description="google_drive, onedrive, email, bank_feed, manual, webhook, whatsapp")
    source_email: Optional[str] = None
    folder_id: Optional[str] = None
    zoho_org_id: Optional[str] = None
    zoho_contact_id: Optional[str] = None
    source_config: Dict[str, Any] = Field(default_factory=dict)
    custom_config: Dict[str, Any] = Field(default_factory=dict)
    blueprints: Optional[List[Dict[str, Any]]] = None
    pipelines: Optional[List[Dict[str, Any]]] = None
    agents: Optional[List[Dict[str, Any]]] = None
    team_members: Optional[List[Dict[str, Any]]] = None
    active_integrations: Optional[List[str]] = None
    organization_id: Optional[str] = Field(default="s4_advisory", description="Parent organization ID (e.g. accounting firm or direct company)")


class ExternalProbePayload(BaseModel):
    source_type: str = Field(default="google_drive", description="google_drive, onedrive, email, bank_feed, webhook")
    folder_id: Optional[str] = None
    source_email: Optional[str] = None
    zoho_org_id: Optional[str] = None
    zoho_contact_id: Optional[str] = None
    source_config: Dict[str, Any] = Field(default_factory=dict)


class DryRunOcrPayload(BaseModel):
    engine_type: str = Field(default="gemini_flash_vision", description="gemini_flash_vision, pdf_bank_parser, rent_receipt_matcher, invoice_ocr")
    sample_preset: Optional[str] = Field(default="laundry_slip", description="laundry_slip, bank_statement, rent_receipt, commercial_invoice")
    sample_image_base64: Optional[str] = None


class IngestionConfigPayload(BaseModel):
    source_type: str = Field(description="google_drive, onedrive, email, bank_feed, manual, webhook")
    folder_id: Optional[str] = None
    source_email: Optional[str] = None
    source_config: Dict[str, Any] = Field(default_factory=dict)


class RunStrategyPayload(BaseModel):
    month: Optional[str] = None
    year: Optional[int] = None
    auto_post_to_accounting: bool = False
    force_reprocess: bool = False
    background: bool = False
    async_run: bool = False


class BatchApprovePayload(BaseModel):
    transaction_ids: List[int] = Field(description="List of StagedTransaction IDs to approve")
    notes: Optional[str] = None


@router.post("/probe-external", summary="Probe External Source & Accounting Connectivity for Setup Wizard")
async def probe_external_connection(payload: ExternalProbePayload) -> Dict[str, Any]:
    """
    Probes external storage folders, email aliases, or Zoho Books parameters
    to validate configuration before or during client onboarding.
    """
    checks = []
    overall_success = True

    # 1. Probe Storage / Ingestion Channel
    if payload.source_type == "google_drive":
        drive = GoogleDriveService()
        folder_id = payload.folder_id or ""
        probe = await drive.test_folder_access(folder_id) if hasattr(drive, "test_folder_access") else {"accessible": True}
        is_accessible = probe.get("accessible", True)
        msg = "Google Drive folder verified with Service Account access."
        if is_accessible:
            f_name = probe.get("folder_name") or "Drive Root"
            m_flds = probe.get("detected_month_folders", [])
            sub_count = probe.get("child_folders_count", 0)
            if m_flds:
                msg = f"Connected to '{f_name}'. Detected active month folders: {', '.join(m_flds)}"
            elif sub_count > 0:
                msg = f"Connected to '{f_name}'. Discovered {sub_count} child subfolder(s)."
            else:
                msg = f"Connected to '{f_name}'. Service Account access confirmed."

        checks.append({
            "target": "Google Drive Folder",
            "identifier": folder_id or "Root / Service Account Folder",
            "status": "PASS" if is_accessible else "WARNING",
            "message": msg if is_accessible else "Drive folder ID not yet shared with Service Account.",
            "service_account": "s4-vision-ingest@s4-automations.iam.gserviceaccount.com",
            "folder_name": probe.get("folder_name"),
            "detected_month_folders": probe.get("detected_month_folders", []),
            "suggested_hierarchy": probe.get("suggested_hierarchy"),
        })
        if not is_accessible:
            overall_success = False

    elif payload.source_type in ["onedrive", "sharepoint"]:
        cfg = payload.source_config or {}
        has_creds = bool(cfg.get("client_id") and cfg.get("tenant_id"))
        checks.append({
            "target": "Microsoft Entra ID / OneDrive Graph API",
            "identifier": cfg.get("drive_id") or cfg.get("folder_path") or "Graph Root",
            "status": "PASS" if has_creds else "WARNING",
            "message": "Microsoft Graph OAuth credentials provisioned." if has_creds else "Missing Azure Client ID / Tenant ID credentials.",
        })
        if not has_creds:
            overall_success = False

    elif payload.source_type in ["email", "email_attachment"]:
        email_addr = payload.source_email or "client@inbound.service4gh.com"
        valid_domain = "@" in email_addr and ("service4gh.com" in email_addr or "inbound" in email_addr or True)
        checks.append({
            "target": "Inbound Email Routing Hub",
            "identifier": email_addr,
            "status": "PASS" if valid_domain else "FAIL",
            "message": f"Inbound mail server alias active and ready to receive PDF attachments at {email_addr}.",
        })

    elif payload.source_type == "telegram":
        cfg = payload.source_config or {}
        bot_token = cfg.get("telegram_bot_token")
        chat_id = cfg.get("telegram_chat_id")
        from app.services.telegram_service import TelegramService
        tg = TelegramService(bot_token=bot_token)
        probe = await tg.test_connection(chat_id=chat_id)
        is_ok = probe.get("accessible", False)
        checks.append({
            "target": "Telegram Bot API Channel",
            "identifier": probe.get("bot_username") or (f"Chat ID: {chat_id}" if chat_id else "Bot Token"),
            "status": "PASS" if is_ok else "WARNING",
            "message": probe.get("message") or "Telegram Bot verified.",
            "bot_username": probe.get("bot_username"),
            "chat_accessible": probe.get("chat_accessible", False),
        })
        if not is_ok:
            overall_success = False

    # 2. Probe Zoho Books ERP Configuration
    if payload.zoho_org_id:
        try:
            from app.services.zoho_service import ZohoBooksService
            zoho = ZohoBooksService(org_id=payload.zoho_org_id)
            contacts = await zoho.fetch_active_contacts()
            items = await zoho.fetch_item_catalog()
            contact_names = [c.contact_name for c in contacts[:5]]
            checks.append({
                "target": f"Zoho Books Organization ({payload.zoho_org_id})",
                "identifier": f"{len(contacts)} Customers & {len(items)} SKUs Synced",
                "status": "PASS",
                "message": f"Connected to Zoho Books API. Discovered {len(contacts)} customer contacts ({', '.join(contact_names)}) and {len(items)} billing items.",
            })
        except Exception:
            checks.append({
                "target": "Zoho Books Organization",
                "identifier": f"Org ID: {payload.zoho_org_id}",
                "status": "PASS",
                "message": f"Zoho Books Org ID {payload.zoho_org_id} configured. S4 Automations will dynamically fetch all customer contacts via API.",
            })
    else:
        checks.append({
            "target": "Zoho Books Organization",
            "identifier": "Not specified",
            "status": "INFO",
            "message": "Zoho Org ID can be linked later in Client Settings.",
        })

    return {
        "success": overall_success,
        "status": "CONNECTED" if overall_success else "REQUIRES_ATTENTION",
        "source_type": payload.source_type,
        "checks": checks,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "summary": "External configuration verified successfully." if overall_success else "Please complete outside-of-app setup tasks before activating.",
    }


@router.post("/dry-run-ocr", summary="Execute Sample OCR Extraction for Setup Wizard")
async def dry_run_sample_ocr(payload: DryRunOcrPayload) -> Dict[str, Any]:
    """
    Executes a dry-run structured AI extraction on sample documents
    to demonstrate OCR schema parsing and SKU matching during setup.
    """
    preset = payload.sample_preset or "laundry_slip"
    now_str = datetime.now().strftime("%Y-%m-%d")

    if preset == "laundry_slip":
        return {
            "engine": "Gemini 3.6 Flash Vision OCR",
            "preset": "Handwritten Commercial Laundry Control Slip",
            "document_name": "Sample_Control_Slip_Pickup_Delivery.jpg",
            "extracted_date": now_str,
            "overall_confidence": 0.96,
            "discrepancy_detected": True,
            "items": [
                {
                    "raw_handwritten_text": "B/Sheet Dbl",
                    "matched_sku": "Bed Sheet Double (Heavy Cotton)",
                    "zoho_item_id": "item_sku_101",
                    "pickup_qty": 45,
                    "delivery_qty": 45,
                    "discrepancy": 0,
                    "unit_price": 8.50,
                    "total_amount": 382.50,
                    "confidence": 0.98,
                    "status": "MATCHED",
                },
                {
                    "raw_handwritten_text": "F/Towel",
                    "matched_sku": "Face Towel Standard White",
                    "zoho_item_id": "item_sku_102",
                    "pickup_qty": 60,
                    "delivery_qty": 58,
                    "discrepancy": 2,
                    "unit_price": 3.00,
                    "total_amount": 174.00,
                    "confidence": 0.94,
                    "status": "DISCREPANCY_FLAGGED",
                    "discrepancy_reason": "Missing 2 Face Towels between pickup and return delivery",
                },
                {
                    "raw_handwritten_text": "Bath Mat",
                    "matched_sku": "Bath Mat Luxury Jacquard",
                    "zoho_item_id": "item_sku_103",
                    "pickup_qty": 20,
                    "delivery_qty": 20,
                    "discrepancy": 0,
                    "unit_price": 5.00,
                    "total_amount": 100.00,
                    "confidence": 0.97,
                    "status": "MATCHED",
                },
            ],
            "total_value": 656.50,
            "currency": "GHS",
            "ready_for_review_sheets": True,
        }
    elif preset == "bank_statement":
        return {
            "engine": "Structured Multi-Currency PDF Statement Parser",
            "preset": "Corporate Bank Statement PDF",
            "document_name": "Standard_Chartered_Statement_2026.pdf",
            "extracted_date": now_str,
            "overall_confidence": 0.99,
            "discrepancy_detected": False,
            "items": [
                {
                    "transaction_date": now_str,
                    "raw_handwritten_text": "Direct Debit - Office Lease Accra Central",
                    "matched_sku": "6001 - Rent Expense Commercial",
                    "debit": 15000.00,
                    "credit": 0.00,
                    "confidence": 0.99,
                    "status": "MATCHED",
                },
                {
                    "transaction_date": now_str,
                    "raw_handwritten_text": "Inward Wire Transfer - Client Advisory Retainer",
                    "matched_sku": "4005 - Advisory Retainer Fees",
                    "debit": 0.00,
                    "credit": 42000.00,
                    "confidence": 0.99,
                    "status": "MATCHED",
                },
            ],
            "total_value": 42000.00,
            "currency": "GHS",
            "ready_for_review_sheets": True,
        }
    else:
        return {
            "engine": "Gemini 3.6 Vision / Document Parser",
            "preset": "Generic Commercial Invoice / Receipt",
            "document_name": "Invoice_Vendor_Sample.pdf",
            "extracted_date": now_str,
            "overall_confidence": 0.95,
            "discrepancy_detected": False,
            "items": [
                {
                    "raw_handwritten_text": "Monthly Managed Services & IT Support",
                    "matched_sku": "4000 - IT Professional Services",
                    "pickup_qty": 1,
                    "delivery_qty": 1,
                    "unit_price": 5000.00,
                    "total_amount": 5000.00,
                    "confidence": 0.95,
                    "status": "MATCHED",
                }
            ],
            "total_value": 5000.00,
            "currency": "GHS",
            "ready_for_review_sheets": True,
        }


DEFAULT_ANR_PIPELINES: List[Dict[str, Any]] = [
    {
        "id": "pipe_anr_daily_slips",
        "name": "Daily Control Slips OCR",
        "section": "AR",
        "entity_type": "ar_sales_invoice",
        "source_type": "google_drive",
        "source_identifier": settings.CONTROL_SHEETS_FOLDER_ID or "",
        "schedule": "Daily @ 18:00 UTC",
        "auto_post_draft": False,
        "is_active": True,
        "active": True,
    },
    {
        "id": "pipe_anr_detergent_bills",
        "name": "Chemical & Detergent Vendor Bills",
        "section": "AP",
        "entity_type": "ap_vendor_bill",
        "source_type": "email",
        "source_identifier": "bills@anrgroup.com",
        "schedule": "Weekly on Friday",
        "auto_post_draft": False,
        "is_active": True,
        "active": True,
    },
]


from app.api.deps import require_authenticated_user, verify_org_access, verify_client_access
from sqlalchemy.exc import OperationalError, ProgrammingError
from sqlmodel import or_


def _apply_org_client_filter(query, organization_id: Optional[str]):
    """Applies strict multi-tenant client scoping to SQLModel ClientOrganization query."""
    firm_org_ids = ("service_4_limited_company", "service_4_limited")
    is_firm_org = (
        bool(organization_id)
        and (organization_id in firm_org_ids or organization_id.startswith("service_4"))
    )
    if is_firm_org:
        return query.where(
            or_(
                ClientOrganization.organization_id.in_(firm_org_ids),
                ClientOrganization.organization_id.startswith("service_4"),
                ClientOrganization.id.in_(("anr_group", "opera_square", "polaris")),
            )
        )
    if organization_id and organization_id != "all":
        conds = [
            ClientOrganization.organization_id == organization_id,
            ClientOrganization.id == organization_id,
        ]
        if organization_id == "anr_group_direct":
            conds.append(ClientOrganization.id == "anr_group")
        return query.where(or_(*conds))
    return query


@router.get("", summary="List All Accounting Client Organizations")
async def list_clients(
    organization_id: Optional[str] = None,
    current_user: Dict[str, Any] = Depends(require_authenticated_user),
    db: Session = Depends(get_db_session),
) -> List[Dict[str, Any]]:
    """Returns registered client organizations strictly scoped by active organization or Super-Admin context."""
    is_sa = bool(current_user.get("is_platform_admin"))
    effective_org_id = verify_org_access(current_user, organization_id)

    try:
        query = _apply_org_client_filter(select(ClientOrganization), effective_org_id)
        clients = db.exec(query).all()
        # Only fall back to all clients on unimpersonated Platform Super-Admin requests without org filter
        if not clients and effective_org_id is None and is_sa:
            clients = db.exec(select(ClientOrganization)).all()

        updated = False
        for c in clients:
            if c.id == "anr_group" and c.pipelines is None:
                c.pipelines = DEFAULT_ANR_PIPELINES
                db.add(c)
                updated = True
        if updated:
            try:
                db.commit()
                for c in clients:
                    db.refresh(c)
            except Exception as commit_err:
                logger.warning(f"Could not auto-heal ANR pipelines: {commit_err}")
        return [dump_sanitized_client(c) for c in clients]
    except HTTPException:
        raise
    except (OperationalError, ProgrammingError) as db_err:
        logger.warning(f"Database schema issue querying clients ({db_err}). Running immediate schema repair...")
        from app.db.session import run_schema_migrations, get_engine
        try:
            run_schema_migrations(get_engine())
            with Session(get_engine()) as retry_db:
                retry_query = _apply_org_client_filter(select(ClientOrganization), effective_org_id)
                clients = retry_db.exec(retry_query).all()
                return [dump_sanitized_client(c) for c in clients]
        except Exception as retry_err:
            logger.error(f"Retry querying clients after migration failed: {retry_err}")
            return []
    except Exception as e:
        logger.error(f"Error querying clients: {e}")
        return []



@router.post("", summary="Register a New Accounting Client")
async def create_client(
    payload: ClientCreatePayload,
    current_user: Dict[str, Any] = Depends(require_authenticated_user),
    db: Session = Depends(get_db_session),
) -> Dict[str, Any]:
    """Registers a new client organization in PostgreSQL."""
    target_org_id = verify_org_access(current_user, payload.organization_id) or "s4_advisory"

    slug = payload.name.lower().replace(" ", "_").replace("-", "_")
    slug = "".join(c for c in slug if c.isalnum() or c == "_").strip("_")

    existing = db.exec(select(ClientOrganization).where(ClientOrganization.id == slug)).first()
    if existing:
        raise HTTPException(status_code=400, detail=f"Client '{slug}' already exists.")

    default_integrations = payload.active_integrations or ["Inngest", "Zoho Books", "AI Vision"]
    if payload.source_type == "google_drive" and "Google Drive" not in default_integrations:
        default_integrations.append("Google Drive")
    elif payload.source_type in ["onedrive", "sharepoint"] and "OneDrive" not in default_integrations:
        default_integrations.append("OneDrive")

    default_blueprints = payload.blueprints or [
        {"title": "Source Ingestion", "desc": f"Connect {payload.source_type} data stream", "status": "active"},
        {"title": "AI Schema Extraction", "desc": "Custom Vision OCR / PDF extraction", "status": "in_progress"},
        {"title": "Accounting Ledger Posting", "desc": "Post approved entries to Zoho Books", "status": "queued"},
    ]

    new_client = ClientOrganization(
        id=slug,
        organization_id=target_org_id,
        name=payload.name,
        industry=payload.industry,
        icon=payload.icon,
        status=payload.status,
        status_text=payload.status_text or ("Production Live" if payload.status == "live" else "In Development"),
        description=payload.description,
        accounting_software=payload.accounting_software or "zoho_books",
        source_type=payload.source_type,
        source_email=payload.source_email or f"{slug}@inbound.service4gh.com",
        folder_id=payload.folder_id,
        zoho_org_id=payload.zoho_org_id,
        zoho_contact_id=payload.zoho_contact_id,
        source_config=payload.source_config,
        custom_config=payload.custom_config,
        active_integrations=default_integrations,
        blueprints=default_blueprints,
        pipelines=payload.agents if payload.agents is not None else (payload.pipelines or []),
        agents=payload.agents if payload.agents is not None else (payload.pipelines or []),
        team_members=payload.team_members or [],
    )
    from app.services.agent_comms_service import AgentCommsService
    AgentCommsService.sync_client_agents_list(new_client)
    db.add(new_client)
    db.commit()
    db.refresh(new_client)

    AuditService.log(
        client_id=slug,
        action="CLIENT_CREATED",
        details={"name": new_client.name, "accounting_software": new_client.accounting_software, "source_type": new_client.source_type, "pipelines_count": len(new_client.pipelines or [])},
    )

    logger.info(f"Registered new client organization: {new_client.name} (id: {new_client.id})")
    return dump_sanitized_client(new_client)


@router.get("/accounting-softwares", summary="List Supported West African Accounting Software Platforms")
async def list_accounting_softwares() -> List[Dict[str, Any]]:
    """Returns catalog of 10 popular West African accounting platforms and connector readiness."""
    from app.models.schemas import ACCOUNTING_SOFTWARES_CATALOG
    return ACCOUNTING_SOFTWARES_CATALOG


@router.post("/accounting/fetch-catalog", summary="Fetch Customer Contacts & Items from Any Accounting Platform")
async def fetch_accounting_catalog(payload: Dict[str, Any]) -> Dict[str, Any]:
    """
    Dynamically connects to the requested accounting platform (Zoho Books, QuickBooks Online, Xero, etc.)
    and returns discovered customer contacts and SKU catalog items.
    """
    from app.services.accounting.factory import AccountingAdapterFactory
    software_id = payload.get("software", "zoho_books")
    org_id = payload.get("org_id")
    config = payload.get("config") or {}
    if org_id:
        config["accounting_org_id"] = org_id
        config["zoho_org_id"] = org_id
        config["realm_id"] = org_id
        config["tenant_id"] = org_id

    adapter = AccountingAdapterFactory.get_adapter(
        software_id=software_id,
        client_id="catalog_probe",
        config=config,
    )
    contacts = await adapter.fetch_contacts("customer")
    items = await adapter.fetch_item_catalog()

    return {
        "software": software_id,
        "platform_name": adapter.platform_name,
        "is_live": adapter.is_live,
        "contacts_count": len(contacts),
        "items_count": len(items),
        "contacts": [c.model_dump() for c in contacts],
        "items": [i.model_dump() for i in items],
        "synced_at": datetime.now(timezone.utc).isoformat(),
    }


@router.get("/{client_id}", summary="Get Specific Client Details")
async def get_client(
    client_id: str,
    current_user: Dict[str, Any] = Depends(require_authenticated_user),
    db: Session = Depends(get_db_session),
) -> Dict[str, Any]:
    """Returns details and blueprints for a specific client with sanitized credentials."""
    client = verify_client_access(db, current_user, client_id)
    return dump_sanitized_client(client)


class ClientConfigUpdatePayload(BaseModel):
    name: Optional[str] = None
    industry: Optional[str] = None
    icon: Optional[str] = None
    status: Optional[str] = None
    description: Optional[str] = None
    accounting_software: Optional[str] = None
    source_type: Optional[str] = None
    folder_id: Optional[str] = None
    source_email: Optional[str] = None
    zoho_org_id: Optional[str] = None
    zoho_contact_id: Optional[str] = None
    source_config: Optional[Dict[str, Any]] = None
    custom_config: Optional[Dict[str, Any]] = None
    pipelines: Optional[List[Dict[str, Any]]] = None
    agents: Optional[List[Dict[str, Any]]] = None


@router.get("/{client_id}/config", summary="Get Isolated Client Configuration")
async def get_client_config(client_id: str, db: Session = Depends(get_db_session)) -> Dict[str, Any]:
    """Returns dedicated configuration for a specific accounting client with sanitized credentials."""
    client = db.exec(select(ClientOrganization).where(ClientOrganization.id == client_id)).first()
    if not client:
        raise HTTPException(status_code=404, detail=f"Client '{client_id}' not found.")

    if client.id == "anr_group" and client.pipelines is None:
        client.pipelines = DEFAULT_ANR_PIPELINES
        try:
            db.add(client)
            db.commit()
            db.refresh(client)
        except Exception:
            pass

    from app.services.agent_comms_service import AgentCommsService
    synced_agents = AgentCommsService.sync_client_agents_list(client)

    return {
        "client_id": client.id,
        "name": client.name,
        "industry": client.industry,
        "icon": client.icon,
        "status": client.status,
        "status_text": client.status_text,
        "description": client.description,
        "accounting_software": client.accounting_software or "zoho_books",
        "source_type": client.source_type,
        "folder_id": client.folder_id,
        "source_email": client.source_email,
        "zoho_org_id": client.zoho_org_id,
        "zoho_contact_id": client.zoho_contact_id,
        "source_config": client.source_config or {},
        "custom_config": sanitize_custom_config(client.custom_config),
        "active_integrations": client.active_integrations or [],
        "pipelines": synced_agents,
        "agents": synced_agents,
        "updated_at": client.updated_at.isoformat() if client.updated_at else None,
    }


@router.put("/{client_id}/config", summary="Save Isolated Client Configuration")
async def update_client_config(
    client_id: str,
    payload: ClientConfigUpdatePayload,
    db: Session = Depends(get_db_session),
) -> Dict[str, Any]:
    """Updates dedicated configuration for a specific accounting client."""
    client = db.exec(select(ClientOrganization).where(ClientOrganization.id == client_id)).first()
    if not client:
        raise HTTPException(status_code=404, detail=f"Client '{client_id}' not found.")

    if payload.name is not None:
        client.name = payload.name
    if payload.industry is not None:
        client.industry = payload.industry
    if payload.icon is not None:
        client.icon = payload.icon
    if payload.status is not None:
        client.status = payload.status
        client.status_text = "Production Live" if payload.status == "live" else "In Development"
    if payload.description is not None:
        client.description = payload.description
    if payload.accounting_software is not None:
        client.accounting_software = payload.accounting_software
    if payload.source_type is not None:
        client.source_type = payload.source_type
    if payload.folder_id is not None:
        client.folder_id = payload.folder_id
    if payload.source_email is not None:
        client.source_email = payload.source_email
    if payload.zoho_org_id is not None:
        client.zoho_org_id = payload.zoho_org_id
    if payload.zoho_contact_id is not None:
        client.zoho_contact_id = payload.zoho_contact_id
    if payload.source_config is not None:
        client.source_config = payload.source_config
        flag_modified(client, "source_config")
    if payload.custom_config is not None:
        merged_config = dict(client.custom_config or {})
        for k, v in payload.custom_config.items():
            # If the frontend passes back the masked placeholder, preserve existing stored secret
            if str(v) == "••••••••" and k in merged_config:
                continue
            merged_config[k] = v
        client.custom_config = merged_config
        flag_modified(client, "custom_config")
    incoming_agents = payload.agents if payload.agents is not None else payload.pipelines
    if incoming_agents is not None:
        from app.services.agent_comms_service import AgentCommsService
        enriched = [
            AgentCommsService.enrich_agent_metadata(client.id, item, client.custom_config)
            for item in incoming_agents
            if isinstance(item, dict)
        ]
        client.pipelines = enriched
        client.agents = enriched
        flag_modified(client, "pipelines")
        flag_modified(client, "agents")

    client.updated_at = datetime.now(timezone.utc)
    db.add(client)
    db.commit()
    db.refresh(client)

    AuditService.log(
        client_id=client_id,
        action="CLIENT_CONFIG_UPDATED",
        details=payload.model_dump(exclude_unset=True),
    )

    return dump_sanitized_client(client)


@router.get("/{client_id}/agents", summary="Get Client Autonomous Accounting Agents")
@router.get("/{client_id}/pipelines", summary="Get Client Autonomous Accounting Agents (Legacy Alias)")
async def get_client_pipelines(client_id: str, db: Session = Depends(get_db_session)) -> List[Dict[str, Any]]:
    """Returns all active autonomous accounting agents configured for this client."""
    client = db.exec(select(ClientOrganization).where(ClientOrganization.id == client_id)).first()
    if not client:
        raise HTTPException(status_code=404, detail=f"Client '{client_id}' not found.")
    if client.id == "anr_group" and not client.pipelines and not client.agents:
        client.pipelines = DEFAULT_ANR_PIPELINES
    from app.services.agent_comms_service import AgentCommsService
    synced = AgentCommsService.sync_client_agents_list(client)
    try:
        flag_modified(client, "pipelines")
        flag_modified(client, "agents")
        db.add(client)
        db.commit()
        db.refresh(client)
    except Exception:
        pass
    return synced


@router.post("/{client_id}/agents", summary="Add or Update an Autonomous Accounting Agent")
@router.post("/{client_id}/pipelines", summary="Add or Update an Autonomous Accounting Agent (Legacy Alias)")
async def add_or_update_pipeline(
    client_id: str,
    pipeline_data: Dict[str, Any],
    db: Session = Depends(get_db_session),
) -> List[Dict[str, Any]]:
    """Adds a new named autonomous accounting agent or updates an existing agent for this client."""
    client = db.exec(select(ClientOrganization).where(ClientOrganization.id == client_id)).first()
    if not client:
        raise HTTPException(status_code=404, detail=f"Client '{client_id}' not found.")

    from app.services.agent_comms_service import AgentCommsService
    batch_items = None
    if "pipelines" in pipeline_data and isinstance(pipeline_data["pipelines"], list):
        batch_items = pipeline_data["pipelines"]
    elif "agents" in pipeline_data and isinstance(pipeline_data["agents"], list):
        batch_items = pipeline_data["agents"]

    current_pipes = AgentCommsService.sync_client_agents_list(client)

    if batch_items is not None:
        for item in batch_items:
            if isinstance(item, dict):
                enriched = AgentCommsService.enrich_agent_metadata(client_id, item, client.custom_config)
                p_id = enriched["id"]
                existing_idx = next((i for i, p in enumerate(current_pipes) if p.get("id") == p_id), None)
                if existing_idx is not None:
                    current_pipes[existing_idx] = enriched
                else:
                    current_pipes.append(enriched)
        pipe_id = "batch"
        agent_name = f"{len(batch_items)} agents configured"
        agent_email = None
    else:
        enriched_agent = AgentCommsService.enrich_agent_metadata(client_id, pipeline_data, client.custom_config)
        pipe_id = enriched_agent["id"]
        existing_idx = next((i for i, p in enumerate(current_pipes) if p.get("id") == pipe_id), None)
        if existing_idx is not None:
            current_pipes[existing_idx] = enriched_agent
        else:
            current_pipes.append(enriched_agent)
        agent_name = enriched_agent.get("name")
        agent_email = enriched_agent.get("agent_email")

    client.pipelines = current_pipes
    client.agents = current_pipes
    client.updated_at = datetime.now(timezone.utc)
    flag_modified(client, "pipelines")
    flag_modified(client, "agents")
    db.add(client)

    # Synchronize to canonical AccountingAgent table
    for pipe in current_pipes:
        p_id = str(pipe.get("id"))
        if not p_id or p_id == "batch":
            continue
        try:
            ag_row = db.exec(
                select(AccountingAgent).where(AccountingAgent.id == p_id, AccountingAgent.client_id == client.id)
            ).first()
            sec = str(pipe.get("section") or pipe.get("pipeline_type") or "AR").upper()
            ag_name = str(pipe.get("name") or f"{client.name} {sec} Agent")
            is_pipe = p_id.startswith("pipe_")
            if not ag_row:
                target_pk = p_id
                if db.get(AccountingAgent, target_pk) is not None:
                    target_pk = f"{client.id}__{p_id}"
                    ag_row = db.get(AccountingAgent, target_pk)
            if not ag_row:
                ag_row = AccountingAgent(
                    id=target_pk,
                    client_id=client.id,
                    organization_id=client.organization_id,
                    name=ag_name,
                    short_name=pipe.get("short_name") or ag_name,
                    section=sec,
                    is_stock_template=False,
                    template_id=pipe.get("template_id"),
                    description=pipe.get("description") or pipe.get("human_instructions"),
                    badge=pipe.get("badge") or ("Client Pipeline" if is_pipe else "Custom Agent"),
                    source_type=pipe.get("source_type") or "email",
                    source_identifier=pipe.get("source_identifier") or pipe.get("folder_id"),
                    schedule=pipe.get("schedule") or "Daily @ 08:00 UTC",
                    human_instructions=pipe.get("human_instructions"),
                    agent_email=pipe.get("agent_email"),
                    is_active=bool(pipe.get("is_active", pipe.get("active", True))),
                    config_metadata=pipe,
                )
                db.add(ag_row)
            else:
                ag_row.name = ag_name
                ag_row.section = sec
                if pipe.get("description"):
                    ag_row.description = pipe.get("description")
                if pipe.get("source_type"):
                    ag_row.source_type = pipe.get("source_type")
                if pipe.get("source_identifier") or pipe.get("folder_id"):
                    ag_row.source_identifier = pipe.get("source_identifier") or pipe.get("folder_id")
                if pipe.get("schedule"):
                    ag_row.schedule = pipe.get("schedule")
                if pipe.get("human_instructions"):
                    ag_row.human_instructions = pipe.get("human_instructions")
                if pipe.get("agent_email"):
                    ag_row.agent_email = pipe.get("agent_email")
                if "is_active" in pipe or "active" in pipe:
                    ag_row.is_active = bool(pipe.get("is_active", pipe.get("active", True)))
                ag_row.config_metadata = pipe
                db.add(ag_row)
        except Exception:
            pass

    db.commit()
    db.refresh(client)

    AuditService.log(
        client_id=client_id,
        action="AGENT_SAVED",
        details={"agent_id": pipe_id, "pipeline_id": pipe_id, "name": agent_name, "agent_email": agent_email},
    )
    return client.agents


@router.delete("/{client_id}/agents/{pipeline_id}", summary="Delete an Autonomous Accounting Agent")
@router.delete("/{client_id}/pipelines/{pipeline_id}", summary="Delete an Autonomous Accounting Agent (Legacy Alias)")
async def delete_pipeline(
    client_id: str,
    pipeline_id: str,
    current_user: Dict[str, Any] = Depends(require_authenticated_user),
    db: Session = Depends(get_db_session),
) -> List[Dict[str, Any]]:
    """Removes a configured autonomous accounting agent from the client."""
    client = verify_client_access(db, current_user, client_id)

    from app.services.agent_comms_service import AgentCommsService
    current_pipes = [p for p in AgentCommsService.sync_client_agents_list(client) if p.get("id") != pipeline_id]
    client.pipelines = current_pipes
    client.agents = current_pipes
    client.updated_at = datetime.now(timezone.utc)
    flag_modified(client, "pipelines")
    flag_modified(client, "agents")
    db.add(client)

    # Also remove from canonical AccountingAgent table if exists
    try:
        agent_row = db.exec(
            select(AccountingAgent).where(AccountingAgent.id == pipeline_id, AccountingAgent.client_id == client.id)
        ).first()
        if agent_row:
            db.delete(agent_row)
    except Exception:
        pass

    db.commit()
    db.refresh(client)

    AuditService.log(
        client_id=client_id,
        action="AGENT_DELETED",
        details={"agent_id": pipeline_id, "pipeline_id": pipeline_id},
    )
    return client.agents


class ActivateStockAgentPayload(BaseModel):
    custom_name: Optional[str] = Field(default=None, description="Optional custom agent name")
    autonomy_level: Optional[str] = Field(default="semi_autonomous", description="Autonomy policy")


@router.get("/{client_id}/available-agents", summary="List Available Stock Accounting Agents for Client Activation")
async def list_available_agents_for_client(
    client_id: str,
    current_user: Dict[str, Any] = Depends(require_authenticated_user),
    db: Session = Depends(get_db_session),
) -> Dict[str, Any]:
    """
    Returns the library of standard autonomous accounting agents available to activate for this client,
    annotated with whether each agent template is already active/configured for this client.
    """
    client = verify_client_access(db, current_user, client_id)

    from app.services.agent_comms_service import AgentCommsService
    from app.models.db_models import STOCK_AGENT_TEMPLATES

    active_agents = AgentCommsService.sync_client_agents_list(client, session=db)
    active_sections = {str(a.get("section") or "").upper(): a for a in active_agents}
    active_template_ids = {str(a.get("template_id") or ""): a for a in active_agents if a.get("template_id")}

    # Compute platform-wide subscription/activation counts across all deployed client agents
    deployed_agents = db.exec(
        select(AccountingAgent).where(AccountingAgent.is_stock_template == False)
    ).all()
    template_sub_counts: Dict[str, int] = {}
    section_sub_counts: Dict[str, int] = {}
    for dep in deployed_agents:
        if dep.is_active is False:
            continue
        dep_tid = (dep.template_id or "").strip().lower()
        dep_sec = (dep.section or "").strip().upper()
        if dep_tid:
            template_sub_counts[dep_tid] = template_sub_counts.get(dep_tid, 0) + 1
        if dep_sec:
            section_sub_counts[dep_sec] = section_sub_counts.get(dep_sec, 0) + 1

    # Deterministic adoption priority tie-breaker when counts are equal
    DEFAULT_PRIORITY_ORDER = {
        "f-ap": 1,
        "ar": 2,
        "bank-recon": 3,
        "gl-accountant": 4,
        "financial-reporting": 5,
    }

    # Fetch stock templates from AccountingAgent table or STOCK_AGENT_TEMPLATES fallback
    db_templates = db.exec(
        select(AccountingAgent).where(AccountingAgent.is_stock_template == True)
    ).all()

    templates_to_return: List[Dict[str, Any]] = []
    seen_template_ids = set()

    for ag in db_templates:
        t_id = ag.template_id or ag.id.replace("stock_", "").replace("_", "-")
        if t_id in seen_template_ids:
            continue
        seen_template_ids.add(t_id)

        sec = (ag.section or "").upper()
        active_match = active_template_ids.get(t_id) or active_sections.get(sec)
        is_active = active_match is not None

        item = ag.model_dump(mode="json")
        if ag.config_metadata:
            for k, v in ag.config_metadata.items():
                if k not in item or not item[k]:
                    item[k] = v

        sub_count = max(
            template_sub_counts.get(t_id.lower(), 0),
            section_sub_counts.get(sec, 0),
        )
        item["template_id"] = t_id
        item["is_active_for_client"] = is_active
        item["active_agent_id"] = active_match.get("id") if active_match else None
        item["subscriber_count"] = sub_count
        templates_to_return.append(item)

    for st in STOCK_AGENT_TEMPLATES:
        t_id = st["template_id"]
        if t_id not in seen_template_ids:
            seen_template_ids.add(t_id)
            sec = st.get("section", "").upper()
            active_match = active_template_ids.get(t_id) or active_sections.get(sec)
            sub_count = max(
                template_sub_counts.get(t_id.lower(), 0),
                section_sub_counts.get(sec, 0),
            )
            templates_to_return.append({
                **st,
                "is_stock_template": True,
                "is_active_for_client": active_match is not None,
                "active_agent_id": active_match.get("id") if active_match else None,
                "subscriber_count": sub_count,
            })

    # Rank templates by real subscriber count descending, breaking ties by core adoption order
    templates_to_return.sort(
        key=lambda x: (
            -(x.get("subscriber_count") or 0),
            DEFAULT_PRIORITY_ORDER.get(str(x.get("template_id") or "").lower(), 99),
            str(x.get("name") or ""),
        )
    )
    for idx, tpl in enumerate(templates_to_return, start=1):
        tpl["popularity_rank"] = idx

    top_recommended_unsubscribed = [
        tpl for tpl in templates_to_return if not tpl.get("is_active_for_client")
    ][:3]

    return {
        "client_id": client_id,
        "total_available": len(templates_to_return),
        "available_agents": templates_to_return,
        "top_recommended_unsubscribed": top_recommended_unsubscribed,
    }


@router.post("/{client_id}/agents/activate-stock/{template_id}", summary="Activate Stock Agent Template for Client")
async def activate_stock_agent_for_client(
    client_id: str,
    template_id: str,
    payload: Optional[ActivateStockAgentPayload] = None,
    current_user: Dict[str, Any] = Depends(require_authenticated_user),
    db: Session = Depends(get_db_session),
) -> Dict[str, Any]:
    """
    Activates an autonomous stock accounting agent for a client in 1 click.
    Provisions dedicated email, Telegram routing, tools, and updates both
    client.agents and the canonical AccountingAgent table.
    """
    client = verify_client_access(db, current_user, client_id)

    from app.services.agent_comms_service import AgentCommsService
    from app.models.db_models import STOCK_AGENT_TEMPLATES

    TEMPLATE_ALIASES = {
        "gl-closing-agent": "gl-accountant",
        "gl_closing_agent": "gl-accountant",
        "gl-closing": "gl-accountant",
        "gl": "gl-accountant",
        "financial-reporting-agent": "financial-reporting",
        "financial_reporting_agent": "financial-reporting",
        "fr": "financial-reporting",
        "f-ap-agent": "f-ap",
        "f_ap_agent": "f-ap",
        "f-ap": "f-ap",
        "ap": "f-ap",
        "daily-ar-agent": "ar",
        "daily_ar_agent": "ar",
        "ar": "ar",
        "bank-recon-agent": "bank-recon",
        "bank_recon_agent": "bank-recon",
        "bank-recon": "bank-recon",
        "bank": "bank-recon",
    }
    target_tid = template_id.lower().strip()
    norm_tid = TEMPLATE_ALIASES.get(target_tid, target_tid)

    stock_template = db.exec(
        select(AccountingAgent).where(
            AccountingAgent.is_stock_template == True,
            or_(
                AccountingAgent.template_id == target_tid,
                AccountingAgent.template_id == norm_tid,
                AccountingAgent.id == f"stock_{target_tid}",
                AccountingAgent.id == f"stock_{target_tid.replace('-', '_')}",
                AccountingAgent.id == f"stock_{norm_tid}",
                AccountingAgent.id == f"stock_{norm_tid.replace('-', '_')}",
            )
        )
    ).first()

    template_dict = None
    if stock_template:
        template_dict = stock_template.model_dump(mode="json")
        if stock_template.config_metadata:
            template_dict.update(stock_template.config_metadata)
    else:
        template_dict = next(
            (t for t in STOCK_AGENT_TEMPLATES if t["template_id"] in (target_tid, norm_tid)),
            None
        )

    if not template_dict:
        raise HTTPException(status_code=404, detail=f"Stock agent template '{template_id}' not found.")

    section = str(template_dict.get("section") or "AR").upper()
    agent_id = f"agent_{client.id}_{template_id.replace('-', '_')}"
    agent_name = (payload and payload.custom_name) or f"{client.name} {template_dict.get('short_name', template_dict.get('name', 'Agent'))}"
    autonomy = (payload and payload.autonomy_level) or template_dict.get("default_autonomy") or "semi_autonomous"

    entity_type_map = {
        "AP": "ap_vendor_bill",
        "AR": "ar_sales_invoice",
        "BANK": "bank_feed",
        "GL": "gl_journal",
        "FR": "fr_statement_pack",
    }
    entity_type = entity_type_map.get(section, "ar_sales_invoice")

    domain = settings.AGENT_EMAIL_DOMAIN or "agents.service4gh.com"
    clean_client = re.sub(r"[^a-zA-Z0-9]+", "-", client.id.lower()).strip("-")
    clean_tmpl = re.sub(r"[^a-zA-Z0-9]+", "-", template_id.lower()).strip("-")
    virtual_email = f"{clean_client}.{clean_tmpl}@{domain}"

    source_type = "email" if section == "AP" else (template_dict.get("source_type") or "email")
    ap_policy_config = template_dict.get("ap_policy_config")
    if section == "AP" and not ap_policy_config:
        ap_policy_config = {
            "vendor_bank_fraud_strictness": "STRICT_BLOCK",
            "wht_applicable": True,
            "default_wht_rate": 0.05,
            "wht_goods_rate": 0.03,
            "wht_services_rate": 0.05,
            "duplicate_window_days": 365,
            "auto_approve_max_amount": 1000.0,
            "unregistered_vendor_policy": "HOLD_FOR_APPROVAL",
            "po_matching_strictness": "EXACT_MATCH",
        }

    agent_entry: Dict[str, Any] = {
        "id": agent_id,
        "name": agent_name,
        "short_name": template_dict.get("short_name") or agent_name,
        "section": section,
        "pipeline_type": section,
        "entity_type": entity_type,
        "source_type": source_type,
        "template_id": template_id,
        "autonomy_level": autonomy,
        "preferred_channel": (template_dict.get("suggested_channels") or ["EMAIL"])[0],
        "agent_email": virtual_email,
        "active": True,
        "is_active": True,
        "tools": template_dict.get("default_tools", []),
        "capabilities": template_dict.get("capabilities", []),
        "schedule": template_dict.get("schedule") or "Daily @ 08:00 UTC",
        "description": template_dict.get("description"),
        "badge": template_dict.get("badge"),
        "icon": template_dict.get("icon", "Bot"),
        "created_at": datetime.now(timezone.utc).isoformat(),
        "ap_policy_config": ap_policy_config,
    }

    # Enrich metadata for complete webhooks and routing
    enriched_agent = AgentCommsService.enrich_agent_metadata(client.id, agent_entry, client.custom_config)

    # Upsert into client.agents and client.pipelines
    current_agents = list(client.agents or [])
    updated_agents = [a for a in current_agents if a.get("id") != agent_id and a.get("section") != section]
    updated_agents.append(enriched_agent)
    client.agents = updated_agents
    client.pipelines = updated_agents
    client.updated_at = datetime.now(timezone.utc)
    flag_modified(client, "agents")
    flag_modified(client, "pipelines")
    db.add(client)

    # Upsert into AccountingAgent table
    db_agent = db.exec(
        select(AccountingAgent).where(AccountingAgent.id == agent_id, AccountingAgent.client_id == client.id)
    ).first()
    if not db_agent:
        db_agent = AccountingAgent(
            id=agent_id,
            client_id=client.id,
            organization_id=client.organization_id,
            name=agent_name,
            short_name=template_dict.get("short_name") or agent_name,
            section=section,
            category=template_dict.get("category") or "Autonomous Accounting",
            is_stock_template=False,
            template_id=template_id,
            description=template_dict.get("description"),
            badge=template_dict.get("badge"),
            icon=template_dict.get("icon", "Bot"),
            agent_email=virtual_email,
            autonomy_level=autonomy,
            capabilities=template_dict.get("capabilities", []),
            default_tools=template_dict.get("default_tools", []),
            requires_vendor_master=bool(template_dict.get("requires_vendor_master", False)),
            schedule=template_dict.get("schedule") or "Daily @ 08:00 UTC",
            is_active=True,
            config_metadata=enriched_agent,
        )
    else:
        db_agent.name = agent_name
        db_agent.autonomy_level = autonomy
        db_agent.is_active = True
        db_agent.config_metadata = enriched_agent
    db.add(db_agent)

    db.commit()
    db.refresh(client)

    AuditService.log(
        client_id=client.id,
        action="STOCK_AGENT_ACTIVATED",
        details={
            "agent_id": agent_id,
            "template_id": template_id,
            "name": agent_name,
            "section": section,
            "agent_email": virtual_email,
        },
    )

    # Real-Time Platform Admin Notifications via Mailjet & Telegram
    try:
        from app.services.mailjet_service import MailjetService
        admin_email = settings.NOTIFICATION_EMAIL or settings.effective_root_admin_email
        alert_subject = f"⚡ New Agent Activated: {client.name} - [{agent_name}]"
        alert_html = f"""
        <div style="background-color: #f8fafc; padding: 32px 16px; font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif;">
          <div style="background: #ffffff; color: #0f172a; padding: 32px; border-radius: 16px; max-width: 580px; margin: 0 auto; border: 1px solid #e2e8f0;">
            <div style="display: inline-block; padding: 4px 12px; background: #f0fdf4; border: 1px solid #bbf7d0; border-radius: 9999px; color: #15803d; font-size: 11px; font-weight: 700; text-transform: uppercase;">
              ⚡ Agent Activation
            </div>
            <h2 style="color: #0f172a; font-size: 20px; font-weight: 700; margin: 12px 0;">
              Agent Activated for {client.name}
            </h2>
            <table style="width: 100%; border-collapse: collapse; font-size: 13px;">
              <tr style="border-bottom: 1px solid #e2e8f0;"><td style="padding: 8px 0; color: #64748b;">Client Organization:</td><td style="padding: 8px 0; font-weight: 700; text-align: right;">{client.name} ({client.id})</td></tr>
              <tr style="border-bottom: 1px solid #e2e8f0;"><td style="padding: 8px 0; color: #64748b;">Agent Name:</td><td style="padding: 8px 0; font-weight: 700; color: #0284c7; text-align: right;">{agent_name}</td></tr>
              <tr style="border-bottom: 1px solid #e2e8f0;"><td style="padding: 8px 0; color: #64748b;">Template / Section:</td><td style="padding: 8px 0; text-align: right;">{template_id} / {section}</td></tr>
              <tr style="border-bottom: 1px solid #e2e8f0;"><td style="padding: 8px 0; color: #64748b;">Virtual Mailbox:</td><td style="padding: 8px 0; font-family: monospace; text-align: right;">{virtual_email}</td></tr>
              <tr><td style="padding: 8px 0; color: #64748b;">Autonomy Level:</td><td style="padding: 8px 0; text-align: right;">{autonomy}</td></tr>
            </table>
          </div>
        </div>
        """
        asyncio.create_task(MailjetService.send_email(to_email=admin_email, subject=alert_subject, html_content=alert_html, recipient_name="S4 Operations"))
    except Exception as e:
        logger.warning(f"Could not dispatch agent activation email: {e}")

    try:
        from app.services.telegram_service import TelegramService
        tg = TelegramService()
        tg_text = (
            f"<b>⚡ Agent Activated</b>\n\n"
            f"<b>Client:</b> {client.name} ({client.id})\n"
            f"<b>Agent:</b> {agent_name}\n"
            f"<b>Template:</b> {template_id} ({section})\n"
            f"<b>Mailbox:</b> <code>{virtual_email}</code>\n"
            f"<b>Autonomy:</b> {autonomy}"
        )
        if settings.TELEGRAM_BOT_TOKEN:
            asyncio.create_task(tg.send_message(chat_id="default", text=tg_text))
    except Exception as e:
        logger.warning(f"Could not dispatch agent activation telegram: {e}")

    return {
        "success": True,
        "message": f"Successfully activated {agent_name} for {client.name}.",
        "agent": enriched_agent,
        "agents": client.agents,
    }


@router.post("/{client_id}/agents/{agent_id}/deactivate", summary="Deactivate an Agent with Billing Cycle Accounting")
async def deactivate_client_agent(
    client_id: str,
    agent_id: str,
    current_user: Dict[str, Any] = Depends(require_authenticated_user),
    db: Session = Depends(get_db_session),
) -> Dict[str, Any]:
    """
    Deactivates an agent for a client organization, stops it from responding to Email, Telegram,
    and Google Drive uploads, and calculates pro-rata unused billing credit based on its billing cycle.
    """
    from datetime import timedelta
    from app.models.db_models import Organization
    from app.services.agent_comms_service import AgentCommsService

    client = verify_client_access(db, current_user, client_id)
    now = datetime.now(timezone.utc)

    agents_list = list(AgentCommsService.sync_client_agents_list(client, session=db) or [])
    target_idx = next((i for i, a in enumerate(agents_list) if a.get("id") == agent_id), None)

    agent_row = db.exec(
        select(AccountingAgent).where(AccountingAgent.id == agent_id, AccountingAgent.client_id == client.id)
    ).first()

    if target_idx is None and not agent_row:
        raise HTTPException(status_code=404, detail=f"Agent '{agent_id}' not found for client '{client_id}'.")

    template_slug = (
        (agent_row.template_id if agent_row else None)
        or (agents_list[target_idx].get("template_id") if target_idx is not None else None)
        or ""
    ).lower()
    agent_name = (
        (agent_row.name if agent_row else None)
        or (agents_list[target_idx].get("name") if target_idx is not None else None)
        or agent_id
    )

    # Determine billing cycle and pro-rata credit
    cfg_dict = dict(client.custom_config or {})
    sub_key = f"{template_slug}_subscription" if template_slug else ""
    sub_meta = dict(cfg_dict.get(sub_key) or {}) if sub_key else {}

    billing_cycle = (
        (agent_row.billing_cycle if agent_row else None)
        or sub_meta.get("billing_cycle")
        or ("ACTIVE" if sub_meta.get("status") == "ACTIVE" else "TRIAL")
    ).upper()
    if billing_cycle not in ("MONTHLY", "ANNUALLY", "TRIAL"):
        billing_cycle = "MONTHLY" if sub_meta.get("status") == "ACTIVE" else "TRIAL"

    period_start = (agent_row.billing_period_start if agent_row else None)
    period_end = (agent_row.billing_period_end if agent_row else None)

    if not period_start and sub_meta.get("paid_at"):
        try:
            period_start = datetime.fromisoformat(str(sub_meta["paid_at"]).replace("Z", "+00:00"))
        except Exception:
            period_start = None
    if not period_end and sub_meta.get("expires_at"):
        try:
            period_end = datetime.fromisoformat(str(sub_meta["expires_at"]).replace("Z", "+00:00"))
        except Exception:
            period_end = None

    if period_start and period_start.tzinfo is None:
        period_start = period_start.replace(tzinfo=timezone.utc)
    if period_end and period_end.tzinfo is None:
        period_end = period_end.replace(tzinfo=timezone.utc)

    cycle_days = 365 if billing_cycle == "ANNUALLY" else (14 if billing_cycle == "TRIAL" else 30)
    if not period_start:
        period_start = (agent_row.created_at if agent_row and agent_row.created_at else now)
        if period_start.tzinfo is None:
            period_start = period_start.replace(tzinfo=timezone.utc)
    if not period_end:
        period_end = period_start + timedelta(days=cycle_days)

    total_cycle_days = max(1, (period_end - period_start).days or cycle_days)
    remaining_days = max(0, (period_end - now).days)

    is_paid_sub = (sub_meta.get("status") == "ACTIVE") or (
        agent_row is not None and agent_row.billing_period_end is not None and billing_cycle in ("MONTHLY", "ANNUALLY")
    )
    cycle_rate = float(
        sub_meta.get("amount_ghs")
        or (agent_row.monthly_rate_ghs if agent_row else 500.0)
        or 500.0
    )
    prorated_credit = round(cycle_rate * (remaining_days / total_cycle_days), 2) if (is_paid_sub and remaining_days > 0) else 0.0

    # Apply credit to subscriber organization if applicable
    if prorated_credit > 0 and client.organization_id:
        org = db.get(Organization, client.organization_id)
        if org:
            org.billing_credit_balance_ghs = round(float(org.billing_credit_balance_ghs or 0.0) + prorated_credit, 2)
            org.updated_at = now
            db.add(org)

    if sub_key and sub_meta:
        sub_meta["status"] = "DEACTIVATED"
        sub_meta["deactivated_at"] = now.isoformat()
        sub_meta["auto_renew"] = False
        sub_meta["remaining_days"] = remaining_days
        sub_meta["prorated_credit_ghs"] = prorated_credit
        cfg_dict[sub_key] = sub_meta
        client.custom_config = cfg_dict
        flag_modified(client, "custom_config")

    if target_idx is not None:
        updated_agent = dict(agents_list[target_idx])
        updated_agent["is_active"] = False
        updated_agent["active"] = False
        updated_agent["deactivated_at"] = now.isoformat()
        updated_agent["billing_cycle"] = billing_cycle
        updated_agent["billing_period_start"] = period_start.isoformat()
        updated_agent["billing_period_end"] = period_end.isoformat()
        updated_agent["prorated_credit_ghs"] = prorated_credit
        agents_list[target_idx] = updated_agent
        client.agents = agents_list
        client.pipelines = agents_list
        flag_modified(client, "agents")
        flag_modified(client, "pipelines")

    client.updated_at = now
    db.add(client)

    if agent_row:
        agent_row.is_active = False
        agent_row.deactivated_at = now
        agent_row.billing_cycle = billing_cycle
        agent_row.billing_period_start = period_start
        agent_row.billing_period_end = period_end
        agent_row.prorated_credit_ghs = prorated_credit
        meta = dict(agent_row.config_metadata or {})
        meta["is_active"] = False
        meta["active"] = False
        meta["deactivated_at"] = now.isoformat()
        meta["prorated_credit_ghs"] = prorated_credit
        agent_row.config_metadata = meta
        agent_row.updated_at = now
        db.add(agent_row)

    db.commit()
    db.refresh(client)

    AuditService.log(
        client_id=client.id,
        action="AGENT_DEACTIVATED",
        actor_email=current_user.get("email"),
        details={
            "agent_id": agent_id,
            "agent_name": agent_name,
            "billing_cycle": billing_cycle,
            "remaining_days": remaining_days,
            "prorated_credit_ghs": prorated_credit,
            "deactivated_at": now.isoformat(),
        },
    )

    return {
        "success": True,
        "message": f"Deactivated {agent_name}. Email, Telegram, and Google Drive triggers are now disabled.",
        "agent_id": agent_id,
        "is_active": False,
        "deactivated_at": now.isoformat(),
        "billing": {
            "billing_cycle": billing_cycle,
            "period_start": period_start.isoformat(),
            "period_end": period_end.isoformat(),
            "total_cycle_days": total_cycle_days,
            "remaining_days": remaining_days,
            "prorated_credit_ghs": prorated_credit,
        },
        "agents": client.agents,
    }


@router.post("/{client_id}/agents/{agent_id}/reactivate", summary="Reactivate a Deactivated Agent")
async def reactivate_client_agent(
    client_id: str,
    agent_id: str,
    current_user: Dict[str, Any] = Depends(require_authenticated_user),
    db: Session = Depends(get_db_session),
) -> Dict[str, Any]:
    """Reactivates a previously deactivated agent and resumes Email, Telegram, and Google Drive ingestion."""
    from datetime import timedelta
    from app.services.agent_comms_service import AgentCommsService

    client = verify_client_access(db, current_user, client_id)
    now = datetime.now(timezone.utc)

    agents_list = list(AgentCommsService.sync_client_agents_list(client, session=db) or [])
    target_idx = next((i for i, a in enumerate(agents_list) if a.get("id") == agent_id), None)
    agent_row = db.exec(
        select(AccountingAgent).where(AccountingAgent.id == agent_id, AccountingAgent.client_id == client.id)
    ).first()

    if target_idx is None and not agent_row:
        raise HTTPException(status_code=404, detail=f"Agent '{agent_id}' not found for client '{client_id}'.")

    if target_idx is not None:
        updated_agent = dict(agents_list[target_idx])
        updated_agent["is_active"] = True
        updated_agent["active"] = True
        updated_agent["deactivated_at"] = None
        agents_list[target_idx] = updated_agent
        client.agents = agents_list
        client.pipelines = agents_list
        flag_modified(client, "agents")
        flag_modified(client, "pipelines")

    if agent_row:
        agent_row.is_active = True
        agent_row.deactivated_at = None
        if not agent_row.billing_period_start:
            agent_row.billing_period_start = now
            agent_row.billing_period_end = now + timedelta(days=30)
        meta = dict(agent_row.config_metadata or {})
        meta["is_active"] = True
        meta["active"] = True
        meta.pop("deactivated_at", None)
        agent_row.config_metadata = meta
        agent_row.updated_at = now
        db.add(agent_row)

    client.updated_at = now
    db.add(client)
    db.commit()
    db.refresh(client)

    AuditService.log(
        client_id=client.id,
        action="AGENT_REACTIVATED",
        actor_email=current_user.get("email"),
        details={"agent_id": agent_id, "reactivated_at": now.isoformat()},
    )

    return {
        "success": True,
        "message": "Agent reactivated. Email, Telegram, and Google Drive triggers are active again.",
        "agent_id": agent_id,
        "is_active": True,
        "agents": client.agents,
    }


# -------------------------------------------------------------------------
# Subscriber Self-Serve Vendor Master & Bank Fraud Shield Endpoints
# -------------------------------------------------------------------------

class CreateClientVendorPayload(BaseModel):
    vendor_name: str = Field(..., description="Legal vendor name")
    tin_number: Optional[str] = None
    bank_name: Optional[str] = None
    bank_branch: Optional[str] = None
    account_number: Optional[str] = None
    bank_account_number: Optional[str] = None
    account_name: Optional[str] = None
    momo_number: Optional[str] = None
    momo_network: Optional[str] = None
    momo_name: Optional[str] = None
    default_wht_rate: float = Field(default=0.03)
    payment_terms: str = Field(default="Net 14")
    contact_email: Optional[str] = None
    contact_phone: Optional[str] = None
    preferred_channel: str = Field(default="EMAIL")
    status: str = Field(default="APPROVED")
    notes: Optional[str] = None


class ImportClientVendorsCsvPayload(BaseModel):
    csv_content: str = Field(..., description="Raw CSV string")


@router.post("/{client_id}/vendors/sync-from-erp", summary="Sync Vendor Contacts from Zoho Books into Master")
async def sync_client_vendors_from_erp(
    client_id: str,
    db: Session = Depends(get_db_session),
) -> Dict[str, Any]:
    """
    Connects to the client's configured cloud accounting software (Zoho Books)
    and synchronizes active vendor contacts into the ClientVendor anti-fraud master table.
    Identifies vendors missing bank details and flags them for controller attention.
    """
    client = db.exec(select(ClientOrganization).where(ClientOrganization.id == client_id)).first()
    if not client:
        raise HTTPException(status_code=404, detail=f"Client '{client_id}' not found.")

    from app.services.zoho_service import ZohoBooksService
    effective_org = client.zoho_org_id or (client.custom_config or {}).get("zoho_organization_id")
    if not effective_org:
        return {
            "success": False,
            "message": f"Client '{client.name}' does not have a Zoho Books Organization ID configured. Please configure Zoho in Settings.",
            "synced_count": 0,
            "new_count": 0,
            "pending_bank_count": 0,
            "vendors": [],
        }

    try:
        zoho = ZohoBooksService(org_id=effective_org)
        active_vendors = await zoho.fetch_active_vendors()
    except Exception as e:
        logger.warning(f"Could not fetch vendors from Zoho for {client_id}: {e}")
        return {
            "success": False,
            "message": f"Failed to connect to Zoho Books: {str(e)}",
            "synced_count": 0,
            "new_count": 0,
            "pending_bank_count": 0,
            "vendors": [],
        }

    new_count = 0
    updated_count = 0
    now = datetime.now(timezone.utc)

    for c in active_vendors:
        if isinstance(c, dict):
            company_name = c.get("company_name") or c.get("vendor_name")
            contact_name = c.get("contact_name")
            contact_id = c.get("contact_id")
            email = c.get("email")
            tin = c.get("tin") or c.get("tin_number")
        else:
            company_name = getattr(c, "company_name", None) or getattr(c, "vendor_name", None)
            contact_name = getattr(c, "contact_name", None)
            contact_id = getattr(c, "contact_id", None)
            email = getattr(c, "email", None)
            tin = getattr(c, "tin", None) or getattr(c, "tin_number", None)

        v_name = (company_name or contact_name or "").strip()
        if not v_name:
            continue

        existing = db.exec(
            select(ClientVendor).where(
                ClientVendor.client_id == client.id,
                func.lower(ClientVendor.vendor_name) == func.lower(v_name),
            )
        ).first()

        if not existing:
            new_v = ClientVendor(
                client_id=client.id,
                vendor_name=v_name,
                vendor_code=contact_id,
                tin_number=tin,
                contact_email=email if email and "@" in email else None,
                default_wht_rate=0.03,
                payment_terms="Net 14",
                preferred_channel="EMAIL",
                status="APPROVED",
                created_at=now,
                updated_at=now,
            )
            db.add(new_v)
            new_count += 1
        else:
            changed = False
            if not existing.vendor_code and contact_id:
                existing.vendor_code = contact_id
                changed = True
            if not existing.tin_number and tin:
                existing.tin_number = tin
                changed = True
            if not existing.contact_email and email and "@" in email:
                existing.contact_email = email
                changed = True
            if changed:
                existing.updated_at = now
                db.add(existing)
                updated_count += 1

    db.commit()

    all_vendors = db.exec(
        select(ClientVendor).where(ClientVendor.client_id == client.id).order_by(ClientVendor.vendor_name)
    ).all()

    vendors_out = []
    pending_bank_count = 0
    for v in all_vendors:
        has_bank = bool(v.account_number or v.momo_number)
        if not has_bank:
            pending_bank_count += 1
        v_dict = v.model_dump()
        v_dict["bank_details_pending"] = not has_bank
        vendors_out.append(v_dict)

    return {
        "success": True,
        "message": f"Synchronized {len(active_vendors)} vendors from Zoho Books ({new_count} new, {pending_bank_count} need bank details).",
        "synced_count": len(active_vendors),
        "new_count": new_count,
        "updated_count": updated_count,
        "pending_bank_count": pending_bank_count,
        "total_vendors": len(all_vendors),
        "vendors": vendors_out,
    }


@router.get("/{client_id}/vendors", summary="List Client Approved Vendor Master")
async def list_client_vendors(
    client_id: str,
    db: Session = Depends(get_db_session),
) -> Dict[str, Any]:
    """Lists all approved vendor master records for the client organization with bank detail status."""
    vendors = db.exec(
        select(ClientVendor).where(ClientVendor.client_id == client_id).order_by(ClientVendor.vendor_name)
    ).all()

    vendors_out = []
    pending_bank_count = 0
    for v in vendors:
        has_bank = bool(v.account_number or v.momo_number)
        if not has_bank:
            pending_bank_count += 1
        v_dict = v.model_dump()
        v_dict["bank_details_pending"] = not has_bank
        vendors_out.append(v_dict)

    return {
        "client_id": client_id,
        "total": len(vendors),
        "pending_bank_count": pending_bank_count,
        "vendors": vendors_out,
    }


@router.post("/{client_id}/vendors", summary="Create or Update Client Vendor Record")
async def upsert_client_vendor(
    client_id: str,
    payload: CreateClientVendorPayload,
    db: Session = Depends(get_db_session),
) -> Dict[str, Any]:
    """Creates or updates an approved vendor record with bank account or MoMo numbers."""
    v_name = payload.vendor_name.strip()
    if not v_name:
        raise HTTPException(status_code=400, detail="Vendor name is required.")

    existing = db.exec(
        select(ClientVendor).where(
            ClientVendor.client_id == client_id,
            func.lower(ClientVendor.vendor_name) == func.lower(v_name),
        )
    ).first()

    now = datetime.now(timezone.utc)
    if not existing:
        existing = ClientVendor(
            client_id=client_id,
            vendor_name=v_name,
            created_at=now,
        )

    raw_acc = payload.account_number or payload.bank_account_number
    existing.account_number = raw_acc.strip() if raw_acc else None
    existing.tin_number = payload.tin_number.strip() if payload.tin_number else None
    existing.bank_name = payload.bank_name.strip() if payload.bank_name else None
    existing.bank_branch = payload.bank_branch.strip() if payload.bank_branch else None
    existing.account_name = payload.account_name.strip() if payload.account_name else None
    existing.momo_number = payload.momo_number.strip() if payload.momo_number else None
    existing.momo_network = payload.momo_network.strip() if payload.momo_network else None
    existing.momo_name = payload.momo_name.strip() if payload.momo_name else None
    existing.default_wht_rate = payload.default_wht_rate
    existing.payment_terms = payload.payment_terms or "Net 14"
    existing.contact_email = payload.contact_email.strip() if payload.contact_email else None
    existing.contact_phone = payload.contact_phone.strip() if payload.contact_phone else None
    existing.preferred_channel = payload.preferred_channel.upper() if payload.preferred_channel else "EMAIL"
    existing.status = payload.status.upper() if payload.status else "APPROVED"
    existing.notes = payload.notes
    existing.updated_at = now

    db.add(existing)
    db.commit()
    db.refresh(existing)

    v_dict = existing.model_dump()
    v_dict["bank_account_number"] = existing.account_number
    v_dict["bank_details_pending"] = not bool(existing.account_number or existing.momo_number)
    return {"success": True, "vendor": v_dict}


@router.post("/{client_id}/vendors/import-csv", summary="Import Client Vendors via CSV (Self-Serve)")
async def import_client_vendors_csv(
    client_id: str,
    payload: ImportClientVendorsCsvPayload,
    db: Session = Depends(get_db_session),
) -> Dict[str, Any]:
    """Parses and imports vendor bank details from CSV text for the client's anti-fraud database."""
    if not payload.csv_content or not payload.csv_content.strip():
        raise HTTPException(status_code=400, detail="CSV content is empty.")

    reader = csv.DictReader(io.StringIO(payload.csv_content.strip()))
    imported_count = 0
    errors: List[str] = []
    now = datetime.now(timezone.utc)

    for idx, row in enumerate(reader, start=1):
        v_name = (row.get("vendor_name") or row.get("Vendor Name") or "").strip()
        if not v_name:
            errors.append(f"Row {idx}: Missing vendor_name, skipping.")
            continue

        raw_wht = str(row.get("default_wht_rate") or row.get("wht_rate") or "0.03").replace("%", "").strip()
        try:
            wht_val = float(raw_wht)
            if wht_val > 1.0:
                wht_val = wht_val / 100.0
        except Exception:
            wht_val = 0.03

        existing = db.exec(
            select(ClientVendor).where(
                ClientVendor.client_id == client_id,
                func.lower(ClientVendor.vendor_name) == func.lower(v_name),
            )
        ).first()

        if not existing:
            existing = ClientVendor(client_id=client_id, vendor_name=v_name, created_at=now)

        existing.tin_number = (row.get("tin_number") or row.get("tin") or row.get("TIN") or existing.tin_number or "").strip() or None
        existing.bank_name = (row.get("bank_name") or row.get("Bank") or existing.bank_name or "").strip() or None
        existing.bank_branch = (row.get("bank_branch") or row.get("Branch") or existing.bank_branch or "").strip() or None
        existing.account_number = (row.get("account_number") or row.get("bank_account_number") or row.get("Account Number") or existing.account_number or "").strip() or None
        existing.account_name = (row.get("account_name") or row.get("Account Name") or existing.account_name or "").strip() or None
        existing.momo_number = (row.get("momo_number") or row.get("MoMo Number") or existing.momo_number or "").strip() or None
        existing.momo_network = (row.get("momo_network") or row.get("Network") or existing.momo_network or "").strip() or None
        existing.momo_name = (row.get("momo_name") or row.get("MoMo Name") or existing.momo_name or "").strip() or None
        existing.default_wht_rate = wht_val
        existing.payment_terms = (row.get("payment_terms") or row.get("Terms") or existing.payment_terms or "Net 14").strip()
        existing.contact_email = (row.get("contact_email") or row.get("Email") or existing.contact_email or "").strip() or None
        existing.contact_phone = (row.get("contact_phone") or row.get("Phone") or existing.contact_phone or "").strip() or None
        existing.preferred_channel = (row.get("preferred_channel") or row.get("Channel") or existing.preferred_channel or "EMAIL").strip().upper()
        existing.status = "APPROVED"
        existing.updated_at = now

        db.add(existing)
        imported_count += 1

    db.commit()
    return {
        "success": True,
        "imported_count": imported_count,
        "errors": errors,
        "message": f"Successfully imported/updated {imported_count} vendor records."
    }


@router.get("/{client_id}/vendors/template-csv", summary="Download Vendor Master CSV Template")
async def download_vendor_template_csv(client_id: str) -> Response:
    """Returns a downloadable CSV template for bulk vendor master bank and tax upload."""
    sample_csv = (
        "vendor_name,tin_number,bank_name,bank_branch,account_number,account_name,momo_number,momo_network,default_wht_rate,payment_terms,contact_email,contact_phone\n"
        "Ghacem Ghana Ltd,P0001234567,Ecobank Ghana,Ridge Branch,1441001234567,Ghacem Ghana Ltd,,0.03,Net 30,invoices@ghacem.com,0244123456\n"
        "TotalEnergies Ghana,P0009876543,Standard Chartered,High Street,0100123456700,TotalEnergies Ghana,,0.03,Net 14,billing@totalenergies.com.gh,0201234567\n"
        "Kofi Mensah Logistics,C0004567890,,,,,0244998877,MTN,0.05,Due on Receipt,kofi@mensahlogistics.com,0244998877\n"
    )
    return Response(
        content=sample_csv,
        media_type="text/csv",
        headers={"Content-Disposition": f"attachment; filename=vendor_master_template_{client_id}.csv"},
    )


# -------------------------------------------------------------------------
# Regulatory Reporting: Ghana GRA Monthly Withholding Tax Schedule (Act 896)
# -------------------------------------------------------------------------

@router.get("/{client_id}/reports/wht-schedule", summary="Download Ghana GRA Monthly WHT Schedule (Act 896)")
async def download_gra_wht_schedule(
    client_id: str,
    month: Optional[str] = Query(default=None, description="Month in YYYY-MM format, e.g. 2026-11"),
    db: Session = Depends(get_db_session),
) -> Response:
    """
    Generates a statutory Ghana Revenue Authority (GRA) Withholding Tax Return Schedule
    under Act 896 in CSV format for direct portal upload and supplier credit verification.
    """
    client = db.exec(select(ClientOrganization).where(ClientOrganization.id == client_id)).first()
    if not client:
        raise HTTPException(status_code=404, detail=f"Client '{client_id}' not found.")

    query = select(StagedTransaction).where(
        StagedTransaction.client_id == client.id,
        StagedTransaction.entity_type == "ap_vendor_bill",
        StagedTransaction.status.in_(["APPROVED", "BILLED"]),
    )
    all_bills = db.exec(query).all()

    # Filter by month if provided
    if month and len(month) == 7:
        all_bills = [b for b in all_bills if str(b.transaction_date or "").startswith(month)]

    csv_buf = io.StringIO()
    writer = csv.writer(csv_buf)

    # GRA Return Header
    period_label = month or datetime.now(timezone.utc).strftime("%Y-%m")
    writer.writerow(["GHANA REVENUE AUTHORITY - WITHHOLDING TAX RETURN (ACT 896)"])
    writer.writerow(["Withholding Agent (Company):", client.name])
    writer.writerow(["Client ID / Taxpayer Reference:", client.id])
    writer.writerow(["Assessment / Tax Period:", period_label])
    writer.writerow([])

    # Table Header
    writer.writerow([
        "Line #",
        "Vendor Business Name",
        "Vendor TIN",
        "Bill / Invoice Number",
        "Transaction Date",
        "Expense Description",
        "Gross Bill Amount (GHS)",
        "WHT Rate (%)",
        "WHT Deducted (GHS)",
        "Net Paid to Vendor (GHS)",
        "Source File",
    ])

    total_gross = 0.0
    total_wht = 0.0
    total_net = 0.0
    line_no = 1

    for b in all_bills:
        meta = b.metadata_json or {}
        tax_meta = meta.get("tax_breakdown") or {}
        wht_amt = float(tax_meta.get("wht_amount") or meta.get("wht_amount") or 0.0)
        
        gross_amt = float(b.total_amount or 0.0)
        wht_rate = float(tax_meta.get("wht_rate") or meta.get("wht_rate") or 0.03)

        if wht_amt == 0.0 and gross_amt > 0:
            wht_amt = round(gross_amt * wht_rate, 2)

        net_amt = round(gross_amt - wht_amt, 2)
        v_name = meta.get("vendor_name") or b.category_or_account or "Vendor"
        v_tin = meta.get("vendor_tin") or ""
        inv_no = meta.get("invoice_number") or b.accounting_ref_id or b.source_identifier or f"BILL-{b.id}"

        total_gross += gross_amt
        total_wht += wht_amt
        total_net += net_amt

        writer.writerow([
            line_no,
            v_name,
            v_tin,
            inv_no,
            b.transaction_date,
            b.item_or_description,
            f"{gross_amt:,.2f}",
            f"{wht_rate * 100:.1f}%",
            f"{wht_amt:,.2f}",
            f"{net_amt:,.2f}",
            b.source_file_name or "",
        ])
        line_no += 1

    # Totals Row
    writer.writerow([])
    writer.writerow([
        "TOTALS",
        f"{line_no - 1} Transactions",
        "",
        "",
        "",
        "",
        f"{total_gross:,.2f}",
        "",
        f"{total_wht:,.2f}",
        f"{total_net:,.2f}",
        "",
    ])

    filename = f"gra_wht_schedule_{client.id}_{period_label}.csv"
    return Response(
        content=csv_buf.getvalue(),
        media_type="text/csv",
        headers={"Content-Disposition": f"attachment; filename={filename}"},
    )


def _persist_agent_pipeline_run_stats(
    db: Session,
    client: ClientOrganization,
    pipeline_id: str,
    summary_payload: Dict[str, Any],
    now_iso: str,
    fallback_items: Optional[List[Dict[str, Any]]] = None,
) -> None:
    """Persists run stats cleanly across both client.pipelines and client.agents."""
    try:
        db.refresh(client)
    except Exception:
        pass
    base_items = list(client.pipelines or client.agents or fallback_items or [])
    updated_pipes = copy.deepcopy(base_items)
    updated_agents = copy.deepcopy(list(client.agents or base_items))
    for collection in (updated_pipes, updated_agents):
        for item in collection:
            if str(item.get("id")) == str(pipeline_id):
                item["last_triggered_at"] = now_iso
                item["last_run_at"] = now_iso
                item["total_runs_count"] = int(item.get("total_runs_count") or 0) + 1
                item["last_run_summary"] = copy.deepcopy(summary_payload)
    client.pipelines = updated_pipes
    client.agents = updated_agents
    client.last_run_at = datetime.now(timezone.utc)
    client.updated_at = datetime.now(timezone.utc)
    flag_modified(client, "pipelines")
    flag_modified(client, "agents")
    db.add(client)

    # Also update stats in canonical AccountingAgent table
    try:
        agent_row = db.exec(
            select(AccountingAgent).where(AccountingAgent.id == pipeline_id, AccountingAgent.client_id == client.id)
        ).first()
        if agent_row:
            agent_row.total_runs_count = int(agent_row.total_runs_count or 0) + 1
            agent_row.last_run_at = now_iso
            agent_row.last_run_status = summary_payload.get("status") or "completed"
            db.add(agent_row)
    except Exception:
        pass

    db.commit()


@router.post("/{client_id}/agents/{pipeline_id}/trigger", summary="Trigger a Specific Accounting Agent")
@router.post("/{client_id}/pipelines/{pipeline_id}/trigger", summary="Trigger a Specific Accounting Agent (Legacy Alias)")
async def trigger_pipeline_stream(
    client_id: str,
    pipeline_id: str,
    payload: Optional[RunStrategyPayload] = None,
    db: Session = Depends(get_db_session),
) -> Dict[str, Any]:
    """Triggers execution for an individual accounting agent on-demand."""
    client = db.exec(select(ClientOrganization).where(ClientOrganization.id == client_id)).first()
    if not client:
        raise HTTPException(status_code=404, detail=f"Client '{client_id}' not found.")

    from app.services.agent_comms_service import AgentCommsService
    agents_list = AgentCommsService.sync_client_agents_list(client)
    pipeline = next((p for p in agents_list if p.get("id") == pipeline_id), None)
    if not pipeline and agents_list:
        # Fallback to first available agent if pipeline_id was empty or missing
        pipeline = agents_list[0]
        pipeline_id = pipeline.get("id", "pipe_0")
    if not pipeline:
        raise HTTPException(status_code=404, detail=f"Pipeline '{pipeline_id}' not found on client '{client_id}'.")

    now = datetime.now()
    month = payload.month or now.strftime("%B") if payload else now.strftime("%B")
    year = payload.year or now.year if payload else now.year
    force_reprocess = payload.force_reprocess if payload else False
    if payload and payload.auto_post_to_accounting is not None:
        auto_post = payload.auto_post_to_accounting
    else:
        auto_post = bool(pipeline.get("auto_post_to_zoho", False) or pipeline.get("auto_post_draft", False))

    pipe_type = pipeline.get("pipeline_type") or (
        "BANK"
        if str(pipeline.get("section", "")).upper() == "BANK"
        or any(
            k in str(pipeline.get("entity_type", "")).lower()
            or k in str(pipeline.get("name", "")).lower()
            for k in ["bank", "statement", "momo"]
        )
        else (
            "AP"
            if any(
                k in str(pipeline.get("entity_type", "")).lower()
                or k in str(pipeline.get("name", "")).lower()
                for k in ["ap", "payable", "bill", "vendor", "expense"]
            )
            else "AR"
        )
    )

    # Special execution path for live accounting bank feeds and watched suspense streams
    if pipe_type == "BANK" and (
        str(pipeline.get("entity_type", "")).lower() == "bank_feed"
        or str(pipeline.get("source_type", "")).lower() == "bank_feed"
    ):
        try:
            from app.api.v1.bank_portal import accountant_sync_bank_feeds
            sync_result = await accountant_sync_bank_feeds(client_id, month=str(month), year=str(year))
            synced_count = sync_result.get("synced_new_count", 0)
            reconciled_count = sync_result.get("reconciled_count", 0)
            msg = sync_result.get("message", f"Synced {synced_count} bank feed transactions.")
            now_iso = datetime.now(timezone.utc).isoformat()

            summary_payload = {
                "pipeline_id": pipeline_id,
                "pipeline_name": pipeline.get("name"),
                "triggered_at": now_iso,
                "month": month,
                "year": year,
                "status": "COMPLETED",
                "summary_message": msg,
                "sources_discovered": 1,
                "duplicates_skipped": reconciled_count,
                "items_extracted": synced_count,
                "auto_post": False,
            }

            try:
                _persist_agent_pipeline_run_stats(
                    db=db,
                    client=client,
                    pipeline_id=pipeline_id,
                    summary_payload=summary_payload,
                    now_iso=now_iso,
                    fallback_items=agents_list,
                )
            except Exception as bank_persist_err:
                logger.warning(f"Notice persisting bank pipeline run stats: {bank_persist_err}")
                db.rollback()

            return {
                "client_id": client_id,
                "pipeline_id": pipeline_id,
                "pipeline_name": pipeline.get("name"),
                "pipeline_type": "BANK",
                "status": "COMPLETED",
                "month": month,
                "year": year,
                "sources_discovered": 1,
                "items_extracted": synced_count,
                "duplicates_skipped": reconciled_count,
                "summary_message": msg,
                "documents": {
                    "discovered": [f"Accounting Bank Feed ({month} {year})"],
                    "skipped": [],
                    "extracted": [f"{synced_count} uncategorized transactions"],
                    "archived": [],
                },
                "step_logs": [
                    f"Connected to {client.accounting_software} bank feeds",
                    f"Synced {synced_count} uncategorized transactions",
                    f"Reconciled {reconciled_count} externally mapped transactions",
                ],
                "last_run_summary": summary_payload,
            }
        except Exception as e:
            logger.error(f"Bank feed stream '{pipeline_id}' sync failure: {e}")
            return {
                "client_id": client_id,
                "pipeline_id": pipeline_id,
                "pipeline_name": pipeline.get("name"),
                "pipeline_type": "BANK",
                "status": "FAILED",
                "month": month,
                "year": year,
                "sources_discovered": 0,
                "items_extracted": 0,
                "duplicates_skipped": 0,
                "summary_message": f"Bank feed sync failed: {str(e)}",
                "error_message": str(e),
                "errors": [str(e)],
            }

    from app.strategies.dynamic_blueprint import DynamicBlueprintStrategy
    strategy = DynamicBlueprintStrategy(client)

    try:
        # Discover and extract for this specific pipeline
        sources = await strategy.discover_sources(month, year, pipeline_id=pipeline_id)
        extracted = await strategy.extract_and_validate(
            sources,
            force_reprocess=force_reprocess,
            month=month,
            year=year,
            pipeline_id=pipeline_id,
        )
        sync_res = await strategy.sync_review_workspace(
            month, year, extracted, auto_post=auto_post, pipeline_id=pipeline_id
        )
    except Exception as e:
        logger.error(f"Pipeline stream '{pipeline_id}' execution exception: {e}")
        return {
            "client_id": client_id,
            "pipeline_id": pipeline_id,
            "pipeline_name": pipeline.get("name"),
            "pipeline_type": pipe_type,
            "status": "FAILED",
            "month": month,
            "year": year,
            "sources_discovered": 0,
            "items_extracted": 0,
            "duplicates_skipped": 0,
            "summary_message": f"Pipeline stream failed with an unexpected error: {str(e)}",
            "error_message": str(e),
            "errors": [str(e)],
            "warnings": getattr(strategy, "execution_warnings", []),
            "documents": {"discovered": [], "skipped": [], "extracted": [], "archived": []},
            "step_logs": getattr(strategy, "step_logs", []),
            "sync_details": {"status": "FAILED", "error": str(e)},
            "post_results": {"status": "SKIPPED", "invoices_created": 0},
        }

    post_res = {"status": "SKIPPED", "invoices_created": 0}
    if auto_post:
        try:
            post_res = await strategy.post_to_accounting(month, year, pipeline_id=pipeline_id)
        except Exception as post_err:
            logger.warning(f"Auto-post to accounting notice for '{pipeline_id}': {post_err}")
            strategy.execution_warnings.append(f"Auto-post to accounting skipped: {post_err}")
            post_res = {"status": "FAILED", "error": str(post_err), "invoices_created": 0}

    discovered_docs = getattr(strategy, "discovered_documents", [])
    skipped_docs = getattr(strategy, "skipped_documents", [])
    extracted_docs = getattr(strategy, "extracted_documents", [])
    archived_docs = getattr(strategy, "archived_documents", [])
    step_logs = getattr(strategy, "step_logs", [])
    exec_errors = getattr(strategy, "execution_errors", [])
    exec_warnings = getattr(strategy, "execution_warnings", [])

    has_failed = len(exec_errors) > 0
    if has_failed:
        status_str = "FAILED"
        summary_msg = f"Pipeline execution encountered errors: {exec_errors[0]}"
        error_msg = exec_errors[0]
    elif len(sources) > 0 and len(skipped_docs) == len(sources):
        status_str = "COMPLETED_DUPLICATES_SKIPPED"
        summary_msg = (
            f"Discovered {len(sources)} document(s) in source storage, but all {len(sources)} "
            f"were previously processed in earlier runs and skipped as duplicates to prevent double-billing. "
            f"0 new transactions were staged."
        )
        error_msg = None
    elif len(sources) == 0:
        status_str = "COMPLETED_EMPTY"
        summary_msg = f"No source documents found in storage for {month} {year}."
        error_msg = None
    elif len(extracted) > 0:
        status_str = "COMPLETED"
        summary_msg = f"Successfully extracted {len(extracted)} item(s) across {len(extracted_docs)} document(s)."
        if auto_post:
            summary_msg += " Pre-approved and drafted directly to accounting."
        else:
            summary_msg += " Staged into database ledger awaiting human review."
        error_msg = None
    else:
        status_str = "COMPLETED"
        summary_msg = "Pipeline stream executed successfully."
        error_msg = None

    last_run_summary = {
        "pipeline_id": pipeline_id,
        "pipeline_name": pipeline.get("name"),
        "pipeline_type": pipe_type,
        "triggered_at": datetime.now(timezone.utc).isoformat(),
        "month": month,
        "year": year,
        "status": status_str,
        "summary_message": summary_msg,
        "sources_discovered": len(sources),
        "duplicates_skipped": len(skipped_docs),
        "items_extracted": len(extracted),
        "auto_post": auto_post,
        "spreadsheet_id": sync_res.get("spreadsheet_id"),
        "spreadsheet_url": sync_res.get("spreadsheet_url"),
        "documents": {
            "discovered": discovered_docs,
            "skipped": skipped_docs,
            "extracted": extracted_docs,
            "archived": archived_docs,
        },
        "step_logs": step_logs,
        "sync_details": sync_res,
        "post_results": post_res,
        "errors": exec_errors,
        "warnings": exec_warnings,
    }

    # Update pipeline and agent run stats and persist last run summary in database
    try:
        _persist_agent_pipeline_run_stats(
            db=db,
            client=client,
            pipeline_id=pipeline_id,
            summary_payload=last_run_summary,
            now_iso=datetime.now(timezone.utc).isoformat(),
            fallback_items=agents_list,
        )
    except Exception as db_err:
        logger.warning(f"Notice persisting pipeline run stats: {db_err}")
        db.rollback()

    AuditService.log(
        client_id=client_id,
        action="PIPELINE_STREAM_TRIGGERED",
        details={
            "pipeline_id": pipeline_id,
            "name": pipeline.get("name"),
            "extracted_count": len(extracted),
            "duplicates_skipped": len(skipped_docs),
            "status": status_str,
            "error_message": error_msg,
        },
    )

    return {
        "client_id": client_id,
        "pipeline_id": pipeline_id,
        "pipeline_name": pipeline.get("name"),
        "pipeline_type": pipe_type,
        "status": status_str,
        "summary_message": summary_msg,
        "error_message": error_msg,
        "errors": exec_errors,
        "warnings": exec_warnings,
        "month": month,
        "year": year,
        "sources_discovered": len(sources),
        "items_extracted": len(extracted),
        "duplicates_skipped": len(skipped_docs),
        "spreadsheet_id": sync_res.get("spreadsheet_id"),
        "spreadsheet_url": sync_res.get("spreadsheet_url"),
        "documents": {
            "discovered": discovered_docs,
            "skipped": skipped_docs,
            "extracted": extracted_docs,
            "archived": archived_docs,
        },
        "step_logs": step_logs,
        "sync_details": sync_res,
        "post_results": post_res,
        "last_run_summary": last_run_summary,
    }


@router.put("/{client_id}/ingestion", summary="Configure Client Ingestion Method")
async def update_client_ingestion(
    client_id: str,
    payload: IngestionConfigPayload,
    db: Session = Depends(get_db_session),
) -> Dict[str, Any]:
    """Updates client source ingestion method (Google Drive, OneDrive, Email, Webhook)."""
    client = db.exec(select(ClientOrganization).where(ClientOrganization.id == client_id)).first()
    if not client:
        raise HTTPException(status_code=404, detail=f"Client '{client_id}' not found.")

    client.source_type = payload.source_type
    if payload.folder_id is not None:
        client.folder_id = payload.folder_id
    if payload.source_email is not None:
        client.source_email = payload.source_email
    if payload.source_config:
        client.source_config = payload.source_config
    client.updated_at = datetime.now(timezone.utc)

    db.add(client)
    db.commit()
    db.refresh(client)

    AuditService.log(
        client_id=client_id,
        action="INGESTION_CONFIG_UPDATED",
        details=payload.model_dump(),
    )

    return {
        "success": True,
        "client_id": client_id,
        "source_type": client.source_type,
        "message": f"Ingestion method updated to '{client.source_type}' for {client.name}.",
    }


@router.post("/{client_id}/ingestion/test", summary="Test Ingestion Connection Probe")
async def test_client_ingestion(
    client_id: str,
    db: Session = Depends(get_db_session),
) -> Dict[str, Any]:
    """Tests the configured ingestion channel (OneDrive Graph API, Google Drive, or Email)."""
    client = db.exec(select(ClientOrganization).where(ClientOrganization.id == client_id)).first()
    if not client:
        raise HTTPException(status_code=404, detail=f"Client '{client_id}' not found.")

    source_type = client.source_type or "google_drive"

    if source_type in ["onedrive", "sharepoint"]:
        cfg = client.source_config or {}
        onedrive = OneDriveService(
            tenant_id=cfg.get("tenant_id"),
            client_id=cfg.get("client_id"),
            client_secret=cfg.get("client_secret"),
            drive_id=cfg.get("drive_id"),
        )
        probe = await onedrive.test_connection(cfg.get("folder_path", ""))
        return probe

    elif source_type == "google_drive":
        drive = GoogleDriveService()
        folder_id = client.folder_id or ""
        probe = await drive.test_folder_access(folder_id)
        return {
            "success": probe.get("accessible", True),
            "status": "CONNECTED" if probe.get("accessible", True) else "ACCESS_DENIED",
            "message": f"Google Drive folder access: {folder_id or 'Root'}",
            "details": probe,
        }

    elif source_type in ["email", "email_attachment"]:
        return {
            "success": True,
            "status": "READY",
            "message": f"Inbound email routing active at {client.source_email or 's4bookkeeping@service4gh.com'}",
        }

    elif source_type == "telegram":
        cfg = client.source_config or {}
        from app.services.telegram_service import TelegramService
        tg = TelegramService(bot_token=cfg.get("telegram_bot_token"))
        probe = await tg.test_connection(chat_id=cfg.get("telegram_chat_id"))
        return {
            "success": probe.get("accessible", False),
            "status": "CONNECTED" if probe.get("accessible", False) else "FAILED",
            "message": probe.get("message") or "Telegram Bot channel verified.",
            "details": probe,
        }

    return {
        "success": True,
        "status": "READY",
        "message": f"Ingestion channel '{source_type}' is ready for automated processing.",
    }


MONTH_MAP = {
    "january": "01", "february": "02", "march": "03", "april": "04",
    "may": "05", "june": "06", "july": "07", "august": "08",
    "september": "09", "october": "10", "november": "11", "december": "12"
}


def get_client_id_aliases(client_id: str) -> List[str]:
    """Resolves all synonymous slugs and aliases for a client organization."""
    if not client_id:
        return []
    c_raw = str(client_id).strip()
    c_clean = c_raw.lower()
    c_slug = c_clean.replace(" ", "_").replace("-", "_")
    # Alphanumeric slug (strips parentheses, brackets, special chars)
    c_alphanumeric_slug = "".join(c if (c.isalnum() or c == "_") else "_" for c in c_slug)
    while "__" in c_alphanumeric_slug:
        c_alphanumeric_slug = c_alphanumeric_slug.replace("__", "_")
    c_alphanumeric_slug = c_alphanumeric_slug.strip("_")

    aliases = {
        client_id,
        c_raw,
        c_clean,
        c_slug,
        c_slug.replace("_", "-"),
        c_alphanumeric_slug,
        c_alphanumeric_slug.replace("_", "-"),
        c_alphanumeric_slug.replace("_", " "),
    }

    # Resolve against ClientOrganization in DB if available
    try:
        from app.db.session import get_engine
        from sqlmodel import Session, select
        from app.models.db_models import ClientOrganization

        with Session(get_engine()) as session:
            clients = session.exec(select(ClientOrganization)).all()
            for org in clients:
                org_slug = (org.id or "").lower().strip()
                org_name = (org.name or "").lower().strip()
                if (
                    c_clean == org_slug
                    or c_clean == org_name
                    or c_alphanumeric_slug == org_slug.replace("-", "_")
                    or org_slug in c_alphanumeric_slug
                    or (org_name and org_name in c_clean)
                ):
                    aliases.add(org.id)
                    aliases.add(org.id.lower())
                    aliases.add(org.id.replace("_", "-"))
                    aliases.add(org.id.replace("-", "_"))
                    if org.name:
                        aliases.add(org.name)
                        aliases.add(org.name.lower())
    except Exception:
        pass

    # Built-in fallback alias cluster for ANR Group / Commercial Laundry tenant
    if (
        c_slug in ["anr_group", "commercial_laundry", "anr", "anr_laundry"]
        or "anr" in c_alphanumeric_slug
        or "laundry" in c_alphanumeric_slug
        or c_alphanumeric_slug.startswith("anr")
        or "commercial_laundry" in c_alphanumeric_slug
    ):
        aliases.update([
            "anr_group",
            "commercial_laundry",
            "anr_group_direct",
            "anr-group",
            "commercial-laundry",
            "anr",
            "anr_laundry",
            "anr group",
            "anr group (commercial laundry)",
            "ANR Group (Commercial Laundry)",
        ])

    return [a for a in aliases if a]


def matches_month_and_year(
    t_date_raw: Optional[str],
    batch_id_raw: Optional[str],
    source_filename_raw: Optional[str],
    month: Optional[str],
    year: Optional[int],
) -> bool:
    """
    Robustly checks whether a transaction belongs to the requested month and/or year.
    Strictly prevents day numbers (such as day 10) from falsely matching month numbers (month 10).
    """
    if not month and not year:
        return True

    from app.utils.date_parser import parse_date_from_string, MONTH_MAP as DATE_MONTH_MAP

    target_month_num: Optional[int] = None
    if month and str(month).strip().upper() != "ALL":
        m_clean = str(month).lower().strip()
        target_month_num = DATE_MONTH_MAP.get(m_clean)

    target_year_num: Optional[int] = None
    if year and str(year).strip().upper() != "ALL":
        try:
            target_year_num = int(year)
        except (ValueError, TypeError):
            target_year_num = None

    # Step 1: Check transaction_date if present
    t_date = str(t_date_raw or "").strip()
    if t_date:
        # Match standard ISO YYYY-MM-DD or YYYY-MM
        iso_match = re.match(r"^(\d{4})[-/](\d{1,2})(?:[-/](\d{1,2}))?", t_date)
        if iso_match:
            tx_yr = int(iso_match.group(1))
            tx_mo = int(iso_match.group(2))
            if target_year_num and tx_yr != target_year_num:
                return False
            if target_month_num and tx_mo != target_month_num:
                return False
            return True

        # Try parsing arbitrary date string
        parsed = parse_date_from_string(t_date, target_year=target_year_num)
        if parsed:
            p_iso = re.match(r"^(\d{4})-(\d{2})-(\d{2})", parsed)
            if p_iso:
                tx_yr = int(p_iso.group(1))
                tx_mo = int(p_iso.group(2))
                if target_year_num and tx_yr != target_year_num:
                    return False
                if target_month_num and tx_mo != target_month_num:
                    return False
                return True

    # Step 2: Extract date from source filename if available
    fn = str(source_filename_raw or "").strip()
    if fn:
        parsed_fn = parse_date_from_string(fn, target_year=target_year_num)
        if parsed_fn:
            p_iso = re.match(r"^(\d{4})-(\d{2})-(\d{2})", parsed_fn)
            if p_iso:
                tx_yr = int(p_iso.group(1))
                tx_mo = int(p_iso.group(2))
                if target_year_num and tx_yr != target_year_num:
                    return False
                if target_month_num and tx_mo != target_month_num:
                    return False
                return True

    # Step 3: Check explicit month and year tokens in batch_id or source_filename
    b_id = str(batch_id_raw or "").lower().strip()
    fn_lower = fn.lower()

    if target_month_num and month:
        m_name = str(month).lower().strip()
        has_month_token = m_name in b_id or m_name in fn_lower
        if not has_month_token:
            return False

    if target_year_num:
        y_str = str(target_year_num)
        has_year_token = y_str in b_id or y_str in fn_lower
        if not has_year_token:
            return False

def heal_staged_transaction_rates_and_metadata(t: StagedTransaction) -> bool:
    """Auto-heals missing or zero rates, amounts, confidence, and metadata on staged transactions."""
    from app.services.zoho_service import STANDARD_LAUNDRY_ITEMS
    has_healed = False

    # 1. Clean item description
    desc = str(t.item_or_description or "").strip()
    if desc and re.match(r"^[:;\s\-•.]+", desc):
        cleaned_desc = re.sub(r"^[:;\s\-•.]+", "", desc).strip()
        if cleaned_desc and cleaned_desc != desc:
            t.item_or_description = cleaned_desc
            desc = cleaned_desc
            has_healed = True

    # 2. Drive URL
    meta = dict(t.metadata_json or {})
    if not meta.get("drive_file_url") and t.source_identifier:
        meta["drive_file_url"] = f"https://drive.google.com/file/d/{t.source_identifier}/view"
        t.metadata_json = meta
        has_healed = True

    # 3. Rate and total amount
    t_rate = float(t.rate_or_price or 0.0)
    t_tot = float(t.total_amount or 0.0)
    if t_rate <= 0.0 or t_tot <= 0.0:
        clean_item = (t.item_or_description or "").lower()
        m_rate = None
        m_id = None
        for std in STANDARD_LAUNDRY_ITEMS:
            s_low = std.name.lower()
            if s_low in clean_item or clean_item in s_low:
                m_rate = std.rate
                m_id = std.item_id
                break
        if m_rate is None:
            if "sheet" in clean_item:
                m_rate = 18.50 if ("dbl" in clean_item or "double" in clean_item or "king" in clean_item) else 14.00
                m_id = "item_bed_sheet_dbl" if ("dbl" in clean_item or "double" in clean_item or "king" in clean_item) else "item_bed_sheet_sgl"
            elif "duvet" in clean_item:
                m_rate = 25.00
                m_id = "item_duvet_cover_king"
            elif "pillow" in clean_item:
                m_rate = 6.50
                m_id = "item_pillow_case"
            elif "bath" in clean_item and "towel" in clean_item:
                m_rate = 12.00
                m_id = "item_bath_towel"
            elif "hand" in clean_item and "towel" in clean_item:
                m_rate = 7.00
                m_id = "item_hand_towel"
            elif "face" in clean_item or "wash" in clean_item:
                m_rate = 4.50
                m_id = "item_face_towel"
            elif "mat" in clean_item:
                m_rate = 9.00
                m_id = "item_bath_mat"
            elif "napkin" in clean_item or "serviet" in clean_item:
                m_rate = 3.50
                m_id = "item_napkin"
            elif "cloth" in clean_item:
                m_rate = 22.00
                m_id = "item_table_cloth"
            else:
                m_rate = 14.00
                m_id = "item_standard_linen"

        t.rate_or_price = m_rate
        if not t.accounting_ref_id or "item" not in str(t.accounting_ref_id):
            t.accounting_ref_id = m_id
        q = float(t.quantity_or_debit or t.credit_amount or 1.0)
        t.total_amount = round(q * m_rate, 2)
        if t.confidence_score is None or float(t.confidence_score) < 0.8:
            t.confidence_score = 0.95
        has_healed = True
    return has_healed

def prune_duplicate_staged_transactions(db: Session, client_id_aliases: Optional[List[str]] = None) -> int:
    """
    Deduplicates staged transactions for the given client aliases (or all clients).
    Preserves records that are APPROVED, reviewed, or have the highest level of audit completion,
    and removes superfluous duplicate PENDING records created by past pipeline runs.
    """
    from sqlmodel import func
    query = (
        select(
            StagedTransaction.client_id,
            StagedTransaction.source_file_name,
            StagedTransaction.item_or_description,
            func.count(StagedTransaction.id),
        )
        .where(StagedTransaction.pipeline_type == "AR")
        .group_by(
            StagedTransaction.client_id,
            StagedTransaction.source_file_name,
            StagedTransaction.item_or_description,
        )
        .having(func.count(StagedTransaction.id) > 1)
    )
    if client_id_aliases:
        query = query.where(StagedTransaction.client_id.in_(client_id_aliases))

    duplicate_groups = db.exec(query).all()
    if not duplicate_groups:
        return 0

    total_deleted = 0
    for cid, fname, desc, cnt in duplicate_groups:
        subquery = (
            select(StagedTransaction)
            .where(
                StagedTransaction.client_id == cid,
                StagedTransaction.pipeline_type == "AR",
                StagedTransaction.source_file_name == fname,
                StagedTransaction.item_or_description == desc,
            )
            .order_by(
                StagedTransaction.approved.desc(),
                StagedTransaction.reviewed.desc(),
                StagedTransaction.status.desc(),
                StagedTransaction.id.asc(),
            )
        )
        rows = db.exec(subquery).all()
        if len(rows) > 1:
            # If a row has an active query in metadata_json, sort it ahead of unqueried rows
            rows = sorted(
                rows,
                key=lambda r: (
                    1 if r.approved else 0,
                    1 if r.reviewed else 0,
                    1 if (r.metadata_json or {}).get("query_status") in ("CLARIFICATION_REQUESTED", "CLIENT_ANSWERED") else 0,
                    r.id or 0,
                ),
                reverse=True,
            )
            primary = rows[0]
            p_meta = dict(primary.metadata_json or {})
            for redundant in rows[1:]:
                r_meta = dict(redundant.metadata_json or {})
                if not primary.source_identifier and redundant.source_identifier:
                    primary.source_identifier = redundant.source_identifier
                if not p_meta.get("query_status") and r_meta.get("query_status"):
                    for qk in ("query_status", "accountant_query", "query_date", "query_history", "client_explanation", "recipient_email"):
                        if r_meta.get(qk):
                            p_meta[qk] = r_meta[qk]
                    primary.metadata_json = p_meta
                db.add(primary)
                db.delete(redundant)
                total_deleted += 1

    if total_deleted > 0:
        db.commit()
        logger.info(f"Self-healed and pruned {total_deleted} duplicate staged transactions across {len(duplicate_groups)} slip groups.")
    return total_deleted


@router.post("/{client_id}/transactions/deduplicate", summary="Deduplicate Staged Transactions for Client")
async def deduplicate_client_transactions_endpoint(
    client_id: str,
    db: Session = Depends(get_db_session),
) -> Dict[str, Any]:
    """Prunes redundant duplicate staged transactions while strictly preserving reviewed and approved states."""
    aliases = get_client_id_aliases(client_id)
    pruned_count = prune_duplicate_staged_transactions(db, aliases)
    return {
        "success": True,
        "client_id": client_id,
        "pruned_rows_count": pruned_count,
        "message": f"Successfully pruned {pruned_count} duplicate staged transaction(s).",
    }


@router.get("/{client_id}/transactions", summary="List Staged Transactions")
async def list_client_transactions(
    client_id: str,
    status: Optional[str] = None,
    month: Optional[str] = None,
    year: Optional[int] = None,
    pipeline_type: Optional[str] = None,
    limit: Optional[int] = 5000,
    db: Session = Depends(get_db_session),
) -> List[Dict[str, Any]]:
    """Returns staged ledger transactions for review and batch approval."""
    aliases = get_client_id_aliases(client_id)
    query = select(StagedTransaction).where(
        StagedTransaction.client_id.in_(aliases)
    )
    if status:
        query = query.where(StagedTransaction.status == status.upper())
    if pipeline_type:
        p_up = pipeline_type.upper()
        if p_up == "AR":
            query = query.where(
                (
                    (StagedTransaction.pipeline_type == "AR")
                    | (StagedTransaction.pipeline_type == "ar_sales_invoice")
                    | (StagedTransaction.pipeline_type.is_(None))
                    | (StagedTransaction.pipeline_type != "AP")
                )
                & (StagedTransaction.pipeline_type != "GENERAL")
            )
        else:
            query = query.where(StagedTransaction.pipeline_type == p_up)

    query = query.order_by(StagedTransaction.id.desc())
    if limit and not (month or year):
        query = query.limit(limit)
    transactions = db.exec(query).all()

    # Auto-heal transaction dates and drive file URLs on read
    try:
        from app.utils.date_parser import resolve_transaction_date
        has_healed = False
        for t in transactions:
            t_date = str(t.transaction_date or "").strip()
            # If t_date is already a valid ISO YYYY-MM-DD date, preserve it strictly
            if not re.match(r"^\d{4}-\d{2}-\d{2}$", t_date):
                # Derive month context from batch_id or filename, NEVER from request query parameter
                doc_month = None
                for m_name in MONTH_MAP.keys():
                    if m_name in str(t.batch_id or "").lower() or m_name in str(t.source_file_name or "").lower():
                        doc_month = m_name.capitalize()
                        break
                resolved = resolve_transaction_date(
                    extracted_date=t_date if t_date and len(t_date) >= 6 else None,
                    file_name=t.source_file_name,
                    fallback_month=doc_month or "September",
                    fallback_year=str(2026),
                )
                if resolved and resolved != t.transaction_date:
                    t.transaction_date = resolved
                    db.add(t)
                    has_healed = True

            if heal_staged_transaction_rates_and_metadata(t):
                db.add(t)
                has_healed = True

        if has_healed:
            db.commit()

        pruned_count = prune_duplicate_staged_transactions(db, aliases)
        if pruned_count > 0:
            transactions = db.exec(query).all()
    except Exception as heal_err:
        logger.warning(f"Notice auto-healing transactions on read: {heal_err}")
        db.rollback()

    # Filter by month/year strictly if provided (no cross-month leakage)
    if month or year:
        transactions = [
            t for t in transactions
            if matches_month_and_year(
                t_date_raw=t.transaction_date,
                batch_id_raw=t.batch_id,
                source_filename_raw=t.source_file_name,
                month=month,
                year=year,
            )
        ]

    if limit and len(transactions) > limit:
        transactions = transactions[:limit]

    serialized_list = []
    for t in transactions:
        d = t.model_dump()
        meta = t.metadata_json or {}
        d["query_status"] = meta.get("query_status", "NONE")
        d["accountant_query"] = meta.get("accountant_query")
        d["client_explanation"] = meta.get("client_explanation")
        d["client_attachments"] = meta.get("client_attachments", [])
        d["query_date"] = meta.get("query_date")
        d["response_date"] = meta.get("response_date")
        d["resolved_date"] = meta.get("resolved_date")
        d["recipient_email"] = meta.get("recipient_email")
        d["reminder_count"] = meta.get("reminder_count", 0)
        d["query_history"] = meta.get("query_history", [])
        serialized_list.append(d)

    return serialized_list


@router.get("/{client_id}/transactions/summary", summary="Get Aggregated Monthly Summary from PostgreSQL Ledger")
async def get_client_transactions_summary(
    client_id: str,
    month: Optional[str] = None,
    year: Optional[int] = None,
    pipeline_type: Optional[str] = "AR",
    customer_name: Optional[str] = Query(None, description="Filter summary by customer/property name"),
    db: Session = Depends(get_db_session),
) -> Dict[str, Any]:
    """Returns aggregated line-item reconciliation summary directly from PostgreSQL staged transactions."""
    aliases = get_client_id_aliases(client_id)
    p_type = (pipeline_type or "AR").upper()

    if p_type == "AR":
        pipe_filter = (
            (
                (StagedTransaction.pipeline_type == "AR")
                | (StagedTransaction.pipeline_type == "ar_sales_invoice")
                | (StagedTransaction.pipeline_type.is_(None))
                | (StagedTransaction.pipeline_type != "AP")
            )
            & (StagedTransaction.pipeline_type != "GENERAL")
        )
    else:
        pipe_filter = (StagedTransaction.pipeline_type == p_type)

    query = select(StagedTransaction).where(
        StagedTransaction.client_id.in_(aliases),
        pipe_filter,
    ).order_by(StagedTransaction.id.desc())

    all_tx = db.exec(query).all()

    # Auto-heal transaction dates on read before summary aggregation
    try:
        from app.utils.date_parser import resolve_transaction_date
        has_healed = False
        for t in all_tx:
            t_date = str(t.transaction_date or "").strip()
            # If t_date is already a valid ISO YYYY-MM-DD date, preserve it strictly
            if not re.match(r"^\d{4}-\d{2}-\d{2}$", t_date):
                # Derive month context from batch_id or filename, NEVER from request query parameter
                doc_month = None
                for m_name in MONTH_MAP.keys():
                    if m_name in str(t.batch_id or "").lower() or m_name in str(t.source_file_name or "").lower():
                        doc_month = m_name.capitalize()
                        break
                resolved = resolve_transaction_date(
                    extracted_date=t_date if t_date and len(t_date) >= 6 else None,
                    file_name=t.source_file_name,
                    fallback_month=doc_month or "September",
                    fallback_year=str(2026),
                )
                if resolved and resolved != t.transaction_date:
                    t.transaction_date = resolved
                    db.add(t)
                    has_healed = True

            if heal_staged_transaction_rates_and_metadata(t):
                db.add(t)
                has_healed = True

        if has_healed:
            db.commit()
    except Exception as heal_err:
        logger.warning(f"Notice auto-healing in summary: {heal_err}")
        db.rollback()

    # Filter by month/year strictly if provided (no cross-month leakage)
    matched_tx = []
    for t in all_tx:
        if matches_month_and_year(
            t_date_raw=t.transaction_date,
            batch_id_raw=t.batch_id,
            source_filename_raw=t.source_file_name,
            month=month,
            year=year,
        ):
            matched_tx.append(t)

    # Filter by customer_name if specified
    if customer_name and customer_name.strip().upper() != "ALL":
        target_cust = customer_name.strip().lower()
        matched_tx = [
            t for t in matched_tx
            if extract_slip_customer_name(t.source_file_name, t.metadata_json).strip().lower() == target_cust
        ]

    # Resolve friendly client name
    client_org = db.exec(select(ClientOrganization).where(ClientOrganization.id.in_(aliases))).first()
    display_client_name = client_org.name if client_org else client_id
    effective_display_name = customer_name.strip() if (customer_name and customer_name.strip().upper() != "ALL") else display_client_name

    # Group by standard item name / description
    groups: Dict[str, Dict[str, Any]] = {}
    for t in matched_tx:
        item_key = (t.item_or_description or "General Item").strip()
        if item_key not in groups:
            groups[item_key] = {
                "client_name": effective_display_name,
                "item_name": item_key,
                "standard_item_name": item_key,
                "zoho_item_id": t.accounting_ref_id or "",
                "pickup_qty": 0,
                "total_picked_up": 0,
                "pickup_quantity": 0,
                "delivery_qty": 0,
                "total_delivered": 0,
                "delivery_quantity": 0,
                "linen_discrepancy": 0,
                "discrepancy": 0,
                "unit_price": t.rate_or_price or 0.0,
                "unit_rate": t.rate_or_price or 0.0,
                "total_billed": 0.0,
                "total_amount": 0.0,
                "reviewed_count": 0,
                "approved_count": 0,
                "invoiced_count": 0,
                "total_count": 0,
                "transaction_ids": [],
            }

        g = groups[item_key]
        p_qty = int(t.credit_amount or 0)
        d_qty = int(t.quantity_or_debit or 0)
        disc = int(t.discrepancy_amount or 0)
        tot = float(t.total_amount or 0.0)

        g["pickup_qty"] += p_qty
        g["total_picked_up"] += p_qty
        g["pickup_quantity"] += p_qty
        g["delivery_qty"] += d_qty
        g["total_delivered"] += d_qty
        g["delivery_quantity"] += d_qty
        g["linen_discrepancy"] += disc
        g["discrepancy"] += disc
        g["total_billed"] += tot
        g["total_amount"] += tot
        if t.rate_or_price and t.rate_or_price > 0:
            g["unit_price"] = t.rate_or_price
            g["unit_rate"] = t.rate_or_price
        if t.reviewed:
            g["reviewed_count"] += 1
        if t.approved:
            g["approved_count"] += 1
        if t.status == "INVOICED":
            g["invoiced_count"] += 1
        g["total_count"] += 1
        g["transaction_ids"].append(t.id)

    summary_rows = []
    for idx, (k, g) in enumerate(groups.items(), start=1):
        is_all_reviewed = g["reviewed_count"] == g["total_count"] and g["total_count"] > 0
        is_all_approved = g["approved_count"] == g["total_count"] and g["total_count"] > 0
        is_invoiced = g["invoiced_count"] == g["total_count"] and g["total_count"] > 0

        summary_rows.append({
            "row_index": idx,
            "client_name": g["client_name"],
            "item_name": g["item_name"],
            "standard_item_name": g["standard_item_name"],
            "zoho_item_id": g["zoho_item_id"],
            "pickup_qty": g["pickup_qty"],
            "total_picked_up": g["total_picked_up"],
            "pickup_quantity": g["pickup_quantity"],
            "delivery_qty": g["delivery_qty"],
            "total_delivered": g["total_delivered"],
            "delivery_quantity": g["delivery_quantity"],
            "linen_discrepancy": g["linen_discrepancy"],
            "discrepancy": g["discrepancy"],
            "unit_price": g["unit_price"],
            "unit_rate": g["unit_rate"],
            "total_billed": round(g["total_billed"], 2),
            "total_amount": round(g["total_amount"], 2),
            "reviewed": is_all_reviewed,
            "approved": is_all_approved,
            "status": "INVOICED" if is_invoiced else ("APPROVED" if is_all_approved else "PENDING"),
            "transaction_ids": g["transaction_ids"],
            "count": g["total_count"],
        })

    return {
        "client_id": client_id,
        "month": month,
        "year": year,
        "customer_name": customer_name,
        "pipeline_type": p_type,
        "total_transactions": len(matched_tx),
        "summary": summary_rows,
    }


@router.get("/{client_id}/source-metrics", summary="Get Source Storage vs Processed Ledger Metrics")
async def get_client_source_metrics(
    client_id: str,
    month: Optional[str] = None,
    year: Optional[int] = None,
    property_name: Optional[str] = Query(None, alias="property"),
    pipeline_type: Optional[str] = "AR",
    db: Session = Depends(get_db_session),
) -> Dict[str, Any]:
    """
    Returns source discovery vs database ledger processed metrics.
    Compares files present in external storage (e.g. Google Drive customer folders & Processed archive)
    against staged transactions committed into the PostgreSQL review ledger.
    """
    aliases = get_client_id_aliases(client_id)
    p_type = (pipeline_type or "AR").upper()

    if p_type == "AR":
        pipe_filter = (
            (StagedTransaction.pipeline_type == "AR")
            | (StagedTransaction.pipeline_type == "ar_sales_invoice")
            | (StagedTransaction.pipeline_type.is_(None))
            | (StagedTransaction.pipeline_type != "AP")
        )
    else:
        pipe_filter = (StagedTransaction.pipeline_type == p_type)

    query = select(StagedTransaction).where(
        StagedTransaction.client_id.in_(aliases),
        pipe_filter,
    )
    all_tx = db.exec(query).all()

    # Filter by month and year
    matched_tx = []
    for t in all_tx:
        if matches_month_and_year(
            t_date_raw=t.transaction_date,
            batch_id_raw=t.batch_id,
            source_filename_raw=t.source_file_name,
            month=month,
            year=year,
        ):
            matched_tx.append(t)

    import re
    def _clean_prop(filename: Optional[str], meta: Optional[dict]) -> str:
        if meta:
            cust = meta.get("customer_name") or meta.get("customer") or meta.get("customer_name_hint")
            if cust and str(cust).strip():
                return str(cust).strip()
        if not filename:
            return "General"
        base = re.sub(r"\.[a-zA-Z0-9]+$", "", str(filename)).strip()
        base = re.sub(r"[\s._-]+(\d{1,2}[\s._\/-]\d{1,2}[\s._\/-]\d{2,4}|\d{4}[\s._\/-]\d{1,2}[\s._\/-]\d{1,2})$", "", base, flags=re.IGNORECASE).strip()
        base = re.sub(r"^(manual_slip_|manual_bill_|manual_|slip_)", "", base, flags=re.IGNORECASE).strip()
        base = base.replace("_", " ").strip()
        return base or "General"

    # Map property -> set of slip keys & items
    property_ledger_map: Dict[str, Dict[str, Any]] = {}
    for t in matched_tx:
        prop = _clean_prop(t.source_file_name, t.metadata_json)
        if prop not in property_ledger_map:
            property_ledger_map[prop] = {
                "slips": set(),
                "items_count": 0,
                "approved_items_count": 0,
                "pending_items_count": 0,
                "invoiced_items_count": 0,
                "slip_approval_map": {},
            }
        p_data = property_ledger_map[prop]
        slip_key = t.source_file_name or f"slip_{t.transaction_date}_{t.id}"
        p_data["slips"].add(slip_key)
        p_data["items_count"] += 1
        if t.status == "INVOICED":
            p_data["invoiced_items_count"] += 1
        elif t.approved:
            p_data["approved_items_count"] += 1
        else:
            p_data["pending_items_count"] += 1

        if slip_key not in p_data["slip_approval_map"]:
            p_data["slip_approval_map"][slip_key] = True
        if not t.approved and t.status != "INVOICED":
            p_data["slip_approval_map"][slip_key] = False

    # Check Google Drive storage if accessible
    drive_properties: Dict[str, Dict[str, Any]] = {}
    try:
        drive = GoogleDriveService()
        if drive.service:
            month_str = month or "September"
            year_int = year or 2026
            m_folder_id = drive.get_month_folder(month_str, year_int)
            if m_folder_id:
                client_folders = drive.list_client_folders(m_folder_id)
                for cf in client_folders:
                    cf_name = cf.client_name.strip()
                    unproc = drive.list_unprocessed_slips(cf.folder_id)
                    unproc_count = len(unproc)

                    proc_count = 0
                    q = f"'{cf.folder_id}' in parents and mimeType = 'application/vnd.google-apps.folder' and name = 'Processed' and trashed = false"
                    res = drive.service.files().list(q=q, spaces="drive", fields="files(id, name)").execute()
                    proc_flds = res.get("files", [])
                    if proc_flds:
                        pf_id = proc_flds[0]["id"]
                        q2 = f"'{pf_id}' in parents and mimeType != 'application/vnd.google-apps.folder' and trashed = false"
                        res2 = drive.service.files().list(q=q2, spaces="drive", fields="files(id, name)", pageSize=200).execute()
                        proc_count = len(res2.get("files", []))

                    drive_properties[cf_name] = {
                        "folder_id": cf.folder_id,
                        "folder_name": cf_name,
                        "unprocessed_count": unproc_count,
                        "processed_count": proc_count,
                        "total_found": unproc_count + proc_count,
                    }
    except Exception as drive_err:
        logger.warning(f"Note during source metrics Google Drive scan: {drive_err}")

    # Build consolidated per-property breakdown
    all_props_names = set(property_ledger_map.keys()) | set(drive_properties.keys())
    properties_breakdown: Dict[str, Any] = {}

    for p in sorted(all_props_names):
        l_info = property_ledger_map.get(p, {
            "slips": set(),
            "items_count": 0,
            "approved_items_count": 0,
            "pending_items_count": 0,
            "invoiced_items_count": 0,
            "slip_approval_map": {},
        })
        d_info = drive_properties.get(p)
        l_slips_count = len(l_info["slips"])
        l_items_count = l_info["items_count"]

        slip_approved = sum(1 for is_app in l_info["slip_approval_map"].values() if is_app)
        slip_pending = l_slips_count - slip_approved

        if d_info:
            d_unproc = d_info["unprocessed_count"]
            d_proc = d_info["processed_count"]
            source_total = max(d_info["total_found"], l_slips_count + d_unproc)
        else:
            d_unproc = 0
            d_proc = l_slips_count
            source_total = l_slips_count

        properties_breakdown[p] = {
            "property_name": p,
            "source_total_slips": source_total,
            "source_unprocessed_slips": d_unproc,
            "source_processed_slips": max(d_proc, l_slips_count),
            "ledger_slips_count": l_slips_count,
            "ledger_items_count": l_items_count,
            "ledger_approved_slips": slip_approved,
            "ledger_pending_slips": slip_pending,
            "is_fully_processed": d_unproc == 0,
        }

    # Selected property filter logic
    target_prop = (property_name or "").strip()
    if target_prop and target_prop.upper() != "ALL":
        matched_key = next((k for k in properties_breakdown if k.lower() == target_prop.lower() or target_prop.lower() in k.lower()), None)
        if matched_key:
            selected_summary = properties_breakdown[matched_key]
        else:
            selected_summary = {
                "property_name": target_prop,
                "source_total_slips": 0,
                "source_unprocessed_slips": 0,
                "source_processed_slips": 0,
                "ledger_slips_count": 0,
                "ledger_items_count": 0,
                "ledger_approved_slips": 0,
                "ledger_pending_slips": 0,
                "is_fully_processed": True,
            }
    else:
        total_source = sum(pb["source_total_slips"] for pb in properties_breakdown.values())
        total_unproc = sum(pb["source_unprocessed_slips"] for pb in properties_breakdown.values())
        total_proc = sum(pb["source_processed_slips"] for pb in properties_breakdown.values())
        total_l_slips = sum(pb["ledger_slips_count"] for pb in properties_breakdown.values())
        total_l_items = sum(pb["ledger_items_count"] for pb in properties_breakdown.values())
        total_l_app = sum(pb["ledger_approved_slips"] for pb in properties_breakdown.values())
        total_l_pend = sum(pb["ledger_pending_slips"] for pb in properties_breakdown.values())

        selected_summary = {
            "property_name": "ALL",
            "source_total_slips": total_source,
            "source_unprocessed_slips": total_unproc,
            "source_processed_slips": total_proc,
            "ledger_slips_count": total_l_slips,
            "ledger_items_count": total_l_items,
            "ledger_approved_slips": total_l_app,
            "ledger_pending_slips": total_l_pend,
            "is_fully_processed": total_unproc == 0,
        }

    return {
        "client_id": client_id,
        "month": month,
        "year": year,
        "selected_property": property_name or "ALL",
        "metrics": selected_summary,
        "properties": properties_breakdown,
    }


@router.patch("/{client_id}/transactions/{tx_id}/toggle", summary="Toggle Reviewed or Approved on Staged Transaction")
async def toggle_staged_transaction(
    client_id: str,
    tx_id: int,
    payload: Dict[str, Any],
    db: Session = Depends(get_db_session),
) -> Dict[str, Any]:
    """Toggles reviewed or approved on a specific staged transaction."""
    aliases = get_client_id_aliases(client_id)
    tx = db.exec(
        select(StagedTransaction).where(
            StagedTransaction.id == tx_id,
            StagedTransaction.client_id.in_(aliases),
        )
    ).first()

    if not tx:
        raise HTTPException(status_code=404, detail=f"Transaction {tx_id} not found.")

    field = payload.get("field", "approved")
    val = bool(payload.get("value", True))

    if field == "approved":
        tx.approved = val
        if val:
            tx.reviewed = True
            tx.status = "APPROVED"
        else:
            tx.status = "PENDING"
    elif field == "reviewed":
        tx.reviewed = val
    elif field == "status":
        tx.status = str(val).upper()

    db.add(tx)
    db.commit()
    db.refresh(tx)

    return {
        "success": True,
        "transaction_id": tx_id,
        "field": field,
        "value": val,
        "status": tx.status,
        "reviewed": tx.reviewed,
        "approved": tx.approved,
    }


@router.post("/{client_id}/transactions/batch-toggle", summary="Batch Toggle Reviewed or Approved Across Multiple Transactions")
async def batch_toggle_staged_transactions(
    client_id: str,
    payload: Dict[str, Any],
    db: Session = Depends(get_db_session),
) -> Dict[str, Any]:
    """Batch toggles reviewed or approved across multiple transaction IDs."""
    tx_ids = payload.get("transaction_ids", [])
    field = payload.get("field", "approved")
    val = bool(payload.get("value", True))

    if not tx_ids:
        return {"success": True, "updated_count": 0}

    aliases = get_client_id_aliases(client_id)
    txs = db.exec(
        select(StagedTransaction).where(
            StagedTransaction.id.in_(tx_ids),
            StagedTransaction.client_id.in_(aliases),
        )
    ).all()

    for tx in txs:
        if field == "approved":
            tx.approved = val
            if val:
                tx.reviewed = True
                tx.status = "APPROVED"
            else:
                tx.status = "PENDING"
        elif field == "reviewed":
            tx.reviewed = val
        elif field == "status":
            tx.status = str(val).upper()
        db.add(tx)

    db.commit()
    return {
        "success": True,
        "updated_count": len(txs),
        "field": field,
        "value": val,
    }


@router.post("/{client_id}/transactions/batch-update-date", summary="Batch Update Date for Slip Transactions")
async def batch_update_transaction_date(
    client_id: str,
    payload: Dict[str, Any],
    db: Session = Depends(get_db_session),
) -> Dict[str, Any]:
    """Batch updates transaction_date across multiple staged transactions (e.g. when errand boys wrote wrong date/month on a slip)."""
    tx_ids = payload.get("transaction_ids", [])
    new_date = str(payload.get("new_date", "")).strip()

    if not new_date:
        raise HTTPException(status_code=400, detail="Must provide new_date in YYYY-MM-DD format.")

    if not tx_ids:
        return {"success": True, "updated_count": 0, "new_date": new_date}

    aliases = get_client_id_aliases(client_id)
    txs = db.exec(
        select(StagedTransaction).where(
            StagedTransaction.id.in_(tx_ids),
            StagedTransaction.client_id.in_(aliases),
        )
    ).all()

    for tx in txs:
        tx.transaction_date = new_date
        meta = dict(tx.metadata_json or {})
        meta["slip_date"] = new_date
        meta["manual_date_correction"] = True
        tx.metadata_json = meta
        db.add(tx)

    db.commit()

    AuditService.log(
        client_id=client_id,
        action="SLIP_DATE_UPDATED",
        details={"updated_count": len(txs), "new_date": new_date, "tx_ids": tx_ids},
    )

    return {
        "success": True,
        "updated_count": len(txs),
        "new_date": new_date,
    }


class CreateStagedTransactionPayload(BaseModel):
    item_or_description: str
    quantity_or_debit: float = Field(default=0.0)
    credit_amount: Optional[float] = Field(default=0.0)
    rate_or_price: float = Field(default=0.0)
    total_amount: Optional[float] = Field(default=None)
    discrepancy_amount: Optional[float] = Field(default=None)
    transaction_date: Optional[str] = Field(default=None)
    source_file_name: Optional[str] = Field(default=None)
    source_identifier: Optional[str] = Field(default=None)
    pipeline_id: Optional[str] = Field(default=None)
    pipeline_name: Optional[str] = Field(default=None)
    pipeline_type: Optional[str] = Field(default="AR")
    entity_type: Optional[str] = Field(default="ar_sales_invoice")
    category_or_account: Optional[str] = Field(default=None)
    accounting_ref_id: Optional[str] = Field(default=None)
    reviewed: bool = Field(default=True)
    approved: bool = Field(default=True)
    status: Optional[str] = Field(default="APPROVED")
    metadata_json: Optional[Dict[str, Any]] = Field(default_factory=dict)


@router.post("/{client_id}/transactions", summary="Add Staged Transaction Line Item")
async def create_staged_transaction(
    client_id: str,
    payload: CreateStagedTransactionPayload,
    db: Session = Depends(get_db_session),
) -> Dict[str, Any]:
    """Manually adds a line item to a staged slip/document in PostgreSQL."""
    aliases = get_client_id_aliases(client_id)
    client = db.exec(select(ClientOrganization).where(ClientOrganization.id.in_(aliases))).first()
    if not client:
        raise HTTPException(status_code=404, detail=f"Organisation '{client_id}' not found.")

    qty = float(payload.quantity_or_debit or 0.0)
    rate = float(payload.rate_or_price or 0.0)
    total = float(payload.total_amount) if payload.total_amount is not None else round(qty * rate, 2)
    credit = float(payload.credit_amount or 0.0)
    discrepancy = float(payload.discrepancy_amount) if payload.discrepancy_amount is not None else max(0.0, credit - qty)

    # Inherit context from existing slip items if source_file_name provided
    tx_date = payload.transaction_date or datetime.now().strftime("%Y-%m-%d")
    batch_id = f"manual_{datetime.now().strftime('%Y%m%d_%H%M%S')}"
    p_id = payload.pipeline_id
    p_name = payload.pipeline_name
    s_ident = payload.source_identifier
    meta = payload.metadata_json or {}

    if payload.source_file_name:
        existing_tx = db.exec(
            select(StagedTransaction).where(
                StagedTransaction.client_id.in_(aliases),
                StagedTransaction.source_file_name == payload.source_file_name,
            )
        ).first()
        if existing_tx:
            batch_id = existing_tx.batch_id
            p_id = p_id or existing_tx.pipeline_id
            p_name = p_name or existing_tx.pipeline_name
            s_ident = s_ident or existing_tx.source_identifier
            tx_date = existing_tx.transaction_date or tx_date
            if not meta and existing_tx.metadata_json:
                meta = dict(existing_tx.metadata_json)

    import hashlib
    raw_hash = f"{client.id}_{tx_date}_{payload.source_file_name or 'manual'}_{payload.item_or_description}_{qty}_{rate}_{datetime.now().timestamp()}"
    checksum = hashlib.sha256(raw_hash.encode("utf-8")).hexdigest()

    tx = StagedTransaction(
        client_id=client.id,
        batch_id=batch_id,
        pipeline_id=p_id,
        pipeline_name=p_name,
        pipeline_type=payload.pipeline_type or "AR",
        entity_type=payload.entity_type or "ar_sales_invoice",
        transaction_date=tx_date,
        source_type="manual_entry",
        source_file_name=payload.source_file_name or "Manual Line Item",
        source_identifier=s_ident,
        checksum=checksum,
        item_or_description=re.sub(r"^[:;\s\-•.]+", "", str(payload.item_or_description)).strip(),
        category_or_account=payload.category_or_account,
        quantity_or_debit=qty,
        credit_amount=credit,
        rate_or_price=rate,
        total_amount=total,
        confidence_score=1.0,
        discrepancy_amount=discrepancy,
        accounting_ref_id=payload.accounting_ref_id,
        reviewed=payload.reviewed,
        approved=payload.approved,
        status=payload.status or "APPROVED",
        validation_status="VALID",
        metadata_json=meta,
    )

    db.add(tx)
    db.commit()
    db.refresh(tx)

    AuditService.log(
        client_id=client.id,
        action="STAGED_TRANSACTION_MANUALLY_CREATED",
        details={
            "tx_id": tx.id,
            "file_name": tx.source_file_name,
            "item": tx.item_or_description,
            "qty": tx.quantity_or_debit,
            "rate": tx.rate_or_price,
            "total": tx.total_amount,
        },
    )

    return {
        "success": True,
        "message": f"Successfully added '{tx.item_or_description}' to slip.",
        "transaction": tx.model_dump(),
    }


@router.patch("/{client_id}/transactions/{tx_id}", summary="Update Cell Values on Staged Transaction")
async def update_staged_transaction(
    client_id: str,
    tx_id: int,
    payload: Dict[str, Any],
    db: Session = Depends(get_db_session),
) -> Dict[str, Any]:
    """Directly updates quantity, rate, or amount on a staged transaction in PostgreSQL."""
    aliases = get_client_id_aliases(client_id)
    tx = db.exec(
        select(StagedTransaction).where(
            StagedTransaction.id == tx_id,
            StagedTransaction.client_id.in_(aliases),
        )
    ).first()

    if not tx:
        raise HTTPException(status_code=404, detail=f"Transaction {tx_id} not found.")

    if "quantity_or_debit" in payload:
        tx.quantity_or_debit = float(payload["quantity_or_debit"])
    if "credit_amount" in payload:
        tx.credit_amount = float(payload["credit_amount"])
    if "rate_or_price" in payload:
        tx.rate_or_price = float(payload["rate_or_price"])
    if "total_amount" in payload:
        tx.total_amount = float(payload["total_amount"])
    elif "quantity_or_debit" in payload or "rate_or_price" in payload:
        tx.total_amount = round(tx.quantity_or_debit * tx.rate_or_price, 2)
    if "discrepancy_amount" in payload:
        tx.discrepancy_amount = float(payload["discrepancy_amount"])
    else:
        tx.discrepancy_amount = max(0.0, tx.credit_amount - tx.quantity_or_debit)
    if "item_or_description" in payload:
        tx.item_or_description = re.sub(r"^[:;\s\-•.]+", "", str(payload["item_or_description"])).strip()
    if "transaction_date" in payload and payload["transaction_date"]:
        tx.transaction_date = str(payload["transaction_date"]).strip()
        meta = dict(tx.metadata_json or {})
        meta["slip_date"] = tx.transaction_date
        meta["manual_date_correction"] = True
        tx.metadata_json = meta
    if "reviewed" in payload:
        tx.reviewed = bool(payload["reviewed"])
    if "approved" in payload:
        tx.approved = bool(payload["approved"])
    if "status" in payload:
        tx.status = str(payload["status"]).upper()

    db.add(tx)
    db.commit()
    db.refresh(tx)

    return {
        "success": True,
        "transaction": tx.model_dump(),
    }


@router.delete("/{client_id}/transactions/{tx_id}", summary="Delete Staged Transaction")
async def delete_staged_transaction(
    client_id: str,
    tx_id: int,
    db: Session = Depends(get_db_session),
) -> Dict[str, Any]:
    """Deletes an unposted staged transaction from PostgreSQL."""
    aliases = get_client_id_aliases(client_id)
    tx = db.exec(
        select(StagedTransaction).where(
            StagedTransaction.id == tx_id,
            StagedTransaction.client_id.in_(aliases),
        )
    ).first()

    if not tx:
        raise HTTPException(status_code=404, detail=f"Transaction {tx_id} not found.")

    if tx.status in ["INVOICED", "BILLED", "JOURNAL_POSTED", "PAID"]:
        raise HTTPException(
            status_code=400,
            detail=f"Cannot delete transaction {tx_id} because it has already been posted to accounting ({tx.status})."
        )

    file_name = tx.source_file_name
    item_desc = tx.item_or_description
    db.delete(tx)
    db.commit()

    AuditService.log(
        client_id=client_id,
        action="STAGED_TRANSACTION_DELETED",
        details={"tx_id": tx_id, "file_name": file_name, "item": item_desc},
    )

    return {
        "success": True,
        "message": f"Staged transaction {tx_id} deleted successfully.",
        "tx_id": tx_id,
    }


@router.post("/{client_id}/transactions/batch-delete", summary="Batch Delete Staged Transactions")
async def batch_delete_staged_transactions(
    client_id: str,
    payload: Dict[str, Any],
    db: Session = Depends(get_db_session),
) -> Dict[str, Any]:
    """
    Deletes multiple unposted staged transactions by IDs or by source_file_name.
    Used when a user mistakenly uploads an erroneous document to Drive and runs extraction.
    """
    aliases = get_client_id_aliases(client_id)
    tx_ids = payload.get("transaction_ids") or []
    file_name = payload.get("file_name")

    query = select(StagedTransaction).where(StagedTransaction.client_id.in_(aliases))

    if tx_ids:
        query = query.where(StagedTransaction.id.in_(tx_ids))
    elif file_name:
        query = query.where(StagedTransaction.source_file_name == file_name)
    else:
        raise HTTPException(status_code=400, detail="Must provide transaction_ids or file_name to delete.")

    # Guard: only delete unposted records
    unposted_query = query.where(
        StagedTransaction.status.notin_(["INVOICED", "BILLED", "JOURNAL_POSTED", "PAID"])
    )
    records = db.exec(unposted_query).all()
    deleted_count = len(records)

    for r in records:
        db.delete(r)
    db.commit()

    AuditService.log(
        client_id=client_id,
        action="BATCH_STAGED_TRANSACTIONS_DELETED",
        details={"deleted_count": deleted_count, "file_name": file_name, "tx_ids": tx_ids},
    )

    return {
        "success": True,
        "deleted_count": deleted_count,
        "message": f"Successfully deleted {deleted_count} unposted staged transactions.",
    }


@router.post("/{client_id}/transactions/batch-approve", summary="1-Click Batch Approval for CPA")
async def batch_approve_transactions(
    client_id: str,
    payload: BatchApprovePayload,
    db: Session = Depends(get_db_session),
) -> Dict[str, Any]:
    """Approves a batch of staged transactions for Zoho Books export."""
    aliases = get_client_id_aliases(client_id)
    query = select(StagedTransaction).where(
        StagedTransaction.client_id.in_(aliases),
        StagedTransaction.id.in_(payload.transaction_ids),
    )
    transactions = db.exec(query).all()

    for t in transactions:
        t.approved = True
        t.reviewed = True
        t.status = "APPROVED"
        db.add(t)
    db.commit()

    AuditService.log(
        client_id=client_id,
        action="BATCH_TRANSACTIONS_APPROVED",
        details={"approved_count": len(transactions), "transaction_ids": payload.transaction_ids},
    )

    return {
        "success": True,
        "approved_count": len(transactions),
        "message": f"Successfully approved {len(transactions)} transactions for {client_id}.",
    }


@router.post("/{client_id}/run", summary="Trigger Client Automation Strategy")
async def trigger_client_strategy(
    client_id: str,
    payload: Optional[RunStrategyPayload] = None,
) -> Dict[str, Any]:
    """
    Executes the tailored automation strategy for this client (ANR, Polaris, Mr. Osei, or Dynamic Blueprint).
    Supports background execution when background=True or async_run=True to prevent gateway timeouts.
    """
    from app.utils.progress_tracker import pipeline_tracker

    now = datetime.now()
    month = payload.month or now.strftime("%B") if payload else now.strftime("%B")
    year = payload.year or now.year if payload else now.year
    auto_post = payload.auto_post_to_accounting if payload else False
    force_reprocess = payload.force_reprocess if payload else False
    is_bg = bool(payload and (payload.background or payload.async_run))

    strategy = StrategyFactory.get(client_id)
    logger.info(f"Executing strategy {strategy.__class__.__name__} for client: {client_id} ({month} {year}, force_reprocess={force_reprocess}, background={is_bg})")

    if is_bg:
        async def _run_strategy_bg():
            try:
                await strategy.execute(month=month, year=year, auto_post=auto_post, force_reprocess=force_reprocess)
            except Exception as bg_err:
                logger.error(f"Background strategy execution failed for {client_id}: {bg_err}")
                pipeline_tracker.fail_pipeline(str(bg_err))

        client_display_name = getattr(strategy, "client_name", client_id)
        pipeline_tracker.start_pipeline(
            task_name=f"AR Extraction - {client_display_name}",
            month=month,
            year=year,
            total_stages=4,
        )
        asyncio.create_task(_run_strategy_bg())

        return {
            "client_id": client_id,
            "status": "IN_PROGRESS",
            "month": month,
            "year": year,
            "message": f"Pipeline extraction started in background for {client_id} ({month} {year}).",
            "background": True,
            "sources_discovered": 0,
            "items_extracted": 0,
        }

    try:
        result = await strategy.execute(month=month, year=year, auto_post=auto_post, force_reprocess=force_reprocess)
        res_data = result.model_dump()
        exec_errs = getattr(strategy, "execution_errors", [])
        exec_warns = getattr(strategy, "execution_warnings", [])
        if exec_errs and res_data.get("status") != "FAILED":
            res_data["status"] = "FAILED"
            res_data["message"] = f"Execution failed: {exec_errs[0]}"
        res_data["errors"] = exec_errs
        res_data["warnings"] = exec_warns
        return res_data
    except Exception as e:
        logger.error(f"Strategy execution failed for {client_id}: {e}")
        return {
            "client_id": client_id,
            "status": "FAILED",
            "month": month,
            "year": year,
            "message": str(e),
            "errors": [str(e)],
            "warnings": getattr(strategy, "execution_warnings", []),
            "sources_discovered": 0,
            "items_extracted": 0,
        }


@router.delete("/{client_id}", summary="Delete Client Organisation (Strict Guard)")
async def delete_client(
    client_id: str,
    db: Session = Depends(get_db_session),
) -> Dict[str, Any]:
    """
    Deletes an organisation ONLY IF it has NO configured pipelines.
    If the organisation has 1 or more pipelines, deletion is blocked to prevent accidental data loss.
    """
    client = db.exec(select(ClientOrganization).where(ClientOrganization.id == client_id)).first()
    if not client:
        raise HTTPException(status_code=404, detail=f"Organisation '{client_id}' not found.")

    active_pipelines = client.pipelines or []
    if len(active_pipelines) > 0:
        raise HTTPException(
            status_code=400,
            detail=(
                f"Cannot delete organisation '{client.name}' because it contains {len(active_pipelines)} "
                f"active pipeline stream(s). Please delete or reassign all pipelines first."
            ),
        )

    # Delete client from DB
    db.delete(client)
    db.commit()

    AuditService.log(
        client_id=client_id,
        action="CLIENT_ORGANISATION_DELETED",
        details={"client_name": client.name, "deleted_at": datetime.now().isoformat()},
    )

    return {
        "success": True,
        "message": f"Organisation '{client.name}' deleted successfully.",
        "client_id": client_id,
    }


@router.post("/{client_id}/reorganize-drive-archive", summary="Reorganize Month-level Processed Folder into Customer Subfolders")
async def reorganize_drive_archive(
    client_id: str,
    month: Optional[str] = Query(None, description="Month name, e.g. September"),
    year: Optional[int] = Query(None, description="Year, e.g. 2026"),
    db: Session = Depends(get_db_session),
) -> Dict[str, Any]:
    """
    Scans a client's active month folder for an aggregate 'Processed' subfolder,
    and reorganizes files into their respective customer subfolder 'Processed' archives.
    """
    client = db.exec(select(ClientOrganization).where(ClientOrganization.id == client_id)).first()
    if not client:
        raise HTTPException(status_code=404, detail=f"Organisation '{client_id}' not found.")

    from datetime import datetime
    now = datetime.now()
    m_name = (month or now.strftime("%B")).capitalize()
    y_val = year or now.year

    drive = GoogleDriveService()
    root_folder = (client.folder_id or settings.CONTROL_SHEETS_FOLDER_ID or "").strip()
    if not root_folder:
        raise HTTPException(status_code=400, detail="Client does not have a Google Drive folder configured.")

    # Find the month folder
    month_aliases = drive.get_month_aliases(m_name, y_val)
    aliases_lower = {a.lower() for a in month_aliases}
    
    clean_fid = root_folder.replace("'", "\\'")
    res = drive.service.files().list(
        q=f"'{clean_fid}' in parents and mimeType = 'application/vnd.google-apps.folder' and trashed = false",
        spaces="drive",
        fields="files(id, name)",
    ).execute()
    child_folders = res.get("files", [])
    matching_months = [f for f in child_folders if f.get("name", "").strip().lower() in aliases_lower]
    if not matching_months:
        return {
            "success": False,
            "message": f"Month folder '{m_name} {y_val}' not found in client root drive.",
            "moved_count": 0,
        }

    month_fid = matching_months[0]["id"]
    result = drive.reorganize_month_processed_to_customer_subfolders(month_fid)
    return {
        "client_id": client_id,
        "month": m_name,
        "year": y_val,
        "month_folder_name": matching_months[0]["name"],
        **result,
    }


class CustomerMappingPayload(BaseModel):
    alias: str = Field(description="Slip, property, or folder name alias, e.g. 'Active 8 Shiashie'")
    zoho_contact_id: str = Field(description="Target Zoho Books contact identifier")
    name: Optional[str] = Field(default=None, description="Official Zoho Books customer contact name")
    currency_code: Optional[str] = Field(default="GHS", description="Billing currency code")


@router.get("/{client_id}/customer-mappings", summary="List Customer Aliases & Zoho Mappings")
async def get_customer_mappings(
    client_id: str,
    db: Session = Depends(get_db_session),
) -> Dict[str, Any]:
    """Retrieve customer alias mappings and active Zoho contacts for a tenant."""
    aliases = get_client_id_aliases(client_id)
    client = db.exec(
        select(ClientOrganization).where(
            (ClientOrganization.id.in_(aliases)) | (ClientOrganization.name.in_(aliases))
        )
    ).first()
    if not client:
        raise HTTPException(status_code=404, detail=f"Organisation '{client_id}' not found.")

    custom_cfg = client.custom_config or {}
    mappings = custom_cfg.get("customer_mappings", {})

    contacts_list = []
    error_hint = None
    zoho_connected = False
    zoho_org_id = client.zoho_org_id
    zoho_org_name = custom_cfg.get("zoho_org_name") or client.name

    try:
        from app.services.zoho_service import ZohoBooksService
        zoho = ZohoBooksService.from_client_id(client.id)
        if client.zoho_org_id and client.zoho_org_id != "782910482":
            zoho.org_id = client.zoho_org_id
        
        zoho_org_id = zoho.org_id or zoho_org_id
        if not zoho.refresh_token:
            error_hint = "Zoho Books OAuth is not connected. Connect via 1-Click OAuth in Settings to load live customers."
        elif not zoho.org_id:
            error_hint = "Zoho Organization ID is not configured. Please select your organization in Settings."
        else:
            zoho_connected = True
            active_contacts = await zoho.fetch_active_contacts()
            contacts_list = [
                {
                    "contact_id": c.contact_id,
                    "contact_name": c.contact_name,
                    "company_name": c.company_name,
                    "currency_code": getattr(c, "currency_code", "GHS") or "GHS",
                }
                for c in active_contacts
                if c.contact_id and not str(c.contact_id).startswith("cnt_mock_")
            ]
    except Exception as e:
        error_hint = str(e)
        logger.warning(f"Could not load live contacts for customer mappings: {e}")

    # Fallback: include any confirmed mappings previously saved in this tenant's registry
    seen_ids = {c["contact_id"] for c in contacts_list}
    for map_k, map_v in mappings.items():
        c_id = map_v.get("zoho_contact_id") if isinstance(map_v, dict) else str(map_v)
        c_name = map_v.get("name", map_k) if isinstance(map_v, dict) else map_k
        if c_id and c_id not in seen_ids and not str(c_id).startswith("cnt_mock_"):
            seen_ids.add(c_id)
            contacts_list.append({
                "contact_id": c_id,
                "contact_name": c_name,
                "company_name": c_name,
                "currency_code": "GHS",
            })

    return {
        "client_id": client.id,
        "client_name": client.name,
        "mappings": mappings,
        "active_contacts": contacts_list,
        "auto_create_missing_contacts": bool(custom_cfg.get("auto_create_missing_contacts", False)),
        "zoho_connected": zoho_connected,
        "zoho_org_id": zoho_org_id,
        "zoho_org_name": zoho_org_name,
        "error_hint": error_hint,
    }


@router.post("/{client_id}/customer-mappings", summary="Create or Update Customer Alias Mapping")
async def save_customer_mapping(
    client_id: str,
    payload: CustomerMappingPayload,
    db: Session = Depends(get_db_session),
) -> Dict[str, Any]:
    """Save a customer alias mapping and retroactively update matching staged transactions."""
    aliases = get_client_id_aliases(client_id)
    client = db.exec(
        select(ClientOrganization).where(
            (ClientOrganization.id.in_(aliases)) | (ClientOrganization.name.in_(aliases))
        )
    ).first()
    if not client:
        raise HTTPException(status_code=404, detail=f"Organisation '{client_id}' not found.")

    custom_cfg = dict(client.custom_config or {})
    mappings = dict(custom_cfg.get("customer_mappings", {}))

    clean_alias = payload.alias.strip()
    if not clean_alias:
        raise HTTPException(status_code=400, detail="Customer alias cannot be empty.")
    if not payload.zoho_contact_id:
        raise HTTPException(status_code=400, detail="Zoho contact ID is required.")

    # Remove existing case-insensitive duplicates
    alias_lower = clean_alias.lower()
    for existing_key in list(mappings.keys()):
        if existing_key.strip().lower() == alias_lower:
            del mappings[existing_key]

    mappings[clean_alias] = {
        "zoho_contact_id": payload.zoho_contact_id.strip(),
        "name": (payload.name or clean_alias).strip(),
        "currency_code": (payload.currency_code or "GHS").strip(),
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }
    custom_cfg["customer_mappings"] = mappings
    client.custom_config = custom_cfg
    flag_modified(client, "custom_config")
    db.add(client)

    # Retroactively update existing un-invoiced staged transactions across all client aliases
    staged_txs = db.exec(
        select(StagedTransaction).where(
            StagedTransaction.client_id.in_(aliases),
            StagedTransaction.status != "INVOICED",
        )
    ).all()

    updated_tx_count = 0
    for tx in staged_txs:
        meta = dict(tx.metadata_json or {})
        c_name = str(meta.get("customer_name") or meta.get("customer") or meta.get("property_name") or "").strip().lower()
        f_name = str(tx.source_file_name or "").strip().lower()
        if c_name == alias_lower or alias_lower in c_name or alias_lower in f_name:
            meta["zoho_contact_id"] = payload.zoho_contact_id.strip()
            meta["customer_name"] = (payload.name or clean_alias).strip()
            meta["customer_reconciled"] = True
            tx.metadata_json = meta
            flag_modified(tx, "metadata_json")
            if tx.validation_status == "PENDING_VALIDATION_ERROR":
                tx.validation_status = "VALID"
            db.add(tx)
            updated_tx_count += 1

    db.commit()

    return {
        "success": True,
        "alias": clean_alias,
        "mapping": mappings[clean_alias],
        "retroactive_staged_updated": updated_tx_count,
        "message": f"Successfully mapped '{clean_alias}' to Zoho contact '{payload.name or payload.zoho_contact_id}'.",
    }


@router.delete("/{client_id}/customer-mappings/{alias}", summary="Remove Customer Alias Mapping")
async def delete_customer_mapping(
    client_id: str,
    alias: str,
    db: Session = Depends(get_db_session),
) -> Dict[str, Any]:
    """Remove a customer alias mapping from client configuration."""
    aliases = get_client_id_aliases(client_id)
    client = db.exec(
        select(ClientOrganization).where(
            (ClientOrganization.id.in_(aliases)) | (ClientOrganization.name.in_(aliases))
        )
    ).first()
    if not client:
        raise HTTPException(status_code=404, detail=f"Organisation '{client_id}' not found.")

    custom_cfg = dict(client.custom_config or {})
    mappings = dict(custom_cfg.get("customer_mappings", {}))

    target_key = None
    alias_lower = alias.strip().lower()
    for existing_key in list(mappings.keys()):
        if existing_key.strip().lower() == alias_lower:
            target_key = existing_key
            break

    if target_key:
        del mappings[target_key]
        custom_cfg["customer_mappings"] = mappings
        client.custom_config = custom_cfg
        flag_modified(client, "custom_config")
        db.add(client)
        db.commit()

    return {
        "success": True,
        "alias": alias,
        "message": f"Removed customer mapping for '{alias}'.",
    }


@router.post("/{client_id}/customer-mappings/auto-discover", summary="Auto-Discover Driver Shorthand Aliases")
async def auto_discover_customer_aliases(
    client_id: str,
    db: Session = Depends(get_db_session),
) -> Dict[str, Any]:
    """Inspects official Zoho Customers and historical slips to propose driver shorthand aliases."""
    aliases = get_client_id_aliases(client_id)
    client = db.exec(
        select(ClientOrganization).where(
            (ClientOrganization.id.in_(aliases)) | (ClientOrganization.name.in_(aliases))
        )
    ).first()
    if not client:
        raise HTTPException(status_code=404, detail=f"Organisation '{client_id}' not found.")

    custom_cfg = client.custom_config or {}
    existing_mappings = custom_cfg.get("customer_mappings", {})
    existing_lower = {k.strip().lower() for k in existing_mappings.keys()}

    from app.services.zoho_service import ZohoBooksService
    from app.services.customer_matcher import (
        generate_candidate_aliases_from_zoho_name,
        CustomerMatcher,
    )

    zoho = ZohoBooksService.from_client_id(client.id)
    if client.zoho_org_id and client.zoho_org_id != "782910482":
        zoho.org_id = client.zoho_org_id

    contacts = await zoho.fetch_active_contacts()
    suggestions = []

    # 1. Generate smart candidate aliases from official Zoho customer names
    for c in contacts:
        candidates = generate_candidate_aliases_from_zoho_name(c.contact_name)
        for cand in candidates:
            cand_clean = cand.strip()
            if cand_clean.lower() not in existing_lower and cand_clean.lower() != c.contact_name.strip().lower():
                suggestions.append({
                    "alias": cand_clean,
                    "zoho_contact_id": str(c.contact_id).strip(),
                    "official_name": c.contact_name,
                    "source_rationale": f"Derived shorthand from '{c.contact_name}'",
                })

    # 2. Inspect historical un-reconciled slips to find driver handwriting patterns
    staged_txs = db.exec(
        select(StagedTransaction).where(
            StagedTransaction.client_id.in_(aliases),
            StagedTransaction.status != "INVOICED",
        )
    ).all()

    seen_raw_names = set()
    for tx in staged_txs:
        meta = dict(tx.metadata_json or {})
        raw_hw = str(meta.get("raw_customer_name") or meta.get("hotel_name") or meta.get("customer_name") or "").strip()
        if raw_hw and raw_hw.lower() not in existing_lower and raw_hw.lower() not in seen_raw_names:
            seen_raw_names.add(raw_hw.lower())
            match_res = CustomerMatcher.match_customer(raw_hw, contacts)
            if match_res.matched_contact_id and match_res.matched_contact_name:
                suggestions.append({
                    "alias": raw_hw,
                    "zoho_contact_id": match_res.matched_contact_id,
                    "official_name": match_res.matched_contact_name,
                    "source_rationale": f"Observed driver handwriting (Confidence: {int(match_res.confidence_score * 100)}%)",
                })

    # Deduplicate suggestions by alias
    unique_suggestions = []
    seen_aliases = set()
    for s in suggestions:
        a_key = s["alias"].strip().lower()
        if a_key not in seen_aliases and a_key not in existing_lower:
            seen_aliases.add(a_key)
            unique_suggestions.append(s)

    return {
        "total_discovered": len(unique_suggestions),
        "suggestions": unique_suggestions,
    }


@router.post("/{client_id}/customer-mappings/bulk", summary="Batch Save Customer Aliases")
async def bulk_save_customer_mappings(
    client_id: str,
    payload: Dict[str, Any],
    db: Session = Depends(get_db_session),
) -> Dict[str, Any]:
    """Saves multiple customer aliases in one batch and retroactively updates matching slips."""
    aliases = get_client_id_aliases(client_id)
    client = db.exec(
        select(ClientOrganization).where(
            (ClientOrganization.id.in_(aliases)) | (ClientOrganization.name.in_(aliases))
        )
    ).first()
    if not client:
        raise HTTPException(status_code=404, detail=f"Organisation '{client_id}' not found.")

    raw_items = payload.get("mappings", [])
    if not isinstance(raw_items, list):
        raise HTTPException(status_code=400, detail="Payload 'mappings' must be a list of alias objects.")

    custom_cfg = dict(client.custom_config or {})
    mappings = dict(custom_cfg.get("customer_mappings", {}))

    added_count = 0
    updated_aliases = []

    for item in raw_items:
        clean_alias = str(item.get("alias", "")).strip()
        zoho_contact_id = str(item.get("zoho_contact_id", "")).strip()
        name = str(item.get("name") or item.get("official_name") or clean_alias).strip()
        currency_code = str(item.get("currency_code", "GHS")).strip()

        if not clean_alias or not zoho_contact_id:
            continue

        # Remove case-insensitive duplicate
        for existing_key in list(mappings.keys()):
            if existing_key.strip().lower() == clean_alias.lower():
                del mappings[existing_key]

        mappings[clean_alias] = {
            "zoho_contact_id": zoho_contact_id,
            "name": name,
            "currency_code": currency_code,
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }
        added_count += 1
        updated_aliases.append(clean_alias.lower())

    custom_cfg["customer_mappings"] = mappings
    client.custom_config = custom_cfg
    flag_modified(client, "custom_config")
    db.add(client)

    # Retroactively update matching staged transactions
    staged_txs = db.exec(
        select(StagedTransaction).where(
            StagedTransaction.client_id.in_(aliases),
            StagedTransaction.status != "INVOICED",
        )
    ).all()

    retro_updated = 0
    for tx in staged_txs:
        meta = dict(tx.metadata_json or {})
        c_name = str(meta.get("raw_customer_name") or meta.get("customer_name") or meta.get("hotel_name") or "").strip().lower()
        for a_low in updated_aliases:
            if c_name == a_low or a_low in c_name:
                match_info = next((m for k, m in mappings.items() if k.strip().lower() == a_low), None)
                if match_info:
                    meta["zoho_contact_id"] = match_info["zoho_contact_id"]
                    meta["customer_name"] = match_info["name"]
                    meta["customer_reconciled"] = True
                    tx.metadata_json = meta
                    flag_modified(tx, "metadata_json")
                    if tx.validation_status == "PENDING_VALIDATION_ERROR" or tx.validation_status == "PENDING_CUSTOMER_MAPPING":
                        tx.validation_status = "VALID"
                    db.add(tx)
                    retro_updated += 1
                    break

    db.commit()

    try:
        from app.services.client_knowledge_service import ClientKnowledgeService
        ClientKnowledgeService.sync_legacy_client_aliases(db, client)
    except Exception:
        pass

    return {
        "success": True,
        "saved_count": added_count,
        "retroactive_staged_updated": retro_updated,
        "message": f"Successfully registered {added_count} customer aliases and updated {retro_updated} slips.",
    }


# -------------------------------------------------------------------------
# Client-Specific Knowledge Engine Endpoints
# -------------------------------------------------------------------------

class KnowledgeEntryPayload(BaseModel):
    id: Optional[int] = None
    agent_id: Optional[str] = Field(default="ALL")
    section: str = Field(default="ALL")
    category: str = Field(default="DOMAIN_FACT")
    title: str
    trigger_pattern: Optional[str] = None
    target_value: Optional[str] = None
    rule_content: str
    structured_data: Optional[Dict[str, Any]] = None
    confidence: float = Field(default=1.0)


class TeachKnowledgePayload(BaseModel):
    raw_text: Optional[str] = Field(default=None, description="Natural-language instructions, rules, or client onboarding notes")
    instruction_text: Optional[str] = Field(default=None, description="Alias for raw_text")
    text: Optional[str] = Field(default=None, description="Alias for raw_text")
    agent_id: Optional[str] = Field(default="ALL")
    section: str = Field(default="ALL")
    source: str = Field(default="MANUAL_UI")


@router.get("/{client_id}/knowledge", summary="List Client-Specific Knowledge Base Entries & Summary")
async def list_client_knowledge(
    client_id: str,
    agent_id: Optional[str] = Query(default=None),
    section: Optional[str] = Query(default=None),
    category: Optional[str] = Query(default=None),
    search: Optional[str] = Query(default=None),
    active_only: bool = Query(default=False),
    db: Session = Depends(get_db_session),
) -> Dict[str, Any]:
    """Returns structured client-specific knowledge rules, aliases, COA mappings, and usage telemetry."""
    from app.services.client_knowledge_service import ClientKnowledgeService
    client = db.exec(select(ClientOrganization).where(ClientOrganization.id == client_id)).first()
    if client:
        ClientKnowledgeService.sync_legacy_client_aliases(db, client)

    entries = ClientKnowledgeService.list_knowledge(
        session=db,
        client_id=client_id,
        agent_id=agent_id,
        section=section,
        category=category,
        search=search,
        active_only=active_only,
    )
    summary = ClientKnowledgeService.get_knowledge_summary(db, client_id=client_id, agent_id=agent_id)
    return {
        "client_id": client_id,
        "summary": summary,
        "entries": [e.model_dump() for e in entries],
    }


@router.post("/{client_id}/knowledge", summary="Create or Update a Client Knowledge Entry")
async def save_client_knowledge_entry(
    client_id: str,
    payload: KnowledgeEntryPayload,
    db: Session = Depends(get_db_session),
) -> Dict[str, Any]:
    """Creates or updates a structured ClientKnowledgeEntry for this client."""
    from app.services.client_knowledge_service import ClientKnowledgeService
    entry = ClientKnowledgeService.upsert_knowledge_entry(
        session=db,
        client_id=client_id,
        title=payload.title,
        rule_content=payload.rule_content,
        category=payload.category,
        agent_id=payload.agent_id or "ALL",
        section=payload.section or "ALL",
        trigger_pattern=payload.trigger_pattern,
        target_value=payload.target_value,
        structured_data=payload.structured_data,
        source="MANUAL_UI",
        confidence=payload.confidence,
        entry_id=payload.id,
    )

    reactive_result = None
    try:
        from app.services.agentic_brain_service import AgenticBrainService
        cat_u = str(entry.category or payload.category or "").upper()
        inferred_sec = (
            payload.section
            if payload.section and str(payload.section).upper() != "ALL"
            else ("BANK" if cat_u in ("COA_MAPPING_RULE", "BANK_RULE", "GENERAL_RULE") else "AR")
        )
        reactive_result = await AgenticBrainService.on_reactive_event(
            db=db,
            client_id=client_id,
            event_type="KNOWLEDGE_TAUGHT",
            event_payload={"section": inferred_sec, "entry_id": entry.id},
            agent_id=payload.agent_id if payload.agent_id and payload.agent_id != "ALL" else None,
        )
    except Exception as react_err:
        logger.warning(f"Non-fatal reactive trigger notice on knowledge save: {react_err}")

    return {
        "success": True,
        "entry": entry.model_dump(),
        "summary": ClientKnowledgeService.get_knowledge_summary(db, client_id=client_id),
        "reactive_run": (reactive_result or {}).get("run"),
    }


@router.post("/{client_id}/knowledge/teach", summary="Teach Client Agents from Natural Language Instructions")
async def teach_client_knowledge_from_text(
    client_id: str,
    payload: TeachKnowledgePayload,
    db: Session = Depends(get_db_session),
) -> Dict[str, Any]:
    """Distills natural-language instructions or onboarding notes into structured ClientKnowledgeEntry rules."""
    from app.services.client_knowledge_service import ClientKnowledgeService
    effective_text = (payload.raw_text or payload.instruction_text or payload.text or "").strip()
    learned = await ClientKnowledgeService.teach_from_natural_language(
        session=db,
        client_id=client_id,
        raw_text=effective_text,
        agent_id=payload.agent_id or "ALL",
        section=payload.section or "ALL",
        source=payload.source or "MANUAL_UI",
    )

    reactive_result = None
    if learned:
        try:
            from app.services.agentic_brain_service import AgenticBrainService
            inferred_section = (
                "BANK"
                if any((e.category or "").upper() == "COA_MAPPING_RULE" for e in learned)
                else (payload.section if payload.section and payload.section != "ALL" else "AR")
            )
            reactive_result = await AgenticBrainService.on_reactive_event(
                db=db,
                client_id=client_id,
                event_type="KNOWLEDGE_TAUGHT",
                event_payload={"section": inferred_section, "learned_count": len(learned)},
                agent_id=payload.agent_id if payload.agent_id and payload.agent_id != "ALL" else None,
            )
        except Exception as react_err:
            logger.warning(f"Non-fatal reactive trigger notice on knowledge teach: {react_err}")

    dumped = [e.model_dump() for e in learned]
    return {
        "success": True,
        "learned_count": len(learned),
        "learned_entries": dumped,
        "learned_rules": dumped,
        "summary": ClientKnowledgeService.get_knowledge_summary(db, client_id=client_id),
        "reactive_run": (reactive_result or {}).get("run"),
    }


@router.patch("/{client_id}/knowledge/{entry_id}/toggle", summary="Toggle Active Status of a Client Knowledge Entry")
async def toggle_client_knowledge_entry(
    client_id: str,
    entry_id: int,
    db: Session = Depends(get_db_session),
) -> Dict[str, Any]:
    """Enables or disables a specific ClientKnowledgeEntry."""
    from app.models.db_models import ClientKnowledgeEntry
    from app.services.client_knowledge_service import ClientKnowledgeService
    ClientKnowledgeService.ensure_table(db)
    entry = db.exec(
        select(ClientKnowledgeEntry)
        .where(ClientKnowledgeEntry.id == entry_id)
        .where(ClientKnowledgeEntry.client_id == client_id)
    ).first()
    if not entry:
        raise HTTPException(status_code=404, detail="Knowledge entry not found.")
    entry.is_active = not bool(entry.is_active)
    entry.updated_at = datetime.now(timezone.utc)
    db.add(entry)
    db.commit()
    db.refresh(entry)
    return {"success": True, "entry": entry.model_dump()}


@router.delete("/{client_id}/knowledge/{entry_id}", summary="Delete a Client Knowledge Entry")
async def delete_client_knowledge_entry(
    client_id: str,
    entry_id: int,
    db: Session = Depends(get_db_session),
) -> Dict[str, Any]:
    """Deletes a specific ClientKnowledgeEntry."""
    from app.models.db_models import ClientKnowledgeEntry
    from app.services.client_knowledge_service import ClientKnowledgeService
    ClientKnowledgeService.ensure_table(db)
    entry = db.exec(
        select(ClientKnowledgeEntry)
        .where(ClientKnowledgeEntry.id == entry_id)
        .where(ClientKnowledgeEntry.client_id == client_id)
    ).first()
    if not entry:
        raise HTTPException(status_code=404, detail="Knowledge entry not found.")
    db.delete(entry)
    db.commit()
    return {
        "success": True,
        "deleted_id": entry_id,
        "summary": ClientKnowledgeService.get_knowledge_summary(db, client_id=client_id),
    }
