# EK → YE — Orchestration de l'agent (SA-59 / SA-60 / SA-64)

> Ta mission : le « cerveau » qui reçoit la question de l'utilisateur et route vers la bonne brique — RAG documentaire, API catalogue structurées, QCM ML — puis renvoie une réponse avec ses sources. Le retrieval, la génération groundée et le multilingue existent déjà ; tu orchestres.

---

## 0. Démarrer en 10 minutes (à faire sur TON PC)

```bash
git clone https://github.com/Beltaie/projectIA.git
cd projectIA
git checkout integration/compass-ai     # LA branche d'équipe

docker compose up -d --build
# Frontend : http://localhost:3000 · API : http://localhost:8000/docs
# Demo : responsable.iit@smartcampus.tn / secret123
# PostgreSQL = port hôte 5434 (PAS 5432 — un PostgreSQL natif Windows le squatte)

cd backend && pip install -r requirements.txt && python -m pytest -q   # → 91 passed
```

Teste ton futur terrain de jeu :
```bash
curl -X POST http://localhost:8000/api/rag/answer -H "Content-Type: application/json" \
  -d '{"query":"9addech les frais mta3 GLID?","limit":3}'
# → réponse en arabe (derja détecté), extraits verbatim cités, ou refus si pas de support
```

---

## 1. Où on en est

**Sprint 1**
| Fait | Reste (TOI) |
|---|---|
| Auth JWT, catalogue, chat invité + claim, frontend Next.js intégré, QCM ML | **Choix d'architecture de la couche agent** (document de décision) |

**Sprint 2**
| Fait (EK) | Reste (TOI) |
|---|---|
| SA-51 `POST /api/rag/search` (hybride BM25+dense+RRF, normalisation derja/arabizi, entités) | **SA-59** routage d'intention |
| SA-52 `POST /api/rag/answer` (réponse groundée sans LLM, refus, multilingue fr/ar/en/zh) | **SA-60** assemblage de contexte / outils |
| SA-56 évaluation retrieval + réponses (harnais réutilisables) | **SA-64** multi-tour + réponse finale avec sources |

---

## 2. Ce que tu consommes directement (ne réimplémente rien)

### `POST /api/rag/search` (public) — retrieval brut
```json
// Requête
{"query": "9addech les frais mta3 GLID ?", "institution_id": 3, "source_type": "TARIFS", "limit": 5}
// Réponse (contrat stable)
{"query": "...", "normalized_query": "...", "expanded_query": "...",
 "entities": {"institutions": [], "programs": ["GLID"], "years": [], "amounts": []},
 "results": [{"chunk_id":1, "document_title":"Tarifs cycle ingénieur", "institution_code":"IIT",
   "page_number":1, "content":"... 6000 TND", "score":0.0328, "bm25_rank":1, "dense_rank":1}]}
```
- `entities` → route la question (ex. `programs:["GLID"]`) et pré-filtre (`institution_id`).
- `results==[]` → aucun passage documentaire ; l'agent doit le dire honnêtement.
- La normalisation derja/arabizi/arabe est **déjà faite** : transmets la question brute telle quelle.

### `POST /api/rag/answer` (public) — réponse groundée prête à l'emploi
`{query, limit 1..5, institution_id?, source_type?}` → `{answer, refused, confidence, language, citations[]}`. Aujourd'hui extractive (verbatim cités) ; quand ML aura branché son LLM, **le même contrat** renverra des réponses générées — ton orchestration n'aura rien à changer.

### Chat existant (Sprint 1)
Sessions invitées (`POST /api/chat/sessions` → token `X-Session-Token`), messages paginés, `POST .../claim` pour rattacher une conversation invitée à un compte. Le frontend appelle déjà : POST du message utilisateur → `ragAnswer()` → bulle assistant.

---

## 3. Règle de routage (le cœur de ton travail)

| Type de question | Source | Exemple |
|---|---|---|
| Tarif exact, deadline, condition d'admission | **API catalogue PostgreSQL** (`/api/programs/{id}/fees`, `/deadlines`, `/admission-conditions`) | « frais GLID 2026 ? » → table `tuition_fees` |
| Règlement, brochure, procédure, non-structuré | **`/api/rag/answer`** (ou `/search` + génération ML) | « que dit le règlement sur le rattrapage ? » |
| Orientation (« quelle filière pour moi ? ») | **`/api/qcm/submit`** (modèle scikit-learn déjà servi) | « bac 15.2, budget 8000, j'aime le code » |
| Les deux | agent fusionne les deux sorties, cite tout | « frais du cycle ingénieur et ce que dit le règlement » |

**Règle d'or** : jamais un chiffre (tarif, date) servi sans source — données structurées depuis les tables, non-structuré cité (document + page).

Avec le tool calling de ML, ces destinations deviennent les outils de ton agent : `rag_search`, `rag_answer`, `list_programs`, `program_fees`, `admission_conditions`, `deadlines`, `qcm_submit` (schémas JSON dans `docs/RAG_GUIDE.fr.md` §5).

---

## 4. Ce que tu dois produire — pas à pas

1. **SA-59 — document de décision d'architecture** : agent monolithique vs multi-outils LLM vs routeur déterministe + LLM. Recommandation EK : commencer par un **routeur déterministe** (règles + `entities`) qui couvre 80 % des cas sans coût LLM, et passer au routage LLM (tool calling) ensuite — le contrat `AnswerResponse` reste le même dans les deux cas.
2. **SA-60 — couche agent** : `backend/services/agent_service.py` (suggestion) qui : détecte l'intention → appelle les sources → assemble le contexte → renvoie la réponse. Une route `POST /api/agent/ask` (ou branche-le directement dans `POST /api/chat/.../messages` pour que la bulle du frontend devienne agentique — le hook existe déjà dans `frontend/src/lib/api.ts`).
3. **SA-64 — multi-tour** : la mémoire de session Sprint 1 existe (`session_memory_service`) ; ajoute la résolution de références (« et pour l'ISB ? » → réutiliser l'entité du tour précédent) et le suivi de sources sur plusieurs tours.
4. **Évaluation** : réutilise le pattern `backend/eval/` (corpus JSON étiqueté + script → rapport JSON). Mesure : bonne route choisie, réponse sourcée, refus correct. Pas de chiffres inventés.

---

## 5. Astuces

- Le multilingue est déjà géré en amont (détection fr/ar/en/zh + templates) et en aval (le retrieval comprend derja/arabizi) : ton agent peut rester agnostique à la langue.
- `bm25_rank is not None` = le passage a un vrai support lexical → c'est le signal utilisé par SA-52 pour décider « réponse possible vs refus ». Réutilise ce signal plutôt que d'inventer un seuil de score.
- Ne touche pas aux contrats `SearchResponse` / `AnswerResponse` : trois consommateurs (frontend, tests, benchmarks) en dépendent. Besoin d'un champ en plus ? Ajout facile, cassure évitée — demande.
- **Pièges Windows** : `NO_PROXY` avec `[::1]` casse httpx ; console cp1252 → mets `PYTHONUTF8=1` pour afficher l'arabe ; DB de test 5433 avec fallback SQLite (ne jamais y pointer `DATABASE_URL`).

---

## 6. Avant de dire « c'est fini »

1. `python -m pytest -q` → tout vert (91 + les tiens, fixtures **avec teardown**).
2. Démo navigateur (Docker 3000/8000) : question derja → réponse citée ; question tarif → donnée structurée ; question orientation → recommandations QCM ; question hors corpus → refus poli.
3. Commit petit, branche issue de `integration/compass-ai`.

Questions → EK.
