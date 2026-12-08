# Guide RAG — Compose AI (version française)

> Branche : `integration/compass-ai` · Backend : `backend/` (FastAPI + SQLAlchemy 2.0 + PostgreSQL/pgvector)
> Périmètre : SA-39 (documents), SA-43 (préparation), SA-47 (sync PostgreSQL↔vector), SA-51 (recherche hybride), SA-52 (réponse groundée), SA-56 (évaluation).

## 1. Vue d'ensemble

Le RAG de Compose AI répond aux questions des candidats (français, derja/arabizi, arabe, anglais, chinois) **uniquement à partir des documents officiels** uploadés par les responsables d'institutions. Aucune réponse sans source ; aucun extrait reformulé : la réponse est un assemblage **verbatim** de passages retrouvés, avec citations (document, institution, page).

Composants livrés :

| Composant | Fichier | Rôle |
|---|---|---|
| Upload & versions | `backend/api/routes/documents.py` | PDF/DOCX, versions (1 active max, index unique partiel), SyncJob |
| Extraction | `backend/services/document_extraction.py` | PyMuPDF (PDF), python-docx (DOCX) → pages |
| Chunking | `backend/services/chunking.py` | pages → chunks (fenêtres chevauchantes) |
| Embeddings | `backend/services/embedding_service.py` | `mock` (déterministe, offline) ou `bge-m3` (1024 dims, `EMBEDDING_PROVIDER=bge-m3`) |
| Sync PG↔vector | `backend/services/sync_service.py` + `POST /api/documents/sync-jobs/run` | chunking + embeddings + `document_chunks`/`document_embeddings` (vector(1024), HNSW cosinus) |
| Normalisation v2 | `backend/services/text_normalization.py` | arabizi (`9addech`→`قaddech`), lexique derja→alias FR/EN, mois tunisiens, entités (GLID, IIT…), `expand_for_retrieval` (termes originaux **conservés** + alias) |
| Retrieval hybride | `backend/services/retrieval.py` | BM25 Okapi + dense cosinus + fusion RRF (k=60) |
| Réponse groundée | `backend/services/answer_service.py` | extraits verbatim + citations + **refus** si aucun passage soutenant ; gabarit localisé (fr/ar/en/zh) via `services/language_detect.py` |
| Évaluation | `backend/eval/retrieval_benchmark.py`, `backend/eval/answer_benchmark.py` | Recall@5, MRR, latence ; refusal_accuracy, citation_coverage, verbatim_groundedness |

## 2. Architecture globale

```mermaid
flowchart LR
    Q[Requête candidat fr/derja/ar/en/zh] --> N[Normalisation v2 + expansion]
    N --> B[BM25 Okapi]
    N --> D[Dense cosinus pgvector 1024d HNSW]
    B --> R[RRF k=60]
    D --> R
    R --> G{Passage soutenant ? bm25_rank}
    G -- non --> REF[Refus localisé dans la langue détectée]
    G -- oui --> A[Assemblage verbatim + citations]
    A --> LANG[Gabarit localisé fr/ar/en/zh]
    LANG --> OUT[AnswerResponse answer+language+confidence+citations]
    UP[Upload PDF/DOCX responsable] --> EX[Extraction PyMuPDF/docx] --> CH[Chunking] --> EM[Embeddings mock/BGE-M3] --> DB[(document_chunks + document_embeddings)]
    DB --> B
    DB --> D
```

## 3. Architecture détaillée & liaisons entre composants

1. **Normalisation → retrieval** : `expand_for_retrieval("9addech les frais mta3 GLID?")` produit `قaddech les frais mtaع glid? combien frais tarif montant prix fee tuition scolarité` : les termes originaux restent (BM25 exact + entité GLID), les alias couvrent le vocabulaire documentaire. Preuve expérimentale : Recall@5 du sous-ensemble tunisien 0.750→1.000 (mock), MRR 0.861→0.875 (BGE-M3 réel).
2. **BM25 + dense → RRF** : BM25 garantit le vocabulaire exact (tarifs, codes, noms), le dense garantit le sens (paraphrases). RRF fusionne les rangs sans calibration : `score = Σ 1/(60+rank)`. Un chunk présent dans les deux listes score ≈ 0.0328.
3. **Retrieval → réponse (groundedness)** : `answer_service.grounded_answer` ne garde que les chunks avec `bm25_rank` (chevauchement lexical réel avec la requête élargie). Sinon **refus** — jamais d'hallucination. Les snippets (≤300 car., coupés sur phrase) sont recopiés verbatim ; le test `test_answer_is_verbatim_grounded` et la métrique `verbatim_groundedness` du benchmark le vérifient à chaque exécution.
4. **Détection de langue → gabarit** : `language_detect.detect_language` (écritures chinoise/arabe, arabizi `9addech/mta3`, marqueurs anglais) choisit le gabarit (introduction, « Sources », refus) dans la langue de la requête. Les extraits restent verbatim (fidélité au document) ; la reformulation fluide dans la langue détectée arrivera avec le LLM (section 5).
5. **Versions & sync** : une seule version active par document (index unique partiel V3) ; le retrieval ne lit que les chunks de la version active → pas de fuite d'anciennes données (test : `ANCIEN` jamais retrouvé).

## 4. Contrats API

- `POST /api/rag/search` `{query, limit, institution_id?, source_type?}` → `{query, normalized_query, expanded_query, entities, results[{chunk_id, document_title, institution_code, page_number, content, score, bm25_rank, dense_rank}]}`
- `POST /api/rag/answer` même entrée → `{query, expanded_query, answer, refused, confidence, language, citations[{chunk_id, document_title, institution_code, page_number, score, snippet}]}`
- `POST /api/documents/upload` (multipart, rôles RESPONSABLE/ADMINISTRATEUR) puis `POST /api/documents/sync-jobs/run` → chunking+embeddings.

## 5. Intégrer le LLM (Sprint 1, propriétaire : ML/Malik)

Le générateur extractif est un **placeholder contractuel** : remplacez l'assemblage par un LLM sans toucher aux routes ni au frontend.

1. **Génération groundée** : dans `answer_service.grounded_answer`, après `retrieve(...)`, passer les snippets des `supporting` chunks comme contexte au LLM avec la consigne « réponds dans la langue de la question, cite [i] ». Conserver `citations` et `refused` (refus si le LLM n'a aucun passage ou sort du contexte).
2. **Tool calling** : exposer au modèle les outils suivants (schémas JSON déjà stables côté backend) :
   - `rag_search(query, limit, institution_id?, source_type?)` → `POST /api/rag/search`
   - `rag_answer(query)` → `POST /api/rag/answer`
   - `list_programs(school?, cycle?, q?)` → `GET /api/programs`
   - `program_fees(program_id)` / `admission_conditions(program_id)` / `deadlines(program_id)`
   - `qcm_submit(...)` → `POST /api/qcm/submit`
   Boucle : le LLM choisit un outil, le backend exécute, le LLM synthétise avec citations.
3. **Benchmark d'utilisation du LLM** (extension de `eval/answer_benchmark.py`) : mesurer sur `eval/answer_queries.json` + nouveau jeu étiqueté « réponses attendues » : groundedness (chaque affirmation traceable à un passage cité), citation_recall, refusal_accuracy, fidélité de langue (réponse dans la langue de la requête), latence p50/p95, coût/token par requête. Comparer configurations : extractif (baseline actuel 1.0/1.0/1.0), LLM sans RAG, LLM+RAG, LLM+RAG+tool calling. Produire `eval/llm_benchmark_report.json` par exécution réelle.

## 6. Reste à faire (Sprint 1 & Sprint 2)

- **ML** : choix + justification du modèle LLM, génération groundée (section 5), benchmark LLM.
- **YE** : orchestration agent (SA-59/60/64) sur `/api/rag/*` et `/api/chat`.
- **WG** : `/api/applications`, `/api/interviews` (le frontend les appelle déjà).
- **Admin** : PUT/DELETE programmes (le frontend lève une erreur explicite en attendant).

## 7. Démarrer sur un nouveau PC (guide collègues)

```bash
git clone <repo> && git checkout integration/compass-ai
docker compose up -d --build          # db 5434 + migrate Flyway + backend 8000 + frontend 3000
# tests
cd backend && pip install -r requirements.txt && python -m pytest -q      # 91 passed
python -m eval.retrieval_benchmark && python -m eval.answer_benchmark
cd ../frontend && npm install && npm run dev                              # ou laisser le conteneur 3000
```

Pièges Windows : port 5432 occupé par un PostgreSQL natif (le compose publie 5434) ; `NO_PROXY` contenant `[::1]` casse httpx (`export NO_PROXY="localhost,127.0.0.1,::1"`) ; précharger `sentence_transformers` avant tout import database si `EMBEDDING_PROVIDER=bge-m3` (segfault DLL Windows) ; scikit-learn **==1.6.1** obligatoire pour `ai_models/qcm_model.joblib`.

Comptes de démo (seed) : `admin@smartcampus.tn`, `responsable.iit@smartcampus.tn` — mot de passe `secret123`.
