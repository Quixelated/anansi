"""Tag-overlap related media query engine for live comparison while tagging (Feature F-52).

Finds existing active media items that match ALL or SOME of the tags currently
applied (or being previewed) on the active review item, ranked by overlap count
descending (`All N/N` exact matches first, followed by `N-1/N`, `N-2/N`, etc.)
and enriched with cover thumbnails, multi-frame storyboards (`F-46`/`F-53`),
full tag lists, catalog attribution, and reaction counts.
"""

from __future__ import annotations

import sqlite3
from typing import Any

from .catalogs import build_catalog_filter_sql
from .comments import load_comment_counts_for_media_ids
from .reactions import load_reactions_for_media_ids
from .tags import load_tags_for_media_ids
from .thumbnails import format_thumbnail_fields, load_storyboards_for_media_ids


def query_related_media_by_tags(
    conn: sqlite3.Connection,
    *,
    tag_ids: list[int],
    exclude_media_id: int | None = None,
    match_mode: str = "all_or_some",
    catalog_id: int | None = None,
    limit: int = 24,
) -> dict[str, Any]:
    """Return active sibling media matching all or some of `tag_ids` (US-52.1).

    `match_mode`:
      - `"all_or_some"` (default): returns items sharing >= 1 tag, ordered with
        exact `All N/N` matches at the top followed by partial overlap matches.
      - `"all"`: returns only items having every tag in `tag_ids`.
      - `"some_only"`: returns only partial matches (`1 <= matched < len(tag_ids)`).
    """
    clean_tids = list(dict.fromkeys(int(t) for t in tag_ids if int(t) > 0))
    req_count = len(clean_tids)
    if req_count == 0:
        return {
            "items": [],
            "requested_tag_ids": [],
            "requested_tag_count": 0,
            "exact_count": 0,
            "partial_count": 0,
            "total_matching": 0,
            "match_mode": match_mode,
        }

    safe_limit = max(1, min(int(limit), 60))
    mode_norm = match_mode.strip().lower() if match_mode else "all_or_some"
    if mode_norm not in {"all_or_some", "all", "some_only"}:
        mode_norm = "all_or_some"

    ph = ",".join("?" for _ in clean_tids)
    cat_sql, cat_args = build_catalog_filter_sql(catalog_id, table_alias="m")
    excl_sql = " AND m.id != ?" if exclude_media_id is not None else ""
    excl_args = [int(exclude_media_id)] if exclude_media_id is not None else []

    overlap_counts_rows = conn.execute(
        f"""SELECT mt.media_id, COUNT(DISTINCT mt.tag_id) AS matched_cnt
            FROM media_tags mt
            JOIN media m ON m.id = mt.media_id
            WHERE m.missing = 0 AND m.recycled = 0{cat_sql}{excl_sql}
              AND mt.tag_id IN ({ph})
            GROUP BY mt.media_id""",
        [*cat_args, *excl_args, *clean_tids],
    ).fetchall()

    exact_count = sum(1 for r in overlap_counts_rows if int(r["matched_cnt"]) >= req_count)
    partial_count = sum(1 for r in overlap_counts_rows if int(r["matched_cnt"]) < req_count)

    having_sql = ""
    having_args: list[Any] = []
    if mode_norm == "all":
        having_sql = " HAVING COUNT(DISTINCT mt.tag_id) >= ?"
        having_args.append(req_count)
    elif mode_norm == "some_only":
        if req_count <= 1:
            return {
                "items": [],
                "requested_tag_ids": clean_tids,
                "requested_tag_count": req_count,
                "exact_count": exact_count,
                "partial_count": 0,
                "total_matching": exact_count,
                "match_mode": mode_norm,
            }
        having_sql = " HAVING COUNT(DISTINCT mt.tag_id) < ?"
        having_args.append(req_count)

    rows = conn.execute(
        f"""SELECT m.*,
                   COALESCE(c.name, '') AS catalog_name,
                   COUNT(DISTINCT mt.tag_id) AS matched_tag_count
            FROM media m
            JOIN media_tags mt ON mt.media_id = m.id AND mt.tag_id IN ({ph})
            LEFT JOIN catalogs c ON c.id = m.catalog_id
            WHERE m.missing = 0 AND m.recycled = 0{cat_sql}{excl_sql}
            GROUP BY m.id{having_sql}
            ORDER BY matched_tag_count DESC,
                     m.is_favorite DESC,
                     m.heart_count DESC,
                     m.mtime_ns DESC,
                     m.id DESC
            LIMIT ?""",
        [*clean_tids, *cat_args, *excl_args, *having_args, safe_limit],
    ).fetchall()

    mids = [int(r["id"]) for r in rows]
    tags_by_mid = load_tags_for_media_ids(conn, mids)
    storyboards_by_mid = load_storyboards_for_media_ids(conn, mids)
    reactions_by_mid = load_reactions_for_media_ids(conn, mids)
    comments_by_mid = load_comment_counts_for_media_ids(conn, mids)
    req_set = set(clean_tids)

    items_out: list[dict[str, Any]] = []
    for row in rows:
        mid = int(row["id"])
        item_tags = tags_by_mid.get(mid, [])
        matched_ids = [int(t["id"]) for t in item_tags if int(t["id"]) in req_set]
        m_cnt = len(matched_ids)
        items_out.append(
            {
                "id": mid,
                "catalog_id": row["catalog_id"],
                "catalog_name": row["catalog_name"] or "",
                "filename": row["filename"],
                "original_filename": row["original_filename"] or row["filename"],
                "display_name": row["display_name"] or row["filename"],
                "media_type": row["media_type"],
                "extension": row["extension"],
                "size_bytes": int(row["size_bytes"]),
                "mtime_ns": int(row["mtime_ns"]),
                "parent_folder": row["parent_folder"] or "",
                "path": row["path"],
                "is_favorite": bool(row["is_favorite"]),
                "heart_count": int(row["heart_count"] or 0),
                "reactions": reactions_by_mid.get(mid, []),
                "comment_count": comments_by_mid.get(mid, 0),
                "tags": item_tags,
                "matched_tag_ids": matched_ids,
                "matched_tag_count": m_cnt,
                "requested_tag_count": req_count,
                "meets_all_tags": m_cnt >= req_count,
                "storyboard_frames": storyboards_by_mid.get(mid, []),
                **format_thumbnail_fields(row),
            }
        )

    return {
        "items": items_out,
        "requested_tag_ids": clean_tids,
        "requested_tag_count": req_count,
        "exact_count": exact_count,
        "partial_count": partial_count,
        "total_matching": exact_count + partial_count,
        "match_mode": mode_norm,
    }
