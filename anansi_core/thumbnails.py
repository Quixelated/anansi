"""Pure-stdlib PNG/JPEG dimension parser, ~400px video thumbnail store & ffmpeg helper."""

from __future__ import annotations

import math
import shutil
import sqlite3
import struct
import subprocess
from pathlib import Path
from typing import Any
from urllib.parse import quote

from . import config
from .catalogs import build_catalog_filter_sql
from .db import get_setting, utc_now
from .renamer import escape_like_literal
from .tags import get_descendant_ids, load_tag_map




VALID_THUMBNAIL_SAMPLING_MODES = {"auto", "interval_sec", "fixed_count"}


def get_thumbnail_config(conn: sqlite3.Connection) -> dict[str, Any]:
    """Read validated thumbnail dimensions, quality, and sampling frequency parameters from SQLite (US-30.1 & F-48)."""
    raw_w = get_setting(conn, "thumbnail_width_px", str(config.THUMBNAIL_TARGET_WIDTH))
    width_px = int(raw_w) if str(raw_w).isdigit() else config.THUMBNAIL_TARGET_WIDTH
    width_px = max(160, min(1280, width_px))

    raw_q = get_setting(conn, "thumbnail_quality", "86")
    quality = int(raw_q) if str(raw_q).isdigit() else 86
    quality = max(30, min(100, quality))

    auto_gen = get_setting(conn, "thumbnail_auto_generate", "true") == "true"

    mode = get_setting(conn, "thumbnail_sampling_mode", "auto").strip().lower()
    if mode not in VALID_THUMBNAIL_SAMPLING_MODES:
        mode = "auto"

    raw_int = get_setting(conn, "thumbnail_interval_sec", "30")
    interval_sec = int(raw_int) if str(raw_int).isdigit() else 30
    interval_sec = max(1, min(3600, interval_sec))

    raw_cnt = get_setting(conn, "thumbnail_fixed_count", "8")
    fixed_count = int(raw_cnt) if str(raw_cnt).isdigit() else 8
    fixed_count = max(1, min(60, fixed_count))

    raw_scrub = get_setting(conn, "thumbnail_scrub_interval_ms", "1500")
    scrub_ms = int(raw_scrub) if str(raw_scrub).isdigit() else 1500
    scrub_ms = max(300, min(5000, scrub_ms))

    return {
        "thumbnail_width_px": width_px,
        "thumbnail_quality": quality,
        "thumbnail_auto_generate": auto_gen,
        "thumbnail_sampling_mode": mode,
        "thumbnail_interval_sec": interval_sec,
        "thumbnail_fixed_count": fixed_count,
        "thumbnail_scrub_interval_ms": scrub_ms,
    }


def _quality_to_ffmpeg_qscale(quality_pct: int) -> int:
    """Map 30..100 user quality slider onto ffmpeg MJPEG `-q:v` scale (31 worst .. 2 best)."""
    clamped = max(30, min(100, int(quality_pct)))
    return max(2, min(31, int(round(31 - ((clamped - 30) / 70.0) * 29))))


def parse_image_dimensions(data: bytes) -> tuple[str, int, int]:
    """Read PNG or JPEG header dimensions using only Python's standard library."""
    if len(data) < 24:
        raise ValueError("Thumbnail image payload is too small.")

    if data[:8] == b"\x89PNG\r\n\x1a\n" and data[12:16] == b"IHDR":
        width, height = struct.unpack(">II", data[16:24])
        if width <= 0 or height <= 0:
            raise ValueError("Invalid PNG thumbnail dimensions.")
        return (".png", int(width), int(height))

    if data[:2] == b"\xff\xd8":
        idx = 2
        size = len(data)
        sof_markers = {
            0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7,
            0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF,
        }
        while idx < size - 1:
            while idx < size and data[idx] != 0xFF:
                idx += 1
            while idx < size and data[idx] == 0xFF:
                idx += 1
            if idx >= size:
                break
            marker = data[idx]
            idx += 1
            if marker in {0xD8, 0xD9} or (0xD0 <= marker <= 0xD7):
                continue
            if idx + 2 > size:
                break
            seg_len = struct.unpack(">H", data[idx: idx + 2])[0]
            if seg_len < 2 or idx + seg_len > size:
                break
            if marker in sof_markers and seg_len >= 7:
                height, width = struct.unpack(">HH", data[idx + 3: idx + 7])
                if width <= 0 or height <= 0:
                    raise ValueError("Invalid JPEG thumbnail dimensions.")
                return (".jpg", int(width), int(height))
            idx += seg_len
        raise ValueError("Could not parse dimensions from JPEG thumbnail.")

    raise ValueError("Thumbnail must be a valid JPEG or PNG image.")


def format_thumbnail_fields(row: sqlite3.Row | dict[str, Any]) -> dict[str, Any]:
    """Build consistent thumbnail metadata fields for API responses."""
    mid = int(row["id"])
    tfile = str(row["thumbnail_file"] or "")
    has_thumb = bool(tfile) and (config.THUMBNAILS_DIR / tfile).is_file()
    ver = str(row["thumbnail_updated_at"] or "")
    return {
        "has_thumbnail": has_thumb,
        "thumbnail_url": f"/thumbnails/{mid}?v={quote(ver)}" if has_thumb else None,
        "thumbnail_frame_sec": row["thumbnail_frame_sec"],
        "thumbnail_is_manual": bool(row["thumbnail_is_manual"]),
        "thumbnail_width": row["thumbnail_width"],
        "thumbnail_height": row["thumbnail_height"],
        "thumbnail_updated_at": row["thumbnail_updated_at"],
    }


def save_thumbnail_bytes(
    conn: sqlite3.Connection,
    media_id: int,
    image_bytes: bytes,
    frame_sec: float | None,
    is_manual: bool,
) -> dict[str, Any]:
    """Write a ~400px video thumbnail atomically under data/thumbnails/ and update SQLite."""
    ext, width, height = parse_image_dimensions(image_bytes)
    config.THUMBNAILS_DIR.mkdir(parents=True, exist_ok=True)

    for other_ext in (".jpg", ".png"):
        stale = config.THUMBNAILS_DIR / f"media_{media_id}{other_ext}"
        if other_ext != ext and stale.exists():
            try:
                stale.unlink()
            except OSError:
                pass

    filename = f"media_{media_id}{ext}"
    target = config.THUMBNAILS_DIR / filename
    tmp_target = config.THUMBNAILS_DIR / f".tmp_media_{media_id}{ext}"
    tmp_target.write_bytes(image_bytes)
    tmp_target.replace(target)

    updated_at = utc_now()
    conn.execute(
        """UPDATE media
           SET thumbnail_file = ?,
               thumbnail_frame_sec = ?,
               thumbnail_is_manual = ?,
               thumbnail_width = ?,
               thumbnail_height = ?,
               thumbnail_updated_at = ?
           WHERE id = ?""",
        (
            filename,
            round(float(frame_sec), 3) if frame_sec is not None else None,
            1 if is_manual else 0,
            width,
            height,
            updated_at,
            media_id,
        ),
    )
    return {
        "has_thumbnail": True,
        "thumbnail_url": f"/thumbnails/{media_id}?v={quote(updated_at)}",
        "thumbnail_frame_sec": round(float(frame_sec), 3) if frame_sec is not None else None,
        "thumbnail_is_manual": bool(is_manual),
        "thumbnail_width": width,
        "thumbnail_height": height,
        "thumbnail_updated_at": updated_at,
    }


def try_ffmpeg_middle_thumbnail(conn: sqlite3.Connection, media_id: int) -> dict[str, Any] | None:
    """Optional local ffmpeg middle-frame 400px thumbnail extractor if ffmpeg is on PATH."""
    ffmpeg_bin = shutil.which("ffmpeg")
    if not ffmpeg_bin:
        return None

    row = conn.execute(
        "SELECT path, root_path, media_type, thumbnail_file, thumbnail_is_manual "
        "FROM media WHERE id = ? AND missing = 0 AND recycled = 0",
        (media_id,),
    ).fetchone()
    if not row or row["media_type"] != "video":
        return None
    if row["thumbnail_is_manual"] and row["thumbnail_file"] and (config.THUMBNAILS_DIR / row["thumbnail_file"]).is_file():
        return None

    try:
        root = Path(row["root_path"]).resolve(strict=True)
        video_path = Path(row["path"]).resolve(strict=True)
        video_path.relative_to(root)
    except (OSError, ValueError):
        return None

    duration_sec: float | None = None
    ffprobe_bin = shutil.which("ffprobe")
    if ffprobe_bin:
        try:
            probe = subprocess.run(
                [
                    ffprobe_bin, "-v", "error",
                    "-show_entries", "format=duration",
                    "-of", "default=noprint_wrappers=1:nokey=1",
                    str(video_path),
                ],
                capture_output=True,
                text=True,
                timeout=8,
                check=False,
            )
            parsed = float(probe.stdout.strip())
            if parsed > 0:
                duration_sec = parsed
        except (OSError, ValueError, subprocess.SubprocessError):
            duration_sec = None

    tcfg = get_thumbnail_config(conn)
    target_w = tcfg["thumbnail_width_px"]
    qscale = _quality_to_ffmpeg_qscale(tcfg["thumbnail_quality"])
    midpoint = round(duration_sec / 2.0, 3) if duration_sec else 0.0
    try:
        proc = subprocess.run(
            [
                ffmpeg_bin, "-hide_banner", "-loglevel", "error",
                "-ss", str(midpoint),
                "-i", str(video_path),
                "-frames:v", "1",
                "-vf", f"scale={target_w}:-1",
                "-q:v", str(qscale),
                "-f", "image2pipe",
                "-vcodec", "mjpeg",
                "pipe:1",
            ],
            capture_output=True,
            timeout=12,
            check=False,
        )
        if proc.returncode == 0 and proc.stdout.startswith(b"\xff\xd8"):
            return save_thumbnail_bytes(
                conn, media_id, proc.stdout, frame_sec=midpoint, is_manual=False
            )
    except (OSError, ValueError, subprocess.SubprocessError):
        return None
    return None


def query_thumbnail_candidates(
    conn: sqlite3.Connection,
    *,
    scope: str = "missing",
    catalog_id: int | None = None,
    tag_id: int | None = None,
    include_descendants: bool = True,
    media_type: str = "video",
    extension: str = "",
    favorites_only: bool = False,
    search_q: str = "",
    skip_manual: bool = True,
    limit: int = 2000,
) -> dict[str, Any]:
    """Query active catalog media matching Filtered Batch Thumbnail criteria (US-30.2)."""
    cat_sql, cat_args = build_catalog_filter_sql(catalog_id, table_alias="m")
    where_sql = f" FROM media m WHERE m.missing = 0 AND m.recycled = 0{cat_sql}"
    args: list[Any] = [*cat_args]

    if media_type in {"video", "image"}:
        where_sql += " AND m.media_type = ?"
        args.append(media_type)

    if scope == "missing":
        where_sql += " AND (m.thumbnail_file IS NULL OR TRIM(m.thumbnail_file) = '')"

    if skip_manual:
        where_sql += " AND COALESCE(m.thumbnail_is_manual, 0) = 0"

    if favorites_only:
        where_sql += " AND m.is_favorite = 1"

    if extension.strip():
        ext = extension.strip().lower()
        if not ext.startswith("."):
            ext = "." + ext
        where_sql += " AND m.extension = ?"
        args.append(ext)

    if tag_id is not None:
        tag_map = load_tag_map(conn)
        if tag_id in tag_map:
            tids = [tag_id, *sorted(get_descendant_ids(tag_id, tag_map))] if include_descendants else [tag_id]
            ph = ",".join("?" for _ in tids)
            where_sql += f" AND EXISTS (SELECT 1 FROM media_tags mt WHERE mt.media_id = m.id AND mt.tag_id IN ({ph}))"
            args.extend(tids)

    if search_q.strip():
        esc = escape_like_literal(search_q.strip())
        where_sql += (
            " AND (m.filename LIKE ? ESCAPE '\\' "
            "OR m.original_filename LIKE ? ESCAPE '\\' "
            "OR m.display_name LIKE ? ESCAPE '\\')"
        )
        args.extend([f"%{esc}%"] * 3)

    rows = conn.execute(
        "SELECT m.id, m.filename, m.display_name, m.media_type, m.extension, "
        "m.thumbnail_file, m.thumbnail_is_manual"
        + where_sql
        + " ORDER BY m.path COLLATE NOCASE ASC LIMIT ?",
        [*args, max(1, min(int(limit), 10000))],
    ).fetchall()

    items: list[dict[str, Any]] = []
    for r in rows:
        tfile = str(r["thumbnail_file"] or "")
        has_disk_thumb = bool(tfile) and (config.THUMBNAILS_DIR / tfile).is_file()
        if scope == "missing" and has_disk_thumb:
            continue
        items.append(
            {
                "id": int(r["id"]),
                "filename": r["filename"],
                "display_name": r["display_name"] or r["filename"],
                "media_type": r["media_type"],
                "extension": r["extension"],
                "has_thumbnail": has_disk_thumb,
                "thumbnail_is_manual": bool(r["thumbnail_is_manual"]),
            }
        )

    return {
        "count": len(items),
        "has_local_ffmpeg": shutil.which("ffmpeg") is not None,
        "config": get_thumbnail_config(conn),
        "items": items,
    }


# ---------------------------------------------------------------------------
# Feature F-46: Multi-Thumbnail Video Storyboard Strip & 512 KB Storage Cap
# ---------------------------------------------------------------------------


def compute_target_thumbnail_count(
    duration_sec: float | None,
    *,
    sampling_mode: str = "auto",
    interval_sec: int = 30,
    fixed_count: int = 8,
) -> int:
    """Compute target storyboard thumbnail count from video duration & sampling mode (US-46.1 & F-48).

    Modes:
      - `"auto"` (default): >=5 thumbnails for <=10 min, 10 for 10-20 min, 1 per 3 min (`ceil(min/3)`) for >20 min.
      - `"interval_sec"`: 1 thumbnail every `interval_sec` seconds (`max(1, floor(duration_sec / interval_sec))`).
      - `"fixed_count"`: exact configured `fixed_count` thumbnails per video (1..60).
    """
    mode = (sampling_mode or "auto").strip().lower()
    if mode == "fixed_count":
        return max(1, min(60, int(fixed_count or 8)))

    if mode == "interval_sec":
        step = max(1, min(3600, int(interval_sec or 30)))
        if duration_sec is None or duration_sec <= 0:
            return 5
        dur = float(duration_sec)
        if dur <= step:
            return 1
        return max(1, min(120, int(math.floor(dur / step))))

    if duration_sec is None or duration_sec <= 0:
        return 5
    minutes = float(duration_sec) / 60.0
    if minutes <= 10.0:
        return 5
    if minutes <= 20.0:
        return 10
    return max(1, int(math.ceil(minutes / 3.0)))


def compute_evenly_spaced_timestamps(duration_sec: float | None, count: int) -> list[float]:
    """Return `count` evenly spaced interior timestamps across `duration_sec`."""
    n = max(1, int(count))
    if duration_sec is None or duration_sec <= 0:
        return [0.0] if n == 1 else [float(i) for i in range(n)]
    dur = float(duration_sec)
    return [round(((i + 1) / (n + 1)) * dur, 3) for i in range(n)]


def compute_storyboard_timestamps(
    duration_sec: float | None,
    count: int,
    *,
    sampling_mode: str = "auto",
    interval_sec: int = 30,
) -> list[float]:
    """Compute storyboard capture timestamps honoring interval_sec spacing or even distribution (F-48)."""
    n = max(1, int(count))
    mode = (sampling_mode or "auto").strip().lower()
    if mode == "interval_sec" and duration_sec is not None and duration_sec > 0:
        dur = float(duration_sec)
        step = max(1, min(3600, int(interval_sec or 30)))
        natural_n = 1 if dur <= step else max(1, min(120, int(math.floor(dur / step))))
        if n == natural_n:
            if dur <= step:
                return [round(dur / 2.0, 3)]
            safe_end = max(0.05, dur - 0.05)
            return [round(min(safe_end, (i + 1) * step), 3) for i in range(n)]
    return compute_evenly_spaced_timestamps(duration_sec, n)


def build_storyboard_plan(
    conn: sqlite3.Connection,
    media_id: int,
    duration_sec: float | None = None,
    *,
    sampling_mode: str | None = None,
    interval_sec: int | None = None,
    fixed_count: int | None = None,
) -> dict[str, Any]:
    """Return target count, timestamps & 512 KB byte budget for `media_id` (F-46 & F-48)."""
    row = conn.execute(
        "SELECT id, thumbnail_file, thumbnail_is_manual FROM media WHERE id = ?",
        (media_id,),
    ).fetchone()
    reserved_bytes = 0
    if row and row["thumbnail_is_manual"] and row["thumbnail_file"]:
        manual_path = config.THUMBNAILS_DIR / str(row["thumbnail_file"])
        if manual_path.is_file():
            reserved_bytes = manual_path.stat().st_size

    tcfg = get_thumbnail_config(conn)
    eff_mode = (
        sampling_mode.strip().lower()
        if sampling_mode and sampling_mode.strip().lower() in VALID_THUMBNAIL_SAMPLING_MODES
        else tcfg["thumbnail_sampling_mode"]
    )
    eff_interval = max(1, min(3600, int(interval_sec))) if interval_sec is not None else tcfg["thumbnail_interval_sec"]
    eff_fixed = max(1, min(60, int(fixed_count))) if fixed_count is not None else tcfg["thumbnail_fixed_count"]

    available_budget = max(32 * 1024, config.THUMBNAIL_MAX_BYTES_PER_FILE - reserved_bytes)
    target_count = compute_target_thumbnail_count(
        duration_sec,
        sampling_mode=eff_mode,
        interval_sec=eff_interval,
        fixed_count=eff_fixed,
    )
    timestamps = compute_storyboard_timestamps(
        duration_sec,
        target_count,
        sampling_mode=eff_mode,
        interval_sec=eff_interval,
    )
    return {
        "media_id": media_id,
        "duration_sec": duration_sec,
        "sampling_mode": eff_mode,
        "interval_sec": eff_interval,
        "fixed_count": eff_fixed,
        "target_count": target_count,
        "timestamps": timestamps,
        "budget_bytes": config.THUMBNAIL_MAX_BYTES_PER_FILE,
        "available_budget_bytes": available_budget,
        "reserved_manual_bytes": reserved_bytes,
    }


def load_storyboards_for_media_ids(
    conn: sqlite3.Connection, media_ids: list[int]
) -> dict[int, list[dict[str, Any]]]:
    """Batch-load storyboard thumbnail descriptors keyed by `media_id`."""
    if not media_ids:
        return {}
    clean_ids = sorted({int(m) for m in media_ids})
    rows: list[sqlite3.Row] = []
    for offset in range(0, len(clean_ids), 800):
        chunk_ids = clean_ids[offset: offset + 800]
        ph = ",".join("?" for _ in chunk_ids)
        rows.extend(
            conn.execute(
                f"""SELECT media_id, slot_index, thumbnail_file, frame_sec, width, height, size_bytes, created_at
                    FROM media_thumbnails
                    WHERE media_id IN ({ph})
                    ORDER BY media_id ASC, slot_index ASC""",
                chunk_ids,
            ).fetchall()
        )
    grouped: dict[int, list[dict[str, Any]]] = {}
    for r in rows:
        mid = int(r["media_id"])
        slot = int(r["slot_index"])
        tfile = str(r["thumbnail_file"] or "")
        if not tfile or not (config.THUMBNAILS_DIR / tfile).is_file():
            continue
        ver = str(r["created_at"] or "")
        grouped.setdefault(mid, []).append(
            {
                "slot_index": slot,
                "frame_sec": float(r["frame_sec"] or 0),
                "width": r["width"],
                "height": r["height"],
                "size_bytes": int(r["size_bytes"] or 0),
                "url": f"/thumbnails/{mid}/{slot}?v={quote(ver)}",
            }
        )
    return grouped


def _cleanup_stale_storyboard_files(media_id: int, keep_filenames: set[str]) -> None:
    if not config.THUMBNAILS_DIR.is_dir():
        return
    prefix = f"media_{media_id}_sb_"
    for entry in config.THUMBNAILS_DIR.iterdir():
        if entry.is_file() and entry.name.startswith(prefix) and entry.name not in keep_filenames:
            try:
                entry.unlink()
            except OSError:
                pass


def save_storyboard_frames(
    conn: sqlite3.Connection,
    media_id: int,
    frames: list[tuple[float, bytes]],
    *,
    duration_sec: float | None = None,
) -> dict[str, Any]:
    """Persist multi-thumbnail storyboard frames enforcing the strict 512 KB per-file cap (US-46.2).

    If the submitted frames exceed the per-file 512 KB (`524,288` bytes) limit:
      - When `duration_sec` is known and frames came from client capture, returns
        `{"ok": False, "code": "OVER_BUDGET", "recommended_count": ...}` so the
        caller can re-sample `recommended_count` evenly spaced frames across the
        full duration.
      - If `allow_subset_downspace` / fallback is needed (or count == 1), selects
        an evenly-spaced subset fitting strictly within 512 KB.
    """
    if not frames:
        raise ValueError("At least one storyboard frame is required.")

    media_row = conn.execute(
        "SELECT id, thumbnail_file, thumbnail_is_manual FROM media WHERE id = ? AND missing = 0",
        (media_id,),
    ).fetchone()
    if not media_row:
        raise LookupError("Media file was not found.")

    reserved_manual_bytes = 0
    if media_row["thumbnail_is_manual"] and media_row["thumbnail_file"]:
        mpath = config.THUMBNAILS_DIR / str(media_row["thumbnail_file"])
        if mpath.is_file():
            reserved_manual_bytes = mpath.stat().st_size

    budget_limit = max(32 * 1024, config.THUMBNAIL_MAX_BYTES_PER_FILE - reserved_manual_bytes)
    parsed_frames: list[tuple[float, bytes, str, int, int]] = []
    for f_sec, raw_b in frames:
        ext, w, h = parse_image_dimensions(raw_b)
        parsed_frames.append((round(float(f_sec), 3), raw_b, ext, w, h))

    total_bytes = sum(len(x[1]) for x in parsed_frames)
    if total_bytes > budget_limit and len(parsed_frames) > 1:
        avg_frame_bytes = max(1, total_bytes // len(parsed_frames))
        est_fit = max(1, min(len(parsed_frames) - 1, budget_limit // avg_frame_bytes))
        return {
            "ok": False,
            "code": "OVER_BUDGET",
            "media_id": media_id,
            "submitted_count": len(parsed_frames),
            "submitted_bytes": total_bytes,
            "budget_bytes": config.THUMBNAIL_MAX_BYTES_PER_FILE,
            "available_budget_bytes": budget_limit,
            "recommended_count": est_fit,
            "recommended_timestamps": compute_evenly_spaced_timestamps(duration_sec, est_fit),
        }

    # Even if a single frame exceeds budget_limit, verify single-frame ceiling
    if len(parsed_frames) == 1 and len(parsed_frames[0][1]) > config.THUMBNAIL_MAX_BYTES_PER_FILE:
        raise ValueError("Single thumbnail exceeds the 512 KB per-file storage limit; lower thumbnail width or quality.")

    config.THUMBNAILS_DIR.mkdir(parents=True, exist_ok=True)
    conn.execute("DELETE FROM media_thumbnails WHERE media_id = ?", (media_id,))
    created_at = utc_now()
    keep_names: set[str] = set()
    saved_items: list[dict[str, Any]] = []

    for idx, (f_sec, raw_b, ext, w, h) in enumerate(parsed_frames):
        fname = f"media_{media_id}_sb_{idx}{ext}"
        keep_names.add(fname)
        target = config.THUMBNAILS_DIR / fname
        tmp_t = config.THUMBNAILS_DIR / f".tmp_{fname}"
        tmp_t.write_bytes(raw_b)
        tmp_t.replace(target)
        sz = len(raw_b)
        conn.execute(
            """INSERT INTO media_thumbnails(
                   media_id, slot_index, thumbnail_file, frame_sec, width, height, size_bytes, created_at
               ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (media_id, idx, fname, f_sec, w, h, sz, created_at),
        )
        saved_items.append(
            {
                "slot_index": idx,
                "frame_sec": f_sec,
                "width": w,
                "height": h,
                "size_bytes": sz,
                "url": f"/thumbnails/{media_id}/{idx}?v={quote(created_at)}",
            }
        )

    _cleanup_stale_storyboard_files(media_id, keep_names)

    # Also update primary cover thumbnail to the middle storyboard frame unless locked by manual paused-frame override
    mid_idx = len(parsed_frames) // 2
    mid_sec, mid_bytes, _, _, _ = parsed_frames[mid_idx]
    primary_info: dict[str, Any]
    if not media_row["thumbnail_is_manual"]:
        primary_info = save_thumbnail_bytes(conn, media_id, mid_bytes, frame_sec=mid_sec, is_manual=False)
    else:
        refreshed_row = conn.execute("SELECT * FROM media WHERE id = ?", (media_id,)).fetchone()
        primary_info = format_thumbnail_fields(refreshed_row)

    total_used = sum(it["size_bytes"] for it in saved_items) + reserved_manual_bytes
    return {
        "ok": True,
        "media_id": media_id,
        "storyboard_count": len(saved_items),
        "storyboard_bytes": total_used,
        "storyboard_budget_bytes": config.THUMBNAIL_MAX_BYTES_PER_FILE,
        "storyboard_frames": saved_items,
        "thumbnail": primary_info,
    }


def try_ffmpeg_storyboard_thumbnails(conn: sqlite3.Connection, media_id: int) -> dict[str, Any] | None:
    """Extract duration-scaled multi-thumbnail storyboard via local ffmpeg under 512 KB cap (US-46.1 & US-46.2)."""
    ffmpeg_bin = shutil.which("ffmpeg")
    if not ffmpeg_bin:
        return None

    row = conn.execute(
        "SELECT path, root_path, media_type, thumbnail_file, thumbnail_is_manual "
        "FROM media WHERE id = ? AND missing = 0 AND recycled = 0",
        (media_id,),
    ).fetchone()
    if not row or row["media_type"] != "video":
        return None

    try:
        root = Path(row["root_path"]).resolve(strict=True)
        video_path = Path(row["path"]).resolve(strict=True)
        video_path.relative_to(root)
    except (OSError, ValueError):
        return None

    duration_sec: float | None = None
    ffprobe_bin = shutil.which("ffprobe")
    if ffprobe_bin:
        try:
            probe = subprocess.run(
                [
                    ffprobe_bin, "-v", "error",
                    "-show_entries", "format=duration",
                    "-of", "default=noprint_wrappers=1:nokey=1",
                    str(video_path),
                ],
                capture_output=True,
                text=True,
                timeout=8,
                check=False,
            )
            parsed = float(probe.stdout.strip())
            if parsed > 0:
                duration_sec = parsed
        except (OSError, ValueError, subprocess.SubprocessError):
            duration_sec = None

    plan = build_storyboard_plan(conn, media_id, duration_sec=duration_sec)
    tcfg = get_thumbnail_config(conn)
    target_w = tcfg["thumbnail_width_px"]
    qscale = _quality_to_ffmpeg_qscale(tcfg["thumbnail_quality"])
    budget_limit = plan["available_budget_bytes"]

    count = plan["target_count"]
    while count >= 1:
        timestamps = compute_storyboard_timestamps(
            duration_sec,
            count,
            sampling_mode=plan["sampling_mode"],
            interval_sec=plan["interval_sec"],
        )
        extracted: list[tuple[float, bytes]] = []
        failed = False
        for ts in timestamps:
            try:
                proc = subprocess.run(
                    [
                        ffmpeg_bin, "-hide_banner", "-loglevel", "error",
                        "-ss", str(ts),
                        "-i", str(video_path),
                        "-frames:v", "1",
                        "-vf", f"scale={target_w}:-1",
                        "-q:v", str(qscale),
                        "-f", "image2pipe",
                        "-vcodec", "mjpeg",
                        "pipe:1",
                    ],
                    capture_output=True,
                    timeout=12,
                    check=False,
                )
                if proc.returncode == 0 and proc.stdout.startswith(b"\xff\xd8"):
                    extracted.append((ts, proc.stdout))
                else:
                    failed = True
                    break
            except (OSError, subprocess.SubprocessError):
                failed = True
                break

        if failed or not extracted:
            return None

        total_sz = sum(len(b) for _, b in extracted)
        if total_sz <= budget_limit:
            return save_storyboard_frames(conn, media_id, extracted, duration_sec=duration_sec)

        # Over 512 KB budget: decrease count & re-space timestamps evenly across video duration!
        if count == 1:
            # Step up qscale compression for single frame if needed
            if qscale < 28:
                qscale = min(28, qscale + 6)
                continue
            return None
        avg_sz = max(1, total_sz // count)
        next_count = max(1, min(count - 1, budget_limit // avg_sz))
        count = next_count

    return None
