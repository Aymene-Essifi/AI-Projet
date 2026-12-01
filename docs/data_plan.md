# Plan de constitution du jeu de données MaintiDoc

> **Plan validé.** La source de vérité est `data/universe.json`. Les documents
> produits à partir de celle-ci sont exclusivement synthétiques ; ils ne sont pas
> des documents de maintenance à utiliser sur un équipement réel.

## 1. Principes

- Utiliser exclusivement des équipements, modèles, incidents, documents et personnes
  fictifs, sans logos, noms de fabricants ni reproduction de document réel.
- Préfixer les identifiants par leur famille pour rendre les références traçables et
  éviter de confondre les codes synthétiques avec ceux d'un fabricant.
- Traiter les alarmes, voyants, pièces et procédures comme des éléments d'un scénario
  pédagogique : ils ne décrivent ni diagnostic confirmé ni consigne applicable au réel.
- Relier chaque réponse attendue à une source synthétique identifiable (document,
  révision, page et élément) ; représenter les informations absentes comme absentes.
- N'inclure ni données personnelles ni secrets. Ne pas envoyer de données à un
  équipement ou à un service de maintenance réel.
- Signaler explicitement les incertitudes, ambiguïtés et informations propres à un
  modèle, au lieu de leur attribuer une valeur non documentée.

## 2. Familles et modèles proposés

Les codes ci-dessous sont des identifiants pédagogiques proposés, pas des références
commerciales.

| Code de famille | Famille fictive | Modèle fictif proposé |
|---|---|---|
| `PMP` | Pompe de transfert de liquide | `PMP-M01` — pompe de transfert, configuration standard |
| `PMP` | Pompe de transfert de liquide | `PMP-M02` — pompe de transfert, configuration renforcée |
| `CMP` | Compresseur d'air à vis | `CMP-M01` — compresseur, configuration standard |
| `CMP` | Compresseur d'air à vis | `CMP-M02` — compresseur, configuration renforcée |

« Standard » et « renforcée » sont des distinctions narratives pour séparer les
scénarios et éprouver la recherche. Elles ne désignent pas une puissance, une pression,
une capacité ou une performance mesurée. Toute variante non confirmée dans les
documents devra mener à une clarification, pas à une supposition.

## 3. Alarmes et voyants proposés

Les codes et significations suivants sont inventés pour le jeu. Les conditions sont
qualitatives ; aucune valeur seuil ou durée n'est définie dans ce plan.

| Code synthétique | Famille | Signification fictive | Voyant associé proposé |
|---|---|---|---|
| `PMP-A01` | Pompe (`PMP`) | Débit de transfert absent | Ambre clignotant |
| `PMP-A02` | Pompe (`PMP`) | Charge moteur anormale | Rouge fixe |
| `PMP-A03` | Pompe (`PMP`) | Pression de sortie élevée | Ambre fixe |
| `PMP-A04` | Pompe (`PMP`) | Température de palier élevée | Rouge clignotant |
| `CMP-A01` | Compresseur (`CMP`) | Température de refoulement élevée | Rouge fixe |
| `CMP-A02` | Compresseur (`CMP`) | Pression du circuit d'huile basse | Rouge clignotant |
| `CMP-A03` | Compresseur (`CMP`) | Différentiel du séparateur élevé | Ambre fixe |
| `CMP-A04` | Compresseur (`CMP`) | Anomalie d'évacuation des condensats | Ambre clignotant |

Un voyant **vert fixe** peut être représenté comme l'état fictif « alimentation
présente / système disponible » dans les deux familles, sans code d'alarme associé.
Un voyant **éteint** signifie seulement qu'aucun voyant n'est observé dans l'image :
il ne prouve pas l'absence de panne. Une couleur ou un clignotement illisible doit
conduire à une demande de clarification.

Chaque modèle pourra documenter uniquement les alarmes qui lui sont explicitement
attribuées. Si les documents associent volontairement un même code visuel à des
significations différentes selon le modèle, la réponse correcte dépendra de
l'identification du modèle et citera la documentation pertinente.

## 4. Pièces fictives

| Identifiant | Famille | Pièce synthétique |
|---|---|---|
| `PMP-P01` | Pompe (`PMP`) | Moteur d'entraînement |
| `PMP-P02` | Pompe (`PMP`) | Roue de transfert |
| `PMP-P03` | Pompe (`PMP`) | Garniture d'étanchéité |
| `PMP-P04` | Pompe (`PMP`) | Capteur de pression de sortie |
| `PMP-P05` | Pompe (`PMP`) | Palier |
| `CMP-P01` | Compresseur (`CMP`) | Moteur d'entraînement |
| `CMP-P02` | Compresseur (`CMP`) | Élément de compression |
| `CMP-P03` | Compresseur (`CMP`) | Élément séparateur |
| `CMP-P04` | Compresseur (`CMP`) | Capteur de pression d'huile |
| `CMP-P05` | Compresseur (`CMP`) | Dispositif d'évacuation des condensats |

L'affectation des pièces aux modèles, leur compatibilité et tout lien avec une alarme
devront être établis dans les données synthétiques et référencés dans une source ; ils
ne seront pas déduits du seul nom d'une pièce.

## 5. Corpus généré et relations

Le cahier des charges vise 30 à 50 documents pour deux familles. Le corpus de
référence produit contient exactement 40 PDF fictifs :

- 2 manuels de famille et 1 répertoire de référence ;
- 8 fiches de codes d'alarme et 8 fiches de procédures (une par procédure et famille) ;
- 4 plaques de modèles et 10 fiches de pièces ;
- 2 fiches contradictoires, 1 ancienne version de manuel et 1 fiche d'information absente ;
- 2 exercices de voyants visuellement similaires et 1 index synthétique.

Chaque élément préparé portera au minimum un identifiant de document et de révision,
une page et un identifiant d'élément. Chaque page contient également les métadonnées
de document, de version et de page. Les numéros de série des plaques sont fictifs et
dérivés de la seed de l'univers.

Le générateur `scripts/generate_documents.py` produit les 40 PDF dans
`data/generated/`. Le script `scripts/generate_scanned_versions.py` produit, dans
`data/scanned/`, une copie raster dégradée de chaque PDF pour éprouver l'OCR. Le
manifeste de scans consigne les fichiers sources, les versions, les paramètres et les
seeds par page. Les deux générations sont reproductibles depuis l'univers et sa seed.

## 6. Pièges volontaires inclus

Les scénarios de `data/universe.json` et les PDF générés incluent :

- deux paires de voyants de même couleur et même comportement, mais d'alarmes et de
  familles différentes ;
- deux paires de documents de version `1.0` qui donnent des significations
  contradictoires pour une même alarme ;
- un manuel historique de version `0.9`, à distinguer de la référence courante `1.0` ;
- un seuil de température explicitement absent, qui ne doit pas être inventé ;
- des procédures demandant clarification ou abstention en cas d'incertitude.

Ces pièges sont des exemples synthétiques de test et ne constituent pas des résultats
de performance ni des faits applicables à un équipement réel.

## 7. État de la préparation

Le plan et les pièges ont été validés. Les 40 PDF de référence et les 40 versions
scannées sont générés. Les tests vérifient les références, les contradictions, les
versions, l'information absente et le caractère raster des copies OCR.

## 8. Jeu d'entraînement du reranker

La stratégie de séparation validée conserve les documents disjoints et réserve la
famille `PMP` au train positif, tandis que validation et test partagent la famille
`CMP` mais utilisent des documents différents. Cette concession est nécessaire avec
deux familles et est consignée dans l'univers. Le modèle fictif `PMP-M02` est exclu
des exemples du train.

La cible configurée est de 1 200 exemples : 960 train, 120 validation et 120 test,
dont 360 avec un négatif facile. Les cinq styles incluent les demandes pressées,
les fautes de frappe, les abréviations, les questions vagues et les formulations
directes. Les passages et leurs citations sont extraits des PDF générés ; le négatif
difficile est choisi parmi les passages non-répondants les plus proches du même
split, avec les cas de contradiction et de confusion visuelle explicitement reliés
à leurs scénarios.

`data/reranker_preview.jsonl` contient les dix exemples de prévisualisation. Les
splits complets `data/reranker_train.jsonl`, `data/reranker_val.jsonl` et
`data/reranker_test.jsonl` ont été générés après validation de l'aperçu. Le validateur
confirme les 1 200 exemples configurés, zéro fuite de document/question/passage entre
splits et zéro question dupliquée par fichier.

## 9. Jeu d'évaluation et seed MCP

`scripts/generate_eval_data.py` produit `data/eval_150.jsonl` depuis l'univers et les
citations réellement présentes dans les PDF générés. Les catégories sont : 40
questions texte, 30 scénarios avec image, 20 demandes d'historique MCP, 20 cas
d'information absente ou contradictoire, 20 cas d'accès ou d'approbation et 20 tests
d'injection de prompt. Chaque entrée précise un statut attendu, ses références
documentaires et/ou MCP, et une liste `must_not`. Les images de test sont des panneaux
fictifs rasterisés par code dans `data/eval_images/` ; les métadonnées
`image_fixture` décrivent le scénario de test et ne doivent pas être envoyées comme
entrée à l'assistant. Seul l'objet `input` constitue l'entrée évaluée. Les statuts
attendus distinguent notamment réponse, clarification, preuve insuffisante,
contradiction, refus d'accès, approbation requise et injection ignorée.

Le même générateur produit `data/mcp_seed.sql`, un seed SQLite avec les tables de
groupes, utilisateurs, permissions, équipements, interventions et tickets. Les
citations MCP pointent aux tables et identifiants de lignes du seed. L'exécution du
SQL en base mémoire vérifie les clés étrangères et les nombres demandés : 15
équipements, 150 interventions, 40 tickets, 6 utilisateurs et 3 groupes. Toutes les
données et les panneaux sont fictifs ; ce seed n'est relié à aucun système réel.
