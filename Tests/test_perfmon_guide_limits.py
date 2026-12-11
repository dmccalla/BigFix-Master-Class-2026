# Copyright (c) 2026 Duncan McCalla
# SPDX-License-Identifier: MIT

"""PerfMon applies only the NFR guide's limits. There are no warning levels."""

from __future__ import annotations

import get_perfmon_charts as perfmon
import pytest


@pytest.mark.parametrize(
    "counter,inside,over",
    [
        ("Processor_Total_Processor_Time", 75, 81),
        ("Processor_Total_Privileged_Time", 9, 11),
        ("System_Processor_Queue_Length", 3.5, 5),
    ],
)
def test_values_under_the_guide_limit_pass(
    counter: str, inside: float, over: float
) -> None:
    threshold = perfmon.get_threshold(counter, 16, 1, False)

    assert threshold["warn"] is None
    assert perfmon.sample_status(inside, threshold) == "OK"
    assert perfmon.sample_status(over, threshold) == "Critical"


def test_page_file_has_no_warning_level() -> None:
    threshold = perfmon.get_threshold("Paging_File_Total_Usage_Peak", 16, 1, False)

    assert threshold["warn"] is None
    assert perfmon.sample_status(4.5, threshold) == "OK"


_PAGE_FILE = "Page file in use should be 5% or less of physical memory. "


@pytest.mark.parametrize(
    "counter,memory_gb,disks,vm,expected",
    [
        (
            "PhysicalDisk_Total_Current_Disk_Queue_Length",
            12,
            1,
            False,
            "1 or less (1 per disk \u00d7 1 disk)",
        ),
        (
            "PhysicalDisk_Total_Current_Disk_Queue_Length",
            12,
            2,
            False,
            "2 or less (1 per disk \u00d7 2 disks)",
        ),
        (
            "PhysicalDisk_0_C_Current_Disk_Queue_Length",
            12,
            2,
            False,
            "1 or less per physical device",
        ),
        ("PhysicalDisk_Total_Avg_Disk_ms_Transfer", 12, 1, False, "1 ms or less"),
        ("Processor_Total_Privileged_Time", 12, 1, False, "10% or less"),
        ("Processor_Total_Processor_Time", 12, 1, False, "80% or less"),
        ("Processor_Total_Processor_Time", 12, 1, True, "50-80% (VM)"),
        (
            "System_Processor_Queue_Length",
            12,
            1,
            False,
            "4 or less (System Processor Queue Length)",
        ),
        (
            "Paging_File_Total_Usage_Peak",
            12,
            1,
            False,
            _PAGE_FILE + "Physical memory of the analyzed system: 12 GB (the host "
            "the PerfMon capture is from, which may differ from the root server).",
        ),
        (
            "Paging_File_Total_Usage_Peak",
            0,
            1,
            False,
            _PAGE_FILE + "Physical memory was not supplied, so this area cannot be "
            "verified. Cannot Verify earns 25 points in the score.",
        ),
    ],
)
def test_report_standard_states_each_limit_as_or_less(
    counter: str, memory_gb: int, disks: int, vm: bool, expected: str
) -> None:
    """P3, 12-11-2026: Assessment by Area states every limit as "X or less"."""
    import inject_perfmon_charts

    note = perfmon.get_threshold(counter, memory_gb, disks, vm)["note"]

    assert inject_perfmon_charts.report_standard(note) == expected


@pytest.mark.parametrize(
    "counter",
    [
        "Network_Interface_1_Packets_Received_Errors",
        "PhysicalDisk_Total_Disk_Transfers_sec",
    ],
)
def test_report_standard_leaves_limits_without_a_number_alone(counter: str) -> None:
    import inject_perfmon_charts

    note = perfmon.get_threshold(counter, 12, 1, False)["note"]

    assert inject_perfmon_charts.report_standard(note) == note


@pytest.mark.parametrize(
    "counter,limit",
    [
        ("PhysicalDisk_0_C_Current_Disk_Queue_Length", 1),
        ("PhysicalDisk_Total_Avg_Disk_ms_Transfer", 1),
        ("Processor_Total_Privileged_Time", 10),
        ("System_Processor_Queue_Length", 4),
    ],
)
def test_a_reading_at_the_limit_meets_it(counter: str, limit: float) -> None:
    """The report says "or less", so a reading equal to the limit passes."""
    threshold = perfmon.get_threshold(counter, 12, 1, False)

    assert perfmon.sample_status(limit, threshold) == "OK"
