"""Integration tests for F-AP Autonomous Agentic Brain & Specialized AP Tools."""

import pytest
from unittest.mock import AsyncMock, patch
from sqlmodel import Session, select

from app.db.session import get_engine
from app.models.db_models import (
    ClientOrganization,
    StagedTransaction,
    AgentExecutionRun,
)
from app.services.agentic_brain_service import AgenticBrainService
from app.services.mailjet_service import MailjetService
from app.services.telegram_service import TelegramService


@pytest.fixture
def f_ap_brain_setup():
    client_id = "test_fap_brain_client"
    with Session(get_engine()) as db:
        # Clean previous records
        for tx in db.exec(select(StagedTransaction).where(StagedTransaction.client_id == client_id)).all():
            db.delete(tx)
        for r in db.exec(select(AgentExecutionRun).where(AgentExecutionRun.client_id == client_id)).all():
            db.delete(r)

        client = db.get(ClientOrganization, client_id)
        if not client:
            client = ClientOrganization(
                id=client_id,
                name="F-AP Brain Test Org",
                industry="Construction & Procurement",
                currency="GHS",
                status="active",
                custom_config={
                    "telegram_config": {
                        "default_chat_id": "123456789",
                        "chat_id": "123456789",
                    },
                    "ap_matching_config": {
                        "price_tolerance_pct": 1.0,
                        "amount_tolerance_ghs": 20.0,
                        "quantity_tolerance_pct": 0.0,
                    },
                    "purchase_orders": [
                        {
                            "po_number": "PO-2026-901",
                            "vendor_name": "Cement Corp Ghana",
                            "total_amount": 2500.0,
                            "status": "OPEN",
                            "line_items": [
                                {
                                    "description": "Portland Cement 50kg",
                                    "quantity": 50.0,
                                    "unit_price": 50.0,
                                }
                            ],
                        }
                    ],
                },
                agents=[
                    {
                        "id": "agent_f_ap_autonomous",
                        "name": "Forwarding AP Agent",
                        "section": "F_AP",
                        "autonomy_level": "semi_autonomous",
                        "agent_email": "test-fap-brain-client.fap@agents.service4gh.com",
                        "is_active": True,
                    }
                ],
            )
            db.add(client)
        else:
            client.agents = [
                {
                    "id": "agent_f_ap_autonomous",
                    "name": "Forwarding AP Agent",
                    "section": "F_AP",
                    "autonomy_level": "semi_autonomous",
                    "agent_email": "test-fap-brain-client.fap@agents.service4gh.com",
                    "is_active": True,
                }
            ]
            db.add(client)
        db.commit()
        db.refresh(client)
        agent = client.agents[0]
        return client, agent


@pytest.mark.asyncio
async def test_tool_match_bill_against_po_and_delivery(f_ap_brain_setup):
    client, agent = f_ap_brain_setup

    with Session(get_engine()) as db:
        # 1. Clean matching bill
        clean_bill = StagedTransaction(
            client_id=client.id,
            batch_id="batch_ap_brain_1",
            pipeline_type="AP",
            transaction_date="2026-11-25",
            source_file_name="cement_invoice_clean.pdf",
            item_or_description="Portland Cement 50kg",
            quantity_or_debit=50.0,
            rate_or_price=50.0,
            total_amount=2500.0,
            metadata_json={"vendor_name": "Cement Corp Ghana", "po_number": "PO-2026-901"},
        )
        # 2. Variance bill (rate 70 vs PO rate 50)
        variance_bill = StagedTransaction(
            client_id=client.id,
            batch_id="batch_ap_brain_1",
            pipeline_type="AP",
            transaction_date="2026-11-25",
            source_file_name="cement_invoice_high.pdf",
            item_or_description="Portland Cement 50kg",
            quantity_or_debit=50.0,
            rate_or_price=70.0,
            total_amount=3500.0,
            metadata_json={"vendor_name": "Cement Corp Ghana", "po_number": "PO-2026-901"},
        )
        db.add(clean_bill)
        db.add(variance_bill)
        db.commit()
        db.refresh(clean_bill)
        db.refresh(variance_bill)

        tool_res = await AgenticBrainService.execute_tool(
            db=db,
            client=client,
            agent=agent,
            tool_name="match_bill_against_po_and_delivery",
            tool_input={"month": "November", "year": 2026},
        )

        assert tool_res["status"] == "success"
        assert tool_res["matched_clean_count"] == 1
        assert tool_res["held_variance_count"] == 1
        assert tool_res["auto_approved"] == 1

        db.refresh(clean_bill)
        db.refresh(variance_bill)
        assert clean_bill.approved is True
        assert clean_bill.status == "APPROVED"
        assert variance_bill.approved is False
        assert variance_bill.status == "HELD_VARIANCE"


@pytest.mark.asyncio
async def test_tool_propose_weekly_ap_payment_run(f_ap_brain_setup):
    client, agent = f_ap_brain_setup

    with patch.object(TelegramService, "send_message", new_callable=AsyncMock) as mock_tg:
        mock_tg.return_value = {"ok": True}

        with Session(get_engine()) as db:
            b1 = StagedTransaction(
                client_id=client.id,
                batch_id="batch_pay_1",
                pipeline_type="AP",
                approved=True,
                transaction_date="2026-11-20",
                source_file_name="wht_bill.pdf",
                item_or_description="Consulting Services",
                total_amount=10000.0,
                metadata_json={"vendor_name": "Consulting Partners", "wht_amount": 750.0},
            )
            b2 = StagedTransaction(
                client_id=client.id,
                batch_id="batch_pay_1",
                pipeline_type="AP",
                approved=True,
                transaction_date="2026-11-22",
                source_file_name="early_discount_bill.pdf",
                item_or_description="Hardware Supplies",
                total_amount=5000.0,
                metadata_json={"vendor_name": "Fast Hardware Ltd", "has_early_discount": True},
            )
            db.add(b1)
            db.add(b2)
            db.commit()

            pay_res = await AgenticBrainService.execute_tool(
                db=db,
                client=client,
                agent=agent,
                tool_name="propose_weekly_ap_payment_run",
                tool_input={"optimize_early_discounts": True},
            )

            assert pay_res["status"] == "success"
            assert pay_res["batch_count"] == 2
            assert pay_res["gross_total"] == 15000.0
            assert pay_res["wht_segregated"] == 750.0
            assert pay_res["early_discounts_captured"] == 100.0  # 2% of 5000
            # Net = (10000 - 750) + (5000 - 100) = 9250 + 4900 = 14150
            assert pay_res["net_cash_required"] == 14150.0

            mock_tg.assert_called_once()
            call_text = mock_tg.call_args.kwargs["text"]
            assert "Weekly Payment Run Proposal" in call_text
            assert "14,150.00" in call_text


@pytest.mark.asyncio
async def test_tool_dispatch_vendor_discrepancy_query(f_ap_brain_setup):
    client, agent = f_ap_brain_setup

    with patch.object(MailjetService, "send_email", new_callable=AsyncMock) as mock_mail:
        mock_mail.return_value = {"success": True}

        with Session(get_engine()) as db:
            tx = StagedTransaction(
                client_id=client.id,
                batch_id="batch_disc_1",
                pipeline_type="AP",
                transaction_date="2026-11-26",
                source_file_name="overbilled_invoice.pdf",
                item_or_description="Logistics Haulage Services",
                total_amount=8200.0,
                discrepancy_amount=1200.0,
                discrepancy_reason="Unit price exceeds PO rate by +GHS 1,200.00.",
                metadata_json={
                    "vendor_name": "Speedy Logistics Ltd",
                    "vendor_email": "billing@speedylogistics.com",
                    "matched_po_number": "PO-LOG-88",
                    "net_variance_amount": 1200.0,
                },
            )
            db.add(tx)
            db.commit()
            db.refresh(tx)

            res = await AgenticBrainService.execute_tool(
                db=db,
                client=client,
                agent=agent,
                tool_name="dispatch_vendor_discrepancy_query",
                tool_input={"staged_id": tx.id, "request_credit_note": True},
            )

            assert res["status"] == "success"
            assert res["vendor_name"] == "Speedy Logistics Ltd"
            assert "credit note" in res["discrepancy_query"]

            db.refresh(tx)
            assert tx.status == "VENDOR_QUERY_OPEN"
            assert tx.metadata_json["vendor_query_dispatched"] is True

            mock_mail.assert_called_once()
            assert mock_mail.call_args.kwargs["to_email"] == "billing@speedylogistics.com"


@pytest.mark.asyncio
async def test_tool_apply_vendor_credit_note(f_ap_brain_setup):
    client, agent = f_ap_brain_setup

    with Session(get_engine()) as db:
        # Original bill: GHS 5,000.00
        bill = StagedTransaction(
            client_id=client.id,
            batch_id="batch_cn_1",
            pipeline_type="AP",
            transaction_date="2026-11-20",
            source_file_name="vendor_bill_5000.pdf",
            item_or_description="Building Sand 10 Tippers",
            total_amount=5000.0,
            metadata_json={"vendor_name": "Quarry Supplies GH"},
        )
        # Credit note: -GHS 1,000.00
        credit_note = StagedTransaction(
            client_id=client.id,
            batch_id="batch_cn_1",
            pipeline_type="AP",
            transaction_date="2026-11-24",
            source_file_name="credit_note_1000.pdf",
            item_or_description="Credit Note: Returned Damaged Sand",
            total_amount=-1000.0,
            metadata_json={"vendor_name": "Quarry Supplies GH", "is_credit_note": True},
        )
        db.add(bill)
        db.add(credit_note)
        db.commit()
        db.refresh(bill)
        db.refresh(credit_note)

        res = await AgenticBrainService.execute_tool(
            db=db,
            client=client,
            agent=agent,
            tool_name="apply_vendor_credit_note",
            tool_input={"credit_note_staged_id": credit_note.id, "target_bill_staged_id": bill.id},
        )

        assert res["status"] == "success"
        assert res["credited_amount"] == 1000.0
        assert res["new_bill_total"] == 4000.0

        db.refresh(bill)
        db.refresh(credit_note)
        assert bill.total_amount == 4000.0
        assert credit_note.status == "CREDIT_APPLIED"


@pytest.mark.asyncio
async def test_f_ap_plan_and_execute_goal(f_ap_brain_setup):
    client, agent = f_ap_brain_setup

    with Session(get_engine()) as db:
        b = StagedTransaction(
            client_id=client.id,
            batch_id="batch_goal_1",
            pipeline_type="AP",
            transaction_date="2026-11-27",
            source_file_name="clean_cement_bill.pdf",
            item_or_description="Portland Cement 50kg",
            quantity_or_debit=50.0,
            rate_or_price=50.0,
            total_amount=2500.0,
            metadata_json={"vendor_name": "Cement Corp Ghana", "po_number": "PO-2026-901"},
        )
        db.add(b)
        db.commit()

        # Goal directing 3-way match and payment run proposal
        goal = "Run 3-way match on November vendor bills and propose weekly payment run"
        run_res = await AgenticBrainService.plan_and_execute_goal(
            db=db,
            client=client,
            agent=agent,
            goal=goal,
            trigger_source="UI",
            month="November",
            year=2026,
        )

        assert run_res["status"] in ("COMPLETED", "PARTIAL")
        assert run_res["actions_taken_count"] >= 2

        # Verify steps executed
        steps = run_res.get("reasoning_steps") or []
        step_tools = [s["tool_name"] for s in steps]
        assert "match_bill_against_po_and_delivery" in step_tools
        assert "propose_weekly_ap_payment_run" in step_tools
