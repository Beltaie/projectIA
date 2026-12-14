# EK → WG — Services candidat (SA-68 / SA-69 / SA-73 / SA-77)

> Ta mission : les routes `/api/applications*` et `/api/interviews*` + la gestion admin des candidatures. **Le frontend t'attend déjà** : les pages candidat et admin appellent ces endpoints (avec les shapes déjà déclarées dans `frontend/src/lib/api.ts`) — dès que tes routes existent, l'UI marche sans modification.

---

## 0. Démarrer en 10 minutes (à faire sur TON PC)

```bash
git clone https://github.com/Beltaie/projectIA.git
cd projectIA
git checkout integration/compass-ai     # LA branche d'équipe

docker compose up -d --build
# Frontend : http://localhost:3000 · API : http://localhost:8000/docs
# Comptes demo : admin@smartcampus.tn / responsable.iit@smartcampus.tn — mdp secret123
# PostgreSQL = port hôte 5434 (PAS 5432, squatte par un PostgreSQL natif Windows)

cd backend && pip install -r requirements.txt && python -m pytest -q   # → 91 passed
```

Pour voir ton point de départ : ouvre http://localhost:3000/candidat et /admin → les appels applications/interviews échouent avec une erreur explicite « not yet available » — c'est ton travail.

---

## 1. Où on en est

**Sprint 1** : terminé côté infra (auth JWT + rôles CANDIDAT/RESPONSABLE/ADMINISTRATEUR, catalogue programs/fees/conditions/deadlines, chat invité + claim, frontend intégré). Il ne te reste **rien** du Sprint 1 — les tables `users`, `applications`, etc. existent déjà.

**Sprint 2**
| Fait | Reste (TOI) |
|---|---|
| EK : documents + RAG (SA-39/43/47/51/52/56), QCM ML, frontend | **SA-68** dépôt de candidature · **SA-69** dossier/équivalence · **SA-73** suivi de statut · **SA-77** entretiens |
| — | **PUT/DELETE programmes** côté admin (le frontend lève une erreur explicite aujourd'hui) |

---

## 2. Ce que tu dois faire — pas à pas

### Étape 1 : lire le contrat que le frontend attend
Tout est dans `frontend/src/lib/api.ts` :
- `getApplications(token)` → liste des candidatures du candidat connecté ;
- `submitApplication(...)` / `uploadApplicationDocument(...)` ;
- `getApplicationStatus(...)`, `getInterviews(...)` ;
- les types TS correspondants (statuts, champs) définissent la **shape JSON** de tes réponses.

Règle : respecte ces shapes (ou propose un changement dans api.ts si vraiment nécessaire — mais discute avant).

### Étape 2 : créer tes routes
```
backend/api/routes/applications.py   → router prefix="/api/applications"
backend/api/routes/interviews.py     → router prefix="/api/interviews"
backend/schemas/application.py       → Pydantic v2 (pattern: schemas/search.py)
backend/services/application_service.py
```
Enregistre les routers dans `main.py` (pattern existant). Auth : `require_roles(["CANDIDAT"])` pour les actions candidat, RESPONSABLE/ADMINISTRATEUR pour le traitement — les dépendances existent déjà dans `api/deps.py`/`services/auth_service.py`.

### Étape 3 : base de données
Les tables candidat existent depuis le Sprint 1 (V1/V2 : `users`, `applications`, ...). Si tu dois ajouter des colonnes/tables (ex. `interviews`) : **nouvelle migration Flyway V6+** dans `backend/migrations/` — ne modifie jamais V1–V5. Pour l'exécuter : `docker compose up -d db migrate` (ou flyway avec `-outOfOrder=true` si tu joues des seeds après).

### Étape 4 : tests
Crée `backend/tests/test_applications.py` (pattern : `tests/test_answer.py` — fixture autonome **avec teardown** pour ne pas polluer la DB de test partagée). La suite doit rester verte : `python -m pytest -q`.

---

## 3. Input → ton code → output

```
candidat connecté (JWT via AuthContext frontend)
  → [TOI] POST /api/applications (dossier, documents, statut)
  → [TOI] GET statut / entretiens (responsable planifie, candidat suit)
  → frontend /candidat et /admin affichent — déjà câblé dans api.ts

Questions documentaires du candidat (« quelles pièces ? », « règlement rattrapage ? »)
  → POST /api/rag/answer (DÉJÀ FAIT, public) → réponse citée — ne refais pas de moteur de recherche
Tarifs/deadlines/conditions exactes
  → API catalogue existantes (GET /api/programs/{id}/fees etc.) — JAMAIS recopiés en dur
```

---

## 4. Astuces

- **Ne duplique jamais un tarif** dans ton code : sers-le depuis `tuition_fees` (source de vérité), sinon divergence garantie avec les documents indexés par le RAG.
- Pour « questions fréquentes candidat », branche `/api/rag/answer` au lieu d'une FAQ maison — les documents officiels uploadés par les responsables sont déjà cherchables (une seule version active, jamais de données périmées).
- Uploads candidat : réutilise le pattern de `api/routes/documents.py` (stockage + validation PDF/DOCX) plutôt qu'un nouveau système.
- **Pièges Windows** : `NO_PROXY` avec `[::1]` casse httpx ; DB de test = port 5433 (`compose.local-test.yml`), sinon fallback SQLite automatique — ne pointe jamais `DATABASE_URL` dessus.
- DB dev partagée : si tes tests créent des lignes, **teardown obligatoire** (piège déjà rencontré : fixtures sans teardown → 5 tests cassés dans d'autres fichiers).

---

## 5. Avant de dire « c'est fini »

1. `python -m pytest -q` → tous verts (91 + les tiens).
2. Parcours complet dans le navigateur : login candidat → dépôt → suivi statut → entretien (Docker stack 3000/8000).
3. Admin : traitement d'une candidature depuis /admin.
4. Commits petits sur une branche issue de `integration/compass-ai`.

Questions → EK.
