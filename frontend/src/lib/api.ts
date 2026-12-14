// =============================================================================
// Couche client API unifiée — SmartCampus AI / Compass AI
// Connecte le Frontend Next.js à l'ensemble du Backend FastAPI :
//   - Auth & Profils (/api/auth/*)
//   - Catalogue, Institutions & Matières officielles (/api/institutions, /api/programs/*)
//   - Chat, Agent orchestrateur, Confirmations & LLM local (/api/chat/*, /api/agent/*, /api/llm/*)
//   - Préinscriptions SA-74 (/api/applications/*)
//   - Rendez-vous d'entretien SA-75 (/api/interviews/*)
//   - Équivalences SA-70 / SA-71 / SA-72 (/api/equivalences/*)
//   - Banque d'entretien SA-78 (/api/interview-bank/*)
//   - Entretien interactif & Rapports d'évaluation SA-79 / SA-80 (/api/interactive-interviews/*)
//   - QCM d'orientation (/api/qcm/*)
// =============================================================================

const API_URL = (
  process.env.NEXT_PUBLIC_API_URL?.trim() || "http://127.0.0.1:8000"
).replace(/\/+$/, "");
const API = `${API_URL}/api`;
export const AUTH_EXPIRED_EVENT = "smartcampus:auth-expired";

async function apiFetch(input: string, init?: RequestInit): Promise<Response> {
  const response = await fetch(input, init);
  if (response.status === 401 && typeof window !== "undefined") {
    window.dispatchEvent(new Event(AUTH_EXPIRED_EVENT));
  }
  return response;
}

async function errorMessage(response: Response, fallback: string): Promise<string> {
  try {
    const body = (await response.json()) as {
      error?: { message?: string };
      detail?: string | Array<{ msg?: string }>;
      message?: string;
    };
    if (body?.error?.message) return body.error.message;
    if (typeof body?.detail === "string") return body.detail;
    if (Array.isArray(body?.detail) && body.detail[0]?.msg) return body.detail[0].msg;
    if (body?.message) return body.message;
    return fallback;
  } catch {
    return fallback;
  }
}

function jsonHeaders(token?: string): HeadersInit {
  return {
    "Content-Type": "application/json",
    ...(token ? { Authorization: `Bearer ${token}` } : {}),
  };
}

function authHeaders(token: string): HeadersInit {
  return { Authorization: `Bearer ${token}` };
}

function sessionHeaders(sessionId: string, token?: string): HeadersInit {
  const headers: Record<string, string> = { "Content-Type": "application/json" };
  const sessionToken =
    typeof window !== "undefined"
      ? localStorage.getItem(`smartcampus_session_token:${sessionId}`)
      : null;
  if (sessionToken) headers["X-Session-Token"] = sessionToken;
  if (token) headers["Authorization"] = `Bearer ${token}`;
  return headers;
}

function stripAccents(value: string): string {
  return value.normalize("NFD").replace(/[\u0300-\u036f]/g, "");
}

// -----------------------------------------------------------------------------
// Types — Utilisateurs & Catalogue
// -----------------------------------------------------------------------------

export interface Institution {
  id: number;
  code: string;
  name_fr: string;
  name_ar: string | null;
}

export interface Program {
  id: number;
  code: string;
  institution_id: number;
  school: string;
  cycle: string;
  name: string;
  duration_years: number;
  tuition_fee_tnd: number;
  admission_conditions: string;
  description?: string;
  is_active: boolean;
}

export interface ProgramCourse {
  id: number;
  program_id: number;
  code: string | null;
  title: string;
  semester: string | null;
  academic_year: string | null;
  credits: number | null;
  hours_total: number | null;
  hours_lecture: number | null;
  hours_td_tp: number | null;
  description: string | null;
  competencies: string[];
  is_required: boolean;
  source: string;
}

export interface User {
  id: string;
  email: string;
  full_name: string;
  first_name: string;
  last_name: string;
  role: string;
  phone: string | null;
  institution_id: number | null;
  created_at: string;
}

interface BackendUser {
  id: string;
  email: string;
  role: string;
  first_name: string;
  last_name: string;
  phone?: string | null;
  institution_id?: number | null;
  created_at: string;
}

function mapUser(user: BackendUser): User {
  return {
    id: user.id,
    email: user.email,
    full_name: `${user.first_name} ${user.last_name}`.trim(),
    first_name: user.first_name,
    last_name: user.last_name,
    role: (user.role || "").toLowerCase(),
    phone: user.phone ?? null,
    institution_id: user.institution_id ?? null,
    created_at: user.created_at,
  };
}

const CYCLE_LABELS: Record<string, string> = {
  INGENIEUR: "Ingénieur",
  LICENCE: "Licence",
  PREPA: "Prépa",
  AUTRE: "Master / Autre",
};

interface BackendProgramDetail {
  id: number;
  code: string;
  institution_id: number;
  name_fr: string;
  track: string;
  duration_years: number | null;
  language_of_instruction: string;
  description_fr: string | null;
  is_active: boolean;
  institution_code: string | null;
  admission_conditions: { condition_fr: string }[];
  tuition_fees: { academic_year: string; amount: number }[];
}

function mapProgram(detail: BackendProgramDetail): Program {
  const fees = [...(detail.tuition_fees || [])].sort((a, b) =>
    b.academic_year.localeCompare(a.academic_year),
  );
  return {
    id: detail.id,
    code: detail.code,
    institution_id: detail.institution_id,
    school: detail.institution_code || "",
    cycle: CYCLE_LABELS[detail.track?.toUpperCase()] || detail.track,
    name: detail.name_fr,
    duration_years: detail.duration_years ?? 3,
    tuition_fee_tnd: Number(fees[0]?.amount ?? 0),
    admission_conditions:
      (detail.admission_conditions || []).map((c) => c.condition_fr).join(" • ") || "—",
    description: detail.description_fr || undefined,
    is_active: detail.is_active,
  };
}

// -----------------------------------------------------------------------------
// 1. Catalogue Formations, Institutions & Matières officielles
// -----------------------------------------------------------------------------

export async function getInstitutions(): Promise<Institution[]> {
  const res = await apiFetch(`${API}/institutions`);
  if (!res.ok) throw new Error(await errorMessage(res, "Impossible de charger les institutions"));
  return res.json();
}

export async function getPrograms(
  school?: string,
  cycle?: string,
  q?: string,
  token?: string,
): Promise<Program[]> {
  const params = new URLSearchParams();
  if (school) params.append("institution_id", school);
  if (cycle) params.append("track", cycle);
  params.append("active_only", "true");

  const res = await apiFetch(`${API}/programs?${params.toString()}`, {
    headers: token ? authHeaders(token) : undefined,
  });
  if (!res.ok) throw new Error(await errorMessage(res, "Erreur lors du chargement des formations"));
  const summaries: { id: number }[] = await res.json();

  const details = await Promise.all(
    summaries.map(async (summary) => {
      const detailRes = await apiFetch(`${API}/programs/${summary.id}`, {
        headers: token ? authHeaders(token) : undefined,
      });
      if (!detailRes.ok) return null;
      return (await detailRes.json()) as BackendProgramDetail;
    }),
  );

  let programs = details.filter((d): d is BackendProgramDetail => d !== null).map(mapProgram);

  if (q && q.trim()) {
    const needle = stripAccents(q.trim().toLowerCase());
    programs = programs.filter((p) =>
      stripAccents(
        `${p.code} ${p.name} ${p.school} ${p.cycle} ${p.description || ""} ${p.admission_conditions}`.toLowerCase(),
      ).includes(needle),
    );
  }
  return programs;
}

export async function createProgram(
  token: string,
  data: {
    school: string;
    cycle: string;
    name: string;
    code?: string;
    duration_years: number;
    description?: string;
  },
): Promise<Program> {
  const institutions = await getInstitutions();
  const institution = institutions.find(
    (i) => i.code.toUpperCase() === (data.school || "").toUpperCase(),
  );
  if (!institution) throw new Error(`Institution inconnue : ${data.school}`);

  const rawTrack = stripAccents(data.cycle || "").toUpperCase();
  const track = ["LICENCE", "PREPA", "INGENIEUR", "AUTRE"].includes(rawTrack) ? rawTrack : "AUTRE";
  const generatedCode =
    data.code?.trim().toUpperCase() ||
    `${stripAccents(data.name)
      .toLowerCase()
      .replace(/[^a-z0-9]+/g, "_")
      .replace(/^_+|_+$/g, "")
      .toUpperCase()
      .slice(0, 20)}_${Date.now() % 10000}`;

  const res = await apiFetch(`${API}/programs`, {
    method: "POST",
    headers: jsonHeaders(token),
    body: JSON.stringify({
      institution_id: institution.id,
      code: generatedCode,
      name_fr: data.name,
      track,
      duration_years: data.duration_years,
      language_of_instruction: "FR",
      description_fr: data.description || null,
    }),
  });
  if (!res.ok) throw new Error(await errorMessage(res, "Impossible de créer la formation"));
  const created = (await res.json()) as { id: number; code: string; institution_id: number };
  const detailRes = await apiFetch(`${API}/programs/${created.id}`, {
    headers: authHeaders(token),
  });
  if (detailRes.ok) return mapProgram((await detailRes.json()) as BackendProgramDetail);
  return {
    id: created.id,
    code: created.code,
    institution_id: created.institution_id,
    school: data.school,
    cycle: data.cycle,
    name: data.name,
    duration_years: data.duration_years,
    tuition_fee_tnd: 0,
    admission_conditions: "—",
    description: data.description,
    is_active: true,
  };
}

export async function getProgramCourses(programId: number): Promise<ProgramCourse[]> {
  const res = await apiFetch(`${API}/programs/${programId}/courses`);
  if (!res.ok) throw new Error(await errorMessage(res, "Impossible de charger les matières"));
  return res.json();
}

export async function createProgramCourse(
  token: string,
  programId: number,
  data: {
    code?: string;
    title: string;
    semester?: string;
    credits?: number;
    hours_total?: number;
    description?: string;
    competencies?: string[];
    is_required?: boolean;
  },
): Promise<ProgramCourse> {
  const res = await apiFetch(`${API}/programs/${programId}/courses`, {
    method: "POST",
    headers: jsonHeaders(token),
    body: JSON.stringify(data),
  });
  if (!res.ok) throw new Error(await errorMessage(res, "Impossible d'ajouter la matière"));
  return res.json();
}

export async function importProgramCourses(
  token: string,
  programId: number,
  file: File,
  replaceExisting = false,
): Promise<{ imported_count: number; courses: ProgramCourse[]; warnings: string[] }> {
  const formData = new FormData();
  formData.append("file", file);
  formData.append("replace_existing", String(replaceExisting));
  const res = await apiFetch(`${API}/programs/${programId}/courses/import`, {
    method: "POST",
    headers: authHeaders(token),
    body: formData,
  });
  if (!res.ok) throw new Error(await errorMessage(res, "Import de la maquette impossible"));
  return res.json();
}

export async function deleteProgramCourse(
  token: string,
  programId: number,
  courseId: number,
): Promise<void> {
  const res = await apiFetch(`${API}/programs/${programId}/courses/${courseId}`, {
    method: "DELETE",
    headers: authHeaders(token),
  });
  if (!res.ok) throw new Error(await errorMessage(res, "Suppression impossible"));
}

// -----------------------------------------------------------------------------
// 2. Chat, Agent Orchestrateur (SA-62..SA-79) & LLM local Ollama (SA-36/37)
// -----------------------------------------------------------------------------

export interface ChatMessage {
  id: number;
  session_id: string;
  sender: "user" | "assistant";
  content: string;
  created_at: string;
  agentMeta?: AgentAskResponse;
  confirmResult?: AgentConfirmResponse;
}

export interface ChatSession {
  id: string;
  user_id: string | null;
  created_at: string;
}

export interface AgentToolCallTrace {
  tool_name: string;
  source_type?: string | null;
  status: string;
  details?: string | null;
}

export interface AgentSourceCitation {
  source_type: string;
  label: string;
  details?: string | null;
}

export interface PendingConfirmation {
  confirmation_token: string;
  tool_name: string;
  summary: string;
  expires_at: string;
}

export interface AgentOrientationRec {
  program_code: string;
  program_name: string;
  institution_code: string;
  language: string;
  annual_fee_tnd: number | null;
  eligible: boolean;
  reasons: string[];
  warnings: string[];
}

export interface AgentAskResponse {
  answer: string;
  intent: string;
  language: string;
  refused: boolean;
  needs_clarification: boolean;
  missing_profile_fields: string[];
  tool_calls: AgentToolCallTrace[];
  citations: AgentSourceCitation[];
  pending_confirmation: PendingConfirmation | null;
  recommendations: AgentOrientationRec[];
  available_slots: InterviewSlot[];
  workflow_summary: Record<string, unknown> | null;
  interview_session: InteractiveInterviewDetail | InteractiveAnswerResult | null;
}

export interface AgentConfirmResponse {
  status: string;
  tool_name: string;
  message: string;
  application?: {
    id: number;
    application_number: string;
    program_code: string;
    academic_year: string;
    status: string;
  } | null;
  interview?: InterviewSlot | null;
}

export interface AgentToolConfig {
  tool_name: string;
  category: string;
  source_type: string | null;
  description: string;
  is_enabled: boolean;
  requires_auth: boolean;
  requires_confirmation: boolean;
  allowed_roles: string[];
  max_calls_per_session: number;
}

export async function createChatSession(): Promise<ChatSession> {
  const res = await apiFetch(`${API}/chat/sessions`, { method: "POST" });
  if (!res.ok) throw new Error("Impossible de créer une session");
  const body = (await res.json()) as {
    session_id: string;
    session_token: string;
    expires_at: string;
  };
  localStorage.setItem(`smartcampus_session_token:${body.session_id}`, body.session_token);
  return {
    id: String(body.session_id),
    user_id: null,
    created_at: new Date().toISOString(),
  };
}

interface BackendMessage {
  id: number;
  role: string;
  content: string;
  created_at: string;
}

function mapMessage(sessionId: string, message: BackendMessage): ChatMessage {
  return {
    id: message.id,
    session_id: sessionId,
    sender: message.role === "user" ? "user" : "assistant",
    content: message.content,
    created_at: message.created_at,
  };
}

export async function getSessionMessages(sessionId: string, token?: string): Promise<ChatMessage[]> {
  const res = await apiFetch(`${API}/chat/sessions/${sessionId}/messages?size=100`, {
    headers: sessionHeaders(sessionId, token),
  });
  if (!res.ok) throw new Error("Impossible de charger l'historique");
  const page = (await res.json()) as { items: BackendMessage[] };
  return page.items.map((m) => mapMessage(sessionId, m));
}

export async function askAgent(
  query: string,
  options: { sessionId?: string; useLlm?: boolean; token?: string; institutionId?: number } = {},
): Promise<AgentAskResponse> {
  const res = await apiFetch(`${API}/agent/ask`, {
    method: "POST",
    headers: jsonHeaders(options.token),
    body: JSON.stringify({
      query,
      session_id: options.sessionId || null,
      institution_id: options.institutionId || null,
      use_llm: Boolean(options.useLlm),
    }),
  });
  if (!res.ok) throw new Error(await errorMessage(res, "Erreur de l'assistant agent"));
  return res.json();
}

export async function confirmAgentAction(
  confirmationToken: string,
  decision: "confirm" | "cancel",
  token: string,
): Promise<AgentConfirmResponse> {
  const res = await apiFetch(`${API}/agent/confirm`, {
    method: "POST",
    headers: jsonHeaders(token),
    body: JSON.stringify({ confirmation_token: confirmationToken, decision }),
  });
  if (!res.ok) throw new Error(await errorMessage(res, "Impossible de confirmer l'opération"));
  return res.json();
}

export async function askLocalLlm(
  question: string,
  options: { sessionId?: string; token?: string } = {},
): Promise<{ answer: string; model: string; latency_seconds: number }> {
  const res = await apiFetch(`${API}/llm/chat`, {
    method: "POST",
    headers: options.sessionId
      ? sessionHeaders(options.sessionId, options.token)
      : jsonHeaders(options.token),
    body: JSON.stringify({
      question,
      ...(options.sessionId ? { session_id: options.sessionId } : {}),
    }),
  });
  if (!res.ok) throw new Error(await errorMessage(res, "Le modèle local Ollama est indisponible."));
  return res.json();
}

export async function sendChatMessage(
  sessionId: string,
  content: string,
  token?: string,
  options: { mode?: "agent" | "llm"; useLlm?: boolean } = {},
): Promise<{ user_message: ChatMessage; assistant_message: ChatMessage }> {
  const res = await apiFetch(`${API}/chat/sessions/${sessionId}/messages`, {
    method: "POST",
    headers: sessionHeaders(sessionId, token),
    body: JSON.stringify({ content }),
  });
  if (!res.ok) throw new Error(await errorMessage(res, "Erreur lors de l'envoi du message"));
  const stored = (await res.json()) as BackendMessage;
  const user_message = mapMessage(sessionId, stored);

  if (options.mode === "llm") {
    const llmRes = await askLocalLlm(content, { sessionId, token });
    return {
      user_message,
      assistant_message: {
        id: -Date.now(),
        session_id: sessionId,
        sender: "assistant",
        content: llmRes.answer,
        created_at: new Date().toISOString(),
      },
    };
  }

  const agentRes = await askAgent(content, {
    sessionId,
    useLlm: options.useLlm,
    token,
  });

  return {
    user_message,
    assistant_message: {
      id: -Date.now(),
      session_id: sessionId,
      sender: "assistant",
      content: agentRes.answer,
      created_at: new Date().toISOString(),
      agentMeta: agentRes,
    },
  };
}

export async function getAgentConfig(token: string): Promise<AgentToolConfig[]> {
  const res = await apiFetch(`${API}/agent/config`, { headers: authHeaders(token) });
  if (!res.ok) throw new Error(await errorMessage(res, "Impossible de charger la configuration agent"));
  return res.json();
}

export async function updateAgentConfig(
  token: string,
  tools: Array<{ tool_name: string; is_enabled?: boolean; max_calls_per_session?: number }>,
): Promise<AgentToolConfig[]> {
  const res = await apiFetch(`${API}/agent/config`, {
    method: "PUT",
    headers: jsonHeaders(token),
    body: JSON.stringify({ tools }),
  });
  if (!res.ok) throw new Error(await errorMessage(res, "Impossible de mettre à jour la configuration agent"));
  return res.json();
}

export async function linkSessionToUser(sessionId: string, token: string): Promise<ChatSession> {
  const res = await apiFetch(`${API}/chat/sessions/${sessionId}/claim`, {
    method: "POST",
    headers: sessionHeaders(sessionId, token),
  });
  if (!res.ok) throw new Error("Impossible de lier la session");
  const body = (await res.json()) as { session_id: string; claimed_at: string };
  return {
    id: String(body.session_id),
    user_id: null,
    created_at: body.claimed_at,
  };
}

// -----------------------------------------------------------------------------
// 3. Authentification (Register, Login JWT, Me)
// -----------------------------------------------------------------------------

export async function registerUser(data: {
  email: string;
  password: string;
  full_name: string;
}): Promise<User> {
  const parts = data.full_name.trim().split(/\s+/);
  const first_name = parts[0] || "Candidat";
  const last_name = parts.slice(1).join(" ") || first_name;

  const res = await apiFetch(`${API}/auth/register`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      email: data.email,
      password: data.password,
      first_name,
      last_name,
    }),
  });
  if (!res.ok) throw new Error(await errorMessage(res, "Erreur d'inscription"));
  const body = (await res.json()) as { user: BackendUser };
  return mapUser(body.user);
}

export async function loginUser(email: string, password: string): Promise<{ access_token: string }> {
  const res = await apiFetch(`${API}/auth/login`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ email, password }),
  });
  if (!res.ok) throw new Error(await errorMessage(res, "Email ou mot de passe incorrect"));
  return res.json();
}

export async function getMe(token: string): Promise<User> {
  const res = await apiFetch(`${API}/auth/me`, { headers: authHeaders(token) });
  if (!res.ok) throw new Error(await errorMessage(res, "Session expirée"));
  return mapUser((await res.json()) as BackendUser);
}

// -----------------------------------------------------------------------------
// 4. Préinscriptions & Candidatures (SA-74)
// -----------------------------------------------------------------------------

export type ApplicationStatus =
  | "DRAFT"
  | "SUBMITTED"
  | "UNDER_REVIEW"
  | "INTERVIEW_REQUIRED"
  | "ACCEPTED"
  | "REJECTED"
  | "WAITLISTED"
  | "CANCELLED";

export type ReviewApplicationStatus =
  | "UNDER_REVIEW"
  | "INTERVIEW_REQUIRED"
  | "ACCEPTED"
  | "REJECTED"
  | "WAITLISTED";

export interface Application {
  id: number;
  application_number: string;
  candidate_id: string;
  program_id: number;
  academic_year: string;
  status: ApplicationStatus;
  status_label: string;
  motivation_text: string | null;
  submitted_at: string | null;
  created_at: string;
  missing_required_fields: string[];
  is_ready_to_submit: boolean;
  candidate: {
    user_id: string;
    email: string;
    first_name: string;
    last_name: string;
    phone: string | null;
    bac_type: string | null;
    bac_year: number | null;
    bac_average: number | null;
    current_level: string | null;
    target_campus: string | null;
  };
  program: {
    id: number;
    code: string;
    name_fr: string;
    track: string;
    institution_id: number;
    institution_code: string | null;
  };
}

export interface CreateApplicationPayload {
  program_id: number;
  academic_year?: string;
  phone?: string;
  bac_type?: string;
  bac_year?: number;
  bac_average?: number;
  current_level?: string;
  target_campus?: "IIT" | "ISB" | "ALL";
  career_objective?: string;
  motivation_text?: string;
  submit?: boolean;
}

export async function createApplication(
  token: string,
  data: CreateApplicationPayload,
): Promise<Application> {
  const res = await apiFetch(`${API}/applications`, {
    method: "POST",
    headers: jsonHeaders(token),
    body: JSON.stringify(data),
  });
  if (!res.ok) throw new Error(await errorMessage(res, "Impossible de créer la préinscription"));
  return res.json();
}

export async function getMyApplications(token: string): Promise<Application[]> {
  const res = await apiFetch(`${API}/applications/me`, { headers: authHeaders(token) });
  if (!res.ok) throw new Error(await errorMessage(res, "Impossible de charger vos candidatures"));
  return res.json();
}

export async function submitApplication(token: string, applicationId: number): Promise<Application> {
  const res = await apiFetch(`${API}/applications/${applicationId}/submit`, {
    method: "POST",
    headers: authHeaders(token),
  });
  if (!res.ok) throw new Error(await errorMessage(res, "Impossible de soumettre la préinscription"));
  return res.json();
}

export async function cancelApplication(token: string, applicationId: number): Promise<Application> {
  const res = await apiFetch(`${API}/applications/${applicationId}/cancel`, {
    method: "POST",
    headers: authHeaders(token),
  });
  if (!res.ok) throw new Error(await errorMessage(res, "Impossible d'annuler la préinscription"));
  return res.json();
}

export async function deleteDraftApplication(token: string, applicationId: number): Promise<void> {
  const res = await apiFetch(`${API}/applications/${applicationId}`, {
    method: "DELETE",
    headers: authHeaders(token),
  });
  if (!res.ok) throw new Error(await errorMessage(res, "Impossible de supprimer le brouillon"));
}

export async function getApplications(token: string): Promise<Application[]> {
  const res = await apiFetch(`${API}/applications`, { headers: authHeaders(token) });
  if (!res.ok) throw new Error(await errorMessage(res, "Impossible de charger les candidatures"));
  return res.json();
}

export async function updateApplicationStatus(
  token: string,
  applicationId: number,
  status: ReviewApplicationStatus,
  comments?: string,
): Promise<Application> {
  const res = await apiFetch(`${API}/applications/${applicationId}/status`, {
    method: "PATCH",
    headers: jsonHeaders(token),
    body: JSON.stringify({ status, comments: comments || undefined }),
  });
  if (!res.ok) throw new Error(await errorMessage(res, "Impossible de mettre à jour le statut"));
  return res.json();
}

// -----------------------------------------------------------------------------
// 5. Rendez-vous d'entretien (SA-75)
// -----------------------------------------------------------------------------

export type InterviewModality = "ONLINE" | "PRESENTIAL";

export interface InterviewSlot {
  id: number;
  application_id: number | null;
  application_number: string | null;
  program_id: number | null;
  program_name: string | null;
  interviewer_id: string;
  interviewer_name: string | null;
  institution_id: number | null;
  institution_code: string | null;
  scheduled_at: string;
  ends_at: string;
  duration_minutes: number;
  modality: InterviewModality;
  location_or_link: string | null;
  status: string;
  status_label: string;
  is_reserved: boolean;
  interview_notes: string | null;
  booked_at: string | null;
}

export async function listInterviewSlots(
  token: string,
  filters: { programId?: number; modality?: InterviewModality; availableOnly?: boolean } = {},
): Promise<InterviewSlot[]> {
  const params = new URLSearchParams();
  if (filters.programId) params.append("program_id", String(filters.programId));
  if (filters.modality) params.append("modality", filters.modality);
  params.append("available_only", String(filters.availableOnly ?? true));
  const res = await apiFetch(`${API}/interviews/slots?${params.toString()}`, {
    headers: authHeaders(token),
  });
  if (!res.ok) throw new Error(await errorMessage(res, "Impossible de charger les créneaux"));
  return res.json();
}

export async function createInterviewSlot(
  token: string,
  data: {
    scheduled_at: string;
    duration_minutes?: number;
    modality?: InterviewModality;
    location_or_link?: string;
    institution_id?: number;
  },
): Promise<InterviewSlot> {
  const res = await apiFetch(`${API}/interviews/slots`, {
    method: "POST",
    headers: jsonHeaders(token),
    body: JSON.stringify(data),
  });
  if (!res.ok) throw new Error(await errorMessage(res, "Impossible de créer le créneau"));
  return res.json();
}

export async function confirmInterviewSlot(
  token: string,
  slotId: number,
  applicationId: number,
  interviewNotes?: string,
): Promise<InterviewSlot> {
  const res = await apiFetch(`${API}/interviews/slots/${slotId}/confirm`, {
    method: "POST",
    headers: jsonHeaders(token),
    body: JSON.stringify({ application_id: applicationId, interview_notes: interviewNotes || undefined }),
  });
  if (!res.ok) throw new Error(await errorMessage(res, "Impossible de réserver ce créneau"));
  return res.json();
}

export async function cancelInterviewSlot(
  token: string,
  slotId: number,
  releaseSlot = true,
): Promise<InterviewSlot> {
  const res = await apiFetch(`${API}/interviews/slots/${slotId}/cancel?release_slot=${releaseSlot}`, {
    method: "POST",
    headers: authHeaders(token),
  });
  if (!res.ok) throw new Error(await errorMessage(res, "Impossible d'annuler ce rendez-vous"));
  return res.json();
}

export async function deleteInterviewSlot(token: string, slotId: number): Promise<void> {
  const res = await apiFetch(`${API}/interviews/slots/${slotId}`, {
    method: "DELETE",
    headers: authHeaders(token),
  });
  if (!res.ok) throw new Error(await errorMessage(res, "Impossible de supprimer le créneau"));
}

export async function getMyInterviews(token: string): Promise<InterviewSlot[]> {
  const res = await apiFetch(`${API}/interviews/me`, { headers: authHeaders(token) });
  if (!res.ok) throw new Error(await errorMessage(res, "Impossible de charger vos entretiens"));
  return res.json();
}

export async function getAllInterviews(token: string): Promise<InterviewSlot[]> {
  const res = await apiFetch(`${API}/interviews`, { headers: authHeaders(token) });
  if (!res.ok) throw new Error(await errorMessage(res, "Impossible de charger les entretiens"));
  return res.json();
}

export async function createInterview(
  token: string,
  data: {
    application_id: number;
    scheduled_at: string;
    modality?: InterviewModality;
    duration_minutes?: number;
    location_or_link?: string;
  },
): Promise<InterviewSlot> {
  const res = await apiFetch(`${API}/interviews`, {
    method: "POST",
    headers: jsonHeaders(token),
    body: JSON.stringify(data),
  });
  if (!res.ok) throw new Error(await errorMessage(res, "Impossible de planifier l'entretien"));
  return res.json();
}

// -----------------------------------------------------------------------------
// 6. Équivalences (SA-70, SA-71, SA-72)
// -----------------------------------------------------------------------------

export interface EquivalenceCourse {
  id: number;
  code: string | null;
  title: string;
  semester: string | null;
  credits: number | null;
  hours_total: number | null;
  grade: number | null;
  grade_scale: number | null;
  competencies: string[];
  is_verified_by_candidate: boolean;
}

export interface EquivalenceDocument {
  id: number;
  document_kind: "TRANSCRIPT" | "COURSE_DESCRIPTION";
  original_filename: string;
  extraction_status: "complete" | "incomplete" | "failed";
  extraction_warnings: string[];
}

export interface EquivalenceDossierSummary {
  id: number;
  dossier_number: string;
  target_program_id: number;
  target_program_code: string | null;
  target_program_name: string | null;
  academic_year: string;
  previous_institution: string | null;
  previous_diploma: string | null;
  status: string;
  documents_count: number;
  courses_count: number;
  verified_courses_count: number;
}

export interface EquivalenceDossierDetail extends EquivalenceDossierSummary {
  candidate_comment: string | null;
  documents: EquivalenceDocument[];
  courses: EquivalenceCourse[];
}

export interface EquivalenceComparisonResult {
  dossier_id: number;
  dossier_number: string;
  target_program_code: string;
  target_program_name: string;
  indicative_equivalence_rate: number;
  total_official_courses: number;
  matched_courses_count: number;
  partial_courses_count: number;
  missing_courses_count: number;
  missing_courses: Array<{ official_code: string | null; title: string; reason: string }>;
  warnings: string[];
  disclaimer: string;
}

export interface EquivalenceReport {
  id: number;
  dossier_id: number;
  dossier_number: string | null;
  target_program_code: string | null;
  target_program_name: string | null;
  status: "TO_REVIEW" | "APPROVED" | "REJECTED";
  status_label: string;
  indicative_equivalence_rate: number;
  total_official_courses: number;
  matched_courses_count: number;
  partial_courses_count: number;
  missing_courses_count: number;
  warnings: string[];
  decision_comment: string | null;
  decided_at: string | null;
}

export async function createEquivalenceDossier(
  token: string,
  data: { target_program_id: number; academic_year?: string; previous_institution?: string; previous_diploma?: string },
): Promise<EquivalenceDossierDetail> {
  const res = await apiFetch(`${API}/equivalences/dossiers`, {
    method: "POST",
    headers: jsonHeaders(token),
    body: JSON.stringify(data),
  });
  if (!res.ok) throw new Error(await errorMessage(res, "Impossible de créer le dossier d'équivalence"));
  return res.json();
}

export async function listMyEquivalenceDossiers(token: string): Promise<EquivalenceDossierSummary[]> {
  const res = await apiFetch(`${API}/equivalences/dossiers`, { headers: authHeaders(token) });
  if (!res.ok) throw new Error(await errorMessage(res, "Impossible de charger vos dossiers d'équivalence"));
  return res.json();
}

export async function getEquivalenceDossier(token: string, dossierId: number): Promise<EquivalenceDossierDetail> {
  const res = await apiFetch(`${API}/equivalences/dossiers/${dossierId}`, { headers: authHeaders(token) });
  if (!res.ok) throw new Error(await errorMessage(res, "Impossible de charger le dossier"));
  return res.json();
}

export async function uploadEquivalenceDocument(
  token: string,
  dossierId: number,
  file: File,
  documentKind: "TRANSCRIPT" | "COURSE_DESCRIPTION",
): Promise<{ document: EquivalenceDocument; extracted_courses: EquivalenceCourse[] }> {
  const formData = new FormData();
  formData.append("file", file);
  formData.append("document_kind", documentKind);
  const res = await apiFetch(`${API}/equivalences/dossiers/${dossierId}/documents`, {
    method: "POST",
    headers: authHeaders(token),
    body: formData,
  });
  if (!res.ok) throw new Error(await errorMessage(res, "Échec de l'envoi/extraction du document"));
  return res.json();
}

export async function addEquivalenceCourse(
  token: string,
  dossierId: number,
  data: { code?: string; title: string; credits?: number; hours_total?: number; competencies?: string[] },
): Promise<EquivalenceCourse> {
  const res = await apiFetch(`${API}/equivalences/dossiers/${dossierId}/courses`, {
    method: "POST",
    headers: jsonHeaders(token),
    body: JSON.stringify(data),
  });
  if (!res.ok) throw new Error(await errorMessage(res, "Impossible d'ajouter la matière"));
  return res.json();
}

export async function verifyEquivalenceCourse(
  token: string,
  dossierId: number,
  courseId: number,
): Promise<EquivalenceCourse> {
  const res = await apiFetch(`${API}/equivalences/dossiers/${dossierId}/courses/${courseId}`, {
    method: "PATCH",
    headers: jsonHeaders(token),
    body: JSON.stringify({ is_verified_by_candidate: true }),
  });
  if (!res.ok) throw new Error(await errorMessage(res, "Impossible de valider la matière"));
  return res.json();
}

export async function deleteEquivalenceCourse(
  token: string,
  dossierId: number,
  courseId: number,
): Promise<void> {
  const res = await apiFetch(`${API}/equivalences/dossiers/${dossierId}/courses/${courseId}`, {
    method: "DELETE",
    headers: authHeaders(token),
  });
  if (!res.ok) throw new Error(await errorMessage(res, "Impossible de supprimer la matière"));
}

export async function submitEquivalenceDossier(
  token: string,
  dossierId: number,
): Promise<EquivalenceDossierDetail> {
  const res = await apiFetch(`${API}/equivalences/dossiers/${dossierId}/submit`, {
    method: "POST",
    headers: authHeaders(token),
  });
  if (!res.ok) throw new Error(await errorMessage(res, "Impossible de soumettre le dossier"));
  return res.json();
}

export async function compareEquivalenceDossier(
  token: string,
  dossierId: number,
): Promise<EquivalenceComparisonResult> {
  const res = await apiFetch(`${API}/equivalences/dossiers/${dossierId}/compare`, {
    method: "POST",
    headers: authHeaders(token),
  });
  if (!res.ok) throw new Error(await errorMessage(res, "Impossible d'exécuter la comparaison"));
  return res.json();
}

export async function generateEquivalenceReport(
  token: string,
  dossierId: number,
): Promise<EquivalenceReport> {
  const res = await apiFetch(`${API}/equivalences/dossiers/${dossierId}/report`, {
    method: "POST",
    headers: authHeaders(token),
  });
  if (!res.ok) throw new Error(await errorMessage(res, "Impossible de générer le rapport"));
  return res.json();
}

export async function getEquivalenceReport(token: string, dossierId: number): Promise<EquivalenceReport> {
  const res = await apiFetch(`${API}/equivalences/dossiers/${dossierId}/report`, {
    headers: authHeaders(token),
  });
  if (!res.ok) throw new Error(await errorMessage(res, "Rapport d'équivalence introuvable"));
  return res.json();
}

export async function listReviewEquivalenceDossiers(token: string): Promise<EquivalenceDossierSummary[]> {
  const res = await apiFetch(`${API}/equivalences/review/dossiers`, { headers: authHeaders(token) });
  if (!res.ok) throw new Error(await errorMessage(res, "Impossible de charger les dossiers à examiner"));
  return res.json();
}

export async function decideEquivalenceDossier(
  token: string,
  dossierId: number,
  decision: "APPROVED" | "REJECTED",
  decisionComment?: string,
): Promise<EquivalenceReport> {
  const res = await apiFetch(`${API}/equivalences/dossiers/${dossierId}/decision`, {
    method: "POST",
    headers: jsonHeaders(token),
    body: JSON.stringify({ decision, decision_comment: decisionComment || undefined }),
  });
  if (!res.ok) throw new Error(await errorMessage(res, "Impossible d'enregistrer la décision"));
  return res.json();
}

// -----------------------------------------------------------------------------
// 7. Banque de questions & critères d'évaluation (SA-78)
// -----------------------------------------------------------------------------

export interface InterviewCriterion {
  id: number;
  program_id: number;
  code: string | null;
  name: string;
  description: string | null;
  max_score: number;
  weight: number;
  display_order: number;
  is_active: boolean;
}

export interface InterviewQuestion {
  id: number;
  program_id: number;
  topic: string | null;
  question_text: string;
  reference_answer: string;
  key_points: string[];
  difficulty: "EASY" | "MEDIUM" | "HARD";
  difficulty_label: string;
  question_type: "TECHNICAL" | "MOTIVATION" | "GENERAL" | "CASE_STUDY";
  question_type_label: string;
  language: "FR" | "EN" | "AR";
  max_score: number;
  is_active: boolean;
  criteria: Array<{ criterion_id: number; criterion_code: string | null; criterion_name: string; weight: number }>;
}

export interface InterviewBankSummary {
  program_id: number;
  program_code: string;
  program_name: string;
  active_criteria: number;
  active_questions: number;
  is_ready_for_interview: boolean;
}

export async function getInterviewBankSummary(token: string, programId: number): Promise<InterviewBankSummary> {
  const res = await apiFetch(`${API}/interview-bank/programs/${programId}/summary`, {
    headers: authHeaders(token),
  });
  if (!res.ok) throw new Error(await errorMessage(res, "Impossible de charger le résumé de la banque"));
  return res.json();
}

export async function listProgramCriteria(token: string, programId: number): Promise<InterviewCriterion[]> {
  const res = await apiFetch(`${API}/interview-bank/programs/${programId}/criteria?active_only=false`, {
    headers: authHeaders(token),
  });
  if (!res.ok) throw new Error(await errorMessage(res, "Impossible de charger les critères"));
  return res.json();
}

export async function createProgramCriterion(
  token: string,
  programId: number,
  data: { code?: string; name: string; description?: string; max_score?: number; weight?: number },
): Promise<InterviewCriterion> {
  const res = await apiFetch(`${API}/interview-bank/programs/${programId}/criteria`, {
    method: "POST",
    headers: jsonHeaders(token),
    body: JSON.stringify(data),
  });
  if (!res.ok) throw new Error(await errorMessage(res, "Impossible de créer le critère"));
  return res.json();
}

export async function deleteCriterion(token: string, criterionId: number): Promise<void> {
  const res = await apiFetch(`${API}/interview-bank/criteria/${criterionId}`, {
    method: "DELETE",
    headers: authHeaders(token),
  });
  if (!res.ok) throw new Error(await errorMessage(res, "Impossible de supprimer le critère"));
}

export async function listProgramQuestions(token: string, programId: number): Promise<InterviewQuestion[]> {
  const res = await apiFetch(`${API}/interview-bank/programs/${programId}/questions?active_only=false`, {
    headers: authHeaders(token),
  });
  if (!res.ok) throw new Error(await errorMessage(res, "Impossible de charger les questions"));
  return res.json();
}

export async function createProgramQuestion(
  token: string,
  programId: number,
  data: {
    topic?: string;
    question_text: string;
    reference_answer: string;
    key_points?: string[];
    difficulty?: string;
    question_type?: string;
    max_score?: number;
    criterion_ids?: number[];
  },
): Promise<InterviewQuestion> {
  const res = await apiFetch(`${API}/interview-bank/programs/${programId}/questions`, {
    method: "POST",
    headers: jsonHeaders(token),
    body: JSON.stringify(data),
  });
  if (!res.ok) throw new Error(await errorMessage(res, "Impossible d'ajouter la question"));
  return res.json();
}

export async function deleteQuestion(token: string, questionId: number): Promise<void> {
  const res = await apiFetch(`${API}/interview-bank/questions/${questionId}`, {
    method: "DELETE",
    headers: authHeaders(token),
  });
  if (!res.ok) throw new Error(await errorMessage(res, "Impossible de supprimer la question"));
}

// -----------------------------------------------------------------------------
// 8. Entretiens interactifs & Rapports d'évaluation (SA-79 / SA-80)
// -----------------------------------------------------------------------------

export interface InterviewTurn {
  id: number;
  question_order: number;
  question_source: string;
  topic: string | null;
  difficulty: string;
  difficulty_label: string;
  question_type_label: string;
  question_text: string;
  max_score: number;
  candidate_answer: string | null;
  answer_status: "ASKED" | "ANSWERED" | "SKIPPED";
}

export interface InteractiveInterviewSessionSummary {
  id: number;
  session_number: string;
  application_id: number;
  application_number: string | null;
  program_id: number;
  program_code: string | null;
  program_name: string | null;
  status: "IN_PROGRESS" | "COMPLETED" | "CANCELLED";
  status_label: string;
  generation_mode: string;
  total_questions: number;
  current_question_order: number;
  answered_questions: number;
  progress_percent: number;
  started_at: string;
  completed_at: string | null;
}

export interface InteractiveInterviewDetail {
  session: InteractiveInterviewSessionSummary;
  resumed: boolean;
  current_question: InterviewTurn | null;
  turns: InterviewTurn[];
}

export interface InteractiveAnswerResult {
  session: InteractiveInterviewSessionSummary;
  saved_turn: InterviewTurn;
  next_question: InterviewTurn | null;
  completed: boolean;
}

export interface InterviewEvaluationReport {
  id: number;
  session_id: number;
  session_number: string | null;
  application_number: string | null;
  program_code: string | null;
  program_name: string | null;
  evaluation_method: string;
  status: "GENERATED" | "VALIDATED" | "NEEDS_COMPLEMENT";
  status_label: string;
  estimated_level: string;
  estimated_level_label: string;
  overall_score_percent: number | null;
  evaluable_score_percent: number | null;
  reliability_rate_percent: number;
  total_turns_count: number;
  reliable_turns_count: number;
  unreliable_turns_count: number;
  requires_human_review: boolean;
  criterion_scores: Array<{
    criterion_id: number;
    name: string;
    max_score: number;
    awarded_score: number | null;
    score_percent: number | null;
    rubric_level_label: string | null;
    observation: string;
  }>;
  turn_evaluations: Array<{
    question_order: number;
    topic: string | null;
    question_text: string;
    awarded_score: number | null;
    max_score: number;
    reliability_status: "RELIABLE" | "PARTIAL" | "UNRELIABLE";
    unreliable_reasons: string[];
    feedback: string;
  }>;
  strengths: string[];
  weaknesses: string[];
  unreliable_turns: Array<{
    question_order: number;
    topic: string | null;
    message: string;
  }>;
  warnings: string[];
  summary_text: string;
  reviewer_comment: string | null;
}

export async function startInteractiveInterview(
  token: string,
  data: {
    application_id?: number;
    total_questions?: number;
    generation_mode?: "BANK_ONLY" | "BANK_FIRST" | "LLM_GENERATED";
    use_llm?: boolean;
  },
): Promise<InteractiveInterviewDetail> {
  const res = await apiFetch(`${API}/interactive-interviews/start`, {
    method: "POST",
    headers: jsonHeaders(token),
    body: JSON.stringify(data),
  });
  if (!res.ok) throw new Error(await errorMessage(res, "Impossible de démarrer l'entretien interactif"));
  return res.json();
}

export async function submitInteractiveAnswer(
  token: string,
  sessionId: number,
  data: { answer_text?: string; skip?: boolean; use_llm?: boolean },
): Promise<InteractiveAnswerResult> {
  const res = await apiFetch(`${API}/interactive-interviews/${sessionId}/answer`, {
    method: "POST",
    headers: jsonHeaders(token),
    body: JSON.stringify(data),
  });
  if (!res.ok) throw new Error(await errorMessage(res, "Impossible d'enregistrer votre réponse"));
  return res.json();
}

export async function cancelInteractiveInterview(
  token: string,
  sessionId: number,
): Promise<InteractiveInterviewSessionSummary> {
  const res = await apiFetch(`${API}/interactive-interviews/${sessionId}/cancel`, {
    method: "POST",
    headers: authHeaders(token),
  });
  if (!res.ok) throw new Error(await errorMessage(res, "Impossible d'annuler l'entretien"));
  return res.json();
}

export async function getMyInteractiveInterviews(
  token: string,
): Promise<InteractiveInterviewSessionSummary[]> {
  const res = await apiFetch(`${API}/interactive-interviews/me`, { headers: authHeaders(token) });
  if (!res.ok) throw new Error(await errorMessage(res, "Impossible de charger vos entretiens interactifs"));
  return res.json();
}

export async function getInteractiveInterviewDetail(
  token: string,
  sessionId: number,
): Promise<InteractiveInterviewDetail> {
  const res = await apiFetch(`${API}/interactive-interviews/${sessionId}`, { headers: authHeaders(token) });
  if (!res.ok) throw new Error(await errorMessage(res, "Impossible de charger le détail de la session"));
  return res.json();
}

export async function listInteractiveInterviewsForReview(
  token: string,
): Promise<InteractiveInterviewSessionSummary[]> {
  const res = await apiFetch(`${API}/interactive-interviews`, { headers: authHeaders(token) });
  if (!res.ok) throw new Error(await errorMessage(res, "Impossible de charger les sessions d'entretien"));
  return res.json();
}

export async function evaluateInteractiveInterview(
  token: string,
  sessionId: number,
  options: { use_llm?: boolean; force_recompute?: boolean } = {},
): Promise<InterviewEvaluationReport> {
  const res = await apiFetch(`${API}/interactive-interviews/${sessionId}/evaluate`, {
    method: "POST",
    headers: jsonHeaders(token),
    body: JSON.stringify(options),
  });
  if (!res.ok) throw new Error(await errorMessage(res, "Impossible d'évaluer l'entretien"));
  return res.json();
}

export async function getInterviewEvaluationReport(
  token: string,
  sessionId: number,
): Promise<InterviewEvaluationReport> {
  const res = await apiFetch(`${API}/interactive-interviews/${sessionId}/report`, {
    headers: authHeaders(token),
  });
  if (!res.ok) throw new Error(await errorMessage(res, "Rapport d'évaluation introuvable"));
  return res.json();
}

export async function reviewInterviewEvaluationReport(
  token: string,
  sessionId: number,
  status: "VALIDATED" | "NEEDS_COMPLEMENT",
  reviewerComment?: string,
): Promise<InterviewEvaluationReport> {
  const res = await apiFetch(`${API}/interactive-interviews/${sessionId}/report/review`, {
    method: "POST",
    headers: jsonHeaders(token),
    body: JSON.stringify({ status, reviewer_comment: reviewerComment || undefined }),
  });
  if (!res.ok) throw new Error(await errorMessage(res, "Impossible de valider le rapport"));
  return res.json();
}

export async function listInterviewEvaluationReports(
  token: string,
): Promise<InterviewEvaluationReport[]> {
  const res = await apiFetch(`${API}/interactive-interviews/reports`, { headers: authHeaders(token) });
  if (!res.ok) throw new Error(await errorMessage(res, "Impossible de charger les rapports"));
  return res.json();
}

// -----------------------------------------------------------------------------
// 9. QCM d'orientation (modèle scikit-learn)
// -----------------------------------------------------------------------------

export interface QCMRecommendation {
  code: string;
  label: string;
  school: string;
  score_percent: number;
}

export interface QCMResult {
  submission_id: number;
  recommended_programs: QCMRecommendation[];
}

export async function submitQCM(
  data: {
    bac_section: string;
    bac_average: number;
    score_logique_code: number;
    score_business_finance: number;
    score_sante_biologie: number;
    score_creativite_design: number;
    score_ingenierie_meca_civil: number;
    budget_annuel: number;
    answers: Record<string, string>;
    session_id?: string;
  },
  token?: string,
): Promise<QCMResult> {
  const res = await apiFetch(`${API}/qcm/submit`, {
    method: "POST",
    headers: jsonHeaders(token),
    body: JSON.stringify(data),
  });
  if (!res.ok) throw new Error(await errorMessage(res, "Impossible d'envoyer le QCM"));
  return res.json();
}
