# Copyright (c) 2026 Duncan McCalla
# SPDX-License-Identifier: MIT
#
# Master Class Diagnostics Workbench
# See the LICENSE and NOTICE files in the project root for license text and attribution.

"""Static checks of the HC10 cluster safety in the shipped tasks.

Approved 12-29-2026 (revision 2 of the HC10 proposal). This site has the FillDB
performance logging tasks only. It has no Day tasks and no relay tasks:

- Each action checks how a service is managed before its first change. 119 means
  a failover cluster manages it, 120 means the task cannot confirm that it is
  safe, and 121 means the service is already stopped.
- A start runs only after the same action stopped the service. The stop step
  sets a flag that the start reads.
- Nothing but settings and registry writes sits between a stop and its start.
- The scheduled reset and POST HEALTH CHECK ONLY check before a reset.

Tests/test_cluster_guard_behavior.py runs the PowerShell itself.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from Utilities.service_transition_commands import unescape_xml

HERE = Path(__file__).resolve()
SITE = next(
    p / "Tasks and Analyses" for p in HERE.parents if (p / "Tasks and Analyses").is_dir()
)
TASKS = sorted(SITE.rglob("*.bes"))
SERVICE = re.compile(
    r"\$Name='([^']+)'; \$Target='(Stopped|Running|Check)'; \$HCKey='([^']+)';"
)
LINUX_CHECK = "[Relay Server cluster check]"
GATE = re.compile(r"continue if \{exit code of action = 0\}")
# What may sit between a stop and its start. A failed write here leaves the
# service stopped, so the window holds only the settings change itself.
WINDOW = re.compile(
    r"(//|if \{|elseif \{|else$|endif$|setting |regset |regdelete |parameter "
    r"|waithidden cmd\.exe /C ping 127\.0\.0\.1 -n \d+ -w 500> nul$)"
)
# Statements that change something. The 116 and 117 checks, the -1 exit and the
# service and cluster checks only read or report.
CHANGE = re.compile(
    r"(waithidden|wait |runhidden|run |setting |regset|regdelete|delete |move |copy "
    r"|createfile|folder create|folder delete)"
)
NOT_A_CHANGE = re.compile(
    r'exit 11[67]"|cmd\.exe /C exit -1|exit 255"|exit -1$|\$Target=\'Check\''
    r"|\[Relay Server cluster check\]"
)
DAY3_KEYS = [
    "root",
    "webreports",
    "webui",
    "filldbdebug",
    "pluginportal",
    "explorer",
    "mcp",
]
DAY4_KEYS = [
    f"{key}-reset"
    for key in (
        "root",
        "webreports",
        "webui",
        "filldbdebug",
        "filldbperf",
        "pluginportal",
        "explorer",
        "mcp",
    )
]


def _normal(line: str) -> str:
    """The statement as the final action runs it: unescaped, single braces."""
    return unescape_xml(line).strip().replace("{{", "{")


def _lines(path: Path) -> list[str]:
    return path.read_bytes().decode("utf-8-sig").splitlines()


def _segments(lines: list[str]) -> list[int]:
    """For each line, 0 in the task's own action, or the number of its createfile."""
    owner = []
    current = 0
    token = None
    count = 0
    for line in lines:
        text = line.strip()
        if token is not None and text == token:
            owner.append(current)
            current, token = 0, None
            continue
        owner.append(current)
        start = re.match(r"createfile until (\S+)$", text)
        if token is None and start:
            count += 1
            current, token = count, start[1]
    return owner


def _pname(prefix: str, key: str) -> str:
    return prefix + key.replace("-", "_")


def _task(fragment: str) -> Path:
    found = [path for path in TASKS if fragment in path.name]
    assert len(found) == 1, fragment
    return found[0]


def _action(lines: list[str]) -> range:
    """The line numbers of the task's own ActionScript."""
    start = next(i for i, line in enumerate(lines) if "<ActionScript" in line)
    return range(start + 1, len(lines))


@pytest.mark.parametrize("path", TASKS, ids=lambda p: p.name[-60:])
def test_every_start_follows_a_stop_by_the_same_action(path: Path) -> None:
    """The stop step sets its flag. The start names the same key and reads it."""
    lines = _lines(path)
    open_key = None
    for i, line in enumerate(lines):
        match = SERVICE.search(line)
        if not match or match[2] == "Check":
            continue
        _, target, key = match.groups()
        if target == "Stopped":
            assert open_key is None, (path.name, i + 1)
            following = [_normal(value) for value in lines[i + 1 :] if value.strip()][:2]
            assert GATE.fullmatch(following[0]), (path.name, i + 1)
            assert following[1] == f'parameter "{_pname("hcStopped_", key)}" = "1"', (
                path.name,
                i + 1,
            )
            open_key = key
        else:
            assert open_key == key, (path.name, i + 1)
            assert f'parameter "{_pname("hcStopped_", key)}" of action' in line
            open_key = None
    assert open_key is None, path.name


@pytest.mark.parametrize("path", TASKS, ids=lambda p: p.name[-60:])
def test_stop_start_windows_hold_only_the_settings_change(path: Path) -> None:
    lines = _lines(path)
    stop = None
    for i, line in enumerate(lines):
        match = SERVICE.search(line)
        if match and match[2] == "Stopped":
            stop = i
        elif match and match[2] == "Running":
            assert stop is not None
            # Skip the stop gate and the flag.
            body = [_normal(value) for value in lines[stop + 1 : i] if value.strip()][2:]
            for text in body:
                assert WINDOW.match(text), (path.name, i + 1, text[:100])
            stop = None


def _first_change(lines: list[str], scope: range) -> int:
    for i in scope:
        text = _normal(lines[i])
        if CHANGE.match(text) and not NOT_A_CHANGE.search(text):
            return i
    raise AssertionError("No change found")


INDIVIDUAL = [
    path
    for path in TASKS
    if path.parent.name == "Individual Tasks"
    and SERVICE.search(path.read_text(encoding="utf-8-sig"))
    and "POST HEALTH CHECK ONLY" not in path.name
]


@pytest.mark.parametrize("path", INDIVIDUAL, ids=lambda p: p.name[-60:])
def test_enable_and_restore_tasks_check_before_their_first_change(path: Path) -> None:
    lines = _lines(path)
    main = [i for i in _action(lines) if _segments(lines)[i] == 0]
    change = _first_change(lines, main)
    checks = [i for i in main if "$Target='Check'" in lines[i] or LINUX_CHECK in lines[i]]
    assert checks and max(checks[:2]) < change, path.name
    for i in checks:
        gate = next(_normal(value) for value in lines[i + 1 :] if value.strip())
        assert GATE.fullmatch(gate), (path.name, i + 1)
    if "Relay Server" in path.name:
        # Windows and Linux each check first.
        assert "$Target='Check'" in lines[checks[0]]
        assert LINUX_CHECK in lines[checks[1]]


@pytest.mark.parametrize("path", TASKS, ids=lambda p: p.name[-60:])
def test_every_reset_checks_before_it_changes_anything(path: Path) -> None:
    """The scheduled reset, Day 4 and POST HEALTH CHECK ONLY share this block."""
    lines = _lines(path)
    begins = [
        (i, re.search(r"// HC-RESET BEGIN (\w+)", line)[1])
        for i, line in enumerate(lines)
        if "// HC-RESET BEGIN " in line
    ]
    for begin, module in begins:
        end = next(
            i for i in range(begin, len(lines)) if f"// HC-RESET END {module}" in lines[i]
        )
        block = [_normal(line) for line in lines[begin:end]]
        guard = _pname("hcGuard_", f"{module}-reset")
        keep = f'parameter "{guard}" = "{{exit code of action | 120}}"'
        assert keep in block, (path.name, module)
        gated = block.index(f'if {{parameter "{guard}" of action = "0"}}')
        checks = [
            k
            for k, text in enumerate(block)
            if (f"$HCKey='{module}-reset';" in text and "$Target='Check'" in text)
            or LINUX_CHECK in text
        ]
        assert checks and max(checks) < gated
        for k, text in enumerate(block):
            if text.startswith("setting ") or (
                SERVICE.search(text) and "$Target='Check'" not in text
            ):
                assert k > gated, (path.name, module, text[:80])
        after = next(_normal(line) for line in lines[end + 1 :] if line.strip())
        if "Day 4" in path.name:
            # Day 4 carries on with the other modules and reports at the end.
            assert 'parameter "hcGuard_' not in after
        else:
            assert after == (
                f'continue if {{(parameter "{guard}" of action | "0") = "0"}}'
            ), (path.name, module)


# Approved by Duncan 12-29-2026 (HC10 proposal 5.6). The Meaning column names
# each form's own service. Day tasks add DAY_NOTE to the three new rows.
FIRST_CHECK = {
    "110": "The service may still stop. Check ServiceTransitions.log for the service "
    "name and last recorded state. If a cluster manages the service or ownership is "
    "unclear, contact the cluster administrator. Do not start or stop the service "
    "directly. For a confirmed standalone service, ask the server administrator to "
    "resolve any pending operation and verify the expected state before retrying.",
    "111": "Check ServiceTransitions.log and the Windows event log for the service "
    "name and last recorded state. If a cluster manages the service or ownership is "
    "unclear, contact the cluster administrator. Do not start or stop the service "
    "directly. For a confirmed standalone service, ask the server administrator to "
    "resolve the startup error and verify the expected state before retrying.",
    "115": "Review the error in ServiceTransitions.log and the last recorded state. "
    "If a cluster manages the service or ownership is unclear, contact the cluster "
    "administrator. Do not start or stop the service directly. For a confirmed "
    "standalone service, ask the server administrator to resolve the error and "
    "verify the expected state before retrying.",
    "119": "A failover cluster manages this service. Leave service changes to the "
    "cluster administrator.",
    "120": "Check ServiceTransitions.log for the reason and contact the server "
    "administrator.",
    "121": "Ask the server administrator whether it should be running.",
}
DAY_NOTE = (
    " Check ServiceTransitions.log for the services skipped, changes made and any "
    "work still required."
)
RESET_NOTE = (
    "If the reset cannot finish safely, ask the administrator to check the service "
    "and logging settings. Extended logging may still be enabled."
)
GUARDED = [path for path in TASKS if "$Target='Check'" in path.read_text("utf-8-sig")]


@pytest.mark.parametrize("path", GUARDED, ids=lambda p: p.name[-60:])
def test_forms_explain_the_cluster_safety_codes(path: Path) -> None:
    text = path.read_text(encoding="utf-8-sig")
    rows = dict(
        (code, (meaning, action))
        for code, meaning, action in re.findall(
            r"<tr><td><strong>(\d+)</strong></td><td>(.*?)</td><td>(.*?)</td></tr>",
            text,
        )
    )
    service = re.search(
        r"could not confirm that (.+?) stopped within 60 minutes", rows["110"][0]
    )[1]
    note = DAY_NOTE if " -- Day " in path.name else ""
    for code in ("110", "111", "115"):
        assert rows[code][1] == FIRST_CHECK[code], (path.name, code)
    assert rows["119"] == (
        f"A failover cluster manages {service}. The task skipped it.",
        FIRST_CHECK["119"] + note,
    )
    assert rows["120"] == (
        f"The task could not confirm that it was safe to proceed with {service}.",
        FIRST_CHECK["120"] + note,
    )
    assert rows["121"] == (
        f"{service[0].upper()}{service[1:]} was already stopped. "
        "The task did not start it.",
        FIRST_CHECK["121"] + note,
    )
    if (
        " -- Enable " in path.name
        or " -- Day 2 - " in path.name
        or " -- Day 3 - " in path.name
    ):
        assert text.count(RESET_NOTE) == 1, path.name
