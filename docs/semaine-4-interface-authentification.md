# Semaine 4 — interface web et authentification de démonstration

## Livrable

Le prototype fournit une interface web en français servie à la racine (`/`). Elle
permet de se connecter, poser une question, joindre une image, consulter la réponse
et ses citations, puis fermer la session. Le navigateur n’envoie ni groupes d’accès
ni identité à la recherche : les groupes sont associés au compte côté serveur.

La page permet aussi de demander la création d’un compte. Un administrateur examine
les demandes et attribue les groupes d’accès ; les groupes choisis par le demandeur
ne sont que des souhaits. Les comptes approuvés et les demandes en attente sont
stockés dans la base locale `AUTH_DATABASE_PATH`.

La page propose également des formulations de départ pour les alarmes,
l’identification d’équipement et les consignes de sécurité. Elles remplissent le
champ de question sans lancer de recherche ; l’état de chargement est visible
pendant une recherche, la préparation d’une photo ou le chargement de l’historique.

L’interface utilise une grille responsive : la recherche occupe toute la largeur,
les panneaux d’historique et de ticket se placent côte à côte sur écran large,
puis passent en une seule colonne sur mobile. Les cartes, champs et boutons
conservent des états visibles au clavier et une hiérarchie lisible.

La zone « Historique local » conserve les questions et réponses en mémoire dans
l’onglet courant. Elle n’utilise ni cookie, ni localStorage, ni stockage serveur.
La déconnexion ou le bouton « Effacer l’historique » supprime ces entrées.

L’interface est un fichier HTML autonome, sans dépendance de compilation. Elle
appelle les routes `/auth/login`, `/auth/register`, `/auth/admin/registrations`,
`/auth/me`, `/auth/logout` et `/ask`. Les textes issus des réponses sont insérés
comme texte, pas interprétés comme HTML.

## Configurer les comptes locaux

L’authentification locale n’a pas de mot de passe par défaut. Depuis la racine du
dépôt, initialiser le premier administrateur :

```powershell
python -m scripts.bootstrap_admin
```

Le script vérifie que `.env` est ignoré par Git, demande un identifiant (par défaut
`admin`) et un mot de passe saisi deux fois, puis stocke uniquement son hash PBKDF2.
Il crée une clé de session si nécessaire et attribue au premier admin les groupes
`GRP-CMP`, `GRP-PMP` et `GRP-SUP`. Redémarrer l’API après l’initialisation. Le mot
de passe n’est ni affiché ni ajouté au dépôt ; c’est celui saisi localement.

Les nouveaux utilisateurs peuvent ensuite demander un compte depuis l’écran de
connexion. Un admin connecté avec `GRP-SUP` voit la file des demandes et choisit
les groupes d’équipement à attribuer ; l’inscription ne peut pas créer un admin.
Les routes de connexion et d’inscription sont limitées en fréquence.

Pour configurer des comptes locaux supplémentaires sans inscription, le générateur
`python -m scripts.create_demo_password_hash` demande un mot de passe deux fois et
affiche uniquement son empreinte. Ajouter l’identifiant, l’empreinte et les groupes
à `DEMO_USERS_JSON` dans `.env`. Ne pas utiliser un secret d’exemple ou un mot de
passe partagé. `.env` doit rester ignoré par Git.

L’application signe une session contenant l’identifiant, les groupes configurés et
une expiration de huit heures. Le cookie est `HttpOnly`, `SameSite=Strict`, limité à
`/` et marqué `Secure` si `APP_ENV=production`. Un identifiant ou des groupes
fournis dans le corps d’une requête n’accordent jamais de droits. Le serveur
renvoie `503` si l’authentification n’est pas correctement configurée.

## Démarrer l’application

Après installation des dépendances du projet et configuration de `.env` :

```powershell
python -m scripts.ingest_corpus
python -m uvicorn app.main:app --reload
```

Ouvrir `http://127.0.0.1:8000/`. N’utiliser que les données synthétiques fournies
pour cette démonstration. En environnement `production`, l’application doit être
derrière HTTPS ; la configuration de déploiement et la gestion de secrets de
production ne sont pas livrées dans cette étape.

## Déploiement Docker de démonstration

Le fichier `Dockerfile` construit l’application FastAPI avec un utilisateur
non-root et un healthcheck. `docker-compose.yml` lance l’application sur
`127.0.0.1:8000` et expose PostgreSQL, Qdrant et le stockage uniquement sur la
boucle locale. Le conteneur applicatif supprime les capacités Linux inutiles et
interdit l’ajout de privilèges.

Avant le démarrage, renseigner les secrets dans `.env`, notamment
`APP_AUTH_SECRET`, `DEMO_USERS_JSON` et `POSTGRES_PASSWORD`. Le compose construit
automatiquement l’URL PostgreSQL vers le service `postgres`.

`APP_ALLOWED_HOSTS` doit contenir les noms d’hôte acceptés, séparés par des
virgules. La valeur locale par défaut accepte `localhost` et `127.0.0.1`. Pour
un reverse proxy public, remplacer cette valeur par le domaine réel.

Les requêtes sont limitées à `MAX_REQUEST_BYTES` octets. Le garde de requête
applique aussi une limite par adresse IP et chemin via `RATE_LIMIT_REQUESTS`
pendant `RATE_LIMIT_WINDOW_SECONDS`. Les journaux contiennent uniquement la
méthode, le chemin, le statut et la durée, jamais les secrets ou les contenus.

```powershell
docker compose config
docker compose up --build -d
```

Cette configuration expose l’application uniquement via Caddy sur
`https://localhost:8443`. Caddy utilise son autorité locale interne pour créer
un certificat auto-signé. Le navigateur affiche donc un avertissement de confiance
à la première utilisation ; il faut accepter ce certificat uniquement sur la
machine locale. Le conteneur applicatif n’est plus publié directement.

Un déploiement internet reste distinct : il nécessite un domaine réel, un
certificat public, des secrets gérés hors du fichier `.env`, des règles réseau
dédiées et une revue des ressources.

### Profil public de démonstration

Le profil `public` prépare une entrée Caddy sur les ports 80 et 443 avec
certificat ACME. Il ne doit pas être démarré avec un domaine fictif :

```powershell
docker compose --profile public config
docker compose --profile public up --build -d caddy-public
```

Dans `.env`, `PUBLIC_DOMAIN` doit être le domaine réellement contrôlé,
`ACME_EMAIL` l’adresse ACME et `APP_ALLOWED_HOSTS` doit inclure ce domaine.
Les valeurs `maintidoc.example.invalid` et `admin@example.invalid` présentes
dans `.env.example` sont uniquement des valeurs de validation. Elles ne sont
pas routables et ne produisent pas de certificat public.

## Pipeline GitLab CI

Le fichier `.gitlab-ci.yml` exécute les tests Python, valide les profils Compose
local et public, puis construit/publie l’image uniquement sur un tag Git.

Les variables GitLab requises pour la publication sont `CI_REGISTRY_USER`,
`CI_REGISTRY_PASSWORD` et `CI_REGISTRY`. Elles sont fournies automatiquement
par GitLab pour le registre du projet. Aucun secret de production ne doit être
placé dans le fichier YAML.

## Webhooks Telegram et Discord

Les routes `/channels/telegram/webhook` et `/channels/discord/interactions`
acceptent uniquement des messages associés à un compte MaintiDoc configuré côté
serveur. Le mapping ne doit jamais être fourni par le navigateur ou le canal :

```json
{"telegram":{"123456789":"USR-PMP"},"discord":{"987654321":"USR-PMP"}}
```

Stocker ce JSON dans `CHANNEL_USERS_JSON`, puis renseigner dans `.env` :

- `TELEGRAM_BOT_TOKEN` pour envoyer la réponse Telegram ;
- `TELEGRAM_WEBHOOK_SECRET` pour vérifier l’en-tête
  `X-Telegram-Bot-Api-Secret-Token` ;
- `DISCORD_PUBLIC_KEY` pour vérifier la signature Ed25519 de chaque interaction.

La réponse Discord est éphémère. Telegram envoie une réponse texte avec les
citations. Les canaux ne peuvent pas choisir leurs groupes : le serveur charge les
groupes du compte MaintiDoc correspondant. Une identité externe inconnue est
refusée.

## Connexion Microsoft Entra ID

La route `/auth/entra/login` démarre un flux OIDC Authorization Code avec
Microsoft Entra ID. `/auth/entra/callback` vérifie l’ID token via Authlib,
associe l’identité Entra à un compte MaintiDoc côté serveur, puis crée le cookie
de session signé existant.

Configurer dans `.env` :

- `ENTRA_TENANT_ID` : identifiant du tenant ;
- `ENTRA_CLIENT_ID` : identifiant de l’application ;
- `ENTRA_CLIENT_SECRET` : secret du client ;
- `ENTRA_REDIRECT_URI` : URI de redirection enregistrée dans Entra ;
- `ENTRA_SCOPE` : scopes OIDC, par défaut `openid profile email` ;
- `ENTRA_USER_GROUPS_JSON` : mapping serveur de l’identifiant Entra vers un
  utilisateur MaintiDoc et ses groupes.

Exemple de mapping :

```json
{"<entra-object-id>":{"user_id":"USR-PMP","groups":["GRP-PMP"]}}
```

La route de redirection Entra ne doit jamais accepter des groupes depuis le
navigateur. Une identité absente du mapping est refusée. Le secret du client
reste dans `.env`, ignoré par Git.

## Limites de sécurité

- Cette authentification locale sert à la démonstration, pas à une mise en
  production. Elle ne s’intègre ni à OAuth/OIDC, ni à un annuaire ou SSO.
- Les comptes et groupes sont chargés depuis la configuration au démarrage ; un
  changement de groupes invalide les anciennes sessions qui dépassent les groupes
  toujours attribués, mais la suppression d’un utilisateur ne fournit pas de
  révocation centralisée d’une session déjà copiée.
- Le cookie signé est protégé contre la modification et l’expiration, mais les
  sessions ne sont pas stockées dans une base permettant une révocation immédiate.
- Les clients ne peuvent pas choisir leurs groupes via les routes ou l’interface.
  Les intégrations hôtes peuvent également fournir un principal dans
  `request.state.principal`, mais uniquement depuis une couche serveur de confiance.

## Explication courte pour la présentation orale

L’interface web sert de point d’entrée au technicien : elle prend une question et
une photo, puis montre les preuves et leurs citations. Les comptes de démonstration
sont définis côté serveur avec des mots de passe hachés et des groupes associés.
Une session signée dans un cookie HttpOnly protège les appels, et les en-têtes ou
paramètres du navigateur ne peuvent pas élargir les droits.
