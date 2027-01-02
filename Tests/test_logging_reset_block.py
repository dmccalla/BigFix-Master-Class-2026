# Copyright (c) 2026 Duncan McCalla
# SPDX-License-Identifier: MIT
#
# Master Class Diagnostics Workbench
# See the LICENSE and NOTICE files in the project root for license text and attribution.

"""Scheduled cleanup and Day 4 restore the original logging settings.

Every copy uses the same service checks. The manual POST task supplies the
default values for the fallback when a capture has no saved settings.

- The block clears the capture records only after the reset succeeded.
- A reset that wrote the values but could not confirm its restart is finished by
  the next run (the Reset_Pending setting).
- A generated copy is escaped for its own wrapper. Escaped text inside a CDATA
  wrapper reaches the client as "&amp;" and breaks the relevance. That happened
  in the Day 3 Explorer copy on 12-22-2026 and was fixed.
"""

from __future__ import annotations

import html
import re
from collections import defaultdict
from pathlib import Path

import pytest
from defusedxml import ElementTree as ET

SITE = next(
    parent / "Tasks and Analyses"
    for parent in Path(__file__).resolve().parents
    if (parent / "Tasks and Analyses").is_dir()
)
BLOCK = re.compile(r"// HC-RESET BEGIN (\w+)\n.*?// HC-RESET END \1", re.S)

# The tasks that must carry each copy. A missing copy means a reset path lost the
# shared logic. File names are matched by these fragments.
PLATFORM = {
    "root": [
        "POST HEALTH CHECK ONLY - Root Server",
        "Enable Root Server Debug",
        "Day 3 -",
        "Day 4 -",
    ],
    "filldbdebug": [
        "POST HEALTH CHECK ONLY - FillDB Debug",
        "Enable FillDB Debug",
        "Day 3 -",
        "Day 4 -",
    ],
    "filldbperf": [
        "POST HEALTH CHECK ONLY - FillDB Performance",
        "Enable FillDB Performance",
        "Day 2 -",
        "Day 4 -",
    ],
    "webreports": [
        "POST HEALTH CHECK ONLY - Web Reports",
        "Enable Web Reports Debug",
        "Day 3 -",
        "Day 4 -",
    ],
    "webui": [
        "POST HEALTH CHECK ONLY - WebUI",
        "Enable WebUI Debug",
        "Day 3 -",
        "Day 4 -",
    ],
    "pluginportal": [
        "POST HEALTH CHECK ONLY - Plugin Portal",
        "Enable Plugin Portal Debug",
        "Day 3 -",
        "Day 4 -",
    ],
    "explorer": [
        "POST HEALTH CHECK ONLY - Explorer",
        "Enable Explorer Verbose",
        "Day 3 -",
        "Day 4 -",
    ],
    "mcp": [
        "POST HEALTH CHECK ONLY - MCP Server",
        "Enable MCP Server File",
        "Day 3 -",
        "Day 4 -",
    ],
    "relay": ["POST HEALTH CHECK ONLY - Relay Server", "Enable Relay Server Debug"],
}
# The smaller collection sets carry FillDB performance logging only, with no Day 2 or Day 4.
FILLDB_ONLY = {
    "filldbperf": [
        "POST HEALTH CHECK ONLY - FillDB Performance",
        "Enable FillDB Performance",
    ]
}
EXPECTED = PLATFORM if any(SITE.rglob("* -- Day 4 - *.bes")) else FILLDB_ONLY


def _plain(block: str, generated: bool) -> str:
    """Remove the escaping a generated action adds.

    The Enable tasks, Day 2 and Day 3 hold the block inside the action they generate.
    That action doubles each opening brace so the substitution runs when it executes,
    not when it is created. Outside CDATA it also escapes &, < and >. The POST task
    and Day 4 run the block directly, so their copy is compared as written.
    """
    if generated:
        if "&amp;" in block or "&lt;" in block or "&gt;" in block:
            block = html.unescape(block)
        block = block.replace("{{", "{")
    # A copy nested in an if block is indented. Indentation has no meaning in action script.
    return "\n".join(line.strip() for line in block.split("\n"))


def _copies() -> dict[str, list[tuple[str, str]]]:
    found: dict[str, list[tuple[str, str]]] = defaultdict(list)
    for path in sorted(SITE.rglob("*.bes")):
        text = path.read_text(encoding="utf-8-sig").replace("\r\n", "\n")
        # Day 3 is not CDATA, so its whole action script carries one more layer of
        # escaping. Unescaping a CDATA task changes nothing it holds.
        if "&lt;ActionScript" in text or "&lt;BES&gt;" in text:
            text = html.unescape(text)
        generated = (
            "POST HEALTH CHECK ONLY" not in path.name and " -- Day 4 - " not in path.name
        )
        for match in BLOCK.finditer(text):
            found[match[1]].append((path.name, _plain(match[0], generated)))
    return found


COPIES = _copies()


def test_every_service_has_its_blocks():
    assert sorted(COPIES) == sorted(EXPECTED)
    for key, parts in EXPECTED.items():
        names = [name for name, _ in COPIES[key]]
        for part in parts:
            assert sum(part in name for name in names) == 1, (key, part, names)
        assert len(names) == len(parts), (key, names)


def _restore_branches(body: str) -> tuple[str, str, str]:
    """Separate saved writes, default writes and shared restart commands."""
    lines = body.splitlines(keepends=True)
    depth = 0
    alternate = None
    for i, line in enumerate(lines):
        if line.startswith("if {"):
            depth += 1
        elif line.strip() == "else" and depth == 0:
            alternate = i
        elif line.strip() == "endif":
            if depth == 0:
                assert alternate is not None
                return (
                    "".join(lines[:alternate]).strip(),
                    "".join(lines[alternate + 1 : i]),
                    "".join(lines[i + 1 :]),
                )
            depth -= 1
    raise AssertionError("Missing end of the logging restore decision")


def _commands(body: str) -> list[str]:
    return [line for line in body.splitlines() if line and not line.startswith("//")]


@pytest.mark.parametrize("key", sorted(EXPECTED))
def test_automatic_copies_match_and_keep_the_manual_factory_fallback(key):
    (post,) = (s for name, s in COPIES[key] if "POST HEALTH CHECK ONLY" in name)
    automatic = [s for name, s in COPIES[key] if "POST HEALTH CHECK ONLY" not in name]
    assert automatic and len(set(automatic)) == 1
    block = automatic[0]
    # Verify the real POST writes, including both Web Reports version branches.
    pending = re.search(r'^setting "__\w+_Reset_Pending"=', post, re.M)
    assert pending
    begin = post.index("\n", pending.start())
    end = post.index('setting delete "__', begin)
    saved = f'if {{parameter "hcRestore_{key}" of action = "1"}}'
    start = block.index("\n", block.index(pending[0]))
    finish = block.index('setting delete "__', start)
    before, restore = block[start:finish].split(saved + "\n", 1)
    assert post[begin:end].startswith(before)
    original = post[begin + len(before) : end]
    # Removing only the saved arm must recover the full original POST sequence.
    _, defaults, restart = _restore_branches(restore)
    assert _commands(defaults + restart) == _commands(original)
    assert block.index("WARNING: No saved logging settings") < block.index(pending[0])
    assert block.index('setting delete "__', finish) < block.index(
        "Logging settings for this service are now at their default values."
    )
    assert block.index(
        "Logging settings for this service are now at their default values."
    ) < block.index('_Capture_ID" on ')
    assert "hcRestore_" not in post


@pytest.mark.parametrize("key", sorted(EXPECTED))
def test_block_keeps_the_saved_settings(key):
    block = next(block for name, block in COPIES[key] if "POST HEALTH CHECK ONLY" in name)
    # The saved copy holds the customer's own settings for Restore Custom.
    assert not re.search(r'setting delete "__\w+_Original"', block)
    # Capture_Custom belongs to the capture and is cleared with it. Custom marks the saved copy.
    assert not re.search(r'setting delete "__\w+(?<!_Capture)_Custom"', block)
    # The block may read a saved path to find a notice file. It never writes a saved value back.
    for line in block.split("\n"):
        line = line.strip()
        if "_Original" in line and not line.startswith("//"):
            assert line.startswith(("if {", "waithidden cmd.exe /C if exist")), line


@pytest.mark.parametrize("key", sorted(EXPECTED))
def test_capture_ends_only_after_the_reset(key):
    block = next(block for name, block in COPIES[key] if "POST HEALTH CHECK ONLY" in name)
    lines = [line.strip() for line in block.split("\n")]
    pending_set = next(
        i
        for i, line in enumerate(lines)
        if re.match(r'setting "__\w+_Reset_Pending"=', line)
    )
    pending_clear = next(
        i
        for i, line in enumerate(lines)
        if re.match(r'setting delete "__\w+_Reset_Pending"', line)
    )
    capture_clear = next(
        i
        for i, line in enumerate(lines)
        if re.match(r'setting delete "__\w+_Capture_ID"', line)
    )
    # The pending marker goes on before anything changes and comes off only after
    # the restart is confirmed. The capture ends last.
    assert pending_set < pending_clear < capture_clear
    between = lines[pending_set:pending_clear]
    assert any(
        line.startswith("continue if {exit code of action = 0}") for line in between
    )
    # A rerun must finish a reset whose restart was not confirmed.
    condition = next(
        line for line in lines if line.startswith("if {") and "Reset_Pending" in line
    )
    assert (
        'exists values of settings "__' in condition
        and '_Reset_Pending" of client' in condition
    )


GENERATED_TASKS = [
    path
    for path in sorted(SITE.rglob("*.bes"))
    if "POST HEALTH CHECK ONLY" not in path.name and " -- Day 4 - " not in path.name
]


@pytest.mark.parametrize("task", GENERATED_TASKS, ids=lambda p: p.stem[-50:])
def test_generated_copies_match_their_wrapper(task):
    # Parsing removes the escaping of the task file itself. What remains is the
    # action script, with each generated action written out by createfile.
    script = "\n".join(
        node.text or "" for node in ET.parse(task).getroot().iter("ActionScript")
    )
    for match in BLOCK.finditer(script.replace("\r\n", "\n")):
        opening = script.rfind("<ActionScript", 0, match.start())
        assert opening >= 0, (task.name, match[1])
        cdata = "<![CDATA[" in script[opening : opening + 120]
        block = match[0]
        if cdata:
            assert not re.search(r"&(?:amp|lt|gt);", block), (task.name, match[1])
        else:
            assert "<" not in block, (task.name, match[1])
            assert not re.search(r"&(?!amp;|lt;|gt;|quot;|apos;)", block), (
                task.name,
                match[1],
            )


@pytest.mark.parametrize("key", sorted(EXPECTED))
def test_restore_uses_the_manual_settings_and_only_falls_back_without_a_snapshot(key):
    block = next(b for name, b in COPIES[key] if "POST HEALTH CHECK ONLY" not in name)
    service = EXPECTED[key][0].split(" - ", 1)[1]
    (manual,) = (
        node
        for file in SITE.rglob("*.bes")
        if (node := ET.parse(file))
        .findtext(".//Title", "")
        .find(" -- Restore Custom " + service)
        >= 0
    )
    lines = manual.findtext(".//ActionScript", "").splitlines()
    original = "\n".join(line.strip() for line in lines)
    mode = f'if {{parameter "hcRestore_{key}" of action = "1"}}'
    decide, checks, write, clear = block.split(mode)
    # The saved arm cannot reach the fallback on an invalid type or partial copy.
    warning = (
        "WARNING: No saved logging settings were found for this capture. "
        "Attempting to apply the default logging settings for this service."
    )
    count = 2 if key == "relay" else 1
    assert block.count(warning) == count
    assert (
        block.count("Logging settings for this service are now at their default values.")
        == count
    )
    assert "\nelse\n" in checks and warning in checks.split("\nelse\n", 1)[1]
    assert checks.index(warning) < checks.index(f'parameter "hcGuard_{key}_reset"')
    assert "Logging settings for this service are now at their default values." in write
    assert (
        "Logging settings for this service are now at their default values." not in checks
    )
    restore, _, _ = _restore_branches(write)
    if key == "mcp":
        assert "exists file " in decide and "config.yaml.healthcheck.bak" in decide
        # The timer supplies the path directly. The embedded restore script stays identical.
        restore = restore[: restore.index("waithidden powershell.exe")].strip()
        assert "Get-LogBounds $backupLines" in restore
        assert "healthcheck.bak" in clear
    else:
        names = set(re.findall(r'of settings "(__\w+_Original)"', original))
        assert names and "exit 117" in checks
        assert " OR " in decide and " AND " in checks.split("exit 117", 1)[0]
        for name in names:
            assert f'exists values of settings "{name}" of client' in decide
            assert name in restore and f'setting delete "{name}"' in clear
        assert "__NOT_SET__" in restore and "__NOT_SET__" not in decide
    assert restore in original
    assert write.index('_Reset_Pending" on ') < write.index('_Capture_ID" on ')
