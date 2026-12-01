> État historique du 2 octobre 2026. La phase 3 utilise désormais `Phase3Review` et `phase3_review_service.py` pour CA et CSA. Voir [Phase_3_types_de_demarches.md](Phase_3_types_de_demarches.md) pour le routage actuel ; les descriptions ci-dessous du service CA et de ses garde-fous Python sont historiques.

# Documentation de la version actuelle — AI OCR

Documentation mise à jour le **2 octobre 2026**, à partir des fichiers présents dans le dépôt et des tests locaux. Les exemples utilisent des données fictives. Les règles métier décrites ici sont celles du code et des prompts du projet.

## 1. Rôle du service et périmètre

AI OCR transforme des documents administratifs en données JSON avec Amazon Bedrock. Il propose deux parcours distincts : l’extraction immédiate via HTTP et l’analyse asynchrone d’un dossier. Le second inclut désormais les analyses individuelles, la comparaison des pièces pour le changement d’adresse et l’enregistrement du résultat du job.

| Parcours | Entrée | Résultat | Classification |
| --- | --- | --- | --- |
| OCR immédiat | Fichiers envoyés ou clés S3 référencées en base | Champs extraits dans `data` | Type imposé par le client |
| Analyse de dossier | Demande contenant des références S3 | Analyses, résumé, verdict et revue éventuelle | Routage par libellé, puis classification Bedrock si nécessaire |

**Un succès HTTP, un job terminé et un dossier conforme ont des significations différentes.** HTTP 202 signifie que le job est créé. `done` signifie que le traitement a produit un résultat. Le résultat peut contenir des pièces invalides, des erreurs ou une revue manuelle.

`pyproject.toml` déclare la version `0.1.0` et Python `>=3.12`. FastAPI déclare `1.0.0` dans [app/main.py](../app/main.py). Ces deux numéros ne constituent pas un historique de livraison commun.

## 2. Architecture et fichiers utiles

```mermaid
flowchart TD
    C[Client] --> API[API FastAPI]
    API --> OCR[Extraction immédiate]
    OCR --> B[Amazon Bedrock]
    API --> DB[(MySQL : jobs)]
    DB --> W[Worker lancé séparément]
    W --> S3[(Amazon S3)]
    S3 --> D[Analyse individuelle des pièces]
    D --> B
    D --> R[Comparaison changement adresse si type 2]
    R --> B
    R --> P[Résultat persisté en base]
    P --> H[Webhook facultatif]
```

| Fichier ou répertoire | Responsabilité |
| --- | --- |
| `app/main.py` | Application, routes, gestion des exceptions |
| `app/api/auth.py` | Vérification du jeton Bearer |
| `app/api/ocr_routes.py` | Extraction immédiate |
| `app/api/demand_routes.py` | Création des jobs de dossier |
| `app/processors/` | Champs et modèles des quatre types OCR immédiats |
| `app/services/document_analysis_service.py` | Routage, téléchargement, analyse et diagnostics par pièce |
| `app/services/address_change_review_service.py` | Construction du dossier comparatif et garde-fous de phase 3 |
| `app/services/demand_review_service.py` | Orchestration et verdict du webhook |
| `app/services/bedrock_service.py` | Client AWS, réponses structurées et reprises transitoires |
| `app/services/image_preprocessor.py` | Préparation d’images et mesures de lisibilité |
| `app/schemas/` | Contrats Pydantic des entrées et résultats |
| `app/prompts/` | Instructions spécialisées par document et pour la revue globale |
| `app/repositories/` et `app/models/` | Accès SQL et modèles métier |
| `app/worker.py` | Réservation, traitement et persistance des jobs, webhook |
| `app/worker_test.py` | Exécution ciblée avec affichage, sans écriture du job ni webhook |

`app` est le point d’entrée actif du Dockerfile principal. `src/ocr` contient une autre génération de code ; `manon` contient une autre application. Une modification dans ces répertoires ne change pas automatiquement le comportement de `app.main:app`. `app/api/document_routes.py` ne contient actuellement aucune route montée.

## 3. Extraction immédiate : fonctionnement et API

Les routes d’extraction utilisent un registre explicite dans [ocr_routes.py](../app/api/ocr_routes.py) :

```python
_processors = {
    "identity_card": IdentityCardProcessor(),
    "vehicle_registration": VehicleRegistrationProcessor(),
    "driving_license": DrivingLicenseProcessor(),
    "proof_of_address": ProofOfAddressProcessor(),
}
```

Le paramètre `document_type` choisit le processeur. Celui-ci décrit les champs attendus à Bedrock, puis valide les données avec Pydantic. Plusieurs fichiers sont analysés ensemble : cela permet notamment d’envoyer recto et verso. Le paramètre `fields` filtre le résultat **après extraction** ; il ne diminue pas le contenu envoyé au modèle. `documentType` reste présent.

| Route | Authentification | Comportement |
| --- | --- | --- |
| `GET /v1/health` | Aucune | Retourne `{"status":"ok"}` ; aucun contrôle MySQL/S3/Bedrock |
| `POST /v1/upload` | Bearer | Reçoit des fichiers multipart et extrait les champs |
| `GET /v1/files` | Bearer | Recherche les clés en base et extrait les fichiers S3 du même site |
| `POST /v1/demands/check` | Bearer | Crée un job et répond HTTP 202 |
| `GET /v1/test` | Bearer | Route de développement : `{"message":"coucou"}` |

### Envoyer une carte d’identité

```bash
curl -X POST 'http://127.0.0.1:8100/v1/upload?document_type=identity_card&fields=firstname&fields=lastname' \
  -H "Authorization: Bearer ${API_KEY}" \
  -F 'files=@recto.jpg' \
  -F 'files=@verso.jpg'
```

Réponse illustrative après filtrage :

```json
{
  "status": "success",
  "code": 200,
  "data": {
    "documentType": "identity_card",
    "lastname": "MARTIN",
    "firstname": "ALICE"
  }
}
```

Ces routes ne retournent pas le contrat de conformité des dossiers. Le type utilise ici `identity_card`, alors que l’analyse individuelle de dossier utilise `IDENTITY_CARD`. Le permis utilise `driving_license` dans l’API immédiate et `DRIVING_LICENCE` dans les dossiers.

### Extraire des fichiers référencés dans S3

```bash
curl --get 'http://127.0.0.1:8100/v1/files' \
  -H "Authorization: Bearer ${API_KEY}" \
  --data-urlencode 'document_type=vehicle_registration' \
  --data-urlencode 's3_keys=dossiers/123/carte-grise.jpg'
```

Chaque clé doit exister dans la table `file`. Les doublons sont supprimés, l’ordre demandé est conservé et les fichiers doivent appartenir au même site. Le bucket et les profils AWS sont lus depuis le site en base.

### Erreurs HTTP

Les exceptions HTTP gérées utilisent l’enveloppe `{"status":"error","code":...,"data":...}` : 401 pour un jeton absent/invalide, 400 pour un type inconnu ou des entrées refusées, 404 pour un site/fichier absent, 415 pour un document explicitement non pris en charge, 502 pour une réponse Bedrock structurée invalide. Les exceptions inattendues donnent 500 avec `Internal server error`. Les erreurs de validation FastAPI restent au format standard HTTP 422 avec `detail`.

## 4. Création et traitement d’un dossier

### Exemple de demande

Créer `demande.json` avec ce contenu fictif :

```json
{
  "demand": {
    "id": 123,
    "website": 1,
    "type": 2,
    "hosting": false,
    "attachments": {
      "piece-1": {
        "filename": "Carte grise",
        "required": true,
        "refs": [{"ref": "dossiers/123/carte-grise.pdf", "extention": "pdf"}]
      },
      "piece-2": {
        "filename": "Carte identité titulaire",
        "role": "HOLDER",
        "refs": [{"ref": "dossiers/123/identite.jpg", "extention": "jpg"}]
      }
    }
  },
  "webhookUrl": "https://exemple.invalid/webhooks/ocr"
}
```

```bash
curl -X POST 'http://127.0.0.1:8100/v1/demands/check' \
  -H "Authorization: Bearer ${API_KEY}" \
  -H 'Content-Type: application/json' \
  --data-binary @demande.json
```

L’exemple illustre le contrat ; il est incomplet pour une validation automatique du changement d’adresse. Utiliser un site, des références S3 et une URL de webhook réels pour un essai. Omettre `webhookUrl` pour ne pas envoyer de notification.

```json
{"status":"success","code":202,"data":{"jobId":456,"status":"pending"}}
```

Le champ **`extention`** conserve volontairement l’orthographe du contrat amont. `filename` sert de libellé documentaire pour le routage. Une pièce peut contenir plusieurs `refs`, analysées comme un seul document. `type` accepte aussi l’alias d’entrée `demandType`. Les rôles acceptés sont `HOLDER`, `HOST`, `GUEST`, `UNKNOWN`. `required` vaut `true` par défaut ; le code actuel peut néanmoins bloquer sur une pièce fournie en erreur même si elle est marquée facultative.

### Cycle du job

Le worker récupère au maximum `DEMAND_WORKER_BATCH_SIZE` jobs `pending`, de type dossier, par ordre de création. Dans [worker_job_repository.py](../app/repositories/worker_job_repository.py), la requête contient :

```python
.with_for_update()
```

Les jobs réservés passent à `PROCESSING` et cette transition est commitée avant l’analyse. Le verrou SQL coordonne les réservations concurrentes. Il ne déduplique pas deux jobs différents concernant le même dossier.

Après traitement, [worker.py](../app/worker.py) persiste le résultat avant le webhook :

```python
await repo.mark_done(job, result)
await session.commit()
```

Une exception du traitement provoque un rollback, puis l’enregistrement de `FAILED`. Le webhook facultatif reçoit l’enveloppe `status/code/data`, avec le résultat dans `data`, et utilise un délai de 10 secondes. Son échec est journalisé, mais l’appel à `mark_webhook_failed` reste commenté : le statut en base ne reflète donc pas cet échec.

| Statut | Valeur | Signification |
| --- | --- | --- |
| `pending` | 1 | En attente |
| `processing` | 2 | Réservé par le worker |
| `done` | 3 | Résultat produit et enregistré |
| `failed` | 4 | Exception globale de traitement |
| `done_webhook_failed` | 5 | Prévu par le modèle, non appliqué par le worker actuel |
| `failed_webhook_failed` | 6 | Prévu par le modèle, non appliqué par le worker actuel |

Le worker traite un lot puis quitte. Il faut le lancer séparément ou le planifier ; démarrer l’API ne lance pas le worker. Aucune route ne permet actuellement de consulter le résultat d’un job : il se trouve en base dans `ai_ocr_worker_job.result` et dans le webhook.

## 5. Analyse individuelle des pièces

### Routage puis analyse

[document_analysis_service.py](../app/services/document_analysis_service.py) utilise d’abord le libellé (`Carte grise`, `Cerfa 13757`, etc.). Si le libellé ne suffit pas, une classification Bedrock choisit le type. `OTHER` et `UNKNOWN` produisent une erreur de document non pris en charge. Une classification préalable n’est donc pas systématique.

Les catégories prises en charge sont :

| Catégorie | Document |
| --- | --- |
| `IDENTITY_CARD` | Carte d’identité |
| `PASSPORT` | Passeport |
| `RESIDENCE_PERMIT` | Titre de séjour |
| `DRIVING_LICENCE` | Permis de conduire |
| `VEHICLE_REGISTRATION` | Carte grise |
| `PROOF_OF_ADDRESS` | Justificatif de domicile |
| `CERFA_REGISTRATION` | Demande d’immatriculation |
| `CERFA_MANDATE` | Mandat |
| `TECHNICAL_INSPECTION` | Contrôle technique |
| `HOSTING_CERTIFICATE` | Attestation d’hébergement |
| `FAMILY_RECORD_BOOK` | Livret de famille |

Chaque catégorie sélectionne un prompt dans `app/prompts` et un modèle dans `ANALYSIS_MODELS`. Pour le permis, le libellé sert aussi à choisir le prompt selon son usage comme identité ou permis.

### Images et PDF

Pour les images, le prétraitement prépare une version originale et une version optimisée de la même page : perspective, redressement et amélioration de la lisibilité. Les deux versions sont envoyées à Bedrock avec des libellés distincts. Le rapport indique la lisibilité et les avertissements, sans remplacer les observations du modèle.

**Dans ce parcours, un PDF est envoyé directement comme document à Bedrock.** Il n’est pas rasterisé ni prétraité par OpenCV ; `imageQuality` indique `preprocessingSkipped: true`. Les anciens documents expliquant une conversion systématique PDF vers images ne décrivent pas ce chemin actuel.

### Contrat de sortie expliqué

Exemple fictif d’analyse individuelle, présent dans `attachments[id].analysis` :

```json
{
  "documentType": "PROOF_OF_ADDRESS",
  "status": "valid",
  "confidence": 0.94,
  "data": {
    "document_type": "facture",
    "issuer": "Fournisseur exemple",
    "firstname": "ALICE",
    "lastname": "MARTIN",
    "address": "12 rue Exemple, 75001 Paris",
    "issue_date": "2026-09-15"
  },
  "checks": [{
    "code": "READABILITY",
    "status": "passed",
    "reason": "Les informations utiles sont lisibles.",
    "evidence": "Nom, adresse et date visibles.",
    "pages": [1]
  }],
  "warnings": []
}
```

Le code de contrôle de cet exemple est illustratif. Les champs exacts de `data` et les contrôles dépendent du document et du prompt.

| Champ | Rôle |
| --- | --- |
| `documentType` | Type devant correspondre au schéma choisi |
| `status` | Décision individuelle : `valid`, `invalid`, `undetermined` |
| `confidence` | Score fourni par le modèle entre 0 et 1 ; pas une mesure calibrée de réussite |
| `data` | Informations extraites ; les champs supplémentaires sont conservés |
| `checks` | Contrôles détaillés : `passed`, `failed`, `undetermined`, `not_applicable` |
| `warnings` | Incertitudes ou observations |

L’extrait suivant montre la frontière entre réponse du modèle et validation technique :

```python
validated = model.model_validate(raw_response)
entry["analysis"] = validated.model_dump(mode="json", exclude_unset=True)
```

Pydantic vérifie les types, les valeurs autorisées et le discriminant du document. Il ne prouve pas l’exactitude des informations extraites et ne recalcule pas la conformité individuelle. Cette décision reste celle de Bedrock. La phase 2 reçoit une date de référence, mais pas le contexte métier complet de la demande.

### Erreurs et résumé

Une erreur sur une pièce ne stoppe pas les suivantes. La pièce reste dans `attachments`, avec `error` et éventuellement `rawResponse`, cette dernière étant une réponse **non validée**. Les diagnostics indiquent l’étape (`s3_download`, `analysis_response`, `response_structure`, etc.), le type d’exception et, pour AWS, les informations techniques disponibles.

`summary` compte `valid`, `invalid`, `undetermined` et `errors`. Une référence absente devient `missing_document`. Une erreur de structure devient `invalid_response`. Les autres exceptions deviennent `technical_error`.

## 6. Phase 3 : comparaison pour le changement d’adresse

[demand_review_service.py](../app/services/demand_review_service.py) appelle la revue globale **une fois, après toutes les analyses individuelles**, si le type vaut `2`, `"2"` ou `"CHANGE_ADDRESS"`. Pour les autres démarches, `review.status` reste `skipped` avec la raison `PHASE_3_NOT_RUN`.

La phase 3 compare les données JSON extraites ; elle ne renvoie pas les fichiers à Bedrock. Le prompt utilisé est `adress_change_conformity.txt`, dont l’orthographe est conservée.

Les comparaisons obligatoires du parcours classique relient notamment :

- la carte grise au CERFA d’immatriculation et au mandat pour le véhicule et le titulaire ;
- l’identité du titulaire à la carte grise ;
- la nouvelle adresse entre CERFA, mandat et justificatif de domicile.

Le parcours hébergé ajoute la chaîne d’identité de l’hébergeur, le lien avec le titulaire et les adresses de l’attestation d’hébergement. Le scénario est déduit de `hosting`, des rôles et des pièces. Une identité unique sans rôle est attribuée au titulaire dans le parcours classique. Les ambiguïtés et les doublons de rôle bloquent l’automatisation.

### Garde-fous et décision finale

La sortie contient `scenario`, `status`, `automaticValidationAllowed`, `checks`, `prerequisiteBlockers`, `manualReviewReasons` et `summary`. Chaque contrôle relie ses preuves à un `attachmentId`, un chemin de champ et une valeur extraite.

Python vérifie notamment que les preuves correspondent aux données originales, que les contrôles requis sont présents et étayés par les pièces attendues, et que les identifiants de dossier/contrôle sont cohérents. Les pièces manquantes, erreurs, avertissements, lectures incertaines et contrôles non résolus empêchent la validation automatique.

```python
review.automaticValidationAllowed = (
    review.status == 'COMPLIANT'
    and not review.prerequisiteBlockers
    and not review.manualReviewReasons
    and not unresolved
)
```

Ainsi, une réponse favorable du modèle ne suffit pas. La vérification Python protège le contrat et les preuves ; elle ne remplace pas toutes les comparaisons métier du modèle. Sans au moins deux rôles utiles à une comparaison, l’appel Bedrock de phase 3 est évité et une revue manuelle est demandée. Une erreur technique de phase 3 produit également `MANUAL_REVIEW_REQUIRED` plutôt qu’un accord automatique.

| Résultat | Signification |
| --- | --- |
| `COMPLIANT` | Revue globale favorable |
| `NON_COMPLIANT` | Contradiction ou non-conformité détectée |
| `MANUAL_REVIEW_REQUIRED` | Données, preuves ou contrôles insuffisants |
| `NOT_APPLICABLE` | Valeur autorisée par le schéma, notamment pour un contrôle hors périmètre |

Le verdict historique vaut `error` si une pièce est invalide, sinon `warning` en cas de pièces indéterminées, erreurs ou dossier vide, sinon `ok`. Pour le changement d’adresse, `NON_COMPLIANT` impose `error` ; l’absence de validation automatique impose au moins `warning`. Ces valeurs sont des décisions métier, indépendantes du statut SQL du job.

## 7. Configuration et lancement

### Configuration

Copier `.env.example` vers `.env`, puis adapter les valeurs sans réutiliser les identifiants fictifs.

| Variable | Usage | Valeur par défaut |
| --- | --- | --- |
| `DATABASE_URL` | Connexion MySQL ; `mysql://` est converti en `mysql+asyncmy://` | Obligatoire |
| `API_KEY` | Jeton partagé des routes protégées | Obligatoire |
| `BEDROCK_MODEL_ID` | Modèle ou profil d’inférence accessible avec les droits AWS | Obligatoire |
| `DEMAND_WORKER_BATCH_SIZE` | Nombre maximal de jobs par lancement | `1` |
| `APP_ENV` | Mode Docker ; `dev` active le rechargement | À définir dans `.env` |
| `PORT` | Port publié par Docker sur `127.0.0.1` | À définir pour le script Docker |
| `BEDROCK_READ_TIMEOUT` | Délai de lecture AWS, en secondes | `300` |
| `BEDROCK_CONVERSE_MAX_ATTEMPTS` | Tentatives applicatives de Converse, en plus du mécanisme SDK | `3` |
| `BEDROCK_RETRY_BASE_DELAY` | Base du délai de reprise, en secondes | `1` |

Les paramètres de connexion applicatifs sont lus par Pydantic depuis `.env`, mais Bedrock lit aussi directement l’environnement du processus via `os.getenv`. Les commandes ci-dessous utilisent donc `uv run --env-file .env` pour charger ces variables également.

AWS utilise la chaîne d’identifiants boto3, avec des profils S3 et Bedrock facultatifs par site. Configurer une région et des accès valides à S3/Bedrock dans l’environnement ou les profils AWS. Le nom de modèle fourni dans `.env.example` est un exemple du dépôt ; sa disponibilité n’a pas été vérifiée.

La base doit déjà fournir les tables attendues, notamment `website`, `file` et `ai_ocr_worker_job`. Le lancement FastAPI ne crée pas les tables et ne lance pas de migration.

### Exécution locale

Depuis la racine du dépôt :

```bash
uv sync --frozen
uv run --env-file .env uvicorn app.main:app --host 127.0.0.1 --port 8100 --reload
```

Documentation interactive : `/docs`. Schéma OpenAPI : `/openapi.json`.

Dans un autre terminal, pour consommer un lot de jobs :

```bash
uv run --env-file .env python -m app.worker
```

### Docker

```bash
bash docker/docker-up.sh
```

Le script impose `.env`, charge éventuellement `.env.<utilisateur>` pour les variables Compose et applique le fichier de développement si `APP_ENV=dev` dans `.env`. Le conteneur reçoit le `.env` principal via `env_file` ; le fichier utilisateur ne constitue pas un remplacement général de ses variables applicatives.

Le Dockerfile lance l’API sur le port interne 8100. Le port hôte reste lié à `127.0.0.1`. En développement, `app` et `src` sont montés et les logs utilisent `json-file`. La configuration principale utilise le pilote CloudWatch `awslogs` et monte les profils AWS en lecture seule. Le Compose ne déclare pas de service worker distinct.

Pour lancer le worker dans le conteneur existant :

```bash
docker exec "ai-ocr-$(id -un)" python -m app.worker
```

### Diagnostic d’un job

```bash
uv run --env-file .env python -m app.worker_test --job-id 456
uv run --env-file .env python -m app.worker_test --job-id 456 --phase3-debug
```

Le job doit être `pending` et de type dossier. Ce script lit la base et S3 et effectue réellement les appels Bedrock, mais ne réserve pas le job, ne persiste pas le résultat et n’envoie aucun webhook. Indiquer explicitement `--job-id` évite de dépendre de la constante locale du fichier.

Les analyses sont affichées par pièce. `--phase3-debug` ajoute les entrées et sorties complètes de phase 3. L’affichage masque les URL et certains secrets ; les données personnelles extraites restent visibles. Il ne s’agit donc pas d’un export anonymisé.

## 8. Vérifications effectuées et limites

Commande exécutée lors de cette mise à jour :

```bash
.venv/bin/python -m unittest discover -s tests -v
```

**Résultat : 54 tests exécutés, 40 réussis et 14 erreurs.** Les 18 tests de `test_address_change_phase3.py` passent, dont les tests de réservation et d’intégration worker. Ils simulent les dépendances et vérifient les comparaisons structurées, les blocages, la provenance des preuves et l’enregistrement avant webhook.

Les erreurs de la suite concernent des imports de services absents (`address_change_service`, `mandate_service`, etc.), le package historique `ocr` non importable dans cette commande, des interfaces PDF supprimées ou modifiées et une ancienne fonction attendue dans `worker_test`. La suite complète n’est donc pas verte. Aucun traitement sur des documents réels, accès AWS, test MySQL concurrent ou envoi de webhook n’a été effectué pour cette documentation.

Limites actuelles à prendre en compte :

- le healthcheck ne vérifie pas les dépendances ;
- les routes immédiates ne classifient pas automatiquement et n’exposent pas la revue de dossier ;
- la création du job vérifie le site et son bucket, mais pas toutes les références de pièces ni leur appartenance au site ;
- les plafonds de taille, de nombre de fichiers et de pages ne sont pas systématiquement contrôlés avant l’envoi ;
- la clé API est globale ; l’isolation des accès par client/site reste à compléter ;
- les appels S3, Bedrock et webhook du worker sont synchrones ; les jobs sont traités séquentiellement ;
- les jobs laissés `processing` après un arrêt brutal n’ont pas de reprise automatique ;
- les notifications webhook n’ont pas de reprise persistée ;
- une analyse individuelle en erreur peut être enregistrée dans un job `done`, avec un verdict `warning` ;
- seule la démarche changement d’adresse dispose de cette phase 3 intégrée ;
- la conformité et les extractions sur des documents réels restent à évaluer indépendamment des tests simulés.

## 9. Documentation complémentaire

La [documentation détaillée de phase 3](phase3-changement-adresse.md) décrit les contrôles comparatifs. Les [dossiers de certification](dossier-certification.md) et [extraits commentés](dossier-certification-extraits-code.md) présentent l’évolution du projet. Les comptes rendus anciens et la [documentation PDF](pretraitement-pdf.md) peuvent concerner des chemins historiques : utiliser le présent document comme référence pour l’architecture active.
