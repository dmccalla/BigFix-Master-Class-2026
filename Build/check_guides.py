# Copyright (c) 2026 Duncan McCalla
# SPDX-License-Identifier: MIT
#
# Master Class Diagnostics Workbench
# See the LICENSE and NOTICE files in the project root for license text and attribution.

"""Check the Word guide and its PDF export before handing it off.

Run from the repo root after every guide edit and Word export:

    uv run --no-sync --with "pypdfium2>=4.30,<6" python Build/check_guides.py

The Word checks need nothing extra. The page checks read the exported PDF, so
they need pypdfium2 from the validation dependency group.

Word checks
    references  A named cross-reference such as "See 2.3 If setup fails" must
                match its heading exactly, capitals included.
    links       The guide must not link to a Markdown file or a file in a
                repository. ALLOWED_LINKS lists the links it may keep.

Page checks
    contents    Each contents line shows the page its heading is on.
    footer      Body text keeps clear of the footer.
    fill        No page is under one third full. The cover, the Document
                Control page and the last page are exempt.
    low heading A heading that starts low on a page is reported as a note.

Not checked here: a table row left alone on a page. Look at the changed pages.
The rules are in AGENTS.md under "The User Guide".
"""

from __future__ import annotations

import argparse
import ctypes
import re
import sys
import zipfile
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

from defusedxml import ElementTree as ET

GUIDE_DIR = Path(__file__).resolve().parents[1] / "Docs" / "User Guide"
USER_GUIDE = "User Guide"
GUIDES = {USER_GUIDE: "Master_Class_Diagnostics_Workbench_User_Guide.docx"}
# The guides with numbered headings, a contents page and a footer.
NUMBERED_GUIDES = (USER_GUIDE,)
# Links the guide may keep although the rule below would catch them.
ALLOWED_LINKS: tuple[str, ...] = ()
# A link whose path holds one of these opens a file in a repository.
REPOSITORY_FILE_PATHS = ("/blob/", "/tree/", "/raw/")

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
RELS = "{http://schemas.openxmlformats.org/package/2006/relationships}"
HEADING_NUMBER = r"\d{1,2}\.\d{1,2}|[A-Z]\.\d"
NUMBERED_HEADING = re.compile(rf"^({HEADING_NUMBER})\s+(\S.*)$")

# Page checks. One rendered pixel is one point.
INK = 200  # a darker pixel is ink. Callout and table shading are lighter.
FOOTER_ZONE = 0.12  # the footer sits in the last part of the page
FOOTER_JOIN = 2  # white rows allowed inside the footer line
FOOTER_HEIGHT = 16  # a taller band means body text has run into the footer
# Measured on 2026-12-05: sound pages leave 13 pt or more, the broken one 7 pt.
FOOTER_GAP = 10  # the least white space between body text and the footer
MIN_FILL = 1 / 3
LOW_HEADING = 0.80  # a heading that starts below this part of the page


@dataclass(frozen=True)
class Finding:
    """One problem, with the place a person can find it."""

    guide: str
    check: str
    where: str
    text: str
    note: bool = False

    def __str__(self) -> str:
        level = "NOTE " if self.note else "ERROR"
        return f"{level} {self.guide}, {self.check}, {self.where}: {self.text}"


def guide_path(guide: str) -> Path:
    """The one Word file for a guide."""
    matches = sorted(GUIDE_DIR.glob(GUIDES[guide]))
    if len(matches) != 1:
        raise FileNotFoundError(
            f"expected one {guide} in {GUIDE_DIR}, found {len(matches)}"
        )
    return matches[0]


# ------------------------------------------------------------------ Word
def _paragraph_text(paragraph) -> str:
    return "".join(node.text or "" for node in paragraph.iter(f"{W}t"))


def _is_contents(paragraph) -> bool:
    style = paragraph.find(f"{W}pPr/{W}pStyle")
    return style is not None and (style.get(f"{W}val") or "").upper().startswith("TOC")


def _is_heading(paragraph) -> bool:
    # Word puts a _Toc bookmark in every heading the contents lists.
    return any(
        (mark.get(f"{W}name") or "").startswith("_Toc")
        for mark in paragraph.iter(f"{W}bookmarkStart")
    )


def read_guide(word: Path) -> tuple[dict[str, str], list[str]]:
    """The numbered headings of a guide and its body text, one paragraph each."""
    with zipfile.ZipFile(word) as package:
        document = ET.fromstring(package.read("word/document.xml"))
    headings: dict[str, str] = {}
    body: list[str] = []
    for paragraph in document.iter(f"{W}p"):
        text = " ".join(_paragraph_text(paragraph).split())
        if not text or _is_contents(paragraph):
            continue
        numbered = NUMBERED_HEADING.match(text)
        if numbered and _is_heading(paragraph):
            headings[numbered.group(1)] = numbered.group(2)
        else:
            body.append(text)
    return headings, body


def reference_problems(
    body: list[str],
    headings: dict[str, str],
    other: dict[str, dict[str, str]] | None = None,
) -> list[tuple[str, str]]:
    """Named cross-references that do not match their heading.

    `other` maps another guide's name to its headings, so "User Guide 7.3
    Operational Findings" in the Procedural Guide is checked against the User
    Guide. A reference by number alone, such as "See 5.5.", names nothing and
    passes.
    """
    other = other or {}
    numbers = set(headings).union(*(set(found) for found in other.values()))
    if not numbers:
        return []
    alternatives = "|".join(re.escape(n) for n in sorted(numbers, key=len, reverse=True))
    reference = re.compile(rf"(?<![\w.])({alternatives})(?![\w])(?!\.\d) ")
    problems = []
    for text in body:
        for match in reference.finditer(text):
            number, before, rest = (
                match.group(1),
                text[: match.start()],
                text[match.end() :],
            )
            target = headings
            for name, found in other.items():
                if before.endswith((f"{name} ", f"{name} Section ")):
                    target = found
            title = target.get(number)
            if title is None or rest.startswith(title):
                continue
            written = rest[: len(title)]
            if written.casefold() == title.casefold():
                problems.append(
                    (f"{number} {written}", f"the heading is '{number} {title}'")
                )
            elif rest[:1].isupper() and not before.rstrip().endswith(
                ("Release", "version")
            ):
                words = " ".join(rest.split()[:5])
                problems.append(
                    (f"{number} {words}", f"the heading is '{number} {title}'")
                )
    return problems


def named_reference_findings(guide: str) -> list[Finding]:
    headings, body = read_guide(guide_path(guide))
    other = {
        name: read_guide(guide_path(name))[0] for name in NUMBERED_GUIDES if name != guide
    }
    return _unique(
        Finding(guide, "references", f"'{written}'", why)
        for written, why in reference_problems(body, headings, other)
    )


def link_problems(targets: list[str]) -> list[str]:
    """Links to a Markdown file or to a file in a repository."""
    problems = []
    for target in targets:
        if target.rstrip("/") in ALLOWED_LINKS:
            continue
        path = urlsplit(target).path.lower()
        if path.endswith(".md") or any(part in path for part in REPOSITORY_FILE_PATHS):
            problems.append(target)
    return problems


def link_findings(guide: str) -> list[Finding]:
    with zipfile.ZipFile(guide_path(guide)) as package:
        rels = ET.fromstring(package.read("word/_rels/document.xml.rels"))
    targets = [
        rel.get("Target") or ""
        for rel in rels.iter(f"{RELS}Relationship")
        if rel.get("TargetMode") == "External"
    ]
    return _unique(
        Finding(
            guide,
            "links",
            target,
            "the guide must not link to Markdown or a file in a repository",
        )
        for target in link_problems(targets)
    )


# ------------------------------------------------------------------ pages
def load_pdfium():
    """pypdfium2, or None when the validation group is not installed."""
    try:
        import pypdfium2
    except ModuleNotFoundError as exc:
        if exc.name != "pypdfium2":
            raise
        return None
    return pypdfium2


def page_bands(ink_rows: list[bool]) -> tuple[int, int, int] | None:
    """Where the footer and the body text end on one rendered page.

    `ink_rows` is one value for each pixel row, top to bottom. Returns the
    last body row, the first footer row and the last footer row. Returns None
    when the page has no footer line.
    """
    height = len(ink_rows)
    last = next((row for row in range(height - 1, -1, -1) if ink_rows[row]), None)
    if last is None or last < height * (1 - FOOTER_ZONE):
        return None
    top, white = last, 0
    for row in range(last - 1, -1, -1):
        if ink_rows[row]:
            top, white = row, 0
        else:
            white += 1
            if white > FOOTER_JOIN:
                break
    body = next((row for row in range(top - 1, -1, -1) if ink_rows[row]), -1)
    return body, top, last


def layout_problems(ink_rows: list[bool]) -> tuple[str | None, float | None]:
    """The footer problem on one page, if any, and how full the page is."""
    bands = page_bands(ink_rows)
    if bands is None:
        return None, None
    body, top, last = bands
    fill = (body + 1) / top if top else 0.0
    if last - top + 1 > FOOTER_HEIGHT:
        return "body text runs into the footer", fill
    gap = top - body - 1
    if body >= 0 and gap < FOOTER_GAP:
        return (
            f"body text is {gap} pt above the footer, the least is {FOOTER_GAP} pt",
            fill,
        )
    return None, fill


def _ink_rows(page) -> list[bool]:
    bitmap = page.render(scale=1.0, grayscale=True)
    pixels = bitmap.to_numpy()
    if pixels.ndim == 3:
        pixels = pixels[:, :, 0]
    rows = (pixels < INK).any(axis=1).tolist()
    bitmap.close()
    return rows


def _page_text(page) -> str:
    text_page = page.get_textpage()
    text = text_page.get_text_bounded()
    text_page.close()
    return text


def footer_and_fill_findings(guide: str, pdfium) -> list[Finding]:
    pdf = guide_path(guide).with_suffix(".pdf")
    findings = []
    with pdfium.PdfDocument(pdf) as document:
        count = len(document)
        for number in range(2, count + 1):  # page 1 is the cover picture
            page = document[number - 1]
            problem, fill = layout_problems(_ink_rows(page))
            exempt = number == count or "Document Control" in _page_text(page)
            page.close()
            if problem:
                findings.append(Finding(guide, "footer", f"page {number}", problem))
            if fill is not None and fill < MIN_FILL and not exempt:
                findings.append(
                    Finding(
                        guide, "fill", f"page {number}", f"the page is {fill:.0%} full"
                    )
                )
    return findings


def _contents_links(pdfium, document, page):
    """Each internal link on a page as its text and the page it opens."""
    raw = pdfium.raw
    text_page = page.get_textpage()
    position, link = ctypes.c_int(0), raw.FPDF_LINK()
    links = []
    while raw.FPDFLink_Enumerate(page.raw, ctypes.byref(position), ctypes.byref(link)):
        dest = raw.FPDFLink_GetDest(document.raw, link)
        if not dest:
            action = raw.FPDFLink_GetAction(link)
            dest = raw.FPDFAction_GetDest(document.raw, action) if action else None
        if not dest:
            continue
        rect = raw.FS_RECTF()
        raw.FPDFLink_GetAnnotRect(link, ctypes.byref(rect))
        text = text_page.get_text_bounded(
            left=rect.left, bottom=rect.bottom, right=rect.right, top=rect.top
        )
        links.append((text, raw.FPDFDest_GetDestPageIndex(document.raw, dest) + 1))
    text_page.close()
    return links


def contents_problem(line: str, opens: int) -> str | None:
    """A contents line whose printed page number is not the page it opens."""
    printed = re.search(r"(\d+)\s*$", line)
    if printed is None or int(printed.group(1)) == opens:
        return None
    title = re.sub(r"[\s.]*\d+\s*$", "", " ".join(line.split()))
    return f"'{title}' shows page {printed.group(1)}, the heading is on page {opens}"


def contents_findings(guide: str, pdfium) -> list[Finding]:
    pdf = guide_path(guide).with_suffix(".pdf")
    findings = []
    with pdfium.PdfDocument(pdf) as document:
        for number in range(1, len(document) + 1):
            page = document[number - 1]
            if "Table of Contents" in _page_text(page):
                for line, opens in _contents_links(pdfium, document, page):
                    problem = contents_problem(line, opens)
                    if problem:
                        findings.append(
                            Finding(guide, "contents", f"page {number}", problem)
                        )
            page.close()
    return findings


def low_heading_notes(guide: str, pdfium) -> list[Finding]:
    """Headings that start low on a page. A note, not an error."""
    pdf = guide_path(guide).with_suffix(".pdf")
    notes = []
    with pdfium.PdfDocument(pdf) as document:
        for bookmark in document.get_toc():
            title = bookmark.get_title()
            dest = bookmark.get_dest()
            if dest is None or not title:
                continue
            index = dest.get_index()
            _, position = dest.get_view()
            if index is None or len(position) < 2 or position[1] is None:
                continue
            height = document.get_page_size(index)[1]
            down = 1 - position[1] / height
            if down >= LOW_HEADING:
                notes.append(
                    Finding(
                        guide,
                        "low heading",
                        f"page {index + 1}",
                        f"'{title}' starts {down:.0%} of the way down the page",
                        note=True,
                    )
                )
    return notes


# ------------------------------------------------------------------ run
def _unique(findings) -> list[Finding]:
    return list(dict.fromkeys(findings))


def word_findings() -> list[Finding]:
    findings = []
    for guide in GUIDES:
        if guide in NUMBERED_GUIDES:
            findings += named_reference_findings(guide)
        findings += link_findings(guide)
    return findings


def page_findings(pdfium) -> list[Finding]:
    findings = []
    for guide in NUMBERED_GUIDES:
        findings += contents_findings(guide, pdfium)
        findings += footer_and_fill_findings(guide, pdfium)
        findings += low_heading_notes(guide, pdfium)
    return findings


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--word-only", action="store_true", help="skip the page checks")
    args = parser.parse_args(argv)

    findings = word_findings()
    pdfium = None if args.word_only else load_pdfium()
    if pdfium is not None:
        findings += page_findings(pdfium)
    for finding in findings:
        print(finding)
    errors = sum(1 for finding in findings if not finding.note)
    print(f"Guide check: {errors} errors, {len(findings) - errors} notes.")
    if pdfium is None and not args.word_only:
        print(
            "The page checks did not run. They need pypdfium2. Run:\n"
            '  uv run --no-sync --with "pypdfium2>=4.30,<6" python Build/check_guides.py'
        )
        return 2
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
