# Lancer AI OCR sur un serveur distant

Cette procédure suppose que le dépôt est déjà cloné sur le serveur.

## Prérequis

- Docker avec le plugin Docker Compose ;
- un accès à la base MySQL utilisée par le service ;
- des identifiants AWS configurés dans `~/.aws` avec les droits nécessaires
  pour Amazon S3 et Bedrock.

## Premier lancement

Se connecter au serveur puis se placer à la racine du projet :

```bash
ssh utilisateur@serveur
cd /chemin/vers/ai-ocr
```


Lancer ensuite le service :

```bash
./docker_test/docker-up.sh
```


Pour redémarrer sans reconstruire l'image :

```bash
docker restart "ai-ocr-$(id -un)"
```

Pour arrêter le service :

```bash
docker compose \
  --project-name "ai-ocr-$(id -un)" \
  --env-file .env \
  -f docker/docker-compose.yml \
  down
```


Pour lancer le worker seul : 

```bash 
PYTHONPATH=src uv run --env-file .env python -m app.worker_test
``` 