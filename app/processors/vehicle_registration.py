from pydantic import Field, field_validator
from datetime import datetime

from app.processors.base import BaseProcessor, OcrResult
from app.services.bedrock_service import BedrockService

_FIELDS: dict[str, str] = {
    "registrationNumber": "Vehicle registration plate number (numéro d'immatriculation)",
    "ownerName": "Full name of the registered owner (titulaire)",
    "ownerAddress": "Full address of the registered owner",
    "brand": "Vehicle brand/make (D.1 marque, e.g. RENAULT, PEUGEOT)",
    "commercialName": "Commercial name of the vehicle (D.3, e.g. CLIO, 308)",
    "vehicleType": "Vehicle type code (D.2)",
    "vin": "Vehicle identification number (E, numéro de châssis/VIN)",
    "firstRegistrationDate": "Date of first registration (B) in DD/MM/YYYY format",
    "issueDate": "Date of issue of this certificate (I) in DD/MM/YYYY format",
    "fuelType": "Fuel type or energy source (P.3, e.g. ES, GO, EL, HY)",
    "powerKw": "Maximum net power in kW as integer (P.2)",
    "engineDisplacement": "Engine displacement in cm3 as integer (P.1)",
    "seats": "Number of seating places as integer (S.1)",
}


class VehicleRegistrationResult(OcrResult):
    documentType: str = "vehicle_registration"

    registrationNumber: str | None = Field(None, description="Registration plate number")
    ownerName: str | None = Field(None, description="Registered owner full name")
    ownerAddress: str | None = Field(None, description="Registered owner address")
    brand: str | None = Field(None, description="Vehicle brand/make")
    commercialName: str | None = Field(None, description="Commercial name")
    vehicleType: str | None = Field(None, description="Vehicle type code")
    vin: str | None = Field(None, description="Vehicle identification number")
    firstRegistrationDate: str | None = Field(None, description="First registration date")
    issueDate: str | None = Field(None, description="Certificate issue date")
    fuelType: str | None = Field(None, description="Fuel type")
    powerKw: int | None = Field(None, description="Max power in kW")
    engineDisplacement: int | None = Field(None, description="Engine displacement in cm3")
    seats: int | None = Field(None, description="Number of seats")

    @field_validator("firstRegistrationDate", "issueDate", mode="before")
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


class VehicleRegistrationProcessor(BaseProcessor):
    default_fields = [
        "registrationNumber", "ownerName", "ownerAddress",
        "brand", "commercialName", "vin",
        "firstRegistrationDate", "issueDate",
        "fuelType", "powerKw", "engineDisplacement", "seats",
    ]

    def process(self, contents: list[bytes], bedrock_profile: str | None = None) -> VehicleRegistrationResult:
        data = BedrockService(profile=bedrock_profile).extract(contents, _FIELDS, document_name="carte grise (certificat d'immatriculation)")
        return VehicleRegistrationResult(**data)

    def process_from_s3(self, bucket: str, files: list[tuple[str, str]], s3_profile: str | None = None, bedrock_profile: str | None = None) -> VehicleRegistrationResult:
        data = BedrockService(profile=bedrock_profile).extract_from_s3(bucket, files, _FIELDS, document_name="carte grise (certificat d'immatriculation)")
        return VehicleRegistrationResult(**data)
