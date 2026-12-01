# AI-OCR — architecture C4

## C1 — Contexte système

```mermaid
flowchart TB
    Client["Application métier BCG · système externe"]
    OCR["AI-OCR · système étudié"]
    S3["Amazon S3 · stockage des pièces"]
    Bedrock["Amazon Bedrock · modèles d’IA"]
    Client -->|"Soumet un dossier et reçoit un identifiant de job"| OCR
    OCR -->|"Télécharge les pièces référencées"| S3
    OCR -->|"Classe, extrait et demande une revue de conformité"| Bedrock
```

L’API reçoit les dossiers de carte grise. Le worker analyse les pièces et produit une décision de conformité structurée lors d’une exécution séparée.

## C2 — Conteneurs et dépendances

```mermaid
flowchart TB
    Client["Application métier BCG"]
    S3["Amazon S3"]
    Bedrock["Amazon Bedrock"]

    subgraph AI["AI-OCR"]
        API["API FastAPI · app.main"]
        Worker["Worker Python · app.worker ou app.worker_test"]
    end

    DB[("MySQL · sites, références de fichiers et jobs")]
    Client -->|"POST /v1/demands/check → HTTP 202 et jobId"| API
    API -->|"Écrit le job PENDING et lit la configuration du site"| DB
    Worker -->|"Lit les jobs PENDING de type DEMAND et le site"| DB
    Worker -->|"Télécharge les pièces"| S3
    Worker -->|"Appelle le modèle pour les phases 1 à 3"| Bedrock
    API -->|"Récupère les pièces pour GET /v1/files"| S3
    API -->|"Appelle le modèle pour l’OCR immédiat"| Bedrock
```

- **API dossier** — `POST /v1/demands/check` crée le job. Le HTTP 202 confirme sa mise en attente. Le worker se lance séparément.
- **Worker** — `app.worker` lit un lot de jobs. `app.worker_test --job-id …` cible un job et affiche les résultats détaillés. Dans le mode courant, le job reste PENDING après traitement et peut être relu au prochain lancement.
- **OCR immédiat** — `POST /v1/upload` et `GET /v1/files` exécutent le processeur du type imposé par le client et répondent directement. Ce parcours fonctionne sans job dossier ni phase 3.
- **MySQL** — le worker relit la configuration du site pour sélectionner le bucket S3 et les profils AWS. Le dossier analysé vient du payload du job.

## C3 — Composants du worker dossier

```mermaid
flowchart TB
    subgraph W["Worker Python"]
        Entry["Entrée worker · sélection SQL et validation du job"]
        Review["Orchestration dossier · demand_review_service"]
        Documents["Analyse des pièces · document_analysis_service"]
        Route["Sélection de la démarche · phase3_prompt_selector"]
        Phase3["Revue de conformité · phase3_review_service"]
        Output["Projection du résultat · webhook_payload_service"]
        AWS["Accès aux modèles · bedrock_service"]

        Entry -->|"Appelle review()"| Review
        Review -->|"Lance les phases 1 et 2"| Documents
        Review -->|"Résout la route et le prompt"| Route
        Review -->|"Transmet le contexte et les analyses en JSON"| Phase3
        Documents -->|"Classification et extraction multimodales"| AWS
        Phase3 -->|"Revue du dossier à partir du JSON"| AWS
        Entry -->|"Construit l’enveloppe à partir du résultat"| Output
    end
    Documents -->|"Télécharge via s3_service"| S3["Amazon S3"]
    AWS -->|"Envoie les requêtes au modèle"| Bedrock["Amazon Bedrock"]
```

| Phase | Responsabilité | Sortie |
|---|---|---|
| **1 · Classification** | Python récupère les pièces et prépare les fichiers. Bedrock identifie le type d’après le contenu. | Catégorie détectée, utilisable même si la pièce a été déposée dans le mauvais bloc. |
| **2 · Extraction** | Le type détecté choisit l’analyse spécialisée. Python valide la structure et applique les contrôles locaux prévus. | Données, statut, résumé et diagnostics par pièce. |
| **3 · Conformité** | Le sélecteur choisit le prompt CT, CA, CSA ou VC si la démarche et les garde-fous le permettent. Bedrock compare les données du dossier à partir du JSON. Python valide le contrat `Phase3Review` et applique les garde-fous codés. | `review.status`, `review.summary` et détails des contrôles. Une revue non exécutée ou invalide bascule vers `MANUAL_REVIEW_REQUIRED`. |

### Revue de conformité du CSA

Le dossier comporte trois pièces attendues **(carte grise, mandat et pièce d’identité du titulaire)**. Les pièces renseignées passent par l’analyse documentaire commune. En phase 3, la route `CSA` sélectionne le prompt `administrative_situation_conformity.txt`.

Le prompt demande de rechercher les pièces dans l’ensemble du dossier et de comparer l’identité lue sur le mandat à celle lue sur la pièce d’identité. Il accepte une carte grise barrée ou au nom d’une autre personne, sous réserve qu’elle soit lisible. Pour un dossier conforme, il demande de citer séparément les deux identités lues dans le résumé. Le schéma Python exige un résumé non vide.

### Où s’arrête le traitement aujourd’hui

| Signal | Ce qu’il représente |
|---|---|
| HTTP 202 | Réponse de l’API après création du job. |
| `PENDING` | État SQL du job. Le worker le laisse à `PENDING` après le traitement. |
| `data.review.status` | Verdict métier du dossier dans la projection webhook. |
| `status/code` | Résultat technique dans l’enveloppe construite en mémoire. |
| `data.review.summary` | Résumé de la revue, conservé dans l’enveloppe même si le dossier est conforme. |

Le worker construit l’enveloppe webhook en mémoire. L’envoi HTTP du webhook et la persistance du résultat sont inactifs.
