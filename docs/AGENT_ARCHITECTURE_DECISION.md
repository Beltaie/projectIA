# SA-61 — Décision d'architecture agentique (Orchestration de l'agent IA)

> Epic **SA-59** : Orchestration de l'agent et orientation académique.  
> Ce document répond à **SA-61** : comparer les architectures possibles selon la complexité, le coût, les performances et les besoins du projet, et définir la frontière entre décisions de l'agent, traitements Backend et validations humaines.

---

## 1. Besoins du projet & contraintes

- **Multilingue & dialecte tunisien** : français, arabe standard, anglais, chinois, derja tunisien et **arabizi** (`9addech les frais mta3 GLID ?`). La normalisation (`backend/services/text_normalization.py`) et la détection de langue (`backend/services/language_detect.py`) existent déjà.
- **Zéro hallucination sur les faits structurés** : les tarifs (`tuition_fees`), dates limites (`deadlines`), conditions d'admission (`admission_conditions`) et programmes (`programs`) doivent provenir exclusivement de PostgreSQL ; les règlements et brochures proviennent du RAG hybride (`/api/rag/answer`).
- **Sécurité & contrôle d'accès** : distinction stricte `INVITE` (session anonyme avec `X-Session-Token`), `CANDIDAT` (JWT), `RESPONSABLE` (périmètre institution), `ADMINISTRATEUR`. Aucune mutation (ex. préinscription dans `applications`) sans authentification `CANDIDAT`, vérification des permissions, anti-spam/rate-limit et **confirmation humaine explicite**.
- **Gouvernance** : les sources et outils autorisés doivent être configurables dynamiquement via API pour le Dashboard responsable/admin (**SA-67**).

---

## 2. Comparaison des approches

| Critère | Option A : Routeur déterministe pur (règles + entités) | Option B : Agent LLM pur (ReAct / Tool Calling systématique) | Option C : Hybride — Routeur déterministe + LLM Tool Calling (Retenu) |
|---|---|---|---|
| **Complexité d'implémentation** | Faible (règles, regex, dictionnaires) | Moyenne à élevée (prompts, boucle multi-étapes, parsing JSON) | Moyenne (routeur léger en amont + boucle bornée pour cas complexes) |
| **Coût d'inférence** | Quasi nul (0 appel LLM sur la majorité des requêtes) | Élevé (1 à 3+ appels LLM par message utilisateur) | **Faible** (le LLM n'est appelé que si aucune règle ne s'applique et que `use_llm` est activé) |
| **Performance / Latence** | ~10–30 ms (PostgreSQL / RAG extractif) | 1,5 s – 8 s selon le modèle Ollama local | **Rapide** sur le chemin déterministe (PostgreSQL / RAG, non mesuré en charge) ; LLM uniquement en repli |
| **Fiabilité & Déterminisme** | Très élevée sur requêtes structurées | Risque de mauvais outil ou d'arguments inventés | **Très élevée** (le chemin rapide garantit l'outil exact ; le LLM gère l'ambiguïté) |
| **Gestion Arabizi / Derja** | Excellente via `text_normalization.py` (pas de tokeniseur custom requis) | Dépend du modèle local (souvent plus faible en arabizi) | **Optimale** : normalisation + entités en amont avant routage ou LLM |
| **Multi-tour & Orientation (SA-66)** | Rigide si l'utilisateur formule librement son profil | Très naturel pour poser des questions de clarification | **Naturel** : machine à états structurée pour le profil + LLM pour reformulation |

---

## 3. Décision retenue : Architecture Hybride (Option C)

1. **Normalisation en amont (sans tokeniseur supplémentaire)** : réutilisation directe de `expand_for_retrieval()` et `extract_entities()` (`text_normalization.py`) qui gèrent déjà l'arabizi, le derja et les entités (`IIT`, `ISB`, `GLID`, `PREPA`, années, montants).
2. **Sélection d'outil à deux niveaux (SA-62)** :
   - **Niveau 1 (Déterministe)** : si l'intention et les entités sont claires (ex. tarif d'un programme identifié, deadline, condition d'admission, question documentaire pure, demande d'orientation/QCM, demande de préinscription), le routeur sélectionne directement le ou les outils métier.
   - Le routage s'applique au texte normalisé (minuscules, sans accents, alias derja/arabizi) avec des **mots entiers** ; une question sur la procédure (« comment s'inscrire ? ») est distinguée d'une demande d'action (« je veux me préinscrire »).
   - **Niveau 2 (LLM fallback)** : uniquement si aucune règle ne s'applique et que `use_llm` est activé. Le LLM local (`llm_service.py`) choisit **un** outil parmi ceux **activés, autorisés pour le rôle et en lecture seule** : il ne peut jamais déclencher une opération qui modifie des données.
   - La réponse est construite uniquement à partir des sorties d'outils, avec des gabarits localisés (fr / en / ar ; le chinois retombe sur l'anglais — `agent_messages.py`). Les données du catalogue restent verbatim.
   - **Mémoire de conversation** (`agent_conversation_states`, migration V15) : le profil partiel et la question en attente sont conservés 2 h par conversation (compte candidat ou `session_id` visiteur). La réponse du candidat à une question de clarification est donc rattachée à l'orientation même sans mot-clé.
3. **Orientation personnalisée (SA-66)** : collecte guidée du profil candidat (`diplome`, `niveau`, `domaine`, `objectifs`, `budget_annuel`, `langue_formation`), comparaison déterministe avec les prérequis publiés (niveau de diplôme requis, moyenne minimale), les tarifs et la langue du catalogue PostgreSQL. Chaque raison ou avertissement provient du catalogue ou des réponses du candidat ; les formations non éligibles sont signalées et classées après les éligibles. Le modèle QCM n'est pas utilisé ici tant que le candidat n'a pas réellement passé le QCM (pas de score estimé).

---

## 4. Répartition des responsabilités

| Responsabilité | Agent IA (Décision / Dialogue) | Backend (Exécution / Sécurité) | Validation humaine |
|---|---|---|---|
| **Compréhension de l'intention & langue** | Détecte le besoin, extrait les indices de profil, formule la question de clarification si profil incomplet | Normalise arabizi/derja (`text_normalization.py`) et détecte la langue (`language_detect.py`) | — |
| **Sélection d'outil & paramètres** | Propose l'outil métier (`catalog_programs`, `catalog_fees`, `catalog_conditions`, `catalog_deadlines`, `rag_answer`, `orientation_recommend`, `pre_register`) | Vérifie que l'outil/source est activé dans `agent_tool_configs` (**SA-67**) et autorisé pour le rôle | Admin / Responsable active ou désactive les outils/sources via API |
| **Anti-boucle & Quotas** | — | Bloque les appels répétitifs (quota par outil sur 5 min + plafond de requêtes identiques par minute), par compte, par session visiteur ou à défaut par adresse IP. Compteurs en mémoire du processus : à déplacer vers Redis si plusieurs workers | — |
| **Accès aux données** | Synthétise uniquement les faits retournés | Exécute les requêtes PostgreSQL (catalogue, candidatures) et RAG (`answer_service.py`) | — |
| **Opérations avec effet de bord (Préinscription)** | Prépare le récapitulatif (programme, année, institution) et demande confirmation | Vérifie JWT (`CANDIDAT`), génère un jeton de confirmation en attente et n'insère dans `applications` qu'après validation | **Confirmation explicite du candidat requise** avant toute création/modification |

---

## 5. Garde-fous complémentaires (SA-63 / SA-67)

- La confirmation (`POST /api/agent/confirm`) revérifie la configuration de l'outil : un jeton émis avant la désactivation de `pre_register` est refusé (403) et annulé.
- La confirmation explicite ne peut pas être désactivée pour un outil qui modifie des données, et le rôle `INVITE` ne peut pas être ajouté à un outil qui exige une authentification (400).
- Point ouvert : la configuration est globale. Un `RESPONSABLE` la modifie pour toutes les institutions ; une configuration par institution (ou une modification réservée à l'`ADMINISTRATEUR`) reste à décider.
