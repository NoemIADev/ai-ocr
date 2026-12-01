from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, UploadFile
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from app.services.bedrock_service import InvalidBedrockResponseError, UnsupportedDocumentError
from app.api.auth import require_api_key
from app.database import get_session
from app.processors.base import BaseProcessor
from app.processors.driving_license import DrivingLicenseProcessor
from app.processors.driving_test_certificate import DrivingTestCertificateProcessor
from app.processors.identity_card import IdentityCardProcessor
from app.processors.proof_of_address import ProofOfAddressProcessor
from app.processors.vehicle_registration import VehicleRegistrationProcessor
from app.processors.vehicle_insurance import VehicleInsuranceProcessor
from app.repositories.file_repository import FileRepository

router = APIRouter(
    prefix="/v1",
    tags=["ocr"],
    dependencies=[Depends(require_api_key)],
)

_processors = {
    "identity_card": IdentityCardProcessor(),
    "vehicle_registration": VehicleRegistrationProcessor(),
    "driving_license": DrivingLicenseProcessor(),
    "driving_test_certificate": DrivingTestCertificateProcessor(),
    "proof_of_address": ProofOfAddressProcessor(),
    "vehicle_insurance": VehicleInsuranceProcessor(),
}

# TODO: remplacer ce registre statique par un service de classification capable
# de choisir automatiquement le processeur à partir du contenu du document.

def _get_processor(document_type: str) -> BaseProcessor:
    processor = _processors.get(document_type)
    if not processor:
        raise HTTPException(status_code=400, detail=f"Unknown document type: {document_type}")
    return processor


def _resolve_fields(fields: list[str], processor: BaseProcessor) -> list[str] | None:
    return fields or processor.default_fields or None


@router.post("/upload")
async def ocr_upload(
    document_type: Annotated[str, Query()],
    files: list[UploadFile],
    fields: Annotated[list[str] | None, Query()] = None,
) -> JSONResponse:
    # TODO: contrôler le type MIME, la taille, le nombre de pages et la taille
    # totale des fichiers avant de les transmettre au moteur OCR.
    if not files:
        raise HTTPException(status_code=400, detail="At least one file is required")

    processor = _get_processor(document_type)
    contents = [await f.read() for f in files]
    if any(not content for content in contents):
        raise HTTPException(status_code=400, detail="Uploaded files must not be empty")

    try:
        result = await run_in_threadpool(processor.process, contents)
    except UnsupportedDocumentError as exc:
        raise HTTPException(status_code=415, detail=str(exc)) from exc
    except InvalidBedrockResponseError as exc:
        raise HTTPException(status_code=502, detail={
            "message": str(exc), "rawResponse": exc.raw_response,
        } if exc.raw_response is not None else str(exc)) from exc
    return JSONResponse({"status": "success", "code": 200, "data": result.to_dict(_resolve_fields(fields or [], processor))})


@router.get("/files")
async def ocr_from_s3(
    s3_keys: Annotated[list[str], Query()],
    document_type: Annotated[str, Query()],
    fields: Annotated[list[str] | None, Query()] = None,
    session: AsyncSession = Depends(get_session),
) -> JSONResponse:
    # TODO: rendre document_type optionnel afin de laisser le classifieur détecter
    # automatiquement la nature de chaque document récupéré depuis S3.
    # TODO: retourner, en plus des données, la conformité et les avertissements.
    requested_keys = list(dict.fromkeys(s3_keys))
    repo = FileRepository(session)
    db_files = await repo.find_by_s3_keys(requested_keys)
    files_by_key = {file.s3_key: file for file in db_files}
    missing_keys = [key for key in requested_keys if key not in files_by_key]
    if missing_keys:
        raise HTTPException(status_code=404, detail={"message": "Files not found", "s3_keys": missing_keys})

    db_files = [files_by_key[key] for key in requested_keys]
    website_ids = {file.website_id for file in db_files}
    if len(website_ids) != 1:
        raise HTTPException(status_code=400, detail="All files must belong to the same website")

    first = db_files[0]
    if not first.website.s3_bucket:
        raise HTTPException(status_code=500, detail="The website S3 bucket is not configured")

    processor = _get_processor(document_type)
    try:
        result = await run_in_threadpool(
            processor.process_from_s3,
            bucket=first.website.s3_bucket,
            files=[(file.s3_key, file.extension) for file in db_files],
            s3_profile=first.website.s3_profile,
            bedrock_profile=first.website.bedrock_profile,
        )
    except UnsupportedDocumentError as exc:
        raise HTTPException(status_code=415, detail=str(exc)) from exc
    except InvalidBedrockResponseError as exc:
        raise HTTPException(status_code=502, detail={
            "message": str(exc), "rawResponse": exc.raw_response,
        } if exc.raw_response is not None else str(exc)) from exc
    return JSONResponse({"status": "success", "code": 200, "data": result.to_dict(_resolve_fields(fields or [], processor))})
