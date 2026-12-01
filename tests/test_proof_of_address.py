import json
import unittest
from unittest.mock import patch

from app.services.proof_of_address_service import (
    is_proof_of_address_attachment_label,
)
from ocr.processors.proof_of_address import ProofOfAddressProcessor
from ocr.services.bedrock_service import BedrockService


def _analysis() -> dict:
    from analysis_fixtures import analysis
    return analysis('PROOF_OF_ADDRESS')


class ProofOfAddressServiceTests(unittest.TestCase):
    def test_recognizes_french_and_english_labels(self) -> None:
        self.assertTrue(is_proof_of_address_attachment_label("justificatif_domicile"))
        self.assertTrue(is_proof_of_address_attachment_label("JDD"))
        self.assertTrue(is_proof_of_address_attachment_label("Proof of address"))
        self.assertFalse(is_proof_of_address_attachment_label("piece_identite"))

    def test_json_parser_preserves_the_complete_analysis(self) -> None:
        expected = _analysis()
        parsed = BedrockService._parse_json_object(
            f"```json\n{json.dumps(expected)}\n```"
        )
        self.assertEqual(parsed, expected)

    @patch("ocr.processors.proof_of_address.BedrockService")
    def test_processor_uses_the_dedicated_prompt(self, service_cls) -> None:
        service = service_cls.return_value
        service.extract_with_prompt.return_value = _analysis()

        result = ProofOfAddressProcessor().process([b"image"], "profile")

        prompt = service.extract_with_prompt.call_args.args[1]
        self.assertIn("justificatifs de domicile", prompt)
        self.assertEqual(result.documentType, "PROOF_OF_ADDRESS")
        self.assertEqual(result.status, "MANUAL_REVIEW_REQUIRED")


class AppProofOfAddressContractTests(unittest.IsolatedAsyncioTestCase):
    def test_malformed_response_remains_available_to_caller(self):
        from app.processors.proof_of_address import ProofOfAddressProcessor as AppProcessor
        from app.services.bedrock_service import InvalidBedrockResponseError
        raw = {'status': 'old-format', 'data': {'address': 'Lisible'}}
        with patch('app.processors.proof_of_address.BedrockService') as factory:
            factory.return_value.extract_with_prompt.return_value = raw
            with self.assertRaises(InvalidBedrockResponseError) as caught:
                AppProcessor().process([b'fake'])
        self.assertEqual(caught.exception.raw_response, raw)
        self.assertNotIn('Lisible', str(caught.exception))

    async def test_app_api_exposes_recoverable_response_with_502(self):
        from unittest.mock import AsyncMock, Mock
        from fastapi import HTTPException
        from app.api import ocr_routes
        from app.services.bedrock_service import InvalidBedrockResponseError
        raw = {'data': {'address': 'Lisible'}}
        processor = Mock()
        processor.process.side_effect = InvalidBedrockResponseError('Invalid structure', raw_response=raw)
        with patch.object(ocr_routes, '_get_processor', return_value=processor), \
             patch.object(ocr_routes, 'run_in_threadpool', new_callable=AsyncMock,
                          side_effect=InvalidBedrockResponseError('Invalid structure', raw_response=raw)):
            with self.assertRaises(HTTPException) as caught:
                await ocr_routes.ocr_upload('proof_of_address', [Mock(read=AsyncMock(return_value=b'fake'))], None)
        self.assertEqual(caught.exception.status_code, 502)
        self.assertEqual(caught.exception.detail['rawResponse'], raw)
