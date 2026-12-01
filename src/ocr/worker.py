import asyncio
import logging
from urllib.parse import urlsplit, urlunsplit

import requests
from sqlalchemy.ext.asyncio import AsyncSession

from ocr.config.settings import settings
from ocr.database import AsyncSessionLocal
from ocr.logging_config import configure_logging, log_context
from ocr.models.worker_job import JobType, WorkerJob
from ocr.repositories.worker_job_repository import WorkerJobRepository
from ocr.repositories.website_repository import WebsiteRepository
from ocr.services.demand_review_service import DemandPayload, review
from app.services.webhook_payload_service import build_webhook_payload
from ocr.services.s3_service import S3Service

WEBHOOK_TIMEOUT_SECONDS = 10
logger = logging.getLogger("ocr.worker")
SEPARATOR = "=" * 60


def _safe_webhook_url(url: str | None) -> str:
    if not url:
        return "non configuré"
    parts = urlsplit(url)
    host = parts.hostname or ""
    if parts.port:
        host = f"{host}:{parts.port}"
    return urlunsplit((parts.scheme, host, parts.path, "", ""))


def _payload_summary(job: WorkerJob) -> dict:
    payload = job.payload or {}
    demand = payload.get("demand") if isinstance(payload, dict) else None
    demand = demand if isinstance(demand, dict) else {}
    attachments = demand.get("attachments")
    attachments = attachments if isinstance(attachments, dict) else {}
    return {
        "demand_id": demand.get("id", job.demand_id),
        "website_id": demand.get("website", job.website_id),
        "attachment_count": len(attachments),
        "attachment_types": list(attachments),
        "webhook_configured": bool(job.webhook_url),
    }


async def _process_job(session: AsyncSession, job: WorkerJob) -> None:
    repo = WorkerJobRepository(session)
    final_status = "ERROR"

    with log_context(job_id=job.id, demand_id=job.demand_id, website_id=job.website_id):
        logger.info(SEPARATOR)
        logger.info("[WORKER] DÉBUT DU TRAITEMENT DU JOB %s", job.id)
        logger.info(SEPARATOR)
        logger.info(
            "[WORKER] Job récupéré : job_id=%s, demand_id=%s, website_id=%s, webhook configuré=%s",
            job.id,
            job.demand_id,
            job.website_id,
            "oui" if job.webhook_url else "non",
        )
        logger.info("[WORKER] Payload reçu (résumé sans données sensibles) : %s", _payload_summary(job))

        try:
            logger.info("[_process_job] Appel de DemandPayload.model_validate()")
            demand = DemandPayload.model_validate(job.payload["demand"])
            logger.info(
                "[_process_job] Résultat reçu de DemandPayload.model_validate() : "
                "demand_id=%s, website_id=%s, nombre de pièces jointes=%s, types=%s",
                demand.id,
                demand.website,
                len(demand.attachments),
                list(demand.attachments),
            )

            logger.info(
                "[_process_job] Appel de WebsiteRepository.find_by_id() : website_id=%s",
                demand.website,
            )
            website = await WebsiteRepository(session).find_by_id(demand.website)
            if website is None:
                raise ValueError(f"Site introuvable : {demand.website}")
            logger.info(
                "[_process_job] Résultat reçu de WebsiteRepository.find_by_id() : "
                "website_id=%s, nom=%s, bucket=%s",
                website.id,
                website.name,
                website.s3_bucket,
            )

            s3 = S3Service(profile=website.s3_profile, bucket=website.s3_bucket)
            logger.info(
                "[WORKER] Appel de review() : demand_id=%s, types de pièces jointes=%s, bucket=%s",
                demand.id,
                list(demand.attachments),
                website.s3_bucket,
            )
            result = review(demand, s3)
            logger.info(
                "[WORKER] Résultat reçu depuis review() : demand_id=%s, review.status=%s, "
                "nombre de résultats de pièces jointes=%s",
                result.get("demandId"),
                result.get("review", {}).get("status"),
                len(result.get("attachments", {})),
            )
            logger.info("[WORKER] Résultat OCR/conformité final : %s", result)
            # await repo.mark_done(job, result)
            logger.info(
                "[WORKER] Mise à jour du statut du job : non persistée "
                "(WorkerJobRepository.mark_done() est désactivée dans le flux actuel)"
            )
            body = build_webhook_payload(result)
            final_status = "SUCCESS"
        except Exception as exc:
            logger.exception("[ERROR][_process_job] Échec du job %s : %s", job.id, exc)
            # await repo.mark_failed(job, str(exc))
            logger.info(
                "[WORKER] Mise à jour du statut du job : non persistée "
                "(WorkerJobRepository.mark_failed() est désactivée dans le flux actuel)"
            )
            body = {"status": "error", "code": 500, "data": {"demandId": job.demand_id, "error": str(exc)}}

        if job.webhook_url is None:
            logger.info("[WORKER] Envoi du webhook ignoré : aucun webhook configuré")
            logger.info("[WORKER] Traitement du job terminé")
            logger.info(SEPARATOR)
            logger.info("[WORKER] FIN DU TRAITEMENT DU JOB %s — STATUT : %s", job.id, final_status)
            logger.info(SEPARATOR)
            return

        logger.info("[WORKER] Envoi HTTP désactivé")
        logger.info("[WORKER] Traitement du job terminé")
        logger.info(SEPARATOR)
        logger.info("[WORKER] FIN DU TRAITEMENT DU JOB %s — STATUT : %s", job.id, final_status)
        logger.info(SEPARATOR)


async def main() -> None:
    configure_logging()
    logger.info("[WORKER] Démarrage du worker")
    logger.info(
        "[WORKER] Appel de WorkerJobRepository.claim_pending() : type=%s, limite=%s",
        JobType.DEMAND.name,
        settings.DEMAND_WORKER_BATCH_SIZE,
    )
    async with AsyncSessionLocal() as session:
        jobs = await WorkerJobRepository(session).claim_pending(JobType.DEMAND, settings.DEMAND_WORKER_BATCH_SIZE)
        logger.info(
            "[WORKER] Résultat reçu de WorkerJobRepository.claim_pending() : nombre=%s, ids=%s",
            len(jobs),
            [job.id for job in jobs],
        )
        for job in jobs:
            logger.info("[WORKER] Appel de _process_job() : job_id=%s", job.id)
            await _process_job(session, job)
    logger.info("[WORKER] Fin du worker")


if __name__ == "__main__":
    asyncio.run(main())
