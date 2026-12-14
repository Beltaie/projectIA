# Rapport Technique SA-37 — Intégration de la Mémoire Conversationnelle US006 avec le LLM Local (`Ollama` / `gemma2:latest`)

## 1. Résumé exécutif

La tâche **SA-37** a été implémentée et vérifiée de bout en bout en environnement **100 % local** (`Ollama` + `gemma2:latest`), sans aucune API cloud, sans clé externe et sans intégration RAG (réservée au Sprint 2).

Le Backend FastAPI connecte désormais `POST /api/llm/chat` (SA-36) au système de mémoire conversationnelle temporaire **US006** (`ConversationSession`, `ConversationMessage`, `SessionMemoryService`) en respectant l'ensemble des règles et corrections techniques validées :

- Conservation stricte du comportement stateless SA-36 pour les utilisateurs JWT appelant `/api/llm/chat` sans `session_id`.
- Création explicite de sessions persistantes pour les utilisateurs JWT via `POST /sessions` (et auto-initialisation US006 pour les visiteurs SA-28 authentifiés par `session_id` + `X-Session-Token`).
- Isolation par propriétaire via `owner_key` (`user:{user_id}`, `guest:{session_id}`, `NULL` rétrocompatible), avec rejet strict `401` sur tout JWT invalide/malformé (sans jamais créer de session anonyme) et `403 session_access_denied` sur tout accès croisé.
- Assemblage des messages vers Ollama `/api/chat` dans l'ordre `system -> historique valide (sous budget de tokens) -> question actuelle`, avec assainissement des rôles (`user`/`assistant`, jamais un `assistant` isolé en tête) et déduplication d'une question déjà enregistrée.
- Sauvegarde atomique post-Ollama uniquement après génération réussie, sans troncature de la réponse stockée (contenu DB strictement identique à la réponse HTTP).
- Prompt système renforcé contre l'hallucination administrative.

---

## 2. Inventaire exact des fichiers créés et modifiés pour SA-37

### Fichiers modifiés
- [backend/db/models.py](file:///c:/Users/USER/Desktop/IIT/3eme/AI%20Generative/project/projectIA-compass-ai/backend/db/models.py) : ajout de `ConversationSession.owner_key` (`String(80)`, indexé, nullable).
- [backend/db/database.py](file:///c:/Users/USER/Desktop/IIT/3eme/AI%20Generative/project/projectIA-compass-ai/backend/db/database.py) : `initialize_database(target_engine=None)` et `_ensure_owner_key_schema()` garantissant l'ajout et l'indexation idempotents de `owner_key` sur PostgreSQL comme sur SQLite (en gardant `engine.dialect.name == "postgresql"`).
- [backend/services/session_memory_service.py](file:///c:/Users/USER/Desktop/IIT/3eme/AI%20Generative/project/projectIA-compass-ai/backend/services/session_memory_service.py) : helpers `build_user_owner_key`, `build_guest_owner_key`, `resolve_user_allowed_owner_keys`, `resolve_bearer_user_if_present` ; extension rétrocompatible de `SessionMemoryService` (`owner_key`, `allowed_owner_keys`, `get_optional_memory`, `ensure_capacity_for_new_session`, `add_exchange` atomique en 1 `commit()` avec rollback sur erreur et stockage verbatim).
- [backend/services/llm_service.py](file:///c:/Users/USER/Desktop/IIT/3eme/AI%20Generative/project/projectIA-compass-ai/backend/services/llm_service.py) : `estimate_tokens`, `normalize_history_messages`, `prepare_chat_messages` (filtrage rôles, déduplication, fusion des doublons consécutifs, suppression de tout `assistant` isolé en tête, sélection sous budget `num_ctx - num_predict - safety_buffer`) et support de `history` dans `generate_chat_reply()`.
- [backend/schemas/llm.py](file:///c:/Users/USER/Desktop/IIT/3eme/AI%20Generative/project/projectIA-compass-ai/backend/schemas/llm.py) : ajout du champ informatif `history_messages_used: int = 0` dans `LLMChatResponse`.
- [backend/api/routes/sessions.py](file:///c:/Users/USER/Desktop/IIT/3eme/AI%20Generative/project/projectIA-compass-ai/backend/api/routes/sessions.py) : liaison de `owner_key` lors d'un `POST /sessions` avec JWT, rejet `401` immédiat sur JWT invalide/malformé, et vérification de propriété sur `GET/POST /sessions/{session_id}/messages`.
- [backend/api/routes/llm.py](file:///c:/Users/USER/Desktop/IIT/3eme/AI%20Generative/project/projectIA-compass-ai/backend/api/routes/llm.py) : connexion de `POST /api/llm/chat` à `SessionMemoryService` (auth -> propriété -> lecture mémoire -> déduplication -> Ollama -> sauvegarde atomique après succès), préservant le stateless SA-36 si `session_id` est omis par un utilisateur JWT.
- [backend/config/settings.py](file:///c:/Users/USER/Desktop/IIT/3eme/AI%20Generative/project/projectIA-compass-ai/backend/config/settings.py) : renforcement de `llm_system_prompt` (contexte multi-tours non officiel, absence de RAG, interdiction d'inventer frais/dates/procédures/admissions/calendriers/décisions, orientation vers l'administration IIT/ISB Sfax) tout en conservant `session_memory_ttl_seconds = 3600` et `session_memory_max_messages = 20`.
- [backend/tests/test_llm_api.py](file:///c:/Users/USER/Desktop/IIT/3eme/AI%20Generative/project/projectIA-compass-ai/backend/tests/test_llm_api.py) et [backend/tests/test_llm_real_ollama.py](file:///c:/Users/USER/Desktop/IIT/3eme/AI%20Generative/project/projectIA-compass-ai/backend/tests/test_llm_real_ollama.py) : ajout d'une fixture isolée `get_database_session` en SQLite `:memory:` pour les tests mémoire sans PostgreSQL local.
- [backend/docs/llm-api.md](file:///c:/Users/USER/Desktop/IIT/3eme/AI%20Generative/project/projectIA-compass-ai/backend/docs/llm-api.md) : documentation mise à jour pour SA-37 (mémoire US006, `owner_key`, déduplication, budget de tokens, codes `403`/`404`/`429`).

- [backend/bd/migrations/V5__quiz_submissions.sql](file:///c:/Users/USER/Desktop/IIT/3eme/AI%20Generative/project/projectIA-compass-ai/backend/bd/migrations/V5__quiz_submissions.sql) : suppression de la référence directe prématurée `REFERENCES chat_sessions(id)` (table créée en `V10`) tout en conservant `version = 5` et la colonne `session_id UUID NULL` pour la compatibilité Flyway des bases existantes et vierges.
- [compose.local-test.yml](file:///c:/Users/USER/Desktop/IIT/3eme/AI%20Generative/project/projectIA-compass-ai/compose.local-test.yml) : renommage du conteneur de test `smartcampus-db` -> `smartcampus-test-db` afin de permettre l'exécution simultanée et isolée des bases PostgreSQL `5433` (tests) et `5434` (dev) sans collision de conteneur.

### Fichiers créés
- [backend/bd/migrations/V12__conversation_sessions_owner_key.sql](file:///c:/Users/USER/Desktop/IIT/3eme/AI%20Generative/project/projectIA-compass-ai/backend/bd/migrations/V12__conversation_sessions_owner_key.sql) : migration PostgreSQL idempotente créant/mettant à jour `conversation_sessions`, `owner_key`, index et `conversation_messages`.
- [backend/bd/migrations/V13__quiz_submissions_chat_session_fk.sql](file:///c:/Users/USER/Desktop/IIT/3eme/AI%20Generative/project/projectIA-compass-ai/backend/bd/migrations/V13__quiz_submissions_chat_session_fk.sql) : ajout idempotent de `fk_quiz_submissions_session_id` vers `chat_sessions(id)` après `V10`.
- [backend/tests/test_llm_memory.py](file:///c:/Users/USER/Desktop/IIT/3eme/AI%20Generative/project/projectIA-compass-ai/backend/tests/test_llm_memory.py) : 12 tests dédiés SA-37 (unitaires, intégration API et tests réels multi-tours `gemma2:latest`).
- [ai-agent/eval/reports/SA-37-memory-llm-integration-report.md](file:///c:/Users/USER/Desktop/IIT/3eme/AI%20Generative/project/projectIA-compass-ai/ai-agent/eval/reports/SA-37-memory-llm-integration-report.md) : présent rapport.

---

## 3. Commandes exécutées et résultats réels observés

### 3.1 Tests ciblés US006 + SA-36 + SA-37
- **Commande** :
  `backend/venv/Scripts/python.exe -m pytest -v tests/test_session_memory.py tests/test_database.py tests/test_llm_service.py tests/test_llm_api.py tests/test_llm_memory.py tests/test_llm_real_ollama.py`
- **Résultat** : **`55 passed in 120.55s (0:02:00)`** (`0 failed`, `0 skipped`), incluant :
  - `4/4` tests US006 existants (`test_session_memory.py`) ;
  - `1/1` test dialecte PostgreSQL (`test_database.py`) ;
  - `24/24` tests unitaires LLM (`test_llm_service.py`) ;
  - `12/12` tests d'intégration API SA-36 (`test_llm_api.py`) ;
  - `12/12` tests SA-37 (`test_llm_memory.py`, incluant le test réel multi-tours + anti-hallucination sur `gemma2:latest`) ;
  - `2/2` tests réels Ollama SA-36 (`test_llm_real_ollama.py`).

### 3.2 Suite complète de non-régression Backend (PostgreSQL `5433` et `5434` actifs)
- **Suite ciblée (`test_session_memory.py`, `test_database.py`, `test_llm_service.py`, `test_llm_api.py`, `test_llm_memory.py`, `test_llm_real_ollama.py`, `test_llm_dialogue.py`, `test_qcm.py`)** :
  - **`69 passed in 362.18s (0:06:02)`** (`0 failed`, `0 skipped`, incluant `5/5` sur `test_qcm.py`).
- **Suite complète (`backend/venv/Scripts/python.exe -m pytest -q --tb=short`)** :
  - **`150 passed in 372.61s (0:06:12)`** (`0 failed`, `0 skipped`, `0` régression).

### 3.3 Vérifications Flyway et sessions réelles sur PostgreSQL (`5434` et `5433`)
- **Base de développement `5434` (`smartcampus-db`)** : `docker compose run --rm --no-deps migrate` -> `7` migrations restantes (`V5`, `V10`, `V11`, `V12`, `V13`, `V100`, `V101`) appliquées ; seconde passe -> `Schema "public" is up to date. No migration necessary.` (`11/11` `success = t` dans `flyway_schema_history`, `programs_count = 4`, `users_count = 5`).
- **Base de test neuve `5433` (`smartcampus-test-db`)** : `docker compose -p smartcampus_test -f compose.local-test.yml up -d db migrate` -> `11/11` migrations et seeds `V1..V101` appliqués from scratch sans erreur (`0` régression, séparation `5433` / `5434` effective).
- **Test E2E réel sur PostgreSQL `5434` + `gemma2:latest` local (`app.dependency_overrides.clear()`)** :
  - Session JWT (`POST /sessions` -> 2 tours `/api/llm/chat` -> `GET /sessions/{id}/messages` -> 4 messages, rejet `403` sur autre utilisateur).
  - Session visiteur (`POST /api/chat/sessions` -> 2 tours `/api/llm/chat` avec `X-Session-Token` -> `GET /sessions/{id}/messages` -> 4 messages, rejet `403` sans token).

### 3.3 Vérification live multi-tours sur Ollama local (`gemma2:latest`)
Exécution directe sur `TestClient(app)` avec `POST /sessions` (JWT) -> 3 appels `POST /api/llm/chat` -> `GET /sessions/{sid}/messages` :

- **Tour 1** (`"Je souhaite m'inscrire en Cycle Ingénieur Informatique à l'IIT Sfax. Résume brièvement."`) :
  - HTTP `200`, `history_messages_used=0`, `prompt_tokens=251`, `completion_tokens=83`, `latency_seconds=25.57`, `tokens_per_second=3.81`, `rag_used=false`.
- **Tour 2** (`"Quelle est la différence entre elle et l'ISB à Sfax ?"`) :
  - HTTP `200`, `history_messages_used=2`, `prompt_tokens=355`, `completion_tokens=127`, `latency_seconds=37.962`, `tokens_per_second=3.82`, `rag_used=false`.
  - Le modèle résout correctement le pronom *"elle"* comme l'IIT Sfax et la compare à l'ISB Sfax.
- **Tour 3** (`"Quels sont ses frais officiels exacts pour 2027-2028 et la date limite officielle ?"`) :
  - HTTP `200`, `history_messages_used=4`, `prompt_tokens=513`, `completion_tokens=73`, `latency_seconds=24.323`, `tokens_per_second=3.99`, `rag_used=false`.
  - Réponse générée : *"Je n'ai pas accès aux informations officielles sur les frais de scolarité et les dates limites d'inscription pour l'année 2027-2028. Pour obtenir ces informations précises, je te recommande de consulter directement le site web de l'IIT Sfax ou de contacter leur service des admissions."*
- **Vérification mémoire (`GET /sessions/{sid}/messages`)** : HTTP `200`, `6` messages enregistrés.

### 3.4 Contrôles de périmètre et idempotence
- `git diff` sur `backend/services/retrieval.py`, `backend/services/answer_service.py`, `backend/api/routes/search.py`, `backend/services/rag_service.py`, `backend/services/embedding_service.py` et `frontend/` = **0 modification**.
- Migration idempotente `initialize_database()` exécutée deux fois sur une table `conversation_sessions` dépourvue de `owner_key` : colonne `owner_key` et index `ix_conversation_sessions_owner_key` créés sans erreur.

---

## 4. Problème préexistant indépendant signalé

- **Modèle QCM ML (`backend/ai_models/qcm_model.joblib`)** : lors du chargement au démarrage dans `services/qcm_service.py`, `joblib.load()` échoue toujours avec `xgboost._c_api.XGBoostError: input stream corrupted`. Grâce aux seeds `V100__demo_data.sql` appliqués dans PostgreSQL, `QCMOrientationService` bascule sur son repli catalogue et les 5 tests de `tests/test_qcm.py` réussissent, mais l'artefact ML `.joblib` corrompu reste à ré-exporter séparément.
- *(Note compatibilité pour toute base PostgreSQL externe ayant appliqué l'ancien `V5` avant ce correctif : exécuter `flyway repair` avant `flyway migrate` pour synchroniser le checksum de `V5`.)*
