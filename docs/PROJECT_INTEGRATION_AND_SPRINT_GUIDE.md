# Compass AI — Guide d'Intégration Projet & Sprints

> Branche de référence : `integration/compass-ai` — baseline d'équipe validée.
> Fondations : backend EK (`backend/`, FastAPI + SQLAlchemy 2.0 + PostgreSQL/pgvector) + frontend collègue (Next.js 16) + modèle ML QCM collègue (scikit-learn).
> Date : 2026-12-06.

---

## 1. Rapport d'intégration (chaque modification)

### 1.1 Ce qui a été extrait du dossier collègue (`smartcampus-ai`)

| Élément | Décision | Détail |
|---|---|---|
| **Frontend Next.js** (`frontend/`) | **INTÉGRÉ** | Remplace l'ancien frontend Vite d'EK (conservé dans l'historique git). Copie sans `node_modules`, `.next`, `.git`, `tsconfig.tsbuildinfo`. |
| **Modèle ML QCM** (`ai_models/qcm_model.joblib`, `qcm_label_encoder.joblib`) | **INTÉGRÉ** | Copiés dans `backend/ai_models/`. Pipeline scikit-learn + LabelEncoder, nécessite `scikit-learn==1.6.1` (épinglé). |
| **Service QCM** (`app/services/qcm_service.py`) | **ADAPTÉ** | Réécrit dans `backend/services/qcm_service.py` : même chemin ML (`predict_proba` → top-3), fallback adapté au modèle `Program` d'EK (`name_fr`, `track`, `institution.code`). |
| **Route QCM** (`app/api/qcm.py`) | **ADAPTÉE** | `backend/api/routes/qcm.py` → `POST /api/qcm/submit`, auth optionnelle, réservé rôle CANDIDAT, contrôles de session (404/403/410), persistance `QuizSubmission`. |
| **`ai_service.py` collègue (RAG JSON + LLM local)** | **NON INTÉGRÉ (volontaire)** | Dupliquerait le RAG SA-51 déjà livré (pgvector, BM25, RRF, normalisation). La génération LLM reste le travail Sprint 1 de ML/Malik sur la base du RAG d'EK. |
| **Backend FastAPI collègue** (`app/`) | **NON INTÉGRÉ** | Le backend EK reste la fondation (contrats, migrations Flyway, tests). |

### 1.2 Fichiers créés / modifiés côté backend (commit `23c1852`)

- `backend/ai_models/qcm_model.joblib`, `qcm_label_encoder.joblib` — modèles entraînés (collègue).
- `backend/services/qcm_service.py` — service d'orientation adapté.
- `backend/schemas/qcm.py` — `QCMSubmit`, `QCMRecommendation`, `QCMResult`.
- `backend/models/qcm.py` — table `quiz_submissions` (user_id/session_id optionnels, FK ON DELETE SET NULL).
- `backend/bd/migrations/V5__quiz_submissions.sql` — migration Flyway (appliquée sur PG dev 5434 et vérifiée par pglast).
- `backend/api/routes/qcm.py` + enregistrement dans `backend/api/router.py`.
- `backend/services/auth_service.py` — ajout `get_optional_current_user` (401 → None).
- `backend/requirements.txt` — `joblib>=1.4`, `pandas>=2.2`, `scikit-learn==1.6.1`, `xgboost>=2.1`.
- `backend/tests/test_qcm.py` — 5 tests (service, anonyme 200+persisté, candidat 200, responsable 403, session inconnue 404).

### 1.3 Fichiers créés / modifiés côté frontend

- `frontend/` — application Next.js 16.4.6 / React 19.3.0 de la collègue (pages `/`, `/qcm`, `/candidat`, `/admin` ; composants `ChatBox`, `ProgramCatalog`, `AuthModal`, `SiteHeader` ; `AuthContext` avec token localStorage).
- `frontend/src/lib/api.ts` — **seul fichier réécrit** : couche d'adaptation vers les contrats EK (préfixe `/api`). Tous les autres composants sont inchangés.

### 1.4 Adaptations clés dans `frontend/src/lib/api.ts`

| Fonction UI | Contrat backend EK | Adaptation |
|---|---|---|
| `loginUser` | `POST /api/auth/login` (JSON `{email,password}` → `TokenResponse`) | L'UI envoyait du form-urlencoded → JSON. |
| `registerUser` | `POST /api/auth/register` (`first_name`/`last_name`) | `full_name` scindé en prénom/nom. |
| `getMe` | `GET /api/auth/me` → `UserOut` | `first_name+last_name` → `full_name` ; rôle mis en minuscules. |
| `createChatSession` | `POST /api/chat/sessions` → `{session_id, session_token}` | Le `session_token` (montré une seule fois) est stocké dans localStorage et renvoyé via le header `X-Session-Token`. |
| `getSessionMessages` | `GET .../messages` → `MessagePage{items}` | `role` → `sender`. |
| `sendChatMessage` | `POST .../messages` ne stocke que le message **utilisateur** | La bulle assistant est construite côté client via `POST /api/rag/search` (top-3 passages + citations : titre, page, institution). **Affichage documentaire temporaire** jusqu'à la génération LLM (ML). |
| `linkSessionToUser` | `POST /api/chat/sessions/{id}/claim` | Renommé `/link` → `/claim`, header session ajouté. |
| `getPrograms` | `GET /api/programs` (filtres `institution_id`, `track`) + `GET /api/programs/{id}` | Détails (frais, conditions d'admission) chargés par programme ; recherche texte `q` filtrée côté client (insensible aux accents). |
| `createProgram` (admin) | `POST /api/programs/` | Résolution `school` → `institution_id` via `/api/institutions` ; frais/conditions non couverts par cet endpoint. |
| `updateProgram` / `deactivateProgram` | **Pas d'endpoint backend** | Erreur explicite « à livrer » (PUT/DELETE admin). |
| `createApplication`, `getMyApplications`, `getApplications`, `updateApplicationStatus`, `createInterview`, `getMyInterviews`, `updateInterview` | **`/api/applications`, `/api/interviews` à venir (WG)** | Chemins préfixés `/api`, prêts ; échec clair tant que non livrés. |
| `submitQCM` | `POST /api/qcm/submit` | Contrat identique (mêmes champs). |

### 1.5 Git

- Branche créée : `integration/compass-ai` (depuis `dcbb90e`). Aucune branche supprimée ; les travaux existants restent référencés.
- Commits : `23c1852` (ML QCM backend), puis frontend + docs (commit suivant).

---

## 2. Architecture globale

```mermaid
flowchart LR
    subgraph FE["Frontend Next.js 16 (collègue, adapté)"]
        UI[Pages: / /qcm /candidat /admin]
        CTX[AuthContext - token localStorage]
        APIL[lib/api.ts - couche d'adaptation]
        UI --> CTX --> APIL
    end

    subgraph BE["Backend FastAPI (EK - fondation)"]
        AUTH[/api/auth register-login-me/]
        CHAT[/api/chat sessions visiteur + claim/]
        CAT[/api programs institutions/]
        RAG[/api/rag/search hybride/]
        QCMR[/api/qcm/submit/]
        DOCS[/api/documents upload-versions/]
        SVC_Q[QCMOrientationService sklearn]
        SVC_R[RetrievalService BM25+dense+RRF]
        SVC_N[Normalisation Arabizi/Derja v2]
        SVC_E[Embeddings mock ou BGE-M3 1024d]
    end

    subgraph DB["PostgreSQL 16 + pgvector (Docker, port hote 5434)"]
        T1[(users, programs, institutions, fees)]
        T2[(chat_sessions, chat_messages)]
        T3[(documents, chunks, embeddings vector 1024 HNSW)]
        T4[(quiz_submissions - V5)]
    end

    APIL -->|JSON /api| AUTH & CHAT & CAT & RAG & QCMR
    QCMR --> SVC_Q
    RAG --> SVC_R --> SVC_N
    SVC_R --> SVC_E
    AUTH & CHAT & CAT & SVC_Q & SVC_R & DOCS --> DB
```

### Flux de données principaux

1. **Chat visiteur** : `POST /api/chat/sessions` → `{session_id, session_token}` (token stocké côté client) → `POST .../messages` avec `X-Session-Token` (message utilisateur persisté) → le frontend interroge `POST /api/rag/search` et affiche les extraits cités. Après connexion, `POST .../claim` rattache la session au compte.
2. **Recherche RAG (SA-51)** : requête → normalisation v2 (arabizi `9addech`→`combien/prix/fee...`, alias Derja, entités GLID/IIT...) → expansion `expand_for_retrieval` (termes originaux **conservés**) → BM25 + dense cosine (pgvector) → fusion RRF (k=60) → résultats avec citations (document, page, institution).
3. **QCM d'orientation** : `POST /api/qcm/submit` → `QCMOrientationService.predict_orientation` → features `[bac_section, moyenne_bac, 5 scores intérêts, budget]` → `model.predict_proba` → top-3 → `label_encoder.inverse_transform` → recommandations `{code,label,school,score_percent}` + persistance `quiz_submissions`. Fallback heuristique si joblib/pandas indisponibles.
4. **Documents (SA-39/43/47)** : upload → versions (index unique partiel : 1 version active) → chunking → embeddings 1024d (mock déterministe par défaut, `EMBEDDING_PROVIDER=bge-m3` pour le vrai modèle) → `document_chunks`/`document_embeddings` synchronisés PostgreSQL↔vector.

---

## 3. Guide Sprint 1 (état & reste à faire)

**Livré (validé par tests)** : auth JWT (register/login/me, rôles CANDIDAT/RESPONSABLE/ADMINISTRATEUR), catalogue programmes + frais + conditions + deadlines, sessions de chat visiteur avec claim, pipeline documentaire complet, RAG hybride avec normalisation tunisienne, benchmark retrieval (BGE-M3 réel : Recall@5 1.000, MRR 0.925–0.950), migrations Flyway V1–V5 validées sur pgvector/pg16.

**Reste à faire (NE PAS faire à la place des propriétaires)** :
- **ML/Malik** : sélection & justification du modèle LLM et génération fluide — branchable en remplacement du générateur extractif de `POST /api/rag/answer` (contrat `AnswerResponse` stable, citations conservées) ; le frontend (`ragAnswer()` dans `frontend/src/lib/api.ts`) consomme déjà ce contrat.
- **YE** : sélection/intégration d'architecture, orchestration agent.
- Chacun : voir les fiches `handoff-sprint2/EK-vers-*.md` (contrats exacts, exemples curl, pièges Windows).

---

## 4. Guide Sprint 2 (epics)

| Epic | Propriétaire | État | Point d'accroche dans cette intégration |
|---|---|---|---|
| SA-39/43/47/51 Documents & RAG | **EK** | **Terminé** | `/api/documents`, `/api/rag/search`, normalisation v2, pgvector 1024d. |
| SA-52 Réponse groundée aux candidats | **EK** (générateur extractif) → **ML** (LLM) | **Terminé (extractif)** | `POST /api/rag/answer` (`services/answer_service.py`) : extraits verbatim + citations + refus si aucune source ; **réponse dans la langue détectée** (fr/ar/en/zh, `services/language_detect.py`). ML remplace le générateur derrière `AnswerResponse` sans toucher routes/front. |
| SA-56 Évaluation du RAG | **EK** | **Terminé (retrieval + réponses)** | `python -m eval.retrieval_benchmark` (Recall@5/MRR) et `python -m eval.answer_benchmark` (refusal_accuracy, citation_coverage, verbatim_groundedness) ; rapports JSON dans `backend/eval/`. |
| SA-int QCM ML | collègue ML → intégré par EK | **Terminé** | `POST /api/qcm/submit`, `backend/services/qcm_service.py`, V5. |
| Orchestration agent (SA-59/60/64) | **YE** | À faire | Consommer `/api/rag/search` ; sessions via `/api/chat`. |
| Génération LLM + évaluation | **ML** | À faire | Remplacer `ragAnswer()` côté frontend par un endpoint de génération. |
| Services candidat : préinscription/équivalence, entretiens (SA-68/69/73/77) | **WG** | À faire | Le frontend appelle déjà `/api/applications*` et `/api/interviews*` (contrats dans `frontend/src/lib/api.ts`) ; créer ces routes côté backend. |
| Admin : PUT/DELETE programmes | à affecter | À faire | `updateProgram`/`deactivateProgram` lèvent une erreur explicite en attendant. |

---

## 5. Guide développeur (démarrage)

Documentation RAG détaillée en 4 langues (architecture globale + détaillée, liaisons entre composants, intégration LLM + tool calling + benchmark LLM, reste à faire, onboarding nouveau PC) :
[`docs/RAG_GUIDE.fr.md`](RAG_GUIDE.fr.md) · [`docs/RAG_GUIDE.en.md`](RAG_GUIDE.en.md) · [`docs/RAG_GUIDE.ar.md`](RAG_GUIDE.ar.md) · [`docs/RAG_GUIDE.zh.md`](RAG_GUIDE.zh.md)

```bash
# 1. Base de données (Docker ; port hôte 5434 car un postgres natif Windows occupe 5432)
docker compose up -d db

# 2. Migrations Flyway (V1-V5 + seeds) — si la base est vierge
#    via docker run flyway/flyway:10 (voir handoff-sprint2/schema-global-sprint2.md)

# 3. Backend
cd backend
pip install -r requirements.txt        # scikit-learn==1.6.1 obligatoire pour le modèle QCM
python -m pytest -q                    # 86 tests attendus
python -m uvicorn main:app --port 8000

# 4. Frontend
cd frontend
npm install
npm run dev                            # http://localhost:3000, API sur http://127.0.0.1:8000
```

**Pièges connus (Windows)** :
- `NO_PROXY` contenant `[::1]` casse httpx → `export NO_PROXY="localhost,127.0.0.1,::1"`.
- Segfault si `import sentence_transformers` **après** un échec de connexion psycopg → précharger sentence_transformers (déjà fait dans `backend/eval/retrieval_benchmark.py`).
- Le modèle `qcm_model.joblib` exige un scikit-learn de l'ère 1.6 (`_RemainderColsList`).
- Encodage console : `sys.stdout.reconfigure(encoding="utf-8")` pour l'arabe.

**Vérifications rapides** :
```bash
curl -X POST http://127.0.0.1:8000/api/qcm/submit -H "Content-Type: application/json" \
  -d '{"bac_section":"Maths","bac_average":15.5,"score_logique_code":9,"score_business_finance":4,"score_sante_biologie":3,"score_creativite_design":5,"score_ingenierie_meca_civil":7,"budget_annuel":8000,"answers":{}}'
curl -X POST http://127.0.0.1:8000/api/rag/search -H "Content-Type: application/json" \
  -d '{"query":"9addech les frais mta3 GLID?","limit":3}'
```

---

## 6. Statut final

| Vérification | Résultat |
|---|---|
| Tests backend (`python -m pytest -q`) | **86 passed** (81 existants + 5 QCM) — SQLite ET PostgreSQL |
| Migrations Flyway V1–V5 sur pgvector/pg16 | **Appliquées** (V5 out-of-order sur dev 5434) |
| Démarrage backend (uvicorn, PG 5434) | **OK** |
| Connectivité base de données | **OK** (PostgreSQL réel, plus de bascule SQLite) |
| `POST /api/qcm/submit` (ML réel) | **OK** — top-3 prédit, `submission_id=1` persisté |
| `POST /api/rag/search` | **OK** — expanded_query + entités (`GLID` détecté) ; `results: []` car aucun document seedé sur la base dev (pipeline validé par les tests et le benchmark BGE-M3) |
| `GET /api/programs` | **OK** |
| Build frontend (`next build`) | Voir rapport de fin de session |
| Candidatures / entretiens (`/api/applications`, `/api/interviews`) | **Non testé** — endpoints WG non livrés (erreur explicite côté UI) |
| PUT/DELETE admin programmes | **Non disponible** — endpoint à livrer (erreur explicite côté UI) |
| Génération LLM des réponses chat | **Non intégré** — relève de ML ; le chat affiche les extraits RAG cités en attendant |
