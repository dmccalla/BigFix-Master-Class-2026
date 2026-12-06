# Copyright (c) 2026 Duncan McCalla
# SPDX-License-Identifier: MIT
#
# Master Class Diagnostics Workbench
# See the LICENSE and NOTICE files in the project root for license text and attribution.

"""The guide checks in Build/check_guides.py, and the guide they read.

The first tests run the checks on the shipped guide, so a broken reference,
a link to Markdown or a broken page fails the suite. The page
tests read the exported PDF and need pypdfium2 from the validation group. They
are skipped without it. The last tests prove each rule on a small input.
"""

from __future__ import annotations

import pytest

from Build import check_guides as checks

NUMBERED_GUIDES = list(checks.NUMBERED_GUIDES)
ALL_GUIDES = list(checks.GUIDES)


def _report(findings) -> str:
    return "\n".join(str(finding) for finding in findings)


# ------------------------------------------------------------------ the guides
@pytest.mark.parametrize("guide", NUMBERED_GUIDES)
def test_named_cross_references_match_their_headings(guide: str) -> None:
    findings = checks.named_reference_findings(guide)
    assert not findings, _report(findings)


@pytest.mark.parametrize("guide", ALL_GUIDES)
def test_guides_do_not_link_to_markdown_or_repository_pages(guide: str) -> None:
    findings = checks.link_findings(guide)
    assert not findings, _report(findings)


@pytest.fixture(scope="module")
def pdfium():
    return pytest.importorskip(
        "pypdfium2",
        reason=(
            "The guide page checks need pypdfium2. "
            "Run uv sync --locked --group validation from the repo root."
        ),
    )


@pytest.mark.parametrize("guide", NUMBERED_GUIDES)
def test_contents_show_the_page_each_heading_is_on(guide: str, pdfium) -> None:
    findings = checks.contents_findings(guide, pdfium)
    assert not findings, _report(findings)


@pytest.mark.parametrize("guide", NUMBERED_GUIDES)
def test_pages_keep_clear_of_the_footer_and_are_filled(guide: str, pdfium) -> None:
    findings = checks.footer_and_fill_findings(guide, pdfium)
    assert not findings, _report(findings)


# ------------------------------------------------------------------ the rules
def test_reference_rule_catches_a_changed_capital_and_a_renamed_heading() -> None:
    headings = {"2.3": "If setup fails", "9.1": "Fast Update findings and scoring"}
    body = [
        "See 2.3 If Setup Fails to switch your installation.",
        "See 2.3 If setup fails.",
        "See 2.3.",
        "See 9.1 for Fast Update on a completed assessment.",
        "Use 9.1 Quick Update when the run is ready.",
        "Release 2.3 Fast Track and delivery.",
        "Install Python 2.3.1 or newer.",
    ]
    problems = checks.reference_problems(body, headings)
    assert [written for written, _ in problems] == [
        "2.3 If Setup Fails",
        "9.1 Quick Update when the run",
    ]
    assert problems[0][1] == "the heading is '2.3 If setup fails'"


def test_reference_rule_checks_the_other_guide_when_it_is_named() -> None:
    own = {"7.3": "Server Capacity"}
    other = {"User Guide": {"7.3": "Operational Findings"}}
    body = [
        "See User Guide 7.3 Operational findings.",
        "See User Guide 7.3 Operational Findings.",
        "See 7.3 Server Capacity.",
    ]
    problems = checks.reference_problems(body, own, other)
    assert [written for written, _ in problems] == ["7.3 Operational findings"]


def test_link_rule_catches_markdown_and_repository_files() -> None:
    targets = [
        "https://docs.astral.sh/uv/getting-started/installation/",
        "https://www.python.org/downloads/",
        "https://code.example.com/team/project",
        "https://code.example.com/team/project/issues",
        "https://code.example.com/team/project/blob/main/Docs/Standards.md",
        "https://example.com/Docs/README.MD#setup",
        "https://code.example.com/team/project/tree/main/Docs",
    ]
    assert checks.link_problems(targets) == targets[4:]
    assert checks.link_problems(list(checks.ALLOWED_LINKS)) == []


def _page(*bands: tuple[int, int], height: int = 792) -> list[bool]:
    rows = [False] * height
    for first, last in bands:
        for row in range(first, last + 1):
            rows[row] = True
    return rows


def test_footer_rule_passes_a_sound_page_and_reports_its_fill() -> None:
    problem, fill = checks.layout_problems(_page((72, 600), (740, 745)))
    assert problem is None
    assert fill == pytest.approx(601 / 740)


def test_footer_rule_catches_text_close_to_the_footer() -> None:
    problem, _ = checks.layout_problems(_page((72, 732), (740, 745)))
    assert problem == "body text is 7 pt above the footer, the least is 10 pt"


def test_footer_rule_catches_text_that_runs_into_the_footer() -> None:
    lines = [(row, row + 9) for row in range(600, 740, 12)]
    problem, _ = checks.layout_problems(_page((72, 590), *lines, (740, 745)))
    assert problem == "body text runs into the footer"


def test_footer_rule_skips_a_page_without_a_footer() -> None:
    assert checks.layout_problems(_page((72, 500))) == (None, None)
    assert checks.layout_problems(_page()) == (None, None)


def test_contents_rule_compares_the_printed_number_with_the_page() -> None:
    line = "2.3 Disk space ............................ 13"
    assert checks.contents_problem(line, 13) is None
    assert checks.contents_problem(line, 14) == (
        "'2.3 Disk space' shows page 13, the heading is on page 14"
    )
    assert checks.contents_problem("Fast Track: Consultant Checklist", 4) is None
