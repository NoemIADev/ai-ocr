from abc import ABC, abstractmethod

from pydantic import BaseModel


class OcrResult(BaseModel):
    documentType: str

    def to_dict(self, fields: list[str] | None = None) -> dict:
        data = self.model_dump()
        if not fields:
            return data
        return {k: v for k, v in data.items() if k in fields or k == "documentType"}


class BaseProcessor(ABC):
    default_fields: list[str] = []

    @abstractmethod
    def process(self, contents: list[bytes], bedrock_profile: str | None = None) -> OcrResult:
        ...

    @abstractmethod
    def process_from_s3(self, bucket: str, files: list[tuple[str, str]], s3_profile: str | None = None, bedrock_profile: str | None = None) -> OcrResult:
        ...
