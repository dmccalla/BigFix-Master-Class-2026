# Copyright (c) 2026 Duncan McCalla
# SPDX-License-Identifier: MIT
#
# Master Class Diagnostics Workbench
# See the LICENSE and NOTICE files in the project root for license text and attribution.

"""Service restarts in the tasks must wait for the service and fail visibly.

A task that stops a service, waits a fixed ten seconds, and starts it again without checking
either result can leave the service down and still report success. Every stop and start must
wait for the service state and be followed by a failure check. The curl that creates the
auto-disable action must fail on an HTTP error and be checked too, or a task can leave logging
on with no disable action and still report success.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from Utilities.service_transition_commands import (
    _gate_passes,
    api_step_command,
    service_command,
    unescape_xml,
)

HERE = Path(__file__).resolve()
SITE = next(
    p / "Tasks and Analyses" for p in HERE.parents if (p / "Tasks and Analyses").is_dir()
)
TASKS = sorted(SITE.rglob("*.bes"))
GATE = re.compile(r"^\s*continue if \{\{?exit code of action = 0\}\s*$")


def _lines(path: Path) -> list[str]:
    return path.read_bytes().decode("utf-8-sig", errors="replace").splitlines()


def _next_nonblank(lines: list[str], index: int) -> str:
    for line in lines[index + 1 :]:
        if line.strip():
            return line
    return ""


def _next_command(lines: list[str], index: int) -> int:
    """Index of the next line that is not blank and not a comment."""
    for position in range(index + 1, len(lines)):
        text = lines[position].strip()
        if text and not text.startswith("//"):
            return position
    return len(lines)


@pytest.mark.parametrize("path", TASKS, ids=lambda p: p.name[-60:])
def test_no_task_uses_a_blind_net_stop_or_start(path: Path) -> None:
    for line in _lines(path):
        assert not re.search(r"cmd\.exe /C net (stop|start) ", line), line.strip()[:120]


@pytest.mark.parametrize("path", TASKS, ids=lambda p: p.name[-60:])
def test_every_service_stop_and_start_waits_and_is_checked(path: Path) -> None:
    """Every service request and cluster check is the generated command.

    A stop or start must end the action when it fails. Since HC10 (12-29-2026) a
    cluster check in a reset keeps its result in its parameter, so the reset can
    skip its changes and report the result at the end.
    """
    lines = _lines(path)
    for i, line in enumerate(lines):
        if "powershell.exe" in line and "Get-Service" in line:
            gate = unescape_xml(_next_nonblank(lines, i)).strip()
            identity = re.search(
                r"\$Name='([^']+)'; \$Target='(Stopped|Running|Check)'; "
                r"\$HCKey='([^']+)';",
                line,
            )
            assert identity, f"Unmanaged service command: {line.strip()[:120]}"
            name, target, key = identity.groups()
            passes = _gate_passes(target, key, gate)
            assert passes, f"no failure check after: {line.strip()[:100]}"
            assert line.strip() == service_command(name, target, key, passes)
            assert "WaitForStatus(" not in line


def test_inline_service_commands_fit_windows_command_lines() -> None:
    """BigFix starts powershell.exe directly, so the process limit applies.

    A Windows command line holds at most 32,767 characters. The 8,191 limit
    belongs to cmd.exe, which these commands do not use. Since HC10 the cluster
    functions make a generated stop or start about 12,600 characters.
    """
    for target in ("Stopped", "Running", "Check"):
        command = service_command("FillDB", target, "filldbperf-restore", 2)
        assert len(command) < 32767


@pytest.mark.parametrize("path", TASKS, ids=lambda p: p.name[-60:])
def test_the_disable_action_post_fails_loudly(path: Path) -> None:
    lines = _lines(path)
    for i, line in enumerate(lines):
        if "curl" in line and "-X POST" in line:
            assert "--fail" in line, line.strip()[:120]
            if line.lstrip().startswith("runhidden "):
                # Since 12-21-2026 the Windows post runs in the background. A
                # step waits up to 5 minutes for its result, then the check.
                waiter = _next_command(lines, i)
                assert "$HCStep='post';" in lines[waiter], line.strip()[:100]
                assert GATE.match(lines[_next_command(lines, waiter)]), (
                    f"no failure check after: {line.strip()[:100]}"
                )
            else:
                # Linux: curl ends the post itself after 5 minutes.
                assert line.rstrip().endswith("--fail"), line.strip()[:120]
                assert "--max-time 300" in line, line.strip()[:120]
                assert GATE.match(_next_nonblank(lines, i)), (
                    f"no failure check after: {line.strip()[:100]}"
                )


API_STEP = re.compile(r"\$HCStep='(probe|login|post)'; \$(?:HCUrl|HCOutFile)='([^']*)';")


@pytest.mark.parametrize("path", TASKS, ids=lambda p: p.name[-60:])
def test_api_steps_match_the_shipped_body_and_are_checked(path: Path) -> None:
    """Each probe, login and post wait is the current API step body.

    Added 12-21-2026 with the limits approved then: 15 minutes for the
    Root Server API, 5 minutes each for the login and the post.
    """
    lines = _lines(path)
    for i, line in enumerate(lines):
        # Some tasks store ActionScript as escaped XML text, not CDATA.
        if "&lt;" in line:
            line = line.replace("&lt;", "<").replace("&gt;", ">").replace("&amp;", "&")
        step = API_STEP.search(line)
        if not step:
            continue
        assert line.strip() == api_step_command(*step.groups()), (path.name, i + 1)
        assert GATE.match(lines[_next_command(lines, i)]), (path.name, i + 1)


@pytest.mark.parametrize("path", TASKS, ids=lambda p: p.name[-60:])
def test_every_cleanup_post_waits_for_the_api_first(path: Path) -> None:
    """A login or Windows post runs only after the API probe passed."""
    lines = _lines(path)
    probed = False
    for line in lines:
        text = line.strip()
        if "$HCStep='probe';" in text:
            probed = True
        elif text.startswith("runhidden cmd.exe"):
            assert probed, (path.name, text[:80])
            step = "login" if " login -q " in text else "post"
            if step == "post":
                probed = False
            assert "__HC_STEP_OK__" in text and "__HC_STEP_FAILED__" in text
            assert f"HC_api_{step}.txt" in text


def test_inline_api_steps_fit_windows_command_lines() -> None:
    for step in ("probe", "login", "post"):
        assert len(api_step_command(step, "x" * 200)) < 8191


@pytest.mark.parametrize("path", TASKS, ids=lambda p: p.name[-60:])
def test_no_task_logs_every_action_line(path: Path) -> None:
    """action log all writes each substituted line to the Client log.

    That includes the API password. Use it only while
    troubleshooting and remove it before the task ships.
    """
    for line in _lines(path):
        assert "action log all" not in line.lower(), path.name
