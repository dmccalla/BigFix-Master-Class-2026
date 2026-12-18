# Copyright (c) 2026 Duncan McCalla
# SPDX-License-Identifier: MIT
#
# Master Class Diagnostics Workbench
# See the LICENSE and NOTICE files in the project root for license text and attribution.

from __future__ import annotations

import inspect
import json
import re
from collections import OrderedDict
from pathlib import Path
from zipfile import ZipFile

import get_perfmon_charts
import inject_perfmon_charts
import pandas as pd
import pytest
from docx import Document

_TINY_PNG = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01"
    b"\x00\x00\x00\x01\x08\x02\x00\x00\x00\x90wS\xde\x00\x00"
    b"\x00\x0cIDATx\x9cc\xf8\xff\xff?\x00\x05\xfe\x02\xfeA"
    b"\xe2!\xbc\x00\x00\x00\x00IEND\xaeB`\x82"
)


def _relative_luminance(hex_color: str) -> float:
    channels = [int(hex_color[index : index + 2], 16) / 255 for index in (0, 2, 4)]

    def linearize(value: float) -> float:
        return value / 12.92 if value <= 0.03928 else ((value + 0.055) / 1.055) ** 2.4

    red, green, blue = [linearize(channel) for channel in channels]
    return 0.2126 * red + 0.7152 * green + 0.0722 * blue


def _contrast_ratio(foreground: str, background: str) -> float:
    lighter, darker = sorted(
        [_relative_luminance(foreground), _relative_luminance(background)],
        reverse=True,
    )
    return (lighter + 0.05) / (darker + 0.05)


def test_build_perfmon_observations_marks_standard_met() -> None:
    findings = [
        {
            "Counter": "PhysicalDisk_Total_Avg_Disk_Queue_Length",
            "Status": "OK",
            "Average": 0.2,
            "Maximum": 0.7,
            "Violations": 0,
            "ViolationPercent": 0,
            "Warnings": 0,
            "WarningPercent": 0,
            "Samples": 100,
            "Threshold": "<= 1 per disk",
            "PeakViolationWindow": "No threshold breach detected",
        }
    ]
    env_rows = [
        {"Setting": "Sample Start", "Value": "05/01/2026 10:00"},
        {"Setting": "Sample End", "Value": "05/01/2026 11:00"},
        {"Setting": "Sample Count", "Value": 100},
    ]

    observations = get_perfmon_charts.build_perfmon_observations(findings, env_rows)

    section = observations["sections"]["Storage Queue Depth"]
    assert section["status"] == "OK"
    assert "standard was met" in section["observation"]
    assert observations["summary"]["status_counts"]["OK"] == 1


def test_build_perfmon_observations_uses_readable_summary_and_priority_items() -> None:
    findings = [
        {
            "Counter": "PhysicalDisk_Total_Avg_Disk_ms_Transfer",
            "Status": "Critical",
            "Average": 42.0,
            "Maximum": 75.2,
            "Violations": 80,
            "ViolationPercent": 80,
            "Warnings": 0,
            "WarningPercent": 0,
            "Samples": 100,
            "Threshold": "<= 20 ms",
            "PeakViolationWindow": "05/01/2026 10:00 - 05/01/2026 11:00",
        },
        {
            "Counter": "Processor_Total_Processor_Time",
            "Status": "Warning",
            "Average": 72.0,
            "Maximum": 88.0,
            "Violations": 0,
            "ViolationPercent": 0,
            "Warnings": 25,
            "WarningPercent": 25,
            "Samples": 100,
            "Threshold": "<= 70%",
            "PeakViolationWindow": "No threshold breach detected",
        },
        {
            "Counter": "System_Processor_Queue_Length",
            "Status": "OK",
            "Average": 1.0,
            "Maximum": 2.0,
            "Violations": 0,
            "ViolationPercent": 0,
            "Warnings": 0,
            "WarningPercent": 0,
            "Samples": 100,
            "Threshold": "<= 32",
            "PeakViolationWindow": "No threshold breach detected",
        },
    ]
    env_rows = [
        {"Setting": "Sample Start", "Value": "05/01/2026 10:00"},
        {"Setting": "Sample End", "Value": "05/01/2026 11:00"},
        {"Setting": "Sample Count", "Value": 100},
    ]

    observations = get_perfmon_charts.build_perfmon_observations(findings, env_rows)
    summary = observations["summary"]

    assert "counter(s)" not in " ".join(summary["lines"])
    # The summary counts areas, as the scorecard does (12-17-2026). The four
    # areas with no counter in this fixture could not be verified.
    assert summary["lines"][0] == (
        "Of the 7 scored areas, 1 failed, 1 is Advisory, 1 passed and 4 could "
        "not be verified. Each area takes the status of its worst counter. "
        "Storage Operations is context only and is not scored."
    )
    assert "NFR" not in summary["lines"][0]
    assert summary["lines"][-1] == "Highest-priority review items:"
    # Priority items carry the status labels the reader sees elsewhere.
    assert summary["priority_items"] == [
        "PhysicalDisk_Total_Avg_Disk_ms_Transfer - Fail; highest reading 75.2",
        "Processor_Total_Processor_Time - Advisory; highest reading 88.0",
    ]


def test_short_threshold_text_removes_context_sentence() -> None:
    assert (
        get_perfmon_charts.short_threshold_text(
            "Paging File % Usage Peak should be <= 5%. Physical memory of the analyzed system: 96 GB."
        )
        == "<= 5%"
    )


def test_observation_uses_short_threshold_text_for_memory() -> None:
    findings = [
        {
            "Counter": "Paging_File_Total_Usage_Peak",
            "Status": "Critical",
            "Average": 8.1,
            "Maximum": 12.2,
            "Violations": 10,
            "ViolationPercent": 10,
            "Warnings": 0,
            "WarningPercent": 0,
            "Samples": 100,
            "Threshold": (
                "Paging File % Usage Peak should be <= 5%. "
                "Physical memory of the analyzed system: 96 GB."
            ),
            "PeakViolationWindow": "07/01/2026 10:00 - 07/01/2026 11:00",
        }
    ]

    observations = get_perfmon_charts.build_perfmon_observations(findings, [])
    text = observations["sections"]["Memory Health"]["observation"]

    # Memory Health is judged on the peak since restart (approved 12-10-2026).
    assert (
        "Page file use peaked at 12.2% of physical memory since the server last "
        "started. The limit is 5%."
    ) in text
    assert "averaged" not in text
    assert "07/01/2026" not in text
    assert "Physical memory" not in text


def test_perfmon_status_colors_meet_wcag_aa_contrast() -> None:
    for status in ("OK", "Warning", "Critical", "Not Available"):
        assert (
            _contrast_ratio(inject_perfmon_charts.status_color(status), "FFFFFF") >= 4.5
        )
    assert _contrast_ratio("FFFFFF", "000032") >= 4.5
    assert _contrast_ratio("000032", "FFFFFF") >= 4.5
    # CHART_* are graphical chart marks (bars, dots, fills), not body text, so
    # WCAG 1.4.11 (non-text contrast) applies: the bar is the official brand
    # status color and must clear 3:1, not the 4.5:1 normal-text bar. Small
    # status TEXT keeps the 4.5:1 check above via status_color().
    for color in (
        inject_perfmon_charts.CHART_PASS,
        inject_perfmon_charts.CHART_ADVISORY,
        inject_perfmon_charts.CHART_FAIL,
        inject_perfmon_charts.CHART_CANNOT,
    ):
        assert _contrast_ratio(color.lstrip("#"), "FFFFFF") >= 3.0


def test_perfmon_nfr_thresholds_match_documented_perfmon_standards() -> None:
    assert (
        get_perfmon_charts.get_threshold(
            "System_Processor_Queue_Length", logical_processors=32
        )["critical"]
        == 4
    )
    assert (
        get_perfmon_charts.get_threshold("Processor_Total_Processor_Time", vm=False)[
            "critical"
        ]
        == 80
    )
    assert (
        get_perfmon_charts.get_threshold("Processor_Total_Processor_Time", vm=True)["min"]
        == 50
    )
    assert (
        get_perfmon_charts.get_threshold("Processor_Total_Privileged_Time")["critical"]
        == 10
    )
    assert (
        get_perfmon_charts.get_threshold("Paging_File_Total_Usage_Peak")["critical"] == 5
    )
    assert (
        get_perfmon_charts.get_threshold(
            "Network_Interface_1_Packets_Outbound_Discarded"
        )["critical"]
        == 0
    )
    assert (
        get_perfmon_charts.get_threshold("Network_Interface_1_Packets_Outbound_Errors")[
            "critical"
        ]
        == 0
    )
    assert (
        get_perfmon_charts.get_threshold(
            "Network_Interface_1_Packets_Received_Discarded"
        )["critical"]
        == 0
    )
    assert (
        get_perfmon_charts.get_threshold("Network_Interface_1_Packets_Received_Errors")[
            "critical"
        ]
        == 0
    )
    assert (
        get_perfmon_charts.get_threshold("PhysicalDisk_Total_Disk_Transfers_sec")["type"]
        == "informational"
    )


def test_packet_counter_analysis_uses_non_negative_sample_increases() -> None:
    counter = "Network_Interface_1_Packets_Received_Discarded"
    raw = pd.Series([100, 100, 103, 101, 108], dtype="float64")

    analyzed = get_perfmon_charts.counter_analysis_series(raw, counter)

    assert pd.isna(analyzed.iloc[0])
    assert analyzed.iloc[1] == 0
    assert analyzed.iloc[2] == 3
    assert pd.isna(analyzed.iloc[3])
    assert analyzed.iloc[4] == 7


def test_analyze_reports_packet_increases_not_cumulative_values() -> None:
    counter = "Network_Interface_1_Packets_Received_Discarded"
    df = pd.DataFrame(
        {
            "Time": pd.date_range("2026-08-18 07:52:00", periods=5, freq="min"),
            counter: [100, 100, 103, 101, 108],
        }
    )

    chart_df, findings = get_perfmon_charts.analyze(
        df,
        [counter],
        memory_gb=0,
        disk_count=0,
        vm=False,
        rolling_window=10,
        pct=0.98,
        pad=1.15,
        sample_start_str="08-18-2026 07:52",
        sample_end_str="08-18-2026 07:56",
        mem_src="Parameter Supplied",
        cpu_src="Parameter Supplied",
        disk_src="Parameter Supplied",
    )

    finding = findings[0]
    assert finding["Status"] == "Critical"
    assert finding["Average"] == pytest.approx(10 / 3)
    assert finding["Maximum"] == 7.0
    assert finding["Samples"] == 3
    assert finding["Violations"] == 2
    values = chart_df[counter].tolist()
    assert pd.isna(values[0])
    assert values[1:3] == [0.0, 3.0]
    assert pd.isna(values[3])
    assert values[4] == 7.0


def test_peak_is_rounded_once_at_display(monkeypatch, tmp_path: Path) -> None:
    """A peak of 32.949 prints 32.9 everywhere, never 33.0 (P1, 12-11-2026)."""
    import matplotlib.figure

    counter = "Processor_Total_Privileged_Time"
    df = pd.DataFrame(
        {
            "Time": pd.date_range("2026-06-14 20:17:40", periods=4, freq="min"),
            counter: [20.0, 32.949027, 15.0, 19.0],
        }
    )
    chart_df, findings = get_perfmon_charts.analyze(
        df,
        [counter],
        memory_gb=12,
        disk_count=1,
        vm=False,
        rolling_window=10,
        pct=0.98,
        pad=1.15,
        sample_start_str="06-14-2026 20:17",
        sample_end_str="06-14-2026 20:20",
        mem_src="Parameter Supplied",
        cpu_src="Parameter Supplied",
        disk_src="Parameter Supplied",
    )
    assert findings[0]["Maximum"] == pytest.approx(32.949027)
    observations = get_perfmon_charts.build_perfmon_observations(findings, [])
    section = observations["sections"]["CPU Privileged Time"]
    assert section["maximum"] == pytest.approx(32.949027)

    assert "The highest reading was 32.9%." in section["observation"]
    table = inject_perfmon_charts.build_perfmon_summary_table_xml(observations)
    assert "Highest reading 32.9%" in table
    mini_row = next(
        row
        for row in inject_perfmon_charts.perfmon_automated_finding_rows(observations)
        if row[0] == "PRF-INF-06"
    )
    # The Findings cell gives only the figures that set the status.
    assert "Capture average 21.7%." in mini_row[2]
    priority = " ".join(observations["summary"]["priority_items"])
    assert "Processor_Total_Privileged_Time - Fail; highest reading 32.9" in priority

    footers: list[str] = []
    original_savefig = matplotlib.figure.Figure.savefig

    def save(figure, *args, **kwargs):
        footers.extend(text.get_text() for text in figure.texts)
        original_savefig(figure, *args, **kwargs)

    monkeypatch.setattr(matplotlib.figure.Figure, "savefig", save)
    get_perfmon_charts.export_png_charts(
        chart_df,
        [counter],
        findings,
        str(tmp_path),
        10,
        0.98,
        1.15,
        "06-14-2026 20:17",
        "06-14-2026 20:20",
        memory_gb=12,
        disk_count=1,
    )
    footer = " ".join(footers)
    assert "Actual peak: 32.9 " in footer
    for text in [section["observation"], table, mini_row[2], priority, footer]:
        assert "33.0" not in text


def test_blank_counter_is_cannot_verify_instead_of_disappearing() -> None:
    counter = "Paging_File_Total_Usage_Peak"
    df = pd.DataFrame(
        {
            "Time": pd.date_range("2026-08-18 07:52:00", periods=2, freq="min"),
            counter: [None, None],
        }
    )

    _chart_df, findings = get_perfmon_charts.analyze(
        df,
        [counter],
        memory_gb=384,
        disk_count=0,
        vm=False,
        rolling_window=10,
        pct=0.98,
        pad=1.15,
        sample_start_str="08-18-2026 07:52",
        sample_end_str="08-18-2026 07:53",
        mem_src="Parameter Supplied",
        cpu_src="Parameter Supplied",
        disk_src="Parameter Supplied",
    )

    assert findings[0]["Status"] == "Not Available"
    assert findings[0]["Samples"] == 0
    observations = get_perfmon_charts.build_perfmon_observations(
        findings,
        [
            {"Setting": "Analyzed System", "Value": "BFAPP01"},
            {"Setting": "Sample Count", "Value": 2},
        ],
    )
    assert observations["sections"]["Memory Health"]["status"] == "Not Available"
    assert (
        "No readings were recorded"
        in observations["sections"]["Memory Health"]["observation"]
    )
    assert observations["summary"]["status_counts"]["Not Available"] == 1


def test_zero_counter_text_distinguishes_valid_zero_from_missing_data() -> None:
    assert get_perfmon_charts.zero_counter_strip_text(
        "Paging_File_Total_Usage_Peak", True
    ) == ("0% page-file usage recorded", "PASS", "#1F8A5B")
    assert get_perfmon_charts.zero_counter_strip_text(
        "Paging_File_Total_Usage_Peak", False
    ) == ("No samples recorded", "CANNOT VERIFY", "#595959")


def test_export_and_load_perfmon_observations(tmp_path: Path) -> None:
    expected = {
        "schema_version": 1,
        "summary": {"lines": ["All reviewed counters met the standard."]},
        "sections": {},
    }

    path = get_perfmon_charts.export_perfmon_observations(expected, tmp_path)
    loaded = inject_perfmon_charts.load_perfmon_observations(tmp_path)

    assert path == tmp_path / "perfmon_observations.json"
    assert json.loads(path.read_text(encoding="utf-8")) == expected
    assert loaded == expected


def test_perfmon_png_axis_max_prioritizes_readability() -> None:
    low_standard = get_perfmon_charts.perfmon_chart_axis_max(32.9, {"critical": 10})
    high_standard = get_perfmon_charts.perfmon_chart_axis_max(32.9, {"critical": 80})

    assert round(low_standard, 3) == 41.125
    assert round(high_standard, 3) == 65.8


def test_perfmon_time_window_phrase_uses_compact_duration() -> None:
    times = pd.Series(pd.to_datetime(["2026-07-30 20:18:00", "2026-07-30 21:17:00"]))

    assert get_perfmon_charts.time_window_phrase(times) == "59 min"


def test_perfmon_hosts_are_detected_from_raw_counter_paths() -> None:
    hosts = get_perfmon_charts.perfmon_hosts_from_columns(
        [
            "(PDH-CSV 4.0) (Eastern Daylight Time)(240)",
            r"\\BFAPP01\Processor(_Total)\% Processor Time",
            r"\\BFSQL01\PhysicalDisk(_Total)\Avg. Disk sec/Transfer",
            r"\\bfapp01\System\Processor Queue Length",
        ]
    )

    assert hosts == ["BFAPP01", "BFSQL01"]
    assert get_perfmon_charts.perfmon_host_label(hosts) == (
        "Multiple hosts: BFAPP01, BFSQL01"
    )


def test_perfmon_loader_preserves_analyzed_system_label(tmp_path: Path) -> None:
    csv_path = tmp_path / "perfmon.csv"
    csv_path.write_text(
        "\n".join(
            [
                '"(PDH-CSV 4.0) (Eastern Daylight Time)(240)","\\\\BFAPP01\\Processor(_Total)\\% Processor Time"',
                '"07/30/2026 20:18:00.000","12.5"',
                '"07/30/2026 20:19:00.000","13.5"',
            ]
        ),
        encoding="utf-8",
    )

    df, counter_cols = get_perfmon_charts.load_and_normalize(str(csv_path))

    assert df.attrs["perfmon_hosts"] == ["BFAPP01"]
    assert df.attrs["perfmon_host_label"] == "BFAPP01"
    assert counter_cols == ["Processor_Total_Processor_Time"]


def test_perfmon_loader_keeps_multi_host_counter_names_unique(tmp_path: Path) -> None:
    csv_path = tmp_path / "multi_host_perfmon.csv"
    csv_path.write_text(
        "\n".join(
            [
                '"(PDH-CSV 4.0) (Eastern Daylight Time)(240)","\\\\BFAPP01\\Processor(_Total)\\% Processor Time","\\\\BFSQL01\\Processor(_Total)\\% Processor Time"',
                '"07/30/2026 20:18:00.000","12.5","92.0"',
                '"07/30/2026 20:19:00.000","13.5","93.0"',
            ]
        ),
        encoding="utf-8",
    )

    df, counter_cols = get_perfmon_charts.load_and_normalize(str(csv_path))

    assert df.attrs["perfmon_hosts"] == ["BFAPP01", "BFSQL01"]
    assert df.attrs["perfmon_host_label"] == "Multiple hosts: BFAPP01, BFSQL01"
    assert counter_cols == [
        "BFAPP01_Processor_Total_Processor_Time",
        "BFSQL01_Processor_Total_Processor_Time",
    ]
    assert df.columns.is_unique
    assert list(df[counter_cols[0]]) == [12.5, 13.5]
    assert list(df[counter_cols[1]]) == [92.0, 93.0]


def test_perfmon_chart_title_includes_analyzed_system() -> None:
    assert get_perfmon_charts.perfmon_chart_title(
        "Processor_Total_Processor_Time",
        "07/30/2026 20:18 - 07/30/2026 21:17",
        "BFAPP01",
    ) == (
        "Processor_Total_Processor_Time\n"
        "System: BFAPP01 | Capture window: 07/30/2026 20:18 - 07/30/2026 21:17"
    )
    assert (
        get_perfmon_charts.perfmon_context_line(
            "07/30/2026 20:18 - 07/30/2026 21:17",
            "BFSQL01",
        )
        == "System: BFSQL01  |  Capture window: 07/30/2026 20:18 - 07/30/2026 21:17"
    )


def test_perfmon_png_timeseries_layout_rules_are_in_source() -> None:
    source = inspect.getsource(get_perfmon_charts.export_png_charts)

    assert 'DateFormatter("%H:%M")' in source
    assert "rotation=0" in source
    assert 'set_xlabel("Time"' not in source
    assert 'set_ylabel("Value"' not in source
    assert 'label="_nolegend_"' in source
    assert "ncol=min(2, len(handles))" in source
    assert "render_zero_counter_strip" in source
    assert 'str(col).replace("_", " ")' in source
    assert "host_name" in source


def test_zero_perfmon_counter_exports_compact_strip(tmp_path: Path) -> None:
    counter = "Network_Interface_1_Packets_Received_Errors"
    df = pd.DataFrame(
        {
            "Time": pd.to_datetime(["2026-07-30 20:18:00", "2026-07-30 21:17:00"]),
            counter: [0, 0],
        }
    )
    findings = [{"Counter": counter, "Status": "OK"}]

    get_perfmon_charts.export_png_charts(
        df,
        [counter],
        findings,
        str(tmp_path),
        rolling_window=10,
        pct=0.98,
        pad=1.15,
        sample_start_str="07/30/2026 20:18",
        sample_end_str="07/30/2026 21:17",
    )

    data = (tmp_path / f"{counter}.png").read_bytes()
    width = int.from_bytes(data[16:20], "big")
    height = int.from_bytes(data[20:24], "big")

    assert width > 2000
    assert height < 300


def test_long_network_interface_counter_exports_with_portable_filename(
    tmp_path: Path,
) -> None:
    counter = (
        "Network_Interface_Broadcom_NetXtreme_E-Series_Advanced_Dual-port_25Gb_"
        "SFP28_Ethernet_OCP_3_0_Adapter_2_Packets_Outbound_Discarded"
    )
    df = pd.DataFrame(
        {
            "Time": pd.to_datetime(["2026-08-18 07:52:00", "2026-08-18 07:53:00"]),
            counter: [0, 0],
        }
    )
    findings = [{"Counter": counter, "Status": "OK"}]

    chart_folder = tmp_path / ("chart-output-" + ("x" * 60))
    chart_folder.mkdir()

    get_perfmon_charts.export_png_charts(
        df,
        [counter],
        findings,
        str(chart_folder),
        rolling_window=10,
        pct=0.98,
        pad=1.15,
        sample_start_str="08/18/2026 07:52",
        sample_end_str="08/18/2026 07:53",
        host_name="USORDU102PWX1AP",
    )

    charts = list(chart_folder.glob("*.png"))
    assert len(charts) == 1
    assert len(str(charts[0])) <= 240
    assert "Packets_Outbound_Discarded" in charts[0].name
    assert charts[0].stat().st_size > 0


def test_export_perfmon_png_charts_clears_stale_images(tmp_path: Path) -> None:
    stale_chart = tmp_path / "PhysicalDisk_Total_Current_Disk_Queue_Length.png"
    stale_chart.write_bytes(_TINY_PNG)
    counter = "Processor_Total_Processor_Time"
    df = pd.DataFrame(
        {
            "Time": pd.to_datetime(["2026-07-30 20:18:00", "2026-07-30 21:17:00"]),
            counter: [12.5, 13.5],
        }
    )
    findings = [{"Counter": counter, "Status": "OK"}]

    get_perfmon_charts.export_png_charts(
        df,
        [counter],
        findings,
        str(tmp_path),
        rolling_window=10,
        pct=0.98,
        pad=1.15,
        sample_start_str="07/30/2026 20:18",
        sample_end_str="07/30/2026 21:17",
        host_name="BFAPP01",
    )

    assert not stale_chart.exists()
    assert (tmp_path / f"{counter}.png").exists()


def test_replace_observation_placeholders_updates_perfmon_section() -> None:
    doc_xml = (
        "<w:document><w:body>"
        '<w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr><w:r><w:t>PerfMon Counters Analysis</w:t></w:r></w:p>'
        "<w:p><w:r><w:t>Storage Queue Depth</w:t></w:r></w:p>"
        "<w:p><w:r><w:t>Observation: Your observations go here.</w:t></w:r></w:p>"
        "</w:body></w:document>"
    )
    observations = {
        "sections": {
            "Storage Queue Depth": {
                "status": "OK",
                "observation": "The standard was met throughout the sample window.",
            }
        }
    }

    updated = inject_perfmon_charts.replace_observation_placeholders(
        doc_xml, observations
    )

    assert "Your observations go here" not in updated
    assert "The standard was met throughout the sample window." in updated
    assert "Observation:" in updated
    assert "\u2713" in updated


def test_insert_perfmon_summary_adds_simple_status_table() -> None:
    doc_xml = (
        "<w:document><w:body>"
        '<w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr><w:r><w:t>Appendix D: PerfMon Counters Data</w:t></w:r></w:p>'
        '<w:p><w:pPr><w:pStyle w:val="Heading2"/></w:pPr><w:r><w:t>General Observations</w:t></w:r></w:p>'
        "<w:p><w:r><w:t>Storage Queue Depth</w:t></w:r></w:p>"
        "</w:body></w:document>"
    )
    observations = {
        "summary": {
            "lines": ["PerfMon analysis found one counter area outside standard."]
        },
        "sections": {
            "Storage Queue Depth": {
                "status": "Critical",
                "threshold": "<= 1 per physical device",
                "average": 1.2,
                "maximum": 2.4,
                "violations": 3,
                "warnings": 0,
            }
        },
    }

    summary = inject_perfmon_charts.insert_perfmon_summary(doc_xml, observations)
    assert "Assessment by Area" in summary
    assert "Points" in summary
    updated = inject_perfmon_charts.build_assessment_by_area_xml(observations, 4)

    assert "<w:tbl>" in updated
    assert "Area" in updated
    assert "Storage Queue Depth" in updated
    assert "\u2717 Fail" in updated
    assert '<w:tblStyle w:val="BigFixContent"/>' in updated
    assert '<w:tblLook w:val="04A0"' in updated


def test_insert_perfmon_summary_adds_summary_after_perfmon_heading() -> None:
    doc_xml = (
        "<w:document><w:body>"
        '<w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr><w:r><w:t>PerfMon Counters Analysis</w:t></w:r></w:p>'
        '<w:p><w:pPr><w:pStyle w:val="Heading2"/></w:pPr><w:r><w:t>General Observations</w:t></w:r></w:p>'
        "<w:p><w:r><w:t>Existing general note.</w:t></w:r></w:p>"
        '<w:p><w:pPr><w:pStyle w:val="Heading3"/></w:pPr><w:r><w:t>Storage Queue Depth</w:t></w:r></w:p>'
        "</w:body></w:document>"
    )
    observations = {
        "summary": {"lines": ["PerfMon analysis found all counters within standard."]}
    }

    updated = inject_perfmon_charts.insert_perfmon_summary(doc_xml, observations)

    assert "PerfMon Infrastructure Summary" not in updated
    assert "PerfMon analysis found all counters within standard." in updated
    assert updated.index(
        "PerfMon analysis found all counters within standard."
    ) > updated.index("General Observations")
    assert updated.index(
        "PerfMon analysis found all counters within standard."
    ) > updated.index("Existing general note.")
    assert updated.index(
        "PerfMon analysis found all counters within standard."
    ) < updated.index("Storage Queue Depth")


def test_general_observations_placeholder_stays_above_capture_summary() -> None:
    """The General Observations placeholder is the consultant's space (Design,
    10-20). It stays, and Capture Summary follows it."""
    placeholder = (
        "Your observations go here. If you have multiple perfmon results be sure "
        "to not the server’s name and role."
    )
    doc_xml = (
        "<w:document><w:body>"
        '<w:p><w:pPr><w:pStyle w:val="Heading2"/></w:pPr><w:r><w:t>PerfMon Counters Analysis</w:t></w:r></w:p>'
        '<w:p><w:pPr><w:pStyle w:val="Heading3"/></w:pPr><w:r><w:t>General Observations</w:t></w:r></w:p>'
        f"<w:p><w:r><w:t>{placeholder}</w:t></w:r></w:p>"
        '<w:p><w:pPr><w:pStyle w:val="Heading4"/></w:pPr><w:r><w:t>Storage Queue Depth</w:t></w:r></w:p>'
        "<w:p><w:r><w:t>Observation: Your observations go here.</w:t></w:r></w:p>"
        "</w:body></w:document>"
    )
    observations = {
        "summary": {"lines": ["PerfMon analysis found all counters within standard."]},
        "sections": {
            "Storage Queue Depth": {
                "status": "OK",
                "observation": "The standard was met throughout the sample window.",
            }
        },
    }

    updated = inject_perfmon_charts.insert_perfmon_summary(doc_xml, observations)
    updated = inject_perfmon_charts.replace_observation_placeholders(
        updated, observations
    )

    assert updated.count(placeholder) == 1
    assert (
        updated.index("General Observations")
        < updated.index(placeholder)
        < updated.index("Capture Summary")
        < updated.rindex("Storage Queue Depth")
    )
    assert "The standard was met throughout the sample window." in updated
    assert "Observation: Your observations go here." not in updated


def test_insert_perfmon_summary_skips_toc_perfmon_entry() -> None:
    doc_xml = (
        "<w:document><w:body>"
        '<w:p><w:r><w:instrText>TOC \\o "1-3"</w:instrText></w:r></w:p>'
        "<w:p><w:r><w:instrText>PAGEREF _Toc123 \\h</w:instrText></w:r>"
        "<w:r><w:t>Perfmon Infrastructure Analysis</w:t></w:r></w:p>"
        '<w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr>'
        "<w:r><w:t>Appendix D: PerfMon Counters Data</w:t></w:r></w:p>"
        '<w:p><w:pPr><w:pStyle w:val="Heading2"/></w:pPr><w:r><w:t>General Observations</w:t></w:r></w:p>'
        '<w:p><w:pPr><w:pStyle w:val="Heading3"/></w:pPr><w:r><w:t>Storage Queue Depth</w:t></w:r></w:p>'
        "</w:body></w:document>"
    )
    observations = {
        "summary": {"lines": ["PerfMon analysis found all counters within standard."]}
    }

    updated = inject_perfmon_charts.insert_perfmon_summary(doc_xml, observations)

    assert "PerfMon Infrastructure Summary" not in updated
    assert updated.index(
        "PerfMon analysis found all counters within standard."
    ) > updated.index("General Observations")
    assert updated.index(
        "PerfMon analysis found all counters within standard."
    ) < updated.index("Storage Queue Depth")


def test_insert_perfmon_summary_handles_word_split_perfmon_heading_runs() -> None:
    doc_xml = (
        "<w:document><w:body>"
        '<w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr>'
        '<w:r><w:t xml:space="preserve">Appendix </w:t></w:r>'
        "<w:r><w:t>D</w:t></w:r>"
        '<w:r><w:t xml:space="preserve">: </w:t></w:r>'
        "<w:r><w:t>Perf</w:t></w:r><w:r><w:t>M</w:t></w:r><w:r><w:t>on</w:t></w:r>"
        '<w:r><w:t xml:space="preserve"> Counters Data</w:t></w:r></w:p>'
        '<w:p><w:pPr><w:pStyle w:val="Heading2"/></w:pPr><w:r><w:t>General Observations</w:t></w:r></w:p>'
        '<w:p><w:pPr><w:pStyle w:val="Heading3"/></w:pPr><w:r><w:t>Storage Queue Depth</w:t></w:r></w:p>'
        "</w:body></w:document>"
    )
    observations = {
        "summary": {"lines": ["PerfMon analysis found all counters within standard."]}
    }

    updated = inject_perfmon_charts.insert_perfmon_summary(doc_xml, observations)

    assert "PerfMon Infrastructure Summary" not in updated
    assert updated.index(
        "PerfMon analysis found all counters within standard."
    ) > updated.index("General Observations")
    assert updated.index(
        "PerfMon analysis found all counters within standard."
    ) < updated.index("Storage Queue Depth")


def test_insert_perfmon_summary_ignores_root_server_check_perfmon_text() -> None:
    doc_xml = (
        "<w:document><w:body>"
        "<w:tbl><w:tr>"
        "<w:tc><w:p><w:r><w:t>Run PerfMon using the BFPerf counter set and capture data for 24 hours. "
        "Review the results.</w:t></w:r></w:p></w:tc>"
        "<w:tc><w:p><w:r><w:t>To view the full analysis please refer to Appendix E: Perfmon Counters Data</w:t></w:r></w:p></w:tc>"
        "</w:tr></w:tbl>"
        '<w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr><w:r><w:t>Appendix D: PerfMon Counters Data</w:t></w:r></w:p>'
        '<w:p><w:pPr><w:pStyle w:val="Heading2"/></w:pPr><w:r><w:t>General Observations</w:t></w:r></w:p>'
        '<w:p><w:pPr><w:pStyle w:val="Heading3"/></w:pPr><w:r><w:t>Storage Queue Depth</w:t></w:r></w:p>'
        "</w:body></w:document>"
    )
    observations = {
        "summary": {"lines": ["PerfMon analysis found all counters within standard."]}
    }

    updated = inject_perfmon_charts.insert_perfmon_summary(doc_xml, observations)

    assert "PerfMon Infrastructure Summary" not in updated
    assert updated.index(
        "PerfMon analysis found all counters within standard."
    ) > updated.index("General Observations")
    assert updated.index(
        "PerfMon analysis found all counters within standard."
    ) < updated.index("Storage Queue Depth")


def test_capture_summary_leaves_priority_items_to_excel() -> None:
    observations = {
        "summary": {
            "lines": [
                "PerfMon analysis reviewed 3 counters across the captured sample window. "
                "1 counter did not meet the NFR standard; 0 counters should be monitored; "
                "2 counters were within standard.",
                "Sample window: 2026-06-01 to 2026-06-02 across 1440 samples.",
                "Highest-priority review items:",
            ],
            "priority_items": [
                "PhysicalDisk_Total_Avg_Disk_ms_Transfer - Critical; peak 75.2",
                "Paging_File_Total_Usage_Peak - Critical; peak 88.2",
            ],
        },
        "sections": {},
    }

    xml = inject_perfmon_charts.build_summary_xml(observations)

    assert "Capture Summary" in xml
    assert "PerfMon Review Summary" not in xml
    assert "Priority Review Items" not in xml
    assert "Highest-priority review items" not in xml
    assert "• " not in xml
    assert "PhysicalDisk_Total_Avg_Disk_ms_Transfer" not in xml
    assert "Sample window: 2026-06-01 to 2026-06-02 across 1440 samples." in xml


def test_perfmon_summary_renders_supplied_hardware_context() -> None:
    observations = {
        "environment": {
            "Analyzed System": "BFTEST01",
            "Analyzed System Physical Memory (GB)": 64,
            "Physical Memory Source": "Parameter Supplied",
            "Logical Processor Count": 32,
            "Logical Processor Source": "Parameter Supplied",
            "Physical Disk Count": 4,
            "Physical Disk Source": "Parameter Supplied",
            "Virtual Machine": False,
            "Sample Start": "08-18-2026 07:52",
            "Sample End": "08-19-2026 07:01",
            "Sample Count": 1390,
        },
        "summary": {"lines": ["PerfMon analysis completed."]},
        "sections": {},
    }

    xml = inject_perfmon_charts.build_summary_xml(observations)

    assert "PerfMon Hardware Context" not in xml
    assert (
        xml.index("Capture Summary")
        < xml.index("PerfMon analysis completed.")
        < xml.index("Hardware / Context")
    )
    assert "BFTEST01" not in xml
    assert "Capture Window" not in xml
    assert "1390" not in xml
    assert "64 GB (User supplied)" in xml
    assert "32 (User supplied)" in xml
    assert "4 (User supplied)" in xml
    assert "No" in xml


def test_perfmon_observation_calls_out_affected_counters() -> None:
    section = {
        "status": "Critical",
        "observation": "The standard was not met.",
        "counters_detail": [
            {
                "counter": "Network_Interface_X710_Packets_Received_Discarded",
                "status": "Critical",
                "average": 10.53,
                "maximum": 6102,
                "violations": 66,
                "violation_percent": 1.39,
            },
            {
                "counter": "Network_Interface_X710_Packets_Outbound_Discarded",
                "status": "OK",
                "average": 0,
                "maximum": 0,
            },
        ],
    }

    xml = inject_perfmon_charts.observation_paragraph_xml(section)

    assert "Affected Counters Requiring Review" in xml
    assert "Network_Interface_X710_Packets_Received_Discarded" in xml
    # This section is in the form an older run wrote, with no total_added.
    # The line then gives the figures the section holds.
    assert "Highest reading 6,102." in xml
    assert "66 readings over the limit." in xml
    assert "Network_Interface_X710_Packets_Outbound_Discarded" not in xml


def test_dedup_docpr_ids_preserves_valid_id_attribute() -> None:
    doc_xml = (
        '<w:p><wp:docPr id="1" name="Existing"/></w:p>'
        '<w:p><wp:docPr id="1" name="Duplicate"/></w:p>'
    )

    updated = inject_perfmon_charts._dedup_docpr_ids(doc_xml)

    assert 'id="id="' not in updated
    assert '<wp:docPr id="1" name="Existing"/>' in updated
    assert '<wp:docPr id="2" name="Duplicate"/>' in updated


def test_perfmon_scorecard_aggregation_uses_report_sections() -> None:
    observations = {
        "sections": {
            "Storage Queue Depth": {"status": "Critical"},
            "Storage Latency": {"status": "Warning"},
            "Storage Operations": {"status": "OK"},
            "CPU Utilization": {"status": "OK"},
            "Memory Health": {"status": "Not Available"},
            "Unmapped Section": {"status": "Critical"},
        }
    }

    rows = inject_perfmon_charts.aggregate_perfmon_scorecard(observations)

    assert list(rows) == list(inject_perfmon_charts.SECTION_COUNTER_MAP.keys())
    assert rows["Storage Queue Depth"]["FAIL"] == 1
    assert rows["Storage Latency"]["ADVISORY"] == 1
    # Storage Operations is context only and takes no place in the score.
    assert sum(rows["Storage Operations"].values()) == 0
    assert rows["CPU Utilization"]["PASS"] == 1
    assert rows["Memory Health"]["CANNOT VERIFY"] == 1
    assert sum(rows["CPU Latency"].values()) == 0


def _run_perfmon_charts_on_csv(csv_path: Path, out_xlsx: Path) -> Path:
    """Run the real chart pipeline on a relog-style CSV. Returns the charts
    folder. Uses a subprocess so the test exercises exactly what a build
    runs."""
    import subprocess
    import sys

    script = Path(__file__).resolve().parents[1] / "Get" / "get_perfmon_charts.py"
    result = subprocess.run(
        [
            sys.executable,
            str(script),
            "--input",
            str(csv_path),
            "--output",
            str(out_xlsx),
            "--memory-gb",
            "16",
            "--processors",
            "4",
            "--disks",
            "2",
            "--virtual-machine",
            "--skip-docx",
        ],
        capture_output=True,
        text=True,
        stdin=subprocess.DEVNULL,
        timeout=300,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    return out_xlsx.parent / (out_xlsx.stem + "_Charts")


def _write_relog_csv(csv_path: Path, counters: dict[str, list[float]]) -> None:
    header = ['"(PDH-CSV 4.0) (Eastern Daylight Time)(240)"'] + [
        f'"{name}"' for name in counters
    ]
    rows = [",".join(header)]
    length = len(next(iter(counters.values())))
    for index in range(length):
        stamp = f"06/14/2026 20:{17 + index // 60:02d}:{index % 60:02d}.000"
        values = [f'"{series[index]}"' for series in counters.values()]
        rows.append(",".join([f'"{stamp}"'] + values))
    csv_path.write_text("\n".join(rows) + "\n", encoding="utf-8")


def test_distinct_drive_measurements_produce_distinct_graphs(tmp_path) -> None:
    """Regression: two measured drive series must yield two different PNG
    files, and the injector must select both for the queue-depth section.
    Guards against any change that reuses one visual for several drives."""
    import hashlib

    quiet = [0.0, 1.0] * 15
    busy = [float(2 + (index % 3)) for index in range(30)]
    csv_path = tmp_path / "two_drives.csv"
    _write_relog_csv(
        csv_path,
        {
            r"\\BFTEST\PhysicalDisk(0 C:)\Current Disk Queue Length": quiet,
            r"\\BFTEST\PhysicalDisk(1 E:)\Current Disk Queue Length": busy,
        },
    )
    charts = _run_perfmon_charts_on_csv(csv_path, tmp_path / "two_drives.xlsx")

    png_c = charts / "PhysicalDisk_0_C_Current_Disk_Queue_Length.png"
    png_e = charts / "PhysicalDisk_1_E_Current_Disk_Queue_Length.png"
    assert png_c.is_file(), sorted(p.name for p in charts.glob("*.png"))
    assert png_e.is_file(), sorted(p.name for p in charts.glob("*.png"))
    digest_c = hashlib.sha256(png_c.read_bytes()).hexdigest()
    digest_e = hashlib.sha256(png_e.read_bytes()).hexdigest()
    assert digest_c != digest_e, "two measured drives rendered identical graphs"

    png_files = inject_perfmon_charts.scan_chart_folder(charts)
    pattern_to_pngs = inject_perfmon_charts.map_patterns_to_pngs(png_files)
    by_section = inject_perfmon_charts.section_pngs_for_append(pattern_to_pngs)
    queue_pngs = [p.name for p in by_section.get("Storage Queue Depth", [])]
    assert png_c.name in queue_pngs
    assert png_e.name in queue_pngs


def test_physical_disk_instances_chart_separately(tmp_path) -> None:
    """Regression: distinct PhysicalDisk measurements must each produce their
    own graph, and the injector must select all physical disks for queue depth."""
    import hashlib

    series = {
        r"\\BFTEST\PhysicalDisk(0 C:)\Current Disk Queue Length": [0.0, 1.0] * 15,
        r"\\BFTEST\PhysicalDisk(6 E:)\Current Disk Queue Length": [
            float(2 + (index % 3)) for index in range(30)
        ],
        r"\\BFTEST\PhysicalDisk(2 F: S: S:)\Current Disk Queue Length": [
            float(index % 5) for index in range(30)
        ],
    }
    csv_path = tmp_path / "physical_disks.csv"
    _write_relog_csv(csv_path, series)
    charts = _run_perfmon_charts_on_csv(csv_path, tmp_path / "physical_disks.xlsx")

    names = [
        "PhysicalDisk_0_C_Current_Disk_Queue_Length.png",
        "PhysicalDisk_6_E_Current_Disk_Queue_Length.png",
        "PhysicalDisk_2_F_S_S_Current_Disk_Queue_Length.png",
    ]
    digests = set()
    for name in names:
        png = charts / name
        assert png.is_file(), sorted(p.name for p in charts.glob("*.png"))
        digests.add(hashlib.sha256(png.read_bytes()).hexdigest())
    assert len(digests) == 3, (
        "distinct physical disk measurements rendered identical graphs"
    )

    png_files = inject_perfmon_charts.scan_chart_folder(charts)
    by_section = inject_perfmon_charts.section_pngs_for_append(
        inject_perfmon_charts.map_patterns_to_pngs(png_files)
    )
    queue_pngs = [p.name for p in by_section.get("Storage Queue Depth", [])]
    for name in names:
        assert name in queue_pngs


def test_combined_disk_instance_is_not_cloned_per_drive(tmp_path) -> None:
    """Regression: one measured series for a combined instance (one physical
    disk hosting several volumes) must produce exactly one graph, never
    per-drive copies of the same visual."""
    values = [float(index % 4) for index in range(30)]
    csv_path = tmp_path / "combined.csv"
    _write_relog_csv(
        csv_path,
        {r"\\BFTEST\PhysicalDisk(0 C: E: F:)\Current Disk Queue Length": values},
    )
    charts = _run_perfmon_charts_on_csv(csv_path, tmp_path / "combined.xlsx")

    queue_pngs = sorted(p.name for p in charts.glob("*Current_Disk_Queue_Length*.png"))
    assert queue_pngs == ["PhysicalDisk_0_C_E_F_Current_Disk_Queue_Length.png"], (
        queue_pngs
    )


def test_avg_disk_queue_is_scored_charted_and_placed(tmp_path) -> None:
    """M4, 12-11-2026: Storage Queue Depth reads Current and Avg. Disk Queue
    Length and takes its worst counter. Both charts go under the area,
    Current first, _Total before each disk."""
    quiet = [0.1 + 0.1 * (index % 3) for index in range(30)]
    busy = [3.0 + 0.5 * (index % 2) for index in range(30)]
    csv_path = tmp_path / "queues.csv"
    _write_relog_csv(
        csv_path,
        {
            r"\\BFTEST\PhysicalDisk(_Total)\Current Disk Queue Length": quiet,
            r"\\BFTEST\PhysicalDisk(0 C:)\Current Disk Queue Length": quiet,
            r"\\BFTEST\PhysicalDisk(_Total)\Avg. Disk Queue Length": busy,
            r"\\BFTEST\PhysicalDisk(0 C:)\Avg. Disk Queue Length": busy,
        },
    )
    charts = _run_perfmon_charts_on_csv(csv_path, tmp_path / "queues.xlsx")

    observations = json.loads(
        (charts / "perfmon_observations.json").read_text(encoding="utf-8")
    )
    queue = observations["sections"]["Storage Queue Depth"]
    assert queue["status"] == "Critical"
    assert queue["worst_counter"].endswith("_Avg_Disk_Queue_Length")
    assert len(queue["counters"]) == 4

    png_files = inject_perfmon_charts.scan_chart_folder(charts)
    by_section = inject_perfmon_charts.section_pngs_for_append(
        inject_perfmon_charts.map_patterns_to_pngs(png_files)
    )
    assert [p.name for p in by_section["Storage Queue Depth"]] == [
        "PhysicalDisk_Total_Current_Disk_Queue_Length.png",
        "PhysicalDisk_0_C_Current_Disk_Queue_Length.png",
        "PhysicalDisk_Total_Avg_Disk_Queue_Length.png",
        "PhysicalDisk_0_C_Avg_Disk_Queue_Length.png",
    ]


def test_csv_input_reads_only_the_counters_a_blg_run_extracts(tmp_path) -> None:
    """M4, 12-11-2026: a full relog CSV gives the same counter set as a BLG
    run, so the two input paths give one result."""
    values = [0.5, 0.6]
    csv_path = tmp_path / "full.csv"
    _write_relog_csv(
        csv_path,
        {
            r"\\BFTEST\PhysicalDisk(0 C:)\Current Disk Queue Length": values,
            r"\\BFTEST\PhysicalDisk(0 C:)\Avg. Disk Queue Length": values,
            r"\\BFTEST\PhysicalDisk(0 C:)\Avg. Disk Read Queue Length": values,
            r"\\BFTEST\LogicalDisk(C:)\Current Disk Queue Length": values,
            r"\\BFTEST\Memory\Available MBytes": values,
            r"\\BFTEST\System\Processor Queue Length": values,
        },
    )

    df, counter_cols = get_perfmon_charts.load_and_normalize(str(csv_path))

    assert counter_cols == [
        "PhysicalDisk_0_C_Current_Disk_Queue_Length",
        "PhysicalDisk_0_C_Avg_Disk_Queue_Length",
        "System_Processor_Queue_Length",
    ]
    assert "LogicalDisk_C_Current_Disk_Queue_Length" not in df.columns
    assert "Memory_Available_MBytes" not in df.columns


def test_equal_counters_name_the_total_instance_whatever_the_input_order() -> None:
    """A BLG run and a CSV list instances in different orders. On a 1-disk
    host the _Total and per-disk queues are equal, so both inputs must name
    the same worst counter."""

    def finding(counter: str) -> dict:
        return {
            "Counter": counter,
            "Status": "Critical",
            "Average": 2.6,
            "Maximum": 67.8,
            "Violations": 8,
            "ViolationPercent": 13.56,
            "Warnings": 0,
            "Samples": 59,
            "Threshold": "<= 1 per disk x 1 disks = <= 1",
        }

    total = finding("PhysicalDisk_Total_Avg_Disk_Queue_Length")
    disk = finding("PhysicalDisk_0_C_E_F_Avg_Disk_Queue_Length")
    for order in ([total, disk], [disk, total]):
        observations = get_perfmon_charts.build_perfmon_observations(order, [])
        queue = observations["sections"]["Storage Queue Depth"]
        assert queue["worst_counter"] == total["Counter"]
        assert observations["summary"]["priority_items"][0].startswith(total["Counter"])


def test_perfmon_section_alias_finds_storage_operations_heading() -> None:
    assert (
        inject_perfmon_charts.perfmon_section_key_for_text(
            "Disk Transfers/sec (By Drive / Physical)"
        )
        == "Storage Operations"
    )


@pytest.mark.parametrize(
    "heading",
    [
        "Current Disk Queue Length (By Drive / Physical)",
        "Disk Queue Length (By Drive / Physical)",
    ],
)
def test_queue_chart_heading_maps_before_and_after_rename(heading: str) -> None:
    """M4, 12-11-2026: the template heading can be renamed in either order."""
    assert inject_perfmon_charts.perfmon_section_key_for_text(heading) == (
        "Storage Queue Depth"
    )
    cpu_heading = inject_perfmon_charts.perfmon_section_key_for_text(
        "Processor Queue Length"
    )
    assert cpu_heading == "CPU Latency"


@pytest.mark.parametrize(
    "heading", ["Packets Received Errors", "Packet Errors and Discards"]
)
def test_network_chart_heading_anchors_the_charts_before_and_after_rename(
    heading: str,
) -> None:
    """P5, 12-11-2026: the template heading can be renamed in either order.

    Both forms map to Network Health, and the charts go under the chart
    heading, not above the Standard line.
    """
    assert inject_perfmon_charts.perfmon_section_key_for_text(heading) == (
        "Network Health"
    )
    chart_heading = (
        '<w:p><w:pPr><w:pStyle w:val="Heading4"/></w:pPr>'
        f"<w:r><w:t>{heading}</w:t></w:r></w:p>"
    )
    doc_xml = (
        '<w:p><w:pPr><w:pStyle w:val="Heading2"/></w:pPr>'
        "<w:r><w:t>PerfMon Counters Analysis</w:t></w:r></w:p>"
        '<w:p><w:pPr><w:pStyle w:val="Heading3"/></w:pPr>'
        "<w:r><w:t>Network Health</w:t></w:r></w:p>"
        "<w:p><w:r><w:t>Standard: All values should be a flat line near zero."
        "</w:t></w:r></w:p>"
        "<w:p><w:r><w:t>Observation: Your observations go here.</w:t></w:r></w:p>"
        + chart_heading
        + '<w:p><w:pPr><w:pStyle w:val="Heading3"/></w:pPr>'
        "<w:r><w:t>Memory Health</w:t></w:r></w:p>"
    )

    _rids, insert_points, _media = inject_perfmon_charts.discover_perfmon_sections(
        doc_xml, "<Relationships></Relationships>"
    )

    assert insert_points["Network Health"] == (
        doc_xml.index(chart_heading) + len(chart_heading)
    )


def test_perfmon_duplicate_placeholder_rids_are_tracked_by_occurrence() -> None:
    doc_xml = (
        '<w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr>'
        "<w:r><w:t>PerfMon Counters Analysis</w:t></w:r></w:p>"
        '<w:p><w:pPr><w:pStyle w:val="Heading3"/></w:pPr>'
        "<w:r><w:t>Storage Latency</w:t></w:r></w:p>"
        '<w:p><w:r><w:drawing><a:blip r:embed="rId24"/>'
        "</w:drawing></w:r></w:p>"
        '<w:p><w:pPr><w:pStyle w:val="Heading3"/></w:pPr>'
        "<w:r><w:t>Storage Operations</w:t></w:r></w:p>"
        '<w:p><w:pPr><w:pStyle w:val="Heading4"/></w:pPr>'
        "<w:r><w:t>Disk Transfers/sec (By Drive / Physical)</w:t></w:r></w:p>"
        '<w:p><w:r><w:drawing><a:blip r:embed="rId24"/>'
        "</w:drawing></w:r></w:p>"
    )
    rels_xml = (
        "<Relationships>"
        '<Relationship Id="rId24" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" '
        'Target="media/image24.tiff"/>'
        "</Relationships>"
    )

    section_rids, _insert_points, _media = (
        inject_perfmon_charts.discover_perfmon_sections(doc_xml, rels_xml)
    )

    latency_token = section_rids["Storage Latency"][0]
    operations_token = section_rids["Storage Operations"][0]
    assert latency_token != operations_token
    assert inject_perfmon_charts.split_placeholder_token(latency_token)[0] == "rId24"
    assert inject_perfmon_charts.split_placeholder_token(operations_token)[0] == "rId24"

    pattern_to_pngs = OrderedDict(
        (pattern, [])
        for patterns in inject_perfmon_charts.SECTION_COUNTER_MAP.values()
        for pattern in patterns
    )
    pattern_to_pngs["*PhysicalDisk_*_Avg_Disk_ms_Transfer*"] = [Path("latency.png")]
    pattern_to_pngs["*PhysicalDisk_*_Disk_Transfers_sec*"] = [Path("operations.png")]

    mapped, extras = inject_perfmon_charts.build_rid_to_png_map(
        section_rids, pattern_to_pngs
    )

    assert mapped[latency_token] == Path("latency.png")
    assert mapped[operations_token] == Path("operations.png")
    assert not extras


def test_perfmon_discovery_stops_before_about_bigfix_images() -> None:
    doc_xml = (
        '<w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr>'
        "<w:r><w:t>PerfMon Counters Analysis</w:t></w:r></w:p>"
        '<w:p><w:pPr><w:pStyle w:val="Heading3"/></w:pPr>'
        "<w:r><w:t>Network Health</w:t></w:r></w:p>"
        '<w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr>'
        "<w:r><w:t>About BigFix</w:t></w:r></w:p>"
        '<w:p><w:r><w:drawing><a:blip r:embed="rId24"/>'
        "</w:drawing></w:r></w:p>"
    )
    rels_xml = (
        "<Relationships>"
        '<Relationship Id="rId24" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" '
        'Target="media/about-bigfix.png"/>'
        "</Relationships>"
    )

    section_rids, _insert_points, _media = (
        inject_perfmon_charts.discover_perfmon_sections(doc_xml, rels_xml)
    )

    assert section_rids["Network Health"] == []


def test_relationship_id_to_media_accepts_word_target_variants() -> None:
    rels_xml = """
    <Relationships>
      <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" Target="media/image1.png"/>
      <Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" Target="../media/image2.tiff"/>
      <Relationship Id="rId3" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" Target="word/media/image3.jpeg"/>
    </Relationships>
    """

    assert inject_perfmon_charts.relationship_id_to_media(rels_xml) == {
        "rId1": "image1.png",
        "rId2": "image2.tiff",
        "rId3": "image3.jpeg",
    }


def test_perfmon_scorecard_score() -> None:
    counts = {"PASS": 2, "ADVISORY": 1, "FAIL": 1, "CANNOT VERIFY": 0}

    score = inject_perfmon_charts.perfmon_section_score(counts)

    assert score == 64
    assert (
        inject_perfmon_charts.perfmon_section_score(
            {"PASS": 0, "ADVISORY": 0, "FAIL": 0, "CANNOT VERIFY": 0}
        )
        is None
    )
    # The unused five-band rating was removed (12-17-2026). The report and the
    # scorecard print three bands and nothing read the other two.
    assert not hasattr(inject_perfmon_charts, "perfmon_rating")


def test_perfmon_section_source_id_maps_counter_areas() -> None:
    assert (
        inject_perfmon_charts.perfmon_section_source_id("Storage Latency") == "PRF-INF-02"
    )
    assert (
        inject_perfmon_charts.perfmon_section_source_id("CPU Privileged Time")
        == "PRF-INF-06"
    )
    assert (
        inject_perfmon_charts.perfmon_section_source_id("Memory Health") == "PRF-INF-09"
    )


def test_perfmon_automated_findings_table_matches_scorecard_ids() -> None:
    observations = {
        "sections": {
            "Storage Latency": {
                "section": "Storage Latency",
                "status": "Critical",
                "average": 2.05,
                "maximum": 40.7,
                "violations": 4,
                "samples": 59,
                "unit": " ms",
                "limit_text": "a limit of 1 ms",
            },
            "CPU Utilization": {
                "section": "CPU Utilization",
                "status": "Warning",
                "average": 40.3,
                "maximum": 65.9,
                "warnings": 33,
                "samples": 59,
                "unit": "%",
                "limit_text": "the virtual machine range of 50% to 80%",
                "range_floor": "50",
            },
            "CPU Privileged Time": {"section": "CPU Privileged Time", "status": "OK"},
            "Network Health": {
                "section": "Network Health",
                "status": "Critical",
                "average": 0.5,
                "maximum": 3,
                "violations": 6,
                "samples": 59,
                "per_sample": True,
            },
            "Memory Health": {
                "section": "Memory Health",
                "status": "Not Available",
                "threshold": (
                    "Page file in use should be <= 5% of physical memory. Physical "
                    "memory was not supplied, so this area cannot be verified. Cannot "
                    "Verify earns 25 points in the score."
                ),
            },
        }
    }

    assert inject_perfmon_charts.perfmon_automated_finding_rows(observations) == [
        (
            "PRF-INF-02",
            "Storage Latency",
            "Fail. Capture average 2.05 ms. Limit 1 ms. See Storage Latency.",
        ),
        (
            "PRF-INF-04",
            "CPU Utilization",
            "Advisory. Capture average 40.3%. Virtual machine range 50% to 80%. "
            "See CPU Utilization.",
        ),
        (
            "PRF-INF-07",
            "Network Health",
            "Fail. Increase in 6 of 59 readings. See Network Health.",
        ),
        (
            "PRF-INF-09",
            "Memory Health",
            "Cannot Verify. Page file in use should be 5% or less of physical memory. "
            "Physical memory was not supplied, so this area cannot be verified. Cannot "
            "Verify earns 25 points in the score. See Memory Health.",
        ),
    ]
    xml = inject_perfmon_charts.build_perfmon_automated_findings_table_xml(observations)
    assert "Findings" in re.findall(r"<w:t[^>]*>(.*?)</w:t>", xml)
    assert "Finding ID" in xml
    assert "Area" in xml
    assert "Review Context" in xml
    assert "PRF-INF-07" in xml
    assert "PRF-INF-09" in xml
    assert "Capture average 2.05 ms." in xml
    assert "CPU Privileged Time" not in xml
    assert (
        inject_perfmon_charts.build_perfmon_automated_findings_table_xml(
            {"sections": {"CPU": {"section": "CPU Utilization", "status": "OK"}}}
        )
        == ""
    )


def test_perfmon_scorecard_payload_carries_finding_summary(
    monkeypatch, tmp_path: Path
) -> None:
    from Lib.Design import html_charts

    captured: dict[str, object] = {}

    def fake_render_chart(chart, data, output_path):
        captured["chart"] = chart
        captured["data"] = data
        Path(output_path).write_bytes(_TINY_PNG)

    monkeypatch.setattr(html_charts, "render_chart", fake_render_chart)

    output = tmp_path / "perfmon.png"
    result = inject_perfmon_charts.render_perfmon_scorecard(
        {
            "sections": {
                "CPU Utilization": {
                    "section": "CPU Utilization",
                    "status": "OK",
                    "average": 22,
                    "threshold": "<= 80%",
                },
                "Disk Latency": {
                    "section": "Disk Latency",
                    "status": "Critical",
                    "average": 24,
                    "threshold": "<= 20 ms",
                },
                "Memory Health": {
                    "section": "Memory Health",
                    "status": "Warning",
                    "average": 8,
                    "threshold": "<= 5%",
                },
            }
        },
        output,
    )

    assert result == output
    assert captured["chart"] == "perfmon"
    data = captured["data"]
    assert data["findingsSummary"] == {
        "total": 2,
        "critical": 1,
        "warning": 1,
        "cannotVerify": 0,
    }
    assert data["findingIds"] == ["PRF-INF-02", "PRF-INF-09"]
    assert [counter[3] for counter in data["counters"]] == ["pass", "fail", "warn"]


def test_insert_perfmon_scorecard_skips_toc_entry() -> None:
    doc_xml = (
        "<w:document><w:body>"
        '<w:p><w:r><w:instrText>TOC \\o "1-3"</w:instrText></w:r></w:p>'
        "<w:p><w:r><w:instrText>PAGEREF _Toc456 \\h</w:instrText></w:r>"
        "<w:r><w:t>PerfMon Counters Analysis</w:t></w:r></w:p>"
        '<w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr><w:r><w:t>PerfMon Counters Analysis</w:t></w:r></w:p>'
        "<w:p><w:r><w:t>Intro paragraph.</w:t></w:r></w:p>"
        "</w:body></w:document>"
    )

    updated = inject_perfmon_charts.insert_perfmon_scorecard_xml(
        doc_xml,
        "rId99",
        Path("PerfMon_Counters_Analysis_Scorecard.png"),
        9100,
    )

    assert inject_perfmon_charts.PERFMON_SCORECARD_TITLE in updated
    assert updated.index(inject_perfmon_charts.PERFMON_SCORECARD_TITLE) > updated.index(
        '<w:p><w:pPr><w:pStyle w:val="Heading1"'
    )
    assert updated.index(inject_perfmon_charts.PERFMON_SCORECARD_TITLE) < updated.index(
        "Intro paragraph."
    )
    assert "How This Score Is Calculated" in updated
    score_heading = updated[: updated.index("How This Score Is Calculated")]
    assert score_heading.rfind('<w:pStyle w:val="Heading3"/>') > score_heading.rfind(
        "<w:p>"
    )
    assert "Advisory% x 55" in updated
    assert updated.index(inject_perfmon_charts.PERFMON_SCORECARD_TITLE) < updated.index(
        "How This Score Is Calculated"
    )
    assert updated.index("How This Score Is Calculated") < updated.index(
        "Intro paragraph."
    )


def test_append_perfmon_capture_section_adds_supplemental_content(
    monkeypatch, tmp_path: Path
) -> None:
    chart_folder = tmp_path / "charts"
    chart_folder.mkdir()
    (chart_folder / "Processor_Total_Processor_Time.png").write_bytes(_TINY_PNG)
    (chart_folder / "perfmon_observations.json").write_text(
        json.dumps(
            {
                "environment": {"Analyzed System": "BFSQL01"},
                "summary": {
                    "lines": ["Additional capture reviewed SQL server counters."],
                    "status_counts": {"Critical": 1},
                },
                "sections": {
                    "CPU Utilization": {
                        "section": "CPU Utilization",
                        "status": "Critical",
                        "observation": "CPU utilization exceeded the guide threshold.",
                        "evidence": "Peak processor time was 92%.",
                    }
                },
            }
        ),
        encoding="utf-8",
    )
    template = tmp_path / "template.docx"
    output = tmp_path / "output.docx"
    doc = Document()
    doc.add_heading("PerfMon Counters Analysis", level=1)
    doc.add_paragraph("Primary PerfMon content.")
    doc.add_heading("Next Section", level=1)
    doc.save(str(template))

    monkeypatch.setattr(
        inject_perfmon_charts,
        "render_perfmon_scorecard",
        lambda _observations, _output_path: None,
    )

    inject_perfmon_charts.append_perfmon_capture_section(
        chart_folder,
        template,
        output,
        section_title="Additional PerfMon Capture",
        include_automated_findings=True,
    )

    with ZipFile(output) as zf:
        doc_xml = zf.read("word/document.xml").decode("utf-8")
        media_files = [name for name in zf.namelist() if name.startswith("word/media/")]

    heading = "Additional PerfMon Capture (BFSQL01)"
    assert doc_xml.index(heading) < doc_xml.index("Next Section")
    assert doc_xml.index(heading) < doc_xml.rindex("CPU Utilization")
    assert "CPU Utilization" in doc_xml
    assert doc_xml.index("Findings") < doc_xml.index("PRF-INF-04")
    assert doc_xml.index("PRF-INF-04") < doc_xml.rindex("CPU Utilization")
    evidence = doc_xml.index("CPU utilization exceeded the guide threshold.")
    action = doc_xml.index("Ask the server team which process used the most CPU")
    assert evidence < action < doc_xml.index("Next Section")
    assert "Repeat the PerfMon capture under a comparable workload" in doc_xml
    assert any("perfmon_supplemental_" in name for name in media_files)

    report = Document(output)
    findings = next(
        table for table in report.tables if table.cell(0, 0).text == "Finding ID"
    )
    # One paragraph per action (approved 12-17-2026).
    status, context, label, *actions = findings.cell(1, 2).paragraphs
    assert status.text == "Fail."
    assert status.runs[0].bold
    assert (
        context.text
        == "CPU utilization exceeded the guide threshold. See CPU Utilization."
    )
    assert label.text == "Recommended action"
    assert label.runs[0].bold
    assert label.paragraph_format.keep_with_next
    assert [action.text for action in actions] == [
        "Ask the server team which process used the most CPU during the busy period.",
        "Tune that process or stagger competing jobs.",
        "If CPU is still saturated under expected load, review adding capacity.",
    ]


def test_append_perfmon_capture_section_marks_a_missing_server_name(
    monkeypatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(
        inject_perfmon_charts,
        "render_perfmon_scorecard",
        lambda _observations, _output_path: None,
    )
    for index, environment in enumerate(({}, {"Analyzed System": "Not detected"})):
        case = tmp_path / f"case{index}"
        chart_folder = case / "charts"
        chart_folder.mkdir(parents=True)
        (chart_folder / "Processor_Total_Processor_Time.png").write_bytes(_TINY_PNG)
        (chart_folder / "perfmon_observations.json").write_text(
            json.dumps({"environment": environment, "summary": {}, "sections": {}}),
            encoding="utf-8",
        )
        template = case / "template.docx"
        output = case / "output.docx"
        doc = Document()
        doc.add_heading("PerfMon Counters Analysis", level=1)
        doc.save(str(template))

        inject_perfmon_charts.append_perfmon_capture_section(
            chart_folder, template, output, section_title="PerfMon Capture 1"
        )

        with ZipFile(output) as zf:
            doc_xml = zf.read("word/document.xml").decode("utf-8")
        assert doc_xml.index("PerfMon Capture 1") < doc_xml.index(
            "<w:r><w:t>Server name missing</w:t>"
        )


def test_perfmon_scorecard_no_data_behavior() -> None:
    rows = inject_perfmon_charts.aggregate_perfmon_scorecard({"sections": {}})

    assert all(sum(counts.values()) == 0 for counts in rows.values())
    assert inject_perfmon_charts.perfmon_overall_score(rows) is None


def test_analyze_counts_a_spike_the_chart_clips() -> None:
    """One reading far above the limit is a violation even when the chart clips it."""
    counter = "Processor_Total_Privileged_Time"
    values = [2.0] * 100 + [60.0]
    df = pd.DataFrame(
        {
            "Time": pd.date_range("2026-08-18 07:00:00", periods=len(values), freq="min"),
            counter: values,
        }
    )

    chart_df, findings = get_perfmon_charts.analyze(
        df,
        [counter],
        memory_gb=0,
        disk_count=0,
        vm=False,
        rolling_window=10,
        pct=0.98,
        pad=1.15,
        sample_start_str="08-18-2026 07:00",
        sample_end_str="08-18-2026 08:40",
        mem_src="Parameter Supplied",
        cpu_src="Parameter Supplied",
        disk_src="Parameter Supplied",
    )

    finding = findings[0]
    assert finding["Maximum"] == 60.0
    assert finding["Violations"] == 1
    assert finding["Samples"] == len(values)
    # The average is still low, so the counter itself is not failed by one spike.
    assert finding["Status"] == "OK"
    # The chart still clips the spike for display.
    assert chart_df[counter].max() < 60.0


# --- 10-18 review wording -------------------------------------------------------------


def _supplied_cpu_and_unsupplied_memory_findings() -> list[dict]:
    df = pd.DataFrame(
        {
            "Time": pd.date_range("2026-08-18 07:00", periods=5, freq="min"),
            "System_Processor_Queue_Length": [1, 2, 1, 2, 1],
            "Paging_File_Total_Usage_Peak": [3, 3, 3, 3, 3],
        }
    )
    _chart_df, findings = get_perfmon_charts.analyze(
        df,
        ["System_Processor_Queue_Length", "Paging_File_Total_Usage_Peak"],
        memory_gb=0,
        disk_count=0,
        vm=False,
        rolling_window=10,
        pct=0.98,
        pad=1.15,
        sample_start_str="08-18-2026 07:00",
        sample_end_str="08-18-2026 07:04",
        mem_src="Not supplied",
        cpu_src="Parameter Supplied",
        disk_src="Parameter Supplied",
    )
    return findings


def test_unsupplied_memory_priority_item_names_the_reason() -> None:
    observations = get_perfmon_charts.build_perfmon_observations(
        _supplied_cpu_and_unsupplied_memory_findings(), []
    )

    assert observations["summary"]["priority_items"] == [
        "Paging_File_Total_Usage_Peak - Cannot Verify; physical memory was not supplied"
    ]


def test_cpu_latency_threshold_is_fixed_and_adds_no_caveat() -> None:
    """P2, 12-11-2026: the CPU Latency limit is fixed at 4. A supplied
    processor count does not change it, so it adds no caveat."""
    findings = _supplied_cpu_and_unsupplied_memory_findings()
    observations = get_perfmon_charts.build_perfmon_observations(findings, [])

    queue = next(f for f in findings if f["Counter"] == "System_Processor_Queue_Length")
    assert "Confidence" not in queue
    assert queue["ThresholdSource"] == "Fixed NFR threshold"
    text = observations["sections"]["CPU Latency"]["observation"]
    assert "onfidence" not in text


def _disk_queue_observation(counter: str) -> tuple[dict, str]:
    df = pd.DataFrame(
        {
            "Time": pd.date_range("2026-08-18 07:00", periods=3, freq="min"),
            counter: [0.2, 0.4, 0.3],
        }
    )
    _chart_df, findings = get_perfmon_charts.analyze(
        df,
        [counter],
        memory_gb=12,
        disk_count=2,
        vm=False,
        rolling_window=10,
        pct=0.98,
        pad=1.15,
        sample_start_str="08-18-2026 07:00",
        sample_end_str="08-18-2026 07:02",
        mem_src="Parameter Supplied",
        cpu_src="Parameter Supplied",
        disk_src="Parameter Supplied",
    )
    observations = get_perfmon_charts.build_perfmon_observations(findings, [])
    return findings[0], observations["sections"]["Storage Queue Depth"]["observation"]


def test_total_disk_queue_names_the_supplied_disk_count_as_its_source() -> None:
    """The _Total queue limit scales with the supplied disk count."""
    finding, text = _disk_queue_observation(
        "PhysicalDisk_Total_Current_Disk_Queue_Length"
    )

    assert "Confidence" not in finding
    assert finding["ThresholdSource"] == "Disk context: Parameter Supplied"
    # Duncan, 12-17-2026: the report gives no confidence rating. The
    # workbook's Environment sheet records where each hardware value came from.
    assert "onfidence" not in text
    assert "inferred or not supplied" not in text


def test_per_disk_queue_has_no_caveat() -> None:
    """A per-disk queue limit is fixed at 1, whatever the disk count."""
    finding, text = _disk_queue_observation("PhysicalDisk_0_C_Current_Disk_Queue_Length")

    assert "Confidence" not in finding
    assert finding["ThresholdSource"] == "Fixed threshold"
    assert "onfidence" not in text


def test_hardware_context_reads_not_supplied_once() -> None:
    xml = inject_perfmon_charts.build_perfmon_hardware_context_xml(
        {
            "environment": {
                "Logical Processor Count": 4,
                "Logical Processor Source": "Detected from BLG",
                "Analyzed System Physical Memory (GB)": "Not supplied",
                "Physical Memory Source": "Not supplied",
            }
        }
    )

    assert "Not supplied GB" not in xml
    assert "(Not supplied)" not in xml
    assert "Not supplied" in xml


def test_scorecard_counts_cannot_verify_apart_from_critical(
    monkeypatch, tmp_path: Path
) -> None:
    from Lib.Design import html_charts

    captured: dict[str, object] = {}

    def fake_render_chart(chart, data, output_path):
        captured["data"] = data
        Path(output_path).write_bytes(_TINY_PNG)

    monkeypatch.setattr(html_charts, "render_chart", fake_render_chart)

    inject_perfmon_charts.render_perfmon_scorecard(
        {
            "sections": {
                "Disk Latency": {
                    "section": "Disk Latency",
                    "status": "Critical",
                    "average": 24,
                    "threshold": "<= 20 ms",
                },
                "Memory Health": {
                    "section": "Memory Health",
                    "status": "Not Available",
                    "average": None,
                    "threshold": "<= 5%",
                },
            }
        },
        tmp_path / "perfmon.png",
    )

    assert captured["data"]["findingsSummary"] == {
        "total": 2,
        "critical": 1,
        "warning": 0,
        "cannotVerify": 1,
    }


@pytest.mark.parametrize(("area_level", "expected"), [(4, 5), (3, 4)])
def test_affected_counters_heading_sits_one_level_below_its_area(
    area_level: int, expected: int
) -> None:
    """The Full Report areas are Heading 4 and the Mini Report areas Heading 3.
    A counter heading under an area matches the same area and must not reset
    the level."""
    doc_xml = (
        "<w:document><w:body>"
        '<w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr>'
        "<w:r><w:t>PerfMon Counters Analysis</w:t></w:r></w:p>"
        f'<w:p><w:pPr><w:pStyle w:val="Heading{area_level}"/></w:pPr>'
        "<w:r><w:t>Storage Latency</w:t></w:r></w:p>"
        f'<w:p><w:pPr><w:pStyle w:val="Heading{area_level + 1}"/></w:pPr>'
        "<w:r><w:t>Avg. Disk sec/Transfer (By Drive / Physical)</w:t></w:r></w:p>"
        "<w:p><w:r><w:t>Observation: Your observations go here.</w:t></w:r></w:p>"
        "</w:body></w:document>"
    )
    observations = {
        "sections": {
            "Storage Latency": {
                "status": "Critical",
                "observation": "The standard was not met for this capture window.",
                "counters_detail": [
                    {
                        "counter": "PhysicalDisk_Total_Avg_Disk_ms_Transfer",
                        "status": "Critical",
                        "average": 2.05,
                    }
                ],
            }
        }
    }

    updated = inject_perfmon_charts.replace_observation_placeholders(
        doc_xml, observations
    )

    assert (
        f'<w:pStyle w:val="Heading{expected}"/></w:pPr><w:r><w:rPr><w:b/></w:rPr>'
        "<w:t>Affected Counters Requiring Review</w:t>"
    ) in updated


def _heading_at(doc_xml: str, text: str, level: int) -> int:
    match = re.search(
        rf'Heading{level}"/>(?:(?!</w:p>).)*<w:t>{re.escape(text)}</w:t>',
        doc_xml,
        flags=re.DOTALL,
    )
    assert match, (text, level)
    return match.start()


def test_append_capture_follows_the_section_7_order(monkeypatch, tmp_path: Path) -> None:
    chart_folder = tmp_path / "charts"
    chart_folder.mkdir()
    (chart_folder / "Processor_Total_Processor_Time.png").write_bytes(_TINY_PNG)
    (chart_folder / "perfmon_observations.json").write_text(
        json.dumps(
            {
                "environment": {
                    "Analyzed System": "BFSQL01",
                    "Logical Processor Count": 8,
                    "Logical Processor Source": "Parameter Supplied",
                },
                "summary": {
                    "lines": [
                        "Of the 1 counters reviewed, 1 did not meet the standard.",
                        "Analyzed system: BFSQL01.",
                        "Highest-priority review items:",
                    ],
                    "priority_items": ["Processor_Total_Processor_Time - Critical"],
                },
                "sections": {
                    "CPU Utilization": {
                        "section": "CPU Utilization",
                        "status": "Critical",
                        "observation": "CPU utilization was over the limit.",
                    }
                },
            }
        ),
        encoding="utf-8",
    )
    scorecard = tmp_path / "scorecard.png"
    scorecard.write_bytes(_TINY_PNG)
    template = tmp_path / "template.docx"
    output = tmp_path / "output.docx"
    doc = Document()
    doc.add_heading("PerfMon Counters Analysis", level=1)
    doc.add_heading("Next Section", level=1)
    doc.save(str(template))
    monkeypatch.setattr(
        inject_perfmon_charts,
        "render_perfmon_scorecard",
        lambda _observations, _output_path: scorecard,
    )

    inject_perfmon_charts.append_perfmon_capture_section(
        chart_folder, template, output, include_automated_findings=True
    )

    with ZipFile(output) as zf:
        doc_xml = zf.read("word/document.xml").decode("utf-8")
    positions = [
        doc_xml.index("How This Score Is Calculated"),
        _heading_at(doc_xml, "Assessment by Area", 3),
        _heading_at(doc_xml, "Findings", 3),
        _heading_at(doc_xml, "Capture Summary", 3),
        doc_xml.index("Of the 1 counters reviewed"),
        doc_xml.index("Analyzed system: BFSQL01."),
        doc_xml.index("Hardware / Context"),
        _heading_at(doc_xml, "CPU Utilization", 3),
        doc_xml.index("Next Section"),
    ]
    assert positions == sorted(positions)
    for gone in (
        "Priority Review Items",
        "Processor_Total_Processor_Time - Critical",
        "PerfMon Hardware Context",
        "PerfMon Review Summary",
    ):
        assert gone not in doc_xml


def test_full_report_puts_assessment_by_area_after_the_last_area() -> None:
    def heading(text: str, level: int) -> str:
        return inject_perfmon_charts.heading_paragraph_xml(text, level=level)

    doc_xml = (
        "<w:document><w:body>"
        + heading("PerfMon Counters Analysis", 2)
        + heading("General Observations", 3)
        + heading("Storage Queue Depth", 4)
        + "<w:p><w:r><w:t>First area.</w:t></w:r></w:p>"
        + heading("Memory Health", 4)
        + "<w:p><w:r><w:t>Last area.</w:t></w:r></w:p>"
        + heading("Client Performance Analysis", 2)
        + "</w:body></w:document>"
    )
    observations = {
        "sections": {"Memory Health": {"status": "OK", "threshold": "<= 70%"}}
    }

    updated = inject_perfmon_charts.insert_perfmon_assessment(doc_xml, observations)

    assert (
        updated.index("Last area.")
        < _heading_at(updated, "Assessment by Area", 4)
        < updated.index("Client Performance Analysis")
    )
    assert "<w:tbl>" in updated
    again = inject_perfmon_charts.insert_perfmon_assessment(updated, observations)
    assert again.count("Assessment by Area") == 1


@pytest.mark.parametrize(
    "over,total,percentage", [(60, 60, 100), (48, 60, 80), (10, 100, 10)]
)
def test_critical_observation_states_measured_counts_without_estimating_duration(
    over, total, percentage
):
    finding = {
        "Counter": "Processor_Total_Privileged_Time",
        "Status": "Critical",
        "Average": 8.1,
        "Maximum": 12.2,
        "Violations": over,
        "ViolationPercent": percentage,
        "Warnings": 0,
        "WarningPercent": 0,
        "Samples": total,
        "Threshold": "<= 5%",
        "PeakViolationWindow": "06-14-2026 10:00 - 06-14-2026 11:00",
    }
    original = dict(finding)
    result = get_perfmon_charts.observation_for_findings("CPU Privileged Time", [finding])
    text = result["observation"]
    assert (
        f"{over} of {total} readings ({get_perfmon_charts.fmt_number(percentage)}%) were over the limit."
        in text
    )
    # The breach window sentence was dropped (12-17-2026). It ran from the
    # first reading over the limit to the last, which read as one long breach.
    assert "The highest reading was 12.2%." in text
    assert "Breach window" not in text
    assert "most of the capture" not in text
    assert "The other" not in text
    assert finding == original
    assert result["status"] == "Critical"


def _memory_health_observations(status: str = "Critical", peak: float = 13.25) -> dict:
    """The demo capture's Memory Health result, as get_perfmon_charts writes it."""
    finding = {
        "Counter": "Paging_File_Total_Usage_Peak",
        "Category": "Memory",
        "Status": status,
        "Average": None,
        "Maximum": peak,
        "Violations": None,
        "ViolationPercent": None,
        "Warnings": None,
        "WarningPercent": None,
        "Samples": 60,
        "Threshold": ("<= 5% of physical memory. This server has 12\u00a0GB."),
        "ThresholdSource": "Memory context: Parameter Supplied",
        "SampleStart": "06-14-2026 20:17",
        "SampleEnd": "06-14-2026 21:16",
        "PeakViolationWindow": get_perfmon_charts.PEAK_SINCE_RESTART_WINDOW,
        "CaptureMinimum": 7.82,
        "CaptureMaximum": 12.13,
    }
    return get_perfmon_charts.build_perfmon_observations([finding], [])


def test_memory_health_observed_cell_gives_the_peak_and_capture_range() -> None:
    xml = inject_perfmon_charts.build_perfmon_summary_table_xml(
        _memory_health_observations()
    )
    # One short line per figure, each with its unit (12-17-2026).
    assert "Peak since restart 13.2%" in xml
    assert "Capture range 7.8% to 12.1%" in xml
    assert "avg " not in xml
    assert "Capture average" not in xml
    assert "readings over" not in xml


def test_memory_health_counter_line_gives_only_the_peak() -> None:
    section = _memory_health_observations()["sections"]["Memory Health"]
    xml = inject_perfmon_charts.observation_paragraph_xml(section)
    assert "Paging_File_Total_Usage_Peak. Peak since restart 13.2%." in xml
    assert "average" not in xml
    assert "over the limit" not in xml


def test_memory_health_mini_report_row_uses_the_approved_wording() -> None:
    rows = [
        row
        for row in inject_perfmon_charts.perfmon_automated_finding_rows(
            _memory_health_observations()
        )
        if row[0] == "PRF-INF-09"
    ]
    assert rows == [
        (
            "PRF-INF-09",
            "Memory Health",
            "Fail. Page file use peaked at 13.2% of physical memory since the last "
            "restart. The limit is 5%. See Memory Health.",
        )
    ]


def test_memory_health_pass_uses_the_approved_wording() -> None:
    """Approved 12-10-2026: the pass case opens "The standard was met." and
    leaves PRF-INF-09 out of the Mini Report findings."""
    observations = _memory_health_observations(status="OK", peak=3.0)
    text = observations["sections"]["Memory Health"]["observation"]

    assert text.startswith(
        "The standard was met. Page file use peaked at 3.0% of physical memory "
        "since the server last started. The limit is 5%. This counter holds its "
        "peak until the next restart, so the peak may predate the capture. During "
        "the capture, page file use ranged from 7.8% to 12.1% of physical memory."
    )
    assert "averaged" not in text
    assert not [
        row
        for row in inject_perfmon_charts.perfmon_automated_finding_rows(observations)
        if row[0] == "PRF-INF-09"
    ]


def test_memory_health_tile_shows_the_peak_and_names_it(
    monkeypatch, tmp_path: Path
) -> None:
    from Lib.Design import html_charts

    captured: dict[str, object] = {}

    def fake_render_chart(chart, data, output_path):
        captured["data"] = data
        Path(output_path).write_bytes(_TINY_PNG)

    monkeypatch.setattr(html_charts, "render_chart", fake_render_chart)
    inject_perfmon_charts.render_perfmon_scorecard(
        _memory_health_observations(), tmp_path / "perfmon.png"
    )

    data = captured["data"]
    memory = next(row for row in data["counters"] if row[0] == "Memory Health")
    assert memory[1:4] == ["13.2%", "limit 5% (physical memory)", "fail"]
    assert data["peakAreas"] == ["Memory Health"]


def test_cannot_verify_memory_tile_is_not_called_a_peak(
    monkeypatch, tmp_path: Path
) -> None:
    from Lib.Design import html_charts

    captured: dict[str, object] = {}
    monkeypatch.setattr(
        html_charts,
        "render_chart",
        lambda chart, data, path: captured.update(data=data),
    )
    inject_perfmon_charts.render_perfmon_scorecard(
        {
            "sections": {
                "Memory Health": {
                    "section": "Memory Health",
                    "status": "Not Available",
                    "threshold": "Page file in use should be <= 5% of physical memory.",
                }
            }
        },
        tmp_path / "perfmon.png",
    )
    assert captured["data"]["peakAreas"] == []


def test_score_note_says_memory_health_uses_the_peak() -> None:
    xml = inject_perfmon_charts.perfmon_score_method_note_xml()
    assert (
        "Memory Health uses the page file peak since the server last started. "
        "The NFR guide names this counter."
    ) in xml
