# Copyright (c) 2026 Duncan McCalla
# SPDX-License-Identifier: MIT
#
# Master Class Diagnostics Workbench
# See the LICENSE and NOTICE files in the project root for license text and attribution.

from pathlib import Path

import pytest
from defusedxml import ElementTree as ET

CONTENT = Path(__file__).resolve().parents[1] / "Tasks and Analyses"
FILES = sorted(CONTENT.rglob("*.bes"))


def test_collection_content_is_present():
    assert FILES


@pytest.mark.parametrize("path", FILES, ids=lambda path: path.stem)
def test_collection_titles_and_filenames_use_version_2_5(path):
    item = ET.parse(path).getroot()[0]
    title = item.findtext("Title")
    assert title and title.endswith(" (2.5)"), title
    # Naming decision of 12-22-2026: the restore fixlet is titled "Restore Custom ... Logging
    # Settings" and the POST fixlet "POST HEALTH CHECK ONLY - Reset ... Logging to
    # Factory Defaults", both without the WARNING prefix. Their file names stay as
    # they were for now.
    renamed = {
        "Restore Custom FillDB Performance Logging Settings": (
            "FillDB Performance Logging is Enabled"
        ),
        "POST HEALTH CHECK ONLY - Reset FillDB Performance Logging to Factory Defaults": (
            "POST HEALTH CHECK ONLY - FillDB Performance Logging Set to Non-Default"
        ),
    }
    for new, old in renamed.items():
        if new in title:
            title = "WARNING: " + title.replace(new, old)
    assert path.stem == title.replace(":", "_"), path.name
