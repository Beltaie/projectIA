# Schéma global — Compose AI, Sprint 1 + Sprint 2 (état au 2026-12-06)

> Branche d'équipe : `integration/compass-ai` sur https://github.com/Beltaie/projectIA (seule branche poussée). Guides individuels : [`EK-vers-ML`](EK-vers-ML-generation-reponses.md) · [`EK-vers-WG`](EK-vers-WG-services-candidat.md) · [`EK-vers-YE`](EK-vers-YE-orchestration-agent.md). Documentation complète : [`docs/FINAL_PROJECT_DOCUMENTATION.md`](../docs/FINAL_PROJECT_DOCUMENTATION.md).

## 1. Qui fait quoi

| Dev | Périmètre | SA | État |
|-----|-----------|----|------|
| **EK** | Pipeline documentaire + RAG complet : upload, extraction, chunking, embeddings, sync vecteurs, retrieval hybride, normalisation derja/arabizi, **réponses groundées multilingues sans LLM (SA-52)**, évaluation retrieval + réponses (SA-56), intégration frontend + QCM ML, Docker | SA-39, SA-43, SA-47, SA-51, SA-52, SA-56 | **Terminé, testé (91 tests), benchmarké (chiffres réels), poussé** |
| **ML (Malik)** | Choix du LLM + justification, génération LLM groundée (swap derrière `AnswerResponse`), tool calling, benchmark LLM vs baseline extractive | — | À faire — guide : `EK-vers-ML-generation-reponses.md` |
| **YE** | Orchestration de l'agent : architecture, routage d'intention (RAG / catalogue / QCM), multi-tour | SA-59, SA-60, SA-64 | À faire — guide : `EK-vers-YE-orchestration-agent.md` |
| **WG** | Services candidat (dépôt, équivalence, suivi, entretiens) + PUT/DELETE programmes admin | SA-68, SA-69, SA-73, SA-77 | À faire — **le frontend appelle déjà `/api/applications*` et `/api/interviews*`** — guide : `EK-vers-WG-services-candidat.md` |

## 2. Architecture de bout en bout

```
 Utilisateur (FR / AR / derja tunisien / EN / ZH)
        │
        ▼
 ┌─────────────┐     ┌────────────────────────── BACKEND FastAPI ──────────────────────────┐
 │  Frontend   │────▶│  Auth JWT + rôles · API catalogue · chat invité + claim (Sprint 1)  │
 │  Next.js 16 │     │                                                                     │
 │  (intégré,  │     │  AGENT (YE, SA-59/60/64) : routage d'intention — À FAIRE            │
 │  api.ts =   │     │     ├── structuré (tarif, date, condition) → tables PostgreSQL      │
 │  seule capa │     │     ├── orientation → POST /api/qcm/submit (ML scikit-learn, FAIT)  │
 │  d'adapta-  │     │     └── documentaire → POST /api/rag/answer (FAIT, extractif)       │
 │  tion)      │     │            │                                                        │
 └─────────────┘     │            ▼                                                        │
                     │  RAG (EK) : détection langue (fr/ar/en/zh) → normalisation derja/   │
                     │  arabizi → BM25 + dense BGE-M3(1024d) + RRF → chunks citables →     │
                     │  génération : AUJOURD'HUI extraits verbatim cités + refus ;         │
                     │  DEMAIN LLM de ML derrière le même contrat AnswerResponse           │
                     └──────────────────────────────────────────────────────────────────────┘
        ▲
        │  SERVICES CANDIDAT (WG, SA-68/69/73/77) — À FAIRE
        │  le frontend /candidat et /admin attendent /api/applications* et /api/interviews*
        │
 ┌──────┴──────────── PIPELINE DOCUMENTAIRE (EK, FAIT) ─────────────────────────────────────┐
 │ RESPONSABLE/ADMIN upload (PDF/DOCX) → documents + versions (1 active) + sync_jobs        │
 │ POST /api/documents/sync-jobs/run : extraction → chunking (1200/overlap 200, page        │
 │ conservée) → embeddings → document_chunks.vecteur vector(1024), index HNSW cosine        │
 └───────────────────────────────────────────────────────────────────────────────────────────┘
```

**Règle d'or** : les données structurées (tarifs, promotions, deadlines) ne passent **jamais** par le RAG/LLM — elles restent servies par les tables PostgreSQL. Le RAG ne traite que le non-structuré (règlements, brochures, calendriers). Aucune réponse sans source ; pas de support lexical → refus dans la langue de l'utilisateur.

## 3. Base de données (Flyway, pgvector/pg16, port hôte 5434)

| Migration | Contenu | Responsable |
|---|---|---|
| V1, V2 | Catalogue (institutions, programs, fees, deadlines…) + users/applications | Sprint 1 |
| **V3** | documents, document_versions (1 seule active — index partiel unique), sync_jobs | EK |
| **V4** | document_chunks + `vecteur vector(1024)` + index HNSW cosine + `CREATE EXTENSION vector` | EK |
| **V5** | quiz_submissions (QCM) | EK |
| V10, V11 | chat_sessions + lien user | Sprint 1 |
| V100, V101 | Seeds démo (comptes `secret123`) | Équipe |
| **V6+** | Réservé : interviews/applications (WG) | WG |

Dimension vectorielle **1024 = BGE-M3**, décision d'équipe du 2026-11-30. Tout changement = nouvelle migration + ré-indexation = décision d'équipe, jamais silencieuse. Flyway en one-shot : `-outOfOrder=true` (les seeds V100/V101 viennent après V3–V5).

## 4. Preuves de fonctionnement (réelles, pas inventées)

- **Tests** : `cd backend && python -m pytest -q` → **91 passed** (auth, catalogue, chat, documents, pipeline complet, retrieval, QCM, réponses groundées, multilingue).
- **Benchmark retrieval** (`backend/eval/retrieval_benchmark_report.json`, BGE-M3 GPU) : Recall@5 = 1.000 ; MRR dense 0.950 / hybride 0.925 ; latence 3–30 ms ; sous-ensemble tunisien : MRR 0.861 → 0.875 grâce à la normalisation.
- **Benchmark réponses** (`backend/eval/answer_benchmark_report.json`) : refusal_accuracy 1.0, citation_coverage 1.0, verbatim_groundedness 1.0, ~15 ms — **baseline à battre pour le LLM de ML**.
- **Démo E2E live** : login responsable → upload PDF tarifs → sync → `9addech les frais mta3 GLID?` → réponse citée « Tarifs GLID 2026 — IIT, p. 1 » ; wrappers ar/en/fr/zh vérifiés ; requête hors corpus → refus.
- **Frontend** : `npx next build` compile (TypeScript strict) ; stack Docker complète (db 5434 / backend 8000 / frontend 3000) validée.

## 5. Environnement — ce que chacun doit savoir

- **Démarrage unique** : `git clone https://github.com/Beltaie/projectIA.git && git checkout integration/compass-ai && docker compose up -d --build` → UI sur 3000, API sur 8000.
- **PostgreSQL dev : port hôte 5434** — le 5432 est occupé par un service natif Windows qui casse l'auth. Ne pas remapper.
- **DB de test : 5433** (`compose.local-test.yml`), jetable ; fallback SQLite automatique si absente. Ne jamais y pointer `DATABASE_URL`. Fixtures de test : **teardown obligatoire** (DB partagée).
- Dev local sans Docker : backend uvicorn 8001, frontend next dev 3001 avec `NEXT_PUBLIC_API_URL=http://127.0.0.1:8001`.
- Embeddings : `EMBEDDING_PROVIDER=mock` (défaut offline) ou `bge-m3` (réel). Quirk Windows : ne pas importer `sentence_transformers` après un échec psycopg (segfault) ; `PYTHONUTF8=1` pour l'arabe en console ; `NO_PROXY` ne doit pas contenir `[::1]` avec httpx.
- Comptes démo : `admin@smartcampus.tn`, `responsable.iit@smartcampus.tn`, `responsable.isb@smartcampus.tn` — mdp `secret123`.

## 6. Ce qu'il reste pour finir

1. **ML** : LLM (choix + justification Sprint 1), génération groundée derrière `AnswerResponse`, tool calling, benchmark vs baseline 1.0/1.0/1.0.
2. **YE** : architecture agent (SA-59), routage (SA-60), multi-tour (SA-64).
3. **WG** : `/api/applications*`, `/api/interviews*` (SA-68/69/73/77) + PUT/DELETE programmes admin ; le frontend est déjà câblé.
4. **Équipe** : PR depuis `integration/compass-ai` vers `main`, intégration inter-périmètres sur la DB de test, seeds de vrais documents officiels par institution.
5. **Optionnel** : rejouer les benchmarks sur un corpus de production (le corpus actuel de démo sature le recall).
