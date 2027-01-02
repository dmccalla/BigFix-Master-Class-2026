# Copyright (c) 2026 Duncan McCalla
# SPDX-License-Identifier: MIT

"""Known-answer evidence and real standalone report delivery checks."""

from __future__ import annotations

import csv
import json
import os
import subprocess
import sys
import tempfile
from datetime import date, datetime
from pathlib import Path

import get_loop_health as loop
import pandas as pd
import pytest
from docx import Document
from openpyxl import load_workbook
from PIL import Image, ImageStat

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = Path(__file__).parent / "fixtures" / "client_delivery.json"
CASE = json.loads(FIXTURE.read_text(encoding="utf-8"))
DELIVERY = pytest.mark.skipif(
    os.environ.get("WORKBENCH_RUN_DELIVERY") != "1",
    reason="Set WORKBENCH_RUN_DELIVERY=1 for real browser/report builds",
)


def write_evidence(folder: Path, *, include_intervals: bool = True) -> dict[str, Path]:
    folder.mkdir(parents=True, exist_ok=True)
    capture = folder / "Client_Loop.csv"
    with capture.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(CASE["loop_headers"])
        writer.writerows(CASE["loop_rows"])
    deployment = folder / "Deployment_Information"
    deployment.mkdir(exist_ok=True)
    lines = ["PROPERTY INFORMATION", "Number of Properties: 7"]
    if include_intervals:
        lines.extend(
            [
                "//===== Active Properties by Evaluation Interval ================",
                "Column Headers: Property Name, Source Analysis Name, Source Analysis Site Name, Site ID, Analysis ID, Property ID, Issued By, Evaluation Interval, Content Source",
                " ",
            ]
        )
        for index, (name, interval, source) in enumerate(CASE["properties"], 1):
            lines.extend(
                [
                    name,
                    "QA Analysis",
                    "QA Site",
                    "1",
                    "2",
                    str(index),
                    "qa",
                    interval,
                    source,
                ]
            )
    (deployment / "Property_Info_QA.log").write_text("\n".join(lines), encoding="utf-8")
    offenders = folder / "top10-query-results.csv"
    with offenders.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(
            [
                "Occurrences",
                "AvgClientProcessingSeconds",
                "TotalClientProcessingSeconds",
                "MaxClientProcessingSeconds",
                "Status",
                "Result",
            ]
        )
        writer.writerow(
            [
                2,
                60,
                120,
                90,
                "OK",
                "Analysis Name=QA Analysis | Display Name=QA Every Report | Name=QA Every Report | Source Name=QA Every Report | Source ID=1",
            ]
        )
        # A site evaluation and a retrieved property, as the lab Top 10 has.
        writer.writerows(CASE["offender_rows"])
    # The UDP BESAPI capture has no header row.
    udp = folder / "UDP_Notifications_QA.xml"
    udp.write_text(
        '<?xml version="1.0" encoding="UTF-8"?><BESAPI><Query><Result>'
        + "".join(
            f'<Answer type="string">{line}</Answer>' for line in CASE["udp_answers"]
        )
        + "</Result></Query></BESAPI>",
        encoding="utf-8",
    )
    settings = [
        "CLIENT SETTINGS INFORMATION",
        "//===== CLIENT SETTINGS ==================================",
        "Column Headers: Setting Name, Setting Value, Number of Machines",
    ]
    for value, count in CASE["minimum_analysis_interval_rows"]:
        settings += ["_BESClient_Report_MinimumAnalysisInterval ", f" {value}", count]
    settings.append("//===== ICMP CONTROLS ==================================")
    (deployment / "Client_Settings_Info_QA.log").write_text(
        "\n".join(settings) + "\n", encoding="utf-8"
    )
    return {
        "capture": capture,
        "deployment": deployment,
        "offenders": offenders,
        "udp": udp,
    }


def calculated_metrics():
    frame = pd.DataFrame(CASE["loop_rows"], columns=CASE["loop_headers"])
    computer, maximum, average = loop.auto_detect_columns(frame)
    rows, missing, errors = loop.process_rows(frame, computer, maximum, average)
    metrics, _ = loop.calculate_metrics(
        rows,
        len(frame),
        missing,
        errors,
        900,
        3600,
        date(2026, 10, 1),
        date(2026, 10, 2),
        datetime(2026, 10, 3, 12),
        good_threshold_seconds=1800,
    )
    return metrics


def test_known_answers_include_threshold_boundaries_and_missing_evidence():
    metrics = calculated_metrics()
    for field, expected in CASE["expected_metrics"].items():
        actual = getattr(metrics, field)
        if isinstance(expected, (float, int)):
            assert actual == pytest.approx(expected), field
        else:
            assert actual == expected, field


def test_known_property_interval_answers(tmp_path):
    evidence = write_evidence(tmp_path)
    intervals = loop.parse_property_intervals(evidence["deployment"])
    assert intervals is not None
    assert len(intervals.properties) == 7
    assert loop.frequent_property_count(intervals) == 3
    assert loop.evaluation_frequency_rows(intervals) == CASE["expected_frequency"]


@pytest.fixture(scope="module")
def delivered(tmp_path_factory):
    base = Path(
        os.environ.get(
            "WORKBENCH_DELIVERY_OUTPUT", str(tmp_path_factory.mktemp("delivery"))
        )
    ).resolve()
    base.mkdir(parents=True, exist_ok=True)
    (base / "delivery-summary.json").unlink(missing_ok=True)
    folder = Path(tempfile.mkdtemp(prefix="run-", dir=base))
    evidence = write_evidence(folder / "evidence")
    output = folder / "report"
    output.mkdir(exist_ok=True)
    command = [
        sys.executable,
        str(ROOT / "Get" / "get_loop_health.py"),
        "--input-file",
        str(evidence["capture"]),
        "--output-folder",
        str(output),
        "--deployment-info-folder",
        str(evidence["deployment"]),
        "--evaluation-times-file",
        str(evidence["offenders"]),
        "--udp-notifications-file",
        str(evidence["udp"]),
        "--report-start-date",
        "10-01-2026",
        "--report-end-date",
        "10-02-2026",
    ]
    with (folder / "build.log").open("w", encoding="utf-8") as log:
        result = subprocess.run(
            command,
            cwd=ROOT,
            env=dict(os.environ, PYTHONUTF8="1", PYTHONIOENCODING="utf-8"),
            stdout=log,
            stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL,
            timeout=180,
        )
    assert result.returncode == 0, (folder / "build.log").read_text(encoding="utf-8")
    return output


def artifact(folder, suffix):
    found = list(folder.glob("*" + suffix))
    assert len(found) == 1, found
    return found[0]


@DELIVERY
def test_real_report_workbook_and_chart_agree(delivered):
    workbook = load_workbook(artifact(delivered, ".xlsx"), data_only=True)
    try:
        summary = {
            row[0]: row[1]
            for row in workbook["Health Summary"].iter_rows(values_only=True)
            if row[0] is not None
        }
        assert summary["Devices Scored"] == 6
        assert summary["Devices Reporting"] == 4
        assert summary["Overall Status"] == "Critical"
        assert summary["Average Loop Health Score"] == "56 / 100"
        frequencies = list(
            workbook["Evaluation Frequency"].iter_rows(min_row=2, values_only=True)
        )
        assert [list(row) for row in frequencies] == CASE["expected_frequency"]
        assert "Repeated Eval Cost" not in workbook.sheetnames
        offenders = list(workbook["Evaluation Offenders"].iter_rows(values_only=True))
        interval_col = list(offenders[0]).index("Interval")
        assert CASE["expected_top10"]["interval"] in [
            row[interval_col] for row in offenders[1:]
        ]
    finally:
        workbook.close()
    document = Document(artifact(delivered, ".docx"))
    tables = [
        [[cell.text for cell in row.cells] for row in table.rows]
        for table in document.tables
    ]
    from hashlib import sha256

    # Verify the data used for each graphic and that its PNG is actually in
    # the delivered Word file. The current approved layout uses charts.
    charts = []
    embedded = {
        sha256(rel.target_part.blob).hexdigest()
        for rel in document.part.rels.values()
        if rel.reltype.endswith("/image")
    }
    for path in delivered.rglob("*.chartdata.json"):
        data = json.loads(path.read_text(encoding="utf-8"))
        if data.get("chart") != "clientdetail":
            continue
        png = path.with_name(path.name.replace(".chartdata.json", ".png"))
        assert sha256(png.read_bytes()).hexdigest() in embedded, png.name
        charts.append(data)
    frequency = next(chart for chart in charts if chart["kind"] == "frequency")
    assert frequency["total"] == 7
    assert frequency["frequent"] == 3
    assert frequency["rows"] == [
        dict(
            label=row[0],
            count=int(row[1].split("/")[0]),
            custom=int(row[3]),
            external=int(row[4]),
            status=row[5],
        )
        for row in CASE["expected_frequency"]
    ]
    costs = next(chart for chart in charts if chart["kind"] == "costs")
    expected_names = [row[:] for row in CASE["expected_top10_rows"]]
    expected_names[1][0] = "QA Site"
    assert [[row["name"], row["interval"]] for row in costs["rows"]] == expected_names
    assert [
        (row["rank"], row["seconds"], row["occurrences"]) for row in costs["rows"]
    ] == [(1, 60, 2), (2, 50, 1), (3, 30, 3)]
    coverage = next(
        chart
        for chart in charts
        if chart["kind"] == "distribution"
        and chart["rows"][0]["label"] == "Receiving UDP pings"
    )
    assert coverage["total"] == 4
    assert [(row["label"].lower(), row["count"]) for row in coverage["rows"]] == [
        (row[0].lower(), int(row[1].split("/")[0]))
        for row in CASE["expected_udp_coverage"]
    ]
    descriptions = [
        shape._inline.docPr.get("descr", "") for shape in document.inline_shapes
    ]
    assert any(
        "Property evaluation intervals among 7 counted properties." in value
        and "Counted in CLT-01: 3." in value
        for value in descriptions
    )
    assert any(
        "QA Every Report (analysis: QA Analysis): 60.0 seconds, 2 occurrences, interval Every report."
        in value
        for value in descriptions
    )
    paragraphs = [p.text for p in document.paragraphs]
    assert CASE["expected_minimum_analysis_interval"] in paragraphs
    assert not any(table[0][0] == "Finding ID" for table in tables)
    sidecar = json.loads(
        artifact(delivered, ".chartdata.json").read_text(encoding="utf-8")
    )
    data = sidecar
    assert str(data["score"]) == "56"
    assert data["barPct"] == 56
    # Healthy, Warning, Critical over 60 and the hatched no usable data part.
    assert [int(segment["num"]) for segment in data["dist"]] == [1, 2, 1, 2]
    with Image.open(artifact(delivered, ".png")) as image:
        assert image.width == 2250
        assert image.height >= 300
        assert max(ImageStat.Stat(image.convert("RGB")).var) > 100
    report = {
        "schema": 1,
        "case": CASE["case"],
        "metrics": {
            field: getattr(calculated_metrics(), field)
            for field in CASE["expected_metrics"]
        },
        "frequency": [list(row) for row in frequencies],
        "top10": [[row["name"], row["interval"]] for row in costs["rows"]],
        "chart": {key: data[key] for key in ("score", "barPct", "dist")},
        "finding_ids": [],
    }
    (delivered.parent / "delivery-summary.json").write_text(
        json.dumps(report, indent=2), encoding="utf-8"
    )
    (delivered.parent.parent / "delivery-summary.json").write_text(
        json.dumps(report, indent=2), encoding="utf-8"
    )


@DELIVERY
def test_real_chart_has_no_script_errors_or_clipped_text(delivered):
    from playwright.sync_api import sync_playwright

    from Lib.Design import html_charts

    payload = json.loads(
        artifact(delivered, ".chartdata.json").read_text(encoding="utf-8")
    )
    html = html_charts._build_html(payload["chart"], payload, card_width=2250)
    (delivered.parent / "chart.html").write_text(html, encoding="utf-8")
    with sync_playwright() as playwright:
        browser = html_charts._launch_chart_browser(playwright)
        try:
            page = browser.new_page(viewport={"width": 2500, "height": 2400})
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.set_content(html, wait_until="load")
            page.evaluate("document.fonts.ready")
            page.wait_for_function("window.__RENDERED__ === true")
            chart_text = " ".join(page.locator("#mount").inner_text().lower().split())
            assert chart_text.count("this is an informational report.") == 1
            assert "it does not raise findings." in chart_text
            assert "findings raised" not in chart_text
            assert not errors, errors
            from chart_layout_checks import TEXT_OUTSIDE_CARD

            problems = page.evaluate(TEXT_OUTSIDE_CARD)
            # The guard must still catch real clipped digits and horizontal
            # overflow, rather than merely accepting the current score.
            for position in ("top:-100px;left:40px", "top:40px;left:-100px"):
                page.evaluate(
                    """position => {
                    const node = document.createElement('span');
                    node.id = 'clipping-probe'; node.textContent = '888';
                    node.style.cssText = 'position:absolute;font:800 153px Aptos;' + position;
                    document.querySelector('#mount').append(node);
                }""",
                    position,
                )
                assert "888" in page.evaluate(TEXT_OUTSIDE_CARD)
                page.locator("#clipping-probe").evaluate("(node) => node.remove()")
            page.screenshot(
                path=str(delivered.parent / "chart-layout.png"), full_page=True
            )
            assert not problems, problems
        finally:
            browser.close()


def test_known_answers_cover_current_client_setting_columns():
    frame = pd.DataFrame(CASE["loop_rows"], columns=CASE["loop_headers"])
    computer, maximum, average = loop.auto_detect_columns(frame)
    rows, missing, errors = loop.process_rows(frame, computer, maximum, average)
    assert (missing, errors) == (1, 1)
    expected = CASE["expected_client_settings"]
    polling = loop.analyze_command_polling(rows)
    assert polling.enabled_count == expected["polling_enabled_reporting"]
    assert polling.interval_below_loop_count == expected["polling_below_loop"]
    assert (
        loop.analyze_fast_hash_verify(rows).disabled_count
        == expected["fast_hash_disabled_reporting"]
    )
    assert [row.agent_total_physical_cpu_core_count for row in rows] == expected[
        "physical_cores_reporting"
    ]
    assert all(row.agent_cpu_work_idle == expected["cpu_idle_work"] for row in rows)
    assert all(row.agent_cpu_sleep_idle == expected["cpu_idle_sleep"] for row in rows)
    assert loop.analyze_agent_multicore(rows).total_devices == 4
    assert loop.analyze_agent_cpu_idle(rows).total_devices == 4
