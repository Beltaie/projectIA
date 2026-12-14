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
  -> normalisation (Arabizi, NFKC, minuscules) + expansion d'alias
     (lexique derja/arabe -> alias canoniques FR/EN, mois tunisiens)
     + extraction d'entités (institutions, programmes, années, montants)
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
- **Normalisation orientée intention (pas traduction)** : trois couches dans
  `text_normalization.py` — (1) substitution Arabizi dans les tokens mixtes
  uniquement (`9addech` -> `قaddech`), les nombres réels (`3500`, `2027`) sont
  préservés ; (2) lexique derja/arabe (~45 entrées) -> alias canoniques FR/EN
  (`9addech/soum/chhal` -> `combien frais tarif montant prix`, `imtihanet` ->
  `examens session`, mois tunisiens `جانفي` -> `janvier`), injectés en
  expansion de requête sans jamais supprimer les termes originaux ;
  (3) extraction d'entités par regex (institutions, programmes, années,
  montants) exposée dans la réponse API pour l'orchestration (YE/ML).
- **Preuve expérimentale (benchmark réel, provider mock, 20 requêtes dont 12
  tunisiennes tn/arabizi/ar)** : sous-ensemble tunisien Recall@5 **0.750 ->
  1.000** et MRR **0.611 -> 0.875** avec normalisation+alias ; global Recall@5
  0.850 -> 1.000. Les requêtes 100% derja (`imtihanet juin imta ?`,
  `chnouwa chourout el 9oboul mta3 bac ?`) échouaient sans normalisation et
  passent rank 1-2 avec. Démonstration d'intention : `9addech les frais mta3
  GLID ?` et sa paraphrase anglaise `how much are the tuition fees for GLID ?`
  récupèrent le même passage top (tarifs GLID 6000 TND) sans traduction —
  l'expansion aligne l'intention (`combien/frais/tarif/tuition`), l'entité
  `GLID` est extraite dans les deux cas. Détails :
  `eval/retrieval_benchmark_report.json` (section
  `tunisian_subset_before_after`).
- **Chiffres réels BGE-M3 (GPU, `EMBEDDING_PROVIDER=bge-m3`, 2026-12-01)** :
  dense-only Recall@5 1.000 / MRR 0.950 / 30 ms ; BM25-only 1.000 / 0.925 /
  3 ms ; hybride RRF 1.000 / 0.925 / 29 ms ; hybride sans normalisation
  1.000 / 0.917. Sous-ensemble tunisien : MRR 0.861 -> 0.875 avec
  normalisation+alias. Lecture honnête : (1) BGE-M3 est réellement
  cross-lingue — le dense seul retrouve les requêtes derja/arabe sans
  normalisation (le mock lexical, lui, s'effondre à 0.750 de recall) ;
  (2) la normalisation n'augmente plus le recall (saturé) mais améliore le
  rang (MRR) et sécurise BM25 sur les termes exacts ; (3) corpus de
  benchmark petit (4 documents, 16 chunks) : recall saturé, ces chiffres ne
  prédisent pas un corpus de production, ils valident la chaîne et le
  classement relatif des configurations.
- **Données structurées hors RAG** : tarifs, promotions, deadlines restent
  servis par les API catalogue PostgreSQL (SA-19/SA-21), pas par le LLM.

## Contrat EK -> ML / YE

`POST /api/rag/search` (public) accepte `SearchRequest`
(`query`, `institution_id?`, `source_type?`, `limit`) et renvoie
`SearchResponse` (`query`, `normalized_query`, `expanded_query`, `entities`
{institutions, programs, years, amounts}, `results: ChunkSearchResult[]`)
avec `chunk_id, document_id, document_title, institution_code, source_type,
version_number, chunk_index, content, page_number, score, bm25_rank,
dense_rank`. La génération de réponse (ML) et l'orchestration (YE) consomment
ce contrat sans réimplémenter de retrieval.

## Vérification

- Tests : `cd backend && python -m pytest -q`
- Migrations sur PostgreSQL réel : `docker compose -f compose.local-test.yml up migrate`
  (validé le 2026-12-01 : 8 migrations appliquées sur pgvector/pg16, V3+V4
  vérifiés — `vector(1024)`, index HNSW cosine, unique partiel version active,
  FK composite `sync_jobs`, trigger `updated_at`, cascade, opérateur `<=>` ;
  suite complète : 81 tests passent sur PG et sur le fallback SQLite)
- Benchmark : `cd backend && python -m eval.retrieval_benchmark`
  (rapport : `backend/eval/retrieval_benchmark_report.json`) ;
  chiffres sémantiques réels : `EMBEDDING_PROVIDER=bge-m3 python -m eval.retrieval_benchmark`

## Limitations assumées (travaux futurs)

- Provider `mock` par défaut (déterministe, recouvrement de tokens) ; le
  provider réel `bge-m3` est installé et validé (chiffres ci-dessus). Sous
  Windows, un échec de connexion psycopg suivi de l'import
  `sentence_transformers` segfault (conflit de DLL natif) : le benchmark
  précharge `sentence_transformers` avant `database` pour l'éviter ; le
  backend Docker (Linux) n'est pas concerné.
- Sync déclenchée par endpoint (démo/professeurs), pas encore un daemon/worker
  de fond planifié.
- Cosinus calculé en Python (portable SQLite/PG) ; à remplacer par l'opérateur
  `<=>` pgvector si le volume de chunks l'exige.
- Pas de reranker : à ajouter seulement si le benchmark montre un gain.
- Translittération Arabizi complète (TArC/TTK) non intégrée : le lexique derja
  local (~45 entrées) couvre les intentions mesurées (Recall@5 1.000 sur le
  sous-ensemble tunisien) ; TArC ne se justifierait que si des requêtes réelles
  hors lexique échouaient, et le retrieval cross-lingue AR->FR profond repose
  sur BGE-M3 réel.
