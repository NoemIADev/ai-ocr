import unicodedata
from typing import Any


GENERIC_IDENTITY_PROMPT = "piece_identite_system_prompt"
IDENTITY_CARD_PROMPT = "carte_identite_system_prompt"
PASSPORT_PROMPT = "passport_system_prompt"
DRIVING_LICENCE_ID_PROMPT = "permis_conduire_ID_prompt"
DRIVING_LICENCE_PROMPT = DRIVING_LICENCE_ID_PROMPT
DRIVING_LICENCE_SYSTEM_PROMPT = "permis_conduire_system_prompt"
RESIDENCE_PERMIT_PROMPT = "titre_sejour_system_prompt"


def _normalized(value: str) -> str:
    normalized = "".join(
        character
        for character in unicodedata.normalize("NFKD", value).casefold()
        if not unicodedata.combining(character)
    )
    return " ".join(normalized.replace("_", " ").replace("-", " ").split())


def prompt_for_identity_label(*labels: str) -> str:
    """Choisit un prompt spécialisé lorsque le libellé identifie le document."""
    label = _normalized(" ".join(labels))
    if "passeport" in label or "passport" in label:
        return PASSPORT_PROMPT
    if (
        ("permis" in label and "conduire" in label)
        or "driving licence" in label
        or "driving license" in label
    ):
        return DRIVING_LICENCE_PROMPT
    if (
        ("titre" in label and "sejour" in label)
        or ("carte" in label and "sejour" in label)
        or "residence permit" in label
        or "residence card" in label
    ):
        return RESIDENCE_PERMIT_PROMPT
    if ("carte" in label and "identite" in label) or "cni" in label:
        return IDENTITY_CARD_PROMPT
    return GENERIC_IDENTITY_PROMPT


def prompt_for_driving_licence_role(attachment_type: str) -> str:
    """Choisit le prompt permis selon le rôle métier de la pièce jointe."""
    role = _normalized(attachment_type)
    if "identite" in role or "identity" in role:
        return DRIVING_LICENCE_ID_PROMPT
    return DRIVING_LICENCE_SYSTEM_PROMPT


def is_identity_attachment_label(*labels: str) -> bool:
    """Indique si un libellé désigne une pièce d'identité à analyser."""
    label = _normalized(" ".join(labels))
    is_driving_licence = "permis" in label and "conduire" in label
    is_residence_permit = is_residence_permit_attachment_label(label)
    return is_driving_licence or is_residence_permit or any(
        expected in label
        for expected in (
            "preuve identite titulaire",
            "piece identite titulaire",
            "driving licence",
            "driving license",
            "residence permit",
            "residence card",
        )
    )


def is_residence_permit_attachment_label(*labels: str) -> bool:
    """Indique si un libellé désigne explicitement un titre de séjour."""
    label = _normalized(" ".join(labels))
    return (
        ("titre" in label and "sejour" in label)
        or ("carte" in label and "sejour" in label)
        or "residence permit" in label
        or "residence card" in label
    )


def prompt_for_classification(result: dict[str, Any]) -> str | None:
    """Retourne le prompt spécialisé correspondant à une première classification."""
    document_type = _normalized(str(result.get("documentType", "")))
    extracted_data = result.get("extractedData")
    if isinstance(extracted_data, dict):
        identity_type = _normalized(str(extracted_data.get("identityDocumentType", "")))
    else:
        identity_type = ""
    classification = " ".join((document_type, identity_type))

    if "passport" in classification or "passeport" in classification:
        return PASSPORT_PROMPT
    if any(
        value in classification
        for value in ("driving licence", "driving license", "permis conduire")
    ):
        return DRIVING_LICENCE_PROMPT
    if any(
        value in classification
        for value in ("residence permit", "residence card", "titre sejour", "carte sejour")
    ):
        return RESIDENCE_PERMIT_PROMPT
    if any(value in classification for value in ("national id card", "identity card", "carte identite", "cni")):
        return IDENTITY_CARD_PROMPT
    return None

#ttt
