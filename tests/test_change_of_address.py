"""Les démarches n'influencent plus les contrôles individuels en Python."""
import unittest
from unittest.mock import Mock, patch

from analysis_fixtures import analysis, attachment, response
from app.schemas.demand import DemandPayload
from app.services.document_analysis_service import category_for_label
from app.services.demand_review_service import review
from app.services.bedrock_service import BedrockService


class ChangeOfAddressTests(unittest.TestCase):
    def test_registration_labels_route_to_one_cerfa_prompt(self):
        for label in ('cerfa demande immatriculation', 'cerfa_changement_adresse', '13750 changement adresse'):
            self.assertEqual(category_for_label(label), 'CERFA_REGISTRATION')

    def test_document_status_is_preserved_without_global_review(self):
        for status in ('COMPLIANT', 'NON_COMPLIANT', 'MANUAL_REVIEW_REQUIRED'):
            with self.subTest(status=status):
                client = Mock()
                data = analysis(status=status)
                client.converse.side_effect = [response({'documentType': 'CERFA_REGISTRATION',
                    'detectedDocument': 'Cerfa 13750'}), response(data)]
                bedrock = BedrockService(model_id='test', client=client)
                demand = DemandPayload(id=1, website=2, type=999, typeLabel="Démarche inconnue", attachments={'a': attachment('CERFA immatriculation')})
                with patch('app.services.document_analysis_service.BedrockService', return_value=bedrock):
                    result = review(demand, Mock(download=Mock(return_value=b'%PDF-test')), profile='test')
                self.assertNotIn('verdict', result)
                self.assertEqual(result['attachments']['a']['analysis'], data)
                self.assertEqual(result['review']['reason'], 'PHASE_3_NOT_RUN')
