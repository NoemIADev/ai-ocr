# Benchmark AI OCR

Dans `app/worker_test.py`, modifie `JOB_START` et `JOB_END`. Les bornes sont inclusives. Mets la même valeur aux deux lignes pour sélectionner un seul job. Le worker relit les jobs `DEMAND`, quel que soit leur statut, par identifiant croissant ; il ne les met pas à jour, ne déclenche pas de webhook et continue après un échec.

Depuis l'hôte :

```bash
uv run --env-file .env python -m app.worker_test
```

Depuis le conteneur Docker, les fichiers du répertoire `benchmarks/results/` sont partagés avec l'hôte par le volume Compose.

Les tarifs utilisés par l'estimation sont centralisés dans `app/services/metrics_service.py`. L'entrée Opus 5.5 correspond au profil EU et au tarif public vérifié le 18 novembre 2026. Vérifie les prix et le profil effectif avant une nouvelle campagne ; les coûts restent `null` si la consommation ou le tarif nécessaire est inconnu. Les cache writes nécessitent les détails TTL renvoyés par Bedrock.

Une campagne est créée sous `benchmarks/results/benchmark_<début>_<fin>_<horodatage>.json`. Le fichier est remplacé atomiquement après chaque job et ne contient ni documents, ni prompts, ni réponse brute, ni données extraites.

Analyse hors ligne :

```bash
uv run python benchmarks/analyze_results.py benchmarks/results/benchmark_465_564_YYYYMMDD_HHMMSS.json
```

Aucune campagne réelle n'est exécutée automatiquement par les tests.
