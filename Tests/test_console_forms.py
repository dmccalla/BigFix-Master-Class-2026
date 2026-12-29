# Copyright (c) 2026 Duncan McCalla
# SPDX-License-Identifier: MIT
#
# Master Class Diagnostics Workbench
# See the LICENSE and NOTICE files in the project root for license text and attribution.

"""Check every shipped Console description, including analyses and Fixlets."""

import re
from html.parser import HTMLParser
from pathlib import Path

import pytest
from defusedxml import ElementTree as ET

SITE = Path(__file__).resolve().parents[1] / "Tasks and Analyses"


class Form(HTMLParser):
    def __init__(self, text):
        super().__init__()
        self.ids = []
        self.targets = []
        self.headings = []
        self.in_heading = False
        self.feed(text)

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if "id" in attrs:
            self.ids.append(attrs["id"])
        for key in ("for", "aria-controls"):
            if key in attrs:
                self.targets.append(attrs[key])
        if tag == "h2":
            self.in_heading = True

    def handle_endtag(self, tag):
        if tag == "h2":
            self.in_heading = False

    def handle_data(self, data):
        if self.in_heading:
            self.headings.append(data)


@pytest.mark.parametrize("path", sorted(SITE.rglob("*.bes")), ids=lambda p: p.stem)
def test_console_form(path):
    item = ET.parse(path).getroot()[0]
    text = item.findtext("Description") or ""
    form = Form(text)
    assert {"hcViewport", "hcForm", "resHelp"} <= set(form.ids)
    assert len(form.ids) == len(set(form.ids))
    assert set(form.targets) <= set(form.ids)
    if item.tag == "Analysis":
        assert not {"exitHelp", "statusHelp"}.intersection(form.ids)
    elif "exitHelp" not in form.ids:
        assert "statusHelp" in form.ids
        assert "Exit codes and action status" in text
        if "Perfmon" in item.findtext("Title"):
            assert "perfmonSetup.log" in text and "perfmonRun.log" in text
            assert "Windows command exit codes" in text
        else:
            assert "does not assign numeric exit codes" in text
    assert "generateLogFiles" not in form.ids
    assert "font: 14px/1.42" in text
    assert 'id="hcForm" style="width:860px;max-width:100%' in text
    assert re.search(r'src="data:image/png;base64,[^"]+" width="40" height="40"', text)
    # Release the fixed width before measuring a narrower Console pane.
    resize = text.split("function fitForm()", 1)[1]
    assert resize.index("form.style.width = 'auto'") < resize.index("pane.clientWidth")
    assert form.headings[0] == (
        "What the analysis does" if item.tag == "Analysis" else "What the task does"
    )
    assert form.headings[1] == "Check the prerequisites"
    assert form.headings[2:4] in (
        ["Plan for collection", "Collection options"],
        ["Plan for deployment", "Deployment options"],
    )
    assert form.headings[-1] == "Version and release notes"
    version = item.findtext("Title").rsplit("(", 1)[-1].rstrip(")")
    assert re.search(
        r'<p class="version"><strong>' + re.escape(version) + r"</strong>\s*[^<\s]",
        text,
    )
    # The task prefix and folder of the project these forms were derived
    # from must not appear. Each name is split in two because
    # test_no_banned_strings.py rejects the whole name in any file.
    assert "BigFix Platform " + "Health Check --" not in text
    assert "BigFix_Health" + "_Check\\" not in text


def test_deployment_information_counts_match_the_form():
    (path,) = SITE.rglob("* -- Collect Deployment Information (*.bes")
    item = ET.parse(path).getroot()[0]
    script = item.findtext(".//ActionScript")
    requests = [
        line
        for line in script.splitlines()
        if line.startswith("waithidden ") and " -Mode Request " in line
    ]
    queries = [line for line in requests if " -Resource query " in line]
    assert len(requests) == 189
    assert len(queries) == 187
    assert f"{len(queries)} API queries" in item.findtext("Description")
    settings = [line for line in queries if '"clientSettingsInfoFileXML"' in line]
    assert len(settings) == 22
    assert all(
        sum(f"-QueryNumber {n} " in line for line in settings) == 1
        for n in range(186, 190)
    )
