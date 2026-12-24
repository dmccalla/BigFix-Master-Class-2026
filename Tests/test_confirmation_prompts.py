# Copyright (c) 2026 Duncan McCalla
# SPDX-License-Identifier: MIT
#
# Master Class Diagnostics Workbench
# See the LICENSE and NOTICE files in the project root for license text and attribution.

"""Every confirmation prompt in the collection tasks accepts only Y or y.

The tasks ask the operator to confirm before they change logging or restart a
service. Any other answer must fail the action with exit code -1, "Operator
confirmation not received", before anything changes. That includes N, a blank
answer and an unexpected one (Health Check rule of 12-24-2026).

The Console status matters as much as the code. A bare ActionScript exit ends
the action as Fixed, whatever its code (lab probes 3256 and 3258, 12-24-2026).
So the stop runs a process that returns the code, and a continue if then fails
the action. The Console shows Failed with that code (probes 3257 and 3259). On
Linux the client reports a process exit of 255 as -1.

Day 4 shares one prompt across its reset sections. A run that resets nothing
needs no restart, so it must still finish whatever the answer.

These tests walk each action script statically. They follow every branch whose
condition does not depend on the answer, so a check that some path skips fails.
A path that reaches a bare exit counts as Fixed. A path stopped by a failed
continue if after a known process code counts as Failed with that code.
The same file runs in the Platform, TA and MC repos.
"""

from __future__ import annotations

import html
import re
from pathlib import Path

import pytest
from defusedxml import ElementTree as ET

# The first folder above this file that holds the task content. The Platform
# repo keeps its tests one folder deeper than TA and MC do.
TASKS = next(
    parent / "Tasks and Analyses"
    for parent in Path(__file__).resolve().parents
    if (parent / "Tasks and Analyses").is_dir()
)

CONFIRMED = ("Y", "y")
# A blank answer is possible when the operator clears the default.
UNCONFIRMED = ("N", "n", "", "yes", "x")

PROMPT = re.compile(r'^action parameter query "(restart|confirmRestart)"')
# A parameter that holds the lowercase answer, such as "res" or "proceed".
DERIVED = re.compile(
    r'^parameter "(\w+)"\s*=\s*"\{parameter "(?:restart|confirmRestart)" of action '
    r'as string as lowercase\}"$'
)
DIRECT_CHECK = re.compile(
    r'^\(?parameter "(?:restart|confirmRestart)" of action(?: as string)? as lowercase\)?'
    r' (=|!=) "y"$'
)
DERIVED_CHECK = re.compile(r'^\(parameter "(\w+)"\) (is not|is|!=|=) "([yn])"$')
DAY4_RESET_GATE = '((parameter "reset'
CREATEFILE = re.compile(r"^createfile until (\S+)")
# A generated action written by createfile. Its braces are doubled in the parent.
GENERATED = re.compile(
    r"<ActionScript[^>]*>(<!\[CDATA\[)?(.*?)(?:\]\]>)?</ActionScript>", re.S
)

# Lines that neither change logging nor control a service.
NEUTRAL = (
    "parameter ",
    "action parameter query ",
    "action uses ",
    "delete __createfile",
)
RUN = re.compile(r"^(?:wait|waithidden|run|runhidden|rundetached)\s")
SERVICE_CONTROL = re.compile(
    r"\$Target='(?:Stopped|Running)'|Restart-Service|Stop-Service|Start-Service"
    r"|net (?:stop|start)|systemctl|/etc/init\.d/",
    re.I,
)
# The failure notes that the tasks write before they stop with an exit code.
FAILURE_LOG = "ServiceTransitions.log"
# The process that sets the code of a failed confirmation, on Windows or Linux.
STOP_PROCESS = re.compile(
    r'^(?:waithidden cmd\.exe /C exit (-?\d+)|wait /bin/sh -c "exit (\d+)")$'
)
EXIT_CODE_CHECK = "exit code of action = 0"
# Possible codes of the last process. None stands for a code the walk cannot know.
UNKNOWN = frozenset({None})


def _conditions(text: str) -> str:
    return text[text.index("{") + 1 : text.rindex("}")].strip()


def _parse(lines: list[str]) -> list:
    """Return the statements of a script as nested lists.

    A command is ("cmd", text). An if is ("if", branches, else_body), where
    branches is a list of (condition, body). createfile bodies are data, so they
    are skipped and the createfile line counts as a command.
    """
    root: list = []
    bodies: list[list] = [root]
    nodes: list[tuple] = []
    until = None
    for raw in lines:
        text = raw.strip()
        if until:
            if text == until:
                until = None
            continue
        if not text or text.startswith("//"):
            continue
        if match := CREATEFILE.match(text):
            until = match.group(1)
            bodies[-1].append(("cmd", text))
        elif text.startswith("if {"):
            node = ("if", [(_conditions(text), [])], [None])
            bodies[-1].append(node)
            nodes.append(node)
            bodies.append(node[1][0][1])
        elif text.startswith("elseif {"):
            bodies.pop()
            node = nodes[-1]
            node[1].append((_conditions(text), []))
            bodies.append(node[1][-1][1])
        elif text == "else":
            bodies.pop()
            node = nodes[-1]
            node[2][0] = []
            bodies.append(node[2][0])
        elif text == "endif":
            bodies.pop()
            nodes.pop()
        else:
            bodies[-1].append(("cmd", text))
    assert until is None, f"createfile until {until} never ends"
    assert not nodes, "an if has no endif"
    return root


class Walk:
    """Follow every branch the answer allows and record what can happen."""

    def __init__(self, answer: str, derived: set[str], gates: bool | None = None):
        self.answer = answer.lower()
        self.derived = derived
        # None follows both sides of a Day 4 reset gate. True or False fixes it.
        self.gates = gates
        self.changes: list[str] = []
        # Codes of bare exits reached. The Console shows each as Fixed.
        self.exits: set[str] = set()
        # Codes of failed continue if checks reached. The Console shows each as Failed.
        self.failures: set[str] = set()

    def value(self, condition: str) -> bool | None:
        """True or False when the answer decides the condition, otherwise None."""
        if match := DIRECT_CHECK.fullmatch(condition):
            return (self.answer == "y") == (match.group(1) == "=")
        match = DERIVED_CHECK.fullmatch(condition)
        if match and match.group(1) in self.derived:
            same = self.answer == match.group(3)
            return same if match.group(2) in ("is", "=") else not same
        if condition.startswith(DAY4_RESET_GATE):
            return self.gates
        return None

    def command(self, text: str, codes: frozenset) -> frozenset | None:
        """Record one command. Return the possible codes of the last process
        afterwards, or None when the script stops there."""
        if text.startswith("exit "):
            self.exits.add(text.split()[1])
            return None
        if text.startswith("continue if "):
            condition = _conditions(text)
            if condition == EXIT_CODE_CHECK:
                # A known nonzero code fails the action here. An unknown code may not.
                self.failures |= {str(c) for c in codes if c not in (None, 0)}
                return frozenset(c for c in codes if c in (None, 0)) or None
            return None if self.value(condition) is False else codes
        if match := STOP_PROCESS.match(text):
            code = int(match.group(1) or match.group(2))
            # The client reports a Linux process exit of 255 as -1 (probe 3259).
            return frozenset({-1 if code == 255 else code})
        if text.startswith(NEUTRAL):
            return codes
        if RUN.match(text) and FAILURE_LOG in text and not SERVICE_CONTROL.search(text):
            return UNKNOWN
        self.changes.append(text[:120])
        return UNKNOWN if RUN.match(text) else codes

    def run(self, body: list, codes: frozenset = UNKNOWN) -> frozenset | None:
        """Walk a body. Return the possible codes of the last process at its end,
        or None when the end cannot be reached."""
        for node in body:
            if node[0] == "cmd":
                codes = self.command(node[1], codes)
                if codes is None:
                    return None
                continue
            _, branches, (else_body,) = node
            ends: set = set()
            reaches_end = False
            # True while every earlier condition in this if can be false.
            open_path = True
            for condition, branch in branches:
                value = self.value(condition)
                if value is not False:
                    end = self.run(branch, codes)
                    if end is not None:
                        ends |= end
                        reaches_end = True
                if value is True:
                    open_path = False
                    break
            if open_path:
                end = codes if else_body is None else self.run(else_body, codes)
                if end is not None:
                    ends |= end
                    reaches_end = True
            if not reaches_end:
                return None
            codes = frozenset(ends)
        return codes


def _scripts() -> list[tuple[str, list[str]]]:
    """Return (label, lines) for each action script and each generated action."""
    found = []
    for path in sorted(TASKS.rglob("*.bes")):
        root = ET.fromstring(path.read_bytes())
        for number, node in enumerate(root.iter("ActionScript"), 1):
            text = (node.text or "").replace("\r\n", "\n")
            found.append((f"{path.name} action {number}", text.split("\n")))
            for count, match in enumerate(GENERATED.finditer(text), 1):
                body = match.group(2).replace("{{", "{")
                if not match.group(1):
                    body = html.unescape(body)
                found.append(
                    (f"{path.name} action {number} generated {count}", body.split("\n"))
                )
    return found


def _prompted() -> list[tuple[str, list, set[str], bool]]:
    """Scripts with a confirmation prompt, parsed, with the answer parameters."""
    prompted = []
    for label, lines in _scripts():
        tree = _parse(lines)
        top = [node[1] for node in tree if node[0] == "cmd"]
        if not any(PROMPT.match(text) for text in top):
            continue
        derived = {m.group(1) for line in lines if (m := DERIVED.match(line.strip()))}
        day4 = any(
            node[0] == "if" and node[1][0][0].startswith(DAY4_RESET_GATE) for node in tree
        )
        prompted.append((label, tree, derived, day4))
    return prompted


PROMPTED = _prompted()
SINGLE = [item for item in PROMPTED if not item[3]]
DAY4 = [item for item in PROMPTED if item[3]]


def test_every_prompt_is_checked_by_these_tests() -> None:
    """A prompt the parser misses would pass every other test unseen."""
    in_files = 0
    for path in TASKS.rglob("*.bes"):
        text = path.read_text(encoding="utf-8")
        in_files += len(
            re.findall(r'action parameter query "(?:restart|confirmRestart)"', text)
        )
    assert in_files == len(PROMPTED)
    assert PROMPTED


@pytest.mark.parametrize("answer", UNCONFIRMED)
@pytest.mark.parametrize(
    ("label", "tree", "derived"),
    [item[:3] for item in SINGLE],
    ids=[item[0] for item in SINGLE],
)
def test_unconfirmed_answer_changes_nothing_and_fails_with_minus_one(
    label: str, tree: list, derived: set[str], answer: str
) -> None:
    walk = Walk(answer, derived)

    end = walk.run(tree)

    assert walk.changes == [], f"{label} can change {walk.changes[0]!r}"
    assert end is None, f"{label} can finish without a Y"
    # A bare exit would show Fixed. Only a failed check after the -1 process may stop it.
    assert walk.exits == set(), f"{label} can end as Fixed with {walk.exits}"
    assert walk.failures == {"-1"}, f"{label} fails with {walk.failures}"


@pytest.mark.parametrize("answer", CONFIRMED)
@pytest.mark.parametrize(
    ("label", "tree", "derived"),
    [item[:3] for item in SINGLE],
    ids=[item[0] for item in SINGLE],
)
def test_y_or_lowercase_y_reaches_the_work(
    label: str, tree: list, derived: set[str], answer: str
) -> None:
    walk = Walk(answer, derived)

    walk.run(tree)

    assert walk.changes, f"{label} does nothing after {answer!r}"
    assert "-1" not in walk.failures, f"{label} fails with -1 after {answer!r}"


def _reset_sections(tree: list) -> list[tuple[str, list]]:
    return [
        (node[1][0][0], node[1][0][1])
        for node in tree
        if node[0] == "if" and node[1][0][0].startswith(DAY4_RESET_GATE)
    ]


@pytest.mark.parametrize(
    ("label", "tree", "derived"),
    [item[:3] for item in DAY4],
    ids=[item[0] for item in DAY4],
)
def test_day4_checks_the_shared_prompt_in_every_reset_section(
    label: str, tree: list, derived: set[str]
) -> None:
    sections = _reset_sections(tree)
    assert len(sections) >= 8, f"{label} has {len(sections)} reset sections"

    for gate, body in sections:
        name = re.match(r'\(\(parameter "(\w+)"', gate).group(1)
        for answer in UNCONFIRMED:
            walk = Walk(answer, derived)
            end = walk.run(body)
            assert walk.changes == [], f"{name} can change {walk.changes[0]!r}"
            assert end is None, f"{name} can continue after {answer!r}"
            assert walk.exits == set(), f"{name} can end as Fixed with {walk.exits}"
            assert walk.failures == {"-1"}, f"{name} fails with {walk.failures}"
        for answer in CONFIRMED:
            walk = Walk(answer, derived)
            walk.run(body)
            assert walk.changes, f"{name} does nothing after {answer!r}"


@pytest.mark.parametrize("answer", CONFIRMED + UNCONFIRMED)
@pytest.mark.parametrize(
    ("label", "tree", "derived"),
    [item[:3] for item in DAY4],
    ids=[item[0] for item in DAY4],
)
def test_day4_without_a_reset_finishes_whatever_the_answer(
    label: str, tree: list, derived: set[str], answer: str
) -> None:
    walk = Walk(answer, derived, gates=False)

    assert walk.run(tree) is not None, f"{label} cannot finish a run that resets nothing"
    assert "-1" not in walk.failures


@pytest.mark.parametrize("answer", UNCONFIRMED)
@pytest.mark.parametrize(
    ("label", "tree", "derived"),
    [item[:3] for item in DAY4],
    ids=[item[0] for item in DAY4],
)
def test_day4_with_a_reset_and_no_y_never_finishes(
    label: str, tree: list, derived: set[str], answer: str
) -> None:
    walk = Walk(answer, derived, gates=True)

    assert walk.run(tree) is None
    assert "-1" in walk.failures


def test_the_old_confirmation_forms_are_gone() -> None:
    """The old forms let some answers through, failed without -1, or exited with
    -1 and so showed Fixed."""
    old = re.compile(
        r'elseif \{\(parameter "\w+"\) is "n"\}'
        r'|continue if \{+parameter "(?:restart|confirmRestart)" of action'
        r"|^[ \t]*exit -1[ \t]*$",
        re.M,
    )
    for path in TASKS.rglob("*.bes"):
        assert not old.search(path.read_text(encoding="utf-8")), path.name
