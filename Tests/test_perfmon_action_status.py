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


# Windows does not search the current folder for a program named without a
# path when this variable is set. Some shells set it.
SETTING = "NoDefaultCurrentDirectoryInExePath"


def _environment(setting_on: bool) -> dict[str, str]:
    """A child environment with the setting on or off.

    The test process keeps its own environment. Only the cmd.exe child gets
    this copy, so the machine and the shell are left as they are.
    """
    env = {k: v for k, v in os.environ.items() if k.casefold() != SETTING.casefold()}
    if setting_on:
        env[SETTING] = "1"
    return env


def _run_batch(batch: Path, env: dict[str, str]) -> subprocess.CompletedProcess:
    """Run a test batch file by its full path, in its own folder.

    A bare file name failed with "'setup.bat' is not recognized" wherever
    the setting above was on, before the batch ran at all.

    /S with the doubled quotes makes cmd.exe take the quoted path as
    written. Without it a space beside an ampersand or a parenthesis in a
    folder name splits the path.
    """
    return subprocess.run(
        f'cmd.exe /D /S /C ""{batch}""',
        cwd=batch.parent,
        env=env,
        capture_output=True,
        stdin=subprocess.DEVNULL,
        timeout=15,
    )


@pytest.fixture(params=[True, False], ids=["setting on", "setting off"])
def child_env(request):
    """Run each batch case with the Windows setting on and off."""
    return _environment(request.param)


@pytest.mark.skipif(os.name != "nt", reason="Requires cmd.exe")
@pytest.mark.parametrize(
    "folder", ["plain", "with a space", "with (parentheses) & an ampersand"]
)
def test_a_batch_runs_by_its_full_path_from_any_folder(tmp_path, child_env, folder):
    """The invocation alone: the exit code comes back and the folder is right."""
    home = tmp_path / folder
    home.mkdir()
    batch = home / "setup.bat"
    batch.write_text("echo ran>>calls.txt\nexit /b 7\n", encoding="ascii")

    result = _run_batch(batch, child_env)

    assert result.returncode == 7, result.stderr
    assert (home / "calls.txt").read_text().split() == ["ran"]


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
    tmp_path, setup, child_env, create, start, expected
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
    result = _run_batch(batch, child_env)
    assert result.returncode & 0xFFFFFFFF == expected & 0xFFFFFFFF, result.stderr
    calls = (tmp_path / "calls.txt").read_text().splitlines()
    assert calls == ["stop", "delete", "create"] + ([] if create else ["start"])
