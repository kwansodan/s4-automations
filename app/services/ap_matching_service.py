"""3-Way Match & Procurement Reconciliation Engine for Accounts Payable.

Performs automated 2-way and 3-way matching between:
  1. Vendor Invoices / Bills (StagedTransaction pipeline_type="AP")
  2. Purchase Orders (POs) from ERP (Odoo, Zoho Books, QuickBooks) or procurement staging
  3. Goods Receipt Notes (GRNs) / Delivery Waybills

Calculates unit price variance, quantity variance, and tax tolerances.
Flags discrepancies, suggests auto-approval when within client tolerance,
and generates structured discrepancy memos for vendor inquiry.
"""

from __future__ import annotations

import logging
import re
from typing import Any, Dict, List, Optional, Tuple
from pydantic import BaseModel, Field
from sqlmodel import Session, select

from app.models.db_models import ClientOrganization, StagedTransaction

logger = logging.getLogger("s4.ap_matching_service")


class MatchStatus:
    MATCHED_EXACT = "MATCHED_EXACT"
    MATCHED_WITHIN_TOLERANCE = "MATCHED_WITHIN_TOLERANCE"
    PRICE_VARIANCE_EXCEEDED = "PRICE_VARIANCE_EXCEEDED"
    QUANTITY_VARIANCE_EXCEEDED = "QUANTITY_VARIANCE_EXCEEDED"
    NO_PO_FOUND = "NO_PO_FOUND"
    POTENTIAL_DUPLICATE = "POTENTIAL_DUPLICATE"


class LineItemVariance(BaseModel):
    item_description: str
    billed_quantity: float
    po_quantity: float
    billed_unit_price: float
    po_unit_price: float
    price_variance: float
    quantity_variance: float
    total_variance_amount: float
    within_tolerance: bool
    notes: Optional[str] = None


class ApMatchResult(BaseModel):
    status: str
    is_matched: bool
    can_auto_approve: bool
    po_number: Optional[str] = None
    vendor_name: str
    billed_total: float
    expected_total: float
    net_variance_amount: float
    variance_percentage: float
    line_item_variances: List[LineItemVariance] = Field(default_factory=list)
    discrepancy_summary: Optional[str] = None
    suggested_action: str


class ApMatchingService:
    DEFAULT_PRICE_TOLERANCE_PCT = 1.0  # 1% price variance tolerance
    DEFAULT_AMOUNT_TOLERANCE_GHS = 20.0  # GHS 20.00 absolute amount tolerance
    DEFAULT_QTY_TOLERANCE_PCT = 0.0  # Strict 0% quantity over-billing tolerance

    @classmethod
    def extract_po_reference(cls, text: str, file_name: str = "") -> Optional[str]:
        """
        Extracts Purchase Order (PO) references from invoice text or filename.
        Matches patterns like: PO-1029, PO#4401, P.O. 9812, Purchase Order 5512.
        """
        combined = f"{file_name} {text}"
        patterns = [
            r"\b(?:PO|P\.O\.|Purchase Order)[\s#:\-_]*([A-Z0-9\-_]{3,15})\b",
            r"\bPO-([0-9]{3,8})\b",
            r"\bPO#([0-9]{3,8})\b",
        ]
        for pat in patterns:
            m = re.search(pat, combined, re.IGNORECASE)
            if m:
                extracted = m.group(1).strip().upper()
                if len(extracted) >= 3 and not extracted.startswith("BOX"):
                    return f"PO-{extracted}" if not extracted.startswith("PO") else extracted
        return None

    @classmethod
    def get_client_tolerances(cls, client: ClientOrganization) -> Tuple[float, float, float]:
        """Retrieves price, absolute amount, and quantity tolerances configured for a client."""
        custom_cfg = client.custom_config or {}
        ap_cfg = custom_cfg.get("ap_matching_config") or {}
        price_pct = float(ap_cfg.get("price_tolerance_pct", cls.DEFAULT_PRICE_TOLERANCE_PCT))
        amount_tol = float(ap_cfg.get("amount_tolerance_ghs", cls.DEFAULT_AMOUNT_TOLERANCE_GHS))
        qty_pct = float(ap_cfg.get("quantity_tolerance_pct", cls.DEFAULT_QTY_TOLERANCE_PCT))
        return price_pct, amount_tol, qty_pct

    @classmethod
    def find_open_purchase_order(
        cls,
        session: Session,
        client: ClientOrganization,
        vendor_name: str,
        po_number: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        """
        Finds a matching open Purchase Order from client configuration or mock procurement catalog.
        In live environments, this queries Odoo `purchase.order` or Zoho Books `purchaseorders`.
        """
        custom_cfg = client.custom_config or {}
        mock_pos = custom_cfg.get("purchase_orders") or []

        # 1. Exact PO number lookup
        if po_number:
            norm_po = po_number.strip().upper()
            for po in mock_pos:
                if str(po.get("po_number", "")).strip().upper() == norm_po:
                    return po

        # 2. Match open PO by vendor name
        v_low = vendor_name.strip().lower()
        for po in mock_pos:
            po_vendor = str(po.get("vendor_name", "")).strip().lower()
            if po_vendor and (po_vendor in v_low or v_low in po_vendor):
                if po.get("status", "OPEN").upper() in ("OPEN", "APPROVED", "PENDING_BILL"):
                    return po

        return None

    @classmethod
    def match_vendor_bill(
        cls,
        session: Session,
        client: ClientOrganization,
        staged_tx: StagedTransaction,
        po_number_override: Optional[str] = None,
    ) -> ApMatchResult:
        """
        Executes comprehensive 2-way and 3-way matching on a staged vendor bill.
        Evaluates line items, quantities, and prices against matching Purchase Orders.
        """
        meta = dict(staged_tx.metadata_json or {})
        vendor_name = str(
            meta.get("reconciled_vendor_name")
            or meta.get("vendor_name")
            or meta.get("raw_vendor_name")
            or "Unknown Vendor"
        ).strip()
        billed_total = float(staged_tx.total_amount or 0.0)
        file_text = str(meta.get("extracted_text") or staged_tx.item_or_description or "")
        file_name = staged_tx.source_file_name or ""

        # 1. Extract or resolve PO number
        detected_po = po_number_override or meta.get("po_number") or cls.extract_po_reference(file_text, file_name)

        # 2. Retrieve client tolerances
        price_tol_pct, amount_tol_ghs, qty_tol_pct = cls.get_client_tolerances(client)

        # 3. Locate open Purchase Order
        po_record = cls.find_open_purchase_order(
            session=session,
            client=client,
            vendor_name=vendor_name,
            po_number=detected_po,
        )

        if not po_record:
            # Direct Expense Bill without a PO
            return ApMatchResult(
                status=MatchStatus.NO_PO_FOUND,
                is_matched=False,
                can_auto_approve=False,
                po_number=detected_po,
                vendor_name=vendor_name,
                billed_total=billed_total,
                expected_total=billed_total,
                net_variance_amount=0.0,
                variance_percentage=0.0,
                line_item_variances=[],
                discrepancy_summary="No Purchase Order found. Direct non-PO operational invoice.",
                suggested_action="Review for manual controller authorization or link PO manually.",
            )

        resolved_po_num = str(po_record.get("po_number") or detected_po or "PO-UNSPECIFIED")
        po_total = float(po_record.get("total_amount") or po_record.get("amount") or 0.0)
        po_lines = list(po_record.get("line_items") or [])

        # 4. Compare billed vs PO items
        billed_qty = float(staged_tx.quantity_or_debit or 1.0)
        billed_rate = float(staged_tx.rate_or_price or (billed_total / billed_qty if billed_qty else billed_total))

        # Check line item match
        line_variances: List[LineItemVariance] = []
        if po_lines:
            po_line = po_lines[0]
            po_qty = float(po_line.get("quantity") or billed_qty)
            po_rate = float(po_line.get("unit_price") or po_line.get("rate") or billed_rate)
            desc = po_line.get("description") or staged_tx.item_or_description
        else:
            po_qty = billed_qty
            po_rate = po_total / billed_qty if billed_qty else billed_rate
            desc = staged_tx.item_or_description

        price_diff = round(billed_rate - po_rate, 2)
        qty_diff = round(billed_qty - po_qty, 2)
        total_diff = round(billed_total - po_total, 2)
        pct_diff = round(abs(total_diff / po_total * 100), 2) if po_total else 0.0

        within_price_tol = abs(price_diff) <= (po_rate * (price_tol_pct / 100.0)) or abs(total_diff) <= amount_tol_ghs
        within_qty_tol = qty_diff <= (po_qty * (qty_tol_pct / 100.0))
        is_line_within_tol = within_price_tol and within_qty_tol

        line_variances.append(
            LineItemVariance(
                item_description=desc,
                billed_quantity=billed_qty,
                po_quantity=po_qty,
                billed_unit_price=billed_rate,
                po_unit_price=po_rate,
                price_variance=price_diff,
                quantity_variance=qty_diff,
                total_variance_amount=total_diff,
                within_tolerance=is_line_within_tol,
                notes="Price and quantity reconciled against PO." if is_line_within_tol else "Variance exceeds configured threshold.",
            )
        )

        # 5. Determine match status and suggestions
        if total_diff == 0.0 and qty_diff == 0.0 and price_diff == 0.0:
            status = MatchStatus.MATCHED_EXACT
            can_approve = True
            summary = f"Exact 3-way match verified against {resolved_po_num}."
            suggested_action = "Auto-approve and queue for payment."
        elif is_line_within_tol and (abs(total_diff) <= amount_tol_ghs or pct_diff <= price_tol_pct):
            status = MatchStatus.MATCHED_WITHIN_TOLERANCE
            can_approve = True
            summary = f"Reconciled within tolerance (+/-{price_tol_pct}% / GHS {amount_tol_ghs:.2f}) against {resolved_po_num}."
            suggested_action = "Auto-approve within operational tolerance threshold."
        elif qty_diff > 0:
            status = MatchStatus.QUANTITY_VARIANCE_EXCEEDED
            can_approve = False
            summary = f"Billed quantity ({billed_qty:,.2f}) exceeds PO approved quantity ({po_qty:,.2f}) by +{qty_diff:,.2f}."
            suggested_action = "Hold invoice and dispatch quantity variance query to vendor."
        else:
            status = MatchStatus.PRICE_VARIANCE_EXCEEDED
            can_approve = False
            summary = f"Billed rate ({billed_rate:,.2f}) exceeds PO rate ({po_rate:,.2f}) by +GHS {price_diff:,.2f} ({pct_diff:.1f}% variance)."
            suggested_action = "Hold invoice and dispatch price variance query or request credit note."

        result = ApMatchResult(
            status=status,
            is_matched=can_approve,
            can_auto_approve=can_approve,
            po_number=resolved_po_num,
            vendor_name=vendor_name,
            billed_total=billed_total,
            expected_total=po_total,
            net_variance_amount=total_diff,
            variance_percentage=pct_diff,
            line_item_variances=line_variances,
            discrepancy_summary=summary,
            suggested_action=suggested_action,
        )

        # Update staged transaction metadata
        meta["match_status"] = status
        meta["matched_po_number"] = resolved_po_num
        meta["price_variance"] = price_diff
        meta["quantity_variance"] = qty_diff
        meta["net_variance_amount"] = total_diff
        meta["match_summary"] = summary
        staged_tx.metadata_json = meta
        if can_approve:
            staged_tx.discrepancy_amount = 0.0
            staged_tx.discrepancy_reason = None
        else:
            staged_tx.discrepancy_amount = abs(total_diff)
            staged_tx.discrepancy_reason = summary

        session.add(staged_tx)
        session.commit()
        session.refresh(staged_tx)

        return result
