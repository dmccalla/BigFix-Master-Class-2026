# Copyright (c) 2026 Duncan McCalla
# SPDX-License-Identifier: MIT
#
# Master Class Diagnostics Workbench
# See the LICENSE and NOTICE files in the project root for license text and attribution.

"""Deployment Information answer labels describe what their queries count.

DI-054 and DI-055 count relays that have not reported for 1 day and for
7 days. Each needs its own label, so a report table never shows two rows
with one name. DI-114 counts operators who logged in within four weeks, and
its label says so. The labels were corrected on 12-23-2026 (approved). The
queries, thresholds and scoring are unchanged.

It reads the task files only. The lab run covers a live collection.
"""

from __future__ import annotations

import re
import urllib.parse
from pathlib import Path

import pytest

SITE = next(
    parent / "Tasks and Analyses"
    for parent in Path(__file__).resolve().parents
    if (parent / "Tasks and Analyses").is_dir()
)
# Every task that runs the Deployment Information queries.
TASKS = sorted(
    p
    for p in SITE.rglob("*.bes")
    if p.name.endswith("Collect Deployment Information (2.0).bes")
    or "Day 1 - Deployment Data Collection" in p.name
)
STEP = re.compile(r"^// (DI-\d+)\s+(.*)$")
REQUEST = re.compile(r'-EncodedRelevance "([^"]+)"')


def steps(task: Path) -> dict[str, tuple[str, str]]:
    """Each DI step's comment and decoded relevance, by DI number."""
    lines = task.read_text(encoding="utf-8").splitlines()
    found: dict[str, tuple[str, str]] = {}
    for i, line in enumerate(lines):
        step = STEP.match(line)
        if not step:
            continue
        # The request line follows its comment within a few lines.
        for nxt in lines[i + 1 : i + 4]:
            request = REQUEST.search(nxt)
            if request:
                relevance = urllib.parse.unquote(request.group(1))
                found[step.group(1)] = (step.group(2).strip(), relevance)
                break
    return found


def label(relevance: str) -> str:
    """The answer label: the quoted text in front of the first colon."""
    match = re.match(r'"([^"]+?):\s*"', relevance)
    assert match, relevance[:80]
    return match.group(1)


def minutes(relevance: str) -> int:
    """The one report-time threshold in a relay query, in minutes."""
    found = re.findall(r"\(now - \((\d+) \* minute\)\)", relevance)
    assert len(found) == 1, relevance
    return int(found[0])


@pytest.fixture(params=TASKS, ids=lambda p: p.name)
def task_steps(request) -> dict[str, tuple[str, str]]:
    return steps(request.param)


def test_the_deployment_information_tasks_are_found():
    assert TASKS


def test_relays_not_reported_for_one_day_and_for_seven_days_have_their_own_labels(
    task_steps,
):
    one_day = task_steps["DI-054"][1]
    seven_days = task_steps["DI-055"][1]
    # The queries stay as they were.
    for relevance in (one_day, seven_days):
        assert "(last report time of it < (now - (" in relevance
        assert "relay server flag of it" in relevance
    assert minutes(one_day) == 1440
    assert minutes(seven_days) == 10080
    # Each label names its own threshold.
    assert label(one_day) == (
        "Number of relays that have not reported within the last 1 day"
    )
    assert label(seven_days) == (
        "Number of relays that have not reported within the last 7 days"
    )
    assert task_steps["DI-054"][0].endswith("within the last 1 day")
    assert task_steps["DI-055"][0].endswith("within the last 7 days")


def test_the_four_week_operator_label_says_logged_in_within_four_weeks(task_steps):
    comment, relevance = task_steps["DI-114"]
    # The query counts operators whose last login is less than four weeks old.
    assert (
        "number of bes users whose (exists last login time of it AND "
        "(now - last login time of it < 4 * week))" in relevance
    )
    assert label(relevance) == "Number of Operators Logged In Within Four Weeks"
    assert "Not Logged" not in relevance
    # One task ends the comment with a period. The words are what matter.
    assert comment.rstrip(".") == (
        "Number of operators who logged in within the last 4 weeks"
    )
