# MaintiDoc

Assistant documentaire multimodal et agentique pour la maintenance de pompes et de compresseurs. Il répond avec des sources vérifiées, consulte l'historique d'un équipement et prépare des tickets. Aucun ticket n'est créé sans l'approbation d'une personne.

Projet pédagogique EMSI 2026, réalisé par Aymene ESSIFI et Oussama BANANI. Version : livrable 3, RAG agentique.

> **Limite d'usage.** Les équipements, documents, photos, comptes et tickets sont fictifs. MaintiDoc ne pilote aucun équipement et ne remplace ni les procédures de sécurité ni un technicien habilité.

## Fonctionnement

1. L'API identifie l'utilisateur et ses groupes.
2. Le workflow LangGraph analyse la demande et contrôle l'accès à l'équipement.
3. La recherche texte et image ne renvoie que des sources autorisées.
4. Le serveur MCP fournit l'historique et les tickets ouverts, si la question le demande.
5. Le modèle vision-langage rédige. Le code vérifie les citations, les valeurs et les contradictions.
6. Pour un ticket, le workflow s'interrompt jusqu'à la décision de l'utilisateur.

![Graphe de l'agent, généré par LangGraph](docs/diagrammes/graphe_agent.png)

L'image est produite à partir du code par `python -m scripts.dessiner_graphe`.

La réponse porte un de ces quatre statuts : `answered`, `needs_clarification`, `abstained` ou `ticket_proposed`. Les limites sont dans [config/budgets.yaml](config/budgets.yaml) : 3 appels MCP, 6 appels au modèle et 60 secondes de traitement automatique.

## Installation

Prérequis : Python 3.13 et [Ollama](https://ollama.com). Docker Desktop est nécessaire pour l'installation complète.

```powershell
git clone https://github.com/Aymene-Essifi/AI-VIsuelle-.git maintidoc
cd maintidoc
ollama pull qwen3-vl:2b-instruct-q4_K_M
ollama pull qwen3-embedding:0.6b
python scripts/preparer_env.py
```

`preparer_env.py` crée un fichier `.env` avec des secrets aléatoires et n'écrase jamais un fichier existant. Il a seulement besoin de PyYAML (`pip install pyyaml`). Les comptes et leurs mots de passe se trouvent dans la variable `MAINTIDOC_PASSWORDS_JSON` de ce fichier. `.env` est ignoré par Git.

## Lancement

### Avec Docker Compose

```powershell
docker compose up -d --build
```

Cette commande lance Qdrant, PostgreSQL, MinIO, le serveur MCP, l'ingestion du corpus, l'API FastAPI, l'interface Streamlit et MLflow. Ollama reste sur la machine hôte. Le premier démarrage télécharge les encodeurs et indexe le corpus.

Sur une machine de 8 Go de mémoire, mettez `TEXT_ENCODER=ollama` dans `.env` pour éviter de charger BGE-M3.

| Service | Adresse |
|---|---|
| Interface Streamlit | http://localhost:8501 |
| API et documentation | http://localhost:8000/docs |
| MLflow | http://localhost:5000 |

L'ancienne interface web des semaines 1 à 4 reste disponible sur https://localhost:8443 avec `docker compose --profile web up -d`.

### Sans Docker

```powershell
python -m pip install -r requirements-l3.txt
python -m scripts.lancer
```

Ce mode utilise le même code. Seul le stockage change : Qdrant embarqué, SQLite pour les données de maintenance et fichiers du corpus lus sur disque. Le premier lancement indexe le corpus, ce qui prend plusieurs minutes sur processeur. Une indexation interrompue reprend où elle s'était arrêtée. `Ctrl+C` arrête tous les services ; les journaux sont dans `data/journaux/`.

### Comptes de démonstration

| Compte | Accès |
|---|---|
| `tech_pompes` | Pompes NV-P200 et NV-P300 |
| `tech_compresseurs` | Compresseurs NV-C150 et NV-C250 |
| `responsable` | Tous les équipements |
| `sous_traitant` | Documents ouverts aux sous-traitants |

À la première visite, « Créer un compte » ouvre l'inscription. Le compte rejoint le groupe des sous-traitants : il consulte les consignes de sécurité et de consignation. L'utilisateur ne choisit jamais ses droits.

## Tests

```powershell
python -m pytest tests -q
```

| Fichier | Règles vérifiées |
|---|---|
| [tests/test_ticket.py](tests/test_ticket.py) | Approbation obligatoire, contenu modifié, jeton d'un autre utilisateur, absence de doublon |
| [tests/test_injection.py](tests/test_injection.py) | Consignes piégées dans un document, une image lue par OCR et une réponse MCP |
| [tests/test_acces.py](tests/test_acces.py) | Droits sur les équipements, les sources et les outils |
| [tests/test_consignes.py](tests/test_consignes.py) | Procédures de sécurité complètes et dans l'ordre |
| [tests/test_connexion.py](tests/test_connexion.py) | Première visite, connexion, erreurs de saisie et aide |
| [tests/test_agent.py](tests/test_agent.py) | Statuts, budgets, contradictions, repli et interruption |

## Évaluation

L'application doit être lancée.

```powershell
python -m scripts.evaluer_agent                 # les 15 scénarios
python -m scripts.evaluer_agent --seulement S01 # un essai, sans remplacer les résultats
python -m scripts.benchmark_inference           # comparaison des modèles
```

Le script passe par l'API réelle. Il écrit [eval/resultats_scenarios.csv](eval/resultats_scenarios.csv), `eval/metriques_agent.json`, une sortie JSON par scénario dans `eval/sorties/` et un run MLflow. Les réponses attendues sont dans [eval/scenarios_test.csv](eval/scenarios_test.csv).

## Modèles

| Rôle | Modèle | Remarque |
|---|---|---|
| Génération et vision | Qwen3-VL-2B-Instruct, quantifié en Q4 (`qwen3-vl:2b-instruct-q4_K_M`) | Remplace Qwen2.5-VL-7B, faute de GPU |
| Recherche texte | BGE-M3, ou `qwen3-embedding:0.6b` en mode léger | Choix avec `TEXT_ENCODER` |
| Recherche image | CLIP ViT-B/32 multilingue | |
| OCR | RapidOCR | |

Pour changer de modèle, définir `MAINTIDOC_MODEL`. Sans GPU, la photo sert à l'OCR et à la recherche visuelle, mais n'est pas envoyée au modèle. Avec un GPU, passer `photo_au_modele` à `true` dans `config/budgets.yaml`.

La comparaison des configurations se trouve dans [eval/benchmark_outils.csv](eval/benchmark_outils.csv).

## Organisation du dépôt

```text
config/            utilisateurs, équipements et budgets
corpus/            PDF, figures et photos synthétiques
docs/diagrammes/   graphe LangGraph
docs/veille/       veille sur les agents et sources
eval/              scénarios, résultats et benchmark
prompts/           quatre prompts versionnés
scripts/           ingestion, lancement, évaluation
src/acces/         comptes, groupes et jetons signés
src/agent/         workflow, budgets, client MCP et suivi MLflow
src/generation/    appel au modèle et vérification des preuves
src/indexation/    encodeurs et stockage
src/ingestion/     extraction PDF et OCR
src/interface/     API FastAPI et interface Streamlit
src/mcp_server/    trois outils de maintenance
src/recherche/     recherche multimodale filtrée
src/schemas/       schémas Pydantic
tests/             tests automatiques
app/, web/         interface web des semaines 1 à 4
```

## Sécurité

- Les droits sont vérifiés par le code et par le serveur MCP, jamais par le modèle.
- Le modèle n'a accès à aucun outil.
- Les documents, le texte OCR et les réponses MCP sont traités comme des données.
- L'approbation d'un ticket est signée et liée à l'utilisateur, à l'équipement et au contenu exact.
- Les journaux et MLflow ne contiennent ni question, ni photo, ni jeton.
- Les consignes de sécurité et les procédures de consignation ou de redémarrage sont citées mot pour mot, sans passer par le modèle.
- Les désaccords trouvés entre documents sur une valeur affichée sont signalés, avec les deux sources.

## Limites connues

- Les brouillons en attente sont gardés en mémoire : un redémarrage de l'API les efface.
- Sans GPU, une réponse rédigée par le modèle peut demander plusieurs dizaines de secondes.
- Si le modèle dépasse le délai ou n'est pas soutenu par les sources, l'utilisateur reçoit un extrait exact du document.
- L'authentification est une démonstration, pas un fournisseur d'identité.

## Interface web des semaines 1 à 4

Les nouveaux utilisateurs peuvent demander un compte depuis le navigateur ; un administrateur approuve la demande et attribue les groupes côté serveur. Cette interface utilise un autre corpus, décrit par `data/universe.json` et sa [fiche](data/DATASET_CARD.md). `python scripts/validate_dataset.py` en vérifie la cohérence.

## Documentation

- [Veille sur les agents](docs/veille/veille_agents.md)
- [Semaine 1 : cadrage et architecture](docs/semaine-1-cadrage-architecture.md)
- [Semaine 2 : ingestion, recherche et accès](docs/semaine-2-ingestion-recherche-acces.md)
- [Semaine 3 : réponse multimodale](docs/semaine-3-reponse-multimodale.md)
- [Semaine 4 : interface et authentification](docs/semaine-4-interface-authentification.md)
- [Décisions techniques](docs/decisions.md) et [workflow MCP](docs/mcp_workflow.md)
- [Origine du corpus](corpus/prompts_corpus.md) et [plan des données](docs/data_plan.md)
