import json
import unittest
from copy import deepcopy
from unittest.mock import Mock

from pydantic import ValidationError

from app.schemas.phase3_review import CSAPhase3Review, Phase3Review
from app.schemas.demand import DemandPayload
from app.services.phase3_review_service import review_phase3
from app.services.webhook_payload_service import build_webhook_payload


def review_data(status='COMPLIANT', score=0.98):
    return dict(demandId=1, status=status, checks=[], prerequisiteBlockers=[],
                manualReviewReasons=[], summary='Constat du dossier.', score=score)


class CSAConfidenceTests(unittest.TestCase):
    def test_score_is_independent_of_status_and_preserved_internally(self):
        for status in ('COMPLIANT', 'NON_COMPLIANT', 'MANUAL_REVIEW_REQUIRED', 'NOT_APPLICABLE'):
            for score in (0, 0.25, 0.98, 1):
                with self.subTest(status=status, score=score):
                    data = review_data(status, score)
                    model = CSAPhase3Review.model_validate(data)
                    self.assertEqual(model.score, score)
                    self.assertEqual(model.status, status)
                    self.assertEqual(model.summary, data['summary'])
                    self.assertEqual(CSAPhase3Review.model_validate_json(model.model_dump_json()), model)

    def test_score_required_only_for_csa(self):
        data = review_data()
        del data['score']
        self.assertIsNone(Phase3Review.model_validate(data).score)
        with self.assertRaises(ValidationError):
            CSAPhase3Review.model_validate(data)

    def test_invalid_scores(self):
        for score in (-0.01, 1.01, 98, '0.98', True, False, None, float('nan'), float('inf')):
            with self.subTest(score=score), self.assertRaises(ValidationError):
                CSAPhase3Review.model_validate(review_data(score=score))

    def test_weighted_scoring_is_rejected(self):
        with self.assertRaises(ValidationError):
            CSAPhase3Review.model_validate(dict(review_data(), scoring={'score': 100}))

    def test_exact_historical_webhook_contract_ignores_both_fields(self):
        for status in ('COMPLIANT', 'NON_COMPLIANT', 'MANUAL_REVIEW_REQUIRED', 'NOT_APPLICABLE'):
            for score in (0, 0.98, 1):
                with self.subTest(status=status, score=score):
                    result = {'demandId': 1, 'review': dict(review_data(status, score),
                        scoring={'score': 80, 'criteria': []})}
                    original = deepcopy(result)
                    public = json.loads(json.dumps(build_webhook_payload(result)))
                    self.assertEqual(public, {
                        'status': 'success', 'code': 200,
                        'data': {'demandId': 1, 'attachments': {}, 'review': {
                            'status': status, 'issues': [], 'summary': 'Constat du dossier.'}}})
                    self.assertEqual(result, original)

    def test_service_preserves_confidence_without_changing_decision(self):
        client = Mock(model_id='test')
        def run():
            return review_phase3(DemandPayload(id=1, website=2, type=10), {},
                prompt_name='administrative_situation_conformity', bedrock_factory=lambda **kw: client)
        for status in ('COMPLIANT', 'NON_COMPLIANT', 'MANUAL_REVIEW_REQUIRED', 'NOT_APPLICABLE'):
            for score in (0, 0.98, 1):
                client.extract_tool_input.return_value = review_data(status, score)
                result = run()
                self.assertIsNone(result['error'])
                self.assertEqual(result['score'], score)
                self.assertEqual(result['status'], status)
                self.assertEqual(result['summary'], 'Constat du dossier.')
                self.assertNotIn('scoring', result)
        for invalid in ('missing', 'range'):
            data = review_data()
            if invalid == 'missing':
                del data['score']
            else:
                data['score'] = 99
            client.extract_tool_input.return_value = data
            with self.assertLogs(level='ERROR'):
                result = run()
            self.assertEqual(result['error']['cause'], 'INVALID_STRUCTURED_RESPONSE')
            self.assertEqual(result['status'], 'MANUAL_REVIEW_REQUIRED')
            self.assertIsNone(result['score'])
