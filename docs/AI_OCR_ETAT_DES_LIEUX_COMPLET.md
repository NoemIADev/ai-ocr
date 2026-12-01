# AI-OCR — état des lieux technique et documentaire complet

## Référence, méthode et limites de cet audit

- Date de mise à jour : 6 novembre 2026, fuseau Europe/Paris.
- Branche ouverte et analysée : **`main`**.
- Commit de référence : **`f882541ecdd43654eb244ecd1c954bd00776e630`**, `merge`. Comparaison avec la référence précédente `73cc923`, notamment `46f4867` (statuts, CEPC, projection webhook), `ab4801f` (résumés) et `f882541` (statuts de pièces en erreur).
- État initial : `app/worker_test.py` modifié localement (constante `JOB_ID` passée de 509 à 534), 17 traces Markdown non suivies dans `app/demo/`, et ce document déjà présent mais non suivi dans `docs/`. Ces fichiers ne prouvent pas le déploiement du code. Les traces ne sont pas reproduites ; le seul changement applicatif local est le choix du job de démonstration.
- Périmètre : inventaire de tous les fichiers suivis, inspection statique du code, des configurations de lancement, des schémas, des prompts, des tests et de la documentation. Les autres branches ne sont pas nécessaires pour décrire cet état et n'ont pas été auditées.
- Lecture des sources et du diff récent, analyse AST, exécution locale des tests avec configuration fictive et doubles AWS/HTTP (résultats en §7.1). Aucun lancement d'un vrai job, d'AWS, de MySQL distant, de Docker, de dev8 ou de production ; SQLite en mémoire est utilisé par des tests. Les anciens rapports ne constituent pas une preuve du fonctionnement courant.
- Les exemples ci-dessous sont **synthétiques**. Les identifiants, clés de stockage et identités qu'ils contiennent sont des valeurs fictives ; aucun dossier réel n'est reproduit. Les contenus des fichiers `.env`, des profils AWS et des dossiers de démonstration ne servent pas de source de données à ce document.
- Les références de fonctions et les annexes désignent le code courant, modifications locales comprises ; les numéros de ligne sont indicatifs et évolueront. Les versions de dépendances citées viennent des fichiers du dépôt et non d'une consultation de versions disponibles sur Internet.

### Niveaux de preuve

| Mention | Signification |
|---|---|
| **Constaté dans le code** | Comportement directement déterminable par lecture des sources ; ne garantit pas un fonctionnement en infrastructure réelle. |
| **Documenté uniquement** | Affirmation d'un README, commentaire, prompt ou document, dont l'exécution ou l'intégration n'est pas démontrée. Une règle dans un prompt est une instruction au modèle, pas une garantie qu'il la respecte. |
| **Hypothèse** | Conséquence possible à mesurer ou à confirmer ; ne doit pas être présentée comme un incident observé. |
| **Non vérifiable** | Dépend d'une infrastructure, de données réelles, d'un autre dépôt ou d'un test qui n'a pas été exécuté. |

### Ce qu'il faut savoir avant de lire le reste

1. **Le point d'entrée actif est `app.main:app`.** Le dossier `src/ocr/` est une seconde implémentation, différente, et `manon/` un prototype. Leurs comportements ne doivent pas être mélangés.
2. **Le worker principal est actuellement un outil de test sans persistance ni webhook.** Son nom `worker.py` ne signifie pas que son cycle de production est actif. La création des jobs par l'API, elle, écrit toujours en base.
3. Le pipeline dossier classe réellement chaque pièce, puis appelle une analyse spécialisée, puis éventuellement une revue globale. Les extractions immédiates de l'API suivent un autre parcours.
4. Quatre démarches ont un prompt de phase 3 enregistré : **CT, CA, CSA et VC**. Les seize autres sont reconnues mais non exécutables en phase 3.
5. Le statut métier `review.status`, les statuts de chaque pièce, l’enveloppe technique `status/code`, le statut SQL du job et un véritable code HTTP sont distincts. Les anciens champs `verdict` et `automaticValidationAllowed` ne sont plus renvoyés.
6. Le routage CEPC est corrigé. Des limites subsistent : cohérence métier de phase 3 contrôlée partiellement, décalages entre prompts et schémas, suite de tests en échec et absence de livraison à l’application cliente dans le mode courant.

## 1. Architecture générale

### 1.1 Arborescence fonctionnelle

```text
ai-ocr/
├── app/                         Implémentation active
│   ├── main.py                  Application FastAPI, route santé, erreurs HTTP
│   ├── worker.py                Lecture des jobs PENDING, analyse, logs ; écritures commentées
│   ├── worker_test.py           Analyse ciblée par job ID, affichage détaillé
│   ├── database.py              Moteur SQLAlchemy asynchrone et fabrique de sessions
│   ├── logging_config.py        Logs JSON et contexte job/demande/site
│   ├── api/                    Authentification, OCR immédiat, création des jobs
│   ├── config/                 Settings Pydantic
│   ├── models/                 Tables SQLAlchemy
│   ├── repositories/           Accès SQL et transitions des jobs
│   ├── schemas/                Contrats Pydantic d'entrée, d'extraction et de revue
│   ├── processors/             Processeurs des endpoints OCR ; certains réutilisés par le worker
│   ├── services/               Orchestration, AWS, image, routage et contrôles locaux
│   ├── prompts/                Instructions documentaires et métier envoyées au modèle
│   └── demo/                   Traces et exemples de dossiers, pas des tests automatisés
├── src/ocr/                     Implémentation historique, package ocr
├── manon/app/                   Prototype classification/analyse de carte grise
├── tests/                       Tests unittest, doubles Bedrock/S3 et fixtures
├── docs/                        Documentation actuelle et historique, règles transcrites
├── docker/                      Image et Compose de l'API
├── docker_test/                 Image et Compose du worker ciblé
├── script/codedeploy.sh          Installation d'une release et lancement Docker
├── appspec.yml                  Contrat AWS CodeDeploy
├── pyproject.toml               Projet, dépendances déclarées, configuration uv
├── uv.lock                      Résolution des dépendances
├── .env.example                 Noms de configuration et exemples ; aucune valeur sensible reproduite ici
├── .python-version              Version Python de développement
├── .gitignore                   Exclusion env, caches, sorties et fichiers d'IDE
└── README.md                    Présentation et commandes, avec éléments devenus obsolètes
```

L'inventaire Git contient **237 fichiers suivis** : 121 dans `app`, 31 dans `src`, 12 dans `manon`, 29 dans `tests`, 21 dans `docs`, 5 dans `docker`, 7 dans `docker_test`, 1 dans `script` et 8 fichiers de racine. Les caches, environnements virtuels et traces locales non suivies ne sont pas le code livré. Les annexes recensent les modules techniques sans reproduire de données de dossiers réels.

### 1.2 Stack et dépendances

Python **>= 3.12**, FastAPI, Uvicorn, Pydantic v2 / pydantic-settings, SQLAlchemy 2 asynchrone et pilote MySQL `asyncmy`. Les opérations AWS utilisent `boto3` / `botocore`, les images Pillow, NumPy et OpenCV headless, les PDF `pypdfium2`, les logs `python-json-logger`. `requests` est prévu pour les webhooks et `python-multipart` pour les uploads.

| Dépendance | Version résolue dans `uv.lock` | Fonction |
|---|---|---|
| FastAPI / Uvicorn | 0.137.1 / 0.49.0 | API ASGI et serveur |
| Pydantic / pydantic-settings | 2.13.4 / 2.14.1 | Validation et configuration |
| SQLAlchemy / asyncmy | 2.0.51 / 0.2.11 | ORM asynchrone, MySQL |
| boto3 / botocore | 1.43.30 / 1.43.30 | Clients AWS |
| NumPy / OpenCV headless | 2.5.1 / 5.0.0.93 | Prétraitement et mesures d'image |
| Pillow / pypdfium2 | 12.3.0 / 5.13.0 | Images et inspection PDF |
| requests | 2.34.2 | Client HTTP du webhook désactivé |
| python-json-logger | 4.1.0 | Sérialisation JSON des logs |
| python-multipart | 0.0.32 | Réception multipart |

`pyproject.toml` indique `package = false` pour uv. La version déclarée du projet est `0.1.0`, celle de l'API `1.0.0`. Le conteneur de test remplace volontairement certaines dépendances après installation : ne pas lui attribuer les versions du lock principal.

### 1.3 Points d'entrée et dépendances externes

| Entrée | Comportement réel |
|---|---|
| `uvicorn app.main:app` | Expose les routeurs OCR et demandes. N'exécute aucun worker automatiquement. |
| `python -m app.worker` | Lit un lot de jobs en attente, analyse séquentiellement, journalise puis termine. Aucun commit ni webhook actif. |
| `python -m app.worker_test --job-id ...` | Lit un seul job PENDING/DEMAND précis et affiche ses résultats ; aucune persistance. |
| `docker/entrypoint.sh` | Lance l'API avec `--reload` si `APP_ENV=dev`. |
| `docker_test/entrypoint.sh` | Vérifie les imports NumPy/OpenCV puis lance `app.worker_test`. |
| `src/ocr/main.py`, `src/ocr/worker.py` | Autres entrées possibles si invoquées explicitement ; non sélectionnées par les Dockerfiles actuels. |
| `manon/app/main.py` | Prototype autonome utilisant des imports relatifs au répertoire d'exécution ; non déployé par le Compose principal. |

MySQL stocke les sites, les références de fichiers et les jobs. S3 conserve les documents ; le worker les télécharge. Bedrock reçoit les images/PDF pour classification et extraction, puis uniquement du JSON pour la phase 3. Aucun moteur OCR local de type Tesseract n'est appelé sur le parcours principal : OpenCV prépare l'image et le modèle multimodal réalise la lecture.

Les profils AWS S3 et Bedrock ainsi que le bucket sont lus dans le JSON `website.config` via `Website` (`app/models/website.py:9`). Les clés utilisées sont `AWS_S3_PROFILE`, `AWS_S3_ATTACHMENT_BUCKET`, `AWS_PROFILE`. Il ne s'agit pas de valeurs directement prises dans le payload client. Le choix du modèle Bedrock reste une configuration de processus, pas un choix par dossier.

### 1.4 API FastAPI

Sources : `app/main.py:15`, `app/api/auth.py:14`, `app/api/demand_routes.py:21`, `app/api/ocr_routes.py:24`.

| Route | Entrée | Résultat et limites |
|---|---|---|
| `GET /v1/health` | Aucune authentification | `{"status":"ok"}` ; ne vérifie ni MySQL ni AWS. |
| `GET /v1/test` | Bearer requis | Route de développement retournant un message fixe. |
| `POST /v1/demands/check` | JSON `DemandCheckRequest` | Vérifie le site et son bucket, crée un job, retourne HTTP 202. Ne valide pas l'existence des objets S3. |
| `POST /v1/upload` | `document_type`, fichiers multipart, `fields` facultatif | Exécution immédiate d'un processeur dans un thread ; HTTP 200 si résultat. |
| `GET /v1/files` | Liste `s3_keys`, `document_type`, `fields` | Recherche les fichiers SQL, impose un même site et un bucket, puis OCR immédiat. |

Le Bearer est comparé à `settings.API_KEY` avec `secrets.compare_digest`. Il n'y a pas d'association clé/client/site dans le code actif. L'accès aux routes ne constitue donc pas une isolation entre sites. L'API de fichiers déduplique les clés demandées, signale les clés absentes, remet les fichiers dans l'ordre de la requête et rejette un ensemble appartenant à plusieurs sites.

Les six processeurs enregistrés sont `identity_card`, `vehicle_registration`, `driving_license`, `driving_test_certificate`, `proof_of_address`, `vehicle_insurance`. Ni passeport, ni titre de séjour, ni CERFA, ni contrôle technique ne disposent d'un identifiant d'endpoint OCR immédiat dans ce registre, même si le worker sait analyser plusieurs de ces catégories.

L'upload lit intégralement chaque fichier en mémoire. Il rejette l'absence de fichiers et les contenus vides, mais les contrôles de taille, MIME et nombre de pages restent des TODO. Les erreurs `UnsupportedDocumentError` deviennent HTTP 415 ; `InvalidBedrockResponseError` devient HTTP 502 avec éventuellement `rawResponse`. Les autres exceptions sont converties par le gestionnaire général en HTTP 500. Les erreurs FastAPI de validation de requête conservent leur traitement standard : il n'y a pas de gestionnaire dédié pour uniformiser leur enveloppe avec toutes les autres erreurs.

`app/api/document_routes.py` ne contient que des TODO ; aucune route de consultation d'un job n'y est implémentée. Les interfaces OpenAPI/Swagger générées par FastAPI ne sont pas un front métier.

### 1.5 Deux parcours OCR à ne pas confondre

**Dossier :** `review_documents()` utilise classification structurée, prétraitement des images et schémas documentaires, puis `review()` orchestre la conformité.

**OCR immédiat :** le client impose le type. Les processeurs CNI, permis et carte grise utilisent un prompt construit à partir de dictionnaires `_FIELDS`, puis un JSON texte, sans passer par la classification commune ni par la phase 3. Le JDD utilise son prompt spécialisé via une réponse JSON texte. Le CEPC et l'assurance utilisent les blocs multimodaux et le contrat structuré commun. Ainsi, appeler l'API CNI et soumettre la même CNI au worker ne garantit ni le même schéma ni les mêmes contrôles.

## 2. Pipeline complet d'un dossier

### 2.1 De la requête au job

1. Le client envoie `demand` et éventuellement `webhookUrl`.
2. Pydantic valide les champs typés et conserve les champs supplémentaires de `DemandPayload`.
3. L'API recherche le site ; site absent => 404, bucket absent => 500.
4. `WorkerJobRepository.create()` construit `ai_ocr_worker_job`, affecte le type `DEMAND`, ajoute la transition `PENDING`, fait `session.add`, `commit`, puis `refresh`.
5. L'API renvoie `jobId` et `pending` avec un HTTP 202. Cette réponse ne signifie pas que l'OCR a été lancé.
6. Un lancement distinct du worker sélectionne les jobs. Aucun ordonnanceur permanent, service Compose worker de production ou tâche périodique n'est défini dans les fichiers de déploiement inspectés.

Le worker traite le `job.payload["demand"]`, pas une reconstruction complète de la demande à partir de la table `demand`. `DemandRepository.find_pending()` existe mais n'est pas utilisé sur ce parcours.

### 2.2 Sélection actuelle du worker

`app/worker.py:93` exécute un `SELECT` filtrant `status=PENDING` et `type=DEMAND`, trie par `created_at`, limite à `DEMAND_WORKER_BATCH_SIZE` (défaut 1), puis parcourt les résultats avec une boucle `for`.

**Constaté :** l'appel historique à `claim_pending()` est commenté. Aucune réservation, aucun `FOR UPDATE`, aucune transition `PROCESSING`, aucune mutation du job n'est faite sur ce parcours actuel. Le job reste PENDING après une analyse réussie. Un second lancement peut reprendre le même job et deux processus peuvent analyser le même job simultanément.

`_process_job()` valide le payload, relit le site, crée `S3Service` avec son profil/bucket, puis appelle synchroniquement `review()`. Les instructions `mark_done`, `mark_failed`, `commit`, `rollback` et l'envoi du webhook sont conservées en commentaires. La variable `body` est construite par `build_webhook_payload(result)` (`app/services/webhook_payload_service.py`) mais n’est pas transmise. `final_status` vaut `SUCCESS` seulement si cette enveloppe indique `success`, sinon `ERROR`. La fonction retourne implicitement `None` ; elle ne sauvegarde pas son résultat dans un fichier.

### 2.3 Phase 1 — récupération et classification

Source principale : `app/services/document_analysis_service.py:191`.

Pour chaque entrée de `demand.attachments`, le service prépare un objet de traçabilité `DocumentRouting`. `category_for_label()` estime le type attendu à partir du libellé métier `filename` : accents, casse, `_` et tirets sont normalisés. Ce type attendu **ne décide pas du type réellement analysé**.

- Pas de références, ou uniquement des références vides : `missing_document`, étape `input`. Aucun appel S3/Bedrock pour cette pièce.
- Sinon : initialisation paresseuse d'un `BedrockService` réutilisé pour les pièces du dossier, téléchargement de toutes les références S3 de la pièce, préparation des blocs.
- Un PDF est transmis comme document natif ; une image est préparée en deux versions, originale et optimisée.
- `_analyse()` appelle Bedrock avec `document_classification.txt`, un schéma `DocumentClassification` et `maxTokens=500`.
- La réponse attendue contient exactement `documentType` et `detectedDocument`. Le schéma strict interdit les champs supplémentaires, limite le libellé à 120 caractères et exclut notamment retours à la ligne et chevrons.
- Le type détecté pilote le routage. `OTHER` et `UNKNOWN` sont des réponses valides de classification mais conduisent à `unsupported_document`, sans analyse spécialisée.

Une même pièce peut contenir plusieurs références/pages, mais ne produit qu'une classification globale et une analyse globale. Il n'y a pas de segmentation implémentée d'un PDF contenant plusieurs documents de natures différentes. Le classement par libellé ne dispense jamais de l'appel de classification pour une pièce renseignée.

### 2.4 Pièces mal rangées

`routing.misplaced` vaut la comparaison entre type attendu et type détecté lorsqu'un type attendu existe et que le type détecté est pris en charge ; sinon il peut rester `null`. La phase 2 suit la nature réelle du document. Aucun déplacement S3, aucune réaffectation SQL et aucune modification de l'ID de pièce ne sont effectués.

Les prompts de phase 3 demandent de chercher les justificatifs dans **tous les blocs**, de déterminer leur rôle à partir des preuves et de ne pas assimiler un bloc vide à une absence globale. Les champs `role` et `declaredRole` ne sont que des indices. Python laisse `resolvedRole=UNKNOWN` et `roleStatus=TO_VERIFY` ; le modèle peut raisonner sur les rôles dans ses contrôles, mais le code ne réécrit pas ces champs à partir de sa réponse.

Cas particulier du permis : `prompt_for_driving_licence_role()` sélectionne la variante identité lorsque le libellé indique ce rôle, sauf si la pièce est explicitement mal rangée. Un permis mal rangé utilise alors le prompt général permis.

### 2.5 Phase 2 — catégories, données et contrôles

Sources : `document_analysis_service.py:29`, `app/schemas/document_analysis.py:150`.

| Type | Prompt choisi, dans `app/prompts/` | Données principales | Situation réelle |
|---|---|---|---|
| `IDENTITY_CARD` | `carte_identite_system_prompt.txt` | Identité, numéro, naissance, dates, faces, MRZ | Routé ; contrôles de validité prescrits au modèle |
| `PASSPORT` | `passport_system_prompt.txt` | Identité, numéro, pages, dates, MRZ | Routé |
| `RESIDENCE_PERMIT` | `titre_sejour_system_prompt.txt` | Identité, titre, dates, mentions | Routé |
| `DRIVING_LICENCE` | `permis_conduire_system_prompt.txt` ou `permis_conduire_ID_prompt.txt` | Identité, catégories, dates, faces | Routé ; choix de variante selon libellé/rangement |
| `DRIVING_TEST_CERTIFICATE` | `certificat_permis_prompt.txt` | CEPC, résultat d'examen, début de validité, restrictions | Processeur spécialisé appelé avant tout lookup du registre générique ; raccordement corrigé |
| `VEHICLE_REGISTRATION` | `carte_grise_system_prompt.txt` | Immatriculation, VIN, titulaires, mentions de vente | Routé ; une CG barrée est une observation à contextualiser |
| `VEHICLE_INSURANCE` | `prompt_assurance_vehicule.txt` | Assureur, personnes, véhicules, garanties, anomalies | Routé avec schéma spécialisé |
| `PROOF_OF_ADDRESS` | `justificatif_domicile_system_prompt.txt` | Type, émetteur, identité, adresse, date | Routé ; ancienneté évaluée par le modèle |
| `CERFA_REGISTRATION` | `cerfa_immatriculation.txt` | Véhicule, titulaire, cotitulaire, signatures | Routé avec sections typées |
| `CERFA_MANDATE` | `cerfa_mandat.txt` | Mandant, mandataire, véhicule, validation | Routé |
| `CERFA_TRANSFER` | `cerfa_cession.txt` | Vendeur, acheteur, cotitulaires, signatures, date | Routé ; ne sélectionne pas `certificat_cession_prompt.txt` |
| `TECHNICAL_INSPECTION` | `controle_technique_system_prompt.txt` | Immatriculation, VIN, dates, résultat A/S/R | Routé vers le schéma générique, pas vers le processeur déterministe autonome |
| `HOSTING_CERTIFICATE` | `attestation_hebergement_system_prompt.txt` | Hébergeur, hébergé, adresse, date, signature | Routé |
| `FAMILY_RECORD_BOOK` | `livret_famille_system_prompt.txt` | Sections et pages, événements familiaux | Routé |
| `FFVE_CERTIFICATE` | `ffve_prompt.txt` | Identification, champs et texte par page | Routé avec contrat FFVE distinct, sans `status` individuel générique |

**Ancien défaut CEPC résolu :** dans `review_documents()`, la branche `DRIVING_TEST_CERTIFICATE` appelle désormais `DrivingTestCertificateProcessor.process_blocks()` avant le `else` contenant `ANALYSIS_MODELS[category]`. L’absence du CEPC dans ce registre générique n’est donc plus un défaut. Les tests `test_driving_test_certificate` et `test_cepc_compliance`, exécutés dans le lot ciblé (§7.1), couvrent ce parcours avec des réponses simulées ; cela ne mesure pas la lecture de vrais CEPC par Bedrock.

Chaque analyse ordinaire utilise les blocs déjà préparés, son prompt et un schéma JSON Pydantic, avec `maxTokens=8000`. Une date de référence calculée dans le fuseau Europe/Paris est ajoutée aux blocs, sauf assurance et CEPC. Le contexte client complet, la démarche et les autres pièces ne sont pas transmis à cette analyse individuelle.

### 2.6 Validation des réponses, lisibilité et complétude

Les schémas ordinaires et les contrôles utilisent le type partagé `Status` : `COMPLIANT`, `NON_COMPLIANT`, `MANUAL_REVIEW_REQUIRED` (`app/schemas/phase3_review.py`). Un `status=null` est refusé par Pydantic, sans conversion automatique. Des prompts documentaires conservent pourtant `valid/invalid/undetermined` et `passed/failed/not_applicable` (notamment CNI et mandat) : le schéma transmis au modèle est courant, mais ce conflit d’instructions reste à évaluer avec le vrai modèle. Les états d’identification FFVE/CEPC et les champs de données nullable sont distincts et restent autorisés. Le code générique ne recalcule pas le verdict à partir des contrôles. Il valide principalement le discriminant, les types et la confiance entre 0 et 1.

Les objets `data` génériques acceptent des champs supplémentaires. Beaucoup de leurs champs déclarés sont optionnels et valent `null` ou une liste vide. Cette souplesse préserve des extractions non anticipées, mais ne garantit pas que tous les champs nécessaires à la démarche aient été fournis. Au niveau supérieur, `DocumentAnalysis` ignore les champs supplémentaires ; les sous-contrats stricts peuvent au contraire les refuser.

`BedrockService.extract_tool_input()` cherche un bloc `toolUse` nommé `document_analysis`, puis retire les enveloppes uniques `input` ou `document_analysis` imbriquées. Il ne prend pas un bloc de raisonnement pour une réponse. Il n'existe pas de repli vers un simple texte JSON sur ce parcours structuré.

Pour les catégories ordinaires, si `raw_response.data` est une chaîne JSON qui contient un objet, le service la décode avant validation. Les chaînes JSON d'assurance sont refusées ; le processeur CEPC les refuse également. Une réponse `max_tokens` tronquée n'est pas relancée spécifiquement : son éventuelle invalidité remonte comme réponse non conforme au contrat.

Mesures OpenCV et résultat métier sont distincts. `imageQuality.readable` est un diagnostic statistique, pas une décision automatique de conformité. Le worker ne coupe pas le pipeline sur un score de flou. Les prompts évaluent la lisibilité réelle des champs utiles. Le code ne garantit pas qu'un modèle ne confonde jamais ces deux notions.

### 2.7 Contrats spécialisés

**Assurance.** `VehicleInsuranceAnalysis` ajoute `anomalies` et `uncertainties`. Un validateur limite les codes des contrôles à quatre anomalies documentaires et exige la cohérence entre listes et statut : anomalie => `NON_COMPLIANT`, sinon incertitude => `MANUAL_REVIEW_REQUIRED`, sinon `COMPLIANT`. Les libellés Jira sont vérifiés par `InsuranceAnomaly`. L'absence de date de fin ou une personne assurée différente ne sont pas à elles seules des refus de phase 2 selon le prompt. Ces règles ont donc une partie dans Python et une partie dans les instructions au modèle.

**FFVE.** `FFVEAnalysis` sépare identification (`identified`, `other_document`, `undetermined`) et transcription. Il exige des libellés d'identification cohérents, refuse des pages dupliquées, et `validate_pages()` contrôle la couverture de toutes les pages d'un document identifié et les numéros hors limites. Les PDF sont ouverts avec pypdfium2 pour compter leurs pages ; ils ne sont pas rasterisés dans ce parcours. Le résumé FFVE est compté dans `summary.phase1`, pas dans les compteurs de conformité génériques.

**CEPC.** L'extraction décrit le document et ses observations. `evaluate_certificate()` contient réellement un calcul local de quatre mois calendaires à partir du **début de validité explicite**, sans substituer la date d'examen. Le jour d'expiration est inclus par défaut. Cependant `required_fields` et `accepted_exam_results` valent `None` dans les règles par défaut : les contrôles correspondants restent indéterminés. Ce mécanisme est appelé par le processeur explicite et par le worker ; les paramètres métier par défaut restent incomplets.

**Contrôle technique autonome.** `TechnicalInspectionComplianceService.evaluate()` calcule notamment six mois pour A, deux mois ou une échéance explicite pour S, et un refus pour R. Il compare aussi des identifiants véhicule via un processeur dédié. Ce processeur n'est ni enregistré dans l'API actuelle, ni utilisé par `review_documents()` ; seul son utilitaire `add_calendar_months()` est repris par le CEPC. Les règles de validité du contrôle technique sur le parcours dossier reposent donc sur les prompts de phase 3.

### 2.8 Erreurs par pièce et agrégation

| `error.kind` | Situation | Effet |
|---|---|---|
| `missing_document` | Aucune référence exploitable déclarée | Pas d'appel modèle ; poursuite des autres pièces |
| `unsupported_document` | Classification `OTHER` / `UNKNOWN` ou catégorie sans prompt | Conservation de la classification, pas d'analyse spécialisée |
| `invalid_response` | Validation Pydantic, structure Bedrock ou contrat FFVE incorrect | Conservation possible de `rawResponse`, jamais présentée comme analyse validée |
| `technical_error` | Autre exception, dont S3, décodage image, registre absent | Diagnostic et poursuite des autres pièces |

Les étapes renseignées comprennent `input`, `s3_download`, `file_preparation`, `classification_request`, `classification_response`, `classification_structure`, `prompt_loading`, `analysis_request`, `analysis_response`, `response_structure`. Les exceptions AWS ajoutent éventuellement `awsCode`, `requestId`, `httpStatus`. Une erreur sur une référence arrête l'analyse de cette pièce entière, mais pas celle des autres pièces.

`summary.errors` compte les pièces sans `analysis`, y compris les absences et types non pris en charge : il ne désigne pas uniquement des pannes techniques. La réponse intermédiaire contient `demandId`, `attachments`, `summary` et un `review` initial `MANUAL_REVIEW_REQUIRED` / `PHASE_3_NOT_RUN`, avec résumé explicite. Les compteurs `COMPLIANT`, `NON_COMPLIANT`, `MANUAL_REVIEW_REQUIRED` concernent les analyses validées ; une pièce manquante augmente `errors`, puis reçoit `NON_COMPLIANT` dans la projection webhook, sans modifier ces compteurs internes.

### 2.9 Phase 3 — choix de démarche

`select_phase3_route()` lit `demand.type` ; `demandType` est un alias accepté à la validation. Le champ supplémentaire `typeLabel` n'est utilisé que si `type` est absent. Les entiers, chaînes numériques, codes de routes et libellés normalisés sont reconnus. Un type explicite inconnu n'est pas remplacé par un libellé connu. Les alias explicites anglais ajoutés sont `CHANGE_OWNER` et `CHANGE_ADDRESS` ; ne pas supposer que tous les noms d'énumération anglais sont acceptés comme chaînes. Pour CSA, utiliser notamment `10` ou `CSA`, plutôt que présumer que la chaîne `ADMINISTRATIVE_SITUATION` est un alias.

| ID | Enum `DemandType` | Code | Prompt de phase 3 enregistré |
|---:|---|---|---|
| 1 | CHANGE_OWNER | CT | `changement_titulaire_conformity` |
| 2 | CHANGE_ADDRESS | CA | `adress_change_conformity` |
| 3 | DUPLICATE_LOST_STOLEN | DC perte ou vol | Aucun |
| 4 | DUPLICATE_DAMAGED | DC détérioration | Aucun |
| 5 | CESSION | Cession | Aucun |
| 6 | NEW_VEHICLE | VN | Aucun |
| 7 | CHANGE_STATUS | CS | Aucun |
| 8 | IMPORT_VEHICLE | VI | Aucun |
| 9 | PLATE | PI | Aucun |
| 10 | ADMINISTRATIVE_SITUATION | CSA | `administrative_situation_conformity` |
| 11 | VINTAGE_VEHICLE | VC | `VEHICLE_COLLECTION_CONFORMITY` |
| 12 | CHANGE_TECHNICAL_SPECIFICATIONS | CCT | Aucun |
| 13 | DUPLICATA | DC | Aucun |
| 14 | IMMATRICULATION_WW | WW | Aucun |
| 15 | PURCHASE_DECLARATION | DA | Aucun |
| 16 | VEHICLE_IDENTIFICATION | FIV | Aucun |
| 17 | W_GARAGE | W garage | Aucun |
| 18 | DATA_CORRECTION | Correction / faute de saisie | Aucun |
| 19 | CHANGE_OWNER_WITHOUT_CERTIFICATE | CT sans CG | Aucun |
| 20 | CERTIFICATE_RESEND | Renvoi CG | Aucun |

La présence d'un CEPC classifié empêche explicitement la phase 3 pour toute route autre que CT (`CEPC_PHASE_3_NOT_CONFIGURED`), même si un prompt CA, CSA ou VC existe. Ce garde-fou se base sur la classification, pas sur la réussite de l'extraction CEPC.

### 2.10 Entrée et exécution de la revue

`build_input()` (`app/services/phase3_review_service.py:30`) construit :

- `demandId`, `demandType`, `evaluationDate` ;
- `requestContext` : demande complète sérialisée **sans `attachments`**, y compris ses champs supplémentaires ;
- `hostingContext.declared` ;
- `documents` : chaque pièce déclarée, avec ses résultats existants, `attachmentId`, `label`, `required`, `role`, `analysis`, classification, routage, qualité et erreurs ;
- en l'absence totale d'entrée de résultat : erreur synthétique `analysis_unavailable`.

L'expansion des résultats préserve aussi `sources` et `rawResponse` lorsqu'ils existent. Les réponses mal formées peuvent donc être transmises à la revue avec leur diagnostic, pas seulement les analyses validées. Seul `analysis.warnings` est retiré de la copie transmise ; le résultat individuel original reste intact (`test_phase3_review.py`). Les images et octets PDF ne figurent pas dans ce payload.

`review_phase3()` charge le prompt, retire éventuellement les sections de notes si le marqueur exact `## Prompt\n` est présent, crée un client Bedrock, envoie **un appel logique** `Converse` avec le JSON en texte et le schéma `Phase3Review`, `maxTokens=12000`. Il n'exige pas un nombre minimal de pièces avant cet appel. Les retries peuvent multiplier les requêtes physiques.

Les comparaisons identité, véhicule, adresse et rôles sont demandées au modèle. Python ne calcule ni la liste des contrôles métier obligatoires par démarche, ni la correspondance des identités, ni la complétude de leurs preuves. Le schéma exige des textes non vides pour `point`, `explanation`, `summary` et au moins un libellé de document par contrôle. Il n'exige pas une liste non vide de contrôles.

Les trois statuts métier admis sont `COMPLIANT`, `NON_COMPLIANT`, `MANUAL_REVIEW_REQUIRED`. Le worker de test les affiche comme conforme, non conforme et à vérifier. Avant validation, le reviewer retire le champ obsolète `automaticValidationAllowed` et les contrôles `NOT_APPLICABLE`. Un statut global `NOT_APPLICABLE` reste invalide et déclenche le fallback manuel. Les prompts conservent encore ces anciennes consignes : elles ne décrivent pas le contrat retourné. `scenario` est une chaîne libre, pas une enum imposée par Python.

### 2.11 Échec de phase 3 et résultat final

Un échec produit `MANUAL_REVIEW_REQUIRED`, scénario `UNDETERMINED`, contrôles et blockers vides, motif manuel et `summary="Aucune conclusion disponible ; validation automatique impossible."`. Causes : `BEDROCK_TIMEOUT`, `INVALID_STRUCTURED_RESPONSE`, `PROMPT_UNAVAILABLE`, `BEDROCK_REQUEST_FAILED`. Le résultat conserve `prompt`, `bedrockExecuted`, `error`, `durationSeconds` ; une `ValidationError` ajoute `validationErrors` et `validationDetails` (localisation/type, sans contenu OCR). Sources : `review_phase3()` et `tests/test_phase3_review.py`.

`bedrockExecuted=true` signifie que l’appel a été tenté, pas qu’il a réussi. `durationSeconds` mesure seulement la revue globale, retries inclus. Les callbacks `observer` reçoivent notamment `START`, `SUMMARY`, `NOT_RUN` ; le worker principal n’en fournit pas.

Un garde-fou Python rejette une revue `COMPLIANT` si au moins un document transmis porte une erreur autre que `missing_document`, même si cette pièce n’est pas obligatoire pour la démarche. Cela devient `INVALID_STRUCTURED_RESPONSE` puis revue manuelle. `missing_document` est exempté pour permettre au modèle de rechercher une pièce appropriée dans les autres blocs. Cette exemption ne garantit pas à elle seule que la recherche globale est correcte.

`review()` ne calcule plus de `verdict=ok/warning/error`, ni de booléen d’autovalidation. Il retourne les analyses et leurs compteurs, puis `review.status` comme décision de dossier. Les statuts individuels ne sont pas écrasés par cette décision. Une route absente ou sans prompt donne `MANUAL_REVIEW_REQUIRED`, `reason=PHASE_3_NOT_RUN` et un résumé lisible ; le garde-fou CEPC hors CT produit `CEPC_PHASE_3_NOT_CONFIGURED`. Aucun de ces cas ne signifie que la conformité a été validée. La construction ultérieure de l’enveloppe technique est décrite en §4.8.

## 3. Analyse détaillée de la démarche CSA

### 3.1 Activation et périmètre

La valeur numérique `DemandType.ADMINISTRATIVE_SITUATION=10` est associée à la route `CSA` et au fichier `app/prompts/administrative_situation_conformity.txt` (862 lignes dans le code courant). Aucun service Python CSA spécifique n'existe : sélectionneur et moteur de phase 3 génériques sont réutilisés.

**Ce qui est évalué :** la cohérence documentaire permettant de demander un certificat de situation administrative. **Ce qui n'est pas fait :** consulter un registre administratif, déterminer l'absence réelle de gage/opposition, produire le certificat officiel. Le prompt interdit explicitement de conclure que le véhicule est administrativement libre.

### 3.2 Pièces attendues et recherche globale

Le prompt exige trois pièces : **carte grise, mandat, identité du titulaire/mandant** (`:74`). Il n'exige pas JDD, hébergement, contrôle technique, permis, assurance, cession, demande d'immatriculation ou CSA déjà produit. Il impose de rechercher ces pièces dans tout le dossier, sur la nature réelle issue de classification/extraction, avant de conclure à une absence.

Les erreurs `missing_document` décrivent un bloc vide ; elles ne prouvent une absence globale qu’après recherche des candidates appropriées ailleurs. Les erreurs techniques, types inconnus et `analysis=null` ne sont pas des preuves d'absence. Cette distinction est inscrite dans le prompt, pas implémentée dans un algorithme Python CSA. La projection webhook attribue pourtant `NON_COMPLIANT` à ce bloc vide : ce statut local ne force pas à lui seul le statut global du dossier, qui peut être conforme si le besoin est couvert ailleurs (§4.8).

### 3.3 Comparaison d'identité

Le contrôle principal est `holder_identity` (`:649`) : nom et prénom du **mandant sur le mandat** comparés à ceux de la pièce d'identité. Le mandataire professionnel est une autre personne ou entité et ne doit pas être utilisé comme référence du mandant. Les données du formulaire ne remplacent pas un champ absent d'une pièce.

Normalisations autorisées par le prompt : casse, accents, espaces et présentation des tirets/apostrophes sans changement d'identité. Des prénoms supplémentaires ne constituent pas seuls une contradiction lorsque le prénom du mandat apparaît explicitement dans l'identité et que le nom correspond. Nom de naissance/usage utilisable uniquement si documenté ; aucun lien familial ou marital ne doit être inventé.

| Situation établie par les données | Décision prescrite |
|---|---|
| Identités exploitables et concordantes | `COMPLIANT` pour ce contrôle |
| Identités certainement différentes | `NON_COMPLIANT`, anomalie attribuée à la pièce d'identité |
| Ligne de mandant lisible mais vide, ou mention explicite de non-renseignement | `NON_COMPLIANT` : absence certaine d'identité obligatoire |
| Identité obligatoire réellement absente du dossier | `NON_COMPLIANT` |
| Caractère ambigu, illisible, analyse en échec, rôle non déterminable | `MANUAL_REVIEW_REQUIRED` |
| Valeur non extraite sans preuve d'absence réelle | `MANUAL_REVIEW_REQUIRED` |

Le prompt individuel actif `carte_identite_system_prompt.txt` accepte désormais les cartes nationales françaises et étrangères : le seul pays émetteur ne justifie pas un rejet. Il distingue expiration imprimée des cartes étrangères et prolongations propres aux CNI françaises ; il n’applique pas automatiquement cinq ans de prolongation à une carte étrangère. Ces consignes restent évaluées par le modèle, sans validateur déterministe général d’identité dans le parcours dossier.

Le motif de discordance demandé est : « la pièce d’identité ne correspond au nom indiqué sur le cerfa Mandat 13757*03 ». C'est un texte métier du prompt, pas un code retourné par une fonction Python dédiée.

### 3.4 Exceptions spécifiques CSA

Selon les sections carte grise (`:226`) et résultats des phases précédentes (`:322`) :

- CG barrée **ou** non barrée autorisée ; ni refus ni contrôle manuel pour cette seule raison.
- Titulaire de CG différent du mandant et de l'identité autorisé ; aucun lien de parenté à exiger.
- Pas de comparaison obligatoire supplémentaire des identités CG/mandat ou CG/identité.
- Pas d'autre rapprochement véhicule CG/mandat/formulaire inventé par déduction.
- Incertitude uniquement sur la dénomination du mandataire non bloquante si elle n'empêche pas le contrôle du mandant.
- Date du certificat d'immatriculation conservée si extraite ; ne pas la confondre avec la première mise en circulation ; son absence seule n'est pas bloquante (`:460`).

Les réserves individuelles doivent être contextualisées. Une invalidation qui ne porte que sur une règle non applicable au CSA doit être ignorée **pour la décision métier de phase 3**. Une anomalie applicable, telle qu'une signature obligatoire absente ou une identité expirée selon le contrôle applicable, reste à considérer.

### 3.5 Statut global et autovalidation

Priorité du prompt (`:733`) :

1. `NON_COMPLIANT` si au moins une exigence obligatoire est certainement violée ;
2. sinon `MANUAL_REVIEW_REQUIRED` si une vérification obligatoire ne peut pas aboutir ;
3. sinon `COMPLIANT` si les trois pièces sont exploitables, les identités concordent et aucun blocage n'existe ;
4. Le prompt prévoit encore `NOT_APPLICABLE` pour une entrée hors CSA, mais ce statut global n’est plus admis par `Phase3Review` et entraîne le fallback manuel.

Le prompt prescrit encore un booléen `automaticValidationAllowed`, mais Python le retire avant validation et ne le renvoie plus. La décision consommable est `review.status`. Le schéma ne vérifie pas la cohérence entre ce statut, les contrôles, blockers et raisons manuelles. Le garde-fou sur les erreurs techniques (§2.11) est une protection supplémentaire, pas une validation sémantique complète.

### 3.6 Commentaires destinés au front, y compris en cas conforme

La section `:472` impose **`summary` comme unique commentaire final**, sans ajouter de champ `commentaire` ou `resultatDossier`.

Pour `COMPLIANT`, deux ou trois phrases maximum doivent citer séparément les noms/prénoms lus sur le mandat et sur l'identité, conserver la graphie de chaque source, expliquer leur correspondance et confirmer la présence et conformité applicable des trois pièces. Le modèle ne doit pas remplacer ces deux lectures par une seule identité normalisée.

Pour `NON_COMPLIANT` et `MANUAL_REVIEW_REQUIRED`, le résumé ne contient que les problèmes utiles, un par ligne dans la même chaîne JSON, sans doublons, bilan de contrôles réussis, Markdown ou explication longue. Format : `Nom de la pièce (pièce identifiant) : motif`. La parenthèse est omise si aucun identifiant n'est disponible.

| Motif prescrit | Usage dans le prompt |
|---|---|
| `ILLISIBLE/FLOU` | Document flou ou tronqué applicable au contrôle |
| `absent` | Pièce obligatoire réellement absente de tout le dossier |
| `manque la signature du titulaire` | Mandat non signé |
| Phrase de discordance mandat/identité | Identité certainement différente |
| `Autre : Le document n’est plus en cours de validité. Sa date d’expiration est antérieure à la date du jour.` | Identité expirée selon les contrôles applicables |
| `Autre : ...` | Autre absence de champ, incertitude ou anomalie bloquante, expliquée brièvement |

Les détails de preuve restent dans `checks[].explanation`. `manualReviewReasons` ne doit pas reclasser en incertitude un refus déjà certain. Les identités figurant dans les résumés conformes sont donc des données personnelles ; `display_safe()` ne les anonymise pas.

Limite de contrôle : Python impose uniquement une chaîne non vide. Il ne contrôle pas les deux lectures séparées, le nombre de phrases, les motifs exacts, les doublons ou le bon placement de l'anomalie. Un exemple conforme inclus dans le prompt est plus succinct que certaines consignes détaillées : c'est une ambiguïté rédactionnelle possible, pas une garantie d'échec du modèle.

### 3.7 Historique de commande et livraison réelle

**Constaté :** `review.summary` est la sortie destinée à être affichée. `WorkerJob.status_life` est une liste de transitions techniques de job. Ce n'est pas l'historique métier d'une commande.

**Absent du dépôt actif :** interface front, composant d'historique de commande, endpoint d'écriture de commentaire de commande, consommateur de webhook, mise à jour d'un modèle de commande ou publication d'un certificat. Le prompt prépare un texte ; il ne l’insère nulle part. `build_webhook_payload()` conserve exactement `data.review.summary`, y compris pour `COMPLIANT`, sans filtrer les dossiers conformes. Les résumés individuels restent sous `data.attachments[id].summary`.

**État actuel du worker :** le résultat existe en mémoire pendant l'exécution, puis n'est ni enregistré ni transmis. Réactiver le cycle normal nécessiterait une action de développement distincte ; cet audit ne le fait pas. Même avec un webhook réactivé, la consommation côté front resterait non vérifiable dans ce dépôt.

### 3.8 Ancienne incohérence entre verdict et résultat CSA et état actuel

**Ancien problème résolu :** le calcul générique `verdict=error/warning` a été retiré de `app/services/demand_review_service.py`. `tests/test_phase3_review.py::test_csa_runs_generic_review_without_hosting_response_fields` vérifie les routes `10`, `"10"` et `CSA`, la revue favorable avec avertissement individuel et l’absence de `verdict` (test exécuté dans le lot ciblé).

La décision CSA peut rester `COMPLIANT` alors qu’une pièce garde `NON_COMPLIANT` pour un critère individuel non applicable au CSA : les deux niveaux répondent à des questions différentes. Les résumés des pièces ne sont pas réécrits à partir du verdict global. Il reste à confirmer dans le consommateur dev8/production que la commande utilise `data.review.status`, traite séparément `status/code` techniques et affiche `data.review.summary`, même en cas conforme. Le garde-fou sur les erreurs techniques reste applicable (§2.11).

## 4. Structures de données et exemples JSON

### 4.1 Tables SQLAlchemy

| Modèle / table | Champs et relations importants | Utilisation |
|---|---|---|
| `Website` / `website` | `id`, `name`, `config` JSON | Configuration site, profils et bucket |
| `Demand` / `demand` | `id`, `website_id`, `status`, relations site/fichiers | Accès historique ; le worker courant se fonde sur le payload du job |
| `File` / `file` | `id`, `demand_id`, `website_id`, `s3_key` mappé sur `ref`, `extension` mappée sur `extention`, `filename` | Route `/v1/files` |
| `WorkerJob` / `ai_ocr_worker_job` | `id`, demande/site, URL, payload, type, statut, `status_life`, résultat/erreur, dates | File de travail persistée en SQL |

`WorkerJob` utilise JSON pour `payload`, `result`, `status_life`. Le champ de statut est numérique ; les libellés publics sont obtenus via `STATUS_LABELS`. Les identifiants demande/site du job ne sont pas déclarés comme clés étrangères dans ce modèle. Aucune migration n'est incluse et l'application active ne crée pas ces tables au démarrage.

### 4.2 Payload d'entrée

Sources : `app/schemas/demand.py:31`, `app/api/demand_routes.py:21`.

| Champ | Obligation / défaut |
|---|---|
| `demand` | Obligatoire dans la requête |
| `demand.id`, `demand.website` | Entiers obligatoires |
| `demand.type` ou `demandType` | Facultatif, entier/chaîne/null ; absent => pas de route sauf `typeLabel` reconnu |
| `demand.hosting` | Booléen/null facultatif |
| `demand.attachments` | Dictionnaire, défaut `{}` |
| Clé de pièce | Chaîne identifiant la pièce dans ce payload |
| `filename` | Obligatoire ; libellé métier utilisé pour estimer le type attendu |
| `required` | Booléen, défaut `true` ; transmis à la revue, sans filtre de traitement local |
| `role` | Facultatif : `HOLDER`, `HOST`, `GUEST`, `UNKNOWN`, null |
| `refs` | Liste, défaut vide |
| `refs[].ref`, `refs[].extention` | Chaînes obligatoires ; orthographe `extention` volontaire |
| `webhookUrl` | Chaîne/null facultative, pas un type Pydantic URL |
| Autres champs de `demand` | Conservés par `extra="allow"`, puis transmis à la phase 3 |

Exemple de forme, volontairement incomplet pour un CSA :

```json
{
  "demand": {
    "id": 900001,
    "website": 900002,
    "type": 10,
    "hosting": false,
    "attachments": {
      "piece-mandat-demo": {
        "filename": "CERFA mandat",
        "required": true,
        "role": "HOLDER",
        "refs": [{"ref": "exemples-fictifs/mandat.pdf", "extention": "pdf"}]
      }
    }
  },
  "webhookUrl": null
}
```

Réponse API de création, HTTP 202 :

```json
{"status":"success","code":202,"data":{"jobId":900003,"status":"pending"}}
```

### 4.3 Classification et routage

Sortie modèle validée, sans champ de confiance de classification :

```json
{"documentType":"CERFA_MANDATE","detectedDocument":"Mandat de procuration"}
```

Métadonnées calculées en Python :

```json
{
  "attachmentId": "piece-mandat-demo",
  "depositLabel": "CERFA mandat",
  "expectedType": "CERFA_MANDATE",
  "detectedType": "CERFA_MANDATE",
  "misplaced": false,
  "declaredRole": "HOLDER",
  "resolvedRole": "UNKNOWN",
  "roleStatus": "TO_VERIFY"
}
```

### 4.4 Extraction générique

`DocumentAnalysis` impose `documentType`, `status`, `summary`, `confidence`, `data`, `checks`, `warnings`. `summary` est une chaîne non blanche de 1 à 500 caractères décrivant les constats de la pièce, même conforme ; FFVE et CEPC ont aussi leur résumé propre. `checks[].pages` est facultatif avec défaut vide ; les autres champs d'un contrôle sont requis. Exemple de mandat partiel, non présenté comme conforme :

```json
{
  "documentType": "CERFA_MANDATE",
  "status": "MANUAL_REVIEW_REQUIRED",
  "summary": "La zone de signature du mandat ne permet pas de conclure.",
  "confidence": 0.7,
  "data": {
    "cerfa_number": "13757",
    "mandant": {"firstname": "PRENOM_FICTIF", "lastname": "NOM_FICTIF"},
    "mandataire": {},
    "vehicle": {},
    "validation": {"signature_present": null}
  },
  "checks": [{
    "code": "holder_signature",
    "status": "MANUAL_REVIEW_REQUIRED",
    "reason": "La zone de signature ne permet pas de conclure.",
    "evidence": "Zone partiellement masquée.",
    "pages": [1]
  }],
  "warnings": ["Signature à vérifier."]
}
```

Le schéma accepte certains champs non renseignés ; cela ne constitue pas une règle de conformité. `exclude_unset=True` explique pourquoi un champ ayant une valeur par défaut dans le modèle peut ne pas apparaître dans le JSON retourné.

Principales familles `data` :

- `IdentityData` : identité, numéro, naissance, adresse, nationalité, dates, `categories`, `normalizedData`, `detectedSides`, `images`, `mrz`.
- `VehicleData` : `registration_number`, `vin`, `crossed_out`, `seller_signature_present`, `sale_date`, `sale_mention`, plus champs libres extraits.
- `AddressData` : `document_type`, `issuer`, noms, `address`, `issue_date`, `additional_data`.
- `MandateData` : `mandant`, `mandataire`, `vehicle`, `validation` obligatoires comme objets ; numéro facultatif.
- `TransferData` : `vehicle`, `seller`, `buyer` obligatoires ; listes de cotitulaires et signatures, date facultatives.
- `CerfaRegistrationData` : objets `vehicle`, `primary_holder`, `co_holder`, `validation` obligatoires ; le cotitulaire n'a pas les mêmes champs que le titulaire ; ancienne civilité ignorée sans déduction du sexe.
- `HostingData` : objets `host`, `guest` obligatoires, adresse, mot d'hébergement, signature et observations facultatifs.
- `InspectionData` : dates et identifiants facultatifs, `resultCode` parmi A/S/R/UNKNOWN.
- `FamilyData` : sections et pages, structures libres conservées.

### 4.5 Entrée de phase 3

Exemple volontairement en erreur, montrant les clés réellement construites :

```json
{
  "demandId": 900001,
  "demandType": 10,
  "evaluationDate": "2026-10-26",
  "requestContext": {"type":10,"hosting":false,"id":900001,"website":900002},
  "hostingContext": {"declared":false},
  "documents": [{
    "attachmentId":"piece-mandat-demo",
    "label":"CERFA mandat",
    "required":true,
    "role":"HOLDER",
    "analysis":null,
    "error":{"kind":"analysis_unavailable","stage":"phase3_input","cause":"Aucun résultat individuel disponible."}
  }]
}
```

### 4.6 Sortie de conformité

Champs obligatoires sans défaut : `demandId` (nullable), `status`, `checks`, `prerequisiteBlockers`, `manualReviewReasons`, `summary`. `phase` vaut 3 par défaut, `scenario` et `hostingExceptionApplied` sont facultatifs/null. Les champs supplémentaires sont interdits dans le contrat modèle. Les métadonnées d'exécution sont ajoutées ensuite par Python.

```json
{
  "phase": 3,
  "demandId": 900001,
  "scenario": "STANDARD",
  "status": "NON_COMPLIANT",
  "hostingExceptionApplied": null,
  "checks": [{
    "checkId": "holder_identity",
    "point": "Identité du mandant",
    "documents": ["Mandat", "Pièce d’identité"],
    "status": "NON_COMPLIANT",
    "explanation": "La pièce d’identité obligatoire est absente de tout le dossier."
  }],
  "prerequisiteBlockers": [{"attachmentId":null,"code":"MISSING_IDENTITY","fields":[]}],
  "manualReviewReasons": [],
  "summary": "Pièce d’identité : absent",
  "prompt": "administrative_situation_conformity",
  "bedrockExecuted": true,
  "error": null,
  "durationSeconds": 1.234
}
```

`MISSING_IDENTITY` est une valeur illustrative d'un **champ libre `code: str`**, pas une constante officielle de ce dépôt. `checkId` est aussi libre dans le schéma ; `holder_identity` est prescrit par le prompt CSA. Les libellés `documents` sont des chaînes, pas des références SQL contrôlées.

Exemple fictif de `summary` conforme : « Sur le mandat, le nom est NOM_FICTIF et les prénoms sont PRENOM_FICTIF ; sur la pièce d’identité, le nom est NOM_FICTIF et les prénoms sont PRENOM_FICTIF : les identités correspondent. La carte grise, le mandat et la pièce d’identité sont présents et les contrôles applicables sont conformes. » Ce texte illustre la rédaction attendue ; ce n'est pas une sortie obtenue en exécution.

### 4.7 Erreurs et anomalies

Erreur de pièce sans références :

```json
{"kind":"missing_document","stage":"input","cause":"Aucune référence de fichier fournie."}
```

Erreur structurelle illustrant la forme du diagnostic :

```json
{"stage":"response_structure","exceptionType":"ValidationError","cause":"data: model_type","kind":"invalid_response"}
```

Erreur phase 3 :

```json
{"stage":"bedrock_call","type":"ReadTimeoutError","cause":"BEDROCK_TIMEOUT"}
```

Anomalie assurance, à l'intérieur de `analysis.anomalies` :

```json
{"code":"REGISTRATION_PLATE_MISSING","jiraAnomaly":"invalide","message":"L’immatriculation est absente du document.","field":"vehicles","page":1,"evidence":"Rubrique lisible et vide."}
```

Ces anomalies ne sont pas interchangeables : erreur technique, contrôle individuel et décision globale ont des structures et significations distinctes.

### 4.8 Résultat final, webhook et affichage

Exemple minimal interne pour une démarche non configurée et sans pièce, retourné par `review()` :

```json
{
  "demandId": 900001,
  "attachments": {},
  "summary": {"COMPLIANT":0,"NON_COMPLIANT":0,"MANUAL_REVIEW_REQUIRED":0,"errors":0},
  "review": {
    "status":"MANUAL_REVIEW_REQUIRED",
    "issues":[],
    "reason":"PHASE_3_NOT_RUN",
    "summary":"La phase 3 pour « Duplicata de carte grise » n’est pas encore configurée."
  }
}
```

Pour un dossier analysé, chaque entrée `attachments` peut contenir `id`, `filename`, `expectedType`, `routing`, `sources`, `imageQuality`, `classification`, `prompt`, `analysis` ou `error`, et éventuellement `rawResponse`, `pageCount`, `processor`, `phase`. La présence dépend de l’étape atteinte. Les résumés individuels (`analysis.summary`), les compteurs internes (`summary`) et le commentaire global (`review.summary`) ont des rôles distincts.

`build_webhook_payload()` (`app/services/webhook_payload_service.py`) construit une **projection**, pas une copie intégrale du résultat interne. `data` contient seulement `demandId`, `attachments`, `review`. Chaque pièce expose `id`, `documentType`, `status`, `summary`, éventuellement `error` limité à `kind/cause`. Le type vient de `routing.detectedType`, sinon `analysis.documentType`, sinon de la classification. Le statut reste celui de l’analyse, avec ces exceptions :

| Situation de la pièce | Statut projeté | Résumé projeté |
|---|---|---|
| `missing_document`, même si un statut d’analyse existe | `NON_COMPLIANT` | `analysis.summary` si non vide, sinon `error.cause` |
| `unsupported_document`, `invalid_response`, `technical_error`, sans statut d’analyse | `MANUAL_REVIEW_REQUIRED` | Même priorité |
| Analyse avec un statut existant et une autre erreur | Statut de l’analyse conservé | Même priorité |
| FFVE analysée sans statut de conformité, ou entrée sans statut et sans erreur reconnue | `null` possible | Résumé de l’analyse, sinon cause, sinon `null` |

Le remplacement des `null` est donc ciblé sur les erreurs de pièce connues, pas universel. Les champs de données, le type d’une pièce absente et les champs optionnels restent nullable. La fonction ne modifie pas le résultat interne.

`data.review` ne conserve que `status`, `issues`, `summary`. Les issues gardent `code/attachmentIds`, complétées par les contrôles non conformes ou manuels et les prerequisite blockers ; elles peuvent contenir des doublons. Le rapprochement de pièces reconnaît un ID exact ou « pièce ID » dans `checks[].documents` ; un simple nom de document ne garantit pas d’ID. Les contrôles détaillés, raisons manuelles, scénario, métadonnées d’exécution, `rawResponse`, données extraites, `message` et compteurs internes ne figurent pas dans cette projection. Les diagnostics détaillés restent disponibles en mémoire/logs et dans l’affichage du worker ciblé ; `error.kind/cause` subsistent par pièce.

Exemple fictif de payload préparé pour un dossier non conforme dont une identité est absente :

```json
{
  "status":"success",
  "code":200,
  "data":{
    "demandId":900001,
    "attachments":{
      "piece-identite-demo":{
        "id":"piece-identite-demo",
        "documentType":null,
        "status":"NON_COMPLIANT",
        "summary":"Aucune référence de fichier fournie.",
        "error":{"kind":"missing_document","cause":"Aucune référence de fichier fournie."}
      }
    },
    "review":{
      "status":"NON_COMPLIANT",
      "issues":[{"code":"MISSING_IDENTITY","attachmentIds":["piece-identite-demo"]}],
      "summary":"Pièce d’identité (pièce piece-identite-demo) : absent"
    }
  }
}
```

`MISSING_IDENTITY` est un code fictif de champ libre. Cet exemple illustre une projection ; il ne constitue pas une revue CSA obtenue du modèle.

| Condition effectivement testée par `build_webhook_payload()` | Enveloppe technique | Interprétation |
|---|---|---|
| Pas de `review.error` et aucune erreur de pièce autre que `missing_document` | `success`, `code=200` | Traitement techniquement réussi ; le verdict peut être n’importe lequel des trois statuts métier |
| `review.error` non vide ou erreur de pièce autre que `missing_document` | `error`, `code=500` | Échec technique, même si un résumé métier existe |
| Revue non exécutée, avec `reason=PHASE_3_NOT_RUN` ou `CEPC_PHASE_3_NOT_CONFIGURED`, sans autre erreur | Peut rester `success`, `code=200` | Limite actuelle : la fonction ne vérifie ni `reason` ni `bedrockExecuted` ni la complétude métier de la revue |

Une exception globale interceptée par `_process_job()` produit une autre forme d’échec :

```json
{"status":"error","code":500,"data":{"demandId":900001,"error":"Description fictive de l’exception"}}
```

**Aucun HTTP n’est émis par les workers actuels.** `code=200` est une donnée JSON préparée, pas la preuve d’un vrai HTTP 200 reçu du destinataire. Le bloc désactivé `requests.post(...).raise_for_status()` contrôlerait la réponse HTTP du serveur externe, indépendamment de `data.review.status`. Le log `SUCCESS` du worker principal suit l’enveloppe technique ; il ne signifie pas « commande conforme ». Le worker ciblé affiche finalement « JSON WEBHOOK COMPLET » avec cette projection, sans l’envoyer.

L’API OCR immédiate retourne aussi `status/code/data`, mais son `data` contient le résultat d’un processeur. CNI/permis/CG ont des sorties plates ; JDD, CEPC et assurance peuvent avoir des sorties imbriquées. Ce contrat est distinct du webhook dossier.

## 5. Prompts et Amazon Bedrock

### 5.1 Catalogue des prompts actifs et non raccordés

Tous les chemins de cette table sont exacts. Le rôle décrit correspond aux instructions du fichier et à ses appelants, pas à une validation juridique externe de ses règles.

| Chemin | Rôle et règles essentielles | Raccordement constaté |
|---|---|---|
| `app/prompts/document_classification.txt` | Nature réelle, distinction OTHER/UNKNOWN, aucune décision de démarche ; contenus documentaires non assimilables à des instructions | Classification de toute pièce renseignée du worker |
| `app/prompts/carte_identite_system_prompt.txt` | Cartes d’identité françaises et étrangères, faces, identité, MRZ, lisibilité ; validité selon format, âge à délivrance et dates, expiration incluse | Worker, pas le processeur CNI immédiat |
| `app/prompts/passport_system_prompt.txt` | Passeport français, page identité et autres pages, MRZ, extraction, limites d'authenticité | Worker |
| `app/prompts/titre_sejour_system_prompt.txt` | Nature du titre, identité, numéros, dates, mentions et qualité ; pas de décision de droit au séjour ou au travail déduite | Worker |
| `app/prompts/permis_conduire_system_prompt.txt` | Permis français ancien/nouveau, identité, catégories, validité administrative propre au titre | Worker variante permis |
| `app/prompts/permis_conduire_ID_prompt.txt` | Permis utilisé comme preuve d'identité, parties/faces et identité | Worker selon rôle suggéré par le libellé |
| `app/prompts/certificat_permis_prompt.txt` | Identification et extraction CEPC, observations et constats visuels | Processeur CEPC explicite et worker dossier ; raccordement corrigé |
| `app/prompts/carte_grise_system_prompt.txt` | Rubriques véhicule et titulaire, formats immatriculation, mentions barrée/signée/vente, qualité ; contextualisation des mentions en phase 3 | Worker ; méthodes auxiliaires Bedrock CG |
| `app/prompts/prompt_assurance_vehicule.txt` | Extraction assurance ; quatre anomalies documentaires, sans comparaison interpièces ni date du jour | Worker et processeur assurance |
| `app/prompts/justificatif_domicile_system_prompt.txt` | Catégories acceptées, factures, fiscalité, quittance, assurance habitation, Kbis, dates et ancienneté selon catégorie | Worker et processeurs JDD `app`/`ocr` |
| `app/prompts/cerfa_immatriculation.txt` | Rubriques demande, véhicule, titulaire/cotitulaire, signature et complétude | Worker |
| `app/prompts/cerfa_mandat.txt` | Mandant/mandataire distincts, véhicule, date, signature et case de circulation, absence certaine vs incertitude | Worker |
| `app/prompts/cerfa_cession.txt` | Extraction courte vendeur/acheteur, cotitulaires, signatures, date ; pas de comparaison de démarche | **Prompt réellement sélectionné** pour CERFA_TRANSFER |
| `app/prompts/certificat_cession_prompt.txt` | Analyse plus développée du certificat de cession | Fichier présent après merge, aucun appel dans le registre actif |
| `app/prompts/controle_technique_system_prompt.txt` | Lecture du PV, résultats A/S/R, défaillances et dates ; A/S/R seuls ne décident pas la phase 2 | Worker ; processeur autonome distinct |
| `app/prompts/attestation_hebergement_system_prompt.txt` | Hébergeur/hébergé, adresse, mot d'hébergement, date et signature, qualité | Worker |
| `app/prompts/livret_famille_system_prompt.txt` | Pages, sections, parents/enfants/mariage, complétude et provenance | Worker |
| `app/prompts/ffve_prompt.txt` | Identification FFVE et transcription de toutes les pages, pas de conformité globale | Worker |
| `app/prompts/kbis_prompt.txt` | Extraction dédiée société, adresses, représentants et observations | **Pas de catégorie KBIS ni processeur dédié raccordé** ; Kbis abordé par le JDD |
| `app/prompts/adress_change_conformity.txt` | CA standard/hébergement/personne morale ; véhicule, identité, nouvelle adresse, incertitudes et exceptions | Route CA active |
| `app/prompts/administrative_situation_conformity.txt` | CSA, trois pièces, identité mandat/identité, exceptions CG, résumé front | Route CSA active |
| `app/prompts/changement_titulaire_conformity.txt` | CT standard, ancien/nouveau titulaire, véhicule, cession, assurance, domicile, permis/alternatives, signatures | Route CT active |
| `app/prompts/VEHICLE_COLLECTION_CONFORMITY.TXT` | VC, socle CA, FFVE/CG, contrôle technique et dates, hébergement | Route VC active |
| `app/prompts/check_conformite_system_prompt.txt` | Ancienne conformité CA mêlant contrôles unitaires et cohérence | Non sélectionné par le moteur de phase 3 actuel |
| `manon/app/prompts/carte_grise_system_prompt.yxy` | Analyse carte grise du prototype | Seulement le prototype |

Le prompt générique `piece_identite_system_prompt` est cité comme constante dans `identity_document_service.py`, mais aucun fichier correspondant n'est fourni dans `app/prompts`. Dans `category_for_label`, cette constante sert de sentinelle pour retourner un type attendu inconnu ; le parcours actif classe alors réellement la pièce. Les anciennes fonctions de routage ne doivent pas être utilisées comme preuve d'un prompt générique exécutable.

### 5.2 Chargement et versionnement

`load_prompt(name)` cherche successivement `.txt`, `.TXT`, `.md`, `.yxy` sous `app/prompts`. Cette recherche permet de charger le fichier VC en majuscules. Il n'existe pas de cache de prompt, de hash stocké dans les résultats ou de numéro de version métier par prompt. `DIAGNOSTICS_VERSION` identifie un niveau de diagnostic du service, pas une version de toutes les règles métier.

Le nom du prompt est enregistré sur les résultats des pièces et de la phase 3 ; son contenu exact et le modèle effectivement utilisé ne sont pas enregistrés comme provenance dans le résultat principal. Les notes et liens de sources intégrés dans certains prompts peuvent être envoyés au modèle : l'extraction de la section `## Prompt` ne s'applique qu'en phase 3 et seulement avec le marqueur exact prévu.

### 5.3 Requêtes et modèles

`BedrockService` crée un client `bedrock-runtime` via une session boto3 avec profil optionnel. Le modèle est fourni par l'argument `model_id` ou par `BEDROCK_MODEL_ID`. **L'identifiant réel du modèle en exploitation n'est pas vérifiable dans cet audit et n'est pas divulgué.** Le code actif n'impose pas une famille ou une version unique de modèle.

Pour les appels structurés : `system=[{"text":prompt}]`, un message utilisateur, `toolConfig` décrivant l'outil `document_analysis`, JSON Schema issu de Pydantic, et `toolChoice={"auto":{}}`. Malgré les instructions textuelles demandant l'outil, le choix technique est `auto`, pas un forçage exclusif du tool. L'absence de `toolUse` est traitée comme une réponse invalide.

| Parcours | Limite de sortie explicitement demandée | Format |
|---|---:|---|
| Classification dossier | 500 tokens | Outil structuré |
| Analyse documentaire dossier / CEPC / assurance | 8000 tokens | Outil structuré |
| Revue phase 3 | 12000 tokens | Outil structuré, entrée JSON texte |
| Méthode auxiliaire `_analyse_preprocessed` | 3000 tokens | Outil structuré, deux images et qualité |
| JDD immédiat via `_converse_for_json` | 8000 tokens | Texte JSON |
| Extraction `_FIELDS` immédiate | Pas de limite explicitement définie ici | Texte JSON, clés filtrées |

Aucune température n'est fixée par ces appels du service `app`. Le prototype `manon` a un autre client `invoke_model`, un payload Anthropic et une température explicitement fixée pour sa classification ; cela ne décrit pas les appels de production `app`.

### 5.4 Images et PDF

`_blocks_for_files()` utilise la signature `%PDF` ou l'extension déclarée pour identifier un PDF. Il transmet ses octets natifs sous `document`, avec un nom neutre par index de fichier. Les PDF ne sont ni convertis en images ni prétraités par OpenCV sur ce parcours ; `imageQuality` indique `preprocessingSkipped=true`.

Pour une image : chargement Pillow, orientation EXIF, RGB, perspective, redressement limité, mesure de qualité, rehaussement du contraste et contours. Deux images JPEG sont incluses, accompagnées de textes distinguant original et version optimisée de la **même page**. Cette duplication d'image n'est pas un deuxième appel modèle.

`ImagePreprocessor` : échelle cible 2, dimension maximale de la version traitée 4096, seuils de flou/luminosité/contraste configurables dans le constructeur. Détection de perspective par grands quadrilatères, deskew limité aux faibles angles, CLAHE puis accentuation. Ces paramètres ne sont pas exposés comme variables d'environnement dans la configuration actuelle.

`to_bounded_jpeg_bytes()` réduit qualité puis dimensions jusqu'à un maximum interne de **3 800 000 octets**. Cette limite est une politique du code. Les commentaires mentionnant des quotas AWS ne valent pas vérification des quotas actuels du service. Les PDF et le volume global d'une requête ne disposent pas d'une borne équivalente. L'original transmis est corrigé EXIF, converti RGB et recompressé : ce n'est pas une copie binaire intacte du fichier S3, même si la preuve source n'est pas écrasée.

Les parcours immédiats CNI/permis/CG utilisent les bytes bruts ou des `s3Location`. Pour ces derniers, `s3_profile` est transmis au processeur mais n'est pas utilisé pour télécharger lui-même le fichier ; l'accès dépend du client/modèle Bedrock et des droits sur S3. Ce fonctionnement diffère du téléchargement explicite du worker, du CEPC et de l'assurance.

### 5.5 Nombre d'appels et reprises

Pour N pièces renseignées, reconnues et analysables du parcours standard : **2N appels logiques** (classification + analyse), plus **1** si la phase 3 est activée et non empêchée par un garde-fou. Exemple synthétique de trois pièces CSA : normalement sept appels logiques. Les pièces absentes n'appellent pas le modèle, les types inconnus seulement la classification ; une erreur peut interrompre une étape et réduire le nombre d'appels.

Les fichiers d'une même pièce sont téléchargés une fois et les blocs préparés réutilisés entre les deux appels. Il n'y a pas de déduplication globale des références entre pièces. La phase 3 ne télécharge et ne réanalyse pas les images.

Retries applicatifs dans `BedrockService.converse()` :

- `BEDROCK_CONVERSE_MAX_ATTEMPTS` : défaut 3, minimum 1 ;
- `BEDROCK_RETRY_BASE_DELAY` : défaut 1 seconde ; attente exponentielle et jitter ;
- retries sur `ReadTimeoutError` et certains codes AWS (`InternalServerException`, `ModelErrorException`, `ModelNotReadyException`, `ServiceUnavailableException`, `ThrottlingException`) ;
- `BEDROCK_READ_TIMEOUT` : défaut 300 secondes, minimum 1 ;
- attente bloquante avec `time.sleep()` ;
- configuration de retries propre au SDK non fixée ici : des retries botocore peuvent se cumuler aux tentatives applicatives.

Pas de retry spécifique pour JSON mal formé, schéma incorrect, résultat métier incertain ou plafond de tokens atteint. Pas de délai maximum global du dossier. Le timeout webhook prévu était 10 secondes, mais l'appel est commenté. Les timeouts de connexion et retries S3 ne sont pas configurés spécifiquement par `S3Service`.

## 6. Worker, statuts et performances

### 6.1 Cycle prévu par le repository et cycle exécuté

| Étape | Infrastructure de code disponible | Worker actuel |
|---|---|---|
| Création PENDING | `WorkerJobRepository.create`, commit actif | Exécutée par l'API, pas par le worker |
| Réservation PROCESSING | `claim_pending`, SELECT FOR UPDATE, mutation et commit | Appel commenté ; remplacé par SELECT simple |
| Analyse | `_process_job` puis `review` | Active, appels externes réels si lancé |
| Enregistrement DONE | `mark_done` + commit du worker | Commenté |
| Enregistrement FAILED | rollback, `mark_failed`, commit | Commenté |
| Notification | `requests.post`, `raise_for_status` | Bloc entier commenté |
| Échec webhook persisté | `mark_webhook_failed`, commit | Déjà commenté dans le bloc historique |

Les états définis sont `PENDING=1`, `PROCESSING=2`, `DONE=3`, `FAILED=4`, `DONE_WEBHOOK_FAILED=5`, `FAILED_WEBHOOK_FAILED=6`. `transition()` ajoute une entrée `{date,new_status}` dans `status_life`, met à jour `status` et `updated_at`, sans vérifier la légalité de la transition. Les dates de job utilisent `datetime.now()` local sans fuseau ; les logs utilisent un horodatage UTC et les règles documentaires une date Paris. Ces trois conventions coexistent.

Le mécanisme historique de réservation verrouille les lignes jusqu'au commit mais ne comporte ni `skip_locked`, ni expiration/reprise de réservation, ni compteur de tentatives. Il évite certaines prises concurrentes lorsqu'il est utilisé, mais n'est **pas utilisé aujourd'hui**. Les commits de `mark_done`/`mark_failed` dans le repository sont eux-mêmes commentés ; leurs méthodes mutent seulement l'objet et comptaient sur le commit du worker.

### 6.2 Concurrence réelle

Dans un processus worker : un job à la fois, puis une pièce à la fois, puis ses fichiers un à un. Augmenter `DEMAND_WORKER_BATCH_SIZE` augmente la longueur du lot, pas le parallélisme. Les accès SQL sont `async`, mais `review()`, boto3, les traitements image et les pauses retry sont synchrones ; ils bloquent la coroutine du worker pendant leur exécution.

Les endpoints OCR immédiats emploient `run_in_threadpool` pour leur traitement synchrone. Cela évite de bloquer directement la boucle ASGI pendant l'OCR, mais ne constitue pas une gestion explicite des quotas AWS, une limite métier de concurrence ou une file de jobs persistante pour ces requêtes.

### 6.3 Différences d'affichage des deux workers

Le worker principal produit des logs JSON, avec contexte job/demande/site, étapes, compteurs des pièces, `review.status` et résultat technique de la projection webhook. Il n'imprime pas systématiquement tout le JSON d'extraction ou le résumé de conformité.

Le worker ciblé utilise un logging texte et des `print(..., flush=True)` pour chaque document, contrôles, données, erreurs, puis contrôles et résumé de phase 3. Après « FIN DU TRAITEMENT », il affiche aussi la projection JSON du webhook, indentée, sans `display_safe()` sur ce dernier bloc ; elle peut contenir des données personnelles dans les résumés. Il affiche les raisons de non-exécution de la phase 3 lorsque son `reason` vaut `PHASE_3_NOT_RUN` ou `CEPC_PHASE_3_NOT_CONFIGURED`. `--phase3-debug` élève la verbosité. Le paramètre `debug` passé au service de phase 3 ne change pas le corps de la requête ou la logique métier ; ses diagnostics utilisent `logger.debug` et dépendent du niveau de logs effectivement configuré.

Les erreurs attrapées par les workers ne déclenchent pas systématiquement un code de sortie non nul. Le worker ciblé journalise puis retourne en cas d'échec. Le worker principal peut terminer normalement après un job dont le résultat est un avertissement ou une erreur métier. Un ordonnanceur ne peut donc pas se fier uniquement au code de sortie pour connaître la conformité du dossier.

### 6.4 Stockage et réutilisation

- Les bytes et blocs sont réutilisés dans une seule analyse de pièce, entre classification et extraction.
- Le dictionnaire des résultats est utilisé pour la revue, sans second OCR d'image.
- Aucun cache durable d'OCR, de classification, de prompt ou de revue.
- Aucun hash de fichier ni ETag utilisé pour décider qu'une analyse peut être réutilisée.
- Aucun test de présence d'un ancien `job.result` avant d'analyser.
- Les colonnes permettant de conserver le résultat existent mais le worker courant ne les remplit pas.
- Les longs textes FFVE et éventuelles `rawResponse` peuvent augmenter fortement le payload de phase 3.

### 6.5 Explications des durées importantes

**Constaté dans le code :** appels séquentiels, deux appels multimodaux par pièce, images doublées, prompts spécialisés volumineux, limites de sortie jusqu'à 8000/12000 tokens, retries longs, téléchargements complets, traitement OpenCV, absence de cache. Ces facteurs suffisent à expliquer que le traitement ne soit pas instantané.

**Hypothèses à mesurer :** latence du modèle choisi, throttling du compte, nombre de pages et résolution des fichiers, coût des longs prompts, latence S3, CPU de l'hôte, taille des réponses FFVE, réexécutions du même PENDING. Aucun profilage réel n'a été effectué ; aucun gain chiffré d'une optimisation n'est affirmé.

Pour quantifier, il manque notamment une durée par téléchargement, préparation, classification et extraction, le nombre effectif de tentatives, les tokens d'entrée/sortie, une corrélation de modèle et de version de prompt, et une mesure de durée totale du dossier. Le code ne collecte pas explicitement `usage` de Bedrock dans ses résultats.

## 7. Tests, configuration et déploiement

### 7.1 Tests automatisés

Le dépôt contient **26 modules `test_*.py`**. Les tests utilisent principalement `unittest`, `Mock`, `patch`, des images/PDF synthétiques ; la sélection des jobs utilise SQLite en mémoire. Les imports sont configurés avec des paramètres fictifs (§7.2). Ce n’est pas une campagne MySQL/AWS/front de bout en bout.

| Famille | Fichiers principaux | Couverture / résultat local |
|---|---|---|
| Documents et routage | `test_document_analysis`, `test_phase3_prompt_selector`, `test_file_preparation` | Lot ciblé réussi : classement, contrats, sélection, fichiers |
| Revue métier | `test_phase3_review`, `test_change_owner_phase3` | Lot ciblé réussi : CSA simulé, absence de verdict, fallback, contrat courant |
| CEPC | `test_driving_test_certificate`, `test_cepc_compliance` | Lot ciblé réussi : routage spécialisé et règles locales |
| Workers | `test_worker_diagnostics`, `test_worker_selection` | Lot ciblé réussi : profils, sélection ID/PENDING/DEMAND, arrêt avant SQL pour ID invalide |
| Mandat | `test_mandate` | Lot ciblé réussi : contrat/document |
| Webhook | `test_webhook_payload.py` | **Non importable** : marqueurs de conflit `<<<<<<<`, `=======`, `>>>>>>>` aux lignes 63–159 ; ne pas présenter ses tests comme réussis |
| Autres contrats, prompts et images | Autres modules de `tests/` | Suite complète encore en échec ; causes détaillées ci-dessous |

Exécutions effectivement réalisées le 6 novembre 2026 avec `.venv/bin/python`, `PYTHONDONTWRITEBYTECODE=1`, `PYTHONPATH=.:src:tests`, `API_KEY` et modèle fictifs, métadonnées EC2 désactivées :

- Première découverte avec URL SQLite asynchrone fictive : **140 tests comptabilisés, 6 échecs, 17 erreurs**, code de sortie 1. Plusieurs imports échouent car `aiosqlite` n’est pas installé. Aucune dépendance n’a été ajoutée.
- Nouvelle découverte avec URL MySQL/asyncmy fictive pointant vers `127.0.0.1:1`, sans ouverture de connexion distante : **172 tests comptabilisés, 6 échecs, 12 erreurs**, code de sortie 1. Le compteur unittest inclut les échecs d’import et les erreurs peuvent inclure des sous-tests ; ce n’est pas 172 tests métier tous exécutés avec succès.
- Lot ciblé de dix modules (§7.2) : **74 tests, tous réussis**, code de sortie 0. Cela confirme des comportements sous doubles, sans mesurer la qualité de Bedrock réel.

Les 12 erreurs de la seconde découverte sont : neuf erreurs/sous-tests d’anciennes API PDF/images (`analyse_document`, `validate_image_count`, `preprocess_document`, paramètres `pdf_dpi`/`max_pdf_pages` absents), deux modules non importables (`test_cerfa_registration` attend `_print_document_result`, `test_phase3_address_change` attend `_print_phase3`), et le conflit syntaxique du module webhook.

Les six échecs concernent trois attentes textuelles de `test_document_validation` (JDD, CERFA, carte grise), une attente JDD appliquée à tort à tous les prompts dont CSA dans `test_misplaced_documents`, et deux attentes obsolètes de `test_vehicle_insurance` sur la phase 3 CT. L’ancienne incompatibilité `hostingExceptionApplied` du test CSA et l’import `_print_documents` du test CEPC sont corrigés. Les anciens rapports, dont `docs/refactoring-statuts-conformite.md`, restent historiques : leurs nombres ne décrivent pas cette exécution.

Le fichier webhook en conflit contient aussi des attentes incompatibles avec le code courant (succès malgré des erreurs techniques individuelles, rejet systématique d’une revue non exécutée). Le code réellement exécuté fait foi (§4.8). Une vérification ponctuelle indépendante de cette suite est décrite dans l’annexe E ; aucun test du dépôt n’a été modifié.

### 7.2 Commandes disponibles et exécutions de cet audit

Installation et API (non exécutées) :

```bash
uv sync --frozen
uv run --env-file .env uvicorn app.main:app --host 127.0.0.1 --port 8100 --reload
```

Les commandes suivantes **lisent la base et S3 et effectuent de vrais appels Bedrock** dans un environnement configuré ; l'absence de commits du worker ne rend pas les appels cloud fictifs :

```bash
uv run --env-file .env python -m app.worker
uv run --env-file .env python -m app.worker --phase3-debug
uv run --env-file .env python -m app.worker_test --job-id <ID_DE_JOB_PENDING>
uv run --env-file .env python -m app.worker_test --job-id <ID_DE_JOB_PENDING> --phase3-debug
```

Docker API et logs :

```bash
bash docker/docker-up.sh
docker logs -f --tail 100 "ai-ocr-$(id -un)"
docker exec -it "ai-ocr-$(id -un)" python -m app.worker
```

Docker worker ciblé :

```bash
bash docker_test/docker-up.sh
```

La modification locale de `JOB_ID` sélectionne 534 par défaut ; c’est un identifiant de **job**, pas de demande, et seuls les jobs PENDING/DEMAND sont retenus. Pour une démonstration maîtrisée, fournir explicitement un ID de job de test. Aucun des vrais jobs n’a été exécuté pendant cet audit. Les fichiers de `app/demo/` sont des traces, sans runner autonome ni assertions reproductibles.

Le script de test ne transmet pas ses arguments au Python final : son entrypoint lance le module sans `--job-id`. Il dépend donc de la constante du fichier sauf invocation explicite différente dans le conteneur. Le fichier `docker_test/diagnose-output.sh` collecte des logs et métadonnées après l'arrêt du conteneur ; ses marqueurs sont liés à d'anciens diagnostics et ne constituent pas un protocole universel de test.

Commandes locales effectivement exécutées pour la seconde découverte et le lot ciblé (variables fictives ; aucune dépendance réseau requise par ces doubles) :

```bash
export PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=.:src:tests
export DATABASE_URL='mysql+asyncmy://audit:audit@127.0.0.1:1/audit'
export API_KEY='audit-fictif' BEDROCK_MODEL_ID='modele-fictif'
export AWS_EC2_METADATA_DISABLED=true
.venv/bin/python -m unittest discover -s tests -p 'test_*.py'
.venv/bin/python -m unittest test_document_analysis test_phase3_prompt_selector test_phase3_review test_change_owner_phase3 test_cepc_compliance test_driving_test_certificate test_worker_diagnostics test_worker_selection test_file_preparation test_mandate
```

La première découverte utilisait la même configuration, avec `DATABASE_URL=sqlite+aiosqlite:///:memory:` ; elle a révélé l’absence d’`aiosqlite`. Les imports instancient Settings et le moteur SQLAlchemy ; ces commandes ne doivent pas être confondues avec une analyse purement textuelle. Résultats et limites en §7.1.

### 7.3 Variables et configuration : noms uniquement

| Nom | Lecture / rôle |
|---|---|
| `DATABASE_URL` | Obligatoire dans Settings ; connexion MySQL ; conversion `mysql://` vers `mysql+asyncmy://` |
| `API_KEY` | Obligatoire ; Bearer global de l'API |
| `BEDROCK_MODEL_ID` | Obligatoire dans Settings ; aussi lu directement par le service Bedrock |
| `DEMAND_WORKER_BATCH_SIZE` | Taille du lot, valeur par défaut dans Settings |
| `BEDROCK_READ_TIMEOUT` | Timeout de lecture du client Bedrock |
| `BEDROCK_CONVERSE_MAX_ATTEMPTS` | Nombre de tentatives applicatives |
| `BEDROCK_RETRY_BASE_DELAY` | Base de temporisation |
| `APP_ENV` | Sélection de l'override Compose et du rechargement Uvicorn |
| `PORT` | Port hôte interpolé par Compose |
| `USER`, `HOST_UID`, `HOST_GID` | Exportés par les scripts Docker ; nommage et utilisateur de développement |
| `COMPOSE_PROJECT_NAME` | Projet Docker calculé par le script |
| `HOME` | Redéfini dans le conteneur de développement pour la résolution du répertoire AWS |
| `APPLICATION_NAME` | Sélection de la destination dans le hook CodeDeploy |
| `AWS_S3_PROFILE`, `AWS_S3_ATTACHMENT_BUCKET`, `AWS_PROFILE` | **Clés du JSON `Website.config`**, pas des champs obligatoires Settings ; profil S3, bucket et profil Bedrock |

Le SDK AWS utilise sa chaîne de configuration et de credentials standard ; le code ne fournit pas de clé d'accès en argument. Des noms comme `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, `AWS_SESSION_TOKEN`, `AWS_DEFAULT_REGION`, `AWS_PROFILE` peuvent intervenir via cette chaîne, mais leur présence et leurs valeurs dans l'infrastructure ne sont pas vérifiées. Aucun secret ni identifiant réel de compte n'est reproduit.

`Settings` lit `.env` via pydantic-settings et ignore ses clés inconnues. À l'inverse, le service Bedrock lit directement certaines variables via `os.getenv`. Charger un `.env` dans Settings ne l'exporte pas automatiquement dans `os.environ` : Docker `env_file` et `uv run --env-file` assurent normalement cette propagation. Un lancement manuel avec un simple Python peut donc différer.

### 7.4 Docker principal : développement et production

`docker/Dockerfile` : base Python 3.12 slim, copie d'uv 0.11.21, installation `uv sync --frozen --no-dev`, copie de `src` et `app`, entrypoint API. Le PATH cible `/app/.venv/bin`, PYTHONPATH `/app/src` ; le répertoire de travail `/app` rend aussi `app` importable.

Le Compose principal expose le port interne 8100 uniquement sur la boucle locale de l'hôte, avec un port externe configuré. Un accès distant suppose un proxy/tunnel ou une autre configuration absente de ces fichiers. Le Compose ne fournit ni base MySQL ni émulation S3 ni service worker normal séparé.

Le script `docker-up.sh` lit `.env`, ajoute éventuellement `.env.<utilisateur>` pour l'interpolation Compose, détermine `APP_ENV` directement dans le `.env` de base, puis fait `up -d --build`. Il ne vérifie pas que l'API reste vivante après `Started` et ne contient pas de healthcheck de readiness.

En mode dev : utilisateur UID/GID hôte, montages des sources `app` et `src`, répertoire AWS en lecture seule, logging `json-file`, rechargement Uvicorn. Les sources montées priment sur celles copiées dans l'image : reconstruire une image ne corrige pas un fichier hôte resté ancien.

En configuration de base : logs `awslogs` vers CloudWatch et montage AWS sous le compte du conteneur. La création effective des groupes CloudWatch, les autorisations Docker/AWS, le proxy et les certificats TLS sont non vérifiables dans ce dépôt.

**Écart subtil d'override :** `.env.<utilisateur>` est passé à la CLI Compose pour l'interpolation, tandis que `env_file` du service reste `../.env`. Une variable n'est donc pas nécessairement surchargée dans le processus Python simplement parce qu'elle est présente dans le fichier utilisateur. `APP_ENV` sélectionnant l'override est lu avant cela dans le fichier de base. `PORT`, interpolé explicitement, suit un autre chemin.

### 7.5 Docker de test

Le Compose test lance un service `worker-test` sans API exposée ; `docker-up.sh` utilise `up --build` au premier plan. L'override dev conserve le montage des sources et les logs locaux.

Son Dockerfile utilise `uv sync --no-dev` sans `--frozen`, puis réinstalle **NumPy 1.26.4 et OpenCV headless 4.10.0.84**, avec assertions de version et d'import. Le commentaire indique une compatibilité CPU ancien. Cela contredit la borne `numpy>=2.0.0` du projet et produit volontairement un environnement différent du principal. `requirements-test.txt` est présent mais n'est pas le fichier utilisé par ce Dockerfile pour installer les dépendances. L'absence de plantage dans l'image de test ne garantit pas la compatibilité CPU de l'image principale.

### 7.6 Déploiement CodeDeploy

`appspec.yml` copie le contenu dans un répertoire temporaire de déploiement, définit des permissions et lance `script/codedeploy.sh` après installation. Le script crée une release horodatée, récupère un fichier d'environnement partagé par rsync/SSH, crée les liens vers `.env` et la release courante, lance Docker, puis supprime les autres répertoires de release.

Constats : absence de `set -e` et de contrôle explicite de santé, `exit 0` final, suppression des anciennes releases sans validation fonctionnelle préalable, absence d'orchestration du worker dans ce hook. Ces points rendent un rollback ou la détection d'un échec moins fiables. Aucune modification de ces scripts n'a été effectuée. Les adresses, comptes et chemins d'environnement distants ne sont pas reproduits.

### 7.7 Front et historique

Le dépôt contient une API, pas le code de son client métier. Les correspondances d'énumération avec PHP sont documentées et codées, mais le contrat de formulaire complet reste extensible via `extra="allow"`. Le traitement des réponses, la gestion des motifs côté écran, l'historique de commande, les droits de consultation et le consommateur de webhook sont **non vérifiables**. La structure de données préparée côté OCR ne prouve pas l'intégration UI.

## 8. Cartographie des fonctions et classes principales

Cette table décrit les dépendances du code actif. « Prévu/commenté » signifie qu'il ne faut pas inclure l'appel dans le chemin exécuté aujourd'hui. Les méthodes de processeurs partagent souvent les noms `process` et `process_from_s3` ; leur classe donne le contexte.

| Fichier | Fonction / classe | Rôle | Appelée par | Appelle |
|---|---|---|---|---|
| `app/main.py:26` | `health` | Santé HTTP minimale | FastAPI | Aucun service externe |
| `app/api/auth.py:14` | `require_api_key` | Vérification Bearer | Dépendances routeurs | `compare_digest`, Settings |
| `app/api/demand_routes.py:31` | `check_demand` | Enregistrement d'un job | POST demands/check | Site repository, job `create` |
| `app/api/ocr_routes.py:38` | `_get_processor` | Registre OCR explicite | Upload/fichiers | Classes de processeurs |
| `app/api/ocr_routes.py:50` | `ocr_upload` | Lecture uploads, thread OCR | FastAPI | `_get_processor`, `run_in_threadpool`, `process`, `to_dict` |
| `app/api/ocr_routes.py:77` | `ocr_from_s3` | Résolution SQL et OCR immédiat | FastAPI | FileRepository, `process_from_s3` |
| `app/database.py:20` | `get_session` | Session SQL de requête | Dépendance FastAPI | AsyncSessionLocal |
| `app/repositories/worker_job_repository.py:17` | `create` | INSERT et transition PENDING | API | WorkerJob.transition, add/commit/refresh |
| même fichier | `claim_pending` | Réserver un lot sous verrou | Worker historique, appel commenté | SELECT FOR UPDATE, transition, commit |
| même fichier | `mark_done`, `mark_failed` | Muter résultat/erreur/statut | Worker, appels commentés | transition ; aucun commit actif dans ces méthodes |
| même fichier | `mark_webhook_failed` | Statut de notification échouée | Appel commenté | transition et commit |
| `app/models/worker_job.py:40` | `WorkerJob.transition` | Historique technique de statut | Job repository | datetime, affectations ORM |
| `app/repositories/website_repository.py:15` | `find_by_id` | Charger le site | API et workers | SELECT Website |
| `app/repositories/file_repository.py:15` | `find_by_s3_keys` | Résoudre les références | GET files | SELECT File |
| `app/repositories/demand_repository.py:11` | `find_by_id`, `find_pending` | Accès aux demandes | Pas dans le pipeline actif | SELECT Demand |
| **`app/worker.py:94`** | **`main`** | **Lot PENDING en lecture seule** | CLI worker | SELECT jobs puis `_process_job` |
| **`app/worker.py:28`** | **`_process_job`** | **Validation et orchestration dossier** | main | DemandPayload, site, S3Service, review |
| `app/worker_test.py:171` | `main` | Arguments ID/debug | CLI test | run_worker_test |
| `app/worker_test.py:66` | `run_worker_test` | Sélection et affichage | main test | `_get_pending_job_by_id`, `_process_job_test` |
| `app/worker_test.py:52` | `_get_pending_job_by_id` | SELECT ID/PENDING/DEMAND | run_worker_test | SQLAlchemy select |
| `app/worker_test.py:29` | `_process_job_test` | Analyse sans persistance | run_worker_test | review, S3Service, site |
| **`app/services/demand_review_service.py:13`** | **`review`** | **Enchaînement des phases et revue de dossier** | Deux workers | review_documents, select_phase3_route, review_phase3 |
| **`app/services/document_analysis_service.py:191`** | **`review_documents`** | **Toutes les pièces, classification puis extraction** | review | Helpers fichiers, Bedrock, Pydantic, résumé |
| même fichier :60 | `category_for_label` | Type attendu depuis libellé | review_documents | Normalisation et sélection identité |
| même fichier :162 | `_download_files` | Télécharger les références | review_documents | S3Service.download |
| même fichier :112 | `_blocks_for_files` | PDF natif / deux images | review_documents, CEPC, assurance | Pillow, ImagePreprocessor, encodeur JPEG |
| même fichier :136 | `_analyse` | Appel structuré et extraction tool | review_documents, processeurs | converse, tool config, extract_tool_input |
| même fichier :172 | `_error_details` | Diagnostic expurgé des entrées Pydantic | review_documents | Classification d'exception |
| **`app/services/phase3_prompt_selector.py:83`** | **`select_phase3_route`** | **Démarche vers prompt** | review, affichage test | Types, aliases, routes |
| même fichier :105 | `phase3_not_run_reason` | Explication d'absence de route | review, worker test | Libellés |
| **`app/services/phase3_review_service.py:30`** | **`build_input`** | **Contexte et résultats de toutes les pièces** | review_phase3 | model_dump, date Paris |
| **même fichier :51** | **`review_phase3`** | **Un appel global puis validation/fallback** | review | load_prompt, BedrockService, Phase3Review |
| `app/services/webhook_payload_service.py` | `build_webhook_payload` | Projection, statuts de pièces, issues et enveloppe technique | Deux workers actifs et worker historique | Copie des issues, rapprochement des IDs, détection des erreurs |
| même fichier :16 | `display_safe` | Masquer certains secrets/URL | Logs et affichages | Parcours récursif, regex |
| `app/services/bedrock_service.py:74` | `BedrockService` | Client multimodal | Analyse, processeurs, revue | boto3 session, image preprocessor |
| même classe | `converse` | Retries applicatifs | Tous appels actifs de cette classe | client.converse, time.sleep |
| même classe | `extract_tool_input` | Extraction/désencapsulation tool | `_analyse`, phase 3 | Inspection de blocs |
| même classe | `_tool_config` | JSON Schema pour l'outil | Analyse et phase 3 | model_json_schema |
| même classe | `extract`, `extract_from_s3` | OCR immédiat à champs plats | CNI/permis/CG | Prompt `_FIELDS`, Converse, JSON parser |
| même classe | `_converse_for_json` | OCR immédiat à JSON texte | JDD | Converse, parse JSON |
| même classe | `_analyse_preprocessed` | Ancienne analyse avec qualité détaillée | Méthodes auxiliaires CG/CT | load_prompt, Converse |
| `app/services/s3_service.py:8` | `S3Service.download` | GET objet et lecture complète | Worker, CEPC, assurance | boto3 S3 get_object |
| `app/services/prompt_loader.py:9` | `load_prompt` | Recherche multi-extension | Analyse, revue, processeurs | Lecture fichier |
| `app/services/image_preprocessor.py:101` | `preprocess_with_report` | Préparation et mesures | Préparation de blocs | Perspective, deskew, qualité, contraste |
| même classe | `to_bounded_jpeg_bytes` | Bornage de la taille JPEG | BedrockService | Compression et redimensionnement |
| `app/processors/driving_test_certificate.py:17` | `process_blocks` | Extraction puis contrôle CEPC | API et worker dossier | `_analyse`, schéma, evaluate_certificate |
| `app/services/driving_test_certificate_service.py:34` | `evaluate_certificate` | Décision CEPC locale | Processeur CEPC | add_calendar_months, règles |
| même fichier :23 | `paris_reference_date` | Date métier commune | Services d'analyse/revue | ZoneInfo Europe/Paris |
| `app/processors/vehicle_insurance.py:14` | `_process_files` | OCR assurance structuré | process/process_from_s3 | Préparation blocs, analyse, schéma |
| `app/processors/proof_of_address.py:22` | `_validate`, `_prompt` | Contrat JDD et date | Processeur JDD | Pydantic, load_prompt, date.today |
| `app/services/identity_document_service.py:46` | `prompt_for_driving_licence_role` | Variante du prompt permis | review_documents | Normalisation du libellé |
| `app/processors/technical_inspection.py:30` | `process_analysis` | Contrôle technique autonome | Pas raccordé au worker/API actifs | Schéma CT, comparaison véhicule, conformité |
| `app/services/technical_inspection_service.py:91` | `TechnicalInspectionComplianceService.evaluate` | Règles CT déterministes | Processeur autonome, tests | Dates calendaires, cohérence A/S/R |
| `app/logging_config.py:20` | `log_context` | Contexte corrélé des logs | API/repositories/workers | ContextVar |
| même fichier :66 | `configure_logging` | Logs JSON | main API/worker | logging.dictConfig |

## 9. Problèmes, incohérences et limites classés

Les priorités ci-dessous expriment l'impact technique potentiel ; elles ne remplacent pas une décision produit. Aucun correctif n'a été appliqué pendant cet audit.

### 9.1 Critiques avant un usage automatique en production

| Réf. | Constat et preuve | Conséquence |
|---|---|---|
| C1 | **Constaté** : persistance, réservation et webhook commentés dans `app/worker.py:59`, `:78`, `:104` | Pas de livraison automatique du résultat ; répétition possible des mêmes jobs et traitements concurrents en doublon |
| C2 | **Constaté** : `Phase3Review` contrôle la forme et le reviewer refuse `COMPLIANT` avec erreur technique, mais pas toute la cohérence statut/contrôles/blockers | Une réponse sémantiquement contradictoire reste possible ; ni couverture des checks ni correspondance du demandId garanties |
| C3 | **Résolu dans le code** : suppression du verdict agrégé (`review`, `test_phase3_review`) ; **reste à vérifier** : consommation de `data.review.status/summary` | Ne pas confondre enveloppe technique, statuts individuels et décision de commande dans le client |
| C4 | **Constaté** : données et logs détaillés non anonymisés (`display_safe`, worker test, logs CEPC, erreurs brutes) | Les URL/secrets partiellement masqués ne suffisent pas à protéger les identités et données documentaires ; contrôler accès, durée de conservation et diffusion |

### 9.2 Importants pour couverture et fiabilité

| Réf. | Constat et preuve | Conséquence |
|---|---|---|
| I1 | **Résolu** : branche CEPC avant lookup générique (`review_documents`, tests CEPC du lot ciblé) | Plus de KeyError de registre ; règles CEPC par défaut encore incomplètes |
| I2 | **Constaté** : Kbis dédié non raccordé malgré un prompt présent et des attentes personne morale en CA | Fonctionnalité partielle ; le JDD peut extraire un Kbis mais aucun contrat dédié ne garantit la liste des représentants nécessaire à la revue |
| I3 | **Constaté** : seize démarches sans prompt, revue `MANUAL_REVIEW_REQUIRED` / `PHASE_3_NOT_RUN` | Extraction réussie distincte de conformité ; enveloppe technique peut néanmoins rester `success` (§4.8) |
| I4 | **Exécuté** : suite complète 172 tests, 6 échecs, 12 erreurs ; conflit dans `test_webhook_payload.py` | Tests et prompts à réaligner ; lot ciblé de 74 tests réussi, sans preuve de qualité OCR réelle |
| I5 | **Constaté** : API key globale, pas de liaison au site, pas de contrôle S3 des références lors de création | Contrôle d'accès intersites et validation des références incomplets ; exploitabilité réelle dépend des droits et de l'exposition |
| I6 | **Constaté** : pas de bornes upload/PDF/total requête, lecture complète des objets | Risques mémoire et limites Bedrock ; manifestation réelle à mesurer |
| I7 | **Constaté** : retries bloquants longs, pas de timeout global ni reprise persistante | Dossier lent ou interrompu difficile à reprendre de manière idempotente |
| I8 | **Constaté** : pas de route de consultation job, aucun consommateur de webhook dans ce dépôt | Parcours utilisateur asynchrone incomplet ici, même indépendamment du mode test |
| I9 | **Constaté** : webhookUrl chaîne libre, aucun mécanisme de signature/authentification/retry défini dans le code prévu | Avant réactivation, politique de destinations et authentification à définir ; risque de requête vers une cible non souhaitée si entrée non maîtrisée |
| I10 | **Constaté** : CodeDeploy ne valide pas la santé et supprime les anciennes releases | Capacité de retour arrière et détection d'échec à sécuriser avant déploiement automatisé |

### 9.3 Incohérences documentaires et maintenance

| Réf. | Constat | Références |
|---|---|---|
| M1 | README annonce persistance/webhook et essentiellement CA ; le code a quatre routes actives mais aucun envoi courant | `README.md`, `app/worker.py`, `phase3_prompt_selector.py` |
| M2 | Documentation annonce des garde-fous Python et un seuil minimal de rôles avant phase 3 absents du service courant | `docs/etat-actuel-app.md:294`, `phase3_review_service.py:51` |
| M3 | Le commentaire « aucune décision métier Python » est trop absolu : CEPC, assurance et utilitaires CT contiennent des règles | `document_analysis.py:1`, schéma assurance, services CEPC/CT |
| M4 | Les prompts gardent anciens statuts et `automaticValidationAllowed`/`NOT_APPLICABLE`, absents du contrat courant ; la doc de refactoring décrit encore des statuts nuls de pièces en erreur | Schémas `Status`, `review_phase3`, `build_webhook_payload`, prompts CNI/CSA/mandat, `docs/refactoring-statuts-conformite.md` |
| M5 | Historique `src/ocr` et prototype `manon` peuvent être confondus avec le code actif ; `src/ocr` importe même certains éléments `app` pour le JDD | `src/ocr/processors/proof_of_address.py`, trois entrées main |
| M6 | `certificat_cession_prompt.txt` présent mais CERFA_TRANSFER continue d'utiliser le prompt court `cerfa_cession` | Registre `PROMPTS` |
| M7 | `classifier_service.py` et certains schémas ne contiennent que des TODO alors que l'équivalent actif est ailleurs | `app/services/classifier_service.py`, `app/schemas/classification.py`, `vehicle_registration.py` |
| M8 | Le paramètre `debug` du reviewer et `job_id` ne pilotent pas sa logique ; certains imports/objets deviennent inutilisés en mode test | `phase3_review_service.py`, `app/worker.py` |
| M9 | Dates de job locales, logs UTC, date métier Paris, JDD immédiat `date.today()` | Modèle job, logging, CEPC, processeur JDD |
| M10 | Docker test force des versions hors bornes projet ; override env utilisateur différent de l'env injecté au service | Dockerfiles et scripts Compose |
| M11 | Aucune identité forte de version prompt/modèle attachée au résultat | Chargement prompt, dictionnaire final |
| M12 | Import `doctest.master` supprimé ; commentaires et descriptions historiques restent à contextualiser | `app/schemas/document_analysis.py`, anciens rapports |
| M13 | Remplacement des statuts nuls limité aux erreurs connues ; FFVE analysée peut encore exposer `null` ; une revue non exécutée peut garder une enveloppe `success/200` | `build_webhook_payload`, vérification ponctuelle annexe E et §4.8 |

### 9.4 Règles réparties entre code et prompts

| Sujet | Prompt | Python actif | Risque d'interprétation |
|---|---|---|---|
| Nature documentaire | Règles de reconnaissance | Enum et validation de structure | La structure ne prouve pas la bonne classification |
| Pièce mal rangée | Chercher ailleurs, déterminer le rôle | Calcul `misplaced`, rôle laissé inconnu | Pas de résolution persistée ni de preuve machine de couverture |
| Validité CNI/JDD/permis | Calculs/dates demandés au modèle | Types et date de référence | Ne pas annoncer un validateur déterministe général |
| Assurance | Quatre anomalies et règles de statut | Validation codes/libellés/statut | Complétude/pertinence des observations toujours dépendante du modèle |
| CEPC | Extraction et observations | Calcul quatre mois ; routage worker corrigé | Paramètres métier par défaut incomplets et prompt à confronter au modèle réel |
| CT automobile | Extraction puis règles dans prompts de démarche | Service déterministe autonome non raccordé | Tests du service autonome ne prouvent pas le parcours worker |
| Conformité CSA | Exceptions et hiérarchie détaillées | Validation JSON, garde-fou sur erreurs techniques ; pas de verdict agrégé | Cohérence sémantique complète et consommation du statut côté client à vérifier |
| Résumé front | Rédaction précise par démarche | Chaîne non vide seulement | Format et pertinence non garantis automatiquement |

### 9.5 Ce qui demeure non vérifiable

État réel de MySQL et de ses index ; existence des tables et de contraintes non déclarées dans l'ORM ; permissions des profils AWS ; modèle Bedrock autorisé et quotas ; routage réseau ; ordonnanceur installé hors dépôt ; proxy et TLS ; consommation du webhook ; schéma du formulaire complet ; rendu du résumé dans l'historique ; temps et coût réels ; qualité de classification/extraction/conformité sur une population représentative ; conformité juridique des règles transcrites.

Aucune de ces questions n'est tranchée par un `Application startup complete`, par un `SUCCESS` de worker ou par des réponses Bedrock simulées dans les tests.


## Annexes documentaires
### A. Inventaire des modules Python
Cette liste est produite par lecture syntaxique des sources, sans import applicatif. Elle recense les déclarations de premier niveau ; les méthodes principales sont expliquées dans la cartographie de la section 8. Les modules sans déclaration peuvent contenir des imports, constantes, routeurs ou TODO. Les contenus de dossiers et données personnelles ne sont pas reproduits.

#### Implémentation active app

| Fichier | Classes et fonctions de premier niveau (ligne) |
|---|---|
| `app/__init__.py` | Initialisation de package |
| `app/api/__init__.py` | Initialisation de package |
| `app/api/auth.py` | `require_api_key` (14) |
| `app/api/demand_routes.py` | `DemandCheckRequest` (21), `test` (26), `check_demand` (31) |
| `app/api/document_routes.py` | Imports, constantes, routeurs ou TODO ; aucune déclaration de premier niveau |
| `app/api/ocr_routes.py` | `_get_processor` (38), `_resolve_fields` (45), `ocr_upload` (50), `ocr_from_s3` (77) |
| `app/config/__init__.py` | Initialisation de package |
| `app/config/settings.py` | `Settings` (4) |
| `app/database.py` | `Base` (16), `get_session` (20) |
| `app/logging_config.py` | `log_context` (20), `_ContextFilter` (36), `AccessJsonFormatter` (47), `configure_logging` (66) |
| `app/main.py` | `health` (26), `http_exception_handler` (32), `unhandled_exception_handler` (48) |
| `app/models/__init__.py` | Initialisation de package |
| `app/models/demand.py` | `Demand` (15) |
| `app/models/file.py` | `File` (15) |
| `app/models/website.py` | `Website` (9) |
| `app/models/worker_job.py` | `JobType` (15), `JobStatus` (21), `WorkerJob` (40) |
| `app/processors/__init__.py` | Initialisation de package |
| `app/processors/base.py` | `OcrResult` (6), `BaseProcessor` (16) |
| `app/processors/driving_license.py` | `DrivingLicenseResult` (20), `DrivingLicenseProcessor` (63) |
| `app/processors/driving_test_certificate.py` | `DrivingTestCertificateProcessor` (13) |
| `app/processors/identity_card.py` | `IdentityCardResult` (31), `IdentityCardProcessor` (90) |
| `app/processors/proof_of_address.py` | `ProofOfAddressProcessor` (16) |
| `app/processors/technical_inspection.py` | `TechnicalInspectionProcessor` (14) |
| `app/processors/vehicle_insurance.py` | `VehicleInsuranceProcessor` (13) |
| `app/processors/vehicle_registration.py` | `VehicleRegistrationResult` (24), `VehicleRegistrationProcessor` (55) |
| `app/prompts/__init__.py` | Initialisation de package |
| `app/repositories/__init__.py` | Initialisation de package |
| `app/repositories/demand_repository.py` | `DemandRepository` (7) |
| `app/repositories/file_repository.py` | `FileRepository` (7) |
| `app/repositories/website_repository.py` | `WebsiteRepository` (11) |
| `app/repositories/worker_job_repository.py` | `WorkerJobRepository` (13) |
| `app/schemas/__init__.py` | Initialisation de package |
| `app/schemas/cerfa_registration.py` | `RegistrationPrimaryHolder` (7), `RegistrationCoHolder` (25), `RegistrationVehicle` (35), `RegistrationSignature` (47), `CerfaRegistrationData` (57) |
| `app/schemas/classification.py` | Imports, constantes, routeurs ou TODO ; aucune déclaration de premier niveau |
| `app/schemas/demand.py` | `DemandType` (7), `AttachmentRef` (31), `AttachmentPayload` (37), `DemandPayload` (44) |
| `app/schemas/document_analysis.py` | `DocumentRouting` (19), `AnalysisCheck` (32), `ExtractedData` (41), `IdentityData` (46), `VehicleData` (67), `AddressData` (76), `PersonData` (86), `MandateSignature` (95), `MandateData` (104), `TransferData` (112), `InspectionData` (124), `HostingData` (133), `FamilyData` (142), `DocumentAnalysis` (150), `VehicleInsuranceAnalysis` (168) |
| `app/schemas/driving_test_certificate.py` | `ExtractionContract` (9), `RestrictionCode` (13), `DrivingTestCertificateData` (18), `ExtractionObservation` (31), `CertificateVisualCheck` (41), `DrivingTestCertificateAnalysis` (49), `CertificateCheck` (74), `CertificateValidity` (82), `DrivingTestCertificateResult` (92) |
| `app/schemas/ffve.py` | `FFVEContractError` (9), `Contract` (13), `Evidence` (17), `Identification` (27), `FFVEField` (34), `PageText` (43), `ReadingIssue` (48), `FFVEData` (54), `FFVEAnalysis` (60) |
| `app/schemas/phase3_review.py` | `StrictModel` (8), `ReviewCheck` (15), `PrerequisiteBlocker` (23), `Phase3Review` (29) |
| `app/schemas/technical_inspection.py` | `TechnicalInspectionClassification` (8), `TechnicalInspectionData` (16), `TechnicalInspectionChecks` (34), `TechnicalInspectionAnalysis` (43), `TechnicalInspectionComplianceStatus` (56), `TechnicalInspectionComplianceResult` (62) |
| `app/schemas/vehicle_insurance.py` | `InsuranceField` (7), `InsuranceDate` (11), `InsurancePerson` (16), `InsuredVehicle` (23), `InsuranceAdditionalField` (35), `InsuranceData` (41), `InsuranceAnomaly` (53), `InsuranceUncertainty` (76) |
| `app/schemas/vehicle_registration.py` | Imports, constantes, routeurs ou TODO ; aucune déclaration de premier niveau |
| `app/services/__init__.py` | Initialisation de package |
| `app/services/bedrock_service.py` | `_format_from_ext` (31), `detect_media_type` (44), `BedrockServiceError` (58), `UnsupportedDocumentError` (62), `InvalidBedrockResponseError` (66), `BedrockService` (74) |
| `app/services/classifier_service.py` | Imports, constantes, routeurs ou TODO ; aucune déclaration de premier niveau |
| `app/services/demand_review_service.py` | `review` (13) |
| `app/services/document_analysis_service.py` | `DocumentClassification` (49), `category_for_label` (60), `_blocks_for_files` (112), `_analyse` (136), `_download_files` (162), `_error_details` (172), `review_documents` (191) |
| `app/services/driving_test_certificate_service.py` | `DrivingTestCertificateRules` (14), `paris_reference_date` (23), `_date` (27), `evaluate_certificate` (34) |
| `app/services/identity_document_service.py` | `_normalized` (14), `prompt_for_identity_label` (23), `prompt_for_driving_licence_role` (46), `is_identity_attachment_label` (54), `is_residence_permit_attachment_label` (72), `prompt_for_classification` (83) |
| `app/services/image_preprocessor.py` | `ImageQuality` (10), `PreprocessingResult` (20), `ImagePreprocessor` (28) |
| `app/services/phase3_prompt_selector.py` | `Phase3Route` (9), `_normalize` (68), `select_phase3_route` (83), `phase3_not_run_reason` (105) |
| `app/services/phase3_review_service.py` | `display_safe` (16), `build_input` (30), `review_phase3` (52) |
| `app/services/prompt_loader.py` | `load_prompt` (9) |
| `app/services/proof_of_address_service.py` | `_normalize` (7), `is_proof_of_address_attachment_label` (15) |
| `app/services/s3_service.py` | `S3Service` (8) |
| `app/services/technical_inspection_service.py` | `normalize_label` (29), `is_technical_inspection_attachment_label` (39), `prompt_for_technical_inspection_classification` (44), `normalize_registration` (51), `normalize_vin` (58), `vehicle_matches_registration_document` (65), `add_calendar_months` (83), `TechnicalInspectionComplianceService` (91) |
| `app/services/webhook_payload_service.py` | `build_webhook_payload` (6) |
| `app/worker.py` | `_process_job` (28), `main` (94) |
| `app/worker_test.py` | `_process_job_test` (29), `_get_pending_job_by_id` (52), `run_worker_test` (66), `main` (171) |

#### Implémentation historique src/ocr

| Fichier | Classes et fonctions de premier niveau (ligne) |
|---|---|
| `src/ocr/__init__.py` | Initialisation de package |
| `src/ocr/api/__init__.py` | Initialisation de package |
| `src/ocr/api/auth.py` | `require_api_key` (9) |
| `src/ocr/api/demand_routes.py` | `DemandCheckRequest` (19), `check_demand` (25) |
| `src/ocr/api/ocr_routes.py` | `_get_processor` (27), `_resolve_fields` (34), `ocr_upload` (39), `ocr_from_s3` (51) |
| `src/ocr/config/__init__.py` | Initialisation de package |
| `src/ocr/config/settings.py` | `Settings` (4) |
| `src/ocr/database.py` | `_get_async_database_url` (9), `Base` (27), `get_session` (31), `check_database_connection` (36), `close_database_connection` (42) |
| `src/ocr/logging_config.py` | `log_context` (20), `_ContextFilter` (36), `AccessJsonFormatter` (47), `configure_logging` (66) |
| `src/ocr/main.py` | `lifespan` (17), `http_exception_handler` (34), `unhandled_exception_handler` (42) |
| `src/ocr/models/__init__.py` | Initialisation de package |
| `src/ocr/models/demand.py` | `Demand` (15) |
| `src/ocr/models/file.py` | `File` (15) |
| `src/ocr/models/website.py` | `Website` (9) |
| `src/ocr/models/worker_job.py` | `JobType` (15), `JobStatus` (19), `WorkerJob` (38) |
| `src/ocr/processors/__init__.py` | Initialisation de package |
| `src/ocr/processors/base.py` | `OcrResult` (6), `BaseProcessor` (16) |
| `src/ocr/processors/driving_license.py` | `DrivingLicenseResult` (20), `DrivingLicenseProcessor` (63) |
| `src/ocr/processors/identity_card.py` | `IdentityCardResult` (31), `IdentityCardProcessor` (90) |
| `src/ocr/processors/proof_of_address.py` | `ProofOfAddressProcessor` (16) |
| `src/ocr/processors/vehicle_registration.py` | `VehicleRegistrationResult` (24), `VehicleRegistrationProcessor` (55) |
| `src/ocr/repositories/__init__.py` | Initialisation de package |
| `src/ocr/repositories/demand_repository.py` | `DemandRepository` (7) |
| `src/ocr/repositories/file_repository.py` | `FileRepository` (7) |
| `src/ocr/repositories/website_repository.py` | `WebsiteRepository` (11) |
| `src/ocr/repositories/worker_job_repository.py` | `WorkerJobRepository` (13) |
| `src/ocr/services/__init__.py` | Initialisation de package |
| `src/ocr/services/bedrock_service.py` | `_format_from_ext` (17), `detect_media_type` (23), `BedrockService` (37) |
| `src/ocr/services/demand_review_service.py` | Imports, constantes, routeurs ou TODO ; aucune déclaration de premier niveau |
| `src/ocr/services/s3_service.py` | `S3Service` (10) |
| `src/ocr/worker.py` | `_safe_webhook_url` (23), `_payload_summary` (33), `_process_job` (48), `main` (139) |

#### Prototype manon

| Fichier | Classes et fonctions de premier niveau (ligne) |
|---|---|
| `manon/app/api/documents.py` | `classify_document` (15), `analyse_document` (20) |
| `manon/app/config.py` | Imports, constantes, routeurs ou TODO ; aucune déclaration de premier niveau |
| `manon/app/main.py` | `health` (15) |
| `manon/app/schemas/carte_grise.py` | Imports, constantes, routeurs ou TODO ; aucune déclaration de premier niveau |
| `manon/app/schemas/classification.py` | `ClassificationResult` (4) |
| `manon/app/services/bedrock_service.py` | `BedrockService` (11) |
| `manon/app/services/classifier_service.py` | `ClassifierService` (10) |
| `manon/app/services/claude_vision_classifier.py` | `ClaudeVisionClassifier` (12) |
| `manon/app/services/image_preprocessor.py` | `ImagePreprocessor` (7) |
| `manon/app/services/prompt_loader.py` | `load_prompt` (7) |

### B. Inventaire statique des tests

Le tableau compte 182 méthodes dans les 25 modules syntaxiquement lisibles, pas les exécutions de sous-tests. Le 26e module, webhook, est exclu du comptage AST à cause du conflit. Aucun résultat de réussite n’est déduit de cet inventaire.

| Fichier | Méthodes test_* |
|---|---:|
| `tests/test_address_change_phase3.py` | 1 |
| `tests/test_app_bedrock_service.py` | 4 |
| `tests/test_bedrock_json_response.py` | 3 |
| `tests/test_cepc_compliance.py` | 11 |
| `tests/test_cerfa_registration.py` | 3 |
| `tests/test_change_of_address.py` | 2 |
| `tests/test_change_owner_phase3.py` | 6 |
| `tests/test_document_analysis.py` | 16 |
| `tests/test_document_validation.py` | 17 |
| `tests/test_driving_test_certificate.py` | 20 |
| `tests/test_ffve.py` | 10 |
| `tests/test_file_preparation.py` | 3 |
| `tests/test_identity_document_service.py` | 5 |
| `tests/test_image_preprocessor.py` | 9 |
| `tests/test_mandate.py` | 2 |
| `tests/test_misplaced_documents.py` | 11 |
| `tests/test_phase3_address_change.py` | 10 |
| `tests/test_phase3_prompt_contract.py` | 3 |
| `tests/test_phase3_prompt_selector.py` | 6 |
| `tests/test_phase3_review.py` | 6 |
| `tests/test_proof_of_address.py` | 5 |
| `tests/test_technical_inspection.py` | 13 |
| `tests/test_vehicle_insurance.py` | 12 |
| `tests/test_webhook_payload.py` | Non dénombrable par AST : conflit syntaxique |
| `tests/test_worker_diagnostics.py` | 1 |
| `tests/test_worker_selection.py` | 3 |

`tests/analysis_fixtures.py` construit des structures simulées. Un fichier Markdown de traces, ainsi que les 40 fichiers suivis et 17 traces locales non suivies de `app/demo/`, ne sont pas des tests automatisés : leurs noms et données de dossiers ne sont pas reproduits. Ils ne constituent pas une mesure de qualité reproductible du commit courant.

### C. Documentation existante et autorité des sources

| Fichier | Utilité | Précaution de lecture |
|---|---|---|
| `docs/etat-actuel-app.md` | Vue générale, contrats et commandes | Plusieurs descriptions de réservation, persistance et garde-fous ne correspondent plus au code courant |
| `docs/PHASE2.md` | Séparation analyse individuelle / conformité de démarche | Vérifier les exceptions CEPC et assurance dans Python |
| `docs/Phase_3_types_de_demarches.md` | Noms et identifiants des démarches | Être reconnu par le sélecteur ne signifie pas disposer d'un prompt |
| `docs/Referentiel_metier_OCR_carte_grise.md` | Référentiel métier et pièces | Document métier, pas liste exhaustive des fonctions exécutées |
| `docs/assurance-vehicule.md` | Contrat assurance et motifs | Confronter au schéma spécialisé et au prompt réellement sélectionné |
| `docs/cepc-phase1.md` | Identification CEPC | Le code inclut une conformité locale ; routage worker corrigé, paramètres incomplets |
| `docs/documentation_carte_identite_francaise.md` | Règles documentaires CNI | Différencier processeur immédiat et prompt du worker |
| `docs/documentation_controle_technique.md` | Contrôle technique et calculs locaux | Service déterministe non branché dans le pipeline dossier |
| `docs/dossier-certification.md` | Présentation de projet | Historique, non preuve de déploiement ou de couverture actuelle |
| `docs/dossier-certification-extraits-code.md` | Extraits explicatifs | Les extraits peuvent être antérieurs au commit audité |
| `docs/ffve-phase1.md` | Contrat FFVE | Vérifier le registre et la validation de pages actuelle |
| `docs/lancement-serveur-distant.md` | Procédures de lancement | Les chemins/accès réels ne sont ni vérifiés ni reproduits ici |
| `docs/phase3-changement-adresse.md` | Explication CA | Les garanties Python doivent être confirmées dans le reviewer courant |
| `docs/pieces-mal-rangees.md` | Distinction type/rangement/rôle | Le rôle final n’est pas persisté dans DocumentRouting |
| `docs/pretraitement-pdf.md` | Ancienne approche PDF | Le parcours courant transmet les PDF natifs ; tests de rasterisation obsolètes |
| `docs/refactor-phase2.md` | Intentions et changement de séparation des phases | Intention de refactor à distinguer de son intégration complète |
| `docs/resume-projet.md` | Présentation synthétique | Source secondaire par rapport au code |
| `docs/shemaworkerV1.svg` | Schéma visuel d'une version de worker | Pas une preuve du parcours sans écriture actuel |
| `docs/travail-2026-07-29.md` | Compte rendu historique | Ne décrit pas nécessairement la version d'octobre |
| `docs/worker_test_result.md` | Résultats/traces de test manuel | Pas un rapport de tests de cet audit ; données de dossiers non reproduites |

Priorité de lecture recommandée : points d'entrée et appels réellement exécutés, puis contrats Pydantic/ORM, puis prompts actifs, puis tests compatibles, puis documentation narrative. Une contradiction entre documentation et code doit être signalée, pas résolue en supposant que la documentation est plus récente.

### D. Implémentations historiques et fonctions non raccordées

`src/ocr/main.py` contient un lifespan qui appelle `check_database_connection()` et ferme le moteur à l'arrêt. Le `main` actif dans `app` ne possède pas ce contrôle. `src/ocr/database.py` construit l'URL asynchrone via `make_url`, alors que `app/database.py` effectue un remplacement de préfixe. Ces différences sont réelles : déplacer le point d'entrée change le comportement au démarrage.

Le worker `src/ocr/worker.py` utilise encore `claim_pending()` : sa réservation peut écrire `PROCESSING`. En revanche ses appels `mark_done`/`mark_failed` sont commentés et l’envoi HTTP est désactivé. `src/ocr/services/demand_review_service.py` réexporte désormais les schémas et `review()` de `app` ; les anciens stubs `_OCR_TYPES`/`_ocr_attachment`/`_review_demand` ont disparu. Ce worker historique n’est donc ni l’ancien pipeline à stubs ni un substitut équivalent au mode lecture seule de `app.worker` : il peut réserver des jobs sans finalisation. Les processeurs OCR immédiats historiques restent distincts ; le JDD réutilise déjà des schémas et prompts de `app`.

`manon/app/main.py` monte des routes `/documents/classify` et `/documents/analyse`. Son `ClassifierService` prépare une image et utilise `ClaudeVisionClassifier` (appel `invoke_model` avec image base64) ou son `BedrockService` (Converse avec tool et schéma carte grise). Le prototype ne représente pas le pipeline de dossiers SQL ni les trois phases actuelles. Son `config.py` fournit des constantes de région et de modèle propres au prototype ; leurs valeurs ne définissent pas le modèle du service actif. Le fichier de workspace IDE présent dans ce dossier ne constitue pas une configuration de déploiement.

Les helpers de reconnaissance de libellé JDD/identité/CT, les schémas historiques carte grise, le service de classification à TODO et le processeur CT autonome expliquent une partie de la dispersion du code. « Non raccordé au parcours actif » n'est pas synonyme d'absence de tous les usages : certains restent utilisés par les tests ou par une entrée historique. La cartographie d'appel doit toujours préciser son point d'entrée.

### E. Contrôles documentaires réalisés

L’inventaire Git recense **237 fichiers suivis**, dont **127 Python**. L’analyse `ast.parse` réussit pour **126 fichiers** ; `tests/test_webhook_payload.py` échoue à cause des marqueurs de conflit. Les annexes A/B ont été recalculées depuis ces sources ; le module webhook n’est pas artificiellement réparé pour obtenir un inventaire. Les prompts actifs et les diffs depuis `73cc923`, dont la modification locale du job par défaut, ont été comparés au document.

Les tests réellement lancés et leurs commandes figurent en §7.1–7.2. Les 14 blocs JSON ont une syntaxe valide ; les exemples de demande, d’extraction et de revue passent les contrats Pydantic correspondants. En complément, un script ponctuel hors dépôt (`/tmp/aiocr_audit_webhook.py`, lancé par `.venv/bin/python /tmp/aiocr_audit_webhook.py` avec la même configuration fictive) a exécuté **25 scénarios réussis**, code de sortie 0 : douze combinaisons absence/statut nul d’analyse et quatre erreurs de pièce ; trois décisions globales indépendantes du statut individuel ; deux raisons de non-exécution conservant `success` ; FFVE nullable ; erreur de revue donnant 500 ; construction des issues et IDs ; trois conservations de statuts/résumés individuels malgré une erreur ; deux scénarios workers sous doubles confirmant l’absence de POST/commit/finalisation et l’affichage final du JSON projeté. Ce script temporaire ne remplace pas la suite webhook non importable et n’est pas ajouté au projet.

Les blocs JSON du document sont relus avec `json.loads`. Les exemples d’extraction et de revue sont également confrontés aux contrats Pydantic courants. Ces contrôles vérifient la structure de données fictives, pas la qualité OCR ou la validité métier d’un dossier réel. Le diff du Markdown est relu par comparaison à une copie initiale, car ce fichier est non suivi et n’apparaît pas dans un `git diff` ordinaire. Les empreintes des autres fichiers présents au début de l’édition sont comparées après rédaction : seul ce Markdown existant doit changer. Aucun code, test ou autre document n’est modifié.

Aucun vrai job ni service dev8/production n’a été exécuté. Reste à vérifier sur ces environnements : version effectivement chargée (logs `DIAGNOSTICS_VERSION` et chemins des modules), résultat du modèle avec les prompts actuels, cycle de réservation/finalisation actif, livraison HTTP réelle, traitement des erreurs, décision de commande et écriture/affichage de `data.review.summary` dans l’historique, y compris pour `COMPLIANT`. Le dépôt confirme la préparation du commentaire, pas son rendu ni son enregistrement côté front.

## 10. Synthèse finale

### 10.1 Schéma Mermaid du parcours complet

```mermaid
flowchart TD
    Client[Application cliente] --> API[FastAPI app.main]
    API --> Auth[Bearer API_KEY]
    Auth --> Mode{Parcours HTTP}
    Mode -->|OCR immédiat| Processor[Type imposé par le client et processeur]
    Processor --> Direct[Appel Bedrock puis validation du résultat]
    Direct --> HTTP[Réponse HTTP immédiate]
    Mode -->|POST demands/check| Site[Vérification du site et du bucket]
    Site --> Create[Création du job et commit PENDING]
    Create --> SQL[(MySQL)]
    Create --> Accepted[HTTP 202 avec jobId]

    Launch[Lancement séparé du worker] --> Select[SELECT PENDING et DEMAND par ancienneté]
    SQL --> Select
    Select --> Payload[Validation du payload et lecture du site]
    Payload --> Loop[Boucle séquentielle sur les pièces]
    Loop --> Refs{Références présentes}
    Refs -->|Non| Missing[Erreur missing_document]
    Refs -->|Oui| S3[Téléchargement S3]
    S3 --> Blocks[PDF natif ou images originale et optimisée]
    Blocks --> Classify[Phase 1 Bedrock classification]
    Classify --> Known{Catégorie prise en charge}
    Known -->|Non| Unsupported[Erreur unsupported_document]
    Known -->|Oui| Registry{CEPC spécialisé ou modèle générique}
    Registry -->|CEPC branche spécialisée avant registre| CEPC[Processeur CEPC puis contrôles locaux]
    Registry -->|Autres catégories avec modèle| Extract[Phase 2 Bedrock extraction spécialisée]
    CEPC --> Validate
    Extract --> Validate[Validation Pydantic et contrôles spécialisés]
    Validate --> Collect[Résultats par pièce et résumé]
    Missing --> Collect
    Unsupported --> Collect
    S3 -. Échec capturé par pièce .-> Error[Diagnostic technique ou invalid_response]
    Classify -. Réponse invalide .-> Error
    Validate -. Réponse invalide .-> Error
    Error --> Collect

    Collect --> Route{Route active et garde-fous}
    Route -->|Non| Skip[MANUAL_REVIEW_REQUIRED avec raison]
    Route -->|CA CSA CT VC| Input[JSON des analyses et du contexte sans images]
    Input --> Review[Phase 3 Bedrock conformité de la démarche]
    Review --> Contract[Validation du contrat Phase3Review]
    Contract --> Aggregate[Résultat interne sans verdict agrégé]
    Review -. Erreur ou timeout .-> Manual[MANUAL_REVIEW_REQUIRED]
    Contract -. Structure invalide .-> Manual
    Manual --> Aggregate
    Skip --> Aggregate
    Aggregate --> Projection[Projection webhook statuts résumés et issues]
    Projection --> Logs[Logs techniques du worker et fin du lot]
    Aggregate -. Code commenté .-> Persist[Enregistrement DONE ou FAILED]
    Projection -. Envoi HTTP commenté .-> Webhook[Webhook status code data]
    Webhook -. Consommateur externe non fourni .-> History[Historique de commande côté front]

    TestLaunch[Worker de test avec ID précis] --> TestSelect[SELECT ID PENDING et DEMAND]
    SQL --> TestSelect
    TestSelect --> Payload
    Aggregate -. Affichage du worker ciblé .-> Prints[JSON des pièces et résumé détaillé]
    Projection --> TestJSON[Worker ciblé affiche JSON WEBHOOK COMPLET]
```

Les liens en pointillés vers la persistance et le webhook représentent du code commenté, pas des opérations exécutées. Le CEPC utilise sa branche spécialisée avant le lookup générique. Les sorties JSON du worker ciblé sont des affichages locaux, pas une livraison HTTP. Le schéma décrit une orchestration, pas une transaction atomique de bout en bout.

### 10.2 Résumé des trois phases

| Phase | Entrée | Décision / travail | Sortie | Responsable réel |
|---|---|---|---|---|
| 1 — classification | Toutes les références d'une pièce en blocs multimodaux | Identifier sa nature réelle, indépendamment du bloc de dépôt | `classification`, puis `routing` calculé | Bedrock pour le type, Python pour validation et traçabilité |
| 2 — analyse individuelle | Même pièce, prompt spécialisé, souvent date de référence | Extraire, décrire lisibilité/complétude et contrôles documentaires | `analysis` ou `error`, données et preuves | Bedrock principalement ; Python pour structure, FFVE/assurance et CEPC spécialisé |
| 3 — conformité de démarche | JSON de toutes les pièces, contexte de demande et date | Comparer pièces/rôles et appliquer CA/CSA/CT/VC | `review` avec checks, summary, décision et métadonnées | Bedrock pour les règles métier, Python pour transport/structure/fallback |

Le vocabulaire « phase 1 » varie dans les fichiers historiques et dans les schémas FFVE/CEPC : certains appellent identification/extraction « phase 1 ». Ce document décrit l'ordre effectif des appels du pipeline dossier et explicite ces sorties spécialisées au lieu de supposer un contrat unique pour toutes les pièces.

### 10.3 Matrice des fonctionnalités

« Opérationnelle dans le code » signifie raccordée au parcours indiqué ; l'exploitation réelle n'a pas été testée pendant l'audit.

| Fonctionnalité | État | Motif / limite |
|---|---|---|
| API FastAPI et Bearer | Opérationnelle dans le code | Authentification globale, pas de cloisonnement par clé/site |
| Création d'un job SQL | Opérationnelle dans le code | Commit actif dans l'API |
| Sélection des PENDING par ancienneté | Opérationnelle dans le code | Lecture seule, batch par défaut 1 |
| Réservation et persistance du worker principal | **Désactivée** | Instructions commentées |
| Envoi de webhook | **Désactivé** | Projection construite, POST commenté ; `code=200` du JSON ne prouve aucun HTTP réel |
| Worker ciblé et affichage détaillé | Opérationnel dans le code | Appels AWS réels si lancé ; absence de persistance |
| Classification de toutes les pièces | Opérationnelle dans le code | Une catégorie globale par pièce, pas de séparation multi-documents |
| Analyse structurée des catégories ordinaires | Opérationnelle dans le code | Qualité du modèle et complétude métier non garanties par les seuls types |
| CEPC par endpoint explicite | Partielle | Processeur branché ; règles obligatoires/résultat examen non configurées par défaut |
| CEPC via worker dossier | Raccordé, correction confirmée sous doubles | Branche dédiée avant lookup ; paramètres métier par défaut incomplets |
| Assurance structurée | Opérationnelle dans le code | Règles individuelles, comparaison entre pièces en phase 3 |
| FFVE | Opérationnelle pour identification/transcription | Identification/transcription sans statut individuel de conformité ; projection encore nullable |
| Kbis dédié | Partielle / non raccordée | Prompt dédié présent ; passage possible comme JDD, sans contrat dédié représentants |
| Pièces mal rangées | Partielle | Routage réel actif ; couverture des besoins et attribution des rôles déléguées au modèle |
| Phase 3 CA | Opérationnelle dans le code | Standard/hébergement/personne morale dans le prompt ; intégration Kbis limitée |
| Phase 3 CSA | Opérationnelle dans le code | Résumé conforme inclus dans la projection ; ancien verdict supprimé, front non vérifié |
| Phase 3 CT | Opérationnelle dans le code | CEPC raccordé ; cas particuliers et règles locales par défaut limités |
| Phase 3 VC | Opérationnelle dans le code | Prompt collection/FFVE/CT, pas d'évaluation réelle pendant l'audit |
| Seize autres démarches | **Non implémentées en phase 3** | Routes réservées sans prompt |
| Garanties sémantiques de décision | Partielles | Forme et garde-fou sur erreurs techniques ; pas de cohérence interchamps complète ni couverture des checks |
| Reprise durable / cache OCR / idempotence | **Absents du parcours actif** | Pas de stockage/réutilisation ni lease de worker actuel |
| Consultation du résultat d'un job par API | **Absente** | TODO uniquement |
| Front et historique de commande | **Absents de ce dépôt** | Résumé global préparé et projeté même conforme ; enregistrement/rendu externe non vérifiable |
| Certificat officiel / consultation de gage | **Absents** | Hors périmètre du prompt et aucun client de registre |
| Tests unitaires | Partiels, exécutés | Lot ciblé 74/74 ; suite complète 172 tests, 6 échecs et 12 erreurs, dont conflit webhook |
| Déploiement Docker / CodeDeploy | Configuré, fiabilité partielle | Pas de readiness ni de cycle worker normal orchestré par le Compose |

### 10.4 Points de vigilance avant mise en production

1. Décider explicitement du mode worker souhaité : réservation, persistance, notification, reprise et idempotence. Le worker actif conserve les jobs PENDING et ne livre pas les résultats ; le worker historique peut en revanche réserver des jobs sans finalisation.
2. Fixer le contrat de décision consommé par le front : `data.review.status` est la décision de dossier ; `status/code` techniques et statuts individuels sont séparés. L’ancien arbitrage CSA par `verdict` est supprimé ; vérifier la migration du consommateur.
3. Définir les invariants sémantiques à contrôler indépendamment du modèle : cohérence des statuts, dossier concerné, contrôles obligatoires, preuves, absence d'autovalidation en cas de blocage.
4. Le raccordement CEPC est corrigé ; expliciter les règles métier manquantes et déterminer la couverture réellement attendue pour Kbis/personnes morales et les démarches non configurées.
5. Résoudre le conflit du module webhook et rétablir une suite collectable/cohérente avec le code et les prompts ; compléter par des évaluations de modèle sur un jeu autorisé et anonymisé, sans confondre mocks et qualité OCR.
6. Vérifier les contrôles d'accès par site, la validation des références, les limites de fichiers et les destinations/signatures de webhook avant réactivation.
7. Définir la politique de logs et de conservation des données : données personnelles, sorties brutes et résumés conformes contenant des identités ne sont pas anonymisés par `display_safe`.
8. Mesurer les durées et tokens par étape, maîtriser retries/concurrence et surveiller la reprise des jobs ; aucune estimation de performance non mesurée ne doit devenir un engagement.
9. Aligner les versions d'environnement, préciser les overrides, contrôler la santé après déploiement et préserver une possibilité de rollback.
10. Documenter le consommateur du résultat et son historique dans le dépôt client : cette intégration n'est pas fournie ici.

Ces points sont des conclusions documentaires et des travaux à envisager, **pas des modifications effectuées par cet audit**.

### 10.5 Fichiers essentiels pour comprendre rapidement l'application

Ordre de lecture conseillé pour une autre IA ayant ensuite accès aux sources :

1. `app/main.py`, `app/api/demand_routes.py`, `app/api/ocr_routes.py` : frontières HTTP et différence entre dossier et OCR immédiat.
2. `app/worker.py`, `app/worker_test.py`, `app/repositories/worker_job_repository.py` : mode sans écriture courant, projection webhook et cycle conservé en commentaires.
3. `app/schemas/demand.py`, `app/models/worker_job.py`, `app/models/website.py` : entrée, états et configuration site.
4. `app/services/demand_review_service.py`, `app/services/document_analysis_service.py` : chaîne des phases et compteurs individuels.
5. `app/services/phase3_prompt_selector.py`, `app/services/phase3_review_service.py`, `app/schemas/phase3_review.py` : démarches activées, entrée de revue et limites de validation.
6. `app/schemas/document_analysis.py`, `app/schemas/vehicle_insurance.py`, `app/schemas/ffve.py`, `app/schemas/driving_test_certificate.py` : contrats ordinaires et exceptions.
7. `app/prompts/administrative_situation_conformity.txt` : règles CSA, exceptions et rédaction du commentaire final.
8. Les trois autres prompts de conformité, `document_classification.txt` et les prompts spécialisés du tableau de la section 5 : règles réellement envoyées au modèle.
9. `app/services/bedrock_service.py`, `app/services/image_preprocessor.py`, `app/services/s3_service.py` : coût et forme des appels, retries et préparation des documents.
10. `docker/`, `docker_test/`, `app/config/settings.py`, `app/database.py`, `appspec.yml`, `script/codedeploy.sh` : configuration et déploiement, sans confondre démarrage API et traitement de jobs.

Ce document décrit l'état de la branche et du commit indiqués au début. Toute décision technique ultérieure doit tenir compte des écarts signalés et ne pas attribuer au code les garanties présentes uniquement dans les prompts ou dans une ancienne documentation.
