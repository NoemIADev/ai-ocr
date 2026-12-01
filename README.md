# AI OCR — analyse de documents administratifs

Service Python/FastAPI utilisant Amazon Bedrock pour extraire des données et analyser des dossiers dont les pièces sont stockées dans S3.

La version actuelle utilise **`app.main:app`**. Le dépôt conserve aussi `src/ocr` et `manon`, mais ces répertoires ne sont pas les points d’entrée du conteneur principal. La version du paquet est `0.1.0` et celle déclarée par l’API est `1.0.0`.

Deux parcours sont disponibles :

- **OCR immédiat** : extraction pour carte d’identité, carte grise, permis de conduire et justificatif de domicile ; le client indique le type.
- **Dossier asynchrone** : création d’un job, analyse individuelle des pièces, comparaison entre documents pour le changement d’adresse, persistance en base et webhook facultatif.

La [documentation de la version actuelle](docs/etat-actuel-app.md) détaille l’architecture, les extraits de code expliqués, les contrats JSON, les appels API, le lancement et les limites constatées.

## Démarrage local

Python 3.12 ou supérieur, `uv`, une base MySQL existante et des accès AWS S3/Bedrock sont nécessaires.

```bash
cp .env.example .env
# Adapter .env et choisir un BEDROCK_MODEL_ID accessible avec vos droits AWS.
uv sync --frozen
uv run --env-file .env uvicorn app.main:app --host 127.0.0.1 --port 8100 --reload
```

Swagger : `http://127.0.0.1:8100/docs`. Les routes OCR et dossiers demandent `Authorization: Bearer <API_KEY>`.

Le worker est un processus séparé, qui traite un lot puis s’arrête :

```bash
uv run --env-file .env python -m app.worker
```

## Documentation complémentaire

- [Comparaison des pièces pour le changement d’adresse](docs/phase3-changement-adresse.md)
- [Dossier de certification](docs/dossier-certification.md)
- [Extraits de code du dossier de certification](docs/dossier-certification-extraits-code.md)
- [Guide de serveur distant](docs/lancement-serveur-distant.md)

Les dossiers de certification et les anciens comptes rendus décrivent des étapes du projet. Pour le comportement actuel, consulter en priorité la documentation de version.

## Publication publique

Ce d?p?t publie une copie du code avec un historique ind?pendant. Les fichiers de configuration secrets (`.env`, identifiants AWS), captures OCR contenant des donn?es personnelles, archives et configurations de d?ploiement internes sont exclus. Les tests utilisent des r?ponses simul?es ; le service n?cessite vos propres acc?s AWS et MySQL.
