import unittest
from copy import deepcopy
from unittest.mock import Mock

from app.schemas.demand import DemandPayload
from app.services.bedrock_service import BedrockService
from app.services.phase3_review_service import review_phase3
from app.services.phase3_prompt_selector import PHASE3_ROUTES
from app.services.prompt_loader import load_prompt
from app.services.webhook_payload_service import build_webhook_payload


def phase3_response(reviews):
    return dict(demandId=7, status='NON_COMPLIANT', score=0.9, checks=[], prerequisiteBlockers=[],
                manualReviewReasons=[], summary='Carte grise absente.', attachmentReviews=reviews)


class AttachmentReviewTests(unittest.TestCase):
    def test_all_enabled_phase3_prompts_define_contextual_reviews(self):
        enabled = {route.prompt_name for route in PHASE3_ROUTES.values() if route.prompt_name}
        self.assertEqual(enabled, {
            'adress_change_conformity', 'administrative_situation_conformity',
            'changement_titulaire_conformity', 'VEHICLE_COLLECTION_CONFORMITY',
        })
        for name in enabled:
            with self.subTest(prompt=name):
                prompt = load_prompt(name)
                self.assertIn('attachmentReviews', prompt)
                self.assertIn('500 caractères', prompt)
                self.assertIn('bloc de dépôt', prompt)

    def setUp(self):
        self.demand = DemandPayload(id=7, website=1, type='CSA', attachments={
            'id-1': {'filename': 'Assurance', 'refs': [{'ref': 'a', 'extention': 'pdf'}]},
        })
        self.results = {'id-1': {'analysis': {'documentType': 'VEHICLE_INSURANCE',
            'status': 'COMPLIANT', 'summary': 'Assurance intrinsèquement valide.', 'data': {}}}}

    def test_contextual_response_uses_exact_id_and_keeps_phase2_result(self):
        response = phase3_response([dict(id='id-1', status='NON_COMPLIANT',
                                         summary='Assurance non acceptée pour le CSA.')])
        client = Mock(model_id='test')
        client.extract_tool_input.return_value = response
        original = deepcopy(self.results)
        review = review_phase3(self.demand, self.results, prompt_name='administrative_situation_conformity',
                               bedrock_factory=lambda **kwargs: client)
        result = {'demandId': 7, 'attachments': self.results, 'review': review}
        payload = build_webhook_payload(result)
        attachment = payload['data']['attachments']['id-1']
        self.assertEqual((attachment['status'], attachment['summary']),
                         ('NON_COMPLIANT', 'Assurance non acceptée pour le CSA.'))
        self.assertEqual(self.results, original)
        self.assertEqual(self.results['id-1']['analysis']['status'], 'COMPLIANT')
        self.assertNotIn('attachmentReviews', payload['data']['review'])
        client.converse.assert_called_once()

    def test_simulated_mixed_dossier_contextual_statuses_keep_phase2_and_webhook_contract(self):
        ids_and_statuses = {
            'identity': 'COMPLIANT', 'registration': 'COMPLIANT', 'mandate': 'COMPLIANT',
            'misplaced-registration': 'COMPLIANT', 'extra-mandate': 'COMPLIANT',
            'useful-family-book': 'COMPLIANT', 'insurance-instead-of-registration': 'NON_COMPLIANT',
            'identity-mismatch': 'NON_COMPLIANT', 'registration-mismatch': 'NON_COMPLIANT',
            'unusable-analysis': 'MANUAL_REVIEW_REQUIRED',
        }
        attachments = {aid: {'filename': aid, 'refs': []} for aid in (*ids_and_statuses, 'download-error')}
        demand = DemandPayload(id=7, website=1, type='CT', attachments=attachments)
        results = {aid: {'analysis': {'documentType': 'UNKNOWN', 'status':
                    ('MANUAL_REVIEW_REQUIRED' if aid == 'unusable-analysis' else 'COMPLIANT'),
                    'summary': f'Analyse phase 2 de {aid}.', 'data': {}},
                    'routing': {'detectedType': 'UNKNOWN', 'misplaced': aid == 'misplaced-registration'}}
                   for aid in ids_and_statuses}
        results['download-error'] = {'error': {'kind': 'technical_error', 'cause': 'download failed'}}
        response = dict(demandId=7, status='NON_COMPLIANT', checks=[], prerequisiteBlockers=[],
            manualReviewReasons=[], summary='Un document requis manque.', attachmentReviews=[
                dict(id=aid, status=status, summary=f'Validation contextuelle de {aid}.')
                for aid, status in ids_and_statuses.items()])
        client = Mock(model_id='test')
        client.extract_tool_input.return_value = response
        original = deepcopy(results)
        review = review_phase3(demand, results, prompt_name='changement_titulaire_conformity',
                               bedrock_factory=lambda **kwargs: client)
        payload = build_webhook_payload({'demandId': 7, 'attachments': results, 'review': review})
        public = payload['data']['attachments']
        for aid, expected in ids_and_statuses.items():
            self.assertEqual(public[aid]['status'], expected)
            self.assertEqual(public[aid]['summary'], f'Validation contextuelle de {aid}.')
        self.assertEqual(public['download-error']['status'], 'MANUAL_REVIEW_REQUIRED')
        self.assertEqual(payload['data']['review']['summary'], response['summary'])
        self.assertEqual(set(payload['data']), {'demandId', 'attachments', 'review'})
        self.assertEqual(results, original)
        client.converse.assert_called_once()

    def test_individual_summary_is_nonempty_and_limited_to_500_characters(self):
        from pydantic import ValidationError
        from app.schemas.phase3_review import AttachmentReview

        self.assertEqual(len(AttachmentReview(id='a', status='COMPLIANT', summary='x' * 500).summary), 500)
        for summary in ('', '   ', 'x' * 501):
            with self.subTest(length=len(summary)), self.assertRaises(ValidationError):
                AttachmentReview(id='a', status='COMPLIANT', summary=summary)

    def test_missing_duplicate_unknown_and_incomplete_reviews_use_existing_retry_error(self):
        cases = ([],
                 [dict(id='id-1', status='COMPLIANT', summary='Valide.'),
                  dict(id='id-1', status='COMPLIANT', summary='Valide.')],
                 [dict(id='autre', status='COMPLIANT', summary='Valide.')])
        for reviews in cases:
            with self.subTest(reviews=reviews):
                client = Mock(model_id='test')
                client.extract_tool_input.return_value = phase3_response(reviews)
                review = review_phase3(self.demand, self.results,
                    prompt_name='administrative_situation_conformity',
                    bedrock_factory=lambda **kwargs: client)
                self.assertEqual(review['status'], 'MANUAL_REVIEW_REQUIRED')
                self.assertEqual(review['error']['cause'], 'INVALID_STRUCTURED_RESPONSE')
                self.assertEqual(client.converse.call_count, 1)  # Mock bypasses Bedrock's retry wrapper.
                payload = build_webhook_payload({'demandId': 7, 'attachments': self.results, 'review': review})
                self.assertEqual(payload['data']['attachments']['id-1']['status'], 'MANUAL_REVIEW_REQUIRED')

    def test_invalid_context_review_uses_existing_single_response_retry(self):
        raw = phase3_response([])
        client = Mock()
        client.converse.return_value = {'output': {'message': {'content': [
            {'toolUse': {'name': 'document_analysis', 'input': raw}}
        ]}}}
        bedrock = BedrockService(model_id='test', client=client)
        review = review_phase3(self.demand, self.results,
            prompt_name='administrative_situation_conformity', bedrock_factory=lambda **kwargs: bedrock)
        self.assertEqual(client.converse.call_count, 2)
        self.assertEqual(review['error']['cause'], 'INVALID_STRUCTURED_RESPONSE')
        self.assertEqual(review['status'], 'MANUAL_REVIEW_REQUIRED')

    def test_technical_error_cannot_be_contextually_marked_compliant(self):
        broken = deepcopy(self.results)
        broken['id-1']['error'] = {'kind': 'technical_error', 'cause': 'download failed'}
        response = phase3_response([dict(id='id-1', status='COMPLIANT', summary='Assurance valide.')])
        client = Mock(model_id='test')
        client.extract_tool_input.return_value = response
        review = review_phase3(self.demand, broken,
            prompt_name='administrative_situation_conformity', bedrock_factory=lambda **kwargs: client)
        self.assertEqual(review['status'], 'MANUAL_REVIEW_REQUIRED')
        self.assertEqual(review['error']['cause'], 'INVALID_STRUCTURED_RESPONSE')

    def test_empty_phase2_results_require_empty_context_reviews(self):
        demand = DemandPayload(id=7, website=1, attachments={})
        client = Mock(model_id='test')
        client.extract_tool_input.return_value = phase3_response([])
        result = review_phase3(demand, {}, prompt_name='administrative_situation_conformity',
                               bedrock_factory=lambda **kwargs: client)
        self.assertIsNone(result['error'])


if __name__ == '__main__':
    unittest.main()
