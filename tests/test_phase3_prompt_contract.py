import json
import unittest
from unittest.mock import Mock

from app.schemas.demand import DemandPayload
from app.schemas.phase3_review import ReviewCheck
from app.services.phase3_review_service import review_phase3
from app.services.prompt_loader import load_prompt
from app.services.bedrock_service import BedrockService


class Phase3PromptContractTests(unittest.TestCase):
    def test_phase3_unwraps_nested_bedrock_tool_input(self):
        demand = DemandPayload(id=416, website=1, type=11)
        expected = dict(demandId=416, scenario='STANDARD', status='MANUAL_REVIEW_REQUIRED',
            automaticValidationAllowed=False, checks=[dict(checkId='missing_identity',
            point='Identité', documents=['Pièce d’identité'],
            status='MANUAL_REVIEW_REQUIRED', explanation='Lecture indisponible.')],
            prerequisiteBlockers=[], manualReviewReasons=['Lecture indisponible.'],
            summary='Vérification manuelle nécessaire.')
        for wrapped in (expected, {'input': expected},
                        {'document_analysis': {'input': expected}}):
            with self.subTest(wrapped_keys=list(wrapped)):
                client = Mock()
                client.converse.return_value = {'output': {'message': {'content': [
                    {'toolUse': {'name': 'document_analysis', 'input': wrapped}}
                ]}}}
                bedrock = BedrockService(model_id='test', client=client)
                result = review_phase3(demand, {}, prompt_name='VEHICLE_COLLECTION_CONFORMITY',
                                       bedrock_factory=lambda **kwargs: bedrock)
                self.assertIsNone(result['error'])
                self.assertEqual(result['checks'], expected['checks'])
                self.assertEqual(result['status'], expected['status'])

    def test_address_prompt_check_example_matches_tool_schema(self):
        prompt = load_prompt('adress_change_conformity')
        example = prompt.split('Chaque élément de checks contient exactement ces cinq champs :', 1)[1]
        check, _ = json.JSONDecoder().raw_decode(example.lstrip())
        ReviewCheck.model_validate(check)
        self.assertEqual(set(check), set(ReviewCheck.model_fields))

    def test_address_review_accepts_generic_response_for_both_scenarios(self):
        for scenario in ('STANDARD', 'HOSTED'):
            with self.subTest(scenario=scenario):
                demand = DemandPayload(id=416, website=1, type=2, hosting=scenario == 'HOSTED')
                response = dict(demandId=416, scenario=scenario, status='MANUAL_REVIEW_REQUIRED',
                    automaticValidationAllowed=False, checks=[dict(checkId='holder_vs_identity',
                    point='Identité du titulaire', documents=['Carte grise', 'Pièce d’identité'],
                    status='MANUAL_REVIEW_REQUIRED', explanation='La pièce d’identité manque.')],
                    prerequisiteBlockers=[], manualReviewReasons=['Pièce d’identité manquante.'],
                    summary='Vérification manuelle nécessaire.')
                client = Mock(model_id='test')
                client.extract_tool_input.return_value = response
                result = review_phase3(demand, {}, prompt_name='adress_change_conformity',
                                       bedrock_factory=lambda **kwargs: client)
                self.assertIsNone(result['error'])
                self.assertEqual(result['checks'], response['checks'])
                self.assertNotIn('automaticValidationAllowed', result)
