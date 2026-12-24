# Copyright (c) 2026 Duncan McCalla
# SPDX-License-Identifier: MIT
#
# Master Class Diagnostics Workbench
# See the LICENSE and NOTICE files in the project root for license text and attribution.

"""Check the live logging descriptions without launching any actions."""

from html.parser import HTMLParser
from pathlib import Path

import pytest
from defusedxml import ElementTree as ET

SITE = next(
    p / "Tasks and Analyses"
    for p in Path(__file__).resolve().parents
    if (p / "Tasks and Analyses").is_dir()
)


class Controls(HTMLParser):
    """Keep script text separate from the controls the Console can display."""

    def __init__(self, description):
        super().__init__()
        self.ids = []
        self.labels = []
        self.fields = []
        self.feed(description)

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        if "id" in attributes:
            self.ids.append(attributes["id"])
        if tag == "label":
            self.labels.append(attributes["for"])
        if tag == "input":
            self.fields.append(attributes["id"])


def logging_tasks():
    for path in sorted(SITE.rglob("*.bes")):
        title = ET.parse(path).getroot()[0].findtext("Title") or ""
        name = title.split(" -- ")[-1]
        if name.startswith(("Day 2 ", "Day 3 ", "Day 4 ", "Upload ", "Restore Custom ")):
            yield path
        elif "Logging" in name and (
            "POST HEALTH CHECK ONLY" in title or name.startswith("Enable ")
        ):
            yield path


@pytest.mark.parametrize("path", list(logging_tasks()), ids=lambda p: p.stem[-52:])
def test_live_logging_description(path):
    description = ET.parse(path).getroot()[0].findtext("Description") or ""
    controls = Controls(description)
    assert len(controls.ids) == len(set(controls.ids))
    assert sorted(controls.labels) == sorted(controls.fields)
    assert "Review copy only" not in description
    assert "symbol.png" not in description
    assert 'src="data:image/png;base64,' in description
    for label in ("Run on", "API credentials", "Service restart"):
        assert label + "</strong>" in description
    assert "Run this task as a BigFix Master Operator." in description
    assert 'aria-controls="resHelp"' in description
    assert 'id="resHelp" style="display:none"' in description
    assert description.index("Results and troubleshooting") < description.index(
        "Version and release notes"
    )
    if "apiPassword" in controls.ids:
        assert "rootServerName" in controls.ids
        assert "apiPasswordConfirm" in controls.ids
        assert "TakeSecureFixletAction" in description
        assert 'type="password"' in description or "type=password" in description
