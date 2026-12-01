import unittest
from unittest.mock import Mock

from app.services.bedrock_service import BedrockService, InvalidBedrockResponseError


class JsonResponseTests(unittest.TestCase):
    def setUp(self):
        self.client = Mock()
        self.service = BedrockService(model_id='test', client=self.client)

    def test_non_text_first_block_and_split_json(self):
        self.client.converse.return_value = {
            'stopReason': 'end_turn',
            'output': {'message': {'content': [
                {'reasoningContent': {'reasoningText': {'text': 'PRIVATE'}}},
                {'text': '{"document_type":'},
                {'text': '"CERFA_REGISTRATION_APPLICATION"}'},
            ]}},
        }
        diagnostic = {}
        result = self.service._converse_for_json([], 'prompt', diagnostic=diagnostic)
        self.assertEqual(result['document_type'], 'CERFA_REGISTRATION_APPLICATION')
        self.assertEqual(diagnostic['responseBlockTypes'], [['reasoningContent'], ['text'], ['text']])
        self.assertNotIn('PRIVATE', str(diagnostic))

    def test_no_text_has_explicit_error_without_block_contents(self):
        self.client.converse.return_value = {'output': {'message': {'content': [
            {'reasoningContent': {'text': 'PRIVATE'}},
        ]}}}
        with self.assertRaises(InvalidBedrockResponseError) as caught:
            self.service._converse_for_json([], 'prompt')
        self.assertIn('sans bloc texte', str(caught.exception))
        self.assertIn('reasoningContent', str(caught.exception))
        self.assertNotIn('PRIVATE', str(caught.exception))

    def test_malformed_content_has_explicit_error(self):
        for response in ({}, {'output': {'message': {'content': None}}},
                         {'output': {'message': {'content': [None]}}}):
            with self.subTest(response=response):
                self.client.converse.return_value = response
                with self.assertRaisesRegex(InvalidBedrockResponseError, 'mal formée'):
                    self.service._converse_for_json([], 'prompt')
