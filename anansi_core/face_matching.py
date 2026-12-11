"""Pure-stdlib 128-D cosine face matcher, unknown-face clustering & decision ledger (Feature F-60).

Implements:
  - Multi-angle Person centroid calculation + top-exemplar cosine max-pooling in
    100% Python standard library (`struct.unpack` over 512-byte `<128f` blobs) (`T-60.1.1`).
  - Ranked Potential-Match suggestion queries (`GET /api/people/suggestions` &
    `GET /api/people/<id>/suggestions`) excluding confirmed, ignored, and
    `face_decisions`-rejected pairs (`T-60.1.2`).
  - Person CRUD, lossless Person Merge, and optional hierarchical `anansi` Tag
    (`People ▸ <Name>`) synchronization (`T-60.1.3`).
  - Medoid-guarded connected-component clustering of recurring unknown faces
    ("Unnamed People") and 1-click transactional bulk naming (`US-60.2`).
  - Persistent `face_decisions` human Confirm / Not-This-Person / Ignore / Restore
    ledger with single-step `action_log` Undo/Redo and `CS-08` `user_history` (`US-60.3`).
"""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any
from urllib.parse import quote

from . import config
from .catalogs import build_catalog_filter_sql
from .db import get_setting, record_action, utc_now
from .face_engine import (
    EMBEDDING_BYTE_LEN,
    EMBEDDING_DIM,
    cosine_similarity_128,
    l2_normalize_128,
    pack_embedding_128,
    unpack_embedding_128,
)
from .tags import get_ancestor_chain, load_tag_map
from .thumbnails import format_thumbnail_fields
from .users import get_active_username, record_user_event


def get_face_matching_config(conn: sqlite3.Connection) -> dict[str, Any]:
    """Read persisted face matching & clustering thresholds from SQLite `settings`."""
    raw_match = get_setting(conn, "face_match_min_similarity", "72").strip()
    try:
        match_min = float(raw_match)
    except ValueError:
        match_min = 72.0
    match_min = max(45.0, min(98.0, round(match_min, 1)))

    raw_clust = get_setting(conn, "face_cluster_min_similarity", "68").strip()
    try:
        clust_min = float(raw_clust)
    except ValueError:
        clust_min = 68.0
    clust_min = max(45.0, min(98.0, round(clust_min, 1)))

    auto_tag = get_setting(conn, "face_auto_apply_linked_tag", "true").strip().lower() != "false"
    raw_vmode = get_setting(conn, "face_video_sample_mode", "storyboards_first").strip().lower()
    vmode = "interior_dense" if raw_vmode == "interior_dense" else "storyboards_first"
    return {
        "face_match_min_similarity": match_min,
        "face_cluster_min_similarity": clust_min,
        "face_auto_apply_linked_tag": auto_tag,
        "face_video_sample_mode": vmode,
    }


def _face_crop_url(face_id: int | None, crop_file: str, created_at: str = "") -> str | None:
    if not face_id or not crop_file:
        return None
    if not (config.FACE_CROPS_DIR / crop_file).is_file():
        return None
    return f"/face-crops/{int(face_id)}?v={quote(str(created_at or ''))}"


# ---------------------------------------------------------------------------
# Centroid Maintenance & Pure-Stdlib Multi-Exemplar Similarity (T-60.1.1)
# ---------------------------------------------------------------------------


def recompute_person_centroid(conn: sqlite3.Connection, person_id: int) -> dict[str, Any] | None:
    """Recompute L2-normalized 128-D centroid, confirmed_count, and cover_face_id for `person_id`."""
    prow = conn.execute("SELECT * FROM persons WHERE id = ?", (person_id,)).fetchone()
    if not prow:
        return None

    frows = conn.execute(
        """SELECT mf.id, mf.embedding_blob, mf.crop_file, mf.confidence
           FROM media_faces mf
           JOIN media m ON m.id = mf.media_id
           WHERE mf.person_id = ? AND mf.assignment_state = 'confirmed'
             AND m.missing = 0 AND m.recycled = 0
           ORDER BY mf.confidence DESC, mf.id ASC""",
        (person_id,),
    ).fetchall()

    vecs: list[tuple[int, tuple[float, ...], str]] = []
    for r in frows:
        raw = bytes(r["embedding_blob"])
        if len(raw) == EMBEDDING_BYTE_LEN:
            vecs.append((int(r["id"]), unpack_embedding_128(raw), str(r["crop_file"] or "")))

    confirmed_cnt = len(vecs)
    if confirmed_cnt == 0:
        centroid_blob = None
        next_cover_id = None
    else:
        acc = [0.0] * EMBEDDING_DIM
        for _, v, _ in vecs:
            for idx in range(EMBEDDING_DIM):
                acc[idx] += v[idx]
        centroid_blob = pack_embedding_128(l2_normalize_128(acc))
        valid_ids = {fid for fid, _, _ in vecs}
        cur_cover = prow["cover_face_id"]
        if cur_cover is not None and int(cur_cover) in valid_ids:
            next_cover_id = int(cur_cover)
        else:
            # Prefer a confirmed face that has an existing crop file on disk
            with_crop = next((fid for fid, _, cf in vecs if cf and (config.FACE_CROPS_DIR / cf).is_file()), None)
            next_cover_id = with_crop if with_crop is not None else vecs[0][0]

    now = utc_now()
    conn.execute(
        """UPDATE persons
           SET centroid_blob = ?,
               confirmed_count = ?,
               cover_face_id = ?,
               updated_at = ?
           WHERE id = ?""",
        (centroid_blob, confirmed_cnt, next_cover_id, now, person_id),
    )
    return {
        "person_id": person_id,
        "confirmed_count": confirmed_cnt,
        "cover_face_id": next_cover_id,
    }


def recompute_person_centroids_for_ids(conn: sqlite3.Connection, person_ids: list[int]) -> None:
    for pid in sorted({int(p) for p in person_ids if int(p) > 0}):
        recompute_person_centroid(conn, pid)


def score_face_against_person_profile(
    face_vec: tuple[float, ...] | list[float],
    centroid_vec: tuple[float, ...] | None,
    exemplars: list[tuple[int, tuple[float, ...], str | None]],
) -> dict[str, Any]:
    """Compute blended 0..100% match confidence using Person centroid + top confirmed exemplars."""
    cent_cos = cosine_similarity_128(face_vec, centroid_vec) if centroid_vec is not None else 0.0

    best_ex_id: int | None = None
    best_ex_crop: str | None = None
    best_ex_cos = -1.0
    ex_sims: list[float] = []

    for ex_fid, ex_vec, ex_url in exemplars:
        sim = cosine_similarity_128(face_vec, ex_vec)
        ex_sims.append(sim)
        if sim > best_ex_cos:
            best_ex_cos = sim
            best_ex_id = ex_fid
            best_ex_crop = ex_url

    if ex_sims:
        ex_sims.sort(reverse=True)
        top_k = ex_sims[: min(3, len(ex_sims))]
        top_mean_cos = sum(top_k) / len(top_k)
        # Blend person centroid (global identity) + top-mean & peak exemplar (multi-angle resilience)
        if centroid_vec is not None:
            blended_cos = 0.35 * cent_cos + 0.40 * best_ex_cos + 0.25 * top_mean_cos
        else:
            blended_cos = 0.60 * best_ex_cos + 0.40 * top_mean_cos
    else:
        blended_cos = cent_cos
        best_ex_cos = cent_cos

    sim_pct = round(max(0.0, min(99.9, blended_cos * 100.0)), 1)
    return {
        "similarity_pct": sim_pct,
        "centroid_similarity_pct": round(max(0.0, min(100.0, cent_cos * 100.0)), 1),
        "exemplar_similarity_pct": round(max(0.0, min(100.0, best_ex_cos * 100.0)), 1),
        "reference_face_id": best_ex_id,
        "reference_crop_url": best_ex_crop,
    }


def _load_person_profiles_for_matching(
    conn: sqlite3.Connection,
    person_id: int | None = None,
) -> dict[int, dict[str, Any]]:
    """Load active People that have >=1 confirmed face (or centroid_blob) + up to 24 exemplars each."""
    where_p = "WHERE p.id = ?" if person_id is not None else ""
    args_p = [int(person_id)] if person_id is not None else []
    prows = conn.execute(
        f"""SELECT p.*, COALESCE(t.name, '') AS linked_tag_name
            FROM persons p
            LEFT JOIN tags t ON t.id = p.linked_tag_id
            {where_p}
            ORDER BY p.name COLLATE NOCASE ASC""",
        args_p,
    ).fetchall()
    if not prows:
        return {}

    pids = [int(r["id"]) for r in prows]
    ph = ",".join("?" for _ in pids)
    ex_rows = conn.execute(
        f"""SELECT mf.id, mf.person_id, mf.embedding_blob, mf.crop_file, mf.created_at, mf.confidence
            FROM media_faces mf
            JOIN media m ON m.id = mf.media_id
            WHERE mf.person_id IN ({ph}) AND mf.assignment_state = 'confirmed'
              AND m.missing = 0 AND m.recycled = 0
            ORDER BY mf.person_id ASC, mf.confidence DESC, mf.id ASC""",
        pids,
    ).fetchall()

    exemplars_by_pid: dict[int, list[tuple[int, tuple[float, ...], str | None]]] = {p: [] for p in pids}
    for er in ex_rows:
        pid = int(er["person_id"])
        if len(exemplars_by_pid[pid]) >= 24:
            continue
        raw = bytes(er["embedding_blob"])
        if len(raw) == EMBEDDING_BYTE_LEN:
            fid = int(er["id"])
            c_url = _face_crop_url(fid, str(er["crop_file"] or ""), str(er["created_at"] or ""))
            exemplars_by_pid[pid].append((fid, unpack_embedding_128(raw), c_url))

    profiles: dict[int, dict[str, Any]] = {}
    for pr in prows:
        pid = int(pr["id"])
        c_blob = pr["centroid_blob"]
        c_vec = unpack_embedding_128(c_blob) if (c_blob and len(bytes(c_blob)) == EMBEDDING_BYTE_LEN) else None
        ex_list = exemplars_by_pid.get(pid, [])
        if c_vec is None and not ex_list:
            continue
        cover_fid = pr["cover_face_id"]
        cover_url = None
        if cover_fid:
            crow = conn.execute(
                "SELECT crop_file, created_at FROM media_faces WHERE id = ?", (int(cover_fid),)
            ).fetchone()
            if crow:
                cover_url = _face_crop_url(int(cover_fid), str(crow["crop_file"] or ""), str(crow["created_at"] or ""))
        if not cover_url and ex_list:
            cover_url = ex_list[0][2]

        profiles[pid] = {
            "id": pid,
            "name": pr["name"],
            "linked_tag_id": pr["linked_tag_id"],
            "linked_tag_name": pr["linked_tag_name"] or "",
            "confirmed_count": int(pr["confirmed_count"] or len(ex_list)),
            "cover_face_id": cover_fid,
            "cover_crop_url": cover_url,
            "centroid_vec": c_vec,
            "exemplars": ex_list,
        }
    return profiles


def _load_rejected_pairs_set(conn: sqlite3.Connection, person_id: int | None = None) -> set[tuple[int, int]]:
    """Return `{(face_id, person_id), ...}` marked `not_person` in `face_decisions`."""
    if person_id is not None:
        rows = conn.execute(
            "SELECT face_id, person_id FROM face_decisions WHERE decision = 'not_person' AND person_id = ?",
            (int(person_id),),
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT face_id, person_id FROM face_decisions WHERE decision = 'not_person'"
        ).fetchall()
    return {(int(r["face_id"]), int(r["person_id"])) for r in rows}


# ---------------------------------------------------------------------------
# Ranked Potential-Match Suggestions (T-60.1.2)
# ---------------------------------------------------------------------------


def query_face_match_suggestions(
    conn: sqlite3.Connection,
    *,
    person_id: int | None = None,
    min_similarity: float | None = None,
    catalog_id: int | None = None,
    limit: int = 120,
) -> dict[str, Any]:
    """Return ranked unassigned face candidates matching confirmed People (`T-60.1.2`)."""
    cfg = get_face_matching_config(conn)
    threshold = (
        max(40.0, min(99.0, float(min_similarity)))
        if min_similarity is not None
        else float(cfg["face_match_min_similarity"])
    )
    safe_limit = max(1, min(int(limit), 300))

    profiles = _load_person_profiles_for_matching(conn, person_id=person_id)
    if not profiles:
        return {
            "suggestions": [],
            "count": 0,
            "total_matching": 0,
            "min_similarity": threshold,
            "person_id": person_id,
        }

    rejected_set = _load_rejected_pairs_set(conn, person_id=person_id)
    cat_sql, cat_args = build_catalog_filter_sql(catalog_id, table_alias="m")

    cand_rows = conn.execute(
        f"""SELECT m.id AS id, mf.id AS face_id, mf.media_id, mf.frame_sec, mf.bbox_x, mf.bbox_y, mf.bbox_w, mf.bbox_h,
                   mf.confidence, mf.embedding_blob, mf.crop_file, mf.detector_tier, mf.created_at,
                   m.filename, m.original_filename, m.display_name, m.media_type, m.extension,
                   m.size_bytes, m.catalog_id, COALESCE(c.name, '') AS catalog_name,
                   m.thumbnail_file, m.thumbnail_frame_sec, m.thumbnail_is_manual,
                   m.thumbnail_width, m.thumbnail_height, m.thumbnail_updated_at
            FROM media_faces mf
            JOIN media m ON m.id = mf.media_id
            LEFT JOIN catalogs c ON c.id = m.catalog_id
            WHERE mf.assignment_state = 'unassigned'
              AND m.missing = 0 AND m.recycled = 0{cat_sql}
            ORDER BY mf.id ASC""",
        cat_args,
    ).fetchall()

    matches: list[dict[str, Any]] = []
    profile_list = list(profiles.values())

    for r in cand_rows:
        raw_blob = bytes(r["embedding_blob"])
        if len(raw_blob) != EMBEDDING_BYTE_LEN:
            continue
        fid = int(r["face_id"])
        fvec = unpack_embedding_128(raw_blob)

        best_prof: dict[str, Any] | None = None
        best_score: dict[str, Any] | None = None
        runner_up: dict[str, Any] | None = None

        for prof in profile_list:
            pid = prof["id"]
            if (fid, pid) in rejected_set:
                continue
            sc = score_face_against_person_profile(fvec, prof["centroid_vec"], prof["exemplars"])
            if sc["similarity_pct"] < threshold:
                continue
            if best_score is None or sc["similarity_pct"] > best_score["similarity_pct"]:
                if best_prof is not None and best_score is not None:
                    runner_up = {
                        "person_id": best_prof["id"],
                        "person_name": best_prof["name"],
                        "similarity_pct": best_score["similarity_pct"],
                    }
                best_prof = prof
                best_score = sc
            elif runner_up is None or sc["similarity_pct"] > runner_up["similarity_pct"]:
                runner_up = {
                    "person_id": pid,
                    "person_name": prof["name"],
                    "similarity_pct": sc["similarity_pct"],
                }

        if best_prof is None or best_score is None:
            continue

        tinfo = format_thumbnail_fields(r)
        matches.append(
            {
                "face_id": fid,
                "crop_url": _face_crop_url(fid, str(r["crop_file"] or ""), str(r["created_at"] or "")),
                "bbox_x": float(r["bbox_x"]),
                "bbox_y": float(r["bbox_y"]),
                "bbox_w": float(r["bbox_w"]),
                "bbox_h": float(r["bbox_h"]),
                "frame_sec": r["frame_sec"],
                "detector_confidence": float(r["confidence"]),
                "detector_tier": r["detector_tier"],
                "media_id": int(r["media_id"]),
                "media_type": r["media_type"],
                "extension": r["extension"],
                "size_bytes": int(r["size_bytes"]),
                "filename": r["filename"],
                "display_name": r["display_name"] or r["filename"],
                "catalog_id": r["catalog_id"],
                "catalog_name": r["catalog_name"] or "",
                "media_thumbnail_url": tinfo["thumbnail_url"],
                "person_id": best_prof["id"],
                "person_name": best_prof["name"],
                "person_cover_crop_url": best_prof["cover_crop_url"],
                "similarity_pct": best_score["similarity_pct"],
                "centroid_similarity_pct": best_score["centroid_similarity_pct"],
                "exemplar_similarity_pct": best_score["exemplar_similarity_pct"],
                "reference_face_id": best_score["reference_face_id"],
                "reference_crop_url": best_score["reference_crop_url"] or best_prof["cover_crop_url"],
                "runner_up": runner_up,
            }
        )

    matches.sort(
        key=lambda m: (-m["similarity_pct"], -m["detector_confidence"], m["face_id"])
    )
    total_matching = len(matches)
    sliced = matches[:safe_limit]

    return {
        "suggestions": sliced,
        "count": len(sliced),
        "total_matching": total_matching,
        "min_similarity": threshold,
        "person_id": person_id,
    }


# ---------------------------------------------------------------------------
# Person CRUD, Person Merge & Linked `anansi` Tag Sync (T-60.1.3)
# ---------------------------------------------------------------------------


def _ensure_people_linked_tag(conn: sqlite3.Connection, person_name: str) -> int:
    """Find or create a hierarchical `People ▸ <person_name>` tag and return its `tag_id`."""
    clean_name = person_name.strip()[:60]
    now = utc_now()

    root_row = conn.execute(
        "SELECT id FROM tags WHERE name = 'People' COLLATE NOCASE LIMIT 1"
    ).fetchone()
    if root_row:
        people_root_id = int(root_row["id"])
    else:
        cur_root = conn.execute(
            "INSERT INTO tags(name, priority, parent_id, is_collection, created_at) VALUES ('People', NULL, NULL, 0, ?)",
            (now,),
        )
        people_root_id = int(cur_root.lastrowid)

    existing_tag = conn.execute(
        "SELECT id FROM tags WHERE name = ? COLLATE NOCASE LIMIT 1",
        (clean_name,),
    ).fetchone()
    if existing_tag:
        return int(existing_tag["id"])

    cur_child = conn.execute(
        "INSERT INTO tags(name, priority, parent_id, is_collection, created_at) VALUES (?, NULL, ?, 0, ?)",
        (clean_name, people_root_id, now),
    )
    return int(cur_child.lastrowid)


def _sync_person_linked_tag_to_media(
    conn: sqlite3.Connection,
    person_id: int,
    media_ids: list[int],
) -> list[dict[str, Any]]:
    """Apply `persons.linked_tag_id` (+ ancestors) onto `media_ids` when `face_auto_apply_linked_tag` is enabled."""
    clean_mids = sorted({int(m) for m in media_ids if int(m) > 0})
    if not clean_mids:
        return []
    cfg = get_face_matching_config(conn)
    if not cfg["face_auto_apply_linked_tag"]:
        return []

    prow = conn.execute("SELECT linked_tag_id FROM persons WHERE id = ?", (person_id,)).fetchone()
    if not prow or prow["linked_tag_id"] is None:
        return []

    linked_tid = int(prow["linked_tag_id"])
    tag_map = load_tag_map(conn)
    if linked_tid not in tag_map:
        return []

    chain_tids = sorted({linked_tid, *get_ancestor_chain(linked_tid, tag_map)})
    now = utc_now()
    tag_changes: list[dict[str, Any]] = []

    for mid in clean_mids:
        for tid in chain_tids:
            cur = conn.execute(
                "INSERT OR IGNORE INTO media_tags(media_id, tag_id, assigned_at) VALUES (?, ?, ?)",
                (mid, tid, now),
            )
            if cur.rowcount > 0:
                tag_changes.append({"media_id": mid, "tag_id": tid, "before": False, "after": True})
    return tag_changes


def _serialize_person_row(
    conn: sqlite3.Connection,
    row: sqlite3.Row,
    *,
    pending_counts: dict[int, int] | None = None,
    catalog_id: int | None = None,
) -> dict[str, Any]:
    pid = int(row["id"])
    cover_fid = row["cover_face_id"]
    cover_url = None
    if cover_fid:
        crow = conn.execute(
            "SELECT crop_file, created_at FROM media_faces WHERE id = ?", (int(cover_fid),)
        ).fetchone()
        if crow:
            cover_url = _face_crop_url(int(cover_fid), str(crow["crop_file"] or ""), str(crow["created_at"] or ""))

    cat_sql, cat_args = build_catalog_filter_sql(catalog_id, table_alias="m")
    counts_row = conn.execute(
        f"""SELECT COUNT(*) AS face_cnt, COUNT(DISTINCT mf.media_id) AS media_cnt
            FROM media_faces mf
            JOIN media m ON m.id = mf.media_id
            WHERE mf.person_id = ? AND mf.assignment_state = 'confirmed'
              AND m.missing = 0 AND m.recycled = 0{cat_sql}""",
        [pid, *cat_args],
    ).fetchone()

    return {
        "id": pid,
        "name": row["name"],
        "notes": row["notes"] or "",
        "linked_tag_id": row["linked_tag_id"],
        "linked_tag_name": row["linked_tag_name"] or "",
        "cover_face_id": cover_fid,
        "cover_crop_url": cover_url,
        "confirmed_count": int(row["confirmed_count"] or 0),
        "scoped_face_count": int(counts_row["face_cnt"] or 0),
        "media_count": int(counts_row["media_cnt"] or 0),
        "pending_suggestions_count": int((pending_counts or {}).get(pid, 0)),
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def list_people(
    conn: sqlite3.Connection,
    *,
    catalog_id: int | None = None,
    min_similarity: float | None = None,
) -> dict[str, Any]:
    """List all named People with confirmed face/media counts & live pending suggestion counts."""
    prows = conn.execute(
        """SELECT p.*, COALESCE(t.name, '') AS linked_tag_name
           FROM persons p
           LEFT JOIN tags t ON t.id = p.linked_tag_id
           ORDER BY p.confirmed_count DESC, p.name COLLATE NOCASE ASC"""
    ).fetchall()

    sug_report = query_face_match_suggestions(
        conn,
        person_id=None,
        min_similarity=min_similarity,
        catalog_id=catalog_id,
        limit=300,
    )
    pending_by_pid: dict[int, int] = {}
    for s in sug_report["suggestions"]:
        spid = int(s["person_id"])
        pending_by_pid[spid] = pending_by_pid.get(spid, 0) + 1

    people = [
        _serialize_person_row(conn, r, pending_counts=pending_by_pid, catalog_id=catalog_id)
        for r in prows
    ]
    return {
        "people": people,
        "count": len(people),
        "total_pending_suggestions": sug_report["total_matching"],
        "min_similarity": sug_report["min_similarity"],
    }


def create_person(
    conn: sqlite3.Connection,
    *,
    name: str,
    notes: str = "",
    linked_tag_id: int | None = None,
    create_linked_tag: bool = False,
    seed_face_ids: list[int] | None = None,
) -> dict[str, Any]:
    """Create a named Person, optionally link/create an `anansi` tag, and confirm any `seed_face_ids`."""
    clean_name = " ".join(str(name or "").splitlines()).strip()
    if not clean_name:
        raise ValueError("Enter a person's name.")
    if len(clean_name) > 80:
        raise ValueError("Person name cannot exceed 80 characters.")

    dup = conn.execute(
        "SELECT id FROM persons WHERE name = ? COLLATE NOCASE", (clean_name,)
    ).fetchone()
    if dup:
        raise ValueError(f"A person named “{clean_name}” already exists.")

    resolved_tag_id: int | None = None
    if linked_tag_id is not None:
        trow = conn.execute("SELECT id FROM tags WHERE id = ?", (int(linked_tag_id),)).fetchone()
        if not trow:
            raise LookupError("Selected linked tag does not exist.")
        resolved_tag_id = int(trow["id"])
    elif create_linked_tag:
        resolved_tag_id = _ensure_people_linked_tag(conn, clean_name)

    clean_notes = str(notes or "").strip()[:2000]
    now = utc_now()
    cur = conn.execute(
        """INSERT INTO persons(
               name, linked_tag_id, cover_face_id, notes, centroid_blob,
               confirmed_count, created_at, updated_at
           ) VALUES (?, ?, NULL, ?, NULL, 0, ?, ?)""",
        (clean_name, resolved_tag_id, clean_notes, now, now),
    )
    pid = int(cur.lastrowid)

    record_user_event(
        conn,
        action_type="person_created",
        category="reviews",
        summary=f"Created person profile “{clean_name}”",
        payload={"person_id": pid, "name": clean_name, "linked_tag_id": resolved_tag_id},
    )

    if seed_face_ids:
        clean_seeds = [int(x) for x in seed_face_ids if int(x) > 0]
        if clean_seeds:
            apply_face_decisions(
                conn,
                action="confirm",
                face_ids=clean_seeds,
                person_id=pid,
            )

    prow = conn.execute(
        """SELECT p.*, COALESCE(t.name, '') AS linked_tag_name
           FROM persons p LEFT JOIN tags t ON t.id = p.linked_tag_id
           WHERE p.id = ?""",
        (pid,),
    ).fetchone()
    return _serialize_person_row(conn, prow)


def update_person(
    conn: sqlite3.Connection,
    person_id: int,
    *,
    name: str | None = None,
    notes: str | None = None,
    linked_tag_id: int | None | str = "__unchanged__",
    create_linked_tag: bool = False,
    cover_face_id: int | None = None,
) -> dict[str, Any]:
    """Update a Person's name, notes, cover face, or linked `anansi` tag."""
    existing = conn.execute("SELECT * FROM persons WHERE id = ?", (person_id,)).fetchone()
    if not existing:
        raise LookupError(f"Person #{person_id} was not found.")

    next_name = str(existing["name"])
    if name is not None:
        cand_name = " ".join(str(name).splitlines()).strip()
        if not cand_name:
            raise ValueError("Person name cannot be empty.")
        if len(cand_name) > 80:
            raise ValueError("Person name cannot exceed 80 characters.")
        dup = conn.execute(
            "SELECT id FROM persons WHERE name = ? COLLATE NOCASE AND id != ?",
            (cand_name, person_id),
        ).fetchone()
        if dup:
            raise ValueError(f"Another person is already named “{cand_name}”. Use Merge People to combine them.")
        next_name = cand_name

    next_notes = str(notes).strip()[:2000] if notes is not None else str(existing["notes"] or "")

    next_tag_id = existing["linked_tag_id"]
    if create_linked_tag:
        next_tag_id = _ensure_people_linked_tag(conn, next_name)
    elif linked_tag_id != "__unchanged__":
        if linked_tag_id is None or linked_tag_id == "":
            next_tag_id = None
        else:
            trow = conn.execute("SELECT id FROM tags WHERE id = ?", (int(linked_tag_id),)).fetchone()
            if not trow:
                raise LookupError("Selected linked tag does not exist.")
            next_tag_id = int(trow["id"])

    next_cover = existing["cover_face_id"]
    if cover_face_id is not None:
        frow = conn.execute(
            "SELECT id FROM media_faces WHERE id = ? AND person_id = ?",
            (int(cover_face_id), person_id),
        ).fetchone()
        if frow:
            next_cover = int(frow["id"])

    conn.execute(
        """UPDATE persons
           SET name = ?, notes = ?, linked_tag_id = ?, cover_face_id = ?, updated_at = ?
           WHERE id = ?""",
        (next_name, next_notes, next_tag_id, next_cover, utc_now(), person_id),
    )

    if next_tag_id is not None and next_tag_id != existing["linked_tag_id"]:
        mrows = conn.execute(
            "SELECT DISTINCT media_id FROM media_faces WHERE person_id = ? AND assignment_state = 'confirmed'",
            (person_id,),
        ).fetchall()
        _sync_person_linked_tag_to_media(conn, person_id, [int(r["media_id"]) for r in mrows])

    record_user_event(
        conn,
        action_type="person_updated",
        category="reviews",
        summary=f"Updated person profile “{next_name}”",
        payload={"person_id": person_id, "name": next_name, "linked_tag_id": next_tag_id},
    )

    prow = conn.execute(
        """SELECT p.*, COALESCE(t.name, '') AS linked_tag_name
           FROM persons p LEFT JOIN tags t ON t.id = p.linked_tag_id
           WHERE p.id = ?""",
        (person_id,),
    ).fetchone()
    return _serialize_person_row(conn, prow)


def merge_people(
    conn: sqlite3.Connection,
    *,
    source_person_id: int,
    target_person_id: int,
) -> dict[str, Any]:
    """Losslessly merge `source_person_id` into `target_person_id` and recompute centroid (`T-60.1.3`)."""
    src_id, tgt_id = int(source_person_id), int(target_person_id)
    if src_id == tgt_id:
        raise ValueError("Choose two different People profiles to merge.")

    src = conn.execute("SELECT * FROM persons WHERE id = ?", (src_id,)).fetchone()
    tgt = conn.execute("SELECT * FROM persons WHERE id = ?", (tgt_id,)).fetchone()
    if not src or not tgt:
        raise LookupError("Source or target Person profile was not found.")

    # Move all faces assigned to src onto tgt
    moved_cur = conn.execute(
        "UPDATE media_faces SET person_id = ? WHERE person_id = ?",
        (tgt_id, src_id),
    )
    moved_faces = moved_cur.rowcount

    # Migrate non-conflicting face_decisions from src -> tgt (confirmed beats not_person)
    src_decs = conn.execute(
        "SELECT face_id, decision, decided_by, created_at FROM face_decisions WHERE person_id = ?",
        (src_id,),
    ).fetchall()
    for d in src_decs:
        fid = int(d["face_id"])
        existing_tgt_dec = conn.execute(
            "SELECT decision FROM face_decisions WHERE face_id = ? AND person_id = ?",
            (fid, tgt_id),
        ).fetchone()
        if not existing_tgt_dec:
            conn.execute(
                """INSERT INTO face_decisions(face_id, person_id, decision, decided_by, created_at)
                   VALUES (?, ?, ?, ?, ?)""",
                (fid, tgt_id, d["decision"], d["decided_by"], d["created_at"]),
            )
        elif d["decision"] == "confirmed" and existing_tgt_dec["decision"] != "confirmed":
            conn.execute(
                "UPDATE face_decisions SET decision = 'confirmed' WHERE face_id = ? AND person_id = ?",
                (fid, tgt_id),
            )

    # Adopt source linked_tag_id or notes if target lacked them
    adopted_tag = tgt["linked_tag_id"] if tgt["linked_tag_id"] is not None else src["linked_tag_id"]
    merged_notes = "\n\n".join(
        p for p in (str(tgt["notes"] or "").strip(), str(src["notes"] or "").strip()) if p
    )[:2000]
    conn.execute(
        "UPDATE persons SET linked_tag_id = ?, notes = ?, updated_at = ? WHERE id = ?",
        (adopted_tag, merged_notes, utc_now(), tgt_id),
    )

    conn.execute("DELETE FROM persons WHERE id = ?", (src_id,))
    recompute_person_centroid(conn, tgt_id)

    mrows = conn.execute(
        "SELECT DISTINCT media_id FROM media_faces WHERE person_id = ? AND assignment_state = 'confirmed'",
        (tgt_id,),
    ).fetchall()
    _sync_person_linked_tag_to_media(conn, tgt_id, [int(r["media_id"]) for r in mrows])

    record_user_event(
        conn,
        action_type="people_merged",
        category="reviews",
        quantity=max(1, moved_faces),
        summary=f"Merged person “{src['name']}” into “{tgt['name']}” ({moved_faces} face(s) consolidated)",
        payload={"source_person_id": src_id, "target_person_id": tgt_id, "moved_faces": moved_faces},
    )

    prow = conn.execute(
        """SELECT p.*, COALESCE(t.name, '') AS linked_tag_name
           FROM persons p LEFT JOIN tags t ON t.id = p.linked_tag_id
           WHERE p.id = ?""",
        (tgt_id,),
    ).fetchone()
    return {"ok": True, "merged_faces": moved_faces, "person": _serialize_person_row(conn, prow)}


def delete_person(conn: sqlite3.Connection, person_id: int) -> dict[str, Any]:
    """Delete a Person profile, returning its faces cleanly to `unassigned`."""
    prow = conn.execute("SELECT id, name FROM persons WHERE id = ?", (person_id,)).fetchone()
    if not prow:
        raise LookupError(f"Person #{person_id} was not found.")
    pname = str(prow["name"])

    rel_cur = conn.execute(
        "UPDATE media_faces SET person_id = NULL, assignment_state = 'unassigned' WHERE person_id = ?",
        (person_id,),
    )
    conn.execute("DELETE FROM persons WHERE id = ?", (person_id,))

    record_user_event(
        conn,
        action_type="person_deleted",
        category="reviews",
        summary=f"Deleted person profile “{pname}” ({rel_cur.rowcount} face(s) returned to unassigned)",
        payload={"person_id": person_id, "name": pname, "released_faces": rel_cur.rowcount},
    )
    return {"ok": True, "deleted_id": person_id, "name": pname, "released_faces": rel_cur.rowcount}


# ---------------------------------------------------------------------------
# Automatic Unknown-Face Clustering & 1-Click Bulk Naming (US-60.2)
# ---------------------------------------------------------------------------


def query_unnamed_face_clusters(
    conn: sqlite3.Connection,
    *,
    min_similarity: float | None = None,
    catalog_id: int | None = None,
    min_cluster_size: int = 2,
    limit: int = 60,
) -> dict[str, Any]:
    """Group recurring unassigned faces via medoid-guarded connected components (`US-60.2`)."""
    cfg = get_face_matching_config(conn)
    threshold = (
        max(45.0, min(98.0, float(min_similarity)))
        if min_similarity is not None
        else float(cfg["face_cluster_min_similarity"])
    )
    min_sz = max(2, min(20, int(min_cluster_size)))
    safe_limit = max(1, min(int(limit), 120))

    cat_sql, cat_args = build_catalog_filter_sql(catalog_id, table_alias="m")
    rows = conn.execute(
        f"""SELECT mf.id AS face_id, mf.media_id, mf.frame_sec, mf.bbox_x, mf.bbox_y, mf.bbox_w, mf.bbox_h,
                   mf.confidence, mf.embedding_blob, mf.crop_file, mf.created_at,
                   m.filename, m.display_name, m.media_type, m.catalog_id, COALESCE(c.name, '') AS catalog_name
            FROM media_faces mf
            JOIN media m ON m.id = mf.media_id
            LEFT JOIN catalogs c ON c.id = m.catalog_id
            WHERE mf.assignment_state = 'unassigned'
              AND m.missing = 0 AND m.recycled = 0{cat_sql}
            ORDER BY mf.confidence DESC, mf.id ASC
            LIMIT 1500""",
        cat_args,
    ).fetchall()

    nodes: list[dict[str, Any]] = []
    vec_by_fid: dict[int, tuple[float, ...]] = {}
    node_by_fid: dict[int, dict[str, Any]] = {}

    for r in rows:
        raw = bytes(r["embedding_blob"])
        if len(raw) != EMBEDDING_BYTE_LEN:
            continue
        fid = int(r["face_id"])
        vec = unpack_embedding_128(raw)
        vec_by_fid[fid] = vec
        n_obj = {
            "face_id": fid,
            "media_id": int(r["media_id"]),
            "media_type": r["media_type"],
            "filename": r["filename"],
            "display_name": r["display_name"] or r["filename"],
            "catalog_id": r["catalog_id"],
            "catalog_name": r["catalog_name"] or "",
            "frame_sec": r["frame_sec"],
            "bbox_x": float(r["bbox_x"]),
            "bbox_y": float(r["bbox_y"]),
            "bbox_w": float(r["bbox_w"]),
            "bbox_h": float(r["bbox_h"]),
            "confidence": float(r["confidence"]),
            "crop_url": _face_crop_url(fid, str(r["crop_file"] or ""), str(r["created_at"] or "")),
        }
        nodes.append(n_obj)
        node_by_fid[fid] = n_obj

    if len(nodes) < min_sz:
        return {"clusters": [], "count": 0, "min_similarity": threshold}

    fids = [n["face_id"] for n in nodes]
    edges: list[tuple[float, int, int]] = []
    pair_sim: dict[tuple[int, int], float] = {}

    for i in range(len(fids)):
        fa = fids[i]
        va = vec_by_fid[fa]
        for j in range(i + 1, len(fids)):
            fb = fids[j]
            sim_pct = round(max(0.0, cosine_similarity_128(va, vec_by_fid[fb]) * 100.0), 2)
            if sim_pct >= threshold:
                key = (fa, fb) if fa < fb else (fb, fa)
                pair_sim[key] = sim_pct
                edges.append((sim_pct, fa, fb))

    edges.sort(key=lambda e: (-e[0], e[1], e[2]))

    parent_uf: dict[int, int] = {}
    members_uf: dict[int, set[int]] = {}

    def find_root(x: int) -> int:
        if x not in parent_uf:
            parent_uf[x] = x
            members_uf[x] = {x}
            return x
        while parent_uf[x] != x:
            parent_uf[x] = parent_uf[parent_uf[x]]
            x = parent_uf[x]
        return x

    guard_floor = max(55.0, threshold - 7.0)
    for _, fa, fb in edges:
        ra, rb = find_root(fa), find_root(fb)
        if ra == rb:
            continue
        union_set = members_uf[ra] | members_uf[rb]
        if len(union_set) > 64:
            continue
        if len(union_set) >= 3:
            # Medoid coherence guard: at least one anchor face must have >= guard_floor similarity to all members
            coherent = False
            for cand_anchor in union_set:
                if all(
                    other == cand_anchor
                    or pair_sim.get(
                        (cand_anchor, other) if cand_anchor < other else (other, cand_anchor),
                        max(0.0, cosine_similarity_128(vec_by_fid[cand_anchor], vec_by_fid[other]) * 100.0),
                    ) >= guard_floor
                    for other in union_set
                ):
                    coherent = True
                    break
            if not coherent:
                continue

        parent_uf[rb] = ra
        members_uf[ra].update(members_uf[rb])
        del members_uf[rb]

    profiles = _load_person_profiles_for_matching(conn)
    clusters_out: list[dict[str, Any]] = []

    for mset in members_uf.values():
        if len(mset) < min_sz:
            continue
        member_ids = sorted(mset)

        # Find cluster medoid (member with highest average similarity to all peers)
        best_medoid = member_ids[0]
        best_avg = -1.0
        for cand_m in member_ids:
            peers = [o for o in member_ids if o != cand_m]
            avg_s = sum(
                cosine_similarity_128(vec_by_fid[cand_m], vec_by_fid[o]) * 100.0 for o in peers
            ) / max(1, len(peers))
            if avg_s > best_avg:
                best_avg = avg_s
                best_medoid = cand_m

        medoid_vec = vec_by_fid[best_medoid]
        suggested_person = None
        for prof in profiles.values():
            sc = score_face_against_person_profile(medoid_vec, prof["centroid_vec"], prof["exemplars"])
            if sc["similarity_pct"] >= max(55.0, threshold - 6.0):
                if suggested_person is None or sc["similarity_pct"] > suggested_person["similarity_pct"]:
                    suggested_person = {
                        "person_id": prof["id"],
                        "person_name": prof["name"],
                        "similarity_pct": sc["similarity_pct"],
                    }

        faces_serialized = []
        for fid in member_ids:
            n_copy = dict(node_by_fid[fid])
            sim_m = 100.0 if fid == best_medoid else round(
                max(0.0, cosine_similarity_128(medoid_vec, vec_by_fid[fid]) * 100.0), 1
            )
            n_copy["similarity_to_medoid_pct"] = sim_m
            faces_serialized.append(n_copy)
        faces_serialized.sort(key=lambda f: (-f["similarity_to_medoid_pct"], -f["confidence"], f["face_id"]))

        distinct_media_cnt = len({f["media_id"] for f in faces_serialized})
        clusters_out.append(
            {
                "cluster_key": f"uclust_{best_medoid}_{len(faces_serialized)}",
                "medoid_face_id": best_medoid,
                "cover_crop_url": node_by_fid[best_medoid]["crop_url"],
                "face_count": len(faces_serialized),
                "media_count": distinct_media_cnt,
                "avg_similarity_pct": round(max(0.0, best_avg), 1),
                "suggested_person": suggested_person,
                "faces": faces_serialized,
            }
        )

    clusters_out.sort(key=lambda c: (-c["face_count"], -c["avg_similarity_pct"], c["medoid_face_id"]))
    sliced = clusters_out[:safe_limit]
    return {
        "clusters": sliced,
        "count": len(sliced),
        "total_clusters": len(clusters_out),
        "min_similarity": threshold,
    }


def name_unnamed_face_cluster(
    conn: sqlite3.Connection,
    *,
    face_ids: list[int],
    person_id: int | None = None,
    new_person_name: str = "",
    create_linked_tag: bool | None = None,
) -> dict[str, Any]:
    """Promote an unnamed face cluster into an existing or brand-new Person (`T-60.2.2`)."""
    clean_fids = sorted({int(x) for x in face_ids if int(x) > 0})
    if not clean_fids:
        raise ValueError("Select at least one face crop in the cluster to name.")

    cfg = get_face_matching_config(conn)
    auto_link = cfg["face_auto_apply_linked_tag"] if create_linked_tag is None else bool(create_linked_tag)

    created_person_snap: dict[str, Any] | None = None
    target_pid: int

    if person_id is not None and int(person_id) > 0:
        prow = conn.execute("SELECT id, name FROM persons WHERE id = ?", (int(person_id),)).fetchone()
        if not prow:
            raise LookupError(f"Person #{person_id} was not found.")
        target_pid = int(prow["id"])
    else:
        clean_nm = " ".join(str(new_person_name or "").splitlines()).strip()
        if not clean_nm:
            raise ValueError("Provide a person_id or enter a new_person_name.")
        if len(clean_nm) > 80:
            raise ValueError("Person name cannot exceed 80 characters.")

        existing_p = conn.execute(
            "SELECT id FROM persons WHERE name = ? COLLATE NOCASE", (clean_nm,)
        ).fetchone()
        if existing_p:
            target_pid = int(existing_p["id"])
        else:
            linked_tid = _ensure_people_linked_tag(conn, clean_nm) if auto_link else None
            now = utc_now()
            cur = conn.execute(
                """INSERT INTO persons(
                       name, linked_tag_id, cover_face_id, notes, centroid_blob,
                       confirmed_count, created_at, updated_at
                   ) VALUES (?, ?, NULL, '', NULL, 0, ?, ?)""",
                (clean_nm, linked_tid, now, now),
            )
            target_pid = int(cur.lastrowid)
            created_person_snap = {
                "id": target_pid,
                "name": clean_nm,
                "linked_tag_id": linked_tid,
                "notes": "",
                "created_at": now,
            }

    dec_res = apply_face_decisions(
        conn,
        action="confirm",
        face_ids=clean_fids,
        person_id=target_pid,
        _created_person_snap=created_person_snap,
        _custom_history_action="face_cluster_named",
    )

    prow_after = conn.execute(
        """SELECT p.*, COALESCE(t.name, '') AS linked_tag_name
           FROM persons p LEFT JOIN tags t ON t.id = p.linked_tag_id
           WHERE p.id = ?""",
        (target_pid,),
    ).fetchone()
    return {
        "ok": True,
        "person": _serialize_person_row(conn, prow_after),
        **dec_res,
    }


# ---------------------------------------------------------------------------
# Persistent Human Face Decision Ledger & Undo/Redo (US-60.3)
# ---------------------------------------------------------------------------


def list_rejected_face_decisions(
    conn: sqlite3.Connection,
    *,
    person_id: int | None = None,
) -> list[dict[str, Any]]:
    """Return enriched rejected (`not_person`) face-person pairs for review or restoration."""
    where_sql = "WHERE fd.decision = 'not_person'"
    args: list[Any] = []
    if person_id is not None:
        where_sql += " AND fd.person_id = ?"
        args.append(int(person_id))

    rows = conn.execute(
        f"""SELECT fd.id, fd.face_id, fd.person_id, fd.decision, fd.decided_by, fd.created_at,
                   p.name AS person_name,
                   mf.media_id, mf.frame_sec, mf.crop_file, mf.created_at AS face_created_at,
                   COALESCE(m.display_name, m.filename, '#' || mf.media_id) AS media_title,
                   COALESCE(m.filename, '') AS filename,
                   COALESCE(m.media_type, 'image') AS media_type
            FROM face_decisions fd
            JOIN persons p ON p.id = fd.person_id
            JOIN media_faces mf ON mf.id = fd.face_id
            LEFT JOIN media m ON m.id = mf.media_id
            {where_sql}
            ORDER BY fd.id DESC""",
        args,
    ).fetchall()

    out: list[dict[str, Any]] = []
    for r in rows:
        d = dict(r)
        d["crop_url"] = _face_crop_url(
            int(r["face_id"]), str(r["crop_file"] or ""), str(r["face_created_at"] or "")
        )
        out.append(d)
    return out


def apply_face_decisions(
    conn: sqlite3.Connection,
    *,
    action: str,
    face_ids: list[int] | None = None,
    person_id: int | None = None,
    decision_id: int | None = None,
    username: str | None = None,
    _created_person_snap: dict[str, Any] | None = None,
    _custom_history_action: str | None = None,
) -> dict[str, Any]:
    """Apply Confirm / Reject / Reassign / Ignore / Unassign / Restore decisions with Undo/Redo & CS-08."""
    act = str(action or "").strip().lower()
    actor = (username or get_active_username(conn)).strip() or "Quix"
    now = utc_now()

    face_changes: list[dict[str, Any]] = []
    decision_changes: list[dict[str, Any]] = []
    tag_changes: list[dict[str, Any]] = []
    affected_pids: set[int] = set()
    affected_mids: list[int] = []

    if act == "restore":
        if decision_id is not None:
            drow = conn.execute(
                "SELECT id, face_id, person_id, decision FROM face_decisions WHERE id = ?",
                (int(decision_id),),
            ).fetchone()
            if not drow:
                raise LookupError(f"Face decision #{decision_id} was not found.")
            fid = int(drow["face_id"])
            pid = int(drow["person_id"])
            affected_pids.add(pid)
            decision_changes.append({
                "face_id": fid,
                "person_id": pid,
                "before": str(drow["decision"]),
                "after": None,
                "decided_by": actor,
            })
            conn.execute("DELETE FROM face_decisions WHERE id = ?", (int(decision_id),))
        else:
            clean_fids = sorted({int(x) for x in (face_ids or []) if int(x) > 0})
            if not clean_fids:
                raise ValueError("Provide decision_id or face_ids to restore.")
            ph = ",".join("?" for _ in clean_fids)
            if person_id is not None:
                pid = int(person_id)
                affected_pids.add(pid)
                drows = conn.execute(
                    f"SELECT face_id, person_id, decision FROM face_decisions WHERE person_id = ? AND face_id IN ({ph})",
                    [pid, *clean_fids],
                ).fetchall()
                for dr in drows:
                    decision_changes.append({
                        "face_id": int(dr["face_id"]),
                        "person_id": pid,
                        "before": str(dr["decision"]),
                        "after": None,
                        "decided_by": actor,
                    })
                conn.execute(
                    f"DELETE FROM face_decisions WHERE person_id = ? AND face_id IN ({ph})",
                    [pid, *clean_fids],
                )
            # Also restore any ignored faces in clean_fids back to unassigned
            frows = conn.execute(
                f"SELECT id, person_id, assignment_state FROM media_faces WHERE id IN ({ph})",
                clean_fids,
            ).fetchall()
            for fr in frows:
                if fr["assignment_state"] == "ignored":
                    fid = int(fr["id"])
                    face_changes.append({
                        "face_id": fid,
                        "before": {"person_id": fr["person_id"], "assignment_state": "ignored"},
                        "after": {"person_id": None, "assignment_state": "unassigned"},
                    })
                    conn.execute(
                        "UPDATE media_faces SET person_id = NULL, assignment_state = 'unassigned' WHERE id = ?",
                        (fid,),
                    )

        if face_changes or decision_changes:
            record_action(
                conn,
                "face_decisions_batch",
                {
                    "face_changes": face_changes,
                    "decision_changes": decision_changes,
                    "tag_changes": [],
                },
            )
            record_user_event(
                conn,
                action_type="face_decision_restored",
                category="reviews",
                quantity=max(1, len(decision_changes) + len(face_changes)),
                summary=f"Restored {len(decision_changes) + len(face_changes)} rejected/ignored face candidate(s) for re-evaluation",
                payload={"decisions_restored": len(decision_changes), "faces_unignored": len(face_changes)},
                username_override=actor,
            )
        recompute_person_centroids_for_ids(conn, sorted(affected_pids))
        return {
            "ok": True,
            "action": "restore",
            "updated_count": len(decision_changes) + len(face_changes),
        }

    clean_fids = sorted({int(x) for x in (face_ids or []) if int(x) > 0})
    if not clean_fids:
        raise ValueError("Provide at least one face_id.")

    ph = ",".join("?" for _ in clean_fids)
    frows = conn.execute(
        f"SELECT id, media_id, person_id, assignment_state FROM media_faces WHERE id IN ({ph})",
        clean_fids,
    ).fetchall()
    if not frows:
        raise LookupError("None of the specified face IDs were found.")

    if act in {"confirm", "reassign"}:
        if person_id is None or int(person_id) <= 0:
            raise ValueError("person_id is required when confirming or reassigning faces.")
        pid = int(person_id)
        prow = conn.execute("SELECT id, name FROM persons WHERE id = ?", (pid,)).fetchone()
        if not prow:
            raise LookupError(f"Person #{pid} was not found.")
        pname = str(prow["name"])
        affected_pids.add(pid)

        for fr in frows:
            fid = int(fr["id"])
            old_pid = fr["person_id"]
            old_state = str(fr["assignment_state"])
            if old_pid is not None:
                affected_pids.add(int(old_pid))
            affected_mids.append(int(fr["media_id"]))

            if old_pid != pid or old_state != "confirmed":
                face_changes.append({
                    "face_id": fid,
                    "before": {"person_id": old_pid, "assignment_state": old_state},
                    "after": {"person_id": pid, "assignment_state": "confirmed"},
                })
                conn.execute(
                    "UPDATE media_faces SET person_id = ?, assignment_state = 'confirmed' WHERE id = ?",
                    (pid, fid),
                )

            prev_dec = conn.execute(
                "SELECT decision FROM face_decisions WHERE face_id = ? AND person_id = ?",
                (fid, pid),
            ).fetchone()
            prev_dec_val = str(prev_dec["decision"]) if prev_dec else None
            if prev_dec_val != "confirmed":
                decision_changes.append({
                    "face_id": fid,
                    "person_id": pid,
                    "before": prev_dec_val,
                    "after": "confirmed",
                    "decided_by": actor,
                })
                conn.execute(
                    """INSERT INTO face_decisions(face_id, person_id, decision, decided_by, created_at)
                       VALUES (?, ?, 'confirmed', ?, ?)
                       ON CONFLICT(face_id, person_id) DO UPDATE SET
                           decision = 'confirmed',
                           decided_by = excluded.decided_by,
                           created_at = excluded.created_at""",
                    (fid, pid, actor, now),
                )

        recompute_person_centroids_for_ids(conn, sorted(affected_pids))
        tag_changes = _sync_person_linked_tag_to_media(conn, pid, affected_mids)
        _refresh_xmp_sidecars_for_face_changes(conn, affected_mids)

        if face_changes or decision_changes or _created_person_snap:
            record_action(
                conn,
                "face_decisions_batch",
                {
                    "created_person": _created_person_snap,
                    "face_changes": face_changes,
                    "decision_changes": decision_changes,
                    "tag_changes": tag_changes,
                },
            )
            h_action = _custom_history_action or "face_matches_confirmed"
            h_summary = (
                f"Named cluster of {len(frows)} face(s) as “{pname}”"
                if h_action == "face_cluster_named"
                else f"Confirmed {len(frows)} face match(es) for “{pname}”"
            )
            record_user_event(
                conn,
                action_type=h_action,
                category="reviews",
                media_id=affected_mids[0] if affected_mids else None,
                quantity=len(frows),
                summary=h_summary,
                payload={"person_id": pid, "person_name": pname, "face_ids": clean_fids},
                username_override=actor,
            )
        return {
            "ok": True,
            "action": act,
            "person_id": pid,
            "person_name": pname,
            "updated_count": len(frows),
            "tags_synced": len(tag_changes),
        }

    if act in {"reject", "not_person"}:
        if person_id is None or int(person_id) <= 0:
            raise ValueError("person_id is required when marking a face as Not This Person.")
        pid = int(person_id)
        prow = conn.execute("SELECT id, name FROM persons WHERE id = ?", (pid,)).fetchone()
        if not prow:
            raise LookupError(f"Person #{pid} was not found.")
        pname = str(prow["name"])
        affected_pids.add(pid)

        for fr in frows:
            fid = int(fr["id"])
            old_pid = fr["person_id"]
            old_state = str(fr["assignment_state"])
            affected_mids.append(int(fr["media_id"]))

            if old_pid == pid:
                face_changes.append({
                    "face_id": fid,
                    "before": {"person_id": old_pid, "assignment_state": old_state},
                    "after": {"person_id": None, "assignment_state": "unassigned"},
                })
                conn.execute(
                    "UPDATE media_faces SET person_id = NULL, assignment_state = 'unassigned' WHERE id = ?",
                    (fid,),
                )

            prev_dec = conn.execute(
                "SELECT decision FROM face_decisions WHERE face_id = ? AND person_id = ?",
                (fid, pid),
            ).fetchone()
            prev_dec_val = str(prev_dec["decision"]) if prev_dec else None
            if prev_dec_val != "not_person":
                decision_changes.append({
                    "face_id": fid,
                    "person_id": pid,
                    "before": prev_dec_val,
                    "after": "not_person",
                    "decided_by": actor,
                })
                conn.execute(
                    """INSERT INTO face_decisions(face_id, person_id, decision, decided_by, created_at)
                       VALUES (?, ?, 'not_person', ?, ?)
                       ON CONFLICT(face_id, person_id) DO UPDATE SET
                           decision = 'not_person',
                           decided_by = excluded.decided_by,
                           created_at = excluded.created_at""",
                    (fid, pid, actor, now),
                )

        recompute_person_centroids_for_ids(conn, sorted(affected_pids))
        if face_changes or decision_changes:
            record_action(
                conn,
                "face_decisions_batch",
                {
                    "face_changes": face_changes,
                    "decision_changes": decision_changes,
                    "tag_changes": [],
                },
            )
            record_user_event(
                conn,
                action_type="face_matches_rejected",
                category="reviews",
                media_id=affected_mids[0] if affected_mids else None,
                quantity=len(frows),
                summary=f"Marked {len(frows)} face candidate(s) as Not “{pname}”",
                payload={"person_id": pid, "person_name": pname, "face_ids": clean_fids},
                username_override=actor,
            )
        return {
            "ok": True,
            "action": "reject",
            "person_id": pid,
            "person_name": pname,
            "updated_count": len(frows),
        }

    if act in {"ignore", "unassign"}:
        desired_state = "ignored" if act == "ignore" else "unassigned"
        for fr in frows:
            fid = int(fr["id"])
            old_pid = fr["person_id"]
            old_state = str(fr["assignment_state"])
            affected_mids.append(int(fr["media_id"]))
            if old_pid is not None:
                affected_pids.add(int(old_pid))
                prev_c = conn.execute(
                    "SELECT decision FROM face_decisions WHERE face_id = ? AND person_id = ? AND decision = 'confirmed'",
                    (fid, int(old_pid)),
                ).fetchone()
                if prev_c:
                    decision_changes.append({
                        "face_id": fid,
                        "person_id": int(old_pid),
                        "before": "confirmed",
                        "after": None,
                        "decided_by": actor,
                    })
                    conn.execute(
                        "DELETE FROM face_decisions WHERE face_id = ? AND person_id = ? AND decision = 'confirmed'",
                        (fid, int(old_pid)),
                    )
            if old_pid is not None or old_state != desired_state:
                face_changes.append({
                    "face_id": fid,
                    "before": {"person_id": old_pid, "assignment_state": old_state},
                    "after": {"person_id": None, "assignment_state": desired_state},
                })
                conn.execute(
                    "UPDATE media_faces SET person_id = NULL, assignment_state = ? WHERE id = ?",
                    (desired_state, fid),
                )

        recompute_person_centroids_for_ids(conn, sorted(affected_pids))
        if face_changes or decision_changes:
            record_action(
                conn,
                "face_decisions_batch",
                {
                    "face_changes": face_changes,
                    "decision_changes": decision_changes,
                    "tag_changes": [],
                },
            )
            ev_type = "faces_ignored" if act == "ignore" else "faces_unassigned"
            ev_msg = (
                f"Ignored {len(face_changes)} background face(s)"
                if act == "ignore"
                else f"Unassigned {len(face_changes)} face(s)"
            )
            record_user_event(
                conn,
                action_type=ev_type,
                category="reviews",
                media_id=affected_mids[0] if affected_mids else None,
                quantity=max(1, len(face_changes)),
                summary=ev_msg,
                payload={"face_ids": clean_fids},
                username_override=actor,
            )
        return {"ok": True, "action": act, "updated_count": len(face_changes)}

    raise ValueError("action must be 'confirm', 'reject' ('not_person'), 'reassign', 'ignore', 'unassign', or 'restore'.")


def load_confirmed_people_for_media_ids(
    conn: sqlite3.Connection,
    media_ids: list[int],
) -> dict[int, list[dict[str, Any]]]:
    """Batch-load confirmed People `[{id, name, face_count}, ...]` per `media_id` (`T-61.1.2`)."""
    clean_mids = [int(m) for m in media_ids if int(m) > 0]
    if not clean_mids:
        return {}
    ph = ",".join("?" for _ in clean_mids)
    rows = conn.execute(
        f"""SELECT mf.media_id, p.id AS person_id, p.name AS person_name, COUNT(*) AS face_count
            FROM media_faces mf
            JOIN persons p ON p.id = mf.person_id
            WHERE mf.media_id IN ({ph}) AND mf.assignment_state = 'confirmed'
            GROUP BY mf.media_id, p.id
            ORDER BY p.name COLLATE NOCASE ASC""",
        clean_mids,
    ).fetchall()
    grouped: dict[int, list[dict[str, Any]]] = {}
    for r in rows:
        grouped.setdefault(int(r["media_id"]), []).append(
            {
                "id": int(r["person_id"]),
                "name": r["person_name"],
                "face_count": int(r["face_count"]),
            }
        )
    return grouped


def enrich_faces_with_best_suggestions(
    conn: sqlite3.Connection,
    faces_list: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Attach top potential Person match (`suggested_person_id/name/similarity_pct`) onto unassigned stage faces."""
    if not faces_list:
        return []
    unassigned_ids = [int(f["id"]) for f in faces_list if f.get("assignment_state") == "unassigned"]
    if not unassigned_ids:
        return faces_list

    profiles = _load_person_profiles_for_matching(conn)
    if not profiles:
        return faces_list

    cfg = get_face_matching_config(conn)
    threshold = float(cfg["face_match_min_similarity"])
    rejected_set = _load_rejected_pairs_set(conn)

    ph = ",".join("?" for _ in unassigned_ids)
    blob_rows = conn.execute(
        f"SELECT id, embedding_blob FROM media_faces WHERE id IN ({ph})",
        unassigned_ids,
    ).fetchall()
    vec_map = {
        int(r["id"]): unpack_embedding_128(r["embedding_blob"])
        for r in blob_rows
        if len(bytes(r["embedding_blob"])) == EMBEDDING_BYTE_LEN
    }

    enriched: list[dict[str, Any]] = []
    for f_obj in faces_list:
        copy_f = dict(f_obj)
        fid = int(copy_f["id"])
        if copy_f.get("assignment_state") == "unassigned" and fid in vec_map:
            fvec = vec_map[fid]
            best_p = None
            best_sim = 0.0
            for prof in profiles.values():
                pid = prof["id"]
                if (fid, pid) in rejected_set:
                    continue
                sc = score_face_against_person_profile(fvec, prof["centroid_vec"], prof["exemplars"])
                if sc["similarity_pct"] >= threshold and sc["similarity_pct"] > best_sim:
                    best_sim = sc["similarity_pct"]
                    best_p = prof
            if best_p is not None:
                copy_f["suggested_person_id"] = best_p["id"]
                copy_f["suggested_person_name"] = best_p["name"]
                copy_f["suggested_similarity_pct"] = best_sim
        enriched.append(copy_f)
    return enriched


def _refresh_xmp_sidecars_for_face_changes(conn: sqlite3.Connection, media_ids: list[int]) -> None:
    """Keep companion `.xmp` sidecars (`mwg-rs:Regions`) in sync when faces are confirmed."""
    clean_mids = sorted({int(m) for m in media_ids if int(m) > 0})
    if not clean_mids:
        return
    from .metadata_writer import sidecar_path_for_media, write_media_file_metadata
    write_mode = get_setting(conn, "metadata_write_mode", "off").strip().lower()
    for mid in clean_mids:
        mrow = conn.execute("SELECT path FROM media WHERE id = ?", (mid,)).fetchone()
        if not mrow:
            continue
        mpath = Path(str(mrow["path"]))
        if write_mode == "xmp_sidecar" or (mpath.is_file() and sidecar_path_for_media(mpath).is_file()):
            try:
                write_media_file_metadata(conn, mid, mode_override="xmp_sidecar")
            except Exception:
                pass


def merge_duplicate_media_faces(
    conn: sqlite3.Connection,
    primary_keep_id: int,
    recycle_media_ids: list[int],
) -> int:
    """Copy distinct confirmed `media_faces` (+ crops & linked tags) from recycled duplicates onto `primary_keep_id` (T-62.2.1)."""
    if not recycle_media_ids:
        return 0

    existing_rows = conn.execute(
        """SELECT person_id, frame_sec, bbox_x, bbox_y, bbox_w, bbox_h
           FROM media_faces
           WHERE media_id = ? AND assignment_state = 'confirmed' AND person_id IS NOT NULL""",
        (primary_keep_id,),
    ).fetchall()

    ph = ",".join("?" for _ in recycle_media_ids)
    dup_faces = conn.execute(
        f"""SELECT * FROM media_faces
            WHERE media_id IN ({ph}) AND assignment_state = 'confirmed' AND person_id IS NOT NULL
            ORDER BY confidence DESC, id ASC""",
        recycle_media_ids,
    ).fetchall()
    if not dup_faces:
        return 0

    from .face_engine import _box_iou, save_face_crop_bytes
    known = [
        (int(r["person_id"]), r["frame_sec"], (float(r["bbox_x"]), float(r["bbox_y"]), float(r["bbox_w"]), float(r["bbox_h"])))
        for r in existing_rows
    ]

    added = 0
    affected_pids: set[int] = set()
    now = utc_now()

    for df in dup_faces:
        pid = int(df["person_id"])
        dbox = (float(df["bbox_x"]), float(df["bbox_y"]), float(df["bbox_w"]), float(df["bbox_h"]))
        df_sec = df["frame_sec"]

        already = False
        for k_pid, k_sec, k_box in known:
            if k_pid != pid:
                continue
            if df_sec is None and k_sec is None and _box_iou(dbox, k_box) >= 0.35:
                already = True
                break
            if df_sec is not None or k_sec is not None:
                if k_sec is None or df_sec is None or abs(float(df_sec) - float(k_sec)) <= 3.0 or _box_iou(dbox, k_box) >= 0.35:
                    already = True
                    break
        if already:
            continue

        new_crop_file = ""
        old_crop = str(df["crop_file"] or "")
        if old_crop and (config.FACE_CROPS_DIR / old_crop).is_file():
            try:
                new_crop_file = save_face_crop_bytes(primary_keep_id, (config.FACE_CROPS_DIR / old_crop).read_bytes())
            except Exception:
                new_crop_file = ""

        cur = conn.execute(
            """INSERT INTO media_faces(
                   media_id, person_id, assignment_state, frame_sec,
                   bbox_x, bbox_y, bbox_w, bbox_h, confidence,
                   embedding_dim, embedding_blob, crop_file, detector_tier, created_at
               ) VALUES (?, ?, 'confirmed', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                primary_keep_id,
                pid,
                df_sec,
                dbox[0],
                dbox[1],
                dbox[2],
                dbox[3],
                float(df["confidence"]),
                int(df["embedding_dim"]),
                bytes(df["embedding_blob"]),
                new_crop_file,
                str(df["detector_tier"] or "merged_duplicate"),
                now,
            ),
        )
        new_fid = int(cur.lastrowid)
        conn.execute(
            """INSERT OR IGNORE INTO face_decisions(face_id, person_id, decision, decided_by, created_at)
               VALUES (?, ?, 'confirmed', 'Quix', ?)""",
            (new_fid, pid, now),
        )
        known.append((pid, df_sec, dbox))
        affected_pids.add(pid)
        added += 1

    if affected_pids:
        recompute_person_centroids_for_ids(conn, sorted(affected_pids))
        for pid in sorted(affected_pids):
            _sync_person_linked_tag_to_media(conn, pid, [primary_keep_id])
        _refresh_xmp_sidecars_for_face_changes(conn, [primary_keep_id])
    return added
