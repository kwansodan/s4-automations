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


def test_client_available_agents_endpoint(client, test_setup):
    """Verifies GET /api/v1/clients/{client_id}/available-agents returns all stock templates with client-specific active status."""
    cid = test_setup["client_id"]
    res = client.get(
        f"/api/v1/clients/{cid}/available-agents",
        headers={"X-Operator-Role": "firm_admin"},
    )
    assert res.status_code == 200
    data = res.json()
    assert data["client_id"] == cid
    assert data["total_available"] >= 5

    available_templates = data["available_agents"]
    template_ids = [t["template_id"] for t in available_templates]

    # Verify core stock agents exist in library including GL and FR
    assert any(t in template_ids for t in ("f-ap", "f-ap-agent"))
    assert any(t in template_ids for t in ("ar", "daily-ar-agent"))
    assert any(t in template_ids for t in ("bank-recon", "bank-recon-agent"))
    assert any(t in template_ids for t in ("gl-accountant", "gl-closing-agent"))
    assert any(t in template_ids for t in ("financial-reporting", "financial-reporting-agent"))

    # In test_setup, apex has an AR pipeline and an AP agent, but no GL or FR agent
    gl_item = next(t for t in available_templates if t["template_id"] in ("gl-accountant", "gl-closing-agent"))
    assert gl_item["is_active_for_client"] == False
    assert gl_item["section"] == "GL"

    fr_item = next(t for t in available_templates if t["template_id"] in ("financial-reporting", "financial-reporting-agent"))
    assert fr_item["is_active_for_client"] == False
    assert fr_item["section"] == "FR"


def test_client_1_click_activate_stock_agent(client, test_setup):
    """Verifies 1-click activation of General Ledger and Financial Reporting core agents."""
    cid = test_setup["client_id"]

    # 1. Activate GL Closing Accountant Agent in 1 click (using alias gl-closing-agent)
    res_gl = client.post(
        f"/api/v1/clients/{cid}/agents/activate-stock/gl-closing-agent",
        json={},
        headers={"X-Operator-Role": "firm_admin"},
    )
    assert res_gl.status_code == 200
    gl_data = res_gl.json()
    assert gl_data["success"] == True
    assert "GL Closing Agent" in gl_data["message"]
    activated_gl = gl_data["agent"]
    assert activated_gl["section"] == "GL"
    assert activated_gl["entity_type"] == "gl_journal"
    assert "@" in activated_gl["agent_email"]
    assert activated_gl["whatsapp_routing_tag"] is not None

    # 2. Activate Financial Reporting & Disclosures Agent in 1 click
    res_fr = client.post(
        f"/api/v1/clients/{cid}/agents/activate-stock/financial-reporting-agent",
        json={"custom_name": "Apex Custom FR Reporting Agent"},
        headers={"X-Operator-Role": "firm_admin"},
    )
    assert res_fr.status_code == 200
    fr_data = res_fr.json()
    assert fr_data["success"] == True
    activated_fr = fr_data["agent"]
    assert activated_fr["name"] == "Apex Custom FR Reporting Agent"
    assert activated_fr["section"] == "FR"
    assert activated_fr["entity_type"] == "fr_statement_pack"

    # 3. Verify client.agents and client.pipelines contain both agents
    with Session(get_engine()) as db:
        c_org = db.get(ClientOrganization, cid)
        assert c_org is not None
        sections = [a.get("section") for a in (c_org.agents or [])]
        assert "GL" in sections
        assert "FR" in sections

        # Verify DB accounting_agents table contains them as active agents
        gl_db = db.exec(
            select(AccountingAgent).where(
                AccountingAgent.client_id == cid,
                AccountingAgent.section == "GL",
            )
        ).first()
        assert gl_db is not None
        assert gl_db.is_active == True

        fr_db = db.exec(
            select(AccountingAgent).where(
                AccountingAgent.client_id == cid,
                AccountingAgent.section == "FR",
            )
        ).first()
        assert fr_db is not None
        assert fr_db.is_active == True

    # 4. Verify available-agents endpoint now reflects both as active
    res_avail = client.get(
        f"/api/v1/clients/{cid}/available-agents",
        headers={"X-Operator-Role": "firm_admin"},
    )
    assert res_avail.status_code == 200
    library = res_avail.json()["available_agents"]
    gl_now = next(t for t in library if t["template_id"] in ("gl-accountant", "gl-closing-agent"))
    assert gl_now["is_active_for_client"] == True
    assert gl_now["active_agent_id"] is not None

    fr_now = next(t for t in library if t["template_id"] in ("financial-reporting", "financial-reporting-agent"))
    assert fr_now["is_active_for_client"] == True
    assert fr_now["active_agent_id"] is not None


def test_ap_agent_activation_policy_configuration_and_verification(client, test_setup):
    """Verifies that F-AP stock agent activates with email defaults, ap_policy_config,
    supports policy overrides, and respects statutory WHT and lookback duplicate verification.
    """
    cid = test_setup["client_id"]
    from app.services.ap_verification_service import APVerificationService

    # 1. Activate F-AP agent for client
    res = client.post(
        f"/api/v1/clients/{cid}/agents/activate-stock/f-ap",
        headers={"X-Operator-Role": "firm_admin"},
    )
    assert res.status_code == 200
    data = res.json()
    assert data["success"] is True
    agent = data["agent"]
    assert agent["section"] == "AP"
    assert agent["source_type"] == "email"
    assert "ap_policy_config" in agent
    policy = agent["ap_policy_config"]
    assert policy["vendor_bank_fraud_strictness"] == "STRICT_BLOCK"
    assert policy["wht_applicable"] is True
    assert policy["duplicate_window_days"] == 365

    # 2. Update AP agent with custom policy settings via wizard save
    custom_policy = {
        "vendor_bank_fraud_strictness": "FLAG_ANOMALY",
        "wht_applicable": True,
        "default_wht_rate": 0.075,
        "wht_goods_rate": 0.03,
        "wht_services_rate": 0.075,
        "duplicate_window_days": 180,
        "auto_approve_max_amount": 2500.0,
        "unregistered_vendor_policy": "PROVISIONAL_DRAFT",
        "po_matching_strictness": "TOLERANCE_2_PERCENT",
    }
    update_payload = {
        "id": agent["id"],
        "name": "Polaris F-AP Production Agent",
        "section": "AP",
        "pipeline_type": "AP",
        "source_type": "email",
        "is_active": True,
        "ap_policy_config": custom_policy,
    }
    res_save = client.post(
        f"/api/v1/clients/{cid}/agents",
        json=update_payload,
        headers={"X-Operator-Role": "firm_admin"},
    )
    assert res_save.status_code == 200

    with Session(get_engine()) as db:
        c_org = db.get(ClientOrganization, cid)
        saved_ag = next((a for a in c_org.agents if a.get("id") == agent["id"]), None)
        assert saved_ag is not None
        assert saved_ag.get("ap_policy_config") == custom_policy

    # 3. Verify APVerificationService statutory WHT calculation with policy override
    tax_res = APVerificationService.compute_west_african_taxes_and_wht(
        country_code="GH",
        subtotal=1000.0,
        is_service=True,
        vendor_has_tin=True,
        apply_wht=True,
        wht_rate_override=custom_policy["wht_services_rate"],
    )
    assert tax_res["subtotal"] == 1000.0
    assert tax_res["wht_applicable"] is True
    assert tax_res["wht_rate_percent"] == 7.5
    assert tax_res["wht_amount"] == 75.0
    assert tax_res["net_payable"] == round(tax_res["gross_total"] - 75.0, 2)

    # 4. Verify APVerificationService duplicate bill lookback window handling
    with Session(get_engine()) as db:
        is_dup, msg, _ = APVerificationService.check_duplicate_bill(
            db=db,
            client_id=cid,
            vendor_name="Acme Supplies",
            bill_number="INV-9999",
            total_amount=500.0,
            lookback_days=0,
        )
        assert is_dup is False
        assert "disabled" in msg.lower()

