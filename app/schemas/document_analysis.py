"""Contrats de sortie OCR : types uniquement, aucune décision métier Python."""
from typing import Any, Generic, Literal, TypeVar

from pydantic import BaseModel, ConfigDict, Field, create_model, model_validator

from app.schemas.phase3_review import Status

from app.schemas.cerfa_registration import CerfaRegistrationData
from app.schemas.vehicle_insurance import InsuranceData, InsuranceAnomaly, InsuranceUncertainty
from app.schemas.ffve import FFVEAnalysis

DocumentType = Literal[
    "IDENTITY_CARD", "PASSPORT", "DRIVING_LICENCE", "DRIVING_TEST_CERTIFICATE", "RESIDENCE_PERMIT",
    "VEHICLE_REGISTRATION", "VEHICLE_INSURANCE", "PROOF_OF_ADDRESS", "CERFA_REGISTRATION",
    "CERFA_MANDATE", "CERFA_TRANSFER", "TECHNICAL_INSPECTION", "HOSTING_CERTIFICATE", "FAMILY_RECORD_BOOK",
]


class DocumentRouting(BaseModel):
    """Traçabilité temporaire ; le rôle est à établir lors de la phase 3."""
    model_config = ConfigDict(extra="forbid", strict=True)
    attachmentId: str
    depositLabel: str
    expectedType: str | None
    detectedType: str | None = None
    misplaced: bool | None = None
    declaredRole: Literal["HOLDER", "HOST", "GUEST", "UNKNOWN"] | None = None
    resolvedRole: Literal["HOLDER", "HOST", "GUEST", "UNKNOWN"] = "UNKNOWN"
    roleStatus: Literal["TO_VERIFY"] = "TO_VERIFY"


class AnalysisCheck(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    code: str
    status: Status
    reason: str
    evidence: str
    pages: list[int] = Field(default_factory=list)


class ExtractedData(BaseModel):
    # Les données lisibles non prévues par un modèle ne sont jamais perdues.
    model_config = ConfigDict(extra="allow", strict=True)


class IdentityData(ExtractedData):
    firstname: str | None = None
    lastname: str | None = None
    idCardNumber: str | None = None
    birthday: str | None = None
    sex: str | None = None
    placeOfBirth: str | None = None
    address: str | None = None
    city: str | None = None
    postcode: str | None = None
    nationality: str | None = None
    maritalName: str | None = None
    issueDate: str | None = None
    expiryDate: str | None = None
    categories: list[dict[str, Any]] = Field(default_factory=list)
    normalizedData: dict[str, Any] = Field(default_factory=dict)
    detectedSides: list[str] = Field(default_factory=list)
    images: list[dict[str, Any]] = Field(default_factory=list)
    mrz: dict[str, Any] = Field(default_factory=dict)


class VehicleData(ExtractedData):
    registration_number: str | None = None
    vin: str | None = None
    crossed_out: bool | None = None
    seller_signature_present: bool | None = None
    sale_date: str | None = None
    sale_mention: str | None = None


class AddressData(ExtractedData):
    document_type: str | None = None
    issuer: str | None = None
    firstname: str | None = None
    lastname: str | None = None
    address: str | None = None
    issue_date: str | None = None
    additional_data: dict[str, Any] = Field(default_factory=dict)


class PersonData(ExtractedData):
    firstname: str | None = None
    lastname: str | None = None
    fullName: str | None = None
    company_name: str | None = None
    siret: str | None = None
    address: str | None = None


class MandateSignature(ExtractedData):
    date: str | None = None
    place: str | None = None
    signature_present: bool | None = None
    signature_location: str | None = None
    required_checkbox_present: bool | None = None
    required_checkbox_checked: bool | None = None


class MandateData(ExtractedData):
    cerfa_number: str | None = None
    mandant: PersonData
    mandataire: PersonData
    vehicle: VehicleData
    validation: MandateSignature


class TransferData(ExtractedData):
    cerfa_number: str | None = None
    vehicle: VehicleData
    seller: PersonData
    buyer: PersonData
    former_coholders: list[PersonData] = Field(default_factory=list)
    new_coholders: list[PersonData] = Field(default_factory=list)
    seller_signatures: list[dict[str, Any]] = Field(default_factory=list)
    buyer_signatures: list[dict[str, Any]] = Field(default_factory=list)
    sale_date: str | None = None


class InspectionData(ExtractedData):
    registrationNumber: str | None = None
    vin: str | None = None
    inspectionDate: str | None = None
    initialInspectionDate: str | None = None
    counterVisitDeadline: str | None = None
    resultCode: Literal["A", "S", "R", "UNKNOWN"] = "UNKNOWN"


class HostingData(ExtractedData):
    host: PersonData
    guest: PersonData
    address: str | None = None
    hosting_word: str | None = None
    signature_present: bool | None = None
    observations: list[dict[str, Any]] = Field(default_factory=list)


class FamilyData(ExtractedData):
    detectedSections: list[str] = Field(default_factory=list)
    pages: list[dict[str, Any]] = Field(default_factory=list)


DataT = TypeVar("DataT", bound=BaseModel)


class DocumentAnalysis(BaseModel, Generic[DataT]):
    # Les métadonnées imprévues du modèle ne font pas partie du contrat métier.
    model_config = ConfigDict(extra="ignore", strict=True)
    documentType: DocumentType
    status: Status
    # Limite temporairement désactivée : max_length=1000
    summary: str = Field(min_length=1, pattern=r"\S", description="Résumé court en français des contrôles et constats réels de cette pièce, y compris si elle est conforme ; expliquer les anomalies ou incertitudes sans inventer de vérification.")
    confidence: float = Field(ge=0, le=1, allow_inf_nan=False)
    data: DataT
    checks: list[AnalysisCheck]
    warnings: list[str]

    def to_dict(self, fields: list[str] | None = None) -> dict:
        result = self.model_dump(mode="json", exclude_unset=True)
        return result if not fields else {
            key: value for key, value in result.items() if key in fields or key == "documentType"
        }


class VehicleInsuranceAnalysis(DocumentAnalysis[InsuranceData]):
    documentType: Literal["VEHICLE_INSURANCE"]
    anomalies: list[InsuranceAnomaly]
    uncertainties: list[InsuranceUncertainty]

    @model_validator(mode="after")
    def validate_document_contract(self):
        allowed_codes = {
            "NOT_VEHICLE_INSURANCE", "INSURANCE_START_DATE_MISSING",
            "REGISTRATION_PLATE_MISSING", "UNREADABLE_DOCUMENT",
        }
        if any(check.code not in allowed_codes for check in self.checks):
            raise ValueError("Les contrôles assurance doivent porter sur le document seul")
        return self


ANALYSIS_MODELS = {
    **{category: DocumentAnalysis[IdentityData] for category in (
        "IDENTITY_CARD", "PASSPORT", "DRIVING_LICENCE", "RESIDENCE_PERMIT",
    )},
    "VEHICLE_REGISTRATION": DocumentAnalysis[VehicleData],
    "PROOF_OF_ADDRESS": DocumentAnalysis[AddressData],
    "CERFA_REGISTRATION": DocumentAnalysis[CerfaRegistrationData],
    "CERFA_MANDATE": DocumentAnalysis[MandateData],
    "CERFA_TRANSFER": DocumentAnalysis[TransferData],
    "TECHNICAL_INSPECTION": DocumentAnalysis[InspectionData],
    "HOSTING_CERTIFICATE": DocumentAnalysis[HostingData],
    "FAMILY_RECORD_BOOK": DocumentAnalysis[FamilyData],
}

# Le discriminant doit correspondre au schéma data demandé, pas à une autre
# catégorie de réponse. Ce contrôle porte sur le contrat, pas sur la conformité.
ANALYSIS_MODELS = {
    category: create_model(
        category + "Analysis", __base__=model, documentType=(Literal[category], ...),
    )
    for category, model in ANALYSIS_MODELS.items()
}
ANALYSIS_MODELS['FFVE_CERTIFICATE'] = FFVEAnalysis
ANALYSIS_MODELS['VEHICLE_INSURANCE'] = VehicleInsuranceAnalysis
