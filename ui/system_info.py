"""Local machine and application diagnostics shown by Sidebar → PC Information."""

from __future__ import annotations

import ctypes
import os
import platform
import shutil
import sys
from typing import TYPE_CHECKING

from PySide6.QtCore import qVersion

from repopilot.config import APP_NAME, DATA_DIR
from repopilot.db import SCHEMA_VERSION

if TYPE_CHECKING:  # pragma: no cover - typing only
    from .context import AppContext


def _memory_summary() -> str:
    """Report physical memory without adding third-party dependencies."""

    if sys.platform == "win32":
        try:

            class MemoryStatus(ctypes.Structure):
                _fields_ = [
                    ("dwLength", ctypes.c_ulong),
                    ("dwMemoryLoad", ctypes.c_ulong),
                    ("ullTotalPhys", ctypes.c_ulonglong),
                    ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong),
                    ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong),
                    ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
                ]

            status = MemoryStatus()
            status.dwLength = ctypes.sizeof(MemoryStatus)
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status))
            total = status.ullTotalPhys / (1024**3)
            available = status.ullAvailPhys / (1024**3)
            return f"{total:.1f} GB total · {available:.1f} GB available"
        except Exception:
            return "Not available on this system"

    try:
        values: dict[str, int] = {}
        with open("/proc/meminfo", encoding="utf-8") as handle:
            for line in handle:
                key, _, remainder = line.partition(":")
                if key in {"MemTotal", "MemAvailable"}:
                    values[key] = int(remainder.strip().split()[0])
        total = values["MemTotal"] / (1024**2)
        available = values.get("MemAvailable", 0) / (1024**2)
        return f"{total:.1f} GB total · {available:.1f} GB available"
    except Exception:
        return "Not available on this system"


def format_system_info(rows: list[tuple[str, str]]) -> str:
    width = max((len(label) for label, _ in rows), default=0)
    return "\n".join(f"{label:<{width}}  {value}" for label, value in rows)


def gather_system_info(ctx: "AppContext") -> list[tuple[str, str]]:
    """Collect facts directly from the local machine and current database."""

    providers = ctx.db.list_providers()
    conversations = ctx.db.list_conversations()
    try:
        usage = shutil.disk_usage(DATA_DIR)
        disk = f"{usage.free / (1024**3):.1f} GB free of {usage.total / (1024**3):.1f} GB"
    except OSError:
        disk = "Not available"

    return [
        ("Application", APP_NAME),
        ("Operating system", platform.platform()),
        ("Computer", platform.node() or "Unknown"),
        ("Architecture", platform.machine() or "Unknown"),
        ("Processor", platform.processor() or "Not reported"),
        ("CPU cores", str(os.cpu_count() or 1)),
        ("Memory", _memory_summary()),
        ("Local disk", disk),
        ("Python", platform.python_version()),
        ("Qt runtime", qVersion()),
        ("Data folder", str(DATA_DIR)),
        ("Database schema", f"version {SCHEMA_VERSION}"),
        ("Secret storage", ctx.secret_backend()),
        ("Providers", f"{sum(1 for item in providers if item.get('enabled'))} enabled of {len(providers)}"),
        ("Conversations", str(len(conversations))),
        ("MCP integration", "Enabled" if ctx.setting("mcp_enabled", "0") == "1" else "Disabled"),
    ]
