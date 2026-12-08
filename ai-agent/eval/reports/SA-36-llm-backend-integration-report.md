# Rapport Technique SA-36 — Connexion du LLM Local (`Ollama` / `gemma2:latest`) au Backend FastAPI

## 1. Résumé exécutif

La tâche **SA-36** a été réalisée intégralement et vérifiée en environnement **100 % local** sur le projet **SmartCampus AI / Compass AI**.  
Le Backend FastAPI expose désormais deux endpoints REST stateless protégés permettant de communiquer avec le modèle **`gemma2:latest`** via **Ollama local** (`http://127.0.0.1:11434`), sans API cloud, sans clé d'API externe et sans intégration RAG (prévue au Sprint 2) :

- `POST /api/llm/chat` : génération stateless d'une réponse via Ollama `/api/chat` (`stream: false`), avec télémétrie complète et `rag_used: false`.
- `GET /api/llm/health` : vérification protégée de la joignabilité d'Ollama et de la disponibilité locale du modèle `gemma2:latest`.

---

## 2. Décisions d'architecture validées et respectées

1. **Contrôle d'accès (Option A)** :
   - Accepte un jeton **JWT Bearer** valide (`Authorization: Bearer <token>`, via `get_current_user`). En présence d'un en-tête `Authorization` malformé, vide, invalide ou expiré, l'API rejette immédiatement en HTTP `401` sans repli silencieux vers une session visiteur.
   - Accepte une **session visiteur valide** (`session_id` + en-tête `X-Session-Token`, via `get_valid_session`). Un couple incomplet, faux ou expiré renvoie HTTP `403` (`invalid_session`).
   - Refuse toute requête dépourvue de justificatif d'accès en HTTP `401` (`unauthorized`).
2. **API strictement stateless** :
   - `POST /api/llm/chat` n'écrit aucun message dans la table `chat_messages`. `session_id` est uniquement validé (pour les visiteurs) et répercuté dans la réponse JSON.
3. **Environnement Python isolé** :
   - Création de `backend/venv` (Python `3.13.7`), installation des dépendances de `backend/requirements.txt`, et vérification que `backend/venv` reste ignoré par Git (`backend/.gitignore`).
4. **Configuration locale et Docker** :
   - URL par défaut : `http://127.0.0.1:11434`.
   - Hôtes locaux autorisés par validation Pydantic : `127.0.0.1`, `localhost`, `::1`, `host.docker.internal` (pour exécution en conteneur Docker vers l'hôte).
   - Rejet systématique de tout autre provider (`LLM_PROVIDER != "ollama"`) et de toute URL distante, schéma non HTTP(S) ou URL contenant des identifiants.
5. **Endpoint de santé protégé (`GET /api/llm/health`)** :
   - Protégé par la même logique d'autorisation Option A (JWT Bearer ou `session_id` en query + `X-Session-Token`).
6. **Séparation stricte avec le RAG (Sprint 2)** :
   - Aucun appel RAG ; `rag_used` est fixé à `false` dans `OllamaLLMService` et `LLMChatResponse`.
   - `git diff` vide (`0` ligne modifiée) sur `backend/services/retrieval.py`, `backend/services/answer_service.py`, `backend/api/routes/search.py`, `backend/services/rag_service.py` et `backend/services/embedding_service.py`.

---

## 3. Inventaire des fichiers créés et modifiés

### Fichiers créés
- `backend/schemas/llm.py` : schémas Pydantic v2 `LLMChatRequest`, `LLMChatResponse` et `LLMHealthResponse` (`ConfigDict(protected_namespaces=())`, `extra="forbid"`, trim automatique et longueur bornée par `settings.max_message_length`).
- `backend/services/llm_service.py` : service asynchrone `OllamaLLMService` (`check_health`, `generate_chat_reply`, fabrique FastAPI `get_llm_service`) reposant sur `httpx.AsyncClient` avec mapping complet vers `AppError`.
- `backend/api/routes/llm.py` : routeur FastAPI (`prefix="/api/llm"`, tag `"llm"`) exposant `POST /api/llm/chat` et `GET /api/llm/health` avec dépendance d'autorisation `_authorize_llm_access`.
- `backend/tests/test_llm_service.py` : 24 tests unitaires (configuration locale/Docker, rejet des URLs/providers distants, validation Pydantic, payload `/api/chat`, télémétrie, gestion de toutes les erreurs Ollama via `httpx.MockTransport`).
- `backend/tests/test_llm_api.py` : 12 tests d'intégration API FastAPI (`TestClient`, Option A JWT & session visiteur, statelessness DB, validation `422`, propagation des erreurs `502`/`503`/`504`/`500` sans fuite de stack trace, préflight CORS).
- `backend/tests/test_llm_real_ollama.py` : 2 tests d'intégration réels contre Ollama local (`gemma2:latest`) couvrant `GET /api/llm/health` et `POST /api/llm/chat` (français avec JWT + Arabizi tunisien avec session visiteur stateless).
- `backend/docs/llm-api.md` : documentation complète des endpoints SA-36, schémas, paramètres et codes d'erreur.
- `ai-agent/eval/reports/SA-36-llm-backend-integration-report.md` : présent rapport.

### Fichiers modifiés
- `backend/config/settings.py` : ajout de `ALLOWED_LLM_PROVIDERS`, `ALLOWED_LOCAL_LLM_HOSTS`, champs LLM (`llm_provider="ollama"`, `ollama_base_url="http://127.0.0.1:11434"`, `llm_model="gemma2:latest"`, `llm_temperature=0.2`, `llm_num_ctx=4096`, `llm_num_predict=1024`, `llm_timeout_seconds=480.0`, `llm_keep_alive="10m"`, `llm_system_prompt`) et validateurs `validate_llm_provider` / `validate_ollama_base_url`.
- `backend/.env.example` et `.env.example` : documentation des variables d'environnement locales (y compris commentaire `http://host.docker.internal:11434` pour Docker).
- `backend/api/router.py` : enregistrement de `llm.router`.
- `backend/docs/api-design.md` : ajout de la section *LLM local (SA-36, stateless, sans RAG)* avec lien vers `llm-api.md`.

*(Note : `backend/requirements.txt` présentait déjà une modification antérieure à SA-36 et n'a pas été altéré.)*

---

## 4. Gestion centralisée des erreurs

Toutes les anomalies sont encapsulées dans `AppError` (`backend/core/errors.py`) au format JSON `{"error": {"code", "message", "details"}}` :

| Cas | Statut HTTP | Code retourné |
|---|---|---|
| Requête sans JWT ni session, en-tête `Authorization` malformé ou JWT invalide/expiré | `401` | `unauthorized` / `invalid_token` / `token_expired` |
| Session visiteur absente, invalide ou expirée (`session_id` / `X-Session-Token`) | `403` | `invalid_session` |
| Question vide/trop longue, `language` invalide, UUID invalide ou champ inattendu | `422` | `validation_error` |
| Serveur Ollama local injoignable | `503` | `llm_unavailable` |
| Modèle `gemma2:latest` absent d'Ollama local | `503` | `llm_model_not_found` |
| Timeout d'inférence ou de santé Ollama | `504` | `llm_timeout` |
| Erreur HTTP amont Ollama / JSON malformé / réponse vide | `502` | `llm_upstream_error` / `llm_invalid_response` |
| Exception interne imprévue ou configuration invalide | `500` | `llm_internal_error` / `llm_config_error` |

---

## 5. Résultats des tests et vérifications

### 5.1 Smoke test d'enregistrement des routes
- Commande : `backend/venv/Scripts/python.exe -c ...` vérifiant `app.routes`
- Résultat : `('/api/llm/chat', ('POST',))` et `('/api/llm/health', ('GET',))` enregistrées sans avertissement Pydantic.

### 5.2 Tests unitaires (`tests/test_llm_service.py`)
- Commande : `backend/venv/Scripts/python.exe -m pytest -v tests/test_llm_service.py`
- Résultat : **`24 passed in 0.13s`** (`0 failed`, `0 skipped`).

### 5.3 Tests d'intégration et tests réels sur Ollama local (`tests/test_llm_api.py` + `tests/test_llm_real_ollama.py`)
- Commande : `backend/venv/Scripts/python.exe -m pytest -v tests/test_llm_api.py tests/test_llm_real_ollama.py`
- Résultat : **`14 passed in 82.90s`** (`0 failed`, `0 skipped`), dont 12 tests d'intégration FastAPI mockés et 2 tests exécutés en réel contre Ollama local `gemma2:latest`.

### 5.4 Vérification live observée via `TestClient(app)` sur Ollama local (`gemma2:latest`)
Exécution directe des routes avec base SQLite en mémoire et serveur Ollama local sur `http://127.0.0.1:11434` :

- **`GET /api/llm/health`** (JWT) → HTTP `200` :
  `{"status": "ok", "provider": "ollama", "model": "gemma2:latest", "ollama_reachable": true, "model_available": true}`
- **`POST /api/llm/chat` (français, JWT)** → HTTP `200` :
  - `latency_seconds`: `11.832` (`generation_latency_seconds`: `11.3998`)
  - `prompt_tokens`: `126`, `completion_tokens`: `43`, `total_tokens`: `169`, `tokens_per_second`: `4.2`
  - `finish_reason`: `"stop"`, `truncated`: `false`, `rag_used`: `false`, `session_id`: `null`
  - Extrait de réponse : *"L'IIT Sfax propose des formations générales en informatique et en génie. Je n'ai pas accès à une liste exhaustive des spécialisations spécifiques offertes par l'IIT Sfax."* (respect de la consigne anti-hallucination).
- **`POST /api/llm/chat` (Arabizi tunisien, session visiteur)** → HTTP `200` :
  - `latency_seconds`: `39.799` (`generation_latency_seconds`: `39.4569`)
  - `prompt_tokens`: `129`, `completion_tokens`: `152`, `total_tokens`: `281`, `tokens_per_second`: `4.11`
  - `finish_reason`: `"stop"`, `truncated`: `false`, `rag_used`: `false`, `session_id`: répercuté (`d00d0967-300c-49b1-b849-6d610dbff966`)

### 5.5 Suite de non-régression complète du Backend
- **Baseline avant SA-36** (`backend/venv/Scripts/python.exe -m pytest -q`) :
  - `90 passed, 1 failed in 7.49s` (`tests/test_qcm.py::test_submit_qcm_anonymous_returns_recommendations_and_persists` échoue avec `len([]) == 3` lorsque PostgreSQL de test sur le port `5433` est arrêté et que `conftest.py` bascule vers SQLite `:memory:` vide sans programmes seedés).
- **Suite complète après SA-36** (`backend/venv/Scripts/python.exe -m pytest -q --tb=short`) :
  - **`128 passed, 1 failed in 44.74s`**
  - Détail : tous les **90 tests existants qui passaient** continuent de passer (**0 régression**), et les **38 nouveaux tests SA-36** (`24 + 12 + 2`) passent à 100 % (`0` test ignoré). Seul l'échec préexistant dans `tests/test_qcm.py` (dépendant d'une instance PostgreSQL `5433` seedée) demeure identique à la baseline.

### 5.6 Contrôles Git
- `git check-ignore -v backend/venv` → ignoré par `backend/.gitignore:2:venv/`.
- `git diff` sur les fichiers RAG (`retrieval.py`, `answer_service.py`, `search.py`, `rag_service.py`, `embedding_service.py`) → **0 caractère modifié**.

---

## 6. Limites connues et suite prévue

- Le test préexistant `tests/test_qcm.py::test_submit_qcm_anonymous_returns_recommendations_and_persists` nécessite le conteneur PostgreSQL de test sur le port `5433` (avec table `programs` peuplée) pour passer en intégration complète.
- Dans SA-36 (`rag_used=false`), le modèle répond sur ses connaissances générales et signale honnêtement l'absence des détails internes exacts ; le branchement du pipeline RAG sera réalisé au **Sprint 2** sans remettre en cause l'interface `/api/llm/*` stateless.
