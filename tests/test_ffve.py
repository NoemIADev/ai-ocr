import copy
import io
import unittest
from unittest.mock import Mock, patch

from PIL import Image
from pydantic import ValidationError

from app.schemas.ffve import FFVEAnalysis
from app.schemas.demand import DemandPayload, DemandType
from app.services.bedrock_service import BedrockService
from app.services.image_preprocessor import ImagePreprocessor
from app.services.document_analysis_service import category_for_label
from app.services.demand_review_service import review
from app.services.phase3_prompt_selector import select_phase3_route


def response(status='identified', pages=1):
    return {'documentType': 'FFVE_CERTIFICATE', 'summary': 'Lecture de l’attestation FFVE effectuée.', 'identification': {
        'status': status, 'detectedDocument': {'identified': 'Attestation FFVE',
        'other_document': 'Facture', 'undetermined': 'Document non identifiable'}[status],
        'identityConfidence': 0.9,
        'evidence': {key: 'absent' for key in (
            'ffveLogo', 'attestationTitle', 'presidentSignatureBox', 'presidentSignature',
            'signatureStampBox', 'signatureInStampBox', 'stampInBox')}},
        'data': {'fields': [], 'fullTextByPage': [] if status == 'other_document' else
                 [{'page': n, 'text': 'Texte lisible'} for n in range(1, pages + 1)],
                 'additionalMention': 'Conservée'},
        'extractionConfidence': None if status == 'other_document' else 0.8,
        'readingIssues': []}


class FFVETests(unittest.TestCase):
    def run_review(self, answers, *, filename='Attestation FFVE', pages=1, missing=False, pdf=False, demand_type=11):
        buffer = io.BytesIO()
        image = Image.new('RGB', (100, 80), 'white')
        image.save(buffer, format='PDF' if pdf else 'PNG', **(
            {'save_all': True, 'append_images': [image.copy() for _ in range(pages - 1)]} if pdf else {}))
        # Les libellés connus passent désormais aussi par la classification.
        if answers and isinstance(answers[0], dict) and 'documentType' in answers[0] and 'detectedDocument' not in answers[0]:
            answers = [{'documentType': answers[0]['documentType'], 'detectedDocument': 'Document reconnu'}, *answers]
        client = Mock()
        client.converse.side_effect = [a if isinstance(a, Exception) else {
            'output': {'message': {'content': [{'toolUse': {'name': 'document_analysis', 'input': a}}]}}
        } for a in answers]
        service = BedrockService(model_id='test', client=client, image_preprocessor=ImagePreprocessor())
        s3 = Mock(); s3.download.return_value = buffer.getvalue()
        refs = [] if missing else [{'ref': str(n), 'extention': 'pdf' if pdf else 'png'}
                                   for n in range(1 if pdf else pages)]
        demand = DemandPayload.model_validate({'id': 1, 'website': 2, 'type': demand_type,
            'attachments': {'a': {'filename': filename, 'refs': refs}}})
        with patch('app.services.document_analysis_service.BedrockService', return_value=service):
            result = review(demand, s3)
        return result, client, s3

    def test_labels_and_vc_identifier(self):
        for label in ('Attestation FFVE', 'attestation_ffve.pdf', 'Autre attestation FFVE',
                      'Attestation Fédération française des véhicules d’époque'):
            self.assertEqual(category_for_label(label), 'FFVE_CERTIFICATE')
        self.assertIsNone(category_for_label('Autre document'))
        self.assertEqual(DemandType.VINTAGE_VEHICLE, 11)
        self.assertEqual(select_phase3_route(DemandPayload(id=1, website=2, type=11)).code, 'VC')

    def test_direct_extraction_never_approves(self):
        result, client, _ = self.run_review([response()])
        self.assertEqual(client.converse.call_count, 2)
        self.assertEqual(result['summary']['COMPLIANT'], 0)
        self.assertEqual(result['summary']['phase1']['identified'], 1)
        self.assertNotIn('verdict', result)
        self.assertNotIn('automaticValidationAllowed', result['review'])
        analysis = result['attachments']['a']['analysis']
        self.assertNotIn('status', analysis)
        self.assertEqual(analysis['data']['additionalMention'], 'Conservée')

    def test_generic_classifies_then_extracts(self):
        result, client, _ = self.run_review([
            {'documentType': 'FFVE_CERTIFICATE', 'detectedDocument': 'Attestation FFVE'}, response()
        ], filename='Autre document')
        self.assertEqual(client.converse.call_count, 2)
        self.assertIn('analysis', result['attachments']['a'])

    def test_all_pages_images_and_pdf(self):
        for pdf in (False, True):
            with self.subTest(pdf=pdf):
                result, client, s3 = self.run_review([response(pages=2)], pages=2, pdf=pdf)
                entry = result['attachments']['a']
                self.assertEqual(entry['pageCount'], 2)
                self.assertEqual(len(entry['analysis']['data']['fullTextByPage']), 2)
                blocks = client.converse.call_args.kwargs['messages'][0]['content']
                self.assertEqual(sum('image' in b for b in blocks), 0 if pdf else 4)
                self.assertEqual(sum('document' in b for b in blocks), 1 if pdf else 0)
                self.assertEqual(s3.download.call_count, 1 if pdf else 2)

    def test_uncertain_and_other_document(self):
        uncertain = response('undetermined')
        uncertain['data']['fields'] = [{'label': 'Zone', 'rawValue': '00[illisible]',
            'normalizedValue': None, 'readingStatus': 'partially_readable', 'page': 1, 'confidence': 0.2}]
        uncertain['readingIssues'] = [{'page': 1, 'field': 'Zone', 'issue': 'Flou'}]
        for answer in (uncertain, response('other_document')):
            result, _, _ = self.run_review([answer])
            self.assertEqual(result['attachments']['a']['analysis'], answer)
            self.assertNotIn('verdict', result)

    def test_missing_and_errors(self):
        result, client, s3 = self.run_review([], missing=True)
        self.assertEqual(result['attachments']['a']['error']['kind'], 'missing_document')
        client.converse.assert_not_called(); s3.download.assert_not_called()
        for answer, kind in ((RuntimeError('offline'), 'technical_error'),
                             ({'bad': 'json'}, 'invalid_response')):
            result, _, _ = self.run_review([answer, answer])
            self.assertEqual(result['attachments']['a']['error']['kind'], kind)

    def test_contract_rejects_bad_scores_duplicate_pages_and_other_extraction(self):
        for mutate in (
            lambda a: a.update(extractionConfidence=1.1),
            lambda a: a['data']['fullTextByPage'].append({'page': 1, 'text': 'duplicate'}),
            lambda a: a['identification'].update(status='other_document', detectedDocument='Facture'),
            lambda a: a.update(status='COMPLIANT'),
        ):
            answer = copy.deepcopy(response()); mutate(answer)
            with self.assertRaises(ValidationError):
                FFVEAnalysis.model_validate(answer)
        with self.assertRaises(ValueError):
            FFVEAnalysis.model_validate(response()).validate_pages(2)

    def test_address_change_existing_contract(self):
        answer = {'documentType': 'VEHICLE_REGISTRATION', 'status': 'COMPLIANT', 'confidence': 0.9,
                  'data': {}, 'checks': [], 'warnings': [], 'summary': 'La carte grise est conforme.'}
        # No phase 3 for this assertion: the individual non-FFVE contract stays intact.
        result, _, _ = self.run_review([answer], filename='Carte grise', demand_type=None)
        self.assertEqual(result['summary']['COMPLIANT'], 1)
        self.assertEqual(result['attachments']['a']['analysis'], answer)

    def test_incomplete_page_transcription_is_invalid_response(self):
        result, _, _ = self.run_review([response(), response()], pages=2)
        self.assertEqual(result['attachments']['a']['error']['kind'], 'invalid_response')

    def test_address_change_still_calls_existing_phase3(self):
        phase3 = {'status': 'MANUAL_REVIEW_REQUIRED', 'automaticValidationAllowed': False}
        with patch('app.services.demand_review_service.review_phase3', return_value=phase3) as reviewer:
            result, _, _ = self.run_review([{'documentType': 'VEHICLE_REGISTRATION',
                'status': 'COMPLIANT', 'confidence': 0.9, 'data': {}, 'checks': [], 'warnings': [], 'summary': 'La carte grise est conforme.'}],
                filename='Carte grise', demand_type=2)
        self.assertEqual(reviewer.call_args.kwargs['prompt_name'], 'adress_change_conformity')
        self.assertEqual(result['review'], phase3)
