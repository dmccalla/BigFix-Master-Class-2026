# Copyright (c) 2026 Duncan McCalla
# SPDX-License-Identifier: MIT
#
# Master Class Diagnostics Workbench
# See the LICENSE and NOTICE files in the project root for license text and attribution.

"""HC10 cluster safety: the shipped check and service body against fakes.

Approved 12-29-2026 (proposal revision 2, Q1 to Q6). A task must not change a
service that a failover cluster manages, or one whose management it cannot
confirm, and it must never start a service that was stopped before the
operation began. Exit codes: 119 cluster-managed, 120 not confirmed safe, 121
already stopped.

These fixtures cannot show what LocalSystem can read on a real cluster node.
That limit is recorded in the proposal.
"""

from __future__ import annotations

import pytest
from service_harness_support import POWERSHELL, run_transition

pytestmark = pytest.mark.skipif(not POWERSHELL, reason="PowerShell is required")

MANAGED = [{"type": "Generic Service", "service": "FakeService"}]
OTHER = [{"type": "Generic Service", "service": "OtherService"}]


def check(tmp_path, **scenario):
    return run_transition(tmp_path, "Check", **scenario)


def assert_untouched(result):
    assert result["starts"] == 0 and result["stops"] == 0


# Ownership rules, in order (proposal 2.1).


def test_no_cluster_service_and_no_hadr_setting_is_standalone(tmp_path):
    result, log = check(tmp_path)
    assert result["code"] == 0
    assert_untouched(result)
    assert "[FillDB cluster check] Passed." in log


def test_hadr_setting_without_a_cluster_is_not_confirmed(tmp_path):
    result, log = check(tmp_path, hadr="1")
    assert result["code"] == 120
    assert_untouched(result)
    assert (
        "[FillDB cluster check] FAILED with exit code 120. The HADR Client setting is"
        " on, but no failover cluster is installed. No logging settings were changed"
        " for this service by this attempt." in log
    )


def test_cluster_node_with_a_complete_list_and_no_match_is_standalone(tmp_path):
    result, _ = check(
        tmp_path, hadr="1", clusSvc="Running", clusterList=OTHER, registry=OTHER
    )
    assert result["code"] == 0


@pytest.mark.parametrize("source", ["clusterList", "registry"])
def test_a_generic_service_resource_naming_the_service_is_cluster_managed(
    tmp_path, source
):
    # The same resource is listed on the active and the standby node.
    scenario = {"clusSvc": "Running", "clusterList": OTHER, "registry": OTHER}
    scenario[source] = MANAGED + OTHER
    if source == "registry":
        scenario["clusterList"] = MANAGED + OTHER
    result, log = check(tmp_path, **scenario)
    assert result["code"] == 119
    assert_untouched(result)
    assert (
        "[FillDB cluster check] FAILED with exit code 119. A failover cluster manages"
        " this service. No logging settings were changed for this service by this"
        " attempt." in log
    )


def test_registry_match_wins_when_the_list_cannot_be_read(tmp_path):
    result, _ = check(tmp_path, clusSvc="Running", listError=True, registry=MANAGED)
    assert result["code"] == 119


def test_unreadable_list_is_not_cleared_by_the_registry(tmp_path):
    result, log = check(tmp_path, clusSvc="Running", listError=True, registry=OTHER)
    assert result["code"] == 120
    assert "The cluster resource list could not be read." in log


@pytest.mark.parametrize(
    ("clus", "reason"),
    [
        ("Stopped", "The Cluster service is installed but not running."),
        ("error", "The Cluster service could not be checked."),
    ],
)
def test_cluster_service_not_running_or_unreadable(tmp_path, clus, reason):
    result, log = check(tmp_path, clusSvc=clus)
    assert result["code"] == 120
    assert reason in log


@pytest.mark.parametrize(
    "scenario",
    [
        {"clusterList": [{"type": "Generic Service", "service": ""}]},
        {
            "clusterList": OTHER,
            "registry": [{"type": "Generic Service", "service": ""}],
        },
        {
            "clusterList": OTHER,
            "registry": [{"type": "Generic Service", "service": "Third"}],
        },
        {"clusterList": OTHER, "registryError": True},
    ],
    ids=["blank list name", "blank registry name", "lists disagree", "registry error"],
)
def test_incomplete_or_conflicting_cluster_readings(tmp_path, scenario):
    result, _ = check(tmp_path, clusSvc="Running", **scenario)
    assert result["code"] == 120


def test_display_name_resolves_to_the_service_name_in_the_cluster(tmp_path):
    result, _ = check(tmp_path, displayOnly=True, clusSvc="Running", clusterList=MANAGED)
    assert result["code"] == 119


@pytest.mark.parametrize("target", ["Check", "Stopped"])
def test_a_name_that_matches_two_services_is_not_confirmed(tmp_path, target):
    result, log = run_transition(tmp_path, target, duplicate=True)
    assert result["code"] == 120
    assert_untouched(result)
    assert "More than one service matches the name FakeService" in log


# State checks.


@pytest.mark.parametrize("state", ["StartPending", "StopPending", "Paused"])
@pytest.mark.parametrize("target", ["Check", "Stopped"])
def test_pending_or_paused_service_is_left_alone(tmp_path, target, state):
    result, log = run_transition(
        tmp_path, target, initial=state, stopAfter=99999, startAfter=99999
    )
    assert result["code"] == 120
    assert_untouched(result)
    assert f"The service state is {state}." in log


@pytest.mark.parametrize("target", ["Check", "Stopped", "Running"])
def test_unreadable_state_is_left_alone(tmp_path, target):
    result, _ = run_transition(tmp_path, target, stateError=True)
    assert result["code"] == 120
    assert_untouched(result)


@pytest.mark.parametrize("target", ["Check", "Stopped"])
def test_running_dependent_service_blocks_the_stop(tmp_path, target):
    result, log = run_transition(
        tmp_path, target, dependents=[{"name": "Needy", "status": "Running"}]
    )
    assert result["code"] == 120
    assert_untouched(result)
    assert "Running services depend on it: Needy." in log


def test_stopped_dependent_service_does_not_block(tmp_path):
    result, _ = run_transition(
        tmp_path, "Stopped", dependents=[{"name": "Idle", "status": "Stopped"}]
    )
    assert result["ok"] and result["stops"] == 1


def test_unreadable_dependents_block_the_stop(tmp_path):
    result, _ = check(tmp_path, dependentsError=True)
    assert result["code"] == 120


# The restart sequence (proposal 2.2).


def test_stop_entry_names_the_module_and_the_start_to_come(tmp_path):
    result, log = run_transition(tmp_path, "Stopped")
    assert result["ok"]
    assert (
        "[FillDB stop] Stopped for FillDB performance logging. The task starts it"
        " again after the settings change." in log
    )


def test_service_stopped_by_someone_else_after_the_check_is_not_started(tmp_path):
    # The check sees Running. Another person stops the service. The stop step
    # then returns 121, so the task never sets its stop flag.
    (tmp_path / "check").mkdir()
    (tmp_path / "stop").mkdir()
    first, _ = check(tmp_path / "check")
    assert first["code"] == 0
    second, _ = run_transition(tmp_path / "stop", "Stopped", initial="Stopped")
    assert second["code"] == 121
    assert_untouched(second)


def test_start_without_the_stop_flag_does_not_start(tmp_path):
    result, log = run_transition(tmp_path, "Running", initial="Stopped", stop_flag="0")
    assert result["code"] == 120 and result["state"] == "Stopped"
    assert_untouched(result)
    assert (
        "[FillDB start] FAILED with exit code 120. This action has no record of"
        " stopping this service. The task did not start it." in log
    )


def test_cluster_takes_over_between_the_stop_and_the_start(tmp_path):
    result, log = run_transition(
        tmp_path, "Running", initial="Stopped", clusSvc="Running", clusterList=MANAGED
    )
    assert result["code"] == 119 and result["state"] == "Stopped"
    assert_untouched(result)
    assert (
        "[FillDB start] FAILED with exit code 119. A failover cluster now manages this"
        " service. The task stopped this service and changed its logging settings. It"
        " did not start the service again. The task did not schedule a reset." in log
    )


def test_ownership_becomes_unclear_between_the_stop_and_the_start(tmp_path):
    result, log = run_transition(tmp_path, "Running", initial="Stopped", hadr="1")
    assert result["code"] == 120
    assert_untouched(result)
    assert "It did not start the service again." in log


def test_start_retry_is_refused_after_a_cluster_takes_over(tmp_path):
    result, log = run_transition(
        tmp_path,
        "Running",
        initial="Stopped",
        ignoreStarts=1,
        clusSvc="Running",
        clusterList=OTHER,
        registry=OTHER,
        takeOverAt=10,
    )
    assert result["code"] == 119 and result["state"] == "Stopped"
    assert result["starts"] == 1
    assert "Requesting the start once more" not in log
    assert "A failover cluster now manages this service." in log


def test_recovery_is_refused_after_a_cluster_takes_over(tmp_path):
    result, log = run_transition(
        tmp_path,
        "Stopped",
        failAfterStop=True,
        clusSvc="Running",
        clusterList=OTHER,
        registry=OTHER,
        takeOverOnStop=True,
    )
    assert result["code"] == 115 and result["state"] == "Stopped"
    assert result["stops"] == 1 and result["starts"] == 0
    assert "Recovery refused with exit code 119." in log
    assert "operator intervention required" in log


def test_failed_stop_of_a_standalone_service_is_recovered(tmp_path):
    result, log = run_transition(tmp_path, "Stopped", failAfterStop=True)
    assert result["code"] == 115 and result["state"] == "Running"
    assert result["starts"] == 1
    assert "Recovery: restoring Running" in log


def test_cluster_managed_service_gets_no_stop_or_start(tmp_path):
    for target, initial in (("Stopped", "Running"), ("Running", "Stopped")):
        folder = tmp_path / target
        folder.mkdir()
        result, _ = run_transition(
            folder, target, initial=initial, clusSvc="Running", clusterList=MANAGED
        )
        assert result["code"] == 119
        assert_untouched(result)


# A stopped service is never started (Duncan's verification requirement 2,
# 12-29-2026): not by the stop step, the start step, a start retry, the
# recovery branch or a scheduled reset.


@pytest.mark.parametrize(
    "failure",
    [
        {},
        {"failStart": True},
        {"failBeforeStop": True},
        {"failAfterStop": True},
        {"ignoreStarts": 5},
        {"lateStop": 2},
    ],
    ids=[
        "plain",
        "start error",
        "stop rejected",
        "error after stop",
        "ignored starts",
        "late stop",
    ],
)
@pytest.mark.parametrize(
    ("target", "flag"),
    [("Check", "1"), ("Stopped", "1"), ("Running", "0")],
    ids=["check or reset check", "stop step", "start without flag"],
)
def test_already_stopped_service_is_never_started(tmp_path, target, flag, failure):
    result, _ = run_transition(
        tmp_path, target, initial="Stopped", stop_flag=flag, **failure
    )
    assert result["code"] in {120, 121}
    assert result["state"] == "Stopped"
    assert_untouched(result)


def test_reset_check_finds_the_service_already_stopped(tmp_path):
    result, log = check(tmp_path, initial="Stopped")
    assert result["code"] == 121
    assert_untouched(result)
    assert (
        "[FillDB cluster check] FAILED with exit code 121. The service was already"
        " stopped. The task did not start it." in log
    )


def test_reset_check_with_an_unreadable_list(tmp_path):
    result, _ = check(tmp_path, clusSvc="Running", listError=True)
    assert result["code"] == 120
