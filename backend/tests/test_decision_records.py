"""Decision records (docs/decisions) keep their format, are all in the index, and link to real files."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

FOLDER = Path(__file__).resolve().parents[2] / "docs" / "decisions"
RECORDS = sorted(FOLDER.glob("[0-9]*.md"))
SECTIONS = (
    "Context and Problem Statement", "Decision Drivers", "Considered Options", "Decision Outcome", "Consequences", "Confirmation",
)


def test_records_are_numbered_in_order() -> None:
    assert [record.name[:4] for record in RECORDS] == [f"{number:04}" for number in range(1, len(RECORDS) + 1)]


@pytest.mark.parametrize("record", RECORDS, ids=lambda record: record.name)
def test_record_has_the_madr_sections_and_an_index_row(record) -> None:
    text = record.read_text()
    status = re.match(r"---\nstatus: (accepted|proposed|rejected|deprecated|superseded by \d{4})\ndate: \d{4}-\d\d-\d\d\n---\n", text)
    assert status, "front matter needs a status and a date"
    assert [section for section in SECTIONS if not re.search(rf"^##+ {section}$", text, re.M)] == []
    row = next((line for line in (FOLDER / "README.md").read_text().splitlines() if f"]({record.name})" in line), "")
    assert status.group(1) in row


@pytest.mark.parametrize("record", [FOLDER / "README.md", *RECORDS], ids=lambda record: record.name)
def test_links_resolve(record) -> None:
    links = re.findall(r"\]\((?!https?:|#)([^)#]+)", record.read_text())
    assert [link for link in links if not (record.parent / link).exists()] == []
