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

Found in the rerun the same day:

5. A cleanup action issued before the enable it ended up cleaning dated its
   setting commands with its own issue date. BigFix ignores a setting change
   older than the setting, so the saved-value markers stayed behind. Cleanup
   commands are now dated with the current time.
"""

from __future__ import annotations

import html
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
# The default results drive: the drive that holds the BigFix Client, or C:.
CLIENT_DRIVE = (
    'parameter "driveLetter" = "{if (exists regapp "BESClient.exe") then '
    '(name of drive of regapp "BESClient.exe") else "C:"}"'
)
SET = re.compile(rf"^\s*setting {Q}(__\w+?)_Expiration{Q}\s*=")
DELETE = re.compile(rf"^\s*setting delete {Q}(__\w+?)_Expiration{Q} on ")
CLOSE = re.compile(r"</Relevance>|&lt;/Relevance&gt;")


def _lines(path: Path) -> list[str]:
    return path.read_text(encoding="utf-8-sig").splitlines()


@pytest.mark.parametrize("task", TASKS, ids=lambda p: p.stem[-60:])
def test_each_enable_writes_its_own_capture_id(task):
    """Since the design approval of 12-22-2026 each Enable writes its ID before
    it changes a setting, with or without a scheduled reset. The ID marks an
    open capture."""
    lines = _lines(task)
    for index, line in enumerate(lines):
        match = SET.match(line)
        if not match:
            continue
        # The action ID is unique, so two enables never share a value.
        writes = [
            number
            for number, earlier in enumerate(lines[:index])
            if re.match(
                rf"^\s*setting {Q}{match[1]}_Capture_ID{Q}={Q}\{{id of action\}}{Q}",
                earlier,
            )
        ]
        assert len(writes) == 1, (task.name, index + 1)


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
    enable = next(p for p in TASKS if " -- Enable FillDB Performance Logging" in p.name)
    # Both default to the drive that holds the BigFix Client (decision of 12-23-2026).
    for path in (task, enable):
        assert CLIENT_DRIVE in path.read_text(encoding="utf-8-sig"), path.name


DATED = re.compile(
    rf"^\s*setting (?:delete )?{Q}([^\"&]+){Q}.*? on {Q}(\{{+)(.*?)\}}{Q} for client\s*$"
)
# Upload settings are not part of logging cleanup. They keep the issue date.
NOT_LOGGING = ("ArchiveManager", "UploadManager")


def _dated_commands(task):
    """(inside a generated action, setting name, braces, date expression)."""
    outer = None
    for line in task.read_text(encoding="utf-8").splitlines():
        plain = html.unescape(line).strip()
        if outer is None:
            start = re.match(r"createfile until (\S+)", plain)
            if start:
                outer = start.group(1)
        elif plain == outer:
            outer = None
        match = DATED.match(line)
        if match and not any(word in match.group(1) for word in NOT_LOGGING):
            yield outer is not None, match.group(1), match.group(2), match.group(3)


@pytest.mark.parametrize("task", TASKS, ids=lambda p: p.stem[-60:])
def test_cleanup_setting_commands_use_the_current_time(task):
    name = task.name
    cleanup_only = (
        "is Enabled" in name or "POST HEALTH CHECK ONLY" in name or "Day 4" in name
    )
    enables = (
        ("Enable" in name and "is Enabled" not in name)
        or "Day 2" in name
        or "Day 3" in name
    )
    if not (cleanup_only or enables):
        pytest.skip("not a logging task")
    wrong = []
    for generated, setting, braces, date in _dated_commands(task):
        if generated:
            # A doubled brace is left for the cleanup action to evaluate when it
            # runs. A single brace would be filled in when the enable runs.
            ok = braces == "{{" and date == "now"
        elif cleanup_only:
            ok = braces == "{" and date == "now"
        else:
            # An enable step keeps the issue date of the enable action.
            ok = "action issue date" in date
        if not ok:
            wrong.append((setting, braces + date))
    assert not wrong, wrong
