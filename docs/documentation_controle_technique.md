# Intégration du contrôle technique dans le projet OCR

## Objectif

Cette documentation décrit l'intégration d'un procès-verbal de contrôle technique dans le pipeline OCR existant :

1. détection de la pièce jointe ;
2. classification du document ;
3. extraction des informations avec Claude Vision via Amazon Bedrock ;
4. comparaison avec la carte grise ;
5. application déterministe des règles de conformité en Python ;
6. transmission du résultat au worker et à Symfony.

La décision métier ne doit pas être prise uniquement par Claude. Claude extrait les données visibles ; Python ou Symfony calcule la conformité à partir de ces données.

## Règles métier

### Résultats officiels

Le résultat du contrôle technique utilise normalement l'un des codes suivants :

| Code | Résultat | Signification |
|---|---|---|
| `A` | Favorable | Aucune défaillance majeure ou critique |
| `S` | Défavorable pour défaillances majeures | Au moins une défaillance majeure, sans défaillance critique |
| `R` | Défavorable pour défaillances critiques | Au moins une défaillance critique |

Il n'existe pas de résultat officiel « défavorable mineur ». Un contrôle qui contient uniquement des défaillances mineures reste favorable et porte normalement le code `A`.

### Matrice de décision du projet

| Résultat extrait | Condition | Décision |
|---|---|---|
| `A` favorable, sans défaut ou avec défauts mineurs | Contrôle datant de moins de 6 mois | `COMPLIANT` |
| `A` favorable | Contrôle datant de 6 mois ou plus | `NON_COMPLIANT` |
| `S` défavorable pour défaillances majeures | Délai de contre-visite non dépassé, au maximum 2 mois | `COMPLIANT` |
| `S` défavorable pour défaillances majeures | Délai de contre-visite dépassé | `NON_COMPLIANT` |
| `R` défavorable pour défaillances critiques | Quelle que soit la date | `NON_COMPLIANT` |
| Résultat, date ou véhicule incertain | Données insuffisantes | `MANUAL_REVIEW_REQUIRED` |

### Date de référence

La date utilisée pour vérifier le document doit être définie explicitement. Pour une demande de certificat d'immatriculation, il est conseillé d'utiliser la date de dépôt de la demande :

```python
reference_date = demand.submitted_at.date()
```

Il ne faut pas utiliser implicitement la date du serveur au moment où le worker traite le dossier. Un traitement différé pourrait sinon modifier la décision.

### Calcul des délais

- Le délai de 6 mois se calcule en mois calendaires, pas en ajoutant arbitrairement 180 jours.
- Le délai de contre-visite se calcule en mois calendaires, pas en ajoutant arbitrairement 60 jours.
- Pour un résultat `S`, la date limite de contre-visite imprimée sur le procès-verbal doit être utilisée en priorité.
- Si cette date n'est pas lisible, elle peut être calculée à partir de la date du contrôle périodique initial.
- Pour une contre-visite, il ne faut pas recalculer deux mois à partir de la date de la contre-visite : le délai reste rattaché au contrôle périodique initial.

## Architecture conseillée

Le contrôle technique n'est pas une pièce d'identité. Il est préférable de ne pas l'ajouter dans `identity_document_service.py`.

Arborescence proposée :

```text
app/
├── prompts/
│   └── controle_technique_system_prompt
├── schemas/
│   └── technical_inspection.py
├── processors/
│   └── technical_inspection.py
├── services/
│   ├── technical_inspection_service.py
│   └── technical_inspection_compliance_service.py
└── worker.py
```

Répartition des responsabilités :

| Élément | Responsabilité |
|---|---|
| Prompt Claude | Classifier le document et extraire les valeurs visibles |
| Schéma Pydantic | Valider et typer la réponse structurée de Bedrock |
| Processor | Orchestrer les images, Bedrock et les vérifications |
| Service de conformité | Appliquer les délais et les règles `A`, `S`, `R` |
| Worker | Récupérer la pièce jointe, appeler le processor et sauvegarder le résultat |
| Symfony | Exploiter le statut final et afficher les erreurs du dossier |

## Routage de la pièce jointe

Ajouter une constante de prompt :

```python
TECHNICAL_INSPECTION_PROMPT = "controle_technique_system_prompt"
```

Les libellés reconnus peuvent inclure :

```python
TECHNICAL_INSPECTION_LABELS = {
    "controle technique",
    "contrôle technique",
    "proces verbal controle technique",
    "procès-verbal de contrôle technique",
    "pv controle technique",
    "pv contrôle technique",
    "contre visite",
    "contre-visite",
    "technical inspection",
}
```

Exemple de détection :

```python
import unicodedata


def normalize_label(value: str) -> str:
    normalized = unicodedata.normalize("NFKD", value or "")
    normalized = "".join(char for char in normalized if not unicodedata.combining(char))
    return " ".join(normalized.casefold().replace("-", " ").split())


def is_technical_inspection_attachment_label(*labels: str) -> bool:
    normalized_labels = {
        normalize_label(label)
        for label in labels
        if label
    }

    expected_labels = {
        normalize_label(label)
        for label in TECHNICAL_INSPECTION_LABELS
    }

    return bool(normalized_labels & expected_labels)
```

Lorsque la classification générale de Bedrock retourne l'une des valeurs suivantes, une seconde analyse peut être lancée avec le prompt spécialisé :

```text
TECHNICAL_INSPECTION_REPORT
TECHNICAL_INSPECTION
CONTROLE_TECHNIQUE
CONTRÔLE_TECHNIQUE
PV_CONTROLE_TECHNIQUE
```

## Données à extraire avec Claude

Claude doit extraire les informations visibles sans prendre la décision métier finale.

### Champs principaux

```json
{
  "documentType": "TECHNICAL_INSPECTION_REPORT",
  "classification": {
    "status": "MATCH",
    "confidence": 0.98,
    "reasons": []
  },
  "documentComplete": true,
  "data": {
    "registrationNumber": null,
    "vin": null,
    "reportNumber": null,
    "centerApprovalNumber": null,
    "inspectionType": "UNKNOWN",
    "inspectionDate": null,
    "initialInspectionDate": null,
    "counterVisitDeadline": null,
    "resultCode": "UNKNOWN",
    "resultLabel": null,
    "hasMinorFailures": null,
    "hasMajorFailures": null,
    "hasCriticalFailures": null
  },
  "checks": {
    "vehicleMatchesRegistrationDocument": null,
    "datesConsistent": null,
    "authenticityStatus": "NOT_VERIFIED"
  },
  "warnings": []
}
```

### Valeurs autorisées

`classification.status` :

```text
MATCH
NOT_MATCH
UNKNOWN
```

`inspectionType` :

```text
PERIODIC
COUNTER_VISIT
UNKNOWN
```

`resultCode` :

```text
A
S
R
UNKNOWN
```

### Règles à mettre dans le prompt

Claude doit :

- utiliser en priorité le résultat global explicitement imprimé ;
- extraire `A`, `S` ou `R` uniquement si le résultat est lisible ;
- conserver `UNKNOWN` si le résultat est masqué ou ambigu ;
- ne jamais convertir une défaillance mineure en résultat défavorable ;
- ne jamais calculer lui-même la conformité du document ;
- ne jamais inventer une date limite de contre-visite ;
- distinguer la date du contrôle périodique initial de la date d'une contre-visite ;
- signaler une contradiction entre le résultat global et la liste des défaillances ;
- extraire l'immatriculation et le VIN pour permettre la comparaison avec la carte grise ;
- ne jamais certifier l'authenticité du procès-verbal.

## Schéma Pydantic

Exemple avec Pydantic 2 :

```python
from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


InspectionType = Literal["PERIODIC", "COUNTER_VISIT", "UNKNOWN"]
InspectionResultCode = Literal["A", "S", "R", "UNKNOWN"]


class TechnicalInspectionClassification(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Literal["MATCH", "NOT_MATCH", "UNKNOWN"]
    confidence: float = Field(ge=0.0, le=1.0)
    reasons: list[str] = Field(default_factory=list)


class TechnicalInspectionData(BaseModel):
    model_config = ConfigDict(extra="forbid")

    registrationNumber: str | None = None
    vin: str | None = None
    reportNumber: str | None = None
    centerApprovalNumber: str | None = None

    inspectionType: InspectionType = "UNKNOWN"
    inspectionDate: date | None = None
    initialInspectionDate: date | None = None
    counterVisitDeadline: date | None = None

    resultCode: InspectionResultCode = "UNKNOWN"
    resultLabel: str | None = None

    hasMinorFailures: bool | None = None
    hasMajorFailures: bool | None = None
    hasCriticalFailures: bool | None = None


class TechnicalInspectionChecks(BaseModel):
    model_config = ConfigDict(extra="forbid")

    vehicleMatchesRegistrationDocument: bool | None = None
    datesConsistent: bool | None = None
    authenticityStatus: Literal[
        "NOT_VERIFIED",
        "SUSPICIOUS",
        "MANUAL_REVIEW_REQUIRED",
    ] = "NOT_VERIFIED"


class TechnicalInspectionAnalysis(BaseModel):
    model_config = ConfigDict(extra="forbid")

    documentType: Literal[
        "TECHNICAL_INSPECTION_REPORT",
        "OTHER_DOCUMENT",
        "UNKNOWN",
    ]
    classification: TechnicalInspectionClassification
    documentComplete: bool
    data: TechnicalInspectionData
    checks: TechnicalInspectionChecks
    warnings: list[str] = Field(default_factory=list)
```

## Statut de conformité

Les décisions produites par le code métier peuvent être limitées à :

```python
from enum import StrEnum


class TechnicalInspectionComplianceStatus(StrEnum):
    COMPLIANT = "COMPLIANT"
    NON_COMPLIANT = "NON_COMPLIANT"
    MANUAL_REVIEW_REQUIRED = "MANUAL_REVIEW_REQUIRED"
    NOT_APPLICABLE = "NOT_APPLICABLE"
```

`NOT_APPLICABLE` permet de gérer les dossiers ou véhicules pour lesquels aucun contrôle technique n'est exigé.

## Service de conformité

Le calcul suivant utilise `python-dateutil` afin d'ajouter de vrais mois calendaires :

```bash
uv add python-dateutil
```

Implémentation proposée :

```python
from dataclasses import dataclass
from datetime import date

from dateutil.relativedelta import relativedelta


@dataclass(frozen=True)
class TechnicalInspectionComplianceResult:
    status: TechnicalInspectionComplianceStatus
    reason: str
    validUntil: date | None = None


class TechnicalInspectionComplianceService:
    def evaluate(
        self,
        ct: TechnicalInspectionData,
        reference_date: date,
    ) -> TechnicalInspectionComplianceResult:
        if ct.resultCode == "R" or ct.hasCriticalFailures is True:
            return TechnicalInspectionComplianceResult(
                status=TechnicalInspectionComplianceStatus.NON_COMPLIANT,
                reason="CRITICAL_FAILURE",
            )

        initial_date = self._get_initial_inspection_date(ct)

        if ct.resultCode == "A":
            return self._evaluate_favorable(
                initial_date=initial_date,
                reference_date=reference_date,
            )

        if ct.resultCode == "S":
            return self._evaluate_major_failure(
                ct=ct,
                initial_date=initial_date,
                reference_date=reference_date,
            )

        return TechnicalInspectionComplianceResult(
            status=TechnicalInspectionComplianceStatus.MANUAL_REVIEW_REQUIRED,
            reason="RESULT_UNKNOWN",
        )

    @staticmethod
    def _get_initial_inspection_date(
        ct: TechnicalInspectionData,
    ) -> date | None:
        if ct.initialInspectionDate is not None:
            return ct.initialInspectionDate

        if ct.inspectionType == "PERIODIC":
            return ct.inspectionDate

        return None

    @staticmethod
    def _evaluate_favorable(
        initial_date: date | None,
        reference_date: date,
    ) -> TechnicalInspectionComplianceResult:
        if initial_date is None:
            return TechnicalInspectionComplianceResult(
                status=TechnicalInspectionComplianceStatus.MANUAL_REVIEW_REQUIRED,
                reason="INITIAL_INSPECTION_DATE_MISSING",
            )

        valid_until = initial_date + relativedelta(months=6)
        is_valid = reference_date < valid_until

        return TechnicalInspectionComplianceResult(
            status=(
                TechnicalInspectionComplianceStatus.COMPLIANT
                if is_valid
                else TechnicalInspectionComplianceStatus.NON_COMPLIANT
            ),
            reason=(
                "FAVORABLE_UNDER_6_MONTHS"
                if is_valid
                else "FAVORABLE_TOO_OLD"
            ),
            validUntil=valid_until,
        )

    @staticmethod
    def _evaluate_major_failure(
        ct: TechnicalInspectionData,
        initial_date: date | None,
        reference_date: date,
    ) -> TechnicalInspectionComplianceResult:
        deadline = ct.counterVisitDeadline

        if deadline is None and initial_date is not None:
            deadline = initial_date + relativedelta(months=2)

        if deadline is None:
            return TechnicalInspectionComplianceResult(
                status=TechnicalInspectionComplianceStatus.MANUAL_REVIEW_REQUIRED,
                reason="COUNTER_VISIT_DEADLINE_MISSING",
            )

        is_valid = reference_date <= deadline

        return TechnicalInspectionComplianceResult(
            status=(
                TechnicalInspectionComplianceStatus.COMPLIANT
                if is_valid
                else TechnicalInspectionComplianceStatus.NON_COMPLIANT
            ),
            reason=(
                "MAJOR_FAILURE_WITHIN_DEADLINE"
                if is_valid
                else "COUNTER_VISIT_DEADLINE_EXCEEDED"
            ),
            validUntil=deadline,
        )
```

## Comparaison avec la carte grise

Le procès-verbal doit concerner le véhicule du dossier.

Les champs à comparer en priorité sont :

1. l'immatriculation ;
2. le VIN, lorsqu'il est lisible sur les deux documents.

### Normalisation de l'immatriculation

```python
import re


def normalize_registration(value: str | None) -> str | None:
    if not value:
        return None

    normalized = re.sub(r"[^A-Z0-9]", "", value.upper())
    return normalized or None
```

Ainsi, les valeurs suivantes deviennent identiques :

```text
AB-123-CD
AB 123 CD
ab123cd
```

### Normalisation du VIN

```python
def normalize_vin(value: str | None) -> str | None:
    if not value:
        return None

    normalized = "".join(value.upper().split())
    return normalized or None
```

### Contrôle du véhicule

```python
def vehicle_matches_registration_document(
    ct: TechnicalInspectionData,
    registration_number: str | None,
    vin: str | None,
) -> bool | None:
    ct_registration = normalize_registration(ct.registrationNumber)
    expected_registration = normalize_registration(registration_number)

    ct_vin = normalize_vin(ct.vin)
    expected_vin = normalize_vin(vin)

    if ct_registration and expected_registration:
        if ct_registration != expected_registration:
            return False

    if ct_vin and expected_vin:
        if ct_vin != expected_vin:
            return False

    if (
        ct_registration
        and expected_registration
    ) or (
        ct_vin
        and expected_vin
    ):
        return True

    return None
```

Décision conseillée :

- `False` : document non conforme, car il concerne un autre véhicule ;
- `True` : poursuivre le contrôle des dates et du résultat ;
- `None` : vérification manuelle, car aucun identifiant commun n'est suffisamment lisible.

## Ordre des contrôles

Le processor peut appliquer les vérifications dans cet ordre :

```text
1. Le document est-il un procès-verbal de contrôle technique ?
2. Le document est-il suffisamment lisible et complet ?
3. L'immatriculation ou le VIN correspond-il à la carte grise ?
4. Le résultat global A, S ou R est-il lisible ?
5. Les dates indispensables sont-elles lisibles et cohérentes ?
6. La règle de conformité déterministe peut-elle être appliquée ?
7. Sinon, le dossier est-il envoyé en vérification manuelle ?
```

Exemple d'orchestration simplifiée :

```python
async def process_technical_inspection(
    images: list[bytes],
    demand,
    registration_document,
):
    analysis = await bedrock_service.analyze_document(
        images=images,
        prompt_name=TECHNICAL_INSPECTION_PROMPT,
        response_model=TechnicalInspectionAnalysis,
    )

    if analysis.classification.status != "MATCH":
        return {
            "status": "MANUAL_REVIEW_REQUIRED",
            "reason": "DOCUMENT_NOT_RECOGNIZED",
            "analysis": analysis.model_dump(mode="json"),
        }

    vehicle_matches = vehicle_matches_registration_document(
        ct=analysis.data,
        registration_number=registration_document.registrationNumber,
        vin=registration_document.vin,
    )

    if vehicle_matches is False:
        return {
            "status": "NON_COMPLIANT",
            "reason": "VEHICLE_MISMATCH",
            "analysis": analysis.model_dump(mode="json"),
        }

    if vehicle_matches is None:
        return {
            "status": "MANUAL_REVIEW_REQUIRED",
            "reason": "VEHICLE_IDENTIFIER_MISSING",
            "analysis": analysis.model_dump(mode="json"),
        }

    compliance = TechnicalInspectionComplianceService().evaluate(
        ct=analysis.data,
        reference_date=demand.submitted_at.date(),
    )

    return {
        "status": compliance.status,
        "reason": compliance.reason,
        "validUntil": compliance.validUntil,
        "analysis": analysis.model_dump(mode="json"),
    }
```

## Gestion des véhicules dispensés

Avant de refuser un dossier parce qu'aucun contrôle technique n'a été fourni, le code métier doit vérifier si le document est réellement requis.

Cette décision dépend notamment :

- du type de démarche ;
- de la catégorie du véhicule ;
- de sa date de première mise en circulation ;
- de son âge à la date de la demande ;
- de son éventuel statut de véhicule de collection ;
- des exemptions prévues par la réglementation.

Le résultat recommandé est :

```text
NOT_APPLICABLE
```

lorsque le contrôle technique n'est pas requis pour le dossier traité.

Cette vérification doit être réalisée par Python ou Symfony à partir de la demande et de la carte grise, jamais par Claude à partir de l'apparence du véhicule.

## Codes de décision conseillés

```text
FAVORABLE_UNDER_6_MONTHS
FAVORABLE_TOO_OLD
MAJOR_FAILURE_WITHIN_DEADLINE
COUNTER_VISIT_DEADLINE_EXCEEDED
CRITICAL_FAILURE
RESULT_UNKNOWN
INITIAL_INSPECTION_DATE_MISSING
COUNTER_VISIT_DEADLINE_MISSING
DOCUMENT_NOT_RECOGNIZED
DOCUMENT_INCOMPLETE
VEHICLE_MISMATCH
VEHICLE_IDENTIFIER_MISSING
TECHNICAL_INSPECTION_NOT_REQUIRED
```

Ces codes peuvent être enregistrés en base, transmis au webhook et traduits côté Symfony pour afficher un message compréhensible.

## Cas de test indispensables

| Cas | Résultat attendu |
|---|---|
| `A`, aucun défaut, contrôle de moins de 6 mois | `COMPLIANT` |
| `A`, défaillances mineures uniquement, contrôle de moins de 6 mois | `COMPLIANT` |
| `A`, date exactement égale à la limite des 6 mois | `NON_COMPLIANT` |
| `A`, contrôle de plus de 6 mois | `NON_COMPLIANT` |
| `S`, demande avant la date limite de contre-visite | `COMPLIANT` |
| `S`, demande le jour de la date limite | `COMPLIANT` |
| `S`, demande après la date limite | `NON_COMPLIANT` |
| `R`, contrôle réalisé le jour même | `NON_COMPLIANT` selon la règle du projet |
| Résultat illisible | `MANUAL_REVIEW_REQUIRED` |
| Date du contrôle illisible | `MANUAL_REVIEW_REQUIRED` |
| Contre-visite sans date initiale ni date limite | `MANUAL_REVIEW_REQUIRED` |
| Immatriculation différente de la carte grise | `NON_COMPLIANT` |
| Immatriculation illisible mais VIN identique | Poursuite du contrôle |
| Immatriculation et VIN tous les deux illisibles | `MANUAL_REVIEW_REQUIRED` |
| Contrôle technique non requis pour la démarche | `NOT_APPLICABLE` |

Exemple de test unitaire :

```python
from datetime import date


def test_favorable_under_six_months_is_compliant():
    ct = TechnicalInspectionData(
        inspectionType="PERIODIC",
        inspectionDate=date(2026, 4, 15),
        resultCode="A",
    )

    result = TechnicalInspectionComplianceService().evaluate(
        ct=ct,
        reference_date=date(2026, 8, 26),
    )

    assert result.status == TechnicalInspectionComplianceStatus.COMPLIANT
    assert result.reason == "FAVORABLE_UNDER_6_MONTHS"


def test_critical_failure_is_always_rejected():
    ct = TechnicalInspectionData(
        inspectionType="PERIODIC",
        inspectionDate=date(2026, 8, 26),
        resultCode="R",
    )

    result = TechnicalInspectionComplianceService().evaluate(
        ct=ct,
        reference_date=date(2026, 8, 26),
    )

    assert result.status == TechnicalInspectionComplianceStatus.NON_COMPLIANT
    assert result.reason == "CRITICAL_FAILURE"
```

## Exemple de résultat final transmis à Symfony

```json
{
  "documentType": "TECHNICAL_INSPECTION_REPORT",
  "classification": {
    "status": "MATCH",
    "confidence": 0.98
  },
  "compliance": {
    "status": "COMPLIANT",
    "reason": "MAJOR_FAILURE_WITHIN_DEADLINE",
    "validUntil": "2026-09-12"
  },
  "vehicle": {
    "matchesRegistrationDocument": true
  },
  "data": {
    "registrationNumber": "AB-123-CD",
    "vin": "VF000000000000000",
    "inspectionType": "PERIODIC",
    "inspectionDate": "2026-07-12",
    "initialInspectionDate": "2026-07-12",
    "counterVisitDeadline": "2026-09-12",
    "resultCode": "S",
    "resultLabel": "Défavorable pour défaillances majeures"
  }
}
```

## Points de vigilance

- Ne jamais laisser Claude calculer seul les six mois ou les deux mois.
- Ne pas utiliser 180 ou 60 jours à la place de mois calendaires.
- Ne pas considérer une défaillance mineure comme un résultat défavorable.
- Ne pas accepter un résultat critique, même si le procès-verbal date du jour, selon la règle métier retenue par le projet.
- Utiliser la date limite imprimée lorsqu'elle est disponible.
- Ne pas redémarrer le délai de deux mois à chaque contre-visite.
- Comparer le procès-verbal avec la carte grise avant d'évaluer les dates.
- Utiliser la date de dépôt du dossier, et non la date d'exécution du worker.
- Envoyer en vérification manuelle toute donnée indispensable illisible ou contradictoire.
- Ne jamais certifier l'authenticité du document à partir d'une simple image.

## Sources officielles

- [Service-Public — Immatriculer un véhicule d'occasion](https://www.service-public.fr/particuliers/vosdroits/F1050)
- [Service-Public — Contrôle technique d'une voiture](https://www.service-public.fr/particuliers/vosdroits/F2878)
- [Légifrance — Article 7 de l'arrêté du 18 juin 1991](https://www.legifrance.gouv.fr/loda/article_lc/LEGIARTI000034159611/2026-07-22)

