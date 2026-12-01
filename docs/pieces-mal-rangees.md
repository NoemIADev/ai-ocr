# Pièces déposées dans le mauvais bloc

Le parcours dossier (`review_documents`, utilisé par les workers normal et test)
classifie désormais chaque pièce, même lorsque le libellé du bloc est connu.
Il utilise une seule classification puis l'analyse spécialisée correspondant à
la nature détectée. Les fichiers sont téléchargés et préparés une seule fois ;
les PDF natifs multipages et les ensembles de pages ou faces restent transmis
ensemble aux deux appels. Cela ajoute un appel de classification aux anciens
parcours qui déduisaient le type du libellé.

Les résultats conservent `id`, `filename`, `classification` et un objet Pydantic
`routing` : `attachmentId`, `depositLabel`, `expectedType`, `detectedType`,
`misplaced`, `declaredRole`, `resolvedRole`, `roleStatus`. `expectedType` désigne
le type suggéré par le dépôt, et non plus le type choisi pour l'analyse.
`misplaced=null` signifie que la comparaison de types n'est pas possible.
Le rôle reste `UNKNOWN` / `TO_VERIFY` en analyse individuelle : seule la phase 3
a le contexte pour établir ce rôle, qu'elle explicite dans ses contrôles avec
les identifiants sources. Le rôle déclaré n'est jamais une attribution certaine.

Les prompts changement d'adresse et CSA recherchent les pièces candidates dans
tous les blocs avant de conclure à un justificatif manquant. Un permis dans le
bloc JDD ne devient pas un JDD. Le besoin de domicile reste à couvrir par un
véritable justificatif, où qu'il soit déposé. La validité individuelle, les
règles de la démarche et l'attribution titulaire/hébergeur restent exigées.
Un décalage de rangement seul ne constitue pas une non-conformité.

`UNKNOWN` / `OTHER` produit une erreur explicite `unsupported_document`.
Les erreurs techniques et les réponses invalides gardent leurs catégories.
Le validateur phase 3 interdit une conclusion `COMPLIANT` ou une validation
automatique en présence d'une analyse échouée ou d'une classification non
exploitable ou d'une analyse indéterminée ; il conserve le statut de repli `MANUAL_REVIEW_REQUIRED`.
Les blocs sans référence gardent `missing_document`, dont le prompt doit
interpréter la portée après recherche dans l'ensemble du dossier.

Aucun fichier n'est déplacé, aucun rattachement n'est modifié et aucun schéma
BDD n'est ajouté. Les métadonnées suivent uniquement la sérialisation des
résultats existante. L'API OCR immédiate, où le client indique explicitement
le type et qui ne traite pas les blocs d'un dossier, conserve son contrat.

## Vérification locale

Tests ciblés : `test_misplaced_documents.py`, `test_vehicle_insurance.py` et
`test_ffve.py` (33 tests au total). Bedrock est simulé. Les tests vérifient le
routage, les données transmises au contrôle global, les instructions de sélection
dans les prompts et les protections contre une validation automatique erronée.
Ils ne prouvent pas les décisions métier d'un modèle réel : les scénarios de
blocs inversés, JDD absent/ailleurs et attribution d'hébergeur restent à vérifier
sur des pièces réelles avec Bedrock. Aucun appel Bedrock réel n'a été effectué.

La suite complète présente 16 erreurs déjà présentes sur HEAD avant ces
changements (modules historiques absents, anciennes interfaces PDF et exemple
de contrat phase 3 incomplet). Ces problèmes ne sont pas corrigés ici.
