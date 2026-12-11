"""Lightweight local startup & webpage first-paint trace profiler (Bug B-009).

Captures server launch phases (`env_config`, `db_init`, `http_bind`), initial boot
API request latencies, and browser Navigation/Boot milestones (`POST /api/diagnostics/client-boot`),
persisting a compact rolling log in `<DATA_DIR>/startup_trace.log` (`CS-02` 100% local)
so slow-launch bottlenecks on any machine can be inspected in `⚙ Config` or copied in 1 click.
"""

from __future__ import annotations

import json
import os
import platform
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from . import config

_PROF_LOCK = threading.Lock()
_PROCESS_T0 = time.perf_counter()

_SERVER_BOOT: dict[str, Any] = {
    "boot_utc": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
    "python_version": platform.python_version(),
    "platform": platform.platform(),
    "pid": os.getpid(),
    "phases_ms": {},
    "total_server_ready_ms": None,
    "first_requests_ms": [],
    "latest_client_boot": None,
}


def mark_server_phase(phase_name: str, elapsed_ms: float, extra: dict[str, Any] | None = None) -> None:
    """Record one server startup phase duration in milliseconds."""
    with _PROF_LOCK:
        _SERVER_BOOT["phases_ms"][phase_name] = round(float(elapsed_ms), 2)
        if extra:
            for k, v in extra.items():
                _SERVER_BOOT[k] = v


def mark_server_ready(*, print_console: bool = False) -> float:
    """Finalize server-ready elapsed time from process start and write initial trace entry."""
    total_ms = round((time.perf_counter() - _PROCESS_T0) * 1000.0, 2)
    with _PROF_LOCK:
        _SERVER_BOOT["total_server_ready_ms"] = total_ms
        snap = dict(_SERVER_BOOT)
    _append_trace_log_entry("server_ready", snap)
    if print_console:
        phases_str = ", ".join(f"{k}={v:.1f}ms" for k, v in snap["phases_ms"].items())
        print(f"[startup-trace] Server ready in {total_ms:.1f}ms ({phases_str}) -> {trace_log_path()}")
    return total_ms


def record_boot_api_timing(path: str, elapsed_ms: float, status_code: int = 200) -> None:
    """Capture the first 25 HTTP requests after server boot to diagnose initial page-load latency."""
    with _PROF_LOCK:
        reqs = _SERVER_BOOT["first_requests_ms"]
        if len(reqs) >= 25:
            return
        reqs.append(
            {
                "path": path,
                "ms": round(float(elapsed_ms), 2),
                "status": int(status_code),
                "since_start_ms": round((time.perf_counter() - _PROCESS_T0) * 1000.0, 1),
            }
        )


def record_client_boot_trace(payload: dict[str, Any]) -> dict[str, Any]:
    """Store browser webpage load timing trace and append to `startup_trace.log`."""
    clean = {
        "recorded_at": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
        "phases_ms": {
            str(k): round(float(v), 2)
            for k, v in (payload.get("phases_ms") or {}).items()
            if isinstance(v, (int, float))
        },
        "total_client_boot_ms": round(float(payload.get("total_client_boot_ms") or 0.0), 2),
        "initial_view": str(payload.get("initial_view") or "assign")[:32],
        "queue_items": int(payload.get("queue_items") or 0),
        "tags_count": int(payload.get("tags_count") or 0),
        "user_agent": str(payload.get("user_agent") or "")[:180],
    }
    with _PROF_LOCK:
        _SERVER_BOOT["latest_client_boot"] = clean
        full_snap = get_startup_diagnostics_unlocked()
    _append_trace_log_entry("client_boot_complete", full_snap)
    return full_snap


def trace_log_path() -> Path:
    return Path(config.DATA_DIR) / "startup_trace.log"


def _append_trace_log_entry(event: str, data: dict[str, Any]) -> None:
    try:
        lpath = trace_log_path()
        lpath.parent.mkdir(parents=True, exist_ok=True)
        entry = {
            "event": event,
            "timestamp": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
            **data,
        }
        line = json.dumps(entry, ensure_ascii=False) + "\n"
        if lpath.is_file() and lpath.stat().st_size > 128 * 1024:
            tail_lines = lpath.read_text(encoding="utf-8", errors="replace").splitlines()[-40:]
            lpath.write_text("\n".join(tail_lines) + "\n" + line, encoding="utf-8")
        else:
            with lpath.open("a", encoding="utf-8") as fh:
                fh.write(line)
    except OSError:
        pass


def get_startup_diagnostics_unlocked() -> dict[str, Any]:
    lpath = trace_log_path()
    recent_lines: list[str] = []
    if lpath.is_file():
        try:
            recent_lines = lpath.read_text(encoding="utf-8", errors="replace").splitlines()[-8:]
        except OSError:
            recent_lines = []
    return {
        "trace_log_file": str(lpath),
        "server_boot": {
            "boot_utc": _SERVER_BOOT["boot_utc"],
            "python_version": _SERVER_BOOT["python_version"],
            "platform": _SERVER_BOOT["platform"],
            "phases_ms": dict(_SERVER_BOOT["phases_ms"]),
            "total_server_ready_ms": _SERVER_BOOT["total_server_ready_ms"],
            "first_requests_ms": list(_SERVER_BOOT["first_requests_ms"]),
        },
        "latest_client_boot": _SERVER_BOOT["latest_client_boot"],
        "recent_log_entries": recent_lines,
    }


def get_startup_diagnostics() -> dict[str, Any]:
    """Return thread-safe snapshot of server startup + client webpage boot trace."""
    with _PROF_LOCK:
        return get_startup_diagnostics_unlocked()
