"""Google Gemini Vision OCR Service with Structured Output and Semantic SKU Reconciliation."""

import json
import re
import asyncio
from difflib import SequenceMatcher
from typing import List, Dict, Optional, Any, Tuple
from pydantic import BaseModel, Field
from tenacity import retry, stop_after_attempt, wait_exponential, retry_if_not_exception_type

from app.config import settings
from app.models.schemas import (
    ConfidenceLevel,
    SlipStatus,
    OCRSlipExtraction,
    OCRSlipItem,
    MonthlySKUSummary,
    ZohoItem,
    OCRAPBillExtraction,
    OCRBankStatementExtraction,
)
import time
from app.utils.logging import get_logger
from app.services.telemetry_service import record_api_call_sync

logger = get_logger("ocr_service")


class _GeminiTaxBreakdownItem(BaseModel):
    tax_name: str
    amount: float = 0.0


class _GeminiOCRAPBillExtraction(OCRAPBillExtraction):
    """Gemini Developer API compatible schema (replaces Dict[str, float] with typed list)."""
    tax_breakdown: List[_GeminiTaxBreakdownItem] = Field(default_factory=list)


class AIModelUnavailableException(RuntimeError):
    """Raised when the primary configured AI OCR model is unavailable or overloaded."""
    pass


def is_billing_or_spend_cap_error(exc: Exception) -> bool:
    """Checks whether an exception indicates a hard billing or monthly spending cap limit."""
    err_str = str(exc).lower()
    return any(
        k in err_str
        for k in [
            "monthly spending cap",
            "spending cap",
            "project spend cap",
            "billing",
        ]
    )


def is_model_unavailable_error(exc: Exception) -> bool:
    """Checks whether an exception indicates AI model unavailability, capacity limits, or quota exhaustion."""
    if isinstance(exc, AIModelUnavailableException):
        return True
    err_str = str(exc).lower()
    return any(
        k in err_str
        for k in [
            "503",
            "unavailable",
            "high demand",
            "capacity",
            "overloaded",
            "resource_exhausted",
            "resourceexhausted",
            "quota",
            "rate limit",
            "429",
            "temporarily unavailable",
            "server error",
            "500",
            "502",
            "504",
        ]
    )


class GeminiOCRService:
    """Extracts structured line items from physical handwritten laundry slips using Gemini 3.6 Flash."""

    def __init__(self, api_key: Optional[str] = None, model_name: Optional[str] = None):
        self.api_key = api_key or settings.GEMINI_API_KEY
        self.model_name = model_name or settings.GEMINI_MODEL
        self._client = None

    def _get_client(self):
        if self._client is None:
            try:
                # Try google-genai client first
                from google import genai
                self._client = genai.Client(api_key=self.api_key)
            except Exception:
                try:
                    # Fallback to google-generativeai client
                    import google.generativeai as genai_legacy
                    genai_legacy.configure(api_key=self.api_key)
                    self._client = genai_legacy
                except Exception as e:
                    logger.error(f"Could not initialize Gemini client: {e}")
        return self._client

    def _build_prompt(
        self,
        client_name: str,
        file_name: str,
        item_catalog: List[ZohoItem],
        customer_catalog: Optional[List[Any]] = None,
        known_aliases: Optional[Dict[str, Any]] = None,
    ) -> str:
        catalog_lines = "\n".join([f"- ID: {item.item_id} | Name: {item.name} | Rate: {item.rate}" for item in item_catalog])

        customer_lines = ""
        if customer_catalog:
            cust_entries = [f"- {getattr(c, 'contact_name', str(c))}" for c in customer_catalog[:35]]
            customer_lines = "\n### Official Registered Zoho Customers:\n" + "\n".join(cust_entries)

        alias_lines = ""
        if known_aliases:
            alias_entries = [
                f"- Shorthand '{k}' -> Official '{v.get('name', v) if isinstance(v, dict) else v}'"
                for k, v in list(known_aliases.items())[:35]
            ]
            alias_lines = "\n### Known Driver Shorthand Aliases:\n" + "\n".join(alias_entries)

        return f"""
You are an expert commercial accounting document auditor and OCR specialist for client billing automation.
Analyze this physical control document (dispatch note, tally sheet, pickup / delivery note, or service slip).
Tenant organization: "{client_name}".
The file name is: "{file_name}".

{customer_lines}
{alias_lines}

### Standard Item & Service Catalog:
{catalog_lines}

### Instructions:
1. Extract the Customer / Counterparty Name written on the document:
   - Identify the exact raw text ('raw_customer_name').
   - Match it to the most accurate registered customer in the Official Customers or Known Shorthand Aliases list above ('reconciled_customer_name').
   - If unable to match confidently, set 'reconciled_customer_name' to the raw text or leave blank.
2. Extract the Date on the document in DD/MM/YYYY format.
3. For each item or service line written on the document:
   - Identify the exact raw text ('raw_item_name').
   - Match it semantically to the most accurate item in the Standard Catalog ('standard_item_name' and 'zoho_item_id').
   - Extract 'unit_rate' from the catalog matching this item.
   - Extract 'pickup_qty' (dispatched / collected pieces or units). If none, 0.
   - Extract 'delivery_qty' (completed / delivered pieces or units). If none, 0.
   - Calculate 'unreturned_loss_qty' as (pickup_qty - delivery_qty).
   - Assign 'confidence_score' ("HIGH", "MEDIUM", or "LOW") based on document legibility.
   - Add any 'remarks' (e.g. damaged, stained, guest service, replacement, condition note).
4. Assign an overall document 'overall_confidence' ("HIGH", "MEDIUM", or "LOW").

Return strictly valid JSON conforming to the schema.
"""

    @retry(
        reraise=True,
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=2, max=10),
        retry=retry_if_not_exception_type(AIModelUnavailableException),
    )
    async def extract_slip_data(
        self,
        file_bytes: bytes,
        mime_type: str,
        file_name: str,
        client_name: str,
        item_catalog: List[ZohoItem],
        customer_catalog: Optional[List[Any]] = None,
        known_aliases: Optional[Dict[str, Any]] = None,
    ) -> OCRSlipExtraction:
        """
        Invokes Gemini Vision with structured schema to extract line items from a slip.
        """
        if not self.api_key:
            raise ValueError(f"Gemini API key is not configured for OCR extraction ({file_name}).")

        start_time = time.time()
        prompt = self._build_prompt(
            client_name=client_name,
            file_name=file_name,
            item_catalog=item_catalog,
            customer_catalog=customer_catalog,
            known_aliases=known_aliases,
        )

        m_name = self.model_name
        last_error = None

        for attempt in range(1, 5):
            try:
                # 1. Attempt using modern google-genai SDK
                from google import genai
                from google.genai import types

                client = genai.Client(api_key=self.api_key)
                response = client.models.generate_content(
                    model=m_name,
                    contents=[
                        types.Part.from_bytes(data=file_bytes, mime_type=mime_type),
                        prompt,
                    ],
                    config=types.GenerateContentConfig(
                        response_mime_type="application/json",
                        response_schema=OCRSlipExtraction,
                        temperature=0.1,
                    ),
                )
                raw_text = response.text
                parsed = self._safe_parse_extraction(raw_text, file_name, client_name)
                self._reconcile_with_catalog(parsed, item_catalog)

                duration_ms = (time.time() - start_time) * 1000
                usage = getattr(response, "usage_metadata", None)
                p_tokens = getattr(usage, "prompt_token_count", 0) if usage else 0
                c_tokens = getattr(usage, "candidates_token_count", 0) if usage else 0
                t_tokens = getattr(usage, "total_token_count", 0) if usage else (p_tokens + c_tokens)
                record_api_call_sync(
                    service_name="gemini_vision",
                    operation="ocr_slip_extraction",
                    client_id=client_name,
                    units_consumed=1,
                    prompt_tokens=p_tokens,
                    completion_tokens=c_tokens,
                    total_tokens=t_tokens,
                    latency_ms=duration_ms,
                    is_success=True,
                )
                return parsed

            except Exception as genai_err:
                last_error = genai_err
                if is_billing_or_spend_cap_error(genai_err):
                    logger.error(
                        f"Primary AI OCR model '{m_name}' failed due to billing / monthly spending cap on '{file_name}': {genai_err}"
                    )
                    record_api_call_sync(
                        service_name="gemini_vision",
                        operation="ocr_slip_extraction_failed_spend_cap",
                        client_id=client_name,
                        units_consumed=1,
                        is_success=False,
                        error_message=str(genai_err),
                    )
                    raise AIModelUnavailableException(
                        f"AI OCR model '{m_name}' cannot run: Google AI Studio monthly spending cap or billing limit exceeded. Update your project spend cap at https://aistudio.google.com/spend."
                    ) from genai_err

                if is_model_unavailable_error(genai_err):
                    if attempt < 4:
                        wait_sec = attempt * 3
                        logger.warning(
                            f"Primary AI OCR model '{m_name}' returned transient high-demand 503 on '{file_name}' (attempt {attempt}/4). Backing off for {wait_sec}s..."
                        )
                        await asyncio.sleep(wait_sec)
                        continue
                    logger.error(f"Primary AI OCR model '{m_name}' is unavailable after {attempt} attempts (503 / capacity limit): {genai_err}")
                    record_api_call_sync(
                        service_name="gemini_vision",
                        operation="ocr_slip_extraction_failed_unavailable",
                        client_id=client_name,
                        units_consumed=1,
                        is_success=False,
                        error_message=str(genai_err),
                    )
                    raise AIModelUnavailableException(
                        f"AI OCR model '{m_name}' is currently unavailable (model experiencing high demand or service outage). Processing terminated to protect data accuracy."
                    ) from genai_err

                logger.warning(f"google-genai attempt on '{m_name}' failed ({genai_err}). Trying google-generativeai fallback on '{m_name}'...")
                try:
                    import google.generativeai as genai_legacy
                    genai_legacy.configure(api_key=self.api_key)
                    model = genai_legacy.GenerativeModel(m_name)

                    response = model.generate_content(
                        [
                            {"mime_type": mime_type, "data": file_bytes},
                            prompt + "\nReturn JSON output only without markdown formatting.",
                        ],
                        generation_config={"temperature": 0.1},
                    )
                    raw_text = response.text
                    parsed = self._safe_parse_extraction(raw_text, file_name, client_name)
                    self._reconcile_with_catalog(parsed, item_catalog)
                    duration_ms = (time.time() - start_time) * 1000
                    record_api_call_sync(
                        service_name="gemini_vision",
                        operation="ocr_slip_extraction_legacy_fallback",
                        client_id=client_name,
                        units_consumed=1,
                        latency_ms=duration_ms,
                        is_success=True,
                    )
                    return parsed
                except Exception as legacy_err:
                    last_error = legacy_err
                    if is_model_unavailable_error(legacy_err):
                        if attempt < 3:
                            wait_sec = attempt * 2
                            logger.warning(
                                f"Primary AI OCR model '{m_name}' legacy attempt returned transient 503 on '{file_name}' (attempt {attempt}/3). Backing off for {wait_sec}s..."
                            )
                            await asyncio.sleep(wait_sec)
                            continue
                        logger.error(f"Primary AI OCR model '{m_name}' legacy attempt is unavailable after {attempt} attempts: {legacy_err}")
                        raise AIModelUnavailableException(
                            f"AI OCR model '{m_name}' is currently unavailable (model experiencing high demand or service outage). Processing terminated to protect data accuracy."
                        ) from legacy_err

        logger.error(f"Gemini extraction failed on model '{m_name}': {last_error}")
        record_api_call_sync(
            service_name="gemini_vision",
            operation="ocr_slip_extraction_failed",
            client_id=client_name,
            units_consumed=1,
            is_success=False,
            error_message=str(last_error),
        )
        if is_model_unavailable_error(last_error):
            raise AIModelUnavailableException(
                f"AI OCR model '{m_name}' is currently unavailable. Processing terminated to protect data accuracy."
            ) from last_error
        raise RuntimeError(f"OCR extraction failed for {file_name}: {last_error}")

    @retry(
        reraise=True,
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=2, max=10),
        retry=retry_if_not_exception_type(AIModelUnavailableException),
    )
    async def extract_vendor_bill(
        self,
        file_bytes: bytes,
        mime_type: str,
        file_name: str,
    ) -> OCRAPBillExtraction:
        """
        Invokes Gemini Vision to extract AP vendor bill data.
        """
        if not self.api_key:
            raise ValueError(f"Gemini API key is not configured for vendor bill extraction ({file_name}).")

        start_time = time.time()
        prompt = f"""
You are a senior accounts payable controller and tax specialist. Analyze this vendor bill/invoice document thoroughly.
Extract the following information:
1. vendor_name: Full legal trade or trading name of the vendor/supplier.
2. vendor_tin: Taxpayer Identification Number, GRA TIN, FIRS TIN, IFU, or VAT number if present.
3. bill_date: Invoice date in YYYY-MM-DD or DD/MM/YYYY format.
4. due_date: Payment due date if stated.
5. bill_number: Vendor invoice or bill reference number.
6. po_number: Purchase order number (PO or LPO) if referenced.
7. currency: Billing currency ISO code (e.g. GHS, NGN, XOF, USD, EUR, GBP). Default to GHS if not specified.
8. subtotal_amount: Net amount before statutory taxes and levies.
9. tax_breakdown: Key-value dictionary of individual statutory taxes and levies (e.g. NHIL, GETFund, COVID-19, VAT, TVA).
10. total_tax_amount: Total sum of all taxes and levies.
11. total_amount: Gross total payable amount on invoice.
12. wht_applicable: Boolean true if withholding tax is mentioned or indicated.
13. wht_rate_percent: Withholding tax rate percentage if noted.
14. wht_amount: Total withholding tax deducted or payable if noted.
15. net_payable_amount: Net payable amount after WHT deduction.
16. bank_name, bank_account_number, bank_account_name, bank_sort_code: Vendor bank remittance instructions if present.
17. momo_number, momo_merchant_name: Mobile money merchant payment details if present.
18. items: Array of line items with item_description, item_code, quantity, unit_rate, amount, tax_rate, tax_amount.

Return strictly valid JSON conforming to the schema.
"""
        
        for attempt in range(1, 5):
            try:
                from google import genai
                from google.genai import types
                client = genai.Client(api_key=self.api_key)
                response = client.models.generate_content(
                    model=self.model_name,
                    contents=[
                        types.Part.from_bytes(data=file_bytes, mime_type=mime_type),
                        prompt,
                    ],
                    config=types.GenerateContentConfig(
                        response_mime_type="application/json",
                        response_schema=_GeminiOCRAPBillExtraction,
                        temperature=0.1,
                    ),
                )
                raw_text = response.text
                parsed_bill = self._safe_parse_bill_extraction(raw_text, file_name)

                duration_ms = (time.time() - start_time) * 1000
                usage = getattr(response, "usage_metadata", None)
                p_tokens = getattr(usage, "prompt_token_count", 0) if usage else 0
                c_tokens = getattr(usage, "candidates_token_count", 0) if usage else 0
                record_api_call_sync(
                    service_name="gemini_vision",
                    operation="ocr_vendor_bill",
                    units_consumed=1,
                    prompt_tokens=p_tokens,
                    completion_tokens=c_tokens,
                    total_tokens=(p_tokens + c_tokens),
                    latency_ms=duration_ms,
                    is_success=True,
                )
                return parsed_bill
            except Exception as e:
                if is_model_unavailable_error(e):
                    if attempt < 4:
                        wait_sec = attempt * 3
                        logger.warning(
                            f"Primary AI OCR model '{self.model_name}' returned transient 503 on vendor bill '{file_name}' (attempt {attempt}/4). Backing off for {wait_sec}s..."
                        )
                        await asyncio.sleep(wait_sec)
                        continue
                    logger.error(f"Primary AI OCR model '{self.model_name}' unavailable after {attempt} attempts: {e}")
                    record_api_call_sync(
                        service_name="gemini_vision",
                        operation="ocr_vendor_bill",
                        units_consumed=1,
                        is_success=False,
                        error_message=str(e),
                    )
                    raise AIModelUnavailableException(
                        f"AI OCR model '{self.model_name}' is currently unavailable (model experiencing high demand or service outage). Processing terminated to protect data accuracy."
                    ) from e
                logger.error(f"Gemini vendor bill extraction failed: {e}")
                record_api_call_sync(
                    service_name="gemini_vision",
                    operation="ocr_vendor_bill",
                    units_consumed=1,
                    is_success=False,
                    error_message=str(e),
                )
                raise RuntimeError(f"Vendor bill extraction failed for {file_name}: {e}")

    def _safe_parse_bill_extraction(self, text: str, file_name: str) -> OCRAPBillExtraction:
        """Parses and normalizes vendor bill extraction JSON output."""
        import json
        cleaned = re.sub(r"^```json\s*", "", text.strip(), flags=re.MULTILINE)
        cleaned = re.sub(r"```$", "", cleaned.strip(), flags=re.MULTILINE)

        json_match = re.search(r"(\{[\s\S]*\})", cleaned)
        candidate_json = json_match.group(1) if json_match else cleaned

        try:
            data = json.loads(candidate_json)
        except Exception as e:
            logger.error(f"Failed to decode vendor bill JSON: {e}. Raw content: {text[:200]}")
            data = {}

        if not isinstance(data, dict):
            data = {}

        raw_tax = data.get("tax_breakdown")
        if isinstance(raw_tax, list):
            normalized_tax: Dict[str, float] = {}
            for entry in raw_tax:
                if isinstance(entry, dict):
                    t_name = str(entry.get("tax_name") or entry.get("name") or "").strip()
                    if t_name:
                        try:
                            normalized_tax[t_name] = float(entry.get("amount") or 0.0)
                        except (TypeError, ValueError):
                            normalized_tax[t_name] = 0.0
            data["tax_breakdown"] = normalized_tax
        elif not isinstance(raw_tax, dict):
            data["tax_breakdown"] = {}

        # Default fallbacks
        if not data.get("vendor_name"):
            data["vendor_name"] = "Unknown Vendor"
        if not data.get("bill_date"):
            from datetime import date
            data["bill_date"] = date.today().isoformat()
        if not data.get("currency"):
            data["currency"] = "GHS"
        if not data.get("total_amount") and data.get("subtotal_amount"):
            data["total_amount"] = data["subtotal_amount"]
        elif not data.get("total_amount"):
            data["total_amount"] = 0.0

        return OCRAPBillExtraction.model_validate(data)

    @retry(
        reraise=True,
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=2, max=10),
        retry=retry_if_not_exception_type(AIModelUnavailableException),
    )
    async def extract_bank_statement(
        self,
        file_bytes: bytes,
        mime_type: str,
        file_name: str,
    ) -> OCRBankStatementExtraction:
        """
        Invokes Gemini Vision to extract transactions from PDF bank statements.
        """
        if not self.api_key:
            raise ValueError(f"Gemini API key is not configured for bank statement extraction ({file_name}).")

        start_time = time.time()
        prompt = f"""
You are an expert banking and financial auditor. Analyze this Bank Statement.
Extract bank name, account number, statement period, and every transaction row.
For each transaction:
- transaction_date in YYYY-MM-DD or DD/MM/YYYY
- description (narration/details)
- amount (positive float)
- transaction_type ("DEBIT" for withdrawal/charge/outflow, "CREDIT" for deposit/inflow)
- balance (optional)
- reference (optional reference code or cheque number)
Return strictly valid JSON conforming to the schema.
"""
        try:
            from google import genai
            from google.genai import types
            client = genai.Client(api_key=self.api_key)
            response = client.models.generate_content(
                model=self.model_name,
                contents=[types.Part.from_bytes(data=file_bytes, mime_type=mime_type), prompt],
                config=types.GenerateContentConfig(
                    response_mime_type="application/json",
                    response_schema=OCRBankStatementExtraction,
                    temperature=0.1,
                ),
            )
            raw_text = response.text
            import json
            cleaned = re.sub(r"^```json\s*", "", raw_text.strip(), flags=re.MULTILINE)
            cleaned = re.sub(r"```$", "", cleaned.strip(), flags=re.MULTILINE)
            statement_data = OCRBankStatementExtraction.model_validate_json(cleaned)

            duration_ms = (time.time() - start_time) * 1000
            usage = getattr(response, "usage_metadata", None)
            p_tokens = getattr(usage, "prompt_token_count", 0) if usage else 0
            c_tokens = getattr(usage, "candidates_token_count", 0) if usage else 0
            record_api_call_sync(
                service_name="gemini_vision",
                operation="ocr_bank_statement",
                units_consumed=1,
                prompt_tokens=p_tokens,
                completion_tokens=c_tokens,
                total_tokens=(p_tokens + c_tokens),
                latency_ms=duration_ms,
                is_success=True,
            )
            return statement_data
        except Exception as e:
            logger.error(f"Failed to extract bank statement {file_name}: {e}")
            record_api_call_sync(
                service_name="gemini_vision",
                operation="ocr_bank_statement",
                units_consumed=1,
                is_success=False,
                error_message=str(e),
            )
            if is_model_unavailable_error(e):
                raise AIModelUnavailableException(
                    f"AI OCR model '{self.model_name}' is currently unavailable (model experiencing high demand or service outage). Processing terminated to protect data accuracy."
                ) from e
            raise RuntimeError(f"Failed to extract bank statement {file_name}: {e}")



    def _safe_parse_extraction(self, text: str, file_name: str, client_name: str) -> OCRSlipExtraction:
        """Cleans markdown code fences, injects metadata, and validates schema."""
        import json
        cleaned = re.sub(r"^```json\s*", "", text.strip(), flags=re.MULTILINE)
        cleaned = re.sub(r"```$", "", cleaned.strip(), flags=re.MULTILINE)

        # Extract innermost JSON dictionary if response includes conversational wrappers
        json_match = re.search(r"(\{[\s\S]*\})", cleaned)
        candidate_json = json_match.group(1) if json_match else cleaned

        parsed: Optional[OCRSlipExtraction] = None
        try:
            data = json.loads(candidate_json)
            if isinstance(data, dict):
                if not data.get("file_name"):
                    data["file_name"] = file_name
                if not data.get("client_name") and client_name:
                    data["client_name"] = client_name
                if isinstance(data.get("items"), list):
                    for item_dict in data["items"]:
                        if isinstance(item_dict, dict):
                            if item_dict.get("unit_rate") is None or item_dict.get("unit_rate") == "":
                                item_dict["unit_rate"] = 0.0
                            if item_dict.get("pickup_qty") is None or item_dict.get("pickup_qty") == "":
                                item_dict["pickup_qty"] = 0
                            if item_dict.get("delivery_qty") is None or item_dict.get("delivery_qty") == "":
                                item_dict["delivery_qty"] = 0
                            if item_dict.get("unreturned_loss_qty") is None or item_dict.get("unreturned_loss_qty") == "":
                                item_dict["unreturned_loss_qty"] = 0
                parsed = OCRSlipExtraction.model_validate(data)
        except Exception:
            pass

        if not parsed:
            try:
                parsed = OCRSlipExtraction.model_validate_json(candidate_json)
            except Exception as val_err:
                logger.warning(f"Could not parse valid OCRSlipExtraction from text ({val_err}). Creating fallback record.")
                parsed = OCRSlipExtraction(
                    file_name=file_name,
                    client_name=client_name,
                    raw_customer_name=client_name,
                    notes=f"Extraction formatting incomplete: {val_err}",
                )

        if parsed:
            detected_cust = parsed.reconciled_customer_name or parsed.raw_customer_name
            if detected_cust and detected_cust.strip():
                parsed.client_name = detected_cust.strip()

        if parsed and parsed.items:
            for it in parsed.items:
                if it.raw_item_name:
                    it.raw_item_name = re.sub(r"^[:;\s\-•.]+", "", str(it.raw_item_name)).strip()
                if it.standard_item_name:
                    it.standard_item_name = re.sub(r"^[:;\s\-•.]+", "", str(it.standard_item_name)).strip()
        return parsed

    def _reconcile_with_catalog(self, extraction: OCRSlipExtraction, item_catalog: List[ZohoItem]):
        """Fuzzy matches and sets missing zoho_item_id and unit_rate for extracted items."""
        from app.services.zoho_service import STANDARD_LAUNDRY_ITEMS
        effective_catalog = list(item_catalog) if item_catalog else list(STANDARD_LAUNDRY_ITEMS)

        for item in extraction.items:
            if item.raw_item_name:
                item.raw_item_name = re.sub(r"^[:;\s\-•.]+", "", str(item.raw_item_name)).strip()
            if item.standard_item_name:
                item.standard_item_name = re.sub(r"^[:;\s\-•.]+", "", str(item.standard_item_name)).strip()

            target_text = item.standard_item_name or item.raw_item_name or ""
            matched_item = self.find_best_matching_item(target_text, effective_catalog)
            if not matched_item and effective_catalog != STANDARD_LAUNDRY_ITEMS:
                matched_item = self.find_best_matching_item(target_text, list(STANDARD_LAUNDRY_ITEMS))

            if matched_item:
                item.standard_item_name = matched_item.name
                item.zoho_item_id = matched_item.item_id
                if item.unit_rate <= 0:
                    item.unit_rate = matched_item.rate
                item.confidence_score = ConfidenceLevel.HIGH
            else:
                if not item.standard_item_name:
                    item.standard_item_name = item.raw_item_name
                # Keyword fallback for hospitality linen
                t_lower = target_text.lower()
                if "sheet" in t_lower:
                    item.unit_rate = 18.50 if ("dbl" in t_lower or "double" in t_lower or "king" in t_lower) else 14.00
                elif "duvet" in t_lower:
                    item.unit_rate = 25.00
                elif "pillow" in t_lower:
                    item.unit_rate = 6.50
                elif "bath" in t_lower and "towel" in t_lower:
                    item.unit_rate = 12.00
                elif "hand" in t_lower and "towel" in t_lower:
                    item.unit_rate = 7.00
                elif "face" in t_lower or "wash" in t_lower:
                    item.unit_rate = 4.50
                elif "mat" in t_lower:
                    item.unit_rate = 9.00
                elif "napkin" in t_lower or "serviet" in t_lower:
                    item.unit_rate = 3.50
                elif "cloth" in t_lower:
                    item.unit_rate = 22.00
                else:
                    item.unit_rate = 14.00
                item.confidence_score = ConfidenceLevel.LOW
                if not item.remarks or "unmatched" not in item.remarks.lower():
                    item.remarks = f"{item.remarks + '; ' if item.remarks else ''}Unmatched SKU"

            # Ensure loss qty calculation
            item.unreturned_loss_qty = item.pickup_qty - item.delivery_qty

    def find_best_matching_item(self, text: str, item_catalog: List[ZohoItem]) -> Optional[ZohoItem]:
        """Fuzzy matches raw handwritten text or item name against Zoho Catalog."""
        if not text:
            return None

        from app.services.zoho_service import STANDARD_LAUNDRY_ITEMS
        catalog = list(item_catalog) if item_catalog else list(STANDARD_LAUNDRY_ITEMS)

        cleaned = re.sub(r"^[:;\s\-•.]+", "", str(text)).strip().lower()
        
        # 1. Direct synonym mapping
        SYNONYMS = {
            "b/sheet dbl": "Bed Sheet (Double / King)",
            "bed sheet dbl": "Bed Sheet (Double / King)",
            "double sheet": "Bed Sheet (Double / King)",
            "king sheet": "Bed Sheet (Double / King)",
            "b/sheet sgl": "Bed Sheet (Single)",
            "single sheet": "Bed Sheet (Single)",
            "duvet cov king": "Duvet Cover (King)",
            "d/cover k": "Duvet Cover (King)",
            "duvet cover": "Duvet Cover (King)",
            "p/case": "Pillow Case",
            "pillow cover": "Pillow Case",
            "pillow case": "Pillow Case",
            "b/towel": "Bath Towel",
            "bath towel": "Bath Towel",
            "h/towel": "Hand Towel",
            "hand towel": "Hand Towel",
            "f/towel": "Face Towel",
            "face towel": "Face Towel",
            "washcloth": "Face Towel",
            "b/mat": "Bath Mat",
            "bath mat": "Bath Mat",
            "pool towel": "Pool Towel (Stripe)",
            "t/cloth": "Table Cloth (Banquet)",
            "table cloth": "Table Cloth (Banquet)",
            "napkin": "Napkin / Serviet",
            "serviette": "Napkin / Serviet",
        }

        for syn, target_name in SYNONYMS.items():
            if syn in cleaned or cleaned in syn:
                t_lower = target_name.lower()
                for item in catalog:
                    i_lower = item.name.lower()
                    if t_lower == i_lower or t_lower in i_lower or i_lower in t_lower:
                        return item

        # 2. SequenceMatcher fuzzy score
        best_match = None
        highest_ratio = 0.0

        for item in catalog:
            ratio = SequenceMatcher(None, cleaned, item.name.lower()).ratio()
            if ratio > highest_ratio:
                highest_ratio = ratio
                best_match = item

        if highest_ratio >= 0.40:
            return best_match

        return None

    def aggregate_monthly_skus(
        self,
        client_name: str,
        zoho_contact_id: str,
        extractions: List[OCRSlipExtraction],
        item_catalog: List[ZohoItem],
    ) -> List[MonthlySKUSummary]:
        """
        Aggregates all slip line items for a client into consolidated SKU summaries for Tab 2: Monthly_Summary.
        """
        grouped: Dict[str, Dict[str, Any]] = {}

        for ext in extractions:
            for item in ext.items:
                # Key by Zoho Item ID or standard name
                key = item.zoho_item_id or item.standard_item_name or item.raw_item_name
                if not key:
                    continue

                if key not in grouped:
                    grouped[key] = {
                        "client_name": client_name,
                        "zoho_contact_id": zoho_contact_id,
                        "zoho_item_id": item.zoho_item_id,
                        "standard_item_name": item.standard_item_name or item.raw_item_name,
                        "raw_names_seen": set(),
                        "confidence_scores": [],
                        "unit_rate": item.unit_rate,
                        "total_pickup_qty": 0,
                        "total_delivery_qty": 0,
                        "total_loss_qty": 0,
                        "slips_count": 0,
                    }

                grouped[key]["raw_names_seen"].add(item.raw_item_name)
                grouped[key]["confidence_scores"].append(item.confidence_score)
                grouped[key]["total_pickup_qty"] += item.pickup_qty
                grouped[key]["total_delivery_qty"] += item.delivery_qty
                grouped[key]["total_loss_qty"] += (item.pickup_qty - item.delivery_qty)
                grouped[key]["slips_count"] += 1
                if item.unit_rate > 0:
                    grouped[key]["unit_rate"] = item.unit_rate

        summaries: List[MonthlySKUSummary] = []
        for key, data in grouped.items():
            # Overall confidence: if any LOW -> LOW, if any MEDIUM -> MEDIUM, else HIGH
            scores = data["confidence_scores"]
            if ConfidenceLevel.LOW in scores:
                conf = ConfidenceLevel.LOW
            elif ConfidenceLevel.MEDIUM in scores:
                conf = ConfidenceLevel.MEDIUM
            else:
                conf = ConfidenceLevel.HIGH

            total_pickup = data["total_pickup_qty"]
            total_deliv = data["total_delivery_qty"]
            total_loss = data["total_loss_qty"]
            rate = data["unit_rate"]
            billed_amount = total_pickup * rate

            discrepancy_msg = f"Linen Loss: {total_loss}" if total_loss > 0 else "Counts Reconciled"
            audit_note = f"Aggregated across {data['slips_count']} slips. {discrepancy_msg}."

            summaries.append(
                MonthlySKUSummary(
                    client_name=client_name,
                    zoho_contact_id=zoho_contact_id,
                    zoho_item_id=data["zoho_item_id"],
                    standard_item_name=data["standard_item_name"],
                    raw_names_seen=list(data["raw_names_seen"]),
                    confidence_score=conf,
                    unit_rate=rate,
                    total_pickup_qty=total_pickup,
                    total_delivery_qty=total_deliv,
                    total_loss_qty=total_loss,
                    line_total_amount=round(billed_amount, 2),
                    daily_trace_summary=f"Pickup: {total_pickup}, Delivery: {total_deliv}",
                    audit_notes=audit_note,
                    reviewed=False,
                    approved=False,
                    status=SlipStatus.PENDING,
                )
            )

        # Sort alphabetically by item name
        summaries.sort(key=lambda s: s.standard_item_name)
        logger.info(f"Aggregated {len(summaries)} monthly SKU summaries for client '{client_name}'")
        return summaries

    async def simulate_pipeline_transposition(
        self,
        file_bytes: Optional[bytes] = None,
        file_name: str = "sample_document.png",
        mime_type: str = "image/png",
        sample_text: Optional[str] = None,
        entity_type: str = "ar_sales_invoice",
        client_name: str = "General Client",
        human_instructions: Optional[str] = None,
        accounting_software: str = "zoho_books",
        item_catalog: Optional[List[ZohoItem]] = None,
    ) -> Dict[str, Any]:
        """
        Studies sample document or text, applies human-written transposition instructions,
        and transposes raw extracted data into the target accounting entity's API schema.
        """
        logger.info(
            f"Simulating pipeline transposition for '{client_name}' (Entity: {entity_type}, Platform: {accounting_software})"
        )

        catalog = item_catalog or []
        instructions_text = human_instructions.strip() if human_instructions else "Extract all standard transaction fields and line items matching the target entity schema."

        if not self.api_key:
            raise ValueError("Gemini API key is not configured for document transposition.")

        # Robust CSV / TSV / Text handling: decode bytes to text string directly for LLM tabular comprehension
        lower_name = (file_name or "").lower()
        is_text_doc = (
            lower_name.endswith((".csv", ".tsv", ".txt", ".tab", ".json"))
            or (mime_type and any(t in str(mime_type).lower() for t in ["csv", "text", "tab"]))
        )
        if not sample_text and file_bytes and is_text_doc:
            for enc in ["utf-8", "latin-1", "cp1252"]:
                try:
                    sample_text = file_bytes.decode(enc)
                    file_bytes = None
                    break
                except Exception:
                    continue

        # Build Multi-Modal AI Prompt with domain intelligence
        prompt = f"""
You are an expert AI Document Transposition Engine for S4 Automations.
Your task is to analyze the provided document/text and transpose raw extracted datapoints into the strict target accounting entity schema for {accounting_software.upper()}.

### Target Entity Type:
{entity_type}

### Client Business / Organization:
{client_name}

### Human-Written Transposition Instructions:
"{instructions_text}"

### Standard Item Catalog (Reference):
{', '.join([it.name for it in catalog[:25]]) if catalog else 'No custom catalog provided. Infer standard SKU/service names.'}

### Critical Domain & Extraction Guidelines:
1. Sales Invoices & POS Reports ({entity_type}):
   - The document may be a POS register report, salon/spa/retail export, CSV file, sales invoice, or periodic summary (even if the file name contains 'tax' like GRA tax exports).
   - Extract each product, service, or transaction as a distinct item in "line_items".
   - For each line item, extract: "name" (service or product name), "rate" (unit price), "quantity" (default 1 if unspecified), and "amount" (line total).
   - If individual customer names are not provided in the document (e.g. retail walk-in salon/store transactions), set "customer_id" to "Walk-in Customer" (or "{client_name} Walk-in"). NEVER leave customer_id empty or null.
   - For "date", extract the transaction date or period end date in YYYY-MM-DD format.
   - For "document_number", extract the receipt/invoice number, or generate a clean reference e.g. "POS-YYYYMMDD".
2. Strict Math:
   - Ensure "total_amount" equals the sum of line items.

### Required JSON Output Structure:
{{
  "raw_datapoints": [
    {{ "key": "Field Label", "value": "Extracted Value", "confidence": 0.95, "source_snippet": "exact text from doc" }}
  ],
  "transposed_payload": {{
    "customer_id": "string or contact name (e.g. 'Walk-in Customer' if walk-in)",
    "vendor_id": "string (for AP)",
    "date": "YYYY-MM-DD",
    "document_number": "INV-xxx or BILL-xxx or POS-xxx",
    "line_items": [
      {{ "name": "Item Description", "rate": 0.0, "quantity": 1, "amount": 0.0 }}
    ],
    "total_amount": 0.0,
    "notes": "string"
  }},
  "ai_reasoning": "Explain step-by-step how the human instructions were interpreted and how raw text was mapped into the final API payload.",
  "confidence_score": 0.95
}}

Analyze thoroughly and return JSON output only.
"""

        for attempt in range(1, 5):
            try:
                from google import genai
                from google.genai import types

                client = genai.Client(api_key=self.api_key)
                contents = [prompt]
                if sample_text:
                    if len(sample_text) > 150000:
                        lines = sample_text.splitlines()
                        trimmed = "\n".join(lines[:1200]) + f"\n... [Truncated {len(lines) - 1300} intermediate rows] ...\n" + "\n".join(lines[-100:])
                        contents.insert(0, f"### Document Data / CSV Content ({file_name}):\n```\n{trimmed}\n```")
                    else:
                        contents.insert(0, f"### Document Data / CSV Content ({file_name}):\n```\n{sample_text}\n```")
                elif file_bytes:
                    safe_mime = mime_type if mime_type in ["image/png", "image/jpeg", "image/webp", "image/heic", "application/pdf"] else "image/png"
                    contents.insert(0, types.Part.from_bytes(data=file_bytes, mime_type=safe_mime))

                response = client.models.generate_content(
                    model=self.model_name,
                    contents=contents,
                    config=types.GenerateContentConfig(
                        response_mime_type="application/json",
                        temperature=0.1,
                    ),
                )
                data = json.loads(response.text)
                return data

            except Exception as e:
                if is_model_unavailable_error(e):
                    if attempt < 4:
                        wait_sec = attempt * 3
                        logger.warning(
                            f"Primary AI OCR model '{self.model_name}' returned transient 503 during transposition of '{file_name}' (attempt {attempt}/4). Backing off for {wait_sec}s..."
                        )
                        await asyncio.sleep(wait_sec)
                        continue
                    logger.error(f"Primary AI OCR model '{self.model_name}' unavailable after {attempt} attempts: {e}")
                    raise AIModelUnavailableException(
                        f"AI OCR model '{self.model_name}' is currently unavailable (model experiencing high demand or service outage). Processing terminated to protect data accuracy."
                    ) from e
                logger.error(f"Live document extraction failed: {e}")
                raise RuntimeError(f"Live document extraction failed: {e}")
