#!/usr/bin/env python3
"""Convert the SQLite-compatible synthetic MCP seed to PostgreSQL SQL."""

from __future__ import annotations

import argparse
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_SOURCE = ROOT / "data" / "mcp_seed.sql"
DEFAULT_SCHEMA = ROOT / "mcp_server" / "schema_postgres.sql"
DEFAULT_OUTPUT = ROOT / "data" / "mcp_seed_postgres.sql"

_INSERT_PREFIX = re.compile(
    r"^\s*(?:--[^\n]*\n\s*)*INSERT\s+OR\s+IGNORE\s+INTO\b",
    re.IGNORECASE,
)


def _statements(sql: str) -> list[str]:
    result: list[str] = []
    current: list[str] = []
    in_string = False
    in_line_comment = False
    index = 0

    while index < len(sql):
        character = sql[index]
        following = sql[index + 1] if index + 1 < len(sql) else ""
        current.append(character)

        if in_line_comment:
            if character == "\n":
                in_line_comment = False
        elif in_string:
            if character == "'" and following == "'":
                current.append(following)
                index += 1
            elif character == "'":
                in_string = False
        elif character == "-" and following == "-":
            current.append(following)
            index += 1
            in_line_comment = True
        elif character == "'":
            in_string = True
        elif character == ";":
            statement = "".join(current[:-1]).strip()
            if statement:
                result.append(statement)
            current = []
        index += 1

    trailing = "".join(current).strip()
    if trailing:
        result.append(trailing)
    if in_string:
        raise ValueError("Unterminated string literal in the MCP seed.")
    return result


def convert_seed(source_text: str, schema_text: str) -> str:
    source_text = re.sub(
        r"(?im)^\s*PRAGMA\s+foreign_keys\s*=\s*ON\s*;\s*$",
        "",
        source_text,
    )
    converted: list[str] = []
    for statement in _statements(source_text):
        if _INSERT_PREFIX.match(statement):
            statement = re.sub(
                r"INSERT\s+OR\s+IGNORE\s+INTO",
                "INSERT INTO",
                statement,
                count=1,
                flags=re.IGNORECASE,
            )
            statement = f"{statement} ON CONFLICT DO NOTHING"
        converted.append(f"{statement};")
    return (
        "-- Generated from data/mcp_seed.sql; do not edit by hand.\n"
        + "\n\n".join(converted)
        + "\n\n"
        + schema_text.strip()
        + "\n"
    )


def generate(
    source_path: Path = DEFAULT_SOURCE,
    schema_path: Path = DEFAULT_SCHEMA,
    output_path: Path = DEFAULT_OUTPUT,
) -> Path:
    sql = convert_seed(
        source_path.read_text(encoding="utf-8"),
        schema_path.read_text(encoding="utf-8"),
    )
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(sql, encoding="utf-8", newline="\n")
    return output_path


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=DEFAULT_SOURCE)
    parser.add_argument("--schema", type=Path, default=DEFAULT_SCHEMA)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    arguments = parser.parse_args()
    print(generate(arguments.source, arguments.schema, arguments.output))


if __name__ == "__main__":
    main()
