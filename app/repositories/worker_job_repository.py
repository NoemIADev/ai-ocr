import logging
from datetime import datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.worker_job import WorkerJob, JobStatus, JobType

logger = logging.getLogger("app.repositories.worker_job")


class WorkerJobRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def create(
        self, *, demand_id: int, website_id: int, webhook_url: str | None, payload: dict[str, Any]
    ) -> WorkerJob:
        logger.info(
            "[WorkerJobRepository.create] Données reçues : demand_id=%s, website_id=%s, "
            "webhook configuré=%s, clés du payload=%s",
            demand_id,
            website_id,
            "oui" if webhook_url else "non",
            list(payload),
        )
        job = WorkerJob(
            demand_id=demand_id,
            website_id=website_id,
            webhook_url=webhook_url,
            payload=payload,
            type=int(JobType.DEMAND),
        )
        job.transition(JobStatus.PENDING)
        logger.info(
            "[WorkerJobRepository.create] Statut initial appliqué : %s",
            JobStatus.PENDING.name,
        )
        self.session.add(job)
        logger.info("[WorkerJobRepository.create] Appel de session.commit()")
        await self.session.commit()
        await self.session.refresh(job)
        logger.info(
            "[WorkerJobRepository.create] Valeur renvoyée à check_demand() : job_id=%s, statut=%s",
            job.id,
            JobStatus(job.status).name,
        )
        return job

    async def claim_pending(
        self, job_type: JobType, limit: int, *, random_order: bool = False
    ) -> list[WorkerJob]:
        logger.info(
            "[WorkerJobRepository.claim_pending] Recherche des jobs : "
            "type=%s, statut=%s, limite=%s, ordre=%s",
            job_type.name,
            JobStatus.PENDING.name,
            limit,
            "aléatoire" if random_order else "ancienneté",
        )
        order_by = func.rand() if random_order else WorkerJob.created_at
        result = await self.session.execute(
            select(WorkerJob)
            .where(WorkerJob.status == int(JobStatus.PENDING), WorkerJob.type == int(job_type))
            .order_by(order_by)
            .limit(limit)
            .with_for_update()
        )
        jobs = list(result.scalars().all())
        logger.info(
            "[WorkerJobRepository.claim_pending] Jobs récupérés : nombre=%s, ids=%s",
            len(jobs),
            [job.id for job in jobs],
        )
        for job in jobs:
            job.transition(JobStatus.PROCESSING)
            job.started_at = datetime.now()
            logger.info(
                "[WorkerJobRepository.claim_pending] Job préparé pour traitement : job_id=%s, statut=%s",
                job.id,
                JobStatus.PROCESSING.name,
            )
        await self.session.commit()
        logger.info(
            "[WorkerJobRepository.claim_pending] Valeur renvoyée au worker : %s job(s) "
            "(transition PROCESSING persistée sous verrou)",
            len(jobs),
        )
        return jobs

    async def mark_done(self, job: WorkerJob, result: dict[str, Any]) -> None:
        job.result = result
        job.finished_at = datetime.now()
        job.transition(JobStatus.DONE)
        await self.session.commit()

    async def mark_failed(self, job: WorkerJob, error: str) -> None:
        job.error = error
        job.finished_at = datetime.now()
        job.transition(JobStatus.FAILED)
        await self.session.commit()

    async def mark_webhook_failed(self, job: WorkerJob) -> None:
        new_status = (
            JobStatus.DONE_WEBHOOK_FAILED if job.status == JobStatus.DONE else JobStatus.FAILED_WEBHOOK_FAILED
        )
        job.transition(new_status)
        await self.session.commit()
