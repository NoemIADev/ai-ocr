# Phase 2 portée par Bedrock — refactor

## Cartographie avant modification

Le code exécuté était `worker_test._process_job_test → address_change_service.review_documents`.
Le service choisissait un prompt à partir du libellé ou après classification,
préparait les fichiers, appelait Bedrock, puis recalculait la décision dans
`document_validation_service.apply_validation → evaluate_document → _extracted_check`.
`load_phase2_prompt` ajoutait dynamiquement les règles Python à chaque prompt.
`attachment_status` traduisait ensuite la décision dans un deuxième vocabulaire.
Les résultats répétaient `phase2` dans l'enveloppe et l'analyse, et exposaient
`phase2Checks`, `isConform`, `usable`, `status`, `phase2Status` et `verdict`.

Le worker normal appelait un autre `review` : téléchargement S3, fonctions métier
vides retournant implicitement `None`, puis remplacement par `ok`. Il ne réalisait
pas les analyses du worker de test. Les écritures de fin de job étaient désactivées.

Les anciennes fonctions `review_test`, `review_identity_test`,
`review_technical_inspection_test`, `review_proof_of_address_test` et
`check_conformity_test` n'étaient pas appelées par le point d'entrée actuel.
Des tests utilisaient encore ces chemins ou même des modules absents après le merge.

## Décisions de conservation et de déplacement

| Élément | Décision |
| --- | --- |
| Sélection SQL des jobs/sites, S3, logs, retries Bedrock | Conservés |
| Préparation images original + optimisé ; PDF natifs | Conservée, pas de relance déclenchée par un jugement métier |
| Routage et classification | Déplacés dans `document_analysis_service.py` |
| `DemandPayload`, `AttachmentPayload`, `AttachmentRef` | Déplacés dans `schemas/demand.py`, réexportés pour les imports existants |
| `apply_validation`, `evaluate_document`, `_extracted_check`, `_jdd_age` | Supprimés ; règles individuelles déplacées dans les prompts |
| `load_phase2_prompt`, génération Python du contrat de validation | Supprimés ; les fichiers `.txt` contiennent directement le contrat complet |
| `attachment_status`, doubles statuts de pièce | Supprimés du parcours commun |
| Anciennes analyses individuelles et contrôle croisé du worker de test | Supprimés avec leurs auxiliaires exclusifs |
| `CerfaAnalysis`, anciens schémas phase 2, diagnostic AWS temporaire non branché | Supprimés |
| Schémas et processeur historiques du contrôle technique | Conservés pour leurs utilisateurs/tests hors des workers ; non appelés par le nouveau parcours |
| Webhook normal | Conserve seulement son `verdict` historique, calculé comme résumé des statuts, sans modifier les analyses |
| Phase 3 | Structure `review.status=skipped`, `reason=PHASE_3_NOT_RUN` conservée |

## Flux exécuté après refactor

```text
BDD : job → payload → site
  → S3 : téléchargement de toutes les références d'une pièce
  → préparation technique (une seule fois)
  → libellé connu : choix direct du prompt
    libellé inconnu : classification Bedrock
      → type supporté : choix du prompt
      → OTHER / UNKNOWN : erreur explicite + type/intitulé conservés
  → prompt spécialisé lu tel quel + fichiers + date de référence
  → Bedrock : extraction + contrôles + décision individuelle
  → Pydantic : contrat de sortie uniquement
  → analysis conservée, ou error + rawResponse non validée
  → comptage summary ; future phase 3 non exécutée
```

`worker_test.py` et `worker.py` utilisent ce même parcours.
Le worker normal passe par le petit adaptateur `demand_review_service.review`
pour son `verdict` de webhook. Le worker de test reste sans écriture ni webhook.
Les deux utilisent désormais `website.bedrock_profile` pour Bedrock et
`website.s3_profile` pour S3. Les anciens commits/commentaires de persistance
ne sont pas réactivés par ce refactor. Une relance peut encore retraiter le job.

Les traitements restent séquentiels. Un libellé connu conduit à un appel logique
par pièce ; un libellé inconnu à une classification puis une analyse. Les blocs
sont réutilisés sans nouveau téléchargement ni prétraitement. Les réessais
réseau restent dans `BedrockService.converse` ; aucune relance fondée sur le
score, les warnings ou les contrôles n'est ajoutée.

## Contrat et conservation des données

```json
{
  "documentType": "CERFA_REGISTRATION",
  "status": "undetermined",
  "confidence": 0.94,
  "data": {},
  "checks": [
    {"code": "holder_signature", "status": "undetermined", "reason": "Lecture incertaine", "evidence": "Zone masquée", "pages": [1]}
  ],
  "warnings": []
}
```

Cet exemple montre l'enveloppe, pas tous les champs requis de `data` du Cerfa.
Les schémas réels sont dans `schemas/document_analysis.py` et
`schemas/cerfa_registration.py`. Le discriminant `documentType` désigne le
contrat spécialisé demandé. Si le document réel ne correspond pas, le modèle
le décrit dans `data.detectedDocumentType` et échoue au contrôle `document_type`.

Le statut et les checks viennent de Bedrock. Pydantic valide les types, enums,
champs obligatoires et la confiance finie entre 0 et 1. Il ne compare ni les
valeurs extraites aux checks, ni le score au statut, ni les checks entre eux.
Même une décision contradictoire mais structurellement valide reste la décision
Bedrock : ce comportement est testé et volontaire, conformément à l'architecture.
Les consignes de cohérence sont dans les prompts, pas dans des validateurs Python.

`exclude_unset=True` évite de matérialiser des valeurs jamais retournées.
Les `null` effectivement retournés restent présents ; les champs supplémentaires
de `data` sont conservés. Exception explicite héritée du nettoyage Cerfa :
les propriétés non autorisées du cotitulaire et `primary_holder.civility` sont
ignorées, sans inférer `sex`. Les autres informations du titulaire restent disponibles.
Les contraintes des données restent structurelles : une date est une chaîne,
pas une décision de validité ou d'ancienneté Python.

Chaque entrée d'attachments contient les métadonnées techniques (id, filename,
expectedType, prompt, sources, imageQuality, classification si exécutée) et soit :

- `analysis` : réponse structurellement validée, même `invalid` ou `undetermined` ;
- `error` et éventuellement `rawResponse` : contenu explicitement non validé.

Les erreurs distinguent `missing_document`, `unsupported_document`,
`technical_error`, `invalid_response`. Les données récupérables sont conservées
dans `rawResponse`, jamais promues silencieusement en analyse validée. Pour une
réponse sans outil exploitable, seuls les blocs publics texte/toolUse sont gardés,
jamais les blocs de raisonnement. Les logs n'affichent pas les données OCR ni les
valeurs d'entrée des erreurs Pydantic. Le diagnostic indique l'étape et le type.

`summary` compte les statuts et les erreurs ; il ne décide pas de la conformité
d'un dossier. Le seul `verdict` de compatibilité du worker normal vaut `error`
s'il existe une analyse invalid, `warning` si une analyse undetermined, une erreur
ou aucune pièce existe, `ok` sinon. Les erreurs ne sont pas assimilées à des
preuves d'invalidité métier.

## Règles migrées, inchangées ou réservées

| Règle antérieure | Destination / effet |
| --- | --- |
| Type attendu, lisibilité, troncature, incertitude, preuve des contrôles | Chaque prompt spécialisé : le modèle décide passed/failed/undetermined et son statut |
| Priorité d'un échec certain sur l'incertitude | Prompts ; plus aucun recalcul Python |
| Recto/verso CNI et permis | Prompts d'identité ; original et optimisé ne comptent pas comme deux faces |
| Cerfa immatriculation : immatriculation sans substitution VIN, cadre titulaire, signature dans cadre élargi ou électronique sous le document | Prompt Cerfa ; date/lieu et tous les sous-champs ne deviennent pas des obligations autonomes |
| Mandat : mandant, adresse, CARTE GRISE FRANCE, immatriculation ou marque+VIN, date, signature en zone élargie, case circulation | Prompt mandat ; alternative de signature hors zone reste indéterminée |
| Hébergement : mot exigé, nom et prénom de chaque rôle, adresse, signature | Prompt hébergement ; zoning manuscrit et signature sur toutes les pages préservés |
| JDD : types refusés et types ambigus | Prompt JDD ; pas d'acceptation nouvelle de l'avis d'échéance ou de responsabilité civile seule |
| JDD : 6 mois stricts facture/contrat, 12 mois inclus avis fiscaux, 12 mois stricts quittance/assurance habitation, 24 mois stricts Kbis | Prompt JDD ; mois calendaires avec dernier jour du mois cible, date future/partielle/impossible → undetermined |
| Barre, signature vendeur, date et mention de cession selon CA/CT/DC | Décision retirée de phase 2 et réservée à phase 3 ; les valeurs restent extraites au recto et verso |
| Comparaisons identité/demande, permis/véhicule, Cerfa/carte grise, JDD/demande | Aucune exécution ; phase 3 future |
| Ancienneté/recevabilité du CT dans une démarche, prolongations administratives des titres | Restent hors des contrôles bloquants de ce parcours, comme auparavant |

Changement explicite : l'ancien Python appliquait en CT/DC signature vendeur,
date, mention et barre ; en CA il interdisait la barre ; sans démarche connue,
ces contrôles rendaient la carte grise indéterminée. Désormais une carte grise
peut être individuellement valide sans décision sur ces conditions. Cela ne
valide pas le dossier : aucune phase 3 n'est exécutée.

Le calcul des dates JDD passe d'un calcul déterministe à une décision du modèle.
Les bornes sont conservées textuellement et testées comme contrat de prompt ;
leur respect réel par le modèle nécessite une évaluation OCR distincte.
Les contradictions antérieures du prompt JDD qui interdisaient le calcul de
l'âge et l'extraction des pages non sélectionnées ont été retirées : toutes les
pages d'une même pièce conservent leurs informations, conformément au parcours.

Les autres règles d'extraction détaillées (MRZ sans invention, original visible,
identités manuscrites, distinction des rôles, catégories des documents) sont
conservées. Les anciens exemples JSON concurrents sont remplacés par une enveloppe
unique. Le prompt est lu sans assemblage dynamique de règles métier.

## Incompatibilités de format et périmètre API

- `analysis.status` devient valid/invalid/undetermined ; plus de OK/INCOMPLETE.
- `phase2`, `phase2Checks`, `isConform`, `usable`, `phase2Status` disparaissent du parcours commun.
- `checks` reste dans le vocabulaire anglais ; aucune traduction des statuts à la sérialisation.
- Les rubriques d'extraction passent sous `analysis.data` ; les noms utiles des rubriques sont conservés.
- `essential_information` et `missing_essential_information` ne sont plus demandés comme doubles résumés ; les raisons résident dans checks et warnings.
- Les métadonnées de reconnaissance et qualité des anciens exemples passent dans data ; pas de champs de comparaison avec d'autres pièces.
- `verdict` est conservé seulement par l'adaptateur du worker normal.
- Le résultat d'une erreur doit être lu via error/rawResponse, pas comme analysis.
- Le format JDD des API OCR directes est aligné, car elles utilisent le même prompt. Les processeurs `app` et `src/ocr` sont adaptés et ajoutent la date de référence au prompt comme contexte technique (sans règle métier supplémentaire) ; une erreur de structure conserve la réponse dans l'exception, et l'API `app` la retourne avec HTTP 502.
- Les routes directes CNI/carte grise/permis conservent leur ancien contrat d'extraction, distinct des workers. Leurs prompts sont construits depuis leurs listes de champs.
- Les fonctions et imports historiques supprimés ne sont plus des points d'entrée supportés. Les anciens helpers Bedrock et le processeur CT isolé ne sont pas branchés aux workers.

Aucune nouvelle phase 3, aucune comparaison interdocument, aucune règle Python de
substitution n'est créée. Aucun OCR réel ni appel AWS n'est exécuté pour valider ce refactor.

## Vérifications locales

- Avant refactor : 100 tests, 8 échecs et 13 erreurs (dont sous-tests).
- Après refactor : 73 tests, aucune assertion échouée, 9 erreurs provenant uniquement des anciens tests PDF de `test_app_bedrock_service.py` et `test_image_preprocessor.py`. Elles existaient toutes avant intervention.
- Les 42 tests ciblés (pipeline, contrats, Cerfa, workers, classification, fichiers, JDD/API, diagnostics et parsing Bedrock) passent dans cette exécution.
- Ces tests simulent Bedrock et S3 ; aucun document client ni appel AWS réel.
- Les réponses de chaque catégorie sont vérifiées contre leur schéma ; statuts et données préservés, erreurs de structure récupérables, absence de transmission des données de demande et réutilisation des blocs couvertes.
- Analyse syntaxique Python réussie. Les contrôles de prompt vérifient les règles et bornes transférées ; ils ne prouvent pas que le modèle respecte ces règles sur des documents réels.

Commande utilisée : `PYTHONPATH=src .venv/bin/python -m unittest discover -s tests`.

## Inventaire des fichiers

État par rapport au commit de départ : M = modifié, D = supprimé, A = ajouté.

```text
M	app/api/demand_routes.py
M	app/api/ocr_routes.py
M	app/processors/proof_of_address.py
M	app/prompts/attestation_hebergement_system_prompt.txt
M	app/prompts/carte_grise_system_prompt.txt
M	app/prompts/carte_identite_system_prompt.txt
M	app/prompts/cerfa_immatriculation.txt
M	app/prompts/cerfa_mandat.txt
M	app/prompts/controle_technique_system_prompt.txt
M	app/prompts/justificatif_domicile_system_prompt.txt
M	app/prompts/livret_famille_system_prompt.txt
M	app/prompts/passport_system_prompt.txt
M	app/prompts/permis_conduire_ID_prompt.txt
M	app/prompts/permis_conduire_system_prompt.txt
M	app/prompts/titre_sejour_system_prompt.txt
M	app/schemas/cerfa_registration.py
D	app/schemas/document_validation.py
D	app/schemas/family_record.py
D	app/schemas/proof_of_address.py
M	app/schemas/technical_inspection.py
D	app/services/address_change_service.py
M	app/services/bedrock_service.py
M	app/services/demand_review_service.py
D	app/services/document_validation_service.py
M	app/services/prompt_loader.py
D	app/services/worker_aws_diagnostics.py
M	app/worker.py
M	app/worker_test.py
M	docs/PHASE2.md
M	docs/etat-actuel-app.md
M	src/ocr/processors/proof_of_address.py
D	tests/test_address_change.py
M	tests/test_cerfa_registration.py
M	tests/test_change_of_address.py
M	tests/test_document_validation.py
M	tests/test_mandate.py
D	tests/test_original_first.py
M	tests/test_proof_of_address.py
M	tests/test_worker_diagnostics.py
D	tests/test_worker_pdf.py
A	app/schemas/demand.py
A	app/schemas/document_analysis.py
A	app/services/document_analysis_service.py
A	docs/refactor-phase2.md
A	tests/analysis_fixtures.py
A	tests/test_document_analysis.py
A	tests/test_file_preparation.py
```
