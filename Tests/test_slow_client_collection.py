# Copyright (c) 2026 Duncan McCalla
# SPDX-License-Identifier: MIT
#
# BigFix Master Class
# See the LICENSE and NOTICE files in the project root for license text and attribution.

"""Exercise the shipped collector with offline API responses and a simulated idle clock."""

import csv
import shutil
import subprocess
from pathlib import Path

import pytest
from defusedxml import ElementTree as ET

PROJECT = Path(__file__).resolve().parents[1]
TASKS = PROJECT / "Tasks and Analyses"
POWERSHELL = shutil.which("powershell") or shutil.which("pwsh")


def _script():
    (task,) = TASKS.rglob("* -- Collect Data for Client Performance*.bes")
    return ET.parse(task).findtext(".//ActionScript")


@pytest.mark.parametrize("elapsed", [1, 299, 300, 301, 600, 3600])
def test_cli_login_is_fresh_when_deployment_queries_begin(elapsed):
    # The independent PowerShell phase does not renew an IEM CLI session.
    # Replay the actual command order with no real waits or network access.
    now = 0
    login = None
    commands = _script().splitlines()
    for index, line in enumerate(commands):
        if not line.startswith("waithidden "):
            continue
        if "query_properties.ps1" in line:
            now += elapsed
        elif " login -q " in line:
            login = now
        elif " -Mode Login " in line:
            assert login == now, "The recorded login predates the capture"
            assert (
                commands[index - 1]
                == 'parameter "standaloneClientLogin" = "{exit code of action as string}"'
            )
            assert " login -q " in commands[index - 2]
            assert commands[index + 1] == "continue if {exit code of action = 0}"
        elif " -Mode Request " in line:
            assert now == elapsed and login is not None
            assert now - login < 300
            return
    pytest.fail("Missing deployment query")


# Only the network boundary is replaced. The task itself discovers the IDs,
# retries requests, splits short batches, joins the XML and writes the CSVs.
HARNESS = r"""
param([int]$OfflineComputerCount, [string]$Fault)
$ErrorActionPreference = "Stop"
$script:attempt = 0
function Invoke-WebRequest {
    param([string]$Uri, [hashtable]$Headers, [switch]$UseBasicParsing, [int]$TimeoutSec)
    $query = [Uri]::UnescapeDataString(($Uri -split 'relevance=', 2)[1])
    $body = [Text.StringBuilder]::new()
    if ($query.Contains('of bes fixlets whose (analysis flag of it')) {
        [void]$body.Append('<Answer type="string">96|Offline</Answer>')
    } elseif ($query.StartsWith('(id of it as string) of elements of')) {
        # The IDs are deliberately sparse, unordered and above signed 32-bit.
        for ($i = $OfflineComputerCount; $i -gt 0; $i--) {
            [void]$body.Append('<Answer type="string">' + (3000000000L + 3L*$i) + '</Answer>')
        }
    } elseif ($query -match 'id of it >= (\d+) and id of it <= (\d+)') {
        $lo = [int64]$Matches[1]
        $hi = [int64]$Matches[2]
        $kind = if ($query.Contains('Maximum Cycle Minutes')) {'Loop'} elseif ($query.StartsWith('values of results')) {'Top'} else {'UDP'}
        Add-Content ranges.txt "$kind $lo $hi"
        if ($kind -eq 'Loop') {
            $script:attempt++
            if ($Fault -eq 'timeout' -and $script:attempt -eq 1) { throw 'Simulated timeout' }
            if ($Fault -eq 'short' -and $script:attempt -eq 1) { $hi -= 3 }
            if ($Fault -eq 'unavailable' -and $lo -eq 3000000003L) { throw 'Simulated failure' }
        }
        # Top 10 values are optional. A response without any is valid.
        if ($kind -ne 'Top') {
            for ($id = $lo; $id -le $hi; $id += 3) {
                $row = if ($kind -eq 'Loop') {
                    "pc$id,12.5,3.2,Not Reported,True,False,Not Set,True,10,480,Not Applicable,Not Set,Not Set,4"
                } else {
                    "pc$id, 10.0.0.1, relay.example, True"
                }
                [void]$body.Append('<Answer type="string">' + $row + '</Answer>')
            }
        }
    } else { throw 'Unexpected request' }
    return [pscustomobject]@{Content = '<BESAPI><Query><Result>' + $body.ToString() + '</Result></Query></BESAPI>'}
}
& .\capture.ps1 -ApiQueryUrl 'https://example.invalid/api/query' -BigFixUsername test -BigFixPassword test -CaptureLoopXml loop.xml -CaptureUdpXml udp.xml -CaptureTop10Xml top.xml -OutputLoopCsv loop.csv -OutputUdpCsv udp.csv -OutputTop10Csv top.csv -LogFile query.log -Quiet
exit $LASTEXITCODE
"""


def run_capture(folder, size, fault):
    script = _script()
    start = script.index("# query_properties.ps1")
    code = script[start : script.index("\n__END__", start)].replace("{{", "{")
    (folder / "capture.ps1").write_text(code, encoding="utf-8-sig")
    (folder / "offline.ps1").write_text(HARNESS, encoding="utf-8-sig")
    result = subprocess.run(
        [
            POWERSHELL,
            "-NoProfile",
            "-NonInteractive",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            "offline.ps1",
            str(size),
            fault,
        ],
        cwd=folder,
        capture_output=True,
        text=True,
        stdin=subprocess.DEVNULL,
        timeout=300,
        check=False,
    )
    log = (folder / "query.log").read_text(encoding="utf-8-sig")
    if fault == "unavailable":
        assert result.returncode != 0 and "failed for computer id 3000000003" in (
            log + result.stderr
        ), log[-500:]
        assert not (folder / "loop.csv").exists()
        return
    assert result.returncode == 0, (log[-500:], result.stderr[-500:])
    expected = [f"pc{3000000000 + 3 * i}" for i in range(1, size + 1)]
    for name in ("loop.csv", "udp.csv"):
        with (folder / name).open(encoding="utf-8-sig", newline="") as stream:
            assert [r["Computer Name"] for r in csv.DictReader(stream)] == expected
    ranges = (folder / "ranges.txt").read_text().splitlines()
    loops = [x for x in ranges if x.startswith("Loop ")]
    if fault == "timeout":
        assert loops[0] == loops[1]
    if fault == "short":
        assert "Retrying as two smaller batches" in log
    assert sum(x.startswith("Top ") for x in ranges) == (size + 999) // 1000


@pytest.mark.skipif(POWERSHELL is None, reason="PowerShell is not available")
@pytest.mark.parametrize(
    ("size", "fault"),
    [
        (1, "none"),
        (1000, "timeout"),
        (1001, "short"),
        (3, "unavailable"),
        (17_681, "timeout"),
        (50_001, "short"),
    ],
)
def test_embedded_capture_under_load(tmp_path, size, fault):
    run_capture(tmp_path, size, fault)
