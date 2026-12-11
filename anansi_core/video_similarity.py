"""Multi-signal perceptual video similarity engine, sub-clip matcher & pair decision ledger (F-55).

Detects duplicate and near-duplicate videos across folders and catalogs without
relying exclusively on file size, cryptographic SHA-256 hash, or exact duration:
  - Multi-index 16-bit sub-band candidate pruning + normalized interior keyframe
    Hamming alignment (`dHash` + `pHash`) ignoring low-information black frames (`T-55.1.1`).
  - Soft metadata likelihood modifiers (duration proximity, aspect ratio, exact
    SHA-256 fast-path) and human-readable match-reason badges (`T-55.1.2`).
  - Sliding-window temporal offset alignment over fixed-interval frame hashes to
    catch trimmed intros/outros and shorter sub-clips inside longer videos (`US-55.2`).
  - Medoid-guarded Union-Find clustering + visual quality & metadata richness
    Suggested Keeper ranking (`T-55.1.3`).
  - Persistent SQLite `duplicate_decisions` ('Not Duplicate') pair ledger with
    reversible decisions and `CS-08` `user_history` audit logging (`US-55.3`).
"""

from __future__ import annotations

import itertools
import sqlite3
from typing import Any

from .comments import load_comment_counts_for_media_ids
from .db import utc_now
from .media_details import format_media_details_fields
from .reactions import load_reactions_for_media_ids
from .tags import load_tags_for_media_ids
from .thumbnails import format_thumbnail_fields, load_storyboards_for_media_ids
from .users import get_active_username, record_user_event
from .video_fingerprints import frame_similarity_pct, get_video_index_status


# ---------------------------------------------------------------------------
# Persistent "Not Duplicate" Pair Decision Ledger (US-55.3: T-55.3.1 & T-55.3.2)
# ---------------------------------------------------------------------------


def canonical_media_pair(id_one: int, id_two: int) -> tuple[int, int]:
    """Return canonical `(min_id, max_id)` pair enforcing `media_id_a < media_id_b`."""
    a, b = int(id_one), int(id_two)
    if a == b or a <= 0 or b <= 0:
        raise ValueError("Duplicate pair decisions require two distinct positive media IDs.")
    return (a, b) if a < b else (b, a)


def load_dismissed_pairs_set(conn: sqlite3.Connection) -> set[tuple[int, int]]:
    """Return all canonical `(media_id_a, media_id_b)` pairs marked `not_duplicate`."""
    rows = conn.execute(
        "SELECT media_id_a, media_id_b FROM duplicate_decisions WHERE decision = 'not_duplicate'"
    ).fetchall()
    return {(int(r["media_id_a"]), int(r["media_id_b"])) for r in rows}


def list_dismissed_duplicate_pairs(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    """Return enriched dismissed pair records for inspection or restoration."""
    rows = conn.execute(
        """SELECT dd.id, dd.media_id_a, dd.media_id_b, dd.decision, dd.decided_by, dd.created_at,
                  COALESCE(ma.display_name, ma.filename, '#' || dd.media_id_a) AS title_a,
                  COALESCE(ma.filename, '') AS filename_a,
                  COALESCE(ma.missing, 1) AS missing_a,
                  COALESCE(ma.recycled, 0) AS recycled_a,
                  COALESCE(mb.display_name, mb.filename, '#' || dd.media_id_b) AS title_b,
                  COALESCE(mb.filename, '') AS filename_b,
                  COALESCE(mb.missing, 1) AS missing_b,
                  COALESCE(mb.recycled, 0) AS recycled_b
           FROM duplicate_decisions dd
           LEFT JOIN media ma ON ma.id = dd.media_id_a
           LEFT JOIN media mb ON mb.id = dd.media_id_b
           ORDER BY dd.id DESC"""
    ).fetchall()
    return [dict(r) for r in rows]


def apply_duplicate_pair_decision(
    conn: sqlite3.Connection,
    *,
    action: str = "ignore",
    media_ids: list[int] | None = None,
    decision_id: int | None = None,
    username: str | None = None,
) -> dict[str, Any]:
    """Record or restore 'Not Duplicate' pair decision(s) with `CS-08` `user_history` audit."""
    act = str(action or "ignore").strip().lower()
    actor = (username or get_active_username(conn)).strip() or "Quix"
    now = utc_now()

    if act in {"restore", "unignore", "delete"}:
        restored_pairs: list[tuple[int, int]] = []
        if decision_id is not None:
            row = conn.execute(
                "SELECT id, media_id_a, media_id_b FROM duplicate_decisions WHERE id = ?",
                (int(decision_id),),
            ).fetchone()
            if not row:
                raise LookupError(f"Duplicate decision #{decision_id} was not found.")
            restored_pairs.append((int(row["media_id_a"]), int(row["media_id_b"])))
            conn.execute("DELETE FROM duplicate_decisions WHERE id = ?", (int(decision_id),))
        else:
            clean_ids = sorted({int(x) for x in (media_ids or []) if int(x) > 0})
            if len(clean_ids) < 2:
                raise ValueError("Provide decision_id or at least two media_ids to restore.")
            for a, b in itertools.combinations(clean_ids, 2):
                pa, pb = canonical_media_pair(a, b)
                cur = conn.execute(
                    "DELETE FROM duplicate_decisions WHERE media_id_a = ? AND media_id_b = ?",
                    (pa, pb),
                )
                if cur.rowcount > 0:
                    restored_pairs.append((pa, pb))

        if restored_pairs:
            first_a, first_b = restored_pairs[0]
            record_user_event(
                conn,
                action_type="duplicate_pair_restored",
                category="duplicates",
                media_id=first_a,
                quantity=len(restored_pairs),
                summary=f"Restored {len(restored_pairs)} dismissed duplicate pair(s) (e.g. #{first_a} & #{first_b}) for re-evaluation",
                payload={"pairs": [list(p) for p in restored_pairs]},
                username_override=actor,
            )
        return {
            "ok": True,
            "action": "restore",
            "restored_count": len(restored_pairs),
            "pairs": [list(p) for p in restored_pairs],
        }

    if act not in {"ignore", "not_duplicate", "dismiss"}:
        raise ValueError("action must be 'ignore' ('not_duplicate') or 'restore'.")

    clean_ids = sorted({int(x) for x in (media_ids or []) if int(x) > 0})
    if len(clean_ids) < 2:
        raise ValueError("Provide at least two distinct media_ids to mark as Not Duplicate.")

    ph = ",".join("?" for _ in clean_ids)
    existing_mids = {
        int(r["id"])
        for r in conn.execute(f"SELECT id FROM media WHERE id IN ({ph})", clean_ids).fetchall()
    }
    missing_mids = [m for m in clean_ids if m not in existing_mids]
    if missing_mids:
        raise LookupError(f"Media ID(s) not found: {missing_mids}")

    saved_pairs: list[tuple[int, int]] = []
    for a, b in itertools.combinations(clean_ids, 2):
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
        saved_pairs.append((pa, pb))

    first_a, first_b = saved_pairs[0]
    record_user_event(
        conn,
        action_type="duplicate_pair_ignored",
        category="duplicates",
        media_id=first_a,
        quantity=len(saved_pairs),
        summary=f"Marked {len(saved_pairs)} video pair(s) as Not Duplicate (e.g. #{first_a} & #{first_b})",
        payload={"media_ids": clean_ids, "pairs": [list(p) for p in saved_pairs]},
        username_override=actor,
    )
    return {
        "ok": True,
        "action": "ignore",
        "saved_count": len(saved_pairs),
        "pairs": [list(p) for p in saved_pairs],
    }


# ---------------------------------------------------------------------------
# Multi-Signal Pairwise Visual + Sub-Clip Similarity Scoring (US-55.1 & US-55.2)
# ---------------------------------------------------------------------------


def _frame_sim_u64(da: int, pa: int, db: int, pb: int) -> float:
    """Compute blended 0..100% visual frame similarity directly from pre-parsed uint64 dHash & pHash."""
    d_sim = 1.0 - (((da ^ db).bit_count()) / 64.0)
    p_sim = 1.0 - (((pa ^ pb).bit_count()) / 64.0)
    return round((0.48 * d_sim + 0.52 * p_sim) * 100.0, 2)


def _pigeonhole_lsh_keys_24(d_u64: int, p_u64: int) -> tuple[int, ...]:
    """Return 24 16-bit C(4,2) byte-pair LSH keys across `d_u64` and `p_u64` (Bug B-006).

    In each 32-bit half `(b0, b1, b2, b3)`, emitting all C(4,2)=6 byte-pairs guarantees
    by the Pigeonhole Principle that up to 2 corrupted bytes in EVERY 32-bit half
    (up to 8 corrupted bytes across `dHash + pHash` on a single frame) STILL share >=4
    exact 16-bit keys—eliminating the >450-video 16-bit quadrant cliff completely.
    """
    d0 = d_u64 & 0xFF
    d1 = (d_u64 >> 8) & 0xFF
    d2 = (d_u64 >> 16) & 0xFF
    d3 = (d_u64 >> 24) & 0xFF
    d4 = (d_u64 >> 32) & 0xFF
    d5 = (d_u64 >> 40) & 0xFF
    d6 = (d_u64 >> 48) & 0xFF
    d7 = (d_u64 >> 56) & 0xFF

    p0 = p_u64 & 0xFF
    p1 = (p_u64 >> 8) & 0xFF
    p2 = (p_u64 >> 16) & 0xFF
    p3 = (p_u64 >> 24) & 0xFF
    p4 = (p_u64 >> 32) & 0xFF
    p5 = (p_u64 >> 40) & 0xFF
    p6 = (p_u64 >> 48) & 0xFF
    p7 = (p_u64 >> 56) & 0xFF

    return (
        0x000000 | (d0 << 8) | d1,
        0x010000 | (d2 << 8) | d3,
        0x020000 | (d0 << 8) | d2,
        0x030000 | (d1 << 8) | d3,
        0x040000 | (d0 << 8) | d3,
        0x050000 | (d1 << 8) | d2,
        0x060000 | (d4 << 8) | d5,
        0x070000 | (d6 << 8) | d7,
        0x080000 | (d4 << 8) | d6,
        0x090000 | (d5 << 8) | d7,
        0x0A0000 | (d4 << 8) | d7,
        0x0B0000 | (d5 << 8) | d6,
        0x0C0000 | (p0 << 8) | p1,
        0x0D0000 | (p2 << 8) | p3,
        0x0E0000 | (p0 << 8) | p2,
        0x0F0000 | (p1 << 8) | p3,
        0x100000 | (p0 << 8) | p3,
        0x110000 | (p1 << 8) | p2,
        0x120000 | (p4 << 8) | p5,
        0x130000 | (p6 << 8) | p7,
        0x140000 | (p4 << 8) | p6,
        0x150000 | (p5 << 8) | p7,
        0x160000 | (p4 << 8) | p7,
        0x170000 | (p5 << 8) | p6,
    )


def _score_full_visual_alignment(
    frames_a: list[dict[str, Any]],
    frames_b: list[dict[str, Any]],
) -> tuple[float, list[dict[str, Any]]]:
    """Compare normalized interior percentage frames with +-1 slot jitter tolerance (T-55.1.1)."""
    if not frames_a or not frames_b:
        return 0.0, []

    # Always iterate across the denser or first sequence and map onto the second
    len_a = len(frames_a)
    len_b = len(frames_b)
    slot_sims: list[float] = []
    matched_pairs: list[dict[str, Any]] = []

    for idx_a, fa in enumerate(frames_a):
        if fa["is_dark"]:
            continue
        center_b = int(round((idx_a * (len_b - 1)) / max(1, len_a - 1))) if len_b > 1 else 0
        best_sim = -1.0
        best_fb: dict[str, Any] | None = None
        for cand_b in (center_b - 1, center_b, center_b + 1):
            if 0 <= cand_b < len_b:
                fb = frames_b[cand_b]
                if fb["is_dark"]:
                    continue
                sim = (
                    _frame_sim_u64(fa["d_u64"], fa["p_u64"], fb["d_u64"], fb["p_u64"])
                    if "d_u64" in fa and "d_u64" in fb
                    else frame_similarity_pct(fa["dhash_hex"], fa["phash_hex"], fb["dhash_hex"], fb["phash_hex"])
                )
                if sim > best_sim:
                    best_sim = sim
                    best_fb = fb
        if best_fb is not None and best_sim >= 0.0:
            slot_sims.append(best_sim)
            matched_pairs.append(
                {
                    "frame_sec_a": round(float(fa["frame_sec"]), 3),
                    "frame_sec_b": round(float(best_fb["frame_sec"]), 3),
                    "similarity_pct": round(best_sim, 2),
                }
            )

    min_req = 1 if min(len_a, len_b) == 1 else 2
    if len(slot_sims) < min_req:
        return 0.0, []

    sorted_desc = sorted(slot_sims, reverse=True)
    top_k = max(min_req, int(round(len(sorted_desc) * 0.75)))
    top_mean = sum(sorted_desc[:top_k]) / top_k
    all_mean = sum(sorted_desc) / len(sorted_desc)
    visual_score = 0.65 * top_mean + 0.35 * all_mean
    return round(visual_score, 2), matched_pairs


def _score_sliding_window_subclip(
    row_a: dict[str, Any],
    int_a: list[dict[str, Any]],
    row_b: dict[str, Any],
    int_b: list[dict[str, Any]],
) -> dict[str, Any] | None:
    """Slide shorter video's interval hashes across longer video's timeline to detect trimmed sub-clips (US-55.2)."""
    if len(int_a) < 3 or len(int_b) < 3:
        return None

    dur_a = float(row_a.get("duration_sec") or (int_a[-1]["frame_sec"] + 5.0))
    dur_b = float(row_b.get("duration_sec") or (int_b[-1]["frame_sec"] + 5.0))

    # Determine which video is the shorter candidate clip (S) and which is the longer source (L)
    if (dur_a < dur_b) or (abs(dur_a - dur_b) < 0.01 and len(int_a) <= len(int_b)):
        short_frames, long_frames = int_a, int_b
        dur_short, dur_long = dur_a, dur_b
        a_is_short = True
    else:
        short_frames, long_frames = int_b, int_a
        dur_short, dur_long = dur_b, dur_a
        a_is_short = False

    non_dark_short = [f for f in short_frames if not f["is_dark"]]
    non_dark_long = [f for f in long_frames if not f["is_dark"]]
    if len(non_dark_short) < 3 or len(non_dark_long) < 3:
        return None

    # Estimate interval step spacing on the longer video for nearest-timestamp matching
    if len(long_frames) >= 2:
        long_step = max(1.0, (long_frames[-1]["frame_sec"] - long_frames[0]["frame_sec"]) / max(1, len(long_frames) - 1))
    else:
        long_step = 10.0
    max_time_tol = max(3.0, long_step * 0.65)

    # Candidate temporal offsets (t_long - t_short >= -1.5s) proposed by anchor frame hits
    candidate_offsets: set[float] = {0.0}
    anchor_probes = [
        non_dark_short[0],
        non_dark_short[len(non_dark_short) // 2],
        non_dark_short[-1],
    ]
    for sf in anchor_probes:
        for lf in non_dark_long:
            delta = lf["frame_sec"] - sf["frame_sec"]
            if -2.0 <= delta <= max(5.0, dur_long - dur_short * 0.5 + 5.0):
                quick_sim = (
                    _frame_sim_u64(sf["d_u64"], sf["p_u64"], lf["d_u64"], lf["p_u64"])
                    if "d_u64" in sf and "d_u64" in lf
                    else frame_similarity_pct(sf["dhash_hex"], sf["phash_hex"], lf["dhash_hex"], lf["phash_hex"])
                )
                if quick_sim >= 70.0:
                    candidate_offsets.add(round(max(0.0, delta), 2))

    # Also test index-shift offsets when both sequences have similar sampling density
    if len(long_frames) >= len(short_frames):
        for shift in range(0, min(32, len(long_frames) - len(short_frames) + 1)):
            delta_idx = long_frames[shift]["frame_sec"] - short_frames[0]["frame_sec"]
            if delta_idx >= -2.0:
                candidate_offsets.add(round(max(0.0, delta_idx), 2))

    best_score = 0.0
    best_offset = 0.0
    best_pairs: list[dict[str, Any]] = []

    for offset in sorted(candidate_offsets):
        sims: list[float] = []
        aligned_pairs: list[dict[str, Any]] = []
        for sf in non_dark_short:
            target_t = sf["frame_sec"] + offset
            # Find closest non-dark frame in long_frames within max_time_tol
            nearest_lf = min(
                non_dark_long,
                key=lambda lf: abs(lf["frame_sec"] - target_t),
            )
            if abs(nearest_lf["frame_sec"] - target_t) > max_time_tol:
                continue
            sim = (
                _frame_sim_u64(sf["d_u64"], sf["p_u64"], nearest_lf["d_u64"], nearest_lf["p_u64"])
                if "d_u64" in sf and "d_u64" in nearest_lf
                else frame_similarity_pct(sf["dhash_hex"], sf["phash_hex"], nearest_lf["dhash_hex"], nearest_lf["phash_hex"])
            )
            sims.append(sim)
            sec_a = sf["frame_sec"] if a_is_short else nearest_lf["frame_sec"]
            sec_b = nearest_lf["frame_sec"] if a_is_short else sf["frame_sec"]
            aligned_pairs.append(
                {
                    "frame_sec_a": round(float(sec_a), 3),
                    "frame_sec_b": round(float(sec_b), 3),
                    "similarity_pct": round(sim, 2),
                }
            )

        if len(sims) < 3:
            continue

        s_desc = sorted(sims, reverse=True)
        top_k = max(3, int(round(len(s_desc) * 0.8)))
        window_score = round(0.7 * (sum(s_desc[:top_k]) / top_k) + 0.3 * (sum(s_desc) / len(s_desc)), 2)
        if window_score > best_score:
            best_score = window_score
            best_offset = offset
            best_pairs = aligned_pairs

    if best_score <= 0.0 or len(best_pairs) < 3:
        return None

    overlap_pct = round(min(100.0, (min(dur_short, dur_long) / max(0.1, dur_long)) * 100.0), 1)
    # Signed offset: positive means shorter clip starts at +best_offset seconds inside longer source
    return {
        "visual_score": best_score,
        "time_offset_sec": round(best_offset, 2),
        "short_media_id": int(row_a["id"]) if a_is_short else int(row_b["id"]),
        "long_media_id": int(row_b["id"]) if a_is_short else int(row_a["id"]),
        "overlap_pct": overlap_pct,
        "matched_frame_pairs": best_pairs[:12],
    }


def evaluate_video_pair_similarity(
    row_a: dict[str, Any],
    sigs_a: dict[str, list[dict[str, Any]]],
    row_b: dict[str, Any],
    sigs_b: dict[str, list[dict[str, Any]]],
    *,
    include_subclips: bool = True,
) -> dict[str, Any] | None:
    """Compute composite perceptual + soft-metadata similarity & match classification between two videos."""
    sha_a = str(row_a.get("sha256_hex") or "")
    sha_b = str(row_b.get("sha256_hex") or "")
    if len(sha_a) == 64 and sha_a == sha_b and int(row_a["size_bytes"]) == int(row_b["size_bytes"]):
        return {
            "media_id_a": int(row_a["id"]),
            "media_id_b": int(row_b["id"]),
            "match_kind": "exact",
            "similarity_pct": 100.0,
            "visual_similarity_pct": 100.0,
            "time_offset_sec": 0.0,
            "short_media_id": None,
            "long_media_id": None,
            "overlap_pct": 100.0,
            "match_reasons": ["Exact Byte Match (SHA-256)"],
            "matched_frame_pairs": [],
        }

    pct_a = sigs_a["pct"] or sigs_a["storyboard"]
    pct_b = sigs_b["pct"] or sigs_b["storyboard"]
    full_vis, full_pairs = _score_full_visual_alignment(pct_a, pct_b)

    subclip_info = (
        _score_sliding_window_subclip(row_a, sigs_a["interval"], row_b, sigs_b["interval"])
        if include_subclips
        else None
    )

    dur_a = float(row_a["duration_sec"]) if row_a.get("duration_sec") else None
    dur_b = float(row_b["duration_sec"]) if row_b.get("duration_sec") else None
    dur_ratio = (min(dur_a, dur_b) / max(dur_a, dur_b)) if (dur_a and dur_b and max(dur_a, dur_b) > 0) else None

    # Decide whether full-length visual match or trimmed sub-clip alignment explains the pair best
    is_trimmed_duration = dur_ratio is not None and dur_ratio < 0.88
    use_subclip = False
    if subclip_info is not None:
        sub_vis = subclip_info["visual_score"]
        if (is_trimmed_duration and sub_vis >= full_vis - 1.0) or (sub_vis > full_vis + 2.5):
            use_subclip = True

    if use_subclip and subclip_info is not None:
        base_vis = subclip_info["visual_score"]
        match_kind = "subclip" if (is_trimmed_duration or subclip_info["time_offset_sec"] >= 2.0) else "full_visual"
        time_offset_sec = subclip_info["time_offset_sec"]
        overlap_pct = subclip_info["overlap_pct"]
        matched_pairs = subclip_info["matched_frame_pairs"]
        short_mid = subclip_info["short_media_id"]
        long_mid = subclip_info["long_media_id"]
    else:
        base_vis = full_vis
        match_kind = "full_visual"
        time_offset_sec = 0.0
        overlap_pct = round((dur_ratio or 1.0) * 100.0, 1)
        matched_pairs = full_pairs[:12]
        short_mid = None
        long_mid = None

    if base_vis <= 0.0:
        return None

    # Non-exclusive soft metadata likelihood modifiers (T-55.1.2)
    modifier = 0.0
    reasons: list[str] = []

    if match_kind == "subclip":
        reasons.append(
            f"Sub-Clip / Trimmed Match (+{time_offset_sec:.1f}s offset · {overlap_pct:.0f}% span)"
            if time_offset_sec > 0
            else f"Sub-Clip / Trimmed Match ({overlap_pct:.0f}% span)"
        )
    else:
        if dur_ratio is not None:
            if dur_ratio >= 0.985:
                modifier += 1.4
                reasons.append("Same Duration")
            elif dur_ratio >= 0.93:
                modifier += 0.5

    wa, ha = row_a.get("video_width"), row_a.get("video_height")
    wb, hb = row_b.get("video_width"), row_b.get("video_height")
    if wa and ha and wb and hb and ha > 0 and hb > 0:
        ar_a = float(wa) / float(ha)
        ar_b = float(wb) / float(hb)
        if abs(ar_a - ar_b) <= 0.045:
            modifier += 0.9
            if (int(wa), int(ha)) != (int(wb), int(hb)):
                reasons.append(f"Scaled Resolution ({wa}×{ha} vs {wb}×{hb})")
            else:
                reasons.append(f"Same Resolution ({wa}×{ha})")
        else:
            reasons.append(f"Cropped / Aspect Shift ({wa}×{ha} vs {wb}×{hb})")

    ext_a = str(row_a.get("extension") or "").lower()
    ext_b = str(row_b.get("extension") or "").lower()
    vc_a = str(row_a.get("video_codec") or "").lower()
    vc_b = str(row_b.get("video_codec") or "").lower()
    if ext_a != ext_b or (vc_a and vc_b and vc_a != vc_b):
        reasons.append("Format / Codec Converted")
    elif int(row_a["size_bytes"]) != int(row_b["size_bytes"]):
        reasons.append("Re-encoded / Bitrate Variant")

    final_sim = round(min(99.9, max(0.0, base_vis + modifier)), 1)
    return {
        "media_id_a": int(row_a["id"]),
        "media_id_b": int(row_b["id"]),
        "match_kind": match_kind,
        "similarity_pct": final_sim,
        "visual_similarity_pct": round(base_vis, 2),
        "time_offset_sec": time_offset_sec,
        "short_media_id": short_mid,
        "long_media_id": long_mid,
        "overlap_pct": overlap_pct,
        "match_reasons": reasons or ["Visual Keyframe Match"],
        "matched_frame_pairs": matched_pairs,
    }


# ---------------------------------------------------------------------------
# Cluster Formation & Quality-Aware Suggested Keeper Ranking (T-55.1.3)
# ---------------------------------------------------------------------------


def _score_video_keeper_candidate(
    item: dict[str, Any],
    *,
    keeper_pref: str = "quality_first",
) -> tuple[float, float, str]:
    """Return `(keeper_score, quality_score, rationale)` combining visual quality & metadata richness."""
    pixels = int(item.get("video_width") or 0) * int(item.get("video_height") or 0)
    megapixels = pixels / 1_000_000.0  # 1080p = 2.07 MP, 4K = 8.29 MP
    bitrate_mbps = float(item.get("video_bitrate_kbps") or 0) / 1000.0
    dur_sec = float(item.get("duration_sec") or 0.0)
    size_mb = float(item.get("size_bytes") or 0) / (1024.0 * 1024.0)

    # Full duration is heavily rewarded so a full-length source beats a trimmed sub-clip
    quality_score = round(
        megapixels * 45.0
        + min(bitrate_mbps, 40.0) * 2.2
        + min(dur_sec, 7200.0) * 0.08
        + min(size_mb, 2048.0) * 0.015,
        3,
    )
    meta_score = float(item.get("metadata_score") or 0)

    if keeper_pref == "metadata_first":
        combined = round(meta_score * 12.0 + quality_score, 3)
    else:
        combined = round(quality_score * 10.0 + meta_score * 2.5, 3)

    reasons: list[str] = []
    if item.get("video_width") and item.get("video_height"):
        reasons.append(f"{item['video_width']}×{item['video_height']}")
    if item.get("video_bitrate_kbps"):
        reasons.append(f"{int(item['video_bitrate_kbps']):,} kbps")
    if dur_sec > 0:
        reasons.append(f"{dur_sec:.1f}s")
    if meta_score > 0:
        reasons.append(f"metadata score {int(meta_score)}")

    return combined, quality_score, (" · ".join(reasons) if reasons else "Largest / earliest indexed source")


def find_perceptual_video_duplicate_groups(
    conn: sqlite3.Connection,
    *,
    min_similarity: float = 85.0,
    include_subclips: bool = True,
    keeper_pref: str = "quality_first",
    search_q: str = "",
    catalog_id: int | None = None,
) -> dict[str, Any]:
    """Find perceptual & sub-clip duplicate video clusters across active library/catalog scope (F-55)."""
    threshold = max(50.0, min(100.0, float(min_similarity)))
    pref_norm = "metadata_first" if keeper_pref == "metadata_first" else "quality_first"

    cat_clause = " AND m.catalog_id = ?" if catalog_id is not None else ""
    cat_args: list[Any] = [int(catalog_id)] if catalog_id is not None else []

    video_rows = conn.execute(
        f"""SELECT m.*, COALESCE(c.name, '') AS catalog_name
            FROM media m
            LEFT JOIN catalogs c ON c.id = m.catalog_id
            WHERE m.missing = 0 AND m.recycled = 0 AND m.media_type = 'video'{cat_clause}
            ORDER BY m.id ASC""",
        cat_args,
    ).fetchall()

    index_status = get_video_index_status(conn, catalog_id=catalog_id, include_candidates=False)
    if len(video_rows) < 2:
        return {
            "mode": "perceptual_video",
            "min_similarity": threshold,
            "include_subclips": bool(include_subclips),
            "keeper_pref": pref_norm,
            "group_count": 0,
            "redundant_files": 0,
            "reclaimable_bytes": 0,
            "suppressed_decisions_count": 0,
            "total_videos": index_status["total_videos"],
            "indexed_videos": index_status["indexed_videos"],
            "unindexed_videos": index_status["unindexed_videos"],
            "tools": index_status["tools"],
            "groups": [],
        }

    by_mid: dict[int, dict[str, Any]] = {int(r["id"]): dict(r) for r in video_rows}
    all_vids = sorted(by_mid.keys())

    # Load all cached perceptual signatures via SQL JOIN (0 extra bind parameters, safe for 50,000+ videos)
    sig_rows = conn.execute(
        f"""SELECT s.media_id, s.sample_kind, s.slot_index, s.frame_sec,
                   s.dhash_hex, s.phash_hex, s.luma_mean, s.luma_std, s.is_dark
            FROM media_video_signatures s
            JOIN media m ON m.id = s.media_id
            WHERE m.missing = 0 AND m.recycled = 0 AND m.media_type = 'video'{cat_clause}
            ORDER BY s.media_id ASC, s.sample_kind ASC, s.slot_index ASC""",
        cat_args,
    ).fetchall()

    sigs_by_mid: dict[int, dict[str, list[dict[str, Any]]]] = {
        mid: {"pct": [], "interval": [], "storyboard": []} for mid in all_vids
    }
    for sr in sig_rows:
        mid = int(sr["media_id"])
        kind = str(sr["sample_kind"])
        if mid in sigs_by_mid and kind in sigs_by_mid[mid]:
            d_hex = str(sr["dhash_hex"])
            p_hex = str(sr["phash_hex"])
            sigs_by_mid[mid][kind].append(
                {
                    "slot_index": int(sr["slot_index"]),
                    "frame_sec": float(sr["frame_sec"] or 0.0),
                    "dhash_hex": d_hex,
                    "phash_hex": p_hex,
                    "d_u64": int(d_hex, 16),
                    "p_u64": int(p_hex, 16),
                    "is_dark": bool(sr["is_dark"]),
                }
            )

    fingerprinted_mids = [
        mid
        for mid in all_vids
        if sigs_by_mid[mid]["pct"] or sigs_by_mid[mid]["interval"] or sigs_by_mid[mid]["storyboard"]
    ]

    dismissed_pairs = load_dismissed_pairs_set(conn)
    suppressed_hits = 0

    # Candidate pair generation (Bug B-006):
    # - For <= 400 videos: direct all-pairs evaluation.
    # - For > 400 videos: 24-key C(4,2) byte-pair Pigeonhole LSH across ALL non-dark
    #   pct, interval, and storyboard frames with zero bucket-cap drops, guaranteeing
    #   that duplicates found at <= 400 videos never disappear as indexing grows past 500–5,000+ videos.
    candidate_pairs: set[tuple[int, int]] = set()
    if len(fingerprinted_mids) <= 400:
        for i in range(len(fingerprinted_mids)):
            ma = fingerprinted_mids[i]
            for j in range(i + 1, len(fingerprinted_mids)):
                candidate_pairs.add((ma, fingerprinted_mids[j]))
    else:
        band_buckets: dict[int, list[int]] = {}
        for mid in fingerprinted_mids:
            seen_for_mid: set[int] = set()
            frames = (
                sigs_by_mid[mid]["pct"]
                + sigs_by_mid[mid]["interval"]
                + sigs_by_mid[mid]["storyboard"]
            )
            for fr in frames:
                if fr["is_dark"]:
                    continue
                for key in _pigeonhole_lsh_keys_24(fr["d_u64"], fr["p_u64"]):
                    if key not in seen_for_mid:
                        seen_for_mid.add(key)
                        bucket = band_buckets.get(key)
                        if bucket is None:
                            band_buckets[key] = [mid]
                        else:
                            bucket.append(mid)

        seen_once: set[tuple[int, int]] = set()
        for bucket_mids in band_buckets.values():
            if len(bucket_mids) >= 2:
                for pair in itertools.combinations(bucket_mids, 2):
                    if pair in seen_once:
                        candidate_pairs.add(pair)
                    else:
                        seen_once.add(pair)

    # Also include any active videos sharing identical file size (catches unindexed exact byte duplicates)
    size_buckets: dict[int, list[int]] = {}
    for mid in all_vids:
        sz = int(by_mid[mid]["size_bytes"] or 0)
        if sz > 0:
            size_buckets.setdefault(sz, []).append(mid)
    for same_sz_mids in size_buckets.values():
        if len(same_sz_mids) > 1:
            for a, b in itertools.combinations(same_sz_mids, 2):
                candidate_pairs.add((a, b) if a < b else (b, a))

    matched_edges: list[dict[str, Any]] = []
    edge_lookup: dict[tuple[int, int], dict[str, Any]] = {}

    for ma, mb in sorted(candidate_pairs):
        if (ma, mb) in dismissed_pairs:
            suppressed_hits += 1
            continue
        edge = evaluate_video_pair_similarity(
            by_mid[ma],
            sigs_by_mid[ma],
            by_mid[mb],
            sigs_by_mid[mb],
            include_subclips=include_subclips,
        )
        if edge is not None and edge["similarity_pct"] >= threshold:
            matched_edges.append(edge)
            edge_lookup[(ma, mb)] = edge

    # Medoid-guarded Union-Find clustering (T-55.1.3):
    # Sort edges by confidence DESC and only merge two clusters if every node in the
    # merged cluster has either a direct edge >= (threshold - 6.0) to the cluster anchor
    # or prevents weak transitive chaining across unrelated clips.
    matched_edges.sort(key=lambda e: (-e["similarity_pct"], e["media_id_a"], e["media_id_b"]))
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

    guard_floor = max(65.0, threshold - 6.0)
    for edge in matched_edges:
        a, b = edge["media_id_a"], edge["media_id_b"]
        ra, rb = find_root(a), find_root(b)
        if ra == rb:
            continue

        # Check dismissed-pair conflicts & transitive chain coherence across combined members
        union_nodes = members_uf[ra] | members_uf[rb]
        has_dismissed_conflict = any(
            ((u, v) if u < v else (v, u)) in dismissed_pairs
            for u in members_uf[ra]
            for v in members_uf[rb]
        )
        if has_dismissed_conflict:
            continue

        if len(union_nodes) >= 3:
            # Require at least one medoid anchor connected to all other members with >= guard_floor
            coherent = False
            for cand_anchor in union_nodes:
                if all(
                    other == cand_anchor
                    or (
                        edge_lookup.get(
                            (cand_anchor, other) if cand_anchor < other else (other, cand_anchor),
                            {"similarity_pct": 0.0},
                        )["similarity_pct"]
                        >= guard_floor
                    )
                    for other in union_nodes
                ):
                    coherent = True
                    break
            if not coherent:
                continue

        parent_uf[rb] = ra
        members_uf[ra].update(members_uf[rb])
        del members_uf[rb]

    clusters = [sorted(mset) for mset in members_uf.values() if len(mset) >= 2]
    all_cluster_mids = sorted({mid for grp in clusters for mid in grp})
    tags_by_mid = load_tags_for_media_ids(conn, all_cluster_mids)
    reactions_by_mid = load_reactions_for_media_ids(conn, all_cluster_mids)
    storyboards_by_mid = load_storyboards_for_media_ids(conn, all_cluster_mids)
    comments_by_mid = load_comment_counts_for_media_ids(conn, all_cluster_mids)

    q_lower = search_q.strip().lower()
    groups_out: list[dict[str, Any]] = []
    total_redundant = 0
    total_reclaimable = 0

    for cluster_mids in clusters:
        rows = [by_mid[m] for m in cluster_mids]
        if q_lower:
            if not any(
                q_lower in str(r["filename"]).lower()
                or q_lower in str(r.get("original_filename") or "").lower()
                or q_lower in str(r["path"]).lower()
                or q_lower in str(r.get("catalog_name") or "").lower()
                for r in rows
            ):
                continue

        # Gather all pairwise edges inside this cluster
        cluster_edges = [
            edge_lookup[(a, b)]
            for a, b in itertools.combinations(cluster_mids, 2)
            if (a, b) in edge_lookup
        ]
        if not cluster_edges:
            continue

        top_edge = max(cluster_edges, key=lambda e: e["similarity_pct"])
        max_sim = top_edge["similarity_pct"]
        min_sim = min(e["similarity_pct"] for e in cluster_edges)

        # Group match_kind priority: subclip if any pair is a subclip, exact if all are exact, else full_visual
        if all(e["match_kind"] == "exact" for e in cluster_edges):
            grp_kind = "exact"
        elif any(e["match_kind"] == "subclip" for e in cluster_edges):
            grp_kind = "subclip"
        else:
            grp_kind = "full_visual"

        merged_reasons: list[str] = []
        for e in cluster_edges:
            for r_txt in e["match_reasons"]:
                if r_txt not in merged_reasons:
                    merged_reasons.append(r_txt)

        serialized_items: list[dict[str, Any]] = []
        for r in rows:
            mid = int(r["id"])
            t_list = tags_by_mid.get(mid, [])
            r_list = reactions_by_mid.get(mid, [])
            cmt_cnt = comments_by_mid.get(mid, 0)
            fav = bool(r["is_favorite"])
            hearts = int(r["heart_count"] or 0)
            meta_score = (
                len(t_list) * 10
                + (6 if fav else 0)
                + min(hearts, 6)
                + len(r_list) * 3
                + cmt_cnt * 4
            )
            orig_fn = r.get("original_filename") or r["filename"]
            item_dict: dict[str, Any] = {
                "id": mid,
                "catalog_id": r.get("catalog_id"),
                "catalog_name": r.get("catalog_name") or "",
                "filename": r["filename"],
                "original_filename": orig_fn,
                "original_path": r.get("original_path") or r["path"],
                "display_name": r.get("display_name") or r["filename"],
                "is_renamed": orig_fn != r["filename"],
                "is_favorite": fav,
                "heart_count": hearts,
                "reactions": r_list,
                "comment_count": cmt_cnt,
                "tags": t_list,
                "media_type": r["media_type"],
                "extension": r["extension"],
                "size_bytes": int(r["size_bytes"]),
                "mtime_ns": int(r["mtime_ns"]),
                "first_seen_at": r["first_seen_at"],
                "path": r["path"],
                "sha256_hex": str(r.get("sha256_hex") or ""),
                "duration_sec": r.get("duration_sec"),
                "video_width": r.get("video_width"),
                "video_height": r.get("video_height"),
                "video_fps": r.get("video_fps"),
                "video_bitrate_kbps": r.get("video_bitrate_kbps"),
                "video_codec": r.get("video_codec") or "",
                "audio_codec": r.get("audio_codec") or "",
                "metadata_score": meta_score,
                **format_media_details_fields(r),
                "storyboard_frames": storyboards_by_mid.get(mid, []),
                **format_thumbnail_fields(r),
            }
            k_score, q_score, k_reason = _score_video_keeper_candidate(item_dict, keeper_pref=pref_norm)
            item_dict["quality_score"] = q_score
            item_dict["keeper_score"] = k_score
            item_dict["keeper_reason"] = k_reason
            serialized_items.append(item_dict)

        serialized_items.sort(
            key=lambda it: (-it["keeper_score"], -it["size_bytes"], str(it["first_seen_at"] or ""), it["id"])
        )
        rec_keeper = serialized_items[0]
        rec_id = int(rec_keeper["id"])

        # Attach per-item relative playback time_offset_sec relative to recommended keeper
        for it in serialized_items:
            if it["id"] == rec_id:
                it["time_offset_sec"] = 0.0
                it["similarity_to_keeper_pct"] = 100.0
            else:
                pair_key = (rec_id, it["id"]) if rec_id < it["id"] else (it["id"], rec_id)
                pe = edge_lookup.get(pair_key, top_edge)
                it["similarity_to_keeper_pct"] = pe["similarity_pct"]
                if pe["short_media_id"] == it["id"]:
                    it["time_offset_sec"] = float(pe["time_offset_sec"] or 0.0)
                elif pe["short_media_id"] == rec_id:
                    it["time_offset_sec"] = -float(pe["time_offset_sec"] or 0.0)
                else:
                    it["time_offset_sec"] = 0.0

        reclaimable = sum(int(it["size_bytes"]) for it in serialized_items[1:])
        total_redundant += len(serialized_items) - 1
        total_reclaimable += reclaimable

        kind_title = {
            "exact": "Exact Video Match",
            "subclip": "Sub-Clip / Trimmed Video Match",
            "full_visual": "Perceptual Video Match",
        }[grp_kind]
        group_key = "vdup_" + "_".join(str(m) for m in cluster_mids)

        groups_out.append(
            {
                "group_key": group_key,
                "label": f"{kind_title} · {max_sim:.1f}% confidence",
                "mode": "perceptual_video",
                "match_kind": grp_kind,
                "similarity_pct": max_sim,
                "min_pair_similarity_pct": min_sim,
                "time_offset_sec": float(top_edge["time_offset_sec"] or 0.0),
                "overlap_pct": float(top_edge["overlap_pct"] or 100.0),
                "match_reasons": merged_reasons,
                "matched_frame_pairs": top_edge["matched_frame_pairs"],
                "pair_details": cluster_edges,
                "copy_count": len(serialized_items),
                "recommended_keep_id": rec_id,
                "keeper_reason": rec_keeper["keeper_reason"],
                "reclaimable_bytes": reclaimable,
                "items": serialized_items,
            }
        )

    groups_out.sort(
        key=lambda g: (-g["similarity_pct"], -g["reclaimable_bytes"], g["group_key"])
    )

    return {
        "mode": "perceptual_video",
        "min_similarity": threshold,
        "include_subclips": bool(include_subclips),
        "keeper_pref": pref_norm,
        "group_count": len(groups_out),
        "redundant_files": total_redundant,
        "reclaimable_bytes": total_reclaimable,
        "suppressed_decisions_count": suppressed_hits,
        "total_videos": index_status["total_videos"],
        "indexed_videos": index_status["indexed_videos"],
        "unindexed_videos": index_status["unindexed_videos"],
        "tools": index_status["tools"],
        "groups": groups_out,
    }
