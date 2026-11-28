"""Unit tests for ApMatchingService (3-Way Matching & PO Reconciliation)."""

import pytest
from sqlmodel import Session, select
from app.db.session import get_engine
from app.models.db_models import ClientOrganization, StagedTransaction
from app.services.ap_matching_service import ApMatchingService, MatchStatus


@pytest.fixture
def ap_matching_setup():
    client_id = "test_matching_org"
    with Session(get_engine()) as db:
        # Clean previous test records
        for tx in db.exec(select(StagedTransaction).where(StagedTransaction.client_id == client_id)).all():
            db.delete(tx)

        client = db.get(ClientOrganization, client_id)
        if not client:
            client = ClientOrganization(
                id=client_id,
                name="Matching Test Org",
                industry="Logistics & Construction",
                currency="GHS",
                status="active",
                custom_config={
                    "ap_matching_config": {
                        "price_tolerance_pct": 2.0,  # 2%
                        "amount_tolerance_ghs": 25.0,  # GHS 25.00
                        "quantity_tolerance_pct": 0.0,
                    },
                    "purchase_orders": [
                        {
                            "po_number": "PO-2026-101",
                            "vendor_name": "Kempinski Supplies Ltd",
                            "total_amount": 1000.0,
                            "status": "OPEN",
                            "line_items": [
                                {
                                    "description": "Industrial Laundry Detergent 50L",
                                    "quantity": 10.0,
                                    "unit_price": 100.0,
                                }
                            ],
                        },
                        {
                            "po_number": "PO-2026-102",
                            "vendor_name": "Shell Ghana",
                            "total_amount": 5000.0,
                            "status": "OPEN",
                            "line_items": [
                                {
                                    "description": "Diesel Fuel AGO",
                                    "quantity": 500.0,
                                    "unit_price": 10.0,
                                }
                            ],
                        },
                    ],
                },
            )
            db.add(client)
        else:
            client.custom_config = {
                "ap_matching_config": {
                    "price_tolerance_pct": 2.0,
                    "amount_tolerance_ghs": 25.0,
                    "quantity_tolerance_pct": 0.0,
                },
                "purchase_orders": [
                    {
                        "po_number": "PO-2026-101",
                        "vendor_name": "Kempinski Supplies Ltd",
                        "total_amount": 1000.0,
                        "status": "OPEN",
                        "line_items": [
                            {
                                "description": "Industrial Laundry Detergent 50L",
                                "quantity": 10.0,
                                "unit_price": 100.0,
                            }
                        ],
                    },
                    {
                        "po_number": "PO-2026-102",
                        "vendor_name": "Shell Ghana",
                        "total_amount": 5000.0,
                        "status": "OPEN",
                        "line_items": [
                            {
                                "description": "Diesel Fuel AGO",
                                "quantity": 500.0,
                                "unit_price": 10.0,
                            }
                        ],
                    },
                ],
            }
            db.add(client)
        db.commit()
        db.refresh(client)
        return client


def test_3_way_match_exact(ap_matching_setup):
    client = ap_matching_setup
    with Session(get_engine()) as db:
        tx = StagedTransaction(
            client_id=client.id,
            batch_id="batch_match_1",
            pipeline_type="AP",
            transaction_date="2026-11-20",
            source_file_name="inv_kempinski_101.pdf",
            item_or_description="Industrial Laundry Detergent 50L",
            quantity_or_debit=10.0,
            rate_or_price=100.0,
            total_amount=1000.0,
            metadata_json={"vendor_name": "Kempinski Supplies Ltd", "po_number": "PO-2026-101"},
        )
        db.add(tx)
        db.commit()
        db.refresh(tx)

        res = ApMatchingService.match_vendor_bill(session=db, client=client, staged_tx=tx)

        assert res.status == MatchStatus.MATCHED_EXACT
        assert res.is_matched is True
        assert res.can_auto_approve is True
        assert res.net_variance_amount == 0.0
        assert res.po_number == "PO-2026-101"


def test_3_way_match_within_tolerance(ap_matching_setup):
    client = ap_matching_setup
    with Session(get_engine()) as db:
        # Billed GHS 1,015.00 (within GHS 25 tolerance)
        tx = StagedTransaction(
            client_id=client.id,
            batch_id="batch_match_2",
            pipeline_type="AP",
            transaction_date="2026-11-21",
            source_file_name="inv_kempinski_101_var.pdf",
            item_or_description="Industrial Laundry Detergent 50L",
            quantity_or_debit=10.0,
            rate_or_price=101.5,
            total_amount=1015.0,
            metadata_json={"vendor_name": "Kempinski Supplies Ltd", "po_number": "PO-2026-101"},
        )
        db.add(tx)
        db.commit()
        db.refresh(tx)

        res = ApMatchingService.match_vendor_bill(session=db, client=client, staged_tx=tx)

        assert res.status == MatchStatus.MATCHED_WITHIN_TOLERANCE
        assert res.is_matched is True
        assert res.can_auto_approve is True
        assert res.net_variance_amount == 15.0


def test_3_way_match_price_variance_exceeded(ap_matching_setup):
    client = ap_matching_setup
    with Session(get_engine()) as db:
        # Billed GHS 1,200.00 (rate 120 vs PO rate 100 -> +GHS 200 variance, exceeds tolerance)
        tx = StagedTransaction(
            client_id=client.id,
            batch_id="batch_match_3",
            pipeline_type="AP",
            transaction_date="2026-11-22",
            source_file_name="inv_kempinski_high.pdf",
            item_or_description="Industrial Laundry Detergent 50L",
            quantity_or_debit=10.0,
            rate_or_price=120.0,
            total_amount=1200.0,
            metadata_json={"vendor_name": "Kempinski Supplies Ltd", "po_number": "PO-2026-101"},
        )
        db.add(tx)
        db.commit()
        db.refresh(tx)

        res = ApMatchingService.match_vendor_bill(session=db, client=client, staged_tx=tx)

        assert res.status == MatchStatus.PRICE_VARIANCE_EXCEEDED
        assert res.is_matched is False
        assert res.can_auto_approve is False
        assert res.net_variance_amount == 200.0
        assert "exceeds PO rate" in res.discrepancy_summary


def test_3_way_match_quantity_variance_exceeded(ap_matching_setup):
    client = ap_matching_setup
    with Session(get_engine()) as db:
        # Billed 600L diesel vs PO approved 500L
        tx = StagedTransaction(
            client_id=client.id,
            batch_id="batch_match_4",
            pipeline_type="AP",
            transaction_date="2026-11-23",
            source_file_name="inv_shell_qty.pdf",
            item_or_description="Diesel Fuel AGO",
            quantity_or_debit=600.0,
            rate_or_price=10.0,
            total_amount=6000.0,
            metadata_json={"vendor_name": "Shell Ghana", "po_number": "PO-2026-102"},
        )
        db.add(tx)
        db.commit()
        db.refresh(tx)

        res = ApMatchingService.match_vendor_bill(session=db, client=client, staged_tx=tx)

        assert res.status == MatchStatus.QUANTITY_VARIANCE_EXCEEDED
        assert res.is_matched is False
        assert res.can_auto_approve is False
        assert res.net_variance_amount == 1000.0
        assert "Billed quantity" in res.discrepancy_summary


def test_3_way_match_direct_bill_no_po(ap_matching_setup):
    client = ap_matching_setup
    with Session(get_engine()) as db:
        tx = StagedTransaction(
            client_id=client.id,
            batch_id="batch_match_5",
            pipeline_type="AP",
            transaction_date="2026-11-24",
            source_file_name="utility_bill_ecg.pdf",
            item_or_description="Monthly Office Electricity",
            quantity_or_debit=1.0,
            rate_or_price=850.0,
            total_amount=850.0,
            metadata_json={"vendor_name": "Electricity Company of Ghana"},
        )
        db.add(tx)
        db.commit()
        db.refresh(tx)

        res = ApMatchingService.match_vendor_bill(session=db, client=client, staged_tx=tx)

        assert res.status == MatchStatus.NO_PO_FOUND
        assert res.is_matched is False
        assert res.can_auto_approve is False
