# Copyright (c) 2026 Duncan McCalla
# SPDX-License-Identifier: MIT
#
# Master Class Diagnostics Workbench
# See the LICENSE and NOTICE files in the project root for license text and attribution.

"""A failure must show as Failed in the Console, with its intended exit code.

A bare ActionScript exit ends the action as Fixed, whatever its code (lab probes
3256 and 3258, 12-24-2026). A failure path must run a process that returns the
code and then fail a continue if. The Console then shows Failed with that code
(probes 3257 and 3259). Checking the exit code alone is not enough.

All migrated request helpers must check the process result immediately.
No task may use a bare failure exit. The old counts now verify coverage.

Original migration plan from December 24, 2026, retained for context:

The tasks below still end failure paths with "exit {exit code of action}". Each
such path shows Fixed with a nonzero code. The exit-code migration replaces them.
Until then no file may gain one, and a file not listed may have none. When the
migration lowers a count, lower it here too, so a fixed path cannot come back.
test_confirmation_prompts.py checks the confirmation stops in full.
"""

from __future__ import annotations

import html
import re
from collections import Counter
from pathlib import Path

from defusedxml import ElementTree as ET

# The first folder above this file that holds the task content.
TASKS = next(
    parent / "Tasks and Analyses"
    for parent in Path(__file__).resolve().parents
    if (parent / "Tasks and Analyses").is_dir()
)

# Bare exits with a code other than 0, per task file, on 12-24-2026.
MIGRATED_CALLS = {
    "BigFix Master Class -- Collect Deployment Information (2.5).bes": 188,
}

CREATEFILE = re.compile(r"^createfile until (\S+)")
# A generated action written by createfile. Its braces are doubled in the parent.
GENERATED = re.compile(
    r"<ActionScript[^>]*>(<!\[CDATA\[)?(.*?)(?:\]\]>)?</ActionScript>", re.S
)


def _bodies(text: str) -> list[str]:
    """The action script and each generated action it writes."""
    bodies = [text]
    for match in GENERATED.finditer(text):
        body = match.group(2).replace("{{", "{")
        bodies.append(body if match.group(1) else html.unescape(body))
    return bodies


def _bare_exits() -> Counter:
    """Count the ActionScript exit commands with a code other than 0, per file.
    createfile bodies are data written to disk, so their lines are skipped."""
    found: Counter = Counter()
    for path in TASKS.rglob("*.bes"):
        for node in ET.fromstring(path.read_bytes()).iter("ActionScript"):
            for body in _bodies((node.text or "").replace("\r\n", "\n")):
                until = None
                for raw in body.split("\n"):
                    line = raw.strip()
                    if until:
                        if line == until:
                            until = None
                        continue
                    if match := CREATEFILE.match(line):
                        until = match.group(1)
                    elif re.match(r"exit\b", line) and line != "exit 0":
                        found[path.name] += 1
    return found


def test_no_task_gains_a_bare_exit_on_a_failure_path() -> None:
    found = _bare_exits()

    assert not found, (
        f"A bare exit shows Fixed. Fail with a process exit code and continue if: {found}"
    )


def test_each_request_helper_checks_its_result_before_another_command() -> None:
    # Pacing and cleanup can replace the process result before the Client sees it.
    checked: Counter = Counter()
    for path in TASKS.rglob("*.bes"):
        for node in ET.fromstring(path.read_bytes()).iter("ActionScript"):
            lines = (node.text or "").splitlines()
            for i, line in enumerate(lines):
                if not line.strip().startswith("waithidden powershell.exe "):
                    continue
                if not re.search(r'-File "\{parameter "(?:di|hc)RequestHelper"\}"', line):
                    continue
                assert lines[i + 1 : i + 2] == [
                    "continue if {exit code of action = 0}"
                ], (path.name, i + 1)
                checked[path.name] += 1

    assert checked == MIGRATED_CALLS
