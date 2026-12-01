from datetime import date
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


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
    inspectionType: Literal["PERIODIC", "COUNTER_VISIT", "UNKNOWN"] = "UNKNOWN"
    inspectionDate: date | None = None
    initialInspectionDate: date | None = None
    counterVisitDeadline: date | None = None
    resultCode: Literal["A", "S", "R", "UNKNOWN"] = "UNKNOWN"
    resultLabel: str | None = None
    hasMinorFailures: bool | None = None
    hasMajorFailures: bool | None = None
    hasCriticalFailures: bool | None = None


class TechnicalInspectionChecks(BaseModel):
    model_config = ConfigDict(extra="forbid")

    datesConsistent: bool | None = None
    authenticityStatus: Literal[
        "NOT_VERIFIED", "SUSPICIOUS", "MANUAL_REVIEW_REQUIRED"
    ] = "NOT_VERIFIED"


class TechnicalInspectionAnalysis(BaseModel):
    model_config = ConfigDict(extra="forbid")

    documentType: Literal[
        "TECHNICAL_INSPECTION_REPORT", "OTHER_DOCUMENT", "UNKNOWN"
    ]
    classification: TechnicalInspectionClassification
    documentComplete: bool
    data: TechnicalInspectionData
    checks: TechnicalInspectionChecks
    warnings: list[str] = Field(default_factory=list)


class TechnicalInspectionComplianceStatus(StrEnum):
    COMPLIANT = "COMPLIANT"
    NON_COMPLIANT = "NON_COMPLIANT"
    MANUAL_REVIEW_REQUIRED = "MANUAL_REVIEW_REQUIRED"


class TechnicalInspectionComplianceResult(BaseModel):
    status: TechnicalInspectionComplianceStatus
    reason: str
    validUntil: date | None = None

