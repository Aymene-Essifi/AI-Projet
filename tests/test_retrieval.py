from __future__ import annotations

import io
import tempfile
import unittest
from pathlib import Path

from PIL import Image, ImageDraw

from app.retrieval import RetrievalIndex
from app.security import AuthenticatedPrincipal
from ingestion.pdf_ingestion import DocumentBlock


def _panel(color: str) -> bytes:
    image = Image.new("RGB", (96, 64), "white")
    draw = ImageDraw.Draw(image)
    draw.rectangle((8, 8, 88, 56), outline="black", width=2)
    draw.ellipse((35, 18, 60, 43), fill=color, outline="black")
    output = io.BytesIO()
    image.save(output, format="PNG")
    return output.getvalue()


class RetrievalIndexTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.index = RetrievalIndex(
            Path(self.temporary_directory.name) / "index.sqlite3",
            visual_min_similarity=0.85,
        )
        self.pump_principal = AuthenticatedPrincipal(
            user_id="USR-PMP",
            groups=frozenset({"GRP-PMP"}),
        )

    def tearDown(self) -> None:
        self.temporary_directory.cleanup()

    def _index_doc(
        self,
        *,
        document_id: str,
        version: str,
        groups: list[str],
        text: str,
        image: bytes,
        element_id: str = "alarm:test",
    ) -> None:
        self.index.index_document(
            [
                DocumentBlock(
                    document_id=document_id,
                    version=version,
                    page=1,
                    element_id=element_id,
                    block_type="text",
                    text=text,
                    access_groups=groups,
                    equipment_type=groups[0].removeprefix("GRP-"),
                    page_image=image,
                )
            ]
        )

    def test_text_search_returns_citations_for_authorized_documents(self) -> None:
        self._index_doc(
            document_id="DOC-PMP",
            version="1.0",
            groups=["GRP-PMP"],
            text="Température de palier élevée.",
            image=_panel("orange"),
        )
        results = self.index.search("température palier", self.pump_principal)

        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]["document_id"], "DOC-PMP")
        self.assertEqual(results[0]["version"], "1.0")
        self.assertEqual(results[0]["page"], 1)
        self.assertEqual(results[0]["element_id"], "alarm:test")
        self.assertEqual(results[0]["modalities"], ["text"])

    def test_image_search_uses_indexed_page_images(self) -> None:
        panel = _panel("orange")
        self._index_doc(
            document_id="DOC-PMP",
            version="1.0",
            groups=["GRP-PMP"],
            text="Voyant orange du panneau.",
            image=panel,
        )
        results = self.index.search(
            "",
            self.pump_principal,
            image_bytes=panel,
        )

        self.assertEqual([item["document_id"] for item in results], ["DOC-PMP"])
        self.assertEqual(results[0]["element_id"], "image:page:1")
        self.assertIn("image", results[0]["modalities"])
        self.assertEqual(results[0]["visual_similarity"], 1.0)

    def test_acl_is_applied_to_text_and_image_search(self) -> None:
        panel = _panel("red")
        self._index_doc(
            document_id="DOC-CMP",
            version="1.0",
            groups=["GRP-CMP"],
            text="Secret lié au compresseur.",
            image=panel,
        )

        text_results = self.index.search("secret compresseur", self.pump_principal)
        image_results = self.index.search(
            "",
            self.pump_principal,
            image_bytes=panel,
        )

        self.assertEqual(text_results, [])
        self.assertEqual(image_results, [])
        self.assertNotIn("access_groups", text_results)

    def test_rejects_documents_without_explicit_access_groups(self) -> None:
        with self.assertRaisesRegex(ValueError, "explicit access groups"):
            self.index.index_document(
                [
                    DocumentBlock(
                        document_id="DOC-NO-ACL",
                        version="1.0",
                        page=1,
                        element_id="page:1",
                        block_type="text",
                        text="No default group.",
                    )
                ]
            )

    def test_rejects_unauthenticated_or_unscoped_searches(self) -> None:
        with self.assertRaises(PermissionError):
            self.index.search(
                "question",
                AuthenticatedPrincipal(user_id="", groups=frozenset({"GRP-PMP"})),
            )
        with self.assertRaises(PermissionError):
            self.index.search(
                "question",
                AuthenticatedPrincipal(user_id="USR-EMPTY", groups=frozenset()),
            )

    def test_reindexing_replaces_old_full_text(self) -> None:
        image = _panel("green")
        self._index_doc(
            document_id="DOC-PMP",
            version="1.0",
            groups=["GRP-PMP"],
            text="Ancienne phrase spécifique.",
            image=image,
        )
        self._index_doc(
            document_id="DOC-PMP",
            version="1.0",
            groups=["GRP-PMP"],
            text="Nouvelle phrase spécifique.",
            image=image,
        )

        self.assertEqual(
            self.index.search("ancienne", self.pump_principal),
            [],
        )
        self.assertEqual(
            self.index.search("nouvelle phrase", self.pump_principal)[0]["text"],
            "Nouvelle phrase spécifique.",
        )

    def test_rejects_images_that_do_not_match_the_configured_limit(self) -> None:
        with self.assertRaisesRegex(ValueError, "readable image"):
            self.index.search(
                "",
                self.pump_principal,
                image_bytes=b"not an image",
            )


if __name__ == "__main__":
    unittest.main()
