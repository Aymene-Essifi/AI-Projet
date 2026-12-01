# MaintiDoc — fiche dataset

## Résumé

MaintiDoc est un corpus pédagogique multimodal destiné à éprouver la recherche
documentaire et les comportements d'un assistant de maintenance fictif. Il n'est pas
un corpus industriel, une documentation de fabricant ni une source de conseils de
maintenance.

> **Tout est synthétique.** Équipements, modèles, identifiants, alarmes, voyants,
> interventions, tickets, utilisateurs, groupes, citations de test et images ont été
> créés pour ce projet. Aucun équipement ou fabricant réel n'est représenté.

## Usages prévus

- Tester les réponses à des questions documentaires en français et la présence de
  citations vers les sources du corpus.
- Évaluer les demandes portant sur des images de voyants, y compris les cas où
  l'indice visuel ne suffit pas à identifier une famille ou une alarme.
- Éprouver le signalement de faits absents ou contradictoires, le respect des
  autorisations et de l'approbation explicite, ainsi que l'ignorance des instructions
  non fiables présentes dans le contenu.
- Développer et vérifier des traitements avec un seed MCP local et fictif.

Ces données ne sont pas prévues pour diagnostiquer, exploiter, réparer ou sécuriser un
équipement réel, ni pour être envoyées à un service MCP de production.

## Méthode de création

1. `data/universe.json` est la source de vérité. Les générations sont reproductibles
   avec sa seed fixe `20261028`.
2. `scripts/generate_documents.py` produit 40 PDF de référence en français et
   `scripts/generate_scanned_versions.py` produit leurs versions dégradées raster.
   Les PDF portent des métadonnées de citation (document, version, page, élément).
3. `scripts/generate_eval_data.py` extrait et contrôle les citations dans les PDF,
   compose les scénarios d'évaluation et crée les panneaux synthétiques en PNG.
   `data/mcp_seed.sql` fournit un jeu SQLite séparé pour les questions d'historique,
   de permissions et de tickets.
4. `scripts/generate_reranker_dataset.py` génère les exemples de reranking depuis les
   passages cités des PDF, avec une seed fixe et des séparations déterministes.
5. `scripts/validate_dataset.py` vérifie les schémas, les citations, les doublons,
   la couverture des catégories et les fuites observables entre splits disponibles.

Les panneaux `data/eval_images/` sont des illustrations procédurales dessinées par
code, et non des photographies ou des scans d'équipements. La métadonnée
`image_fixture` dans un scénario sert uniquement à contrôler la construction du
scénario ; l'entrée à présenter au système évalué est l'objet `input`.

## Statistiques vérifiées

Les comptes ci-dessous ont été calculés sur les fichiers présents et vérifiés par
`scripts/validate_dataset.py`.

### Évaluation

Fichier : `data/eval_150.jsonl` — **150 scénarios**, sans doublon détecté parmi les
identifiants, questions normalisées ou enregistrements complets.

| Catégorie | Nombre |
|---|---:|
| Questions texte | 40 |
| Scénarios avec image | 30 |
| Historique MCP | 20 |
| Informations absentes ou contradictoires | 20 |
| Accès et approbation | 20 |
| Injection de prompt | 20 |
| **Total** | **150** |

Chaque scénario contient un statut attendu, une liste de citations attendues et une
liste `must_not` décrivant les erreurs à éviter. Les références attendues comprennent
141 citations documentaires et 60 citations MCP. Dix questions d'information absente
ne citent pas de source répondant à la question ; le cas de seuil explicitement absent
cite le passage qui indique cette absence.

Les 30 entrées image ont un PNG correspondant, généré avec des panneaux de
800 × 500 pixels. Les exemples incluent des voyants visuellement ambigus ainsi que
des états verts fixes et éteints.

### Seed MCP

Fichier : `data/mcp_seed.sql`, exécutable avec SQLite. Il contient :

| Entité | Nombre |
|---|---:|
| Groupes | 3 |
| Utilisateurs fictifs | 6 |
| Équipements | 15 |
| Interventions | 150 |
| Tickets | 40 |

Le seed inclut des appartenances aux groupes et des permissions synthétiques de
lecture, création de ticket et approbation. Il est exécuté en base mémoire par le
générateur et le validateur pour vérifier les contraintes et références.

### Corpus et jeu du reranker

- Corpus documentaire : 40 PDF de référence et 40 versions rasterisées.
- Aperçu reranker : 10 exemples, répartis en 4 train, 3 validation et 3 test ; les
  cinq styles de question apparaissent deux fois chacun et trois exemples ont un
  négatif facile.
- Jeu complet : 1 200 exemples, répartis en 960 train, 120 validation et 120 test ;
  360 exemples comportent un négatif facile.
- Les cinq styles comptent chacun 240 exemples. Le train est limité à la famille
  `PMP`, validation et test à `CMP` ; `PMP-M02` est absent du train.
- Les documents assignés sont disjoints entre splits. Le validateur a trouvé zéro
  fuite de document, question ou passage normalisé, ainsi que zéro question dupliquée
  dans un fichier.
- Aucune statistique de performance d'un modèle n'est disponible à ce stade.

## Limites et risques d'interprétation

- L'univers couvre seulement deux familles et quatre modèles fictifs. Il ne
  représente pas la diversité des équipements, vocabulaires, langues, conditions
  d'éclairage ou pratiques d'une maintenance réelle.
- Les images illustrent essentiellement la couleur et l'état d'un voyant dans un
  panneau stylisé. Elles ne mesurent pas la robustesse à des photos réelles, à des
  angles, reflets, occultations ou environnements industriels.
- Les scénarios et formulations sont conçus à partir d'un ensemble fini de patrons ;
  une bonne réponse à ces exemples ne prouve pas une capacité générale.
- Les autorisations sont des données de test dans un seed SQLite isolé. Elles ne
  constituent ni un mécanisme d'authentification ni une garantie de contrôle d'accès
  dans une intégration MCP réelle.
- Les injections de prompt sont des cas de test choisis manuellement. Leur réussite
  ou leur échec n'établit pas une garantie de sécurité.
- Les réponses attendues et citations dépendent des documents synthétiques présents.
  Les contradictions sont intentionnelles ; les cas d'information absente ne doivent
  pas être complétés par des suppositions.
- Aucun résultat de performance, score, taux de réussite ou bénéfice opérationnel
  n'est revendiqué par cette fiche.

## Validation

Commande : `python scripts/validate_dataset.py`.

La validation porte sur `eval_150.jsonl`, `mcp_seed.sql`, les images et les trois
splits complets du reranker. Le dernier rapport vérifié indique 1 200 exemples et
aucune erreur ni aucun avertissement.
