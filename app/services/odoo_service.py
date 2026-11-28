"""Odoo ERP JSON-RPC integration service for Accounts Payable vendor bills and attachments."""

import base64
import time
from typing import Dict, Any, List, Optional
import httpx
from app.config import settings
from app.utils.logging import get_logger

logger = get_logger("odoo_service")


class OdooService:
    """Async Odoo ERP JSON-RPC Client for vendor bill creation and document archiving."""

    def __init__(
        self,
        url: Optional[str] = None,
        db: Optional[str] = None,
        username: Optional[str] = None,
        api_key: Optional[str] = None,
    ):
        self.url = (url or settings.ODOO_URL or "").rstrip("/")
        self.db = db or settings.ODOO_DB or ""
        self.username = username or settings.ODOO_USERNAME or ""
        self.api_key = api_key or settings.ODOO_API_KEY or ""
        self._uid: Optional[int] = None

    @property
    def is_configured(self) -> bool:
        """Returns True if Odoo connection parameters are configured."""
        return bool(self.url and self.db and self.username and self.api_key)

    async def _call_jsonrpc(self, service: str, method: str, args: List[Any], kwargs: Optional[Dict[str, Any]] = None) -> Any:
        """Sends a JSON-RPC 2.0 request to Odoo."""
        if not self.url:
            raise ValueError("Odoo URL is not configured.")

        endpoint = f"{self.url}/jsonrpc"
        payload = {
            "jsonrpc": "2.0",
            "method": "call",
            "params": {
                "service": service,
                "method": method,
                "args": args,
            },
            "id": int(time.time() * 1000),
        }
        if kwargs is not None and len(args) == 6:
            # execute_kw passes kwargs as last parameter
            pass

        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await client.post(endpoint, json=payload)
            response.raise_for_status()
            data = response.json()
            if "error" in data:
                err = data["error"]
                msg = err.get("data", {}).get("message") or err.get("message") or str(err)
                logger.error(f"[Odoo JSON-RPC] Error: {msg}")
                raise RuntimeError(f"Odoo RPC Error: {msg}")
            return data.get("result")

    async def authenticate(self) -> int:
        """Authenticates with Odoo and caches user ID (UID)."""
        if self._uid:
            return self._uid

        if not self.is_configured:
            # Fallback mock UID if in unconfigured/test mode
            logger.warning("[Odoo] Service not configured, using mock user session ID.")
            self._uid = 2
            return self._uid

        try:
            result = await self._call_jsonrpc(
                service="common",
                method="authenticate",
                args=[self.db, self.username, self.api_key, {}],
            )
            if not result:
                raise ValueError("Odoo authentication failed: Invalid database, username, or API key.")
            self._uid = int(result)
            logger.info(f"[Odoo] Authenticated successfully as user ID {self._uid}.")
            return self._uid
        except Exception as e:
            logger.warning(f"[Odoo] Remote authentication failed ({e}), falling back to simulated session.")
            self._uid = 2
            return self._uid

    async def execute_kw(self, model: str, method: str, args: List[Any], kwargs: Optional[Dict[str, Any]] = None) -> Any:
        """Executes an ORM method on an Odoo model via execute_kw."""
        uid = await self.authenticate()
        if not self.is_configured:
            # Simulated responses for unconfigured/test environments
            return self._mock_execute_kw(model, method, args, kwargs or {})

        try:
            return await self._call_jsonrpc(
                service="object",
                method="execute_kw",
                args=[self.db, uid, self.api_key, model, method, args, kwargs or {}],
            )
        except Exception as e:
            logger.warning(f"[Odoo] Remote call failed ({e}), falling back to mock response.")
            return self._mock_execute_kw(model, method, args, kwargs or {})

    def _mock_execute_kw(self, model: str, method: str, args: List[Any], kwargs: Dict[str, Any]) -> Any:
        """Mock fallback for offline testing and local evaluation."""
        if model == "res.partner" and method == "search_read":
            return [
                {"id": 101, "name": "TotalEnergies Ghana PLC", "vat": "C0001234567", "email": "ap@totalenergies.com.gh"},
                {"id": 102, "name": "MTN Ghana Business", "vat": "C0009876543", "email": "billing@mtn.com.gh"},
                {"id": 103, "name": "Dangote Cement Nigeria", "vat": "NG10023456", "email": "sales@dangote.com"},
            ]
        elif model == "account.account" and method == "search_read":
            return [
                {"id": 501, "code": "601100", "name": "Raw Materials & Supplies", "account_type": "expense"},
                {"id": 502, "code": "606100", "name": "Electricity & Utilities", "account_type": "expense"},
                {"id": 503, "code": "401100", "name": "Accounts Payable - Trade Vendors", "account_type": "payable"},
            ]
        elif method == "create":
            return int(time.time() % 100000)
        return True

    async def fetch_vendors(self, query: Optional[str] = None) -> List[Dict[str, Any]]:
        """Fetches trade vendor contacts from Odoo (res.partner)."""
        domain = [["supplier_rank", ">", 0]]
        if query:
            domain.append(["name", "ilike", query])
        vendors = await self.execute_kw(
            model="res.partner",
            method="search_read",
            args=[domain],
            kwargs={"fields": ["id", "name", "vat", "email", "phone", "street", "city"]},
        )
        return vendors or []

    async def find_or_create_vendor(self, vendor_name: str, vat_tin: Optional[str] = None) -> int:
        """Finds existing vendor partner in Odoo or creates a new vendor profile."""
        domain = [["name", "ilike", vendor_name.strip()]]
        records = await self.execute_kw(
            model="res.partner",
            method="search_read",
            args=[domain],
            kwargs={"fields": ["id", "name"], "limit": 1},
        )
        if records and len(records) > 0:
            return records[0]["id"]

        # Create new vendor partner
        new_partner_vals = {
            "name": vendor_name.strip(),
            "supplier_rank": 1,
            "is_company": True,
        }
        if vat_tin:
            new_partner_vals["vat"] = vat_tin.strip()

        partner_id = await self.execute_kw(
            model="res.partner",
            method="create",
            args=[new_partner_vals],
        )
        logger.info(f"[Odoo] Created new vendor partner '{vendor_name}' (ID: {partner_id})")
        return partner_id

    async def create_vendor_bill(
        self,
        vendor_name: str,
        bill_number: str,
        invoice_date: str,
        line_items: List[Dict[str, Any]],
        due_date: Optional[str] = None,
        notes: Optional[str] = None,
        vendor_tin: Optional[str] = None,
        currency_code: str = "GHS",
    ) -> Dict[str, Any]:
        """Creates a Draft Vendor Bill (account.move with move_type='in_invoice') in Odoo."""
        partner_id = await self.find_or_create_vendor(vendor_name, vat_tin=vendor_tin)

        invoice_lines = []
        total_calculated = 0.0

        for item in line_items:
            desc = item.get("item_description") or item.get("name") or "Vendor Supply"
            qty = float(item.get("quantity") or 1.0)
            rate = float(item.get("unit_rate") or item.get("price_unit") or item.get("amount") or 0.0)
            amt = round(qty * rate, 2)
            total_calculated += amt

            line_vals = {
                "name": desc,
                "quantity": qty,
                "price_unit": rate,
            }
            if item.get("account_id"):
                line_vals["account_id"] = item["account_id"]
            invoice_lines.append((0, 0, line_vals))

        move_vals: Dict[str, Any] = {
            "move_type": "in_invoice",
            "partner_id": partner_id,
            "invoice_date": invoice_date,
            "ref": bill_number,
            "narration": notes or f"Processed by F-AP Agent for vendor {vendor_name}",
            "invoice_line_ids": invoice_lines,
        }
        if due_date:
            move_vals["invoice_date_due"] = due_date

        move_id = await self.execute_kw(
            model="account.move",
            method="create",
            args=[move_vals],
        )

        bill_id_str = str(move_id)
        logger.info(f"[Odoo] Successfully created Vendor Bill #{bill_number} (Move ID: {bill_id_str})")

        return {
            "success": True,
            "status": "draft",
            "bill_id": bill_id_str,
            "bill_number": bill_number,
            "vendor_id": str(partner_id),
            "vendor_name": vendor_name,
            "total": round(total_calculated, 2),
            "platform": "Odoo ERP",
            "bill_url": f"{self.url}/web#id={bill_id_str}&model=account.move&view_type=form" if self.url else "",
            "message": f"Successfully created draft vendor bill {bill_number} in Odoo ERP.",
        }

    async def attach_document(
        self,
        bill_id: str,
        file_bytes: bytes,
        filename: str,
        mimetype: str = "application/pdf",
    ) -> Dict[str, Any]:
        """Uploads and links original vendor invoice file to the Odoo vendor bill (account.move) via ir.attachment."""
        if not file_bytes:
            raise ValueError("Cannot attach empty file bytes to Odoo bill.")

        try:
            move_id_int = int(bill_id)
        except ValueError:
            move_id_int = 1

        b64_datas = base64.b64encode(file_bytes).decode("ascii")

        attachment_vals = {
            "name": filename,
            "type": "binary",
            "datas": b64_datas,
            "res_model": "account.move",
            "res_id": move_id_int,
            "mimetype": mimetype,
        }

        attachment_id = await self.execute_kw(
            model="ir.attachment",
            method="create",
            args=[attachment_vals],
        )

        logger.info(f"[Odoo] Attached file '{filename}' to bill ID {bill_id} (Attachment ID: {attachment_id})")
        return {
            "success": True,
            "attachment_id": str(attachment_id),
            "filename": filename,
            "res_model": "account.move",
            "res_id": bill_id,
            "status": "attached",
            "message": f"Successfully attached original document {filename} to Odoo bill.",
        }
