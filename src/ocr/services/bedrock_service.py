import json
import re

import boto3

from ocr.config.settings import settings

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
    return {"jpg": "jpeg", "jpeg": "jpeg", "png": "png", "gif": "gif", "webp": "webp", "pdf": "pdf"}.get(extension.lower().lstrip("."), "jpeg")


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


class BedrockService:
    def __init__(self, profile: str | None = None):
        session = boto3.Session(profile_name=profile) if profile else boto3.Session()
        self._client = session.client("bedrock-runtime")

    def extract(self, contents: list[bytes], fields: dict[str, str], document_name: str = "identity document") -> dict:
        image_blocks = [self._make_content_block(c, detect_media_type(c)) for c in contents]
        prompt = self._build_prompt(fields, document_name, image_count=len(contents))

        response = self._client.converse(
            modelId=settings.BEDROCK_MODEL_ID,
            messages=[{
                "role": "user",
                "content": [*image_blocks, {"text": prompt}],
            }],
        )

        raw = response["output"]["message"]["content"][0]["text"]
        return self._parse_json(raw, fields)

    def extract_from_s3(self, bucket: str, files: list[tuple[str, str]], fields: dict[str, str], document_name: str = "identity document") -> dict:
        image_blocks = [self._make_s3_content_block(bucket, key, ext) for key, ext in files]
        prompt = self._build_prompt(fields, document_name, image_count=len(files))

        response = self._client.converse(
            modelId=settings.BEDROCK_MODEL_ID,
            messages=[{
                "role": "user",
                "content": [*image_blocks, {"text": prompt}],
            }],
        )

        raw = response["output"]["message"]["content"][0]["text"]
        return self._parse_json(raw, fields)

    def extract_with_prompt(self, contents: list[bytes], prompt: str) -> dict:
        """Run a complete document-specific prompt and preserve its JSON output."""
        content_blocks = [
            self._make_content_block(content, detect_media_type(content))
            for content in contents
        ]
        return self._converse_for_json(content_blocks, prompt)

    def extract_from_s3_with_prompt(
        self,
        bucket: str,
        files: list[tuple[str, str]],
        prompt: str,
    ) -> dict:
        content_blocks = [
            self._make_s3_content_block(bucket, key, extension)
            for key, extension in files
        ]
        return self._converse_for_json(content_blocks, prompt)

    def _converse_for_json(self, content_blocks: list[dict], prompt: str) -> dict:
        response = self._client.converse(
            modelId=settings.BEDROCK_MODEL_ID,
            system=[{"text": prompt}],
            messages=[{
                "role": "user",
                "content": [
                    *content_blocks,
                    {
                        "text": (
                            "Analyse toutes les pages fournies comme un seul document "
                            "et retourne uniquement l'objet JSON demandé."
                        )
                    },
                ],
            }],
            inferenceConfig={"maxTokens": 8000},
        )
        raw = response["output"]["message"]["content"][0]["text"]
        return self._parse_json_object(raw)

    @staticmethod
    def _make_s3_content_block(bucket: str, key: str, extension: str) -> dict:
        fmt = _format_from_ext(extension)
        uri = f"s3://{bucket}/{key}"
        if fmt == "pdf":
            return {"document": {"format": "pdf", "name": key.rsplit("/", 1)[-1], "source": {"s3Location": {"uri": uri}}}}
        return {"image": {"format": fmt, "source": {"s3Location": {"uri": uri}}}}

    @staticmethod
    def _make_content_block(content: bytes, media_type: str) -> dict:
        fmt = _IMAGE_FORMATS.get(media_type.lower())
        if fmt:
            return {"image": {"format": fmt, "source": {"bytes": content}}}
        return {"document": {"format": "pdf", "name": "document", "source": {"bytes": content}}}

    @staticmethod
    def _build_prompt(fields: dict[str, str], document_name: str, image_count: int = 1) -> str:
        lines = "\n".join(f'- "{name}": {desc}' for name, desc in fields.items())
        images_desc = f"these {image_count} images" if image_count > 1 else "this image"
        return (
            f"Extract the following fields from {images_desc} of a French {document_name}. "
            "Return a JSON object with exactly these keys. "
            "Use null for fields that are absent or not legible. "
            "For boolean fields use true or false.\n\n"
            f"Fields:\n{lines}\n\n"
            "Return only valid JSON, no explanation."
        )

    @staticmethod
    def _parse_json(text: str, fields: dict[str, str]) -> dict:
        data = BedrockService._parse_json_object(text)
        return {k: data.get(k) for k in fields}

    @staticmethod
    def _parse_json_object(text: str) -> dict:
        text = text.strip()
        match = re.search(r"```(?:json)?\s*([\s\S]*?)\s*```", text)
        if match:
            text = match.group(1).strip()
        try:
            data = json.loads(text)
        except json.JSONDecodeError:
            data = {}
        return data if isinstance(data, dict) else {}
