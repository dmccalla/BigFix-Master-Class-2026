# Copyright (c) 2026 Duncan McCalla
# SPDX-License-Identifier: MIT
#
# Master Class Diagnostics Workbench
# See the LICENSE and NOTICE files in the project root for license text and attribution.

"""Exercise product outcomes without treating native results as product codes."""

import subprocess
from pathlib import Path

import pytest

from Lib.Core import exit_codes as codes


def test_shared_outcomes_are_distinct():
    assert set(codes.OUTCOMES) == {
        -1,
        0,
        1,
        2,
        3,
        104,
        105,
        106,
        107,
        108,
        110,
        111,
        113,
        114,
        115,
        116,
        117,
        118,
        119,
        120,
        121,
    }
    assert len({row[0] for row in codes.OUTCOMES.values()}) == 21


@pytest.mark.parametrize("native", [2, 3, 105, 110, 124])
def test_native_child_code_does_not_assign_a_product_diagnosis(tmp_path, native):
    error = codes.ModuleFailure(tmp_path / "other.py", native)
    assert error.native == native
    assert codes.failure_code(error) == 1
    assert f"exited with code {native}" in str(error)


@pytest.mark.parametrize(
    "exc, expected",
    [
        (PermissionError(), 105),
        (FileNotFoundError(), 106),
        (TimeoutError(), 107),
        (subprocess.CalledProcessError(110, ["tool", "secret-value"]), 1),
        (RuntimeError(), 1),
    ],
)
def test_standalone_module_faults(exc, expected, capsys):
    def fail():
        raise exc

    assert codes.run_module(fail) == expected
    log = capsys.readouterr().err
    assert "secret-value" not in log
    assert f"exit code {expected}" in log
    script = Path(__file__).resolve().parents[1] / "Get" / "get_loop_health.py"
    assert codes.failure_code(codes.ModuleFailure(script, expected)) == expected


def test_invalid_parameters_and_cancellation_stay_separate():
    def cancel():
        raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        codes.run_module(cancel)
    assert codes.run_module(lambda: 2) == 2
    assert codes.run_module(lambda: 0) == 0


def test_current_task_actions_never_emit_a_retired_code():
    import re

    from defusedxml import ElementTree as ET

    # Read the generated reset bodies as well as the outer action. Earlier
    # comments and release notes may legitimately discuss previous results.
    tasks = next(
        parent / "Tasks and Analyses"
        for parent in Path(__file__).resolve().parents
        if (parent / "Tasks and Analyses").is_dir()
    )
    for path in tasks.rglob("*.bes"):
        for node in ET.fromstring(path.read_bytes()).iter("ActionScript"):
            for index, raw in enumerate((node.text or "").splitlines(), 1):
                if raw.strip().startswith(("#", "//")):
                    continue
                assert not re.search(r"\b240(?:0[1-5]|1[0-8])\b", raw), (path.name, index)
                assert not re.search(r"\bexit 2\b|exit code of action = 2\b", raw), (
                    path.name,
                    index,
                )


def test_partial_results_survive_cleanup():
    from defusedxml import ElementTree as ET

    tasks = next(
        parent / "Tasks and Analyses"
        for parent in Path(__file__).resolve().parents
        if (parent / "Tasks and Analyses").is_dir()
    )
    seen = set()
    fail = "waithidden cmd.exe /D /C exit 108\ncontinue if {exit code of action = 0}"
    for path in tasks.rglob("*.bes"):
        body = ET.fromstring(path.read_bytes()).findtext(".//ActionScript") or ""
        if 'parameter "day4ClientLoopExitCode" =' in body:
            seen.add("Day 4")
            final = body.split("// HC-RESET END mcp", 1)[1]
            assert 'parameter "day4ConversionExitCode" =' in body
            assert 'parameter "day4ConversionExitCode" of action | "0"' in final
            assert 'parameter "day4ClientLoopExitCode" of action | "0"' in final
            assert fail in final
        elif "query_properties_console.log" in body and "exit 108" in body:
            seen.add("Client Loop")
            assert 'parameter "clientLoopResult" = "{exit code of action | 1}"' in body
            assert (
                'if {(parameter "clientLoopResult" of action | "0") = "108"}\n' + fail
                in body
            )
        elif "compressionExitCode" in body and "exit 108" in body:
            seen.add("Uploads")
            assert (
                body.index("archive now")
                < body.rindex("ArchiveManager_MaxArchiveSize")
                < body.rindex('if {parameter "compressionExitCode" = "108"}')
            )
            assert (
                "exit 108\nelse\nwaithidden cmd.exe /D /C exit 1\nendif\ncontinue if {exit code of action = 0}"
                in body
            )
    assert "Client Loop" in seen
    if (tasks / "Combined").is_dir():
        assert seen == {"Day 4", "Client Loop", "Uploads"}


def test_each_exit_panel_matches_its_actions():
    import html
    import json
    import re

    from defusedxml import ElementTree as ET

    tasks = next(
        parent / "Tasks and Analyses"
        for parent in Path(__file__).resolve().parents
        if (parent / "Tasks and Analyses").is_dir()
    )
    # ActionScript determines the codes. The approved recovery text depends on
    # the task, even when two tasks return the same code.
    fixture = Path(__file__).parent / "fixtures" / "task_exit_guidance.json"
    approved = json.loads(fixture.read_text(encoding="utf-8"))
    for path in tasks.rglob("*.bes"):
        root = ET.fromstring(path.read_bytes())
        # Generated resets live in the same body. Ignore old release notes and
        # comments when deciding which codes the actual commands can produce.
        body = "\n".join(
            line
            for action in root.iter("ActionScript")
            for line in (action.text or "").splitlines()
            if not line.lstrip().startswith(("//", "#"))
        )
        expected = set()
        if "exit 255" in body or "exit -1" in body:
            expected.add(-1)
        if "RequestHelper" in body:
            expected.update((1, 104, 105, 106, 108, 113))
        if "$Target='Stopped'" in body:
            expected.update((110, 111, 115))
        # The cluster check before any change (approved 12-29-2026).
        if "$Target='Check'" in body:
            expected.update((119, 120, 121))
        if "$HCStep='login'" in body:
            expected.update((1, 104, 107))
        if "$HCStep='probe'" in body:
            expected.add(113)
        if "$HCStep='post'" in body:
            expected.add(114)
        expected.update(int(n) for n in re.findall(r"\bexit (1|108|116|117)\b", body))
        # A checked copy to Backup. The cmd line itself returns 118.
        if "(exit 118)" in body:
            expected.add(118)
        description = root.findtext(".//Description") or ""
        assert description.count('id="exitHelp"') == int(bool(expected)), path.name
        if not expected:
            continue
        panel = description.split('id="exitHelp"', 1)[1].split("</table>", 1)[0]
        rows = re.findall(
            r"<tr><td><strong>(-?\d+)</strong></td><td>(.*?)</td><td>(.*?)</td></tr>",
            panel,
        )
        assert [int(row[0]) for row in rows] == sorted(expected), path.name
        title = root.findtext(".//Title") or ""
        name = re.sub(r" \(\d+(?:\.\d+)+\)$", "", title)
        guidance = approved.pop(name, {})
        for result, meaning, action in rows:
            assert int(result) in codes.OUTCOMES, path.name
            expected_text = guidance.pop(result, None)
            assert expected_text, (path.name, result)
            assert [html.unescape(meaning), html.unescape(action)] == expected_text, (
                path.name,
                result,
            )
        assert not guidance, (path.name, guidance.keys())
    assert not approved, approved.keys()
