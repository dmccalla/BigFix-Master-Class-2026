# Copyright (c) 2026 Duncan McCalla
# SPDX-License-Identifier: MIT
#
# Master Class Diagnostics Workbench
# See the LICENSE and NOTICE files in the project root for license text and attribution.

"""FillDB performance collection can run again after cleanup applies defaults.

When the snapshot is missing, the default settings are EnablePerformanceLogging 1 and an empty
PerformanceDataPath. FillDB writes no performance log then. A missing path
means the same. The Enable must read either one as "logging not set", so a
second collection can start after a successful reset.
The earlier-release compatibility check is a separate test.

The test walks two collection cycles on the registry values the task writes.
It reads the task file only. The lab run covers the same steps on a live server.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

SITE = next(
    parent / "Tasks and Analyses"
    for parent in Path(__file__).resolve().parents
    if (parent / "Tasks and Analyses").is_dir()
)
ENABLE = next(SITE.rglob("*Enable FillDB Performance Logging (2.5).bes"))
KEY = r"HKEY_LOCAL_MACHINE\SOFTWARE\BigFix\Enterprise Server\FillDB"
# The two values that decide whether a performance log is written.
NAMES = ("EnablePerformanceLogging", "PerformanceDataPath")
ATOM = re.compile(
    r'\(not exists value "(\w+)" whose \(it as string (=|!=) "([^"]*)"\) of key "'
    + re.escape(KEY)
    + r'" of x32 registry\)'
)
WRITE = re.compile(
    r'^\s*reg(set|delete) "\[' + re.escape(KEY) + r'\]" "(\w+)"(?:=(.*))?$'
)
# A value the action fills in from a parameter. Only its being non-empty matters.
PARAMETER = "<parameter>"

State = dict[str, "str | None"]


def _text() -> str:
    return ENABLE.read_text(encoding="utf-8-sig")


def _not_set_atoms(text: str) -> list[tuple[str, str, str]]:
    """Return the tests in the Enable's 'logging not set' clause.

    The clause is the part of the task relevance after the Windows Root Server
    test. Every test in it must be one of the atoms parsed here, joined by OR,
    or the clause has changed shape and this test must be revisited.
    """
    relevance = re.findall(
        r"<Relevance>(.*?)</Relevance>", text.split("<Action", 1)[0], re.S
    )
    clause = next(
        r
        for r in relevance
        if "PerformanceDataPath" in r or "EnablePerformanceLogging" in r
    )
    clause = clause.split("*/", 2)[2].strip()
    atoms = ATOM.findall(clause)
    joined = "(" + " OR ".join(m.group(0) for m in ATOM.finditer(clause)) + ")"
    assert clause == joined, clause
    return atoms


def _logging_not_set(atoms, state: State) -> bool:
    """Evaluate the clause. 'not exists value whose (...)' is true when the value
    is missing or does not pass the comparison."""
    for name, op, literal in atoms:
        value = state.get(name)
        passes = value is not None and (
            (value == literal) if op == "=" else (value != literal)
        )
        if not passes:
            return True
    return False


def _decode(raw: str | None) -> str | None:
    """Turn a regset right-hand side into the string the relevance reads."""
    if raw is None:
        return None
    if raw.startswith("dword:"):
        digits = raw[len("dword:") :]
        return PARAMETER if digits.startswith("{") else str(int(digits, 16))
    assert raw.startswith('"') and raw.endswith('"'), raw
    inner = raw[1:-1]
    return PARAMETER if "{" in inner else inner


def _writes(lines: list[str]) -> dict[str, str | None]:
    """Collect the writes to the two deciding values. Each must be written once."""
    found: dict[str, list[str | None]] = {name: [] for name in NAMES}
    for line in lines:
        match = WRITE.match(line)
        if match and match[2] in found:
            found[match[2]].append(_decode(match[3]) if match[1] == "set" else None)
    for name, values in found.items():
        assert len(values) == 1, (name, values)
    return {name: values[0] for name, values in found.items()}


def _enable_writes(text: str) -> dict[str, str | None]:
    # The task's own action runs up to the createfile that writes the generated reset.
    action = text.split("<ActionScript", 1)[1].split("createfile until _END_", 1)[0]
    return _writes(action.splitlines())


def _reset_writes(text: str) -> dict[str, str | None]:
    block = text.split("// HC-RESET BEGIN filldbperf", 1)[1].split(
        "// HC-RESET END filldbperf", 1
    )[0]
    # Inspect only the factory fallback. The saved branch uses typed values.
    if "hcRestore_filldbperf" in block:
        block = block.split("\nelse\n")[-1]
    return _writes(block.splitlines())


def test_the_reset_writes_factory_values_that_write_no_performance_log():
    reset = _reset_writes(_text())
    assert reset == {"EnablePerformanceLogging": "1", "PerformanceDataPath": ""}


ARRIVALS = {
    "default values": {"EnablePerformanceLogging": "1", "PerformanceDataPath": ""},
    "path missing": {"EnablePerformanceLogging": "1", "PerformanceDataPath": None},
    "both missing": {"EnablePerformanceLogging": None, "PerformanceDataPath": None},
    "logging turned off": {
        "EnablePerformanceLogging": "0",
        "PerformanceDataPath": r"D:\FillDBPerf.log",
    },
}


@pytest.mark.parametrize("arrival", ARRIVALS, ids=list(ARRIVALS))
def test_two_collection_cycles_start_after_a_successful_reset(arrival):
    text = _text()
    atoms = _not_set_atoms(text)
    enable, reset = _enable_writes(text), _reset_writes(text)
    state: State = dict(ARRIVALS[arrival])
    for cycle in (1, 2):
        assert _logging_not_set(atoms, state), (
            f"cycle {cycle}: the Enable is not relevant before it runs"
        )
        state.update(enable)
        assert not _logging_not_set(atoms, state), (
            f"cycle {cycle}: the Enable stays relevant while logging"
        )
        state.update(reset)
    assert state == {"EnablePerformanceLogging": "1", "PerformanceDataPath": ""}


def test_performance_logging_already_on_keeps_the_enable_hidden():
    """Logging that already writes a performance log needs no Enable."""
    atoms = _not_set_atoms(_text())
    state = {"EnablePerformanceLogging": "1", "PerformanceDataPath": r"D:\FillDBPerf.log"}
    assert not _logging_not_set(atoms, state)
