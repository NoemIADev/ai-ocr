# Présentation technique avec extraits de code — AI OCR

## Introduction

Ce document complète le dossier principal de certification. Il présente les
parties les plus pertinentes du code source et explique ce qu’elles apportent au
projet.

Les extraits ont volontairement été raccourcis pour faciliter une présentation
orale. Le code complet reste disponible dans les fichiers indiqués.

Le dépôt contient actuellement :

- le socle historique sous `src/ocr` ;
- la nouvelle architecture sous `app` ;
- une migration progressive de l’ancien socle vers la nouvelle structure.

## 1. Création de l’API FastAPI

Fichier source : `app/main.py`

```python
app = FastAPI(
    title="Document AI API",
    version="1.0.0",
    description="API d'analyse et d'extraction de données de documents.",
)

app.include_router(ocr_router)
app.include_router(demand_router)


@app.get("/v1/health", tags=["health"])
async def health() -> dict[str, str]:
    return {"status": "ok"}
```

### Explication

FastAPI constitue le point d’entrée de l’application. Les fonctionnalités sont
séparées dans plusieurs routeurs :

- `ocr_router` pour l’analyse directe des documents ;
- `demand_router` pour les traitements asynchrones ;
- `/health` pour vérifier que le service HTTP répond.

Cette séparation évite de placer toute la logique dans un seul fichier et
facilite l’évolution du projet.

### Compétence démontrée

Conception d’une API REST modulaire avec Python et FastAPI.

## 2. Sécurisation par clé d’API

Fichier source : `src/ocr/api/auth.py`

```python
_bearer = HTTPBearer()


def require_api_key(
    credentials: HTTPAuthorizationCredentials = Security(_bearer),
) -> None:
    if credentials.credentials != settings.API_KEY:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid token",
        )
```

La dépendance est appliquée aux routeurs métier :

```python
router = APIRouter(
    prefix="/v1",
    tags=["ocr"],
    dependencies=[Depends(require_api_key)],
)
```

### Explication

Le client doit fournir un jeton Bearer identique à la variable d’environnement
`API_KEY`. En cas d’échec, l’API retourne le code HTTP `401 Unauthorized`.

La clé n’est pas écrite directement dans le code. Elle est chargée depuis
l’environnement, ce qui permet d’utiliser une valeur différente en
développement, en test et en production.

### Compétence démontrée

Mise en place d’un premier niveau d’authentification et gestion sécurisée de la
configuration.

## 3. Traitement d’un fichier envoyé à l’API

Fichier source : `app/api/ocr_routes.py`

```python
@router.post("/upload")
async def ocr_upload(
    document_type: Annotated[str, Query()],
    files: list[UploadFile],
    fields: Annotated[list[str] | None, Query()] = None,
) -> JSONResponse:
    if not files:
        raise HTTPException(
            status_code=400,
            detail="At least one file is required",
        )

    processor = _get_processor(document_type)
    contents = [await file.read() for file in files]

    if any(not content for content in contents):
        raise HTTPException(
            status_code=400,
            detail="Uploaded files must not be empty",
        )

    result = await run_in_threadpool(processor.process, contents)
```

### Explication

Cette route :

1. vérifie qu’au moins un fichier a été envoyé ;
2. sélectionne le processeur correspondant au type de document ;
3. lit le contenu binaire ;
4. refuse les fichiers vides ;
5. lance l’analyse dans un threadpool.

Le threadpool est utile car le traitement OCR et les appels AWS sont
synchrones. Sans cette précaution, ils pourraient bloquer la boucle asynchrone
de FastAPI et ralentir toutes les autres requêtes.

### Compétence démontrée

Validation d’entrées HTTP et intégration d’un traitement synchrone dans une
application asynchrone.

## 4. Interface commune des processeurs

Fichier source : `src/ocr/processors/base.py`

```python
class OcrResult(BaseModel):
    documentType: str

    def to_dict(self, fields: list[str] | None = None) -> dict:
        data = self.model_dump()
        if not fields:
            return data
        return {
            key: value
            for key, value in data.items()
            if key in fields or key == "documentType"
        }


class BaseProcessor(ABC):
    default_fields: list[str] = []

    @abstractmethod
    def process(
        self,
        contents: list[bytes],
        bedrock_profile: str | None = None,
    ) -> OcrResult:
        ...
```

### Explication

`BaseProcessor` définit un contrat commun pour tous les documents. Une carte
d’identité, un permis de conduire ou une carte grise peuvent avoir des champs
différents, mais ils se traitent à travers la même méthode `process()`.

La classe `OcrResult` permet aussi au client de demander uniquement certains
champs. Le type du document est toujours conservé dans la réponse.

### Compétence démontrée

Utilisation de l’héritage, des classes abstraites et de Pydantic pour créer une
architecture extensible.

## 5. Modélisation du résultat d’une carte grise

Fichier source : `src/ocr/processors/vehicle_registration.py`

```python
class VehicleRegistrationResult(OcrResult):
    documentType: str = "vehicle_registration"

    registrationNumber: str | None = None
    ownerName: str | None = None
    ownerAddress: str | None = None
    brand: str | None = None
    commercialName: str | None = None
    vin: str | None = None
    firstRegistrationDate: str | None = None
    issueDate: str | None = None
    fuelType: str | None = None
    powerKw: int | None = None
    engineDisplacement: int | None = None
    seats: int | None = None
```

Le code normalise également plusieurs formats de date :

```python
@field_validator(
    "firstRegistrationDate",
    "issueDate",
    mode="before",
)
@classmethod
def parse_date(cls, value: object) -> str | None:
    if not value:
        return None

    raw = str(value).strip()
    for date_format in (
        "%d %m %Y",
        "%d/%m/%Y",
        "%d.%m.%Y",
        "%d-%m-%Y",
    ):
        try:
            return datetime.strptime(
                raw,
                date_format,
            ).date().isoformat()
        except ValueError:
            continue

    return raw
```

### Explication

Pydantic transforme la réponse de l’intelligence artificielle en un objet
validé. Les champs numériques sont déclarés comme des entiers et les champs
absents sont autorisés avec `None`.

Le validateur accepte plusieurs écritures d’une date française et les convertit
vers le format ISO `AAAA-MM-JJ`. Cette normalisation simplifie l’enregistrement
et les comparaisons en base de données.

### Compétence démontrée

Modélisation, typage et normalisation de données extraites par une IA.

## 6. Conservation de l’image originale

Fichier source : `app/services/image_preprocessor.py`

```python
@dataclass(frozen=True)
class ImageQuality:
    blur_score: float
    brightness: float
    contrast: float
    readable: bool
    warnings: tuple[str, ...]


@dataclass(frozen=True)
class PreprocessingResult:
    original: Image.Image
    processed: Image.Image
    quality: ImageQuality
    document_detected: bool
```

### Explication

Le traitement retourne deux images différentes :

- `original` conserve l’apparence réelle du document ;
- `processed` facilite la reconnaissance des caractères.

Cette distinction est importante. Une image améliorée peut masquer certains
défauts. L’original est donc utilisé pour le contrôle de conformité, tandis que
la version traitée est utilisée pour l’extraction.

Les dataclasses sont immuables grâce à `frozen=True`, ce qui réduit le risque de
modifier accidentellement un rapport après sa création.

### Compétence démontrée

Conception d’une structure de résultat fiable et prise en compte de la
traçabilité.

## 7. Correction de perspective

Fichier source : `app/services/image_preprocessor.py`

```python
gray = cv2.cvtColor(image, cv2.COLOR_RGB2GRAY)
blurred = cv2.GaussianBlur(gray, (5, 5), 0)
edges = cv2.Canny(blurred, 50, 150)

contours, _ = cv2.findContours(
    edges,
    cv2.RETR_LIST,
    cv2.CHAIN_APPROX_SIMPLE,
)

for contour in sorted(
    contours,
    key=cv2.contourArea,
    reverse=True,
)[:10]:
    if cv2.contourArea(contour) < image_area * 0.20:
        continue

    perimeter = cv2.arcLength(contour, True)
    polygon = cv2.approxPolyDP(
        contour,
        0.02 * perimeter,
        True,
    )

    if len(polygon) == 4 and cv2.isContourConvex(polygon):
        return ImagePreprocessor._warp_document(
            image,
            polygon.reshape(4, 2).astype(np.float32),
        ), True
```

### Explication

OpenCV recherche les contours présents dans la photo. Le code sélectionne un
grand polygone convexe possédant quatre coins, car il représente probablement
la feuille ou la carte photographiée.

Une transformation de perspective remet ensuite le document à plat. Cette
opération améliore la lecture des lignes prises en biais.

Le seuil de 20 % de la surface évite de sélectionner un petit cadre ou un logo
à la place du document.

### Compétence démontrée

Utilisation d’algorithmes de vision par ordinateur pour détecter et rectifier un
document.

## 8. Mesure de la qualité de l’image

Fichier source : `app/services/image_preprocessor.py`

```python
blur_score = float(
    cv2.Laplacian(gray, cv2.CV_64F).var()
)
brightness = float(gray.mean())
contrast = float(gray.std())

warnings: list[str] = []

if blur_score < self.blur_threshold:
    warnings.append("image_blurry")

if brightness < self.min_brightness:
    warnings.append("image_too_dark")
elif brightness > self.max_brightness:
    warnings.append("image_too_bright")

if contrast < self.min_contrast:
    warnings.append("contrast_too_low")
```

### Explication

Trois indicateurs sont calculés :

- la variance du Laplacien pour estimer la netteté ;
- la moyenne des pixels pour estimer la luminosité ;
- l’écart-type des pixels pour estimer le contraste.

Ces mesures complètent l’analyse de Claude avec des données objectives. Elles
permettent aussi de demander une nouvelle photo avant de valider une extraction
peu fiable.

### Compétence démontrée

Création d’indicateurs mesurables et de règles de décision.

## 9. Amélioration de la lisibilité

Fichier source : `app/services/image_preprocessor.py`

```python
clahe = cv2.createCLAHE(
    clipLimit=2.0,
    tileGridSize=(8, 8),
)
contrasted = clahe.apply(resized)

softened = cv2.GaussianBlur(
    contrasted,
    (0, 0),
    sigmaX=1.0,
)

processed = cv2.addWeighted(
    contrasted,
    1.4,
    softened,
    -0.4,
    0,
)
```

### Explication

CLAHE améliore le contraste localement. Contrairement à une augmentation
globale, il peut faire ressortir des caractères pâles sans surexposer toute
l’image.

Le mélange entre l’image contrastée et une version légèrement floutée applique
ensuite un renforcement modéré des contours.

### Compétence démontrée

Construction d’un pipeline de préparation adapté à la reconnaissance de
caractères.

## 10. Correction du dépassement de taille Bedrock

Fichier source : `app/services/image_preprocessor.py`

```python
MAX_IMAGE_BYTES = 5_000_000
JPEG_QUALITIES = (
    90, 85, 80, 75, 70,
    65, 60, 55, 50,
)


@classmethod
def to_bounded_jpeg_bytes(
    cls,
    image: Image.Image,
) -> bytes:
    prepared = image.convert("RGB")

    while True:
        smallest_content = b""

        for quality in cls.JPEG_QUALITIES:
            buffer = io.BytesIO()
            prepared.save(
                buffer,
                format="JPEG",
                quality=quality,
                optimize=True,
            )
            content = buffer.getvalue()

            if len(content) <= cls.MAX_IMAGE_BYTES:
                return content

            smallest_content = content

        width, height = prepared.size
        ratio = (
            cls.MAX_IMAGE_BYTES
            / len(smallest_content)
        ) ** 0.5
        scale = min(0.9, ratio * 0.95)

        prepared = prepared.resize(
            (
                max(2, int(width * scale)),
                max(2, int(height * scale)),
            ),
            Image.Resampling.LANCZOS,
        )
```

### Explication

Certaines photos dépassaient la taille acceptée par Bedrock. La première
correction consiste à diminuer progressivement la qualité JPEG. Si cela ne
suffit pas, le code réduit les dimensions de l’image et recommence.

La boucle s’arrête seulement quand le contenu respecte la limite. Le facteur de
réduction est calculé dans le code complet à partir du dépassement observé.

### Compétence démontrée

Diagnostic et correction d’une contrainte d’intégration avec un service
externe.

## 11. Appel multimodal à Amazon Bedrock

Fichier source : `app/services/bedrock_service.py`

```python
response = self.client.converse(
    modelId=self.model_id,
    system=[{"text": prompt}],
    messages=[
        {
            "role": "user",
            "content": [
                {
                    "image": {
                        "format": "jpeg",
                        "source": {
                            "bytes": original_bytes,
                        },
                    }
                },
                {
                    "image": {
                        "format": "jpeg",
                        "source": {
                            "bytes": processed_bytes,
                        },
                    }
                },
                {
                    "text": (
                        "La première image est l'original "
                        "pour contrôler la conformité. "
                        "La seconde est optimisée pour l'OCR."
                    )
                },
            ],
        }
    ],
    toolConfig=self._tool_config(),
    inferenceConfig={"maxTokens": 3000},
)
```

### Explication

Claude reçoit simultanément :

- la preuve originale ;
- l’image optimisée ;
- les instructions du prompt ;
- les mesures de qualité ajoutées dans le message complet.

Cette combinaison permet au modèle de vérifier les défauts visuels tout en
lisant plus facilement les petits caractères.

L’identifiant du modèle n’est pas codé en dur : il vient de
`BEDROCK_MODEL_ID`. Il est donc possible de changer de modèle sans modifier le
code.

### Compétence démontrée

Intégration d’un modèle d’intelligence artificielle multimodal dans une
application métier.

## 12. Imposer une réponse JSON structurée

Fichier source : `app/services/bedrock_service.py`

```python
"properties": {
    "documentType": {
        "type": "string",
    },
    "confidence": {
        "type": "number",
        "minimum": 0,
        "maximum": 1,
    },
    "isConform": {
        "type": "boolean",
    },
    "nonConformities": {
        "type": "array",
        "items": {"type": "string"},
    },
    "missingFields": {
        "type": "array",
        "items": {"type": "string"},
    },
    "extractedData": {
        "type": "object",
        "additionalProperties": True,
    },
}
```

Le choix de l’outil est forcé :

```python
"toolChoice": {
    "tool": {
        "name": "document_analysis",
    }
}
```

### Explication

Une réponse textuelle libre est difficile à transmettre à une application. Le
schéma impose des types précis et rend obligatoires les informations métier.

La confiance doit être comprise entre 0 et 1, la conformité est un booléen et
les anomalies sont des tableaux. `extractedData` reste flexible pour accueillir
les champs propres à chaque document.

### Compétence démontrée

Conception d’un contrat de données entre une intelligence artificielle et un
système logiciel.

## 13. Vérification de la réponse Bedrock

Fichier source : `app/services/bedrock_service.py`

```python
for block in blocks:
    tool_use = block.get("toolUse")

    if (
        tool_use
        and tool_use.get("name") == "document_analysis"
        and isinstance(tool_use.get("input"), dict)
    ):
        return tool_use["input"]

raise InvalidBedrockResponseError(
    "Bedrock response does not contain "
    "document_analysis toolUse"
)
```

### Explication

Le service ne suppose pas que la réponse de l’IA est toujours correcte. Il
cherche explicitement l’outil attendu et vérifie que son entrée est bien un
dictionnaire.

Si la réponse ne respecte pas le contrat, une exception métier est levée. La
route API la convertit ensuite en erreur HTTP `502`, qui indique un problème
avec le service distant.

### Compétence démontrée

Validation défensive des réponses d’un service externe et gestion explicite des
erreurs.

## 14. Téléchargement depuis Amazon S3

Fichier source : `app/services/s3_service.py`

```python
class S3Service:
    def __init__(
        self,
        profile: str | None,
        bucket: str,
    ):
        session = (
            boto3.Session(profile_name=profile)
            if profile
            else boto3.Session()
        )
        self._client = session.client("s3")
        self._bucket = bucket

    def download(self, s3_key: str) -> bytes:
        response = self._client.get_object(
            Bucket=self._bucket,
            Key=s3_key,
        )
        return response["Body"].read()
```

### Explication

Le service S3 masque les détails de `boto3` au reste de l’application. Il peut
utiliser un profil AWS en développement ou la chaîne d’identification standard
du serveur en production.

L’API vérifie également que les fichiers demandés appartiennent au même site
avant de construire ce service.

### Compétence démontrée

Encapsulation d’un service cloud et séparation des responsabilités.

## 15. Création d’un traitement asynchrone

Fichier source : `app/api/demand_routes.py`

```python
job = await WorkerJobRepository(session).create(
    demand_id=demand.id,
    website_id=demand.website,
    webhook_url=payload.webhookUrl,
    payload=payload.model_dump(),
)

data = {
    "jobId": job.id,
    "status": STATUS_LABELS[job.status],
}

return JSONResponse(
    {
        "status": "success",
        "code": 202,
        "data": data,
    },
    status_code=202,
)
```

### Explication

Une analyse complète peut prendre plusieurs secondes. Au lieu de garder la
connexion HTTP ouverte, l’API crée un job et retourne immédiatement le code
`202 Accepted`.

Le client reçoit l’identifiant du job et son statut. Le worker pourra ensuite
effectuer l’analyse indépendamment.

### Compétence démontrée

Conception d’un traitement différé adapté aux opérations longues.

## 16. Gestion de l’état d’un job

Fichier source : `app/models/worker_job.py`

```python
class JobStatus(IntEnum):
    PENDING = 1
    PROCESSING = 2
    DONE = 3
    FAILED = 4
    DONE_WEBHOOK_FAILED = 5
    FAILED_WEBHOOK_FAILED = 6
```

Chaque transition est ajoutée à un historique :

```python
def transition(self, new_status: JobStatus) -> None:
    now = datetime.now()
    entry = {
        "date": now.strftime("%Y-%m-%d %H:%M:%S"),
        "new_status": int(new_status),
    }

    self.status = int(new_status)
    self.status_life = [
        *(self.status_life or []),
        entry,
    ]
    self.updated_at = now
```

### Explication

Les statuts différencient :

- l’état du traitement OCR ;
- l’état de la notification webhook.

Un OCR peut avoir réussi même si l’application cliente n’a pas reçu le webhook.
Cette distinction évite de refaire une analyse coûteuse uniquement à cause
d’une erreur réseau.

`status_life` conserve la chronologie du traitement et facilite le diagnostic.

### Compétence démontrée

Modélisation d’un cycle de vie métier et mise en place de la traçabilité.

## 17. Traitement du webhook

Fichier source : `app/worker.py`

```python
if job.webhook_url is None:
    return

try:
    response = requests.post(
        job.webhook_url,
        json=body,
        timeout=WEBHOOK_TIMEOUT_SECONDS,
    )
    response.raise_for_status()
except requests.RequestException:
    pass
```

### Explication

Le worker envoie le résultat final à l’application cliente. Un délai maximal
évite qu’un serveur distant indisponible bloque le worker indéfiniment.

Le code actuel intercepte les erreurs réseau, mais la persistance de l’échec et
la stratégie de nouvelle tentative restent à finaliser. Cet extrait représente
donc une base fonctionnelle et une amélioration identifiée.

### Compétence démontrée

Intégration d’un webhook et prise en compte des erreurs réseau.

## 18. Gestion globale des erreurs

Fichier source : `app/main.py`

```python
@app.exception_handler(Exception)
async def unhandled_exception_handler(
    request: Request,
    exc: Exception,
) -> JSONResponse:
    logger.error(
        "Unhandled exception: %s %s",
        request.method,
        request.url.path,
        exc_info=(
            type(exc),
            exc,
            exc.__traceback__,
        ),
    )

    return JSONResponse(
        status_code=500,
        content={
            "status": "error",
            "code": 500,
            "data": "Internal server error",
        },
    )
```

### Explication

L’erreur complète est enregistrée dans les logs pour les développeurs, tandis
que le client reçoit un message générique.

Ce choix évite d’exposer une pile Python, un chemin local, un secret ou une
information personnelle dans la réponse publique.

### Compétence démontrée

Journalisation utile au diagnostic et limitation des fuites d’informations.

## 19. Test automatisé de la correction Bedrock

Fichier source : `tests/test_image_preprocessor.py`

```python
def test_keeps_encoded_image_below_bedrock_limit(
    self,
) -> None:
    random_pixels = (
        np.random.default_rng(42)
        .integers(
            0,
            256,
            size=(3000, 3000, 3),
            dtype=np.uint8,
        )
    )
    image = Image.fromarray(
        random_pixels,
        mode="RGB",
    )

    content = (
        ImagePreprocessor
        .to_bounded_jpeg_bytes(image)
    )

    self.assertLessEqual(
        len(content),
        ImagePreprocessor.MAX_IMAGE_BYTES,
    )
```

### Explication

Une image aléatoire est difficile à compresser et constitue donc un bon cas de
test. Le test vérifie que la méthode retourne toujours un fichier inférieur à
la limite Bedrock.

Le générateur utilise une graine fixe (`42`) afin que le test soit
reproductible.

### Compétence démontrée

Création d’un test automatisé reproductible à partir d’un bug réel.

## 20. Déploiement avec Docker

Fichier source : `docker/Dockerfile`

```dockerfile
FROM python:3.12-slim

COPY --from=ghcr.io/astral-sh/uv:0.11.21 \
    /uv /usr/local/bin/uv

WORKDIR /app

COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev

COPY app/ ./app/
COPY docker/entrypoint.sh ./entrypoint.sh

ENV PATH="/app/.venv/bin:$PATH"

ENTRYPOINT ["./entrypoint.sh"]
```

Fichier source : `docker/entrypoint.sh`

```sh
if [ "$APP_ENV" = "dev" ]; then
    exec uvicorn app.main:app \
        --host 0.0.0.0 \
        --port 8100 \
        --reload
else
    exec uvicorn app.main:app \
        --host 0.0.0.0 \
        --port 8100
fi
```

### Explication

Le fichier de verrouillage `uv.lock` permet d’installer les mêmes versions de
dépendances sur chaque machine. L’option `--frozen` empêche Docker de les
modifier silencieusement pendant la construction.

En développement, Uvicorn recharge automatiquement l’application. En
production, ce rechargement est désactivé.

### Compétence démontrée

Conteneurisation et différenciation des environnements de développement et de
production.

## 21. Exemple de réponse métier

Le test Bedrock présent dans `docs/worker_test_result.md` a produit une réponse
de cette forme :

```json
{
  "documentType": "Certificat d'immatriculation français",
  "confidence": 0.72,
  "isConform": false,
  "nonConformities": [
    "Image floue",
    "Mentions manuscrites",
    "Tampon et signatures"
  ],
  "missingFields": [
    "C.4a",
    "Y.2",
    "Y.4"
  ],
  "extractedData": {
    "immatriculation": "XX-000-XX",
    "marque": "VOLKSWAGEN",
    "denominationCommerciale": "BORA"
  },
  "imageQuality": {
    "blurScore": 24.79,
    "brightness": 137.5,
    "contrast": 34.01,
    "readable": false,
    "warnings": [
      "image_blurry"
    ]
  }
}
```

### Explication

Cette réponse démontre les trois dimensions du projet :

1. **classification** : le système reconnaît une carte grise ;
2. **conformité** : il repère le flou et les éléments qui recouvrent le document ;
3. **extraction** : il retourne des informations directement exploitables.

Les valeurs personnelles ont été limitées dans cet exemple de documentation.

## 22. Points à présenter à l’oral

Pour une démonstration courte, les extraits les plus représentatifs sont :

1. les dataclasses `ImageQuality` et `PreprocessingResult` ;
2. la mesure du flou, de la luminosité et du contraste ;
3. la correction de perspective avec OpenCV ;
4. la compression sous la limite Bedrock ;
5. l’envoi de l’original et de l’image traitée à Claude ;
6. le schéma JSON imposé par `document_analysis` ;
7. le test automatisé reproduisant le problème de taille.

Une formulation possible pendant la présentation :

> Nous ne faisons pas seulement de la reconnaissance de texte. Nous conservons
> la preuve originale, nous améliorons une seconde version pour la lecture,
> nous calculons des indicateurs objectifs, puis nous demandons à Claude une
> classification, un contrôle de conformité et une extraction dans un format
> JSON imposé.

## Conclusion

Les extraits montrent une chaîne technique cohérente :

```text
API sécurisée
→ validation du fichier
→ récupération S3
→ correction de l’image
→ mesure de sa qualité
→ analyse multimodale
→ validation du JSON
→ stockage ou webhook
```

Le projet mobilise ainsi des compétences backend, cloud, intelligence
artificielle, traitement d’image, architecture logicielle, tests et
conteneurisation.
