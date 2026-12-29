# Copyright (c) 2026 Duncan McCalla
# SPDX-License-Identifier: MIT
#
# Master Class Diagnostics Workbench
# See the LICENSE and NOTICE files in the project root for license text and attribution.

"""Make the Console stop on a failed PerfMon setup before later steps reset the code."""

import os
import re
import subprocess
from pathlib import Path

import pytest
from defusedxml import ElementTree as ET

SITE = next(
    parent / "Tasks and Analyses"
    for parent in Path(__file__).resolve().parents
    if (parent / "Tasks and Analyses").is_dir()
)
TASKS = list(SITE.rglob("* -- Setup and Run PerfMon Counters (*.bes"))
TASKS += list(SITE.rglob("* -- Day 2 - Performance Capture *.bes"))


def test_setup_tasks_present():
    assert any(" -- Setup and Run PerfMon Counters (" in p.name for p in TASKS)


@pytest.fixture(params=TASKS, ids=lambda path: path.parent.name)
def setup(request):
    script = ET.parse(request.param).findtext(".//ActionScript")
    batch = re.search(
        r"createfile until _END_\n((?:(?!_END_).)*logman create counter BFPerf .*?)\n_END_",
        script,
        re.S,
    )
    assert batch
    call = next(
        i
        for i, line in enumerate(script.splitlines())
        if line.startswith("waithidden cmd.exe ")
        and line.endswith('\\perfmonSetup.bat"}"')
    )
    assert script.splitlines()[call + 1] == "continue if {exit code of action = 0}"
    return batch[1].splitlines()


def test_setup_propagates_native_errors(setup):
    create, start = [
        i
        for i, line in enumerate(setup)
        if line.startswith(("logman create ", "logman start "))
    ]
    assert setup[create + 1] == 'if not "%errorlevel%"=="0" exit /b %errorlevel%'
    assert setup[start + 1] == "exit /b %errorlevel%"
    assert all(setup[i].endswith("2>&1") for i in (create, start))


@pytest.mark.skipif(os.name != "nt", reason="Requires cmd.exe")
@pytest.mark.parametrize(
    "create, start, expected",
    [(0, 0, 0), (5, 0, 5), (0, 9, 9), (-2, 0, -2)],
)
def test_setup_batch_stops_before_masking_failures(
    tmp_path, setup, create, start, expected
):
    # Replace every logman call. Tests must never touch a real counter set.
    # Failed cleanup is normal on a host with no prior BFPerf capture.
    codes = {"stop": 2, "delete": 2, "create": create, "start": start}
    lines = []
    for line in setup:
        if line.startswith("logman "):
            step = line.split()[1]
            lines += [f"echo {step}>>calls.txt", f"cmd.exe /D /C exit {codes[step]}"]
        else:
            assert line.startswith(("@rem ", "if not ", "exit /b "))
            lines.append(line)
    batch = tmp_path / "setup.bat"
    batch.write_text("\n".join(lines) + "\n", encoding="ascii")
    result = subprocess.run(
        ["cmd.exe", "/D", "/C", batch.name],
        cwd=tmp_path,
        capture_output=True,
        stdin=subprocess.DEVNULL,
        timeout=15,
    )
    assert result.returncode & 0xFFFFFFFF == expected & 0xFFFFFFFF
    calls = (tmp_path / "calls.txt").read_text().splitlines()
    assert calls == ["stop", "delete", "create"] + ([] if create else ["start"])
