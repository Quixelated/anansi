"""Pure-stdlib 64-bit video perceptual fingerprinting, ffprobe/ffmpeg pipe & incremental indexer (F-54).

Implements:
  - Dual-path video technical metadata probing (`ffprobe` JSON stream prober +
    browser HTML5 `<video>` fallback saver) with `mtime_ns` cache validation (`US-54.1`).
  - Pure-Python standard-library 64-bit `dHash` (9x8 horizontal gradient) and
    `pHash` (separable 32x32 -> 8x8 2D DCT-II median hash) with automatic
    letterbox/pillarbox margin trimming and dark/solid-frame detection (`US-54.2`).
  - Multi-timestamp zero-temp-file `ffmpeg` rawvideo grayscale pipe (`pct` +
    `interval` samples) plus HTML5 `<video>`/`<canvas>` & `media_thumbnails`
    storyboard bootstrap support (`US-54.2`).
  - Thread-safe incremental background/client video fingerprint indexer queue
    with catalog scoping, pause/cancel, and `CS-08` `user_history` logging (`US-54.3`).
"""

from __future__ import annotations

import base64
import binascii
import json
import math
import re
import shutil
import sqlite3
import subprocess
import threading
import traceback
from pathlib import Path
from typing import Any

from . import config
from .catalogs import build_catalog_filter_sql
from .db import connect_db, db_session, get_setting, utc_now
from .scanner import local_storage_check
from .thumbnails import format_thumbnail_fields, load_storyboards_for_media_ids
from .users import record_user_event

# Windows console-suppression flag so background ffprobe/ffmpeg calls never flash a terminal window (CS-06).
_SUBPROCESS_FLAGS = getattr(subprocess, "CREATE_NO_WINDOW", 0)

# Precomputed 8x32 1D DCT-II cosine matrix for fast separable 32x32 -> 8x8 2D DCT in pure Python stdlib (CS-06).
_DCT_N = 32
_DCT_K = 8
_DCT_COS_8X32: list[list[float]] = [
    [
        math.cos(((2 * x + 1) * u * math.pi) / (2.0 * _DCT_N))
        for x in range(_DCT_N)
    ]
    for u in range(_DCT_K)
]

HEX64_RE = re.compile(r"^[0-9a-f]{16}$")

VIDEO_INDEX_LOCK = threading.Lock()
VIDEO_INDEX_STATE: dict[str, Any] = {
    "running": False,
    "cancel_requested": False,
    "mode": "idle",  # "idle" | "ffmpeg" | "client_canvas"
    "catalog_id": None,
    "username": "Quix",
    "total": 0,
    "processed": 0,
    "indexed": 0,
    "skipped_cached": 0,
    "failed": 0,
    "current_media_id": None,
    "current_filename": "",
    "started_at": None,
    "finished_at": None,
    "error": None,
}


def get_video_dedup_config(conn: sqlite3.Connection) -> dict[str, Any]:
    """Return persisted perceptual video deduplication settings from SQLite (T-57.1.1)."""
    raw_sim = get_setting(conn, "dup_video_min_similarity", "85").strip()
    try:
        min_sim = int(round(float(raw_sim)))
    except ValueError:
        min_sim = 85
    min_sim = max(70, min(99, min_sim))

    raw_cnt = get_setting(conn, "dup_video_sample_count", "8").strip()
    sample_cnt = int(raw_cnt) if raw_cnt.isdigit() else 8
    sample_cnt = max(4, min(24, sample_cnt))

    subclip_on = get_setting(conn, "dup_video_subclip_enabled", "true").strip().lower() != "false"
    raw_pref = get_setting(conn, "dup_video_keeper_pref", "quality_first").strip().lower()
    keeper_pref = "metadata_first" if raw_pref == "metadata_first" else "quality_first"

    return {
        "dup_video_min_similarity": min_sim,
        "dup_video_sample_count": sample_cnt,
        "dup_video_subclip_enabled": subclip_on,
        "dup_video_keeper_pref": keeper_pref,
    }


def detect_video_fingerprint_tools() -> dict[str, bool]:
    """Detect whether local `ffmpeg` and `ffprobe` binaries are available on PATH."""
    return {
        "ffmpeg": config.which_cached("ffmpeg"),
        "ffprobe": config.which_cached("ffprobe"),
    }


# ---------------------------------------------------------------------------
# Pure-Stdlib 64-Bit Perceptual Hashing (dHash + 32x32 -> 8x8 DCT pHash)
# ---------------------------------------------------------------------------


def _resample_subgrid(
    pixels: bytes | bytearray | list[int],
    src_w: int,
    src_h: int,
    x0: int,
    y0: int,
    crop_w: int,
    crop_h: int,
    dst_w: int,
    dst_h: int,
) -> list[list[float]]:
    """Bilinearly sample `(x0..x0+crop_w, y0..y0+crop_h)` from `pixels` into a `dst_h x dst_w` float grid."""
    out: list[list[float]] = []
    max_x = src_w - 1
    max_y = src_h - 1
    for dy in range(dst_h):
        sy = y0 + ((dy + 0.5) * crop_h / dst_h) - 0.5
        sy = 0.0 if sy < 0.0 else (float(max_y) if sy > max_y else sy)
        iy0 = int(sy)
        iy1 = min(max_y, iy0 + 1)
        wy = sy - iy0
        row_vals: list[float] = []
        base_y0 = iy0 * src_w
        base_y1 = iy1 * src_w
        for dx in range(dst_w):
            sx = x0 + ((dx + 0.5) * crop_w / dst_w) - 0.5
            sx = 0.0 if sx < 0.0 else (float(max_x) if sx > max_x else sx)
            ix0 = int(sx)
            ix1 = min(max_x, ix0 + 1)
            wx = sx - ix0
            p00 = pixels[base_y0 + ix0]
            p10 = pixels[base_y0 + ix1]
            p01 = pixels[base_y1 + ix0]
            p11 = pixels[base_y1 + ix1]
            top = p00 * (1.0 - wx) + p10 * wx
            bot = p01 * (1.0 - wx) + p11 * wx
            row_vals.append(top * (1.0 - wy) + bot * wy)
        out.append(row_vals)
    return out


def _detect_active_content_box(
    pixels: bytes | bytearray | list[int],
    width: int = 32,
    height: int = 32,
) -> tuple[int, int, int, int]:
    """Auto-trim uniform near-black letterbox/pillarbox bars while keeping >=50% active area (CS-06)."""
    if len(pixels) < width * height:
        raise ValueError(f"Expected {width * height} grayscale pixels, got {len(pixels)}.")

    def row_is_bar(r: int) -> bool:
        start = r * width
        seg = pixels[start: start + width]
        mean_v = sum(seg) / width
        if mean_v > 16.0:
            return False
        return (max(seg) - min(seg)) <= 14

    def col_is_bar(c: int) -> bool:
        seg = [pixels[r * width + c] for r in range(height)]
        mean_v = sum(seg) / height
        if mean_v > 16.0:
            return False
        return (max(seg) - min(seg)) <= 14

    max_trim_y = height // 4
    max_trim_x = width // 4

    top = 0
    while top < max_trim_y and row_is_bar(top):
        top += 1
    bottom = height
    while (height - bottom) < max_trim_y and bottom > top + (height // 2) and row_is_bar(bottom - 1):
        bottom -= 1

    left = 0
    while left < max_trim_x and col_is_bar(left):
        left += 1
    right = width
    while (width - right) < max_trim_x and right > left + (width // 2) and col_is_bar(right - 1):
        right -= 1

    return left, top, max(8, right - left), max(8, bottom - top)


def compute_luma_stats(
    gray_32x32: bytes | bytearray | list[int],
    width: int = 32,
    height: int = 32,
) -> tuple[float, float, bool]:
    """Compute `(luma_mean, luma_std, is_dark_or_blank)` on the active content region."""
    x0, y0, cw, ch = _detect_active_content_box(gray_32x32, width, height)
    vals: list[int] = []
    for r in range(y0, y0 + ch):
        row_off = r * width
        vals.extend(gray_32x32[row_off + x0: row_off + x0 + cw])
    n = len(vals) or 1
    mean_v = sum(vals) / n
    var_v = sum((v - mean_v) ** 2 for v in vals) / n
    std_v = math.sqrt(var_v)
    is_dark = (mean_v < 12.0) or (mean_v > 246.0) or (std_v < 4.5)
    return round(mean_v, 2), round(std_v, 2), bool(is_dark)


def compute_dhash_64(
    gray_pixels: bytes | bytearray | list[int],
    width: int = 32,
    height: int = 32,
) -> str:
    """Compute 64-bit horizontal gradient difference hash (`dHash`) as a 16-char hex string."""
    x0, y0, cw, ch = _detect_active_content_box(gray_pixels, width, height)
    grid_9x8 = _resample_subgrid(gray_pixels, width, height, x0, y0, cw, ch, 9, 8)
    bits = 0
    for r in range(8):
        row = grid_9x8[r]
        for c in range(8):
            bits = (bits << 1) | (1 if row[c] < row[c + 1] else 0)
    return f"{bits:016x}"


def compute_phash_64(
    gray_pixels: bytes | bytearray | list[int],
    width: int = 32,
    height: int = 32,
) -> str:
    """Compute 64-bit separable 32x32 -> 8x8 2D DCT perceptual hash (`pHash`) as a 16-char hex string."""
    x0, y0, cw, ch = _detect_active_content_box(gray_pixels, width, height)
    if x0 == 0 and y0 == 0 and cw == 32 and ch == 32 and width == 32 and height == 32:
        grid_32 = [
            [float(gray_pixels[r * 32 + c]) for c in range(32)]
            for r in range(32)
        ]
    else:
        grid_32 = _resample_subgrid(gray_pixels, width, height, x0, y0, cw, ch, 32, 32)

    # Step 1: 1D DCT along each of the 32 rows for frequencies v = 0..7 -> 32 x 8 intermediate matrix
    row_dct: list[list[float]] = []
    for r in range(32):
        src_row = grid_32[r]
        row_dct.append(
            [
                sum(src_row[c] * _DCT_COS_8X32[v][c] for c in range(32))
                for v in range(8)
            ]
        )

    # Step 2: 1D DCT along columns for frequencies u = 0..7 -> 8 x 8 low-frequency DCT block
    coeffs_64: list[float] = []
    for u in range(8):
        cos_u = _DCT_COS_8X32[u]
        for v in range(8):
            coeffs_64.append(sum(cos_u[r] * row_dct[r][v] for r in range(32)))

    # Snap sub-quantization noise on near-zero AC terms to 0.0 so 8-bit rounding /
    # recompression jitter never flips zero-energy frequencies around a 0.0 median.
    max_ac_abs = max((abs(c) for c in coeffs_64[1:]), default=0.0)
    noise_floor = max(8.0, max_ac_abs * 0.015)
    cleaned_coeffs = [
        coeffs_64[0],
        *(0.0 if abs(c) < noise_floor else round(c, 3) for c in coeffs_64[1:]),
    ]

    ac_sorted = sorted(cleaned_coeffs[1:])
    median_ac = ac_sorted[len(ac_sorted) // 2]

    bits = 0
    for idx, val in enumerate(cleaned_coeffs):
        if idx == 0:
            bit = 1 if val >= 0.0 else 0
        else:
            bit = 1 if val > median_ac else 0
        bits = (bits << 1) | bit
    return f"{bits:016x}"


def compute_frame_signature_from_gray32(gray_32x32: bytes | bytearray | list[int]) -> dict[str, Any]:
    """Compute `{dhash_hex, phash_hex, luma_mean, luma_std, is_dark}` from a 1,024-byte 32x32 luma frame."""
    if len(gray_32x32) != 1024:
        raise ValueError(f"Expected 1024 grayscale bytes (32x32), received {len(gray_32x32)}.")
    luma_mean, luma_std, is_dark = compute_luma_stats(gray_32x32, 32, 32)
    return {
        "dhash_hex": compute_dhash_64(gray_32x32, 32, 32),
        "phash_hex": compute_phash_64(gray_32x32, 32, 32),
        "luma_mean": luma_mean,
        "luma_std": luma_std,
        "is_dark": is_dark,
    }


def hamming_distance_64(hex_a: str, hex_b: str) -> int:
    """Return bit-level Hamming distance (0..64) between two 16-char hex 64-bit hashes."""
    return (int(hex_a, 16) ^ int(hex_b, 16)).bit_count()


def frame_similarity_pct(dhash_a: str, phash_a: str, dhash_b: str, phash_b: str) -> float:
    """Compute blended 0..100% visual frame similarity from 64-bit dHash and pHash pairs."""
    d_dist = hamming_distance_64(dhash_a, dhash_b)
    p_dist = hamming_distance_64(phash_a, phash_b)
    d_sim = 1.0 - (d_dist / 64.0)
    p_sim = 1.0 - (p_dist / 64.0)
    return round((0.48 * d_sim + 0.52 * p_sim) * 100.0, 2)


# ---------------------------------------------------------------------------
# Technical Video Metadata Probing (`ffprobe` + HTML5 `<video>` Fallback)
# ---------------------------------------------------------------------------


def _parse_rational_fps(rate_str: str) -> float | None:
    text = str(rate_str or "").strip()
    if not text or text in {"0/0", "0"}:
        return None
    if "/" in text:
        num_s, den_s = text.split("/", 1)
        try:
            num, den = float(num_s), float(den_s)
            if den > 0 and num > 0:
                val = num / den
                return round(val, 3) if 0.5 <= val <= 480.0 else None
        except ValueError:
            return None
    try:
        val = float(text)
        return round(val, 3) if 0.5 <= val <= 480.0 else None
    except ValueError:
        return None


def _resolve_contained_video_path(row: sqlite3.Row) -> tuple[Path, int] | None:
    """Validate that `row['path']` exists inside `row['root_path']` on local storage."""
    try:
        root = Path(str(row["root_path"])).resolve(strict=True)
        vpath = Path(str(row["path"])).resolve(strict=True)
        vpath.relative_to(root)
    except (OSError, ValueError):
        return None
    if not vpath.is_file() or vpath.is_symlink():
        return None
    if local_storage_check(root) is not None:
        return None
    try:
        st = vpath.stat()
    except OSError:
        return None
    return vpath, int(st.st_mtime_ns)


def probe_video_metadata_ffprobe(conn: sqlite3.Connection, media_id: int) -> dict[str, Any] | None:
    """Extract technical video specs via local `ffprobe` JSON output with `mtime_ns` caching (T-54.1.2)."""
    row = conn.execute(
        "SELECT * FROM media WHERE id = ? AND missing = 0 AND recycled = 0 AND media_type = 'video'",
        (media_id,),
    ).fetchone()
    if not row:
        return None

    resolved = _resolve_contained_video_path(row)
    if not resolved:
        return None
    vpath, disk_mtime_ns = resolved

    if (
        row["video_sig_mtime_ns"] == disk_mtime_ns
        and row["duration_sec"] is not None
        and row["video_width"] is not None
        and row["video_height"] is not None
    ):
        return {
            "duration_sec": float(row["duration_sec"]),
            "video_width": int(row["video_width"]),
            "video_height": int(row["video_height"]),
            "video_fps": row["video_fps"],
            "video_bitrate_kbps": row["video_bitrate_kbps"],
            "video_codec": row["video_codec"] or "",
            "audio_codec": row["audio_codec"] or "",
        }

    ffprobe_bin = shutil.which("ffprobe")
    if not ffprobe_bin:
        return None

    try:
        proc = subprocess.run(
            [
                ffprobe_bin,
                "-v", "error",
                "-print_format", "json",
                "-show_format",
                "-show_streams",
                str(vpath),
            ],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
            creationflags=_SUBPROCESS_FLAGS,
        )
        if proc.returncode != 0 or not proc.stdout.strip():
            return None
        payload = json.loads(proc.stdout)
    except (OSError, ValueError, subprocess.SubprocessError):
        return None

    streams = payload.get("streams") if isinstance(payload.get("streams"), list) else []
    fmt = payload.get("format") if isinstance(payload.get("format"), dict) else {}

    v_stream = next((s for s in streams if isinstance(s, dict) and s.get("codec_type") == "video"), None)
    a_stream = next((s for s in streams if isinstance(s, dict) and s.get("codec_type") == "audio"), None)

    dur_val: float | None = None
    for cand_dur in (
        fmt.get("duration"),
        v_stream.get("duration") if v_stream else None,
    ):
        if cand_dur is not None:
            try:
                d = float(cand_dur)
                if d > 0:
                    dur_val = round(d, 3)
                    break
            except (TypeError, ValueError):
                pass

    width_val = int(v_stream["width"]) if v_stream and str(v_stream.get("width", "")).isdigit() else None
    height_val = int(v_stream["height"]) if v_stream and str(v_stream.get("height", "")).isdigit() else None
    fps_val = None
    if v_stream:
        fps_val = _parse_rational_fps(v_stream.get("avg_frame_rate")) or _parse_rational_fps(v_stream.get("r_frame_rate"))

    bitrate_kbps: int | None = None
    for cand_br in (
        fmt.get("bit_rate"),
        v_stream.get("bit_rate") if v_stream else None,
    ):
        if cand_br is not None and str(cand_br).isdigit():
            br = int(cand_br)
            if br > 0:
                bitrate_kbps = max(1, int(round(br / 1000.0)))
                break

    v_codec = str(v_stream.get("codec_name") or "").strip().lower()[:32] if v_stream else ""
    a_codec = str(a_stream.get("codec_name") or "").strip().lower()[:32] if a_stream else ""

    conn.execute(
        """UPDATE media
           SET duration_sec = COALESCE(?, duration_sec),
               video_width = COALESCE(?, video_width),
               video_height = COALESCE(?, video_height),
               video_fps = COALESCE(?, video_fps),
               video_bitrate_kbps = COALESCE(?, video_bitrate_kbps),
               video_codec = CASE WHEN ? != '' THEN ? ELSE video_codec END,
               audio_codec = CASE WHEN ? != '' THEN ? ELSE audio_codec END
           WHERE id = ?""",
        (
            dur_val,
            width_val,
            height_val,
            fps_val,
            bitrate_kbps,
            v_codec,
            v_codec,
            a_codec,
            a_codec,
            media_id,
        ),
    )
    return {
        "duration_sec": dur_val,
        "video_width": width_val,
        "video_height": height_val,
        "video_fps": fps_val,
        "video_bitrate_kbps": bitrate_kbps,
        "video_codec": v_codec,
        "audio_codec": a_codec,
    }


def save_browser_video_probe(
    conn: sqlite3.Connection,
    media_id: int,
    *,
    duration_sec: float | None,
    video_width: int | None,
    video_height: int | None,
) -> dict[str, Any]:
    """Persist HTML5 `<video>` loadedmetadata dimensions & duration when `ffprobe` is unavailable (T-54.1.3)."""
    row = conn.execute(
        "SELECT id, media_type, size_bytes, duration_sec, video_width, video_height, video_bitrate_kbps "
        "FROM media WHERE id = ? AND missing = 0 AND recycled = 0",
        (media_id,),
    ).fetchone()
    if not row:
        raise LookupError("Active video file was not found.")
    if row["media_type"] != "video":
        raise ValueError("Technical video probe applies only to video media items.")

    clean_dur: float | None = None
    if duration_sec is not None:
        d = float(duration_sec)
        if not (0.01 <= d <= 864_000.0):
            raise ValueError("duration_sec must be between 0.01 and 864000 seconds.")
        clean_dur = round(d, 3)

    clean_w: int | None = None
    if video_width is not None:
        w = int(video_width)
        if not (16 <= w <= 16384):
            raise ValueError("video_width must be between 16 and 16384 pixels.")
        clean_w = w

    clean_h: int | None = None
    if video_height is not None:
        h = int(video_height)
        if not (16 <= h <= 16384):
            raise ValueError("video_height must be between 16 and 16384 pixels.")
        clean_h = h

    # Estimate overall bitrate from file size & duration if ffprobe has not populated it
    est_kbps: int | None = None
    eff_dur = clean_dur or (float(row["duration_sec"]) if row["duration_sec"] else None)
    if row["video_bitrate_kbps"] is None and eff_dur and eff_dur > 0.2 and int(row["size_bytes"] or 0) > 0:
        est_kbps = max(1, int(round((int(row["size_bytes"]) * 8.0) / (eff_dur * 1000.0))))

    conn.execute(
        """UPDATE media
           SET duration_sec = COALESCE(?, duration_sec),
               video_width = COALESCE(?, video_width),
               video_height = COALESCE(?, video_height),
               video_bitrate_kbps = COALESCE(video_bitrate_kbps, ?)
           WHERE id = ?""",
        (clean_dur, clean_w, clean_h, est_kbps, media_id),
    )
    updated = conn.execute(
        "SELECT duration_sec, video_width, video_height, video_fps, video_bitrate_kbps, video_codec, audio_codec "
        "FROM media WHERE id = ?",
        (media_id,),
    ).fetchone()
    return {"ok": True, "media_id": media_id, **dict(updated)}


# ---------------------------------------------------------------------------
# Multi-Timestamp Keyframe Sampling Plan, `ffmpeg` Pipe & Client Saver
# ---------------------------------------------------------------------------


def plan_video_sample_timestamps(
    duration_sec: float | None,
    *,
    pct_count: int = 8,
    interval_sec: float = 10.0,
    max_intervals: int = 48,
) -> dict[str, list[float]]:
    """Compute normalized interior percentage timestamps (`pct`) + fixed-interval sub-clip timestamps (`interval`)."""
    n_pct = max(4, min(24, int(pct_count)))
    if duration_sec is None or duration_sec <= 0.4:
        return {"pct": [0.0], "interval": []}

    dur = float(duration_sec)
    # Sample interior 8% .. 92% of the video to avoid pure-black title/end slates
    pct_stamps: list[float] = []
    for i in range(n_pct):
        frac = 0.08 + (0.84 * i / max(1, n_pct - 1)) if n_pct > 1 else 0.5
        ts = round(min(max(0.0, dur * frac), max(0.0, dur - 0.05)), 3)
        pct_stamps.append(ts)

    # Fixed-interval samples for sliding-window sub-clip alignment (F-55: US-55.2)
    step = max(2.0, float(interval_sec))
    if dur / step > max_intervals:
        step = dur / float(max_intervals)

    interval_stamps: list[float] = []
    cursor = step * 0.5
    while cursor < max(0.05, dur - 0.05) and len(interval_stamps) < max_intervals:
        interval_stamps.append(round(cursor, 3))
        cursor += step

    return {"pct": pct_stamps, "interval": interval_stamps}


def is_video_signature_fresh(conn: sqlite3.Connection, media_id: int, mtime_ns: int) -> bool:
    """Return True if `media_id` already has cached signatures matching `mtime_ns`."""
    mrow = conn.execute(
        "SELECT video_sig_mtime_ns FROM media WHERE id = ?",
        (media_id,),
    ).fetchone()
    if not mrow or mrow["video_sig_mtime_ns"] != mtime_ns:
        return False
    srow = conn.execute(
        "SELECT COUNT(*) AS cnt FROM media_video_signatures WHERE media_id = ?",
        (media_id,),
    ).fetchone()
    return bool(srow and int(srow["cnt"]) > 0)


def fingerprint_video_via_ffmpeg(
    conn: sqlite3.Connection,
    media_id: int,
    *,
    pct_count: int | None = None,
    interval_sec: float = 10.0,
    force: bool = False,
) -> dict[str, Any] | None:
    """Extract 32x32 rawvideo grayscale buffers via local `ffmpeg` pipe and store 64-bit hashes (T-54.2.2)."""
    ffmpeg_bin = shutil.which("ffmpeg")
    if not ffmpeg_bin:
        return None

    row = conn.execute(
        "SELECT * FROM media WHERE id = ? AND missing = 0 AND recycled = 0 AND media_type = 'video'",
        (media_id,),
    ).fetchone()
    if not row:
        return None

    resolved = _resolve_contained_video_path(row)
    if not resolved:
        return None
    vpath, disk_mtime_ns = resolved

    if not force and is_video_signature_fresh(conn, media_id, disk_mtime_ns):
        existing_cnt = int(
            conn.execute(
                "SELECT COUNT(*) AS cnt FROM media_video_signatures WHERE media_id = ?",
                (media_id,),
            ).fetchone()["cnt"]
        )
        return {"ok": True, "media_id": media_id, "cached": True, "signature_count": existing_cnt}

    probed = probe_video_metadata_ffprobe(conn, media_id)
    dur_sec = (
        probed["duration_sec"]
        if probed and probed.get("duration_sec")
        else (float(row["duration_sec"]) if row["duration_sec"] else None)
    )
    eff_pct = pct_count if pct_count is not None else get_video_dedup_config(conn)["dup_video_sample_count"]
    plan = plan_video_sample_timestamps(dur_sec, pct_count=eff_pct, interval_sec=interval_sec)

    # Deduplicate ffmpeg calls when pct and interval timestamps coincide within 50ms
    extracted_cache: list[tuple[float, bytes]] = []

    def fetch_gray32_at(ts: float) -> bytes | None:
        for prev_ts, prev_buf in extracted_cache:
            if abs(prev_ts - ts) <= 0.05:
                return prev_buf
        try:
            proc = subprocess.run(
                [
                    ffmpeg_bin,
                    "-hide_banner",
                    "-loglevel", "error",
                    "-ss", f"{ts:.3f}",
                    "-i", str(vpath),
                    "-frames:v", "1",
                    "-vf", "scale=32:32:flags=bilinear",
                    "-pix_fmt", "gray",
                    "-f", "rawvideo",
                    "pipe:1",
                ],
                capture_output=True,
                timeout=12,
                check=False,
                creationflags=_SUBPROCESS_FLAGS,
            )
            if proc.returncode == 0 and len(proc.stdout) >= 1024:
                buf = proc.stdout[:1024]
                extracted_cache.append((ts, buf))
                return buf
        except (OSError, subprocess.SubprocessError):
            return None
        return None

    rows_to_insert: list[tuple[int, str, int, float, str, str, float, float, int, str]] = []
    now = utc_now()

    for kind in ("pct", "interval"):
        for slot_idx, ts in enumerate(plan[kind]):
            buf = fetch_gray32_at(ts)
            if buf is None:
                continue
            sig = compute_frame_signature_from_gray32(buf)
            rows_to_insert.append(
                (
                    media_id,
                    kind,
                    slot_idx,
                    ts,
                    sig["dhash_hex"],
                    sig["phash_hex"],
                    sig["luma_mean"],
                    sig["luma_std"],
                    1 if sig["is_dark"] else 0,
                    now,
                )
            )

    if not rows_to_insert:
        return None

    conn.execute("DELETE FROM media_video_signatures WHERE media_id = ?", (media_id,))
    conn.executemany(
        """INSERT INTO media_video_signatures(
               media_id, sample_kind, slot_index, frame_sec,
               dhash_hex, phash_hex, luma_mean, luma_std, is_dark, created_at
           ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        rows_to_insert,
    )
    conn.execute(
        "UPDATE media SET video_sig_mtime_ns = ?, mtime_ns = ? WHERE id = ?",
        (disk_mtime_ns, disk_mtime_ns, media_id),
    )
    return {
        "ok": True,
        "media_id": media_id,
        "cached": False,
        "signature_count": len(rows_to_insert),
    }


def build_client_signature_plan(
    conn: sqlite3.Connection,
    media_id: int,
    duration_sec: float | None = None,
    pct_count: int | None = None,
    interval_sec: float = 10.0,
) -> dict[str, Any]:
    """Return planned sample timestamps + existing storyboard JPEG URLs for browser `<canvas>` extraction (T-54.2.3)."""
    row = conn.execute(
        "SELECT * FROM media WHERE id = ? AND missing = 0 AND recycled = 0 AND media_type = 'video'",
        (media_id,),
    ).fetchone()
    if not row:
        raise LookupError("Active video file was not found.")

    eff_dur = duration_sec if (duration_sec is not None and duration_sec > 0) else (
        float(row["duration_sec"]) if row["duration_sec"] else None
    )
    eff_pct = pct_count if pct_count is not None else get_video_dedup_config(conn)["dup_video_sample_count"]
    stamps = plan_video_sample_timestamps(eff_dur, pct_count=eff_pct, interval_sec=interval_sec)
    sb_frames = load_storyboards_for_media_ids(conn, [media_id]).get(media_id, [])
    thumb_info = format_thumbnail_fields(row)

    fallback_urls: list[dict[str, Any]] = [
        {"slot_index": idx, "frame_sec": float(fr.get("frame_sec") or 0), "url": fr["url"]}
        for idx, fr in enumerate(sb_frames)
        if fr.get("url")
    ]
    if not fallback_urls and thumb_info.get("has_thumbnail") and thumb_info.get("thumbnail_url"):
        fallback_urls.append(
            {
                "slot_index": 0,
                "frame_sec": float(thumb_info.get("thumbnail_frame_sec") or 0),
                "url": thumb_info["thumbnail_url"],
            }
        )

    return {
        "media_id": media_id,
        "duration_sec": eff_dur,
        "pct_timestamps": stamps["pct"],
        "interval_timestamps": stamps["interval"],
        "storyboard_fallbacks": fallback_urls,
    }


def save_client_video_signatures(
    conn: sqlite3.Connection,
    media_id: int,
    samples: list[dict[str, Any]],
    *,
    duration_sec: float | None = None,
    video_width: int | None = None,
    video_height: int | None = None,
) -> dict[str, Any]:
    """Persist client `<video>`/`<canvas>` or storyboard-bootstrapped 32x32 grayscale samples (T-54.2.3)."""
    row = conn.execute(
        "SELECT * FROM media WHERE id = ? AND missing = 0 AND recycled = 0 AND media_type = 'video'",
        (media_id,),
    ).fetchone()
    if not row:
        raise LookupError("Active video file was not found.")
    if not isinstance(samples, list) or not samples:
        raise ValueError("Provide a non-empty samples array.")

    if duration_sec is not None or video_width is not None or video_height is not None:
        save_browser_video_probe(
            conn,
            media_id,
            duration_sec=duration_sec,
            video_width=video_width,
            video_height=video_height,
        )

    resolved = _resolve_contained_video_path(row)
    sig_mtime_ns = resolved[1] if resolved else int(row["mtime_ns"])

    now = utc_now()
    rows_to_insert: list[tuple[int, str, int, float, str, str, float, float, int, str]] = []
    seen_keys: set[tuple[str, int]] = set()

    for entry in samples[:96]:
        if not isinstance(entry, dict):
            continue
        kind = str(entry.get("sample_kind") or "pct").strip().lower()
        if kind not in {"pct", "interval", "storyboard"}:
            kind = "pct"
        slot_idx = int(entry.get("slot_index", 0) or 0)
        if slot_idx < 0 or (kind, slot_idx) in seen_keys:
            continue
        frame_sec = max(0.0, round(float(entry.get("frame_sec", 0.0) or 0.0), 3))

        gray_b64 = entry.get("gray_b64")
        if isinstance(gray_b64, str) and gray_b64.strip():
            try:
                raw_gray = base64.b64decode(gray_b64.strip(), validate=True)
            except (ValueError, binascii.Error) as exc:
                raise ValueError(f"Invalid base64 grayscale sample buffer: {exc}") from exc
            sig = compute_frame_signature_from_gray32(raw_gray)
            dhash_hex = sig["dhash_hex"]
            phash_hex = sig["phash_hex"]
            luma_mean = sig["luma_mean"]
            luma_std = sig["luma_std"]
            is_dark = 1 if sig["is_dark"] else 0
        else:
            dhash_hex = str(entry.get("dhash_hex") or "").strip().lower()
            phash_hex = str(entry.get("phash_hex") or "").strip().lower()
            if not (HEX64_RE.fullmatch(dhash_hex) and HEX64_RE.fullmatch(phash_hex)):
                raise ValueError("Each sample must supply gray_b64 (1024 bytes) or valid 16-char hex dhash_hex & phash_hex.")
            luma_mean = round(float(entry.get("luma_mean", 128.0) or 128.0), 2)
            luma_std = round(float(entry.get("luma_std", 32.0) or 32.0), 2)
            is_dark = 1 if bool(entry.get("is_dark", False)) else 0

        seen_keys.add((kind, slot_idx))
        rows_to_insert.append(
            (media_id, kind, slot_idx, frame_sec, dhash_hex, phash_hex, luma_mean, luma_std, is_dark, now)
        )

    if not rows_to_insert:
        raise ValueError("No valid video signature samples were provided.")

    conn.execute("DELETE FROM media_video_signatures WHERE media_id = ?", (media_id,))
    conn.executemany(
        """INSERT INTO media_video_signatures(
               media_id, sample_kind, slot_index, frame_sec,
               dhash_hex, phash_hex, luma_mean, luma_std, is_dark, created_at
           ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        rows_to_insert,
    )
    conn.execute(
        "UPDATE media SET video_sig_mtime_ns = ?, mtime_ns = ? WHERE id = ?",
        (sig_mtime_ns, sig_mtime_ns, media_id),
    )
    return {
        "ok": True,
        "media_id": media_id,
        "signature_count": len(rows_to_insert),
    }


# ---------------------------------------------------------------------------
# Incremental Video Fingerprint Indexer Queue & CS-08 Audit Logging (US-54.3)
# ---------------------------------------------------------------------------


def get_video_index_status(
    conn: sqlite3.Connection,
    *,
    catalog_id: int | None = None,
    include_candidates: bool = False,
    candidate_limit: int | None = 500,
) -> dict[str, Any]:
    """Summarize indexed vs. unindexed/stale active videos and live worker progress (T-54.3.1)."""
    cat_sql, cat_args = build_catalog_filter_sql(catalog_id, table_alias="m")
    rows = conn.execute(
        f"""SELECT m.id, m.filename, m.display_name, m.mtime_ns, m.video_sig_mtime_ns,
                   m.duration_sec, m.thumbnail_file, m.thumbnail_frame_sec,
                   m.thumbnail_is_manual, m.thumbnail_width, m.thumbnail_height,
                   m.thumbnail_updated_at,
                   EXISTS(SELECT 1 FROM media_video_signatures s WHERE s.media_id = m.id) AS has_sigs
            FROM media m
            WHERE m.missing = 0 AND m.recycled = 0 AND m.media_type = 'video'{cat_sql}
            ORDER BY m.id ASC""",
        cat_args,
    ).fetchall()

    total_videos = len(rows)
    indexed_videos = 0
    unindexed_rows: list[sqlite3.Row] = []

    for r in rows:
        is_fresh = bool(r["has_sigs"]) and (r["video_sig_mtime_ns"] == r["mtime_ns"])
        if is_fresh:
            indexed_videos += 1
        else:
            unindexed_rows.append(r)

    candidates: list[dict[str, Any]] = []
    if include_candidates and unindexed_rows:
        selected_rows = unindexed_rows if candidate_limit is None else unindexed_rows[: max(1, int(candidate_limit))]
        cand_ids = [int(r["id"]) for r in selected_rows]
        sb_map = load_storyboards_for_media_ids(conn, cand_ids)
        for r in selected_rows:
            mid = int(r["id"])
            tinfo = format_thumbnail_fields(r)
            sb_list = sb_map.get(mid, [])
            candidates.append(
                {
                    "id": mid,
                    "filename": r["filename"],
                    "display_name": r["display_name"] or r["filename"],
                    "duration_sec": r["duration_sec"],
                    "has_thumbnail": tinfo["has_thumbnail"],
                    "thumbnail_url": tinfo["thumbnail_url"],
                    "storyboard_frames": sb_list,
                }
            )

    tools = detect_video_fingerprint_tools()
    with VIDEO_INDEX_LOCK:
        worker_snap = dict(VIDEO_INDEX_STATE)

    return {
        "total_videos": total_videos,
        "indexed_videos": indexed_videos,
        "unindexed_videos": len(unindexed_rows),
        "tools": tools,
        "engine_mode": "ffmpeg" if tools["ffmpeg"] else "client_canvas",
        "worker": worker_snap,
        "candidates": candidates,
    }


def _ffmpeg_index_worker(
    candidate_items: list[tuple[int, str]],
    catalog_id: int | None,
    username: str,
) -> None:
    """Background daemon indexing unindexed/stale videos via local `ffmpeg` pipe."""
    indexed = 0
    failed = 0
    processed = 0
    canceled = False
    err_msg: str | None = None

    try:
        for mid, label in candidate_items:
            with VIDEO_INDEX_LOCK:
                if VIDEO_INDEX_STATE["cancel_requested"]:
                    canceled = True
                    break
                VIDEO_INDEX_STATE["current_media_id"] = mid
                VIDEO_INDEX_STATE["current_filename"] = label

            conn = connect_db()
            try:
                res = fingerprint_video_via_ffmpeg(conn, mid)
                if res and res.get("ok"):
                    indexed += 1
                    conn.commit()
                else:
                    failed += 1
                    conn.rollback()
            except Exception:
                failed += 1
                conn.rollback()
            finally:
                conn.close()

            processed += 1
            with VIDEO_INDEX_LOCK:
                VIDEO_INDEX_STATE["processed"] = processed
                VIDEO_INDEX_STATE["indexed"] = indexed
                VIDEO_INDEX_STATE["failed"] = failed

        if indexed > 0 or canceled:
            with db_session() as conn:
                status_word = "Paused/canceled" if canceled else "Completed"
                record_user_event(
                    conn,
                    action_type="video_fingerprints_indexed",
                    category="system",
                    quantity=max(1, indexed),
                    summary=(
                        f"{status_word} local ffmpeg video fingerprinting: "
                        f"{indexed} of {len(candidate_items)} video(s) indexed"
                    ),
                    payload={
                        "engine": "ffmpeg",
                        "catalog_id": catalog_id,
                        "indexed": indexed,
                        "processed": processed,
                        "total_candidates": len(candidate_items),
                        "failed": failed,
                        "canceled": canceled,
                    },
                    username_override=username,
                )
    except Exception as exc:
        err_msg = f"{type(exc).__name__}: {exc}"
        traceback.print_exc()
    finally:
        with VIDEO_INDEX_LOCK:
            VIDEO_INDEX_STATE.update(
                {
                    "running": False,
                    "cancel_requested": False,
                    "processed": processed,
                    "indexed": indexed,
                    "failed": failed,
                    "current_media_id": None,
                    "current_filename": "",
                    "finished_at": utc_now(),
                    "error": err_msg,
                }
            )


def start_video_fingerprint_indexing(
    conn: sqlite3.Connection,
    *,
    catalog_id: int | None = None,
    username: str = "Quix",
) -> dict[str, Any]:
    """Start background `ffmpeg` video fingerprinting or return `client_canvas` work queue (T-54.3.1)."""
    with VIDEO_INDEX_LOCK:
        if VIDEO_INDEX_STATE["running"]:
            return {
                "started": False,
                "already_running": True,
                "message": "Video fingerprint indexing is already running.",
                **get_video_index_status(conn, catalog_id=catalog_id, include_candidates=False),
            }

    tools_probe = detect_video_fingerprint_tools()
    batch_lim = None if tools_probe["ffmpeg"] else 250
    status_info = get_video_index_status(
        conn,
        catalog_id=catalog_id,
        include_candidates=True,
        candidate_limit=batch_lim,
    )
    cands = status_info["candidates"]
    if not cands:
        return {
            "started": False,
            "mode": status_info["engine_mode"],
            "message": "All active videos already have up-to-date perceptual fingerprints.",
            **status_info,
        }

    if status_info["tools"]["ffmpeg"]:
        pairs = [(int(c["id"]), str(c["display_name"] or c["filename"])) for c in cands]
        with VIDEO_INDEX_LOCK:
            VIDEO_INDEX_STATE.update(
                {
                    "running": True,
                    "cancel_requested": False,
                    "mode": "ffmpeg",
                    "catalog_id": catalog_id,
                    "username": username,
                    "total": len(pairs),
                    "processed": 0,
                    "indexed": 0,
                    "skipped_cached": status_info["indexed_videos"],
                    "failed": 0,
                    "current_media_id": pairs[0][0],
                    "current_filename": pairs[0][1],
                    "started_at": utc_now(),
                    "finished_at": None,
                    "error": None,
                }
            )
        t = threading.Thread(
            target=_ffmpeg_index_worker,
            args=(pairs, catalog_id, username),
            daemon=True,
        )
        t.start()
        return {
            "started": True,
            "mode": "ffmpeg",
            "message": f"Indexing {len(pairs)} video(s) in background via local ffmpeg…",
            **get_video_index_status(conn, catalog_id=catalog_id, include_candidates=False),
        }

    # No local ffmpeg on PATH: return client_canvas queue so the browser indexes via HTML5 <video>/<canvas>!
    return {
        "started": True,
        "mode": "client_canvas",
        "message": f"Indexing {len(cands)} video(s) locally via HTML5 <video>/<canvas>…",
        **status_info,
    }


def cancel_video_fingerprint_indexing() -> dict[str, Any]:
    """Signal a running background `ffmpeg` video fingerprint indexer thread to stop cleanly."""
    with VIDEO_INDEX_LOCK:
        was_running = bool(VIDEO_INDEX_STATE["running"])
        if was_running:
            VIDEO_INDEX_STATE["cancel_requested"] = True
        snap = dict(VIDEO_INDEX_STATE)
    return {"ok": True, "was_running": was_running, "worker": snap}


def record_client_video_index_completion(
    conn: sqlite3.Connection,
    *,
    indexed_count: int,
    total_count: int,
    failed_count: int = 0,
    canceled: bool = False,
) -> dict[str, Any]:
    """Record a `CS-08` `video_fingerprints_indexed` event after browser `<canvas>` batch indexing (T-54.3.2)."""
    status_word = "Paused/canceled" if canceled else "Completed"
    ev_id = record_user_event(
        conn,
        action_type="video_fingerprints_indexed",
        category="system",
        quantity=max(1, int(indexed_count)),
        summary=(
            f"{status_word} browser HTML5 <canvas> video fingerprinting: "
            f"{int(indexed_count)} of {int(total_count)} video(s) indexed"
        ),
        payload={
            "engine": "client_canvas",
            "indexed": int(indexed_count),
            "total_candidates": int(total_count),
            "failed": int(failed_count),
            "canceled": bool(canceled),
        },
    )
    return {"ok": True, "event_id": ev_id}


def clear_video_fingerprint_cache(conn: sqlite3.Connection) -> dict[str, Any]:
    """Clear cached perceptual frame signatures so videos can be cleanly re-fingerprinted (T-57.1.2)."""
    with VIDEO_INDEX_LOCK:
        if VIDEO_INDEX_STATE["running"]:
            raise ValueError("Stop the running video fingerprint indexer before clearing the cache.")
    sig_row = conn.execute("SELECT COUNT(*) AS cnt FROM media_video_signatures").fetchone()
    removed_sigs = int(sig_row["cnt"] or 0)
    vid_row = conn.execute(
        "SELECT COUNT(*) AS cnt FROM media WHERE video_sig_mtime_ns IS NOT NULL"
    ).fetchone()
    reset_videos = int(vid_row["cnt"] or 0)

    conn.execute("DELETE FROM media_video_signatures")
    conn.execute("UPDATE media SET video_sig_mtime_ns = NULL WHERE video_sig_mtime_ns IS NOT NULL")

    record_user_event(
        conn,
        action_type="video_fingerprint_cache_cleared",
        category="system",
        quantity=max(1, reset_videos),
        summary=f"Cleared video perceptual fingerprint cache ({removed_sigs} frame hash(es) across {reset_videos} video(s))",
        payload={"removed_signatures": removed_sigs, "reset_videos": reset_videos},
    )
    return {
        "ok": True,
        "removed_signatures": removed_sigs,
        "reset_videos": reset_videos,
    }
