# Copyright (c) 2026 Duncan McCalla
# SPDX-License-Identifier: MIT
#
# Master Class Diagnostics Workbench
# See the LICENSE and NOTICE files in the project root for license text and attribution.

"""How a PerfMon counter is judged (approved by Duncan, 12-17-2026).

A counter is read two ways: its average across the capture and its average
in its busiest hour.

    Busiest hour        Capture average     Status
    Within the limit    Within the limit    Pass
    Over the limit      Within the limit    Advisory
    Over the limit      Over the limit      Fail

The capture average alone made the result depend on how long the capture
ran. An hour of slow storage failed a one-hour capture and passed inside a
24-hour one. Eight hours at 100% CPU passed. The busiest hour alone would
fail a server for a nightly backup nobody is waiting on. Two numbers give
the Advisory in between.

Network Health and Memory Health have their own rules. Storage Operations
has no limit and is not scored.
"""

from __future__ import annotations

import re

import get_perfmon_charts as charts
import inject_perfmon_charts as inject
import pandas as pd
import pytest

from Lib.Analysis import perfmon_recommendations as recommendations

CPU = "Processor_Total_Processor_Time"
LATENCY = "PhysicalDisk_Total_Avg_Disk_ms_Transfer"
TRANSFERS = "PhysicalDisk_Total_Disk_Transfers_sec"
DISCARDS = "Network_Interface_Adapter_Packets_Received_Discarded"


def _capture(counter: str, values: list[float], vm: bool = False) -> list[dict]:
    """Run the module's own analysis on one counter read once a minute."""
    times = pd.date_range("2026-06-14 20:00:00", periods=len(values), freq="min")
    df = pd.DataFrame({"Time": times, counter: values})
    _chart, findings = charts.analyze(
        df,
        [counter],
        memory_gb=12,
        disk_count=1,
        vm=vm,
        rolling_window=10,
        pct=0.98,
        pad=1.15,
        sample_start_str=times[0].strftime("%m-%d-%Y %H:%M"),
        sample_end_str=times[-1].strftime("%m-%d-%Y %H:%M"),
        mem_src="Parameter Supplied",
        cpu_src="Parameter Supplied",
        disk_src="Parameter Supplied",
    )
    return findings


def _day_with_busy_hours(quiet: float, busy: float, busy_minutes: int) -> list[float]:
    """A 24-hour capture that is quiet except for one busy stretch."""
    values = [quiet] * 1440
    values[120 : 120 + busy_minutes] = [busy] * busy_minutes
    return values


def _cell_texts(xml: str) -> list[str]:
    return re.findall(r"<w:t(?: [^>]*)?>([^<]*)</w:t>", xml)


# ---- The busiest hour ---------------------------------------------------


def test_a_capture_of_one_hour_or_less_has_no_busiest_hour() -> None:
    # 60 readings a minute apart span 59 minutes. There is no second window
    # to compare, so the capture is judged as one period.
    times = pd.Series(pd.date_range("2026-06-14 20:00", periods=60, freq="min"))
    assert charts.busiest_hour(pd.Series([5.0] * 60), times) is None


def test_the_busiest_hour_is_the_highest_full_window() -> None:
    values = _day_with_busy_hours(quiet=10.0, busy=90.0, busy_minutes=60)
    times = pd.Series(pd.date_range("2026-06-14 20:00", periods=1440, freq="min"))

    busy = charts.busiest_hour(pd.Series(values), times)

    assert busy is not None
    assert busy["average"] == pytest.approx(90.0)
    # The busy stretch runs from 22:00 to 22:59.
    assert busy["end"] == pd.Timestamp("2026-06-14 22:59")
    assert busy["end"] - busy["start"] == charts.BUSIEST_WINDOW


def test_one_high_reading_at_the_start_is_never_an_hour_by_itself() -> None:
    # Only full windows count. A partial window at the start would report
    # the single first reading as an "hour" averaging 100.
    values = [100.0] + [10.0] * 1439
    times = pd.Series(pd.date_range("2026-06-14 20:00", periods=1440, freq="min"))

    busy = charts.busiest_hour(pd.Series(values), times)

    assert busy is not None
    assert busy["average"] == pytest.approx((100.0 + 59 * 10.0) / 60)
    assert busy["start"] >= times.iloc[0]


def test_the_busiest_hour_prints_its_date_once() -> None:
    assert (
        charts.busiest_window_text("06-15-2026 01:00", "06-15-2026 02:00")
        == "06-15-2026 01:00 to 02:00"
    )
    # A window that crosses midnight keeps both dates.
    assert (
        charts.busiest_window_text("06-14-2026 23:30", "06-15-2026 00:30")
        == "06-14-2026 23:30 to 06-15-2026 00:30"
    )


# ---- The two-number rule ------------------------------------------------


@pytest.mark.parametrize(
    ("average", "busiest", "expected"),
    [
        (40.0, 60.0, ("OK", "")),
        (40.0, 95.0, ("Warning", "busiest_hour_over")),
        (85.0, 95.0, ("Critical", "")),
        # One period: the capture average is the only number.
        (40.0, None, ("OK", "")),
        (85.0, None, ("Critical", "")),
    ],
)
def test_two_number_rule_on_a_physical_server(average, busiest, expected) -> None:
    threshold = charts.get_threshold(CPU)
    assert threshold["critical"] == 80
    assert charts.counter_status(average, busiest, threshold) == expected


@pytest.mark.parametrize(
    ("average", "busiest", "expected"),
    [
        # In the 50% to 80% range in the busiest hour.
        (30.0, 65.0, ("OK", "")),
        # Under 50% even in the busiest hour. The VM may have spare vCPUs.
        (30.0, 45.0, ("Warning", "under_floor")),
        (60.0, 95.0, ("Warning", "busiest_hour_over")),
        (85.0, 95.0, ("Critical", "")),
    ],
)
def test_two_number_rule_on_a_virtual_machine(average, busiest, expected) -> None:
    threshold = charts.get_threshold(CPU, vm=True)
    assert threshold["type"] == "range"
    assert charts.counter_status(average, busiest, threshold) == expected


def test_a_nightly_backup_hour_is_advisory_and_not_a_failure() -> None:
    """Duncan, 12-17-2026: an hour of backups at night must not fail."""
    values = _day_with_busy_hours(quiet=0.5, busy=3.0, busy_minutes=60)

    finding = _capture(LATENCY, values)[0]

    assert finding["Status"] == "Warning"
    assert finding["AdvisoryReason"] == "busiest_hour_over"
    assert finding["BusiestHourAverage"] == pytest.approx(3.0)
    assert finding["Average"] == pytest.approx((1380 * 0.5 + 60 * 3.0) / 1440)
    assert finding["BusiestHourStart"] == "06-14-2026 21:59"
    assert finding["BusiestHourEnd"] == "06-14-2026 22:59"


def test_eight_hours_at_full_cpu_no_longer_passes() -> None:
    # The capture average is 40%, within the 80% limit. The old rule passed
    # this with "480 readings were briefly over the limit".
    values = _day_with_busy_hours(quiet=10.0, busy=100.0, busy_minutes=480)

    finding = _capture(CPU, values)[0]

    assert finding["Average"] == pytest.approx(40.0)
    assert finding["BusiestHourAverage"] == pytest.approx(100.0)
    assert finding["Status"] == "Warning"
    assert finding["AdvisoryReason"] == "busiest_hour_over"


def test_a_server_over_the_limit_all_day_fails() -> None:
    finding = _capture(CPU, [90.0] * 1440)[0]

    assert finding["Status"] == "Critical"
    assert finding["AdvisoryReason"] == ""


def test_a_short_capture_is_judged_on_its_average_alone() -> None:
    finding = _capture(LATENCY, [0.5] * 50 + [9.0] * 10)[0]

    assert finding["BusiestHourStart"] == ""
    assert finding["Average"] == pytest.approx((50 * 0.5 + 10 * 9.0) / 60)
    assert finding["Status"] == "Critical"


# ---- Network Health -----------------------------------------------------


@pytest.mark.parametrize(
    ("increases", "samples", "expected"),
    [
        (0, 1439, ("OK", "")),
        (1, 59, ("Warning", "packet_isolated")),
        # Exactly 5% is not "more than 5%".
        (5, 100, ("Warning", "packet_isolated")),
        (6, 100, ("Critical", "")),
    ],
)
def test_packet_counters_fail_only_when_increases_repeat(
    increases, samples, expected
) -> None:
    assert charts.PACKET_FAIL_PERCENT == 5.0
    assert charts.packet_status(increases, samples) == expected


def test_one_discarded_packet_is_advisory() -> None:
    # The counter is cumulative. It steps from 0 to 1 once.
    finding = _capture(DISCARDS, [0.0] * 30 + [1.0] * 30)[0]

    assert finding["Status"] == "Warning"
    assert finding["AdvisoryReason"] == "packet_isolated"
    assert finding["Violations"] == 1
    assert finding["TotalAdded"] == pytest.approx(1.0)

    section = charts.observation_for_findings("Network Health", [finding])
    assert section["observation"].startswith(
        f"This area is Advisory. {DISCARDS} rose in 1 of 59 readings and added "
        "1 packet in total. The guide says these counters should approach zero."
    )


# ---- Storage Operations is not scored -----------------------------------


def test_storage_operations_is_context_and_takes_no_place_in_the_score() -> None:
    finding = _capture(TRANSFERS, [300.0] * 1440)[0]
    assert finding["Status"] == charts.NOT_SCORED

    observations = charts.build_perfmon_observations([finding], [])
    section = observations["sections"]["Storage Operations"]
    assert section["scored"] is False
    assert section["observation"].startswith("Context only. This area is not scored.")
    assert "Storage Operations" in charts.UNSCORED_AREAS

    rows = inject.aggregate_perfmon_scorecard(observations)
    assert sum(rows["Storage Operations"].values()) == 0
    assert inject.perfmon_automated_finding_rows(observations) == [
        row
        for row in inject.perfmon_automated_finding_rows(observations)
        if row[1] != "Storage Operations"
    ]
    table = _cell_texts(inject.build_perfmon_summary_table_xml(observations))
    assert "\u2022 Not scored" in table
    assert "Not scored" in table


def test_the_summary_counts_areas_as_the_scorecard_does() -> None:
    # Two counters in one area are one area. The summary used to count
    # counters while the scorecard counted areas, so the two disagreed.
    ok = _capture(CPU, [40.0] * 1440)[0]
    line = charts.build_perfmon_observations([ok, dict(ok)], [])["summary"]["lines"][0]

    assert line == (
        "Of the 7 scored areas, 1 passed and 6 could not be verified. Each area "
        "takes the status of its worst counter. Storage Operations is context "
        "only and is not scored."
    )


# ---- What the reader sees -----------------------------------------------


def test_status_labels_are_the_reader_facing_words() -> None:
    assert [
        charts.status_label(s) for s in ("OK", "Warning", "Critical", "Not Available")
    ] == ["Pass", "Advisory", "Fail", "Cannot Verify"]
    assert charts.status_label(charts.NOT_SCORED) == "Not scored"


def test_counters_are_named_as_perfmon_names_them() -> None:
    # The cleaned identifier is for column and file names only.
    assert (
        charts.counter_display_name(
            r"\\BFROOT1\PhysicalDisk(_Total)\Avg. Disk sec/Transfer"
        )
        == r"PhysicalDisk(_Total)\Avg. Disk sec/Transfer"
    )


def test_advisory_observation_gives_each_figure_its_own_sentence() -> None:
    values = _day_with_busy_hours(quiet=0.5, busy=3.0, busy_minutes=60)
    finding = _capture(LATENCY, values)[0]

    text = charts.observation_for_findings("Storage Latency", [finding])["observation"]

    assert text.startswith(
        f"This area is Advisory. {LATENCY} averaged 3.00 ms in its busiest hour, "
        "06-14-2026 21:59 to 22:59. The limit is 1 ms. Across the capture it "
        "averaged 0.60 ms, which is within the limit. 60 of 1,440 readings "
        "(4.17%) were over the limit. The highest reading was 3.00 ms."
    )
    # The first-to-last breach window read as one long breach. It is gone.
    assert "Breach window" not in text


def test_the_one_period_note_prints_only_for_a_short_capture() -> None:
    short = _capture(LATENCY, [0.5] * 60)[0]
    note = "The capture is one hour or less, so it is judged as one period."
    text = charts.observation_for_findings("Storage Latency", [short])["observation"]
    assert note in text

    # A long capture that somehow holds no busiest hour (gaps too wide for a
    # full window) is still judged on its average, but the note would be false.
    gapped = dict(short, SampleStart="06-14-2026 20:00", SampleEnd="06-15-2026 20:00")
    text = charts.observation_for_findings("Storage Latency", [gapped])["observation"]
    assert note not in text


def test_assessment_table_gives_one_short_line_per_figure() -> None:
    values = _day_with_busy_hours(quiet=0.5, busy=3.0, busy_minutes=60)
    observations = charts.build_perfmon_observations(_capture(LATENCY, values), [])

    xml = inject.build_perfmon_summary_table_xml(observations)
    texts = _cell_texts(xml)

    assert ["Area", "Status", "Limit", "Observed", "Points"] == texts[:5]
    for line in ("Busiest hour 3.00 ms", "Capture average 0.60 ms"):
        assert line in texts
    assert "Highest reading 3.00 ms" in texts
    # The figures are separate lines in one cell, never a comma chain.
    assert "<w:br/>" in xml
    assert not any("busiest hour" in t and "capture avg" in t for t in texts)


def test_findings_cell_gives_only_the_figures_that_set_the_status() -> None:
    values = _day_with_busy_hours(quiet=0.5, busy=3.0, busy_minutes=60)
    observations = charts.build_perfmon_observations(_capture(LATENCY, values), [])

    rows = inject.perfmon_automated_finding_rows(observations)

    assert (
        "PRF-INF-02",
        "Storage Latency",
        "Advisory. Busiest hour 3.00 ms, 06-14-2026 21:59 to 22:59. Capture "
        "average 0.60 ms. Limit 1 ms. See Storage Latency.",
    ) in rows


def test_affected_counter_lines_are_short_sentences_and_never_repeat() -> None:
    # On a one-disk server the _Total and the disk instance hold the same
    # readings. They are one counter to the reader and print one line.
    values = _day_with_busy_hours(quiet=0.5, busy=3.0, busy_minutes=60)
    total = _capture(LATENCY, values)[0]
    instance = dict(total, Counter="PhysicalDisk_0_C_Avg_Disk_ms_Transfer")
    section = charts.observation_for_findings("Storage Latency", [total, instance])

    texts = _cell_texts(inject.observation_paragraph_xml(section))
    lines = [t for t in texts if "Busiest hour" in t]

    assert len(lines) == 1
    assert lines[0].endswith(
        "Busiest hour 3.00 ms. Capture average 0.60 ms. Highest reading 3.00 ms. "
        "60 of 1,440 readings over the limit."
    )
    assert "related counters need review" not in section["observation"]


def test_score_note_states_the_rule_in_plain_words() -> None:
    texts = _cell_texts(inject.perfmon_score_method_note_xml())

    assert (
        "Each area takes the status of its worst counter. A counter passes when "
        "its busiest hour averages within the limit. It is Advisory when only "
        "the busiest hour is over the limit. It fails when the average across "
        "the whole capture is also over the limit."
    ) in texts
    assert (
        "Network Health is Advisory when any packet error or discard is "
        "recorded. It fails when more than 5% of readings show an increase. The "
        "guide gives no number, so the 5% is this assessment's own value."
    ) in texts
    assert "Storage Operations is shown for context and is not scored." in texts


# ---- The workbook documents the checks -----------------------------------


def test_the_workbook_sheet_lists_every_area_and_how_it_is_judged() -> None:
    areas = [row["Area"] for row in charts.JUDGING_RULES]

    assert sorted(areas) == sorted(inject.SECTION_COUNTER_MAP)
    for row in charts.JUDGING_RULES:
        assert set(row) == set(charts.JUDGING_HEADERS)
        assert re.fullmatch(r"PRF-INF-\d\d", row["NFR item"])
        # Each row names the item the injector files the area under.
        assert inject.perfmon_section_source_id(row["Area"]) == row["NFR item"]
    notes = " ".join(charts.JUDGING_NOTES)
    # The two values that are ours and not the guide's are labeled as such.
    assert "The 60-minute window and the 5% network value are this assessment's" in notes


def test_the_workbook_gets_the_judging_sheet(tmp_path) -> None:
    from openpyxl import load_workbook

    times = pd.date_range("2026-06-14 20:00:00", periods=120, freq="min")
    # The second counter has no readings. Its row has no busiest hour, and
    # the sheet must still be written (the first end-to-end run failed here).
    df = pd.DataFrame({"Time": times, CPU: [40.0] * 120, LATENCY: [None] * 120})
    chart_df, results = charts.analyze(
        df,
        [CPU, LATENCY],
        memory_gb=12,
        disk_count=1,
        vm=False,
        rolling_window=10,
        pct=0.98,
        pad=1.15,
        sample_start_str="06-14-2026 20:00",
        sample_end_str="06-14-2026 21:59",
        mem_src="Parameter Supplied",
        cpu_src="Parameter Supplied",
        disk_src="Parameter Supplied",
    )
    out = tmp_path / "perfmon.xlsx"
    charts.export_excel(
        df,
        chart_df,
        results,
        [],
        [CPU, LATENCY],
        str(out),
        10,
        "06-14-2026 20:00",
        "06-14-2026 21:59",
    )

    workbook = load_workbook(out)
    assert charts.JUDGING_SHEET in workbook.sheetnames
    sheet = workbook[charts.JUDGING_SHEET]
    cells = [str(c.value) for row in sheet.iter_rows() for c in row if c.value]
    for header in charts.JUDGING_HEADERS:
        assert header in cells
    assert "Storage Operations" in cells and "Not scored." in cells
    # The Findings sheet prints the reader's labels, not the internal ones.
    findings_sheet = workbook["Findings"]
    statuses = {
        str(c.value) for row in findings_sheet.iter_rows() for c in row if c.value
    }
    assert "Pass" in statuses
    assert "Cannot Verify" in statuses
    assert "OK" not in statuses


def test_no_confidence_rating_reaches_the_reader(tmp_path) -> None:
    """Duncan, 12-17-2026: the report gives no confidence rating. It was
    never approved and it makes a customer question the results."""
    import json

    from openpyxl import load_workbook

    total_queue = "PhysicalDisk_Total_Current_Disk_Queue_Length"
    times = pd.date_range("2026-06-14 20:00:00", periods=120, freq="min")
    # The _Total queue limit is built from a supplied disk count. This is the
    # case that used to print "Confidence is medium".
    df = pd.DataFrame({"Time": times, total_queue: [3.0] * 120, CPU: [40.0] * 120})
    chart_df, results = charts.analyze(
        df,
        [total_queue, CPU],
        memory_gb=12,
        disk_count=2,
        vm=False,
        rolling_window=10,
        pct=0.98,
        pad=1.15,
        sample_start_str="06-14-2026 20:00",
        sample_end_str="06-14-2026 21:59",
        mem_src="Parameter Supplied",
        cpu_src="Parameter Supplied",
        disk_src="Parameter Supplied",
    )
    observations = charts.build_perfmon_observations(results, [])

    assert all("Confidence" not in finding for finding in results)
    assert "onfidence" not in json.dumps(observations)

    out = tmp_path / "perfmon.xlsx"
    charts.export_excel(
        df,
        chart_df,
        results,
        [],
        [total_queue, CPU],
        str(out),
        10,
        "06-14-2026 20:00",
        "06-14-2026 21:59",
    )
    for sheet in load_workbook(out).worksheets:
        for row in sheet.iter_rows(values_only=True):
            assert "onfidence" not in " ".join(str(value) for value in row if value)


# ---- Recommended actions and finding titles ------------------------------


def _section(area: str, status: str, **extra) -> dict:
    return {"section": area, "status": status, **extra}


def test_a_busiest_hour_advisory_asks_what_ran_in_that_hour_first() -> None:
    capture = {
        "sections": {
            "Storage Latency": _section(
                "Storage Latency", "Warning", advisory_reason="busiest_hour_over"
            )
        }
    }

    actions = recommendations.perfmon_recommended_actions(capture)["Storage Latency"]

    assert actions[0] == (
        "Ask the server team what ran on this server in the busiest hour. If it "
        "was a planned job such as a backup and BigFix was not affected, no "
        "change is needed."
    )
    # A failed area keeps its own actions and does not get the question.
    capture["sections"]["Storage Latency"] = _section("Storage Latency", "Critical")
    failed = recommendations.perfmon_recommended_actions(capture)["Storage Latency"]
    assert actions[1:] == failed


def test_an_isolated_packet_increase_needs_no_action() -> None:
    capture = {
        "sections": {
            "Network Health": _section(
                "Network Health",
                "Warning",
                advisory_reason="packet_isolated",
                per_sample=True,
            )
        }
    }

    actions = recommendations.perfmon_recommended_actions(capture)["Network Health"]

    assert list(actions) == [
        "No action is needed for an isolated increase. Ask the network team to "
        "check the adapter if the count keeps rising."
    ]


def test_low_vm_cpu_actions_apply_only_under_the_range() -> None:
    def cpu_actions(reason: str) -> list[str]:
        capture = {
            "sections": {
                "CPU Utilization": _section(
                    "CPU Utilization",
                    "Warning",
                    advisory_reason=reason,
                    range_floor="50",
                )
            }
        }
        return list(
            recommendations.perfmon_recommended_actions(capture)["CPU Utilization"]
        )

    under = cpu_actions("under_floor")
    over = cpu_actions("busiest_hour_over")

    assert any("test fewer vCPUs" in action for action in under)
    # A VM that ran over 80% in its busiest hour must not be told to give
    # up vCPUs.
    assert not any("test fewer vCPUs" in action for action in over)
    assert over[0].startswith("Ask the server team what ran on this server")


# ---- The scorecard ---------------------------------------------------------


def test_scorecard_tiles_show_the_figure_each_area_is_judged_on(
    monkeypatch, tmp_path
) -> None:
    from Lib.Design import html_charts

    captured = {}
    monkeypatch.setattr(
        html_charts,
        "render_chart",
        lambda chart, data, output_path: captured.update(data=data),
    )
    busy_day = _day_with_busy_hours(quiet=0.5, busy=3.0, busy_minutes=60)
    results = (
        _capture(LATENCY, busy_day)
        + _capture(TRANSFERS, [300.0] * 1440)
        # A cumulative counter that steps up 30 packets across six readings.
        + _capture(DISCARDS, [0.0] * 700 + [5.0, 10.0, 15.0, 20.0, 25.0] + [30.0] * 735)
    )
    observations = charts.build_perfmon_observations(results, [])

    inject.render_perfmon_scorecard(observations, tmp_path / "card.png")

    data = captured["data"]
    tiles = {tile[0]: tile for tile in data["counters"]}
    # Seven areas are scored. Storage Operations is the eighth tile.
    assert data["scoredCount"] == 7
    assert data["valueBasis"] == "busiest"
    # Storage Latency: the busiest hour, with the capture average beside it.
    assert tiles["Storage Latency"][1] == "3.00 ms"
    assert tiles["Storage Latency"][3] == "warn"
    assert tiles["Storage Latency"][5] == "Capture average 0.60 ms."
    # Storage Operations: a neutral context tile on the same basis.
    assert tiles["Storage Operations"][3] == "context"
    assert tiles["Storage Operations"][5] == ""
    # Network Health: the packets added, the number that should approach zero.
    assert tiles["Network Health"][1] == "30"
    # The subtitle names the tiles that are not averages.
    assert "Network Health" in data["peakAreas"]
    # A context area is never one of the counted results.
    assert data["findingsSummary"]["total"] == sum(
        1 for tile in data["counters"] if tile[3] not in ("pass", "context")
    )
