"""Environment variables, custom asset storage paths, safe migration & scan exclusions (Feature F-68).

Allows users to configure where `anansi` stores its runtime assets—via `⚙ Config`
(`anansi_env.json`) or OS `ANANSI_*` environment variables—including:
  - `data_dir` (`ANANSI_DATA_DIR`)
  - `db_path` (`ANANSI_DB_PATH`)
  - `thumbnails_dir` (`ANANSI_THUMBNAILS_DIR`)
  - `face_crops_dir` (`ANANSI_FACE_CROPS_DIR`)
  - `models_dir` (`ANANSI_MODELS_DIR`)
  - `backups_dir` (`ANANSI_BACKUPS_DIR`)
  - `exports_dir` (`ANANSI_EXPORTS_DIR`)
  - `import_staging_dir` (`ANANSI_IMPORT_STAGING_DIR`)
  - `recycle_fallback_dir` (`ANANSI_RECYCLE_FALLBACK_DIR`)

Enforces 100% local-disk storage (`CS-02`), supports atomic asset & SQLite online-backup
copy migration, and computes canonical directory exclusions so `scanner.py` automatically
ignores any asset directory placed inside a `📚 Catalog` folder (`US-68.2`).
"""

from __future__ import annotations

import json
import os
import shutil
import sqlite3
from pathlib import Path
from typing import Any

from . import config
from .db import connect_db, db_session, initialize_database
from .face_engine import FACE_INDEX_LOCK, FACE_INDEX_STATE
from .scanner import SCAN_LOCK, SCAN_STATE, local_storage_check
from .users import record_user_event
from .video_fingerprints import VIDEO_INDEX_LOCK, VIDEO_INDEX_STATE

ASSET_SPECS: tuple[dict[str, str], ...] = (
    {
        "key": "data_dir",
        "label": "Data Root Directory",
        "kind": "dir",
        "description": "Base folder for default asset subdirectories when not overridden individually.",
    },
    {
        "key": "db_path",
        "label": "SQLite Catalog Database",
        "kind": "db_file",
        "description": "Primary anansi.sqlite3 catalog file (or a folder path to place anansi.sqlite3 inside).",
    },
    {
        "key": "thumbnails_dir",
        "label": "Thumbnails & Video Storyboards",
        "kind": "dir",
        "description": "Cover thumbnails and multi-frame video storyboards (512 KB/file budget).",
    },
    {
        "key": "face_crops_dir",
        "label": "112×112 Face Crops Cache",
        "kind": "dir",
        "description": "Detected & confirmed 112×112 face crop JPEGs for Koh.",
    },
    {
        "key": "models_dir",
        "label": "Local .onnx Neural Models",
        "kind": "dir",
        "description": "Optional offline YuNet / SFace .onnx face weights.",
    },
    {
        "key": "backups_dir",
        "label": "SQLite Safety Backups",
        "kind": "dir",
        "description": "Automatic pre-import timestamped SQLite database backups.",
    },
    {
        "key": "exports_dir",
        "label": "JSON & CSV Snapshot Exports",
        "kind": "dir",
        "description": "Saved catalog CSVs and full JSON taxonomy/metadata snapshots.",
    },
    {
        "key": "import_staging_dir",
        "label": "DB Import Staging Folder",
        "kind": "dir",
        "description": "Temporary local staging folder for browser-picked .sqlite3 imports.",
    },
    {
        "key": "recycle_fallback_dir",
        "label": "Fallback Trash Directory",
        "kind": "dir",
        "description": "Fallback local Trash location when cross-folder quarantine is needed.",
    },
)

ASSET_KEYS: tuple[str, ...] = tuple(spec["key"] for spec in ASSET_SPECS)
SQLITE_VALID_SUFFIXES = {".sqlite3", ".sqlite", ".db"}


def _norm_key(p: Path) -> str:
    return os.path.normcase(str(p.resolve(strict=False)))


def _is_same_or_subpath(child: Path, parent: Path) -> bool:
    c_key = _norm_key(child)
    p_key = _norm_key(parent).rstrip("\\/")
    if c_key == p_key:
        return True
    return c_key.startswith(p_key + os.sep)


def _active_env_config_file() -> Path:
    env_override = os.environ.get("ANANSI_ENV_CONFIG", "").strip()
    if env_override:
        return Path(env_override).expanduser().resolve(strict=False)
    return Path(config.ENV_CONFIG_PATH).resolve(strict=False)


def read_saved_env_file_overrides() -> dict[str, str]:
    """Read user-configured path overrides from `anansi_env.json` if present."""
    cfg_file = _active_env_config_file()
    if not cfg_file.is_file():
        return {}
    try:
        raw = json.loads(cfg_file.read_text(encoding="utf-8"))
        paths_obj = raw.get("paths", raw) if isinstance(raw, dict) else {}
        if not isinstance(paths_obj, dict):
            return {}
        out: dict[str, str] = {}
        for k in ASSET_KEYS:
            val = str(paths_obj.get(k) or "").strip()
            if val:
                out[k] = val
        return out
    except Exception:
        return {}


def _normalize_single_path_input(key: str, raw_value: str) -> Path:
    text = str(raw_value or "").strip()
    if not text:
        raise ValueError(f"Path for {key} cannot be empty.")
    expanded = Path(text).expanduser()
    if not expanded.is_absolute():
        expanded = (config.APP_DIR / expanded)
    resolved = expanded.resolve(strict=False)

    if key == "db_path":
        # Allow users to supply either a file path (`.../anansi.sqlite3`) or a folder path (`.../db_folder`)
        if resolved.is_dir() or resolved.suffix.lower() not in SQLITE_VALID_SUFFIXES:
            if resolved.suffix == "":
                resolved = resolved / "anansi.sqlite3"
            else:
                raise ValueError(
                    "db_path must end in .sqlite3, .sqlite, or .db (or specify a folder path)."
                )
    else:
        if resolved.exists() and resolved.is_file():
            raise ValueError(f"{key} must be a directory path, not an existing file: {resolved}")

    probe_dir = resolved.parent if key == "db_path" else resolved
    storage_err = local_storage_check(probe_dir)
    if storage_err:
        raise ValueError(f"{key} rejected: {storage_err}")

    # Prevent pointing asset directories at bundled application code or static UI assets
    app_root = config.APP_DIR.resolve(strict=False)
    static_root = config.STATIC_DIR.resolve(strict=False)
    core_root = (app_root / "anansi_core").resolve(strict=False)
    target_dir_for_guard = resolved.parent if key == "db_path" else resolved
    if _norm_key(target_dir_for_guard) == _norm_key(app_root):
        raise ValueError(f"{key} cannot be the application code root ({app_root}); choose a subfolder.")
    if _is_same_or_subpath(target_dir_for_guard, static_root) or _is_same_or_subpath(target_dir_for_guard, core_root):
        raise ValueError(f"{key} cannot be placed inside bundled application code/static folders.")

    return resolved


def resolve_effective_environment(
    file_overrides: dict[str, str] | None = None,
    *,
    base_default_data_dir: Path | None = None,
) -> tuple[dict[str, Path], dict[str, str]]:
    """Compute `(resolved_paths, source_by_key)` honoring `OS Env > anansi_env.json > Default`."""
    saved = file_overrides if file_overrides is not None else read_saved_env_file_overrides()
    os_overrides: dict[str, str] = {}
    for k, env_name in config.ENV_VAR_MAP.items():
        ev = os.environ.get(env_name, "").strip()
        if ev:
            os_overrides[k] = ev

    # 1. Resolve `data_dir` first so unspecified child paths inherit from custom `data_dir`!
    default_root = Path(base_default_data_dir).resolve() if base_default_data_dir is not None else (config.APP_DIR / "data").resolve()
    sources: dict[str, str] = {}
    if "data_dir" in os_overrides:
        eff_data_dir = _normalize_single_path_input("data_dir", os_overrides["data_dir"])
        sources["data_dir"] = "os_env"
    elif "data_dir" in saved:
        eff_data_dir = _normalize_single_path_input("data_dir", saved["data_dir"])
        sources["data_dir"] = "config_file"
    else:
        eff_data_dir = default_root
        sources["data_dir"] = "default"

    derived_defaults = config.compute_default_paths_for_data_dir(eff_data_dir)
    resolved: dict[str, Path] = {"data_dir": eff_data_dir}

    # 2. Resolve `thumbnails_dir` before `face_crops_dir` so default face crops follow custom `thumbnails_dir/faces`
    for k in (
        "db_path",
        "thumbnails_dir",
        "face_crops_dir",
        "models_dir",
        "backups_dir",
        "exports_dir",
        "import_staging_dir",
        "recycle_fallback_dir",
    ):
        if k == "face_crops_dir":
            fallback_path = resolved["thumbnails_dir"] / "faces"
        else:
            fallback_path = derived_defaults[k]

        if k in os_overrides:
            resolved[k] = _normalize_single_path_input(k, os_overrides[k])
            sources[k] = "os_env"
        elif k in saved:
            resolved[k] = _normalize_single_path_input(k, saved[k])
            sources[k] = "config_file"
        else:
            resolved[k] = fallback_path.resolve(strict=False)
            sources[k] = "inherited_data_dir" if sources["data_dir"] != "default" else "default"

    return resolved, sources


def load_startup_environment_config() -> dict[str, Path]:
    """Load `anansi_env.json` + `ANANSI_*` environment variables on server boot (`T-68.1.1`)."""
    try:
        resolved, _ = resolve_effective_environment()
        config.apply_resolved_environment_paths(resolved)
        return resolved
    except Exception as exc:
        print(f"Warning: Ignoring invalid environment path override ({exc}); using defaults.")
        defaults = config.compute_default_paths_for_data_dir()
        config.apply_resolved_environment_paths(defaults)
        return defaults


def get_current_runtime_paths() -> dict[str, Path]:
    """Snapshot currently active runtime paths from `anansi_core.config`."""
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


def get_excluded_environment_dirs_for_scan_root(scan_root: Path | None = None) -> set[str]:
    """Return normalized directory paths of all environment asset folders to exclude when scanning `scan_root` (US-68.2).

    Includes every active asset directory (`DATA_DIR`, `THUMBNAILS_DIR`, `FACE_CROPS_DIR`,
    `MODELS_DIR`, `BACKUPS_DIR`, `EXPORTS_DIR`, `IMPORT_STAGING_DIR`, `RECYCLE_FALLBACK_DIR`,
    and `DB_PATH.parent`). When `scan_root` is provided, only directories that are strict
    subdirectories of `scan_root` are returned—so placing `anansi.sqlite3` directly in
    `scan_root` or using a parent directory never accidentally excludes `scan_root` itself.
    """
    runtime = get_current_runtime_paths()
    candidate_dirs: list[Path] = [
        runtime["data_dir"],
        runtime["thumbnails_dir"],
        runtime["face_crops_dir"],
        runtime["models_dir"],
        runtime["backups_dir"],
        runtime["exports_dir"],
        runtime["import_staging_dir"],
        runtime["recycle_fallback_dir"],
        runtime["db_path"].parent,
    ]
    root_resolved = scan_root.resolve(strict=False) if scan_root is not None else None
    root_key = _norm_key(root_resolved) if root_resolved is not None else ""

    excluded: set[str] = set()
    for dpath in candidate_dirs:
        d_res = dpath.resolve(strict=False)
        d_key = _norm_key(d_res)
        if root_resolved is not None:
            if d_key == root_key:
                continue
            if not _is_same_or_subpath(d_res, root_resolved):
                continue
        excluded.add(d_key)
    return excluded


def _measure_path_disk_usage(target: Path, kind: str) -> dict[str, int | bool]:
    if kind == "db_file":
        total_b = 0
        f_cnt = 0
        for cand in (
            target,
            Path(f"{target}-wal"),
            Path(f"{target}-shm"),
        ):
            try:
                if cand.is_file():
                    total_b += int(cand.stat().st_size)
                    f_cnt += 1
            except OSError:
                pass
        return {"exists": target.is_file(), "file_count": f_cnt, "total_bytes": total_b}

    if not target.is_dir():
        return {"exists": False, "file_count": 0, "total_bytes": 0}
    total_b = 0
    f_cnt = 0
    try:
        for root_d, _, files in os.walk(target, followlinks=False):
            for fn in files:
                fp = Path(root_d) / fn
                try:
                    if not fp.is_symlink():
                        total_b += int(fp.stat().st_size)
                        f_cnt += 1
                except OSError:
                    pass
    except OSError:
        pass
    return {"exists": True, "file_count": f_cnt, "total_bytes": total_b}


def get_environment_status(conn: sqlite3.Connection) -> dict[str, Any]:
    """Return enriched environment path configuration, disk usage, and Catalog scan-exclusion matches."""
    runtime = get_current_runtime_paths()
    saved_overrides = read_saved_env_file_overrides()
    _, sources = resolve_effective_environment(saved_overrides)
    app_defaults = config.compute_default_paths_for_data_dir(config.APP_DIR / "data")

    cat_rows = conn.execute("SELECT id, name, root_path FROM catalogs ORDER BY name COLLATE NOCASE ASC").fetchall()
    catalogs = [
        {"id": int(r["id"]), "name": str(r["name"]), "root_path": Path(str(r["root_path"])).resolve(strict=False)}
        for r in cat_rows
        if str(r["root_path"] or "").strip()
    ]
    lib_root_setting = conn.execute("SELECT value FROM settings WHERE key = 'library_root'").fetchone()
    if lib_root_setting and str(lib_root_setting["value"] or "").strip():
        lr_p = Path(str(lib_root_setting["value"]).strip()).resolve(strict=False)
        if not any(_norm_key(c["root_path"]) == _norm_key(lr_p) for c in catalogs):
            catalogs.append({"id": 0, "name": lr_p.name or "Scanned Root", "root_path": lr_p})

    items_out: list[dict[str, Any]] = []
    for spec in ASSET_SPECS:
        k = spec["key"]
        cur_p = runtime[k]
        def_p = app_defaults[k]
        env_var = config.ENV_VAR_MAP[k]
        os_val = os.environ.get(env_var, "").strip()
        src = "os_env" if os_val else ("config_file" if k in saved_overrides else sources.get(k, "default"))

        # Check whether this asset path (or its parent directory for db_path) is a subdirectory of any Catalog!
        dir_to_check = cur_p.parent if spec["kind"] == "db_file" else cur_p
        excluded_in_catalogs: list[str] = []
        for cat in catalogs:
            c_root = cat["root_path"]
            if _norm_key(dir_to_check) != _norm_key(c_root) and _is_same_or_subpath(dir_to_check, c_root):
                excluded_in_catalogs.append(cat["name"])

        usage = _measure_path_disk_usage(cur_p, spec["kind"])
        items_out.append(
            {
                "key": k,
                "label": spec["label"],
                "kind": spec["kind"],
                "description": spec["description"],
                "env_var": env_var,
                "os_env_value": os_val,
                "saved_override": saved_overrides.get(k, ""),
                "active_path": str(cur_p),
                "default_path": str(def_p),
                "source": src,
                "is_custom": _norm_key(cur_p) != _norm_key(def_p),
                "excluded_in_catalogs": excluded_in_catalogs,
                **usage,
            }
        )

    return {
        "env_config_file": str(_active_env_config_file()),
        "has_saved_config_file": _active_env_config_file().is_file(),
        "items": items_out,
    }


def _ensure_no_background_workers_running() -> None:
    with SCAN_LOCK:
        if SCAN_STATE.get("running"):
            raise ValueError("Wait for the active folder scan to finish before changing storage paths.")
    with VIDEO_INDEX_LOCK:
        if VIDEO_INDEX_STATE.get("running"):
            raise ValueError("Pause or finish video fingerprint indexing before changing storage paths.")
    with FACE_INDEX_LOCK:
        if FACE_INDEX_STATE.get("running"):
            raise ValueError("Pause or finish face indexing before changing storage paths.")


def _copy_directory_contents_non_destructive(
    src_dir: Path,
    dst_dir: Path,
    *,
    skip_subtrees: list[Path] | None = None,
) -> int:
    """Copy files from `src_dir` into `dst_dir` without overwriting existing newer files."""
    if not src_dir.is_dir() or _norm_key(src_dir) == _norm_key(dst_dir):
        return 0
    if _is_same_or_subpath(dst_dir, src_dir):
        # Snapshot source file list before creating files inside a child destination
        skip_list = [*(skip_subtrees or []), dst_dir]
    else:
        skip_list = list(skip_subtrees or [])

    files_to_copy: list[tuple[Path, Path]] = []
    for root_d, dirs, files in os.walk(src_dir, topdown=True, followlinks=False):
        root_p = Path(root_d)
        dirs[:] = [
            d for d in dirs
            if not any(_is_same_or_subpath(root_p / d, sk) for sk in skip_list)
        ]
        if any(_is_same_or_subpath(root_p, sk) for sk in skip_list):
            continue
        rel_root = root_p.relative_to(src_dir)
        for fn in files:
            s_file = root_p / fn
            if s_file.is_symlink() or fn.startswith(".tmp_"):
                continue
            files_to_copy.append((s_file, dst_dir / rel_root / fn))

    copied = 0
    for s_file, d_file in files_to_copy:
        try:
            d_file.parent.mkdir(parents=True, exist_ok=True)
            if not d_file.exists():
                shutil.copy2(s_file, d_file)
                copied += 1
        except OSError:
            pass
    return copied


def _backup_sqlite_file_online(src_db: Path, dst_db: Path) -> bool:
    """Atomically snapshot `src_db` (including WAL state) to `dst_db` via SQLite's online backup API."""
    if not src_db.is_file() or _norm_key(src_db) == _norm_key(dst_db):
        return False
    dst_db.parent.mkdir(parents=True, exist_ok=True)
    if dst_db.is_file() and dst_db.stat().st_size >= 4096:
        # Destination already holds an existing SQLite database; do not clobber it!
        return False
    s_conn = sqlite3.connect(str(src_db), timeout=30)
    d_conn = sqlite3.connect(str(dst_db), timeout=30)
    try:
        s_conn.backup(d_conn)
        return True
    finally:
        d_conn.close()
        s_conn.close()


def _quarantine_stray_media_inside_asset_dirs(conn: sqlite3.Connection) -> int:
    """Mark any previously indexed `media` rows residing inside active asset directories as `missing = 1`."""
    cat_rows = conn.execute("SELECT root_path FROM catalogs").fetchall()
    roots = [Path(str(r["root_path"])).resolve(strict=False) for r in cat_rows if str(r["root_path"] or "").strip()]
    lr_row = conn.execute("SELECT value FROM settings WHERE key = 'library_root'").fetchone()
    if lr_row and str(lr_row["value"] or "").strip():
        roots.append(Path(str(lr_row["value"]).strip()).resolve(strict=False))

    excluded_keys: set[str] = set()
    for r in roots:
        excluded_keys.update(get_excluded_environment_dirs_for_scan_root(r))
    if not excluded_keys:
        return 0

    active_rows = conn.execute(
        "SELECT id, path_key FROM media WHERE missing = 0 AND recycled = 0"
    ).fetchall()
    to_hide: list[int] = []
    for mrow in active_rows:
        pk = str(mrow["path_key"] or "")
        if any(pk == exk or pk.startswith(exk + os.sep) for exk in excluded_keys):
            to_hide.append(int(mrow["id"]))

    if to_hide:
        for off in range(0, len(to_hide), 500):
            chunk = to_hide[off: off + 500]
            ph = ",".join("?" for _ in chunk)
            conn.execute(f"UPDATE media SET missing = 1 WHERE id IN ({ph})", chunk)
    return len(to_hide)


def update_environment_paths(
    *,
    proposed_paths: dict[str, Any] | None = None,
    copy_existing: bool = True,
    reset_to_defaults: bool = False,
) -> dict[str, Any]:
    """Validate, optionally copy/migrate assets, persist `anansi_env.json`, and rebind `config.*` (`US-68.1`)."""
    _ensure_no_background_workers_running()
    before_paths = get_current_runtime_paths()
    app_defaults = config.compute_default_paths_for_data_dir(config.APP_DIR / "data")

    # Reject setting any asset directory EQUAL to a registered Catalog's root directory itself
    existing_catalog_roots: list[tuple[str, Path]] = []
    if before_paths["db_path"].is_file():
        with db_session() as conn:
            for r in conn.execute("SELECT name, root_path FROM catalogs").fetchall():
                rp = str(r["root_path"] or "").strip()
                if rp:
                    existing_catalog_roots.append((str(r["name"]), Path(rp).resolve(strict=False)))

    if reset_to_defaults:
        new_saved: dict[str, str] = {}
    else:
        incoming = proposed_paths if isinstance(proposed_paths, dict) else {}
        current_saved = read_saved_env_file_overrides()
        merged_raw = dict(current_saved)
        for k in ASSET_KEYS:
            if k in incoming:
                val = str(incoming.get(k) or "").strip()
                if not val:
                    merged_raw.pop(k, None)
                else:
                    norm_p = _normalize_single_path_input(k, val)
                    # Only store in anansi_env.json if it differs from the bare out-of-the-box default
                    if _norm_key(norm_p) == _norm_key(app_defaults[k]) and k != "data_dir":
                        merged_raw.pop(k, None)
                    elif k == "data_dir" and _norm_key(norm_p) == _norm_key(app_defaults["data_dir"]):
                        merged_raw.pop("data_dir", None)
                    else:
                        merged_raw[k] = str(norm_p)
        new_saved = merged_raw

    next_paths, _ = resolve_effective_environment(new_saved, base_default_data_dir=app_defaults["data_dir"])

    for k, target_p in next_paths.items():
        if k == "db_path":
            continue
        for cat_name, cat_root in existing_catalog_roots:
            if _norm_key(target_p) == _norm_key(cat_root):
                raise ValueError(
                    f"{k} cannot be the root folder of Catalog “{cat_name}” ({cat_root}); "
                    f"choose a subdirectory inside it (e.g. {cat_root / '.anansi_assets'}) or an external folder."
                )

    # Ensure target directories exist on local disk
    for k, target_p in next_paths.items():
        if k == "db_path":
            target_p.parent.mkdir(parents=True, exist_ok=True)
        else:
            target_p.mkdir(parents=True, exist_ok=True)

    copied_files = 0
    db_migrated = False
    if copy_existing:
        # Copy directory assets (skip face_crops_dir when copying thumbnails_dir so face_crops_dir copies cleanly once)
        for dir_key in (
            "thumbnails_dir",
            "face_crops_dir",
            "models_dir",
            "backups_dir",
            "exports_dir",
            "import_staging_dir",
            "recycle_fallback_dir",
        ):
            skip_subs = [before_paths["face_crops_dir"]] if dir_key == "thumbnails_dir" else None
            copied_files += _copy_directory_contents_non_destructive(
                before_paths[dir_key],
                next_paths[dir_key],
                skip_subtrees=skip_subs,
            )

        if _norm_key(before_paths["db_path"]) != _norm_key(next_paths["db_path"]):
            db_migrated = _backup_sqlite_file_online(before_paths["db_path"], next_paths["db_path"])

    # Write or remove `anansi_env.json` atomically
    cfg_file = _active_env_config_file()
    if new_saved:
        cfg_file.parent.mkdir(parents=True, exist_ok=True)
        tmp_cfg = cfg_file.parent / f".tmp_{os.getpid()}_{cfg_file.name}"
        tmp_cfg.write_text(
            json.dumps({"schema": "anansi-env-v1", "paths": new_saved}, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        tmp_cfg.replace(cfg_file)
    elif cfg_file.is_file():
        try:
            cfg_file.unlink()
        except OSError:
            pass

    # Atomically rebind runtime `config.*` paths and initialize target SQLite database
    config.apply_resolved_environment_paths(next_paths)
    initialize_database()

    conn = connect_db()
    try:
        hidden_strays = _quarantine_stray_media_inside_asset_dirs(conn)
        changed_keys = [
            k for k in ASSET_KEYS if _norm_key(before_paths[k]) != _norm_key(next_paths[k])
        ]
        action_summary = (
            "Reset environment asset storage paths to defaults"
            if reset_to_defaults
            else f"Updated environment asset storage paths ({', '.join(changed_keys) or 'verified current paths'})"
        )
        record_user_event(
            conn,
            action_type="environment_paths_updated",
            category="system",
            quantity=max(1, len(changed_keys)),
            summary=(
                f"{action_summary}"
                + (f" · copied {copied_files} asset file(s)" if copied_files else "")
                + (" · migrated SQLite DB" if db_migrated else "")
            ),
            payload={
                "changed_keys": changed_keys,
                "copied_files": copied_files,
                "db_migrated": db_migrated,
                "quarantined_stray_media": hidden_strays,
                "reset_to_defaults": reset_to_defaults,
            },
        )
        conn.commit()
        status_payload = get_environment_status(conn)
    finally:
        conn.close()

    return {
        "ok": True,
        "changed_keys": changed_keys,
        "copied_files": copied_files,
        "db_migrated": db_migrated,
        "quarantined_stray_media": hidden_strays,
        **status_payload,
    }
