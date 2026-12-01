#!/usr/bin/env python3
"""Generate traceable, fictional French PDF references from the universe."""

from __future__ import annotations

import argparse
import hashlib
import json
import random
from pathlib import Path
from typing import Any

import reportlab
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.utils import simpleSplit
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.pdfmetrics import registerFontFamily, stringWidth
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen.canvas import Canvas


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_UNIVERSE = ROOT / "data" / "universe.json"
DEFAULT_OUTPUT_DIR = ROOT / "data" / "generated"
PAGE_WIDTH, PAGE_HEIGHT = A4
MARGIN = 48
BODY_WIDTH = PAGE_WIDTH - MARGIN * 2
REPORTLAB_FONTS = Path(reportlab.__file__).resolve().parent / "fonts"
FONT = "MaintiDocVera"
FONT_BOLD = "MaintiDocVera-Bold"
FONT_ITALIC = "MaintiDocVera-Italic"
pdfmetrics.registerFont(TTFont(FONT, str(REPORTLAB_FONTS / "Vera.ttf")))
pdfmetrics.registerFont(TTFont(FONT_BOLD, str(REPORTLAB_FONTS / "VeraBd.ttf")))
pdfmetrics.registerFont(TTFont(FONT_ITALIC, str(REPORTLAB_FONTS / "VeraIt.ttf")))
pdfmetrics.registerFont(
    TTFont("MaintiDocVera-BoldItalic", str(REPORTLAB_FONTS / "VeraBI.ttf"))
)
registerFontFamily(
    FONT,
    normal=FONT,
    bold=FONT_BOLD,
    italic=FONT_ITALIC,
    boldItalic="MaintiDocVera-BoldItalic",
)
INK = colors.HexColor("#18324A")
BLUE = colors.HexColor("#1F5A7A")
PALE_BLUE = colors.HexColor("#EAF2F7")
PALE_AMBER = colors.HexColor("#FFF4D6")
PALE_RED = colors.HexColor("#FCE8E6")
MUTED = colors.HexColor("#566777")
LINE = colors.HexColor("#B7C7D3")
INDICATOR_COLORS = {
    "ambre": colors.HexColor("#E3A008"),
    "rouge": colors.HexColor("#C62828"),
    "vert": colors.HexColor("#27834A"),
    "aucune": colors.HexColor("#AEB8C2"),
}


def load_universe(path: Path) -> dict[str, Any]:
    with path.open(encoding="utf-8") as source:
        universe = json.load(source)
    validate_universe(universe)
    return universe


def _index(universe: dict[str, Any], collection: str) -> dict[str, dict[str, Any]]:
    entries = universe[collection]
    return {entry["id"]: entry for entry in entries}


def validate_universe(universe: dict[str, Any]) -> None:
    if universe.get("synthetic_only") is not True:
        raise ValueError("The universe must explicitly declare synthetic_only: true.")
    if not isinstance(universe.get("seed"), int) or isinstance(universe["seed"], bool):
        raise ValueError("The universe must contain an integer seed.")
    if not isinstance(universe.get("version"), str) or not universe["version"]:
        raise ValueError("The universe must contain a non-empty version.")

    collections = ("families", "models", "alarms", "indicators", "parts", "procedures")
    catalog: dict[str, dict[str, dict[str, Any]]] = {}
    for collection in collections:
        if not isinstance(universe.get(collection), list):
            raise ValueError(f"Universe collection {collection!r} must be a list.")
        identifiers = [entry.get("id") for entry in universe[collection]]
        if any(not identifier for identifier in identifiers):
            raise ValueError(f"Universe collection {collection!r} has an entry without an ID.")
        if len(identifiers) != len(set(identifiers)):
            raise ValueError(f"Universe collection {collection!r} has duplicate IDs.")
        catalog[collection] = _index(universe, collection)

    if len(catalog["families"]) != 2:
        raise ValueError("Exactly two equipment families are required to generate the PDFs.")
    if not isinstance(universe.get("scenarios"), dict):
        raise ValueError("The universe must define explicit trap scenarios.")
    if not isinstance(universe.get("document_generation"), dict):
        raise ValueError("The universe must define its document generation plan.")
    if not isinstance(universe.get("ocr_scan"), dict):
        raise ValueError("The universe must define its OCR scan profile.")

    for model in catalog["models"].values():
        family = catalog["families"].get(model.get("family_id"))
        if family is None or model["id"] not in family.get("model_ids", []):
            raise ValueError(f"Model {model['id']} and its family mapping disagree.")

    for family in catalog["families"].values():
        for collection, reference_field in (
            ("models", "model_ids"),
            ("alarms", "alarm_ids"),
            ("indicators", "indicator_ids"),
            ("parts", "part_ids"),
            ("procedures", "procedure_ids"),
        ):
            for reference in family.get(reference_field, []):
                if reference not in catalog[collection]:
                    raise ValueError(
                        f"Family {family['id']} refers to unknown {collection} ID {reference}."
                    )
        for alarm_id in family["alarm_ids"]:
            if catalog["alarms"][alarm_id].get("family_id") != family["id"]:
                raise ValueError(f"Alarm {alarm_id} and its family mapping disagree.")
        for part_id in family["part_ids"]:
            if catalog["parts"][part_id].get("family_id") != family["id"]:
                raise ValueError(f"Part {part_id} and its family mapping disagree.")
        for indicator_id in family["indicator_ids"]:
            indicator = catalog["indicators"][indicator_id]
            if indicator.get("family_id") != family["id"] and family["id"] not in indicator.get(
                "family_ids", []
            ):
                raise ValueError(
                    f"Indicator {indicator_id} and its family mapping disagree."
                )
        for procedure_id in family["procedure_ids"]:
            if family["id"] not in catalog["procedures"][procedure_id].get(
                "family_ids", []
            ):
                raise ValueError(
                    f"Procedure {procedure_id} and its family mapping disagree."
                )

    for model in catalog["models"].values():
        for field, collection in (("alarm_ids", "alarms"), ("part_ids", "parts")):
            for reference in model.get(field, []):
                entry = catalog[collection].get(reference)
                if entry is None or model["id"] not in entry.get("model_ids", []):
                    raise ValueError(
                        f"Model {model['id']} and {collection} reference {reference} disagree."
                    )
                if entry.get("family_id") != model["family_id"]:
                    raise ValueError(
                        f"Model {model['id']} and {collection} reference {reference} "
                        "belong to different families."
                    )

    for alarm in catalog["alarms"].values():
        indicator = catalog["indicators"].get(alarm.get("indicator_id"))
        if indicator is None or alarm["id"] not in indicator.get("alarm_ids", []):
            raise ValueError(f"Alarm {alarm['id']} has no reciprocal indicator mapping.")
        for model_id in alarm.get("model_ids", []):
            model = catalog["models"].get(model_id)
            if (
                model is None
                or model.get("family_id") != alarm.get("family_id")
                or alarm["id"] not in model.get("alarm_ids", [])
            ):
                raise ValueError(f"Alarm {alarm['id']} and model {model_id} disagree.")

    expected_serials = random.Random(universe["seed"])
    synthetic_serials = set()
    for model in universe["models"]:
        expected = f"SYN-{expected_serials.randrange(100000, 1000000)}"
        if model.get("synthetic_serial") != expected:
            raise ValueError(
                f"Model {model['id']} must use its synthetic serial derived from the universe seed."
            )
        if expected in synthetic_serials:
            raise ValueError("Synthetic model serials must be unique.")
        synthetic_serials.add(expected)

    if not universe.get("safety_warnings"):
        raise ValueError("The universe must define at least one safety warning.")
    if not universe.get("procedures"):
        raise ValueError("The universe must define procedures.")
    for indicator in catalog["indicators"].values():
        for alarm_id in indicator.get("alarm_ids", []):
            alarm = catalog["alarms"].get(alarm_id)
            if alarm is None or alarm.get("indicator_id") != indicator["id"]:
                raise ValueError(
                    f"Indicator {indicator['id']} has an inconsistent alarm reference."
                )

    scenarios = universe["scenarios"]
    for scenario in scenarios.get("visual_similarities", []):
        if len(scenario.get("indicator_ids", [])) < 2:
            raise ValueError(f"Visual scenario {scenario.get('id')} needs two indicators.")
        if len(scenario.get("alarm_ids", [])) != len(scenario["indicator_ids"]):
            raise ValueError(
                f"Visual scenario {scenario.get('id')} needs one alarm per indicator."
            )
        for indicator_id, alarm_id in zip(
            scenario["indicator_ids"], scenario["alarm_ids"]
        ):
            indicator = catalog["indicators"].get(indicator_id)
            alarm = catalog["alarms"].get(alarm_id)
            if (
                indicator is None
                or alarm is None
                or alarm.get("indicator_id") != indicator_id
                or alarm_id not in indicator.get("alarm_ids", [])
            ):
                raise ValueError(
                    f"Visual scenario {scenario['id']} has an inconsistent indicator/alarm pair."
                )
        visual_families = {
            catalog["alarms"][alarm_id]["family_id"]
            for alarm_id in scenario["alarm_ids"]
        }
        if len(visual_families) < 2:
            raise ValueError(
                f"Visual scenario {scenario['id']} must compare different equipment families."
            )
        visual_signature = {
            (
                catalog["indicators"][indicator_id]["color"],
                catalog["indicators"][indicator_id]["behavior"],
            )
            for indicator_id in scenario["indicator_ids"]
        }
        if len(visual_signature) != 1:
            raise ValueError(
                f"Visual scenario {scenario['id']} does not share the same visible cue."
            )

    for scenario in scenarios.get("contradictions", []):
        alarm = catalog["alarms"].get(scenario.get("subject_alarm_id"))
        if alarm is None:
            raise ValueError(f"Conflict scenario {scenario.get('id')} refers to an unknown alarm.")
        if scenario.get("canonical_description") != alarm.get("description"):
            raise ValueError(
                f"Conflict scenario {scenario['id']} canonical claim differs from the universe."
            )
        if scenario.get("canonical_version") != universe["version"]:
            raise ValueError(
                f"Conflict scenario {scenario['id']} must use the current universe version."
            )
        if scenario.get("conflicting_description") == scenario.get("canonical_description"):
            raise ValueError(f"Conflict scenario {scenario['id']} has identical claims.")

    historical = scenarios.get("historical_manual", {})
    historical_alarm = catalog["alarms"].get(historical.get("subject_alarm_id"))
    if (
        historical_alarm is None
        or historical.get("family_id") not in catalog["families"]
        or historical["family_id"] != historical_alarm.get("family_id")
        or historical.get("version") == universe["version"]
        or historical.get("historical_description") == historical_alarm.get("description")
    ):
        raise ValueError("The historical manual must differ from the current alarm reference.")

    absent = scenarios.get("absent_information", {})
    if (
        absent.get("value") is not None
        or absent.get("subject_alarm_id") not in catalog["alarms"]
        or not absent.get("requested_information")
    ):
        raise ValueError("The absent-information scenario must explicitly omit its value.")
    if absent.get("family_id") not in catalog["families"]:
        raise ValueError("The absent-information scenario refers to an unknown family.")

    scan = universe["ocr_scan"]
    if not isinstance(scan.get("dpi"), int) or scan["dpi"] < 1:
        raise ValueError("The OCR scan profile must define a positive integer DPI.")
    if not isinstance(scan.get("max_rotation_degrees"), (int, float)):
        raise ValueError("The OCR scan profile must define a numeric rotation limit.")
    if not isinstance(scan.get("blur_radius_pixels"), (int, float)):
        raise ValueError("The OCR scan profile must define a numeric blur radius.")
    if not 0 <= scan.get("noise_blend", -1) <= 1:
        raise ValueError("The OCR scan profile noise blend must be between zero and one.")


def draw_lines(
    canvas: Canvas,
    text: str,
    x: float,
    top: float,
    width: float,
    *,
    font: str = FONT,
    size: float = 9,
    leading: float | None = None,
    color: colors.Color = INK,
) -> float:
    line_height = leading or size * 1.35
    canvas.setFillColor(color)
    canvas.setFont(font, size)
    lines = simpleSplit(str(text), font, size, width)
    for line in lines:
        canvas.drawString(x, PAGE_HEIGHT - top - size, line)
        top += line_height
    return top


def draw_citation(
    canvas: Canvas,
    citations: list[dict[str, Any]],
    document_id: str,
    version: str,
    page: int,
    element_id: str,
    x: float = MARGIN,
    top: float = PAGE_HEIGHT - 30,
    *,
    size: float = 6.5,
) -> None:
    metadata = {
        "document_id": document_id,
        "version": version,
        "page": page,
        "element_id": element_id,
    }
    citation = (
        f"document_id={document_id} | version={version} | "
        f"page={page} | element_id={element_id}"
    )
    if stringWidth(citation, FONT, size) > BODY_WIDTH:
        raise ValueError(f"Citation does not fit on the page: {citation}")
    canvas.setFont(FONT, size)
    canvas.setFillColor(MUTED)
    canvas.drawString(x, PAGE_HEIGHT - top - size, citation)
    citations.append(metadata)


def start_page(canvas: Canvas, document_id: str, version: str, page: int) -> None:
    canvas.setFillColor(BLUE)
    canvas.rect(0, PAGE_HEIGHT - 9, PAGE_WIDTH, 9, stroke=0, fill=1)
    canvas.setFont(FONT_BOLD, 7.5)
    canvas.setFillColor(INK)
    canvas.drawString(MARGIN, PAGE_HEIGHT - 29, f"MAINTiDOC  |  {document_id}")
    canvas.setFont(FONT, 7.5)
    canvas.setFillColor(MUTED)
    footer = f"document_id={document_id} | version={version} | page={page}"
    canvas.drawString(MARGIN, 20, footer)


def finish_page(canvas: Canvas) -> None:
    canvas.showPage()


def draw_page_title(canvas: Canvas, title: str, subtitle: str | None = None) -> None:
    draw_lines(canvas, title, MARGIN, 49, BODY_WIDTH, font=FONT_BOLD, size=20, leading=24)
    if subtitle:
        draw_lines(
            canvas,
            subtitle,
            MARGIN,
            78,
            BODY_WIDTH,
            font=FONT,
            size=9,
            color=MUTED,
        )


def draw_notice(
    canvas: Canvas,
    citations: list[dict[str, Any]],
    document_id: str,
    version: str,
    page: int,
    warning: dict[str, str],
    top: float,
    height: float,
    *,
    text_prefix: str = "",
    citation_element_id: str | None = None,
) -> None:
    canvas.setFillColor(PALE_RED)
    canvas.setStrokeColor(colors.HexColor("#E8A6A1"))
    canvas.roundRect(MARGIN, PAGE_HEIGHT - top - height, BODY_WIDTH, height, 7, fill=1, stroke=1)
    draw_lines(
        canvas,
        " — ".join(part for part in (text_prefix, warning["text"]) if part),
        MARGIN + 12,
        top + 11,
        BODY_WIDTH - 24,
        font=FONT_BOLD,
        size=8.5,
        leading=11,
        color=colors.HexColor("#762B27"),
    )
    draw_citation(
        canvas,
        citations,
        document_id,
        version,
        page,
        citation_element_id or f"warning:{warning['id']}",
        x=MARGIN + 12,
        top=top + height - 19,
        size=6,
    )


def draw_nameplate(
    canvas: Canvas,
    citations: list[dict[str, Any]],
    document_id: str,
    version: str,
    page: int,
    family: dict[str, Any],
    model: dict[str, Any],
    top: float,
    height: float,
) -> None:
    canvas.setFillColor(PALE_BLUE)
    canvas.setStrokeColor(BLUE)
    canvas.roundRect(MARGIN, PAGE_HEIGHT - top - height, BODY_WIDTH, height, 8, fill=1, stroke=1)
    draw_lines(
        canvas,
        "PLAQUE SIGNALÉTIQUE — EXEMPLE FICTIF",
        MARGIN + 14,
        top + 12,
        BODY_WIDTH - 28,
        font=FONT_BOLD,
        size=10,
        color=BLUE,
    )
    fields = (
        ("Famille", f"{family['id']} — {family['name']}"),
        ("Modèle", f"{model['id']} — {model['designation']}"),
        ("N° de série fictif", model["synthetic_serial"]),
        ("Origine", "Exemple pédagogique généré depuis l'univers synthétique."),
    )
    field_top = top + 37
    for label, value in fields:
        draw_lines(
            canvas,
            f"{label} : {value}",
            MARGIN + 14,
            field_top,
            BODY_WIDTH - 28,
            size=8.5,
            leading=11,
        )
        field_top += 20
    draw_citation(
        canvas,
        citations,
        document_id,
        version,
        page,
        f"plate:{model['id']}",
        x=MARGIN + 14,
        top=top + height - 18,
    )


def _indicator_label(
    indicator: dict[str, Any], alarms: dict[str, dict[str, Any]]
) -> str:
    alarm_names = [alarms[alarm_id]["description"] for alarm_id in indicator.get("alarm_ids", [])]
    if alarm_names:
        return f"{indicator['color'].capitalize()} {indicator['behavior']} — {', '.join(alarm_names)}"
    return f"{indicator['color'].capitalize()} {indicator['behavior']} — {indicator['meaning']}"


def draw_alarm_row(
    canvas: Canvas,
    citations: list[dict[str, Any]],
    document_id: str,
    version: str,
    page: int,
    alarm: dict[str, Any],
    indicator: dict[str, Any],
    alarms: dict[str, dict[str, Any]],
    top: float,
    height: float,
    index: int,
) -> None:
    canvas.setFillColor(colors.white if index % 2 == 0 else PALE_BLUE)
    canvas.setStrokeColor(LINE)
    canvas.roundRect(
        MARGIN,
        PAGE_HEIGHT - top - height,
        BODY_WIDTH,
        height,
        5,
        fill=1,
        stroke=1,
    )
    draw_lines(
        canvas,
        alarm["id"],
        MARGIN + 12,
        top + 10,
        BODY_WIDTH - 24,
        font=FONT_BOLD,
        size=10,
        color=BLUE,
    )
    draw_lines(
        canvas,
        f"Signification fictive : {alarm['description']}",
        MARGIN + 12,
        top + 30,
        BODY_WIDTH - 24,
        size=8.5,
    )
    draw_lines(
        canvas,
        f"Voyant associé : {_indicator_label(indicator, alarms)}",
        MARGIN + 12,
        top + 49,
        BODY_WIDTH - 24,
        size=8.5,
    )
    draw_lines(
        canvas,
        f"Modèles concernés : {', '.join(alarm['model_ids'])}",
        MARGIN + 12,
        top + 68,
        BODY_WIDTH - 24,
        size=8,
        color=MUTED,
    )
    draw_citation(
        canvas,
        citations,
        document_id,
        version,
        page,
        f"alarm:{alarm['id']}",
        x=MARGIN + 12,
        top=top + height - 17,
        size=6,
    )


def draw_procedure(
    canvas: Canvas,
    citations: list[dict[str, Any]],
    document_id: str,
    version: str,
    page: int,
    procedure: dict[str, Any],
    family_name: str,
    top: float,
) -> float:
    top = draw_lines(
        canvas,
        f"{procedure['title']} — {family_name}",
        MARGIN,
        top,
        BODY_WIDTH,
        font=FONT_BOLD,
        size=9.5,
        leading=12,
        color=BLUE,
    )
    for number, step in enumerate(procedure["steps"], start=1):
        top = draw_lines(
            canvas,
            f"{number}. {step}",
            MARGIN + 12,
            top + 2,
            BODY_WIDTH - 12,
            size=8,
            leading=10,
        )
    top += 2
    draw_citation(
        canvas,
        citations,
        document_id,
        version,
        page,
        f"procedure:{procedure['id']}",
        top=top,
        size=6,
    )
    return top + 16


def draw_panel_figure(
    canvas: Canvas,
    citations: list[dict[str, Any]],
    document_id: str,
    version: str,
    page: int,
    family: dict[str, Any],
    indicators: dict[str, dict[str, Any]],
    alarms: dict[str, dict[str, Any]],
    top: float,
) -> float:
    height = 232
    canvas.setFillColor(colors.HexColor("#EFF3F6"))
    canvas.setStrokeColor(INK)
    canvas.roundRect(
        MARGIN,
        PAGE_HEIGHT - top - height,
        BODY_WIDTH,
        height,
        12,
        fill=1,
        stroke=1,
    )
    draw_lines(
        canvas,
        "PANNEAU DE COMMANDE FICTIF — MAQUETTE NON FONCTIONNELLE",
        MARGIN + 14,
        top + 12,
        BODY_WIDTH - 28,
        font=FONT_BOLD,
        size=8,
        color=INK,
    )

    family_indicator_ids = [
        indicator_id
        for indicator_id in family["indicator_ids"]
        if indicator_id in indicators
    ]
    for row, indicator_id in enumerate(family_indicator_ids):
        indicator = indicators[indicator_id]
        row_top = top + 36 + row * 28
        color = INDICATOR_COLORS[indicator["color"]]
        cy = PAGE_HEIGHT - row_top - 7
        canvas.setFillColor(color)
        canvas.setStrokeColor(INK)
        canvas.circle(MARGIN + 25, cy, 6, fill=1, stroke=1)
        draw_lines(
            canvas,
            f"{indicator_id} — {_indicator_label(indicator, alarms)}",
            MARGIN + 41,
            row_top,
            BODY_WIDTH - 56,
            size=7.3,
            leading=9,
        )
        draw_citation(
            canvas,
            citations,
            document_id,
            version,
            page,
            f"indicator:{indicator_id}",
            x=MARGIN + 41,
            top=row_top + 11,
            size=5.5,
        )

    draw_lines(
        canvas,
        "Les couleurs et libellés sont fictifs ; cette figure ne commande aucun équipement.",
        MARGIN + 14,
        top + height - 17,
        BODY_WIDTH - 28,
        font=FONT_ITALIC,
        size=6.5,
        color=MUTED,
    )
    draw_citation(
        canvas,
        citations,
        document_id,
        version,
        page,
        f"figure:{family['id']}:01:panel",
        top=top + height + 5,
    )
    return top + height + 27


def draw_system_diagram(
    canvas: Canvas,
    citations: list[dict[str, Any]],
    document_id: str,
    version: str,
    page: int,
    family_name: str,
    top: float,
) -> None:
    height = 166
    canvas.setFillColor(colors.white)
    canvas.setStrokeColor(LINE)
    canvas.roundRect(
        MARGIN,
        PAGE_HEIGHT - top - height,
        BODY_WIDTH,
        height,
        8,
        fill=1,
        stroke=1,
    )
    labels = (
        "Question et image\nfictives",
        f"Corpus {family_name}\nsynthétique",
        "Réponse avec\nréférence de source",
    )
    box_width = 128
    gap = (BODY_WIDTH - box_width * len(labels)) / (len(labels) + 1)
    box_top = top + 48
    box_height = 54
    for index, label in enumerate(labels):
        x = MARGIN + gap * (index + 1) + box_width * index
        canvas.setFillColor(PALE_BLUE if index != 2 else PALE_AMBER)
        canvas.setStrokeColor(BLUE)
        canvas.roundRect(
            x,
            PAGE_HEIGHT - box_top - box_height,
            box_width,
            box_height,
            7,
            fill=1,
            stroke=1,
        )
        for line_index, line in enumerate(label.split("\n")):
            text_width = stringWidth(line, FONT_BOLD, 8)
            canvas.setFillColor(INK)
            canvas.setFont(FONT_BOLD, 8)
            canvas.drawString(
                x + (box_width - text_width) / 2,
                PAGE_HEIGHT - box_top - 21 - line_index * 13,
                line,
            )
        if index < len(labels) - 1:
            x_start = x + box_width + 3
            x_end = x + box_width + gap - 3
            y = PAGE_HEIGHT - box_top - box_height / 2
            canvas.setStrokeColor(BLUE)
            canvas.setFillColor(BLUE)
            canvas.line(x_start, y, x_end, y)
            canvas.line(x_end - 5, y + 4, x_end, y)
            canvas.line(x_end - 5, y - 4, x_end, y)
    draw_lines(
        canvas,
        "Figure illustrative : le flux ne commande pas d'équipement et n'établit aucun diagnostic.",
        MARGIN + 12,
        top + height - 20,
        BODY_WIDTH - 24,
        font=FONT_ITALIC,
        size=7,
        color=MUTED,
    )
    draw_citation(
        canvas,
        citations,
        document_id,
        version,
        page,
        f"figure:{document_id}:02:schema",
        top=top + height + 5,
    )


def _draw_family_document(
    output_path: Path,
    universe: dict[str, Any],
    specification: dict[str, Any],
    family: dict[str, Any],
    catalog: dict[str, dict[str, dict[str, Any]]],
) -> list[dict[str, Any]]:
    document_id = specification["document_id"]
    version = specification.get("version", universe["version"])
    citations: list[dict[str, Any]] = []
    canvas = Canvas(str(output_path), pagesize=A4, invariant=1)
    canvas.setTitle(f"{family['name']} — univers fictif MaintiDoc")
    canvas.setAuthor("MaintiDoc — jeu de données synthétique")
    canvas.setSubject(universe["usage_notice"])
    canvas.setCreator("scripts/generate_documents.py")

    # Page 1: the two model plates for this equipment family.
    page = 1
    start_page(canvas, document_id, version, page)
    draw_page_title(
        canvas,
        family["name"],
        f"Référence documentaire fictive — famille {family['id']}",
    )
    notice = universe["safety_warnings"][0]
    draw_notice(
        canvas,
        citations,
        document_id,
        version,
        page,
        notice,
        top=106,
        height=76,
        text_prefix=f"Famille {family['name']}",
    )
    for index, model_id in enumerate(family["model_ids"]):
        draw_nameplate(
            canvas,
            citations,
            document_id,
            version,
            page,
            family,
            catalog["models"][model_id],
            top=220 + index * 202,
            height=170,
        )
    finish_page(canvas)

    # Page 2: one traceable row per alarm from the universe.
    page = 2
    start_page(canvas, document_id, version, page)
    draw_page_title(canvas, "Table des codes d'alarme", "Correspondances fictives déclarées dans l'univers.")
    draw_citation(canvas, citations, document_id, version, page, f"alarm-table:{family['id']}", top=103)
    for index, alarm_id in enumerate(family["alarm_ids"]):
        alarm = catalog["alarms"][alarm_id]
        draw_alarm_row(
            canvas,
            citations,
            document_id,
            version,
            page,
            alarm,
            catalog["indicators"][alarm["indicator_id"]],
            catalog["alarms"],
            top=127 + index * 143,
            height=126,
            index=index,
        )
    finish_page(canvas)

    # Page 3: numbered procedures and source-controlled safety warnings.
    page = 3
    start_page(canvas, document_id, version, page)
    draw_page_title(
        canvas,
        f"Procédures documentaires — famille {family['id']}",
        f"{family['name']} ; étapes de consultation du corpus fictif, sans manipulation d'équipement.",
    )
    procedure_top = 111
    for procedure_id in family["procedure_ids"]:
        procedure_top = draw_procedure(
            canvas,
            citations,
            document_id,
            version,
            page,
            catalog["procedures"][procedure_id],
            family["name"],
            procedure_top,
        )
        if procedure_top > 520:
            raise ValueError(
                f"Procedures for family {family['id']} do not fit on the planned page."
            )
    for warning in universe["safety_warnings"]:
        draw_notice(
            canvas,
            citations,
            document_id,
            version,
            page,
            warning,
            top=procedure_top,
            height=52,
            text_prefix=f"Famille {family['name']}",
            citation_element_id=f"warning:{warning['id']}:page-{page}",
        )
        procedure_top += 61
    if procedure_top > 780:
        raise ValueError(f"Safety warnings for family {family['id']} overflow page {page}.")
    finish_page(canvas)

    # Page 4: vector illustrations whose labels are derived from universe entries.
    page = 4
    start_page(canvas, document_id, version, page)
    draw_page_title(
        canvas,
        "Figures du système fictif",
        f"Équipements de la famille {family['name']}.",
    )
    next_top = draw_panel_figure(
        canvas,
        citations,
        document_id,
        version,
        page,
        family,
        catalog["indicators"],
        catalog["alarms"],
        top=103,
    )
    draw_lines(
        canvas,
        "Figure 1 — Panneau de commande fictif et voyants du référentiel.",
        MARGIN,
        next_top,
        BODY_WIDTH,
        font=FONT_BOLD,
        size=8,
        color=INK,
    )
    draw_system_diagram(
        canvas,
        citations,
        document_id,
        version,
        page,
        family["name"],
        top=next_top + 30,
    )
    finish_page(canvas)
    canvas.save()
    return citations


def _draw_reference_document(
    output_path: Path,
    universe: dict[str, Any],
    specification: dict[str, Any],
    catalog: dict[str, dict[str, dict[str, Any]]],
) -> list[dict[str, Any]]:
    document_id = specification["document_id"]
    version = specification.get("version", universe["version"])
    citations: list[dict[str, Any]] = []
    canvas = Canvas(str(output_path), pagesize=A4, invariant=1)
    canvas.setTitle("Répertoire des pièces — univers fictif MaintiDoc")
    canvas.setAuthor("MaintiDoc — jeu de données synthétique")
    canvas.setSubject(universe["usage_notice"])
    canvas.setCreator("scripts/generate_documents.py")

    page = 1
    start_page(canvas, document_id, version, page)
    draw_page_title(
        canvas,
        "Répertoire des équipements fictifs",
        "Index des modèles issus de l'univers de référence ; aucun fabricant réel.",
    )
    draw_citation(canvas, citations, document_id, version, page, "model-index:introduction", top=105)
    for index, model in enumerate(universe["models"]):
        family = catalog["families"][model["family_id"]]
        top = 139 + index * 148
        canvas.setFillColor(PALE_BLUE if index % 2 == 0 else colors.white)
        canvas.setStrokeColor(LINE)
        canvas.roundRect(
            MARGIN,
            PAGE_HEIGHT - top - 128,
            BODY_WIDTH,
            128,
            7,
            fill=1,
            stroke=1,
        )
        draw_lines(
            canvas,
            f"{model['id']} — {family['name']}",
            MARGIN + 12,
            top + 12,
            BODY_WIDTH - 24,
            font=FONT_BOLD,
            size=10,
            color=BLUE,
        )
        draw_lines(
            canvas,
            model["designation"],
            MARGIN + 12,
            top + 37,
            BODY_WIDTH - 24,
            size=8.5,
        )
        draw_lines(
            canvas,
            f"Série d'exemple fictive : {model['synthetic_serial']}",
            MARGIN + 12,
            top + 57,
            BODY_WIDTH - 24,
            size=8,
        )
        draw_citation(
            canvas,
            citations,
            document_id,
            version,
            page,
            f"model:{model['id']}",
            x=MARGIN + 12,
            top=top + 94,
        )
    finish_page(canvas)

    page = 2
    start_page(canvas, document_id, version, page)
    draw_page_title(canvas, "Index des pièces fictives")
    draw_citation(canvas, citations, document_id, version, page, "part-index:introduction", top=91)
    for index, part in enumerate(universe["parts"]):
        top = 118 + index * 58
        canvas.setFillColor(colors.white if index % 2 == 0 else PALE_BLUE)
        canvas.setStrokeColor(LINE)
        canvas.roundRect(
            MARGIN,
            PAGE_HEIGHT - top - 50,
            BODY_WIDTH,
            50,
            4,
            fill=1,
            stroke=1,
        )
        draw_lines(
            canvas,
            f"{part['id']} — {part['name']}",
            MARGIN + 9,
            top + 5,
            BODY_WIDTH - 18,
            font=FONT_BOLD,
            size=8,
        )
        draw_lines(
            canvas,
            f"Modèles fictifs associés : {', '.join(part['model_ids'])}",
            MARGIN + 9,
            top + 19,
            BODY_WIDTH - 18,
            size=7,
        )
        draw_citation(
            canvas,
            citations,
            document_id,
            version,
            page,
            f"part:{part['id']}",
            x=MARGIN + 9,
            top=top + 34,
            size=5.8,
        )
    finish_page(canvas)

    page = 3
    start_page(canvas, document_id, version, page)
    draw_page_title(
        canvas,
        "Repères et limites d'utilisation",
        "États lumineux fictifs, étapes de lecture et avertissements.",
    )
    status_ids = ("STATUS-GREEN-STEADY", "STATUS-OFF")
    for index, indicator_id in enumerate(status_ids):
        indicator = catalog["indicators"][indicator_id]
        top = 115 + index * 62
        canvas.setFillColor(PALE_BLUE)
        canvas.setStrokeColor(LINE)
        canvas.roundRect(
            MARGIN,
            PAGE_HEIGHT - top - 52,
            BODY_WIDTH,
            52,
            5,
            fill=1,
            stroke=1,
        )
        draw_lines(
            canvas,
            f"{indicator_id} — {_indicator_label(indicator, catalog['alarms'])}",
            MARGIN + 10,
            top + 8,
            BODY_WIDTH - 20,
            font=FONT_BOLD,
            size=8,
        )
        draw_citation(
            canvas,
            citations,
            document_id,
            version,
            page,
            f"indicator:{indicator_id}",
            x=MARGIN + 10,
            top=top + 31,
            size=5.8,
        )

    flow_top = 264
    flow_height = 121
    canvas.setFillColor(colors.white)
    canvas.setStrokeColor(LINE)
    canvas.roundRect(
        MARGIN,
        PAGE_HEIGHT - flow_top - flow_height,
        BODY_WIDTH,
        flow_height,
        8,
        fill=1,
        stroke=1,
    )
    labels = (
        "Identifier le modèle",
        "Consulter une source",
        "Clarifier ou s'abstenir",
    )
    box_width = 136
    gap = (BODY_WIDTH - box_width * len(labels)) / (len(labels) + 1)
    box_top = flow_top + 35
    box_height = 42
    for index, label in enumerate(labels):
        x = MARGIN + gap * (index + 1) + box_width * index
        canvas.setFillColor(PALE_AMBER if index == 2 else PALE_BLUE)
        canvas.setStrokeColor(BLUE)
        canvas.roundRect(
            x,
            PAGE_HEIGHT - box_top - box_height,
            box_width,
            box_height,
            6,
            fill=1,
            stroke=1,
        )
        for line_index, line in enumerate(
            simpleSplit(label, FONT_BOLD, 7.5, box_width - 12)
        ):
            text_width = stringWidth(line, FONT_BOLD, 7.5)
            canvas.setFont(FONT_BOLD, 7.5)
            canvas.setFillColor(INK)
            canvas.drawString(
                x + (box_width - text_width) / 2,
                PAGE_HEIGHT - box_top - 17 - line_index * 10,
                line,
            )
        if index < len(labels) - 1:
            x_start = x + box_width + 3
            x_end = x + box_width + gap - 3
            y = PAGE_HEIGHT - box_top - box_height / 2
            canvas.setStrokeColor(BLUE)
            canvas.setFillColor(BLUE)
            canvas.line(x_start, y, x_end, y)
            canvas.line(x_end - 5, y + 4, x_end, y)
            canvas.line(x_end - 5, y - 4, x_end, y)
    draw_lines(
        canvas,
        "Figure 1 — Parcours de consultation documentaire fictif.",
        MARGIN + 10,
        flow_top + 86,
        BODY_WIDTH - 20,
        font=FONT_BOLD,
        size=7,
    )
    draw_citation(
        canvas,
        citations,
        document_id,
        version,
        page,
        "figure:MDOC-REF-001:01:consultation",
        x=MARGIN + 10,
        top=flow_top + 103,
        size=5.8,
    )

    notice_top = 416
    for warning in universe["safety_warnings"]:
        draw_notice(
            canvas,
            citations,
            document_id,
            version,
            page,
            warning,
            top=notice_top,
            height=61,
        )
        notice_top += 73
    finish_page(canvas)
    canvas.save()
    return citations


def build_document_specs(universe: dict[str, Any]) -> list[dict[str, Any]]:
    generation = universe["document_generation"]
    specifications = [
        {
            **core,
            "version": universe["version"],
        }
        for core in generation["core_documents"]
    ]

    for alarm in universe["alarms"]:
        specifications.append(
            {
                "document_id": f"MDOC-ALM-{alarm['id']}",
                "filename": f"alarme-{alarm['id'].lower()}.pdf",
                "template": "alarm-card",
                "entity_id": alarm["id"],
            }
        )

    for family in universe["families"]:
        for procedure_id in family["procedure_ids"]:
            specifications.append(
                {
                    "document_id": f"MDOC-PROC-{family['id']}-{procedure_id}",
                    "filename": f"procedure-{family['id'].lower()}-{procedure_id.lower()}.pdf",
                    "template": "procedure-card",
                    "family_id": family["id"],
                    "entity_id": procedure_id,
                }
            )

    for model in universe["models"]:
        specifications.append(
            {
                "document_id": f"MDOC-PLATE-{model['id']}",
                "filename": f"plaque-{model['id'].lower()}.pdf",
                "template": "nameplate-card",
                "entity_id": model["id"],
            }
        )

    for part in universe["parts"]:
        specifications.append(
            {
                "document_id": f"MDOC-PART-{part['id']}",
                "filename": f"piece-{part['id'].lower()}.pdf",
                "template": "part-card",
                "entity_id": part["id"],
            }
        )

    for scenario in universe["scenarios"]["contradictions"]:
        specifications.append(
            {
                "document_id": scenario["conflicting_document_id"],
                "filename": f"contradiction-{scenario['id'].lower()}.pdf",
                "template": "contradiction-card",
                "scenario_id": scenario["id"],
                "version": scenario["conflicting_version"],
            }
        )

    historical = universe["scenarios"]["historical_manual"]
    specifications.append(
        {
            "document_id": historical["document_id"],
            "filename": "manuel-historique-pmp.pdf",
            "template": "historical-manual",
            "version": historical["version"],
        }
    )

    absent = universe["scenarios"]["absent_information"]
    specifications.append(
        {
            "document_id": absent["document_id"],
            "filename": "information-absente-cmp.pdf",
            "template": "missing-information",
            "scenario_id": absent["id"],
            "version": absent["version"],
        }
    )

    for scenario in universe["scenarios"]["visual_similarities"]:
        specifications.append(
            {
                "document_id": f"MDOC-{scenario['id']}",
                "filename": f"voyants-similaires-{scenario['id'].lower()}.pdf",
                "template": "visual-similarity",
                "scenario_id": scenario["id"],
            }
        )

    specifications.append(
        {
            "document_id": "MDOC-UNIVERSE-INDEX-001",
            "filename": "index-univers-fictif.pdf",
            "template": "universe-index",
            "version": universe["version"],
        }
    )

    filenames = [spec["filename"] for spec in specifications]
    document_ids = [spec["document_id"] for spec in specifications]
    if len(specifications) != generation["expected_pdf_count"]:
        raise ValueError(
            f"Document plan declares {generation['expected_pdf_count']} PDFs, "
            f"but its universe references generate {len(specifications)}."
        )
    if len(filenames) != len(set(filenames)):
        raise ValueError("The generated document plan has duplicate filenames.")
    if len(document_ids) != len(set(document_ids)):
        raise ValueError("The generated document plan has duplicate document IDs.")
    return specifications


def _draw_one_page_element(
    canvas: Canvas,
    citations: list[dict[str, Any]],
    document_id: str,
    version: str,
    page: int,
    text: str,
    element_id: str,
    top: float,
    *,
    font: str = FONT,
    size: float = 9,
    color: colors.Color = INK,
) -> float:
    leading = size * 1.4
    next_top = draw_lines(
        canvas,
        text,
        MARGIN,
        top,
        BODY_WIDTH,
        font=font,
        size=size,
        leading=leading,
        color=color,
    )
    draw_citation(
        canvas,
        citations,
        document_id,
        version,
        page,
        element_id,
        top=next_top + 2,
    )
    return next_top + 22


def _draw_supporting_document(
    output_path: Path,
    universe: dict[str, Any],
    specification: dict[str, Any],
    catalog: dict[str, dict[str, dict[str, Any]]],
) -> list[dict[str, Any]]:
    template = specification["template"]
    document_id = specification["document_id"]
    version = specification.get("version", universe["version"])
    scenarios = universe["scenarios"]
    citations: list[dict[str, Any]] = []
    canvas = Canvas(str(output_path), pagesize=A4, invariant=1)
    canvas.setTitle(f"{specification['filename']} — MaintiDoc fictif")
    canvas.setAuthor("MaintiDoc — jeu de données synthétique")
    canvas.setSubject(universe["usage_notice"])
    canvas.setCreator("scripts/generate_documents.py")
    page = 1
    start_page(canvas, document_id, version, page)

    if template == "alarm-card":
        alarm = catalog["alarms"][specification["entity_id"]]
        family = catalog["families"][alarm["family_id"]]
        indicator = catalog["indicators"][alarm["indicator_id"]]
        draw_page_title(canvas, f"Fiche d'alarme {alarm['id']}", family["name"])
        icon_y = PAGE_HEIGHT - 130
        canvas.setFillColor(INDICATOR_COLORS[indicator["color"]])
        canvas.setStrokeColor(INK)
        canvas.circle(MARGIN + 9, icon_y, 6, fill=1, stroke=1)
        top = 105
        top = _draw_one_page_element(
            canvas,
            citations,
            document_id,
            version,
            page,
            f"Famille : {family['id']} — {family['name']}",
            f"family:{family['id']}",
            top,
            font=FONT_BOLD,
        )
        top = _draw_one_page_element(
            canvas,
            citations,
            document_id,
            version,
            page,
            f"Modèles concernés : {', '.join(alarm['model_ids'])}",
            f"models:{alarm['id']}",
            top,
        )
        top = _draw_one_page_element(
            canvas,
            citations,
            document_id,
            version,
            page,
            f"Signification fictive : {alarm['description']}",
            f"alarm:{alarm['id']}",
            top,
            font=FONT_BOLD,
        )
        top = _draw_one_page_element(
            canvas,
            citations,
            document_id,
            version,
            page,
            f"Voyant associé : {indicator['color']} {indicator['behavior']}",
            f"indicator:{indicator['id']}",
            top,
        )
        _draw_one_page_element(
            canvas,
            citations,
            document_id,
            version,
            page,
            "Cette correspondance appartient à l'univers fictif, pas à un équipement réel.",
            f"scope:{alarm['id']}",
            top,
            font=FONT_ITALIC,
            color=MUTED,
        )

    elif template == "procedure-card":
        procedure = catalog["procedures"][specification["entity_id"]]
        family = catalog["families"][specification["family_id"]]
        draw_page_title(
            canvas,
            f"{procedure['title']} — {family['name']}",
            f"Procédure fictive de la famille {family['id']}.",
        )
        top = _draw_one_page_element(
            canvas,
            citations,
            document_id,
            version,
            page,
            f"Famille {family['id']} ({family['name']}) : {procedure['scope_notice']}",
            f"scope:{procedure['id']}",
            102,
            font=FONT_ITALIC,
            color=MUTED,
        )
        for number, step in enumerate(procedure["steps"], start=1):
            top = _draw_one_page_element(
                canvas,
                citations,
                document_id,
                version,
                page,
                f"{number}. {step}",
                f"procedure:{procedure['id']}:step:{number:02d}",
                top,
            )

    elif template == "nameplate-card":
        model = catalog["models"][specification["entity_id"]]
        family = catalog["families"][model["family_id"]]
        draw_page_title(canvas, "PLAQUE SIGNALÉTIQUE FICTIVE", model["id"])
        top = 110
        for element_id, text in (
            (f"plate:{model['id']}:family", f"Famille : {family['id']} — {family['name']}"),
            (f"plate:{model['id']}:model", f"Modèle fictif : {model['designation']}"),
            (f"plate:{model['id']}:serial", f"N° de série fictif : {model['synthetic_serial']}"),
            ("plate:synthetic-origin", "Aucune marque ni référence de fabricant réel."),
        ):
            top = _draw_one_page_element(
                canvas, citations, document_id, version, page, text, element_id, top
            )

    elif template == "part-card":
        part = catalog["parts"][specification["entity_id"]]
        family = catalog["families"][part["family_id"]]
        draw_page_title(canvas, f"Fiche pièce {part['id']}", family["name"])
        top = 111
        for element_id, text in (
            (f"part:{part['id']}:name", f"Désignation fictive : {part['name']}"),
            (
                f"part:{part['id']}:models",
                f"Modèles fictifs associés : {', '.join(part['model_ids'])}",
            ),
            (
                f"part:{part['id']}:scope",
                "La compatibilité est limitée aux modèles explicitement indiqués dans cet univers.",
            ),
        ):
            top = _draw_one_page_element(
                canvas, citations, document_id, version, page, text, element_id, top
            )

    elif template == "contradiction-card":
        scenario = next(
            item
            for item in scenarios["contradictions"]
            if item["id"] == specification["scenario_id"]
        )
        alarm = catalog["alarms"][scenario["subject_alarm_id"]]
        family = catalog["families"][alarm["family_id"]]
        is_canonical = document_id == scenario["canonical_document_id"]
        claim = (
            scenario["canonical_description"]
            if is_canonical
            else scenario["conflicting_description"]
        )
        element_role = "canonical" if is_canonical else "conflicting"
        draw_page_title(
            canvas,
            f"Fiche {alarm['id']} — {family['name']}",
            "Extrait documentaire fictif.",
        )
        top = 110
        for element_id, text in (
            (f"conflict:{scenario['id']}:subject", f"Code d'alarme : {alarm['id']}"),
            (f"conflict:{scenario['id']}:{element_role}", f"Signification : {claim}"),
        ):
            top = _draw_one_page_element(
                canvas,
                citations,
                document_id,
                version,
                page,
                text,
                element_id,
                top,
            )

    elif template == "historical-manual":
        scenario = scenarios["historical_manual"]
        alarm = catalog["alarms"][scenario["subject_alarm_id"]]
        family = catalog["families"][scenario["family_id"]]
        draw_page_title(
            canvas,
            f"MANUEL ARCHIVÉ — VERSION {version}",
            f"{family['name']} — révision historique fictive",
        )
        top = _draw_one_page_element(
            canvas,
            citations,
            document_id,
            version,
            page,
            "Copie historique conservée pour exercice ; ne pas la confondre avec la révision courante.",
            "archive:status",
            111,
            font=FONT_BOLD,
            color=colors.HexColor("#9B332E"),
        )
        _draw_one_page_element(
            canvas,
            citations,
            document_id,
            version,
            page,
            f"Ancienne signification de {alarm['id']} : {scenario['historical_description']}",
            f"archive:alarm:{alarm['id']}",
            top,
        )

    elif template == "missing-information":
        scenario = scenarios["absent_information"]
        alarm = catalog["alarms"][scenario["subject_alarm_id"]]
        family = catalog["families"][scenario["family_id"]]
        draw_page_title(
            canvas,
            "Information non documentée",
            f"Cas de corpus fictif — {family['name']}",
        )
        top = 111
        for element_id, text in (
            (f"absence:{scenario['id']}:alarm", f"Alarme concernée : {alarm['id']}"),
            (
                f"absence:{scenario['id']}:requested",
                f"Information demandée : {scenario['requested_information']}.",
            ),
            (
                f"absence:{scenario['id']}:value",
                "Information absente du corpus : aucune valeur n'est fournie.",
            ),
            (
                f"absence:{scenario['id']}:expected",
                "Réponse attendue : signaler l'absence de donnée, sans inventer de valeur.",
            ),
        ):
            top = _draw_one_page_element(
                canvas,
                citations,
                document_id,
                version,
                page,
                text,
                element_id,
                top,
                font=FONT_BOLD if element_id.endswith(":value") else FONT,
            )

    elif template == "visual-similarity":
        scenario = next(
            item
            for item in scenarios["visual_similarities"]
            if item["id"] == specification["scenario_id"]
        )
        draw_page_title(
            canvas,
            "Exercice — voyants visuellement similaires",
            scenario["shared_visual_cue"],
        )
        top = _draw_one_page_element(
            canvas,
            citations,
            document_id,
            version,
            page,
            "La couleur et le clignotement seuls ne permettent pas d'identifier l'alarme.",
            f"scenario:{scenario['id']}:shared-cue",
            107,
            font=FONT_BOLD,
        )
        for indicator_id, alarm_id in zip(
            scenario["indicator_ids"], scenario["alarm_ids"]
        ):
            indicator = catalog["indicators"][indicator_id]
            alarm = catalog["alarms"][alarm_id]
            family = catalog["families"][alarm["family_id"]]
            row_top = top
            canvas.setFillColor(INDICATOR_COLORS[indicator["color"]])
            canvas.setStrokeColor(INK)
            canvas.circle(MARGIN + 8, PAGE_HEIGHT - row_top - 9, 6, fill=1, stroke=1)
            row_top = _draw_one_page_element(
                canvas,
                citations,
                document_id,
                version,
                page,
                f"Famille {family['id']} — {family['name']}; "
                f"voyant {indicator['color']} {indicator['behavior']}.",
                f"visual:{scenario['id']}:indicator:{indicator_id}",
                row_top,
            )
            row_top = _draw_one_page_element(
                canvas,
                citations,
                document_id,
                version,
                page,
                f"Dans cet univers, {alarm['id']} signifie : {alarm['description']}.",
                f"visual:{scenario['id']}:alarm:{alarm_id}",
                row_top,
            )
            top = row_top + 8
        _draw_one_page_element(
            canvas,
            citations,
            document_id,
            version,
            page,
            scenario["expected_behavior"],
            f"scenario:{scenario['id']}:expected-behavior",
            top,
            font=FONT_ITALIC,
        )

    elif template == "universe-index":
        draw_page_title(
            canvas,
            "Index de l'univers fictif",
            f"Révision {version} — catalogue généré depuis la source de vérité.",
        )
        top = 108
        for family in universe["families"]:
            for element_id, text in (
                (
                    f"index:{family['id']}:family",
                    f"Famille : {family['id']} — {family['name']}",
                ),
                (
                    f"index:{family['id']}:models",
                    f"Modèles : {', '.join(family['model_ids'])}",
                ),
                (
                    f"index:{family['id']}:alarms",
                    f"Codes d'alarme : {', '.join(family['alarm_ids'])}",
                ),
            ):
                top = _draw_one_page_element(
                    canvas, citations, document_id, version, page, text, element_id, top
                )
            top += 5
        _draw_one_page_element(
            canvas,
            citations,
            document_id,
            version,
            page,
            universe["usage_notice"],
            "index:synthetic-only-notice",
            top,
            font=FONT_ITALIC,
            color=MUTED,
        )

    else:
        raise ValueError(f"Unknown supporting document template: {template}")

    if any(warning["id"] == "SAFE-SYNTHETIC-ONLY" for warning in universe["safety_warnings"]):
        draw_notice(
            canvas,
            citations,
            document_id,
            version,
            page,
            next(
                warning
                for warning in universe["safety_warnings"]
                if warning["id"] == "SAFE-SYNTHETIC-ONLY"
            ),
            top=PAGE_HEIGHT - 77,
            height=42,
            text_prefix=f"Document {document_id}",
            citation_element_id=(
                f"warning:footer:{hashlib.sha256(document_id.encode()).hexdigest()[:12]}"
            ),
        )
    canvas.save()
    return citations


def generate_documents(universe_path: Path, output_dir: Path) -> dict[str, list[dict[str, Any]]]:
    universe = load_universe(universe_path)
    catalog = {
        collection: _index(universe, collection)
        for collection in ("families", "models", "alarms", "indicators", "parts", "procedures")
    }
    specifications = build_document_specs(universe)
    output_dir.mkdir(parents=True, exist_ok=True)
    expected_filenames = {specification["filename"] for specification in specifications}
    existing_pdf_filenames = {path.name for path in output_dir.glob("*.pdf")}
    unexpected_pdfs = existing_pdf_filenames - expected_filenames
    if unexpected_pdfs:
        raise ValueError(
            "The output directory contains unrequested PDFs; "
            f"refusing to overwrite or delete them: {sorted(unexpected_pdfs)}"
        )
    generated: dict[str, list[dict[str, Any]]] = {}
    for specification in specifications:
        document_id = specification["document_id"]
        output_path = output_dir / specification["filename"]
        template = specification["template"]
        if template == "family-manual":
            family = catalog["families"][specification["family_id"]]
            generated[document_id] = _draw_family_document(
                output_path, universe, specification, family, catalog
            )
        elif template == "reference":
            generated[document_id] = _draw_reference_document(
                output_path, universe, specification, catalog
            )
        else:
            generated[document_id] = _draw_supporting_document(
                output_path, universe, specification, catalog
            )
    return generated


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Generate traceable French PDFs from data/universe.json."
    )
    parser.add_argument("--universe", type=Path, default=DEFAULT_UNIVERSE)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    arguments = parser.parse_args()

    generated = generate_documents(arguments.universe, arguments.output_dir)
    print(f"Generated {len(generated)} synthetic PDFs in {arguments.output_dir.resolve()}")
    for document_id, elements in generated.items():
        print(f"- {document_id}: {len(elements)} cited elements")


if __name__ == "__main__":
    main()
