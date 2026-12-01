import unittest

from app.services.identity_document_service import (
    GENERIC_IDENTITY_PROMPT,
    IDENTITY_CARD_PROMPT,
    PASSPORT_PROMPT,
    prompt_for_classification,
    prompt_for_identity_label,
)


class IdentityDocumentPromptTests(unittest.TestCase):
    def test_selects_passport_prompt_from_french_label(self) -> None:
        self.assertEqual(
            prompt_for_identity_label("preuve_identite", "Passeport titulaire.pdf"),
            PASSPORT_PROMPT,
        )

    def test_selects_identity_card_prompt_without_accents(self) -> None:
        self.assertEqual(
            prompt_for_identity_label("Carte nationale d'identité"),
            IDENTITY_CARD_PROMPT,
        )

    def test_keeps_generic_prompt_for_unknown_identity_document(self) -> None:
        self.assertEqual(
            prompt_for_identity_label("Preuve d'identité du titulaire"),
            GENERIC_IDENTITY_PROMPT,
        )

    def test_specializes_generic_passport_classification(self) -> None:
        result = {"extractedData": {"identityDocumentType": "Passeport"}}
        self.assertEqual(prompt_for_classification(result), PASSPORT_PROMPT)

    def test_specializes_document_type_returned_by_bedrock(self) -> None:
        result = {"documentType": "FRENCH_NATIONAL_ID_CARD"}
        self.assertEqual(prompt_for_classification(result), IDENTITY_CARD_PROMPT)


if __name__ == "__main__":
    unittest.main()
