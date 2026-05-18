export type AgentStatus = "READY" | "RUNNING" | "DONE" | "WARNING" | "ERROR";

export type AgentId = "orchestrator" | "agent1" | "agent2" | "agent1_1" | "finder";
export type SwarmAgentId = AgentId | "qualification" | "ghosting" | "telegram";

export type DashboardKpi = {
  label: string;
  value: string;
  detail: string;
};

export type AgentInfo = {
  id: AgentId;
  name: string;
  role: string;
  connection: string;
  status: AgentStatus;
  lastRunId?: string | null;
  lastMessage?: string | null;
};

export type AgentRunRecord = {
  runId: string;
  agentId: AgentId;
  status: AgentStatus;
  message: string;
  result: Record<string, unknown>;
};

export type LeadType = "B2B" | "B2C";
export type CallMode = "cold" | "warm";
export type PreferredLanguage = "unknown" | "en" | "de";

export type ManualCallDetails = {
  callMode: CallMode;
  preferredLanguage?: PreferredLanguage;
  contactName?: string;
  contactEmail?: string;
  callGoal?: string;
  callNotes?: string;
};

export type FinderLead = {
  leadId: string;
  source: "GOOGLE_PLACES" | "MOCK";
  leadType: LeadType;
  preferredLanguage?: PreferredLanguage;
  businessName: string;
  category: string;
  address: string;
  phone?: string | null;
  website?: string | null;
  googleMapsUrl?: string | null;
  googlePlacePhotoUrl?: string | null;
  rating?: number | null;
  roofImageUrl?: string | null;
  solar: {
    estimatedKwPeak: number;
    yearlyEnergyKwh: number;
    panelCount: number;
    profitabilityScore: number;
    decision: "PURSUE" | "NURTURE" | "REJECT";
  };
  vision: {
    visualSolarPotentialScore: number;
    roofType: string;
    blockers: string[];
    confidence: number;
    warning?: string | null;
  };
  qualified: boolean;
  qualificationReason: string;
  sentToAgent1: boolean;
  agent1Status: "SENT" | "SCHEDULED" | "SKIPPED" | "FAILED";
  agent1Warning?: string | null;
};

export type FinderTraceEvent = {
  step: string;
  tool: string;
  status: string;
  thought: string;
  address?: string | null;
  businessName?: string | null;
  detail?: string | null;
};

export type DashboardSummary = {
  kpis: DashboardKpi[];
  agents: AgentInfo[];
  recentRuns: AgentRunRecord[];
  leads: FinderLead[];
  warnings: string[];
};

export type AgentRunResponse = {
  run: AgentRunRecord;
  dashboard: DashboardSummary;
};

export type TwilioOutboundCallResponse = {
  ok: boolean;
  callSid: string;
  status: string;
  to: string;
  from: string;
  callMode?: CallMode;
  preferredLanguage?: PreferredLanguage;
  toNumberMode?: "default_test_number" | "real_manual_number" | string;
  twilioAccountMode?: "cold" | "warm" | string;
  realManualCallsEnabled?: boolean;
};

export type CallTranscriptItem = {
  callSid: string;
  leadId?: string | null;
  businessName?: string | null;
  preferredLanguage?: PreferredLanguage;
  source: "speechmatics" | "twilio_gather" | string;
  speaker?: "agent" | "lead" | string;
  transcript: string;
  confidence?: string | null;
  status?: string | null;
  isPartial?: boolean;
  createdAt: string;
};

export type CallTranscriptResponse = {
  items: CallTranscriptItem[];
};

export type CallRecordingItem = {
  callSid: string;
  recordingSid: string;
  recordingStatus: string;
  recordingDuration?: string | null;
  businessName?: string | null;
  leadId?: string | null;
  preferredLanguage?: PreferredLanguage;
  createdAt: string;
  emailStatus?: string | null;
  audioUrl?: string | null;
};

export type CallRecordingResponse = {
  items: CallRecordingItem[];
};

export type WorkflowResponse = {
  run: AgentRunRecord;
  dashboard: DashboardSummary;
  finder: {
    runId: string;
    city: string;
    discoveredCount: number;
    qualifiedCount: number;
    sentToAgent1Count: number;
    trace?: FinderTraceEvent[];
    leads?: FinderLead[];
  };
};

export type ManagerTaskPlanItem = {
  title: string;
  detail: string;
  agentId: SwarmAgentId;
  action: string;
};

export type ManagerCommandPlan = {
  command: string;
  city: string;
  intent: string;
  answerMode: "direct" | "workflow" | string;
  tasks: ManagerTaskPlanItem[];
};
