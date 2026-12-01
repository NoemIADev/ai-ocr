"""Exécute une plage de jobs pour mesurer le pipeline sans écriture ni webhook."""

# ==================================================
# CONFIGURATION DU BENCHMARK
# ==================================================

JOB_START = 300
JOB_END = 450

# ==================================================

import argparse
import asyncio
from datetime import datetime
import logging
import os
from pathlib import Path
import subprocess
import time
from contextlib import contextmanager
from functools import wraps
from unittest.mock import patch

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config.settings import settings
from app.database import AsyncSessionLocal
from app.logging_config import log_context
from app.models.worker_job import JobType, WorkerJob
from app.repositories.website_repository import WebsiteRepository
from app.schemas.demand import DemandPayload, DemandType
from app.services import document_analysis_service, demand_review_service
from app.services.document_analysis_service import DIAGNOSTICS_VERSION
from app.services.demand_review_service import review
from app.services.metrics_service import MODEL_PRICING, metrics_service
from app.services.s3_service import S3Service

PHASE3_DEBUG = False
logger = logging.getLogger("app.worker_test")
RESULTS_DIR = Path(__file__).resolve().parents[1] / "benchmarks" / "results"


@contextmanager
def _job_execution_times(job_id):
    """Mesure les phases par instrumentation locale au worker de test."""
    durations = {1: 0.0, 2: 0.0, 3: 0.0}
    analyse = document_analysis_service._analyse
    review_phase3 = demand_review_service.review_phase3

    def timed_call(phase, function, *args, **kwargs):
        started = time.perf_counter()
        try:
            return function(*args, **kwargs)
        finally:
            durations[phase] += time.perf_counter() - started

    @wraps(analyse)
    def timed_analyse(bedrock, blocks, prompt, model, **kwargs):
        phase = 1 if model is document_analysis_service.DocumentClassification else 2
        return timed_call(phase, analyse, bedrock, blocks, prompt, model, **kwargs)

    @wraps(review_phase3)
    def timed_review_phase3(*args, **kwargs):
        return timed_call(3, review_phase3, *args, **kwargs)

    started = time.perf_counter()
    try:
        with patch.object(document_analysis_service, "_analyse", timed_analyse), \
             patch.object(demand_review_service, "review_phase3", timed_review_phase3):
            yield durations
    finally:
        logger.info(
            "[WORKER_TEST] Temps job %s : phase 1 %.3fs ; phase 2 %.3fs ; phase 3 %.3fs ; total %.3fs",
            job_id, durations[1], durations[2], durations[3], time.perf_counter() - started,
        )


async def _process_job_test(session: AsyncSession, job: WorkerJob, phase_durations):
    """Traite le job en mémoire : pas d'écriture en base ni d'appel webhook."""
    with _job_execution_times(job.id) as measured, log_context(job_id=job.id):
        logger.info("[WORKER_TEST] Validation du payload du job %s", job.id)
        if not job.payload or "demand" not in job.payload:
            raise ValueError("Le job ne contient pas de payload demand")
        demand = DemandPayload.model_validate(job.payload["demand"])
        with log_context(demand_id=demand.id, website_id=demand.website):
            website = await WebsiteRepository(session).find_by_id(demand.website)
            if website is None:
                raise ValueError(f"Site introuvable : {demand.website}")
            s3 = S3Service(profile=website.s3_profile, bucket=website.s3_bucket)
            try:
                return review(demand, s3, profile=website.bedrock_profile, job_id=job.id,
                              debug=PHASE3_DEBUG)
            finally:
                phase_durations.update({str(key): round(value, 6) for key, value in measured.items()})


async def _get_jobs_in_range(session: AsyncSession, job_start: int, job_end: int):
    result = await session.execute(
        select(WorkerJob)
        .where(WorkerJob.type == int(JobType.DEMAND),
               WorkerJob.id >= job_start, WorkerJob.id <= job_end)
        .order_by(WorkerJob.id.asc())
    )
    return list(result.scalars().all())


def _write_campaign(campaign, output_path):
    metrics_service.export_results(output_path, campaign)


async def run_worker_test() -> None:
    if type(JOB_START) is not int or type(JOB_END) is not int or JOB_START <= 0 or JOB_END <= 0 or JOB_START > JOB_END:
        logger.error("[WORKER_TEST] Bornes invalides : JOB_START=%r, JOB_END=%r. Entiers positifs et JOB_START <= JOB_END requis.", JOB_START, JOB_END)
        return

    started_at = datetime.now().astimezone().isoformat()
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    output_path = RESULTS_DIR / f"benchmark_{JOB_START}_{JOB_END}_{timestamp}.json"
    try:
        commit = subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        commit = None
    model_id = os.getenv("BEDROCK_MODEL_ID", settings.BEDROCK_MODEL_ID)
    campaign = {
        "benchmark": {"started_at": started_at, "finished_at": None,
                      "model_id": model_id, "git_commit": commit,
                      "cost_is_estimated": True, "currency": "USD",
                      "job_start": JOB_START, "job_end": JOB_END,
                      "jobs_found": 0, "jobs_processed": 0,
                      "pricing": {key: {k: str(v) for k, v in rates.items()}
                                  for key, rates in MODEL_PRICING.items()}},
        "jobs": [],
    }
    _write_campaign(campaign, output_path)
    logger.info("[WORKER_TEST] Recherche des jobs %s à %s inclus", JOB_START, JOB_END)
    async with AsyncSessionLocal() as session:
        jobs = await _get_jobs_in_range(session, JOB_START, JOB_END)
        campaign["benchmark"]["jobs_found"] = len(jobs)
        _write_campaign(campaign, output_path)
        logger.info("[WORKER_TEST] %s job(s) trouvé(s), traitement séquentiel", len(jobs))
        for index, job in enumerate(jobs, 1):
            logger.info("[WORKER_TEST] Progression %s/%s — job %s", index, len(jobs), job.id)
            state = metrics_service.start_job(job.id, model_id=model_id)
            phase_durations = {}
            state["phase_processing_seconds"] = phase_durations
            raw_demand_type = ((job.payload or {}).get("demand") or {}).get("type")
            try:
                state["demand_type"] = DemandType(int(raw_demand_type)).name
            except (TypeError, ValueError):
                state["demand_type"] = str(raw_demand_type) if raw_demand_type is not None else None
            metrics_service.set_context(demand_type=state["demand_type"])
            processing_result = None
            failure = None
            try:
                processing_result = await _process_job_test(session, job, phase_durations)
                if processing_result:
                    state["conformity"] = (processing_result.get("review") or {}).get("status")
            except Exception as exc:
                failure = exc
                if state["errors"] and state["errors"][-1].get("type") == type(exc).__name__:
                    state["errors"][-1]["fatal"] = True
                else:
                    metrics_service.record_error(type(exc).__name__, fatal=True)
                logger.exception("[WORKER_TEST] Échec technique du job %s ; poursuite du benchmark", job.id)
            record = metrics_service.end_job(state)
            record["processing_success"] = failure is None and not any(error.get("fatal") for error in state["errors"])
            record["conformity"] = ((processing_result or {}).get("review") or {}).get("status")
            record["errors"] = [
                {key: value for key, value in error.items() if key not in ("fatal", "job_id", "model_id")}
                for error in record["errors"]
            ]
            campaign["jobs"].append(record)
            campaign["benchmark"]["jobs_processed"] += 1
            campaign["benchmark"]["finished_at"] = datetime.now().astimezone().isoformat()
            _write_campaign(campaign, output_path)
            logger.info("[WORKER_TEST] Job %s terminé — conformité=%s, appels Bedrock=%s, erreurs=%s. Résultats : %s",
                        job.id, record["conformity"], record["total"]["bedrock_calls"],
                        record["technical_errors"], output_path)
    campaign["benchmark"]["finished_at"] = datetime.now().astimezone().isoformat()
    _write_campaign(campaign, output_path)
    logger.info("[WORKER_TEST] Benchmark terminé : %s job(s), fichier=%s", campaign["benchmark"]["jobs_processed"], output_path)


def main() -> None:
    global PHASE3_DEBUG
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--phase3-debug", action="store_true")
    args = parser.parse_args()
    PHASE3_DEBUG = args.phase3_debug
    logging.basicConfig(level=logging.DEBUG if PHASE3_DEBUG else logging.INFO,
                        format="%(levelname)s : %(message)s", force=True)
    logger.info("[WORKER_TEST] Diagnostics=%s ; worker=%s ; service=%s",
                DIAGNOSTICS_VERSION, __file__, review.__code__.co_filename)
    asyncio.run(run_worker_test())


if __name__ == "__main__":
    main()
