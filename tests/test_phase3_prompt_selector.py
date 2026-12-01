import unittest
from unittest.mock import Mock, patch

from app.schemas.demand import DemandPayload
from app.services.demand_review_service import review
from app.services.phase3_prompt_selector import PHASE3_ROUTES, select_phase3_route
from app.services.prompt_loader import load_prompt


class Phase3PromptSelectorTests(unittest.TestCase):
    def demand(self, **kwargs):
        return DemandPayload(id=1, website=2, **kwargs)

    def test_address_aliases_keep_current_prompt_and_reviewer(self):
        for value in (2, '2', 'CHANGE_ADDRESS', 'CA', "Changement d'adresse", ' changement d’adresse '):
            for hosting in (True, False, None):
                with self.subTest(value=value, hosting=hosting):
                    route = select_phase3_route(self.demand(type=value, hosting=hosting))
                    self.assertEqual(route.prompt_name, 'adress_change_conformity')

    def test_documented_routes_are_reserved_without_address_prompt(self):
        self.assertEqual(len(PHASE3_ROUTES), 20)
        for code, expected in PHASE3_ROUTES.items():
            with self.subTest(code=code):
                route = select_phase3_route(self.demand(type=code))
                self.assertEqual(route, expected)
                if code not in ('CA', 'CSA', 'CT', 'VC'):
                    self.assertIsNone(route.prompt_name)
        self.assertEqual(PHASE3_ROUTES['DC'].label, 'Duplicata de carte grise')

    def test_all_php_identifiers_from_both_payload_fields(self):
        codes = ('CT', 'CA', 'DC perte ou vol', 'DC détérioration', 'Cession',
                 'VN', 'CS', 'VI', 'PI', 'CSA', 'VC', 'CCT', 'DC', 'WW',
                 'DA', 'FIV', 'W garage', 'Correction / faute de saisie',
                 'CT sans CG', 'Renvoi CG')
        for number, code in enumerate(codes, start=1):
            for field in ('type', 'demandType'):
                for value in (number, str(number)):
                    with self.subTest(field=field, value=value):
                        route = select_phase3_route(self.demand(**{field: value}))
                        self.assertEqual(route.code, code)
                        self.assertEqual(route.prompt_name is not None, number in (1, 2, 10, 11))

    def test_collection_aliases_select_loadable_prompt(self):
        for value in (11, '11', 'VC', 'Véhicule de collection'):
            for hosting in (True, False, None):
                with self.subTest(value=value, hosting=hosting):
                    route = select_phase3_route(self.demand(type=value, hosting=hosting))
                    self.assertEqual(route.prompt_name, 'VEHICLE_COLLECTION_CONFORMITY')
                    self.assertIn('VEHICLE_COLLECTION', load_prompt(route.prompt_name))

    def test_label_fallback_does_not_override_unknown_explicit_type(self):
        self.assertEqual(select_phase3_route(self.demand(typeLabel="Changement d'adresse")).code, 'CA')
        for value in (999, '999', 'UNKNOWN', 'WW garage', None):
            self.assertIsNone(select_phase3_route(self.demand(type=value)))
        self.assertIsNone(select_phase3_route(self.demand(type=999, typeLabel='CA')))

    def test_unconfigured_route_skips_bedrock_and_explains_reason(self):
        observer = Mock()
        with patch('app.services.demand_review_service.review_documents', return_value={
            'attachments': {}, 'summary': {'NON_COMPLIANT': 0, 'MANUAL_REVIEW_REQUIRED': 0, 'errors': 0}
        }), patch('app.services.phase3_review_service.BedrockService') as bedrock:
            result = review(self.demand(type='DC'), Mock(), observer=observer)
        bedrock.assert_not_called()
        self.assertEqual(result['review']['status'], 'MANUAL_REVIEW_REQUIRED')
        self.assertEqual(observer.call_args.args[0], 'NOT_RUN')
        self.assertIn('pas encore configurée', observer.call_args.args[1]['message'])
