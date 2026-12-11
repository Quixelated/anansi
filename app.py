#!/usr/bin/env python3
"""anansi: a local-only media catalog, hierarchical tagger, and organizer.

This file is the lightweight CLI entrypoint (`python app.py` / `run_windows.bat`).
Core domain logic is organized into focused, single-responsibility modules under
`anansi_core/` (Feature F-22) for maintainability and collaboration.

The application uses only Python's standard library, binds strictly to
`127.0.0.1`, stores all catalog metadata in `data/anansi.sqlite3`, and never
communicates with any external service or device.
"""

from __future__ import annotations

import argparse
import platform
import threading
import webbrowser
from http.server import ThreadingHTTPServer
from pathlib import Path

from anansi_core import config
from anansi_core.config import configure_data_dir, configure_tracker_path, resolve_mime_type
from anansi_core.db import connect_db, db_session, get_stats, initialize_database
from anansi_core.environment import load_startup_environment_config
from anansi_core.duplicates import find_duplicate_groups, resolve_duplicate_group
from anansi_core.http_server import AnansiHandler, AnansiThreadingHTTPServer, MediaTaggerHandler
from anansi_core.metadata_writer import (
    build_xmp_packet,
    embed_xmp_in_jpeg_bytes,
    embed_xmp_in_png_bytes,
    write_media_file_metadata,
)
from anansi_core.recycle import (
    bulk_recycle_media,
    permanently_delete_recycled_media,
    restore_media_from_recycle_bin,
    send_media_to_recycle_bin,
)
from anansi_core.renamer import (
    build_tagged_filename,
    compute_media_rename_plan,
    execute_media_rename,
    validate_candidate_filename,
)
from anansi_core.scanner import local_storage_check, start_scan

__all__ = [
    "AnansiHandler",
    "AnansiThreadingHTTPServer",
    "MediaTaggerHandler",
    "build_tagged_filename",
    "build_xmp_packet",
    "bulk_recycle_media",
    "compute_media_rename_plan",
    "config",
    "configure_data_dir",
    "connect_db",
    "db_session",
    "embed_xmp_in_jpeg_bytes",
    "embed_xmp_in_png_bytes",
    "execute_media_rename",
    "find_duplicate_groups",
    "get_stats",
    "initialize_database",
    "local_storage_check",
    "main",
    "permanently_delete_recycled_media",
    "resolve_duplicate_group",
    "resolve_mime_type",
    "restore_media_from_recycle_bin",
    "send_media_to_recycle_bin",
    "start_scan",
    "validate_candidate_filename",
    "write_media_file_metadata",
]


def main() -> None:
    """Parse local CLI flags, initialize SQLite, and start the loopback server."""
    parser = argparse.ArgumentParser(description="Run the local anansi application.")
    parser.add_argument(
        "--port", type=int, default=8765, help="Local web server port (default: 8765)."
    )
    parser.add_argument(
        "--no-browser", action="store_true", help="Do not open a browser automatically."
    )
    parser.add_argument(
        "--profile-startup", action="store_true", help="Print detailed millisecond startup phase timings."
    )
    args = parser.parse_args()

    if not 1 <= args.port <= 65535:
        parser.error("--port must be between 1 and 65535")

    app_location_warning = local_storage_check(Path(config.APP_DIR))
    if app_location_warning:
        parser.error(
            "The application folder must be on local storage. " + app_location_warning
        )

    import time as _time
    from anansi_core.db_importer import run_deferred_startup_auto_import_async
    from anansi_core.startup_profiler import mark_server_phase, mark_server_ready, trace_log_path

    _t_env = _time.perf_counter()
    load_startup_environment_config()
    mark_server_phase("env_config_ms", (_time.perf_counter() - _t_env) * 1000.0)

    _t_db = _time.perf_counter()
    initialize_database(defer_auto_import=True)
    mark_server_phase("db_init_ms", (_time.perf_counter() - _t_db) * 1000.0)

    _t_bind = _time.perf_counter()
    server = None
    _bind_deadline = _time.monotonic() + 7.5
    while True:
        try:
            server = AnansiThreadingHTTPServer(("127.0.0.1", args.port), AnansiHandler)
            break
        except OSError as bind_exc:
            import errno as _errno
            is_addr_in_use = (
                getattr(bind_exc, "errno", None) == getattr(_errno, "EADDRINUSE", 98)
                or getattr(bind_exc, "winerror", None) in {10048, 10013}
            )
            if is_addr_in_use and _time.monotonic() < _bind_deadline:
                _time.sleep(0.12)
                continue
            raise
    mark_server_phase("http_bind_ms", (_time.perf_counter() - _t_bind) * 1000.0)
    ready_ms = mark_server_ready(print_console=bool(args.profile_startup))
    run_deferred_startup_auto_import_async()

    url = f"http://127.0.0.1:{args.port}/"

    print("\nanansi is running locally.")
    print(f"Python version: {platform.python_version()}")
    print(f"Open: {url} (ready in {ready_ms:.0f} ms)")
    print(f"Database: {config.DB_PATH}")
    print(f"Startup trace: {trace_log_path()}")
    print("Network access: loopback only (127.0.0.1). No cloud services are used.")
    print("Press Ctrl+C in this window to stop the application.\n")

    if not args.no_browser:
        threading.Timer(0.12, lambda: webbrowser.open(url)).start()

    try:
        server.serve_forever(poll_interval=0.5)
    except KeyboardInterrupt:
        print("\nShutting down anansi...")
    finally:
        server.shutdown()
        server.server_close()


if __name__ == "__main__":
    main()
