from enum import IntEnum
from typing import Literal

from pydantic import AliasChoices, BaseModel, ConfigDict, Field


class DemandType(IntEnum):
    # PHP Demand constants documented in docs/Phase_3_types_de_demarches.md.
    CHANGE_OWNER = 1
    CHANGE_ADDRESS = 2
    DUPLICATE_LOST_STOLEN = 3
    DUPLICATE_DAMAGED = 4
    CESSION = 5
    NEW_VEHICLE = 6
    CHANGE_STATUS = 7
    IMPORT_VEHICLE = 8
    PLATE = 9
    ADMINISTRATIVE_SITUATION = 10
    VINTAGE_VEHICLE = 11
    CHANGE_TECHNICAL_SPECIFICATIONS = 12
    DUPLICATA = 13
    IMMATRICULATION_WW = 14
    PURCHASE_DECLARATION = 15
    VEHICLE_IDENTIFICATION = 16
    W_GARAGE = 17
    DATA_CORRECTION = 18
    CHANGE_OWNER_WITHOUT_CERTIFICATE = 19
    CERTIFICATE_RESEND = 20


class AttachmentRef(BaseModel):
    # "extention" matches the upstream payload / DB column spelling
    ref: str
    extention: str


class AttachmentPayload(BaseModel):
    role: Literal["HOLDER", "HOST", "GUEST", "UNKNOWN"] | None = None
    required: bool = True
    filename: str
    refs: list[AttachmentRef] = []


class DemandPayload(BaseModel):
    model_config = ConfigDict(extra="allow")

    type: int | str | None = Field(default=None, validation_alias=AliasChoices("type", "demandType"))
    hosting: bool | None = None
    id: int
    website: int
    attachments: dict[str, AttachmentPayload] = {}
