import unittest
from datetime import date

from app.processors.technical_inspection import TechnicalInspectionProcessor
from app.schemas.technical_inspection import TechnicalInspectionData
from app.services.technical_inspection_service import (
    TECHNICAL_INSPECTION_PROMPT,
    TechnicalInspectionComplianceService,
    add_calendar_months,
    is_technical_inspection_attachment_label,
    prompt_for_technical_inspection_classification,
    vehicle_matches_registration_document,
)


def analysis(**data_overrides):
    data = {
        "registrationNumber": "AB-123-CD",
        "vin": "VF000000000000000",
        "inspectionType": "PERIODIC",
        "inspectionDate": "2026-04-15",
        "resultCode": "A",
    }
    data.update(data_overrides)
    return {
        "documentType": "TECHNICAL_INSPECTION_REPORT",
        "classification": {"status": "MATCH", "confidence": 0.98, "reasons": []},
        "documentComplete": True,
        "data": data,
        "checks": {"datesConsistent": True, "authenticityStatus": "NOT_VERIFIED"},
        "warnings": [],
    }


class TechnicalInspectionRoutingTests(unittest.TestCase):
    def test_recognizes_accented_attachment_label(self):
        self.assertTrue(is_technical_inspection_attachment_label("Procès-verbal de contrôle technique"))

    def test_routes_classification_to_specialized_prompt(self):
        self.assertEqual(
            prompt_for_technical_inspection_classification({"documentType": "PV_CONTROLE_TECHNIQUE"}),
            TECHNICAL_INSPECTION_PROMPT,
        )


class TechnicalInspectionComplianceTests(unittest.TestCase):
    def setUp(self):
        self.service = TechnicalInspectionComplianceService()

    def test_calendar_months_clamp_end_of_month(self):
        self.assertEqual(add_calendar_months(date(2026, 8, 31), 6), date(2027, 2, 28))

    def test_favorable_under_six_months_is_compliant(self):
        ct = TechnicalInspectionData(inspectionType="PERIODIC", inspectionDate=date(2026, 4, 15), resultCode="A")
        result = self.service.evaluate(ct, date(2026, 8, 26))
        self.assertEqual(result.status.value, "COMPLIANT")

    def test_favorable_at_exact_limit_is_not_compliant(self):
        ct = TechnicalInspectionData(inspectionType="PERIODIC", inspectionDate=date(2026, 2, 26), resultCode="A")
        result = self.service.evaluate(ct, date(2026, 8, 26))
        self.assertEqual(result.reason, "FAVORABLE_TOO_OLD")

    def test_major_failure_is_valid_on_printed_deadline(self):
        ct = TechnicalInspectionData(resultCode="S", counterVisitDeadline=date(2026, 8, 26))
        result = self.service.evaluate(ct, date(2026, 8, 26))
        self.assertEqual(result.status.value, "COMPLIANT")

    def test_critical_result_is_rejected(self):
        result = self.service.evaluate(TechnicalInspectionData(resultCode="R"), date(2026, 8, 26))
        self.assertEqual(result.reason, "CRITICAL_FAILURE")

    def test_ocr_contradiction_requires_review(self):
        ct = TechnicalInspectionData(resultCode="A", hasCriticalFailures=True)
        result = self.service.evaluate(ct, date(2026, 8, 26))
        self.assertEqual(result.reason, "RESULT_FAILURES_CONTRADICTION")

    def test_vehicle_can_match_with_vin_only(self):
        ct = TechnicalInspectionData(vin="VF0 000-00000000000")
        self.assertTrue(vehicle_matches_registration_document(ct, None, "VF000000000000000"))


class TechnicalInspectionProcessorTests(unittest.TestCase):
    def setUp(self):
        self.processor = TechnicalInspectionProcessor()

    def test_complete_matching_document_is_evaluated(self):
        raw = analysis()
        raw["source"] = {"s3Key": "technical-inspection.jpg"}
        raw["imageQuality"] = {"readable": True}
        result = self.processor.process_analysis(
            raw, registration_number="AB123CD", vin=None, reference_date=date(2026, 8, 26)
        )
        self.assertEqual(result["compliance"]["status"], "COMPLIANT")
        self.assertEqual(result["compliance"]["validUntil"], "2026-10-15")
        self.assertEqual(result["metadata"]["source"]["s3Key"], "technical-inspection.jpg")

    def test_incomplete_document_requires_review(self):
        raw = analysis()
        raw["documentComplete"] = False
        result = self.processor.process_analysis(
            raw, registration_number="AB123CD", vin=None, reference_date=date(2026, 8, 26)
        )
        self.assertEqual(result["compliance"]["reason"], "DOCUMENT_INCOMPLETE")

    def test_vehicle_mismatch_is_rejected(self):
        result = self.processor.process_analysis(
            analysis(), registration_number="ZZ999ZZ", vin=None, reference_date=date(2026, 8, 26)
        )
        self.assertEqual(result["compliance"]["reason"], "VEHICLE_MISMATCH")

    def test_not_required_short_circuits_extraction_validation(self):
        result = self.processor.process_analysis(
            {}, registration_number=None, vin=None, reference_date=date(2026, 8, 26), inspection_required=False
        )
        self.assertNotIn("compliance", result)


if __name__ == "__main__":
    unittest.main()
