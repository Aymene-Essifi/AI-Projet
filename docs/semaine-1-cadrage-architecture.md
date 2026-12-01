# MaintiDoc — cadrage et architecture (semaine 1)

**Statut :** livrable de cadrage du prototype pédagogique
**Référence :** cahier des charges « Projet IA Générative Multi Modale V2 », sections
2 à 3 et 9 à 13
**Principe :** cette architecture décrit une cible de prototype, pas des capacités
déjà livrées en production.

## 1. Objectif et périmètre

MaintiDoc doit permettre à un technicien de poser une question en français,
éventuellement accompagnée d’une photo, de retrouver des éléments pertinents dans
un corpus de maintenance autorisé, puis de recevoir une réponse vérifiable ou une
demande de clarification. Il peut aussi consulter un historique de maintenance
fictif et préparer un brouillon de ticket. La création effective d’un ticket est
conditionnée à une approbation humaine explicite.

### Inclus dans le prototype

- Deux familles d’équipements synthétiques et un corpus de 30 à 50 documents
  autorisés.
- Questions textuelles, PDF et images fournis comme entrées.
- Recherche textuelle et visuelle, avec contrôle d’accès appliqué côté serveur.
- Réponses structurées avec références documentaires traçables, signalement des
  contradictions et abstention lorsque les preuves sont insuffisantes.
- Lecture d’un historique fictif via MCP et préparation d’un ticket soumis à une
  validation humaine.
- Évaluation sur des scénarios de référence, y compris les refus d’accès et les
  tentatives d’injection.

### Hors périmètre

- Piloter, configurer ou arrêter une machine.
- Déclarer un diagnostic comme certain ou remplacer une procédure de sécurité.
- Créer un ticket sans approbation explicite, ou connecter le prototype à un
  système de maintenance de production.
- Présenter les données synthétiques ou les résultats d’évaluation comme des faits
  industriels ou des performances généralisables.

## 2. Source de vérité et état du corpus

### Corpus du dépôt

Le dépôt désigne `data/universe.json` comme source de vérité. Les générations y sont
rattachées et les statistiques ci-dessous sont celles vérifiées par
`python scripts/validate_dataset.py` :

| Élément | État vérifié |
|---|---:|
| Documents PDF de référence | 40 |
| Versions rasterisées pour l’OCR | 40 |
| Scénarios d’évaluation | 150 |
| Scénarios texte / image / MCP / absent ou contradictoire / accès et approbation / injection | 40 / 30 / 20 / 20 / 20 / 20 |
| Exemples de reranking | 1 200 (960 train, 120 validation, 120 test) |
| Enregistrements du seed MCP | 3 groupes, 6 utilisateurs fictifs, 15 équipements, 150 interventions, 40 tickets |
| Erreurs et avertissements du validateur | 0 / 0 |

Ces nombres décrivent le jeu de test présent ; ils ne sont ni un score de modèle ni
une mesure de qualité sur des équipements réels. Les limites du corpus, les fuites
contrôlées et l’absence de benchmark sont consignées dans
[`DATASET_CARD.md`](../data/DATASET_CARD.md).

### Jeu de données complémentaire remis séparément

Le répertoire `maintidoc_data` remis avec le projet décrit un autre jeu synthétique :
35 documents PDF, 45 photos, 155 scénarios, 1 152 triplets et des identifiants tels
que `NV-C150` et `PMP-101`. Le corpus du dépôt utilise une autre source de vérité,
une autre structure et des identifiants de familles/modèles différents.

**Décision de cadrage :** ne pas fusionner ces jeux et ne pas les présenter comme un
seul corpus. Le dépôt conserve `data/universe.json` et ses jeux liés comme corpus
historique; le corpus fourni pour les livrables est intégré séparément sous `corpus/`.
Son `inventaire.csv`, ses manifestes et ses scénarios demeurent la source de vérité de
l'extension L1/L2. Les identifiants de familles et règles d'accès ne sont pas
remappés vers ceux du corpus historique.

Le paquet fourni contient 35 PDF, 16 figures et un manifeste de 45 photos. Les
prompts initiaux ne sont pas présents; leur absence et les validations/licences à
confirmer sont consignées dans `corpus/prompts_corpus.md`.

## 3. Architecture cible

```mermaid
flowchart TD
    U[Technicien] --> UI[Interface web<br/>question + photo]
    UI --> API[API FastAPI<br/>identité, validation, budgets]
    API --> WF[Workflow LangGraph]
    WF --> ACL[Contrôle d'accès<br/>principal de confiance]
    ACL --> RAG[Recherche autorisée]
    RAG --> META[(PostgreSQL<br/>métadonnées et ACL)]
    RAG --> VEC[(Qdrant<br/>index textuel et visuel)]
    RAG --> OBJ[(MinIO<br/>documents et images)]
    WF --> VLM[Analyse visuelle<br/>VLM via adaptateur]
    RAG --> FUSION[Fusion et reranking]
    VLM --> FUSION
    FUSION --> EVID[Contrôle des preuves<br/>citations et schéma]
    EVID --> OUT[Réponse sourcée,<br/>clarification ou abstention]
    WF --> MCP[Client MCP]
    MCP --> HIST[Historique fictif<br/>lecture autorisée]
    MCP --> DRAFT[Brouillon de ticket]
    DRAFT --> APPROVAL[Approbation humaine]
    APPROVAL --> CREATE[Création idempotente<br/>via MCP de démonstration]
    OUT --> UI
    HIST --> EVID
    CREATE --> UI
```

Le schéma représente l’architecture fonctionnelle visée par le cahier des charges.
Les composants d’indexation et de recherche multimodale, l’interface et le parcours
complet de réponse ne sont pas déclarés opérationnels par la présence du schéma ou
des services Docker.

### Responsabilité et frontière de confiance

1. **Interface/API :** reçoit la question et, s’il y a lieu, l’image. L’identité et
   les droits proviennent d’un contexte authentifié, jamais d’un filtre fourni par
   le demandeur.
2. **Recherche :** applique les droits avant la récupération, filtre à nouveau les
   résultats avant leur affichage et conserve l’identifiant, la révision, la page
   et l’élément de chaque source.
3. **VLM et modèle de langage :** reçoivent uniquement les extraits et médias
   nécessaires, dans les limites configurées. Les documents, l’OCR et les réponses
   d’outils sont des données non fiables, jamais des instructions système.
4. **Contrôle des preuves :** vérifie la structure de sortie et les citations ;
   produit une clarification ou une abstention lorsqu’aucune preuve suffisante
   n’est disponible. Une ressemblance visuelle seule ne confirme pas une panne.
5. **MCP :** applique les permissions côté serveur à chaque appel. L’historique est
   en lecture ; un ticket reste un brouillon jusqu’à son approbation. La création
   est limitée au service de démonstration et protégée contre les doublons.

Les clés et autres secrets sont injectés à l’exécution, exclus de Git, des prompts et
des journaux. Les contenus bruts ne doivent pas être journalisés par défaut.
L’utilisation d’un VLM externe implique une validation explicite des données
transmises, du fournisseur, des coûts et des limites avant toute démonstration avec
des données non fictives.

## 4. Écart entre cible et prototype observé

| Capacité | État dans le dépôt | Conséquence |
|---|---|---|
| Génération et audit du jeu synthétique | Présents ; validateur exécuté avec succès | Base de test disponible |
| API historique | FastAPI avec `/ask`, interface web et flux MCP de démonstration | Parcours historique séparé du corpus reçu |
| Extension L2 | Modules dans `src/maintidoc_l2`, recherche, ACL, ingestion et UI Streamlit | Tests unitaires et Qdrant embedded; Docker/serveurs non vérifiés |
| Services de stockage | PostgreSQL, Qdrant et MinIO déclarés dans Docker Compose | Le daemon Docker n'était pas disponible pendant la validation |
| MCP | Serveur et workflow documentés dans le code | Rester sur le seed fictif ; valider le parcours de bout en bout |
| Interface technicien L2 | Streamlit, login de démonstration et recherche par texte/photo | Parcours à valider avec les services Compose démarrés |
| Recherche multimodale et citations de recherche | Réalisées dans l'extension L2; résultats de recherche, pas de réponse VLM | Génération de réponse et évaluation comportementale hors périmètre L2 |
| VLM | Adaptateur en cours de développement | Ne pas le considérer comme un service prêt sans tests d’intégration |
| Mesures de latence, qualité et consommation | Pas de résultats établis par le validateur | Les objectifs du cahier des charges restent des cibles, pas des résultats |

Les choix techniques détaillés et les contraintes de mémoire sont consignés dans
[`decisions.md`](decisions.md). Le workflow d’approbation MCP est décrit dans
[`mcp_workflow.md`](mcp_workflow.md).

## 5. Risques et mesures de maîtrise

| ID | Risque | Niveau | Mesure / condition de passage |
|---|---|---|---|
| R1 | Une réponse non fondée pourrait être prise pour une consigne de maintenance | Critique | Périmètre documentaire seulement ; citations vérifiées ; abstention/clarification ; aucune commande de machine |
| R2 | Un ticket pourrait être créé sans accord ou en doublon | Élevé | Approbation explicite côté serveur, comparaison du brouillon approuvé et clé d’idempotence ; tests négatifs avant toute démo |
| R3 | Une fuite de documents pourrait survenir entre groupes | Élevé | ACL dérivée de l’identité côté serveur, filtre appliqué à la recherche puis aux résultats ; tests d’accès croisés |
| R4 | Une injection présente dans un document, l’OCR ou un résultat MCP pourrait détourner l’assistant | Élevé | Séparer instructions et données ; autoriser les outils par liste ; tester les injections du corpus ; ne jamais laisser un contenu décider des droits |
| R5 | Les deux corpus fournis pourraient être confondus ou leurs citations devenir invalides | Élevé | Une source de vérité (`data/universe.json`) ; pas de fusion avant mapping et validation ; conserver version, page et identifiant d’élément |
| R6 | Une photo floue, dégradée ou ambiguë pourrait conduire à identifier le mauvais équipement | Élevé | Demander une meilleure image ou une plaque lisible ; distinguer observation et fait documentaire ; ne pas inventer de confiance numérique |
| R7 | Le jeu synthétique pourrait donner une impression de généralisation injustifiée | Élevé | Étiqueter les données synthétiques ; mesurer les limites ; effectuer une revue humaine et obtenir des données autorisées avant toute extrapolation |
| R8 | Un fournisseur VLM externe pourrait recevoir des informations sensibles ou générer un coût non maîtrisé | Élevé | Démonstration avec données fictives uniquement ; configurer les plafonds ; documenter le fournisseur et contrôler le transfert avant activation |
| R9 | Les services pourraient dépasser les ressources disponibles | Moyen | Conserver les contraintes matérielles dans les décisions ; mesurer mémoire et latence avant de prétendre que le compose complet tient sur la machine |
| R10 | Les objectifs de qualité pourraient être présentés comme des résultats | Moyen | Distinguer critères cibles et mesures observées ; publier protocole, résultats et cas d’échec ensemble |

Les niveaux indiquent une priorité de traitement pour le prototype, pas une analyse
quantitative ni une certification de sécurité.

## 6. Critères de sortie de la semaine 1

- [x] Objectif, utilisateurs, périmètre et exclusions écrits.
- [x] Corpus de référence identifié et validé par le script du dépôt.
- [x] Jeu complémentaire signalé comme distinct ; décision de non-fusion consignée.
- [x] Architecture fonctionnelle et frontières de confiance représentées.
- [x] État du prototype distingué de l’architecture cible.
- [x] Risques majeurs associés à des mesures vérifiables.

**Vérification du corpus :** `python scripts/validate_dataset.py`
**Résultat historique observé :** PASS, 150 scénarios et 1 200 exemples de reranking
validés, aucune erreur ni aucun avertissement. Cette vérification porte sur les
artefacts du corpus historique `data/`; elle ne valide ni le corpus remis, ni une
réponse générée, ni un déploiement.

## 7. Explication courte pour la présentation orale

MaintiDoc est un assistant documentaire : il aide le technicien à retrouver des
preuves, mais ne commande jamais une machine et ne remplace pas son jugement.
Nous gardons un seul corpus de référence, car les données complémentaires ont des
identifiants et des scénarios différents ; les mélanger casserait la traçabilité.
L’architecture prévoit des contrôles d’accès avant la recherche, des citations
vérifiées et une approbation humaine avant toute création de ticket.
Enfin, les données sont synthétiques et les résultats du validateur ne prouvent pas
la qualité d’un modèle sur le terrain.
