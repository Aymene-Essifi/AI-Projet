# Semaine 2 — ingestion, recherche et contrôle d'accès

## Périmètre et état

Cette extension traite le corpus remis pour le projet, conservé sous `corpus/` et
distinct du corpus historique `data/universe.json`. Le prototype extrait et indexe
les documents, images et photos, offre une recherche texte/photo, filtre les
résultats par groupes d'accès côté serveur et expose des sources protégées. La
génération d'une réponse par VLM n'est pas incluse dans cette étape.

Le code est dans `src/maintidoc_l2/`; les points d'entrée et scripts de mesure sont
dans `scripts/`. Les tests automatiques vérifient notamment le filtre Qdrant,
l'exclusion de photos de test et l'accès PDF. La version d'équipe doit toutefois
encore être exécutée sur les services imposés en Docker Compose.

## Architecture d'ingestion

1. `load_inventory` valide les champs nécessaires de `corpus/inventaire.csv`, les
   chemins des 35 PDF, les IDs et les groupes d'accès.
2. PyMuPDF extrait le texte des pages et les tableaux quand ils sont détectables.
   Une page sans texte sélectionnable est rendue puis passée à l'OCR configuré.
3. Le texte est segmenté en blocs d'au plus 1 000 caractères avec chevauchement de
   120 caractères. Les éléments conservent document, version, page, type,
   équipement, groupe ACL et chemin source.
4. Les figures proviennent du manifeste du corpus; les photos et scénarios sont
   reliés aux documents à partir de `photos/photos_manifest.csv`. Les photos
   d'évaluation listées dans `corpus/evaluation/photo_holdout.txt` ne sont ni
   indexées ni téléversées.
5. Qdrant indexe les vecteurs nommés `text` et `visual`. PostgreSQL conserve les
   métadonnées et MinIO les PDF/images sources.

L'identifiant de point est déterministe selon document, version, page et élément.
`scripts/ingest.py` laisse à `index_elements` la responsabilité de recréer la
collection pour éviter une double création.

## Recherche et citations

La recherche textuelle utilise BGE-M3. Le mode multimodal ajoute une recherche
texte-vers-image avec l'encodeur vision-langage et peut encoder la photo fournie.
Les listes sont fusionnées par Reciprocal Rank Fusion. Les modalités retournées
indiquent les voies de recherche qui ont contribué au résultat.

Les résultats comprennent `document_id`, `version`, `page`, `element_id`, famille,
équipement et extrait. `document_url` ouvre la page correspondante du PDF source;
`asset_url` donne accès à la figure liée. Les téléchargements passent par l'API
authentifiée, renvoient des réponses privées sans cache et réappliquent le filtre
ACL.

## Modèle d'accès

Le jeton Bearer HMAC contient l'identifiant utilisateur, les groupes configurés et
une expiration. En production, remplacer ce mécanisme de démonstration par un
fournisseur d'identité; ne jamais accepter une identité ou un groupe transmis
librement par le navigateur.

Groupes configurés : `grp_pompes`, `grp_compresseurs`, `grp_responsables` et
`grp_soustraitants`. L'ACL de chaque document vient de l'inventaire. Le filtre de
groupe est envoyé avec la requête Qdrant avant classement, puis revérifié côté
application. Les réponses et métadonnées restituées ne révèlent pas les groupes
internes.

## Évaluation et vérification

`scripts/prepare_l2_evaluation.py` produit un jeu fixe de 20 questions à partir des
scénarios remis et crée le fichier de holdout photo. Les questions comprennent
recherches texte, photo, ambiguïtés, contradictions et accès. Le script
`scripts/evaluate_l2.py` calcule Recall@5 et MRR@10 lorsque le Qdrant d'équipe est
disponible; l'option `--local` sert au diagnostic avec Qdrant embedded.

Les scripts `scripts/benchmark_ocr.py` et
`scripts/benchmark_image_encoders.py` comparent les candidats sur le même corpus.
Les résultats détaillés sont placés sous `results/l2/`. Les références OCR du
manifeste ne transcrivent pas intégralement les pages, les quatre scans sont un
petit échantillon et les scores ne certifient pas une extraction prête pour usage
opérationnel.

Les tests ciblés sont lancés par :

```powershell
python -m pytest -q tests/test_maintidoc_l2.py
```

Le lancement réel des services impose Docker Desktop et un `.env` local distinct
des secrets; le daemon était indisponible pendant l'exécution préparatoire. Le
remote de l'équipe est configuré vers
`https://github.com/Aymene-Essifi/AI-VIsuelle-`; le tag `v0.2-L2` reste à publier.
