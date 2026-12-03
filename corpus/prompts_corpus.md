# Traçabilité des prompts du corpus remis

## État de provenance

Les 35 PDF et leurs manifestes ont été fournis avec le projet. Ils sont marqués
comme générés par IA dans `inventaire.csv`, mais le paquet source ne contient ni
les conversations d'origine, ni les prompts exacts, ni les versions des modèles.
Ces éléments ne peuvent pas être reconstruits de façon fiable après coup.

Pour cette raison, ce fichier **ne présente aucun prompt reconstitué comme un
prompt réellement utilisé**. La provenance des prompts reste à confirmer auprès
de la personne qui a créé le jeu de données. Le script de préparation de
l'évaluation L2 sélectionne des scénarios existants de manière déterministe et
n'utilise aucun modèle génératif.

## Registre de traçabilité

| Portée | Source / identifiant | Prompt original | Modèle et date | Statut |
|---|---|---|---|---|
| Documents PDF (35) | `manifest/documents.csv` | Non fourni | Non documentés | Revue humaine et preuve de provenance à compléter |
| Images de référence (16 figures, 45 photos) | `manifest/elements.jsonl`, `photos/photos_manifest.csv` | Non fourni | Non documentés | L'équipe confirme l'autorisation de publication; revue humaine et licence source à documenter |
| Scénarios de test d'origine | `evaluation/scenarios.jsonl` | Non fourni | Non documentés | Jeu remis avec le corpus |
| Sélection de 20 questions L2 | `scripts/prepare_l2_evaluation.py` | Aucun prompt génératif | Script déterministe, exécution locale | Reproductible depuis les scénarios remis |

## Validation humaine à consigner avant remise finale

Pour chaque document et média conservé, l'équipe doit :

1. ouvrir le fichier et confirmer qu'il s'agit bien d'un contenu fictif et lisible;
2. comparer le titre, le modèle, la version, les pages et les droits d'accès avec
   `inventaire.csv` et les manifestes;
3. conserver la confirmation de l'équipe de remise concernant l'usage et la
   publication, et documenter toute licence ou provenance applicable;
4. enregistrer les initiales de la personne, la date, les corrections et la
   référence de cette autorisation dans l'inventaire;
5. retirer tout élément qui échoue à ces contrôles.

**Interdiction de présumer une licence ouverte :** « synthétique » et « généré par
IA » ne constituent pas, à eux seuls, une licence de redistribution. L'équipe a
explicitement autorisé la publication du jeu fourni; cette confirmation ne remplace
pas la revue de chaque fichier ni la consignation des droits d'origine lorsque
ceux-ci sont disponibles.
