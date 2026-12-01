"""FFVE phase 1: reconnaissance et lecture, sans décision de conformité."""
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

Presence = Literal['present', 'absent', 'undetermined']


class FFVEContractError(ValueError):
    pass


class Contract(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)


class Evidence(Contract):
    ffveLogo: Presence
    attestationTitle: Presence
    presidentSignatureBox: Presence
    presidentSignature: Presence
    signatureStampBox: Presence
    signatureInStampBox: Presence
    stampInBox: Presence


class Identification(Contract):
    status: Literal['identified', 'other_document', 'undetermined']
    detectedDocument: str = Field(min_length=1, max_length=120, pattern=r'^[^\r\n<>]+$')
    identityConfidence: float | None = Field(ge=0, le=1, allow_inf_nan=False)
    evidence: Evidence


class FFVEField(Contract):
    label: str
    rawValue: str | None
    normalizedValue: str | None
    readingStatus: Literal['readable', 'partially_readable', 'unreadable', 'empty', 'ambiguous']
    page: int = Field(ge=1)
    confidence: float | None = Field(ge=0, le=1, allow_inf_nan=False)


class PageText(Contract):
    page: int = Field(ge=1)
    text: str


class ReadingIssue(Contract):
    page: int | None = Field(ge=1)
    field: str | None
    issue: str


class FFVEData(BaseModel):
    model_config = ConfigDict(extra='allow', strict=True)
    fields: list[FFVEField]
    fullTextByPage: list[PageText]


class FFVEAnalysis(Contract):
    documentType: Literal['FFVE_CERTIFICATE']
    identification: Identification
    # Limite temporairement désactivée : max_length=500
    summary: str = Field(min_length=1, pattern=r"\S", description="Résumé court en français de l’identification et de la lecture FFVE, sans décision de conformité.")
    data: FFVEData
    extractionConfidence: float | None = Field(ge=0, le=1, allow_inf_nan=False)
    readingIssues: list[ReadingIssue]

    @model_validator(mode='after')
    def validate_identification(self):
        identity = self.identification
        if identity.status == 'identified' and identity.detectedDocument != 'Attestation FFVE':
            raise ValueError('Invalid FFVE identification label')
        if identity.status == 'undetermined' and identity.detectedDocument != 'Document non identifiable':
            raise ValueError('Invalid undetermined label')
        if identity.status == 'other_document' and (
            self.data.fields or self.data.fullTextByPage or self.extractionConfidence is not None
        ):
            raise ValueError('Other documents must not be extracted as FFVE')
        pages = [page.page for page in self.data.fullTextByPage]
        if len(pages) != len(set(pages)):
            raise ValueError('Duplicate logical pages')
        return self

    def validate_pages(self, count: int):
        pages = [p.page for p in self.data.fullTextByPage]
        if self.identification.status == 'identified' and sorted(pages) != list(range(1, count + 1)):
            raise FFVEContractError('FFVE transcription must cover every logical page')
        if any(p > count for p in pages + [f.page for f in self.data.fields] +
               [i.page for i in self.readingIssues if i.page is not None]):
            raise FFVEContractError('FFVE page outside source document')
