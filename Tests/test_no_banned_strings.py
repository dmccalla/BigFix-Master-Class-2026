# Copyright (c) 2026 Duncan McCalla
# SPDX-License-Identifier: MIT
#
# Master Class Diagnostics Workbench
# See the LICENSE and NOTICE files in the project root for license text and attribution.

"""
Keep this tree free of references to the project it was derived from.

The Workbench is handed to Master Class attendees as a standalone tool. It
must not carry the name, branding, fonts, or hosting details of any other
project. This guard fails on the first occurrence of any banned string in a
text file, with the file and line, so the rule stays enforced rather than
remembered.

Data-contract strings are not banned: MXFillDBPerf.exe writes a column named
"Health Check" and that name is read back as data, so the bare phrase is
allowed. The compound forms below are not.
"""

from __future__ import annotations

import base64
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# Case-sensitive unless noted. Keep this list short and specific.
BANNED = (
    "BigFix Health Check",
    "BigFix Platform Health Check",
    "Health Check Report",
    "Health Check report",
    "health check report",
    "health check template",
    "Health_Check",
    "HealthCheck",
    "Report Builder",
    "report builder",
    "AVP/PS",
    "AVP-PS",
    "Diagnostic Workbench",
    "HCL",
    "github.com",
)
BANNED_CASEFOLD = ("roobert", "hcltech", "hclsoftware")

_EXCL_DIRS = {
    ".git",
    ".venv",
    "__pycache__",
    ".pytest_cache",
    ".ruff_cache",
    ".mypy_cache",
    "SampleData",
    "Fonts",
    "Temp",
    "Dist",
}
_TEXT_EXT = {
    ".py",
    ".md",
    ".json",
    ".html",
    ".css",
    ".js",
    ".txt",
    ".toml",
    ".cfg",
    ".ini",
    ".cmd",
    ".ps1",
    ".bes",
    ".sql",
    ".xml",
}
# This guard names the strings it bans, so it cannot scan itself.
_EXCL_FILES = {Path(__file__).resolve()}

_ALLOWED_PROJECT_REFERENCES = (
    "https://github.com/dmccalla/BigFix-Master-Class-2026/issues",
    "https://github.com/dmccalla/BigFix-Master-Class-2026",
)

# The task forms embed the Workbench icon as base64 text. That text
# contains "HCL" by chance. Only the exact encoding of the shipped icon file
# is allowed, so any other embedded image is still scanned.
_FORM_ICON = base64.b64encode(
    (ROOT / "Assets" / "workbench_icon.png").read_bytes()
).decode("ascii")

# Approved references retained after the Master Class task cleanup.
_ALLOWED_BES_REFERENCES = (
    "<Source>HCL BigFix AVP and Professional Services</Source>",
    "https://help.hcltechsw.com/bigfix/11.0/platform/Platform/Installation/c_logfiles.html",
    _FORM_ICON,
)


def _iter_text_files():
    for path in ROOT.rglob("*"):
        if path.suffix.lower() not in _TEXT_EXT:
            continue
        if any(part in _EXCL_DIRS for part in path.relative_to(ROOT).parts):
            continue
        if path.resolve() in _EXCL_FILES:
            continue
        yield path


def _hits(path: Path) -> list[str]:
    hits: list[str] = []
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return hits
    for number, line in enumerate(lines, 1):
        for reference in _ALLOWED_PROJECT_REFERENCES:
            line = line.replace(reference, "")
        if path.suffix.lower() == ".bes":
            for reference in _ALLOWED_BES_REFERENCES:
                line = line.replace(reference, "")
        folded = line.casefold()
        for needle in BANNED:
            if needle in line:
                hits.append(f"{path.relative_to(ROOT)}:{number}: {needle!r}")
        for needle in BANNED_CASEFOLD:
            if needle in folded:
                hits.append(f"{path.relative_to(ROOT)}:{number}: {needle!r}")
    return hits


def test_tree_has_no_banned_names() -> None:
    """File and folder names are pointers too."""
    hits = [
        str(path.relative_to(ROOT))
        for path in ROOT.rglob("*")
        if not any(part in _EXCL_DIRS for part in path.relative_to(ROOT).parts)
        and any(needle in path.name for needle in BANNED)
    ]
    assert not hits, "Banned strings in names:\n  " + "\n  ".join(hits)


def test_tree_has_no_banned_strings() -> None:
    hits: list[str] = []
    for path in _iter_text_files():
        hits.extend(_hits(path))
    assert not hits, "Banned strings found:\n  " + "\n  ".join(hits)
