# Attestation FFVE — PROD-1851, phase 1

Le type de démarche VC est `DemandType.VINTAGE_VEHICLE = 11` (également reconnu sous `VC`). Aucun prompt de phase 2 ou 3 FFVE n’est ajouté.

Le libellé FFVE sélectionne directement `ffve_phase1_prompt`. Un libellé générique passe par la classification, qui peut sélectionner `FFVE_CERTIFICATE`. Le téléchargement S3, le prétraitement des images (original et version optimisée de la même page), les PDF natifs multipages et l’appel Bedrock Converse avec outil réutilisent le circuit existant. Le nombre de pages PDF est lu avec pypdfium2 ; aucun rendu ou découpage PDF supplémentaire n’est introduit.

`attachments[id].analysis` contient `documentType`, `identification`, `data.fields`, `data.fullTextByPage`, `extractionConfidence` et `readingIssues`. Les données supplémentaires sont conservées. Le contrat valide les scores, les états, les pages uniques et, après identification, la transcription de chaque page source. L’identité et la lecture ne sont jamais des décisions de conformité. Le résumé conserve les compteurs historiques et ajoute `phase1` pour les identifications FFVE. Le verdict historique VC reste `warning`, avec `review.status = skipped` et `automaticValidationAllowed = false`.

Une pièce sans références produit `missing_document`. Une autre pièce reconnue par le prompt FFVE reste `other_document` sans extraction FFVE ; une lecture indéterminée reste `undetermined` avec les fragments observables. Un contrat invalide produit `invalid_response`, une panne S3/Bedrock ou un fichier invalide `technical_error`. Le worker normal persiste le résultat inchangé via `mark_done` et le transmet au webhook existant. Les logs utilisent le contexte job/dossier du worker et ne journalisent ni transcription ni données extraites.

## Test d’un dossier VC

1. Placer un PDF multipage ou des images de test dans le bucket S3 configuré pour le site. Utiliser des documents de test autorisés.
2. Envoyer à `POST /v1/demands/check`, avec l’authentification API existante, un corps de ce format, en remplaçant les identifiants et la clé S3 :

```json
{
  "demand": {
    "id": 123,
    "website": 1,
    "type": 11,
    "attachments": {
      "ffve": {
        "filename": "Attestation FFVE",
        "refs": [{"ref": "tests/ffve.pdf", "extention": "pdf"}]
      }
    }
  }
}
```

3. Lancer `.venv/bin/python -m app.worker` avec la configuration habituelle de la base, du site, de S3 et de Bedrock. Cette étape déclenche des appels réels et facturables à Bedrock.
4. Inspecter le résultat persisté du job (ou le webhook si configuré) : `pageCount`, identification, transcription de toutes les pages, champs et difficultés ; vérifier que `summary.valid` n’est pas augmenté par FFVE et que la validation automatique reste interdite.
5. Refaire avec `filename = "Autre document"` pour tester classification puis extraction ; avec `refs = []`, une facture et un scan peu lisible pour les cas absents, autre document et indéterminé.

## Vérifications réalisées

- `.venv/bin/python -m unittest discover -s tests -p 'test_ffve.py'` : 10 tests réussis, S3 et Bedrock simulés ; PDF réels créés localement pour le multipage.
- `.venv/bin/python -m unittest discover -s tests -p 'test_phase3_prompt_contract.py'` : 2 tests réussis, Bedrock simulé.
- Suite complète : 15 erreurs dues à des modules/méthodes absents ou à des imports historiques. Une copie temporaire du code avant intégration présente les mêmes 15 erreurs (39 tests avant ajout FFVE).
- Aucun appel réel à Bedrock effectué pendant cette intégration.
