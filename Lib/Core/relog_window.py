# Copyright (c) 2026 Duncan McCalla
# SPDX-License-Identifier: MIT
#
# Master Class Diagnostics Workbench
# See the LICENSE and NOTICE files in the project root for license text and attribution.

"""Interpret both timestamps in one Windows relog query with the same date order."""

from datetime import datetime


def _day_first() -> bool:
    # Windows formats the query for the account running relog. Python's
    # initial C locale need not match that account's short date setting.
    try:
        import winreg

        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER, r"Control Panel\International"
        ) as key:
            return str(winreg.QueryValueEx(key, "iDate")[0]) == "1"
    except (ImportError, OSError):
        return False


def parse_relog_window(begin: str, end: str) -> tuple[datetime | None, datetime | None]:
    values = (begin.strip(), end.strip())
    orders = ("%m-%d-%Y", "%d-%m-%Y")
    if _day_first():
        orders = orders[::-1]

    def parse(raw: str, order: str) -> datetime | None:
        if not raw:
            return None
        for date in (order, order.replace("-", "/"), "%Y-%m-%d"):
            for clock in ("%H:%M:%S", "%I:%M:%S %p"):
                try:
                    return datetime.strptime(raw, f"{date} {clock}")
                except ValueError:
                    continue
        return None

    # An unambiguous end date can resolve an ambiguous start across midnight.
    for order in orders:
        start, stop = (parse(value, order) for value in values)
        if (start or not values[0]) and (stop or not values[1]):
            return start, stop
    return None, None
