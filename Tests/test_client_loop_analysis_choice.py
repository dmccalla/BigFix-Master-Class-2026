# Copyright (c) 2026 Duncan McCalla
# SPDX-License-Identifier: MIT
#
# BigFix Master Class
# See the LICENSE and NOTICE files in the project root for license text and attribution.

"""The Client Loop capture reads one active copy of the Client Performance analysis.

In the Health Check 2.5.1 lab two copies shared the analysis name: main site
analysis 96 and Test site analysis 389, which was inactive. The capture matched both, so each
property reported "Duplicates" instead of a value. The duplicate note held commas,
which shifted the columns and put "96" in the average column.
"""

from __future__ import annotations

import csv
import shutil
import subprocess
from pathlib import Path

import pytest
from defusedxml import ElementTree as ET

POWERSHELL = shutil.which("powershell") or shutil.which("pwsh")
PROJECT = Path(__file__).resolve().parents[1]
HELPER = PROJECT / "Utilities" / "query_properties.ps1"
TASKS = PROJECT / "Tasks and Analyses"
EMBEDDING_TASKS = (
    TASKS
    / "Individual Tasks"
    / "BigFix Master Class -- Collect Client Performance Counter Analysis Data (2.5).bes",
    TASKS
    / "Individual Tasks"
    / "BigFix Master Class -- Collect Data for Client Performance Analysis (2.5).bes",
)
ANALYSIS = "BigFix Master Class -- Client Performance Counters - Basic (2.5)"
LOOP_ROW = (
    "BFROOT1,12.5,3.2,Not Reported,True,False,Not Set,True,10,480,"
    "Not Applicable,Not Set,Not Set,4"
)


def _answers(*values: str) -> str:
    return "".join(f'<Answer type="string">{value}</Answer>' for value in values)


def _capture(tmp_path: Path, active_copies: list[str]) -> tuple[int, list[str], str]:
    requests = tmp_path / "requests.txt"
    harness = tmp_path / "run.ps1"
    harness.write_text(
        f"""
function Invoke-WebRequest {{
    param([string]$Uri, [hashtable]$Headers, [switch]$UseBasicParsing, [int]$TimeoutSec)
    $relevance = [Uri]::UnescapeDataString(($Uri -split 'relevance=', 2)[1])
    Add-Content -LiteralPath '{requests.as_posix()}' -Value $relevance
    if ($relevance.Contains('of bes fixlets whose (analysis flag of it')) {{
        return [pscustomobject]@{{Content = '<BESAPI><Query><Result>{_answers(*active_copies)}</Result></Query></BESAPI>'}}
    }}
    if ($relevance.StartsWith('(id of it as string) of elements of')) {{
        return [pscustomobject]@{{Content = '<BESAPI><Query><Result>{_answers("1001")}</Result></Query></BESAPI>'}}
    }}
    return [pscustomobject]@{{Content = '<BESAPI><Query><Result>{_answers(LOOP_ROW)}</Result></Query></BESAPI>'}}
}}
& '{HELPER.as_posix()}' `
    -CaptureLoopXml '{(tmp_path / "loop.xml").as_posix()}' `
    -OutputLoopCsv '{(tmp_path / "loop.csv").as_posix()}' `
    -OutputTop10Csv '{(tmp_path / "top10.csv").as_posix()}' `
    -OutputUdpCsv '{(tmp_path / "udp.csv").as_posix()}' `
    -ApiQueryUrl 'https://example.invalid/api/query' `
    -BigFixUsername test -BigFixPassword test -QueryAttempts 1 `
    -LogFile '{(tmp_path / "query.log").as_posix()}' -Quiet
exit $LASTEXITCODE
""",
        encoding="utf-8",
    )
    result = subprocess.run(
        [POWERSHELL, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(harness)],
        capture_output=True,
        stdin=subprocess.DEVNULL,
        text=True,
        timeout=120,
        check=False,
    )
    sent = (
        requests.read_text(encoding="utf-8").splitlines() if requests.exists() else []
    )
    log = (tmp_path / "query.log").read_text(encoding="utf-8-sig")
    return result.returncode, sent, log


@pytest.mark.skipif(POWERSHELL is None, reason="PowerShell is not available")
def test_capture_uses_the_newest_active_copy_for_every_property(tmp_path: Path) -> None:
    code, sent, log = _capture(
        tmp_path, ["96|Diagnostics Workbench", "389|Diagnostics Workbench Test"]
    )

    assert code == 0, log
    lookup = next(rel for rel in sent if "analysis flag of it" in rel)
    assert f'name of it = "{ANALYSIS}"' in lookup
    assert "exists best activation whose (active flag of it = true) of it" in lookup
    loop = next(rel for rel in sent if "Maximum Cycle Minutes" in rel)
    chosen = (
        'name of site of source analysis of it = "Diagnostics Workbench Test" '
        "and id of source analysis of it = 389"
    )
    assert loop.count(chosen) == 13
    assert "name of source analysis of it =" not in loop
    assert "Found 2 active copies" in log
    assert "Diagnostics Workbench analysis 96" in log

    with (tmp_path / "loop.csv").open(encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))
    assert rows[0]["Platform Health Check - Maximum Cycle Minutes"] == "12.5"
    assert rows[0]["Platform Health Check - Average Cycle Minutes"] == "3.2"


@pytest.mark.skipif(POWERSHELL is None, reason="PowerShell is not available")
def test_capture_stops_when_no_copy_is_active(tmp_path: Path) -> None:
    code, sent, log = _capture(tmp_path, [])

    assert code == 1
    assert f"No active copy of the {ANALYSIS} analysis was found" in log
    assert not any("Maximum Cycle Minutes" in rel for rel in sent)
    assert not (tmp_path / "loop.xml").exists()


def test_duplicate_notes_hold_no_commas() -> None:
    helper = HELPER.read_text(encoding="utf-8")

    assert '& "=" & (id of it as string)' not in helper
    assert helper.count('& " matching properties"') == 16


@pytest.mark.parametrize("task", EMBEDDING_TASKS, ids=lambda path: path.name[:60])
def test_every_client_performance_task_embeds_the_current_helper(task: Path) -> None:
    marker = "# query_properties.ps1"
    helper = HELPER.read_text(encoding="utf-8")
    helper = helper[helper.index(marker) :].strip()
    script = ET.parse(task).getroot().findtext(".//ActionScript") or ""
    start = script.index(marker)
    embedded = script[start : script.index("\n__END__", start)].strip()

    assert embedded == helper.replace("{", "{{")
