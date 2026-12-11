"""Startup & on-demand previous-version SQLite database & thumbnail importer (F-24, F-47, B-003).

Detects SQLite catalogs from earlier extracted versions of `anansi` or
`media_tagger` (including 2-level nested ZIP extractions like
`../anansi-v17/anansi/data/anansi.sqlite3`, `../anansi*/data/*.sqlite3`, and
`data/import/*.sqlite3`), opens source SQLite files safely read-only using
cross-platform RFC-8089 `Path.as_uri()` URIs (fixing Windows drive-letter
escaping), and merges catalogs, users, tags, hierarchies, priorities, media,
primary cover thumbnails, multi-frame video storyboards (`media_thumbnails`),
reactions, comments, smart filter presets, rename history, and settings.
"""

from __future__ import annotations

import os
import re
import shutil
import sqlite3
from pathlib import Path
from typing import Any

from . import config
from .catalogs import migrate_existing_roots_to_catalogs
from .db import get_setting, set_setting, utc_now
from .scanner import local_storage_check
from .users import record_user_event

SQLITE_MAGIC_HEADER = b"SQLite format 3\x00"


def _open_readonly_sqlite(src_path: Path) -> sqlite3.Connection:
    """Open `src_path` in read-only mode across Windows, macOS, and Linux (B-003)."""
    try:
        # Path.as_uri() produces `file:///C:/path/to/db.sqlite3` on Windows and
        # `file:///path/to/db.sqlite3` on POSIX without percent-encoding `C:`.
        uri = f"{src_path.resolve(strict=True).as_uri()}?mode=ro"
        conn = sqlite3.connect(uri, uri=True, timeout=15)
    except (OSError, ValueError, sqlite3.OperationalError):
        # Fallback direct read connection if filesystem rejects SQLite URI flags
        conn = sqlite3.connect(str(src_path), timeout=15)
    conn.row_factory = sqlite3.Row
    return conn


def _iter_sibling_version_dirs() -> list[Path]:
    """Return candidate sibling version folders (1-level and 2-level nested ZIP extractions)."""
    roots_to_scan: list[Path] = []
    p1 = config.APP_DIR.parent
    if p1.is_dir():
        roots_to_scan.append(p1)
        p2 = p1.parent
        if p2.is_dir() and p2 != p1:
            roots_to_scan.append(p2)

    found: list[Path] = []
    seen: set[str] = set()
    for base in roots_to_scan:
        try:
            entries = sorted(base.iterdir(), key=lambda p: p.stat().st_mtime, reverse=True)
        except OSError:
            continue
        for entry in entries:
            try:
                if not entry.is_dir() or entry.is_symlink():
                    continue
                low = entry.name.lower()
                if "anansi" not in low and "media_tagger" not in low:
                    continue
                for sub in (entry, entry / "anansi", entry / "media_tagger"):
                    if sub.is_dir() and not sub.is_symlink():
                        key = os.path.normcase(str(sub.resolve(strict=False)))
                        if key not in seen:
                            seen.add(key)
                            found.append(sub)
            except OSError:
                continue
    return found


def _resolve_source_thumbnails_dir(src_db_path: Path, custom_thumbs_dir: str = "") -> Path | None:
    """Locate the local `thumbnails/` directory associated with `src_db_path`."""
    if custom_thumbs_dir.strip():
        cand = Path(custom_thumbs_dir.strip()).expanduser()
        if cand.is_dir() and not cand.is_symlink() and local_storage_check(cand.resolve()) is None:
            return cand.resolve()
        raise ValueError("Custom thumbnails folder does not exist or is not on local storage.")

    active_thumbs_key = os.path.normcase(str(config.THUMBNAILS_DIR.resolve(strict=False)))

    # 1. Direct sibling/parent thumbnails directory next to the source DB
    for probe in (
        src_db_path.parent / "thumbnails",
        src_db_path.parent.parent / "thumbnails",
    ):
        try:
            if probe.is_dir() and not probe.is_symlink():
                res = probe.resolve()
                if os.path.normcase(str(res)) != active_thumbs_key and local_storage_check(res) is None:
                    return res
        except OSError:
            continue

    # 2. If importing an uploaded `.sqlite3` staged inside `data/import/`, probe
    #    sibling extracted version `data/thumbnails/` folders so browser-picked
    #    databases still automatically locate their companion thumbnails!
    try:
        is_staged = src_db_path.resolve().parent == config.IMPORT_STAGING_DIR.resolve()
    except OSError:
        is_staged = False
    if is_staged:
        for sib in _iter_sibling_version_dirs():
            probe = sib / "data" / "thumbnails"
            try:
                if probe.is_dir() and not probe.is_symlink():
                    res = probe.resolve()
                    if os.path.normcase(str(res)) != active_thumbs_key and local_storage_check(res) is None:
                        if any(f.is_file() for f in res.iterdir()):
                            return res
            except OSError:
                continue
    return None


def _peek_sqlite_counts(db_path: Path) -> dict[str, int]:
    """Read quick media & tag counts from a candidate SQLite database without mutating it."""
    counts = {"media_count": 0, "tag_count": 0}
    sconn: sqlite3.Connection | None = None
    try:
        sconn = _open_readonly_sqlite(db_path)
        tables = {
            r["name"]
            for r in sconn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        }
        if "media" in tables:
            counts["media_count"] = int(sconn.execute("SELECT COUNT(*) AS n FROM media").fetchone()["n"])
        if "tags" in tables:
            counts["tag_count"] = int(sconn.execute("SELECT COUNT(*) AS n FROM tags").fetchone()["n"])
    except Exception:
        pass
    finally:
        if sconn is not None:
            try:
                sconn.close()
            except Exception:
                pass
    return counts


_DISCOVERY_CACHE: dict[str, Any] = {"ts": 0.0, "root": "", "items": []}


def _fast_count_dir_files(directory: Path, cap: int = 50_000) -> int:
    cnt = 0
    try:
        with os.scandir(directory) as it:
            for entry in it:
                if entry.is_file(follow_symlinks=False):
                    cnt += 1
                    if cnt >= cap:
                        break
    except OSError:
        pass
    return cnt


def discover_previous_databases(*, force_refresh: bool = False, max_candidates: int = 24) -> list[dict[str, Any]]:
    """Scan local staging, 1-level, and 2-level sibling version folders for SQLite catalogs."""
    import time as _time
    active_key = os.path.normcase(str(config.DB_PATH.resolve(strict=False)))
    now_mono = _time.monotonic()
    if (
        not force_refresh
        and _DISCOVERY_CACHE["root"] == active_key
        and (now_mono - float(_DISCOVERY_CACHE["ts"])) < 10.0
    ):
        return list(_DISCOVERY_CACHE["items"])[:max_candidates]
    candidates: list[tuple[Path, str]] = []
    seen_keys: set[str] = set()

    def consider(path: Path, label: str = "") -> None:
        try:
            if not path.is_file() or path.is_symlink():
                return
            resolved = path.resolve(strict=True)
            pkey = os.path.normcase(str(resolved))
            if pkey == active_key or pkey in seen_keys:
                return
            if local_storage_check(resolved.parent) is not None:
                return
            with resolved.open("rb") as fh:
                if fh.read(16) != SQLITE_MAGIC_HEADER:
                    return
            seen_keys.add(pkey)
            folder_lbl = label or resolved.parent.parent.name
            candidates.append((resolved, folder_lbl))
        except OSError:
            pass

    # 1. Explicit staging folder: <DATA_DIR>/import/*.sqlite3 | *.db | *.sqlite
    if config.IMPORT_STAGING_DIR.is_dir():
        for pat in ("*.sqlite3", "*.db", "*.sqlite"):
            for f in sorted(config.IMPORT_STAGING_DIR.glob(pat)):
                consider(f, label="data/import")

    # 2. 1-level & 2-level sibling extracted version folders (e.g. ../anansi-v17/anansi/data/anansi.sqlite3)
    for sib in _iter_sibling_version_dirs():
        outer_lbl = (
            f"{sib.parent.name}/{sib.name}"
            if sib.name.lower() in {"anansi", "media_tagger"} and sib.parent != config.APP_DIR.parent
            else sib.name
        )
        consider(sib / "data" / "anansi.sqlite3", label=outer_lbl)
        consider(sib / "data" / "media_catalog.sqlite3", label=outer_lbl)

    results: list[dict[str, Any]] = []
    for cand, folder_lbl in candidates[:max_candidates]:
        try:
            stat = cand.stat()
            thumbs_dir = _resolve_source_thumbnails_dir(cand)
            thumb_file_count = _fast_count_dir_files(thumbs_dir) if thumbs_dir is not None else 0
            peek = _peek_sqlite_counts(cand)
            results.append(
                {
                    "path": str(cand),
                    "filename": cand.name,
                    "folder_label": folder_lbl,
                    "size_bytes": stat.st_size,
                    "mtime_ns": stat.st_mtime_ns,
                    "media_count": peek["media_count"],
                    "tag_count": peek["tag_count"],
                    "has_thumbnails_dir": thumbs_dir is not None,
                    "thumbnails_dir": str(thumbs_dir) if thumbs_dir else "",
                    "thumbnail_files_available": thumb_file_count,
                }
            )
        except OSError:
            continue
    _DISCOVERY_CACHE["ts"] = now_mono
    _DISCOVERY_CACHE["root"] = active_key
    _DISCOVERY_CACHE["items"] = list(results)
    return results


def stage_uploaded_sqlite_bytes(raw_bytes: bytes, original_filename: str = "imported.sqlite3") -> Path:
    """Validate uploaded SQLite file bytes and stage them atomically into `data/import/` (B-003)."""
    if len(raw_bytes) < 100 or raw_bytes[:16] != SQLITE_MAGIC_HEADER:
        raise ValueError("Selected file is not a valid SQLite 3 database (.sqlite3).")

    safe_base = re.sub(r"[^A-Za-z0-9._-]+", "_", Path(original_filename or "imported.sqlite3").name).strip("._")
    if not safe_base:
        safe_base = "imported.sqlite3"
    if not safe_base.lower().endswith((".sqlite3", ".db", ".sqlite")):
        safe_base += ".sqlite3"

    config.IMPORT_STAGING_DIR.mkdir(parents=True, exist_ok=True)
    stamp = utc_now().replace(":", "-").replace("+", "_")
    dest = config.IMPORT_STAGING_DIR / f"picked_{stamp}_{safe_base}"
    tmp_dest = config.IMPORT_STAGING_DIR / f".tmp_{os.getpid()}_{safe_base}"
    tmp_dest.write_bytes(raw_bytes)
    tmp_dest.replace(dest)
    return dest


def _backup_active_db_before_import() -> str | None:
    """Create a safety copy of the active SQLite file under `data/backups/` before merging."""
    if not config.DB_PATH.is_file() or config.DB_PATH.stat().st_size == 0:
        return None
    try:
        config.BACKUPS_DIR.mkdir(parents=True, exist_ok=True)
        stamp = utc_now().replace(":", "-").replace("+", "_")
        backup_path = config.BACKUPS_DIR / f"pre_import_{stamp}.sqlite3"
        shutil.copy2(config.DB_PATH, backup_path)
        return str(backup_path)
    except OSError:
        return None


def _copy_primary_thumbnail_if_missing(
    conn: sqlite3.Connection,
    *,
    new_mid: int,
    sm_dict: dict[str, Any],
    src_thumbs_dir: Path | None,
) -> bool:
    """Copy a media item's primary cover thumbnail from `src_thumbs_dir` when missing locally."""
    if src_thumbs_dir is None:
        return False
    old_tfile = str(sm_dict.get("thumbnail_file") or "").strip()
    if not old_tfile:
        return False
    src_file = (src_thumbs_dir / old_tfile).resolve(strict=False)
    try:
        src_file.relative_to(src_thumbs_dir)
    except ValueError:
        return False
    if not src_file.is_file():
        return False

    cur_row = conn.execute(
        "SELECT thumbnail_file, thumbnail_is_manual FROM media WHERE id = ?",
        (new_mid,),
    ).fetchone()
    if not cur_row:
        return False
    cur_tfile = str(cur_row["thumbnail_file"] or "")
    if cur_tfile and (config.THUMBNAILS_DIR / cur_tfile).is_file():
        return False

    ext = src_file.suffix.lower() if src_file.suffix.lower() in {".jpg", ".jpeg", ".png"} else ".jpg"
    if ext == ".jpeg":
        ext = ".jpg"
    new_tfile = f"media_{new_mid}{ext}"
    config.THUMBNAILS_DIR.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src_file, config.THUMBNAILS_DIR / new_tfile)

    conn.execute(
        """UPDATE media
           SET thumbnail_file = ?,
               thumbnail_frame_sec = COALESCE(?, thumbnail_frame_sec),
               thumbnail_is_manual = MAX(thumbnail_is_manual, ?),
               thumbnail_width = COALESCE(?, thumbnail_width),
               thumbnail_height = COALESCE(?, thumbnail_height),
               thumbnail_updated_at = COALESCE(?, thumbnail_updated_at, ?)
           WHERE id = ?""",
        (
            new_tfile,
            sm_dict.get("thumbnail_frame_sec"),
            int(sm_dict.get("thumbnail_is_manual") or 0),
            sm_dict.get("thumbnail_width"),
            sm_dict.get("thumbnail_height"),
            sm_dict.get("thumbnail_updated_at"),
            utc_now(),
            new_mid,
        ),
    )
    return True


def import_sqlite_database(
    conn: sqlite3.Connection,
    source_path_str: str,
    *,
    thumbnails_dir_override: str = "",
    is_startup_auto: bool = False,
) -> dict[str, Any]:
    """Open a local previous-version SQLite file read-only and merge all catalog data + thumbnails safely."""
    if not source_path_str.strip():
        raise ValueError("Choose a .sqlite3 file or enter a local database file path to import.")

    cleaned_input = source_path_str.strip().strip('"').strip("'")
    try:
        src_path = Path(cleaned_input).expanduser().resolve(strict=True)
    except (OSError, RuntimeError) as exc:
        raise ValueError(f"Could not open source database at “{cleaned_input}”: {exc}") from exc

    if not src_path.is_file() or src_path.is_symlink():
        raise ValueError("Source database must be a regular local file.")
    if os.path.normcase(str(src_path)) == os.path.normcase(str(config.DB_PATH.resolve(strict=False))):
        raise ValueError("Cannot import the currently active database into itself.")

    net_warn = local_storage_check(src_path.parent)
    if net_warn:
        raise ValueError(net_warn)

    with src_path.open("rb") as fh:
        if fh.read(16) != SQLITE_MAGIC_HEADER:
            raise ValueError("Selected file is not a valid SQLite 3 database.")

    src_thumbs_dir = _resolve_source_thumbnails_dir(src_path, custom_thumbs_dir=thumbnails_dir_override)
    backup_file = _backup_active_db_before_import()
    src_conn = _open_readonly_sqlite(src_path)

    counts = {
        "catalogs_imported": 0,
        "users_imported": 0,
        "tags_imported": 0,
        "media_imported": 0,
        "media_merged": 0,
        "media_tags_imported": 0,
        "reactions_imported": 0,
        "comments_imported": 0,
        "presets_imported": 0,
        "people_groups_imported": 0,
        "relationships_imported": 0,
        "tag_relations_imported": 0,
        "rename_history_imported": 0,
        "thumbnails_copied": 0,
        "storyboard_frames_copied": 0,
        "video_signatures_imported": 0,
        "duplicate_decisions_imported": 0,
        "persons_imported": 0,
        "faces_imported": 0,
        "face_crops_copied": 0,
        "face_decisions_imported": 0,
    }

    try:
        src_tables = {
            r["name"]
            for r in src_conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        }
        if "media" not in src_tables and "tags" not in src_tables:
            raise ValueError("Selected SQLite file does not contain anansi or Media Tagger tables.")

        def cols_of(tbl: str) -> set[str]:
            if tbl not in src_tables:
                return set()
            return {r["name"] for r in src_conn.execute(f"PRAGMA table_info({tbl})").fetchall()}

        # 0a. Import Users (Feature F-31)
        if "users" in src_tables:
            ucols = cols_of("users")
            if "username" in ucols:
                for urow in src_conn.execute("SELECT * FROM users").fetchall():
                    ud = dict(urow)
                    uname = str(ud.get("username") or "").strip()
                    if not uname:
                        continue
                    now = utc_now()
                    cur = conn.execute(
                        """INSERT OR IGNORE INTO users(username, avatar_color, created_at, last_active_at)
                           VALUES (?, ?, ?, ?)""",
                        (
                            uname,
                            str(ud.get("avatar_color") or "#8b9cff"),
                            str(ud.get("created_at") or now),
                            str(ud.get("last_active_at") or now),
                        ),
                    )
                    counts["users_imported"] += cur.rowcount

        # 0b. Import Named Catalogs (Feature F-25)
        catalog_id_map: dict[int, int] = {}
        if "catalogs" in src_tables:
            for crow in src_conn.execute("SELECT * FROM catalogs").fetchall():
                cd = dict(crow)
                old_cid = int(cd["id"])
                rkey = str(cd.get("root_key") or os.path.normcase(str(cd.get("root_path") or "")))
                cname = str(cd.get("name") or "").strip()
                if not rkey or not cname:
                    continue
                ex_cat = conn.execute(
                    "SELECT id FROM catalogs WHERE root_key = ?", (rkey,)
                ).fetchone()
                if ex_cat:
                    catalog_id_map[old_cid] = int(ex_cat["id"])
                else:
                    # Ensure unique name
                    base_name = cname
                    suffix_n = 2
                    while conn.execute(
                        "SELECT 1 FROM catalogs WHERE name = ? COLLATE NOCASE", (cname,)
                    ).fetchone():
                        cname = f"{base_name} ({suffix_n})"
                        suffix_n += 1
                    now = utc_now()
                    cur = conn.execute(
                        """INSERT INTO catalogs(
                               name, description, root_path, root_key, created_by,
                               created_at, updated_at, last_scanned_at
                           ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                        (
                            cname,
                            str(cd.get("description") or ""),
                            str(cd.get("root_path") or ""),
                            rkey,
                            str(cd.get("created_by") or config.DEFAULT_USERNAME),
                            str(cd.get("created_at") or now),
                            str(cd.get("updated_at") or now),
                            cd.get("last_scanned_at"),
                        ),
                    )
                    catalog_id_map[old_cid] = int(cur.lastrowid)
                    counts["catalogs_imported"] += 1

        # 1. Import Tags (preserving name, priority, is_collection, and parent_id links)
        tag_id_map: dict[int, int] = {}
        if "tags" in src_tables:
            tcols = cols_of("tags")
            sel_prio = "priority" if "priority" in tcols else "NULL AS priority"
            sel_parent = "parent_id" if "parent_id" in tcols else "NULL AS parent_id"
            sel_col = "is_collection" if "is_collection" in tcols else "0 AS is_collection"
            sel_sys = "is_system" if "is_system" in tcols else "0 AS is_system"
            sel_rel = "is_relationship" if "is_relationship" in tcols else "0 AS is_relationship"
            sel_created = "created_at" if "created_at" in tcols else f"'{utc_now()}' AS created_at"
            sel_last_used = "last_used_at" if "last_used_at" in tcols else "NULL AS last_used_at"
            sel_abbrev = "abbreviation" if "abbreviation" in tcols else "NULL AS abbreviation"

            src_tags = src_conn.execute(
                f"SELECT id, name, {sel_prio}, {sel_parent}, {sel_col}, {sel_sys}, {sel_rel}, {sel_created}, {sel_last_used}, {sel_abbrev} FROM tags"
            ).fetchall()

            occupied_prios = {
                int(r["priority"])
                for r in conn.execute("SELECT priority FROM tags WHERE priority IS NOT NULL").fetchall()
            }
            occupied_abbrevs = {
                str(r["abbreviation"]).strip().lower()
                for r in conn.execute(
                    "SELECT abbreviation FROM tags WHERE abbreviation IS NOT NULL AND TRIM(abbreviation) != ''"
                ).fetchall()
            }

            pending_parents: list[tuple[int, int]] = []
            for st in src_tags:
                old_tid = int(st["id"])
                tname = str(st["name"]).strip()
                if not tname:
                    continue
                existing_t = conn.execute(
                    "SELECT id FROM tags WHERE name = ? COLLATE NOCASE", (tname,)
                ).fetchone()
                raw_ab = str(st["abbreviation"] or "").strip()
                cand_ab = (
                    raw_ab[: config.TAG_ABBREVIATION_MAX_LEN]
                    if raw_ab and raw_ab.lower() not in occupied_abbrevs and not config.FORBIDDEN_FILENAME_CHARS_RE.search(raw_ab)
                    else None
                )
                if existing_t:
                    ex_tid = int(existing_t["id"])
                    tag_id_map[old_tid] = ex_tid
                    if st["last_used_at"]:
                        conn.execute(
                            "UPDATE tags SET last_used_at = MAX(COALESCE(last_used_at, ''), ?) WHERE id = ?",
                            (str(st["last_used_at"]), ex_tid),
                        )
                    if cand_ab:
                        cur_ab = conn.execute("SELECT abbreviation FROM tags WHERE id = ?", (ex_tid,)).fetchone()
                        if cur_ab and not cur_ab["abbreviation"]:
                            conn.execute("UPDATE tags SET abbreviation = ? WHERE id = ?", (cand_ab, ex_tid))
                            occupied_abbrevs.add(cand_ab.lower())
                else:
                    raw_p = st["priority"]
                    cand_p = int(raw_p) if raw_p is not None and int(raw_p) not in occupied_prios else None
                    if cand_p is not None:
                        occupied_prios.add(cand_p)
                    if cand_ab:
                        occupied_abbrevs.add(cand_ab.lower())
                    is_sys_flag = 1 if (int(st["is_system"] or 0) == 1 or tname.lower() == config.SYSTEM_RELATIONSHIPS_TAG_NAME.lower()) else 0
                    is_rel_flag = 1 if (int(st["is_relationship"] or 0) == 1 or (tname.startswith("Rel-") and "/" in tname)) else 0
                    cur = conn.execute(
                        "INSERT INTO tags(name, abbreviation, priority, parent_id, is_collection, is_system, is_relationship, created_at, last_used_at) VALUES (?, ?, ?, NULL, ?, ?, ?, ?, ?)",
                        (tname, cand_ab, cand_p, int(st["is_collection"] or 0), is_sys_flag, is_rel_flag, st["created_at"] or utc_now(), st["last_used_at"]),
                    )
                    new_tid = int(cur.lastrowid)
                    tag_id_map[old_tid] = new_tid
                    counts["tags_imported"] += 1
                if st["parent_id"] is not None:
                    pending_parents.append((old_tid, int(st["parent_id"])))

            for old_child, old_parent in pending_parents:
                new_child = tag_id_map.get(old_child)
                new_parent = tag_id_map.get(old_parent)
                if new_child and new_parent and new_child != new_parent:
                    conn.execute(
                        "UPDATE tags SET parent_id = ? WHERE id = ? AND parent_id IS NULL",
                        (new_parent, new_child),
                    )

        # 1a. Import Symmetric Peer Related-Tag Links (Feature F-77)
        if "tag_relations" in src_tables and tag_id_map:
            tr_rows = src_conn.execute("SELECT tag_id_a, tag_id_b, created_at FROM tag_relations").fetchall()
            sys_ids = {
                int(r["id"])
                for r in conn.execute("SELECT id FROM tags WHERE COALESCE(is_system, 0) = 1").fetchall()
            }
            for tr in tr_rows:
                na = tag_id_map.get(int(tr["tag_id_a"]))
                nb = tag_id_map.get(int(tr["tag_id_b"]))
                if not na or not nb or na == nb or na in sys_ids or nb in sys_ids:
                    continue
                ta, tb = (na, nb) if na < nb else (nb, na)
                cur_tr = conn.execute(
                    "INSERT OR IGNORE INTO tag_relations(tag_id_a, tag_id_b, created_at) VALUES (?, ?, ?)",
                    (ta, tb, tr["created_at"] or utc_now()),
                )
                counts["tag_relations_imported"] += cur_tr.rowcount

        # 1b. Import Manual People-Groups & Relationship Definitions (Features F-73 & F-74)
        group_id_map: dict[int, int] = {}
        if "people_groups" in src_tables:
            for grow in src_conn.execute("SELECT * FROM people_groups ORDER BY id ASC").fetchall():
                gd = dict(grow)
                old_gid = int(gd["id"])
                gname = str(gd.get("name") or "").strip()
                if not gname:
                    continue
                ex_g = conn.execute(
                    "SELECT id FROM people_groups WHERE name = ? COLLATE NOCASE", (gname,)
                ).fetchone()
                if ex_g:
                    group_id_map[old_gid] = int(ex_g["id"])
                else:
                    now = utc_now()
                    cur = conn.execute(
                        "INSERT INTO people_groups(name, notes, created_at, updated_at) VALUES (?, ?, ?, ?)",
                        (gname, str(gd.get("notes") or ""), str(gd.get("created_at") or now), str(gd.get("updated_at") or now)),
                    )
                    group_id_map[old_gid] = int(cur.lastrowid)
                    counts["people_groups_imported"] += 1

        if "relationship_definitions" in src_tables and tag_id_map:
            from .relationships import ensure_system_relationships_tag
            sys_rel_tag = None
            for rrow in src_conn.execute("SELECT * FROM relationship_definitions ORDER BY id ASC").fetchall():
                rd = dict(rrow)
                old_rid = int(rd["id"])
                mapped_tid = tag_id_map.get(int(rd["tag_id"]))
                canon = str(rd.get("canonical_name") or "").strip()
                if not mapped_tid or not canon:
                    continue
                if sys_rel_tag is None:
                    sys_rel_tag = ensure_system_relationships_tag(conn)
                conn.execute(
                    "UPDATE tags SET is_relationship = 1, is_system = 0, parent_id = ? WHERE id = ?",
                    (int(sys_rel_tag["id"]), mapped_tid),
                )
                ex_rd = conn.execute(
                    "SELECT id FROM relationship_definitions WHERE canonical_name = ? COLLATE NOCASE OR tag_id = ?",
                    (canon, mapped_tid),
                ).fetchone()
                if ex_rd:
                    new_rid = int(ex_rd["id"])
                else:
                    now = utc_now()
                    cur = conn.execute(
                        "INSERT INTO relationship_definitions(tag_id, canonical_name, notes, created_at, updated_at) VALUES (?, ?, ?, ?, ?)",
                        (mapped_tid, canon, str(rd.get("notes") or ""), str(rd.get("created_at") or now), str(rd.get("updated_at") or now)),
                    )
                    new_rid = int(cur.lastrowid)
                    counts["relationships_imported"] += 1

                if "relationship_members" in src_tables and group_id_map:
                    m_rows = src_conn.execute(
                        "SELECT group_id FROM relationship_members WHERE relationship_id = ?",
                        (old_rid,),
                    ).fetchall()
                    for mr in m_rows:
                        new_gid = group_id_map.get(int(mr["group_id"]))
                        if new_gid:
                            conn.execute(
                                "INSERT OR IGNORE INTO relationship_members(relationship_id, group_id) VALUES (?, ?)",
                                (new_rid, new_gid),
                            )

        # 2. Import Media items + primary cover thumbnails (for both new & existing rows, US-47.1)
        media_id_map: dict[int, int] = {}
        if "media" in src_tables:
            src_media = src_conn.execute("SELECT * FROM media").fetchall()
            for sm in src_media:
                sm_dict = dict(sm)
                old_mid = int(sm_dict["id"])
                pkey = str(sm_dict["path_key"])
                mapped_cat_id = (
                    catalog_id_map.get(int(sm_dict["catalog_id"]))
                    if sm_dict.get("catalog_id") is not None
                    else None
                )
                existing_m = conn.execute(
                    "SELECT id FROM media WHERE path_key = ?", (pkey,)
                ).fetchone()
                if existing_m:
                    new_mid = int(existing_m["id"])
                    media_id_map[old_mid] = new_mid
                    counts["media_merged"] += 1
                    conn.execute(
                        """UPDATE media
                           SET heart_count = MAX(heart_count, ?),
                               is_favorite = MAX(is_favorite, ?),
                               catalog_id = COALESCE(catalog_id, ?),
                               duration_sec = COALESCE(duration_sec, ?),
                               video_width = COALESCE(video_width, ?),
                               video_height = COALESCE(video_height, ?),
                               video_fps = COALESCE(video_fps, ?),
                               video_bitrate_kbps = COALESCE(video_bitrate_kbps, ?),
                               video_codec = CASE WHEN video_codec != '' THEN video_codec ELSE ? END,
                               audio_codec = CASE WHEN audio_codec != '' THEN audio_codec ELSE ? END,
                               video_sig_mtime_ns = CASE
                                   WHEN video_sig_mtime_ns IS NOT NULL THEN video_sig_mtime_ns
                                   WHEN mtime_ns = ? THEN ?
                                   ELSE NULL
                               END,
                               notes = CASE WHEN TRIM(notes) != '' THEN notes ELSE ? END,
                               creator_credit = CASE WHEN TRIM(creator_credit) != '' THEN creator_credit ELSE ? END,
                               source_origin = CASE WHEN TRIM(source_origin) != '' THEN source_origin ELSE ? END,
                               recorded_date = CASE WHEN TRIM(recorded_date) != '' THEN recorded_date ELSE ? END,
                               location_label = CASE WHEN TRIM(location_label) != '' THEN location_label ELSE ? END,
                               custom_details_json = CASE WHEN custom_details_json NOT IN ('', '[]') THEN custom_details_json ELSE ? END
                           WHERE id = ?""",
                        (
                            int(sm_dict.get("heart_count") or 0),
                            int(sm_dict.get("is_favorite") or 0),
                            mapped_cat_id,
                            sm_dict.get("duration_sec"),
                            sm_dict.get("video_width"),
                            sm_dict.get("video_height"),
                            sm_dict.get("video_fps"),
                            sm_dict.get("video_bitrate_kbps"),
                            str(sm_dict.get("video_codec") or ""),
                            str(sm_dict.get("audio_codec") or ""),
                            int(sm_dict["mtime_ns"]),
                            sm_dict.get("video_sig_mtime_ns"),
                            str(sm_dict.get("notes") or ""),
                            str(sm_dict.get("creator_credit") or ""),
                            str(sm_dict.get("source_origin") or ""),
                            str(sm_dict.get("recorded_date") or ""),
                            str(sm_dict.get("location_label") or ""),
                            str(sm_dict.get("custom_details_json") or "[]"),
                            new_mid,
                        ),
                    )
                else:
                    now = utc_now()
                    orig_fn = sm_dict.get("original_filename") or sm_dict["filename"]
                    orig_p = sm_dict.get("original_path") or sm_dict["path"]
                    disp_n = sm_dict.get("display_name") or sm_dict["filename"]
                    p_obj = Path(str(sm_dict["path"]))
                    dir_path = sm_dict.get("directory_path") or str(p_obj.parent)
                    p_folder = sm_dict.get("parent_folder") or p_obj.parent.name
                    ctime_val = int(sm_dict.get("ctime_ns") or sm_dict["mtime_ns"])

                    cur = conn.execute(
                        """INSERT INTO media(
                               path, path_key, root_path, root_key, catalog_id, filename,
                               original_filename, original_path, display_name,
                               heart_count, is_favorite, extension, media_type,
                               size_bytes, mtime_ns, ctime_ns, directory_path, parent_folder,
                               missing, recycled, recycled_at,
                               recycled_from_path, sha256_hex, sha256_mtime_ns,
                               thumbnail_file, thumbnail_frame_sec, thumbnail_is_manual,
                               thumbnail_width, thumbnail_height, thumbnail_updated_at,
                               first_seen_at, last_seen_at
                           ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                        (
                            sm_dict["path"],
                            pkey,
                            sm_dict["root_path"],
                            sm_dict["root_key"],
                            mapped_cat_id,
                            sm_dict["filename"],
                            orig_fn,
                            orig_p,
                            disp_n,
                            int(sm_dict.get("heart_count") or 0),
                            int(sm_dict.get("is_favorite") or 0),
                            sm_dict["extension"],
                            sm_dict["media_type"],
                            int(sm_dict["size_bytes"]),
                            int(sm_dict["mtime_ns"]),
                            ctime_val,
                            dir_path,
                            p_folder,
                            int(sm_dict.get("missing") or 0),
                            int(sm_dict.get("recycled") or 0),
                            sm_dict.get("recycled_at"),
                            sm_dict.get("recycled_from_path") or "",
                            sm_dict.get("sha256_hex") or "",
                            sm_dict.get("sha256_mtime_ns"),
                            "",
                            sm_dict.get("thumbnail_frame_sec"),
                            int(sm_dict.get("thumbnail_is_manual") or 0),
                            sm_dict.get("thumbnail_width"),
                            sm_dict.get("thumbnail_height"),
                            sm_dict.get("thumbnail_updated_at"),
                            sm_dict.get("first_seen_at") or now,
                            sm_dict.get("last_seen_at") or now,
                        ),
                    )
                    new_mid = int(cur.lastrowid)
                    media_id_map[old_mid] = new_mid
                    counts["media_imported"] += 1
                    if any(
                        sm_dict.get(k) is not None and sm_dict.get(k) not in ("", "[]")
                        for k in ("notes", "creator_credit", "source_origin", "recorded_date", "location_label", "custom_details_json")
                    ):
                        conn.execute(
                            """UPDATE media
                               SET notes = ?,
                                   creator_credit = ?,
                                   source_origin = ?,
                                   recorded_date = ?,
                                   location_label = ?,
                                   custom_details_json = ?
                               WHERE id = ?""",
                            (
                                str(sm_dict.get("notes") or ""),
                                str(sm_dict.get("creator_credit") or ""),
                                str(sm_dict.get("source_origin") or ""),
                                str(sm_dict.get("recorded_date") or ""),
                                str(sm_dict.get("location_label") or ""),
                                str(sm_dict.get("custom_details_json") or "[]"),
                                new_mid,
                            ),
                        )
                    if any(
                        sm_dict.get(k) is not None and sm_dict.get(k) != ""
                        for k in ("duration_sec", "video_width", "video_height", "video_fps", "video_bitrate_kbps", "video_codec", "audio_codec", "video_sig_mtime_ns")
                    ):
                        conn.execute(
                            """UPDATE media
                               SET duration_sec = ?,
                                   video_width = ?,
                                   video_height = ?,
                                   video_fps = ?,
                                   video_bitrate_kbps = ?,
                                   video_codec = ?,
                                   audio_codec = ?,
                                   video_sig_mtime_ns = ?
                               WHERE id = ?""",
                            (
                                sm_dict.get("duration_sec"),
                                sm_dict.get("video_width"),
                                sm_dict.get("video_height"),
                                sm_dict.get("video_fps"),
                                sm_dict.get("video_bitrate_kbps"),
                                str(sm_dict.get("video_codec") or ""),
                                str(sm_dict.get("audio_codec") or ""),
                                sm_dict.get("video_sig_mtime_ns"),
                                new_mid,
                            ),
                        )

                if _copy_primary_thumbnail_if_missing(
                    conn,
                    new_mid=new_mid,
                    sm_dict=sm_dict,
                    src_thumbs_dir=src_thumbs_dir,
                ):
                    counts["thumbnails_copied"] += 1

        # 2b. Import Multi-Thumbnail Storyboard frames (`media_thumbnails`, Feature F-46 + F-47)
        if "media_thumbnails" in src_tables and media_id_map and src_thumbs_dir is not None:
            sb_rows = src_conn.execute(
                """SELECT media_id, slot_index, thumbnail_file, frame_sec, width, height, size_bytes, created_at
                   FROM media_thumbnails
                   ORDER BY media_id ASC, slot_index ASC"""
            ).fetchall()
            config.THUMBNAILS_DIR.mkdir(parents=True, exist_ok=True)
            for sbr in sb_rows:
                new_mid = media_id_map.get(int(sbr["media_id"]))
                if not new_mid:
                    continue
                slot_idx = int(sbr["slot_index"])
                already = conn.execute(
                    "SELECT 1 FROM media_thumbnails WHERE media_id = ? AND slot_index = ?",
                    (new_mid, slot_idx),
                ).fetchone()
                if already:
                    continue

                old_sb_file = str(sbr["thumbnail_file"] or "").strip()
                if not old_sb_file:
                    continue
                src_sb = (src_thumbs_dir / old_sb_file).resolve(strict=False)
                try:
                    src_sb.relative_to(src_thumbs_dir)
                except ValueError:
                    continue
                if not src_sb.is_file():
                    continue

                used_row = conn.execute(
                    "SELECT COALESCE(SUM(size_bytes), 0) AS used FROM media_thumbnails WHERE media_id = ?",
                    (new_mid,),
                ).fetchone()
                used_bytes = int(used_row["used"] or 0)
                file_sz = src_sb.stat().st_size
                if used_bytes + file_sz > config.THUMBNAIL_MAX_BYTES_PER_FILE:
                    continue

                ext = src_sb.suffix.lower() if src_sb.suffix.lower() in {".jpg", ".jpeg", ".png"} else ".jpg"
                if ext == ".jpeg":
                    ext = ".jpg"
                new_sb_file = f"media_{new_mid}_sb_{slot_idx}{ext}"
                shutil.copy2(src_sb, config.THUMBNAILS_DIR / new_sb_file)
                conn.execute(
                    """INSERT INTO media_thumbnails(
                           media_id, slot_index, thumbnail_file, frame_sec, width, height, size_bytes, created_at
                       ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        new_mid,
                        slot_idx,
                        new_sb_file,
                        float(sbr["frame_sec"] or 0),
                        sbr["width"],
                        sbr["height"],
                        file_sz,
                        sbr["created_at"] or utc_now(),
                    ),
                )
                counts["storyboard_frames_copied"] += 1

                # 2c. Import Perceptual Video Signatures (`media_video_signatures`, Feature F-57: US-57.2)
        if "media_video_signatures" in src_tables and media_id_map:
            vs_rows = src_conn.execute(
                """SELECT media_id, sample_kind, slot_index, frame_sec, dhash_hex, phash_hex,
                          luma_mean, luma_std, is_dark, created_at
                   FROM media_video_signatures
                   ORDER BY media_id ASC, sample_kind ASC, slot_index ASC"""
            ).fetchall()
            valid_mids_cache: dict[int, bool] = {}
            for vs in vs_rows:
                vsd = dict(vs)
                new_mid = media_id_map.get(int(vsd["media_id"]))
                if not new_mid:
                    continue
                if new_mid not in valid_mids_cache:
                    mrow = conn.execute(
                        "SELECT mtime_ns, video_sig_mtime_ns FROM media WHERE id = ?",
                        (new_mid,),
                    ).fetchone()
                    valid_mids_cache[new_mid] = bool(
                        mrow and mrow["video_sig_mtime_ns"] == mrow["mtime_ns"]
                    )
                if not valid_mids_cache[new_mid]:
                    continue
                cur = conn.execute(
                    """INSERT OR IGNORE INTO media_video_signatures(
                           media_id, sample_kind, slot_index, frame_sec,
                           dhash_hex, phash_hex, luma_mean, luma_std, is_dark, created_at
                       ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        new_mid,
                        str(vsd.get("sample_kind") or "pct"),
                        int(vsd.get("slot_index") or 0),
                        float(vsd.get("frame_sec") or 0.0),
                        str(vsd["dhash_hex"]),
                        str(vsd["phash_hex"]),
                        float(vsd.get("luma_mean") or 0.0),
                        float(vsd.get("luma_std") or 0.0),
                        int(vsd.get("is_dark") or 0),
                        str(vsd.get("created_at") or utc_now()),
                    ),
                )
                counts["video_signatures_imported"] += cur.rowcount

        # 2d. Import Persistent 'Not Duplicate' Pair Decisions (`duplicate_decisions`, Feature F-57: US-57.2)
        if "duplicate_decisions" in src_tables and media_id_map:
            dd_rows = src_conn.execute("SELECT * FROM duplicate_decisions ORDER BY id ASC").fetchall()
            for ddr in dd_rows:
                ddd = dict(ddr)
                na = media_id_map.get(int(ddd["media_id_a"]))
                nb = media_id_map.get(int(ddd["media_id_b"]))
                if not na or not nb or na == nb:
                    continue
                pa, pb = (na, nb) if na < nb else (nb, na)
                cur = conn.execute(
                    """INSERT OR IGNORE INTO duplicate_decisions(
                           media_id_a, media_id_b, decision, decided_by, created_at
                       ) VALUES (?, ?, 'not_duplicate', ?, ?)""",
                    (
                        pa,
                        pb,
                        str(ddd.get("decided_by") or config.DEFAULT_USERNAME),
                        str(ddd.get("created_at") or utc_now()),
                    ),
                )
                counts["duplicate_decisions_imported"] += cur.rowcount

        # 2e. Import Named People (`persons`), Detected Faces (`media_faces` + `112x112` crops) & `face_decisions` (Feature F-62: US-62.2)
        person_id_map: dict[int, int] = {}
        if "persons" in src_tables:
            for prow in src_conn.execute("SELECT * FROM persons ORDER BY id ASC").fetchall():
                pd = dict(prow)
                old_pid = int(pd["id"])
                pname = str(pd.get("name") or "").strip()
                if not pname:
                    continue
                mapped_ltid = (
                    tag_id_map.get(int(pd["linked_tag_id"]))
                    if pd.get("linked_tag_id") is not None else None
                )
                ex_p = conn.execute(
                    "SELECT id, linked_tag_id, notes FROM persons WHERE name = ? COLLATE NOCASE",
                    (pname,),
                ).fetchone()
                if ex_p:
                    new_pid = int(ex_p["id"])
                    person_id_map[old_pid] = new_pid
                    if mapped_ltid is not None and ex_p["linked_tag_id"] is None:
                        conn.execute("UPDATE persons SET linked_tag_id = ? WHERE id = ?", (mapped_ltid, new_pid))
                else:
                    now = utc_now()
                    cur = conn.execute(
                        """INSERT INTO persons(
                               name, linked_tag_id, cover_face_id, notes, centroid_blob,
                               confirmed_count, created_at, updated_at
                           ) VALUES (?, ?, NULL, ?, ?, ?, ?, ?)""",
                        (
                            pname,
                            mapped_ltid,
                            str(pd.get("notes") or ""),
                            pd.get("centroid_blob"),
                            int(pd.get("confirmed_count") or 0),
                            str(pd.get("created_at") or now),
                            str(pd.get("updated_at") or now),
                        ),
                    )
                    person_id_map[old_pid] = int(cur.lastrowid)
                    counts["persons_imported"] += 1

        face_id_map: dict[int, int] = {}
        src_faces_dir = (src_thumbs_dir / "faces").resolve(strict=False) if src_thumbs_dir is not None else None
        if src_faces_dir is not None and not src_faces_dir.is_dir():
            src_faces_dir = None

        if "media_faces" in src_tables and media_id_map:
            if src_faces_dir is not None:
                config.FACE_CROPS_DIR.mkdir(parents=True, exist_ok=True)
            mf_rows = src_conn.execute("SELECT * FROM media_faces ORDER BY id ASC").fetchall()
            for mfr in mf_rows:
                mfd = dict(mfr)
                old_fid = int(mfd["id"])
                new_mid = media_id_map.get(int(mfd["media_id"]))
                if not new_mid or not mfd.get("embedding_blob"):
                    continue
                mapped_pid = (
                    person_id_map.get(int(mfd["person_id"]))
                    if mfd.get("person_id") is not None else None
                )
                astate = str(mfd.get("assignment_state") or "unassigned")
                if mapped_pid is None and astate == "confirmed":
                    astate = "unassigned"

                bx = float(mfd.get("bbox_x") or 0.0)
                by = float(mfd.get("bbox_y") or 0.0)
                bw = float(mfd.get("bbox_w") or 0.1)
                bh = float(mfd.get("bbox_h") or 0.1)
                fsec = mfd.get("frame_sec")

                dup_f = conn.execute(
                    """SELECT id FROM media_faces
                       WHERE media_id = ?
                         AND COALESCE(ROUND(frame_sec, 1), -1.0) = COALESCE(ROUND(?, 1), -1.0)
                         AND ABS(bbox_x - ?) < 0.015 AND ABS(bbox_y - ?) < 0.015""",
                    (new_mid, fsec, bx, by),
                ).fetchone()
                if dup_f:
                    face_id_map[old_fid] = int(dup_f["id"])
                    continue

                new_crop_name = ""
                old_crop_name = str(mfd.get("crop_file") or "").strip()
                if old_crop_name and src_faces_dir is not None:
                    cand_crop = (src_faces_dir / old_crop_name).resolve(strict=False)
                    try:
                        cand_crop.relative_to(src_faces_dir)
                        if cand_crop.is_file():
                            from .face_engine import save_face_crop_bytes
                            new_crop_name = save_face_crop_bytes(new_mid, cand_crop.read_bytes())
                            counts["face_crops_copied"] += 1
                    except Exception:
                        new_crop_name = ""

                cur = conn.execute(
                    """INSERT INTO media_faces(
                           media_id, person_id, assignment_state, frame_sec,
                           bbox_x, bbox_y, bbox_w, bbox_h, confidence,
                           embedding_dim, embedding_blob, crop_file, detector_tier, created_at
                       ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        new_mid,
                        mapped_pid,
                        astate,
                        fsec,
                        bx,
                        by,
                        bw,
                        bh,
                        float(mfd.get("confidence") or 0.8),
                        int(mfd.get("embedding_dim") or 128),
                        bytes(mfd["embedding_blob"]),
                        new_crop_name,
                        str(mfd.get("detector_tier") or "imported"),
                        str(mfd.get("created_at") or utc_now()),
                    ),
                )
                face_id_map[old_fid] = int(cur.lastrowid)
                counts["faces_imported"] += 1
                conn.execute(
                    "UPDATE media SET face_scan_mtime_ns = COALESCE(face_scan_mtime_ns, mtime_ns) WHERE id = ?",
                    (new_mid,),
                )

        if "face_decisions" in src_tables and face_id_map and person_id_map:
            fd_rows = src_conn.execute("SELECT * FROM face_decisions ORDER BY id ASC").fetchall()
            for fdr in fd_rows:
                fdd = dict(fdr)
                nfid = face_id_map.get(int(fdd["face_id"]))
                npid = person_id_map.get(int(fdd["person_id"]))
                dec_str = str(fdd.get("decision") or "")
                if not nfid or not npid or dec_str not in {"confirmed", "not_person"}:
                    continue
                cur = conn.execute(
                    """INSERT OR IGNORE INTO face_decisions(
                           face_id, person_id, decision, decided_by, created_at
                       ) VALUES (?, ?, ?, ?, ?)""",
                    (
                        nfid,
                        npid,
                        dec_str,
                        str(fdd.get("decided_by") or config.DEFAULT_USERNAME),
                        str(fdd.get("created_at") or utc_now()),
                    ),
                )
                counts["face_decisions_imported"] += cur.rowcount

        if person_id_map:
            from .face_matching import recompute_person_centroids_for_ids
            recompute_person_centroids_for_ids(conn, list(person_id_map.values()))

        # 3. Import Media-Tag assignments
        if "media_tags" in src_tables and media_id_map and tag_id_map:
            mt_rows = src_conn.execute("SELECT media_id, tag_id, assigned_at FROM media_tags").fetchall()
            for r in mt_rows:
                nm = media_id_map.get(int(r["media_id"]))
                nt = tag_id_map.get(int(r["tag_id"]))
                if nm and nt:
                    cur = conn.execute(
                        "INSERT OR IGNORE INTO media_tags(media_id, tag_id, assigned_at) VALUES (?, ?, ?)",
                        (nm, nt, r["assigned_at"] or utc_now()),
                    )
                    counts["media_tags_imported"] += cur.rowcount

        # 4. Import Custom Emoji Reactions
        if "media_reactions" in src_tables and media_id_map:
            mr_rows = src_conn.execute(
                "SELECT media_id, emoji, count, updated_at FROM media_reactions WHERE count > 0"
            ).fetchall()
            for r in mr_rows:
                nm = media_id_map.get(int(r["media_id"]))
                if nm:
                    conn.execute(
                        """INSERT INTO media_reactions(media_id, emoji, count, updated_at)
                           VALUES (?, ?, ?, ?)
                           ON CONFLICT(media_id, emoji) DO UPDATE SET
                               count = MAX(media_reactions.count, excluded.count),
                               updated_at = excluded.updated_at""",
                        (nm, r["emoji"], int(r["count"]), r["updated_at"] or utc_now()),
                    )
                    counts["reactions_imported"] += 1

        # 4b. Import Username-Attributed Media Comments (Feature F-32)
        if "media_comments" in src_tables and media_id_map:
            mc_rows = src_conn.execute("SELECT * FROM media_comments ORDER BY id ASC").fetchall()
            for r in mc_rows:
                cd = dict(r)
                nm = media_id_map.get(int(cd["media_id"]))
                ctext = str(cd.get("comment_text") or "").strip()
                cuser = str(cd.get("username") or config.DEFAULT_USERNAME).strip()
                if not nm or not ctext:
                    continue
                dup_c = conn.execute(
                    """SELECT 1 FROM media_comments
                       WHERE media_id = ? AND username = ? COLLATE NOCASE AND comment_text = ?""",
                    (nm, cuser, ctext),
                ).fetchone()
                if not dup_c:
                    now = utc_now()
                    conn.execute(
                        """INSERT INTO media_comments(
                               media_id, username, comment_text, video_time_sec, created_at, updated_at
                           ) VALUES (?, ?, ?, ?, ?, ?)""",
                        (
                            nm,
                            cuser,
                            ctext,
                            cd.get("video_time_sec"),
                            cd.get("created_at") or now,
                            cd.get("updated_at") or now,
                        ),
                    )
                    counts["comments_imported"] += 1

        # 4c. Import Saved Smart Filter Presets (Feature F-21)
        if "filter_presets" in src_tables:
            fp_rows = src_conn.execute("SELECT * FROM filter_presets ORDER BY id ASC").fetchall()
            for r in fp_rows:
                fd = dict(r)
                pname = str(fd.get("name") or "").strip()
                if not pname:
                    continue
                now = utc_now()
                cur = conn.execute(
                    """INSERT OR IGNORE INTO filter_presets(
                           name, scope, pinned, config_json, created_by, created_at, updated_at
                       ) VALUES (?, ?, ?, ?, ?, ?, ?)""",
                    (
                        pname,
                        str(fd.get("scope") or "all"),
                        int(fd.get("pinned", 1)),
                        str(fd.get("config_json") or "{}"),
                        str(fd.get("created_by") or config.DEFAULT_USERNAME),
                        str(fd.get("created_at") or now),
                        str(fd.get("updated_at") or now),
                    ),
                )
                counts["presets_imported"] += cur.rowcount

        # 5. Import File Rename History
        if "file_rename_history" in src_tables and media_id_map:
            rh_rows = src_conn.execute("SELECT * FROM file_rename_history ORDER BY id ASC").fetchall()
            for r in rh_rows:
                rd = dict(r)
                nm = media_id_map.get(int(rd["media_id"]))
                if nm:
                    conn.execute(
                        """INSERT INTO file_rename_history(
                               media_id, old_filename, new_filename, old_path, new_path,
                               rename_source, applied_tags_snapshot, created_at
                           ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                        (
                            nm,
                            rd["old_filename"],
                            rd["new_filename"],
                            rd["old_path"],
                            rd["new_path"],
                            rd.get("rename_source") or "imported",
                            rd.get("applied_tags_snapshot") or "[]",
                            rd.get("created_at") or utc_now(),
                        ),
                    )
                    counts["rename_history_imported"] += 1

        # 6. Import portable preferences when current library_root is empty
        if "settings" in src_tables and not get_setting(conn, "library_root", "").strip():
            s_rows = src_conn.execute("SELECT key, value FROM settings").fetchall()
            portable_keys = {
                "library_root", "muted", "playback_rate", "auto_advance",
                "rename_on_next", "rename_move_enabled", "rename_move_dir",
                "metadata_write_mode", "metadata_preserve_mtime", "tag_sort_by", "tag_sort_dir",
                "thumbnail_width_px", "thumbnail_quality", "thumbnail_auto_generate",
                "thumbnail_sampling_mode", "thumbnail_interval_sec", "thumbnail_fixed_count", "thumbnail_scrub_interval_ms",
                "dup_mode", "dup_video_min_similarity", "dup_video_sample_count", "dup_video_subclip_enabled", "dup_video_keeper_pref",
                "face_match_min_similarity", "face_cluster_min_similarity", "face_auto_apply_linked_tag", "face_video_sample_mode",
                "studio_rail_collapsed", "visual_theme", "collapse_relationship_tags",
            }
            for sr in s_rows:
                if sr["key"] in portable_keys and str(sr["value"]).strip():
                    set_setting(conn, sr["key"], str(sr["value"]))

        # Ensure every imported media root_path has a named Catalog entry
        migrate_existing_roots_to_catalogs(conn)

        set_setting(conn, "db_imported_from", str(src_path))
        mode_lbl = "Startup auto-import" if is_startup_auto else "Manual import"
        record_user_event(
            conn,
            action_type="db_imported",
            category="system",
            summary=(
                f"{mode_lbl} from “{src_path.name}”: "
                f"+{counts['media_imported']} new files ({counts['media_merged']} merged), "
                f"+{counts['tags_imported']} tags, "
                f"{counts['thumbnails_copied']} cover thumbnail(s), "
                f"{counts['storyboard_frames_copied']} storyboard frame(s)"
            ),
            payload={"source_path": str(src_path), "backup_file": backup_file, **counts},
        )
        return {
            "ok": True,
            "source_path": str(src_path),
            "thumbnails_dir": str(src_thumbs_dir) if src_thumbs_dir else "",
            "backup_file": backup_file,
            "is_startup_auto": is_startup_auto,
            **counts,
        }
    finally:
        src_conn.close()


def auto_import_previous_database_on_startup(conn: sqlite3.Connection) -> dict[str, Any] | None:
    """Automatically import a previous-version database on startup if current DB is empty (US-24.1)."""
    if get_setting(conn, "db_imported_from", "").strip():
        return None
    media_cnt = int(conn.execute("SELECT COUNT(*) AS n FROM media").fetchone()["n"])
    tag_cnt = int(conn.execute("SELECT COUNT(*) AS n FROM tags").fetchone()["n"])
    if media_cnt > 0 or tag_cnt > 0:
        return None

    candidates = discover_previous_databases()
    if not candidates:
        return None

    chosen = candidates[0]["path"]
    try:
        res = import_sqlite_database(conn, chosen, is_startup_auto=True)
        print(
            f"Startup DB Import ({chosen}): {res['media_imported']} media, "
            f"{res['tags_imported']} tags, {res['thumbnails_copied']} thumbnails, "
            f"{res['storyboard_frames_copied']} storyboard frames imported."
        )
        return res
    except Exception as exc:
        print(f"Startup DB Import skipped ({chosen}): {exc}")
        return None


def get_db_import_status(conn: sqlite3.Connection) -> dict[str, Any]:
    """Return startup import history and discovered previous-version SQLite candidates."""
    return {
        "active_db_path": str(config.DB_PATH),
        "import_staging_dir": str(config.IMPORT_STAGING_DIR),
        "db_imported_from": get_setting(conn, "db_imported_from", ""),
        "candidates": discover_previous_databases(),
    }

def run_deferred_startup_auto_import_async() -> None:
    """Run first-launch previous-version SQLite auto-import in a background thread after HTTP bind (B-009)."""
    import threading
    import time as _time
    from .db import db_session
    from .startup_profiler import mark_server_phase

    def _worker() -> None:
        t0 = _time.perf_counter()
        try:
            with db_session() as conn:
                res = auto_import_previous_database_on_startup(conn)
            mark_server_phase(
                "bg_auto_import_ms",
                (_time.perf_counter() - t0) * 1000.0,
                extra={"auto_imported_on_boot": bool(res and res.get("ok"))},
            )
        except Exception:
            pass

    threading.Thread(target=_worker, name="anansi-startup-auto-import", daemon=True).start()
