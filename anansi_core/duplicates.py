"""Two-stage size + cached SHA-256 & original-filename duplicate detector (F-16)."""

from __future__ import annotations

import hashlib
import sqlite3
from pathlib import Path
from typing import Any

from .comments import load_comment_counts_for_media_ids
from .db import utc_now
from .face_matching import merge_duplicate_media_faces
from .media_details import format_media_details_fields, merge_duplicate_media_details
from .video_similarity import (
    apply_duplicate_pair_decision,
    find_perceptual_video_duplicate_groups,
    list_dismissed_duplicate_pairs,
    load_dismissed_pairs_set,
)
from .reactions import load_reactions_for_media_ids
from .recycle import send_media_to_recycle_bin
from .tags import get_ancestor_chain, load_tag_map, load_tags_for_media_ids
from .thumbnails import format_thumbnail_fields, load_storyboards_for_media_ids
import itertools
from .users import get_active_username, record_user_event
from .video_similarity import canonical_media_pair


def compute_or_get_cached_sha256(conn: sqlite3.Connection, row: sqlite3.Row) -> str | None:
    """Return a media file's SHA-256 hex digest, computing & caching in SQLite if needed."""
    media_id = int(row["id"])
    file_path = Path(str(row["path"]))
    if not file_path.is_file():
        return None
    try:
        stat = file_path.stat()
    except OSError:
        return None

    cached_hex = str(row["sha256_hex"] or "")
    cached_mtime = row["sha256_mtime_ns"]
    if len(cached_hex) == 64 and cached_mtime is not None and int(cached_mtime) == stat.st_mtime_ns:
        return cached_hex

    digest = hashlib.sha256()
    try:
        with file_path.open("rb") as fh:
            while True:
                chunk = fh.read(1024 * 1024)
                if not chunk:
                    break
                digest.update(chunk)
    except OSError:
        return None

    hex_val = digest.hexdigest()
    conn.execute(
        "UPDATE media SET sha256_hex = ?, sha256_mtime_ns = ? WHERE id = ?",
        (hex_val, stat.st_mtime_ns, media_id),
    )
    return hex_val


def find_duplicate_groups(
    conn: sqlite3.Connection,
    mode: str = "exact",
    media_type: str = "",
    search_q: str = "",
    catalog_id: int | None = None,
    *,
    min_similarity: float = 85.0,
    include_subclips: bool = True,
    keeper_pref: str = "quality_first",
) -> dict[str, Any]:
    """Identify duplicate media groups for manual deduplication (F-16 & F-55)."""
    mode_clean = str(mode or "exact").strip().lower()
    if mode_clean == "perceptual_video":
        return find_perceptual_video_duplicate_groups(
            conn,
            min_similarity=min_similarity,
            include_subclips=include_subclips,
            keeper_pref=keeper_pref,
            search_q=search_q,
            catalog_id=catalog_id,
        )
    mode_norm = "original_filename" if mode_clean == "original_filename" else "exact"
    type_clause = " AND m.media_type = ?" if media_type in {"video", "image"} else ""
    type_args: list[Any] = [media_type] if media_type in {"video", "image"} else []
    if catalog_id is not None:
        type_clause += " AND m.catalog_id = ?"
        type_args.append(int(catalog_id))

    raw_groups: list[tuple[str, str, list[sqlite3.Row]]] = []
    hashed_now = 0

    if mode_norm == "exact":
        cand_rows = conn.execute(
            f"""SELECT m.*
                FROM media m
                WHERE m.missing = 0 AND m.recycled = 0 AND m.size_bytes > 0{type_clause}
                  AND m.size_bytes IN (
                      SELECT size_bytes FROM media
                      WHERE missing = 0 AND recycled = 0 AND size_bytes > 0{type_clause.replace('m.', '')}
                      GROUP BY size_bytes HAVING COUNT(*) > 1
                  )
                ORDER BY m.size_bytes DESC, m.first_seen_at ASC, m.id ASC""",
            [*type_args, *type_args],
        ).fetchall()

        buckets: dict[tuple[int, str], list[sqlite3.Row]] = {}
        for row in cand_rows:
            was_cached = (
                len(str(row["sha256_hex"] or "")) == 64
                and row["sha256_mtime_ns"] == row["mtime_ns"]
            )
            sha = compute_or_get_cached_sha256(conn, row)
            if not sha:
                continue
            if not was_cached:
                hashed_now += 1
            buckets.setdefault((int(row["size_bytes"]), sha), []).append(row)

        for (sz, sha), rows in buckets.items():
            if len(rows) > 1:
                raw_groups.append((sha, f"SHA-256 {sha[:12]}… · {sz:,} bytes", rows))
    else:
        cand_rows = conn.execute(
            f"""SELECT m.*
                FROM media m
                WHERE m.missing = 0 AND m.recycled = 0 AND m.original_filename != ''{type_clause}
                  AND LOWER(m.original_filename) IN (
                      SELECT LOWER(original_filename) FROM media
                      WHERE missing = 0 AND recycled = 0 AND original_filename != ''{type_clause.replace('m.', '')}
                      GROUP BY LOWER(original_filename) HAVING COUNT(*) > 1
                  )
                ORDER BY m.original_filename COLLATE NOCASE ASC, m.size_bytes DESC, m.id ASC""",
            [*type_args, *type_args],
        ).fetchall()
        name_buckets: dict[str, list[sqlite3.Row]] = {}
        for row in cand_rows:
            key = str(row["original_filename"] or row["filename"]).lower()
            name_buckets.setdefault(key, []).append(row)
        for key, rows in name_buckets.items():
            if len(rows) > 1:
                orig_disp = rows[0]["original_filename"] or rows[0]["filename"]
                raw_groups.append((key, f"Original filename: {orig_disp}", rows))

    q_lower = search_q.strip().lower()
    all_candidate_ids = [int(r["id"]) for _, _, grp in raw_groups for r in grp]
    tags_by_mid = load_tags_for_media_ids(conn, all_candidate_ids)
    reactions_by_mid = load_reactions_for_media_ids(conn, all_candidate_ids)
    storyboards_by_mid = load_storyboards_for_media_ids(conn, all_candidate_ids)
    comments_by_mid = load_comment_counts_for_media_ids(conn, all_candidate_ids)
    dismissed_pairs = load_dismissed_pairs_set(conn)

    groups_out: list[dict[str, Any]] = []
    total_redundant_files = 0
    total_reclaimable_bytes = 0

    for group_key, group_label, rows in raw_groups:
        if len(rows) == 2:
            a_id, b_id = int(rows[0]["id"]), int(rows[1]["id"])
            pair_ab = (a_id, b_id) if a_id < b_id else (b_id, a_id)
            if pair_ab in dismissed_pairs:
                continue
        if q_lower:
            if not any(
                q_lower in str(r["filename"]).lower()
                or q_lower in str(r["original_filename"] or "").lower()
                or q_lower in str(r["path"]).lower()
                for r in rows
            ):
                continue

        serialized_items: list[dict[str, Any]] = []
        for r in rows:
            mid = int(r["id"])
            t_list = tags_by_mid.get(mid, [])
            r_list = reactions_by_mid.get(mid, [])
            fav = bool(r["is_favorite"])
            hearts = int(r["heart_count"] or 0)
            meta_score = (
                len(t_list) * 10
                + (6 if fav else 0)
                + min(hearts, 6)
                + len(r_list) * 3
            )
            orig_fn = r["original_filename"] or r["filename"]
            serialized_items.append(
                {
                    "id": mid,
                    "filename": r["filename"],
                    "original_filename": orig_fn,
                    "original_path": r["original_path"] or r["path"],
                    "display_name": r["display_name"] or r["filename"],
                    "is_renamed": orig_fn != r["filename"],
                    "is_favorite": fav,
                    "heart_count": hearts,
                    "reactions": r_list,
                    "tags": t_list,
                    "media_type": r["media_type"],
                    "extension": r["extension"],
                    "size_bytes": int(r["size_bytes"]),
                    "mtime_ns": int(r["mtime_ns"]),
                    "first_seen_at": r["first_seen_at"],
                    "path": r["path"],
                    "sha256_hex": str(r["sha256_hex"] or ""),
                    "comment_count": comments_by_mid.get(mid, 0),
                    "duration_sec": r["duration_sec"],
                    "video_width": r["video_width"],
                    "video_height": r["video_height"],
                    "video_fps": r["video_fps"],
                    "video_bitrate_kbps": r["video_bitrate_kbps"],
                    "video_codec": r["video_codec"] or "",
                    "audio_codec": r["audio_codec"] or "",
                    "metadata_score": meta_score,
                    **format_media_details_fields(r),
                    "storyboard_frames": storyboards_by_mid.get(mid, []),
                    **format_thumbnail_fields(r),
                }
            )

        serialized_items.sort(
            key=lambda it: (-it["metadata_score"], str(it["first_seen_at"] or ""), it["id"])
        )
        recommended_id = serialized_items[0]["id"]
        reclaimable = sum(it["size_bytes"] for it in serialized_items[1:])
        total_redundant_files += len(serialized_items) - 1
        total_reclaimable_bytes += reclaimable

        groups_out.append(
            {
                "group_key": group_key,
                "label": group_label,
                "mode": mode_norm,
                "copy_count": len(serialized_items),
                "recommended_keep_id": recommended_id,
                "reclaimable_bytes": reclaimable,
                "items": serialized_items,
            }
        )

    groups_out.sort(key=lambda g: (-g["reclaimable_bytes"], g["group_key"]))
    return {
        "mode": mode_norm,
        "group_count": len(groups_out),
        "redundant_files": total_redundant_files,
        "reclaimable_bytes": total_reclaimable_bytes,
        "hashed_this_scan": hashed_now,
        "groups": groups_out,
    }


def resolve_duplicate_group(
    conn: sqlite3.Connection,
    keep_media_id: int | None = None,
    recycle_media_ids: list[int] | None = None,
    merge_metadata: bool = True,
    *,
    keep_media_ids: list[int] | None = None,
    recycle_all: bool = False,
    time_offsets: dict[int, float] | None = None,
    resolution_mode: str = "manual",
    log_event: bool = True,
) -> dict[str, Any]:
    """Resolve a duplicate cluster safely via the local Recycle Bin (US-16.3 & US-56.3).

    Supports:
      - Single keeper (`keep_media_id` or 1-item `keep_media_ids`) + recycling redundant copies.
      - Multi-keeper N-way clusters (`keep_media_ids=[id1, id2]`) + recycling unselected copies.
      - Confirmed `recycle_all=True` (`keep_media_ids=[]`) moving all copies to `.anansi_recycle`.
      - Optional metadata consolidation (`merge_metadata=True`) onto the primary keeper:
        tags (with full ancestor chains), Favorite flag, hearts, custom emoji reactions,
        and distinct `media_comments` (`F-32`, with optional sub-clip `time_offsets` alignment).
      - Mandatory `CS-08` username-attributed `user_history` logging.
    """
    keepers_list: list[int] = []
    if keep_media_ids is not None:
        for x in keep_media_ids:
            xi = int(x)
            if xi > 0 and xi not in keepers_list:
                keepers_list.append(xi)
    elif keep_media_id is not None and int(keep_media_id) > 0:
        keepers_list.append(int(keep_media_id))

    if not recycle_all and not keepers_list:
        raise ValueError("Select at least one copy to keep, or confirm Recycle All.")

    keeper_set = set(keepers_list)
    clean_recycle_ids = sorted(
        {int(x) for x in (recycle_media_ids or []) if int(x) > 0 and int(x) not in keeper_set}
    )
    if not clean_recycle_ids:
        raise ValueError("Choose at least one duplicate copy to send to the Recycle Bin.")

    keeper_rows: list[sqlite3.Row] = []
    for kid in keepers_list:
        krow = conn.execute(
            "SELECT * FROM media WHERE id = ? AND missing = 0 AND recycled = 0",
            (kid,),
        ).fetchone()
        if not krow:
            raise LookupError(f"Selected keeper file #{kid} is no longer active in the library.")
        keeper_rows.append(krow)

    primary_keep_id = keepers_list[0] if keepers_list else None
    primary_keeper = keeper_rows[0] if keeper_rows else None

    tag_map = load_tag_map(conn)
    merged_tags_added = 0
    merged_comments_added = 0
    now = utc_now()
    offsets_map = {int(k): float(v) for k, v in (time_offsets or {}).items()}

    if merge_metadata and primary_keep_id is not None and primary_keeper is not None:
        ph = ",".join("?" for _ in clean_recycle_ids)
        dup_rows = conn.execute(
            f"SELECT id, is_favorite, heart_count FROM media "
            f"WHERE id IN ({ph}) AND missing = 0 AND recycled = 0",
            clean_recycle_ids,
        ).fetchall()
        if dup_rows:
            new_fav = 1 if (
                bool(primary_keeper["is_favorite"])
                or any(bool(r["is_favorite"]) for r in dup_rows)
            ) else 0
            max_hearts = max(
                [int(primary_keeper["heart_count"] or 0), *(int(r["heart_count"] or 0) for r in dup_rows)]
            )
            conn.execute(
                "UPDATE media SET is_favorite = ?, heart_count = ? WHERE id = ?",
                (new_fav, max_hearts, primary_keep_id),
            )

            # 1. Merge tags + full ancestor chains onto primary keeper
            dup_tag_rows = conn.execute(
                f"SELECT DISTINCT tag_id FROM media_tags WHERE media_id IN ({ph})",
                clean_recycle_ids,
            ).fetchall()
            tags_to_apply: set[int] = set()
            for tr in dup_tag_rows:
                tid = int(tr["tag_id"])
                if tid in tag_map:
                    tags_to_apply.add(tid)
                    tags_to_apply.update(get_ancestor_chain(tid, tag_map))
            for tid in sorted(tags_to_apply):
                cur = conn.execute(
                    "INSERT OR IGNORE INTO media_tags(media_id, tag_id, assigned_at) VALUES (?, ?, ?)",
                    (primary_keep_id, tid, now),
                )
                merged_tags_added += cur.rowcount

            # 2. Merge custom emoji reactions (preserving highest count per emoji)
            dup_react_rows = conn.execute(
                f"SELECT emoji, MAX(count) AS max_c FROM media_reactions "
                f"WHERE media_id IN ({ph}) AND count > 0 GROUP BY emoji",
                clean_recycle_ids,
            ).fetchall()
            for rr in dup_react_rows:
                conn.execute(
                    """INSERT INTO media_reactions(media_id, emoji, count, updated_at)
                       VALUES (?, ?, ?, ?)
                       ON CONFLICT(media_id, emoji) DO UPDATE SET
                           count = MAX(media_reactions.count, excluded.count),
                           updated_at = excluded.updated_at""",
                    (primary_keep_id, rr["emoji"], int(rr["max_c"]), now),
                )

            # 3. Merge distinct username-attributed media_comments (F-32 & T-56.3.2)
            existing_cmts = {
                (str(r["username"]).strip().lower(), str(r["comment_text"]).strip())
                for r in conn.execute(
                    "SELECT username, comment_text FROM media_comments WHERE media_id = ?",
                    (primary_keep_id,),
                ).fetchall()
            }
            dup_cmt_rows = conn.execute(
                f"""SELECT media_id, username, comment_text, video_time_sec, created_at, updated_at
                    FROM media_comments
                    WHERE media_id IN ({ph})
                    ORDER BY created_at ASC, id ASC""",
                clean_recycle_ids,
            ).fetchall()

            keeper_offset = offsets_map.get(primary_keep_id, 0.0)
            keeper_dur = float(primary_keeper["duration_sec"]) if primary_keeper["duration_sec"] else None

            for cr in dup_cmt_rows:
                c_user = str(cr["username"]).strip()
                c_text = str(cr["comment_text"]).strip()
                if not c_text:
                    continue
                sig_key = (c_user.lower(), c_text)
                if sig_key in existing_cmts:
                    continue
                existing_cmts.add(sig_key)

                adj_sec: float | None = None
                if cr["video_time_sec"] is not None and primary_keeper["media_type"] == "video":
                    src_mid = int(cr["media_id"])
                    # Shift sub-clip timestamp into primary keeper's timeline when offset is positive
                    rel_shift = offsets_map.get(src_mid, 0.0) - keeper_offset
                    cand_sec = max(0.0, round(float(cr["video_time_sec"]) + rel_shift, 2))
                    if keeper_dur and keeper_dur > 0:
                        cand_sec = min(cand_sec, keeper_dur)
                    adj_sec = cand_sec

                conn.execute(
                    """INSERT INTO media_comments(
                           media_id, username, comment_text, video_time_sec, created_at, updated_at
                       ) VALUES (?, ?, ?, ?, ?, ?)""",
                    (
                        primary_keep_id,
                        c_user or "Quix",
                        c_text,
                        adj_sec,
                        str(cr["created_at"] or now),
                        str(cr["updated_at"] or now),
                    ),
                )
                merged_comments_added += 1

    merged_faces_added = 0
    if merge_metadata and primary_keep_id is not None:
        merge_duplicate_media_details(conn, primary_keep_id, clean_recycle_ids)
        merged_faces_added = merge_duplicate_media_faces(conn, primary_keep_id, clean_recycle_ids)

    recycled_results: list[dict[str, Any]] = []
    freed_active_bytes = 0
    for rid in clean_recycle_ids:
        row_sz = conn.execute("SELECT size_bytes FROM media WHERE id = ?", (rid,)).fetchone()
        rec_info = send_media_to_recycle_bin(conn, rid)
        recycled_results.append(rec_info)
        if row_sz:
            freed_active_bytes += int(row_sz["size_bytes"] or 0)

    if keepers_list:
        keep_summary = (
            f"Kept #{primary_keep_id}"
            if len(keepers_list) == 1
            else f"Kept {len(keepers_list)} files ({', '.join('#' + str(k) for k in keepers_list)})"
        )
    else:
        keep_summary = "Recycled all copies in group"

    merge_notes: list[str] = []
    if merged_tags_added > 0:
        merge_notes.append(f"+{merged_tags_added} tag(s)")
    if merged_comments_added > 0:
        merge_notes.append(f"+{merged_comments_added} comment(s)")
    merge_suffix = f" [merged {', '.join(merge_notes)}]" if merge_notes else ""

    if log_event:
        record_user_event(
            conn,
            action_type="duplicate_group_resolved",
            category="duplicates",
            media_id=primary_keep_id or clean_recycle_ids[0],
            quantity=len(recycled_results),
            summary=(
                f"{keep_summary} & moved {len(recycled_results)} duplicate copy/copies "
                f"to Recycle Bin{merge_suffix}"
            ),
            payload={
                "mode": resolution_mode,
                "kept_media_ids": keepers_list,
                "recycled_media_ids": clean_recycle_ids,
                "merged_tags_added": merged_tags_added,
                "merged_comments_added": merged_comments_added,
                "merged_faces_added": merged_faces_added,
                "freed_active_bytes": freed_active_bytes,
            },
        )

    return {
        "ok": True,
        "kept_media_id": primary_keep_id,
        "kept_media_ids": keepers_list,
        "recycled_count": len(recycled_results),
        "merged_tags_added": merged_tags_added,
        "merged_comments_added": merged_comments_added,
        "merged_faces_added": merged_faces_added,
        "freed_active_bytes": freed_active_bytes,
        "recycled": recycled_results,
    }



def _derive_keepers_for_server_group(grp: dict[str, Any], action: str) -> tuple[list[int], list[int]]:
    """Derive `(keep_ids, recycle_ids)` from a server-queried duplicate group dict for `action`."""
    items = grp.get("items") or []
    all_ids = [int(it["id"]) for it in items if int(it.get("id") or 0) > 0]
    if len(all_ids) == 0:
        return [], []
    if action == "recycle_all":
        return [], all_ids
    if action == "not_duplicate":
        return all_ids, []

    if action == "keep_largest":
        chosen = max(
            items,
            key=lambda it: (
                int(it.get("size_bytes") or 0),
                float(it.get("keeper_score") or it.get("metadata_score") or 0),
                -int(it["id"]),
            ),
        )
        keep_id = int(chosen["id"])
    elif action == "keep_highest_meta":
        chosen = max(
            items,
            key=lambda it: (
                float(it.get("metadata_score") or 0),
                float(it.get("keeper_score") or 0),
                int(it.get("size_bytes") or 0),
                -int(it["id"]),
            ),
        )
        keep_id = int(chosen["id"])
    else:
        keep_id = int(grp.get("recommended_keep_id") or all_ids[0])

    return [keep_id], [x for x in all_ids if x != keep_id]


def resolve_duplicate_groups_batch(
    conn: sqlite3.Connection,
    *,
    action: str,
    groups: list[dict[str, Any]] | None = None,
    merge_metadata: bool = True,
    mode: str = "exact",
    media_type: str = "",
    search_q: str = "",
    catalog_id: int | None = None,
    min_similarity: float = 85.0,
    include_subclips: bool = True,
    keeper_pref: str = "quality_first",
) -> dict[str, Any]:
    """Apply a selected deduplication action across all currently filtered duplicate groups (Feature F-63).

    Supported `action` values:
      - `'keep_checked'`      : Keep each group's checked `keep_media_ids` and recycle `recycle_media_ids`.
      - `'keep_suggested'`    : Keep each group's Suggested Keeper and recycle remaining copies.
      - `'keep_largest'`      : Keep the largest-byte copy per group and recycle remaining copies.
      - `'keep_highest_meta'` : Keep the copy with highest tag/favorite/reaction/comment metadata score per group.
      - `'not_duplicate'`     : Keep all copies and permanently record canonical `not_duplicate` pair rules.
      - `'recycle_all'`       : Move every copy across all filtered groups safely to `.anansi_recycle`.
    """
    valid_actions = {
        "keep_checked",
        "keep_suggested",
        "keep_largest",
        "keep_highest_meta",
        "not_duplicate",
        "recycle_all",
    }
    act = str(action or "").strip().lower()
    if act not in valid_actions:
        raise ValueError(f"Invalid bulk duplicate action '{action}'.")

    work_groups: list[dict[str, Any]] = []
    if isinstance(groups, list) and len(groups) > 0:
        work_groups = [g for g in groups if isinstance(g, dict)]
    else:
        report = find_duplicate_groups(
            conn,
            mode=mode,
            media_type=media_type,
            search_q=search_q,
            catalog_id=catalog_id,
            min_similarity=min_similarity,
            include_subclips=include_subclips,
            keeper_pref=keeper_pref,
        )
        for srv_grp in report.get("groups", []):
            k_ids, r_ids = _derive_keepers_for_server_group(srv_grp, act)
            t_offs = {
                str(it["id"]): float(it["time_offset_sec"])
                for it in (srv_grp.get("items") or [])
                if isinstance(it.get("time_offset_sec"), (int, float))
            }
            work_groups.append(
                {
                    "group_key": srv_grp.get("group_key") or "",
                    "keep_media_ids": k_ids,
                    "recycle_media_ids": r_ids,
                    "all_media_ids": [int(it["id"]) for it in (srv_grp.get("items") or [])],
                    "time_offsets": t_offs,
                }
            )

    if not work_groups:
        raise ValueError("No filtered duplicate groups to process.")

    actor = get_active_username(conn)
    now = utc_now()

    # Path A: Mark all filtered groups as Not Duplicate (`duplicate_decisions`)
    if act == "not_duplicate":
        groups_dismissed = 0
        saved_pairs_total = 0
        first_mid: int | None = None

        for grp in work_groups:
            raw_all = grp.get("all_media_ids")
            if not isinstance(raw_all, list) or len(raw_all) < 2:
                raw_all = [*(grp.get("keep_media_ids") or []), *(grp.get("recycle_media_ids") or [])]
            clean_ids = sorted({int(x) for x in raw_all if isinstance(x, int) or str(x).isdigit() and int(x) > 0})
            if len(clean_ids) < 2:
                continue

            ph = ",".join("?" for _ in clean_ids)
            existing = sorted(
                int(r["id"])
                for r in conn.execute(f"SELECT id FROM media WHERE id IN ({ph})", clean_ids).fetchall()
            )
            if len(existing) < 2:
                continue

            if first_mid is None:
                first_mid = existing[0]
            for a, b in itertools.combinations(existing, 2):
                pa, pb = canonical_media_pair(a, b)
                conn.execute(
                    """INSERT INTO duplicate_decisions(media_id_a, media_id_b, decision, decided_by, created_at)
                       VALUES (?, ?, 'not_duplicate', ?, ?)
                       ON CONFLICT(media_id_a, media_id_b) DO UPDATE SET
                           decision = 'not_duplicate',
                           decided_by = excluded.decided_by,
                           created_at = excluded.created_at""",
                    (pa, pb, actor, now),
                )
                saved_pairs_total += 1
            groups_dismissed += 1

        if groups_dismissed > 0:
            record_user_event(
                conn,
                action_type="duplicate_batch_ignored",
                category="duplicates",
                media_id=first_mid,
                quantity=saved_pairs_total,
                summary=(
                    f"Bulk marked {groups_dismissed} filtered duplicate group(s) "
                    f"({saved_pairs_total} pair relationship(s)) as Not Duplicate"
                ),
                payload={
                    "mode": mode,
                    "action": act,
                    "groups_processed": groups_dismissed,
                    "saved_pairs_count": saved_pairs_total,
                },
                username_override=actor,
            )

        return {
            "ok": True,
            "action": act,
            "groups_processed": groups_dismissed,
            "skipped_groups": len(work_groups) - groups_dismissed,
            "saved_pairs_count": saved_pairs_total,
            "kept_count": 0,
            "recycled_count": 0,
            "merged_tags_added": 0,
            "merged_comments_added": 0,
            "merged_faces_added": 0,
            "freed_active_bytes": 0,
        }

    # Path B: Keep selected/derived copies (or Recycle All) across all filtered groups
    is_recycle_all = act == "recycle_all"
    groups_processed = 0
    skipped_groups = 0
    kept_ids_union: set[int] = set()
    recycled_ids_union: set[int] = set()
    total_merged_tags = 0
    total_merged_comments = 0
    total_merged_faces = 0
    total_freed_bytes = 0
    first_ref_mid: int | None = None

    for grp in work_groups:
        raw_keep = grp.get("keep_media_ids") or []
        raw_rec = grp.get("recycle_media_ids") or []
        if is_recycle_all and not raw_rec:
            raw_rec = grp.get("all_media_ids") or []

        keep_cands = [
            int(x) for x in raw_keep
            if (isinstance(x, int) or str(x).isdigit()) and int(x) > 0 and int(x) not in recycled_ids_union
        ]
        keep_set = set(keep_cands)
        rec_cands = [
            int(x) for x in raw_rec
            if (isinstance(x, int) or str(x).isdigit())
            and int(x) > 0
            and int(x) not in keep_set
            and int(x) not in recycled_ids_union
        ]

        # Verify active status in SQLite so stale/already-recycled rows skip cleanly
        probe_ids = sorted(set(keep_cands) | set(rec_cands))
        if not probe_ids:
            skipped_groups += 1
            continue
        ph = ",".join("?" for _ in probe_ids)
        active_set = {
            int(r["id"])
            for r in conn.execute(
                f"SELECT id FROM media WHERE id IN ({ph}) AND missing = 0 AND recycled = 0",
                probe_ids,
            ).fetchall()
        }
        active_keep = [k for k in keep_cands if k in active_set]
        active_rec = [r for r in rec_cands if r in active_set]

        if (not is_recycle_all and not active_keep) or not active_rec:
            skipped_groups += 1
            continue

        raw_offs = grp.get("time_offsets")
        offs_map: dict[int, float] = {}
        if isinstance(raw_offs, dict):
            for k, v in raw_offs.items():
                if str(k).isdigit() and isinstance(v, (int, float)):
                    offs_map[int(k)] = float(v)

        res_single = resolve_duplicate_group(
            conn,
            keep_media_id=active_keep[0] if active_keep else None,
            keep_media_ids=active_keep,
            recycle_media_ids=active_rec,
            merge_metadata=False if is_recycle_all else bool(merge_metadata),
            recycle_all=is_recycle_all,
            time_offsets=offs_map,
            resolution_mode=f"batch_{act}_{mode}",
            log_event=False,
        )

        groups_processed += 1
        kept_ids_union.update(active_keep)
        recycled_ids_union.update(active_rec)
        total_merged_tags += int(res_single.get("merged_tags_added") or 0)
        total_merged_comments += int(res_single.get("merged_comments_added") or 0)
        total_merged_faces += int(res_single.get("merged_faces_added") or 0)
        total_freed_bytes += int(res_single.get("freed_active_bytes") or 0)
        if first_ref_mid is None:
            first_ref_mid = active_keep[0] if active_keep else active_rec[0]

    if groups_processed > 0:
        merge_bits: list[str] = []
        if total_merged_tags > 0:
            merge_bits.append(f"+{total_merged_tags} tag(s)")
        if total_merged_comments > 0:
            merge_bits.append(f"+{total_merged_comments} comment(s)")
        if total_merged_faces > 0:
            merge_bits.append(f"+{total_merged_faces} face(s)")
        merge_note = f" [merged {', '.join(merge_bits)}]" if merge_bits else ""

        action_labels = {
            "keep_checked": "Keep Checked",
            "keep_suggested": "Keep Suggested Keeper",
            "keep_largest": "Keep Largest File",
            "keep_highest_meta": "Keep Highest Metadata",
            "recycle_all": "Recycle All Copies",
        }
        act_lbl = action_labels.get(act, act)
        record_user_event(
            conn,
            action_type="duplicate_batch_resolved",
            category="duplicates",
            media_id=first_ref_mid,
            quantity=len(recycled_ids_union),
            summary=(
                f"Bulk duplicate action ({act_lbl}) across {groups_processed} filtered group(s): "
                f"kept {len(kept_ids_union)} file(s) & moved {len(recycled_ids_union)} copy/copies "
                f"to Recycle Bin{merge_note}"
            ),
            payload={
                "mode": mode,
                "action": act,
                "groups_processed": groups_processed,
                "skipped_groups": skipped_groups,
                "kept_count": len(kept_ids_union),
                "recycled_count": len(recycled_ids_union),
                "merged_tags_added": total_merged_tags,
                "merged_comments_added": total_merged_comments,
                "merged_faces_added": total_merged_faces,
                "freed_active_bytes": total_freed_bytes,
            },
            username_override=actor,
        )

    return {
        "ok": True,
        "action": act,
        "groups_processed": groups_processed,
        "skipped_groups": skipped_groups,
        "kept_count": len(kept_ids_union),
        "recycled_count": len(recycled_ids_union),
        "merged_tags_added": total_merged_tags,
        "merged_comments_added": total_merged_comments,
        "merged_faces_added": total_merged_faces,
        "freed_active_bytes": total_freed_bytes,
    }
