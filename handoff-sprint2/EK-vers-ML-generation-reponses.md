# EK → ML (Malik) — IA complémentaire : génération de réponses & évaluation

## 1. Ce que j'ai fait (EK) — SA-39 / SA-43 / SA-47 / SA-51

La **chaîne retrieval complète** est livrée, testée (81 tests) et validée sur PostgreSQL réel :
upload → extraction → chunking → embeddings → `document_chunks.vecteur vector(1024)` → recherche hybride **BM25 + dense BGE-M3 + fusion RRF** → `POST /api/rag/search` avec citations.

**Le retrieval est ton input, pas ton travail** : tu ne réimplémentes ni embeddings, ni BM25, ni RRF, ni normalisation.

## 2. Ce que tu consommes pour la génération LLM

`POST /api/rag/search` (public) renvoie pour chaque passage : `content` (texte du chunk), `document_title`, `institution_code`, `source_type`, `page_number`, `version_number`, `score`, `bm25_rank`, `dense_rank` — tout pour **grounder la réponse et citer les sources**.

Champs utiles pour ton prompt :
- `normalized_query` / `expanded_query` : la question comprise (intention + alias FR/EN) — utile si tu dois reformuler la question pour le LLM.
- `entities` : `{institutions, programs, years, amounts}` extraits de la question brute (ex. `programs: ["GLID"]`) — utile pour cadrer le prompt et détecter « de quoi parle-t-on ».
- La réponse prouvée par benchmark : une question en derja tunisien (`9addech les frais mta3 GLID ?`) et sa paraphrase anglaise retrouvent **le même passage** — le LLM n'a pas à traduire, le retrieval a déjà aligné l'intention.

Règles de génération que je te recommande (cohérentes avec mes tests) :
1. Répondre **uniquement** à partir des `results[].content` fournis + données catalogue structurées ; jamais de chiffre inventé.
2. Si `results == []` → réponse honnête « je n'ai pas trouvé dans les documents officiels ».
3. Citer systématiquement (document, page) — les champs sont déjà là.
4. Tarifs/deadlines exacts → croiser avec les API catalogue (tables `tuition_fees`, `deadlines`) plutôt que le texte brut.

## 3. Embeddings — ce que tu dois savoir

- Provider configurable : `EMBEDDING_PROVIDER=mock` (défaut, offline, déterministe) ou `bge-m3` (réel, **installé et validé sur cette machine**, GPU CUDA OK).
- Dimension **1024 fixée par la migration V4** (décision d'équipe du 2026-11-30). Si tu veux changer de modèle d'embeddings : c'est une **nouvelle migration + ré-indexation**, décision d'équipe — ne le fais pas silencieusement.
- `sentence-transformers 5.4.1` + `torch 2.6.0+cu124` déjà installés.
- Quirk Windows connu (déjà contourné dans le benchmark) : ne pas importer `sentence_transformers` **après** une tentative de connexion psycopg échouée (segfault natif). Le backend Docker (Linux) n'est pas concerné.

## 4. Évaluation — ce que j'ai déjà, ce que tu peux étendre

Mon harnais (`backend/eval/retrieval_benchmark.py` + corpus/queries JSON étiquetés) mesure Recall@5, MRR, latence sur 4 configs. **Chiffres réels BGE-M3 (GPU)** :

| Config | Recall@5 | MRR | Latence |
|---|---|---|---|
| dense-only | 1.000 | 0.950 | 30 ms |
| BM25-only | 1.000 | 0.925 | 3 ms |
| hybride RRF | 1.000 | 0.925 | 29 ms |
| hybride sans normalisation | 1.000 | 0.917 | 26 ms |

Lecture honnête : corpus petit (4 docs, 16 chunks) → recall saturé ; ces chiffres valident la chaîne et le classement relatif des configs, pas un corpus de production.

Pour l'évaluation **des réponses** (ta périmètre) : tu peux réutiliser le même pattern (corpus étiqueté JSON + script qui écrit un rapport JSON). Ne fabrique jamais de scores — tout chiffre doit sortir d'une exécution réelle, comme les miens.

## 5. Ce qu'il te reste à faire

1. Génération de réponses LLM groundée sur `results[]` + citations (avec YE qui orchestre).
2. Gestion FR/AR/derja dans la réponse (le retrieval comprend déjà la question dans les trois).
3. Évaluation qualité des réponses (faithfulness, citation correcte) avec ton propre harnais.
4. Si tu touches au prompt/LLM : aucun changement de mon côté nécessaire — le contrat `SearchResponse` est stable.

## 6. Environnement

- PostgreSQL dev : **port 5434** (5432 occupé par un service natif Windows). `docker compose up -d db migrate`.
- Benchmark réel : `cd backend && EMBEDDING_PROVIDER=bge-m3 python -m eval.retrieval_benchmark`.
- Tests : `cd backend && python -m pytest -q` → 81 passed.
