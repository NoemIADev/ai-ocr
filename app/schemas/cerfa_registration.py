"""Contrat des rubriques titulaire du Cerfa de demande d'immatriculation."""
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class RegistrationPrimaryHolder(BaseModel):
    # Ignore notamment l'ancienne clé civility, sans en déduire le sexe.
    model_config = ConfigDict(extra="ignore", strict=True)

    sex: Literal["M", "F"] | None = None
    firstname: str | None = None
    lastname: str | None = None
    usage_name: str | None = None
    birth_date: str | None = None
    birth_place: str | None = None
    company_name: str | None = None
    siret: str | None = None
    address: str | None = None
    postcode: str | None = None
    city: str | None = None
    country: str | None = None


class RegistrationCoHolder(BaseModel):
    # Une ancienne réponse OCR ne doit pas réintroduire les champs hors rubrique.
    model_config = ConfigDict(extra="ignore", strict=True)

    present: bool = False
    firstname: str | None = None
    lastname: str | None = None
    usage_name: str | None = None


class RegistrationVehicle(BaseModel):
    model_config = ConfigDict(extra="allow", strict=True)
    registration_number: str | None = None
    first_registration_date: str | None = None
    vin: str | None = None
    brand: str | None = None
    commercial_name: str | None = None
    type_variant_version: str | None = None
    national_category: str | None = None
    formula_number: str | None = None


class RegistrationSignature(BaseModel):
    model_config = ConfigDict(extra="allow", strict=True)
    place: str | None = None
    date: str | None = None
    primary_holder_signature_present: bool | None = None
    co_holder_signature_required: bool | None = None
    co_holder_signature_present: bool | None = None
    signature_locations: list[str] = Field(default_factory=list)


class CerfaRegistrationData(BaseModel):
    """Données du formulaire, sans décision métier ni calcul de conformité."""
    model_config = ConfigDict(extra="allow", strict=True)
    cerfa_number: str | None = None
    request_types: list[str] = Field(default_factory=list)
    vehicle: RegistrationVehicle
    primary_holder: RegistrationPrimaryHolder
    co_holder: RegistrationCoHolder
    rental_information: dict = Field(default_factory=dict)
    validation: RegistrationSignature
    additional_data: dict = Field(default_factory=dict)
