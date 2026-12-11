"""Anansi Weaver tag-to-media & per-shared-tag media relationship graph engine (Feature F-71).

Powers `GET /api/weaver/graph` for the `🕸 Anansi Weaver` workspace in `See`:
  - Top-level Canopy separating **Parent Tags** (unparented roots with child hierarchies)
    and **Orphaned Tags** (standalone unparented leaf tags with 0 children) (`T-71.1.1`).
  - Hierarchical drill-down into child subtrees + lateral cross-tag pivoting across
    co-occurring bridge tags or around a specific `pivot_media_id` (`T-71.1.2`).
  - Branching active media thumbnail nodes enriched with cover thumbnails, multi-frame
    storyboards (`1.5s` hover scrub), reactions, comments, and catalog badges (`US-71.3`).
  - Exact pairwise `media_shared_tag_edges` listing every tag two media files share in
    common so the pure-SVG web renders a distinct silk strand per shared tag (`US-71.3`).
"""

from __future__ import annotations

import itertools
import sqlite3
from typing import Any

from .catalogs import build_catalog_filter_sql
from .comments import load_comment_counts_for_media_ids
from .reactions import load_reactions_for_media_ids
from .tags import enrich_tags_for_api, load_tag_map, load_tags_for_media_ids
from .thumbnails import format_thumbnail_fields, load_storyboards_for_media_ids


def _tag_color_index(tag_id: int) -> int:
    return (max(1, int(tag_id)) - 1) % 7


def _serialize_weaver_tag_node(
    tag_obj: dict[str, Any],
    *,
    role: str,
    direct_count: int,
    subtree_count: int,
    co_occurrence_count: int = 0,
) -> dict[str, Any]:
    is_root = tag_obj["parent_id"] is None
    has_children = int(tag_obj["child_count"] or 0) > 0
    if is_root and has_children:
        canopy_kind = "parent_root"
    elif is_root:
        canopy_kind = "orphan_root"
    else:
        canopy_kind = "child_tag"

    return {
        "id": int(tag_obj["id"]),
        "name": tag_obj["name"],
        "full_path": tag_obj["full_path"],
        "parent_id": tag_obj["parent_id"],
        "parent_name": tag_obj["parent_name"],
        "priority": tag_obj["priority"],
        "is_collection": bool(tag_obj["is_collection"]),
        "depth": int(tag_obj["depth"] or 0),
        "child_count": int(tag_obj["child_count"] or 0),
        "ancestor_ids": list(tag_obj["ancestor_ids"] or []),
        "ancestor_names": list(tag_obj["ancestor_names"] or []),
        "descendant_ids": list(tag_obj["descendant_ids"] or []),
        "canopy_kind": canopy_kind,
        "role": role,
        "direct_media_count": int(direct_count),
        "subtree_media_count": int(subtree_count),
        "co_occurrence_count": int(co_occurrence_count),
        "related_tag_ids": list(tag_obj.get("related_tag_ids") or []),
        "related_count": int(tag_obj.get("related_count") or 0),
        "color_index": _tag_color_index(int(tag_obj["id"])),
    }


def query_anansi_weaver_graph(
    conn: sqlite3.Connection,
    *,
    focus_tag_ids: list[int] | None = None,
    pivot_media_id: int | None = None,
    include_descendants: bool = True,
    include_canopy_media: bool = True,
    min_shared_tags: int = 1,
    max_media: int = 36,
    media_type: str = "",
    search_q: str = "",
    catalog_id: int | None = None,
) -> dict[str, Any]:
    """Compute the complete `Anansi Weaver` tag canopy, drill-down/across branches & shared-tag media web."""
    safe_min_shared = max(1, min(int(min_shared_tags or 1), 8))
    safe_max_media = max(4, min(int(max_media or 36), 96))
    mtype_norm = media_type.strip().lower() if media_type else ""
    if mtype_norm not in {"", "video", "image"}:
        mtype_norm = ""
    q_norm = search_q.strip().lower()

    tag_map = load_tag_map(conn)
    enriched_tags = enrich_tags_for_api(tag_map)
    by_tid: dict[int, dict[str, Any]] = {int(t["id"]): t for t in enriched_tags}

    # Build active scoped media <-> tag adjacency across non-missing, non-recycled media
    cat_sql, cat_args = build_catalog_filter_sql(catalog_id, table_alias="m")
    type_sql = " AND m.media_type = ?" if mtype_norm else ""
    type_args = [mtype_norm] if mtype_norm else []

    active_total_row = conn.execute(
        f"SELECT COUNT(*) AS cnt FROM media m WHERE m.missing = 0 AND m.recycled = 0{cat_sql}{type_sql}",
        [*cat_args, *type_args],
    ).fetchone()
    total_active_media = int(active_total_row["cnt"] or 0) if active_total_row else 0

    mt_rows = conn.execute(
        f"""SELECT mt.tag_id, mt.media_id
            FROM media_tags mt
            JOIN media m ON m.id = mt.media_id
            WHERE m.missing = 0 AND m.recycled = 0{cat_sql}{type_sql}""",
        [*cat_args, *type_args],
    ).fetchall()

    direct_mids_by_tid: dict[int, set[int]] = {tid: set() for tid in by_tid}
    all_tids_by_mid: dict[int, set[int]] = {}
    for r in mt_rows:
        tid = int(r["tag_id"])
        mid = int(r["media_id"])
        if tid in direct_mids_by_tid:
            direct_mids_by_tid[tid].add(mid)
            all_tids_by_mid.setdefault(mid, set()).add(tid)

    subtree_mids_by_tid: dict[int, set[int]] = {}
    for tid, t_obj in by_tid.items():
        acc = set(direct_mids_by_tid.get(tid, set()))
        for did in t_obj["descendant_ids"]:
            acc.update(direct_mids_by_tid.get(int(did), set()))
        subtree_mids_by_tid[tid] = acc

    # 1. Classify Top-Level Canopy: Parent Tags (root with recursive children tree, F-79) vs. Orphaned Tags
    children_by_parent: dict[int, list[dict[str, Any]]] = {}
    for t_obj in enriched_tags:
        pid_val = t_obj["parent_id"]
        if pid_val is not None and int(pid_val) in by_tid:
            children_by_parent.setdefault(int(pid_val), []).append(t_obj)

    def _serialize_canopy_tree_node(t_obj: dict[str, Any], role: str, visited: set[int]) -> dict[str, Any]:
        tid_loc = int(t_obj["id"])
        node_dict = _serialize_weaver_tag_node(
            t_obj,
            role=role,
            direct_count=len(direct_mids_by_tid.get(tid_loc, set())),
            subtree_count=len(subtree_mids_by_tid.get(tid_loc, set())),
        )
        next_vis = visited | {tid_loc}
        kid_objs = sorted(
            children_by_parent.get(tid_loc, []),
            key=lambda x: (x["priority"] is None, x["priority"] or 0, x["name"].lower()),
        )
        node_dict["is_system"] = bool(t_obj.get("is_system"))
        node_dict["is_relationship"] = bool(t_obj.get("is_relationship"))
        node_dict["children"] = [
            _serialize_canopy_tree_node(k_obj, "child", next_vis)
            for k_obj in kid_objs
            if int(k_obj["id"]) not in next_vis
        ]
        return node_dict

    parent_roots_all: list[dict[str, Any]] = []
    orphan_roots_all: list[dict[str, Any]] = []
    child_tags_count = 0

    for t_obj in enriched_tags:
        tid = int(t_obj["id"])
        if t_obj["parent_id"] is None:
            if int(t_obj["child_count"] or 0) > 0:
                parent_roots_all.append(_serialize_canopy_tree_node(t_obj, "parent_root", set()))
            else:
                orphan_roots_all.append(_serialize_canopy_tree_node(t_obj, "orphan_root", set()))
        else:
            child_tags_count += 1

    # Clean focus_tag_ids & pivot_media_id
    clean_focus_ids: list[int] = []
    for raw_tid in focus_tag_ids or []:
        tid_int = int(raw_tid)
        if tid_int in by_tid and tid_int not in clean_focus_ids:
            clean_focus_ids.append(tid_int)

    pivot_row = None
    if pivot_media_id is not None and int(pivot_media_id) > 0:
        pivot_row = conn.execute(
            f"""SELECT m.*, COALESCE(c.name, '') AS catalog_name
                FROM media m
                LEFT JOIN catalogs c ON c.id = m.catalog_id
                WHERE m.id = ? AND m.missing = 0 AND m.recycled = 0{cat_sql}{type_sql}""",
            [int(pivot_media_id), *cat_args, *type_args],
        ).fetchone()

    # 2. Determine Graph Mode (`media_pivot` | `tag_drill` | `canopy`), Visible Tag Hubs & Candidate Media IDs
    visible_tag_roles: dict[int, str] = {}
    candidate_mids_ranked: list[int] = []

    if pivot_row is not None:
        mode = "media_pivot"
        pmid = int(pivot_row["id"])
        p_tids = sorted(all_tids_by_mid.get(pmid, set()), key=lambda x: by_tid[x]["name"].lower())
        for tid in p_tids:
            visible_tag_roles[tid] = "focused"
            for cid in [
                int(ct["id"]) for ct in enriched_tags if ct["parent_id"] == tid
            ][:8]:
                visible_tag_roles.setdefault(cid, "child")
            for rtid in (by_tid[tid].get("related_tag_ids") or [])[:6]:
                if int(rtid) in by_tid:
                    visible_tag_roles.setdefault(int(rtid), "related")

        # Gather co-tagged sibling media ordered by shared tag overlap with pivot_media
        overlap_scores: dict[int, int] = {}
        for tid in p_tids:
            for other_mid in direct_mids_by_tid.get(tid, set()):
                if other_mid != pmid:
                    overlap_scores[other_mid] = overlap_scores.get(other_mid, 0) + 1
        ranked_others = sorted(
            overlap_scores.keys(),
            key=lambda m: (-overlap_scores[m], -len(all_tids_by_mid.get(m, set())), m),
        )
        candidate_mids_ranked = [pmid, *ranked_others[: max(0, safe_max_media - 1)]]

    elif clean_focus_ids:
        mode = "tag_drill"
        for ftid in clean_focus_ids:
            visible_tag_roles[ftid] = "focused"
            t_obj = by_tid[ftid]
            if t_obj["parent_id"] is not None and int(t_obj["parent_id"]) in by_tid:
                visible_tag_roles.setdefault(int(t_obj["parent_id"]), "ancestor")
            for ct in enriched_tags:
                if ct["parent_id"] == ftid:
                    visible_tag_roles.setdefault(int(ct["id"]), "child")
            for rtid in (t_obj.get("related_tag_ids") or []):
                if int(rtid) in by_tid:
                    visible_tag_roles.setdefault(int(rtid), "related")

        # Score candidate media across focused tags (direct or subtree when include_descendants=True)
        focus_hit_counts: dict[int, int] = {}
        direct_hit_bonus: dict[int, int] = {}
        for ftid in clean_focus_ids:
            pool = subtree_mids_by_tid.get(ftid, set()) if include_descendants else direct_mids_by_tid.get(ftid, set())
            d_pool = direct_mids_by_tid.get(ftid, set())
            for mid in pool:
                focus_hit_counts[mid] = focus_hit_counts.get(mid, 0) + 1
                if mid in d_pool:
                    direct_hit_bonus[mid] = direct_hit_bonus.get(mid, 0) + 1

        candidate_mids_ranked = sorted(
            focus_hit_counts.keys(),
            key=lambda m: (
                -focus_hit_counts[m],
                -direct_hit_bonus.get(m, 0),
                -len(all_tids_by_mid.get(m, set())),
                m,
            ),
        )

    else:
        mode = "canopy"
        for p_node in parent_roots_all:
            if not q_norm or q_norm in p_node["name"].lower() or q_norm in p_node["full_path"].lower():
                visible_tag_roles[int(p_node["id"])] = "parent_root"
        for o_node in orphan_roots_all:
            if not q_norm or q_norm in o_node["name"].lower() or q_norm in o_node["full_path"].lower():
                visible_tag_roles[int(o_node["id"])] = "orphan_root"

        # If search query matched a deeper child tag while in canopy mode, surface matching child tags too!
        if q_norm:
            for t_obj in enriched_tags:
                tid = int(t_obj["id"])
                if tid not in visible_tag_roles and (
                    q_norm in t_obj["name"].lower() or q_norm in t_obj["full_path"].lower()
                ):
                    visible_tag_roles[tid] = "child"

        if include_canopy_media and visible_tag_roles:
            # Round-robin sample multi-tagged & representative media across visible canopy roots
            ordered_roots = sorted(
                visible_tag_roles.keys(),
                key=lambda tid: (-len(subtree_mids_by_tid.get(tid, set())), by_tid[tid]["name"].lower()),
            )
            per_root_queues: list[list[int]] = []
            for rtid in ordered_roots:
                pool_mids = (
                    subtree_mids_by_tid.get(rtid, set())
                    if include_descendants
                    else direct_mids_by_tid.get(rtid, set())
                )
                if pool_mids:
                    per_root_queues.append(
                        sorted(
                            pool_mids,
                            key=lambda m: (-len(all_tids_by_mid.get(m, set())), m),
                        )
                    )
            seen_sample: set[int] = set()
            round_idx = 0
            while len(candidate_mids_ranked) < safe_max_media * 2 and per_root_queues:
                progressed = False
                for q_list in per_root_queues:
                    if round_idx < len(q_list):
                        progressed = True
                        cand_m = q_list[round_idx]
                        if cand_m not in seen_sample:
                            seen_sample.add(cand_m)
                            candidate_mids_ranked.append(cand_m)
                if not progressed:
                    break
                round_idx += 1

    # 3. Fetch & Filter Candidate Media Rows from SQLite (applying search_q on media when in drill/pivot or if no tags matched)
    selected_media_rows: list[sqlite3.Row] = []
    if candidate_mids_ranked:
        probe_ids = candidate_mids_ranked[: max(safe_max_media * 3, 120)]
        ph = ",".join("?" for _ in probe_ids)
        m_rows_raw = conn.execute(
            f"""SELECT m.*, COALESCE(c.name, '') AS catalog_name
                FROM media m
                LEFT JOIN catalogs c ON c.id = m.catalog_id
                WHERE m.id IN ({ph}) AND m.missing = 0 AND m.recycled = 0""",
            probe_ids,
        ).fetchall()
        row_by_mid = {int(r["id"]): r for r in m_rows_raw}
        for mid in probe_ids:
            r = row_by_mid.get(mid)
            if not r:
                continue
            if q_norm and mode != "canopy":
                hay = f"{r['filename']} {r['display_name'] or ''} {r['notes'] or ''}".lower()
                tag_hay = " ".join(by_tid[t]["name"].lower() for t in all_tids_by_mid.get(mid, set()) if t in by_tid)
                if q_norm not in hay and q_norm not in tag_hay:
                    continue
            selected_media_rows.append(r)
            if len(selected_media_rows) >= safe_max_media:
                break

    visible_mids = [int(r["id"]) for r in selected_media_rows]
    visible_mid_set = set(visible_mids)

    # 4. Compute Lateral Cross-Tag Bridge Tags (`bridge_tags`) from visible media items!
    co_occurrence_by_tid: dict[int, int] = {}
    if mode in {"tag_drill", "media_pivot"} and visible_mids:
        for mid in visible_mids:
            for tid in all_tids_by_mid.get(mid, set()):
                if tid not in visible_tag_roles:
                    co_occurrence_by_tid[tid] = co_occurrence_by_tid.get(tid, 0) + 1

        top_bridge_tids = sorted(
            co_occurrence_by_tid.keys(),
            key=lambda t: (-co_occurrence_by_tid[t], by_tid[t]["name"].lower()),
        )
        for btid in top_bridge_tids[:6]:
            visible_tag_roles[btid] = "bridge"
    else:
        top_bridge_tids = []

    bridge_tags_out = [
        _serialize_weaver_tag_node(
            by_tid[btid],
            role="bridge",
            direct_count=len(direct_mids_by_tid.get(btid, set())),
            subtree_count=len(subtree_mids_by_tid.get(btid, set())),
            co_occurrence_count=co_occurrence_by_tid.get(btid, 0),
        )
        for btid in top_bridge_tids[:16]
    ]

    # 5. Serialize Visible Tag Nodes, Tag-to-Tag Hierarchy Edges & Peer Related-Tag Edges (F-77)
    role_order = {"ancestor": 0, "focused": 1, "parent_root": 1, "orphan_root": 2, "child": 3, "related": 3, "bridge": 4}
    visible_tag_nodes = [
        _serialize_weaver_tag_node(
            by_tid[tid],
            role=role,
            direct_count=len(direct_mids_by_tid.get(tid, set())),
            subtree_count=len(subtree_mids_by_tid.get(tid, set())),
            co_occurrence_count=co_occurrence_by_tid.get(tid, 0),
        )
        for tid, role in visible_tag_roles.items()
        if tid in by_tid
    ]
    visible_tag_nodes.sort(
        key=lambda n: (role_order.get(n["role"], 9), n["priority"] is None, n["priority"] or 0, n["name"].lower())
    )
    visible_tid_set = {int(n["id"]) for n in visible_tag_nodes}

    tag_hierarchy_edges: list[dict[str, int]] = []
    for n in visible_tag_nodes:
        pid = n["parent_id"]
        if pid is not None and int(pid) in visible_tid_set:
            tag_hierarchy_edges.append({"parent_tag_id": int(pid), "child_tag_id": int(n["id"])})

    tag_related_edges: list[dict[str, Any]] = []
    seen_rel_pairs: set[tuple[int, int]] = set()
    for n in visible_tag_nodes:
        ta_raw = int(n["id"])
        for tb_raw in n.get("related_tag_ids") or []:
            tb_int = int(tb_raw)
            if tb_int not in visible_tid_set or ta_raw == tb_int:
                continue
            pair = (ta_raw, tb_int) if ta_raw < tb_int else (tb_int, ta_raw)
            if pair in seen_rel_pairs:
                continue
            seen_rel_pairs.add(pair)
            tag_related_edges.append(
                {
                    "pair_key": f"{pair[0]}_{pair[1]}",
                    "tag_id_a": pair[0],
                    "tag_id_b": pair[1],
                    "tag_name_a": by_tid[pair[0]]["name"],
                    "tag_name_b": by_tid[pair[1]]["name"],
                }
            )
    tag_related_edges.sort(key=lambda e: (e["tag_name_a"].lower(), e["tag_name_b"].lower()))

    # 6. Enrich Branching Media Thumbnail Nodes & Tag-to-Media Branch Edges
    tags_by_mid = load_tags_for_media_ids(conn, visible_mids)
    storyboards_by_mid = load_storyboards_for_media_ids(conn, visible_mids)
    reactions_by_mid = load_reactions_for_media_ids(conn, visible_mids)
    comments_by_mid = load_comment_counts_for_media_ids(conn, visible_mids)

    media_nodes_out: list[dict[str, Any]] = []
    tag_media_edges: list[dict[str, Any]] = []
    seen_tm_edges: set[tuple[int, int]] = set()

    for r in selected_media_rows:
        mid = int(r["id"])
        m_tags = tags_by_mid.get(mid, [])
        m_tid_set = all_tids_by_mid.get(mid, set())

        # Determine which visible tag node(s) this media file branches off from:
        # Prefer direct visible non-ancestor tags first; fall back to visible ancestor/root whose subtree contains mid!
        direct_anchors = [
            tid for tid in sorted(m_tid_set)
            if tid in visible_tid_set and visible_tag_roles.get(tid) != "ancestor"
        ]
        if not direct_anchors:
            direct_anchors = [tid for tid in sorted(m_tid_set) if tid in visible_tid_set]

        via_desc_anchors: list[int] = []
        if not direct_anchors:
            for vnode in visible_tag_nodes:
                vtid = int(vnode["id"])
                if mid in subtree_mids_by_tid.get(vtid, set()):
                    via_desc_anchors.append(vtid)

        anchor_ids = direct_anchors if direct_anchors else via_desc_anchors
        for atid in anchor_ids:
            ekey = (atid, mid)
            if ekey not in seen_tm_edges:
                seen_tm_edges.add(ekey)
                tag_media_edges.append(
                    {
                        "tag_id": atid,
                        "media_id": mid,
                        "via_descendant": atid not in m_tid_set,
                    }
                )

        t_fields = format_thumbnail_fields(r)
        sb_list = storyboards_by_mid.get(mid, [])
        preview_url = (
            f"/media/{mid}"
            if r["media_type"] == "image"
            else (t_fields["thumbnail_url"] if t_fields["has_thumbnail"] else (sb_list[0]["url"] if sb_list else ""))
        )

        media_nodes_out.append(
            {
                "id": mid,
                "is_pivot": bool(pivot_row is not None and mid == int(pivot_row["id"])),
                "catalog_id": r["catalog_id"],
                "catalog_name": r["catalog_name"] or "",
                "filename": r["filename"],
                "original_filename": r["original_filename"] or r["filename"],
                "display_name": r["display_name"] or r["filename"],
                "media_type": r["media_type"],
                "extension": r["extension"],
                "size_bytes": int(r["size_bytes"] or 0),
                "duration_sec": r["duration_sec"],
                "is_favorite": bool(r["is_favorite"]),
                "heart_count": int(r["heart_count"] or 0),
                "reactions": reactions_by_mid.get(mid, []),
                "comment_count": comments_by_mid.get(mid, 0),
                "preview_url": preview_url,
                "storyboard_frames": sb_list,
                **t_fields,
                "tags": [
                    {
                        **t,
                        "color_index": _tag_color_index(int(t["id"])),
                    }
                    for t in m_tags
                ],
                "anchor_tag_ids": anchor_ids,
            }
        )

    # 7. Compute Exact Per-Shared-Tag Media-to-Media Silk Relationship Strands (`US-71.3`)
    media_shared_tag_edges: list[dict[str, Any]] = []
    for ma, mb in itertools.combinations(sorted(visible_mid_set), 2):
        shared_tids = (all_tids_by_mid.get(ma, set()) & all_tids_by_mid.get(mb, set()))
        if len(shared_tids) < safe_min_shared:
            continue
        shared_objs = sorted(
            (by_tid[tid] for tid in shared_tids if tid in by_tid),
            key=lambda t: t["name"].lower(),
        )
        if len(shared_objs) < safe_min_shared:
            continue
        media_shared_tag_edges.append(
            {
                "pair_key": f"{ma}_{mb}",
                "media_id_a": ma,
                "media_id_b": mb,
                "shared_tag_count": len(shared_objs),
                "shared_tags": [
                    {
                        "id": int(t["id"]),
                        "name": t["name"],
                        "full_path": t["full_path"],
                        "color_index": _tag_color_index(int(t["id"])),
                    }
                    for t in shared_objs
                ],
            }
        )

    media_shared_tag_edges.sort(
        key=lambda e: (-e["shared_tag_count"], e["media_id_a"], e["media_id_b"])
    )

    # 8. Focused Tag Breadcrumbs & Immediate Drill-Down / Sibling Context
    focused_details: list[dict[str, Any]] = []
    for ftid in clean_focus_ids:
        t_obj = by_tid[ftid]
        crumbs = [
            {"id": int(aid), "name": by_tid[int(aid)]["name"]}
            for aid in t_obj["ancestor_ids"]
            if int(aid) in by_tid
        ]
        crumbs.append({"id": ftid, "name": t_obj["name"]})
        children = [
            _serialize_weaver_tag_node(
                ct,
                role="child",
                direct_count=len(direct_mids_by_tid.get(int(ct["id"]), set())),
                subtree_count=len(subtree_mids_by_tid.get(int(ct["id"]), set())),
            )
            for ct in enriched_tags
            if ct["parent_id"] == ftid
        ]
        siblings = [
            {
                "id": int(st["id"]),
                "name": st["name"],
                "subtree_media_count": len(subtree_mids_by_tid.get(int(st["id"]), set())),
            }
            for st in enriched_tags
            if st["parent_id"] == t_obj["parent_id"] and int(st["id"]) != ftid
        ][:16]
        focused_details.append(
            {
                **_serialize_weaver_tag_node(
                    t_obj,
                    role="focused",
                    direct_count=len(direct_mids_by_tid.get(ftid, set())),
                    subtree_count=len(subtree_mids_by_tid.get(ftid, set())),
                ),
                "breadcrumbs": crumbs,
                "children": children,
                "siblings": siblings,
                "related_tags": [
                    _serialize_weaver_tag_node(
                        by_tid[int(rtid)],
                        role="related",
                        direct_count=len(direct_mids_by_tid.get(int(rtid), set())),
                        subtree_count=len(subtree_mids_by_tid.get(int(rtid), set())),
                        co_occurrence_count=co_occurrence_by_tid.get(int(rtid), 0),
                    )
                    for rtid in (t_obj.get("related_tag_ids") or [])
                    if int(rtid) in by_tid
                ],
            }
        )

    pivot_media_out = next(
        (m for m in media_nodes_out if m["is_pivot"]),
        None,
    )

    total_individual_strands = sum(int(e["shared_tag_count"]) for e in media_shared_tag_edges)

    return {
        "mode": mode,
        "filters": {
            "focus_tag_ids": clean_focus_ids,
            "pivot_media_id": int(pivot_row["id"]) if pivot_row is not None else None,
            "include_descendants": bool(include_descendants),
            "include_canopy_media": bool(include_canopy_media),
            "min_shared_tags": safe_min_shared,
            "max_media": safe_max_media,
            "media_type": mtype_norm,
            "q": search_q.strip(),
            "catalog_id": catalog_id,
        },
        "canopy": {
            "parent_tags": parent_roots_all,
            "orphan_tags": orphan_roots_all,
            "counts": {
                "parent_tags": len(parent_roots_all),
                "orphan_tags": len(orphan_roots_all),
                "child_tags": child_tags_count,
                "total_tags": len(enriched_tags),
                "total_active_media": total_active_media,
            },
        },
        "focused_tags": focused_details,
        "pivot_media": pivot_media_out,
        "bridge_tags": bridge_tags_out,
        "visible_tag_nodes": visible_tag_nodes,
        "media_nodes": media_nodes_out,
        "tag_hierarchy_edges": tag_hierarchy_edges,
        "tag_related_edges": tag_related_edges,
        "tag_media_edges": tag_media_edges,
        "media_shared_tag_edges": media_shared_tag_edges,
        "stats": {
            "visible_tags_count": len(visible_tag_nodes),
            "visible_media_count": len(media_nodes_out),
            "related_tag_edges_count": len(tag_related_edges),
            "shared_pair_count": len(media_shared_tag_edges),
            "total_shared_strands": total_individual_strands,
        },
    }
