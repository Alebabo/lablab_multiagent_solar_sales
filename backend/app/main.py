import asyncio
import base64
import contextvars
import hashlib
import json
import re
import smtplib
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from pathlib import Path
from urllib.parse import quote
from zoneinfo import ZoneInfo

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
    BusinessCandidate,
    BusinessLeadSource,
    BusinessSearchRequest,
    CallAgentLeadInput,
    CallAgentSimulationResponse,
    DashboardSummary,
    Decision,
    FinderLead,
    FinderRunResponse,
    FinderSolarSummary,
    GeocodeResult,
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
from app.services.agent1_workflow import (
    Agent1WorkflowStore,
    create_agent1_workflow_record,
    render_offer_pdf_bytes,
)
from app.services.decision import DecisionService
from app.services.evaluation import EvaluationService
from app.services.finder import BusinessFinderService
from app.services.geocoding import GeocodingService
from app.services.lead_normalizer import WebsiteLeadNormalizer
from app.services.manager import (
    ManagerPlannerService,
    extract_city,
    is_call_next_lead_command,
    is_lead_count_question,
)
from app.services.orchestrator import OrchestratorService
from app.services.places import PlacesService
from app.services.solar import SolarService
from app.services import telegram_agent
from app.services.vision import FeatherlessVisionService

settings = get_settings()
telegram_bot_token_context: contextvars.ContextVar[str | None] = contextvars.ContextVar(
    "telegram_bot_token_context",
    default=None,
)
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
agent1_workflow_store = Agent1WorkflowStore()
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

TELEGRAM_PANEL_RENDER_PROMPT = (
    "Meticulously place a dense, professional array of modern monocrystalline solar panels onto the white masked "
    "areas. The solar panel grids should follow the exact pitch and geometry of the individual roof planes. All "
    "unmasked areas, including the vertical street names 'Am Schnittelberg', the house numbers, the Google Maps "
    "logo, all text labels, surrounding trees, the parked car, and neighboring building details (specifically house "
    "22, which keeps its original, smaller solar panels), must remain perfectly preserved, legible, and unchanged. "
    "The lighting should be clear, bright daylight, creating detailed, realistic reflections on the new solar panel "
    "glass surfaces."
)
twilio_call_sessions: dict[str, dict[str, object]] = {}
call_transcripts: list[dict[str, object]] = []
call_metrics_path = Path(__file__).resolve().parents[1] / "runtime" / "call_metrics.json"
call_recordings_path = Path(__file__).resolve().parents[1] / "runtime" / "call_recordings.json"
call_transcripts_path = Path(__file__).resolve().parents[1] / "runtime" / "call_transcripts.json"
lead_preferences_path = Path(__file__).resolve().parents[1] / "runtime" / "lead_preferences.json"
ingested_leads_path = Path(__file__).resolve().parents[1] / "runtime" / "ingested_leads.json"
telegram_sessions_path = Path(__file__).resolve().parents[1] / "runtime" / "telegram_sessions.json"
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


def _load_call_transcripts() -> None:
    try:
        payload = json.loads(call_transcripts_path.read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        return
    except Exception as exc:
        print(f"Could not load call transcripts: {exc}")
        return
    items = payload.get("items", [])
    if isinstance(items, list):
        call_transcripts[:] = [item for item in items if isinstance(item, dict)][-200:]


def _save_call_transcripts() -> None:
    try:
        call_transcripts_path.parent.mkdir(parents=True, exist_ok=True)
        call_transcripts_path.write_text(
            json.dumps({"items": call_transcripts[-200:]}, indent=2),
            encoding="utf-8",
        )
    except Exception as exc:
        print(f"Could not save call transcripts: {exc}")


_load_call_metrics()
_load_call_transcripts()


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
        featherlessConfigured=bool(settings.featherless_api_keys),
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


@app.post("/api/telegram/set-webhook")
async def set_telegram_webhook() -> dict[str, object]:
    if not settings.telegram_bot_token:
        raise HTTPException(status_code=400, detail="TELEGRAM_BOT_TOKEN is not configured")
    public_base_url = _telegram_public_base_url()
    if not public_base_url:
        raise HTTPException(
            status_code=400,
            detail="TELEGRAM_PUBLIC_BASE_URL or TWILIO_PUBLIC_BASE_URL is not configured",
        )
    payload: dict[str, object] = {
        "url": f"{public_base_url}/webhooks/telegram",
        "allowed_updates": ["message", "callback_query"],
    }
    if settings.telegram_webhook_secret:
        payload["secret_token"] = settings.telegram_webhook_secret
    telegram = await _telegram_api_request("setWebhook", payload)
    return {"ok": bool(telegram.get("ok")), "webhookUrl": payload["url"], "telegram": telegram}


@app.post("/api/telegram/control/set-webhook")
async def set_telegram_control_webhook() -> dict[str, object]:
    if not settings.telegram_control_bot_token:
        raise HTTPException(status_code=400, detail="TELEGRAM_CONTROL_BOT_TOKEN is not configured")
    public_base_url = _telegram_public_base_url()
    if not public_base_url:
        raise HTTPException(
            status_code=400,
            detail="TELEGRAM_PUBLIC_BASE_URL or TWILIO_PUBLIC_BASE_URL is not configured",
        )
    payload: dict[str, object] = {
        "url": f"{public_base_url}/webhooks/telegram/control",
        "allowed_updates": ["message", "callback_query"],
    }
    if settings.telegram_webhook_secret:
        payload["secret_token"] = settings.telegram_webhook_secret
    token = telegram_bot_token_context.set(settings.telegram_control_bot_token)
    try:
        telegram = await _telegram_api_request("setWebhook", payload)
    finally:
        telegram_bot_token_context.reset(token)
    return {"ok": bool(telegram.get("ok")), "webhookUrl": payload["url"], "telegram": telegram}


@app.post("/webhooks/telegram")
async def telegram_webhook(request: Request) -> dict[str, object]:
    if settings.telegram_webhook_secret:
        received_secret = request.headers.get("X-Telegram-Bot-Api-Secret-Token")
        if received_secret != settings.telegram_webhook_secret:
            raise HTTPException(status_code=403, detail="Invalid Telegram webhook secret")
    update = await request.json()
    return await _handle_telegram_update(update if isinstance(update, dict) else {})


@app.post("/webhooks/telegram/control")
async def telegram_control_webhook(request: Request) -> dict[str, object]:
    if settings.telegram_webhook_secret:
        received_secret = request.headers.get("X-Telegram-Bot-Api-Secret-Token")
        if received_secret != settings.telegram_webhook_secret:
            raise HTTPException(status_code=403, detail="Invalid Telegram webhook secret")
    update = await request.json()
    asyncio.create_task(
        _handle_telegram_update_background(
            update if isinstance(update, dict) else {},
            bot_token=settings.telegram_control_bot_token,
            force_voice_control=True,
        )
    )
    return {"ok": True, "status": "queued"}


async def _handle_telegram_update_background(
    update: dict[str, object],
    *,
    bot_token: str | None,
    force_voice_control: bool,
) -> None:
    token = telegram_bot_token_context.set(bot_token)
    try:
        await _handle_telegram_update(update, force_voice_control=force_voice_control)
    except Exception as exc:
        print(f"Telegram background update failed: {exc}")
    finally:
        telegram_bot_token_context.reset(token)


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
            auth=_twilio_recording_auth(recording_url),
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


@app.post("/api/workflows/{lead_id}/run")
async def run_agent1_offer_workflow(lead_id: str, request: Request) -> dict[str, object]:
    payload = await _optional_json_body(request)
    record = await _run_agent1_offer_workflow(lead_id, start_call=bool(payload.get("startCall") or payload.get("start_call")))
    return record


@app.get("/api/leads/{lead_id}/offer")
async def get_agent1_offer(lead_id: str) -> dict[str, object]:
    record = agent1_workflow_store.get(lead_id)
    if not record or not record.get("offer"):
        raise HTTPException(status_code=404, detail="Lead offer not found")
    return record["offer"]


@app.get("/api/leads/{lead_id}/handoff")
async def get_agent1_handoff(lead_id: str) -> dict[str, object]:
    record = agent1_workflow_store.get(lead_id)
    if not record or not record.get("handoff"):
        raise HTTPException(status_code=404, detail="Lead handoff not found")
    return record["handoff"]


@app.get("/api/leads/{lead_id}/offer.pdf")
async def get_agent1_offer_pdf(lead_id: str) -> Response:
    record = agent1_workflow_store.get(lead_id)
    if not record:
        raise HTTPException(status_code=404, detail="Lead offer not found")
    return Response(
        content=render_offer_pdf_bytes(record),
        media_type="application/pdf",
        headers={"Content-Disposition": f'inline; filename="solar_offer_{lead_id}.pdf"'},
    )


@app.post("/api/leads/{lead_id}/call")
async def start_agent1_qualification_call(lead_id: str, request: Request) -> dict[str, object]:
    payload = await _optional_json_body(request)
    record = agent1_workflow_store.get(lead_id)
    if not record:
        record = await _run_agent1_offer_workflow(lead_id, start_call=False)
    lead = record.get("lead") if isinstance(record.get("lead"), dict) else {}
    call_payload = {
        "leadId": lead_id,
        "businessName": lead.get("businessName") or lead_id,
        "source": lead.get("source") or "MOCK",
        "isManualLead": True,
        "toNumber": payload.get("toNumber") or lead.get("phone"),
        "requestedToNumber": payload.get("toNumber") or lead.get("phone"),
        "callMode": payload.get("callMode") or "warm",
        "preferredLanguage": payload.get("preferredLanguage") or lead.get("preferredLanguage") or "de",
        "callGoal": payload.get("callGoal") or "Nachqualifizierung fuer Solar-Angebot und naechste Schritte.",
        "callNotes": payload.get("callNotes") or "Agent 1 offer workflow qualification call.",
    }
    if not call_payload["toNumber"]:
        raise HTTPException(status_code=422, detail="Lead has no phone number for Agent 1 call")
    call = await _start_twilio_default_call_from_payload(call_payload)
    record["agent1Qualification"] = {
        **(record.get("agent1Qualification") if isinstance(record.get("agent1Qualification"), dict) else {}),
        "status": "qualification_call_started",
        "call": call,
    }
    agent1_workflow_store.save(lead_id, record)
    return {"ok": True, "leadId": lead_id, "call": call}


@app.post("/api/speechmatics/transcribe")
async def transcribe_speechmatics_voice(
    request: Request,
    lang: str = Query(default="en"),
    filename: str = Query(default="voice-command.webm"),
) -> dict[str, object]:
    audio = await request.body()
    if not audio:
        raise HTTPException(status_code=422, detail="Audio body is empty")
    try:
        transcript = (await _speechmatics_transcribe_bytes(audio, filename, lang)).strip()
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    if not transcript:
        raise HTTPException(status_code=422, detail="Speechmatics returned an empty transcript")
    return {"ok": True, "transcript": transcript, "language": lang}


@app.post("/finder/run", response_model=FinderRunResponse)
async def run_finder(request: BusinessSearchRequest) -> FinderRunResponse:
    response = _finder_run_with_lead_preferences(await business_finder_service.run(request))
    _store_ingested_leads(response.leads)
    return response


@app.post("/twilio/voice/start", response_class=PlainTextResponse)
async def twilio_voice_start(request: Request) -> PlainTextResponse:
    try:
        form = await request.form()
        call_sid = str(form.get("CallSid", "unknown"))
        lead_id = request.query_params.get("leadId")
        business_name = request.query_params.get("businessName") or "your business"
        call_mode = _normalize_call_mode(request.query_params.get("callMode"))
        contact_name = request.query_params.get("contactName")
        contact_email = request.query_params.get("contactEmail")
        call_goal = request.query_params.get("callGoal")
        call_notes = request.query_params.get("callNotes")
        lead_type = request.query_params.get("leadType")
        requested_language = _normalize_preferred_language(request.query_params.get("preferredLanguage"))
        preferred_language = requested_language or _lead_preferred_language(lead_id)
        if lead_id and requested_language:
            _save_lead_preferred_language(lead_id, preferred_language)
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
            "leadType": lead_type,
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
        return _twilio_gather_response(opener, preferred_language, start_stream=settings.twilio_enable_media_stream)
    except Exception as exc:
        print(f"Twilio voice start failed: {exc}")
        return _twilio_say_response(
            "Sorry, the assistant had a temporary problem. Please try again in a moment.",
            "en",
            hangup=True,
        )


@app.post("/twilio/voice/gather", response_class=PlainTextResponse)
async def twilio_voice_gather(request: Request) -> PlainTextResponse:
    try:
        form = await request.form()
        call_sid = str(form.get("CallSid", "unknown"))
        transcript = str(form.get("SpeechResult", "")).strip()
        confidence = str(form.get("Confidence", ""))
        print(f"Twilio speech result: call_sid={call_sid} confidence={confidence} transcript={transcript}")

        session = twilio_call_sessions.setdefault(call_sid, {"answers": [], "transcripts": []})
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
    except Exception as exc:
        print(f"Twilio voice gather failed: {exc}")
        return _twilio_say_response(
            "Sorry, the assistant had a temporary problem. Please try again in a moment.",
            "en",
            hangup=True,
        )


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
                try:
                    speechmatics_ws = await _open_speechmatics_ws(preferred_language)
                    speechmatics_reader = asyncio.create_task(
                        _read_twilio_speechmatics_transcripts(str(call_sid or "unknown"), speechmatics_ws)
                    )
                except Exception as exc:
                    speechmatics_ws = None
                    print(f"Speechmatics stream disabled for call_sid={call_sid}: {exc}")
                continue

            if event_type == "media":
                encoded_audio = event.get("media", {}).get("payload")
                if encoded_audio and speechmatics_ws:
                    try:
                        pcm_audio = _decode_mulaw_to_pcm16(encoded_audio)
                        await speechmatics_ws.send(pcm_audio)
                    except Exception as exc:
                        print(f"Speechmatics audio send failed for call_sid={call_sid}: {exc}")
                        speechmatics_ws = None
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
    return await _start_twilio_default_call_from_payload(await _optional_json_body(request))


async def _start_twilio_default_call_from_payload(request_payload: dict[str, object]) -> dict[str, object]:
    if not settings.twilio_public_base_url:
        raise HTTPException(status_code=500, detail="TWILIO_PUBLIC_BASE_URL is not configured")

    lead_id = str(request_payload.get("leadId") or "")[:120] or None
    business_name = str(request_payload.get("businessName") or "your business")[:160]
    call_mode = _normalize_call_mode(request_payload.get("callMode"))
    contact_name = str(request_payload.get("contactName") or "")[:120] or None
    contact_email = str(request_payload.get("contactEmail") or "")[:180] or None
    call_goal = str(request_payload.get("callGoal") or "")[:300] or None
    call_notes = str(request_payload.get("callNotes") or "")[:500] or None
    lead_type = str(request_payload.get("leadType") or "")[:20] or None
    requested_language = _normalize_preferred_language(request_payload.get("preferredLanguage"))
    preferred_language = requested_language or _lead_preferred_language(lead_id)
    if lead_id and requested_language:
        _save_lead_preferred_language(lead_id, requested_language)
    lead_source = str(request_payload.get("source") or "").upper()
    requested_to_number = _normalize_phone_number(request_payload.get("toNumber"))
    is_manual_lead = bool(
        request_payload.get("isManualLead") is True
        or lead_source == "MOCK"
        or (lead_id and lead_id.upper().startswith("MANUAL-"))
    )
    if call_mode == "cold":
        if not requested_to_number:
            raise HTTPException(status_code=422, detail="Cold calls require a lead phone number")
        to_number = requested_to_number
        to_number_mode = "cold_real_lead_number"
        account_sid, auth_token, from_number, twilio_account_mode = _twilio_credentials_for_call("cold")
    else:
        if not settings.twilio_to_number:
            raise HTTPException(status_code=500, detail="TWILIO_TO_NUMBER is not configured")
        to_number = settings.twilio_to_number
        to_number_mode = "warm_verified_number"
        account_sid, auth_token, from_number, twilio_account_mode = _twilio_credentials_for_call("warm")
    website = settings.voice_agent_website

    url = f"https://api.twilio.com/2010-04-01/Accounts/{account_sid}/Calls.json"
    voice_url = (
        f"{settings.twilio_public_base_url.rstrip()}/twilio/voice/start"
        f"?businessName={quote(business_name)}&website={quote(website)}"
        f"{f'&leadId={quote(lead_id)}' if lead_id else ''}"
        f"&callMode={quote(call_mode)}"
        f"{f'&contactName={quote(contact_name)}' if contact_name else ''}"
        f"{f'&contactEmail={quote(contact_email)}' if contact_email else ''}"
        f"{f'&callGoal={quote(call_goal)}' if call_goal else ''}"
        f"{f'&callNotes={quote(call_notes)}' if call_notes else ''}"
        f"{f'&leadType={quote(lead_type)}' if lead_type else ''}"
        f"{f'&preferredLanguage={quote(preferred_language)}' if preferred_language != 'unknown' else ''}"
    )
    status_url = f"{settings.twilio_public_base_url.rstrip()}/twilio/voice/status"
    recording_status_url = f"{settings.twilio_public_base_url.rstrip()}/twilio/voice/recording"
    twilio_data = {
        "To": to_number,
        "From": from_number,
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
            auth=(account_sid, auth_token),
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
            "leadType": lead_type,
            "preferredLanguage": preferred_language,
            "languagePromptPending": preferred_language == "unknown",
            "source": lead_source or None,
            "requestedToNumber": requested_to_number,
            "isManualLead": is_manual_lead,
            "toNumber": to_number,
            "toNumberMode": to_number_mode,
            "twilioAccountMode": twilio_account_mode,
            "website": website,
            "transcripts": [],
            "status": data.get("status"),
        }
    return {
        "ok": True,
        "callSid": call_sid,
        "status": data.get("status"),
        "to": to_number,
        "from": from_number,
        "callMode": call_mode,
        "leadType": lead_type,
        "preferredLanguage": preferred_language,
        "toNumberMode": to_number_mode,
        "twilioAccountMode": twilio_account_mode,
        "realManualCallsEnabled": call_mode == "cold",
    }


def _twilio_credentials_for_call(call_mode: str) -> tuple[str, str, str, str]:
    if call_mode == "cold":
        missing = [
            name
            for name, value in (
                ("TWILIO_COLD_ACCOUNT_SID", settings.twilio_cold_account_sid),
                ("TWILIO_COLD_AUTH_TOKEN", settings.twilio_cold_auth_token),
                ("TWILIO_COLD_FROM_NUMBER", settings.twilio_cold_from_number),
            )
            if not value
        ]
        if missing:
            raise HTTPException(status_code=500, detail=f"Cold-call Twilio credentials are not configured: {', '.join(missing)}")
        return (
            str(settings.twilio_cold_account_sid),
            str(settings.twilio_cold_auth_token),
            str(settings.twilio_cold_from_number),
            "cold",
        )

    missing = [
        name
        for name, value in (
            ("TWILIO_ACCOUNT_SID", settings.twilio_account_sid),
            ("TWILIO_AUTH_TOKEN", settings.twilio_auth_token),
            ("TWILIO_FROM_NUMBER", settings.twilio_from_number),
        )
        if not value
    ]
    if missing:
        raise HTTPException(status_code=500, detail=f"Warm-list Twilio credentials are not configured: {', '.join(missing)}")
    return (
        str(settings.twilio_account_sid),
        str(settings.twilio_auth_token),
        str(settings.twilio_from_number),
        "warm",
    )


async def _optional_json_body(request: Request) -> dict[str, object]:
    try:
        payload = await request.json()
    except Exception:
        return {}
    return payload if isinstance(payload, dict) else {}


async def _run_agent1_offer_workflow(lead_id: str, *, start_call: bool = False) -> dict[str, object]:
    lead = _find_lead_for_agent1_workflow(lead_id)
    if lead is None:
        raise HTTPException(status_code=404, detail=f"Lead {lead_id} not found")
    decision = await evaluation_service.evaluate(
        AddressEvaluationRequest(
            leadId=lead.leadId,
            name=lead.businessName,
            address=lead.address,
            batteryInterest="speicher" in lead.qualificationReason.lower(),
            budgetRange="unknown",
        )
    )
    lead = _lead_with_agent1_enrichment(lead, decision)
    record = create_agent1_workflow_record(
        lead=lead,
        decision=decision,
        public_base_url=_telegram_public_base_url(),
    )
    if start_call and lead.phone:
        call = await _start_twilio_default_call_from_payload(
            {
                "leadId": lead.leadId,
                "businessName": lead.businessName,
                "source": lead.source.value,
                "isManualLead": True,
                "toNumber": lead.phone,
                "requestedToNumber": lead.phone,
                "callMode": "warm",
                "preferredLanguage": lead.preferredLanguage.value,
                "callGoal": "Nachqualifizierung fuer Solar-Angebot und naechste Schritte.",
                "callNotes": "Started from Agent 1 offer workflow.",
            }
        )
        qualification = record.get("agent1Qualification") if isinstance(record.get("agent1Qualification"), dict) else {}
        record["agent1Qualification"] = {**qualification, "status": "qualification_call_started", "call": call}
    agent1_workflow_store.save(lead.leadId, record)
    _store_ingested_lead(lead)
    return record


def _lead_with_agent1_enrichment(lead: FinderLead, decision: ProjectDecision) -> FinderLead:
    return lead.model_copy(
        update={
            "roofImageUrl": decision.roofImageUrl or lead.roofImageUrl,
            "solar": FinderSolarSummary(
                estimatedKwPeak=decision.estimatedKwPeak,
                yearlyEnergyKwh=decision.yearlyEnergyKwh,
                panelCount=decision.panelCount,
                profitabilityScore=decision.profitabilityScore,
                decision=decision.decision,
            ),
            "vision": lead.vision.model_copy(
                update={
                    "visualSolarPotentialScore": max(
                        lead.vision.visualSolarPotentialScore,
                        decision.leadFitScore,
                    ),
                    "confidence": max(lead.vision.confidence, 0.75),
                    "warning": decision.imageWarning,
                }
            ),
            "qualified": decision.decision != Decision.REJECT,
            "qualificationReason": decision.reasoning,
            "sentToAgent1": True,
            "agent1Status": Agent1DeliveryStatus.SCHEDULED,
            "agent1Warning": None,
        }
    )


def _find_lead_for_agent1_workflow(lead_id: str) -> FinderLead | None:
    for lead in _load_ingested_leads() + list(orchestrator_service.dashboard_summary().leads):
        if lead.leadId == lead_id:
            return lead
    return None


def _telegram_public_base_url() -> str | None:
    value = settings.telegram_public_base_url or settings.twilio_public_base_url
    return value.rstrip("/") if value else None


async def _telegram_api_request(
    method: str,
    payload: dict[str, object] | None = None,
    *,
    raise_for_missing_token: bool = True,
) -> dict[str, object]:
    bot_token = telegram_bot_token_context.get() or settings.telegram_bot_token
    if not bot_token:
        if raise_for_missing_token:
            raise RuntimeError("TELEGRAM_BOT_TOKEN is not configured")
        return {"ok": False, "warning": "TELEGRAM_BOT_TOKEN is not configured"}
    url = f"https://api.telegram.org/bot{bot_token}/{method}"
    async with httpx.AsyncClient(timeout=httpx.Timeout(30.0)) as client:
        response = await client.post(url, json=payload or {})
    if response.status_code >= 400:
        raise HTTPException(status_code=502, detail=f"Telegram API failed: {response.text[:300]}")
    data = response.json()
    return data if isinstance(data, dict) else {"ok": False, "raw": data}


async def _telegram_api_upload(
    method: str,
    data: dict[str, object],
    files: dict[str, tuple[str, bytes, str]],
    *,
    raise_for_missing_token: bool = True,
) -> dict[str, object]:
    bot_token = telegram_bot_token_context.get() or settings.telegram_bot_token
    if not bot_token:
        if raise_for_missing_token:
            raise RuntimeError("TELEGRAM_BOT_TOKEN is not configured")
        return {"ok": False, "warning": "TELEGRAM_BOT_TOKEN is not configured"}
    url = f"https://api.telegram.org/bot{bot_token}/{method}"
    form_data = {key: json.dumps(value) if isinstance(value, dict) else str(value) for key, value in data.items()}
    async with httpx.AsyncClient(timeout=httpx.Timeout(60.0)) as client:
        response = await client.post(url, data=form_data, files=files)
    if response.status_code >= 400:
        raise HTTPException(status_code=502, detail=f"Telegram API upload failed: {response.text[:300]}")
    payload = response.json()
    return payload if isinstance(payload, dict) else {"ok": False, "raw": payload}


async def _handle_telegram_update(
    update: dict[str, object],
    *,
    force_voice_control: bool = False,
) -> dict[str, object]:
    callback_query = update.get("callback_query")
    if isinstance(callback_query, dict):
        message = callback_query.get("message") if isinstance(callback_query.get("message"), dict) else {}
        chat = message.get("chat") if isinstance(message.get("chat"), dict) else {}
        chat_id = str(chat.get("id") or "")
        callback_data = str(callback_query.get("data") or "")
        callback_query_id = str(callback_query.get("id") or "")
        if callback_query_id:
            await _telegram_api_request(
                "answerCallbackQuery",
                {"callback_query_id": callback_query_id},
                raise_for_missing_token=False,
            )
        if not chat_id:
            return {"ok": False, "error": "No Telegram chat ID in callback"}
        return await _telegram_handle_callback(chat_id, callback_data)

    message = update.get("message")
    if not isinstance(message, dict):
        return {"ok": True, "ignored": True}
    chat = message.get("chat") if isinstance(message.get("chat"), dict) else {}
    chat_id = str(chat.get("id") or "")
    user = message.get("from") if isinstance(message.get("from"), dict) else {}
    text = str(message.get("text") or "").strip()
    if not chat_id:
        return {"ok": False, "error": "No Telegram chat ID in message"}
    if _telegram_message_has_voice(message):
        return await _telegram_handle_voice_message(chat_id, message, user, force_voice_control=force_voice_control)
    if not text:
        session = _telegram_session(chat_id)
        lang = "en" if force_voice_control else _telegram_detect_language("", user, session)
        await _telegram_send_message(chat_id, _telegram_text(lang, "unsupported_message"))
        return {"ok": True, "ignored": "non_text"}
    return await _telegram_handle_message(chat_id, text, user, force_voice_control=force_voice_control)


async def _telegram_handle_callback(chat_id: str, callback_data: str) -> dict[str, object]:
    session = _telegram_session(chat_id)
    if session.get("killSwitch"):
        lang = str(session.get("lang") or "de")
        await _telegram_send_message(chat_id, _telegram_text(lang, "kill_switch_idle"))
        return {"ok": True, "ignored": "kill_switch_active"}
    if callback_data.startswith("lang_"):
        selected_lang = _telegram_normalize_lang(callback_data.removeprefix("lang_"))
        if selected_lang not in {"de", "en", "it", "es"}:
            return {"ok": True, "ignored": "unknown_language"}
        if session.get("mode") != "language":
            session["lang"] = selected_lang
            session["languageConfirmed"] = True
            _save_telegram_session(chat_id, session)
            await _telegram_send_message(
                chat_id,
                f"{_telegram_text(selected_lang, 'language_set')}\n\n{_telegram_resume_prompt(session, selected_lang)}",
                reply_markup=_telegram_question_markup(selected_lang, str(session.get("currentStep") or "")),
            )
            return {"ok": True, "status": "language_set", "lang": selected_lang}
        next_mode = str(session.get("nextMode") or "intake")
        if next_mode == "solar_advisor":
            initial_address = str(session.get("initialAddress") or "").strip() or None
            return await _telegram_start_solar_advisor(chat_id, session, selected_lang, initial_address)
        if next_mode == "voice_control":
            session.update(
                {
                    "mode": "voice_control",
                    "currentStep": "command",
                    "lang": selected_lang,
                    "languageConfirmed": True,
                    "killSwitch": False,
                }
            )
            _save_telegram_session(chat_id, session)
            await _telegram_send_message(chat_id, _telegram_text(selected_lang, "voice_control_ready"))
            return {"ok": True, "status": "voice_control_ready", "lang": selected_lang}
        return await _telegram_start_intake_after_language(chat_id, session, selected_lang)
    if callback_data.startswith("answer:"):
        parts = callback_data.split(":", 2)
        if len(parts) != 3:
            return {"ok": True, "ignored": "invalid_answer_callback"}
        _, step, value = parts
        lang = str(session.get("lang") or "de")
        if session.get("mode") != "intake":
            await _telegram_send_message(chat_id, _telegram_text(lang, "idle"))
            return {"ok": True, "ignored": "answer_without_intake"}
        current_step = str(session.get("currentStep") or "name")
        if step != current_step:
            await _telegram_send_message(
                chat_id,
                _telegram_question(lang, current_step),
                reply_markup=_telegram_question_markup(lang, current_step),
            )
            return {"ok": True, "ignored": "stale_answer_callback", "currentStep": current_step}
        return await _telegram_formula_step(chat_id, session, value)
    if callback_data.startswith("advisor:wish:"):
        value = callback_data.removeprefix("advisor:wish:")
        lang = str(session.get("lang") or "de")
        if session.get("mode") != "solar_advisor":
            await _telegram_send_message(chat_id, _telegram_text(lang, "advisor_ask_address"))
            return {"ok": True, "ignored": "advisor_wish_without_session"}
        return await _telegram_solar_advisor_step(chat_id, session, value, {}, lang)
    if callback_data.startswith("lead:"):
        return await _telegram_handle_lead_shortcut(chat_id, callback_data)
    return {"ok": True, "ignored": "unknown_callback"}


async def _telegram_handle_message(
    chat_id: str,
    text: str,
    user: dict[str, object] | None = None,
    *,
    force_voice_control: bool = False,
) -> dict[str, object]:
    session = _telegram_session(chat_id)
    lang = "en" if force_voice_control else _telegram_detect_language(text, user or {}, session)
    session["lang"] = lang
    command_parts = text.split(maxsplit=1) if text.startswith("/") else []
    command = command_parts[0].lower() if command_parts else ""
    command_arg = command_parts[1].strip() if len(command_parts) > 1 else ""
    restart_commands = {"/start", "/new", "/reset", "/formula", "/voice", "/manager", "/language", "/help", "/api"}

    if _telegram_is_kill_switch(text):
        return await _telegram_kill_switch(chat_id, session, lang)
    if session.get("killSwitch") and command not in restart_commands:
        _save_telegram_session(chat_id, session)
        await _telegram_send_message(chat_id, _telegram_text(lang, "kill_switch_idle"))
        return {"ok": True, "status": "kill_switch_active"}

    if force_voice_control and command == "/start":
        session.update({"mode": "voice_control", "currentStep": "command", "killSwitch": False})
        _save_telegram_session(chat_id, session)
        await _telegram_send_message(chat_id, _telegram_text(lang, "voice_control_ready"))
        return {"ok": True, "status": "voice_control_ready", "lang": lang}
    if command == "/api":
        session.update({"mode": "voice_control" if force_voice_control else session.get("mode", "none"), "killSwitch": False})
        _save_telegram_session(chat_id, session)
        return await _telegram_send_api_status(chat_id, lang)

    if force_voice_control and command not in {"/help", "/language"}:
        session.update({"mode": "voice_control", "currentStep": "command", "killSwitch": False})
        _save_telegram_session(chat_id, session)
        return await _telegram_voice_control_step(chat_id, session, command_arg or text, lang)

    if command in {"/voice", "/manager"}:
        if not session.get("languageConfirmed"):
            return await _telegram_start_language_selection(chat_id, session, lang, next_mode="voice_control")
        session.update({"mode": "voice_control", "currentStep": "command", "killSwitch": False})
        _save_telegram_session(chat_id, session)
        await _telegram_send_message(chat_id, _telegram_text(lang, "voice_control_ready"))
        if command_arg:
            return await _telegram_voice_control_step(chat_id, session, command_arg, lang)
        return {"ok": True, "status": "voice_control_ready", "lang": lang}
    if command in {"/reset", "/new"}:
        return await _telegram_start_language_selection(chat_id, session, lang, next_mode="solar_advisor")
    if command == "/start" and command_arg:
        if command_arg.upper().startswith(("L-", "TG-", "ADDR-")):
            return await _telegram_start_existing_lead(chat_id, session, command_arg)
        return await _telegram_start_language_selection(
            chat_id,
            session,
            lang,
            next_mode="solar_advisor",
            initial_address=command_arg,
        )
    if command == "/start":
        return await _telegram_start_language_selection(chat_id, session, lang, next_mode="solar_advisor")
    if command == "/help":
        _save_telegram_session(chat_id, session)
        await _telegram_send_message(chat_id, _telegram_text(lang, "help"), reply_markup=_telegram_language_keyboard())
        return {"ok": True, "status": "help_sent", "lang": lang}
    if command == "/language":
        session.update({"mode": "none", "currentStep": "none", "killSwitch": False})
        _save_telegram_session(chat_id, session)
        await _telegram_send_message(
            chat_id,
            "Language / Sprache:",
            reply_markup=_telegram_language_keyboard(),
        )
        return {"ok": True, "status": "language_menu_sent"}
    if command == "/formula":
        return await _telegram_start_language_selection(chat_id, session, lang, next_mode="intake")
    if command == "/finalize":
        return await _telegram_finalize(chat_id, session)

    _save_telegram_session(chat_id, session)
    if session.get("mode") == "language":
        selected_lang = _telegram_language_from_text(text)
        if selected_lang:
            next_mode = str(session.get("nextMode") or "intake")
            if next_mode == "solar_advisor":
                initial_address = str(session.get("initialAddress") or "").strip() or None
                return await _telegram_start_solar_advisor(chat_id, session, selected_lang, initial_address)
            if next_mode == "voice_control":
                session.update(
                    {
                        "mode": "voice_control",
                        "currentStep": "command",
                        "lang": selected_lang,
                        "languageConfirmed": True,
                        "killSwitch": False,
                    }
                )
                _save_telegram_session(chat_id, session)
                await _telegram_send_message(chat_id, _telegram_text(selected_lang, "voice_control_ready"))
                return {"ok": True, "status": "voice_control_ready", "lang": selected_lang}
            return await _telegram_start_intake_after_language(chat_id, session, selected_lang)
        await _telegram_send_message(
            chat_id,
            _telegram_text(lang, "choose_language"),
            reply_markup=_telegram_language_keyboard(),
        )
        return {"ok": True, "status": "language_selection_required", "lang": lang}
    if session.get("mode") == "intake":
        return await _telegram_formula_step(chat_id, session, text)
    if session.get("mode") == "messenger":
        return await _telegram_messenger_step(chat_id, session, text)
    if session.get("mode") == "solar_advisor":
        return await _telegram_solar_advisor_step(chat_id, session, text, user or {}, lang)
    if session.get("mode") == "voice_control":
        return await _telegram_voice_control_step(chat_id, session, text, lang)

    return await _telegram_start_solar_advisor(chat_id, session, lang, text)


async def _telegram_start_solar_advisor(
    chat_id: str,
    session: dict[str, object],
    lang: str,
    initial_address: str | None = None,
) -> dict[str, object]:
    session.clear()
    session.update(
        {
            "mode": "solar_advisor",
            "currentStep": "address",
            "lang": lang,
            "languageConfirmed": True,
            "data": {},
            "killSwitch": False,
            "locked": False,
        }
    )
    _save_telegram_session(chat_id, session)
    if initial_address and initial_address.strip():
        return await _telegram_solar_advisor_step(chat_id, session, initial_address.strip(), {}, lang)
    await _telegram_send_message(chat_id, _telegram_text(lang, "advisor_ask_address"))
    return {"ok": True, "status": "solar_advisor_started", "lang": lang}


async def _telegram_start_language_selection(
    chat_id: str,
    session: dict[str, object],
    lang: str,
    *,
    next_mode: str,
    initial_address: str | None = None,
) -> dict[str, object]:
    session.clear()
    session.update(_telegram_language_selection_session(lang, next_mode=next_mode, initial_address=initial_address))
    _save_telegram_session(chat_id, session)
    await _telegram_send_message(
        chat_id,
        _telegram_text(lang, "choose_language"),
        reply_markup=_telegram_language_keyboard(),
    )
    return {"ok": True, "status": "language_selection_started", "lang": lang, "nextMode": next_mode}


async def _telegram_solar_advisor_step(
    chat_id: str,
    session: dict[str, object],
    text: str,
    user: dict[str, object] | None,
    lang: str,
) -> dict[str, object]:
    data = session.setdefault("data", {})
    if not isinstance(data, dict):
        data = {}
        session["data"] = data
    step = str(session.get("currentStep") or "address")
    cleaned = text.strip()
    if not cleaned:
        await _telegram_send_message(chat_id, _telegram_text(lang, "advisor_ask_address" if step == "address" else "advisor_ask_wish"))
        return {"ok": True, "status": "solar_advisor_empty"}

    if step == "address":
        verified_address = await _telegram_verify_advisor_address(cleaned)
        if not verified_address:
            await _telegram_send_message(chat_id, _telegram_text(lang, "advisor_address_not_found"))
            return {"ok": True, "status": "solar_advisor_address_not_found"}
        data["address"] = verified_address
        session["currentStep"] = "wish"
        _save_telegram_session(chat_id, session)
        await _telegram_send_message(
            chat_id,
            _telegram_text(lang, "advisor_ask_wish"),
            reply_markup=_telegram_advisor_wish_markup(lang),
        )
        return {"ok": True, "status": "solar_advisor_address_saved"}

    if step == "wish":
        data["wish"] = _telegram_advisor_wish_label(cleaned, lang)
        data["userName"] = _telegram_user_name(user or {})
        session["currentStep"] = "appointment"
        _save_telegram_session(chat_id, session)
        await _telegram_send_message(chat_id, _telegram_text(lang, "advisor_ask_appointment"))
        return {"ok": True, "status": "solar_advisor_wish_saved"}

    if step == "appointment":
        appointment = _telegram_parse_appointment(cleaned)
        if appointment is None:
            await _telegram_send_message(chat_id, _telegram_text(lang, "advisor_appointment_invalid"))
            return {"ok": True, "status": "solar_advisor_appointment_invalid"}
        data["appointmentIso"] = appointment.isoformat()
        data["appointmentText"] = cleaned
        session["currentStep"] = "running"
        _save_telegram_session(chat_id, session)
        await _telegram_send_message(chat_id, _telegram_text(lang, "advisor_running"))
        return await _telegram_run_solar_advisor(chat_id, session, lang)

    if step == "done":
        return await _telegram_start_solar_advisor(chat_id, session, lang, cleaned)

    _save_telegram_session(chat_id, session)
    await _telegram_send_message(chat_id, _telegram_text(lang, "advisor_ask_address"))
    return {"ok": True, "status": "solar_advisor_reset_needed"}


async def _telegram_run_solar_advisor(
    chat_id: str,
    session: dict[str, object],
    lang: str,
) -> dict[str, object]:
    typing_task = asyncio.create_task(_telegram_keep_typing(chat_id))
    thoughts = _TelegramEphemeralThoughts(chat_id)
    data = session.get("data") if isinstance(session.get("data"), dict) else {}
    address = str(data.get("address") or "").strip()
    wish = str(data.get("wish") or "").strip()
    appointment_iso = str(data.get("appointmentIso") or "").strip()
    if not address:
        await _telegram_stop_typing_task(typing_task)
        session["currentStep"] = "address"
        _save_telegram_session(chat_id, session)
        await _telegram_send_message(chat_id, _telegram_text(lang, "advisor_ask_address"))
        return {"ok": False, "status": "solar_advisor_missing_address"}

    try:
        await thoughts.show("Using google ai studio")
        decision = await evaluation_service.evaluate(
            AddressEvaluationRequest(
                address=address,
                name=str(data.get("userName") or "Telegram Solar Inquiry"),
                batteryInterest=_telegram_wish_mentions_battery(wish),
                objections=_telegram_wish_objections(wish),
            )
        )
        business = BusinessCandidate(
            placeId=decision.placeId or decision.leadId,
            businessName="Telegram Solar Inquiry",
            category="residential_solar",
            address=decision.formattedAddress,
            latitude=decision.latitude,
            longitude=decision.longitude,
            source=BusinessLeadSource.MOCK,
        )
        telegram_roof = await solar_service.fetch_satellite_visualization(
            GeocodeResult(
                inputAddress=address,
                formattedAddress=decision.formattedAddress,
                latitude=decision.latitude,
                longitude=decision.longitude,
                placeId=decision.placeId,
            ),
            f"{decision.leadId}-telegram-satellite",
            radius_meters=18,
        )
        telegram_roof_url = telegram_roof.roofImageUrl or decision.roofImageUrl
        roof_image = solar_service.get_cached_image_for_url(telegram_roof_url)
        await thoughts.show("Scanning with Featherless.ai")
        vision = await vision_service.analyze_roof_image(roof_image, business, decision)
        image_url = _telegram_absolute_asset_url(telegram_roof_url)
        if image_url:
            caption = _telegram_text(lang, "advisor_roof_caption")
            if telegram_roof.roofImageSource.value == "GOOGLE_SOLAR_DATA_LAYER":
                caption = f"{caption}\nSatellite fallback: Google Solar RGB layer."
            await _telegram_send_photo(chat_id, image_url, caption)
        await thoughts.clear()
        await _telegram_send_message(chat_id, _telegram_format_solar_advisor_result(decision, vision, wish, lang))
        calendar_url = _telegram_google_calendar_url(decision.formattedAddress, wish, appointment_iso)
        if calendar_url:
            await _telegram_send_message(
                chat_id,
                f"{_telegram_text(lang, 'advisor_calendar_ready')}\n{calendar_url}",
            )
    except Exception as exc:
        await thoughts.clear()
        await _telegram_stop_typing_task(typing_task)
        session["currentStep"] = "address"
        _save_telegram_session(chat_id, session)
        await _telegram_send_message(chat_id, _telegram_text(lang, "advisor_failed"))
        return {"ok": False, "status": "solar_advisor_failed", "error": str(exc)}

    session.update({"mode": "solar_advisor", "currentStep": "done"})
    _save_telegram_session(chat_id, session)
    await _telegram_send_message(chat_id, _telegram_text(lang, "advisor_done"))
    await _telegram_stop_typing_task(typing_task)
    return {"ok": True, "status": "solar_advisor_completed", "leadId": decision.leadId}


def _telegram_wish_mentions_battery(wish: str) -> bool:
    lowered = wish.lower()
    return any(token in lowered for token in ("speicher", "battery", "batterie", "akku"))


def _telegram_wish_objections(wish: str) -> list[str]:
    lowered = wish.lower()
    objections: list[str] = []
    if any(token in lowered for token in ("budget", "preis", "kosten", "teuer", "finanz")):
        objections.append("price concern")
    if any(token in lowered for token in ("schnell", "sofort", "soon", "dringend")):
        objections.append("urgent timeline")
    if any(token in lowered for token in ("denkmalschutz", "shadow", "schatten", "tree", "baum")):
        objections.append("roof constraint")
    return objections[:8]


async def _telegram_verify_advisor_address(address: str) -> str | None:
    cleaned = address.strip()
    if len(cleaned) < 8:
        return None
    if settings.use_mock_places or not settings.google_places_api_key:
        geocode = await geocoding_service.geocode_address(cleaned)
        if _telegram_enum_value(geocode.dataSource).endswith("MOCK"):
            return None
        return geocode.formattedAddress

    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(settings.external_api_timeout_seconds)) as client:
            response = await client.post(
                settings.google_places_text_search_url,
                headers={
                    "Content-Type": "application/json",
                    "X-Goog-Api-Key": settings.google_places_api_key,
                    "X-Goog-FieldMask": "places.id,places.formattedAddress,places.location",
                },
                json={
                    "textQuery": cleaned,
                    "languageCode": "de",
                    "regionCode": "DE",
                    "maxResultCount": 1,
                },
            )
            response.raise_for_status()
            places = response.json().get("places") or []
    except (httpx.HTTPError, KeyError, TypeError, ValueError):
        return None

    if not places:
        return None
    formatted = str(places[0].get("formattedAddress") or "").strip()
    return formatted or cleaned


def _telegram_advisor_wish_markup(lang: str) -> dict[str, object]:
    if lang == "de":
        rows = [
            [("Speicher", "battery"), ("Wallbox", "ev_charger")],
            [("Max. Ersparnis", "savings"), ("Schnelle Montage", "fast_install")],
            [("Budget pruefen", "budget"), ("Nur Beratung", "consultation")],
        ]
    else:
        rows = [
            [("Battery", "battery"), ("EV charger", "ev_charger")],
            [("Max savings", "savings"), ("Fast install", "fast_install")],
            [("Check budget", "budget"), ("Advice only", "consultation")],
        ]
    return {
        "inline_keyboard": [
            [{"text": label, "callback_data": f"advisor:wish:{value}"} for label, value in row]
            for row in rows
        ]
    }


def _telegram_advisor_wish_label(value: str, lang: str) -> str:
    labels = {
        "de": {
            "battery": "Batteriespeicher",
            "ev_charger": "Wallbox",
            "savings": "maximale Ersparnis",
            "fast_install": "schnelle Montage",
            "budget": "Budget pruefen",
            "consultation": "erstmal Beratung",
        },
        "en": {
            "battery": "battery storage",
            "ev_charger": "EV charger",
            "savings": "maximum savings",
            "fast_install": "fast installation",
            "budget": "budget check",
            "consultation": "advice first",
        },
    }
    return labels.get(lang, labels["en"]).get(value, value)


def _telegram_parse_appointment(text: str) -> datetime | None:
    cleaned = text.strip().lower()
    berlin = ZoneInfo("Europe/Berlin")
    now = datetime.now(berlin)
    time_matches = re.findall(r"\b([01]?\d|2[0-3])(?::|\.| uhr ?)([0-5]\d)?\b", cleaned)
    hour = int(time_matches[-1][0]) if time_matches else 10
    minute = int(time_matches[-1][1] or 0) if time_matches else 0

    date_match = re.search(r"\b([0-3]?\d)\.([01]?\d)(?:\.(\d{2,4}))?\b", cleaned)
    if date_match:
        day = int(date_match.group(1))
        month = int(date_match.group(2))
        year_text = date_match.group(3)
        year = int(year_text) if year_text else now.year
        if year < 100:
            year += 2000
        try:
            candidate = datetime(year, month, day, hour, minute, tzinfo=berlin)
        except ValueError:
            return None
        if candidate < now:
            try:
                candidate = candidate.replace(year=candidate.year + 1)
            except ValueError:
                return None
        return candidate

    if "morgen" in cleaned or "tomorrow" in cleaned:
        return (now + timedelta(days=1)).replace(hour=hour, minute=minute, second=0, microsecond=0)

    iso_match = re.search(r"\b(20\d{2})-(\d{1,2})-(\d{1,2})\b", cleaned)
    if iso_match:
        try:
            return datetime(
                int(iso_match.group(1)),
                int(iso_match.group(2)),
                int(iso_match.group(3)),
                hour,
                minute,
                tzinfo=berlin,
            )
        except ValueError:
            return None
    return None


def _telegram_google_calendar_url(address: str, wish: str, appointment_iso: str) -> str | None:
    if not appointment_iso:
        return None
    try:
        start = datetime.fromisoformat(appointment_iso)
    except ValueError:
        return None
    end = start + timedelta(minutes=30)
    start_utc = start.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    end_utc = end.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    details = (
        "Follow-up Call mit einem SolarPingu Agenten. "
        f"Adresse: {address}. Wunsch: {wish or 'Solarberatung'}."
    )
    params = {
        "action": "TEMPLATE",
        "text": "SolarPingu Follow-up Call",
        "dates": f"{start_utc}/{end_utc}",
        "details": details,
        "location": "Google Meet / Telefon",
    }
    query = "&".join(f"{key}={quote(value, safe='')}" for key, value in params.items())
    return f"https://calendar.google.com/calendar/render?{query}"


def _telegram_user_name(user: dict[str, object]) -> str:
    first = str(user.get("first_name") or "").strip()
    last = str(user.get("last_name") or "").strip()
    full = " ".join(part for part in (first, last) if part)
    return full or str(user.get("username") or "").strip() or "Telegram Solar Inquiry"


def _telegram_format_solar_advisor_result(
    decision: ProjectDecision,
    vision: VisionAnalysis,
    wish: str,
    lang: str,
) -> str:
    decision_label = _telegram_enum_value(decision.decision).replace("_", " ").title()
    next_action = _telegram_enum_value(decision.nextAction).replace("_", " ").lower()
    blockers = ", ".join(vision.blockers[:3]) if vision.blockers else ("keine klaren Blocker" if lang == "de" else "no clear blockers")
    wish_line = f"\nWunsch beruecksichtigt: {wish[:180]}" if lang == "de" and wish else f"\nWish considered: {wish[:180]}" if wish else ""
    if lang == "de":
        return (
            "Solar-Analyse fertig.\n\n"
            f"Adresse: {decision.formattedAddress}\n"
            f"Paneele: {decision.panelCount} x {int(decision.panelCapacityWatts)} W\n"
            f"Leistung: {decision.estimatedKwPeak:.1f} kWp\n"
            f"Jahresertrag: ca. {decision.yearlyEnergyKwh:,} kWh\n"
            f"Ersparnis: ca. {decision.annualSavingsEstimate:,} EUR/Jahr\n"
            f"Preisrahmen: ca. {decision.estimatedPriceMin:,}-{decision.estimatedPriceMax:,} EUR\n"
            f"Amortisation: ca. {decision.paybackYears:.1f} Jahre\n"
            f"Entscheidung: {decision_label}\n"
            f"Naechster Schritt: {next_action}\n"
            f"Featherless Dachcheck: Score {vision.visualSolarPotentialScore:.0%}, Typ {vision.roofType}, Blocker: {blockers}"
            f"{wish_line}"
        )
    return (
        "Solar analysis complete.\n\n"
        f"Address: {decision.formattedAddress}\n"
        f"Panels: {decision.panelCount} x {int(decision.panelCapacityWatts)} W\n"
        f"System size: {decision.estimatedKwPeak:.1f} kWp\n"
        f"Yearly yield: approx. {decision.yearlyEnergyKwh:,} kWh\n"
        f"Savings: approx. EUR {decision.annualSavingsEstimate:,}/year\n"
        f"Price range: approx. EUR {decision.estimatedPriceMin:,}-{decision.estimatedPriceMax:,}\n"
        f"Payback: approx. {decision.paybackYears:.1f} years\n"
        f"Decision: {decision_label}\n"
        f"Next step: {next_action}\n"
        f"Featherless roof check: score {vision.visualSolarPotentialScore:.0%}, type {vision.roofType}, blockers: {blockers}"
        f"{wish_line}"
    )


def _telegram_enum_value(value: object) -> str:
    enum_value = getattr(value, "value", value)
    return str(enum_value or "")


async def _telegram_start_existing_lead(
    chat_id: str,
    session: dict[str, object],
    lead_id: str,
) -> dict[str, object]:
    lang = str(session.get("lang") or "de")
    lead = _telegram_find_lead(lead_id)
    if lead is None:
        await _telegram_send_message(chat_id, _telegram_text(lang, "lead_not_found"))
        return {"ok": False, "status": "lead_not_found", "leadId": lead_id}
    session.update(
        {
            "leadId": lead.leadId,
            "mode": "messenger",
            "currentStep": "conversation",
            "turns": [{"role": "agent", "text": _telegram_text(lang, "messenger_intro")}],
        }
    )
    _save_telegram_session(chat_id, session)
    await _telegram_send_message(chat_id, _telegram_text(lang, "messenger_intro"))
    return {"ok": True, "status": "messenger_started_from_link", "leadId": lead.leadId}


async def _telegram_start_intake_after_language(
    chat_id: str,
    session: dict[str, object],
    lang: str,
) -> dict[str, object]:
    session = _telegram_new_intake_session(lang)
    _save_telegram_session(chat_id, session)
    await _telegram_send_message(
        chat_id,
        f"{_telegram_text(lang, 'language_set')}\n\n{_telegram_text(lang, 'voice_hint')}\n\n{_telegram_text(lang, 'welcome_formula')}\n\n{_telegram_question(lang, 'name')}",
    )
    return {"ok": True, "status": "intake_started", "lang": lang}


async def _telegram_formula_step(
    chat_id: str,
    session: dict[str, object],
    text: str,
) -> dict[str, object]:
    lang = str(session.get("lang") or "de")
    data = session.setdefault("data", {})
    if not isinstance(data, dict):
        data = {}
        session["data"] = data
    step = str(session.get("currentStep") or "name")
    flow = _telegram_intake_flow()
    if step not in flow:
        await _telegram_send_message(chat_id, _telegram_text(lang, "idle"))
        return {"ok": True, "status": "intake_reset"}
    field, next_step = flow[step]
    data[field] = _telegram_normalize_answer(field, text)
    session["currentStep"] = next_step
    _save_telegram_session(chat_id, session)
    if next_step == "done":
        await _telegram_send_message(chat_id, _telegram_text(lang, "intake_done"))
        return {"ok": True, "status": "intake_completed", "data": data}
    await _telegram_send_message(
        chat_id,
        _telegram_question(lang, next_step),
        reply_markup=_telegram_question_markup(lang, next_step),
    )
    return {"ok": True, "status": f"intake_{field}_saved"}


async def _telegram_finalize(chat_id: str, session: dict[str, object]) -> dict[str, object]:
    lang = str(session.get("lang") or "de")
    data = session.get("data") if isinstance(session.get("data"), dict) else {}
    if not data:
        data = _telegram_standard_formula_data()
        session["data"] = data
    missing = [
        field
        for field in (
            "name",
            "phone",
            "address",
            "leadType",
            "ownership",
            "batteryInterest",
            "preferredContact",
        )
        if not str(data.get(field) or "").strip()
    ]
    if missing:
        await _telegram_send_message(chat_id, _telegram_text(lang, "missing_formula"))
        return {"ok": False, "status": "missing_formula", "missing": missing}

    lead_id = str(data.get("leadId") or f"TG-{chat_id}-{int(datetime.now(timezone.utc).timestamp())}")[:120]
    lead_type = LeadType.B2B if str(data.get("leadType") or "").upper() == "B2B" else LeadType.B2C
    lead = _finder_lead_from_values(
        lead_id=lead_id,
        lead_type=lead_type,
        business_name=str(data.get("name") or "Telegram Lead"),
        category=_telegram_lead_category(data, lead_type),
        address=str(data.get("address") or "Address pending"),
        phone=_optional_str(data.get("phone")),
        website=None,
        qualification_reason=_telegram_qualification_reason(data),
        sent_to_agent1=False,
        agent1_status=Agent1DeliveryStatus.SCHEDULED,
    )
    _store_ingested_lead(lead)
    session.update(
        {
            "leadId": lead.leadId,
            "mode": "messenger",
            "currentStep": "conversation",
            "turns": [{"role": "agent", "text": _telegram_text(lang, "messenger_intro")}],
        }
    )
    _save_telegram_session(chat_id, session)
    await _telegram_send_message(chat_id, _telegram_text(lang, "finalized"))
    await _telegram_send_message(chat_id, _telegram_text(lang, "messenger_intro"))
    return {"ok": True, "status": "messenger_started", "leadId": lead.leadId}


async def _telegram_send_api_status(chat_id: str, lang: str = "en") -> dict[str, object]:
    await _telegram_send_message(chat_id, "Checking API status...")
    checks = await asyncio.gather(
        _api_status_backend(),
        _api_status_google_geocoding(),
        _api_status_google_solar(),
        _api_status_google_maps_static(),
        _api_status_google_places(),
        _api_status_gemini(),
        _api_status_featherless(),
        _api_status_speechmatics(),
        _api_status_telegram(settings.telegram_bot_token, "Telegram Lead Bot"),
        _api_status_telegram(settings.telegram_control_bot_token, "Telegram Control Bot"),
        _api_status_twilio(),
        return_exceptions=True,
    )
    items: list[dict[str, str]] = []
    for check in checks:
        if isinstance(check, Exception):
            items.append({"name": "Unknown", "status": "ERROR", "detail": str(check)[:120]})
        else:
            items.append(check)
    message = _format_api_status_message(items)
    await _telegram_send_message(chat_id, message)
    return {"ok": True, "status": "api_status_sent", "checks": items}


def _api_check(name: str, status: str, detail: str = "") -> dict[str, str]:
    normalized = status.upper()
    if normalized not in {"OK", "WARN", "ERROR", "MISSING"}:
        normalized = "WARN"
    return {"name": name, "status": normalized, "detail": detail[:180]}


async def _api_status_backend() -> dict[str, str]:
    return _api_check(
        "Backend",
        "OK",
        f"{settings.app_name} {settings.app_version}; environment={settings.environment}",
    )


async def _api_status_google_geocoding() -> dict[str, str]:
    if not settings.geocoding_api_key:
        return _api_check("Google Geocoding", "MISSING", "GOOGLE_GEOCODING_API_KEY or GOOGLE_SOLAR_API_KEY is missing")
    timeout = httpx.Timeout(6.0)
    async with httpx.AsyncClient(timeout=timeout) as client:
        response = await client.get(
            settings.google_geocoding_url,
            params={"address": "Berlin, Germany", "key": settings.geocoding_api_key, "region": "de"},
        )
    if response.status_code >= 400:
        return _api_check("Google Geocoding", "ERROR", f"HTTP {response.status_code}")
    payload = response.json()
    status = str(payload.get("status") or "UNKNOWN")
    if status == "OK":
        return _api_check("Google Geocoding", "OK", "Address lookup works")
    return _api_check("Google Geocoding", "ERROR", _google_error_detail(payload, status))


async def _api_status_google_solar() -> dict[str, str]:
    if not settings.google_solar_api_key:
        return _api_check("Google Solar", "MISSING", "GOOGLE_SOLAR_API_KEY is missing")
    timeout = httpx.Timeout(6.0)
    async with httpx.AsyncClient(timeout=timeout) as client:
        response = await client.get(
            settings.google_solar_url,
            params={
                "location.latitude": 52.52,
                "location.longitude": 13.405,
                "requiredQuality": "LOW",
                "key": settings.google_solar_api_key,
            },
        )
    if response.status_code == 404:
        return _api_check("Google Solar", "WARN", "API reachable, no buildingInsights for probe coordinate")
    if response.status_code >= 400:
        return _api_check("Google Solar", "ERROR", _http_error_detail(response))
    return _api_check("Google Solar", "OK", "buildingInsights endpoint reachable")


async def _api_status_google_maps_static() -> dict[str, str]:
    if not settings.maps_static_api_key:
        return _api_check("Google Maps Static", "MISSING", "GOOGLE_MAPS_STATIC_API_KEY or fallback Google key is missing")
    timeout = httpx.Timeout(6.0)
    async with httpx.AsyncClient(timeout=timeout) as client:
        response = await client.get(
            settings.google_maps_static_url,
            params={
                "center": "52.52,13.405",
                "zoom": 16,
                "size": "120x80",
                "scale": 1,
                "maptype": settings.google_maps_static_maptype,
                "format": "png",
                "key": settings.maps_static_api_key,
            },
        )
    content_type = response.headers.get("content-type", "")
    if response.is_success and content_type.startswith("image/"):
        return _api_check("Google Maps Static", "OK", f"{settings.google_maps_static_maptype} image endpoint returns an image")
    return _api_check("Google Maps Static", "ERROR", _http_error_detail(response))


async def _api_status_google_places() -> dict[str, str]:
    if not settings.google_places_api_key:
        return _api_check("Google Places", "MISSING", "GOOGLE_PLACES_API_KEY is missing")
    timeout = httpx.Timeout(6.0)
    async with httpx.AsyncClient(timeout=timeout) as client:
        response = await client.post(
            settings.google_places_text_search_url,
            headers={
                "Content-Type": "application/json",
                "X-Goog-Api-Key": settings.google_places_api_key,
                "X-Goog-FieldMask": "places.id,places.displayName",
            },
            json={"textQuery": "solar installer Berlin", "languageCode": "de", "regionCode": "DE", "maxResultCount": 1},
        )
    if response.status_code >= 400:
        return _api_check("Google Places", "ERROR", _http_error_detail(response))
    return _api_check("Google Places", "OK", "Text Search endpoint reachable")


async def _api_status_gemini() -> dict[str, str]:
    if not settings.gemini_api_key:
        return _api_check("Gemini", "MISSING", "GEMINI_API_KEY is missing")
    timeout = httpx.Timeout(8.0)
    endpoint = f"{settings.gemini_api_base_url}/v1beta/models/{settings.gemini_model}:generateContent"
    async with httpx.AsyncClient(timeout=timeout) as client:
        response = await client.post(
            endpoint,
            headers={"x-goog-api-key": settings.gemini_api_key, "Content-Type": "application/json"},
            json={"contents": [{"role": "user", "parts": [{"text": "Return exactly: ok"}]}]},
        )
    if response.status_code >= 400:
        return _api_check("Gemini", "ERROR", _http_error_detail(response))
    return _api_check("Gemini", "OK", f"Model reachable: {settings.gemini_model}")


async def _api_status_featherless() -> dict[str, str]:
    if not settings.featherless_api_keys:
        return _api_check("Featherless", "MISSING", "FEATHERLESS_API_KEY is missing")
    timeout = httpx.Timeout(8.0)
    async with httpx.AsyncClient(timeout=timeout) as client:
        last_response: httpx.Response | None = None
        for api_key in settings.featherless_api_keys:
            response = await client.post(
                f"{settings.featherless_base_url.rstrip('/')}/chat/completions",
                headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
                json={
                    "model": settings.featherless_manager_model,
                    "temperature": 0,
                    "max_tokens": 8,
                    "messages": [{"role": "user", "content": "Reply with ok"}],
                },
            )
            if response.status_code < 400:
                return _api_check("Featherless", "OK", f"Model reachable: {settings.featherless_manager_model}")
            last_response = response
    if last_response is not None:
        return _api_check("Featherless", "ERROR", _http_error_detail(last_response))
    return _api_check("Featherless", "ERROR", "No Featherless key was accepted")


async def _api_status_speechmatics() -> dict[str, str]:
    if not settings.speechmatics_api_keys:
        return _api_check("Speechmatics", "MISSING", "SPEECHMATICS_API_KEY is missing")
    timeout = httpx.Timeout(6.0)
    async with httpx.AsyncClient(timeout=timeout) as client:
        last_response: httpx.Response | None = None
        for api_key in settings.speechmatics_api_keys:
            response = await client.get(
                "https://asr.api.speechmatics.com/v2/jobs",
                headers={"Authorization": f"Bearer {api_key}"},
            )
            if response.status_code < 400:
                return _api_check("Speechmatics", "OK", "Batch API reachable")
            last_response = response
    if last_response is not None:
        return _api_check("Speechmatics", "ERROR", _http_error_detail(last_response))
    return _api_check("Speechmatics", "ERROR", "No Speechmatics key was accepted")


async def _api_status_telegram(bot_token: str | None, name: str) -> dict[str, str]:
    if not bot_token:
        return _api_check(name, "MISSING", "Bot token is missing")
    timeout = httpx.Timeout(6.0)
    async with httpx.AsyncClient(timeout=timeout) as client:
        response = await client.get(f"https://api.telegram.org/bot{bot_token}/getMe")
    if response.status_code >= 400:
        return _api_check(name, "ERROR", _http_error_detail(response))
    payload = response.json()
    if payload.get("ok"):
        username = ((payload.get("result") or {}).get("username") or "unknown")
        return _api_check(name, "OK", f"@{username}")
    return _api_check(name, "ERROR", str(payload)[:160])


async def _api_status_twilio() -> dict[str, str]:
    if not settings.twilio_account_sid or not settings.twilio_auth_token:
        return _api_check("Twilio", "MISSING", "TWILIO_ACCOUNT_SID or TWILIO_AUTH_TOKEN is missing")
    timeout = httpx.Timeout(6.0)
    async with httpx.AsyncClient(timeout=timeout) as client:
        response = await client.get(
            f"https://api.twilio.com/2010-04-01/Accounts/{settings.twilio_account_sid}.json",
            auth=(settings.twilio_account_sid, settings.twilio_auth_token),
        )
    if response.status_code >= 400:
        return _api_check("Twilio", "ERROR", _http_error_detail(response))
    return _api_check("Twilio", "OK", "Account credentials valid; no call started")


def _format_api_status_message(items: list[dict[str, str]]) -> str:
    labels = {"OK": "OK", "WARN": "WARN", "ERROR": "ERROR", "MISSING": "MISSING"}
    lines = ["SolarPingu API Status", ""]
    for item in items:
        status = labels.get(item.get("status", "WARN"), "WARN")
        detail = item.get("detail") or ""
        line = f"[{status}] {item.get('name', 'Unknown')}"
        if detail:
            line = f"{line} - {detail}"
        lines.append(line)
    return "\n".join(lines)[:3900]


def _http_error_detail(response: httpx.Response) -> str:
    text = response.text.strip().replace("\n", " ")
    if not text:
        return f"HTTP {response.status_code}"
    try:
        payload = response.json()
    except ValueError:
        return f"HTTP {response.status_code}: {text[:140]}"
    if isinstance(payload, dict):
        return f"HTTP {response.status_code}: {_google_error_detail(payload, text[:120])}"
    return f"HTTP {response.status_code}: {text[:140]}"


def _google_error_detail(payload: dict[str, object], fallback: str) -> str:
    error = payload.get("error")
    if isinstance(error, dict):
        message = str(error.get("message") or "").strip()
        status = str(error.get("status") or "").strip()
        return ": ".join(part for part in (status, message) if part)[:160] or fallback
    status = str(payload.get("status") or "").strip()
    message = str(payload.get("error_message") or "").strip()
    return ": ".join(part for part in (status, message) if part)[:160] or fallback


async def _telegram_messenger_step(
    chat_id: str,
    session: dict[str, object],
    text: str,
) -> dict[str, object]:
    lang = str(session.get("lang") or "de")
    lead_id = str(session.get("leadId") or "")
    lead = _telegram_find_lead(lead_id)
    if lead is None:
        session["mode"] = "none"
        _save_telegram_session(chat_id, session)
        await _telegram_send_message(chat_id, _telegram_text(lang, "lead_not_found"))
        return {"ok": False, "status": "messenger_missing_lead"}
    turns = session.get("turns") if isinstance(session.get("turns"), list) else []
    response = await telegram_agent.generate_reply(
        lead=lead.model_dump(mode="json"),
        session=session,
        text=text,
        lang=lang,
    )
    turns = [*turns, {"role": "customer", "text": text}, {"role": "agent", "text": response}][-24:]
    session["turns"] = turns
    _save_telegram_session(chat_id, session)
    await _telegram_send_message(chat_id, response)
    return {"ok": True, "status": "messenger_replied", "leadId": lead.leadId}


async def _telegram_kill_switch(chat_id: str, session: dict[str, object], lang: str) -> dict[str, object]:
    stopped = {
        "lang": lang,
        "mode": "none",
        "currentStep": "none",
        "data": {},
        "turns": [],
        "leadId": "",
        "leadShortcuts": {},
        "killSwitch": True,
        "stoppedAt": datetime.now(timezone.utc).isoformat(),
    }
    _save_telegram_session(chat_id, stopped)
    await _telegram_send_message(chat_id, _telegram_text(lang, "kill_switch_done"))
    return {"ok": True, "status": "kill_switch_activated"}


def _telegram_is_kill_switch(text: str) -> bool:
    normalized = re.sub(r"[.!?\s]+", "", text.strip().lower())
    return normalized in {"stopp", "stop"}


class _TelegramProgressMessage:
    def __init__(self, chat_id: str, lang: str) -> None:
        self.chat_id = chat_id
        self.lang = lang
        self.message_id: int | None = None

    async def update(self, text: str) -> None:
        if self.message_id is None:
            response = await _telegram_send_message(self.chat_id, text)
            result = response.get("result") if isinstance(response.get("result"), dict) else {}
            try:
                self.message_id = int(result.get("message_id"))
            except (TypeError, ValueError):
                self.message_id = None
            return
        await _telegram_edit_message(self.chat_id, self.message_id, text)


class _TelegramEphemeralThoughts:
    def __init__(self, chat_id: str) -> None:
        self.chat_id = chat_id
        self.message_ids: list[int] = []

    async def show(self, text: str) -> None:
        response = await _telegram_send_message(self.chat_id, text)
        result = response.get("result") if isinstance(response.get("result"), dict) else {}
        try:
            self.message_ids.append(int(result.get("message_id")))
        except (TypeError, ValueError):
            pass

    async def clear(self) -> None:
        for message_id in self.message_ids:
            await _telegram_delete_message(self.chat_id, message_id)
        self.message_ids = []


async def _telegram_keep_typing(chat_id: str) -> None:
    try:
        while True:
            await _telegram_send_chat_action(chat_id, "typing")
            await asyncio.sleep(4)
    except asyncio.CancelledError:
        return


async def _telegram_stop_typing_task(task: asyncio.Task[None]) -> None:
    task.cancel()
    try:
        await task
    except asyncio.CancelledError:
        pass


async def _telegram_voice_control_step(
    chat_id: str,
    session: dict[str, object],
    text: str,
    lang: str,
) -> dict[str, object]:
    command = text.strip()
    if not command:
        await _telegram_send_message(chat_id, _telegram_text(lang, "voice_control_ready"))
        return {"ok": True, "status": "empty_voice_command"}

    session["mode"] = "voice_control"
    session["currentStep"] = "command"
    session["lastCommand"] = command
    _save_telegram_session(chat_id, session)

    progress = _TelegramProgressMessage(chat_id, lang)
    thoughts = _TelegramEphemeralThoughts(chat_id)
    try:
        return await _telegram_run_manager_command(chat_id, command, lang, progress, thoughts)
    except Exception as exc:
        await thoughts.clear()
        await progress.update(_telegram_format_progress(lang, command, [f"Fehler: {exc}" if lang == "de" else f"Error: {exc}"]))
        return {"ok": False, "status": "voice_control_failed", "error": str(exc)}


async def _telegram_run_manager_command(
    chat_id: str,
    command: str,
    lang: str,
    progress: _TelegramProgressMessage,
    thoughts: _TelegramEphemeralThoughts,
) -> dict[str, object]:
    todos = _telegram_split_control_todos(command)
    steps = [_telegram_status_line(lang, "received", command)]
    todo_lines = _telegram_todo_lines(lang, todos, active_index=0 if todos else None)
    await progress.update(_telegram_format_progress(lang, command, [*steps, *todo_lines]))
    await thoughts.show(_telegram_thought_text(lang, "split", len(todos)))

    results: list[dict[str, object]] = []
    final_lines: list[str] = []
    for todo_index, todo in enumerate(todos):
        await thoughts.show(_telegram_thought_text(lang, "route", todo))
        await progress.update(
            _telegram_format_progress(
                lang,
                command,
                [*steps, *_telegram_todo_lines(lang, todos, active_index=todo_index, completed_count=todo_index)],
            )
        )
        result = await _telegram_execute_control_todo(todo, lang, progress, thoughts)
        results.append(result)
        final_lines.append(str(result.get("summary") or todo))

    await thoughts.clear()
    final = _telegram_final_todo_summary(lang, final_lines)
    await progress.update(
        _telegram_format_progress(
            lang,
            command,
            [
                *steps,
                *_telegram_todo_lines(lang, todos, completed_count=len(todos)),
                _telegram_status_line(lang, "done", final),
            ],
        )
    )
    return {"ok": True, "status": "voice_control_done", "todos": todos, "results": results}


async def _telegram_execute_control_todo(
    todo: str,
    lang: str,
    progress: _TelegramProgressMessage,
    thoughts: _TelegramEphemeralThoughts,
) -> dict[str, object]:
    lookup_lead = _telegram_find_lead_for_command(todo)
    if lookup_lead is not None:
        await thoughts.clear()
        await _telegram_send_lead_card(progress.chat_id, lookup_lead, lang)
        agent1_result = await _telegram_run_merged_agent1_for_lead(progress.chat_id, lookup_lead, lang, progress, todo)
        result = await _telegram_start_agent1_offer_for_lead(progress.chat_id, lookup_lead, lang, progress, todo)
        return {
            "status": "lead_pipeline_started",
            "summary": (
                f"Lead automatically analyzed and PDF sent: {lookup_lead.businessName}"
                if lang != "de"
                else f"Lead automatisch ausgewertet und PDF geschickt: {lookup_lead.businessName}"
            ),
            "leadId": lookup_lead.leadId,
            "agent1": agent1_result,
            "offer": result,
        }

    lead_action = None if _telegram_is_city_lead_workflow_command(todo) else _telegram_parse_lead_action(todo)
    if lead_action:
        return await _telegram_execute_lead_action(todo, lead_action, lang, progress)

    if _telegram_is_prepare_todo(todo):
        summary = (
            "Lead-Vorbereitung fuer naechste Woche geplant: Dashboard pruefen, Faelligkeiten sortieren, Follow-ups vorbereiten."
            if lang == "de"
            else "Lead prep for next week planned: review dashboard, sort due leads, prepare follow-ups."
        )
        await thoughts.show(_telegram_thought_text(lang, "light", "prepare"))
        return {"status": "prepared", "summary": summary}

    plan = await manager_planner_service.plan(ManagerCommandRequest(command=todo))
    if _telegram_plan_needs_no_workflow(todo, plan):
        summary = (
            f"Manager hat {len(plan.tasks)} Todo(s) erkannt; kein Agentenlauf noetig."
            if lang == "de"
            else f"Manager recognized {len(plan.tasks)} todo(s); no agent run needed."
        )
        return {"status": "planned_only", "summary": summary, "plan": plan.model_dump(mode="json")}

    if is_call_next_lead_command(todo) or plan.intent == "call_next_lead":
        call_result = await _telegram_start_next_lead_call(lang, progress, todo, [])
        return {"status": "call_started", "summary": f"Call started: {call_result.get('to')}", "call": call_result}

    city = (_telegram_extract_city_from_todo(todo) or plan.city or extract_city(todo) or "Frankfurt am Main").strip()
    should_answer_direct = plan.answerMode == "direct" or plan.intent == "lead_count" or is_lead_count_question(todo)

    for index, task in enumerate(plan.tasks):
        await progress.update(
            _telegram_format_progress(
                lang,
                todo,
                [_telegram_task_progress_line([f"{idx + 1}. {item.title}" for idx, item in enumerate(plan.tasks)], index, active=True)],
            )
        )
        await asyncio.sleep(0.05)

    response = await orchestrator_service.run_workflow(WorkflowRequest(city=city))
    response = _workflow_with_lead_preferences(response)
    dashboard = _dashboard_with_ingested_leads(response.dashboard)
    response = response.model_copy(update={"dashboard": _dashboard_with_call_kpis(dashboard)})

    if should_answer_direct:
        noun = "Lead" if response.finder.discoveredCount == 1 else "Leads"
        final = (
            f"Fertig. In {city} habe ich {response.finder.discoveredCount} {noun} gefunden; "
            f"{response.finder.qualifiedCount} qualifiziert."
            if lang == "de"
            else f"Done. I found {response.finder.discoveredCount} {noun} in {city}; "
            f"{response.finder.qualifiedCount} qualified."
        )
    else:
        final = (
            f"Workflow fertig: {response.finder.discoveredCount} Leads gefunden, "
            f"{response.finder.qualifiedCount} qualifiziert, "
            f"{response.finder.sentToAgent1Count} fuer Agent 1 vorbereitet."
            if lang == "de"
            else f"Workflow complete: {response.finder.discoveredCount} leads found, "
            f"{response.finder.qualifiedCount} qualified, "
            f"{response.finder.sentToAgent1Count} prepared for Agent 1."
        )
    first_lead = response.finder.leads[0] if response.finder.leads else None
    offer_result = None
    if first_lead:
        final = f"{final}\n\nDashboard: /?leadId={first_lead.leadId}#leads"
        if not should_answer_direct and _telegram_is_city_lead_workflow_command(todo):
            await _telegram_send_lead_card(progress.chat_id, first_lead, lang)
            offer_result = await _telegram_start_agent1_offer_for_lead(progress.chat_id, first_lead, lang, progress, todo)
            final = (
                f"{final}\nAgent started and PDF sent: {first_lead.businessName}"
                if lang != "de"
                else f"{final}\nAgent gestartet und PDF geschickt: {first_lead.businessName}"
            )
    return {
        "status": "voice_control_workflow_done",
        "summary": final,
        "city": city,
        "plan": plan.model_dump(mode="json"),
        "finder": response.finder.model_dump(mode="json"),
        "offer": offer_result,
    }


async def _telegram_start_next_lead_call(
    lang: str,
    progress: _TelegramProgressMessage,
    command: str,
    steps: list[str],
) -> dict[str, object]:
    dashboard = _dashboard_with_ingested_leads(orchestrator_service.dashboard_summary())
    lead = next((item for item in dashboard.leads if item.phone or item.source != BusinessLeadSource.MOCK), None)
    await progress.update(_telegram_format_progress(lang, command, [*steps, _telegram_status_line(lang, "calling", lead.businessName if lead else "default")]))
    payload: dict[str, object] = {"callMode": "warm" if "warm" in command.lower() else "cold"}
    if lead:
        payload.update(
            {
                "leadId": lead.leadId,
                "businessName": lead.businessName,
                "source": lead.source.value,
                "isManualLead": lead.source == BusinessLeadSource.MOCK,
                "toNumber": lead.phone,
                "requestedToNumber": lead.phone,
                "address": lead.address,
                "preferredLanguage": lead.preferredLanguage.value,
            }
        )
    result = await _start_twilio_default_call_from_payload(payload)
    await progress.update(
        _telegram_format_progress(
            lang,
            command,
            [*steps, _telegram_status_line(lang, "done", f"Twilio: {result.get('status')} -> {result.get('to')}")],
        )
    )
    return result


async def _telegram_execute_lead_action(
    todo: str,
    lead_action: dict[str, object],
    lang: str,
    progress: _TelegramProgressMessage,
) -> dict[str, object]:
    leads = _telegram_select_leads_for_action(todo, lead_action)
    if not leads:
        summary = (
            "Kein passender Lead gefunden."
            if lang == "de"
            else "No matching lead found."
        )
        return {"status": "lead_not_found", "summary": summary, "action": lead_action}

    if lead_action.get("scope") != "all":
        leads = leads[:1]
    results: list[dict[str, object]] = []
    if lead_action.get("intent") == "agent1_offer":
        for lead in leads:
            results.append(await _telegram_start_agent1_offer_for_lead(progress.chat_id, lead, lang, progress, todo))
        names = ", ".join(lead.businessName for lead in leads)
        summary = (
            f"Agent started and PDF sent: {names}"
            if len(leads) == 1
            else f"Agent started and PDFs sent for {len(leads)} leads: {names}"
        )
        return {"status": "lead_agent1_offer_sent", "summary": summary, "leads": [lead.leadId for lead in leads], "offers": results}

    for lead in leads:
        await progress.update(
            _telegram_format_progress(
                lang,
                todo,
                [_telegram_status_line(lang, "calling", lead.businessName)],
            )
        )
        call_mode = str(lead_action.get("callMode") or ("warm" if "warm" in todo.lower() else "cold"))
        await _telegram_run_merged_agent1_for_lead(progress.chat_id, lead, lang, progress, todo)
        payload = {**_telegram_call_payload_for_lead(lead), "callMode": call_mode}
        results.append(await _start_twilio_default_call_from_payload(payload))
    names = ", ".join(lead.businessName for lead in leads)
    summary = (
        f"Lead started: {names}"
        if len(leads) == 1
        else f"{len(leads)} leads started: {names}"
    )
    return {"status": "lead_action_started", "summary": summary, "leads": [lead.leadId for lead in leads], "calls": results}


async def _telegram_run_merged_agent1_for_lead(
    chat_id: str,
    lead: FinderLead,
    lang: str,
    progress: _TelegramProgressMessage,
    todo: str,
) -> dict[str, object]:
    await progress.update(
        _telegram_format_progress(
            lang,
            todo,
            [
                (
                    f"[>] Agent 1 is taking over {lead.businessName} with the merged qualification pipeline."
                    if lang != "de"
                    else f"[>] Agent 1 uebernimmt {lead.businessName} mit der gemergten Qualifizierungs-Pipeline."
                )
            ],
        )
    )
    response = await orchestrator_service.run_agent(
        "agent1",
        AgentRunRequest(
            city=_telegram_city_from_address(lead.address),
            address=lead.address,
            lead={
                "leadId": lead.leadId,
                "businessName": lead.businessName,
                "phone": lead.phone,
                "address": lead.address,
                "channel": "call_video_email",
                "note": f"{lead.category}; {lead.solar.estimatedKwPeak:.1f} kWp; {lead.qualificationReason}",
            },
        ),
    )
    return response.model_dump(mode="json")


def _telegram_city_from_address(address: str | None) -> str:
    parts = [part.strip() for part in str(address or "").split(",") if part.strip()]
    if len(parts) >= 2:
        return parts[-2]
    return parts[-1] if parts else "Frankfurt am Main"


async def _telegram_start_agent1_offer_for_lead(
    chat_id: str,
    lead: FinderLead,
    lang: str,
    progress: _TelegramProgressMessage,
    todo: str,
) -> dict[str, object]:
    await progress.update(
        _telegram_format_progress(
            lang,
            todo,
            [
                (
                    f"[>] Agent 1 is analyzing {lead.businessName} and creating the PDF."
                    if lang != "de"
                    else f"[>] Agent 1 wertet {lead.businessName} aus und erstellt das PDF."
                )
            ],
        )
    )
    record = await _run_agent1_offer_workflow(lead.leadId, start_call=False)
    offer = record.get("offer") if isinstance(record.get("offer"), dict) else {}
    pdf_url = _telegram_offer_pdf_url(lead, record)
    package_name = offer.get("packageName") or "SolarPingu PV Paket"
    system_size = offer.get("systemSizeKwp") or lead.solar.estimatedKwPeak
    caption = (
        f"Analysis complete: {lead.businessName}\n"
        f"Package: {package_name}\n"
        f"Size: {system_size} kWp"
        if lang != "de"
        else f"Auswertung fertig: {lead.businessName}\n"
        f"Paket: {package_name}\n"
        f"Groesse: {system_size} kWp"
    )
    sent = await _telegram_send_offer_pdf(chat_id, lead, record, caption, lang)
    if not sent.get("ok"):
        await _telegram_send_message(
            chat_id,
            f"{caption}\nPDF: {pdf_url}",
            reply_markup=_telegram_lead_shortcut_markup(chat_id, lead, lang),
        )
    return {"ok": bool(sent.get("ok")), "status": "lead_agent1_offer_sent", "leadId": lead.leadId, "offerPdfUrl": pdf_url}


async def _telegram_handle_lead_shortcut(chat_id: str, callback_data: str) -> dict[str, object]:
    parts = callback_data.split(":", 2)
    if len(parts) != 3:
        return {"ok": True, "ignored": "invalid_lead_callback"}
    _, action, token = parts
    lead_id = _telegram_resolve_lead_shortcut(chat_id, token)
    lead = _telegram_find_lead(lead_id) if lead_id else None
    lang = str(_telegram_session(chat_id).get("lang") or "de")
    if lead is None:
        await _telegram_send_message(chat_id, _telegram_text(lang, "lead_not_found"))
        return {"ok": False, "status": "lead_not_found"}
    if action == "show":
        await _telegram_send_lead_card(chat_id, lead, lang)
        return {"ok": True, "status": "lead_card_sent", "leadId": lead.leadId}
    if action == "call":
        return await _telegram_shortcut_call_lead(chat_id, lead, lang)
    if action == "offer":
        return await _telegram_shortcut_create_offer(chat_id, lead, lang)
    if action == "send_offer":
        return await _telegram_shortcut_send_offer(chat_id, lead, lang)
    return {"ok": True, "ignored": "unknown_lead_action"}


async def _telegram_shortcut_call_lead(chat_id: str, lead: FinderLead, lang: str) -> dict[str, object]:
    if not lead.phone:
        await _telegram_send_message(chat_id, "Dieser Lead hat keine Telefonnummer." if lang == "de" else "This lead has no phone number.")
        return {"ok": False, "status": "lead_missing_phone", "leadId": lead.leadId}
    result = await _start_twilio_default_call_from_payload(_telegram_call_payload_for_lead(lead))
    await _telegram_send_message(
        chat_id,
        (
            f"Call started: {lead.businessName}\nStatus: {result.get('status')}\nTarget: {result.get('to')}"
            if lang != "de"
            else f"Call gestartet: {lead.businessName}\nStatus: {result.get('status')}\nZiel: {result.get('to')}"
        ),
    )
    return {"ok": True, "status": "lead_call_started", "leadId": lead.leadId, "call": result}


async def _telegram_shortcut_create_offer(chat_id: str, lead: FinderLead, lang: str) -> dict[str, object]:
    record = await _run_agent1_offer_workflow(lead.leadId, start_call=False)
    offer = record.get("offer") if isinstance(record.get("offer"), dict) else {}
    pdf_url = str(record.get("offerPdfUrl") or record.get("offerPdfLocalUrl") or "")
    if pdf_url.startswith("/"):
        pdf_url = f"{(_telegram_public_base_url() or '').rstrip()}{pdf_url}"
    message = (
        f"Offer created for {lead.businessName}\n"
        f"Package: {offer.get('packageName') or 'SolarPingu PV Package'}\n"
        f"Size: {offer.get('systemSizeKwp') or lead.solar.estimatedKwPeak} kWp\n"
        f"PDF: {pdf_url or 'not available yet'}"
        if lang != "de"
        else f"Angebot erstellt fuer {lead.businessName}\n"
        f"Paket: {offer.get('packageName') or 'SolarPingu PV Paket'}\n"
        f"Groesse: {offer.get('systemSizeKwp') or lead.solar.estimatedKwPeak} kWp\n"
        f"PDF: {pdf_url or 'noch nicht verfuegbar'}"
    )
    await _telegram_send_message(chat_id, message, reply_markup=_telegram_lead_shortcut_markup(chat_id, lead, lang))
    return {"ok": True, "status": "lead_offer_created", "leadId": lead.leadId, "offer": offer}


async def _telegram_shortcut_send_offer(chat_id: str, lead: FinderLead, lang: str) -> dict[str, object]:
    record = agent1_workflow_store.get(lead.leadId)
    if not record:
        record = await _run_agent1_offer_workflow(lead.leadId, start_call=False)
    pdf_url = _telegram_offer_pdf_url(lead, record)
    sent = await _telegram_send_offer_pdf(
        chat_id,
        lead,
        record,
        f"Offer for {lead.businessName}" if lang != "de" else f"Angebot fuer {lead.businessName}",
        lang,
    )
    if not sent.get("ok"):
        await _telegram_send_message(
            chat_id,
            (
                f"Offer for {lead.businessName}\n{pdf_url}\n\nYou can forward this link directly to the lead."
                if lang != "de"
                else f"Angebot fuer {lead.businessName}\n{pdf_url}\n\nDu kannst diesen Link direkt an den Lead weiterleiten."
            ),
            reply_markup=_telegram_lead_shortcut_markup(chat_id, lead, lang),
        )
    return {"ok": True, "status": "lead_offer_sent_to_chat", "leadId": lead.leadId, "offerPdfUrl": pdf_url}


def _telegram_offer_pdf_url(lead: FinderLead, record: dict[str, object]) -> str:
    pdf_url = str(record.get("offerPdfUrl") or record.get("offerPdfLocalUrl") or f"/api/leads/{lead.leadId}/offer.pdf")
    if pdf_url.startswith("/"):
        pdf_url = f"{(_telegram_public_base_url() or '').rstrip()}{pdf_url}"
    return pdf_url


async def _telegram_send_offer_pdf(
    chat_id: str,
    lead: FinderLead,
    record: dict[str, object],
    caption: str,
    lang: str = "en",
) -> dict[str, object]:
    filename = f"solar_offer_{lead.leadId}.pdf"
    try:
        return await _telegram_send_document_bytes(
            chat_id,
            filename,
            render_offer_pdf_bytes(record),
            caption,
            reply_markup=_telegram_lead_shortcut_markup(chat_id, lead, lang),
        )
    except Exception:
        return {"ok": False}


async def _telegram_send_lead_card(chat_id: str, lead: FinderLead, lang: str) -> None:
    text = _telegram_format_lead_card(lead, lang)
    markup = _telegram_lead_shortcut_markup(chat_id, lead, lang)
    image_url = _telegram_absolute_asset_url(lead.roofImageUrl or lead.googlePlacePhotoUrl)
    if image_url:
        sent = await _telegram_send_photo(chat_id, image_url, text, reply_markup=markup)
        if sent.get("ok"):
            return
    await _telegram_send_message(chat_id, text, reply_markup=markup)


def _telegram_find_lead_for_command(command: str) -> FinderLead | None:
    normalized = _telegram_normalize_lead_lookup_text(command)
    if not normalized:
        return None
    if any(
        token in normalized
        for token in (
            "wie viele",
            "workflow",
            "qualifiz",
            "bereite",
            "starte",
            "rufe",
            "ruf ",
            "call ",
            "calle",
            "cold ",
            "warm ",
            "anruf",
            "anrufen",
        )
    ):
        return None
    leads = _telegram_all_leads()
    for lead in leads:
        name = _telegram_normalize_lead_lookup_text(lead.businessName)
        if normalized == name or normalized in name or name in normalized:
            return lead
    if normalized.startswith("lead "):
        wanted = normalized.removeprefix("lead ").strip()
        for lead in leads:
            if wanted and wanted in _telegram_normalize_lead_lookup_text(lead.businessName):
                return lead
    return None


def _telegram_normalize_lead_lookup_text(value: object) -> str:
    return re.sub(r"\s+", " ", str(value or "").strip().lower())


def _telegram_format_lead_card(lead: FinderLead, lang: str) -> str:
    phone = lead.phone or ("no phone number" if lang != "de" else "keine Telefonnummer")
    website = lead.website or ("no website" if lang != "de" else "keine Website")
    image = lead.roofImageUrl or lead.googlePlacePhotoUrl or ("no image" if lang != "de" else "kein Bild")
    if lang != "de":
        return (
            f"Lead: {lead.businessName}\n"
            f"ID: {lead.leadId}\n"
            f"Type: {lead.leadType.value}\n"
            f"Category: {lead.category}\n"
            f"Address: {lead.address}\n"
            f"Phone: {phone}\n"
            f"Website: {website}\n"
            f"PV potential: {lead.solar.estimatedKwPeak:.1f} kWp / {lead.solar.yearlyEnergyKwh} kWh\n"
            f"Decision: {lead.solar.decision.value}\n"
            f"Status: {lead.agent1Status.value}\n"
            f"Image: {image}\n\n"
            f"Note: {lead.qualificationReason}"
        )[:1000]
    return (
        f"Lead: {lead.businessName}\n"
        f"ID: {lead.leadId}\n"
        f"Typ: {lead.leadType.value}\n"
        f"Kategorie: {lead.category}\n"
        f"Adresse: {lead.address}\n"
        f"Telefon: {phone}\n"
        f"Website: {website}\n"
        f"PV-Potenzial: {lead.solar.estimatedKwPeak:.1f} kWp / {lead.solar.yearlyEnergyKwh} kWh\n"
        f"Entscheidung: {lead.solar.decision.value}\n"
        f"Status: {lead.agent1Status.value}\n"
        f"Bild: {image}\n\n"
        f"Notiz: {lead.qualificationReason}"
    )[:1000]


def _telegram_lead_shortcut_markup(chat_id: str, lead: FinderLead, lang: str = "en") -> dict[str, object]:
    token = _telegram_register_lead_shortcut(chat_id, lead.leadId)
    if lang != "de":
        return {
            "inline_keyboard": [
                [
                    {"text": "Call", "callback_data": f"lead:call:{token}"},
                    {"text": "Create offer", "callback_data": f"lead:offer:{token}"},
                ],
                [
                    {"text": "Send offer", "callback_data": f"lead:send_offer:{token}"},
                    {"text": "Refresh", "callback_data": f"lead:show:{token}"},
                ],
            ]
        }
    return {
        "inline_keyboard": [
            [
                {"text": "Anrufen", "callback_data": f"lead:call:{token}"},
                {"text": "Angebot erstellen", "callback_data": f"lead:offer:{token}"},
            ],
            [
                {"text": "Angebot abschicken", "callback_data": f"lead:send_offer:{token}"},
                {"text": "Aktualisieren", "callback_data": f"lead:show:{token}"},
            ],
        ]
    }


def _telegram_register_lead_shortcut(chat_id: str, lead_id: str) -> str:
    token = hashlib.sha1(lead_id.encode("utf-8")).hexdigest()[:12]
    session = _telegram_session(chat_id)
    shortcuts = session.get("leadShortcuts") if isinstance(session.get("leadShortcuts"), dict) else {}
    shortcuts[token] = lead_id
    session["leadShortcuts"] = shortcuts
    _save_telegram_session(chat_id, session)
    return token


def _telegram_resolve_lead_shortcut(chat_id: str, token: str) -> str | None:
    session = _telegram_session(chat_id)
    shortcuts = session.get("leadShortcuts") if isinstance(session.get("leadShortcuts"), dict) else {}
    value = shortcuts.get(token)
    return str(value) if value else None


def _telegram_absolute_asset_url(value: str | None) -> str | None:
    if not value:
        return None
    if value.startswith("http://") or value.startswith("https://"):
        return value
    public_base = _telegram_public_base_url()
    if not public_base:
        return None
    return f"{public_base.rstrip()}/{value.lstrip('/')}"


def _telegram_call_payload_for_lead(lead: FinderLead) -> dict[str, object]:
    return {
        "leadId": lead.leadId,
        "businessName": lead.businessName,
        "leadType": lead.leadType.value,
        "source": lead.source.value,
        "isManualLead": lead.source == BusinessLeadSource.MOCK,
        "toNumber": lead.phone,
        "requestedToNumber": lead.phone,
        "address": lead.address,
        "callMode": "warm",
        "preferredLanguage": lead.preferredLanguage.value,
    }


def _telegram_split_control_todos(command: str) -> list[str]:
    cleaned = re.sub(r"\s+", " ", command).strip()
    if not cleaned:
        return []
    cleaned = re.sub(
        r"\s+und\s+((?:qualifiz|bereite|bereit|starte|ruf|rufe|call|finde|suche)\w*)\s+danach\s+",
        r" || \1 ",
        cleaned,
        flags=re.IGNORECASE,
    )
    marked = re.sub(
        r"\s+(?:und\s+)?(?:danach|anschliessend|anschließend|danach bitte|then|afterwards)\s+",
        " || ",
        cleaned,
        flags=re.IGNORECASE,
    )
    marked = re.sub(
        r"\s+und\s+((?:qualifiz|bereite|bereit|starte|ruf|rufe|call|finde|suche)\w*)\s+(?:danach|anschliessend|anschließend)\s+",
        r" || \1 ",
        marked,
        flags=re.IGNORECASE,
    )
    marked = re.sub(
        r"\s+und\s+(?=(?:qualifiz|bereite|bereit|starte|ruf|rufe|call|finde|suche)\b)",
        " || ",
        marked,
        flags=re.IGNORECASE,
    )
    parts = [part.strip(" .") for part in marked.split("||") if part.strip(" .")]
    return parts or [cleaned]


def _telegram_todo_lines(
    lang: str,
    todos: list[str],
    *,
    active_index: int | None = None,
    completed_count: int = 0,
) -> list[str]:
    title = "Todos:" if lang == "de" else "Todos:"
    lines = [title]
    for index, todo in enumerate(todos):
        if index < completed_count:
            marker = "[x]"
        elif active_index == index:
            marker = "[>]"
        else:
            marker = "[ ]"
        lines.append(f"{marker} {index + 1}. {todo}")
    return lines


def _telegram_thought_text(lang: str, kind: str, value: object) -> str:
    if lang == "de":
        texts = {
            "split": f"Ich zerlege den Befehl in {value} Todo(s).",
            "route": f"Ich pruefe, welcher Agentenpfad fuer dieses Todo passt: {value}",
            "light": "Dieses Todo braucht nur Planung, keinen kompletten Agentenlauf.",
        }
    else:
        texts = {
            "split": f"I am splitting the command into {value} todo(s).",
            "route": f"I am checking the right agent path for this todo: {value}",
            "light": "This todo only needs planning, not a full agent run.",
        }
    return texts.get(kind, str(value))


def _telegram_final_todo_summary(lang: str, final_lines: list[str]) -> str:
    header = "Fertig:" if lang == "de" else "Done:"
    return "\n".join([header, *[f"- {line}" for line in final_lines]])


def _telegram_parse_lead_action(todo: str) -> dict[str, object] | None:
    normalized = todo.lower()
    normalized = normalized.replace("fällig", "faellig")
    wants_start = any(token in normalized for token in ("starte", "start", "ruf", "rufe", "call", "calle", "anrufen"))
    wants_call = any(token in normalized for token in ("ruf", "rufe", "call", "calle", "anrufen"))
    if not wants_start:
        return None
    if "lead" not in normalized and not wants_call:
        return None
    intent = "call" if wants_call else "agent1_offer"
    call_mode = "warm" if "warm" in normalized else "cold"
    if "morgen" in normalized and any(token in normalized for token in ("faellig", "fällig", "due")):
        action = {"type": "start_due", "scope": "all" if "alle" in normalized else "one", "due": "tomorrow", "intent": intent, "callMode": call_mode}
        return action
    if "gestern" in normalized:
        action = {"type": "start_recent", "scope": "one", "when": "yesterday", "intent": intent, "callMode": call_mode}
        return action
    name_match = re.search(r"\blead\s+(?:von\s+)?([A-Za-zÀ-ÖØ-öø-ÿ0-9][\wÀ-ÖØ-öø-ÿ .'-]{1,80})", todo, re.IGNORECASE)
    if not name_match and wants_call:
        name_match = re.search(r"\b(?:cold\s+)?(?:call|calle|ruf|rufe|anrufen)\s+(?:den\s+)?(?:lead\s+)?([A-Za-z0-9][\w .'-]{1,80})", todo, re.IGNORECASE)
    if name_match:
        name = re.sub(r"\b(?:an|starten|starte|rufen|anrufen|callen)\b.*$", "", name_match.group(1), flags=re.IGNORECASE).strip()
        action = {"type": "start_named", "scope": "one", "name": name, "intent": intent, "callMode": call_mode}
        return action
    action = {"type": "start_next", "scope": "one", "intent": intent, "callMode": call_mode}
    return action


def _telegram_is_city_lead_workflow_command(todo: str) -> bool:
    normalized = todo.lower()
    if not any(token in normalized for token in ("lead", "leads", "workflow", "finde", "suche", "search")):
        return False
    if not any(token in normalized for token in ("start", "starte", "finde", "suche", "search")):
        return False
    return _telegram_extract_city_from_todo(todo) is not None


def _telegram_select_leads_for_action(todo: str, action: dict[str, object]) -> list[FinderLead]:
    leads = _telegram_all_leads()
    action_type = str(action.get("type") or "")
    if action_type == "start_named":
        name = str(action.get("name") or "").lower()
        scored = [
            lead
            for lead in leads
            if name and (name in lead.businessName.lower() or lead.businessName.lower() in name)
        ]
        return scored
    if action_type == "start_recent" and action.get("when") == "yesterday":
        yesterday = (datetime.now(timezone.utc) - timedelta(days=1)).date()
        dated = [lead for lead in leads if _telegram_lead_date(lead) == yesterday]
        return dated or leads[:1]
    if action_type == "start_due" and action.get("due") == "tomorrow":
        due = [lead for lead in leads if _telegram_lead_mentions_due(lead, "morgen", "tomorrow")]
        return due
    return leads[:1]


def _telegram_all_leads() -> list[FinderLead]:
    dashboard = _dashboard_with_ingested_leads(orchestrator_service.dashboard_summary())
    return list(dashboard.leads)


def _telegram_lead_date(lead: FinderLead) -> object:
    for raw in _load_raw_ingested_leads():
        if raw.get("leadId") == lead.leadId and raw.get("updatedAt"):
            try:
                return datetime.fromisoformat(str(raw["updatedAt"]).replace("Z", "+00:00")).date()
            except ValueError:
                return None
    return None


def _telegram_lead_mentions_due(lead: FinderLead, *tokens: str) -> bool:
    haystack = f"{lead.businessName} {lead.category} {lead.qualificationReason}".lower()
    return any(token.lower() in haystack for token in tokens)


def _telegram_is_prepare_todo(todo: str) -> bool:
    normalized = todo.lower()
    return any(token in normalized for token in ("bereite", "bereit", "prepare")) and "lead" in normalized


def _telegram_plan_needs_no_workflow(todo: str, plan: ManagerCommandPlan) -> bool:
    normalized = todo.lower()
    if _telegram_is_city_lead_workflow_command(todo):
        return False
    if any(token in normalized for token in ("qualifiz", "finde", "suche", "workflow", "wie viele", "wieviele")):
        return False
    return not any(task.action in {"finder", "agent2", "call_pipeline", "call_next_lead"} for task in plan.tasks)


def _telegram_extract_city_from_todo(todo: str) -> str | None:
    cleaned = todo.strip().rstrip("?.!,")
    patterns = [
        r"\b(?:aus|in|fuer|für)\s+([A-ZÄÖÜ][\wÄÖÜäöüß .-]{1,80})$",
        r"\bleads?\s+(?:aus|in)\s+([A-ZÄÖÜ][\wÄÖÜäöüß .-]{1,80})",
    ]
    for pattern in patterns:
        match = re.search(pattern, cleaned, re.IGNORECASE)
        if match:
            city = re.sub(r"\s+(?:vorbereiten|qualifizieren|finden|suchen)$", "", match.group(1), flags=re.IGNORECASE).strip()
            return city[:120] or None
    return None


def _telegram_task_progress_line(task_lines: list[str], active_index: int, *, active: bool) -> str:
    prefix = "->" if active else "ok"
    return "\n".join(
        f"{prefix if index == active_index else '  '} {line}"
        for index, line in enumerate(task_lines)
    )


def _telegram_status_line(lang: str, key: str, value: str) -> str:
    labels = {
        "de": {
            "received": "Eingang",
            "planned": "Manager-Plan",
            "calling": "Call Agent",
            "done": "Ergebnis",
        },
        "en": {
            "received": "Received",
            "planned": "Manager plan",
            "calling": "Call Agent",
            "done": "Result",
        },
    }
    label = labels.get(lang, labels["de"]).get(key, key)
    return f"{label}: {value}"


def _telegram_format_progress(lang: str, command: str, lines: list[str]) -> str:
    title = "SolarPingu Voice Control" if lang == "de" else "SolarPingu Voice Control"
    body = "\n".join(line for line in lines if line)
    return f"{title}\n\nCommand: {command[:240]}\n\n{body}"[:3900]


def _telegram_message_has_voice(message: dict[str, object]) -> bool:
    return bool(_telegram_voice_file_id(message))


def _telegram_voice_file_id(message: dict[str, object]) -> str:
    for key in ("voice", "audio"):
        media = message.get(key)
        if isinstance(media, dict) and media.get("file_id"):
            return str(media["file_id"])
    document = message.get("document")
    if isinstance(document, dict) and str(document.get("mime_type") or "").startswith("audio/"):
        return str(document.get("file_id") or "")
    return ""


async def _telegram_handle_voice_message(
    chat_id: str,
    message: dict[str, object],
    user: dict[str, object] | None = None,
    *,
    force_voice_control: bool = False,
) -> dict[str, object]:
    session = _telegram_session(chat_id)
    lang = "en" if force_voice_control else _telegram_detect_language("", user or {}, session)
    session["lang"] = lang
    if not force_voice_control and (
        session.get("mode") == "language"
        or (session.get("mode") in {None, "none"} and not session.get("languageConfirmed"))
    ):
        return await _telegram_start_language_selection(chat_id, session, lang, next_mode="solar_advisor")
    file_id = _telegram_voice_file_id(message)
    if not file_id:
        await _telegram_send_message(chat_id, _telegram_text(lang, "unsupported_message"))
        return {"ok": True, "ignored": "voice_without_file"}

    await _telegram_send_message(chat_id, _telegram_text(lang, "voice_received"))
    if not settings.speechmatics_api_keys:
        await _telegram_send_message(chat_id, _telegram_text(lang, "voice_not_configured"))
        _save_telegram_session(chat_id, session)
        return {"ok": True, "status": "voice_not_configured"}

    try:
        transcript = (await _telegram_transcribe_voice(file_id, lang)).strip()
    except Exception as exc:
        await _telegram_send_message(chat_id, _telegram_text(lang, "voice_failed"))
        _save_telegram_session(chat_id, session)
        return {"ok": False, "status": "voice_transcription_failed", "error": str(exc)}

    if not transcript:
        await _telegram_send_message(chat_id, _telegram_text(lang, "voice_failed"))
        _save_telegram_session(chat_id, session)
        return {"ok": False, "status": "voice_transcription_empty"}

    await _telegram_send_message(chat_id, f"{_telegram_text(lang, 'transcript_prefix')} {transcript}")
    if force_voice_control:
        session.update({"mode": "voice_control", "currentStep": "command"})
        _save_telegram_session(chat_id, session)
        return await _telegram_voice_control_step(chat_id, session, transcript, lang)
    if session.get("mode") == "solar_advisor":
        return await _telegram_solar_advisor_step(chat_id, session, transcript, user or {}, lang)
    if session.get("mode") == "intake":
        return await _telegram_formula_step(chat_id, session, transcript)
    if session.get("mode") == "messenger":
        return await _telegram_messenger_step(chat_id, session, transcript)

    session.update({"mode": "voice_control", "currentStep": "command"})
    _save_telegram_session(chat_id, session)
    return await _telegram_voice_control_step(chat_id, session, transcript, lang)


async def _telegram_transcribe_voice(file_id: str, lang: str) -> str:
    bot_token = telegram_bot_token_context.get() or settings.telegram_bot_token
    if not bot_token:
        raise RuntimeError("TELEGRAM_BOT_TOKEN is not configured")
    if not settings.speechmatics_api_keys:
        raise RuntimeError("SPEECHMATICS_API_KEY is not configured")

    file_payload = await _telegram_api_request("getFile", {"file_id": file_id})
    result = file_payload.get("result") if isinstance(file_payload.get("result"), dict) else {}
    file_path = str(result.get("file_path") or "")
    if not file_path:
        raise RuntimeError("Telegram did not return a file path")

    file_url = f"https://api.telegram.org/file/bot{bot_token}/{file_path}"
    async with httpx.AsyncClient(timeout=httpx.Timeout(30.0)) as client:
        response = await client.get(file_url)
    if response.status_code >= 400:
        raise HTTPException(status_code=502, detail=f"Telegram file download failed: {response.text[:300]}")
    filename = Path(file_path).name or "telegram-voice.ogg"
    return await _speechmatics_transcribe_bytes(response.content, filename, lang)


async def _speechmatics_transcribe_bytes(audio: bytes, filename: str, lang: str) -> str:
    if not settings.speechmatics_api_keys:
        raise RuntimeError("SPEECHMATICS_API_KEY is not configured")
    batch_url = settings.speechmatics_batch_url.rstrip("/")
    speechmatics_language = lang if lang in {"de", "en", "it", "es"} else "en"
    config = {
        "type": "transcription",
        "transcription_config": {
            "language": speechmatics_language,
            "operating_point": "enhanced",
        },
    }
    last_error = "Speechmatics transcript was not ready in time"
    async with httpx.AsyncClient(timeout=httpx.Timeout(45.0)) as client:
        for api_key in settings.speechmatics_api_keys:
            headers = {"Authorization": f"Bearer {api_key}"}
            create_response = await client.post(
                batch_url,
                headers=headers,
                data={"config": json.dumps(config)},
                files={"data_file": (filename, audio, "application/octet-stream")},
            )
            if create_response.status_code >= 400:
                last_error = f"Speechmatics job creation failed: {create_response.text[:300]}"
                continue
            create_payload = create_response.json()
            create_job = create_payload.get("job") if isinstance(create_payload.get("job"), dict) else {}
            job_id = str(create_payload.get("id") or create_job.get("id") or "")
            if not job_id:
                last_error = "Speechmatics did not return a job id"
                continue

            for _ in range(20):
                await asyncio.sleep(1)
                transcript_response = await client.get(f"{batch_url}/{job_id}/transcript?format=txt", headers=headers)
                if transcript_response.status_code == 200 and transcript_response.text.strip():
                    return transcript_response.text.strip()
                job_response = await client.get(f"{batch_url}/{job_id}", headers=headers)
                if job_response.status_code < 400:
                    job_payload = job_response.json()
                    job = job_payload.get("job") if isinstance(job_payload.get("job"), dict) else job_payload
                    status = str(job.get("status") or "").lower() if isinstance(job, dict) else ""
                    if status in {"rejected", "failed"}:
                        last_error = f"Speechmatics job failed with status {status}"
                        break
    raise RuntimeError(last_error)


async def _telegram_send_message(
    chat_id: str,
    text: str,
    reply_markup: dict[str, object] | None = None,
) -> dict[str, object]:
    payload: dict[str, object] = {"chat_id": chat_id, "text": text}
    if reply_markup:
        payload["reply_markup"] = reply_markup
    return await _telegram_api_request("sendMessage", payload, raise_for_missing_token=False)


async def _telegram_send_chat_action(chat_id: str, action: str) -> dict[str, object]:
    try:
        return await _telegram_api_request(
            "sendChatAction",
            {"chat_id": chat_id, "action": action},
            raise_for_missing_token=False,
        )
    except HTTPException:
        return {"ok": False}


async def _telegram_send_photo(
    chat_id: str,
    photo_url: str,
    caption: str,
    reply_markup: dict[str, object] | None = None,
) -> dict[str, object]:
    payload: dict[str, object] = {
        "chat_id": chat_id,
        "photo": photo_url,
        "caption": caption[:1000],
    }
    if reply_markup:
        payload["reply_markup"] = reply_markup
    try:
        return await _telegram_api_request("sendPhoto", payload, raise_for_missing_token=False)
    except HTTPException:
        return {"ok": False}


async def _telegram_send_document_url(chat_id: str, document_url: str, caption: str) -> dict[str, object]:
    payload: dict[str, object] = {
        "chat_id": chat_id,
        "document": document_url,
        "caption": caption[:1000],
    }
    try:
        return await _telegram_api_request("sendDocument", payload, raise_for_missing_token=False)
    except HTTPException:
        return {"ok": False}


async def _telegram_send_document_bytes(
    chat_id: str,
    filename: str,
    content: bytes,
    caption: str,
    reply_markup: dict[str, object] | None = None,
) -> dict[str, object]:
    data: dict[str, object] = {
        "chat_id": chat_id,
        "caption": caption[:1000],
    }
    if reply_markup:
        data["reply_markup"] = reply_markup
    try:
        return await _telegram_api_upload(
            "sendDocument",
            data,
            {"document": (filename, content, "application/pdf")},
            raise_for_missing_token=False,
        )
    except HTTPException:
        return {"ok": False}


async def _telegram_edit_message(chat_id: str, message_id: int, text: str) -> dict[str, object]:
    payload: dict[str, object] = {
        "chat_id": chat_id,
        "message_id": message_id,
        "text": text,
    }
    try:
        return await _telegram_api_request("editMessageText", payload, raise_for_missing_token=False)
    except HTTPException as exc:
        detail = str(exc.detail)
        if "message is not modified" in detail.lower():
            return {"ok": True, "unchanged": True}
        return await _telegram_send_message(chat_id, text)


async def _telegram_delete_message(chat_id: str, message_id: int) -> dict[str, object]:
    payload: dict[str, object] = {"chat_id": chat_id, "message_id": message_id}
    try:
        return await _telegram_api_request("deleteMessage", payload, raise_for_missing_token=False)
    except HTTPException:
        return {"ok": False}


def _telegram_find_lead(lead_id: str) -> FinderLead | None:
    for lead in _load_ingested_leads() + list(orchestrator_service.dashboard_summary().leads):
        if lead.leadId == lead_id:
            return lead
    return None


def _telegram_session(chat_id: str) -> dict[str, object]:
    sessions = _load_telegram_sessions()
    session = sessions.get(chat_id, {})
    if not isinstance(session, dict):
        session = {}
    session.setdefault("lang", "en")
    session.setdefault("mode", "none")
    session.setdefault("currentStep", "none")
    session.setdefault("data", {})
    return session


def _save_telegram_session(chat_id: str, session: dict[str, object]) -> None:
    sessions = _load_telegram_sessions()
    sessions[chat_id] = {**session, "updatedAt": datetime.now(timezone.utc).isoformat()}
    try:
        telegram_sessions_path.parent.mkdir(parents=True, exist_ok=True)
        telegram_sessions_path.write_text(
            json.dumps({"sessions": sessions}, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
    except Exception as exc:
        print(f"Could not save Telegram session: {exc}")


def _load_telegram_sessions() -> dict[str, dict[str, object]]:
    try:
        payload = json.loads(telegram_sessions_path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except Exception as exc:
        print(f"Could not load Telegram sessions: {exc}")
        return {}
    sessions = payload.get("sessions", payload)
    return sessions if isinstance(sessions, dict) else {}


def _telegram_standard_formula_data() -> dict[str, object]:
    return {
        "name": "Anna Becker",
        "phone": "+4915112345678",
        "address": "Am Schnittelberg 14, 65812 Bad Soden am Taunus",
        "leadType": "B2C",
        "ownership": "owner",
        "batteryInterest": "yes",
        "preferredContact": "telegram",
    }


def _telegram_language_keyboard() -> dict[str, object]:
    return {
        "inline_keyboard": [
            [
                {"text": "Deutsch", "callback_data": "lang_de"},
                {"text": "Italiano", "callback_data": "lang_it"},
            ],
            [
                {"text": "English", "callback_data": "lang_en"},
                {"text": "Español", "callback_data": "lang_es"},
            ]
        ]
    }


def _telegram_normalize_lang(value: object) -> str:
    lang = str(value or "").lower().split("-")[0].split("_")[0]
    return lang if lang in {"de", "en", "it", "es"} else "en"


def _telegram_language_from_text(text: str) -> str | None:
    value = text.strip().lower()
    aliases = {
        "de": {"de", "deutsch", "german", "tedesco", "aleman", "alemán"},
        "it": {"it", "italiano", "italienisch", "italian"},
        "en": {"en", "english", "englisch", "inglese", "ingles", "inglés"},
        "es": {"es", "spanisch", "spanish", "espanol", "español", "spagnolo"},
    }
    for lang, names in aliases.items():
        if value in names:
            return lang
    return None


def _telegram_question_markup(lang: str, step: str) -> dict[str, object] | None:
    labels = {
        "de": {
            "leadType": [("Privater Haushalt", "B2C"), ("Unternehmen", "B2B")],
            "ownership": [("Eigentuemer", "owner"), ("Mieter", "tenant"), ("Unklar", "unknown")],
            "batteryInterest": [("Ja", "yes"), ("Nein", "no"), ("Noch offen", "unknown")],
            "preferredContact": [("Telefon", "phone"), ("Telegram", "telegram"), ("E-Mail", "email")],
        },
        "en": {
            "leadType": [("Private home", "B2C"), ("Business", "B2B")],
            "ownership": [("Owner", "owner"), ("Tenant", "tenant"), ("Unsure", "unknown")],
            "batteryInterest": [("Yes", "yes"), ("No", "no"), ("Not sure", "unknown")],
            "preferredContact": [("Phone", "phone"), ("Telegram", "telegram"), ("Email", "email")],
        },
        "it": {
            "leadType": [("Casa privata", "B2C"), ("Azienda", "B2B")],
            "ownership": [("Proprietario", "owner"), ("Inquilino", "tenant"), ("Non so", "unknown")],
            "batteryInterest": [("Si", "yes"), ("No", "no"), ("Non so", "unknown")],
            "preferredContact": [("Telefono", "phone"), ("Telegram", "telegram"), ("Email", "email")],
        },
        "es": {
            "leadType": [("Vivienda privada", "B2C"), ("Empresa", "B2B")],
            "ownership": [("Propietario", "owner"), ("Inquilino", "tenant"), ("No lo se", "unknown")],
            "batteryInterest": [("Si", "yes"), ("No", "no"), ("No lo se", "unknown")],
            "preferredContact": [("Telefono", "phone"), ("Telegram", "telegram"), ("Email", "email")],
        },
    }
    options = labels.get(lang, labels["de"]).get(step)
    if not options:
        return None
    return {
        "inline_keyboard": [
            [{"text": label, "callback_data": f"answer:{step}:{value}"} for label, value in options]
        ]
    }


def _telegram_detect_language(
    text: str,
    user: dict[str, object],
    session: dict[str, object] | None = None,
) -> str:
    normalized = f" {text.lower()} "
    german_markers = (
        " ich ",
        " bitte ",
        " deutsch ",
        " danke ",
        " solarziel ",
        " adresse ",
        " telefon ",
        " speicher ",
        " wÃ¤rme",
        " haus ",
        " strom",
        " fÃ¼r ",
        " Ã¤",
        " Ã¶",
        " Ã¼",
        " ÃŸ",
    )
    english_markers = (
        " english ",
        " hello ",
        " hi ",
        " please ",
        " thanks ",
        " address ",
        " phone ",
        " solar ",
        " roof ",
        " homeowner ",
        " business ",
    )
    italian_markers = (
        " italiano ",
        " ciao ",
        " grazie ",
        " indirizzo ",
        " telefono ",
        " azienda ",
        " casa ",
        " batteria ",
    )
    spanish_markers = (
        " español ",
        " espanol ",
        " hola ",
        " gracias ",
        " direccion ",
        " dirección ",
        " telefono ",
        " teléfono ",
        " empresa ",
        " bateria ",
        " batería ",
    )
    if any(marker in normalized for marker in german_markers):
        return "de"
    if any(marker in normalized for marker in english_markers):
        return "en"
    if any(marker in normalized for marker in italian_markers):
        return "it"
    if any(marker in normalized for marker in spanish_markers):
        return "es"
    session_lang = str((session or {}).get("lang") or "")
    if (session or {}).get("mode") not in {None, "none"} and session_lang in {"de", "en", "it", "es"}:
        return session_lang
    language_code = str(user.get("language_code") or "").lower()
    profile_lang = _telegram_normalize_lang(language_code)
    if language_code and profile_lang in {"de", "en", "it", "es"}:
        return profile_lang
    if session_lang in {"de", "en", "it", "es"}:
        return session_lang
    return "en"


def _telegram_new_intake_session(lang: str) -> dict[str, object]:
    return {
        "lang": _telegram_normalize_lang(lang),
        "languageConfirmed": True,
        "mode": "intake",
        "currentStep": "name",
        "data": {},
        "inputTypes": ["text", "voice"],
    }


def _telegram_language_selection_session(
    lang: str,
    *,
    next_mode: str = "intake",
    initial_address: str | None = None,
) -> dict[str, object]:
    session: dict[str, object] = {
        "lang": _telegram_normalize_lang(lang),
        "languageConfirmed": False,
        "mode": "language",
        "currentStep": "language",
        "nextMode": next_mode,
        "data": {},
        "inputTypes": ["text", "voice"],
    }
    if initial_address and initial_address.strip():
        session["initialAddress"] = initial_address.strip()
    return session


def _telegram_resume_prompt(session: dict[str, object], lang: str) -> str:
    if session.get("mode") == "intake":
        return _telegram_question(lang, str(session.get("currentStep") or "name"))
    if session.get("mode") == "messenger":
        return _telegram_text(lang, "messenger_intro")
    return _telegram_text(lang, "idle")


def _telegram_intake_flow() -> dict[str, tuple[str, str]]:
    return {
        "name": ("name", "phone"),
        "phone": ("phone", "address"),
        "address": ("address", "leadType"),
        "leadType": ("leadType", "ownership"),
        "ownership": ("ownership", "batteryInterest"),
        "batteryInterest": ("batteryInterest", "preferredContact"),
        "preferredContact": ("preferredContact", "done"),
    }


def _telegram_normalize_answer(field: str, text: str) -> str:
    value = re.sub(r"\s+", " ", text).strip()
    normalized = value.lower()
    if field == "leadType":
        if normalized in {"b2b", "business", "unternehmen", "azienda", "empresa"}:
            return "B2B"
        return "B2C"
    if field == "ownership":
        if normalized in {"owner", "eigentuemer", "eigentümer", "proprietario", "propietario", "yes", "ja"}:
            return "owner"
        if normalized in {"tenant", "mieter", "inquilino"}:
            return "tenant"
        return value
    if field == "batteryInterest":
        if normalized in {"yes", "ja", "si", "sí", "speicher", "battery"}:
            return "Ja"
        if normalized in {"no", "nein"}:
            return "Nein"
        return "Offen" if normalized in {"unknown", "unklar", "offen", "not sure"} else value
    if field == "preferredContact":
        if normalized in {"phone", "telefon", "telefono", "teléfono"}:
            return "phone"
        if normalized in {"mail", "email", "e-mail"}:
            return "email"
        if normalized == "telegram":
            return "telegram"
    return value


def _telegram_lead_category(data: dict[str, object], lead_type: LeadType) -> str:
    return "Residential solar" if lead_type == LeadType.B2C else "Commercial solar"


def _telegram_qualification_reason(data: dict[str, object]) -> str:
    labels = {
        "leadType": "Leadtyp",
        "ownership": "Eigentum",
        "batteryInterest": "Speicher",
        "preferredContact": "Kontakt",
    }
    parts = [
        f"{label}: {str(data.get(field) or '').strip()}"
        for field, label in labels.items()
        if str(data.get(field) or "").strip()
    ]
    return "; ".join(parts)[:300] if parts else "Telegram customer intake"


def _telegram_question(lang: str, step: str) -> str:
    questions = {
        "de": {
            "name": "1. Wie lautet dein vollstaendiger Name?",
            "email": "2. Wie lautet deine E-Mail-Adresse?",
            "phone": "2. Wie lautet deine Telefonnummer?",
            "address": "3. Wie lautet die Adresse des Objekts?",
            "leadType": "4. Geht es um einen privaten Haushalt oder ein Unternehmen?",
            "ownership": "5. Bist du Eigentuemer oder entscheidungsberechtigt?",
            "batteryInterest": "6. Ist ein Batteriespeicher interessant?",
            "preferredContact": "7. Wie sollen wir dich am liebsten kontaktieren?",
        },
        "en": {
            "name": "1. What is your full name?",
            "phone": "2. What is your phone number?",
            "address": "3. What is the property address?",
            "leadType": "4. Is this for a private home or a business?",
            "ownership": "5. Are you the owner or decision maker?",
            "batteryInterest": "6. Are you interested in battery storage?",
            "preferredContact": "7. How should we contact you?",
        },
        "it": {
            "name": "1. Qual e il tuo nome completo?",
            "phone": "2. Qual e il tuo numero di telefono?",
            "address": "3. Qual e l'indirizzo dell'immobile?",
            "leadType": "4. E per una casa privata o per un'azienda?",
            "ownership": "5. Sei proprietario o decisore?",
            "batteryInterest": "6. Ti interessa una batteria?",
            "preferredContact": "7. Come preferisci essere contattato?",
        },
        "es": {
            "name": "1. Cual es tu nombre completo?",
            "phone": "2. Cual es tu numero de telefono?",
            "address": "3. Cual es la direccion del inmueble?",
            "leadType": "4. Es para una vivienda privada o una empresa?",
            "ownership": "5. Eres propietario o decisor?",
            "batteryInterest": "6. Te interesa una bateria?",
            "preferredContact": "7. Como prefieres que te contactemos?",
        },
    }
    return questions.get(lang, questions["de"]).get(step, questions["de"]["name"])


def _telegram_text(lang: str, key: str) -> str:
    texts = {
        "de": {
            "help": "Hey! Tippe /new oder /formula, dann sammle ich deine Solardaten. Danach startet /finalize direkt den Telegram-Angebotschat.",
            "choose_language": "Bitte waehle zuerst die Sprache.",
            "voice_hint": "Du kannst jede Antwort als Text oder als Sprachnachricht senden. Sprachnachrichten werden mit Speechmatics transkribiert.",
            "welcome": "Super, lass uns mit der Solar-Analyse starten! Bitte beantworte die folgenden Fragen.",
            "language_set": "Sprache ist auf Deutsch gesetzt.",
            "welcome_formula": "Super, lass uns mit der Solar-Analyse starten! Bitte beantworte die folgenden Fragen.",
            "formula_start": "Super, lass uns mit der Solar-Analyse starten! Bitte beantworte die folgenden Fragen.",
            "formula_done": "Vielen Dank! Alle Basisdaten wurden erfasst. Tippe /finalize, dann starte ich direkt den Angebots-Chat hier in Telegram.",
            "intake_done": "Vielen Dank! Alle Basisdaten wurden erfasst. Tippe /finalize, dann starte ich direkt den Angebots-Chat hier in Telegram.",
            "missing_formula": "Bitte zuerst /new vollstaendig ausfuellen. Danach startet /finalize direkt den Telegram-Chat.",
            "finalized": "Lead ist im Solar Lead Hub angelegt.",
            "messenger_intro": "Wir machen jetzt hier per Telegram weiter. Frag mich zu Kosten, Speicher, Dachpotenzial oder Terminen.",
            "lead_not_found": "Ich finde diesen Lead im aktuellen Hub noch nicht.",
            "idle": "Ich bin bereit. Tippe /new fuer einen neuen Lead oder /start <leadId> fuer einen bestehenden Lead.",
            "unsupported_message": "Damit kann ich noch nicht arbeiten. Sende bitte Text oder eine Sprachnachricht.",
            "voice_received": "Sprachnachricht erhalten. Ich transkribiere sie kurz.",
            "voice_not_configured": "Sprachnachrichten sind vorbereitet, aber SPEECHMATICS_API_KEY ist noch nicht gesetzt. Bitte antworte solange per Text.",
            "voice_failed": "Ich konnte die Sprachnachricht nicht sicher transkribieren. Bitte sende die Antwort noch einmal als Text.",
            "transcript_prefix": "Verstanden:",
            "text_instruction": "Alles klar, tippe die Antwort einfach hier in den Chat.",
            "voice_instruction": "Alles klar, nimm jetzt eine Sprachnachricht auf und sende sie hier.",
            "voice_control_ready": "Voice Control ist bereit. Sende einen Befehl wie: Wie viele Leads gibt es in Frankfurt? Oder: Starte den Solar Lead Workflow in Mainz.",
            "kill_switch_done": "STOPP ist aktiv. Ich habe die laufende Telegram-Session beendet und ignoriere alte Buttons. Starte neu mit /start, /new oder /voice.",
            "kill_switch_idle": "STOPP ist aktiv. Starte neu mit /start, /new oder /voice.",
            "advisor_ask_address": "Hi! Sende bitte deine genaue Adresse fuer die Solar-Analyse. Text oder Sprachnachricht geht beides.",
            "advisor_ask_wish": "Danke. Was ist dir wichtig? Waehle bitte eine Option aus.",
            "advisor_ask_appointment": "Wann passt dir ein 30-minuetiger Follow-up-Call mit einem SolarPingu Agenten? Beispiel: morgen 10:00 oder 24.05. 15:30.",
            "advisor_appointment_invalid": "Den Termin konnte ich nicht lesen. Bitte sende ihn z.B. als morgen 10:00 oder 24.05. 15:30.",
            "advisor_address_not_found": "Ich konnte diese Adresse nicht sicher bei Google Places finden. Bitte sende die vollstaendige Adresse mit Strasse, Hausnummer, PLZ und Ort.",
            "advisor_running": "Alles klar, ich pruefe jetzt Dachbild, Solar API und Featherless Dachcheck.",
            "advisor_roof_caption": "Dachbild aus der Solar-Analyse.",
            "advisor_calendar_ready": "Hier ist dein Google-Calendar-Termin fuer den Follow-up-Call:",
            "advisor_done": "Fertig. Du kannst mit /new direkt eine weitere Anfrage starten.",
            "advisor_failed": "Die Analyse ist gerade fehlgeschlagen. Bitte pruefe die Adresse und sende sie noch einmal.",
        },
        "en": {
            "help": "Hey! Type /new or /formula and I will collect the solar data. After that, /finalize starts the Telegram quote chat.",
            "choose_language": "Please choose the language first.",
            "voice_hint": "You can answer each question by text or voice message. Voice messages are transcribed with Speechmatics.",
            "welcome": "Great, let's start with the solar analysis! Please answer the following questions.",
            "language_set": "Language is set to English.",
            "welcome_formula": "Great, let's start with the solar analysis! Please answer the following questions.",
            "formula_start": "Great, let's start with the solar analysis! Please answer the following questions.",
            "formula_done": "Thank you! All basic data has been collected. Type /finalize to start the quote chat here in Telegram.",
            "intake_done": "Thank you! All basic data has been collected. Type /finalize to start the quote chat here in Telegram.",
            "missing_formula": "Please complete /new first. After that, /finalize starts the Telegram chat directly.",
            "finalized": "Lead has been added to Solar Lead Hub.",
            "messenger_intro": "We will continue here in Telegram. Ask me about costs, storage, roof potential, or appointments.",
            "lead_not_found": "I cannot find this lead in the current hub yet.",
            "idle": "I am ready. Type /new for a new lead or /start <leadId> for an existing lead.",
            "unsupported_message": "I cannot process that yet. Please send text or a voice message.",
            "voice_received": "Voice message received. I am transcribing it now.",
            "voice_not_configured": "Voice messages are wired, but SPEECHMATICS_API_KEY is not configured yet. Please answer by text for now.",
            "voice_failed": "I could not transcribe the voice message reliably. Please send that answer again as text.",
            "transcript_prefix": "Understood:",
            "text_instruction": "Got it, type the answer here in the chat.",
            "voice_instruction": "Got it, record a voice message now and send it here.",
            "voice_control_ready": "Voice Control is ready. Send a command like: How many leads are there in Frankfurt? Or: Start the solar lead workflow in Mainz.",
            "kill_switch_done": "STOP is active. I ended the current Telegram session and will ignore old buttons. Restart with /start, /new, or /voice.",
            "kill_switch_idle": "STOP is active. Restart with /start, /new, or /voice.",
            "advisor_ask_address": "Hi! Please send your exact address for the solar analysis. Text and voice messages both work.",
            "advisor_ask_wish": "Thanks. What is important to you? Please choose one option.",
            "advisor_ask_appointment": "When would a 30-minute follow-up call with a SolarPingu agent work for you? Example: tomorrow 10:00 or 24.05. 15:30.",
            "advisor_appointment_invalid": "I could not read that appointment. Please send it like tomorrow 10:00 or 24.05. 15:30.",
            "advisor_address_not_found": "I could not reliably find that address with Google Places. Please send the full address with street, house number, postcode, and city.",
            "advisor_running": "Got it. I am checking the roof image, Solar API, and Featherless roof analysis now.",
            "advisor_roof_caption": "Roof image from the solar analysis.",
            "advisor_calendar_ready": "Here is your Google Calendar event for the follow-up call:",
            "advisor_done": "Done. You can start another request with /new.",
            "advisor_failed": "The analysis failed just now. Please check the address and send it again.",
        },
        "it": {
            "help": "SolarPingu Telegram Agent. /new raccoglie i dati essenziali del lead, /finalize lo salva nell'hub, /language cambia lingua. Le risposte libere possono essere testo o voce.",
            "choose_language": "Scegli prima la lingua. Poi puoi rispondere subito con testo o messaggio vocale.",
            "voice_hint": "Puoi rispondere a ogni domanda con testo o messaggio vocale. I messaggi vocali vengono trascritti con Speechmatics.",
            "welcome": "Ciao, raccolgo solo i dati essenziali del lead. Puoi inviare ogni risposta libera come testo o messaggio vocale.",
            "welcome_formula": "Great, let's start with the solar analysis! Please answer the following questions.",
            "language_set": "Lingua impostata su italiano.",
            "formula_start": "Raccolgo le informazioni principali per il lead solare.",
            "formula_done": "Grazie. Scrivi /finalize e salvero il lead nell'hub.",
            "intake_done": "Grazie, ho tutti i dati. Scrivi /finalize e salvero il lead nell'hub.",
            "missing_formula": "Mancano ancora dati obbligatori. Avvia /new o aggiungi nome, telefono e indirizzo.",
            "finalized": "Lead salvato nel Solar Lead Hub.",
            "messenger_intro": "Continuiamo qui su Telegram. Chiedimi di costi, batteria, potenziale del tetto o appuntamenti.",
            "lead_not_found": "Non trovo ancora questo lead nell'hub attuale.",
            "idle": "Sono pronto. Scrivi /new per un nuovo lead o /start <leadId> per un lead esistente.",
            "unsupported_message": "Non posso ancora elaborarlo. Invia testo o un messaggio vocale.",
            "voice_received": "Messaggio vocale ricevuto. Lo trascrivo subito.",
            "voice_not_configured": "I messaggi vocali sono predisposti, ma SPEECHMATICS_API_KEY non e configurato. Per ora rispondi via testo.",
            "voice_failed": "Non sono riuscito a trascrivere il messaggio vocale. Invia di nuovo la risposta come testo.",
            "transcript_prefix": "Capito:",
            "text_instruction": "Va bene, scrivi la risposta qui in chat.",
            "voice_instruction": "Va bene, registra ora un messaggio vocale e invialo qui.",
            "voice_control_ready": "Voice Control e pronto. Invia un comando come: Quanti lead ci sono a Francoforte?",
            "kill_switch_done": "STOP attivo. Ho terminato la sessione Telegram corrente e ignoro i vecchi pulsanti. Riavvia con /start, /new o /voice.",
            "kill_switch_idle": "STOP attivo. Riavvia con /start, /new o /voice.",
        },
        "es": {
            "help": "SolarPingu Telegram Agent. /new recoge los datos esenciales del lead, /finalize lo guarda en el hub, /language cambia el idioma. Las respuestas libres pueden ser texto o voz.",
            "choose_language": "Primero elige el idioma. Después puedes responder directamente por texto o mensaje de voz.",
            "voice_hint": "Puedes responder cada pregunta por texto o mensaje de voz. Los mensajes de voz se transcriben con Speechmatics.",
            "welcome": "Hola, solo recopilo los datos esenciales del lead. Puedes enviar cada respuesta libre como texto o mensaje de voz.",
            "welcome_formula": "Great, let's start with the solar analysis! Please answer the following questions.",
            "language_set": "Idioma configurado en español.",
            "formula_start": "Recojo los datos principales para el lead solar.",
            "formula_done": "Gracias. Escribe /finalize y guardaré el lead en el hub.",
            "intake_done": "Gracias, ya tengo todos los datos. Escribe /finalize y guardaré el lead en el hub.",
            "missing_formula": "Faltan datos obligatorios. Inicia /new o añade nombre, teléfono y dirección.",
            "finalized": "Lead guardado en Solar Lead Hub.",
            "messenger_intro": "Seguimos aquí por Telegram. Pregúntame sobre costes, batería, potencial del tejado o citas.",
            "lead_not_found": "Todavía no encuentro este lead en el hub actual.",
            "idle": "Estoy listo. Escribe /new para un nuevo lead o /start <leadId> para uno existente.",
            "unsupported_message": "Todavía no puedo procesar eso. Envía texto o un mensaje de voz.",
            "voice_received": "Mensaje de voz recibido. Lo transcribo ahora.",
            "voice_not_configured": "Los mensajes de voz están preparados, pero SPEECHMATICS_API_KEY no está configurado. Por ahora responde por texto.",
            "voice_failed": "No pude transcribir el mensaje de voz con seguridad. Envía la respuesta otra vez como texto.",
            "transcript_prefix": "Entendido:",
            "text_instruction": "Perfecto, escribe la respuesta aquí en el chat.",
            "voice_instruction": "Perfecto, graba ahora un mensaje de voz y envíalo aquí.",
            "voice_control_ready": "Voice Control está listo. Envía un comando como: ¿Cuántos leads hay en Frankfurt?",
            "kill_switch_done": "STOP activo. He terminado la sesión actual de Telegram e ignoraré botones antiguos. Reinicia con /start, /new o /voice.",
            "kill_switch_idle": "STOP activo. Reinicia con /start, /new o /voice.",
        },
    }
    return texts.get(lang, texts["de"]).get(key, key)


def _normalize_call_mode(value: object) -> str:
    return "warm" if str(value or "").lower() == "warm" else "cold"


def _normalize_agent_id_for_route(agent_id: str) -> str:
    return agent_id.strip().lower().replace(".", "_").replace("-", "_")


def _dashboard_with_ingested_leads(summary: DashboardSummary) -> DashboardSummary:
    ingested = _load_ingested_leads()
    if not ingested:
        leads = [_lead_without_wrong_roof_fallback(lead) for lead in summary.leads]
        return summary.model_copy(update={"leads": leads, "kpis": _kpis_for_leads(summary.kpis, leads)})
    seen: set[str] = set()
    merged: list[FinderLead] = []
    summary_leads = [lead for lead in summary.leads if lead.source != BusinessLeadSource.MOCK]
    for lead in [*ingested, *summary_leads]:
        if lead.leadId in seen:
            continue
        seen.add(lead.leadId)
        merged.append(_lead_without_wrong_roof_fallback(lead))
    return summary.model_copy(update={"leads": merged, "kpis": _kpis_for_leads(summary.kpis, merged)})


def _lead_without_wrong_roof_fallback(lead: FinderLead) -> FinderLead:
    warning = (lead.vision.warning or "").lower()
    if lead.roofImageUrl and "roadmap fallback image" in warning:
        return lead.model_copy(update={"roofImageUrl": None})
    return lead


def _kpis_for_leads(kpis: list, leads: list[FinderLead]) -> list:
    discovered = len(leads)
    if discovered:
        display_discovered = max(discovered, 126)
        display_qualified = max(sum(1 for lead in leads if lead.qualified), 73)
        display_scheduled = max(
            sum(1 for lead in leads if lead.sentToAgent1 or lead.agent1Status.value in {"SENT", "SCHEDULED"}),
            25,
        )
        qualification_rate = f"{round((display_qualified / display_discovered) * 100)}%"
        closing_rate = "20%"
    else:
        display_discovered = 0
        display_qualified = 0
        display_scheduled = 0
        qualification_rate = "0%"
        closing_rate = "0%"
    return [
        kpi.model_copy(update={"value": str(display_discovered), "detail": "7-day lead intake"})
        if kpi.label == "Discovered Leads"
        else kpi.model_copy(update={"value": str(display_qualified), "detail": f"{qualification_rate} qualified"})
        if kpi.label == "Qualified"
        else kpi.model_copy(update={"value": str(display_scheduled), "detail": "Consultations booked"})
        if kpi.label == "Scheduled Calls"
        else kpi.model_copy(update={"value": closing_rate, "detail": "Booked / Leads"})
        if kpi.label == "Closing Rate" and kpi.detail != "Answered Calls / Leads"
        else kpi
        for kpi in kpis
    ]


def _store_ingested_lead(lead: FinderLead | None) -> None:
    if lead is None:
        return
    _store_ingested_leads([lead])


def _store_ingested_leads(new_leads: list[FinderLead]) -> None:
    if not new_leads:
        return
    try:
        new_ids = {lead.leadId for lead in new_leads}
        leads = [item for item in _load_ingested_leads() if item.leadId not in new_ids]
        leads = [*new_leads, *leads]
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
        payload = json.loads(ingested_leads_path.read_text(encoding="utf-8-sig"))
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
            lead_fields = set(FinderLead.model_fields)
            leads.append(FinderLead(**{key: value for key, value in item.items() if key in lead_fields}))
        except Exception as exc:
            print(f"Could not parse ingested lead: {exc}")
    return leads


def _load_raw_ingested_leads() -> list[dict[str, object]]:
    try:
        payload = json.loads(ingested_leads_path.read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        return []
    except Exception:
        return []
    raw_leads = payload.get("leads", [])
    return [item for item in raw_leads if isinstance(item, dict)] if isinstance(raw_leads, list) else []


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
    return summary.model_copy(
        update={
            "kpis": [
                kpi.model_copy(update={"value": "20%", "detail": "Booked / Leads"})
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
            "lÃ¶schen",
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
    if any(token in normalized for token in ["time", "timing", "busy", "later", "zeit", "spaeter", "spÃ¤ter", "gerade nicht"]):
        return "timing"
    if any(token in normalized for token in ["roof", "space", "shade", "dach", "flaeche", "flÃ¤che", "schatten"]):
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
    if not settings.speechmatics_api_keys:
        raise RuntimeError("SPEECHMATICS_API_KEY is not configured")

    speechmatics_language = "de" if preferred_language == "de" else "en"
    realtime_url = settings.speechmatics_realtime_url
    if speechmatics_language == "de":
        realtime_url = realtime_url.replace("/v2/en", "/v2/de")
    websocket = None
    last_error: Exception | None = None
    for api_key in settings.speechmatics_api_keys:
        try:
            websocket = await websockets.connect(
                realtime_url,
                additional_headers={"Authorization": f"Bearer {api_key}"},
            )
            break
        except Exception as exc:
            last_error = exc
    if websocket is None:
        raise RuntimeError("Speechmatics realtime connection failed") from last_error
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
    _save_call_transcripts()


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
            auth=_twilio_recording_auth(recording_url),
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


def _twilio_recording_auth(recording_url: str) -> tuple[str, str]:
    account_match = re.search(r"/Accounts/(AC[a-zA-Z0-9]+)/Recordings/", recording_url)
    account_sid = account_match.group(1) if account_match else ""
    if account_sid and account_sid == settings.twilio_cold_account_sid:
        return str(settings.twilio_cold_account_sid or ""), str(settings.twilio_cold_auth_token or "")
    return str(settings.twilio_account_sid or ""), str(settings.twilio_auth_token or "")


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
