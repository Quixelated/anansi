"""Tag priorities, conflict advisor, arbitrary-depth hierarchies & bulk assignment."""

from __future__ import annotations

import re
import sqlite3
from typing import Any

from . import config
from .db import record_action, utc_now, utc_now_precise


def load_tag_map(conn: sqlite3.Connection) -> dict[int, dict[str, Any]]:
    """Load all tags keyed by ID with active (non-missing, non-recycled) usage counts."""
    rows = conn.execute(
        """SELECT t.id, t.name, t.abbreviation, t.priority, t.parent_id, t.is_collection,
                  COALESCE(t.is_system, 0) AS is_system,
                  COALESCE(t.is_relationship, 0) AS is_relationship,
                  t.created_at,
                  NULLIF(
                    MAX(
                      COALESCE(t.last_used_at, ''),
                      COALESCE((SELECT MAX(mt_lu.assigned_at) FROM media_tags mt_lu WHERE mt_lu.tag_id = t.id), '')
                    ),
                    ''
                  ) AS last_used_at,
                  CASE
                    WHEN COALESCE(t.is_system, 0) = 1 THEN (
                      SELECT COUNT(DISTINCT mt2.media_id)
                      FROM media_tags mt2
                      JOIN tags ct ON ct.id = mt2.tag_id
                      JOIN media m2 ON m2.id = mt2.media_id
                      WHERE (mt2.tag_id = t.id OR ct.parent_id = t.id)
                        AND m2.missing = 0 AND m2.recycled = 0
                    )
                    ELSE (
                      SELECT COUNT(*)
                      FROM media_tags mt
                      JOIN media m ON m.id = mt.media_id
                      WHERE mt.tag_id = t.id AND m.missing = 0 AND m.recycled = 0
                    )
                  END AS usage_count
           FROM tags t"""
    ).fetchall()
    out_map: dict[int, dict[str, Any]] = {int(row["id"]): {**dict(row), "_related_ids": []} for row in rows}
    if out_map:
        rel_rows = conn.execute("SELECT tag_id_a, tag_id_b FROM tag_relations").fetchall()
        rel_by_id: dict[int, list[int]] = {}
        for rr in rel_rows:
            ta = int(rr["tag_id_a"])
            tb = int(rr["tag_id_b"])
            if ta in out_map and tb in out_map:
                rel_by_id.setdefault(ta, []).append(tb)
                rel_by_id.setdefault(tb, []).append(ta)
        for tid_k, rlist in rel_by_id.items():
            out_map[tid_k]["_related_ids"] = sorted(set(rlist))
    return out_map


def get_ancestor_chain(tag_id: int, tag_map: dict[int, dict[str, Any]]) -> list[int]:
    """Return ancestor tag IDs ordered from top-level root down to immediate parent."""
    chain_bottom_up: list[int] = []
    visited: set[int] = {tag_id}
    current = tag_map.get(tag_id)
    while current and current.get("parent_id") is not None:
        pid = int(current["parent_id"])
        if pid in visited or pid not in tag_map:
            break
        visited.add(pid)
        chain_bottom_up.append(pid)
        current = tag_map.get(pid)
    chain_bottom_up.reverse()
    return chain_bottom_up


def get_assignable_ancestor_chain(tag_id: int, tag_map: dict[int, dict[str, Any]]) -> list[int]:
    """Return non-system ancestor tag IDs (skips `is_system=1` container roots like 'Relationships')."""
    return [
        aid
        for aid in get_ancestor_chain(tag_id, tag_map)
        if not bool(tag_map.get(aid, {}).get("is_system"))
    ]


def get_descendant_ids(tag_id: int, tag_map: dict[int, dict[str, Any]]) -> set[int]:
    """Return all descendant tag IDs under tag_id at arbitrary depth."""
    children_by_parent: dict[int, list[int]] = {}
    for tid, info in tag_map.items():
        pid = info.get("parent_id")
        if pid is not None:
            children_by_parent.setdefault(int(pid), []).append(tid)

    descendants: set[int] = set()
    stack = list(children_by_parent.get(tag_id, []))
    while stack:
        cid = stack.pop()
        if cid in descendants or cid == tag_id:
            continue
        descendants.add(cid)
        stack.extend(children_by_parent.get(cid, []))
    return descendants


def enrich_tags_for_api(tag_map: dict[int, dict[str, Any]]) -> list[dict[str, Any]]:
    """Attach hierarchy breadcrumbs, descendant sets, and delimiter hints to tags."""
    child_counts: dict[int, int] = {}
    for info in tag_map.values():
        pid = info.get("parent_id")
        if pid is not None and int(pid) in tag_map:
            child_counts[int(pid)] = child_counts.get(int(pid), 0) + 1

    enriched: list[dict[str, Any]] = []
    for tid, raw in tag_map.items():
        ancestor_ids = get_ancestor_chain(tid, tag_map)
        ancestor_names = [tag_map[aid]["name"] for aid in ancestor_ids]
        parent_id = (
            int(raw["parent_id"])
            if raw["parent_id"] is not None and int(raw["parent_id"]) in tag_map
            else None
        )
        descendant_ids = sorted(get_descendant_ids(tid, tag_map))
        related_ids = sorted(
            [
                int(rid)
                for rid in (raw.get("_related_ids") or [])
                if int(rid) in tag_map and int(rid) != tid and not bool(tag_map[int(rid)].get("is_system"))
            ],
            key=lambda rid: str(tag_map[rid]["name"]).lower(),
        )
        related_tags_objs = [
            {
                "id": rid,
                "name": tag_map[rid]["name"],
                "is_collection": bool(tag_map[rid].get("is_collection")),
                "is_relationship": bool(tag_map[rid].get("is_relationship")),
            }
            for rid in related_ids
        ]
        enriched.append(
            {
                "id": tid,
                "name": raw["name"],
                "abbreviation": (str(raw["abbreviation"]).strip() or None) if raw.get("abbreviation") else None,
                "priority": int(raw["priority"]) if raw["priority"] is not None else None,
                "parent_id": parent_id,
                "parent_name": tag_map[parent_id]["name"] if parent_id is not None else None,
                "is_collection": bool(raw["is_collection"]),
                "is_system": bool(raw.get("is_system")),
                "is_relationship": bool(raw.get("is_relationship")),
                "created_at": raw["created_at"],
                "last_used_at": raw.get("last_used_at") or None,
                "usage_count": int(raw["usage_count"] or 0),
                "ancestor_ids": ancestor_ids,
                "ancestor_names": ancestor_names,
                "full_path": " › ".join([*ancestor_names, raw["name"]]),
                "depth": len(ancestor_ids),
                "child_count": child_counts.get(tid, 0),
                "descendant_ids": descendant_ids,
                "related_tag_ids": related_ids,
                "related_tags": related_tags_objs,
                "related_count": len(related_ids),
                "has_delimiter_chars": (not bool(raw.get("is_relationship"))) and ("-" in raw["name"] or "_" in raw["name"]),
            }
        )
    enriched.sort(key=lambda item: item["name"].lower())
    return enriched


def parse_optional_abbreviation(raw_value: Any) -> str | None:
    """Validate an optional tag file-name abbreviation (`<= 255` chars, OS-filename-safe) or None (F-76)."""
    if raw_value is None:
        return None
    if isinstance(raw_value, bool):
        raise ValueError("Tag abbreviation must be a text string up to 255 characters, or empty.")
    cleaned = re.sub(r"\s+", " ", str(raw_value).strip())
    if cleaned == "":
        return None
    if len(cleaned) > config.TAG_ABBREVIATION_MAX_LEN:
        raise ValueError(
            f"Tag abbreviations must be {config.TAG_ABBREVIATION_MAX_LEN} characters or fewer."
        )
    if cleaned in {".", ".."} or cleaned.endswith("."):
        raise ValueError("Tag abbreviation cannot be '.' / '..' or end with a period.")
    bad_chars = sorted(set(config.FORBIDDEN_FILENAME_CHARS_RE.findall(cleaned)))
    if bad_chars:
        printable = ", ".join(repr(ch) for ch in bad_chars)
        raise ValueError(
            f"Tag abbreviation contains characters forbidden in file names: {printable}."
        )
    if cleaned.split(".")[0].strip().upper() in config.WINDOWS_RESERVED_STEMS:
        raise ValueError(f"“{cleaned}” is a reserved operating-system device name.")
    return cleaned


def find_abbreviation_conflict(
    conn: sqlite3.Connection,
    abbreviation: str | None,
    exclude_tag_id: int | None = None,
) -> dict[str, Any] | None:
    """Return conflicting tag info if `abbreviation` is already used by another tag (`COLLATE NOCASE`)."""
    if not abbreviation:
        return None
    if exclude_tag_id is not None:
        row = conn.execute(
            "SELECT id, name, abbreviation FROM tags "
            "WHERE abbreviation IS NOT NULL AND abbreviation = ? COLLATE NOCASE AND id != ?",
            (abbreviation, int(exclude_tag_id)),
        ).fetchone()
    else:
        row = conn.execute(
            "SELECT id, name, abbreviation FROM tags "
            "WHERE abbreviation IS NOT NULL AND abbreviation = ? COLLATE NOCASE",
            (abbreviation,),
        ).fetchone()
    if not row:
        return None
    return {
        "id": int(row["id"]),
        "name": row["name"],
        "abbreviation": row["abbreviation"],
    }


def parse_optional_priority(raw_value: Any) -> int | None:
    """Parse an optional tag priority in [0, 999999] or None when blank/null."""
    if raw_value is None or raw_value == "":
        return None
    if isinstance(raw_value, bool):
        raise ValueError("Tag priority must be a whole number from 0 to 999999, or empty.")
    text = str(raw_value).strip()
    if text == "":
        return None
    if not re.fullmatch(r"-?\d+", text):
        raise ValueError("Tag priority must be a whole number from 0 to 999999.")
    value = int(text)
    if not (config.PRIORITY_MIN <= value <= config.PRIORITY_MAX):
        raise ValueError(f"Tag priority must be between {config.PRIORITY_MIN} and {config.PRIORITY_MAX}.")
    return value


def analyze_priority_conflict(
    conn: sqlite3.Connection,
    requested_priority: int,
    exclude_tag_id: int | None = None,
) -> dict[str, Any] | None:
    """Detect duplicate tag priorities and compute nearest open slots + intervening tags."""
    rows = conn.execute("SELECT id, name, priority FROM tags WHERE priority IS NOT NULL").fetchall()
    occupied: dict[int, dict[str, Any]] = {}
    for row in rows:
        tid = int(row["id"])
        if exclude_tag_id is not None and tid == exclude_tag_id:
            continue
        occupied[int(row["priority"])] = {
            "id": tid,
            "name": row["name"],
            "priority": int(row["priority"]),
        }

    if requested_priority not in occupied:
        return None

    conflicting_tag = occupied[requested_priority]

    lower_span: list[dict[str, Any]] = []
    cand_low = requested_priority - 1
    while cand_low >= config.PRIORITY_MIN and cand_low in occupied:
        lower_span.append(occupied[cand_low])
        cand_low -= 1
    nearest_lower = cand_low if cand_low >= config.PRIORITY_MIN else None
    lower_span.reverse()

    higher_span: list[dict[str, Any]] = []
    cand_high = requested_priority + 1
    while cand_high <= config.PRIORITY_MAX and cand_high in occupied:
        higher_span.append(occupied[cand_high])
        cand_high += 1
    nearest_higher = cand_high if cand_high <= config.PRIORITY_MAX else None

    nearest_available = [n for n in (nearest_lower, nearest_higher) if n is not None]
    nearest_available.sort(key=lambda n: (abs(n - requested_priority), n))

    rec_labels: list[str] = []
    if nearest_lower is not None:
        rec_labels.append(f"#{nearest_lower}")
    if nearest_higher is not None:
        rec_labels.append(f"#{nearest_higher}")
    rec_text = " or ".join(rec_labels) if rec_labels else "none available"

    intervening = [*lower_span, *higher_span]
    if intervening:
        span_text = ", ".join(f"“{t['name']}” (#{t['priority']})" for t in intervening[:14])
        if len(intervening) > 14:
            span_text += f", and {len(intervening) - 14} more"
        between_sentence = f" Tags between #{requested_priority} and the nearest open numbers: {span_text}."
    else:
        between_sentence = " No other tags sit between the conflicting tag and the nearest open numbers."

    message = (
        f"Priority #{requested_priority} is already assigned to “{conflicting_tag['name']}”. "
        f"Recommended nearest available numbers: {rec_text}.{between_sentence}"
    )
    return {
        "code": "PRIORITY_CONFLICT",
        "error": message,
        "requested_priority": requested_priority,
        "conflicting_tag": conflicting_tag,
        "nearest_available": nearest_available,
        "nearest_lower": nearest_lower,
        "nearest_higher": nearest_higher,
        "lower_span_tags": lower_span,
        "higher_span_tags": higher_span,
        "intervening_tags": intervening,
    }


def backfill_ancestors_for_tag(conn: sqlite3.Connection, tag_id: int) -> int:
    """Ensure media items tagged with tag_id (or its descendants) also carry all ancestors."""
    tag_map = load_tag_map(conn)
    if tag_id not in tag_map:
        return 0
    subtree = {tag_id, *get_descendant_ids(tag_id, tag_map)}
    added = 0
    now = utc_now()
    for sub_tid in subtree:
        ancestors = get_assignable_ancestor_chain(sub_tid, tag_map)
        if not ancestors:
            continue
        media_rows = conn.execute("SELECT media_id FROM media_tags WHERE tag_id = ?", (sub_tid,)).fetchall()
        for mrow in media_rows:
            mid = int(mrow["media_id"])
            for aid in ancestors:
                cur = conn.execute(
                    "INSERT OR IGNORE INTO media_tags(media_id, tag_id, assigned_at) VALUES (?, ?, ?)",
                    (mid, aid, now),
                )
                added += cur.rowcount
    return added


def load_assigned_tag_ids_by_media(
    conn: sqlite3.Connection, media_ids: list[int]
) -> dict[int, set[int]]:
    """Batch-load assigned tag ID sets keyed by media_id."""
    if not media_ids:
        return {}
    placeholders = ",".join("?" for _ in media_ids)
    rows = conn.execute(
        f"SELECT media_id, tag_id FROM media_tags WHERE media_id IN ({placeholders})",
        media_ids,
    ).fetchall()
    grouped: dict[int, set[int]] = {}
    for row in rows:
        grouped.setdefault(int(row["media_id"]), set()).add(int(row["tag_id"]))
    return grouped


def load_tags_for_media_ids(
    conn: sqlite3.Connection, media_ids: list[int]
) -> dict[int, list[dict[str, Any]]]:
    """Batch-load enriched assigned tag objects ordered by priority then name."""
    if not media_ids:
        return {}
    placeholders = ",".join("?" for _ in media_ids)
    rows = conn.execute(
        f"""SELECT mt.media_id, t.id, t.name, t.abbreviation, t.priority, t.parent_id, t.is_collection,
                   COALESCE(t.is_system, 0) AS is_system,
                   COALESCE(t.is_relationship, 0) AS is_relationship,
                   t.created_at
            FROM media_tags mt
            JOIN tags t ON t.id = mt.tag_id
            WHERE mt.media_id IN ({placeholders}) AND COALESCE(t.is_system, 0) = 0
            ORDER BY CASE WHEN t.priority IS NULL THEN 1 ELSE 0 END,
                     t.priority ASC, t.name COLLATE NOCASE ASC""",
        media_ids,
    ).fetchall()
    grouped: dict[int, list[dict[str, Any]]] = {}
    for row in rows:
        grouped.setdefault(int(row["media_id"]), []).append(
            {
                "id": int(row["id"]),
                "name": row["name"],
                "abbreviation": (str(row["abbreviation"]).strip() or None) if row["abbreviation"] else None,
                "priority": row["priority"],
                "parent_id": row["parent_id"],
                "is_collection": bool(row["is_collection"]),
                "is_system": bool(row["is_system"]),
                "is_relationship": bool(row["is_relationship"]),
                "created_at": row["created_at"],
            }
        )
    return grouped


def bulk_update_media_tags(
    conn: sqlite3.Connection,
    media_ids: list[int],
    tag_id: int,
    assigned: bool,
) -> dict[str, Any]:
    """Assign or remove a tag across multiple media items atomically (Feature F-20).

    Applies full US-3.2.1 hierarchy cascade (auto-adding ancestors on assign,
    auto-removing applied descendants on unassign) and logs a single reversible
    `multi_media_tags` entry so `Ctrl+Z` undoes the entire bulk change at once.
    """
    tag_map = load_tag_map(conn)
    if tag_id not in tag_map:
        raise LookupError("Selected tag no longer exists.")

    clean_ids = sorted({int(x) for x in media_ids})
    if not clean_ids:
        raise ValueError("Select at least one media item first.")

    ph = ",".join("?" for _ in clean_ids)
    active_rows = conn.execute(
        f"SELECT id, media_type, thumbnail_file FROM media "
        f"WHERE id IN ({ph}) AND missing = 0 AND recycled = 0",
        clean_ids,
    ).fetchall()
    if not active_rows:
        raise LookupError("None of the selected media items are active in the library.")

    active_ids = [int(r["id"]) for r in active_rows]
    existing_by_mid = load_assigned_tag_ids_by_media(conn, active_ids)
    target_tids = (
        [*get_assignable_ancestor_chain(tag_id, tag_map), tag_id]
        if assigned
        else [tag_id, *sorted(get_descendant_ids(tag_id, tag_map))]
    )

    changes: list[dict[str, Any]] = []
    affected_media_ids: set[int] = set()
    videos_needing_thumbs: list[int] = []
    now = utc_now()

    for row in active_rows:
        mid = int(row["id"])
        cur_set = existing_by_mid.get(mid, set())
        if assigned:
            for tid in target_tids:
                if tid not in cur_set:
                    conn.execute(
                        "INSERT OR IGNORE INTO media_tags(media_id, tag_id, assigned_at) VALUES (?, ?, ?)",
                        (mid, tid, now),
                    )
                    changes.append({"media_id": mid, "tag_id": tid, "before": False, "after": True})
                    affected_media_ids.add(mid)
            if row["media_type"] == "video":
                tfile = str(row["thumbnail_file"] or "")
                if not tfile or not (config.THUMBNAILS_DIR / tfile).is_file():
                    videos_needing_thumbs.append(mid)
        else:
            for tid in target_tids:
                if tid in cur_set:
                    conn.execute(
                        "DELETE FROM media_tags WHERE media_id = ? AND tag_id = ?",
                        (mid, tid),
                    )
                    changes.append({"media_id": mid, "tag_id": tid, "before": True, "after": False})
                    affected_media_ids.add(mid)

    if assigned and active_ids and target_tids:
        ph_lu = ",".join("?" for _ in target_tids)
        conn.execute(
            f"UPDATE tags SET last_used_at = ? WHERE id IN ({ph_lu}) AND COALESCE(is_system, 0) = 0",
            [utc_now_precise(), *target_tids],
        )

    if changes:
        record_action(conn, "multi_media_tags", {"changes": changes})

    return {
        "ok": True,
        "tag_id": tag_id,
        "tag_name": tag_map[tag_id]["name"],
        "assigned": assigned,
        "selected_count": len(active_ids),
        "updated_files_count": len(affected_media_ids),
        "assignment_changes_count": len(changes),
        "videos_needing_thumbs": videos_needing_thumbs,
    }


def canonical_tag_relation_pair(tag_id_1: int, tag_id_2: int) -> tuple[int, int]:
    """Return `(min_id, max_id)` canonical undirected key for `tag_relations` (F-77)."""
    a = int(tag_id_1)
    b = int(tag_id_2)
    if a == b:
        raise ValueError("A tag cannot be marked as related to itself.")
    return (a, b) if a < b else (b, a)


def set_single_tag_relation(
    conn: sqlite3.Connection,
    tag_id: int,
    related_tag_id: int,
    linked: bool,
) -> dict[str, Any]:
    """Create or remove a symmetric peer relationship between `tag_id` and `related_tag_id` (F-77)."""
    t1 = int(tag_id)
    t2 = int(related_tag_id)
    if t1 == t2:
        raise ValueError("A tag cannot be marked as related to itself.")

    tag_map = load_tag_map(conn)
    if t1 not in tag_map or t2 not in tag_map:
        raise LookupError("One or both tags no longer exist.")
    if bool(tag_map[t1].get("is_system")) or bool(tag_map[t2].get("is_system")):
        raise ValueError("The system “Relationships” container tag cannot be linked as a peer related tag.")

    ta, tb = canonical_tag_relation_pair(t1, t2)
    ex = conn.execute(
        "SELECT 1 FROM tag_relations WHERE tag_id_a = ? AND tag_id_b = ?",
        (ta, tb),
    ).fetchone()
    was_linked = ex is not None
    desired = bool(linked)
    changed = was_linked != desired

    if changed:
        if desired:
            conn.execute(
                "INSERT OR IGNORE INTO tag_relations(tag_id_a, tag_id_b, created_at) VALUES (?, ?, ?)",
                (ta, tb, utc_now()),
            )
        else:
            conn.execute(
                "DELETE FROM tag_relations WHERE tag_id_a = ? AND tag_id_b = ?",
                (ta, tb),
            )
        record_action(
            conn,
            "tag_relation",
            {
                "tag_id_a": ta,
                "tag_id_b": tb,
                "before": was_linked,
                "after": desired,
            },
        )

    fresh_map = load_tag_map(conn)
    all_tags = enrich_tags_for_api(fresh_map)
    by_id = {int(t["id"]): t for t in all_tags}
    return {
        "ok": True,
        "changed": changed,
        "linked": desired,
        "tag": by_id.get(t1),
        "related_tag": by_id.get(t2),
        "tags": all_tags,
    }


def sync_tag_relations_list(
    conn: sqlite3.Connection,
    tag_id: int,
    desired_related_ids: list[int],
    *,
    record_history: bool = True,
) -> list[dict[str, Any]]:
    """Synchronize the full set of peer `related_tag_ids` for `tag_id` atomically (F-77)."""
    tid = int(tag_id)
    tag_map = load_tag_map(conn)
    if tid not in tag_map:
        raise LookupError("Tag was not found.")
    if bool(tag_map[tid].get("is_system")):
        raise ValueError("The system “Relationships” container tag cannot have peer related tags.")

    desired_set: set[int] = set()
    for raw_rid in desired_related_ids:
        rid = int(raw_rid)
        if rid == tid:
            raise ValueError("A tag cannot be marked as related to itself.")
        if rid not in tag_map:
            raise ValueError(f"Related tag #{rid} does not exist.")
        if bool(tag_map[rid].get("is_system")):
            raise ValueError("The system “Relationships” container tag cannot be linked as a peer related tag.")
        desired_set.add(rid)

    current_set = {
        int(rid)
        for rid in (tag_map[tid].get("_related_ids") or [])
        if int(rid) in tag_map and not bool(tag_map[int(rid)].get("is_system"))
    }

    to_add = sorted(desired_set - current_set)
    to_remove = sorted(current_set - desired_set)
    changes: list[dict[str, Any]] = []
    now = utc_now()

    for rid in to_add:
        ta, tb = canonical_tag_relation_pair(tid, rid)
        conn.execute(
            "INSERT OR IGNORE INTO tag_relations(tag_id_a, tag_id_b, created_at) VALUES (?, ?, ?)",
            (ta, tb, now),
        )
        changes.append({"tag_id_a": ta, "tag_id_b": tb, "before": False, "after": True})

    for rid in to_remove:
        ta, tb = canonical_tag_relation_pair(tid, rid)
        conn.execute(
            "DELETE FROM tag_relations WHERE tag_id_a = ? AND tag_id_b = ?",
            (ta, tb),
        )
        changes.append({"tag_id_a": ta, "tag_id_b": tb, "before": True, "after": False})

    if record_history and changes:
        record_action(conn, "tag_relations_batch", {"tag_id": tid, "changes": changes})
    return changes
