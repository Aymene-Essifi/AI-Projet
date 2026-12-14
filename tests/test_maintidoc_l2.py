from __future__ import annotations

import unittest
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

from fastapi.testclient import TestClient

from src.maintidoc_l2.acl import Principal, TokenService, UserDirectory
from src.maintidoc_l2.embeddings import DeterministicTestEncoder
from src.maintidoc_l2.ingestion import Element, index_elements
from src.maintidoc_l2.retrieval import MultimodalSearch


ROOT = Path(__file__).resolve().parents[1]


class FakeQdrant:
    def __init__(self) -> None:
        self.results: dict[str, list[dict[str, Any]]] = {}
        self.filters: list[Any] = []
        self.points: list[SimpleNamespace] = []

    def query_points(self, **kwargs: Any) -> SimpleNamespace:
        self.filters.append(kwargs["query_filter"])
        return SimpleNamespace(
            points=[
                SimpleNamespace(payload=item, score=0.9)
                for item in self.results.get(kwargs["using"], [])
            ]
        )

    def scroll(self, **kwargs: Any) -> tuple[list[SimpleNamespace], None]:
        query_filter = kwargs["scroll_filter"]
        document_condition = next(
            (
                condition
                for condition in query_filter.must
                if getattr(condition, "key", None) == "document_id"
            ),
            None,
        )
        id_condition = next(
            (
                condition
                for condition in query_filter.must
                if hasattr(condition, "has_id")
            ),
            None,
        )
        group_condition = next(
            condition
            for condition in query_filter.must
            if getattr(condition, "key", None) == "access_groups"
        )
        requested_groups = set(group_condition.match.any)
        matches = []
        for point in self.points:
            payload = point.payload
            if document_condition and payload["document_id"] != document_condition.match.value:
                continue
            if id_condition and point.id not in id_condition.has_id:
                continue
            if not requested_groups.intersection(payload["access_groups"]):
                continue
            matches.append(point)
        return matches[: kwargs["limit"]], None


class FakeObjectStore:
    def __init__(self) -> None:
        self.read_keys: list[str] = []

    def read(self, key: str) -> tuple[bytes, str]:
        self.read_keys.append(key)
        return b"%PDF-1.7\nsynthetic", "application/pdf"


def _payload(
    *,
    point_id: str = "point-1",
    document_id: str = "manuel_pompe_a",
    groups: list[str] | None = None,
    object_key: str | None = None,
) -> dict[str, Any]:
    return {
        "point_id": point_id,
        "document_id": document_id,
        "version": "2.0",
        "page": 3,
        "element_id": "p3-chunk1",
        "element_type": "texte",
        "family": "pompes",
        "equipment_id": "NV-P200",
        "access_groups": groups or ["grp_pompes"],
        "text": "Seuil de température du palier.",
        "source_file": "pdf/manuel_pompe_a.pdf",
        "object_key": object_key,
    }


class MultimodalSearchTests(unittest.TestCase):
    def setUp(self) -> None:
        self.client = FakeQdrant()
        self.encoder = DeterministicTestEncoder()
        self.engine = MultimodalSearch(self.client, self.encoder, self.encoder)
        self.principal = Principal("tech-pompes", frozenset({"grp_pompes"}))
        self.client.results = {
            "text": [_payload()],
            "visual": [_payload()],
        }

    def test_reports_the_actual_retrieval_modalities(self) -> None:
        result = self.engine.search("température palier", self.principal)[0]
        self.assertEqual(result["modalities"], ["text", "text_to_image"])
        self.assertEqual(result["document_url"], "/documents/manuel_pompe_a#page=3")

        text_only = self.engine.search(
            "température palier",
            self.principal,
            mode="text_only",
        )[0]
        self.assertEqual(text_only["modalities"], ["text"])

    def test_applies_group_filter_and_discards_unauthorized_payloads(self) -> None:
        self.client.results["text"].append(
            _payload(
                point_id="restricted",
                document_id="manuel_compresseur_c",
                groups=["grp_compresseurs"],
            )
        )
        results = self.engine.search("seuil température", self.principal)

        self.assertTrue(all(item["document_id"] == "manuel_pompe_a" for item in results))
        self.assertTrue(self.client.filters)
        group_condition = next(
            item
            for item in self.client.filters[0].must
            if getattr(item, "key", None) == "access_groups"
        )
        self.assertEqual(group_condition.match.any, ["grp_pompes"])

    def test_photo_search_is_labeled_as_photo_evidence(self) -> None:
        result = self.engine.search(
            "",
            self.principal,
            photo=b"synthetic-photo",
        )[0]
        self.assertEqual(result["modalities"], ["photo"])


class ProtectedSourceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.directory = UserDirectory(ROOT / "config" / "utilisateurs.yaml")
        self.token_service = TokenService(
            self.directory,
            secret="unit-test-authentication-secret-32-bytes",
            passwords={
                "tech_pompes": "pump-password",
                "tech_compresseurs": "compressor-password",
            },
        )
        self.application = __import__(
            "src.maintidoc_l2.api",
            fromlist=["create_app"],
        ).create_app(
            directory=self.directory,
            token_service=self.token_service,
        )
        self.qdrant = FakeQdrant()
        self.qdrant.points = [
            SimpleNamespace(
                id="point-1",
                payload=_payload(object_key=None),
            )
        ]
        self.object_store = FakeObjectStore()
        class MetadataStoreStub:
            @staticmethod
            def get_authorized_source(
                document_id: str,
                groups: list[str],
            ) -> dict[str, Any] | None:
                if document_id == "manuel_pompe_a" and "grp_pompes" in groups:
                    return {"source_file": "pdf/manuel_pompe_a.pdf"}
                return None

        self.application.state.metadata_store = MetadataStoreStub()
        self.application.state.qdrant_client = self.qdrant
        self.application.state.object_store = self.object_store
        self.token = self.token_service.issue("tech_pompes", "pump-password")

    def test_pdf_source_is_available_only_to_an_authorized_group(self) -> None:
        response = TestClient(self.application).get(
            "/documents/manuel_pompe_a",
            headers={"Authorization": f"Bearer {self.token}"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["content-type"], "application/pdf")
        self.assertIn("private, no-store", response.headers["cache-control"])
        self.assertEqual(self.object_store.read_keys, ["pdf/manuel_pompe_a.pdf"])

        compressor_token = self.token_service.issue(
            "tech_compresseurs",
            "compressor-password",
        )
        denied = TestClient(self.application).get(
            "/documents/manuel_pompe_a",
            headers={"Authorization": f"Bearer {compressor_token}"},
        )
        self.assertEqual(denied.status_code, 404)
        self.assertEqual(self.object_store.read_keys, ["pdf/manuel_pompe_a.pdf"])

    def test_source_endpoint_requires_authentication(self) -> None:
        response = TestClient(self.application).get("/documents/manuel_pompe_a")
        self.assertEqual(response.status_code, 401)

    def test_ask_returns_extractive_answer_with_authorized_citation(self) -> None:
        class SearchEngineStub:
            @staticmethod
            def search(
                question: str,
                principal: Principal,
                **kwargs: Any,
            ) -> list[dict[str, Any]]:
                return [_payload()]

        self.application.state.search_engine = SearchEngineStub()
        with patch(
            "src.maintidoc_l2.api._configured_answer_provider",
            return_value=None,
        ):
            response = TestClient(self.application).post(
                "/ask",
                json={"question": "Quel est le seuil du palier ?", "limit": 5},
                headers={"Authorization": f"Bearer {self.token}"},
            )

        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["status"], "answered")
        self.assertEqual(body["mode"], "extractive")
        self.assertEqual(body["citations"][0]["document_id"], "manuel_pompe_a")
        self.assertTrue(body["results"])


class CorpusInventoryTests(unittest.TestCase):
    def test_supplied_inventory_contains_35_existing_pdf_sources(self) -> None:
        from src.maintidoc_l2.ingestion import load_inventory

        corpus = ROOT / "corpus"
        inventory = load_inventory(corpus)
        self.assertEqual(len(inventory), 35)
        self.assertTrue(all((corpus / row["fichier"]).is_file() for row in inventory.values()))

    def test_extracts_reference_photos_and_excludes_evaluation_holdouts(self) -> None:
        from src.maintidoc_l2.ingestion import extract_elements

        corpus = ROOT / "corpus"
        elements = extract_elements(
            corpus,
            lambda _image: "Texte synthétique OCR de test.",
            excluded_photos={"panneau_pompe_a_A-201.jpg"},
        )
        references = [element for element in elements if element.element_type == "photo_reference"]

        self.assertTrue(references)
        self.assertFalse(
            any(element.element_id == "photo-panneau_pompe_a_A-201" for element in references)
        )
        self.assertTrue(
            all(
                element.access_groups
                and element.object_key
                and element.image
                for element in references
            )
        )

    def test_qdrant_index_retrieval_keeps_access_filter_in_the_query(self) -> None:
        from qdrant_client import QdrantClient

        class MetadataStub:
            def initialize(self) -> None:
                pass

            def upsert(self, payloads: list[dict[str, Any]]) -> None:
                self.payloads = payloads

        class ObjectStub:
            def put(self, key: str, data: bytes, content_type: str) -> None:
                raise AssertionError("Text-only test elements should not upload image assets.")

        client = QdrantClient(":memory:")
        encoder = DeterministicTestEncoder()
        elements = [
            Element(
                "manuel_pompe_a",
                "2.0",
                12,
                "a201",
                "texte",
                "pompes",
                "NV-P200",
                ["grp_pompes"],
                "Pompe A alarme A-201",
                "pdf/manuel_pompe_a.pdf",
            ),
            Element(
                "manuel_compresseur_c",
                "3.1",
                12,
                "a101",
                "texte",
                "compresseurs",
                "NV-C150",
                ["grp_compresseurs"],
                "Compresseur C alarme A-101 secret",
                "pdf/manuel_compresseur_c.pdf",
            ),
        ]
        index_elements(
            elements,
            text_encoder=encoder,
            image_encoder=encoder,
            qdrant_client=client,
            metadata_store=MetadataStub(),
            object_store=ObjectStub(),
            collection_name="test_elements",
        )
        search = MultimodalSearch(client, encoder, encoder, collection_name="test_elements")

        results = search.search(
            "A-201",
            Principal("technicien-pompes", frozenset({"grp_pompes"})),
            mode="text_only",
        )

        self.assertTrue(results)
        self.assertTrue(
            all(item["document_id"] == "manuel_pompe_a" for item in results)
        )
        client.close()

    def test_pgvector_only_indexing_writes_text_and_visual_embeddings(self) -> None:
        from src.maintidoc_l2.storage import MetadataStore

        class MetadataStub:
            def __init__(self) -> None:
                self.payloads: list[dict[str, Any]] = []
                self.vectors: list[tuple[list[float], list[float]]] = []

            def initialize(self) -> None:
                pass

            def upsert(self, payloads: list[dict[str, Any]]) -> None:
                self.payloads.extend(payloads)

            def upsert_vectors(
                self,
                payloads: list[dict[str, Any]],
                text_vectors: list[list[float]],
                visual_vectors: list[list[float]],
            ) -> None:
                self.vectors.extend(zip(text_vectors, visual_vectors, strict=True))

        class ObjectStub:
            def put(self, key: str, data: bytes, content_type: str) -> None:
                raise AssertionError("This test indexes text-only data.")

        metadata = MetadataStub()
        element = Element(
            "manuel_pompe_a",
            "2.0",
            1,
            "paragraph-1",
            "texte",
            "pompes",
            "NV-P200",
            ["grp_pompes"],
            "Le voyant orange indique une alarme.",
            "pdf/manuel_pompe_a.pdf",
        )
        indexed = index_elements(
            [element],
            text_encoder=DeterministicTestEncoder(),
            image_encoder=DeterministicTestEncoder(),
            qdrant_client=None,
            metadata_store=metadata,
            object_store=ObjectStub(),
            collection_name="test_pgvector",
            replace_collection=False,
        )

        self.assertEqual(indexed, 1)
        self.assertEqual(len(metadata.payloads), 1)
        self.assertEqual(len(metadata.vectors), 1)
        self.assertTrue(callable(MetadataStore.search_vectors))

    def test_uploaded_pdf_extracts_citable_text_with_llamaindex(self) -> None:
        from src.maintidoc_l2.ingestion import extract_uploaded_pdf

        pdf_path = ROOT / "data" / "generated" / "alarme-pmp-a01.pdf"
        elements = extract_uploaded_pdf(
            pdf_path.read_bytes(),
            "upload_test_document",
            ["GRP-PMP"],
            lambda _image: "",
        )

        self.assertTrue(elements)
        self.assertEqual({element.document_id for element in elements}, {"upload_test_document"})
        self.assertTrue(all(element.access_groups == ["GRP-PMP"] for element in elements))
        self.assertTrue(all(element.page > 0 and element.element_id for element in elements))


if __name__ == "__main__":
    unittest.main()
