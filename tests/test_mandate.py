import unittest
from unittest.mock import AsyncMock, Mock, patch

from analysis_fixtures import analysis, attachment, response
from app import worker_test, worker
from app.schemas.demand import DemandPayload
from app.services.bedrock_service import BedrockService
from app.services.document_analysis_service import category_for_label


class MandateTests(unittest.IsolatedAsyncioTestCase):
    def test_labels(self):
        for label in ('cerfa mandat', 'cerfa manda', 'CERFA_MANDATE', '13757'):
            self.assertEqual(category_for_label(label), 'CERFA_MANDATE')

    async def test_both_workers_use_same_analysis_and_bedrock_profile(self):
        data = analysis('CERFA_MANDATE', 'NON_COMPLIANT')
        data['data']['mandant']['firstname'] = 'Lisible'
        payload = DemandPayload(id=1, website=2, attachments={'a': attachment('CERFA mandat')}).model_dump()
        job = Mock(id=1, demand_id=1, website_id=2, payload={'demand': payload}, webhook_url=None)
        for module, function in ((worker_test, worker_test._process_job_test), (worker, worker._process_job)):
            client = Mock()
            client.converse.side_effect = [response({'documentType': 'CERFA_MANDATE',
                'detectedDocument': 'Mandat'}), response(data)]
            bedrock = BedrockService(model_id='test', client=client)
            with patch.object(module, 'WebsiteRepository') as repo, \
                 patch.object(module, 'S3Service') as s3, \
                 patch('app.services.document_analysis_service.BedrockService', return_value=bedrock) as factory, \
                 patch('sys.stdout'):
                repo.return_value.find_by_id = AsyncMock(return_value=Mock(s3_profile='s3', bedrock_profile='bedrock', s3_bucket='bucket'))
                s3.return_value.download.return_value = b'%PDF-test'
                result = await function(Mock(), job)
            factory.assert_called_once_with(profile='bedrock')
            if module is worker_test:
                self.assertEqual(result['attachments']['a']['analysis'], data)
            self.assertEqual(client.converse.call_count, 2)
