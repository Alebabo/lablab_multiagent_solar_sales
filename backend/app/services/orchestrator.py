import hashlib
from collections import deque
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Any

from app.config import Settings, get_settings
from app.models import (
    AddressEvaluationRequest,
    Agent1DeliveryResult,
    Agent1RunRequest,
    AgentId,
    AgentInfo,
    AgentRunRecord,
    AgentRunRequest,
    AgentRunResponse,
    AgentStatus,
    BusinessSearchRequest,
    DashboardKpi,
    DashboardSummary,
    FinderRunResponse,
    FinderTraceEvent,
    WorkflowRequest,
    WorkflowResponse,
    WebsiteLeadNormalizeRequest,
    model_to_jsonable,
)
from app.services.agent1 import Agent1WebhookService
from app.services.evaluation import EvaluationService
from app.services.finder import BusinessFinderService
from app.services.lead_normalizer import WebsiteLeadNormalizer


TraceCallback = Callable[[FinderTraceEvent], Awaitable[None]]


class OrchestratorService:
    def __init__(
        self,
        settings: Settings | None = None,
        evaluation_service: EvaluationService | None = None,
        finder_service: BusinessFinderService | None = None,
        agent1_service: Agent1WebhookService | None = None,
        lead_normalizer: WebsiteLeadNormalizer | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.evaluation_service = evaluation_service or EvaluationService(self.settings)
        self.finder_service = finder_service or BusinessFinderService(
            settings=self.settings,
            evaluation_service=self.evaluation_service,
        )
        self.agent1_service = agent1_service or Agent1WebhookService(self.settings)
        self.lead_normalizer = lead_normalizer or WebsiteLeadNormalizer()
        self._agents = _default_agents()
        self._runs: deque[AgentRunRecord] = deque(maxlen=12)
        self._last_finder: FinderRunResponse | None = None

    def dashboard_summary(self) -> DashboardSummary:
        return DashboardSummary(
            kpis=self._kpis(),
            agents=list(self._agents.values()),
            recentRuns=list(self._runs),
            leads=self._last_finder.leads if self._last_finder else [],
            warnings=self._warnings(),
        )

    async def run_agent(
        self,
        agent_id: str,
        request: AgentRunRequest,
    ) -> AgentRunResponse:
        normalized_id = _normalize_agent_id(agent_id)
        if normalized_id == AgentId.FINDER:
            run = await self._run_finder(request.city)
        elif normalized_id == AgentId.AGENT2:
            run = await self._run_agent2(request.address)
        elif normalized_id == AgentId.AGENT1_1:
            run = self._run_agent1_1(request.lead)
        elif normalized_id == AgentId.AGENT1:
            run = await self._run_agent1(request.lead)
        elif normalized_id == AgentId.ORCHESTRATOR:
            workflow = await self.run_workflow(WorkflowRequest(city=request.city))
            return AgentRunResponse(run=workflow.run, dashboard=workflow.dashboard)
        else:
            raise ValueError(f"Unknown agent id: {agent_id}")
        return AgentRunResponse(run=run, dashboard=self.dashboard_summary())

    async def run_workflow(
        self,
        request: WorkflowRequest,
        trace_callback: TraceCallback | None = None,
    ) -> WorkflowResponse:
        self._set_agent(
            AgentId.ORCHESTRATOR,
            AgentStatus.RUNNING,
            f"Workflow für {request.city} gestartet",
        )
        finder = await self.finder_service.run(
            BusinessSearchRequest(city=request.city),
            trace_callback=trace_callback,
        )
        self._last_finder = finder
        self._set_agent(
            AgentId.FINDER,
            AgentStatus.DONE,
            f"{finder.qualifiedCount} von {finder.discoveredCount} Leads qualifiziert",
            finder.runId,
        )
        status = AgentStatus.DONE if finder.qualifiedCount else AgentStatus.WARNING
        message = (
            f"Workflow fertig: {finder.qualifiedCount} qualifiziert, "
            f"{finder.sentToAgent1Count} an Agent 1 gesendet"
        )
        run = self._record_run(
            agent_id=AgentId.ORCHESTRATOR,
            status=status,
            message=message,
            result=model_to_jsonable(finder),
        )
        self._set_agent(AgentId.ORCHESTRATOR, status, message, run.runId)
        self._set_agent(
            AgentId.AGENT2,
            AgentStatus.DONE,
            "Agent 2 wurde im Finder-Workflow für Kandidaten ausgeführt",
            run.runId,
        )
        self._set_agent(
            AgentId.AGENT1,
            AgentStatus.DONE if finder.sentToAgent1Count else AgentStatus.WARNING,
            (
                f"{finder.sentToAgent1Count} Webhook-Übergaben"
                if finder.sentToAgent1Count
                else "Keine Webhook-Übergabe oder Webhook nicht konfiguriert"
            ),
            run.runId,
        )
        return WorkflowResponse(
            run=run,
            dashboard=self.dashboard_summary(),
            finder=finder,
        )

    async def _run_finder(self, city: str) -> AgentRunRecord:
        self._set_agent(AgentId.FINDER, AgentStatus.RUNNING, f"Scanne {city}")
        finder = await self.finder_service.run(BusinessSearchRequest(city=city))
        self._last_finder = finder
        status = AgentStatus.DONE if finder.qualifiedCount else AgentStatus.WARNING
        run = self._record_run(
            agent_id=AgentId.FINDER,
            status=status,
            message=f"{finder.discoveredCount} gefunden, {finder.qualifiedCount} qualifiziert",
            result=model_to_jsonable(finder),
        )
        self._set_agent(AgentId.FINDER, status, run.message, run.runId)
        return run

    async def _run_agent2(self, address: str) -> AgentRunRecord:
        self._set_agent(AgentId.AGENT2, AgentStatus.RUNNING, "Solar-Potenzial wird geprüft")
        decision = await self.evaluation_service.evaluate(AddressEvaluationRequest(address=address))
        status = AgentStatus.DONE if decision.decision.value != "REJECT" else AgentStatus.WARNING
        run = self._record_run(
            agent_id=AgentId.AGENT2,
            status=status,
            message=f"{decision.estimatedKwPeak:.1f} kWp, Entscheidung {decision.decision.value}",
            result=model_to_jsonable(decision),
        )
        self._set_agent(AgentId.AGENT2, status, run.message, run.runId)
        return run

    def _run_agent1_1(self, raw_lead: dict[str, Any]) -> AgentRunRecord:
        self._set_agent(AgentId.AGENT1_1, AgentStatus.RUNNING, "Website-Lead wird normalisiert")
        normalized = self.lead_normalizer.normalize(WebsiteLeadNormalizeRequest(raw=raw_lead))
        status = AgentStatus.DONE if normalized.confidence >= 0.45 else AgentStatus.WARNING
        run = self._record_run(
            agent_id=AgentId.AGENT1_1,
            status=status,
            message=f"Lead {normalized.leadId} mit {normalized.confidence:.0%} Vertrauen normalisiert",
            result=model_to_jsonable(normalized),
        )
        self._set_agent(AgentId.AGENT1_1, status, run.message, run.runId)
        return run

    async def _run_agent1(self, lead: dict[str, Any]) -> AgentRunRecord:
        self._set_agent(AgentId.AGENT1, AgentStatus.RUNNING, "Webhook für Call/Video/E-Mail wird gesendet")
        payload = Agent1RunRequest(**lead) if lead else Agent1RunRequest()
        delivery = await self.agent1_service.send_lead(
            payload=payload.model_dump(mode="json"),
            idempotency_key=payload.leadId,
        )
        status = _agent1_status(delivery)
        run = self._record_run(
            agent_id=AgentId.AGENT1,
            status=status,
            message=delivery.warning or f"Agent 1 Webhook {delivery.status.value}",
            result=model_to_jsonable(delivery),
        )
        self._set_agent(AgentId.AGENT1, status, run.message, run.runId)
        return run

    def _record_run(
        self,
        agent_id: AgentId,
        status: AgentStatus,
        message: str,
        result: dict[str, Any],
    ) -> AgentRunRecord:
        run_id = _run_id(agent_id.value)
        run = AgentRunRecord(
            runId=run_id,
            agentId=agent_id,
            status=status,
            message=message,
            result=result,
        )
        self._runs.appendleft(run)
        return run

    def _set_agent(
        self,
        agent_id: AgentId,
        status: AgentStatus,
        message: str,
        run_id: str | None = None,
    ) -> None:
        current = self._agents[agent_id]
        self._agents[agent_id] = current.model_copy(
            update={
                "status": status,
                "lastMessage": message,
                "lastRunId": run_id or current.lastRunId,
            }
        )

    def _kpis(self) -> list[DashboardKpi]:
        finder = self._last_finder
        discovered = finder.discoveredCount if finder else 0
        qualified = finder.qualifiedCount if finder else 0
        sent = finder.sentToAgent1Count if finder else 0
        conversion = f"{round((qualified / discovered) * 100)}%" if discovered else "0%"
        closing_rate = f"{round((sent / discovered) * 100)}%" if discovered else "0%"
        return [
            DashboardKpi(label="Gefundene Leads", value=str(discovered), detail="Finder-Agent"),
            DashboardKpi(label="Qualifiziert", value=str(qualified), detail=conversion),
            DashboardKpi(label="Scheduled Calls", value=str(sent), detail="Agent 1 Termine"),
            DashboardKpi(label="Closing Rate", value=closing_rate, detail="Agent 1 / Leads"),
        ]

    def _warnings(self) -> list[str]:
        warnings: list[str] = []
        if self.settings.use_mock_geocoding:
            warnings.append("Geocoding läuft im Mock-Modus")
        if self.settings.use_mock_solar:
            warnings.append("Solar API läuft im Mock-Modus")
        if self.settings.use_mock_places:
            warnings.append("Places läuft im Mock-Modus")
        return warnings


def _default_agents() -> dict[AgentId, AgentInfo]:
    return {
        AgentId.ORCHESTRATOR: AgentInfo(
            id=AgentId.ORCHESTRATOR,
            name="Orchestrator-Agent",
            role="Sprachgebundene Workflow-Steuerung",
            connection="Dashboard/API",
            status=AgentStatus.READY,
        ),
        AgentId.AGENT1: AgentInfo(
            id=AgentId.AGENT1,
            name="Agent 1 Call-Agent",
            role="Call, Video und E-Mail",
            connection="Webhook",
            status=AgentStatus.READY,
        ),
        AgentId.AGENT2: AgentInfo(
            id=AgentId.AGENT2,
            name="Agent 2 Solar-Expert",
            role="Google APIs, Angebote und Recherche",
            connection="Geocoding/Solar/Maps",
            status=AgentStatus.READY,
        ),
        AgentId.AGENT1_1: AgentInfo(
            id=AgentId.AGENT1_1,
            name="Agent 1.1 Lead-Normalizer",
            role="Website-Leads normalisieren",
            connection="Flexible JSON API",
            status=AgentStatus.READY,
        ),
        AgentId.FINDER: AgentInfo(
            id=AgentId.FINDER,
            name="Finder-Agent",
            role="B2B-Leads finden",
            connection="Google Places",
            status=AgentStatus.READY,
        ),
    }


def _normalize_agent_id(agent_id: str) -> AgentId:
    normalized = agent_id.strip().lower().replace(".", "_").replace("-", "_")
    return AgentId(normalized)


def _agent1_status(delivery: Agent1DeliveryResult) -> AgentStatus:
    if delivery.status.value in {"SENT", "SCHEDULED"}:
        return AgentStatus.DONE
    if delivery.status.value == "SKIPPED":
        return AgentStatus.WARNING
    return AgentStatus.ERROR


def _run_id(prefix: str) -> str:
    timestamp = datetime.now(UTC).strftime("%Y%m%d%H%M%S")
    digest = hashlib.sha256(f"{prefix}:{timestamp}".encode("utf-8")).hexdigest()
    return f"{prefix.upper()}-{timestamp}-{digest[:6].upper()}"
