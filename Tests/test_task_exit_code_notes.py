# Copyright (c) 2026 Duncan McCalla
# SPDX-License-Identifier: MIT

"""Validate the approved copy-command note in the shipped tasks."""

from pathlib import Path
from xml.etree import ElementTree as ET

import pytest

TASKS = Path(__file__).resolve().parents[1] / "Tasks and Analyses"


@pytest.mark.parametrize(
    "name, guidance",
    [
        ("Setup and Run Perfmon Counters", "missing files were optional"),
        (
            "Collect Client Performance Counter Analysis Data",
            "query_properties_console.log",
        ),
    ],
)
def test_task_troubleshooting(name, guidance):
    # Select by title so a missing paragraph cannot silently remove test coverage.
    (path,) = TASKS.rglob(f"* -- {name} (*.bes")
    item = ET.parse(path).getroot()[0]
    description = item.findtext("Description")
    help_text = description.split('id="resHelp"', 1)[1].split(
        "Version and release notes"
    )[0]
    assert guidance in help_text
    assert "uses 1 when files were copied" not in description
    if name.startswith("Setup"):
        assert "<code>xcopy</code> can return 1 when no files match." in help_text
    else:
        assert "A command can have its own exit code." in help_text
        assert (
            "1</strong></td><td>The task could not finish collecting Client performance data."
            in help_text
        )
