import io
import unittest
from unittest.mock import patch

from pydantic import ValidationError

from analysis_fixtures import analysis
from app.schemas.document_analysis import ANALYSIS_MODELS
from app.worker_test import _print_document_result


class CerfaRegistrationTests(unittest.TestCase):
    def test_removed_properties_are_not_reintroduced_and_nulls_remain(self):
        data = analysis()
        co = data['data']['co_holder']
        for key in ('civility', 'birth_date', 'birth_place', 'company_name', 'siret', 'address', 'postcode', 'city', 'country'):
            co[key] = 'intrusion'
        data['data']['primary_holder']['civility'] = 'Madame'
        result = ANALYSIS_MODELS['CERFA_REGISTRATION'].model_validate(data).to_dict()
        self.assertEqual(result['data']['co_holder'], {'present': False, 'firstname': None, 'lastname': None, 'usage_name': None})
        self.assertNotIn('civility', result['data']['primary_holder'])
        for key in ('sex', 'siret', 'company_name', 'birth_date', 'address'):
            self.assertIn(key, result['data']['primary_holder'])
            self.assertIsNone(result['data']['primary_holder'][key])
        self.assertEqual(result['confidence'], data['confidence'])
        with patch('sys.stdout', new_callable=io.StringIO) as output:
            _print_document_result('CERFA', result)
        self.assertNotIn('intrusion', output.getvalue())
        self.assertIn('"siret": null', output.getvalue())

    def test_sex_is_a_structural_enum_without_inference(self):
        for sex in ('M', 'F', None):
            data = analysis()
            data['data']['primary_holder']['sex'] = sex
            self.assertEqual(ANALYSIS_MODELS['CERFA_REGISTRATION'].model_validate(data).data.primary_holder.sex, sex)
        data['data']['primary_holder']['sex'] = 'Madame'
        with self.assertRaises(ValidationError):
            ANALYSIS_MODELS['CERFA_REGISTRATION'].model_validate(data)

    def test_vehicle_and_signature_structures_are_validated_without_deciding(self):
        data = analysis(status='COMPLIANT')
        data['data']['validation']['primary_holder_signature_present'] = False
        self.assertEqual(ANALYSIS_MODELS['CERFA_REGISTRATION'].model_validate(data).status, 'COMPLIANT')
        for block in ('vehicle', 'validation'):
            malformed = analysis()
            malformed['data'][block] = 'not an object'
            with self.subTest(block=block), self.assertRaises(ValidationError):
                ANALYSIS_MODELS['CERFA_REGISTRATION'].model_validate(malformed)
