from __future__ import annotations

import json
import re
from typing import Any

import httpx
from pydantic import ValidationError

from app.config import Settings, get_settings
from app.models import ManagerCommandPlan, ManagerCommandRequest, ManagerTaskPlanItem

VISIBLE_AGENT_IDS = {"orchestrator", "finder", "qualification", "agent2", "ghosting"}


class ManagerPlannerService:
    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()

    async def plan(self, request: ManagerCommandRequest) -> ManagerCommandPlan:
        if is_call_next_lead_command(request.command):
            return build_call_next_lead_plan(request.command)
        if self.settings.featherless_api_key:
            try:
                return await self._plan_with_featherless(request.command)
            except (
                httpx.HTTPError,
                KeyError,
                IndexError,
                TypeError,
                ValueError,
                json.JSONDecodeError,
                ValidationError,
            ):
                pass
        return build_fallback_plan(request.command)

    async def _plan_with_featherless(self, command: str) -> ManagerCommandPlan:
        payload = {
            "model": self.settings.featherless_manager_model,
            "temperature": 0.1,
            "max_tokens": 700,
            "messages": [
                {
                    "role": "system",
                    "content": (
                        "Du bist der Manager Agent von SolarPingu Voice Swarm. "
                        "Leite aus einem deutschen Voice- oder Chat-Command kompakte "
                        "Tasks fuer ein Solar-Lead-Automation-Backend ab. Antworte nur "
                        "als JSON-Objekt mit command, city, intent, answerMode und tasks. "
                        "tasks ist eine Liste aus title, detail, agentId, action. "
                        "Erlaubte agentId-Werte: orchestrator, finder, qualification, "
                        "agent2, ghosting. answerMode ist direct oder workflow."
                    ),
                },
                {"role": "user", "content": command},
            ],
        }
        timeout = httpx.Timeout(self.settings.external_api_timeout_seconds)
        async with httpx.AsyncClient(timeout=timeout) as client:
            response = await client.post(
                f"{self.settings.featherless_base_url.rstrip('/')}/chat/completions",
                headers={
                    "Authorization": f"Bearer {self.settings.featherless_api_key}",
                    "Content-Type": "application/json",
                },
                json=payload,
            )
            response.raise_for_status()
        content = response.json()["choices"][0]["message"]["content"]
        parsed = _parse_json_object(str(content))
        return normalize_plan(command, parsed)


def normalize_plan(command: str, payload: dict[str, Any]) -> ManagerCommandPlan:
    fallback = build_fallback_plan(command)
    raw_tasks = payload.get("tasks")
    tasks = [_normalize_task(task) for task in raw_tasks if isinstance(task, dict)] if isinstance(raw_tasks, list) else []
    if not tasks:
        tasks = fallback.tasks

    city = str(payload.get("city") or fallback.city).strip()[:120] or fallback.city
    intent = str(payload.get("intent") or fallback.intent).strip()[:80] or fallback.intent
    answer_mode = str(payload.get("answerMode") or payload.get("answer_mode") or fallback.answerMode).strip().lower()
    if answer_mode not in {"direct", "workflow"}:
        answer_mode = fallback.answerMode

    return ManagerCommandPlan(
        command=command,
        city=city,
        intent=intent,
        answerMode=answer_mode,
        tasks=tasks,
    )


def build_fallback_plan(command: str) -> ManagerCommandPlan:
    if is_call_next_lead_command(command):
        return build_call_next_lead_plan(command)

    city = extract_city(command) or "Frankfurt am Main"
    lead_count = is_lead_count_question(command)
    tasks = [
        ManagerTaskPlanItem(
            title="Command verstehen",
            detail=f"Manager liest Intent, Stadt und Ziel-Agenten aus: {city}.",
            agentId="orchestrator",
            action="plan",
        ),
        ManagerTaskPlanItem(
            title="Finder Agent aufrufen",
            detail=f"Finder sucht und zaehlt passende Solar-Leads in {city}.",
            agentId="finder",
            action="finder",
        ),
    ]
    if not lead_count:
        tasks.extend(
            [
                ManagerTaskPlanItem(
                    title="Solar Experten Agent aufrufen",
                    detail="Agent 2 bewertet Dachbild, kWp, Profitabilitaet und Entscheidung.",
                    agentId="agent2",
                    action="agent2",
                ),
                ManagerTaskPlanItem(
                    title="Qualification pruefen",
                    detail="Qualification prueft Lead-Daten, Verkaufsreife und Prioritaet.",
                    agentId="qualification",
                    action="qualification",
                ),
                ManagerTaskPlanItem(
                    title="Call Agent starten",
                    detail="Call Agent startet die Call-, Video- und E-Mail-Pipeline fuer Agent 1.",
                    agentId="ghosting",
                    action="call_pipeline",
                ),
            ]
        )
    return ManagerCommandPlan(
        command=command,
        city=city,
        intent="lead_count" if lead_count else "workflow",
        answerMode="direct" if lead_count else "workflow",
        tasks=tasks,
    )


def build_call_next_lead_plan(command: str) -> ManagerCommandPlan:
    return ManagerCommandPlan(
        command=command,
        city="",
        intent="call_next_lead",
        answerMode="direct",
        tasks=[
            ManagerTaskPlanItem(
                title="Ersten Lead auswaehlen",
                detail="Task Manager nimmt den ersten vorhandenen Dashboard-Lead als Kontext.",
                agentId="orchestrator",
                action="select_next_lead",
            ),
            ManagerTaskPlanItem(
                title="Twilio Testcall starten",
                detail="Call Agent startet den Call mit Lead-Kontext; angerufen wird nur die Default-Testnummer.",
                agentId="ghosting",
                action="call_next_lead",
            ),
        ],
    )


def extract_city(command: str) -> str | None:
    cleaned = command.strip().rstrip("?.!,")
    patterns = [
        r"\bin\s+der\s+stadt\s+(.+)$",
        r"\bin\s+(.+)$",
        r"\bfuer\s+(.+)$",
        r"\bfür\s+(.+)$",
    ]
    for pattern in patterns:
        match = re.search(pattern, cleaned, re.IGNORECASE)
        if match:
            city = match.group(1).strip().rstrip("?.!,")
            return city[:120] or None
    return None


def is_lead_count_question(command: str) -> bool:
    normalized = command.lower()
    return "lead" in normalized and any(token in normalized for token in ("wie viele", "wieviele", "anzahl", "count"))


def is_call_next_lead_command(command: str) -> bool:
    normalized = command.lower()
    normalized = normalized.replace("ä", "ae").replace("ö", "oe").replace("ü", "ue")
    has_call = any(token in normalized for token in ("ruf", "rufe", "anruf", "anrufen", "call"))
    has_lead = "lead" in normalized
    has_selection = any(
        token in normalized
        for token in ("naechst", "nächst", "next", "weiter", "erst", "ersten", "erste", "1.", "first")
    )
    return has_call and has_lead and has_selection


def _normalize_task(task: dict[str, Any]) -> ManagerTaskPlanItem:
    title = str(task.get("title") or task.get("name") or "Manager Task").strip()[:90]
    detail = str(task.get("detail") or task.get("description") or "Task wird abgearbeitet.").strip()[:280]
    agent_id = _normalize_agent_id(str(task.get("agentId") or task.get("agent_id") or "orchestrator"))
    action = str(task.get("action") or agent_id).strip().lower()[:50] or agent_id
    return ManagerTaskPlanItem(title=title, detail=detail, agentId=agent_id, action=action)


def _normalize_agent_id(value: str) -> str:
    normalized = value.strip().lower().replace("-", "_").replace(" ", "_")
    aliases = {
        "manager": "orchestrator",
        "manager_agent": "orchestrator",
        "orchestrator_agent": "orchestrator",
        "solar": "agent2",
        "solar_expert": "agent2",
        "feasibility": "agent2",
        "feasibility_ops": "agent2",
        "agent_2": "agent2",
        "qualification_agent": "qualification",
        "qualifier": "qualification",
        "finder_agent": "finder",
        "agent_1": "ghosting",
        "agent1": "ghosting",
        "call": "ghosting",
        "call_agent": "ghosting",
        "ghosting_recovery": "ghosting",
        "recovery": "ghosting",
    }
    agent_id = aliases.get(normalized, normalized)
    return agent_id if agent_id in VISIBLE_AGENT_IDS else "orchestrator"


def _parse_json_object(text: str) -> dict[str, Any]:
    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = cleaned.removeprefix("```json").removeprefix("```").strip()
        cleaned = cleaned.removesuffix("```").strip()
    try:
        parsed = json.loads(cleaned)
    except json.JSONDecodeError:
        start = cleaned.find("{")
        end = cleaned.rfind("}") + 1
        if start < 0 or end <= start:
            raise
        parsed = json.loads(cleaned[start:end])
    if not isinstance(parsed, dict):
        raise ValueError("manager output must be a JSON object")
    return parsed
