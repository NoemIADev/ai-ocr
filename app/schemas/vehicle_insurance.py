"""Extraction assurance et anomalies du document seul, sans conformité dossier."""
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class InsuranceField(BaseModel):
    model_config = ConfigDict(extra='allow', strict=True)


class InsuranceDate(InsuranceField):
    raw: str | None
    normalized: str | None = Field(pattern=r'^\d{4}-\d{2}-\d{2}$')


class InsurancePerson(InsuranceField):
    role: str | None
    fullName: str | None
    address: str | None
    page: int | None = Field(ge=1)


class InsuredVehicle(InsuranceField):
    registrationPlateRaw: str | None
    registrationPlateNormalized: str | None
    vin: str | None
    brand: str | None
    model: str | None
    vehicleType: str | None
    coverageStartDate: InsuranceDate
    coverageEndDate: InsuranceDate
    page: int | None = Field(ge=1)


class InsuranceAdditionalField(InsuranceField):
    label: str
    value: Any
    page: int | None = Field(ge=1)


class InsuranceData(InsuranceField):
    isVehicleInsurance: bool | None
    documentTitle: str | None
    documentSubtype: str | None
    insurer: dict[str, Any] | None
    contractNumber: str | None
    persons: list[InsurancePerson]
    issueDate: InsuranceDate
    vehicles: list[InsuredVehicle]
    additionalFields: list[InsuranceAdditionalField]


class InsuranceAnomaly(InsuranceField):
    code: Literal['NOT_VEHICLE_INSURANCE', 'INSURANCE_START_DATE_MISSING',
                  'REGISTRATION_PLATE_MISSING', 'UNREADABLE_DOCUMENT']
    jiraAnomaly: Literal['absent', 'attestation non datée', 'invalide', 'illisible floue']
    message: str
    field: str | None
    page: int | None = Field(ge=1)
    evidence: str


    @model_validator(mode='after')
    def coherent_anomaly(self):
        labels = {
            'NOT_VEHICLE_INSURANCE': 'absent',
            'INSURANCE_START_DATE_MISSING': 'attestation non datée',
            'REGISTRATION_PLATE_MISSING': 'invalide',
            'UNREADABLE_DOCUMENT': 'illisible floue',
        }
        if self.jiraAnomaly != labels[self.code]:
            raise ValueError('INCONSISTENT_ANOMALY')
        return self


class InsuranceUncertainty(InsuranceField):
    field: str
    reason: str
    page: int | None = Field(ge=1)
