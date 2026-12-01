from __future__ import annotations

import unittest
from pathlib import Path

from scripts.generate_postgres_mcp_seed import (
    DEFAULT_OUTPUT,
    DEFAULT_SCHEMA,
    DEFAULT_SOURCE,
    convert_seed,
    generate,
)


class PostgresMCPSeedTests(unittest.TestCase):
    def test_generated_seed_is_deterministic_and_postgres_compatible(self) -> None:
        generated = convert_seed(
            DEFAULT_SOURCE.read_text(encoding="utf-8"),
            DEFAULT_SCHEMA.read_text(encoding="utf-8"),
        )
        self.assertNotIn("PRAGMA", generated)
        self.assertNotIn("INSERT OR IGNORE", generated)
        self.assertEqual(
            generated.count("ON CONFLICT DO NOTHING"),
            DEFAULT_SOURCE.read_text(encoding="utf-8").count(
                "INSERT OR IGNORE INTO"
            ),
        )
        self.assertIn("CREATE TABLE IF NOT EXISTS mcp_ticket_approvals", generated)
        self.assertEqual(
            generated,
            convert_seed(
                DEFAULT_SOURCE.read_text(encoding="utf-8"),
                DEFAULT_SCHEMA.read_text(encoding="utf-8"),
            ),
        )

    def test_generated_file_matches_converter_output(self) -> None:
        generated_path = generate()
        self.assertEqual(generated_path, DEFAULT_OUTPUT)
        self.assertEqual(
            DEFAULT_OUTPUT.read_text(encoding="utf-8"),
            convert_seed(
                DEFAULT_SOURCE.read_text(encoding="utf-8"),
                DEFAULT_SCHEMA.read_text(encoding="utf-8"),
            ),
        )


if __name__ == "__main__":
    unittest.main()
