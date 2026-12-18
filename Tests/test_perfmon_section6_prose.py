# Copyright (c) 2026 Duncan McCalla
# SPDX-License-Identifier: MIT
#
# Master Class Diagnostics Workbench
# See the LICENSE and NOTICE files in the project root for license text and attribution.

"""PerfMon wording from Design's 10-20 change list, Section 6, in the forms
approved in PerfMon_FillDB_Prose_Variants_2026-10-20.md.

The observation sentences were reworded on 12-17-2026 for the two-number
rule. Each sentence now carries one figure. The fixtures here hold 59 or 60
readings, so each is a capture of one hour or less and is judged as one period.
"""

from __future__ import annotations

import get_perfmon_charts as charts


def _finding(counter: str, status: str, threshold: str, **values) -> dict:
    finding = {
        "Counter": counter,
        "Status": status,
        "Average": 0,
        "Maximum": 0,
        "Violations": 0,
        "ViolationPercent": 0,
        "Warnings": 0,
        "WarningPercent": 0,
        "Samples": 59,
        "Threshold": threshold,
        "PeakViolationWindow": "No threshold breach detected",
    }
    finding.update(values)
    return finding


def _observation(section: str, finding: dict) -> str:
    return charts.observation_for_findings(section, [finding])["observation"]


def test_o3_virtual_machine_cpu_under_the_floor() -> None:
    text = _observation(
        "CPU Utilization",
        _finding(
            "Processor_Total_Processor_Time",
            "Warning",
            "50-80% (VM)",
            Average=40.3,
            Maximum=65.9,
            Warnings=33,
            WarningPercent=55.9,
            AdvisoryReason="under_floor",
        ),
    )
    assert text == (
        "This area is Advisory. Processor_Total_Processor_Time averaged 40.3% "
        "across the capture. The guide gives a range of 50% to 80% for a virtual "
        "machine. The capture is one hour or less, so it is judged as one period. "
        "The highest reading was 65.9%."
    )


def test_o4_pass_with_readings_over() -> None:
    text = _observation(
        "Storage Queue Depth",
        _finding(
            "PhysicalDisk_Total_Current_Disk_Queue_Length",
            "OK",
            "<= 1 per disk x 1 disks = <= 1",
            Average=0.35,
            Maximum=4.0,
            Violations=4,
            Samples=60,
        ),
    )
    assert text == (
        "The standard was met. PhysicalDisk_Total_Current_Disk_Queue_Length "
        "averaged 0.35 across the capture. The limit is 1. The capture is one hour "
        "or less, so it is judged as one period. 4 of 60 readings were over the "
        "limit. The highest reading was 4.00."
    )


def test_o5_pass() -> None:
    text = _observation(
        "CPU Utilization",
        _finding(
            "Processor_Total_Processor_Time", "OK", "<= 80%", Average=40.27, Maximum=65.87
        ),
    )
    assert text == (
        "The standard was met. Processor_Total_Processor_Time averaged 40.3% "
        "across the capture. The limit is 80%. The capture is one hour or less, so "
        "it is judged as one period. The highest reading was 65.9%."
    )


def test_o6_and_o7_network() -> None:
    counter = "Network_Interface_Packets_Received_Errors"
    note = "Packet errors and discards should approach zero per interface"
    assert _observation("Network Health", _finding(counter, "OK", note)) == (
        "No packet errors or discards were added between samples across 59 readings."
    )
    failed = _observation(
        "Network Health",
        _finding(
            counter,
            "Critical",
            note,
            Average=0.5,
            Maximum=3,
            Violations=6,
            ViolationPercent=10.2,
            TotalAdded=30,
        ),
    )
    assert failed == (
        "The standard was not met. Network_Interface_Packets_Received_Errors rose "
        "in 6 of 59 readings (10.2%) and added 30 packets in total. The area fails "
        "when more than 5% of readings show an increase."
    )
    isolated = _observation(
        "Network Health",
        _finding(
            counter,
            "Warning",
            note,
            Maximum=1,
            Violations=1,
            ViolationPercent=1.7,
            TotalAdded=1,
            AdvisoryReason="packet_isolated",
        ),
    )
    assert isolated == (
        "This area is Advisory. Network_Interface_Packets_Received_Errors rose in "
        "1 of 59 readings and added 1 packet in total. The guide says these "
        "counters should approach zero."
    )


def test_o8_storage_operations() -> None:
    note = "No limit. Reviewed for flat-lining against 5,000 transfers per second."
    text = _observation(
        "Storage Operations",
        _finding(
            "PhysicalDisk_Total_Disk_Transfers_sec",
            "OK",
            note,
            Average=477.6,
            Maximum=1924,
        ),
    )
    assert text == (
        "Context only. This area is not scored. The guide's 5,000 transfers per "
        "second describes what the storage should support. It is not a limit on "
        "these readings. The highest reading was 1,924 and the average was 478 "
        "across 59 readings."
    )


def test_review_summary_forms() -> None:
    ok = _finding("Processor_Total_Processor_Time", "OK", "<= 80%", Average=40)
    advisory = _finding(
        "Processor_Total_Processor_Time", "Warning", "50-80% (VM)", Average=40, Warnings=3
    )
    # The summary counts areas, as the scorecard does (12-17-2026). Both
    # fixtures hold CPU Utilization only, so the other six scored areas could
    # not be verified.
    tail = (
        " Each area takes the status of its worst counter. Storage Operations is "
        "context only and is not scored."
    )
    all_met = charts.build_perfmon_observations([ok, ok], [])["summary"]["lines"][0]
    assert all_met == (
        "Of the 7 scored areas, 1 passed and 6 could not be verified." + tail
    )
    some_advisory = charts.build_perfmon_observations([advisory, ok], [])["summary"][
        "lines"
    ][0]
    assert some_advisory == (
        "Of the 7 scored areas, 1 is Advisory and 6 could not be verified." + tail
    )


def test_scorecard_tile_and_scoring_line(monkeypatch, tmp_path) -> None:
    import inject_perfmon_charts as inject

    from Lib.Design import html_charts

    captured = {}

    def fake_render(chart, data, output_path):
        captured["data"] = data

    monkeypatch.setattr(html_charts, "render_chart", fake_render)
    observations = {
        "sections": {
            "Storage Operations": {
                "section": "Storage Operations",
                "status": "OK",
                "average": 477.6,
                "threshold": (
                    "No limit. Reviewed for flat-lining against 5,000 transfers per second."
                ),
            }
        }
    }
    inject.render_perfmon_scorecard(observations, tmp_path / "card.png")
    data = captured["data"]
    tile = data["counters"][0]
    assert tile[2] == "~5,000/s"
    assert tile[4] == 8
    assert "scoringLine" not in data
    assert "sourceLine" not in data
