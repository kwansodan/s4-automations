"""Automated test suite verifying the single authoritative accounting_agents database table,
automatic stock template seeding, client pipeline ingestion, catalog filtering,
and promotion of client pipelines into global stock templates.
"""

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app.main import app
from app.db.session import get_engine, seed_and_sync_accounting_agents
from app.models.db_models import (
    ClientOrganization,
    Organization,
    AccountingAgent,
    STOCK_AGENT_TEMPLATES,
)
from app.services.agent_comms_service import AgentCommsService


@pytest.fixture
def client():
    with TestClient(app) as tc:
        yield tc


@pytest.fixture
def test_setup():
    """Seeds test organization, client with pipelines, and verifies sync."""
    with Session(get_engine()) as db:
        # Create or update parent organization
        org = db.get(Organization, "test_tenant_registry")
        if not org:
            org = Organization(
                id="test_tenant_registry",
                name="Test Registry Org",
                plan_tier="PRO",
                subscription_status="ACTIVE",
            )
            db.add(org)

        # Create test client with a legacy pipeline and a custom agent
        cid = "test_single_db_client"
        existing = db.get(ClientOrganization, cid)
        if existing:
            # Clean up existing agents for this client
            for ag in db.exec(select(AccountingAgent).where(AccountingAgent.client_id == cid)).all():
                db.delete(ag)
            db.delete(existing)
            db.commit()

        test_client_org = ClientOrganization(
            id=cid,
            name="Apex Manufacturing Co",
            industry="Manufacturing",
            organization_id="test_tenant_registry",
            pipelines=[
                {
                    "id": "pipe_apex_slips",
                    "name": "Apex Daily Slips Pipeline",
                    "section": "AR",
                    "source_type": "google_drive",
                    "source_identifier": "folder_apex_slips_123",
                    "schedule": "Daily @ 08:00 UTC",
                    "human_instructions": "Extract customer daily slips and stage for invoicing.",
                    "is_active": True,
                }
            ],
            agents=[
                {
                    "id": "agent_apex_detergent",
                    "name": "Apex Detergent Bills Agent",
                    "section": "AP",
                    "source_type": "onedrive",
                    "source_identifier": "folder_apex_detergent_456",
                    "schedule": "Daily @ 09:00 UTC",
                    "human_instructions": "Review vendor detergent bills and run 3-way match.",
                    "is_active": True,
                }
            ],
        )
        db.add(test_client_org)
        db.commit()

        # Run database seeding and ingestion
        seed_and_sync_accounting_agents(db)

    yield {"client_id": "test_single_db_client", "org_id": "test_tenant_registry"}

    # Cleanup
    with Session(get_engine()) as db:
        for ag in db.exec(select(AccountingAgent).where(AccountingAgent.client_id == "test_single_db_client")).all():
            db.delete(ag)
        promoted = db.get(AccountingAgent, "stock_apex-daily-slips-pipeline")
        if promoted:
            db.delete(promoted)
        c = db.get(ClientOrganization, "test_single_db_client")
        if c:
            db.delete(c)
        o = db.get(Organization, "test_tenant_registry")
        if o:
            db.delete(o)
        db.commit()


def test_stock_templates_seeded_in_single_database(test_setup):
    """Verifies that all canonical stock agent templates exist in the single accounting_agents table."""
    with Session(get_engine()) as db:
        stock_agents = db.exec(
            select(AccountingAgent).where(AccountingAgent.is_stock_template == True)
        ).all()
        stock_ids = {a.id for a in stock_agents}
        assert len(stock_agents) >= 5
        assert "stock_f_ap" in stock_ids
        assert "stock_ar" in stock_ids
        assert "stock_bank_recon" in stock_ids
        assert "stock_gl_accountant" in stock_ids
        assert "stock_financial_reporting" in stock_ids

        # Verify attributes on stock F-AP agent
        f_ap = db.get(AccountingAgent, "stock_f_ap")
        assert f_ap is not None
        assert f_ap.client_id == "GLOBAL_STOCK"
        assert f_ap.section == "AP"
        assert f_ap.requires_vendor_master == True
        assert "Approved Vendor Master Anti-Fraud Bank Check" in f_ap.capabilities


def test_client_pipelines_auto_ingested_into_single_database(test_setup):
    """Verifies that client pipelines and agents are ingested into accounting_agents with client attribution."""
    with Session(get_engine()) as db:
        client_agents = db.exec(
            select(AccountingAgent).where(AccountingAgent.client_id == test_setup["client_id"])
        ).all()
        assert len(client_agents) >= 2
        agent_map = {a.id: a for a in client_agents}

        # Verify ingested pipeline
        slips_pipe = agent_map.get("pipe_apex_slips")
        assert slips_pipe is not None
        assert slips_pipe.is_stock_template == False
        assert slips_pipe.section == "AR"
        assert slips_pipe.source_type == "google_drive"
        assert slips_pipe.source_identifier == "folder_apex_slips_123"

        # Verify ingested agent
        bills_ag = agent_map.get("agent_apex_detergent")
        assert bills_ag is not None
        assert bills_ag.is_stock_template == False
        assert bills_ag.section == "AP"
        assert bills_ag.source_type == "onedrive"


def test_admin_agent_catalog_endpoint_scopes_and_filtering(client, test_setup):
    """Tests GET /api/v1/admin/agent-catalog with scope, section, and client_id filtering."""
    # 1. Fetch all agents in the registry
    res_all = client.get(
        "/api/v1/admin/agent-catalog?scope=all",
        headers={"X-Operator-Role": "platform_admin"},
    )
    assert res_all.status_code == 200
    data_all = res_all.json()
    assert data_all["total_count"] >= 7
    assert data_all["stock_count"] >= 5
    assert data_all["deployed_count"] >= 2
    assert "templates" in data_all
    assert "agents" in data_all

    # 2. Fetch only stock templates
    res_stock = client.get(
        "/api/v1/admin/agent-catalog?scope=stock",
        headers={"X-Operator-Role": "platform_admin"},
    )
    assert res_stock.status_code == 200
    data_stock = res_stock.json()
    assert all(a.get("is_stock_template") == True for a in data_stock["agents"])

    # 3. Fetch only deployed client pipelines
    res_deployed = client.get(
        "/api/v1/admin/agent-catalog?scope=deployed",
        headers={"X-Operator-Role": "platform_admin"},
    )
    assert res_deployed.status_code == 200
    data_deployed = res_deployed.json()
    assert all(a.get("is_stock_template") == False for a in data_deployed["agents"])
    assert any(a.get("id") == "pipe_apex_slips" for a in data_deployed["agents"])

    # 4. Filter by section=AP
    res_ap = client.get(
        "/api/v1/admin/agent-catalog?section=AP",
        headers={"X-Operator-Role": "platform_admin"},
    )
    assert res_ap.status_code == 200
    data_ap = res_ap.json()
    for ag in data_ap["agents"]:
        assert ag.get("section") in ("AP", "F_AP")


def test_promote_client_pipeline_to_stock_template(client, test_setup):
    """Tests POST /api/v1/admin/agent-catalog/promote-to-stock/{agent_id}."""
    res_promote = client.post(
        "/api/v1/admin/agent-catalog/promote-to-stock/pipe_apex_slips",
        headers={"X-Operator-Role": "platform_admin"},
    )
    assert res_promote.status_code == 200
    data = res_promote.json()
    assert data["success"] == True
    stock_tmpl = data["stock_template"]
    assert stock_tmpl["is_stock_template"] == True
    assert stock_tmpl["client_id"] == "GLOBAL_STOCK"
    assert stock_tmpl["name"] == "Apex Daily Slips Pipeline"
    assert stock_tmpl["badge"] == "Stock Pipeline"

    # Verify that it now appears in the catalog under stock templates
    res_verify = client.get(
        "/api/v1/admin/agent-catalog?scope=stock",
        headers={"X-Operator-Role": "platform_admin"},
    )
    assert res_verify.status_code == 200
    stock_agents = res_verify.json()["agents"]
    assert any(a.get("id") == stock_tmpl["id"] for a in stock_agents)


def test_client_crud_synchronizes_accounting_agents_table(client, test_setup):
    """Verifies that adding, updating, or deleting an agent/pipeline through client endpoints synchronizes accounting_agents."""
    cid = test_setup["client_id"]

    # 1. Add a new agent via client endpoint
    new_agent_payload = {
        "id": "pipe_apex_bank_parser",
        "name": "Apex Custom Bank Parser",
        "section": "BANK",
        "pipeline_type": "BANK",
        "source_type": "email",
        "is_active": True,
    }
    res_add = client.post(
        f"/api/v1/clients/{cid}/agents",
        json=new_agent_payload,
        headers={"X-Operator-Role": "platform_admin"},
    )
    assert res_add.status_code == 200

    # Verify presence in database table
    with Session(get_engine()) as db:
        db_agent = db.get(AccountingAgent, "pipe_apex_bank_parser")
        assert db_agent is not None
        assert db_agent.client_id == cid
        assert db_agent.section == "BANK"
        assert db_agent.name == "Apex Custom Bank Parser"

    # 2. Delete the agent via client delete endpoint
    res_del = client.delete(
        f"/api/v1/clients/{cid}/agents/pipe_apex_bank_parser",
        headers={"X-Operator-Role": "platform_admin"},
    )
    assert res_del.status_code == 200

    # Verify removal from database table
    with Session(get_engine()) as db:
        deleted_agent = db.get(AccountingAgent, "pipe_apex_bank_parser")
        assert deleted_agent is None
