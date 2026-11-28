"""Unit test suite for TelegramService (messages, action cards, file download, webhooks)."""

import pytest
from app.services.telegram_service import TelegramService


@pytest.mark.asyncio
async def test_telegram_send_message_and_action_card():
    """Verifies that TelegramService dispatches messages and formatted action cards."""
    tg = TelegramService()

    # Send message
    res_msg = await tg.send_message(chat_id=12345678, text="Hello AP Controller")
    assert res_msg.get("ok") is True

    # Send interactive action card
    res_card = await tg.send_invoice_action_card(
        chat_id=12345678,
        vendor_name="TotalEnergies Ghana PLC",
        bill_number="INV-2026-001",
        currency="GHS",
        total_amount=1219.00,
        staged_id="staged_101",
        tax_info="VAT: 159.00, NHIL: 25.00, GETFund: 25.00, COVID: 10.00",
        wht_info="3.0% (30.00 GHS)",
        fraud_alert=None,
        document_url="https://books.zoho.com/app#/bills/12345",
    )
    assert res_card.get("ok") is True


@pytest.mark.asyncio
async def test_telegram_download_file_and_webhook():
    """Verifies file download and webhook configuration handling."""
    tg = TelegramService()

    file_bytes, filename = await tg.download_file("file_mock_999")
    assert len(file_bytes) > 0
    assert "file_mock_999" in filename

    wh_res = await tg.set_webhook("https://aut.service4gh.com/api/v1/agents/webhooks/telegram")
    assert wh_res.get("ok") is True
