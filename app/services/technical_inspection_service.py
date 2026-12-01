import calendar
import re
import unicodedata
from datetime import date

from app.schemas.technical_inspection import (
    TechnicalInspectionComplianceResult,
    TechnicalInspectionComplianceStatus,
    TechnicalInspectionData,
)


TECHNICAL_INSPECTION_PROMPT = "controle_technique_system_prompt"
TECHNICAL_INSPECTION_LABELS = {
    "controle technique",
    "proces verbal controle technique",
    "pv controle technique",
    "contre visite",
    "technical inspection",
}
TECHNICAL_INSPECTION_DOCUMENT_TYPES = {
    "technical inspection report",
    "technical inspection",
    "controle technique",
    "pv controle technique",
}


def normalize_label(value: str | None) -> str:
    normalized = unicodedata.normalize("NFKD", value or "")
    without_accents = "".join(
        character for character in normalized if not unicodedata.combining(character)
    )
    return " ".join(
        without_accents.casefold().replace("_", " ").replace("-", " ").split()
    )


def is_technical_inspection_attachment_label(*labels: str) -> bool:
    combined = normalize_label(" ".join(labels))
    return any(expected in combined for expected in TECHNICAL_INSPECTION_LABELS)


def prompt_for_technical_inspection_classification(result: dict) -> str | None:
    document_type = normalize_label(str(result.get("documentType", "")))
    if any(expected in document_type for expected in TECHNICAL_INSPECTION_DOCUMENT_TYPES):
        return TECHNICAL_INSPECTION_PROMPT
    return None


def normalize_registration(value: str | None) -> str | None:
    if not value:
        return None
    normalized = re.sub(r"[^A-Z0-9]", "", value.upper())
    return normalized or None


def normalize_vin(value: str | None) -> str | None:
    if not value:
        return None
    normalized = re.sub(r"[^A-Z0-9]", "", value.upper())
    return normalized or None


def vehicle_matches_registration_document(
    ct: TechnicalInspectionData,
    registration_number: str | None,
    vin: str | None,
) -> bool | None:
    pairs = (
        (normalize_registration(ct.registrationNumber), normalize_registration(registration_number)),
        (normalize_vin(ct.vin), normalize_vin(vin)),
    )
    comparable = False
    for actual, expected in pairs:
        if actual and expected:
            comparable = True
            if actual != expected:
                return False
    return True if comparable else None


def add_calendar_months(value: date, months: int) -> date:
    month_index = value.month - 1 + months
    year = value.year + month_index // 12
    month = month_index % 12 + 1
    day = min(value.day, calendar.monthrange(year, month)[1])
    return date(year, month, day)


class TechnicalInspectionComplianceService:
    def evaluate(
        self, ct: TechnicalInspectionData, reference_date: date
    ) -> TechnicalInspectionComplianceResult:
        contradiction = self._has_result_contradiction(ct)
        if contradiction:
            return self._result("MANUAL_REVIEW_REQUIRED", "RESULT_FAILURES_CONTRADICTION")

        if ct.resultCode == "R":
            return self._result("NON_COMPLIANT", "CRITICAL_FAILURE")

        initial_date = self._initial_date(ct)
        if ct.resultCode == "A":
            if initial_date is None:
                return self._result("MANUAL_REVIEW_REQUIRED", "INITIAL_INSPECTION_DATE_MISSING")
            valid_until = add_calendar_months(initial_date, 6)
            if reference_date < valid_until:
                return self._result("COMPLIANT", "FAVORABLE_UNDER_6_MONTHS", valid_until)
            return self._result("NON_COMPLIANT", "FAVORABLE_TOO_OLD", valid_until)

        if ct.resultCode == "S":
            deadline = ct.counterVisitDeadline
            if deadline is None and initial_date is not None:
                deadline = add_calendar_months(initial_date, 2)
            if deadline is None:
                return self._result("MANUAL_REVIEW_REQUIRED", "COUNTER_VISIT_DEADLINE_MISSING")
            if reference_date <= deadline:
                return self._result("COMPLIANT", "MAJOR_FAILURE_WITHIN_DEADLINE", deadline)
            return self._result("NON_COMPLIANT", "COUNTER_VISIT_DEADLINE_EXCEEDED", deadline)

        return self._result("MANUAL_REVIEW_REQUIRED", "RESULT_UNKNOWN")

    @staticmethod
    def _initial_date(ct: TechnicalInspectionData) -> date | None:
        if ct.initialInspectionDate is not None:
            return ct.initialInspectionDate
        if ct.inspectionType == "PERIODIC":
            return ct.inspectionDate
        return None

    @staticmethod
    def _has_result_contradiction(ct: TechnicalInspectionData) -> bool:
        if ct.resultCode == "A":
            return ct.hasMajorFailures is True or ct.hasCriticalFailures is True
        if ct.resultCode == "S":
            return ct.hasCriticalFailures is True
        if ct.resultCode == "R":
            return ct.hasCriticalFailures is False
        return False

    @staticmethod
    def _result(status: str, reason: str, valid_until: date | None = None):
        return TechnicalInspectionComplianceResult(
            status=TechnicalInspectionComplianceStatus(status),
            reason=reason,
            validUntil=valid_until,
        )

