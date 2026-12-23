# Copyright (c) 2026 Duncan McCalla
# SPDX-License-Identifier: MIT
#
# Master Class Diagnostics Workbench
# See the LICENSE and NOTICE files in the project root for license text and attribution.

"""The FillDB capture is labelled with the dates the analyzer measured.

The report once printed the supplied collection window. That window can hold
the engagement dates, so the page claimed a capture period the log did not
cover.
"""

from __future__ import annotations

from pathlib import Path

import get_filldb_performance as filldb

SAMPLE = (
    Path(__file__).resolve().parents[1]
    / "SampleData"
    / "BigFix Master Class 2026"
    / "FillDB_Performance"
    / "FillDBPerf_analysis.csv"
)


def _stat(name: str, value: str) -> dict[str, str]:
    return {"FillDB Object": f"{name}:", "Count": value}


MEASURED = [
    _stat("FillDB start time", "2026-06-13 02:56:11-04:00"),
    _stat("FillDB end time", "2026-06-14 15:57:07-04:00"),
]


def test_measured_dates_replace_a_supplied_engagement_window():
    start, end = filldb.capture_window(MEASURED, "06-10-2026 00:00", "06-18-2026 00:00")

    assert (start, end) == ("06-13-2026 02:56", "06-14-2026 15:57")
    metadata = filldb.build_capture_metadata(start, end)
    assert filldb.filldb_title_paragraph([], metadata) == (
        "This analysis covers a FillDB capture from 06-13-2026 02:56 to 06-14-2026 15:57."
    )


def test_supplied_window_is_used_when_the_analyzer_recorded_none():
    assert filldb.capture_window([], "06-10-2026 00:00", "06-18-2026 00:00") == (
        "06-10-2026 00:00",
        "06-18-2026 00:00",
    )


def test_unreadable_analyzer_time_is_kept_as_written():
    rows = [_stat("FillDB start time", "not a time")]

    assert filldb.capture_window(rows, "", "") == ("not a time", "")


def test_sample_capture_reads_its_own_dates():
    # The shipped sample: the analyzer's own stat lines, read end to end.
    rows = filldb.parse_filldb_csv(SAMPLE)

    assert filldb.capture_window(rows, "01-01-2020 00:00", "01-02-2020 00:00") == (
        "06-13-2026 02:56",
        "06-14-2026 15:57",
    )
