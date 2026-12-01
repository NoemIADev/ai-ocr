from pydantic import Field, field_validator
from datetime import datetime

from app.processors.base import BaseProcessor, OcrResult
from app.services.bedrock_service import BedrockService

_FIELDS: dict[str, str] = {
    "lastName": "Surname or family name (4b on French licenses)",
    "firstName": "Given name(s) (4c on French licenses)",
    "dateOfBirth": "Date of birth in DD/MM/YYYY format (3)",
    "placeOfBirth": "Place of birth (3)",
    "licenseNumber": "License number (5)",
    "issueDate": "Date of issue in DD/MM/YYYY format (4a)",
    "expiryDate": "Expiry date in DD/MM/YYYY format, null if no expiry",
    "issueAuthority": "Issuing authority (4c)",
    "categories": "List of driving categories as a JSON array of strings (e.g. [\"B\", \"A2\"])",
}


class DrivingLicenseResult(OcrResult):
    documentType: str = "driving_license"

    lastName: str | None = Field(None, description="Surname")
    firstName: str | None = Field(None, description="Given names")
    dateOfBirth: str | None = Field(None, description="Date of birth")
    placeOfBirth: str | None = Field(None, description="Place of birth")
    licenseNumber: str | None = Field(None, description="License number")
    issueDate: str | None = Field(None, description="Issue date")
    expiryDate: str | None = Field(None, description="Expiry date")
    issueAuthority: str | None = Field(None, description="Issuing authority")
    categories: list[str] = Field(default_factory=list, description="Driving categories")

    @field_validator("dateOfBirth", "issueDate", "expiryDate", mode="before")
    @classmethod
    def parse_date(cls, v: object) -> str | None:
        if not v:
            return None
        raw = str(v).strip()
        for fmt in ("%d %m %Y", "%d/%m/%Y", "%d.%m.%Y", "%d-%m-%Y"):
            try:
                return datetime.strptime(raw, fmt).date().isoformat()
            except ValueError:
                continue
        return raw

    @field_validator("categories", mode="before")
    @classmethod
    def parse_categories(cls, v: object) -> list[str]:
        if isinstance(v, list):
            return [str(c) for c in v]
        if isinstance(v, str):
            import json
            try:
                parsed = json.loads(v)
                if isinstance(parsed, list):
                    return [str(c) for c in parsed]
            except (json.JSONDecodeError, ValueError):
                pass
            return [c.strip() for c in v.split(",") if c.strip()]
        return []


class DrivingLicenseProcessor(BaseProcessor):
    default_fields = [
        "lastName", "firstName", "dateOfBirth", "placeOfBirth",
        "licenseNumber", "issueDate", "expiryDate", "issueAuthority", "categories",
    ]

    def process(self, contents: list[bytes], bedrock_profile: str | None = None) -> DrivingLicenseResult:
        data = BedrockService(profile=bedrock_profile).extract(contents, _FIELDS, document_name="permis de conduire")
        return DrivingLicenseResult(**data)

    def process_from_s3(self, bucket: str, files: list[tuple[str, str]], s3_profile: str | None = None, bedrock_profile: str | None = None) -> DrivingLicenseResult:
        data = BedrockService(profile=bedrock_profile).extract_from_s3(bucket, files, _FIELDS, document_name="permis de conduire")
        return DrivingLicenseResult(**data)
