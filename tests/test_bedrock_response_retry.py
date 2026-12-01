"""Response retries with real service logic and mocked AWS clients only."""
import json
import unittest
from copy import deepcopy
from unittest.mock import Mock, patch

from botocore.exceptions import ClientError, ReadTimeoutError
from pydantic import BaseModel, Field, ValidationError

from analysis_fixtures import analysis, attachment, response
from app.schemas.demand import DemandPayload
from app.schemas.phase3_review import CSAPhase3Review, Phase3Review
from app.services.bedrock_service import BedrockService, InvalidBedrockResponseError
from app.services.document_analysis_service import review_documents
from app.services.demand_review_service import review
from app.services.driving_test_certificate_service import evaluate_certificate
from app.services.phase3_review_service import review_phase3
from test_driving_test_certificate import certificate, classification
from test_ffve import response as ffve_analysis


class NumberResponse(BaseModel):
    number: int


class ResponseRetryTests(unittest.TestCase):
    def setUp(self):
        self.client = Mock()
        self.bedrock = BedrockService(model_id='test', client=self.client)
        self.request = dict(modelId='test', system=[{'text': 'Unchanged prompt'}],
                            messages=[{'role': 'user', 'content': [{'text': 'Unchanged input'}]}])

    def validate(self, raw):
        return NumberResponse.model_validate(self.bedrock.extract_tool_input(raw))

    def test_without_validator_returns_even_invalid_response_once(self):
        self.client.converse.return_value = {'invalid': 'unchanged'}
        self.assertIs(self.bedrock.converse(**self.request), self.client.converse.return_value)
        self.client.converse.assert_called_once_with(**self.request)

    def test_reading_or_schema_error_replays_identical_request_once(self):
        for invalid in ({'output': None}, response({'number': 'PRIVATE_BAD_VALUE'})):
            with self.subTest(invalid=invalid):
                self.client.reset_mock()
                valid = response({'number': 3})
                self.client.converse.side_effect = [invalid, valid]
                with self.assertLogs('app.services.bedrock_service', level='INFO') as logs:
                    result = self.bedrock.converse(validator=self.validate,
                        validation_stage='classification', **self.request)
                self.assertIs(result, valid)
                self.assertEqual(self.client.converse.call_count, 2)
                self.assertEqual(self.client.converse.call_args_list[0], self.client.converse.call_args_list[1])
                self.assertEqual(self.client.converse.call_args.kwargs, self.request)
                output = '\n'.join(logs.output)
                self.assertIn('étape=classification', output)
                self.assertIn('issue=retrying', output)
                self.assertIn('issue=success', output)
                cause_logs = '\n'.join(line for line in logs.output if 'Relance réponse Bedrock' in line)
                self.assertNotIn('PRIVATE_BAD_VALUE', cause_logs)

    def test_second_invalid_response_propagates_without_third_attempt(self):
        self.client.converse.side_effect = [response({'number': 'bad'}), response({})]
        with self.assertLogs('app.services.bedrock_service', level='WARNING') as logs:
            with self.assertRaises(ValidationError) as caught:
                self.bedrock.converse(validator=self.validate, **self.request)
        self.assertEqual(caught.exception.errors()[0]['type'], 'missing')
        self.assertEqual(self.client.converse.call_count, 2)
        self.assertIn('issue=invalid_response', '\n'.join(logs.output))

    def test_json_decoding_error_is_retryable(self):
        self.client.converse.side_effect = [{'text': '{'}, {'text': '{"number": 3}'}]
        self.bedrock.converse(validator=lambda raw: NumberResponse.model_validate(json.loads(raw['text'])),
                              **self.request)
        self.assertEqual(self.client.converse.call_count, 2)

    def test_summary_error_logs_received_length_and_actual_limit_with_rejected_text(self):
        class LimitedSummary(BaseModel):
            summary: str = Field(max_length=500)

        private_summary = 'PRIVATE_OCR_' + 'x' * 506
        self.assertEqual(len(private_summary), 518)
        self.client.converse.side_effect = [response({'summary': private_summary}), response({'summary': 'OK'})]
        with self.assertLogs('app.services.bedrock_service', level='INFO') as logs:
            self.bedrock.converse(
                validator=lambda raw: LimitedSummary.model_validate(self.bedrock.extract_tool_input(raw)),
                validation_stage='phase3', **self.request,
            )
        output = '\n'.join(logs.output)
        self.assertIn('summary_length=518', output)
        self.assertIn('summary_maxLength=500', output)
        self.assertIn(private_summary, output)

    def test_other_validation_error_logs_summary_length_and_sent_schema_limit(self):
        raw = response({'summary': 'PRIVATE_SUMMARY'})
        self.client.converse.side_effect = [raw, response({'number': 3})]
        config = self.bedrock._tool_config(Phase3Review)
        with self.assertLogs('app.services.bedrock_service', level='WARNING') as logs:
            self.bedrock.converse(validator=self.validate, toolConfig=config, **self.request)
        output = '\n'.join(logs.output)
        self.assertIn('summary_length=15', output)
        self.assertIn('summary_maxLength=None', output)
        self.assertIn('PRIVATE_SUMMARY', output)

    def test_rejected_responses_logged_for_both_attempts_without_reasoning_or_secrets(self):
        first = response({'number': 'first invalid value', 'token': 'SECRET_TOKEN'})
        first['output']['message']['content'].insert(0, {'reasoningContent': {'text': 'PRIVATE_REASONING'}})
        second = {'output': {'message': {'content': [{'text': 'Truncated JSON: { https://example.test/private'}]}}}
        self.client.converse.side_effect = [first, second]
        with self.assertLogs('app.services.bedrock_service', level='WARNING') as logs:
            with self.assertRaises(InvalidBedrockResponseError):
                self.bedrock.converse(validator=self.validate, validation_stage='classification', **self.request)
        output = '\n'.join(logs.output)
        self.assertIn('tentative=1/2', output)
        self.assertIn('tentative=2/2', output)
        self.assertIn('first invalid value', output)
        self.assertIn('Truncated JSON:', output)
        self.assertIn('[REDACTED]', output)
        self.assertIn('[URL REDACTED]', output)
        self.assertNotIn('SECRET_TOKEN', output)
        self.assertNotIn('PRIVATE_REASONING', output)
        self.assertNotIn('reasoningContent', output)
        self.assertEqual(self.client.converse.call_count, 2)

    def test_accepted_response_is_not_printed(self):
        self.client.converse.return_value = response({'number': 3})
        with patch('app.services.bedrock_service.logger') as logs:
            self.bedrock.converse(validator=self.validate, **self.request)
        logs.warning.assert_not_called()

    def test_summary_log_uses_schema_limit_when_another_field_fails(self):
        raw = response({'summary': 'OK'})
        self.client.converse.side_effect = [raw, response({'number': 3})]
        config = self.bedrock._tool_config(NumberResponse)
        config['tools'][0]['toolSpec']['inputSchema']['json']['properties']['summary'] = {'maxLength': 1000}
        with self.assertLogs('app.services.bedrock_service', level='WARNING') as logs:
            self.bedrock.converse(validator=self.validate, toolConfig=config, **self.request)
        self.assertIn('summary_length=2, summary_maxLength=1000', '\n'.join(logs.output))

    def test_unexpected_validator_error_is_not_retried(self):
        for error in (TypeError('bug'), ValueError('business guard'), RuntimeError('bug')):
            with self.subTest(error=error):
                self.client.reset_mock()
                with self.assertRaises(type(error)):
                    self.bedrock.converse(validator=Mock(side_effect=error), **self.request)
                self.client.converse.assert_called_once()

    @patch.dict('os.environ', {'BEDROCK_CONVERSE_MAX_ATTEMPTS': '3', 'BEDROCK_RETRY_BASE_DELAY': '0'})
    @patch('app.services.bedrock_service.time.sleep')
    def test_network_budget_is_independent_for_each_generation(self, sleep):
        timeout = ReadTimeoutError(endpoint_url='https://example.test')
        self.client.converse.side_effect = [timeout, timeout, response({}),
                                            timeout, timeout, response({'number': 3})]
        self.bedrock.converse(validator=self.validate, **self.request)
        self.assertEqual(self.client.converse.call_count, 6)
        self.assertEqual(sleep.call_count, 4)
        self.assertTrue(all(call.kwargs == self.request for call in self.client.converse.call_args_list))

    @patch.dict('os.environ', {'BEDROCK_CONVERSE_MAX_ATTEMPTS': '3', 'BEDROCK_RETRY_BASE_DELAY': '0'})
    @patch('app.services.bedrock_service.time.sleep')
    def test_exhausted_network_budget_does_not_start_another_generation(self, sleep):
        timeout = ReadTimeoutError(endpoint_url='https://example.test')
        self.client.converse.side_effect = [timeout] * 3
        with self.assertRaises(ReadTimeoutError):
            self.bedrock.converse(validator=self.validate, **self.request)
        self.assertEqual(self.client.converse.call_count, 3)

    @patch.dict('os.environ', {'BEDROCK_CONVERSE_MAX_ATTEMPTS': '3', 'BEDROCK_RETRY_BASE_DELAY': '0'})
    @patch('app.services.bedrock_service.time.sleep')
    def test_network_failure_during_response_retry_propagates_and_is_logged(self, sleep):
        timeout = ReadTimeoutError(endpoint_url='https://example.test')
        self.client.converse.side_effect = [response({}), timeout, timeout, timeout]
        with self.assertLogs('app.services.bedrock_service', level='WARNING') as logs:
            with self.assertRaises(ReadTimeoutError):
                self.bedrock.converse(validator=self.validate, **self.request)
        self.assertEqual(self.client.converse.call_count, 4)
        self.assertIn('issue=request_failed', '\n'.join(logs.output))


class WorkerResponseRetryTests(unittest.TestCase):
    def setUp(self):
        self.client = Mock()
        self.bedrock = BedrockService(model_id='test', client=self.client)
        self.s3 = Mock(download=Mock(return_value=b'%PDF-test'))
        self.demand = DemandPayload(id=1, website=2, type=10,
                                   attachments={'a': attachment('CERFA immatriculation')})

    def documents(self, answers):
        self.client.converse.side_effect = answers
        with patch('app.services.document_analysis_service.BedrockService', return_value=self.bedrock):
            return review_documents(self.demand, self.s3)

    def test_classification_retry_does_not_redownload_or_repeat_analysis(self):
        result = self.documents([response({'documentType': 'BAD'}),
            response({'documentType': 'CERFA_REGISTRATION', 'detectedDocument': 'Cerfa'}), response(analysis())])
        self.assertIn('analysis', result['attachments']['a'])
        self.s3.download.assert_called_once()
        self.assertEqual(self.client.converse.call_count, 3)
        self.assertEqual(*self.client.converse.call_args_list[:2])

    def test_analysis_retry_preserves_classification_and_other_pieces(self):
        self.demand.attachments['b'] = self.demand.attachments['a'].model_copy(deep=True)
        classify = response({'documentType': 'CERFA_REGISTRATION', 'detectedDocument': 'Cerfa'})
        invalid = analysis(); invalid['summary'] = 'x' * 1001
        result = self.documents([classify, response(analysis()), classify,
                                 response(invalid), response(analysis(status='NON_COMPLIANT'))])
        self.assertEqual(self.client.converse.call_count, 5)
        self.assertEqual(self.s3.download.call_count, 2)
        self.assertEqual(result['attachments']['b']['analysis']['status'], 'NON_COMPLIANT')
        self.assertEqual(*self.client.converse.call_args_list[-2:])

    def test_valid_unknown_and_noncompliant_results_are_not_retried(self):
        for category in ('UNKNOWN', 'OTHER'):
            with self.subTest(category=category):
                self.client.reset_mock()
                result = self.documents([response({'documentType': category, 'detectedDocument': 'Inconnu'})])
                self.assertEqual(result['attachments']['a']['error']['kind'], 'unsupported_document')
                self.client.converse.assert_called_once()
        self.client.reset_mock()
        result = self.documents([response({'documentType': 'CERFA_REGISTRATION', 'detectedDocument': 'Cerfa'}),
                                 response(analysis(status='NON_COMPLIANT'))])
        self.assertEqual(result['attachments']['a']['analysis']['status'], 'NON_COMPLIANT')
        self.assertEqual(self.client.converse.call_count, 2)

    def test_second_invalid_analysis_reaches_existing_handler(self):
        bad = analysis(); bad.pop('checks')
        result = self.documents([response({'documentType': 'CERFA_REGISTRATION', 'detectedDocument': 'Cerfa'}),
                                 response(bad), response(bad)])
        entry = result['attachments']['a']
        self.assertEqual(entry['error']['kind'], 'invalid_response')
        self.assertEqual(entry['rawResponse'], bad)
        self.assertNotIn('analysis', entry)
        self.assertEqual(self.client.converse.call_count, 3)

    def test_existing_data_normalization_does_not_need_a_retry(self):
        raw = analysis(); raw['data'] = json.dumps(raw['data'])
        result = self.documents([response({'documentType': 'CERFA_REGISTRATION', 'detectedDocument': 'Cerfa'}),
                                 response(raw)])
        self.assertIsInstance(result['attachments']['a']['analysis']['data'], dict)
        self.assertIsInstance(raw['data'], str)
        self.assertEqual(self.client.converse.call_count, 2)

    def test_cepc_retries_extraction_but_calculates_compliance_once(self):
        raw = certificate(); bad = deepcopy(raw); bad['data'] = json.dumps(bad['data'])
        with patch('app.processors.driving_test_certificate.evaluate_certificate', wraps=evaluate_certificate) as evaluate:
            self.documents([response(classification()), response(bad), response(raw)])
        evaluate.assert_called_once()
        self.assertEqual(self.client.converse.call_count, 3)
        self.assertEqual(*self.client.converse.call_args_list[-2:])

    def test_cepc_local_calculation_error_is_not_retried(self):
        with patch('app.processors.driving_test_certificate.evaluate_certificate', side_effect=RuntimeError('bug')):
            result = self.documents([response(classification()), response(certificate())])
        self.assertEqual(result['attachments']['a']['error']['kind'], 'technical_error')
        self.assertEqual(self.client.converse.call_count, 2)

    def test_ffve_missing_page_retries_only_ffve_analysis(self):
        # One PDF source, one logical page; first result omits its transcription.
        bad = ffve_analysis(); bad['data']['fullTextByPage'] = []
        import io
        from PIL import Image
        pdf = io.BytesIO(); Image.new('RGB', (100, 80)).save(pdf, format='PDF')
        self.s3.download.return_value = pdf.getvalue()
        result = self.documents([response({'documentType': 'FFVE_CERTIFICATE', 'detectedDocument': 'FFVE'}),
                                 response(bad), response(ffve_analysis())])
        self.assertIn('analysis', result['attachments']['a'])
        self.s3.download.assert_called_once()
        self.assertEqual(self.client.converse.call_count, 3)
        self.assertEqual(*self.client.converse.call_args_list[-2:])

    def phase3(self, documents):
        return review_phase3(self.demand, documents, prompt_name='administrative_situation_conformity',
                             bedrock_factory=lambda **kwargs: self.bedrock)

    def test_phase3_retries_518_over_500_without_reanalyzing_documents(self):
        # Exercise this constraint without changing the production schema.
        class LimitedReview(CSAPhase3Review):
            summary: str = Field(min_length=1, max_length=500)

        valid = dict(demandId=1, status='NON_COMPLIANT', score=0.98,
                     attachmentReviews=[dict(id='a', status='MANUAL_REVIEW_REQUIRED', summary='Pièce absente.')], checks=[],
                     prerequisiteBlockers=[], manualReviewReasons=[], summary='Pièce absente.')
        invalid = dict(valid, summary='x' * 518)
        self.client.converse.side_effect = [
            response({'documentType': 'CERFA_REGISTRATION', 'detectedDocument': 'Cerfa'}),
            response(analysis()), response(invalid), response(valid),
        ]
        with patch('app.services.phase3_review_service.CSAPhase3Review', LimitedReview), \
                patch('app.services.document_analysis_service.BedrockService', return_value=self.bedrock), \
                patch('app.services.phase3_review_service.BedrockService', return_value=self.bedrock), \
                patch('app.services.demand_review_service.review_documents', wraps=review_documents) as individual:
            result = review(self.demand, self.s3)['review']
        self.assertEqual(result['summary'], valid['summary'])
        self.assertEqual(result['status'], 'NON_COMPLIANT')
        self.assertIsNone(result['error'])
        individual.assert_called_once()
        self.s3.download.assert_called_once()
        self.assertEqual(self.client.converse.call_count, 4)
        self.assertEqual(*self.client.converse.call_args_list[-2:])

    def test_phase3_invalid_score_retries_same_request(self):
        valid = dict(demandId=1, status='NON_COMPLIANT',
                     score=0.98, checks=[],
                     prerequisiteBlockers=[], manualReviewReasons=[], summary='Conforme.')
        invalid = deepcopy(valid)
        invalid['score'] = 99
        self.client.converse.side_effect = [response(invalid), response(valid)]
        result = self.phase3({})
        self.assertIsNone(result['error'])
        self.assertEqual(result['score'], valid['score'])
        self.assertEqual(self.client.converse.call_count, 2)
        self.assertEqual(*self.client.converse.call_args_list[-2:])

    def test_phase3_second_invalid_response_uses_manual_review_fallback(self):
        self.client.converse.return_value = response({'summary': 'Incomplete'})
        result = self.phase3({})
        self.assertEqual(result['status'], 'MANUAL_REVIEW_REQUIRED')
        self.assertEqual(result['error']['cause'], 'INVALID_STRUCTURED_RESPONSE')
        self.assertEqual(self.client.converse.call_count, 2)

    def test_phase3_request_failure_after_invalid_response_remains_a_request_error(self):
        self.client.converse.side_effect = [response({}), ClientError(
            {'Error': {'Code': 'AccessDeniedException', 'Message': 'Denied'}}, 'Converse')]
        result = self.phase3({})
        self.assertEqual(result['error']['cause'], 'BEDROCK_REQUEST_FAILED')
        self.assertEqual(result['error']['stage'], 'bedrock_call')
        self.assertEqual(self.client.converse.call_count, 2)

    def test_phase3_business_guard_is_not_retried(self):
        self.client.converse.return_value = response(dict(demandId=1, status='COMPLIANT', score=0.98, checks=[],
            prerequisiteBlockers=[], manualReviewReasons=[], summary='Conforme.'))
        result = self.phase3({'a': {'error': {'kind': 'technical_error'}}})
        self.assertEqual(result['status'], 'MANUAL_REVIEW_REQUIRED')
        self.client.converse.assert_called_once()

    def test_phase3_normalization_and_noncompliant_result_do_not_retry(self):
        self.client.converse.return_value = response(dict(demandId=1, status='NON_COMPLIANT', score=0.98,
            automaticValidationAllowed=False, checks=[{'status': 'NOT_APPLICABLE'}],
            prerequisiteBlockers=[], manualReviewReasons=[], summary='Pièce absente.'))
        result = self.phase3({})
        self.assertIsNone(result['error'])
        self.assertEqual(result['checks'], [])
        self.client.converse.assert_called_once()

    def test_phase3_malformed_checks_are_validation_errors_and_retry_once(self):
        valid = dict(demandId=1, status='NON_COMPLIANT', score=0.98, checks=[],
                     prerequisiteBlockers=[], manualReviewReasons=[], summary='Pièce absente.')
        for checks in (None, [None], 1):
            with self.subTest(checks=checks):
                self.client.reset_mock()
                self.client.converse.side_effect = [response(dict(valid, checks=checks)), response(valid)]
                self.assertIsNone(self.phase3({})['error'])
                self.assertEqual(self.client.converse.call_count, 2)
