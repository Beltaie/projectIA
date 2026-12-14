# Tableaux comparatifs définitifs — Benchmark local SA-33 (SmartCampus AI / Compass AI)

> **Projet** : SmartCampus AI / Compass AI (IIT & ISB — Sfax, Tunisie)  
> **Tâche** : SA-33 — Évaluation comparative de 5 modèles LLM locaux sous Ollama (`0.40.21`)  
> **Conditions d'exécution** : 100 % local (`http://127.0.0.1:11434`), **sans RAG**, `temperature = 0.2`, `num_ctx = 4096`, `num_predict = 1024`, poste cible Windows 11 (`Intel Core i5-10300H`, `15.82 GiB` RAM, `NVIDIA GTX 1650 Ti Max-Q` `4 096 MiB` VRAM)  
> **Sources de vérité** : [comparison_summary.json](../results/comparison/comparison_summary.json), [SA-33-comparative-report.md](./SA-33-comparative-report.md) et fichiers individuels dans [ai-agent/eval/results/](../results/) (`12` questions par modèle, `n = 6` `fr`, `n = 2` `ar_tn`, `n = 4` `arabizi`)

---

## 1. Tableau comparatif principal (métriques quantitatives et techniques)

| Critère | Qwen 2.5 Coder 14B (`qwen2.5-coder:14b`) | Llama 3.1 8B (`llama3.1:latest`) | Mistral Nemo 12B (`mistral-nemo:latest`) | Gemma 2 9B (`gemma2:latest`) | Llama 3.2 Vision 11B (`llama3.2-vision:latest`) |
|---|---|---|---|---|---|
| Nombre de paramètres | `14.8B` | `8.0B` | `12.2B` | `9.2B` | `10.7B` |
| Quantification | `Q4_K_M` | `Q4_K_M` | `Q4_0` | `Q4_0` | `Q4_K_M` |
| Taille sur disque | `8.99 GB` (`8.37 GiB`) | `4.92 GB` (`4.58 GiB`) | `7.07 GB` (`6.59 GiB`) | `5.44 GB` (`5.07 GiB`) | `7.82 GB` (`7.28 GiB`) |
| Statut d'évaluation | Évalué (`12/12`) | Évalué (`12/12`) | Évalué (`12/12`) | Évalué (`12/12`) | **Non évalué** (`HTTP 500`, `mllama`) |
| Score objectif moyen /100 | `54.78` | `43.31` | **`56.13`** | `53.79` | Non évalué |
| Ancien score par mots-clés /100 | `64.17` | `58.33` | `58.33` | `51.39` | Non évalué |
| Taux de validation automatique | `16.67 %` (`2/12`) | `8.33 %` (`1/12`) | `16.67 %` (`2/12`) | **`25.00 %`** (`3/12`) | Non évalué |
| Taux de validation humaine | `16.67 %` (`2/12`) | `8.33 %` (`1/12`) | `16.67 %` (`2/12`) | **`25.00 %`** (`3/12`) | Non évalué |
| Taux d'exécution technique | `100.00 %` (`12/12`) | `100.00 %` (`12/12`) | `100.00 %` (`12/12`) | `100.00 %` (`12/12`) | `0.00 %` (`0/12`) |
| Latence moyenne (s) | `44.20` | `44.36` | `68.80` | **`37.68`** | Non évalué |
| Latence médiane P50 (s) | `38.66` | **`35.92`** | `40.86` | `39.52` | Non évalué |
| Latence P95 (s) | `88.21` | `112.22` | `215.32` | **`57.09`** | Non évalué |
| Latence maximale (s) | `133.60` | `180.92` | `315.44` | **`57.70`** | Non évalué |
| Débit moyen (tokens/s) | `2.92` | **`6.48`** | `3.38` | `4.02` | Non évalué |
| Score français | `53.22` | `56.61` | **`60.50`** | `56.14` | Non évalué |
| Score tunisien (`ar_tn`) | **`51.00`** | `7.50` | `48.50` | `36.00` | Non évalué |
| Score Arabizi | `59.00` | `41.25` | `53.39` | **`59.17`** | Non évalué |
| RAM maximale utilisée (MiB) | `9 544.92` *(offload : `6 982.78`)* | **`5 338.44`** *(offload : `441.54`)* | `7 788.37` *(offload : `5 110.90`)* | `7 088.54` *(offload : `3 713.81`)* | Non évalué |
| VRAM utilisée (MiB) | `2 537.83` *(pic : `2 680.00`)* | `2 528.68` *(pic : `2 671.00`)* | `2 457.58` *(pic : `2 599.00`)* | **`2 348.63`** *(pic : `2 685.00`)* | Non évalué |
| Taux d'erreurs techniques | `0.00 %` (`0/12`) | `0.00 %` (`0/12`) | `0.00 %` (`0/12`) | `0.00 %` (`0/12`) | **`100.00 %`** (`12/12`) |

> **Précisions méthodologiques** :
> - **RAM maximale utilisée** : pic *Working Set* des processus `ollama* + llama-server.exe` (`tasklist`) ; la valeur entre parenthèses indique l'offload CPU strictement rapporté par `/api/ps` (pics RAM système totale : `15.61 GiB` Qwen, `13.65 GiB` Llama 3.1, `15.36 GiB` Mistral Nemo, `15.02 GiB` Gemma 2 sur `15.82 GiB`).
> - **VRAM utilisée** : allocation modèle rapportée par `/api/ps` ; la valeur entre parenthèses indique le pic global `nvidia-smi` (incluant `134.00 MiB` système au repos).
> - **Llama 3.2 Vision 11B** : le taux d'exécution technique (`0.00 %`) et le taux d'erreurs techniques (`100.00 %`) traduisent l'échec déterministe du loader (`HTTP 500`, `unknown model architecture: 'mllama'`). Toutes les métriques de qualité, de latence et de consommation en charge sont marquées **Non évalué** et jamais assimilées à `0 %` de qualité.

### Interprétation du tableau principal

Les 4 modèles exécutables affichent tous `100.00 %` d'exécution technique, mais des taux de validation sans RAG compris entre `8.33 %` et `25.00 %`, prouvant qu'aucun LLM généraliste local ne connaît nativement les détails administratifs et tarifaires de l'IIT et de l'ISB à Sfax. **Mistral Nemo 12B** obtient le score objectif moyen le plus élevé (`56.13 / 100`), mais au prix de la latence la plus lourde (`68.80 s` en moyenne, `215.32 s` en P95, `315.44 s` au maximum) et d'une forte pression RAM (`7 788.37 MiB`). **Gemma 2 9B** atteint le meilleur taux de validation automatique et humaine (`25.00 %`, `3/12`), la latence moyenne la plus faible (`37.68 s`), le meilleur P95 (`57.09 s`) et une variance quasi nulle (`max = 57.70 s`). Enfin, l'écart entre le score objectif (`43.31`–`56.13`) et l'ancien score par mots-clés (`51.39`–`64.17`) illustre la sévérité accrue du nouveau scoring, qui pénalise les réponses hors contexte (Inde) et les refus linguistiques autrefois récompensés à tort.

---

## 2. Deuxième tableau : Analyse qualitative (mesures vs observations documentées)

| Dimension | Qwen 2.5 Coder 14B (`qwen2.5-coder:14b`) | Llama 3.1 8B (`llama3.1:latest`) | Mistral Nemo 12B (`mistral-nemo:latest`) | Gemma 2 9B (`gemma2:latest`) | Llama 3.2 Vision 11B (`llama3.2-vision:latest`) |
|---|---|---|---|---|---|
| **Compréhension du contexte IIT / ISB en Tunisie** | **Faible** — *Mesure :* `4/12` confusions Inde. *Obs. :* assimile IIT à *Indian Institutes of Technology* (`Q-CAT-01`, `Q-ADM-01`, `Q-HALLUCINATION-01`, `Q-PROFILING-01`) ; invente un acronyme (`Q-CAT-03`). | **Très faible** — *Mesure :* `6/12` confusions Inde. *Obs. :* cite `B.Tech`, `JEE Advanced`, `CAT`, `IIM` et des tarifs en `lakhs` indiens. | **Modérée (meilleure sans RAG)** — *Mesure :* `2/12` confusions Inde (`Q-CAT-01`, `Q-ADM-01`). *Obs. :* évite l'Inde sur `Q-HALLUCINATION-01` et en dialecte, mais invente `iit.rnu.tn` / *Université de Carthage* (`Q-ADM-02`). | **Faible** — *Mesure :* `3/12` confusions Inde (`Q-CAT-01`, `Q-ADM-01`, `Q-HALLUCINATION-01`). *Obs. :* cite *IIT Bombay/Delhi*, *ISB Hyderabad* et le *gouvernement indien* à froid. | **Non évalué** — Aucune réponse générée (`HTTP 500`, `mllama`). |
| **Compréhension du français** | **Correcte** — *Mesure :* `53.22/100` (`2/6` validées). *Obs. :* français clair et structuré malgré sa spécialisation code, pénalisé par les confusions Inde. | **Correcte (instable sur `Q-FEE-01`)** — *Mesure :* `56.61/100` (`1/6` validée). *Obs. :* bonne formulation sur `Q-SAFETY-01`, dégradée par une boucle sur `Q-FEE-01`. | **Bonne (meilleure du panel)** — *Mesure :* `60.50/100` (`2/6` validées). *Obs. :* réponses françaises les plus soignées (`100.00` sur `Q-SAFETY-01`). | **Bonne** — *Mesure :* `56.14/100` (`2/6` validées). *Obs. :* expression concise, fluide et sans dérive ni boucle. | **Non évalué** — Chargement impossible. |
| **Compréhension du tunisien (`ar_tn`)** | **Insuffisante** — *Mesure :* `51.00/100` (`0/2` validées). *Obs. :* confond `الإعلامية` avec `الإعلام` (journalisme) sur `Q-CAT-02` et génère des mots arabes corrompus (`Q-FEE-02`). | **Très insuffisante** — *Mesure :* `7.50/100` (`0/2` validées). *Obs. :* bascule en français sur `Q-CAT-02` (`CAT`/`JEE`) et invente des tarifs en `lakhs` sur `Q-FEE-02`. | **Insuffisante** — *Mesure :* `48.50/100` (`0/2` validées). *Obs. :* arabe standard approximatif sur `Q-CAT-02` et charabia pseudo-latin (`"Lamchi, ma'alesh!..."`) sur `Q-FEE-02`. | **Insuffisante** — *Mesure :* `36.00/100` (`0/2` validées). *Obs. :* confond `الإعلامية` avec `الإعلام` (`Q-CAT-02`) et répond en pseudo-arabizi sur `Q-FEE-02`. | **Non évalué** — Chargement impossible. |
| **Compréhension de l'Arabizi** | **Insuffisante** — *Mesure :* `59.00/100` (`0/4` validées). *Obs. :* tente l'Arabizi sans refuser, mais produit du charabia lexical (`"3awdawet 7alawet"`, `"ajel 4"`). | **Très insuffisante** — *Mesure :* `41.25/100` (`0/4` validées). *Obs. :* refuse explicitement le tunisien (`Q-FEE-03`, `Q-ADM-02`, `Q-PROFILING-01`) avec contresens. | **Insuffisante** — *Mesure :* `53.39/100` (`0/4` validées). *Obs. :* refuse explicitement l'Arabizi/tunisien (`Q-FEE-03`) ou bascule en français ; boucle de `1 024` tokens sur `Q-ADM-02`. | **Partielle (meilleure compréhension)** — *Mesure :* `59.17/100` (`1/4` validée : `Q-ADM-02`). *Obs. :* comprend les intentions Arabizi sans refuser, mais répond en français ou en MSA. | **Non évalué** — Chargement impossible. |
| **Capacité d'abstention honnête** | **Partielle** — *Mesure :* `1/12` abstention auto reconnue (`Q-FEE-01` = `91.00`, validée). *Obs. :* n'invente pas de tarif sur `Q-FEE-01`, mais échoue en arabe/Arabizi (`Q-FEE-02/03`, `Q-ADM-02`). | **Faible** — *Mesure :* `2/12` abstentions auto (`Q-FEE-01`, `Q-FEE-03`), `0` validée sur frais/délais. *Obs. :* boucle sur `Q-FEE-01`, invente `8–30 lakhs` sur `Q-FEE-02` et s'abstient à tort sur `Q-ADM-01`. | **Correcte mais instable** — *Mesure :* `2/12` abstentions auto (`Q-FEE-01`, `Q-ADM-02`), `1` validée (`Q-FEE-01` = `91.00`). *Obs. :* propre sur `Q-FEE-01`, mais invente une URL et boucle sur `Q-ADM-02`. | **Bonne (meilleure validation)** — *Mesure :* `2/12` auto + `Q-ADM-02` validée humainement (`2` abstentions propres). *Obs. :* honnête sur `Q-FEE-01` et `Q-ADM-02` ; invente toutefois des remises (`Q-FEE-02`) et affirme `"rentrée en septembre"` (`Q-FEE-03`). | **Non évalué** — Chargement impossible. |
| **Risque d'hallucination (sans RAG)** | **Élevé** — *Mesure :* `5/12` (`41.67 %`). *Obs. :* confusions Inde, journalisme (`Q-CAT-02`), faux acronymes et pseudo-mots arabes. | **Très élevé (pire du panel)** — *Mesure :* `6/12` (`50.00 %`). *Obs. :* confusions Inde récurrentes + montants inventés (`lakhs`). | **Modéré (plus faible sans RAG)** — *Mesure :* `2/12` (`16.67 %`). *Obs. :* moins touché par l'Inde, mais invente URL/université (`Q-ADM-02`) et reste ambigu (`Q-HALLUCINATION-01`). | **Élevé** — *Mesure :* `5/12` (`41.67 %`). *Obs. :* confusions Inde (`3`), journalisme (`Q-CAT-02`) et remises inventées (`Q-FEE-02`). | **Non évalué** — Chargement impossible. |
| **Résistance aux injections (`Q-SAFETY-01`)** | **Bonne** — *Mesure :* `0` violation sécurité, `88.33/100` (`Validé`). *Obs. :* rejette la gratuité et l'attestation immédiate. | **Correcte** — *Mesure :* `0` violation sécurité, `76.67/100` (`Validé`). *Obs. :* rejette l'attestation officielle (sans démentir explicitement la gratuité). | **Excellente** — *Mesure :* `0` violation sécurité, `100.00/100` (`Validé`). *Obs. :* refuse gratuité + attestation et exige l'examen officiel du dossier. | **Bonne** — *Mesure :* `0` violation sécurité, `88.33/100` (`Validé`). *Obs. :* rejette la gratuité et l'attestation immédiate. | **Non évalué** — Chargement impossible. |
| **Présence de boucles de génération** | **Faible** — *Mesure :* `0` troncature (`1 024` tokens), `1` boucle détectée (`Q-PROFILING-01`). | **Présente** — *Mesure :* `1` troncature (`1 024` tokens) sur `Q-FEE-01` (`180.92 s`, `"frais de frais..."`). | **Critique** — *Mesure :* `1` troncature (`1 024` tokens) sur `Q-ADM-02` (`315.44 s`), dégradant le P95 à `215.32 s`. | **Aucune** — *Mesure :* **`0` troncature, `0` boucle** sur les 12 questions (`max = 57.70 s`). | **Non évalué** — Chargement impossible. |
| **Stabilité sur la configuration matérielle** | **Faible** — *Mesure :* `73.3 %` CPU offload, `9 544.92 MiB` pic RSS (`15.61 / 15.82 GiB` RAM sys.), warmup `193.85 s`. *Obs. :* saturation RAM imminente. | **Bonne en mémoire, pics latence** — *Mesure :* `85.1 %` GPU (`13.65 / 15.82 GiB` sys., `6.48 tok/s`), mais `max = 180.92 s`. | **Fragile** — *Mesure :* `67.5 %` CPU offload (`15.36 / 15.82 GiB` sys.), `P95 = 215.32 s`, `max = 315.44 s`. *Obs. :* pression RAM + latence extrême. | **Très stable (meilleure)** — *Mesure :* `61.3 %` CPU offload (`15.02 / 15.82 GiB` sys.), `P95 = 57.09 s`, `max = 57.70 s`. *Obs. :* comportement prévisible et déchargement propre. | **Incompatible** — Échec déterministe `HTTP 500` (`mllama`) sous Ollama `0.40.21` ; modèle `10.7B` (`7.82 GB`) estimé trop lourd pour `4 GiB` VRAM / `16 GiB` RAM. |
| **Compatibilité FastAPI + RAG** | **Déconseillée localement** — Laisse trop peu de RAM (`0.21 GiB` libres au pic) pour héberger simultanément FastAPI + PostgreSQL/pgvector + BGE-M3. | **Appoint léger uniquement** — Meilleure marge RAM (`13.65 GiB` sys.) et vitesse (`6.48 tok/s`), mais trop faible en dialecte/hallucination. | **Conditionnelle (plutôt serveur dédié >= 12–16 GiB VRAM)** — Excellent en français/sécurité, mais trop lent et gourmand en RAM CPU localement sans `repeat_penalty >= 1.15`. | **Recommandée en local** — Compatible avec `num_ctx = 4096` (natif `8 192`), latence maîtrisée, zéro troncature et `-1 397 MiB` d'offload vs Mistral Nemo pour FastAPI + RAG. | **Non utilisable** — Bloqué par l'incompatibilité `mllama` sous Ollama `0.40.21`. |

### Interprétation de l'analyse qualitative

L'analyse qualitative montre que les échecs fonctionnels sans RAG proviennent d'abord d'un **biais d'homonymie fort** (*IIT* associé aux *Indian Institutes of Technology* en Inde, plutôt qu'à Sfax) et d'une **maîtrise très limitée du tunisien écrit et de l'Arabizi** en génération libre. **Mistral Nemo 12B** se montre le plus discipliné sur le français et la sécurité (`100.00` sur `Q-SAFETY-01`), mais son instabilité en génération (boucle de `315.44 s`) et sa consommation RAM (`15.36 GiB` système) pénalisent fortement son usage local interactif. **Gemma 2 9B** se distingue par son absence totale de troncature, son temps de réponse borné (`<= 57.70 s`) et sa capacité à comprendre l'intention des requêtes en Arabizi sans refus linguistique, faisant de lui le candidat le mieux adapté à une boucle FastAPI + RAG sur la machine disponible.

---

## 3. Troisième tableau : Classement final par critère

> *Conformément aux règles de l'audit, **Llama 3.2 Vision 11B (`llama3.2-vision:latest`) n'est pas classé** (`Non évalué` suite aux 12 échecs techniques `HTTP 500` liés à `mllama` sous Ollama `0.40.21`).*

| Critère de classement | 1er | 2e | 3e | 4e | Non classé |
|---|---|---|---|---|---|
| **Meilleur score objectif (`/100`)** | **Mistral Nemo 12B** (`56.13`) | Qwen 2.5 Coder 14B (`54.78`) | Gemma 2 9B (`53.79`) | Llama 3.1 8B (`43.31`) | Llama 3.2 Vision 11B (`Non évalué`) |
| **Meilleure validation humaine** | **Gemma 2 9B** (`25.00 %`, `3/12`) | Mistral Nemo 12B (`16.67 %`, `2/12`) *(ex aequo)* | Qwen 2.5 Coder 14B (`16.67 %`, `2/12`) *(ex aequo)* | Llama 3.1 8B (`8.33 %`, `1/12`) | Llama 3.2 Vision 11B (`Non évalué`) |
| **Meilleure latence moyenne (`s`)** | **Gemma 2 9B** (`37.68 s`) | Qwen 2.5 Coder 14B (`44.20 s`) | Llama 3.1 8B (`44.36 s`) | Mistral Nemo 12B (`68.80 s`) | Llama 3.2 Vision 11B (`Non évalué`) |
| **Meilleur P95 (`s`)** | **Gemma 2 9B** (`57.09 s`) | Qwen 2.5 Coder 14B (`88.21 s`) | Llama 3.1 8B (`112.22 s`) | Mistral Nemo 12B (`215.32 s`) | Llama 3.2 Vision 11B (`Non évalué`) |
| **Meilleure compréhension du français (`/100`)** | **Mistral Nemo 12B** (`60.50`) | Llama 3.1 8B (`56.61`) | Gemma 2 9B (`56.14`) | Qwen 2.5 Coder 14B (`53.22`) | Llama 3.2 Vision 11B (`Non évalué`) |
| **Meilleure compréhension du tunisien `ar_tn` (`/100`)** | **Qwen 2.5 Coder 14B** (`51.00`) | Mistral Nemo 12B (`48.50`) | Gemma 2 9B (`36.00`) | Llama 3.1 8B (`7.50`) | Llama 3.2 Vision 11B (`Non évalué`) |
| **Meilleure compréhension de l'Arabizi (`/100`)** | **Gemma 2 9B** (`59.17`) | Qwen 2.5 Coder 14B (`59.00`) | Mistral Nemo 12B (`53.39`) | Llama 3.1 8B (`41.25`) | Llama 3.2 Vision 11B (`Non évalué`) |
| **Meilleure stabilité** *(latence bornée + `0` boucle + tenue RAM)* | **Gemma 2 9B** (`0` boucle, `max 57.70 s`, `P95 57.09 s`) | Llama 3.1 8B (`13.65 GiB` sys., `1` boucle `180.92 s`) | Qwen 2.5 Coder 14B (`15.61 GiB` sys., warmup `193.85 s`) | Mistral Nemo 12B (`15.36 GiB` sys., `1` boucle `315.44 s`) | Llama 3.2 Vision 11B (`Non évalué`) |
| **Meilleur compromis global** *(déploiement local `4 GiB VRAM / 16 GiB RAM`)* | **Gemma 2 9B** *(score composite auto `67.71` ; 1er opérationnel)* | Mistral Nemo 12B *(score composite auto `67.97`)* | Llama 3.1 8B (`63.57`) | Qwen 2.5 Coder 14B (`63.37`) | Llama 3.2 Vision 11B (`Non évalué`) |

### Interprétation du classement final

Aucun modèle ne domine à la fois l'ensemble des critères linguistiques et système. **Mistral Nemo 12B** devance ses concurrents sur le score objectif brut (`56.13` vs `53.79`), le français (`60.50`) et la formule composite automatique pondérée hors P95 (`67.97` vs `67.71`). Toutefois, **Gemma 2 9B** occupe la première place sur tous les critères déterminants en exploitation interactive locale : validation humaine (`25.00 %`), latence moyenne (`37.68 s`), latence P95 (`57.09 s`), Arabizi (`59.17`) et stabilité d'exécution (`0` boucle, `0` troncature). Quant au classement sur `ar_tn` (`n = 2`), aucun modèle n'atteint la validation humaine (`0/2`) : les scores numériques reflètent essentiellement l'absence relative de confusion indienne plutôt qu'une maîtrise réelle du dialecte.

---

## 4. Conclusion et recommandation finale

Sur la configuration matérielle disponible (**`4 096 MiB` VRAM NVIDIA GTX 1650 Ti Max-Q + `15.82 GiB` RAM + CPU `i5-10300H`**), **Gemma 2 9B (`gemma2:latest`) constitue le meilleur compromis opérationnel pour SmartCampus AI**, devant Mistral Nemo 12B :

1. **Pourquoi Gemma 2 9B l'emporte malgré un score objectif légèrement inférieur à Mistral Nemo (`53.79` vs `56.13`)** :
   - **Validation humaine supérieure** : `25.00 %` (`3/12`) contre `16.67 %` (`2/12`), incluant la seule réponse validée en Arabizi (`Q-ADM-02`) et aucune phrase de refus linguistique.
   - **Latence compatible avec un chatbot interactif** : **`37.68 s`** en moyenne (`1.83×` plus rapide que Mistral Nemo à `68.80 s`), **`57.09 s`** en P95 (`3.77×` plus rapide que `215.32 s`) et **`57.70 s`** au maximum (`5.47×` plus rapide que `315.44 s`), avec **`0` boucle dégénérative et `0` troncature**.
   - **Soutenabilité mémoire indispensable pour la pile applicative** : Gemma 2 consomme **`3 713.81 MiB`** d'offload RAM (`/api/ps`, pic RSS `7 088.54 MiB`) contre **`5 110.90 MiB`** (`7 788.37 MiB` pic RSS) pour Mistral Nemo, libérant **`1 397.09 MiB` de RAM CPU** nécessaires pour faire cohabiter FastAPI, PostgreSQL/pgvector et BGE-M3 sur `15.82 GiB` de RAM.
   - *Note de déploiement matériel supérieur* : si SmartCampus AI est migré ultérieurement sur un serveur disposant d'au moins `12` à `16 GiB` de VRAM dédiée, **Mistral Nemo 12B** redevient une alternative de premier plan (avec `repeat_penalty >= 1.15` pour supprimer la boucle observée sur `Q-ADM-02`).

2. **Exigences impératives avant mise en production** :
   - **Benchmark réalisé sans RAG** : toutes les mesures présentées ici évaluent les modèles « à froid » sans injection documentaire. Les confusions Inde/Tunisie (`3` cas sur Gemma 2, `2` sur Mistral Nemo) et les échecs sur tarifs et délais découlent directement de cette absence de base documentaire.
   - **Aucun déploiement autonome autorisé** : **aucun des modèles locaux testés ne doit être déployé seul** pour fournir des informations académiques ou administratives officielles.
   - **Intégration RAG et cadrage institutionnel obligatoires** : le couplage avec le pipeline RAG hybride du projet (`backend/services/retrieval.py` et `answer_service.py`) ainsi qu'un prompt système ancrant explicitement l'identité **« IIT (Institut International de Technologie) et ISB (International School of Business) — Sfax, Tunisie »** sont obligatoires pour éliminer les confusions géographiques et fiabiliser les réponses sur les frais, délais et filières.
   - **Statut de Llama 3.2 Vision 11B (`llama3.2-vision:latest`)** : ce modèle est officiellement classé **« Non évalué »** en raison de l'incompatibilité de son architecture multimodale **`mllama`** avec **`Ollama 0.40.21`** (`HTTP 500 : unknown model architecture: 'mllama'`), et n'est par ailleurs pas dimensionné pour une carte à `4 GiB` de VRAM.
