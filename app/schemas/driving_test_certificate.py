"""CEPC : identification et extraction uniquement, sans conformité."""
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.schemas.phase3_review import Status


class ExtractionContract(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)


class RestrictionCode(ExtractionContract):
    code: str
    label: str | None


class DrivingTestCertificateData(ExtractionContract):
    documentTitle: str | None
    validityStartDate: str | None
    holderLastName: str | None
    holderFirstNames: str | None
    nephNumber: str | None
    examResult: str | None
    examDate: str | None
    licenceCategory: str | None
    examinerCode: str | None
    restrictionCodes: list[RestrictionCode] | None


class ExtractionObservation(ExtractionContract):
    field: Literal[
        'document', 'documentTitle', 'validityStartDate', 'holderLastName',
        'holderFirstNames', 'nephNumber', 'examResult', 'examDate',
        'licenceCategory', 'examinerCode', 'restrictionCodes',
    ]
    issue: Literal['absent', 'unreadable', 'ambiguous', 'conflicting', 'identification']
    detail: str


class CertificateVisualCheck(ExtractionContract):
    code: Literal['readability', 'completeness']
    status: Literal['COMPLIANT', 'MANUAL_REVIEW_REQUIRED']
    reason: str
    evidence: str
    pages: list[int] = Field(default_factory=list)


class DrivingTestCertificateAnalysis(ExtractionContract):
    documentType: Literal['DRIVING_TEST_CERTIFICATE'] | None
    identificationStatus: Literal['identified', 'not_identified', 'uncertain']
    # Limite temporairement désactivée : max_length=500
    summary: str = Field(min_length=1, pattern=r"\S", description="Résumé court en français des constats réels d’identification et de lecture du CEPC, sans anticiper les contrôles de conformité calculés en phase 2.")
    data: DrivingTestCertificateData
    observations: list[ExtractionObservation]
    confidence: float | None = Field(default=None, ge=0, le=1, allow_inf_nan=False)
    visualChecks: list[CertificateVisualCheck] = Field(default_factory=list)

    @model_validator(mode='after')
    def consistent_identification(self):
        if (self.identificationStatus == 'identified') != (self.documentType is not None):
            raise ValueError('Inconsistent CEPC identification')
        codes = [check.code for check in self.visualChecks]
        if len(codes) != len(set(codes)):
            raise ValueError('Duplicate CEPC visual checks')
        return self

    def to_dict(self, fields: list[str] | None = None) -> dict:
        result = self.model_dump(mode='json')
        return result if not fields else {
            key: value for key, value in result.items() if key in fields or key == 'documentType'
        }


class CertificateCheck(ExtractionContract):
    code: str
    status: Status
    reason: str
    evidence: str
    pages: list[int] = Field(default_factory=list)


class CertificateValidity(ExtractionContract):
    referenceDate: str
    validityStartDate: str | None
    effectiveExpiryDate: str | None
    rule: str
    status: Status
    reason: str
    expiryDayIncluded: bool | None


class DrivingTestCertificateResult(DrivingTestCertificateAnalysis):
    """Sortie individuelle complète ; identification distincte de la conformité."""
    status: Status
    checks: list[CertificateCheck]
    warnings: list[str]
    uncertainties: list[str]
    validity: CertificateValidity
