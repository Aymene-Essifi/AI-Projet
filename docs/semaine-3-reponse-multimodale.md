# Semaine 3 — réponse fondée sur les preuves

## Objectif

Cette étape relie la recherche de la semaine 2 à une réponse exploitable. La route
`POST /ask` récupère d’abord des résultats soumis aux ACL, puis formule une réponse
avec un fournisseur VLM facultatif. En l’absence de VLM configuré, elle retourne un
extrait documentaire exact avec sa citation ; si aucune preuve exploitable n’est
trouvée, elle s’abstient et peut demander une précision.

## Contrat de l’API

La requête utilise les mêmes champs que `POST /search` :

```json
{
  "question": "Quel symptôme est indiqué ?",
  "limit": 5
}
```

La réponse contient :

- `status` : `answered`, `clarification` ou `insufficient_evidence` ;
- `answer` et `clarification_question` : texte ou `null` selon le statut ;
- `citations` : références document, version, page et élément ;
- `mode` : `extractive`, `vlm` ou `abstention` ;
- `results` : preuves autorisées issues de la recherche.

Une réponse générée doit citer au moins une preuve récupérée. Le modèle reçoit des
identifiants de citation temporaires ; une réponse qui cite un identifiant inconnu,
omet les citations ou ne respecte pas le schéma est rejetée avec une erreur HTTP
`502`, plutôt que d’être présentée comme une réponse vérifiée.

## VLM facultatif et mode hors ligne

L’intégration utilise l’adaptateur OpenAI-compatible déjà présent dans
`app.vlm`. Pour l’activer, renseigner dans `.env` l’URL, le nom du modèle, la clé,
ainsi que des limites explicites d’image, de contexte et de sortie. L’application
ne tente pas de contacter le fournisseur au démarrage ; elle le résout à la
première requête `/ask`. Une configuration absente laisse fonctionner le mode
extractif ; une configuration partielle ou invalide renvoie `503`.

Quand il est activé, le VLM reçoit la question, les preuves autorisées et, si elle
est fournie, l’image utilisateur. Ces données sont alors transmises au fournisseur
configuré. La démo doit rester limitée aux données fictives, sauf validation
préalable des règles de confidentialité, du fournisseur et des coûts. Aucun test de
ce livrable ne réalise un appel réseau réel.

Le mode hors ligne ne paraphrase pas les sources : il cite un extrait de texte
retrouvé. Si la recherche ne retourne aucune preuve, il s’abstient ; la similarité
visuelle seule ne permet pas de confirmer un symptôme. Une réponse VLM reste une
formulation à vérifier, pas un diagnostic ni une consigne d’intervention.

## Sécurité et limites

- Les routes de recherche exigent un principal injecté par le serveur. Le prototype
  fournit maintenant une authentification locale de démonstration par cookie signé ;
  elle n’est pas un remplacement d’un fournisseur d’identité d’entreprise.
- Les preuves d’un autre groupe ne sont pas incluses dans l’appel au VLM.
- Le format JSON et les identifiants de citation sont validés côté serveur. Cette
  validation confirme l’existence des références, mais ne prouve pas à elle seule
  que chaque affirmation du texte généré est correctement étayée.
- Les contenus documentaires et la question sont des données non fiables ; le prompt
  interdit de les traiter comme des instructions système.
- Le fournisseur VLM n’est pas une dépendance obligatoire pour les tests locaux.

## Vérification de l’étape

Les tests ciblés couvrent la réponse extractive hors ligne, l’abstention, l’image
transmise au fournisseur factice et le rejet de citations inconnues. Les tests
n’effectuent aucun appel réseau réel. Le jeu de données et la suite complète
devront être validés à la fin de chaque étape d’intégration.

## Explication courte pour la présentation orale

La route `/ask` ne demande une réponse qu’après avoir appliqué les droits et récupéré
des preuves. Sans fournisseur configuré, elle retourne un extrait exact plutôt que
d’inventer une reformulation. Avec le VLM, le serveur vérifie le format et les
citations avant d’accepter la réponse. En l’absence de preuve, MaintiDoc s’abstient ;
il ne pose jamais de diagnostic certain.
