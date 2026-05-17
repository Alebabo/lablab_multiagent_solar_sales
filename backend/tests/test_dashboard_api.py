from fastapi.testclient import TestClient

from app import main


def test_dashboard_summary_lists_all_agents() -> None:
    client = TestClient(main.app)

    response = client.get("/dashboard/summary")

    assert response.status_code == 200
    payload = response.json()
    assert len(payload["agents"]) == 5
    assert {agent["id"] for agent in payload["agents"]} == {
        "orchestrator",
        "agent1",
        "agent2",
        "agent1_1",
        "finder",
    }
    assert payload["kpis"][0]["label"] == "Gefundene Leads"
    assert payload["kpis"][2] == {
        "label": "Scheduled Calls",
        "value": "0",
        "detail": "Agent 1 Termine",
    }
    assert payload["kpis"][3] == {
        "label": "Closing Rate",
        "value": "0%",
        "detail": "Agent 1 / Leads",
    }


def test_agent11_normalizes_flexible_website_lead() -> None:
    client = TestClient(main.app)

    response = client.post(
        "/agent1.1/normalize",
        json={
            "sourceUrl": "https://example.com/kontakt",
            "raw": {
                "full_name": "Anna Becker",
                "mail": "anna@example.com",
                "telefon": "+49 69 123456",
                "adresse": "Mainzer Landstraße 1, Frankfurt",
                "interesse": "PV mit Speicher",
                "extra_field": "keep me",
            },
        },
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["leadId"].startswith("WEB-")
    assert payload["name"] == "Anna Becker"
    assert payload["email"] == "anna@example.com"
    assert payload["phone"] == "+49 69 123456"
    assert payload["interest"] == "PV mit Speicher"
    assert payload["unmappedFields"] == {"extra_field": "keep me"}


def test_run_agent2_from_agent_endpoint() -> None:
    client = TestClient(main.app)

    response = client.post(
        "/agents/agent2/run",
        json={"address": "Am Schnittelberg 14, 65812 Bad Soden am Taunus, Germany"},
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["run"]["agentId"] == "agent2"
    assert payload["run"]["result"]["leadId"].startswith("ADDR-")
    assert payload["dashboard"]["recentRuns"][0]["agentId"] == "agent2"


def test_run_agent1_manual_lead_uses_local_demo_fallback() -> None:
    client = TestClient(main.app)

    response = client.post(
        "/agents/agent1/run",
        json={
            "city": "Frankfurt am Main",
            "address": "Mainzer Landstrasse 1, Frankfurt",
            "lead": {
                "leadId": "MANUAL-TEST",
                "businessName": "Autohaus Test",
                "phone": "+49 69 123456",
                "address": "Mainzer Landstrasse 1, Frankfurt",
                "channel": "call_video_email",
                "note": "Manual dashboard start",
            },
        },
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["run"]["agentId"] == "agent1"
    assert payload["run"]["status"] == "DONE"
    assert payload["run"]["result"]["status"] == "SCHEDULED"
    assert payload["run"]["result"]["sent"] is True


def test_orchestrator_workflow_runs_finder() -> None:
    client = TestClient(main.app)

    response = client.post(
        "/orchestrator/workflow",
        json={"city": "Frankfurt am Main"},
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["run"]["agentId"] == "orchestrator"
    assert payload["finder"]["city"] == "Frankfurt am Main"
    assert payload["dashboard"]["kpis"][0]["value"] == str(payload["finder"]["discoveredCount"])
    assert payload["dashboard"]["kpis"][3]["label"] == "Closing Rate"


def test_manager_plan_derives_tasks_without_featherless_key() -> None:
    client = TestClient(main.app)

    response = client.post(
        "/manager/plan",
        json={"command": "Wie viele Leads gibt es in Mainz?"},
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["city"] == "Mainz"
    assert payload["intent"] == "lead_count"
    assert payload["answerMode"] == "direct"
    assert payload["tasks"][0]["agentId"] == "orchestrator"
    assert any(task["agentId"] == "finder" for task in payload["tasks"])


def test_manager_plan_routes_call_next_lead_without_finder() -> None:
    client = TestClient(main.app)

    response = client.post(
        "/manager/plan",
        json={"command": "Rufe den nächsten Lead an"},
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["intent"] == "call_next_lead"
    assert payload["answerMode"] == "direct"
    assert not any(task["agentId"] == "finder" for task in payload["tasks"])
    assert any(task["action"] == "call_next_lead" for task in payload["tasks"])
