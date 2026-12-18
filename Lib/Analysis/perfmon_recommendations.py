# Copyright (c) 2026 Duncan McCalla
# SPDX-License-Identifier: MIT

"""Recommended actions tied to the measured results of one PerfMon capture."""

# Approved wording, 12-17-2026 (sweep batch 5). Each string is one action and
# prints as its own paragraph. The limits behind these actions are NFR items
# PRF-INF-01 to 07 and 09. The actions are our own guidance. The NFR sets the
# limits and does not say how to fix a breach.
RETEST_ACTION = (
    "Repeat the PerfMon capture under a comparable workload. Confirm that the "
    "affected counter improves and BigFix response times do not get worse."
)

_AREA_ACTIONS = {
    "Storage Queue Depth": (
        "Ask the storage team what was running when the queue on the affected disk "
        "spiked.",
        "Stagger backups and other I/O-heavy jobs that overlap.",
        "If queues persist under normal load, raise the confirmed I/O limit or move "
        "the volume to faster storage.",
    ),
    # This includes the Storage Operations check, so the two do not repeat
    # each other in one finding.
    "Storage Latency": (
        "Ask the storage team to check the volume’s storage class. Compare its "
        "latency, operations per second and throughput with the disk and VM limits.",
        "If a limit is being hit, raise it.",
        "If the class cannot meet the latency target under normal load, move the "
        "busiest volume to a faster class with more capacity.",
    ),
    "Storage Operations": (
        "Compare disk operations per second and throughput with the disk and VM "
        "limits. If one is being hit, raise it or move the busiest volume to a class "
        "with more capacity.",
    ),
    "CPU Utilization": (
        "Ask the server team which process used the most CPU during the busy period.",
        "Tune that process or stagger competing jobs.",
        "If CPU is still saturated under expected load, review adding capacity.",
    ),
    "CPU Latency": (
        "Ask the server team to compare the queue with per-CPU and per-process use "
        "for the same period.",
        "If one job or thread is building the queue, tune or reschedule it.",
        "If the VM is waiting for CPU on a busy host, ask the virtualization team to "
        "rebalance the host.",
    ),
    "CPU Privileged Time": (
        "Ask the Windows team to check interrupt and driver activity during the "
        "elevated period.",
        "If a network or storage driver is the cause, apply the vendor’s driver or "
        "configuration fix.",
    ),
    "Memory Health": (
        "Ask the server team to check paging and available RAM during a busy period.",
        "If memory pressure recurs, reduce demand from the process using the most "
        "memory or add RAM.",
        "On a SQL Server host, include the DBA team to protect the database cache "
        "and leave memory for Windows.",
    ),
}

# The 2 vCPU headroom is NFR PRF-INF-11: "an allocation with 2 vCPU headroom
# over peak". Duncan asked for it on 12-17-2026.
_LOW_VM_CPU_ACTIONS = (
    "Ask the virtualization team to check peak use on each vCPU and whether the VM "
    "waits for CPU during busy periods.",
    "If every vCPU consistently has spare capacity, test fewer vCPUs. Keep 2 vCPUs "
    "of headroom over peak and stay within BigFix sizing guidance.",
)
# Approved wording, 12-17-2026. An area is Advisory when only its busiest hour
# is over the limit. That is often a planned job, so the first action asks
# what ran. The area's own actions follow.
_BUSIEST_HOUR_ACTION = (
    "Ask the server team what ran on this server in the busiest hour. If it was a "
    "planned job such as a backup and BigFix was not affected, no change is needed."
)
# One or a few readings with a packet error or discard. The NFR says the
# counters "should approach zero", so an isolated increase needs no work.
_NETWORK_ISOLATED_ACTIONS = (
    "No action is needed for an isolated increase. Ask the network team to check "
    "the adapter if the count keeps rising.",
)
_NETWORK_ERROR_ACTIONS = (
    "Ask the network team to compare errors on the affected adapter with its switch "
    "port or virtual uplink.",
    "Where errors are confirmed, replace a failed cable or port, correct the link "
    "setting or update the adapter driver.",
)
_NETWORK_DISCARD_ACTIONS = (
    "Ask the network team whether the adapter or uplink was saturated when discards "
    "rose.",
    "If it was, stagger bulk traffic or increase link capacity.",
    "If it was not, ask the server team to check the adapter driver and "
    "receive-queue settings.",
)
_MISSING_COUNTER_ACTION = (
    "Ask the server team to repeat the PerfMon capture on the affected server "
    "during a busy period with the missing counter enabled."
)
_MISSING_MEMORY_CONTEXT = (
    "Confirm the physical RAM. Include Memory Commit Limit and Paging File % Usage Peak."
)
# The capture holds the page file counters and only the RAM figure is missing
# or does not fit. A new capture would not help (approved 12-17-2026).
_MEMORY_RAM_ACTION = (
    "Confirm the physical RAM of this server. Page file use can then be checked "
    "from this capture. No new capture is needed."
)
# Advisory reasons written by get_perfmon_charts.py.
_ADVISORY_BUSIEST_HOUR = "busiest_hour_over"
_ADVISORY_UNDER_FLOOR = "under_floor"
_ADVISORY_PACKET_ISOLATED = "packet_isolated"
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
        actions.extend(_NETWORK_ERROR_ACTIONS)
    if any(counter.endswith("_discarded") for counter in counters):
        actions.extend(_NETWORK_DISCARD_ACTIONS)
    return actions


def _ram_is_the_gap(section: dict) -> bool:
    """True when Memory Health has its counters and lacks only a usable RAM figure."""
    reasons = [
        str(counter.get("not_scored_reason") or "")
        for counter in section.get("counters_detail") or []
    ]
    return any(
        reason.startswith(("physical memory was not supplied", "the entered physical"))
        for reason in reasons
    )


def _is_low_vm_cpu(section: dict, status: str, reason: str) -> bool:
    """True when a virtual machine's CPU sits under the guide's range.

    A sidecar written before 12-17-2026 has no reason. Its only CPU warning
    was the low range, so the range floor decides for it.
    """
    if status != "Warning":
        return False
    if reason:
        return reason == _ADVISORY_UNDER_FLOOR
    return bool(section.get("range_floor"))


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
            if area == "Memory Health" and _ram_is_the_gap(item):
                actions[area] = [_MEMORY_RAM_ACTION]
                continue
            actions[area] = [_MISSING_COUNTER_ACTION]
            if area == "Memory Health":
                actions[area].append(_MISSING_MEMORY_CONTEXT)
            continue
        if status not in ACTIONABLE_STATUSES:
            continue
        reason = str(item.get("advisory_reason") or "")
        if area == "Network Health":
            if reason == _ADVISORY_PACKET_ISOLATED:
                actions[area] = list(_NETWORK_ISOLATED_ACTIONS)
                continue
            network_actions = _network_actions(item)
            if network_actions:
                actions[area] = network_actions
        elif area == "CPU Utilization" and _is_low_vm_cpu(item, status, reason):
            actions[area] = list(_LOW_VM_CPU_ACTIONS)
        else:
            standard_area = "Storage Latency" if area == "Disk Latency" else area
            if standard_area in _AREA_ACTIONS:
                actions[area] = list(_AREA_ACTIONS[standard_area])
                if reason == _ADVISORY_BUSIEST_HOUR:
                    actions[area].insert(0, _BUSIEST_HOUR_ACTION)
            if standard_area in ("Storage Latency", "Storage Queue Depth"):
                storage_actions.append(area)

    # Transfers/sec measures observed demand. Give the conditional capacity
    # check alongside a measured storage issue, never as its own breach.
    # The latency actions already include that check, so it is added only when
    # queue depth is the one storage issue.
    if storage_operations_recorded and storage_actions == ["Storage Queue Depth"]:
        actions["Storage Queue Depth"].extend(_AREA_ACTIONS["Storage Operations"])
    return actions
