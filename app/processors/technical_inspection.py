from datetime import date
from typing import Any

from pydantic import ValidationError

from app.schemas.technical_inspection import TechnicalInspectionAnalysis
from app.services.technical_inspection_service import (
    TECHNICAL_INSPECTION_PROMPT,
    TechnicalInspectionComplianceService,
    vehicle_matches_registration_document,
)


class TechnicalInspectionProcessor:
    def __init__(self, bedrock_service: Any | None = None) -> None:
        self.bedrock_service = bedrock_service
        self.compliance_service = TechnicalInspectionComplianceService()

    def analyse_from_s3(self, s3, s3_key: str, **context: Any) -> dict[str, Any]:
        if self.bedrock_service is None:
            raise RuntimeError("Un service Bedrock est requis pour analyser un fichier S3")
        raw = self.bedrock_service.analyse_from_s3(
            s3,
            s3_key,
            prompt_name=TECHNICAL_INSPECTION_PROMPT,
            response_model=TechnicalInspectionAnalysis,
        )
        return self.process_analysis(raw, **context)

    def process_analysis(
        self,
        raw_analysis: dict[str, Any],
        *,
        registration_number: str | None,
        vin: str | None,
        reference_date: date,
        inspection_required: bool = True,
    ) -> dict[str, Any]:
        if not inspection_required:
            return {"analysis": raw_analysis}

        extraction = dict(raw_analysis)
        metadata = {
            key: extraction.pop(key)
            for key in ("source", "imageQuality")
            if key in extraction
        }
        try:
            analysis = TechnicalInspectionAnalysis.model_validate(extraction)
        except ValidationError as exc:
            return self._response(
                "MANUAL_REVIEW_REQUIRED",
                "INVALID_EXTRACTION",
                validationErrors=exc.errors(include_url=False),
            )

        dumped_analysis = analysis.model_dump(mode="json")
        if analysis.documentType != "TECHNICAL_INSPECTION_REPORT" or analysis.classification.status != "MATCH":
            return self._response("MANUAL_REVIEW_REQUIRED", "DOCUMENT_NOT_RECOGNIZED", analysis=dumped_analysis)
        if not analysis.documentComplete:
            return self._response("MANUAL_REVIEW_REQUIRED", "DOCUMENT_INCOMPLETE", analysis=dumped_analysis)
        if analysis.checks.authenticityStatus != "NOT_VERIFIED":
            return self._response("MANUAL_REVIEW_REQUIRED", "DOCUMENT_SUSPICIOUS", analysis=dumped_analysis)
        if analysis.checks.datesConsistent is False:
            return self._response("MANUAL_REVIEW_REQUIRED", "DATES_INCONSISTENT", analysis=dumped_analysis)

        vehicle_matches = vehicle_matches_registration_document(
            analysis.data, registration_number, vin
        )
        if vehicle_matches is False:
            return self._response("NON_COMPLIANT", "VEHICLE_MISMATCH", analysis=dumped_analysis)
        if vehicle_matches is None:
            return self._response("MANUAL_REVIEW_REQUIRED", "VEHICLE_IDENTIFIER_MISSING", analysis=dumped_analysis)

        compliance = self.compliance_service.evaluate(analysis.data, reference_date)
        return self._response(
            compliance.status.value,
            compliance.reason,
            validUntil=compliance.validUntil.isoformat() if compliance.validUntil else None,
            vehicle={"matchesRegistrationDocument": True},
            analysis=dumped_analysis,
            metadata=metadata,
        )

    @staticmethod
    def _response(status: str, reason: str, **values: Any) -> dict[str, Any]:
        compliance = {"status": status, "reason": reason}
        if "validUntil" in values:
            compliance["validUntil"] = values.pop("validUntil")
        return {"compliance": compliance, **values}
