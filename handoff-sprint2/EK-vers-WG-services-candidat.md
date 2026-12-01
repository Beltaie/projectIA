# EK → WG — Services candidat (SA-68 / SA-69 / SA-73 / SA-77)

## 1. Ce que j'ai fait (EK) — et ce qui te concerne

Périmètre livré, testé (81 tests) et commité sur `EK/SA-39-51_documents-rag` : gestion documentaire (SA-39), préparation des documents (SA-43), sync PostgreSQL↔vecteurs (SA-47), recherche hybride RAG (SA-51).

**Ce que j'ai ajouté en base (migrations Flyway V3 + V4, déjà appliquées sur le DB dev)** — uniquement des **nouvelles tables**, aucune modification des tables que tu utilises :

- `documents`, `document_versions`, `sync_jobs`, `document_chunks` (avec `vecteur vector(1024)`, index HNSW).

**Ce que je n'ai PAS touché** (ton périmètre reste intact) : `users`, `applications`/tables candidat, `programs`, `tuition_fees`, `deadlines`, `admission_conditions`, `institutions`, `chat_sessions`. Tes services candidat s'appuient sur ces tables sans conflit avec mes migrations.

## 2. Ce que tu peux réutiliser au lieu de le refaire

1. **`POST /api/rag/search` (public)** : si un candidat pose une question documentaire (« que dit le règlement sur le rattrapage ? », « quelles pièces pour le dossier ? »), appelle cet endpoint — réponses avec citations (document, page). Contrat détaillé dans le fichier `EK-vers-YE-orchestration-agent.md` (même section 2).
2. **API catalogue structurées (Sprint 1)** : pour les questions candidat typiques — frais exacts (`tuition_fees`), dates limites (`deadlines`), conditions d'admission (`admission_conditions`), passerelles (`program_pathways`) — utilise les tables/API existantes, **pas** le RAG. Règle : donnée structurée → SQL/API ; règlement et brochures → RAG.
3. **Upload de documents (SA-39)** : les RESPONSABLE peuvent déjà déposer les brochures/règlements officiels (`POST /api/documents/upload`, PDF/DOCX uniquement, rôle RESPONSABLE ou ADMINISTRATEUR). Ces documents deviennent automatiquement cherchables après `POST /api/documents/sync-jobs/run`. Si tes services candidat ont besoin de documents officiels indexés, c'est le circuit — ne crée pas un deuxième stockage.

## 3. Points d'attention pour ton intégration

- **Auth** : mes routes documents exigent RESPONSABLE/ADMINISTRATEUR ; `/api/rag/search` est public. Tes routes candidat gardent leur propre RBAC (CANDIDAT) — je n'y touche pas.
- **Une seule version active par document** est cherchable : si un responsable remplace un règlement, l'ancien cesse automatiquement d'apparaître dans les réponses candidat. Pas de purge à faire côté candidat.
- **`entities`** dans la réponse de search (`programs`, `years`, `amounts`, `institutions`) peut t'aider à pré-remplir des filtres candidat (ex. programme détecté dans la question).
- Ne duplique **jamais** un tarif dans ton code ou tes réponses candidat : sers-le depuis `tuition_fees` (source de vérité), sinon divergence garantie avec les documents indexés.

## 4. Comment finir ton sprint

1. Implémenter tes services candidat (SA-68/69/73/77) sur les tables existantes — rien dans mes migrations ne te bloque.
2. Pour toute brique « question documentaire du candidat » : brancher `/api/rag/search` au lieu d'un moteur de recherche maison.
3. Tester contre PostgreSQL dev (**port 5434**, voir section 5) et contre le DB de test 5433 (`compose.local-test.yml`) comme tout le monde.
4. Si tu as besoin d'un champ/filtre en plus dans search (ex. filtrer par programme), dis-le-moi : ajout facile, cassure de contrat évitée.

## 5. Environnement (valable pour toute l'équipe)

- PostgreSQL dev Docker : **port hôte 5434** (`5434:5432`) — le 5432 est occupé par un service PostgreSQL natif Windows qui casse l'auth. Ne remappez pas en 5432.
- Démarrage : `docker compose up -d db migrate` (migrations V1→V101 appliquées).
- Backend local : `cd backend && uvicorn main:app --reload` → PostgreSQL automatique (la bascule SQLite de secours n'existe plus en pratique sur ce poste).
- Tests : `cd backend && python -m pytest -q` → 81 passed. DB de test : `compose.local-test.yml` (5433), TRUNCATE automatique — ne jamais y pointer `DATABASE_URL`.
