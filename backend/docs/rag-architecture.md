# Architecture RAG SmartCampus — EK (Sprint 2)

Pipeline de connaissances documentaires + recherche hybride, du dépôt du
document officiel jusqu'au résultat cité exposé à l'agent IA.

## Pipeline

```
Upload (API, RBAC responsable/admin)
  -> documents / document_versions (v1 active) + sync_jobs(pending)
Worker de synchronisation (POST /api/documents/sync-jobs/run)
  -> extraction PDF (PyMuPDF) / DOCX (python-docx)
  -> preprocessing + chunking (1200 car., overlap 200, page_number conservé)
  -> embeddings (provider configurable) -> document_chunks.vecteur vector(1024)
  -> sync_jobs succeeded / failed (+ error_message)
Recherche (POST /api/rag/search, public)
  -> normalisation (Arabizi léger, NFKC, minuscules)
  -> BM25 (vocabulaire exact) + dense (cosinus) -> fusion RRF (k=60)
  -> résultats avec citations (titre, institution, page, version)
```

## Composants

| Rôle | Fichier |
|------|---------|
| Migrations | `backend/bd/migrations/V3__documents_and_sync_jobs.sql`, `V4__document_chunks_and_vectors.sql` |
| Modèles ORM | `backend/models/document.py` |
| Schémas API | `backend/schemas/document.py`, `backend/schemas/search.py` |
| API documents | `backend/api/routes/documents.py` |
| API recherche | `backend/api/routes/search.py` |
| Extraction | `backend/services/document_extraction.py` |
| Chunking | `backend/services/chunking.py` |
| Embeddings | `backend/services/embedding_service.py` |
| Worker | `backend/services/sync_worker.py` |
| Normalisation | `backend/services/text_normalization.py` |
| Recherche hybride | `backend/services/retrieval.py` |
| Benchmark | `backend/eval/retrieval_benchmark.py` + `retrieval_corpus.json` + `retrieval_queries.json` |

## Décisions techniques

- **Modèle d'embeddings : BGE-M3 (BAAI/bge-m3), 1024 dimensions** — décidé par EK
  le 2026-11-30 (migration V4 et `init-db.sql` alignés). Multilingue FR/AR/EN,
  adapté à la recherche hybride (dense + sparse appris). Fournisseur réel
  activable via `EMBEDDING_PROVIDER=bge-m3` (nécessite `sentence-transformers`).
- **Recherche hybride BM25 + dense + RRF** : BM25 capture les termes exacts
  (tarifs, codes de programmes, dates), le dense capture le sens ; la fusion
  RRF évite toute calibration de scores.
- **Normalisation Arabizi légère** : substitution des chiffres Arabizi dans les
  tokens mixtes uniquement (`9addech` -> `قaddech`), les nombres réels
  (`3500`, `2027`) sont préservés car ils portent l'information tarifaire.
- **Données structurées hors RAG** : tarifs, promotions, deadlines restent
  servis par les API catalogue PostgreSQL (SA-19/SA-21), pas par le LLM.

## Contrat EK -> ML / YE

`POST /api/rag/search` (public) accepte `SearchRequest`
(`query`, `institution_id?`, `source_type?`, `limit`) et renvoie
`SearchResponse` (`query`, `normalized_query`, `results: ChunkSearchResult[]`)
avec `chunk_id, document_id, document_title, institution_code, source_type,
version_number, chunk_index, content, page_number, score, bm25_rank,
dense_rank`. La génération de réponse (ML) et l'orchestration (YE) consomment
ce contrat sans réimplémenter de retrieval.

## Vérification

- Tests : `cd backend && python -m pytest -q`
- Benchmark : `cd backend && python -m eval.retrieval_benchmark`
  (rapport : `backend/eval/retrieval_benchmark_report.json`)

## Limitations assumées (travaux futurs)

- Provider `mock` par défaut (déterministe, recouvrement de tokens) : les
  mesures dense du benchmark ne deviennent sémantiques qu'avec BGE-M3 installé.
- Sync déclenchée par endpoint (démo/professeurs), pas encore un daemon/worker
  de fond planifié.
- Cosinus calculé en Python (portable SQLite/PG) ; à remplacer par l'opérateur
  `<=>` pgvector si le volume de chunks l'exige.
- Pas de reranker : à ajouter seulement si le benchmark montre un gain.
- Translittération Arabizi complète (TArC/TTK) non intégrée : le retrieval
  cross-lingue AR->FR repose sur BGE-M3 réel.
