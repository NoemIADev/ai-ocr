# Prétraitement des PDF

`ImagePreprocessor.preprocess_document(content)` accepte les octets d'une image
ou d'un PDF et retourne une liste de `PreprocessingResult`, dans l'ordre des
pages. Les méthodes historiques prenant une image Pillow restent disponibles.

```python
from pathlib import Path
from app.services.image_preprocessor import ImagePreprocessor

reports = ImagePreprocessor(pdf_dpi=200).preprocess_document(
    Path("document.pdf").read_bytes()
)
for page_number, report in enumerate(reports, start=1):
    report.processed.save(f"page-{page_number}.jpg")
```

Le rendu utilise [pypdfium2](https://pypdfium2.readthedocs.io/en/stable/python_api.html),
avec une résolution cible de 200 DPI et une dimension maximale de 4096 pixels.
Le résultat `original` est une image de la page PDF avant amélioration ; le PDF
source reste dans S3. Le recadrage par détection de perspective est désactivé
sur les PDF pour conserver la page entière. Redressement, contraste, netteté et
mesures de qualité restent appliqués. Les scores mesurent le rendu de la page,
pas l'authenticité du document.

Le worker de test utilise ce parcours pour la carte grise, l'identité, le
contrôle technique et le justificatif de domicile. Les méthodes Bedrock
`analyse_document`, `analyse_from_s3` et `analyse_carte_grise_from_s3` le prennent
aussi en charge. Les méthodes d'extraction simple `extract*` conservent leur
parcours actuel sans prétraitement.

Chaque page est envoyée avec sa version originale et sa version OCR, avec son
numéro de fichier et de page. Le prompt précise de ne pas compter ces versions
comme deux pages. Le plafond est de 10 pages par analyse, fichiers cumulés,
pour respecter les [20 images par message Converse](https://docs.aws.amazon.com/bedrock/latest/APIReference/API_runtime_Message.html).
Les fichiers trop longs sont refusés explicitement, jamais tronqués. Les PDF
illisibles ou nécessitant un mot de passe sont également refusés.

La dépendance est déclarée dans `pyproject.toml` et verrouillée dans `uv.lock`.
En local : `uv sync --frozen`. Pour Docker, reconstruire l'image pour installer
la nouvelle dépendance avant de relancer le worker.

Validation locale :

```sh
PYTHONPATH=src .venv/bin/python -m unittest discover -s tests -q
```
