import copy
import json
import unittest
from unittest.mock import Mock, patch

from botocore.exceptions import ClientError

from analysis_fixtures import analysis, attachment, response
from app.schemas.demand import DemandPayload
from app.schemas.document_analysis import ANALYSIS_MODELS
from app.services import document_analysis_service as service
from app.services.bedrock_service import BedrockService


class DocumentAnalysisTests(unittest.TestCase):
    def setUp(self):
        self.client = Mock()
        self.bedrock = BedrockService(model_id='test', client=self.client)
        self.s3 = Mock(download=Mock(return_value=b'%PDF-test'))
        patcher = patch.object(service, 'BedrockService', return_value=self.bedrock)
        self.factory = patcher.start()
        self.addCleanup(patcher.stop)

    def review(self, attachments=None, **context):
        demand = DemandPayload.model_validate({
            'id': 1, 'website': 2, 'attachments': attachments or {'a': attachment('CERFA immatriculation')}, **context,
        })
        # Known labels also undergo classification before the independent phase-2 response.
        configured = self.client.converse.return_value
        try:
            tool_input = configured['output']['message']['content'][0]['toolUse']['input']
        except (KeyError, TypeError, IndexError):
            tool_input = {}
        if self.client.converse.side_effect is None and isinstance(tool_input, dict) and 'status' in tool_input:
            category = (service.category_for_label(next(iter(demand.attachments.values())).filename)
                        if len(demand.attachments) == 1 else tool_input['documentType'])
            def answer_phase(**kwargs):
                schema = kwargs['toolConfig']['tools'][0]['toolSpec']['inputSchema']['json']
                if 'const' not in schema['properties']['documentType']:
                    return response({'documentType': category, 'detectedDocument': 'Document reconnu'})
                return configured
            self.client.converse.side_effect = answer_phase
            try:
                return service.review_documents(demand, self.s3, profile='bedrock-profile')
            finally:
                self.client.converse.side_effect = None
        return service.review_documents(demand, self.s3, profile='bedrock-profile')

    def test_every_supported_category_uses_current_contract_and_tool_schema(self):
        labels = {
            'IDENTITY_CARD': 'CNI', 'PASSPORT': 'Passeport', 'RESIDENCE_PERMIT': 'Titre de séjour',
            'DRIVING_LICENCE': 'Permis de conduire', 'VEHICLE_REGISTRATION': 'Carte grise',
            'PROOF_OF_ADDRESS': 'JDD', 'CERFA_REGISTRATION': 'CERFA immatriculation',
            'CERFA_MANDATE': 'CERFA mandat', 'TECHNICAL_INSPECTION': 'Contrôle technique',
            'HOSTING_CERTIFICATE': "Attestation d'hébergement", 'FAMILY_RECORD_BOOK': 'Livret de famille',
        }
        for category, label in labels.items():
            with self.subTest(category=category):
                self.client.reset_mock()
                data = analysis(category)
                self.client.converse.return_value = response(data)
                entry = self.review({'a': attachment(label)})['attachments']['a']
                self.assertEqual(entry['analysis'], data)
                self.assertTrue(entry['analysis']['summary'].strip())
                self.assertEqual(self.client.converse.call_count, 2)
                call = self.client.converse.call_args.kwargs
                self.assertEqual(call['system'][0]['text'], service.load_prompt(entry['prompt']))
                schema = call['toolConfig']['tools'][0]['toolSpec']['inputSchema']['json']
                self.assertEqual(schema['properties']['documentType']['const'], category)
                self.assertEqual(call['inferenceConfig'], {'maxTokens': 8000})

    def test_model_decision_is_preserved_without_business_recalculation(self):
        for status in ('COMPLIANT', 'NON_COMPLIANT', 'MANUAL_REVIEW_REQUIRED'):
            with self.subTest(status=status):
                data = analysis(status=status)
                data['confidence'] = 0.01
                data['warnings'] = ['La signature est illisible.']
                data['data']['vehicle']['registration_number'] = None
                # Même une incohérence métier structurée ne doit pas devenir une règle Python cachée.
                data['checks'][0].update(status='NON_COMPLIANT', reason='Autre document', evidence='Titre visible')
                original = copy.deepcopy(data)
                self.client.converse.return_value = response(data)
                result = self.review()
                self.assertEqual(result['attachments']['a']['analysis'], original)
                self.assertEqual(result['summary'][status], 1)
                self.assertNotIn('verdict', result)
                self.assertEqual(result['review']['reason'], 'PHASE_3_NOT_RUN')
                self.assertEqual(data, original)

    def test_no_demand_or_procedure_is_sent_to_phase2(self):
        self.client.converse.return_value = response(analysis())
        self.review(typeLabel='Changement de titulaire', firstname='PRIVATE_TEST_NAME', vehicle={'vin': 'PRIVATE_TEST_VIN'})
        sent = json.dumps(self.client.converse.call_args.kwargs, default=str, ensure_ascii=False)
        self.assertNotIn('PRIVATE_TEST_NAME', sent)
        self.assertNotIn('PRIVATE_TEST_VIN', sent)
        self.assertNotIn('Démarche pour la phase 2', sent)
        self.assertIn('Date de référence', sent)
        self.factory.assert_called_once_with(profile='bedrock-profile')

    def test_unknown_label_classifies_once_and_reuses_prepared_files(self):
        self.client.converse.side_effect = [response({'documentType': 'CERFA_REGISTRATION', 'detectedDocument': 'Cerfa 13750'}), response(analysis())]
        entry = self.review({'a': attachment('Autre')})['attachments']['a']
        self.assertEqual(entry['analysis']['documentType'], 'CERFA_REGISTRATION')
        self.s3.download.assert_called_once_with('file.pdf')
        self.assertEqual(self.client.converse.call_count, 2)
        first, second = self.client.converse.call_args_list
        self.assertEqual(first.kwargs['system'][0]['text'], service.load_prompt('document_classification'))
        self.assertEqual(second.kwargs['system'][0]['text'], service.load_prompt('cerfa_immatriculation'))
        self.assertEqual(first.kwargs['inferenceConfig'], {'maxTokens': 500})
        self.assertEqual(first.kwargs['messages'][0]['content'][0], second.kwargs['messages'][0]['content'][0])

    def test_unsupported_type_keeps_detected_label_without_analysis(self):
        for category in ('OTHER', 'UNKNOWN'):
            with self.subTest(category=category):
                self.client.reset_mock()
                self.client.converse.return_value = response({'documentType': category, 'detectedDocument': 'Document hors périmètre'})
                entry = self.review({'a': attachment('Autre')})['attachments']['a']
                self.assertEqual(entry['error']['kind'], 'unsupported_document')
                self.assertEqual(entry['classification']['detectedDocument'], 'Document hors périmètre')
                self.assertNotIn('analysis', entry)
                self.client.converse.assert_called_once()

    def test_invalid_structure_keeps_data_without_claiming_business_invalidity(self):
        mutations = (
            lambda d: d.update(status='OK'),
            lambda d: d.update(confidence=1.2),
            lambda d: d.pop('checks'),
            lambda d: d['checks'][0].update(status='validé'),
            lambda d: d['data']['primary_holder'].update(sex='X'),
            lambda d: d.update(documentType='PASSPORT'),
        )
        for mutate in mutations:
            data = analysis()
            data['data']['primary_holder']['firstname'] = 'PRIVATE_OCR_NAME'
            mutate(data)
            self.client.converse.return_value = response(data)
            with self.assertLogs(service.logger, level='ERROR') as logs:
                entry = self.review()['attachments']['a']
            self.assertEqual(entry['error']['kind'], 'invalid_response')
            self.assertEqual(entry['rawResponse'], data)
            self.assertNotIn('analysis', entry)
            self.assertNotIn('PRIVATE_OCR_NAME', '\n'.join(logs.output))
            self.assertNotIn('PRIVATE_OCR_NAME', entry['error']['cause'])

    def test_invalid_classification_does_not_trigger_specialized_analysis(self):
        data = {'documentType': 'BAD', 'detectedDocument': 'Document'}
        self.client.converse.return_value = response(data)
        with self.assertLogs(service.logger, level='ERROR'):
            entry = self.review({'a': attachment('Autre')})['attachments']['a']
        self.assertEqual(entry['error']['stage'], 'classification_structure')
        self.assertEqual(entry['rawResponse'], data)
        self.assertEqual(self.client.converse.call_count, 2)

    def test_malformed_tool_response_retains_public_content_not_reasoning(self):
        self.client.converse.return_value = {'output': {'message': {'content': [
            {'reasoningContent': {'text': 'PRIVATE_REASONING'}}, {'text': '{"data": "partial'},
        ]}}}
        with self.assertLogs(service.logger, level='ERROR'):
            entry = self.review()['attachments']['a']
        self.assertEqual(entry['error']['kind'], 'invalid_response')
        self.assertEqual(entry['rawResponse'], [{'text': '{"data": "partial'}])
        self.assertNotIn('PRIVATE_REASONING', str(entry))

    def test_malformed_bedrock_envelopes_are_response_errors(self):
        for returned in (None, {}, {'output': None}, {'output': {'message': {'content': None}}},
                         {'output': {'message': {'content': [None]}}},
                         {'output': {'message': {'content': [{'toolUse': 'bad'}]}}}):
            with self.subTest(returned=returned):
                self.client.converse.return_value = returned
                with self.assertLogs(service.logger, level='ERROR'):
                    entry = self.review()['attachments']['a']
                self.assertEqual(entry['error']['kind'], 'invalid_response')

    def test_s3_error_does_not_stop_next_document_or_leak_previous_response(self):
        self.s3.download.side_effect = [ClientError({'Error': {'Code': 'NoSuchKey', 'Message': 'Absent'}}, 'GetObject'), b'%PDF-test']
        self.client.converse.return_value = response(analysis('PASSPORT'))
        with self.assertLogs(service.logger, level='ERROR'):
            entries = self.review({'a': attachment('CNI'), 'b': attachment('Passeport')})['attachments']
        self.assertEqual(entries['a']['error']['kind'], 'technical_error')
        self.assertNotIn('rawResponse', entries['a'])
        self.assertIn('analysis', entries['b'])

    def test_empty_refs_do_not_call_s3_or_bedrock(self):
        entry = self.review({'a': attachment('JDD', False)})['attachments']['a']
        self.assertEqual(entry['error']['kind'], 'missing_document')
        self.s3.download.assert_not_called()
        self.factory.assert_not_called()

    def test_business_invalid_document_is_not_a_technical_error(self):
        data = analysis(status='NON_COMPLIANT')
        data['data']['primary_holder']['firstname'] = 'Lisible'
        self.client.converse.return_value = response(data)
        entry = self.review()['attachments']['a']
        self.assertEqual(entry['analysis']['data']['primary_holder']['firstname'], 'Lisible')
        self.assertNotIn('error', entry)
        self.assertEqual(self.client.converse.call_count, 2)

    def test_empty_demand_has_no_fabricated_document_decision(self):
        result = service.review_documents(DemandPayload(id=1, website=2), self.s3)
        self.assertEqual(result['summary'], {'COMPLIANT': 0, 'NON_COMPLIANT': 0, 'MANUAL_REVIEW_REQUIRED': 0, 'errors': 0})
        self.client.converse.assert_not_called()

    def test_each_attachment_summary_is_transmitted_without_changing_global_review(self):
        from app.services.webhook_payload_service import build_webhook_payload

        documents = (
            ('IDENTITY_CARD', 'COMPLIANT', 'La carte d’identité est lisible et complète.'),
            ('CERFA_MANDATE', 'NON_COMPLIANT', 'Le mandat ne comporte pas de signature.'),
        )
        responses = []
        for category, status, reason in documents:
            data = analysis(category, status)
            data['summary'] = reason
            data['checks'] = [dict(code='document', status=status, reason=reason, evidence='', pages=[1])]
            responses += [response({'documentType': category, 'detectedDocument': category}), response(data)]
        self.client.converse.side_effect = responses
        result = self.review({'identity': attachment('CNI'), 'mandate': attachment('Mandat')})
        original = copy.deepcopy(result)
        payload = build_webhook_payload(result)
        for aid, (_, status, reason) in zip(('identity', 'mandate'), documents):
            self.assertIn(reason, result['attachments'][aid]['analysis']['summary'])
            self.assertEqual(payload['data']['attachments'][aid]['summary'], result['attachments'][aid]['analysis']['summary'])
            self.assertEqual(payload['data']['attachments'][aid]['status'], status)
        self.assertEqual(payload['data']['review']['summary'], result['review']['summary'])
        self.assertEqual(result, original)
        self.assertEqual(self.client.converse.call_count, 4)

    def test_missing_and_failed_documents_use_the_actual_error(self):
        from app.services.webhook_payload_service import build_webhook_payload

        result = self.review({'a': attachment('Mandat', False)})
        entry = result['attachments']['a']
        self.assertEqual(build_webhook_payload(result)['data']['attachments']['a']['summary'], entry['error']['cause'])
        self.assertNotIn('analysis', entry)
        self.s3.download.side_effect = RuntimeError('Le fichier est inaccessible.')
        with self.assertLogs(service.logger, level='ERROR'):
            result = self.review()
        entry = result['attachments']['a']
        self.assertEqual(build_webhook_payload(result)['data']['attachments']['a']['summary'], 'Le fichier est inaccessible.')
        self.assertNotIn('analysis', entry)
        self.client.converse.assert_not_called()

    def test_summary_is_required_and_retrieved_without_rewriting_for_all_statuses(self):
        for status in ('COMPLIANT', 'NON_COMPLIANT', 'MANUAL_REVIEW_REQUIRED'):
            self.client.reset_mock()
            data = analysis(status=status)
            data['summary'] = f'Commentaire documentaire reçu pour {status}.'
            self.client.converse.return_value = response(data)
            entry = self.review()['attachments']['a']
            self.assertEqual(entry['analysis']['summary'], data['summary'])
            self.assertEqual(entry['analysis'], data)
            self.assertEqual(self.client.converse.call_count, 2)
        for missing in (None, '', '   '):
            data = analysis()
            if missing is None:
                data.pop('summary')
            else:
                data['summary'] = missing
            self.client.converse.return_value = response(data)
            with self.assertLogs(service.logger, level='ERROR'):
                entry = self.review()['attachments']['a']
            self.assertEqual(entry['error']['kind'], 'invalid_response')
            self.assertNotIn('analysis', entry)
