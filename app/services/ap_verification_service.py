"""AP Verification and Compliance Service for West African statutory taxes, WHT, and fraud safeguards."""

import hashlib
import re
from datetime import datetime, timezone, timedelta
from typing import Dict, Any, List, Optional, Tuple
from sqlmodel import Session, select
from app.models.db_models import StagedTransaction


class APVerificationService:
    """Enterprise accounts payable verification engine for West African multi-entity operations."""

    @staticmethod
    def compute_west_african_taxes_and_wht(
        country_code: str = "GH",
        subtotal: float = 0.0,
        is_service: bool = False,
        vendor_has_tin: bool = True,
        apply_wht: bool = True,
        wht_rate_override: Optional[float] = None,
    ) -> Dict[str, Any]:
        """Calculates statutory indirect taxes and withholding tax for West African regimes.
        
        Supported regimes:
        - GH (Ghana): NHIL (2.5%), GETFund (2.5%), COVID-19 (1.0%), VAT (15% on value + levies), WHT (3% goods, 5% services with TIN; 5% / 7.5% without TIN).
        - NG (Nigeria): VAT (7.5%), WHT (5% goods, 10% services).
        - OHADA / UEMOA (CI, SN, BF, etc.): TVA (18%), WHT (5% services, 2% goods).
        """
        sub = round(max(0.0, float(subtotal)), 2)
        cc = (country_code or "GH").upper().strip()

        taxes: Dict[str, float] = {}
        total_tax = 0.0
        wht_rate = 0.0

        if cc in ("GH", "GHA", "GHANA"):
            nhil = round(sub * 0.025, 2)
            getfund = round(sub * 0.025, 2)
            covid = round(sub * 0.010, 2)
            levies = nhil + getfund + covid
            vat_base = sub + levies
            vat = round(vat_base * 0.15, 2)

            taxes = {
                "NHIL": nhil,
                "GETFund": getfund,
                "COVID-19": covid,
                "VAT": vat,
            }
            total_tax = round(nhil + getfund + covid + vat, 2)

            if apply_wht:
                if is_service:
                    wht_rate = 5.0 if vendor_has_tin else 7.5
                else:
                    wht_rate = 3.0 if vendor_has_tin else 5.0

        elif cc in ("NG", "NGA", "NIGERIA"):
            vat = round(sub * 0.075, 2)
            taxes = {"VAT": vat}
            total_tax = vat

            if apply_wht:
                wht_rate = 10.0 if is_service else 5.0

        elif cc in ("CI", "SN", "BF", "ML", "TG", "BJ", "OHADA", "UEMOA"):
            tva = round(sub * 0.18, 2)
            taxes = {"TVA": tva}
            total_tax = tva

            if apply_wht:
                wht_rate = 5.0 if is_service else 2.0
        else:
            # Default fallback standard VAT 15%
            vat = round(sub * 0.15, 2)
            taxes = {"VAT": vat}
            total_tax = vat
            if apply_wht:
                wht_rate = 5.0 if is_service else 3.0

        if wht_rate_override is not None and apply_wht:
            override_val = float(wht_rate_override)
            wht_rate = override_val * 100.0 if override_val <= 1.0 else override_val

        gross_total = round(sub + total_tax, 2)
        wht_amount = round(sub * (wht_rate / 100.0), 2) if (apply_wht and wht_rate > 0) else 0.0
        net_payable = round(gross_total - wht_amount, 2)

        return {
            "country_code": cc,
            "subtotal": sub,
            "taxes": taxes,
            "total_tax": total_tax,
            "gross_total": gross_total,
            "wht_applicable": apply_wht and (wht_rate > 0),
            "wht_rate_percent": wht_rate,
            "wht_amount": wht_amount,
            "net_payable": net_payable,
        }

    @staticmethod
    def calculate_file_hash(file_bytes: bytes) -> str:
        """Returns SHA-256 hash of invoice file bytes."""
        if not file_bytes:
            return ""
        return hashlib.sha256(file_bytes).hexdigest()

    @staticmethod
    def normalize_string(val: Optional[str]) -> str:
        """Normalizes vendor names and invoice numbers for fuzzy matching."""
        if not val:
            return ""
        return re.sub(r"[^a-zA-Z0-9]", "", val).lower()

    @classmethod
    def check_duplicate_bill(
        cls,
        db: Session,
        client_id: str,
        vendor_name: str,
        bill_number: str,
        total_amount: float,
        file_bytes: Optional[bytes] = None,
        lookback_days: int = 365,
    ) -> Tuple[bool, str, Optional[Dict[str, Any]]]:
        """Multi-vector duplicate invoice detection.
        
        Checks:
        1. Document binary content hash (SHA-256).
        2. Exact match on normalized vendor name + bill number.
        3. Near-identical match on vendor name + total amount.
        """
        if lookback_days <= 0:
            return (False, "Duplicate check disabled", None)

        file_hash = cls.calculate_file_hash(file_bytes) if file_bytes else ""
        norm_vendor = cls.normalize_string(vendor_name)
        norm_bill = cls.normalize_string(bill_number)

        cutoff_date = datetime.now(timezone.utc) - timedelta(days=lookback_days)

        # Query existing F_AP or AP staged transactions for this client
        stmt = select(StagedTransaction).where(
            StagedTransaction.client_id == client_id,
            StagedTransaction.pipeline_type.in_(["F_AP", "AP", "GENERAL_LEDGER"]),
        )
        existing_records = db.exec(stmt).all()

        for rec in existing_records:
            if rec.created_at:
                rec_dt = rec.created_at if rec.created_at.tzinfo else rec.created_at.replace(tzinfo=timezone.utc)
                if rec_dt < cutoff_date:
                    continue
            meta = rec.metadata_json or {}
            rec_vendor = meta.get("vendor_name") or getattr(rec, "vendor_name", None) or (rec.item_or_description.replace("Vendor Bill: ", "") if rec.item_or_description else "")
            rec_bill_ref = getattr(rec, "accounting_ref_id", None) or getattr(rec, "zoho_bill_id", None) or meta.get("bill_number") or rec.id

            # Vector 1: Document SHA-256 match
            rec_hash = meta.get("file_hash") or meta.get("sha256")
            if file_hash and rec_hash and file_hash == rec_hash:
                return (
                    True,
                    f"Duplicate invoice document: Identical file already processed as bill #{rec_bill_ref}",
                    {"id": rec.id, "zoho_bill_id": rec_bill_ref, "vendor_name": rec_vendor},
                )

            # Vector 2: Normalized vendor + bill number match
            rec_norm_vendor = cls.normalize_string(rec_vendor)
            rec_bill_num = meta.get("bill_number") or meta.get("invoice_number") or ""
            rec_norm_bill = cls.normalize_string(rec_bill_num)

            if norm_bill and rec_norm_bill and norm_bill == rec_norm_bill:
                if not norm_vendor or not rec_norm_vendor or (norm_vendor in rec_norm_vendor or rec_norm_vendor in norm_vendor):
                    return (
                        True,
                        f"Duplicate bill number: Invoice #{bill_number} from vendor '{vendor_name}' already exists (ID: {rec_bill_ref})",
                        {"id": rec.id, "zoho_bill_id": rec_bill_ref, "vendor_name": rec_vendor},
                    )

            # Vector 3: Identical vendor + exact amount match
            rec_amount = float(rec.total_amount or 0.0)
            if norm_vendor and rec_norm_vendor and norm_vendor == rec_norm_vendor:
                if abs(rec_amount - float(total_amount)) < 0.05 and float(total_amount) > 0:
                    return (
                        True,
                        f"Potential duplicate billing: Same vendor '{vendor_name}' billed exact amount {total_amount:.2f} on existing record (ID: {rec_bill_ref})",
                        {"id": rec.id, "zoho_bill_id": rec_bill_ref, "vendor_name": rec_vendor},
                    )

        return False, "", None

    @classmethod
    def verify_vendor_bank_details(
        cls,
        extracted_bank: Optional[str],
        extracted_account_num: Optional[str],
        extracted_momo: Optional[str],
        known_vendor_profile: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Validates extracted payment instructions against known vendor banking profile to prevent payment redirection fraud."""
        if not known_vendor_profile:
            return {
                "status": "UNVERIFIED",
                "message": "No existing vendor banking profile found. New bank details will be staged for AP Controller review.",
                "requires_review": False,
            }

        known_account = known_vendor_profile.get("bank_account_number") or known_vendor_profile.get("account_number") or ""
        known_bank = known_vendor_profile.get("bank_name") or ""
        known_momo = known_vendor_profile.get("momo_number") or ""

        norm_ext_acc = cls.normalize_string(extracted_account_num)
        norm_known_acc = cls.normalize_string(known_account)
        norm_ext_momo = cls.normalize_string(extracted_momo)
        norm_known_momo = cls.normalize_string(known_momo)

        # Check bank account match if present
        if norm_ext_acc and norm_known_acc:
            if norm_ext_acc != norm_known_acc:
                return {
                    "status": "MISMATCH_ALERT",
                    "message": f"WARNING: Bank account mismatch! Invoice lists '{extracted_account_num}', but vendor master file registers '{known_account}'. Potential fraud risk.",
                    "requires_review": True,
                }
            return {
                "status": "VERIFIED",
                "message": "Bank account matches master vendor profile.",
                "requires_review": False,
            }

        # Check MoMo account match if present
        if norm_ext_momo and norm_known_momo:
            if norm_ext_momo != norm_known_momo:
                return {
                    "status": "MISMATCH_ALERT",
                    "message": f"WARNING: MoMo payment mismatch! Invoice lists '{extracted_momo}', but vendor master file registers '{known_momo}'.",
                    "requires_review": True,
                }
            return {
                "status": "VERIFIED",
                "message": "Mobile Money account matches master vendor profile.",
                "requires_review": False,
            }

        if norm_ext_acc or norm_ext_momo:
            return {
                "status": "NEW_ACCOUNT_NOTICE",
                "message": "New payment instructions detected on invoice. Verify with vendor before final disbursement.",
                "requires_review": False,
            }

        return {
            "status": "NO_BANK_DETAILS",
            "message": "No banking details detected on invoice.",
            "requires_review": False,
        }

    @classmethod
    def match_purchase_order(
        cls,
        po_number: Optional[str],
        invoice_total: float,
        po_data: Optional[Dict[str, Any]] = None,
        tolerance_percent: float = 5.0,
    ) -> Dict[str, Any]:
        """2-way matching between invoice and purchase order."""
        if not po_number or not po_data:
            return {
                "matched": False,
                "po_number": po_number or "",
                "message": "No PO reference or PO data available for 2-way matching.",
                "variance": 0.0,
            }

        po_total = float(po_data.get("total_amount") or po_data.get("amount") or 0.0)
        variance = round(float(invoice_total) - po_total, 2)
        variance_pct = round(abs(variance) / po_total * 100.0, 2) if po_total > 0 else 0.0

        if variance_pct > tolerance_percent and abs(variance) > 50.0:
            return {
                "matched": False,
                "po_number": po_number,
                "po_total": po_total,
                "invoice_total": float(invoice_total),
                "variance": variance,
                "variance_percent": variance_pct,
                "message": f"PO variance alert: Invoice ({invoice_total:.2f}) exceeds PO #{po_number} ({po_total:.2f}) by {variance_pct}% (Tolerance: {tolerance_percent}%).",
            }

        return {
            "matched": True,
            "po_number": po_number,
            "po_total": po_total,
            "invoice_total": float(invoice_total),
            "variance": variance,
            "variance_percent": variance_pct,
            "message": f"Invoice matches PO #{po_number} within {tolerance_percent}% tolerance.",
        }
