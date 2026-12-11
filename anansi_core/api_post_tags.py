"""HTTP POST handlers for directory scan, tag configuration, settings & Undo/Redo (F-22)."""

from __future__ import annotations

import base64
import binascii
import json
import re
import sqlite3
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, quote, unquote, urlsplit

from . import config
from .config import resolve_mime_type
from .db import (
    apply_logged_action,
    db_session,
    get_history_state,
    get_setting,
    get_stats,
    record_action,
    set_setting,
    utc_now,
)
from .duplicates import find_duplicate_groups, resolve_duplicate_group
from .metadata_writer import detect_local_metadata_tools, write_media_file_metadata
from .reactions import bulk_update_favorites, load_reactions_for_media_ids, validate_emoji_token
from .recycle import (
    bulk_recycle_media,
    is_inside_recycle_dir,
    permanently_delete_recycled_media,
    restore_media_from_recycle_bin,
    send_media_to_recycle_bin,
)
from .renamer import (
    build_original_filename_filter_sql,
    compute_media_rename_plan,
    escape_like_literal,
    execute_media_rename,
    validate_local_move_destination,
)
from .db_importer import import_sqlite_database
from .environment import update_environment_paths
from .molt_launcher import (
    execute_manual_load_old_version_data,
    prepare_and_molt_to_new_version,
    preview_old_version_data,
)
from .startup_profiler import record_client_boot_trace
from .presets_portability import (
    delete_filter_preset,
    export_catalog_csv,
    export_snapshot_json,
    preview_or_import_snapshot_json,
    save_filter_preset,
    toggle_pin_filter_preset,
)
from .catalogs import create_catalog, parse_catalog_id_param, remove_catalog, update_catalog
from .scanner import SCAN_LOCK, SCAN_STATE, start_scan, start_scan_all_catalogs
from .relationships import (
    cleanup_empty_system_relationships_tag,
    create_or_get_relationship,
    create_people_group,
    delete_people_group,
    delete_relationship,
    is_reserved_relationships_tag_name,
    update_people_group,
)
from .users import record_user_event, set_active_user
from .tags import (
    analyze_priority_conflict,
    backfill_ancestors_for_tag,
    bulk_update_media_tags,
    enrich_tags_for_api,
    get_ancestor_chain,
    get_descendant_ids,
    load_assigned_tag_ids_by_media,
    load_tag_map,
    load_tags_for_media_ids,
    find_abbreviation_conflict,
    parse_optional_abbreviation,
    parse_optional_priority,
    set_single_tag_relation,
    sync_tag_relations_list,
)
from .thumbnails import (
    format_thumbnail_fields,
    save_thumbnail_bytes,
    try_ffmpeg_middle_thumbnail,
)


class PostTagsSettingsMixin:
    """Mixin handling scan, tag CRUD/priority, settings, and history POST routes."""

    def _handle_tags_and_settings_post(self, path: str, body: dict[str, Any]) -> bool:
        # Saved Smart Filter Presets POST routes (Feature F-21: US-21.1)
        if path == "/api/filter-presets":
            with db_session() as conn:
                preset = save_filter_preset(
                    conn,
                    name=str(body.get("name", "")),
                    scope=str(body.get("scope", "all")),
                    pinned=bool(body.get("pinned", True)),
                    filter_config=body.get("config") if isinstance(body.get("config"), dict) else {},
                )
            self._send_json(201, {"ok": True, "preset": preset})
            return True

        preset_pin_id = self._read_path_id(path, "/api/filter-presets/", "/pin")
        if preset_pin_id is not None:
            with db_session() as conn:
                preset = toggle_pin_filter_preset(conn, preset_pin_id, bool(body.get("pinned", True)))
            self._send_json(200, {"ok": True, "preset": preset})
            return True

        preset_del_id = self._read_path_id(path, "/api/filter-presets/", "/delete")
        if preset_del_id is not None:
            with db_session() as conn:
                res = delete_filter_preset(conn, preset_del_id)
            self._send_json(200, res)
            return True

        # Local JSON/CSV Snapshot Export & Import POST routes (Feature F-19: US-19.1 & US-19.2)
        if path == "/api/export/json":
            with db_session() as conn:
                res = export_snapshot_json(
                    conn,
                    include_media=bool(body.get("include_media", True)),
                    include_comments=bool(body.get("include_comments", True)),
                    include_presets=bool(body.get("include_presets", True)),
                )
            self._send_json(200, res)
            return True

        if path == "/api/export/csv":
            cat_id = parse_catalog_id_param(str(body.get("catalog_id", "")))
            with db_session() as conn:
                res = export_catalog_csv(conn, catalog_id=cat_id)
            self._send_json(200, res)
            return True

        if path == "/api/import/json-preview" or path == "/api/import/json-apply":
            dry_run = path.endswith("preview")
            snap_raw = body.get("snapshot")
            if isinstance(snap_raw, str):
                try:
                    snap_obj = json.loads(snap_raw)
                except json.JSONDecodeError as exc:
                    self._send_json(400, {"error": f"Invalid snapshot JSON: {exc}"})
                    return True
            elif isinstance(snap_raw, dict):
                snap_obj = snap_raw
            else:
                self._send_json(400, {"error": "Provide a valid JSON snapshot object or text."})
                return True
            with db_session() as conn:
                res = preview_or_import_snapshot_json(conn, snap_obj, dry_run=dry_run)
            self._send_json(200, res)
            return True

        if path == "/api/users/active":
            with db_session() as conn:
                user_obj = set_active_user(conn, str(body.get("username", "")))
            self._send_json(200, {"ok": True, "user": user_obj})
            return True

        if path == "/api/db/import":
            with db_session() as conn:
                res = import_sqlite_database(
                    conn,
                    str(body.get("source_path", "")),
                    thumbnails_dir_override=str(body.get("thumbnails_dir", "")),
                    is_startup_auto=False,
                )
            self._send_json(200, res)
            return True

        if path == "/api/catalogs":
            with db_session() as conn:
                cat = create_catalog(
                    conn,
                    name=str(body.get("name", "")),
                    description=str(body.get("description", "")),
                    root_path_str=str(body.get("root_path", "")),
                )
            self._send_json(201, {"ok": True, "catalog": cat})
            return True

        if path == "/api/catalogs/scan-all":
            started, message = start_scan_all_catalogs()
            if started:
                with db_session() as conn:
                    record_user_event(
                        conn,
                        action_type="scan_all_catalogs",
                        category="catalogs",
                        summary="Started scan across all configured catalogs",
                    )
            self._send_json(202 if started else 400, {"started": started, "message": message})
            return True

        cat_rem_id = self._read_path_id(path, "/api/catalogs/", "/remove")
        if cat_rem_id is not None:
            with db_session() as conn:
                res = remove_catalog(conn, cat_rem_id)
            self._send_json(200, res)
            return True

        cat_upd_id = self._read_path_id(path, "/api/catalogs/")
        if cat_upd_id is not None:
            with db_session() as conn:
                cat = update_catalog(
                    conn,
                    cat_upd_id,
                    name=str(body.get("name", "")),
                    description=str(body.get("description", "")),
                    root_path_str=str(body.get("root_path", "")),
                )
            self._send_json(200, {"ok": True, "catalog": cat})
            return True

        if path == "/api/scan":
            root_str = str(body.get("root", ""))
            cat_id = parse_catalog_id_param(str(body.get("catalog_id", "")))
            started, message = start_scan(root_text=root_str, catalog_id=cat_id)
            if started:
                with db_session() as conn:
                    record_user_event(
                        conn,
                        action_type="scan_started",
                        category="catalogs",
                        summary=message,
                    )
            self._send_json(202 if started else 400, {"started": started, "message": message})
            return True

        # Manual People-Groups & Canonical `Rel-*` Relationship POST routes (Feature F-73)
        if path == "/api/relationships/groups":
            with db_session() as conn:
                res = create_people_group(
                    conn,
                    name=str(body.get("name") or ""),
                    notes=str(body.get("notes") or ""),
                )
            self._send_json(201, res)
            return True

        grp_upd_id = self._read_path_id(path, "/api/relationships/groups/", "/update")
        if grp_upd_id is not None:
            with db_session() as conn:
                res = update_people_group(
                    conn,
                    grp_upd_id,
                    name=str(body["name"]) if "name" in body and body["name"] is not None else None,
                    notes=str(body["notes"]) if "notes" in body and body["notes"] is not None else None,
                )
            self._send_json(200, res)
            return True

        grp_del_id = self._read_path_id(path, "/api/relationships/groups/", "/delete")
        if grp_del_id is not None:
            with db_session() as conn:
                res = delete_people_group(conn, grp_del_id)
            self._send_json(200, res)
            return True

        if path == "/api/relationships":
            raw_gids = body.get("group_ids")
            gids = [int(x) for x in raw_gids if isinstance(x, int) or str(x).isdigit()] if isinstance(raw_gids, list) else None
            raw_gnames = body.get("group_names")
            gnames = [str(x) for x in raw_gnames if str(x).strip()] if isinstance(raw_gnames, list) else None
            with db_session() as conn:
                res = create_or_get_relationship(
                    conn,
                    group_ids=gids,
                    group_names=gnames,
                    notes=str(body.get("notes") or ""),
                    priority=body.get("priority"),
                )
            self._send_json(201 if res.get("created") else 200, res)
            return True

        rel_del_id = self._read_path_id(path, "/api/relationships/", "/delete")
        if rel_del_id is not None:
            with db_session() as conn:
                res = delete_relationship(conn, rel_del_id)
            self._send_json(200, res)
            return True

        if path == "/api/tags":
            name = str(body.get("name", "")).strip()
            if not name:
                self._send_json(400, {"error": "A tag name is required."})
                return True
            if len(name) > config.TAG_NAME_MAX_LEN:
                self._send_json(400, {"error": f"Tag names must be {config.TAG_NAME_MAX_LEN} characters or fewer."})
                return True
            if is_reserved_relationships_tag_name(name):
                self._send_json(
                    400,
                    {"error": "“Relationships” is reserved for the system Relationships parent tag and cannot be created manually."},
                )
                return True

            abbreviation = parse_optional_abbreviation(body.get("abbreviation"))
            priority = parse_optional_priority(body.get("priority"))
            raw_parent = body.get("parent_id")
            if raw_parent is None or raw_parent == "":
                parent_id = None
            elif isinstance(raw_parent, int) or (isinstance(raw_parent, str) and raw_parent.isdigit()):
                parent_id = int(raw_parent)
            else:
                self._send_json(400, {"error": "Invalid parent tag selection."})
                return True
            is_collection = 1 if bool(body.get("is_collection", False)) else 0
            raw_rel_ids = body.get("related_tag_ids")
            initial_related_ids: list[int] = []
            if raw_rel_ids is not None:
                if not isinstance(raw_rel_ids, list):
                    self._send_json(400, {"error": "related_tag_ids must be a list of tag IDs."})
                    return True
                for x in raw_rel_ids:
                    if isinstance(x, int) or (isinstance(x, str) and str(x).isdigit()):
                        if int(x) not in initial_related_ids:
                            initial_related_ids.append(int(x))

            with db_session() as conn:
                dup = conn.execute(
                    "SELECT id, name FROM tags WHERE name = ? COLLATE NOCASE",
                    (name,),
                ).fetchone()
                if dup:
                    self._send_json(
                        409,
                        {"error": f"A tag named “{dup['name']}” already exists."},
                    )
                    return True

                if parent_id is not None:
                    p_exists = conn.execute(
                        "SELECT id, COALESCE(is_system, 0) AS is_system FROM tags WHERE id = ?", (parent_id,)
                    ).fetchone()
                    if not p_exists:
                        self._send_json(400, {"error": "Selected parent tag does not exist."})
                        return True
                    if int(p_exists["is_system"]) == 1:
                        self._send_json(
                            400,
                            {"error": "Only Relationship (Rel-*) tags can be nested under the system “Relationships” tag."},
                        )
                        return True

                if abbreviation is not None:
                    abbr_conflict = find_abbreviation_conflict(conn, abbreviation)
                    if abbr_conflict:
                        self._send_json(
                            409,
                            {
                                "error": f"Abbreviation “{abbr_conflict['abbreviation']}” is already used by tag “{abbr_conflict['name']}”.",
                                "code": "ABBREVIATION_CONFLICT",
                                "conflicting_tag": abbr_conflict,
                            },
                        )
                        return True

                if priority is not None:
                    conflict = analyze_priority_conflict(conn, priority)
                    if conflict:
                        self._send_json(409, conflict)
                        return True

                now = utc_now()
                cursor = conn.execute(
                    "INSERT INTO tags(name, abbreviation, priority, parent_id, is_collection, created_at) "
                    "VALUES (?, ?, ?, ?, ?, ?)",
                    (name, abbreviation, priority, parent_id, is_collection, now),
                )
                tag_id = int(cursor.lastrowid)
                if initial_related_ids:
                    sync_tag_relations_list(conn, tag_id, initial_related_ids, record_history=False)
                record_action(
                    conn,
                    "tag_create",
                    {
                        "tag_id": tag_id,
                        "name": name,
                        "abbreviation": abbreviation,
                        "priority": priority,
                        "parent_id": parent_id,
                        "is_collection": is_collection,
                        "related_tag_ids": initial_related_ids,
                        "created_at": now,
                    },
                )
                record_user_event(conn, action_type="tag_created", category="tags", tag_id=tag_id, summary=f"Created tag “{name}”")
                tag_map = load_tag_map(conn)
                created_tag = next(
                    (t for t in enrich_tags_for_api(tag_map) if t["id"] == tag_id),
                    {"id": tag_id, "name": name},
                )
            self._send_json(201, created_tag)
            return True

        # Atomic multi-tag priority reassignment (US-3.1.3):
        #   - mode="insert_shift": assigns priority to tag_id and shifts the
        #     contiguous conflicting span up (-1) or down (+1) into nearest open slot.
        #   - mode="swap": swaps priorities between tag_id and other_tag_id.
        #   - mode="batch": applies [{tag_id, priority}, ...] atomically.
        if path == "/api/tags/priorities":
            mode = str(body.get("mode", "batch")).lower()
            with db_session() as conn:
                rows = conn.execute("SELECT id, name, priority FROM tags").fetchall()
                by_id = {int(r["id"]): dict(r) for r in rows}
                updates: dict[int, int | None] = {}

                if mode == "insert_shift":
                    raw_tid = body.get("tag_id")
                    if not (isinstance(raw_tid, int) or (isinstance(raw_tid, str) and str(raw_tid).isdigit())):
                        self._send_json(400, {"error": "Valid tag_id is required."})
                        return True
                    tag_id = int(raw_tid)
                    target_prio = parse_optional_priority(body.get("priority"))
                    direction = str(body.get("direction", "down")).lower()
                    if tag_id not in by_id or target_prio is None:
                        self._send_json(400, {"error": "Valid tag_id and priority are required."})
                        return True

                    conflict = analyze_priority_conflict(conn, target_prio, exclude_tag_id=tag_id)
                    updates[tag_id] = target_prio
                    if conflict:
                        if direction == "down":
                            if conflict["nearest_higher"] is None:
                                self._send_json(
                                    409,
                                    {"error": "No higher priority number (<= 999999) is open to shift into."},
                                )
                                return True
                            for item in [conflict["conflicting_tag"], *conflict["higher_span_tags"]]:
                                updates[int(item["id"])] = int(item["priority"]) + 1
                        elif direction == "up":
                            if conflict["nearest_lower"] is None:
                                self._send_json(
                                    409,
                                    {"error": "No lower priority number (>= 0) is open to shift into."},
                                )
                                return True
                            for item in [*conflict["lower_span_tags"], conflict["conflicting_tag"]]:
                                updates[int(item["id"])] = int(item["priority"]) - 1
                        else:
                            self._send_json(400, {"error": "direction must be 'up' or 'down'."})
                            return True

                elif mode == "swap":
                    t1 = body.get("tag_id")
                    t2 = body.get("other_tag_id")
                    if not (isinstance(t1, int) and isinstance(t2, int)) or t1 not in by_id or t2 not in by_id:
                        self._send_json(400, {"error": "Valid tag_id and other_tag_id are required."})
                        return True
                    updates[t1] = by_id[t2]["priority"]
                    updates[t2] = by_id[t1]["priority"]

                else:
                    raw_list = body.get("assignments")
                    if not isinstance(raw_list, list) or not raw_list:
                        self._send_json(400, {"error": "assignments must be a non-empty list."})
                        return True
                    for entry in raw_list:
                        if not isinstance(entry, dict) or "tag_id" not in entry:
                            self._send_json(400, {"error": "Each assignment requires tag_id and priority."})
                            return True
                        tid = int(entry["tag_id"])
                        if tid not in by_id:
                            self._send_json(404, {"error": f"Tag #{tid} does not exist."})
                            return True
                        updates[tid] = parse_optional_priority(entry.get("priority"))

                # Validate final uniqueness across all tags before mutating.
                final_prios: dict[int, int] = {}
                for tid, info in by_id.items():
                    fp = updates[tid] if tid in updates else info["priority"]
                    if fp is None:
                        continue
                    fp_int = int(fp)
                    if fp_int in final_prios:
                        other_id = final_prios[fp_int]
                        self._send_json(
                            409,
                            {
                                "error": (
                                    f"Priority #{fp_int} cannot be assigned to both "
                                    f"“{by_id[other_id]['name']}” and “{by_id[tid]['name']}”."
                                )
                            },
                        )
                        return True
                    final_prios[fp_int] = tid

                # Null out modified tags first so swaps never hit unique constraint mid-flight.
                for tid in updates:
                    conn.execute("UPDATE tags SET priority = NULL WHERE id = ?", (tid,))
                for tid, new_p in updates.items():
                    conn.execute("UPDATE tags SET priority = ? WHERE id = ?", (new_p, tid))

                if updates:
                    record_user_event(
                        conn,
                        action_type="tag_priority_reordered",
                        category="tags",
                        quantity=len(updates),
                        summary=f"Reordered priorities ({mode}) across {len(updates)} tag(s)",
                        payload={"mode": mode, "count": len(updates)},
                    )
                updated_tags = enrich_tags_for_api(load_tag_map(conn))
            self._send_json(
                200,
                {"ok": True, "updated_count": len(updates), "tags": updated_tags},
            )
            return True

        # Delete a tag safely while lifting any direct child tags to its parent.
        tag_id_delete = self._read_path_id(path, "/api/tags/", "/delete")
        if tag_id_delete is not None:
            with db_session() as conn:
                current = conn.execute(
                    "SELECT id, parent_id, COALESCE(is_system, 0) AS is_system, COALESCE(is_relationship, 0) AS is_relationship "
                    "FROM tags WHERE id = ?",
                    (tag_id_delete,),
                ).fetchone()
                if not current:
                    self._send_json(404, {"error": "Tag was not found."})
                    return True
                if int(current["is_system"]) == 1:
                    self._send_json(
                        400,
                        {"error": "The system “Relationships” parent tag is protected and cannot be deleted."},
                    )
                    return True
                conn.execute(
                    "UPDATE tags SET parent_id = ? WHERE parent_id = ?",
                    (current["parent_id"], tag_id_delete),
                )
                conn.execute("DELETE FROM tags WHERE id = ?", (tag_id_delete,))
                if int(current["is_relationship"]) == 1:
                    cleanup_empty_system_relationships_tag(conn)
            self._send_json(200, {"ok": True, "deleted_id": tag_id_delete})
            return True

        # Link or unlink symmetric peer Related Tags (Feature F-77: US-77.1).
        tag_id_related = self._read_path_id(path, "/api/tags/", "/related")
        if tag_id_related is not None:
            with db_session() as conn:
                if isinstance(body.get("related_tag_ids"), list):
                    desired_ids = [
                        int(x)
                        for x in body["related_tag_ids"]
                        if isinstance(x, int) or (isinstance(x, str) and str(x).isdigit())
                    ]
                    changes = sync_tag_relations_list(conn, tag_id_related, desired_ids, record_history=True)
                    all_tags = enrich_tags_for_api(load_tag_map(conn))
                    tag_obj = next((t for t in all_tags if int(t["id"]) == tag_id_related), None)
                    if changes and tag_obj:
                        record_user_event(
                            conn,
                            action_type="tag_relations_updated",
                            category="tags",
                            tag_id=tag_id_related,
                            quantity=len(changes),
                            summary=f"Updated related peer tags on “{tag_obj['name']}” ({len(desired_ids)} linked)",
                            payload={"tag_id": tag_id_related, "related_tag_ids": desired_ids},
                        )
                    self._send_json(
                        200,
                        {"ok": True, "changed_count": len(changes), "tag": tag_obj, "tags": all_tags},
                    )
                    return True

                raw_peer = body.get("related_tag_id")
                if not (isinstance(raw_peer, int) or (isinstance(raw_peer, str) and str(raw_peer).isdigit())):
                    self._send_json(400, {"error": "Valid related_tag_id integer is required."})
                    return True
                linked_flag = bool(body.get("linked", True))
                res = set_single_tag_relation(conn, tag_id_related, int(raw_peer), linked_flag)
                if res.get("changed") and res.get("tag") and res.get("related_tag"):
                    record_user_event(
                        conn,
                        action_type="tag_relation_added" if linked_flag else "tag_relation_removed",
                        category="tags",
                        tag_id=tag_id_related,
                        summary=(
                            f"Linked related tags “{res['tag']['name']}” ↔ “{res['related_tag']['name']}”"
                            if linked_flag
                            else f"Unlinked related tags “{res['tag']['name']}” ↔ “{res['related_tag']['name']}”"
                        ),
                        payload={"tag_id": tag_id_related, "related_tag_id": int(raw_peer), "linked": linked_flag},
                    )
            self._send_json(200, res)
            return True

        # Update tag configuration: name, priority, parent_id (cycle-safe), is_collection (F-03).
        tag_id_update = self._read_path_id(path, "/api/tags/")
        if tag_id_update is not None:
            with db_session() as conn:
                current = conn.execute(
                    "SELECT * FROM tags WHERE id = ?", (tag_id_update,)
                ).fetchone()
                if not current:
                    self._send_json(404, {"error": "Tag was not found."})
                    return True

                if int(current["is_system"] or 0) == 1:
                    self._send_json(
                        400,
                        {"error": "The system “Relationships” parent tag is managed automatically and cannot be modified."},
                    )
                    return True

                name = str(body.get("name", current["name"])).strip()
                if not name:
                    self._send_json(400, {"error": "A tag name cannot be empty."})
                    return True
                if len(name) > config.TAG_NAME_MAX_LEN:
                    self._send_json(400, {"error": f"Tag names must be {config.TAG_NAME_MAX_LEN} characters or fewer."})
                    return True
                if is_reserved_relationships_tag_name(name) and name.lower() != str(current["name"]).lower():
                    self._send_json(
                        400,
                        {"error": "“Relationships” is reserved for the system Relationships parent tag."},
                    )
                    return True
                if int(current["is_relationship"] or 0) == 1 and name != current["name"]:
                    self._send_json(
                        400,
                        {"error": "Relationship (Rel-*) tag names are generated alphabetically from their member groups. Rename the group in Groups & Relationships instead."},
                    )
                    return True

                dup = conn.execute(
                    "SELECT id, name FROM tags WHERE name = ? COLLATE NOCASE AND id != ?",
                    (name, tag_id_update),
                ).fetchone()
                if dup:
                    self._send_json(
                        409,
                        {"error": f"Another tag named “{dup['name']}” already exists."},
                    )
                    return True

                old_abbrev = (str(current["abbreviation"]).strip() or None) if current["abbreviation"] else None
                abbreviation = (
                    parse_optional_abbreviation(body.get("abbreviation"))
                    if "abbreviation" in body
                    else old_abbrev
                )
                if abbreviation is not None:
                    abbr_conflict = find_abbreviation_conflict(
                        conn, abbreviation, exclude_tag_id=tag_id_update
                    )
                    if abbr_conflict:
                        self._send_json(
                            409,
                            {
                                "error": f"Abbreviation “{abbr_conflict['abbreviation']}” is already used by tag “{abbr_conflict['name']}”.",
                                "code": "ABBREVIATION_CONFLICT",
                                "conflicting_tag": abbr_conflict,
                            },
                        )
                        return True

                priority = (
                    parse_optional_priority(body.get("priority"))
                    if "priority" in body
                    else current["priority"]
                )
                if priority is not None:
                    conflict = analyze_priority_conflict(
                        conn, priority, exclude_tag_id=tag_id_update
                    )
                    if conflict:
                        self._send_json(409, conflict)
                        return True

                if "parent_id" in body:
                    raw_parent = body.get("parent_id")
                    if raw_parent is None or raw_parent == "":
                        parent_id = None
                    elif isinstance(raw_parent, int) or (
                        isinstance(raw_parent, str) and str(raw_parent).isdigit()
                    ):
                        parent_id = int(raw_parent)
                    else:
                        self._send_json(400, {"error": "Invalid parent_id."})
                        return True
                else:
                    parent_id = current["parent_id"]

                if int(current["is_relationship"] or 0) == 1 and parent_id != current["parent_id"]:
                    self._send_json(
                        400,
                        {"error": "Relationship (Rel-*) tags always stay nested under the system “Relationships” parent tag."},
                    )
                    return True

                tag_map = load_tag_map(conn)
                if parent_id is not None:
                    if parent_id == tag_id_update:
                        self._send_json(
                            400,
                            {"error": "A tag cannot be assigned as its own parent."},
                        )
                        return True
                    if parent_id not in tag_map:
                        self._send_json(
                            400,
                            {"error": "Selected parent tag does not exist."},
                        )
                        return True
                    if bool(tag_map[parent_id].get("is_system")) and not int(current["is_relationship"] or 0):
                        self._send_json(
                            400,
                            {"error": "Only Relationship (Rel-*) tags can be nested under the system “Relationships” tag."},
                        )
                        return True
                    descendants = get_descendant_ids(tag_id_update, tag_map)
                    if parent_id in descendants:
                        self._send_json(
                            400,
                            {
                                "error": (
                                    f"Cannot set “{tag_map[parent_id]['name']}” as parent of "
                                    f"“{name}” because it is already a descendant of “{name}”."
                                )
                            },
                        )
                        return True

                is_collection = (
                    (1 if bool(body["is_collection"]) else 0)
                    if "is_collection" in body
                    else int(current["is_collection"])
                )
                parent_changed = parent_id != current["parent_id"]
                abbrev_changed = abbreviation != old_abbrev
                conn.execute(
                    "UPDATE tags SET name = ?, abbreviation = ?, priority = ?, parent_id = ?, is_collection = ? "
                    "WHERE id = ?",
                    (name, abbreviation, priority, parent_id, is_collection, tag_id_update),
                )
                if abbrev_changed:
                    record_action(
                        conn,
                        "tag_abbreviation",
                        {
                            "tag_id": tag_id_update,
                            "before": old_abbrev,
                            "after": abbreviation,
                        },
                    )
                    record_user_event(
                        conn,
                        action_type="tag_abbreviation_updated",
                        category="tags",
                        tag_id=tag_id_update,
                        summary=(
                            f"Set file-name abbreviation “{abbreviation}” on tag “{name}”"
                            if abbreviation
                            else f"Cleared file-name abbreviation on tag “{name}”"
                        ),
                        payload={"tag_id": tag_id_update, "before": old_abbrev, "after": abbreviation},
                    )
                backfilled = 0
                if parent_changed:
                    record_action(
                        conn,
                        "tag_parent",
                        {
                            "tag_id": tag_id_update,
                            "before": current["parent_id"],
                            "after": parent_id,
                        },
                    )
                    new_parent_name = tag_map[parent_id]["name"] if parent_id is not None else "Top-Level Root"
                    record_user_event(
                        conn,
                        action_type="tag_reparented",
                        category="tags",
                        tag_id=tag_id_update,
                        summary=f"Moved tag “{name}” under “{new_parent_name}”",
                        payload={"tag_id": tag_id_update, "parent_id": parent_id},
                    )
                    if parent_id is not None:
                        backfilled = backfill_ancestors_for_tag(conn, tag_id_update)

                if "related_tag_ids" in body:
                    raw_rlist = body.get("related_tag_ids")
                    if not isinstance(raw_rlist, list):
                        self._send_json(400, {"error": "related_tag_ids must be a list of tag IDs."})
                        return True
                    parsed_rids = [
                        int(x)
                        for x in raw_rlist
                        if isinstance(x, int) or (isinstance(x, str) and str(x).isdigit())
                    ]
                    rel_changes = sync_tag_relations_list(conn, tag_id_update, parsed_rids, record_history=True)
                    if rel_changes:
                        record_user_event(
                            conn,
                            action_type="tag_relations_updated",
                            category="tags",
                            tag_id=tag_id_update,
                            quantity=len(rel_changes),
                            summary=f"Updated related peer tags on “{name}” ({len(parsed_rids)} linked)",
                            payload={"tag_id": tag_id_update, "related_tag_ids": parsed_rids},
                        )

                updated_tag = next(
                    (
                        t
                        for t in enrich_tags_for_api(load_tag_map(conn))
                        if t["id"] == tag_id_update
                    ),
                    None,
                )
            self._send_json(
                200,
                {"ok": True, "tag": updated_tag, "ancestors_backfilled": backfilled},
            )
            return True

        if path == "/api/diagnostics/client-boot":
            diag = record_client_boot_trace(body)
            self._send_json(200, {"ok": True, **diag})
            return True

        if path == "/api/molt/preview-old-version":
            source_spec = str(body.get("source") or "").strip()
            thumbs_dir = str(body.get("thumbnails_dir") or "").strip()
            extra_dir = str(body.get("search_dir") or "").strip()
            with db_session() as conn:
                preview = preview_old_version_data(
                    conn,
                    source_spec=source_spec,
                    thumbnails_dir_override=thumbs_dir,
                    extra_search_dir=extra_dir,
                )
            self._send_json(200, preview)
            return True

        if path == "/api/molt/load-old-version":
            source_spec = str(body.get("source") or "").strip()
            thumbs_dir = str(body.get("thumbnails_dir") or "").strip()
            extra_dir = str(body.get("search_dir") or "").strip()
            confirmed = bool(body.get("confirmed", False))
            with db_session() as conn:
                res = execute_manual_load_old_version_data(
                    conn,
                    source_spec=source_spec,
                    thumbnails_dir_override=thumbs_dir,
                    extra_search_dir=extra_dir,
                    confirmed=confirmed,
                )
            self._send_json(200, res)
            return True

        if path == "/api/molt/launch":
            target_spec = str(body.get("target") or "").strip()
            dest_dir = str(body.get("destination_dir") or "").strip()
            extra_dir = str(body.get("search_dir") or "").strip()
            cur_port = int(self.server.server_address[1]) if getattr(self, "server", None) else 8765
            raw_tport = body.get("target_port")
            tport = int(raw_tport) if (isinstance(raw_tport, int) or (isinstance(raw_tport, str) and raw_tport.isdigit())) else cur_port
            if not 1 <= tport <= 65535:
                self._send_json(400, {"error": "target_port must be between 1 and 65535."})
                return True
            exec_handoff = bool(body.get("execute_handoff", True))
            exit_old = bool(body.get("exit_old_process", True))
            open_br = bool(body.get("open_browser", False))
            res = prepare_and_molt_to_new_version(
                target_spec=target_spec,
                destination_dir=dest_dir,
                extra_search_dir=extra_dir,
                http_server=getattr(self, "server", None),
                current_port=cur_port,
                target_port=tport,
                execute_handoff=exec_handoff,
                exit_old_process=exit_old,
                open_browser=open_br,
            )
            self._send_json(200, res)
            return True

        if path == "/api/environment":
            act = str(body.get("action") or "save").strip().lower()
            copy_flag = bool(body.get("copy_existing", True))
            paths_arg = body.get("paths") if isinstance(body.get("paths"), dict) else {}
            res = update_environment_paths(
                proposed_paths=paths_arg,
                copy_existing=copy_flag,
                reset_to_defaults=(act == "reset"),
            )
            self._send_json(200, res)
            return True

        if path == "/api/settings":
            allowed = {
                "muted", "auto_advance", "rename_on_next",
                "rename_move_enabled", "rename_move_dir",
                "metadata_write_mode", "metadata_preserve_mtime",
                "playback_rate", "tag_sort_by", "tag_sort_dir", "nav_state",
                "active_catalog_id", "queue_sort_by", "queue_sort_dir",
                "default_queue_filter", "library_page_size",
                "thumbnail_width_px", "thumbnail_quality", "thumbnail_auto_generate",
                "thumbnail_sampling_mode", "thumbnail_interval_sec", "thumbnail_fixed_count", "thumbnail_scrub_interval_ms",
                "dup_mode", "dup_video_min_similarity", "dup_video_sample_count", "dup_video_subclip_enabled", "dup_video_keeper_pref",
                "face_match_min_similarity", "face_cluster_min_similarity", "face_auto_apply_linked_tag", "face_video_sample_mode",
                "studio_rail_collapsed", "visual_theme", "collapse_relationship_tags",
            }
            valid_queue_sorts = {
                "create_date", "filename", "location", "path", "parent_folder",
                "modified_date", "size", "original_filename", "first_seen",
                "reactions", "random",
            }
            valid_sort_by = {"name", "priority", "created_at", "usage_count", "last_used"}
            valid_sort_dir = {"asc", "desc"}
            with db_session() as conn:
                for key, value in body.items():
                    if key not in allowed:
                        continue
                    if key in {"muted", "auto_advance", "rename_on_next", "rename_move_enabled", "metadata_preserve_mtime", "thumbnail_auto_generate", "dup_video_subclip_enabled", "face_auto_apply_linked_tag", "studio_rail_collapsed", "collapse_relationship_tags"}:
                        if not isinstance(value, bool):
                            self._send_json(400, {"error": f"{key} must be true or false."})
                            return True
                        set_setting(conn, key, "true" if value else "false")
                    elif key == "playback_rate":
                        try:
                            rate = float(value)
                        except (TypeError, ValueError):
                            self._send_json(400, {"error": "playback_rate must be numeric."})
                            return True
                        if not 0.25 <= rate <= 4:
                            self._send_json(400, {"error": "playback_rate must be between 0.25 and 4."})
                            return True
                        set_setting(conn, key, str(rate))
                    elif key == "tag_sort_by":
                        if value not in valid_sort_by:
                            self._send_json(400, {"error": "Invalid tag_sort_by option."})
                            return True
                        set_setting(conn, key, str(value))
                    elif key == "tag_sort_dir":
                        if value not in valid_sort_dir:
                            self._send_json(400, {"error": "Invalid tag_sort_dir option."})
                            return True
                        set_setting(conn, key, str(value))
                    elif key == "active_catalog_id":
                        raw_cat = str(value).strip().lower()
                        if raw_cat != "all" and not raw_cat.isdigit():
                            self._send_json(400, {"error": "active_catalog_id must be 'all' or a catalog ID."})
                            return True
                        set_setting(conn, "active_catalog_id", raw_cat)
                    elif key == "queue_sort_by":
                        if value not in valid_queue_sorts:
                            self._send_json(400, {"error": "Invalid queue_sort_by option."})
                            return True
                        set_setting(conn, "queue_sort_by", str(value))
                    elif key == "queue_sort_dir":
                        if value not in valid_sort_dir:
                            self._send_json(400, {"error": "Invalid queue_sort_dir option."})
                            return True
                        set_setting(conn, "queue_sort_dir", str(value))
                    elif key == "default_queue_filter":
                        if value not in {"untagged", "all", "tagged", "favorites"}:
                            self._send_json(400, {"error": "Invalid default_queue_filter option."})
                            return True
                        set_setting(conn, "default_queue_filter", str(value))
                    elif key == "library_page_size":
                        try:
                            ps = int(value)
                        except (TypeError, ValueError):
                            self._send_json(400, {"error": "library_page_size must be an integer."})
                            return True
                        if not 20 <= ps <= 250:
                            self._send_json(400, {"error": "library_page_size must be between 20 and 250."})
                            return True
                        set_setting(conn, "library_page_size", str(ps))
                    elif key == "thumbnail_width_px":
                        try:
                            tw = int(value)
                        except (TypeError, ValueError):
                            self._send_json(400, {"error": "thumbnail_width_px must be an integer."})
                            return True
                        if not 160 <= tw <= 1280:
                            self._send_json(400, {"error": "thumbnail_width_px must be between 160 and 1280."})
                            return True
                        set_setting(conn, "thumbnail_width_px", str(tw))
                    elif key == "thumbnail_quality":
                        try:
                            tq = int(value)
                        except (TypeError, ValueError):
                            self._send_json(400, {"error": "thumbnail_quality must be an integer."})
                            return True
                        if not 30 <= tq <= 100:
                            self._send_json(400, {"error": "thumbnail_quality must be between 30 and 100."})
                            return True
                        set_setting(conn, "thumbnail_quality", str(tq))
                    elif key == "thumbnail_sampling_mode":
                        mode_val = str(value).strip().lower()
                        if mode_val not in {"auto", "interval_sec", "fixed_count"}:
                            self._send_json(400, {"error": "thumbnail_sampling_mode must be 'auto', 'interval_sec', or 'fixed_count'."})
                            return True
                        set_setting(conn, "thumbnail_sampling_mode", mode_val)
                    elif key == "thumbnail_interval_sec":
                        try:
                            iv = int(value)
                        except (TypeError, ValueError):
                            self._send_json(400, {"error": "thumbnail_interval_sec must be an integer."})
                            return True
                        if not 1 <= iv <= 3600:
                            self._send_json(400, {"error": "thumbnail_interval_sec must be between 1 and 3600 seconds."})
                            return True
                        set_setting(conn, "thumbnail_interval_sec", str(iv))
                    elif key == "thumbnail_fixed_count":
                        try:
                            fc = int(value)
                        except (TypeError, ValueError):
                            self._send_json(400, {"error": "thumbnail_fixed_count must be an integer."})
                            return True
                        if not 1 <= fc <= 60:
                            self._send_json(400, {"error": "thumbnail_fixed_count must be between 1 and 60 thumbnails."})
                            return True
                        set_setting(conn, "thumbnail_fixed_count", str(fc))
                    elif key == "thumbnail_scrub_interval_ms":
                        try:
                            sms = int(value)
                        except (TypeError, ValueError):
                            self._send_json(400, {"error": "thumbnail_scrub_interval_ms must be an integer."})
                            return True
                        if not 300 <= sms <= 5000:
                            self._send_json(400, {"error": "thumbnail_scrub_interval_ms must be between 300 and 5000 ms."})
                            return True
                        set_setting(conn, "thumbnail_scrub_interval_ms", str(sms))
                    elif key == "dup_video_min_similarity":
                        try:
                            msim = int(value)
                        except (TypeError, ValueError):
                            self._send_json(400, {"error": "dup_video_min_similarity must be an integer."})
                            return True
                        if not 70 <= msim <= 99:
                            self._send_json(400, {"error": "dup_video_min_similarity must be between 70 and 99."})
                            return True
                        set_setting(conn, "dup_video_min_similarity", str(msim))
                    elif key == "dup_video_sample_count":
                        try:
                            scnt = int(value)
                        except (TypeError, ValueError):
                            self._send_json(400, {"error": "dup_video_sample_count must be an integer."})
                            return True
                        if not 4 <= scnt <= 24:
                            self._send_json(400, {"error": "dup_video_sample_count must be between 4 and 24 keyframes."})
                            return True
                        set_setting(conn, "dup_video_sample_count", str(scnt))
                    elif key == "dup_mode":
                        dmode = str(value).strip().lower()
                        if dmode not in {"exact", "perceptual_video", "original_filename"}:
                            self._send_json(400, {"error": "dup_mode must be 'exact', 'perceptual_video', or 'original_filename'."})
                            return True
                        set_setting(conn, "dup_mode", dmode)
                    elif key == "dup_video_keeper_pref":
                        kpref = str(value).strip().lower()
                        if kpref not in {"quality_first", "metadata_first"}:
                            self._send_json(400, {"error": "dup_video_keeper_pref must be 'quality_first' or 'metadata_first'."})
                            return True
                        set_setting(conn, "dup_video_keeper_pref", kpref)
                    elif key in {"face_match_min_similarity", "face_cluster_min_similarity"}:
                        try:
                            fsim = float(value)
                        except (TypeError, ValueError):
                            self._send_json(400, {"error": f"{key} must be numeric."})
                            return True
                        if not 45.0 <= fsim <= 98.0:
                            self._send_json(400, {"error": f"{key} must be between 45 and 98."})
                            return True
                        set_setting(conn, key, str(int(round(fsim))))
                    elif key == "face_video_sample_mode":
                        fvmode = str(value).strip().lower()
                        if fvmode not in {"storyboards_first", "interior_dense"}:
                            self._send_json(400, {"error": "face_video_sample_mode must be 'storyboards_first' or 'interior_dense'."})
                            return True
                        set_setting(conn, "face_video_sample_mode", fvmode)
                    elif key == "nav_state":
                        if not isinstance(value, dict):
                            self._send_json(400, {"error": "nav_state must be a JSON object."})
                            return True
                        encoded_nav = json.dumps(value, separators=(",", ":"))
                        if len(encoded_nav) > 120_000:
                            self._send_json(400, {"error": "nav_state is too large."})
                            return True
                        set_setting(conn, "nav_state_json", encoded_nav)
                    elif key == "visual_theme":
                        vtheme = str(value or "").strip().lower()
                        if vtheme not in config.VALID_VISUAL_THEMES:
                            self._send_json(
                                400,
                                {"error": f"Invalid visual_theme '{value}'. Allowed: {sorted(config.VALID_VISUAL_THEMES)}."},
                            )
                            return True
                        set_setting(conn, "visual_theme", vtheme)
                    elif key == "metadata_write_mode":
                        if value not in config.VALID_METADATA_MODES:
                            self._send_json(400, {"error": "Invalid metadata_write_mode option."})
                            return True
                        set_setting(conn, "metadata_write_mode", str(value))
                    elif key == "rename_move_dir":
                        if not isinstance(value, str):
                            self._send_json(400, {"error": "rename_move_dir must be a folder path string."})
                            return True
                        cleaned_dir = value.strip()
                        if cleaned_dir:
                            resolved_dest = validate_local_move_destination(
                                cleaned_dir, create_if_missing=True
                            )
                            set_setting(conn, "rename_move_dir", str(resolved_dest))
                        else:
                            set_setting(conn, "rename_move_dir", "")
                changed_keys = [k for k in body.keys() if k in allowed and k != "nav_state"]
                if changed_keys:
                    record_user_event(
                        conn,
                        action_type="settings_updated",
                        category="system",
                        summary=f"Updated settings: {', '.join(changed_keys)}",
                        payload={"keys": changed_keys},
                    )
                saved_dest = get_setting(conn, "rename_move_dir", "")
                saved_move_on = get_setting(conn, "rename_move_enabled", "false") == "true"
            self._send_json(
                200,
                {
                    "ok": True,
                    "rename_move_enabled": saved_move_on,
                    "rename_move_dir": saved_dest,
                },
            )
            return True

        if path == "/api/history/undo" or path == "/api/history/redo":
            forward = path.endswith("redo")
            with db_session() as conn:
                if forward:
                    row = conn.execute(
                        "SELECT * FROM action_log WHERE undone = 1 ORDER BY id ASC LIMIT 1"
                    ).fetchone()
                else:
                    row = conn.execute(
                        "SELECT * FROM action_log WHERE undone = 0 ORDER BY id DESC LIMIT 1"
                    ).fetchone()
                if row:
                    apply_logged_action(conn, row, forward=forward)
                    conn.execute(
                        "UPDATE action_log SET undone = ? WHERE id = ?",
                        (0 if forward else 1, row["id"]),
                    )
                state = get_history_state(conn)
            self._send_json(200, {"changed": row is not None, **state})
            return True
        return False
