import json
import unittest
from copy import deepcopy
from unittest.mock import Mock, patch

from app.schemas.demand import DemandPayload
from app.schemas.phase3_review import CSAPhase3Review, Phase3Review
from app.services.demand_review_service import review


class GenericPhase3Tests(unittest.TestCase):
    def test_phase3_receives_documents_unchanged_except_analysis_warnings(self):
        from app.services.phase3_review_service import build_input

        demand = DemandPayload(id=1, website=2, attachments={
            'a': {'filename': 'Mandat', 'refs': []}})
        for status in ('COMPLIANT', 'MANUAL_REVIEW_REQUIRED', 'NON_COMPLIANT'):
            for warnings in (None, [], ['Le nom et le prénom ne sont pas séparés.']):
                with self.subTest(status=status, warnings=warnings):
                    documents = {'a': {'analysis': {
                        'status': status,
                        'summary': 'Le mandat est correctement renseigné et signé.',
                        'data': {'lastname': 'ROBIN', 'firstname': 'STEVE'},
                        'checks': [{'code': 'identity', 'status': status}]},
                        'routing': {'detectedType': 'CERFA_MANDATE'}}}
                    if warnings is not None:
                        documents['a']['analysis']['warnings'] = warnings
                    original = deepcopy(documents)
                    sent = build_input(demand, documents)['documents'][0]
                    expected = deepcopy(original['a'])
                    expected['analysis'].pop('warnings', None)
                    expected.update(attachmentId='a', label='Mandat', required=True, role=None)
                    self.assertEqual(sent, expected)
                    self.assertEqual(documents, original)

    def test_csa_runs_generic_review_without_hosting_response_fields(self):
        for value in (10, '10', 'CSA'):
            with self.subTest(value=value):
                demand = DemandPayload(id=1, website=2, type=value, attachments={
                    'cg': {'filename': 'Carte grise', 'refs': []}})
                analysis = {'data': {'certificateDate': '2024-01-02'}, 'status': 'COMPLIANT',
                            'warnings': ['Avertissement secondaire.']}
                original_analysis = deepcopy(analysis)
                response = dict(demandId=1, status='COMPLIANT', score=0.98, automaticValidationAllowed=True,
                    attachmentReviews=[dict(id='cg', status='COMPLIANT', summary='Carte grise exploitable.')],
                    checks=[dict(checkId='mandate_identity', point='Identité mandat / pièce d’identité',
                        documents=['Mandat', 'Pièce d’identité'], status='COMPLIANT',
                        explanation='Le nom et le prénom sont identiques sur les deux pièces.')],
                    prerequisiteBlockers=[], manualReviewReasons=[], summary='Le dossier CSA est conforme.')
                client = Mock(model_id='existing-model')
                client.extract_tool_input.return_value = response
                observer = Mock()
                with patch('app.services.demand_review_service.review_documents', return_value={
                    'attachments': {'cg': {'analysis': analysis}},
                    'summary': {'NON_COMPLIANT': 0, 'MANUAL_REVIEW_REQUIRED': 0, 'errors': 0}
                }), patch('app.services.phase3_review_service.BedrockService', return_value=client):
                    result = review(demand, Mock(), observer=observer)
                args = client.converse.call_args.kwargs
                self.assertEqual(args['modelId'], 'existing-model')
                self.assertIn('certificat de situation administrative', args['system'][0]['text'])
                self.assertNotIn('Notes d’intégration', args['system'][0]['text'])
                self.assertNotIn('Sources consultées', args['system'][0]['text'])
                self.assertEqual(json.loads(args['messages'][0]['content'][0]['text'])['documents'][0]['analysis'],
                                 {key: value for key, value in analysis.items() if key != 'warnings'})
                self.assertEqual(analysis, original_analysis)
                self.assertEqual(result['review']['status'], 'COMPLIANT')
                client._tool_config.assert_called_once_with(CSAPhase3Review)
                self.assertEqual(result['review']['prompt'], 'administrative_situation_conformity')
                self.assertIsNone(result['review']['hostingExceptionApplied'])
                self.assertNotIn('verdict', result)
                self.assertEqual(observer.call_args.args[0], 'SUMMARY')

    def test_failure_blocks_automatic_validation(self):
        from app.services.phase3_review_service import review_phase3
        client = Mock()
        client.converse.side_effect = TimeoutError()
        with patch('app.services.phase3_review_service.BedrockService', return_value=client), self.assertLogs(level='ERROR'):
            result = review_phase3(DemandPayload(id=1, website=2, type=10), {},
                                   prompt_name='administrative_situation_conformity')
        self.assertNotIn('automaticValidationAllowed', result)
        self.assertEqual(result['error']['cause'], 'BEDROCK_TIMEOUT')

    def test_failure_summaries_are_french_and_diagnostics_remain_internal(self):
        from app.services.phase3_review_service import review_phase3
        for failure, expected_cause, expected_message in (
            (TimeoutError('Read timed out'), 'BEDROCK_TIMEOUT', 'Le service d’analyse n’a pas répondu à temps.'),
            (RuntimeError('AccessDenied'), 'BEDROCK_REQUEST_FAILED', 'Le service d’analyse n’a pas pu effectuer la vérification du dossier.'),
            (None, 'INVALID_STRUCTURED_RESPONSE', 'La réponse du service d’analyse est incomplète ou incohérente.'),
        ):
            client = Mock(model_id='test')
            client.converse.side_effect = failure
            client.extract_tool_input.return_value = {'summary': 'ValidationError: invalid input'}
            with self.subTest(cause=expected_cause), self.assertLogs(level='ERROR'):
                result = review_phase3(DemandPayload(id=1, website=2, type=10), {},
                    prompt_name='administrative_situation_conformity', bedrock_factory=lambda **kw: client)
            self.assertEqual(result['summary'], expected_message + ' Une vérification manuelle du dossier est nécessaire.')
            self.assertEqual(result['error']['cause'], expected_cause)
            self.assertEqual(result['status'], 'MANUAL_REVIEW_REQUIRED')
            self.assertIsNone(result['score'])

    def test_obsolete_fields_are_discarded_and_non_applicable_checks_omitted(self):
        from app.services.phase3_review_service import review_phase3
        client = Mock(model_id='test')
        client.extract_tool_input.return_value = dict(demandId=1, status='COMPLIANT', score=0.98,
            automaticValidationAllowed=False, checks=[{'status': 'NOT_APPLICABLE'}],
            prerequisiteBlockers=[], manualReviewReasons=[], summary='Conforme.')
        result = review_phase3(DemandPayload(id=1, website=2), {},
            prompt_name='administrative_situation_conformity', bedrock_factory=lambda **kw: client)
        self.assertEqual(result['status'], 'COMPLIANT')
        self.assertEqual(result['checks'], [])
        self.assertNotIn('automaticValidationAllowed', result)

    def test_technical_analysis_failure_cannot_be_compliant(self):
        from app.services.phase3_review_service import review_phase3
        demand = DemandPayload(id=1, website=2, attachments={'a': {'filename': 'Identité', 'refs': []}})
        client = Mock(model_id='test')
        client.extract_tool_input.return_value = dict(demandId=1, status='COMPLIANT', score=0.98,
            checks=[], prerequisiteBlockers=[], manualReviewReasons=[], summary='Conforme.')
        result = review_phase3(demand, {'a': {'error': {'kind': 'technical_error'}}},
            prompt_name='administrative_situation_conformity', bedrock_factory=lambda **kw: client)
        self.assertEqual(result['status'], 'MANUAL_REVIEW_REQUIRED')
        self.assertIsNotNone(result['error'])

    def test_schema_rejects_fourth_status(self):
        from pydantic import ValidationError
        with self.assertRaises(ValidationError):
            Phase3Review.model_validate(dict(demandId=1, status='NOT_APPLICABLE',
                checks=[], prerequisiteBlockers=[], manualReviewReasons=[], summary='Hors périmètre.'))
