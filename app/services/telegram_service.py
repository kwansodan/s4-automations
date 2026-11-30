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

    async def send_cloud_drive_share_alert(
        self,
        chat_id: str or int,
        client_name: str,
        inviter: str,
        folder_name: str,
        drive_url: str,
        provider: str = "Cloud Storage",
    ) -> Dict[str, Any]:
        """Dispatches an operational card when a cloud drive sharing link is received."""
        card_lines = [
            f"<b>F-AP Agent: {provider} Repository Shared</b>",
            "",
            f"<b>Client:</b> {client_name}",
            f"<b>Inviter / Sender:</b> {inviter or 'External Partner'}",
            f"<b>Folder / Item:</b> {folder_name or provider}",
        ]
        if drive_url:
            card_lines.append(f"<b>Link:</b> {drive_url}")
        card_lines.append(
            "\n<i>Action: Review the shared repository link to verify if it contains vendor bills for intake.</i>"
        )
        text = "\n".join(card_lines)
        reply_markup = None
        if drive_url:
            reply_markup = {
                "inline_keyboard": [[{"text": f"Open {provider} Link", "url": drive_url}]]
            }
        return await self.send_message(chat_id=chat_id, text=text, reply_markup=reply_markup)

    async def send_bec_fraud_alert(
        self,
        chat_id: str or int,
        client_name: str,
        vendor_name: str,
        sender_email: str,
        requested_changes: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Dispatches a critical security warning when an unauthorized bank alteration attempt is detected."""
        card_lines = [
            "<b>CRITICAL FRAUD WARNING: Business Email Compromise (BEC)</b>",
            "",
            f"<b>Client:</b> {client_name}",
            f"<b>Purported Vendor:</b> {vendor_name or 'Unverified Sender'}",
            f"<b>Sender Email:</b> {sender_email}",
        ]
        if requested_changes:
            card_lines.append(f"<b>Requested Details:</b> {requested_changes}")
        card_lines.extend([
            "",
            "<b>Automated Defense:</b> Vendor records were NOT modified.",
            "<b>Action Required:</b> Perform out-of-band voice verification with the vendor's authorized CFO or controller using phone numbers registered in your ERP master before approving any payment alterations.",
        ])
        text = "\n".join(card_lines)
        return await self.send_message(chat_id=chat_id, text=text)

    async def send_security_code_alert(
        self,
        chat_id: str or int,
        client_name: str,
        service_name: str,
        code: str,
        sender: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Dispatches a 2FA / OTP verification code card to the client admin channel."""
        card_lines = [
            f"<b>Security Code Received: {service_name}</b>",
            "",
            f"<b>Client:</b> {client_name}",
            f"<b>Verification Code:</b> <code>{code}</code>",
        ]
        if sender:
            card_lines.append(f"<b>From:</b> {sender}")
        card_lines.append("\n<i>This single-use code was received at your agent email address.</i>")
        text = "\n".join(card_lines)
        return await self.send_message(chat_id=chat_id, text=text)

    async def test_connection(self, chat_id: Optional[str or int] = None) -> Dict[str, Any]:
        """Probes the Telegram Bot API with getMe and optionally sends a probe message to chat_id."""
        if not self.is_configured or self.bot_token.startswith("mock_") or "mock" in self.bot_token.lower():
            return {
                "accessible": True,
                "bot_username": "@mock_ap_bot",
                "chat_accessible": True,
                "message": "Telegram Bot configured in development mock mode.",
            }

        url = f"{self.base_url}/getMe"
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                resp = await client.get(url)
                if resp.status_code != 200:
                    return {
                        "accessible": False,
                        "message": f"Telegram API returned HTTP {resp.status_code}: {resp.text}",
                    }
                data = resp.json()
                if not data.get("ok"):
                    return {
                        "accessible": False,
                        "message": data.get("description") or "Telegram token verification failed.",
                    }
                bot_user = data.get("result", {})
                bot_name = bot_user.get("username", "")

                chat_ok = True
                chat_msg = ""
                if chat_id:
                    probe_msg = (
                        f"<b>S4 Automations Channel Probe</b>\n\n"
                        f"Connection verified for bot @{bot_name}.\n"
                        f"This Telegram channel is active and listening for vendor invoice documents."
                    )
                    send_res = await self.send_message(chat_id=chat_id, text=probe_msg)
                    chat_ok = send_res.get("ok", False)
                    if not chat_ok:
                        chat_msg = "Bot token valid, but failed to deliver test message to Chat ID. Ensure you have sent /start to the bot."

                return {
                    "accessible": True,
                    "bot_username": f"@{bot_name}" if bot_name else "",
                    "chat_accessible": chat_ok,
                    "message": chat_msg or (f"Successfully connected to Telegram Bot @{bot_name}." + (f" Test message delivered to chat {chat_id}." if chat_id and chat_ok else "")),
                }
        except Exception as e:
            return {
                "accessible": False,
                "message": f"Failed to connect to Telegram API: {str(e)}",
            }

