# CEPC : identification, extraction et contrôle individuel

## Cause du résultat incomplet

Le CEPC utilisait uniquement `DrivingTestCertificateAnalysis` et le prompt
`certificat_permis_prompt.md`, limités à la phase 1. Le processeur n'appelait
aucun contrôle individuel et le schéma n'avait aucun champ `status`, `checks`
ou `validity`. Le résultat n'était pas filtré ou perdu dans `worker_test` :
celui-ci imprimait intégralement l'analyse disponible.

Un retour anticipé `CEPC_PHASE_1_ONLY` interrompait aussi le routage habituel de
phase 3. Il émettait une notification spécifique au CEPC, au lieu de rappeler
que la phase 3 de changement de titulaire n'était pas configurée. L'extrait
`app/demo/405_certificat_permis.md` s'arrête après le document 40 sans fin de
traitement ni erreur visible : il ne permet pas de confirmer la fin réelle de
l'exécution. Aucun job 405 réel n'a été relancé pour établir cette fin.

## Parcours obtenu

Les deux workers utilisent le parcours dossier existant : téléchargement et
préparation des sources → classification → `DrivingTestCertificateProcessor`
→ identification/extraction structurée → `evaluate_certificate` → résultat
individuel complet. Les PDF natifs multipages et les ensembles d'images restent
transmis ensemble. Les deux appels Bedrock existants (classification et
extraction) sont conservés ; aucun appel supplémentaire n'est ajouté pour la
phase 2. L'API `document_type=driving_test_certificate` utilise le même processeur
pour une extraction de type explicitement choisi suivie du contrôle local.

Le prompt d'extraction conserve ses données et observations. Il fournit en plus
les constats visuels `readability` et `completeness` (pages/zones visibles, sans
inventer de champs obligatoires). Un constat manquant ou incertain reste
indéterminé. Aucune exigence de portrait, verso ou numéro de permis physique
n'est appliquée. Aucun retour vers le prompt du permis définitif n'est effectué.

`DrivingTestCertificateResult` ajoute aux champs de phase 1 :

- `status` : `valid`, `invalid` ou `undetermined` ;
- `checks` : contrôles avec code, statut, motif, éléments justificatifs et pages ;
- `warnings` et `uncertainties` ;
- `validity` : date de référence, début explicite, borne de fin, règle, statut,
  explication et inclusion du dernier jour si elle est définie.

`data` reste un objet, les zéros initiaux sont conservés, et `confidence` reste
null lorsqu'aucun score n'est retourné. Les observations et constats visuels sont
conservés. La date de référence est injectable pour les tests et correspond par
défaut au jour du contrôle en Europe/Paris. L'identification n'est jamais une
validation métier. Les statuts de phase 2 alimentent les compteurs existants,
en complément des compteurs d'identification de `summary.phase1`.

## Règles disponibles et manquantes

La mention « à compter du 29/06/2026 pendant quatre mois » est conservée dans
`app/demo/405_permis_validité.md`. Le contrôle temporel utilise quatre mois
calendaires depuis le début de validité explicite, avec la fonction déterministe
`add_calendar_months` déjà utilisée pour le contrôle technique. Une fin de mois
est ramenée au dernier jour du mois cible. La date d'examen ne remplace jamais
le début de validité. Une date absente, illisible, contradictoire ou impossible
entraîne un contrôle temporel indéterminé.

Le dépôt ne définit pas :

- la liste métier des champs CEPC obligatoires ;
- les résultats d'examen acceptés pour ce contrôle individuel.

Le dernier jour est inclus, conformément à la règle métier confirmée par
l’utilisateur : la date de fin est valide jusqu’à ce jour inclus, puis expirée
le lendemain.

Les deux règles manquantes sont explicitement absentes par défaut dans
`DrivingTestCertificateRules`. Les contrôles concernés restent indéterminés.
Aucune règle de rejet n'est déduite du titre « attestation de réussite ».
Des règles explicitement fournies au contrôleur permettent un résultat conforme
ou non conforme ; les tests utilisent un jeu de règles déclaré pour vérifier
ces branches, sans prétendre que ces règles sont définies en production.

Au 14/10/2026, le cas 405 (début et examen 29/06/2026, résultat favorable,
catégorie B, restriction 01.06) a une borne calculée au 29/10/2026 et son contrôle
temporel passe. Le statut complet par défaut reste indéterminé à cause des
règles manquantes. Après le 29/10/2026, le contrôle temporel échoue pour
expiration. Au 29/10/2026 exactement, le contrôle temporel passe (dernier jour inclus).
Les autres règles manquantes restent signalées séparément.

## Logs, erreurs et phase 3

Le worker affiche l'identification et le statut individuel, puis tout le JSON
incluant données, contrôles, validité, motifs, avertissements et incertitudes.
Les logs INFO du service affichent aussi le résultat structuré CEPC avec le
masquage existant des secrets et URL. Les erreurs techniques conservent leur
cause et leur étape, notamment `individual_compliance` ; elles ne deviennent
pas des non-conformités et les autres pièces continuent d'être traitées.
L'extraction reste disponible dans `rawResponse` si le contrôle local échoue.

Aucune nouvelle phase 3 n'est ajoutée. Pour un dossier contenant un CEPC, elle
reste explicitement non exécutée (`CEPC_PHASE_3_NOT_CONFIGURED`). La raison
habituelle du type de démarche est conservée quand son prompt n'est pas
configuré, notamment le changement de titulaire du dossier 405. Pour une route
configurée, la raison précise que la prise en compte globale du CEPC n'est pas
configurée. L'affichage dit « Phase 3 non exécutée », puis donne la raison.
Aucun fichier, bloc ou rattachement n'est déplacé et aucune migration n'est créée.

## Vérification

`test_driving_test_certificate.py` : 20 tests d'intégration avec réponses
Bedrock simulées (routage, processeur, PDF/images, erreurs, contrat, affichage,
logs, permis physique inchangé).

`test_cepc_compliance.py` : 11 tests à dates fixes (cas 405, règles manquantes,
conformité avec règles explicites, expiration, bornes inclusives/exclusives,
fins de mois bissextiles, date absente/illisible, conservation des données,
score réellement fourni, erreur locale et message final de phase 3).

Aucun essai Bedrock réel ni relance réelle du dossier 405 effectué. Les sources
visuelles des tests d'intégration sont synthétiques : les tests vérifient les
pages transmises et le comportement avec réponses simulées, pas la précision
de reconnaissance d'un modèle réel.
