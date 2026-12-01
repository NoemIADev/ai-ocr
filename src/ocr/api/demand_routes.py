import logging

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from ocr.database import get_session
from ocr.logging_config import log_context
from ocr.models.worker_job import STATUS_LABELS
from ocr.repositories.worker_job_repository import WorkerJobRepository
from ocr.repositories.website_repository import WebsiteRepository
from ocr.services.demand_review_service import DemandPayload

router = APIRouter(prefix="/v1", tags=["demands"])
logger = logging.getLogger("ocr.api.demands")


class DemandCheckRequest(BaseModel):
    demand: DemandPayload
    webhookUrl: str | None = None


@router.post("/demands/check")
async def check_demand(
    payload: DemandCheckRequest,
    session: AsyncSession = Depends(get_session),
) -> JSONResponse:
    demand = payload.demand
    with log_context(demand_id=demand.id, website_id=demand.website):
        logger.info("[ROUTE] Appel de POST /v1/demands/check")
        logger.info("[ROUTE] Fonction appelée : check_demand()")
        logger.info(
            "[check_demand] Données reçues : demand_id=%s, website_id=%s, "
            "types de pièces jointes=%s, webhook configuré=%s",
            demand.id,
            demand.website,
            list(demand.attachments),
            "oui" if payload.webhookUrl else "non",
        )
        logger.info(
            "[check_demand] Appel de WebsiteRepository.find_by_id() : website_id=%s",
            demand.website,
        )
        website = await WebsiteRepository(session).find_by_id(demand.website)
        if not website:
            logger.error(
                "[ERROR][check_demand] WebsiteRepository.find_by_id() n'a retourné aucun site : website_id=%s",
                demand.website,
            )
            raise HTTPException(status_code=404, detail=f"Website not found: {demand.website}")
        logger.info(
            "[check_demand] Résultat reçu de WebsiteRepository.find_by_id() : website_id=%s, nom=%s",
            website.id,
            website.name,
        )

        logger.info(
            "[check_demand] Appel de WorkerJobRepository.create() : demand_id=%s, "
            "website_id=%s, pièces jointes=%s, webhook configuré=%s",
            demand.id,
            demand.website,
            len(demand.attachments),
            "oui" if payload.webhookUrl else "non",
        )
        job = await WorkerJobRepository(session).create(
            demand_id=demand.id,
            website_id=demand.website,
            webhook_url=payload.webhookUrl,
            payload=payload.model_dump(),
        )
        logger.info("[check_demand] Job créé avec l'ID : %s", job.id)
        logger.info(
            "[check_demand] Job mis à disposition du worker : job_id=%s, statut=%s",
            job.id,
            STATUS_LABELS[job.status],
        )

        data = {"jobId": job.id, "status": STATUS_LABELS[job.status]}
        logger.info("[check_demand] Valeur renvoyée à la route : %s", data)
        return JSONResponse({"status": "success", "code": 202, "data": data}, status_code=202)
