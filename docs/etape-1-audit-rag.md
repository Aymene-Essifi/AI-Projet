# MaintiDoc - audit de l'etape 1 RAG multimodal

**Statut :** audit initial verifie

## Resultat de la verification

Le depot contient deja une base complete pour poursuivre les six semaines du
cahier des charges. Une validation initiale a ete executee sur le socle existant :

- Suite Python : 83 tests passes et 40 sous-tests passes.
- Validation du corpus historique : resultat utilise uniquement comme baseline;
  le corpus remis doit etre valide avec ses propres scripts.
- `.env` : aucun fichier `.env` local present au moment de l'audit.
- `.gitignore` : `.env` est ignore et `.env.example` reste suivi.
- Docker : les services Compose sont declares, mais leur fonctionnement n'a pas
  ete confirme sur un daemon Docker actif.

Ces informations sont des observations de validation, pas des mesures de qualite
du modele ou des resultats de production.

## Etat de l'etape 1

| Exigence | Etat observe | Preuve ou limite |
|---|---|---|
| PDF et corpus | Presente | 35 PDF sont inventories sous `corpus/`, distincts de `data/universe.json`. |
| Extraction texte et images | Partiellement implementee | PyMuPDF, OCR, tableaux et photos sont geres dans `src/maintidoc_l2/ingestion.py`. |
| Embeddings textuels | Implementee avec encodeur modele | BGE-M3 est configure dans `src/maintidoc_l2/embeddings.py`. |
| Recherche visuelle | Implementee avec encodeur modele | Encodeur SigLIP configure dans le module d'embeddings. |
| Index vectoriel | Implementee avec Qdrant | Qdrant est choisi dans le cahier des charges et teste en mode embedded. |
| Recherche textuelle/visuelle | Implementee | Fusion RRF et filtres d'acces groupes dans `src/maintidoc_l2/retrieval.py`. |
| Interface Streamlit | Presente | Login Bearer, question, photo et affichage des resultats dans `src/maintidoc_l2/streamlit_app.py`. |
| API FastAPI | Presente | Routes d'authentification, recherche, PDF et assets dans `src/maintidoc_l2/api.py`. |
| Contrôle d'acces | Implementee au niveau du depot | ACL serveur, filtre Qdrant et verification des resultats; a reprendre bout en bout avec les services reels. |
| Reponse VLM | Hors socle operationnel confirme | Adaptateur present dans `app/vlm.py`, sans validation d'appel fournisseur reelle. |
| Workflow agentique | Partiel | LangGraph/MCP existent dans le depot historique, sans parcours Streamlit-MCP complet confirme. |

## Decisions pour la suite

1. Conserver les deux corpus comme sources separees.
2. Finaliser l'extension L2 sur le corpus remis avant toute migration vers
   PostgreSQL/PGVector.
3. Ne pas declarer Docker, MinIO, PostgreSQL ou un fournisseur VLM operationnels
   tant que les services reels n'ont pas ete demarrés et verifies.
4. Garder les secrets hors du depot; seuls des placeholders peuvent figurer dans
   `.env.example`.
5. Toute creation de ticket restera bloquee jusqu'a une approbation humaine
   explicite liee au contenu exact.

## Perimetre de passage de l'etape 1

Une etape est consideree prete lorsque :

- l'ingestion produit des elements avec document, version, page, ACL et fichier source;
- les recherches texte et photo appliquent les ACL avant et apres retrieval;
- l'interface charge un PDF ou utilise le corpus deja indexe;
- les tests ciblés passent sans appel modele externe;
- un compose reproductible demarre sur l'environnement de demonstration.
