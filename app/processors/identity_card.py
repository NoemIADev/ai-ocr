from datetime import datetime

from pydantic import Field, computed_field, field_validator

from app.processors.base import BaseProcessor, OcrResult
from app.services.bedrock_service import BedrockService

_FIELDS: dict[str, str] = {
    "idCardNumber": "Unique identity card or document number",
    "lastname": "Surname or family name (NOM on French cards, at birth)",
    "firstname": "All given names (PRÉNOMS)",
    "sex": "Sex as single letter: M or F",
    "birthday": "Date of birth in DD/MM/YYYY format",
    "placeOfBirth": "Place of birth",
    "heightCm": "Height as integer in cm. On French ID cards it is printed in meters next to 'Taille' (e.g. '1,70 m' or '1.70m' → 170). The value always starts with '1,' or '1.' — if a watermark or print artifact obscures part of the number, infer the full metric value accordingly.",
    "address": "Full address as printed (street, lieu-dit, hamlet, or any address form)",
    "city": "City or commune name extracted from the address",
    "postcode": "Full 5-digit French postcode if explicitly present in the address (e.g. 67400, 34070). A 2 or 3-digit number in parentheses after the city name is NOT a postcode — return null in that case.",
    "departmentCode": "French department code. On old cards it appears in parentheses after the city name, e.g. 'ILLKIRCH (67)' → '67', 'AJACCIO (2A)' → '2A'. On newer cards derive it from the first 2 digits of the postcode. Return null if not determinable.",
    "expiryDate": "Expiry date in DD/MM/YYYY format",
    "issueDate": "Issue date in DD/MM/YYYY format",
    "maritalName": "Married name or spouse name (NOM D'USAGE), null if absent",
    # "issuingAuthority": "Code or abbreviation of the official issuing authority printed on the card (not from the MRZ lines at the bottom). Return null if not visible — modern French CNI (post-2021) often do not show this.",
    # "authorityFullName": "Full name of the issuing authority printed on the card (not from the MRZ). Return null if not visible.",
    "nationality": "Nationality. On old French CNI it is printed in the top right corner next to 'Nationalité'; on new CNI it appears next to 'NATIONALITÉ'. Return the value as found.",
    # "hasHolderSignature": "true if any handwritten signature or personal mark from the card holder is visible anywhere on the card",
    # "hasAuthoritySignature": "true if an official stamp, seal or signature from a government authority is visible on the card",
}


class IdentityCardResult(OcrResult):
    documentType: str = "identity_card"

    idCardNumber: str | None = Field(None, description="Unique identity card number")
    lastname: str | None = Field(None, description="Lastname at birth")
    firstname: str | None = Field(None, description="All given names")
    sex: str | None = Field(None, pattern=r"^[MF]$", description="M or F")
    birthday: str | None = Field(None, description="Date of birth (DD/MM/YYYY)")
    placeOfBirth: str | None = Field(None, description="Place of birth")
    heightCm: int | None = Field(None, description="Height in cm")
    address: str | None = Field(None, description="Full address")
    city: str | None = Field(None, description="City extracted from address")
    postcode: str | None = Field(None, description="French postcode")
    departmentCode: str | None = Field(None, description="French department code (e.g. 34, 2A, 971)")
    expiryDate: str | None = Field(None, description="Expiry date (DD/MM/YYYY)")
    issueDate: str | None = Field(None, description="Issue date (DD/MM/YYYY)")
    maritalName: str | None = Field(None, description="Married or spouse name")
    # issuingAuthority: str | None = Field(None, description="Authority that issued the card")
    # authorityFullName: str | None = Field(None, description="Full name of the issuing authority")
    nationality: str | None = Field(None, description="Nationality of the holder")
    # hasHolderSignature: bool | None = Field(None, description="Holder signature detected")
    # hasAuthoritySignature: bool | None = Field(None, description="Authority signature detected")

    @computed_field
    @property
    def initials(self) -> str | None:
        if not self.lastname or not self.firstname:
            return None
        return f"{self.lastname[0].upper()}{self.firstname[0].upper()}"

    @field_validator("birthday", "expiryDate", "issueDate", mode="before")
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

    @field_validator("heightCm", mode="before")
    @classmethod
    def parse_height(cls, v: object) -> int | None:
        if v is None:
            return None
        if isinstance(v, int):
            return v
        raw = str(v).replace(",", ".").replace(" ", "").lower().replace("m", "").replace("cm", "")
        try:
            value = float(raw)
        except ValueError:
            return None
        cm = int(value * 100) if value < 10 else int(value)
        return cm if 100 <= cm <= 250 else None


class IdentityCardProcessor(BaseProcessor):
    default_fields = [
        "idCardNumber", "lastname", "firstname", "sex",
        "birthday", "placeOfBirth", "heightCm", "address", "city",
        "postcode", "departmentCode", "expiryDate", "issueDate", "maritalName",
        # "issuingAuthority", "authorityFullName",
        "nationality", "initials",
        # "hasHolderSignature", "hasAuthoritySignature",
    ]

    def process(self, contents: list[bytes], bedrock_profile: str | None = None) -> IdentityCardResult:
        data = BedrockService(profile=bedrock_profile).extract(contents, _FIELDS, document_name="carte nationale d'identité")
        return IdentityCardResult(**data)

    def process_from_s3(self, bucket: str, files: list[tuple[str, str]], s3_profile: str | None = None, bedrock_profile: str | None = None) -> IdentityCardResult:
        data = BedrockService(profile=bedrock_profile).extract_from_s3(bucket, files, _FIELDS, document_name="carte nationale d'identité")
        return IdentityCardResult(**data)
