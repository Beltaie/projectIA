# Compose AI — Final Project Documentation

> Branch: `integration/compass-ai` (team baseline) · Date: 2026-12-06
> Audience: any developer or evaluator joining the project.
> Companion docs: [`RAG_GUIDE.fr.md`](RAG_GUIDE.fr.md) / [`en`](RAG_GUIDE.en.md) / [`ar`](RAG_GUIDE.ar.md) / [`zh`](RAG_GUIDE.zh.md), [`PROJECT_INTEGRATION_AND_SPRINT_GUIDE.md`](PROJECT_INTEGRATION_AND_SPRINT_GUIDE.md), handoff notes in `handoff-sprint2/`.

---

## 1. Global system architecture

Compose AI is a university assistant for Tunisian candidates: official-document Q&A in five languages (FR, Derja/Arabizi, AR, EN, ZH), an orientation questionnaire backed by a trained ML model, a program catalog, guest chat sessions, and authentication with roles.

```mermaid
flowchart LR
    subgraph FE["Frontend — Next.js 16 / React 19 (colleague's app, adapted)"]
        PAGES["/ , /qcm , /candidat , /admin"]
        CTX["AuthContext (JWT in localStorage)"]
        API["src/lib/api.ts — adaptation layer to /api contracts"]
        PAGES --> CTX --> API
    end

    subgraph BE["Backend — FastAPI + SQLAlchemy 2.0 (EK foundation)"]
        AUTH["/api/auth  register · login · me"]
        CAT["/api  institutions · programs · fees · conditions · deadlines"]
        CHAT["/api/chat  guest sessions · messages · claim"]
        DOCS["/api/documents  upload · versions · sync-jobs"]
        RAG["/api/rag  search · answer (grounded, multilingual)"]
        QCM["/api/qcm/submit  scikit-learn orientation model"]
        NORM["normalization v2 (Arabizi/Derja/entities)"]
        RETR["hybrid retrieval: BM25 + dense + RRF"]
        ANS["grounded answer generator + language detection"]
        QCMS["QCMOrientationService (joblib Pipeline)"]
    end

    subgraph DB["PostgreSQL 16 + pgvector (Docker, host port 5434)"]
        T1["users · institutions · programs · tuition_fees · admission_conditions · deadlines"]
        T2["chat_sessions · chat_messages"]
        T3["documents · document_versions · document_chunks · document_embeddings vector(1024) HNSW"]
        T4["quiz_submissions"]
    end

    API -->|JSON /api| AUTH & CAT & CHAT & DOCS & RAG & QCM
    RAG --> NORM --> RETR
    RAG --> ANS
    QCM --> QCMS
    AUTH & CAT & CHAT & DOCS & RETR & QCMS --> DB
```

Stack: Python 3.10, FastAPI, SQLAlchemy 2.0 (Mapped/mapped_column), Pydantic v2, PostgreSQL 16 + pgvector (HNSW cosine), Flyway migrations, pytest + TestClient; Node 22, Next.js 16.4.6 (App Router), React 19.3, Tailwind; scikit-learn 1.6.1 + joblib + pandas + xgboost for the QCM model; optional BGE-M3 (sentence-transformers) for real embeddings.

## 2. Detailed architecture by module

### 2.1 Authentication & roles (`api/routes/auth.py`, `services/auth_service.py`)
- `POST /api/auth/register` (candidate self-signup, `first_name`/`last_name`, optional bac profile) and `POST /api/auth/login` (JSON body) both return `TokenResponse {access_token, token_type, user}`; `GET /api/auth/me`.
- Passwords: PBKDF2-SHA256 100k iterations with per-user salt (`pbkdf2:sha256:100000$salt$hash`); seed accounts accept `secret123` via a dummy-hash branch.
- JWT HS256 hand-rolled (header/payload/signature, `exp` 24 h) with `sub`=user uuid and `role`; `get_current_user`, `get_optional_current_user`, `require_roles([...])`.
- Roles: `CANDIDAT`, `RESPONSABLE` (must carry `institution_id` — CHECK constraint `chk_responsable_institution`), `ADMINISTRATEUR`.

### 2.2 Catalog (`api/routes/catalog.py`)
- `GET /api/institutions`, `GET /api/programs` (filters `institution_id` id-or-code, `track`, `language`, `active_only`), `GET /api/programs/{id}` (detail with admission conditions, tuition fees + promotions, deadlines), plus `/programs/{id}/fees|admission-conditions|deadlines` with academic-year filter.
- One active version per document and per-program data are year-scoped (`academic_year`), sources tracked (`source` column) for auditability.

### 2.3 Guest chat & claim (`api/routes/chat.py`, `services/sessions.py`)
- `POST /api/chat/sessions` returns `{session_id, session_token, expires_at}`; the token is shown once (server stores only its hash) and must be sent as `X-Session-Token`.
- `GET/POST /api/chat/sessions/{id}/messages` (paged `MessagePage`); POST stores the **user** message only — assistant content is produced by the RAG layer (see 2.5) until ML plugs in an LLM.
- `POST /api/chat/sessions/{id}/claim` (SA-29) attaches a guest conversation to a logged-in candidate (idempotent for the owner, 403 for someone else's session).

### 2.4 Documents & vector sync — SA-39/43/47 (`api/routes/documents.py`, `services/document_extraction.py`, `services/chunking.py`, `services/sync_service.py`)
- Upload (PDF/DOCX, roles RESPONSABLE/ADMINISTRATEUR) creates `Document` + `DocumentVersion(v=1, is_active)` + a `SyncJob`; `POST /api/documents/sync-jobs/run` processes jobs: extraction (PyMuPDF / python-docx) → chunking (overlapping windows) → embeddings → rows in `document_chunks` + `document_embeddings` (`vector(1024)`, HNSW cosine index).
- Versioning: partial unique index guarantees a single active version per document; retrieval only reads active-version chunks, so superseded data never leaks (regression-tested).
- Migrations V3/V4 create the vector schema (`CREATE EXTENSION IF NOT EXISTS vector`, HNSW, partial unique index, composite FK, cascade triggers); V5 adds `quiz_submissions`.

### 2.5 RAG — SA-51/52/56 (`services/text_normalization.py`, `services/retrieval.py`, `services/answer_service.py`, `services/language_detect.py`)
- **Normalization v2**: Arabizi digit map applied only to mixed tokens (`9addech`→`قaddech`, `mta3`→`mtaع`), Derja/Arabic lexicon (~48 entries) → canonical FR/EN aliases, Tunisian months, drop-words, entity regex (institutions, programs, years, amounts). `expand_for_retrieval` appends aliases while **keeping original terms**, so exact-match and semantic signals coexist.
- **Retrieval**: Okapi BM25 (exact vocabulary: fees, codes, names) + dense cosine over pgvector (meaning/paraphrase) fused by Reciprocal Rank Fusion (k=60). `POST /api/rag/search` returns ranks (`bm25_rank`, `dense_rank`), scores, and `expanded_query` + `entities`.
- **Grounded answer** (`POST /api/rag/answer`): only chunks with a real lexical overlap (`bm25_rank`) may support an answer; otherwise the system **refuses** in the detected language. The answer is a verbatim assembly of ≤300-char sentence-cut snippets with numbered citations (document, institution, page) — groundedness is enforced by construction and re-verified by tests and the benchmark.
- **Language adaptation**: deterministic detection (Chinese/Arabic scripts, Arabizi digits + Derja markers, English stopword markers, default FR) localizes the wrapper (intro, "Sources", refusal) in fr/ar/en/zh; excerpts stay verbatim. Fluent same-language generation is the LLM swap point (see 6).
- **Embeddings**: `mock` provider (deterministic token-overlap, offline, used by tests/benchmarks by default) or real `BGE-M3` 1024-d via `EMBEDDING_PROVIDER=bge-m3`.

### 2.6 QCM orientation ML (`services/qcm_service.py`, `ai_models/`, `api/routes/qcm.py`)
- Colleague-trained scikit-learn `Pipeline` + `LabelEncoder` (joblib, requires scikit-learn==1.6.1). Features: `bac_section`, `moyenne_bac`, five interest scores, `budget_annuel`.
- `POST /api/qcm/submit` (optional auth; CANDIDAT-only when authenticated; guest-session checks 404/403/410) → `predict_proba` → top-3 programs with `score_percent`, persisted in `quiz_submissions`. Heuristic fallback (token-overlap with program profiles) if joblib/pandas are unavailable.

### 2.7 Frontend (`frontend/`, Next.js App Router)
- Pages: `/` (chat + catalog), `/qcm` (orientation questionnaire), `/candidat` (applications/interviews), `/admin` (catalog & application management); components `ChatBox`, `ProgramCatalog`, `AuthModal`, `SiteHeader`; `AuthContext` restores the JWT from localStorage and listens to `smartcampus:auth-expired`.
- `src/lib/api.ts` is the **only rewritten file**: it maps every UI call to EK contracts — JSON login/register, `X-Session-Token` handling, `/claim` instead of `/link`, catalog detail fan-out for fees/conditions, client-side accent-insensitive search, QCM passthrough, and the chat assistant bubble built from `POST /api/rag/answer`. Applications/interviews and admin PUT/DELETE point at future endpoints and raise explicit errors until delivered.

## 3. Sprint 1 — done vs remaining

| Area | Status | Owner |
|---|---|---|
| Auth JWT + roles + candidate profile | **Done** (tested) | EK |
| Catalog programs/fees/conditions/deadlines | **Done** (tested) | YE spec, EK impl |
| Guest chat sessions + claim (SA-29) | **Done** (tested) | EK |
| Improved frontend (Next.js) | **Done** (integrated + adapted) | colleague → EK |
| QCM ML model + endpoint | **Done** (integrated) | colleague → EK |
| LLM answer generation with sources | **Remaining** — swap point: `answer_service.grounded_answer` / `AnswerResponse` contract | ML |
| LLM model selection & justification | **Remaining** | ML |
| Architecture selection for agent layer | **Remaining** | YE |

## 4. Sprint 2 — done vs remaining

| Epic | Status | Owner |
|---|---|---|
| SA-39 document management & knowledge base | **Done** | EK |
| SA-43 document preparation for search | **Done** | EK |
| SA-47 PostgreSQL↔vector sync | **Done** | EK |
| SA-51 hybrid RAG retrieval + normalization + retrieval eval | **Done** | EK |
| SA-52 grounded answers (LLM-free, multilingual) | **Done** | EK |
| SA-56 RAG quality evaluation (retrieval + answers) | **Done** | EK |
| SA-59/60/64 agent orchestration | **Remaining** | YE |
| SA-68/69/73/77 candidate services (applications, equivalence, interviews) | **Remaining** — frontend already calls `/api/applications*`, `/api/interviews*` | WG |
| Admin program update/deactivate endpoints | **Remaining** | unassigned |
| LLM generation + LLM benchmark | **Remaining** | ML |

## 5. Docker & local execution

```bash
# Full stack (db 5434 + Flyway migrate + backend 8000 + frontend 3000)
docker compose up -d --build
docker compose ps                     # db healthy, backend/frontend Up

# Local, coexisting with Docker (alternate ports)
cd backend  && python -m uvicorn main:app --host 127.0.0.1 --port 8001
cd frontend && set NEXT_PUBLIC_API_URL=http://127.0.0.1:8001 && npx next dev -p 3001
```

- Host port **5434** for PostgreSQL because a native Windows PostgreSQL squats 5432; containers talk to `db:5432` internally. Test-suite DB: 5433 (`compose.local-test.yml`), with an automatic in-memory SQLite fallback when 5433 is down.
- Flyway: `migrate` runs in compose; use `-outOfOrder=true` for one-off runs because seeds V100/V101 land after V3–V5.
- Demo accounts (seed): `admin@smartcampus.tn`, `responsable.iit@smartcampus.tn`, `responsable.isb@smartcampus.tn` — password `secret123`.
- Windows traps: `NO_PROXY` containing `[::1]` breaks httpx (`export NO_PROXY="localhost,127.0.0.1,::1"`); preload `sentence_transformers` before any database import when using `bge-m3` (native DLL segfault after a failed psycopg connect); console needs UTF-8 (`sys.stdout.reconfigure(encoding="utf-8")`) for Arabic output.

## 6. Testing & benchmarks (all numbers from real runs)

- **Unit/API suite**: `cd backend && python -m pytest -q` → **91 passed** (auth, catalog reliability, chat, documents, full pipeline, retrieval, QCM, grounded answers, multilingual).
- **Retrieval benchmark**: `python -m eval.retrieval_benchmark` — configs dense-only / BM25-only / hybrid RRF / hybrid without normalization on a labeled multilingual corpus; metrics Recall@5, MRR, latency; includes a Tunisian-subset before/after-normalization section. Real BGE-M3 (GPU) run: dense 1.000/0.950/30 ms, BM25 1.000/0.925/3 ms, hybrid 1.000/0.925/29 ms; mock run: TN subset Recall@5 0.750→1.000, MRR 0.611→0.875 with normalization.
- **Answer benchmark**: `python -m eval.answer_benchmark` — 9 labeled queries (fr/tn/en + 3 unanswerable): **refusal_accuracy 1.0, citation_coverage 1.0, verbatim_groundedness 1.0**, ~15 ms avg; report in `backend/eval/answer_benchmark_report.json`.
- **Live end-to-end proof** (local stack): responsable login → PDF upload → `sync-jobs/run` → `9addech les frais mta3 GLID?` → verbatim answer cited « Tarifs GLID 2026 — IIT, p. 1 »; same query in EN/AR/FR/ZH wrappers verified; empty-KB queries refuse correctly.
- **Frontend**: `npx next build` compiles clean (TypeScript strict), 5 routes prerendered.

## 7. Onboarding a new developer (any PC)

1. `git clone <repo> && git checkout integration/compass-ai`
2. Install Python 3.10+, Node 22+, Docker Desktop.
3. `docker compose up -d --build` → open http://localhost:3000 (UI) and http://localhost:8000/docs (Swagger).
4. Backend dev loop: `pip install -r backend/requirements.txt`, `python -m pytest -q`, run uvicorn on 8001.
5. Frontend dev loop: `npm install`, `npm run dev` on 3001 with `NEXT_PUBLIC_API_URL=http://127.0.0.1:8001`.
6. Read `docs/RAG_GUIDE.<lang>.md` for the retrieval/answer pipeline and the LLM swap contract; read `handoff-sprint2/EK-vers-*.md` for per-teammate contracts and proofs.
7. Conventions: small commits on feature branches, tests after every step, never edit shared DB dimensions or another owner's contracts without approval, report passed/failed/untested honestly.

## 8. Remaining work & recommendations

1. **ML**: implement grounded LLM generation behind `AnswerResponse` (keep `citations`/`refused`), add tool calling over the stable tools (`rag_search`, `rag_answer`, `list_programs`, `program_fees`, `admission_conditions`, `deadlines`, `qcm_submit`), then run the LLM benchmark recipe in RAG_GUIDE §5 (groundedness, citation recall, refusal accuracy, language fidelity, p50/p95 latency, cost) against the extractive baseline (1.0/1.0/1.0).
2. **WG**: deliver `/api/applications` and `/api/interviews` matching the shapes already declared in `frontend/src/lib/api.ts`; the UI works unchanged once routes exist.
3. **YE**: agent orchestration on top of `/api/rag/*` and `/api/chat`; reuse guest-session tokens and claim flow.
4. **Admin**: add PUT/DELETE program endpoints (frontend raises explicit errors today).
5. **Hardening**: rate-limit guest sessions, add pgvector IVFFlat fallback for very large corpora, move JWT secret to env in production, CI job running pytest + both benchmarks on every merge.
6. **Data**: seed real official documents per institution so the production KB exercises the full pipeline (the demo PDF flow is proven end-to-end).
