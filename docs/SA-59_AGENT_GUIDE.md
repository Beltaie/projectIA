# SA-59: How the AI agent works (orchestration and orientation)

This guide is for the team. It explains what was built in Epic **SA-59** (SA-61, SA-62, SA-63, SA-65, SA-66, SA-67), how a message flows through the agent, and how the orientation feature picks programs. It does not cover tests.

For the formal "why this architecture" write-up, see [AGENT_ARCHITECTURE_DECISION.md](AGENT_ARCHITECTURE_DECISION.md).

---

## 1. The big picture in 30 seconds

The agent is a **receptionist**. It does not invent answers. It:

1. **Reads** the message: it detects the language, cleans the text, finds program codes and the candidate's profile.
2. **Decides** which tool(s) can answer: fees, conditions, deadlines, programs, documents (RAG), orientation or pre-registration.
3. **Checks** that this user is allowed to use that tool right now (the guard).
4. **Calls** the tool, which reads real data from PostgreSQL or the RAG corpus.
5. **Answers** with a template in the user's language, built **only** from what the tools returned, plus citations.

```mermaid
flowchart LR
    U[User message] --> N[1. Normalize<br/>language, entities, profile]
    N --> R[2. Route<br/>which tools?]
    R --> G{3. Guard<br/>allowed?}
    G -- no --> B[Polite refusal<br/>localized]
    G -- yes --> T[4. Tool call<br/>DB / RAG]
    T --> A[5. Templated answer<br/>+ citations]
```

**Why not let an LLM do everything?** Fees, deadlines and admission rules must be **exact**. A template filled with database values cannot hallucinate. The LLM is used only as an optional fallback for picking a tool, and never for writing the numbers.

---

## 2. Where the code lives

| File | Role | Task |
|---|---|---|
| `backend/api/routes/agent.py` | HTTP endpoints `/api/agent/ask`, `/confirm`, `/config` | SA-62, SA-63, SA-67 |
| `backend/services/agent_service.py` | **The orchestrator**: routing, memory, tool loop, answer | SA-61, SA-62 |
| `backend/services/agent_tools_service.py` | The tools: catalog queries, profile parsing, orientation scoring | SA-65, SA-66 |
| `backend/services/agent_guard_service.py` | Safety: permissions, rate limit, confirmation tokens | SA-63 |
| `backend/services/agent_config_service.py` | Tool configuration (enable/disable, roles, limits) | SA-67 |
| `backend/services/agent_messages.py` | All answer sentences in **fr / en / ar** | SA-62 |
| `backend/models/agent.py` | Tables: tool config, pending confirmations, conversation state | all |
| `backend/schemas/agent.py` | Request/response shapes (Pydantic) | all |
| `backend/bd/migrations/V14__agent_tool_config.sql` | Tool config + pending confirmations tables | SA-63, SA-67 |
| `backend/bd/migrations/V15__agent_conversation_state.sql` | Conversation memory table | SA-66 |

### What already existed and was reused

The agent is built **on top of** the existing project and does not duplicate it:

| Existing piece | Used for |
|---|---|
| `services/language_detect.detect_language` | Choosing the answer language |
| `services/text_normalization` (`expand_for_retrieval`, `extract_entities`) | Understanding arabizi/derja, finding program codes, institutions and years |
| `services/answer_service.grounded_answer` | The `rag_answer` tool (regulations, brochures…) |
| `services/llm_service` (Ollama) | Optional LLM router only |
| `models/catalog` (Program, fees, conditions, deadlines) | All catalog tools and orientation |
| `models/application.Application` | Pre-registration (same table as the normal application flow) |
| `services/auth_service` (JWT, `require_roles`) | Who is calling, and which role they have |
| `core/errors.AppError` | Consistent error responses |

---

## 3. The endpoints

| Method | URL | Who | What |
|---|---|---|---|
| POST | `/api/agent/ask` | Everyone (guest or logged in) | Ask the agent something |
| POST | `/api/agent/confirm` | `CANDIDAT` only | Confirm or cancel a pending action (pre-registration) |
| GET | `/api/agent/config` | `RESPONSABLE`, `ADMINISTRATEUR` | List the tools and their settings |
| PUT | `/api/agent/config` | `RESPONSABLE`, `ADMINISTRATEUR` | Enable/disable tools, change roles and limits |

### `/ask` request
```json
{
  "query": "Quels sont les frais de LIC-INFO-FR ?",
  "session_id": "optional-guest-session-id",
  "institution_id": null,
  "profile": null,
  "use_llm": false
}
```

### `/ask` response (main fields)
| Field | Meaning |
|---|---|
| `answer` | The text to show the user |
| `intent` | The first tool chosen (e.g. `catalog_fees`) |
| `language` | Detected language (`fr`, `en`, `ar`…) |
| `tool_calls` | Trace of every tool: `executed`, `blocked`, `rate_limited`, `needs_confirmation` |
| `citations` | Where the info came from (catalog row or RAG document + page) |
| `needs_clarification` / `missing_profile_fields` | The agent is asking a follow-up question |
| `recommendations` | Orientation results (top 3) |
| `pending_confirmation` | A token to confirm a pre-registration |
| `profile` | What the agent knows about the candidate so far (orientation turns) |

---

## 4. Orchestration step by step (`orchestrate_agent_turn`)

```mermaid
flowchart TD
    A[POST /api/agent/ask] --> B[Who is it?<br/>user:id / guest:session / guest-ip]
    B --> C[detect_language + expand_for_retrieval<br/>+ extract_entities + normalize]
    C --> D[find_program_codes<br/>LIC-INFO-FR, full names…]
    C --> E[Load memory<br/>stored profile + awaiting]
    E --> F[merge profiles<br/>stored < message < form]
    D --> G[_detect_intents<br/>regex on whole words]
    F --> G
    G --> H{any intent?}
    H -- no, use_llm=true --> I[LLM picks ONE<br/>read-only tool]
    H -- still none --> J[default: catalog_programs<br/>or rag_answer]
    H -- yes --> K
    I --> K
    J --> K
    K[For each tool] --> L{Guard}
    L -- blocked --> M[localized refusal]
    L -- ok --> N[run tool]
    N --> O[append text + citations]
    M --> P
    O --> P[Save memory if orientation used]
    P --> Q[Response]
```

### 4.1 Who is the caller? (session key)
- Logged in: `user:<id>`
- Guest with a `session_id` (or `X-Session-Token` header): `guest:<session>`
- Guest with nothing: `guest-ip:<ip>`. This key is used for rate limiting only, and **no memory** is kept, so two strangers behind the same IP never share a profile.

### 4.2 Understanding the text
- `normalize_for_matching` puts the text in lowercase, removes accents and turns punctuation into spaces. "Frais d'inscription ?" becomes `frais d inscription`.
- `expand_for_retrieval` (existing) adds French equivalents for derja/arabizi, for example `9addech` → "combien".
- `find_program_codes` finds programs by **code** (`LIC-INFO-FR`, hyphens included) **or by full name**.

### 4.3 Routing (level 1: deterministic)
`_detect_intents` checks lists of **whole-word** regex patterns:

| Intent / tool | Triggered by (examples) |
|---|---|
| `catalog_fees` | frais, prix, tarif, combien, fees, 9addech, قداش |
| `catalog_conditions` | conditions, admission, prérequis, quel diplôme, شروط |
| `catalog_deadlines` | date limite, calendrier, rentrée, quand… s'inscrire, deadline |
| `catalog_programs` | formations, filières, licences, masters (only if nothing else matched) |
| `rag_answer` | règlement, rattrapage, stage, examens, logement… |
| `orientation_recommend` | orientation, conseil, recommande, "quelle filière choisir" |
| `pre_register` | **wanting** to apply: "je veux m'inscrire", "inscris-moi", "nheb nsajel" |

Rules worth knowing:
- **Whole words only.** Matching uses `\b…\b`, so "j'**ai**" does not trigger "IA" and "**dev**enir" does not trigger "dev".
- **"How to apply" ≠ "apply".** "Comment s'inscrire ?" is a question. It goes to `catalog_conditions` (if a program is named) plus `rag_answer`, and **never** to `pre_register`.
- **"Combien de temps / de places"** does not count as a fees question.
- **One message can trigger several tools.** "frais et conditions de LIC-INFO-FR" answers both.

### 4.4 Routing (level 2: optional LLM)
Only if **no** rule matched **and** the request has `use_llm: true`:
- The local LLM (Ollama) gets the list of tools **this user is allowed to use**, minus every tool that modifies data.
- It must reply with one tool name. Anything else is ignored.
- If Ollama is down, nothing breaks: the agent falls back to `catalog_programs` or `rag_answer`.

> **Key safety rule:** an LLM guess can **never** create a pre-registration.

### 4.5 The guard (SA-63)
Every tool call passes through `check_tool_permission_and_rate` first:

```mermaid
flowchart LR
    S[Tool call] --> G1{Enabled?}
    G1 -- no --> X1[tool_disabled]
    G1 -- yes --> G2{Needs login<br/>and is guest?}
    G2 -- yes --> X2[auth_required]
    G2 -- no --> G3{Role allowed?}
    G3 -- no --> X3[role_forbidden]
    G3 -- yes --> G4{Max calls in 5 min?}
    G4 -- over --> X4[rate_limited]
    G4 -- ok --> G5{Same question 4x<br/>in 60 s?}
    G5 -- yes --> X5[repetitive]
    G5 -- no --> RUN[RUN tool]
```

Each refusal reason is turned into a polite sentence in the user's language (`agent_messages.py`, keys `guard_<reason>`).

> Note: the rate-limit counters live **in memory**. They reset when the server restarts and are not shared between workers. That is fine for our single-instance deployment.

### 4.6 The answer
Each tool adds one block of text, built from templates in `agent_messages.py` (fr/en/ar; other languages fall back to English), plus **citations**. The blocks are joined together. No free-form LLM text is ever added to catalog answers.

---

## 5. The tools (SA-65)

| Tool | Reads | Default access | Limit / 5 min |
|---|---|---|---|
| `catalog_programs` | Programs + institution | everyone | 30 |
| `catalog_fees` | Tuition fees + promotions | everyone | 30 |
| `catalog_conditions` | Admission conditions (diploma, min average) | everyone | 30 |
| `catalog_deadlines` | Admission deadlines | everyone | 30 |
| `rag_answer` | Official documents via the existing RAG | everyone | 25 |
| `orientation_recommend` | Programs + conditions + fees | everyone | 20 |
| `pre_register` | **Writes** an `Application` | `CANDIDAT` only, login + confirmation | 5 |

These defaults are seeded by migration **V14**. If a row is missing, it is also created automatically on first use.

---

## 6. Pre-registration: the two-step safety (SA-63)

The agent **never** writes data straight away. It prepares the action, and the candidate has to confirm it.

```mermaid
sequenceDiagram
    participant C as Candidate
    participant A as /api/agent/ask
    participant G as Guard
    participant DB as Database
    C->>A: "Je veux m'inscrire en LIC-INFO-FR"
    A->>G: pre_register allowed? (logged in, CANDIDAT)
    G-->>A: ok
    A->>DB: save PENDING confirmation (token, 15 min)
    A-->>C: summary + confirmation_token
    C->>A: POST /api/agent/confirm {token, "confirm"}
    A->>DB: lock token, re-check tool still allowed
    A->>DB: create Application (or return the existing one)
    A-->>C: "Préinscription confirmée : APP-2027-XXXXXX"
```

Protections:
- A guest asking to apply is told to log in (`auth_required`).
- No program named: the agent asks which one and lists available codes.
- The token **expires after 15 min**, **belongs to one user**, and **works once** (a second use returns 409).
- If an admin **disabled** the tool between the two steps, the confirm is refused (403).
- If the candidate already has an application for that program and year, the existing one is returned and no duplicate is created.
- An admin **cannot** set `requires_confirmation=false` on `pre_register`, or open it to guests (400).

---

## 7. Orientation (SA-66)

### 7.1 What it does
The agent recommends the **top 3 programs** for a candidate. Each recommendation comes with **reasons** and **warnings**, and every one of them is based on published catalog data. There is no made-up "AI score".

### 7.2 What the agent needs to know
Required (the agent asks for whatever is missing):

| Field | Example from text |
|---|---|
| `diplome` | "j'ai le bac", "titulaire d'une licence", "bac+3" |
| `niveau` / `moyenne` | "moyenne 14", "14/20", "L2" |
| `domaine` | informatique, gestion, ingénierie, santé, droit, design |
| `objectifs` | "devenir ingénieur", "poursuivre en master", "travailler" |

Optional, but they improve the ranking: `budget_annuel` ("budget 5000 TND"), `langue_formation` (français / anglais), `institution_code`.

The profile can come from **three places**, merged in this order (later wins):

```
stored memory  <  what this message says  <  the explicit "profile" form field
```

### 7.3 Multi-turn memory
The partial profile is saved in `agent_conversation_states` (migration **V15**) for **2 hours** per conversation.

```mermaid
sequenceDiagram
    participant C as Candidate
    participant Ag as Agent
    participant M as Memory
    C->>Ag: "Je veux une orientation"
    Ag->>M: profile = {} → awaiting = orientation
    Ag-->>C: "Il me manque : diplôme, niveau, domaine, objectifs"
    C->>Ag: "J'ai le bac avec 14 de moyenne"
    Ag->>M: profile = {bac, 14} → still awaiting
    Ag-->>C: "Il me manque : domaine, objectifs"
    C->>Ag: "J'aime l'informatique, je veux devenir ingénieur"
    Ag->>M: profile complete → awaiting cleared
    Ag-->>C: Top 3 programs + reasons + warnings
```

The agent switches to orientation when:
- the message asks for it ("orientation", "conseille-moi"…), or
- a `profile` object is sent, or
- the agent asked for missing info last turn **and** this message contains profile hints, or
- the message matches no other intent but describes at least 2 profile fields.

### 7.4 How programs are scored (`evaluate_orientation_profile`)
For each active program, points are added or removed:

| Criterion | Effect |
|---|---|
| Teaching language matches preference | **+2** (mismatch **−2**) |
| Program text matches the field of interest | **+3** |
| Goal "ingénieur" and track `INGENIEUR` | **+2** |
| Goal "ingénieur" and track `PREPA` | **+1.5** |
| Goal "licence" and track `LICENCE` | **+2** |
| Diploma ≥ required diploma | **+1.5** |
| Diploma too low | **−4** and **not eligible** |
| Average ≥ published minimum | **+1** |
| Average too low | **−1.5** (not eligible if the minimum is strict, i.e. not just "recommandée") |
| Annual fee within budget | **+2** (over budget **−1.5**) |

Diploma levels: **Bac = 1, Prépa = 2, Licence = 3, Master = 4**. A requirement like "Prépa ou Licence" accepts the **lowest** level listed.

**Ranking:** eligible programs first, then by score. The top 3 are returned. A non-eligible program can still appear, marked `[Non éligible en l'état]`, so the candidate can see why it doesn't fit.

### 7.5 Example result (shape)
```json
{
  "program_code": "LIC-INFO-FR",
  "institution_code": "IIT",
  "track": "LICENCE",
  "annual_fee_tnd": 3500,
  "eligible": true,
  "match_score": 6.5,
  "reasons": ["Adéquation avec votre domaine (Informatique & Génie Logiciel)", "Diplôme compatible avec le prérequis (Baccalauréat)", "..."],
  "warnings": []
}
```

### 7.6 Why rules and not the ML model here?
- Every reason can be **explained and checked** against the catalog. This matters for a jury and for candidates.
- The rules use the **real** catalog, so a new program is recommended immediately, with no retraining.
- The QCM ML model (`/api/qcm/submit`) still exists as a **separate** feature. The agent does not depend on it.

---

## 8. Tool configuration (SA-67)

`GET /api/agent/config` returns every tool with its settings. `PUT` changes them:

```json
{
  "tools": [
    { "tool_name": "catalog_fees", "is_enabled": false },
    { "tool_name": "rag_answer", "max_calls_per_session": 10, "allowed_roles": ["CANDIDAT", "ADMINISTRATEUR"] }
  ]
}
```

- Changes apply **immediately**. The guard reads the config on every call.
- Safety checks refuse unsafe settings (400): removing confirmation from `pre_register`, or giving guests access to a login-only tool.
- **Open point:** the config is **global**, so a `RESPONSABLE` changes it for all institutions. We could restrict it to `ADMINISTRATEUR`, or make it per institution, later.

---

## 9. Try it yourself (Swagger: `http://localhost:8000/docs`)

| You send to `/api/agent/ask` | You should see |
|---|---|
| `{"query": "Quels sont les frais de LIC-INFO-FR ?"}` | `intent: catalog_fees`, amount in TND, citation |
| `{"query": "9addech el frais mta3 LIC-INFO-FR"}` | Same fees, answer language `ar` |
| `{"query": "What are the admission requirements for LIC-INFO-FR?"}` | `catalog_conditions`, answer in English |
| `{"query": "Comment s'inscrire en LIC-INFO-FR ?"}` | Conditions + RAG, **no** `pending_confirmation` |
| `{"query": "Je veux m'inscrire en LIC-INFO-FR"}` (guest) | `blocked`, `auth_required` |
| same, logged in as candidate | `pending_confirmation.confirmation_token` → then `/confirm` |
| 3-turn orientation (section 7.3) with the same `session_id` | Questions, then the top 3 |

---

## 10. Known limits

- The **frontend does not call `/api/agent` yet**. The backend is ready.
- Rate-limit counters are in memory (per process).
- Profile extraction from text is rule-based, so unusual phrasing can be missed. The agent then asks for the missing field instead of guessing.
- Tool config is global (see section 8).
