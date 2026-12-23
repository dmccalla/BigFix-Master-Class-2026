# Copyright (c) 2026 Duncan McCalla
# SPDX-License-Identifier: MIT
#
# Master Class Diagnostics Workbench
# See the LICENSE and NOTICE files in the project root for license text and attribution.

"""Execute the shipped PowerShell with a fake service and clock, never real services."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest
from defusedxml import ElementTree as ET

from Utilities.service_transition_commands import powershell_body

POWERSHELL = shutil.which("powershell.exe") or shutil.which("pwsh")
EXIT = "exit $script:HCExitCode;"
LIMIT = 3600
pytestmark = pytest.mark.skipif(not POWERSHELL, reason="PowerShell is required")

HARNESS = r"""
$script:virtualSeconds = 0;
$script:starts = 0;
$script:stops = 0;
$script:stopAt = [int]$scenario.stopAfter;
$script:startAt = 0;
$script:ackAt = -1;
$script:fake = [pscustomobject]@{Status=[string]$scenario.initial; ServiceName='FakeService'};
$script:fake | Add-Member ScriptMethod Refresh {
    # lateStop: the stop was accepted but the state still reads Running for a while.
    if ($script:ackAt -ge 0 -and $this.Status -eq 'Running' -and $script:virtualSeconds -ge $script:ackAt) {
        $this.Status = 'Stopped';
        $script:ackAt = -1;
    };
    if ($this.Status -eq 'StopPending' -and $script:virtualSeconds -ge $script:stopAt) {
        $this.Status = 'Stopped';
    };
    if ($this.Status -eq 'StartPending' -and $script:virtualSeconds -ge $script:startAt) {
        $this.Status = 'Running';
    };
};
$script:fake | Add-Member ScriptMethod Start {
    $script:starts++;
    if ($scenario.failStart) { throw 'Synthetic start rejected' };
    # ignoreStarts: Windows accepts the request but the service stays Stopped.
    if ($script:starts -le [int]$scenario.ignoreStarts) { return };
    if ($this.Status -eq 'StopPending') { throw 'Started before shutdown completed' };
    $this.Status = 'StartPending';
    $script:startAt = $script:virtualSeconds + [int]$scenario.startAfter;
};
function Get-Service {
    param($Name, $DisplayName, $ErrorAction);
    if (-not $scenario.missing -and (($Name -and -not $scenario.displayOnly) -or ($DisplayName -and $scenario.displayOnly))) { $script:fake };
};
function Stop-Service {
    param($InputObject, [switch]$Force, [switch]$NoWait, $ErrorAction);
    if (-not $NoWait) { throw 'Blocking stop is forbidden by the harness' };
    $script:stops++;
    if ($scenario.failBeforeStop) { throw 'Synthetic stop rejected' };
    if ($scenario.lateStop) {
        $script:ackAt = $script:virtualSeconds + [int]$scenario.lateStop;
    } else {
        $InputObject.Status = if ($scenario.unexpectedRunning) { 'Running' } else { 'StopPending' };
    };
    if ($scenario.failAfterStop) { throw 'Synthetic error after stop accepted' };
};
function Get-CimInstance {
    param($ClassName, $Filter);
    # pidChangeAt: the service process is replaced, as a crash and restart would.
    $id = if ($scenario.pidChangeAt -and $script:virtualSeconds -ge [int]$scenario.pidChangeAt) { 2000 } else { 1000 };
    [pscustomobject]@{ProcessId=$id};
};
function Start-Sleep {
    param([int]$Seconds);
    $script:virtualSeconds += $Seconds;
    if ($script:virtualSeconds -gt 7200) { throw 'Harness detected an endless wait' };
};
function New-TestClock {
    $watch = [pscustomobject]@{Started=$script:virtualSeconds};
    $watch | Add-Member ScriptProperty Elapsed {
        [TimeSpan]::FromSeconds($script:virtualSeconds - $this.Started);
    };
    return $watch;
};
$script:HCResultCode = -1;
& { __BODY__ };
$result = [pscustomobject]@{
    code=$script:HCResultCode; state=$script:fake.Status;
    starts=$script:starts; stops=$script:stops; seconds=$script:virtualSeconds;
};
Write-Output ('__HC_RESULT__' + ($result | ConvertTo-Json -Compress));
"""


def run_transition(
    tmp_path: Path, target: str, *, shipped_body: str | None = None, **scenario
):
    values = {
        "initial": "Running",
        "stopAfter": 0,
        "startAfter": 0,
        "ignoreStarts": 0,
        **scenario,
    }
    log = tmp_path / "ServiceTransitions.log"
    ps_log = str(log).replace("'", "''")
    scenario_json = json.dumps(values).replace("'", "''")
    body = shipped_body or powershell_body("FakeService", target)
    # Substitute only the monotonic clock. All transition and recovery code is
    # the exact production body; fake Start-Sleep advances virtual time.
    body = body.replace("[Diagnostics.Stopwatch]::StartNew()", "(New-TestClock)")
    # The body ends the process with its exit code. Keep the code instead, so
    # the harness can report the fake service afterwards.
    assert body.count(EXIT) == 1
    body = body.replace(EXIT, "$script:HCResultCode = $script:HCExitCode;")
    source = (
        f"$scenario = '{scenario_json}' | ConvertFrom-Json;\n"
        f"$LogPath = '{ps_log}';\n" + HARNESS.replace("__BODY__", body)
    )
    script = tmp_path / "harness.ps1"
    script.write_text(source, encoding="utf-8")
    result = subprocess.run(
        [POWERSHELL, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script)],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    summary = next(
        line.removeprefix("__HC_RESULT__")
        for line in result.stdout.splitlines()
        if line.startswith("__HC_RESULT__")
    )
    outcome = json.loads(summary)
    outcome["ok"] = outcome["code"] == 0
    return outcome, log.read_text(encoding="utf-8")


def test_twenty_two_minute_stop_completes_with_regular_progress(tmp_path):
    result, log = run_transition(tmp_path, "Stopped", stopAfter=22 * 60)
    assert result == {
        "code": 0,
        "ok": True,
        "state": "Stopped",
        "starts": 0,
        "stops": 1,
        "seconds": 1320,
    }
    assert log.count("Waiting for Stopped") == 44
    assert "Stopped after 1320 seconds" in log


def test_start_longer_than_five_minutes_completes(tmp_path):
    result, log = run_transition(
        tmp_path, "Running", initial="Stopped", startAfter=6 * 60
    )
    assert result["ok"] and result["state"] == "Running"
    # Running at 360 seconds, then 10 seconds on the same process.
    assert result["starts"] == 1 and result["seconds"] == 370
    assert "Running after 370 seconds; same process for 10 seconds" in log


def test_error_after_stop_waits_for_late_stop_and_restores_running(tmp_path):
    result, log = run_transition(
        tmp_path,
        "Stopped",
        stopAfter=22 * 60,
        failAfterStop=True,
    )
    assert result["code"] == 24012
    assert result["state"] == "Running" and result["starts"] == 1
    assert result["seconds"] == 1330
    assert "Synthetic error after stop accepted" in log
    assert "Recovery: waiting for the outstanding stop" in log
    assert "FAILED operation; final state=Running" in log
    assert "FAILED with exit code 24012" in log


def test_rejected_stop_fails_without_restarting_running_service(tmp_path):
    result, log = run_transition(tmp_path, "Stopped", failBeforeStop=True)
    assert result["code"] == 24012 and result["state"] == "Running"
    assert result["starts"] == 0
    assert "Synthetic stop rejected" in log


def test_stop_that_never_shows_progress_fails_at_the_limit(tmp_path):
    # The stop request is accepted but the service keeps reading Running.
    # There is no early cutoff. The task waits for the whole limit.
    result, log = run_transition(tmp_path, "Stopped", unexpectedRunning=True)
    assert result["code"] == 24010 and result["state"] == "Running"
    assert result["seconds"] == LIMIT and result["starts"] == 0
    assert "Limit of 3600 seconds reached waiting for Stopped" in log
    assert "last state=Running seen at " in log


def test_stop_still_pending_at_the_limit_is_reported_not_restarted(tmp_path):
    result, log = run_transition(tmp_path, "Stopped", stopAfter=5 * LIMIT)
    assert result["code"] == 24010 and result["state"] == "StopPending"
    assert result["seconds"] == LIMIT and result["starts"] == 0
    assert "The service may stop later. This task will not start it again" in log


def test_start_still_pending_at_the_limit_fails(tmp_path):
    result, log = run_transition(
        tmp_path, "Running", initial="Stopped", startAfter=5 * LIMIT
    )
    assert result["code"] == 24011 and result["state"] == "StartPending"
    assert result["seconds"] == LIMIT and result["starts"] == 1
    assert "FAILED with exit code 24011" in log


def test_start_ignored_once_is_requested_again_after_30_seconds(tmp_path):
    result, log = run_transition(tmp_path, "Running", initial="Stopped", ignoreStarts=1)
    assert result["ok"] and result["state"] == "Running"
    # Retry at 30 seconds, Running at 31, stable at 41.
    assert result["starts"] == 2 and result["seconds"] == 41
    assert "Requesting the start once more" in log


def test_start_is_retried_only_once(tmp_path):
    result, log = run_transition(tmp_path, "Running", initial="Stopped", ignoreStarts=5)
    assert result["code"] == 24011 and result["state"] == "Stopped"
    assert result["starts"] == 2 and result["seconds"] == LIMIT
    assert log.count("Requesting the start once more") == 1


def test_running_must_stay_on_one_process_for_ten_seconds(tmp_path):
    # The process changes 5 seconds after Running, so the 10 seconds restart.
    result, log = run_transition(tmp_path, "Running", initial="Stopped", pidChangeAt=5)
    assert result["ok"] and result["seconds"] == 15
    assert "process=2000" in log


def test_recovery_never_waits_past_the_limit(tmp_path):
    result, log = run_transition(
        tmp_path,
        "Stopped",
        stopAfter=5 * LIMIT,
        failAfterStop=True,
    )
    assert result["code"] == 24012 and result["state"] == "StopPending"
    assert result["seconds"] == LIMIT and result["starts"] == 0
    assert "RECOVERY FAILED" in log


def test_stop_that_still_reads_running_for_a_moment_is_not_a_failure(tmp_path):
    # Lab, 12-21-2026: bes-mcp-server read Running 90 ms after the stop request,
    # then went straight to Stopped. The action must not fail on that.
    result, log = run_transition(tmp_path, "Stopped", lateStop=2)
    assert result["ok"] and result["state"] == "Stopped"
    assert result["stops"] == 1 and result["starts"] == 0
    assert "ERROR" not in log


def test_recovery_failure_reports_operator_intervention(tmp_path):
    result, log = run_transition(tmp_path, "Running", initial="Stopped", failStart=True)
    assert result["code"] == 24012 and result["state"] == "Stopped"
    assert result["starts"] == 2
    assert "RECOVERY FAILED" in log and "operator intervention required" in log


def test_start_waits_for_an_existing_stop_before_starting(tmp_path):
    result, _ = run_transition(
        tmp_path,
        "Running",
        initial="StopPending",
        stopAfter=22 * 60,
    )
    assert result["ok"] and result["state"] == "Running"
    assert result["seconds"] == 1330 and result["starts"] == 1


@pytest.mark.parametrize("target", ["Stopped", "Running"])
def test_already_at_target_does_not_request_another_transition(tmp_path, target):
    result, _ = run_transition(tmp_path, target, initial=target)
    assert result["ok"] and result["state"] == target
    assert result["starts"] == 0 and result["stops"] == 0


def test_missing_service_fails_clearly(tmp_path):
    result, log = run_transition(tmp_path, "Stopped", missing=True)
    assert result["code"] == 24012
    assert "Service not found" in log
    assert "last state=unknown seen at never" in log


def test_service_can_be_resolved_by_display_name(tmp_path):
    result, _ = run_transition(tmp_path, "Stopped", displayOnly=True)
    assert result["ok"] and result["stops"] == 1


@pytest.mark.parametrize("passes", [1, 2])
@pytest.mark.parametrize("stop_error", [False, True])
def test_actual_direct_and_generated_task_commands_handle_a_late_stop(
    tmp_path,
    passes,
    stop_error,
):
    site = next(
        parent / "Tasks and Analyses"
        for parent in Path(__file__).resolve().parents
        if (parent / "Tasks and Analyses").is_dir()
    )
    body = None
    for task in sorted(site.rglob("*.bes")):
        lines = "\n".join(
            node.text or "" for node in ET.parse(task).iter("ActionScript")
        ).splitlines()
        for index, line in enumerate(lines):
            if not re.search(r"\$Name='[^']+'; \$Target='Stopped';", line):
                continue
            gate = next(value for value in lines[index + 1 :] if value.strip())
            if (2 if "{{exit code" in gate else 1) != passes:
                continue
            body = line.split('-Command "', 1)[1].removesuffix('"')
            for _ in range(passes):
                body = body.replace("{{", "{")
            break
        if body is not None:
            break
    assert body is not None, "No matching shipped service command"
    result, log = run_transition(
        tmp_path,
        "Stopped",
        shipped_body=body,
        stopAfter=22 * 60,
        failAfterStop=stop_error,
    )
    # A recovered start adds the 10 second stability check.
    assert result["seconds"] == (1330 if stop_error else 1320)
    assert result["code"] == (24012 if stop_error else 0)
    assert result["state"] == ("Running" if stop_error else "Stopped")
    assert "elapsed=1290 seconds" in log


@pytest.mark.parametrize("stop_error", [False, True])
def test_native_powershell_exit_code_preserves_failure_after_recovery(
    tmp_path, stop_error
):
    scenario = {
        "initial": "Running",
        "stopAfter": 1320,
        "startAfter": 0,
        "ignoreStarts": 0,
        "failAfterStop": stop_error,
    }
    log_path = str(tmp_path / "service.log").replace("'", "''")
    body = powershell_body("FakeService", "Stopped").replace(
        "[Diagnostics.Stopwatch]::StartNew()",
        "(New-TestClock)",
    )
    source = (
        f"$scenario = '{json.dumps(scenario)}' | ConvertFrom-Json;\n"
        f"$LogPath = '{log_path}';\n"
        + HARNESS.split("$script:HCResultCode = -1;", 1)[0]
        + body
    )
    script = tmp_path / "exit_code.ps1"
    script.write_text(source, encoding="utf-8")
    result = subprocess.run(
        [POWERSHELL, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script)],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    # The unmodified body ends the process with the Console exit code.
    assert result.returncode == (24012 if stop_error else 0), (
        result.stdout + result.stderr
    )
    if stop_error:
        assert "FAILED operation; final state=Running" in result.stdout
        assert "FAILED with exit code 24012" in result.stdout
