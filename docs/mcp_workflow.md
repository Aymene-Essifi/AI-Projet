# Serveur MCP et approbation des tickets

## Initialiser PostgreSQL

Le seed SQLite historique reste dans `data/mcp_seed.sql`. Pour PostgreSQL, le
fichier généré `data/mcp_seed_postgres.sql` ajoute les colonnes d'idempotence et
la table des approbations :

```powershell
psql $env:POSTGRES_URL -f data/mcp_seed_postgres.sql
```

Le fichier PostgreSQL peut être régénéré après modification du seed source :

```powershell
python -m scripts.generate_postgres_mcp_seed
```

## Lancer le serveur MCP stdio

```powershell
$env:MCP_USER_ID = "USR-01"
python -m mcp_server.server
```

`MCP_USER_ID` est injecté par le lanceur de confiance et n'est jamais un
argument d'outil. Ce mode associe un utilisateur au processus MCP ; un serveur
partagé entre plusieurs utilisateurs doit fournir à `create_mcp_app` un
`principal_resolver` lié à l'identité authentifiée de chaque session.

Les outils vérifient les permissions en base à chaque appel. Le graphe peut
appeler `get_equipment_history`, `get_open_tickets`, `approve_ticket_draft` et
`create_ticket`. Pour une demande de ticket, il suspend le graphe avant toute
approbation, compare le contenu approuvé au brouillon exact, puis enregistre
l'approbation et crée le ticket avec une clé d'idempotence. Une modification
du contenu invalide l'approbation et déclenche une nouvelle interruption.
Chaque requête est limitée à trois appels MCP, approbation et création incluses.

Le graphe utilise un checkpoint mémoire par défaut ; son état n'est pas durable
après l'arrêt du processus. Un déploiement multi-instance doit lui fournir un
checkpointer persistant.
