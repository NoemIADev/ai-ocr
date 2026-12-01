"""Intégration CEPC : appels Bedrock simulés, aucune validation métier réelle."""
import io
from datetime import date
import json
import unittest
from contextlib import redirect_stdout
from unittest.mock import AsyncMock, Mock, patch

from PIL import Image
from pydantic import ValidationError

from app.processors.driving_test_certificate import DrivingTestCertificateProcessor
from app.schemas.demand import DemandPayload
from app.schemas.driving_test_certificate import DrivingTestCertificateAnalysis
from app.services.bedrock_service import BedrockService, InvalidBedrockResponseError
from app.services.demand_review_service import review
from app.services.document_analysis_service import DocumentClassification, category_for_label, review_documents
from app.services.phase3_review_service import build_input
from app.services.prompt_loader import load_prompt
from app import worker_test
from types import SimpleNamespace
import asyncio


MODULE = 'app.services.document_analysis_service'


def certificate(status='identified'):
    return dict(documentType='DRIVING_TEST_CERTIFICATE' if status == 'identified' else None,
        identificationStatus=status, data=dict(documentTitle='Certificat d’examen au permis de conduire',
        validityStartDate='2026-10-02', holderLastName='Dupont', holderFirstNames='Anne Marie',
        nephNumber='001234567890', examResult='FAVORABLE', examDate='2026-10-01',
        licenceCategory='B', examinerCode='007A', restrictionCodes=[dict(code='01.06', label='Lunettes')]),
        observations=[], summary='Les informations du CEPC ont été extraites.')


def classification(category='DRIVING_TEST_CERTIFICATE'):
    return dict(documentType=category, detectedDocument='Certificat d’examen au permis de conduire')


def licence():
    return dict(documentType='DRIVING_LICENCE', status='COMPLIANT', confidence=0.9,
                data={}, checks=[], warnings=[], summary='Le permis est conforme selon les contrôles individuels.')


class DrivingTestCertificateTests(unittest.TestCase):
    def assert_phase1_preserved(self, output, extraction):
        self.assertEqual({key: output[key] for key in extraction if key != 'summary'},
                         {key: value for key, value in extraction.items() if key != 'summary'})

    def run_review(self, answers, *, label='Permis de conduire', pdf=False, pages=1,
                   attachments=None, demand_type=None, orchestrate=False):
        image = Image.new('RGB', (120, 100), 'white')
        buffer = io.BytesIO()
        image.save(buffer, format='PDF' if pdf else 'PNG', **(
            {'save_all': True, 'append_images': [image.copy() for _ in range(pages - 1)]} if pdf else {}))
        client = Mock()
        client.converse.side_effect = [a if isinstance(a, Exception) else {
            'output': {'message': {'content': [{'toolUse': {'name': 'document_analysis', 'input': a}}]}}}
            for a in answers]
        bedrock = BedrockService(model_id='test', client=client)
        s3 = Mock(download=Mock(return_value=buffer.getvalue()))
        demand = DemandPayload(id=123, website=1, type=demand_type, attachments=attachments or {
            'a': dict(filename=label, refs=[dict(ref=str(n), extention='pdf' if pdf else 'png')
                                           for n in range(1 if pdf else pages)])})
        with patch(MODULE + '.BedrockService', return_value=bedrock):
            result = (review if orchestrate else review_documents)(demand, s3, reference_date=date(2026, 10, 14))
        return result, client, s3, demand

    def test_labels_and_classification_schema(self):
        for label in ('CEPC', 'CEPC.pdf', 'Certificat d’examen au permis de conduire',
                      'Attestation de réussite à l’examen du permis de conduire', 'DRIVING_TEST_CERTIFICATE'):
            self.assertEqual(category_for_label(label), 'DRIVING_TEST_CERTIFICATE')
        self.assertEqual(DocumentClassification.model_validate(classification()).documentType,
                         'DRIVING_TEST_CERTIFICATE')
        prompt = load_prompt('document_classification')
        self.assertIn('### `DRIVING_TEST_CERTIFICATE`', prompt)
        self.assertIn('attestation de\nréussite au code de la route', prompt)

    def test_worker_calls_processor_for_cepc_in_licence_block(self):
        processor = DrivingTestCertificateProcessor()
        with patch.object(DrivingTestCertificateProcessor, 'process_blocks', wraps=processor.process_blocks) as call:
            result, client, s3, _ = self.run_review([classification(), certificate()])
        call.assert_called_once()
        entry = result['attachments']['a']
        self.assertEqual(entry['processor'], 'DrivingTestCertificateProcessor')
        self.assertEqual(entry['prompt'], 'certificat_permis_prompt')
        self.assertEqual(entry['phase'], 2)
        self.assert_phase1_preserved(entry['analysis'], certificate())
        self.assertEqual(entry['routing']['depositLabel'], 'Permis de conduire')
        self.assertTrue(entry['routing']['misplaced'])
        self.assertEqual(entry['sources'], [{'s3Key': '0'}])
        self.assertEqual(client.converse.call_count, 2)
        s3.download.assert_called_once_with('0')
        schema = client.converse.call_args.kwargs['toolConfig']['tools'][0]['toolSpec']['inputSchema']['json']
        self.assertIn('DrivingTestCertificateData', json.dumps(schema))
        self.assertFalse(any('Date de référence' in b.get('text', '')
                             for b in client.converse.call_args.kwargs['messages'][0]['content']))

    def test_generic_or_wrong_block(self):
        for label in ('Autre', 'Document', 'Justificatif de domicile', 'CEPC'):
            with self.subTest(label=label):
                result, client, _, _ = self.run_review([classification(), certificate()], label=label)
                self.assert_phase1_preserved(result['attachments']['a']['analysis'], certificate())
                self.assertEqual(client.converse.call_count, 2)

    def test_definitive_licence_keeps_its_existing_processor_prompt(self):
        for label in ('Permis de conduire', 'CEPC'):
            result, client, _, _ = self.run_review([classification('DRIVING_LICENCE'), licence()], label=label)
            entry = result['attachments']['a']
            self.assertEqual(entry['prompt'], 'permis_conduire_system_prompt')
            self.assertEqual(entry['analysis'], licence())
            self.assertNotIn('phase1', result['summary'])
            self.assertEqual(client.converse.call_count, 2)

    def test_code_success_registration_and_invitation_not_treated_as_cepc(self):
        for label in ('Attestation de réussite au code de la route',
                      'Attestation de réussite au code du permis de conduire',
                      'Convocation à l’examen du permis de conduire',
                      'Attestation d’inscription au permis de conduire'):
            self.assertIsNone(category_for_label(label))
            result, client, _, _ = self.run_review([classification('OTHER')], label=label)
            self.assertNotIn('analysis', result['attachments']['a'])
            self.assertEqual(result['attachments']['a']['error']['kind'], 'unsupported_document')
            self.assertEqual(client.converse.call_count, 1)
        self.assertIn('attestation de réussite au code de la route', load_prompt('certificat_permis_prompt'))

    def test_schema_preserves_identifiers_and_distinct_dates(self):
        result = DrivingTestCertificateAnalysis.model_validate(certificate()).model_dump(mode='json')
        self.assertEqual(result['data']['nephNumber'], '001234567890')
        self.assertEqual(result['data']['examinerCode'], '007A')
        self.assertEqual(result['data']['restrictionCodes'][0]['code'], '01.06')
        self.assertNotEqual(result['data']['validityStartDate'], result['data']['examDate'])
        for field in ('nephNumber', 'examinerCode'):
            bad = certificate(); bad['data'][field] = 123
            with self.assertRaises(ValidationError):
                DrivingTestCertificateAnalysis.model_validate(bad)

    def test_missing_start_date_is_not_replaced_by_exam_date(self):
        raw = certificate(); raw['data']['validityStartDate'] = None
        raw['observations'] = [dict(field='validityStartDate', issue='absent', detail='Mention absente')]
        result, _, _, _ = self.run_review([classification(), raw])
        self.assertIsNone(result['attachments']['a']['analysis']['data']['validityStartDate'])
        self.assertEqual(result['attachments']['a']['analysis']['data']['examDate'], '2026-10-01')
        self.assertEqual(result['attachments']['a']['analysis']['observations'], raw['observations'])

    def test_all_fields_nullable_and_restrictions_null_or_empty(self):
        for restrictions in (None, []):
            raw = certificate(); raw['data'] = dict.fromkeys(raw['data'])
            raw['data']['restrictionCodes'] = restrictions
            self.assertEqual(DrivingTestCertificateAnalysis.model_validate(raw).data.restrictionCodes, restrictions)

    def test_data_string_rejected_in_schema_and_worker(self):
        raw = certificate(); raw['data'] = json.dumps(raw['data'])
        with self.assertRaises(ValidationError):
            DrivingTestCertificateAnalysis.model_validate(raw)
        result, _, _, _ = self.run_review([classification(), raw, raw])
        self.assertEqual(result['attachments']['a']['error']['kind'], 'invalid_response')
        self.assertNotIn('analysis', result['attachments']['a'])
        self.assertEqual(result['attachments']['a']['rawResponse'], raw)

    def test_identification_outcomes_are_not_technical_errors(self):
        for status, summary_key in (('not_identified', 'other_document'), ('uncertain', 'undetermined')):
            raw = certificate(status)
            result, client, _, _ = self.run_review([classification(), raw])
            self.assert_phase1_preserved(result['attachments']['a']['analysis'], raw)
            self.assertNotIn('error', result['attachments']['a'])
            self.assertEqual(result['summary']['phase1'][summary_key], 1)
            self.assertEqual(client.converse.call_count, 2)  # Aucune boucle de réanalyse.
        for raw in ({**certificate(), 'documentType': None},
                    {**certificate('uncertain'), 'documentType': 'DRIVING_TEST_CERTIFICATE'}):
            with self.assertRaises(ValidationError):
                DrivingTestCertificateAnalysis.model_validate(raw)

    def test_multipage_pdf_and_multiple_images_reuse_all_sources(self):
        for pdf in (True, False):
            result, client, s3, _ = self.run_review([classification(), certificate()], pdf=pdf, pages=2)
            self.assert_phase1_preserved(result['attachments']['a']['analysis'], certificate())
            self.assertEqual(s3.download.call_count, 1 if pdf else 2)
            for request in client.converse.call_args_list:
                blocks = request.kwargs['messages'][0]['content']
                self.assertEqual(sum('document' in b for b in blocks), 1 if pdf else 0)
                self.assertEqual(sum('image' in b for b in blocks), 0 if pdf else 4)
            first = client.converse.call_args_list[0].kwargs['messages'][0]['content'][:-1]
            second = client.converse.call_args_list[1].kwargs['messages'][0]['content'][:-1]
            self.assertEqual(first, second)

    def test_errors_do_not_stop_other_documents(self):
        attachments = {key: dict(filename='Permis de conduire', refs=[dict(ref=key, extention='png')])
                       for key in ('bad', 'good')}
        for failure, kind in ((RuntimeError('offline'), 'technical_error'), ({'bad': 'json'}, 'invalid_response')):
            failures = [failure] if isinstance(failure, Exception) else [failure, failure]
            result, _, _, _ = self.run_review([classification(), *failures,
                classification('DRIVING_LICENCE'), licence()], attachments=attachments)
            self.assertEqual(result['attachments']['bad']['error']['kind'], kind)
            self.assertEqual(result['attachments']['good']['analysis'], licence())

    def test_phase1_followed_by_individual_checks_without_global_phase3(self):
        for exam_result in ('FAVORABLE', 'DEFAVORABLE', None):
            raw = certificate(); raw['data']['examResult'] = exam_result
            # Aucune substitution entre examen et début de validité.
            raw['data']['examDate'] = '2000-01-01'
            result, client, _, _ = self.run_review([classification(), raw], orchestrate=True, demand_type=2)
            output = result['attachments']['a']['analysis']
            self.assert_phase1_preserved(output, raw)
            self.assertEqual(output['validity']['effectiveExpiryDate'], '2027-02-02')
            self.assertEqual(output['validity']['referenceDate'], '2026-10-14')
            self.assertEqual(output['status'], 'MANUAL_REVIEW_REQUIRED')  # Règles nécessaires non définies.
            self.assertIsNone(output['confidence'])
            self.assertEqual(result['summary']['MANUAL_REVIEW_REQUIRED'], 1)
            self.assertNotIn('verdict', result)
            self.assertEqual(result['review']['reason'], 'CEPC_PHASE_3_NOT_CONFIGURED')
            self.assertNotIn('automaticValidationAllowed', result['review'])
            self.assertEqual(client.converse.call_count, 2)
        with patch('app.services.demand_review_service.review_phase3') as phase3:
            self.run_review([classification(), certificate()], orchestrate=True, demand_type=2)
        phase3.assert_not_called()

    def test_phase1_output_can_be_serialized_forwarded_and_displayed(self):
        raw = certificate(); raw['observations'] = [dict(field='document', issue='identification', detail='Titre lu')]
        result, _, _, demand = self.run_review([classification(), raw])
        self.assert_phase1_preserved(build_input(demand, result['attachments'])['documents'][0]['analysis'], raw)
        stream = io.StringIO()
        job = SimpleNamespace(payload={'demand': demand.model_dump()})
        with patch.object(worker_test, 'AsyncSessionLocal'), patch.object(
            worker_test, '_get_pending_job_by_id', AsyncMock(return_value=job)), patch.object(
            worker_test, '_process_job_test', AsyncMock(return_value=result)), redirect_stdout(stream):
            asyncio.run(worker_test.run_worker_test())
        self.assertIn('001234567890', stream.getvalue())
        self.assertIn('Titre lu', stream.getvalue())

    def test_processor_upload_and_s3_entry_points(self):
        processor = DrivingTestCertificateProcessor()
        pdf = io.BytesIO(); Image.new('RGB', (120, 100)).save(pdf, format='PDF')
        client = Mock(model_id='test')
        client.extract_tool_input.return_value = certificate()
        with patch('app.processors.driving_test_certificate.BedrockService', return_value=client):
            self.assert_phase1_preserved(processor.process([pdf.getvalue()]).to_dict(), certificate())
            s3 = Mock(download=Mock(return_value=pdf.getvalue()))
            with patch('app.processors.driving_test_certificate.S3Service', return_value=s3):
                self.assert_phase1_preserved(processor.process_from_s3('bucket', [('scan', 'pdf')]).to_dict(), certificate())
            s3.download.assert_called_once_with('scan')
        self.assertEqual(client.converse.call_count, 2)  # Extraction seule pour type explicite.
        raw = certificate(); raw['data'] = json.dumps(raw['data'])
        client.extract_tool_input.return_value = raw
        with self.assertRaises(InvalidBedrockResponseError):
            processor.process_blocks(client, [])

    def test_logs_mask_urls_secrets_and_show_routing_and_structured_output(self):
        raw = certificate(); raw['observations'] = [dict(field='document', issue='identification',
            detail='https://example.test/scan?signature=secret')]
        with self.assertLogs(MODULE, level='DEBUG') as logs:
            self.run_review([classification(), raw])
        output = '\n'.join(logs.output)
        self.assertIn('DrivingTestCertificateProcessor', output)
        self.assertIn('réorientation permis→CEPC=True', output)
        self.assertIn('"nephNumber": "001234567890"', output)
        self.assertIn('[URL REDACTED]', output)
        self.assertNotIn('signature=secret', output)

    def test_api_registry_accepts_explicit_cepc_type(self):
        from app.api.ocr_routes import _get_processor
        self.assertIsInstance(_get_processor('driving_test_certificate'), DrivingTestCertificateProcessor)

    def test_unidentifiable_document_is_not_forced_into_cepc(self):
        result, client, _, _ = self.run_review([
            dict(documentType='UNKNOWN', detectedDocument='Document non identifiable')], label='CEPC')
        self.assertNotIn('analysis', result['attachments']['a'])
        self.assertEqual(result['attachments']['a']['error']['kind'], 'unsupported_document')
        self.assertEqual(client.converse.call_count, 1)

    def test_missing_reference_keeps_existing_missing_document_contract(self):
        result, client, s3, _ = self.run_review([], attachments={'a': dict(filename='CEPC', refs=[])})
        self.assertEqual(result['attachments']['a']['error']['kind'], 'missing_document')
        client.converse.assert_not_called()
        s3.download.assert_not_called()

    def test_mixed_dossier_all_documents_extracted_before_explicit_phase3_skip(self):
        attachments = {key: dict(filename='Permis de conduire', refs=[dict(ref=key, extention='png')])
                       for key in ('cepc', 'licence')}
        observed, phase_events = [], []
        with patch('app.services.demand_review_service.review_phase3') as phase3, patch(
            'app.services.demand_review_service.review_documents', wraps=review_documents) as documents:
            result, client, _, _ = self.run_review([classification(), certificate(),
                classification('DRIVING_LICENCE'), licence()], attachments=attachments,
                demand_type=2, orchestrate=True)
        documents.assert_called_once()
        phase3.assert_not_called()
        self.assert_phase1_preserved(result['attachments']['cepc']['analysis'], certificate())
        self.assertEqual(result['attachments']['licence']['analysis'], licence())
        self.assertEqual(result['summary']['COMPLIANT'], 1)
        self.assertEqual(result['summary']['phase1']['identified'], 1)
        self.assertEqual(client.converse.call_count, 4)
        self.assertEqual(result['review']['reason'], 'CEPC_PHASE_3_NOT_CONFIGURED')
        # Le worker test reçoit aussi les données et la raison explicite de non-exécution.
        with patch('app.services.demand_review_service.review_documents', return_value=result), patch(
            'app.services.demand_review_service.review_phase3') as phase3:
            review(DemandPayload(id=123, website=1, type=2), Mock(),
                   documents_observer=observed.append, observer=lambda tag, payload: phase_events.append((tag, payload)))
        self.assertEqual(observed, [result['attachments']])
        self.assertEqual(phase_events[0][0], 'NOT_RUN')
        self.assertIn('CEPC', phase_events[0][1]['message'])
        phase3.assert_not_called()
