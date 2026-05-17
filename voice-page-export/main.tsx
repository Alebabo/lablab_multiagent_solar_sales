import React, { useEffect, useMemo, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import {
  Activity,
  ArrowRight,
  Bot,
  Mail,
  PhoneCall,
  Plus,
  Play,
  Search,
  Send,
  Square,
  SunMedium
} from "lucide-react";
import { loadCallTranscripts, loadDashboard, planManagerCommand, runLeadAgent1, runTwilioDefaultCall, runWorkflow, runWorkflowStream } from "./api";
import type {
  AgentId,
  AgentRunResponse,
  AgentStatus,
  CallTranscriptItem,
  CallMode,
  DashboardSummary,
  FinderLead,
  FinderTraceEvent,
  LeadType,
  ManagerTaskPlanItem,
  SwarmAgentId,
  WorkflowResponse
} from "./types";
import "./styles.css";

type SwarmStatus = "idle" | "active" | "success" | "error" | "blocked";
type VoiceMode = "idle" | "standby" | "listening" | "transcribing" | "orchestrating" | "error";

type SwarmAgent = {
  id: SwarmAgentId;
  name: string;
  role: string;
  status: SwarmStatus;
  step: string;
  position: string;
  logs: string[];
};

type ManagerTask = {
  title: string;
  detail: string;
  agentId: SwarmAgent["id"];
  action: string;
  status: "queued" | "running" | "done";
};

type ChatMessage = {
  id: string;
  role: "user" | "manager";
  text: string;
  links?: Array<{ label: string; href: string }>;
};

type ManualLeadForm = {
  businessName: string;
  leadType: LeadType;
  category: string;
  address: string;
  phone: string;
  website: string;
  estimatedKwPeak: string;
};

const defaultCity = "Frankfurt am Main";
const agent1TestPhoneNumber = "+491631501562";

const fallbackSummary: DashboardSummary = {
  kpis: [
    { label: "Gefundene Leads", value: "0", detail: "Finder-Agent" },
    { label: "Qualifiziert", value: "0", detail: "0%" },
    { label: "Scheduled Calls", value: "0", detail: "Agent 1 Termine" },
    { label: "Closing Rate", value: "0%", detail: "Agent 1 / Leads" }
  ],
  agents: [],
  recentRuns: [],
  leads: [],
  warnings: []
};

const emptyManualLeadForm: ManualLeadForm = {
  businessName: "",
  leadType: "B2B",
  category: "",
  address: "",
  phone: "",
  website: "",
  estimatedKwPeak: ""
};

function App() {
  if (window.location.pathname === "/voice") return <VoicePage />;
  if (window.location.pathname === "/agent-log") return <AgentLogPage />;
  return <DashboardPage />;
}

function DashboardPage() {
  const [summary, setSummary] = useState<DashboardSummary>(fallbackSummary);
  const [error, setError] = useState<string | null>(null);
  const [leadFilter, setLeadFilter] = useState<"ALL" | LeadType>("ALL");
  const [selectedLeadId, setSelectedLeadId] = useState<string | null>(
    () => new URLSearchParams(window.location.search).get("leadId")
  );
  const [showManualLeadForm, setShowManualLeadForm] = useState(false);
  const [manualLeadForm, setManualLeadForm] = useState<ManualLeadForm>(emptyManualLeadForm);
  const [startingLeadIds, setStartingLeadIds] = useState<Set<string>>(new Set());
  const [leadNotice, setLeadNotice] = useState<string | null>(null);
  const [leadTranscripts, setLeadTranscripts] = useState<CallTranscriptItem[]>([]);

  useEffect(() => {
    loadDashboard()
      .then((dashboard) => {
        setSummary(normalizeDashboard(dashboard));
      })
      .catch((err: Error) => setError(err.message));
  }, []);

  const visibleLeads = useMemo(
    () => summary.leads.filter((lead) => leadFilter === "ALL" || lead.leadType === leadFilter),
    [leadFilter, summary.leads]
  );
  const selectedLead = useMemo(
    () => (
      visibleLeads.find((lead) => lead.leadId === selectedLeadId)
      ?? visibleLeads[0]
      ?? null
    ),
    [selectedLeadId, visibleLeads]
  );

  useEffect(() => {
    if (!selectedLead) {
      setLeadTranscripts([]);
      return;
    }

    let cancelled = false;
    const refreshTranscripts = async () => {
      try {
        const response = await loadCallTranscripts(selectedLead.leadId);
        if (!cancelled) setLeadTranscripts(response.items);
      } catch {
        if (!cancelled) setLeadTranscripts([]);
      }
    };

    void refreshTranscripts();
    const intervalId = window.setInterval(() => void refreshTranscripts(), 6000);
    return () => {
      cancelled = true;
      window.clearInterval(intervalId);
    };
  }, [selectedLead]);

  function updateManualLeadField<Key extends keyof ManualLeadForm>(
    field: Key,
    value: ManualLeadForm[Key],
  ) {
    setManualLeadForm((current) => ({ ...current, [field]: value }));
  }

  function handleAddManualLead(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const businessName = manualLeadForm.businessName.trim();
    if (!businessName) return;

    const estimatedKwPeak = Math.max(Number(manualLeadForm.estimatedKwPeak) || 0, 0);
    const leadId = `MANUAL-${Date.now()}`;
    const lead: FinderLead = {
      leadId,
      source: "MOCK",
      leadType: manualLeadForm.leadType,
      businessName,
      category: manualLeadForm.category.trim() || "Manuell",
      address: manualLeadForm.address.trim() || "Adresse offen",
      phone: manualLeadForm.phone.trim() || null,
      website: manualLeadForm.website.trim() || null,
      googleMapsUrl: null,
      googlePlacePhotoUrl: null,
      rating: null,
      roofImageUrl: null,
      solar: {
        estimatedKwPeak,
        yearlyEnergyKwh: Math.round(estimatedKwPeak * 900),
        panelCount: Math.round(estimatedKwPeak / 0.42),
        profitabilityScore: estimatedKwPeak >= 8 ? 0.7 : 0.45,
        decision: estimatedKwPeak >= 8 ? "PURSUE" : "NURTURE"
      },
      vision: {
        visualSolarPotentialScore: estimatedKwPeak >= 8 ? 0.72 : 0.5,
        roofType: "manual_entry",
        blockers: [],
        confidence: 0.5
      },
      qualified: true,
      qualificationReason: "Manuell im Dashboard hinzugefügt.",
      sentToAgent1: false,
      agent1Status: "SCHEDULED",
      agent1Warning: null
    };

    setSummary((current) => withManualLead(current, lead));
    setSelectedLeadId(leadId);
    setLeadFilter("ALL");
    setManualLeadForm(emptyManualLeadForm);
    setShowManualLeadForm(false);
  }

  async function handleStartLead(lead: FinderLead, callMode: CallMode) {
    if (startingLeadIds.has(lead.leadId)) return;
    setStartingLeadIds((current) => new Set(current).add(lead.leadId));
    setLeadNotice(null);
    setError(null);
    try {
      const response = await runTwilioDefaultCall(lead, callMode);
      setSelectedLeadId(lead.leadId);
      setLeadNotice(`${lead.businessName}: ${callMode === "warm" ? "Warm Call" : "Cold Call"} an ${response.to} gestartet (${response.status}).`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Lead konnte nicht gestartet werden");
    } finally {
      setStartingLeadIds((current) => {
        const next = new Set(current);
        next.delete(lead.leadId);
        return next;
      });
    }
  }

  return (
    <main>
      <header className="topbar">
        <div>
          <p className="eyebrow">PinguSolarAI</p>
          <h1>Agent Control Dashboard</h1>
        </div>
        <div className="top-actions">
          <button
            className="icon-button"
            onClick={() => window.location.assign("/voice")}
            title="Zur Sprachregistrierung"
            aria-label="Zur Sprachregistrierung"
          >
            <ArrowRight size={20} />
          </button>
        </div>
      </header>

      {error ? <div className="error-line">{error}</div> : null}
      {leadNotice ? <div className="notice-line">{leadNotice}</div> : null}
      {summary.warnings.length ? (
        <section className="warning-row">
          {summary.warnings.map((warning) => (
            <span key={warning}>{warning}</span>
          ))}
        </section>
      ) : null}

      <section className="kpi-grid">
        {summary.kpis.map((kpi) => (
          <article className="kpi-card" key={kpi.label}>
            <span>{kpi.label}</span>
            <strong>{kpi.value}</strong>
            <small>{kpi.detail}</small>
          </article>
        ))}
      </section>

      <section className="leads-workspace" id="leads">
        <div className="leads-panel">
          <div className="section-head">
            <h2>Leads</h2>
            <div className="lead-head-actions">
              <div className="filter-tabs" aria-label="Leads filtern">
                {(["ALL", "B2B", "B2C"] as const).map((filter) => (
                  <button
                    className={leadFilter === filter ? "active" : ""}
                    key={filter}
                    onClick={() => setLeadFilter(filter)}
                  >
                    {filter === "ALL" ? "Alle" : filter}
                  </button>
                ))}
              </div>
              <button
                className="icon-button"
                onClick={() => setShowManualLeadForm((open) => !open)}
                title="Lead hinzufügen"
                aria-label="Lead hinzufügen"
              >
                <Plus size={18} />
              </button>
            </div>
          </div>
          {showManualLeadForm ? (
            <form className="manual-lead-form" onSubmit={handleAddManualLead}>
              <label>
                Firma
                <input
                  value={manualLeadForm.businessName}
                  onChange={(event) => updateManualLeadField("businessName", event.target.value)}
                  placeholder="z. B. Autohaus Schneider"
                  required
                />
              </label>
              <label>
                Typ
                <select
                  value={manualLeadForm.leadType}
                  onChange={(event) => updateManualLeadField("leadType", event.target.value as LeadType)}
                >
                  <option value="B2B">B2B</option>
                  <option value="B2C">B2C</option>
                </select>
              </label>
              <label>
                Kategorie
                <input
                  value={manualLeadForm.category}
                  onChange={(event) => updateManualLeadField("category", event.target.value)}
                  placeholder="Autohaus, Logistik, Privat"
                />
              </label>
              <label>
                Adresse
                <input
                  value={manualLeadForm.address}
                  onChange={(event) => updateManualLeadField("address", event.target.value)}
                  placeholder="Straße, Stadt"
                />
              </label>
              <label>
                Telefon
                <input
                  value={manualLeadForm.phone}
                  onChange={(event) => updateManualLeadField("phone", event.target.value)}
                  placeholder="+49 ..."
                />
              </label>
              <label>
                Website
                <input
                  value={manualLeadForm.website}
                  onChange={(event) => updateManualLeadField("website", event.target.value)}
                  placeholder="https://..."
                />
              </label>
              <label>
                kWp
                <input
                  inputMode="decimal"
                  value={manualLeadForm.estimatedKwPeak}
                  onChange={(event) => updateManualLeadField("estimatedKwPeak", event.target.value)}
                  placeholder="0.0"
                />
              </label>
              <div className="manual-lead-actions">
                <button type="button" className="secondary-action" onClick={() => setShowManualLeadForm(false)}>
                  Abbrechen
                </button>
                <button type="submit" className="primary-action">
                  Hinzufügen
                </button>
              </div>
            </form>
          ) : null}
          <div className="lead-list">
            {visibleLeads.length ? (
              visibleLeads.map((lead) => (
                <button
                  id={`lead-${lead.leadId}`}
                  className={selectedLead?.leadId === lead.leadId ? "lead-row selected" : "lead-row"}
                  key={lead.leadId}
                  onClick={() => setSelectedLeadId(lead.leadId)}
                >
                  <span className={`lead-type ${lead.leadType.toLowerCase()}`}>{lead.leadType}</span>
                  <div>
                    <strong>{lead.businessName}</strong>
                    <p>{lead.category} · {lead.address}</p>
                  </div>
                  <em>{lead.solar.estimatedKwPeak.toFixed(1)} kWp</em>
                </button>
              ))
            ) : (
              <div className="empty-state">
                Noch keine Leads. Starte den Finder oder den Voice Workflow.
              </div>
            )}
          </div>
        </div>

        <LeadDetail
          lead={selectedLead}
          transcripts={leadTranscripts}
          onStartLead={(lead, callMode) => void handleStartLead(lead, callMode)}
          starting={selectedLead ? startingLeadIds.has(selectedLead.leadId) : false}
        />
      </section>
    </main>
  );
}

function LeadDetail({
  lead,
  transcripts,
  onStartLead,
  starting,
}: {
  lead: FinderLead | null;
  transcripts: CallTranscriptItem[];
  onStartLead: (lead: FinderLead, callMode: CallMode) => void;
  starting: boolean;
}) {
  const [callMode, setCallMode] = useState<CallMode>("cold");

  if (!lead) {
    return (
      <aside className="lead-detail-panel">
        <div className="lead-image-placeholder">Kein Lead ausgewählt</div>
      </aside>
    );
  }

  const imageUrl = lead.roofImageUrl;
  return (
    <aside className="lead-detail-panel">
      <div className="lead-detail-image">
        {imageUrl ? (
          <img src={imageUrl} alt={`${lead.businessName} Dachbild`} />
        ) : (
          <div className="lead-image-placeholder">Kein Dachbild der Adresse verfügbar</div>
        )}
      </div>
      <div className="lead-detail-copy">
        <div className="lead-detail-title">
          <div>
            <span className={`lead-type ${lead.leadType.toLowerCase()}`}>{lead.leadType}</span>
            <h2>{lead.businessName}</h2>
          </div>
          <StatusBadge status={lead.qualified ? "DONE" : "WARNING"} />
        </div>
        <p>{lead.address}</p>
        <div className="lead-detail-grid">
          <span>Kategorie<strong>{lead.category}</strong></span>
          <span>Bewertung<strong>{lead.rating ? lead.rating.toFixed(1) : "n/a"}</strong></span>
          <span>Solar<strong>{lead.solar.estimatedKwPeak.toFixed(1)} kWp</strong></span>
          <span>Panels<strong>{lead.solar.panelCount}</strong></span>
          <span>Ertrag<strong>{lead.solar.yearlyEnergyKwh.toLocaleString("de-DE")} kWh</strong></span>
          <span>Profit<strong>{Math.round(lead.solar.profitabilityScore * 100)}%</strong></span>
        </div>
        <div className="lead-links">
          {lead.website ? <a href={lead.website} target="_blank" rel="noreferrer">Website</a> : null}
          {lead.googleMapsUrl ? <a href={lead.googleMapsUrl} target="_blank" rel="noreferrer">Google Maps</a> : null}
          {lead.phone ? <span>{lead.phone}</span> : null}
        </div>
        <div className="lead-detail-actions">
          <div className="call-mode-toggle" aria-label="Call-Typ waehlen">
            <button
              className={callMode === "cold" ? "active" : ""}
              onClick={() => setCallMode("cold")}
              type="button"
            >
              Cold
            </button>
            <button
              className={callMode === "warm" ? "active" : ""}
              onClick={() => setCallMode("warm")}
              type="button"
            >
              Warm
            </button>
          </div>
          <button className="primary-action" disabled={starting} onClick={() => onStartLead(lead, callMode)} type="button">
            <Play size={16} />
            {starting ? "Startet..." : `${callMode === "warm" ? "Warm" : "Cold"} Call starten`}
          </button>
          <span>Agent 1 Status: {lead.agent1Status}</span>
        </div>
        <div className="qualification-box">
          <strong>{lead.solar.decision}</strong>
          <p>{lead.qualificationReason}</p>
          <small>
            Vision: {Math.round(lead.vision.visualSolarPotentialScore * 100)}% · {lead.vision.roofType}
          </small>
        </div>
        <div className="lead-transcript-box">
          <div className="lead-transcript-head">
            <strong>Call transcripts</strong>
            <span>{transcripts.length}</span>
          </div>
          {transcripts.length ? (
            <div className="lead-transcript-list">
              {transcripts.slice(-8).reverse().map((item, index) => (
                <article className="lead-transcript-item" key={`${item.callSid}-${item.createdAt}-${index}`}>
                  <div className="lead-transcript-meta">
                    <span>{item.source === "speechmatics" ? "Speechmatics" : "Twilio Gather"}</span>
                    <time dateTime={item.createdAt}>
                      {new Date(item.createdAt).toLocaleTimeString("de-DE", { hour: "2-digit", minute: "2-digit" })}
                    </time>
                  </div>
                  <p>{item.transcript}</p>
                </article>
              ))}
            </div>
          ) : (
            <p className="lead-transcript-empty">Noch kein Call-Transkript fuer diesen Lead.</p>
          )}
        </div>
      </div>
    </aside>
  );
}

function VoicePage() {
  const [summary, setSummary] = useState<DashboardSummary>(fallbackSummary);
  const [voiceMode, setVoiceMode] = useState<VoiceMode>("idle");
  const [command, setCommand] = useState("Starte den Solar Lead Workflow in Frankfurt");
  const [transcript, setTranscript] = useState("Voice channel ready. Task Manager wartet auf einen Command.");
  const [selectedAgent, setSelectedAgent] = useState<SwarmAgent["id"]>("orchestrator");
  const [activeAgentIds, setActiveAgentIds] = useState<SwarmAgent["id"][]>([]);
  const [completedAgentIds, setCompletedAgentIds] = useState<SwarmAgent["id"][]>([]);
  const [standbyEnabled, setStandbyEnabled] = useState(false);
  const [managerTasks, setManagerTasks] = useState<ManagerTask[]>([]);
  const [callPipelineLeadIds, setCallPipelineLeadIds] = useState<Set<string>>(new Set());
  const [chatMessages, setChatMessages] = useState<ChatMessage[]>([
    {
      id: "welcome",
      role: "manager",
      text: "Bereit. Frag nach Leads oder starte einen Workflow."
    }
  ]);
  const [error, setError] = useState<string | null>(null);
  const standbyBusyRef = useRef(false);
  const standbyEnabledRef = useRef(false);
  const processedLeadIdsRef = useRef<Set<string>>(new Set());

  useEffect(() => {
    loadDashboard().then((dashboard) => setSummary(normalizeDashboard(dashboard))).catch((err: Error) => setError(err.message));
  }, []);

  useEffect(() => {
    if (!standbyEnabled) return;
    standbyEnabledRef.current = true;

    let cancelled = false;
    const scan = async () => {
      if (standbyBusyRef.current || cancelled || !standbyEnabledRef.current) return;
      standbyBusyRef.current = true;
      try {
        const dashboard = normalizeDashboard(await loadDashboard());
        if (cancelled || !standbyEnabledRef.current) return;
        setSummary(dashboard);
        const nextLead = dashboard.leads.find((lead) => !processedLeadIdsRef.current.has(lead.leadId));
        if (nextLead) {
          await processStandbyLead(nextLead);
        } else {
          setVoiceMode("standby");
          setSelectedAgent("orchestrator");
          setManagerTasks([]);
          setTranscript(
            dashboard.leads.length
              ? `Standby aktiv. ${dashboard.leads.length} Leads beobachtet, keine neuen offenen Leads.`
              : "Standby aktiv. Manager wartet auf eingehende Leads."
          );
        }
      } catch (err) {
        if (!cancelled) {
          setError(err instanceof Error ? err.message : "Standby Scan fehlgeschlagen");
          setVoiceMode("error");
        }
      } finally {
        standbyBusyRef.current = false;
      }
    };

    void scan();
    const intervalId = window.setInterval(() => void scan(), 8000);
    return () => {
      cancelled = true;
      standbyEnabledRef.current = false;
      window.clearInterval(intervalId);
    };
  }, [standbyEnabled]);

  const agents = useMemo(
    () => buildSwarmAgents(summary, activeAgentIds, completedAgentIds),
    [summary, activeAgentIds, completedAgentIds]
  );
  const activeCount = agents.filter((agent) => agent.status === "active").length;
  const systemStatus = statusLabel(voiceMode, activeCount);

  function pushChat(message: Omit<ChatMessage, "id">) {
    setChatMessages((current) => [
      ...current,
      { ...message, id: `${Date.now()}-${current.length}` }
    ]);
  }

  function updateManagerTask(index: number, status: ManagerTask["status"]) {
    setManagerTasks((current) => current.map((task, taskIndex) => (
      taskIndex === index ? { ...task, status } : task
    )));
  }

  function activateAgent(agentId: SwarmAgent["id"]) {
    setActiveAgentIds([agentId]);
    setSelectedAgent(agentId);
  }

  function completeAgent(agentId: SwarmAgent["id"]) {
    setCompletedAgentIds((current) => current.includes(agentId) ? current : [...current, agentId]);
    setActiveAgentIds([]);
  }

  async function handleCallPipelineStart(lead: FinderLead) {
    if (callPipelineLeadIds.has(lead.leadId)) return;
    setCallPipelineLeadIds((current) => new Set(current).add(lead.leadId));
    setError(null);
    activateAgent("ghosting");
    setTranscript(`Call Agent startet Twilio-Testcall fuer ${lead.businessName}; Default-Nummer ${agent1TestPhoneNumber}.`);
    pushChat({
      role: "manager",
      text: `Call Agent startet ${lead.businessName}. Fuer den Test wird immer die Default-Nummer ${agent1TestPhoneNumber} angerufen.`,
      links: [{ label: "Lead oeffnen", href: `/?leadId=${lead.leadId}#leads` }]
    });
    try {
      const response = await runTwilioDefaultCall(lead);
      completeAgent("ghosting");
      setCompletedAgentIds([]);
      setTranscript(`Twilio Call gestartet: ${response.status} (${response.callSid}).`);
      pushChat({
        role: "manager",
        text: `${lead.businessName} ist als Kontext gewaehlt. Twilio ruft jetzt die Default-Nummer ${response.to} von ${response.from} an.`,
        links: [{ label: "Lead oeffnen", href: `/?leadId=${lead.leadId}#leads` }]
      });
    } catch (err) {
      setActiveAgentIds([]);
      setCompletedAgentIds([]);
      setError(err instanceof Error ? err.message : "Call Pipeline konnte nicht gestartet werden");
      pushChat({
        role: "manager",
        text: err instanceof Error ? `Call Pipeline Fehler: ${err.message}` : "Call Pipeline Fehler."
      });
    } finally {
      setCallPipelineLeadIds((current) => {
        const next = new Set(current);
        next.delete(lead.leadId);
        return next;
      });
    }
  }

  async function processStandbyLead(lead: FinderLead) {
    if (!standbyEnabledRef.current) return;
    const tasks = buildLeadStandbyTasks(lead);
    let agent1Response: AgentRunResponse | null = null;
    setManagerTasks(tasks);
    setVoiceMode("standby");
    setCompletedAgentIds([]);
    pushChat({
      role: "manager",
      text: `Standby hat Lead ${lead.businessName} übernommen und arbeitet ihn ab.`,
      links: [{ label: "Lead öffnen", href: `/?leadId=${lead.leadId}#leads` }]
    });

    for (const [index, task] of tasks.entries()) {
      if (!standbyEnabledRef.current) return;
      updateManagerTask(index, "running");
      activateAgent(task.agentId);
      setTranscript(task.detail);
      if (task.action === "standby_follow_up") {
        agent1Response = await runLeadAgent1(lead);
        setSummary((current) => withAgent1Delivery(current, lead.leadId, agent1Response as AgentRunResponse));
      } else {
        await delay(task.agentId === "agent2" ? 720 : 520);
      }
      if (!standbyEnabledRef.current) return;
      completeAgent(task.agentId);
      updateManagerTask(index, "done");
      await delay(120);
    }

    if (!standbyEnabledRef.current) return;
    processedLeadIdsRef.current.add(lead.leadId);
    setActiveAgentIds([]);
    setCompletedAgentIds([]);
    setSelectedAgent("orchestrator");
    setTranscript(`Standby bereit. Lead ${lead.businessName} ist abgearbeitet.`);
    setManagerTasks([]);
    pushChat({
      role: "manager",
      text: agent1Response
        ? `${lead.businessName} wurde im Standby abgearbeitet. Agent 1 wurde gestartet; der Testmodus routet den Call auf ${agent1TestPhoneNumber}.`
        : `${lead.businessName} wurde im Standby abgearbeitet: ${lead.qualified ? "qualifiziert" : "nicht qualifiziert"}, ${lead.solar.estimatedKwPeak.toFixed(1)} kWp Potenzial.`,
      links: [
        { label: "Lead öffnen", href: `/?leadId=${lead.leadId}#leads` },
        { label: "Dashboard", href: "/#leads" }
      ]
    });
  }

  function handleStandbyToggle() {
    if (standbyEnabled) {
      standbyEnabledRef.current = false;
      setStandbyEnabled(false);
      standbyBusyRef.current = false;
      setVoiceMode("idle");
      setActiveAgentIds([]);
      setCompletedAgentIds([]);
      setSelectedAgent("orchestrator");
      setTranscript("Standby beendet. Agenten sind wieder im Idle-Modus.");
      setManagerTasks([]);
      pushChat({ role: "manager", text: "Standby beendet. Ich reagiere nicht mehr automatisch auf Leads." });
      return;
    }

    processedLeadIdsRef.current = new Set();
    standbyEnabledRef.current = true;
    setStandbyEnabled(true);
    setVoiceMode("standby");
    setActiveAgentIds([]);
    setCompletedAgentIds([]);
    setSelectedAgent("orchestrator");
    setTranscript("Standby aktiv. Manager beobachtet eingehende und vorhandene Leads.");
    setManagerTasks([]);
    pushChat({ role: "manager", text: "Standby aktiv. Ich arbeite vorhandene Leads ab und beobachte neue Eingänge." });
  }

  async function handleRunCommand() {
    const currentCommand = command.trim();
    if (!currentCommand || voiceMode === "orchestrating") {
      return;
    }
    setVoiceMode("orchestrating");
    setActiveAgentIds([]);
    setCompletedAgentIds([]);
    setTranscript(`Task Manager interpretiert: "${currentCommand}"`);
    setError(null);
    pushChat({ role: "user", text: currentCommand });
    try {
      const plan = await planManagerCommand(currentCommand);
      const plannedTasks = normalizeManagerTasks(plan.tasks);
      const city = plan.city || extractCity(currentCommand) || defaultCity;
      const asksLeadCount = plan.answerMode === "direct" || plan.intent === "lead_count" || isLeadCountQuestion(currentCommand);
      const callsNextLead = isCallNextLeadIntent(currentCommand, plan.intent);
      let response: WorkflowResponse | null = null;

      setManagerTasks(plannedTasks);
      if (callsNextLead) {
        const nextLead = nextCallableLead(summary.leads, callPipelineLeadIds);
        if (!nextLead) {
          activateAgent("ghosting");
          setTranscript(`Kein Dashboard-Lead gefunden. Ich starte trotzdem den Twilio-Default-Call an ${agent1TestPhoneNumber}.`);
          const defaultCall = await runTwilioDefaultCall();
          completeAgent("ghosting");
          setVoiceMode(standbyEnabled ? "standby" : "idle");
          setManagerTasks([]);
          pushChat({
            role: "manager",
            text: `Kein Dashboard-Lead gefunden. Twilio ruft die Default-Nummer ${defaultCall.to} von ${defaultCall.from} an. Status: ${defaultCall.status}.`
          });
          return;
        }

        for (const [index, task] of plannedTasks.entries()) {
          updateManagerTask(index, "running");
          activateAgent(task.agentId);
          setTranscript(task.detail);
          await delay(task.agentId === "orchestrator" ? 240 : 360);
          completeAgent(task.agentId);
          updateManagerTask(index, "done");
        }

        await handleCallPipelineStart(nextLead);
        setVoiceMode(standbyEnabled ? "standby" : "idle");
        setActiveAgentIds([]);
        setCompletedAgentIds([]);
        setSelectedAgent("orchestrator");
        setManagerTasks([]);
        return;
      }

      for (const [index, task] of plannedTasks.entries()) {
        updateManagerTask(index, "running");
        activateAgent(task.agentId);
        setTranscript(task.detail);

        if (!response && shouldRunWorkflowForTask(task)) {
          response = await runWorkflowStream(city, (event) => {
            const agentId = agentIdForFinderTrace(event);
            activateAgent(agentId);
            setTranscript(formatFinderTrace(event));
            setManagerTasks((current) => markTraceTaskRunning(current, event, agentId));
          });
          setSummary(normalizeDashboard(response.dashboard));
        } else {
          await delay(task.agentId === "orchestrator" ? 420 : 520);
        }

        completeAgent(task.agentId);
        updateManagerTask(index, "done");
        await delay(140);
      }

      if (!response) {
        response = await runWorkflowStream(city, (event) => {
          const agentId = agentIdForFinderTrace(event);
          activateAgent(agentId);
          setTranscript(formatFinderTrace(event));
          setManagerTasks((current) => markTraceTaskRunning(current, event, agentId));
        });
        setSummary(normalizeDashboard(response.dashboard));
      }
      if (asksLeadCount) {
        const firstLead = response.finder.leads?.[0];
        const leadLink = firstLead ? `/?leadId=${firstLead.leadId}#leads` : "/#leads";
        const noun = response.finder.discoveredCount === 1 ? "Lead" : "Leads";
        pushChat({
          role: "manager",
          text: `In ${city} habe ich ${response.finder.discoveredCount} ${noun} gefunden. Davon sind ${response.finder.qualifiedCount} qualifiziert.`,
          links: [
            { label: firstLead ? "Ersten Lead öffnen" : "Leads öffnen", href: leadLink },
            { label: "Dashboard", href: "/#leads" }
          ]
        });
        setTranscript(`Antwort bereit: ${response.finder.discoveredCount} Leads in ${city}.`);
      } else {
        const firstLead = response.finder.leads?.[0];
        pushChat({
          role: "manager",
          text: `Workflow abgeschlossen: ${response.finder.discoveredCount} Leads gefunden, ${response.finder.qualifiedCount} qualifiziert und ${response.finder.sentToAgent1Count} an Agent 1 vorbereitet.`,
          links: [
            { label: firstLead ? "Gefundenen Lead öffnen" : "Leads im Dashboard", href: firstLead ? `/?leadId=${firstLead.leadId}#leads` : "/#leads" },
            { label: "Dashboard öffnen", href: "/" }
          ]
        });
        setTranscript(response.run.message);
      }
      setVoiceMode(standbyEnabled ? "standby" : "idle");
      setActiveAgentIds([]);
      setCompletedAgentIds([]);
      setSelectedAgent("orchestrator");
      setManagerTasks([]);
    } catch (err) {
      setVoiceMode("error");
      setActiveAgentIds([]);
      setCompletedAgentIds([]);
      setSelectedAgent("orchestrator");
      setManagerTasks([]);
      setError(err instanceof Error ? err.message : "Workflow fehlgeschlagen");
      pushChat({
        role: "manager",
        text: err instanceof Error ? `Fehler: ${err.message}` : "Fehler: Workflow fehlgeschlagen."
      });
      setTranscript("Task Manager konnte den Workflow nicht abschließen.");
    }
  }

  function handleVoiceStart() {
    const SpeechRecognition =
      (window as any).SpeechRecognition || (window as any).webkitSpeechRecognition;
    if (!SpeechRecognition) {
      setVoiceMode("error");
      setError("Spracheingabe wird in diesem Browser nicht unterstützt.");
      setTranscript("Fallback aktiv: Command eintippen und Run Command drücken.");
      return;
    }

    const recognition = new SpeechRecognition();
    recognition.lang = "de-DE";
    recognition.interimResults = false;
    recognition.maxAlternatives = 1;
    setVoiceMode("listening");
    setTranscript("Listening...");
    recognition.onresult = (event: any) => {
      const spokenText = String(event.results?.[0]?.[0]?.transcript || "").trim();
      setVoiceMode("transcribing");
      setTranscript(spokenText || "Kein Sprachtext erkannt.");
      if (spokenText) {
        setCommand(spokenText);
      }
    };
    recognition.onerror = () => {
      setVoiceMode("error");
      setTranscript("Voice capture stopped.");
    };
    recognition.onend = () => {
      setVoiceMode((current) => (current === "listening" ? "idle" : current));
    };
    recognition.start();
  }

  return (
    <main className={standbyEnabled ? "voice-swarm-page standby" : "voice-swarm-page"}>
      <section className="swarm-layout">
        <div className="swarm-stage">
          <button
            className={standbyEnabled ? "standby-toggle active" : "standby-toggle"}
            onClick={handleStandbyToggle}
            title={standbyEnabled ? "Agenten stoppen" : "Agenten starten"}
            type="button"
          >
            {standbyEnabled ? <Square size={16} /> : <Play size={16} />}
            <span>{standbyEnabled ? "Stop" : "Play"}</span>
          </button>
          <svg className="swarm-lines" viewBox="0 0 100 100" aria-hidden="true">
            {agents.map((agent) => (
              <g
                className={agent.status === "active" ? "active" : ""}
                key={agent.id}
              >
                <path
                  d={connectionPath(agent.position)}
                />
                <circle className="packet packet-a" r="1.1">
                  <animateMotion
                    dur="1.7s"
                    repeatCount="indefinite"
                    path={connectionPath(agent.position)}
                  />
                </circle>
                <circle className="packet packet-b" r="0.85">
                  <animateMotion
                    dur="1.7s"
                    begin="0.85s"
                    repeatCount="indefinite"
                    path={`M${lineEnd(agent.position).x} ${lineEnd(agent.position).y} Q50 ${agent.position === "manager" ? 32 : lineEnd(agent.position).y > 50 ? 62 : 40} 50 50`}
                  />
                </circle>
              </g>
            ))}
          </svg>

          <button
            className={`voice-orb-large ${voiceMode}`}
            onClick={handleVoiceStart}
            disabled={voiceMode === "orchestrating"}
            aria-label="Start voice command"
          >
            <div className="orb-ring" />
            <div className="orb-content">
              <img
                className="speechmatics-orb-image"
                src="/assets/speechmatics-logo.svg"
                alt="Speechmatics"
              />
              <strong>{orbTitle(voiceMode)}</strong>
              <span>{voiceMode === "idle" ? "Tap to transcribe" : command || "Ready"}</span>
            </div>
          </button>

          {agents.map((agent) => (
            <article
              className={`swarm-agent-card ${agent.position} ${agent.status} ${selectedAgent === agent.id ? "selected" : ""}`}
              key={agent.id}
              onClick={() => setSelectedAgent(agent.id)}
              onKeyDown={(event) => {
                if (event.key === "Enter" || event.key === " ") {
                  event.preventDefault();
                  setSelectedAgent(agent.id);
                }
              }}
              role="button"
              tabIndex={0}
            >
              <span className="swarm-agent-icon">{iconForSwarmAgent(agent.id)}</span>
              <strong>{agent.name}</strong>
              <small>{agent.step}</small>
              <a
                className={`agent-status-flag ${agent.status}`}
                href={`/agent-log?agent=${agent.id}`}
                onClick={(event) => {
                  event.stopPropagation();
                }}
                rel="noreferrer"
                title={`${agent.name} Logs öffnen`}
                target="_blank"
              >
                {agent.status}
              </a>
            </article>
          ))}

        </div>

        <aside className="swarm-side">
          <section className="side-panel manager-work-panel">
            <div className="side-head">
              <h2>Task Manager</h2>
              <span>{systemStatus}</span>
            </div>
            <p className="manager-context">{transcript}</p>
            <div className="manager-task-list">
              {managerTasks.map((task) => (
                <article className={task.status} key={task.title}>
                  <span>{task.status}</span>
                  <div>
                    <strong>{task.title}</strong>
                    <p>{task.detail}</p>
                  </div>
                </article>
              ))}
            </div>
            {selectedAgent === "ghosting" ? (
              <div className="call-pipeline-panel">
                <div className="call-pipeline-head">
                  <strong>Call Pipeline</strong>
                  <span>{agent1TestPhoneNumber}</span>
                </div>
                <div className="call-pipeline-list">
                  {summary.leads.length ? (
                    summary.leads.slice(0, 6).map((lead) => (
                      <article key={lead.leadId}>
                        <div>
                          <strong>{lead.businessName}</strong>
                          <p>{lead.agent1Status} · {lead.solar.estimatedKwPeak.toFixed(1)} kWp</p>
                        </div>
                        <button
                          disabled={callPipelineLeadIds.has(lead.leadId)}
                          onClick={() => void handleCallPipelineStart(lead)}
                          title="Call Pipeline starten"
                          type="button"
                        >
                          <Play size={13} />
                        </button>
                      </article>
                    ))
                  ) : (
                    <p className="call-pipeline-empty">Keine Leads im Dashboard.</p>
                  )}
                </div>
              </div>
            ) : null}
            {error ? <div className="swarm-error">{error}</div> : null}
          </section>

          <section className="side-panel command-chat-panel">
            <div className="side-head">
              <h2>Command Chat</h2>
              <span>{voiceMode === "listening" ? "VOICE" : "INPUT"}</span>
            </div>
            <div className="chat-thread">
              {chatMessages.map((message) => (
                <article className={`chat-message ${message.role}`} key={message.id}>
                  <p>{message.text}</p>
                  {message.links?.length ? (
                    <div className="chat-links">
                      {message.links.map((link) => (
                        <a href={link.href} key={link.href}>{link.label}</a>
                      ))}
                    </div>
                  ) : null}
                </article>
              ))}
            </div>
            <p className="chat-mini-status">{transcript}</p>
            <form
              className="chat-composer"
              onSubmit={(event) => {
                event.preventDefault();
                void handleRunCommand();
              }}
            >
              <input
                aria-label="Voice command"
                placeholder="Command an Task Manager..."
                value={command}
                onChange={(event) => setCommand(event.target.value)}
                disabled={voiceMode === "orchestrating"}
              />
              <button type="submit" aria-label="Send command" disabled={voiceMode === "orchestrating"}>
                <Send size={16} />
              </button>
            </form>
          </section>
        </aside>
      </section>
    </main>
  );
}

function AgentLogPage() {
  const initialAgentId = normalizeSwarmAgentId(
    new URLSearchParams(window.location.search).get("agent") || "orchestrator"
  );
  const [summary, setSummary] = useState<DashboardSummary>(fallbackSummary);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    loadDashboard()
      .then((dashboard) => setSummary(normalizeDashboard(dashboard)))
      .catch((err: Error) => setError(err.message));
  }, []);

  const agents = buildSwarmAgents(summary, [], []);
  const agent = agents.find((item) => item.id === initialAgentId) ?? agents[0];
  const relatedRuns = summary.recentRuns.filter((run) => run.agentId === logAgentRunId(agent.id));

  return (
    <main className="agent-log-page">
      <section className="agent-log-shell">
        <header className="agent-log-header">
          <div className="agent-log-logo">{iconForSwarmAgent(agent.id)}</div>
          <div>
            <span>{agent.status}</span>
            <h1>{agent.name}</h1>
            <p>{agent.role}</p>
          </div>
        </header>

        {error ? <div className="error-line">{error}</div> : null}

        <section className="agent-log-grid">
          <article className="agent-log-panel">
            <h2>Live Log</h2>
            <div className="agent-log-lines">
              {agent.logs.map((line, index) => (
                <p key={`${agent.id}-${line}`}>
                  <span>{String(index + 1).padStart(2, "0")}</span>
                  {line}
                </p>
              ))}
            </div>
          </article>

          <article className="agent-log-panel">
            <h2>Recent Backend Runs</h2>
            <div className="agent-run-lines">
              {relatedRuns.length ? (
                relatedRuns.map((run) => (
                  <p key={run.runId}>
                    <strong>{run.status}</strong>
                    <span>{run.message}</span>
                    <small>{run.runId}</small>
                  </p>
                ))
              ) : (
                <p>
                  <strong>IDLE</strong>
                  <span>No recent backend run for this agent.</span>
                  <small>{agent.id}</small>
                </p>
              )}
            </div>
          </article>
        </section>
      </section>
    </main>
  );
}

function normalizeDashboard(dashboard: DashboardSummary): DashboardSummary {
  const kpis = dashboard.kpis ?? fallbackSummary.kpis;
  const discovered = Number(kpis.find((kpi) => kpi.label === "Gefundene Leads")?.value ?? 0);
  const scheduled = Number(
    kpis.find((kpi) => kpi.label === "Scheduled Calls" || kpi.label === "An Agent 1")?.value ?? 0
  );
  const closingRate = discovered ? `${Math.round((scheduled / discovered) * 100)}%` : "0%";
  const normalizedKpis = kpis.map((kpi) => (
    kpi.label === "An Agent 1"
      ? { label: "Scheduled Calls", value: kpi.value, detail: "Agent 1 Termine" }
      : kpi.label.includes("Solar-Potenzial")
      ? { label: "Closing Rate", value: closingRate, detail: "Agent 1 / Leads" }
      : kpi
  ));

  return {
    ...fallbackSummary,
    ...dashboard,
    kpis: normalizedKpis,
    agents: dashboard.agents ?? [],
    recentRuns: dashboard.recentRuns ?? [],
    leads: dashboard.leads ?? [],
    warnings: dashboard.warnings ?? []
  };
}

function withManualLead(summary: DashboardSummary, lead: FinderLead): DashboardSummary {
  const leads = [lead, ...summary.leads];
  const kpis = summary.kpis.map((kpi) => {
    if (kpi.label === "Gefundene Leads") {
      return { ...kpi, value: String(Number(kpi.value) + 1) };
    }
    if (kpi.label === "Qualifiziert") {
      return { ...kpi, value: String(Number(kpi.value) + 1) };
    }
    return kpi;
  });
  const discovered = Number(kpis.find((kpi) => kpi.label === "Gefundene Leads")?.value ?? leads.length);
  const scheduled = Number(kpis.find((kpi) => kpi.label === "Scheduled Calls")?.value ?? 0);
  const closingRate = discovered ? `${Math.round((scheduled / discovered) * 100)}%` : "0%";

  return {
    ...summary,
    kpis: kpis.map((kpi) => (
      kpi.label === "Closing Rate"
        ? { ...kpi, value: closingRate }
        : kpi
    )),
    leads
  };
}

function withAgent1Delivery(
  summary: DashboardSummary,
  leadId: string,
  response: AgentRunResponse,
): DashboardSummary {
  const delivery = response.run.result as {
    status?: FinderLead["agent1Status"];
    sent?: boolean;
    warning?: string | null;
  };
  const agent1Status = delivery.status ?? (response.run.status === "DONE" ? "SCHEDULED" : "FAILED");
  const sentToAgent1 = Boolean(delivery.sent ?? response.run.status === "DONE");
  const wasAlreadySent = summary.leads.find((lead) => lead.leadId === leadId)?.sentToAgent1 ?? false;
  const leads = summary.leads.map((lead) => (
    lead.leadId === leadId
      ? {
          ...lead,
          sentToAgent1,
          agent1Status,
          agent1Warning: delivery.warning ?? (response.run.status === "DONE" ? null : response.run.message),
        }
      : lead
  ));
  const kpis = bumpScheduledCalls(summary.kpis, sentToAgent1 && !wasAlreadySent, leads.length);

  return {
    ...summary,
    kpis,
    recentRuns: [response.run, ...summary.recentRuns.filter((run) => run.runId !== response.run.runId)],
    leads,
  };
}

function bumpScheduledCalls(
  kpis: DashboardSummary["kpis"],
  shouldIncrement: boolean,
  discoveredCount: number,
): DashboardSummary["kpis"] {
  const bumped = kpis.map((kpi) => (
    shouldIncrement && kpi.label === "Scheduled Calls"
      ? { ...kpi, value: String(Number(kpi.value) + 1) }
      : kpi
  ));
  const scheduled = Number(bumped.find((kpi) => kpi.label === "Scheduled Calls")?.value ?? 0);
  const closingRate = discoveredCount ? `${Math.round((scheduled / discoveredCount) * 100)}%` : "0%";
  return bumped.map((kpi) => (
    kpi.label === "Closing Rate"
      ? { ...kpi, value: closingRate }
      : kpi
  ));
}

function RunList({ summary, dark = false }: { summary: DashboardSummary; dark?: boolean }) {
  return (
    <div className={dark ? "run-list dark" : "run-list"}>
      {summary.recentRuns.length ? (
        summary.recentRuns.map((run) => (
          <article className="run-row" key={run.runId}>
            <StatusBadge status={run.status} />
            <div>
              <strong>{agentLabel(run.agentId)}</strong>
              <p>{run.message}</p>
              <small>{run.runId}</small>
            </div>
          </article>
        ))
      ) : (
        <div className="empty-state">Noch keine Agentenläufe.</div>
      )}
    </div>
  );
}

function StatusBadge({ status }: { status: AgentStatus }) {
  return <span className={`badge ${status.toLowerCase()}`}>{status}</span>;
}

function buildSwarmAgents(
  summary: DashboardSummary,
  activeAgentIds: SwarmAgent["id"][],
  completedAgentIds: SwarmAgent["id"][],
): SwarmAgent[] {
  const recentFinderRun = summary.recentRuns.find((run) => run.agentId === "finder" || run.agentId === "orchestrator");
  const statusFor = (agentId: SwarmAgent["id"], fallback: SwarmStatus = "idle"): SwarmStatus => {
    if (activeAgentIds.includes(agentId)) return "active";
    if (completedAgentIds.includes(agentId)) return "success";
    return fallback;
  };
  const isActive = (agentId: SwarmAgent["id"]) => activeAgentIds.includes(agentId);
  return [
    {
      id: "orchestrator",
      name: "Task Manager",
      role: "Interpretiert Voice/Text Command und entscheidet die Route.",
      status: statusFor("orchestrator"),
      step: isActive("orchestrator") ? "Routing command" : "Waiting",
      position: "manager",
      logs: [
        "Parst Command Intent",
        "Prüft Agent-Verfügbarkeit",
        recentFinderRun ? `Letzter Run: ${recentFinderRun.runId}` : "Noch kein Workflow-Run"
      ]
    },
    {
      id: "finder",
      name: "Finder Agent",
      role: "Sucht B2B Leads via Google Places.",
      status: statusFor("finder", summary.warnings.some((item) => item.includes("Places")) ? "blocked" : "idle"),
      step: isActive("finder") ? "Searching Google Places" : "Ready",
      position: "finder",
      logs: [
        "Kategorien: Autohaus, Logistik, Lagerhalle",
        "Dedupliziert Place IDs",
        "Sendet Kandidaten an Feasibility Ops"
      ]
    },
    {
      id: "qualification",
      name: "Qualification Agent",
      role: "Prüft Lead-Daten und Verkaufsreife.",
      status: statusFor("qualification"),
      step: isActive("qualification") ? "Scoring readiness" : "Idle",
      position: "qualification",
      logs: [
        "Bewertet Lead Fit",
        "Prüft Eigentümer-/Budget-Signale",
        "Markiert Leads für Follow-up"
      ]
    },
    {
      id: "agent2",
      name: "Feasibility Ops Agent",
      role: "Agent 2 Solar-Analyse, Dachbild, kWp und Profitabilität.",
      status: statusFor("agent2", summary.warnings.some((item) => item.includes("Solar")) ? "blocked" : "idle"),
      step: isActive("agent2") ? "Calculating kWp" : "Models loaded",
      position: "feasibility",
      logs: [
        "Geocoding Service verbunden",
        "Solar Service berechnet Potenzial",
        "Decision Service setzt nächste Aktion"
      ]
    },
    {
      id: "ghosting",
      name: "Call Agent",
      role: "Startet Call-, Video- und E-Mail-Pipelines für ausgewählte Leads.",
      status: statusFor("ghosting"),
      step: isActive("ghosting") ? "Calling lead" : "Call ready",
      position: "ghosting",
      logs: [
        "Wartet auf Call Pipeline Start",
        `Testmodus routet Calls auf ${agent1TestPhoneNumber}`,
        "Übergibt Lead-Kontext an Agent 1"
      ]
    }
  ];
}

function buildManagerTasks(
  summary: DashboardSummary,
  mode: VoiceMode,
  transcript: string,
): ManagerTask[] {
  const running = mode === "orchestrating" || mode === "transcribing";
  const latestRun = summary.recentRuns[0];
  const hasLeads = summary.leads.length > 0;
  const hasQualifiedLeads = summary.leads.some((lead) => lead.qualified);
  return [
    {
      title: "Command verstehen",
      detail: transcript.length > 24
        ? "Manager liest Intent, Stadt, Ziel-Agenten und gewünschte Aktion aus."
        : "Wartet auf Spracheingabe oder Chat-Command.",
      agentId: "orchestrator",
      action: "plan",
      status: running ? "running" : latestRun ? "done" : "queued",
    },
    {
      title: "Finder Agent aufrufen",
      detail: running
        ? "Manager ruft Finder Agent auf: Google Places liefert B2B-Kandidaten."
        : hasLeads
          ? `${summary.leads.length} Leads im letzten Finder-Kontext geladen.`
          : "Noch kein Finder-Lauf im Dashboard-Kontext.",
      agentId: "finder",
      action: "finder",
      status: running ? "running" : hasLeads ? "done" : "queued",
    },
    {
      title: "Solar Experten Agent aufrufen",
      detail: running
        ? "Manager ruft Agent 2 Solar-Expert auf: Dachbild, kWp und Profitabilität werden bewertet."
        : latestRun
          ? "Solar-Analyse aus dem letzten Workflow ist im Dashboard verfügbar."
          : "Wartet auf qualifizierte Finder-Kandidaten.",
      agentId: "agent2",
      action: "agent2",
      status: running ? "running" : latestRun ? "done" : "queued",
    },
    {
      title: "Qualification prüfen",
      detail: hasQualifiedLeads
        ? "Qualifizierte Leads werden für Agent 1 und Follow-up vorbereitet."
        : "Manager wartet auf Lead-Reife, Vision-Score und Profitabilität.",
      agentId: "qualification",
      action: "qualification",
      status: running ? "running" : hasQualifiedLeads ? "done" : "queued",
    },
    {
      title: "Call Agent starten",
      detail: running
        ? `Call/Video/E-Mail Payload wird vorbereitet; Testziel ist ${agent1TestPhoneNumber}.`
        : "Call Pipeline bleibt bereit.",
      agentId: "ghosting",
      action: "call_pipeline",
      status: running ? "running" : latestRun ? "done" : "queued",
    },
  ];
}

function buildLeadStandbyTasks(lead: FinderLead): ManagerTask[] {
  return [
    {
      title: "Lead übernehmen",
      detail: `Manager übernimmt ${lead.businessName} aus der Lead Inbox.`,
      agentId: "orchestrator",
      action: "standby_claim_lead",
      status: "queued",
    },
    {
      title: "Qualification prüfen",
      detail: `${lead.businessName}: Lead-Daten, Verkaufsreife und B2B/B2C-Kontext prüfen.`,
      agentId: "qualification",
      action: "standby_qualification",
      status: "queued",
    },
    {
      title: "Solar Expert aufrufen",
      detail: `${lead.solar.estimatedKwPeak.toFixed(1)} kWp, ${lead.solar.panelCount} Panels und Profitabilität bewerten.`,
      agentId: "agent2",
      action: "standby_agent2",
      status: "queued",
    },
    {
      title: "Call Agent starten",
      detail: lead.sentToAgent1
        ? `Agent 1 erneut starten; Testmodus nutzt ${agent1TestPhoneNumber} als Lead-Nummer.`
        : `Agent 1 starten; Testmodus nutzt ${agent1TestPhoneNumber} als Lead-Nummer.`,
      agentId: "ghosting",
      action: "standby_follow_up",
      status: "queued",
    },
  ];
}

function normalizeManagerTasks(tasks: ManagerTaskPlanItem[]): ManagerTask[] {
  const normalized = tasks.map((task) => ({
    title: task.title || "Manager Task",
    detail: task.detail || "Task wird abgearbeitet.",
    agentId: normalizeSwarmAgentId(task.agentId),
    action: task.action || task.agentId,
    status: "queued" as const,
  }));
  return normalized.length
    ? normalized
    : buildManagerTasks(fallbackSummary, "idle", "Manager wartet auf einen Command.");
}

function shouldRunWorkflowForTask(task: ManagerTask) {
  return task.agentId === "finder" || task.action.includes("finder") || task.action.includes("workflow");
}

function isCallNextLeadIntent(command: string, intent: string) {
  if (intent === "call_next_lead") return true;
  const normalized = command.toLowerCase().replace(/ä/g, "ae").replace(/ö/g, "oe").replace(/ü/g, "ue");
  const hasCall = ["ruf", "rufe", "anruf", "anrufen", "call"].some((token) => normalized.includes(token));
  const hasLead = normalized.includes("lead");
  const hasNext = ["naechst", "next", "weiter"].some((token) => normalized.includes(token));
  return hasCall && hasLead && hasNext;
}

function nextCallableLead(leads: FinderLead[], busyLeadIds: Set<string>) {
  return (
    leads.find((lead) => lead.qualified && !busyLeadIds.has(lead.leadId))
    ?? leads.find((lead) => !busyLeadIds.has(lead.leadId))
    ?? null
  );
}

function agentIdForFinderTrace(event: FinderTraceEvent): SwarmAgent["id"] {
  const normalized = `${event.tool} ${event.step}`.toLowerCase();
  if (normalized.includes("vision") || normalized.includes("solar") || normalized.includes("agent 2") || normalized.includes("dachbild")) {
    return "agent2";
  }
  if (normalized.includes("qualification") || normalized.includes("qualifizieren")) {
    return "qualification";
  }
  if (normalized.includes("agent1") || normalized.includes("übergabe") || normalized.includes("uebergabe")) {
    return "ghosting";
  }
  if (normalized.includes("places") || normalized.includes("business") || normalized.includes("finder") || normalized.includes("kandidat")) {
    return "finder";
  }
  return "orchestrator";
}

function formatFinderTrace(event: FinderTraceEvent): string {
  const parts = [event.step];
  if (event.businessName) parts.push(event.businessName);
  if (event.address) parts.push(event.address);
  const context = parts.join(" · ");
  return event.detail ? `${context}: ${event.detail}` : context;
}

function markTraceTaskRunning(
  tasks: ManagerTask[],
  event: FinderTraceEvent,
  agentId: SwarmAgent["id"],
): ManagerTask[] {
  const detail = formatFinderTrace(event);
  const status: ManagerTask["status"] = event.status === "DONE" || event.status === "WARN" ? "done" : "running";
  let matched = false;
  const updated = tasks.map((task) => {
    if (task.agentId !== agentId || matched) return task;
    matched = true;
    return {
      ...task,
      detail,
      status,
    };
  });
  if (matched) return updated;
  return [
    ...updated,
    {
      title: event.businessName ? `Prüfe ${event.businessName}` : event.step,
      detail,
      agentId,
      action: "finder_trace",
      status,
    },
  ];
}

function normalizeSwarmAgentId(agentId: string): SwarmAgent["id"] {
  if (agentId === "finder" || agentId === "agent2" || agentId === "qualification" || agentId === "ghosting") {
    return agentId;
  }
  return "orchestrator";
}

function logAgentRunId(agentId: SwarmAgent["id"]): AgentId {
  if (agentId === "qualification" || agentId === "ghosting") return "orchestrator";
  return agentId;
}

function iconForAgent(agentId: AgentId) {
  return {
    orchestrator: Bot,
    agent1: Mail,
    agent2: SunMedium,
    agent1_1: Activity,
    finder: Search
  }[agentId];
}

function iconForSwarmAgent(agentId: SwarmAgent["id"]) {
  if (agentId === "orchestrator") return <GeminiMark />;
  if (agentId === "qualification") return <FeatherlessMark />;
  if (agentId === "ghosting") return <PhoneCall size={20} />;
  const Icon = iconForAgent(agentId);
  return <Icon size={20} />;
}

function GeminiMark() {
  return (
    <svg className="gemini-mark" viewBox="0 0 64 64" aria-label="Gemini profile image">
      <defs>
        <linearGradient id="geminiMarkGradient" x1="12" y1="54" x2="54" y2="10" gradientUnits="userSpaceOnUse">
          <stop stopColor="#34a3ff" />
          <stop offset="0.48" stopColor="#8b5cf6" />
          <stop offset="1" stopColor="#f472b6" />
        </linearGradient>
      </defs>
      <rect width="64" height="64" rx="16" />
      <path d="M32 9c2.9 12.1 10.9 20.1 23 23-12.1 2.9-20.1 10.9-23 23-2.9-12.1-10.9-20.1-23-23 12.1-2.9 20.1-10.9 23-23Z" />
      <path d="M48 7c1 4.3 3.7 7 8 8-4.3 1-7 3.7-8 8-1-4.3-3.7-7-8-8 4.3-1 7-3.7 8-8Z" />
    </svg>
  );
}

function FeatherlessMark() {
  return (
    <svg className="featherless-mark" viewBox="0 0 64 64" aria-label="Featherless AI logo">
      <rect width="64" height="64" rx="14" />
      <path d="M39.4 9.8c.9-.5 2 .1 2 1.1v10.6c0 .6-.3 1.1-.8 1.4L28.9 29.7v7.2l11.4-6.6c.9-.5 2 .1 2 1.1v10.4c0 .6-.3 1.1-.8 1.4l-12.6 7.2v12.1c0 .8-.7 1.3-1.4.9l-3.6-2.1c-.4-.2-.6-.6-.6-1.1v-12l-8.1-4.7c-.4-.2-.6-.6-.6-1.1V32c0-.8.7-1.3 1.4-.9l7.3 4.2v-8.4l-8.1-4.7c-.4-.2-.6-.6-.6-1.1V10.8c0-.8.7-1.3 1.4-.9l7.3 4.2v-2.5c0-.4.2-.8.6-1.1l15.5-8.9Z" />
    </svg>
  );
}

function agentLabel(agentId: AgentId) {
  return {
    orchestrator: "Task Manager",
    agent1: "Agent 1",
    agent2: "Agent 2",
    agent1_1: "Agent 1.1",
    finder: "Finder-Agent"
  }[agentId];
}

function statusLabel(mode: VoiceMode, activeCount: number) {
  if (mode === "standby") return activeCount ? "Agent Active" : "Standby";
  if (mode === "listening") return "Listening";
  if (mode === "transcribing") return "Transcribing";
  if (mode === "orchestrating") return activeCount ? "Agent Active" : "Orchestrating";
  if (mode === "error") return "Error";
  return "Idle";
}

function orbTitle(mode: VoiceMode) {
  if (mode === "standby") return "Standby";
  if (mode === "listening") return "Listening";
  if (mode === "transcribing") return "Processing command";
  if (mode === "orchestrating") return "Orchestrating";
  if (mode === "error") return "Error";
  return "Ready";
}

function lineEnd(position: string) {
  return {
    manager: { x: 50, y: 14 },
    finder: { x: 18, y: 36 },
    qualification: { x: 24, y: 78 },
    feasibility: { x: 76, y: 36 },
    ghosting: { x: 82, y: 78 }
  }[position] ?? { x: 50, y: 50 };
}

function connectionPath(position: string) {
  const end = lineEnd(position);
  const bendY = position === "manager" ? 32 : end.y > 50 ? 62 : 40;
  return `M50 50 Q50 ${bendY} ${end.x} ${end.y}`;
}

function delay(ms: number) {
  return new Promise((resolve) => window.setTimeout(resolve, ms));
}

function isLeadCountQuestion(value: string) {
  const normalized = value.toLowerCase();
  return (
    normalized.includes("wie viele") ||
    normalized.includes("wieviele") ||
    normalized.includes("anzahl")
  ) && normalized.includes("lead");
}

function extractCity(value: string) {
  const cleaned = value.trim().replace(/[?.!,]+$/g, "");
  const patterns = [
    /\bin\s+der\s+stadt\s+(.+)$/i,
    /\bin\s+(.+)$/i,
    /\bfür\s+(.+)$/i,
    /\bfuer\s+(.+)$/i,
  ];
  for (const pattern of patterns) {
    const match = cleaned.match(pattern);
    const city = match?.[1]?.trim();
    if (city && city.length > 1) {
      return city;
    }
  }
  return null;
}

createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <App />
  </React.StrictMode>
);
