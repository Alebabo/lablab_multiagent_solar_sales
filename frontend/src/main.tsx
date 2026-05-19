import React, { useEffect, useMemo, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import {
  Activity,
  ArrowRight,
  Bot,
  BarChart3,
  CheckCircle2,
  Cpu,
  Euro,
  FileText,
  Leaf,
  Mail,
  MapPin,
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
import { loadCallRecordings, loadCallTranscripts, loadDashboard, planManagerCommand, runLeadAgent1, runLeadQualificationPipeline, runTwilioDefaultCall, runWorkflow, runWorkflowStream, transcribeSpeechmaticsVoice } from "./api";
import type { Agent1WorkflowRecord } from "./api";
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

type LandingDemoMode = "b2c" | "telegramLead" | "phoneLead" | "coldCall" | "telegramControl";

const defaultCity = "Frankfurt am Main";
const agent1TestPhoneNumber = "+491631501562";
const demoMedia = {
  inquiryVideo: "/assets/demos/inquiry-bot-in-action.mp4",
  controlVideo: "/assets/demos/control-bot-example.mp4",
  coldAudio: "/assets/demos/cold-lead-example.m4a",
  warmAudio: "/assets/demos/warm-lead-example.m4a"
};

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
  if (window.location.pathname === "/" || window.location.pathname === "/solaria" || window.location.pathname === "/landing") {
    return <SolariaLandingPage />;
  }
  if (window.location.pathname === "/lead-hub") return <DashboardPage />;
  if (window.location.pathname === "/demo") return <SolariaLandingPage />;
  if (window.location.pathname === "/voice") return <VoicePage />;
  if (window.location.pathname === "/agent-log") return <AgentLogPage />;
  return <DashboardPage />;
}

function SolariaLandingPage() {
  const [demoMode, setDemoMode] = useState<LandingDemoMode>("b2c");
  const [isTelegramMenuOpen, setIsTelegramMenuOpen] = useState(false);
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
      title: "Proposals in minutes",
      detail: "Branding, components, pricing, and incentives packaged into a customer-ready PDF."
    },
    {
      icon: Workflow,
      title: "Project workflow",
      detail: "From lead to commissioning: tasks, documents, installers, and appointments."
    },
    {
      icon: BarChart3,
      title: "Forecast & CRM",
      detail: "Pipeline, conversion, and margins at a glance for sales and leadership."
    },
    {
      icon: Zap,
      title: "Integrations",
      detail: "Accounting, inverter brands, email, calendar, and CRM workflows in one place."
    },
    {
      icon: MapPin,
      title: "Europe-wide coverage",
      detail: "Works across Europe and supports customer conversations in every major European language."
    }
  ];
  const demoPoints = [
    "Address plus satellite roof analysis",
    "Consumption and modules sized automatically",
    "Yield, CO2, and payback in real time",
    "Lead score and sales handoff"
  ];
  const demoTabs: Array<{ id: LandingDemoMode; label: string; detail: string }> = [
    { id: "b2c", label: "Roof Quote", detail: "B2C roof analysis" },
    { id: "telegramLead", label: "Telegram Intake", detail: "Lead capture chat" },
    { id: "phoneLead", label: "Voice Call", detail: "Speechmatics intake" },
    { id: "coldCall", label: "Cold Call", detail: "Find, scan, close" },
    { id: "telegramControl", label: "Agent Control", detail: "Bot steers workflows" }
  ];

  return (
    <main className="solaria-page">
      <header className="solaria-nav">
        <a className="solaria-brand" href="/">
          <img src="/assets/solar-pingu-logo.png" alt="" aria-hidden="true" />
          SolarPingu
        </a>
        <nav>
          <a href="#produkt">Product</a>
          <a href="#loesungen">Solutions</a>
          <a href="#preise">Pricing</a>
          <a href="/lead-hub#leads">Lead Hub</a>
          <a className="solaria-nav-cta" href="#loesungen">Book a demo</a>
        </nav>
      </header>

      <section className="solaria-hero">
        <div className="solaria-hero-copy">
          <div className="solaria-powered-by" aria-label="Powered by Speechmatics, Featherless.ai, Google DeepMind, and Vultr">
            <span>Powered by</span>
            <div>
              <span className="solaria-powered-brand">
                <img src="/assets/speechmatics-logo.svg" alt="" aria-hidden="true" />
                <strong>Speechmatics</strong>
              </span>
              <span className="solaria-powered-brand">
                <img src="/assets/brands/featherless.png" alt="" aria-hidden="true" />
                <strong>Featherless.ai</strong>
              </span>
              <span className="solaria-powered-brand wide">
                <img src="/assets/brands/google-deepmind.svg" alt="Google DeepMind" />
              </span>
              <span className="solaria-powered-brand">
                <img src="/assets/brands/vultr.svg" alt="Vultr" />
              </span>
            </div>
          </div>
          <h1>
            The AI operating system for <span>solar installers</span>
          </h1>
          <p>
            Plan PV systems, qualify leads automatically, create proposals, and manage
            projects across Europe from one AI-native platform, in every major European language.
          </p>
          <div className="solaria-actions">
            <a className="primary-action" href="#loesungen">
              Book a demo
              <ArrowRight size={16} />
            </a>
            <a className="secondary-action" href="#produkt">Explore product</a>
          </div>
        </div>
        <SolariaHeroAnimation />
      </section>

      <section className="solaria-logo-band" aria-label="Installer logos">
        <p>installers trust SolarPingu</p>
        {["SolarTec", "EnerGo", "VoltWorks", "SunFix", "PV Pros", "GreenGrid"].map((name) => (
          <span key={name}>{name}</span>
        ))}
      </section>

      <section id="produkt" className="solaria-section">
        <div className="solaria-section-head">
          <p className="eyebrow">Product</p>
          <h2>One platform. From first lead to finished installation.</h2>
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

      <section id="loesungen" className="solaria-demo-card">
        <div className="solaria-demo-copy">
          <p className="eyebrow">Live demo</p>
          <h2>Try the Solar Lead Hub.</h2>
          <p>
            See in 60 seconds how a homeowner submits a request and how SolarPingu
            scores it, plans it, and prepares it for your sales team.
          </p>
          <div className="solaria-demo-tabs" role="tablist" aria-label="Demo scenarios">
            {demoTabs.map((tab) => (
              <button
                key={tab.id}
                type="button"
                role="tab"
                aria-selected={demoMode === tab.id}
                className={demoMode === tab.id ? "active" : ""}
                onClick={() => setDemoMode(tab.id)}
              >
                <span>{tab.label}</span>
                <small>{tab.detail}</small>
              </button>
            ))}
          </div>
          <ul>
            {demoPoints.map((point) => (
              <li key={point}>
                <CheckCircle2 size={16} />
                {point}
              </li>
            ))}
          </ul>
          <a className="primary-action" href="#loesungen">
            Start demo
            <ArrowRight size={16} />
          </a>
        </div>
        <SolariaDemoScenarioV2 mode={demoMode} />
      </section>

      <section id="preise" className="solaria-pricing-tab">
        <article>
          <p className="eyebrow">Pricing</p>
          <h2>
            For pricing contact{" "}
            <a href="https://www.linkedin.com/in/alessandro-bonanno-173995358/" target="_blank" rel="noreferrer">
              us
            </a>
            .
          </h2>
        </article>
      </section>

      <section className="solaria-cta">
        <div>
          <img className="solaria-cta-logo" src="/assets/solar-pingu-logo.png" alt="Solar Pingu" />
          <h2>Ready to close more solar projects?</h2>
          <p>See in a personal demo how SolarPingu accelerates your sales workflow.</p>
          <a className="primary-action" href="#loesungen">
            Start demo
            <ArrowRight size={16} />
          </a>
        </div>
      </section>

      <footer className="solaria-footer">
        <p>
          <img src="/assets/solar-pingu-logo.png" alt="" aria-hidden="true" />
          (c) {new Date().getFullYear()} SolarPingu - The AI operating system for installers.
        </p>
        <nav>
          <a href="#">Imprint</a>
          <a href="#">Privacy</a>
          <a href="#">Contact</a>
        </nav>
      </footer>

      <div className={`solaria-telegram-shortcuts ${isTelegramMenuOpen ? "open" : ""}`}>
        <div className="solaria-telegram-menu" id="telegram-shortcuts-menu" role="menu">
          <a href="https://t.me/solarpingudemo_bot" target="_blank" rel="noreferrer" role="menuitem">
            <span>Open in Telegram</span>
            <small>@solarpingudemo_bot</small>
          </a>
          <a href="https://web.telegram.org/k/#@solarpingudemo_bot" target="_blank" rel="noreferrer" role="menuitem">
            <span>Open in browser</span>
            <small>web.telegram.org</small>
          </a>
        </div>
        <button
          type="button"
          aria-label="Open Telegram bot shortcuts"
          aria-expanded={isTelegramMenuOpen}
          aria-controls="telegram-shortcuts-menu"
          onClick={() => setIsTelegramMenuOpen((current) => !current)}
        >
          <img src="/assets/brands/telegram.svg" alt="" aria-hidden="true" />
          <span>Demo bot</span>
        </button>
      </div>
    </main>
  );
}

function SolariaDemoScenarioV2({ mode }: { mode: LandingDemoMode }) {
  return (
    <div className="solaria-demo-stack">
      <div className={`solaria-demo-panel ${mode === "b2c" ? "active" : ""}`} aria-hidden={mode !== "b2c"}>
        <div className="solaria-demo-surface solaria-configurator">
          <div className="solaria-config-head">
            <span><SunMedium size={20} /></span>
            <div>
              <strong>Solar configurator</strong>
              <small>Step 2 of 4</small>
            </div>
          </div>
          <div className="solaria-config-field">
            <small>Address</small>
            <span>{solariaAddress}</span>
          </div>
          <div className="solaria-config-grid">
            <div>
              <small>Roof area</small>
              <span>78 m2</span>
            </div>
            <div>
              <small>Orientation</small>
              <span>South-west / 28 deg</span>
            </div>
          </div>
          <div className="solaria-recommendation">
            <small>Recommendation</small>
            <strong>12.4 kWp - 9,800 kWh/year - 4.2 t CO2/year</strong>
          </div>
        </div>
      </div>

      <div className={`solaria-demo-panel ${mode === "telegramLead" ? "active" : ""}`} aria-hidden={mode !== "telegramLead"}>
        <MediaDemoSurface
          eyebrow="Inquiry bot"
          title="Telegram intake in action"
          detail="Real capture flow from the inquiry bot."
          videoSrc={demoMedia.inquiryVideo}
          autoPlayVideo
        />
      </div>

      <div className={`solaria-demo-panel ${mode === "phoneLead" ? "active" : ""}`} aria-hidden={mode !== "phoneLead"}>
        <MediaDemoSurface
          eyebrow="Voice examples"
          title="Warm and cold lead calls"
          detail="Real audio clips from the voice workflow."
          audioItems={[
            { label: "Warm lead example", src: demoMedia.warmAudio },
            { label: "Cold lead example", src: demoMedia.coldAudio }
          ]}
        />
      </div>

      <div className={`solaria-demo-panel ${mode === "coldCall" ? "active" : ""}`} aria-hidden={mode !== "coldCall"}>
        <MediaDemoSurface
          eyebrow="Cold lead"
          title="Outbound call example"
          detail="Real cold lead audio from the call flow."
          audioItems={[{ label: "Cold lead example", src: demoMedia.coldAudio }]}
        />
      </div>

      <div className={`solaria-demo-panel ${mode === "telegramControl" ? "active" : ""}`} aria-hidden={mode !== "telegramControl"}>
        <MediaDemoSurface
          eyebrow="Control bot"
          title="Agent control in Telegram"
          detail="Real control bot workflow with lead search and offer handoff."
          videoSrc={demoMedia.controlVideo}
          autoPlayVideo
        />
      </div>
    </div>
  );
}

function MediaDemoSurface({
  eyebrow,
  title,
  detail,
  videoSrc,
  autoPlayVideo = false,
  audioItems
}: {
  eyebrow: string;
  title: string;
  detail: string;
  videoSrc?: string;
  autoPlayVideo?: boolean;
  audioItems?: Array<{ label: string; src: string }>;
}) {
  return (
    <div className="solaria-demo-surface solaria-media-demo">
      <div className="solaria-media-copy">
        <small>{eyebrow}</small>
        <strong>{title}</strong>
        <span>{detail}</span>
      </div>
      {videoSrc ? (
        <video
          controls
          playsInline
          muted={autoPlayVideo}
          autoPlay={autoPlayVideo}
          loop={autoPlayVideo}
          preload={autoPlayVideo ? "auto" : "metadata"}
          src={videoSrc}
        />
      ) : null}
      {audioItems?.length ? (
        <div className="solaria-audio-list">
          {audioItems.map((item) => (
            <article key={item.src}>
              <div>
                <PhoneCall size={16} />
                <span>{item.label}</span>
              </div>
              <audio controls preload="metadata" src={item.src} />
            </article>
          ))}
        </div>
      ) : null}
    </div>
  );
}

function TelegramDemoHeader({ title, subtitle }: { title: string; subtitle: string }) {
  return (
    <div className="telegram-header">
      <div className="telegram-avatar"><Send size={18} /></div>
      <div>
        <strong>{title}</strong>
        <small>{subtitle}</small>
      </div>
    </div>
  );
}

function TelegramBubble({ side, time, children }: { side: "bot" | "user"; time: string; children: React.ReactNode }) {
  return (
    <div className={`telegram-bubble ${side}`}>
      <p>{children}</p>
      <time>{time}</time>
    </div>
  );
}

function SolariaDemoScenario({ mode }: { mode: LandingDemoMode }) {
  if (mode === "telegramLead") {
    return (
      <div className="solaria-demo-surface solaria-telegram-demo">
        <DemoSurfaceHeader icon={<Send size={20} />} title="Telegram Inquiry Bot" step="Lead captured in chat" />
        <div className="solaria-chat-thread">
          <div className="bot">Please choose the language first.</div>
          <div className="choice-row">
            <span>Deutsch</span>
            <span className="active">English</span>
            <span>Español</span>
          </div>
          <div className="bot">
            You can answer each question by text or voice message. Voice messages are transcribed with Speechmatics.
          </div>
          <div className="bot">1. What is your full name?</div>
          <div className="user">Mr Demo Lead</div>
          <div className="bot">2. What is your phone number?</div>
          <div className="user">+4917662355154</div>
          <div className="bot">3. What is the property address?</div>
          <div className="user">Am Schnittelberg 14, 65812 Bad Soden</div>
        </div>
        <div className="solaria-demo-result">
          <CheckCircle2 size={16} />
          <span>Lead added to Solar Lead Hub with English follow-up enabled.</span>
        </div>
      </div>
    );
  }

  if (mode === "phoneLead") {
    return (
      <div className="solaria-demo-surface solaria-phone-demo">
        <DemoSurfaceHeader icon={<PhoneCall size={20} />} title="Phone Lead" step="Live call intake" />
        <div className="solaria-call-card">
          <div className="solaria-call-orb"><PhoneCall size={30} /></div>
          <div>
            <strong>Inbound lead call</strong>
            <span>Speechmatics is transcribing live audio</span>
          </div>
          <em>00:42</em>
        </div>
        <div className="solaria-transcript">
          <p><strong>Caller</strong> I want a solar quote for my house in Bad Soden.</p>
          <p><strong>AI</strong> Great, I found the roof. I will prepare an English proposal.</p>
          <p><strong>System</strong> Intent: offer request · Lead score: A · Next step: call back</p>
        </div>
        <div className="solaria-demo-result">
          <CheckCircle2 size={16} />
          <span>Voice is transcribed, qualified, and routed into Agent 1.</span>
        </div>
      </div>
    );
  }

  if (mode === "telegramControl") {
    return (
      <div className="solaria-demo-surface solaria-control-demo">
        <DemoSurfaceHeader icon={<Bot size={20} />} title="Telegram Control Bot" step="Manager agent" />
        <div className="solaria-command-box">
          <small>User command</small>
          <strong>Prepare leads for next week and then qualify the leads from Frankfurt.</strong>
        </div>
        <div className="solaria-todo-board">
          <div>
            <span className="done">1</span>
            <p>Prepare next week's lead queue</p>
          </div>
          <div>
            <span className="active">2</span>
            <p>Qualify Frankfurt leads</p>
          </div>
          <div>
            <span>3</span>
            <p>Send final status message</p>
          </div>
        </div>
        <div className="solaria-ephemeral">
          <Sparkles size={15} />
          <span>Reasoning messages appear, update, and disappear before the final answer.</span>
        </div>
      </div>
    );
  }

  return (
    <div className="solaria-demo-surface solaria-configurator">
      <div className="solaria-config-head">
        <span><SunMedium size={20} /></span>
        <div>
          <strong>Solar configurator</strong>
          <small>Step 2 of 4</small>
        </div>
      </div>
      <div className="solaria-config-field">
        <small>Address</small>
        <span>{solariaAddress}</span>
      </div>
      <div className="solaria-config-grid">
        <div>
          <small>Roof area</small>
          <span>78 m2</span>
        </div>
        <div>
          <small>Orientation</small>
          <span>South-west / 28 deg</span>
        </div>
      </div>
      <div className="solaria-recommendation">
        <small>Recommendation</small>
        <strong>12.4 kWp · 9,800 kWh/year · 4.2 t CO2/year</strong>
      </div>
    </div>
  );
}

function DemoSurfaceHeader({ icon, title, step }: { icon: React.ReactNode; title: string; step: string }) {
  return (
    <div className="solaria-config-head">
      <span>{icon}</span>
      <div>
        <strong>{title}</strong>
        <small>{step}</small>
      </div>
    </div>
  );
}

const solariaAddress = "Am Schnittelberg 14, 65812 Bad Soden am Taunus";
const solariaStepDurations = [3200, 1800, 2600, 2400, 4200, 6000];

function SolariaHeroAnimation() {
  const [step, setStep] = useState(0);
  const [typed, setTyped] = useState("");

  useEffect(() => {
    const timeoutId = window.setTimeout(() => {
      setStep((current) => (current + 1) % solariaStepDurations.length);
    }, solariaStepDurations[step]);
    return () => window.clearTimeout(timeoutId);
  }, [step]);

  useEffect(() => {
    if (step !== 0) {
      setTyped("");
      return;
    }

    let index = 0;
    const intervalId = window.setInterval(() => {
      index += 1;
      setTyped(solariaAddress.slice(0, index));
      if (index >= solariaAddress.length) window.clearInterval(intervalId);
    }, 55);
    return () => window.clearInterval(intervalId);
  }, [step]);

  return (
    <div className="solaria-visual" aria-label="Automated SolarPingu roof analysis">
      <div className="solaria-browser-bar">
        <span />
        <span />
        <span />
        <div>
          <MapPin size={13} />
          {step === 0 ? "Enter address ..." : solariaAddress}
        </div>
        <em>
          <Sparkles size={13} />
          AI active
        </em>
      </div>

      <div className={`solaria-stage solaria-stage-search ${step === 0 ? "active" : ""}`}>
        <div>
          <p><Sparkles size={14} /> Step 1 - Capture address</p>
          <label>
            <Search size={18} />
            <span>{typed}</span>
            <i />
          </label>
          <small>We analyze the roof automatically using satellite imagery.</small>
        </div>
      </div>

      <div className={`solaria-stage solaria-stage-roof ${step >= 1 && step <= 3 ? "active" : ""}`}>
        <img src="/assets/roof-satellite.png" alt="Satellite view of the roof" />
        {step === 2 ? <div className="solaria-scan-line" /> : null}
        <img className={step === 3 ? "panels active" : "panels"} src="/assets/roof-panels.png" alt="Roof with planned solar modules" />
      </div>

      <div className={`solaria-stage solaria-stage-results ${step === 4 ? "active" : ""}`}>
        <div>
          <p><Sparkles size={14} /> Analysis complete - {solariaAddress}</p>
          <h3>Your solar system</h3>
          <div className="solaria-quality">
            <span>Lead quality</span>
            <strong>A - 92%</strong>
            <i />
          </div>
          <div className="solaria-result-grid">
            <SolariaStat icon={<Sun size={14} />} label="PV size" value="11.6 kWp" />
            <SolariaStat icon={<Zap size={14} />} label="Annual kWh" value="10,675" />
            <SolariaStat icon={<Sparkles size={14} />} label="Module" value="29" />
            <SolariaStat icon={<Euro size={14} />} label="Price" value="20,800 EUR" />
            <SolariaStat icon={<Euro size={14} />} label="Savings/year" value="2,380 EUR" />
            <SolariaStat icon={<Leaf size={14} />} label="Payback" value="10 years" />
          </div>
        </div>
      </div>

      <div className={`solaria-stage solaria-stage-call ${step === 5 ? "active" : ""}`}>
        <div className="solaria-phone-ring">
          <PhoneCall size={36} />
        </div>
        <div className="solaria-agent-bubble">
          <Bot size={30} />
          <span>AI agent - SolarPingu</span>
          <p>
            "This system could save around <strong>2,380 EUR</strong> per year.
            Charging your EV with your own solar power adds another <strong>1,534 EUR</strong>."
          </p>
        </div>
      </div>

      <div className="solaria-status-pill">
        {step === 0 ? <><Search size={14} /> Capturing address ...</> : null}
        {step === 1 ? <><MapPin size={14} /> Satellite image loaded</> : null}
        {step === 2 ? <><Sparkles size={14} /> AI is analyzing the roof ...</> : null}
        {step === 3 ? <><Sparkles size={14} /> 29 modules placed - 11.6 kWp</> : null}
        {step === 4 ? <><Zap size={14} /> Profitability calculated</> : null}
        {step === 5 ? <><PhoneCall size={14} /> AI agent is calling the lead ...</> : null}
      </div>

      <div className="solaria-progress-dots" aria-hidden="true">
        {solariaStepDurations.map((_, index) => (
          <span className={index === step ? "active" : ""} key={index} />
        ))}
      </div>
    </div>
  );
}

function SolariaStat({ icon, label, value }: { icon: React.ReactNode; label: string; value: string }) {
  return (
    <div className="solaria-stat">
      <small>{icon}{label}</small>
      <strong>{value}</strong>
    </div>
  );
}

function DemoLandingPage() {
  return (
    <main className="demo-page">
      <header className="demo-topbar">
        <strong>
          <img src="/assets/solar-pingu-logo.png" alt="" aria-hidden="true" />
          PinguSolarAI
        </strong>
        <nav>
          <a href="/lead-hub">Dashboard</a>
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
            <a className="secondary-action" href="/lead-hub#leads">Open lead hub</a>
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

      <section className="demo-cold-call" aria-label="Cold call demo workflow">
        <div className="demo-cold-call-copy">
          <p className="eyebrow">Cold Call Demo</p>
          <h2>Agent finds the lead, scans the roof, then closes the call.</h2>
          <p>
            A full outbound sales path: Finder discovers a promising business,
            Agent 2 checks the roof image and PV potential, then the Call Agent
            starts the cold call with the qualification context already loaded.
          </p>
        </div>
        <ColdCallDemoSurface />
      </section>
    </main>
  );
}

function ColdCallDemoSurface({ compact = false }: { compact?: boolean }) {
  const steps = [
    {
      id: "01",
      icon: Search,
      title: "Lead found",
      detail: "Aurora Foods GmbH - Bockenheimer Landstrasse 51",
      metric: "B2B score 91%",
    },
    {
      id: "02",
      icon: SunMedium,
      title: "Roof scanned",
      detail: "Satellite image loaded, 68 panels placed",
      metric: "27.2 kWp",
    },
    {
      id: "03",
      icon: PhoneCall,
      title: "Cold call",
      detail: "Agent opens with roof savings and asks for the decision maker",
      metric: "Live",
    },
    {
      id: "04",
      icon: CheckCircle2,
      title: "Close",
      detail: "Consultation booked, offer PDF queued",
      metric: "Won",
    },
  ];

  return (
    <div className={compact ? "cold-call-demo compact" : "cold-call-demo"}>
      <div className="cold-call-lead-visual">
        <img src="/assets/roof-satellite.png" alt="Satellite roof image for Aurora Foods GmbH" />
        <div className="cold-call-lead-card">
          <strong>Aurora Foods GmbH</strong>
          <span>Frankfurt - cold outbound target</span>
        </div>
      </div>

      <div className="cold-call-flow">
        {steps.map((step) => {
          const Icon = step.icon;
          return (
            <article key={step.id}>
              <span>{step.id}</span>
              <Icon size={17} />
              <div>
                <strong>{step.title}</strong>
                <p>{step.detail}</p>
              </div>
              <em>{step.metric}</em>
            </article>
          );
        })}
      </div>

      <div className="cold-call-phone">
        <div className="call-avatar"><PhoneCall size={21} /></div>
        <div>
          <strong>Cold call connected</strong>
          <p>"We found roughly 27 kWp on your roof. The system can pay back in about 8 years. Can I book a 15-minute planning call?"</p>
        </div>
        <b>Close: consultation booked</b>
      </div>
    </div>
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
            className="agent-backend-tab"
            onClick={() => window.location.assign("/voice")}
            title="to Agent backend"
            aria-label="to Agent backend"
          >
            <span>to Agent backend</span>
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
  const [failedImageUrls, setFailedImageUrls] = useState<Set<string>>(() => new Set());

  useEffect(() => {
    setFailedImageUrls(new Set());
  }, [lead?.leadId]);

  if (!lead) {
    return (
      <aside className="lead-detail-panel">
        <div className="lead-image-placeholder">No lead selected</div>
      </aside>
    );
  }

  const imageUrl = leadDisplayImageUrl(lead, failedImageUrls);
  const requestedManualTarget = lead.phone?.trim() || null;
  const missingColdPhone = callMode === "cold" && !lead.phone?.trim();
  return (
    <aside className="lead-detail-panel">
      <div className="lead-detail-image">
        {imageUrl ? (
          <img
            src={imageUrl}
            alt={`${lead.businessName} lead image`}
            onError={() => {
              setFailedImageUrls((current) => {
                const next = new Set(current);
                next.add(imageUrl);
                return next;
              });
            }}
          />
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
              <span>Target number: {callMode === "cold" ? (requestedManualTarget || "Lead phone missing") : agent1TestPhoneNumber}</span>
              <span>Mode: {callMode === "cold" ? "Cold-call Twilio account calls the saved lead number." : "Warm-list Twilio account calls the verified Agent 1 test number."}</span>
              {requestedManualTarget ? <span>Saved lead number: {requestedManualTarget}</span> : null}
            </div>
            <div className="manual-lead-actions">
              <button type="button" className="secondary-action" onClick={() => setShowCallPrep(false)}>
                Cancel
              </button>
              <button type="submit" className="primary-action" disabled={starting || missingColdPhone}>
                {starting ? "Starting..." : `Start ${callMode === "warm" ? "warm" : "cold"} call now`}
              </button>
            </div>
            {missingColdPhone ? (
              <p className="call-prep-warning">Cold calls need the lead phone number. Switch to Warm to call the verified Agent 1 test number.</p>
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

function speechmaticsMimeType() {
  const candidates = [
    "audio/webm;codecs=opus",
    "audio/webm",
    "audio/mp4",
  ];
  return candidates.find((candidate) => MediaRecorder.isTypeSupported(candidate)) || "";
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
  const mediaRecorderRef = useRef<MediaRecorder | null>(null);
  const voiceStreamRef = useRef<MediaStream | null>(null);
  const voiceStopTimeoutRef = useRef<number | null>(null);

  useEffect(() => {
    loadDashboard().then((dashboard) => setSummary(normalizeDashboard(dashboard))).catch((err: Error) => setError(err.message));
  }, []);

  useEffect(() => () => {
    if (voiceStopTimeoutRef.current !== null) {
      window.clearTimeout(voiceStopTimeoutRef.current);
    }
    if (mediaRecorderRef.current && mediaRecorderRef.current.state !== "inactive") {
      mediaRecorderRef.current.stop();
    }
    voiceStreamRef.current?.getTracks().forEach((track) => track.stop());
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
    setCallPipelineLeadIds((current) => new Set(current).add(lead.leadId));
    setError(null);
    activateAgent("ghosting");
    const modeLabel = callMode === "warm" ? "Warm Call" : "Cold Call";
    const targetLabel = callTargetLabel(lead, callMode);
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
    let qualificationRecord: Agent1WorkflowRecord | null = null;
    setManagerTasks(tasks);
    setVoiceMode("standby");
    setCompletedAgentIds([]);
    pushChat({
      role: "manager",
      text: `Standby picked up ${lead.businessName} and is processing the lead through the solar qualification pipeline.`,
      links: [{ label: "Open lead", href: `/?leadId=${lead.leadId}#leads` }]
    });

    for (const [index, task] of tasks.entries()) {
      if (!standbyEnabledRef.current) return;
      updateManagerTask(index, "running");
      activateAgent(task.agentId);
      setTranscript(task.detail);
      if (task.action === "standby_agent2") {
        qualificationRecord = await runLeadQualificationPipeline(lead.leadId);
        setSummary((current) => mergeQualifiedLeadRecord(current, qualificationRecord as Agent1WorkflowRecord));
        setTranscript(
          `Agent 2 completed solar analysis for ${lead.businessName}: ` +
          `${qualificationRecord.solar?.estimatedKwPeak?.toFixed?.(1) ?? lead.solar.estimatedKwPeak.toFixed(1)} kWp potential.`
        );
      } else if (task.action === "standby_follow_up") {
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
    setTranscript(`Standby ready. Lead ${lead.businessName} has been processed.`);
    setManagerTasks([]);
    pushChat({
      role: "manager",
      text: qualificationRecord
        ? `${lead.businessName} was processed automatically: Agent 2 ran the Solar API, roof data was enriched, and Agent 1 is ready for follow-up.`
        : agent1Response
          ? `${lead.businessName} was processed in standby. Agent 1 was started; test mode routes the call to ${agent1TestPhoneNumber}.`
          : `${lead.businessName} was processed in standby: ${lead.qualified ? "qualified" : "not qualified"}, ${lead.solar.estimatedKwPeak.toFixed(1)} kWp potential.`,
      links: [
        { label: "Open lead", href: `/lead-hub?leadId=${lead.leadId}#leads` },
        { label: "Dashboard", href: "/lead-hub#leads" }
      ]
    });
  }

  async function handleQualifyAllLeadsCommand(currentCommand: string) {
    setManagerTasks(buildQualifyAllLeadsTasks(summary.leads.length));
    setCompletedAgentIds([]);
    let workingSummary = summary;

    if (!workingSummary.leads.length) {
      updateManagerTask(0, "running");
      activateAgent("finder");
      const city = cleanExtractedCity(extractCity(currentCommand)) || defaultCity;
      setTranscript(`No dashboard leads yet. Finder is loading leads for ${city}.`);
      const response = await runWorkflowStream(city, (event) => {
        const agentId = agentIdForFinderTrace(event);
        activateAgent(agentId);
        setTranscript(formatFinderTrace(event));
        setManagerTasks((current) => markTraceTaskRunning(current, event, agentId));
      });
      workingSummary = normalizeDashboard(response.dashboard);
      setSummary(workingSummary);
      completeAgent("finder");
      updateManagerTask(0, "done");
    } else {
      updateManagerTask(0, "done");
    }

    const leadsToQualify = workingSummary.leads;
    if (!leadsToQualify.length) {
      pushChat({ role: "manager", text: "No leads found to qualify." });
      setTranscript("No leads found to qualify.");
      return;
    }

    updateManagerTask(1, "running");
    activateAgent("agent2");
    const records: Agent1WorkflowRecord[] = [];
    for (const [index, lead] of leadsToQualify.entries()) {
      setTranscript(`Qualifying ${index + 1}/${leadsToQualify.length}: ${lead.businessName}`);
      const record = await runLeadQualificationPipeline(lead.leadId);
      records.push(record);
      setSummary((current) => mergeQualifiedLeadRecord(current, record));
    }
    completeAgent("agent2");
    updateManagerTask(1, "done");

    updateManagerTask(2, "running");
    activateAgent("ghosting");
    const refreshed = normalizeDashboard(await loadDashboard());
    setSummary(refreshed);
    completeAgent("ghosting");
    updateManagerTask(2, "done");

    const firstLead = refreshed.leads[0] ?? leadsToQualify[0];
    const withImages = refreshed.leads.filter((lead) => lead.roofImageUrl).length;
    setTranscript(`Qualification complete. ${records.length} lead pipelines ran; ${withImages} leads now have roof images.`);
    pushChat({
      role: "manager",
      text: `Done. I started the API qualification pipeline for ${records.length} leads. ${withImages} leads now have roof images in the Lead Hub.`,
      links: [
        { label: firstLead ? "Open first lead" : "Open Lead Hub", href: firstLead ? `/lead-hub?leadId=${firstLead.leadId}#leads` : "/lead-hub#leads" },
        { label: "Lead Hub", href: "/lead-hub#leads" }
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
    setTranscript(`Task Manager is interpreting: "${currentCommand}"`);
    setError(null);
    pushChat({ role: "user", text: currentCommand });
    try {
      if (isQualifyAllLeadsCommand(currentCommand)) {
        await handleQualifyAllLeadsCommand(currentCommand);
        setVoiceMode(standbyEnabled ? "standby" : "idle");
        setActiveAgentIds([]);
        setCompletedAgentIds([]);
        setSelectedAgent("orchestrator");
        setManagerTasks([]);
        return;
      }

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
        const leadLink = firstLead ? `/lead-hub?leadId=${firstLead.leadId}#leads` : "/lead-hub#leads";
        const noun = response.finder.discoveredCount === 1 ? "Lead" : "Leads";
        pushChat({
          role: "manager",
          text: `In ${city}, I found ${response.finder.discoveredCount} ${noun}. ${response.finder.qualifiedCount} are qualified.`,
          links: [
            { label: firstLead ? "Open first lead" : "Open leads", href: leadLink },
            { label: "Dashboard", href: "/lead-hub#leads" }
          ]
        });
        setTranscript(`Answer ready: ${response.finder.discoveredCount} leads in ${city}.`);
      } else {
        const firstLead = response.finder.leads?.[0];
        pushChat({
          role: "manager",
          text: `Workflow complete: ${response.finder.discoveredCount} leads found, ${response.finder.qualifiedCount} qualified, and ${response.finder.sentToAgent1Count} prepared for Agent 1.`,
          links: [
            { label: firstLead ? "Open discovered lead" : "Leads in dashboard", href: firstLead ? `/lead-hub?leadId=${firstLead.leadId}#leads` : "/lead-hub#leads" },
            { label: "Open dashboard", href: "/lead-hub" }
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
      setError(err instanceof Error ? err.message : "Workflow failed");
      pushChat({
        role: "manager",
        text: err instanceof Error ? `Error: ${err.message}` : "Error: workflow failed."
      });
      setTranscript("Task Manager could not complete the workflow.");
    }
  }

  function stopSpeechmaticsRecording() {
    if (voiceStopTimeoutRef.current !== null) {
      window.clearTimeout(voiceStopTimeoutRef.current);
      voiceStopTimeoutRef.current = null;
    }
    const recorder = mediaRecorderRef.current;
    if (recorder && recorder.state !== "inactive") {
      recorder.stop();
    }
  }

  async function handleVoiceStart() {
    if (voiceMode === "listening" && mediaRecorderRef.current) {
      stopSpeechmaticsRecording();
      return;
    }
    if (voiceMode === "transcribing" || voiceMode === "orchestrating") {
      return;
    }

    if (navigator.mediaDevices?.getUserMedia && typeof MediaRecorder !== "undefined") {
      try {
        const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
        const mimeType = speechmaticsMimeType();
        const chunks: BlobPart[] = [];
        const recorder = new MediaRecorder(stream, mimeType ? { mimeType } : undefined);
        mediaRecorderRef.current = recorder;
        voiceStreamRef.current = stream;

        recorder.ondataavailable = (event) => {
          if (event.data.size > 0) chunks.push(event.data);
        };
        recorder.onerror = () => {
          setVoiceMode("error");
          setTranscript("Speechmatics recording failed. Check microphone permission.");
        };
        recorder.onstop = async () => {
          if (voiceStopTimeoutRef.current !== null) {
            window.clearTimeout(voiceStopTimeoutRef.current);
            voiceStopTimeoutRef.current = null;
          }
          mediaRecorderRef.current = null;
          stream.getTracks().forEach((track) => track.stop());
          voiceStreamRef.current = null;

          if (!chunks.length) {
            setVoiceMode("error");
            setTranscript("No audio was captured.");
            return;
          }

          setVoiceMode("transcribing");
          setTranscript("Speechmatics is transcribing...");
          try {
            const audio = new Blob(chunks, { type: mimeType || "audio/webm" });
            const response = await transcribeSpeechmaticsVoice(audio, "en");
            const spokenText = response.transcript.trim();
            setTranscript(spokenText || "No speech text recognized.");
            if (!spokenText) {
              setVoiceMode("idle");
              return;
            }
            setCommand(spokenText);
            await handleRunCommand(spokenText);
          } catch (err) {
            setVoiceMode("error");
            const message = err instanceof Error ? err.message : "Speechmatics transcription failed";
            setError(message);
            setTranscript(`Speechmatics error: ${message}`);
          }
        };

        setError(null);
        setVoiceMode("listening");
        setTranscript("Listening with Speechmatics... speak now, or tap again to stop.");
        recorder.start();
        voiceStopTimeoutRef.current = window.setTimeout(() => stopSpeechmaticsRecording(), 7000);
        return;
      } catch (err) {
        setError(err instanceof Error ? err.message : "Microphone access failed");
        setTranscript("Speechmatics microphone capture could not start.");
      }
    }

    const SpeechRecognition =
      (window as any).SpeechRecognition || (window as any).webkitSpeechRecognition;
    if (!SpeechRecognition) {
      setVoiceMode("error");
      setError("Speech input is not supported in this browser or microphone access is blocked.");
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
                placeholder="Command to Task Manager..."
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

function leadDisplayImageUrl(lead: FinderLead, failedUrls: Set<string>): string | null {
  const candidates = [
    isWrongRoofFallback(lead) ? null : lead.roofImageUrl,
    lead.googlePlacePhotoUrl,
  ].filter((value): value is string => Boolean(value));
  return candidates.find((url) => !failedUrls.has(url)) ?? null;
}

function isWrongRoofFallback(lead: FinderLead): boolean {
  const warning = (lead.vision.warning || "").toLowerCase();
  return warning.includes("roadmap fallback image");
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

function mergeQualifiedLeadRecord(
  summary: DashboardSummary,
  record: Agent1WorkflowRecord,
): DashboardSummary {
  const recordLead = record.lead ?? {};
  const solar = record.solar ?? {};
  const leads = summary.leads.map((lead) => {
    if (lead.leadId !== record.leadId) return lead;
    const nextSolar = {
      ...lead.solar,
      estimatedKwPeak: numberOrExisting(solar.estimatedKwPeak, lead.solar.estimatedKwPeak),
      yearlyEnergyKwh: numberOrExisting(solar.yearlyEnergyKwh, lead.solar.yearlyEnergyKwh),
      panelCount: numberOrExisting(solar.panelCount, lead.solar.panelCount),
      profitabilityScore: numberOrExisting(solar.profitabilityScore, lead.solar.profitabilityScore),
      decision: solar.decision ?? lead.solar.decision,
    };
    return {
      ...lead,
      ...recordLead,
      leadId: lead.leadId,
      roofImageUrl: recordLead.roofImageUrl ?? solar.roofImageUrl ?? lead.roofImageUrl,
      solar: nextSolar,
      qualified: true,
      qualificationReason: solar.reasoning ?? record.agent1Qualification?.summary ?? lead.qualificationReason,
      sentToAgent1: true,
      agent1Status: "SCHEDULED" as const,
      agent1Warning: null,
    };
  });
  return {
    ...summary,
    leads,
    kpis: recomputeLeadKpis(summary.kpis, leads),
  };
}

function numberOrExisting(value: unknown, existing: number) {
  return typeof value === "number" && Number.isFinite(value) ? value : existing;
}

function recomputeLeadKpis(
  kpis: DashboardSummary["kpis"],
  leads: FinderLead[],
): DashboardSummary["kpis"] {
  const discovered = leads.length;
  const qualified = leads.filter((lead) => lead.qualified).length;
  const scheduled = leads.filter((lead) => lead.sentToAgent1 || lead.agent1Status === "SENT" || lead.agent1Status === "SCHEDULED").length;
  const qualificationRate = discovered ? `${Math.round((qualified / discovered) * 100)}%` : "0%";
  const closingRate = discovered ? `${Math.round((scheduled / discovered) * 100)}%` : "0%";
  return kpis.map((kpi) => {
    if (kpi.label === "Discovered Leads") return { ...kpi, value: String(discovered) };
    if (kpi.label === "Qualified") return { ...kpi, value: String(qualified), detail: qualificationRate };
    if (kpi.label === "Scheduled Calls") return { ...kpi, value: String(scheduled) };
    if (kpi.label === "Closing Rate" && kpi.detail !== "Answered Calls / Leads") return { ...kpi, value: closingRate };
    return kpi;
  });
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
      role: "Interprets voice/text commands and chooses the route.",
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
      role: "Finds B2B leads via Google Places.",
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
        "Geocoding service connected",
        "Solar service calculates potential",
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
      title: "Understand command",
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
        : "Call pipeline remains ready.",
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
      title: "Run solar analysis",
      detail: `Agent 2 evaluates ${lead.businessName} with the Solar API, roof imagery, yield, and profitability.`,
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
      detail: `Call Agent starts the ${modeLabel} with lead context and the voice note.`,
      agentId: "ghosting",
      action: "voice_custom_call",
      status: "queued",
    },
  ];
}

function buildQualifyAllLeadsTasks(currentLeadCount: number): ManagerTask[] {
  return [
    {
      title: currentLeadCount ? "Use dashboard leads" : "Find leads first",
      detail: currentLeadCount
        ? `${currentLeadCount} existing leads are selected for qualification.`
        : "No dashboard leads yet, so Finder loads leads before qualification.",
      agentId: currentLeadCount ? "orchestrator" : "finder",
      action: currentLeadCount ? "select_all_leads" : "finder",
      status: "queued",
    },
    {
      title: "Run API qualification",
      detail: "Agent 2 / Agent 1 offer workflow evaluates every lead and fetches roof images.",
      agentId: "agent2",
      action: "qualify_all_leads",
      status: "queued",
    },
    {
      title: "Refresh Lead Hub",
      detail: "Lead Hub is refreshed so roof images and updated solar scores are visible.",
      agentId: "ghosting",
      action: "refresh_leads",
      status: "queued",
    },
  ];
}

function normalizeManagerTasks(tasks: ManagerTaskPlanItem[]): ManagerTask[] {
  const normalized = tasks.map((task) => ({
    title: englishStageText(task.title || "Manager Task"),
    detail: englishStageText(task.detail || "Task is being processed."),
    agentId: normalizeSwarmAgentId(task.agentId),
    action: task.action || task.agentId,
    status: "queued" as const,
  }));
  return normalized.length
    ? normalized
    : buildManagerTasks(fallbackSummary, "idle", "Manager is waiting for a command.");
}

function isQualifyAllLeadsCommand(command: string) {
  const normalized = normalizeForVoiceMatch(command);
  const mentionsLead = normalized.includes("lead");
  const wantsQualification = [
    "qualify",
    "qualified",
    "qualification",
    "qualifiz",
    "qualifiziere",
    "qualifizieren",
    "bewerte",
    "bewerten",
  ].some((token) => normalized.includes(token));
  const allLeads = [
    "the leads",
    "all leads",
    "alle leads",
    "jeden lead",
    "saemtliche leads",
    "samtliche leads",
  ].some((token) => normalized.includes(token));
  return mentionsLead && wantsQualification && allLeads;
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

function callTargetLabel(lead: FinderLead, callMode: CallMode = "cold") {
  if (callMode === "warm") return agent1TestPhoneNumber;
  return lead.phone?.trim() || "Lead phone missing";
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
  const context = parts.map(englishStageText).join(" - ");
  return event.detail ? `${context}: ${englishStageText(event.detail)}` : context;
}

function englishStageText(value: string): string {
  return value
    .replace(/Command verstehen/gi, "Understand command")
    .replace(/Finder Agent aufrufen/gi, "Call Finder Agent")
    .replace(/Solar Experten Agent aufrufen/gi, "Call Solar Expert Agent")
    .replace(/Qualification pruefen/gi, "Check qualification")
    .replace(/Call Agent starten/gi, "Start Call Agent")
    .replace(/Ersten Lead auswaehlen/gi, "Select first lead")
    .replace(/Twilio Testcall starten/gi, "Start Twilio test call")
    .replace(/Task Manager interpretiert/gi, "Task Manager is interpreting")
    .replace(/Antwort bereit/gi, "Answer ready")
    .replace(/Fehler: Workflow fehlgeschlagen\.?/gi, "Error: workflow failed.")
    .replace(/Workflow fehlgeschlagen/gi, "Workflow failed")
    .replace(/Manager liest Intent, Stadt und Ziel-Agenten aus:/gi, "Manager reads intent, city, and target agents:")
    .replace(/Task Manager nimmt den ersten vorhandenen Dashboard-Lead als Kontext\./gi, "Task Manager uses the first available dashboard lead as context.")
    .replace(/Finder sucht und zaehlt passende Solar-Leads in/gi, "Finder searches and counts matching solar leads in")
    .replace(/Agent 2 bewertet Dachbild, kWp, Profitabilitaet und Entscheidung\./gi, "Agent 2 evaluates roof image, kWp, profitability, and decision.")
    .replace(/Qualification prueft Lead-Daten, Verkaufsreife und Prioritaet\./gi, "Qualification checks lead data, sales readiness, and priority.")
    .replace(/Call Agent startet die Call-, Video- und E-Mail-Pipeline fuer Agent 1\./gi, "Call Agent starts the call, video, and email pipeline for Agent 1.")
    .replace(/Call Agent startet den Call mit Lead-Kontext; angerufen wird nur die Default-Testnummer\./gi, "Call Agent starts the call with lead context; only the default test number is dialed.")
    .replace(/Call Agent startet den (Warm Call|Cold Call) mit Lead-Kontext und Voice-Notiz\./gi, "Call Agent starts the $1 with lead context and the voice note.")
    .replace(/Call Pipeline bleibt bereit\./gi, "Call pipeline remains ready.")
    .replace(/Task wird abgearbeitet\./gi, "Task is being processed.");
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

const rootElement = document.getElementById("root")!;
const rootWindow = window as Window & typeof globalThis & {
  __pinguSolarRoot?: ReturnType<typeof createRoot>;
};
const root = rootWindow.__pinguSolarRoot ?? createRoot(rootElement);
rootWindow.__pinguSolarRoot = root;

root.render(
  <React.StrictMode>
    <App />
  </React.StrictMode>
);
