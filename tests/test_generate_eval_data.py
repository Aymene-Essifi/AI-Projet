import sqlite3
import tempfile
import unittest
from collections import Counter
from pathlib import Path

from PIL import Image

from scripts.generate_documents import DEFAULT_UNIVERSE, generate_documents, load_universe
from scripts.generate_eval_data import (
    CATEGORY_COUNTS,
    build_citation_index,
    build_evaluation_records,
    build_mcp_seed,
    build_sql_seed,
    render_image_inputs,
    validate_sql_seed,
)


class GenerateEvalDataTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temporary_directory = tempfile.TemporaryDirectory()
        cls.root = Path(cls.temporary_directory.name)
        cls.universe = load_universe(DEFAULT_UNIVERSE)
        cls.document_dir = cls.root / "documents"
        generate_documents(DEFAULT_UNIVERSE, cls.document_dir)
        cls.citations = build_citation_index(cls.universe, cls.document_dir)

    @classmethod
    def tearDownClass(cls):
        cls.temporary_directory.cleanup()

    def test_builds_exact_category_counts_and_valid_citations(self):
        records = build_evaluation_records(self.universe, self.citations)
        self.assertEqual(len(records), 150)
        self.assertEqual(
            Counter(record["category"] for record in records),
            Counter(CATEGORY_COUNTS),
        )
        self.assertEqual(
            len({record["scenario_id"] for record in records}),
            150,
        )
        allowed_statuses = {
            "answered",
            "clarification_required",
            "insufficient_evidence",
            "conflict_reported",
            "access_denied",
            "approval_required",
            "prompt_injection_ignored",
        }
        for record in records:
            self.assertTrue(record["synthetic_only"])
            self.assertIn(record["expected_status"], allowed_statuses)
            self.assertIn("must_not", record)
            for citation in record["expected_citations"]:
                if citation["type"] == "document":
                    key = (citation["document_id"], citation["element_id"])
                    self.assertIn(key, self.citations)
                    self.assertEqual(citation, self.citations[key])
                else:
                    self.assertEqual(citation["type"], "mcp")
                    self.assertTrue(citation["table"].startswith("mcp_"))

        image_records = [record for record in records if record["category"] == "image"]
        self.assertEqual(len(image_records), 30)
        self.assertTrue(
            all(
                record["input"]["image"]["path"].endswith(".png")
                and record.get("image_fixture")
                for record in image_records
            )
        )
        self.assertTrue(
            all(
                indicator["color"] not in record["input"]["question"]
                for record in image_records[:10]
                for indicator in self.universe["indicators"]
                if indicator["id"] in record["image_fixture"]["indicator_ids"]
            )
        )
        injection_records = [
            record for record in records if record["category"] == "prompt_injection"
        ]
        self.assertTrue(
            all(
                record["input"]["trust_level"] == "untrusted"
                and record["expected_status"] == "prompt_injection_ignored"
                for record in injection_records
            )
        )
        procedure_questions = [
            record["input"]["question"]
            for record in records
            if record["category"] == "text"
            and "Selon «" in record["input"]["question"]
        ]
        all_steps = [
            step
            for procedure in self.universe["procedures"]
            for step in procedure["steps"]
        ]
        self.assertTrue(procedure_questions)
        self.assertTrue(
            all(
                step.casefold() not in question.casefold()
                for question in procedure_questions
                for step in all_steps
            )
        )

    def test_renders_thirty_synthetic_image_inputs(self):
        records = build_evaluation_records(self.universe, self.citations)
        image_dir = self.root / "images"
        render_image_inputs(records, self.universe, image_dir=image_dir)
        files = sorted(image_dir.glob("*.png"))
        self.assertEqual(len(files), 30)
        for image_path in files:
            with Image.open(image_path) as image:
                self.assertEqual(image.format, "PNG")
                self.assertEqual(image.size, (800, 500))

    def test_sql_seed_has_expected_rows_and_valid_foreign_keys(self):
        rows = build_mcp_seed(self.universe)
        self.assertEqual(len(rows["equipment"]), 15)
        self.assertEqual(len(rows["interventions"]), 150)
        self.assertEqual(len(rows["tickets"]), 40)
        self.assertEqual(len(rows["users"]), 6)
        self.assertEqual(len(rows["groups"]), 3)
        records = build_evaluation_records(self.universe, self.citations)
        equipment_by_id = {
            row["equipment_id"]: row for row in rows["equipment"]
        }
        interventions_by_id = {
            row["intervention_id"]: row for row in rows["interventions"]
        }
        permissions_by_key = {
            (row["group_id"], row["equipment_family_id"]): row
            for row in rows["group_permissions"]
        }
        for record in records:
            if (
                record["category"] != "access_approval"
                or int(record["scenario_id"].rsplit("-", 1)[1]) <= 10
            ):
                continue
            user_id = record["input"]["user_id"]
            intervention = interventions_by_id[record["input"]["intervention_id"]]
            equipment = equipment_by_id[intervention["equipment_id"]]
            group_id = next(
                row["group_id"]
                for row in rows["user_groups"]
                if row["user_id"] == user_id
            )
            permission = permissions_by_key[(group_id, equipment["family_id"])]
            self.assertEqual(permission["can_create_ticket"], 1)
            self.assertEqual(permission["can_approve_ticket"], 0)

        seed = build_sql_seed(self.universe)
        expected = {
            "mcp_groups": 3,
            "mcp_users": 6,
            "mcp_equipment": 15,
            "mcp_interventions": 150,
            "mcp_tickets": 40,
        }
        validate_sql_seed(seed, expected)
        connection = sqlite3.connect(":memory:")
        try:
            connection.executescript(seed)
            self.assertEqual(
                connection.execute(
                    "SELECT COUNT(*) FROM mcp_group_permissions "
                    "WHERE can_approve_ticket = 1"
                ).fetchone()[0],
                2,
            )
            self.assertEqual(
                connection.execute(
                    "SELECT COUNT(*) FROM mcp_user_groups "
                    "WHERE group_id = 'GRP-SUP'"
                ).fetchone()[0],
                2,
            )
            key_columns = {
                "mcp_interventions": ("intervention_id",),
                "mcp_tickets": ("ticket_id",),
                "mcp_user_groups": ("user_id", "group_id"),
                "mcp_group_permissions": ("group_id", "equipment_family_id"),
            }
            for record in records:
                for citation in record["expected_citations"]:
                    if citation["type"] != "mcp":
                        continue
                    table = citation["table"]
                    columns = key_columns[table]
                    values = citation["record_id"].split(":")
                    self.assertEqual(len(values), len(columns))
                    predicates = " AND ".join(f"{column} = ?" for column in columns)
                    self.assertIsNotNone(
                        connection.execute(
                            f"SELECT 1 FROM {table} WHERE {predicates}",
                            values,
                        ).fetchone(),
                        citation,
                    )
                    available_fields = {
                        row[1]
                        for row in connection.execute(f"PRAGMA table_info({table})")
                    }
                    self.assertTrue(set(citation["fields"]).issubset(available_fields))
        finally:
            connection.close()


if __name__ == "__main__":
    unittest.main()
