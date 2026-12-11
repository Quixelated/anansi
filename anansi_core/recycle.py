"""Local Recycle Bin engine with strict manual-only purge (Feature F-13 & F-20).

INVARIANT (US-13.3): Recycled files are NEVER emptied or purged automatically.
Permanent deletion ONLY happens when the user explicitly confirms Empty Recycle Bin.
"""

from __future__ import annotations

import os
import shutil
import sqlite3
from pathlib import Path
from typing import Any

from . import config
from .db import utc_now
from .metadata_writer import sync_companion_xmp_sidecar


def resolve_recycle_storage_dir(root_path_str: str) -> Path:
    """Return a local quarantine folder on the same filesystem as root_path."""
    try:
        root = Path(root_path_str).resolve(strict=True)
        candidate = root / config.RECYCLE_DIR_NAME
        candidate.mkdir(parents=True, exist_ok=True)
        return candidate
    except OSError:
        config.RECYCLE_FALLBACK_DIR.mkdir(parents=True, exist_ok=True)
        return config.RECYCLE_FALLBACK_DIR


def is_inside_recycle_dir(file_path: Path, root_path_str: str) -> bool:
    """Safety guard: verify a path lives strictly inside an anansi recycle folder."""
    resolved = file_path.resolve(strict=False)
    allowed_dirs: list[Path] = [config.RECYCLE_FALLBACK_DIR.resolve(strict=False)]
    if root_path_str:
        allowed_dirs.append((Path(root_path_str) / config.RECYCLE_DIR_NAME).resolve(strict=False))
    for base in allowed_dirs:
        try:
            resolved.relative_to(base)
            return True
        except ValueError:
            continue
    return False


def send_media_to_recycle_bin(conn: sqlite3.Connection, media_id: int) -> dict[str, Any]:
    """Move an active media file (and any companion .xmp sidecar) into the Recycle Bin."""
    media = conn.execute(
        "SELECT * FROM media WHERE id = ? AND missing = 0 AND recycled = 0",
        (media_id,),
    ).fetchone()
    if not media:
        raise LookupError("Active media file was not found in the library.")

    root = Path(media["root_path"]).resolve(strict=True)
    src_path = Path(media["path"]).resolve(strict=True)
    src_path.relative_to(root)
    if not src_path.is_file():
        raise LookupError("The file is no longer present on disk. Run a scan to refresh.")

    recycle_dir = resolve_recycle_storage_dir(str(root))
    dest_path = recycle_dir / f"{media_id}_{src_path.name}"
    counter = 2
    while dest_path.exists():
        dest_path = recycle_dir / f"{media_id}_{counter}_{src_path.name}"
        counter += 1

    shutil.move(str(src_path), str(dest_path))
    sync_companion_xmp_sidecar(src_path, dest_path)

    resolved_dest = dest_path.resolve(strict=True)
    dest_str = str(resolved_dest)
    dest_key = os.path.normcase(dest_str)
    recycled_at = utc_now()

    conn.execute(
        """UPDATE media
           SET path = ?,
               path_key = ?,
               recycled = 1,
               recycled_at = ?,
               recycled_from_path = ?,
               last_seen_at = ?
           WHERE id = ?""",
        (dest_str, dest_key, recycled_at, str(src_path), recycled_at, media_id),
    )
    return {
        "ok": True,
        "media_id": media_id,
        "filename": media["filename"],
        "display_name": media["display_name"] or media["filename"],
        "recycled_from_path": str(src_path),
        "recycled_at": recycled_at,
    }


def bulk_recycle_media(conn: sqlite3.Connection, media_ids: list[int]) -> dict[str, Any]:
    """Move multiple active media files into the local Recycle Bin (Feature F-20)."""
    clean_ids = sorted({int(x) for x in media_ids})
    if not clean_ids:
        raise ValueError("Select at least one media item to recycle.")

    recycled_items: list[dict[str, Any]] = []
    errors: list[str] = []
    for mid in clean_ids:
        try:
            recycled_items.append(send_media_to_recycle_bin(conn, mid))
        except (LookupError, OSError, ValueError) as exc:
            errors.append(str(exc))

    return {
        "ok": len(errors) == 0,
        "recycled_count": len(recycled_items),
        "recycled": recycled_items,
        "errors": errors,
    }


def restore_media_from_recycle_bin(conn: sqlite3.Connection, media_id: int) -> dict[str, Any]:
    """Restore a recycled media file (and any companion .xmp sidecar) back to its library folder."""
    media = conn.execute(
        "SELECT * FROM media WHERE id = ? AND recycled = 1",
        (media_id,),
    ).fetchone()
    if not media:
        raise LookupError(f"Recycled item #{media_id} was not found.")

    trash_path = Path(media["path"])
    if not trash_path.is_file():
        raise LookupError(f"Recycled file for “{media['filename']}” is missing from disk.")

    root = Path(media["root_path"]).resolve(strict=False)
    orig_target_str = media["recycled_from_path"] or str(root / media["filename"])
    desired_target = Path(orig_target_str)
    try:
        desired_target.resolve(strict=False).relative_to(root)
    except ValueError:
        desired_target = root / media["filename"]

    desired_target.parent.mkdir(parents=True, exist_ok=True)
    final_target = desired_target
    if final_target.exists():
        stem = desired_target.stem
        suffix = desired_target.suffix
        counter = 1
        while final_target.exists():
            tag_label = " (restored)" if counter == 1 else f" (restored {counter})"
            final_target = desired_target.parent / f"{stem}{tag_label}{suffix}"
            counter += 1

    shutil.move(str(trash_path), str(final_target))
    sync_companion_xmp_sidecar(trash_path, final_target)

    resolved_restored = final_target.resolve(strict=True)
    restored_str = str(resolved_restored)
    restored_key = os.path.normcase(restored_str)
    restored_name = resolved_restored.name
    old_name = media["filename"]
    old_display = media["display_name"] or old_name
    new_display = restored_name if old_display == old_name else old_display
    stat = resolved_restored.stat()
    now = utc_now()

    ghost = conn.execute(
        "SELECT id, missing FROM media WHERE path_key = ? AND id != ?",
        (restored_key, media_id),
    ).fetchone()
    if ghost and int(ghost["missing"]) == 1:
        conn.execute("DELETE FROM media WHERE id = ?", (int(ghost["id"]),))

    conn.execute(
        """UPDATE media
           SET path = ?,
               path_key = ?,
               directory_path = ?,
               parent_folder = ?,
               filename = ?,
               display_name = ?,
               mtime_ns = ?,
               size_bytes = ?,
               missing = 0,
               recycled = 0,
               recycled_at = NULL,
               recycled_from_path = '',
               last_seen_at = ?
           WHERE id = ?""",
        (
            restored_str,
            restored_key,
            str(resolved_restored.parent),
            resolved_restored.parent.name,
            restored_name,
            new_display,
            stat.st_mtime_ns,
            stat.st_size,
            now,
            media_id,
        ),
    )
    return {
        "ok": True,
        "media_id": media_id,
        "restored_filename": restored_name,
        "restored_path": restored_str,
    }


def permanently_delete_recycled_media(conn: sqlite3.Connection, media_id: int) -> dict[str, Any]:
    """Permanently delete a recycled file (and its .xmp sidecar) upon explicit user command."""
    media = conn.execute(
        "SELECT * FROM media WHERE id = ? AND recycled = 1",
        (media_id,),
    ).fetchone()
    if not media:
        raise LookupError(f"Item #{media_id} is not in the Recycle Bin.")

    trash_path = Path(media["path"])
    if not is_inside_recycle_dir(trash_path, str(media["root_path"])):
        raise ValueError("Safety check blocked permanent delete outside the Recycle Bin directory.")

    freed_bytes = int(media["size_bytes"] or 0)
    sync_companion_xmp_sidecar(trash_path, None)
    if trash_path.is_file() or trash_path.is_symlink():
        trash_path.unlink()

    tfile = str(media["thumbnail_file"] or "")
    if tfile:
        thumb_candidate = (config.THUMBNAILS_DIR / tfile).resolve(strict=False)
        try:
            thumb_candidate.relative_to(config.THUMBNAILS_DIR.resolve(strict=False))
            if thumb_candidate.is_file():
                thumb_candidate.unlink()
        except (ValueError, OSError):
            pass

    sb_rows = conn.execute(
        "SELECT thumbnail_file FROM media_thumbnails WHERE media_id = ?",
        (media_id,),
    ).fetchall()
    for sbr in sb_rows:
        sb_file = str(sbr["thumbnail_file"] or "")
        if not sb_file:
            continue
        sb_cand = (config.THUMBNAILS_DIR / sb_file).resolve(strict=False)
        try:
            sb_cand.relative_to(config.THUMBNAILS_DIR.resolve(strict=False))
            if sb_cand.is_file():
                sb_cand.unlink()
        except (ValueError, OSError):
            pass

    conn.execute("DELETE FROM media WHERE id = ? AND recycled = 1", (media_id,))
    return {
        "ok": True,
        "deleted_id": media_id,
        "filename": media["filename"],
        "freed_bytes": freed_bytes,
    }
