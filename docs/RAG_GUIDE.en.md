# RAG Guide — Compose AI (English version)

> Branch: `integration/compass-ai` · Backend: `backend/` (FastAPI + SQLAlchemy 2.0 + PostgreSQL/pgvector)
> Scope: SA-39 documents, SA-43 preparation, SA-47 PostgreSQL↔vector sync, SA-51 hybrid retrieval, SA-52 grounded answers, SA-56 evaluation.

## 1. Overview

The RAG answers candidate questions (French, Tunisian Derja/Arabizi, Arabic, English, Chinese) **only from official documents** uploaded by institution managers. No source, no answer; no paraphrased excerpts: answers are **verbatim** assemblies of retrieved passages with citations (document, institution, page).

| Component | File | Role |
|---|---|---|
| Upload & versions | `backend/api/routes/documents.py` | PDF/DOCX, versions (single active, partial unique index), SyncJob |
| Extraction | `backend/services/document_extraction.py` | PyMuPDF / python-docx → pages |
| Chunking | `backend/services/chunking.py` | pages → overlapping chunks |
| Embeddings | `backend/services/embedding_service.py` | `mock` (deterministic, offline) or `bge-m3` (1024 dims, `EMBEDDING_PROVIDER=bge-m3`) |
| PG↔vector sync | `backend/services/sync_service.py` + `POST /api/documents/sync-jobs/run` | chunks + embeddings into `document_chunks`/`document_embeddings` (vector(1024), HNSW cosine) |
| Normalization v2 | `backend/services/text_normalization.py` | Arabizi (`9addech`→`قaddech`), Derja lexicon → FR/EN aliases, Tunisian months, entities (GLID, IIT…), `expand_for_retrieval` (originals **kept** + aliases) |
| Hybrid retrieval | `backend/services/retrieval.py` | Okapi BM25 + dense cosine + RRF (k=60) |
| Grounded answer | `backend/services/answer_service.py` | verbatim excerpts + citations + **refusal** when nothing supports; localized wrapper (fr/ar/en/zh) via `services/language_detect.py` |
| Evaluation | `backend/eval/retrieval_benchmark.py`, `backend/eval/answer_benchmark.py` | Recall@5, MRR, latency; refusal_accuracy, citation_coverage, verbatim_groundedness |

## 2. Global architecture

```mermaid
flowchart LR
    Q[Candidate query fr/derja/ar/en/zh] --> N[Normalization v2 + expansion]
    N --> B[Okapi BM25]
    N --> D[Dense cosine pgvector 1024d HNSW]
    B --> R[RRF k=60]
    D --> R
    R --> G{Supporting passage? bm25_rank}
    G -- no --> REF[Refusal in detected language]
    G -- yes --> A[Verbatim assembly + citations]
    A --> LANG[Localized wrapper fr/ar/en/zh]
    LANG --> OUT[AnswerResponse answer+language+confidence+citations]
    UP[Manager PDF/DOCX upload] --> EX[Extraction] --> CH[Chunking] --> EM[Embeddings mock/BGE-M3] --> DB[(document_chunks + document_embeddings)]
    DB --> B
    DB --> D
```

## 3. How the pieces connect for reliability

1. **Normalization → retrieval**: `expand_for_retrieval("9addech les frais mta3 GLID?")` yields `قaddech les frais mtaع glid? combien frais tarif montant prix fee tuition scolarité` — originals kept (exact BM25 + entity GLID), aliases cover document vocabulary. Measured: Tunisian-subset Recall@5 0.750→1.000 (mock), MRR 0.861→0.875 (real BGE-M3).
2. **BM25 + dense → RRF**: BM25 owns exact vocabulary (fees, codes, names), dense owns meaning (paraphrases). RRF fuses ranks without score calibration; a chunk in both lists scores ≈ 0.0328.
3. **Retrieval → groundedness**: only chunks with a `bm25_rank` (real lexical overlap with the expanded query) may support an answer; otherwise the system **refuses**. Snippets (≤300 chars, sentence-cut) are copied verbatim; `test_answer_is_verbatim_grounded` and the benchmark's `verbatim_groundedness` re-verify this on every run.
4. **Language detection → wrapper**: script detection (Chinese/Arabic), Arabizi digits (`9addech`, `mta3`), English markers; the intro/"Sources"/refusal wrapper is emitted in the query language. Excerpts stay verbatim; fluent same-language generation arrives with the LLM (section 5).
5. **Versions & sync**: one active version per document; retrieval reads active-version chunks only, so stale data never leaks.

## 4. API contracts

- `POST /api/rag/search` → `{query, normalized_query, expanded_query, entities, results[...]}`
- `POST /api/rag/answer` → `{query, expanded_query, answer, refused, confidence, language, citations[...]}`
- `POST /api/documents/upload` (RESPONSABLE/ADMINISTRATEUR) then `POST /api/documents/sync-jobs/run`.

## 5. Plugging in an LLM (Sprint 1, owner: ML)

The extractive generator is a **contractual placeholder**: swap it for an LLM without touching routes or frontend.

1. **Grounded generation**: after `retrieve(...)`, feed the supporting snippets to the LLM with "answer in the query language, cite [i]"; keep `citations` and `refused` (refuse when no passage supports or the model leaves the context).
2. **Tool calling**: expose stable backend tools — `rag_search`, `rag_answer`, `list_programs`, `program_fees`, `admission_conditions`, `deadlines`, `qcm_submit`; loop: model picks a tool, backend executes, model synthesizes with citations.
3. **LLM usage benchmark** (extend `eval/answer_benchmark.py`): groundedness, citation_recall, refusal_accuracy, language fidelity, p50/p95 latency, tokens/cost per query; compare extractive baseline (currently 1.0/1.0/1.0), LLM without RAG, LLM+RAG, LLM+RAG+tools; emit `eval/llm_benchmark_report.json` from real runs only.

## 6. Remaining work

- **ML**: LLM choice & justification, grounded generation, LLM benchmark.
- **YE**: agent orchestration (SA-59/60/64) on `/api/rag/*`, `/api/chat`.
- **WG**: `/api/applications`, `/api/interviews` (frontend already calls them).
- **Admin**: program PUT/DELETE endpoints.

## 7. New-PC onboarding

```bash
git clone <repo> && git checkout integration/compass-ai
docker compose up -d --build     # db 5434 + Flyway + backend 8000 + frontend 3000
cd backend && pip install -r requirements.txt && python -m pytest -q   # 91 passed
python -m eval.retrieval_benchmark && python -m eval.answer_benchmark
cd ../frontend && npm install && npm run dev
```

Windows traps: host 5432 is taken by a native PostgreSQL (compose publishes 5434); `NO_PROXY` containing `[::1]` breaks httpx; preload `sentence_transformers` before database imports with `EMBEDDING_PROVIDER=bge-m3`; scikit-learn **==1.6.1** required for `ai_models/qcm_model.joblib`. Demo accounts: `admin@smartcampus.tn` / `responsable.iit@smartcampus.tn`, password `secret123`.
