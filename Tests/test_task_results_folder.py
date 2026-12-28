# Copyright (c) 2026 Duncan McCalla
# SPDX-License-Identifier: MIT

r"""Every collection task writes to the one Results folder the reports read.

A consultant points the application at <drive>\BigFix_Master_Class\Platform\Results.
On 12-28-2026 a Health Check task was found writing to a folder of its own
under Platform. The application did not find its files, an earlier run was
never backed up and each run left another folder. These tests hold every
task here to the shared folders, including one added later.
"""

import re
from pathlib import Path
from xml.etree import ElementTree as ET

import pytest

TASKS = Path(__file__).resolve().parents[1] / "Tasks and Analyses"
_PARAMETER = re.compile(r'^\s*parameter "(\w+)"\s*=\s*(.*?)\s*$', re.MULTILINE)

# The root folder on the Root Server. Nothing may follow it.
ROOT = r'"{parameter "driveLetter" & "\BigFix_Master_Class\" & parameter "checkType"}"'
RESULTS = r'"{parameter "rootFolder" & "\Results"}"'
FULL_CAPTURE = r'"{parameter "resultsFolder" & "\Deployment_Information"}"'


def _scripts():
    """Each task file name with one of its action scripts, XML escapes resolved."""
    found = []
    for path in sorted(TASKS.rglob("*.bes")):
        for node in ET.parse(path).iter("ActionScript"):
            found.append((path.name, node.text or ""))
    return found


def _definitions(name):
    return [
        (task, value)
        for task, script in _scripts()
        for parameter, value in _PARAMETER.findall(script)
        if parameter == name
    ]


def test_tasks_define_a_root_folder():
    # A rename of the parameter would make the tests below pass on nothing.
    assert len(_definitions("rootFolder")) >= 5
    assert len(_definitions("resultsFolder")) >= 5


@pytest.mark.parametrize(("task", "value"), _definitions("rootFolder"))
def test_root_folder_has_no_folder_of_its_own(task, value):
    """A task that adds a module name or an action ID writes where the
    application does not look."""
    assert value == ROOT, f"{task}: {value}"


@pytest.mark.parametrize(("task", "value"), _definitions("resultsFolder"))
def test_results_folder_is_the_shared_one(task, value):
    assert value == RESULTS, f"{task}: {value}"


def test_only_the_full_capture_writes_results_deployment_information():
    r"""Results\Deployment_Information belongs to Collect Deployment Information.

    It writes every capture type and replaces the folder on each run. A
    partial copy written there by another task would mix two runs.
    """
    writers = {
        task
        for task, value in _definitions("deploymentInfoResultsFolder")
        if value == FULL_CAPTURE
    }
    assert len(writers) == 1
    assert "Collect Deployment Information" in next(iter(writers))


@pytest.mark.parametrize(
    ("task", "folder", "backup"),
    [
        (
            "Collect Client Performance Counter Analysis Data",
            "loopResultsFolder",
            "loopResultsBackupFolder",
        ),
        (
            "Collect Data for Client Performance Analysis",
            "loopResultsFolder",
            "loopResultsBackupFolder",
        ),
        (
            "Collect Deployment Information",
            "deploymentInfoResultsFolder",
            "deploymentInfoResultsBackupFolder",
        ),
    ],
)
def test_task_keeps_one_run_and_backs_up_the_last(task, folder, backup):
    """Results holds a single run. The earlier run moves to Backup first."""
    (path,) = TASKS.rglob(f"* -- {task} (*).bes")
    script = ET.parse(path).findtext(".//DefaultAction/ActionScript") or ""

    copy = script.index(
        f'xcopy "{{parameter "{folder}"}}" "{{parameter "{backup}"}}" /E /Y'
    )
    remove = script.index(f'rd /s /q "{{parameter "{folder}"}}"')
    assert copy < remove
    values = dict(_PARAMETER.findall(script))
    assert r"\Backup" in values[backup] or "BackupFolder" in values[backup]
