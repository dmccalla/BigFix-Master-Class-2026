# Copyright (c) 2026 Duncan McCalla
# SPDX-License-Identifier: MIT
#
# Master Class Diagnostics Workbench
# See the LICENSE and NOTICE files in the project root for license text and attribution.

"""Translate known product failures at the boundary that produced them."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

# These results belong to current product code. Never decode historical logs or
# arbitrary operating system return values by looking up a number in this table.
OUTCOMES = {
    -1: (
        "Operator confirmation not received",
        "Check which steps completed and confirm whether the pending step should "
        "proceed.",
    ),
    0: ("Completed successfully", "No action required for this step."),
    1: ("General failure", "Check the last failed step and its diagnostic message."),
    2: ("Invalid input or parameters", "Correct the identified input before continuing."),
    3: ("Review required", "Review the flagged items. Check whether any block delivery."),
    104: (
        "Sign-in failed",
        "Check the account, destination and sign-in result before another attempt.",
    ),
    105: (
        "Permission denied",
        "Identify the account and the operation it could not perform.",
    ),
    106: (
        "File operation failed",
        "Check the named path, available space and whether the file is open.",
    ),
    107: (
        "Request timed out",
        "Check whether the operation completed before repeating it.",
    ),
    108: (
        "Data collection incomplete",
        "Keep the partial results. Identify the missing queries or files.",
    ),
    110: (
        "Service stop unconfirmed",
        "Check the service state. The stop may still complete. Resolve the pending "
        "stop before another action.",
    ),
    111: (
        "Service start unconfirmed",
        "Check that the service is running and stable. Resolve any startup failure "
        "first.",
    ),
    113: (
        "Connection or API availability check failed",
        "Check the destination, connectivity and API availability.",
    ),
    114: (
        "Scheduled reset creation unconfirmed",
        "Check the service first. Find the matching computer and capture ID in the "
        "Console before scheduling another reset.",
    ),
    115: (
        "Service control failed",
        "Check the service name, current state and transition log. Resolve the "
        "failure before continuing.",
    ),
    116: (
        "Configuration cannot be used",
        "Check the specific setting or installation detail in the log. Preserve "
        "existing values and types.",
    ),
    117: (
        "Earlier capture needs attention",
        "Check the saved settings and any pending action for that capture before "
        "starting another.",
    ),
    # A collection task could not copy earlier results to Backup. It stops
    # before it removes them.
    118: (
        "Backup of earlier results failed",
        "Check the Backup folder, the free space on that drive and any open files.",
    ),
    # Cluster safety. The task forms carry the full guidance, approved by
    # Duncan 12-29-2026. A task checks how a service is managed before it
    # changes anything and leaves the service as it found it.
    # Approved wording, 12-29-2026: the labels and guidance for 119 to 121.
    119: (
        "A failover cluster manages the service",
        "Leave service changes to the cluster administrator.",
    ),
    120: (
        "Could not confirm that it was safe to proceed",
        "Check ServiceTransitions.log for the reason and contact the server "
        "administrator.",
    ),
    121: (
        "Service was already stopped",
        "Ask the server administrator whether it should be running.",
    ),
}


def failure_message(step: str, code: int) -> str:
    """Format a current product result without including command arguments."""
    return f"{step} failed (exit code {code}). {OUTCOMES.get(code, OUTCOMES[1])[1]}"


class ModuleFailure(RuntimeError):
    def __init__(self, script: Path, native: int):
        # Only the standalone entry points in these two directories implement
        # the module contract. A raw 3 or 110 never implies review or a timeout.
        root = Path(__file__).resolve().parents[2]
        known = script.resolve().parent in (root / "Get", root / "Inject")
        self.code = native if known and native in (2, 105, 106, 107) else 1
        self.native = native
        super().__init__(
            f"{script.name} exited with code {native}. "
            + failure_message(script.name, self.code)
        )


class ModuleTimeout(RuntimeError):
    """The Workbench stopped a module at its deadline or stall limit."""


def failure_code(exc: Exception) -> int:
    if isinstance(exc, ModuleFailure):
        return exc.code
    if isinstance(exc, PermissionError):
        return 105
    if isinstance(exc, (TimeoutError, subprocess.TimeoutExpired, ModuleTimeout)):
        return 107
    if isinstance(
        exc, (FileNotFoundError, FileExistsError, IsADirectoryError, NotADirectoryError)
    ):
        return 106
    return 1


def run_module(main):
    """Leave explicit results, argument errors and cancellation to the module."""
    from Lib.Core import report_log

    try:
        result = main()
        if result:
            report_log.error(failure_message(Path(sys.argv[0]).name, result))
        return result
    except Exception as exc:
        code = failure_code(exc)
        # A child exception may include command arguments. Keep the exception
        # type and native code without echoing arguments or environment data.
        native = getattr(exc, "returncode", getattr(exc, "errno", None))
        detail = type(exc).__name__
        if native is not None:
            detail += f" ({native})"
        report_log.error(f"{failure_message(Path(sys.argv[0]).name, code)} {detail}")
        return code
