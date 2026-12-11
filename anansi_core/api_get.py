"""HTTP GET API route handlers for anansi (Feature F-22)."""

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
from .catalogs import build_catalog_filter_sql, list_catalogs, parse_catalog_id_param
from .comments import list_comments_for_media, load_comment_counts_for_media_ids
from .face_engine import detect_face_engine_capabilities, get_face_index_status, list_faces_for_media
from .face_matching import (
    enrich_faces_with_best_suggestions,
    get_face_matching_config,
    list_people,
    list_rejected_face_decisions,
    load_confirmed_people_for_media_ids,
    query_face_match_suggestions,
    query_unnamed_face_clusters,
)
from .media_details import format_media_details_fields
from .db_importer import get_db_import_status
from .environment import get_environment_status
from .molt_launcher import discover_old_version_data_sources, discover_version_targets
from .startup_profiler import get_startup_diagnostics
from .duplicates import find_duplicate_groups, list_dismissed_duplicate_pairs, resolve_duplicate_group
from .related_media import query_related_media_by_tags
from .relationships import list_relationships_data
from .weaver import query_anansi_weaver_graph
from .video_fingerprints import build_client_signature_plan, detect_video_fingerprint_tools, get_video_dedup_config, get_video_index_status
from .presets_portability import list_filter_presets, list_local_exports
from .users import generate_folklore_usernames, get_active_username, get_user_history_summary, list_users, query_user_history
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
from .scanner import SCAN_LOCK, SCAN_STATE, start_scan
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
    parse_optional_priority,
)
from .thumbnails import (
    build_storyboard_plan,
    format_thumbnail_fields,
    get_thumbnail_config,
    load_storyboards_for_media_ids,
    query_thumbnail_candidates,
    save_thumbnail_bytes,
    try_ffmpeg_middle_thumbnail,
)


class GetApiMixin:
    """Mixin providing GET route handling for AnansiHandler."""

    def do_GET(self) -> None:  # noqa: N802 - required by BaseHTTPRequestHandler
        import time as _time
        self._req_t0 = _time.perf_counter()
        if not self._is_local_request():
            return

        parsed = urlsplit(self.path)
        path = unquote(parsed.path)
        params = parse_qs(parsed.query)

        try:
            if path.startswith("/api/tracker") and self._handle_tracker_get(path, params):
                return

            if path == "/api/config":
                with db_session() as conn:
                    self._send_json(
                        200,
                        {
                            "app_version": config.get_app_version(),
                            "library_root": get_setting(conn, "library_root"),
                            "muted": get_setting(conn, "muted", "true") == "true",
                            "playback_rate": float(get_setting(conn, "playback_rate", "1")),
                            "auto_advance": get_setting(conn, "auto_advance", "false") == "true",
                            "rename_on_next": get_setting(conn, "rename_on_next", "false") == "true",
                            "rename_move_enabled": get_setting(conn, "rename_move_enabled", "false") == "true",
                            "rename_move_dir": get_setting(conn, "rename_move_dir", ""),
                            "metadata_write_mode": get_setting(conn, "metadata_write_mode", "off"),
                            "metadata_preserve_mtime": get_setting(conn, "metadata_preserve_mtime", "true") == "true",
                            "local_metadata_tools": detect_local_metadata_tools(),
                            "video_fingerprint_tools": detect_video_fingerprint_tools(),
                            "face_engine": detect_face_engine_capabilities(),
                            "tag_sort_by": get_setting(conn, "tag_sort_by", "name"),
                            "tag_sort_dir": get_setting(conn, "tag_sort_dir", "asc"),
                            "nav_state": json.loads(get_setting(conn, "nav_state_json", "{}") or "{}"),
                            "active_username": get_active_username(conn),
                            "db_imported_from": get_setting(conn, "db_imported_from", ""),
                            "active_catalog_id": get_setting(conn, "active_catalog_id", "all"),
                            "queue_sort_by": get_setting(conn, "queue_sort_by", "path"),
                            "queue_sort_dir": get_setting(conn, "queue_sort_dir", "asc"),
                            "default_queue_filter": get_setting(conn, "default_queue_filter", "untagged"),
                            "library_page_size": int(get_setting(conn, "library_page_size", "80") or 80),
                            "studio_rail_collapsed": get_setting(conn, "studio_rail_collapsed", "false") == "true",
                            "visual_theme": get_setting(conn, "visual_theme", "obsidian_studio") or "obsidian_studio",
                            "collapse_relationship_tags": get_setting(conn, "collapse_relationship_tags", "false") == "true",
                            **get_thumbnail_config(conn),
                            "dup_mode": get_setting(conn, "dup_mode", "exact") or "exact",
                            **get_video_dedup_config(conn),
                            **get_face_matching_config(conn),
                            "thumbnail_max_bytes_per_file": config.THUMBNAIL_MAX_BYTES_PER_FILE,
                        },
                    )
                return

            if path == "/api/users":
                with db_session() as conn:
                    self._send_json(200, list_users(conn))
                return

            if path == "/api/users/generate-name":
                with db_session() as conn:
                    self._send_json(200, {"suggestions": generate_folklore_usernames(conn, count=6)})
                return

            if path == "/api/user-history/summary":
                uname = params.get("username", [""])[0].strip()
                with db_session() as conn:
                    self._send_json(200, get_user_history_summary(conn, username=uname or None))
                return

            if path == "/api/user-history":
                uname = params.get("username", [""])[0].strip()
                cat = params.get("category", [""])[0].strip()
                q_txt = params.get("q", [""])[0].strip()
                lim = int(params.get("limit", ["150"])[0])
                with db_session() as conn:
                    events = query_user_history(
                        conn, username=uname, category=cat, search_q=q_txt, limit=lim
                    )
                    self._send_json(200, {"events": events, "count": len(events)})
                return

            if path == "/api/diagnostics/startup":
                self._send_json(200, get_startup_diagnostics())
                return

            if path == "/api/molt/candidates":
                extra_dir = params.get("search_dir", [""])[0].strip()
                self._send_json(200, discover_version_targets(extra_search_dir=extra_dir))
                return

            if path == "/api/molt/old-versions":
                extra_dir = params.get("search_dir", [""])[0].strip()
                self._send_json(200, discover_old_version_data_sources(extra_search_dir=extra_dir))
                return

            if path == "/api/environment":
                with db_session() as conn:
                    env_payload = get_environment_status(conn)
                self._send_json(200, env_payload)
                return

            if path == "/api/db/import-status":
                with db_session() as conn:
                    self._send_json(200, get_db_import_status(conn))
                return

            if path == "/api/catalogs":
                with db_session() as conn:
                    self._send_json(200, list_catalogs(conn))
                return

            if path == "/api/thumbnails/candidates":
                scope = params.get("scope", ["missing"])[0].strip().lower()
                cat_id = parse_catalog_id_param(params.get("catalog_id", [""])[0])
                tag_raw = params.get("tag", [""])[0].strip()
                tag_id = int(tag_raw) if tag_raw.isdigit() else None
                inc_desc = params.get("include_descendants", ["1"])[0].lower() in {"1", "true", "yes"}
                m_type = params.get("media_type", ["video"])[0].strip().lower()
                ext = params.get("extension", [""])[0].strip().lower()
                fav_only = params.get("favorite", [""])[0].lower() in {"1", "true", "yes"}
                q_txt = params.get("q", [""])[0].strip()
                skip_man = params.get("skip_manual", ["1"])[0].lower() in {"1", "true", "yes"}
                with db_session() as conn:
                    res = query_thumbnail_candidates(
                        conn,
                        scope=scope,
                        catalog_id=cat_id,
                        tag_id=tag_id,
                        include_descendants=inc_desc,
                        media_type=m_type,
                        extension=ext,
                        favorites_only=fav_only,
                        search_q=q_txt,
                        skip_manual=skip_man,
                    )
                self._send_json(200, res)
                return

            if path == "/api/filter-presets":
                with db_session() as conn:
                    self._send_json(200, {"presets": list_filter_presets(conn)})
                return

            if path == "/api/exports":
                self._send_json(200, {"exports": list_local_exports()})
                return

            if path == "/api/stats":
                cat_id = parse_catalog_id_param(params.get("catalog_id", [""])[0])
                with db_session() as conn:
                    self._send_json(200, get_stats(conn, catalog_id=cat_id))
                return

            if path == "/api/relationships":
                with db_session() as conn:
                    rel_payload = list_relationships_data(conn)
                self._send_json(200, rel_payload)
                return

            if path == "/api/tags":
                with db_session() as conn:
                    tag_map = load_tag_map(conn)
                    self._send_json(200, {"tags": enrich_tags_for_api(tag_map)})
                return

            if path == "/api/reactions":
                # Summarize active reactions across the local catalog so the
                # emoji picker can highlight previously used emojis (F-02).
                with db_session() as conn:
                    emoji_rows = conn.execute(
                        """SELECT mr.emoji,
                                  COUNT(DISTINCT mr.media_id) AS media_count,
                                  COALESCE(SUM(mr.count), 0) AS total_count
                           FROM media_reactions mr
                           JOIN media m ON m.id = mr.media_id
                           WHERE m.missing = 0 AND m.recycled = 0 AND mr.count > 0
                           GROUP BY mr.emoji
                           ORDER BY total_count DESC, mr.emoji ASC"""
                    ).fetchall()
                    heart_row = conn.execute(
                        """SELECT COUNT(*) AS media_count,
                                  COALESCE(SUM(heart_count), 0) AS total_count
                           FROM media WHERE missing = 0 AND recycled = 0 AND heart_count > 0"""
                    ).fetchone()
                    self._send_json(
                        200,
                        {
                            "emojis": [
                                {
                                    "emoji": r["emoji"],
                                    "media_count": int(r["media_count"]),
                                    "total_count": int(r["total_count"]),
                                }
                                for r in emoji_rows
                            ],
                            "heart_media_count": int(heart_row["media_count"] or 0),
                            "heart_total_count": int(heart_row["total_count"] or 0),
                        },
                    )
                return

            if path == "/api/history":
                with db_session() as conn:
                    self._send_json(200, get_history_state(conn))
                return

            if path == "/api/scan/status":
                with SCAN_LOCK:
                    state = dict(SCAN_STATE)
                self._send_json(200, state)
                return

            if path == "/api/extensions":
                media_type = params.get("media_type", [""])[0].lower()
                cat_id = parse_catalog_id_param(params.get("catalog_id", [""])[0])
                cat_sql, cat_args = build_catalog_filter_sql(cat_id, table_alias="")
                with db_session() as conn:
                    if media_type in {"image", "video"}:
                        rows = conn.execute(
                            f"""SELECT extension, COUNT(*) AS media_count
                                FROM media WHERE missing = 0 AND recycled = 0 AND media_type = ?{cat_sql}
                                GROUP BY extension ORDER BY extension COLLATE NOCASE""",
                            [media_type, *cat_args],
                        ).fetchall()
                    else:
                        rows = conn.execute(
                            f"""SELECT extension, COUNT(*) AS media_count
                                FROM media WHERE missing = 0 AND recycled = 0{cat_sql}
                                GROUP BY extension ORDER BY extension COLLATE NOCASE""",
                            cat_args,
                        ).fetchall()
                    self._send_json(200, {"extensions": [dict(row) for row in rows]})
                return

            if path == "/api/people":
                cat_id = parse_catalog_id_param(params.get("catalog_id", [""])[0])
                ms_raw = params.get("min_similarity", [""])[0].strip()
                ms_val = float(ms_raw) if ms_raw else None
                with db_session() as conn:
                    payload = list_people(conn, catalog_id=cat_id, min_similarity=ms_val)
                self._send_json(200, payload)
                return

            if path == "/api/people/suggestions":
                cat_id = parse_catalog_id_param(params.get("catalog_id", [""])[0])
                pid_raw = params.get("person_id", [""])[0].strip()
                pid_val = int(pid_raw) if pid_raw.isdigit() else None
                ms_raw = params.get("min_similarity", [""])[0].strip()
                ms_val = float(ms_raw) if ms_raw else None
                lim_raw = params.get("limit", ["120"])[0].strip()
                lim_val = int(lim_raw) if lim_raw.isdigit() else 120
                with db_session() as conn:
                    payload = query_face_match_suggestions(
                        conn,
                        person_id=pid_val,
                        min_similarity=ms_val,
                        catalog_id=cat_id,
                        limit=lim_val,
                    )
                self._send_json(200, payload)
                return

            person_sug_id = self._read_path_id(path, "/api/people/", "/suggestions")
            if person_sug_id is not None:
                cat_id = parse_catalog_id_param(params.get("catalog_id", [""])[0])
                ms_raw = params.get("min_similarity", [""])[0].strip()
                ms_val = float(ms_raw) if ms_raw else None
                lim_raw = params.get("limit", ["120"])[0].strip()
                lim_val = int(lim_raw) if lim_raw.isdigit() else 120
                with db_session() as conn:
                    payload = query_face_match_suggestions(
                        conn,
                        person_id=person_sug_id,
                        min_similarity=ms_val,
                        catalog_id=cat_id,
                        limit=lim_val,
                    )
                self._send_json(200, payload)
                return

            if path == "/api/people/unnamed-clusters":
                cat_id = parse_catalog_id_param(params.get("catalog_id", [""])[0])
                ms_raw = params.get("min_similarity", [""])[0].strip()
                ms_val = float(ms_raw) if ms_raw else None
                mcs_raw = params.get("min_cluster_size", ["2"])[0].strip()
                mcs_val = int(mcs_raw) if mcs_raw.isdigit() else 2
                lim_raw = params.get("limit", ["60"])[0].strip()
                lim_val = int(lim_raw) if lim_raw.isdigit() else 60
                with db_session() as conn:
                    payload = query_unnamed_face_clusters(
                        conn,
                        min_similarity=ms_val,
                        catalog_id=cat_id,
                        min_cluster_size=mcs_val,
                        limit=lim_val,
                    )
                self._send_json(200, payload)
                return

            if path == "/api/people/decisions":
                pid_raw = params.get("person_id", [""])[0].strip()
                pid_val = int(pid_raw) if pid_raw.isdigit() else None
                with db_session() as conn:
                    decs = list_rejected_face_decisions(conn, person_id=pid_val)
                self._send_json(200, {"decisions": decs, "count": len(decs)})
                return

            if path == "/api/people/face-index":
                cat_id = parse_catalog_id_param(params.get("catalog_id", [""])[0])
                inc_cand = params.get("include_candidates", ["0"])[0].lower() in {"1", "true", "yes"}
                with db_session() as conn:
                    status_payload = get_face_index_status(
                        conn, catalog_id=cat_id, include_candidates=inc_cand
                    )
                self._send_json(200, status_payload)
                return

            if path == "/api/duplicates/video-index":
                cat_id = parse_catalog_id_param(params.get("catalog_id", [""])[0])
                inc_cand = params.get("include_candidates", ["0"])[0].lower() in {"1", "true", "yes"}
                with db_session() as conn:
                    status_payload = get_video_index_status(
                        conn, catalog_id=cat_id, include_candidates=inc_cand
                    )
                self._send_json(200, status_payload)
                return

            media_id = self._read_path_id(path, "/api/media/", "/video-signature-plan")
            if media_id is not None:
                dur_raw = params.get("duration_sec", [""])[0].strip()
                dur_val = float(dur_raw) if dur_raw else None
                with db_session() as conn:
                    plan = build_client_signature_plan(conn, media_id, duration_sec=dur_val)
                self._send_json(200, plan)
                return

            if path == "/api/duplicates/decisions":
                with db_session() as conn:
                    decisions = list_dismissed_duplicate_pairs(conn)
                self._send_json(200, {"decisions": decisions, "count": len(decisions)})
                return

            if path == "/api/duplicates":
                # Features F-16 & F-55: Find duplicate files locally by exact SHA-256,
                # shared original_filename, or multi-signal perceptual_video similarity.
                dup_mode = params.get("mode", ["exact"])[0].strip().lower()
                dup_type = params.get("media_type", [""])[0].strip().lower()
                dup_q = params.get("q", [""])[0].strip()
                cat_id = parse_catalog_id_param(params.get("catalog_id", [""])[0])
                with db_session() as conn:
                    vcfg = get_video_dedup_config(conn)
                    min_sim_raw = params.get("min_similarity", [""])[0].strip()
                    if min_sim_raw:
                        try:
                            min_sim = float(min_sim_raw)
                        except ValueError:
                            min_sim = float(vcfg["dup_video_min_similarity"])
                    else:
                        min_sim = float(vcfg["dup_video_min_similarity"])

                    if "include_subclips" in params:
                        inc_sub = params.get("include_subclips", ["1"])[0].strip().lower() not in {"0", "false", "no"}
                    else:
                        inc_sub = bool(vcfg["dup_video_subclip_enabled"])

                    k_pref = params.get("keeper_pref", [vcfg["dup_video_keeper_pref"]])[0].strip().lower()
                    report = find_duplicate_groups(
                        conn,
                        mode=dup_mode,
                        media_type=dup_type,
                        search_q=dup_q,
                        catalog_id=cat_id,
                        min_similarity=min_sim,
                        include_subclips=inc_sub,
                        keeper_pref=k_pref,
                    )
                self._send_json(200, report)
                return

            if path == "/api/recycle-bin":
                # Feature F-13 (US-13.2 & US-13.3): List items currently held in the
                # local Recycle Bin. Items remain here indefinitely until restored or
                # manually emptied by the user.
                q_text = params.get("q", [""])[0].strip()
                cat_id = parse_catalog_id_param(params.get("catalog_id", [""])[0])
                cat_sql, cat_args = build_catalog_filter_sql(cat_id, table_alias="m")
                where_r = f" FROM media m WHERE m.recycled = 1{cat_sql}"
                r_args: list[Any] = [*cat_args]
                if q_text:
                    esc = escape_like_literal(q_text)
                    where_r += (
                        " AND (m.filename LIKE ? ESCAPE '\\' "
                        "OR m.original_filename LIKE ? ESCAPE '\\' "
                        "OR m.display_name LIKE ? ESCAPE '\\' "
                        "OR m.recycled_from_path LIKE ? ESCAPE '\\')"
                    )
                    r_args.extend([f"%{esc}%"] * 4)

                with db_session() as conn:
                    rows = conn.execute(
                        "SELECT m.*" + where_r + " ORDER BY m.recycled_at DESC, m.id DESC",
                        r_args,
                    ).fetchall()
                    total_bytes_row = conn.execute(
                        "SELECT COUNT(*) AS n, COALESCE(SUM(size_bytes), 0) AS total_bytes "
                        "FROM media WHERE recycled = 1"
                    ).fetchone()
                    mids = [int(r["id"]) for r in rows]
                    tags_by_mid = load_tags_for_media_ids(conn, mids)
                    reactions_by_mid = load_reactions_for_media_ids(conn, mids)
                    storyboards_by_mid = load_storyboards_for_media_ids(conn, mids)

                    items = [
                        {
                            "id": int(row["id"]),
                            "filename": row["filename"],
                            "original_filename": row["original_filename"] or row["filename"],
                            "display_name": row["display_name"] or row["filename"],
                            "is_favorite": bool(row["is_favorite"]),
                            "heart_count": int(row["heart_count"] or 0),
                            "reactions": reactions_by_mid.get(int(row["id"]), []),
                            "tags": tags_by_mid.get(int(row["id"]), []),
                            "media_type": row["media_type"],
                            "extension": row["extension"],
                            "size_bytes": row["size_bytes"],
                            "recycled_at": row["recycled_at"],
                            "recycled_from_path": row["recycled_from_path"],
                            "storyboard_frames": storyboards_by_mid.get(int(row["id"]), []),
                            **format_thumbnail_fields(row),
                        }
                        for row in rows
                    ]
                    self._send_json(
                        200,
                        {
                            "items": items,
                            "count": len(items),
                            "total_recycled_count": int(total_bytes_row["n"] or 0),
                            "total_recycled_bytes": int(total_bytes_row["total_bytes"] or 0),
                        },
                    )
                return

            if path == "/api/weaver/graph":
                raw_focus = params.get("focus_tag_ids", [""])[0].strip()
                focus_ids: list[int] = []
                if raw_focus:
                    for tok in raw_focus.split(","):
                        tok_s = tok.strip()
                        if tok_s.isdigit() and int(tok_s) > 0:
                            focus_ids.append(int(tok_s))

                raw_pivot = params.get("pivot_media_id", [""])[0].strip()
                pivot_mid = int(raw_pivot) if raw_pivot.isdigit() and int(raw_pivot) > 0 else None
                inc_desc = params.get("include_descendants", ["1"])[0].strip().lower() not in {"0", "false", "no"}
                inc_canopy_m = params.get("include_canopy_media", ["1"])[0].strip().lower() not in {"0", "false", "no"}
                try:
                    min_shared = int(params.get("min_shared_tags", ["1"])[0])
                except (TypeError, ValueError):
                    min_shared = 1
                try:
                    max_m = int(params.get("max_media", ["36"])[0])
                except (TypeError, ValueError):
                    max_m = 36
                mtype = params.get("media_type", [""])[0].strip().lower()
                sq = params.get("q", [""])[0].strip()
                cat_id = parse_catalog_id_param(params.get("catalog_id", [""])[0])

                with db_session() as conn:
                    graph_payload = query_anansi_weaver_graph(
                        conn,
                        focus_tag_ids=focus_ids,
                        pivot_media_id=pivot_mid,
                        include_descendants=inc_desc,
                        include_canopy_media=inc_canopy_m,
                        min_shared_tags=min_shared,
                        max_media=max_m,
                        media_type=mtype,
                        search_q=sq,
                        catalog_id=cat_id,
                    )
                self._send_json(200, graph_payload)
                return

            if path == "/api/collections":
                # Feature F-06 (US-6.1 & US-6.2): Organize media library by Collection
                # tags, rendering direct child tags of each Collection tag as Sections.
                with db_session() as conn:
                    tag_map = load_tag_map(conn)
                    enriched_by_id = {t["id"]: t for t in enrich_tags_for_api(tag_map)}
                    collection_tags = [t for t in enriched_by_id.values() if t["is_collection"]]

                    relevant_tids: set[int] = set()
                    for ctag in collection_tags:
                        relevant_tids.add(ctag["id"])
                        relevant_tids.update(ctag["descendant_ids"])

                    tag_to_mids: dict[int, set[int]] = {}
                    media_by_id: dict[int, dict[str, Any]] = {}

                    if relevant_tids:
                        ph = ",".join("?" for _ in relevant_tids)
                        cat_id = parse_catalog_id_param(params.get("catalog_id", [""])[0])
                        cat_sql, cat_args = build_catalog_filter_sql(cat_id, table_alias="m")
                        mt_rows = conn.execute(
                            f"""SELECT mt.tag_id, mt.media_id
                                FROM media_tags mt
                                JOIN media m ON m.id = mt.media_id
                                WHERE m.missing = 0 AND m.recycled = 0{cat_sql} AND mt.tag_id IN ({ph})""",
                            [*cat_args, *list(relevant_tids)],
                        ).fetchall()
                        all_mids_set: set[int] = set()
                        for r in mt_rows:
                            tid = int(r["tag_id"])
                            mid = int(r["media_id"])
                            tag_to_mids.setdefault(tid, set()).add(mid)
                            all_mids_set.add(mid)

                        if all_mids_set:
                            all_mids = sorted(all_mids_set)
                            mph = ",".join("?" for _ in all_mids)
                            m_rows = conn.execute(
                                f"""SELECT m.*, COALESCE(c.name, '') AS catalog_name
                                    FROM media m
                                    LEFT JOIN catalogs c ON c.id = m.catalog_id
                                    WHERE m.id IN ({mph})
                                    ORDER BY m.path COLLATE NOCASE""",
                                all_mids,
                            ).fetchall()
                            tags_by_mid = load_tags_for_media_ids(conn, all_mids)
                            reactions_by_mid = load_reactions_for_media_ids(conn, all_mids)
                            comment_counts_by_mid = load_comment_counts_for_media_ids(conn, all_mids)
                            storyboards_by_mid = load_storyboards_for_media_ids(conn, all_mids)
                            people_by_mid = load_confirmed_people_for_media_ids(conn, all_mids)
                            for mrow in m_rows:
                                mid = int(mrow["id"])
                                orig_fn = mrow["original_filename"] or mrow["filename"]
                                media_by_id[mid] = {
                                    "id": mid,
                                    "filename": mrow["filename"],
                                    "original_filename": orig_fn,
                                    "display_name": mrow["display_name"] or mrow["filename"],
                                    "is_renamed": orig_fn != mrow["filename"],
                                    "heart_count": int(mrow["heart_count"] or 0),
                                    "is_favorite": bool(mrow["is_favorite"]),
                                    "reactions": reactions_by_mid.get(mid, []),
                                    "comment_count": comment_counts_by_mid.get(mid, 0),
                                    "people": people_by_mid.get(mid, []),
                                    "tags": tags_by_mid.get(mid, []),
                                    "media_type": mrow["media_type"],
                                    "extension": mrow["extension"],
                                    "size_bytes": mrow["size_bytes"],
                                    "path": mrow["path"],
                                    "catalog_id": mrow["catalog_id"],
                                    "catalog_name": mrow["catalog_name"] or "",
                                    "storyboard_frames": storyboards_by_mid.get(mid, []),
                                    **format_media_details_fields(mrow),
                                    **format_thumbnail_fields(mrow),
                                }

                    collections_out: list[dict[str, Any]] = []
                    for ctag in collection_tags:
                        cid = ctag["id"]
                        direct_children = [
                            t for t in enriched_by_id.values() if t["parent_id"] == cid
                        ]
                        col_mids: set[int] = set(tag_to_mids.get(cid, set()))
                        for did in ctag["descendant_ids"]:
                            col_mids.update(tag_to_mids.get(did, set()))

                        sectioned_mids: set[int] = set()
                        sections: list[dict[str, Any]] = []
                        for child in direct_children:
                            subtree_tids = [child["id"], *child["descendant_ids"]]
                            sec_mids: set[int] = set()
                            for stid in subtree_tids:
                                sec_mids.update(tag_to_mids.get(stid, set()))
                            sectioned_mids.update(sec_mids)
                            sec_items = [
                                media_by_id[mid]
                                for mid in sorted(sec_mids, key=lambda x: media_by_id[x]["path"].lower())
                                if mid in media_by_id
                            ]
                            sub_tags = [
                                enriched_by_id[sid]
                                for sid in child["descendant_ids"]
                                if sid in enriched_by_id
                            ]
                            sections.append(
                                {
                                    "tag": child,
                                    "sub_tags": sub_tags,
                                    "media_count": len(sec_items),
                                    "items": sec_items,
                                }
                            )

                        direct_only_mids = col_mids - sectioned_mids
                        unsectioned_items = [
                            media_by_id[mid]
                            for mid in sorted(direct_only_mids, key=lambda x: media_by_id[x]["path"].lower())
                            if mid in media_by_id
                        ]
                        all_items = [
                            media_by_id[mid]
                            for mid in sorted(col_mids, key=lambda x: media_by_id[x]["path"].lower())
                            if mid in media_by_id
                        ]
                        cover_item = next(
                            (
                                it
                                for it in all_items
                                if it["media_type"] == "image" or it["has_thumbnail"]
                            ),
                            all_items[0] if all_items else None,
                        )
                        collections_out.append(
                            {
                                "tag": ctag,
                                "total_media_count": len(all_items),
                                "section_count": len(sections),
                                "cover_item": cover_item,
                                "sections": sections,
                                "unsectioned_items": unsectioned_items,
                                "all_items": all_items,
                            }
                        )
                    self._send_json(200, {"collections": collections_out})
                return

            if path == "/api/renames/pending":
                # Pending Rename Tab query (US-4.5.1 & US-4.5.2):
                #   - scope="unrenamed" (default): tagged files that have never been renamed.
                #   - scope="out_of_sync": tagged files whose filename differs from current tag formula.
                #   - scope="all_tagged": all active tagged files.
                scope = params.get("scope", ["unrenamed"])[0].lower()
                tag_text = params.get("tag", [""])[0]
                media_type = params.get("media_type", [""])[0].lower()
                extension = params.get("extension", [""])[0].lower().strip()
                orig_op = params.get("orig_op", ["contains"])[0]
                orig_q = params.get("orig_q", [""])[0].strip()

                cat_id = parse_catalog_id_param(params.get("catalog_id", [""])[0])
                cat_sql, cat_args = build_catalog_filter_sql(cat_id, table_alias="m")
                where_sql = (
                    f" FROM media m WHERE m.missing = 0 AND m.recycled = 0{cat_sql} "
                    "AND EXISTS (SELECT 1 FROM media_tags mt WHERE mt.media_id = m.id)"
                )
                args: list[Any] = [*cat_args]
                if scope == "unrenamed":
                    where_sql += (
                        " AND m.filename = m.original_filename "
                        "AND NOT EXISTS (SELECT 1 FROM file_rename_history rh WHERE rh.media_id = m.id)"
                    )
                elif scope in {"force_out_of_sync", "out_of_sync", "all_renamed"}:
                    where_sql += (
                        " AND (m.filename != m.original_filename "
                        "OR EXISTS (SELECT 1 FROM file_rename_history rh WHERE rh.media_id = m.id))"
                    )

                if tag_text.isdigit():
                    where_sql += (
                        " AND EXISTS (SELECT 1 FROM media_tags mt "
                        "WHERE mt.media_id = m.id AND mt.tag_id = ?)"
                    )
                    args.append(int(tag_text))

                if media_type in {"image", "video"}:
                    where_sql += " AND m.media_type = ?"
                    args.append(media_type)

                if extension:
                    if not extension.startswith("."):
                        extension = "." + extension
                    if not re.fullmatch(r"\.[a-z0-9]{1,12}", extension):
                        self._send_json(400, {"error": "Invalid file extension filter."})
                        return
                    where_sql += " AND m.extension = ?"
                    args.append(extension)

                if orig_q:
                    c_sql, c_args = build_original_filename_filter_sql(orig_op, orig_q)
                    where_sql += c_sql
                    args.extend(c_args)

                with db_session() as conn:
                    rows = conn.execute(
                        "SELECT m.*" + where_sql + " ORDER BY m.path COLLATE NOCASE LIMIT 5000",
                        args,
                    ).fetchall()
                    mids = [int(r["id"]) for r in rows]
                    tag_map = load_tag_map(conn)
                    tags_by_mid = load_tags_for_media_ids(conn, mids)
                    ids_by_mid = load_assigned_tag_ids_by_media(conn, mids)
                    storyboards_by_mid = load_storyboards_for_media_ids(conn, mids)

                    items: list[dict[str, Any]] = []
                    for row in rows:
                        mid = int(row["id"])
                        plan = compute_media_rename_plan(
                            conn, row, tag_map, applied_ids=ids_by_mid.get(mid, set())
                        )
                        if scope in {"out_of_sync", "force_out_of_sync"} and plan["already_matches"]:
                            continue
                        items.append(
                            {
                                "id": mid,
                                "filename": row["filename"],
                                "original_filename": row["original_filename"] or row["filename"],
                                "original_path": row["original_path"] or row["path"],
                                "display_name": row["display_name"] or row["filename"],
                                "media_type": row["media_type"],
                                "extension": row["extension"],
                                "size_bytes": row["size_bytes"],
                                "path": row["path"],
                                "tags": tags_by_mid.get(mid, []),
                                "rename_plan": plan,
                                "storyboard_frames": storyboards_by_mid.get(mid, []),
                                **format_thumbnail_fields(row),
                            }
                        )
                    self._send_json(
                        200,
                        {"items": items, "count": len(items), "scope": scope},
                    )
                return

            if path == "/api/renames/history":
                limit = min(max(int(params.get("limit", ["250"])[0]), 1), 1000)
                q_text = params.get("q", [""])[0].strip()
                where_h = " WHERE 1=1"
                h_args: list[Any] = []
                if q_text:
                    esc = escape_like_literal(q_text)
                    where_h += (
                        " AND (rh.old_filename LIKE ? ESCAPE '\\' "
                        "OR rh.new_filename LIKE ? ESCAPE '\\' "
                        "OR m.original_filename LIKE ? ESCAPE '\\')"
                    )
                    h_args.extend([f"%{esc}%"] * 3)
                with db_session() as conn:
                    rows = conn.execute(
                        """SELECT rh.*, m.filename AS current_filename,
                                  m.original_filename, m.media_type, m.missing
                           FROM file_rename_history rh
                           JOIN media m ON m.id = rh.media_id"""
                        + where_h
                        + " ORDER BY rh.id DESC LIMIT ?",
                        [*h_args, limit],
                    ).fetchall()
                    self._send_json(200, {"history": [dict(r) for r in rows]})
                return

            if path == "/api/media/related":
                raw_tids = params.get("tag_ids", [""])[0].strip()
                tids = [int(x) for x in raw_tids.split(",") if x.strip().isdigit()]
                excl_raw = params.get("exclude_id", [""])[0].strip()
                excl_id = int(excl_raw) if excl_raw.isdigit() else None
                mmode = params.get("match_mode", ["all_or_some"])[0].strip().lower()
                cat_id = parse_catalog_id_param(params.get("catalog_id", [""])[0])
                lim_raw = params.get("limit", ["24"])[0].strip()
                lim_val = int(lim_raw) if lim_raw.isdigit() else 24
                with db_session() as conn:
                    res = query_related_media_by_tags(
                        conn,
                        tag_ids=tids,
                        exclude_media_id=excl_id,
                        match_mode=mmode,
                        catalog_id=cat_id,
                        limit=lim_val,
                    )
                self._send_json(200, res)
                return

            if path == "/api/media":
                filter_mode = params.get("filter", ["all"])[0]
                search_text = params.get("q", [""])[0].strip()
                tag_text = params.get("tag", [""])[0]
                media_type = params.get("media_type", [""])[0].lower()
                extension = params.get("extension", [""])[0].lower().strip()
                focus_text = params.get("focus", [""])[0]

                cat_id = parse_catalog_id_param(params.get("catalog_id", [""])[0])
                cat_sql, cat_args = build_catalog_filter_sql(cat_id, table_alias="m")
                where_sql = (
                    " FROM media m LEFT JOIN catalogs c ON c.id = m.catalog_id "
                    f"WHERE m.missing = 0 AND m.recycled = 0{cat_sql}"
                )
                args: list[Any] = [*cat_args]
                favorite_only = params.get("favorite", [""])[0].lower() in {"1", "true", "yes"}

                if filter_mode == "untagged":
                    where_sql += " AND NOT EXISTS (SELECT 1 FROM media_tags mt WHERE mt.media_id = m.id)"
                elif filter_mode == "tagged":
                    where_sql += " AND EXISTS (SELECT 1 FROM media_tags mt WHERE mt.media_id = m.id)"
                elif filter_mode == "favorites":
                    where_sql += " AND m.is_favorite = 1"

                if favorite_only and filter_mode != "favorites":
                    where_sql += " AND m.is_favorite = 1"

                if tag_text.isdigit():
                    tid_f = int(tag_text)
                    where_sql += (
                        " AND EXISTS (SELECT 1 FROM media_tags mt "
                        "LEFT JOIN tags ct ON ct.id = mt.tag_id "
                        "LEFT JOIN tags pt ON pt.id = ? "
                        "WHERE mt.media_id = m.id "
                        "AND (mt.tag_id = ? OR (COALESCE(pt.is_system, 0) = 1 AND ct.parent_id = ?)))"
                    )
                    args.extend([tid_f, tid_f, tid_f])

                person_text = (params.get("person_id", [""])[0] or params.get("person", [""])[0]).strip()
                if person_text.isdigit():
                    where_sql += " AND EXISTS (SELECT 1 FROM media_faces mf WHERE mf.media_id = m.id AND mf.person_id = ? AND mf.assignment_state = 'confirmed')"
                    args.append(int(person_text))

                if media_type in {"image", "video"}:
                    where_sql += " AND m.media_type = ?"
                    args.append(media_type)

                if extension:
                    # Extensions are catalog values, but normalize and validate
                    # the query to prevent arbitrary wildcard filtering.
                    if not extension.startswith("."):
                        extension = "." + extension
                    if not re.fullmatch(r"\.[a-z0-9]{1,12}", extension):
                        self._send_json(400, {"error": "Invalid file extension filter."})
                        return
                    where_sql += " AND m.extension = ?"
                    args.append(extension)

                reaction_filter = params.get("reaction", [""])[0].strip()
                if reaction_filter == "heart":
                    where_sql += " AND m.heart_count > 0"
                elif reaction_filter.startswith("emoji:"):
                    where_sql += (
                        " AND EXISTS (SELECT 1 FROM media_reactions mr "
                        "WHERE mr.media_id = m.id AND mr.emoji = ? AND mr.count > 0)"
                    )
                    args.append(reaction_filter[len("emoji:"):])

                if search_text:
                    escaped = search_text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
                    where_sql += (
                        " AND (m.filename LIKE ? ESCAPE '\\' "
                        "OR m.original_filename LIKE ? ESCAPE '\\' "
                        "OR m.display_name LIKE ? ESCAPE '\\' "
                        "OR m.path LIKE ? ESCAPE '\\' "
                        "OR m.parent_folder LIKE ? ESCAPE '\\' "
                        "OR m.notes LIKE ? ESCAPE '\\' "
                        "OR m.creator_credit LIKE ? ESCAPE '\\' "
                        "OR m.source_origin LIKE ? ESCAPE '\\' "
                        "OR m.recorded_date LIKE ? ESCAPE '\\' "
                        "OR m.location_label LIKE ? ESCAPE '\\' "
                        "OR m.custom_details_json LIKE ? ESCAPE '\\' "
                        "OR COALESCE(c.name, '') LIKE ? ESCAPE '\\' "
                        "OR COALESCE(c.description, '') LIKE ? ESCAPE '\\' "
                        "OR EXISTS (SELECT 1 FROM media_comments mc WHERE mc.media_id = m.id AND (mc.comment_text LIKE ? ESCAPE '\\' OR mc.username LIKE ? ESCAPE '\\')))"
                    )
                    args.extend([f"%{escaped}%"] * 15)

                # The Library uses bounded pagination to keep a large grid
                # responsive. The Assign Tags queue intentionally remains a
                # complete ordered result (up to the documented 100,000 cap).
                paginated = "limit" in params or "offset" in params
                queue_lite = params.get("queue_lite", ["0"])[0].strip().lower() in {"1", "true", "yes"}
                limit = min(max(int(params.get("limit", ["100"])[0]), 1), 250) if paginated else 100000
                offset = max(int(params.get("offset", ["0"])[0]), 0) if paginated else 0
                focus_id = int(focus_text) if focus_text.isdigit() else None

                sort_by = params.get("sort_by", ["path"])[0].strip().lower()
                sort_dir_raw = params.get("sort_dir", ["asc"])[0].strip().lower()
                dir_sql = "DESC" if sort_dir_raw == "desc" else "ASC"
                shuffle_seed_raw = params.get("shuffle_seed", ["1"])[0].strip()
                shuffle_seed = int(shuffle_seed_raw) if shuffle_seed_raw.lstrip("-").isdigit() else 1

                sort_expr_map = {
                    "create_date": f"m.ctime_ns {dir_sql}, m.filename COLLATE NOCASE ASC",
                    "filename": f"m.filename COLLATE NOCASE {dir_sql}, m.path COLLATE NOCASE ASC",
                    "location": f"m.directory_path COLLATE NOCASE {dir_sql}, m.filename COLLATE NOCASE ASC",
                    "path": f"m.path COLLATE NOCASE {dir_sql}",
                    "parent_folder": f"m.parent_folder COLLATE NOCASE {dir_sql}, m.filename COLLATE NOCASE ASC",
                    "modified_date": f"m.mtime_ns {dir_sql}, m.filename COLLATE NOCASE ASC",
                    "size": f"m.size_bytes {dir_sql}, m.filename COLLATE NOCASE ASC",
                    "original_filename": f"m.original_filename COLLATE NOCASE {dir_sql}, m.path COLLATE NOCASE ASC",
                    "first_seen": f"m.first_seen_at {dir_sql}, m.id {dir_sql}",
                    "reactions": (
                        f"(m.heart_count + COALESCE((SELECT SUM(mr.count) FROM media_reactions mr "
                        f"WHERE mr.media_id = m.id), 0)) {dir_sql}, m.filename COLLATE NOCASE ASC"
                    ),
                    "random": f"(((m.id * 1103515245 + {shuffle_seed}) & 2147483647)) {dir_sql}",
                }
                chosen_sort_sql = sort_expr_map.get(sort_by, f"m.path COLLATE NOCASE {dir_sql}")
                order_args: list[Any] = []
                if focus_id is not None:
                    order_sql = f" ORDER BY CASE WHEN m.id = ? THEN 0 ELSE 1 END, {chosen_sort_sql}"
                    order_args.append(focus_id)
                else:
                    order_sql = f" ORDER BY {chosen_sort_sql}"

                with db_session() as conn:
                    total_count = conn.execute(
                        "SELECT COUNT(*) AS n" + where_sql, args
                    ).fetchone()["n"]
                    rows = conn.execute(
                        "SELECT m.id, m.catalog_id, COALESCE(c.name, '') AS catalog_name, "
                        "m.filename, m.original_filename, m.display_name, "
                        "m.is_favorite, m.heart_count, m.path, m.directory_path, m.parent_folder, "
                        "m.media_type, m.extension, m.size_bytes, m.mtime_ns, m.ctime_ns, "
                        "m.thumbnail_file, m.thumbnail_frame_sec, m.thumbnail_is_manual, "
                        "m.thumbnail_width, m.thumbnail_height, m.thumbnail_updated_at, "
                        "m.notes, m.creator_credit, m.source_origin, m.recorded_date, m.location_label, m.custom_details_json"
                        + where_sql + order_sql + " LIMIT ? OFFSET ?",
                        [*args, *order_args, limit, offset],
                    ).fetchall()
                    page_mids = [int(r["id"]) for r in rows]
                    if queue_lite and not paginated:
                        sb_seed_ids = page_mids[:16]
                        storyboards_by_mid = load_storyboards_for_media_ids(conn, sb_seed_ids)
                        reactions_by_mid = {}
                        comment_counts_by_mid = {}
                        tags_by_mid = {}
                        people_by_mid = {}
                    else:
                        reactions_by_mid = load_reactions_for_media_ids(conn, page_mids)
                        storyboards_by_mid = load_storyboards_for_media_ids(conn, page_mids)
                        comment_counts_by_mid = load_comment_counts_for_media_ids(conn, page_mids)
                        tags_by_mid = load_tags_for_media_ids(conn, page_mids) if paginated else {}
                        people_by_mid = load_confirmed_people_for_media_ids(conn, page_mids) if paginated else {}
                    self._send_json(
                        200,
                        {
                            "items": [
                                {
                                    "id": row["id"],
                                    "catalog_id": row["catalog_id"],
                                    "catalog_name": row["catalog_name"] or "",
                                    "filename": row["filename"],
                                    "original_filename": row["original_filename"] or row["filename"],
                                    "display_name": row["display_name"] or row["filename"],
                                    "is_renamed": (row["original_filename"] or row["filename"]) != row["filename"],
                                    "is_favorite": bool(row["is_favorite"]),
                                    "heart_count": int(row["heart_count"] or 0),
                                    "reactions": reactions_by_mid.get(int(row["id"]), []),
                                    "comment_count": comment_counts_by_mid.get(int(row["id"]), 0),
                                    "people": people_by_mid.get(int(row["id"]), []),
                                    "tags": tags_by_mid.get(int(row["id"]), []),
                                    "media_type": row["media_type"],
                                    "extension": row["extension"],
                                    "size_bytes": row["size_bytes"],
                                    "mtime_ns": row["mtime_ns"],
                                    "ctime_ns": row["ctime_ns"],
                                    "path": row["path"],
                                    "directory_path": row["directory_path"] or "",
                                    "parent_folder": row["parent_folder"] or "",
                                    **format_media_details_fields(row),
                                    **format_thumbnail_fields(row),
                                    "storyboard_frames": storyboards_by_mid.get(int(row["id"]), []),
                                }
                                for row in rows
                            ],
                            "count": total_count,
                            "returned": len(rows),
                            "limit": limit,
                            "offset": offset,
                        },
                    )
                return

            media_id = self._read_path_id(path, "/api/media/", "/storyboard-plan")
            if media_id is not None:
                dur_raw = params.get("duration_sec", [""])[0].strip()
                dur_val = float(dur_raw) if dur_raw else None
                sm_raw = params.get("sampling_mode", [""])[0].strip() or None
                int_raw = params.get("interval_sec", [""])[0].strip()
                int_val = int(int_raw) if int_raw.isdigit() else None
                cnt_raw = params.get("fixed_count", [""])[0].strip()
                cnt_val = int(cnt_raw) if cnt_raw.isdigit() else None
                with db_session() as conn:
                    plan = build_storyboard_plan(
                        conn,
                        media_id,
                        duration_sec=dur_val,
                        sampling_mode=sm_raw,
                        interval_sec=int_val,
                        fixed_count=cnt_val,
                    )
                self._send_json(200, plan)
                return

            media_id = self._read_path_id(path, "/api/media/", "/faces")
            if media_id is not None:
                with db_session() as conn:
                    faces = enrich_faces_with_best_suggestions(conn, list_faces_for_media(conn, media_id))
                self._send_json(200, {"media_id": media_id, "faces": faces, "count": len(faces)})
                return

            media_id = self._read_path_id(path, "/api/media/", "/comments")
            if media_id is not None:
                with db_session() as conn:
                    cmts = list_comments_for_media(conn, media_id)
                self._send_json(200, {"media_id": media_id, "comments": cmts, "count": len(cmts)})
                return

            media_id = self._read_path_id(path, "/api/media/", "/rename-preview")
            if media_id is not None:
                with db_session() as conn:
                    media = conn.execute(
                        "SELECT * FROM media WHERE id = ? AND missing = 0", (media_id,)
                    ).fetchone()
                    if not media:
                        self._send_json(404, {"error": "Media file was not found."})
                        return
                    self._send_json(200, compute_media_rename_plan(conn, media))
                return

            media_id = self._read_path_id(path, "/api/media/", "/renames")
            if media_id is not None:
                with db_session() as conn:
                    media = conn.execute(
                        "SELECT id, filename, original_filename, original_path, path, missing FROM media WHERE id = ?",
                        (media_id,),
                    ).fetchone()
                    if not media:
                        self._send_json(404, {"error": "Media file was not found."})
                        return
                    h_rows = conn.execute(
                        "SELECT * FROM file_rename_history WHERE media_id = ? ORDER BY id DESC",
                        (media_id,),
                    ).fetchall()
                    self._send_json(
                        200,
                        {
                            "media_id": media_id,
                            "current_filename": media["filename"],
                            "original_filename": media["original_filename"] or media["filename"],
                            "original_path": media["original_path"] or media["path"],
                            "path": media["path"],
                            "missing": bool(media["missing"]),
                            "history": [dict(r) for r in h_rows],
                        },
                    )
                return

            media_id = self._read_path_id(path, "/api/media/")
            if media_id is not None:
                with db_session() as conn:
                    media = conn.execute(
                        """SELECT m.*, COALESCE(c.name, '') AS catalog_name
                           FROM media m
                           LEFT JOIN catalogs c ON c.id = m.catalog_id
                           WHERE m.id = ? AND m.missing = 0 AND m.recycled = 0""",
                        (media_id,),
                    ).fetchone()
                    if not media:
                        self._send_json(404, {"error": "Media file was not found. Run a scan to refresh the library."})
                        return
                    tag_rows = conn.execute(
                        """SELECT t.id, t.name, t.priority, t.parent_id, t.is_collection, t.created_at
                           FROM tags t
                           JOIN media_tags mt ON mt.tag_id = t.id
                           WHERE mt.media_id = ?
                           ORDER BY CASE WHEN t.priority IS NULL THEN 1 ELSE 0 END,
                                    t.priority ASC, t.name COLLATE NOCASE ASC""",
                        (media_id,),
                    ).fetchall()
                    reactions = load_reactions_for_media_ids(conn, [media_id]).get(media_id, [])
                    tag_map = load_tag_map(conn)
                    applied_ids = {int(r["id"]) for r in tag_rows}
                    rename_plan = compute_media_rename_plan(conn, media, tag_map, applied_ids)
                    payload = dict(media)
                    payload["original_filename"] = payload.get("original_filename") or payload["filename"]
                    payload["original_path"] = payload.get("original_path") or payload["path"]
                    payload["display_name"] = payload.get("display_name") or payload["filename"]
                    payload["heart_count"] = int(payload.get("heart_count") or 0)
                    payload["is_favorite"] = bool(payload.get("is_favorite"))
                    payload["reactions"] = reactions
                    payload["comments"] = list_comments_for_media(conn, media_id)
                    payload["faces"] = enrich_faces_with_best_suggestions(conn, list_faces_for_media(conn, media_id))
                    payload["people"] = load_confirmed_people_for_media_ids(conn, [media_id]).get(media_id, [])
                    payload["tags"] = [dict(row) for row in tag_rows]
                    payload["rename_plan"] = rename_plan
                    payload.update(format_media_details_fields(media))
                    payload.update(format_thumbnail_fields(media))
                    sb_frames = load_storyboards_for_media_ids(conn, [media_id]).get(media_id, [])
                    payload["storyboard_frames"] = sb_frames
                    payload["storyboard_count"] = len(sb_frames)
                    payload["storyboard_bytes"] = sum(int(f["size_bytes"]) for f in sb_frames)
                    payload["storyboard_budget_bytes"] = config.THUMBNAIL_MAX_BYTES_PER_FILE
                    self._send_json(200, payload)
                return

            sb_ids = self._read_storyboard_thumb_ids(path)
            if sb_ids is not None:
                self._serve_thumbnail(sb_ids[0], slot_index=sb_ids[1])
                return
            face_crop_id = self._read_path_id(path, "/face-crops/")
            if face_crop_id is not None:
                self._serve_face_crop(face_crop_id)
                return
            thumb_media_id = self._read_path_id(path, "/thumbnails/")
            if thumb_media_id is not None:
                self._serve_thumbnail(thumb_media_id)
                return

            media_id = self._read_path_id(path, "/media/")
            if media_id is not None:
                self._stream_media(media_id)
                return

            self._serve_static(path)

        except (ValueError, sqlite3.Error) as exc:
            self._send_json(400, {"error": str(exc)})

