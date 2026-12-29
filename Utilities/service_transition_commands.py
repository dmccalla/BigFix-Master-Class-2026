# Copyright (c) 2026 Duncan McCalla
# SPDX-License-Identifier: MIT
#
# Master Class Diagnostics Workbench
# See the LICENSE and NOTICE files in the project root for license text and attribution.

"""Maintain the self-contained Windows service commands shipped in BES tasks.

The PowerShell bodies are the readable authority. Tasks need no external download
or Python installation. Only opening braces need escaping in BigFix ActionScript;
generated cleanup actions add a second substitution pass.

Each command names its service, its target and a module key, for example
``$Name='filldb'; $Target='Stopped'; $HCKey='filldbperf';``. The target is
Stopped or Running for a service request, or Check for the cluster check that
runs before a module's first change (HC10). The generator adds the label, the
purpose, the HADR Client setting and, for a start, the stop flag the action sets
after its stop step passes.
"""

from __future__ import annotations

import argparse
import re
from pathlib import Path

BODY_PATH = Path(__file__).with_name("health_check_service_transition.ps1")
GUARD_PATH = Path(__file__).with_name("health_check_cluster_guard.ps1")
API_BODY_PATH = Path(__file__).with_name("health_check_api_step.ps1")
API_STEPS = {"probe": "HCUrl", "login": "HCOutFile", "post": "HCOutFile"}
SITE = next(
    parent / "Tasks and Analyses"
    for parent in Path(__file__).resolve().parents
    if (parent / "Tasks and Analyses").is_dir()
)

FUNCTIONS_MARKER = "# BEGIN INLINE CLUSTER FUNCTIONS"
GUARD_MARKER = "# BEGIN INLINE CLUSTER GUARD"
SERVICE_MARKER = "# BEGIN INLINE SERVICE CONTROL"

# BigFix HADR sets this Client setting to 1 on both servers of a pair
# (Configuring HA and DR on Windows, BigFix 11.0). The relevance yields only
# 1 or 0, so no value can break the PowerShell quoting.
HADR_SETTING = "_BESClient_RelaySelect_UseMastheadRootServer"
HADR_RELEVANCE = (
    'if (exists values whose (it as string as trimmed string = "1") of settings "'
    + HADR_SETTING
    + '" of client) then "1" else "0"'
)

# Module key: (service label for the log, purpose for the log).
MODULES = {
    "root": ("Root Server", "Root Server debug logging"),
    "filldbdebug": ("FillDB", "FillDB debug logging"),
    "filldbperf": ("FillDB", "FillDB performance logging"),
    "webreports": ("Web Reports", "Web Reports logging"),
    "webui": ("WebUI", "WebUI debug logging"),
    "pluginportal": ("Plugin Portal", "Plugin Portal debug logging"),
    "explorer": ("Explorer", "Explorer verbose logging"),
    "mcp": ("MCP Server", "MCP Server file logging"),
    "relay": ("Relay Server", "relay server debug logging"),
}
# A key is the module, or the module and its stage: filldbperf, filldbperf-reset,
# filldbperf-restore. Each stop and start pair in one action has its own key.
STAGES = {"": "{}", "reset": "the {} reset", "restore": "the {} restore"}
TARGETS = {"Stopped", "Running", "Check"}


def describe(key: str) -> tuple[str, str]:
    """The service label and purpose written to ServiceTransitions.log."""
    module, _, stage = key.partition("-")
    if module not in MODULES or stage not in STAGES:
        raise ValueError(f"Unknown module key: {key!r}")
    label, purpose = MODULES[module]
    return label, STAGES[stage].format(purpose)


def stop_flag_name(key: str) -> str:
    """The action parameter set after the stop step passes."""
    describe(key)
    return "hcStopped_" + key.replace("-", "_")


def guard_parameter_name(key: str) -> str:
    """The action parameter that keeps a cluster check result."""
    describe(key)
    return "hcGuard_" + key.replace("-", "_")


def _compact(path: Path, marker: str, end: str | None = None) -> str:
    """One line of PowerShell from the body after marker, comments removed."""
    body = path.read_text(encoding="utf-8").split(marker, 1)[1]
    if end is not None:
        body = body.split(end, 1)[0]
    compact = " ".join(
        line.strip()
        for line in body.splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    )
    assert '"' not in compact
    return compact


def _prefix(name: str, target: str, key: str, hadr: str, stop_flag: str) -> str:
    if not re.fullmatch(r"[A-Za-z0-9 _-]+", name):
        raise ValueError(f"Unsafe service name: {name!r}")
    if target not in TARGETS:
        raise ValueError(f"Unknown target: {target}")
    label, purpose = describe(key)
    parts = [
        f"$Name='{name}'",
        f"$Target='{target}'",
        f"$HCKey='{key}'",
        f"$HCServiceLabel='{label}'",
        f"$HCModule='{purpose}'",
        f"$HCHadr='{hadr}'",
    ]
    if target == "Running":
        parts.append(f"$HCStopFlag='{stop_flag}'")
    return "; ".join(parts) + "; "


def _body(target: str) -> str:
    functions = _compact(GUARD_PATH, FUNCTIONS_MARKER, GUARD_MARKER)
    if target == "Check":
        body = functions + " " + _compact(GUARD_PATH, GUARD_MARKER)
    else:
        body = functions + " " + _compact(BODY_PATH, SERVICE_MARKER)
    # Some tasks store ActionScript as escaped XML text, and the generator writes
    # these commands unescaped. The bodies are written so they never need it.
    assert not set("<>&") & set(body)
    return body


def powershell_body(
    name: str,
    target: str,
    key: str = "filldbperf",
    *,
    hadr: str = "0",
    stop_flag: str = "1",
) -> str:
    """The PowerShell with literal values in place of relevance, for offline tests."""
    return _prefix(name, target, key, hadr, stop_flag) + _body(target)


def service_command(name: str, target: str, key: str, passes: int = 1) -> str:
    if passes not in {1, 2}:
        raise ValueError("Only direct and generated actions are supported")
    # Relevance is substituted when the action that runs the command runs. A
    # generated action needs one more opening brace.
    opening = "{" * passes
    hadr = opening + HADR_RELEVANCE + "}"
    stop_flag = opening + f'parameter "{stop_flag_name(key)}" of action | "0"' + "}"
    prefix = _prefix(name, target, key, hadr, stop_flag)
    body = _body(target).replace("{", "{" * (2**passes))
    return (
        'waithidden powershell.exe -NoProfile -ExecutionPolicy Bypass -Command "'
        + prefix
        + body
        + '"'
    )


def api_step_body(step: str, value: str) -> str:
    """The API step PowerShell. value is ActionScript text: a URL or a file path.

    value keeps its BigFix relevance braces. Only the body is escaped, because
    the relevance in value must be substituted when the action runs.
    """
    if step not in API_STEPS:
        raise ValueError(f"Unknown API step: {step}")
    # A single quote would end the PowerShell string early.
    if "'" in value:
        raise ValueError(f"Unsafe value: {value!r}")
    compact = _compact(API_BODY_PATH, "# BEGIN INLINE API STEP")
    return f"$HCStep='{step}'; ${API_STEPS[step]}='{value}'; " + compact.replace(
        "{", "{{"
    )


def api_step_command(step: str, value: str) -> str:
    return (
        'waithidden powershell.exe -NoProfile -ExecutionPolicy Bypass -Command "'
        + api_step_body(step, value)
        + '"'
    )


def escape_xml(text: str) -> str:
    """ActionScript stored as XML text rather than CDATA needs these escaped."""
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def unescape_xml(text: str) -> str:
    return text.replace("&lt;", "<").replace("&gt;", ">").replace("&amp;", "&")


SERVICE_LINE = re.compile(
    r"\$Name='([^']+)'; \$Target='(Stopped|Running|Check)'; \$HCKey='([^']+)';"
)
LEGACY_LINE = re.compile(
    r"\$Name='[^']+'; \$Target='(?:Stopped|Running)'; (?!\$HCKey=)"
    r"|Get-Service -Name '[^']+'[^\r\n]+WaitForStatus\('(?:Stopped|Running)'"
)


def _gate_passes(target: str, key: str, following: str) -> int | None:
    """The substitution passes of the line after a command, or None if it is wrong.

    A service request must end the action when it fails. A cluster check may do
    the same, or keep its result in its parameter so a Day task can skip the
    module and carry on.
    """
    gate = re.fullmatch(r"continue if (\{{1,2})exit code of action = 0\}", following)
    if gate:
        return len(gate[1])
    if target == "Check":
        keep = re.fullmatch(
            r'parameter "'
            + re.escape(guard_parameter_name(key))
            + r'" = "(\{{1,2})exit code of action \| 120\}"',
            following,
        )
        if keep:
            return len(keep[1])
    return None


def refresh_tasks(site: Path) -> list[Path]:
    changed = []
    api = re.compile(r"\$HCStep='(probe|login|post)'; \$(?:HCUrl|HCOutFile)='([^']*)';")
    for path in sorted(site.rglob("*.bes")):
        raw = path.read_bytes()
        text = raw.decode("utf-8-sig")
        lines = text.splitlines(keepends=True)
        replaced = []
        for index, line in enumerate(lines):
            if "waithidden powershell.exe " not in line:
                replaced.append(line)
                continue
            # Some tasks store ActionScript as escaped XML text, not CDATA.
            escaped = "&lt;" in line
            step = api.search(unescape_xml(line) if escaped else line)
            if step:
                indent = line[: len(line) - len(line.lstrip())]
                ending = "\r\n" if line.endswith("\r\n") else "\n"
                command = api_step_command(*step.groups())
                if escaped:
                    command = escape_xml(command)
                replaced.append(indent + command + ending)
                continue
            match = SERVICE_LINE.search(line)
            if not match:
                if LEGACY_LINE.search(line):
                    raise ValueError(
                        f"Service command without a module key in {path}:{index + 1}"
                    )
                replaced.append(line)
                continue
            following = next(
                value.strip() for value in lines[index + 1 :] if value.strip()
            )
            name, target, key = match.groups()
            passes = _gate_passes(target, key, following)
            if passes is None:
                raise ValueError(f"Missing service failure gate in {path}:{index + 1}")
            indent = line[: len(line) - len(line.lstrip())]
            ending = "\r\n" if line.endswith("\r\n") else "\n"
            replaced.append(indent + service_command(name, target, key, passes) + ending)
        updated = "".join(replaced)
        if updated != text:
            bom = b"\xef\xbb\xbf" if raw.startswith(b"\xef\xbb\xbf") else b""
            path.write_bytes(bom + updated.encode("utf-8"))
            changed.append(path)
    return changed


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--site", type=Path, default=SITE)
    args = parser.parse_args()
    for changed_path in refresh_tasks(args.site):
        print(changed_path.name)
