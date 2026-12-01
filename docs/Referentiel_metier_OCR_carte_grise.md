# Référentiel métier OCR — demandes de carte grise

> Version 2 — 5 octobre 2026 (ajout des identifiants ; règles métier initiales du 26 août 2026 conservées)  
> Objectif : permettre de développer les contrôles OCR sans devoir rechercher chaque règle dans Jira.

## 1. Comment lire ce document

Chaque règle est accompagnée d'un niveau de confiance :

- **✅ Confirmé Jira** : la règle apparaît explicitement dans un ticket consulté.
- **🟡 À confirmer** : information plausible ou partielle, mais pas assez documentée dans les tickets trouvés.
- **🔵 Proposition OCR** : comportement technique conseillé pour l'API ; ce n'est pas une règle métier officielle.

Important : ce document décrit l'état retrouvé dans Jira. Le back-office ou le code peuvent contenir des règles plus récentes.

## 2. Mini-dictionnaire des démarches

| Code | Démarche | Explication simple | Confiance |
|---|---|---|---|
| CT | Changement de titulaire | Mettre la carte grise au nom du nouveau propriétaire après l'achat d'un véhicule | ✅ |
| CA | Changement d'adresse | Modifier l'adresse du titulaire | ✅ |
| DC | Duplicata de carte grise | Remplacer une carte grise perdue, volée ou détériorée | ✅ |
| DA | Déclaration d'achat | Déclaration généralement réalisée par un professionnel qui achète un véhicule | ✅ |
| CS | Changement de situation | Modifier l'état civil, la raison sociale ou les cotitulaires, notamment après un décès | ✅ |
| FIV | Fiche d'identification du véhicule | Obtenir une fiche contenant les caractéristiques du véhicule lorsque la carte grise n'est pas utilisable ou disponible | ✅ |
| VI | Véhicule importé | Immatriculer en France un véhicule venant de l'étranger | ✅ pour l'existence ; 🟡 pour les pièces |
| VN | Véhicule neuf | Première immatriculation d'un véhicule neuf | ✅ |
| WW | Immatriculation provisoire WW | Autorisation provisoire de circuler, notamment pendant certaines démarches d'importation | ✅ |
| W garage | Certificat W garage | Immatriculation provisoire réservée aux professionnels de l'automobile | ✅ |
| VC | Véhicule de collection | Option ou traitement lié au statut collection | ✅ |
| CCT | Changement de caractéristiques techniques | Modification technique du véhicule : bridage, débridage ou autre transformation | ✅ |
| PI | Plaques d'immatriculation | Commande ou traitement associé aux plaques | ✅ pour l'existence ; 🟡 pour la portée exacte |
| Renvoi CG | Renvoi de carte grise | Réexpédition d'une carte grise non reçue ou envoyée à une mauvaise adresse | ✅ |
| Correction | Correction d'erreur | Corriger une erreur présente sur la carte grise | ✅ |

Une liste partielle des démarches disponibles est donnée dans PROD-698.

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

## 3. Contrôles communs à toutes les pièces

Ces contrôles peuvent être appliqués avant les règles propres à chaque démarche.

| Contrôle | Résultat attendu | Niveau |
|---|---|---|
| Fichier lisible | L'image ou le PDF peut être ouvert et analysé | 🔵 |
| Document complet | Aucun bord important ni zone utile n'est coupé | 🔵 |
| Netteté suffisante | Les informations importantes sont lisibles | 🔵 |
| Bon type de document | Le contenu correspond au libellé de la pièce jointe | 🔵 |
| Recto/verso présents | Obligatoire uniquement pour les documents qui possèdent deux faces utiles | 🔵 |
| Document non vide | Le fichier contient réellement un justificatif | 🔵 |
| Cohérence du titulaire | Nom et prénom comparables avec la demande, en tenant compte des accents, tirets, noms d'usage et prénoms multiples | 🔵 |
| Cohérence du véhicule | Immatriculation et/ou VIN comparables avec la demande et les autres pièces | 🔵 |
| Date exploitable | La date peut être extraite et normalisée avant de vérifier sa validité | 🔵 |
| Absence de décision silencieuse | Si une information n'est pas lisible, renvoyer `INDETERMINATE` plutôt que `CONFORME` ou `NON_CONFORME` | 🔵 |

### Statuts OCR conseillés

| Statut | Signification |
|---|---|
| `CONFORME` | Le contrôle demandé est vérifiable et réussi |
| `NON_CONFORME` | Le contrôle est vérifiable et échoue |
| `INDETERMINATE` | L'information est absente, illisible ou ambiguë |
| `NON_APPLICABLE` | Le contrôle ne concerne pas cette démarche ou ce document |
| `DOCUMENT_MANQUANT` | La pièce attendue n'a pas été transmise |

## 4. Démarche CT — changement de titulaire

### But

Mettre le véhicule au nom de l'acheteur.

### Pièces de base à prévoir

La liste exhaustive n'a pas été retrouvée dans un ticket maître. Pour l'OCR actuel, les pièces déjà prises en charge sont :

- carte grise ;
- pièce d'identité : CNI, passeport, permis de conduire ou titre de séjour ;
- certificat de cession ;
- contrôle technique lorsqu'il est requis ;
- permis de conduire ;
- justificatif de domicile ;
- mandat et demande d'immatriculation selon le parcours.

**Niveau : 🟡 À confirmer pour la liste exacte et les conditions d'obligation.**

### Contrôles OCR prioritaires

| Comparaison | Règle proposée |
|---|---|
| Demande ↔ carte grise | Comparer immatriculation et VIN |
| Demande ↔ identité | Comparer nom, prénom et éventuellement date de naissance |
| Carte grise ↔ identité | Ne pas exiger systématiquement que l'ancien titulaire corresponde au nouveau demandeur |
| Cession ↔ carte grise | Comparer immatriculation et VIN ; comparer l'identité du vendeur avec le titulaire de la carte grise lorsque la règle métier l'exige |
| Cession ↔ demande | Comparer l'acquéreur avec le demandeur |
| Contrôle technique ↔ véhicule | Comparer immatriculation ou VIN ; extraire la date et le résultat |

**Attention :** lors d'un changement de titulaire, une différence entre le titulaire de l'ancienne carte grise et l'identité du demandeur peut être normale. L'API ne doit pas rejeter automatiquement le dossier sur cette seule différence.

### Variante CT sans carte grise

Ticket parent : PROD-1524. Description et liste de pièces : PROD-1525.

Pièces citées :

1. mandat Cerfa 13757*03 ;
2. déclaration de perte ou justificatif expliquant l'absence de carte grise ;
3. certificat de cession signé par l'ancien propriétaire ;
4. justificatif de domicile de moins de six mois ;
5. permis de conduire valide ;
6. contrôle technique si le véhicule y est soumis ;
7. assurance valide ;
8. demande d'immatriculation Cerfa 13750.

**Niveau : ✅ Confirmé Jira.**

## 5. Démarche DC — duplicata

Ticket principal : PROD-112.

### Sous-cas et pièces conditionnelles

| Motif | Pièces particulières | Niveau |
|---|---|---|
| Perte | Déclaration de perte/vol, Cerfa 13753*04 | ✅ |
| Vol | Déclaration de perte/vol + déclaration de plainte enregistrée par la police | ✅ |
| Détérioration | Copie recto-verso de la carte grise actuelle | ✅ |
| Véhicule soumis au contrôle technique | Contrôle technique en cours de validité | ✅ |

### Contrôles OCR prioritaires

- identifier le motif : perte, vol ou détérioration ;
- exiger uniquement les pièces correspondant au motif ;
- vérifier que la carte grise détériorée appartient au bon véhicule ;
- vérifier l'identité déclarée lorsque celle-ci est présente ;
- vérifier la présence d'une plainte pour le motif `VOL` ;
- ne pas demander la carte grise actuelle dans les cas où elle est déclarée perdue ou volée.

## 6. Démarche CA — changement d'adresse

### But

Mettre à jour l'adresse du titulaire de la carte grise.

### Informations retrouvées

Le ticket PROD-1109 confirme l'existence de la démarche CA et indique la suppression d'une phrase concernant l'envoi postal des justificatifs. Il ne fournit pas une liste métier complète des pièces.

### Contrôles OCR proposés

- comparer le titulaire de la carte grise avec le demandeur ;
- extraire l'ancienne adresse de la carte grise lorsqu'elle est lisible ;
- extraire la nouvelle adresse du justificatif de domicile ;
- vérifier que le justificatif de domicile concerne le demandeur ou gérer explicitement le cas d'hébergement ;
- contrôler l'ancienneté du justificatif seulement après confirmation de la durée métier attendue.

**Liste exacte des pièces et gestion de l'hébergement : 🟡 À confirmer.**

## 7. Démarche CS — changement de situation

Le ticket PROD-1109 distingue plusieurs sous-cas :

| Sous-cas | Règle confirmée |
|---|---|
| État civil ou matrimonial | Le certificat de cession ne doit pas apparaître parmi les documents requis |
| Ajout ou suppression d'un cotitulaire | Le certificat de cession ne doit pas apparaître parmi les documents requis |
| Changement de raison sociale | Le certificat de cession ne doit pas apparaître parmi les documents requis |
| Décès de l'époux ou de l'épouse | Le certificat de cession ne doit pas apparaître parmi les documents requis |

**Niveau : ✅ Confirmé Jira pour l'absence du certificat de cession.**

### Contrôles OCR proposés

- identifier obligatoirement le sous-cas avant d'évaluer les pièces ;
- comparer la carte grise avec l'identité avant et après changement ;
- extraire les noms, dates et liens utiles des actes justificatifs ;
- ne jamais appliquer une règle unique à tous les changements de situation.

**Pièces positives attendues pour chaque sous-cas : 🟡 À confirmer.**

## 8. Démarche VN — véhicule neuf

Description : PROD-1560.

### Pièces citées

1. mandat Cerfa 13757*03 ;
2. certificat de conformité du véhicule (COC) ou document équivalent, pouvant être inclus dans le Cerfa « 3 en 1 » ;
3. facture d'achat du véhicule neuf ou certificat de cession ;
4. justificatif de domicile de moins de six mois ;
5. permis de conduire valide correspondant à la catégorie du véhicule ;
6. attestation sur l'honneur d'assurance, datée et signée ;
7. demande d'immatriculation Cerfa 13750.

**Niveau : ✅ Confirmé Jira.**

### Contrôles OCR prioritaires

- ne pas exiger une ancienne carte grise ;
- comparer le VIN entre COC, facture/Cerfa et demande ;
- comparer marque, modèle et caractéristiques techniques ;
- comparer l'acheteur de la facture avec le demandeur ;
- vérifier la présence d'une signature et d'une date lorsque nécessaires.

## 9. Démarche FIV — fiche d'identification du véhicule

Le ticket PROD-1109 mentionne trois sous-cas :

| Sous-cas | Règle confirmée |
|---|---|
| FIV pour contrôle technique | Ne pas demander le certificat de cession ni la demande d'immatriculation |
| FIV pour vente aux enchères | Ne pas demander le certificat de cession ni la demande d'immatriculation |
| FIV pour export du véhicule | Ajouter le mandat Cerfa 13757*03 ; ne pas demander le certificat de cession ni la demande d'immatriculation |

**Niveau : ✅ Confirmé Jira.**

### Contrôles OCR proposés

- identifier le sous-cas avant de décider quelles pièces sont manquantes ;
- extraire en priorité le VIN et l'immatriculation de tout justificatif disponible ;
- ne pas signaler comme manquants les Cerfa explicitement exclus ci-dessus.

**Liste positive complète des autres pièces : 🟡 À confirmer.**

## 10. Démarche DA — déclaration d'achat

Le ticket PROD-1109 indique que le certificat de cession et la demande d'immatriculation doivent être retirés des documents requis et remplacés, dans les documents à télécharger, par un autre document visible uniquement dans une capture Jira.

### Conséquence OCR

- ne pas considérer automatiquement le certificat de cession ou le Cerfa 13750 comme obligatoires sur la seule base de ce ticket ;
- faire confirmer le nom exact du document de remplacement avant d'implémenter la règle.

**Niveau : ✅ pour la suppression ; 🟡 pour le document de remplacement et la liste complète.**

## 11. Véhicule de collection et changement technique

Ticket : PROD-1231.

| Option ou démarche | Pièce ajoutée systématiquement | Niveau |
|---|---|---|
| Véhicule de collection (VC) | Attestation FFVE ou attestation constructeur | ✅ |
| Changement de caractéristiques techniques (CCT) | Document attestant la modification des caractéristiques techniques | ✅ |

### Contrôles OCR proposés

- classifier l'attestation ;
- comparer VIN, immatriculation et caractéristiques du véhicule ;
- pour une transformation technique, extraire la nature de la modification ;
- ne pas inventer une validation réglementaire lorsque le document atteste seulement qu'une modification a eu lieu.

## 12. Démarche W garage

Ticket principal : PROD-1089.

### Pièces spécifiques citées

1. attestation de régularité fiscale ou justificatif fiscal de l'activité professionnelle — obligatoire ;
2. Cerfa 13752*02, demande de délivrance de certificat(s) W garage.

Le W garage est réservé aux professionnels de l'automobile et valable jusqu'au 31 décembre de l'année en cours.

**Niveau : ✅ Confirmé Jira.**

### Contrôles OCR proposés

- vérifier que le demandeur agit comme professionnel ;
- extraire l'identité ou la raison sociale et le numéro d'identification professionnel ;
- vérifier l'année concernée ;
- vérifier que le bon formulaire Cerfa est présent.

## 13. Renvoi de carte grise

Description : PROD-1576.

### Motifs cités

- déménagement entre la demande et la réception ;
- adresse erronée ;
- retour à l'expéditeur ;
- perte pendant l'acheminement ;
- livraison à une mauvaise adresse ;
- carte grise jamais reçue.

### Pièces citées

- mandat Cerfa 13757*03 ;
- justificatif de domicile de moins de six mois ;
- pièce d'identité valide ;
- autres documents possibles selon la situation.

**Niveau : ✅ Confirmé Jira, mais liste non exhaustive.**

### Contrôles OCR proposés

- comparer l'identité du demandeur avec la pièce d'identité ;
- extraire et normaliser l'adresse de livraison ;
- comparer le justificatif de domicile avec l'adresse déclarée ;
- conserver le motif afin d'éviter d'appliquer la même règle à tous les dossiers.

## 14. Correction d'une erreur sur la carte grise

Ticket parent : PROD-1287. Description : PROD-1332.

### Pièces citées

1. copie de la carte grise actuelle montrant l'erreur ;
2. pièce d'identité valide ;
3. justificatif complémentaire selon l'erreur :
   - acte de naissance pour l'état civil ;
   - justificatif de domicile pour l'adresse ;
   - facture ou certificat constructeur pour une donnée technique ;
4. demande Cerfa 13750 ;
5. mandat Cerfa 13757 si la démarche passe par un prestataire.

**Niveau : ✅ Confirmé Jira.**

### Contrôles OCR prioritaires

- identifier le champ à corriger ;
- conserver séparément la valeur actuelle, la valeur demandée et la valeur prouvée ;
- vérifier que le justificatif présenté prouve réellement le champ corrigé ;
- ne pas comparer naïvement toutes les pièces à une valeur unique, puisque l'une d'elles contient justement une erreur.

## 15. Véhicule importé et WW

Jira confirme l'existence de VI et de WW, notamment dans PROD-698 et PROD-85, mais les tickets retrouvés ne donnent pas une liste complète et assez fiable des pièces pour l'OCR.

Avant implémentation, faire confirmer au minimum :

- différences entre import UE et hors UE ;
- certificat de conformité ou attestation d'identification ;
- quitus fiscal ou justificatif douanier ;
- facture ou certificat de cession ;
- titre d'immatriculation étranger ;
- traduction éventuelle ;
- contrôle technique ;
- règles propres à l'immatriculation provisoire WW.

**Niveau : 🟡 À confirmer.**

## 16. Ordre conseillé pour développer l'OCR

### Priorité 1 — socle documentaire

1. classification du document ;
2. lisibilité et complétude ;
3. extraction normalisée ;
4. comparaison entre demande, véhicule et identité ;
5. statuts `CONFORME`, `NON_CONFORME`, `INDETERMINATE`, `NON_APPLICABLE` et `DOCUMENT_MANQUANT`.

### Priorité 2 — pièces déjà engagées

1. carte grise ;
2. CNI, passeport, permis et titre de séjour ;
3. contrôle technique ;
4. certificat de cession ;
5. justificatif de domicile.

### Priorité 3 — pièces spécialisées

1. déclaration de perte ou vol ;
2. plainte ;
3. COC ;
4. facture d'achat ;
5. attestations FFVE ou constructeur ;
6. document de modification technique ;
7. actes d'état civil ;
8. documents d'importation.

## 17. Questions courtes à faire valider par Manon

Au lieu de redemander toutes les règles, faire valider cette liste une seule fois :

1. Où se trouve la source officielle actuelle des pièces obligatoires par démarche : code, base de données ou back-office ?
2. Les 20 identifiants de la classe Demand sont documentés ci-dessus : quel champ du payload les transporte et comment le type duplicata générique 13 est-il utilisé ?
3. Quelles pièces sont obligatoires pour un CT standard et dans quels cas le contrôle technique est-il exigé ?
4. Quelles sont les règles exactes pour le justificatif de domicile : durée, hébergement et personne morale ?
5. Quelles pièces sont requises pour chaque sous-cas de CS ?
6. Quel document remplace les Cerfa supprimés pour la DA dans PROD-1109 ?
7. Quelles sont les règles distinctes pour VI UE, VI hors UE et WW ?
8. La présence d'une assurance doit-elle être contrôlée par document, attestation sur l'honneur ou donnée du formulaire ?
9. Quelles différences de nom sont acceptables : nom d'usage, nom marital, accents, ordre des prénoms ?
10. Pour chaque règle, l'absence doit-elle bloquer le dossier ou seulement déclencher une revue humaine ?

## 18. Structure de données conseillée

Exemple conceptuel initial : `demandType` y utilise une abréviation. Il ne définit pas le contrat réel de l’API ; pour le routage numérique, CT correspond à l’ID 1 dans la classe Demand.

```json
{
  "demandType": "CT",
  "demandSubtype": "STANDARD",
  "documents": [
    {
      "attachmentLabel": "carte grise",
      "detectedType": "REGISTRATION_CERTIFICATE",
      "classificationConfidence": 0.98,
      "readability": "CONFORME",
      "extractedFields": {},
      "controls": [
        {
          "code": "VEHICLE_VIN_MATCH",
          "status": "CONFORME",
          "expected": "...",
          "observed": "...",
          "source": "registrationCertificate",
          "message": "Le VIN correspond à la demande."
        }
      ]
    }
  ],
  "missingDocuments": [],
  "manualReviewRequired": false,
  "businessRulesVersion": "2026-08-26-v1"
}
```

## 19. Sources Jira principales

- PROD-698 — liste partielle des démarches
- PROD-1109 — corrections des pièces par démarche
- PROD-112 — duplicata
- PROD-1524 — CT sans carte grise
- PROD-1525 — description et pièces du CT sans carte grise
- PROD-1287 — correction d'erreur
- PROD-1332 — pièces pour la correction
- PROD-1560 — véhicule neuf
- PROD-1231 — véhicule de collection et changement technique
- PROD-1089 — W garage
- PROD-1576 — renvoi de carte grise
- PROD-85 — immatriculation provisoire WW

---

### Règle d'utilisation

Ne jamais transformer une ligne **🟡 À confirmer** en rejet automatique dans l'API. Tant que la règle n'est pas validée, utiliser une alerte ou une revue manuelle.
