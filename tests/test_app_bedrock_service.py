import unittest
from unittest.mock import Mock, patch

from botocore.exceptions import ReadTimeoutError

from app.services.bedrock_service import BedrockService


class BedrockServiceTests(unittest.TestCase):
    @patch.dict(
        "os.environ",
        {
            "BEDROCK_MODEL_ID": "test-model",
            "BEDROCK_CONVERSE_MAX_ATTEMPTS": "3",
            "BEDROCK_RETRY_BASE_DELAY": "0",
        },
    )
    @patch("app.services.bedrock_service.time.sleep")
    def test_converse_retries_after_read_timeout(self, sleep: Mock) -> None:
        client = Mock()
        expected = {"output": {}}
        client.converse.side_effect = [
            ReadTimeoutError(endpoint_url="https://bedrock.example"),
            expected,
        ]

        service = BedrockService(client=client)

        self.assertIs(service.converse(modelId="test-model"), expected)
        self.assertEqual(client.converse.call_count, 2)
        sleep.assert_called_once_with(0.0)



class PdfBedrockTests(unittest.TestCase):
    def test_s3_pdf_sends_all_pages_as_original_and_processed_images(self):
        import io
        from PIL import Image
        from app.services.image_preprocessor import ImagePreprocessor
        buffer = io.BytesIO()
        Image.new("RGB", (100, 80), "white").save(
            buffer, format="PDF", save_all=True,
            append_images=[Image.new("RGB", (100, 80), "blue")],
        )
        s3 = Mock()
        s3.download.return_value = buffer.getvalue()
        client = Mock()
        client.converse.return_value = {"output": {"message": {"content": [{
            "toolUse": {"name": "document_analysis", "input": {"documentType": "test"}}
        }]}}}
        service = BedrockService(model_id="test", client=client, image_preprocessor=ImagePreprocessor(pdf_dpi=72))
        result = service.analyse_carte_grise_from_s3(s3, "scan.pdf")
        blocks = client.converse.call_args.kwargs["messages"][0]["content"]
        self.assertEqual(sum("image" in block for block in blocks), 4)
        self.assertFalse(any("document" in block for block in blocks))
        self.assertEqual([p["pageNumber"] for p in result["imageQuality"]["pages"]], [1, 2])
        self.assertEqual(result["source"], {"s3Key": "scan.pdf"})
        s3.download.assert_called_once_with("scan.pdf")

    def test_rejects_combined_files_over_image_limit(self):
        from app.services.bedrock_service import UnsupportedDocumentError
        with self.assertRaises(UnsupportedDocumentError):
            BedrockService.validate_image_count([{"image": {}}] * 22)

    def test_invalid_pdf_raises_document_error_without_calling_bedrock(self):
        from app.services.bedrock_service import UnsupportedDocumentError
        client = Mock()
        service = BedrockService(model_id="test", client=client)
        with self.assertRaises(UnsupportedDocumentError):
            service.analyse_document(b"%PDF-1.7\nbroken", prompt_name="carte_grise_system_prompt")
        client.converse.assert_not_called()
