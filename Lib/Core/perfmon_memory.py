# Copyright (c) 2026 Duncan McCalla
# SPDX-License-Identifier: MIT

"""Estimate a Windows host's physical memory from raw counters in a BLG."""

import ctypes
import sys
from ctypes import wintypes
from pathlib import Path

_PDH_MORE_DATA = 0x800007D2
_RAW_FRACTION = 0x20020400
_LARGE_RAW_COUNT = 0x00010100
_VALID_COUNTER_STATUS = (0, 1)
_PAGE_BYTES = 4096  # Windows base page size on supported host architectures.
_GIB_BYTES = 1024**3
_SAMPLES_TO_READ = 8


class _RawCounter(ctypes.Structure):
    _fields_ = [
        ("status", wintypes.DWORD),
        ("timestamp", wintypes.FILETIME),
        ("first", ctypes.c_longlong),
        ("second", ctypes.c_longlong),
        ("multi_count", wintypes.DWORD),
    ]

    @property
    def stamp(self) -> tuple[int, int]:
        return self.timestamp.dwHighDateTime, self.timestamp.dwLowDateTime


def _pdh():
    api = ctypes.WinDLL("pdh.dll")
    handle = wintypes.HANDLE
    dword_ptr = ctypes.POINTER(wintypes.DWORD)
    signatures = {
        "PdhEnumMachinesW": (wintypes.LPCWSTR, wintypes.LPWSTR, dword_ptr),
        "PdhOpenQueryW": (wintypes.LPCWSTR, ctypes.c_size_t, ctypes.POINTER(handle)),
        "PdhAddCounterW": (
            handle,
            wintypes.LPCWSTR,
            ctypes.c_size_t,
            ctypes.POINTER(handle),
        ),
        "PdhCollectQueryData": (handle,),
        "PdhGetRawCounterValue": (handle, dword_ptr, ctypes.POINTER(_RawCounter)),
        "PdhCloseQuery": (handle,),
    }
    for name, args in signatures.items():
        function = getattr(api, name)
        function.argtypes = args
        function.restype = wintypes.DWORD
    return api


def _single_host(api, source: str) -> str | None:
    length = wintypes.DWORD()
    if api.PdhEnumMachinesW(source, None, ctypes.byref(length)) != _PDH_MORE_DATA:
        return None
    names = ctypes.create_unicode_buffer(length.value)
    if api.PdhEnumMachinesW(source, names, ctypes.byref(length)) != 0:
        return None
    hosts = [name for name in names[: length.value].split("\0") if name]
    return hosts[0] if len(hosts) == 1 else None


def _read_counter(api, counter, expected_type: int) -> _RawCounter | None:
    kind = wintypes.DWORD()
    row = _RawCounter()
    if api.PdhGetRawCounterValue(counter, ctypes.byref(kind), ctypes.byref(row)):
        return None
    if kind.value == expected_type and row.status in _VALID_COUNTER_STATUS:
        return row
    return None


def _read_memory_gb(api, query, host: str) -> int:
    commit_counter = wintypes.HANDLE()
    if api.PdhAddCounterW(
        query, host + r"\Memory\Commit Limit", 0, ctypes.byref(commit_counter)
    ):
        return 0

    page_counter = wintypes.HANDLE()
    page_path = host + r"\Paging File(_Total)\% Usage"
    for candidate in (page_path, page_path + " Peak"):
        if not api.PdhAddCounterW(query, candidate, 0, ctypes.byref(page_counter)):
            break
    else:
        return 0

    readings: dict[tuple[int, int], int] = {}
    for _ in range(_SAMPLES_TO_READ):
        if api.PdhCollectQueryData(query):
            break
        commit = _read_counter(api, commit_counter, _LARGE_RAW_COUNT)
        page = _read_counter(api, page_counter, _RAW_FRACTION)
        if (
            commit is None
            or page is None
            or page.second <= 0
            or commit.stamp != page.stamp
        ):
            continue

        # The raw paging fraction's denominator is the page-file capacity in
        # pages. Commit Limit includes both physical memory and that capacity.
        memory_bytes = commit.first - page.second * _PAGE_BYTES
        if memory_bytes > 0:
            readings[commit.stamp] = round(memory_bytes / _GIB_BYTES)

    estimates = set(readings.values())
    return estimates.pop() if len(readings) >= 2 and len(estimates) == 1 else 0


def detect_memory_gb_from_blg(blg_path: Path | str) -> int:
    """Return a whole-GB estimate when two or more matched samples agree."""
    if sys.platform != "win32":
        return 0
    path = Path(blg_path)
    try:
        if path.suffix.lower() != ".blg" or not path.is_file():
            return 0
        api = _pdh()
        source = str(path.resolve())
        host = _single_host(api, source)
        if not host:
            return 0
        query = wintypes.HANDLE()
        if api.PdhOpenQueryW(source, 0, ctypes.byref(query)):
            return 0
        try:
            return _read_memory_gb(api, query, host)
        finally:
            api.PdhCloseQuery(query)
    except OSError:
        return 0
