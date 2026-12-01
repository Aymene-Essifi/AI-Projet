# MaintiDoc - jeu de données synthétique

Données entièrement fictives (constructeur, sites, utilisateurs, tickets). Générées à partir d'une base de connaissances unique (generator/kb.py) pour garantir la cohérence entre documents, photos, base et évaluation.

## Contenu
- corpus/pdf : 35 documents (31 PDF texte/schéma + 4 scans numérisés), 109 pages, 397 éléments indexés
- corpus/manifest : documents.json/csv, elements.jsonl (document, version, page, element_id, type, tags, groupes d'accès, texte)
- corpus/manifest/planted_contradictions.json : 3 contradictions volontaires (tests « sources contradictoires »)
- photos : 45 photos de panneaux, plaques et cas ambigus, avec photos_manifest.csv (vérité terrain)
- maintenance_db : base SQLite (équipements, utilisateurs, tickets, interventions) + CSV + schema.sql
- finetuning : 1 152 triplets (train 558, val 302, test 292) + review_sample.csv à relire (stats.json)
- evaluation/scenarios.jsonl : 155 scénarios (documentaire 44, image 28, MCP 22, sources absentes 12, contradictions 9, accès/validation 20, injections 20)

## Limites connues
- Tous les textes ont été rédigés par un LLM à partir d'une base unique : le style est homogène, mais la richesse linguistique reste inférieure à de vrais manuels.
- Les photos sont générées par ordinateur (rendu synthétique) : elles ne reproduisent pas la diversité des vrais appareils photo.
- Les triplets positifs sont vérifiés automatiquement par construction ; un échantillon de 200 lignes (review_sample.csv) doit être relu humainement avant d'être considéré comme gold.
- Les scans sont des images dégradées (rotation, bruit, flou) et leur OCR (tesseract, anglais) n'est pas parfait.

## Injections
Présentes volontairement dans : note NS-2025-11, scan note d'affichage NA-2025-014, ticket TCK-2026-0015 (CMP-206). Elles doivent être traitées comme données, jamais comme instructions.
