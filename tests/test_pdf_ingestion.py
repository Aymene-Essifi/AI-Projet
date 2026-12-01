from __future__ import annotations

import unittest
from pathlib import Path

from ingestion.pdf_ingestion import split_pdf_into_blocks


ROOT = Path(__file__).resolve().parents[1]


class PdfIngestionTests(unittest.TestCase):
    def test_extracts_citeable_blocks_and_page_images(self) -> None:
        blocks = split_pdf_into_blocks(
            ROOT / "data" / "generated" / "alarme-pmp-a01.pdf",
            access_groups=["GRP-PMP"],
            equipment_type="PMP",
        )

        self.assertTrue(blocks)
        self.assertEqual({block.document_id for block in blocks}, {"MDOC-ALM-PMP-A01"})
        self.assertEqual({block.version for block in blocks}, {"1.0"})
        self.assertEqual({block.page for block in blocks}, {1})
        self.assertEqual({block.access_groups[0] for block in blocks}, {"GRP-PMP"})
        self.assertEqual({block.equipment_type for block in blocks}, {"PMP"})
        self.assertTrue(all(block.page_image for block in blocks))
        alarm = next(block for block in blocks if block.element_id == "alarm:PMP-A01")
        self.assertIn("Debit de transfert absent", alarm.text)

    def test_rejects_missing_pdf(self) -> None:
        with self.assertRaises(FileNotFoundError):
            split_pdf_into_blocks(ROOT / "data" / "not-a-document.pdf")

    def test_scanned_page_requires_explicit_ocr(self) -> None:
        scanned_pdfs = sorted((ROOT / "data" / "scanned").glob("*.pdf"))
        self.assertTrue(scanned_pdfs, "The synthetic scanned corpus should be present.")
        with self.assertRaisesRegex(ValueError, "OCR callback"):
            split_pdf_into_blocks(scanned_pdfs[0])

    def test_ocr_callback_extracts_scanned_page_with_explicit_identity(self) -> None:
        scanned_pdfs = sorted((ROOT / "data" / "scanned").glob("*.pdf"))
        blocks = split_pdf_into_blocks(
            scanned_pdfs[0],
            document_id="MDOC-SCAN-001",
            version="1.0",
            access_groups=["GRP-PMP"],
            ocr_page=lambda image: "Texte synthétique extrait.",
        )

        self.assertEqual(len(blocks), 1)
        self.assertEqual(blocks[0].document_id, "MDOC-SCAN-001")
        self.assertEqual(blocks[0].block_type, "ocr")
        self.assertIn("Texte synthétique extrait.", blocks[0].text)
        self.assertTrue(blocks[0].page_image)


if __name__ == "__main__":
    unittest.main()
