"""Local storage / network-mount validator and background directory scanner."""

from __future__ import annotations

import os
import platform
import sqlite3
import subprocess
import threading
import traceback
from pathlib import Path
from typing import Any

from . import config
from .db import connect_db, db_session, set_setting, utc_now

SCAN_LOCK = threading.Lock()
SCAN_STATE: dict[str, Any] = {
    "running": False,
    "root": "",
    "catalog_id": None,
    "catalog_name": "",
    "visited": 0,
    "indexed": 0,
    "started_at": None,
    "finished_at": None,
    "error": None,
    "warnings": [],
}


def extract_file_location_metadata(resolved_file: Path, stat: os.stat_result) -> tuple[int, str, str]:
    """Return `(ctime_ns, directory_path, immediate_parent_folder_name)` for a local file (US-34.2)."""
    birth_ns = getattr(stat, "st_birthtime_ns", None)
    if birth_ns is None:
        birth_sec = getattr(stat, "st_birthtime", None)
        if isinstance(birth_sec, (int, float)) and birth_sec > 0:
            birth_ns = int(birth_sec * 1_000_000_000)
    if birth_ns is not None and birth_ns > 0:
        ctime_ns = int(birth_ns)
    elif os.name == "nt":
        ctime_ns = int(stat.st_ctime_ns)
    else:
        ctime_ns = int(min(stat.st_ctime_ns, stat.st_mtime_ns))

    parent_dir = resolved_file.parent
    return ctime_ns, str(parent_dir), parent_dir.name


def local_storage_check(root: Path) -> str | None:
    """Return a rejection reason when `root` appears to live on network/remote storage."""
    root_text = str(root)

    if os.name == "nt":
        if root_text.startswith(("\\\\", "//")):
            return "Network/UNC paths are not supported. Choose a folder on a local disk."
        drive, _ = os.path.splitdrive(root_text)
        if drive:
            try:
                import ctypes
                drive_root = drive + "\\"
                drive_type = ctypes.windll.kernel32.GetDriveTypeW(drive_root)
                if drive_type == 4:
                    return "This folder is on a mapped network drive. Choose a local disk instead."
            except Exception:
                pass
        return None

    network_types = {
        "nfs", "nfs4", "cifs", "smbfs", "smb3", "afpfs", "webdav",
        "davfs", "sshfs", "9p", "ceph", "glusterfs", "afs", "virtiofs",
    }

    mountinfo = Path("/proc/self/mountinfo")
    if mountinfo.exists():
        candidates: list[tuple[int, str, str]] = []
        try:
            for line in mountinfo.read_text(encoding="utf-8", errors="replace").splitlines():
                before, separator, after = line.partition(" - ")
                if not separator:
                    continue
                fields_before = before.split()
                fields_after = after.split()
                if len(fields_before) < 5 or not fields_after:
                    continue
                mount_point = (
                    fields_before[4]
                    .replace("\\040", " ")
                    .replace("\\011", "\t")
                    .replace("\\134", "\\")
                )
                try:
                    root.relative_to(Path(mount_point))
                except ValueError:
                    continue
                candidates.append((len(mount_point), mount_point, fields_after[0].lower()))
        except OSError:
            candidates = []

        if candidates:
            _, mount_point, filesystem = max(candidates, key=lambda item: item[0])
            if filesystem in network_types or filesystem.startswith("fuse."):
                return (
                    f"This folder appears to be on a network or virtual filesystem "
                    f"({filesystem} at {mount_point}). Choose a local disk instead."
                )

    if platform.system() == "Darwin":
        try:
            result = subprocess.run(
                ["/sbin/mount"], capture_output=True, text=True, timeout=3, check=False
            )
            resolved_root = str(root)
            for line in result.stdout.splitlines():
                if " on " not in line or " (" not in line:
                    continue
                _, tail = line.split(" on ", 1)
                mount_point, details = tail.split(" (", 1)
                try:
                    Path(resolved_root).relative_to(Path(mount_point))
                except ValueError:
                    continue
                filesystem = details.split(",", 1)[0].rstrip(") ").lower()
                if filesystem in network_types or filesystem.startswith("fuse"):
                    return (
                        f"This folder appears to be on a network or virtual filesystem "
                        f"({filesystem}). Choose a local disk instead."
                    )
        except (OSError, subprocess.SubprocessError):
            pass

    return None


def _scan_single_root_into_conn(
    conn: sqlite3.Connection,
    root: Path,
    catalog_id: int | None,
    warnings: list[str],
    counters: dict[str, int],
) -> None:
    """Walk one local `root` directory and upsert discovered media into `conn`."""
    root_display = str(root)
    root_key = os.path.normcase(root_display)
    batch_size = 100

    if catalog_id is not None:
        conn.execute(
            "UPDATE media SET missing = 1 WHERE (catalog_id = ? OR root_key = ?) AND recycled = 0",
            (catalog_id, root_key),
        )
    else:
        conn.execute("UPDATE media SET missing = 1 WHERE root_key = ? AND recycled = 0", (root_key,))
    conn.commit()

    def on_walk_error(error: OSError) -> None:
        if len(warnings) < 20:
            warnings.append(f"Could not read {error.filename or 'a folder'}: {error.strerror}")

    from .environment import get_excluded_environment_dirs_for_scan_root
    excluded_env_dir_keys = get_excluded_environment_dirs_for_scan_root(root)

    def _is_excluded_env_path_key(cand_key: str) -> bool:
        for ex_key in excluded_env_dir_keys:
            if cand_key == ex_key or cand_key.startswith(ex_key + os.sep):
                return True
        return False

    try:
        root_device = root.stat().st_dev
    except OSError:
        root_device = None

    for current_dir, directory_names, filenames in os.walk(
        root, topdown=True, followlinks=False, onerror=on_walk_error
    ):
        cur_dir_key = os.path.normcase(str(Path(current_dir).resolve(strict=False)))
        if excluded_env_dir_keys and _is_excluded_env_path_key(cur_dir_key):
            directory_names[:] = []
            continue

        permitted_directories = []
        for name in directory_names:
            if name == config.RECYCLE_DIR_NAME:
                continue
            directory_path = Path(current_dir) / name
            try:
                if directory_path.is_symlink() or os.path.ismount(str(directory_path)):
                    continue
                dir_norm_key = os.path.normcase(str(directory_path.resolve(strict=False)))
                if excluded_env_dir_keys and _is_excluded_env_path_key(dir_norm_key):
                    continue
                if root_device is not None and directory_path.stat().st_dev != root_device:
                    continue
                permitted_directories.append(name)
            except OSError as exc:
                if len(warnings) < 20:
                    warnings.append(f"Skipped folder {directory_path}: {exc}")
        directory_names[:] = permitted_directories

        for filename in filenames:
            file_path = Path(current_dir) / filename
            try:
                if file_path.is_symlink():
                    continue
                suffix = file_path.suffix.lower()
                if suffix not in config.ALL_MEDIA_EXTENSIONS:
                    continue

                stat = file_path.stat()
                resolved_file = file_path.resolve(strict=True)
                absolute_path = str(resolved_file)
                path_key = os.path.normcase(absolute_path)
                if excluded_env_dir_keys and _is_excluded_env_path_key(path_key):
                    continue
                extension = suffix
                media_type = "video" if suffix in config.VIDEO_EXTENSIONS else "image"
                ctime_ns, dir_path_str, immediate_parent = extract_file_location_metadata(
                    resolved_file, stat
                )
                now = utc_now()

                conn.execute(
                    """
                    INSERT INTO media(
                        path, path_key, root_path, root_key, catalog_id, filename,
                        original_filename, original_path, display_name, extension, media_type,
                        size_bytes, mtime_ns, ctime_ns, directory_path, parent_folder,
                        missing, first_seen_at, last_seen_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?)
                    ON CONFLICT(path_key) DO UPDATE SET
                        path = excluded.path,
                        root_path = excluded.root_path,
                        root_key = excluded.root_key,
                        catalog_id = COALESCE(excluded.catalog_id, media.catalog_id),
                        filename = excluded.filename,
                        extension = excluded.extension,
                        media_type = excluded.media_type,
                        size_bytes = excluded.size_bytes,
                        mtime_ns = excluded.mtime_ns,
                        ctime_ns = CASE WHEN media.ctime_ns > 0 THEN media.ctime_ns ELSE excluded.ctime_ns END,
                        directory_path = excluded.directory_path,
                        parent_folder = excluded.parent_folder,
                        missing = 0,
                        last_seen_at = excluded.last_seen_at
                    """,
                    (
                        absolute_path, path_key, root_display, root_key, catalog_id,
                        filename, filename, absolute_path, filename, extension, media_type,
                        stat.st_size, stat.st_mtime_ns, ctime_ns, dir_path_str, immediate_parent,
                        now, now,
                    ),
                )
                counters["indexed"] += 1
                if counters["indexed"] % batch_size == 0:
                    conn.commit()
            except (OSError, PermissionError) as exc:
                if len(warnings) < 20:
                    warnings.append(f"Skipped {file_path}: {exc}")
            finally:
                counters["visited"] += 1
                if counters["visited"] % 100 == 0:
                    with SCAN_LOCK:
                        SCAN_STATE["visited"] = counters["visited"]
                        SCAN_STATE["indexed"] = counters["indexed"]
                        SCAN_STATE["warnings"] = warnings[-20:]

    if catalog_id is not None:
        conn.execute(
            "UPDATE catalogs SET last_scanned_at = ?, updated_at = ? WHERE id = ?",
            (utc_now(), utc_now(), catalog_id),
        )
    conn.commit()


def scan_worker(targets: list[tuple[Path, int | None]]) -> None:
    """Walk one or more `(root, catalog_id)` targets recursively and upsert media into SQLite."""
    counters = {"visited": 0, "indexed": 0}
    warnings: list[str] = []
    conn: sqlite3.Connection | None = None

    try:
        conn = connect_db()
        for root, catalog_id in targets:
            with SCAN_LOCK:
                SCAN_STATE["root"] = str(root)
                SCAN_STATE["catalog_id"] = catalog_id
            _scan_single_root_into_conn(conn, root, catalog_id, warnings, counters)
    except Exception as exc:
        if conn is not None:
            conn.rollback()
        with SCAN_LOCK:
            SCAN_STATE["error"] = f"{type(exc).__name__}: {exc}"
        traceback.print_exc()
    finally:
        if conn is not None:
            conn.close()
        finished = utc_now()
        with SCAN_LOCK:
            SCAN_STATE.update(
                {
                    "running": False,
                    "visited": counters["visited"],
                    "indexed": counters["indexed"],
                    "finished_at": finished,
                    "warnings": warnings[-20:],
                }
            )


def start_scan(root_text: str = "", catalog_id: int | None = None) -> tuple[bool, str]:
    """Validate a requested root directory (or catalog) and launch its background scan thread."""
    with SCAN_LOCK:
        if SCAN_STATE["running"]:
            return False, "A scan is already running."

    from .catalogs import ensure_catalog_for_root

    cat_name = ""
    if catalog_id is not None and not root_text.strip():
        with db_session() as conn:
            crow = conn.execute("SELECT id, name, root_path FROM catalogs WHERE id = ?", (catalog_id,)).fetchone()
            if not crow:
                return False, f"Catalog #{catalog_id} was not found."
            root_text = str(crow["root_path"])
            cat_name = str(crow["name"])

    if not root_text.strip():
        return False, "Enter a directory path first."

    try:
        root = Path(root_text).expanduser().resolve(strict=True)
    except (OSError, RuntimeError) as exc:
        return False, f"The directory could not be opened: {exc}"

    if not root.is_dir():
        return False, "The selected path is not a directory."

    network_warning = local_storage_check(root)
    if network_warning:
        return False, network_warning

    with db_session() as conn:
        set_setting(conn, "library_root", str(root))
        if catalog_id is None:
            cat_obj = ensure_catalog_for_root(conn, str(root))
            catalog_id = int(cat_obj["id"])
            cat_name = str(cat_obj["name"])
        elif not cat_name:
            crow = conn.execute("SELECT name FROM catalogs WHERE id = ?", (catalog_id,)).fetchone()
            cat_name = str(crow["name"]) if crow else ""

    with SCAN_LOCK:
        SCAN_STATE.update(
            {
                "running": True,
                "root": str(root),
                "catalog_id": catalog_id,
                "catalog_name": cat_name,
                "visited": 0,
                "indexed": 0,
                "started_at": utc_now(),
                "finished_at": None,
                "error": None,
                "warnings": [],
            }
        )

    thread = threading.Thread(target=scan_worker, args=([(root, catalog_id)],), daemon=True)
    thread.start()
    return True, f"Scan started for catalog “{cat_name}”." if cat_name else "Scan started."


def start_scan_all_catalogs() -> tuple[bool, str]:
    """Queue a background scan across all configured local Catalogs sequentially (US-25.3)."""
    with SCAN_LOCK:
        if SCAN_STATE["running"]:
            return False, "A scan is already running."

    with db_session() as conn:
        rows = conn.execute(
            "SELECT id, name, root_path FROM catalogs ORDER BY name COLLATE NOCASE ASC, id ASC"
        ).fetchall()

    if not rows:
        return False, "No catalogs are configured yet. Create a catalog first."

    targets: list[tuple[Path, int | None]] = []
    for r in rows:
        try:
            p = Path(str(r["root_path"])).expanduser().resolve(strict=True)
            if p.is_dir() and local_storage_check(p) is None:
                targets.append((p, int(r["id"])))
        except (OSError, RuntimeError):
            continue

    if not targets:
        return False, "None of the configured catalog folders are currently accessible on local disk."

    with SCAN_LOCK:
        SCAN_STATE.update(
            {
                "running": True,
                "root": str(targets[0][0]),
                "catalog_id": targets[0][1],
                "catalog_name": f"All Catalogs ({len(targets)})",
                "visited": 0,
                "indexed": 0,
                "started_at": utc_now(),
                "finished_at": None,
                "error": None,
                "warnings": [],
            }
        )

    thread = threading.Thread(target=scan_worker, args=(targets,), daemon=True)
    thread.start()
    return True, f"Scanning {len(targets)} catalog(s)…"
