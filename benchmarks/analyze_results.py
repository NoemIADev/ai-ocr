"""Summarize a benchmark JSON without running the OCR pipeline."""
import argparse
import json
import statistics
from collections import Counter, defaultdict
from pathlib import Path


def mean(values):
    values = [value for value in values if isinstance(value, (int, float))]
    return sum(values) / len(values) if values else None


def summarize(path):
    campaign = json.loads(Path(path).read_text(encoding="utf-8"))
    jobs = campaign.get("jobs", [])
    total_costs = [job.get("total", {}).get("cost_total_usd") for job in jobs]
    phases = defaultdict(list)
    document_costs = defaultdict(list)
    document_type_costs = defaultdict(list)
    demand_type_costs = defaultdict(list)
    durations = [job.get("processing_time_seconds") for job in jobs]
    error_types, error_phases, error_categories = Counter(), Counter(), Counter()
    retries = retry_successes = 0
    for job in jobs:
        demand_type_costs[str(job.get("demand_type"))].append(job.get("total", {}).get("cost_total_usd"))
        for phase in ("phase_1", "phase_2", "phase_3"):
            phases[phase].append(job.get("phases", {}).get(phase, {}).get("cost_total_usd"))
        per_document = defaultdict(float)
        per_document_type = defaultdict(float)
        for call in job.get("calls", []):
            cost = call.get("cost_total_usd")
            if cost is None:
                continue
            document_id = call.get("document_id")
            if document_id is not None:
                per_document[document_id] += cost
            document_type = call.get("document_type")
            if document_type:
                per_document_type[document_type] += cost
        for doc_id, cost in per_document.items():
            document_costs[doc_id].append(cost)
        for doc_type, cost in per_document_type.items():
            document_type_costs[doc_type].append(cost)
        for error in job.get("errors", []):
            error_types[str(error.get("type", "unknown"))] += 1
            error_phases[str(error.get("phase", "unknown"))] += 1
            error_categories[str(error.get("category", "unknown"))] += 1
        retries += job.get("retries", 0)
        retry_successes += job.get("successful_retries", 0)

    known_costs = [cost for cost in total_costs if cost is not None]
    valid_durations = [duration for duration in durations if isinstance(duration, (int, float))]
    return {
        "campaign": campaign.get("benchmark", {}),
        "cost_usd": {
            "total": sum(known_costs) if known_costs and len(known_costs) == len(total_costs) else None,
            "mean_per_job": mean(total_costs),
            "jobs_with_unknown_cost": sum(cost is None for cost in total_costs),
            "mean_by_demand_type": {key: mean(values) for key, values in demand_type_costs.items()},
            "mean_per_phase_per_job": {key: mean(values) for key, values in phases.items()},
            "mean_per_document": mean([cost for costs in document_costs.values() for cost in costs]),
            "mean_by_document_type": {key: mean(values) for key, values in document_type_costs.items()},
        },
        "tokens": {
            field: mean([job.get("total", {}).get(field) for job in jobs])
            for field in ("input_tokens", "output_tokens", "total_tokens")
        },
        "processing_time_seconds": {
            "mean": mean(valid_durations),
            "median": statistics.median(valid_durations) if valid_durations else None,
            "minimum": min(valid_durations) if valid_durations else None,
            "maximum": max(valid_durations) if valid_durations else None,
        },
        "technical_errors": {"total": sum(error_types.values()), "by_type": dict(error_types),
                             "by_phase": dict(error_phases), "by_category": dict(error_categories)},
        "jobs_with_technical_errors": sum(bool(job.get("technical_errors")) for job in jobs),
        "jobs_with_unknown_token_usage": sum(
            bool(job.get("total", {}).get("unknown_usage_calls")) for job in jobs
        ),
        "retries": {"total": retries, "successful": retry_successes,
                    "success_rate": retry_successes / retries if retries else None,
                    "additional_cost_usd": sum(job.get("retry_cost_extra_usd") or 0 for job in jobs)
                    if all(job.get("retry_cost_extra_usd") is not None for job in jobs) else None,
        },
        "technical_success_rate": mean([bool(job.get("processing_success")) for job in jobs]),
        "technical_failure_rate": mean([not bool(job.get("processing_success")) for job in jobs]),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("json_file", type=Path)
    args = parser.parse_args()
    print(json.dumps(summarize(args.json_file), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
