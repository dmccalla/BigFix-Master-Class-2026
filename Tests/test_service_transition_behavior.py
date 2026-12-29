# Copyright (c) 2026 Duncan McCalla
# SPDX-License-Identifier: MIT
#
# Master Class Diagnostics Workbench
# See the LICENSE and NOTICE files in the project root for license text and attribution.

"""Execute the shipped PowerShell with a fake service and clock, never real services."""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from defusedxml import ElementTree as ET
from service_harness_support import (
    HARNESS,
    LIMIT,
    POWERSHELL,
    run_powershell,
    run_transition,
    scenario_source,
)

from Utilities.service_transition_commands import powershell_body

pytestmark = pytest.mark.skipif(not POWERSHELL, reason="PowerShell is required")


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
    assert result["code"] == 115
    assert result["state"] == "Running" and result["starts"] == 1
    assert result["seconds"] == 1330
    assert "Synthetic error after stop accepted" in log
    assert "Recovery: waiting for the outstanding stop" in log
    assert "FAILED operation; final state=Running" in log
    assert "FAILED with exit code 115" in log


def test_rejected_stop_fails_without_restarting_running_service(tmp_path):
    result, log = run_transition(tmp_path, "Stopped", failBeforeStop=True)
    assert result["code"] == 115 and result["state"] == "Running"
    assert result["starts"] == 0
    assert "Synthetic stop rejected" in log


def test_stop_that_never_shows_progress_fails_at_the_limit(tmp_path):
    # The stop request is accepted but the service keeps reading Running.
    # There is no early cutoff. The task waits for the whole limit.
    result, log = run_transition(tmp_path, "Stopped", unexpectedRunning=True)
    assert result["code"] == 110 and result["state"] == "Running"
    assert result["seconds"] == LIMIT and result["starts"] == 0
    assert "Limit of 3600 seconds reached waiting for Stopped" in log
    assert "last state=Running seen at " in log


def test_stop_still_pending_at_the_limit_is_reported_not_restarted(tmp_path):
    result, log = run_transition(tmp_path, "Stopped", stopAfter=5 * LIMIT)
    assert result["code"] == 110 and result["state"] == "StopPending"
    assert result["seconds"] == LIMIT and result["starts"] == 0
    assert "The service may stop later. This task will not start it again" in log


def test_start_still_pending_at_the_limit_fails(tmp_path):
    result, log = run_transition(
        tmp_path, "Running", initial="Stopped", startAfter=5 * LIMIT
    )
    assert result["code"] == 111 and result["state"] == "StartPending"
    assert result["seconds"] == LIMIT and result["starts"] == 1
    assert "FAILED with exit code 111" in log


def test_start_ignored_once_is_requested_again_after_30_seconds(tmp_path):
    result, log = run_transition(tmp_path, "Running", initial="Stopped", ignoreStarts=1)
    assert result["ok"] and result["state"] == "Running"
    # Retry at 30 seconds, Running at 31, stable at 41.
    assert result["starts"] == 2 and result["seconds"] == 41
    assert "Requesting the start once more" in log


def test_start_is_retried_only_once(tmp_path):
    result, log = run_transition(tmp_path, "Running", initial="Stopped", ignoreStarts=5)
    assert result["code"] == 111 and result["state"] == "Stopped"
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
    assert result["code"] == 115 and result["state"] == "StopPending"
    assert result["seconds"] == LIMIT and result["starts"] == 0
    assert "RECOVERY FAILED" in log


def test_stop_that_still_reads_running_for_a_moment_is_not_a_failure(tmp_path):
    # In testing, bes-mcp-server read Running 90 ms after the stop request,
    # then went straight to Stopped. The action must not fail on that.
    result, log = run_transition(tmp_path, "Stopped", lateStop=2)
    assert result["ok"] and result["state"] == "Stopped"
    assert result["stops"] == 1 and result["starts"] == 0
    assert "ERROR" not in log


def test_failed_start_reports_operator_intervention_without_another_start(tmp_path):
    # HC10: recovery restores Running only after a stop this step requested.
    # The start step did not stop the service, so it makes no second request.
    result, log = run_transition(tmp_path, "Running", initial="Stopped", failStart=True)
    assert result["code"] == 115 and result["state"] == "Stopped"
    assert result["starts"] == 1
    assert "No recovery: this step did not stop the service" in log
    assert "operator intervention required" in log


def test_start_step_leaves_a_stop_in_progress_alone(tmp_path):
    # Before HC10 the start step waited for the stop and then started the
    # service. A pending state now means the task cannot confirm it is safe.
    result, log = run_transition(
        tmp_path,
        "Running",
        initial="StopPending",
        stopAfter=22 * 60,
    )
    assert result["code"] == 120 and result["state"] == "StopPending"
    assert result["starts"] == 0 and result["stops"] == 0
    assert "FAILED with exit code 120. The service state is StopPending." in log


def test_running_service_needs_no_start(tmp_path):
    result, _ = run_transition(tmp_path, "Running", initial="Running")
    assert result["ok"] and result["state"] == "Running"
    assert result["starts"] == 0 and result["stops"] == 0


def test_stop_step_leaves_a_stopped_service_stopped(tmp_path):
    # Before HC10 this returned 0, so the task went on to start the service.
    result, log = run_transition(tmp_path, "Stopped", initial="Stopped")
    assert result["code"] == 121 and result["state"] == "Stopped"
    assert result["starts"] == 0 and result["stops"] == 0
    assert (
        "[FillDB stop] FAILED with exit code 121. The service was already stopped."
        " The task left it stopped." in log
    )


def test_missing_service_fails_clearly(tmp_path):
    result, log = run_transition(tmp_path, "Stopped", missing=True)
    assert result["code"] == 115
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
    assert result["code"] == (115 if stop_error else 0)
    assert result["state"] == ("Running" if stop_error else "Stopped")
    assert "elapsed=1290 seconds" in log


@pytest.mark.parametrize("stop_error", [False, True])
def test_native_powershell_exit_code_preserves_failure_after_recovery(
    tmp_path, stop_error
):
    body = powershell_body("FakeService", "Stopped").replace(
        "[Diagnostics.Stopwatch]::StartNew()",
        "(New-TestClock)",
    )
    source = (
        scenario_source(tmp_path, {"stopAfter": 1320, "failAfterStop": stop_error})
        + HARNESS.split("$script:HCResultCode = -1;", 1)[0]
        + body
    )
    script = tmp_path / "exit_code.ps1"
    script.write_text(source, encoding="utf-8")
    result = run_powershell(script)
    # The unmodified body ends the process with the Console exit code.
    assert result.returncode == (115 if stop_error else 0), result.stdout + result.stderr
    if stop_error:
        assert "FAILED operation; final state=Running" in result.stdout
        assert "FAILED with exit code 115" in result.stdout
