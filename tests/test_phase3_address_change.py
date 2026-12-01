import io
import unittest
from contextlib import redirect_stdout
from unittest.mock import Mock, patch

from pydantic import ValidationError

from app.schemas.phase3_review import Phase3Review
from app.schemas.demand import DemandPayload
from app.services.phase3_review_service import build_input, review_phase3
from app.worker_test import _print_phase3


class PhaseThreeTests(unittest.TestCase):
    def response(self, payload):
        return dict(demandId=payload['demandId'], scenario='HOSTED' if payload['hostingContext']['declared'] else 'STANDARD',
                    status='MANUAL_REVIEW_REQUIRED', automaticValidationAllowed=False,
                    hostingExceptionApplied=False,
                    attachmentReviews=[dict(id=doc['attachmentId'], status='MANUAL_REVIEW_REQUIRED',
                                            summary='Vérification contextuelle nécessaire.')
                                       for doc in payload['documents'] if doc.get('analysis') is not None],
                    checks=[dict(checkId=cid, point='Identité du titulaire',
                                 documents=['Carte grise', 'Pièce d’identité du titulaire'],
                                 status='MANUAL_REVIEW_REQUIRED',
                                 explanation='Le prénom du titulaire manque dans l’extraction de la carte grise.')
                            for cid in ('holder_identity', 'new_address')],
                    prerequisiteBlockers=[],
                    manualReviewReasons=['Identité à confirmer.'],
                    summary='La validation nécessite de confirmer l’identité du titulaire.')

    def test_model_reasons_preserved_and_single_call_for_both_scenarios(self):
        for hosted in (False, True):
            with self.subTest(hosted=hosted):
                demand = DemandPayload(id=1, website=2, type='2', hosting=hosted, attachments={})
                payload = build_input(demand, {})
                self.assertEqual(payload['hostingContext']['declared'], hosted)
                self.assertNotIn('scenario', payload)
                expected = self.response(payload)
                client = Mock()
                client.extract_tool_input.return_value = expected
                observer = Mock()
                with patch('app.services.phase3_review_service.BedrockService', return_value=client):
                    result = review_phase3(demand, {}, prompt_name='adress_change_conformity', observer=observer)
                self.assertEqual(result['checks'], expected['checks'])
                self.assertEqual(result['summary'], expected['summary'])
                client.converse.assert_called_once()
                observer.assert_called_once()

    def test_duplicate_check_is_technical_error_not_fabricated_analysis(self):
        demand = DemandPayload(id=1, website=2, type='2', attachments={})
        data = self.response(build_input(demand, {}))
        data['checks'].append(data['checks'][0])
        client = Mock()
        client.extract_tool_input.return_value = data
        with patch('app.services.phase3_review_service.BedrockService', return_value=client), self.assertLogs(level='ERROR'):
            result = review_phase3(demand, {}, prompt_name='adress_change_conformity')
        self.assertNotIn('automaticValidationAllowed', result)
        self.assertEqual(result['checks'], [])
        self.assertEqual(result['error']['cause'], 'INVALID_STRUCTURED_RESPONSE')

    def test_reason_required_even_when_compliant(self):
        data = self.response(build_input(DemandPayload(id=1, website=2, attachments={}), {}))
        data['checks'][0].update(status='COMPLIANT', explanation='   ')
        with self.assertRaises(ValidationError):
            Phase3Review.model_validate(data)

    def test_demo_prints_reason_once_without_internal_fields(self):
        data = self.response(build_input(DemandPayload(id=1, website=2, attachments={}), {}))
        data['checks'] = data['checks'][:1]
        output = io.StringIO()
        with redirect_stdout(output):
            _print_phase3('INPUT', {'internal': 'hidden'})
            _print_phase3('SUMMARY', data)
        text = output.getvalue()
        self.assertEqual(text.count(data['checks'][0]['explanation']), 1)
        self.assertIn('À vérifier', text)
        self.assertIn('Carte grise, Pièce d’identité du titulaire', text)
        for hidden in ('checkId', 'MANUAL_REVIEW_REQUIRED', 'vehicle_registration', 'hidden', '{'):
            self.assertNotIn(hidden, text)

    def test_full_process_displays_documents_then_phase_three(self):
        from app.services.demand_review_service import review
        from app.worker_test import _print_documents
        demand = DemandPayload(id=1, website=2, type='2', attachments={})
        response = self.response(build_input(demand, {}))
        client = Mock()
        client.extract_tool_input.return_value = response
        documents = {'attachments': {'a': {'id': 'a', 'filename': 'Carte grise',
                     'analysis': {'status': 'COMPLIANT', 'data': {'registration': 'AB-123-CD'}}}},
                     'summary': {'NON_COMPLIANT': 0, 'MANUAL_REVIEW_REQUIRED': 0, 'errors': 0}}
        output = io.StringIO()
        with patch('app.services.demand_review_service.review_documents', return_value=documents), \
             patch('app.services.phase3_review_service.BedrockService', return_value=client), \
             redirect_stdout(output):
            result = review(demand, Mock(), observer=_print_phase3, documents_observer=_print_documents)
        text = output.getvalue()
        self.assertIn('AB-123-CD', text)
        self.assertLess(text.index('FIN DU DOCUMENT'), text.index('PHASE 3 — Comparaison'))
        self.assertLess(text.index('PHASE 3 — Comparaison'), text.index('PHASE 3 — Résultats'))
        self.assertIn(response['summary'], text)
        self.assertNotIn('verdict', result)

    def test_missing_demand_type_explains_why_phase_three_did_not_run(self):
        from app.services.demand_review_service import review
        output = io.StringIO()
        with patch('app.services.demand_review_service.review_documents', return_value={
            'attachments': {}, 'summary': {'NON_COMPLIANT': 0, 'MANUAL_REVIEW_REQUIRED': 0, 'errors': 0}
        }), redirect_stdout(output):
            review(DemandPayload(id=1, website=2), Mock(), observer=_print_phase3)
        self.assertIn('PHASE 3 — Non exécutée', output.getvalue())
        self.assertIn('type de démarche est absent', output.getvalue())

    def test_bedrock_receives_analysis_without_warnings_or_preprocessing_blockers(self):
        import json
        from copy import deepcopy
        demand = DemandPayload(id=1, website=2, type='2', attachments={
            'cni': {'filename': 'CNI titulaire', 'role': 'HOLDER',
                    'refs': [{'ref': 'cni.jpg', 'extention': 'jpg'}]}})
        analysis = {'documentType': 'IDENTITY_CARD', 'status': 'COMPLIANT',
                    'data': {'lastname': 'ROBIN', 'firstname': 'STEVE, STÉPHANE, JEAN-CLAUDE'},
                    'checks': [{'code': code, 'status': 'COMPLIANT'}
                               for code in ('readability', 'completeness', 'front_back')],
                    'warnings': ['Reflets sans impact sur les champs lisibles.',
                                 'Authenticité non vérifiée ; chiffres de contrôle MRZ non recalculés.']}
        results = {'cni': {'analysis': analysis,
            'error': {'kind': 'technical_error', 'cause': 'Recadrage impossible'}, 'imageQuality': [
            {'fileIndex': 1, 'readable': False, 'warnings': ['image_blurry']}]}}
        original = deepcopy(results)
        client = Mock()
        client.extract_tool_input.return_value = self.response(build_input(demand, results))
        with patch('app.services.phase3_review_service.BedrockService', return_value=client):
            review_phase3(demand, results, prompt_name='adress_change_conformity')
        sent = json.loads(client.converse.call_args.kwargs['messages'][0]['content'][0]['text'])
        self.assertEqual(sent['documents'][0]['analysis'],
                         {key: value for key, value in analysis.items() if key != 'warnings'})
        self.assertNotIn('imageQuality', sent['documents'][0])
        self.assertNotIn('prerequisiteBlockers', sent)
        self.assertNotIn('requiredChecks', sent)
        self.assertNotIn('scenario', sent)
        self.assertEqual(set(sent['documents'][0]), {'attachmentId', 'label', 'required', 'role', 'analysis'})
        self.assertNotIn('image_blurry', json.dumps(sent))
        self.assertEqual(results, original)


    def test_explicit_field_uncertainty_and_failed_checks_are_preserved(self):
        demand = DemandPayload(id=1, website=2, type='2', attachments={
            'cni': {'filename': 'CNI titulaire', 'role': 'HOLDER',
                    'refs': [{'ref': 'cni.jpg', 'extention': 'jpg'}]}})
        for status, checks in (
            ('COMPLIANT', [{'code': 'readability', 'status': 'COMPLIANT'}]),
            ('MANUAL_REVIEW_REQUIRED', [{'code': 'readability', 'status': 'MANUAL_REVIEW_REQUIRED'}]),
            ('NON_COMPLIANT', [{'code': 'front_back', 'status': 'NON_COMPLIANT'}]),
        ):
            with self.subTest(status=status):
                analysis = {'documentType': 'IDENTITY_CARD', 'status': status,
                            'data': {'lastname': 'ROBIN'}, 'checks': checks,
                            'warnings': ['Le prénom est illisible sur le recto.']}
                payload = build_input(demand, {'cni': {'analysis': analysis}})
                self.assertEqual(payload['documents'][0]['analysis'],
                                 {key: value for key, value in analysis.items() if key != 'warnings'})
                self.assertNotIn('prerequisiteBlockers', payload)

    def test_no_python_results_or_role_inference_in_input(self):
        demand = DemandPayload(id=1, website=2, type='2', attachments={
            'a': {'filename': 'Identité hébergeur', 'refs': []}})
        payload = build_input(demand, {'a': {
            'expectedType': 'IDENTITY_CARD', 'classification': {'documentType': 'IDENTITY_CARD'},
            'error': {'kind': 'technical_error'}, 'rawResponse': {'status': 'COMPLIANT'},
            'imageQuality': [{'readable': False}], 'summary': 'Précontrôle flou'}})
        self.assertEqual(payload, {
            'demandId': 1, 'demandType': '2', 'hostingContext': {'declared': None},
            'documents': [{'attachmentId': 'a', 'label': 'Identité hébergeur',
                           'required': True, 'role': None, 'analysis': None,
                           'error': {'kind': 'technical_error'}}]})

    def test_missing_analysis_forwards_only_minimal_error(self):
        from copy import deepcopy
        demand = DemandPayload(id=1, website=2, type='2', attachments={
            'a': {'filename': 'Carte grise', 'refs': []}})
        for analysis_fields in ({}, {'analysis': None}):
            with self.subTest(analysis_fields=analysis_fields):
                results = {'a': {**analysis_fields, 'error': {
                    'kind': 'missing_document', 'cause': 'Aucune référence de fichier fournie.',
                    'requestId': 'request', 'httpStatus': 400, 'exceptionType': 'ValueError',
                    'stopReason': 'end_turn'}}}
                original = deepcopy(results)
                document = build_input(demand, results)['documents'][0]
                self.assertIsNone(document['analysis'])
                self.assertEqual(document['error'], {
                    'kind': 'missing_document', 'cause': 'Aucune référence de fichier fournie.'})
                self.assertEqual(results, original)
