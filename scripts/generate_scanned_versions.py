#!/usr/bin/env python3
"""Create deterministic, raster-only noisy scans of generated MaintiDoc PDFs."""

from __future__ import annotations

import argparse
import hashlib
import json
import random
import sys
from pathlib import Path
from typing import Any

import pypdfium2 as pdfium
from PIL import Image, ImageFilter
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen.canvas import Canvas

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.generate_documents import (
    DEFAULT_UNIVERSE,
    build_document_specs,
    load_universe,
)


DEFAULT_SOURCE_DIR = ROOT / "data" / "generated"
DEFAULT_OUTPUT_DIR = ROOT / "data" / "scanned"


def _scan_page(
    page: Any,
    *,
    dpi: int,
    seed: int,
    max_rotation_degrees: float,
    blur_radius_pixels: float,
    noise_blend: float,
) -> Image.Image:
    scale = dpi / 72
    bitmap = page.render(scale=scale)
    try:
        image = bitmap.to_pil().convert("L").copy()
    finally:
        bitmap.close()

    rotation_random = random.Random(seed)
    angle = rotation_random.uniform(-max_rotation_degrees, max_rotation_degrees)
    image = image.rotate(
        angle,
        resample=Image.Resampling.BICUBIC,
        expand=False,
        fillcolor=255,
    )
    if blur_radius_pixels:
        image = image.filter(ImageFilter.GaussianBlur(radius=blur_radius_pixels))

    if noise_blend:
        noise_random = random.Random(seed ^ 0x5A17C9E3)
        noise = Image.frombytes(
            "L",
            image.size,
            noise_random.randbytes(image.width * image.height),
        )
        image = Image.blend(image, noise, noise_blend)
        noise.close()

    return image


def generate_scanned_versions(
    universe_path: Path,
    source_dir: Path,
    output_dir: Path,
    *,
    document_ids: set[str] | None = None,
) -> dict[str, dict[str, Any]]:
    universe = load_universe(universe_path)
    document_specs = build_document_specs(universe)
    scan_profile = universe["ocr_scan"]
    selected_specs = [
        specification
        for specification in document_specs
        if document_ids is None or specification["document_id"] in document_ids
    ]
    if document_ids is not None:
        selected_ids = {specification["document_id"] for specification in selected_specs}
        missing_ids = document_ids - selected_ids
        if missing_ids:
            raise ValueError(f"Unknown document IDs requested for scanning: {sorted(missing_ids)}")
    if not selected_specs:
        raise ValueError("No source PDF selected for scanning.")

    output_dir.mkdir(parents=True, exist_ok=True)
    expected_output_names = {f"scan-{spec['filename']}" for spec in selected_specs}
    existing_scans = {path.name for path in output_dir.glob("scan-*.pdf")}
    unexpected_scans = existing_scans - expected_output_names
    if unexpected_scans:
        raise ValueError(
            "The output directory contains unrequested scan PDFs; "
            f"refusing to overwrite or delete them: {sorted(unexpected_scans)}"
        )

    manifest: dict[str, dict[str, Any]] = {}
    for specification in selected_specs:
        source_path = source_dir / specification["filename"]
        if not source_path.is_file():
            raise FileNotFoundError(f"Generated source document not found: {source_path}")

        scan_filename = f"scan-{specification['filename']}"
        scan_path = output_dir / scan_filename
        digest = hashlib.sha256(
            f"{universe['seed']}:{specification['document_id']}".encode("utf-8")
        ).digest()
        document_seed = int.from_bytes(digest[:8], byteorder="big")
        source_document = pdfium.PdfDocument(str(source_path))
        canvas = Canvas(str(scan_path), invariant=1)
        page_count = len(source_document)
        canvas.setTitle(f"Version scannée dégradée — {specification['document_id']}")
        canvas.setAuthor("MaintiDoc — test OCR synthétique")
        canvas.setSubject(
            f"Source {specification['document_id']} version "
            f"{specification.get('version', universe['version'])}; rasterisée pour test OCR."
        )
        canvas.setCreator("scripts/generate_scanned_versions.py")

        page_seeds: list[int] = []
        try:
            for page_index in range(page_count):
                source_page = source_document[page_index]
                width, height = source_page.get_size()
                page_seed = document_seed + page_index
                page_seeds.append(page_seed)
                image = _scan_page(
                    source_page,
                    dpi=scan_profile["dpi"],
                    seed=page_seed,
                    max_rotation_degrees=scan_profile["max_rotation_degrees"],
                    blur_radius_pixels=scan_profile["blur_radius_pixels"],
                    noise_blend=scan_profile["noise_blend"],
                )
                try:
                    canvas.setPageSize((width, height))
                    canvas.drawImage(
                        ImageReader(image),
                        0,
                        0,
                        width=width,
                        height=height,
                        preserveAspectRatio=False,
                    )
                    canvas.showPage()
                finally:
                    image.close()
                    source_page.close()
            canvas.save()
        finally:
            source_document.close()

        manifest[specification["document_id"]] = {
            "source_document_id": specification["document_id"],
            "source_filename": specification["filename"],
            "source_version": specification.get("version", universe["version"]),
            "scanned_filename": scan_filename,
            "page_count": page_count,
            "seed": document_seed,
            "page_seeds": page_seeds,
            "profile": scan_profile,
            "raster_only": True,
        }

    manifest_path = output_dir / "ocr_manifest.json"
    manifest_path.write_text(
        json.dumps(
            {
                "dataset_id": universe["dataset_id"],
                "synthetic_only": universe["synthetic_only"],
                "scan_profile": scan_profile,
                "documents": manifest,
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Create OCR test scans from the generated MaintiDoc PDFs."
    )
    parser.add_argument("--universe", type=Path, default=DEFAULT_UNIVERSE)
    parser.add_argument("--source-dir", type=Path, default=DEFAULT_SOURCE_DIR)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    arguments = parser.parse_args()

    manifest = generate_scanned_versions(
        arguments.universe,
        arguments.source_dir,
        arguments.output_dir,
    )
    print(f"Generated {len(manifest)} raster-only scan PDFs in {arguments.output_dir.resolve()}")
    for document_id, entry in manifest.items():
        print(
            f"- {document_id}: {entry['scanned_filename']} "
            f"({entry['page_count']} pages; "
            f"{scan_profile_summary(entry['profile'])})"
        )


def scan_profile_summary(profile: dict[str, Any]) -> str:
    return (
        f"{profile['dpi']} DPI, rotation <= {profile['max_rotation_degrees']} degrees, "
        f"blur {profile['blur_radius_pixels']} px, noise blend {profile['noise_blend']}"
    )


if __name__ == "__main__":
    main()
