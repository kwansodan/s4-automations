"""Zoho Books API Service integration with OAuth2 refresh, Catalog sync, and Invoicing."""

import time
import re
from datetime import datetime
from difflib import SequenceMatcher
from typing import List, Dict, Optional, Any
import httpx
from tenacity import retry, stop_after_attempt, wait_exponential, retry_if_exception_type

from app.config import settings
from app.models.schemas import (
    ZohoContact,
    ZohoItem,
    ZohoDraftInvoiceRequest,
    ZohoDraftInvoiceResponse,
    ZohoDraftBillRequest,
    ZohoDraftBillResponse,
    ZohoCustomerPaymentRequest,
    ZohoCustomerPaymentResponse,
    ZohoVendorPaymentRequest,
    ZohoVendorPaymentResponse,
    ZohoExpenseRequest,
    ZohoExpenseResponse,
    ZohoCreditNoteRequest,
    ZohoCreditNoteResponse,
    ZohoBankTransactionRequest,
    ZohoBankTransactionResponse,
    ZohoJournalRequest,
    ZohoJournalResponse,
    MonthlySKUSummary,
)
from app.utils.logging import get_logger

logger = get_logger("zoho_service")


STANDARD_LAUNDRY_ITEMS = [
    ZohoItem(item_id="item_kitchen_towel", name="Kitchen Towel", rate=6.00, description="Commercial laundered kitchen towel"),
    ZohoItem(item_id="item_kitchen_towels", name="Kitchen towels", rate=6.00, description="Commercial laundered kitchen towels"),
    ZohoItem(item_id="item_bed_sheet_dbl", name="Bed Sheet (Double / King)", rate=18.50, description="Commercial laundered double bed sheet"),
    ZohoItem(item_id="item_bed_sheet_sgl", name="Bed Sheet (Single)", rate=14.00, description="Commercial laundered single bed sheet"),
    ZohoItem(item_id="item_bedsheet_queen", name="Bedsheet (Queen)", rate=13.00, description="Commercial laundered queen bed sheet"),
    ZohoItem(item_id="item_bed_sheet_queen", name="Bed Sheet (Queen)", rate=13.00, description="Commercial laundered queen bed sheet"),
    ZohoItem(item_id="item_fitted_sheet_queen", name="Fitted Sheet (Queen)", rate=13.00, description="Commercial laundered queen fitted sheet"),
    ZohoItem(item_id="item_fitted_sheet_king", name="Fitted Sheet (King)", rate=15.00, description="Commercial laundered king fitted sheet"),
    ZohoItem(item_id="item_duvet_cover_king", name="Duvet Cover (King)", rate=25.00, description="Laundered king size duvet cover"),
    ZohoItem(item_id="item_duvet_cover_queen", name="Duvet Cover (Queen)", rate=22.00, description="Laundered queen size duvet cover"),
    ZohoItem(item_id="item_pillow_case", name="Pillow Case", rate=6.50, description="Laundered standard pillow case"),
    ZohoItem(item_id="item_bath_towel", name="Bath Towel", rate=12.00, description="Heavyweight plush bath towel"),
    ZohoItem(item_id="item_bath_sheet", name="Bath Sheet", rate=16.00, description="Heavyweight plush bath sheet"),
    ZohoItem(item_id="item_hand_towel", name="Hand Towel", rate=7.00, description="Cotton hand towel"),
    ZohoItem(item_id="item_face_towel", name="Face Towel", rate=4.50, description="Small face towel / washcloth"),
    ZohoItem(item_id="item_bath_mat", name="Bath Mat", rate=9.00, description="Hotel floor bath mat"),
    ZohoItem(item_id="item_pool_towel_stripe", name="Pool Towel (Stripe)", rate=15.00, description="Large striped pool towel"),
    ZohoItem(item_id="item_pool_towel", name="Pool Towel", rate=15.00, description="Standard pool towel"),
    ZohoItem(item_id="item_table_cloth", name="Table Cloth (Banquet)", rate=22.00, description="Pressed banquet table cloth"),
    ZohoItem(item_id="item_napkin", name="Napkin / Serviet", rate=3.50, description="Pressed cloth napkin"),
]


class ZohoBooksService:
    """
    Service for integrating with Zoho Books API:
    - Customer Contact Discovery & Matching
    - Item Catalog Synchronization (SKUs & Unit Rates in GHS)
    - Draft Invoice Creation & Downstream Status Tracking
    """

    # Tenant-isolated caches keyed by f"{client_id}:{org_id}" to guarantee strict client isolation
    _tenant_tokens: Dict[str, Dict[str, Any]] = {}
    _tenant_contacts: Dict[str, List[ZohoContact]] = {}
    _tenant_contacts_cache_time: Dict[str, float] = {}
    _tenant_items: Dict[str, List[ZohoItem]] = {}
    _tenant_items_cache_time: Dict[str, float] = {}
    _tenant_sales_accounts: Dict[str, str] = {}
    _tenant_chart_of_accounts: Dict[str, List[Dict[str, Any]]] = {}
    _tenant_chart_of_accounts_time: Dict[str, float] = {}

    def __init__(
        self,
        client_id: Optional[str] = None,
        client_secret: Optional[str] = None,
        refresh_token: Optional[str] = None,
        org_id: Optional[str] = None,
        accounts_url: Optional[str] = None,
        books_api_url: Optional[str] = None,
    ):
        self.client_id = client_id or settings.ZOHO_CLIENT_ID
        self.client_secret = client_secret or settings.ZOHO_CLIENT_SECRET
        self.refresh_token = refresh_token or settings.ZOHO_REFRESH_TOKEN
        self.org_id = org_id or settings.ZOHO_ORG_ID
        self.accounts_url = (accounts_url or settings.ZOHO_ACCOUNTS_URL).rstrip("/")
        self.books_api_url = (books_api_url or settings.ZOHO_BOOKS_API_URL).rstrip("/")

        # Unique tenant cache key
        self._tenant_key = f"{self.client_id}:{self.org_id}"

        # Initialize instance caches from tenant store if available
        cached_tok = ZohoBooksService._tenant_tokens.get(self._tenant_key, {})
        self._access_token: Optional[str] = cached_tok.get("token")
        self._token_expiry_timestamp: float = cached_tok.get("expiry", 0.0)
        self._cached_contacts: List[ZohoContact] = ZohoBooksService._tenant_contacts.get(self._tenant_key, [])
        self._cached_items: List[ZohoItem] = ZohoBooksService._tenant_items.get(self._tenant_key, [])

    @property
    def organization_id(self) -> Optional[str]:
        """Accessor for Zoho organization ID."""
        return self.org_id

    def get_missing_credentials(self) -> List[str]:
        """Returns list of missing credential field names required for transactional operations."""
        missing = []
        if not self.org_id:
            missing.append("org_id")
        if not self.refresh_token:
            missing.append("refresh_token")
        if not self.client_id:
            missing.append("client_id")
        if not self.client_secret:
            missing.append("client_secret")
        return missing

    def can_transact(self) -> bool:
        """Returns True if all 4 required credentials are present."""
        return len(self.get_missing_credentials()) == 0

    @classmethod
    def from_client_id(cls, client_id: str) -> "ZohoBooksService":
        """Factory initializing ZohoBooksService with dedicated credentials for the client organization."""
        from app.models.db_models import ClientOrganization
        from app.db.session import get_engine
        from sqlmodel import Session, select

        with Session(get_engine()) as session:
            from app.api.v1.clients import get_client_id_aliases
            slug_aliases = get_client_id_aliases(client_id)
            client_obj = session.exec(
                select(ClientOrganization).where(
                    (ClientOrganization.id.in_(slug_aliases)) | (ClientOrganization.name.in_(slug_aliases))
                )
            ).first()

            if client_obj:
                cfg = client_obj.custom_config or {}
                zoho_org = client_obj.zoho_org_id if client_obj.zoho_org_id != "782910482" else None
                configured_org = cfg.get("accounting_org_id") or cfg.get("zoho_org_id")
                if configured_org == "782910482":
                    configured_org = None
                fallback_org = "928550250" if client_obj.id in ("anr_group", "anr") else ""
                return cls(
                    client_id=cfg.get("zoho_client_id") or cfg.get("client_id") or settings.ZOHO_CLIENT_ID,
                    client_secret=cfg.get("zoho_client_secret") or cfg.get("client_secret") or settings.ZOHO_CLIENT_SECRET,
                    refresh_token=cfg.get("zoho_refresh_token") or cfg.get("refresh_token") or settings.ZOHO_REFRESH_TOKEN,
                    org_id=zoho_org or configured_org or settings.ZOHO_ORG_ID or fallback_org,
                    accounts_url=cfg.get("zoho_accounts_url") or settings.ZOHO_ACCOUNTS_URL,
                    books_api_url=cfg.get("zoho_books_api_url") or settings.ZOHO_BOOKS_API_URL,
                )

        return cls()

    async def get_access_token(self, force_refresh: bool = False) -> str:
        """Retrieves a valid OAuth2 access token, refreshing if expired."""
        if not self.refresh_token or not self.client_id or not self.client_secret:
            if settings.MOCK_MODE:
                return "mock_access_token_dev"
            raise ValueError(
                f"Zoho Books credentials (refresh token, client ID, secret) are not configured for org '{self.org_id}'. "
                f"Please connect Zoho Books via OAuth in Client Settings > Accounting Integrations, or configure ZOHO_REFRESH_TOKEN, "
                f"ZOHO_CLIENT_ID, and ZOHO_CLIENT_SECRET in the server environment."
            )

        current_time = time.time()
        tenant_cache = ZohoBooksService._tenant_tokens.get(self._tenant_key, {})
        cached_tok = tenant_cache.get("token")
        cached_exp = tenant_cache.get("expiry", 0.0)

        # Keep a 60-second buffer and reuse isolated tenant token if still valid
        if not force_refresh and cached_tok and current_time < (cached_exp - 60):
            self._access_token = cached_tok
            self._token_expiry_timestamp = cached_exp
            return cached_tok

        token_url = f"{self.accounts_url}/oauth/v2/token"
        params = {
            "refresh_token": self.refresh_token,
            "client_id": self.client_id,
            "client_secret": self.client_secret,
            "grant_type": "refresh_token",
        }

        async with httpx.AsyncClient(timeout=30.0) as client:
            logger.info(f"Refreshing Zoho OAuth2 token for org {self.org_id} from {token_url}...")
            response = await client.post(token_url, params=params)
            
            if response.status_code != 200:
                logger.error(f"Zoho token refresh failed for org {self.org_id} ({response.status_code}): {response.text}")
                # If we already have a previous token for this tenant, reuse it during rate limit/backoff
                if cached_tok:
                    logger.warning(f"Reusing previous Zoho access token for org {self.org_id} due to rate limiting.")
                    return cached_tok
                raise RuntimeError(f"Zoho OAuth token refresh failed for org {self.org_id}: {response.text}")

            data = response.json()
            if "access_token" not in data:
                error_msg = data.get("error", "Unknown OAuth error")
                logger.error(f"Zoho OAuth returned error for org {self.org_id}: {error_msg}")
                if cached_tok:
                    return cached_tok
                raise RuntimeError(f"Zoho OAuth error for org {self.org_id}: {error_msg}")

            access_tok = data["access_token"]
            expires_in = data.get("expires_in", 3600)
            
            # Store isolated token in tenant store
            ZohoBooksService._tenant_tokens[self._tenant_key] = {
                "token": access_tok,
                "expiry": current_time + expires_in,
            }
            self._access_token = access_tok
            self._token_expiry_timestamp = current_time + expires_in
            
            logger.info(f"Zoho access token refreshed successfully for org {self.org_id}. Valid for {expires_in}s.")
            return access_tok

    def _get_headers(self, access_token: str) -> Dict[str, str]:
        return {
            "Authorization": f"Zoho-oauthtoken {access_token}",
            "Content-Type": "application/json;charset=UTF-8",
        }

    @staticmethod
    def _check_response(response: httpx.Response, action_desc: str = "Zoho API call"):
        if response.is_error:
            error_detail = response.text
            try:
                err_json = response.json()
                msg = err_json.get("message")
                code = err_json.get("code")
                if msg:
                    error_detail = f"Zoho Books error [{code}]: {msg}" if code is not None else f"Zoho Books error: {msg}"
            except Exception:
                pass
            logger.error(f"{action_desc} failed ({response.status_code}): {error_detail}")
            raise RuntimeError(f"{action_desc} failed ({response.status_code}): {error_detail}")

    async def fetch_active_contacts(self, force_refresh: bool = False) -> List[ZohoContact]:
        """Fetches all active customer contacts from Zoho Books."""
        import time
        now = time.time()
        cached = ZohoBooksService._tenant_contacts.get(self._tenant_key)
        cache_time = ZohoBooksService._tenant_contacts_cache_time.get(self._tenant_key, 0.0)
        if not force_refresh and cached and (now - cache_time < 300):
            self._cached_contacts = cached
            return cached

        if not self.org_id or not self.refresh_token:
            logger.info("Zoho Books credentials not configured for contacts query. Returning empty list.")
            return []

        try:
            access_token = await self.get_access_token()
            headers = self._get_headers(access_token)
            url = f"{self.books_api_url}/contacts"
            contacts = []
            page = 1
            has_more_page = True

            async with httpx.AsyncClient(timeout=30.0) as client:
                while has_more_page:
                    params = {
                        "organization_id": self.org_id,
                        "filter_by": "Status.Active",
                        "contact_type": "customer",
                        "per_page": 200,
                        "page": page,
                    }
                    response = await client.get(url, headers=headers, params=params)
                    
                    if response.status_code == 401:
                        # Refresh token and retry
                        access_token = await self.get_access_token(force_refresh=True)
                        headers = self._get_headers(access_token)
                        response = await client.get(url, headers=headers, params=params)

                    if response.status_code in (400, 429):
                        err_text = response.text
                        if "rate limit" in err_text.lower() or "exceeded the maximum call" in err_text.lower():
                            logger.warning(f"Zoho Books API rate limit reached fetching contacts ({err_text[:120]}). Preserving existing contacts.")
                            ZohoBooksService._tenant_contacts_cache_time[self._tenant_key] = now
                            if cached:
                                return cached
                            return []

                    response.raise_for_status()
                    data = response.json()
                    raw_contacts = data.get("contacts", [])

                    for c in raw_contacts:
                        contacts.append(
                            ZohoContact(
                                contact_id=str(c.get("contact_id", "")),
                                contact_name=c.get("contact_name", "") or c.get("company_name", ""),
                                company_name=c.get("company_name", ""),
                                email=c.get("email", ""),
                                status=c.get("status", "active"),
                                currency_code=c.get("currency_code", "GHS") or "GHS",
                            )
                        )

                    page_context = data.get("page_context", {})
                    has_more_page = page_context.get("has_more_page", False)
                    page += 1
                    if page > 10:
                        break

            if contacts:
                self._cached_contacts = contacts
                ZohoBooksService._tenant_contacts[self._tenant_key] = contacts
                ZohoBooksService._tenant_contacts_cache_time[self._tenant_key] = now
                logger.info(f"Fetched {len(contacts)} active contacts from Zoho Books for tenant {self._tenant_key}.")
                return contacts
            elif cached:
                return cached
            return []

        except Exception as e:
            logger.warning(f"Failed to fetch live Zoho contacts ({type(e).__name__}: {e or 'check API URL and credentials'}).")
            if cached:
                return cached
            return []

    async def fetch_chart_of_accounts(self) -> List[Dict[str, Any]]:
        """Fetches active Chart of Accounts from Zoho Books REST API."""
        now = time.time()
        cached = ZohoBooksService._tenant_chart_of_accounts.get(self._tenant_key)
        cache_time = ZohoBooksService._tenant_chart_of_accounts_time.get(self._tenant_key, 0.0)
        if cached and (now - cache_time < 3600):
            return cached

        if not self.org_id or not self.refresh_token:
            logger.warning(f"No refresh token or org_id configured for Zoho Books (org: {self.org_id}). Returning empty chart of accounts.")
            return []

        try:
            access_token = await self.get_access_token()
            headers = self._get_headers(access_token)
            url = f"{self.books_api_url}/chartofaccounts"
            params = {"organization_id": self.org_id}

            async with httpx.AsyncClient(timeout=30.0) as client:
                response = await client.get(url, headers=headers, params=params)

                if response.status_code == 401:
                    access_token = await self.get_access_token(force_refresh=True)
                    headers = self._get_headers(access_token)
                    response = await client.get(url, headers=headers, params=params)

                if response.status_code in (400, 429):
                    err_text = response.text
                    if "rate limit" in err_text.lower() or "exceeded the maximum call" in err_text.lower():
                        logger.warning(f"Zoho Books API rate limit reached fetching chart of accounts. Preserving cache.")
                        ZohoBooksService._tenant_chart_of_accounts_time[self._tenant_key] = now
                        if cached:
                            return cached
                        return []

                response.raise_for_status()
                data = response.json()
                raw_accounts = data.get("chartofaccounts", [])

                accounts = []
                for acc in raw_accounts:
                    acc_name = acc.get("account_name", "")
                    acc_type = acc.get("account_type", "")
                    accounts.append(
                        {
                            "account_id": str(acc.get("account_id", "")),
                            "account_code": acc.get("account_code", "") or str(acc.get("account_id", "")),
                            "account_name": acc_name,
                            "account_type": acc_type,
                            "is_suspense": acc_type.lower() in ["suspense", "other_current_liability"] or "uncategorized" in acc_name.lower(),
                        }
                    )

                if accounts:
                    ZohoBooksService._tenant_chart_of_accounts[self._tenant_key] = accounts
                    ZohoBooksService._tenant_chart_of_accounts_time[self._tenant_key] = now
                logger.info(f"Fetched {len(accounts)} chart of accounts from Zoho Books for org {self.org_id}.")
                return accounts
        except Exception as e:
            logger.warning(f"Could not fetch chart of accounts ({e}). Returning cached or empty.")
            if cached:
                return cached
            return []

    async def get_default_sales_account_id(self) -> str:
        """Finds or caches the default Sales / Income account ID in Zoho Books."""
        cached_acc = ZohoBooksService._tenant_sales_accounts.get(self._tenant_key)
        if cached_acc:
            return cached_acc
        if settings.MOCK_MODE or not self.org_id:
            return "acc_sales_default"

        try:
            accounts = await self.fetch_chart_of_accounts()
            # 1. Exact match for standard sales income account names
            for acc in accounts:
                name = (acc.get("account_name") or "").lower().strip()
                acc_type = (acc.get("account_type") or "").lower().strip()
                if name in ("sales", "sales income", "operating income", "general income", "service income") or acc_type == "income":
                    acc_id = str(acc["account_id"]).strip()
                    ZohoBooksService._tenant_sales_accounts[self._tenant_key] = acc_id
                    return acc_id
            # 2. Match any account of type income
            for acc in accounts:
                acc_type = (acc.get("account_type") or "").lower().strip()
                if "income" in acc_type:
                    acc_id = str(acc["account_id"]).strip()
                    ZohoBooksService._tenant_sales_accounts[self._tenant_key] = acc_id
                    return acc_id
        except Exception as e:
            logger.warning(f"Could not retrieve default sales account ID from Zoho Books: {e}")

        return ""

    @retry(
        reraise=True,
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=2, max=10),
        retry=retry_if_exception_type((httpx.RequestError, httpx.HTTPStatusError)),
    )
    async def create_vendor_contact(self, vendor_name: str) -> ZohoContact:
        """Creates a new Vendor contact in Zoho Books."""
        if not self.org_id:
            raise ValueError("Cannot create vendor contact: Zoho Organization ID is not configured.")

        access_token = await self.get_access_token()
        headers = self._get_headers(access_token)
        url = f"{self.books_api_url}/contacts"
        params = {"organization_id": self.org_id}
        payload = {
            "contact_name": vendor_name,
            "company_name": vendor_name,
            "contact_type": "vendor",
        }

        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await client.post(url, headers=headers, params=params, json=payload)
            if response.status_code == 401:
                access_token = await self.get_access_token(force_refresh=True)
                headers = self._get_headers(access_token)
                response = await client.post(url, headers=headers, params=params, json=payload)
            if response.status_code == 400:
                err_text = response.text
                try:
                    err_json = response.json()
                    logger.warning(f"Zoho Books vendor contact creation 400 for '{vendor_name}': {err_json}")
                    if err_json.get("code") == 3062 or "already exists" in str(err_json.get("message", "")).lower():
                        lookup_resp = await client.get(
                            url,
                            headers=headers,
                            params={"organization_id": self.org_id, "contact_name": vendor_name},
                        )
                        if lookup_resp.status_code == 200:
                            contacts = lookup_resp.json().get("contacts", [])
                            if contacts:
                                c0 = contacts[0]
                                existing = ZohoContact(
                                    contact_id=str(c0.get("contact_id", "")),
                                    contact_name=c0.get("contact_name", vendor_name),
                                    company_name=c0.get("company_name", vendor_name),
                                    email=c0.get("email", ""),
                                    status=c0.get("status", "active"),
                                )
                                self._cached_contacts.append(existing)
                                ZohoBooksService._tenant_contacts[self._tenant_key] = self._cached_contacts
                                return existing
                except Exception as lookup_err:
                    logger.warning(f"Failed 3062 vendor lookup for '{vendor_name}': {lookup_err}")
                logger.warning(f"Zoho Books vendor contact creation 400 body: {err_text[:300]}")

            self._check_response(response, f"Zoho Books vendor contact creation for '{vendor_name}'")
            data = response.json()
            c = data.get("contact", {})
            new_vendor = ZohoContact(
                contact_id=str(c.get("contact_id", "")),
                contact_name=c.get("contact_name", ""),
                company_name=c.get("company_name", ""),
                email=c.get("email", ""),
                status=c.get("status", "active"),
            )
            self._cached_contacts.append(new_vendor)
            ZohoBooksService._tenant_contacts[self._tenant_key] = self._cached_contacts
            logger.info(f"Created new Vendor in Zoho Books: {vendor_name}")
            return new_vendor

    async def fetch_active_vendors(self) -> List[ZohoContact]:
        """Fetches active vendor contacts from Zoho Books."""
        if not self.org_id or not self.refresh_token:
            return []
        try:
            access_token = await self.get_access_token()
            headers = self._get_headers(access_token)
            url = f"{self.books_api_url}/contacts"
            vendors: List[ZohoContact] = []
            page = 1
            has_more_page = True
            async with httpx.AsyncClient(timeout=30.0) as client:
                while has_more_page:
                    params = {
                        "organization_id": self.org_id,
                        "filter_by": "Status.Active",
                        "contact_type": "vendor",
                        "per_page": 200,
                        "page": page,
                    }
                    response = await client.get(url, headers=headers, params=params)
                    if response.status_code == 401:
                        access_token = await self.get_access_token(force_refresh=True)
                        headers = self._get_headers(access_token)
                        response = await client.get(url, headers=headers, params=params)
                    response.raise_for_status()
                    data = response.json()
                    for c in data.get("contacts", []):
                        vendors.append(
                            ZohoContact(
                                contact_id=str(c.get("contact_id", "")),
                                contact_name=c.get("contact_name", "") or c.get("company_name", ""),
                                company_name=c.get("company_name", ""),
                                email=c.get("email", ""),
                                status=c.get("status", "active"),
                                currency_code=c.get("currency_code", "GHS") or "GHS",
                            )
                        )
                    has_more_page = bool(data.get("page_context", {}).get("has_more_page", False))
                    page += 1
                    if page > 10:
                        break
            return vendors
        except Exception as e:
            logger.warning(f"Could not fetch live Zoho vendors: {e}")
            return []

    async def find_or_create_vendor_contact(self, vendor_name: str) -> Optional[ZohoContact]:
        """Resolves a Vendor contact by name from Zoho Books (or creates it if absent)."""
        cleaned = (vendor_name or "").strip().lower()
        if not cleaned or not self.can_transact():
            return None
        vendors = await self.fetch_active_vendors()
        for v in vendors:
            if v.contact_name.strip().lower() == cleaned or (v.company_name and v.company_name.strip().lower() == cleaned):
                return v
        for v in vendors:
            if cleaned in v.contact_name.strip().lower() or (v.contact_name and v.contact_name.strip().lower() in cleaned):
                return v
        return await self.create_vendor_contact(vendor_name.strip())

    @retry(
        reraise=True,
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=2, max=10),
        retry=retry_if_exception_type((httpx.RequestError, httpx.HTTPStatusError)),
    )
    async def create_customer_contact(self, customer_name: str, email: str = "") -> ZohoContact:
        """Creates a new Customer contact in Zoho Books."""
        if not self.org_id or not self.refresh_token or not self.client_id or not self.client_secret:
            raise ValueError("Cannot create customer contact: Zoho Books credentials (org_id, refresh_token, client_id, client_secret) are not configured.")

        access_token = await self.get_access_token()
        headers = self._get_headers(access_token)
        url = f"{self.books_api_url}/contacts"
        params = {"organization_id": self.org_id}
        payload = {
            "contact_name": customer_name,
            "company_name": customer_name,
            "contact_type": "customer",
        }
        if email:
            payload["email"] = email

        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await client.post(url, headers=headers, params=params, json=payload)
            if response.status_code == 401:
                access_token = await self.get_access_token(force_refresh=True)
                headers = self._get_headers(access_token)
                response = await client.post(url, headers=headers, params=params, json=payload)

            if response.status_code == 400:
                try:
                    err_json = response.json()
                    # 3062: Contact name already exists
                    if err_json.get("code") == 3062 or "already exists" in str(err_json.get("message", "")).lower():
                        logger.info(f"Customer '{customer_name}' already exists in Zoho Books. Re-fetching active contacts...")
                        contacts = await self.fetch_active_contacts()
                        existing = self.find_contact_by_name(customer_name)
                        if existing:
                            return existing
                except Exception:
                    pass

            self._check_response(response, f"Zoho Books customer contact creation for '{customer_name}'")
            data = response.json()
            c = data.get("contact", {})
            new_customer = ZohoContact(
                contact_id=str(c.get("contact_id", "")),
                contact_name=c.get("contact_name", customer_name),
                company_name=c.get("company_name", customer_name),
                email=c.get("email", email),
                status=c.get("status", "active"),
            )
            self._cached_contacts.append(new_customer)
            ZohoBooksService._tenant_contacts[self._tenant_key] = self._cached_contacts
            logger.info(f"Created new Customer in Zoho Books: {customer_name} (ID: {new_customer.contact_id})")
            return new_customer

    async def fetch_item_catalog(self, force_refresh: bool = False) -> List[ZohoItem]:
        """Fetches active linen/laundry items catalog from Zoho Books."""
        import time
        now = time.time()
        cached = ZohoBooksService._tenant_items.get(self._tenant_key)
        cache_time = ZohoBooksService._tenant_items_cache_time.get(self._tenant_key, 0.0)
        if not force_refresh and cached and (now - cache_time < 300):
            self._cached_items = cached
            return cached

        if not self.org_id or not self.refresh_token:
            logger.info("Zoho Books credentials not configured for items query. Returning standard item catalog fallback.")
            return list(STANDARD_LAUNDRY_ITEMS)

        try:
            access_token = await self.get_access_token()
            headers = self._get_headers(access_token)
            url = f"{self.books_api_url}/items"
            items = []
            page = 1
            has_more_page = True

            async with httpx.AsyncClient(timeout=30.0) as client:
                while has_more_page:
                    params = {
                        "organization_id": self.org_id,
                        "status": "active",
                        "per_page": 200,
                        "page": page,
                    }
                    response = await client.get(url, headers=headers, params=params)
                    if response.status_code == 401:
                        access_token = await self.get_access_token(force_refresh=True)
                        headers = self._get_headers(access_token)
                        response = await client.get(url, headers=headers, params=params)

                    if response.status_code in (400, 429):
                        err_text = response.text
                        if "rate limit" in err_text.lower() or "exceeded the maximum call" in err_text.lower():
                            logger.warning(f"Zoho Books API rate limit reached ({err_text[:120]}). Preserving existing catalog.")
                            ZohoBooksService._tenant_items_cache_time[self._tenant_key] = now
                            if cached:
                                return cached
                            return []

                    response.raise_for_status()
                    data = response.json()
                    raw_items = data.get("items", [])

                    for item in raw_items:
                        item_status = str(item.get("status", "active")).strip().lower()
                        if item_status != "active":
                            continue
                        items.append(
                            ZohoItem(
                                item_id=str(item.get("item_id", "")),
                                name=item.get("name", ""),
                                rate=float(item.get("rate", 0.0)),
                                description=item.get("description", ""),
                                status="active",
                            )
                        )

                    page_context = data.get("page_context", {})
                    has_more_page = page_context.get("has_more_page", False)
                    page += 1
                    if page > 10:
                        break

            if items:
                self._cached_items = items
                ZohoBooksService._tenant_items[self._tenant_key] = items
                ZohoBooksService._tenant_items_cache_time[self._tenant_key] = now
                logger.info(f"Fetched {len(items)} active items from Zoho Books catalog for tenant {self._tenant_key}.")
                return items
            elif cached:
                return cached
            return list(STANDARD_LAUNDRY_ITEMS)

        except Exception as e:
            logger.warning(f"Failed to fetch live Zoho catalog ({type(e).__name__}: {e or 'check API URL and credentials'}). Returning standard catalog fallback.")
            if cached:
                return cached
            return list(STANDARD_LAUNDRY_ITEMS)

    @retry(
        reraise=True,
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=2, max=10),
        retry=retry_if_exception_type((httpx.RequestError, httpx.HTTPStatusError)),
    )
    async def create_item(
        self,
        name: str,
        rate: float = 0.0,
        description: str = "",
        item_type: str = "sales_and_purchases",
    ) -> ZohoItem:
        """Creates a new Item in Zoho Books Item Master catalog."""
        if not self.org_id:
            raise ValueError("Cannot create item: Zoho Organization ID is not configured.")

        access_token = await self.get_access_token()
        headers = self._get_headers(access_token)
        url = f"{self.books_api_url}/items"
        params = {"organization_id": self.org_id}
        payload = {
            "name": name,
            "rate": float(rate or 0.0),
            "description": description or f"Auto-created by S4 Automations for {name}",
            "item_type": item_type,
        }

        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await client.post(url, headers=headers, params=params, json=payload)
            if response.status_code == 401:
                access_token = await self.get_access_token(force_refresh=True)
                headers = self._get_headers(access_token)
                response = await client.post(url, headers=headers, params=params, json=payload)

            response.raise_for_status()
            data = response.json()
            it = data.get("item", {})
            new_item = ZohoItem(
                item_id=str(it.get("item_id", "")),
                name=it.get("name", name),
                rate=float(it.get("rate", rate)),
                description=it.get("description", description),
                status=it.get("status", "active"),
            )
            self._cached_items.append(new_item)
            ZohoBooksService._tenant_items[self._tenant_key] = self._cached_items
            logger.info(f"Created new Item in Zoho Books catalog: {name} (ID: {new_item.item_id}, Rate: {new_item.rate})")
            return new_item

    def find_item_by_name(self, item_name: str) -> Optional[ZohoItem]:
        """Matches an item name against the Zoho Items cache using exact, substring, and fuzzy matching."""
        if not item_name:
            return None
        cleaned_item = item_name.strip().lower()
        clean_key = re.sub(r"^[:;\s\-•.]+", "", cleaned_item).strip()
        no_spaces = re.sub(r"[^a-z0-9]", "", clean_key)

        # 1. Exact match
        for item in self._cached_items:
            i_name = item.name.strip().lower()
            i_clean = re.sub(r"^[:;\s\-•.]+", "", i_name).strip()
            if i_name == cleaned_item or i_clean == clean_key:
                return item

        # 2. No-spaces match (e.g. pillowcase vs pillow case, tablecloth vs table cloth)
        if no_spaces:
            for item in self._cached_items:
                i_no_spaces = re.sub(r"[^a-z0-9]", "", item.name.lower())
                if i_no_spaces == no_spaces or (len(no_spaces) >= 5 and (no_spaces in i_no_spaces or i_no_spaces in no_spaces)):
                    return item

        # 3. Substring match
        for item in self._cached_items:
            i_name = item.name.strip().lower()
            i_clean = re.sub(r"^[:;\s\-•.]+", "", i_name).strip()
            if clean_key in i_name or i_clean in clean_key:
                return item

        # 4. Word-level token match (e.g. "Bath Towel" in "Bath Towel Large" or "Bed Sheet King" in "Bed Sheet (Double / King)")
        words_tx = set([w for w in re.split(r"\s+", clean_key) if len(w) > 1])
        if words_tx:
            for item in self._cached_items:
                i_clean = re.sub(r"^[:;\s\-•.]+", "", item.name.lower()).strip()
                words_cat = set([w for w in re.split(r"\s+", i_clean) if len(w) > 1])
                if words_cat:
                    if words_cat.issubset(words_tx) or words_tx.issubset(words_cat):
                        return item
                    overlap = words_tx.intersection(words_cat)
                    if len(overlap) >= 2:
                        return item

        # 5. Fuzzy similarity match (>= 0.70)
        best_match = None
        highest_ratio = 0.0
        for item in self._cached_items:
            ratio = SequenceMatcher(None, clean_key, item.name.strip().lower()).ratio()
            if ratio > highest_ratio:
                highest_ratio = ratio
                best_match = item

        if highest_ratio >= 0.70 and best_match:
            return best_match

        return None

    def find_contact_by_name(self, client_name: str) -> Optional[ZohoContact]:
        """Matches a client folder name against the Zoho Contacts cache."""
        cleaned_client = client_name.strip().lower()
        
        # 1. Exact match
        for contact in self._cached_contacts:
            if contact.contact_name.strip().lower() == cleaned_client:
                return contact
            if contact.company_name and contact.company_name.strip().lower() == cleaned_client:
                return contact

        # 2. Substring match
        for contact in self._cached_contacts:
            if cleaned_client in contact.contact_name.strip().lower() or (
                contact.company_name and cleaned_client in contact.company_name.strip().lower()
            ):
                return contact
            if contact.contact_name.strip().lower() in cleaned_client:
                return contact

        # 3. Fuzzy similarity match (>= 0.72)
        best_contact = None
        highest_score = 0.0
        for contact in self._cached_contacts:
            name_score = SequenceMatcher(None, cleaned_client, contact.contact_name.strip().lower()).ratio()
            comp_score = (
                SequenceMatcher(None, cleaned_client, contact.company_name.strip().lower()).ratio()
                if contact.company_name
                else 0.0
            )
            max_score = max(name_score, comp_score)
            if max_score > highest_score:
                highest_score = max_score
                best_contact = contact

        if highest_score >= 0.72 and best_contact:
            logger.info(f"Fuzzy matched client '{client_name}' to Zoho contact '{best_contact.contact_name}' (score: {highest_score:.2f})")
            return best_contact

        return None

    @retry(
        reraise=True,
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=2, max=10),
    )
    async def find_existing_draft_invoice(
        self, customer_id: str, month: str, year: int
    ) -> Optional[Dict[str, Any]]:
        """
        Finds an existing draft invoice for this customer and billing month in Zoho Books.
        Returns the full invoice dict with line items if found, else None.
        """
        if not self.org_id or not self.refresh_token:
            return None

        if not customer_id or not str(customer_id).strip().isdigit():
            return None

        access_token = await self.get_access_token()
        headers = self._get_headers(access_token)
        url = f"{self.books_api_url}/invoices"
        params = {
            "organization_id": self.org_id,
            "customer_id": customer_id,
            "status": "draft",
        }

        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await client.get(url, headers=headers, params=params)
            if response.status_code == 401:
                access_token = await self.get_access_token(force_refresh=True)
                headers = self._get_headers(access_token)
                response = await client.get(url, headers=headers, params=params)

            if response.status_code != 200:
                logger.warning(f"Could not query draft invoices for customer {customer_id}: {response.text}")
                return None

            data = response.json()
            invoices = data.get("invoices", [])
            
            target_str = f"{month} {year}".lower()
            matched_inv_id = None

            for inv in invoices:
                # Match by notes/subject containing month & year or date
                inv_notes = str(inv.get("notes", "")).lower()
                inv_date = str(inv.get("date", ""))
                
                # Parse month number
                try:
                    month_num = datetime.strptime(month, "%B").month
                except Exception:
                    month_num = 0
                month_prefix = f"{year:04d}-{month_num:02d}"

                if target_str in inv_notes or (month_num > 0 and inv_date.startswith(month_prefix)):
                    matched_inv_id = inv.get("invoice_id")
                    break

            if not matched_inv_id:
                return None

            # Fetch full invoice details with line items
            detail_url = f"{self.books_api_url}/invoices/{matched_inv_id}"
            detail_res = await client.get(detail_url, headers=headers, params={"organization_id": self.org_id})
            if detail_res.status_code == 200:
                return detail_res.json().get("invoice")

            return None

    @retry(
        reraise=True,
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=2, max=10),
    )
    async def create_draft_invoice(
        self, request: ZohoDraftInvoiceRequest
    ) -> ZohoDraftInvoiceResponse:
        """Creates a Draft Invoice in Zoho Books for approved monthly billing rows."""
        missing = self.get_missing_credentials()
        if missing:
            raise ValueError(
                f"Cannot create draft invoice: Missing Zoho Books credentials: {', '.join(missing)} for org '{self.org_id}'. "
                f"Please configure these credentials in Client Settings > Accounting Platform."
            )

        access_token = await self.get_access_token()
        headers = self._get_headers(access_token)
        url = f"{self.books_api_url}/invoices"
        params = {"organization_id": self.org_id}

        sales_acc_id = await self.get_default_sales_account_id()

        line_items_payload = []
        for li in request.line_items:
            item_entry: Dict[str, Any] = {
                "name": li.name,
                "description": li.description,
                "rate": float(li.rate),
                "quantity": float(li.quantity),
            }
            if li.item_id and str(li.item_id).strip().isdigit():
                item_entry["item_id"] = str(li.item_id).strip()
            elif sales_acc_id:
                item_entry["account_id"] = sales_acc_id
            line_items_payload.append(item_entry)

        payload: Dict[str, Any] = {
            "customer_id": request.customer_id,
            "date": request.date,
            "line_items": line_items_payload,
            "notes": request.notes or "",
            "terms": request.terms or "",
        }
        if request.due_date:
            payload["due_date"] = request.due_date

        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await client.post(url, headers=headers, params=params, json=payload)
            if response.status_code == 401:
                access_token = await self.get_access_token(force_refresh=True)
                headers = self._get_headers(access_token)
                response = await client.post(url, headers=headers, params=params, json=payload)

            self._check_response(response, f"Zoho Books create draft invoice for customer {request.customer_id}")
            data = response.json()
            invoice = data.get("invoice", {})
            invoice_id = str(invoice.get("invoice_id", ""))
            invoice_num = invoice.get("invoice_number", "")
            total_amt = float(invoice.get("total", 0.0))

            logger.info(f"Successfully created Zoho Draft Invoice {invoice_num} (ID: {invoice_id})")
            return ZohoDraftInvoiceResponse(
                code=data.get("code", 0),
                message=data.get("message", "Success"),
                invoice_id=invoice_id,
                invoice_number=invoice_num,
                customer_id=request.customer_id,
                customer_name=invoice.get("customer_name", ""),
                total=total_amt,
                status="draft",
                invoice_url=f"https://books.zoho.com/app#/invoices/{invoice_id}",
                date=invoice.get("date", request.date),
                due_date=invoice.get("due_date", request.due_date),
            )

    async def create_or_append_draft_invoice(
        self,
        request: ZohoDraftInvoiceRequest,
        month: str,
        year: int,
        due_date: Optional[str] = None,
        terms: Optional[str] = None,
    ) -> ZohoDraftInvoiceResponse:
        """
        Checks for an existing draft invoice for this customer and month.
        If found: appends/merges new line items into the existing invoice.
        If not found: creates a fresh draft invoice.
        """
        if due_date:
            request.due_date = due_date
        if terms:
            request.terms = terms

        existing = await self.find_existing_draft_invoice(request.customer_id, month, year)
        key = f"{request.customer_id}_{month}_{year}".lower()

        if not existing:
            return await self.create_draft_invoice(request)

        # Append new items to existing invoice
        invoice_id = existing.get("invoice_id", "")
        invoice_num = existing.get("invoice_number", "")
        existing_items = existing.get("line_items", [])

        sales_acc_id = await self.get_default_sales_account_id()

        # Build merged line items
        combined_items = []
        for old in existing_items:
            entry: Dict[str, Any] = {
                "name": old.get("name", ""),
                "description": old.get("description", ""),
                "rate": float(old.get("rate", 0.0)),
                "quantity": float(old.get("quantity", 0)),
            }
            old_item_id = old.get("item_id", "")
            if old_item_id and str(old_item_id).strip().isdigit():
                entry["item_id"] = str(old_item_id).strip()
            elif old.get("account_id"):
                entry["account_id"] = str(old.get("account_id")).strip()
            elif sales_acc_id:
                entry["account_id"] = sales_acc_id
            combined_items.append(entry)

        for new_li in request.line_items:
            entry = {
                "name": new_li.name,
                "description": new_li.description,
                "rate": float(new_li.rate),
                "quantity": float(new_li.quantity),
            }
            if new_li.item_id and str(new_li.item_id).strip().isdigit():
                entry["item_id"] = str(new_li.item_id).strip()
            elif sales_acc_id:
                entry["account_id"] = sales_acc_id
            combined_items.append(entry)

        if not self.org_id or not self.refresh_token or not self.client_id or not self.client_secret:
            raise ValueError(
                f"Cannot append draft invoice: Zoho Books credentials are not configured for org '{self.org_id}'."
            )

        access_token = await self.get_access_token()
        headers = self._get_headers(access_token)
        url = f"{self.books_api_url}/invoices/{invoice_id}"
        params = {"organization_id": self.org_id}

        payload: Dict[str, Any] = {
            "customer_id": request.customer_id,
            "date": request.date,
            "line_items": combined_items,
            "notes": request.notes or "",
            "terms": request.terms or "",
        }
        if request.due_date:
            payload["due_date"] = request.due_date

        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await client.put(url, headers=headers, params=params, json=payload)
            if response.status_code == 401:
                access_token = await self.get_access_token(force_refresh=True)
                headers = self._get_headers(access_token)
                response = await client.put(url, headers=headers, params=params, json=payload)

            self._check_response(response, f"Zoho Books append to draft invoice {invoice_num}")
            data = response.json()
            updated_inv = data.get("invoice", {})
            updated_total = float(updated_inv.get("total", 0.0))

            logger.info(f"Successfully appended items to Zoho Draft Invoice {invoice_num} (New Total: GHS {updated_total:.2f})")
            return ZohoDraftInvoiceResponse(
                code=data.get("code", 0),
                message=data.get("message", "Appended to existing draft invoice"),
                invoice_id=invoice_id,
                invoice_number=invoice_num,
                customer_id=request.customer_id,
                customer_name=updated_inv.get("customer_name", ""),
                total=updated_total,
                status="draft",
                invoice_url=f"https://books.zoho.com/app#/invoices/{invoice_id}",
                date=updated_inv.get("date", request.date),
                due_date=updated_inv.get("due_date", request.due_date),
            )

    @retry(
        reraise=True,
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=2, max=10),
        retry=retry_if_exception_type((httpx.RequestError, httpx.HTTPStatusError)),
    )
    async def delete_draft_invoice(self, invoice_id: str) -> bool:
        """
        Deletes a draft invoice from Zoho Books.
        HTTP Call: DELETE /api/v3/invoices/{invoice_id}?organization_id={org_id}
        Returns True if deletion succeeded or invoice was already deleted (idempotent).
        """
        if not invoice_id or not str(invoice_id).strip():
            raise ValueError("Cannot delete draft invoice: invoice_id is empty.")

        invoice_id_clean = str(invoice_id).strip()

        if not self.org_id or not self.refresh_token or not self.client_id or not self.client_secret:
            raise ValueError(
                f"Cannot delete draft invoice: Zoho Books credentials are not configured for org '{self.org_id}'."
            )

        # 2. Prepare HTTP request
        access_token = await self.get_access_token()
        headers = self._get_headers(access_token)
        url = f"{self.books_api_url}/invoices/{invoice_id_clean}"
        params = {"organization_id": self.org_id}

        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await client.delete(url, headers=headers, params=params)

            # 3. Handle token expiry retry
            if response.status_code == 401:
                access_token = await self.get_access_token(force_refresh=True)
                headers = self._get_headers(access_token)
                response = await client.delete(url, headers=headers, params=params)

            # 4. Idempotent handling for already-deleted invoices
            if response.status_code == 404:
                logger.info(f"Draft invoice {invoice_id_clean} already deleted or not found in Zoho Books (404).")
                return True

            # 5. Check response
            if response.status_code == 200:
                data = response.json()
                if data.get("code") == 0:
                    logger.info(f"Successfully deleted Zoho draft invoice {invoice_id_clean} for org {self.org_id}.")
                    return True

            self._check_response(response, f"Zoho Books delete draft invoice {invoice_id_clean}")
            logger.info(f"Successfully deleted Zoho draft invoice {invoice_id_clean} for org {self.org_id}.")
            return True

    @retry(
        reraise=True,
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=2, max=10),
        retry=retry_if_exception_type((httpx.RequestError, httpx.HTTPStatusError)),
    )
    async def create_draft_bill(self, request: ZohoDraftBillRequest) -> ZohoDraftBillResponse:
        """Creates a new Draft Vendor Bill in Zoho Books."""
        if not self.org_id:
            raise ValueError("Cannot create draft bill: Zoho Organization ID is not configured.")

        access_token = await self.get_access_token()
        headers = self._get_headers(access_token)
        url = f"{self.books_api_url}/bills"
        params = {"organization_id": self.org_id}

        payload = {
            "vendor_id": request.vendor_id,
            "bill_number": request.bill_number,
            "date": request.date,
            "due_date": request.due_date,
            "line_items": request.line_items,
            "notes": request.notes,
            "status": "draft",
        }

        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await client.post(url, headers=headers, params=params, json=payload)
            if response.status_code == 401:
                access_token = await self.get_access_token(force_refresh=True)
                headers = self._get_headers(access_token)
                response = await client.post(url, headers=headers, params=params, json=payload)

            response.raise_for_status()
            data = response.json()
            bill = data.get("bill", {})
            bill_id = str(bill.get("bill_id", ""))
            bill_num = bill.get("bill_number", "")
            total_amt = float(bill.get("total", 0.0))

            logger.info(f"Successfully created Zoho Draft Bill {bill_num} (ID: {bill_id})")
            return ZohoDraftBillResponse(
                code=data.get("code", 0),
                message=data.get("message", "Success"),
                bill_id=bill_id,
                bill_number=bill_num,
                vendor_id=request.vendor_id,
                vendor_name=bill.get("vendor_name", ""),
                total=total_amt,
                status="draft",
                bill_url=f"https://books.zoho.com/app#/bills/{bill_id}",
            )

    @retry(
        reraise=True,
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=2, max=10),
        retry=retry_if_exception_type((httpx.RequestError, httpx.HTTPStatusError)),
    )
    async def create_customer_payment(
        self, request: ZohoCustomerPaymentRequest
    ) -> ZohoCustomerPaymentResponse:
        """Records a Customer Payment in Zoho Books."""
        if not self.org_id:
            raise ValueError("Cannot create customer payment: Zoho Organization ID is not configured.")

        access_token = await self.get_access_token()
        headers = self._get_headers(access_token)
        url = f"{self.books_api_url}/customerpayments"
        params = {"organization_id": self.org_id}

        payload: Dict[str, Any] = {
            "customer_id": request.customer_id,
            "payment_mode": request.payment_mode,
            "amount": request.amount,
            "date": request.date,
            "reference_number": request.reference_number,
            "description": request.description,
        }
        if request.account_id:
            payload["account_id"] = request.account_id
        if request.invoices:
            payload["invoices"] = [
                {
                    "invoice_id": inv.invoice_id,
                    "amount_applied": inv.amount_applied,
                    "tax_amount_withheld": inv.tax_amount_withheld,
                }
                for inv in request.invoices
            ]

        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await client.post(url, headers=headers, params=params, json=payload)
            if response.status_code == 401:
                access_token = await self.get_access_token(force_refresh=True)
                headers = self._get_headers(access_token)
                response = await client.post(url, headers=headers, params=params, json=payload)

            response.raise_for_status()
            data = response.json()
            payment = data.get("payment", {})
            return ZohoCustomerPaymentResponse(
                code=data.get("code", 0),
                message=data.get("message", "Success"),
                payment_id=str(payment.get("payment_id", "")),
                payment_number=payment.get("payment_number", ""),
                customer_id=request.customer_id,
                customer_name=payment.get("customer_name", ""),
                amount=float(payment.get("amount", request.amount)),
                payment_url=f"https://books.zoho.com/app#/customerpayments/{payment.get('payment_id')}",
            )

    @retry(
        reraise=True,
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=2, max=10),
        retry=retry_if_exception_type((httpx.RequestError, httpx.HTTPStatusError)),
    )
    async def create_vendor_payment(
        self, request: ZohoVendorPaymentRequest
    ) -> ZohoVendorPaymentResponse:
        """Records a Vendor Payment in Zoho Books."""
        if not self.org_id:
            raise ValueError("Cannot create vendor payment: Zoho Organization ID is not configured.")

        access_token = await self.get_access_token()
        headers = self._get_headers(access_token)
        url = f"{self.books_api_url}/vendorpayments"
        params = {"organization_id": self.org_id}

        payload: Dict[str, Any] = {
            "vendor_id": request.vendor_id,
            "payment_mode": request.payment_mode,
            "amount": request.amount,
            "date": request.date,
            "reference_number": request.reference_number,
            "description": request.description,
        }
        if request.paid_through_account_id:
            payload["paid_through_account_id"] = request.paid_through_account_id
        if request.bills:
            payload["bills"] = [{"bill_id": b.bill_id, "amount_applied": b.amount_applied} for b in request.bills]

        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await client.post(url, headers=headers, params=params, json=payload)
            if response.status_code == 401:
                access_token = await self.get_access_token(force_refresh=True)
                headers = self._get_headers(access_token)
                response = await client.post(url, headers=headers, params=params, json=payload)

            response.raise_for_status()
            data = response.json()
            payment = data.get("vendorpayment", {})
            return ZohoVendorPaymentResponse(
                code=data.get("code", 0),
                message=data.get("message", "Success"),
                payment_id=str(payment.get("payment_id", "")),
                payment_number=payment.get("payment_number", ""),
                vendor_id=request.vendor_id,
                vendor_name=payment.get("vendor_name", ""),
                amount=float(payment.get("amount", request.amount)),
                payment_url=f"https://books.zoho.com/app#/vendorpayments/{payment.get('payment_id')}",
            )

    @retry(
        reraise=True,
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=2, max=10),
        retry=retry_if_exception_type((httpx.RequestError, httpx.HTTPStatusError)),
    )
    async def create_direct_expense(self, request: ZohoExpenseRequest) -> ZohoExpenseResponse:
        """Records a direct expense / petty cash disbursement in Zoho Books."""
        if not self.org_id:
            raise ValueError("Cannot create direct expense: Zoho Organization ID is not configured.")

        access_token = await self.get_access_token()
        headers = self._get_headers(access_token)
        url = f"{self.books_api_url}/expenses"
        params = {"organization_id": self.org_id}

        payload: Dict[str, Any] = {
            "account_id": request.account_id,
            "paid_through_account_id": request.paid_through_account_id,
            "date": request.date,
            "amount": request.amount,
            "reference_number": request.reference_number,
            "description": request.description,
        }
        if request.vendor_id:
            payload["vendor_id"] = request.vendor_id

        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await client.post(url, headers=headers, params=params, json=payload)
            if response.status_code == 401:
                access_token = await self.get_access_token(force_refresh=True)
                headers = self._get_headers(access_token)
                response = await client.post(url, headers=headers, params=params, json=payload)

            response.raise_for_status()
            data = response.json()
            expense = data.get("expense", {})
            return ZohoExpenseResponse(
                code=data.get("code", 0),
                message=data.get("message", "Success"),
                expense_id=str(expense.get("expense_id", "")),
                account_name=expense.get("account_name", ""),
                amount=float(expense.get("amount", request.amount)),
                expense_url=f"https://books.zoho.com/app#/expenses/{expense.get('expense_id')}",
            )

    @retry(
        reraise=True,
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=2, max=10),
        retry=retry_if_exception_type((httpx.RequestError, httpx.HTTPStatusError)),
    )
    async def create_credit_note(self, request: ZohoCreditNoteRequest) -> ZohoCreditNoteResponse:
        """Creates a Credit Note in Zoho Books."""
        if not self.org_id:
            raise ValueError("Cannot create credit note: Zoho Organization ID is not configured.")

        access_token = await self.get_access_token()
        headers = self._get_headers(access_token)
        url = f"{self.books_api_url}/creditnotes"
        params = {"organization_id": self.org_id}

        payload: Dict[str, Any] = {
            "customer_id": request.customer_id,
            "date": request.date,
            "line_items": request.line_items,
            "reference_number": request.reference_number,
            "notes": request.notes,
        }
        if request.creditnote_number:
            payload["creditnote_number"] = request.creditnote_number

        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await client.post(url, headers=headers, params=params, json=payload)
            if response.status_code == 401:
                access_token = await self.get_access_token(force_refresh=True)
                headers = self._get_headers(access_token)
                response = await client.post(url, headers=headers, params=params, json=payload)

            response.raise_for_status()
            data = response.json()
            cn = data.get("creditnote", {})
            return ZohoCreditNoteResponse(
                code=data.get("code", 0),
                message=data.get("message", "Success"),
                creditnote_id=str(cn.get("creditnote_id", "")),
                creditnote_number=cn.get("creditnote_number", ""),
                total=float(cn.get("total", 0.0)),
                creditnote_url=f"https://books.zoho.com/app#/creditnotes/{cn.get('creditnote_id')}",
            )

    @retry(
        reraise=True,
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=2, max=10),
        retry=retry_if_exception_type((httpx.RequestError, httpx.HTTPStatusError)),
    )
    async def create_bank_transaction(
        self, request: ZohoBankTransactionRequest
    ) -> ZohoBankTransactionResponse:
        """Feeds a bank statement transaction line into Zoho Books."""
        if not self.org_id:
            raise ValueError("Cannot create bank transaction: Zoho Organization ID is not configured.")

        access_token = await self.get_access_token()
        headers = self._get_headers(access_token)
        url = f"{self.books_api_url}/banktransactions"
        params = {"organization_id": self.org_id}

        payload: Dict[str, Any] = {
            "from_account_id": request.from_account_id,
            "transaction_type": request.transaction_type,
            "date": request.date,
            "amount": request.amount,
            "description": request.description,
            "reference_number": request.reference_number,
            "payee": request.payee,
        }

        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await client.post(url, headers=headers, params=params, json=payload)
            if response.status_code == 401:
                access_token = await self.get_access_token(force_refresh=True)
                headers = self._get_headers(access_token)
                response = await client.post(url, headers=headers, params=params, json=payload)

            response.raise_for_status()
            data = response.json()
            btx = data.get("bank_transaction", {})
            return ZohoBankTransactionResponse(
                code=data.get("code", 0),
                message=data.get("message", "Success"),
                transaction_id=str(btx.get("transaction_id", "")),
                transaction_type=btx.get("transaction_type", request.transaction_type),
                amount=float(btx.get("amount", request.amount)),
                status=btx.get("status", "uncategorized"),
            )

    @retry(
        reraise=True,
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=2, max=10),
        retry=retry_if_exception_type((httpx.RequestError, httpx.HTTPStatusError)),
    )
    async def fetch_bank_accounts(self) -> List[Dict[str, Any]]:
        """Fetches bank accounts registered in Zoho Books API (/bankaccounts)."""
        if not self.org_id:
            return []

        access_token = await self.get_access_token()
        headers = self._get_headers(access_token)
        url = f"{self.books_api_url}/bankaccounts"
        params: Dict[str, Any] = {"organization_id": self.org_id}

        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await client.get(url, headers=headers, params=params)
            if response.status_code == 401:
                access_token = await self.get_access_token(force_refresh=True)
                headers = self._get_headers(access_token)
                response = await client.get(url, headers=headers, params=params)

            response.raise_for_status()
            data = response.json()
            return data.get("bankaccounts", [])

    @retry(
        reraise=True,
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=2, max=10),
        retry=retry_if_exception_type((httpx.RequestError, httpx.HTTPStatusError)),
    )
    async def fetch_bank_transactions(
        self,
        account_id: Optional[str] = None,
        status: Optional[str] = None,
        date_start: Optional[str] = None,
        date_end: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """Fetches bank transactions from Zoho Books API (/banktransactions)."""
        if not self.org_id:
            return []

        access_token = await self.get_access_token()
        headers = self._get_headers(access_token)
        url = f"{self.books_api_url}/banktransactions"
        params: Dict[str, Any] = {"organization_id": self.org_id}
        if account_id:
            params["account_id"] = account_id
        if status and str(status).upper() != "ALL":
            clean_status = str(status).strip().lower()
            params["transaction_status"] = clean_status
        if date_start:
            params["date_start"] = date_start
        if date_end:
            params["date_end"] = date_end

        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await client.get(url, headers=headers, params=params)
            if response.status_code == 401:
                access_token = await self.get_access_token(force_refresh=True)
                headers = self._get_headers(access_token)
                response = await client.get(url, headers=headers, params=params)

            if response.status_code == 400 and "params.mismatch" in response.text:
                logger.info(f"Retrying Zoho /banktransactions for account {account_id} without transaction_status...")
                fallback_params = {k: v for k, v in params.items() if k != "transaction_status"}
                response = await client.get(url, headers=headers, params=fallback_params)

            if response.status_code != 200:
                logger.warning(
                    f"Zoho /banktransactions error ({response.status_code}) for account {account_id}: {response.text}"
                )
                return []

            data = response.json()
            raw_txs = data.get("banktransactions", [])
            if status and str(status).strip().lower() == "uncategorized":
                filtered_txs = []
                for t in raw_txs:
                    t_status = str(t.get("transaction_status") or t.get("status") or "").strip().lower()
                    if t_status in ("categorized", "matched", "manually_added", "excluded"):
                        continue
                    if t_status and t_status != "uncategorized":
                        continue
                    filtered_txs.append(t)
                return filtered_txs
            return raw_txs

    @retry(
        reraise=True,
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=2, max=10),
        retry=retry_if_exception_type((httpx.RequestError, httpx.HTTPStatusError)),
    )
    async def fetch_uncategorized_bank_transactions(
        self,
        account_id: Optional[str] = None,
        date_start: Optional[str] = None,
        date_end: Optional[str] = None,
        bank_account_ids: Optional[List[str]] = None,
    ) -> List[Dict[str, Any]]:
        """Pulls unclassified/uncategorized bank transactions from Zoho Books (/banktransactions?transaction_status=uncategorized).
        Strictly queries bank accounts registered in the Zoho Books Banking module (/bankaccounts).
        """
        if not self.org_id:
            logger.info("No live Zoho credentials/org_id; returning empty uncategorized transactions.")
            return []

        all_uncat: List[Dict[str, Any]] = []
        seen_tx_ids = set()
        try:
            bank_accounts = await self.fetch_bank_accounts()
            # Build filter set of selected banking accounts (ignoring legacy GL codes like 6990, 850, suspense, uncategorized)
            legacy_gl_codes = {"6990", "850", "4990", "999", "suspense", "uncategorized", "all", "*"}
            target_filters = set()
            if account_id and str(account_id).strip().lower() not in legacy_gl_codes:
                target_filters.add(str(account_id).strip().lower())
            if bank_account_ids:
                for bid in bank_account_ids:
                    b_clean = str(bid).strip().lower()
                    if b_clean and b_clean not in legacy_gl_codes:
                        target_filters.add(b_clean)

            # Filter bank_accounts if valid banking account filters were specified and match at least one bank account
            accounts_to_query = bank_accounts or []
            if target_filters and accounts_to_query:
                matched_accounts = [
                    b for b in accounts_to_query
                    if str(b.get("account_id", "")).strip().lower() in target_filters
                    or str(b.get("account_name", "")).strip().lower() in target_filters
                ]
                if matched_accounts:
                    accounts_to_query = matched_accounts

            for bacc in accounts_to_query:
                b_id = str(bacc.get("account_id", ""))
                b_name = bacc.get("account_name") or "Zoho Bank Account"
                if not b_id:
                    continue
                txs = await self.fetch_bank_transactions(
                    account_id=b_id,
                    status="uncategorized",
                    date_start=date_start,
                    date_end=date_end,
                )
                for t in (txs or []):
                    tid = str(t.get("transaction_id", ""))
                    if tid and tid not in seen_tx_ids:
                        seen_tx_ids.add(tid)
                        t["from_account_name"] = b_name
                        t["from_account_id"] = b_id
                        all_uncat.append(t)
        except Exception as err:
            logger.warning(f"Could not iterate bank accounts for uncategorized sync: {err}")

        return all_uncat

    @retry(
        reraise=True,
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=2, max=10),
        retry=retry_if_exception_type((httpx.RequestError, httpx.HTTPStatusError)),
    )
    async def fetch_bank_transaction_matches(
        self,
        transaction_id: str,
    ) -> List[Dict[str, Any]]:
        """Fetches potential matching open invoices, bills, and payments in Zoho Books for an uncategorized transaction."""
        if not self.org_id or not transaction_id:
            return []

        access_token = await self.get_access_token()
        headers = self._get_headers(access_token)
        url = f"{self.books_api_url}/banktransactions/uncategorized/{transaction_id}/match"
        params: Dict[str, Any] = {"organization_id": self.org_id}

        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await client.get(url, headers=headers, params=params)
            if response.status_code == 401:
                access_token = await self.get_access_token(force_refresh=True)
                headers = self._get_headers(access_token)
                response = await client.get(url, headers=headers, params=params)

            if response.status_code != 200:
                logger.warning(f"Could not fetch matches for Zoho bank tx {transaction_id} ({response.status_code}): {response.text}")
                return []

            data = response.json()
            return data.get("matching_transactions", []) or data.get("matching_invoices", []) or []

    async def get_bank_transaction(self, transaction_id: str) -> Optional[Dict[str, Any]]:
        """Fetches bank transaction details by ID from Zoho Books."""
        if not self.org_id or not transaction_id:
            return None
        try:
            access_token = await self.get_access_token()
            headers = self._get_headers(access_token)
            url = f"{self.books_api_url}/banktransactions/{transaction_id}"
            params = {"organization_id": self.org_id}
            async with httpx.AsyncClient(timeout=20.0) as client:
                res = await client.get(url, headers=headers, params=params)
                if res.status_code == 401:
                    access_token = await self.get_access_token(force_refresh=True)
                    headers = self._get_headers(access_token)
                    res = await client.get(url, headers=headers, params=params)
                if res.status_code == 200:
                    data = res.json()
                    return data.get("bank_transaction") or {}
        except Exception as e:
            logger.warning(f"Could not fetch Zoho bank transaction {transaction_id}: {e}")
        return None

    @retry(
        reraise=True,
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=2, max=10),
        retry=retry_if_exception_type((httpx.RequestError, httpx.HTTPStatusError)),
    )
    async def categorize_uncategorized_transaction(
        self,
        transaction_id: str,
        account_id: str,
        payee_name: Optional[str] = None,
        description: Optional[str] = None,
        transaction_type: str = "DEBIT",
        tax_id: Optional[str] = None,
        amount: Optional[float] = None,
        date: Optional[str] = None,
        from_account_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Categorizes an uncategorized bank transaction into Zoho Books.
        If withdrawal/debit: categorizes as expense (or generic expense via /categorize).
        If deposit/credit: categorizes as deposit or customer payment.
        """
        if not self.org_id or not transaction_id:
            raise ValueError("Zoho org_id and transaction_id are required for categorization.")

        # If from_account_id, amount, or date are missing, retrieve transaction details from Zoho
        if not from_account_id or not amount or not date:
            tx_info = await self.get_bank_transaction(transaction_id)
            if tx_info:
                from_account_id = from_account_id or tx_info.get("from_account_id") or tx_info.get("account_id")
                amount = amount if amount is not None else tx_info.get("amount")
                date = date or tx_info.get("date")
                description = description or tx_info.get("description")
                doc = str(tx_info.get("debit_or_credit") or "").strip().lower()
                imported_type = str(tx_info.get("imported_transaction_type") or "").strip().lower()
                debit_amt = float(tx_info.get("debit_amount", 0.0) or 0.0)
                credit_amt = float(tx_info.get("credit_amount", 0.0) or 0.0)
                if doc == "debit" or debit_amt > 0 or imported_type in ("deposit", "inflow"):
                    transaction_type = "CREDIT"
                elif doc == "credit" or credit_amt > 0 or imported_type in ("withdrawal", "expense", "outflow"):
                    transaction_type = "DEBIT"
                elif "debit" in imported_type:
                    transaction_type = "DEBIT"
                elif "credit" in imported_type:
                    transaction_type = "CREDIT"

        access_token = await self.get_access_token()
        headers = self._get_headers(access_token)
        headers["Content-Type"] = "application/json"
        params: Dict[str, Any] = {"organization_id": self.org_id}

        is_withdrawal = str(transaction_type).upper() == "DEBIT"

        async with httpx.AsyncClient(timeout=30.0) as client:
            if is_withdrawal:
                # 1. Primary: Try /categorize/expenses with complete expense schema
                url = f"{self.books_api_url}/banktransactions/uncategorized/{transaction_id}/categorize/expenses"
                body: Dict[str, Any] = {
                    "account_id": account_id,
                }
                if from_account_id:
                    body["paid_through_account_id"] = from_account_id
                if date:
                    body["date"] = date
                if amount is not None:
                    body["amount"] = amount
                if description:
                    body["description"] = description
                if payee_name:
                    body["vendor_name"] = payee_name
                if tax_id:
                    body["tax_id"] = tax_id

                response = await client.post(url, headers=headers, params=params, json=body)
                if response.status_code == 401:
                    access_token = await self.get_access_token(force_refresh=True)
                    headers = self._get_headers(access_token)
                    headers["Content-Type"] = "application/json"
                    response = await client.post(url, headers=headers, params=params, json=body)

                if response.status_code in (200, 201):
                    data = response.json()
                    logger.info(f"Successfully categorized Zoho bank transaction {transaction_id} as expense to account {account_id}.")
                    return data

                resp_text = response.text
                logger.warning(f"Categorize via /expenses returned {response.status_code} ({resp_text}). Attempting universal /categorize...")

                # 2. Fallback: Universal /categorize with valid schema
                gen_url = f"{self.books_api_url}/banktransactions/uncategorized/{transaction_id}/categorize"
                cat_body: Dict[str, Any] = {
                    "from_account_id": from_account_id,
                    "to_account_id": account_id,
                    "transaction_type": "expense",
                    "amount": amount,
                    "date": date,
                }
                if description:
                    cat_body["description"] = description
                cat_body = {k: v for k, v in cat_body.items() if v is not None}

                gen_resp = await client.post(gen_url, headers=headers, params=params, json=cat_body)
                if gen_resp.status_code in (200, 201):
                    data = gen_resp.json()
                    logger.info(f"Successfully categorized Zoho bank transaction {transaction_id} via universal /categorize to account {account_id}.")
                    return data

                err_detail = ""
                try:
                    err_detail = gen_resp.json().get("message") or resp_text
                except Exception:
                    err_detail = gen_resp.text or resp_text
                logger.error(f"Zoho categorization failed for {transaction_id}: {err_detail}")
                raise ValueError(f"Zoho Books error: {err_detail}")

            else:
                # Deposit / Credit transaction
                # 1. Primary: Universal /categorize as deposit
                gen_url = f"{self.books_api_url}/banktransactions/uncategorized/{transaction_id}/categorize"
                cat_body: Dict[str, Any] = {
                    "from_account_id": account_id,
                    "to_account_id": from_account_id,
                    "transaction_type": "deposit",
                    "amount": amount,
                    "date": date,
                }
                if description:
                    cat_body["description"] = description
                cat_body = {k: v for k, v in cat_body.items() if v is not None}

                gen_resp = await client.post(gen_url, headers=headers, params=params, json=cat_body)
                if gen_resp.status_code in (200, 201):
                    data = gen_resp.json()
                    logger.info(f"Successfully categorized Zoho bank transaction {transaction_id} as deposit to account {account_id}.")
                    return data

                # 2. Fallback: /customerpayments if payee is specified
                cust_url = f"{self.books_api_url}/banktransactions/uncategorized/{transaction_id}/categorize/customerpayments"
                cust_body: Dict[str, Any] = {
                    "account_id": account_id,
                }
                if payee_name:
                    cust_body["customer_name"] = payee_name
                if date:
                    cust_body["date"] = date
                if amount is not None:
                    cust_body["amount"] = amount

                cust_resp = await client.post(cust_url, headers=headers, params=params, json=cust_body)
                if cust_resp.status_code in (200, 201):
                    data = cust_resp.json()
                    logger.info(f"Successfully categorized Zoho bank transaction {transaction_id} as customer payment to account {account_id}.")
                    return data

                err_detail = ""
                try:
                    err_detail = gen_resp.json().get("message") or cust_resp.json().get("message")
                except Exception:
                    err_detail = gen_resp.text
                logger.error(f"Zoho categorization failed for deposit {transaction_id}: {err_detail}")
                raise ValueError(f"Zoho Books error: {err_detail}")

    @retry(
        reraise=True,
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=2, max=10),
        retry=retry_if_exception_type((httpx.RequestError, httpx.HTTPStatusError)),
    )
    async def attach_expense_receipt(
        self,
        expense_id: str,
        file_bytes: bytes,
        filename: str,
    ) -> Dict[str, Any]:
        """Uploads receipt or supporting document attachment to an expense in Zoho Books."""
        if not self.org_id or not expense_id:
            raise ValueError("Zoho org_id and expense_id are required.")

        access_token = await self.get_access_token()
        headers = self._get_headers(access_token)
        headers.pop("Content-Type", None)

        url = f"{self.books_api_url}/expenses/{expense_id}/receipt"
        params = {"organization_id": self.org_id}
        files = {"receipt": (filename, file_bytes)}

        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await client.post(url, headers=headers, params=params, files=files)
            if response.status_code == 401:
                access_token = await self.get_access_token(force_refresh=True)
                headers = self._get_headers(access_token)
                headers.pop("Content-Type", None)
                response = await client.post(url, headers=headers, params=params, files=files)

            response.raise_for_status()
            data = response.json()
            logger.info(f"Successfully attached receipt {filename} to Zoho expense {expense_id}.")
            return data

    @retry(
        reraise=True,
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=2, max=10),
        retry=retry_if_exception_type((httpx.RequestError, httpx.HTTPStatusError)),
    )
    async def attach_bill_document(
        self,
        bill_id: str,
        file_bytes: bytes,
        filename: str,
    ) -> Dict[str, Any]:
        """Uploads original vendor invoice document as an attachment to a Vendor Bill in Zoho Books."""
        if not self.org_id or not bill_id:
            raise ValueError("Zoho org_id and bill_id are required.")

        access_token = await self.get_access_token()
        headers = self._get_headers(access_token)
        headers.pop("Content-Type", None)

        url = f"{self.books_api_url}/bills/{bill_id}/attachment"
        params = {"organization_id": self.org_id}
        files = {"attachment": (filename, file_bytes)}

        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await client.post(url, headers=headers, params=params, files=files)
            if response.status_code == 401:
                access_token = await self.get_access_token(force_refresh=True)
                headers = self._get_headers(access_token)
                headers.pop("Content-Type", None)
                response = await client.post(url, headers=headers, params=params, files=files)

            response.raise_for_status()
            data = response.json()
            logger.info(f"Successfully attached document {filename} to Zoho Vendor Bill {bill_id}.")
            return data

    @retry(
        reraise=True,
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=2, max=10),
        retry=retry_if_exception_type((httpx.RequestError, httpx.HTTPStatusError)),
    )
    async def fetch_account_transactions(
        self,
        account_id: str,
        account_name: Optional[str] = None,
        date_start: Optional[str] = None,
        date_end: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """Fetches transactions for a specific chart of accounts or general ledger account from Zoho Books.
        
        Searches across:
        1. /expenses (for expense accounts like 'Uncate Outflows' where entries are created as Expenses)
        2. /registers/{account_id}/transactions (standard Zoho Books ledger register endpoint)
        3. /chartofaccounts/transactions and /chartofaccounts/accounttransactions
        4. /journals (manual journal entries)
        5. /banktransactions?account_id={account_id}
        """
        if not self.org_id:
            return []

        access_token = await self.get_access_token()
        headers = self._get_headers(access_token)

        combined_txs: List[Dict[str, Any]] = []
        seen_keys = set()

        def _add_tx(t: Any):
            if not isinstance(t, dict):
                return
            tid = str(t.get("transaction_id") or t.get("expense_id") or t.get("journal_id") or "")
            tdate = str(t.get("transaction_date") or t.get("date") or "")
            tamt = str(t.get("amount") or t.get("total") or t.get("debit_amount") or "")
            tdesc = str(t.get("description") or t.get("vendor_name") or t.get("customer_name") or "")
            key = f"{tid}:{tdate}:{tamt}:{tdesc}" if tid else f"{tdate}:{tamt}:{tdesc}"
            if key not in seen_keys:
                seen_keys.add(key)
                combined_txs.append(t)

        async with httpx.AsyncClient(timeout=30.0) as client:
            # -------------------------------------------------------------
            # 1. EXPENSES: Query /expenses (Directly captures Expense transactions)
            # -------------------------------------------------------------
            try:
                exp_url = f"{self.books_api_url}/expenses"
                exp_params: Dict[str, Any] = {"organization_id": self.org_id}
                if date_start:
                    exp_params["date_start"] = date_start
                if date_end:
                    exp_params["date_end"] = date_end

                exp_res = await client.get(exp_url, headers=headers, params=exp_params)
                if exp_res.status_code == 401:
                    access_token = await self.get_access_token(force_refresh=True)
                    headers = self._get_headers(access_token)
                    exp_res = await client.get(exp_url, headers=headers, params=exp_params)

                raw_expenses = []
                if exp_res.status_code == 200:
                    raw_expenses = exp_res.json().get("expenses", [])

                # Fallback: if date filter returned 0, fetch all expenses to catch any period
                if not raw_expenses and (date_start or date_end):
                    all_exp_res = await client.get(exp_url, headers=headers, params={"organization_id": self.org_id})
                    if all_exp_res.status_code == 200:
                        raw_expenses = all_exp_res.json().get("expenses", [])

                for exp in raw_expenses:
                    e_acc_id = str(exp.get("account_id", ""))
                    e_paid_id = str(exp.get("paid_through_account_id", ""))
                    e_acc_name = str(exp.get("account_name", "")).strip().lower()
                    target_id = str(account_id)
                    target_name = str(account_name or "").strip().lower()

                    matches = (
                        e_acc_id == target_id
                        or e_paid_id == target_id
                        or (target_name and (e_acc_name == target_name or target_name in e_acc_name))
                    )
                    if matches:
                        formatted_exp = {
                            "transaction_id": exp.get("expense_id") or exp.get("transaction_id"),
                            "expense_id": exp.get("expense_id"),
                            "date": exp.get("date"),
                            "transaction_date": exp.get("date"),
                            "amount": float(exp.get("total", 0.0) or exp.get("amount", 0.0) or exp.get("bcy_total", 0.0) or 0.0),
                            "total": float(exp.get("total", 0.0) or exp.get("amount", 0.0) or 0.0),
                            "debit_amount": float(exp.get("total", 0.0) or exp.get("amount", 0.0) or 0.0),
                            "transaction_type": "EXPENSE",
                            "vendor_name": exp.get("vendor_name"),
                            "customer_name": exp.get("customer_name"),
                            "payee": exp.get("vendor_name") or exp.get("customer_name"),
                            "description": (
                                exp.get("description")
                                or exp.get("vendor_name")
                                or exp.get("customer_name")
                                or f"Expense in {exp.get('account_name', account_name or 'Watched Account')}"
                            ),
                            "reference_number": exp.get("reference_number"),
                            "account_id": e_acc_id or target_id,
                            "account_name": exp.get("account_name") or account_name,
                        }
                        _add_tx(formatted_exp)

                if combined_txs:
                    logger.info(f"Fetched {len(combined_txs)} expense transactions from /expenses for account {account_id} ({account_name}).")
            except Exception as exp_err:
                logger.warning(f"Error querying /expenses for account {account_id}: {exp_err}")

            # -------------------------------------------------------------
            # 2. REGISTERS: /registers/{account_id}/transactions
            # -------------------------------------------------------------
            try:
                reg_url = f"{self.books_api_url}/registers/{account_id}/transactions"
                reg_params: Dict[str, Any] = {"organization_id": self.org_id}
                if date_start and date_end:
                    reg_params["filter_by"] = "TransactionDate.CustomDate"
                    reg_params["from_date"] = date_start
                    reg_params["to_date"] = date_end
                elif date_start:
                    reg_params["from_date"] = date_start
                elif date_end:
                    reg_params["to_date"] = date_end

                r_res = await client.get(reg_url, headers=headers, params=reg_params)
                if r_res.status_code == 401:
                    access_token = await self.get_access_token(force_refresh=True)
                    headers = self._get_headers(access_token)
                    r_res = await client.get(reg_url, headers=headers, params=reg_params)

                r_txs = []
                if r_res.status_code == 200:
                    r_data = r_res.json()
                    raw_candidate = (
                        r_data.get("register_transactions")
                        or r_data.get("account_transactions")
                        or r_data.get("transactions")
                        or []
                    )
                    if isinstance(raw_candidate, dict):
                        raw_candidate = (
                            raw_candidate.get("account_transactions")
                            or raw_candidate.get("transactions")
                            or raw_candidate.get("register_transactions")
                            or []
                        )
                    if isinstance(raw_candidate, list):
                        r_txs = [item for item in raw_candidate if isinstance(item, dict)]
                elif date_start or date_end:
                    # Fallback to no date filter
                    all_r_res = await client.get(reg_url, headers=headers, params={"organization_id": self.org_id})
                    if all_r_res.status_code == 200:
                        all_r_data = all_r_res.json()
                        raw_candidate = (
                            all_r_data.get("register_transactions")
                            or all_r_data.get("account_transactions")
                            or all_r_data.get("transactions")
                            or []
                        )
                        if isinstance(raw_candidate, dict):
                            raw_candidate = (
                                raw_candidate.get("account_transactions")
                                or raw_candidate.get("transactions")
                                or raw_candidate.get("register_transactions")
                                or []
                            )
                        if isinstance(raw_candidate, list):
                            r_txs = [item for item in raw_candidate if isinstance(item, dict)]

                for r_item in r_txs:
                    _add_tx(r_item)
            except Exception as r_err:
                logger.warning(f"Notice querying /registers/{account_id}/transactions: {r_err}")

            # -------------------------------------------------------------
            # 3. CHART OF ACCOUNTS: /chartofaccounts/accounttransactions & /transactions
            # -------------------------------------------------------------
            for coa_endpoint in ["accounttransactions", "transactions"]:
                try:
                    c_url = f"{self.books_api_url}/chartofaccounts/{coa_endpoint}"
                    c_params: Dict[str, Any] = {
                        "organization_id": self.org_id,
                        "account_id": account_id,
                    }
                    if date_start:
                        c_params["date_start"] = date_start
                        c_params["from_date"] = date_start
                    if date_end:
                        c_params["date_end"] = date_end
                        c_params["to_date"] = date_end

                    c_res = await client.get(c_url, headers=headers, params=c_params)
                    if c_res.status_code == 401:
                        access_token = await self.get_access_token(force_refresh=True)
                        headers = self._get_headers(access_token)
                        c_res = await client.get(c_url, headers=headers, params=c_params)

                    c_list = []
                    if c_res.status_code == 200:
                        c_data = c_res.json()
                        raw_c = (
                            c_data.get("account_transactions")
                            or c_data.get("transactions")
                            or c_data.get("chartofaccounts", [])
                        )
                        if isinstance(raw_c, dict):
                            raw_c = raw_c.get("account_transactions") or raw_c.get("transactions") or []
                        if isinstance(raw_c, list):
                            c_list = [item for item in raw_c if isinstance(item, dict)]

                    # Fallback to fetch all transactions without date restriction
                    if not c_list and (date_start or date_end):
                        all_c_res = await client.get(c_url, headers=headers, params={"organization_id": self.org_id, "account_id": account_id})
                        if all_c_res.status_code == 200:
                            all_c_data = all_c_res.json()
                            raw_c = (
                                all_c_data.get("account_transactions")
                                or all_c_data.get("transactions")
                                or all_c_data.get("chartofaccounts", [])
                            )
                            if isinstance(raw_c, dict):
                                raw_c = raw_c.get("account_transactions") or raw_c.get("transactions") or []
                            if isinstance(raw_c, list):
                                c_list = [item for item in raw_c if isinstance(item, dict)]

                    for c_item in (c_list or []):
                        _add_tx(c_item)
                except Exception as coa_err:
                    logger.debug(f"Notice querying /chartofaccounts/{coa_endpoint}: {coa_err}")

            # -------------------------------------------------------------
            # 4. JOURNALS: /journals (Manual journals affecting account)
            # -------------------------------------------------------------
            try:
                j_url = f"{self.books_api_url}/journals"
                j_params: Dict[str, Any] = {"organization_id": self.org_id}
                if date_start:
                    j_params["date_start"] = date_start
                if date_end:
                    j_params["date_end"] = date_end

                j_res = await client.get(j_url, headers=headers, params=j_params)
                if j_res.status_code == 200:
                    j_list = j_res.json().get("journals", [])
                    for j_item in j_list:
                        j_account_id = str(j_item.get("account_id", ""))
                        if j_account_id == str(account_id):
                            _add_tx(j_item)
            except Exception as j_err:
                logger.debug(f"Notice querying /journals: {j_err}")

            # -------------------------------------------------------------
            # 5. CUSTOMER PAYMENTS: /customerpayments (Inflows / payments deposited to account)
            # -------------------------------------------------------------
            try:
                cp_url = f"{self.books_api_url}/customerpayments"
                cp_params: Dict[str, Any] = {"organization_id": self.org_id}
                if date_start:
                    cp_params["date_start"] = date_start
                if date_end:
                    cp_params["date_end"] = date_end

                cp_res = await client.get(cp_url, headers=headers, params=cp_params)
                if cp_res.status_code == 200:
                    raw_payments = cp_res.json().get("customerpayments", [])
                    for cp in raw_payments:
                        cp_acc_id = str(cp.get("account_id", ""))
                        cp_acc_name = str(cp.get("account_name", "")).strip().lower()
                        target_id = str(account_id)
                        target_name = str(account_name or "").strip().lower()
                        if cp_acc_id == target_id or (target_name and (cp_acc_name == target_name or target_name in cp_acc_name)):
                            _add_tx({
                                "transaction_id": cp.get("payment_id"),
                                "date": cp.get("date"),
                                "transaction_date": cp.get("date"),
                                "amount": float(cp.get("amount", 0.0) or cp.get("bcy_amount", 0.0) or 0.0),
                                "credit_amount": float(cp.get("amount", 0.0) or 0.0),
                                "transaction_type": "CREDIT",
                                "customer_name": cp.get("customer_name"),
                                "payee": cp.get("customer_name"),
                                "description": cp.get("description") or cp.get("reference_number") or f"Payment from {cp.get('customer_name')}",
                                "reference_number": cp.get("payment_number") or cp.get("reference_number"),
                                "account_id": cp_acc_id or target_id,
                                "account_name": cp.get("account_name") or account_name,
                            })
            except Exception as cp_err:
                logger.debug(f"Notice querying /customerpayments: {cp_err}")

            # -------------------------------------------------------------
            # 6. BANK TRANSACTIONS: /banktransactions?account_id={account_id}
            # -------------------------------------------------------------
            try:
                b_url = f"{self.books_api_url}/banktransactions"
                b_params: Dict[str, Any] = {
                    "organization_id": self.org_id,
                    "account_id": account_id,
                }
                if date_start:
                    b_params["from_date"] = date_start
                if date_end:
                    b_params["to_date"] = date_end

                b_res = await client.get(b_url, headers=headers, params=b_params)
                if b_res.status_code == 200:
                    b_txs = b_res.json().get("banktransactions", [])
                    if not b_txs and (date_start or date_end):
                        all_b_res = await client.get(b_url, headers=headers, params={"organization_id": self.org_id, "account_id": account_id})
                        if all_b_res.status_code == 200:
                            b_txs = all_b_res.json().get("banktransactions", [])
                    for b_item in b_txs:
                        _add_tx(b_item)
            except Exception as b_err:
                logger.debug(f"Notice querying /banktransactions for account {account_id}: {b_err}")

            # -------------------------------------------------------------
            # 7. VENDOR BILLS & PAYMENTS: /bills & /vendorpayments
            # -------------------------------------------------------------
            try:
                bill_url = f"{self.books_api_url}/bills"
                bill_params: Dict[str, Any] = {"organization_id": self.org_id}
                if date_start:
                    bill_params["date_start"] = date_start
                if date_end:
                    bill_params["date_end"] = date_end

                bill_res = await client.get(bill_url, headers=headers, params=bill_params)
                if bill_res.status_code == 200:
                    raw_bills = bill_res.json().get("bills", [])
                    for b in raw_bills:
                        b_acc_id = str(b.get("account_id", ""))
                        b_acc_name = str(b.get("account_name", "")).strip().lower()
                        target_id = str(account_id)
                        target_name = str(account_name or "").strip().lower()
                        if b_acc_id == target_id or (target_name and (b_acc_name == target_name or target_name in b_acc_name)):
                            _add_tx({
                                "transaction_id": b.get("bill_id"),
                                "bill_id": b.get("bill_id"),
                                "date": b.get("date"),
                                "transaction_date": b.get("date"),
                                "amount": float(b.get("total", 0.0) or b.get("bcy_total", 0.0) or 0.0),
                                "debit_amount": float(b.get("total", 0.0) or 0.0),
                                "transaction_type": "DEBIT",
                                "vendor_name": b.get("vendor_name"),
                                "payee": b.get("vendor_name"),
                                "description": b.get("description") or f"Bill {b.get('bill_number')} - {b.get('vendor_name')}",
                                "reference_number": b.get("bill_number") or b.get("reference_number"),
                                "account_id": b_acc_id or target_id,
                                "account_name": b.get("account_name") or account_name,
                            })
            except Exception as bill_err:
                logger.debug(f"Notice querying /bills: {bill_err}")

            try:
                vp_url = f"{self.books_api_url}/vendorpayments"
                vp_params: Dict[str, Any] = {"organization_id": self.org_id}
                if date_start:
                    vp_params["date_start"] = date_start
                if date_end:
                    vp_params["date_end"] = date_end

                vp_res = await client.get(vp_url, headers=headers, params=vp_params)
                if vp_res.status_code == 200:
                    raw_vps = vp_res.json().get("vendorpayments", [])
                    for vp in raw_vps:
                        vp_paid_id = str(vp.get("paid_through_account_id", ""))
                        vp_paid_name = str(vp.get("paid_through_account_name", "")).strip().lower()
                        target_id = str(account_id)
                        target_name = str(account_name or "").strip().lower()
                        if vp_paid_id == target_id or (target_name and (vp_paid_name == target_name or target_name in vp_paid_name)):
                            _add_tx({
                                "transaction_id": vp.get("payment_id"),
                                "payment_id": vp.get("payment_id"),
                                "date": vp.get("date"),
                                "transaction_date": vp.get("date"),
                                "amount": float(vp.get("amount", 0.0) or vp.get("bcy_amount", 0.0) or 0.0),
                                "debit_amount": float(vp.get("amount", 0.0) or 0.0),
                                "transaction_type": "DEBIT",
                                "vendor_name": vp.get("vendor_name"),
                                "payee": vp.get("vendor_name"),
                                "description": vp.get("description") or f"Vendor Payment to {vp.get('vendor_name')}",
                                "reference_number": vp.get("payment_number") or vp.get("reference_number"),
                                "account_id": vp_paid_id or target_id,
                                "account_name": vp.get("paid_through_account_name") or account_name,
                            })
            except Exception as vp_err:
                logger.debug(f"Notice querying /vendorpayments: {vp_err}")

        logger.info(f"Total transactions fetched for account {account_id} ({account_name or ''}): {len(combined_txs)}.")
        return combined_txs

    @retry(
        reraise=True,
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=2, max=10),
        retry=retry_if_exception_type((httpx.RequestError, httpx.HTTPStatusError)),
    )
    async def create_journal_entry(self, request: ZohoJournalRequest) -> ZohoJournalResponse:
        """Posts a balanced double-entry manual journal into Zoho Books."""
        if not self.org_id:
            raise ValueError("Cannot create journal entry: Zoho Organization ID is not configured.")

        access_token = await self.get_access_token()
        headers = self._get_headers(access_token)
        url = f"{self.books_api_url}/journalentries"
        params = {"organization_id": self.org_id}

        payload: Dict[str, Any] = {
            "journal_date": request.journal_date,
            "journal_entries": [
                {
                    "account_id": e.account_id,
                    "debit_or_credit": e.debit_or_credit,
                    "amount": e.amount,
                    "description": e.description,
                }
                for e in request.journal_entries
            ],
            "reference_number": request.reference_number,
            "notes": request.notes,
        }

        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await client.post(url, headers=headers, params=params, json=payload)
            if response.status_code == 401:
                access_token = await self.get_access_token(force_refresh=True)
                headers = self._get_headers(access_token)
                response = await client.post(url, headers=headers, params=params, json=payload)

            response.raise_for_status()
            data = response.json()
            jrnl = data.get("journal_entry", {})
            return ZohoJournalResponse(
                code=data.get("code", 0),
                message=data.get("message", "Success"),
                journal_id=str(jrnl.get("journal_id", "")),
                journal_date=jrnl.get("journal_date", request.journal_date),
                total=float(jrnl.get("total", 0.0)),
                journal_url=f"https://books.zoho.com/app#/journals/{jrnl.get('journal_id')}",
            )



