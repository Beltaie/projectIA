// =============================================================================
// Couche d'adaptation API — intégration Compass AI (branche integration/compass-ai)
//
// Ce fichier conserve EXACTEMENT les exports attendus par les composants
// Next.js (ChatBox, ProgramCatalog, AuthModal, pages admin/candidat/qcm) mais
// les traduit vers les contrats du backend EK (préfixe /api) :
//   Auth  : POST /api/auth/login|register (JSON) -> TokenResponse{access_token,user}
//   Chat  : sessions invitées avec header X-Session-Token ; POST messages ne
//           stocke que le message utilisateur -> la bulle "assistant" est
//           construite côté client à partir de POST /api/rag/search (affichage
//           documentaire avec citations, en attendant la génération LLM de ML).
//   Catalogue : GET /api/programs (+ détails /api/programs/{id} pour frais et
//           conditions d'admission) -> format Program attendu par l'UI.
//   QCM   : POST /api/qcm/submit (modèle scikit-learn intégré).
//   Applications / entretiens : /api/applications, /api/interviews — endpoints
//           prévus (epics WG Sprint 2, pas encore livrés dans ce backend).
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
    const body = await response.json();
    return body.detail || body.message || fallback;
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

export interface Program {
  id: number;
  school: string;
  cycle: string;
  name: string;
  duration_years: number;
  tuition_fee_tnd: number;
  admission_conditions: string;
  description?: string;
  is_active: boolean;
}

export interface ChatMessage {
  id: number;
  session_id: string;
  sender: "user" | "assistant";
  content: string;
  created_at: string;
}

export interface ChatSession {
  id: string;
  user_id: string | null;
  created_at: string;
}

export interface User {
  id: string;
  email: string;
  full_name: string;
  role: string;
  created_at: string;
}

// --- Backend UserOut -> UI User ---------------------------------------------
interface BackendUser {
  id: string;
  email: string;
  role: string;
  first_name: string;
  last_name: string;
  created_at: string;
}

function mapUser(user: BackendUser): User {
  return {
    id: user.id,
    email: user.email,
    full_name: `${user.first_name} ${user.last_name}`.trim(),
    role: (user.role || "").toLowerCase(),
    created_at: user.created_at,
  };
}

// --- Backend ProgramDetailOut -> UI Program ----------------------------------
const CYCLE_LABELS: Record<string, string> = {
  INGENIEUR: "Ingénieur",
  LICENCE: "Licence",
  PREPA: "Prépa",
  MASTER: "Master",
};

interface BackendProgramDetail {
  id: number;
  code: string;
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
    school: detail.institution_code || "",
    cycle: CYCLE_LABELS[detail.track?.toUpperCase()] || detail.track,
    name: detail.name_fr,
    duration_years: detail.duration_years ?? 3,
    tuition_fee_tnd: fees[0]?.amount ?? 0,
    admission_conditions:
      (detail.admission_conditions || []).map((c) => c.condition_fr).join(" • ") || "—",
    description: detail.description_fr || undefined,
    is_active: detail.is_active,
  };
}

function stripAccents(value: string): string {
  return value.normalize("NFD").replace(/[\u0300-\u036f]/g, "");
}

// 1. Catalogue Formations (IIT / ISB)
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
    headers: token ? { Authorization: `Bearer ${token}` } : undefined,
  });
  if (!res.ok) throw new Error(await errorMessage(res, "Erreur lors du chargement des formations"));
  const summaries: { id: number }[] = await res.json();

  const details = await Promise.all(
    summaries.map(async (summary) => {
      const detailRes = await apiFetch(`${API}/programs/${summary.id}`, {
        headers: token ? { Authorization: `Bearer ${token}` } : undefined,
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
        `${p.name} ${p.school} ${p.cycle} ${p.description || ""} ${p.admission_conditions}`.toLowerCase(),
      ).includes(needle),
    );
  }
  return programs;
}

// 2. Chat & Sessions Visiteurs
export async function createChatSession(): Promise<ChatSession> {
  const res = await apiFetch(`${API}/chat/sessions`, { method: "POST" });
  if (!res.ok) throw new Error("Impossible de créer une session");
  const body = await res.json(); // { session_id, session_token, expires_at }
  localStorage.setItem(
    `smartcampus_session_token:${body.session_id}`,
    body.session_token as string,
  );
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

export async function getSessionMessages(
  sessionId: string,
  token?: string,
): Promise<ChatMessage[]> {
  const res = await apiFetch(`${API}/chat/sessions/${sessionId}/messages?size=100`, {
    headers: sessionHeaders(sessionId, token) as HeadersInit,
  });
  if (!res.ok) throw new Error("Impossible de charger l'historique");
  const page = await res.json(); // MessagePage { items, page, size, total }
  return (page.items as BackendMessage[]).map((m) => mapMessage(sessionId, m));
}

interface RagResult {
  document_title: string;
  institution_code: string;
  content: string;
  page_number: number | null;
  score: number;
}

async function ragAnswer(question: string, token?: string): Promise<string> {
  const res = await apiFetch(`${API}/rag/search`, {
    method: "POST",
    headers: jsonHeaders(token),
    body: JSON.stringify({ query: question, limit: 3 }),
  });
  if (!res.ok) {
    return "Je n'ai pas pu interroger la base documentaire pour le moment. Réessaie dans un instant.";
  }
  const body = await res.json();
  const results: RagResult[] = body.results || [];
  if (results.length === 0) {
    return "Je n'ai pas encore d'information fiable sur cette question dans la base documentaire. (Réponse générative LLM à venir — intégration ML en cours.)";
  }
  const citations = results
    .map(
      (r, i) =>
        `${i + 1}. « ${r.content.trim()} »\n   — ${r.document_title}${
          r.page_number ? `, p. ${r.page_number}` : ""
        } (${r.institution_code})`,
    )
    .join("\n\n");
  return `Voici les extraits documentaires les plus pertinents :\n\n${citations}\n\n(Réponse construite par recherche hybride BGE-M3 + BM25 avec citations — la génération de réponse par LLM sera ajoutée par l'équipe ML.)`;
}

export async function sendChatMessage(
  sessionId: string,
  content: string,
  token?: string,
): Promise<{ user_message: ChatMessage; assistant_message: ChatMessage }> {
  const res = await apiFetch(`${API}/chat/sessions/${sessionId}/messages`, {
    method: "POST",
    headers: sessionHeaders(sessionId, token) as HeadersInit,
    body: JSON.stringify({ content }),
  });
  if (!res.ok) throw new Error("Erreur lors de l'envoi du message");
  const stored = (await res.json()) as BackendMessage;
  const user_message = mapMessage(sessionId, stored);

  const assistantText = await ragAnswer(content, token);
  const assistant_message: ChatMessage = {
    id: -Date.now(),
    session_id: sessionId,
    sender: "assistant",
    content: assistantText,
    created_at: new Date().toISOString(),
  };
  return { user_message, assistant_message };
}

export async function linkSessionToUser(sessionId: string, token: string): Promise<ChatSession> {
  const res = await apiFetch(`${API}/chat/sessions/${sessionId}/claim`, {
    method: "POST",
    headers: sessionHeaders(sessionId, token) as HeadersInit,
  });
  if (!res.ok) throw new Error("Impossible de lier la session");
  const body = await res.json(); // SessionClaimed
  return {
    id: String(body.session_id),
    user_id: body.claimed_by_user_id,
    created_at: body.claimed_at,
  };
}

// 3. Authentification (Register, Login JWT, Me)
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
  if (!res.ok) {
    throw new Error(await errorMessage(res, "Erreur d'inscription"));
  }
  const body = await res.json(); // TokenResponse { access_token, user }
  return mapUser(body.user as BackendUser);
}

export async function loginUser(email: string, password: string): Promise<{ access_token: string }> {
  const res = await apiFetch(`${API}/auth/login`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ email, password }),
  });
  if (!res.ok) {
    throw new Error(await errorMessage(res, "Email ou mot de passe incorrect"));
  }
  return res.json(); // { access_token, token_type, user }
}

export async function getMe(token: string): Promise<User> {
  const res = await apiFetch(`${API}/auth/me`, {
    headers: { Authorization: `Bearer ${token}` },
  });
  if (!res.ok) throw new Error(await errorMessage(res, "Session expirée"));
  return mapUser((await res.json()) as BackendUser);
}

export type ApplicationType = "preinscription" | "equivalence";
export type ApplicationStatus = "en_attente" | "en_cours" | "acceptee" | "refusee";
export type InterviewMode = "en_ligne" | "presentiel";
export type InterviewStatus = "planifie" | "termine" | "annule";

export interface Application {
  id: number;
  user_id: string;
  program_id: number;
  application_type: ApplicationType;
  bac_section: string | null;
  bac_average: number | null;
  status: ApplicationStatus;
  notes: string | null;
  created_at: string;
  program: Program;
}

export interface Interview {
  id: number;
  application_id: number;
  interviewer_id: string | null;
  scheduled_at: string;
  mode: InterviewMode;
  status: InterviewStatus;
  result_notes: string | null;
}

export interface QCMResult {
  submission_id: number;
  recommended_programs: QCMRecommendation[];
}

export interface QCMRecommendation {
  code: string;
  label: string;
  school: string;
  score_percent: number;
}

// --- Administration du catalogue ---------------------------------------------
// Le backend intégré expose POST /api/programs (création, rôle ADMINISTRATEUR).
// Les modifications/désactivations de formations ne sont pas encore fournies
// (epic admin restant) : les fonctions ci-dessous lèvent une erreur explicite.

export async function createProgram(
  token: string,
  data: Omit<Program, "id" | "is_active">,
): Promise<Program> {
  const instRes = await apiFetch(`${API}/institutions`, {
    headers: { Authorization: `Bearer ${token}` },
  });
  if (!instRes.ok) throw new Error("Impossible de charger les institutions");
  const institutions: { id: number; code: string }[] = await instRes.json();
  const institution = institutions.find(
    (i) => i.code.toUpperCase() === (data.school || "").toUpperCase(),
  );
  if (!institution) throw new Error(`Institution inconnue : ${data.school}`);

  const track = stripAccents(data.cycle || "").toUpperCase();
  const code = stripAccents(data.name)
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "_")
    .replace(/^_+|_+$/g, "")
    .toUpperCase()
    .slice(0, 40);

  const res = await apiFetch(`${API}/programs/`, {
    method: "POST",
    headers: jsonHeaders(token),
    body: JSON.stringify({
      institution_id: institution.id,
      code: `${code}_${Date.now() % 10000}`,
      name_fr: data.name,
      track,
      duration_years: data.duration_years,
      language_of_instruction: "FR",
      description_fr: data.description || null,
    }),
  });
  if (!res.ok) throw new Error(await errorMessage(res, "Impossible de créer la formation"));
  const created = await res.json();
  const detailRes = await apiFetch(`${API}/programs/${created.id}`, {
    headers: { Authorization: `Bearer ${token}` },
  });
  if (detailRes.ok) return mapProgram((await detailRes.json()) as BackendProgramDetail);
  return { ...data, id: created.id, is_active: true };
}

export async function updateProgram(
  _token: string,
  _programId: number,
  _data: Partial<Omit<Program, "id" | "is_active">>,
): Promise<Program> {
  throw new Error(
    "La modification d'une formation n'est pas encore disponible dans le backend intégré (endpoint admin à livrer).",
  );
}

export async function deactivateProgram(_token: string, _programId: number): Promise<Program> {
  throw new Error(
    "La désactivation d'une formation n'est pas encore disponible dans le backend intégré (endpoint admin à livrer).",
  );
}

// --- Candidatures & entretiens ------------------------------------------------
// Endpoints prévus du backend (/api/applications, /api/interviews) : ils seront
// livrés par WG (epics services candidat Sprint 2). Les appels échoueront avec
// un message clair tant que ces routes n'existent pas.

export async function createApplication(
  token: string,
  data: {
    program_id: number;
    application_type: ApplicationType;
    bac_section?: string;
    bac_average?: number;
    notes?: string;
  },
): Promise<Application> {
  const res = await apiFetch(`${API}/applications/`, {
    method: "POST",
    headers: jsonHeaders(token),
    body: JSON.stringify(data),
  });
  if (!res.ok) throw new Error(await errorMessage(res, "Impossible de soumettre la candidature"));
  return res.json();
}

export async function getMyApplications(token: string): Promise<Application[]> {
  const res = await apiFetch(`${API}/applications/me`, {
    headers: { Authorization: `Bearer ${token}` },
  });
  if (!res.ok) throw new Error(await errorMessage(res, "Impossible de charger les candidatures"));
  return res.json();
}

export async function getApplications(token: string): Promise<Application[]> {
  const res = await apiFetch(`${API}/applications/`, {
    headers: { Authorization: `Bearer ${token}` },
  });
  if (!res.ok) throw new Error(await errorMessage(res, "Impossible de charger les candidatures"));
  return res.json();
}

export async function updateApplicationStatus(
  token: string,
  applicationId: number,
  status: ApplicationStatus,
  notes?: string,
): Promise<Application> {
  const res = await apiFetch(`${API}/applications/${applicationId}/status`, {
    method: "PATCH",
    headers: jsonHeaders(token),
    body: JSON.stringify({ status, notes }),
  });
  if (!res.ok) throw new Error(await errorMessage(res, "Impossible de mettre à jour le statut"));
  return res.json();
}

export async function createInterview(
  token: string,
  data: {
    application_id: number;
    scheduled_at: string;
    mode: InterviewMode;
  },
): Promise<Interview> {
  const res = await apiFetch(`${API}/interviews/`, {
    method: "POST",
    headers: jsonHeaders(token),
    body: JSON.stringify(data),
  });
  if (!res.ok) throw new Error(await errorMessage(res, "Impossible de planifier l'entretien"));
  return res.json();
}

export async function getMyInterviews(token: string): Promise<Interview[]> {
  const res = await apiFetch(`${API}/interviews/me`, {
    headers: { Authorization: `Bearer ${token}` },
  });
  if (!res.ok) throw new Error(await errorMessage(res, "Impossible de charger les entretiens"));
  return res.json();
}

export async function updateInterview(
  token: string,
  interviewId: number,
  data: {
    scheduled_at?: string;
    mode?: InterviewMode;
    status?: InterviewStatus;
    result_notes?: string;
    interviewer_id?: string;
  },
): Promise<Interview> {
  const res = await apiFetch(`${API}/interviews/${interviewId}`, {
    method: "PATCH",
    headers: jsonHeaders(token),
    body: JSON.stringify(data),
  });
  if (!res.ok) throw new Error(await errorMessage(res, "Impossible de modifier l'entretien"));
  return res.json();
}

// 4. QCM d'orientation (modèle scikit-learn intégré au backend EK)
export async function submitQCM(data: {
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
}, token?: string): Promise<QCMResult> {
  const res = await apiFetch(`${API}/qcm/submit`, {
    method: "POST",
    headers: jsonHeaders(token),
    body: JSON.stringify(data),
  });
  if (!res.ok) throw new Error(await errorMessage(res, "Impossible d'envoyer le QCM"));
  return res.json();
}
