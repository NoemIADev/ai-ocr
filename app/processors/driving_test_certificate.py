"""Processeur CEPC réutilisant les blocs multimodaux et la sortie structurée."""
from pydantic import ValidationError

from app.processors.base import BaseProcessor
from app.schemas.demand import AttachmentRef
from app.schemas.driving_test_certificate import DrivingTestCertificateAnalysis, DrivingTestCertificateResult
from app.services.driving_test_certificate_service import evaluate_certificate, paris_reference_date
from app.services.bedrock_service import BedrockService, InvalidBedrockResponseError
from app.services.prompt_loader import load_prompt
from app.services.s3_service import S3Service


class DrivingTestCertificateProcessor(BaseProcessor):
    prompt_name = 'certificat_permis_prompt'
    analysis_model = DrivingTestCertificateAnalysis

    def _validate_extraction(self, raw):
        try:
            # The CEPC contract requires data to be an object, never JSON text.
            return self.analysis_model.model_validate(raw)
        except ValidationError as exc:
            raise InvalidBedrockResponseError(
                'Réponse CEPC non conforme au contrat d’identification et extraction', raw_response=raw,
            ) from exc

    def process_blocks(self, bedrock, blocks, *, prompt=None, diagnostic=None, reference_date=None, rules=None) -> DrivingTestCertificateResult:
        # Import différé : le worker utilise aussi ce processeur avec ses blocs déjà préparés.
        from app.services.document_analysis_service import _analyse

        raw = _analyse(bedrock, blocks, prompt if prompt is not None else load_prompt(self.prompt_name),
                       self.analysis_model, diagnostic=diagnostic, validate_response=self._validate_extraction)
        if diagnostic is not None:
            diagnostic['stage'] = 'response_structure'
        extraction = self._validate_extraction(raw)
        if diagnostic is not None:
            diagnostic['stage'] = 'individual_compliance'
        try:
            return evaluate_certificate(extraction, reference_date or paris_reference_date(), rules)
        except Exception as exc:
            # Préserve l'extraction si le contrôle local échoue, sans faux verdict.
            exc.raw_response = extraction.model_dump(mode='json')
            raise

    def _process_files(self, files, bedrock_profile=None) -> DrivingTestCertificateResult:
        from app.services.document_analysis_service import _blocks_for_files

        bedrock = BedrockService(profile=bedrock_profile)
        blocks, _ = _blocks_for_files(files, bedrock)
        return self.process_blocks(bedrock, blocks)

    def process(self, contents: list[bytes], bedrock_profile=None) -> DrivingTestCertificateResult:
        return self._process_files([
            (AttachmentRef(ref=str(index), extention=''), content)
            for index, content in enumerate(contents)
        ], bedrock_profile)

    def process_from_s3(self, bucket, files, s3_profile=None, bedrock_profile=None) -> DrivingTestCertificateResult:
        s3 = S3Service(bucket=bucket, profile=s3_profile)
        return self._process_files([
            (AttachmentRef(ref=key, extention=extension), s3.download(key))
            for key, extension in files
        ], bedrock_profile)
