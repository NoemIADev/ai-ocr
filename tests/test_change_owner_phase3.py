"""Integration with simulated Bedrock responses; no business-model evaluation."""
import json
import unittest
from datetime import date
from unittest.mock import Mock, patch

from app.schemas.demand import DemandPayload
from app.schemas.document_analysis import ANALYSIS_MODELS
from app.schemas.phase3_review import Phase3Review
from app.services.demand_review_service import review
from app.services.phase3_prompt_selector import select_phase3_route
from app.services.phase3_review_service import build_input, review_phase3


class ChangeOwnerTests(unittest.TestCase):
    def demand(self, kind=1):
        return DemandPayload(id=2, website=1, type=kind, customer={'name': 'Acheteur'},
            attachments={'x': {'filename': 'Identité', 'refs': []},
                         'empty': {'filename': 'Cession', 'refs': []}})

    def response(self):
        return dict(demandId=2, scenario='CHANGE_OWNER_STANDARD', status='MANUAL_REVIEW_REQUIRED',
            automaticValidationAllowed=False, hostingExceptionApplied=False,
            attachmentReviews=[],
            prerequisiteBlockers=[{'attachmentId': None, 'code': 'MISSING', 'fields': []}],
            manualReviewReasons=['À vérifier.'], summary='Vérification nécessaire.', checks=[
                dict(checkId='seller_identity', point='Vendeur', documents=['Cession'],
                     status='MANUAL_REVIEW_REQUIRED', explanation='Lecture indisponible.')])

    def test_routes_use_type_not_id(self):
        for kind, expected in [(1, 'changement_titulaire_conformity'),
                               (2, 'adress_change_conformity'), ('CHANGE_OWNER', 'changement_titulaire_conformity')]:
            self.assertEqual(select_phase3_route(self.demand(kind)).prompt_name, expected)
        self.assertIsNone(select_phase3_route(self.demand(999)))

    def test_complete_payload_with_misplaced_piece_and_error(self):
        results = {'x': {'analysis': {'data': {'seller': {'name': 'Ancien'}, 'buyer': {'name': 'Nouveau'},
                    'signatures': [1, 2]}, 'checks': [{'status': 'NON_COMPLIANT'}]},
                    'classification': {'documentType': 'CERFA_TRANSFER'},
                    'routing': {'detectedType': 'CERFA_TRANSFER', 'misplaced': True},
                    'error': {'kind': 'technical_error', 'stage': 'analysis', 'cause': 'échec'}}}
        payload = build_input(self.demand(), results, reference_date=date(2026, 10, 15))
        self.assertEqual(payload['evaluationDate'], '2026-10-15')
        self.assertEqual(payload['requestContext']['customer'], {'name': 'Acheteur'})
        for key in ('analysis', 'classification', 'routing', 'error'):
            self.assertEqual(payload['documents'][0][key], results['x'][key])
        self.assertEqual(payload['documents'][1]['error']['kind'], 'analysis_unavailable')

    def test_once_after_documents_even_with_cepc(self):
        events = []
        individual = {'attachments': {'x': {'analysis': {}, 'classification': {'documentType': 'DRIVING_TEST_CERTIFICATE'}}},
                      'summary': {'NON_COMPLIANT': 0, 'MANUAL_REVIEW_REQUIRED': 0, 'errors': 0}}
        with patch('app.services.demand_review_service.review_documents',
                   side_effect=lambda *a, **k: events.append('documents') or individual), patch(
                   'app.services.demand_review_service.review_phase3',
                   side_effect=lambda *a, **k: events.append(k['prompt_name']) or dict(
                       self.response(), attachmentReviews=[dict(id='x', status='MANUAL_REVIEW_REQUIRED',
                       summary='Analyse contextuelle impossible.')])) as phase3:
            review(self.demand(), Mock())
        self.assertEqual(events, ['documents', 'changement_titulaire_conformity'])
        phase3.assert_called_once()

    def test_schema_and_invalid_bedrock(self):
        for scenario in ('CHANGE_OWNER_STANDARD', 'UNSUPPORTED_CASE', 'UNDETERMINED', 'STANDARD', 'HOSTED'):
            Phase3Review.model_validate({k: v for k, v in {**self.response(), 'scenario': scenario}.items()
                                        if k != 'automaticValidationAllowed'})
        client = Mock(model_id='mock')
        for response in (self.response(), {}, json.dumps(self.response())):
            client.extract_tool_input.return_value = response
            result = review_phase3(self.demand(), {}, prompt_name='changement_titulaire_conformity',
                                   bedrock_factory=lambda **kw: client)
            self.assertEqual(result['error'] is None, isinstance(response, dict) and bool(response))
            self.assertNotIn('automaticValidationAllowed', result)

    def test_transfer_extraction_preserves_roles(self):
        data = {'seller': {'lastname': 'Ancien'}, 'buyer': {'lastname': 'Nouveau'},
                'vehicle': {}, 'seller_signatures': [{'count': 2}], 'extra': {'original': True}}
        result = ANALYSIS_MODELS['CERFA_TRANSFER'].model_validate(dict(documentType='CERFA_TRANSFER',
            status='COMPLIANT', confidence=0.9, summary='La cession est conforme.', data=data, checks=[], warnings=[]))
        self.assertEqual(result.model_dump()['data']['seller']['lastname'], 'Ancien')
        self.assertEqual(result.model_dump()['data']['extra'], {'original': True})

    def test_bedrock_failure_is_explicit(self):
        client = Mock(model_id='mock')
        client.converse.side_effect = TimeoutError()
        result = review_phase3(self.demand(), {}, prompt_name='changement_titulaire_conformity',
                               bedrock_factory=lambda **kw: client)
        self.assertEqual(result['error']['stage'], 'bedrock_call')
        self.assertEqual(result['error']['cause'], 'BEDROCK_TIMEOUT')
        self.assertNotIn('automaticValidationAllowed', result)
