import type { SelfCard, UserProfile } from "./types";
import { recruiterAudio, RECRUITER_API } from "./recruiter";

const CONVERSATION_AUDIO_TIMEOUT_MS = 35_000;
// Keep public chat requests within the gateway's history and JSON body limits.
const PUBLIC_CHAT_HISTORY_MESSAGES = 10;
const PUBLIC_CHAT_HISTORY_MESSAGE_CHARS = 2800;
const PUBLIC_CHAT_REQUEST_BYTES = 32_000;

const API_BASE =
  (process.env.NEXT_PUBLIC_API_BASE_URL?.trim() || "/api").replace(/\/+$/, "");

function apiBase(): string {
  return typeof window !== "undefined" && window.location.hash !== "#private" ? RECRUITER_API : API_BASE;
}

type Dict = Record<string, unknown>;

function asObject(value: unknown): Dict {
  return value && typeof value === "object" ? (value as Dict) : {};
}

function getStr(source: Dict, camel: string, snake?: string): string {
  const value = source[camel] ?? (snake ? source[snake] : undefined);
  return typeof value === "string" ? value : "";
}

function getNum(source: Dict, camel: string, snake?: string): number {
  const value = source[camel] ?? (snake ? source[snake] : undefined);
  return typeof value === "number" ? value : 0;
}

function getArr(source: Dict, camel: string, snake?: string): unknown[] {
  const value = source[camel] ?? (snake ? source[snake] : undefined);
  return Array.isArray(value) ? value : [];
}

function normalizeAssetUrl(url: string | null | undefined): string | null {
  if (!url) {
    return null;
  }

  const trimmed = url.trim();
  if (!trimmed) {
    return null;
  }

  if (/^https?:\/\//i.test(trimmed)) {
    return trimmed;
  }

  if (trimmed.startsWith("/")) {
    return `${API_BASE}${trimmed}`;
  }

  return `${API_BASE}/${trimmed}`;
}

async function blobToBase64(blob: Blob): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();

    reader.onerror = () => {
      reject(new Error("Failed to read audio blob."));
    };

    reader.onload = () => {
      if (typeof reader.result !== "string") {
        reject(new Error("Unexpected FileReader result for audio blob."));
        return;
      }

      const result = reader.result;
      const payload = result.includes(",") ? result.split(",", 2)[1] : result;
      resolve(payload);
    };

    reader.readAsDataURL(blob);
  });
}

export interface InterviewBudget {
  regularReplies: number;
  replies: number;
}

function readInterviewBudget(response: Response): InterviewBudget | null {
  const header = response.headers.get("x-interview-budget");
  if (!header) return null;
  try {
    const budget = JSON.parse(header) as InterviewBudget;
    if ([budget.regularReplies, budget.replies]
      .every((value) => Number.isInteger(value) && value >= 0)) return budget;
  } catch {
    return null;
  }
  return null;
}

export class ApiError extends Error {
  readonly status: number;
  readonly limit: string | null;
  readonly budget: InterviewBudget | null;
  readonly requestId: string | null;

  constructor(message: string, response: Response) {
    super(message);
    this.status = response.status;
    this.limit = response.headers.get("x-demo-limit");
    this.budget = readInterviewBudget(response);
    this.requestId = response.headers.get("x-request-id");
  }
}

async function apiFetch<T>(
  path: string, init?: RequestInit, base = apiBase(), observe?: (response: Response) => void,
): Promise<T> {
  const response = await fetch(`${base}${path}`, {
    ...init,
    headers: {
      "Content-Type": "application/json",
      ...(init?.headers || {}),
    },
  });

  observe?.(response);
  const text = (await response.text()).trim();
  const contentType = response.headers.get("content-type")?.toLowerCase();
  if (text.startsWith("<") || contentType?.startsWith("text/html")) {
    if (response.status === 403) {
      throw new ApiError("Starting or using a session requires private demo access.", response);
    }
    throw new ApiError(`The demo API returned a web page (HTTP ${response.status}).`, response);
  }

  let data: unknown = {};
  if (text) {
    try {
      data = JSON.parse(text);
    } catch {
      if (response.ok) {
        throw new Error("The demo API returned an invalid response.");
      }
    }
  }

  if (!response.ok) {
    const detail = asObject(data).detail;
    throw new ApiError(
      typeof detail === "string" && detail.trim() ? detail : `Request failed: ${response.status}`,
      response,
    );
  }

  return data as T;
}

export function getRecruiterSession(inviteOnly = false): Promise<{ sessionId: string }> {
  return apiFetch(inviteOnly ? "/access?invite=1" : "/access", undefined, RECRUITER_API);
}

export function openPublicDemo(): Promise<{ sessionId: string }> {
  return apiFetch("/access", { method: "POST", body: JSON.stringify({ newSession: true }) }, RECRUITER_API);
}

export function redeemRecruiterInvite(code: string): Promise<{ sessionId: string }> {
  return apiFetch("/access", {
    method: "POST",
    body: JSON.stringify({ code }),
  }, RECRUITER_API);
}

function normalizeVisualStyle(raw: unknown): SelfCard["visualStyle"] {
  const obj = asObject(raw);
  return {
    primaryColor: getStr(obj, "primaryColor", "primary_color") || "#3F4C6B",
    accentColor: getStr(obj, "accentColor", "accent_color") || "#C8D0E0",
    mood: getStr(obj, "mood") || "calm",
    glowIntensity: getNum(obj, "glowIntensity", "glow_intensity") || 0.35,
  };
}

export function normalizeSelfCard(raw: unknown): SelfCard {
  const obj = asObject(raw);
  const avatarUrlRaw =
    (obj.avatarUrl as string | null | undefined) ??
    (obj.avatar_url as string | null | undefined) ??
    null;

  return {
    id: getStr(obj, "id"),
    type: (getStr(obj, "type") as SelfCard["type"]) || "future",
    name: getStr(obj, "name"),
    optimizationGoal: getStr(obj, "optimizationGoal", "optimization_goal"),
    toneOfVoice: getStr(obj, "toneOfVoice", "tone_of_voice"),
    worldview: getStr(obj, "worldview"),
    coreBelief: getStr(obj, "coreBelief", "core_belief"),
    tradeOff: getStr(obj, "tradeOff", "trade_off"),
    keyMoments: getArr(obj, "keyMoments", "key_moments") as string[],
    avatarPrompt: getStr(obj, "avatarPrompt", "avatar_prompt"),
    avatarUrl: normalizeAssetUrl(avatarUrlRaw),
    visualStyle: normalizeVisualStyle(obj.visualStyle ?? obj.visual_style),
    voiceId: getStr(obj, "voiceId", "voice_id"),
    branchDecision: getStr(obj, "branchDecision", "branch_decision") || undefined,
    parentSelfId: (obj.parentSelfId as string | null | undefined) ?? (obj.parent_self_id as string | null | undefined) ?? null,
    depthLevel: getNum(obj, "depthLevel", "depth_level") || 0,
    childrenIds: (getArr(obj, "childrenIds", "children_ids") as string[]) || [],
  };
}

export function normalizeUserProfile(raw: unknown): UserProfile {
  const obj = asObject(raw);
  return {
    id: getStr(obj, "id"),
    coreValues: getArr(obj, "coreValues", "core_values") as string[],
    fears: getArr(obj, "fears") as string[],
    hiddenTensions: getArr(obj, "hiddenTensions", "hidden_tensions") as string[],
    decisionStyle: getStr(obj, "decisionStyle", "decision_style"),
    selfNarrative: getStr(obj, "selfNarrative", "self_narrative"),
    currentDilemma: getStr(obj, "currentDilemma", "current_dilemma"),
  };
}

interface InterviewProgress {
  sessionId: string;
  profileCompleteness: number;
  extractedFields: Record<string, boolean>;
  isReadyForGeneration: boolean;
  budget: InterviewBudget | null;
}

export interface InterviewStartResponse extends InterviewProgress {
  agentMessage: string;
}

export type InterviewReplyResponse = InterviewStartResponse;

export interface InterviewTranscribeResponse {
  sessionId: string;
  transcriptText: string;
  budget: InterviewBudget | null;
}

export interface ConversationTranscribeResponse {
  sessionId: string;
  selfId: string;
  transcriptText: string;
}

export interface InterviewStatusResponse extends InterviewProgress {
  currentDilemma: string | null;
  messages: Array<{ id: string; role: "user" | "assistant"; content: string }>;
}

export interface InterviewCompleteResponse {
  sessionId: string;
  userProfile: UserProfile;
  currentSelf: SelfCard;
  readyForFutureGeneration: boolean;
  message: string;
}

export interface StartExplorationResponse {
  sessionId: string;
  futureSelves: SelfCard[];
  message: string;
}

export interface PipelineStatusResponse {
  sessionId: string;
  phase: string;
  status: string | null;
  availableActions: string[];
  userProfile: UserProfile | null;
  currentSelf: SelfCard | null;
  futureSelves: SelfCard[];
  futureSelvesCount: number;
  explorationDepth: number;
  conversationBranches: Array<{ self_id: string; name: string; depth: number }>;
  conversationHistories: Record<string, ConversationHistoryMessage[]>;
}

export type ConversationHistoryMessage = {
  role: "user" | "assistant";
  content: string;
};

export interface ConversationReplyResponse {
  sessionId: string;
  selfId: string;
  branchName: string;
  reply: string;
  history: ConversationHistoryMessage[];
}

export interface BranchConversationResponse {
  sessionId: string;
  parentSelfId: string;
  parentSelfName: string;
  childSelves: SelfCard[];
  message: string;
}

async function interviewFetch(
  path: string, init?: RequestInit, timeoutMs = 25_000,
): Promise<{ raw: Dict; budget: InterviewBudget | null }> {
  let budget: InterviewBudget | null = null;
  const raw = await apiFetch<Dict>(
    path, { ...init, signal: AbortSignal.timeout(timeoutMs) }, apiBase(),
    (response) => { budget = readInterviewBudget(response); },
  );
  return { raw, budget };
}

function normalizeInterviewProgress(raw: Dict, sessionId: string, budget: InterviewBudget | null): InterviewProgress {
  return {
    sessionId: getStr(raw, "sessionId", "session_id") || sessionId,
    profileCompleteness: getNum(raw, "profileCompleteness", "profile_completeness"),
    extractedFields: asObject(raw.extractedFields ?? raw.extracted_fields) as Record<string, boolean>,
    isReadyForGeneration: Boolean(raw.isReadyForGeneration ?? raw.is_ready_for_generation),
    budget,
  };
}

export async function startInterview(sessionId: string, userName: string): Promise<InterviewStartResponse> {
  const { raw, budget } = await interviewFetch("/interview/start", {
    method: "POST",
    body: JSON.stringify({ sessionId, userName }),
  });
  return {
    ...normalizeInterviewProgress(raw, sessionId, budget),
    agentMessage: getStr(raw, "agentMessage", "agent_message"),
  };
}

export async function replyInterview(
  sessionId: string,
  userMessage: string,
  turnId: string,
): Promise<InterviewReplyResponse> {
  const { raw, budget } = await interviewFetch("/interview/reply", {
    method: "POST",
    body: JSON.stringify({ sessionId, userMessage, turnId }),
  }, 65_000);
  return {
    ...normalizeInterviewProgress(raw, sessionId, budget),
    agentMessage: getStr(raw, "agentMessage", "agent_message"),
  };
}

export async function getInterviewLiveToken(sessionId: string): Promise<string> {
  const { raw } = await interviewFetch("/interview/transcribe", {
    method: "POST",
    cache: "no-store",
    body: JSON.stringify({ sessionId, live: true }),
  }, 4_000);
  const token = getStr(raw, "token");
  if (!token) throw new Error("Live transcription is unavailable.");
  return token;
}

export async function transcribeInterviewAudio(params: {
  sessionId: string;
  audioBlob: Blob;
  onClipLimit: () => void;
}): Promise<InterviewTranscribeResponse> {
  const blob = apiBase() === RECRUITER_API
    ? await recruiterAudio(params.audioBlob, params.onClipLimit)
    : params.audioBlob;
  const mimeType = blob.type || "audio/webm";
  const audioBase64 = await blobToBase64(blob);

  const { raw, budget } = await interviewFetch("/interview/transcribe", {
    method: "POST",
    body: JSON.stringify({ sessionId: params.sessionId, audioBase64, mimeType }),
  }, 35_000);
  return {
    sessionId: getStr(raw, "sessionId", "session_id") || params.sessionId,
    transcriptText: getStr(raw, "transcriptText", "transcript_text"),
    budget,
  };
}

export async function synthesizeInterviewAudio(params: {
  sessionId: string;
  text: string;
  voiceId?: string;
}): Promise<Blob> {
  const response = await fetch(`${apiBase()}/interview/tts`, {
    method: "POST",
    signal: AbortSignal.timeout(35_000),
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      sessionId: params.sessionId,
      text: params.text,
      voiceId: params.voiceId || undefined,
    }),
  });

  if (!response.ok) {
    let detail = `Request failed: ${response.status}`;
    const text = await response.text();
    try {
      const serverDetail = asObject(JSON.parse(text)).detail;
      if (typeof serverDetail === "string" && serverDetail.trim()) detail = serverDetail;
    } catch {
      // Keep the status message for an undecodable proxy response.
    }
    throw new ApiError(detail, response);
  }

  return response.blob();
}

export async function transcribeConversationAudio(params: {
  sessionId: string;
  selfId: string;
  audioBlob: Blob;
  languageCode?: string;
  signal?: AbortSignal;
}): Promise<ConversationTranscribeResponse> {
  const blob = apiBase() === RECRUITER_API ? await recruiterAudio(params.audioBlob) : params.audioBlob;
  const mimeType = blob.type || "audio/webm";
  const audioBase64 = await blobToBase64(blob);

  const timeout = AbortSignal.timeout(CONVERSATION_AUDIO_TIMEOUT_MS);
  const signal = params.signal ? AbortSignal.any([params.signal, timeout]) : timeout;
  const raw = await apiFetch<Dict>("/conversation/transcribe", {
    method: "POST",
    signal,
    body: JSON.stringify({
      sessionId: params.sessionId,
      selfId: params.selfId,
      audioBase64,
      mimeType,
      languageCode: params.languageCode || undefined,
    }),
  });

  return {
    sessionId: getStr(raw, "sessionId", "session_id") || params.sessionId,
    selfId: getStr(raw, "selfId", "self_id") || params.selfId,
    transcriptText: getStr(raw, "transcriptText", "transcript_text"),
  };
}

export async function synthesizeConversationAudio(params: {
  sessionId: string;
  selfId: string;
  text: string;
  voiceId?: string;
  voiceGender?: "male" | "female";
}): Promise<Blob> {
  const response = await fetch(`${apiBase()}/conversation/tts`, {
    method: "POST",
    signal: AbortSignal.timeout(CONVERSATION_AUDIO_TIMEOUT_MS),
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      sessionId: params.sessionId,
      selfId: params.selfId,
      text: params.text,
      voiceId: params.voiceId || undefined,
      voiceGender: params.voiceGender || undefined,
    }),
  });

  if (!response.ok) {
    const text = await response.text();
    let detail = `Request failed: ${response.status}`;
    try {
      const message = getStr(asObject(JSON.parse(text)), "detail");
      if (message.trim()) detail = message;
    } catch {
      // Keep the HTTP status if the public gateway returned a non-JSON error.
    }
    throw new ApiError(detail, response);
  }

  const blob = await response.blob();
  if (!blob.size || !/^(audio\/|application\/octet-stream)/i.test(blob.type)) {
    throw new Error("The speech service returned no playable audio.");
  }
  return blob;
}

export async function getInterviewStatus(sessionId: string): Promise<InterviewStatusResponse> {
  const { raw, budget } = await interviewFetch(`/interview/status?session_id=${encodeURIComponent(sessionId)}`);
  const messages = getArr(raw, "messages").flatMap<InterviewStatusResponse["messages"][number]>((item) => {
    const { id, role, content } = asObject(item);
    if (typeof id !== "string" || (role !== "user" && role !== "assistant") || typeof content !== "string") return [];
    return [{ id, role, content }];
  });
  return {
    ...normalizeInterviewProgress(raw, sessionId, budget),
    currentDilemma: getStr(raw, "currentDilemma", "current_dilemma") || null,
    messages,
  };
}

export async function completeInterview(
  sessionId: string,
  userConfirmedDilemma?: string,
): Promise<InterviewCompleteResponse> {
  const raw = await apiFetch<Dict>("/interview/complete", {
    method: "POST",
    body: JSON.stringify({
      sessionId,
      userConfirmedDilemma: userConfirmedDilemma || undefined,
    }),
  });

  return {
    sessionId: getStr(raw, "sessionId", "session_id") || sessionId,
    userProfile: normalizeUserProfile(raw.userProfile ?? raw.user_profile),
    currentSelf: normalizeSelfCard(raw.currentSelf ?? raw.current_self),
    readyForFutureGeneration: Boolean(raw.readyForFutureGeneration ?? raw.ready_for_future_generation),
    message: getStr(raw, "message"),
  };
}

export async function startExploration(
  sessionId: string,
  numFutures = 3,
): Promise<StartExplorationResponse> {
  const raw = await apiFetch<Dict>("/pipeline/start-exploration", {
    method: "POST",
    body: JSON.stringify({ sessionId, numFutures }),
  });

  const selvesRaw = getArr(raw, "futureSelves", "future_selves");

  return {
    sessionId: getStr(raw, "sessionId", "session_id") || sessionId,
    futureSelves: selvesRaw.map((entry) => normalizeSelfCard(entry)),
    message: getStr(raw, "message"),
  };
}

export async function getPipelineStatus(sessionId: string): Promise<PipelineStatusResponse> {
  const raw = await apiFetch<Dict>(`/pipeline/status/${encodeURIComponent(sessionId)}`);
  const userProfile = raw.userProfile ?? raw.user_profile;
  const currentSelf = raw.currentSelf ?? raw.current_self;

  return {
    sessionId: getStr(raw, "sessionId", "session_id") || sessionId,
    phase: getStr(raw, "phase"),
    status: getStr(raw, "status") || null,
    availableActions: getArr(raw, "availableActions", "available_actions") as string[],
    userProfile: userProfile ? normalizeUserProfile(userProfile) : null,
    currentSelf: currentSelf ? normalizeSelfCard(currentSelf) : null,
    futureSelves: getArr(raw, "futureSelves", "future_selves").map(normalizeSelfCard),
    futureSelvesCount: getNum(raw, "futureSelvesCount", "future_selves_count"),
    explorationDepth: getNum(raw, "explorationDepth", "exploration_depth"),
    conversationBranches: getArr(raw, "conversationBranches", "conversation_branches") as Array<{
      self_id: string;
      name: string;
      depth: number;
    }>,
    conversationHistories: asObject(raw.conversationHistories ?? raw.conversation_histories) as
      Record<string, ConversationHistoryMessage[]>,
  };
}

export async function replyConversation(params: {
  sessionId: string;
  selfId: string;
  message: string;
  history: ConversationHistoryMessage[];
}): Promise<ConversationReplyResponse> {
  const base = apiBase();
  const request = { ...params };
  if (base === RECRUITER_API) {
    request.history = params.history.slice(-PUBLIC_CHAT_HISTORY_MESSAGES).map(({ role, content }) => ({
      role,
      content: Array.from(content).slice(0, PUBLIC_CHAT_HISTORY_MESSAGE_CHARS).join(""),
    }));
    const encoder = new TextEncoder();
    while (request.history.length && encoder.encode(JSON.stringify(request)).length > PUBLIC_CHAT_REQUEST_BYTES) {
      request.history = request.history.slice(2);
    }
  }

  const raw = await apiFetch<Dict>("/conversation/reply", {
    method: "POST",
    body: JSON.stringify(request),
  }, base);

  const history = getArr(raw, "history")
    .map(asObject)
    .flatMap<ConversationHistoryMessage>((item) => {
      const role = getStr(item, "role");
      return role === "user" || role === "assistant" ? [{ role, content: getStr(item, "content") }] : [];
    });

  return {
    sessionId: getStr(raw, "sessionId", "session_id") || params.sessionId,
    selfId: getStr(raw, "selfId", "self_id") || params.selfId,
    branchName: getStr(raw, "branchName", "branch_name"),
    reply: getStr(raw, "reply"),
    history: base === RECRUITER_API ? [...params.history, ...history.slice(request.history.length)] : history,
  };
}

export async function uploadUserPhoto(sessionId: string, file: File): Promise<void> {
  const form = new FormData();
  form.append("file", file);

  const response = await fetch(
    `${API_BASE}/pipeline/upload-photo/${encodeURIComponent(sessionId)}`,
    { method: "POST", body: form },
  );

  if (!response.ok) {
    const text = await response.text();
    throw new Error(text || `Photo upload failed: ${response.status}`);
  }
}

export async function branchConversation(params: {
  sessionId: string;
  parentSelfId: string;
  numFutures: number;
  branchDecision: string;
}): Promise<BranchConversationResponse> {
  const raw = await apiFetch<Dict>("/pipeline/branch-conversation", {
    method: "POST",
    body: JSON.stringify({
      sessionId: params.sessionId,
      parentSelfId: params.parentSelfId,
      branchDecision: params.branchDecision,
      numFutures: params.numFutures,
    }),
  });

  return {
    sessionId: getStr(raw, "sessionId", "session_id") || params.sessionId,
    parentSelfId: getStr(raw, "parentSelfId", "parent_self_id") || params.parentSelfId,
    parentSelfName: getStr(raw, "parentSelfName", "parent_self_name"),
    childSelves: getArr(raw, "childSelves", "child_selves").map((entry) => normalizeSelfCard(entry)),
    message: getStr(raw, "message"),
  };
}
