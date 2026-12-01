"""Optional, in-memory performance metrics for the OCR test worker."""
from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timezone
from decimal import Decimal
import json
from pathlib import Path
import os
import tempfile
import time

# Configure the current AWS price per million tokens here, keyed by model ID.
# Unknown prices deliberately yield null cost fields rather than a false zero.
MODEL_PRICING: dict[str, dict[str, Decimal]] = {
    # EU Geo cross-region list price, USD per million tokens; reviewed 2026-11-18.
    "eu.anthropic.claude-opus-5-5": {
        "input_per_million_usd": Decimal("4.40"),
        "output_per_million_usd": Decimal("22.00"),
        "cache_read_per_million_usd": Decimal("0.22"),
        "cache_write_5m_per_million_usd": Decimal("5.50"),
        "cache_write_1h_per_million_usd": Decimal("8.80"),
    },
}

_active: ContextVar[dict | None] = ContextVar("ocr_benchmark_metrics", default=None)
_context: ContextVar[dict] = ContextVar("ocr_benchmark_call_context", default={})


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


class MetricsService:
    def start_job(self, job_id: int, demand_type=None, model_id: str | None = None) -> dict:
        state = {
            "job_id": job_id, "demand_type": demand_type, "model_id": model_id,
            "started_at": utc_now(), "_started": time.perf_counter(), "_ended": None,
            "calls": [], "errors": [], "retry_events": [],
        }
        _active.set(state)
        _context.set({"job_id": job_id, "demand_type": demand_type})
        return state

    def end_job(self, state: dict) -> dict:
        state["_ended"] = time.perf_counter()
        state["finished_at"] = utc_now()
        state["processing_time_seconds"] = round(state["_ended"] - state["_started"], 6)
        phase_times = state.get("phase_processing_seconds") or {}
        phase_sum = sum(phase_times.values())
        state["other_processing_time_seconds"] = round(max(0.0, state["processing_time_seconds"] - phase_sum), 6)
        state["phases"] = self.get_summary(state)
        state["total"] = self._summarize_calls(state["calls"])
        retry_calls = [call for call in state["calls"] if call.get("attempt", 1) > 1]
        retry_costs = [call.get("cost_total_usd") for call in retry_calls]
        state["retry_cost_extra_usd"] = (sum(retry_costs) if retry_costs and all(c is not None for c in retry_costs)
                                         else 0.0 if not retry_calls else None)
        state["technical_errors"] = len(state["errors"])
        state["retries"] = len(state["retry_events"])
        state["successful_retries"] = sum(r.get("succeeded") is True for r in state["retry_events"])
        state["retry_details"] = state.pop("retry_events")
        state["processing_success"] = not any(e.get("fatal") for e in state["errors"])
        state["conformity"] = None
        # Keep the data export safe and JSON serializable.
        result = {k: v for k, v in state.items() if not k.startswith("_")}
        _active.set(None)
        _context.set({})
        return result

    @contextmanager
    def call_context(self, **values):
        previous = _context.get()
        token = _context.set({**previous, **values})
        try:
            yield
        finally:
            _context.reset(token)

    def set_context(self, **values):
        return _context.set({**_context.get(), **values})

    def reset_context(self, token):
        _context.reset(token)

    @staticmethod
    def current():
        return _active.get()

    def record_usage(self, response: dict, *, model_id=None, duration_seconds=None) -> int | None:
        state = _active.get()
        if state is None:
            return None
        usage = response.get("usage") or {}
        pricing = MODEL_PRICING.get(model_id or state.get("model_id"), {})
        inp, out = usage.get("inputTokens"), usage.get("outputTokens")
        cache_read = usage.get("cacheReadInputTokens")
        cache_write = usage.get("cacheWriteInputTokens")
        def cost(tokens, key):
            if tokens is None or key not in pricing:
                return None
            return float(Decimal(tokens) * pricing[key] / Decimal(1_000_000))
        cache_details = usage.get("cacheDetails") or []
        cache_write_costs = []
        for detail in cache_details:
            ttl = str(detail.get("ttl", "")).lower()
            tokens = detail.get("inputTokens")
            rate_key = "cache_write_1h_per_million_usd" if ttl in ("1h", "1 hour") else "cache_write_5m_per_million_usd"
            if tokens is not None:
                cache_write_costs.append(cost(tokens, rate_key))
        cache_write_cost = (sum(cache_write_costs) if cache_write_costs and all(c is not None for c in cache_write_costs)
                            else 0.0 if not cache_write else None)
        prior_attempts = sum(
            c.get("phase") == _context.get().get("phase")
            and c.get("document_id") == _context.get().get("document_id")
            for c in state["calls"]
        )
        call = {
            **_context.get(), "job_id": state["job_id"], "model_id": model_id or state.get("model_id"),
            "attempt": prior_attempts + 1,
            "inference_latency_ms": (response.get("metrics") or {}).get("latencyMs"),
            "input_tokens": inp, "output_tokens": out, "total_tokens": usage.get("totalTokens"),
            "cache_read_input_tokens": cache_read, "cache_write_input_tokens": cache_write,
            "cache_details": cache_details or None,
            "cost_input_usd": cost(inp, "input_per_million_usd"),
            "cost_output_usd": cost(out, "output_per_million_usd"),
            "cost_cache_read_usd": (0.0 if not cache_read else cost(cache_read, "cache_read_per_million_usd")),
            "cost_cache_write_usd": cache_write_cost,
            "duration_seconds": duration_seconds, "validation": None, "usage_known": bool(usage),
        }
        costs = [call[k] for k in ("cost_input_usd", "cost_output_usd", "cost_cache_read_usd", "cost_cache_write_usd")]
        call["cost_total_usd"] = sum(costs) if all(c is not None for c in costs) else None
        state["calls"].append(call)
        return len(state["calls"]) - 1

    def mark_validation(self, valid: bool | None):
        state = _active.get()
        if state and state["calls"]:
            state["calls"][-1]["validation"] = valid

    def record_error(self, error, *, phase=None, document_id=None, attempt=None, fatal=False, category=None):
        state = _active.get()
        if state is None:
            return
        state["errors"].append({**_context.get(), "phase": phase or _context.get().get("phase"),
                                "document_id": document_id or _context.get().get("document_id"),
                                "type": error if isinstance(error, str) else type(error).__name__,
                                "category": category, "attempt": attempt, "fatal": fatal})

    def record_retry(self, *, cause=None, succeeded=None, phase=None, document_id=None):
        state = _active.get()
        if state is not None:
            state["retry_events"].append({**_context.get(), "cause": str(cause) if cause else None,
                                     "succeeded": succeeded, "phase": phase or _context.get().get("phase"),
                                     "document_id": document_id or _context.get().get("document_id")})
            return len(state["retry_events"]) - 1
        return None

    def mark_retry(self, index, succeeded):
        state = _active.get()
        if state is not None and index is not None and index < len(state["retry_events"]):
            state["retry_events"][index]["succeeded"] = succeeded

    def calculate_cost(self, model_id, input_tokens, output_tokens):
        pricing = MODEL_PRICING.get(model_id, {})
        if not pricing or input_tokens is None or output_tokens is None:
            return None
        return (Decimal(input_tokens) * pricing["input_per_million_usd"]
                + Decimal(output_tokens) * pricing["output_per_million_usd"]) / Decimal(1_000_000)

    def _summarize_calls(self, calls):
        numeric = ("input_tokens", "output_tokens", "total_tokens", "cache_read_input_tokens",
                   "cache_write_input_tokens", "cost_input_usd", "cost_output_usd",
                   "cost_cache_read_usd", "cost_cache_write_usd", "cost_total_usd")
        summary = {"bedrock_calls": len(calls)}
        for field in numeric:
            values = [c[field] for c in calls if isinstance(c.get(field), (int, float))]
            summary[field] = sum(values) if values else None
            summary[field + "_known_calls"] = len(values)
        summary["duration_seconds"] = sum(c.get("duration_seconds") or 0 for c in calls)
        summary["validation_errors"] = sum(c.get("validation") is False for c in calls)
        summary["unknown_usage_calls"] = sum(not c.get("usage_known") for c in calls)
        return summary

    def get_summary(self, state=None):
        state = state or _active.get()
        if not state:
            return {}
        phases = {}
        for phase in (1, 2, 3):
            calls = [c for c in state["calls"] if c.get("phase") == phase]
            summary = self._summarize_calls(calls)
            phase_errors = [e for e in state["errors"] if e.get("phase") == phase]
            phase_retries = [r for r in state["retry_events"] if r.get("phase") == phase]
            summary.update(
                technical_errors=len(phase_errors), retries=len(phase_retries),
                successful_retries=sum(r.get("succeeded") is True for r in phase_retries),
                processing_time_seconds=(state.get("phase_processing_seconds") or {}).get(str(phase)),
            )
            if phase == 2:
                by_document = {}
                for call in calls:
                    document_id = call.get("document_id")
                    if document_id is not None:
                        by_document.setdefault(document_id, []).append(call)
                summary["by_document"] = {
                    document_id: self._summarize_calls(document_calls)
                    for document_id, document_calls in by_document.items()
                }
            phases[f"phase_{phase}"] = summary
        return phases

    def export_results(self, path, campaign):
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        data = json.dumps(campaign, ensure_ascii=False, indent=2, default=str)
        fd, temp_path = tempfile.mkstemp(prefix=path.name, suffix=".tmp", dir=path.parent)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as stream:
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temp_path, path)
        finally:
            if os.path.exists(temp_path):
                os.unlink(temp_path)


metrics_service = MetricsService()
