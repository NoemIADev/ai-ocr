import io
import unittest
from unittest.mock import Mock, patch

from PIL import Image

from analysis_fixtures import analysis, attachment, response
from app.schemas.demand import DemandPayload
from app.services import document_analysis_service as service
from app.services.bedrock_service import BedrockService


class FilePreparationTests(unittest.TestCase):
    def test_classification_reuses_both_prepared_image_versions_once(self):
        buffer = io.BytesIO()
        Image.new('RGB', (32, 24), 'white').save(buffer, format='PNG')
        s3 = Mock(download=Mock(return_value=buffer.getvalue()))
        preprocessor = Mock()
        preprocessor.preprocess_with_report.return_value = Mock(
            original=Image.new('RGB', (32, 24), 'white'), processed=Image.new('RGB', (32, 24), 'gray'),
            quality=Mock(readable=True, warnings=()),
        )
        client = Mock()
        client.converse.side_effect = [response({'documentType': 'VEHICLE_REGISTRATION', 'detectedDocument': 'Carte grise'}),
                                       response(analysis('VEHICLE_REGISTRATION', 'NON_COMPLIANT'))]
        bedrock = BedrockService(model_id='test', client=client, image_preprocessor=preprocessor)
        bedrock.image_to_jpeg_bytes = Mock(return_value=b'encoded')
        item = attachment('Autre')
        item['refs'][0]['extention'] = 'png'
        demand = DemandPayload(id=1, website=2, attachments={'a': item})
        with patch.object(service, 'BedrockService', return_value=bedrock):
            result = service.review_documents(demand, s3)['attachments']['a']
        s3.download.assert_called_once()
        preprocessor.preprocess_with_report.assert_called_once()
        self.assertEqual(client.converse.call_count, 2)
        first, second = client.converse.call_args_list
        first_blocks = first.kwargs['messages'][0]['content']
        second_blocks = second.kwargs['messages'][0]['content']
        self.assertEqual(sum('image' in block for block in first_blocks), 2)
        self.assertEqual(first_blocks[:4], second_blocks[:4])
        self.assertEqual(result['analysis']['status'], 'NON_COMPLIANT')

    def test_all_pdf_files_are_sent_intact_without_image_processing(self):
        files = [b'%PDF-first', b'%PDF-second']
        s3 = Mock(download=Mock(side_effect=files))
        preprocessor = Mock()
        client = Mock()
        client.converse.side_effect = [response({'documentType': 'PROOF_OF_ADDRESS',
            'detectedDocument': 'Justificatif de domicile'}), response(analysis('PROOF_OF_ADDRESS'))]
        bedrock = BedrockService(model_id='test', client=client, image_preprocessor=preprocessor)
        demand = DemandPayload(id=1, website=2, attachments={'a': {
            'filename': 'JDD', 'refs': [{'ref': str(i), 'extention': 'pdf'} for i in range(2)],
        }})
        with patch.object(service, 'BedrockService', return_value=bedrock):
            result = service.review_documents(demand, s3)['attachments']['a']
        blocks = client.converse.call_args.kwargs['messages'][0]['content']
        self.assertEqual([b['document']['source']['bytes'] for b in blocks if 'document' in b], files)
        preprocessor.preprocess_with_report.assert_not_called()
        self.assertEqual(client.converse.call_count, 2)
        self.assertTrue(all(q['preprocessingSkipped'] for q in result['imageQuality']))

    def test_business_uncertainty_does_not_trigger_a_second_analysis(self):
        client = Mock()
        data = analysis('PASSPORT', 'MANUAL_REVIEW_REQUIRED')
        data['warnings'] = ['IMAGE_TOO_BLURRY']
        client.converse.side_effect = [response({'documentType': 'PASSPORT',
            'detectedDocument': 'Passeport'}), response(data)]
        bedrock = BedrockService(model_id='test', client=client)
        with patch.object(service, 'BedrockService', return_value=bedrock):
            result = service.review_documents(DemandPayload(id=1, website=2, attachments={'a': attachment('Passeport')}),
                                              Mock(download=Mock(return_value=b'%PDF-test')))
        self.assertEqual(result['attachments']['a']['analysis'], data)
        self.assertEqual(client.converse.call_count, 2)
