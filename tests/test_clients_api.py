"""Tests for Client Management and Audit Trail API Endpoints."""

import time
import pytest
from fastapi.testclient import TestClient
from app.main import app
from app.db.session import init_db

client = TestClient(app)


@pytest.fixture(autouse=True)
def setup_db():
    init_db()


def test_list_clients_endpoint():
    """Test GET /api/clients returns all registered clients."""
    res = client.get("/api/clients")
    assert res.status_code == 200
    data = res.json()
    assert isinstance(data, list)
    assert len(data) >= 1
    client_ids = [c["id"] for c in data]
    assert "anr_group" in client_ids


def test_create_and_get_client_endpoint():
    """Test POST /api/clients creates a new client and GET retrieves it."""
    unique_suffix = int(time.time() * 1000)
    org_name = f"Kwan Corp {unique_suffix}"
    payload = {
        "name": org_name,
        "industry": "Real Estate Investment",
        "icon": "🏗️",
        "status": "dev",
        "source_type": "email",
        "source_email": f"invoices_{unique_suffix}@kwanre.com",
    }
    create_res = client.post("/api/clients", json=payload)
    assert create_res.status_code == 200
    created = create_res.json()
    assert created["name"] == org_name
    assert created["source_type"] == "email"

    # Get by ID
    get_res = client.get(f"/api/clients/{created['id']}")
    assert get_res.status_code == 200
    assert get_res.json()["name"] == org_name


def test_trigger_client_strategy_endpoint():
    """Test POST /api/clients/{client_id}/run triggers client strategy."""
    res = client.post("/api/clients/anr_group/run", json={"month": "August", "year": 2026})
    assert res.status_code == 200
    data = res.json()
    assert data["client_id"] == "anr_group"
    assert data["status"] == "COMPLETED"


def test_audit_logs_endpoint():
    """Test GET /api/audit returns historical audit trail."""
    res = client.get("/api/audit?limit=20")
    assert res.status_code == 200
    data = res.json()
    assert isinstance(data, list)
    assert len(data) >= 1


def test_list_clients_with_org_filters():
    """Verify that scoped client queries do not fail with boolean bitwise errors."""
    # Test specific org filter
    res_org = client.get("/api/clients?organization_id=anr_group")
    assert res_org.status_code == 200
    data_org = res_org.json()
    assert isinstance(data_org, list)

    # Test anr_group_direct filter
    res_direct = client.get("/api/clients?organization_id=anr_group_direct")
    assert res_direct.status_code == 200
    data_direct = res_direct.json()
    assert isinstance(data_direct, list)

    # Test s4_advisory firm root filter
    res_firm = client.get("/api/clients?organization_id=s4_advisory")
    assert res_firm.status_code == 200
    data_firm = res_firm.json()
    assert isinstance(data_firm, list)

