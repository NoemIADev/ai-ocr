import unittest
from unittest.mock import Mock, patch

from app.services.bedrock_service import BedrockService


class WorkerDiagnosticsTests(unittest.TestCase):
    def test_bedrock_client_uses_selected_profile_without_sts_probe(self):
        with patch('app.services.bedrock_service.boto3.Session') as sessions, \
             patch.dict('os.environ', {'BEDROCK_MODEL_ID': 'test-model', 'BEDROCK_READ_TIMEOUT': '42'}):
            service = BedrockService(profile='bedrock-profile')
        sessions.assert_called_once_with(profile_name='bedrock-profile')
        calls = sessions.return_value.client.call_args_list
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0].args, ('bedrock-runtime',))
        self.assertEqual(calls[0].kwargs['config'].read_timeout, 42)
        self.assertEqual(service.model_id, 'test-model')
