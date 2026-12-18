# MaintiDoc

MaintiDoc est un prototype pédagogique d’assistant documentaire multimodal pour la
maintenance. Il doit aider un technicien à retrouver des informations dans des
documents et des images, consulter un historique fictif et préparer un brouillon
de ticket. Toute création de ticket exige une approbation humaine.

> **Limite d’usage :** les équipements, documents, images, utilisateurs et tickets
> du dépôt sont synthétiques. MaintiDoc ne pilote aucun équipement, ne garantit pas
> un diagnostic et ne remplace ni les procédures de sécurité ni un technicien
> habilité.

## État du projet

La semaine 1 a cadré le corpus, l’architecture et les risques. La semaine 2 ajoute
l’ingestion PDF, la recherche textuelle et visuelle, ainsi qu’un filtrage des
résultats par groupes d’accès. Les livrables et les limites sont décrits dans le
[cadrage de la semaine 1](docs/semaine-1-cadrage-architecture.md) et le
[guide de la semaine 2](docs/semaine-2-ingestion-recherche-acces.md).

Le dépôt contient aussi les générateurs, les jeux de données d’évaluation et un
serveur MCP. Le prototype web permet une connexion de démonstration et la route
`/ask` produit une réponse extractive hors ligne ou peut appeler un VLM configuré,
puis vérifie que les citations renvoient à des preuves récupérées. Le branchement à
un fournisseur d’identité externe reste à réaliser. Les webhooks Telegram et
Discord utilisent un mapping serveur des identités externes vers les comptes
MaintiDoc, sans laisser le canal choisir les groupes d’accès.

Dans l’index SQLite local, les descripteurs d’image sont préparés à l’indexation ;
la recherche visuelle lit les descripteurs et métadonnées sans recharger les images
sources stockées.

## Données de référence

`data/universe.json` est la source de vérité du corpus du dépôt. Les PDF et données
associées sont synthétiques et reproductibles. Les limites, statistiques et usages
autorisés sont décrits dans la [fiche du dataset](data/DATASET_CARD.md) et le
[plan de constitution](docs/data_plan.md).

Les autres fichiers de données remis avec le projet sont un jeu distinct. Ils ne
doivent pas être mélangés au corpus du dépôt sans conversion, traçabilité et
validation explicites.

## Vérifier le corpus

Depuis la racine du dépôt, après installation des dépendances du projet :

```powershell
python scripts/validate_dataset.py
```

Le validateur contrôle notamment les scénarios d’évaluation, les citations, les
images référencées, le seed MCP et les séparations du jeu de reranking. Il ne valide
pas la qualité d’un modèle ni la sécurité d’un déploiement réel.

## Documentation

- [Cadrage, architecture cible et risques](docs/semaine-1-cadrage-architecture.md)
- [Ingestion, recherche et contrôle d’accès](docs/semaine-2-ingestion-recherche-acces.md)
- [Réponse fondée sur les preuves et VLM facultatif](docs/semaine-3-reponse-multimodale.md)
- [Interface web et authentification de démonstration](docs/semaine-4-interface-authentification.md)
- [Plan et limites du corpus](docs/data_plan.md)
- [Fiche dataset et statistiques vérifiées](data/DATASET_CARD.md)
- [Décisions techniques](docs/decisions.md)
- [Workflow MCP et approbation](docs/mcp_workflow.md)

Les paramètres sensibles doivent rester dans `.env`, fichier ignoré par Git. Ne
jamais y placer de données industrielles ou personnelles pour ce prototype.

## Extension L2 — corpus remis et recherche Qdrant

Le corpus remis pour le travail est maintenant conservé sous `corpus/`, distinct
de `data/universe.json` et de ses données de test. L'extension d'ingestion,
authentification de démonstration et recherche multimodale est dans
`src/maintidoc_l2/`. L'inventaire est sous `corpus/inventaire.csv`; la provenance
manquante des prompts est consignée dans `corpus/prompts_corpus.md`.

Installation locale (Python 3.13) :

```powershell
python -m pip install -r requirements.txt
Copy-Item .env.example .env
# Remplacer les valeurs CHANGE-ME par des secrets locaux distincts.
docker compose up -d
# Interface principale HTTPS locale : https://localhost:8443
python -m scripts.prepare_l2_evaluation --corpus corpus
python -m scripts.ingest --corpus corpus --exclude-photos-file corpus\evaluation\photo_holdout.txt
uvicorn --env-file .env src.maintidoc_l2.api:app --reload
```

Dans un autre terminal, lancer l'interface avec
`streamlit run src\maintidoc_l2\streamlit_app.py`. `APP_AUTH_SECRET`,
`MAINTIDOC_PASSWORDS_JSON`, `POSTGRES_URL`, `MINIO_ACCESS_KEY` et
`MINIO_SECRET_KEY` doivent être configurés avant l'usage. Les photos de
`photo_holdout.txt` ne sont pas indexées pendant l'évaluation, afin d'éviter de
retrouver une image de test exacte dans l'index.
L'interface Streamlit permet aussi de créer un compte; les nouveaux comptes
reçoivent automatiquement le groupe `grp_soustraitants`, sans pouvoir choisir
leurs droits. Les mots de passe sont stockés sous forme de hash dans
`AUTH_DATABASE_PATH` (par défaut `data/auth.sqlite3`). Ce parcours L2 est
distinct du parcours de demande avec validation de l'interface web principale.

Après ingestion, `python -m scripts.evaluate_l2 --corpus corpus` calcule
Recall@5 et MRR@10 sur les questions avec des références document/page. Les
benchmarks indépendants sont exécutés avec `python -m scripts.benchmark_ocr` et
`python -m scripts.benchmark_image_encoders`. Ils téléchargent leurs modèles et
peuvent nécessiter plusieurs minutes et une connexion réseau.

Le corpus est synthétique. L'équipe confirme l'autorisation de publier les données
fournies, mais la validation automatisée ne remplace pas la revue humaine de
chaque document. Les prompts d'origine et la licence de la source ne figurent pas
dans les données reçues; ces éléments restent à documenter.
