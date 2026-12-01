# Uniformisation des statuts de conformité des phases 2 et 3

Les décisions documentaires, les contrôles métier et la revue globale utilisent
`COMPLIANT`, `NON_COMPLIANT` et `MANUAL_REVIEW_REQUIRED`. Les schémas documentaires
réutilisent le type `Status` existant de la phase 3. Les critères et les prompts
Bedrock n'ont pas été modifiés par ce refactoring.

Chaque pièce conserve sa propre décision. Le webhook lit directement son statut,
sans conversion et sans recopier la décision globale. Une pièce sans analyse
validée conserve un statut nul et son erreur distincte, conformément au contrat
webhook existant. Les états d'identification et de présence FFVE de phase 1 ne
sont pas des décisions de conformité et restent inchangés.

## Fichiers modifiés pour cette demande

Code applicatif :

- `app/schemas/document_analysis.py`
- `app/schemas/driving_test_certificate.py`
- `app/schemas/phase3_review.py`
- `app/services/document_analysis_service.py`
- `app/services/driving_test_certificate_service.py`
- `app/services/webhook_payload_service.py`

Fixtures :

- `tests/analysis_fixtures.py`
- `tests/fixtures/document_analyses.json` (ajout : réponses structurées explicites)

Tests adaptés :

- `tests/test_address_change_phase3.py`
- `tests/test_cepc_compliance.py`
- `tests/test_cerfa_registration.py`
- `tests/test_change_of_address.py`
- `tests/test_change_owner_phase3.py`
- `tests/test_document_analysis.py`
- `tests/test_document_validation.py`
- `tests/test_driving_test_certificate.py`
- `tests/test_ffve.py`
- `tests/test_file_preparation.py`
- `tests/test_mandate.py`
- `tests/test_misplaced_documents.py`
- `tests/test_phase3_address_change.py`
- `tests/test_phase3_prompt_selector.py`
- `tests/test_phase3_review.py`
- `tests/test_proof_of_address.py`
- `tests/test_vehicle_insurance.py`
- `tests/test_webhook_payload.py`

Les workers ont été inspectés et testés : leurs affichages et leur consommation
dynamique des statuts n'exigeaient pas de modification supplémentaire. Les
modifications présentes avant cette demande, dont celle du prompt d'identité,
ont été conservées.

## Code supprimé ou remplacé

- Anciens littéraux de conformité documentaires et de contrôles métier.
- Anciennes comparaisons, branches de résultat et clés des compteurs de phase 2.
- Import inutilisé `doctest.master` et import inutilisé du résultat CEPC dans
  le schéma documentaire générique.
- Lecture des exemples de prompts à l'exécution des fixtures : les réponses
  simulées sont désormais autonomes et utilisent le contrat courant.
- Recherche inutile d'un modèle générique pour le CEPC, qui emploie déjà son
  propre processeur. Cette recherche provoquait une erreur avant son exécution.

Aucune fonction de conversion des anciens statuts n'a été ajoutée.

## Vérifications exécutées

- 113 tests ciblés réussis : documents, changement d'adresse, CEPC, webhook,
  revue de phase 3, sélection de prompts, contrôle technique, assurance et
  14 tests de contrat documentaire.
- 5 tests supplémentaires réussis : `test_mandate` et `test_file_preparation`.
- Suite complète : `.venv/bin/python -m unittest discover -s tests` :
  170 tests exécutés, 4 échecs et 12 erreurs. Les problèmes restants concernent
  les anciennes API de préparation PDF/images, des fonctions d'affichage
  supprimées antérieurement, des imports du paquet historique `ocr` et des
  assertions sur le texte des prompts. La suite n'est donc pas entièrement verte.
- `git diff --check` réussi.
- Recherche des anciens statuts dans le code actif : aucune ancienne comparaison
  de conformité ; les occurrences restantes concernent l'identification FFVE,
  ses compteurs de phase 1 ou le texte anglais « valid JSON ».
- Vérification AST : aucun appel `print()` dans `app/worker.py` et
  `src/ocr/worker.py`.
- Les tests webhook vérifient l'absence d'envoi HTTP et d'écriture en base,
  ainsi que l'affichage détaillé suivi du JSON final dans le worker de test.
