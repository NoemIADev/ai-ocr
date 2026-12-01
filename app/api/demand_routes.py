from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.auth import require_api_key
from app.database import get_session
from app.models.worker_job import STATUS_LABELS
from app.repositories.worker_job_repository import WorkerJobRepository
from app.repositories.website_repository import WebsiteRepository
from app.schemas.demand import DemandPayload

router = APIRouter(
    prefix="/v1",
    tags=["demands"],
    # dependencies=[Depends(require_api_key)],
)

# TODO: enrichir la demande avec les contrôles de conformité attendus, le type
# de document recherché et la liste des champs que le client veut extraire.
class DemandCheckRequest(BaseModel):
    demand: DemandPayload
    webhookUrl: str | None = None

@router.get("/test")
def test():
    # TODO: supprimer cette route de développement avant la mise en production.
    return {"message": "coucou"}

@router.post("/demands/check")
async def check_demand(
    payload: DemandCheckRequest,
    session: AsyncSession = Depends(get_session),
) -> JSONResponse:
    # TODO: vérifier que les fichiers de la demande existent, appartiennent au
    # site demandé et sont accessibles dans le bucket S3 avant de créer le job.
    demand = payload.demand
    website = await WebsiteRepository(session).find_by_id(demand.website)
    if not website:
        raise HTTPException(status_code=404, detail=f"Website not found: {demand.website}")
    if not website.s3_bucket:
        raise HTTPException(status_code=500, detail="The website S3 bucket is not configured")

    job = await WorkerJobRepository(session).create(
        demand_id=demand.id,
        website_id=demand.website,
        webhook_url=payload.webhookUrl,
        payload=payload.model_dump(),
    )

    data = {"jobId": job.id, "status": STATUS_LABELS[job.status]}
    return JSONResponse({"status": "success", "code": 202, "data": data}, status_code=202)
