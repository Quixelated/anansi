"""Saved Smart Filter Presets (F-21) & Local JSON/CSV Snapshot Export/Import (F-19)."""

from __future__ import annotations

import base64
import binascii
import csv
import io
import json
import os
import sqlite3
from pathlib import Path
from typing import Any

from . import config
from .catalogs import build_catalog_filter_sql, ensure_catalog_for_root
from .comments import load_comment_counts_for_media_ids
from .db import utc_now
from .face_engine import EMBEDDING_BYTE_LEN, save_face_crop_bytes
from .face_matching import load_confirmed_people_for_media_ids, recompute_person_centroids_for_ids
from .media_details import normalize_custom_details_input, parse_custom_details_json
from .reactions import load_reactions_for_media_ids
from .scanner import local_storage_check
from .relationships import create_or_get_relationship, create_people_group, list_relationships_data
from .tags import backfill_ancestors_for_tag, enrich_tags_for_api, load_tag_map, load_tags_for_media_ids, parse_optional_abbreviation, parse_optional_priority
from .thumbnails import load_storyboards_for_media_ids, save_storyboard_frames, save_thumbnail_bytes
from .users import get_active_username, record_user_event


# ---------------------------------------------------------------------------
# Feature F-21: Saved Smart Filter Presets
# ---------------------------------------------------------------------------


def list_filter_presets(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    """Return all saved Smart Filter Presets ordered with pinned presets first."""
    rows = conn.execute(
        """SELECT id, name, scope, pinned, config_json, created_by, created_at, updated_at
           FROM filter_presets
           ORDER BY pinned DESC, name COLLATE NOCASE ASC, id ASC"""
    ).fetchall()
    out: list[dict[str, Any]] = []
    for r in rows:
        try:
            cfg = json.loads(r["config_json"] or "{}")
        except json.JSONDecodeError:
            cfg = {}
        out.append(
            {
                "id": int(r["id"]),
                "name": r["name"],
                "scope": r["scope"],
                "pinned": bool(r["pinned"]),
                "config": cfg if isinstance(cfg, dict) else {},
                "created_by": r["created_by"],
                "created_at": r["created_at"],
                "updated_at": r["updated_at"],
            }
        )
    return out


def save_filter_preset(
    conn: sqlite3.Connection,
    *,
    name: str,
    scope: str = "all",
    pinned: bool = True,
    filter_config: dict[str, Any],
) -> dict[str, Any]:
    """Create or update a named Smart Filter Preset in SQLite (US-21.1)."""
    clean_name = str(name or "").strip()
    if not clean_name:
        raise ValueError("Preset name is required.")
    if len(clean_name) > 80:
        raise ValueError("Preset name must be 80 characters or fewer.")

    clean_scope = scope.strip().lower() if scope else "all"
    if clean_scope not in {"all", "assign", "library"}:
        clean_scope = "all"

    if not isinstance(filter_config, dict):
        raise ValueError("Filter preset configuration must be a JSON object.")

    encoded = json.dumps(filter_config, separators=(",", ":"), ensure_ascii=False)
    if len(encoded) > 16_000:
        raise ValueError("Filter preset configuration is too large.")

    now = utc_now()
    creator = get_active_username(conn)
    existing = conn.execute(
        "SELECT id FROM filter_presets WHERE name = ? COLLATE NOCASE",
        (clean_name,),
    ).fetchone()

    if existing:
        pid = int(existing["id"])
        conn.execute(
            """UPDATE filter_presets
               SET scope = ?, pinned = ?, config_json = ?, updated_at = ?
               WHERE id = ?""",
            (clean_scope, 1 if pinned else 0, encoded, now, pid),
        )
    else:
        cur = conn.execute(
            """INSERT INTO filter_presets(
                   name, scope, pinned, config_json, created_by, created_at, updated_at
               ) VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (clean_name, clean_scope, 1 if pinned else 0, encoded, creator, now, now),
        )
        pid = int(cur.lastrowid)

    record_user_event(
        conn,
        action_type="preset_saved",
        category="system",
        summary=f"Saved Smart Filter Preset “{clean_name}” ({clean_scope})",
        payload={"preset_id": pid, "name": clean_name, "scope": clean_scope},
    )
    return next(p for p in list_filter_presets(conn) if p["id"] == pid)


def toggle_pin_filter_preset(conn: sqlite3.Connection, preset_id: int, pinned: bool) -> dict[str, Any]:
    """Pin or unpin a saved Smart Filter Preset."""
    existing = conn.execute("SELECT id, name FROM filter_presets WHERE id = ?", (preset_id,)).fetchone()
    if not existing:
        raise LookupError(f"Filter preset #{preset_id} was not found.")
    conn.execute(
        "UPDATE filter_presets SET pinned = ?, updated_at = ? WHERE id = ?",
        (1 if pinned else 0, utc_now(), preset_id),
    )
    return next(p for p in list_filter_presets(conn) if p["id"] == preset_id)


def delete_filter_preset(conn: sqlite3.Connection, preset_id: int) -> dict[str, Any]:
    """Delete a saved Smart Filter Preset."""
    existing = conn.execute("SELECT id, name FROM filter_presets WHERE id = ?", (preset_id,)).fetchone()
    if not existing:
        raise LookupError(f"Filter preset #{preset_id} was not found.")
    pname = existing["name"]
    conn.execute("DELETE FROM filter_presets WHERE id = ?", (preset_id,))
    record_user_event(
        conn,
        action_type="preset_deleted",
        category="system",
        summary=f"Deleted Smart Filter Preset “{pname}”",
        payload={"preset_id": preset_id, "name": pname},
    )
    return {"ok": True, "deleted_id": preset_id, "name": pname}


# ---------------------------------------------------------------------------
# Feature F-19: Local JSON/CSV Multi-Catalog & Taxonomy Snapshot Export/Import
# ---------------------------------------------------------------------------


def list_local_exports() -> list[dict[str, Any]]:
    """List local JSON/CSV export files stored under `data/exports/`."""
    if not config.EXPORTS_DIR.is_dir():
        return []
    files: list[dict[str, Any]] = []
    for f in sorted(config.EXPORTS_DIR.iterdir(), key=lambda p: p.stat().st_mtime, reverse=True):
        if f.is_file() and f.suffix.lower() in {".json", ".csv"}:
            st = f.stat()
            files.append(
                {
                    "filename": f.name,
                    "path": str(f),
                    "format": f.suffix.lstrip(".").upper(),
                    "size_bytes": st.st_size,
                    "mtime_ns": st.st_mtime_ns,
                }
            )
    return files[:50]


def _encode_thumb_data_url(thumb_filename: str) -> str | None:
    if not thumb_filename:
        return None
    tpath = (config.THUMBNAILS_DIR / thumb_filename).resolve(strict=False)
    try:
        tpath.relative_to(config.THUMBNAILS_DIR.resolve(strict=False))
    except ValueError:
        return None
    if not tpath.is_file():
        return None
    mime = "image/png" if tpath.suffix.lower() == ".png" else "image/jpeg"
    b64 = base64.b64encode(tpath.read_bytes()).decode("ascii")
    return f"data:{mime};base64,{b64}"


def export_snapshot_json(
    conn: sqlite3.Connection,
    *,
    include_media: bool = True,
    include_comments: bool = True,
    include_presets: bool = True,
    include_thumbnails: bool = True,
) -> dict[str, Any]:
    """Export tag hierarchies, priorities, Collection flags, catalogs, presets, media & thumbnails to local JSON (US-19.1 & US-47.2)."""
    tag_map = load_tag_map(conn)
    enriched_tags = enrich_tags_for_api(tag_map)
    catalogs = [
        dict(r)
        for r in conn.execute("SELECT * FROM catalogs ORDER BY name COLLATE NOCASE ASC").fetchall()
    ]
    presets = list_filter_presets(conn) if include_presets else []
    rel_snapshot = list_relationships_data(conn)
    people_groups_out = rel_snapshot["groups"]
    relationships_out = rel_snapshot["relationships"]
    tag_relations_out = [
        {
            "tag_a": tag_map[int(r["tag_id_a"])]["name"],
            "tag_b": tag_map[int(r["tag_id_b"])]["name"],
            "created_at": r["created_at"],
        }
        for r in conn.execute("SELECT tag_id_a, tag_id_b, created_at FROM tag_relations ORDER BY tag_id_a ASC, tag_id_b ASC").fetchall()
        if int(r["tag_id_a"]) in tag_map and int(r["tag_id_b"]) in tag_map
    ]

    media_records: list[dict[str, Any]] = []
    if include_media:
        m_rows = conn.execute(
            """SELECT m.*, COALESCE(c.name, '') AS catalog_name
               FROM media m
               LEFT JOIN catalogs c ON c.id = m.catalog_id
               WHERE m.missing = 0 AND m.recycled = 0
               ORDER BY m.path COLLATE NOCASE ASC"""
        ).fetchall()
        mids = [int(r["id"]) for r in m_rows]
        tags_by_mid = load_tags_for_media_ids(conn, mids)
        reactions_by_mid = load_reactions_for_media_ids(conn, mids)
        storyboards_by_mid = load_storyboards_for_media_ids(conn, mids) if include_thumbnails else {}
        video_sigs_by_mid: dict[int, list[dict[str, Any]]] = {}
        if mids:
            ph_v = ",".join("?" for _ in mids)
            vs_rows = conn.execute(
                f"""SELECT media_id, sample_kind, slot_index, frame_sec, dhash_hex, phash_hex,
                           luma_mean, luma_std, is_dark, created_at
                    FROM media_video_signatures
                    WHERE media_id IN ({ph_v})
                    ORDER BY media_id ASC, sample_kind ASC, slot_index ASC""",
                mids,
            ).fetchall()
            for vsr in vs_rows:
                d_vs = dict(vsr)
                vmid = int(d_vs.pop("media_id"))
                video_sigs_by_mid.setdefault(vmid, []).append(d_vs)

        faces_by_mid: dict[int, list[dict[str, Any]]] = {}
        if mids:
            ph_f = ",".join("?" for _ in mids)
            f_rows = conn.execute(
                f"""SELECT mf.*, COALESCE(p.name, '') AS person_name
                    FROM media_faces mf
                    LEFT JOIN persons p ON p.id = mf.person_id
                    WHERE mf.media_id IN ({ph_f})
                    ORDER BY mf.media_id ASC, mf.id ASC""",
                mids,
            ).fetchall()
            for fr in f_rows:
                fmid = int(fr["media_id"])
                crop_durl = None
                cfile = str(fr["crop_file"] or "")
                if include_thumbnails and cfile and (config.FACE_CROPS_DIR / cfile).is_file():
                    ext_mime = "image/png" if cfile.lower().endswith(".png") else "image/jpeg"
                    crop_durl = f"data:{ext_mime};base64," + base64.b64encode((config.FACE_CROPS_DIR / cfile).read_bytes()).decode("ascii")
                raw_eb = bytes(fr["embedding_blob"])
                faces_by_mid.setdefault(fmid, []).append(
                    {
                        "person_name": fr["person_name"] or "",
                        "assignment_state": fr["assignment_state"],
                        "frame_sec": fr["frame_sec"],
                        "bbox_x": float(fr["bbox_x"]),
                        "bbox_y": float(fr["bbox_y"]),
                        "bbox_w": float(fr["bbox_w"]),
                        "bbox_h": float(fr["bbox_h"]),
                        "confidence": float(fr["confidence"]),
                        "detector_tier": fr["detector_tier"],
                        "embedding_b64": base64.b64encode(raw_eb).decode("ascii") if len(raw_eb) == EMBEDDING_BYTE_LEN else "",
                        "crop_data_url": crop_durl,
                    }
                )

        comments_by_mid: dict[int, list[dict[str, Any]]] = {}
        if include_comments and mids:
            ph = ",".join("?" for _ in mids)
            c_rows = conn.execute(
                f"SELECT media_id, username, comment_text, video_time_sec, created_at FROM media_comments WHERE media_id IN ({ph}) ORDER BY id ASC",
                mids,
            ).fetchall()
            for cr in c_rows:
                comments_by_mid.setdefault(int(cr["media_id"]), []).append(dict(cr))

        exported_thumbs_total = 0
        for r in m_rows:
            mid = int(r["id"])
            thumb_bundle: dict[str, Any] | None = None
            sb_bundle: list[dict[str, Any]] = []
            if include_thumbnails:
                cover_url = _encode_thumb_data_url(str(r["thumbnail_file"] or ""))
                if cover_url:
                    thumb_bundle = {
                        "image_data_url": cover_url,
                        "frame_sec": r["thumbnail_frame_sec"],
                        "is_manual": bool(r["thumbnail_is_manual"]),
                    }
                    exported_thumbs_total += 1
                for sb in storyboards_by_mid.get(mid, []):
                    sb_fname = f"media_{mid}_sb_{sb['slot_index']}.png" if ".png" in sb["url"] else f"media_{mid}_sb_{sb['slot_index']}.jpg"
                    sb_url = _encode_thumb_data_url(sb_fname)
                    if sb_url:
                        sb_bundle.append({"frame_sec": sb["frame_sec"], "image_data_url": sb_url})

            media_records.append(
                {
                    "id": mid,
                    "catalog_name": r["catalog_name"] or "",
                    "filename": r["filename"],
                    "original_filename": r["original_filename"] or r["filename"],
                    "display_name": r["display_name"] or r["filename"],
                    "media_type": r["media_type"],
                    "extension": r["extension"],
                    "size_bytes": int(r["size_bytes"]),
                    "is_favorite": bool(r["is_favorite"]),
                    "heart_count": int(r["heart_count"] or 0),
                    "reactions": reactions_by_mid.get(mid, []),
                    "tags": [t["name"] for t in tags_by_mid.get(mid, [])],
                    "comments": comments_by_mid.get(mid, []),
                    "notes": r["notes"] or "",
                    "creator_credit": r["creator_credit"] or "",
                    "source_origin": r["source_origin"] or "",
                    "recorded_date": r["recorded_date"] or "",
                    "location_label": r["location_label"] or "",
                    "custom_details": parse_custom_details_json(r["custom_details_json"]),
                    "faces": faces_by_mid.get(mid, []),
                    "thumbnail": thumb_bundle,
                    "storyboard_frames": sb_bundle,
                    "mtime_ns": int(r["mtime_ns"]),
                    "video_specs": {
                        "duration_sec": r["duration_sec"],
                        "video_width": r["video_width"],
                        "video_height": r["video_height"],
                        "video_fps": r["video_fps"],
                        "video_bitrate_kbps": r["video_bitrate_kbps"],
                        "video_codec": r["video_codec"] or "",
                        "audio_codec": r["audio_codec"] or "",
                        "video_sig_mtime_ns": r["video_sig_mtime_ns"],
                    } if r["media_type"] == "video" else None,
                    "video_signatures": video_sigs_by_mid.get(mid, []) if r["media_type"] == "video" else [],
                    "parent_folder": r["parent_folder"] or "",
                    "path": r["path"],
                }
            )

    duplicate_decisions_out: list[dict[str, Any]] = []
    dd_rows = conn.execute(
        """SELECT dd.decision, dd.decided_by, dd.created_at,
                  ma.path AS path_a, COALESCE(ma.original_filename, ma.filename, '') AS orig_a,
                  mb.path AS path_b, COALESCE(mb.original_filename, mb.filename, '') AS orig_b
           FROM duplicate_decisions dd
           JOIN media ma ON ma.id = dd.media_id_a
           JOIN media mb ON mb.id = dd.media_id_b
           ORDER BY dd.id ASC"""
    ).fetchall()
    for ddr in dd_rows:
        duplicate_decisions_out.append(dict(ddr))

    persons_out: list[dict[str, Any]] = [
        dict(r)
        for r in conn.execute(
            """SELECT p.name, p.notes, COALESCE(t.name, '') AS linked_tag_name, p.created_at
               FROM persons p
               LEFT JOIN tags t ON t.id = p.linked_tag_id
               ORDER BY p.name COLLATE NOCASE ASC"""
        ).fetchall()
    ]
    face_decisions_out: list[dict[str, Any]] = [
        dict(r)
        for r in conn.execute(
            """SELECT fd.decision, fd.decided_by, fd.created_at, p.name AS person_name,
                      m.path AS media_path, COALESCE(m.original_filename, m.filename, '') AS orig_filename,
                      mf.frame_sec, mf.bbox_x, mf.bbox_y, mf.bbox_w, mf.bbox_h
               FROM face_decisions fd
               JOIN persons p ON p.id = fd.person_id
               JOIN media_faces mf ON mf.id = fd.face_id
               JOIN media m ON m.id = mf.media_id
               ORDER BY fd.id ASC"""
        ).fetchall()
    ]
    total_exported_sigs = sum(len(m.get("video_signatures") or []) for m in media_records)
    total_exported_faces = sum(len(m.get("faces") or []) for m in media_records)
    exported_at = utc_now()
    snapshot = {
        "schema": "anansi-snapshot-v1",
        "exported_at": exported_at,
        "exported_by": get_active_username(conn),
        "counts": {
            "tags": len(enriched_tags),
            "tag_relations": len(tag_relations_out),
            "people_groups": len(people_groups_out),
            "relationships": len(relationships_out),
            "catalogs": len(catalogs),
            "filter_presets": len(presets),
            "persons": len(persons_out),
            "faces": total_exported_faces,
            "face_decisions": len(face_decisions_out),
            "media": len(media_records),
            "thumbnails": exported_thumbs_total if include_media else 0,
            "video_signatures": total_exported_sigs,
            "duplicate_decisions": len(duplicate_decisions_out),
        },
        "tags": enriched_tags,
        "tag_relations": tag_relations_out,
        "people_groups": people_groups_out,
        "relationships": relationships_out,
        "catalogs": catalogs,
        "filter_presets": presets,
        "persons": persons_out,
        "face_decisions": face_decisions_out,
        "duplicate_decisions": duplicate_decisions_out,
        "media": media_records,
    }

    config.EXPORTS_DIR.mkdir(parents=True, exist_ok=True)
    stamp = exported_at.replace(":", "-").replace("+", "_")
    out_path = config.EXPORTS_DIR / f"anansi_snapshot_{stamp}.json"
    json_text = json.dumps(snapshot, indent=2, ensure_ascii=False) + "\n"
    out_path.write_text(json_text, encoding="utf-8")

    record_user_event(
        conn,
        action_type="snapshot_exported",
        category="system",
        summary=(
            f"Exported JSON snapshot ({len(enriched_tags)} tags, {len(catalogs)} catalogs, "
            f"{len(media_records)} files) -> {out_path.name}"
        ),
        payload={"filename": out_path.name, **snapshot["counts"]},
    )
    return {
        "ok": True,
        "filename": out_path.name,
        "path": str(out_path),
        "counts": snapshot["counts"],
        "json_text": json_text,
    }


def export_catalog_csv(
    conn: sqlite3.Connection,
    *,
    catalog_id: int | None = None,
) -> dict[str, Any]:
    """Export active media catalog metadata (tags, favorites, reactions, comments, paths) to local CSV (US-19.1)."""
    cat_sql, cat_args = build_catalog_filter_sql(catalog_id, table_alias="m")
    rows = conn.execute(
        f"""SELECT m.*, COALESCE(c.name, '') AS catalog_name
            FROM media m
            LEFT JOIN catalogs c ON c.id = m.catalog_id
            WHERE m.missing = 0 AND m.recycled = 0{cat_sql}
            ORDER BY m.path COLLATE NOCASE ASC""",
        cat_args,
    ).fetchall()

    mids = [int(r["id"]) for r in rows]
    tags_by_mid = load_tags_for_media_ids(conn, mids)
    reactions_by_mid = load_reactions_for_media_ids(conn, mids)
    comments_by_mid = load_comment_counts_for_media_ids(conn, mids)
    people_by_mid = load_confirmed_people_for_media_ids(conn, mids)

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        [
            "id", "catalog", "filename", "original_filename", "display_name",
            "media_type", "extension", "size_bytes", "is_favorite", "heart_count",
            "custom_reactions", "tags", "relationships", "people", "comment_count", "notes", "creator_credit",
            "source_origin", "recorded_date", "location_label", "custom_details",
            "parent_folder", "path",
        ]
    )
    for r in rows:
        mid = int(r["id"])
        item_tags_csv = tags_by_mid.get(mid, [])
        tags_str = "; ".join(t["name"] for t in item_tags_csv)
        rels_str = "; ".join(t["name"] for t in item_tags_csv if t.get("is_relationship") or str(t["name"]).startswith("Rel-"))
        react_str = "; ".join(f"{x['emoji']}:{x['count']}" for x in reactions_by_mid.get(mid, []))
        writer.writerow(
            [
                mid,
                r["catalog_name"] or "",
                r["filename"],
                r["original_filename"] or r["filename"],
                r["display_name"] or r["filename"],
                r["media_type"],
                r["extension"],
                int(r["size_bytes"]),
                int(r["is_favorite"]),
                int(r["heart_count"] or 0),
                react_str,
                tags_str,
                rels_str,
                "; ".join(p["name"] for p in people_by_mid.get(mid, [])),
                comments_by_mid.get(mid, 0),
                r["notes"] or "",
                r["creator_credit"] or "",
                r["source_origin"] or "",
                r["recorded_date"] or "",
                r["location_label"] or "",
                "; ".join(f"{d['key']}={d['value']}" for d in parse_custom_details_json(r["custom_details_json"])),
                r["parent_folder"] or "",
                r["path"],
            ]
        )

    csv_text = buf.getvalue()
    config.EXPORTS_DIR.mkdir(parents=True, exist_ok=True)
    stamp = utc_now().replace(":", "-").replace("+", "_")
    out_path = config.EXPORTS_DIR / f"anansi_catalog_{stamp}.csv"
    out_path.write_text(csv_text, encoding="utf-8-sig")

    record_user_event(
        conn,
        action_type="csv_exported",
        category="system",
        summary=f"Exported CSV catalog ({len(rows)} rows) -> {out_path.name}",
        payload={"filename": out_path.name, "row_count": len(rows), "catalog_id": catalog_id},
    )
    return {
        "ok": True,
        "filename": out_path.name,
        "path": str(out_path),
        "row_count": len(rows),
        "csv_text": csv_text,
    }


def preview_or_import_snapshot_json(
    conn: sqlite3.Connection,
    snapshot_obj: dict[str, Any],
    *,
    dry_run: bool = True,
) -> dict[str, Any]:
    """Dry-run conflict preview or live import of a saved `.json` taxonomy/catalog/preset snapshot (US-19.2)."""
    if not isinstance(snapshot_obj, dict):
        raise ValueError("Snapshot payload must be a JSON object.")

    raw_tags = snapshot_obj.get("tags", [])
    raw_catalogs = snapshot_obj.get("catalogs", [])
    raw_presets = snapshot_obj.get("filter_presets", [])
    if not isinstance(raw_tags, list) or not isinstance(raw_catalogs, list) or not isinstance(raw_presets, list):
        raise ValueError("Snapshot JSON must contain list fields for 'tags', 'catalogs', and 'filter_presets'.")

    existing_tags = {
        str(r["name"]).lower(): dict(r)
        for r in conn.execute("SELECT id, name, abbreviation, priority, parent_id, is_collection FROM tags").fetchall()
    }
    occupied_prios = {
        int(r["priority"]): r["name"]
        for r in conn.execute("SELECT name, priority FROM tags WHERE priority IS NOT NULL").fetchall()
    }
    occupied_abbrevs = {
        str(r["abbreviation"]).strip().lower(): r["name"]
        for r in conn.execute(
            "SELECT name, abbreviation FROM tags WHERE abbreviation IS NOT NULL AND TRIM(abbreviation) != ''"
        ).fetchall()
    }
    existing_catalog_keys = {
        str(r["root_key"]): r["name"]
        for r in conn.execute("SELECT name, root_key FROM catalogs").fetchall()
    }
    existing_preset_names = {
        str(r["name"]).lower()
        for r in conn.execute("SELECT name FROM filter_presets").fetchall()
    }

    tags_to_create: list[dict[str, Any]] = []
    tags_existing: list[dict[str, Any]] = []
    priority_conflicts: list[dict[str, Any]] = []

    for rt in raw_tags:
        if not isinstance(rt, dict):
            continue
        tname = str(rt.get("name", "")).strip()
        if not tname:
            continue
        raw_p = parse_optional_priority(rt.get("priority")) if rt.get("priority") is not None else None
        if tname.lower() in existing_tags:
            tags_existing.append({"name": tname, "reason": "Tag already exists (will preserve existing tag)"})
        else:
            conflict_owner = occupied_prios.get(raw_p) if raw_p is not None else None
            if conflict_owner:
                priority_conflicts.append(
                    {
                        "tag_name": tname,
                        "priority": raw_p,
                        "conflicts_with": conflict_owner,
                        "resolution": "Imported without priority so existing priority is untouched",
                    }
                )
            tags_to_create.append(
                {
                    "name": tname,
                    "priority": None if conflict_owner else raw_p,
                    "parent_name": str(rt.get("parent_name") or "").strip() or None,
                    "is_collection": bool(rt.get("is_collection", False)),
                    "last_used_at": str(rt.get("last_used_at") or "").strip() or None,
                    "abbreviation": (
                        parse_optional_abbreviation(rt.get("abbreviation"))
                        if rt.get("abbreviation") is not None
                        else None
                    ),
                }
            )

    catalogs_to_create: list[dict[str, Any]] = []
    catalogs_skipped: list[dict[str, Any]] = []
    for rc in raw_catalogs:
        if not isinstance(rc, dict):
            continue
        cname = str(rc.get("name", "")).strip()
        rpath_str = str(rc.get("root_path", "")).strip()
        if not cname or not rpath_str:
            continue
        p_obj = Path(rpath_str).expanduser()
        rkey = os.path.normcase(str(p_obj.resolve(strict=False)))
        if rkey in existing_catalog_keys:
            catalogs_skipped.append({"name": cname, "root_path": rpath_str, "reason": "Folder already registered"})
        elif not p_obj.is_dir() or local_storage_check(p_obj.resolve()) is not None:
            catalogs_skipped.append({"name": cname, "root_path": rpath_str, "reason": "Folder not present on this local disk"})
        else:
            catalogs_to_create.append(
                {
                    "name": cname,
                    "description": str(rc.get("description") or "").strip(),
                    "root_path": str(p_obj.resolve()),
                }
            )

    presets_to_create: list[dict[str, Any]] = []
    presets_existing: list[str] = []
    for rp in raw_presets:
        if not isinstance(rp, dict):
            continue
        pname = str(rp.get("name", "")).strip()
        if not pname:
            continue
        if pname.lower() in existing_preset_names:
            presets_existing.append(pname)
        else:
            presets_to_create.append(
                {
                    "name": pname,
                    "scope": str(rp.get("scope") or "all"),
                    "pinned": bool(rp.get("pinned", True)),
                    "config": rp.get("config") if isinstance(rp.get("config"), dict) else {},
                }
            )

    raw_media = snapshot_obj.get("media", [])
    clean_media_list = [m for m in (raw_media if isinstance(raw_media, list) else []) if isinstance(m, dict)]
    media_with_thumbs = [
        m for m in clean_media_list
        if m.get("thumbnail") or m.get("storyboard_frames")
    ]
    media_with_vsigs = [
        m for m in clean_media_list
        if m.get("video_specs") or m.get("video_signatures")
    ]
    raw_dup_decisions = [
        d for d in (snapshot_obj.get("duplicate_decisions") if isinstance(snapshot_obj.get("duplicate_decisions"), list) else [])
        if isinstance(d, dict)
    ]
    raw_people_groups = [
        g for g in (snapshot_obj.get("people_groups") if isinstance(snapshot_obj.get("people_groups"), list) else [])
        if isinstance(g, dict) and str(g.get("name") or "").strip()
    ]
    raw_relationships = [
        r for r in (snapshot_obj.get("relationships") if isinstance(snapshot_obj.get("relationships"), list) else [])
        if isinstance(r, dict) and isinstance(r.get("group_names"), list) and len(r.get("group_names") or []) >= 2
    ]
    raw_tag_relations: list[tuple[str, str, str]] = []
    seen_tr_keys: set[tuple[str, str]] = set()
    for tr_rec in (snapshot_obj.get("tag_relations") if isinstance(snapshot_obj.get("tag_relations"), list) else []):
        if isinstance(tr_rec, dict):
            na = str(tr_rec.get("tag_a") or "").strip()
            nb = str(tr_rec.get("tag_b") or "").strip()
            if na and nb and na.lower() != nb.lower():
                k = tuple(sorted((na.lower(), nb.lower())))
                if k not in seen_tr_keys:
                    seen_tr_keys.add(k)
                    raw_tag_relations.append((na, nb, str(tr_rec.get("created_at") or "")))
    for rt_rec in raw_tags:
        if isinstance(rt_rec, dict):
            na = str(rt_rec.get("name") or "").strip()
            for rpeer in (rt_rec.get("related_tags") if isinstance(rt_rec.get("related_tags"), list) else []):
                nb = str(rpeer.get("name") if isinstance(rpeer, dict) else rpeer or "").strip()
                if na and nb and na.lower() != nb.lower():
                    k = tuple(sorted((na.lower(), nb.lower())))
                    if k not in seen_tr_keys:
                        seen_tr_keys.add(k)
                        raw_tag_relations.append((na, nb, ""))

    preview = {
        "ok": True,
        "dry_run": dry_run,
        "summary": {
            "tags_to_create": len(tags_to_create),
            "tags_existing": len(tags_existing),
            "tag_relations_in_snapshot": len(raw_tag_relations),
            "tag_relations_restored": 0,
            "people_groups_in_snapshot": len(raw_people_groups),
            "people_groups_restored": 0,
            "relationships_in_snapshot": len(raw_relationships),
            "relationships_restored": 0,
            "priority_conflicts": len(priority_conflicts),
            "catalogs_to_create": len(catalogs_to_create),
            "catalogs_skipped": len(catalogs_skipped),
            "presets_to_create": len(presets_to_create),
            "presets_existing": len(presets_existing),
            "media_thumbnails_in_snapshot": len(media_with_thumbs),
            "thumbnails_restored": 0,
            "video_signatures_in_snapshot": sum(len(m.get("video_signatures") or []) for m in media_with_vsigs),
            "video_signatures_restored": 0,
            "duplicate_decisions_in_snapshot": len(raw_dup_decisions),
            "duplicate_decisions_restored": 0,
            "persons_in_snapshot": len(snapshot_obj.get("persons") or []) if isinstance(snapshot_obj.get("persons"), list) else 0,
            "persons_restored": 0,
            "faces_in_snapshot": sum(len(m.get("faces") or []) for m in clean_media_list),
            "faces_restored": 0,
            "face_decisions_in_snapshot": len(snapshot_obj.get("face_decisions") or []) if isinstance(snapshot_obj.get("face_decisions"), list) else 0,
            "face_decisions_restored": 0,
        },
        "tags_to_create": tags_to_create,
        "tags_existing": tags_existing,
        "priority_conflicts": priority_conflicts,
        "catalogs_to_create": catalogs_to_create,
        "catalogs_skipped": catalogs_skipped,
        "presets_to_create": presets_to_create,
        "presets_existing": presets_existing,
    }
    if dry_run:
        return preview

    # Apply live import cleanly!
    now = utc_now()
    created_tag_ids: dict[str, int] = {
        k: int(v["id"]) for k, v in existing_tags.items()
    }
    for item in tags_to_create:
        prio_val = item["priority"]
        if prio_val is not None and prio_val in occupied_prios:
            prio_val = None
        if prio_val is not None:
            occupied_prios[prio_val] = item["name"]
        abbr_val = item.get("abbreviation")
        if abbr_val and abbr_val.lower() in occupied_abbrevs:
            abbr_val = None
        if abbr_val:
            occupied_abbrevs[abbr_val.lower()] = item["name"]
        is_sys_imp = 1 if item["name"].lower() == config.SYSTEM_RELATIONSHIPS_TAG_NAME.lower() else 0
        is_rel_imp = 1 if (item["name"].startswith("Rel-") and "/" in item["name"]) else 0
        cur = conn.execute(
            "INSERT INTO tags(name, abbreviation, priority, parent_id, is_collection, is_system, is_relationship, created_at, last_used_at) VALUES (?, ?, ?, NULL, ?, ?, ?, ?, ?)",
            (item["name"], abbr_val, prio_val, 1 if item["is_collection"] else 0, is_sys_imp, is_rel_imp, now, item.get("last_used_at")),
        )
        created_tag_ids[item["name"].lower()] = int(cur.lastrowid)

    # Second pass: wire parent_name hierarchy relationships
    for item in tags_to_create:
        pname = item.get("parent_name")
        if not pname:
            continue
        child_id = created_tag_ids.get(item["name"].lower())
        parent_id = created_tag_ids.get(pname.lower())
        if child_id and parent_id and child_id != parent_id:
            conn.execute("UPDATE tags SET parent_id = ? WHERE id = ?", (parent_id, child_id))
            backfill_ancestors_for_tag(conn, child_id)

    # Restore Manual People-Groups & Canonical `Rel-*` Relationship Definitions (Feature F-74)
    groups_restored = 0
    for grp_rec in raw_people_groups:
        gname = str(grp_rec.get("name") or "").strip()
        if not gname:
            continue
        ex_g = conn.execute("SELECT id FROM people_groups WHERE name = ? COLLATE NOCASE", (gname,)).fetchone()
        if not ex_g:
            try:
                create_people_group(conn, name=gname, notes=str(grp_rec.get("notes") or ""))
                groups_restored += 1
            except ValueError:
                pass

    rels_restored = 0
    for rel_rec in raw_relationships:
        gnames = [str(x).strip() for x in (rel_rec.get("group_names") or []) if str(x).strip()]
        if len(gnames) < 2:
            continue
        try:
            r_res = create_or_get_relationship(
                conn,
                group_names=gnames,
                notes=str(rel_rec.get("notes") or ""),
            )
            if r_res.get("tag"):
                created_tag_ids[str(r_res["tag"]["name"]).lower()] = int(r_res["tag"]["id"])
            if r_res.get("system_tag"):
                created_tag_ids[str(r_res["system_tag"]["name"]).lower()] = int(r_res["system_tag"]["id"])
            if r_res.get("created"):
                rels_restored += 1
        except ValueError:
            pass
    preview["summary"]["people_groups_restored"] = groups_restored
    preview["summary"]["relationships_restored"] = rels_restored

    sys_tids = {
        int(r["id"])
        for r in conn.execute("SELECT id FROM tags WHERE COALESCE(is_system, 0) = 1").fetchall()
    }
    tag_rels_restored = 0
    for na, nb, cat_ts in raw_tag_relations:
        ida = created_tag_ids.get(na.lower())
        idb = created_tag_ids.get(nb.lower())
        if not ida or not idb or ida == idb or ida in sys_tids or idb in sys_tids:
            continue
        ta, tb = (ida, idb) if ida < idb else (idb, ida)
        cur_tr = conn.execute(
            "INSERT OR IGNORE INTO tag_relations(tag_id_a, tag_id_b, created_at) VALUES (?, ?, ?)",
            (ta, tb, cat_ts or now),
        )
        tag_rels_restored += cur_tr.rowcount
    preview["summary"]["tag_relations_restored"] = tag_rels_restored

    media_tags_restored = 0
    for m_rec in clean_media_list:
        rec_tlist = m_rec.get("tags")
        if not isinstance(rec_tlist, list) or not rec_tlist:
            continue
        m_path = str(m_rec.get("path") or "").strip()
        m_row = None
        if m_path:
            pkey = os.path.normcase(str(Path(m_path).resolve(strict=False)))
            m_row = conn.execute(
                "SELECT id FROM media WHERE path_key = ? AND missing = 0 AND recycled = 0",
                (pkey,),
            ).fetchone()
        if not m_row and m_rec.get("original_filename"):
            m_row = conn.execute(
                "SELECT id FROM media WHERE original_filename = ? COLLATE NOCASE AND missing = 0 AND recycled = 0 LIMIT 1",
                (str(m_rec["original_filename"]),),
            ).fetchone()
        if not m_row:
            continue
        t_mid = int(m_row["id"])
        for t_entry in rec_tlist:
            t_nm = str(t_entry.get("name") if isinstance(t_entry, dict) else t_entry or "").strip()
            if not t_nm or t_nm.lower() == config.SYSTEM_RELATIONSHIPS_TAG_NAME.lower():
                continue
            mapped_tid = created_tag_ids.get(t_nm.lower())
            if mapped_tid:
                cur_mt = conn.execute(
                    "INSERT OR IGNORE INTO media_tags(media_id, tag_id, assigned_at) VALUES (?, ?, ?)",
                    (t_mid, mapped_tid, now),
                )
                media_tags_restored += cur_mt.rowcount
    preview["summary"]["media_tags_restored"] = media_tags_restored

    for cat in catalogs_to_create:
        ensure_catalog_for_root(
            conn,
            cat["root_path"],
            name=cat["name"],
            description=cat["description"],
        )

    for pr in presets_to_create:
        save_filter_preset(
            conn,
            name=pr["name"],
            scope=pr["scope"],
            pinned=pr["pinned"],
            filter_config=pr["config"],
        )

    # Restore embedded primary & storyboard thumbnails onto matching active catalog media (US-47.2)
    def _decode_data_url(durl: Any) -> bytes | None:
        text = str(durl or "")
        if "," not in text:
            return None
        hdr, b64p = text.split(",", 1)
        if ";base64" not in hdr:
            return None
        try:
            return base64.b64decode(b64p, validate=True)
        except (ValueError, binascii.Error):
            return None

    thumbs_restored = 0
    for m_rec in media_with_thumbs:
        m_path = str(m_rec.get("path") or "").strip()
        m_row = None
        if m_path:
            pkey = os.path.normcase(str(Path(m_path).resolve(strict=False)))
            m_row = conn.execute(
                "SELECT id FROM media WHERE path_key = ? AND missing = 0 AND recycled = 0",
                (pkey,),
            ).fetchone()
        if not m_row and m_rec.get("original_filename"):
            m_row = conn.execute(
                "SELECT id FROM media WHERE original_filename = ? COLLATE NOCASE AND missing = 0 AND recycled = 0 LIMIT 1",
                (str(m_rec["original_filename"]),),
            ).fetchone()
        if not m_row:
            continue

        target_mid = int(m_row["id"])
        did_restore = False
        t_obj = m_rec.get("thumbnail")
        if isinstance(t_obj, dict):
            raw_b = _decode_data_url(t_obj.get("image_data_url"))
            if raw_b:
                try:
                    save_thumbnail_bytes(
                        conn,
                        target_mid,
                        raw_b,
                        frame_sec=float(t_obj["frame_sec"]) if t_obj.get("frame_sec") is not None else None,
                        is_manual=bool(t_obj.get("is_manual", False)),
                    )
                    did_restore = True
                except ValueError:
                    pass

        sb_list = m_rec.get("storyboard_frames")
        if isinstance(sb_list, list) and sb_list:
            decoded_sb: list[tuple[float, bytes]] = []
            for s_item in sb_list:
                if isinstance(s_item, dict):
                    sb_b = _decode_data_url(s_item.get("image_data_url"))
                    if sb_b:
                        decoded_sb.append((float(s_item.get("frame_sec", 0) or 0), sb_b))
            if decoded_sb:
                try:
                    sb_res = save_storyboard_frames(conn, target_mid, decoded_sb)
                    if sb_res.get("ok"):
                        did_restore = True
                except ValueError:
                    pass

        if did_restore:
            thumbs_restored += 1

    preview["summary"]["thumbnails_restored"] = thumbs_restored

    def _resolve_snapshot_media_row(path_str: str, orig_fn: str) -> sqlite3.Row | None:
        row_hit = None
        if path_str:
            pkey = os.path.normcase(str(Path(path_str).resolve(strict=False)))
            row_hit = conn.execute(
                "SELECT id, mtime_ns, video_sig_mtime_ns FROM media WHERE path_key = ? AND missing = 0 AND recycled = 0",
                (pkey,),
            ).fetchone()
        if not row_hit and orig_fn:
            row_hit = conn.execute(
                "SELECT id, mtime_ns, video_sig_mtime_ns FROM media WHERE original_filename = ? COLLATE NOCASE AND missing = 0 AND recycled = 0 LIMIT 1",
                (orig_fn,),
            ).fetchone()
        return row_hit

    vsigs_restored = 0
    for m_rec in media_with_vsigs:
        m_row = _resolve_snapshot_media_row(
            str(m_rec.get("path") or "").strip(),
            str(m_rec.get("original_filename") or "").strip(),
        )
        if not m_row:
            continue
        target_mid = int(m_row["id"])
        snap_mtime = m_rec.get("mtime_ns")
        if snap_mtime is not None and int(snap_mtime) != int(m_row["mtime_ns"]):
            continue

        vspecs = m_rec.get("video_specs")
        if isinstance(vspecs, dict):
            conn.execute(
                """UPDATE media
                   SET duration_sec = COALESCE(duration_sec, ?),
                       video_width = COALESCE(video_width, ?),
                       video_height = COALESCE(video_height, ?),
                       video_fps = COALESCE(video_fps, ?),
                       video_bitrate_kbps = COALESCE(video_bitrate_kbps, ?),
                       video_codec = CASE WHEN video_codec != '' THEN video_codec ELSE ? END,
                       audio_codec = CASE WHEN audio_codec != '' THEN audio_codec ELSE ? END
                   WHERE id = ?""",
                (
                    vspecs.get("duration_sec"),
                    vspecs.get("video_width"),
                    vspecs.get("video_height"),
                    vspecs.get("video_fps"),
                    vspecs.get("video_bitrate_kbps"),
                    str(vspecs.get("video_codec") or ""),
                    str(vspecs.get("audio_codec") or ""),
                    target_mid,
                ),
            )

        sig_list = m_rec.get("video_signatures")
        if isinstance(sig_list, list) and sig_list:
            added_for_vid = 0
            for vs in sig_list:
                if not isinstance(vs, dict) or not vs.get("dhash_hex") or not vs.get("phash_hex"):
                    continue
                cur = conn.execute(
                    """INSERT OR IGNORE INTO media_video_signatures(
                           media_id, sample_kind, slot_index, frame_sec,
                           dhash_hex, phash_hex, luma_mean, luma_std, is_dark, created_at
                       ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        target_mid,
                        str(vs.get("sample_kind") or "pct"),
                        int(vs.get("slot_index") or 0),
                        float(vs.get("frame_sec") or 0.0),
                        str(vs["dhash_hex"]),
                        str(vs["phash_hex"]),
                        float(vs.get("luma_mean") or 0.0),
                        float(vs.get("luma_std") or 0.0),
                        int(vs.get("is_dark") or 0),
                        str(vs.get("created_at") or now),
                    ),
                )
                added_for_vid += cur.rowcount
            if added_for_vid > 0:
                conn.execute(
                    "UPDATE media SET video_sig_mtime_ns = mtime_ns WHERE id = ?",
                    (target_mid,),
                )
                vsigs_restored += added_for_vid

    decisions_restored = 0
    for drec in raw_dup_decisions:
        ra = _resolve_snapshot_media_row(str(drec.get("path_a") or "").strip(), str(drec.get("orig_a") or "").strip())
        rb = _resolve_snapshot_media_row(str(drec.get("path_b") or "").strip(), str(drec.get("orig_b") or "").strip())
        if not ra or not rb or int(ra["id"]) == int(rb["id"]):
            continue
        pa, pb = (int(ra["id"]), int(rb["id"])) if int(ra["id"]) < int(rb["id"]) else (int(rb["id"]), int(ra["id"]))
        cur = conn.execute(
            """INSERT OR IGNORE INTO duplicate_decisions(
                   media_id_a, media_id_b, decision, decided_by, created_at
               ) VALUES (?, ?, 'not_duplicate', ?, ?)""",
            (pa, pb, str(drec.get("decided_by") or "Quix"), str(drec.get("created_at") or now)),
        )
        decisions_restored += cur.rowcount

    preview["summary"]["video_signatures_restored"] = vsigs_restored
    preview["summary"]["duplicate_decisions_restored"] = decisions_restored

    details_restored = 0
    for m_rec in clean_media_list:
        has_any_detail = any(
            bool(m_rec.get(k))
            for k in ("notes", "creator_credit", "source_origin", "recorded_date", "location_label", "custom_details")
        )
        if not has_any_detail:
            continue
        m_row = _resolve_snapshot_media_row(
            str(m_rec.get("path") or "").strip(),
            str(m_rec.get("original_filename") or "").strip(),
        )
        if not m_row:
            continue
        target_mid = int(m_row["id"])
        cur_m = conn.execute("SELECT * FROM media WHERE id = ?", (target_mid,)).fetchone()
        if not cur_m:
            continue
        merged_custom = parse_custom_details_json(cur_m["custom_details_json"])
        seen_ck = {d["key"].lower() for d in merged_custom}
        try:
            inc_custom = normalize_custom_details_input(m_rec.get("custom_details"))
        except ValueError:
            inc_custom = []
        for entry in inc_custom:
            if entry["key"].lower() not in seen_ck and len(merged_custom) < 40:
                seen_ck.add(entry["key"].lower())
                merged_custom.append(entry)

        conn.execute(
            """UPDATE media
               SET notes = CASE WHEN TRIM(notes) != '' THEN notes ELSE ? END,
                   creator_credit = CASE WHEN TRIM(creator_credit) != '' THEN creator_credit ELSE ? END,
                   source_origin = CASE WHEN TRIM(source_origin) != '' THEN source_origin ELSE ? END,
                   recorded_date = CASE WHEN TRIM(recorded_date) != '' THEN recorded_date ELSE ? END,
                   location_label = CASE WHEN TRIM(location_label) != '' THEN location_label ELSE ? END,
                   custom_details_json = ?
               WHERE id = ?""",
            (
                str(m_rec.get("notes") or "").strip()[:10_000],
                str(m_rec.get("creator_credit") or "").strip()[:240],
                str(m_rec.get("source_origin") or "").strip()[:500],
                str(m_rec.get("recorded_date") or "").strip()[:64],
                str(m_rec.get("location_label") or "").strip()[:240],
                json.dumps(merged_custom, ensure_ascii=False, separators=(",", ":")),
                target_mid,
            ),
        )
        details_restored += 1
    preview["summary"]["media_details_restored"] = details_restored

    raw_persons = snapshot_obj.get("persons") if isinstance(snapshot_obj.get("persons"), list) else []
    persons_restored = 0
    touched_pids: set[int] = set()

    def _ensure_snapshot_person(pname_raw: str, notes_raw: str = "", ltag_name: str = "") -> int | None:
        nonlocal persons_restored
        pnm = str(pname_raw or "").strip()[:80]
        if not pnm:
            return None
        ex_p = conn.execute("SELECT id FROM persons WHERE name = ? COLLATE NOCASE", (pnm,)).fetchone()
        if ex_p:
            pid_val = int(ex_p["id"])
            touched_pids.add(pid_val)
            return pid_val
        ltid = created_tag_ids.get(ltag_name.strip().lower()) if ltag_name and ltag_name.strip() else None
        cur_p = conn.execute(
            """INSERT INTO persons(name, linked_tag_id, cover_face_id, notes, centroid_blob, confirmed_count, created_at, updated_at)
               VALUES (?, ?, NULL, ?, NULL, 0, ?, ?)""",
            (pnm, ltid, str(notes_raw or "")[:2000], now, now),
        )
        pid_val = int(cur_p.lastrowid)
        persons_restored += 1
        touched_pids.add(pid_val)
        return pid_val

    for prec in raw_persons:
        if isinstance(prec, dict):
            _ensure_snapshot_person(
                str(prec.get("name") or ""),
                str(prec.get("notes") or ""),
                str(prec.get("linked_tag_name") or ""),
            )

    faces_restored = 0
    for m_rec in clean_media_list:
        f_list = m_rec.get("faces")
        if not isinstance(f_list, list) or not f_list:
            continue
        m_row = _resolve_snapshot_media_row(
            str(m_rec.get("path") or "").strip(),
            str(m_rec.get("original_filename") or "").strip(),
        )
        if not m_row:
            continue
        target_mid = int(m_row["id"])
        for frec in f_list:
            if not isinstance(frec, dict) or not frec.get("embedding_b64"):
                continue
            try:
                emb_raw = base64.b64decode(str(frec["embedding_b64"]), validate=True)
            except (ValueError, binascii.Error):
                continue
            if len(emb_raw) != EMBEDDING_BYTE_LEN:
                continue

            bx = float(frec.get("bbox_x") or 0.0)
            by = float(frec.get("bbox_y") or 0.0)
            bw = float(frec.get("bbox_w") or 0.1)
            bh = float(frec.get("bbox_h") or 0.1)
            fsec = frec.get("frame_sec")
            dup_f = conn.execute(
                """SELECT id FROM media_faces
                   WHERE media_id = ?
                     AND COALESCE(ROUND(frame_sec, 1), -1.0) = COALESCE(ROUND(?, 1), -1.0)
                     AND ABS(bbox_x - ?) < 0.015 AND ABS(bbox_y - ?) < 0.015""",
                (target_mid, fsec, bx, by),
            ).fetchone()
            if dup_f:
                continue

            pid_mapped = _ensure_snapshot_person(str(frec.get("person_name") or "")) if frec.get("person_name") else None
            astate = str(frec.get("assignment_state") or "unassigned")
            if pid_mapped is None and astate == "confirmed":
                astate = "unassigned"

            crop_fname = ""
            crop_b = _decode_data_url(frec.get("crop_data_url"))
            if crop_b:
                try:
                    crop_fname = save_face_crop_bytes(target_mid, crop_b)
                except ValueError:
                    crop_fname = ""

            conn.execute(
                """INSERT INTO media_faces(
                       media_id, person_id, assignment_state, frame_sec,
                       bbox_x, bbox_y, bbox_w, bbox_h, confidence,
                       embedding_dim, embedding_blob, crop_file, detector_tier, created_at
                   ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 128, ?, ?, ?, ?)""",
                (
                    target_mid,
                    pid_mapped,
                    astate,
                    fsec,
                    bx,
                    by,
                    bw,
                    bh,
                    float(frec.get("confidence") or 0.8),
                    emb_raw,
                    crop_fname,
                    str(frec.get("detector_tier") or "snapshot_restored"),
                    now,
                ),
            )
            faces_restored += 1
            conn.execute(
                "UPDATE media SET face_scan_mtime_ns = COALESCE(face_scan_mtime_ns, mtime_ns) WHERE id = ?",
                (target_mid,),
            )

    raw_f_decs = snapshot_obj.get("face_decisions") if isinstance(snapshot_obj.get("face_decisions"), list) else []
    f_decs_restored = 0
    for fd_rec in raw_f_decs:
        if not isinstance(fd_rec, dict):
            continue
        dec_val = str(fd_rec.get("decision") or "")
        if dec_val not in {"confirmed", "not_person"}:
            continue
        pid_d = _ensure_snapshot_person(str(fd_rec.get("person_name") or ""))
        m_row = _resolve_snapshot_media_row(
            str(fd_rec.get("media_path") or "").strip(),
            str(fd_rec.get("orig_filename") or "").strip(),
        )
        if not pid_d or not m_row:
            continue
        bx = float(fd_rec.get("bbox_x") or 0.0)
        by = float(fd_rec.get("bbox_y") or 0.0)
        fsec = fd_rec.get("frame_sec")
        frow = conn.execute(
            """SELECT id FROM media_faces
               WHERE media_id = ?
                 AND COALESCE(ROUND(frame_sec, 1), -1.0) = COALESCE(ROUND(?, 1), -1.0)
                 AND ABS(bbox_x - ?) < 0.015 AND ABS(bbox_y - ?) < 0.015
               LIMIT 1""",
            (int(m_row["id"]), fsec, bx, by),
        ).fetchone()
        if not frow:
            continue
        cur_fd = conn.execute(
            """INSERT OR IGNORE INTO face_decisions(face_id, person_id, decision, decided_by, created_at)
               VALUES (?, ?, ?, ?, ?)""",
            (int(frow["id"]), pid_d, dec_val, str(fd_rec.get("decided_by") or "Quix"), str(fd_rec.get("created_at") or now)),
        )
        f_decs_restored += cur_fd.rowcount

    if touched_pids:
        recompute_person_centroids_for_ids(conn, sorted(touched_pids))

    preview["summary"]["persons_restored"] = persons_restored
    preview["summary"]["faces_restored"] = faces_restored
    preview["summary"]["face_decisions_restored"] = f_decs_restored

    record_user_event(
        conn,
        action_type="snapshot_imported",
        category="system",
        summary=(
            f"Imported JSON snapshot: +{len(tags_to_create)} tags, "
            f"+{len(catalogs_to_create)} catalogs, +{len(presets_to_create)} presets, "
            f"{thumbs_restored} media thumbnail set(s)"
        ),
        payload=preview["summary"],
    )
    return {**preview, "imported": True}
