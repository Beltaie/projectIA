# EK → YE — Orchestration de l'agent (SA-59 / SA-60 / SA-64)

## 1. Ce que j'ai fait (EK) — SA-39 / SA-43 / SA-47 / SA-51

Tout est **implémenté, testé et commité** sur la branche `EK/SA-39-51_documents-rag` :

| SA | Livrable | État |
|----|----------|------|
| SA-39 | Upload de documents (PDF/DOCX) avec RBAC RESPONSABLE/ADMINISTRATEUR, versioning (v1 active), jobs de synchronisation | Fait, testé |
| SA-43 | Extraction (PyMuPDF/python-docx) + chunking (1200 car., overlap 200, `page_number` conservé) + embeddings | Fait, testé |
| SA-47 | Sync PostgreSQL ↔ vecteurs : migrations Flyway V3/V4, `document_chunks.vecteur vector(1024)`, index HNSW cosine, worker de sync | Fait, **validé sur PostgreSQL réel (pgvector/pg16)** |
| SA-51 | Recherche hybride BM25 + dense BGE-M3 + fusion RRF, normalisation derja/arabizi orientée intention, extraction d'entités, citations | Fait, benchmarké (mock + vrais chiffres BGE-M3 GPU) |

**Chiffres réels (BGE-M3, 20 requêtes étiquetées)** : Recall@5 = 1.000 (dense, BM25 et hybride) ; MRR = 0.950 dense / 0.925 hybride ; latence 3–30 ms. Sous-ensemble de 12 requêtes tunisiennes réelles (derja/arabizi/arabe) : MRR 0.861 → 0.875 grâce à la normalisation. Rapport : `backend/eval/retrieval_benchmark_report.json`.

## 2. Ce que TU utilises directement : `POST /api/rag/search`

Endpoint **public** (pas d'auth requise), défini dans `backend/api/routes/search.py`.

Requête :
```json
{
  "query": "9addech les frais mta3 GLID ?",
  "institution_id": 3,          // optionnel, filtre
  "source_type": "TARIFS",      // optionnel : REGLEMENT|BROCHURE|CATALOGUE|CALENDRIER|TARIFS|AUTRE
  "limit": 5                    // 1..20, défaut 5
}
```

Réponse (contrat stable, ne le réimplémente pas) :
```json
{
  "query": "9addech les frais mta3 GLID ?",
  "normalized_query": "قaddech les frais mtaع glid ?",
  "expanded_query": "قaddech les frais mtaع glid ? combien frais tarif montant prix fee tuition scolarité",
  "entities": {"institutions": [], "programs": ["GLID"], "years": [], "amounts": []},
  "results": [
    {
      "chunk_id": 1, "document_id": 1, "document_title": "Tarifs cycle ingénieur",
      "institution_code": "IIT", "source_type": "TARIFS", "version_number": 2,
      "chunk_index": 0, "content": "Les frais du cycle ingénieur GLID ... 6000 TND",
      "page_number": 1, "score": 0.0328, "bm25_rank": 1, "dense_rank": 1
    }
  ]
}
```

Points clés pour ton orchestration :
- **`entities`** : utilise-le pour router la question (ex. `programs: ["GLID"]` → question sur un programme) et pour pré-filtrer (`institution_id`).
- **`results[]`** : déjà trié par pertinence, avec tout ce qu'il faut pour **citer les sources** (titre, institution, page, version). Seule la **version active** de chaque document est cherchée — jamais de données périmées.
- **`results == []`** : aucun passage documentaire ne répond → ton agent doit le dire honnêtement (pas d'invention).
- La normalisation derja/arabizi/arabe est **déjà faite côté retrieval** : tu peux transmettre la question brute de l'utilisateur telle quelle.

## 3. RAG vs API catalogue structurées — règle de routage

| Type de question | Source à utiliser |
|---|---|
| Tarifs exacts, promotions, deadlines, conditions d'admission structurées | **API catalogue PostgreSQL** (tables `programs`, `tuition_fees`, `deadlines`, `admission_conditions` — Sprint 1, SA-19/SA-21) |
| Règlement, brochures, procédures, contenu non structuré de documents officiels | **`POST /api/rag/search`** (mon périmètre) |
| Les deux (ex. « frais du cycle ingénieur et ce que dit le règlement ») | Les deux, l'agent fusionne |

Ne sers **jamais** un chiffre (tarif, date) depuis le LLM sans citation — les données structurées viennent des tables, le RAG cite le document + la page.

## 4. Ce qu'il te reste à faire (SA-59/60/64)

1. Router la question utilisateur : intention → catalogue structuré et/ou `/api/rag/search` (utilise `entities` + filtres).
2. Assembler le contexte pour la génération (ML) : `results[].content` + métadonnées de citation.
3. Gérer le cas « aucun résultat » et le multi-tour (la mémoire de session Sprint 1 existe déjà : `session_memory_service`).
4. Renvoyer la réponse **avec les sources** (titre du document, page) — les champs sont déjà dans la réponse.

## 5. Environnement (important)

- PostgreSQL dev : **port 5434** (le 5432 est occupé par un service PostgreSQL natif Windows — ne le change pas). `docker compose up -d db migrate`.
- Migrations V3/V4 déjà appliquées sur le DB dev et validées sur DB de test (5433 via `compose.local-test.yml`).
- Backend local : `cd backend && uvicorn main:app --reload` → utilise PostgreSQL automatiquement (plus de bascule SQLite).
- Tests : `cd backend && python -m pytest -q` → 81 passed.

Contacte-moi si tu as besoin d'un champ supplémentaire dans la réponse de search — l'ajout est facile, la modification du contrat existant non.
