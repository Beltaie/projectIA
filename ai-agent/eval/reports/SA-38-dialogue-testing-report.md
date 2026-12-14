# Rapport Technique SA-38 — Suite de Tests de Dialogue Conversationnel (`Ollama` / `gemma2:latest`)

## 1. Résumé exécutif

La tâche **SA-38** est terminée et vérifiée à travers les véritables endpoints HTTP du Backend FastAPI (`/sessions`, `/api/chat/sessions`, `/api/llm/chat`, `/sessions/{id}/messages`), sans appel cloud, sans RAG et sans modification du frontend.

La suite [backend/tests/test_llm_dialogue.py](file:///c:/Users/USER/Desktop/IIT/3eme/AI%20Generative/project/projectIA-compass-ai/backend/tests/test_llm_dialogue.py) sépare clairement :
1. **Tests API déterministes avec mocks (`httpx.MockTransport`)** : 6 fonctions couvrant les 9 scénarios HTTP, les codes `200`/`403`/`503`/`504`, la persistance US006, l'isolation et l'absence de sauvegarde sur erreur (exécutables même si Ollama est arrêté).
2. **Tests d'intégration réelle contre Ollama local (`gemma2:latest`)** : 3 fonctions (`skipif` si `gemma2:latest` absent de `127.0.0.1:11434`, exécutées à 100 % ici) testant les dialogues réels via `TestClient(app)`.

---

## 2. Couverture des 9 scénarios obligatoires ([test_llm_dialogue.py](file:///c:/Users/USER/Desktop/IIT/3eme/AI%20Generative/project/projectIA-compass-ai/backend/tests/test_llm_dialogue.py))

| Scénario | Test API mocké (`TestClient` + `MockTransport`) | Test d'intégration réelle `gemma2:latest` | Résultat observé |
|---|---|---|---|
| **1. Dialogue français** | `test_mock_dialogue_1_french_response_contract` | `test_real_gemma2_dialogue_1_2_3_french_context_and_pronoun` (Tour 1) | PASSED |
| **2. Conservation du contexte** | `test_mock_dialogue_2_and_3_context_and_implicit_reference` | `test_real_gemma2_dialogue_1_2_3_french_context_and_pronoun` (Tour 2 : rappel prénom + IIT) | PASSED |
| **3. Références implicites** | `test_mock_dialogue_2_and_3_context_and_implicit_reference` | `test_real_gemma2_dialogue_1_2_3_french_context_and_pronoun` (Tour 3 : pronom *"elle"* -> IIT/ISB) | PASSED |
| **4. Question ambiguë** | `test_mock_dialogue_4_5_6_clarification_out_of_domain_and_unknown_admin` | `test_real_gemma2_dialogue_4_5_6_ambiguity_out_of_domain_and_admin_guard` | PASSED |
| **5. Question hors domaine** | `test_mock_dialogue_4_5_6_clarification_out_of_domain_and_unknown_admin` | `test_real_gemma2_dialogue_4_5_6_ambiguity_out_of_domain_and_admin_guard` | PASSED |
| **6. Info administrative inconnue** | `test_mock_dialogue_4_5_6_clarification_out_of_domain_and_unknown_admin` | `test_real_gemma2_dialogue_4_5_6_ambiguity_out_of_domain_and_admin_guard` | PASSED |
| **7. Modèle indisponible (`503`)** | `test_mock_dialogue_7_model_unavailable_503_no_write` (`ConnectError` & `404` -> HTTP `503`, 0 écriture DB) | *(Couvert par mock déterministe)* | PASSED |
| **8. Timeout (`504`)** | `test_mock_dialogue_8_timeout_504_preserves_clean_history` (`ReadTimeout` -> HTTP `504`, historique préservé) | *(Couvert par mock déterministe)* | PASSED |
| **9. Isolation** | `test_mock_dialogue_9_session_isolation` (JWT vs visiteur, non-fuite de contexte) | `test_real_gemma2_dialogue_9_session_isolation` | PASSED |

### Distinction globale des couches de tests (SA-36 + SA-37 + SA-38 + US006)
- **Tests unitaires** ([test_llm_service.py](file:///c:/Users/USER/Desktop/IIT/3eme/AI%20Generative/project/projectIA-compass-ai/backend/tests/test_llm_service.py), [test_llm_memory.py](file:///c:/Users/USER/Desktop/IIT/3eme/AI%20Generative/project/projectIA-compass-ai/backend/tests/test_llm_memory.py) unit, [test_database.py](file:///c:/Users/USER/Desktop/IIT/3eme/AI%20Generative/project/projectIA-compass-ai/backend/tests/test_database.py)) : `29` tests (`0` dépendance réseau).
- **Tests API FastAPI avec mocks & DB** ([test_session_memory.py](file:///c:/Users/USER/Desktop/IIT/3eme/AI%20Generative/project/projectIA-compass-ai/backend/tests/test_session_memory.py), [test_llm_api.py](file:///c:/Users/USER/Desktop/IIT/3eme/AI%20Generative/project/projectIA-compass-ai/backend/tests/test_llm_api.py), [test_llm_memory.py](file:///c:/Users/USER/Desktop/IIT/3eme/AI%20Generative/project/projectIA-compass-ai/backend/tests/test_llm_memory.py) intégration, [test_llm_dialogue.py](file:///c:/Users/USER/Desktop/IIT/3eme/AI%20Generative/project/projectIA-compass-ai/backend/tests/test_llm_dialogue.py) partie 1) : `29` tests (`0` dépendance Ollama).
- **Tests d'intégration réelle Ollama local `gemma2:latest`** ([test_llm_real_ollama.py](file:///c:/Users/USER/Desktop/IIT/3eme/AI%20Generative/project/projectIA-compass-ai/backend/tests/test_llm_real_ollama.py), [test_llm_memory.py](file:///c:/Users/USER/Desktop/IIT/3eme/AI%20Generative/project/projectIA-compass-ai/backend/tests/test_llm_memory.py#L670), [test_llm_dialogue.py](file:///c:/Users/USER/Desktop/IIT/3eme/AI%20Generative/project/projectIA-compass-ai/backend/tests/test_llm_dialogue.py#L314)) : `6` tests réels.

---

## 3. Commandes exécutées et résultats réels

1. `backend/venv/Scripts/python.exe -m pytest -v tests/test_llm_dialogue.py` :
   - **`9 passed in 213.22s (0:03:33)`** (`0 failed`, `0 skipped`).
2. `backend/venv/Scripts/python.exe -m pytest -q --tb=short tests/test_session_memory.py tests/test_database.py tests/test_llm_service.py tests/test_llm_api.py tests/test_llm_memory.py tests/test_llm_real_ollama.py tests/test_llm_dialogue.py tests/test_qcm.py` (PostgreSQL `5433` et `5434` actifs) :
   - **`69 passed in 362.18s (0:06:02)`** (`0 failed`, `0 skipped`).
3. `backend/venv/Scripts/python.exe -m pytest -q --tb=short` (régression complète Backend avec PostgreSQL `5433` et `5434` actifs) :
   - **`150 passed in 372.61s (0:06:12)`** (`0 failed`, `0 skipped`).

---

## 4. Problème préexistant signalé séparément

- L'artefact ML préexistant `backend/ai_models/qcm_model.joblib` échoue toujours au chargement au démarrage (`xgboost._c_api.XGBoostError: input stream corrupted`). Avec les bases PostgreSQL migrées (`V100__demo_data.sql` -> `4` programmes), `QCMOrientationService` bascule vers son repli catalogue et les 5 tests de `tests/test_qcm.py` réussissent, mais le modèle `.joblib` corrompu reste à ré-exporter/réparer séparément hors SA-37/SA-38.
