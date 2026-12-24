# Copyright (c) 2026 Duncan McCalla
# SPDX-License-Identifier: MIT
#
# Master Class Diagnostics Workbench
# See the LICENSE and NOTICE files in the project root for license text and attribution.

"""Task names quoted in the logging tasks match real Console titles.

Codex row 9.4 of the logging wording draft, approved on 12-22-2026.
An Enable task names the POST HEALTH CHECK ONLY task under its checkbox and the
Restore Custom task in its notes and README. Its README also names the scheduled
reset action it creates. A renamed task leaves these quotes behind unless a test
ties them together.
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


TITLES = {_title(path) for path in TASKS}
# Every task title in a repo starts with the same product prefix.
PREFIX = Counter(t.split(" -- ")[0] for t in TITLES if " -- " in t).most_common(1)[0][0]
QUOTED = re.compile(
    r'(?:"|<strong>)('
    + re.escape(PREFIX)
    + r' -- (?:POST HEALTH CHECK ONLY - |Restore Custom )[^"<>]*?\(2\.0\))(?:"|</strong>)'
)
# The title holds quoted relevance, so the match runs to the restart notice that ends it.
STATUS = re.compile(r'Check the status of the scheduled action "(.*? SERVICE\))"\.')
GENERATED = re.compile(r"<Title>(" + re.escape(PREFIX) + r" -- Reset [^<]*?)</Title>")


@pytest.mark.parametrize("task", TASKS, ids=lambda p: p.stem[-50:])
def test_quoted_task_titles_exist(task):
    for quoted in QUOTED.findall(_text(task)):
        assert quoted in TITLES, (task.name, quoted)


def test_every_logging_enable_names_its_post_and_restore_tasks():
    enables = [
        p for p in TASKS if re.search(r" -- Enable .*Logging \(2\.0\)\.bes$", p.name)
    ]
    assert enables
    for task in enables:
        description = _text(task).split("</Description>", 1)[0]
        quoted = QUOTED.findall(description)
        assert any(" -- POST HEALTH CHECK ONLY - " in q for q in quoted), task.name
        assert any(" -- Restore Custom " in q for q in quoted), task.name


@pytest.mark.parametrize("task", TASKS, ids=lambda p: p.stem[-50:])
def test_readme_names_the_scheduled_action(task):
    text = _text(task)
    generated = set(GENERATED.findall(text))
    for named in STATUS.findall(text):
        assert named in generated, (task.name, named[:120])
