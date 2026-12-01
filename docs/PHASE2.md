> Document historique, antérieur au refactor. Le fonctionnement actuel et les incompatibilités sont décrits dans [refactor-phase2.md](refactor-phase2.md).

# Validation documentaire du worker de test

Évolution limitée au point d'entrée `app/worker_test.py` et à ses services/prompts.
`app/worker.py`, le service de revue de production, `src/`, les routes, la base et
les webhooks ne sont pas modifiés. Aucune écriture Jira n'a été effectuée.
Sources Jira consultées en lecture seule le 17 septembre 2026, descriptions
actuelles et commentaires. Les huit tickets demandés n'ont pas de commentaires.
Les images jointes n'ont pas été examinées visuellement ; aucune règle de zoning
supplémentaire n'en est déduite.

## Résultat et séparation des phases

Le worker de test analyse toutes les pièces déclarées, avec tous leurs fichiers,
via `review_documents`. Les anciennes fonctions de test individuelles restent
disponibles, mais ne sont plus le point d'entrée du job. Le contrôle croisé de
phase 3 n'est pas appelé : `review.status=skipped`, `reason=PHASE_3_NOT_RUN`.
Le `verdict` retourné concerne exclusivement les documents de phase 2 ; il ne
constitue pas une validation complète du dossier.

Chaque analyse conserve les données OCR et contient :

- `phase2Checks` : observations du modèle avec code, état, motif, preuve et pages ;
- `phase2` : décision calculée en Python et contrôles effectivement applicables ;
- `isConform` : vrai exclusivement lorsque `phase2.status=valid`.

| Décision | État de pièce | Condition |
| --- | --- | --- |
| `valid` | `ok` | Tous les contrôles obligatoires applicables sont vérifiés et réussis |
| `invalid` | `error` | Au moins un échec certain |
| `undetermined` | `warning` | Aucun échec certain, mais un contrôle reste invérifiable |
| `invalid` (absence) | `missing` | La pièce attendue a une liste de références vide |

Un score élevé, un ancien `isConform=true`, un contrôle absent, mal formé, sans
preuve, ou déclaré non applicable par erreur ne permettent pas de valider. Un
échec certain prime sur l'incertitude. Les champs booléens OCR explicitement faux
et les contradictions avec les données extraites sont pris en compte. Une valeur
`null` ne prouve pas une absence. L'extraction est conservée après invalidation,
y compris avec un schéma d'observation incorrect.

## Règles retenues et sources

| Document | Contrôles bloquants confirmés |
| --- | --- |
| Tous | Type attendu, lisibilité et document non tronqué ; flou/inexploitable ou troncature certaine : `ILLISIBLE/FLOU`. Pièce absente gérée avant appel OCR. PROD-1678 |
| Carte grise | CT/DC : signature de l'ancien propriétaire, date, mention vendu/cédé et barre. Mentions et signature recherchées au recto et au verso. CA : carte non barrée ; contrôles de cession non applicables. PROD-1679, confirmation de la barre CT dans PROD-1514 |
| CNI et permis | Présence du recto et du verso dans l'ensemble des fichiers/pages ; deux copies de la même face ne suffisent pas. Format ancien ambigu : vérification manuelle. PROD-1749 |
| Mandat | Je soussigné, domicilié à, mandataire CARTE GRISE FRANCE, immatriculation **ou** marque + VIN, date, signature, case circulation/assurance cochée. Zone date/lieu/signature élargie. PROD-1750 |
| Demande d'immatriculation | Immatriculation obligatoire ; cadre titulaire renseigné ; signature du titulaire dans le cadre élargi **ou électronique sous le document**. PROD-1758 |
| JDD | Catégorie recevable, refus certain des devis, factures de résiliation et déclarations fiscales ; ancienneté calculée en Python. PROD-1759, PROD-1760 |
| Attestation d'hébergement | Mot hébergement/hébergé, nom et prénom de l'hébergeur, nom et prénom de l'hébergé, adresse et signature. Aucune comparaison d'identité. PROD-1776 |
| Passeport, titre de séjour, livret de famille, contrôle technique | Contrôles généraux confirmés. Pas de nouveau rejet spécifique sans règle Jira suffisamment précise ; extraction conservée. Les comparaisons du livret et du contrôle technique appartiennent à la phase 3. |

Durées du JDD : facture/attestation de contrat strictement moins de **6 mois** ;
avis d'impôt sur les revenus ou foncier **1 an maximum inclus** ; quittance et
assurance habitation strictement moins de **1 an** ; Kbis strictement moins de
**2 ans**. Mois calendaires, avec adaptation à la fin du mois. La référence est
la date courante du traitement Python. Une date future, impossible, partielle ou
non lisible entraîne une vérification, pas un rejet pour ancienneté présumée.

Les règles et consignes sont centralisées dans
`services/document_validation_service.py`, puis ajoutées à chaque prompt de
phase 2 par `load_phase2_prompt`. Les autres usages de `load_prompt` conservent
leur fonctionnement. Le schéma Bedrock reçoit `phase2Checks` uniquement lorsque
l'option de phase 2 est activée. Les schémas spécialisés conservent ces contrôles.

## Ambiguïtés et limites métier

- PROD-1759 montre un « avis d'échéance » dans les exemples, mais exige le mot
  « quittance » : `RENT_DUE_NOTICE` reste indéterminé.
- La responsabilité civile seule figure dans la liste des JDD, mais sa durée
  n'est pas explicitée par PROD-1760 : vérification manuelle.
- PROD-1760 propose le motif générique « jdd antérieur aux six derniers mois »
  malgré ses autres durées. Le résultat expose le délai réellement applicable.
- Pour le mandat, une signature uniquement sous le document, hors de la zone
  élargie, n'est pas explicitement autorisée dans le texte de PROD-1750. Le cas
  reste indéterminé ; PROD-1758 autorise explicitement cette zone pour la demande.
- La date et le lieu de la demande d'immatriculation, ou le lieu du mandat, ne
  deviennent pas des motifs autonomes de rejet : les éditions sur le zoning ne
  disent pas qu'ils sont tous obligatoires.
- PROD-1758 impose l'immatriculation sans préciser d'exception véhicule neuf.
  Aucune alternative VIN seul n'est inventée.
- La recherche complémentaire a retrouvé PROD-1507
  (contrat des phases/payload), PROD-1755
  (libellé identité en cours de validité), PROD-1775
  (ajout manuel titre de séjour), PROD-457
  (pièces selon contexte), ainsi que PROD-1514. Ces tickets ne définissent pas
  suffisamment les exceptions d'expiration des identités ni les règles unitaires
  détaillées du livret/contrôle technique pour créer de nouveaux rejets. En
  particulier, les six mois génériques JDD de l'ancien wording PROD-1514 sont
  remplacés par les délais spécifiques du ticket de phase 2 PROD-1760.
- Le projet utilise `typeLabel` pour la démarche. CT = changement de titulaire,
  DC = déclaration de cession (PROD-1679), CA = changement d'adresse (code local,
  titre de PROD-1761 retrouvé en recherche). Aucun mapping d'identifiant numérique
  n'est inventé. Libellé inconnu : contrôles carte grise conditionnels indéterminés.
- Le contrat amont PROD-1507 fournit les pièces attendues dans `attachments`,
  même sans fichier (`refs=[]`). Une clé totalement omise ne permet pas de
  connaître l'existence d'une pièce attendue sans liste métier supplémentaire.
  Aucun catalogue de pièces obligatoires par démarche n'est inventé ; une liste
  de pièces entièrement vide ne valide jamais automatiquement.

## Fichiers

- `worker_test.py` : orchestration de phase 2 et affichage de toutes les analyses.
- `services/address_change_service.py` : routage généralisé du worker de test,
  fichiers multiples, absence et statuts métier ; wrapper CA conservé.
- `services/document_validation_service.py`, `schemas/document_validation.py` :
  règles, observations typées, application et décision déterministes.
- `services/prompt_loader.py`, `services/bedrock_service.py` : contrat de prompt
  et extension optionnelle du schéma d'outil.
- `schemas/proof_of_address.py`, `schemas/technical_inspection.py`,
  `schemas/family_record.py` : conservation des observations structurées.
- `prompts/cerfa_mandat.txt`, `cerfa_immatriculation.txt`,
  `justificatif_domicile_system_prompt.txt`, `livret_famille_system_prompt.txt`,
  `document_classification.txt`, `attestation_hebergement_system_prompt.txt`.
- `../tests/test_document_validation.py` et `../tests/test_address_change.py`.

## Vérification

26 nouveaux tests ciblés et 13 tests de routage adaptés. Cas vérifiés : échec
bloquant avec score élevé ; tous contrôles réussis ; incertitude ; non-applicabilité
CA ; données conservées ; délais calendaires et bornes ; types JDD refusés ;
absence ; alternatives d'identification du mandat ; mandataire différent ;
signatures/mentions sur pages alternatives ; absence de contexte personnel et
d'appel de phase 3. Les réponses OCR sont simulées : ces tests vérifient les
contrats et décisions, pas la reconnaissance visuelle réelle de signatures.

La suite complète rencontre 11 erreurs préexistantes, reproduites sur HEAD dans
une copie isolée : méthodes PDF `analyse_document`, `validate_image_count`,
`preprocess_document`, paramètres `pdf_dpi`/`max_pdf_pages`, et `aws_session` du
diagnostic AWS. Aucun traitement AWS réel, webhook ou mise à jour DB n'a été lancé.

Commande ciblée :

```bash
PYTHONPATH=src .venv/bin/python -m unittest discover -s tests -p 'test_document_validation.py' -q
PYTHONPATH=src .venv/bin/python -m unittest discover -s tests -p 'test_address_change.py' -q
```
