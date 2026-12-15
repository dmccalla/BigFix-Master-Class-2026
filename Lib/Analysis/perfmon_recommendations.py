# Copyright (c) 2026 Duncan McCalla
# SPDX-License-Identifier: MIT

"""Recommended actions tied to the measured results of one PerfMon capture."""

RETEST_ACTION = (
    "Repeat the PerfMon capture under a comparable workload and confirm that the "
    "affected counter improves and BigFix response times hold steady or improve."
)

_AREA_ACTIONS = {
    "Storage Queue Depth": (
        "Ask the storage team to match queue spikes on the affected disk to the "
        "workloads running at the same time. If backups or other I/O-heavy jobs "
        "overlap, stagger them. If queues persist during normal load, raise the "
        "confirmed I/O limit or move the volume to faster storage."
    ),
    "Storage Latency": (
        "Ask the storage team to check the affected volume’s storage class and "
        "the disk and VM performance limits. If storage is throttling, raise the "
        "limit that is being hit. If the class cannot meet the latency target "
        "under normal load, move the volume to a faster class."
    ),
    "Storage Operations": (
        "Ask the storage team to compare disk operations per second and throughput "
        "with the limits for the disk and VM. If the workload is hitting a limit, "
        "increase the provisioned performance or move the busiest volume to a "
        "class with more capacity."
    ),
    "CPU Utilization": (
        "Ask the server team to identify which process used the most CPU during "
        "the busy period. Stagger competing jobs or tune the process using the "
        "CPU. If CPU remains saturated during expected load after tuning, review "
        "adding capacity."
    ),
    "CPU Latency": (
        "Ask the server team to compare the queue with per-CPU and per-process "
        "use during the same period. If a job or one busy thread is building the "
        "queue, tune or reschedule that work. If the VM is waiting for CPU on a "
        "busy host, ask the virtualization team to rebalance host load."
    ),
    "CPU Privileged Time": (
        "Ask the Windows team to check interrupt and driver activity during the "
        "elevated period. If a network or storage driver is confirmed as the "
        "cause, apply the vendor-supported driver or configuration fix."
    ),
    "Memory Health": (
        "Ask the server team to check current paging and available RAM during "
        "a busy period. If memory pressure recurs, reduce the demand from the "
        "process using the most memory or add RAM if the workload needs it. On "
        "a SQL Server host, include the DBA so the change preserves the database "
        "cache and leaves memory for Windows."
    ),
}

_LOW_VM_CPU_ACTION = (
    "Ask the virtualization team to check peak use on each vCPU and whether the "
    "VM waits for CPU during busy periods. If all vCPUs consistently have spare "
    "capacity and the allocation can still meet BigFix sizing guidance, test "
    "fewer vCPUs."
)
_NETWORK_ERROR_ACTION = (
    "Ask the network team to compare errors on the affected adapter with its "
    "switch port or virtual uplink. Replace a failed cable or port, correct a "
    "link setting, or update the adapter driver, depending on where the errors "
    "are confirmed."
)
_NETWORK_DISCARD_ACTION = (
    "Ask the network team to check whether the adapter or uplink was saturated "
    "when discards rose. If saturated, stagger bulk traffic or increase link "
    "capacity. If Windows dropped packets before the link was saturated, have "
    "the server team check the adapter driver and receive-queue settings."
)
_MISSING_COUNTER_ACTION = (
    "Ask the server team to repeat the PerfMon capture on the affected server "
    "during a busy period with the missing counter enabled."
)
_MISSING_MEMORY_CONTEXT = (
    "For Memory Health, confirm physical RAM and include Memory Commit Limit "
    "and Paging File % Usage Peak."
)
ACTIONABLE_STATUSES = {"Critical", "Warning"}


def _network_actions(section: dict) -> list[str]:
    counters = [
        str(counter.get("counter") or "").casefold().replace(" ", "_")
        for counter in section.get("counters_detail") or []
        if counter.get("status") in ACTIONABLE_STATUSES
    ]
    if not counters:
        counters = [str(section.get("worst_counter") or "").casefold().replace(" ", "_")]
    actions = []
    if any(counter.endswith("_errors") for counter in counters):
        actions.append(_NETWORK_ERROR_ACTION)
    if any(counter.endswith("_discarded") for counter in counters):
        actions.append(_NETWORK_DISCARD_ACTION)
    return actions


def perfmon_recommended_actions(observations: dict) -> dict[str, list[str]]:
    """Select approved actions without treating a contextual counter as failed."""
    actions: dict[str, list[str]] = {}
    storage_actions = []
    storage_operations_recorded = False
    for item in (observations.get("sections") or {}).values():
        area = str(item.get("section") or "").strip()
        status = item.get("status")
        if area == "Storage Operations" and status != "Not Available":
            storage_operations_recorded = bool(item.get("samples"))
            continue
        if not area:
            continue
        if status == "Not Available":
            actions[area] = [_MISSING_COUNTER_ACTION]
            if area == "Memory Health":
                actions[area].append(_MISSING_MEMORY_CONTEXT)
            continue
        if status not in ACTIONABLE_STATUSES:
            continue
        if area == "Network Health":
            network_actions = _network_actions(item)
            if network_actions:
                actions[area] = network_actions
        elif area == "CPU Utilization" and status == "Warning":
            if item.get("range_floor"):
                actions[area] = [_LOW_VM_CPU_ACTION]
        else:
            standard_area = "Storage Latency" if area == "Disk Latency" else area
            if standard_area in _AREA_ACTIONS:
                actions[area] = [_AREA_ACTIONS[standard_area]]
            if standard_area in ("Storage Latency", "Storage Queue Depth"):
                storage_actions.append(area)

    # Transfers/sec measures observed demand. Give the conditional capacity
    # check alongside a measured storage issue, never as its own breach.
    if storage_operations_recorded and storage_actions:
        area = next(
            (name for name in storage_actions if name in ("Storage Latency", "Disk Latency")),
            storage_actions[0],
        )
        actions[area].append(_AREA_ACTIONS["Storage Operations"])
    return actions
