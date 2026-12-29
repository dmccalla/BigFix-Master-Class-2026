# Copyright (c) 2026 Duncan McCalla
# SPDX-License-Identifier: MIT
#
# BigFix Master Class
# See the LICENSE and NOTICE files in the project root for license text and attribution.

"""A task checks its copy to Backup before it removes anything.

The collection tasks copy the results of an earlier run to Backup and then
remove them. The copy was not checked, so a failed copy still led to the
removal. Each copy is now one command that returns 118 when xcopy fails, and
the next line stops the action. Duncan's ruling, 12-28-2026: the action ends
as Failed with exit code 118, removes nothing and collects nothing more.
"""

import re
import shutil
import subprocess
from pathlib import Path

import pytest
from defusedxml import ElementTree as ET

# The first folder above this file that holds the task content.
TASKS = next(
    parent / "Tasks and Analyses"
    for parent in Path(__file__).resolve().parents
    if (parent / "Tasks and Analyses").is_dir()
)
CMD = shutil.which("cmd.exe")
CHECK = "continue if {exit code of action = 0}"
# The checked form: copy only when the source is there, and turn any xcopy
# result of 2 or more into 118. xcopy returns 0 for a copy and 1 for nothing
# to copy. /I makes xcopy treat the target as a folder. Without it xcopy asks
# "file or directory" when the Backup folder could not be created, and a
# hidden action waits for an answer that never comes (lab run, 12-28-2026).
CHECKED = re.compile(
    r"waithidden cmd\.exe /C if exist (\".+?\") \(xcopy (\".+?\") (\".+?\") /E /Y /I "
    r"& if errorlevel 2 \(exit 118\) else \(exit 0\)\)$"
)


def _scripts():
    for path in sorted(TASKS.rglob("*.bes")):
        for node in ET.fromstring(path.read_bytes()).iter("ActionScript"):
            yield path, (node.text or "").replace("\r\n", "\n").split("\n")


def _backup_copies():
    """Every live xcopy line whose destination is a Backup folder."""
    for path, lines in _scripts():
        for index, raw in enumerate(lines):
            line = raw.strip()
            if line.startswith("//") or "xcopy " not in line:
                continue
            destination = line.split("xcopy ", 1)[1]
            if "Backup" in destination:
                yield path, lines, index, line


def test_the_tasks_still_have_backup_copies():
    # An empty list would make every other test here pass without checking.
    # 4 since the older Client Performance collection task was removed.
    assert len({path for path, *_ in _backup_copies()}) >= 4


def test_every_backup_copy_is_checked_before_the_next_command():
    for path, lines, index, line in _backup_copies():
        assert CHECKED.match(line), (path.name, index + 1, line[:120])
        assert lines[index + 1].strip() == CHECK, (path.name, index + 2)


def test_a_checked_copy_tests_for_the_source_it_copies():
    # A source that is not there is not a failed copy. The test has to name
    # the same folder or file pattern that xcopy reads.
    for path, _lines, index, line in _backup_copies():
        exist, source, _destination = CHECKED.match(line).groups()
        expected = source if "*" in source else source[:-1] + '\\"'
        assert exist == expected, (path.name, index + 1)


def test_nothing_is_removed_between_a_backup_copy_and_its_check():
    # The removal belongs after the check. A removal on the line between
    # would run before the action could stop.
    for path, lines, index, _line in _backup_copies():
        between = lines[index + 1].strip()
        assert not re.search(r"\b(rd|del|rmdir) /", between), (path.name, index + 2)


def _command(tmp_path: Path, source: Path, destination: Path) -> str:
    """The checked copy line from a real task, with its two folders replaced."""
    path, _lines, _index, line = next(
        item
        for item in _backup_copies()
        if "Collect Data for Client Performance Analysis" in item[0].name
    )
    assert path.name
    line = line.removeprefix("waithidden cmd.exe /C ")
    line = line.replace('{parameter "loopResultsFolder"}', str(source))
    line = line.replace('{parameter "loopResultsBackupFolder"}', str(destination))
    assert "{" not in line, line
    return line


def _run(command: str, cwd: Path) -> int:
    return _run_output(command, cwd)[0]


def _run_output(command: str, cwd: Path) -> tuple[int, str]:
    assert CMD is not None
    batch = cwd / "copy_step.cmd"
    # The Client passes the line to cmd.exe /C. A batch file that runs the same
    # line gives cmd.exe the same text to parse.
    batch.write_text(f"@echo off\r\n{command}\r\n", encoding="utf-8")
    done = subprocess.run(
        [CMD, "/D", "/C", str(batch)],
        cwd=cwd,
        capture_output=True,
        stdin=subprocess.DEVNULL,
        timeout=60,
        check=False,
    )
    return done.returncode, done.stdout.decode("mbcs", "replace")


@pytest.mark.skipif(CMD is None, reason="cmd.exe is unavailable")
def test_a_good_copy_returns_0_and_copies_every_file(tmp_path: Path):
    source = tmp_path / "Results" / "Client_Loop"
    (source / "Deployment_Information").mkdir(parents=True)
    (source / "loop.csv").write_text("a\n", encoding="utf-8")
    (source / "Deployment_Information" / "counts.xml").write_text("b\n", encoding="utf-8")
    destination = tmp_path / "Backup" / "Client_Loop" / "12-28-2026_1400"
    destination.mkdir(parents=True)

    assert _run(_command(tmp_path, source, destination), tmp_path) == 0
    assert (destination / "loop.csv").read_text(encoding="utf-8") == "a\n"
    assert (destination / "Deployment_Information" / "counts.xml").exists()


@pytest.mark.skipif(CMD is None, reason="cmd.exe is unavailable")
def test_an_empty_or_missing_source_is_not_a_failure(tmp_path: Path):
    destination = tmp_path / "Backup"
    destination.mkdir()
    empty = tmp_path / "Empty"
    empty.mkdir()

    assert _run(_command(tmp_path, empty, destination), tmp_path) == 0
    assert _run(_command(tmp_path, tmp_path / "Missing", destination), tmp_path) == 0


@pytest.mark.skipif(CMD is None, reason="cmd.exe is unavailable")
def test_a_failed_copy_returns_118_and_leaves_the_source(tmp_path: Path):
    source = tmp_path / "Results" / "Client_Loop"
    source.mkdir(parents=True)
    (source / "loop.csv").write_text("a\n", encoding="utf-8")
    # A file where the Backup folder should be. xcopy cannot create the folder.
    blocked = tmp_path / "Backup"
    blocked.write_text("not a folder\n", encoding="utf-8")

    code, output = _run_output(
        _command(tmp_path, source, blocked / "Client_Loop"), tmp_path
    )
    assert code == 118
    # No question for an operator who is not there. The test run has no
    # keyboard, so only the text shows that xcopy would have waited.
    assert "(F = file" not in output
    assert (source / "loop.csv").read_text(encoding="utf-8") == "a\n"


@pytest.mark.skipif(CMD is None, reason="cmd.exe is unavailable")
def test_a_missing_backup_folder_is_created_without_a_question(tmp_path: Path):
    # The mkdir before the copy can fail for a reason that does not stop the
    # copy. xcopy then creates the folder itself and must not ask about it.
    source = tmp_path / "Results" / "Client_Loop"
    source.mkdir(parents=True)
    (source / "loop.csv").write_text("a\n", encoding="utf-8")
    destination = tmp_path / "Backup" / "Client_Loop" / "12-28-2026_1400"

    code, output = _run_output(_command(tmp_path, source, destination), tmp_path)
    assert code == 0
    assert "(F = file" not in output
    assert (destination / "loop.csv").read_text(encoding="utf-8") == "a\n"
