# Documentation API LLM Local & Mémoire US006 — SA-36 / SA-37 (`Ollama` / `gemma2:latest`)

Ce document décrit les endpoints REST connectés exclusivement à **Ollama local** avec le modèle **`gemma2:latest`** et à la mémoire conversationnelle temporaire **US006** (`SA-37`), sans appel cloud et sans intégration RAG (prévue au Sprint 2).

## 1. Architecture et périmètre

- **Routeur LLM** : `backend/api/routes/llm.py` enregistré dans `backend/api/router.py` sous le préfixe `/api/llm`.
- **Service LLM** : `OllamaLLMService` (`backend/services/llm_service.py`) avec client HTTP asynchrone `httpx.AsyncClient` (`stream=False`), nettoyage de l'historique et sélection sous budget de tokens (`num_ctx - num_predict`).
- **Mémoire conversationnelle US006** : `SessionMemoryService` (`backend/services/session_memory_service.py`) sur `ConversationSession` et `ConversationMessage` (`backend/db/models.py`, migration idempotente `V12__conversation_sessions_owner_key.sql`).
- **Schémas Pydantic v2** : `backend/schemas/llm.py` (`LLMChatRequest`, `LLMChatResponse`, `LLMHealthResponse`).
- **Configuration centralisée** : `backend/config/settings.py` (variables d'environnement documentées dans `backend/.env.example` et `.env.example`).
- **Comportement stateless / avec mémoire** :
  - Appel JWT **sans `session_id`** : conserve le mode strictement stateless de SA-36 (`session_id: null`, aucune écriture).
  - Appel JWT **avec `session_id`** (session créée via `POST /sessions` avec JWT ou session visiteur réclamée via `POST /api/chat/sessions/{id}/claim`) : charge l'historique US006 actif, envoie `[system, historique, question]` à Ollama, puis enregistre l'échange complet (`user` + `assistant` identique au texte retourné) de façon atomique après succès.
  - Appel **Visiteur** (`session_id` + `X-Session-Token` SA-28) : auto-initialise la `ConversationSession` US006 (`owner_key="guest:{session_id}"`) au premier échange et conserve le contexte des tours suivants.
  - La table SA-28 `chat_messages` reste inchangée par `/api/llm/chat`.
- **Sans RAG** : `rag_used` est toujours `false` (`services/retrieval.py`, `services/answer_service.py` et `api/routes/search.py` restent intacts).

---

## 2. Authentification et contrôle d'accès (Option A)

Les deux endpoints (`/api/llm/chat` et `/api/llm/health`) exigent une preuve d'accès valide :

1. **Utilisateur authentifié (JWT Bearer)** :
   - En-tête : `Authorization: Bearer <access_token>`
   - Validé par `get_current_user` (`backend/services/auth_service.py`).
   - Si un en-tête `Authorization` est fourni avec un schéma non Bearer, vide, malformé, invalide ou expiré, l'API rejette immédiatement avec **HTTP 401** (`unauthorized`, `invalid_token` ou `token_expired`) sans repli sur une session visiteur.

2. **Session visiteur invitée (`session_id` + `X-Session-Token`)** :
   - Session créée via `POST /api/chat/sessions`.
   - En-tête : `X-Session-Token: <session_token>`
   - Identifiant : `session_id` dans le JSON (`POST /api/llm/chat`) ou en query param `?session_id=<uuid>` (`GET /api/llm/health`).
   - Validé par `get_valid_session` (`backend/services/sessions.py`). Si le couple est incomplet, faux ou expiré, l'API renvoie **HTTP 403** (`invalid_session`).

3. **Isolation propriétaire US006 (`owner_key`)** :
   - JWT sur `POST /sessions` : associe `owner_key = "user:{user_id}"`. Tout JWT invalide ou malformé retourne **HTTP 401** sans jamais créer de session anonyme.
   - Visiteur sur `POST /api/llm/chat` : associe `owner_key = "guest:{session_id}"`.
   - Sessions héritées sans auth sur `/sessions` : `owner_key = NULL` (refusées sur `/api/llm/chat` authentifié avec **HTTP 403** `session_access_denied`).
   - Un utilisateur ne peut jamais lire ou écrire la mémoire d'un autre utilisateur (`403 session_access_denied` ou `401 unauthorized`).

4. **Absence de justificatif d'accès** sur `/api/llm/*` : renvoie **HTTP 401** (`unauthorized`).

---

## 3. Configuration et contrainte 100 % locale

Variables d'environnement configurables dans `.env` (via `Settings` dans `backend/config/settings.py`) :

| Variable | Défaut | Rôle / Validation |
|---|---|---|
| `LLM_PROVIDER` | `ollama` | Seul `ollama` est accepté (`ValidationError` sinon). |
| `OLLAMA_BASE_URL` | `http://127.0.0.1:11434` | Seuls les hôtes locaux `127.0.0.1`, `localhost`, `::1` et `host.docker.internal` (Docker -> hôte Windows) sont autorisés. Toute URL distante ou avec identifiants est rejetée. |
| `LLM_MODEL` | `gemma2:latest` | Modèle local sélectionné à l'issue de SA-33 et SA-34. |
| `LLM_TEMPERATURE` | `0.2` | Température d'inférence (`[0.0, 2.0]`). |
| `LLM_NUM_CTX` | `4096` | Taille de fenêtre de contexte (`[256, 32768]`). |
| `LLM_NUM_PREDICT` | `1024` | Nombre maximal de tokens générés (`[1, 8192]`). |
| `LLM_TIMEOUT_SECONDS` | `480.0` | Timeout HTTP global (`(0.0, 3600.0]`). |
| `LLM_KEEP_ALIVE` | `10m` | Durée de rétention du modèle en mémoire Ollama. |
| `LLM_SYSTEM_PROMPT` | *(prompt SmartCampus IIT/ISB)* | Consigne système anti-hallucination (contexte uniquement pour les questions de suivi, aucune preuve officielle, pas d'invention de frais/dates/admissions, orientation vers l'administration). |
| `SESSION_MEMORY_TTL_SECONDS` | `3600` | Durée de vie glissante des sessions US006 (en secondes). |
| `SESSION_MEMORY_MAX_MESSAGES` | `20` | Nombre maximal de messages récents conservés par session US006. |

---

## 4. Référence des endpoints

### `GET /api/llm/health`

Vérifie que le serveur Ollama local est joignable (`GET /api/tags`) et que le modèle configuré (`gemma2:latest`) est disponible localement.

- **Auth** : Bearer JWT ou `?session_id=<uuid>` + en-tête `X-Session-Token`.
- **Réponse `200 OK`** (`LLMHealthResponse`) :

```json
{
  "status": "ok",
  "provider": "ollama",
  "model": "gemma2:latest",
  "ollama_reachable": true,
  "model_available": true
}
```

### `POST /api/llm/chat`

Transmet une question validée au modèle local Ollama `/api/chat` (`stream: false`) sans RAG, avec mémoire US006 si `session_id` est fourni.

- **Auth** : Bearer JWT ou `session_id` dans le corps + en-tête `X-Session-Token`.
- **Corps de requête** (`LLMChatRequest`, `extra="forbid"`, trim automatique) :
  - `question` *(string, requis)* : 1 à 1000 caractères (`settings.max_message_length`).
  - `language` *(optionnel)* : `"fr"`, `"ar_tn"`, `"arabizi"` ou `"fr_tn"`.
  - `session_id` *(UUID optionnel)* : si omis avec JWT, exécution stateless (`session_id: null`). Si fourni, l'historique US006 est vérifié, dédupliqué si la question vient déjà d'être enregistrée sur `/sessions/{id}/messages`, filtré dans le budget de tokens (`num_ctx - num_predict`), puis l'échange complet (`user` + `assistant` identique à `answer`) est sauvegardé atomiquement uniquement en cas de succès Ollama.
- **Réponse `200 OK`** (`LLMChatResponse`) :
  - `answer` *(string)* : texte généré (nettoyé, jamais vide).
  - `model` *(string)* : modèle utilisé (`gemma2:latest`).
  - `provider` *(string)* : `"ollama"`.
  - `latency_seconds` *(float)* : latence HTTP bout-en-bout mesurée côté Backend.
  - `generation_latency_seconds` *(float | null)* : `prompt_eval_duration + eval_duration` rapporté par Ollama (en secondes).
  - `prompt_tokens` *(int | null)*, `completion_tokens` *(int | null)*, `total_tokens` *(int | null)*.
  - `tokens_per_second` *(float | null)* : débit de génération rapporté par Ollama.
  - `finish_reason` *(string)* : ex. `"stop"` ou `"length"`.
  - `truncated` *(bool)* : `true` si `finish_reason == "length"`.
  - `rag_used` *(bool)* : `false` dans SA-36/SA-37.
  - `history_messages_used` *(int)* : nombre de messages d'historique transmis à Ollama pour ce tour.
  - `session_id` *(UUID | null)* : identifiant transmis en entrée.

---

## 5. Gestion centralisée des erreurs

Toutes les erreurs passent par `AppError` (`backend/core/errors.py`) au format uniforme `{"error": {"code": "...", "message": "...", "details": ...}}`, sans jamais exposer de stack trace :

| Statut HTTP | Code | Cas déclencheur |
|---|---|---|
| `401` | `unauthorized` / `invalid_token` / `token_expired` | Absence de justificatif d'accès ou JWT Bearer invalide/expiré. |
| `403` | `invalid_session` / `session_access_denied` | Couple visiteur `(session_id, X-Session-Token)` invalide/expiré ou tentative d'accès à une session US006 d'un autre propriétaire. |
| `404` | `session_not_found` | Session US006 inexistante ou expirée (> `3600s`). |
| `422` | `validation_error` | Question vide/trop longue, champ inconnu (`extra="forbid"`), UUID invalide ou `language` non supporté. |
| `429` | `session_limit_reached` | Plafond de sessions actives US006 atteint (`1000`). |
| `502` | `llm_upstream_error` / `llm_invalid_response` | Erreur interne retournée par Ollama, JSON invalide ou réponse textuelle vide (aucune écriture en mémoire). |
| `503` | `llm_unavailable` / `llm_model_not_found` | Ollama local arrêté/injoignable ou modèle `gemma2:latest` absent (aucune écriture en mémoire). |
| `504` | `llm_timeout` | Dépassement du délai maximal d'inférence ou de health check (aucune écriture en mémoire). |
| `500` | `llm_internal_error` / `llm_config_error` | Exception interne inattendue ou configuration locale invalide. |
