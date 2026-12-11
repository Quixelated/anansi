"""HTTP POST handlers for media items, bulk actions, metadata, renames, thumbnails & Recycle Bin (F-22)."""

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
    utc_now_precise,
    apply_logged_action,
    db_session,
    get_history_state,
    get_setting,
    get_stats,
    record_action,
    set_setting,
    utc_now,
)
from .duplicates import apply_duplicate_pair_decision, find_duplicate_groups, resolve_duplicate_group, resolve_duplicate_groups_batch
from .face_engine import (
    cancel_face_indexing,
    clear_face_index_cache,
    list_faces_for_media,
    record_client_face_index_completion,
    save_client_detected_faces,
    scan_faces_for_media_server,
    seed_manual_face_region,
    start_face_indexing,
)
from .face_matching import (
    apply_face_decisions,
    enrich_faces_with_best_suggestions,
    create_person,
    delete_person,
    merge_people,
    name_unnamed_face_cluster,
    update_person,
)
from .media_details import update_media_metadata_details
from .relationships import assign_relationship_to_media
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
    get_assignable_ancestor_chain,
    get_descendant_ids,
    load_assigned_tag_ids_by_media,
    load_tag_map,
    load_tags_for_media_ids,
    parse_optional_priority,
)
from .comments import create_media_comment, delete_media_comment, list_comments_for_media, update_media_comment
from .catalogs import parse_catalog_id_param
from .users import get_active_username, record_user_event
from .video_fingerprints import (
    cancel_video_fingerprint_indexing,
    clear_video_fingerprint_cache,
    record_client_video_index_completion,
    save_browser_video_probe,
    save_client_video_signatures,
    start_video_fingerprint_indexing,
)
from .thumbnails import (
    format_thumbnail_fields,
    save_storyboard_frames,
    save_thumbnail_bytes,
    try_ffmpeg_middle_thumbnail,
    try_ffmpeg_storyboard_thumbnails,
)


class PostMediaMixin:
    """Mixin handling media, bulk multi-select, metadata, rename, duplicate & Recycle Bin POST routes."""

    def _handle_media_post(self, path: str, body: dict[str, Any]) -> bool:
        # Feature F-60: People CRUD, Merge, Cluster Bulk-Naming & Human Face Decisions
        if path == "/api/people":
            raw_tag = body.get("linked_tag_id")
            ltid = int(raw_tag) if (isinstance(raw_tag, int) or (isinstance(raw_tag, str) and str(raw_tag).isdigit())) else None
            raw_seeds = body.get("seed_face_ids")
            seeds = [int(x) for x in raw_seeds if isinstance(x, int) or str(x).isdigit()] if isinstance(raw_seeds, list) else None
            with db_session() as conn:
                person = create_person(
                    conn,
                    name=str(body.get("name") or ""),
                    notes=str(body.get("notes") or ""),
                    linked_tag_id=ltid,
                    create_linked_tag=bool(body.get("create_linked_tag", False)),
                    seed_face_ids=seeds,
                )
            self._send_json(201, {"ok": True, "person": person})
            return True

        person_upd_id = self._read_path_id(path, "/api/people/", "/update")
        if person_upd_id is not None:
            lt_arg: Any = "__unchanged__"
            if "linked_tag_id" in body:
                rt = body.get("linked_tag_id")
                lt_arg = int(rt) if (isinstance(rt, int) or (isinstance(rt, str) and str(rt).isdigit())) else None
            cf_raw = body.get("cover_face_id")
            cf_arg = int(cf_raw) if (isinstance(cf_raw, int) or (isinstance(cf_raw, str) and str(cf_raw).isdigit())) else None
            with db_session() as conn:
                person = update_person(
                    conn,
                    person_upd_id,
                    name=str(body["name"]) if "name" in body and body["name"] is not None else None,
                    notes=str(body["notes"]) if "notes" in body and body["notes"] is not None else None,
                    linked_tag_id=lt_arg,
                    create_linked_tag=bool(body.get("create_linked_tag", False)),
                    cover_face_id=cf_arg,
                )
            self._send_json(200, {"ok": True, "person": person})
            return True

        person_del_id = self._read_path_id(path, "/api/people/", "/delete")
        if person_del_id is not None:
            with db_session() as conn:
                res = delete_person(conn, person_del_id)
            self._send_json(200, res)
            return True

        if path == "/api/people/merge":
            raw_src = body.get("source_person_id")
            raw_tgt = body.get("target_person_id")
            if not ((isinstance(raw_src, int) or str(raw_src).isdigit()) and (isinstance(raw_tgt, int) or str(raw_tgt).isdigit())):
                self._send_json(400, {"error": "source_person_id and target_person_id integers are required."})
                return True
            with db_session() as conn:
                res = merge_people(conn, source_person_id=int(raw_src), target_person_id=int(raw_tgt))
            self._send_json(200, res)
            return True

        if path == "/api/people/name-cluster":
            raw_fids = body.get("face_ids", [])
            fids = [int(x) for x in raw_fids if isinstance(x, int) or str(x).isdigit()] if isinstance(raw_fids, list) else []
            raw_pid = body.get("person_id")
            pid = int(raw_pid) if (isinstance(raw_pid, int) or (isinstance(raw_pid, str) and str(raw_pid).isdigit())) else None
            clt = body.get("create_linked_tag")
            with db_session() as conn:
                res = name_unnamed_face_cluster(
                    conn,
                    face_ids=fids,
                    person_id=pid,
                    new_person_name=str(body.get("new_person_name") or ""),
                    create_linked_tag=bool(clt) if isinstance(clt, bool) else None,
                )
            self._send_json(200, res)
            return True

        if path == "/api/people/decisions":
            raw_fids = body.get("face_ids")
            fids: list[int] = []
            if isinstance(raw_fids, list):
                fids = [int(x) for x in raw_fids if isinstance(x, int) or str(x).isdigit()]
            elif body.get("face_id") is not None and (isinstance(body.get("face_id"), int) or str(body.get("face_id")).isdigit()):
                fids = [int(body["face_id"])]
            raw_pid = body.get("person_id")
            pid = int(raw_pid) if (isinstance(raw_pid, int) or (isinstance(raw_pid, str) and str(raw_pid).isdigit())) else None
            raw_did = body.get("decision_id")
            did = int(raw_did) if (isinstance(raw_did, int) or (isinstance(raw_did, str) and str(raw_did).isdigit())) else None
            with db_session() as conn:
                res = apply_face_decisions(
                    conn,
                    action=str(body.get("action") or ""),
                    face_ids=fids,
                    person_id=pid,
                    decision_id=did,
                )
            self._send_json(200, res)
            return True

        # Feature F-59: Tier-3 Client HTML5 <canvas> / FaceDetector Upload & Single-Media Server Scan
        media_id = self._read_path_id(path, "/api/media/", "/faces/client-detect")
        if media_id is not None:
            raw_faces = body.get("faces", [])
            with db_session() as conn:
                res = save_client_detected_faces(
                    conn, media_id, raw_faces if isinstance(raw_faces, list) else []
                )
                faces = enrich_faces_with_best_suggestions(conn, list_faces_for_media(conn, media_id))
            self._send_json(200, {**res, "faces": faces})
            return True

        media_id = self._read_path_id(path, "/api/media/", "/faces/manual")
        if media_id is not None:
            raw_pid = body.get("person_id")
            pid = int(raw_pid) if (isinstance(raw_pid, int) or (isinstance(raw_pid, str) and str(raw_pid).isdigit())) else None
            raw_fsec = body.get("frame_sec")
            fsec = float(raw_fsec) if isinstance(raw_fsec, (int, float)) else None
            raw_emb = body.get("embedding")
            emb = [float(x) for x in raw_emb] if isinstance(raw_emb, list) and len(raw_emb) == 128 else None
            with db_session() as conn:
                res = seed_manual_face_region(
                    conn,
                    media_id,
                    bbox_x=float(body.get("bbox_x", 0.25) or 0.25),
                    bbox_y=float(body.get("bbox_y", 0.20) or 0.20),
                    bbox_w=float(body.get("bbox_w", 0.25) or 0.25),
                    bbox_h=float(body.get("bbox_h", 0.25) or 0.25),
                    frame_sec=fsec,
                    crop_data_url=str(body.get("crop_data_url") or ""),
                    client_embedding=emb,
                    person_id=pid,
                    new_person_name=str(body.get("new_person_name") or ""),
                    create_linked_tag=bool(body.get("create_linked_tag", True)),
                )
                faces = enrich_faces_with_best_suggestions(conn, list_faces_for_media(conn, media_id))
            created_face = next((f for f in faces if int(f["id"]) == int(res["face_id"])), None)
            self._send_json(201, {**res, "face": created_face, "faces": faces})
            return True

        media_id = self._read_path_id(path, "/api/media/", "/faces/scan")
        if media_id is not None:
            force_flag = bool(body.get("force", False))
            with db_session() as conn:
                res = scan_faces_for_media_server(conn, media_id, force=force_flag)
                if res is None:
                    self._send_json(422, {"error": "Server-side OpenCV is not available; use client-detect."})
                    return True
                faces = enrich_faces_with_best_suggestions(conn, list_faces_for_media(conn, media_id))
            self._send_json(200, {**res, "faces": faces})
            return True

        # Feature F-59: Incremental Face Indexer Queue Control & CS-08 Log (T-59.3.1 & T-59.3.2)
        if path == "/api/people/face-index":
            action = str(body.get("action") or "start").strip().lower()
            if action == "cancel":
                self._send_json(200, cancel_face_indexing())
                return True
            if action == "clear_cache":
                preserve_conf = bool(body.get("preserve_confirmed", True))
                with db_session() as conn:
                    res = clear_face_index_cache(conn, preserve_confirmed=preserve_conf)
                self._send_json(200, res)
                return True
            if action == "complete_client":
                with db_session() as conn:
                    res = record_client_face_index_completion(
                        conn,
                        indexed_media=int(body.get("indexed_media", 0) or 0),
                        faces_found=int(body.get("faces_found", 0) or 0),
                        total_count=int(body.get("total_count", 0) or 0),
                        failed_count=int(body.get("failed_count", 0) or 0),
                        canceled=bool(body.get("canceled", False)),
                    )
                self._send_json(200, res)
                return True
            cat_id = parse_catalog_id_param(str(body.get("catalog_id") or ""))
            with db_session() as conn:
                uname = get_active_username(conn)
                res = start_face_indexing(conn, catalog_id=cat_id, username=uname)
            self._send_json(200, res)
            return True

        # Feature F-54: Browser HTML5 <video> Technical Metadata Probe (T-54.1.3)
        media_id = self._read_path_id(path, "/api/media/", "/video-probe")
        if media_id is not None:
            dur_raw = body.get("duration_sec")
            w_raw = body.get("video_width")
            h_raw = body.get("video_height")
            dur_val = float(dur_raw) if isinstance(dur_raw, (int, float)) else None
            w_val = int(w_raw) if isinstance(w_raw, (int, float)) else None
            h_val = int(h_raw) if isinstance(h_raw, (int, float)) else None
            with db_session() as conn:
                res = save_browser_video_probe(
                    conn,
                    media_id,
                    duration_sec=dur_val,
                    video_width=w_val,
                    video_height=h_val,
                )
            self._send_json(200, res)
            return True

        # Feature F-54: Client HTML5 <video>/<canvas> & Storyboard Perceptual Signatures (T-54.2.3)
        media_id = self._read_path_id(path, "/api/media/", "/video-signatures")
        if media_id is not None:
            samples = body.get("samples", [])
            dur_raw = body.get("duration_sec")
            w_raw = body.get("video_width")
            h_raw = body.get("video_height")
            with db_session() as conn:
                res = save_client_video_signatures(
                    conn,
                    media_id,
                    samples if isinstance(samples, list) else [],
                    duration_sec=float(dur_raw) if isinstance(dur_raw, (int, float)) else None,
                    video_width=int(w_raw) if isinstance(w_raw, (int, float)) else None,
                    video_height=int(h_raw) if isinstance(h_raw, (int, float)) else None,
                )
            self._send_json(200, res)
            return True

        # Feature F-54: Incremental Video Fingerprint Indexer Control & CS-08 Log (T-54.3.1 & T-54.3.2)
        if path == "/api/duplicates/video-index":
            action = str(body.get("action") or "start").strip().lower()
            if action == "cancel":
                self._send_json(200, cancel_video_fingerprint_indexing())
                return True
            if action == "clear_cache":
                with db_session() as conn:
                    res = clear_video_fingerprint_cache(conn)
                self._send_json(200, res)
                return True
            if action == "complete_client":
                with db_session() as conn:
                    res = record_client_video_index_completion(
                        conn,
                        indexed_count=int(body.get("indexed_count", 0) or 0),
                        total_count=int(body.get("total_count", 0) or 0),
                        failed_count=int(body.get("failed_count", 0) or 0),
                        canceled=bool(body.get("canceled", False)),
                    )
                self._send_json(200, res)
                return True
            cat_id = parse_catalog_id_param(str(body.get("catalog_id") or ""))
            with db_session() as conn:
                uname = get_active_username(conn)
                res = start_video_fingerprint_indexing(conn, catalog_id=cat_id, username=uname)
            self._send_json(200, res)
            return True

        # Multi-Thumbnail Video Storyboard Strip Endpoint with 512 KB Cap (Feature F-46: US-46.1 & US-46.2)
        media_id = self._read_path_id(path, "/api/media/", "/storyboard")
        if media_id is not None:
            raw_frames = body.get("frames", [])
            if not isinstance(raw_frames, list) or not raw_frames:
                self._send_json(400, {"error": "Provide a non-empty list of storyboard frames."})
                return True
            dur_raw = body.get("duration_sec")
            dur_val = float(dur_raw) if isinstance(dur_raw, (int, float)) else None
            decoded_frames: list[tuple[float, bytes]] = []
            for entry in raw_frames:
                if not isinstance(entry, dict):
                    continue
                data_url = str(entry.get("image_data_url", ""))
                f_sec = float(entry.get("frame_sec", 0) or 0)
                if "," not in data_url:
                    continue
                header, b64_part = data_url.split(",", 1)
                if ";base64" not in header:
                    continue
                try:
                    decoded_frames.append((f_sec, base64.b64decode(b64_part, validate=True)))
                except (ValueError, binascii.Error):
                    continue
            if not decoded_frames:
                self._send_json(400, {"error": "No valid base64 storyboard images were provided."})
                return True

            with db_session() as conn:
                res = save_storyboard_frames(conn, media_id, decoded_frames, duration_sec=dur_val)
                if res.get("ok"):
                    record_user_event(
                        conn,
                        action_type="storyboard_generated",
                        category="thumbnails",
                        media_id=media_id,
                        quantity=int(res["storyboard_count"]),
                        summary=f"Generated {res['storyboard_count']}-frame storyboard ({res['storyboard_bytes']:,} / 524,288 bytes) for media #{media_id}",
                        payload={"count": res["storyboard_count"], "bytes": res["storyboard_bytes"]},
                    )
            self._send_json(200 if res.get("ok") else 409, res)
            return True

        # Feature F-58 (US-58.1): Update media notes, provenance & custom metadata details
        media_id = self._read_path_id(path, "/api/media/", "/details")
        if media_id is not None:
            with db_session() as conn:
                res = update_media_metadata_details(conn, media_id, body)
            self._send_json(200, res)
            return True

        # Username-Attributed Media Comments POST routes (Feature F-32: US-32.1)
        media_id = self._read_path_id(path, "/api/media/", "/comments")
        if media_id is not None:
            raw_sec = body.get("video_time_sec")
            sec_val = float(raw_sec) if isinstance(raw_sec, (int, float)) else None
            with db_session() as conn:
                cmt = create_media_comment(
                    conn,
                    media_id=media_id,
                    comment_text=str(body.get("comment_text", "")),
                    username=str(body.get("username", "")) if body.get("username") else None,
                    video_time_sec=sec_val,
                )
                all_cmts = list_comments_for_media(conn, media_id)
            self._send_json(201, {"ok": True, "comment": cmt, "comments": all_cmts})
            return True

        comment_id = self._read_path_id(path, "/api/comments/", "/update")
        if comment_id is not None:
            with db_session() as conn:
                cmt = update_media_comment(
                    conn,
                    comment_id=comment_id,
                    comment_text=str(body.get("comment_text", "")),
                    username=str(body.get("username", "")) if body.get("username") else None,
                )
                all_cmts = list_comments_for_media(conn, int(cmt["media_id"]))
            self._send_json(200, {"ok": True, "comment": cmt, "comments": all_cmts})
            return True

        comment_id = self._read_path_id(path, "/api/comments/", "/delete")
        if comment_id is not None:
            with db_session() as conn:
                res = delete_media_comment(conn, comment_id)
                all_cmts = list_comments_for_media(conn, int(res["media_id"]))
            self._send_json(200, {**res, "comments": all_cmts})
            return True

        # Batch Thumbnail Server-Side ffmpeg Step + Completion History Log (Feature F-30: US-30.2)
        if path == "/api/thumbnails/batch-step":
            raw_mid = body.get("media_id")
            if not (isinstance(raw_mid, int) or (isinstance(raw_mid, str) and str(raw_mid).isdigit())):
                self._send_json(400, {"error": "media_id integer is required."})
                return True
            mid = int(raw_mid)
            with db_session() as conn:
                sb = try_ffmpeg_storyboard_thumbnails(conn, mid)
                info = sb["thumbnail"] if (sb and sb.get("ok")) else try_ffmpeg_middle_thumbnail(conn, mid)
            self._send_json(200, {"ok": True, "generated_server": info is not None, "thumbnail": info})
            return True

        if path == "/api/thumbnails/batch-complete":
            generated = int(body.get("generated_count", 0) or 0)
            total = int(body.get("total_count", 0) or 0)
            with db_session() as conn:
                record_user_event(
                    conn,
                    action_type="batch_thumbnails_generated",
                    category="thumbnails",
                    quantity=max(1, generated),
                    summary=f"Batch-generated {generated} of {total} media thumbnail(s)",
                    payload={"generated": generated, "total": total},
                )
            self._send_json(200, {"ok": True})
            return True

        # Record an inspection of a related sibling media file (Feature F-52 & CS-08).
        if path == "/api/user-history/related-preview":
            raw_mid = body.get("media_id")
            if not (isinstance(raw_mid, int) or (isinstance(raw_mid, str) and str(raw_mid).isdigit())):
                self._send_json(400, {"error": "media_id integer is required."})
                return True
            mid = int(raw_mid)
            matched_cnt = int(body.get("matched_tag_count", 0) or 0)
            req_cnt = int(body.get("requested_tag_count", 0) or 0)
            with db_session() as conn:
                mrow = conn.execute(
                    "SELECT display_name, filename, media_type FROM media WHERE id = ? AND missing = 0",
                    (mid,),
                ).fetchone()
                if not mrow:
                    self._send_json(404, {"error": "Media file not found."})
                    return True
                title = mrow["display_name"] or mrow["filename"]
                ratio_txt = f" ({matched_cnt}/{req_cnt} tags matched)" if req_cnt > 0 else ""
                ev_id = record_user_event(
                    conn,
                    action_type="related_media_previewed",
                    category="reviews",
                    media_id=mid,
                    summary=f"Previewed related {mrow['media_type']} “{title}”{ratio_txt}",
                    payload={"matched_tag_count": matched_cnt, "requested_tag_count": req_cnt},
                )
            self._send_json(200, {"ok": True, "event_id": ev_id})
            return True

        # Record a media review session event for User Activity History (Feature F-33 & CS-08).
        if path == "/api/user-history/review":
            raw_mid = body.get("media_id")
            if not (isinstance(raw_mid, int) or (isinstance(raw_mid, str) and str(raw_mid).isdigit())):
                self._send_json(400, {"error": "media_id integer is required."})
                return True
            mid = int(raw_mid)
            with db_session() as conn:
                mrow = conn.execute(
                    "SELECT display_name, filename, media_type FROM media WHERE id = ? AND missing = 0",
                    (mid,),
                ).fetchone()
                if not mrow:
                    self._send_json(404, {"error": "Media file not found."})
                    return True
                title = mrow["display_name"] or mrow["filename"]
                ev_id = record_user_event(
                    conn,
                    action_type="media_reviewed",
                    category="reviews",
                    media_id=mid,
                    summary=f"Reviewed {mrow['media_type']} “{title}”",
                )
            self._send_json(200, {"ok": True, "event_id": ev_id})
            return True

        # Bulk Multi-Select Operations for Library & Collections (Feature F-20: US-20.1 & US-20.2):
        # Supports operation in {"assign_tag", "set_favorite", "recycle"} with 1-step Undo/Redo!
        if path == "/api/media/bulk":
            op = str(body.get("operation", "")).strip().lower()
            raw_ids = body.get("media_ids", [])
            if not isinstance(raw_ids, list) or not raw_ids:
                self._send_json(400, {"error": "Select at least one media item first."})
                return True
            mids = [int(x) for x in raw_ids if isinstance(x, int) or str(x).isdigit()]
            if not mids:
                self._send_json(400, {"error": "No valid media IDs supplied."})
                return True

            with db_session() as conn:
                if op == "assign_tag":
                    tag_id = body.get("tag_id")
                    assigned = body.get("assigned")
                    if not isinstance(tag_id, int) or not isinstance(assigned, bool):
                        self._send_json(
                            400,
                            {"error": "tag_id (integer) and assigned (boolean) are required."},
                        )
                        return True
                    res = bulk_update_media_tags(conn, mids, tag_id=tag_id, assigned=assigned)
                    if res["updated_files_count"] > 0:
                        record_user_event(
                            conn,
                            action_type="tag_added" if assigned else "tag_removed",
                            category="tags",
                            tag_id=tag_id,
                            quantity=res["updated_files_count"],
                            summary=f"Bulk {'applied' if assigned else 'removed'} tag “{res['tag_name']}” on {res['updated_files_count']} file(s)",
                        )
                    # Attempt local ffmpeg middle-frame thumbnail for newly tagged videos
                    still_needing_client_thumb: list[int] = []
                    if assigned:
                        for vmid in res.get("videos_needing_thumbs", []):
                            if try_ffmpeg_middle_thumbnail(conn, vmid) is None:
                                still_needing_client_thumb.append(vmid)
                    res["needs_client_thumbnail_ids"] = still_needing_client_thumb
                    self._send_json(200, res)
                    return True

                if op == "set_favorite":
                    fav_val = body.get("is_favorite")
                    if not isinstance(fav_val, bool):
                        self._send_json(400, {"error": "is_favorite (boolean) is required."})
                        return True
                    res = bulk_update_favorites(conn, mids, is_favorite=fav_val)
                    if res["updated_files_count"] > 0:
                        record_user_event(
                            conn,
                            action_type="favorite_added" if fav_val else "favorite_removed",
                            category="favorites",
                            quantity=res["updated_files_count"],
                            summary=f"Bulk {'starred' if fav_val else 'unstarred'} {res['updated_files_count']} file(s)",
                        )
                    self._send_json(200, res)
                    return True

                if op == "recycle":
                    res = bulk_recycle_media(conn, mids)
                    if res["recycled_count"] > 0:
                        record_user_event(
                            conn,
                            action_type="media_recycled",
                            category="recycle",
                            quantity=res["recycled_count"],
                            summary=f"Moved {res['recycled_count']} file(s) to Recycle Bin",
                        )
                    self._send_json(200, res)
                    return True

            self._send_json(400, {"error": "Unsupported bulk operation."})
            return True

        # On-demand File Metadata / XMP Sidecar write for an active media item (Feature F-18).
        media_id = self._read_path_id(path, "/api/media/", "/write-metadata")
        if media_id is not None:
            mode_ov = body.get("mode")
            if mode_ov is not None and str(mode_ov) not in config.VALID_METADATA_MODES:
                self._send_json(400, {"error": "Invalid metadata write mode."})
                return True
            with db_session() as conn:
                effective_mode = (
                    str(mode_ov)
                    if mode_ov is not None
                    else get_setting(conn, "metadata_write_mode", "off")
                )
                if effective_mode == "off":
                    effective_mode = "xmp_sidecar"
                info = write_media_file_metadata(conn, media_id, mode_override=effective_mode)
            self._send_json(200, {"ok": True, **info})
            return True

        # Toggle or set Favorite status on any active media item (Feature F-14: US-14.1).
        # Participates in the reversible Ctrl+Z / Ctrl+Y action history stack.
        media_id = self._read_path_id(path, "/api/media/", "/favorite")
        if media_id is not None:
            raw_fav = body.get("is_favorite")
            if raw_fav is not None and not isinstance(raw_fav, bool):
                self._send_json(400, {"error": "is_favorite must be true or false."})
                return True
            with db_session() as conn:
                row = conn.execute(
                    "SELECT is_favorite FROM media WHERE id = ? AND missing = 0 AND recycled = 0",
                    (media_id,),
                ).fetchone()
                if not row:
                    self._send_json(404, {"error": "The media file no longer exists in the active library."})
                    return True
                before_fav = bool(row["is_favorite"])
                desired_fav = (not before_fav) if raw_fav is None else bool(raw_fav)
                if desired_fav != before_fav:
                    conn.execute(
                        "UPDATE media SET is_favorite = ? WHERE id = ?",
                        (1 if desired_fav else 0, media_id),
                    )
                    record_action(
                        conn,
                        "favorite",
                        {"media_id": media_id, "before": before_fav, "after": desired_fav},
                    )
                    record_user_event(
                        conn,
                        action_type="favorite_added" if desired_fav else "favorite_removed",
                        category="favorites",
                        media_id=media_id,
                        summary=f"{'Added' if desired_fav else 'Removed'} Favorite on media #{media_id}",
                    )
            self._send_json(200, {"ok": True, "is_favorite": desired_fav})
            return True

        # Send an active media file to the local Recycle Bin (Feature F-13: US-13.1).
        media_id = self._read_path_id(path, "/api/media/", "/recycle")
        if media_id is not None:
            with db_session() as conn:
                result = send_media_to_recycle_bin(conn, media_id)
                record_user_event(conn, action_type="media_recycled", category="recycle", media_id=media_id, summary=f"Moved “{result['display_name']}” to Recycle Bin")
            self._send_json(200, result)
            return True

        # Restore one, selected, or all files from the Recycle Bin (Feature F-13: US-13.2).
        if path == "/api/recycle-bin/restore":
            restore_all = bool(body.get("restore_all", False))
            raw_ids = body.get("media_ids", [])
            with db_session() as conn:
                if restore_all:
                    rows = conn.execute(
                        "SELECT id FROM media WHERE recycled = 1 ORDER BY id ASC"
                    ).fetchall()
                    target_ids = [int(r["id"]) for r in rows]
                else:
                    if not isinstance(raw_ids, list) or not raw_ids:
                        self._send_json(400, {"error": "Select at least one recycled file to restore."})
                        return True
                    target_ids = [int(x) for x in raw_ids if isinstance(x, int) or str(x).isdigit()]

                restored: list[dict[str, Any]] = []
                errors: list[str] = []
                for mid in target_ids:
                    try:
                        restored.append(restore_media_from_recycle_bin(conn, mid))
                    except (LookupError, OSError, ValueError) as exc:
                        errors.append(str(exc))
            self._send_json(
                200,
                {
                    "ok": len(errors) == 0,
                    "restored_count": len(restored),
                    "restored": restored,
                    "errors": errors,
                },
            )
            return True

        # Permanently delete files from the Recycle Bin (Feature F-13: US-13.2 & US-13.3).
        # STRICT INVARIANT: Requires explicit user confirmation (`confirm: true`).
        # Never invoked automatically by any background process or startup hook.
        if path == "/api/recycle-bin/empty":
            if body.get("confirm") is not True:
                self._send_json(
                    400,
                    {"error": "Explicit user confirmation (confirm: true) is required to empty the Recycle Bin."},
                )
                return True
            empty_all = bool(body.get("empty_all", False))
            raw_ids = body.get("media_ids", [])
            with db_session() as conn:
                if empty_all:
                    rows = conn.execute(
                        "SELECT id FROM media WHERE recycled = 1 ORDER BY id ASC"
                    ).fetchall()
                    target_ids = [int(r["id"]) for r in rows]
                else:
                    if not isinstance(raw_ids, list) or not raw_ids:
                        self._send_json(400, {"error": "Select at least one recycled item or specify empty_all."})
                        return True
                    target_ids = [int(x) for x in raw_ids if isinstance(x, int) or str(x).isdigit()]

                deleted: list[dict[str, Any]] = []
                freed_total = 0
                errors: list[str] = []
                for mid in target_ids:
                    try:
                        res = permanently_delete_recycled_media(conn, mid)
                        deleted.append(res)
                        freed_total += int(res.get("freed_bytes", 0))
                    except (LookupError, OSError, ValueError) as exc:
                        errors.append(str(exc))
            self._send_json(
                200,
                {
                    "ok": len(errors) == 0,
                    "deleted_count": len(deleted),
                    "freed_bytes": freed_total,
                    "errors": errors,
                },
            )
            return True

        # Modify heart count on any active video or image (F-01: US-1.1 & US-1.2).
        # Supports atomic increment (+1), decrement (-1 floored at 0), and reset (0).
        media_id = self._read_path_id(path, "/api/media/", "/heart")
        if media_id is not None:
            action = str(body.get("action", "increment")).lower()
            if action not in {"increment", "decrement", "reset"}:
                self._send_json(
                    400,
                    {"error": "action must be 'increment', 'decrement', or 'reset'."},
                )
                return True
            with db_session() as conn:
                exists = conn.execute(
                    "SELECT 1 FROM media WHERE id = ? AND missing = 0",
                    (media_id,),
                ).fetchone()
                if not exists:
                    self._send_json(404, {"error": "The media file no longer exists in the library."})
                    return True
                if action == "increment":
                    conn.execute(
                        "UPDATE media SET heart_count = heart_count + 1 WHERE id = ?",
                        (media_id,),
                    )
                elif action == "decrement":
                    conn.execute(
                        "UPDATE media SET heart_count = MAX(0, heart_count - 1) WHERE id = ?",
                        (media_id,),
                    )
                else:
                    conn.execute(
                        "UPDATE media SET heart_count = 0 WHERE id = ?",
                        (media_id,),
                    )
                heart_count = int(
                    conn.execute(
                        "SELECT heart_count FROM media WHERE id = ?", (media_id,)
                    ).fetchone()["heart_count"]
                )
                if action in {"increment", "decrement"}:
                    record_user_event(
                        conn,
                        action_type="heart_added" if action == "increment" else "heart_removed",
                        category="reactions",
                        media_id=media_id,
                        reaction_emoji="♥",
                        summary=f"{'Added ♥ heart' if action == 'increment' else 'Removed ♥ heart'} on media #{media_id}",
                    )
            self._send_json(200, {"ok": True, "action": action, "heart_count": heart_count})
            return True

        # Modify custom Unicode emoji reaction counts on any video or image (F-02: US-2.1 & US-2.2).
        # Supports atomic increment (+1), decrement (-1 floored at 0 with row cleanup), and reset (0).
        media_id = self._read_path_id(path, "/api/media/", "/reactions")
        if media_id is not None:
            emoji = validate_emoji_token(body.get("emoji"))
            action = str(body.get("action", "increment")).lower()
            if action not in {"increment", "decrement", "reset"}:
                self._send_json(
                    400,
                    {"error": "action must be 'increment', 'decrement', or 'reset'."},
                )
                return True
            with db_session() as conn:
                exists = conn.execute(
                    "SELECT 1 FROM media WHERE id = ? AND missing = 0",
                    (media_id,),
                ).fetchone()
                if not exists:
                    self._send_json(404, {"error": "The media file no longer exists in the library."})
                    return True
                now = utc_now()
                if action == "increment":
                    conn.execute(
                        """INSERT INTO media_reactions(media_id, emoji, count, updated_at)
                           VALUES (?, ?, 1, ?)
                           ON CONFLICT(media_id, emoji)
                           DO UPDATE SET count = count + 1, updated_at = excluded.updated_at""",
                        (media_id, emoji, now),
                    )
                elif action == "decrement":
                    conn.execute(
                        "UPDATE media_reactions SET count = MAX(0, count - 1), updated_at = ? "
                        "WHERE media_id = ? AND emoji = ?",
                        (now, media_id, emoji),
                    )
                    conn.execute(
                        "DELETE FROM media_reactions WHERE media_id = ? AND emoji = ? AND count <= 0",
                        (media_id, emoji),
                    )
                else:
                    conn.execute(
                        "DELETE FROM media_reactions WHERE media_id = ? AND emoji = ?",
                        (media_id, emoji),
                    )
                reactions = load_reactions_for_media_ids(conn, [media_id]).get(media_id, [])
                if action in {"increment", "decrement"}:
                    record_user_event(
                        conn,
                        action_type="emoji_added" if action == "increment" else "emoji_removed",
                        category="reactions",
                        media_id=media_id,
                        reaction_emoji=emoji,
                        summary=f"{'Added' if action == 'increment' else 'Removed'} {emoji} reaction on media #{media_id}",
                    )
            self._send_json(
                200,
                {"ok": True, "emoji": emoji, "action": action, "reactions": reactions},
            )
            return True

        # Store a user-facing label without touching filename or path. Keep
        # the edit in history so it can be undone/redone from either view.
        media_id = self._read_path_id(path, "/api/media/", "/name")
        if media_id is not None:
            name_value = body.get("display_name")
            if not isinstance(name_value, str):
                self._send_json(400, {"error": "display_name must be text."})
                return True
            display_name = name_value.strip()
            if not display_name:
                self._send_json(400, {"error": "A library name cannot be empty."})
                return True
            if len(display_name) > 255:
                self._send_json(400, {"error": "Library names must be 255 characters or fewer."})
                return True
            with db_session() as conn:
                existing = conn.execute(
                    "SELECT filename, display_name FROM media WHERE id = ? AND missing = 0",
                    (media_id,),
                ).fetchone()
                if not existing:
                    self._send_json(404, {"error": "The media file no longer exists in the library."})
                    return True
                before_name = existing["display_name"] or existing["filename"]
                changed = before_name != display_name
                if changed:
                    conn.execute(
                        "UPDATE media SET display_name = ? WHERE id = ?",
                        (display_name, media_id),
                    )
                    record_action(
                        conn,
                        "media_name",
                        {"media_id": media_id, "before": before_name, "after": display_name},
                    )
            self._send_json(200, {
                "ok": True,
                "changed": changed,
                "display_name": display_name,
                "filename": existing["filename"],
            })
            return True

        # Assign or unassign a tag with automatic hierarchy cascade (US-3.2.1):
        # Feature F-74 (US-74.1): Compose & assign/remove multiple `Rel-*` relationship groupings on a media item
        media_id = self._read_path_id(path, "/api/media/", "/relationships")
        if media_id is not None:
            raw_gids = body.get("group_ids")
            gids = [int(x) for x in raw_gids if isinstance(x, int) or str(x).isdigit()] if isinstance(raw_gids, list) else None
            raw_gnames = body.get("group_names")
            gnames = [str(x) for x in raw_gnames if str(x).strip()] if isinstance(raw_gnames, list) else None
            raw_rel_id = body.get("relationship_id")
            rel_id = int(raw_rel_id) if (isinstance(raw_rel_id, int) or (isinstance(raw_rel_id, str) and str(raw_rel_id).isdigit())) else None
            raw_tid = body.get("tag_id")
            tid_val = int(raw_tid) if (isinstance(raw_tid, int) or (isinstance(raw_tid, str) and str(raw_tid).isdigit())) else None
            assigned_flag = bool(body.get("assigned", True))

            thumb_info: dict[str, Any] | None = None
            needs_client_thumb = False
            with db_session() as conn:
                res = assign_relationship_to_media(
                    conn,
                    media_id,
                    group_ids=gids,
                    group_names=gnames,
                    relationship_id=rel_id,
                    tag_id=tid_val,
                    assigned=assigned_flag,
                )
                if assigned_flag and res.get("tags"):
                    mrow = conn.execute("SELECT * FROM media WHERE id = ?", (media_id,)).fetchone()
                    if mrow and mrow["media_type"] == "video":
                        auto_gen = get_setting(conn, "thumbnail_auto_generate", "true") == "true"
                        tfile = str(mrow["thumbnail_file"] or "")
                        has_thumb = bool(tfile and (config.THUMBNAILS_DIR / tfile).is_file())
                        if auto_gen and not has_thumb:
                            sb = try_ffmpeg_storyboard_thumbnails(conn, media_id)
                            thumb_info = sb["thumbnail"] if (sb and sb.get("ok")) else try_ffmpeg_middle_thumbnail(conn, media_id)
                            if thumb_info is None:
                                needs_client_thumb = True
            res["thumbnail"] = thumb_info
            res["needs_client_thumbnail"] = needs_client_thumb
            self._send_json(200, res)
            return True

        # Assign or remove a tag on an active media file
        #   - Adding a tag with parent(s) automatically assigns all of its ancestors.
        #   - Removing a parent/ancestor tag automatically unassigns any applied
        #     descendants on that file so children never exist without their parent.
        media_id = self._read_path_id(path, "/api/media/", "/tags")
        if media_id is not None:
            tag_id = body.get("tag_id")
            assigned = body.get("assigned")
            if not isinstance(tag_id, int) or not isinstance(assigned, bool):
                self._send_json(
                    400,
                    {"error": "tag_id must be an integer and assigned must be a boolean."},
                )
                return True
            with db_session() as conn:
                exists = conn.execute(
                    "SELECT 1 FROM media WHERE id = ? AND missing = 0", (media_id,)
                ).fetchone()
                tag_map = load_tag_map(conn)
                if not exists or tag_id not in tag_map:
                    self._send_json(404, {"error": "The media file or tag no longer exists."})
                    return True
                if assigned and bool(tag_map[tag_id].get("is_system")):
                    self._send_json(
                        400,
                        {"error": "The system “Relationships” container tag cannot be assigned directly; apply a specific Rel-* relationship tag."},
                    )
                    return True

                current_ids = {
                    int(r["tag_id"])
                    for r in conn.execute(
                        "SELECT tag_id FROM media_tags WHERE media_id = ?",
                        (media_id,),
                    ).fetchall()
                }
                changes: list[dict[str, Any]] = []
                now = utc_now()

                if assigned:
                    targets = [*get_assignable_ancestor_chain(tag_id, tag_map), tag_id]
                    if targets:
                        ph_lu = ",".join("?" for _ in targets)
                        conn.execute(
                            f"UPDATE tags SET last_used_at = ? WHERE id IN ({ph_lu}) AND COALESCE(is_system, 0) = 0",
                            [utc_now_precise(), *targets],
                        )
                    for tid in targets:
                        if tid not in current_ids:
                            conn.execute(
                                "INSERT OR IGNORE INTO media_tags(media_id, tag_id, assigned_at) "
                                "VALUES (?, ?, ?)",
                                (media_id, tid, now),
                            )
                            changes.append({"tag_id": tid, "before": False, "after": True})
                else:
                    targets = [tag_id, *sorted(get_descendant_ids(tag_id, tag_map))]
                    for tid in targets:
                        if tid in current_ids:
                            conn.execute(
                                "DELETE FROM media_tags WHERE media_id = ? AND tag_id = ?",
                                (media_id, tid),
                            )
                            changes.append({"tag_id": tid, "before": True, "after": False})

                if changes:
                    record_action(
                        conn,
                        "batch_assignment",
                        {"media_id": media_id, "changes": changes},
                    )
                    for ch in changes:
                        tid_c = int(ch["tag_id"])
                        tname_c = tag_map.get(tid_c, {}).get("name", f"#{tid_c}")
                        is_add_c = bool(ch["after"])
                        record_user_event(
                            conn,
                            action_type="tag_added" if is_add_c else "tag_removed",
                            category="tags",
                            media_id=media_id,
                            tag_id=tid_c,
                            summary=f"{'Applied' if is_add_c else 'Removed'} tag “{tname_c}” on media #{media_id}",
                        )

                updated_tag_rows = conn.execute(
                    """SELECT t.id, t.name, t.abbreviation, t.priority, t.parent_id, t.is_collection,
                              COALESCE(t.is_system, 0) AS is_system,
                              COALESCE(t.is_relationship, 0) AS is_relationship,
                              t.created_at
                       FROM tags t
                       JOIN media_tags mt ON mt.tag_id = t.id
                       WHERE mt.media_id = ? AND COALESCE(t.is_system, 0) = 0
                       ORDER BY CASE WHEN t.priority IS NULL THEN 1 ELSE 0 END,
                                t.priority ASC, t.name COLLATE NOCASE ASC""",
                    (media_id,),
                ).fetchall()
                media_row = conn.execute(
                    "SELECT * FROM media WHERE id = ?", (media_id,)
                ).fetchone()
                rename_plan = compute_media_rename_plan(
                    conn,
                    media_row,
                    tag_map,
                    {int(r["id"]) for r in updated_tag_rows},
                )

                # US-5.1: When tags are applied to a video file, ensure a ~400px
                # thumbnail exists (respecting any manual paused-frame override).
                thumbnail_result: dict[str, Any] | None = None
                needs_client_thumbnail = False
                if assigned and media_row["media_type"] == "video":
                    tfile = str(media_row["thumbnail_file"] or "")
                    has_existing = bool(tfile) and (config.THUMBNAILS_DIR / tfile).is_file()
                    if not has_existing:
                        thumbnail_result = try_ffmpeg_middle_thumbnail(conn, media_id)
                        if thumbnail_result is None:
                            needs_client_thumbnail = True

            self._send_json(
                200,
                {
                    "ok": True,
                    "assigned": assigned,
                    "changes": changes,
                    "tags": [dict(r) for r in updated_tag_rows],
                    "rename_plan": rename_plan,
                    "thumbnail": thumbnail_result,
                    "needs_client_thumbnail": needs_client_thumbnail,
                },
            )
            return True

        # Single-file physical rename / optional move / Force Re-Rename (F-04, F-17).
        media_id = self._read_path_id(path, "/api/media/", "/rename")
        if media_id is not None:
            manual_filename = body.get("manual_filename")
            has_manual = isinstance(manual_filename, str) and bool(manual_filename.strip())
            force_flag = bool(body.get("force", False))
            move_to_dir = body.get("move_to_dir")
            if move_to_dir is not None and not isinstance(move_to_dir, str):
                self._send_json(400, {"error": "move_to_dir must be a string path."})
                return True
            default_src = "manual_override" if has_manual else ("force_hierarchy" if force_flag else "tag_auto")
            source = str(body.get("source", default_src))
            if source not in {"tag_auto", "next_button", "manual_override", "batch", "revert", "force_hierarchy", "force_batch"}:
                source = default_src
            with db_session() as conn:
                result = execute_media_rename(
                    conn,
                    media_id,
                    target_filename=manual_filename.strip() if has_manual else None,
                    rename_source=source,
                    force=force_flag,
                    move_to_dir=move_to_dir,
                )
                if result.get("ok") and result.get("changed"):
                    record_user_event(
                        conn,
                        action_type="file_renamed",
                        category="renames",
                        media_id=media_id,
                        summary=f"Renamed “{result['old_filename']}” → “{result['new_filename']}”",
                    )
            status_code = 200 if result["ok"] else (409 if result.get("code") == "ALREADY_RENAMED" else 422)
            self._send_json(status_code, result)
            return True

        # Revert a file's physical filename (and original/previous folder if moved) (US-4.4, US-17.1).
        media_id = self._read_path_id(path, "/api/media/", "/revert-rename")
        if media_id is not None:
            to_original = bool(body.get("to_original", False))
            restore_location = bool(body.get("restore_location", True))
            history_id = body.get("history_id")
            manual_filename = body.get("manual_filename")
            with db_session() as conn:
                media = conn.execute(
                    "SELECT * FROM media WHERE id = ? AND missing = 0 AND recycled = 0",
                    (media_id,),
                ).fetchone()
                if not media:
                    self._send_json(404, {"error": "Media file was not found."})
                    return True

                restore_dir: Path | None = None
                if isinstance(manual_filename, str) and manual_filename.strip():
                    target_name = manual_filename.strip()
                elif to_original:
                    target_name = media["original_filename"] or media["filename"]
                    if restore_location and media["original_path"]:
                        restore_dir = Path(str(media["original_path"])).parent
                elif isinstance(history_id, int) or (
                    isinstance(history_id, str) and str(history_id).isdigit()
                ):
                    h_row = conn.execute(
                        "SELECT old_filename, old_path FROM file_rename_history WHERE id = ? AND media_id = ?",
                        (int(history_id), media_id),
                    ).fetchone()
                    if not h_row:
                        self._send_json(404, {"error": "Rename history entry was not found."})
                        return True
                    target_name = h_row["old_filename"]
                    if restore_location and h_row["old_path"]:
                        restore_dir = Path(str(h_row["old_path"])).parent
                else:
                    latest = conn.execute(
                        "SELECT old_filename, old_path FROM file_rename_history "
                        "WHERE media_id = ? ORDER BY id DESC LIMIT 1",
                        (media_id,),
                    ).fetchone()
                    if latest:
                        target_name = latest["old_filename"]
                        if restore_location and latest["old_path"]:
                            restore_dir = Path(str(latest["old_path"])).parent
                    else:
                        target_name = media["original_filename"] or media["filename"]
                        if restore_location and media["original_path"]:
                            restore_dir = Path(str(media["original_path"])).parent

                result = execute_media_rename(
                    conn,
                    media_id,
                    target_filename=target_name,
                    rename_source="revert",
                    force=True,
                    restore_directory=restore_dir,
                )
            self._send_json(200 if result["ok"] else 422, result)
            return True

                # Record or restore a persistent 'Not Duplicate' pair decision (Feature F-55: US-55.3 & CS-08).
        if path == "/api/duplicates/decision":
            act = str(body.get("action") or "ignore").strip().lower()
            raw_mids = body.get("media_ids")
            mids_list: list[int] = []
            if isinstance(raw_mids, list):
                mids_list = [int(x) for x in raw_mids if isinstance(x, int) or str(x).isdigit()]
            elif body.get("media_id_a") is not None and body.get("media_id_b") is not None:
                mids_list = [int(body["media_id_a"]), int(body["media_id_b"])]
            raw_dec_id = body.get("decision_id")
            dec_id = int(raw_dec_id) if (isinstance(raw_dec_id, int) or (isinstance(raw_dec_id, str) and str(raw_dec_id).isdigit())) else None
            with db_session() as conn:
                res = apply_duplicate_pair_decision(
                    conn,
                    action=act,
                    media_ids=mids_list,
                    decision_id=dec_id,
                )
            self._send_json(200, res)
            return True

        # Bulk-apply a selected action across all currently filtered duplicate groups (Feature F-63).
        if path == "/api/duplicates/resolve-batch":
            act = str(body.get("action") or "keep_checked").strip().lower()
            raw_groups = body.get("groups")
            groups_list = raw_groups if isinstance(raw_groups, list) else None
            merge_meta = bool(body.get("merge_metadata", True))
            dup_mode = str(body.get("mode") or "exact").strip().lower()
            dup_type = str(body.get("media_type") or "").strip().lower()
            dup_q = str(body.get("q") or "").strip()
            cat_id = parse_catalog_id_param(str(body.get("catalog_id") or ""))
            try:
                min_sim = float(body.get("min_similarity", 85.0))
            except (TypeError, ValueError):
                min_sim = 85.0
            inc_sub = bool(body.get("include_subclips", True))
            k_pref = str(body.get("keeper_pref") or "quality_first").strip().lower()

            with db_session() as conn:
                res = resolve_duplicate_groups_batch(
                    conn,
                    action=act,
                    groups=groups_list,
                    merge_metadata=merge_meta,
                    mode=dup_mode,
                    media_type=dup_type,
                    search_q=dup_q,
                    catalog_id=cat_id,
                    min_similarity=min_sim,
                    include_subclips=inc_sub,
                    keeper_pref=k_pref,
                )
            self._send_json(200, res)
            return True

        # Resolve a duplicate group by keeping 1+ selected copies (or recycling all with confirmation),
        # optionally merging tags/favorites/reactions/comments, and moving redundant copies safely
        # into the local Recycle Bin (Features F-16 & F-56: US-56.3).
        if path == "/api/duplicates/resolve":
            raw_keep = body.get("keep_media_id")
            raw_keep_list = body.get("keep_media_ids")
            recycle_all = bool(body.get("recycle_all", False))
            raw_rec_list = body.get("recycle_media_ids", [])
            merge_meta = bool(body.get("merge_metadata", True))
            res_mode = str(body.get("mode") or "manual").strip()

            keep_ids: list[int] = []
            if isinstance(raw_keep_list, list):
                keep_ids = [int(x) for x in raw_keep_list if isinstance(x, int) or str(x).isdigit()]
            elif isinstance(raw_keep, int) or (isinstance(raw_keep, str) and str(raw_keep).isdigit()):
                keep_ids = [int(raw_keep)]

            if not recycle_all and not keep_ids:
                self._send_json(400, {"error": "Select at least one copy to keep, or confirm Recycle All."})
                return True
            if not isinstance(raw_rec_list, list) or not raw_rec_list:
                self._send_json(400, {"error": "Provide recycle_media_ids to move to the Recycle Bin."})
                return True
            rec_ids = [int(x) for x in raw_rec_list if isinstance(x, int) or str(x).isdigit()]

            raw_offsets = body.get("time_offsets")
            offsets_dict: dict[int, float] = {}
            if isinstance(raw_offsets, dict):
                for k, v in raw_offsets.items():
                    if str(k).isdigit() and isinstance(v, (int, float)):
                        offsets_dict[int(k)] = float(v)

            with db_session() as conn:
                res = resolve_duplicate_group(
                    conn,
                    keep_media_id=keep_ids[0] if keep_ids else None,
                    keep_media_ids=keep_ids,
                    recycle_media_ids=rec_ids,
                    merge_metadata=merge_meta,
                    recycle_all=recycle_all,
                    time_offsets=offsets_dict,
                    resolution_mode=res_mode,
                )
            self._send_json(200, res)
            return True

        # Batch rename / optional move / Force Re-Rename selected or filtered items (US-4.5.2, F-17).
        if path == "/api/renames/batch":
            rename_all = bool(body.get("rename_all", False))
            force_flag = bool(body.get("force", False))
            move_to_dir = body.get("move_to_dir")
            if move_to_dir is not None and not isinstance(move_to_dir, str):
                self._send_json(400, {"error": "move_to_dir must be a string path."})
                return True
            raw_ids = body.get("media_ids", [])
            overrides = body.get("overrides", {})
            if not isinstance(overrides, dict):
                overrides = {}

            with db_session() as conn:
                if rename_all:
                    filters = body.get("filters", {}) if isinstance(body.get("filters"), dict) else {}
                    scope = str(filters.get("scope", "unrenamed")).lower()
                    where_sql = (
                        " FROM media m WHERE m.missing = 0 AND m.recycled = 0 "
                        "AND EXISTS (SELECT 1 FROM media_tags mt WHERE mt.media_id = m.id)"
                    )
                    args: list[Any] = []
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
                    tag_val = str(filters.get("tag", ""))
                    if tag_val.isdigit():
                        where_sql += (
                            " AND EXISTS (SELECT 1 FROM media_tags mt "
                            "WHERE mt.media_id = m.id AND mt.tag_id = ?)"
                        )
                        args.append(int(tag_val))
                    mtype = str(filters.get("media_type", "")).lower()
                    if mtype in {"image", "video"}:
                        where_sql += " AND m.media_type = ?"
                        args.append(mtype)
                    ext = str(filters.get("extension", "")).lower().strip()
                    if ext:
                        if not ext.startswith("."):
                            ext = "." + ext
                        if not re.fullmatch(r"\.[a-z0-9]{1,12}", ext):
                            self._send_json(400, {"error": "Invalid file extension filter."})
                            return True
                        where_sql += " AND m.extension = ?"
                        args.append(ext)
                    orig_q = str(filters.get("orig_q", "")).strip()
                    if orig_q:
                        c_sql, c_args = build_original_filename_filter_sql(
                            str(filters.get("orig_op", "contains")), orig_q
                        )
                        where_sql += c_sql
                        args.extend(c_args)

                    rows = conn.execute(
                        "SELECT m.*" + where_sql + " ORDER BY m.path COLLATE NOCASE",
                        args,
                    ).fetchall()
                    if scope in {"out_of_sync", "force_out_of_sync"}:
                        tag_map = load_tag_map(conn)
                        target_ids = [
                            int(r["id"])
                            for r in rows
                            if not compute_media_rename_plan(conn, r, tag_map)["already_matches"]
                        ]
                    else:
                        target_ids = [int(r["id"]) for r in rows]
                else:
                    if not isinstance(raw_ids, list) or not raw_ids:
                        self._send_json(400, {"error": "Select at least one file to rename."})
                        return True
                    target_ids = [
                        int(x) for x in raw_ids if isinstance(x, int) or str(x).isdigit()
                    ]

                succeeded: list[dict[str, Any]] = []
                skipped: list[dict[str, Any]] = []
                failed: list[dict[str, Any]] = []

                for mid in target_ids:
                    ov = overrides.get(str(mid)) or overrides.get(mid)
                    has_ov = isinstance(ov, str) and bool(ov.strip())
                    try:
                        res = execute_media_rename(
                            conn,
                            mid,
                            target_filename=ov.strip() if has_ov else None,
                            rename_source="manual_override" if has_ov else ("force_batch" if force_flag else "batch"),
                            force=force_flag,
                            move_to_dir=move_to_dir,
                        )
                        if res["ok"]:
                            if res["changed"]:
                                succeeded.append(res)
                            else:
                                skipped.append(res)
                        else:
                            failed.append(res)
                    except LookupError as exc:
                        failed.append({"ok": False, "media_id": mid, "error": str(exc)})

            self._send_json(
                200,
                {
                    "ok": len(failed) == 0,
                    "renamed_count": len(succeeded),
                    "skipped_count": len(skipped),
                    "failed_count": len(failed),
                    "succeeded": succeeded,
                    "failed": failed,
                },
            )
            return True

        # Clear manual paused-frame thumbnail override flag (US-5.4).
        media_id = self._read_path_id(path, "/api/media/", "/thumbnail/clear-manual")
        if media_id is not None:
            with db_session() as conn:
                media = conn.execute(
                    "SELECT * FROM media WHERE id = ? AND missing = 0", (media_id,)
                ).fetchone()
                if not media:
                    self._send_json(404, {"error": "Media file was not found."})
                    return True
                conn.execute(
                    "UPDATE media SET thumbnail_is_manual = 0 WHERE id = ?",
                    (media_id,),
                )
                refreshed = conn.execute("SELECT * FROM media WHERE id = ?", (media_id,)).fetchone()
            self._send_json(200, {"ok": True, **format_thumbnail_fields(refreshed)})
            return True

        # Save ~400px video thumbnail from middle frame (US-5.1–5.3) or paused frame (US-5.4).
        media_id = self._read_path_id(path, "/api/media/", "/thumbnail")
        if media_id is not None:
            data_url = str(body.get("image_data_url", "")).strip()
            is_manual = bool(body.get("is_manual", False))
            raw_frame = body.get("frame_sec")
            frame_sec = float(raw_frame) if isinstance(raw_frame, (int, float)) else None

            with db_session() as conn:
                media = conn.execute(
                    "SELECT id, media_type, thumbnail_file, thumbnail_is_manual, "
                    "thumbnail_frame_sec, thumbnail_width, thumbnail_height, thumbnail_updated_at "
                    "FROM media WHERE id = ? AND missing = 0",
                    (media_id,),
                ).fetchone()
                if not media:
                    self._send_json(404, {"error": "Media file was not found."})
                    return True
                if media["media_type"] != "video":
                    self._send_json(400, {"error": "Thumbnails are generated for video files only."})
                    return True

                # Never overwrite a user's manual paused-frame override with an auto capture.
                if not is_manual and media["thumbnail_is_manual"] and media["thumbnail_file"]:
                    if (config.THUMBNAILS_DIR / media["thumbnail_file"]).is_file():
                        self._send_json(
                            200,
                            {
                                "ok": True,
                                "preserved_manual": True,
                                **format_thumbnail_fields(media),
                            },
                        )
                        return True

                if not data_url:
                    ff_info = try_ffmpeg_middle_thumbnail(conn, media_id)
                    if ff_info:
                        self._send_json(200, {"ok": True, **ff_info})
                    else:
                        self._send_json(
                            400,
                            {"error": "Provide image_data_url from the local video canvas."},
                        )
                    return True

                m = re.match(r"^data:image/(?:jpeg|jpg|png);base64,(.+)$", data_url, re.DOTALL)
                if not m:
                    self._send_json(
                        400,
                        {"error": "Thumbnail must be a base64-encoded JPEG or PNG data URL."},
                    )
                    return True
                try:
                    raw_bytes = base64.b64decode(m.group(1), validate=True)
                except (binascii.Error, ValueError):
                    self._send_json(400, {"error": "Invalid base64 thumbnail data."})
                    return True
                if len(raw_bytes) > 3_500_000:
                    self._send_json(400, {"error": "Thumbnail payload exceeds 3.5 MB limit."})
                    return True

                saved_info = save_thumbnail_bytes(
                    conn,
                    media_id,
                    raw_bytes,
                    frame_sec=frame_sec,
                    is_manual=is_manual,
                )
            self._send_json(200, {"ok": True, **saved_info})
            return True
        return False
