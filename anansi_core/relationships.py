"""Manual People-Groups & Canonical `Rel-<Group 1>/<Group 2>[/...]` Relationship Engine (Feature F-73).

Strictly 100% manual configuration — ZERO facial recognition or face-indexing imports!
Guarantees:
  - Groups of people are manually created, renamed, and deleted in `people_groups`.
  - Every Relationship combines 2 or more distinct groups, sorted alphabetically
    (case-insensitive) and joined by forward slashes under the `"Rel-"` prefix, e.g.:
        `["cheerleaders", "band"]` -> `"Rel-band/cheerleaders"`
        `["varsity", "cheerleaders", "band"]` -> `"Rel-band/cheerleaders/varsity"`
  - All `Rel-*` tags are automatically parented under the system-created `"Relationships"`
    tag (`is_system = 1`) so they nest cleanly beneath `"Relationships"` on `🏷 Tag` (`Act`).
  - Users cannot manually create, rename, or delete a tag named `"Relationships"`.
"""

from __future__ import annotations

import re
import sqlite3
from typing import Any

from . import config
from .db import record_action, utc_now, utc_now_precise
from .tags import analyze_priority_conflict, enrich_tags_for_api, load_tag_map, parse_optional_priority
from .users import record_user_event

GROUP_NAME_MAX_LEN = 48
_WHITESPACE_RE = re.compile(r"\s+")


def is_reserved_relationships_tag_name(raw_name: str) -> bool:
    """Return True if `raw_name` matches the reserved system `'Relationships'` tag name."""
    return str(raw_name or "").strip().lower() == config.SYSTEM_RELATIONSHIPS_TAG_NAME.lower()


def validate_group_name(raw_name: str) -> str:
    """Validate and normalize a manual people-group name (forbidding `/` and `\\`)."""
    cleaned = _WHITESPACE_RE.sub(" ", str(raw_name or "").strip())
    if not cleaned:
        raise ValueError("Group name cannot be empty.")
    if len(cleaned) > GROUP_NAME_MAX_LEN:
        raise ValueError(f"Group names must be {GROUP_NAME_MAX_LEN} characters or fewer.")
    if "/" in cleaned or "\\" in cleaned:
        raise ValueError("Group names cannot contain '/' or '\\' (forward slash separates groups in Rel- tags).")
    if any(ord(ch) < 32 for ch in cleaned):
        raise ValueError("Group name contains invalid control characters.")
    if is_reserved_relationships_tag_name(cleaned):
        raise ValueError("“Relationships” is reserved for the system parent tag.")
    return cleaned


def format_canonical_relationship_tag_name(group_names: list[str]) -> tuple[str, list[str]]:
    """Return `('Rel-<Group 1>/<Group 2>[/...]', sorted_group_names)` sorted alphabetically."""
    dedup_by_lower: dict[str, str] = {}
    for raw in group_names:
        g = validate_group_name(raw)
        key = g.lower()
        if key not in dedup_by_lower:
            dedup_by_lower[key] = g

    if len(dedup_by_lower) < 2:
        raise ValueError("Select at least 2 distinct groups to form a relationship.")

    sorted_names = sorted(dedup_by_lower.values(), key=lambda s: (s.lower(), s))
    canonical = "Rel-" + "/".join(sorted_names)
    if len(canonical) > config.TAG_NAME_MAX_LEN:
        raise ValueError(
            f"Relationship tag “{canonical[:48]}…” exceeds {config.TAG_NAME_MAX_LEN} characters."
        )
    return canonical, sorted_names


def ensure_system_relationships_tag(conn: sqlite3.Connection) -> dict[str, Any]:
    """Ensure the locked system-created `'Relationships'` root parent tag exists."""
    row = conn.execute(
        "SELECT * FROM tags WHERE name = ? COLLATE NOCASE",
        (config.SYSTEM_RELATIONSHIPS_TAG_NAME,),
    ).fetchone()
    now = utc_now()
    if row:
        sys_id = int(row["id"])
        if not int(row["is_system"] or 0) or row["parent_id"] is not None:
            conn.execute(
                "UPDATE tags SET name = ?, is_system = 1, parent_id = NULL WHERE id = ?",
                (config.SYSTEM_RELATIONSHIPS_TAG_NAME, sys_id),
            )
    else:
        cur = conn.execute(
            "INSERT INTO tags(name, priority, parent_id, is_collection, is_system, is_relationship, created_at) "
            "VALUES (?, NULL, NULL, 0, 1, 0, ?)",
            (config.SYSTEM_RELATIONSHIPS_TAG_NAME, now),
        )
        sys_id = int(cur.lastrowid)

    conn.execute(
        "UPDATE tags SET parent_id = ? WHERE COALESCE(is_relationship, 0) = 1 AND (parent_id IS NULL OR parent_id != ?)",
        (sys_id, sys_id),
    )
    out = conn.execute("SELECT * FROM tags WHERE id = ?", (sys_id,)).fetchone()
    return dict(out)


def cleanup_empty_system_relationships_tag(conn: sqlite3.Connection) -> bool:
    """Remove the system `'Relationships'` container row when 0 `Rel-*` child tags remain."""
    sys_row = conn.execute(
        "SELECT id FROM tags WHERE COALESCE(is_system, 0) = 1 AND name = ? COLLATE NOCASE",
        (config.SYSTEM_RELATIONSHIPS_TAG_NAME,),
    ).fetchone()
    if not sys_row:
        return False
    sys_id = int(sys_row["id"])
    child_cnt = int(
        conn.execute(
            "SELECT COUNT(*) AS cnt FROM tags WHERE parent_id = ? OR COALESCE(is_relationship, 0) = 1",
            (sys_id,),
        ).fetchone()["cnt"]
    )
    rel_def_cnt = int(
        conn.execute("SELECT COUNT(*) AS cnt FROM relationship_definitions").fetchone()["cnt"]
    )
    if child_cnt == 0 and rel_def_cnt == 0:
        conn.execute("DELETE FROM tags WHERE id = ?", (sys_id,))
        return True
    return False


def list_relationships_data(conn: sqlite3.Connection) -> dict[str, Any]:
    """Return all manual groups, configured `Rel-*` relationships, and system parent status."""
    sys_row = conn.execute(
        "SELECT id, name, is_system FROM tags WHERE name = ? COLLATE NOCASE",
        (config.SYSTEM_RELATIONSHIPS_TAG_NAME,),
    ).fetchone()

    group_rows = conn.execute(
        """SELECT pg.id, pg.name, pg.notes, pg.created_at, pg.updated_at,
                  (SELECT COUNT(*) FROM relationship_members rm WHERE rm.group_id = pg.id) AS relationship_count,
                  (SELECT COUNT(DISTINCT mt.media_id)
                   FROM relationship_members rm
                   JOIN relationship_definitions rd ON rd.id = rm.relationship_id
                   JOIN media_tags mt ON mt.tag_id = rd.tag_id
                   JOIN media m ON m.id = mt.media_id
                   WHERE rm.group_id = pg.id AND m.missing = 0 AND m.recycled = 0) AS media_count
           FROM people_groups pg
           ORDER BY pg.name COLLATE NOCASE ASC"""
    ).fetchall()

    rel_rows = conn.execute(
        """SELECT rd.id, rd.tag_id, rd.canonical_name, rd.notes, rd.created_at, rd.updated_at,
                  t.priority, t.parent_id, t.is_collection,
                  (SELECT COUNT(*)
                   FROM media_tags mt
                   JOIN media m ON m.id = mt.media_id
                   WHERE mt.tag_id = rd.tag_id AND m.missing = 0 AND m.recycled = 0) AS usage_count
           FROM relationship_definitions rd
           JOIN tags t ON t.id = rd.tag_id
           ORDER BY rd.canonical_name COLLATE NOCASE ASC"""
    ).fetchall()

    mem_rows = conn.execute(
        """SELECT rm.relationship_id, pg.id AS group_id, pg.name AS group_name
           FROM relationship_members rm
           JOIN people_groups pg ON pg.id = rm.group_id
           ORDER BY pg.name COLLATE NOCASE ASC"""
    ).fetchall()
    members_by_rel: dict[int, list[dict[str, Any]]] = {}
    for mr in mem_rows:
        members_by_rel.setdefault(int(mr["relationship_id"]), []).append(
            {"id": int(mr["group_id"]), "name": mr["group_name"]}
        )

    relationships_out = [
        {
            "id": int(r["id"]),
            "tag_id": int(r["tag_id"]),
            "canonical_name": r["canonical_name"],
            "notes": r["notes"] or "",
            "priority": int(r["priority"]) if r["priority"] is not None else None,
            "parent_id": int(r["parent_id"]) if r["parent_id"] is not None else None,
            "is_collection": bool(r["is_collection"]),
            "usage_count": int(r["usage_count"] or 0),
            "groups": members_by_rel.get(int(r["id"]), []),
            "group_ids": [g["id"] for g in members_by_rel.get(int(r["id"]), [])],
            "group_names": [g["name"] for g in members_by_rel.get(int(r["id"]), [])],
            "created_at": r["created_at"],
            "updated_at": r["updated_at"],
        }
        for r in rel_rows
    ]

    return {
        "reserved_parent_name": config.SYSTEM_RELATIONSHIPS_TAG_NAME,
        "system_tag": (
            {"id": int(sys_row["id"]), "name": sys_row["name"], "is_system": True}
            if sys_row
            else None
        ),
        "groups": [
            {
                "id": int(g["id"]),
                "name": g["name"],
                "notes": g["notes"] or "",
                "relationship_count": int(g["relationship_count"] or 0),
                "media_count": int(g["media_count"] or 0),
                "created_at": g["created_at"],
                "updated_at": g["updated_at"],
            }
            for g in group_rows
        ],
        "relationships": relationships_out,
    }


def create_people_group(
    conn: sqlite3.Connection,
    *,
    name: str,
    notes: str = "",
) -> dict[str, Any]:
    """Create a manual people-group (zero facial recognition)."""
    clean_name = validate_group_name(name)
    clean_notes = str(notes or "").strip()[:240]

    dup = conn.execute(
        "SELECT id, name FROM people_groups WHERE name = ? COLLATE NOCASE",
        (clean_name,),
    ).fetchone()
    if dup:
        raise ValueError(f"A group named “{dup['name']}” already exists.")

    now = utc_now()
    cur = conn.execute(
        "INSERT INTO people_groups(name, notes, created_at, updated_at) VALUES (?, ?, ?, ?)",
        (clean_name, clean_notes, now, now),
    )
    gid = int(cur.lastrowid)
    record_user_event(
        conn,
        action_type="people_group_created",
        category="tags",
        summary=f"Created manual group “{clean_name}”",
        payload={"group_id": gid, "name": clean_name},
    )
    data = list_relationships_data(conn)
    created = next((g for g in data["groups"] if g["id"] == gid), {"id": gid, "name": clean_name})
    return {"ok": True, "group": created, **data}


def _recompute_relationships_for_group(conn: sqlite3.Connection, group_id: int) -> list[str]:
    """Re-sort & rename every `Rel-*` tag containing `group_id` so alphabetical order always holds."""
    affected_rows = conn.execute(
        """SELECT rd.id, rd.tag_id, rd.canonical_name
           FROM relationship_definitions rd
           JOIN relationship_members rm ON rm.relationship_id = rd.id
           WHERE rm.group_id = ?""",
        (group_id,),
    ).fetchall()
    if not affected_rows:
        return []

    now = utc_now()
    updated_names: list[str] = []
    planned: list[tuple[int, int, str]] = []
    for r in affected_rows:
        rid = int(r["id"])
        tid = int(r["tag_id"])
        g_rows = conn.execute(
            """SELECT pg.name
               FROM relationship_members rm
               JOIN people_groups pg ON pg.id = rm.group_id
               WHERE rm.relationship_id = ?""",
            (rid,),
        ).fetchall()
        new_canon, _ = format_canonical_relationship_tag_name([str(gr["name"]) for gr in g_rows])
        collision = conn.execute(
            "SELECT id, name FROM tags WHERE name = ? COLLATE NOCASE AND id != ?",
            (new_canon, tid),
        ).fetchone()
        if collision:
            raise ValueError(
                f"Renaming this group would collide with existing tag “{collision['name']}”."
            )
        planned.append((rid, tid, new_canon))

    for rid, tid, new_canon in planned:
        conn.execute(
            "UPDATE relationship_definitions SET canonical_name = ?, updated_at = ? WHERE id = ?",
            (new_canon, now, rid),
        )
        conn.execute(
            "UPDATE tags SET name = ? WHERE id = ?",
            (new_canon, tid),
        )
        updated_names.append(new_canon)
    return updated_names


def update_people_group(
    conn: sqlite3.Connection,
    group_id: int,
    *,
    name: str | None = None,
    notes: str | None = None,
) -> dict[str, Any]:
    """Rename or update notes on a manual group, re-sorting all linked `Rel-*` tags alphabetically."""
    row = conn.execute("SELECT * FROM people_groups WHERE id = ?", (int(group_id),)).fetchone()
    if not row:
        raise LookupError("Group was not found.")

    next_name = validate_group_name(name) if name is not None else str(row["name"])
    next_notes = str(notes).strip()[:240] if notes is not None else str(row["notes"] or "")

    dup = conn.execute(
        "SELECT id, name FROM people_groups WHERE name = ? COLLATE NOCASE AND id != ?",
        (next_name, int(group_id)),
    ).fetchone()
    if dup:
        raise ValueError(f"Another group named “{dup['name']}” already exists.")

    now = utc_now()
    conn.execute(
        "UPDATE people_groups SET name = ?, notes = ?, updated_at = ? WHERE id = ?",
        (next_name, next_notes, now, int(group_id)),
    )
    updated_rels = _recompute_relationships_for_group(conn, int(group_id))
    record_user_event(
        conn,
        action_type="people_group_updated",
        category="tags",
        summary=f"Updated manual group “{row['name']}” -> “{next_name}” ({len(updated_rels)} relationship tag(s) synced)",
        payload={"group_id": int(group_id), "before": row["name"], "after": next_name, "updated_relationships": updated_rels},
    )
    all_tags = enrich_tags_for_api(load_tag_map(conn))
    data = list_relationships_data(conn)
    grp = next((g for g in data["groups"] if g["id"] == int(group_id)), None)
    return {"ok": True, "group": grp, "updated_relationships": updated_rels, "tags": all_tags, **data}


def delete_people_group(conn: sqlite3.Connection, group_id: int) -> dict[str, Any]:
    """Delete a manual group and update or remove any `Rel-*` relationships that included it."""
    row = conn.execute("SELECT * FROM people_groups WHERE id = ?", (int(group_id),)).fetchone()
    if not row:
        raise LookupError("Group was not found.")

    affected = conn.execute(
        """SELECT rd.id, rd.tag_id, rd.canonical_name
           FROM relationship_definitions rd
           JOIN relationship_members rm ON rm.relationship_id = rd.id
           WHERE rm.group_id = ?""",
        (int(group_id),),
    ).fetchall()

    conn.execute("DELETE FROM people_groups WHERE id = ?", (int(group_id),))

    removed_rels = 0
    shrunk_rels = 0
    now = utc_now()
    for r in affected:
        rid = int(r["id"])
        tid = int(r["tag_id"])
        rem_groups = [
            str(gr["name"])
            for gr in conn.execute(
                """SELECT pg.name
                   FROM relationship_members rm
                   JOIN people_groups pg ON pg.id = rm.group_id
                   WHERE rm.relationship_id = ?""",
                (rid,),
            ).fetchall()
        ]
        if len(rem_groups) < 2:
            conn.execute("DELETE FROM relationship_definitions WHERE id = ?", (rid,))
            conn.execute("DELETE FROM tags WHERE id = ?", (tid,))
            removed_rels += 1
        else:
            new_canon, _ = format_canonical_relationship_tag_name(rem_groups)
            existing_same = conn.execute(
                "SELECT id, tag_id FROM relationship_definitions WHERE canonical_name = ? COLLATE NOCASE AND id != ?",
                (new_canon, rid),
            ).fetchone()
            if existing_same:
                keep_tid = int(existing_same["tag_id"])
                conn.execute(
                    "INSERT OR IGNORE INTO media_tags(media_id, tag_id, assigned_at) "
                    "SELECT media_id, ?, assigned_at FROM media_tags WHERE tag_id = ?",
                    (keep_tid, tid),
                )
                conn.execute("DELETE FROM relationship_definitions WHERE id = ?", (rid,))
                conn.execute("DELETE FROM tags WHERE id = ?", (tid,))
                removed_rels += 1
            else:
                conn.execute(
                    "UPDATE relationship_definitions SET canonical_name = ?, updated_at = ? WHERE id = ?",
                    (new_canon, now, rid),
                )
                conn.execute("UPDATE tags SET name = ? WHERE id = ?", (new_canon, tid))
                shrunk_rels += 1

    cleanup_empty_system_relationships_tag(conn)
    record_user_event(
        conn,
        action_type="people_group_deleted",
        category="tags",
        summary=f"Deleted manual group “{row['name']}” (removed {removed_rels} & updated {shrunk_rels} relationship(s))",
        payload={"group_id": int(group_id), "name": row["name"], "removed_relationships": removed_rels, "updated_relationships": shrunk_rels},
    )
    all_tags = enrich_tags_for_api(load_tag_map(conn))
    return {
        "ok": True,
        "deleted_group_id": int(group_id),
        "removed_relationships": removed_rels,
        "updated_relationships": shrunk_rels,
        "tags": all_tags,
        **list_relationships_data(conn),
    }


def _resolve_or_create_groups(
    conn: sqlite3.Connection,
    *,
    group_ids: list[int] | None = None,
    group_names: list[str] | None = None,
) -> list[dict[str, Any]]:
    resolved_by_id: dict[int, dict[str, Any]] = {}
    now = utc_now()

    for raw_gid in group_ids or []:
        gid = int(raw_gid)
        grow = conn.execute("SELECT id, name FROM people_groups WHERE id = ?", (gid,)).fetchone()
        if not grow:
            raise LookupError(f"People group #{gid} does not exist.")
        resolved_by_id[int(grow["id"])] = {"id": int(grow["id"]), "name": str(grow["name"])}

    for raw_gname in group_names or []:
        gname = validate_group_name(raw_gname)
        grow = conn.execute(
            "SELECT id, name FROM people_groups WHERE name = ? COLLATE NOCASE",
            (gname,),
        ).fetchone()
        if not grow:
            cur = conn.execute(
                "INSERT INTO people_groups(name, notes, created_at, updated_at) VALUES (?, '', ?, ?)",
                (gname, now, now),
            )
            new_gid = int(cur.lastrowid)
            resolved_by_id[new_gid] = {"id": new_gid, "name": gname}
        else:
            resolved_by_id[int(grow["id"])] = {"id": int(grow["id"]), "name": str(grow["name"])}

    if len(resolved_by_id) < 2:
        raise ValueError("Select at least 2 distinct groups to create a relationship.")

    ordered = sorted(resolved_by_id.values(), key=lambda g: (g["name"].lower(), g["name"]))
    return ordered


def create_or_get_relationship(
    conn: sqlite3.Connection,
    *,
    group_ids: list[int] | None = None,
    group_names: list[str] | None = None,
    notes: str = "",
    priority: Any = None,
) -> dict[str, Any]:
    """Create (or return existing) canonical `Rel-<Group 1>/<Group 2>[/...]` tag under `'Relationships'`."""
    ordered_groups = _resolve_or_create_groups(conn, group_ids=group_ids, group_names=group_names)
    canonical_name, _ = format_canonical_relationship_tag_name([g["name"] for g in ordered_groups])
    clean_notes = str(notes or "").strip()[:240]
    parsed_prio = parse_optional_priority(priority)

    sys_tag = ensure_system_relationships_tag(conn)
    sys_tid = int(sys_tag["id"])

    existing_def = conn.execute(
        "SELECT id, tag_id FROM relationship_definitions WHERE canonical_name = ? COLLATE NOCASE",
        (canonical_name,),
    ).fetchone()
    if existing_def:
        data = list_relationships_data(conn)
        rel_obj = next((r for r in data["relationships"] if r["id"] == int(existing_def["id"])), None)
        all_tags = enrich_tags_for_api(load_tag_map(conn))
        tag_obj = next((t for t in all_tags if t["id"] == int(existing_def["tag_id"])), None)
        return {"ok": True, "created": False, "relationship": rel_obj, "tag": tag_obj, "tags": all_tags, **data}

    existing_tag = conn.execute(
        "SELECT id, priority FROM tags WHERE name = ? COLLATE NOCASE",
        (canonical_name,),
    ).fetchone()
    now = utc_now()
    if existing_tag:
        tag_id = int(existing_tag["id"])
        conn.execute(
            "UPDATE tags SET name = ?, parent_id = ?, is_relationship = 1, is_system = 0 WHERE id = ?",
            (canonical_name, sys_tid, tag_id),
        )
    else:
        if parsed_prio is not None:
            conflict = analyze_priority_conflict(conn, parsed_prio)
            if conflict:
                raise ValueError(conflict["error"])
        cur_t = conn.execute(
            "INSERT INTO tags(name, priority, parent_id, is_collection, is_system, is_relationship, created_at) "
            "VALUES (?, ?, ?, 0, 0, 1, ?)",
            (canonical_name, parsed_prio, sys_tid, now),
        )
        tag_id = int(cur_t.lastrowid)

    cur_rd = conn.execute(
        "INSERT INTO relationship_definitions(tag_id, canonical_name, notes, created_at, updated_at) "
        "VALUES (?, ?, ?, ?, ?)",
        (tag_id, canonical_name, clean_notes, now, now),
    )
    rel_id = int(cur_rd.lastrowid)
    for grp in ordered_groups:
        conn.execute(
            "INSERT OR IGNORE INTO relationship_members(relationship_id, group_id) VALUES (?, ?)",
            (rel_id, int(grp["id"])),
        )

    record_action(
        conn,
        "relationship_create",
        {
            "relationship_id": rel_id,
            "tag_id": tag_id,
            "canonical_name": canonical_name,
            "group_ids": [int(g["id"]) for g in ordered_groups],
            "notes": clean_notes,
            "priority": parsed_prio,
            "created_at": now,
        },
    )
    record_user_event(
        conn,
        action_type="relationship_created",
        category="tags",
        tag_id=tag_id,
        summary=f"Created relationship tag “{canonical_name}”",
        payload={"relationship_id": rel_id, "tag_id": tag_id, "groups": [g["name"] for g in ordered_groups]},
    )

    data = list_relationships_data(conn)
    rel_obj = next((r for r in data["relationships"] if r["id"] == rel_id), None)
    all_tags = enrich_tags_for_api(load_tag_map(conn))
    tag_obj = next((t for t in all_tags if t["id"] == tag_id), None)
    return {"ok": True, "created": True, "relationship": rel_obj, "tag": tag_obj, "tags": all_tags, **data}


def delete_relationship(conn: sqlite3.Connection, relationship_id: int) -> dict[str, Any]:
    """Delete a pre-configured `Rel-*` relationship and its corresponding tag."""
    row = conn.execute(
        "SELECT id, tag_id, canonical_name FROM relationship_definitions WHERE id = ?",
        (int(relationship_id),),
    ).fetchone()
    if not row:
        raise LookupError("Relationship was not found.")

    tid = int(row["tag_id"])
    canon = str(row["canonical_name"])
    conn.execute("DELETE FROM relationship_definitions WHERE id = ?", (int(relationship_id),))
    conn.execute("DELETE FROM tags WHERE id = ?", (tid,))
    cleanup_empty_system_relationships_tag(conn)

    record_user_event(
        conn,
        action_type="relationship_deleted",
        category="tags",
        summary=f"Deleted relationship tag “{canon}”",
        payload={"relationship_id": int(relationship_id), "tag_id": tid, "canonical_name": canon},
    )
    all_tags = enrich_tags_for_api(load_tag_map(conn))
    return {
        "ok": True,
        "deleted_relationship_id": int(relationship_id),
        "deleted_tag_id": tid,
        "tags": all_tags,
        **list_relationships_data(conn),
    }


def assign_relationship_to_media(
    conn: sqlite3.Connection,
    media_id: int,
    *,
    group_ids: list[int] | None = None,
    group_names: list[str] | None = None,
    relationship_id: int | None = None,
    tag_id: int | None = None,
    assigned: bool = True,
) -> dict[str, Any]:
    """Compose (if `group_ids`/`group_names` given) and assign/remove a `Rel-*` grouping on `media_id` (US-74.1).

    Supports adding multiple distinct `Rel-<Group 1>/<Group 2>[/...]` groupings to the
    same video/photo, records a reversible `batch_assignment` action for `Ctrl+Z` / `Ctrl+Y`,
    and never attaches the `is_system` `'Relationships'` container tag directly to `media_tags`.
    """
    from .renamer import compute_media_rename_plan
    from .tags import get_assignable_ancestor_chain, get_descendant_ids, load_tags_for_media_ids

    mrow = conn.execute(
        "SELECT * FROM media WHERE id = ? AND missing = 0 AND recycled = 0",
        (int(media_id),),
    ).fetchone()
    if not mrow:
        raise LookupError("Active media file was not found.")

    created_rel = False
    rel_obj: dict[str, Any] | None = None

    if (group_ids and len(group_ids) > 0) or (group_names and len(group_names) > 0):
        ensured = create_or_get_relationship(
            conn,
            group_ids=group_ids,
            group_names=group_names,
        )
        created_rel = bool(ensured.get("created"))
        rel_obj = ensured.get("relationship")
        resolved_tid = int(ensured["tag"]["id"])
    elif relationship_id is not None:
        rdef = conn.execute(
            "SELECT id, tag_id FROM relationship_definitions WHERE id = ?",
            (int(relationship_id),),
        ).fetchone()
        if not rdef:
            raise LookupError("Relationship definition was not found.")
        resolved_tid = int(rdef["tag_id"])
    elif tag_id is not None:
        trow = conn.execute(
            "SELECT id, COALESCE(is_system, 0) AS is_system FROM tags WHERE id = ?",
            (int(tag_id),),
        ).fetchone()
        if not trow:
            raise LookupError("Relationship tag was not found.")
        if int(trow["is_system"]) == 1:
            raise ValueError("Cannot assign the system “Relationships” container tag directly.")
        resolved_tid = int(trow["id"])
    else:
        raise ValueError("Provide at least 2 groups (group_ids / group_names), relationship_id, or tag_id.")

    tag_map = load_tag_map(conn)
    if resolved_tid not in tag_map:
        raise LookupError("Resolved relationship tag no longer exists.")

    current_ids = {
        int(r["tag_id"])
        for r in conn.execute(
            "SELECT tag_id FROM media_tags WHERE media_id = ?",
            (int(media_id),),
        ).fetchall()
    }
    changes: list[dict[str, Any]] = []
    now = utc_now()

    if assigned:
        targets = [*get_assignable_ancestor_chain(resolved_tid, tag_map), resolved_tid]
        if targets:
            ph_lu = ",".join("?" for _ in targets)
            conn.execute(
                f"UPDATE tags SET last_used_at = ? WHERE id IN ({ph_lu}) AND COALESCE(is_system, 0) = 0",
                [utc_now_precise(), *targets],
            )
        for tid in targets:
            if tid not in current_ids:
                conn.execute(
                    "INSERT OR IGNORE INTO media_tags(media_id, tag_id, assigned_at) VALUES (?, ?, ?)",
                    (int(media_id), tid, now),
                )
                changes.append({"tag_id": tid, "before": False, "after": True})
    else:
        targets = [resolved_tid, *sorted(get_descendant_ids(resolved_tid, tag_map))]
        for tid in targets:
            if tid in current_ids:
                conn.execute(
                    "DELETE FROM media_tags WHERE media_id = ? AND tag_id = ?",
                    (int(media_id), tid),
                )
                changes.append({"tag_id": tid, "before": True, "after": False})

    tname = str(tag_map[resolved_tid]["name"])
    if changes:
        record_action(
            conn,
            "batch_assignment",
            {"media_id": int(media_id), "changes": changes},
        )
        record_user_event(
            conn,
            action_type="relationship_applied" if assigned else "relationship_removed",
            category="tags",
            media_id=int(media_id),
            tag_id=resolved_tid,
            summary=f"{'Applied' if assigned else 'Removed'} relationship “{tname}” on media #{int(media_id)}",
            payload={"tag_id": resolved_tid, "tag_name": tname, "assigned": assigned},
        )

    tag_map_after = load_tag_map(conn)
    media_tags_after = load_tags_for_media_ids(conn, [int(media_id)]).get(int(media_id), [])
    fresh_mrow = conn.execute("SELECT * FROM media WHERE id = ?", (int(media_id),)).fetchone()
    rename_plan = compute_media_rename_plan(
        conn,
        fresh_mrow,
        tag_map_after,
        {int(t["id"]) for t in media_tags_after},
    )

    rel_data = list_relationships_data(conn)
    if rel_obj is None:
        rel_obj = next((r for r in rel_data["relationships"] if int(r["tag_id"]) == resolved_tid), None)
    all_tags = enrich_tags_for_api(tag_map_after)
    tag_obj = next((t for t in all_tags if int(t["id"]) == resolved_tid), None)

    return {
        "ok": True,
        "media_id": int(media_id),
        "assigned": bool(assigned),
        "created_relationship": created_rel,
        "relationship": rel_obj,
        "tag": tag_obj,
        "tags": media_tags_after,
        "all_tags": all_tags,
        "changes": changes,
        "rename_plan": rename_plan,
        **rel_data,
    }
