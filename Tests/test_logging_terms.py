# Copyright (c) 2026 Duncan McCalla
# SPDX-License-Identifier: MIT
#
# Master Class Diagnostics Workbench
# See the LICENSE and NOTICE files in the project root for license text and attribution.

"""The logging tasks use the four terms approved on 12-22-2026.

- Enable saves the original settings and starts diagnostic logging.
- Reset applies factory defaults. The scheduled reset, Day 4 and the POST
  HEALTH CHECK ONLY task reset.
- Restore Custom writes the saved customer settings back, on request.
- Disable switches one feature off, such as log rotation.

Codex row 9.3 of the wording draft asked for this check. A scheduled reset title
must name the product, the logging, factory defaults, the computer, the local
time with its UTC offset and the service restart.
"""

from __future__ import annotations

import html
import re
from collections import Counter
from pathlib import Path

import pytest

SITE = next(
    parent / "Tasks and Analyses"
    for parent in Path(__file__).resolve().parents
    if (parent / "Tasks and Analyses").is_dir()
)
TASKS = sorted(SITE.rglob("*.bes"))


def _text(path: Path) -> str:
    """The task with the escaping of a non-CDATA file and its generated actions removed."""
    text = path.read_text(encoding="utf-8-sig")
    for _ in range(2):
        if "&lt;" in text or "&amp;" in text:
            text = html.unescape(text)
    return text


def _title(path: Path) -> str:
    match = re.search(r"<Title>(.*?)</Title>", path.read_text(encoding="utf-8-sig"))
    assert match, path.name
    return html.unescape(match[1])


TITLES = {path: _title(path) for path in TASKS}
# Every task title in a repo starts with the same product prefix.
PREFIX = Counter(t.split(" -- ")[0] for t in TITLES.values() if " -- " in t).most_common(
    1
)[0][0]
ENABLES = [
    p for p, t in TITLES.items() if re.search(r" -- Enable .*Logging \(2\.0\)$", t)
]
POSTS = [
    p
    for p, t in TITLES.items()
    if " -- POST HEALTH CHECK ONLY - " in t and "Logging" in t
]
RESTORES = [p for p, t in TITLES.items() if " -- Restore Custom " in t]
COMBINED = [
    p
    for p in TASKS
    if p.parent.name == "Combined" and re.search(r" -- Day [234] - ", p.name)
]

GENERATED = re.compile(r"<Title>(" + re.escape(PREFIX) + r" -- [^<]*?)</Title>")
RESET_TITLE = re.compile(
    re.escape(PREFIX)
    + r" -- Reset (?P<what>[A-Za-z ]+?Logging) to Factory Defaults on \{computer name\} at "
    + r"\{.*\(local time zone as string\)\) of \(now \+ \(parameter \"\w+\" as integer \* hour\)\)\}"
    + r" \((?:WILL|MAY) RESTART (?P<svc>[A-Z ]+) SERVICE\)"
)


def test_the_logging_tasks_exist():
    assert ENABLES and POSTS and RESTORES
    assert len(POSTS) == len(RESTORES) == len(ENABLES)


@pytest.mark.parametrize("task", ENABLES + COMBINED, ids=lambda p: p.stem[-50:])
def test_scheduled_reset_titles(task):
    text = _text(task)
    generated = [t for t in GENERATED.findall(text) if t != TITLES[task]]
    resets = [t for t in generated if " -- Reset " in t]
    if task in ENABLES:
        assert len(resets) == 1, (task.name, generated)
    for title in resets:
        assert RESET_TITLE.fullmatch(title), title
    # An action this release creates never uses the earlier "Disable" title.
    assert not [t for t in generated if " -- Disable " in t], task.name


@pytest.mark.parametrize("task", POSTS, ids=lambda p: p.stem[-50:])
def test_post_titles(task):
    title = TITLES[task]
    assert re.fullmatch(
        re.escape(PREFIX)
        + r" -- POST HEALTH CHECK ONLY - Reset [A-Za-z ]+ Logging to Factory Defaults \(2\.0\)",
        title,
    )
    assert "WARNING" not in title


@pytest.mark.parametrize("task", RESTORES, ids=lambda p: p.stem[-50:])
def test_restore_titles(task):
    assert re.fullmatch(
        re.escape(PREFIX) + r" -- Restore Custom [A-Za-z ]+ Settings \(2\.0\)",
        TITLES[task],
    )


@pytest.mark.parametrize("task", ENABLES, ids=lambda p: p.stem[-50:])
def test_enable_checkbox_label(task):
    text = _text(task)
    assert "Do Not Automatically Reset Logging to Factory Defaults" in text
    assert "Do Not Automatically Disable Logging" not in text


def test_day4_reset_labels():
    day4 = [p for p in COMBINED if " -- Day 4 - " in p.name]
    if not day4:
        pytest.skip("This repo has no Day 4 task.")
    labels = re.findall(
        r"<LABEL class=mtitle for=\w+>([^<]*)</LABEL>",
        day4[0].read_text(encoding="utf-8-sig"),
    )
    resets = [label for label in labels if label.startswith("Reset ")]
    assert len(resets) == 8, labels
    for label in resets:
        assert label.endswith(" logging to factory defaults"), label
    assert not [label for label in labels if label.startswith("Disable ")], labels
