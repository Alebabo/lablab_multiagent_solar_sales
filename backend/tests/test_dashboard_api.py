from fastapi.testclient import TestClient

from app import main
from app.models import (
    Agent1DeliveryStatus,
    BusinessLeadSource,
    Decision,
    FinderLead,
    FinderRunResponse,
    FinderSolarSummary,
    LeadType,
    VisionAnalysis,
)


def test_dashboard_summary_lists_all_agents(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(main, "ingested_leads_path", tmp_path / "ingested_leads.json")
    previous_answered = set(main.answered_call_sids)
    main.answered_call_sids.clear()
    client = TestClient(main.app)

    try:
        response = client.get("/dashboard/summary")
    finally:
        main.answered_call_sids.clear()
        main.answered_call_sids.update(previous_answered)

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
    assert payload["kpis"][0]["label"] == "Discovered Leads"
    assert payload["kpis"][2] == {
        "label": "Scheduled Calls",
        "value": "0",
        "detail": "Agent 1 appointments",
    }
    assert payload["kpis"][3] == {
        "label": "Closing Rate",
        "value": "0%",
        "detail": "Answered Calls / Leads",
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


def test_agent11_ingests_visible_b2c_lead(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(main, "ingested_leads_path", tmp_path / "ingested_leads.json")
    client = TestClient(main.app)

    response = client.post(
        "/agent1.1/normalize",
        json={
            "sourceUrl": "https://example.com/b2c",
            "raw": {
                "full_name": "B2C Test Lead",
                "mail": "b2c@example.com",
                "telefon": "+491631501562",
                "adresse": "Musterstrasse 12, Garching",
                "lead_type": "B2C",
                "interesse": "Private PV Anlage mit Speicher",
            },
        },
    )

    assert response.status_code == 200
    lead_id = response.json()["leadId"]
    dashboard = client.get("/dashboard/summary").json()
    lead = next(item for item in dashboard["leads"] if item["leadId"] == lead_id)
    assert lead["leadType"] == "B2C"
    assert lead["phone"] == "+491631501562"
    assert lead["qualified"] is True
    assert dashboard["kpis"][0]["value"] == str(len(dashboard["leads"]))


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


def test_orchestrator_workflow_runs_finder(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(main, "ingested_leads_path", tmp_path / "ingested_leads.json")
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


def test_unknown_lead_starts_with_language_question(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(main, "lead_preferences_path", tmp_path / "lead_preferences.json")
    main.twilio_call_sessions.clear()
    client = TestClient(main.app)

    response = client.post(
        "/twilio/voice/start?leadId=LANG-UNKNOWN&businessName=Test%20Lead",
        data={"CallSid": "CALL-LANG-UNKNOWN"},
    )

    assert response.status_code == 200
    assert "Before we continue, would you prefer English or German for this call?" in response.text
    assert 'language="en-US"' in response.text
    assert main.twilio_call_sessions["CALL-LANG-UNKNOWN"]["languagePromptPending"] is True


def test_german_answer_saves_language_and_switches_twiml(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(main, "lead_preferences_path", tmp_path / "lead_preferences.json")
    main.twilio_call_sessions.clear()
    client = TestClient(main.app)
    client.post(
        "/twilio/voice/start?leadId=LANG-DE&businessName=Autohaus%20Test",
        data={"CallSid": "CALL-LANG-DE"},
    )

    response = client.post(
        "/twilio/voice/gather",
        data={"CallSid": "CALL-LANG-DE", "SpeechResult": "Deutsch bitte", "Confidence": "0.9"},
    )

    assert response.status_code == 200
    assert 'language="de-DE"' in response.text
    assert "hier ist Alex von SolarPingu" in response.text
    assert main._lead_preferred_language("LANG-DE") == "de"


def test_english_answer_saves_language_and_later_calls_skip_question(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(main, "lead_preferences_path", tmp_path / "lead_preferences.json")
    main.twilio_call_sessions.clear()
    client = TestClient(main.app)
    client.post(
        "/twilio/voice/start?leadId=LANG-EN&businessName=Test%20Lead",
        data={"CallSid": "CALL-LANG-EN-1"},
    )
    client.post(
        "/twilio/voice/gather",
        data={"CallSid": "CALL-LANG-EN-1", "SpeechResult": "English please", "Confidence": "0.9"},
    )

    response = client.post(
        "/twilio/voice/start?leadId=LANG-EN&businessName=Test%20Lead",
        data={"CallSid": "CALL-LANG-EN-2"},
    )

    assert response.status_code == 200
    assert main._lead_preferred_language("LANG-EN") == "en"
    assert "Before we continue" not in response.text
    assert "this is Alex from SolarPingu" in response.text
    assert main.twilio_call_sessions["CALL-LANG-EN-2"]["languagePromptPending"] is False


def test_cold_lead_not_interested_collects_reason_and_rebuttal() -> None:
    main.twilio_call_sessions.clear()
    client = TestClient(main.app)
    client.post(
        "/twilio/voice/start?leadId=COLD-OBJECTION&businessName=Cold%20Lead&callMode=cold&preferredLanguage=en",
        data={"CallSid": "CALL-COLD-OBJECTION"},
    )

    reason_response = client.post(
        "/twilio/voice/gather",
        data={"CallSid": "CALL-COLD-OBJECTION", "SpeechResult": "No thanks, not interested", "Confidence": "0.9"},
    )

    assert reason_response.status_code == 200
    assert "may I ask the main reason" in reason_response.text
    assert "<Hangup/>" in reason_response.text
    assert main.twilio_call_sessions["CALL-COLD-OBJECTION"]["status"] == "objection_reason_requested"

    rebuttal_response = client.post(
        "/twilio/voice/gather",
        data={"CallSid": "CALL-COLD-OBJECTION", "SpeechResult": "It is too expensive", "Confidence": "0.9"},
    )

    assert rebuttal_response.status_code == 200
    assert "Cost is usually the first question" in rebuttal_response.text
    assert main.twilio_call_sessions["CALL-COLD-OBJECTION"]["objectionReason"] == "cost"
    assert main.twilio_call_sessions["CALL-COLD-OBJECTION"]["status"] == "objection_rebuttal_given"

    email_response = client.post(
        "/twilio/voice/gather",
        data={"CallSid": "CALL-COLD-OBJECTION", "SpeechResult": "Okay send it by email", "Confidence": "0.9"},
    )

    assert email_response.status_code == 200
    assert "What email address should we send" in email_response.text


def test_dashboard_lead_payload_includes_saved_preference(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(main, "lead_preferences_path", tmp_path / "lead_preferences.json")
    monkeypatch.setattr(main, "ingested_leads_path", tmp_path / "ingested_leads.json")
    main._save_lead_preferred_language("LANG-DASH", "de")
    previous_finder = main.orchestrator_service._last_finder
    main.orchestrator_service._last_finder = FinderRunResponse(
        runId="FINDER-LANG-DASH",
        city="Frankfurt am Main",
        discoveredCount=1,
        qualifiedCount=1,
        sentToAgent1Count=0,
        leads=[
            FinderLead(
                leadId="LANG-DASH",
                source=BusinessLeadSource.MOCK,
                leadType=LeadType.B2B,
                businessName="Language Lead",
                category="Commercial",
                address="Main Street 1, Frankfurt",
                solar=FinderSolarSummary(
                    estimatedKwPeak=10,
                    yearlyEnergyKwh=9000,
                    panelCount=24,
                    profitabilityScore=0.8,
                    decision=Decision.PURSUE,
                ),
                vision=VisionAnalysis(
                    visualSolarPotentialScore=0.8,
                    roofType="flat",
                    blockers=[],
                    confidence=0.8,
                ),
                qualified=True,
                qualificationReason="Test lead",
                sentToAgent1=False,
                agent1Status=Agent1DeliveryStatus.SCHEDULED,
            )
        ],
    )
    try:
        client = TestClient(main.app)
        response = client.get("/dashboard/summary")
    finally:
        main.orchestrator_service._last_finder = previous_finder

    assert response.status_code == 200
    assert response.json()["leads"][0]["preferredLanguage"] == "de"
