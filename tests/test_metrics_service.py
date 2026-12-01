import unittest
from unittest.mock import Mock

from app.services.bedrock_service import BedrockService
from app.services.metrics_service import MODEL_PRICING, MetricsService, metrics_service


class MetricsServiceTests(unittest.TestCase):
    def test_collection_is_disabled_without_active_job(self):
        self.assertIsNone(metrics_service.record_usage({"usage": {"inputTokens": 1}}))

    def test_usage_cost_context_and_job_isolation(self):
        service = MetricsService()
        model = "eu.anthropic.claude-opus-5-5"
        state = service.start_job(10, "CHANGE_ADDRESS", model)
        with service.call_context(phase=2, document_id="28", document_type="VEHICLE_REGISTRATION"):
            service.record_usage({"usage": {"inputTokens": 1000, "outputTokens": 100,
                                               "totalTokens": 1100},
                                 "metrics": {"latencyMs": 750}}, model_id=model,
                                duration_seconds=0.8)
        record = service.end_job(state)
        self.assertEqual(record["total"]["input_tokens"], 1000)
        self.assertEqual(record["total"]["output_tokens"], 100)
        self.assertAlmostEqual(record["total"]["cost_total_usd"], 0.0066)
        self.assertEqual(record["calls"][0]["phase"], 2)
        self.assertEqual(record["calls"][0]["document_type"], "VEHICLE_REGISTRATION")
        self.assertEqual(record["calls"][0]["inference_latency_ms"], 750)
        next_job = service.start_job(11, "CHANGE_OWNER", model)
        self.assertEqual(next_job["calls"], [])
        service.end_job(next_job)

    def test_unknown_usage_is_not_zero_and_cache_is_priced_by_ttl(self):
        service = MetricsService()
        model = "eu.anthropic.claude-opus-5-5"
        state = service.start_job(12, model_id=model)
        service.record_usage({}, model_id=model)
        with service.call_context(phase=1, document_id="5"):
            service.record_usage({"usage": {"inputTokens": 100, "outputTokens": 10,
                "totalTokens": 120, "cacheReadInputTokens": 10, "cacheWriteInputTokens": 10,
                "cacheDetails": [{"ttl": "5m", "inputTokens": 10}]}}, model_id=model)
        record = service.end_job(state)
        self.assertIsNone(record["calls"][0]["cost_total_usd"])
        priced = record["calls"][1]
        expected = ((100 * 4.4) + (10 * 22) + (10 * .22) + (10 * 5.5)) / 1_000_000
        self.assertAlmostEqual(priced["cost_total_usd"], expected)
        self.assertEqual(record["total"]["unknown_usage_calls"], 1)

    def test_validation_rejection_retry_and_success_are_counted_once(self):
        service = metrics_service
        state = service.start_job(13, model_id="test-model")
        responses = [
            {"usage": {"inputTokens": 2, "outputTokens": 1, "totalTokens": 3}},
            {"usage": {"inputTokens": 3, "outputTokens": 1, "totalTokens": 4}},
        ]
        bedrock = BedrockService(model_id="test-model", client=Mock(converse=Mock(side_effect=responses)))
        attempts = []
        def validator(_response):
            attempts.append(1)
            if len(attempts) == 1:
                raise ValueError("not structured")
        # Validation errors that participate in the existing retry contract.
        from app.services.bedrock_service import InvalidBedrockResponseError
        def retrying_validator(_response):
            attempts.append(1)
            if len(attempts) == 1:
                raise InvalidBedrockResponseError("not structured")
        with service.call_context(phase=1, document_id="5"):
            bedrock.converse(validator=retrying_validator, modelId="test-model")
        record = service.end_job(state)
        self.assertEqual(len(record["calls"]), 2)
        self.assertEqual(record["retries"], 1)
        self.assertEqual(record["successful_retries"], 1)
        self.assertEqual([c["validation"] for c in record["calls"]], [False, True])
