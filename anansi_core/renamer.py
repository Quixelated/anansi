"""Tag-prefixed file renamer, move-on-rename, re-rename guard & metadata hook."""

from __future__ import annotations

import json
import os
import re
import shutil
import sqlite3
from pathlib import Path
from typing import Any

from . import config
from .db import get_setting, utc_now
from .metadata_writer import sync_companion_xmp_sidecar, write_media_file_metadata
from .scanner import local_storage_check
from .tags import get_assignable_ancestor_chain, load_tag_map


def _tag_own_sort_key(tag: dict[str, Any]) -> tuple[int, int, str]:
    """Order prioritized tags first (0 highest .. 999999 lowest), then alphabetical."""
    prio = tag.get("priority")
    if prio is not None:
        return (0, int(prio), str(tag["name"]).lower())
    return (1, config.PRIORITY_MAX + 1, str(tag["name"]).lower())


def build_tagged_filename(
    original_filename: str,
    applied_tag_ids: set[int],
    tag_map: dict[int, dict[str, Any]],
) -> str:
    """Compute the deterministic tag-prefixed filename for a media file (US-4.1)."""
    if not applied_tag_ids:
        return original_filename

    active_ids: set[int] = set()
    for tid in applied_tag_ids:
        if tid in tag_map and not bool(tag_map[tid].get("is_system")):
            active_ids.add(tid)
            active_ids.update(get_assignable_ancestor_chain(tid, tag_map))

    if not active_ids:
        return original_filename

    active_children: dict[int, list[int]] = {tid: [] for tid in active_ids}
    roots: list[int] = []
    for tid in active_ids:
        pid = tag_map[tid].get("parent_id")
        if pid is not None and int(pid) in active_ids:
            active_children[int(pid)].append(tid)
        else:
            roots.append(tid)

    memo_key: dict[int, tuple[int, int, str]] = {}

    def subtree_sort_key(node_id: int) -> tuple[int, int, str]:
        if node_id not in memo_key:
            best = _tag_own_sort_key(tag_map[node_id])
            for cid in active_children.get(node_id, []):
                ckey = subtree_sort_key(cid)
                if ckey < best:
                    best = ckey
            memo_key[node_id] = best
        return memo_key[node_id]

    def _disk_safe_token(raw_tag_name: str) -> str:
        # Sanitize '/' inside Relationship tags (e.g. Rel-band/cheerleaders -> Rel-band+cheerleaders)
        # strictly for OS disk filenames while keeping 'Rel-band/cheerleaders' everywhere else (T-73.2.2).
        return re.sub(r"[/\\]+", "+", str(raw_tag_name or "").strip())

    def _effective_filename_token(tag_entry: dict[str, Any]) -> str:
        # Feature F-76 (US-76.1): substitute configured unique abbreviation in place of full tag name!
        raw_abbr = str(tag_entry.get("abbreviation") or "").strip()
        chosen = raw_abbr if raw_abbr else str(tag_entry.get("name") or "").strip()
        return _disk_safe_token(chosen)

    def serialize_node(node_id: int) -> list[tuple[tuple[int, int, str], str]]:
        node_name = _effective_filename_token(tag_map[node_id])
        children = active_children.get(node_id, [])
        if not children:
            return [(_tag_own_sort_key(tag_map[node_id]), node_name)]

        leaf_kids = [cid for cid in children if not active_children.get(cid)]
        branch_kids = [cid for cid in children if active_children.get(cid)]
        branches: list[tuple[tuple[int, int, str], str]] = []

        if leaf_kids:
            leaf_kids.sort(key=lambda cid: _tag_own_sort_key(tag_map[cid]))
            joined_leaves = "_".join(_effective_filename_token(tag_map[cid]) for cid in leaf_kids)
            best_leaf_key = min(_tag_own_sort_key(tag_map[cid]) for cid in leaf_kids)
            branches.append((best_leaf_key, f"{node_name}-{joined_leaves}"))

        for bkid in branch_kids:
            for sub_key, sub_token in serialize_node(bkid):
                branches.append((sub_key, f"{node_name}-{sub_token}"))

        branches.sort(key=lambda item: item[0])
        return branches

    roots.sort(key=subtree_sort_key)
    prefix_tokens: list[str] = []
    for root_id in roots:
        for _, token in serialize_node(root_id):
            prefix_tokens.append(token)

    if not prefix_tokens:
        return original_filename
    return f"{' '.join(prefix_tokens)} {original_filename}"


def sanitize_filename_suggestion(
    directory: Path,
    candidate_name: str,
    original_filename: str,
    current_path: Path,
) -> str:
    """Build a filesystem-safe, non-colliding manual-override suggestion (US-4.1.4)."""
    orig_suffix = Path(original_filename).suffix or current_path.suffix
    cleaned = config.FORBIDDEN_FILENAME_CHARS_RE.sub("-", candidate_name or "")
    cleaned = re.sub(r"\s+", " ", cleaned).strip().rstrip(". ")
    if not cleaned:
        cleaned = original_filename

    if orig_suffix and not cleaned.lower().endswith(orig_suffix.lower()):
        cleaned = f"{cleaned}{orig_suffix}"

    stem = cleaned[: len(cleaned) - len(orig_suffix)] if orig_suffix else cleaned
    stem = stem.rstrip(". ") or "media"

    if stem.split(".")[0].strip().upper() in config.WINDOWS_RESERVED_STEMS:
        stem = f"_{stem}"

    max_stem_bytes = max(16, 244 - len(orig_suffix.encode("utf-8")))
    encoded_stem = stem.encode("utf-8")
    if len(encoded_stem) > max_stem_bytes:
        orig_stem = Path(original_filename).stem
        orig_stem_bytes = orig_stem.encode("utf-8")
        if len(orig_stem_bytes) < max_stem_bytes - 10:
            budget = max_stem_bytes - len(orig_stem_bytes) - 1
            trimmed_prefix = encoded_stem[:budget].decode("utf-8", errors="ignore").rstrip(" -_.")
            stem = f"{trimmed_prefix} {orig_stem}".strip()
        else:
            stem = encoded_stem[:max_stem_bytes].decode("utf-8", errors="ignore").rstrip(". ")

    if os.name == "nt":
        dir_len = len(str(directory)) + 1
        max_chars = max(20, 255 - dir_len)
        if len(stem) + len(orig_suffix) > max_chars:
            keep = max(8, max_chars - len(orig_suffix))
            stem = stem[:keep].rstrip(". ")

    proposed = f"{stem}{orig_suffix}"
    counter = 2
    while True:
        target = directory / proposed
        if not target.exists():
            break
        try:
            if current_path.exists() and os.path.samefile(target, current_path):
                break
        except OSError:
            pass
        proposed = f"{stem} ({counter}){orig_suffix}"
        counter += 1
    return proposed


def validate_candidate_filename(
    directory: Path,
    candidate_name: str,
    original_filename: str,
    current_path: Path,
) -> dict[str, Any]:
    """Validate candidate_name against OS filename/path rules & collisions (US-4.1.4)."""
    errors: list[str] = []
    orig_suffix = (Path(original_filename).suffix or current_path.suffix).lower()

    if not candidate_name or not candidate_name.strip():
        errors.append("File name cannot be empty.")
    else:
        if candidate_name in {".", ".."}:
            errors.append("File name cannot be '.' or '..'.")
        if "/" in candidate_name or "\\" in candidate_name:
            errors.append("File name cannot contain path separators ('/' or '\\').")
        bad_chars = sorted(set(config.FORBIDDEN_FILENAME_CHARS_RE.findall(candidate_name)))
        if bad_chars:
            printable = ", ".join(repr(ch) for ch in bad_chars)
            errors.append(f"File name contains characters forbidden by the filesystem: {printable}.")
        if candidate_name.endswith(" ") or candidate_name.endswith("."):
            errors.append("File name cannot end with a trailing space or period.")

        first_token = candidate_name.split(".")[0].strip().upper()
        if first_token in config.WINDOWS_RESERVED_STEMS:
            errors.append(f"“{first_token}” is a reserved operating-system device name.")

        byte_len = len(candidate_name.encode("utf-8"))
        if byte_len > 255:
            errors.append(
                f"File name length ({byte_len} UTF-8 bytes) exceeds the 255-byte filesystem limit."
            )

        cand_suffix = Path(candidate_name).suffix.lower()
        if cand_suffix not in config.ALL_MEDIA_EXTENSIONS:
            errors.append(
                f"File name must retain a supported media extension (expected “{orig_suffix}”)."
            )

        target_path = directory / candidate_name
        if os.name == "nt" and len(str(target_path)) >= 260:
            errors.append(
                f"Full path length ({len(str(target_path))} characters) exceeds the Windows 259-character path limit."
            )

        if not errors:
            try:
                if target_path.exists():
                    is_same = current_path.exists() and os.path.samefile(target_path, current_path)
                    if not is_same:
                        errors.append(
                            f"Another file named “{candidate_name}” already exists in this folder."
                        )
            except OSError as exc:
                errors.append(f"Could not verify target path on disk: {exc}")

    proposed = (
        candidate_name
        if not errors
        else sanitize_filename_suggestion(directory, candidate_name, original_filename, current_path)
    )
    return {"valid": len(errors) == 0, "errors": errors, "proposed_override": proposed}


def validate_local_move_destination(dest_text: str, create_if_missing: bool = True) -> Path:
    """Validate an optional local move-on-rename destination folder (US-17.1)."""
    cleaned = dest_text.strip()
    if not cleaned:
        raise ValueError("Enter a local destination folder path first.")

    raw_path = Path(cleaned).expanduser()
    if raw_path.exists() and raw_path.is_symlink():
        raise ValueError("Symlinked destination folders are not supported.")

    probe_existing = raw_path
    while not probe_existing.exists() and probe_existing.parent != probe_existing:
        probe_existing = probe_existing.parent
    net_warn = local_storage_check(probe_existing)
    if net_warn:
        raise ValueError(net_warn)

    if create_if_missing:
        try:
            raw_path.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise ValueError(f"Could not create destination folder: {exc}") from exc

    try:
        resolved = raw_path.resolve(strict=True)
    except OSError as exc:
        raise ValueError(f"Destination folder could not be opened: {exc}") from exc

    if not resolved.is_dir():
        raise ValueError("Destination path is not a directory.")

    net_warn_final = local_storage_check(resolved)
    if net_warn_final:
        raise ValueError(net_warn_final)

    if resolved.name == config.RECYCLE_DIR_NAME:
        raise ValueError("Cannot use the Recycle Bin folder as a rename destination.")
    for internal_dir in (config.STATIC_DIR.resolve(), config.DATA_DIR.resolve()):
        try:
            resolved.relative_to(internal_dir)
            raise ValueError("Choose a media folder outside anansi's internal app/data directory.")
        except ValueError as exc:
            if "Choose a media folder" in str(exc):
                raise
    return resolved


def get_configured_move_destination(conn: sqlite3.Connection) -> Path | None:
    """Return the active validated Move-on-Rename destination directory, or None."""
    enabled = get_setting(conn, "rename_move_enabled", "false") == "true"
    dest_str = get_setting(conn, "rename_move_dir", "").strip()
    if not enabled or not dest_str:
        return None
    try:
        return validate_local_move_destination(dest_str, create_if_missing=False)
    except ValueError:
        return None


def compute_media_rename_plan(
    conn: sqlite3.Connection,
    media_row: sqlite3.Row | dict[str, Any],
    tag_map: dict[int, dict[str, Any]] | None = None,
    applied_ids: set[int] | None = None,
    target_dir_override: Path | None = None,
) -> dict[str, Any]:
    """Compute the tag-prefixed filename, move destination, and guard state."""
    if tag_map is None:
        tag_map = load_tag_map(conn)
    media_id = int(media_row["id"])
    if applied_ids is None:
        assigned_rows = conn.execute(
            "SELECT tag_id FROM media_tags WHERE media_id = ?", (media_id,)
        ).fetchall()
        applied_ids = {int(r["tag_id"]) for r in assigned_rows}

    current_filename = str(media_row["filename"])
    original_filename = str(media_row["original_filename"] or current_filename)
    current_path = Path(str(media_row["path"]))
    original_path = str(media_row["original_path"] or media_row["path"])

    configured_dest = target_dir_override or get_configured_move_destination(conn)
    target_dir = configured_dest if configured_dest is not None else current_path.parent
    needs_location_move = (
        os.path.normcase(str(target_dir)) != os.path.normcase(str(current_path.parent))
    )

    proposed_filename = build_tagged_filename(original_filename, applied_ids, tag_map)
    validation = validate_candidate_filename(
        target_dir, proposed_filename, original_filename, current_path
    )
    rename_count = int(
        conn.execute(
            "SELECT COUNT(*) AS n FROM file_rename_history WHERE media_id = ?",
            (media_id,),
        ).fetchone()["n"]
    )
    never_renamed = rename_count == 0 and current_filename == original_filename
    is_already_renamed = not never_renamed
    already_matches = (current_filename == proposed_filename) and (not needs_location_move)
    needs_force_sync = is_already_renamed and len(applied_ids) > 0 and (not already_matches)

    return {
        "media_id": media_id,
        "original_filename": original_filename,
        "original_path": original_path,
        "current_filename": current_filename,
        "current_directory": str(current_path.parent),
        "target_directory": str(target_dir),
        "needs_location_move": needs_location_move,
        "proposed_filename": proposed_filename,
        "has_tags": len(applied_ids) > 0,
        "already_matches": already_matches,
        "never_renamed": never_renamed,
        "is_already_renamed": is_already_renamed,
        "needs_force_sync": needs_force_sync,
        "rename_count": rename_count,
        "validation": validation,
    }


def execute_media_rename(
    conn: sqlite3.Connection,
    media_id: int,
    target_filename: str | None = None,
    rename_source: str = "tag_auto",
    force: bool = False,
    move_to_dir: str | None = None,
    restore_directory: Path | None = None,
) -> dict[str, Any]:
    """Rename (and optionally move + write provenance metadata) for a cataloged media file."""
    media = conn.execute(
        "SELECT * FROM media WHERE id = ? AND missing = 0 AND recycled = 0",
        (media_id,),
    ).fetchone()
    if not media:
        raise LookupError("Media file was not found in the active library.")

    try:
        root = Path(media["root_path"]).resolve(strict=True)
        current_path = Path(media["path"]).resolve(strict=True)
        current_path.relative_to(root)
        if not current_path.is_file():
            raise OSError("File missing on disk")
    except (OSError, ValueError, RuntimeError) as exc:
        raise LookupError(
            "The file is no longer available inside its cataloged folder. Run a scan to refresh."
        ) from exc

    dest_dir = current_path.parent
    if restore_directory is not None:
        dest_dir = validate_local_move_destination(str(restore_directory), create_if_missing=True)
    elif rename_source != "revert":
        if move_to_dir is not None:
            if move_to_dir.strip():
                dest_dir = validate_local_move_destination(move_to_dir, create_if_missing=True)
        elif get_setting(conn, "rename_move_enabled", "false") == "true":
            cfg_dir = get_setting(conn, "rename_move_dir", "").strip()
            if cfg_dir:
                dest_dir = validate_local_move_destination(cfg_dir, create_if_missing=True)

    tag_map = load_tag_map(conn)
    plan = compute_media_rename_plan(conn, media, tag_map, target_dir_override=dest_dir)
    original_filename = plan["original_filename"]
    has_manual = isinstance(target_filename, str) and bool(target_filename.strip())

    # US-17.2 Strict Re-Rename Guard
    if plan["is_already_renamed"] and not force and not has_manual and rename_source != "revert":
        return {
            "ok": False,
            "code": "ALREADY_RENAMED",
            "media_id": media_id,
            "current_filename": media["filename"],
            "candidate_filename": plan["proposed_filename"],
            "original_filename": original_filename,
            "errors": [
                "This file has already been renamed and is protected from automatic re-renaming. "
                "Use Force Re-Rename to rebuild its name from updated tag hierarchies."
            ],
            "error": "This file has already been renamed. Use Force Re-Rename to apply new tag hierarchies.",
            "rename_plan": plan,
        }

    desired_filename = target_filename.strip() if has_manual else plan["proposed_filename"]
    same_dir = os.path.normcase(str(dest_dir)) == os.path.normcase(str(current_path.parent))

    if desired_filename == media["filename"] and same_dir:
        return {
            "ok": True,
            "changed": False,
            "moved": False,
            "media_id": media_id,
            "old_filename": media["filename"],
            "new_filename": media["filename"],
            "display_name": media["display_name"] or media["filename"],
            "original_filename": original_filename,
            "original_path": plan["original_path"],
            "path": str(current_path),
            "rename_plan": plan,
            "metadata_write": {"written": False, "mode": "off", "method": "none"},
        }

    validation = validate_candidate_filename(
        dest_dir, desired_filename, original_filename, current_path
    )
    if not validation["valid"]:
        return {
            "ok": False,
            "code": "INVALID_FILENAME",
            "media_id": media_id,
            "current_filename": media["filename"],
            "candidate_filename": desired_filename,
            "original_filename": original_filename,
            "target_directory": str(dest_dir),
            "errors": validation["errors"],
            "proposed_override": validation["proposed_override"],
            "error": " ".join(validation["errors"]),
        }

    new_path = dest_dir / desired_filename
    if same_dir:
        new_path.resolve(strict=False).relative_to(root)
    new_path_key_preview = os.path.normcase(str(new_path.resolve(strict=False)))

    ghost = conn.execute(
        "SELECT id, missing FROM media WHERE path_key = ? AND id != ?",
        (new_path_key_preview, media_id),
    ).fetchone()
    if ghost:
        if int(ghost["missing"]) == 1:
            conn.execute("DELETE FROM media WHERE id = ?", (int(ghost["id"]),))
        else:
            return {
                "ok": False,
                "code": "INVALID_FILENAME",
                "media_id": media_id,
                "current_filename": media["filename"],
                "candidate_filename": desired_filename,
                "original_filename": original_filename,
                "target_directory": str(dest_dir),
                "errors": [f"Another cataloged file already uses “{desired_filename}” in that folder."],
                "proposed_override": sanitize_filename_suggestion(
                    dest_dir, desired_filename, original_filename, current_path
                ),
                "error": f"Another cataloged file already uses “{desired_filename}” in that folder.",
            }

    tag_rows = conn.execute(
        """SELECT t.id, t.name, t.priority, t.parent_id
           FROM tags t JOIN media_tags mt ON mt.tag_id = t.id
           WHERE mt.media_id = ?
           ORDER BY CASE WHEN t.priority IS NULL THEN 1 ELSE 0 END,
                    t.priority ASC, t.name COLLATE NOCASE ASC""",
        (media_id,),
    ).fetchall()
    tags_snapshot = json.dumps([dict(r) for r in tag_rows], ensure_ascii=False)

    try:
        shutil.move(str(current_path), str(new_path))
    except OSError as exc:
        return {
            "ok": False,
            "code": "INVALID_FILENAME",
            "media_id": media_id,
            "current_filename": media["filename"],
            "candidate_filename": desired_filename,
            "original_filename": original_filename,
            "target_directory": str(dest_dir),
            "errors": [f"Filesystem rejected rename/move: {exc.strerror or exc}"],
            "proposed_override": sanitize_filename_suggestion(
                dest_dir, desired_filename, original_filename, current_path
            ),
            "error": f"Filesystem rejected rename/move: {exc.strerror or exc}",
        }

    # Keep any existing companion `<filename>.xmp` sidecar synchronized on disk!
    sync_companion_xmp_sidecar(current_path, new_path)

    resolved_new = new_path.resolve(strict=True)
    new_path_str = str(resolved_new)
    new_path_key = os.path.normcase(new_path_str)
    new_ext = resolved_new.suffix.lower()
    stat = resolved_new.stat()

    next_root_path = str(media["root_path"])
    next_root_key = str(media["root_key"])
    try:
        resolved_new.relative_to(root)
    except ValueError:
        next_root_path = str(dest_dir)
        next_root_key = os.path.normcase(next_root_path)

    old_filename = str(media["filename"])
    old_display = str(media["display_name"] or old_filename)
    new_display = desired_filename if old_display == old_filename else old_display
    orig_path_preserved = str(media["original_path"] or str(current_path))
    now = utc_now()

    conn.execute(
        """UPDATE media
           SET path = ?, path_key = ?, root_path = ?, root_key = ?,
               directory_path = ?, parent_folder = ?,
               original_path = ?, filename = ?, display_name = ?,
               extension = ?, mtime_ns = ?, last_seen_at = ?
           WHERE id = ?""",
        (
            new_path_str,
            new_path_key,
            next_root_path,
            next_root_key,
            str(resolved_new.parent),
            resolved_new.parent.name,
            orig_path_preserved,
            desired_filename,
            new_display,
            new_ext,
            stat.st_mtime_ns,
            now,
            media_id,
        ),
    )
    conn.execute(
        """INSERT INTO file_rename_history(
               media_id, old_filename, new_filename, old_path, new_path,
               rename_source, applied_tags_snapshot, created_at
           ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            media_id,
            old_filename,
            desired_filename,
            str(current_path),
            new_path_str,
            rename_source,
            tags_snapshot,
            now,
        ),
    )

    # Feature F-18: Write opt-in `.xmp` sidecar or embedded file metadata on rename/move!
    meta_write_info: dict[str, Any] = {"written": False, "mode": "off", "method": "none"}
    if rename_source != "revert":
        try:
            meta_write_info = write_media_file_metadata(conn, media_id)
        except (LookupError, OSError, ValueError) as exc:
            meta_write_info = {"written": False, "error": str(exc)}

    refreshed = conn.execute("SELECT * FROM media WHERE id = ?", (media_id,)).fetchone()
    updated_plan = compute_media_rename_plan(conn, refreshed, tag_map)
    return {
        "ok": True,
        "changed": True,
        "moved": not same_dir,
        "media_id": media_id,
        "old_filename": old_filename,
        "new_filename": desired_filename,
        "display_name": new_display,
        "original_filename": original_filename,
        "original_path": orig_path_preserved,
        "old_path": str(current_path),
        "path": new_path_str,
        "rename_plan": updated_plan,
        "metadata_write": meta_write_info,
    }


def escape_like_literal(raw: str) -> str:
    """Escape SQLite LIKE wildcards so '%' and '_' match literally."""
    return raw.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def build_original_filename_filter_sql(operator: str, query_text: str) -> tuple[str, list[Any]]:
    """Build SQL WHERE clause fragment for original_filename rules (US-4.5.2)."""
    q = query_text.strip()
    if not q:
        return "", []
    esc = escape_like_literal(q)
    op = (operator or "contains").lower()
    if op == "begins_with":
        return " AND m.original_filename LIKE ? ESCAPE '\\' COLLATE NOCASE", [f"{esc}%"]
    if op == "ends_with":
        return " AND m.original_filename LIKE ? ESCAPE '\\' COLLATE NOCASE", [f"%{esc}"]
    if op == "equals":
        return " AND m.original_filename = ? COLLATE NOCASE", [q]
    if op == "not_contains":
        return " AND m.original_filename NOT LIKE ? ESCAPE '\\' COLLATE NOCASE", [f"%{esc}%"]
    return " AND m.original_filename LIKE ? ESCAPE '\\' COLLATE NOCASE", [f"%{esc}%"]
