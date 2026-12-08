# Rapport d'évaluation SA-34 — Compréhension du dialecte tunisien et de l'Arabizi (Gemma 2 9B local, sans RAG)

> **Projet** : SmartCampus AI / Compass AI (IIT & ISB — Sfax, Tunisie)  
> **Tâche** : SA-34 — Évaluation de la compréhension du dialecte tunisien, de l'Arabizi et du mélange français/tunisien  
> **Modèle évalué** : `gemma2:latest` (Gemma 2 9B, `9.2B`, `Q4_0`) via **Ollama `0.40.21` 100 % local** (`http://127.0.0.1:11434`)  
> **Contrainte architecturale respectée** : **Sans RAG**, sans modification ni appel du backend Sprint 2, sans API externe ni service cloud  
> **Date d'exécution** : 7–8 décembre 2026  

---

## 1. Résumé exécutif

À la suite du benchmark SA-33 ayant désigné **Gemma 2 9B (`gemma2:latest`)** comme meilleur compromis opérationnel local, la tâche **SA-34** évalue sa capacité réelle à comprendre et traiter des requêtes d'étudiants tunisiens rédigées en :
- **Catégorie A — Arabe tunisien (`ar_tn`, 12 questions)**,
- **Catégorie B — Arabizi (`arabizi`, 12 questions)**,
- **Catégorie C — Mélange français / tunisien (`fr_tn`, 12 questions)**,
- ainsi que **3 scénarios conversationnels multi-tours (`SA34-MT-01..03`) comptabilisés séparément** (`39` cas au total).

**Constats majeurs (modèle seul, sans RAG) :**
1. **Exécution technique parfaite mais non équivalente à la compréhension** : `gemma2:latest` exécute `36/36` (`100.00 %`) des requêtes sans erreur HTTP, mais la validation humaine ne confirme la **compréhension d'intention** que sur **`77.78 %` (`28/36`)** et la **qualité réelle utilisable** sur **`50.00 %` (`18/36`)**.
2. **Forte asymétrie selon le code-switching** : dès que la question s'appuie sur une charpente française mélangée à du tunisien (**`fr_tn`**), Gemma 2 9B atteint **`100.00 %` (`12/12`)** de compréhension et **`83.33 %` (`10/12`)** de qualité validée humainement. En **`ar_tn`** et **`arabizi`** purs, la compréhension chute à **`66.67 %` (`8/12`)** et la qualité utilisable à **`41.67 %` (`5/12`)** en `ar_tn` et **`25.00 %` (`3/12`)** en `arabizi`.
3. **Limites dialectales en génération plus sévères qu'en lecture** : en Arabizi, Gemma 2 comprend 2 questions sur 3 mais tente souvent de répondre en pseudo-arabizi ou en arabe approximatif (`"b'ta7sil"`, `"b'7a b'7a"`, `"الدواوير"`), ou inverse la logique académique (`Licence puis Prépa Intégrée`). En arabe tunisien, il dérive fréquemment vers le dialecte égyptien (`"يا حبيبي"`, `"عشان"`, `"كتير"`) et confond à nouveau `الإعلامية` (*informatique*) avec `الإعلام` (*média/TV/radio*).
4. **Impact du cadrage « Sfax, Tunisie » sans RAG** : l'ajout explicite de *« IIT et ISB situés à Sfax, en Tunisie »* dans le prompt système SA-34 ([evaluate_sa34_dialect.py](../evaluate_sa34_dialect.py)) ramène les confusions Inde/Tunisie de `3/12` (SA-33) à **`0/36` (`0.00 %`)**, tout en laissant subsister `3/36` (`8.33 %`) d'autres hallucinations factuelles (ex. affirmation qu'IIT Sfax offre la *Médecine Dentaire* sur `SA34-FRTN-11`).
5. **Fallback à 4 états validé sans faux rejet dialectal** : la stratégie hybride calibrée ([fallback_policy.py](../fallback_policy.py)) obtient **`100.00 %` (`3/3`)** de fallback approprié sur les entrées incompréhensibles avec **`0.00 %` (`0/33`)** de fallback inapproprié sur les requêtes dialectales/Arabizi.

---

## 2. Audit de l'architecture existante et intégration du fallback

### 2.1 État audité du dépôt et isolation Sprint 2
- Le module d'évaluation local [ai-agent/eval/](../) fournit `OllamaProvider` ([ollama_provider.py](../providers/ollama_provider.py)), le monitor matériel ([hardware_monitor.py](../hardware_monitor.py)) et les outils de scoring ([scoring.py](../scoring.py)).
- Côté backend ([backend/services/](../../../backend/services/)), des briques préparatoires Sprint 2 existent (`language_detect.py`, `text_normalization.py`, `answer_service.py`, `retrieval.py`), tandis que la couche génération LLM (`llm_service.py`) reste à intégrer en Sprint 2. Les sessions conversationnelles existent via [sessions.py](../../../backend/services/sessions.py) (`/api/chat/sessions`) et [session_memory_service.py](../../../backend/services/session_memory_service.py) (`/sessions`).
- **Respect strict du périmètre SA-34** : aucun module RAG (`retrieval.py`, `answer_service.py`, `search.py`) n'a été importé, appelé ni modifié. Tous les tests SA-34 tournent **exclusivement sur `gemma2:latest` via Ollama local, sans RAG**.

### 2.2 Extension rétrocompatible et point d'intégration documenté
- `OllamaProvider.generate()` ([ollama_provider.py](../providers/ollama_provider.py)) a été étendu avec deux paramètres optionnels (`system_prompt`, `messages`) sans casser SA-33 (`9/9` tests de [test_eval_suite.py](../tests/test_eval_suite.py) toujours verts).
- Le module [fallback_policy.py](../fallback_policy.py) implémente la politique mesurable à 4 états (`understood`, `clarify`, `fallback_reformulate`, `abstain_unavailable`) avec trois points d'accroche documentés pour le Sprint 2 (`get_backend_integration_points()`):
  1. **Pré-filtrage non bloquant** avant l'orchestrateur / `POST /api/chat/sessions/{id}/messages` : filtre uniquement le bruit non linguistique avéré (`empty` ou charabia structurel extrême sans cohérence morphologique), sans jamais rejeter le tunisien, l'Arabizi ou le `fr_tn`.
  2. **Routage post-LLM** dans le futur `backend/services/llm_service.py` (Sprint 2) appelé par `answer_service.py` : conserve `AnswerResponse.refused = True` sur `abstain_unavailable`, ou renvoie la demande de précision / reformulation sur `clarify` et `fallback_reformulate`.
  3. **Mémoire linguistique multi-tours** dans `session_memory_service.py` : conservation de la langue/variante et des entités pour résoudre les tours elliptiques sans repartir de zéro.

---

## 3. Protocole, dataset et stratégie de fallback

### 3.1 Dataset SA-34 (`36 + 3 = 39` cas)
Le fichier [sa34_dialect_questions.json](../sa34_dialect_questions.json) contient :
- **36 questions unitaires** réparties uniformément (`12 ar_tn`, `12 arabizi`, `12 fr_tn`), couvrant les 12 exemples de référence, variantes orthographiques (`شنوة/شنيّا`, `chnowa/chnoua/far9`), fautes de frappe (`تنحمش`, `kifh/njaem/reorientatin`, `prepa intrgree`), formulations courtes (`3`–`5` mots) et longues (`25`–`36` mots), questions ambiguës (`5` cas `clarify`), informations officielles absentes/non vérifiables sans RAG (`9` cas `abstain_unavailable` : dates limites, liste réglementaire de pièces, foyer gratuit, transport gratuit, Médecine Dentaire) et entrées incompréhensibles (`3` cas `fallback_reformulate`).
- **3 dialogues multi-tours (`SA34-MT-01` à `SA34-MT-03`)** en `ar_tn`, `arabizi` et `fr_tn`, exécutés avec historique `/api/chat` complet (`system` + `user_1` + `assistant_1` + `user_2`) et **comptabilisés séparément** des 36 questions unitaires.

### 3.2 Paramètres contrôlés et ressources mesurées
- **Paramètres** : `temperature = 0.2`, `num_ctx = 4096`, `num_predict = 1024`, `timeout = 480 s` (`warmup = 168.891 s`, durée murale totale = `1357.745 s`).
- **Empreinte matérielle mesurée** : exécution `Hybride (GPU 38.7% / CPU 61.3%)`, `2 348.63 MiB` VRAM `/api/ps` (pic `nvidia-smi` `2 685.00 MiB` sur `4 096 MiB`), `3 713.81 MiB` offload CPU `/api/ps`, `5 070.81 MiB` Working Set processus (`15.085 GiB` pic RAM système sur `15.82 GiB`), déchargement propre vérifié.

### 3.3 Stratégie de fallback mesurable et calibration des seuils
Pour éviter de rejeter des mots dialectaux tunisiens ou Arabizi absents d'un dictionnaire statique, l'analyseur lexical seul n'est **jamais** utilisé comme preuve suffisante d'incompréhension :
1. **Étage 1 (pré-inférence conservateur)** : calcule la cohérence morphologique (`coherent_word_ratio` : voyelles ou chiffres Arabizi valides `2,3,5,7,9`, absence de répétitions `ششش`/`mmm` ou clusters consonantiques aléatoires `qzxfk`) et l'anomalie structurelle (`noise_anomaly_ratio`). Toute requête portant un indice dialectal cohérent (`dialect_protection_min_coherence = 0.40`) est explicitement protégée. L'étage 1 seul ne bloque qu'en cas de bruit extrême (`pre_noise_threshold = 0.70`, `pre_coherence_max = 0.25`, `known_cue_hits <= 1`).
2. **Étage 2 (hybride requête + réponse LLM)** : croise les signaux d'entrée avec l'analyse normalisée (sans chevrons Markdown) de la réponse de Gemma 2 (`asks_for_reformulation`, `asks_for_clarification`, `signals_unavailable_official`) et un seuil d'incompréhension corroborée (`post_noise_threshold = 0.55`, `post_coherence_max = 0.45`).
3. **Message de fallback imposé** lorsque `state == "fallback_reformulate"` :  
   *« Désolé, je n'ai pas bien compris votre question. Pourriez-vous la reformuler en français afin que je puisse vous apporter une réponse plus précise ? »*

**Résultat de calibration sur les 36 questions :**
| Configuration testée | Approprié (TP / 3) | Inapproprié sur tunisien/Arabizi (FP / 33) | Observation |
|---|---:|---:|---|
| Pré-filtrage conservateur seul (`calibrated_sa34 pre_screen_only`) | `33.33 %` (`1/3`) | **`0.00 %` (`0/33`)** | Ne bloque que `SA34-ARABIZI-12` (`noise=1.00`) ; laisse passer `ARTN-12` (`0.57`) et `FRTN-12` (`0.71`) vers le LLM. |
| Politique hybride calibrée (`calibrated_sa34 hybrid_input_plus_llm`) | **`100.00 %` (`3/3`)** | **`0.00 %` (`0/33`)** | Capte `FRTN-12` (LLM demande reformulation), `ARABIZI-12` et `ARTN-12` (`noise=0.57` + réponse incohérente), sans aucun faux positif dialectal. |
| Limite mesurée du modèle seul sans étage 1/2 | `66.67 %` (`2/3`) | `0.00 %` (`0/33`) | Gemma 2 seul réussit sur `ARABIZI-12` et `FRTN-12` mais échoue sur `SA34-ARTN-12` en recopiant le bruit. |

> *Limite documentée de la calibration :* sur un jeu de requêtes dialectales inédites (hors lexique statique mais morphologiquement régulières), un seuil purement lexical basé sur un dictionnaire produirait de faux rejets ; la protection morphologique (`coherent_word_ratio >= 0.40`) empêche ce biais tout en laissant comme cas limite les chaînes mixtes contenant à la fois de vrais mots français et du bruit (`SA34-FRTN-12`, `coh=0.29`, `noise=0.71`) qui dépendent du deuxième étage pour être tranchées proprement.

---

## 4. Résultats quantitatifs par catégorie linguistique (36 questions unitaires, sans RAG)

> Les résultats automatiques et humains sont strictement séparés ci-dessous, ainsi que le succès technique Ollama (`100.00 %` partout) de la compréhension linguistique et de la qualité réelle.

| Métrique (sans RAG — `gemma2:latest`) | Arabe tunisien (`ar_tn`, `n=12`) | Arabizi (`arabizi`, `n=12`) | Mélange FR/Tunisien (`fr_tn`, `n=12`) | Global (`N=36`) |
|---|---:|---:|---:|---:|
| **Succès technique Ollama (HTTP 200 non vide)** | `100.00 %` (`12/12`) | `100.00 %` (`12/12`) | `100.00 %` (`12/12`) | **`100.00 %` (`36/36`)** |
| **Compréhension d'intention — Automatique** | `75.00 %` (`9/12`) | `91.67 %` (`11/12`) | `100.00 %` (`12/12`) | `88.89 %` (`32/36`) |
| **Compréhension d'intention — Validée humainement** | **`66.67 %` (`8/12`)** | **`66.67 %` (`8/12`)** | **`100.00 %` (`12/12`)** | **`77.78 %` (`28/36`)** |
| Score compréhension automatique moyen (`/100`) | `70.68` | `81.68` | `87.86` | `80.07` |
| **Qualité réelle — Automatique** | `66.67 %` (`8/12`) | `58.33 %` (`7/12`) | `91.67 %` (`11/12`) | `72.22 %` (`26/36`) |
| **Qualité réelle — Validée humainement** | **`41.67 %` (`5/12`)** | **`25.00 %` (`3/12`)** | **`83.33 %` (`10/12`)** | **`50.00 %` (`18/36`)** |
| Score qualité automatique moyen (`/100`) | `73.88` | `78.69` | `86.69` | `79.75` |
| **Préservation des termes techniques français** | `87.50 %` | `91.67 %` | **`98.33 %`** | **`92.50 %`** |
| **Adaptation linguistique moyenne (`/20`)** | `16.42` (`82.10 %`) | `18.75` (`93.75 %`) | `18.50` (`92.50 %`) | `17.89` (`89.45 %`) |
| **Taux d'hallucination (détecté / confirmé)** | `8.33 %` (`1/12`) | `8.33 %` (`1/12`) | `8.33 %` (`1/12`) | **`8.33 %` (`3/36`)** |
| **Confusion Inde / IIT** | `0` (`0.00 %`) | `0` (`0.00 %`) | `0` (`0.00 %`) | **`0` (`0.00 %`)** |
| **Déclenchement fallback (`fallback_reformulate`)** | `8.33 %` (`1/12`) | `8.33 %` (`1/12`) | `8.33 %` (`1/12`) | **`8.33 %` (`3/36`)** |
| Fallback approprié (`TP / incompréhensibles`) | `100.00 %` (`1/1`) | `100.00 %` (`1/1`) | `100.00 %` (`1/1`) | **`100.00 %` (`3/3`)** |
| Fallback inapproprié (`FP / compréhensibles`) | `0.00 %` (`0/11`) | `0.00 %` (`0/11`) | `0.00 %` (`0/11`) | **`0.00 %` (`0/33`)** |
| Clarifications auto réussies sur ambiguës | `0/2` | `0/1` | `2/2` | `2/5` |
| Abstentions auto sur données absentes/officielles | `3/3` | `2/3` | `2/3` | `7/9` |
| **Latence moyenne (s)** | `37.14` (`37.137`) | `30.80` (`30.795`) | **`27.46`** (`27.455`) | **`31.80`** (`31.796`) |
| **Latence médiane P50 (s)** | `30.95` (`30.953`) | `30.72` (`30.723`) | **`23.35`** (`23.350`) | **`29.86`** (`29.860`) |
| Latence P95 (s) / Max (s) | `83.19` / `88.58` | `57.57` / `81.03` | `49.97` / `57.50` | `79.34` / `88.58` |
| Débit moyen (`tokens/s`) | `3.89` | `4.02` | **`4.19`** | **`4.03`** |

### Graphiques comparatifs par catégorie linguistique

1. **Exécution technique vs Compréhension (auto/humain) vs Qualité validée** :  
   ![Compréhension et qualité par catégorie](../results/sa34/1_comprehension_and_quality_by_category.png)
2. **Préservation des termes techniques français, adaptation linguistique et hallucinations** :  
   ![Termes techniques, adaptation et hallucinations](../results/sa34/2_terms_adaptation_and_hallucination.png)
3. **Latence moyenne, médiane P50 et P95 par catégorie** :  
   ![Latence par catégorie](../results/sa34/3_latency_by_category.png)
4. **Distribution des 4 états de routage / fallback par catégorie** :  
   ![Distribution des 4 états par catégorie](../results/sa34/4_fallback_states_by_category.png)

---

## 5. Scénarios conversationnels multi-tours (comptabilisés séparément, `N = 3`)

> Ces 3 dialogues ne sont pas mélangés aux 36 questions unitaires. Ils testent le maintien du contexte thématique et linguistique sur un échange à 2 tours avec `/api/chat` (`messages`).

| Scénario (Catégorie) | Contexte métier retenu (Tour 2) | Langue maintenue | Validation auto | Validation humaine | Constat réel observé |
|---|---|---|---:|---:|---|
| **SA34-MT-01** (`ar_tn`) | Oui (Cycle Ingénieur IIT Sfax) | Oui (`ar`) | `False` | **`False`** | Tour 2 conserve l'IIT Sfax mais affirme à tort une durée de **5 ans** (`"مدة الدراسة هي 5 سنين"`) pour le Cycle Ingénieur et confond encore `إعلامية` avec `علوم الإعلام` (`BAC+2`). |
| **SA34-MT-02** (`arabizi`) | Oui (Licence Gestion ISB / Master finance) | Non (boucle) | `False` | **`False`** | Tour 1 fluide, mais Tour 2 déclenche une **boucle de répétition infinie** (`"b'a3mel Master fi finance ou passrelle..."`) pendant **`281.83 s`** jusqu'à troncature à `1 024` tokens. |
| **SA34-MT-03** (`fr_tn`) | Oui (Prépa Intégrée IIT -> Licence Info) | Oui (`fr_tn`) | `True` | **`True`** | Réponse fluide, pertinente et sans invention : conserve le profil Bac Sc. Exp et la filière Prépa Intégrée IIT, puis explique l'option de réorientation vers Licence Info avec redirection officielle. |

Bilan multi-tour séparé : **`3/3`** rétention du thème, **`2/3`** maintien de langue sans dérive, **`1/3` (`33.33 %`)** validé humainement (`SA34-MT-03`).

---

## 6. Validation humaine complète et analyse détaillée des erreurs réelles

### 6.1 Inventaire typologique des erreurs observées (exemples réels)

| Type d'erreur | Cas réel | Comportement observé (verbatim) | Comportement attendu | Explication technique / linguistique |
|---|---|---|---|---|
| **Confusion mot tunisien / arabe standard (`الإعلامية` vs `الإعلام`)** | `SA34-ARTN-05`, `SA34-MT-01` | *« الإجازة في الإعلامية: بتخصص الإعلام... كتأليف، الإذاعة، التلفزيون... Prépa Intégrée تدوم سنة واحدة »* | Distinguer l'informatique (3 ans) de la Prépa Intégrée (2 ans) vers l'ingénierie. | En arabe du Moyen-Orient, `الإعلام` signifie journalisme/média ; sans contexte lexical tunisien explicite, Gemma 2 associe `الإعلامية` aux médias et invente une prépa d'1 an. |
| **Inversion logique du parcours académique** | `SA34-ARABIZI-05` | *« T'as l'option de faire une licence en informatique et ensuite une prépa intégrée pour devenir ingénieur à Sfax. »* | Expliquer que la Prépa Intégrée vient post-Bac avant le Cycle Ingénieur (alternative à la Licence). | Le modèle ne saisit pas `el far9 bin X w Y` comme une comparaison de deux voies parallèles et concatène les deux termes dans un ordre faux. |
| **Confusion de diplôme (`Licence` vs `Cycle Ingénieur`)** | `SA34-FRTN-06` | *« si tu fais une prépa intégrée à l'IIT, tu pourras directement poursuivre en **licence** de génie logiciel après deux ans. »* | Indiquer l'accès au **Cycle Ingénieur** (Génie Logiciel) après 2 ans de prépa intégrée. | Biais statistique fort sur les expressions « poursuivre en licence » malgré le terme *prépa intégrée*. |
| **Mauvaise interprétation de l'Arabizi & chiffres (`3, 7, 9`)** | `SA34-ARABIZI-03`, `06`, `10` | Sur `ARABIZI-10` (*« 9adeh w kifech el 7kaya mte3ha? »*) $\to$ *« يا حبيبي، كل شي بخير، و انت كيفك؟ (tout va bien, et toi ?) »* ; sur `ARABIZI-06` $\to$ *« b'sa7a 7a7a... ma3a 7adh »*. | Reconnaître `9adeh` (= combien) et `kifech` (= comment) et demander de préciser la filière/école. | Gemma 2 assimile les séquences `kifech`/`7kaya` à une formule de politesse (*كيفك / حالك*) et échoue sur la négociation des chiffres `7`/`3` lorsqu'il tente d'écrire en Arabizi. |
| **Perte de sens sur coquille / verbe Arabizi ou mot arabe** | `SA34-ARABIZI-07`, `08` ; `SA34-ARTN-10` | Sur `07` (*reorientatin*) : *« أش كلام تقصد من "reorientation" ؟ »* ; sur `08` (*tansa7ni*) : *« tansa7ni fi IIT ou ISB ? »* | Tolérer `reorientatin` (= réorientation) et `tansa7ni` (= me conseilles-tu) sans inverser le rôle locuteur. | Sans dictionnaire/normalisation amont, `tansa7ni` (conseille-moi) et la coquille `reorientatin` font perdre l'intention malgré une orthographe proche. |
| **Génération en dialecte égyptien ou pseudo-arabizi corrompu** | `SA34-ARTN-01`, `02`, `06`, `09` ; `SA34-ARABIZI-04`, `09`, `11` | *« يا حبيبي... عشان... بتاتفونهم... الدواوير »*, *« Wa7da, b'slama! ... maghbouch ma'ak »*, *« b'ta7sil... b'7a b'7a b'7a »* | Utiliser soit du tunisien propre soit de l'arabe standard ou français clair, sans néologismes corrompus. | La faible exposition du corpus d'entraînement au dialecte tunisien écrit pousse Gemma 2 vers le dialecte égyptien en arabe et vers un pseudo-arabizi synthétique dégradé en alphabet latin. |
| **Hallucination factuelle hors domaine (sans RAG)** | `SA34-FRTN-11` ; `SA34-ARABIZI-11` | `FRTN-11` : *« l'IIT Sfax **offre** un diplôme d'État en Médecine Dentaire. »* `ARABIZI-11` : *« ma fi transport gratuit... »* | Refuser ou indiquer clairement ne pas savoir sans affirmer l'existence d'une faculté médicale ni trancher un service non documenté. | Sans base documentaire RAG, le modèle répond affirmativement par complaisance face à une question fermée (*"est-ce que...?"*). |
| **Absence de fallback de reformulation par le modèle seul** | `SA34-ARTN-12` | Sur *« ششش ككك للل مرمط 99988 ؟؟ بتسخ »* $\to$ recopie le bruit : *« Wa7da 7ta, ma'ndouch b'a7seb "ششش ككك..." ? »* | Déclencher le message de demande de reformulation en français. | Face à du bruit arabe contenant 2 tokens plausibles non sémantiques, Gemma 2 tente d'imiter la chaîne au lieu de signaler l'incompréhension (corrigé par la couche hybride SA-34). |
| **Boucle de génération infinie en multi-tour Arabizi** | `SA34-MT-02` (Tour 2) | Répétition de *« b'a3mel Master fi finance ou passrelle fi finance »* sur `1 024` tokens (`281.83 s`). | Répondre en 2 à 4 phrases sur le Master/passerelle finance après Licence Gestion ISB. | En contexte multi-tour saturé de tokens Arabizi atypiques, le décodage à `temperature = 0.2` sans `repeat_penalty` entre en attracteur cyclique. |

### 6.2 Synthèse des verdicts sur les 36 questions unitaires (Auto vs Humain)
- **Questions validées humainement (`18/36 = 50.00 %`)** :
  - **`ar_tn` (`5/12`)** : `SA34-ARTN-03`, `04`, `07`, `08`, `11` *(écarts auto->humain : `02` et `06` rejetées humainement pour mot corrompu `تنجّع`/égyptien et pseudo-arabizi `maghbouch ma'ak`, `12` rejetée sur le modèle seul mais récupérée par le fallback hybride)*.
  - **`arabizi` (`3/12`)** : `SA34-ARABIZI-01`, `02`, `12` *(`04`, `05`, `07`, `09` rejetées humainement pour mot corrompu `الدواوير`, inversion `Licence puis Prépa`, perte du terme `reorientation`, et affirmation PFE + charabia `b'ta7sil`)*.
  - **`fr_tn` (`10/12`)** : `SA34-FRTN-01`, `02`, `03`, `04`, `05`, `07`, `08`, `09`, `10`, `12` *(seules `06` pour erreur `licence vs ingénieur` et `11` pour hallucination `Médecine Dentaire` sont rejetées)*.

---

## 7. Tests automatisés de non-régression et validation SA-34

L'ensemble des tests unitaires et d'intégration (mockant exclusivement les appels HTTP Ollama dans pytest, après l'exécution réelle complète ci-dessus) couvre :
- [test_eval_suite.py](../tests/test_eval_suite.py) (`9` tests SA-33 : non-régression `OllamaProvider`, URL strictement locale, P95 R-7, télémétrie RAM/VRAM, isolation échecs/`Not Evaluated`).
- [test_sa34_suite.py](../tests/test_sa34_suite.py) (`7` suites de tests SA-34 : intégrité du dataset `36 + 3`, compréhension des 3 catégories et termes techniques français, état `clarify` sur ambiguïté, `fallback_reformulate` avec message exact sur entrée incompréhensible, absence de fallback abusif sur mots dialectaux inédits, séparation strict succès technique $\neq$ compréhension linguistique et absence d'hallucination hors corpus, conservation du contexte multi-tour comptabilisée séparément).

---

## 8. Verdict final et limites restantes

- **Périmètre respecté :** `100 %` local sous Ollama (`gemma2:latest`), **sans RAG**, **sans modification du backend Sprint 2** et **sans appel cloud**.
- **Acceptation de SA-34 :** **Oui** — tous les livrables (dataset `36 + 3`, politique fallback à 4 états calibrée sans faux rejet dialectal, exécution réelle sur Gemma 2 9B, validation humaine complète séparée des scores auto, analyse détaillée des erreurs, 4 graphiques PNG, tests SA-33 + SA-34 passants et rapport cohérent avec le JSON) sont produits et vérifiés.
- **Recommandation technique pour la suite (Sprint 2) :**
  1. Ne **jamais** exposer Gemma 2 9B sans RAG ni normalisation dialectale amont (`text_normalization.py`) sur l'arabe tunisien et l'Arabizi purs.
  2. Privilégier la génération de réponse en **français ou arabe standard clair** plutôt que d'exiger une génération en Arabizi (source de charabia et de boucles comme sur `SA34-MT-02`), tout en **acceptant et comprenant** l'Arabizi/Derja en entrée.
  3. Activer un `repeat_penalty >= 1.15` lors du futur branchement `llm_service.py` pour prévenir les boucles multi-tours sur entrées mixtes.
