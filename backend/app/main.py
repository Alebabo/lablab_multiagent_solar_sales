import asyncio
import base64
import json
import smtplib
from datetime import datetime, timezone
from email.message import EmailMessage
from pathlib import Path
from urllib.parse import quote

import httpx
import websockets
from fastapi import FastAPI, HTTPException, Query, Request, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import PlainTextResponse, RedirectResponse, Response, StreamingResponse
from pydantic import ValidationError

from app.config import get_settings
from app.models import (
    AddressEvaluationRequest,
    Agent1DeliveryStatus,
    AgentRunRequest,
    AgentRunResponse,
    BusinessLeadSource,
    BusinessSearchRequest,
    CallAgentLeadInput,
    CallAgentSimulationResponse,
    DashboardSummary,
    Decision,
    FinderLead,
    FinderRunResponse,
    FinderSolarSummary,
    HealthResponse,
    LeadType,
    ManagerCommandPlan,
    ManagerCommandRequest,
    NormalizedWebsiteLead,
    PreferredLanguage,
    ProjectDecision,
    VisionAnalysis,
    WebsiteLeadNormalizeRequest,
    WorkflowRequest,
    WorkflowResponse,
    model_to_jsonable,
)
from app.services.agent1 import Agent1WebhookService
from app.services.decision import DecisionService
from app.services.evaluation import EvaluationService
from app.services.finder import BusinessFinderService
from app.services.geocoding import GeocodingService
from app.services.lead_normalizer import WebsiteLeadNormalizer
from app.services.manager import ManagerPlannerService
from app.services.orchestrator import OrchestratorService
from app.services.places import PlacesService
from app.services.solar import SolarService
from app.services.vision import FeatherlessVisionService

settings = get_settings()
app = FastAPI(
    title=settings.app_name,
    version=settings.app_version,
    description="PinguSolarAI backend for orchestrated solar lead agents.",
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

geocoding_service = GeocodingService(settings)
solar_service = SolarService(settings)
decision_service = DecisionService(settings)
evaluation_service = EvaluationService(
    settings=settings,
    geocoding_service=geocoding_service,
    solar_service=solar_service,
    decision_service=decision_service,
)
places_service = PlacesService(settings)
vision_service = FeatherlessVisionService(settings)
agent1_service = Agent1WebhookService(settings)
lead_normalizer = WebsiteLeadNormalizer()
manager_planner_service = ManagerPlannerService(settings)
business_finder_service = BusinessFinderService(
    settings=settings,
    places_service=places_service,
    evaluation_service=evaluation_service,
    solar_service=solar_service,
    vision_service=vision_service,
    agent1_service=agent1_service,
)
orchestrator_service = OrchestratorService(
    settings=settings,
    evaluation_service=evaluation_service,
    finder_service=business_finder_service,
    agent1_service=agent1_service,
    lead_normalizer=lead_normalizer,
)
twilio_call_sessions: dict[str, dict[str, object]] = {}
call_transcripts: list[dict[str, object]] = []
call_metrics_path = Path(__file__).resolve().parents[1] / "runtime" / "call_metrics.json"
call_recordings_path = Path(__file__).resolve().parents[1] / "runtime" / "call_recordings.json"
lead_preferences_path = Path(__file__).resolve().parents[1] / "runtime" / "lead_preferences.json"
ingested_leads_path = Path(__file__).resolve().parents[1] / "runtime" / "ingested_leads.json"
answered_call_sids: set[str] = set()


def _load_call_metrics() -> None:
    try:
        payload = json.loads(call_metrics_path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return
    except Exception as exc:
        print(f"Could not load call metrics: {exc}")
        return
    answered = payload.get("answeredCallSids", [])
    if isinstance(answered, list):
        answered_call_sids.update(str(call_sid) for call_sid in answered if call_sid)


def _save_call_metrics() -> None:
    try:
        call_metrics_path.parent.mkdir(parents=True, exist_ok=True)
        call_metrics_path.write_text(
            json.dumps(
                {
                    "answeredCallSids": sorted(answered_call_sids),
                    "answeredCallCount": len(answered_call_sids),
                    "updatedAt": datetime.now(timezone.utc).isoformat(),
                },
                indent=2,
            ),
            encoding="utf-8",
        )
    except Exception as exc:
        print(f"Could not save call metrics: {exc}")


_load_call_metrics()


@app.get("/", include_in_schema=False)
async def root() -> RedirectResponse:
    return RedirectResponse(url="/docs")


@app.get("/favicon.ico", include_in_schema=False)
async def favicon() -> Response:
    return Response(status_code=204)


@app.get("/health", response_model=HealthResponse)
async def health() -> HealthResponse:
    return HealthResponse(
        status="ok",
        service=settings.app_name,
        version=settings.app_version,
        mockGeocodingEnabled=settings.use_mock_geocoding,
        mockSolarEnabled=settings.use_mock_solar,
        mockPlacesEnabled=settings.use_mock_places,
        geminiConfigured=bool(settings.gemini_api_key),
        featherlessConfigured=bool(settings.featherless_api_key),
        agent1WebhookConfigured=bool(settings.agent1_webhook_url),
    )


@app.get("/dashboard/summary", response_model=DashboardSummary)
async def dashboard_summary() -> DashboardSummary:
    dashboard = _dashboard_with_ingested_leads(orchestrator_service.dashboard_summary())
    return _dashboard_with_call_kpis(_dashboard_with_lead_preferences(dashboard))


@app.post("/orchestrator/workflow", response_model=WorkflowResponse)
async def run_workflow(request: WorkflowRequest) -> WorkflowResponse:
    response = await orchestrator_service.run_workflow(request)
    response = _workflow_with_lead_preferences(response)
    dashboard = _dashboard_with_ingested_leads(response.dashboard)
    return response.model_copy(update={"dashboard": _dashboard_with_call_kpis(dashboard)})


@app.get("/orchestrator/workflow/stream", include_in_schema=False)
async def stream_workflow(city: str) -> StreamingResponse:
    try:
        request = WorkflowRequest(city=city)
    except ValidationError as exc:
        raise HTTPException(status_code=422, detail=exc.errors()) from exc
    return StreamingResponse(
        _workflow_event_stream(request),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@app.post("/manager/plan", response_model=ManagerCommandPlan)
async def plan_manager_command(request: ManagerCommandRequest) -> ManagerCommandPlan:
    return await manager_planner_service.plan(request)


@app.post("/call-agent/simulate", response_model=CallAgentSimulationResponse)
async def simulate_call_agent(request: CallAgentLeadInput) -> CallAgentSimulationResponse:
    return _build_call_agent_simulation(request)


@app.get("/call-agent/transcripts")
async def get_call_agent_transcripts(
    leadId: str | None = Query(default=None),
    callSid: str | None = Query(default=None),
) -> dict[str, object]:
    items = call_transcripts
    if leadId:
        items = [item for item in items if item.get("leadId") == leadId]
    if callSid:
        items = [item for item in items if item.get("callSid") == callSid]
    return {"items": items[-80:]}


@app.get("/call-agent/recordings")
async def get_call_agent_recordings(
    leadId: str | None = Query(default=None),
    callSid: str | None = Query(default=None),
) -> dict[str, object]:
    items = _load_call_recordings()
    if leadId:
        items = [item for item in items if item.get("leadId") == leadId]
    if callSid:
        items = [item for item in items if item.get("callSid") == callSid]
    return {
        "items": [
            {
                **item,
                "audioUrl": f"/call-agent/recordings/{item.get('recordingSid')}/audio"
                if item.get("recordingStatus") == "completed" and item.get("recordingSid")
                else None,
            }
            for item in items[-20:]
        ]
    }


@app.get("/call-agent/recordings/{recording_sid}/audio")
async def get_call_agent_recording_audio(recording_sid: str) -> Response:
    recording = _find_call_recording(recording_sid)
    if not recording:
        raise HTTPException(status_code=404, detail="Recording not found")
    recording_url = str(recording.get("recordingUrl") or "")
    if not recording_url:
        raise HTTPException(status_code=404, detail="Recording URL missing")
    download_url = recording_url if recording_url.endswith(".mp3") else f"{recording_url}.mp3"
    async with httpx.AsyncClient(timeout=httpx.Timeout(30.0)) as client:
        response = await client.get(
            download_url,
            auth=(settings.twilio_account_sid or "", settings.twilio_auth_token or ""),
        )
    if response.status_code >= 400:
        raise HTTPException(status_code=502, detail="Could not fetch Twilio recording")
    return Response(
        content=response.content,
        media_type="audio/mpeg",
        headers={"Content-Disposition": f'inline; filename="{recording_sid}.mp3"'},
    )


@app.post("/agents/{agent_id}/run", response_model=AgentRunResponse)
async def run_agent(agent_id: str, request: AgentRunRequest) -> AgentRunResponse:
    try:
        if _normalize_agent_id_for_route(agent_id) == "agent1" and request.lead:
            _store_ingested_lead(_finder_lead_from_agent1_payload(request.lead))
        response = await orchestrator_service.run_agent(agent_id, request)
        dashboard = _dashboard_with_ingested_leads(response.dashboard)
        dashboard = _dashboard_with_call_kpis(_dashboard_with_lead_preferences(dashboard))
        return response.model_copy(update={"dashboard": dashboard})
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.post("/agent1.1/normalize")
async def normalize_website_lead(request: WebsiteLeadNormalizeRequest):
    normalized = lead_normalizer.normalize(request)
    _store_ingested_lead(_finder_lead_from_normalized_lead(normalized, request))
    return normalized


@app.post("/agent2/evaluate", response_model=ProjectDecision)
async def evaluate(request: AddressEvaluationRequest) -> ProjectDecision:
    return await evaluation_service.evaluate(request)


@app.post("/finder/run", response_model=FinderRunResponse)
async def run_finder(request: BusinessSearchRequest) -> FinderRunResponse:
    return _finder_run_with_lead_preferences(await business_finder_service.run(request))


@app.post("/twilio/voice/start", response_class=PlainTextResponse)
async def twilio_voice_start(request: Request) -> PlainTextResponse:
    form = await request.form()
    call_sid = str(form.get("CallSid", "unknown"))
    lead_id = request.query_params.get("leadId")
    business_name = request.query_params.get("businessName") or "your business"
    call_mode = _normalize_call_mode(request.query_params.get("callMode"))
    contact_name = request.query_params.get("contactName")
    contact_email = request.query_params.get("contactEmail")
    call_goal = request.query_params.get("callGoal")
    call_notes = request.query_params.get("callNotes")
    requested_language = _normalize_preferred_language(request.query_params.get("preferredLanguage"))
    preferred_language = requested_language or _lead_preferred_language(lead_id)
    if lead_id and requested_language:
        _save_lead_preferred_language(lead_id, requested_language)
    website = settings.voice_agent_website
    twilio_call_sessions[call_sid] = {
        "answers": [],
        "leadId": lead_id,
        "businessName": business_name,
        "callMode": call_mode,
        "contactName": contact_name,
        "contactEmail": contact_email,
        "callGoal": call_goal,
        "callNotes": call_notes,
        "website": website,
        "preferredLanguage": preferred_language,
        "languagePromptPending": preferred_language == "unknown",
        "transcripts": [],
    }
    opener = (
        _language_preference_prompt()
        if preferred_language == "unknown"
        else _call_opener(business_name, call_mode, contact_name, call_notes, preferred_language)
    )
    _store_call_transcript(
        call_sid=call_sid,
        source="agent_prompt",
        transcript=opener,
        speaker="agent",
    )
    return _twilio_gather_response(opener, preferred_language, start_stream=True)


@app.post("/twilio/voice/gather", response_class=PlainTextResponse)
async def twilio_voice_gather(request: Request) -> PlainTextResponse:
    form = await request.form()
    call_sid = str(form.get("CallSid", "unknown"))
    transcript = str(form.get("SpeechResult", "")).strip()
    confidence = str(form.get("Confidence", ""))
    print(f"Twilio speech result: call_sid={call_sid} confidence={confidence} transcript={transcript}")

    session = twilio_call_sessions.setdefault(call_sid, {"answers": []})
    if transcript:
        _store_call_transcript(
            call_sid=call_sid,
            source="twilio_gather",
            transcript=transcript,
            confidence=confidence or None,
            speaker="lead",
        )
    if session.get("languagePromptPending"):
        preferred_language = _detect_preferred_language(transcript)
        session["preferredLanguage"] = preferred_language
        session["languagePromptPending"] = False
        lead_id = session.get("leadId")
        if isinstance(lead_id, str) and lead_id:
            _save_lead_preferred_language(lead_id, preferred_language)
        prompt = _call_opener(
            str(session.get("businessName") or "your business"),
            str(session.get("callMode") or "cold"),
            _optional_str(session.get("contactName")),
            _optional_str(session.get("callNotes")),
            preferred_language,
        )
        session["lastTranscript"] = transcript
        session["lastPrompt"] = prompt
        _store_call_transcript(
            call_sid=call_sid,
            source="agent_prompt",
            transcript=prompt,
            speaker="agent",
        )
        return _twilio_gather_response(prompt, preferred_language)

    answers = session.setdefault("answers", [])
    if isinstance(answers, list) and transcript:
        answers.append(transcript)
        answer_count = len(answers)
    else:
        answer_count = 0

    prompt = _next_qualification_prompt(answer_count, transcript, session)
    if not transcript:
        prompt = _missed_response_prompt(str(session.get("preferredLanguage") or "en"))
    if prompt is None:
        prompt = _goodbye_prompt(str(session.get("preferredLanguage") or "en"))
        _store_call_transcript(
            call_sid=call_sid,
            source="agent_prompt",
            transcript=prompt,
            speaker="agent",
        )
        return _twilio_say_response(prompt, str(session.get("preferredLanguage") or "en"), hangup=True)

    session["status"] = _qualification_status(answer_count, transcript, session)
    if answer_count == 6 and session["status"] == "warm_lead_scheduled":
        session["warmLeadAppointment"] = transcript
    if answer_count == 2 and transcript:
        session["emailCandidate"] = transcript
    session["lastTranscript"] = transcript
    session["lastPrompt"] = prompt
    print(f"Cold call session update: call_sid={call_sid} status={session['status']} appointment={session.get('warmLeadAppointment')}")
    _store_call_transcript(
        call_sid=call_sid,
        source="agent_prompt",
        transcript=prompt,
        speaker="agent",
    )
    if _should_hangup_after_prompt(answer_count, transcript, str(session["status"])):
        return _twilio_say_response(prompt, str(session.get("preferredLanguage") or "en"), hangup=True)
    return _twilio_gather_response(prompt, str(session.get("preferredLanguage") or "en"))


@app.post("/twilio/voice/status")
async def twilio_voice_status(request: Request) -> dict[str, object]:
    form = await request.form()
    call_sid = str(form.get("CallSid", "unknown"))
    call_status = str(form.get("CallStatus", "unknown"))
    print(f"Twilio call status: call_sid={call_sid} status={call_status}")
    session = twilio_call_sessions.setdefault(call_sid, {"answers": [], "transcripts": []})
    session["callStatus"] = call_status
    if call_status in {"in-progress", "completed"}:
        was_new_answered_call = call_sid not in answered_call_sids
        answered_call_sids.add(call_sid)
        session["answered"] = True
        if was_new_answered_call:
            _save_call_metrics()
    if call_status in {"completed", "busy", "failed", "no-answer", "canceled"}:
        session = twilio_call_sessions.get(call_sid)
        if session:
            print(f"Cold call result: call_sid={call_sid} result={json.dumps(session, ensure_ascii=False)}")
    return {"ok": True}


@app.post("/twilio/voice/recording")
async def twilio_voice_recording(request: Request) -> dict[str, object]:
    form = await request.form()
    call_sid = str(form.get("CallSid", "unknown"))
    recording_sid = str(form.get("RecordingSid", "unknown"))
    recording_status = str(form.get("RecordingStatus", "unknown"))
    recording_url = str(form.get("RecordingUrl", ""))
    recording_duration = str(form.get("RecordingDuration", ""))
    session = twilio_call_sessions.setdefault(call_sid, {"answers": [], "transcripts": []})
    recording = {
        "callSid": call_sid,
        "recordingSid": recording_sid,
        "recordingStatus": recording_status,
        "recordingUrl": recording_url,
        "recordingDuration": recording_duration,
        "businessName": session.get("businessName"),
        "leadId": session.get("leadId"),
        "preferredLanguage": session.get("preferredLanguage") or _lead_preferred_language(_optional_str(session.get("leadId"))),
        "createdAt": datetime.now(timezone.utc).isoformat(),
        "emailStatus": "pending",
    }

    if recording_status == "completed" and recording_url:
        try:
            await _email_call_recording(recording)
            recording["emailStatus"] = "sent"
        except Exception as exc:
            recording["emailStatus"] = "failed"
            recording["emailError"] = str(exc)[:300]
            print(f"Call recording email failed: call_sid={call_sid} error={exc}")
    else:
        recording["emailStatus"] = "skipped"

    _store_call_recording(recording)
    return {"ok": True, "emailStatus": recording["emailStatus"]}


@app.websocket("/twilio/media")
async def twilio_media_stream(websocket: WebSocket) -> None:
    await websocket.accept()
    stream_sid: str | None = None
    call_sid: str | None = None
    speechmatics_ws = None
    speechmatics_reader: asyncio.Task[None] | None = None

    try:
        while True:
            raw_message = await websocket.receive_text()
            event = json.loads(raw_message)
            event_type = event.get("event")

            if event_type == "connected":
                print("Twilio media websocket connected")
                continue

            if event_type == "start":
                start = event.get("start", {})
                stream_sid = start.get("streamSid")
                call_sid = start.get("callSid") or start.get("customParameters", {}).get("callSid")
                print(f"Twilio media stream started: call_sid={call_sid} stream_sid={stream_sid}")
                session = twilio_call_sessions.get(str(call_sid or ""))
                preferred_language = str((session or {}).get("preferredLanguage") or "en")
                speechmatics_ws = await _open_speechmatics_ws(preferred_language)
                speechmatics_reader = asyncio.create_task(
                    _read_twilio_speechmatics_transcripts(str(call_sid or "unknown"), speechmatics_ws)
                )
                continue

            if event_type == "media":
                encoded_audio = event.get("media", {}).get("payload")
                if encoded_audio and speechmatics_ws:
                    pcm_audio = _decode_mulaw_to_pcm16(encoded_audio)
                    await speechmatics_ws.send(pcm_audio)
                continue

            if event_type == "stop":
                print(f"Twilio media stream stopped: call_sid={call_sid} stream_sid={stream_sid}")
                break

    except WebSocketDisconnect:
        print(f"Twilio media websocket disconnected: call_sid={call_sid} stream_sid={stream_sid}")
    except Exception as exc:
        print(f"Twilio media websocket failed: call_sid={call_sid} stream_sid={stream_sid} error={exc}")
    finally:
        if speechmatics_ws:
            try:
                await speechmatics_ws.send(json.dumps({"message": "EndOfStream", "last_seq_no": 0}))
                await speechmatics_ws.close()
            except Exception:
                pass
        if speechmatics_reader:
            speechmatics_reader.cancel()


@app.post("/twilio/outbound/default-call")
async def twilio_outbound_default_call(request: Request) -> dict[str, object]:
    if not settings.twilio_account_sid or not settings.twilio_auth_token:
        raise HTTPException(status_code=500, detail="Twilio credentials are not configured")
    if not settings.twilio_from_number:
        raise HTTPException(status_code=500, detail="TWILIO_FROM_NUMBER is not configured")
    if not settings.twilio_public_base_url:
        raise HTTPException(status_code=500, detail="TWILIO_PUBLIC_BASE_URL is not configured")

    request_payload = await _optional_json_body(request)
    lead_id = str(request_payload.get("leadId") or "")[:120] or None
    business_name = str(request_payload.get("businessName") or "your business")[:160]
    call_mode = _normalize_call_mode(request_payload.get("callMode"))
    contact_name = str(request_payload.get("contactName") or "")[:120] or None
    contact_email = str(request_payload.get("contactEmail") or "")[:180] or None
    call_goal = str(request_payload.get("callGoal") or "")[:300] or None
    call_notes = str(request_payload.get("callNotes") or "")[:500] or None
    requested_language = _normalize_preferred_language(request_payload.get("preferredLanguage"))
    preferred_language = requested_language or _lead_preferred_language(lead_id)
    if lead_id and requested_language:
        _save_lead_preferred_language(lead_id, requested_language)
    lead_source = str(request_payload.get("source") or "").upper()
    is_manual_lead = (
        request_payload.get("isManualLead") is True
        or lead_source == "MOCK"
        or bool(lead_id and lead_id.upper().startswith("MANUAL-"))
    )
    requested_to_number = _normalize_phone_number(request_payload.get("toNumber"))
    if is_manual_lead and requested_to_number:
        to_number = requested_to_number
        to_number_mode = "real_manual_number"
    elif is_manual_lead:
        raise HTTPException(status_code=422, detail="Manual leads require a target phone number")
    else:
        if not settings.twilio_to_number:
            raise HTTPException(status_code=500, detail="TWILIO_TO_NUMBER is not configured")
        to_number = settings.twilio_to_number
        to_number_mode = "default_test_number"
    website = settings.voice_agent_website

    url = f"https://api.twilio.com/2010-04-01/Accounts/{settings.twilio_account_sid}/Calls.json"
    voice_url = (
        f"{settings.twilio_public_base_url.rstrip()}/twilio/voice/start"
        f"?businessName={quote(business_name)}&website={quote(website)}"
        f"{f'&leadId={quote(lead_id)}' if lead_id else ''}"
        f"&callMode={quote(call_mode)}"
        f"{f'&contactName={quote(contact_name)}' if contact_name else ''}"
        f"{f'&contactEmail={quote(contact_email)}' if contact_email else ''}"
        f"{f'&callGoal={quote(call_goal)}' if call_goal else ''}"
        f"{f'&callNotes={quote(call_notes)}' if call_notes else ''}"
        f"{f'&preferredLanguage={quote(preferred_language)}' if preferred_language != 'unknown' else ''}"
    )
    status_url = f"{settings.twilio_public_base_url.rstrip()}/twilio/voice/status"
    recording_status_url = f"{settings.twilio_public_base_url.rstrip()}/twilio/voice/recording"
    twilio_data = {
        "To": to_number,
        "From": settings.twilio_from_number,
        "Url": voice_url,
        "Method": "POST",
        "StatusCallback": status_url,
        "StatusCallbackMethod": "POST",
    }
    if settings.twilio_record_calls:
        twilio_data.update(
            {
                "Record": "true",
                "RecordingStatusCallback": recording_status_url,
                "RecordingStatusCallbackMethod": "POST",
            }
        )
    async with httpx.AsyncClient(timeout=httpx.Timeout(settings.external_api_timeout_seconds)) as client:
        response = await client.post(
            url,
            auth=(settings.twilio_account_sid, settings.twilio_auth_token),
            data=twilio_data,
        )
    if response.status_code >= 400:
        raise HTTPException(status_code=502, detail=f"Twilio dial failed: {response.text[:500]}")
    data = response.json()
    call_sid = data.get("sid")
    if call_sid:
        twilio_call_sessions[str(call_sid)] = {
            "answers": [],
            "leadId": lead_id,
            "businessName": business_name,
            "callMode": call_mode,
            "contactName": contact_name,
            "contactEmail": contact_email,
            "callGoal": call_goal,
            "callNotes": call_notes,
            "preferredLanguage": preferred_language,
            "languagePromptPending": preferred_language == "unknown",
            "source": lead_source or None,
            "requestedToNumber": requested_to_number,
            "isManualLead": is_manual_lead,
            "toNumber": to_number,
            "toNumberMode": to_number_mode,
            "website": website,
            "transcripts": [],
            "status": data.get("status"),
        }
    return {
        "ok": True,
        "callSid": call_sid,
        "status": data.get("status"),
        "to": to_number,
        "from": settings.twilio_from_number,
        "callMode": call_mode,
        "preferredLanguage": preferred_language,
        "toNumberMode": to_number_mode,
        "realManualCallsEnabled": bool(is_manual_lead and requested_to_number) or settings.twilio_allow_real_manual_calls,
    }


async def _optional_json_body(request: Request) -> dict[str, object]:
    try:
        payload = await request.json()
    except Exception:
        return {}
    return payload if isinstance(payload, dict) else {}


def _normalize_call_mode(value: object) -> str:
    return "warm" if str(value or "").lower() == "warm" else "cold"


def _normalize_agent_id_for_route(agent_id: str) -> str:
    return agent_id.strip().lower().replace(".", "_").replace("-", "_")


def _dashboard_with_ingested_leads(summary: DashboardSummary) -> DashboardSummary:
    ingested = _load_ingested_leads()
    if not ingested:
        return summary
    seen: set[str] = set()
    merged: list[FinderLead] = []
    for lead in [*ingested, *summary.leads]:
        if lead.leadId in seen:
            continue
        seen.add(lead.leadId)
        merged.append(lead)
    return summary.model_copy(update={"leads": merged, "kpis": _kpis_for_leads(summary.kpis, merged)})


def _kpis_for_leads(kpis: list, leads: list[FinderLead]) -> list:
    discovered = len(leads)
    qualified = sum(1 for lead in leads if lead.qualified)
    scheduled = sum(1 for lead in leads if lead.sentToAgent1 or lead.agent1Status.value in {"SENT", "SCHEDULED"})
    qualification_rate = f"{round((qualified / discovered) * 100)}%" if discovered else "0%"
    closing_rate = f"{round((scheduled / discovered) * 100)}%" if discovered else "0%"
    return [
        kpi.model_copy(update={"value": str(discovered), "detail": "Finder + API inbox"})
        if kpi.label == "Discovered Leads"
        else kpi.model_copy(update={"value": str(qualified), "detail": qualification_rate})
        if kpi.label == "Qualified"
        else kpi.model_copy(update={"value": str(scheduled), "detail": "Agent 1 appointments"})
        if kpi.label == "Scheduled Calls"
        else kpi.model_copy(update={"value": closing_rate})
        if kpi.label == "Closing Rate" and kpi.detail != "Answered Calls / Leads"
        else kpi
        for kpi in kpis
    ]


def _store_ingested_lead(lead: FinderLead | None) -> None:
    if lead is None:
        return
    try:
        leads = [item for item in _load_ingested_leads() if item.leadId != lead.leadId]
        leads.insert(0, lead)
        ingested_leads_path.parent.mkdir(parents=True, exist_ok=True)
        ingested_leads_path.write_text(
            json.dumps(
                {"leads": [lead.model_dump(mode="json") for lead in leads[:100]]},
                indent=2,
            ),
            encoding="utf-8",
        )
    except Exception as exc:
        print(f"Could not save ingested lead: {exc}")


def _load_ingested_leads() -> list[FinderLead]:
    try:
        payload = json.loads(ingested_leads_path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return []
    except Exception as exc:
        print(f"Could not load ingested leads: {exc}")
        return []
    raw_leads = payload.get("leads", [])
    if not isinstance(raw_leads, list):
        return []
    leads: list[FinderLead] = []
    for item in raw_leads:
        if not isinstance(item, dict):
            continue
        try:
            leads.append(FinderLead(**item))
        except Exception as exc:
            print(f"Could not parse ingested lead: {exc}")
    return leads


def _finder_lead_from_normalized_lead(
    normalized: NormalizedWebsiteLead,
    request: WebsiteLeadNormalizeRequest,
) -> FinderLead:
    lead_type = _lead_type_from_raw(request.raw)
    interest = normalized.interest or normalized.message or "Residential solar request"
    return _finder_lead_from_values(
        lead_id=normalized.leadId,
        lead_type=lead_type,
        business_name=normalized.name or "Website Lead",
        category="Residential solar" if lead_type == LeadType.B2C else "Website lead",
        address=normalized.address or "Address pending",
        phone=normalized.phone,
        website=normalized.sourceUrl,
        qualification_reason=f"API inbox lead: {interest}",
        sent_to_agent1=False,
        agent1_status=Agent1DeliveryStatus.SCHEDULED,
    )


def _finder_lead_from_agent1_payload(payload: dict[str, object]) -> FinderLead | None:
    lead_id = str(payload.get("leadId") or "").strip()
    if not lead_id:
        return None
    lead_type = _lead_type_from_raw(payload)
    return _finder_lead_from_values(
        lead_id=lead_id,
        lead_type=lead_type,
        business_name=str(payload.get("businessName") or payload.get("name") or "API Lead")[:160],
        category="Residential solar" if lead_type == LeadType.B2C else "Manual/API lead",
        address=str(payload.get("address") or "Address pending")[:260],
        phone=_optional_str(payload.get("phone")),
        website=_optional_str(payload.get("website")),
        qualification_reason=str(payload.get("note") or "API lead handed to Agent 1")[:300],
        sent_to_agent1=True,
        agent1_status=Agent1DeliveryStatus.SCHEDULED,
    )


def _finder_lead_from_values(
    lead_id: str,
    lead_type: LeadType,
    business_name: str,
    category: str,
    address: str,
    phone: str | None,
    website: str | None,
    qualification_reason: str,
    sent_to_agent1: bool,
    agent1_status: Agent1DeliveryStatus,
) -> FinderLead:
    return FinderLead(
        leadId=lead_id[:120],
        source=BusinessLeadSource.MOCK,
        leadType=lead_type,
        preferredLanguage=PreferredLanguage.UNKNOWN,
        businessName=business_name[:160] or "API Lead",
        category=category[:120] or "API lead",
        address=address[:260] or "Address pending",
        phone=phone,
        website=website,
        solar=FinderSolarSummary(
            estimatedKwPeak=0,
            yearlyEnergyKwh=0,
            panelCount=0,
            profitabilityScore=0.5,
            decision=Decision.NURTURE,
        ),
        vision=VisionAnalysis(
            visualSolarPotentialScore=0.5,
            roofType="api_inbox",
            blockers=[],
            confidence=0.5,
            warning="Lead ingested through API; solar analysis not run yet",
        ),
        qualified=True,
        qualificationReason=qualification_reason[:300] or "API inbox lead",
        sentToAgent1=sent_to_agent1,
        agent1Status=agent1_status,
        agent1Warning=None,
    )


def _lead_type_from_raw(raw: dict[str, object]) -> LeadType:
    text = " ".join(str(value).lower() for value in raw.values() if value is not None)
    if any(token in text for token in ["b2c", "private", "privat", "homeowner", "residential", "haus", "einfamilien"]):
        return LeadType.B2C
    return LeadType.B2B


def _normalize_preferred_language(value: object) -> str | None:
    normalized = str(value or "").strip().lower()
    if normalized in {"en", "english", "en-us", "en-gb"}:
        return "en"
    if normalized in {"de", "german", "deutsch", "de-de"}:
        return "de"
    return None


def _lead_preferred_language(lead_id: str | None) -> str:
    if not lead_id:
        return "unknown"
    preferences = _load_lead_preferences()
    value = preferences.get(lead_id, {}).get("preferredLanguage")
    return _normalize_preferred_language(value) or "unknown"


def _load_lead_preferences() -> dict[str, dict[str, object]]:
    try:
        payload = json.loads(lead_preferences_path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except Exception as exc:
        print(f"Could not load lead preferences: {exc}")
        return {}
    preferences = payload.get("leads", payload)
    return preferences if isinstance(preferences, dict) else {}


def _save_lead_preferred_language(lead_id: str, preferred_language: str) -> None:
    normalized = _normalize_preferred_language(preferred_language)
    if not normalized:
        return
    try:
        preferences = _load_lead_preferences()
        current = preferences.get(lead_id, {})
        current = current if isinstance(current, dict) else {}
        preferences[lead_id] = {
            **current,
            "preferredLanguage": normalized,
            "updatedAt": datetime.now(timezone.utc).isoformat(),
        }
        lead_preferences_path.parent.mkdir(parents=True, exist_ok=True)
        lead_preferences_path.write_text(
            json.dumps({"leads": preferences}, indent=2),
            encoding="utf-8",
        )
    except Exception as exc:
        print(f"Could not save lead preference: {exc}")


def _dashboard_with_lead_preferences(summary: DashboardSummary) -> DashboardSummary:
    return summary.model_copy(update={"leads": _leads_with_preferences(summary.leads)})


def _finder_run_with_lead_preferences(response: FinderRunResponse) -> FinderRunResponse:
    return response.model_copy(update={"leads": _leads_with_preferences(response.leads)})


def _workflow_with_lead_preferences(response: WorkflowResponse) -> WorkflowResponse:
    finder = _finder_run_with_lead_preferences(response.finder)
    dashboard = _dashboard_with_lead_preferences(response.dashboard)
    return response.model_copy(update={"finder": finder, "dashboard": dashboard})


def _leads_with_preferences(leads):
    return [
        lead.model_copy(update={"preferredLanguage": PreferredLanguage(_lead_preferred_language(lead.leadId))})
        for lead in leads
    ]


def _dashboard_with_call_kpis(summary: DashboardSummary) -> DashboardSummary:
    answered = len(answered_call_sids)
    discovered = _kpi_int(summary, "Discovered Leads")
    denominator = max(discovered, answered)
    closing_rate = f"{round((answered / denominator) * 100)}%" if denominator else "0%"
    return summary.model_copy(
        update={
            "kpis": [
                kpi.model_copy(update={"value": closing_rate, "detail": "Answered Calls / Leads"})
                if kpi.label == "Closing Rate"
                else kpi
                for kpi in summary.kpis
            ]
        }
    )


def _kpi_int(summary: DashboardSummary, label: str) -> int:
    for kpi in summary.kpis:
        if kpi.label == label:
            try:
                return int(str(kpi.value).strip())
            except ValueError:
                return 0
    return 0


def _normalize_phone_number(value: object) -> str | None:
    raw = str(value or "").strip()
    if not raw:
        return None
    compact = "".join(character for character in raw if character.isdigit() or character == "+")
    if compact.startswith("+"):
        return compact
    if compact.startswith("00"):
        return f"+{compact[2:]}"
    if compact.startswith("0"):
        return f"+49{compact[1:]}"
    return f"+{compact}" if compact else None


def _call_opener(
    business_name: str,
    call_mode: str,
    contact_name: str | None = None,
    call_notes: str | None = None,
    preferred_language: str = "en",
) -> str:
    if preferred_language == "de":
        return _call_opener_de(business_name, call_mode, contact_name, call_notes)
    greeting = f"Hi {contact_name}, " if contact_name else "Hi, "
    recording_notice = "This call may be recorded for quality and follow up. " if settings.twilio_record_calls else ""
    note_line = _note_guidance_line(call_notes)
    if call_mode == "warm":
        return (
            f"{greeting}this is {settings.voice_agent_name} from {settings.voice_agent_company}. {recording_notice}"
            f"I am calling about {business_name}. {note_line}You showed interest in checking whether solar could lower your energy costs. "
            "I will keep it short. Should we send the quick estimate and next steps to your email?"
        )
    return (
        f"{greeting}this is {settings.voice_agent_name} from {settings.voice_agent_company}. {recording_notice}I will be very brief. "
        f"I am calling about {business_name}. {note_line}We help businesses check whether solar "
        "could lower their energy costs. Would you be open to looking at a quick estimate online?"
    )


def _call_opener_de(
    business_name: str,
    call_mode: str,
    contact_name: str | None = None,
    call_notes: str | None = None,
) -> str:
    greeting = f"Hallo {contact_name}, " if contact_name else "Hallo, "
    recording_notice = "Dieser Anruf kann fuer Qualitaet und Nachverfolgung aufgezeichnet werden. " if settings.twilio_record_calls else ""
    note_line = _note_guidance_line_de(call_notes)
    if call_mode == "warm":
        return (
            f"{greeting}hier ist {settings.voice_agent_name} von {settings.voice_agent_company}. {recording_notice}"
            f"Ich rufe wegen {business_name} an. {note_line}Sie hatten Interesse daran, ob Solar Ihre Energiekosten senken kann. "
            "Ich halte mich kurz. Sollen wir Ihnen die kurze Einschaetzung und die naechsten Schritte per E-Mail senden?"
        )
    return (
        f"{greeting}hier ist {settings.voice_agent_name} von {settings.voice_agent_company}. {recording_notice}Ich halte mich sehr kurz. "
        f"Ich rufe wegen {business_name} an. {note_line}Wir helfen Unternehmen zu pruefen, ob Solar "
        "die Energiekosten senken kann. Waeren Sie offen fuer eine kurze Einschaetzung online?"
    )


def _language_preference_prompt() -> str:
    return "Before we continue, would you prefer English or German for this call?"


def _note_guidance_line(call_notes: str | None) -> str:
    note = (call_notes or "").strip().lower()
    if not note:
        return ""
    if any(token in note for token in ["roof", "dach", "showroom", "halle", "warehouse", "lager"]):
        return "Your location looks like it may have useful roof space for solar. "
    if any(token in note for token in ["website", "site", "webseite", "online"]):
        return "I took a quick look at your online presence and thought this could be relevant. "
    if any(token in note for token in ["energy", "strom", "electric", "bill", "kosten"]):
        return "This may be relevant if energy costs are a meaningful line item for you. "
    if any(token in note for token in ["short", "kurz", "brief", "not long"]):
        return ""
    return "I thought this might be relevant for your business. "


def _note_guidance_line_de(call_notes: str | None) -> str:
    note = (call_notes or "").strip().lower()
    if not note:
        return ""
    if any(token in note for token in ["roof", "dach", "showroom", "halle", "warehouse", "lager"]):
        return "Ihr Standort sieht nach nutzbarer Dachflaeche fuer Solar aus. "
    if any(token in note for token in ["website", "site", "webseite", "online"]):
        return "Ich habe kurz auf Ihre Online-Praesenz geschaut und dachte, das koennte relevant sein. "
    if any(token in note for token in ["energy", "strom", "electric", "bill", "kosten"]):
        return "Das koennte relevant sein, wenn Energiekosten ein wichtiger Punkt fuer Sie sind. "
    if any(token in note for token in ["short", "kurz", "brief", "not long"]):
        return ""
    return "Ich dachte, das koennte fuer Ihr Unternehmen relevant sein. "


def _next_qualification_prompt(
    answer_count: int,
    transcript: str,
    session: dict[str, object] | None = None,
) -> str | None:
    preferred_language = str((session or {}).get("preferredLanguage") or "en")
    if preferred_language == "de":
        return _next_qualification_prompt_de(answer_count, transcript, session)
    normalized = transcript.lower()
    website = str((session or {}).get("website") or settings.voice_agent_website)
    call_mode = str((session or {}).get("callMode") or "cold")
    objection_stage = str((session or {}).get("objectionStage") or "")
    if objection_stage == "reason_requested":
        reason = _objection_reason(normalized)
        if session is not None:
            session["objectionReason"] = reason
            session["objectionStage"] = "rebuttal_given"
        return _cold_objection_rebuttal(reason)
    if objection_stage == "rebuttal_given":
        if _is_positive_response(normalized):
            if call_mode == "warm":
                return "Great. What email address should we use for the estimate and details?"
            return "Great. What email address should we send the short solar estimate to?"
        if session is not None:
            session["objectionStage"] = "closed"
        return "Understood. I will not push further. Thank you for explaining the reason, and have a good day."
    if _is_hard_opt_out(normalized):
        return "Understood. I will not call again. Thank you for your time, and have a good day."
    if answer_count == 1:
        if call_mode == "cold" and _is_not_interested(normalized):
            if session is not None:
                session["objectionStage"] = "reason_requested"
            return (
                "I understand. So I do not bother you again with the wrong thing, may I ask the main reason? "
                "Is it timing, cost, no roof space, already having solar, or simply not relevant?"
            )
        if any(token in normalized for token in ["bad time", "busy", "not now"]):
            return "Understood. I will close this out for now. Thank you for your time."
        if call_mode == "warm":
            return "Great. What email address should we use for the estimate and details?"
        return (
            "Great. What email address should we send the additional solar information to?"
        )
    if answer_count == 2:
        if call_mode == "warm":
            return (
                f"Perfect, I heard the email as: {transcript}. We will send the estimate and next steps to that email. "
                f"You can also visit {website}, and one of our agents will follow up with the details. "
                "Thank you for your time."
            )
        return (
            f"Perfect, I heard the email as: {transcript}. We will send more information to that email. "
            f"You can also visit {website} for the quick estimate, and one of our agents will follow up with the details. "
            "Thank you for your time."
        )
    return None


def _next_qualification_prompt_de(
    answer_count: int,
    transcript: str,
    session: dict[str, object] | None = None,
) -> str | None:
    normalized = transcript.lower()
    website = str((session or {}).get("website") or settings.voice_agent_website)
    call_mode = str((session or {}).get("callMode") or "cold")
    objection_stage = str((session or {}).get("objectionStage") or "")
    if objection_stage == "reason_requested":
        reason = _objection_reason(normalized)
        if session is not None:
            session["objectionReason"] = reason
            session["objectionStage"] = "rebuttal_given"
        return _cold_objection_rebuttal_de(reason)
    if objection_stage == "rebuttal_given":
        if _is_positive_response(normalized):
            if call_mode == "warm":
                return "Sehr gut. Welche E-Mail-Adresse sollen wir fuer die Einschaetzung und Details verwenden?"
            return "Sehr gut. An welche E-Mail-Adresse sollen wir die kurze Solar-Einschaetzung senden?"
        if session is not None:
            session["objectionStage"] = "closed"
        return "Verstanden. Ich druecke nicht weiter. Vielen Dank fuer die kurze Erklaerung und einen schoenen Tag."
    if _is_hard_opt_out(normalized):
        return "Verstanden. Ich werde nicht erneut anrufen. Vielen Dank fuer Ihre Zeit und einen schoenen Tag."
    if answer_count == 1:
        if call_mode == "cold" and _is_not_interested(normalized):
            if session is not None:
                session["objectionStage"] = "reason_requested"
            return (
                "Verstanden. Damit ich Sie nicht nochmal mit dem falschen Thema stoere: Darf ich kurz den Hauptgrund fragen? "
                "Ist es Timing, Kosten, kein passendes Dach, Sie haben schon Solar, oder ist es einfach nicht relevant?"
            )
        if any(token in normalized for token in ["schlechte zeit", "beschaeftigt", "keine zeit", "jetzt nicht"]):
            return "Verstanden. Dann schliesse ich das fuer den Moment. Vielen Dank fuer Ihre Zeit."
        if call_mode == "warm":
            return "Sehr gut. Welche E-Mail-Adresse sollen wir fuer die Einschaetzung und Details verwenden?"
        return "Sehr gut. An welche E-Mail-Adresse sollen wir die zusaetzlichen Solar-Informationen senden?"
    if answer_count == 2:
        if call_mode == "warm":
            return (
                f"Perfekt, ich habe die E-Mail so verstanden: {transcript}. Wir senden die Einschaetzung und naechsten Schritte dorthin. "
                f"Sie koennen auch {website} besuchen, und einer unserer Agents meldet sich mit den Details. "
                "Vielen Dank fuer Ihre Zeit."
            )
        return (
            f"Perfekt, ich habe die E-Mail so verstanden: {transcript}. Wir senden weitere Informationen dorthin. "
            f"Sie koennen auch {website} fuer die kurze Einschaetzung besuchen, und einer unserer Agents meldet sich mit den Details. "
            "Vielen Dank fuer Ihre Zeit."
        )
    return None


def _should_hangup_after_prompt(answer_count: int, transcript: str, status: str) -> bool:
    if not transcript:
        return False
    if status in {"not_interested", "email_captured_for_agent_follow_up", "objection_closed"}:
        return True
    normalized = transcript.lower()
    if answer_count == 1 and any(token in normalized for token in ["bad time", "busy", "not now", "keine zeit", "jetzt nicht"]):
        return True
    return answer_count >= 2 and status != "objection_rebuttal_given"


def _qualification_status(
    answer_count: int,
    transcript: str,
    session: dict[str, object] | None = None,
) -> str:
    normalized = transcript.lower()
    objection_stage = str((session or {}).get("objectionStage") or "")
    if objection_stage == "reason_requested":
        return "objection_reason_requested"
    if objection_stage == "rebuttal_given":
        return "objection_rebuttal_given"
    if objection_stage == "closed":
        return "objection_closed"
    if _is_hard_opt_out(normalized):
        return "not_interested"
    if answer_count >= 2:
        return "email_captured_for_agent_follow_up"
    if answer_count == 1:
        return "interested_email_requested"
    return "in_progress"


def _is_not_interested(normalized: str) -> bool:
    return any(
        token in normalized
        for token in [
            "not interested",
            "no thanks",
            "no thank you",
            "no interest",
            "not relevant",
            "nein danke",
            "kein interesse",
            "nicht interessiert",
            "nicht relevant",
        ]
    ) or normalized.strip() in {"no", "nein"}


def _is_hard_opt_out(normalized: str) -> bool:
    return any(
        token in normalized
        for token in [
            "stop calling",
            "remove me",
            "don't call",
            "do not call",
            "never call",
            "rufen sie nicht",
            "nicht mehr anrufen",
            "loeschen",
            "löschen",
        ]
    )


def _is_positive_response(normalized: str) -> bool:
    return any(
        token in normalized
        for token in [
            "yes",
            "sure",
            "okay",
            "ok",
            "send",
            "email",
            "estimate",
            "go ahead",
            "ja",
            "gerne",
            "okay",
            "schicken",
            "email",
            "einschaetzung",
            "angebot",
        ]
    )


def _objection_reason(normalized: str) -> str:
    if any(token in normalized for token in ["cost", "price", "expensive", "budget", "kosten", "preis", "teuer"]):
        return "cost"
    if any(token in normalized for token in ["time", "timing", "busy", "later", "zeit", "spaeter", "später", "gerade nicht"]):
        return "timing"
    if any(token in normalized for token in ["roof", "space", "shade", "dach", "flaeche", "fläche", "schatten"]):
        return "roof"
    if any(token in normalized for token in ["already", "have solar", "installed", "schon solar", "bereits", "haben solar"]):
        return "already_solar"
    return "not_relevant"


def _cold_objection_rebuttal(reason: str) -> str:
    if reason == "cost":
        return (
            "That makes sense. Cost is usually the first question. The quick estimate is free and only shows whether "
            "the numbers are worth a deeper look, including payback and a smaller no-pressure option. "
            "Would it be okay if we send that short estimate by email?"
        )
    if reason == "timing":
        return (
            "Totally fair. We do not need to discuss it now. I can just send a short estimate so you have it for later, "
            "and there is no commitment. What email should we use?"
        )
    if reason == "roof":
        return (
            "That is exactly what the first check is for. We use the address to screen roof size and shading before anyone spends time on a visit. "
            "Would you be open to receiving that quick roof check by email?"
        )
    if reason == "already_solar":
        return (
            "Good to know. In that case it may still be useful to compare battery expansion, additional capacity, or energy-cost optimization. "
            "Should we send a short check for whether an extension makes sense?"
        )
    return (
        "Understood. The reason I ask is that many businesses dismiss solar before seeing whether the roof and energy costs make it worthwhile. "
        "Could we send one short estimate, and if it is not relevant you can ignore it?"
    )


def _cold_objection_rebuttal_de(reason: str) -> str:
    if reason == "cost":
        return (
            "Das verstehe ich. Kosten sind meistens die erste Frage. Die kurze Einschaetzung ist kostenlos und zeigt nur, "
            "ob sich ein genauerer Blick lohnt, inklusive Amortisation und kleinerer Option ohne Druck. "
            "Waere es in Ordnung, wenn wir diese kurze Einschaetzung per E-Mail senden?"
        )
    if reason == "timing":
        return (
            "Voellig verstaendlich. Wir muessen das jetzt nicht besprechen. Ich kann nur eine kurze Einschaetzung senden, "
            "damit Sie sie spaeter haben, ohne Verpflichtung. Welche E-Mail-Adresse sollen wir nutzen?"
        )
    if reason == "roof":
        return (
            "Genau dafuer ist der erste Check da. Wir pruefen mit der Adresse Dachgroesse und Verschattung, bevor jemand Zeit in einen Termin steckt. "
            "Waeren Sie offen, diesen kurzen Dach-Check per E-Mail zu bekommen?"
        )
    if reason == "already_solar":
        return (
            "Gut zu wissen. Dann koennte trotzdem Speichererweiterung, zusaetzliche Leistung oder Energiekosten-Optimierung interessant sein. "
            "Sollen wir kurz pruefen, ob eine Erweiterung Sinn macht?"
        )
    return (
        "Verstanden. Ich frage, weil viele Unternehmen Solar ablehnen, bevor klar ist, ob Dach und Stromkosten es ueberhaupt spannend machen. "
        "Duerfen wir eine kurze Einschaetzung senden, und wenn es nicht passt, ignorieren Sie sie einfach?"
    )


def _detect_preferred_language(transcript: str) -> str:
    normalized = transcript.strip().lower()
    if any(token in normalized for token in ["german", "deutsch", "deutsche", "auf deutsch"]):
        return "de"
    return "en"


def _twilio_language(preferred_language: str) -> str:
    return "de-DE" if preferred_language == "de" else settings.twilio_voice_language


def _optional_str(value: object) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _missed_response_prompt(preferred_language: str) -> str:
    if preferred_language == "de":
        return "Entschuldigung, das habe ich nicht verstanden. Waeren Sie offen fuer eine kurze Solar-Einschaetzung online?"
    return "Sorry, I did not catch that. Would you be open to looking at a quick solar estimate online?"


def _goodbye_prompt(preferred_language: str) -> str:
    if preferred_language == "de":
        return "Vielen Dank fuer Ihre Zeit. Einen schoenen Tag."
    return "Thank you for your time. Have a great day."


def _build_call_agent_simulation(lead: CallAgentLeadInput) -> CallAgentSimulationResponse:
    company = settings.voice_agent_company
    battery_line = (
        "You also marked battery storage as interesting, so we can compare a battery option against a lower-cost PV-only option."
        if lead.batteryInterest
        else "You did not mark battery storage as a priority, so we can start with a simpler PV-only estimate and add storage as a comparison if useful."
    )
    wallbox_line = (
        "Since you also mentioned EV or wallbox interest, we can include charging needs in the system sizing."
        if lead.evWallbox
        else "If EV charging becomes relevant later, the installer can still consider wallbox readiness during the site assessment."
    )

    call_script = "\n\n".join(
        [
            f"Hi {lead.name}, this is {company}.",
            (
                "Thanks for sending your solar request. I have your address as "
                f"{lead.address}, {lead.postalCode}, and your annual electricity usage at around "
                f"{lead.annualElectricityUsage:,} kWh."
            ),
            (
                "Based on your roof type, orientation, and usage, this looks like a strong solar fit. "
                f"The initial estimate is around {lead.estimatedKwp:.1f} kWp, with roughly "
                f"{lead.estimatedYearlyProduction:,} kWh per year and estimated savings of about "
                f"{lead.estimatedYearlySavings:,} per year."
            ),
            battery_line,
            wallbox_line,
            (
                "I would like to quickly confirm two things. First, are you mainly looking to reduce "
                "your electricity bill, become more independent from the grid, or both? Second, is "
                "battery storage important for you, or should we first compare both options?"
            ),
            (
                "After that, we can prepare the proposal and schedule the agent follow-up call. "
                f"Does {lead.preferredCallDate} at {lead.preferredCallTime} still work for that next call?"
            ),
        ]
    )

    objection_handling = {
        "price": (
            "That makes sense. Solar is a larger investment upfront. The reason we calculate payback "
            f"is to make the decision clearer. Based on your inputs, the estimated payback is around "
            f"{lead.estimatedPayback:.1f} years. We can also compare a smaller system or a system without battery storage."
        ),
        "battery": (
            "A battery is useful if you want to use more of your own solar power in the evening. "
            "Without a battery, the system is usually cheaper. With a battery, your self-consumption is higher. "
            "We can show both versions."
        ),
        "timing": (
            "No problem. We can still prepare the estimate now, and the installer appointment can happen "
            "when it fits your schedule."
        ),
        "roof": (
            "The satellite estimate is only the first step. The installer checks roof structure, shading, "
            "cabling, and exact panel layout on site."
        ),
    }

    closing_script = (
        f"Great. I will pass this to the {company} team now.\n\n"
        "They will use your form details and the first system estimate to prepare the next step. "
        "One of our agents will use the form details and first system estimate to confirm the buying intent, "
        "answer remaining questions, and prepare the installer follow-up.\n\n"
        "The installer slot can be coordinated after that follow-up call."
    )

    phone = lead.phone or "not provided"
    battery = "yes" if lead.batteryInterest else "no"
    wallbox = "yes" if lead.evWallbox else "no"
    telegram_team_message = (
        "New Solar Lead from Website Form\n\n"
        f"Name: {lead.name}\n"
        f"Email: {lead.email}\n"
        f"Phone: {phone}\n"
        f"Address: {lead.address}, {lead.postalCode}\n\n"
        f"Roof: {lead.roofType}\n"
        f"Orientation: {lead.roofOrientation}\n"
        f"Annual usage: {lead.annualElectricityUsage:,} kWh\n"
        f"Battery: {battery}\n"
        f"EV / wallbox: {wallbox}\n\n"
        f"Lead score: {lead.leadScore}/100\n"
        f"System size: {lead.estimatedKwp:.1f} kWp\n"
        f"Production: {lead.estimatedYearlyProduction:,} kWh/year\n"
        f"Savings: {lead.estimatedYearlySavings:,}/year\n"
        f"Payback: {lead.estimatedPayback:.1f} years"
    )

    telegram_call_simulation_message = (
        "Telegram Call Simulation\n\n"
        f"Customer: {lead.name}\n"
        f"Preferred slot: {lead.preferredCallDate} {lead.preferredCallTime}\n\n"
        "Simulated agent response:\n"
        f"Hi {lead.name}, thanks for your solar request. Based on your roof and annual usage, "
        "your profile looks like a strong fit. We can prepare a PV proposal, answer questions "
        "about battery storage, and coordinate an on-site installer appointment.\n\n"
        "Next team action:\n"
        "Schedule the agent follow-up call first. If confirmed, coordinate the installer follow-up after that."
    )

    crawler_output = (
        "New Crawler Request\n\n"
        "City / region: [city]\n"
        "Target: residential solar leads\n"
        "Notes: Use Telegram instead of phone outreach. Start with [address or selected area].\n\n"
        "Crawler instruction:\n"
        "Start a lead search and report qualified prospects back to Telegram."
    )

    return CallAgentSimulationResponse(
        callScript=call_script,
        objectionHandling=objection_handling,
        closingScript=closing_script,
        telegramTeamMessage=telegram_team_message,
        telegramCallSimulationMessage=telegram_call_simulation_message,
        crawlerTelegramExamples=[
            "crawler Berlin",
            "crawler Frankfurt solar homeowners",
            "crawler Munich installers follow-up",
        ],
        crawlerTelegramOutputTemplate=crawler_output,
    )


async def _open_speechmatics_ws(preferred_language: str = "en"):
    if not settings.speechmatics_api_key:
        raise RuntimeError("SPEECHMATICS_API_KEY is not configured")

    speechmatics_language = "de" if preferred_language == "de" else "en"
    realtime_url = settings.speechmatics_realtime_url
    if speechmatics_language == "de":
        realtime_url = realtime_url.replace("/v2/en", "/v2/de")
    websocket = await websockets.connect(
        realtime_url,
        additional_headers={"Authorization": f"Bearer {settings.speechmatics_api_key}"},
    )
    await websocket.send(
        json.dumps(
            {
                "message": "StartRecognition",
                "audio_format": {
                    "type": "raw",
                    "encoding": "pcm_s16le",
                    "sample_rate": settings.speechmatics_sample_rate,
                },
                "transcription_config": {
                    "language": speechmatics_language,
                    "enable_partials": True,
                    "max_delay": 2,
                    "operating_point": "enhanced",
                },
            }
        )
    )
    for _ in range(5):
        first_message = json.loads(await websocket.recv())
        if first_message.get("message") == "RecognitionStarted":
            break
    else:
        raise RuntimeError(f"Speechmatics did not start recognition: {first_message}")
    print("Speechmatics realtime recognition started for Twilio")
    return websocket


async def _read_twilio_speechmatics_transcripts(call_sid: str, speechmatics_ws) -> None:
    async for raw_message in speechmatics_ws:
        if not isinstance(raw_message, str):
            continue
        message = json.loads(raw_message)
        message_type = message.get("message")
        if message_type not in {"AddTranscript", "AddPartialTranscript"}:
            continue
        transcript = message.get("metadata", {}).get("transcript", "").strip()
        if transcript:
            _store_call_transcript(
                call_sid=call_sid,
                source="speechmatics",
                transcript=transcript,
                speaker="lead",
                is_partial=message_type == "AddPartialTranscript",
            )
            print(f"Speechmatics Twilio transcript: call_sid={call_sid} transcript={transcript}")


def _store_call_transcript(
    call_sid: str,
    source: str,
    transcript: str,
    confidence: str | None = None,
    speaker: str = "lead",
    is_partial: bool = False,
) -> None:
    session = twilio_call_sessions.setdefault(call_sid, {"answers": [], "transcripts": []})
    item = {
        "callSid": call_sid,
        "leadId": session.get("leadId"),
        "businessName": session.get("businessName"),
        "preferredLanguage": session.get("preferredLanguage") or _lead_preferred_language(_optional_str(session.get("leadId"))),
        "source": source,
        "speaker": speaker,
        "transcript": transcript,
        "confidence": confidence,
        "status": session.get("status"),
        "isPartial": is_partial,
        "createdAt": datetime.now(timezone.utc).isoformat(),
    }
    session_transcripts = session.setdefault("transcripts", [])
    if isinstance(session_transcripts, list):
        _append_or_update_transcript(session_transcripts, item)
    _append_or_update_transcript(call_transcripts, item)
    del call_transcripts[:-200]


def _append_or_update_transcript(items: list[dict[str, object]], item: dict[str, object]) -> None:
    if item.get("source") == "speechmatics" and item.get("isPartial"):
        for index in range(len(items) - 1, -1, -1):
            existing = items[index]
            if (
                existing.get("callSid") == item.get("callSid")
                and existing.get("source") == "speechmatics"
                and existing.get("isPartial")
            ):
                items[index] = item
                return
    if item.get("source") == "speechmatics" and not item.get("isPartial"):
        items[:] = [
            existing
            for existing in items
            if not (
                existing.get("callSid") == item.get("callSid")
                and existing.get("source") == "speechmatics"
                and existing.get("isPartial")
            )
        ]
    items.append(item)


def _store_call_recording(recording: dict[str, object]) -> None:
    try:
        recordings = _load_call_recordings()
        recordings = [
            item
            for item in recordings
            if item.get("recordingSid") != recording.get("recordingSid")
        ]
        recordings.append(recording)
        call_recordings_path.parent.mkdir(parents=True, exist_ok=True)
        call_recordings_path.write_text(
            json.dumps({"recordings": recordings[-100:]}, indent=2),
            encoding="utf-8",
        )
    except Exception as exc:
        print(f"Could not save call recording metadata: {exc}")


def _load_call_recordings() -> list[dict[str, object]]:
    try:
        payload = json.loads(call_recordings_path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return []
    except Exception as exc:
        print(f"Could not load call recording metadata: {exc}")
        return []
    recordings = payload.get("recordings", [])
    return recordings if isinstance(recordings, list) else []


def _find_call_recording(recording_sid: str) -> dict[str, object] | None:
    for recording in _load_call_recordings():
        if recording.get("recordingSid") == recording_sid:
            return recording
    return None


async def _email_call_recording(recording: dict[str, object]) -> None:
    if not settings.call_recording_email_to:
        raise RuntimeError("CALL_RECORDING_EMAIL_TO is not configured")
    if not settings.smtp_host or not settings.smtp_username or not settings.smtp_password:
        raise RuntimeError("SMTP settings are not configured")

    recording_url = str(recording.get("recordingUrl") or "")
    download_url = recording_url if recording_url.endswith(".mp3") else f"{recording_url}.mp3"
    async with httpx.AsyncClient(timeout=httpx.Timeout(30.0)) as client:
        response = await client.get(
            download_url,
            auth=(settings.twilio_account_sid or "", settings.twilio_auth_token or ""),
        )
    response.raise_for_status()

    message = EmailMessage()
    sender = settings.call_recording_email_from or settings.smtp_username
    message["From"] = sender
    message["To"] = settings.call_recording_email_to
    message["Subject"] = f"SolarPingu call recording - {recording.get('businessName') or recording.get('callSid')}"
    message.set_content(
        "\n".join(
            [
                "New SolarPingu call recording attached.",
                "",
                f"Business: {recording.get('businessName') or 'unknown'}",
                f"Call SID: {recording.get('callSid')}",
                f"Recording SID: {recording.get('recordingSid')}",
                f"Duration: {recording.get('recordingDuration') or 'unknown'} seconds",
            ]
        )
    )
    filename = f"{recording.get('recordingSid') or 'call-recording'}.mp3"
    message.add_attachment(response.content, maintype="audio", subtype="mpeg", filename=filename)
    await asyncio.to_thread(_send_email_message, message)


def _send_email_message(message: EmailMessage) -> None:
    with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=20) as smtp:
        if settings.smtp_use_tls:
            smtp.starttls()
        smtp.login(settings.smtp_username, settings.smtp_password)
        smtp.send_message(message)


def _twilio_gather_response(
    prompt: str,
    preferred_language: str = "en",
    start_stream: bool = False,
) -> PlainTextResponse:
    action_url = "/twilio/voice/gather"
    twilio_language = _twilio_language(preferred_language)
    stream_xml = ""
    if start_stream and settings.twilio_public_base_url:
        stream_url = (
            settings.twilio_public_base_url.rstrip("/")
            .replace("https://", "wss://")
            .replace("http://", "ws://")
            + "/twilio/media"
        )
        stream_xml = (
            "<Start>"
            f'<Stream url="{stream_url}">'
            '<Parameter name="source" value="twilio-speechmatics"/>'
            "</Stream>"
            "</Start>"
        )
    xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        "<Response>"
        f"{stream_xml}"
        f'<Say voice="{settings.twilio_voice_name}" language="{twilio_language}">'
        f"{_xml_escape(prompt)}"
        "</Say>"
        f'<Gather input="speech" action="{action_url}" method="POST" '
        f'language="{twilio_language}" speechTimeout="auto" timeout="6" '
        'bargeIn="false">'
        "</Gather>"
        f'<Say voice="{settings.twilio_voice_name}" language="{twilio_language}">'
        f"{_xml_escape(_no_response_hangup_prompt(preferred_language))}"
        "</Say>"
        "<Hangup/>"
        "</Response>"
    )
    return PlainTextResponse(content=xml, media_type="text/xml")


def _twilio_say_response(
    prompt: str,
    preferred_language: str = "en",
    hangup: bool = False,
) -> PlainTextResponse:
    hangup_xml = "<Hangup/>" if hangup else ""
    twilio_language = _twilio_language(preferred_language)
    xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        "<Response>"
        f'<Say voice="{settings.twilio_voice_name}" language="{twilio_language}">'
        f"{_xml_escape(prompt)}"
        "</Say>"
        f"{hangup_xml}"
        "</Response>"
    )
    return PlainTextResponse(content=xml, media_type="text/xml")


def _no_response_hangup_prompt(preferred_language: str) -> str:
    if preferred_language == "de":
        return "Ich habe keine Antwort gehoert. Vielen Dank fuer Ihre Zeit. Auf Wiederhoeren."
    return "I did not hear a response. Thank you for your time. Goodbye."


def _xml_escape(value: str) -> str:
    return (
        value.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
        .replace("'", "&apos;")
    )


def _decode_mulaw_to_pcm16(encoded_audio: str) -> bytes:
    mulaw_bytes = base64.b64decode(encoded_audio)
    output = bytearray()
    for value in mulaw_bytes:
        output.extend(_mulaw_to_linear16(value).to_bytes(2, byteorder="little", signed=True))
    return bytes(output)


def _mulaw_to_linear16(value: int) -> int:
    value = ~value & 0xFF
    sign = value & 0x80
    exponent = (value >> 4) & 0x07
    mantissa = value & 0x0F
    sample = ((mantissa << 3) + 0x84) << exponent
    sample -= 0x84
    return -sample if sign else sample


@app.get("/finder/stream", include_in_schema=False)
async def stream_finder(city: str) -> StreamingResponse:
    try:
        request = BusinessSearchRequest(city=city)
    except ValidationError as exc:
        raise HTTPException(status_code=422, detail=exc.errors()) from exc
    return StreamingResponse(
        _finder_event_stream(request),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@app.get("/places/photo", include_in_schema=False)
async def places_photo(name: str = Query(..., min_length=1)) -> Response:
    if not settings.google_places_api_key:
        raise HTTPException(status_code=404, detail="Google Places photo API key is not configured")
    if not name.startswith("places/") or "/photos/" not in name:
        raise HTTPException(status_code=400, detail="Invalid Google Places photo name")

    timeout = httpx.Timeout(settings.external_api_timeout_seconds)
    url = f"https://places.googleapis.com/v1/{name}/media"
    async with httpx.AsyncClient(timeout=timeout, follow_redirects=True) as client:
        try:
            response = await client.get(
                url,
                params={"maxWidthPx": 900, "key": settings.google_places_api_key},
            )
            response.raise_for_status()
        except httpx.HTTPError as exc:
            raise HTTPException(status_code=502, detail="Google Places photo fetch failed") from exc

    return Response(
        content=response.content,
        media_type=response.headers.get("content-type", "image/jpeg"),
        headers={"Cache-Control": "public, max-age=86400"},
    )


@app.get("/agent2/sample-response", response_model=ProjectDecision)
async def sample_response() -> ProjectDecision:
    sample = AddressEvaluationRequest(
        leadId="L-001",
        address="Am Schnittelberg 14, 65812 Bad Soden am Taunus, Germany",
        name="Anna Becker",
        batteryInterest=True,
        budgetRange="15000-20000",
        installationTimeline="within_3_months",
        ownerStatus="owner",
        objections=["financing uncertainty"],
    )
    return await evaluate(sample)


@app.get("/agent2/roof-image/{image_id}.png", include_in_schema=False)
async def roof_image(image_id: str) -> Response:
    cached_image = solar_service.get_cached_image(image_id)
    if cached_image is None:
        raise HTTPException(status_code=404, detail="Roof image not found or expired")
    return Response(content=cached_image.content, media_type=cached_image.media_type)


async def _finder_event_stream(request: BusinessSearchRequest):
    queue: asyncio.Queue[dict[str, object]] = asyncio.Queue()

    async def emit_trace(event) -> None:
        await queue.put({"type": "trace", "event": model_to_jsonable(event)})

    async def run_job() -> None:
        try:
            response = await business_finder_service.run(
                request,
                trace_callback=emit_trace,
            )
            response = _finder_run_with_lead_preferences(response)
            await queue.put({"type": "final", "response": model_to_jsonable(response)})
        except Exception as exc:
            await queue.put(
                {
                    "type": "fail",
                    "message": f"{exc.__class__.__name__}: {str(exc)[:300]}",
                }
            )
        finally:
            await queue.put({"type": "done"})

    task = asyncio.create_task(run_job())
    try:
        while True:
            item = await queue.get()
            event_type = str(item.pop("type"))
            yield f"event: {event_type}\n"
            yield f"data: {json.dumps(item, ensure_ascii=False)}\n\n"
            if event_type in {"done", "fail"}:
                break
    finally:
        if not task.done():
            task.cancel()


async def _workflow_event_stream(request: WorkflowRequest):
    queue: asyncio.Queue[dict[str, object]] = asyncio.Queue()

    async def emit_trace(event) -> None:
        await queue.put({"type": "trace", "event": model_to_jsonable(event)})

    async def run_job() -> None:
        try:
            response = await orchestrator_service.run_workflow(
                request,
                trace_callback=emit_trace,
            )
            response = _workflow_with_lead_preferences(response)
            response = response.model_copy(update={"dashboard": _dashboard_with_call_kpis(response.dashboard)})
            await queue.put({"type": "final", "response": model_to_jsonable(response)})
        except Exception as exc:
            await queue.put(
                {
                    "type": "fail",
                    "message": f"{exc.__class__.__name__}: {str(exc)[:300]}",
                }
            )
        finally:
            await queue.put({"type": "done"})

    task = asyncio.create_task(run_job())
    try:
        while True:
            item = await queue.get()
            event_type = str(item.pop("type"))
            yield f"event: {event_type}\n"
            yield f"data: {json.dumps(item, ensure_ascii=False)}\n\n"
            if event_type in {"done", "fail"}:
                break
    finally:
        if not task.done():
            task.cancel()
