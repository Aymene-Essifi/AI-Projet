import json
import tempfile
import unittest
from pathlib import Path

from scripts.validate_dataset import (
    DEFAULT_DATA_DIR,
    _check_reranker_leakage,
    validate_dataset,
)


ROOT = Path(__file__).resolve().parents[1]


class ValidateDatasetTests(unittest.TestCase):
    def test_validates_available_complete_datasets(self):
        report = validate_dataset()
        self.assertTrue(report["ok"], report["errors"])
        self.assertEqual(report["eval_count"], 150)
        self.assertEqual(report["eval_categories"]["text"], 40)
        self.assertEqual(report["eval_categories"]["image"], 30)
        self.assertEqual(report["reranker_source"], "splits complets")
        self.assertEqual(report["warnings"], [])

    def test_detects_duplicate_eval_questions(self):
        eval_path = DEFAULT_DATA_DIR / "eval_150.jsonl"
        records = [
            json.loads(line)
            for line in eval_path.read_text(encoding="utf-8").splitlines()
        ]
        records[1]["input"]["question"] = records[0]["input"]["question"]
        with tempfile.TemporaryDirectory() as temporary_directory:
            altered_path = Path(temporary_directory) / "eval_150.jsonl"
            altered_path.write_text(
                "".join(
                    json.dumps(record, ensure_ascii=False) + "\n"
                    for record in records
                ),
                encoding="utf-8",
            )
            report = validate_dataset(eval_path=altered_path)
        self.assertFalse(report["ok"])
        self.assertTrue(
            any(
                "question dupliquée après normalisation" in error
                for error in report["errors"]
            )
        )

    def test_detects_cross_split_document_question_and_passage_leaks(self):
        shared_passage = {
            "passage": "Passage documentaire partagé pour le contrôle.",
            "document_id": "DOC-001",
            "version": "1.0",
            "page": 1,
            "element_id": "part:001",
        }
        records = [
            {
                "example_id": "train-001",
                "split": "train",
                "family_id": "PMP",
                "query_style": "formulation_directe",
                "question": "Question partagée entre les splits ?",
                "positive": shared_passage.copy(),
                "hard_negative": {
                    **shared_passage,
                    "passage": "Négatif d'entraînement.",
                    "document_id": "DOC-TRAIN",
                },
                "easy_negative": None,
            },
            {
                "example_id": "test-001",
                "split": "test",
                "family_id": "CMP",
                "query_style": "formulation_directe",
                "question": "Question partagée entre les splits ?",
                "positive": shared_passage.copy(),
                "hard_negative": {
                    **shared_passage,
                    "passage": "Négatif de test.",
                    "document_id": "DOC-TEST",
                },
                "easy_negative": None,
            },
        ]
        issues = []
        notes = []
        _check_reranker_leakage(
            {"aperçu": {"records": records}},
            issues,
            notes,
        )
        self.assertTrue(any("document DOC-001" in issue for issue in issues))
        self.assertTrue(any("question normalisée" in issue for issue in issues))
        self.assertTrue(any("passage normalisé" in issue for issue in issues))


if __name__ == "__main__":
    unittest.main()
