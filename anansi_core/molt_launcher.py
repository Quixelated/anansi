"""Molt — Anansi New Version Launcher, App-Folder Data Pre-Loader & Process Handoff (Epic E-01: F-82, F-83, F-84).

Brand Identity (`F-82` — `Molt`):
  Spiders grow from instar to instar by *molting* (ecdysis)—shedding an outgrown
  shell while carrying their living memory and silk-spinning craft forward.

Capabilities:
  1. Local Version Discovery & Staging (`F-83`):
     Scans local candidate folders (`Downloads`, `Desktop`, sibling/parent version
     directories, `data/import/molt/`, and optional user-specified search directories)
     for `anansi*.zip` archives and extracted `anansi*` folders, peeking version
     metadata (`vNN` archive number + `app_version`) without modifying files.
  2. App-Folder-Scoped Data Pre-Load & Zip-Slip-Protected Extraction (`F-84`):
     Finds and safely unzips the requested version archive, migrates ALL app-related
     data that is stored inside the current version's app folder (`anansi.sqlite3`
     via atomic `sqlite3.Connection.backup()`, tags, hierarchies, abbreviations,
     peer related tags, manual people-groups & `Rel-*` relationships, app-folder
     `thumbnails/`, `faces/`, `models/`, `exports/`, `backups/`, `recycle_bin/`, and
     smart `anansi_env.json` path remapping while leaving external shared folders in
     place), then launches the new version and cleanly exits the old server.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import threading
import time
import zipfile
from pathlib import Path
from typing import Any, Callable

from . import config
from .db import connect_db, initialize_database, utc_now
from .environment import ASSET_SPECS
from .scanner import local_storage_check
from .users import record_user_event

ZIP_MAGIC_PREFIXES = (b"PK\x03\x04", b"PK\x05\x06", b"PK\x07\x08")
VERSION_VNUM_RE = re.compile(r"(?:anansi[-_\s]*v|(?<!\d)v)(\d{1,4})(?!\d)", re.IGNORECASE)
APP_VERSION_PY_RE = re.compile(r'APP_VERSION\s*=\s*"([^"]+)"')
TRACKER_VER_RE = re.compile(r'"current_version"\s*:\s*"([^"]+)"')


def _norm_key(p: Path) -> str:
    return os.path.normcase(str(p.resolve(strict=False)))


def is_path_inside_app_folder(target_path: Path, app_folder: Path | None = None) -> bool:
    """Return True iff `target_path` lives inside `app_folder` (default `config.APP_DIR`)."""
    base = Path(app_folder or config.APP_DIR).resolve(strict=False)
    cand = Path(target_path).resolve(strict=False)
    b_key = _norm_key(base).rstrip("\\/")
    c_key = _norm_key(cand)
    return c_key == b_key or c_key.startswith(b_key + os.sep)


def _count_files_and_bytes(path: Path, max_files: int = 100_000) -> tuple[int, int]:
    """Return `(file_count, total_bytes)` for a file or directory without following symlinks."""
    try:
        if path.is_symlink():
            return 0, 0
        if path.is_file():
            return 1, int(path.stat().st_size)
        if not path.is_dir():
            return 0, 0
    except OSError:
        return 0, 0

    total_files = 0
    total_bytes = 0
    stack = [path]
    while stack and total_files < max_files:
        cur = stack.pop()
        try:
            with os.scandir(cur) as it:
                for entry in it:
                    if entry.is_symlink():
                        continue
                    if entry.is_dir(follow_symlinks=False):
                        stack.append(Path(entry.path))
                    elif entry.is_file(follow_symlinks=False):
                        if entry.name.startswith(".tmp_") or entry.name == "startup_trace.log":
                            continue
                        total_files += 1
                        try:
                            total_bytes += int(entry.stat(follow_symlinks=False).st_size)
                        except OSError:
                            pass
                        if total_files >= max_files:
                            break
        except OSError:
            continue
    return total_files, total_bytes


def _current_runtime_asset_paths() -> dict[str, Path]:
    return {
        "data_dir": Path(config.DATA_DIR).resolve(strict=False),
        "db_path": Path(config.DB_PATH).resolve(strict=False),
        "thumbnails_dir": Path(config.THUMBNAILS_DIR).resolve(strict=False),
        "face_crops_dir": Path(config.FACE_CROPS_DIR).resolve(strict=False),
        "models_dir": Path(config.MODELS_DIR).resolve(strict=False),
        "backups_dir": Path(config.BACKUPS_DIR).resolve(strict=False),
        "exports_dir": Path(config.EXPORTS_DIR).resolve(strict=False),
        "import_staging_dir": Path(config.IMPORT_STAGING_DIR).resolve(strict=False),
        "recycle_fallback_dir": Path(config.RECYCLE_FALLBACK_DIR).resolve(strict=False),
    }


def inspect_current_app_folder_assets(current_app_dir: Path | None = None) -> dict[str, Any]:
    """Summarize which runtime assets live inside `current_app_dir` vs. external custom folders (`F-84`)."""
    app_root = Path(current_app_dir or config.APP_DIR).resolve(strict=False)
    live_paths = _current_runtime_asset_paths()
    items: list[dict[str, Any]] = []
    in_app_bytes = 0
    in_app_files = 0

    for spec in ASSET_SPECS:
        key = spec["key"]
        if key in {"data_dir", "import_staging_dir"}:
            continue
        p = live_paths[key]
        in_app = is_path_inside_app_folder(p, app_root)
        # Avoid double-counting face_crops_dir when nested inside thumbnails_dir
        fcnt, fbytes = _count_files_and_bytes(p)
        rel_to_app = ""
        if in_app:
            try:
                rel_to_app = p.relative_to(app_root).as_posix()
            except ValueError:
                rel_to_app = p.name
            if not (key == "face_crops_dir" and is_path_inside_app_folder(p, live_paths["thumbnails_dir"])):
                in_app_files += fcnt
                in_app_bytes += fbytes
        items.append(
            {
                "key": key,
                "label": spec["label"],
                "path": str(p),
                "stored_in_app_folder": in_app,
                "relative_to_app": rel_to_app,
                "migration_action": "copy_to_new_app_folder" if in_app else "keep_external_path_linked",
                "file_count": fcnt,
                "size_bytes": fbytes,
            }
        )

    db_quick = {"media": 0, "tags": 0, "relationships": 0, "related_tag_links": 0, "people": 0}
    if live_paths["db_path"].is_file():
        conn: sqlite3.Connection | None = None
        try:
            conn = connect_db()
            db_quick["media"] = int(conn.execute("SELECT COUNT(*) AS n FROM media WHERE missing = 0 AND recycled = 0").fetchone()["n"])
            db_quick["tags"] = int(conn.execute("SELECT COUNT(*) AS n FROM tags WHERE COALESCE(is_system, 0) = 0").fetchone()["n"])
            db_quick["relationships"] = int(conn.execute("SELECT COUNT(*) AS n FROM relationship_definitions").fetchone()["n"])
            db_quick["related_tag_links"] = int(conn.execute("SELECT COUNT(*) AS n FROM tag_relations").fetchone()["n"])
            db_quick["people"] = int(conn.execute("SELECT COUNT(*) AS n FROM persons").fetchone()["n"])
        except Exception:
            pass
        finally:
            if conn is not None:
                conn.close()

    return {
        "current_app_dir": str(app_root),
        "current_app_version": config.get_app_version(),
        "current_build_label": _infer_build_label_from_app_dir(app_root),
        "default_extract_parent": str(_default_versions_parent_dir(app_root)),
        "assets": items,
        "in_app_total_files": in_app_files,
        "in_app_total_bytes": in_app_bytes,
        "db_counts": db_quick,
    }


def _infer_build_label_from_app_dir(app_root: Path) -> str:
    for probe_name in (app_root.name, app_root.parent.name):
        m = VERSION_VNUM_RE.search(probe_name)
        if m:
            return f"v{int(m.group(1))}"
    return f"v{config.get_app_version()}"


def _parse_build_number(text: str) -> int | None:
    m = VERSION_VNUM_RE.search(text or "")
    if m:
        return int(m.group(1))
    stripped = (text or "").strip().lstrip("vV")
    if stripped.isdigit():
        return int(stripped)
    return None


def _default_versions_parent_dir(app_root: Path | None = None) -> Path:
    """Return the clean sibling versions container (e.g. `<parent>` of `anansi-v56/anansi`)."""
    root = Path(app_root or config.APP_DIR).resolve(strict=False)
    parent = root.parent
    if root.name.lower() == "anansi" and "anansi" in parent.name.lower() and parent.parent.is_dir():
        return parent.parent
    return parent


def _molt_staging_dir() -> Path:
    return Path(config.IMPORT_STAGING_DIR).resolve(strict=False) / "molt"


def stage_uploaded_version_zip(raw_bytes: bytes, original_filename: str = "anansi-upgrade.zip") -> dict[str, Any]:
    """Validate and stage a browser-picked `.zip` version archive into `data/import/molt/` (`F-83`)."""
    if len(raw_bytes) < 64 or not raw_bytes.startswith(ZIP_MAGIC_PREFIXES):
        raise ValueError("Selected file is not a valid .zip archive.")

    safe_name = re.sub(r"[^A-Za-z0-9._-]+", "_", Path(original_filename or "anansi-upgrade.zip").name).strip("._")
    if not safe_name:
        safe_name = "anansi-upgrade.zip"
    if not safe_name.lower().endswith(".zip"):
        safe_name += ".zip"

    sdir = _molt_staging_dir()
    sdir.mkdir(parents=True, exist_ok=True)
    dest = (sdir / safe_name).resolve(strict=False)
    tmp = sdir / f".tmp_{os.getpid()}_{safe_name}"
    tmp.write_bytes(raw_bytes)
    tmp.replace(dest)

    info = inspect_zip_candidate(dest, source_label="staged_upload")
    if info is None:
        try:
            dest.unlink()
        except OSError:
            pass
        raise ValueError("Selected .zip archive does not contain an anansi application (`app.py`).")
    return info


def inspect_zip_candidate(zip_path: Path, *, source_label: str = "") -> dict[str, Any] | None:
    """Inspect a local `.zip` archive without extracting; return metadata if it contains `anansi`."""
    try:
        if not zip_path.is_file() or zip_path.is_symlink():
            return None
        resolved = zip_path.resolve(strict=True)
        if local_storage_check(resolved.parent) is not None:
            return None
        stat = resolved.stat()
        with zipfile.ZipFile(resolved, "r") as zf:
            names = zf.namelist()
            app_entry = None
            prefix = ""
            if "anansi/app.py" in names:
                app_entry = "anansi/app.py"
                prefix = "anansi/"
            elif "app.py" in names:
                app_entry = "app.py"
                prefix = ""
            else:
                for nm in names:
                    if nm.endswith("/app.py") and nm.count("/") <= 2:
                        app_entry = nm
                        prefix = nm[: -len("app.py")]
                        break
            if not app_entry:
                return None

            app_ver = ""
            cfg_member = f"{prefix}anansi_core/config.py"
            if cfg_member in names:
                raw_cfg = zf.read(cfg_member)[:12_000].decode("utf-8", errors="replace")
                m_cfg = APP_VERSION_PY_RE.search(raw_cfg)
                if m_cfg:
                    app_ver = m_cfg.group(1).strip()

            trk_member = f"{prefix}project_tracker.json"
            if trk_member in names:
                with zf.open(trk_member, "r") as tfh:
                    head_trk = tfh.read(2048).decode("utf-8", errors="replace")
                m_trk = TRACKER_VER_RE.search(head_trk)
                if m_trk and m_trk.group(1).strip():
                    app_ver = m_trk.group(1).strip()

            build_num = _parse_build_number(resolved.stem)
            ver_label = (
                f"v{build_num} ({app_ver})"
                if (build_num is not None and app_ver)
                else (f"v{build_num}" if build_num is not None else (f"v{app_ver}" if app_ver else resolved.stem))
            )
            return {
                "kind": "zip",
                "path": str(resolved),
                "filename": resolved.name,
                "folder_label": source_label or str(resolved.parent),
                "build_number": build_num,
                "app_version": app_ver,
                "version_label": ver_label,
                "size_bytes": int(stat.st_size),
                "mtime_ns": int(stat.st_mtime_ns),
                "entry_count": len(names),
                "archive_prefix": prefix,
            }
    except (OSError, zipfile.BadZipFile, KeyError, ValueError):
        return None


def inspect_folder_candidate(folder_path: Path, *, source_label: str = "") -> dict[str, Any] | None:
    """Inspect an extracted `anansi` folder candidate (must contain `app.py` and not be active `APP_DIR`)."""
    try:
        if not folder_path.is_dir() or folder_path.is_symlink():
            return None
        app_root = folder_path
        if not (app_root / "app.py").is_file() and (folder_path / "anansi" / "app.py").is_file():
            app_root = folder_path / "anansi"
        if not (app_root / "app.py").is_file() or not (app_root / "anansi_core" / "config.py").is_file():
            return None
        resolved = app_root.resolve(strict=True)
        if _norm_key(resolved) == _norm_key(Path(config.APP_DIR)):
            return None
        if local_storage_check(resolved) is not None:
            return None

        app_ver = ""
        raw_cfg = (resolved / "anansi_core" / "config.py").read_text(encoding="utf-8", errors="replace")[:12_000]
        m_cfg = APP_VERSION_PY_RE.search(raw_cfg)
        if m_cfg:
            app_ver = m_cfg.group(1).strip()
        trk_file = resolved / "project_tracker.json"
        if trk_file.is_file():
            with trk_file.open("r", encoding="utf-8", errors="replace") as tfh:
                m_trk = TRACKER_VER_RE.search(tfh.read(2048))
                if m_trk and m_trk.group(1).strip():
                    app_ver = m_trk.group(1).strip()

        container_name = resolved.parent.name if resolved.name.lower() == "anansi" else resolved.name
        build_num = _parse_build_number(container_name) or _parse_build_number(resolved.name)
        ver_label = (
            f"v{build_num} ({app_ver})"
            if (build_num is not None and app_ver)
            else (f"v{build_num}" if build_num is not None else (f"v{app_ver}" if app_ver else container_name))
        )
        stat = resolved.stat()
        has_existing_db = (resolved / "data" / "anansi.sqlite3").is_file()
        return {
            "kind": "folder",
            "path": str(resolved),
            "filename": container_name,
            "folder_label": source_label or str(resolved.parent),
            "build_number": build_num,
            "app_version": app_ver,
            "version_label": ver_label,
            "size_bytes": 0,
            "mtime_ns": int(stat.st_mtime_ns),
            "has_existing_db": has_existing_db,
        }
    except OSError:
        return None


def _candidate_search_directories(extra_search_dir: str = "") -> list[tuple[Path, str]]:
    """Return ordered local directories to scan for `anansi-v*.zip` archives and sibling folders."""
    app_root = Path(config.APP_DIR).resolve(strict=False)
    raw_dirs: list[tuple[Path, str]] = []

    if extra_search_dir.strip():
        ep = Path(extra_search_dir.strip()).expanduser()
        if ep.is_dir() and not ep.is_symlink() and local_storage_check(ep.resolve(strict=False)) is None:
            raw_dirs.append((ep.resolve(strict=False), "custom_dir"))

    sdir = _molt_staging_dir()
    if sdir.is_dir():
        raw_dirs.append((sdir, "staged_upload"))

    p1 = app_root.parent
    if p1.is_dir():
        raw_dirs.append((p1, "app_parent"))
        p2 = p1.parent
        if p2.is_dir() and p2 != p1:
            raw_dirs.append((p2, "versions_folder"))

    try:
        home = Path.home()
        for sub_name, lbl in (("Downloads", "Downloads"), ("Desktop", "Desktop")):
            cand_d = home / sub_name
            if cand_d.is_dir() and not cand_d.is_symlink() and local_storage_check(cand_d) is None:
                raw_dirs.append((cand_d.resolve(strict=False), lbl))
    except (OSError, RuntimeError):
        pass

    deduped: list[tuple[Path, str]] = []
    seen: set[str] = set()
    for dpath, lbl in raw_dirs:
        k = _norm_key(dpath)
        if k not in seen:
            seen.add(k)
            deduped.append((dpath, lbl))
    return deduped


def discover_version_targets(extra_search_dir: str = "", max_results: int = 36) -> dict[str, Any]:
    """Discover local `.zip` archives and extracted `anansi` version folders (`F-83`)."""
    search_dirs = _candidate_search_directories(extra_search_dir)
    candidates: list[dict[str, Any]] = []
    seen_paths: set[str] = set()

    for base_dir, lbl in search_dirs:
        try:
            with os.scandir(base_dir) as it:
                entries = list(it)
        except OSError:
            continue

        for entry in entries:
            try:
                if entry.is_symlink():
                    continue
                low_name = entry.name.lower()
                epath = Path(entry.path)
                if entry.is_file(follow_symlinks=False) and low_name.endswith(".zip"):
                    if lbl != "staged_upload" and "anansi" not in low_name:
                        continue
                    pkey = _norm_key(epath)
                    if pkey in seen_paths:
                        continue
                    z_info = inspect_zip_candidate(epath, source_label=lbl)
                    if z_info is not None:
                        seen_paths.add(_norm_key(Path(z_info["path"])))
                        candidates.append(z_info)
                elif entry.is_dir(follow_symlinks=False) and "anansi" in low_name:
                    f_info = inspect_folder_candidate(epath, source_label=lbl)
                    if f_info is not None:
                        fk = _norm_key(Path(f_info["path"]))
                        if fk not in seen_paths:
                            seen_paths.add(fk)
                            candidates.append(f_info)
            except OSError:
                continue

    cur_build = _parse_build_number(_infer_build_label_from_app_dir(Path(config.APP_DIR)))

    def _ver_tuple(ver_str: str) -> tuple[int, ...]:
        nums = [int(x) for x in re.findall(r"\d+", ver_str or "")]
        return tuple(nums[:4]) if nums else (0,)

    cur_vtuple = _ver_tuple(config.get_app_version())
    for c in candidates:
        c_bnum = c.get("build_number")
        c_vt = _ver_tuple(str(c.get("app_version") or ""))
        is_newer = False
        if c_bnum is not None and cur_build is not None and c_bnum != cur_build:
            is_newer = c_bnum > cur_build
        elif c_vt != (0,) and c_vt != cur_vtuple:
            is_newer = c_vt > cur_vtuple
        c["is_newer"] = is_newer

    candidates.sort(
        key=lambda c: (
            0 if c["kind"] == "zip" else 1,
            -(int(c["build_number"]) if c["build_number"] is not None else -1),
            -_ver_tuple(str(c.get("app_version") or ""))[0],
            -int(c.get("mtime_ns") or 0),
        )
    )

    return {
        "brand_name": config.LAUNCHER_BRAND_NAME,
        "tagline": config.LAUNCHER_TAGLINE,
        "searched_directories": [{"path": str(p), "label": lbl} for p, lbl in search_dirs],
        "candidates": candidates[:max_results],
        "carryover": inspect_current_app_folder_assets(),
    }


def resolve_target_version_source(target_spec: str, extra_search_dir: str = "") -> dict[str, Any]:
    """Locate the requested version `.zip` or folder from a path, filename, or version string (`57` / `v57` / `22.8.0`)."""
    spec = (target_spec or "").strip()
    if not spec:
        raise ValueError("Enter or select a target version (e.g. v58, anansi-v58.zip, or a local .zip path).")

    # 1. Direct local filesystem path (.zip or extracted folder)
    direct = Path(spec).expanduser()
    if direct.exists():
        if direct.is_symlink():
            raise ValueError("Symbolic links are not accepted as version targets.")
        if direct.is_file() and direct.suffix.lower() == ".zip":
            z_info = inspect_zip_candidate(direct, source_label="direct_path")
            if z_info is None:
                raise ValueError(f"“{direct.name}” is not a valid anansi .zip package (missing app.py).")
            return z_info
        if direct.is_dir():
            f_info = inspect_folder_candidate(direct, source_label="direct_path")
            if f_info is None:
                raise ValueError("Selected folder does not contain a valid external anansi installation (or is the active running folder).")
            return f_info

    # 2. Search discovered local archives & sibling folders by exact filename, build number (`v57` / `57`), or `app_version`
    discovered = discover_version_targets(extra_search_dir=extra_search_dir, max_results=200)["candidates"]
    spec_low = spec.lower()
    wanted_build = _parse_build_number(spec)
    stripped_ver = spec_low.lstrip("v")

    for cand in discovered:
        if cand["path"].lower() == spec_low or cand["filename"].lower() == spec_low:
            return cand
        if f"{cand['filename'].lower()}.zip" == spec_low:
            return cand

    if wanted_build is not None:
        for cand in discovered:
            if cand.get("build_number") == wanted_build:
                return cand

    for cand in discovered:
        c_av = str(cand.get("app_version") or "").lower()
        if c_av and (c_av == stripped_ver or c_av.startswith(stripped_ver + ".")):
            return cand

    raise LookupError(
        f"Could not find version “{spec}” in local folders (Downloads, sibling folders, or staged uploads). "
        "Pick the .zip file directly or enter its full local path."
    )


def extract_version_zip_safely(
    zip_path: Path,
    destination_dir: str = "",
) -> Path:
    """Safely unzip `zip_path` with strict Zip-Slip & symlink validation and return the extracted `app_dir` (`F-84`)."""
    z_resolved = Path(zip_path).expanduser().resolve(strict=True)
    if not z_resolved.is_file() or z_resolved.is_symlink():
        raise ValueError("Target .zip archive does not exist.")
    if local_storage_check(z_resolved.parent) is not None:
        raise ValueError("Target .zip archive must reside on local storage.")

    cur_app_dir = Path(config.APP_DIR).resolve(strict=False)
    if destination_dir.strip():
        dest_container = Path(destination_dir.strip()).expanduser().resolve(strict=False)
    else:
        base_parent = _default_versions_parent_dir(cur_app_dir)
        clean_stem = re.sub(r"[^A-Za-z0-9._-]+", "_", z_resolved.stem).strip("._") or "anansi-molt"
        dest_container = (base_parent / clean_stem).resolve(strict=False)
        # Never overwrite the currently running app directory container!
        suffix = 2
        while is_path_inside_app_folder(cur_app_dir, dest_container) or is_path_inside_app_folder(dest_container, cur_app_dir):
            dest_container = (base_parent / f"{clean_stem}-{suffix}").resolve(strict=False)
            suffix += 1

    if is_path_inside_app_folder(cur_app_dir, dest_container) or is_path_inside_app_folder(dest_container, cur_app_dir):
        raise ValueError("Destination folder must be separate from the currently running anansi folder.")

    dest_check_target = dest_container if dest_container.exists() else dest_container.parent
    loc_warn = local_storage_check(dest_check_target)
    if loc_warn:
        raise ValueError("Destination folder must be on local storage. " + loc_warn)

    dest_container.mkdir(parents=True, exist_ok=True)
    dest_root_resolved = dest_container.resolve(strict=True)

    with zipfile.ZipFile(z_resolved, "r") as zf:
        infos = zf.infolist()
        if not infos:
            raise ValueError("Archive is empty.")

        # Pass 1: Validate EVERY member path against Zip-Slip traversal and symlinks BEFORE writing a single byte!
        validated_targets: list[tuple[zipfile.ZipInfo, Path, bool]] = []
        for info in infos:
            raw_member = info.filename.replace("\\", "/")
            if not raw_member or raw_member.startswith("/") or ":" in raw_member.split("/")[0]:
                raise ValueError(f"Unsafe path in .zip archive rejected: {info.filename!r}")
            parts = [pt for pt in raw_member.split("/") if pt not in {"", "."}]
            if any(pt == ".." for pt in parts):
                raise ValueError(f"Path traversal ('..') in .zip archive rejected: {info.filename!r}")
            unix_filetype = (info.external_attr >> 16) & 0o170000
            if unix_filetype == 0o120000:
                raise ValueError(f"Symbolic link entry in .zip archive rejected: {info.filename!r}")
            if not parts:
                continue
            target_p = (dest_root_resolved.joinpath(*parts)).resolve(strict=False)
            try:
                target_p.relative_to(dest_root_resolved)
            except ValueError as exc:
                raise ValueError(f"Archive entry escapes destination folder: {info.filename!r}") from exc
            validated_targets.append((info, target_p, info.is_dir() or raw_member.endswith("/")))

        # Pass 2: Extract validated directories and files
        for info, target_p, is_dir_entry in validated_targets:
            if is_dir_entry:
                target_p.mkdir(parents=True, exist_ok=True)
            else:
                target_p.parent.mkdir(parents=True, exist_ok=True)
                with zf.open(info, "r") as src_fh, target_p.open("wb") as dst_fh:
                    shutil.copyfileobj(src_fh, dst_fh, length=128 * 1024)

    # Locate extracted app root containing `app.py`
    if (dest_root_resolved / "anansi" / "app.py").is_file():
        return (dest_root_resolved / "anansi").resolve(strict=True)
    if (dest_root_resolved / "app.py").is_file():
        return dest_root_resolved
    for sub in sorted(dest_root_resolved.iterdir()):
        if sub.is_dir() and not sub.is_symlink() and (sub / "app.py").is_file():
            return sub.resolve(strict=True)
    raise ValueError("Extracted archive did not contain an executable `app.py`.")


def _copy_directory_contents_atomic(src_dir: Path, dst_dir: Path, *, skip_subdirs: set[str] | None = None) -> tuple[int, int]:
    """Copy regular files from `src_dir` into `dst_dir` preserving directory tree."""
    if not src_dir.is_dir() or src_dir.is_symlink():
        return 0, 0
    skip_keys = {_norm_key(Path(s)).rstrip("\\/") for s in (skip_subdirs or set())}
    copied_files = 0
    copied_bytes = 0

    for root, dirs, files in os.walk(src_dir, topdown=True, followlinks=False):
        root_p = Path(root)
        dirs[:] = [
            d for d in dirs
            if not (root_p / d).is_symlink()
            and _norm_key(root_p / d).rstrip("\\/") not in skip_keys
            and d != "__pycache__"
        ]
        rel_dir = root_p.relative_to(src_dir)
        target_dir = dst_dir / rel_dir
        target_dir.mkdir(parents=True, exist_ok=True)
        for fname in files:
            if fname.startswith(".tmp_") or fname.endswith((".pyc", ".pyo")) or fname == "startup_trace.log":
                continue
            sp = root_p / fname
            if sp.is_symlink() or not sp.is_file():
                continue
            dp = target_dir / fname
            shutil.copy2(sp, dp)
            copied_files += 1
            try:
                copied_bytes += int(dp.stat().st_size)
            except OSError:
                pass
    return copied_files, copied_bytes


def preload_app_folder_data_into_new_version(
    new_app_dir: Path,
    *,
    old_app_dir: Path | None = None,
) -> dict[str, Any]:
    """Migrate ALL app-related data stored inside `old_app_dir` into `new_app_dir` (`F-84`).

    - Uses `sqlite3.Connection.backup()` for `db_path` when stored inside `old_app_dir`
      (carrying over 100% of catalogs, media, tags, hierarchies, priorities, abbreviations,
      `last_used_at`, peer `tag_relations`, manual `people_groups`, `Rel-*` relationships,
      comments, reactions, filter presets, People/faces, video hashes, rename history, and settings).
    - Copies app-folder-resident `thumbnails_dir`, `face_crops_dir`, `models_dir`, `exports_dir`,
      `backups_dir`, and `recycle_fallback_dir` into their matching relative paths inside `new_app_dir`.
    - Leaves external custom directories (outside `old_app_dir`) untouched in place and carries
      forward `anansi_env.json` with any `old_app_dir`-relative overrides remapped to `new_app_dir`!
    """
    src_app = Path(old_app_dir or config.APP_DIR).resolve(strict=True)
    dst_app = Path(new_app_dir).resolve(strict=True)
    if _norm_key(src_app) == _norm_key(dst_app):
        raise ValueError("Source and target version app directories must be distinct.")

    live_paths = _current_runtime_asset_paths()
    summary: dict[str, Any] = {
        "old_app_dir": str(src_app),
        "new_app_dir": str(dst_app),
        "db_migrated": False,
        "db_destination": "",
        "env_config_migrated": False,
        "assets_migrated": {},
        "external_assets_preserved_in_place": [],
        "total_files_copied": 0,
        "total_bytes_copied": 0,
    }

    # 1. SQLite Database (`db_path`) — atomic online backup when stored in `src_app`
    src_db = live_paths["db_path"]
    if is_path_inside_app_folder(src_db, src_app) and src_db.is_file():
        rel_db = src_db.relative_to(src_app)
        dst_db = (dst_app / rel_db).resolve(strict=False)
        dst_db.parent.mkdir(parents=True, exist_ok=True)
        for wal_ext in ("-wal", "-shm"):
            stale = Path(str(dst_db) + wal_ext)
            if stale.exists():
                try:
                    stale.unlink()
                except OSError:
                    pass

        src_conn = sqlite3.connect(str(src_db), timeout=30)
        dst_conn = sqlite3.connect(str(dst_db), timeout=30)
        try:
            src_conn.backup(dst_conn)
            # Record audit lineage inside the migrated DB so the new version's Activity tab reflects the Molt!
            dst_conn.row_factory = sqlite3.Row
            try:
                record_user_event(
                    dst_conn,
                    action_type="version_molted",
                    category="system",
                    summary=f"Molted app-folder data from “{src_app.parent.name}/{src_app.name}” → “{dst_app.parent.name}/{dst_app.name}”",
                    payload={"from_app_dir": str(src_app), "to_app_dir": str(dst_app)},
                )
                dst_conn.commit()
            except Exception:
                pass
        finally:
            dst_conn.close()
            src_conn.close()

        summary["db_migrated"] = True
        summary["db_destination"] = str(dst_db)
        summary["total_files_copied"] += 1
        try:
            summary["total_bytes_copied"] += int(dst_db.stat().st_size)
        except OSError:
            pass
    elif not is_path_inside_app_folder(src_db, src_app):
        summary["external_assets_preserved_in_place"].append({"key": "db_path", "path": str(src_db)})

    # 2. Directory Assets stored inside `src_app` (`thumbnails_dir`, `face_crops_dir`, `models_dir`, `exports_dir`, `backups_dir`, `recycle_fallback_dir`)
    thumbs_src = live_paths["thumbnails_dir"]
    faces_src = live_paths["face_crops_dir"]
    faces_nested_in_thumbs = is_path_inside_app_folder(faces_src, thumbs_src)

    for key in ("thumbnails_dir", "face_crops_dir", "models_dir", "exports_dir", "backups_dir", "recycle_fallback_dir"):
        src_d = live_paths[key]
        if is_path_inside_app_folder(src_d, src_app):
            rel_d = src_d.relative_to(src_app)
            dst_d = (dst_app / rel_d).resolve(strict=False)
            skip_set: set[str] = set()
            if key == "thumbnails_dir" and faces_nested_in_thumbs:
                # Copy face_crops_dir in its dedicated pass below so per-asset metrics stay exact
                skip_set.add(str(faces_src))
            fcnt, fbytes = _copy_directory_contents_atomic(src_d, dst_d, skip_subdirs=skip_set)
            summary["assets_migrated"][key] = {
                "relative_path": rel_d.as_posix(),
                "files_copied": fcnt,
                "bytes_copied": fbytes,
            }
            summary["total_files_copied"] += fcnt
            summary["total_bytes_copied"] += fbytes
        else:
            summary["external_assets_preserved_in_place"].append({"key": key, "path": str(src_d)})

    # 3. Migrate & smartly remap `anansi_env.json` if present (preserving external paths while remapping in-app paths!)
    src_env_file = Path(config.ENV_CONFIG_PATH).resolve(strict=False)
    if src_env_file.is_file() and not src_env_file.is_symlink():
        try:
            raw_env = json.loads(src_env_file.read_text(encoding="utf-8"))
            if isinstance(raw_env, dict) and isinstance(raw_env.get("paths"), dict):
                remapped_paths: dict[str, str] = {}
                for k, v in raw_env["paths"].items():
                    v_str = str(v or "").strip()
                    if not v_str:
                        continue
                    vp = Path(v_str).expanduser().resolve(strict=False)
                    if is_path_inside_app_folder(vp, src_app):
                        remapped_paths[k] = str((dst_app / vp.relative_to(src_app)).resolve(strict=False))
                    else:
                        remapped_paths[k] = str(vp)
                out_env = {
                    **raw_env,
                    "updated_at": utc_now(),
                    "molted_from": str(src_app),
                    "paths": remapped_paths,
                }
                dst_env_file = dst_app / "anansi_env.json"
                dst_env_file.write_text(json.dumps(out_env, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
                summary["env_config_migrated"] = True
        except Exception:
            pass

    return summary


def spawn_new_version_process(
    new_app_dir: Path,
    *,
    port: int,
    open_browser: bool = False,
) -> subprocess.Popen[bytes]:
    """Launch `python app.py --port <port>` inside `new_app_dir` as an independent detached process (`F-84`)."""
    app_py = (Path(new_app_dir).resolve(strict=True) / "app.py")
    if not app_py.is_file():
        raise LookupError(f"Target app.py not found at {app_py}")

    cmd = [sys.executable, str(app_py), "--port", str(int(port))]
    if not open_browser:
        cmd.append("--no-browser")

    popen_kwargs: dict[str, Any] = {
        "cwd": str(app_py.parent),
        "stdin": subprocess.DEVNULL,
        "stdout": subprocess.DEVNULL,
        "stderr": subprocess.DEVNULL,
        "close_fds": True,
    }
    if os.name == "nt":
        flags = 0
        flags |= getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        flags |= getattr(subprocess, "DETACHED_PROCESS", 0)
        flags |= getattr(subprocess, "CREATE_NO_WINDOW", 0)
        popen_kwargs["creationflags"] = flags
    else:
        popen_kwargs["start_new_session"] = True

    return subprocess.Popen(cmd, **popen_kwargs)


def schedule_server_handoff_and_exit(
    *,
    http_server: Any,
    new_app_dir: Path,
    target_port: int,
    open_browser: bool = False,
    exit_process: bool = True,
    on_spawned_callback: Callable[[subprocess.Popen[bytes]], None] | None = None,
) -> None:
    """Close `http_server` after HTTP response flushes, launch `new_app_dir`, and exit old process (`F-84`)."""

    def _handoff_worker() -> None:
        time.sleep(0.22)
        try:
            if http_server is not None:
                http_server.shutdown()
                http_server.server_close()
        except Exception:
            pass

        proc = spawn_new_version_process(
            new_app_dir,
            port=target_port,
            open_browser=open_browser,
        )
        if on_spawned_callback is not None:
            try:
                on_spawned_callback(proc)
            except Exception:
                pass

        if exit_process:
            time.sleep(0.15)
            os._exit(0)

    threading.Thread(target=_handoff_worker, name="anansi-molt-handoff", daemon=False).start()


def prepare_and_molt_to_new_version(
    *,
    target_spec: str,
    destination_dir: str = "",
    extra_search_dir: str = "",
    http_server: Any = None,
    current_port: int = 8765,
    target_port: int | None = None,
    execute_handoff: bool = True,
    exit_old_process: bool = True,
    open_browser: bool = False,
    on_spawned_callback: Callable[[subprocess.Popen[bytes]], None] | None = None,
) -> dict[str, Any]:
    """End-to-end `Molt` coordinator: find -> unzip -> migrate app-folder data -> launch new & exit old (`F-83` + `F-84`)."""
    resolved_cand = resolve_target_version_source(target_spec, extra_search_dir=extra_search_dir)
    if resolved_cand["kind"] == "zip":
        new_app_dir = extract_version_zip_safely(Path(resolved_cand["path"]), destination_dir=destination_dir)
        extracted_from_zip = True
    else:
        new_app_dir = Path(resolved_cand["path"]).resolve(strict=True)
        extracted_from_zip = False

    migration_summary = preload_app_folder_data_into_new_version(new_app_dir)
    chosen_port = int(target_port if target_port is not None else current_port)
    target_url = f"http://127.0.0.1:{chosen_port}/"

    if execute_handoff:
        schedule_server_handoff_and_exit(
            http_server=http_server,
            new_app_dir=new_app_dir,
            target_port=chosen_port,
            open_browser=open_browser,
            exit_process=exit_old_process,
            on_spawned_callback=on_spawned_callback,
        )

    return {
        "ok": True,
        "brand_name": config.LAUNCHER_BRAND_NAME,
        "source_candidate": resolved_cand,
        "extracted_from_zip": extracted_from_zip,
        "new_app_dir": str(new_app_dir),
        "new_version_label": resolved_cand.get("version_label") or new_app_dir.parent.name,
        "target_port": chosen_port,
        "target_url": target_url,
        "handoff_scheduled": bool(execute_handoff),
        "migration": migration_summary,
    }



# ===========================================================================
# Feature F-85 (M32B): Manual-Load Old Version Data — Discovery, Read-Only
# Visual Preview (Thumbnails, Tags, Relationships, Groups, Deltas) & Confirm
# ===========================================================================

SQLITE_MAGIC_16 = b"SQLite format 3\x00"


def _resolve_folder_data_artifacts(app_root: Path) -> dict[str, Path | None]:
    """Locate `db_path`, `thumbnails_dir`, `face_crops_dir`, and `models_dir` for an old `app_root`."""
    root = app_root.resolve(strict=False)
    data_dir = root / "data"
    db_cand: Path | None = None
    thumbs_cand: Path | None = None
    faces_cand: Path | None = None
    models_cand: Path | None = None

    env_file = root / "anansi_env.json"
    if env_file.is_file() and not env_file.is_symlink():
        try:
            raw_env = json.loads(env_file.read_text(encoding="utf-8"))
            pmap = raw_env.get("paths") if isinstance(raw_env, dict) else None
            if isinstance(pmap, dict):
                if str(pmap.get("data_dir") or "").strip():
                    dp = Path(str(pmap["data_dir"]).strip()).expanduser()
                    if dp.is_dir() and not dp.is_symlink():
                        data_dir = dp.resolve(strict=False)
                if str(pmap.get("db_path") or "").strip():
                    dbp = Path(str(pmap["db_path"]).strip()).expanduser()
                    if dbp.is_dir():
                        dbp = dbp / "anansi.sqlite3"
                    if dbp.is_file() and not dbp.is_symlink():
                        db_cand = dbp.resolve(strict=False)
                if str(pmap.get("thumbnails_dir") or "").strip():
                    tp = Path(str(pmap["thumbnails_dir"]).strip()).expanduser()
                    if tp.is_dir() and not tp.is_symlink():
                        thumbs_cand = tp.resolve(strict=False)
                if str(pmap.get("face_crops_dir") or "").strip():
                    fp = Path(str(pmap["face_crops_dir"]).strip()).expanduser()
                    if fp.is_dir() and not fp.is_symlink():
                        faces_cand = fp.resolve(strict=False)
                if str(pmap.get("models_dir") or "").strip():
                    mp = Path(str(pmap["models_dir"]).strip()).expanduser()
                    if mp.is_dir() and not mp.is_symlink():
                        models_cand = mp.resolve(strict=False)
        except Exception:
            pass

    if db_cand is None:
        for db_name in ("anansi.sqlite3", "media_catalog.sqlite3"):
            probe = data_dir / db_name
            if probe.is_file() and not probe.is_symlink():
                db_cand = probe.resolve(strict=False)
                break

    if thumbs_cand is None:
        tp = data_dir / "thumbnails"
        if tp.is_dir() and not tp.is_symlink():
            thumbs_cand = tp.resolve(strict=False)

    if faces_cand is None and thumbs_cand is not None:
        fp = thumbs_cand / "faces"
        if fp.is_dir() and not fp.is_symlink():
            faces_cand = fp.resolve(strict=False)

    if models_cand is None:
        mp = data_dir / "models"
        if mp.is_dir() and not mp.is_symlink():
            models_cand = mp.resolve(strict=False)

    return {
        "db_path": db_cand,
        "thumbnails_dir": thumbs_cand,
        "face_crops_dir": faces_cand,
        "models_dir": models_cand,
    }


def _quick_peek_old_sqlite_summary(db_file: Path) -> dict[str, int]:
    """Fast read-only counts (`media_count`, `tag_count`, `relationship_count`) for old-version picker labels."""
    from .db_importer import _open_readonly_sqlite

    out = {"media_count": 0, "tag_count": 0, "relationship_count": 0}
    sconn: sqlite3.Connection | None = None
    try:
        with db_file.open("rb") as fh:
            if fh.read(16) != SQLITE_MAGIC_16:
                return out
        sconn = _open_readonly_sqlite(db_file)
        tables = {
            r["name"]
            for r in sconn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        }
        if "media" in tables:
            out["media_count"] = int(sconn.execute("SELECT COUNT(*) AS n FROM media").fetchone()["n"])
        if "tags" in tables:
            tcols = {r["name"] for r in sconn.execute("PRAGMA table_info(tags)").fetchall()}
            if "is_system" in tcols:
                out["tag_count"] = int(
                    sconn.execute("SELECT COUNT(*) AS n FROM tags WHERE COALESCE(is_system, 0) = 0").fetchone()["n"]
                )
            else:
                out["tag_count"] = int(sconn.execute("SELECT COUNT(*) AS n FROM tags").fetchone()["n"])
        if "relationship_definitions" in tables:
            out["relationship_count"] = int(
                sconn.execute("SELECT COUNT(*) AS n FROM relationship_definitions").fetchone()["n"]
            )
        elif "tags" in tables:
            out["relationship_count"] = int(
                sconn.execute("SELECT COUNT(*) AS n FROM tags WHERE name LIKE 'Rel-%/%'").fetchone()["n"]
            )
    except Exception:
        pass
    finally:
        if sconn is not None:
            try:
                sconn.close()
            except Exception:
                pass
    return out


def _inspect_zip_data_source(zip_path: Path, *, source_label: str = "") -> dict[str, Any] | None:
    """Inspect a `.zip` archive to see if it embeds a populated `anansi.sqlite3` / `media_catalog.sqlite3`."""
    try:
        if not zip_path.is_file() or zip_path.is_symlink():
            return None
        resolved = zip_path.resolve(strict=True)
        if local_storage_check(resolved.parent) is not None:
            return None
        stat = resolved.stat()
        with zipfile.ZipFile(resolved, "r") as zf:
            infos = zf.infolist()
            names = [i.filename.replace("\\", "/") for i in infos]
            db_member = None
            db_size = 0
            for info in infos:
                norm_nm = info.filename.replace("\\", "/")
                if norm_nm.endswith(("/anansi.sqlite3", "/media_catalog.sqlite3", "anansi.sqlite3", "media_catalog.sqlite3")):
                    if info.file_size >= 100 and not info.is_dir():
                        with zf.open(info, "r") as fh:
                            if fh.read(16) == SQLITE_MAGIC_16:
                                db_member = norm_nm
                                db_size = int(info.file_size)
                                break
            if not db_member:
                return None

            data_prefix = db_member.rsplit("/", 1)[0] + "/" if "/" in db_member else ""
            thumbs_prefix = f"{data_prefix}thumbnails/"
            thumb_entries = [
                i for i in infos
                if not i.is_dir()
                and i.filename.replace("\\", "/").startswith(thumbs_prefix)
                and not i.filename.replace("\\", "/").startswith(f"{thumbs_prefix}faces/")
            ]

            # Determine version metadata if archive also bundles config.py / project_tracker.json
            app_prefix = data_prefix[: -len("data/")] if data_prefix.endswith("data/") else ""
            app_ver = ""
            cfg_m = f"{app_prefix}anansi_core/config.py"
            if cfg_m in names:
                m_c = APP_VERSION_PY_RE.search(zf.read(cfg_m)[:12_000].decode("utf-8", errors="replace"))
                if m_c:
                    app_ver = m_c.group(1).strip()
            trk_m = f"{app_prefix}project_tracker.json"
            if trk_m in names:
                with zf.open(trk_m, "r") as tfh:
                    m_t = TRACKER_VER_RE.search(tfh.read(2048).decode("utf-8", errors="replace"))
                    if m_t and m_t.group(1).strip():
                        app_ver = m_t.group(1).strip()

            bnum = _parse_build_number(resolved.stem)
            vlabel = (
                f"v{bnum} ({app_ver})"
                if (bnum is not None and app_ver)
                else (f"v{bnum}" if bnum is not None else (f"v{app_ver}" if app_ver else resolved.stem))
            )
            return {
                "source_kind": "version_zip",
                "path": str(resolved),
                "filename": resolved.name,
                "folder_label": source_label or str(resolved.parent),
                "build_number": bnum,
                "app_version": app_ver,
                "version_label": vlabel,
                "db_path": f"{resolved}::{db_member}",
                "db_member": db_member,
                "thumbs_prefix": thumbs_prefix,
                "size_bytes": db_size,
                "archive_size_bytes": int(stat.st_size),
                "mtime_ns": int(stat.st_mtime_ns),
                "media_count": None,
                "tag_count": None,
                "relationship_count": None,
                "has_thumbnails": len(thumb_entries) > 0,
                "thumbnail_files_available": len(thumb_entries),
            }
    except (OSError, zipfile.BadZipFile, KeyError, ValueError):
        return None


def _inspect_old_version_folder_source(folder_path: Path, *, source_label: str = "") -> dict[str, Any] | None:
    """Inspect an extracted old version folder for a readable SQLite DB + thumbnails."""
    f_meta = inspect_folder_candidate(folder_path, source_label=source_label)
    if f_meta is None:
        return None
    app_root = Path(f_meta["path"]).resolve(strict=True)
    artifacts = _resolve_folder_data_artifacts(app_root)
    db_p = artifacts["db_path"]
    if db_p is None or not db_p.is_file():
        return None
    if _norm_key(db_p) == _norm_key(Path(config.DB_PATH)):
        return None
    if local_storage_check(db_p.parent) is not None:
        return None
    try:
        with db_p.open("rb") as fh:
            if fh.read(16) != SQLITE_MAGIC_16:
                return None
        db_stat = db_p.stat()
    except OSError:
        return None

    thumbs_p = artifacts["thumbnails_dir"]
    t_files = 0
    if thumbs_p is not None and thumbs_p.is_dir():
        t_files, _ = _count_files_and_bytes(thumbs_p, max_files=25_000)
        if artifacts["face_crops_dir"] and is_path_inside_app_folder(artifacts["face_crops_dir"], thumbs_p):
            f_cnt, _ = _count_files_and_bytes(artifacts["face_crops_dir"], max_files=25_000)
            t_files = max(0, t_files - f_cnt)

    peek = _quick_peek_old_sqlite_summary(db_p)
    return {
        "source_kind": "version_folder",
        "path": str(app_root),
        "filename": f_meta["filename"],
        "folder_label": f_meta["folder_label"],
        "build_number": f_meta["build_number"],
        "app_version": f_meta["app_version"],
        "version_label": f_meta["version_label"],
        "db_path": str(db_p),
        "thumbnails_dir": str(thumbs_p) if thumbs_p else "",
        "face_crops_dir": str(artifacts["face_crops_dir"]) if artifacts["face_crops_dir"] else "",
        "models_dir": str(artifacts["models_dir"]) if artifacts["models_dir"] else "",
        "size_bytes": int(db_stat.st_size),
        "mtime_ns": int(db_stat.st_mtime_ns),
        "media_count": peek["media_count"],
        "tag_count": peek["tag_count"],
        "relationship_count": peek["relationship_count"],
        "has_thumbnails": t_files > 0,
        "thumbnail_files_available": t_files,
    }


def _inspect_standalone_sqlite_source(sqlite_path: Path, *, source_label: str = "") -> dict[str, Any] | None:
    """Inspect a standalone `.sqlite3` / `.db` file as an old-version data source."""
    from .db_importer import _resolve_source_thumbnails_dir

    try:
        if not sqlite_path.is_file() or sqlite_path.is_symlink():
            return None
        resolved = sqlite_path.resolve(strict=True)
        if _norm_key(resolved) == _norm_key(Path(config.DB_PATH)):
            return None
        if local_storage_check(resolved.parent) is not None:
            return None
        with resolved.open("rb") as fh:
            if fh.read(16) != SQLITE_MAGIC_16:
                return None
        st = resolved.stat()
        thumbs_p = _resolve_source_thumbnails_dir(resolved)
        t_cnt = _count_files_and_bytes(thumbs_p, max_files=25_000)[0] if thumbs_p else 0
        peek = _quick_peek_old_sqlite_summary(resolved)
        parent_lbl = source_label or resolved.parent.parent.name or resolved.parent.name
        bnum = _parse_build_number(str(resolved))
        return {
            "source_kind": "sqlite_file",
            "path": str(resolved),
            "filename": resolved.name,
            "folder_label": parent_lbl,
            "build_number": bnum,
            "app_version": "",
            "version_label": f"v{bnum} SQLite" if bnum is not None else f"{parent_lbl} / {resolved.name}",
            "db_path": str(resolved),
            "thumbnails_dir": str(thumbs_p) if thumbs_p else "",
            "size_bytes": int(st.st_size),
            "mtime_ns": int(st.st_mtime_ns),
            "media_count": peek["media_count"],
            "tag_count": peek["tag_count"],
            "relationship_count": peek["relationship_count"],
            "has_thumbnails": t_cnt > 0,
            "thumbnail_files_available": t_cnt,
        }
    except OSError:
        return None


def discover_old_version_data_sources(extra_search_dir: str = "", max_results: int = 36) -> dict[str, Any]:
    """Discover local old anansi version folders, `.sqlite3` catalogs, and data-bearing `.zip` archives (`F-85`)."""
    search_dirs = _candidate_search_directories(extra_search_dir)
    imp_dir = Path(config.IMPORT_STAGING_DIR).resolve(strict=False)
    if imp_dir.is_dir() and all(_norm_key(imp_dir) != _norm_key(p) for p, _ in search_dirs):
        search_dirs.insert(0, (imp_dir, "data/import"))

    sources: list[dict[str, Any]] = []
    seen_db_keys: set[str] = set()

    for base_dir, lbl in search_dirs:
        try:
            with os.scandir(base_dir) as it:
                entries = list(it)
        except OSError:
            continue

        for entry in entries:
            try:
                if entry.is_symlink():
                    continue
                ep = Path(entry.path)
                low = entry.name.lower()
                if entry.is_dir(follow_symlinks=False) and ("anansi" in low or "media_tagger" in low):
                    f_src = _inspect_old_version_folder_source(ep, source_label=lbl)
                    if f_src is not None:
                        dk = _norm_key(Path(f_src["db_path"]))
                        if dk not in seen_db_keys:
                            seen_db_keys.add(dk)
                            sources.append(f_src)
                elif entry.is_file(follow_symlinks=False) and low.endswith((".sqlite3", ".sqlite", ".db")):
                    s_src = _inspect_standalone_sqlite_source(ep, source_label=lbl)
                    if s_src is not None:
                        dk = _norm_key(Path(s_src["db_path"]))
                        if dk not in seen_db_keys:
                            seen_db_keys.add(dk)
                            sources.append(s_src)
                elif entry.is_file(follow_symlinks=False) and low.endswith(".zip") and ("anansi" in low or lbl in {"staged_upload", "data/import", "custom_dir"}):
                    z_src = _inspect_zip_data_source(ep, source_label=lbl)
                    if z_src is not None:
                        zk = f"zip::{_norm_key(Path(z_src['path']))}"
                        if zk not in seen_db_keys:
                            seen_db_keys.add(zk)
                            sources.append(z_src)
            except OSError:
                continue

    sources.sort(
        key=lambda s: (
            0 if ((s.get("media_count") or 0) + (s.get("tag_count") or 0)) > 0 or s["source_kind"] == "version_zip" else 1,
            -(int(s["build_number"]) if s.get("build_number") is not None else -1),
            -int(s.get("mtime_ns") or 0),
        )
    )
    return {
        "ok": True,
        "brand_name": config.LAUNCHER_BRAND_NAME,
        "sources": sources[:max_results],
    }


def stage_uploaded_old_version_file(raw_bytes: bytes, original_filename: str = "old_version.sqlite3") -> dict[str, Any]:
    """Stage a browser-picked `.sqlite3` database or data-bearing `.zip` archive for old-version preview (`F-85`)."""
    from .db_importer import stage_uploaded_sqlite_bytes

    if len(raw_bytes) >= 100 and raw_bytes[:16] == SQLITE_MAGIC_16:
        staged_db = stage_uploaded_sqlite_bytes(raw_bytes, original_filename=original_filename)
        src = _inspect_standalone_sqlite_source(staged_db, source_label="staged_upload")
        if src is None:
            raise ValueError("Uploaded SQLite file could not be read.")
        return src

    if len(raw_bytes) >= 64 and raw_bytes.startswith(ZIP_MAGIC_PREFIXES):
        safe_name = re.sub(r"[^A-Za-z0-9._-]+", "_", Path(original_filename or "old_version.zip").name).strip("._") or "old_version.zip"
        if not safe_name.lower().endswith(".zip"):
            safe_name += ".zip"
        sdir = _molt_staging_dir()
        sdir.mkdir(parents=True, exist_ok=True)
        dest = (sdir / f"old_{os.getpid()}_{safe_name}").resolve(strict=False)
        tmp = sdir / f".tmp_{os.getpid()}_{safe_name}"
        tmp.write_bytes(raw_bytes)
        tmp.replace(dest)
        z_src = _inspect_zip_data_source(dest, source_label="staged_upload")
        if z_src is None:
            try:
                dest.unlink()
            except OSError:
                pass
            raise ValueError("Selected .zip archive does not contain an `anansi.sqlite3` or `media_catalog.sqlite3` database.")
        return z_src

    raise ValueError("Selected file must be a valid `.sqlite3` database or an old-version `.zip` archive containing a database.")


def resolve_old_version_data_source(source_spec: str, extra_search_dir: str = "") -> dict[str, Any]:
    """Resolve `source_spec` (folder path, `.sqlite3` path, `.zip` path, or shorthand `v53` / `53`) to a readable old-version source."""
    spec = (source_spec or "").strip().strip('"').strip("'")
    if not spec:
        raise ValueError("Select an old version or enter a local folder / .sqlite3 / .zip path to preview.")

    direct = Path(spec).expanduser()
    if direct.exists():
        if direct.is_symlink():
            raise ValueError("Symbolic links are not accepted.")
        if direct.is_dir():
            f_src = _inspect_old_version_folder_source(direct, source_label="direct_path")
            if f_src is not None:
                return f_src
            # Also allow pointing directly at an old `<version>/data` folder!
            for db_nm in ("anansi.sqlite3", "media_catalog.sqlite3"):
                if (direct / db_nm).is_file():
                    s_src = _inspect_standalone_sqlite_source(direct / db_nm, source_label="direct_path")
                    if s_src is not None:
                        return s_src
            raise ValueError("Selected folder does not contain a readable previous-version `anansi.sqlite3` database.")
        if direct.is_file():
            if direct.suffix.lower() == ".zip":
                z_src = _inspect_zip_data_source(direct, source_label="direct_path")
                if z_src is None:
                    raise ValueError(f"Archive “{direct.name}” does not contain a populated `anansi.sqlite3` database.")
                return z_src
            s_src = _inspect_standalone_sqlite_source(direct, source_label="direct_path")
            if s_src is None:
                raise ValueError(f"File “{direct.name}” is not a valid external SQLite 3 database.")
            return s_src

    discovered = discover_old_version_data_sources(extra_search_dir=extra_search_dir, max_results=200)["sources"]
    spec_low = spec.lower()
    wanted_build = _parse_build_number(spec)
    stripped_ver = spec_low.lstrip("v")

    for src in discovered:
        if src["path"].lower() == spec_low or src["filename"].lower() == spec_low or src["db_path"].lower() == spec_low:
            return src
    if wanted_build is not None:
        for src in discovered:
            if src.get("build_number") == wanted_build:
                return src
    for src in discovered:
        av = str(src.get("app_version") or "").lower()
        if av and (av == stripped_ver or av.startswith(stripped_ver + ".")):
            return src

    raise LookupError(f"Could not locate old version data for “{spec}”. Choose a discovered version or enter its local path.")


def _encode_thumb_bytes_as_data_url(raw_bytes: bytes, filename_hint: str = "") -> str | None:
    """Encode thumbnail JPEG/PNG/WebP bytes (<= 384 KB) into a CSP-safe `data:image/...;base64,...` URL."""
    import base64

    if not raw_bytes or len(raw_bytes) < 24 or len(raw_bytes) > 384 * 1024:
        return None
    if raw_bytes[:3] == b"\xff\xd8\xff":
        mime = "image/jpeg"
    elif raw_bytes[:8] == b"\x89PNG\r\n\x1a\n":
        mime = "image/png"
    elif raw_bytes[:4] == b"RIFF" and raw_bytes[8:12] == b"WEBP":
        mime = "image/webp"
    else:
        ext = Path(filename_hint).suffix.lower()
        if ext in {".jpg", ".jpeg"}:
            mime = "image/jpeg"
        elif ext == ".png":
            mime = "image/png"
        elif ext == ".webp":
            mime = "image/webp"
        else:
            return None
    return f"data:{mime};base64," + base64.b64encode(raw_bytes).decode("ascii")


def _extract_preview_from_readonly_sqlite(
    active_conn: sqlite3.Connection,
    src_conn: sqlite3.Connection,
    *,
    read_thumb_bytes_fn: Callable[[str], bytes | None],
    available_thumb_files_count: int,
) -> dict[str, Any]:
    """Query read-only `src_conn` for counts, deltas vs. `active_conn`, sample thumbnails, tags & relationships (`F-85`)."""
    src_tables = {
        r["name"]
        for r in src_conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
    }
    if "media" not in src_tables and "tags" not in src_tables:
        raise ValueError("Selected database does not contain anansi or Media Tagger tables.")

    def cols_of(tbl: str) -> set[str]:
        if tbl not in src_tables:
            return set()
        return {r["name"] for r in src_conn.execute(f"PRAGMA table_info({tbl})").fetchall()}

    active_tag_names = {
        str(r["name"]).strip().lower()
        for r in active_conn.execute("SELECT name FROM tags WHERE COALESCE(is_system, 0) = 0").fetchall()
    }
    active_rel_names = {
        str(r["canonical_name"]).strip().lower()
        for r in active_conn.execute("SELECT canonical_name FROM relationship_definitions").fetchall()
    }
    active_media_pkeys = {
        str(r["path_key"])
        for r in active_conn.execute("SELECT path_key FROM media").fetchall()
    }

    counts: dict[str, int] = {
        "catalogs": 0,
        "media_total": 0,
        "videos": 0,
        "images": 0,
        "favorites": 0,
        "tags_total": 0,
        "standard_tags": 0,
        "abbreviated_tags": 0,
        "related_tag_links": 0,
        "people_groups": 0,
        "relationships": 0,
        "thumbnails_available": int(available_thumb_files_count),
        "storyboard_frames": 0,
        "persons": 0,
        "confirmed_faces": 0,
        "comments": 0,
        "reactions": 0,
        "filter_presets": 0,
        "new_tags_vs_active": 0,
        "new_relationships_vs_active": 0,
        "new_media_vs_active": 0,
        "merging_media_vs_active": 0,
    }

    # 1. Catalogs
    sample_catalogs: list[dict[str, Any]] = []
    if "catalogs" in src_tables:
        c_rows = src_conn.execute("SELECT name, root_path FROM catalogs ORDER BY name COLLATE NOCASE ASC").fetchall()
        counts["catalogs"] = len(c_rows)
        sample_catalogs = [{"name": str(r["name"]), "root_path": str(r["root_path"] or "")} for r in c_rows[:6]]

    # 2. Media counts & new vs. merging path comparison
    mcols = cols_of("media")
    if "media" in src_tables:
        where_active = "WHERE COALESCE(missing, 0) = 0 AND COALESCE(recycled, 0) = 0" if "recycled" in mcols else (
            "WHERE COALESCE(missing, 0) = 0" if "missing" in mcols else ""
        )
        m_tot_row = src_conn.execute(
            f"""SELECT COUNT(*) AS tot,
                       COUNT(CASE WHEN media_type = 'video' THEN 1 END) AS vids,
                       COUNT(CASE WHEN media_type = 'image' THEN 1 END) AS imgs,
                       COUNT(CASE WHEN COALESCE(is_favorite, 0) = 1 THEN 1 END) AS favs
                FROM media {where_active}"""
        ).fetchone()
        counts["media_total"] = int(m_tot_row["tot"] or 0)
        counts["videos"] = int(m_tot_row["vids"] or 0)
        counts["images"] = int(m_tot_row["imgs"] or 0)
        counts["favorites"] = int(m_tot_row["favs"] or 0)

        if "path_key" in mcols:
            for mr in src_conn.execute("SELECT path_key FROM media").fetchall():
                pk = str(mr["path_key"] or "")
                if pk in active_media_pkeys:
                    counts["merging_media_vs_active"] += 1
                elif pk:
                    counts["new_media_vs_active"] += 1

    # 3. Tags, Abbreviations, Relationships & Manual People-Groups
    sample_tags: list[dict[str, Any]] = []
    sample_relationships: list[dict[str, Any]] = []
    sample_people_groups: list[str] = []
    tag_name_by_id: dict[int, str] = {}
    tag_usage_by_id: dict[int, int] = {}

    if "media_tags" in src_tables:
        for ur in src_conn.execute("SELECT tag_id, COUNT(*) AS cnt FROM media_tags GROUP BY tag_id").fetchall():
            tag_usage_by_id[int(ur["tag_id"])] = int(ur["cnt"] or 0)

    if "people_groups" in src_tables:
        g_rows = src_conn.execute("SELECT id, name FROM people_groups ORDER BY name COLLATE NOCASE ASC").fetchall()
        counts["people_groups"] = len(g_rows)
        sample_people_groups = [str(r["name"]) for r in g_rows[:16] if str(r["name"] or "").strip()]

    if "tags" in src_tables:
        tcols = cols_of("tags")
        sel_abbr = "abbreviation" if "abbreviation" in tcols else "NULL AS abbreviation"
        sel_prio = "priority" if "priority" in tcols else "NULL AS priority"
        sel_parent = "parent_id" if "parent_id" in tcols else "NULL AS parent_id"
        sel_col = "is_collection" if "is_collection" in tcols else "0 AS is_collection"
        sel_sys = "is_system" if "is_system" in tcols else "0 AS is_system"
        sel_rel = "is_relationship" if "is_relationship" in tcols else "0 AS is_relationship"

        raw_tags = src_conn.execute(
            f"SELECT id, name, {sel_abbr}, {sel_prio}, {sel_parent}, {sel_col}, {sel_sys}, {sel_rel} FROM tags"
        ).fetchall()
        for rt in raw_tags:
            tag_name_by_id[int(rt["id"])] = str(rt["name"] or "").strip()

        std_tag_records: list[dict[str, Any]] = []
        fallback_rel_records: list[dict[str, Any]] = []

        for rt in raw_tags:
            tid = int(rt["id"])
            tname = str(rt["name"] or "").strip()
            if not tname:
                continue
            is_sys = int(rt["is_system"] or 0) == 1 or tname.lower() == config.SYSTEM_RELATIONSHIPS_TAG_NAME.lower()
            if is_sys:
                continue
            counts["tags_total"] += 1
            abbr = str(rt["abbreviation"] or "").strip() or None
            if abbr:
                counts["abbreviated_tags"] += 1
            is_rel = int(rt["is_relationship"] or 0) == 1 or (tname.startswith("Rel-") and "/" in tname)
            ucnt = tag_usage_by_id.get(tid, 0)
            is_new = tname.lower() not in active_tag_names
            if is_new:
                counts["new_tags_vs_active"] += 1

            if is_rel:
                grp_guess = tname[4:].split("/") if tname.startswith("Rel-") and "/" in tname else []
                fallback_rel_records.append(
                    {
                        "canonical_name": tname,
                        "group_names": grp_guess,
                        "usage_count": ucnt,
                        "is_new": is_new,
                    }
                )
            else:
                counts["standard_tags"] += 1
                pid = int(rt["parent_id"]) if rt["parent_id"] is not None else None
                std_tag_records.append(
                    {
                        "name": tname,
                        "abbreviation": abbr,
                        "priority": int(rt["priority"]) if rt["priority"] is not None else None,
                        "is_collection": bool(rt["is_collection"]),
                        "parent_name": tag_name_by_id.get(pid) if pid else None,
                        "usage_count": ucnt,
                        "is_new": is_new,
                    }
                )

        std_tag_records.sort(
            key=lambda x: (-int(x["usage_count"]), x["priority"] is None, x["priority"] or 0, x["name"].lower())
        )
        sample_tags = std_tag_records[:18]

        if "relationship_definitions" in src_tables:
            rd_rows = src_conn.execute(
                "SELECT id, tag_id, canonical_name FROM relationship_definitions ORDER BY canonical_name COLLATE NOCASE ASC"
            ).fetchall()
            counts["relationships"] = len(rd_rows)
            members_by_rid: dict[int, list[str]] = {}
            if "relationship_members" in src_tables and "people_groups" in src_tables:
                m_rows = src_conn.execute(
                    """SELECT rm.relationship_id, pg.name
                       FROM relationship_members rm
                       JOIN people_groups pg ON pg.id = rm.group_id
                       ORDER BY pg.name COLLATE NOCASE ASC"""
                ).fetchall()
                for mr in m_rows:
                    members_by_rid.setdefault(int(mr["relationship_id"]), []).append(str(mr["name"]))

            rel_recs: list[dict[str, Any]] = []
            for rdr in rd_rows:
                rid = int(rdr["id"])
                cname = str(rdr["canonical_name"] or "").strip()
                if not cname:
                    continue
                is_new_rel = cname.lower() not in active_rel_names and cname.lower() not in active_tag_names
                if is_new_rel:
                    counts["new_relationships_vs_active"] += 1
                rel_recs.append(
                    {
                        "canonical_name": cname,
                        "group_names": members_by_rid.get(rid) or (cname[4:].split("/") if cname.startswith("Rel-") else []),
                        "usage_count": tag_usage_by_id.get(int(rdr["tag_id"]), 0),
                        "is_new": is_new_rel,
                    }
                )
            rel_recs.sort(key=lambda x: (-int(x["usage_count"]), x["canonical_name"].lower()))
            sample_relationships = rel_recs[:14]
        else:
            counts["relationships"] = len(fallback_rel_records)
            counts["new_relationships_vs_active"] = sum(1 for r in fallback_rel_records if r["is_new"])
            fallback_rel_records.sort(key=lambda x: (-int(x["usage_count"]), x["canonical_name"].lower()))
            sample_relationships = fallback_rel_records[:14]

    # 4. Symmetric Peer Related-Tag Links (`tag_relations`, Feature F-77)
    sample_tag_relations: list[dict[str, str]] = []
    if "tag_relations" in src_tables:
        tr_rows = src_conn.execute("SELECT tag_id_a, tag_id_b FROM tag_relations ORDER BY tag_id_a ASC, tag_id_b ASC").fetchall()
        counts["related_tag_links"] = len(tr_rows)
        for tr in tr_rows[:10]:
            na = tag_name_by_id.get(int(tr["tag_id_a"]))
            nb = tag_name_by_id.get(int(tr["tag_id_b"]))
            if na and nb:
                sample_tag_relations.append({"tag_a": na, "tag_b": nb})

    # 5. Storyboards, People, Comments, Reactions & Filter Presets
    if "media_thumbnails" in src_tables:
        counts["storyboard_frames"] = int(src_conn.execute("SELECT COUNT(*) AS n FROM media_thumbnails").fetchone()["n"])
    sample_people: list[str] = []
    if "persons" in src_tables:
        p_rows = src_conn.execute("SELECT name FROM persons ORDER BY name COLLATE NOCASE ASC").fetchall()
        counts["persons"] = len(p_rows)
        sample_people = [str(r["name"]) for r in p_rows[:10] if str(r["name"] or "").strip()]
    if "media_faces" in src_tables:
        counts["confirmed_faces"] = int(
            src_conn.execute("SELECT COUNT(*) AS n FROM media_faces WHERE assignment_state = 'confirmed'").fetchone()["n"]
        )
    if "media_comments" in src_tables:
        counts["comments"] = int(src_conn.execute("SELECT COUNT(*) AS n FROM media_comments").fetchone()["n"])
    if "media_reactions" in src_tables:
        counts["reactions"] = int(
            src_conn.execute("SELECT COALESCE(SUM(count), 0) AS n FROM media_reactions WHERE count > 0").fetchone()["n"]
        )
    if "filter_presets" in src_tables:
        counts["filter_presets"] = int(src_conn.execute("SELECT COUNT(*) AS n FROM filter_presets").fetchone()["n"])

    # 6. Sample Visual Thumbnails (up to 8 representative items with cover or storyboard frame)
    sample_thumbnails: list[dict[str, Any]] = []
    if "media" in src_tables:
        has_tfile_col = "thumbnail_file" in mcols
        has_disp_col = "display_name" in mcols
        has_fav_col = "is_favorite" in mcols
        sel_tf = "m.thumbnail_file" if has_tfile_col else "'' AS thumbnail_file"
        sel_dn = "m.display_name" if has_disp_col else "m.filename AS display_name"
        sel_fv = "COALESCE(m.is_favorite, 0) AS is_favorite" if has_fav_col else "0 AS is_favorite"
        where_m = "WHERE COALESCE(m.missing, 0) = 0 AND COALESCE(m.recycled, 0) = 0" if "recycled" in mcols else ""

        cand_media_rows = src_conn.execute(
            f"""SELECT m.id, m.filename, {sel_dn}, m.media_type, {sel_fv}, {sel_tf}
                FROM media m
                {where_m}
                ORDER BY CASE WHEN TRIM(COALESCE({ 'm.thumbnail_file' if has_tfile_col else "''" }, '')) != '' THEN 0 ELSE 1 END,
                         { 'COALESCE(m.is_favorite, 0)' if has_fav_col else '0' } DESC,
                         m.id ASC
                LIMIT 64"""
        ).fetchall()

        has_sb_tbl = "media_thumbnails" in src_tables
        has_mt_tbl = "media_tags" in src_tables

        for mrow in cand_media_rows:
            if len(sample_thumbnails) >= 8:
                break
            mid = int(mrow["id"])
            tfile = str(mrow["thumbnail_file"] or "").strip()
            raw_img = read_thumb_bytes_fn(tfile) if tfile else None
            chosen_name = tfile
            if raw_img is None and has_sb_tbl:
                sb_row = src_conn.execute(
                    "SELECT thumbnail_file FROM media_thumbnails WHERE media_id = ? ORDER BY slot_index ASC LIMIT 1",
                    (mid,),
                ).fetchone()
                if sb_row and sb_row["thumbnail_file"]:
                    chosen_name = str(sb_row["thumbnail_file"])
                    raw_img = read_thumb_bytes_fn(chosen_name)
            if raw_img is None:
                continue
            data_url = _encode_thumb_bytes_as_data_url(raw_img, filename_hint=chosen_name)
            if not data_url:
                continue

            item_tag_names: list[str] = []
            if has_mt_tbl and tag_name_by_id:
                mt_ids = [
                    int(r["tag_id"])
                    for r in src_conn.execute("SELECT tag_id FROM media_tags WHERE media_id = ? LIMIT 6", (mid,)).fetchall()
                ]
                for tid_i in mt_ids:
                    tn = tag_name_by_id.get(tid_i, "")
                    if tn and tn.lower() != config.SYSTEM_RELATIONSHIPS_TAG_NAME.lower():
                        item_tag_names.append(tn)

            sample_thumbnails.append(
                {
                    "filename": str(mrow["filename"]),
                    "display_name": str(mrow["display_name"] or mrow["filename"]),
                    "media_type": str(mrow["media_type"] or "video"),
                    "is_favorite": bool(mrow["is_favorite"]),
                    "tags": item_tag_names[:4],
                    "image_data_url": data_url,
                }
            )

    return {
        "counts": counts,
        "sample_thumbnails": sample_thumbnails,
        "sample_tags": sample_tags,
        "sample_relationships": sample_relationships,
        "sample_people_groups": sample_people_groups,
        "sample_tag_relations": sample_tag_relations,
        "sample_catalogs": sample_catalogs,
        "sample_people": sample_people,
    }


def preview_old_version_data(
    conn: sqlite3.Connection,
    *,
    source_spec: str,
    thumbnails_dir_override: str = "",
    extra_search_dir: str = "",
) -> dict[str, Any]:
    """Generate a 100% read-only visual preview of an old version's database, thumbnails, tags & relationships (`F-85`)."""
    import tempfile
    from .db_importer import _open_readonly_sqlite, _resolve_source_thumbnails_dir

    resolved = resolve_old_version_data_source(source_spec, extra_search_dir=extra_search_dir)
    kind = resolved["source_kind"]

    if kind == "version_zip":
        zip_p = Path(resolved["path"]).resolve(strict=True)
        db_member = str(resolved["db_member"])
        thumbs_prefix = str(resolved["thumbs_prefix"])
        with zipfile.ZipFile(zip_p, "r") as zf, tempfile.TemporaryDirectory() as tmp_d:
            tmp_db = Path(tmp_d) / "preview_readonly.sqlite3"
            with zf.open(db_member, "r") as sfh, tmp_db.open("wb") as dfh:
                shutil.copyfileobj(sfh, dfh, length=128 * 1024)
            names_set = set(zf.namelist())

            def _read_zip_thumb(tname: str) -> bytes | None:
                clean_nm = Path(tname).name
                member = f"{thumbs_prefix}{clean_nm}"
                if member in names_set:
                    try:
                        return zf.read(member)
                    except (KeyError, OSError):
                        return None
                return None

            sconn = _open_readonly_sqlite(tmp_db)
            try:
                extracted_preview = _extract_preview_from_readonly_sqlite(
                    conn,
                    sconn,
                    read_thumb_bytes_fn=_read_zip_thumb,
                    available_thumb_files_count=int(resolved.get("thumbnail_files_available") or 0),
                )
            finally:
                sconn.close()

        return {
            "ok": True,
            "source": {
                "source_kind": kind,
                "source_path": resolved["path"],
                "version_label": resolved["version_label"],
                "app_version": resolved.get("app_version") or "",
                "build_number": resolved.get("build_number"),
                "db_path": resolved["db_path"],
                "db_size_bytes": int(resolved.get("size_bytes") or 0),
                "thumbnails_dir": f"{resolved['filename']}::{thumbs_prefix}" if resolved.get("has_thumbnails") else "",
            },
            **extracted_preview,
        }

    # Folder or standalone SQLite file
    db_p = Path(resolved["db_path"]).resolve(strict=True)
    if thumbnails_dir_override.strip():
        thumbs_p = _resolve_source_thumbnails_dir(db_p, custom_thumbs_dir=thumbnails_dir_override)
    elif resolved.get("thumbnails_dir"):
        tp_cand = Path(str(resolved["thumbnails_dir"])).resolve(strict=False)
        thumbs_p = tp_cand if tp_cand.is_dir() else None
    else:
        thumbs_p = _resolve_source_thumbnails_dir(db_p)

    avail_tcnt = int(resolved.get("thumbnail_files_available") or 0)
    if thumbnails_dir_override.strip() and thumbs_p is not None:
        avail_tcnt = _count_files_and_bytes(thumbs_p, max_files=25_000)[0]

    def _read_disk_thumb(tname: str) -> bytes | None:
        if thumbs_p is None or not tname:
            return None
        cand_f = (thumbs_p / Path(tname).name).resolve(strict=False)
        try:
            cand_f.relative_to(thumbs_p.resolve(strict=False))
            if cand_f.is_file() and not cand_f.is_symlink():
                return cand_f.read_bytes()
        except (ValueError, OSError):
            return None
        return None

    sconn = _open_readonly_sqlite(db_p)
    try:
        extracted_preview = _extract_preview_from_readonly_sqlite(
            conn,
            sconn,
            read_thumb_bytes_fn=_read_disk_thumb,
            available_thumb_files_count=avail_tcnt,
        )
    finally:
        sconn.close()

    return {
        "ok": True,
        "source": {
            "source_kind": kind,
            "source_path": resolved["path"],
            "version_label": resolved["version_label"],
            "app_version": resolved.get("app_version") or "",
            "build_number": resolved.get("build_number"),
            "db_path": str(db_p),
            "db_size_bytes": int(resolved.get("size_bytes") or 0),
            "thumbnails_dir": str(thumbs_p) if thumbs_p else "",
        },
        **extracted_preview,
    }


def _copy_missing_onnx_and_custom_face_crops(
    *,
    models_dir: Path | None = None,
    custom_faces_dir: Path | None = None,
    default_thumbs_dir: Path | None = None,
) -> dict[str, int]:
    """Copy any `.onnx` face weights (and external face crops if stored outside `thumbnails/faces`) during manual load."""
    extra = {"onnx_models_copied": 0}
    if models_dir is not None and models_dir.is_dir() and not models_dir.is_symlink():
        active_m = Path(config.MODELS_DIR).resolve(strict=False)
        if _norm_key(models_dir) != _norm_key(active_m):
            try:
                for entry in sorted(models_dir.iterdir()):
                    if entry.is_file() and not entry.is_symlink() and entry.suffix.lower() == ".onnx":
                        active_m.mkdir(parents=True, exist_ok=True)
                        dst = active_m / entry.name
                        if not dst.exists():
                            shutil.copy2(entry, dst)
                            extra["onnx_models_copied"] += 1
            except OSError:
                pass

    if (
        custom_faces_dir is not None
        and custom_faces_dir.is_dir()
        and not custom_faces_dir.is_symlink()
        and (default_thumbs_dir is None or not is_path_inside_app_folder(custom_faces_dir, default_thumbs_dir))
    ):
        active_fc = Path(config.FACE_CROPS_DIR).resolve(strict=False)
        if _norm_key(custom_faces_dir) != _norm_key(active_fc):
            try:
                for entry in custom_faces_dir.iterdir():
                    if entry.is_file() and not entry.is_symlink() and entry.suffix.lower() in {".jpg", ".jpeg", ".png"}:
                        active_fc.mkdir(parents=True, exist_ok=True)
                        dst = active_fc / entry.name
                        if not dst.exists():
                            shutil.copy2(entry, dst)
            except OSError:
                pass
    return extra


def execute_manual_load_old_version_data(
    conn: sqlite3.Connection,
    *,
    source_spec: str,
    thumbnails_dir_override: str = "",
    extra_search_dir: str = "",
    confirmed: bool = False,
) -> dict[str, Any]:
    """Execute a user-confirmed manual load from an older anansi version folder, `.sqlite3`, or `.zip` (`F-85`)."""
    import tempfile
    from .db_importer import import_sqlite_database

    if not confirmed:
        raise ValueError("Please generate and confirm the old-version data preview before initiating the load.")

    resolved = resolve_old_version_data_source(source_spec, extra_search_dir=extra_search_dir)
    kind = resolved["source_kind"]

    if kind == "version_zip":
        zip_p = Path(resolved["path"]).resolve(strict=True)
        db_member = str(resolved["db_member"])
        data_prefix = db_member.rsplit("/", 1)[0] + "/" if "/" in db_member else ""

        with zipfile.ZipFile(zip_p, "r") as zf, tempfile.TemporaryDirectory() as tmp_d:
            tmp_root = Path(tmp_d).resolve(strict=True)
            for info in zf.infolist():
                raw_m = info.filename.replace("\\", "/")
                if not raw_m or raw_m.startswith("/") or ".." in raw_m.split("/"):
                    raise ValueError(f"Unsafe archive path rejected: {info.filename!r}")
                unix_ft = (info.external_attr >> 16) & 0o170000
                if unix_ft == 0o120000:
                    raise ValueError(f"Symbolic link in archive rejected: {info.filename!r}")
                if data_prefix and not raw_m.startswith(data_prefix):
                    continue
                rel_sub = raw_m[len(data_prefix):] if data_prefix else raw_m
                if not rel_sub:
                    continue
                dst_p = (tmp_root / rel_sub).resolve(strict=False)
                dst_p.relative_to(tmp_root)
                if info.is_dir() or raw_m.endswith("/"):
                    dst_p.mkdir(parents=True, exist_ok=True)
                else:
                    dst_p.parent.mkdir(parents=True, exist_ok=True)
                    with zf.open(info, "r") as sfh, dst_p.open("wb") as dfh:
                        shutil.copyfileobj(sfh, dfh, length=128 * 1024)

            tmp_db = tmp_root / Path(db_member).name
            tmp_thumbs = tmp_root / "thumbnails"
            thumbs_arg = thumbnails_dir_override.strip() or (str(tmp_thumbs) if tmp_thumbs.is_dir() else "")
            imp_res = import_sqlite_database(
                conn,
                str(tmp_db),
                thumbnails_dir_override=thumbs_arg,
                is_startup_auto=False,
            )
            extra_m = _copy_missing_onnx_and_custom_face_crops(models_dir=tmp_root / "models")
    else:
        db_p = Path(resolved["db_path"]).resolve(strict=True)
        thumbs_arg = thumbnails_dir_override.strip() or str(resolved.get("thumbnails_dir") or "")
        imp_res = import_sqlite_database(
            conn,
            str(db_p),
            thumbnails_dir_override=thumbs_arg,
            is_startup_auto=False,
        )
        extra_m = _copy_missing_onnx_and_custom_face_crops(
            models_dir=Path(resolved["models_dir"]) if resolved.get("models_dir") else None,
            custom_faces_dir=Path(resolved["face_crops_dir"]) if resolved.get("face_crops_dir") else None,
            default_thumbs_dir=Path(thumbs_arg) if thumbs_arg else None,
        )

    record_user_event(
        conn,
        action_type="molt_old_version_loaded",
        category="system",
        summary=(
            f"Manual-loaded old version “{resolved['version_label']}” ({resolved['filename']}): "
            f"+{imp_res.get('tags_imported', 0)} tags, "
            f"+{imp_res.get('relationships_imported', 0)} Rel-*, "
            f"+{imp_res.get('media_imported', 0)} new / {imp_res.get('media_merged', 0)} merged media, "
            f"{imp_res.get('thumbnails_copied', 0)} cover(s), "
            f"{imp_res.get('storyboard_frames_copied', 0)} storyboard frame(s)"
        ),
        payload={
            "source_kind": kind,
            "source_path": resolved["path"],
            "version_label": resolved["version_label"],
            "backup_file": imp_res.get("backup_file"),
        },
    )

    return {
        **imp_res,
        **extra_m,
        "source": {
            "source_kind": kind,
            "source_path": resolved["path"],
            "version_label": resolved["version_label"],
            "filename": resolved["filename"],
        },
    }
