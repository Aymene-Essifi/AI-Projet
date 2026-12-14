from __future__ import annotations

import unittest
from pathlib import Path

import yaml


ROOT = Path(__file__).resolve().parents[1]


class GitLabCIConfigurationTests(unittest.TestCase):
    def test_pipeline_has_test_validate_and_tag_publish_stages(self) -> None:
        pipeline = yaml.safe_load(
            (ROOT / ".gitlab-ci.yml").read_text(encoding="utf-8")
        )

        self.assertEqual(
            pipeline["stages"],
            ["test", "validate", "publish"],
        )
        self.assertEqual(pipeline["python-tests"]["stage"], "test")
        self.assertEqual(pipeline["compose-validation"]["stage"], "validate")
        self.assertEqual(pipeline["publish-image"]["stage"], "publish")

    def test_publish_runs_only_for_tags_and_pushes_tag_and_latest(self) -> None:
        pipeline = yaml.safe_load(
            (ROOT / ".gitlab-ci.yml").read_text(encoding="utf-8")
        )
        publish = pipeline["publish-image"]

        self.assertEqual(publish["rules"], [{"if": "$CI_COMMIT_TAG"}])
        self.assertIn('"$IMAGE_NAME:$CI_COMMIT_TAG"', publish["script"][0])
        self.assertIn('"$IMAGE_NAME:latest"', publish["script"][0])
        self.assertIn('"$IMAGE_NAME:$CI_COMMIT_TAG"', publish["script"][1])
        self.assertIn('"$IMAGE_NAME:latest"', publish["script"][2])


if __name__ == "__main__":
    unittest.main()
