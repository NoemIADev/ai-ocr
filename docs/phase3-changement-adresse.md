> Document historique du 2 octobre 2026. Le service dédié CA et son schéma ont été remplacés par la revue générique `phase3_review_service.py` et `Phase3Review`. Les rôles, scénarios et contrôles métier sont déterminés par les prompts. Voir [Phase_3_types_de_demarches.md](Phase_3_types_de_demarches.md) pour le fonctionnement actuel.

# Phase 3 : changement d’adresse

Le prompt métier existant `app/prompts/adress_change_conformity.txt` (PROD-1761,
PROD-1776) est conservé. Seule une annexe précise le contrat `document_analysis`,
les identifiants des contrôles et la provenance des preuves. Il ne concerne pas
l’assurance automobile.

## Parcours et fichiers

- `app/schemas/address_change_review.py` : schéma Pydantic strict de phase 3.
- `app/schemas/demand.py` : constante `DemandType.CHANGE_ADDRESS = 2`, type de
  démarche (`type`, alias d’entrée `demandType`), `hosting` booléen facultatif,
  `attachments[id].role` (`HOLDER`, `HOST`, `GUEST`, `UNKNOWN`) et `required`.
  Les rôles explicitement présents dans les libellés titulaire/hébergeur sont
  utilisés à défaut de rôle fourni. Une identité isolée en parcours classique
  est attribuée au titulaire. Les autres ambiguïtés bloquent la validation.
- `app/services/address_change_review_service.py` : préparation structurée,
  appel Bedrock et calcul Python de la validation automatique.
- `app/services/demand_review_service.py` : appelle la phase 3 une seule fois,
  après `review_documents`, pour `type=2` (également `"2"` ou `"CHANGE_ADDRESS"`).
  Les autres démarches conservent leur revue désactivée et leur verdict.
- `app/services/document_analysis_service.py` : routage, préparation des fichiers,
  analyse individuelle et validation des contrats de sortie.
- `app/worker.py` : résultat conservé dans `job.result` et persisté avant l’unique
  envoi webhook. L’échec du traitement est également persisté.
- `app/repositories/worker_job_repository.py` : réservation des jobs sous verrou
  SQL et commit de PROCESSING, pour éviter leur sélection concurrente.
- `app/worker_test.py` : même service métier, affichage des événements, aucun
  commit ni webhook. Utiliser `--job-id` pour sélectionner explicitement le job.
- `tests/test_address_change_phase3.py` : tests ciblés avec services simulés.

Le résultat se trouve dans `result["review"]`, `job.result["review"]` et
`body["data"]["review"]` dans le webhook existant. Le verdict reste `ok`, `warning`
ou `error`. Les analyses individuelles et leur résumé sont conservés.

Les pièces attendues viennent des pièces déclarées dans le payload et des rôles
obligatoires définis par le prompt. Une pièce entièrement omise du payload est
repérée lorsqu’un rôle requis manque. Toutes les pièces fournies restent visibles,
y compris les pièces en erreur. Les doublons d’un rôle, les avertissements de
phase 2 et les lectures incertaines bloquent conservativement l’automatisation.
L’exception JDD au nom du titulaire ne retire aucun blocage de phase 2.

La validation Python exige les contrôles obligatoires, des preuves avec identifiants,
champs et valeurs retrouvés dans les extractions, une phase 3 conforme et aucun
blocage. Une réponse vide, invalide, incomplète ou une erreur technique entraîne
une revue manuelle. Sans comparaison indépendante possible, Bedrock est évité.

## Exécution manuelle

Depuis la racine, avec les accès de lecture à la base/S3 et la configuration Bedrock :

```bash
.venv/bin/python -m app.worker_test --job-id 468
.venv/bin/python -m app.worker_test --job-id 468 --phase3-debug
```

Le job doit être PENDING. Ces commandes exécutent réellement les analyses Bedrock,
mais n’écrivent pas le job et n’envoient pas de webhook. Elles n’ont pas été lancées
pendant cette intégration. `--phase3-debug` affiche les entrées et la sortie
complètes, indentées, en UTF-8 (`ensure_ascii=False`), sans troncature. Les URL et
les champs de secrets sont masqués. Les données personnelles OCR restent visibles
uniquement dans cet affichage de test ; les logs de phase 3 en production se
limitent aux identifiants techniques, statuts et codes de diagnostic.

## Vérifications

```bash
.venv/bin/python -m unittest discover -s tests -p 'test_address_change_phase3.py' -v
.venv/bin/python -m unittest discover -s tests -v
```

Vérification du 2 octobre 2026 : les 18 tests ciblés passent. La suite complète
exécute 54 tests : 40 réussites et 14 erreurs décrites ci-dessous.
Ces résultats ont été obtenus avec les commandes unittest ci-dessus.

Les tests ciblés simulent les réponses métier de Bedrock : classique, hébergement,
immatriculation et identité contradictoires, JDD incorrect, complément d’adresse
absent, manuscrit illisible, pièces absentes/en erreur, timeout/JSON invalide,
hors périmètre, exception JDD au nom du titulaire et appel unique. Ils vérifient
l’intégration et les garde-fous ; ils ne prouvent pas que le modèle appliquera
correctement le prompt à de vrais documents. Les tests worker simulent aussi SQL,
S3 et HTTP ; aucun webhook ni accès Bedrock réel n’a été exécuté.

La suite complète présente 14 erreurs : anciens modules/services absents,
interfaces PDF obsolètes, ancienne fonction de `worker_test` et import du package
`ocr`. La documentation ne corrige pas ces tests. Voir la
[documentation de version](etat-actuel-app.md) pour le périmètre actif.

À vérifier sur un environnement d’essai : les noms effectifs des champs amont de
contexte d’hébergement/rôles, les extractions réelles et chemins des preuves,
l’application des exceptions métier par le modèle, la persistance et le verrou
SQL sous concurrence. La réservation empêche deux workers de sélectionner le même
job, mais ne déduplique pas deux jobs distincts d’un même dossier. Une stratégie de
reprise des jobs PROCESSING après arrêt brutal reste à définir ; ne pas relancer
ces jobs automatiquement sans traiter la question des effets déjà réalisés.
