import React, { useEffect, useMemo, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import {
  Activity,
  ArrowRight,
  Bot,
  BarChart3,
  CheckCircle2,
  Cpu,
  FileText,
  Mail,
  PhoneCall,
  Plus,
  Play,
  Search,
  Send,
  Sparkles,
  Square,
  Sun,
  SunMedium,
  Workflow,
  Zap
} from "lucide-react";
import { loadCallRecordings, loadCallTranscripts, loadDashboard, planManagerCommand, runLeadAgent1, runTwilioDefaultCall, runWorkflow, runWorkflowStream } from "./api";
import type {
  AgentId,
  AgentRunResponse,
  AgentStatus,
  CallRecordingItem,
  CallTranscriptItem,
  CallMode,
  DashboardSummary,
  FinderLead,
  FinderTraceEvent,
  LeadType,
  ManualCallDetails,
  ManagerTaskPlanItem,
  PreferredLanguage,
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

type VoiceLeadCallRequest = {
  lead: FinderLead;
  callMode: CallMode;
  details: ManualCallDetails;
  leadMatchedByName: boolean;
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
    { label: "Discovered Leads", value: "0", detail: "Finder Agent" },
    { label: "Qualified", value: "0", detail: "0%" },
    { label: "Scheduled Calls", value: "0", detail: "Agent 1 appointments" },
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
  if (window.location.pathname === "/solaria" || window.location.pathname === "/landing") {
    return <SolariaLandingPage />;
  }
  if (window.location.pathname === "/demo") return <DemoLandingPage />;
  if (window.location.pathname === "/voice") return <VoicePage />;
  if (window.location.pathname === "/agent-log") return <AgentLogPage />;
  return <DashboardPage />;
}

function SolariaLandingPage() {
  const features = [
    {
      icon: Sparkles,
      title: "AI lead qualification",
      detail: "Incoming requests are scored, enriched, and prioritized automatically."
    },
    {
      icon: Cpu,
      title: "Automated planning",
      detail: "Satellite roof measurement, module layout, shading, and yield forecasts in seconds."
    },
    {
      icon: FileText,
      title: "Proposals in 2 minutes",
      detail: "Branding, components, pricing, and incentives packaged into a customer-ready PDF."
    },
    {
      icon: Workflow,
      title: "Project workflow",
      detail: "From lead to commissioning: tasks, documents, installers, and appointments."
    },
    {
      icon: BarChart3,
      title: "Forecasting & CRM",
      detail: "Pipeline, conversion, and margins at a glance for sales and leadership."
    },
    {
      icon: Zap,
      title: "Integrations",
      detail: "Accounting, inverter brands, email, calendar, Twilio, and Telegram in one workflow."
    }
  ];
  const demoPoints = [
    "Address plus satellite roof analysis",
    "Consumption and modules sized automatically",
    "Yield, CO2, and payback in real time",
    "Lead score and sales handoff"
  ];

  return (
    <main className="solaria-page">
      <header className="solaria-nav">
        <a className="solaria-brand" href="/">
          <Sun size={18} />
          Solaria
        </a>
        <nav>
          <a href="#product">Product</a>
          <a href="#demo">Demo</a>
          <a href="/demo">Lead Hub</a>
          <a href="/voice">Voice UI</a>
        </nav>
      </header>

      <section className="solaria-hero">
        <div className="solaria-hero-copy">
          <span className="solaria-pill">
            <Sparkles size={14} />
            New: real-time AI lead qualification
          </span>
          <h1>
            The AI operating system for <span>solar installers</span>
          </h1>
          <p>
            Plan PV systems, qualify leads automatically, create proposals, and manage projects
            from one AI-powered platform.
          </p>
          <div className="solaria-actions">
            <a className="primary-action" href="/demo">
              Start demo
              <ArrowRight size={16} />
            </a>
            <a className="secondary-action" href="#product">Explore product</a>
          </div>
        </div>
        <div className="solaria-visual" aria-label="Solaria live workflow preview">
          <div className="solaria-orbit">
            <span />
            <span />
            <span />
          </div>
          <div className="solaria-panel">
            <div className="solaria-panel-head">
              <div>
                <strong>Solar configurator</strong>
                <small>Step 2 of 4</small>
              </div>
              <SunMedium size={22} />
            </div>
            <div className="solaria-field">
              <small>Address</small>
              <span>10 Mueller Street, Munich 80469</span>
            </div>
            <div className="solaria-metrics">
              <div>
                <small>Roof area</small>
                <strong>78 sqm</strong>
              </div>
              <div>
                <small>System size</small>
                <strong>12.4 kWp</strong>
              </div>
            </div>
            <div className="solaria-score">
              <span>Lead score</span>
              <strong>92</strong>
            </div>
          </div>
        </div>
      </section>

      <section className="solaria-logo-band" aria-label="Installer logos">
        {["SolarTec", "EnerGo", "VoltWorks", "SunFix", "PV Pros", "GreenGrid"].map((name) => (
          <span key={name}>{name}</span>
        ))}
      </section>

      <section id="product" className="solaria-section">
        <div className="solaria-section-head">
          <p className="eyebrow">Product</p>
          <h2>One platform. From first lead to inverter commissioning.</h2>
        </div>
        <div className="solaria-feature-grid">
          {features.map((feature) => {
            const Icon = feature.icon;
            return (
              <article key={feature.title}>
                <Icon size={22} />
                <h3>{feature.title}</h3>
                <p>{feature.detail}</p>
              </article>
            );
          })}
        </div>
      </section>

      <section id="demo" className="solaria-demo-card">
        <div>
          <p className="eyebrow">Live demo</p>
          <h2>Try the Solar Lead Hub.</h2>
          <p>
            See in 60 seconds how a homeowner submits a request and how AI scores it, plans it,
            and prepares it for your sales team.
          </p>
          <ul>
            {demoPoints.map((point) => (
              <li key={point}>
                <CheckCircle2 size={16} />
                {point}
              </li>
            ))}
          </ul>
          <a className="primary-action" href="/demo">
            Open Lead Hub demo
            <ArrowRight size={16} />
          </a>
        </div>
        <div className="solaria-stats">
          <article>
            <strong>18 min</strong>
            <span>from lead to sales action</span>
          </article>
          <article>
            <strong>4</strong>
            <span>connected agent channels</span>
          </article>
          <article>
            <strong>24/7</strong>
            <span>voice and chat intake</span>
          </article>
        </div>
      </section>
    </main>
  );
}

function DemoLandingPage() {
  return (
    <main className="demo-page">
      <header className="demo-topbar">
        <strong>PinguSolarAI</strong>
        <nav>
          <a href="/">Dashboard</a>
          <a href="/voice">Voice UI</a>
          <a href="/agent-log">Agent Log</a>
        </nav>
      </header>

      <section className="demo-hero">
        <div className="demo-hero-copy">
          <p className="eyebrow">Solar Lead Hub Demo</p>
          <h1>From city to qualified solar sales action.</h1>
          <p>
            The demo connects Finder, Agent 2 feasibility checks, Agent 1 follow-up,
            Twilio voice, and the newly attached Telegram lead channel into one
            operator flow.
          </p>
          <div className="demo-actions">
            <a className="primary-action" href="/voice">
              Open voice control
              <ArrowRight size={16} />
            </a>
            <a className="secondary-action" href="/#leads">Open lead hub</a>
          </div>
        </div>
        <div className="demo-signal-board" aria-label="Demo workflow">
          <article>
            <span>01</span>
            <strong>Find leads</strong>
            <p>Start a city search and collect B2B or B2C solar prospects.</p>
          </article>
          <article>
            <span>02</span>
            <strong>Score potential</strong>
            <p>Agent 2 enriches addresses with solar potential and decision signals.</p>
          </article>
          <article>
            <span>03</span>
            <strong>Follow up</strong>
            <p>Agent 1 can continue by Twilio call, dashboard handoff, or Telegram chat.</p>
          </article>
        </div>
      </section>

      <section className="demo-channel-grid">
        <article>
          <PhoneCall size={22} />
          <strong>Twilio Voice</strong>
          <p>Live call flow with preferred-language handling and dashboard transcripts.</p>
        </article>
        <article>
          <Send size={22} />
          <strong>Telegram Bot</strong>
          <p>Formula intake, existing lead deep links, and lead-aware chat replies.</p>
        </article>
        <article>
          <SunMedium size={22} />
          <strong>Solar Expert</strong>
          <p>Roof potential, kWp estimate, profitability, and qualification reason.</p>
        </article>
      </section>
    </main>
  );
}

function DashboardPage() {
  const [summary, setSummary] = useState<DashboardSummary>(fallbackSummary);
  const [error, setError] = useState<string | null>(null);
  const [leadFilter, setLeadFilter] = useState<"ALL" | LeadType>(() => {
    const requested = new URLSearchParams(window.location.search).get("leadType");
    return requested === "B2B" || requested === "B2C" ? requested : "ALL";
  });
  const [selectedLeadId, setSelectedLeadId] = useState<string | null>(
    () => new URLSearchParams(window.location.search).get("leadId")
  );
  const [showManualLeadForm, setShowManualLeadForm] = useState(false);
  const [manualLeadForm, setManualLeadForm] = useState<ManualLeadForm>(emptyManualLeadForm);
  const [startingLeadIds, setStartingLeadIds] = useState<Set<string>>(new Set());
  const [leadNotice, setLeadNotice] = useState<string | null>(null);
  const [leadTranscripts, setLeadTranscripts] = useState<CallTranscriptItem[]>([]);
  const [leadRecordings, setLeadRecordings] = useState<CallRecordingItem[]>([]);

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
      setLeadRecordings([]);
      return;
    }

    let cancelled = false;
    const refreshCallArtifacts = async () => {
      try {
        const [transcriptResponse, recordingResponse] = await Promise.all([
          loadCallTranscripts(selectedLead.leadId),
          loadCallRecordings(selectedLead.leadId),
        ]);
        if (!cancelled) {
          setLeadTranscripts(transcriptResponse.items);
          setLeadRecordings(recordingResponse.items);
        }
      } catch {
        if (!cancelled) {
          setLeadTranscripts([]);
          setLeadRecordings([]);
        }
      }
    };

    void refreshCallArtifacts();
    const intervalId = window.setInterval(() => void refreshCallArtifacts(), 6000);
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
      preferredLanguage: "unknown",
      category: manualLeadForm.category.trim() || "Manual",
      address: manualLeadForm.address.trim() || "Address pending",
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
      qualificationReason: "Added manually in the dashboard.",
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

  async function handleStartLead(lead: FinderLead, callDetails: ManualCallDetails) {
    if (startingLeadIds.has(lead.leadId)) return;
    if (lead.source === "MOCK" && !lead.phone?.trim()) {
      setError("Manual leads need a phone number for the test call.");
      return;
    }
    setStartingLeadIds((current) => new Set(current).add(lead.leadId));
    setLeadNotice(null);
    setError(null);
    try {
      const response = await runTwilioDefaultCall(lead, callDetails.callMode, callDetails);
      setSelectedLeadId(lead.leadId);
      setLeadNotice(`${lead.businessName}: ${callDetails.callMode === "warm" ? "Warm call" : "Cold call"} started to ${response.to} (${response.status}).`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Lead could not be started");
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
            title="Go to voice control"
            aria-label="Go to voice control"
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
              <div className="filter-tabs" aria-label="Filter leads">
                {(["ALL", "B2B", "B2C"] as const).map((filter) => (
                  <button
                    className={leadFilter === filter ? "active" : ""}
                    key={filter}
                    onClick={() => setLeadFilter(filter)}
                  >
                    {filter === "ALL" ? "All" : filter}
                  </button>
                ))}
              </div>
              <button
                className="icon-button"
                onClick={() => setShowManualLeadForm((open) => !open)}
                title="Add lead"
                aria-label="Add lead"
              >
                <Plus size={18} />
              </button>
            </div>
          </div>
          {showManualLeadForm ? (
            <form className="manual-lead-form" onSubmit={handleAddManualLead}>
              <label>
                Company
                <input
                  value={manualLeadForm.businessName}
                  onChange={(event) => updateManualLeadField("businessName", event.target.value)}
                  placeholder="e.g. Autohaus Schneider"
                  required
                />
              </label>
              <label>
                Type
                <select
                  value={manualLeadForm.leadType}
                  onChange={(event) => updateManualLeadField("leadType", event.target.value as LeadType)}
                >
                  <option value="B2B">B2B</option>
                  <option value="B2C">B2C</option>
                </select>
              </label>
              <label>
                Category
                <input
                  value={manualLeadForm.category}
                  onChange={(event) => updateManualLeadField("category", event.target.value)}
                  placeholder="Autohaus, Logistik, Privat"
                />
              </label>
              <label>
                Address
                <input
                  value={manualLeadForm.address}
                  onChange={(event) => updateManualLeadField("address", event.target.value)}
                  placeholder="Street, city"
                />
              </label>
              <label>
                Phone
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
                  Cancel
                </button>
                <button type="submit" className="primary-action">
                  Add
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
                No leads yet. Start the finder or voice workflow.
              </div>
            )}
          </div>
        </div>

        <LeadDetail
          lead={selectedLead}
          transcripts={leadTranscripts}
          recordings={leadRecordings}
          onStartLead={(lead, callDetails) => void handleStartLead(lead, callDetails)}
          starting={selectedLead ? startingLeadIds.has(selectedLead.leadId) : false}
        />
      </section>
    </main>
  );
}

function LeadDetail({
  lead,
  transcripts,
  recordings,
  onStartLead,
  starting,
}: {
  lead: FinderLead | null;
  transcripts: CallTranscriptItem[];
  recordings: CallRecordingItem[];
  onStartLead: (lead: FinderLead, callDetails: ManualCallDetails) => void;
  starting: boolean;
}) {
  const [callMode, setCallMode] = useState<CallMode>("cold");
  const [showCallPrep, setShowCallPrep] = useState(false);
  const [callPrep, setCallPrep] = useState({
    preferredLanguage: "unknown" as PreferredLanguage,
    contactName: "",
    contactEmail: "",
    callGoal: "Confirm solar interest and collect the best email for the estimate.",
    callNotes: "",
  });

  if (!lead) {
    return (
      <aside className="lead-detail-panel">
        <div className="lead-image-placeholder">No lead selected</div>
      </aside>
    );
  }

  const imageUrl = lead.roofImageUrl;
  const callTarget = callTargetLabel(lead);
  const requestedManualTarget = lead.source === "MOCK" ? (lead.phone || "Phone missing") : null;
  const missingManualPhone = lead.source === "MOCK" && !lead.phone?.trim();
  return (
    <aside className="lead-detail-panel">
      <div className="lead-detail-image">
        {imageUrl ? (
          <img src={imageUrl} alt={`${lead.businessName} roof image`} />
        ) : (
          <div className="lead-image-placeholder">No roof image available for this address</div>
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
          <span>Category<strong>{lead.category}</strong></span>
          <span>Rating<strong>{lead.rating ? lead.rating.toFixed(1) : "n/a"}</strong></span>
          <span>Solar<strong>{lead.solar.estimatedKwPeak.toFixed(1)} kWp</strong></span>
          <span>Panels<strong>{lead.solar.panelCount}</strong></span>
          <span>Yield<strong>{lead.solar.yearlyEnergyKwh.toLocaleString("en-US")} kWh</strong></span>
          <span>Profit<strong>{Math.round(lead.solar.profitabilityScore * 100)}%</strong></span>
          <span>Preferred language<strong>{preferredLanguageLabel(lead.preferredLanguage)}</strong></span>
        </div>
        <div className="lead-links">
          {lead.website ? <a href={lead.website} target="_blank" rel="noreferrer">Website</a> : null}
          {lead.googleMapsUrl ? <a href={lead.googleMapsUrl} target="_blank" rel="noreferrer">Google Maps</a> : null}
          {lead.phone ? <span>{lead.phone}</span> : null}
        </div>
        <div className="lead-detail-actions">
          <button className="primary-action" disabled={starting} onClick={() => setShowCallPrep((open) => !open)} type="button">
            <Play size={16} />
            {starting ? "Starting..." : "Start lead manually"}
          </button>
          <span>Agent 1 Status: {lead.agent1Status}</span>
        </div>
        {showCallPrep ? (
          <form
            className="call-prep-box"
            onSubmit={(event) => {
              event.preventDefault();
              onStartLead(lead, {
                callMode,
                preferredLanguage: callPrep.preferredLanguage,
                contactName: callPrep.contactName.trim() || undefined,
                contactEmail: callPrep.contactEmail.trim() || undefined,
                callGoal: callPrep.callGoal.trim() || undefined,
                callNotes: callPrep.callNotes.trim() || undefined,
              });
            }}
          >
            <div className="call-prep-head">
              <strong>Prepare call</strong>
              <div className="call-mode-toggle" aria-label="Choose call type">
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
            </div>
            <div className="call-prep-grid">
              <label>
                Contact person
                <input
                  value={callPrep.contactName}
                  onChange={(event) => setCallPrep((current) => ({ ...current, contactName: event.target.value }))}
                  placeholder="optional"
                />
              </label>
              <label>
                E-Mail
                <input
                  value={callPrep.contactEmail}
                  onChange={(event) => setCallPrep((current) => ({ ...current, contactEmail: event.target.value }))}
                  placeholder="if known"
                />
              </label>
            </div>
            <label>
              Call goal
              <input
                value={callPrep.callGoal}
                onChange={(event) => setCallPrep((current) => ({ ...current, callGoal: event.target.value }))}
              />
            </label>
            <label>
              Note for the agent
              <textarea
                value={callPrep.callNotes}
                onChange={(event) => setCallPrep((current) => ({ ...current, callNotes: event.target.value }))}
                placeholder="e.g. check website, keep it brief"
              />
            </label>
            <label>
              Preferred language
              <select
                value={callPrep.preferredLanguage}
                onChange={(event) => setCallPrep((current) => ({ ...current, preferredLanguage: event.target.value as PreferredLanguage }))}
              >
                <option value="unknown">Not set</option>
                <option value="en">English</option>
                <option value="de">German</option>
              </select>
            </label>
            <div className="call-prep-summary">
              <span>Business: {lead.businessName}</span>
              <span>Website: solarpingu.com</span>
              <span>Target number: {callTarget}</span>
              <span>Mode: {lead.source === "MOCK" ? "Manual lead number will be called." : "Cost-control mode uses the default test number."}</span>
              {requestedManualTarget ? <span>Saved manual number: {requestedManualTarget}</span> : null}
            </div>
            <div className="manual-lead-actions">
              <button type="button" className="secondary-action" onClick={() => setShowCallPrep(false)}>
                Cancel
              </button>
              <button type="submit" className="primary-action" disabled={starting || missingManualPhone}>
                {starting ? "Starting..." : `Start ${callMode === "warm" ? "warm" : "cold"} call now`}
              </button>
            </div>
            {missingManualPhone ? (
              <p className="call-prep-warning">Add a phone number to the manual lead first.</p>
            ) : null}
          </form>
        ) : null}
        <div className="qualification-box">
          <strong>{lead.solar.decision}</strong>
          <p>{lead.qualificationReason}</p>
          <small>
            Vision: {Math.round(lead.vision.visualSolarPotentialScore * 100)}% · {lead.vision.roofType}
          </small>
        </div>
        <div className="lead-transcript-box">
          <div className="lead-transcript-head">
            <strong>Call transcript</strong>
            <span>{transcripts.length}</span>
          </div>
          {transcripts.length ? (
            <textarea className="lead-transcript-textarea" readOnly value={formatTranscriptText(transcripts)} />
          ) : (
            <p className="lead-transcript-empty">No call transcript for this lead yet.</p>
          )}
        </div>
        <div className="lead-recording-box">
          <div className="lead-transcript-head">
            <strong>Call recordings</strong>
            <span>{recordings.length}</span>
          </div>
          {recordings.length ? (
            <div className="lead-recording-list">
              {recordings.slice(-4).reverse().map((recording) => (
                <article className="lead-recording-item" key={recording.recordingSid}>
                  <div>
                    <strong>{recording.recordingStatus}</strong>
                    <small>
                      {recording.recordingDuration ? `${recording.recordingDuration}s` : "duration open"} - {new Date(recording.createdAt).toLocaleTimeString("en-US", { hour: "2-digit", minute: "2-digit" })}
                    </small>
                  </div>
                  {recording.audioUrl ? (
                    <audio controls preload="none" src={recording.audioUrl} />
                  ) : (
                    <p>Recording is still processing.</p>
                  )}
                </article>
              ))}
            </div>
          ) : (
            <p className="lead-transcript-empty">No recording for this lead yet.</p>
          )}
        </div>
      </div>
    </aside>
  );
}

function formatTranscriptText(items: CallTranscriptItem[]) {
  return items.map((item) => {
    const time = new Date(item.createdAt).toLocaleTimeString("en-US", { hour: "2-digit", minute: "2-digit" });
    const suffix = item.isPartial ? " ..." : "";
    return `[${time}] ${transcriptLabel(item)}: ${item.transcript}${suffix}`;
  }).join("\n");
}

function preferredLanguageLabel(language?: PreferredLanguage | null) {
  if (language === "en") return "English";
  if (language === "de") return "German";
  return "Not set";
}

function transcriptLabel(item: CallTranscriptItem) {
  if (item.speaker === "agent") return "Agent";
  if (item.source === "speechmatics") return item.isPartial ? "Lead - Speechmatics live" : "Lead - Speechmatics";
  if (item.source === "twilio_gather") return "Lead - Twilio fallback";
  return "Lead";
}

function VoicePage() {
  const [summary, setSummary] = useState<DashboardSummary>(fallbackSummary);
  const [voiceMode, setVoiceMode] = useState<VoiceMode>("idle");
  const [command, setCommand] = useState("Start the solar lead workflow in Frankfurt");
  const [transcript, setTranscript] = useState("Voice channel ready. Task Manager is waiting for a command.");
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
      text: "Ready. Ask about leads or start a workflow."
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
              ? `Standby active. Watching ${dashboard.leads.length} leads, no new open leads.`
              : "Standby active. Manager is waiting for incoming leads."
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

  async function handleCallPipelineStart(
    lead: FinderLead,
    callMode: CallMode = "cold",
    details?: ManualCallDetails,
  ) {
    if (callPipelineLeadIds.has(lead.leadId)) return;
    if (lead.source === "MOCK" && !lead.phone?.trim()) {
      setError("Manual leads need a phone number before the voice call can start.");
      pushChat({
        role: "manager",
        text: `${lead.businessName} has no phone number. Add a number to the manual lead.`
      });
      return;
    }
    setCallPipelineLeadIds((current) => new Set(current).add(lead.leadId));
    setError(null);
    activateAgent("ghosting");
    const modeLabel = callMode === "warm" ? "Warm Call" : "Cold Call";
    const targetLabel = callTargetLabel(lead);
    setTranscript(`Call Agent is starting a ${modeLabel} for ${lead.businessName}; target number ${targetLabel}.`);
    pushChat({
      role: "manager",
      text: `Call Agent is starting a ${modeLabel} for ${lead.businessName}. Target number: ${targetLabel}.`,
      links: [{ label: "Open lead", href: `/?leadId=${lead.leadId}#leads` }]
    });
    try {
      const response = await runTwilioDefaultCall(lead, callMode, details);
      completeAgent("ghosting");
      setCompletedAgentIds([]);
      setTranscript(`Twilio call started: ${response.status} (${response.callSid || "pending SID"}).`);
      pushChat({
        role: "manager",
        text: `${lead.businessName} is selected as context. Twilio is now calling ${response.to} from ${response.from} via ${modeLabel}.`,
        links: [{ label: "Open lead", href: `/?leadId=${lead.leadId}#leads` }]
      });
    } catch (err) {
      setActiveAgentIds([]);
      setCompletedAgentIds([]);
      setError(err instanceof Error ? err.message : "Call pipeline could not be started");
      pushChat({
        role: "manager",
        text: err instanceof Error ? `Call pipeline error: ${err.message}` : "Call pipeline error."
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
      text: `Standby picked up ${lead.businessName} and is processing the lead.`,
      links: [{ label: "Open lead", href: `/?leadId=${lead.leadId}#leads` }]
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
        ? `${lead.businessName} was processed in standby. Agent 1 was started; test mode routes the call to ${agent1TestPhoneNumber}.`
        : `${lead.businessName} was processed in standby: ${lead.qualified ? "qualified" : "not qualified"}, ${lead.solar.estimatedKwPeak.toFixed(1)} kWp potential.`,
      links: [
        { label: "Open lead", href: `/?leadId=${lead.leadId}#leads` },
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
      setTranscript("Standby stopped. Agents are back in idle mode.");
      setManagerTasks([]);
      pushChat({ role: "manager", text: "Standby stopped. I will no longer react to leads automatically." });
      return;
    }

    processedLeadIdsRef.current = new Set();
    standbyEnabledRef.current = true;
    setStandbyEnabled(true);
    setVoiceMode("standby");
    setActiveAgentIds([]);
    setCompletedAgentIds([]);
    setSelectedAgent("orchestrator");
    setTranscript("Standby active. Manager is watching incoming and existing leads.");
    setManagerTasks([]);
    pushChat({ role: "manager", text: "Standby active. I am processing existing leads and watching for new ones." });
  }

  async function handleRunCommand(commandOverride?: string) {
    const currentCommand = (commandOverride ?? command).trim();
    if (!currentCommand || voiceMode === "orchestrating") {
      return;
    }
    if (commandOverride !== undefined) {
      setCommand(currentCommand);
    }
    setVoiceMode("orchestrating");
    setActiveAgentIds([]);
    setCompletedAgentIds([]);
    setTranscript(`Task Manager interpretiert: "${currentCommand}"`);
    setError(null);
    pushChat({ role: "user", text: currentCommand });
    try {
      const leadCallRequest = parseVoiceLeadCallRequest(currentCommand, summary.leads, callPipelineLeadIds);
      if (leadCallRequest) {
        setManagerTasks(buildVoiceLeadCallTasks(leadCallRequest));
        updateManagerTask(0, "running");
        activateAgent("orchestrator");
        setTranscript(`${leadCallRequest.lead.businessName} selected for voice call.`);
        await delay(180);
        completeAgent("orchestrator");
        updateManagerTask(0, "done");
        updateManagerTask(1, "running");
        if (!leadCallRequest.leadMatchedByName) {
          pushChat({
            role: "manager",
            text: `I did not find a lead name in the command, so I am using the next available lead: ${leadCallRequest.lead.businessName}.`,
            links: [{ label: "Open lead", href: `/?leadId=${leadCallRequest.lead.leadId}#leads` }]
          });
        }
        await handleCallPipelineStart(leadCallRequest.lead, leadCallRequest.callMode, leadCallRequest.details);
        updateManagerTask(1, "done");
        setVoiceMode(standbyEnabled ? "standby" : "idle");
        setActiveAgentIds([]);
        setCompletedAgentIds([]);
        setSelectedAgent("orchestrator");
        setManagerTasks([]);
        return;
      }

      const plan = await planManagerCommand(currentCommand);
      const plannedTasks = withTelegramTask(normalizeManagerTasks(plan.tasks), currentCommand);
      const city = cleanExtractedCity(plan.city) || cleanExtractedCity(extractCity(currentCommand)) || defaultCity;
      const asksLeadCount = plan.answerMode === "direct" || plan.intent === "lead_count" || isLeadCountQuestion(currentCommand);
      const callsNextLead = isCallNextLeadIntent(currentCommand, plan.intent);
      let response: WorkflowResponse | null = null;

      setManagerTasks(plannedTasks);
      if (callsNextLead) {
        const nextLead = nextCallableLead(summary.leads, callPipelineLeadIds);
        if (!nextLead) {
          activateAgent("ghosting");
          setTranscript(`No dashboard lead found. I am still starting the Twilio default call to ${agent1TestPhoneNumber}.`);
          const defaultCall = await runTwilioDefaultCall();
          completeAgent("ghosting");
          setVoiceMode(standbyEnabled ? "standby" : "idle");
          setManagerTasks([]);
          pushChat({
            role: "manager",
            text: `No dashboard lead found. Twilio is calling the default number ${defaultCall.to} from ${defaultCall.from}. Status: ${defaultCall.status}.`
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
          text: `In ${city}, I found ${response.finder.discoveredCount} ${noun}. ${response.finder.qualifiedCount} are qualified.`,
          links: [
            { label: firstLead ? "Open first lead" : "Open leads", href: leadLink },
            { label: "Dashboard", href: "/#leads" }
          ]
        });
        setTranscript(`Antwort bereit: ${response.finder.discoveredCount} Leads in ${city}.`);
      } else {
        const firstLead = response.finder.leads?.[0];
        pushChat({
          role: "manager",
          text: `Workflow complete: ${response.finder.discoveredCount} leads found, ${response.finder.qualifiedCount} qualified, and ${response.finder.sentToAgent1Count} prepared for Agent 1.`,
          links: [
            { label: firstLead ? "Open discovered lead" : "Leads in dashboard", href: firstLead ? `/?leadId=${firstLead.leadId}#leads` : "/#leads" },
            { label: "Open dashboard", href: "/" }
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
      setTranscript("Task Manager could not complete the workflow.");
    }
  }

  function handleVoiceStart() {
    const SpeechRecognition =
      (window as any).SpeechRecognition || (window as any).webkitSpeechRecognition;
    if (!SpeechRecognition) {
      setVoiceMode("error");
      setError("Speech input is not supported in this browser.");
      setTranscript("Fallback active: type a command and press Run Command.");
      return;
    }

    const recognition = new SpeechRecognition();
    recognition.lang = "en-US";
    recognition.interimResults = false;
    recognition.maxAlternatives = 1;
    let spokenCommand = "";
    setVoiceMode("listening");
    setTranscript("Listening...");
    recognition.onresult = (event: any) => {
      const spokenText = String(event.results?.[0]?.[0]?.transcript || "").trim();
      spokenCommand = spokenText;
      setVoiceMode("transcribing");
      setTranscript(spokenText || "No speech text recognized.");
      if (spokenText) {
        setCommand(spokenText);
      }
    };
    recognition.onerror = () => {
      setVoiceMode("error");
      setTranscript("Voice capture stopped.");
    };
    recognition.onend = () => {
      if (spokenCommand) {
        void handleRunCommand(spokenCommand);
        return;
      }
      setVoiceMode((current) => (current === "listening" || current === "transcribing" ? "idle" : current));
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
            title={standbyEnabled ? "Stop agents" : "Start agents"}
            type="button"
          >
            {standbyEnabled ? <Square size={16} /> : <Play size={16} />}
            <span>{standbyEnabled ? "Stop" : "Play"}</span>
          </button>
          <svg className="swarm-lines" viewBox="0 0 100 100" aria-hidden="true">
            {agents.map((agent) => (
              <g
                className={`${agent.position} ${agent.status === "active" ? "active" : ""}`}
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
              <span>{orbSubtitle(voiceMode)}</span>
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
                title={`Open ${agent.name} logs`}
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
                          title="Start call pipeline"
                          type="button"
                        >
                          <Play size={13} />
                        </button>
                      </article>
                    ))
                  ) : (
                    <p className="call-pipeline-empty">No leads in the dashboard.</p>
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
  const discovered = Number(kpis.find((kpi) => kpi.label === "Discovered Leads" || kpi.label === "Gefundene Leads")?.value ?? 0);
  const scheduled = Number(
    kpis.find((kpi) => kpi.label === "Scheduled Calls" || kpi.label === "An Agent 1")?.value ?? 0
  );
  const backendClosingRate = kpis.find((kpi) => kpi.label === "Closing Rate")?.value;
  const closingRate = backendClosingRate ?? (discovered ? `${Math.round((scheduled / discovered) * 100)}%` : "0%");
  const normalizedKpis = kpis.map((kpi) => (
    kpi.label === "An Agent 1"
      ? { label: "Scheduled Calls", value: kpi.value, detail: "Agent 1 appointments" }
    : kpi.label === "Gefundene Leads"
      ? { label: "Discovered Leads", value: kpi.value, detail: "Finder Agent" }
    : kpi.label === "Qualifiziert"
      ? { label: "Qualified", value: kpi.value, detail: kpi.detail }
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
    if (kpi.label === "Discovered Leads") {
      return { ...kpi, value: String(Number(kpi.value) + 1) };
    }
    if (kpi.label === "Qualified") {
      return { ...kpi, value: String(Number(kpi.value) + 1) };
    }
    return kpi;
  });
  const discovered = Number(kpis.find((kpi) => kpi.label === "Discovered Leads")?.value ?? leads.length);
  const scheduled = Number(kpis.find((kpi) => kpi.label === "Scheduled Calls")?.value ?? 0);
  const closingRate = discovered ? `${Math.round((scheduled / discovered) * 100)}%` : "0%";

  return {
    ...summary,
    kpis: kpis.map((kpi) => (
      kpi.label === "Closing Rate"
        ? { ...kpi, value: kpi.detail === "Answered Calls / Leads" ? kpi.value : closingRate }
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
      ? { ...kpi, value: kpi.detail === "Answered Calls / Leads" ? kpi.value : closingRate }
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
        <div className="empty-state">No agent runs yet.</div>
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
        "Parses command intent",
        "Checks agent availability",
        recentFinderRun ? `Latest run: ${recentFinderRun.runId}` : "No workflow run yet"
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
        "Categories: car dealership, logistics, warehouse",
        "Deduplicates place IDs",
        "Sends candidates to Feasibility Ops"
      ]
    },
    {
      id: "qualification",
      name: "Qualification Agent",
      role: "Checks lead data and sales readiness.",
      status: statusFor("qualification"),
      step: isActive("qualification") ? "Scoring readiness" : "Idle",
      position: "qualification",
      logs: [
        "Evaluates lead fit",
        "Checks owner and budget signals",
        "Marks leads for follow-up"
      ]
    },
    {
      id: "agent2",
      name: "Feasibility Ops Agent",
      role: "Agent 2 solar analysis, roof image, kWp, and profitability.",
      status: statusFor("agent2", summary.warnings.some((item) => item.includes("Solar")) ? "blocked" : "idle"),
      step: isActive("agent2") ? "Calculating kWp" : "Models loaded",
      position: "feasibility",
      logs: [
        "Geocoding Service verbunden",
        "Solar Service berechnet Potenzial",
        "Decision Service sets the next action"
      ]
    },
    {
      id: "ghosting",
      name: "Call Agent",
      role: "Starts call, video, and email pipelines for selected leads.",
      status: statusFor("ghosting"),
      step: isActive("ghosting") ? "Calling lead" : "Call ready",
      position: "ghosting",
      logs: [
        "Waiting for call pipeline start",
        `Test mode routes calls to ${agent1TestPhoneNumber}`,
        "Passes lead context to Agent 1"
      ]
    },
    {
      id: "telegram",
      name: "Telegram Agent",
      role: "Continues qualified leads through Telegram chat and formula intake.",
      status: statusFor("telegram"),
      step: isActive("telegram") ? "Syncing chat context" : "Bot ready",
      position: "telegram",
      logs: [
        "Accepts /formula intake",
        "Deep-links existing leads with /start",
        "Replies with lead-aware solar context"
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
        ? "Manager reads intent, city, target agents, and requested action."
        : "Waiting for speech input or chat command.",
      agentId: "orchestrator",
      action: "plan",
      status: running ? "running" : latestRun ? "done" : "queued",
    },
    {
      title: "Call Finder Agent",
      detail: running
        ? "Manager calls Finder Agent: Google Places returns B2B candidates."
        : hasLeads
          ? `${summary.leads.length} leads loaded from the latest finder context.`
          : "No finder run in dashboard context yet.",
      agentId: "finder",
      action: "finder",
      status: running ? "running" : hasLeads ? "done" : "queued",
    },
    {
      title: "Call Solar Expert Agent",
      detail: running
        ? "Manager calls Agent 2 Solar Expert: roof image, kWp, and profitability are evaluated."
        : latestRun
          ? "Solar analysis from the latest workflow is available in the dashboard."
          : "Waiting for qualified finder candidates.",
      agentId: "agent2",
      action: "agent2",
      status: running ? "running" : latestRun ? "done" : "queued",
    },
    {
      title: "Check qualification",
      detail: hasQualifiedLeads
        ? "Qualified leads are prepared for Agent 1 and follow-up."
        : "Manager is waiting for lead readiness, vision score, and profitability.",
      agentId: "qualification",
      action: "qualification",
      status: running ? "running" : hasQualifiedLeads ? "done" : "queued",
    },
    {
      title: "Start Call Agent",
      detail: running
        ? `Call/video/email payload is being prepared; test target is ${agent1TestPhoneNumber}.`
        : "Call Pipeline bleibt bereit.",
      agentId: "ghosting",
      action: "call_pipeline",
      status: running ? "running" : latestRun ? "done" : "queued",
    },
    {
      title: "Sync Telegram Bot",
      detail: running
        ? "Telegram context is prepared for chat handoff without starting a phone call."
        : "Telegram Bot remains ready for formula intake and lead deep links.",
      agentId: "telegram",
      action: "telegram_handoff",
      status: running ? "running" : latestRun ? "done" : "queued",
    },
  ];
}

function buildLeadStandbyTasks(lead: FinderLead): ManagerTask[] {
  return [
    {
      title: "Claim lead",
      detail: `Manager claims ${lead.businessName} from the lead inbox.`,
      agentId: "orchestrator",
      action: "standby_claim_lead",
      status: "queued",
    },
    {
      title: "Check qualification",
      detail: `${lead.businessName}: check lead data, sales readiness, and B2B/B2C context.`,
      agentId: "qualification",
      action: "standby_qualification",
      status: "queued",
    },
    {
      title: "Call Solar Expert",
      detail: `Evaluate ${lead.solar.estimatedKwPeak.toFixed(1)} kWp, ${lead.solar.panelCount} panels, and profitability.`,
      agentId: "agent2",
      action: "standby_agent2",
      status: "queued",
    },
    {
      title: "Start Call Agent",
      detail: lead.sentToAgent1
        ? `Start Agent 1 again; test mode uses ${agent1TestPhoneNumber} as the lead number.`
        : `Start Agent 1; test mode uses ${agent1TestPhoneNumber} as the lead number.`,
      agentId: "ghosting",
      action: "standby_follow_up",
      status: "queued",
    },
    {
      title: "Prepare Telegram handoff",
      detail: `Telegram Bot can continue ${lead.businessName} by chat using the lead ID.`,
      agentId: "telegram",
      action: "standby_telegram",
      status: "queued",
    },
  ];
}

function buildVoiceLeadCallTasks(request: VoiceLeadCallRequest): ManagerTask[] {
  const modeLabel = request.callMode === "warm" ? "Warm Call" : "Cold Call";
  return [
    {
      title: "Select lead from voice command",
      detail: request.leadMatchedByName
        ? `${request.lead.businessName} was recognized in the voice command.`
        : `${request.lead.businessName} was selected as the next available lead.`,
      agentId: "orchestrator",
      action: "voice_select_lead",
      status: "queued",
    },
    {
      title: `Start ${modeLabel}`,
      detail: `Call Agent startet den ${modeLabel} mit Lead-Kontext und Voice-Notiz.`,
      agentId: "ghosting",
      action: "voice_custom_call",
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
    : buildManagerTasks(fallbackSummary, "idle", "Manager is waiting for a command.");
}

function withTelegramTask(tasks: ManagerTask[], command: string): ManagerTask[] {
  const normalized = normalizeForVoiceMatch(command);
  const mentionsTelegram = normalized.includes("telegram") || normalized.includes("bot") || normalized.includes("chat");
  if (!mentionsTelegram || tasks.some((task) => task.agentId === "telegram" || task.action.includes("telegram"))) {
    return tasks;
  }
  return [
    ...tasks,
    {
      title: "Prepare Telegram handoff",
      detail: "Telegram Bot receives the same lead context for chat follow-up; no phone call is started.",
      agentId: "telegram",
      action: "telegram_handoff",
      status: "queued",
    },
  ];
}

function shouldRunWorkflowForTask(task: ManagerTask) {
  return task.agentId === "finder" || task.action.includes("finder") || task.action.includes("workflow");
}

function parseVoiceLeadCallRequest(
  command: string,
  leads: FinderLead[],
  busyLeadIds: Set<string>,
): VoiceLeadCallRequest | null {
  const normalized = normalizeForVoiceMatch(command);
  const hasCall = ["ruf", "rufe", "anruf", "anrufen", "call", "telefon"].some((token) => normalized.includes(token));
  const hasCallMode = ["cold", "kalt", "warm", "custom"].some((token) => normalized.includes(token));
  const mentionsLead = normalized.includes("lead");
  if (!hasCall || (!hasCallMode && !mentionsLead)) return null;

  const callMode: CallMode = normalized.includes("warm") ? "warm" : "cold";
  const matchedLead = findLeadFromVoiceCommand(command, leads, busyLeadIds);
  const lead = matchedLead?.lead ?? nextCallableLead(leads, busyLeadIds);
  if (!lead) return null;

  return {
    lead,
    callMode,
    leadMatchedByName: Boolean(matchedLead?.matchedByName),
    details: {
      callMode,
      callGoal: callMode === "warm"
        ? "Follow up on solar interest and collect the best email for the estimate."
        : "Confirm solar interest and collect the best email for the estimate.",
      callNotes: `Voice command: ${command}`,
    },
  };
}

function findLeadFromVoiceCommand(
  command: string,
  leads: FinderLead[],
  busyLeadIds: Set<string>,
): { lead: FinderLead; matchedByName: boolean } | null {
  const normalized = normalizeForVoiceMatch(command);
  const ordinalIndex = voiceLeadOrdinalIndex(normalized);
  const availableLeads = leads.filter((lead) => !busyLeadIds.has(lead.leadId));
  if (ordinalIndex !== null && availableLeads[ordinalIndex]) {
    return { lead: availableLeads[ordinalIndex], matchedByName: false };
  }

  let best: { lead: FinderLead; score: number } | null = null;
  for (const lead of availableLeads) {
    const nameTokens = voiceMatchTokens(lead.businessName);
    const categoryTokens = voiceMatchTokens(lead.category);
    const addressTokens = voiceMatchTokens(lead.address).slice(0, 4);
    const score = [
      ...nameTokens.map((token) => normalized.includes(token) ? 3 : 0),
      ...categoryTokens.map((token) => normalized.includes(token) ? 1 : 0),
      ...addressTokens.map((token) => normalized.includes(token) ? 1 : 0),
    ].reduce<number>((sum, value) => sum + value, 0);
    if (!best || score > best.score) {
      best = { lead, score };
    }
  }

  return best && best.score >= 3 ? { lead: best.lead, matchedByName: true } : null;
}

function voiceLeadOrdinalIndex(normalizedCommand: string) {
  if (["erst", "ersten", "erste", "1.", "nummer eins", "first"].some((token) => normalizedCommand.includes(token))) return 0;
  if (["zweit", "zweiten", "zweite", "2.", "nummer zwei", "second"].some((token) => normalizedCommand.includes(token))) return 1;
  if (["dritt", "dritten", "dritte", "3.", "nummer drei", "third"].some((token) => normalizedCommand.includes(token))) return 2;
  return null;
}

function isCallNextLeadIntent(command: string, intent: string) {
  if (intent === "call_next_lead") return true;
  const normalized = normalizeForVoiceMatch(command);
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

function callTargetLabel(lead: FinderLead) {
  return lead.source === "MOCK" && lead.phone?.trim() ? lead.phone.trim() : agent1TestPhoneNumber;
}

function normalizeForVoiceMatch(value: string) {
  return value
    .toLowerCase()
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "")
    .replace(/ß/g, "ss")
    .replace(/ä/g, "ae")
    .replace(/ö/g, "oe")
    .replace(/ü/g, "ue")
    .replace(/[^a-z0-9.+]+/g, " ")
    .replace(/\s+/g, " ")
    .trim();
}

function voiceMatchTokens(value: string) {
  return normalizeForVoiceMatch(value)
    .split(" ")
    .filter((token) => token.length >= 3 && !["und", "der", "die", "das", "gmbh"].includes(token));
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
      title: event.businessName ? `Checking ${event.businessName}` : event.step,
      detail,
      agentId,
      action: "finder_trace",
      status,
    },
  ];
}

function normalizeSwarmAgentId(agentId: string): SwarmAgent["id"] {
  if (
    agentId === "finder"
    || agentId === "agent2"
    || agentId === "qualification"
    || agentId === "ghosting"
    || agentId === "telegram"
  ) {
    return agentId;
  }
  return "orchestrator";
}

function logAgentRunId(agentId: SwarmAgent["id"]): AgentId {
  if (agentId === "qualification" || agentId === "ghosting" || agentId === "telegram") return "orchestrator";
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
  if (agentId === "orchestrator") {
    return <BrandLogo src="/assets/brands/google-gemini.svg" alt="Google Gemini" />;
  }
  if (agentId === "finder") {
    return <BrandLogo src="/assets/brands/google.svg" alt="Google" />;
  }
  if (agentId === "agent2") {
    return <BrandLogo src="/assets/brands/google.svg" alt="Google" />;
  }
  if (agentId === "qualification") return <FeatherlessMark />;
  if (agentId === "ghosting") {
    return <BrandLogo src="/assets/brands/twilio.svg" alt="Twilio" />;
  }
  if (agentId === "telegram") {
    return <BrandLogo src="/assets/brands/telegram.svg" alt="Telegram" />;
  }
  const Icon = iconForAgent(agentId);
  return <Icon size={20} />;
}

function BrandLogo({ src, alt }: { src: string; alt: string }) {
  return <img className="brand-logo" src={src} alt={alt} />;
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

function orbSubtitle(mode: VoiceMode) {
  if (mode === "standby") return "Agents watching";
  if (mode === "listening") return "Recording";
  if (mode === "transcribing") return "Sending";
  if (mode === "orchestrating") return "Task Manager active";
  if (mode === "error") return "Check CST";
  return "Tap to transcribe";
}

function lineEnd(position: string) {
  return {
    manager: { x: 50, y: 14 },
    finder: { x: 18, y: 36 },
    qualification: { x: 24, y: 78 },
    feasibility: { x: 76, y: 36 },
    ghosting: { x: 82, y: 78 },
    telegram: { x: 50, y: 86 }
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

function cleanExtractedCity(value?: string | null) {
  if (!value) return null;
  const cleaned = value
    .replace(/\s+(and|und)\s+(prepare|sync|start|open|call|telegram|bot|chat|handoff|uebergabe|übergabe)\b.*$/i, "")
    .replace(/\s+(prepare|sync)\s+(telegram|bot|chat|handoff)\b.*$/i, "")
    .trim();
  return cleaned.length > 1 ? cleaned : null;
}

createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <App />
  </React.StrictMode>
);
