**# Reconnaissance et analyse d’une carte nationale d’identité française**

**## 1. Objectif**

Cette documentation décrit les règles permettant à un système d’analyse documentaire basé sur **\*\*OpenCV + Claude Vision via Amazon Bedrock\*\*** de :

1\. déterminer si une image représente une carte nationale d’identité française (CNI) ;

2\. identifier le modèle du document ;

3\. détecter le recto et le verso ;

4\. extraire les informations importantes ;

5\. effectuer des contrôles de cohérence ;

6\. préparer les comparaisons avec le titulaire ou le cotitulaire d’une carte grise.

\> **\*\*Limite importante :\*\*** l’analyse d’une photographie permet de reconnaître un document et de vérifier la cohérence des informations visibles. Elle ne permet pas, à elle seule, de certifier l’authenticité de la carte.

Le périmètre de cette première version concerne uniquement la **\*\*carte nationale d’identité française\*\***. Les passeports, permis de conduire, titres de séjour et cartes d’identité étrangères doivent être classés séparément.

**---**

**## 2. Modèles de CNI à prendre en charge**

Les deux principaux modèles à gérer dans le pipeline sont la CNI électronique introduite en 2021 et l’ancienne CNI plastifiée introduite en 1994.

\| Caractéristique | CNI électronique | Ancienne CNI plastifiée |

\|---|---|---|

\| Valeur technique conseillée | CNI\_ELECTRONIC\_2021 | CNI\_LAMINATED\_1994 |

\| Référence PRADO | FRA-BO-03001 | FRA-BO-02002 |

\| Première délivrance | 15 mars 2021 | 1er octobre 1994 |

\| Format | Carte bancaire, type TD1 | Grand format plastifié |

\| Dimensions | Environ 85,6 × 54 mm | 105 × 74 mm |

\| Langues visibles | Français et anglais | Principalement français |

\| Composant électronique | Oui | Non |

\| Zone MRZ | Oui, au verso | Oui |

\| Cachet électronique visible | Oui | Non |

\| Validité habituelle | 10 ans | 10 ou 15 ans selon la situation |

Le registre PRADO répertorie également des modèles français plus anciens. Si l’un de ces modèles est détecté, il est préférable de retourner **\*\*CNI\_LEGACY\_OTHER\*\*** ou **\*\*UNKNOWN\*\*** plutôt que de le confondre avec le modèle de 1994.

**### 2.1. CNI électronique de 2021**

Principaux éléments visuels :

\- format d’une carte bancaire ;

\- mention « RÉPUBLIQUE FRANÇAISE » ;

\- titre bilingue « CARTE NATIONALE D’IDENTITÉ / IDENTITY CARD » ;

\- drapeau européen et code pays FR ;

\- photographie du titulaire ;

\- informations d’identité en français et en anglais ;

\- symbole indiquant la présence d’un composant électronique ;

\- signature du titulaire ;

\- zone de lecture automatique MRZ au verso ;

\- cachet électronique visible au verso ;

\- numéro du document et numéro de support.

La puce contient notamment les données d’état civil, les dates du document, son numéro, l’adresse, la photographie et deux empreintes digitales. Ces données ne sont pas accessibles depuis une simple photographie de la carte.

**### 2.2. CNI plastifiée de 1994**

Principaux éléments visuels :

\- format plus grand qu’une carte bancaire ;

\- dimensions de 105 × 74 mm ;

\- support papier placé sous polymère ;

\- coins arrondis ;

\- fond bleu-vert ;

\- mentions « RÉPUBLIQUE FRANÇAISE » et « CARTE NATIONALE D’IDENTITÉ » ;

\- photographie du titulaire ;

\- informations d’état civil ;

\- adresse ;

\- numéro du document ;

\- dates de délivrance et de fin de validité ;

\- zone de lecture automatique.

**---**

**## 3. Reconnaître une CNI française**

La présence d’une photographie ou des mots « République française » ne suffit pas. La classification doit reposer sur plusieurs indices concordants.

**### 3.1. Indices forts**

\- titre « CARTE NATIONALE D’IDENTITÉ » ;

\- titre bilingue « CARTE NATIONALE D’IDENTITÉ / IDENTITY CARD » pour le modèle 2021 ;

\- pays émetteur identifié comme la France : FRA, FR ou « RÉPUBLIQUE FRANÇAISE » ;

\- structure générale correspondant à un modèle français connu ;

\- photographie intégrée au document ;

\- présence des champs nom, prénoms, date de naissance, sexe et nationalité ;

\- numéro de document ;

\- zone MRZ compatible avec une carte d’identité française ;

\- cohérence entre les informations imprimées et celles de la MRZ ;

\- pour le modèle 2021 : format bancaire, symbole de puce et cachet électronique visible ;

\- pour le modèle 1994 : grand format plastifié et présentation historique française.

**### 3.2. Éléments d’exclusion**

Le document ne doit pas être classé comme CNI française si des éléments lisibles montrent qu’il s’agit :

\- d’un passeport ;

\- d’un permis de conduire ;

\- d’un titre de séjour ;

\- d’une carte Vitale ;

\- d’une carte professionnelle ;

\- d’une carte d’identité émise par un autre pays ;

\- d’une photocopie contenant plusieurs documents impossibles à isoler ;

\- d’un document fictif ou d’un spécimen clairement identifié comme tel.

**### 3.3. Règle de décision recommandée**

Retourner **\*\*MATCH\*\*** uniquement si :

\- le titre ou la nature du document est identifiable ;

\- la France est identifiée comme pays émetteur ;

\- au moins deux autres indices structurels concordent ;

\- aucune contradiction forte n’est détectée.

Retourner **\*\*NOT\_MATCH\*\*** lorsqu’un autre type de document ou un autre pays est clairement identifié.

Retourner **\*\*UNKNOWN\*\*** lorsque :

\- l’image est trop floue ou trop sombre ;

\- le document est fortement recadré ;

\- les mentions principales sont cachées ;

\- une seule petite partie de la carte est visible ;

\- les indices sont insuffisants ou contradictoires.

Exemple de statut de classification :

\~\~\~text

MATCH      = CNI française reconnue avec plusieurs indices concordants

NOT\_MATCH  = autre document clairement reconnu

UNKNOWN    = qualité ou informations insuffisantes

\~\~\~

**---**

**## 4. Détection du recto et du verso**

Le système doit identifier séparément chaque face reçue.

Valeurs conseillées :

\~\~\~text

FRONT

BACK

UNKNOWN\_SIDE

\~\~\~

Il faut ensuite vérifier :

\- si le recto est présent ;

\- si le verso est présent ;

\- si les deux images semblent appartenir au même document ;

\- si une même face n’a pas été envoyée deux fois ;

\- si chaque image contient une carte complète et exploitable.

Pour les comparaisons recto-verso, utiliser en priorité les informations communes ou liées : numéro du document, identité, dates, modèle, format et données MRZ.

**---**

**## 5. Informations à extraire**

**### 5.1. Champs prioritaires**

\| Groupe | Champ technique | Description |

\|---|---|---|

\| Titulaire | birth\_name | Nom de naissance |

\| Titulaire | usage\_name | Nom d’usage, s’il est présent |

\| Titulaire | given\_names | Tous les prénoms visibles, dans l’ordre imprimé |

\| Titulaire | birth\_date | Date de naissance |

\| Titulaire | birth\_place | Lieu de naissance |

\| Titulaire | nationality | Nationalité, généralement FRA |

\| Titulaire | sex | Sexe indiqué sur le document |

\| Document | document\_number | Numéro de la carte |

\| Document | support\_number | Numéro de support, s’il est lisible |

\| Document | issued\_on | Date de délivrance |

\| Document | printed\_expires\_on | Date de fin de validité imprimée |

\| Document | effective\_expires\_on | Date de fin de validité réellement applicable |

\| Document | model | Modèle reconnu |

\| Document | detected\_sides | Faces reçues et reconnues |

**### 5.2. Champs secondaires**

Ces champs peuvent être récupérés s’ils sont utiles au métier :

\- adresse imprimée ;

\- taille ;

\- présence de la photographie ;

\- présence de la signature ;

\- présence de la MRZ ;

\- contenu décodé de la MRZ ;

\- présence du cachet électronique visible ;

\- présence du symbole de composant électronique.

\> L’adresse inscrite sur une CNI ne constitue pas une preuve certaine de l’adresse actuelle. Le justificatif de domicile doit rester la référence pour contrôler l’adresse d’un dossier.

**### 5.3. Données brutes et normalisées**

Pour les noms, prénoms et lieux, conserver deux représentations :

\- **\*\*raw\_value\*\*** : valeur telle qu’elle apparaît sur le document ;

\- **\*\*normalized\_value\*\*** : valeur normalisée pour les comparaisons.

La normalisation peut :

\- convertir en majuscules ;

\- supprimer les accents ;

\- uniformiser les espaces ;

\- uniformiser les apostrophes et les tirets ;

\- supprimer les espaces en début et fin de chaîne.

La valeur brute ne doit jamais être remplacée par la valeur normalisée.

**---**

**## 6. Contrôles de cohérence**

**### 6.1. Contrôles sur les données**

\- la date de naissance doit être antérieure à la date de délivrance ;

\- la date de délivrance doit être antérieure à la date d’expiration ;

\- le numéro visible doit correspondre au numéro décodé dans la MRZ lorsqu’il y figure ;

\- le nom et les prénoms visibles doivent être cohérents avec la MRZ ;

\- la date de naissance doit être cohérente avec la MRZ ;

\- le sexe doit être cohérent avec la MRZ ;

\- la nationalité attendue doit être française ;

\- le type de document et l’État émetteur de la MRZ doivent être cohérents avec la classification ;

\- les chiffres de contrôle de la MRZ doivent être vérifiés lorsqu’ils sont lisibles.

Une MRZ valide confirme principalement la bonne lecture et la cohérence mathématique des données. Elle ne prouve pas que le document est authentique.

**### 6.2. Contrôle du format MRZ et distinction entre zone illisible et zone tronquée**

Le contrôle doit dépendre du modèle de carte détecté :

\- pour la **\*\*CNI électronique de 2021\*\***, la MRZ est au format **\*\*TD1\*\*** : **\*\*3 lignes de 30 caractères chacune\*\*** ;

\- pour la **\*\*CNI plastifiée de 1994\*\***, la MRZ est au format **\*\*TD2\*\*** : **\*\*2 lignes de 36 caractères chacune\*\***.

Le comptage inclut les caractères de remplissage **\*\*`<`\*\***. Les seuls caractères attendus dans une MRZ normalisée sont :

\- les lettres majuscules de **\*\*A à Z\*\*** ;

\- les chiffres de **\*\*0 à 9\*\*** ;

\- le caractère de remplissage **\*\*`<`\*\***.

Pour contrôler le format :

1\. conserver les lignes brutes telles qu’elles ont été lues ;

2\. convertir les lettres en majuscules pour la validation ;

3\. supprimer uniquement les espaces parasites ajoutés par l’OCR ;

4\. ne jamais supprimer les caractères **\*\*`<`\*\***, car ils comptent dans la longueur ;

5\. ne pas corriger automatiquement les confusions **\*\*O/0\*\***, **\*\*I/1\*\***, **\*\*B/8\*\*** ou **\*\*S/5\*\*** sans validation par les chiffres de contrôle ;

6\. comparer le nombre de lignes et la longueur de chaque ligne au format attendu pour le modèle détecté.

La MRZ doit être considérée comme **\*\*complète\*\*** lorsque le nombre de lignes et leurs longueurs correspondent au format attendu, même si un chiffre de contrôle est invalide ou si une donnée est incohérente. Dans ce cas, signaler l’erreur appropriée, mais ne pas conclure que la carte est tronquée.

Une longueur incorrecte ne suffit pas à prouver que l’image est tronquée : un caractère peut simplement avoir été omis ou mal reconnu par l’OCR.

Utiliser les règles suivantes :

\- si toutes les lignes sont visibles et respectent le format attendu, retourner **\*\*mrz\_complete = true\*\*** et **\*\*mrz\_zone\_cropped = false\*\*** ;

\- si la zone entière est visible mais que certains caractères ne sont pas lisibles ou que les longueurs obtenues sont incertaines, retourner **\*\*mrz\_complete = null\*\***, **\*\*mrz\_readable = false\*\*** et l’avertissement **\*\*MRZ\_UNREADABLE\*\*** ;

\- retourner **\*\*mrz\_complete = false\*\*** et **\*\*mrz\_zone\_cropped = true\*\*** uniquement lorsqu’une partie de la zone MRZ est visiblement hors cadre, masquée ou physiquement coupée sur l’image ;

\- si le nombre de lignes ou leur longueur ne correspond pas au modèle alors que toute la zone est visible et lisible, retourner **\*\*MRZ\_FORMAT\_INVALID\*\***, sans utiliser **\*\*MRZ\_ZONE\_CROPPED\*\*** ;

\- si la MRZ est complète mais que les chiffres de contrôle échouent, retourner **\*\*MRZ\_CHECK\_FAILED\*\***, sans déclarer le document incomplet ;

\- si la MRZ complète est cohérente avec les données visuelles, elle constitue un indice fort que le verso est entièrement exploitable.

Ne jamais retourner **\*\*document\_complete = false\*\*** ou **\*\*cropped\_document = true\*\*** sur la seule impression visuelle que la carte est cadrée de près lorsque la MRZ respecte entièrement le format attendu et que toutes les zones obligatoires sont visibles.

La présence d’une MRZ complète ne remplace cependant pas le contrôle des deux faces : le document complet exige toujours les faces et zones obligatoires attendues pour le modèle.

**### 6.3. Contrôles sur les images**

\- les quatre coins du document sont visibles ;

\- le document n’est pas fortement recadré ;

\- le texte principal est lisible ;

\- la photographie est visible ;

\- il n’y a pas de reflet bloquant ;

\- le niveau de flou reste acceptable ;

\- la luminosité et le contraste permettent l’analyse ;

\- aucune zone importante n’est cachée par un doigt ou un objet ;

\- la perspective peut être corrigée sans déformation excessive.

**### 6.4. Contrôles recto-verso**

\- les deux faces correspondent au même modèle ;

\- les dimensions et proportions sont compatibles ;

\- le numéro du document et les données MRZ sont cohérents avec les données visibles ;

\- aucune contradiction majeure n’existe entre les faces ;

\- les deux images ne montrent pas la même face.

**### 6.5. Correspondance avec le dossier carte grise**

Dans le projet de traitement des cartes grises, vérifier notamment :

\- la correspondance entre le nom de la CNI et le titulaire ou cotitulaire de la carte grise ;

\- la correspondance avec le nom et les prénoms saisis dans la demande ;

\- la date de naissance lorsqu’elle est disponible dans le dossier ;

\- la validité de la pièce d’identité ;

\- la présence des deux faces attendues ;

\- la lisibilité des informations nécessaires.

Une différence mineure de casse, d’accent, de tiret ou d’espace ne doit pas provoquer automatiquement un rejet. Une différence de nom peut également être expliquée par la présence d’un nom d’usage.

**---**

**## 7. Gestion de la validité**

Le système doit conserver deux dates distinctes :

\~\~\~text

printed\_expires\_on   = date inscrite sur la carte

effective\_expires\_on = date réellement applicable après application des règles

\~\~\~

**### 7.1. Nouveau modèle au format carte bancaire**

La CNI électronique est valable 10 ans.

**### 7.2. Ancien modèle grand format**

La durée peut être de 10 ou 15 ans selon l’âge du titulaire et la date de délivrance.

Cas principaux :

\- carte délivrée à une personne mineure : validité de 10 ans ;

\- ancien modèle délivré à une personne majeure en 2014 ou après : validité de 15 ans ;

\- certaines cartes délivrées avant 2014 à une personne majeure et encore valides au 1er janvier 2014 ont été prolongées automatiquement de 5 ans.

Dans ce dernier cas, la nouvelle date d’expiration n’est pas imprimée sur la carte. Le système ne doit donc pas considérer automatiquement le document comme expiré uniquement à partir de la date visible.

Si les informations disponibles ne permettent pas d’appliquer la règle avec certitude, retourner :

\~\~\~json

{

  "currently\_valid": null,

  "validity\_status": "REQUIRES\_RULE\_CHECK"

}

\~\~\~

**---**

**## 8. Structure JSON conseillée**

\~\~\~json

{

  "classification\_status": "MATCH",

  "is\_french\_identity\_card": true,

  "classification": "FRENCH\_NATIONAL\_ID\_CARD",

  "model": "CNI\_ELECTRONIC\_2021",

  "detected\_sides": ["FRONT", "BACK"],

  "document\_complete": true,

  "holder": {

    "birth\_name": {

      "raw\_value": "DUPONT",

      "normalized\_value": "DUPONT"

    },

    "usage\_name": null,

    "given\_names": [

      {

        "raw\_value": "Marie",

        "normalized\_value": "MARIE"

      },

      {

        "raw\_value": "Louise",

        "normalized\_value": "LOUISE"

      }

    ],

    "birth\_date": "1995-06-24",

    "birth\_place": {

      "raw\_value": "Paris",

      "normalized\_value": "PARIS"

    },

    "nationality": "FRA",

    "sex": "F"

  },

  "document": {

    "document\_number": "XXXXXXXXX",

    "support\_number": null,

    "issued\_on": "2023-04-12",

    "printed\_expires\_on": "2033-04-11",

    "effective\_expires\_on": "2033-04-11",

    "address": null,

    "height\_cm": 168

  },

  "checks": {

    "mrz\_present": true,

    "mrz\_readable": true,

    "mrz\_format": "TD1",

    "mrz\_line\_count": 3,

    "mrz\_line\_lengths": [30, 30, 30],

    "mrz\_characters\_valid": true,

    "mrz\_complete": true,

    "mrz\_zone\_cropped": false,

    "mrz\_check\_digits\_valid": true,

    "visual\_mrz\_consistent": true,

    "front\_back\_consistent": true,

    "currently\_valid": true,

    "holder\_matches\_demand": true,

    "holder\_matches\_registration\_document": true,

    "authenticity\_status": "NOT\_VERIFIED"

  },

  "image\_quality": {

    "front\_usable": true,

    "back\_usable": true,

    "blur\_detected": false,

    "blocking\_glare\_detected": false,

    "cropped\_document": false

  },

  "confidence": 0.97,

  "reasons": [

    "Titre officiel français détecté",

    "Structure compatible avec la CNI électronique de 2021",

    "MRZ cohérente avec les informations visibles"

  ],

  "warnings": []

}

\~\~\~

**---**

**## 9. Valeurs d’énumération recommandées**

**### Classification**

\~\~\~text

FRENCH\_NATIONAL\_ID\_CARD

OTHER\_IDENTITY\_CARD

PASSPORT

DRIVING\_LICENCE

RESIDENCE\_PERMIT

OTHER\_DOCUMENT

UNKNOWN

\~\~\~

**### Modèle**

\~\~\~text

CNI\_ELECTRONIC\_2021

CNI\_LAMINATED\_1994

CNI\_LEGACY\_OTHER

UNKNOWN

\~\~\~

**### Statut d’authenticité**

\~\~\~text

NOT\_VERIFIED

SUSPICIOUS

MANUAL\_REVIEW\_REQUIRED

\~\~\~

Le statut **\*\*AUTHENTIC\*\*** ne doit pas être retourné uniquement à partir de l’analyse d’une photographie.

**### Avertissements possibles**

\~\~\~text

FRONT\_MISSING

BACK\_MISSING

SIDE\_UNKNOWN

IMAGE\_TOO\_BLURRY

IMAGE\_TOO\_DARK

BLOCKING\_GLARE

DOCUMENT\_CROPPED

MRZ\_MISSING

MRZ\_UNREADABLE

MRZ\_FORMAT\_INVALID

MRZ\_ZONE\_CROPPED

MRZ\_CHECK\_FAILED

VISUAL\_MRZ\_MISMATCH

FRONT\_BACK\_MISMATCH

DOCUMENT\_EXPIRED

VALIDITY\_RULE\_REQUIRES\_REVIEW

HOLDER\_MISMATCH

MODEL\_UNKNOWN

MANUAL\_REVIEW\_REQUIRED

\~\~\~

**---**

**## 10. Règles à intégrer au prompt Claude**

Claude doit respecter les règles suivantes :

1\. Ne jamais inventer une information illisible.

2\. Retourner **\*\*null\*\*** pour une donnée absente ou illisible.

3\. Retourner **\*\*UNKNOWN\*\*** lorsqu’une classification ou un contrôle reste incertain.

4\. Conserver les noms, prénoms et lieux tels qu’ils sont imprimés.

5\. Fournir séparément les valeurs normalisées destinées aux comparaisons.

6\. Ne pas confondre le nom de naissance et le nom d’usage.

7\. Ne pas considérer la carte comme authentique uniquement d’après son apparence.

8\. Ne pas considérer la présence visuelle d’un cachet électronique comme une validation cryptographique.

9\. Signaler un recto ou un verso manquant.

10\. Valider le format de la MRZ selon le modèle : TD1 avec 3 lignes de 30 caractères pour la CNI 2021, TD2 avec 2 lignes de 36 caractères pour la CNI plastifiée de 1994. Le comptage inclut le caractère `<`.

11\. Ne pas déclarer la carte incomplète ou tronquée si la MRZ possède le nombre de lignes et le nombre de caractères attendus et si les zones obligatoires sont visibles.

12\. Ne déclarer `MRZ_ZONE_CROPPED` que lorsqu’une partie de la MRZ est visiblement hors cadre, masquée ou coupée. Si la zone est visible mais mal lue, utiliser `MRZ_UNREADABLE` ou `MRZ_FORMAT_INVALID`.

13\. Distinguer la complétude de la MRZ, la validité de son format, la réussite des chiffres de contrôle et sa cohérence avec les données visibles.

14\. Justifier la classification avec des indices effectivement visibles.

15\. Ne pas rejeter automatiquement une ancienne carte à partir de la seule date d’expiration imprimée.

16\. Ne pas utiliser l’adresse de la CNI comme preuve certaine de l’adresse actuelle.

17\. Retourner un avertissement lorsqu’une vérification humaine est nécessaire.

Exemple d’instruction centrale :

\~\~\~text

Tu analyses une ou plusieurs images afin de déterminer si elles représentent

une carte nationale d’identité française. Base ta décision sur plusieurs

indices concordants. Ne conclus jamais à l’authenticité du document à partir

de son apparence. Si une donnée est illisible ou incertaine, retourne null ou

UNKNOWN et ajoute un avertissement. Ta réponse doit respecter strictement le

schéma JSON fourni.

\~\~\~

**---**

**## 11. Prétraitement OpenCV recommandé**

Le prétraitement doit améliorer la lisibilité sans transformer excessivement le document :

1\. corriger l’orientation ;

2\. détecter les limites de la carte ;

3\. corriger la perspective ;

4\. corriger une légère inclinaison ;

5\. améliorer modérément le contraste ;

6\. réduire le bruit sans effacer les petits caractères ;

7\. conserver une version couleur pour les éléments visuels et de sécurité ;

8\. mesurer le flou, la luminosité et le contraste ;

9\. limiter la taille et le poids de l’image avant l’appel à Bedrock ;

10\. ne jamais rogner automatiquement la MRZ, le numéro du document ou les bords de la carte.

Il est conseillé d’envoyer à Claude :

\- l’image couleur corrigée ;

\- le résultat des mesures de qualité ;

\- le type de face attendu, s’il est connu ;

\- les deux faces dans le même appel lorsqu’elles appartiennent au même document.

**---**

**## 12. Données sensibles et journalisation**

Une carte d’identité contient des données personnelles sensibles. En production :

\- ne pas écrire l’image complète dans les logs ;

\- masquer le numéro du document dans les journaux ;

\- ne pas journaliser l’adresse complète ;

\- ne pas conserver les réponses brutes plus longtemps que nécessaire ;

\- limiter les accès aux fichiers et résultats ;

\- journaliser plutôt les statuts, niveaux de confiance et codes d’avertissement ;

\- prévoir une durée de conservation et une procédure de suppression adaptées.

Exemple de journal acceptable :

\~\~\~text

document\_type=FRENCH\_NATIONAL\_ID\_CARD

model=CNI\_ELECTRONIC\_2021

sides=FRONT,BACK

document\_number=\*\*\*\*\*\*123

classification\_confidence=0.97

warnings=[]

\~\~\~

**---**

**## 13. Sources officielles**

Sources vérifiées le **\*\*23 septembre 2026\*\*** :

\- [PRADO — modèles français de cartes d’identité]\(https\://www\.consilium.europa.eu/prado/en/prado-documents/fra/b/docs-per-category.html)

\- [PRADO — ancienne CNI française de 1994, FRA-BO-02002]\(https\://www\.consilium.europa.eu/prado/fr/FRA-BO-02002/index.html)

\- [PRADO — CNI électronique française de 2021, FRA-BO-03001]\(https\://www\.consilium.europa.eu/prado/en/FRA-BO-03001/index.html)

\- [Légifrance — décret instituant la carte nationale d’identité]\(https\://www\.legifrance.gouv.fr/loda/id/JORFTEXT000000848756)

\- [Ministère de l’Intérieur — puce de la nouvelle carte nationale d’identité]\(https\://www\.interieur.gouv.fr/actualites/actualites-du-ministere/nouvelle-carte-nationale-didentite/puce-de-nouvelle-carte)

\- [Service-Public — durée de validité d’une carte d’identité]\(https\://www\.service-public.gouv.fr/particuliers/vosdroits/F35005)

\- [OACI — Doc 9303, partie 5, documents de format TD1]\(https\://www\.icao.int/sites/default/files/publications/DocSeries/9303\_p5\_cons\_en.pdf)

\- [OACI — Doc 9303, partie 6, documents de format TD2]\(https\://www\.icao.int/sites/default/files/publications/DocSeries/9303\_p6\_cons\_en.pdf)
