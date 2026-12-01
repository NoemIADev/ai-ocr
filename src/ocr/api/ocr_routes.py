from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, UploadFile
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession

from ocr.api.auth import require_api_key
from ocr.database import get_session
from ocr.processors.base import BaseProcessor
from ocr.processors.driving_license import DrivingLicenseProcessor
from ocr.processors.identity_card import IdentityCardProcessor
from ocr.processors.proof_of_address import ProofOfAddressProcessor
from ocr.processors.vehicle_registration import VehicleRegistrationProcessor
from ocr.repositories.file_repository import FileRepository

# router = APIRouter(prefix="/v1", tags=["ocr"], dependencies=[Depends(require_api_key)])
router = APIRouter(prefix="/v1", tags=["ocr"])

_processors = {
    "identity_card": IdentityCardProcessor(),
    "vehicle_registration": VehicleRegistrationProcessor(),
    "driving_license": DrivingLicenseProcessor(),
    "proof_of_address": ProofOfAddressProcessor(),
}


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
    fields: Annotated[list[str], Query()] = [],
) -> JSONResponse:
    processor = _get_processor(document_type)
    contents = [await f.read() for f in files]
    result = processor.process(contents)
    return JSONResponse({"status": "success", "code": 200, "data": result.to_dict(_resolve_fields(fields, processor))})


@router.get("/files")
async def ocr_from_s3(
    s3_keys: Annotated[list[str], Query()],
    document_type: Annotated[str, Query()],
    fields: Annotated[list[str], Query()] = [],
    session: AsyncSession = Depends(get_session),
) -> JSONResponse:
    repo = FileRepository(session)
    db_files = await repo.find_by_s3_keys(s3_keys)
    if not db_files:
        raise HTTPException(status_code=404, detail="Files not found")

    first = db_files[0]
    processor = _get_processor(document_type)
    result = processor.process_from_s3(
        bucket=first.website.s3_bucket,
        files=[(f.s3_key, f.extension) for f in db_files],
        s3_profile=first.website.s3_profile,
        bedrock_profile=first.website.bedrock_profile,
    )
    return JSONResponse({"status": "success", "code": 200, "data": result.to_dict(_resolve_fields(fields, processor))})
