"""Multi-Catalog Management, Legacy Migration & Cross-Catalog Filtering (F-25, F-26)."""

from __future__ import annotations

import os
import sqlite3
from pathlib import Path
from typing import Any

from . import config
from .db import get_setting, set_setting, utc_now
from .scanner import local_storage_check
from .users import get_active_username, record_user_event


def _default_catalog_name_for_path(root: Path) -> str:
    """Derive a clean human-readable catalog name from a directory path."""
    leaf = root.name.strip()
    if leaf:
        return leaf
    drive, _ = os.path.splitdrive(str(root))
    return f"Drive {drive.rstrip(':')}" if drive else "Local Media Catalog"


def _unique_catalog_name(conn: sqlite3.Connection, desired: str, exclude_id: int | None = None) -> str:
    base = desired.strip() or "Local Media Catalog"
    candidate = base
    counter = 2
    while True:
        row = conn.execute(
            "SELECT id FROM catalogs WHERE name = ? COLLATE NOCASE",
            (candidate,),
        ).fetchone()
        if not row or (exclude_id is not None and int(row["id"]) == exclude_id):
            return candidate
        candidate = f"{base} ({counter})"
        counter += 1


def ensure_catalog_for_root(
    conn: sqlite3.Connection,
    root_path_str: str,
    *,
    name: str | None = None,
    description: str = "",
    created_by: str | None = None,
) -> dict[str, Any]:
    """Find an existing Catalog for `root_path_str` or create a new one cleanly."""
    root = Path(root_path_str).expanduser().resolve(strict=False)
    root_str = str(root)
    root_key = os.path.normcase(root_str)

    existing = conn.execute(
        "SELECT * FROM catalogs WHERE root_key = ?",
        (root_key,),
    ).fetchone()
    if existing:
        cid = int(existing["id"])
        conn.execute(
            "UPDATE media SET catalog_id = ? WHERE root_key = ? AND catalog_id IS NULL",
            (cid, root_key),
        )
        return dict(existing)

    cat_name = _unique_catalog_name(conn, name or _default_catalog_name_for_path(root))
    now = utc_now()
    creator = (created_by or get_active_username(conn)).strip() or config.DEFAULT_USERNAME
    cur = conn.execute(
        """INSERT INTO catalogs(
               name, description, root_path, root_key, created_by, created_at, updated_at, last_scanned_at
           ) VALUES (?, ?, ?, ?, ?, ?, ?, NULL)""",
        (cat_name, description.strip(), root_str, root_key, creator, now, now),
    )
    cid = int(cur.lastrowid)
    conn.execute(
        "UPDATE media SET catalog_id = ? WHERE root_key = ? AND catalog_id IS NULL",
        (cid, root_key),
    )
    row = conn.execute("SELECT * FROM catalogs WHERE id = ?", (cid,)).fetchone()
    return dict(row)


def migrate_existing_roots_to_catalogs(conn: sqlite3.Connection) -> None:
    """Auto-migrate existing `settings.library_root` and `media.root_path` rows into Catalogs (US-25.1)."""
    lib_root = get_setting(conn, "library_root", "").strip()
    if lib_root:
        try:
            ensure_catalog_for_root(conn, lib_root, description="Migrated primary media library")
        except OSError:
            pass

    distinct_roots = conn.execute(
        "SELECT DISTINCT root_path FROM media WHERE TRIM(root_path) != ''"
    ).fetchall()
    for r in distinct_roots:
        r_str = str(r["root_path"]).strip()
        if r_str:
            try:
                ensure_catalog_for_root(conn, r_str, description="Migrated catalog folder")
            except OSError:
                pass


def list_catalogs(conn: sqlite3.Connection) -> dict[str, Any]:
    """Return all configured Catalogs with live per-catalog file/type/untagged/byte metrics."""
    rows = conn.execute(
        """SELECT c.id, c.name, c.description, c.root_path, c.root_key,
                  c.created_by, c.created_at, c.updated_at, c.last_scanned_at,
                  COUNT(CASE WHEN m.missing = 0 AND m.recycled = 0 THEN 1 END) AS total_files,
                  COUNT(CASE WHEN m.missing = 0 AND m.recycled = 0 AND m.media_type = 'video' THEN 1 END) AS videos,
                  COUNT(CASE WHEN m.missing = 0 AND m.recycled = 0 AND m.media_type = 'image' THEN 1 END) AS images,
                  COUNT(CASE WHEN m.missing = 0 AND m.recycled = 0 AND m.is_favorite = 1 THEN 1 END) AS favorites,
                  COUNT(CASE WHEN m.missing = 0 AND m.recycled = 0
                             AND NOT EXISTS (SELECT 1 FROM media_tags mt WHERE mt.media_id = m.id)
                        THEN 1 END) AS untagged,
                  COALESCE(SUM(CASE WHEN m.missing = 0 AND m.recycled = 0 THEN m.size_bytes ELSE 0 END), 0) AS total_bytes
           FROM catalogs c
           LEFT JOIN media m ON m.catalog_id = c.id
           GROUP BY c.id
           ORDER BY c.name COLLATE NOCASE ASC, c.id ASC"""
    ).fetchall()

    catalogs_out: list[dict[str, Any]] = []
    for r in rows:
        item = dict(r)
        item["folder_exists"] = Path(item["root_path"]).is_dir()
        catalogs_out.append(item)

    active_cat = get_setting(conn, "active_catalog_id", "all").strip() or "all"
    return {
        "active_catalog_id": active_cat,
        "catalogs": catalogs_out,
        "count": len(catalogs_out),
    }


def create_catalog(
    conn: sqlite3.Connection,
    *,
    name: str,
    description: str = "",
    root_path_str: str,
) -> dict[str, Any]:
    """Validate and create a new named local Catalog (US-25.2)."""
    clean_name = name.strip()
    if not clean_name:
        raise ValueError("Catalog name is required.")
    if len(clean_name) > 80:
        raise ValueError("Catalog name must be 80 characters or fewer.")
    if not root_path_str.strip():
        raise ValueError("Catalog folder path is required.")

    try:
        root = Path(root_path_str).expanduser().resolve(strict=True)
    except (OSError, RuntimeError) as exc:
        raise ValueError(f"Catalog folder could not be opened: {exc}") from exc

    if not root.is_dir():
        raise ValueError("Catalog path must be an existing directory.")
    net_warn = local_storage_check(root)
    if net_warn:
        raise ValueError(net_warn)

    dup_name = conn.execute(
        "SELECT id FROM catalogs WHERE name = ? COLLATE NOCASE", (clean_name,)
    ).fetchone()
    if dup_name:
        raise ValueError(f"A catalog named “{clean_name}” already exists.")

    root_str = str(root)
    root_key = os.path.normcase(root_str)
    dup_path = conn.execute(
        "SELECT name FROM catalogs WHERE root_key = ?", (root_key,)
    ).fetchone()
    if dup_path:
        raise ValueError(f"That folder is already registered under catalog “{dup_path['name']}”.")

    now = utc_now()
    creator = get_active_username(conn)
    cur = conn.execute(
        """INSERT INTO catalogs(
               name, description, root_path, root_key, created_by, created_at, updated_at, last_scanned_at
           ) VALUES (?, ?, ?, ?, ?, ?, ?, NULL)""",
        (clean_name, description.strip(), root_str, root_key, creator, now, now),
    )
    cid = int(cur.lastrowid)
    conn.execute("UPDATE media SET catalog_id = ? WHERE root_key = ?", (cid, root_key))
    set_setting(conn, "library_root", root_str)

    record_user_event(
        conn,
        action_type="catalog_created",
        category="catalogs",
        summary=f"Created catalog “{clean_name}” ({root_str})",
        payload={"catalog_id": cid, "name": clean_name, "root_path": root_str},
    )
    return dict(conn.execute("SELECT * FROM catalogs WHERE id = ?", (cid,)).fetchone())


def update_catalog(
    conn: sqlite3.Connection,
    catalog_id: int,
    *,
    name: str,
    description: str = "",
    root_path_str: str,
) -> dict[str, Any]:
    """Update a Catalog's name, description, or local root folder (US-25.2)."""
    existing = conn.execute("SELECT * FROM catalogs WHERE id = ?", (catalog_id,)).fetchone()
    if not existing:
        raise LookupError(f"Catalog #{catalog_id} was not found.")

    clean_name = name.strip()
    if not clean_name:
        raise ValueError("Catalog name is required.")
    if len(clean_name) > 80:
        raise ValueError("Catalog name must be 80 characters or fewer.")

    try:
        root = Path(root_path_str).expanduser().resolve(strict=True)
    except (OSError, RuntimeError) as exc:
        raise ValueError(f"Catalog folder could not be opened: {exc}") from exc
    if not root.is_dir():
        raise ValueError("Catalog path must be an existing directory.")
    net_warn = local_storage_check(root)
    if net_warn:
        raise ValueError(net_warn)

    dup_name = conn.execute(
        "SELECT id FROM catalogs WHERE name = ? COLLATE NOCASE AND id != ?",
        (clean_name, catalog_id),
    ).fetchone()
    if dup_name:
        raise ValueError(f"Another catalog named “{clean_name}” already exists.")

    root_str = str(root)
    root_key = os.path.normcase(root_str)
    dup_path = conn.execute(
        "SELECT name FROM catalogs WHERE root_key = ? AND id != ?",
        (root_key, catalog_id),
    ).fetchone()
    if dup_path:
        raise ValueError(f"That folder is already registered under catalog “{dup_path['name']}”.")

    now = utc_now()
    conn.execute(
        """UPDATE catalogs
           SET name = ?, description = ?, root_path = ?, root_key = ?, updated_at = ?
           WHERE id = ?""",
        (clean_name, description.strip(), root_str, root_key, now, catalog_id),
    )
    conn.execute("UPDATE media SET catalog_id = ? WHERE root_key = ?", (catalog_id, root_key))

    record_user_event(
        conn,
        action_type="catalog_updated",
        category="catalogs",
        summary=f"Updated catalog “{clean_name}”",
        payload={"catalog_id": catalog_id, "name": clean_name, "root_path": root_str},
    )
    return dict(conn.execute("SELECT * FROM catalogs WHERE id = ?", (catalog_id,)).fetchone())


def remove_catalog(conn: sqlite3.Connection, catalog_id: int) -> dict[str, Any]:
    """Remove a Catalog and its non-recycled index rows from SQLite without deleting disk files."""
    existing = conn.execute("SELECT * FROM catalogs WHERE id = ?", (catalog_id,)).fetchone()
    if not existing:
        raise LookupError(f"Catalog #{catalog_id} was not found.")

    cat_name = existing["name"]
    removed_media = int(
        conn.execute(
            "SELECT COUNT(*) AS n FROM media WHERE catalog_id = ? AND recycled = 0",
            (catalog_id,),
        ).fetchone()["n"]
    )
    conn.execute("DELETE FROM media WHERE catalog_id = ? AND recycled = 0", (catalog_id,))
    conn.execute("DELETE FROM catalogs WHERE id = ?", (catalog_id,))

    if get_setting(conn, "active_catalog_id", "all") == str(catalog_id):
        set_setting(conn, "active_catalog_id", "all")

    record_user_event(
        conn,
        action_type="catalog_removed",
        category="catalogs",
        summary=f"Removed catalog “{cat_name}” from index ({removed_media} indexed rows cleared; disk files untouched)",
        payload={"catalog_id": catalog_id, "name": cat_name, "removed_media": removed_media},
    )
    return {"ok": True, "removed_id": catalog_id, "name": cat_name, "removed_media": removed_media}


def parse_catalog_id_param(raw_val: str | None) -> int | None:
    """Parse optional `catalog_id` query/setting value (`all` or blank -> None)."""
    text = str(raw_val or "").strip().lower()
    if not text or text == "all":
        return None
    if text.isdigit():
        return int(text)
    return None


def build_catalog_filter_sql(catalog_id: int | None, table_alias: str = "m") -> tuple[str, list[Any]]:
    """Return `(WHERE fragment, args)` filtering media rows to `catalog_id` when set."""
    if catalog_id is None:
        return "", []
    prefix = f"{table_alias}." if table_alias else ""
    return f" AND {prefix}catalog_id = ?", [int(catalog_id)]
