# Copyright (c) 2026 Duncan McCalla
# SPDX-License-Identifier: MIT
#
# Master Class Diagnostics Workbench
# See the LICENSE and NOTICE files in the project root for license text and attribution.

"""Every task builds its Results folder from one driveLetter parameter.

Decision of 12-23-2026: driveLetter is a plain parameter near the top of each
task. Its default is the drive that holds the BigFix Client, with C: as the
fallback. A consultant can change it to keep the results on another drive.
Every Results path in the task is built from it. Nothing else picks the drive:
not a literal drive letter and not the drive of another BigFix component.

A generated action is the reset action a task writes for later. It cannot read
the parameters of the task that wrote it, so a generated action that uses
driveLetter must set its own copy.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from defusedxml import ElementTree as ET

SITE = next(
    parent / "Tasks and Analyses"
    for parent in Path(__file__).resolve().parents
    if (parent / "Tasks and Analyses").is_dir()
)
ROOT = "BigFix_Master_Class"
CLIENT_DRIVE = (
    'parameter "driveLetter" = "{if (exists regapp "BESClient.exe") then '
    '(name of drive of regapp "BESClient.exe") else "C:"}"'
)
DEFINITION = re.compile(r'^parameter "driveLetter"\s*=')
# A drive spelled out in front of the Results folder, with either slash.
NAMED_DRIVE = re.compile(r"[A-Za-z]:[\\/]+" + ROOT + r"[\\/]")
# The forms that build the Results folder from the parameter.
FROM_PARAMETER = re.compile(
    r'(parameter "driveLetter" (?:&|&amp;|&amp;amp;) "|\{parameter "driveLetter"\})[\\/]'
    + ROOT
    + r"[\\/]"
)
TASKS = sorted(SITE.rglob("*.bes"))


def _scripts(path: Path) -> list[str]:
    """The action scripts of a task with the XML escaping of the file removed."""
    root = ET.parse(path).getroot()
    return [(node.text or "").replace("\r\n", "\n") for node in root.iter("ActionScript")]


def _code_lines(script: str):
    """Yield (line number, text, generated) for each line that is not a comment.

    generated is True inside a createfile block. Those lines are the text of a file
    the task writes, such as a generated action or a PowerShell script.
    """
    marker = None
    for number, line in enumerate(script.split("\n"), 1):
        text = line.strip()
        if marker:
            if text == marker:
                marker = None
                continue
            if not text.startswith(("//", "#")):
                yield number, text, True
            continue
        if match := re.match(r"createfile until (\S+)", text):
            marker = match.group(1)
            continue
        if text and not text.startswith("//"):
            yield number, text, False


USERS = [
    path
    for path in TASKS
    if any(
        f"\\{ROOT}\\" in s or f"/{ROOT}/" in s or 'parameter "driveLetter"' in s
        for s in _scripts(path)
    )
]


def test_tasks_found():
    assert len(USERS) >= 5


@pytest.mark.parametrize("task", USERS, ids=lambda p: p.stem)
def test_driveletter_is_set_once_before_every_use(task):
    """One definition, the Client drive default, in a block that encloses every use.

    Day 4 broke this rule: it set driveLetter inside its Client Performance block, so
    the other sections could not use it. A use in generated text counts when the task
    substitutes its own value there, as in {parameter "driveLetter"}.
    """
    parent_use = re.compile(r'(?<!\{)\{parameter "driveLetter"\}')
    for script in _scripts(task):
        stack: list[int] = []
        opened = 0
        definitions, uses = [], []
        for number, text, generated in _code_lines(script):
            if generated:
                if parent_use.search(text):
                    uses.append((number, tuple(stack)))
                continue
            # The condition of an if, elseif or else line belongs to the block outside it.
            if text == "else" or text.startswith("elseif {") or text == "endif":
                stack.pop()
            path = tuple(stack)
            if DEFINITION.match(text):
                definitions.append((number, path, text))
            elif 'parameter "driveLetter"' in text:
                uses.append((number, path))
            if text.startswith(("if {", "elseif {")) or text == "else":
                opened += 1
                stack.append(opened)
        if not definitions and not uses:
            continue
        assert len(definitions) == 1, f"driveLetter is set {len(definitions)} times"
        number, path, text = definitions[0]
        assert text == CLIENT_DRIVE
        for use, use_path in uses:
            assert use > number, (
                f"line {use} uses driveLetter before line {number} sets it"
            )
            assert use_path[: len(path)] == path, (
                f"line {use} is outside the block that sets driveLetter"
            )


@pytest.mark.parametrize("task", TASKS, ids=lambda p: p.stem)
def test_no_results_path_names_a_drive(task):
    root = ET.parse(task).getroot()
    relevance = " ".join(node.text or "" for node in root.iter("Relevance"))
    assert not NAMED_DRIVE.search(relevance), (
        "relevance cannot read driveLetter, so it must not name a drive"
    )
    for script in _scripts(task):
        named = [
            text[:120] for _, text, _ in _code_lines(script) if NAMED_DRIVE.search(text)
        ]
        assert not named, named


@pytest.mark.parametrize("task", USERS, ids=lambda p: p.stem)
def test_every_results_path_starts_from_driveletter(task):
    for script in _scripts(task):
        for number, text, _ in _code_lines(script):
            for match in re.finditer(r"[\\/]" + ROOT + r"[\\/]", text):
                head = text[: match.end()]
                assert FROM_PARAMETER.search(head[-60:]), f"line {number}: {text[:120]}"


@pytest.mark.parametrize("task", USERS, ids=lambda p: p.stem)
def test_generated_action_sets_its_own_driveletter(task):
    """A reset action written by a task carries the value of the task that wrote it."""
    for script in _scripts(task):
        blocks = re.findall(
            r"createfile until (\S+)\n(.*?)\n\s*\1\s*(?:\n|$)", script, re.S
        )
        for _, body in blocks:
            if "<ActionScript" not in body:
                continue
            uses = re.search(r'\{\{[^\n]*parameter "driveLetter"', body)
            if uses:
                copy = 'parameter "driveLetter" = "{parameter "driveLetter"}"'
                assert copy in body, (
                    "the generated action uses driveLetter but never sets it"
                )
