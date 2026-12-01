"""Structured phase 3 output, independent of individual OCR contracts."""
from typing import Annotated, Literal
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

Status = Literal['COMPLIANT', 'NON_COMPLIANT', 'MANUAL_REVIEW_REQUIRED']


class StrictModel(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)


ReadableText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
AttachmentSummary = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]


class AttachmentReview(StrictModel):
    id: str
    status: Status
    summary: AttachmentSummary


class ReviewCheck(StrictModel):
    checkId: str
    point: ReadableText
    documents: list[ReadableText] = Field(min_length=1)
    status: Status
    explanation: ReadableText


class PrerequisiteBlocker(StrictModel):
    attachmentId: str | None
    code: str
    fields: list[str] = Field(default_factory=list)


ConfidenceScore = Annotated[float, Field(ge=0, le=1, allow_inf_nan=False)]


class Phase3Review(StrictModel):
    phase: Literal[3] = 3
    demandId: int | None
    scenario: str | None = Field(default=None, description='STANDARD, HOSTED, HOSTING_DECLARED_BUT_JDD_IN_HOLDER_NAME, CHANGE_OWNER_STANDARD, UNSUPPORTED_CASE ou UNDETERMINED ; conserver les autres scénarios existants.')
    status: Status
    attachmentReviews: list[AttachmentReview] = Field(default_factory=list)
    score: ConfidenceScore | None = None
    hostingExceptionApplied: bool | None = None
    checks: list[ReviewCheck]
    prerequisiteBlockers: list[PrerequisiteBlocker]
    manualReviewReasons: list[str]
    summary: ReadableText


class CSAPhase3Review(Phase3Review):
    """CSA decision with an indicative AI confidence, independent of status."""
    status: Status | Literal['NOT_APPLICABLE']
    score: ConfidenceScore = Field(description="Confiance de l’IA dans sa décision de phase 3, de 0 à 1 ; indépendante du statut et sans effet sur la décision.")
