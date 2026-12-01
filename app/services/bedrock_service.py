import io
import json
import logging
import os
import random
import re
import time
from typing import Any, Callable

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError, ReadTimeoutError
from PIL import Image, UnidentifiedImageError
from pydantic import ValidationError

from app.schemas.ffve import FFVEContractError
from app.services.image_preprocessor import ImagePreprocessor, PreprocessingResult
from app.services.prompt_loader import load_prompt
from app.services.s3_service import S3Service

logger = logging.getLogger(__name__)


_IMAGE_FORMATS = {
    "image/jpeg": "jpeg",
    "image/jpg": "jpeg",
    "image/png": "png",
    "image/gif": "gif",
    "image/webp": "webp",
}


def _format_from_ext(extension: str | None) -> str:
    if not extension:
        return "jpeg"
    return {
        "jpg": "jpeg",
        "jpeg": "jpeg",
        "png": "png",
        "gif": "gif",
        "webp": "webp",
        "pdf": "pdf",
    }.get(extension.lower().lstrip("."), "jpeg")


def detect_media_type(content: bytes) -> str:
    if content[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if content[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if content[:4] == b"%PDF":
        return "application/pdf"
    if content[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif"
    if content[:4] == b"RIFF" and content[8:12] == b"WEBP":
        return "image/webp"
    return "image/jpeg"


class BedrockServiceError(RuntimeError):
    """Erreur générale pendant une analyse Bedrock."""


class UnsupportedDocumentError(BedrockServiceError):
    """Le fichier fourni ne peut pas être traité comme une image."""


class InvalidBedrockResponseError(BedrockServiceError):
    """Bedrock n'a pas retourné le résultat structuré attendu."""

    def __init__(self, message: str, *, raw_response: Any = None):
        super().__init__(message)
        self.raw_response = raw_response


class BedrockService:
    _RETRIABLE_ERROR_CODES = {
        "InternalServerException",
        "ModelErrorException",
        "ModelNotReadyException",
        "ServiceUnavailableException",
        "ThrottlingException",
    }

    def __init__(
        self,
        model_id: str | None = None,
        *,
        profile: str | None = None,
        client: Any | None = None,
        image_preprocessor: ImagePreprocessor | None = None,
    ) -> None:
        # Le serveur fournit les credentials et la région via la chaîne boto3.
        if client is None:
            session = boto3.Session(profile_name=profile) if profile else boto3.Session()
            read_timeout = max(1, int(os.getenv("BEDROCK_READ_TIMEOUT", "300")))
            client = session.client(
                "bedrock-runtime",
                config=Config(read_timeout=read_timeout),
            )

        self.client = client
        self.model_id = model_id or os.getenv("BEDROCK_MODEL_ID")
        self.image_preprocessor = image_preprocessor or ImagePreprocessor()

        if not self.model_id:
            raise BedrockServiceError(
                "BEDROCK_MODEL_ID must be configured on the server "
                "or passed to BedrockService"
            )

    def converse(
        self, *, validator: Callable[[dict[str, Any]], Any] | None = None,
        validation_stage: str = "response", **kwargs: Any,
    ) -> dict[str, Any]:
        """Return the raw response, retrying an invalid result once when opted in.

        The validator owns extraction, normalization and response-contract checks.
        Its return value is ignored. Network retries have a separate budget for
        each generation; validator options are never sent to the AWS client.
        """
        if validator is None:
            return self._converse_with_network_retries(**kwargs)

        retry_cause = None
        validation_retry_index = None
        for generation in range(2):
            try:
                response = self._converse_with_network_retries(**kwargs)
            except Exception as exc:
                if generation and validation_retry_index is not None:
                    from app.services.metrics_service import metrics_service
                    metrics_service.mark_retry(validation_retry_index, False)
                if generation:
                    logger.warning(
                        "Relance réponse Bedrock : étape=%s, cause=%s, issue=request_failed",
                        validation_stage, type(exc).__name__,
                    )
                raise
            try:
                validator(response)
            except (InvalidBedrockResponseError, ValidationError,
                    json.JSONDecodeError, FFVEContractError) as exc:
                from app.services.metrics_service import metrics_service
                metrics_service.mark_validation(False)
                metrics_service.record_error(type(exc).__name__, category="response_validation")
                if generation and validation_retry_index is not None:
                    metrics_service.mark_retry(validation_retry_index, False)
                validation_error = exc if isinstance(exc, ValidationError) else exc.__cause__
                if isinstance(validation_error, ValidationError):
                    cause = "; ".join(
                        ".".join(map(str, error["loc"])) + ": " + error["type"]
                        for error in validation_error.errors(include_input=False, include_context=False)
                    )
                else:
                    cause = type(exc).__name__
                summary_length, summary_max_length = self._summary_validation_details(
                    response, kwargs.get('toolConfig') or {}, validation_error,
                )
                logger.warning(
                    "Relance réponse Bedrock : étape=%s, cause=%s, issue=%s, "
                    "summary_length=%s, summary_maxLength=%s",
                    validation_stage, cause, "invalid_response" if generation else "retrying",
                    summary_length, summary_max_length,
                )
                self._log_rejected_response(response, validation_stage, generation + 1)
                if generation:
                    raise
                retry_cause = cause
                if generation == 0:
                    validation_retry_index = metrics_service.record_retry(cause=cause)
            except Exception as exc:
                if generation:
                    logger.warning(
                        "Relance réponse Bedrock : étape=%s, cause=%s, issue=failed",
                        validation_stage, type(exc).__name__,
                    )
                raise
            else:
                from app.services.metrics_service import metrics_service
                metrics_service.mark_validation(True)
                if generation:
                    metrics_service.mark_retry(validation_retry_index, True)
                    logger.info(
                        "Relance réponse Bedrock : étape=%s, cause=%s, issue=success",
                        validation_stage, retry_cause,
                    )
                return response

        raise AssertionError("Boucle de validation Bedrock terminée sans résultat")

    @staticmethod
    def _log_rejected_response(response, stage, attempt):
        # Deferred import: the phase-3 service also imports BedrockService.
        from app.services.phase3_review_service import display_safe

        def without_reasoning(value):
            if isinstance(value, dict):
                return {key: without_reasoning(item) for key, item in value.items()
                        if key != 'reasoningContent'}
            if isinstance(value, list):
                return [without_reasoning(item) for item in value
                        if not isinstance(item, dict) or set(item) != {'reasoningContent'}]
            return value

        logger.warning(
            "Réponse Bedrock rejetée : étape=%s, tentative=%s/2, réponse=%s",
            stage, attempt, json.dumps(display_safe(without_reasoning(response)),
                                       ensure_ascii=False, default=lambda value: f'<{type(value).__name__}>'),
        )

    def _summary_validation_details(self, response, tool_config, validation_error):
        """Log lengths and constraints only, never the OCR text itself."""
        summary_length = None
        summary_max_length = None
        try:
            raw = self.extract_tool_input(response)
        except InvalidBedrockResponseError:
            raw = {}
        if isinstance(raw.get('summary'), str):
            summary_length = len(raw['summary'])
        for tool in tool_config.get('tools', []):
            spec = tool.get('toolSpec', {})
            if spec.get('name') == 'document_analysis':
                schema = spec.get('inputSchema', {}).get('json', {})
                summary_max_length = schema.get('properties', {}).get('summary', {}).get('maxLength')
                break
        if isinstance(validation_error, ValidationError):
            for error in validation_error.errors(include_input=True, include_context=True):
                if error['loc'] == ('summary',):
                    if isinstance(error.get('input'), str):
                        summary_length = len(error['input'])
                    # The constraint from the actual validator takes precedence.
                    summary_max_length = error.get('ctx', {}).get('max_length', summary_max_length)
        return summary_length, summary_max_length

    def _converse_with_network_retries(self, **kwargs: Any) -> dict[str, Any]:
        """Appelle Converse et absorbe les pannes transitoires après les retries AWS."""
        max_attempts = max(1, int(os.getenv("BEDROCK_CONVERSE_MAX_ATTEMPTS", "3")))
        base_delay = max(0.0, float(os.getenv("BEDROCK_RETRY_BASE_DELAY", "1")))
        retry_indexes = []

        for attempt in range(1, max_attempts + 1):
            started = time.perf_counter()
            try:
                response = self.client.converse(**kwargs)
                from app.services.metrics_service import metrics_service
                metrics_service.record_usage(
                    response, model_id=kwargs.get("modelId") or self.model_id,
                    duration_seconds=time.perf_counter() - started,
                )
                for retry_index in retry_indexes:
                    metrics_service.mark_retry(retry_index, True)
                return response
            except ReadTimeoutError as exc:
                from app.services.metrics_service import metrics_service
                metrics_service.record_usage({}, model_id=kwargs.get("modelId") or self.model_id,
                                             duration_seconds=time.perf_counter() - started)
                metrics_service.record_error(exc, attempt=attempt, category="bedrock")
                if attempt == max_attempts:
                    raise

                retry_indexes.append(metrics_service.record_retry(cause=type(exc).__name__))

                delay = base_delay * (2 ** (attempt - 1))
                delay += random.uniform(0, base_delay)
                logger.warning(
                    "Timeout Bedrock (tentative %s/%s), nouvel essai dans %.2f s",
                    attempt,
                    max_attempts,
                    delay,
                )
                time.sleep(delay)
            except ClientError as exc:
                from app.services.metrics_service import metrics_service
                metrics_service.record_usage({}, model_id=kwargs.get("modelId") or self.model_id,
                                             duration_seconds=time.perf_counter() - started)
                metrics_service.record_error(exc, attempt=attempt, category="bedrock")
                error = exc.response.get("Error", {})
                error_code = error.get("Code", "Unknown")
                if error_code not in self._RETRIABLE_ERROR_CODES or attempt == max_attempts:
                    raise

                retry_indexes.append(metrics_service.record_retry(cause=error_code))

                delay = base_delay * (2 ** (attempt - 1))
                delay += random.uniform(0, base_delay)
                logger.warning(
                    "Erreur Bedrock transitoire %s (tentative %s/%s), "
                    "nouvel essai dans %.2f s",
                    error_code,
                    attempt,
                    max_attempts,
                    delay,
                )
                time.sleep(delay)
            except Exception as exc:
                from app.services.metrics_service import metrics_service
                metrics_service.record_usage({}, model_id=kwargs.get("modelId") or self.model_id,
                                             duration_seconds=time.perf_counter() - started)
                metrics_service.record_error(exc, attempt=attempt, category="bedrock")
                raise

        raise AssertionError("Boucle de retry Bedrock terminée sans résultat")

    def analyse_carte_grise(self, image: Image.Image) -> dict[str, Any]:
        """Analyse une image déjà chargée avec le prompt carte grise."""
        report = self.image_preprocessor.preprocess_with_report(image)
        return self._analyse_preprocessed(report, "carte_grise_system_prompt")

    def extract(
        self,
        contents: list[bytes],
        fields: dict[str, str],
        document_name: str = "identity document",
    ) -> dict[str, Any]:
        blocks = [self._make_content_block(content, detect_media_type(content)) for content in contents]
        prompt = self._build_prompt(fields, document_name, image_count=len(contents))
        response = self.converse(
            modelId=self.model_id,
            messages=[{"role": "user", "content": [*blocks, {"text": prompt}]}],
        )
        raw = response["output"]["message"]["content"][0]["text"]
        return self._parse_json(raw, fields)

    def extract_from_s3(
        self,
        bucket: str,
        files: list[tuple[str, str]],
        fields: dict[str, str],
        document_name: str = "identity document",
    ) -> dict[str, Any]:
        blocks = [self._make_s3_content_block(bucket, key, ext) for key, ext in files]
        prompt = self._build_prompt(fields, document_name, image_count=len(files))
        response = self.converse(
            modelId=self.model_id,
            messages=[{"role": "user", "content": [*blocks, {"text": prompt}]}],
        )
        raw = response["output"]["message"]["content"][0]["text"]
        return self._parse_json(raw, fields)

    def extract_with_prompt(self, contents: list[bytes], prompt: str) -> dict[str, Any]:
        blocks = [self._make_content_block(content, detect_media_type(content)) for content in contents]
        return self._converse_for_json(blocks, prompt)

    def extract_from_s3_with_prompt(
        self,
        bucket: str,
        files: list[tuple[str, str]],
        prompt: str,
    ) -> dict[str, Any]:
        blocks = [self._make_s3_content_block(bucket, key, ext) for key, ext in files]
        return self._converse_for_json(blocks, prompt)

    def _converse_for_json(self, blocks: list[dict[str, Any]], prompt: str, *, diagnostic: dict | None = None) -> dict[str, Any]:
        if diagnostic is not None:
            diagnostic["stage"] = "analysis_request"
        response = self.converse(
            modelId=self.model_id,
            system=[{"text": prompt}],
            messages=[{
                "role": "user",
                "content": [
                    *blocks,
                    {"text": "Analyse toutes les pages comme un seul document et retourne uniquement l'objet JSON demandé."},
                ],
            }],
            inferenceConfig={"maxTokens": 8000},
        )
        if diagnostic is not None:
            diagnostic['stage'] = 'analysis_response'
            diagnostic['stopReason'] = response.get('stopReason')
        try:
            content = response["output"]["message"]["content"]
        except (KeyError, TypeError) as exc:
            raise InvalidBedrockResponseError(
                'Réponse Bedrock mal formée : output.message.content absent'
            ) from exc
        if not isinstance(content, list) or any(not isinstance(block, dict) for block in content):
            raise InvalidBedrockResponseError('Réponse Bedrock mal formée : liste de blocs attendue')
        block_types = [sorted(block) for block in content]
        if diagnostic is not None:
            diagnostic['responseBlockTypes'] = block_types
        # Le premier bloc peut contenir des métadonnées ou du raisonnement.
        # Ne conserver que le texte de la réponse, jamais ces autres contenus.
        texts = [block['text'] for block in content if isinstance(block.get('text'), str)]
        if not texts:
            raise InvalidBedrockResponseError(
                f'Réponse Bedrock sans bloc texte ; types de blocs : {block_types}'
            )
        result = self._parse_json_object(''.join(texts))
        if diagnostic is not None and not result:
            raise InvalidBedrockResponseError('Réponse Bedrock vide ou JSON objet invalide')
        return result

    @staticmethod
    def _make_s3_content_block(bucket: str, key: str, extension: str) -> dict[str, Any]:
        fmt = _format_from_ext(extension)
        uri = f"s3://{bucket}/{key}"
        if fmt == "pdf":
            return {"document": {"format": "pdf", "name": key.rsplit("/", 1)[-1], "source": {"s3Location": {"uri": uri}}}}
        return {"image": {"format": fmt, "source": {"s3Location": {"uri": uri}}}}

    @staticmethod
    def _make_content_block(content: bytes, media_type: str) -> dict[str, Any]:
        fmt = _IMAGE_FORMATS.get(media_type.lower())
        if fmt:
            return {"image": {"format": fmt, "source": {"bytes": content}}}
        return {"document": {"format": "pdf", "name": "document", "source": {"bytes": content}}}

    @staticmethod
    def _build_prompt(fields: dict[str, str], document_name: str, image_count: int = 1) -> str:
        lines = "\n".join(f'- "{name}": {description}' for name, description in fields.items())
        subject = f"these {image_count} images" if image_count > 1 else "this image"
        return (
            f"Extract the following fields from {subject} of a French {document_name}. "
            "Return a JSON object with exactly these keys. Use null for absent or illegible fields. "
            f"For boolean fields use true or false.\n\nFields:\n{lines}\n\nReturn only valid JSON, no explanation."
        )

    @staticmethod
    def _parse_json(text: str, fields: dict[str, str]) -> dict[str, Any]:
        data = BedrockService._parse_json_object(text)
        return {key: data.get(key) for key in fields}

    @staticmethod
    def _parse_json_object(text: str) -> dict[str, Any]:
        candidate = text.strip()
        match = re.search(r"```(?:json)?\s*([\s\S]*?)\s*```", candidate)
        if match:
            candidate = match.group(1).strip()
        try:
            data = json.loads(candidate)
        except json.JSONDecodeError:
            return {}
        return data if isinstance(data, dict) else {}

    def analyse_carte_grise_from_s3(
        self,
        s3: S3Service,
        s3_key: str,
    ) -> dict[str, Any]:
        """Télécharge puis analyse une carte grise stockée dans S3."""
        content = s3.download(s3_key)
        image = self._open_image(content)
        result = self.analyse_carte_grise(image)
        result["source"] = {"s3Key": s3_key}
        return result

    def analyse_from_s3(
        self,
        s3: S3Service,
        s3_key: str,
        *,
        prompt_name: str,
        response_model: type[Any] | None = None,
    ) -> dict[str, Any]:
        """Analyse une image S3 avec le prompt spécialisé demandé."""
        content = s3.download(s3_key)
        image = self._open_image(content)
        report = self.image_preprocessor.preprocess_with_report(image)
        result = self._analyse_preprocessed(report, prompt_name, response_model=response_model)
        result["source"] = {"s3Key": s3_key}
        return result

    def _analyse_preprocessed(
        self,
        report: PreprocessingResult,
        prompt_name: str,
        *,
        response_model: type[Any] | None = None,
    ) -> dict[str, Any]:
        prompt = load_prompt(prompt_name)
        quality = {
            "blurScore": report.quality.blur_score,
            "brightness": report.quality.brightness,
            "contrast": report.quality.contrast,
            "readable": report.quality.readable,
            "warnings": list(report.quality.warnings),
            "documentDetected": report.document_detected,
        }
        original_bytes = self.image_to_jpeg_bytes(report.original)
        processed_bytes = self.image_to_jpeg_bytes(report.processed)
        logger.info(
            "Images préparées pour Bedrock : original=%s octets, "
            "prétraitée=%s octets",
            len(original_bytes),
            len(processed_bytes),
        )

        # L'original sert à la conformité, la version traitée facilite l'extraction.
        response = self.converse(
            modelId=self.model_id,
            system=[{"text": prompt}],
            messages=[
                {
                    "role": "user",
                    "content": [
                        {
                            "image": {
                                "format": "jpeg",
                                "source": {
                                    "bytes": original_bytes,
                                },
                            }
                        },
                        {
                            "image": {
                                "format": "jpeg",
                                "source": {
                                    "bytes": processed_bytes,
                                },
                            }
                        },
                        {
                            "text": (
                                "La première image est l'original pour contrôler "
                                "la conformité. La seconde est optimisée pour l'OCR. "
                                f"Mesures de qualité : {quality}. "
                                "Analyse le document et utilise obligatoirement "
                                "l'outil document_analysis."
                            )
                        },
                    ],
                }
            ],
            toolConfig=self._tool_config(response_model),
            inferenceConfig={"maxTokens": 3000},
        )

        result = self.extract_tool_input(response)
        result["imageQuality"] = quality
        return result

    @staticmethod
    def extract_tool_input(response: dict[str, Any]) -> dict[str, Any]:
        try:
            blocks = response["output"]["message"]["content"]
        except (KeyError, TypeError) as exc:
            raise InvalidBedrockResponseError(
                "Malformed response returned by Bedrock"
            ) from exc

        if not isinstance(blocks, list) or any(not isinstance(block, dict) for block in blocks):
            raise InvalidBedrockResponseError("Malformed document_analysis content blocks")
        for block in blocks:
            tool_use = block.get("toolUse")
            if (
                isinstance(tool_use, dict)
                and tool_use.get("name") == "document_analysis"
                and isinstance(tool_use.get("input"), dict)
            ):
                result = tool_use["input"]
                # Certains modèles ajoutent une ou plusieurs enveloppes à
                # l'intérieur du toolUse Bedrock.
                while (
                    len(result) == 1
                    and next(iter(result)) in {"input", "document_analysis"}
                    and isinstance(result[next(iter(result))], dict)
                ):
                    unwrap_key = next(iter(result))
                    result = result[unwrap_key]
                return result

        raise InvalidBedrockResponseError(
            "Bedrock response does not contain document_analysis toolUse"
        )

    def image_to_jpeg_bytes(self, image: Image.Image) -> bytes:
        return self.image_preprocessor.to_bounded_jpeg_bytes(image)

    @staticmethod
    def _open_image(content: bytes) -> Image.Image:
        if not content:
            raise UnsupportedDocumentError("The S3 file is empty")

        try:
            image = Image.open(io.BytesIO(content))
            image.load()
            return image
        except (UnidentifiedImageError, OSError) as exc:
            raise UnsupportedDocumentError(
                "The S3 file is not a supported image"
            ) from exc

    @staticmethod
    def _tool_config(response_model: type[Any] | None = None) -> dict[str, Any]:
        # Schéma commun : les champs extraits restent propres à chaque document.
        if response_model is not None:
            schema = response_model.model_json_schema()
        else:
            schema = {
                "type": "object",
                "properties": {
                    "documentType": {"type": "string"},
                    "confidence": {"type": "number", "minimum": 0, "maximum": 1},
                    "isConform": {"type": "boolean"},
                    "nonConformities": {"type": "array", "items": {"type": "string"}},
                    "missingFields": {"type": "array", "items": {"type": "string"}},
                    "extractedData": {"type": "object", "additionalProperties": True},
                },
                "required": [
                    "documentType", "confidence", "isConform",
                    "nonConformities", "missingFields", "extractedData",
                ],
            }
        return {
            "tools": [
                {
                    "toolSpec": {
                        "name": "document_analysis",
                        "description": (
                            "Return the document classification, compliance "
                            "assessment and extracted information."
                        ),
                        "inputSchema": {"json": schema},
                    }
                }
            ],
            "toolChoice": {"auto": {}},
        }
##ddddddddddsss
