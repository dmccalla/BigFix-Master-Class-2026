# Copyright (c) 2026 Duncan McCalla
# SPDX-License-Identifier: MIT

"""The one-task collection keeps the helper and queries in step with the source.

Collect Deployment Information is the source for every DI request, and
Tasks and Analyses/Support/DeploymentApiRequest.ps1 is the source for the
helper that sends them. Collect Data for Client Performance Analysis embeds
a copy of the helper and sends some of the requests. A copy that falls
behind runs older code. A query that drifts gives the report a different
number depending on which task collected the data.
"""

import hashlib
import json
import re
from pathlib import Path

import pytest
from defusedxml import ElementTree as ET

TASKS = Path(__file__).resolve().parents[1] / "Tasks and Analyses"
SOURCE_HELPER = TASKS / "Support" / "DeploymentApiRequest.ps1"
SOURCE_TASK = next(
    (TASKS / "Individual Tasks").glob("* -- Collect Deployment Information (2.5).bes")
)
HELPER_TASKS = sorted(
    path
    for path in TASKS.rglob("*.bes")
    if "DI_REQUEST_HELPER_EOF" in path.read_text(encoding="utf-8")
)
MODULE_TASKS = [path for path in HELPER_TASKS if path != SOURCE_TASK]

LOOP_TASK = "Collect Data for Client Performance Analysis"

# The DI requests the task sends, in the order it sends them. A request that
# is added, removed or moved must be changed here as well. The list matches
# the main Workbench task. DI-136 to DI-139 are the master operator content
# counts.
SUBSET_REQUESTS = {
    LOOP_TASK: [
        105,
        174,
        122,
        123,
        124,
        125,
        132,
        133,
        134,
        135,
        136,
        137,
        138,
        139,
        140,
        141,
        142,
        143,
        88,
        160,
        180,
    ],
}

# Requests that differ from Collect Deployment Information on purpose. Each
# one is listed so that any other difference fails this test.
KNOWN_DIFFERENCES = {
    # Reads only _BESClient_Report_MinimumAnalysisInterval, not every Client
    # setting. The Client Performance module needs only that setting.
    (LOOP_TASK, 88),
}

# One helper request line. The query number identifies the DI request.
_REQUEST = re.compile(
    r'^\s*waithidden .*"\{parameter "diRequestHelper"\}" -Mode Request '
    r".*-QueryNumber (\d+)\b.*$",
    re.MULTILINE,
)
_INIT = re.compile(
    r'^\s*waithidden .*"\{parameter "diRequestHelper"\}" -Mode Init .*$',
    re.MULTILINE,
)
_QUERY = re.compile(r'-EncodedRelevance "(\S+)" -Capture "\{parameter "([^"\n]+)"\}"')


def _task_name(path: Path) -> str:
    """The task title without the product prefix and version."""
    return path.stem.split(" -- ", 1)[1].rsplit(" (", 1)[0]


def _script(path: Path) -> str:
    """The action script as BigFix reads it, with XML escaping undone."""
    return ET.parse(path).findtext(".//ActionScript")


def _embedded_helper(path: Path) -> str:
    text = _script(path)
    body = text.split("createfile until DI_REQUEST_HELPER_EOF\n", 1)[1]
    # ActionScript writes a literal { as {{ inside createfile.
    return body.split("DI_REQUEST_HELPER_EOF\n", 1)[0].replace("{{", "{")


def _requests(path: Path) -> dict[int, str]:
    """Each request line by query number, in the order the task sends them."""
    found: dict[int, str] = {}
    for match in _REQUEST.finditer(_script(path)):
        number = int(match.group(1))
        assert number not in found, f"{path.name} sends DI-{number:03d} twice"
        found[number] = match.group(0).strip()
    return found


def _query_contract(lines: list[str]) -> str:
    """The query list hash: each query and its capture file, in order."""
    entries = [
        _QUERY.search(line).groups() for line in lines if " -Resource query " in line
    ]
    return hashlib.sha256(json.dumps(entries, separators=(",", ":")).encode()).hexdigest()


def test_module_tasks_with_helper_copies_are_found() -> None:
    assert {_task_name(path) for path in MODULE_TASKS} == {LOOP_TASK}


@pytest.mark.parametrize("path", HELPER_TASKS, ids=_task_name)
def test_embedded_helper_matches_the_source_file(path: Path) -> None:
    assert _embedded_helper(path) == SOURCE_HELPER.read_text(encoding="utf-8")


@pytest.mark.parametrize("path", MODULE_TASKS, ids=_task_name)
def test_module_task_sends_the_expected_requests(path: Path) -> None:
    """No request may be missing, extra or out of order."""
    source = list(_requests(SOURCE_TASK))
    expected = SUBSET_REQUESTS[_task_name(path)]

    assert list(_requests(path)) == expected
    assert set(expected) <= set(source), "The task sends a request the source lacks"


@pytest.mark.parametrize("path", MODULE_TASKS, ids=_task_name)
def test_module_task_requests_match_collect_deployment_information(
    path: Path,
) -> None:
    source = _requests(SOURCE_TASK)
    requests = _requests(path)
    assert requests, f"No DI requests found in {path.name}"

    differ = {number for number, line in requests.items() if line != source.get(number)}
    expected = {number for task, number in KNOWN_DIFFERENCES if task == _task_name(path)}

    assert differ == expected, (
        "A DI request must match Collect Deployment Information line for line. "
        f"Different: {sorted(differ)}. Listed as known: {sorted(expected)}."
    )


@pytest.mark.parametrize("path", HELPER_TASKS, ids=_task_name)
def test_run_summary_plan_matches_the_requests_the_task_sends(path: Path) -> None:
    """The run summary reports a planned count and a query list hash.

    The one-task collection passes its own values at Init, and they must
    describe the requests it really sends. Collect Deployment Information
    passes none, so the helper works the plan out from the sections selected.
    """
    init = _INIT.search(_script(path)).group(0)
    planned = re.search(r" -PlannedRequests (\d+)\b", init)
    contract = re.search(r" -QueryContract ([0-9a-f]{64})\b", init)
    lines = list(_requests(path).values())

    if _task_name(path) not in SUBSET_REQUESTS:
        assert planned is None and contract is None
        return
    assert planned and int(planned.group(1)) == len(lines)
    assert contract and contract.group(1) == _query_contract(lines)
