"""CA integration with the current common phase 3 contract; no network."""
import unittest
from unittest.mock import Mock, patch

from app.schemas.demand import DemandPayload
from app.services.demand_review_service import review


class AddressChangeIntegrationTests(unittest.TestCase):
    def test_ca_uses_generic_service_and_preserves_review_status(self):
        for status, allowed in (
            ('COMPLIANT', True),
            ('NON_COMPLIANT', False),
            ('MANUAL_REVIEW_REQUIRED', False),
        ):
            with self.subTest(status=status):
                response = dict(demandId=42, scenario='STANDARD', status=status,
                    automaticValidationAllowed=allowed, hostingExceptionApplied=False,
                    checks=[dict(checkId='holder_identity', point='Identité du titulaire',
                        documents=['Carte grise', 'Pièce d’identité'], status=status,
                        explanation='Résultat simulé de la comparaison des deux identités.')],
                    prerequisiteBlockers=[], manualReviewReasons=[], summary='Bilan simulé du dossier.')
                client = Mock()
                client.extract_tool_input.return_value = response
                observer = Mock()
                with patch('app.services.demand_review_service.review_documents', return_value={
                    'attachments': {'cg': {'analysis': {'status': 'COMPLIANT'}}},
                    'summary': {'NON_COMPLIANT': 0, 'MANUAL_REVIEW_REQUIRED': 0, 'errors': 0}
                }), patch('app.services.phase3_review_service.BedrockService', return_value=client):
                    result = review(DemandPayload(id=42, website=1, type=2), Mock(), observer=observer)
                client.converse.assert_called_once()
                self.assertNotIn('verdict', result)
                self.assertEqual(result['review']['status'], status)
                self.assertEqual(result['review']['prompt'], 'adress_change_conformity')
                self.assertEqual(result['review']['checks'], response['checks'])
                self.assertEqual([call.args[0] for call in observer.call_args_list], ['START', 'SUMMARY'])
