"""Runtime paths, media/static MIME registries, and validation constants.

All mutable data paths (`DATA_DIR`, `DB_PATH`, `THUMBNAILS_DIR`, etc.) live on
this module and can be redirected atomically via `configure_data_dir()` for
isolated testing while defaulting to `<app_root>/data/`.
"""

from __future__ import annotations

import json
import mimetypes
import re
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent.parent
STATIC_DIR = APP_DIR / "static"
DATA_DIR = APP_DIR / "data"
PROJECT_TRACKER_PATH = APP_DIR / "project_tracker.json"
ENV_CONFIG_PATH = APP_DIR / "anansi_env.json"
THUMBNAILS_DIR = DATA_DIR / "thumbnails"
FACE_CROPS_DIR = THUMBNAILS_DIR / "faces"
MODELS_DIR = DATA_DIR / "models"
RECYCLE_FALLBACK_DIR = DATA_DIR / "recycle_bin"
IMPORT_STAGING_DIR = DATA_DIR / "import"
BACKUPS_DIR = DATA_DIR / "backups"
EXPORTS_DIR = DATA_DIR / "exports"
RECYCLE_DIR_NAME = ".anansi_recycle"

# Default SQLite catalog file for anansi, plus the pre-rebrand filename so
# existing local libraries migrate seamlessly on first launch (US-9.1).
DB_PATH = DATA_DIR / "anansi.sqlite3"
LEGACY_DB_PATH = DATA_DIR / "media_catalog.sqlite3"

APP_VERSION = "22.11.0"
DEFAULT_USERNAME = "Quix"
LAUNCHER_BRAND_NAME = "Molt"
LAUNCHER_TAGLINE = "Shed the old shell · carry your web forward"


_VERSION_CACHE: dict[str, object] = {"path": "", "mtime_ns": -1, "version": ""}
_WHICH_CACHE: dict[str, tuple[float, bool]] = {}


def which_cached(binary_name: str, ttl_sec: float = 60.0) -> bool:
    """Cached `shutil.which()` check to avoid scanning OS `PATH` repeatedly on `/api/config` (B-009)."""
    import shutil
    import time as _time
    now = _time.monotonic()
    hit = _WHICH_CACHE.get(binary_name)
    if hit is not None and (now - hit[0]) < ttl_sec:
        return hit[1]
    found = shutil.which(binary_name) is not None
    _WHICH_CACHE[binary_name] = (now, found)
    return found


def get_app_version() -> str:
    """Return the authoritative application version synchronized with project_tracker.json (mtime-cached, B-009)."""
    try:
        if PROJECT_TRACKER_PATH.is_file():
            st = PROJECT_TRACKER_PATH.stat()
            p_str = str(PROJECT_TRACKER_PATH)
            if _VERSION_CACHE["path"] == p_str and _VERSION_CACHE["mtime_ns"] == st.st_mtime_ns and _VERSION_CACHE["version"]:
                return str(_VERSION_CACHE["version"])
            with PROJECT_TRACKER_PATH.open("r", encoding="utf-8") as fh:
                head_chunk = fh.read(2048)
            m = re.search(r'"current_version"\s*:\s*"([^"]+)"', head_chunk)
            if m and m.group(1).strip():
                ver = m.group(1).strip()
            else:
                raw = json.loads(PROJECT_TRACKER_PATH.read_text(encoding="utf-8"))
                ver = str(raw.get("project", {}).get("current_version", "")).strip()
            if ver:
                _VERSION_CACHE["path"] = p_str
                _VERSION_CACHE["mtime_ns"] = st.st_mtime_ns
                _VERSION_CACHE["version"] = ver
                return ver
    except Exception:
        pass
    return APP_VERSION


# Tag priority bounds (US-3.1): 0 is highest priority, 999999 is lowest.
PRIORITY_MIN = 0
PRIORITY_MAX = 999_999
SYSTEM_RELATIONSHIPS_TAG_NAME = "Relationships"
TAG_NAME_MAX_LEN = 160
TAG_ABBREVIATION_MAX_LEN = 255

# Target width in pixels for generated video library thumbnails (US-5.2).
THUMBNAIL_TARGET_WIDTH = 400

# Strict maximum cumulative thumbnail storage per media file in bytes (512 KB, Feature F-46).
THUMBNAIL_MAX_BYTES_PER_FILE = 512 * 1024

# Supported metadata write modes on Rename/Move (Feature F-18).
VALID_METADATA_MODES = {"off", "xmp_sidecar", "embed"}
VALID_VISUAL_THEMES = {
    "obsidian_studio",
    "rainbow_pastel",
    "rgb_overdrive",
    "golden_twilight",
    "daylight_atelier",
    "emerald_canopy",
}


ENV_VAR_MAP: dict[str, str] = {
    "data_dir": "ANANSI_DATA_DIR",
    "db_path": "ANANSI_DB_PATH",
    "thumbnails_dir": "ANANSI_THUMBNAILS_DIR",
    "face_crops_dir": "ANANSI_FACE_CROPS_DIR",
    "models_dir": "ANANSI_MODELS_DIR",
    "backups_dir": "ANANSI_BACKUPS_DIR",
    "exports_dir": "ANANSI_EXPORTS_DIR",
    "import_staging_dir": "ANANSI_IMPORT_STAGING_DIR",
    "recycle_fallback_dir": "ANANSI_RECYCLE_FALLBACK_DIR",
}


def compute_default_paths_for_data_dir(base_data_dir: Path | None = None) -> dict[str, Path]:
    """Compute canonical default asset paths rooted under `base_data_dir` (or `<APP_DIR>/data`)."""
    d_root = Path(base_data_dir).resolve() if base_data_dir is not None else (APP_DIR / "data").resolve()
    thumbs = d_root / "thumbnails"
    return {
        "data_dir": d_root,
        "db_path": d_root / "anansi.sqlite3",
        "thumbnails_dir": thumbs,
        "face_crops_dir": thumbs / "faces",
        "models_dir": d_root / "models",
        "backups_dir": d_root / "backups",
        "exports_dir": d_root / "exports",
        "import_staging_dir": d_root / "import",
        "recycle_fallback_dir": d_root / "recycle_bin",
    }


def apply_resolved_environment_paths(paths_map: dict[str, Path]) -> None:
    """Atomically rebind all runtime asset path globals on `anansi_core.config`."""
    global DATA_DIR, THUMBNAILS_DIR, FACE_CROPS_DIR, MODELS_DIR, RECYCLE_FALLBACK_DIR
    global IMPORT_STAGING_DIR, BACKUPS_DIR, EXPORTS_DIR, DB_PATH, LEGACY_DB_PATH
    DATA_DIR = Path(paths_map["data_dir"]).resolve()
    DB_PATH = Path(paths_map["db_path"]).resolve()
    LEGACY_DB_PATH = DATA_DIR / "media_catalog.sqlite3"
    THUMBNAILS_DIR = Path(paths_map["thumbnails_dir"]).resolve()
    FACE_CROPS_DIR = Path(paths_map["face_crops_dir"]).resolve()
    MODELS_DIR = Path(paths_map["models_dir"]).resolve()
    BACKUPS_DIR = Path(paths_map["backups_dir"]).resolve()
    EXPORTS_DIR = Path(paths_map["exports_dir"]).resolve()
    IMPORT_STAGING_DIR = Path(paths_map["import_staging_dir"]).resolve()
    RECYCLE_FALLBACK_DIR = Path(paths_map["recycle_fallback_dir"]).resolve()


def configure_tracker_path(new_tracker_path: Path, workspace_root: Path | None = None) -> None:
    """Redirect PROJECT_TRACKER_PATH (and optional APP_DIR / ENV_CONFIG_PATH) for isolated tests."""
    global PROJECT_TRACKER_PATH, APP_DIR, ENV_CONFIG_PATH
    PROJECT_TRACKER_PATH = Path(new_tracker_path).resolve()
    if workspace_root is not None:
        APP_DIR = Path(workspace_root).resolve()
        ENV_CONFIG_PATH = APP_DIR / "anansi_env.json"


def configure_data_dir(new_data_dir: Path, env_config_path: Path | None = None) -> None:
    """Point all runtime SQLite, thumbnail, face-crop, model, import, backup, and recycle paths at new_data_dir."""
    global ENV_CONFIG_PATH
    resolved_data = Path(new_data_dir).resolve()
    apply_resolved_environment_paths(compute_default_paths_for_data_dir(resolved_data))
    if env_config_path is not None:
        ENV_CONFIG_PATH = Path(env_config_path).resolve()
    else:
        ENV_CONFIG_PATH = resolved_data.parent / "anansi_env.json"


# Media extension allowlists keep scanning focused on video and image files.
VIDEO_EXTENSIONS = {
    ".mp4", ".m4v", ".mov", ".mkv", ".avi", ".wmv", ".webm",
    ".mpg", ".mpeg", ".mpe", ".mpv", ".m2v", ".3gp", ".3g2",
    ".ts", ".mts", ".m2ts", ".ogv", ".vob", ".flv",
}
IMAGE_EXTENSIONS = {
    ".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp", ".tif",
    ".tiff", ".avif", ".heic", ".heif", ".svg",
}
ALL_MEDIA_EXTENSIONS = VIDEO_EXTENSIONS | IMAGE_EXTENSIONS

# Explicit local MIME mappings ensure vector logos (.svg), multi-size favicons
# (.ico), static UI bundles, and media containers resolve deterministically
# offline even on minimal OS installations (US-10.3).
EXTRA_MIME_TYPES = {
    ".mkv": "video/x-matroska",
    ".m4v": "video/mp4",
    ".mts": "video/mp2t",
    ".m2ts": "video/mp2t",
    ".ts": "video/mp2t",
    ".ogv": "video/ogg",
    ".webp": "image/webp",
    ".avif": "image/avif",
    ".heic": "image/heic",
    ".heif": "image/heif",
    ".svg": "image/svg+xml",
    ".ico": "image/x-icon",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".html": "text/html",
    ".css": "text/css",
    ".js": "application/javascript",
    ".json": "application/json",
}

# Cross-platform forbidden filename characters and Windows reserved device
# stems used when validating tag-prefixed or manual file renames (US-4.1.4).
FORBIDDEN_FILENAME_CHARS_RE = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
WINDOWS_RESERVED_STEMS = {
    "CON", "PRN", "AUX", "NUL",
    *{f"COM{i}" for i in range(1, 10)},
    *{f"LPT{i}" for i in range(1, 10)},
}


def resolve_mime_type(filename_or_ext: str) -> str:
    """Return a deterministic local MIME type for static assets and media."""
    suffix = (
        Path(filename_or_ext).suffix.lower()
        if "." in filename_or_ext and not filename_or_ext.startswith(".")
        else filename_or_ext.lower()
    )
    if suffix in EXTRA_MIME_TYPES:
        return EXTRA_MIME_TYPES[suffix]
    return mimetypes.guess_type(f"file{suffix}")[0] or "application/octet-stream"
