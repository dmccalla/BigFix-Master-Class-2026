# Copyright (c) 2026 Duncan McCalla
# SPDX-License-Identifier: MIT
#
# Master Class Diagnostics Workbench
# See the LICENSE and NOTICE files in the project root for license text and attribution.

"""Guards for defects found in the Health Check lab run of 12-21-2026.

1. A generated cleanup action stayed relevant for any later enable of FillDB
   Performance logging. It restarted FillDB a second time and left saved-value
   markers behind. Each enable now writes its own action ID to a Capture_ID
   marker and the generated action requires that ID.
2. The service helper race is covered in test_service_transition_behavior.py.
3. A dword written from a parameter must be converted to hexadecimal.
4. The FillDB Performance WARNING fixlet wrote its closing note to the server
   install drive. The enable task uses C:, so the exit code was 1.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

SITE = next(
    parent / "Tasks and Analyses"
    for parent in Path(__file__).resolve().parents
    if (parent / "Tasks and Analyses").is_dir()
)
TASKS = sorted(SITE.rglob("*.bes"))
Q = r'(?:"|&quot;)'
SET = re.compile(rf"^\s*setting {Q}(__\w+?)_Expiration{Q}\s*=")
DELETE = re.compile(rf"^\s*setting delete {Q}(__\w+?)_Expiration{Q} on ")
CLOSE = re.compile(r"</Relevance>|&lt;/Relevance&gt;")


def _lines(path: Path) -> list[str]:
    return path.read_text(encoding="utf-8-sig").splitlines()


@pytest.mark.parametrize("task", TASKS, ids=lambda p: p.stem[-60:])
def test_each_enable_writes_its_own_capture_id(task):
    lines = _lines(task)
    for index, line in enumerate(lines):
        match = SET.match(line)
        if not match:
            continue
        following = lines[index + 1]
        assert f"{match[1]}_Capture_ID" in following, (task.name, index + 1)
        # The action ID is unique, so two enables never share a value.
        assert "{id of action}" in following, (task.name, index + 1)


@pytest.mark.parametrize("task", TASKS, ids=lambda p: p.stem[-60:])
def test_generated_cleanup_action_requires_the_capture_id_of_its_enable(task):
    for index, line in enumerate(_lines(task)):
        if "_Expiration" not in line or not CLOSE.search(line):
            continue
        base = re.search(rf"{Q}(__\w+?)_Expiration{Q}", line)[1]
        pin = re.search(
            rf"\(it = {Q}\{{id of action\}}{Q}\) of settings {Q}{base}_Capture_ID{Q} of client",
            line,
        )
        assert pin, (task.name, index + 1)


@pytest.mark.parametrize("task", TASKS, ids=lambda p: p.stem[-60:])
def test_every_cleanup_that_removes_the_expiry_removes_the_capture_id(task):
    lines = _lines(task)
    for index, line in enumerate(lines):
        match = DELETE.match(line)
        if match:
            assert lines[index + 1] == line.replace("_Expiration", "_Capture_ID"), (
                task.name,
                index + 1,
            )


@pytest.mark.parametrize("task", TASKS, ids=lambda p: p.stem[-60:])
def test_registry_dword_values_from_parameters_are_written_as_hexadecimal(task):
    # dword: reads hexadecimal digits. A decimal byte count written as is
    # becomes a different number. 1024000 became 16,924,672 in the lab.
    for index, line in enumerate(_lines(task)):
        for value in re.findall(r"=dword:(\{[^\r\n]*)$", line):
            assert value.rstrip().endswith("as hexadecimal}"), (task.name, index + 1)


def test_filldb_warning_fixlet_uses_the_drive_the_enable_task_writes_to():
    task = next(
        p
        for p in TASKS
        if "FillDB Performance Logging is Enabled" in p.name
        and p.name.startswith("WARNING")
    )
    assert 'parameter "driveLetter" = "C:"' in task.read_text(encoding="utf-8-sig")
