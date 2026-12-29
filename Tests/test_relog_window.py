# Copyright (c) 2026 Duncan McCalla
# SPDX-License-Identifier: MIT
#
# Master Class Diagnostics Workbench
# See the LICENSE and NOTICE files in the project root for license text and attribution.

"""Check capture times without changing manually entered dates."""

from datetime import datetime

import pytest

from Lib.Core import relog_window


@pytest.mark.parametrize(
    "day_first, start, end, expected",
    [
        (False, "25-12-2026 17:03:48", "25-12-2026 17:10:48", (12, 25)),
        (True, "12/25/2026 05:03:48 PM", "12/25/2026 05:10:48 PM", (12, 25)),
        (True, "04-05-2026 17:03:48", "04-05-2026 17:10:48", (5, 4)),
        (False, "04-05-2026 17:03:48", "04-05-2026 17:10:48", (4, 5)),
        (True, "2026-12-25 17:03:48", "2026-12-25 17:10:48", (12, 25)),
    ],
)
def test_relog_dates(monkeypatch, day_first, start, end, expected):
    monkeypatch.setattr(relog_window, "_day_first", lambda: day_first)
    assert relog_window.parse_relog_window(start, end) == (
        datetime(2026, *expected, 17, 3, 48),
        datetime(2026, *expected, 17, 10, 48),
    )


def test_window_uses_one_date_order(monkeypatch):
    monkeypatch.setattr(relog_window, "_day_first", lambda: False)
    assert relog_window.parse_relog_window(
        "12-05-2026 23:59:00", "13-05-2026 00:01:00"
    ) == (
        datetime(2026, 5, 12, 23, 59),
        datetime(2026, 5, 13, 0, 1),
    )
    assert relog_window.parse_relog_window(
        "25-12-2026 12:00:00", "12-25-2026 13:00:00"
    ) == (None, None)
    assert relog_window.parse_relog_window("", "") == (None, None)


def test_capture_window_from_query():
    from run_diagnostics import _parse_optional_datetime, detect_perfmon_window

    lines = ["Begin: 25-12-2026 17:03:48", "End: 25-12-2026 17:10:48"]
    window = detect_perfmon_window(lines)
    assert [_parse_optional_datetime(x, "Date") for x in window] == [
        "12-25-2026 17:03:48",
        "12-25-2026 17:10:48",
    ]
    assert _parse_optional_datetime("04-05-2026 12:34", "Date") == "04-05-2026 12:34"
