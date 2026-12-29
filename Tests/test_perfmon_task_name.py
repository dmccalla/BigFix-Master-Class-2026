# Copyright (c) 2026 Duncan McCalla
# SPDX-License-Identifier: MIT
#
# BigFix Master Class
# See the LICENSE and NOTICE files in the project root for license text and attribution.

"""The PerfMon task is named "Setup and Run PerfMon Counters".

Duncan renamed it on 12-28-2026 to match the guides. Two things must survive the rename:

- Other task forms look for an open action of this task by name before they
  start a capture. The relevance "contains" is case-sensitive, so the lookup
  compares in lowercase. It then also finds an action that is still open from
  a copy of the task with the earlier spelling.
- The capture paths keep the earlier spelling. The Builder and existing
  captures use Results\\Perfmon, Scripts\\Perfmon and the Perfmon_ file prefix.
"""

import re
from pathlib import Path

from defusedxml import ElementTree as ET

# The first folder above this file that holds the task content.
TASKS = next(
    parent / "Tasks and Analyses"
    for parent in Path(__file__).resolve().parents
    if (parent / "Tasks and Analyses").is_dir()
)
NAME = "Setup and Run PerfMon Counters"
OLD_NAME = "Setup and Run Perfmon Counters"
LOOKUP = re.compile(
    r'name of it (as lowercase )?contains "([^"]*perfmon counters[^"]*)"', re.I
)


def _perfmon_task() -> Path:
    found = [path for path in TASKS.rglob("*.bes") if f" -- {NAME} (" in path.name]
    assert len(found) == 1, [path.name for path in TASKS.rglob("*Counters*.bes")]
    return found[0]


def test_the_task_file_and_title_use_the_new_name() -> None:
    path = _perfmon_task()
    root = ET.parse(path).getroot()
    title = root.findtext(".//Title") or ""

    # The file name is the title with the version suffix.
    assert path.stem == title
    assert f" -- {NAME} (" in title
    assert f"<h1>{NAME}</h1>" in path.read_text(encoding="utf-8")


def test_no_task_uses_the_earlier_spelling_of_the_name() -> None:
    hits = [
        path.name
        for path in TASKS.rglob("*.bes")
        if OLD_NAME in path.name or OLD_NAME in path.read_text(encoding="utf-8")
    ]
    assert hits == []


def test_open_action_lookups_find_either_spelling() -> None:
    title = (ET.parse(_perfmon_task()).getroot().findtext(".//Title") or "").lower()
    lookups = []
    for path in TASKS.rglob("*.bes"):
        for lowered, literal in LOOKUP.findall(path.read_text(encoding="utf-8")):
            lookups.append((path.name, lowered, literal))

    # The tasks that start or collect a capture. 3 since the older Client
    # Performance collection task was removed.
    assert len(lookups) >= 3
    for name, lowered, literal in lookups:
        assert lowered, f"{name} compares the action name case-sensitively"
        assert literal == literal.lower(), name
        # The literal is the title without its version suffix.
        assert title.startswith(literal), name
        assert OLD_NAME.lower() in literal, name


def test_capture_paths_keep_the_earlier_spelling() -> None:
    text = _perfmon_task().read_text(encoding="utf-8")

    assert r'parameter "resultsFolder" &amp; "\Perfmon"' in text or (
        r'parameter "resultsFolder" & "\Perfmon"' in text
    )
    assert r'parameter "scriptsFolder" &amp; "\Perfmon"' in text or (
        r'parameter "scriptsFolder" & "\Perfmon"' in text
    )
    assert r'"\Perfmon_" &amp; computer name' in text or (
        r'"\Perfmon_" & computer name' in text
    )
    # No capture path was changed to the new spelling.
    assert "\\PerfMon" not in text
