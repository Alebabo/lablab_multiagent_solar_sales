import type {
  AgentId,
  AgentRunResponse,
  CallRecordingResponse,
  CallTranscriptResponse,
  DashboardSummary,
  FinderLead,
  FinderTraceEvent,
  ManagerCommandPlan,
  CallMode,
  ManualCallDetails,
  TwilioOutboundCallResponse,
  WorkflowResponse
} from "./types";

const jsonHeaders = { "Content-Type": "application/json" };

export async function loadDashboard(): Promise<DashboardSummary> {
  return request<DashboardSummary>("/dashboard/summary");
}

export async function runWorkflow(city: string): Promise<WorkflowResponse> {
  return request<WorkflowResponse>("/orchestrator/workflow", {
    method: "POST",
    headers: jsonHeaders,
    body: JSON.stringify({ city })
  });
}

export function runWorkflowStream(
  city: string,
  onTrace: (event: FinderTraceEvent) => void,
): Promise<WorkflowResponse> {
  return new Promise((resolve, reject) => {
    const source = new EventSource(`/orchestrator/workflow/stream?city=${encodeURIComponent(city)}`);

    source.addEventListener("trace", (message) => {
      try {
        const payload = JSON.parse(message.data) as { event?: FinderTraceEvent };
        if (payload.event) onTrace(payload.event);
      } catch {
        // Ignore malformed progress events; final response still decides success.
      }
    });

    source.addEventListener("final", (message) => {
      try {
        const payload = JSON.parse(message.data) as { response?: WorkflowResponse };
        if (!payload.response) {
          reject(new Error("Workflow stream ended without response"));
          return;
        }
        resolve(payload.response);
      } catch {
        reject(new Error("Workflow stream returned invalid JSON"));
      } finally {
        source.close();
      }
    });

    source.addEventListener("fail", (message) => {
      try {
        const payload = JSON.parse(message.data) as { message?: string };
        reject(new Error(payload.message || "Workflow stream failed"));
      } catch {
        reject(new Error("Workflow stream failed"));
      } finally {
        source.close();
      }
    });

    source.onerror = () => {
      source.close();
      reject(new Error("Workflow stream connection failed"));
    };
  });
}

export async function planManagerCommand(command: string): Promise<ManagerCommandPlan> {
  return request<ManagerCommandPlan>("/manager/plan", {
    method: "POST",
    headers: jsonHeaders,
    body: JSON.stringify({ command })
  });
}

export async function transcribeSpeechmaticsVoice(
  audio: Blob,
  language = "en",
): Promise<SpeechmaticsTranscriptionResponse> {
  const params = new URLSearchParams({
    lang: language,
    filename: `voice-command.${audio.type.includes("mp4") ? "mp4" : "webm"}`
  });
  return request<SpeechmaticsTranscriptionResponse>(`/api/speechmatics/transcribe?${params.toString()}`, {
    method: "POST",
    headers: audio.type ? { "Content-Type": audio.type } : undefined,
    body: audio
  });
}

export async function runAgent(
  agentId: AgentId,
  city: string,
  address: string
): Promise<AgentRunResponse> {
  return request<AgentRunResponse>(`/agents/${agentId}/run`, {
    method: "POST",
    headers: jsonHeaders,
    body: JSON.stringify({
      city,
      address,
      lead: {
        full_name: "Anna Becker",
        mail: "anna@example.com",
        telefon: "+49 69 123456",
        adresse: address,
        interesse: "PV mit Speicher",
        leadId: "DASHBOARD-AGENT1"
      }
    })
  });
}

export async function runLeadAgent1(lead: FinderLead): Promise<AgentRunResponse> {
  return request<AgentRunResponse>("/agents/agent1/run", {
    method: "POST",
    headers: jsonHeaders,
    body: JSON.stringify({
      city: cityFromAddress(lead.address),
      address: lead.address,
      lead: {
        leadId: lead.leadId,
        businessName: lead.businessName,
        phone: lead.phone,
        address: lead.address,
        channel: "call_video_email",
        note: `${lead.category}; ${lead.solar.estimatedKwPeak.toFixed(1)} kWp; ${lead.qualificationReason}`
      }
    })
  });
}

export async function runLeadQualificationPipeline(leadId: string): Promise<Agent1WorkflowRecord> {
  return request<Agent1WorkflowRecord>(`/api/workflows/${encodeURIComponent(leadId)}/run`, {
    method: "POST",
    headers: jsonHeaders,
    body: JSON.stringify({ startCall: false })
  });
}

export async function runTwilioDefaultCall(
  lead?: FinderLead,
  callMode: CallMode = "cold",
  details?: ManualCallDetails,
): Promise<TwilioOutboundCallResponse> {
  const normalizedLeadPhone = lead && callMode === "cold" ? normalizePhoneForTwilio(lead.phone) : undefined;
  return request<TwilioOutboundCallResponse>("/twilio/outbound/default-call", {
    method: "POST",
    headers: jsonHeaders,
    body: JSON.stringify(lead ? {
      callMode,
      leadId: lead.leadId,
      businessName: lead.businessName,
      source: lead.source,
      isManualLead: lead.source === "MOCK",
      website: "solarpingu.com",
      address: lead.address,
      requestedToNumber: normalizedLeadPhone,
      toNumber: normalizedLeadPhone,
      contactName: details?.contactName,
      contactEmail: details?.contactEmail,
      callGoal: details?.callGoal,
      callNotes: details?.callNotes,
      preferredLanguage: details?.preferredLanguage === "unknown" ? undefined : details?.preferredLanguage,
    } : { callMode }),
  });
}

export type Agent1WorkflowRecord = {
  leadId: string;
  status?: string;
  lead?: Partial<FinderLead> | null;
  solar?: {
    roofImageUrl?: string | null;
    estimatedKwPeak?: number;
    yearlyEnergyKwh?: number;
    panelCount?: number;
    profitabilityScore?: number;
    decision?: FinderLead["solar"]["decision"];
    reasoning?: string;
  } | null;
  offer?: Record<string, unknown> | null;
  offerPdfUrl?: string | null;
  offerPdfLocalUrl?: string | null;
  agent1Qualification?: {
    status?: string;
    summary?: string;
    nextAction?: string;
  } | null;
};

export type SpeechmaticsTranscriptionResponse = {
  ok: boolean;
  transcript: string;
  language: string;
};

function normalizePhoneForTwilio(phone?: string | null): string | undefined {
  const compact = (phone || "").replace(/[\s()./-]/g, "");
  if (!compact) return undefined;
  if (compact.startsWith("+")) return compact;
  if (compact.startsWith("00")) return `+${compact.slice(2)}`;
  if (compact.startsWith("0")) return `+49${compact.slice(1)}`;
  return `+${compact}`;
}

export async function loadCallTranscripts(leadId?: string | null): Promise<CallTranscriptResponse> {
  const query = leadId ? `?leadId=${encodeURIComponent(leadId)}` : "";
  return request<CallTranscriptResponse>(`/call-agent/transcripts${query}`);
}

export async function loadCallRecordings(leadId?: string | null): Promise<CallRecordingResponse> {
  const query = leadId ? `?leadId=${encodeURIComponent(leadId)}` : "";
  return request<CallRecordingResponse>(`/call-agent/recordings${query}`);
}

function cityFromAddress(address: string): string {
  const parts = address.split(",").map((part) => part.trim()).filter(Boolean);
  return parts[parts.length - 2] || parts[parts.length - 1] || "Frankfurt am Main";
}

async function request<T>(url: string, init?: RequestInit): Promise<T> {
  const response = await fetch(url, init);
  const contentType = response.headers.get("content-type") || "";
  if (!contentType.includes("application/json")) {
    throw new Error(`Backend returned ${contentType || "no content type"} for ${url}`);
  }
  const payload = await response.json().catch(() => ({}));
  if (!response.ok) {
    const detail = typeof payload.detail === "string" ? payload.detail : JSON.stringify(payload.detail ?? payload);
    throw new Error(detail || `Request failed with HTTP ${response.status}`);
  }
  return payload as T;
}
