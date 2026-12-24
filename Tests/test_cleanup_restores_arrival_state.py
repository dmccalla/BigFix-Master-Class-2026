# Copyright (c) 2026 Duncan McCalla
# SPDX-License-Identifier: MIT
#
# Master Class Diagnostics Workbench
# See the LICENSE and NOTICE files in the project root for license text and attribution.

"""Restore Custom puts back the logging found on arrival. Resets use factory defaults.

The lab run of 12-21-2026 took the Web Reports WARNING a second time on a Root
Server whose own Web Reports logging was on before the Health Check. No saved
copy was left, so the WARNING wrote defaults and turned that logging off. The
restart actions all exited 0. The cleanup was still wrong.

The design decision of 12-22-2026 replaced option one:

- The enable saves the settings found on arrival.
- The scheduled reset, Day 4 and the POST HEALTH CHECK ONLY task reset logging
  to factory defaults. They keep the saved copy.
- Restore Custom is the only task that writes the saved copy back. It is
  relevant when custom settings were saved, the capture has ended and a
  restore would change the current settings.
- Restore Custom treats each value the same way. A saved value is written back.
  A value saved as originally absent (__NOT_SET__) is removed. A value with no
  saved copy is left as it is.
- Normal FillDB logging stays on (design decision of 12-21-2026).

The design decision of 12-22-2026 on registry types:

- The enable saves each registry value's type with its value, once. A repeated
  enable keeps the first value and type.
- Restore Custom writes the value back with its saved type, REG_SZ or
  REG_DWORD. It never guesses a type.
- A saved value with no saved type stops Restore Custom before any change, with
  exit code 24016. Captures saved by the builds of 12-21 and 12-22-2026 have
  no type.
- A managed value of any other type stops the enable before any change, with
  exit code 24015.

The tests read the task files only. The lab runs cover the same cases on live
servers.
"""

from __future__ import annotations

import html
import re
from pathlib import Path

import pytest

SITE = next(
    parent / "Tasks and Analyses"
    for parent in Path(__file__).resolve().parents
    if (parent / "Tasks and Analyses").is_dir()
)
TASKS = sorted(SITE.rglob("*.bes"))
WARNINGS = sorted(
    p
    for p in TASKS
    if p.name.startswith("WARNING_")
    and "is Enabled" in p.name
    and "POST HEALTH CHECK ONLY" not in p.name
)
NOT_SET = "__NOT_SET__"
ABSENT = None

SAVED_IF = re.compile(
    r'^if \{exists values whose \(it != "__NOT_SET__"\) of settings "(__\w+_Original)" of client\}$'
)
ABSENT_ELSEIF = re.compile(
    r'^elseif \{exists values of settings "(__\w+_Original)" of client\}$'
)
OLD_OUTER_IF = re.compile(
    r'^if \{exists values of settings "(__\w+_Original)" of client\}$'
)
SAVE = re.compile(r'^setting "(__\w+_Original)"="\{if exists (.*) then ')
REG_SOURCE = re.compile(r'^value "([^"]+)" of key "([^"]+)" of x32 registry')
SETTING_SOURCE = re.compile(r'^values of settings "([^"]+)" of client')
REG_WRITE = re.compile(r'^reg(?:set|delete) "\[([^\]]+)\]" "([^"]+)"')
SETTING_WRITE = re.compile(r'^setting (?:delete )?"(_[A-Za-z][^"]*)"')
SAVED_VALUE = (
    r'(?:escape of )?concatenation "" of values of settings "(__\w+_Original)" of client'
)
VALUE_FORMS = (
    re.compile(r'="\{' + SAVED_VALUE + r'\}"'),
    re.compile(r"=dword:\{\(" + SAVED_VALUE + r"\) as integer as hexadecimal\}"),
)
# A typed restore picks the write by the saved registry type. There is no else
# branch, so a value with no saved type is never written.
TYPE_BRANCH = re.compile(
    r'^(if|elseif) \{exists values whose \(it = "(REG_DWORD|REG_SZ)"\) of settings "(__\w+_Type)" of client\}$'
)
# The date is {now} or {parameter "action issue date" of action}, or plain text.
SAVE_DATE = re.compile(r' on "(\{[^}]*\}|[^"]*)" for client$')
DELETE = re.compile(r'^setting delete "(__\w+)" on ')
CHECK = re.compile(r"FAILED with exit code (2401[56])\. ")
# Approved wording of 12-22-2026. It names this service and this attempt,
# because in a Day task an earlier step may already have changed another
# service.
CHECK_END = ". No logging settings were changed for this service by this attempt.'"
STOP = "$Target='Stopped'"
# Normal FillDB logging stays on, per the design decision of 12-21-2026. This is the
# only logging value a WARNING may write without a saved copy.
ALWAYS_ON = (
    "regset",
    r"HKEY_LOCAL_MACHINE\SOFTWARE\BigFix\Enterprise Server\FillDB",
    "EnableLogging",
)


def _lines(path: Path) -> list[str]:
    """Stripped action lines with generated-action escaping undone.

    A generated cleanup action is written by its enable task, so its braces
    are doubled and some files escape its quotes. Both are undone here so one
    parser reads the WARNING, the generated action and Day 4 alike.
    """
    text = path.read_text(encoding="utf-8-sig")
    return [html.unescape(line).replace("{{", "{").strip() for line in text.splitlines()]


def _target(command: str) -> tuple[str, ...] | None:
    """The registry value or client setting a command writes, if any."""
    reg = REG_WRITE.match(command)
    if reg:
        return ("regset", reg[1], reg[2])
    setting = SETTING_WRITE.match(command)
    if setting and not setting[1].startswith("__"):
        return ("setting", setting[1])
    return None


def _restore_blocks(lines: list[str]):
    """Each restore block as (first line, last line, saved name, branches).

    A restore block is an if on a saved value whose first command writes a
    logging value, or picks the write by the saved registry type. Branches are
    (header, commands) pairs at the block's depth. A typed restore's inner if,
    elseif and endif lines stay in the first branch's commands.
    """
    for start, line in enumerate(lines):
        saved = SAVED_IF.match(line)
        if not saved or start + 1 >= len(lines):
            continue
        if not (_target(lines[start + 1]) or TYPE_BRANCH.match(lines[start + 1])):
            continue
        branches, depth = [(line, [])], 0
        for end in range(start + 1, len(lines)):
            current = lines[end]
            if current.startswith("if {"):
                depth += 1
            elif current == "endif" and depth == 0:
                break
            elif current == "endif":
                depth -= 1
            elif depth == 0 and (current == "else" or current.startswith("elseif {")):
                branches.append((current, []))
                continue
            if current and not current.startswith("//"):
                branches[-1][1].append(current)
        else:
            raise AssertionError(f"no endif after line {start + 1}")
        yield start, end, saved[1], branches


def _sources() -> dict[str, tuple[str, ...]]:
    """Map each saved value to the registry value or setting it was saved from."""
    found: dict[str, tuple[str, ...]] = {}
    for path in TASKS:
        for line in _lines(path):
            save = SAVE.match(line)
            if not save:
                continue
            reg = REG_SOURCE.match(save[2])
            setting = SETTING_SOURCE.match(save[2])
            source = ("regset", reg[2], reg[1]) if reg else ("setting", setting[1])
            assert found.setdefault(save[1], source) == source, (path.name, save[1])
    return found


SOURCES = _sources()


def _type_name(name: str) -> str:
    """The setting that holds a saved registry value's type."""
    return name.replace("_Original", "_Type")


def _typed_branches(name: str, commands: list[str]) -> dict[str, list[str]] | None:
    """Split a typed restore into {registry type: commands}. None if untyped."""
    if not commands or not TYPE_BRANCH.match(commands[0]):
        return None
    branches: dict[str, list[str]] = {}
    current = None
    for command in commands:
        branch = TYPE_BRANCH.match(command)
        if branch:
            assert branch[3] == _type_name(name), command
            current = branches.setdefault(branch[2], [])
        elif command == "endif":
            current = None
        else:
            # An else here would write a guessed type, so none is allowed.
            assert current is not None and command != "else", (name, command)
            current.append(command)
    return branches


# A model value is (value, registry type). A client setting has no type.
State = dict[tuple[str, ...], tuple[str, str | None] | None]


def _restore(blocks, saved: dict[str, str], state: State) -> None:
    """Run restore blocks the way the BigFix Client would, on a model state."""
    for _start, _end, name, branches in blocks:
        value = saved.get(name, ABSENT)
        if value is ABSENT:
            continue
        if value == NOT_SET:
            commands = branches[1][1]
        else:
            commands = branches[0][1]
            typed = _typed_branches(name, commands)
            if typed is not None:
                # No saved type means no write. The 24016 check stops first.
                commands = typed.get(saved.get(_type_name(name)), [])
        for command in commands:
            target = _target(command)
            if command.startswith(("regdelete ", "setting delete ")):
                state[target] = ABSENT
                continue
            form = next(f.search(command) for f in VALUE_FORMS if f.search(command))
            assert form[1] == name, command
            if "dword:" in command:
                # A dword is written from its integer value.
                state[target] = (str(int(value)), "REG_DWORD")
            elif target[0] == "regset":
                state[target] = (value, "REG_SZ")
            else:
                state[target] = (value, None)


def _save(names: list[str], state: State, saved: dict[str, str]) -> None:
    """The enable's save guard. The first snapshot of a value and its type is kept."""
    for name in names:
        if name in saved:
            continue
        found = state.get(SOURCES[name], ABSENT)
        saved[name] = NOT_SET if found is ABSENT else found[0]
        if SOURCES[name][0] == "regset":
            saved[_type_name(name)] = NOT_SET if found is ABSENT else found[1]


@pytest.mark.parametrize("task", TASKS, ids=lambda p: p.stem[-60:])
def test_every_restore_treats_absent_and_unsaved_values_apart(task):
    """Restore a saved value, remove one saved as absent, else change nothing."""
    lines = _lines(task)
    for start, _end, name, branches in _restore_blocks(lines):
        headers = [header for header, _ in branches]
        assert len(branches) == 2, (task.name, start + 1, headers)
        absent = ABSENT_ELSEIF.match(branches[1][0])
        assert absent and absent[1] == name, (task.name, start + 1, headers)
        assert all(
            c.startswith(("regdelete ", "setting delete ")) for c in branches[1][1]
        )
    for index, line in enumerate(lines[:-1]):
        # The old form wrapped the restore in an outer if whose else wrote a default.
        outer = OLD_OUTER_IF.match(line)
        assert not (outer and SAVED_IF.match(lines[index + 1])), (task.name, index + 1)


@pytest.mark.parametrize("task", TASKS, ids=lambda p: p.stem[-60:])
def test_each_restore_writes_back_to_the_value_it_was_saved_from(task):
    """A saved copy goes back to the same registry value or setting."""
    for start, _end, name, branches in _restore_blocks(_lines(task)):
        assert name in SOURCES, (task.name, start + 1, name)
        for _header, commands in branches:
            for command in commands:
                if TYPE_BRANCH.match(command) or command == "endif":
                    continue
                assert _target(command) == SOURCES[name], (
                    task.name,
                    start + 1,
                    command,
                )


@pytest.mark.parametrize("warning", WARNINGS, ids=lambda p: p.stem[-60:])
def test_restore_custom_is_relevant_only_after_the_capture(warning):
    """The design decision of 12-22-2026: Restore Custom is relevant when
    custom settings were saved, the capture has ended and a restore would change
    the current settings. It removes the custom marker when it is done, so a
    second run is not relevant."""
    text = warning.read_text(encoding="utf-8-sig")
    prefix = re.search(
        r'setting delete "(__\w+?_Logs_)Custom" on "\{now\}" for client', text
    )
    assert prefix, warning.name
    prefix = prefix[1]
    gates = [
        r
        for r in _relevance(text)
        if "CUSTOM SETTINGS WERE SAVED, NO CAPTURE IS OPEN AND A RESTORE WOULD CHANGE THEM"
        in r
    ]
    assert len(gates) == 1, warning.name
    assert (
        f'(exists values of settings "{prefix}Custom" of client) AND '
        f'(not exists values of settings "{prefix}Capture_ID" of client) AND ('
    ) in gates[0], warning.name
    if "MCP Server" in warning.name:
        # MCP saves a config.yaml backup, not saved values.
        assert "config.yaml.healthcheck.bak" in gates[0]
        return
    restored = {name for *_, name, _branches in _restore_blocks(_lines(warning))}
    assert restored, warning.name
    for name in restored:
        assert f'setting delete "{name}" on "{{now}}" for client' in text, name


@pytest.mark.parametrize("warning", WARNINGS, ids=lambda p: p.stem[-60:])
def test_the_warning_writes_no_logging_value_without_a_saved_copy(warning):
    """Even if a second WARNING ran, it could not change a logging value."""
    lines = _lines(warning)
    inside = set()
    for start, end, _name, _branches in _restore_blocks(lines):
        inside.update(range(start, end + 1))
    for index, line in enumerate(lines):
        target = _target(line)
        if target and index not in inside:
            assert target == ALWAYS_ON and line.endswith("=dword:00000001"), (
                warning.name,
                index + 1,
                line,
            )


ARRIVALS = {
    # The Root Server of the 12-21 run: its own Web Reports logging was on.
    "DWORD": ("7", "REG_DWORD"),
    "string": ("custom", "REG_SZ"),
    "originally absent": ABSENT,
}
# Every task with a restore block. Since the design approval of 12-22-2026 that
# is each Restore Custom task.
CLEANUPS = [p for p in TASKS if next(_restore_blocks(_lines(p)), None)]
TYPED = [
    p
    for p in CLEANUPS
    if any(SOURCES[b[2]][0] == "regset" for b in _restore_blocks(_lines(p)))
]


def _arrival(names: list[str], arrival: str) -> State:
    """Each value's state on arrival. "mixed" gives the values different kinds."""
    kinds = list(ARRIVALS.values())
    start: State = {}
    for index, name in enumerate(names):
        found = kinds[index % len(kinds)] if arrival == "mixed" else ARRIVALS[arrival]
        if found is not ABSENT and SOURCES[name][0] == "setting":
            found = (found[0], None)
        start[SOURCES[name]] = found
    return start


def _capture_write(start: State, state: State) -> None:
    """The enable writes its own value. A registry value gets the other type."""
    for target, found in start.items():
        other = (
            "REG_SZ" if found is not ABSENT and found[1] == "REG_DWORD" else "REG_DWORD"
        )
        state[target] = ("1", other if target[0] == "regset" else None)


@pytest.mark.parametrize("arrival", [*ARRIVALS, "mixed"], ids=str)
@pytest.mark.parametrize("task", CLEANUPS, ids=lambda p: p.stem[-60:])
def test_enable_twice_then_cleanup_twice_restores_value_and_type(task, arrival):
    """The second enable keeps the first snapshot. The first cleanup puts back
    each value with its type, or removes it. The second finds nothing saved."""
    lines = _lines(task)
    blocks = list(_restore_blocks(lines))
    names = sorted({name for *_, name, _branches in blocks})
    assert len({SOURCES[name] for name in names}) == len(names), task.name
    start = _arrival(names, arrival)
    state, saved = dict(start), {}
    for _enable in range(2):
        _save(names, state, saved)
        _capture_write(start, state)
    deleted = {m[1] for m in map(DELETE.match, lines) if m}
    for _cleanup in range(2):
        _restore(blocks, saved, state)
        for name in deleted:
            saved.pop(name, None)
        assert state == start, (task.name, arrival)
    left = set(saved) & ({*names} | {_type_name(n) for n in names})
    assert not left, (task.name, left)


@pytest.mark.parametrize("task", TYPED, ids=lambda p: p.stem[-60:])
def test_a_saved_value_with_no_saved_type_is_never_written(task):
    """Builds of 12-21 and 12-22-2026 saved no type records. No type is guessed."""
    blocks = list(_restore_blocks(_lines(task)))
    names = [b[2] for b in blocks if SOURCES[b[2]][0] == "regset"]
    state: State = {SOURCES[name]: ("1", "REG_SZ") for name in names}
    before = dict(state)
    _restore(blocks, {name: "7" for name in names}, state)
    assert state == before, task.name


def test_web_reports_logging_on_before_the_health_check_stays_on():
    """The 12-21 lab case, with BFROOT1's values on arrival. BFROOT1's arrival
    types were never recorded. The documented types stand in for them here."""
    warning = next((w for w in WARNINGS if "Web Reports" in w.name), None)
    if warning is None:
        pytest.skip("Web Reports logging is not part of this repository")
    blocks = list(_restore_blocks(_lines(warning)))
    key = r"HKEY_LOCAL_MACHINE\SOFTWARE\BigFix\Enterprise Server\BESReports"
    log_path = r"E:\Program Files (x86)\BigFix Enterprise\BES Server\BESWebReports.log"
    arrival: State = {
        ("regset", key, "LogOn"): ("1", "REG_DWORD"),
        ("regset", key, "EnabledLogs"): ("critical", "REG_SZ"),
        ("regset", key, "LogPath"): (log_path, "REG_SZ"),
        ("regset", key, "LogFileSizeLimit"): ("10485760", "REG_DWORD"),
    }
    saved = {
        "__Web_Reports_Logs_Enabled_Original": "1",
        "__Web_Reports_Logs_Enabled_Type": "REG_DWORD",
        "__Web_Reports_Logs_Level_Original": "critical",
        "__Web_Reports_Logs_Level_Type": "REG_SZ",
        "__Web_Reports_Logs_Path_Original": log_path,
        "__Web_Reports_Logs_Path_Type": "REG_SZ",
        "__Web_Reports_Logs_Size_Original": "10485760",
        "__Web_Reports_Logs_Size_Type": "REG_DWORD",
    }
    state: State = {
        ("regset", key, "LogOn"): ("1", "REG_DWORD"),
        ("regset", key, "EnabledLogs"): ("all", "REG_SZ"),
        ("regset", key, "LogPath"): (
            r"C:\Capture\Logs\Web_Reports\capture.log",
            "REG_SZ",
        ),
        ("regset", key, "LogFileSizeLimit"): ("10485760", "REG_DWORD"),
    }

    _restore(blocks, saved, state)
    assert state == arrival
    _restore(blocks, {}, state)
    assert state == arrival


# Product logging values. A scheduled reset may test Health Check markers, never
# the logging state itself. Restore Custom tests the logging state on purpose. It
# is relevant only when a restore would change it (design decision of
# 12-22-2026).
LOGGING_STATE = (
    '"LogOn"',
    '"EnabledLogs"',
    '"EnablePerformanceLogging"',
    '"_BESRelay_Log_Verbose"',
    '"_BESPluginPortal_Log_Verbose"',
    '"_BESPluginPortal_Log_EnabledLogs"',
    '"_WebUI_Logging_Filter"',
    '"_BESExplorer_Logging_EnabledLogs"',
)
POSTS = sorted(p for p in TASKS if "POST HEALTH CHECK ONLY - " in p.name)


def _relevance(text: str) -> list[str]:
    """Every Relevance element, including those inside generated action text."""
    return re.findall(r"<Relevance>(.*?)</Relevance>", html.unescape(text), re.S)


@pytest.mark.parametrize("task", TASKS, ids=lambda p: p.stem[-60:])
def test_scheduled_reset_relevance_does_not_depend_on_the_logging_state(task):
    """A scheduled reset is pinned to its enable by Capture_ID. It still closes a
    capture whose settings already match factory defaults (testing
    requirement of 12-22-2026)."""
    text = task.read_text(encoding="utf-8-sig")
    pinned = [
        r for r in _relevance(text) if "_Capture_ID" in r and '"{id of action}"' in r
    ]
    if (
        task.name.startswith("BigFix")
        and " -- Enable " in task.name
        and "Logging" in task.name
    ):
        assert pinned, task.name
    for relevance in pinned:
        for name in LOGGING_STATE:
            assert name not in relevance, (task.name, name)


@pytest.mark.parametrize("post", POSTS, ids=lambda p: p.stem[-60:])
def test_each_post_runs_while_a_capture_is_open(post):
    """The design decision of 12-22-2026: the POST task may run during an
    active capture. It ends the capture and keeps the saved settings."""
    text = post.read_text(encoding="utf-8-sig")
    prefix = re.search(
        r'setting delete "(__\w+?_Logs_)Capture_ID" on "\{now\}" for client', text
    )
    assert prefix, post.name
    prefix = prefix[1]
    gate = (
        "/* A CAPTURE IS OPEN OR A RESET IS PENDING */ "
        f'(exists values of settings "{prefix}Capture_ID" of client) OR '
        f'(exists values of settings "{prefix}Reset_Pending" of client)'
    )
    assert any(gate in r for r in _relevance(text)), post.name
    assert "NO HEALTH CHECK SAVED VALUES REMAIN" not in text
    assert not re.search(rf'setting delete "{prefix}\w*Original"', text), post.name
    assert f'setting delete "{prefix}Custom"' not in text, post.name


@pytest.mark.parametrize("server", ["Relay Server", "Root Server"])
def test_relay_and_root_post_turn_verbose_logging_off(server):
    """Product logging documentation: _BESRelay_Log_Verbose "0 to disable verbose logging, 1 to enable it, defaults to 0"."""
    post = next((p for p in POSTS if f"ONLY - {server} Logging" in p.name), None)
    if post is None:
        pytest.skip(f"{server} logging is not part of this repository")
    text = post.read_text(encoding="utf-8-sig")
    assert 'setting "_BESRelay_Log_Verbose"="0" on "{now}" for client' in text
    drift = '(exists values whose (it != "" and it != "0") of settings "_BESRelay_Log_Verbose" of client)'
    assert any(drift in r and "DRIFTED" in r for r in _relevance(text)), post.name


# The design decision of 12-22-2026: POST applies the documented values and
# registry types. Since the design approval of 12-22-2026 the scheduled reset
# and Day 4 do the same, and only Restore Custom puts back the saved values.
# Product logging documentation, r_logfiles.html (read 12-22-2026).
WEB_REPORTS_KEY = r"HKEY_LOCAL_MACHINE\SOFTWARE\BigFix\Enterprise Server\BESReports"
FILLDB_KEY = r"HKEY_LOCAL_MACHINE\SOFTWARE\BigFix\Enterprise Server\FillDB"


def _post(name: str) -> Path:
    post = next(
        (p for p in TASKS if f"POST HEALTH CHECK ONLY - {name} Logging" in p.name), None
    )
    if post is None:
        pytest.skip(f"{name} logging is not part of this repository")
    return post


def _action_lines(text: str) -> list[str]:
    return [line.strip() for line in text.split("<ActionScript", 1)[1].splitlines()]


def test_web_reports_post_writes_the_hcl_values_and_types():
    """Product logging documentation: LogOn (DWORD) defaults to 1. EnabledLogs (REG_SZ) defaults to
    "critical;debug;memory;store_usage". LogPath (REG_SZ) defaults to empty.
    LogFileSizeLimit (DWORD) defaults to nothing (unlimited). Debug (REG_SZ)
    defaults to 0."""
    text = _post("Web Reports").read_text(encoding="utf-8-sig")
    lines = _action_lines(text)
    for line in (
        f'regset "[{WEB_REPORTS_KEY}]" "LogOn"=dword:00000001',
        f'regset "[{WEB_REPORTS_KEY}]" "EnabledLogs"="critical;debug;memory;store_usage"',
        f'regset "[{WEB_REPORTS_KEY}]" "LogPath"=""',
        f'regset "[{WEB_REPORTS_KEY}]" "Debug"="0"',
        f'regdelete "[{WEB_REPORTS_KEY}]" "LogFileSizeLimit"',
    ):
        assert line in lines, line
    # A value of the wrong type is a difference too, so the POST can correct it.
    drift = next(
        r for r in _relevance(text) if "FACTORY DEFAULT VALUES OR REGISTRY TYPES" in r
    )
    assert (
        '"LogOn" whose (type of it as string != "REG_DWORD" OR it as string != "1")'
        in drift
    )
    assert (
        '"Debug" whose (type of it as string != "REG_SZ" OR it as string != "0")' in drift
    )
    assert '(exists value "LogFileSizeLimit" of key' in drift


def test_filldb_performance_post_writes_the_hcl_values_and_types():
    """Product logging documentation: EnablePerformanceLogging (DWORD) defaults to 1. PerformanceDataPath
    (REG_SZ) defaults to empty, so no performance log is written.
    PerfLogFileSizeLimit (DWORD) defaults to 104857600 (100 MB)."""
    text = _post("FillDB Performance").read_text(encoding="utf-8-sig")
    lines = _action_lines(text)
    for line in (
        f'regset "[{FILLDB_KEY}]" "EnablePerformanceLogging"=dword:00000001',
        f'regset "[{FILLDB_KEY}]" "PerformanceDataPath"=""',
        f'regset "[{FILLDB_KEY}]" "PerfLogFileSizeLimit"=dword:06400000',
    ):
        assert line in lines, line
    assert not any('"EnablePerformanceLogging"="' in line for line in lines)
    drift = next(
        r for r in _relevance(text) if "FACTORY DEFAULT VALUES OR REGISTRY TYPES" in r
    )
    assert (
        '"EnablePerformanceLogging" whose (type of it as string != "REG_DWORD" OR it as string != "1")'
        in drift
    )
    assert (
        '"PerfLogFileSizeLimit" whose (type of it as string != "REG_DWORD" OR it as string != "104857600")'
        in drift
    )


def test_filldb_debug_post_turns_debug_off_and_keeps_normal_logging_on():
    """The POST covers debug logging left on with no saved values. The product documentation
    lists DebugOut as empty, which stops all FillDB logging, so DebugOut points at
    FillDB.log in the data folder (design decision of 12-21-2026)."""
    text = _post("FillDB Debug").read_text(encoding="utf-8-sig")
    relevance = " ".join(_relevance(text))
    assert "DEBUG LOGGING IS OFF" not in relevance
    debug_on = '(exists value "EnabledLogs" whose ((it as string as lowercase = "all") OR (it as string as lowercase contains "debug"))'
    assert "FILLDB DEBUG LOGGING IS ON" in relevance and debug_on in relevance
    assert not re.search(r"not \(exists value \"EnabledLogs\"", relevance)
    lines = _action_lines(text)
    for line in (
        f'regset "[{FILLDB_KEY}]" "EnableLogging"=dword:00000001',
        f'regset "[{FILLDB_KEY}]" "EnabledLogs"="critical"',
        f'regset "[{FILLDB_KEY}]" "DebugOut"="{{escape of (value "DataDirectoryPath" of key '
        f'"{FILLDB_KEY}" of x32 registry as string & "\\FillDB.log")}}"',
        f'regset "[{FILLDB_KEY}]" "LogFileSizeLimit"=dword:06400000',
    ):
        assert line in lines, line


@pytest.mark.parametrize(
    "post",
    [p for p in TASKS if "POST HEALTH CHECK ONLY - " in p.name],
    ids=lambda p: p.stem[-60:],
)
def test_each_post_explains_reset_and_manual_restore(post):
    """Check the operator instructions independently of embedded action code."""
    description = post.read_text(encoding="utf-8-sig").split("<Description>", 1)[1]
    description = description.split("</Description>", 1)[0]
    text = re.sub(r"<[^>]+>", " ", html.unescape(description))
    text = re.sub(r"\s+", " ", text)
    for sentence in (
        "logging to factory defaults, even when no capture is open.",
        "This ends any active capture.",
        "This task does not save the current logging settings.",
        "If the customer wants to reapply custom settings saved when logging was enabled, run",
        "after the reset.",
    ):
        assert sentence in text, (post.name, sentence)
    restore = r"run [^.]+ -- Restore Custom [^.]+ Logging Settings \(\d+\.\d+\) after the reset\."
    assert re.search(restore, text), post.name


def _registry_source(name: str) -> tuple[str, str] | None:
    """(key, value name) for a value saved from the registry, else None."""
    source = SOURCES.get(name)
    return (source[1], source[2]) if source and source[0] == "regset" else None


@pytest.mark.parametrize("task", TASKS, ids=lambda p: p.stem[-60:])
def test_every_registry_save_records_its_type_in_the_same_guard(task):
    """A repeated enable keeps the first value and type together."""
    lines = _lines(task)
    for index, line in enumerate(lines):
        save = SAVE.match(line)
        if not save or not _registry_source(save[1]):
            continue
        name, (key, value) = save[1], _registry_source(save[1])
        date = SAVE_DATE.search(line)[1]
        reg = f'value "{value}" of key "{key}" of x32 registry'
        # The first Enable of a new capture replaces the saved copy only when the
        # current settings differ from factory defaults (design decision of
        # 12-22-2026), so the guard also tests Capture_ID.
        guard = lines[index - 1]
        assert guard.startswith(
            f'if {{(not exists values of settings "{name}" of client) OR '
            "((not exists values of settings "
        ), (task.name, index)
        assert '_Capture_ID" of client) AND (' in guard, (task.name, index)
        assert lines[index + 1] == (
            f'setting "{_type_name(name)}"="{{if exists {reg} then '
            f'(type of {reg} as string) else "{NOT_SET}"}}" on "{date}" for client'
        ), (task.name, index + 2)
        assert lines[index + 2] == "endif", (task.name, index + 3)


@pytest.mark.parametrize("task", TYPED, ids=lambda p: p.stem[-60:])
def test_every_registry_restore_writes_the_saved_type(task):
    """REG_DWORD and REG_SZ only. There is no fallback write."""
    for start, _end, name, branches in _restore_blocks(_lines(task)):
        if not _registry_source(name):
            continue
        key, value = _registry_source(name)
        kind = _type_name(name)
        saved = f'concatenation "" of values of settings "{name}" of client'
        assert branches[0][1] == [
            f'if {{exists values whose (it = "REG_DWORD") of settings "{kind}" of client}}',
            f'regset "[{key}]" "{value}"=dword:{{({saved}) as integer as hexadecimal}}',
            f'elseif {{exists values whose (it = "REG_SZ") of settings "{kind}" of client}}',
            f'regset "[{key}]" "{value}"="{{escape of {saved}}}"',
            "endif",
        ], (task.name, start + 1)


@pytest.mark.parametrize("task", TASKS, ids=lambda p: p.stem[-60:])
def test_a_saved_registry_value_is_deleted_with_its_type(task):
    lines = _lines(task)
    for index, line in enumerate(lines):
        deleted = DELETE.match(line)
        if deleted and _registry_source(deleted[1]):
            date = SAVE_DATE.search(line)[1]
            assert lines[index + 1] == (
                f'setting delete "{_type_name(deleted[1])}" on "{date}" for client'
            ), (task.name, index + 2)


def _scopes(lines: list[str]) -> list[list[int]]:
    """Line numbers of the task's own action, then of each generated action.

    A generated action is a createfile block that holds an ActionScript. It
    runs on its own later, so it needs its own checks.
    """
    own: list[int] = []
    generated: list[list[int]] = []
    chunk, end = None, None
    for index, line in enumerate(lines):
        if chunk is None and line.startswith("createfile until "):
            chunk, end = [], line.split()[-1]
        elif chunk is not None and line == end:
            if any("<ActionScript>" in lines[i] for i in chunk):
                generated.append(chunk)
            else:
                own.extend(chunk)
            chunk = None
        elif chunk is not None:
            chunk.append(index)
        else:
            own.append(index)
    return [own, *generated]


def _untyped(name: str) -> str:
    """The 24016 test for one saved value: saved, but with no usable type."""
    return (
        f'(exists values whose (it != "{NOT_SET}") of settings "{name}" of client) and not '
        f'(exists values whose (it = "REG_SZ" or it = "REG_DWORD") of settings "{_type_name(name)}" of client)'
    )


@pytest.mark.parametrize("task", TYPED, ids=lambda p: p.stem[-60:])
def test_type_checks_run_before_any_stop_or_registry_change(task):
    """Design decision of 12-22-2026: "Unsupported types are detected before changing
    that service's settings or stopping it." Each check logs, exits with its
    code and fails the action."""
    lines = _lines(task)
    blocks = list(_restore_blocks(lines))
    for scope in _scopes(lines):
        inside = set(scope)
        restored = {b[2] for b in blocks if b[0] in inside and _registry_source(b[2])}
        saved = {
            m[1]
            for m in (SAVE.match(lines[i]) for i in scope)
            if m and _registry_source(m[1])
        }
        if not restored | saved:
            continue
        first = next(
            i
            for i in scope
            if STOP in lines[i]
            or REG_WRITE.match(lines[i])
            or (SAVE.match(lines[i]) and _registry_source(SAVE.match(lines[i])[1]))
        )
        checks = []
        for i in scope:
            found = CHECK.search(lines[i])
            if found:
                assert lines[i - 1].startswith("if {"), (task.name, i)
                assert lines[i].endswith(f'exit {found[1]}"'), (task.name, i + 1)
                assert CHECK_END in lines[i], (task.name, i + 1)
                assert lines[i + 1] == "continue if {exit code of action = 0}"
                assert lines[i + 2] == "endif"
                checks.append((i, found[1], lines[i - 1]))
        early = [(code, condition) for i, code, condition in checks if i < first]
        for name in restored | saved:
            assert any(
                code == "24016" and _untyped(name) in condition
                for code, condition in early
            ), (task.name, name, first + 1)
        for name in saved:
            key, value = _registry_source(name)
            assert any(
                code == "24015"
                and f'exists key "{key}" of x32 registry' in condition
                and f'name of it as lowercase = "{value.lower()}"' in condition
                for code, condition in early
            ), (task.name, name, first + 1)


def test_no_task_writes_enable_performance_logging_as_a_string():
    """The product documentation lists EnablePerformanceLogging as a DWORD. Only a typed restore of
    a saved REG_SZ value may write it as a string."""
    for task in TASKS:
        for line in _lines(task):
            assert not re.match(
                r'regset "\[[^\]]+\]" "EnablePerformanceLogging"="[^{]', line
            ), (task.name, line)
