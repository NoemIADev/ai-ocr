# Assurance véhicule

Le type `VEHICLE_INSURANCE` utilise `prompt_assurance_vehicule.md` et le contrat
commun `documentType`, `status`, `confidence`, `data`, `checks`, `warnings`,
complété par `anomalies` et `uncertainties`. `data` est obligatoirement un objet.
Les réponses incomplètes, sérialisées ou incohérentes suivent le traitement
`invalid_response`, avec conservation de la réponse brute pour inspection.

Le dossier route les libellés explicitement automobiles directement ; « Autre »
et les libellés génériques passent par la classification. L’assurance habitation
reste un justificatif de domicile. Les PDF multipages passent par le circuit
actif existant : téléchargement S3 et transmission du PDF entier. Les images
utilisent les versions originale et prétraitée existantes.
L’API OCR immédiate expose également le type `vehicle_insurance`.

Seules les quatre anomalies du document seul sont autorisées. Aucune comparaison
avec le client, les autres pièces ou la date courante n’est exécutée en phase 2.
L’absence de date de fin ne suffit pas à invalider le document. La présence d’une
assurance n’ajoute aucune pièce obligatoire au dossier.

La phase 3 reçoit l’analyse complète via `documents[].analysis`, rattachée par
`attachmentId`, avec le libellé, le rôle et l’indication `required` de la demande.
Les erreurs sont transmises explicitement et n’empêchent pas les autres analyses.

## Raccordement restant : changement de titulaire

Les routes `CT` et `CT sans CG` existent mais aucun prompt n’est enregistré.
Lors de leur implémentation, le prompt propre à cette démarche devra :

- comparer les immatriculations avec la carte grise et les CERFA ;
- contrôler la validité avec une date de référence fournie par l’application ;
- ne jamais bloquer sur une différence de nom d’assuré ;
- ne pas inventer une date de fin ni conclure à une expiration sans preuve.

Ces règles ne sont pas ajoutées aux prompts des autres démarches.

Vérification locale sans AWS :
` .venv/bin/python -m unittest discover -s tests -p test_vehicle_insurance.py `.
