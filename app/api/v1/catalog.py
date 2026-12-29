"""Zoho Books catalog and contacts query endpoints."""

import time
from typing import Dict, Any, Optional
from fastapi import APIRouter, Depends

from app.api.deps import require_authenticated_user, verify_client_access
from app.services.zoho_service import ZohoBooksService
from app.utils.logging import get_logger

logger = get_logger("api.catalog")
router = APIRouter(prefix="/catalog", tags=["Accounting Catalog"])

_catalog_cache: Dict[str, Dict[str, Any]] = {}
_catalog_cache_time: Dict[str, float] = {}


@router.get("", summary="Get Client-Scoped Item Catalog and Contacts")
async def get_zoho_catalog(
    client_id: Optional[str] = None,
    organization_id: Optional[str] = None,
    zoho_org_id: Optional[str] = None,
    force_refresh: bool = False,
    current_user: Dict[str, Any] = Depends(require_authenticated_user),
) -> Dict[str, Any]:
    """Returns active item catalog and contacts scoped strictly to the specified ClientOrganization."""
    # Strict client-level isolation: never leak another client's or subscriber's global items
    effective_org = zoho_org_id or organization_id
    if not client_id:
        return {
            "organization_id": effective_org,
            "client_id": None,
            "contacts_count": 0,
            "items_count": 0,
            "contacts": [],
            "items": [],
        }

    cache_key = f"{client_id}:{effective_org or 'default'}"
    now = time.time()

    client_obj = None
    client_name = None

    try:
        from sqlmodel import Session, select
        from app.db.session import get_engine
        from app.models.db_models import ClientOrganization
        with Session(get_engine()) as session:
            client_obj = verify_client_access(
                session,
                current_user,
                client_id,
                allow_missing_for_platform_admin=True,
            )
            if client_obj:
                client_name = client_obj.name
    except Exception as e:
        if hasattr(e, "status_code"):
            raise
        logger.debug(f"Could not load client organization '{client_id}': {e}")

    if not force_refresh and cache_key in _catalog_cache and (now - _catalog_cache_time.get(cache_key, 0.0) < 600):
        return _catalog_cache[cache_key]

    # Initialize client-scoped accounting service
    contacts = []
    items = []

    try:
        zoho = ZohoBooksService.from_client_id(client_id)
        if effective_org:
            zoho.org_id = effective_org
        elif client_obj and client_obj.zoho_org_id and client_obj.zoho_org_id != "782910482":
            zoho.org_id = client_obj.zoho_org_id
    except Exception:
        zoho = ZohoBooksService(org_id=effective_org)

    try:
        if zoho.org_id and zoho.refresh_token:
            contacts = await zoho.fetch_active_contacts()
            items = await zoho.fetch_item_catalog()
    except Exception as e:
        logger.warning(f"Failed to fetch live catalog for client '{client_id}' ({e}). Falling back to client-scoped items.")

    # If live ERP items are empty, populate strictly from THIS client's staged transactions
    if not items:
        item_map: Dict[str, Dict[str, Any]] = {}
        try:
            from sqlmodel import Session, text
            from app.db.session import get_engine
            with Session(get_engine()) as session:
                rows = session.exec(
                    text("""
                        SELECT item_or_description, AVG(rate_or_price) as avg_rate
                        FROM staged_transactions
                        WHERE (client_id = :cid OR client_id = :cname)
                          AND item_or_description IS NOT NULL
                          AND TRIM(item_or_description) != ''
                        GROUP BY item_or_description
                    """),
                    {"cid": client_id, "cname": client_name or client_id}
                ).all()

                for r in rows:
                    name = str(r[0]).strip()
                    rate = float(r[1] or 0.0)
                    slug = name.lower().replace(" ", "_").replace("/", "_")
                    item_map[name.lower()] = {
                        "item_id": f"item_{slug}",
                        "name": name,
                        "rate": round(rate, 2),
                        "description": f"{client_name or 'Client'} item: {name}",
                        "status": "active",
                    }
        except Exception as db_err:
            logger.debug(f"Catalog fallback DB query notice: {db_err}")

        items_list = list(item_map.values())
        items_list.sort(key=lambda x: x["name"])
    else:
        items_list = [i.model_dump() if hasattr(i, "model_dump") else dict(i) for i in items]

    if not contacts:
        if client_id:
            contacts_list = []
            try:
                from sqlmodel import Session, select
                from app.db.session import get_engine
                from app.models.db_models import ClientContact
                with Session(get_engine()) as session:
                    cc_rows = session.exec(
                        select(ClientContact).where(ClientContact.client_id == client_id)
                    ).all()
                    for cc in cc_rows:
                        contacts_list.append({
                            "contact_id": f"cnt_{cc.id}",
                            "contact_name": cc.name,
                            "company_name": client_name or cc.name,
                            "email": cc.email,
                        })
            except Exception as cc_err:
                logger.debug(f"Could not load client contacts for '{client_id}': {cc_err}")

            if not contacts_list and client_obj:
                contacts_list = [{
                    "contact_id": f"cnt_{client_obj.id}",
                    "contact_name": client_obj.name,
                    "company_name": client_obj.name,
                    "email": getattr(client_obj, "contact_email", None) or getattr(client_obj, "source_email", "") or "",
                }]
        else:
            contacts_list = []
    else:
        contacts_list = [c.model_dump() if hasattr(c, "model_dump") else dict(c) for c in contacts]

    res = {
        "organization_id": effective_org or (client_obj.zoho_org_id if client_obj else None) or zoho.org_id,
        "client_id": client_id,
        "contacts_count": len(contacts_list),
        "items_count": len(items_list),
        "contacts": contacts_list,
        "items": items_list,
    }
    _catalog_cache[cache_key] = res
    _catalog_cache_time[cache_key] = now
    return res
