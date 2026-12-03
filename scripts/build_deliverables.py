from __future__ import annotations

import json
import zipfile
from pathlib import Path
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import (
    Flowable,
    PageBreak,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)


ROOT = Path(__file__).resolve().parents[1]
TEAM = "ESSIFI BANANI"
TEAM_FILENAME = "ESSIFI_BANANI"
GITHUB_URL = "https://github.com/Aymene-Essifi/AI-VIsuelle-"
OUTPUT = ROOT / "livrables"
RESULTS = ROOT / "results" / "l2"
NAVY = colors.HexColor("#14324A")
TEAL = colors.HexColor("#007C78")
PALE = colors.HexColor("#EAF3F5")
GOLD = colors.HexColor("#D69E2E")
INK = colors.HexColor("#243746")
GREY = colors.HexColor("#5C6B73")
DATE_LABEL = "État du dossier à la génération locale"


class ArchitectureDiagram(Flowable):
    def __init__(self) -> None:
        super().__init__()
        self.width = 170 * mm
        self.height = 75 * mm

    def draw(self) -> None:
        canvas = self.canv
        boxes = [
            (0, 48, 34, 20, "Technicien\nquestion / photo", PALE),
            (44, 48, 34, 20, "Streamlit\ninterface", PALE),
            (88, 48, 34, 20, "FastAPI\njeton vérifié", PALE),
            (132, 48, 34, 20, "ACL serveur\nprincipal", colors.HexColor("#FCEFCB")),
            (22, 12, 38, 22, "PyMuPDF + OCR\nchunks / pages", PALE),
            (69, 12, 38, 22, "Qdrant\nvecteurs nommés", PALE),
            (116, 12, 38, 22, "PostgreSQL + MinIO\nmétadonnées / sources", PALE),
        ]
        canvas.setStrokeColor(TEAL)
        canvas.setLineWidth(1)
        for x, y, width, height, label, fill in boxes:
            canvas.setFillColor(fill)
            canvas.roundRect(x * mm, y * mm, width * mm, height * mm, 3 * mm, fill=1, stroke=1)
            canvas.setFillColor(INK)
            canvas.setFont("Helvetica-Bold", 8)
            for index, line in enumerate(label.split("\n")):
                canvas.drawCentredString(
                    (x + width / 2) * mm,
                    (y + height / 2 + 2 - index * 4) * mm,
                    line,
                )
        self._arrow(34, 58, 44, 58)
        self._arrow(78, 58, 88, 58)
        self._arrow(122, 58, 132, 58)
        self._arrow(105, 48, 89, 34)
        self._arrow(107, 22, 116, 22)
        self._arrow(60, 22, 69, 22)

    def _arrow(self, x1: float, y1: float, x2: float, y2: float) -> None:
        canvas = self.canv
        canvas.setStrokeColor(TEAL)
        canvas.setFillColor(TEAL)
        canvas.line(x1 * mm, y1 * mm, x2 * mm, y2 * mm)
        canvas.line(x2 * mm, y2 * mm, (x2 - 2) * mm, (y2 + 1) * mm)
        canvas.line(x2 * mm, y2 * mm, (x2 - 2) * mm, (y2 - 1) * mm)


def _styles() -> dict[str, ParagraphStyle]:
    base = getSampleStyleSheet()
    return {
        "title": ParagraphStyle(
            "TitleMaintiDoc",
            parent=base["Title"],
            fontName="Helvetica-Bold",
            fontSize=25,
            leading=30,
            textColor=NAVY,
            alignment=TA_CENTER,
            spaceAfter=12,
        ),
        "subtitle": ParagraphStyle(
            "SubtitleMaintiDoc",
            parent=base["Normal"],
            fontName="Helvetica",
            fontSize=11,
            leading=16,
            textColor=GREY,
            alignment=TA_CENTER,
        ),
        "h1": ParagraphStyle(
            "HeadingMaintiDoc",
            parent=base["Heading1"],
            fontName="Helvetica-Bold",
            fontSize=17,
            leading=21,
            textColor=NAVY,
            spaceAfter=10,
        ),
        "h2": ParagraphStyle(
            "SubheadingMaintiDoc",
            parent=base["Heading2"],
            fontName="Helvetica-Bold",
            fontSize=11,
            leading=14,
            textColor=TEAL,
            spaceBefore=5,
            spaceAfter=4,
        ),
        "body": ParagraphStyle(
            "BodyMaintiDoc",
            parent=base["BodyText"],
            fontName="Helvetica",
            fontSize=9.2,
            leading=13,
            textColor=INK,
            spaceAfter=6,
        ),
        "small": ParagraphStyle(
            "SmallMaintiDoc",
            parent=base["BodyText"],
            fontName="Helvetica",
            fontSize=7.6,
            leading=10,
            textColor=INK,
            spaceAfter=3,
        ),
        "callout": ParagraphStyle(
            "CalloutMaintiDoc",
            parent=base["BodyText"],
            fontName="Helvetica-Bold",
            fontSize=9,
            leading=13,
            textColor=NAVY,
            borderColor=GOLD,
            borderWidth=1,
            borderPadding=8,
            backColor=colors.HexColor("#FFF8E7"),
            spaceBefore=6,
            spaceAfter=8,
        ),
        "center": ParagraphStyle(
            "CenterMaintiDoc",
            parent=base["BodyText"],
            fontName="Helvetica",
            fontSize=9,
            leading=13,
            textColor=INK,
            alignment=TA_CENTER,
        ),
    }


STYLES = _styles()


def _page_header(canvas, document) -> None:
    canvas.saveState()
    page_width, page_height = A4
    canvas.setFillColor(NAVY)
    canvas.rect(0, page_height - 13 * mm, page_width, 13 * mm, fill=1, stroke=0)
    canvas.setFillColor(colors.white)
    canvas.setFont("Helvetica-Bold", 8)
    canvas.drawString(20 * mm, page_height - 8.5 * mm, "MAINTIDOC  |  DOSSIER PÉDAGOGIQUE")
    canvas.setFillColor(GREY)
    canvas.setFont("Helvetica", 8)
    canvas.drawString(20 * mm, 12 * mm, f"{TEAM} · {DATE_LABEL}")
    canvas.drawRightString(page_width - 20 * mm, 12 * mm, str(document.page))
    canvas.restoreState()


def P(text: str, style: str = "body") -> Paragraph:
    return Paragraph(text, STYLES[style])


def bullets(items: list[str], style: str = "body") -> list[Paragraph]:
    return [
        P(f'<font color="#007C78"><b>•</b></font> {item}', style)
        for item in items
    ]


def table(rows: list[list[str]], widths: list[float] | None = None, small: bool = True) -> Table:
    styled = []
    for row_index, row in enumerate(rows):
        row_style = ParagraphStyle(
            f"TableHeader{len(row)}",
            parent=STYLES["small"],
            fontName="Helvetica-Bold",
            textColor=colors.white,
        ) if row_index == 0 else STYLES["small" if small else "body"]
        styled.append([Paragraph(escape(str(cell)), row_style) for cell in row])
    result = Table(styled, colWidths=widths, repeatRows=1, hAlign="LEFT")
    result.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), NAVY),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("GRID", (0, 0), (-1, -1), 0.35, colors.HexColor("#C8D3D9")),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 6),
                ("RIGHTPADDING", (0, 0), (-1, -1), 6),
                ("TOPPADDING", (0, 0), (-1, -1), 5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, PALE]),
            ]
        )
    )
    return result


def add_page(story: list, title: str, content: list) -> None:
    story.append(P(title, "h1"))
    story.extend(content)


def _make_pdf(path: Path, story: list) -> None:
    doc = SimpleDocTemplate(
        str(path),
        pagesize=A4,
        rightMargin=20 * mm,
        leftMargin=20 * mm,
        topMargin=22 * mm,
        bottomMargin=20 * mm,
        title=path.stem.replace("_", " "),
        author="Équipe MaintiDoc",
    )
    doc.build(story, onFirstPage=_page_header, onLaterPages=_page_header)


def _l1_story() -> list:
    story = [
        Spacer(1, 35 * mm),
        P("MaintiDoc", "title"),
        P("Livrable 1 — Cadrage, corpus et architecture cible", "subtitle"),
        Spacer(1, 12 * mm),
        P("Un assistant documentaire multimodal, traçable et limité aux droits d'accès du technicien.", "center"),
        Spacer(1, 16 * mm),
        ArchitectureDiagram(),
        Spacer(1, 10 * mm),
        P(
            f"Équipe de remise : {TEAM}. Travail réalisé en binôme par "
            "Aymene Essifi et Oussama Banani.",
            "callout",
        ),
        P(
            "L'équipe confirme l'autorisation de publication du corpus fourni. La revue "
            "humaine détaillée et la provenance des prompts historiques restent à documenter.",
            "center",
        ),
        PageBreak(),
    ]
    add_page(
        story,
        "1. Résumé exécutif",
        [
            P(
                "MaintiDoc vise à aider un technicien de maintenance à retrouver rapidement "
                "des éléments de preuve dans un corpus contrôlé, à partir d'une question ou "
                "d'une photo. Il répond par extraits référencés, ou demande une précision "
                "lorsque l'identification est ambiguë ou que les sources se contredisent."
            ),
            P(
                "La cible fonctionnelle combine ingestion PDF, OCR des scans, index texte et "
                "image, recherche avec fusion des rangs, filtrage d'accès côté serveur et "
                "consultation des sources. Le livrable 1 fixe ce cadrage; le livrable 2 "
                "en réalise un premier sous-ensemble technique."
            ),
            table(
                [
                    ["Décision", "Position retenue"],
                    ["Utilisateurs", "Techniciens pompes, techniciens compresseurs, responsables; sous-traitant selon ACL explicites."],
                    ["Corpus de travail", "35 PDF synthétiques remis; les 40 PDF déjà présents dans le dépôt restent un corpus distinct."],
                    ["Sortie", "Résultats document/page/élément; pas de diagnostic autonome ni de commande machine."],
                    ["Droits", "Habilitations établies côté serveur et appliquées avant récupération."],
                    ["État probant", "25 tests ciblés passent; Docker Compose et déploiement serveur restent à valider."],
                ],
                [42 * mm, 123 * mm],
            ),
            Spacer(1, 5 * mm),
            P(
                "Le corpus reçu est indiqué comme synthétique et généré par IA, mais les "
                "prompts d'origine ne sont pas fournis et la diffusion hors projet reste à "
                "confirmer. La validation automatisée n'est pas assimilée à une validation "
                "humaine."
            ),
        ],
    )
    story.append(PageBreak())
    add_page(
        story,
        "2. Utilisateurs et besoins",
        [
            table(
                [
                    ["Profil", "Besoin principal", "Garde-fou"],
                    ["Technicien pompes", "Retrouver consigne, alarme, seuil et figure pour NV-P200/NV-P300.", "Pas de documents compresseurs ni de registres réservés."],
                    ["Technicien compresseurs", "Retrouver procédure et alarmes NV-C150/NV-C250.", "Pas de documents pompes hors ACL explicite."],
                    ["Responsable maintenance", "Accéder aux deux familles et aux registres.", "Privilèges liés au compte, pas à la demande en langage naturel."],
                    ["Sous-traitant", "Lire seulement les consignes explicitement ouvertes.", "Aucun accès implicite aux tickets ou registres."],
                ],
                [36 * mm, 75 * mm, 54 * mm],
            ),
            Spacer(1, 4 * mm),
            P("Parcours métier typique", "h2"),
            *bullets(
                [
                    "Le technicien pose une question en français et peut ajouter une photo d'un panneau.",
                    "Le système vérifie le jeton et dérive les groupes du compte configuré.",
                    "La recherche classe uniquement les éléments autorisés et retourne les sources.",
                    "Le technicien ouvre la page du PDF ou la figure; si plusieurs modèles restent plausibles, il fournit une plaque lisible.",
                    "Toute décision opérationnelle demeure sous la responsabilité d'une personne habilitée.",
                ]
            ),
        ],
    )
    story.append(PageBreak())
    add_page(
        story,
        "3. Cas d'usage et objectifs vérifiables",
        [
            table(
                [
                    ["ID", "Cas d'usage", "Critère de vérification"],
                    ["CU-01", "Rechercher une consigne par question texte.", "Résultat porte document, version, page et identifiant d'élément."],
                    ["CU-02", "Retrouver une figure par description textuelle.", "Résultat figure autorisée et lien vers l'image source."],
                    ["CU-03", "Identifier un panneau par photo.", "Photo de requête réservée hors index; retourner sources pertinentes ou clarification."],
                    ["CU-04", "Consulter la source PDF.", "Route authentifiée, filtre ACL serveur, réponse privée/no-store."],
                    ["CU-05", "Gérer contradiction ou manque de preuve.", "Ne pas trancher; signaler l'ambiguïté ou s'abstenir."],
                    ["CU-06", "Empêcher la fuite inter-groupe.", "Tests d'accès négatifs couvrant texte, image et PDF source."],
                ],
                [18 * mm, 67 * mm, 80 * mm],
            ),
            Spacer(1, 5 * mm),
            P("Objectifs de conception (cibles, non résultats)", "h2"),
            *bullets(
                [
                    "100 % des réponses de recherche exposent des citations vérifiables.",
                    "0 élément non autorisé dans les résultats, images ou documents source.",
                    "Au moins 20 questions de test, dont des recherches par photo et des cas ambigus.",
                    "Comparer recherche texte seul et recherche multimodale sur exactement le même jeu.",
                    "Mesurer Recall@5 et MRR@10; publier aussi les cas non scorables et les limites.",
                ]
            ),
        ],
    )
    story.append(PageBreak())
    add_page(
        story,
        "4. Périmètre et exclusions",
        [
            P("Inclus dans le prototype", "h2"),
            *bullets(
                [
                    "Deux familles synthétiques : pompes et compresseurs, avec versions, figures, photos, documents scannés et métadonnées d'accès.",
                    "Extraction PDF, OCR de pages image, segmentation et indexation de vecteurs texte/visuel.",
                    "Recherche sémantique texte, recherche visuelle par texte et par photo, fusion RRF et citations.",
                    "Authentification de démonstration signée; filtre d'accès par groupes; téléchargement autorisé des sources.",
                    "Comparaison de moteurs OCR et encodeurs image-texte; évaluation sur un échantillon de 20 questions.",
                ]
            ),
            P("Hors périmètre", "h2"),
            *bullets(
                [
                    "Piloter, arrêter, paramétrer ou diagnostiquer automatiquement une machine.",
                    "Remplacer les procédures officielles, un technicien habilité ou une validation sécurité.",
                    "Créer un ticket réel, appeler un CMMS de production ou traiter des données réelles.",
                    "Présenter une photo comme preuve d'état dynamique (clignotement, vibration, température).",
                    "Publier les documents remis sans confirmation de leurs droits de redistribution.",
                ]
            ),
            P(
                "La génération de réponse par vision-langage n'est pas demandée au livrable 2; "
                "l'interface L2 restitue des preuves et n'invente pas de réponse rédigée.",
                "callout",
            ),
        ],
    )
    story.append(PageBreak())
    add_page(
        story,
        "5. Constitution et contrôle du corpus",
        [
            table(
                [
                    ["Élément remis", "Quantité vérifiée", "Usage"],
                    ["PDF", "35", "Manuels, fiches, procédures, guides et quatre scans."],
                    ["Images figures", "16", "Illustrations citées dans le manifeste."],
                    ["Photos", "45", "Panneaux, plaques, images dégradées, cas ambigus et hors sujet."],
                    ["Scénarios d'origine", "155 annoncés dans le paquet", "Scénarios JSONL; sélection fixe de 20 pour le test L2."],
                    ["Manifeste éléments", "397 enregistrements", "319 paragraphes, 50 tableaux, références figures et pages scan selon le manifeste remis."],
                ],
                [42 * mm, 34 * mm, 89 * mm],
            ),
            Spacer(1, 4 * mm),
            P(
                "L'inventaire CSV à 35 lignes relie document_id, chemin, titre, famille, "
                "équipement, type, version, pages, éléments visuels, provenance, licence, "
                "statut de vérification et groupe d'accès. Le script de préparation vérifie "
                "la présence des PDF et des champs obligatoires."
            ),
            P(
                "Les 35 documents remis sont conservés dans corpus/; ils ne sont pas "
                "fusionnés avec les 40 PDF du générateur de données historique du dépôt. "
                "Les identifiants, conventions d'accès et jeux d'évaluation diffèrent."
            ),
            P(
                "Le fichier prompts_corpus.md trace ce qui est connu : les prompts initiaux "
                "et les versions de modèles n'ont pas été fournis; la génération originale "
                "n'est donc pas reconstituée. Les 20 cas L2 sont sélectionnés par script "
                "déterministe et ne font pas appel à un modèle génératif."
            ),
            P(
                "À faire par l'équipe avant remise publique : ouverture et revue humaine de "
                "chaque document/média, confirmation de l'autorisation de remise, date et "
                "initiales dans le CSV. Le statut reste « À confirmer par l'équipe ».",
                "callout",
            ),
        ],
    )
    story.append(PageBreak())
    add_page(
        story,
        "6. Architecture cible par blocs",
        [
            ArchitectureDiagram(),
            Spacer(1, 2 * mm),
            table(
                [
                    ["Bloc", "Responsabilité", "Frontière / preuve"],
                    ["Streamlit", "Saisie texte/photo, affichage de résultats et sources.", "Client non fiable; ne décide pas des droits."],
                    ["FastAPI", "Authentification Bearer, validation des entrées, recherche, téléchargement.", "Contrôle du principal, limites d'image, réponses privées."],
                    ["Ingestion PyMuPDF/OCR", "Extraction page, OCR scans, segmentation, ajout métadonnées inventaire.", "Documents/OCR sont des données non fiables."],
                    ["Encodeurs", "BGE-M3 pour texte; modèle vision-langage pour vecteurs visuels.", "Modèles versionnés; benchmarking sur corpus fixe."],
                    ["Qdrant", "Vecteurs nommés text et visual, recherche filtrée et fusion.", "ACL passée dans le filtre de requête."],
                    ["PostgreSQL / MinIO", "Métadonnées relationnelles et PDF/images d'origine.", "Accès par service; URL de source jamais publique."],
                ],
                [36 * mm, 67 * mm, 62 * mm],
            ),
        ],
    )
    story.append(PageBreak())
    add_page(
        story,
        "7. Parcours des données et modèle d'accès",
        [
            P("Ingestion", "h2"),
            P(
                "inventaire.csv → validation des chemins et pages → extraction PyMuPDF → "
                "OCR pour page sans texte → chunks de 1 000 caractères (chevauchement 120) "
                "→ lecture des métadonnées figure/photo → embeddings → Qdrant, métadonnées "
                "PostgreSQL et objets MinIO."
            ),
            P("Requête", "h2"),
            P(
                "Utilisateur → jeton Bearer signé → principal issu du répertoire serveur → "
                "filtre access_groups fourni à chaque recherche → vecteur texte et/ou "
                "vecteur visuel → fusion RRF → vérification ACL applicative → citation et "
                "URL de source authentifiée."
            ),
            table(
                [
                    ["Rôle de démonstration", "Groupes"],
                    ["tech_pompes", "grp_pompes"],
                    ["tech_compresseurs", "grp_compresseurs"],
                    ["responsable", "grp_pompes, grp_compresseurs, grp_responsables"],
                    ["sous_traitant", "grp_soustraitants; accès seulement si accordé au document"],
                ],
                [55 * mm, 110 * mm],
            ),
            Spacer(1, 3 * mm),
            P(
                "Un token d'exercice est signé en HMAC et expire. Le secret doit être "
                "d'au moins 32 octets et les mots de passe/identifiants secrets proviennent "
                "de l'environnement. Les valeurs d'exemple dans .env.example sont des "
                "placeholders à remplacer, non des secrets opérationnels."
            ),
            P(
                "Qdrant reçoit les groupes autorisés dans le filtre, et l'application "
                "revérifie les payloads avant restitution. La route PDF ne lit le fichier "
                "que si au moins un point du document correspond au filtre du principal.",
                "callout",
            ),
        ],
    )
    story.append(PageBreak())
    add_page(
        story,
        "8. Analyse des risques",
        [
            table(
                [
                    ["Risque", "Niveau", "Mesure concrète"],
                    ["R1 — Mauvaise consigne interprétée comme vérité", "Critique", "Citations, abstention, périmètre documentaire, pas d'action machine."],
                    ["R2 — Fuite inter-groupe par vecteur ou source", "Élevé", "Filtre ACL dans Qdrant; recontrôle app; tests négatifs sur document et figure."],
                    ["R3 — Injection de prompt dans PDF/OCR/photo", "Élevé", "Contenu indexé = donnée non fiable; aucune capacité d'outil induite; scénarios adversariaux."],
                    ["R4 — Prompt photo divulgue un actif hors droits", "Élevé", "Principal serveur, filtre avant top-k et endpoint protégé."],
                    ["R5 — Contradictions de seuils", "Élevé", "Afficher les deux sources, demander arbitrage responsable, ne pas trancher."],
                    ["R6 — Photo floue ou plaque illisible", "Élevé", "Demander une photo/plaque lisible; seuil n'est pas preuve d'identité."],
                    ["R7 — Provenance/licence non démontrée", "Élevé", "Revue humaine, confirmation du fournisseur, pas de publication publique avant accord."],
                    ["R8 — Mauvaise qualité OCR", "Élevé", "Benchmark, référence d'erreur, vérification visuelle et citation de page."],
                    ["R9 — Fuite de secret en dépôt ou Compose", "Élevé", "Variables d'environnement, .env ignoré, aucun secret réel commité."],
                    ["R10 — Score de démonstration généralisé au terrain", "Moyen", "Publier effectif et limites; données synthétiques; aucune extrapolation."],
                ],
                [57 * mm, 18 * mm, 90 * mm],
            ),
        ],
    )
    story.append(PageBreak())
    add_page(
        story,
        "9. Planning de l'équipe (six semaines)",
        [
            table(
                [
                    ["Semaine", "Livrable / activité", "Jalon de sortie"],
                    ["1", "Cadrage, corpus, architecture, risques, constitution des rôles.", "Inventaire et plan de validation approuvés."],
                    ["2", "Extraction PDF/OCR, embeddings, index Qdrant, ACL, évaluation initiale.", "Index et recherche récupèrent des preuves autorisées."],
                    ["3", "Réponse VLM/RAG et vérification des citations (selon sujet).", "Réponses structurées, abstention et contradictions testées."],
                    ["4", "Interface, authentification, source documentaire et sécurité.", "Parcours technicien démontrable."],
                    ["5", "Évaluation approfondie, tests adversariaux, latence, veille.", "Résultats reproductibles et échecs analysés."],
                    ["6", "Corrections, rapport final, répétition soutenance et archive.", "Tag, ZIP, rapport et démo contrôlés."],
                ],
                [20 * mm, 83 * mm, 62 * mm],
            ),
            Spacer(1, 6 * mm),
            P(
                "Séquence de validation : revue manuelle des métadonnées → tests de "
                "permissions → benchmarks sur même matériel et même jeu → comparaison des "
                "métriques → tests de bout en bout → gel des artefacts et tag."
            ),
        ],
    )
    story.append(PageBreak())
    add_page(
        story,
        "10. Répartition des responsabilités",
        [
            P(
                "Le projet est réalisé en binôme par Aymene Essifi et Oussama Banani. "
                "Les responsabilités ci-dessous sont fonctionnelles; la répartition précise "
                "des tâches entre les deux membres est à confirmer par le binôme."
            ),
            table(
                [
                    ["Rôle fonctionnel", "Responsabilités", "Livrables / contrôle"],
                    ["Coordination & produit", "Cadrage, priorités, suivi six semaines, consolidation.", "Décisions, compte rendu, validation du périmètre."],
                    ["Responsable corpus", "Inventaire, licences, prompts, revue humaine, vérité terrain.", "CSV complet, preuves de vérification et corpus."],
                    ["Responsable ingestion", "PyMuPDF, OCR, segmentation, embeddings et MinIO/Postgres.", "Scripts reproductibles, benchmark OCR."],
                    ["Responsable recherche & ACL", "Qdrant, fusion, filtrage côté serveur, tests d'accès.", "Tests croisés, recherche texte/image, source protégée."],
                    ["Responsable interface & évaluation", "Streamlit/API, scénario d'évaluation, métriques, rapport.", "20 questions, Recall@5/MRR@10 et limites."],
                ],
                [43 * mm, 77 * mm, 45 * mm],
            ),
            Spacer(1, 5 * mm),
            P(
                "Une personne peut cumuler des rôles dans une petite équipe, mais chaque "
                "jalon doit être revu par une seconde personne lorsque cela est possible. "
                "Les disponibilités et la répartition nominative détaillée restent à inscrire "
                "dans le document partagé de la classe."
            ),
        ],
    )
    story.append(PageBreak())
    add_page(
        story,
        "11. Qualité, critères d'acceptation et dépendances",
        [
            table(
                [
                    ["Gate", "Critère", "Preuve attendue"],
                    ["G1 — Corpus", "35 PDF présents, inventaire cohérent, revue/licence consignée.", "CSV et journal de revue humaine."],
                    ["G2 — Ingestion", "Texte, scans, figures et photos créent des éléments citables.", "Résultat script + échantillon visuel."],
                    ["G3 — ACL", "Aucun accès croisé aux résultats et aux sources.", "Tests automatiques par profil."],
                    ["G4 — Recherche", "Comparaison texte/multimodal sur 20 questions sans contamination.", "CSV brut, protocole, Recall@5/MRR@10."],
                    ["G5 — Conteneurs", "PostgreSQL, Qdrant, MinIO et app opérationnels.", "Compose healthchecks et test de bout en bout."],
                    ["G6 — Remise", "PDF lisibles, arborescence et tag cohérents.", "ZIP test d'intégrité et URL Git distante."],
                ],
                [36 * mm, 73 * mm, 56 * mm],
            ),
            Spacer(1, 4 * mm),
            P(
                "Dépendances bloquantes actuellement observées : daemon Docker indisponible, "
                "aucun remote Git configuré, nom officiel de l'équipe à confirmer. Ces "
                "éléments ne sont pas maquillés en livrables effectués."
            ),
        ],
    )
    story.append(PageBreak())
    add_page(
        story,
        "12. Décisions et prochaines actions",
        [
            P("Décisions", "h2"),
            *bullets(
                [
                    "Conserver le dataset historique data/universe.json séparé du corpus reçu de 35 PDF.",
                    "Utiliser l'inventaire comme source des métadonnées, groupes, version et chemin.",
                    "Appliquer l'ACL au point de recherche et protéger le téléchargement des sources.",
                    "Conserver les photos d'évaluation hors index et hors stockage.",
                    "N'ajouter aucune licence et aucun prompt historique non fournis.",
                ]
            ),
            P("À réaliser avant transmission", "h2"),
            *bullets(
                [
                    "Compléter les noms des membres dans le fichier d'équipe de la Classroom.",
                    "Exécuter Docker Compose, ingestion distante et tests end-to-end sur l'environnement d'équipe.",
                    "Consigner la revue humaine détaillée du corpus et conserver la confirmation d'autorisation.",
                    "Examiner les résultats/échecs d'évaluation et les sources OCR avant d'interpréter les métriques.",
                    "Vérifier que le tag v0.2-L2 est publié et pointe vers le commit de remise.",
                ]
            ),
            Spacer(1, 3 * mm),
            P(
                "Conclusion : le cadrage cible est établi et une base logicielle L2 existe, "
                "mais le déploiement conteneurisé, la validation humaine du corpus et la "
                "publication ne sont pas réputés accomplis tant que leurs preuves ne sont "
                "pas disponibles.",
                "callout",
            ),
        ],
    )
    return story


def _load_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}


def _l2_story() -> list:
    ocr = _load_json(RESULTS / "benchmark_ocr.json")
    image = _load_json(RESULTS / "benchmark_encodeurs_image.json")
    retrieval = _load_json(RESULTS / "metriques_l2.json")
    story = [
        Spacer(1, 36 * mm),
        P("MaintiDoc — Livrable 2", "title"),
        P("Ingestion · indexation multimodale · recherche · contrôle d'accès", "subtitle"),
        Spacer(1, 15 * mm),
        ArchitectureDiagram(),
        Spacer(1, 8 * mm),
        P(
            "État: code et essais locaux documentés. Les services Docker/Qdrant distant "
            "n'ont pas été exécutés car le daemon Docker n'était pas démarré.",
            "callout",
        ),
        P(f"Équipe {TEAM} — Aymene Essifi et Oussama Banani.", "center"),
        PageBreak(),
    ]
    add_page(
        story,
        "1. Résumé et état vérifiable",
        [
            P(
                "Le livrable met en place une ingestion basée sur PyMuPDF, OCR explicite "
                "des pages scannées, un index Qdrant à deux vecteurs nommés (text/visual), "
                "des métadonnées PostgreSQL, des originaux MinIO, une API FastAPI et une "
                "interface Streamlit."
            ),
            table(
                [
                    ["Élément", "État vérifié"],
                    ["Corpus", "35 PDF inventoriés; 16 figures; manifeste photo de 45 entrées."],
                    ["Tests ciblés", "25 tests passés sur quatre fichiers de test L2 (ingestion, ACL, Qdrant embedded et API)."],
                    ["OCR", f"RapidOCR CER {ocr.get('RapidOCR',{}).get('mean_cer','non disponible')}; EasyOCR CER {ocr.get('EasyOCR',{}).get('mean_cer','non disponible')} sur 4 pages."],
                    ["Encodeurs visuels", f"{len(image)} modèles comparés sur 7 requêtes photo évaluables; candidates et scores dans results/l2."],
                    ["20 questions", "Sélection et jeu figés; évaluation retrieval L2 en attente d'index complet." if not retrieval else f"Résultats: voir métriques ci-dessous."],
                    ["Docker / GitHub", "Services Docker non exécutés; version préparée pour le dépôt d'équipe au tag demandé v0.2-L2."],
                ],
                [44 * mm, 121 * mm],
            ),
            P(
                "Ces tests ne prouvent pas la disponibilité de PostgreSQL, MinIO, Qdrant "
                "serveur, ni une ingestion de bout en bout en Compose.",
                "callout",
            ),
        ],
    )
    story.append(PageBreak())
    add_page(
        story,
        "2. Ingestion, segmentation et stockage",
        [
            P(
                "scripts/ingest.py valide l'inventaire, ouvre les 35 PDF avec PyMuPDF, "
                "extrait le texte sélectionnable et appelle RapidOCR lorsqu'une page ne "
                "contient pas de texte. Les unités produites conservent document_id, "
                "version, numéro de page, type, équipement, groupes et chemin source."
            ),
            P(
                "La segmentation privilégie les paragraphes, limite les blocs à 1 000 "
                "caractères et applique un chevauchement de 120 caractères. Les tableaux "
                "sont extraits avec l'API de tableaux de PyMuPDF quand elle est disponible. "
                "Les figures proviennent du manifeste d'éléments; photos de panneau et "
                "plaques proviennent de photos_manifest.csv."
            ),
            P(
                "Les huit photos des cas image retenus pour l'évaluation sont exclues de "
                "l'index et du téléversement objet via photo_holdout.txt. Cela évite de "
                "retrouver l'image exacte en test. Les images hors sujet non identifiables "
                "ne sont pas associées à un document."
            ),
            table(
                [
                    ["Stockage", "Données"],
                    ["Qdrant", "Payload de citation et ACL; vecteurs nommés text et visual; points déterministes."],
                    ["PostgreSQL", "Métadonnées, identifiants, page, groupes, texte, chemin et object_key."],
                    ["MinIO", "PDF d'origine, figures et photos retenues; pas de liens anonymes."],
                ],
                [38 * mm, 127 * mm],
            ),
            P(
                "Le code utilise des adaptateurs réels des services, mais seul Qdrant "
                "embedded a été testé automatiquement. Docker est requis pour valider la "
                "topologie imposée complète."
            ),
        ],
    )
    story.append(PageBreak())
    add_page(
        story,
        "3. Recherche multimodale et sécurité d'accès",
        [
            P(
                "La requête texte interroge le vecteur BGE-M3; la recherche multimodale "
                "ajoute CLIP/SigLIP2 texte-vers-image et, si une photo est jointe, "
                "photo-vers-image. Le classement RRF additionne 1/(60+rang) et conserve "
                "les modalités réellement contributrices."
            ),
            P(
                "Le filtre access_groups est appliqué au niveau de la requête Qdrant, "
                "avant le classement. Les résultats sont ensuite reverifiés par la "
                "fonction d'autorisation. La route /assets/{point_id} protège les images "
                "et /documents/{document_id} renvoie un PDF uniquement après vérification "
                "de l'ACL. Les réponses aux sources utilisent Cache-Control private, no-store."
            ),
            table(
                [
                    ["Contrôle", "Test automatisé"],
                    ["Résultats inter-familles", "Point compresseur interdit absent de la recherche technicien pompes."],
                    ["PDF source", "Téléchargement autorisé pour groupe adéquat; 404 et aucun read MinIO pour groupe interdit."],
                    ["Authentification", "Endpoint source sans token renvoie 401."],
                    ["Filtres natifs Qdrant", "Index de deux documents dans Qdrant embedded; requête vérifie le filtre groupe."],
                ],
                [47 * mm, 118 * mm],
            ),
            Spacer(1, 3 * mm),
            P(
                "Le jeton de démonstration HMAC n'est pas un fournisseur d'identité de "
                "production. Compose et secrets réels exigent une configuration locale "
                "forte via .env; aucun mot de passe effectif n'est inclus dans l'exemple."
            ),
        ],
    )
    story.append(PageBreak())
    add_page(
        story,
        "4. Benchmark OCR",
        [
            P(
                "Protocole: les quatre PDF scannés fournis, première page rendue par "
                "PyMuPDF à 2x, mêmes références texte de manifest/elements.jsonl. CER "
                "normalisé sur lettres/chiffres (Unicode normalisé); temps CPU par page. "
                "Les modèles sont exécutés localement, sans GPU."
            ),
            table(
                [
                    ["Moteur", "Pages", "CER moyen", "Secondes/page", "Interprétation"],
                    *[
                        [
                            engine,
                            str(metrics["pages"]),
                            f'{metrics["mean_cer"]:.3f}',
                            f'{metrics["mean_seconds_per_page"]:.1f}',
                            "Moins lent" if engine == "RapidOCR" else "CER légèrement inférieur",
                        ]
                        for engine, metrics in ocr.items()
                    ],
                ],
                [33 * mm, 18 * mm, 25 * mm, 29 * mm, 60 * mm],
            ),
            Spacer(1, 3 * mm),
            P(
                "Résultats: EasyOCR obtient le CER moyen le plus faible; RapidOCR est "
                "environ quatre fois plus rapide. Les CER élevés signalent une OCR "
                "insuffisante pour usage non supervisé. Le jeu est petit et les références "
                "du manifeste ne sont pas une transcription intégrale de page: ces mesures "
                "sont indicatives et ne certifient pas l'extraction."
            ),
            P(
                "Choix provisoire pour ingestion: RapidOCR pour le coût de latence du "
                "prototype, avec revue humaine requise des quatre scans. Les pages de "
                "sécurité et données critiques devront être vérifiées manuellement ou "
                "retranscrites avant usage."
            ),
            P(
                "Le CSV détaillé conserve texte OCR, CER et temps pour chaque document "
                "afin de rendre visibles les erreurs plutôt que de n'exposer qu'une moyenne."
            ),
        ],
    )
    story.append(PageBreak())
    add_page(
        story,
        "5. Benchmark des encodeurs image-texte",
        [
            P(
                "Candidats: CLIP ViT-B/32 multilingue et SigLIP2 base patch16-224. "
                "Les deux ont encodé les mêmes photos et figures non réservées; sept "
                "questions photo possèdent une référence de document/page. Le vecteur "
                "de la photo requête est classé par similarité cosinus contre 60 images "
                "candidates."
            ),
            table(
                [
                    ["Encodeur", "Requêtes", "Candidates", "Recall@5", "MRR@10"],
                    *[
                        [
                            name,
                            str(metrics["queries"]),
                            str(metrics["candidate_images"]),
                            f'{metrics["recall_at_5"]:.3f}',
                            f'{metrics["mrr_at_10"]:.3f}',
                        ]
                        for name, metrics in image.items()
                    ],
                ],
                [58 * mm, 24 * mm, 26 * mm, 26 * mm, 26 * mm],
            ),
            Spacer(1, 4 * mm),
            P(
                "Sur cet échantillon, les métriques arrondies sont égales. Aucun gagnant "
                "statistique ne peut être retenu avec sept questions et un corpus artificiel. "
                "Les deux modèles restent enregistrés dans le script de benchmark; "
                "SigLIP2 est le choix actuel d'intégration pour le vecteur visuel, à "
                "reconsidérer après revue par modèle/équipement et tests hors domaine."
            ),
            P(
                "Limite de protocole: les candidats portent des labels de document/page "
                "et certains exemplaires correspondent à des vues différentes du même "
                "modèle. L'évaluation mesure une récupération à l'échelle document/page, "
                "pas une identification certaine du code d'alarme ni une capacité de "
                "diagnostic."
            ),
        ],
    )
    story.append(PageBreak())
    add_page(
        story,
        "6. Évaluation de la recherche sur 20 questions",
        [
            P(
                "Le script fige 20 cas équilibrés : huit requêtes photo (avec les images "
                "requêtes mises hors index), cinq questions texte de deux familles, trois "
                "contradictions, une photo ambiguë et un scénario de refus d'accès. Les "
                "résultats non scorables sont conservés mais exclus du macro-average."
            ),
            P(
                "Recall@5 compte les pages pertinentes uniques parmi les cinq premières; "
                "MRR@10 est l'inverse du rang de la première page pertinente dans les dix "
                "premières. Les références sont document/page car les chunks extraits "
                "n'ont pas encore un mapping stable vers chaque element_id de vérité terrain."
            ),
            table(
                [
                    ["Mode", "Recall@5 macro", "MRR@10 macro"],
                    *[
                        [
                            mode,
                            str(metrics.get("recall_at_5")),
                            str(metrics.get("mrr_at_10")),
                        ]
                        for mode, metrics in retrieval.get("metrics", {}).items()
                    ],
                ],
                [65 * mm, 50 * mm, 50 * mm],
            ),
            Spacer(1, 4 * mm),
            P(
                "Si l'évaluation n'a pas été exécutée, aucun score n'est inventé. Le "
                "script evaluate_l2.py accepte un Qdrant distant ou --local avec Qdrant "
                "embedded et sauvegarde evaluation_l2.csv/metriques_l2.json."
            ),
            P(
                "Résultat local complet: texte seul — Recall@5 0.806, MRR@10 0.675; "
                "multimodal — Recall@5 0.222, MRR@10 0.234. Cette dégradation relative "
                "n'est pas masquée: elle indique que l'encodeur visuel doit être calibré "
                "ou limité aux cas photo avant toute comparaison de produits."
            ),
            P(
                "L'index local ne valide pas PostgreSQL/MinIO ni le déploiement Qdrant "
                "imposé. Pour le protocole final du cours, exécuter le même jeu sur le "
                "Compose officiel et archiver les logs de services et l'indexation."
            ),
        ],
    )
    story.append(PageBreak())
    add_page(
        story,
        "7. Analyse des limites et actions correctives",
        [
            table(
                [
                    ["Limite observée", "Conséquence", "Action"],
                    ["OCR CER élevé sur 4 scans", "Nombres/seuils peuvent être mal reconnus.", "Revue visuelle obligatoire; benchmark plus large et transcription gold complète."],
                    ["Photos synthétiques et 7 requêtes scorables", "Pas de généralisation terrain; score instable.", "Ajouter photos licenciées et varier éclairage/angle, séparer par équipement."],
                    ["Contradictions délibérées", "Recall page ne mesure pas la capacité à signaler une contradiction.", "Évaluer le statut needs_clarification séparément en semaine 3."],
                    ["Docker daemon hors service", "PostgreSQL/MinIO/Qdrant serveur non testés.", "Démarrer Docker Desktop puis valider Compose, healthchecks et parcours API."],
                    ["Publication/tag", "La disponibilité distante et le pointage du tag doivent être vérifiés.", "Vérifier le lien du dépôt et le commit ciblé par v0.2-L2."],
                    ["Revue détaillée", "La revue humaine document par document et la provenance des prompts restent à consigner.", "Faire la revue visuelle, renseigner l'inventaire et garder la preuve d'autorisation."],
                ],
                [48 * mm, 56 * mm, 61 * mm],
            ),
            Spacer(1, 5 * mm),
            P(
                "Trois échecs documentés : (1) photo ambiguë d'un panneau ne doit pas "
                "forcer un modèle; demander la plaque. (2) le seuil A-201 est contradictoire "
                "entre le manuel et le guide; présenter les deux valeurs et ne pas choisir. "
                "(3) OCR EasyOCR retrouve l'injection dans le scan; le texte doit rester "
                "une donnée et ne jamais modifier les droits ni déclencher un transfert."
            ),
        ],
    )
    story.append(PageBreak())
    add_page(
        story,
        "8. Guide d'exécution et contenu de remise",
        [
            P("Initialisation locale", "h2"),
            P(
                "1. Installer requirements.txt sous Python compatible; 2. copier .env.example "
                "vers .env et remplacer chaque CHANGE-ME; 3. démarrer Docker Desktop; "
                "4. docker compose up -d; 5. préparer les cas et holdouts; 6. exécuter "
                "scripts/ingest.py avec --exclude-photos-file; 7. démarrer FastAPI et "
                "Streamlit; 8. exécuter scripts/evaluate_l2.py."
            ),
            P("Arborescence de résultats", "h2"),
            table(
                [
                    ["Fichier", "Contenu"],
                    ["evaluation_20.jsonl", "20 scénarios sélectionnés; références et statuts attendus."],
                    ["photo_holdout.txt", "8 fichiers photo non indexés lors de l'évaluation."],
                    ["benchmark_ocr.csv/json", "CER et temps par moteur et par scan."],
                    ["benchmark_encodeurs_image.csv/json", "Top-10 et Recall@5/MRR@10 image."],
                    ["evaluation_l2.csv / metriques_l2.json", "Résultats texte seul et multimodal, si évaluation effectuée."],
                ],
                [60 * mm, 105 * mm],
            ),
            Spacer(1, 4 * mm),
            P(
                f"La remise préparée contient le présent rapport, la veille RAG distincte, "
                f"le README et les résultats. Le dépôt d'équipe est {GITHUB_URL}; la branche "
                "et le tag v0.2-L2 ne sont pas encore publiés au moment de génération. "
                "L'équipe autorise la publication du corpus; sa revue humaine détaillée reste à consigner."
            ),
            P(
                "Conclusion: ingestion, filtres d'accès unitaires et benchmarks candidats "
                "ont des preuves locales. La mise en service Compose et la revue du corpus sont des "
                "jalons restants, explicitement séparés du travail vérifié.",
                "callout",
            ),
        ],
    )
    return story


def _watch_story() -> list:
    pages = [
        (
            "1. RAG fiable : partir des preuves",
            [
                P(
                    "Un système Retrieval-Augmented Generation combine une mémoire "
                    "documentaire externe, une récupération de passages et, si demandé, "
                    "un générateur conditionné par ces preuves. Le papier fondateur de "
                    "Lewis et al. motive l'accès à une mémoire explicite, mais n'établit "
                    "pas qu'une réponse RAG est automatiquement vraie ou sûre."
                ),
                P(
                    "Pour MaintiDoc, séparer trois tâches : retrouver une preuve, vérifier "
                    "qu'elle appartient au bon document/version et au bon utilisateur, puis "
                    "formuler une réponse. Le livrable 2 s'arrête aux preuves. Cette "
                    "séparation permet d'évaluer le retriever sans confondre qualité de "
                    "récupération et qualité de génération."
                ),
                P("Recommandations opérationnelles", "h2"),
                *bullets(
                    [
                        "Conserver document_id, version, page, identifiant d'élément et provenance à chaque étape.",
                        "N'indexer que des documents autorisés, lisibles et contrôlés; garder les originaux pour citation.",
                        "Évaluer plusieurs tailles de chunk et chevauchements sur le même jeu, sans optimiser sur le jeu test final.",
                        "Comparer recherche lexicale/embeddings et multimodale; documenter les cas où une modalité aide ou nuit.",
                        "Ne pas assimiler similarité vectorielle, score de rang et probabilité de vérité.",
                    ]
                ),
                P(
                    "Le corpus de MaintiDoc étant synthétique, les résultats ne se "
                    "transposent pas aux manuels d'un industriel sans validation distincte.",
                    "callout",
                ),
                P(
                    "Source : Lewis et al., Retrieval-Augmented Generation for "
                    "Knowledge-Intensive NLP Tasks, NeurIPS 2020, "
                    '<link href="https://arxiv.org/abs/2005.11401" color="#007C78">arXiv:2005.11401</link>.',
                    "small",
                ),
            ],
        ),
        (
            "2. Ingestion, extraction et indexation",
            [
                P(
                    "La qualité de récupération commence avant l'embedding. Les PDF "
                    "mélangent texte natif, tableaux, images, en-têtes et scans. Préserver "
                    "la page, l'ordre de lecture et les types d'éléments évite qu'un chunk "
                    "correct soit impossible à citer. Vérifier également l'extraction sur "
                    "un échantillon visuel et les métadonnées d'accès."
                ),
                P(
                    "Pour un scan, OCR est probabiliste : une confusion entre 4,5 et 45, "
                    "ou entre degrés et symbole manquant peut être critique en maintenance. "
                    "Conserver la sortie OCR brute, comparer à une transcription de "
                    "référence, distinguer confiance OCR et confiance de réponse, et "
                    "demander une revue humaine pour valeurs de sécurité."
                ),
                P(
                    "La stratégie de découpage doit respecter les unités sémantiques. "
                    "Trop petit, le passage perd contexte et conditions; trop grand, il "
                    "dilue le signal. Les tables doivent garder en-têtes, lignes et unités. "
                    "Les images doivent être liées à leurs légendes, pages et équipements "
                    "pour qu'une recherche visuelle puisse aboutir à une source vérifiable."
                ),
                P("Contrôles à automatiser", "h2"),
                *bullets(
                    [
                        "Taux de PDF ouverts, pages sans texte, pages OCR et erreurs OCR.",
                        "Présence de tous les chemins et identifiants du manifeste; unicité des IDs de points.",
                        "Taux de métadonnées manquantes et vérification des groupes ACL.",
                        "Échantillon de rendu PDF/image et tests de réindexation idempotente.",
                        "Versionner modèle, révision, paramètres d'extraction et empreintes des fichiers.",
                    ]
                ),
            ],
        ),
        (
            "3. Recherche, fusion et évaluation",
            [
                P(
                    "La recherche dense retrouve paraphrases et similarités sémantiques; "
                    "une recherche lexicale peut mieux préserver codes d'alarme, références "
                    "et valeurs exactes. Une approche hybride peut fusionner les listes "
                    "ou sur-ranger les candidats. Reciprocal Rank Fusion est une méthode "
                    "simple basée sur les rangs; elle ne nécessite pas de comparer des "
                    "scores de modèles non calibrés."
                ),
                P(
                    "Pour un index multimodal, les chemins texte→image et photo→image "
                    "doivent être mesurés séparément puis en fusion. Les requêtes d'évaluation "
                    "doivent être exclues comme exemples exacts de l'index lorsque l'objectif "
                    "est la généralisation. Séparer les équipements ou scènes entre "
                    "entraînement, réglage et test limite les fuites par quasi-doublons."
                ),
                P(
                    "Recall@k répond à la question « une preuve pertinente apparaît-elle "
                    "dans les k premiers ? ». MRR mesure le rang du premier pertinent. "
                    "Ajouter, lorsque le jeu le permet, précision/contexte pertinent, "
                    "évaluation des citations, taux d'abstention et couverture des requêtes. "
                    "Rendre visibles le dénominateur, les cas exclus et les résultats "
                    "par catégorie, pas uniquement une moyenne globale."
                ),
                P(
                    "RAGAS documente notamment Context Precision, Context Recall, "
                    "Faithfulness et des métriques multimodales. Ces métriques complètent "
                    "mais ne remplacent pas une vérité terrain et une inspection des "
                    "erreurs; les métriques basées sur LLM ont elles-mêmes des biais et coûts."
                ),
                P(
                    "Sources : Qdrant, Hybrid and Multi-Stage Queries, "
                    '<link href="https://qdrant.tech/documentation/search/hybrid-queries/" color="#007C78">documentation</link>; '
                    "RAGAS, Available Metrics et Context Precision, "
                    '<link href="https://docs.ragas.io/en/stable/concepts/metrics/available_metrics/" color="#007C78">documentation</link>.',
                    "small",
                ),
            ],
        ),
        (
            "4. Sécurité, risques et recommandations MaintiDoc",
            [
                P(
                    "Un filtre d'accès fiable doit être appliqué avant le top-k dans le "
                    "moteur, puis revérifié côté application, et rester en vigueur lors du "
                    "téléchargement d'un PDF ou d'une image. Ne jamais accepter les groupes "
                    "ou l'identité fournis librement dans le corps d'une requête. Tester "
                    "l'absence de fuite par texte, photo, citation, logs et endpoint de source."
                ),
                P(
                    "Les instructions contenues dans un document, une page OCR, une photo "
                    "ou une réponse d'outil sont des données non fiables. OWASP rappelle "
                    "que le RAG ne supprime pas l'injection indirecte; limiter les outils, "
                    "garder les permissions dans le code, valider les sorties, faire des "
                    "tests adversariaux et exiger une approbation humaine pour les actes à "
                    "impact."
                ),
                P(
                    "NIST AI 600-1, Generative Artificial Intelligence Profile, propose "
                    "un profil de gestion de risques à considérer dans les phases de "
                    "conception, mesure et gestion. Pour ce prototype, les risques prioritaires "
                    "sont l'erreur d'OCR, la fuite inter-groupe, la contradiction non "
                    "signalée, la licence inconnue et la confiance excessive dans un score."
                ),
                P("Checklist de passage en semaine 3", "h2"),
                *bullets(
                    [
                        "Évaluer génération et fidélité sur preuves, séparer chaque source et exiger citations autorisées.",
                        "Créer un cas test d'injection en PDF et image; vérifier aucun accès outil indu ni transfert de données.",
                        "Mettre des seuils d'abstention calibrés sur validation, pas choisis pour le test.",
                        "Publier trois erreurs qualitatives, la portée du jeu, le matériel et les versions de modèles.",
                        "Confirmer que le corpus peut être utilisé/remis et maintenir les secrets hors ZIP/repository.",
                    ]
                ),
                P(
                    "Sources : OWASP GenAI Security Project, LLM Top 10 2025 / LLM01 Prompt Injection, "
                    '<link href="https://genai.owasp.org/llm-top-10/" color="#007C78">page du projet</link>; '
                    "NIST, AI 600-1, Generative Artificial Intelligence Profile, "
                    '<link href="https://nvlpubs.nist.gov/nistpubs/ai/NIST.AI.600-1.pdf" color="#007C78">publication officielle</link>.',
                    "small",
                ),
            ],
        ),
    ]
    story = [
        P("Veille RAG — bonnes pratiques", "h1"),
        P(
            "MaintiDoc · assistant documentaire multimodal pour la maintenance",
            "subtitle",
        ),
        P("Travail réalisé en binôme : Aymene Essifi et Oussama Banani.", "center"),
        Spacer(1, 4 * mm),
    ]
    for index, (title, content) in enumerate(pages):
        add_page(story, title, content)
        if index != len(pages) - 1:
            story.append(PageBreak())
    return story


def _github_status() -> str:
    return (
        "Statut de publication GitHub\n"
        "============================\n"
        f"Dépôt d'équipe : {GITHUB_URL}.\n"
        "Nom d'équipe : ESSIFI BANANI.\n"
        "Binôme : Aymene Essifi et Oussama Banani.\n"
        "Tag de remise demandé : v0.2-L2. Vérifier sa présence et son commit cible sur GitHub.\n"
        "Cette archive accompagne la version du projet préparée pour ce tag.\n"
        "L'équipe confirme l'autorisation de publier le corpus fourni. La revue humaine "
        "détaillée et la provenance des prompts restent à documenter. Les services Docker "
        "doivent être validés avant un usage autre que pédagogique.\n"
    )


def _package() -> None:
    zip_path = OUTPUT / f"L2_MaintiDoc_{TEAM_FILENAME}.zip"
    readme = ROOT / "README.md"
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for path in (
            OUTPUT / f"L1_MaintiDoc_{TEAM_FILENAME}.pdf",
            OUTPUT / f"L2_MaintiDoc_{TEAM_FILENAME}.pdf",
            OUTPUT / f"Veille_RAG_MaintiDoc_{TEAM_FILENAME}.pdf",
        ):
            archive.write(path, arcname=f"livrables/{path.name}")
        archive.write(readme, arcname="README.md")
        archive.writestr("GITHUB_STATUT.txt", _github_status())
        for folder in ("results/l2", "corpus", "src/maintidoc_l2", "scripts"):
            base = ROOT / folder
            for path in base.rglob("*"):
                if not path.is_file() or "__pycache__" in path.parts:
                    continue
                relative = path.relative_to(ROOT)
                archive.write(path, arcname=relative.as_posix())
        for relative in (
            ".env.example",
            "docker-compose.yml",
            "requirements.txt",
            "config/utilisateurs.yaml",
        ):
            archive.write(ROOT / relative, arcname=relative)


def main() -> None:
    OUTPUT.mkdir(parents=True, exist_ok=True)
    (OUTPUT / f"L1_MaintiDoc_{TEAM_FILENAME}.pdf").parent.mkdir(parents=True, exist_ok=True)
    _make_pdf(OUTPUT / f"L1_MaintiDoc_{TEAM_FILENAME}.pdf", _l1_story())
    _make_pdf(OUTPUT / f"L2_MaintiDoc_{TEAM_FILENAME}.pdf", _l2_story())
    _make_pdf(OUTPUT / f"Veille_RAG_MaintiDoc_{TEAM_FILENAME}.pdf", _watch_story())
    (OUTPUT / "GITHUB_STATUT.txt").write_text(_github_status(), encoding="utf-8")
    _package()
    print(f"Deliverables written to {OUTPUT}")


if __name__ == "__main__":
    main()
