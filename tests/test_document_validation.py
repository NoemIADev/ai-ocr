"""Contrats structurels et transfert des règles, sans moteur de décision Python."""
import unittest
from pathlib import Path

from pydantic import ValidationError

from analysis_fixtures import analysis
from app.schemas.document_analysis import ANALYSIS_MODELS
from app.services.document_analysis_service import PROMPTS
from app.services.prompt_loader import load_prompt


class StructuralContractTests(unittest.TestCase):
    def test_conforming_response_is_preserved(self):
        data = analysis()
        self.assertEqual(ANALYSIS_MODELS['CERFA_REGISTRATION'].model_validate(data).to_dict(), data)

    def test_three_document_decisions_are_preserved_independently_of_checks(self):
        for status in ('COMPLIANT', 'NON_COMPLIANT', 'MANUAL_REVIEW_REQUIRED'):
            data = analysis(status=status)
            data['checks'][0]['status'] = 'NON_COMPLIANT'
            result = ANALYSIS_MODELS['CERFA_REGISTRATION'].model_validate(data)
            self.assertEqual(result.status, status)
            self.assertEqual(result.checks[0].status, 'NON_COMPLIANT')

    def test_legacy_document_and_check_statuses_are_rejected_without_conversion(self):
        for status in ('valid', 'invalid', 'undetermined', 'NOT_APPLICABLE'):
            with self.subTest(status=status), self.assertRaises(ValidationError):
                ANALYSIS_MODELS['CERFA_REGISTRATION'].model_validate(analysis(status=status))
        for status in ('passed', 'failed', 'undetermined', 'not_applicable'):
            data = analysis()
            data['checks'][0]['status'] = status
            with self.subTest(check_status=status), self.assertRaises(ValidationError):
                ANALYSIS_MODELS['CERFA_REGISTRATION'].model_validate(data)

    def test_forced_metadata_is_ignored_for_every_specialized_model(self):
        for category, model in ANALYSIS_MODELS.items():
            with self.subTest(category=category):
                data = analysis(category)
                if model.model_config.get('extra') == 'forbid':
                    with self.assertRaises(ValidationError):
                        model.model_validate({**data, '_forced': True})
                    continue
                result = model.model_validate({**data, '_forced': True}).to_dict()
                self.assertEqual(result, data)

    def test_other_unknown_root_fields_are_ignored(self):
        data = analysis()
        for key in ('metadata', 'debug', 'modelMetadata'):
            with self.subTest(key=key):
                result = ANALYSIS_MODELS['CERFA_REGISTRATION'].model_validate({
                    **data, key: {'unexpected': ['value']},
                }).to_dict()
                self.assertEqual(result, data)

    def test_extra_metadata_does_not_hide_missing_required_fields(self):
        for key in ('documentType', 'status', 'summary', 'confidence', 'data', 'checks', 'warnings'):
            data = {**analysis(), '_forced': True}
            data.pop(key)
            with self.subTest(key=key), self.assertRaises(ValidationError):
                ANALYSIS_MODELS['CERFA_REGISTRATION'].model_validate(data)

    def test_extra_metadata_does_not_hide_wrong_types(self):
        for field, value in (('checks', {}), ('warnings', 'warning'), ('data', []), ('confidence', '0.55')):
            data = {**analysis(), '_forced': True, field: value}
            with self.subTest(field=field), self.assertRaises(ValidationError):
                ANALYSIS_MODELS['CERFA_REGISTRATION'].model_validate(data)

    def test_extra_metadata_does_not_hide_invalid_status(self):
        with self.assertRaises(ValidationError):
            ANALYSIS_MODELS['CERFA_REGISTRATION'].model_validate({
                **analysis(), '_forced': True, 'status': 'OK',
            })

    def test_extra_metadata_does_not_hide_out_of_range_confidence(self):
        for confidence in (-0.01, 1.01):
            with self.subTest(confidence=confidence), self.assertRaises(ValidationError):
                ANALYSIS_MODELS['CERFA_REGISTRATION'].model_validate({
                    **analysis(), '_forced': True, 'confidence': confidence,
                })

    def test_extra_metadata_does_not_relax_nested_contracts(self):
        data = {**analysis(), '_forced': True}
        data['checks'][0]['debug'] = True
        with self.assertRaises(ValidationError):
            ANALYSIS_MODELS['CERFA_REGISTRATION'].model_validate(data)
        data = {**analysis(), '_forced': True}
        data['data']['primary_holder']['sex'] = 'X'
        with self.assertRaises(ValidationError):
            ANALYSIS_MODELS['CERFA_REGISTRATION'].model_validate(data)

    def test_required_top_level_fields_are_not_defaulted(self):
        model = ANALYSIS_MODELS['CERFA_REGISTRATION']
        for key in ('documentType', 'status', 'summary', 'confidence', 'data', 'checks', 'warnings'):
            data = analysis()
            data.pop(key)
            with self.subTest(key=key), self.assertRaises(ValidationError):
                model.model_validate(data)

    def test_bad_types_and_nonfinite_confidence_are_rejected(self):
        for field, value in (('checks', {}), ('warnings', 'warning'), ('data', []),
                             ('confidence', float('nan')), ('confidence', float('inf')), ('confidence', '0.9')):
            data = analysis()
            data[field] = value
            with self.subTest(field=field, value=value), self.assertRaises(ValidationError):
                ANALYSIS_MODELS['CERFA_REGISTRATION'].model_validate(data)

    def test_checks_are_structured_but_not_reinterpreted(self):
        data = analysis(status='COMPLIANT')
        data['checks'] = [{'code': 'anything', 'status': 'NON_COMPLIANT', 'reason': '', 'evidence': ''}]
        result = ANALYSIS_MODELS['CERFA_REGISTRATION'].model_validate(data).to_dict()
        self.assertEqual(result, data)
        for key in ('code', 'status', 'reason', 'evidence'):
            broken = analysis()
            broken['checks'][0].pop(key)
            with self.subTest(key=key), self.assertRaises(ValidationError):
                ANALYSIS_MODELS['CERFA_REGISTRATION'].model_validate(broken)

    def test_no_runtime_prompt_business_suffix(self):
        for name in PROMPTS.values():
            with self.subTest(name=name):
                self.assertEqual(load_prompt(name), (Path('app/prompts') / (name + '.txt')).read_text())
                self.assertNotIn('sera recalculée par Python', load_prompt(name))

    def test_migrated_cerfa_rules_and_uncertainty_are_in_prompt(self):
        prompt = load_prompt('cerfa_immatriculation')
        for term in ('registration_number', 'holder_section', 'holder_signature', 'PROD-1758',
                     'signature électronique sous le document', 'impossible à vérifier', 'facultatif vide'):
            self.assertIn(term, prompt)

    def test_jdd_calendar_boundaries_are_in_prompt_not_python(self):
        prompt = load_prompt('justificatif_domicile_system_prompt')
        for term in ('strictement moins de 6 mois', '12 mois maximum', 'strictement moins de 24 mois',
                     'mois calendaires', 'dernier jour', 'date limite elle-même', 'Date absente, future',
                     'CIVIL_LIABILITY_CERTIFICATE', 'TAX_RETURN_DECLARATION'):
            self.assertIn(term, prompt)
        self.assertNotIn('Ne calcule pas l’âge', prompt)
        self.assertFalse(Path('app/services/document_validation_service.py').exists())

    def test_procedure_dependent_vehicle_rules_are_deferred(self):
        prompt = load_prompt('carte_grise_system_prompt')
        checks = analysis('VEHICLE_REGISTRATION')['checks']
        self.assertEqual([c['code'] for c in checks], ['document_type', 'readability', 'completeness'])
        self.assertIn('réservées à la phase 3', prompt)
        self.assertIn('recto ET au verso', prompt)
