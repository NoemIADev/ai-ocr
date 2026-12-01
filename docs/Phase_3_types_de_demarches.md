# Phase 3 OCR — Types de démarches et sélection des prompts

Date de vérification Jira : 5 octobre 2026.

## Objectif

Préparer la sélection du prompt de phase 3 selon le type de demande et, lorsque nécessaire, sa variante ou ses options. Les démarches retrouvées dans Jira sont complétées par les 20 identifiants visibles dans la classe PHP Demand fournie. Cette correspondance ne valide pas toutes les règles métier.

## Identifiants numériques pour la phase 3

Source : capture de la classe PHP `Demand` fournie le 5 octobre 2026. Les noms de constantes et leurs valeurs sont transcrits de cette capture ; les libellés français explicitent leur sens.

| ID numérique | Constante PHP | Code / libellé | Démarche |
|---|---|---|---|
| 1 | `DEMAND_TYPE_CHANGE_OWNER` | CT | Changement de titulaire |
| 2 | `DEMAND_TYPE_CHANGE_ADDRESS` | CA | Changement d’adresse |
| 3 | `DEMAND_TYPE_DUPLICATE_LOST_STOLEN` | DC | Duplicata — perte ou vol |
| 4 | `DEMAND_TYPE_DUPLICATE_DAMAGED` | DC | Duplicata — détérioration |
| 5 | `DEMAND_TYPE_CESSION` | Cession | Cession |
| 6 | `DEMAND_TYPE_NEW_VEHICLE` | VN | Véhicule neuf |
| 7 | `DEMAND_TYPE_CHANGE_STATUS` | CS | Changement de situation |
| 8 | `DEMAND_TYPE_IMPORT_VEHICLE` | VI | Véhicule importé |
| 9 | `DEMAND_TYPE_PLATE` | PI | Plaques d’immatriculation |
| 10 | `DEMAND_TYPE_ADMINISTRATIVE_SITUATION` | CSA | Certificat de situation administrative / non-gage |
| 11 | `DEMAND_TYPE_VINTAGE_VEHICLE` | VC | Véhicule de collection |
| 12 | `DEMAND_TYPE_CHANGE_TECHNICAL_SPECIFICATIONS` | CCT | Changement de caractéristiques techniques |
| 13 | `DEMAND_TYPE_DUPLICATA` | DC | Duplicata — type générique |
| 14 | `DEMAND_TYPE_IMMATRICULATION_WW` | WW | Immatriculation provisoire WW |
| 15 | `DEMAND_TYPE_PURCHASE_DECLARATION` | DA | Déclaration d’achat |
| 16 | `DEMAND_TYPE_VEHICLE_IDENTIFICATION` | FIV | Fiche d’identification du véhicule |
| 17 | `DEMAND_TYPE_W_GARAGE` | W garage | Certificat W garage |
| 18 | `DEMAND_TYPE_DATA_CORRECTION` | Correction | Correction d’erreur / faute de saisie |
| 19 | `DEMAND_TYPE_CHANGE_OWNER_WITHOUT_CERTIFICATE` | CT sans CG | Changement de titulaire sans carte grise |
| 20 | `DEMAND_TYPE_CERTIFICATE_RESEND` | Renvoi CG | Renvoi de carte grise |

### Utilisation pour sélectionner le prompt

- Utiliser l’identifiant du type de démarche reçu par l’application pour sélectionner le prompt correspondant ; le nom exact du champ du payload reste à vérifier dans le projet.
- Les IDs **3**, **4** et **13** appartiennent à la famille duplicata : conserver leur distinction. La capture ne précise pas les conditions d’utilisation du type générique 13.
- L’ID **5** (cession) est distinct de l’ID **15** (déclaration d’achat) et de l’ID **1** (changement de titulaire).
- L’ID **14** (WW) est distinct de l’ID **17** (W garage), même si certains tickets présentent une incohérence de libellé.
- Les types **11** (VC) et **12** (CCT) existent dans cette classe ; Jira les décrit également comme options. Conserver la distinction entre type de demande et option associée.
- Aucun ID distinct pour l’hébergement CA ou les variantes CS/FIV n’est visible dans cette capture : ne pas en inventer.
- `NUMBER_PER_PAGE = 20` est un paramètre de pagination, pas un type de démarche.
- La présence d’un identifiant ne signifie pas que son prompt de phase 3 est déjà implémenté.

### Routage implémenté dans le projet

Les 20 identifiants sont déclarés dans `app/schemas/demand.py` (`DemandType`)
et associés aux routes dans `app/services/phase3_prompt_selector.py`.
Le payload accepte `type` ou `demandType`, sous forme de nombre ou de chaîne
numérique. Le type explicite est prioritaire ; `typeLabel` sert de repli
uniquement si le type est absent. Un identifiant inconnu ne lance aucune phase 3.

Les duplicatas 3, 4 et 13 disposent de routes distinctes. CA (2) et CSA (10)
sont actifs. Une seule fonction `review_phase3` appelle le modèle Bedrock actuel
avec le prompt sélectionné et les analyses documentaires inchangées.
Le contrat commun `Phase3Review` fournit les statuts, les contrôles, les blocages
et le bilan ; les champs de scénario et d’hébergement sont facultatifs.
Les règles métier restent dans chaque prompt. Les notes d’intégration et sources
présentes après le prompt CSA ne sont pas transmises au modèle.
Les autres routes seront activées en renseignant leur `prompt_name` après
préparation du prompt métier. Les variantes CS/FIV et les options associées
nécessitent encore un contrat de payload confirmé.

## Variantes à prévoir

| Démarche | Variantes retrouvées |
|---|---|
| CA | Classique / avec hébergement |
| CS | État civil ou matrimonial / ajout ou suppression d’un cotitulaire / changement de raison sociale / décès de l’époux ou de l’épouse |
| FIV | Pour contrôle technique / vente aux enchères / export du véhicule |

## Points à prendre en compte pour la sélection des prompts

- Utiliser les identifiants numériques du tableau ci-dessus et vérifier le champ du payload qui les transporte.
- Prévoir les variantes de démarche lorsque les contrôles diffèrent.
- VC et CCT sont également décrits comme des options dans PROD-1231 : ils peuvent compléter une démarche et ne doivent pas être supposés exclusivement autonomes.
- Le ticket PROD-1089 parle de « W garage », tandis que PROD-698 exige le libellé « WW garage ». La classe Demand fournie distingue désormais explicitement W garage (17) et WW (14).
- L’existence d’une démarche dans cette liste ne signifie pas que son prompt métier de phase 3 est déjà rédigé ou validé.

## Prochaine démarche documentée pour la phase 3 : CSA

Ticket : PROD-1850 — phase 3 CSA.

La démarche utilise trois pièces déjà connues :

- carte grise ;
- mandat ;
- pièce d’identité du titulaire.

Le ticket prévoit une comparaison de l’identité entre le mandat et la pièce d’identité. Il précise qu’une différence entre le titulaire de la carte grise et celui des deux autres pièces n’est pas bloquante.

## Sources Jira

| Ticket | Sujet |
|---|---|
| PROD-698 | Liste partielle des démarches du parcours professionnel |
| PROD-1109 | Corrections des pièces et variantes CS / FIV |
| PROD-1761 | Phase 3 du changement d’adresse classique |
| PROD-1776 | Changement d’adresse avec hébergement |
| PROD-1850 | Phase 3 CSA |
| PROD-1524 | Changement de titulaire sans carte grise |
| PROD-1560 | Véhicule neuf |
| PROD-85 | Immatriculation provisoire WW |
| PROD-1089 | W garage |
| PROD-1231 | Options véhicule de collection et changement de caractéristiques techniques |
| PROD-1576 | Renvoi de carte grise |
| PROD-1287 | Correction / faute de saisie sur la carte grise |
