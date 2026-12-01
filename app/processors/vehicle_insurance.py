"""Processeur OCR assurance : phases 1 et 2 exclusivement."""
from pydantic import ValidationError

from app.processors.base import BaseProcessor
from app.schemas.document_analysis import VehicleInsuranceAnalysis
from app.schemas.demand import AttachmentRef
from app.services.bedrock_service import BedrockService, InvalidBedrockResponseError
from app.services.document_analysis_service import _analyse, _blocks_for_files
from app.services.prompt_loader import load_prompt
from app.services.s3_service import S3Service


class VehicleInsuranceProcessor(BaseProcessor):
    def _process_files(self, files, bedrock_profile=None) -> VehicleInsuranceAnalysis:
        bedrock = BedrockService(profile=bedrock_profile)
        blocks, _ = _blocks_for_files(files, bedrock)
        raw = _analyse(bedrock, blocks, load_prompt('prompt_assurance_vehicule'),
                       VehicleInsuranceAnalysis)
        try:
            return VehicleInsuranceAnalysis.model_validate(raw)
        except ValidationError as exc:
            raise InvalidBedrockResponseError(
                'Réponse assurance non conforme au contrat de sortie', raw_response=raw,
            ) from exc

    def process(self, contents: list[bytes], bedrock_profile=None) -> VehicleInsuranceAnalysis:
        return self._process_files([
            (AttachmentRef(ref=str(index), extention=''), content)
            for index, content in enumerate(contents)
        ], bedrock_profile)

    def process_from_s3(self, bucket, files, s3_profile=None, bedrock_profile=None) -> VehicleInsuranceAnalysis:
        s3 = S3Service(bucket=bucket, profile=s3_profile)
        return self._process_files([
            (AttachmentRef(ref=key, extention=extension), s3.download(key))
            for key, extension in files
        ], bedrock_profile)
