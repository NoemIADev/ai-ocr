"""Règles CEPC locales et dates fixes ; aucun appel Bedrock réel."""
import unittest
from datetime import date
from unittest.mock import AsyncMock, Mock, patch

from app.schemas.driving_test_certificate import DrivingTestCertificateAnalysis, DrivingTestCertificateResult
from app.services.driving_test_certificate_service import DrivingTestCertificateRules, evaluate_certificate
from app.services.demand_review_service import review
from app.services.document_analysis_service import review_documents
from app.schemas.demand import DemandPayload
from app import worker_test
from types import SimpleNamespace
import asyncio
from contextlib import redirect_stdout
import io
from test_driving_test_certificate import certificate, classification, licence


# Règles explicitement fournies par le test, pas des règles métier déduites pour la production.
TEST_RULES = DrivingTestCertificateRules(required_fields=('holderLastName', 'holderFirstNames',
    'nephNumber', 'examResult', 'validityStartDate', 'licenceCategory'),
    accepted_exam_results=('FAVORABLE',), expiry_day_included=True)


def extraction(start='2026-06-29', result='FAVORABLE'):
    raw = certificate()
    raw['data'].update(validityStartDate=start, examDate='2026-06-29', examResult=result)
    raw['data']['licenceCategory'] = 'B'
    raw['visualChecks'] = [dict(code=code, status='COMPLIANT', reason='Constat visuel étayé',
                                evidence='Page CEPC entière lisible', pages=[1])
                           for code in ('readability', 'completeness')]
    return DrivingTestCertificateAnalysis.model_validate(raw)


class CEPCComplianceTests(unittest.TestCase):
    def test_certificate_compliant_with_explicit_rules(self):
        output = evaluate_certificate(extraction(), date(2026, 10, 14), TEST_RULES)
        self.assertEqual(output.status, 'COMPLIANT')
        self.assertTrue(all(c.status == 'COMPLIANT' for c in output.checks))
        self.assertEqual(output.summary, extraction().summary)
        self.assertEqual(output.validity.effectiveExpiryDate, '2026-10-29')
        self.assertEqual(output.identificationStatus, 'identified')
        self.assertIsNone(output.confidence)

    def test_405_with_actual_available_rules_reports_missing_rules(self):
        output = evaluate_certificate(extraction(), date(2026, 10, 14))
        self.assertEqual(output.data.licenceCategory, 'B')
        self.assertEqual(output.data.restrictionCodes[0].code, '01.06')
        self.assertEqual(output.validity.status, 'COMPLIANT')
        self.assertEqual(output.validity.effectiveExpiryDate, '2026-10-29')
        self.assertEqual(output.status, 'MANUAL_REVIEW_REQUIRED')
        self.assertEqual({c.code for c in output.checks if c.status == 'MANUAL_REVIEW_REQUIRED'},
                         {'required_fields', 'exam_result'})

    def test_expired_certificate_and_future_start(self):
        for reference in (date(2026, 10, 30), date(2026, 6, 28)):
            output = evaluate_certificate(extraction(), reference)
            self.assertEqual(output.validity.status, 'NON_COMPLIANT')
            self.assertEqual(output.status, 'NON_COMPLIANT')
            self.assertIn(output.validity.reason, output.summary)
            self.assertEqual(output.identificationStatus, 'identified')

    def test_calendar_boundaries_and_end_of_month(self):
        for start, end in [('2026-10-31', '2027-02-28'), ('2023-10-31', '2024-02-29'),
                           ('2026-06-29', '2026-10-29')]:
            reference = date.fromisoformat(end)
            output = evaluate_certificate(extraction(start), reference, TEST_RULES)
            self.assertEqual(output.validity.effectiveExpiryDate, end)
            self.assertEqual(output.validity.status, 'COMPLIANT')
            exclusive = DrivingTestCertificateRules(expiry_day_included=False)
            self.assertEqual(evaluate_certificate(extraction(start), reference, exclusive).validity.status, 'NON_COMPLIANT')
            default = evaluate_certificate(extraction(start), reference)
            self.assertEqual(default.validity.status, 'COMPLIANT')
            self.assertTrue(default.validity.expiryDayIncluded)
            unknown_boundary = DrivingTestCertificateRules(expiry_day_included=None)
            self.assertEqual(evaluate_certificate(extraction(start), reference, unknown_boundary).validity.status, 'MANUAL_REVIEW_REQUIRED')
        self.assertEqual(evaluate_certificate(extraction(), date(2026, 6, 29), TEST_RULES).validity.status, 'COMPLIANT')

    def test_missing_invalid_unreadable_date_never_uses_exam_date(self):
        for start in (None, '29/06/2026', '2026-02-30', '2026-06'):
            output = evaluate_certificate(extraction(start), date(2026, 10, 14), TEST_RULES)
            self.assertEqual(output.validity.status, 'MANUAL_REVIEW_REQUIRED')
            self.assertIsNone(output.validity.effectiveExpiryDate)
        raw = extraction().model_dump()
        raw['observations'] = [dict(field='validityStartDate', issue='unreadable', detail='Chiffre illisible')]
        output = evaluate_certificate(DrivingTestCertificateAnalysis.model_validate(raw), date(2026, 10, 14), TEST_RULES)
        self.assertIsNone(output.validity.effectiveExpiryDate)
        self.assertEqual(output.status, 'MANUAL_REVIEW_REQUIRED')

    def test_unidentified_and_uncertain_certificate_not_rejected_as_card(self):
        for status in ('not_identified', 'uncertain'):
            raw = extraction().model_dump(); raw.update(documentType=None, identificationStatus=status)
            output = evaluate_certificate(DrivingTestCertificateAnalysis.model_validate(raw), date(2026, 10, 14), TEST_RULES)
            self.assertEqual(output.status, 'MANUAL_REVIEW_REQUIRED')
            self.assertEqual(output.validity.status, 'MANUAL_REVIEW_REQUIRED')
            self.assertNotIn('front_back', [c.code for c in output.checks])

    def test_observations_confidence_data_checks_and_validity_serialized(self):
        raw = extraction().model_dump(); raw['confidence'] = 0.82
        raw['observations'] = [dict(field='examinerCode', issue='ambiguous', detail='Code partiel')]
        output = evaluate_certificate(DrivingTestCertificateAnalysis.model_validate(raw), date(2026, 10, 14), TEST_RULES)
        restored = DrivingTestCertificateResult.model_validate(output.to_dict())
        self.assertEqual(restored.data.model_dump(), raw['data'])
        self.assertEqual(restored.confidence, 0.82)
        self.assertEqual(restored.observations[0].detail, 'Code partiel')
        self.assertIn('Code partiel', restored.warnings)
        self.assertEqual(restored.checks, output.checks)
        self.assertEqual(restored.validity, output.validity)

    def test_defavourable_only_rejected_when_rule_explicit(self):
        self.assertEqual(evaluate_certificate(extraction(result='DEFAVORABLE'), date(2026, 10, 14)).status, 'MANUAL_REVIEW_REQUIRED')
        self.assertEqual(evaluate_certificate(extraction(result='DEFAVORABLE'), date(2026, 10, 14), TEST_RULES).status, 'NON_COMPLIANT')

    def test_phase2_technical_error_distinct_and_other_documents_continue(self):
        demand = DemandPayload(id=405, website=1, attachments={
            key: dict(filename='Permis de conduire', refs=[dict(ref=key, extention='pdf')])
            for key in ('bad', 'good')})
        answers = [classification(), extraction().model_dump(), classification('DRIVING_LICENCE'), licence()]
        with patch('app.services.document_analysis_service.BedrockService'), patch(
            'app.services.document_analysis_service._analyse', side_effect=answers), patch(
            'app.processors.driving_test_certificate.evaluate_certificate', side_effect=RuntimeError('calculation unavailable')):
            output = review_documents(demand, Mock(download=Mock(return_value=b'%PDF-simulated')), reference_date=date(2026, 10, 14))
        bad = output['attachments']['bad']
        self.assertEqual(bad['error']['kind'], 'technical_error')
        self.assertEqual(bad['error']['stage'], 'individual_compliance')
        self.assertIn('calculation unavailable', bad['error']['cause'])
        self.assertNotIn('analysis', bad)
        self.assertEqual(output['attachments']['good']['analysis'], licence())

    def test_worker_display_contains_phase2_and_phase3_not_configured_reason(self):
        output = evaluate_certificate(extraction(), date(2026, 10, 14))
        documents = {'40': dict(id='40', filename='Permis de conduire', analysis=output.to_dict(),
                                classification=classification())}
        events = []
        result = dict(attachments=documents, summary=dict(COMPLIANT=0, NON_COMPLIANT=0, MANUAL_REVIEW_REQUIRED=1, errors=0))
        with patch('app.services.demand_review_service.review_documents', return_value=result), patch(
            'app.services.demand_review_service.review_phase3') as phase3:
            result = review(DemandPayload(id=405, website=1, type=2), Mock(), observer=lambda *args: events.append(args))
        phase3.assert_not_called()
        self.assertIn('n’est pas configurée', events[0][1]['message'])
        stream = io.StringIO()
        job = SimpleNamespace(payload={'demand': {'id': 405, 'website': 1, 'type': 2}})
        with patch.object(worker_test, 'AsyncSessionLocal'), patch.object(
            worker_test, '_get_pending_job_by_id', AsyncMock(return_value=job)), patch.object(
            worker_test, '_process_job_test', AsyncMock(return_value=result)), redirect_stdout(stream):
            asyncio.run(worker_test.run_worker_test())
        text = stream.getvalue()
        self.assertIn('"checks"', text)
        self.assertIn('2026-10-29', text)
        self.assertIn('PHASE 3 — Non exécutée', text)
        self.assertIn('n’est pas configurée', text)

    def test_confirmed_inclusive_last_day_then_expiration(self):
        last_day = evaluate_certificate(extraction(), date(2026, 10, 29))
        next_day = evaluate_certificate(extraction(), date(2026, 10, 30))
        self.assertEqual(last_day.validity.status, 'COMPLIANT')
        self.assertTrue(last_day.validity.expiryDayIncluded)
        self.assertEqual(next_day.validity.status, 'NON_COMPLIANT')
        self.assertEqual(next_day.status, 'NON_COMPLIANT')
        self.assertFalse(any('Inclusion du dernier jour' in warning for warning in last_day.warnings))
