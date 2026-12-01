# Résumé du projet AI OCR

## 1. Présentation

AI OCR est une API Python destinée à lire et contrôler des documents administratifs liés à un dossier automobile. Le projet reçoit des images ou des PDF, récupérés directement par l’API ou depuis Amazon S3, puis utilise Amazon Bedrock pour classifier les documents et extraire leurs informations.

Les principaux documents actuellement pris en charge sont :

- la carte nationale d’identité ;
- le passeport ;
- le permis de conduire ;
- le titre de séjour ;
- la carte grise ;
- le contrôle technique ;
- le justificatif de domicile.

Le résultat est renvoyé sous la forme d’un objet JSON structuré afin d’être exploitable par une application métier ou transmis à un webhook.

## 2. Technologies utilisées

| Besoin | Technologie |
| --- | --- |
| API HTTP | FastAPI |
| Validation des données | Pydantic |
| Intelligence artificielle | Claude via Amazon Bedrock |
| Stockage des documents | Amazon S3 |
| Accès aux données | SQLAlchemy asynchrone et MySQL |
| Traitement d’image | Pillow, OpenCV et NumPy |
| Exécution asynchrone | Worker et table de jobs |
| Tests | `unittest` |
| Déploiement | Docker et AWS CodeDeploy |

## 3. Architecture actuelle

Le dépôt contient encore deux générations de code :

- `src/ocr` contient le socle historique : processeurs, accès à Bedrock, modèles SQLAlchemy, routes et worker ;
- `app` contient l’architecture plus récente : prétraitement avancé, prompts spécialisés, schémas Pydantic et worker de démonstration.

La migration n’est pas encore terminée. L’application principale utilise donc certains composants des deux répertoires.

```text
Client
  |
  v
FastAPI
  |
  +-- Upload direct --------+
  |                         |
  +-- Références S3         v
                    Processeur spécialisé
                              |
                              v
                  Prétraitement des images
                              |
                              v
                    Amazon Bedrock / Claude
                              |
                              v
                  Validation du résultat JSON
                              |
                              v
                    Réponse API ou webhook
```

## 4. Entrées de l’API

### Analyse d’un upload

La route `POST /v1/upload` reçoit un type de document et un ou plusieurs fichiers.

Exemple avec un justificatif de domicile :

```bash
curl -X POST \
  "http://localhost:8100/v1/upload?document_type=proof_of_address" \
  -H "Authorization: Bearer VOTRE_CLE" \
  -F "files=@facture-electricite.pdf"
```

Le registre sélectionne ensuite le processeur adapté :

```python
_processors = {
    "identity_card": IdentityCardProcessor(),
    "vehicle_registration": VehicleRegistrationProcessor(),
    "driving_license": DrivingLicenseProcessor(),
    "proof_of_address": ProofOfAddressProcessor(),
}
```

### Analyse de fichiers S3

La route `GET /v1/files` vérifie que les références existent en base, qu’elles appartiennent au même site, puis appelle le processeur avec le bucket et les profils AWS correspondants.

```python
result = await run_in_threadpool(
    processor.process_from_s3,
    bucket=first.website.s3_bucket,
    files=[(file.s3_key, file.extension) for file in db_files],
    s3_profile=first.website.s3_profile,
    bedrock_profile=first.website.bedrock_profile,
)
```

## 5. Prétraitement des images

Dans le parcours spécialisé du worker de test, le prétraitement conserve deux versions du document :

- l’image originale, utile pour contrôler visuellement le document ;
- une image améliorée, utilisée pour faciliter la lecture OCR.

Le service corrige l’orientation EXIF, détecte les contours, redresse la perspective, corrige l’inclinaison et améliore le contraste et la netteté.

```python
def preprocess_with_report(self, image: Image.Image) -> PreprocessingResult:
    original = ImageOps.exif_transpose(image).convert("RGB").copy()
    source = np.asarray(original)

    corrected, document_detected = self._correct_perspective(source)
    corrected = self._deskew(corrected)

    gray = cv2.cvtColor(corrected, cv2.COLOR_RGB2GRAY)
    quality = self._measure_quality(gray)
    processed = self._enhance_for_ocr(gray)

    return PreprocessingResult(
        original=original,
        processed=Image.fromarray(cv2.cvtColor(processed, cv2.COLOR_GRAY2RGB)),
        quality=quality,
        document_detected=document_detected,
    )
```

Des indicateurs objectifs sont également calculés : flou, luminosité, contraste et lisibilité globale.

## 6. Analyse avec Amazon Bedrock

Chaque famille de documents possède un prompt spécialisé. Le service envoie à Bedrock le prompt système, les pages du document et les consignes de sortie.

Pour les analyses structurées de la nouvelle architecture, un outil Bedrock impose un schéma JSON :

```python
response = bedrock.converse(
    modelId=bedrock.model_id,
    system=[{"text": load_prompt(prompt_name)}],
    messages=[{"role": "user", "content": content_blocks}],
    toolConfig=bedrock._tool_config(ResponseModel),
    inferenceConfig={"maxTokens": 8000},
)

result = bedrock.extract_tool_input(response)
validated = ResponseModel.model_validate(result)
```

Cette validation empêche une réponse incomplète ou mal structurée d’entrer silencieusement dans le résultat final.

## 7. Gestion des pièces d’identité

Les libellés reçus ne sont pas toujours identiques. Ils peuvent contenir des accents, des tirets, des underscores ou être rédigés en anglais. Ils sont donc normalisés avant leur comparaison.

```python
def _normalized(value: str) -> str:
    normalized = "".join(
        character
        for character in unicodedata.normalize("NFKD", value).casefold()
        if not unicodedata.combining(character)
    )
    return " ".join(normalized.replace("_", " ").replace("-", " ").split())
```

Un libellé générique utilise d’abord le prompt de classification. Si Bedrock reconnaît un passeport, une carte d’identité, un permis ou un titre de séjour, une seconde analyse est lancée avec le prompt détaillé correspondant.

## 8. Contrôle technique

Le contrôle technique sépare l’extraction par IA de la décision métier déterministe.

Bedrock extrait notamment :

- l’immatriculation et le VIN ;
- la date et le type de contrôle ;
- le résultat `A`, `S` ou `R` ;
- la date limite de contre-visite ;
- les défaillances mineures, majeures ou critiques.

Le code applique ensuite les règles de validité :

```python
if ct.resultCode == "R":
    return self._result("NON_COMPLIANT", "CRITICAL_FAILURE")

if ct.resultCode == "A":
    valid_until = add_calendar_months(initial_date, 6)
    if reference_date < valid_until:
        return self._result(
            "COMPLIANT",
            "FAVORABLE_UNDER_6_MONTHS",
            valid_until,
        )
```

Cette séparation évite de confier à l’IA des calculs de dates ou des décisions qui peuvent être réalisés de manière fiable par le code.

## 9. Justificatif de domicile

Le justificatif de domicile est maintenant intégré à l’API et au worker de test.

Le prompt reconnaît notamment :

- les factures d’énergie, d’eau, de téléphone, d’Internet ou de service ;
- les attestations de titulaire de contrat ;
- les avis d’impôt et de taxe foncière ;
- les quittances de loyer ;
- les attestations d’assurance habitation ;
- les extraits Kbis ;
- les documents proches mais non recevables, comme une déclaration fiscale ou un avis d’échéance.

Le processeur charge le prompt complet et valide toutes les rubriques principales :

```python
class ProofOfAddressProcessor(BaseProcessor):
    def process(self, contents, bedrock_profile=None):
        data = BedrockService(profile=bedrock_profile).extract_with_prompt(
            contents,
            load_prompt("justificatif_domicile_system_prompt"),
        )
        return ProofOfAddressResult.model_validate(data)
```

Toutes les pages sont analysées ensemble. Les adresses sont conservées séparément avec leur rôle : titulaire, destinataire, lieu de consommation, bien assuré, bien loué, contribuable, bien taxé ou siège social.

Exemple simplifié de résultat :

```json
{
  "documentType": "PROOF_OF_ADDRESS",
  "classification": {
    "status": "MATCH",
    "documentType": "SERVICE_BILL",
    "addressProofCategory": "CONSUMPTION_OR_SERVICE",
    "confidence": 0.97
  },
  "holder": {
    "holderType": "NATURAL_PERSON",
    "lastname": "DUPONT",
    "givenNames": ["JEAN"]
  },
  "addresses": [
    {
      "role": "CONSUMPTION_OR_SERVICE_ADDRESS",
      "postalCode": "75015",
      "city": "PARIS",
      "confidence": 0.96
    }
  ],
  "checks": {
    "addressComparisons": [],
    "authenticityStatus": "NOT_VERIFIED"
  }
}
```

Le système ne prétend jamais vérifier l’authenticité à partir de l’image seule. Il conserve `NOT_VERIFIED` tant qu’aucune vérification externe réelle n’a été fournie. Dans l’API historique, le justificatif est transmis directement à Bedrock ; le double envoi original/image optimisée est actuellement réalisé par le worker de test et devra être généralisé pendant la migration vers `app`.

## 10. Worker de test

Le worker de test recherche désormais un job `PENDING` qui contient réellement un justificatif de domicile avec au moins un fichier.

```python
candidates = result.scalars().all()
job = None

for candidate in candidates:
    payload = candidate.payload or {}
    demand = DemandPayload.model_validate(payload.get("demand"))
    found = _find_proof_of_address_test(demand)

    if found is not None and found[1].refs:
        job = candidate
        break
```

Une fois le dossier sélectionné, le worker :

1. analyse la carte grise ;
2. analyse la pièce d’identité lorsqu’elle existe ;
3. analyse le contrôle technique lorsqu’il existe ;
4. analyse toutes les pages du justificatif de domicile ;
5. transmet les analyses au contrôle final de cohérence ;
6. affiche un résultat complet.

```python
complete_result = {
    "carteGriseAnalysis": registration_analysis,
    "identityAnalysis": identity_analysis,
    "technicalInspectionAnalysis": technical_inspection_analysis,
    "proofOfAddressAnalysis": proof_of_address_analysis,
    "conformityCheck": conformity_check,
}
```

## 11. Résolution de problèmes

### Problème 1 — Deux architectures coexistent

**Problème :** le projet contient à la fois `src/ocr` et `app`. Les routes récentes importent encore certains processeurs et modèles historiques. Ajouter une fonctionnalité dans un seul répertoire ne suffit donc pas toujours à la rendre accessible.

**Solution :** le processeur du justificatif a été ajouté au registre des deux routes OCR. Le prompt et le schéma restent dans la nouvelle architecture, tandis qu’un processeur compatible avec l’interface historique assure la transition.

**Amélioration recommandée :** terminer progressivement la migration vers `app`, puis supprimer les doublons afin d’avoir une seule source de vérité.

### Problème 2 — Le prompt existait mais n’était jamais appelé

**Problème :** le fichier `justificatif_domicile_system_prompt.txt` décrivait précisément l’analyse attendue, mais aucun processeur ni aucune route ne le chargeait.

**Solution :** création de `ProofOfAddressProcessor`, ajout du type `proof_of_address` dans l’API et chargement explicite du prompt lors de chaque analyse.

### Problème 3 — Risque de perte des données JSON

**Problème :** l’ancien service Bedrock ne conservait que les champs fournis dans une petite liste. Le justificatif de domicile contient au contraire une structure imbriquée importante : pages, adresses, logos, dates, contrôles et avertissements.

**Solution :** ajout d’une méthode qui analyse et conserve l’objet JSON complet :

```python
def _parse_json_object(text: str) -> dict:
    text = text.strip()
    match = re.search(r"```(?:json)?\s*([\s\S]*?)\s*```", text)
    if match:
        text = match.group(1).strip()

    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        data = {}

    return data if isinstance(data, dict) else {}
```

Le résultat est ensuite validé par Pydantic.

### Problème 4 — Documents multipages et formats différents

**Problème :** un avis fiscal ou une taxe foncière peut avoir plusieurs pages, et chaque fichier peut être une image ou un PDF. Une analyse page par page risquerait de perdre le lien entre l’adresse du contribuable et celle du bien taxé.

**Solution :** toutes les pages d’une même pièce sont regroupées dans un seul appel Bedrock. Les PDF sont transmis directement, tandis que chaque image est envoyée dans sa version originale et sa version optimisée.

### Problème 5 — Images trop lourdes pour Bedrock

**Problème :** Bedrock impose une limite de taille aux images. Une photo haute résolution peut dépasser cette limite même après une simple compression JPEG.

**Solution :** essayer plusieurs niveaux de qualité, puis réduire progressivement les dimensions si la compression ne suffit pas.

```python
for quality in JPEG_QUALITIES:
    content = encode_as_jpeg(image, quality)
    if len(content) <= MAX_IMAGE_BYTES:
        return content

image = image.resize(smaller_dimensions, Image.Resampling.LANCZOS)
```

### Problème 6 — Libellés variables

**Problème :** une même pièce peut être nommée `justificatif_domicile`, `Justificatif de domicile`, `preuve-domicile` ou `Proof of address`.

**Solution :** retirer les accents, ignorer la casse et normaliser les séparateurs avant de rechercher les expressions reconnues.

```python
def is_proof_of_address_attachment_label(*labels: str) -> bool:
    label = " ".join(_normalize(value) for value in labels)
    return any(
        expected in label
        for expected in (
            "justificatif domicile",
            "preuve domicile",
            "proof of address",
            "address proof",
        )
    )
```

### Problème 7 — Le worker choisissait un dossier au hasard

**Problème :** le worker de démonstration prenait un seul job `PENDING` aléatoire. Le dossier choisi pouvait ne contenir aucun justificatif de domicile, ce qui empêchait de tester la nouvelle fonctionnalité.

**Solution :** récupérer les candidats `PENDING`, valider leur payload et sélectionner le premier dossier contenant une pièce reconnue avec au moins une référence de fichier.

### Problème 8 — Mauvais passage des profils AWS

**Problème :** dans la route S3 récente, le profil Bedrock était passé comme troisième argument positionnel. Cet argument correspondait en réalité au profil S3 dans l’interface des processeurs.

**Solution :** utiliser des arguments nommés :

```python
processor.process_from_s3(
    bucket=bucket,
    files=files,
    s3_profile=s3_profile,
    bedrock_profile=bedrock_profile,
)
```

Cette écriture évite les inversions silencieuses lorsque plusieurs paramètres ont le même type.

### Problème 9 — L’IA ne doit pas décider seule de la conformité

**Problème :** une réponse probabiliste n’est pas adaptée aux calculs de délais, aux comparaisons strictes de VIN ou aux règles réglementaires déterministes.

**Solution :** utiliser Bedrock pour lire et classifier, puis appliquer les règles certaines dans des services Python. Les cas incomplets ou contradictoires sont envoyés en revue manuelle.

## 12. Tests et état actuel

La suite automatisée couvre notamment :

- la sélection des prompts d’identité ;
- le redimensionnement et la limite de taille des images ;
- les règles de validité du contrôle technique ;
- la correspondance du véhicule par immatriculation ou VIN ;
- la détection des libellés de justificatif de domicile ;
- la conservation du JSON complet ;
- l’utilisation effective du prompt dédié.

Commande utilisée :

```bash
PYTHONPATH=src:. .venv/bin/python -m unittest discover -s tests -v
```

État au moment de cette documentation : **25 tests réussis**.

## 13. Limites et prochaines étapes

- terminer la migration de `src/ocr` vers `app` ;
- remplacer les fonctions encore incomplètes du worker de production ;
- ajouter des tests d’intégration avec des réponses Bedrock simulées pour les PDF multipages ;
- ajouter des limites explicites sur le nombre et la taille totale des fichiers reçus ;
- versionner les prompts utilisés pour chaque analyse ;
- persister les résultats OCR et les erreurs de traitement ;
- mettre en place une stratégie de reprise des jobs et des webhooks ;
- ajouter une vérification externe lorsque l’émetteur propose un mécanisme officiel d’authentification.

## 14. Conclusion

Le projet dispose maintenant d’une chaîne OCR capable de recevoir plusieurs catégories de documents, d’améliorer les images, d’interroger Bedrock avec des prompts spécialisés, de valider les réponses et d’appliquer certaines règles métier de manière déterministe.

L’intégration du justificatif de domicile complète cette chaîne avec une analyse multipage détaillée, la distinction des différentes adresses et une comparaison avec les informations déclarées. Le principal chantier restant concerne l’unification des deux architectures et l’achèvement du worker de production.
