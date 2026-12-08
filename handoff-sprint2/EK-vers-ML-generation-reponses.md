# EK → ML (Malik) — Génération LLM des réponses + évaluation

> Ta mission : choisir un LLM, générer des réponses fluides **groundées** sur le RAG, en gardant les citations et le refus. Tout le retrieval est déjà fait — tu n'as rien à réimplémenter.

---

## 0. Démarrer en 10 minutes (à faire sur TON PC)

```bash
# 1. Cloner
git clone https://github.com/Beltaie/projectIA.git
cd projectIA
git checkout integration/compass-ai     # LA branche d'équipe (la seule poussée)

# 2. Tout lancer avec Docker (db + backend + frontend)
docker compose up -d --build
docker compose ps                        # db healthy, backend Up, frontend Up

# 3. Vérifier
#    Frontend : http://localhost:3000
#    API docs : http://localhost:8000/docs
#    Login demo : responsable.iit@smartcampus.tn / secret123
#      (port PostgreSQL = 5434, PAS 5432 — un PostgreSQL natif Windows squatte le 5432)

# 4. Tests (doivent passer chez toi aussi)
cd backend && pip install -r requirements.txt && python -m pytest -q   # → 91 passed

# 5. Voir le RAG en action
curl -X POST http://localhost:8000/api/rag/answer -H "Content-Type: application/json" \
  -d '{"query":"9addech les frais mta3 GLID?","limit":3}'
```

---

## 1. Où on en est (état réel au 2026-12-06)

**Sprint 1**
| Fait | Reste (TOI) |
|---|---|
| Auth JWT + rôles, catalogue complet, chat invité + claim, frontend Next.js intégré, QCM ML intégré | **Génération LLM des réponses** + **choix/justification du modèle** |

**Sprint 2**
| Fait (EK) | Reste (TOI) |
|---|---|
| SA-39/43/47 documents + sync vecteurs | — |
| SA-51 retrieval hybride BM25+dense+RRF + normalisation Arabizi/Derja | — |
| SA-52 réponse groundée **sans LLM** (extraits verbatim cités, refus, multilingue fr/ar/en/zh) — c'est ton **placeholder contractuel** | **Remplacer la génération extractive par ton LLM** |
| SA-56 harnais d'évaluation des réponses (refusal 1.0 / coverage 1.0 / groundedness 1.0) | **Benchmark de TON LLM** contre cette baseline |

---

## 2. Ce que tu dois faire — pas à pas

### Étape 1 : créer `backend/services/llm_service.py`
Un seul fichier neuf, avec une fonction du genre :

```python
def generate_grounded_answer(query: str, contexts: list[RetrievedChunk], language: str) -> str:
    """Prompt système : réponds UNIQUEMENT à partir des contextes fournis,
    dans la langue `language`, cite [1],[2]..., si les contextes ne suffisent
    pas → dis que tu ne sais pas."""
```

### Étape 2 : brancher dans `backend/services/answer_service.py`
Dans `grounded_answer()`, la partie `_assemble(citations, language)` (assemblage verbatim) est ton **point d'échange** :

```python
# avant (extractif, garanti sans hallucination)
answer = _assemble(supporting, language)
# après (ton LLM)
answer = llm_service.generate_grounded_answer(query, supporting, language)
```

**Contrat à ne JAMAIS casser** : `AnswerResponse {query, expanded_query, answer, refused, confidence, language, citations[]}`. La route `POST /api/rag/answer`, les tests et le frontend (`frontend/src/lib/api.ts`) en dépendent. Si ton LLM ne trouve pas de support → garder `refused=True` (la logique `supporting = [c for c in results if c.bm25_rank is not None]` est déjà écrite, réutilise-la).

### Étape 3 : tool calling (avec YE)
Exposer le backend comme outils pour l'agent de YE : `rag_search`, `rag_answer`, `list_programs`, `program_fees`, `admission_conditions`, `deadlines`, `qcm_submit`. La recette complète (schémas JSON des tools, exemples) est dans `docs/RAG_GUIDE.fr.md` §5.

### Étape 4 : benchmark de ton LLM
Réutiliser `backend/eval/answer_benchmark.py` + `eval/answer_queries.json` (9 requêtes étiquetées fr/tn/en dont 3 sans réponse). Métriques à produire : faithfulness (pas de chiffre inventé), citation recall, refusal accuracy, **fidélité de langue** (répondre en arabe/derja quand la question l'est), latence p50/p95, coût. Compare avec la baseline extractive (1.0/1.0/1.0) — sois honnête, tout chiffre doit sortir d'une exécution réelle.

---

## 3. Input → ton code → output

```
question utilisateur
  → [DÉJÀ FAIT] normalisation + retrieval hybride → chunks pertinents citables
  → [DÉJÀ FAIT] détection de langue (services/language_detect.py) → fr/ar/en/zh
  → [TOI] LLM : réponse fluide dans la langue, groundée sur les chunks, citations [1][2]
  → [DÉJÀ FAIT] AnswerResponse → frontend (bulle de chat) — rien à changer côté UI
```

---

## 4. Astuces — choix du LLM

- **Deux options** : (a) **API** — Grok (xAI), OpenAI, Gemini via une seule variable d'env ; (b) **local** — Ollama + un modèle (qwen2.5, mistral, llama3.1).
- **Ma recommandation** : développe d'abord avec une **API** (rapide, tool calling natif, bon arabe), et ajoute Ollama comme provider alternatif pour la démo sans internet. Fais un `LLM_PROVIDER` configurable exactement comme `EMBEDDING_PROVIDER` (mock/bge-m3) — le pattern existe déjà dans `services/embedding_service.py`, copie-le.
- **Critères de choix à justifier** (c'est demandé dans le Sprint 1) : qualité arabe/derja, tool calling, latence, coût, local vs cloud. Teste sur les 9 requêtes du benchmark, pas sur ton intuition.
- **Pièges Windows** : `NO_PROXY` contenant `[::1]` casse httpx ; console cp1252 → crash sur l'arabe (mettre `PYTHONUTF8=1`) ; ne pas importer `sentence_transformers` après un échec psycopg (segfault) — le backend Docker (Linux) n'est pas concerné.
- **Embeddings** : dimension 1024 (BGE-M3) fixée par la migration V4 — changer de modèle d'embeddings = nouvelle migration + ré-indexation = décision d'équipe, jamais en solo.

---

## 5. Avant de dire « c'est fini »

1. `python -m pytest -q` → 91 passed (tes modifs ne cassent pas les tests existants ; adapte `test_answer.py` si le format de réponse change, mais garde les assertions de groundedness/refus).
2. `python -m eval.answer_benchmark` → rapport JSON réel avec ton LLM.
3. Docker stack : `docker compose up -d --build` + test live en arabe et en derja.
4. Commit petit, sur une branche à toi issue de `integration/compass-ai`.

Questions → EK. Le contrat est stable, le reste est à toi.
