"""Explicit phase 3 routes; unknown API identifiers are never inferred."""
from dataclasses import dataclass
import unicodedata

from app.schemas.demand import DemandType


@dataclass(frozen=True)
class Phase3Route:
    code: str
    label: str
    prompt_name: str | None = None


# A route becomes executable once its prompt is registered.
# CA hosting scenarios already share the same prompt and reviewer.
PHASE3_ROUTES = {
    route.code: route for route in (
        Phase3Route('CA', 'Changement d’adresse', 'adress_change_conformity'),
        Phase3Route('CSA', 'Certificat de situation administrative', 'administrative_situation_conformity'),
        Phase3Route('CT', 'Changement de titulaire', 'changement_titulaire_conformity'),
        Phase3Route('CT sans CG', 'Changement de titulaire sans carte grise'),
        Phase3Route('DC', 'Duplicata de carte grise'),
        Phase3Route('DC perte ou vol', 'Duplicata — perte ou vol'),
        Phase3Route('DC détérioration', 'Duplicata — détérioration'),
        Phase3Route('Cession', 'Cession'),
        Phase3Route('DA', 'Déclaration d’achat'),
        Phase3Route('CS', 'Changement de situation'),
        Phase3Route('FIV', 'Fiche d’identification du véhicule'),
        Phase3Route('VI', 'Véhicule importé'),
        Phase3Route('VN', 'Véhicule neuf'),
        Phase3Route('WW', 'Immatriculation provisoire WW'),
        Phase3Route('W garage', 'Certificat garage'),
        Phase3Route('VC', 'Véhicule de collection', 'VEHICLE_COLLECTION_CONFORMITY'),
        Phase3Route('CCT', 'Changement de caractéristiques techniques'),
        Phase3Route('PI', 'Plaques d’immatriculation'),
        Phase3Route('Renvoi CG', 'Renvoi de carte grise'),
        Phase3Route('Correction / faute de saisie', 'Correction d’une erreur sur la carte grise'),
    )
}

# PHP Demand identifiers transcribed in the two business reference documents.
# Keep duplicate variants separate, even before their prompts are implemented.
DEMAND_TYPE_CODES = {
    DemandType.CHANGE_OWNER: 'CT',
    DemandType.CHANGE_ADDRESS: 'CA',
    DemandType.DUPLICATE_LOST_STOLEN: 'DC perte ou vol',
    DemandType.DUPLICATE_DAMAGED: 'DC détérioration',
    DemandType.CESSION: 'Cession',
    DemandType.NEW_VEHICLE: 'VN',
    DemandType.CHANGE_STATUS: 'CS',
    DemandType.IMPORT_VEHICLE: 'VI',
    DemandType.PLATE: 'PI',
    DemandType.ADMINISTRATIVE_SITUATION: 'CSA',
    DemandType.VINTAGE_VEHICLE: 'VC',
    DemandType.CHANGE_TECHNICAL_SPECIFICATIONS: 'CCT',
    DemandType.DUPLICATA: 'DC',
    DemandType.IMMATRICULATION_WW: 'WW',
    DemandType.PURCHASE_DECLARATION: 'DA',
    DemandType.VEHICLE_IDENTIFICATION: 'FIV',
    DemandType.W_GARAGE: 'W garage',
    DemandType.DATA_CORRECTION: 'Correction / faute de saisie',
    DemandType.CHANGE_OWNER_WITHOUT_CERTIFICATE: 'CT sans CG',
    DemandType.CERTIFICATE_RESEND: 'Renvoi CG',
}


def _normalize(value: str) -> str:
    value = unicodedata.normalize('NFKD', value.replace('’', "'"))
    return ' '.join(''.join(c for c in value if not unicodedata.combining(c)).upper().split())


TYPE_ALIASES = {
    _normalize(alias): route.code
    for route in PHASE3_ROUTES.values()
    for alias in (route.code, route.label)
}
TYPE_ALIASES['CHANGE_OWNER'] = 'CT'
TYPE_ALIASES['CHANGE_ADDRESS'] = 'CA'
TYPE_ALIASES['CORRECTION'] = 'Correction / faute de saisie'


def select_phase3_route(demand) -> Phase3Route | None:
    """Use type/demandType; typeLabel is a fallback only when type is absent.

    CS/FIV variants and CCT options require a confirmed upstream contract
    before activation. WW garage is deliberately not aliased to W garage or WW.
    """
    value = demand.type
    if value is None:
        value = getattr(demand, 'typeLabel', None)
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        code = DEMAND_TYPE_CODES.get(value)
    elif isinstance(value, str):
        normalized = _normalize(value)
        code = (DEMAND_TYPE_CODES.get(int(normalized)) if normalized.isdecimal()
                else TYPE_ALIASES.get(normalized))
    else:
        code = None
    return PHASE3_ROUTES.get(code)


def phase3_not_run_reason(demand, route: Phase3Route | None) -> str:
    if route is not None:
        return f'La phase 3 pour « {route.label} » n’est pas encore configurée.'
    if demand.type is None and not getattr(demand, 'typeLabel', None):
        return 'Le type de démarche est absent : impossible de déterminer si la phase 3 s’applique.'
    return 'Le type de démarche n’est pas reconnu : aucun prompt de phase 3 sélectionné.'
