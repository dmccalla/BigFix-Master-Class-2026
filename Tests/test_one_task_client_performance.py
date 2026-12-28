# Copyright (c) 2026 Duncan McCalla
# SPDX-License-Identifier: MIT

r"""One task collects everything Client Performance Analysis reads.

Collect Data for Client Performance Analysis writes the Client Loop files to
Results\Client_Loop and its deployment data to
Results\Client_Loop\Deployment_Information. The application reads that copy
for this module, as the main Workbench does. A collection made with the two
separate tasks still works. There the module reads
Results\Deployment_Information.
"""

from pathlib import Path

import get_loop_health as loop
import pytest
from defusedxml import ElementTree as ET
from run_diagnostics import discover_loop_ancillary_inputs

TASKS = Path(__file__).resolve().parents[1] / "Tasks and Analyses"
TASK = next(TASKS.rglob("* -- Collect Data for Client Performance Analysis (2.5).bes"))
ROOT_NAME = "BigFix_Master_Class"


def _collection(tmp_path: Path, *, own: bool, full: bool) -> tuple[Path, Path]:
    """A Results folder with a loop capture. Returns Results and the capture."""
    results = tmp_path / ROOT_NAME / "Platform" / "Results"
    capture = results / "Client_Loop" / "Client_Loop_12-28-2026_1200.xml"
    capture.parent.mkdir(parents=True)
    capture.write_text("<BESAPI/>", encoding="utf-8")
    if own:
        (capture.parent / "Deployment_Information").mkdir()
    if full:
        (results / "Deployment_Information").mkdir()
    return results, capture


@pytest.mark.parametrize("above", [0, 1, 2], ids=["Results", "Platform", "root"])
def test_module_reads_the_tasks_own_deployment_copy(tmp_path: Path, above: int) -> None:
    """The copy inside Client_Loop wins over the full capture beside it.

    The result is the same whichever folder the consultant selects.
    """
    results, capture = _collection(tmp_path, own=True, full=True)
    own = (capture.parent / "Deployment_Information").resolve()
    data_folder = [results, *results.parents][above]

    found = discover_loop_ancillary_inputs(data_folder, capture)

    assert found["deployment_info_folder"] == own
    assert loop.discover_deployment_info_folder(capture, data_folder) == own
    assert loop.discover_deployment_info_folder(capture) == own


def test_a_collection_from_the_two_separate_tasks_still_reads(tmp_path: Path) -> None:
    results, capture = _collection(tmp_path, own=False, full=True)
    full = (results / "Deployment_Information").resolve()

    assert (
        discover_loop_ancillary_inputs(results, capture)["deployment_info_folder"] == full
    )
    assert loop.discover_deployment_info_folder(capture, results) == full


def test_task_keeps_its_deployment_copy_inside_client_loop() -> None:
    """The backup and the clean-up of Client_Loop then cover the copy too."""
    script = ET.parse(TASK).findtext(".//DefaultAction/ActionScript") or ""

    assert (
        'parameter "deploymentInfoResultsFolder" = '
        r'"{parameter "loopResultsFolder" & "\Deployment_Information"}"'
    ) in script
    backup = script.index(
        'xcopy "{parameter "loopResultsFolder"}" "{parameter "loopResultsBackupFolder"}" /E /Y'
    )
    remove = script.index('rd /s /q "{parameter "loopResultsFolder"}"')
    create = script.index('mkdir "{parameter "loopResultsFolder"}"')
    write = script.index('folder create "{parameter "deploymentInfoResultsFolder"}"')
    assert backup < remove < create < write


def test_task_form_names_the_results_folder() -> None:
    text = TASK.read_text(encoding="utf-8")

    assert rf"<code>{ROOT_NAME}\Platform\Results</code>" in text
    assert "Client_Performance" not in text
    assert "It includes the deployment data you need." in text
