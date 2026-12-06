# Compose AI — Smart Campus Assistant

University assistant for Tunisian candidates: official-document Q&A in FR / Derja (Arabizi) / AR / EN / ZH with cited, grounded answers, ML-backed orientation questionnaire, program catalog, guest chat and role-based auth.

- **Backend**: FastAPI + SQLAlchemy 2.0 + PostgreSQL 16/pgvector (Flyway migrations) — the foundation.
- **Frontend**: Next.js 16 / React 19 (adapted to the backend contracts via `frontend/src/lib/api.ts`).
- **Team baseline branch**: `integration/compass-ai`.

## Quickstart

```bash
# 1. Full stack with Docker (PostgreSQL on host 5434, backend 8000, frontend 3000)
docker compose up -d --build
docker compose ps

# 2. Or run locally alongside Docker
cd backend  && pip install -r requirements.txt && python -m uvicorn main:app --port 8001
cd frontend && npm install && npx next dev -p 3001   # set NEXT_PUBLIC_API_URL=http://127.0.0.1:8001

# 3. Tests & benchmarks
cd backend && python -m pytest -q                    # 91 passed
python -m eval.retrieval_benchmark                   # Recall@5 / MRR / latency
python -m eval.answer_benchmark                      # refusal / coverage / groundedness
```

- UI: http://localhost:3000 · API docs: http://localhost:8000/docs
- Demo accounts: `admin@smartcampus.tn` / `responsable.iit@smartcampus.tn` — password `secret123`
- Host port 5434 (a native Windows PostgreSQL occupies 5432).

## Try the RAG

```bash
# login as manager, upload a PDF, sync, then ask in Derja
TOKEN=$(curl -s -X POST http://127.0.0.1:8001/api/auth/login -H "Content-Type: application/json" \
  -d '{"email":"responsable.iit@smartcampus.tn","password":"secret123"}' | python -c "import sys,json;print(json.load(sys.stdin)['access_token'])")
curl -X POST http://127.0.0.1:8001/api/documents/upload -H "Authorization: Bearer $TOKEN" \
  -F "file=@mon_document.pdf" -F "title=Tarifs 2026" -F "institution_id=1" -F "source_type=TARIFS"
curl -X POST http://127.0.0.1:8001/api/documents/sync-jobs/run -H "Authorization: Bearer $TOKEN"
curl -X POST http://127.0.0.1:8001/api/rag/answer -H "Content-Type: application/json" \
  -d '{"query":"9addech les frais mta3 GLID?","limit":3}'
```

## Documentation

- [`docs/FINAL_PROJECT_DOCUMENTATION.md`](docs/FINAL_PROJECT_DOCUMENTATION.md) — global + detailed architecture, Sprint 1/2 status, execution, tests, onboarding, roadmap.
- RAG guides: [`fr`](docs/RAG_GUIDE.fr.md) · [`en`](docs/RAG_GUIDE.en.md) · [`ar`](docs/RAG_GUIDE.ar.md) · [`zh`](docs/RAG_GUIDE.zh.md).
- Integration report & sprint guide: [`docs/PROJECT_INTEGRATION_AND_SPRINT_GUIDE.md`](docs/PROJECT_INTEGRATION_AND_SPRINT_GUIDE.md).
- Team handoffs: [`handoff-sprint2/`](handoff-sprint2/).
