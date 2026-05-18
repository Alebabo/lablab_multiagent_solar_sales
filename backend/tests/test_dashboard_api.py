from fastapi.testclient import TestClient

from app import main
from app.services import agent1_workflow
from app.models import (
    Agent1DeliveryStatus,
    BusinessLeadSource,
    Decision,
    FinderLead,
    FinderRunResponse,
    FinderSolarSummary,
    GeocodeDataSource,
    LeadType,
    NextAction,
    ProjectDecision,
    ResourceLevel,
    RoofImageSource,
    SolarDataSource,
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


def test_agent1_offer_workflow_creates_offer_handoff_and_pdf(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(main, "ingested_leads_path", tmp_path / "ingested_leads.json")
    monkeypatch.setattr(main, "agent1_workflow_store", main.Agent1WorkflowStore(tmp_path / "agent1_workflows.json"))
    main._store_ingested_lead(
        main._finder_lead_from_values(
            lead_id="AGENT1-OFFER-TEST",
            lead_type=LeadType.B2C,
            business_name="Offer Test Lead",
            category="Residential solar",
            address="Testweg 1, Frankfurt",
            phone="+491631501562",
            website=None,
            qualification_reason="Residential solar; Speicher: Ja",
            sent_to_agent1=False,
            agent1_status=Agent1DeliveryStatus.SCHEDULED,
        )
    )

    async def fake_evaluate(request):
        return ProjectDecision(
            leadId=request.leadId,
            inputAddress=request.address,
            formattedAddress=request.address,
            latitude=50.1,
            longitude=8.6,
            placeId=None,
            geocodeSource=GeocodeDataSource.MOCK,
            solarSource=SolarDataSource.MOCK,
            fallbackWarning=None,
            roofImageUrl=None,
            roofImageSource=RoofImageSource.UNAVAILABLE,
            imageryDate=None,
            imageWarning=None,
            panelCount=30,
            panelCapacityWatts=400,
            estimatedKwPeak=12.0,
            yearlyEnergyKwh=11000,
            roofOrientationScore=0.7,
            roofPitchScore=0.7,
            annualSavingsEstimate=2400,
            paybackYears=9.5,
            estimatedPriceMin=22000,
            estimatedPriceMax=28000,
            leadFitScore=0.8,
            profitabilityScore=0.8,
            ghostingRiskScore=0.3,
            decision=Decision.PURSUE,
            resourceLevel=ResourceLevel.MEDIUM_TOUCH,
            nextAction=NextAction.GENERATE_OFFER_AND_SCHEDULE_CONSULTATION,
            assignedRep="Sales Rep 1",
            reasoning="Good test fit",
        )

    monkeypatch.setattr(main.evaluation_service, "evaluate", fake_evaluate)
    client = TestClient(main.app)

    run = client.post("/api/workflows/AGENT1-OFFER-TEST/run", json={"startCall": False})
    offer = client.get("/api/leads/AGENT1-OFFER-TEST/offer")
    handoff = client.get("/api/leads/AGENT1-OFFER-TEST/handoff")
    pdf = client.get("/api/leads/AGENT1-OFFER-TEST/offer.pdf")

    assert run.status_code == 200
    assert run.json()["status"] == "hub_offer_ready"
    assert offer.status_code == 200
    assert offer.json()["systemSizeKwp"] == 12.0
    assert handoff.status_code == 200
    assert handoff.json()["offer"]["leadId"] == "AGENT1-OFFER-TEST"
    assert pdf.status_code == 200
    assert pdf.content.startswith(b"%PDF")


def test_offer_pdf_prefers_roof_image_over_places_photo(monkeypatch) -> None:
    calls: list[tuple[object, dict[str, object]]] = []

    def fake_load_offer_image(image_url, solar):
        calls.append((image_url, solar))
        return {
            "width": 1,
            "height": 1,
            "colors": 3,
            "colorSpace": b"/DeviceRGB",
            "data": b"\x78\x9c\x63\x60\x60\x60\x00\x00\x00\x04\x00\x01",
            "filter": b"/FlateDecode",
            "decodeParms": b"/DecodeParms << /Predictor 15 /Colors 3 /BitsPerComponent 8 /Columns 1 >> ",
        }

    monkeypatch.setattr(agent1_workflow, "_load_offer_image", fake_load_offer_image)
    pdf = agent1_workflow.render_offer_pdf_bytes(
        {
            "lead": {
                "leadId": "IMG-TEST",
                "businessName": "Image Test",
                "address": "Roof Street 1",
                "googlePlacePhotoUrl": "/places/photo?name=places/demo/photos/facade",
                "roofImageUrl": "/agent2/roof-image/roof-real.png",
            },
            "solar": {
                "roofImageUrl": "/agent2/roof-image/solar-roof.png",
                "formattedAddress": "Roof Street 1",
                "latitude": 50.1,
                "longitude": 8.6,
            },
            "offer": {
                "offerId": "OFF-IMG",
                "packageName": "SolarPingu Home PV Package",
                "systemSizeKwp": 12.0,
                "yearlyEnergyKwh": 11000,
                "annualSavingsEstimate": 2400,
                "paybackYears": 9.5,
                "priceRange": {"min": 22000, "max": 28000, "currency": "EUR"},
                "solutions": ["Phone qualification and appointment coordination by Agent 1."],
                "assumptions": ["Estimated annual production: 11000 kWh."],
                "nextSteps": ["Validate roof and consumption data."],
            },
        }
    )

    assert calls[0][0] == "/agent2/roof-image/roof-real.png"
    assert b"/Im1 Do" in pdf
    assert b"SolarPingu Proposal" in pdf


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


def test_manual_twilio_call_respects_real_call_safety_flag(monkeypatch) -> None:
    monkeypatch.setattr(main.settings, "twilio_account_sid", "AC_TEST")
    monkeypatch.setattr(main.settings, "twilio_auth_token", "token")
    monkeypatch.setattr(main.settings, "twilio_from_number", "+16202872019")
    monkeypatch.setattr(main.settings, "twilio_public_base_url", "https://example.test")
    monkeypatch.setattr(main.settings, "twilio_allow_real_manual_calls", False)
    client = TestClient(main.app)

    response = client.post(
        "/twilio/outbound/default-call",
        json={
            "leadId": "MANUAL-SAFETY",
            "businessName": "Manual Safety",
            "source": "MOCK",
            "isManualLead": True,
            "toNumber": "+491631501562",
        },
    )

    assert response.status_code == 403
    assert response.json()["detail"] == "Real manual Twilio calls are disabled"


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


def test_telegram_formula_creates_visible_lead(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(main, "telegram_sessions_path", tmp_path / "telegram_sessions.json")
    monkeypatch.setattr(main, "ingested_leads_path", tmp_path / "ingested_leads.json")
    monkeypatch.setattr(main.settings, "telegram_bot_token", "test-token")
    sent: list[dict[str, object]] = []

    async def fake_telegram_api(method, payload, *, raise_for_missing_token=True):
        if method == "sendMessage":
            sent.append(payload)
        return {"ok": True}

    monkeypatch.setattr(main, "_telegram_api_request", fake_telegram_api)
    client = TestClient(main.app)

    response = client.post(
        "/webhooks/telegram",
        json={"message": {"chat": {"id": 12345}, "text": "/formula"}},
    )
    assert response.status_code == 200
    response = client.post(
        "/webhooks/telegram",
        json={"callback_query": {"id": "lang-1", "data": "lang_de", "message": {"chat": {"id": 12345}}}},
    )
    assert response.status_code == 200

    for text in [
        "Anna Telegram",
        "+491631501562",
        "Sonnenweg 12, Berlin",
        "B2C",
        "Ja",
        "Ja",
        "Telefon",
        "/finalize",
    ]:
        response = client.post(
            "/webhooks/telegram",
            json={"message": {"chat": {"id": 12345}, "text": text}},
        )
        assert response.status_code == 200

    dashboard = client.get("/dashboard/summary").json()
    lead = next(item for item in dashboard["leads"] if item["businessName"] == "Anna Telegram")
    assert lead["leadType"] == "B2C"
    assert lead["phone"] == "+491631501562"
    assert any("Lead ist im Solar Lead Hub" in str(item["text"]) for item in sent)


def test_telegram_start_detects_language_and_collects_extended_lead(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(main, "telegram_sessions_path", tmp_path / "telegram_sessions.json")
    monkeypatch.setattr(main, "ingested_leads_path", tmp_path / "ingested_leads.json")
    monkeypatch.setattr(main.settings, "telegram_bot_token", "test-token")
    sent: list[dict[str, object]] = []

    async def fake_telegram_api(method, payload, *, raise_for_missing_token=True):
        if method == "sendMessage":
            sent.append(payload)
        return {"ok": True}

    monkeypatch.setattr(main, "_telegram_api_request", fake_telegram_api)
    client = TestClient(main.app)

    response = client.post(
        "/webhooks/telegram",
        json={"message": {"chat": {"id": 22334}, "from": {"language_code": "en"}, "text": "/start"}},
    )
    assert response.status_code == 200
    response = client.post(
        "/webhooks/telegram",
        json={"callback_query": {"id": "lang-2", "data": "lang_en", "message": {"chat": {"id": 22334}}}},
    )
    assert response.status_code == 200

    for text in [
        "Alex Customer",
        "+491631501563",
        "Solar Street 12, Munich",
        "B2C",
        "yes",
        "yes",
        "phone",
        "/finalize",
    ]:
        response = client.post(
            "/webhooks/telegram",
            json={
                "message": {
                    "chat": {"id": 22334},
                    "from": {"language_code": "en"},
                    "text": text,
                }
            },
        )
        assert response.status_code == 200

    assert "Please choose the language first" in str(sent[0]["text"])
    dashboard = client.get("/dashboard/summary").json()
    lead = next(item for item in dashboard["leads"] if item["businessName"] == "Alex Customer")
    assert lead["leadType"] == "B2C"
    assert lead["category"] == "Residential solar"
    assert "Speicher: Ja" in lead["qualificationReason"]


def test_telegram_voice_answer_uses_speechmatics_transcript(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(main, "telegram_sessions_path", tmp_path / "telegram_sessions.json")
    monkeypatch.setattr(main, "ingested_leads_path", tmp_path / "ingested_leads.json")
    monkeypatch.setattr(main.settings, "telegram_bot_token", "test-token")
    monkeypatch.setattr(main.settings, "speechmatics_api_key", "speechmatics-test-key")
    sent: list[str] = []

    async def fake_telegram_api(method, payload, *, raise_for_missing_token=True):
        if method == "sendMessage":
            sent.append(str(payload["text"]))
        return {"ok": True}

    async def fake_transcribe_voice(file_id, lang):
        assert file_id == "voice-file-id"
        assert lang == "de"
        return "Anna Voice"

    monkeypatch.setattr(main, "_telegram_api_request", fake_telegram_api)
    monkeypatch.setattr(main, "_telegram_transcribe_voice", fake_transcribe_voice)
    client = TestClient(main.app)

    start = client.post(
        "/webhooks/telegram",
        json={"message": {"chat": {"id": 44556}, "from": {"language_code": "de"}, "text": "/start"}},
    )
    language = client.post(
        "/webhooks/telegram",
        json={"callback_query": {"id": "lang-3", "data": "lang_de", "message": {"chat": {"id": 44556}}}},
    )
    voice = client.post(
        "/webhooks/telegram",
        json={"message": {"chat": {"id": 44556}, "from": {"language_code": "de"}, "voice": {"file_id": "voice-file-id"}}},
    )

    assert start.status_code == 200
    assert language.status_code == 200
    assert voice.status_code == 200
    assert voice.json()["status"] == "intake_name_saved"
    assert any("Verstanden: Anna Voice" in text for text in sent)
    session = main._telegram_session("44556")
    assert session["data"]["name"] == "Anna Voice"
    assert session["currentStep"] == "phone"


def test_telegram_voice_without_speechmatics_key_is_safe(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(main, "telegram_sessions_path", tmp_path / "telegram_sessions.json")
    monkeypatch.setattr(main.settings, "telegram_bot_token", "test-token")
    monkeypatch.setattr(main.settings, "speechmatics_api_key", None)
    sent: list[str] = []

    async def fake_telegram_api(method, payload, *, raise_for_missing_token=True):
        if method == "sendMessage":
            sent.append(str(payload["text"]))
        return {"ok": True}

    monkeypatch.setattr(main, "_telegram_api_request", fake_telegram_api)
    client = TestClient(main.app)

    response = client.post(
        "/webhooks/telegram",
        json={"message": {"chat": {"id": 66778}, "from": {"language_code": "en"}, "voice": {"file_id": "voice-file-id"}}},
    )

    assert response.status_code == 200
    assert response.json()["status"] == "voice_not_configured"
    assert any("SPEECHMATICS_API_KEY is not configured" in text for text in sent)


def test_telegram_binary_questions_have_clickable_answers(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(main, "telegram_sessions_path", tmp_path / "telegram_sessions.json")
    monkeypatch.setattr(main.settings, "telegram_bot_token", "test-token")
    sent: list[dict[str, object]] = []

    async def fake_telegram_api(method, payload, *, raise_for_missing_token=True):
        if method == "sendMessage":
            sent.append(payload)
        return {"ok": True}

    monkeypatch.setattr(main, "_telegram_api_request", fake_telegram_api)
    client = TestClient(main.app)

    response = client.post(
        "/webhooks/telegram",
        json={"message": {"chat": {"id": 77889}, "from": {"language_code": "de"}, "text": "/new"}},
    )
    assert response.status_code == 200
    assert sent[-1]["reply_markup"]["inline_keyboard"][0][0]["callback_data"] == "lang_de"
    response = client.post(
        "/webhooks/telegram",
        json={"callback_query": {"id": "lang-4", "data": "lang_de", "message": {"chat": {"id": 77889}}}},
    )
    assert response.status_code == 200
    assert "reply_markup" not in sent[-1]

    for text in [
        "Binary Tester",
        "+491631501564",
        "Teststrasse 1, Berlin",
    ]:
        response = client.post(
            "/webhooks/telegram",
            json={"message": {"chat": {"id": 77889}, "from": {"language_code": "de"}, "text": text}},
        )
        assert response.status_code == 200

    lead_type_prompt = sent[-1]
    assert lead_type_prompt["reply_markup"]["inline_keyboard"][0] == [
        {"text": "Privater Haushalt", "callback_data": "answer:leadType:B2C"},
        {"text": "Unternehmen", "callback_data": "answer:leadType:B2B"},
    ]

    callback = client.post(
        "/webhooks/telegram",
        json={
            "callback_query": {
                "id": "callback-1",
                "data": "answer:leadType:B2B",
                "message": {"chat": {"id": 77889}},
            }
        },
    )

    assert callback.status_code == 200
    assert callback.json()["status"] == "intake_leadType_saved"
    session = main._telegram_session("77889")
    assert session["data"]["leadType"] == "B2B"
    assert session["currentStep"] == "ownership"


def test_telegram_language_menu_supports_four_languages(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(main, "telegram_sessions_path", tmp_path / "telegram_sessions.json")
    monkeypatch.setattr(main.settings, "telegram_bot_token", "test-token")
    sent: list[dict[str, object]] = []

    async def fake_telegram_api(method, payload, *, raise_for_missing_token=True):
        if method == "sendMessage":
            sent.append(payload)
        return {"ok": True}

    monkeypatch.setattr(main, "_telegram_api_request", fake_telegram_api)
    client = TestClient(main.app)

    start = client.post(
        "/webhooks/telegram",
        json={"message": {"chat": {"id": 88990}, "from": {"language_code": "es"}, "text": "/start"}},
    )
    spanish = client.post(
        "/webhooks/telegram",
        json={"callback_query": {"id": "lang-es", "data": "lang_es", "message": {"chat": {"id": 88990}}}},
    )

    assert start.status_code == 200
    assert spanish.status_code == 200
    assert sent[0]["reply_markup"]["inline_keyboard"] == [
        [
            {"text": "Deutsch", "callback_data": "lang_de"},
            {"text": "Italiano", "callback_data": "lang_it"},
        ],
        [
            {"text": "English", "callback_data": "lang_en"},
            {"text": "Español", "callback_data": "lang_es"},
        ],
    ]
    assert "Idioma configurado" in str(sent[-1]["text"])
    assert main._telegram_session("88990")["lang"] == "es"


def test_telegram_messenger_replies_for_existing_lead(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(main, "telegram_sessions_path", tmp_path / "telegram_sessions.json")
    monkeypatch.setattr(main, "ingested_leads_path", tmp_path / "ingested_leads.json")
    monkeypatch.setattr(main.settings, "telegram_bot_token", "test-token")
    sent: list[str] = []

    async def fake_telegram_api(method, payload, *, raise_for_missing_token=True):
        if method == "sendMessage":
            sent.append(str(payload["text"]))
        return {"ok": True}

    monkeypatch.setattr(main, "_telegram_api_request", fake_telegram_api)
    main._store_ingested_lead(
        main._finder_lead_from_values(
            lead_id="TG-EXISTING",
            lead_type=LeadType.B2C,
            business_name="Telegram Existing",
            category="Residential solar",
            address="Sonnenweg 12, Berlin",
            phone="+491631501562",
            website=None,
            qualification_reason="Telegram test lead",
            sent_to_agent1=False,
            agent1_status=Agent1DeliveryStatus.SCHEDULED,
        )
    )
    client = TestClient(main.app)

    start = client.post(
        "/webhooks/telegram",
        json={"message": {"chat": {"id": 67890}, "text": "/start TG-EXISTING"}},
    )
    reply = client.post(
        "/webhooks/telegram",
        json={"message": {"chat": {"id": 67890}, "text": "Was kostet das?"}},
    )

    assert start.status_code == 200
    assert reply.status_code == 200
    assert reply.json()["status"] == "messenger_replied"
    assert any("Wirtschaftlichkeit" in text or "kWp" in text for text in sent)


def test_telegram_control_splits_multi_todo_command() -> None:
    todos = main._telegram_split_control_todos(
        "Bereite Leads fuer naechste Woche vor und qualifiziere danach die Leads aus Frankfurt"
    )

    assert todos == [
        "Bereite Leads fuer naechste Woche vor",
        "qualifiziere die Leads aus Frankfurt",
    ]
    assert main._telegram_extract_city_from_todo(todos[1]) == "Frankfurt"


def test_telegram_control_detects_named_and_due_lead_actions() -> None:
    assert main._telegram_parse_lead_action("starte den Lead Alessandro") == {
        "type": "start_named",
        "scope": "one",
        "name": "Alessandro",
        "intent": "agent1_offer",
        "callMode": "cold",
    }
    assert main._telegram_parse_lead_action("rufe den lead von gestern an") == {
        "type": "start_recent",
        "scope": "one",
        "when": "yesterday",
        "intent": "call",
        "callMode": "cold",
    }
    assert main._telegram_parse_lead_action("starte alle Leads die morgen faellig sind") == {
        "type": "start_due",
        "scope": "all",
        "due": "tomorrow",
        "intent": "agent1_offer",
        "callMode": "cold",
    }
    assert main._telegram_parse_lead_action("cold calle Alex") == {
        "type": "start_named",
        "scope": "one",
        "name": "Alex",
        "intent": "call",
        "callMode": "cold",
    }


def test_telegram_control_deletes_temporary_thoughts_before_final(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(main, "telegram_sessions_path", tmp_path / "telegram_sessions.json")
    monkeypatch.setattr(main.settings, "telegram_bot_token", "test-token")
    sent_texts: list[str] = []
    edited_texts: list[str] = []
    deleted_ids: list[int] = []
    next_message_id = 100

    async def fake_telegram_api(method, payload, *, raise_for_missing_token=True):
        nonlocal next_message_id
        if method == "sendMessage":
            next_message_id += 1
            sent_texts.append(str(payload["text"]))
            return {"ok": True, "result": {"message_id": next_message_id}}
        if method == "editMessageText":
            edited_texts.append(str(payload["text"]))
            return {"ok": True}
        if method == "deleteMessage":
            deleted_ids.append(int(payload["message_id"]))
            return {"ok": True}
        return {"ok": True}

    async def fake_execute_todo(todo, lang, progress, thoughts):
        return {"status": "ok", "summary": f"done {todo}"}

    monkeypatch.setattr(main, "_telegram_api_request", fake_telegram_api)
    monkeypatch.setattr(main, "_telegram_execute_control_todo", fake_execute_todo)
    client = TestClient(main.app)

    response = client.post(
        "/webhooks/telegram",
        json={
            "message": {
                "chat": {"id": 99123},
                "from": {"language_code": "de"},
                "text": "Bereite Leads fuer naechste Woche vor und qualifiziere danach die Leads aus Frankfurt",
            }
        },
    )

    assert response.status_code == 200
    assert response.json()["todos"] == [
        "Bereite Leads fuer naechste Woche vor",
        "qualifiziere die Leads aus Frankfurt",
    ]
    assert deleted_ids
    assert "Todos:" in edited_texts[-1]
    assert "[x] 1. Bereite Leads fuer naechste Woche vor" in edited_texts[-1]
    assert "[x] 2. qualifiziere die Leads aus Frankfurt" in edited_texts[-1]
    assert "done qualifiziere die Leads aus Frankfurt" in edited_texts[-1]
