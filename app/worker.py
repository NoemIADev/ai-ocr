import argparse
import asyncio
import json
import logging

import requests
from sqlalchemy.ext.asyncio import AsyncSession

from app.config.settings import settings
from app.database import AsyncSessionLocal
from app.logging_config import configure_logging, log_context
from app.models.worker_job import JobType, WorkerJob
from app.repositories.worker_job_repository import WorkerJobRepository
from app.repositories.website_repository import WebsiteRepository
from app.schemas.demand import DemandPayload
from app.services.document_analysis_service import DIAGNOSTICS_VERSION
from app.services.demand_review_service import review
from app.services.s3_service import S3Service
from app.services.webhook_payload_service import build_webhook_payload

WEBHOOK_TIMEOUT_SECONDS = 10
logger = logging.getLogger("app.worker")
SEPARATOR = "=" * 60

# TODO: ajouter une stratégie de reprise avec nombre maximal d'essais, délai
# progressif pour les jobs interrompus après leur prise en charge.

async def _process_job(session: AsyncSession, job: WorkerJob, *, debug: bool = False) -> None:
    repo = WorkerJobRepository(session)
    final_status = "ERROR"

    with log_context(job_id=job.id, demand_id=job.demand_id, website_id=job.website_id):
        logger.info(SEPARATOR)
        logger.info("[WORKER] DÉBUT DU TRAITEMENT DU JOB %s", job.id)
        logger.info(SEPARATOR)

        try:
            if not job.payload or "demand" not in job.payload:
                raise ValueError("Le job ne contient pas de payload demand")
            demand = DemandPayload.model_validate(job.payload["demand"])
            logger.info(
                "[WORKER] Demande validée : demand_id=%s, website_id=%s, nombre de pièces jointes=%s",
                demand.id,
                demand.website,
                len(demand.attachments),
            )
            website = await WebsiteRepository(session).find_by_id(demand.website)
            if website is None:
                raise ValueError(f"Website not found: {demand.website}")
            s3 = S3Service(profile=website.s3_profile, bucket=website.s3_bucket)
            logger.info("[WORKER] Appel de review() : demand_id=%s, bucket=%s", demand.id, website.s3_bucket)
            result = review(
                demand, s3, profile=website.bedrock_profile, job_id=job.id,
                debug=debug,
            )
            logger.info(
                "[WORKER] Résultat reçu depuis review() : demand_id=%s, review.status=%s",
                demand.id,
                result.get("review", {}).get("status"),
            )
            await repo.mark_done(job, result)
            await session.commit()
            body = build_webhook_payload(result)
            final_status = body["status"].upper()
        except Exception as exc:
            logger.exception("[ERROR][_process_job] Échec du job %s : %s", job.id, exc)
            await session.rollback()
            await session.refresh(job)
            await repo.mark_failed(job, type(exc).__name__)
            await session.commit()
            body = {"status": "error", "code": 500, "data": {"demandId": job.demand_id, "error": str(exc)}}

        logger.info("[WORKER] Webhook final :\n%s", json.dumps(body, ensure_ascii=False, indent=2))

        if job.webhook_url is None:
            logger.info("[WORKER] Envoi du webhook ignoré : aucun webhook configuré")
            logger.info("[WORKER] FIN DU TRAITEMENT DU JOB %s — STATUT : %s", job.id, final_status)
            logger.info(SEPARATOR)
            return

        try:
            response = requests.post(job.webhook_url, json=body, timeout=WEBHOOK_TIMEOUT_SECONDS)
            response.raise_for_status()
            logger.info("[WORKER] Webhook envoyé : job_id=%s, code HTTP=%s", job.id, response.status_code)
        except requests.RequestException as exc:
            logger.exception("[ERROR][_process_job] Échec du webhook du job %s : %s", job.id, exc)
            # TODO: utiliser un client HTTP asynchrone et permettre une nouvelle
            # tentative du webhook sans refaire l'intégralité du traitement OCR.
            await repo.mark_webhook_failed(job)
            final_status = f"{final_status}_WEBHOOK_FAILED"

        logger.info("[WORKER] FIN DU TRAITEMENT DU JOB %s — STATUT : %s", job.id, final_status)
        logger.info(SEPARATOR)

async def main(*, debug: bool = False) -> None:
    configure_logging()
    if debug:
        logging.getLogger().setLevel(logging.DEBUG)
    logger.info("[WORKER] Démarrage du worker")
    logger.info(
        "[WORKER] Diagnostics=%s ; worker=%s ; service=%s",
        DIAGNOSTICS_VERSION, __file__, review.__code__.co_filename,
    )
    async with AsyncSessionLocal() as session:
        jobs = await WorkerJobRepository(session).claim_pending(
            JobType.DEMAND, settings.DEMAND_WORKER_BATCH_SIZE
        )
        logger.info("[WORKER] %s job(s) récupéré(s) : ids=%s", len(jobs), [job.id for job in jobs])
        for job in jobs:
            await _process_job(session, job, debug=debug)
    logger.info("[WORKER] Fin du worker")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Traite les jobs en attente et envoie les webhooks configurés.")
    parser.add_argument('--phase3-debug', action='store_true')
    args = parser.parse_args()
    asyncio.run(main(debug=args.phase3_debug))
