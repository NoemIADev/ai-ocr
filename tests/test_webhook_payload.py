import io
import json
import unittest
from copy import deepcopy
from contextlib import redirect_stdout
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from app import worker, worker_test
from app.services.webhook_payload_service import build_webhook_payload


ERROR_SUMMARIES = {
    'missing_document': 'Le document n’a pas été fourni.',
    'unsupported_document': 'Le document n’a pas pu être identifié ou pris en charge. Une vérification manuelle est nécessaire.',
    'invalid_response': 'Le document n’a pas pu être analysé de manière fiable. Une vérification manuelle est nécessaire.',
    'technical_error': 'Le document n’a pas pu être analysé. Une vérification manuelle est nécessaire.',
}


def review_result(status="COMPLIANT"):
    return {
        "demandId": 481,
        "attachments": {
            "12": {
                "id": "12", "filename": "Carte grise",
                "classification": {"documentType": "VEHICLE_REGISTRATION"},
                "analysis": {"status": "COMPLIANT", "summary": "La carte grise est lisible.", "checks": [
                    {"code": "READABLE", "status": "COMPLIANT", "reason": "Lisible"}
                ], "data": {"vin": "123"}},
            }
        },
        "summary": {"COMPLIANT": 1, "NON_COMPLIANT": 0, "errors": 0, "MANUAL_REVIEW_REQUIRED": 0},
        "review": {
            "status": status, "checks": [{"checkId": "VIN", "status": status,
                "point": "VIN", "documents": ["Carte grise"], "explanation": "Vérifié"}],
            "summary": "Dossier vérifié", "manualReviewReasons": [],
            "prerequisiteBlockers": [],
        },
    }


class WebhookPayloadTests(unittest.TestCase):
    def test_three_statuses_and_projection(self):
        for status in ('COMPLIANT', 'NON_COMPLIANT', 'MANUAL_REVIEW_REQUIRED'):
            result = review_result(status)
            payload = build_webhook_payload(result)
            self.assertEqual(payload['data']['review']['status'], status)
            self.assertEqual(payload['data']['review']['summary'], 'Dossier vérifié')
            self.assertEqual(set(payload['data']), {'demandId', 'attachments', 'review'})
            self.assertEqual(set(payload['data']['attachments']['12']), {'id', 'documentType', 'status', 'summary'})
            self.assertIn('data', result['attachments']['12']['analysis'])
            self.assertEqual(payload['data']['attachments']['12']['summary'],
                             result['attachments']['12']['analysis']['summary'])
            self.assertEqual(payload['data']['review']['issues'],
                             [] if status == 'COMPLIANT' else [{'code': 'VIN'}])

    def test_attachment_statuses_are_independent_of_global_status(self):
        for global_status in ('COMPLIANT', 'NON_COMPLIANT', 'MANUAL_REVIEW_REQUIRED'):
            result = review_result(global_status)
            for index, status in enumerate(('COMPLIANT', 'NON_COMPLIANT', 'MANUAL_REVIEW_REQUIRED')):
                result['attachments'][str(index)] = {'analysis': {'status': status,
                    'summary': f'Constat propre à la pièce {index} : {status}'}}
            payload = build_webhook_payload(result)
            self.assertEqual(payload['data']['review']['status'], global_status)
            for index, status in enumerate(('COMPLIANT', 'NON_COMPLIANT', 'MANUAL_REVIEW_REQUIRED')):
                self.assertEqual(payload['data']['attachments'][str(index)]['status'], status)
                self.assertEqual(payload['data']['attachments'][str(index)]['summary'],
                                 f'Constat propre à la pièce {index} : {status}')

    def test_missing_document_is_non_compliant_and_technical_failure_requires_review(self):
        result = review_result('MANUAL_REVIEW_REQUIRED')
        result['attachments'] = {
            'missing': {'error': {'kind': 'missing_document', 'cause': 'Aucune référence de fichier fournie.'}},
            'failed': {'error': {'kind': 'technical_error', 'cause': 'Timeout'}},
        }
        payload = build_webhook_payload(result)
        for attachment in payload['data']['attachments'].values():
            self.assertEqual(attachment['status'],
                             'NON_COMPLIANT' if attachment['id'] == 'missing' else 'MANUAL_REVIEW_REQUIRED')
            self.assertIn('error', attachment)
            self.assertEqual(attachment['error'], result['attachments'][attachment['id']]['error'])
            self.assertEqual(attachment['summary'],
                             ERROR_SUMMARIES[result['attachments'][attachment['id']]['error']['kind']])
        self.assertEqual((payload['status'], payload['code']), ('success', 200))

    def test_error_statuses_without_analysis_status(self):
        for analysis in (None, {}, {'status': None}):
            for kind in ('missing_document', 'unsupported_document', 'invalid_response', 'technical_error'):
                with self.subTest(analysis=analysis, kind=kind):
                    result = review_result('MANUAL_REVIEW_REQUIRED')
                    result['attachments'] = {'failed': {
                        'analysis': analysis, 'error': {'kind': kind, 'cause': 'Erreur de pièce'},
                    }}
                    original = deepcopy(result)
                    payload = build_webhook_payload(result)
                    attachment = payload['data']['attachments']['failed']
                    self.assertEqual(attachment['status'],
                                     'NON_COMPLIANT' if kind == 'missing_document' else 'MANUAL_REVIEW_REQUIRED')
                    self.assertEqual(attachment['error'], result['attachments']['failed']['error'])
                    self.assertEqual(attachment['summary'], ERROR_SUMMARIES[kind])
                    self.assertEqual((payload['status'], payload['code']), ('success', 200))
                    self.assertEqual(result, original)

    def test_error_does_not_replace_existing_analysis_status_or_summary(self):
        for status in ('COMPLIANT', 'NON_COMPLIANT', 'MANUAL_REVIEW_REQUIRED'):
            for kind in ('unsupported_document', 'invalid_response', 'technical_error'):
                with self.subTest(status=status, kind=kind):
                    result = review_result()
                    result['attachments']['12']['analysis']['status'] = status
                    result['attachments']['12']['error'] = {'kind': kind, 'cause': 'Erreur de pièce'}
                    original = deepcopy(result)
                    attachment = build_webhook_payload(result)['data']['attachments']['12']
                    self.assertEqual(attachment['status'], status)
                    self.assertEqual(attachment['summary'], 'La carte grise est lisible.')
                    self.assertEqual(attachment['error'], result['attachments']['12']['error'])
                    self.assertEqual(result, original)

    def test_completed_review_succeeds_despite_individual_errors(self):
        for status in ('COMPLIANT', 'NON_COMPLIANT', 'MANUAL_REVIEW_REQUIRED'):
            for kind in ('missing_document', 'unsupported_document', 'invalid_response', 'technical_error'):
                with self.subTest(status=status, kind=kind):
                    result = review_result(status)
                    result['demandId'] = 1465601
                    result['attachments'] = {'28': {
                        'routing': {'detectedType': 'VEHICLE_INSURANCE', 'misplaced': True},
                        'error': {'kind': kind, 'cause': ': value_error', 'stage': 'response_structure'},
                    }}
                    result['review'].update(bedrockExecuted=True, error=None, summary='Carte grise : absent')
                    original = deepcopy(result)
                    payload = build_webhook_payload(result)
                    self.assertEqual((payload['status'], payload['code']), ('success', 200))
                    self.assertEqual(payload['data']['demandId'], 1465601)
                    self.assertEqual(payload['data']['review']['status'], status)
                    self.assertEqual(payload['data']['review']['summary'], 'Carte grise : absent')
                    self.assertEqual(payload['data']['attachments']['28'], {
                        'id': '28', 'documentType': 'VEHICLE_INSURANCE',
                        'status': 'NON_COMPLIANT' if kind == 'missing_document' else 'MANUAL_REVIEW_REQUIRED',
                        'summary': ERROR_SUMMARIES[kind], 'error': {'kind': kind, 'cause': ': value_error'},
                    })
                    self.assertEqual(result, original)

    def test_unavailable_or_unusable_global_review_remains_displayable(self):
        for diagnostic in (
            {'error': {'cause': 'TIMEOUT', 'stage': 'bedrock_call'}},
            {'error': {'cause': 'INVALID_STRUCTURED_RESPONSE', 'stage': 'response_validation'}},
            {'reason': 'PHASE_3_NOT_RUN'},
            {'reason': 'CEPC_PHASE_3_NOT_CONFIGURED'},
            {'bedrockExecuted': False},
            {'status': 'NOT_APPLICABLE'},
            {'status': None},
            {'summary': None},
            {'summary': '  '},
        ):
            with self.subTest(diagnostic=diagnostic):
                result = review_result('MANUAL_REVIEW_REQUIRED')
                result['review'].update(diagnostic)
                payload = build_webhook_payload(result)
                self.assertEqual((payload['status'], payload['code']), ('success', 200))
                self.assertEqual(payload['data']['review']['status'], result['review']['status'])
                self.assertEqual(payload['data']['review']['summary'], result['review']['summary'])

    def test_unavailable_mandate_and_failed_phase3_only_change_envelope(self):
        result = review_result('MANUAL_REVIEW_REQUIRED')
        result['demandId'] = 1889
        result['attachments']['16'] = {
            'analysis': None,
            'error': {'kind': 'technical_error', 'cause': 'Objet S3 introuvable', 'stage': 'download'},
        }
        result['review'].update(
            checks=[], score=None, bedrockExecuted=True,
            error={'cause': 'INVALID_STRUCTURED_RESPONSE', 'stage': 'response_validation'},
            summary='Aucune conclusion disponible ; validation automatique impossible.')
        original = deepcopy(result)
        payload = build_webhook_payload(result)
        self.assertEqual(payload, {
            'status': 'success', 'code': 200,
            'data': {'demandId': 1889, 'attachments': {
                '12': {'id': '12', 'documentType': 'VEHICLE_REGISTRATION',
                       'status': 'COMPLIANT', 'summary': 'La carte grise est lisible.'},
                '16': {'id': '16', 'documentType': None, 'status': 'MANUAL_REVIEW_REQUIRED',
                       'summary': ERROR_SUMMARIES['technical_error'],
                       'error': {'kind': 'technical_error', 'cause': 'Objet S3 introuvable'}},
            }, 'review': {'status': 'MANUAL_REVIEW_REQUIRED', 'issues': [],
                          'summary': result['review']['summary']}}})
        self.assertEqual(result, original)

    def test_s3_mandate_failure_has_french_summary_and_keeps_original_cause(self):
        for stage in ('s3_download', 'response_structure', 'bedrock_call', 'prompt_loading'):
            for cause in ('The specified key does not exist.', 'AccessDenied', 'ValueError: invalid input'):
                with self.subTest(stage=stage, cause=cause):
                    result = review_result('MANUAL_REVIEW_REQUIRED')
                    result['attachments'] = {'16': {
                        'filename': 'Mandat', 'expectedType': 'CERFA_MANDATE',
                        'error': {'kind': 'technical_error', 'stage': stage, 'cause': cause}}}
                    original = deepcopy(result)
                    payload = build_webhook_payload(result)
                    attachment = payload['data']['attachments']['16']
                    expected = ('Le mandat n’a pas pu être récupéré.' if stage == 's3_download'
                                else 'Le mandat n’a pas pu être analysé.')
                    self.assertEqual(attachment['summary'], expected + ' Une vérification manuelle est nécessaire.')
                    self.assertEqual(attachment['error']['cause'], cause)
                    self.assertEqual((payload['status'], payload['code']), ('success', 200))
                    self.assertEqual(result, original)

    def test_missing_document_issue_retains_reference(self):
        result = review_result('NON_COMPLIANT')
        result['review']['checks'][0]['documents'] = ['Carte grise (pièce 12)']
        result['attachments']['missing'] = {'error': {'kind': 'missing_document', 'cause': 'Pièce absente'}}
        result['review']['prerequisiteBlockers'] = [{'attachmentId': 'missing', 'code': 'MISSING'}]
        payload = build_webhook_payload(result)
        self.assertEqual((payload['status'], payload['code']), ('success', 200))
        issues = payload['data']['review']['issues']
        self.assertEqual(issues, [{'code': 'VIN', 'attachmentIds': ['12']},
                                 {'code': 'MISSING', 'attachmentIds': ['missing']}])

    def test_issues_keep_only_codes_and_attachment_ids_without_changing_internal_review(self):
        result = review_result('MANUAL_REVIEW_REQUIRED')
        result['review']['issues'] = [
            {'code': 'IDENTITY', 'attachmentIds': ['12'],
             'message': 'Identité à vérifier', 'documents': ['Carte grise']},
            {'message': 'Vérification manuelle nécessaire'},
        ]
        result['review']['manualReviewReasons'] = ['Vérification manuelle nécessaire']
        result['review']['error'] = {'message': 'Erreur interne de vérification'}
        result['attachments']['12']['error'] = {
            'kind': 'technical_error', 'cause': 'Timeout', 'message': 'Détail interne'}
        original = deepcopy(result)
        payload = build_webhook_payload(result)
        self.assertNotIn('"message":', json.dumps(payload))
        self.assertEqual(payload['data']['review'], {
            'status': 'MANUAL_REVIEW_REQUIRED',
            'issues': [{'code': 'IDENTITY', 'attachmentIds': ['12']}, {'code': 'VIN'}],
            'summary': 'Dossier vérifié',
        })
        self.assertEqual(result, original)


class WebhookWorkerTests(unittest.IsolatedAsyncioTestCase):
    async def test_worker_sends_test_worker_payload_and_preserves_database_writes(self):
        result = review_result('MANUAL_REVIEW_REQUIRED')
        result['review'].update(score=None, error={'cause': 'INVALID_STRUCTURED_RESPONSE'})
        result['attachments']['16'] = {'error': {
            'kind': 'technical_error', 'cause': 'Objet S3 introuvable'}}
        job = SimpleNamespace(id=1, demand_id=481, website_id=1,
            payload={"demand": {"id": 481, "website": 1}}, webhook_url="https://example.test")
        session = AsyncMock()
        with patch.object(worker, "WebsiteRepository") as websites, \
             patch.object(worker, "S3Service"), patch.object(worker, "review", return_value=result), \
             patch.object(worker, "build_webhook_payload", wraps=build_webhook_payload) as build, \
             patch.object(worker.requests, "post") as post, patch("builtins.print") as output, \
             patch.object(worker, "WorkerJobRepository") as repositories:
            repositories.return_value.mark_done = AsyncMock()
            repositories.return_value.mark_failed = AsyncMock()
            websites.return_value.find_by_id = AsyncMock(return_value=SimpleNamespace(
                s3_profile="test", s3_bucket="test", bedrock_profile="test"))
            await worker._process_job(session, job)
        build.assert_called_once_with(result)
        output.assert_not_called()
        post.assert_called_once_with(job.webhook_url, json=build_webhook_payload(result),
                                     timeout=worker.WEBHOOK_TIMEOUT_SECONDS)
        sent = post.call_args.kwargs['json']
        self.assertEqual((sent['status'], sent['code']), ('success', 200))
        self.assertEqual(sent['data']['review']['status'], 'MANUAL_REVIEW_REQUIRED')
        self.assertNotIn('score', sent['data']['review'])
        self.assertNotIn('scoring', sent['data']['review'])
        post.return_value.raise_for_status.assert_called_once_with()
        session.commit.assert_awaited_once()
        repositories.return_value.mark_done.assert_awaited_once_with(job, result)
        repositories.return_value.mark_failed.assert_not_awaited()

    async def test_test_worker_appends_complete_indented_json_after_existing_output(self):
        result = review_result()
        job = SimpleNamespace(payload={"demand": {"id": 481, "website": 1}})
        output = io.StringIO()
        with patch.object(worker_test, "AsyncSessionLocal"), \
             patch.object(worker_test, "_get_pending_job_by_id", AsyncMock(return_value=job)), \
             patch.object(worker_test, "_process_job_test", AsyncMock(return_value=result)), \
             redirect_stdout(output):
            await worker_test.run_worker_test()
        preceding, payload = output.getvalue().split("JSON WEBHOOK COMPLET\n")
        self.assertIn("PHASE 3 — Résultats", preceding)
        self.assertIn("Dossier vérifié", preceding)
        self.assertIn("FIN DU TRAITEMENT", preceding)
        self.assertTrue(payload.startswith('{\n  "status":'))
        self.assertEqual(json.loads(payload), build_webhook_payload(result))
