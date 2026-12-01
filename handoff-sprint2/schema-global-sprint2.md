# Schéma global — Sprint 2 SMART CAMPUS (état au 2026-12-01)

## 1. Qui fait quoi

| Dev | Périmètre | SA | État |
|-----|-----------|----|------|
| **EK** | Pipeline documentaire + RAG retrieval (upload, extraction, chunking, embeddings, sync vecteurs, recherche hybride, normalisation derja/arabizi, benchmark) | SA-39, SA-43, SA-47, SA-51 | **Terminé, testé (81 tests), validé sur PostgreSQL réel, benchmarké avec vrais chiffres BGE-M3** |
| **ML (Malik)** | IA complémentaire : génération LLM des réponses (groundée + citée), évaluation qualité des réponses | — | À faire — consomme `POST /api/rag/search` |
| **YE** | Orchestration de l'agent : routage d'intention, appel RAG et/ou API catalogue, assemblage du contexte, multi-tour | SA-59, SA-60, SA-64 | À faire — consomme `POST /api/rag/search` + `entities` |
| **WG** | Services candidat | SA-68, SA-69, SA-73, SA-77 | À faire — s'appuie sur tables existantes + RAG pour les questions documentaires |

## 2. Architecture de bout en bout

```
 Utilisateur (FR / AR / derja tunisien / anglais)
        │
        ▼
 ┌─────────────┐     ┌──────────────────────────── BACKEND FastAPI ───────────────────────────┐
 │  Frontend   │────▶│  Auth JWT (Sprint 1) · API catalogue structurées (Sprint 1)             │
 └─────────────┘     │                                                                        │
                     │  AGENT (YE, SA-59/60/64) : routage d'intention                          │
                     │     ├── question structurée (tarif, date, condition)                   │
                     │     │        └──▶ tables programs / tuition_fees / deadlines /         │
                     │     │            admission_conditions  (source de vérité)              │
                     │     └── question documentaire (règlement, brochure, procédure)         │
                     │              └──▶ POST /api/rag/search  (EK, SA-51)                    │
                     │                     ├── normalisation + expansion d'alias + entités    │
                     │                     ├── BM25 + dense BGE-M3 (1024d) + fusion RRF       │
                     │                     └── résultats cités (doc, page, version active)    │
                     │                              │                                         │
                     │                              ▼                                         │
                     │  GÉNÉRATION LLM (ML) : réponse groundée sur les passages + citations   │
                     └────────────────────────────────────────────────────────────────────────┘
        ▲                                     ▲
        │                                     │
 SERVICES CANDIDAT (WG, SA-68/69/73/77)       │
 sur users/applications + catalogue           │
                                              │
 ┌──────────────── PIPELINE DOCUMENTAIRE (EK, SA-39/43/47) ────────────────┐
 │ RESPONSABLE/ADMIN upload (PDF/DOCX) ──▶ documents + document_versions   │
 │   + sync_jobs(pending)                                                  │
 │ Worker (POST /api/documents/sync-jobs/run) : extraction ──▶ chunking    │
 │   (1200 car./overlap 200, page conservée) ──▶ embeddings BGE-M3         │
 │   ──▶ document_chunks.vecteur vector(1024) [PostgreSQL + pgvector,      │
 │        index HNSW cosine] ──▶ sync_jobs succeeded/failed                │
 └─────────────────────────────────────────────────────────────────────────┘
```

**Règle d'or** : les données structurées (tarifs, promotions, deadlines) ne passent **jamais** par le RAG/LLM — elles restent servies par les tables PostgreSQL. Le RAG ne traite que le non-structuré (règlements, brochures, calendriers officiels en texte).

## 3. Base de données (Flyway, pgvector/pg16)

| Migration | Contenu | Responsable |
|---|---|---|
| V1, V2 | Catalogue (institutions, programs, fees, deadlines…) + users/applications | Sprint 1 |
| **V3** | documents, document_versions (unique : 1 version active), sync_jobs | EK |
| **V4** | document_chunks + `vecteur vector(1024)` (BGE-M3) + index HNSW cosine + `CREATE EXTENSION vector` | EK |
| V10, V11 | chat_sessions + lien user | Sprint 1 |
| V100, V101 | Seeds démo | Équipe |

Dimension vectorielle **1024 = BGE-M3**, décision d'équipe du 2026-11-30. Tout changement de modèle = nouvelle migration + ré-indexation (décision d'équipe, jamais silencieuse).

## 4. Preuves de fonctionnement (réelles, pas inventées)

- **Tests** : `cd backend && python -m pytest -q` → **81 passed** (sur PostgreSQL réel ET sur fallback SQLite).
- **Migrations** : 8 migrations appliquées sur pgvector/pg16 ; `vector(1024)`, HNSW, FK composite, triggers, cascade vérifiés dans PostgreSQL ; opérateur `<=>` testé (cosine self = 1.0000).
- **Benchmark retrieval** (`backend/eval/retrieval_benchmark_report.json`, provider bge-m3, GPU) : Recall@5 = 1.000 partout ; MRR dense 0.950 / BM25 0.925 / hybride 0.925 ; latence 3–30 ms.
- **Normalisation tunisienne** : sur 12 requêtes réelles derja/arabizi/arabe, MRR 0.861 → 0.875 avec normalisation ; sans normalisation le mock lexical tombe à Recall 0.750 (preuve que BGE-M3 + alias sont complémentaires).
- **Démo d'intention** : `9addech les frais mta3 GLID ?` ≡ `how much are the tuition fees for GLID ?` → même passage top (tarifs GLID 6000 TND), entité `GLID` extraite dans les deux cas, sans traduction.

## 5. Environnement local — ce que chacun doit savoir

- **PostgreSQL dev : port hôte 5434** (`docker compose up -d db migrate`). Le 5432 est occupé par un service PostgreSQL natif Windows qui casse l'authentification → ne pas remapper en 5432.
- **DB de test : port 5433** (`docker compose -f compose.local-test.yml up migrate`) — jetable, TRUNCATE automatique par les tests. Ne jamais y pointer `DATABASE_URL`.
- Backend local : `cd backend && uvicorn main:app --reload` → PostgreSQL automatique.
- Embeddings réels : `EMBEDDING_PROVIDER=bge-m3` (sentence-transformers déjà installé sur le poste EK) ; défaut `mock` pour tourner offline.
- Quirk Windows (contourné) : ne pas importer `sentence_transformers` après un échec de connexion psycopg → segfault natif. Docker/Linux non concerné.

## 6. Ce qu'il reste pour finir le Sprint 2

1. **YE** : orchestration (routage → RAG/catalogue → contexte → réponse citée). Fichier guide : `EK-vers-YE-orchestration-agent.md`.
2. **ML** : génération LLM groundée + évaluation réponses. Fichier guide : `EK-vers-ML-generation-reponses.md`.
3. **WG** : services candidat, en réutiluant catalogue + RAG. Fichier guide : `EK-vers-WG-services-candidat.md`.
4. **Équipe** : fusion de la branche `EK/SA-39-51_documents-rag` (commits jusqu'à `9d0f0e9`), puis tests d'intégration inter-périmètres sur la DB de test 5433.
5. **Optionnel** : rejouer le benchmark sur un vrai corpus de documents officiels (le corpus actuel de 4 documents sature le recall — à réévaluer en production).
