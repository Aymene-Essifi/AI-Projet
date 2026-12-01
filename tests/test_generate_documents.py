import json
import tempfile
import unittest
from pathlib import Path

from pypdf import PdfReader

from scripts.generate_documents import (
    DEFAULT_UNIVERSE,
    build_document_specs,
    generate_documents,
    load_universe,
)
from scripts.generate_scanned_versions import generate_scanned_versions
from scripts.generate_reranker_dataset import (
    assign_documents_to_splits,
    build_document_specs as build_reranker_specs,
    write_preview,
)


EXPECTED_CORE_PAGE_COUNTS = {
    "maintidoc-pmp-manuel.pdf": 4,
    "maintidoc-cmp-manuel.pdf": 4,
    "maintidoc-reference-pieces.pdf": 3,
}


class GenerateDocumentsTests(unittest.TestCase):
    def test_generates_forty_traceable_french_pdfs_deterministically(self):
        universe = load_universe(DEFAULT_UNIVERSE)
        specifications = build_document_specs(universe)
        self.assertEqual(len(specifications), 40)

        with tempfile.TemporaryDirectory() as temporary_directory:
            first = Path(temporary_directory) / "first"
            second = Path(temporary_directory) / "second"
            first_manifest = generate_documents(DEFAULT_UNIVERSE, first)
            generate_documents(DEFAULT_UNIVERSE, second)

            expected_filenames = {spec["filename"] for spec in specifications}
            self.assertEqual({path.name for path in first.glob("*.pdf")}, expected_filenames)
            self.assertEqual(len(first_manifest), 40)

            for specification in specifications:
                document_id = specification["document_id"]
                filename = specification["filename"]
                version = specification.get("version", universe["version"])
                with self.subTest(filename=filename):
                    pdf_path = first / filename
                    reader = PdfReader(str(pdf_path))
                    page_text = [page.extract_text() or "" for page in reader.pages]
                    full_text = "\n".join(page_text)
                    self.assertGreaterEqual(len(reader.pages), 1)
                    self.assertEqual(
                        pdf_path.read_bytes(),
                        (second / filename).read_bytes(),
                    )
                    self.assertIn("MAINTiDOC", page_text[0])
                    self.assertIn(f"version={version}", full_text)
                    self.assertNotIn("\ufffd", full_text)

                    for element in first_manifest[document_id]:
                        self.assertEqual(
                            set(element),
                            {"document_id", "version", "page", "element_id"},
                        )
                        self.assertEqual(element["document_id"], document_id)
                        self.assertEqual(element["version"], version)
                        self.assertGreaterEqual(element["page"], 1)
                        self.assertLessEqual(element["page"], len(page_text))
                        citation = (
                            f"document_id={document_id} | version={version} | "
                            f"page={element['page']} | "
                            f"element_id={element['element_id']}"
                        )
                        self.assertIn(citation, page_text[element["page"] - 1])

            for filename, page_count in EXPECTED_CORE_PAGE_COUNTS.items():
                self.assertEqual(len(PdfReader(str(first / filename)).pages), page_count)

            all_text = "\n".join(
                page.extract_text() or ""
                for pdf_path in sorted(first.glob("*.pdf"))
                for page in PdfReader(str(pdf_path)).pages
            )
            self.assertIn("\u00e9", all_text)
            self.assertIn("Pression de sortie elevee", all_text)
            self.assertIn("Pression de sortie basse", all_text)
            self.assertIn("MANUEL ARCHIVÉ", all_text)
            self.assertIn("version=0.9", all_text)
            self.assertIn("Information absente du corpus", all_text)
            self.assertIn("visuellement similaires", all_text)
            self.assertIn("PLAQUE SIGNALÉTIQUE", all_text)
            self.assertIn("Figure 1", all_text)
            self.assertIn("PROC-IDENTIFY-MODEL", all_text)

    def test_rejects_inconsistent_alarm_indicator_mapping(self):
        universe = load_universe(DEFAULT_UNIVERSE)
        universe["alarms"][0]["indicator_id"] = "UNKNOWN-INDICATOR"
        with tempfile.TemporaryDirectory() as temporary_directory:
            universe_path = Path(temporary_directory) / "universe.json"
            universe_path.write_text(json.dumps(universe), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "reciprocal indicator mapping"):
                generate_documents(
                    universe_path,
                    Path(temporary_directory) / "output",
                )

    def test_generates_deterministic_raster_only_scan(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            source = root / "source"
            output_a = root / "scan-a"
            output_b = root / "scan-b"
            generate_documents(DEFAULT_UNIVERSE, source)
            document_id = "MDOC-PMP-001"

            first_manifest = generate_scanned_versions(
                DEFAULT_UNIVERSE,
                source,
                output_a,
                document_ids={document_id},
            )
            generate_scanned_versions(
                DEFAULT_UNIVERSE,
                source,
                output_b,
                document_ids={document_id},
            )

            entry = first_manifest[document_id]
            first_pdf = output_a / entry["scanned_filename"]
            second_pdf = output_b / entry["scanned_filename"]
            self.assertEqual(first_pdf.read_bytes(), second_pdf.read_bytes())
            reader = PdfReader(str(first_pdf))
            self.assertEqual(len(reader.pages), 4)
            self.assertTrue(entry["raster_only"])
            self.assertTrue(all(not (page.extract_text() or "").strip() for page in reader.pages))
            self.assertTrue(all("/XObject" in page["/Resources"] for page in reader.pages))

    def test_scan_rejects_unknown_document_ids(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            with self.assertRaisesRegex(ValueError, "Unknown document IDs"):
                generate_scanned_versions(
                    DEFAULT_UNIVERSE,
                    Path(temporary_directory),
                    Path(temporary_directory) / "scans",
                    document_ids={"UNKNOWN-DOCUMENT"},
                )

    def test_preview_has_ten_cited_examples_and_never_writes_full_splits(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            source = root / "source"
            preview_path = root / "reranker_preview.jsonl"
            generate_documents(DEFAULT_UNIVERSE, source)

            preview = write_preview(
                DEFAULT_UNIVERSE,
                source,
                preview_path,
                count=10,
            )
            self.assertEqual(len(preview), 10)
            self.assertEqual(
                {record["split"] for record in preview},
                {"train", "val", "test"},
            )
            self.assertEqual(
                len({record["query_style"] for record in preview}),
                5,
            )
            self.assertEqual(
                sum(record["easy_negative"] is not None for record in preview),
                3,
            )
            typo_examples = [
                record["question"]
                for record in preview
                if record["query_style"] == "fautes_de_frappe"
            ]
            self.assertTrue(
                any(
                    typo in question
                    for question in typo_examples
                    for typo in ("alrame", "signife", "documment", "presion", "procudure")
                )
            )
            abbreviation_examples = [
                record["question"]
                for record in preview
                if record["query_style"] == "abreviations"
            ]
            self.assertTrue(
                any(
                    abbreviation in question
                    for question in abbreviation_examples
                    for abbreviation in (" al.", "fam.", "proc.", "Ds ")
                )
            )
            for record in preview:
                self.assertEqual(
                    set(record),
                    {
                        "example_id",
                        "split",
                        "family_id",
                        "model_id",
                        "query_style",
                        "question",
                        "positive",
                        "hard_negative",
                        "easy_negative",
                    },
                )
                self.assertNotEqual(record["positive"], record["hard_negative"])
                self.assertIn("document_id", record["positive"])
                self.assertIn("version", record["positive"])
                self.assertIn("page", record["positive"])
                self.assertIn("element_id", record["positive"])
                if record["split"] == "train":
                    self.assertNotIn("PMP-M02", json.dumps(record, ensure_ascii=False))

            self.assertEqual(len(preview_path.read_text(encoding="utf-8").splitlines()), 10)
            self.assertFalse((root / "reranker_train.jsonl").exists())

    def test_family_and_document_split_keeps_holdout_model_out_of_train(self):
        universe = load_universe(DEFAULT_UNIVERSE)
        specifications = build_reranker_specs(universe)
        split_by_document, families_by_document = assign_documents_to_splits(
            universe,
            specifications,
        )
        self.assertEqual(set(split_by_document), {spec["document_id"] for spec in specifications})
        for document_id, split in split_by_document.items():
            families = families_by_document[document_id]
            if split == "train":
                self.assertEqual(families, frozenset({"PMP"}))
            else:
                self.assertIn("CMP", families)
        self.assertEqual(universe["reranker_dataset"]["held_out_train_model_ids"], ["PMP-M02"])


if __name__ == "__main__":
    unittest.main()
