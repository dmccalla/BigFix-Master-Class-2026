# Copyright (c) 2026 Duncan McCalla
# SPDX-License-Identifier: MIT
#
# Master Class Diagnostics Workbench
# See the LICENSE and NOTICE files in the project root for license text and attribution.

"""Exit code 117: an open capture from an earlier release blocks new work.

Earlier releases saved FillDB performance logging under a name the current
tasks do not read. A current Enable task run over such a capture would save
the collection's own logging as the customer's original.

Design decisions of 12-22-2026:

- The Enable and POST HEALTH CHECK ONLY tasks check for the earlier release's
  saved record before any change. If they find an open capture, they stop
  with exit code 117 and direct the operator to the task versions that
  started it. They do not convert, restore or delete the earlier records.
- Option B. The check blocks only while the earlier release's saved records
  remain and that release's WARNING task would still treat the logging as on.
  It does not detect every unfinished capture. Logging that is off does not
  prove the original settings were restored.
- The check cannot see an earlier Disable action that is still open. The
  upgrade procedure applies whether or not 117 appears.

The "logging on" test below is copied from the earlier WARNING task. It is the
same in every affected release. The release table records which records each
earlier ending deletes. Both are checked against the release tags when the
tags are present. The lab covers live evaluation.
"""

from __future__ import annotations

import html
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path

import pytest

SITE = next(
    parent / "Tasks and Analyses"
    for parent in Path(__file__).resolve().parents
    if (parent / "Tasks and Analyses").is_dir()
)
REPO = SITE.parent
TASKS = sorted(SITE.rglob("*.bes"))

FILLDB_KEY = r"HKEY_LOCAL_MACHINE\SOFTWARE\BigFix\Enterprise Server\FillDB"
ROOT_GATE = "(windows of operating system) AND (exists main gather service) AND (not exists relay service)"
LOGDIR = "MasterClassWorkbench"
# Approved wording of 12-22-2026.
SENTENCE = "Settings saved by an earlier version of the collection tasks are still on this computer: "
CHECK_END = ". No logging settings were changed for this service by this attempt.'"


@dataclass(frozen=True)
class Earlier:
    """One service's records and "logging on" test in the earlier releases."""

    label: str  # The service name in the log line.
    record: str  # The saved record. For Explorer, the capture marker.
    expiration: str | None  # Explorer is identified by its marker alone.
    capture: str  # This release's capture ID. Present means a current capture.
    on: str  # The earlier WARNING's "logging on" test, verbatim.
    names: tuple[str, ...]  # The earlier records the log line lists.
    gate: str  # The Day 2 or Day 3 selection for this service.
    enable: str  # File name fragment of this release's Enable task.
    post: str  # File name fragment of this release's POST task.


def _backup(label, prefix, on, gate, enable, post):
    return Earlier(
        label=label,
        record=f"{prefix}_Backup_Value",
        expiration=f"{prefix}_Expiration",
        capture=f"{prefix}_Capture_ID",
        on=on,
        names=(f"{prefix}_Backup_Value", f"{prefix}_Expiration"),
        gate=gate,
        enable=enable,
        post=post,
    )


EARLIER = {
    "filldbperf": _backup(
        "FillDB performance logging",
        "__FillDB_Perf_Logs",
        f'exists value "EnablePerformanceLogging" whose (it as string = "1") of key "{FILLDB_KEY}" of x32 registry',
        f'(parameter "collectFillDBPerformance" of action as lowercase = "true") AND {ROOT_GATE}',
        "Enable FillDB Performance Logging",
        "POST HEALTH CHECK ONLY - FillDB Performance Logging",
    ),
}
# This repository has no Day tasks.
DAY_TASKS: dict[str, tuple[str, ...]] = {}

# The earlier releases and what each of their endings deletes. R is the saved
# record and E the expiration. Read from the task files at each tag on
# 12-22-2026, and rechecked by test_release_tables_match_the_tags when the
# tags are present.
ALL = "RE"
RELEASES = {
    "v2.0": {"filldbperf": {"Enable": ALL, "WARNING": ALL, "POST": ALL}},
    "v2.1": {"filldbperf": {"Enable": ALL, "WARNING": ALL, "POST": ALL}},
    "v2.2": {"filldbperf": {"Enable": ALL, "WARNING": ALL, "POST": ALL}},
}

# What the earlier Enable task leaves turned on, and the same logging turned
# off by hand. Client settings start with "_", registry values with "reg:".
ON_STATE = {"filldbperf": {"reg:EnablePerformanceLogging": "1"}}
OFF_STATE = {"filldbperf": {"reg:EnablePerformanceLogging": "0"}}


def _logging_on(key: str, state: dict[str, str]) -> bool:
    """Python reading of each earlier WARNING's "logging on" test (EARLIER.on).

    test_every_check_uses_the_reviewed_condition pins the task text to
    EARLIER.on. The lab confirms the relevance gives the same answers.
    """
    if key == "filldbperf":
        return state.get("reg:EnablePerformanceLogging") == "1"
    raise KeyError(key)


def _blocked(key: str, state: dict[str, str]) -> bool:
    """Python reading of the 117 condition (see _condition)."""
    e = EARLIER[key]
    present = state.get(e.record) == "1" if key == "explorer" else e.record in state
    if e.expiration is not None:
        present = present and e.expiration in state
    return present and e.capture not in state and _logging_on(key, state)


def _condition(key: str) -> str:
    """The exact 117 condition every task must carry for this service."""
    e = EARLIER[key]
    if e.expiration is None:
        found = f'(exists values whose (it = "1") of settings "{e.record}" of client)'
    else:
        found = (
            f'(exists values of settings "{e.record}" of client)'
            f' AND (exists values of settings "{e.expiration}" of client)'
        )
    return f'{found} AND (not exists values of settings "{e.capture}" of client) AND ({e.on})'


def _names(key: str) -> str:
    parts = "; ".join(
        f'(if exists values of settings "{n}" of client then "{n}" else "")'
        for n in EARLIER[key].names
    )
    return f'(concatenation " " of (({parts}) whose (it != "")))'


def _lines(path: Path) -> list[str]:
    """Stripped action lines with XML escaping undone."""
    text = path.read_text(encoding="utf-8-sig")
    return [html.unescape(line).strip() for line in text.splitlines()]


CHECK = re.compile(r"\[([^\]]+) saved settings check\] FAILED with exit code 117\. ")


def _checks(lines: list[str]) -> list[tuple[int, str, str]]:
    """Each 117 check as (line index of its log line, label, condition)."""
    found = []
    for i, line in enumerate(lines):
        m = CHECK.search(line)
        if m:
            head = re.fullmatch(r"if \{(.*)\}", lines[i - 1])
            assert head, (i, lines[i - 1][:80])
            found.append((i, m[1], head[1]))
    return found


def _task(fragment: str) -> Path | None:
    hits = [p for p in TASKS if f" -- {fragment}" in p.name]
    assert len(hits) <= 1, hits
    return hits[0] if hits else None


def _in_scope() -> list[tuple[Path, tuple[str, ...], bool]]:
    """Every task that must check, the services it checks, and whether gated."""
    scope = []
    for key, e in EARLIER.items():
        for fragment in (e.enable, e.post):
            path = _task(fragment)
            if path is not None:
                scope.append((path, (key,), False))
    for fragment, keys in DAY_TASKS.items():
        path = _task(fragment)
        if path is not None:
            scope.append((path, keys, True))
    return scope


SCOPE = _in_scope()


def test_the_scope_is_complete():
    """Each affected service has its Enable and POST task in this repository."""
    names = {p.name for p, _, _ in SCOPE}
    for key, e in EARLIER.items():
        assert any(f" -- {e.enable}" in n for n in names), key
        assert any(f" -- {e.post}" in n for n in names), key


@pytest.mark.parametrize("path,keys,gated", SCOPE, ids=[p.name[:70] for p, _, _ in SCOPE])
def test_every_check_uses_the_reviewed_condition(path, keys, gated):
    """One check per service, with the approved log line and the exact
    condition. Day 2 and Day 3 gate each check by that service's selection."""
    checks = _checks(_lines(path))
    assert [label for _, label, _ in checks] == [EARLIER[k].label for k in keys]
    lines = _lines(path)
    for (i, _label, condition), key in zip(checks, keys):
        if gated:
            assert condition == f"({EARLIER[key].gate}) AND ({_condition(key)})"
        else:
            assert condition == _condition(key)
        line = lines[i]
        assert f"'{LOGDIR}\\ServiceTransitions.log'" in line
        assert SENTENCE + "{" + _names(key) + "}" + CHECK_END in line
        assert line.endswith('exit 117"')
        assert lines[i + 1] == "continue if {exit code of action = 0}"
        assert lines[i + 2] == "endif"


STOP = "$Target='Stopped'"
# A stop, a client setting write or a registry write. File and folder work is
# not a logging setting, so it may come first.
CHANGE = re.compile(r'^(reg(set|delete) |setting (delete )?")')


@pytest.mark.parametrize("path,keys,gated", SCOPE, ids=[p.name[:70] for p, _, _ in SCOPE])
def test_the_check_runs_before_any_change(path, keys, gated):
    """Design decision of 12-22-2026: an unfinished capture blocks the new task before
    that service is stopped or its settings are changed."""
    lines = _lines(path)
    start = next(i for i, line in enumerate(lines) if "<ActionScript" in line)
    first = next(
        i for i in range(start, len(lines)) if STOP in lines[i] or CHANGE.match(lines[i])
    )
    for i, _label, _condition in _checks(lines):
        assert start < i < first, (path.name, i + 1, first + 1)


def test_no_other_task_runs_the_check():
    """Cleanups, Day 4, Relay Server and MCP Server tasks do not check."""
    in_scope = {p for p, _, _ in SCOPE}
    for path in TASKS:
        if path in in_scope:
            continue
        assert "saved settings check] FAILED with exit code 117" not in path.read_text(
            encoding="utf-8-sig"
        ), path.name


def test_relay_and_mcp_are_not_checked():
    """No release of this repository has a Relay Server or MCP Server capture
    task, so neither needs a compatibility check. This keeps the check off
    any such task added later until its earlier formats are reviewed."""
    for path in TASKS:
        for i, label, condition in _checks(_lines(path)):
            assert "Relay" not in label and "MCP" not in label, path.name
            assert (
                "MCPFileLogging" not in condition and "Relay_Debug_Logs" not in condition
            )


EARLIER_NAME = re.compile(r"__(\w+_Backup_Value|HC_Explorer_\w+)")


def test_the_check_leaves_earlier_records_intact():
    """No task writes or deletes an earlier release's saved record. The check
    only reads them. They must not be deleted to clear 117."""
    for path in TASKS:
        for line in _lines(path):
            m = re.match(r'^setting (delete )?"(__\w+)"', line)
            if m:
                assert not EARLIER_NAME.fullmatch(m[2]), (path.name, line[:100])


# Scenarios. Each state is what the client holds when the new task runs.

CASES = [(tag, key) for tag, services in RELEASES.items() for key in services]


def _earlier_capture(key: str) -> dict[str, str]:
    """Client state right after the earlier release's Enable task."""
    e = EARLIER[key]
    state = dict(ON_STATE[key])
    if key == "explorer":
        state.update({n: "saved" for n in e.names})
        state[e.record] = "1"
    else:
        state.update({e.record: "saved", e.expiration: "time"})
    return state


@pytest.mark.parametrize("tag,key", CASES)
def test_an_active_earlier_capture_blocks(tag, key):
    assert _blocked(key, _earlier_capture(key))


ENDINGS = [
    (tag, key, ending, deletes)
    for tag, services in RELEASES.items()
    for key, endings in services.items()
    for ending, deletes in endings.items()
]


@pytest.mark.parametrize("tag,key,ending,deletes", ENDINGS)
def test_normal_endings_do_not_block(tag, key, ending, deletes):
    """Every normal ending of each release, with the logging left on or off.

    An ending that restores the original may leave logging on, because the
    customer had it on. Each normal ending deletes the record and the
    expiration, so neither state blocks."""
    e = EARLIER[key]
    for logging in (ON_STATE[key], OFF_STATE[key]):
        state = _earlier_capture(key)
        state.update(logging)
        if "R" in deletes:
            state.pop(e.record)
        if "E" in deletes:
            state.pop(e.expiration or "__HC_Explorer_Verbose_Expiration")
        assert not _blocked(key, state), (tag, key, ending, logging)


@pytest.mark.parametrize("tag,key", CASES)
def test_day_4_with_the_logging_already_off_leaves_records_but_does_not_block(tag, key):
    """Day 4 ends a capture only while its logging is on. When the logging was
    already off, Day 4 leaves the records. The earlier WARNING would not act
    on them either, so the check lets new work start."""
    state = _earlier_capture(key)
    state.update(OFF_STATE[key])
    assert not _blocked(key, state)


@pytest.mark.parametrize("tag,key", CASES)
def test_logging_turned_off_by_hand(tag, key):
    """Someone turned the logging off during an earlier capture. The records
    remain. The check does not block. This is the stated limit of the check:
    logging that is off does not prove the settings were restored."""
    state = _earlier_capture(key)
    state.update(OFF_STATE[key])
    assert not _blocked(key, state)


@pytest.mark.parametrize("tag,key", CASES)
def test_a_current_capture_is_not_blocked_by_leftovers(tag, key):
    """Earlier records left behind while a capture of this release runs do
    not block a rerun of it."""
    state = _earlier_capture(key)
    state[EARLIER[key].capture] = "12345"
    assert not _blocked(key, state)


# The tables above against the release tags. Skipped where the tags are absent.


def _git(*args: str) -> bytes | None:
    try:
        done = subprocess.run(
            ["git", "-C", str(REPO), *args], capture_output=True, timeout=60
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    return done.stdout if done.returncode == 0 else None


def _release_files(tag: str) -> dict[str, str] | None:
    listing = _git("ls-tree", "-r", "-z", tag, "--", "Tasks and Analyses")
    if listing is None:
        return None
    files = {}
    for entry in listing.split(b"\0"):
        if entry.endswith(b".bes"):
            meta, path = entry.split(b"\t", 1)
            blob = _git("cat-file", "blob", meta.split()[2].decode())
            text = blob.decode("utf-8", "replace") if blob else ""
            for _ in range(3):
                text = html.unescape(text)
            files[path.decode().rsplit("/", 1)[-1]] = text
    return files


# The service's words in the earlier task file names. Earlier Enable names
# differ in their last word ("Logging", "Debug Logging", "Verbose Logging").
WORDS = {"filldbperf": "FillDB Performance"}


def _ending_file(files: dict[str, str], key: str, ending: str) -> str:
    word = WORDS[key]
    if ending in ("Day 2", "Day 3", "Day 4"):
        hits = [n for n in files if f" -- {ending} - " in n]
    elif ending == "WARNING":
        hits = [
            n
            for n in files
            if n.startswith("WARNING_") and "POST HEALTH" not in n and word in n
        ]
    elif ending == "Enable":
        hits = [n for n in files if f" -- Enable {word} " in n]
    else:
        hits = [n for n in files if EARLIER[key].post in n]
    assert len(hits) == 1, (ending, key, hits)
    return files[hits[0]]


@pytest.mark.parametrize("tag", sorted(RELEASES))
def test_release_tables_match_the_tags(tag):
    """Each earlier WARNING carries the "logging on" test copied above, and
    each ending deletes what RELEASES says."""
    files = _release_files(tag)
    if not files:
        pytest.skip(f"release tag {tag} is not available")
    for key, endings in RELEASES[tag].items():
        e = EARLIER[key]
        warning = _ending_file(files, key, "WARNING")
        on = e.on
        assert on in " ".join(warning.split()), (tag, key)
        expiration = e.expiration or "__HC_Explorer_Verbose_Expiration"
        for ending, deletes in endings.items():
            text = _ending_file(files, key, ending)
            assert (f'setting delete "{e.record}"' in text) == ("R" in deletes), (
                tag,
                key,
                ending,
            )
            assert (f'setting delete "{expiration}"' in text) == ("E" in deletes), (
                tag,
                key,
                ending,
            )
