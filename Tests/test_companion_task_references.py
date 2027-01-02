# Copyright (c) 2026 Duncan McCalla
# SPDX-License-Identifier: MIT
#
# Master Class Diagnostics Workbench
# See the LICENSE and NOTICE files in the project root for license text and attribution.

"""Task names quoted in the logging tasks match real Console titles.

Check quoted task names and the scheduled restore titles
against the tasks that create them.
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
    + r' -- (?:POST HEALTH CHECK ONLY - |Restore Custom )[^"<>]*?\(2\.5\))(?:"|</strong>)'
)
# The title holds quoted relevance, so the match runs to the restart notice that ends it.
STATUS = re.compile(r'Check the status of the scheduled action "(.*? SERVICE\))"\.')
GENERATED = re.compile(r"<Title>(" + re.escape(PREFIX) + r" -- Restore [^<]*?)</Title>")


@pytest.mark.parametrize("task", TASKS, ids=lambda p: p.stem[-50:])
def test_quoted_task_titles_exist(task):
    for quoted in QUOTED.findall(_text(task)):
        assert quoted in TITLES, (task.name, quoted)


def test_every_logging_enable_names_its_post_task_and_schedules_its_own_restore():
    enables = [
        p for p in TASKS if re.search(r" -- Enable .*Logging \(2\.5\)\.bes$", p.name)
    ]
    assert enables
    for task in enables:
        text = _text(task)
        description = text.split("</Description>", 1)[0]
        service = _title(task).split(" -- Enable ", 1)[1].split(" Logging (", 1)[0]
        scheduled_service = {
            "MCP Server File": "MCP Server",
            "Web Reports Debug": "Web Reports",
        }.get(service, service)
        manual_service = scheduled_service.removesuffix(" Verbose")
        if manual_service != "FillDB Debug":
            manual_service = manual_service.removesuffix(" Debug")
        expected = (
            f"{PREFIX} -- POST HEALTH CHECK ONLY - Reset {manual_service} "
            "Logging to Factory Defaults (2.5)"
        )
        assert expected in QUOTED.findall(description), task.name
        assert "Do Not Automatically Restore Logging Settings" in description, task.name
        assert "restore the original logging settings manually" in description, task.name
        generated = GENERATED.findall(text)
        assert len(generated) == 1, task.name
        assert generated[0].startswith(
            f"{PREFIX} -- Restore {scheduled_service} Logging on "
        ), task.name


@pytest.mark.parametrize("task", TASKS, ids=lambda p: p.stem[-50:])
def test_readme_names_the_scheduled_action(task):
    text = _text(task)
    generated = set(GENERATED.findall(text))
    for named in STATUS.findall(text):
        assert named in generated, (task.name, named[:120])
