# Décisions techniques

## Reranker : checkpoint et licence

- **Modèle actif** : `cross-encoder/mmarco-mMiniLMv2-L12-H384-v1`, révision
  `1427fd652930e4ba29e8149678df786c240d8825`.
- **Modèle non retenu localement** : `BAAI/bge-reranker-v2-m3`, révision
  `953dc6f6f85a1b2dbfca4c34a2796e7dde08d41e`. Il reste enregistré comme option,
  mais la machine cible est CPU uniquement avec 8 Go de RAM.
- **Licence déclarée** : `apache-2.0` pour les deux modèles, selon les métadonnées
  des fiches officielles Hugging Face aux révisions verrouillées. Les dépôts ne
  contiennent pas de fichier `LICENSE` distinct ; cette vérification constate la
  licence déclarée par les dépôts, sans constituer un avis juridique.
- Les hashes et métadonnées sont enregistrés dans [`models.lock`](../models.lock).
  Les révisions ont été obtenues avec `huggingface_hub.HfApi.model_info`, puis
  vérifiées en interrogeant chaque hash exact.
- Le fichier de poids `model.safetensors` du modèle actif fait **470 592 698 octets**
  selon les métadonnées Hugging Face. Le dépôt contient aussi plusieurs formats et
  variantes quantifiées ; le téléchargement devra se limiter aux six fichiers
  listés dans `models.lock`, dont la taille totale annoncée est inférieure à la
  limite configurée de 2 000 000 000 octets. Ne pas télécharger le snapshot complet.
- L'utilisateur dispose d'un ordinateur CPU uniquement avec 8 Go de RAM. Le modèle
  léger est donc activé comme reranker local ; aucun poids n'a été téléchargé dans
  cet environnement. L'option BGE reste verrouillée mais n'est pas le choix local.

## Contraintes matérielles et déploiement

- Le VLM utilise un fournisseur d'API externe configurable derrière le protocole
  `VLMProvider`. L'adaptateur initial parle une API compatible OpenAI ; le point
  d'accès, le modèle et la clé sont configurés par l'environnement, avec la clé dans
  `.env` (ignoré par Git). Les limites d'image, de contexte en caractères et de
  sortie en tokens doivent être renseignées explicitement ; le code ne choisit pas
  de seuil arbitraire.
- Les variantes locales Qwen2.5-VL-3B/7B restent des options documentées pour une
  machine ultérieurement équipée d'un GPU ; elles ne sont pas téléchargées ni
  chargées sur la machine CPU de 8 Go.
- Les embeddings et le reranker locaux doivent rester adaptés au CPU et à la RAM
  disponibles. BGE-M3 est conservé comme option plus lourde ; une alternative
  d'embeddings plus légère sera définie dans l'étape d'implémentation correspondante.
- Le fine-tuning est délégué à Google Colab ou Kaggle : le dépôt doit fournir le
  notebook, les paramètres exportés et un flux d'import local du modèle entraîné.
- Les limites mémoire de Postgres, Qdrant, MinIO et de l'API seront explicites dans
  Docker Compose afin de laisser une marge sur une machine de 8 Go. Le compose
  complet ne doit pas être présenté comme garanti exécutable simultanément sans
  mesurer sa consommation réelle.

Sources :

- [Fiche BAAI/bge-reranker-v2-m3](https://huggingface.co/BAAI/bge-reranker-v2-m3)
- [Fiche cross-encoder/mmarco-mMiniLMv2-L12-H384-v1](https://huggingface.co/cross-encoder/mmarco-mMiniLMv2-L12-H384-v1)
