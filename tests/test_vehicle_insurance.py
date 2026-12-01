import copy
import io
import json
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from PIL import Image
from pydantic import ValidationError

from app.schemas.document_analysis import VehicleInsuranceAnalysis
from app.schemas.demand import DemandPayload
from app.services.bedrock_service import BedrockService, InvalidBedrockResponseError
from app.services.document_analysis_service import category_for_label, review_documents
from app.services.phase3_review_service import build_input, review_phase3
from app.services.phase3_prompt_selector import select_phase3_route
from app.processors.vehicle_insurance import VehicleInsuranceProcessor
from app.services.prompt_loader import load_prompt


def answer():
    return dict(documentType='VEHICLE_INSURANCE', status='COMPLIANT', confidence=0.9, summary='Les informations de l’assurance sont exploitables.',
        checks=[], warnings=[], anomalies=[], uncertainties=[], data=dict(
            isVehicleInsurance=True, documentTitle='Mémo assurance', documentSubtype='memo',
            insurer={'name': 'Assureur'}, contractNumber=None,
            persons=[dict(role='assuré', fullName='Autre personne', address=None, page=1)],
            issueDate=dict(raw=None, normalized=None), additionalFields=[], vehicles=[dict(
                registrationPlateRaw='AA-123-BB', registrationPlateNormalized='AA123BB',
                vin=None, brand=None, model=None, vehicleType=None, page=2,
                coverageStartDate=dict(raw='01/01/2020', normalized='2020-01-01'),
                coverageEndDate=dict(raw=None, normalized=None))]))


class VehicleInsuranceTests(unittest.TestCase):
    def run_review(self, answers, label='Assurance véhicule', missing=False, pdf=False):
        image = Image.new('RGB', (80, 80), 'white')
        buffer = io.BytesIO()
        image.save(buffer, format='PDF' if pdf else 'PNG', **(
            {'save_all': True, 'append_images': [image.copy()]} if pdf else {}))
        # Les libellés connus passent désormais aussi par la classification.
        if answers and isinstance(answers[0], dict) and 'documentType' in answers[0] and 'detectedDocument' not in answers[0]:
            answers = [{'documentType': answers[0]['documentType'], 'detectedDocument': 'Document reconnu'}, *answers]
        client = Mock()
        client.converse.side_effect = [a if isinstance(a, Exception) else {
            'output': {'message': {'content': [{'toolUse': {
                'name': 'document_analysis', 'input': a}}]}}} for a in answers]
        service = BedrockService(model_id='test', client=client)
        s3 = Mock(download=Mock(return_value=buffer.getvalue()))
        demand = DemandPayload(id=1, website=2, type=1, attachments={
            'insurance': {'filename': label, 'required': False,
                'refs': [] if missing else [{'ref': 'scan', 'extention': 'pdf' if pdf else 'png'}]}})
        with patch('app.services.document_analysis_service.BedrockService', return_value=service):
            result = review_documents(demand, s3)
        return result, client, s3, demand

    def test_labels(self):
        for label in ('Attestation assurance véhicule', 'Mémo assurance auto',
                      'Avis échéance assurance voiture', 'Attestation titulaire contrat assurance véhicule',
                      'Ancienne carte verte', 'VEHICLE_INSURANCE'):
            self.assertEqual(category_for_label(label), 'VEHICLE_INSURANCE')
        self.assertEqual(category_for_label('Assurance habitation'), 'PROOF_OF_ADDRESS')
        self.assertIsNone(category_for_label('Autre assurance véhicule'))
        self.assertIsNone(category_for_label('Assurance'))

    def test_direct_and_classified_routes(self):
        for label, answers in (('Assurance véhicule', [answer()]), ('Autre', [
            {'documentType': 'VEHICLE_INSURANCE', 'detectedDocument': 'Mémo assurance'}, answer()])):
            result, client, _, _ = self.run_review(answers, label)
            self.assertEqual(result['attachments']['insurance']['analysis'], answer())
            self.assertEqual(client.converse.call_count, 2)
            request = client.converse.call_args.kwargs
            self.assertFalse(any('Date de référence' in b.get('text', '') for b in request['messages'][0]['content']))
            schema = request['toolConfig']['tools'][0]['toolSpec']['inputSchema']['json']
            self.assertIn('InsuranceData', json.dumps(schema))

    def test_housing_after_classification(self):
        housing = dict(documentType='PROOF_OF_ADDRESS', status='COMPLIANT', confidence=0.9, summary='Les informations de l’assurance sont exploitables.',
                       data={'document_type': 'assurance habitation'}, checks=[], warnings=[])
        result, client, _, _ = self.run_review([
            {'documentType': 'PROOF_OF_ADDRESS', 'detectedDocument': 'Assurance habitation'}, housing], 'Autre')
        self.assertEqual(result['attachments']['insurance']['analysis'], housing)
        self.assertIn('justificatif', client.converse.call_args.kwargs['system'][0]['text'].lower())

    def test_anomalies_and_uncertainties(self):
        for code, label in (('NOT_VEHICLE_INSURANCE', 'absent'),
                            ('INSURANCE_START_DATE_MISSING', 'attestation non datée'),
                            ('REGISTRATION_PLATE_MISSING', 'invalide'),
                            ('UNREADABLE_DOCUMENT', 'illisible floue')):
            raw = answer(); raw['status'] = 'NON_COMPLIANT'
            raw['anomalies'] = [dict(code=code, jiraAnomaly=label, message=label,
                                    field=None, page=1, evidence='Observation')]
            result, _, _, _ = self.run_review([raw])
            self.assertEqual(result['attachments']['insurance']['analysis'], raw)
        raw = answer(); raw['status'] = 'MANUAL_REVIEW_REQUIRED'
        raw['uncertainties'] = [dict(field='date', reason='Ambiguë', page=1)]
        self.assertEqual(VehicleInsuranceAnalysis.model_validate(raw).status, 'MANUAL_REVIEW_REQUIRED')

    def test_no_end_date_expired_date_or_other_person_does_not_reject(self):
        for end in (None, '2020-12-31'):
            raw = answer(); raw['data']['vehicles'][0]['coverageEndDate'] = dict(raw=end, normalized=end)
            result, _, _, _ = self.run_review([raw])
            self.assertEqual(result['summary']['COMPLIANT'], 1)
        prompt = load_prompt('prompt_assurance_vehicule')
        self.assertIn('sans comparaison avec les autres pièces ni avec la date du jour', prompt)
        self.assertIn('sans les comparer à l’identité du client', prompt)

    def test_pdf_preserves_existing_native_multipage_circuit(self):
        result, client, s3, _ = self.run_review([answer()], pdf=True)
        blocks = client.converse.call_args.kwargs['messages'][0]['content']
        pdf = next(b['document']['source']['bytes'] for b in blocks if 'document' in b)
        import pypdfium2
        with pypdfium2.PdfDocument(pdf) as document:
            self.assertEqual(len(document), 2)
        s3.download.assert_called_once_with('scan')
        self.assertEqual(len(result['attachments']['insurance']['analysis']['data']['vehicles']), 1)

    def test_missing_unknown_and_invalid_structure(self):
        result, client, s3, _ = self.run_review([], missing=True)
        self.assertEqual(result['attachments']['insurance']['error']['kind'], 'missing_document')
        client.converse.assert_not_called(); s3.download.assert_not_called()
        result, _, _, _ = self.run_review([{'documentType': 'UNKNOWN', 'detectedDocument': 'Document non identifiable'}], 'Autre')
        self.assertEqual(result['attachments']['insurance']['error']['kind'], 'unsupported_document')
        for raw in ({'bad': 'json'}, {**answer(), 'data': json.dumps(answer()['data'])},
                    {**answer(), 'data': {}}, RuntimeError('offline')):
            result, _, _, _ = self.run_review([raw, raw])
            entry = result['attachments']['insurance']
            self.assertNotIn('analysis', entry)
            self.assertEqual(entry['error']['kind'], 'technical_error' if isinstance(raw, Exception) else 'invalid_response')

    def test_empty_reference_and_error_continue_to_next_attachment(self):
        demand = DemandPayload(id=1, website=2, attachments={
            'empty': {'filename': 'Assurance véhicule', 'refs': [{'ref': '', 'extention': 'pdf'}]},
            'bad': {'filename': 'Assurance véhicule', 'refs': [{'ref': 'bad', 'extention': 'pdf'}]},
            'good': {'filename': 'Assurance véhicule', 'refs': [{'ref': 'good', 'extention': 'pdf'}]},
        })
        s3 = Mock(download=Mock(return_value=b'%PDF-test'))
        with patch('app.services.document_analysis_service.BedrockService'), \
             patch('app.services.document_analysis_service._analyse', side_effect=[{'bad': 'json'}, {'documentType': 'VEHICLE_INSURANCE', 'detectedDocument': 'Assurance véhicule'}, answer()]):
            result = review_documents(demand, s3)
        entries = result['attachments']
        self.assertEqual(entries['empty']['error']['kind'], 'missing_document')
        self.assertEqual(entries['bad']['error']['kind'], 'invalid_response')
        self.assertEqual(entries['good']['analysis'], answer())
        self.assertEqual(s3.download.call_count, 2)

    def test_transmission_to_configured_ct(self):
        result, _, _, demand = self.run_review([answer()])
        payload = build_input(demand, result['attachments'])
        document = payload['documents'][0]
        self.assertEqual(document['attachmentId'], 'insurance')
        self.assertFalse(document['required'])
        self.assertEqual(document['analysis'], answer())
        self.assertEqual(select_phase3_route(demand).prompt_name, 'changement_titulaire_conformity')

    def test_phase3_request_contains_attached_insurance(self):
        result, _, _, demand = self.run_review([answer()])
        client = Mock()
        client.converse.side_effect = RuntimeError('offline')
        service = BedrockService(model_id='test', client=client)
        with patch('app.services.phase3_review_service.load_prompt', return_value='Conformité'):
            review_phase3(demand, result['attachments'], prompt_name='test',
                          bedrock_factory=lambda **kwargs: service)
        payload = json.loads(client.converse.call_args.kwargs['messages'][0]['content'][0]['text'])
        self.assertEqual(payload['documents'][0]['attachmentId'], 'insurance')
        self.assertEqual(payload['documents'][0]['analysis'], answer())

    def test_processor_uses_strict_structured_contract(self):
        with patch('app.processors.vehicle_insurance._blocks_for_files', return_value=([], [])), \
             patch('app.processors.vehicle_insurance.BedrockService'), \
             patch('app.processors.vehicle_insurance._analyse', return_value=answer()):
            self.assertIsInstance(VehicleInsuranceProcessor().process([b'file']), VehicleInsuranceAnalysis)
        raw = answer(); raw['data'] = '{}'
        with patch('app.processors.vehicle_insurance._blocks_for_files', return_value=([], [])), \
             patch('app.processors.vehicle_insurance.BedrockService'), \
             patch('app.processors.vehicle_insurance._analyse', return_value=raw):
            with self.assertRaises(InvalidBedrockResponseError):
                VehicleInsuranceProcessor().process([b'file'])

    def test_rejects_phase3_checks_and_invalid_status(self):
        for mutation in (lambda a: a.update(status='UNKNOWN'), lambda a: a['checks'].append(
                dict(code='EXPIRED', status='NON_COMPLIANT', reason='date', evidence='date', pages=[1]))):
            raw = copy.deepcopy(answer()); mutation(raw)
            with self.assertRaises(ValidationError):
                VehicleInsuranceAnalysis.model_validate(raw)

    def test_compliant_insurance_with_uncertainties_is_preserved(self):
        raw = answer()
        raw['uncertainties'] = [
            dict(field='persons[0].role', reason='Rôle contractuel non précisé.', page=1),
            dict(field='vehicles[0].vehicleType', reason='Genre non indiqué.', page=1),
        ]
        for status in ('COMPLIANT', 'NON_COMPLIANT', 'MANUAL_REVIEW_REQUIRED'):
            with self.subTest(status=status):
                raw['status'] = status
                self.assertEqual(VehicleInsuranceAnalysis.model_validate(raw).model_dump(), raw)
                result, _, _, _ = self.run_review([raw], label='Copie Carte Grise actuelle')
                entry = result['attachments']['insurance']
                self.assertEqual(entry['routing']['detectedType'], 'VEHICLE_INSURANCE')
                self.assertTrue(entry['routing']['misplaced'])
                self.assertNotIn('error', entry)
                self.assertEqual(entry['analysis'], raw)

    def test_demand_1465601_insurance_responses_are_accepted_unchanged(self):
        demo = Path(__file__).resolve().parents[1] / 'app' / 'demo'
        for filename in ('506_non_conforme.md', '506_a_verifier.md'):
            with self.subTest(filename=filename):
                content = (demo / filename).read_text(encoding='utf-8')
                raw, _ = json.JSONDecoder().raw_decode(content.split('"rawResponse":', 1)[1].lstrip())
                validated = VehicleInsuranceAnalysis.model_validate(raw)
                self.assertEqual(validated.status, 'COMPLIANT')
                self.assertTrue(validated.uncertainties)
                self.assertEqual(validated.model_dump(), raw)
                result, _, _, _ = self.run_review([raw], label='Copie Carte Grise actuelle')
                entry = result['attachments']['insurance']
                self.assertNotIn('error', entry)
                self.assertEqual(entry['analysis'], raw)
