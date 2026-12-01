import unicodedata


PROOF_OF_ADDRESS_PROMPT = "justificatif_domicile_system_prompt"


def _normalize(value: str) -> str:
    return "".join(
        character
        for character in unicodedata.normalize("NFKD", value).casefold()
        if not unicodedata.combining(character)
    ).replace("_", " ").replace("-", " ")


def is_proof_of_address_attachment_label(*labels: str) -> bool:
    """Recognize the business labels commonly used for address evidence."""
    label = " ".join(_normalize(value) for value in labels)
    return any(
        expected in label
        for expected in (
            "justificatif domicile",
            "preuve domicile",
            "proof of address",
            "address proof",
            "jdd",
        )
    )
