"""Telegram Bot API integration service for conversational invoice ingestion and 1-tap mobile AP approvals."""

from typing import Dict, Any, List, Optional, Tuple
import httpx
from app.config import settings
from app.utils.logging import get_logger

logger = get_logger("telegram_service")


class TelegramService:
    """Async Telegram Bot client for receiving documents and dispatching interactive AP decision cards."""

    def __init__(self, bot_token: Optional[str] = None):
        self.bot_token = bot_token or settings.TELEGRAM_BOT_TOKEN or ""
        self.base_url = f"https://api.telegram.org/bot{self.bot_token}" if self.bot_token else ""
        self.file_url = f"https://api.telegram.org/file/bot{self.bot_token}" if self.bot_token else ""

    @property
    def is_configured(self) -> bool:
        """Returns True if Telegram Bot token is configured."""
        return bool(self.bot_token)

    async def send_message(
        self,
        chat_id: str or int,
        text: str,
        reply_markup: Optional[Dict[str, Any]] = None,
        parse_mode: str = "HTML",
    ) -> Dict[str, Any]:
        """Sends a text message with optional inline keyboard buttons to a Telegram user or group."""
        if not self.is_configured:
            logger.info(f"[Telegram MOCK] To {chat_id}: {text}")
            return {"ok": True, "result": {"message_id": 99999, "text": text}}

        url = f"{self.base_url}/sendMessage"
        payload: Dict[str, Any] = {
            "chat_id": chat_id,
            "text": text,
            "parse_mode": parse_mode,
        }
        if reply_markup:
            payload["reply_markup"] = reply_markup

        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.post(url, json=payload)
            resp.raise_for_status()
            return resp.json()

    async def send_invoice_action_card(
        self,
        chat_id: str or int,
        vendor_name: str,
        bill_number: str,
        currency: str,
        total_amount: float,
        staged_id: str,
        tax_info: Optional[str] = None,
        wht_info: Optional[str] = None,
        fraud_alert: Optional[str] = None,
        document_url: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Dispatches a formatted mobile action card with 1-tap inline buttons for AP controller decision."""
        card_lines = [
            "<b>F-AP Agent - Vendor Invoice Processed</b>",
            "",
            f"<b>Vendor:</b> {vendor_name}",
            f"<b>Invoice #:</b> {bill_number or 'N/A'}",
            f"<b>Amount:</b> {currency} {total_amount:,.2f}",
        ]
        if tax_info:
            card_lines.append(f"<b>Taxes:</b> {tax_info}")
        if wht_info:
            card_lines.append(f"<b>WHT Segregation:</b> {wht_info}")
        if fraud_alert:
            card_lines.append(f"\n<b>Alert:</b> {fraud_alert}")

        card_lines.append("\nPlease review and take action:")
        text = "\n".join(card_lines)

        buttons: List[List[Dict[str, str]]] = [
            [
                {"text": "Approve & Post", "callback_data": f"fap_approve:{staged_id}"},
                {"text": "Hold / Query", "callback_data": f"fap_hold:{staged_id}"},
            ]
        ]
        if document_url:
            buttons.append([{"text": "View Original Invoice", "url": document_url}])

        reply_markup = {"inline_keyboard": buttons}
        return await self.send_message(chat_id=chat_id, text=text, reply_markup=reply_markup)

    async def answer_callback_query(
        self,
        callback_query_id: str,
        text: Optional[str] = None,
        show_alert: bool = False,
    ) -> Dict[str, Any]:
        """Acknowledges an inline button click from the Telegram client."""
        if not self.is_configured:
            return {"ok": True}

        url = f"{self.base_url}/answerCallbackQuery"
        payload = {
            "callback_query_id": callback_query_id,
            "text": text or "Action processed.",
            "show_alert": show_alert,
        }
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.post(url, json=payload)
            resp.raise_for_status()
            return resp.json()

    async def download_file(self, file_id: str) -> Tuple[bytes, str]:
        """Downloads a document or photo attachment from Telegram servers."""
        if not self.is_configured:
            # Return sample bytes for mock/test runs
            return b"%PDF-1.4 Mock Vendor Invoice Content", f"invoice_{file_id}.pdf"

        url = f"{self.base_url}/getFile"
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.get(url, params={"file_id": file_id})
            resp.raise_for_status()
            data = resp.json()
            file_path = data.get("result", {}).get("file_path", "")

            if not file_path:
                raise ValueError(f"Could not retrieve file path for Telegram file_id {file_id}")

            download_url = f"{self.file_url}/{file_path}"
            file_resp = await client.get(download_url)
            file_resp.raise_for_status()

            filename = file_path.split("/")[-1] if "/" in file_path else f"telegram_doc_{file_id}.pdf"
            return file_resp.content, filename

    async def set_webhook(self, webhook_url: str) -> Dict[str, Any]:
        """Configures Telegram Bot webhook URL."""
        if not self.is_configured:
            return {"ok": True, "result": True, "description": "Mock webhook configured."}

        url = f"{self.base_url}/setWebhook"
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.post(url, json={"url": webhook_url})
            resp.raise_for_status()
            return resp.json()
