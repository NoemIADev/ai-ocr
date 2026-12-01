from datetime import date

from pydantic import ValidationError

from app.schemas.document_analysis import ANALYSIS_MODELS
from app.services.bedrock_service import InvalidBedrockResponseError

from app.services.prompt_loader import load_prompt
from ocr.processors.base import BaseProcessor
from ocr.services.bedrock_service import BedrockService


ProofOfAddressResult = ANALYSIS_MODELS["PROOF_OF_ADDRESS"]


class ProofOfAddressProcessor(BaseProcessor):
    # A proof-of-address response is a cohesive nested analysis; filtering its
    # top-level sections by default would silently discard useful OCR evidence.
    default_fields: list[str] = []

    @staticmethod
    def _validate(data: dict) -> ProofOfAddressResult:
        try:
            return ProofOfAddressResult.model_validate(data)
        except ValidationError as exc:
            raise InvalidBedrockResponseError(
                "Réponse JDD non conforme au contrat de sortie", raw_response=data,
            ) from exc

    @staticmethod
    def _prompt() -> str:
        return load_prompt("justificatif_domicile_system_prompt") + "\nDate de référence : " + date.today().isoformat()

    def process(
        self,
        contents: list[bytes],
        bedrock_profile: str | None = None,
    ) -> ProofOfAddressResult:
        data = BedrockService(profile=bedrock_profile).extract_with_prompt(
            contents,
            self._prompt(),
        )
        return self._validate(data)

    def process_from_s3(
        self,
        bucket: str,
        files: list[tuple[str, str]],
        s3_profile: str | None = None,
        bedrock_profile: str | None = None,
    ) -> ProofOfAddressResult:
        data = BedrockService(profile=bedrock_profile).extract_from_s3_with_prompt(
            bucket,
            files,
            self._prompt(),
        )
        return self._validate(data)
