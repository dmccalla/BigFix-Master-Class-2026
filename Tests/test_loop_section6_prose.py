# Copyright (c) 2026 Duncan McCalla
# SPDX-License-Identifier: MIT
#
# Master Class Diagnostics Workbench
# See the LICENSE and NOTICE files in the project root for license text and attribution.

"""Client Performance wording from Design's 10-20 change list, Section 6."""

from __future__ import annotations

from datetime import datetime

import get_loop_health as loop
import pytest

SITE = "Background Evaluation of External Site: Patching Support"
ANALYSIS = "Analysis Name=Application Information (Windows) | Name=Installed Applications"
RETRIEVED = (
    "Retrieved Property: BES Relay Service Installed (actionsite.13:Evaluate Property 1)"
)
OTHER = "Fixlet relevance: Something Else"


def _rows(results: list[str]) -> list[loop.LoopOffenderSummary]:
    return [
        loop.LoopOffenderSummary(
            rank=index + 1,
            occurrences=1,
            total_client_processing_seconds=1.0,
            max_client_processing_seconds=1.0,
            avg_client_processing_seconds=1.0,
            result=result,
        )
        for index, result in enumerate(results)
    ]


@pytest.mark.parametrize(
    ("results", "expected"),
    [
        (
            [SITE] * 8 + [ANALYSIS, RETRIEVED],
            "8 of these 10 are site evaluations. 1 is an analysis property and 1 is "
            "a retrieved property. Retrieved properties include reserved properties.",
        ),
        (
            [SITE] * 7 + [ANALYSIS] * 2 + [OTHER],
            "7 of these 10 are site evaluations. 2 are analysis properties and 1 is "
            "another evaluation.",
        ),
        (
            [SITE] * 5 + [ANALYSIS] * 3 + [RETRIEVED, OTHER],
            "5 of these 10 are site evaluations. 3 are analysis properties, 1 is a "
            "retrieved property and 1 is another evaluation. Retrieved properties include reserved properties.",
        ),
        ([SITE] * 10, "10 of these 10 are site evaluations."),
        (
            [RETRIEVED],
            "1 of these 1 is a retrieved property. Retrieved properties include reserved properties.",
        ),
    ],
)
def test_top10_kind_sentence_accounts_for_every_row(
    results: list[str], expected: str
) -> None:
    assert loop.top10_kind_sentence(_rows(results)) == expected


@pytest.mark.parametrize(
    ("seconds", "expected", "absent"),
    [
        (
            9.2,
            "These are the slowest evaluations each device reported. They are "
            "ranked by average evaluation time. Each average covers only the "
            "devices whose Top 10 included that evaluation.",
            "ranked by occurrences",
        ),
        (
            0.0,
            "These are the slowest evaluations each device reported. They are "
            "ranked by occurrences.",
            "Each average covers",
        ),
    ],
)
def test_top10_lead_states_the_ranking_measure(
    monkeypatch, tmp_path, seconds: float, expected: str, absent: str
) -> None:
    from docx import Document
    from PIL import Image
    from test_loop_evaluation_frequency import _healthy_metrics

    from Lib.Design import html_charts

    def render(batch):
        for _kind, _data, path in batch:
            Image.new("RGB", (30, 10), "white").save(path)

    monkeypatch.setattr(html_charts, "render_charts", render)
    png = tmp_path / "summary.png"
    Image.new("RGB", (30, 10), "white").save(png)
    offender = loop.LoopOffenderSummary(
        rank=1,
        occurrences=3,
        total_client_processing_seconds=seconds * 3 or 3.0,
        max_client_processing_seconds=seconds or None,
        avg_client_processing_seconds=seconds,
        result=SITE,
    )
    output = tmp_path / "report.docx"
    loop.generate_word(_healthy_metrics(), png, output, loop_offenders=[offender])
    text = "\n".join(p.text for p in Document(output).paragraphs)
    assert expected in text
    assert absent not in text
    assert "averaged across the deployment" not in text


def test_generated_date_is_mm_dd_yyyy() -> None:
    stamp = datetime(2026, 10, 2, 9, 5, 7)
    assert f"{stamp:%m-%d-%Y %H:%M:%S}" == "10-02-2026 09:05:07"
    source = (loop.Path(loop.__file__)).read_text(encoding="utf-8")
    assert 'generated_at_text=f"{generated_at:%m-%d-%Y %H:%M:%S}"' in source


def test_mini_report_never_calls_the_loop_groups_bands() -> None:
    source = loop.Path(loop.__file__).read_text(encoding="utf-8")
    assert "points for its band" not in source
    assert "placed in a band" not in source
    assert "band points" not in source
    assert '["Band", "Devices / Total"' not in source


def test_excel_health_summary_calls_the_loop_groups_groups() -> None:
    source = loop.Path(loop.__file__).read_text(encoding="utf-8")
    assert '"Band": "Healthy"' not in source
    assert '"Group": "Healthy"' in source


def test_loop_graphic_has_no_source_or_scoring_prose():
    source = loop.Path(loop.__file__).read_text(encoding="utf-8")
    assert '"scoringLine":' not in source
    assert '"sourceLine":' not in source
    assert loop.LOOP_GROUP_POINTS == {
        "Healthy": 100,
        "Good": 85,
        "Warning": 67,
        "Critical": 34,
    }
