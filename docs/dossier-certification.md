# Dossier de présentation — Projet AI OCR

## 1. Résumé du projet

Le projet AI OCR est une application backend qui analyse automatiquement des
documents administratifs à partir d’une image. Son rôle ne se limite pas à
reconnaître du texte : l’application prépare l’image, identifie le document,
contrôle sa conformité et retourne les informations utiles sous forme de JSON.

Le projet répond à un besoin métier concret : réduire la saisie manuelle,
accélérer la vérification des dossiers et détecter rapidement les documents
incomplets ou difficilement lisibles.

Le certificat d’immatriculation français constitue le cas d’usage le plus
abouti. L’architecture a néanmoins été pensée pour accueillir d’autres
documents, comme la carte d’identité et le permis de conduire.

## 2. Contexte et problématique

Les documents reçus par une application métier ne sont pas toujours des scans
parfaits. Il peut s’agir de photos prises avec un téléphone, avec :

- une mauvaise orientation ;
- une perspective déformée ;
- un cadrage approximatif ;
- un manque de lumière ou de contraste ;
- du flou ;
- des annotations, tampons ou signatures ;
- des champs absents ou illisibles.

Un OCR classique peut retourner du texte, mais il ne suffit pas pour répondre
aux questions métier : quel document a été envoyé, est-il conforme, quelles
informations sont fiables et quels champs sont manquants ?

La solution développée associe donc traitement d’image et intelligence
artificielle multimodale.

## 3. Objectifs

### Objectif principal

Construire un service capable de transformer un document image en une réponse
structurée, traçable et directement exploitable par une autre application.

### Objectifs techniques

- exposer les traitements à travers une API REST sécurisée ;
- récupérer les documents envoyés directement ou stockés dans Amazon S3 ;
- améliorer la lisibilité des images avant l’analyse ;
- mesurer objectivement la qualité de l’image ;
- utiliser Claude via Amazon Bedrock pour comprendre le document ;
- imposer une sortie JSON stable grâce au `tool use` de Bedrock ;
- gérer des traitements asynchrones par lots ;
- envoyer le résultat à l’application cliente par webhook ;
- préparer une architecture extensible à plusieurs types de documents ;
- conteneuriser l’application pour faciliter son installation.

## 4. Périmètre fonctionnel réalisé

Les fonctionnalités suivantes sont présentes dans le dépôt :

- API FastAPI avec documentation OpenAPI automatique ;
- authentification des routes métier par clé d’API ;
- route de santé `GET /v1/health` ;
- dépôt direct de plusieurs fichiers par `POST /v1/upload` ;
- récupération de références de fichiers avec `GET /v1/files` ;
- création d’une demande asynchrone avec `POST /v1/demands/check` ;
- modèles SQLAlchemy pour les sites, demandes, fichiers et jobs ;
- accès asynchrone à MySQL ;
- téléchargement d’objets depuis Amazon S3 ;
- worker chargé de récupérer les jobs en attente ;
- historique des changements d’état d’un job ;
- envoi du résultat à une URL de webhook ;
- prétraitement et évaluation de la qualité des images ;
- appel multimodal à Claude par Amazon Bedrock ;
- réponse structurée regroupant classification, conformité et extraction ;
- prompt détaillé pour le certificat d’immatriculation ;
- environnement Docker et gestion des dépendances avec `uv`.

Certaines de ces fonctions appartiennent encore au socle `src/ocr`, tandis que
les développements OCR les plus récents se trouvent dans `app`.

## 5. Architecture

### 5.1 Vue générale

```text
┌──────────────────────┐
│ Application cliente  │
└──────────┬───────────┘
           │ HTTP + clé API
           ▼
┌──────────────────────┐
│      FastAPI         │
│ upload / S3 / demand │
└───────┬──────┬───────┘
        │      │
        │      └──────────────┐
        ▼                     ▼
┌──────────────┐       ┌──────────────┐
│ MySQL        │       │ Amazon S3    │
│ métadonnées  │       │ fichiers     │
│ et jobs      │       │ sources      │
└──────┬───────┘       └──────┬───────┘
       │                       │
       ▼                       ▼
┌──────────────────────────────────────┐
│ Worker / orchestration               │
│ récupération et traitement du job    │
└──────────────────┬───────────────────┘
                   ▼
┌──────────────────────────────────────┐
│ Prétraitement Pillow / OpenCV         │
│ original + image OCR + rapport qualité│
└──────────────────┬───────────────────┘
                   ▼
┌──────────────────────────────────────┐
│ Amazon Bedrock / Claude              │
│ classification, conformité, données  │
└──────────────────┬───────────────────┘
                   ▼
┌──────────────────────────────────────┐
│ JSON structuré puis réponse/webhook   │
└──────────────────────────────────────┘
```

### 5.2 Organisation des dossiers

| Chemin | Responsabilité |
| --- | --- |
| `app/main.py` | création de l’application FastAPI et gestion globale des erreurs |
| `app/api` | routes HTTP OCR et demandes |
| `app/services` | Bedrock, S3, prétraitement d’image et chargement des prompts |
| `app/processors` | spécialisation du traitement par type de document |
| `app/models` | modèles de données SQLAlchemy |
| `app/prompts` | instructions envoyées au modèle d’IA |
| `app/worker.py` | traitement asynchrone et notification par webhook |
| `src/ocr` | implémentation historique encore utilisée par plusieurs imports |
| `tests` | tests automatisés du prétraitement et de la taille des images |
| `docker` | image et orchestration Docker de l’application |
| `docker_test` | environnement dédié aux essais du worker |
| `docs` | comptes rendus et résultats de validation |

### 5.3 Rôle des couches

**API.** Elle valide les entrées, applique l’authentification, sélectionne le
processeur et transforme les erreurs métier en réponses HTTP.

**Services.** Ils encapsulent les dépendances externes et les opérations
techniques : S3, Bedrock, prompts et traitement d’image.

**Processeurs.** Ils définissent la logique propre à un document. Le socle
historique contient des processeurs pour la carte d’identité, le permis de
conduire et le certificat d’immatriculation.

**Repositories.** Ils centralisent les requêtes SQL et isolent la logique de
persistance.

**Worker.** Il permet de ne pas bloquer une requête HTTP pendant une analyse
longue. Il prend un lot de jobs en attente, lance le traitement et notifie le
client.

## 6. Description détaillée du code

### 6.1 Point d’entrée FastAPI

`app/main.py` construit l’API `Document AI API`, monte les routeurs et fournit
une route de santé. Deux gestionnaires d’exception uniformisent les réponses :

- les erreurs HTTP conservent leur code et leur message ;
- les erreurs imprévues sont journalisées côté serveur sans divulguer de détail
  sensible au client.

### 6.2 Routes OCR

`app/api/ocr_routes.py` propose deux modes :

1. `POST /v1/upload` lit les fichiers reçus directement ;
2. `GET /v1/files` retrouve les fichiers en base, vérifie qu’ils appartiennent
   au même site puis les récupère dans le bucket S3 associé.

Le traitement synchrone étant coûteux, il est exécuté dans un threadpool afin de
ne pas bloquer la boucle asynchrone de FastAPI.

### 6.3 Prétraitement d’image

`app/services/image_preprocessor.py` produit un objet `PreprocessingResult`
contenant :

- l’image originale normalisée en RGB ;
- l’image optimisée pour l’OCR ;
- le rapport `ImageQuality` ;
- l’indication qu’un contour de document a été détecté ou non.

Le pipeline applique les opérations suivantes :

1. correction de l’orientation EXIF ;
2. détection du plus grand contour quadrilatère ;
3. correction de perspective ;
4. redressement d’une inclinaison légère ;
5. calcul du flou avec la variance du Laplacien ;
6. calcul de la luminosité moyenne ;
7. calcul du contraste par écart-type ;
8. conversion en niveaux de gris ;
9. redimensionnement dans une limite de 4096 pixels ;
10. amélioration locale du contraste avec CLAHE ;
11. léger renforcement des contours des caractères.

Les avertissements possibles sont `image_blurry`, `image_too_dark`,
`image_too_bright` et `contrast_too_low`.

### 6.4 Respect des contraintes Bedrock

Une image envoyée à Bedrock doit rester sous la limite prévue par l’API. La
méthode `to_bounded_jpeg_bytes()` :

1. convertit l’image en RGB ;
2. essaie plusieurs qualités JPEG ;
3. réduit progressivement les dimensions si la compression ne suffit pas ;
4. garantit un contenu inférieur ou égal à 5 000 000 octets.

Cette correction évite le rejet des images volumineuses par Bedrock.

### 6.5 Analyse avec Claude

`app/services/bedrock_service.py` utilise la chaîne d’identification native de
`boto3`. Le modèle est fourni par `BEDROCK_MODEL_ID`.

Pour une analyse, Claude reçoit :

- l’image originale, utile pour examiner la conformité réelle ;
- l’image prétraitée, optimisée pour la lecture ;
- les mesures de qualité ;
- un prompt système spécialisé.

Le service impose l’utilisation de l’outil `document_analysis`. Cette approche
évite une réponse libre difficile à exploiter et exige les propriétés suivantes :

```json
{
  "documentType": "string",
  "confidence": 0.0,
  "isConform": true,
  "nonConformities": [],
  "missingFields": [],
  "extractedData": {}
}
```

Le service ajoute ensuite `imageQuality` et, pour un fichier S3, sa clé source.

### 6.6 Worker et statuts

Une demande créée par l’API est enregistrée comme job. Les statuts prévus sont :

```text
pending → processing → done
                     └→ failed

done   → done_webhook_failed
failed → failed_webhook_failed
```

Le worker récupère un nombre configurable de jobs, retrouve la configuration S3
du site, traite la demande puis envoie un webhook. L’historique des transitions
est conservé dans `status_life`.

La persistance atomique des résultats, le verrouillage concurrent et les
nouvelles tentatives sont encore à finaliser.

### 6.7 Base de données

SQLAlchemy est configuré en mode asynchrone avec le pilote `asyncmy`. Les
principales entités sont :

- `Website` : configuration d’un site et de son stockage ;
- `Demand` : dossier à contrôler ;
- `File` : fichier lié à une demande et référencé dans S3 ;
- `WorkerJob` : traitement différé, résultat, erreur et historique de statut.

## 7. Évolution du projet depuis le début

### Phase 1 — création du socle

Le projet a débuté en juin 2026 avec :

- la structure Python ;
- l’API FastAPI ;
- l’authentification ;
- les premiers processeurs de documents ;
- les modèles et repositories SQLAlchemy ;
- l’intégration S3 ;
- Docker et la gestion des variables d’environnement.

### Phase 2 — intégration de Claude

Le moteur d’analyse initial a été remplacé par Claude via Amazon Bedrock. Les
prompts et la lecture des réponses ont été adaptés à un modèle multimodal.

### Phase 3 — gestion des demandes

Une route de vérification des demandes a été ajoutée, puis le traitement a été
déplacé dans un worker. Les jobs, statuts, webhooks et réponses en `camelCase`
ont été introduits et harmonisés.

### Phase 4 — refonte de l’architecture OCR

Un nouveau dossier `app` a été créé pour repartir sur une organisation plus
claire. Le prétraitement avancé a été développé avec Pillow, NumPy et OpenCV.
Bedrock a été raccordé à S3 et la sortie a été structurée autour de trois
fonctions métier : classification, conformité et extraction.

### Phase 5 — stabilisation

Les dernières corrections ont porté sur :

- les imports et le raccordement des travaux réalisés en parallèle ;
- les journaux du worker ;
- la compatibilité des versions de NumPy et OpenCV ;
- le Dockerfile, désormais aligné sur le dossier `app` ;
- la taille maximale des images envoyées à Bedrock ;
- les tests du worker et du prétraitement.

## 8. Bugs rencontrés et réparations

| Problème | Cause | Réparation apportée |
| --- | --- | --- |
| Images rejetées par Bedrock | fichiers JPEG supérieurs à la limite de l’API | compression à plusieurs niveaux puis réduction progressive des dimensions |
| Mauvaise lecture de photos | orientation, perspective, inclinaison ou contraste insuffisant | orientation EXIF, recadrage, transformation de perspective, redressement et CLAHE |
| Incompatibilité de dépendances | versions de NumPy et OpenCV non alignées | mise à jour des contraintes et du fichier `uv.lock` |
| Docker non aligné sur la refonte | l’image lançait l’ancienne arborescence | copie et démarrage du package `app` dans le Dockerfile |
| Réponses API hétérogènes | formats différents selon les routes | enveloppe commune `status`, `code`, `data` et adoption du `camelCase` |
| Erreurs internes peu traçables | absence de journalisation globale | gestionnaire FastAPI journalisant la méthode, la route et la pile d’erreur |
| Réponse IA difficile à parser | sortie textuelle libre du modèle | outil Bedrock obligatoire avec schéma JSON |
| Fichier S3 vide ou invalide | aucune validation avant ouverture | exceptions métier `UnsupportedDocumentError` et code HTTP 415 |
| Réponse Bedrock incomplète | absence de bloc `document_analysis` | validation et exception `InvalidBedrockResponseError`, traduite en HTTP 502 |
| Traitement HTTP potentiellement bloquant | appels OCR synchrones dans une API asynchrone | exécution des processeurs dans le threadpool Starlette |
| Collision des conteneurs de développement | nom de conteneur identique pour tous | nom paramétré avec l’utilisateur et port défini par environnement |

## 9. Tests et résultats

### Tests automatisés

La commande utilisée est :

```bash
.venv/bin/python -m unittest discover -s tests -v
```

Les quatre tests présents valident :

- la limite de dimension de l’image traitée ;
- le facteur d’agrandissement des petites images ;
- le respect de la taille maximale Bedrock ;
- la conservation des dimensions quand l’image est déjà acceptable.

État vérifié le 4 août 2026 : **4 tests exécutés, 4 réussis**.

La compilation statique des modules `app` et `src/ocr` a également réussi avec
`compileall`.

### Essai sur un document

Un test du worker avec une carte grise réelle a retourné :

- le bon type de document ;
- une confiance de `0,72` ;
- un verdict non conforme ;
- la détection d’une image floue avec un score de `24,79` ;
- plusieurs anomalies visuelles ;
- les champs manquants ;
- les informations du véhicule, du titulaire et du certificat.

Ce résultat est conservé dans `docs/worker_test_result.md`. Il démontre que le
modèle peut combiner les mesures produites par OpenCV et l’analyse visuelle du
document.

## 10. Sécurité et protection des données

Les documents administratifs contiennent des données personnelles. Les mesures
déjà intégrées ou prévues sont :

- authentification par clé d’API ;
- credentials AWS fournis par la configuration du serveur et non inscrits dans
  le code ;
- montage en lecture seule du profil AWS dans Docker ;
- non-divulgation du détail des erreurs internes dans les réponses HTTP ;
- association des fichiers S3 au site propriétaire ;
- conservation de la source pour assurer la traçabilité.

Avant une mise en production, il faudra compléter la validation des fichiers,
éviter les données personnelles dans les logs, limiter les URLs de webhook et
définir les durées de conservation.

## 11. Limites actuelles

Le dépôt représente un prototype avancé et une migration technique, pas encore
une version de production entièrement stabilisée :

- `app` contient encore des imports `ocr.*` vers `src/ocr` ;
- certains processeurs du nouveau dossier sont des squelettes ;
- la classification automatique générique reste à implémenter ;
- le flux `review` contient encore des fonctions métier non implémentées ;
- les commits transactionnels du worker sont temporairement désactivés ;
- le verrouillage des jobs et la stratégie de nouvelle tentative manquent ;
- les PDF et documents multipages ne sont pas pris en charge ;
- les contrôles MIME, taille et nombre de fichiers doivent être renforcés ;
- seul le prompt carte grise est réellement détaillé ;
- les schémas Pydantic par type de document restent à finaliser ;
- la route de développement `/v1/test` devra être supprimée ;
- les seuils de qualité devront être calibrés sur un jeu de documents anonymisés.

Le code actuel de `BedrockService._open_image()` utilise `io.BytesIO` : l’import
`io` doit être vérifié dans la version destinée au déploiement afin d’éviter une
erreur lors de l’ouverture d’un fichier S3.

## 12. Améliorations proposées

### Priorité haute

1. terminer la migration de `src/ocr` vers `app` ;
2. supprimer les doublons et uniformiser tous les imports ;
3. réactiver les transactions du worker avec verrouillage des jobs ;
4. implémenter les contrôles métier de `demand_review_service` ;
5. ajouter des tests d’intégration API, S3, base et Bedrock simulé ;
6. corriger les dernières anomalies d’import et supprimer la route de test.

### Priorité moyenne

1. ajouter les PDF et les documents multipages ;
2. créer un classifieur automatique avant le choix du processeur ;
3. valider chaque sortie avec un schéma Pydantic spécialisé ;
4. ajouter une politique de reprise avec délai progressif ;
5. séparer la reprise d’un webhook de la reprise complète de l’OCR ;
6. ajouter des métriques de durée, taux d’erreur et confiance moyenne.

### Évolution métier

1. enrichir les règles de conformité de la carte grise ;
2. finaliser la carte d’identité et le permis de conduire ;
3. créer une interface de validation humaine pour les faibles confiances ;
4. mesurer la précision sur un jeu de test anonymisé ;
5. permettre la correction contrôlée des résultats avant validation.

## 13. Compétences mobilisées

Ce projet a permis de mettre en œuvre :

- conception d’une API REST ;
- programmation Python synchrone et asynchrone ;
- validation des données avec Pydantic ;
- modélisation et accès à une base relationnelle ;
- architecture en couches ;
- intégration de services AWS ;
- utilisation d’un modèle multimodal ;
- conception de prompts et de sorties structurées ;
- traitement d’image avec OpenCV ;
- conteneurisation Docker ;
- débogage de dépendances et de configuration ;
- tests automatisés ;
- journalisation, gestion d’erreurs et réflexion sur la sécurité ;
- travail collaboratif, fusion et migration de plusieurs bases de code.

## 14. Conclusion

AI OCR démontre la réalisation d’une chaîne complète allant de la réception d’un
document à une décision métier structurée. Le principal apport du projet est
l’association de deux approches complémentaires :

- OpenCV améliore l’image et produit des mesures objectives ;
- Claude comprend le contenu, évalue la conformité et extrait les données.

Le prototype a déjà validé le traitement d’un certificat d’immatriculation et la
gestion des contraintes techniques de Bedrock. La prochaine étape consiste
surtout à terminer la migration vers `app`, sécuriser le worker et augmenter la
couverture de tests pour obtenir une version déployable en production.

