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
BASELINE = {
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

    grown = {
        name: f"{BASELINE.get(name, 0)} -> {count}"
        for name, count in found.items()
        if count > BASELINE.get(name, 0)
    }

    assert not grown, (
        f"A bare exit shows Fixed. Fail with a process exit code and continue if: {grown}"
    )


def test_the_baseline_records_each_lower_count() -> None:
    found = _bare_exits()

    lower = {
        name: f"{count} -> {found.get(name, 0)}"
        for name, count in BASELINE.items()
        if found.get(name, 0) < count
    }

    assert not lower, f"Lower these counts in BASELINE: {lower}"
