"""Hybrid 100% local face detection, 112x112 crop cache & 128-D embedding indexer (Feature F-59).

Implements a 3-tier strictly offline architecture on 127.0.0.1 (`CS-01`, `CS-02`, `CS-05`):
  - Tier 1 (`tier1_onnx`): Local OpenCV `FaceDetectorYN` (YuNet) + `FaceRecognizerSF`
    (SFace / MobileFaceNet) when `.onnx` weights are present in `data/models/`.
  - Tier 2 (`tier2_opencv`): Out-of-the-box local OpenCV frontal + profile cascade
    detection, eye-landmark upright rotation alignment, CLAHE illumination normalization,
    and a 128-D multi-subspace facial geometry/gradient unit descriptor (zero downloads).
  - Tier 3 (`tier3_browser_canvas`): Zero-`pip` browser HTML5 `<canvas>` / `FaceDetector`
    fallback posting `112x112` crops + `128-D` embeddings to SQLite.

Supports both photos and video keyframes (reusing `media_thumbnails` storyboards +
interior keyframes with intra-video duplicate shot suppression) and runs incrementally
in a thread-safe background queue with Pause/Cancel and `CS-08` `user_history` logging.
"""

from __future__ import annotations

import base64
import binascii
import math
import os
import shutil
import sqlite3
import struct
import subprocess
import threading
import traceback
import uuid
from pathlib import Path
from typing import Any
from urllib.parse import quote

from . import config
from .catalogs import build_catalog_filter_sql
from .db import connect_db, db_session, get_setting, utc_now
from .scanner import local_storage_check
from .thumbnails import format_thumbnail_fields, load_storyboards_for_media_ids
from .users import record_user_event

import importlib.util

cv2: Any = None
np: Any = None
_CV2_SPEC_AVAILABLE = (
    importlib.util.find_spec("cv2") is not None
    and importlib.util.find_spec("numpy") is not None
)
_HAS_CV2: bool = _CV2_SPEC_AVAILABLE
_CV2_LOADED: bool = False
_CV2_LOAD_LOCK = threading.Lock()


def _ensure_cv2_loaded() -> bool:
    """Lazy-import `cv2` and `numpy` on first face-engine operation so server launch is instant (B-009)."""
    global cv2, np, _HAS_CV2, _CV2_LOADED
    if _CV2_LOADED:
        return _HAS_CV2
    if not _CV2_SPEC_AVAILABLE:
        _HAS_CV2 = False
        _CV2_LOADED = True
        return False
    with _CV2_LOAD_LOCK:
        if _CV2_LOADED:
            return _HAS_CV2
        try:
            import cv2 as _cv2_mod  # type: ignore
            import numpy as _np_mod  # type: ignore
            cv2 = _cv2_mod
            np = _np_mod
            _HAS_CV2 = True
        except ImportError:
            cv2 = None
            np = None
            _HAS_CV2 = False
        _CV2_LOADED = True
        return _HAS_CV2

_SUBPROCESS_FLAGS = getattr(subprocess, "CREATE_NO_WINDOW", 0)
EMBEDDING_DIM = 128
EMBEDDING_BYTE_LEN = EMBEDDING_DIM * 4  # 512 bytes (<128f)
FACE_CROP_SIZE = 112

# Precomputed 4x16 1D DCT-II cosine matrix for the 16-dim low-frequency geometry block
_DCT16_COS: list[list[float]] = [
    [math.cos(((2 * x + 1) * u * math.pi) / 32.0) for x in range(16)]
    for u in range(5)
]

_CASCADE_LOCK = threading.Lock()
_CASCADES_CACHE: dict[str, Any] = {}

FACE_INDEX_LOCK = threading.Lock()
FACE_INDEX_STATE: dict[str, Any] = {
    "running": False,
    "cancel_requested": False,
    "mode": "idle",  # "idle" | "tier1_onnx" | "tier2_opencv" | "tier3_browser_canvas"
    "catalog_id": None,
    "username": "Quix",
    "total": 0,
    "processed": 0,
    "indexed_media": 0,
    "faces_found": 0,
    "failed": 0,
    "current_media_id": None,
    "current_filename": "",
    "started_at": None,
    "finished_at": None,
    "error": None,
}


# ---------------------------------------------------------------------------
# Pure-Stdlib 128-D Float32 Vector Packing, Unpacking & Cosine Similarity
# ---------------------------------------------------------------------------


def l2_normalize_128(values: list[float] | tuple[float, ...]) -> list[float]:
    """Return a 128-element L2-normalized unit vector (safe against zero norm)."""
    if len(values) != EMBEDDING_DIM:
        raise ValueError(f"Expected {EMBEDDING_DIM}-D face embedding, got {len(values)}.")
    clean = [float(v) if math.isfinite(float(v)) else 0.0 for v in values]
    norm_sq = sum(v * v for v in clean)
    if norm_sq <= 1e-12:
        # Uniform unit fallback so malformed blank crops never divide by zero
        inv = 1.0 / math.sqrt(EMBEDDING_DIM)
        return [inv] * EMBEDDING_DIM
    inv_norm = 1.0 / math.sqrt(norm_sq)
    return [v * inv_norm for v in clean]


def pack_embedding_128(values: list[float] | tuple[float, ...]) -> bytes:
    """L2-normalize and pack 128 floats into a 512-byte little-endian float32 BLOB."""
    unit = l2_normalize_128(values)
    return struct.pack("<128f", *unit)


def unpack_embedding_128(blob: bytes | memoryview) -> tuple[float, ...]:
    """Unpack a 512-byte SQLite BLOB into 128 float32 components."""
    raw = bytes(blob)
    if len(raw) != EMBEDDING_BYTE_LEN:
        raise ValueError(f"Invalid embedding blob size: {len(raw)} bytes (expected {EMBEDDING_BYTE_LEN}).")
    return struct.unpack("<128f", raw)


def cosine_similarity_128(
    vec_a: list[float] | tuple[float, ...],
    vec_b: list[float] | tuple[float, ...],
) -> float:
    """Return cosine similarity (-1.0 .. 1.0) between two L2-normalized 128-D vectors."""
    dot = sum(a * b for a, b in zip(vec_a, vec_b))
    return max(-1.0, min(1.0, float(dot)))


# ---------------------------------------------------------------------------
# Engine Tier Discovery & Contained Face Crop File Storage (US-59.1 & US-59.2)
# ---------------------------------------------------------------------------


def _find_local_onnx_models() -> tuple[Path | None, Path | None]:
    """Locate optional local YuNet detector & SFace/MobileFaceNet recognizer `.onnx` files in `data/models/`."""
    mdir = config.MODELS_DIR
    if not mdir.is_dir() or mdir.is_symlink():
        return None, None
    yunet_path: Path | None = None
    sface_path: Path | None = None
    try:
        for entry in sorted(mdir.iterdir()):
            if not entry.is_file() or entry.is_symlink() or entry.suffix.lower() != ".onnx":
                continue
            low = entry.name.lower()
            if yunet_path is None and ("yunet" in low or "face_detection" in low or "detector" in low):
                yunet_path = entry.resolve()
            elif sface_path is None and ("sface" in low or "face_recognition" in low or "mobilefacenet" in low or "arcface" in low):
                sface_path = entry.resolve()
    except OSError:
        return None, None
    return yunet_path, sface_path


def detect_face_engine_capabilities() -> dict[str, Any]:
    """Report active offline face detection/embedding tier and local binary availability."""
    yunet_p, sface_p = _find_local_onnx_models()
    if yunet_p is not None and sface_p is not None and _CV2_SPEC_AVAILABLE:
        _ensure_cv2_loaded()
        has_yn_api = bool(_HAS_CV2 and hasattr(cv2, "FaceDetectorYN") and hasattr(cv2, "FaceRecognizerSF"))
    else:
        has_yn_api = False
    has_onnx_pair = bool(has_yn_api and yunet_p is not None and sface_p is not None)

    if has_onnx_pair:
        tier = "tier1_onnx"
        label = f"Tier 1 · Local ONNX ({yunet_p.name} + {sface_p.name})"
    elif _HAS_CV2:
        tier = "tier2_opencv"
        label = "Tier 2 · Built-in Local OpenCV (Eye-Aligned 128-D)"
    else:
        tier = "tier3_browser_canvas"
        label = "Tier 3 · Browser HTML5 <canvas> / FaceDetector"

    return {
        "active_tier": tier,
        "label": label,
        "has_cv2": _HAS_CV2,
        "has_onnx_models": has_onnx_pair,
        "yunet_model": yunet_p.name if yunet_p else "",
        "sface_model": sface_p.name if sface_p else "",
        "models_dir": str(config.MODELS_DIR),
        "has_ffmpeg": config.which_cached("ffmpeg"),
        "can_server_detect": bool(_HAS_CV2),
    }


def save_face_crop_bytes(media_id: int, jpeg_bytes: bytes) -> str:
    """Write a `112x112` JPEG/PNG face crop atomically inside `data/thumbnails/faces/` (T-59.1.2)."""
    if not jpeg_bytes or len(jpeg_bytes) < 32:
        raise ValueError("Face crop image buffer is empty or invalid.")
    if len(jpeg_bytes) > 96 * 1024:
        raise ValueError("Face crop image exceeds 96 KB safety limit.")

    is_png = jpeg_bytes[:8] == b"\x89PNG\r\n\x1a\n"
    is_jpg = jpeg_bytes[:3] == b"\xff\xd8\xff"
    if not (is_jpg or is_png):
        raise ValueError("Face crop must be JPEG or PNG bytes.")

    ext = ".png" if is_png else ".jpg"
    config.FACE_CROPS_DIR.mkdir(parents=True, exist_ok=True)
    token = uuid.uuid4().hex[:10]
    fname = f"face_{int(media_id)}_{token}{ext}"
    dest = (config.FACE_CROPS_DIR / fname).resolve()
    dest.relative_to(config.FACE_CROPS_DIR.resolve())

    tmp = config.FACE_CROPS_DIR / f".tmp_{os.getpid()}_{fname}"
    tmp.write_bytes(jpeg_bytes)
    tmp.replace(dest)
    return fname


def cleanup_orphan_face_crops_for_media(conn: sqlite3.Connection, media_id: int) -> int:
    """Remove any `face_<media_id>_*` crop files on disk no longer referenced in `media_faces`."""
    if not config.FACE_CROPS_DIR.is_dir():
        return 0
    keep = {
        str(r["crop_file"])
        for r in conn.execute(
            "SELECT crop_file FROM media_faces WHERE media_id = ? AND crop_file != ''",
            (media_id,),
        ).fetchall()
    }
    prefix = f"face_{int(media_id)}_"
    removed = 0
    for entry in config.FACE_CROPS_DIR.iterdir():
        if entry.is_file() and entry.name.startswith(prefix) and entry.name not in keep:
            try:
                entry.unlink()
                removed += 1
            except OSError:
                pass
    return removed


# ---------------------------------------------------------------------------
# Tier-1 (YuNet + SFace ONNX) & Tier-2 (OpenCV Cascade + Eye-Aligned 128-D)
# ---------------------------------------------------------------------------


def _get_cv2_cascades() -> dict[str, Any]:
    """Lazy-load bundled OpenCV Haar cascades in a thread-safe cache."""
    if not _ensure_cv2_loaded():
        return {}
    with _CASCADE_LOCK:
        if _CASCADES_CACHE:
            return _CASCADES_CACHE
        base = Path(cv2.data.haarcascades)
        for key, xml_name in (
            ("frontal_alt2", "haarcascade_frontalface_alt2.xml"),
            ("frontal_default", "haarcascade_frontalface_default.xml"),
            ("profile", "haarcascade_profileface.xml"),
            ("eye", "haarcascade_eye.xml"),
        ):
            p = base / xml_name
            if p.is_file():
                clf = cv2.CascadeClassifier(str(p))
                if not clf.empty():
                    _CASCADES_CACHE[key] = clf
        return _CASCADES_CACHE


def _box_iou(a: tuple[float, float, float, float], b: tuple[float, float, float, float]) -> float:
    ax1, ay1, aw, ah = a
    bx1, by1, bw, bh = b
    ax2, ay2 = ax1 + aw, ay1 + ah
    bx2, by2 = bx1 + bw, by1 + bh
    ix1, iy1 = max(ax1, bx1), max(ay1, by1)
    ix2, iy2 = min(ax2, bx2), min(ay2, by2)
    iw, ih = max(0.0, ix2 - ix1), max(0.0, iy2 - iy1)
    inter = iw * ih
    if inter <= 0.0:
        return 0.0
    union = aw * ah + bw * bh - inter
    return inter / union if union > 0.0 else 0.0


def _nms_boxes(
    candidates: list[tuple[float, float, float, float, float]],
    iou_thresh: float = 0.38,
) -> list[tuple[float, float, float, float, float]]:
    """Non-maximum suppression over `(x, y, w, h, score)` boxes."""
    ordered = sorted(candidates, key=lambda c: (-c[4], -(c[2] * c[3])))
    kept: list[tuple[float, float, float, float, float]] = []
    for cand in ordered:
        cbox = cand[:4]
        if any(_box_iou(cbox, k[:4]) >= iou_thresh for k in kept):
            continue
        kept.append(cand)
    return kept


def compute_tier2_128d_from_gray112(gray_112: Any) -> list[float]:
    """Compute illumination-normalized 128-D unit descriptor from a `112x112` uint8 grayscale face crop."""
    _ensure_cv2_loaded()
    # Apply local contrast equalization so dim indoor video frames match bright outdoor photos
    clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(4, 4))
    eq = clahe.apply(gray_112).astype(np.float32) / 255.0

    # Focus on interior 96x96 facial core (trimming 8px outer background margin)
    core = eq[8:104, 8:104]  # 96 x 96

    # Subspace 1 (64 dims): 8x8 spatial luminance & structure grid with elliptical center emphasis
    grid_8x8 = cv2.resize(core, (8, 8), interpolation=cv2.INTER_AREA)
    sub1_raw: list[float] = []
    for ry in range(8):
        ny = (ry + 0.5) / 8.0 - 0.5
        for cx in range(8):
            nx = (cx + 0.5) / 8.0 - 0.5
            weight = max(0.35, 1.0 - 0.85 * (nx * nx + ny * ny))
            sub1_raw.append(float(grid_8x8[ry, cx]) * weight)
    m1 = sum(sub1_raw) / 64.0
    s1 = math.sqrt(sum((v - m1) ** 2 for v in sub1_raw)) or 1.0
    sub1 = [((v - m1) / s1) * 0.58 for v in sub1_raw]

    # Subspace 2 (48 dims): 4x4 grid of signed horizontal gradient, vertical gradient & edge energy
    grid_32 = cv2.resize(core, (32, 32), interpolation=cv2.INTER_AREA)
    gx = cv2.Sobel(grid_32, cv2.CV_32F, 1, 0, ksize=3)
    gy = cv2.Sobel(grid_32, cv2.CV_32F, 0, 1, ksize=3)
    gmag = np.sqrt(gx * gx + gy * gy + 1e-8)

    sub2_raw: list[float] = []
    for by in range(4):
        y0, y1 = by * 8, (by + 1) * 8
        for bx in range(4):
            x0, x1 = bx * 8, (bx + 1) * 8
            sub2_raw.append(float(np.mean(gx[y0:y1, x0:x1])))
            sub2_raw.append(float(np.mean(gy[y0:y1, x0:x1])))
            sub2_raw.append(float(np.mean(gmag[y0:y1, x0:x1])))
    s2 = math.sqrt(sum(v * v for v in sub2_raw)) or 1.0
    sub2 = [(v / s2) * 0.58 for v in sub2_raw]

    # Subspace 3 (16 dims): Low-frequency 2D DCT facial geometry (excluding global DC illumination [0,0])
    grid_16 = cv2.resize(core, (16, 16), interpolation=cv2.INTER_AREA).tolist()
    dct_terms: list[float] = []
    for u in range(5):
        for v in range(5):
            if u == 0 and v == 0:
                continue
            if len(dct_terms) >= 16:
                break
            acc = 0.0
            cu = _DCT16_COS[u]
            cv_row = _DCT16_COS[v]
            for r in range(16):
                gr = grid_16[r]
                cur = cu[r]
                acc += cur * sum(gr[c] * cv_row[c] for c in range(16))
            dct_terms.append(acc)
        if len(dct_terms) >= 16:
            break
    s3 = math.sqrt(sum(v * v for v in dct_terms)) or 1.0
    sub3 = [(v / s3) * 0.57 for v in dct_terms]

    return l2_normalize_128(sub1 + sub2 + sub3)


def _align_and_crop_112_bgr(bgr_img: Any, x: float, y: float, w: float, h: float, cascades: dict[str, Any]) -> Any:
    """Extract an eye-aligned `112x112` BGR face crop with a gentle 12% context margin."""
    _ensure_cv2_loaded()
    img_h, img_w = bgr_img.shape[:2]
    pad_x = w * 0.12
    pad_y = h * 0.12
    x0 = max(0, int(round(x - pad_x)))
    y0 = max(0, int(round(y - pad_y)))
    x1 = min(img_w, int(round(x + w + pad_x)))
    y1 = min(img_h, int(round(y + h + pad_y)))
    patch = bgr_img[y0:y1, x0:x1]
    if patch.size == 0:
        return np.zeros((FACE_CROP_SIZE, FACE_CROP_SIZE, 3), dtype=np.uint8)

    # Attempt eye-level upright rotation alignment when 2 eyes are detected in upper 62% of face patch
    eye_clf = cascades.get("eye")
    ph, pw = patch.shape[:2]
    if eye_clf is not None and pw >= 48 and ph >= 48:
        upper_gray = cv2.cvtColor(patch[: int(ph * 0.62), :], cv2.COLOR_BGR2GRAY)
        eyes = eye_clf.detectMultiScale(
            upper_gray,
            scaleFactor=1.12,
            minNeighbors=3,
            minSize=(max(10, pw // 9), max(10, ph // 9)),
        )
        if len(eyes) >= 2:
            # Pick two largest eye detections separated horizontally
            eyes_sorted = sorted(eyes, key=lambda e: -(int(e[2]) * int(e[3])))[:4]
            left_e = min(eyes_sorted, key=lambda e: e[0])
            right_e = max(eyes_sorted, key=lambda e: e[0])
            lx = float(left_e[0]) + float(left_e[2]) * 0.5
            ly = float(left_e[1]) + float(left_e[3]) * 0.5
            rx = float(right_e[0]) + float(right_e[2]) * 0.5
            ry = float(right_e[1]) + float(right_e[3]) * 0.5
            if (rx - lx) >= pw * 0.22 and abs(ry - ly) <= ph * 0.25:
                angle_deg = math.degrees(math.atan2(ry - ly, rx - lx))
                if 1.5 <= abs(angle_deg) <= 28.0:
                    rot_mat = cv2.getRotationMatrix2D((pw * 0.5, ph * 0.5), angle_deg, 1.0)
                    patch = cv2.warpAffine(
                        patch,
                        rot_mat,
                        (pw, ph),
                        flags=cv2.INTER_LINEAR,
                        borderMode=cv2.BORDER_REPLICATE,
                    )

    return cv2.resize(patch, (FACE_CROP_SIZE, FACE_CROP_SIZE), interpolation=cv2.INTER_AREA)


def detect_and_embed_faces_in_bgr(
    bgr_img: Any,
    *,
    max_faces: int = 16,
) -> list[dict[str, Any]]:
    """Detect faces in a BGR numpy image and return normalized boxes, `112x112` JPEG crops & `128-D` embeddings."""
    if not _ensure_cv2_loaded() or bgr_img is None or bgr_img.size == 0:
        return []

    orig_h, orig_w = bgr_img.shape[:2]
    if orig_w < 24 or orig_h < 24:
        return []

    max_dim = max(orig_w, orig_h)
    scale = (960.0 / max_dim) if max_dim > 960 else 1.0
    work_w = max(24, int(round(orig_w * scale)))
    work_h = max(24, int(round(orig_h * scale)))
    work_bgr = (
        cv2.resize(bgr_img, (work_w, work_h), interpolation=cv2.INTER_AREA)
        if scale < 1.0 else bgr_img
    )

    yunet_p, sface_p = _find_local_onnx_models()
    results: list[dict[str, Any]] = []

    # --- TIER 1: Local YuNet + SFace ONNX Models ---
    if yunet_p is not None and sface_p is not None and hasattr(cv2, "FaceDetectorYN"):
        try:
            detector = cv2.FaceDetectorYN.create(
                str(yunet_p), "", (work_w, work_h), 0.65, 0.35, 200
            )
            recognizer = cv2.FaceRecognizerSF.create(str(sface_p), "")
            _, faces_mat = detector.detect(work_bgr)
            if faces_mat is not None and len(faces_mat) > 0:
                for frow in faces_mat[:max_faces]:
                    fx, fy, fw, fh = float(frow[0]), float(frow[1]), float(frow[2]), float(frow[3])
                    conf = float(frow[-1])
                    if fw < 16 or fh < 16 or conf < 0.62:
                        continue
                    aligned_112 = recognizer.alignCrop(work_bgr, frow)
                    feat = recognizer.feature(aligned_112).flatten().tolist()
                    if len(feat) >= EMBEDDING_DIM:
                        vec_128 = l2_normalize_128(feat[:EMBEDDING_DIM])
                    else:
                        padded = feat + [0.0] * (EMBEDDING_DIM - len(feat))
                        vec_128 = l2_normalize_128(padded)
                    ok_enc, jpg_arr = cv2.imencode(
                        ".jpg", aligned_112, [int(cv2.IMWRITE_JPEG_QUALITY), 84]
                    )
                    if not ok_enc:
                        continue
                    nx = max(0.0, min(1.0, fx / work_w))
                    ny = max(0.0, min(1.0, fy / work_h))
                    nw = max(0.01, min(1.0 - nx, fw / work_w))
                    nh = max(0.01, min(1.0 - ny, fh / work_h))
                    results.append(
                        {
                            "bbox_x": round(nx, 5),
                            "bbox_y": round(ny, 5),
                            "bbox_w": round(nw, 5),
                            "bbox_h": round(nh, 5),
                            "confidence": round(min(1.0, max(0.0, conf)), 4),
                            "embedding": vec_128,
                            "crop_bytes": jpg_arr.tobytes(),
                            "detector_tier": "tier1_onnx",
                        }
                    )
            return results
        except Exception:
            # Gracefully fall through to Tier 2 built-in OpenCV if custom ONNX file is incompatible
            results.clear()

    # --- TIER 2: Built-In Local OpenCV Cascades + Eye-Aligned 128-D Descriptor ---
    cascades = _get_cv2_cascades()
    if not cascades:
        return []

    gray = cv2.cvtColor(work_bgr, cv2.COLOR_BGR2GRAY)
    eq_gray = cv2.equalizeHist(gray)
    min_face_px = max(28, int(round(min(work_w, work_h) * 0.055)))

    raw_boxes: list[tuple[float, float, float, float, float]] = []

    for key, base_conf, min_nb in (
        ("frontal_alt2", 0.86, 4),
        ("frontal_default", 0.78, 5),
    ):
        clf = cascades.get(key)
        if clf is None:
            continue
        rects, weights = [], []
        try:
            rects, _, weights = clf.detectMultiScale3(
                eq_gray,
                scaleFactor=1.11,
                minNeighbors=min_nb,
                minSize=(min_face_px, min_face_px),
                outputRejectLevels=True,
            )
        except Exception:
            rects = clf.detectMultiScale(
                eq_gray,
                scaleFactor=1.11,
                minNeighbors=min_nb,
                minSize=(min_face_px, min_face_px),
            )
            weights = [1.5] * len(rects)

        for idx_r, (rx, ry, rw, rh) in enumerate(rects):
            w_val = float(weights[idx_r]) if idx_r < len(weights) else 1.0
            conf = min(0.98, max(0.55, base_conf + min(0.12, max(-0.15, w_val * 0.03))))
            raw_boxes.append((float(rx), float(ry), float(rw), float(rh), conf))
        if raw_boxes and key == "frontal_alt2":
            # Skip secondary frontal pass if alt2 already found clean faces, saving CPU time
            break

    # Profile face pass (left & horizontally flipped right profile) when <= 2 frontal faces found
    prof_clf = cascades.get("profile")
    if prof_clf is not None and len(raw_boxes) <= 2:
        p_rects = prof_clf.detectMultiScale(
            eq_gray,
            scaleFactor=1.13,
            minNeighbors=5,
            minSize=(min_face_px, min_face_px),
        )
        for (rx, ry, rw, rh) in p_rects:
            raw_boxes.append((float(rx), float(ry), float(rw), float(rh), 0.72))

        flipped = cv2.flip(eq_gray, 1)
        pf_rects = prof_clf.detectMultiScale(
            flipped,
            scaleFactor=1.13,
            minNeighbors=5,
            minSize=(min_face_px, min_face_px),
        )
        for (rx, ry, rw, rh) in pf_rects:
            orig_rx = float(work_w - rx - rw)
            raw_boxes.append((orig_rx, float(ry), float(rw), float(rh), 0.72))

    merged_boxes = _nms_boxes(raw_boxes, iou_thresh=0.36)

    for (fx, fy, fw, fh, conf) in merged_boxes[:max_faces]:
        # Filter low-variance flat background patches
        roi_gray = gray[max(0, int(fy)): min(work_h, int(fy + fh)), max(0, int(fx)): min(work_w, int(fx + fw))]
        if roi_gray.size == 0 or float(np.std(roi_gray)) < 11.0:
            continue

        ox = fx / scale
        oy = fy / scale
        ow = fw / scale
        oh = fh / scale
        crop_112 = _align_and_crop_112_bgr(bgr_img, ox, oy, ow, oh, cascades)
        gray_112 = cv2.cvtColor(crop_112, cv2.COLOR_BGR2GRAY)
        vec_128 = compute_tier2_128d_from_gray112(gray_112)

        ok_enc, jpg_arr = cv2.imencode(".jpg", crop_112, [int(cv2.IMWRITE_JPEG_QUALITY), 84])
        if not ok_enc:
            continue

        nx = max(0.0, min(1.0, ox / orig_w))
        ny = max(0.0, min(1.0, oy / orig_h))
        nw = max(0.01, min(1.0 - nx, ow / orig_w))
        nh = max(0.01, min(1.0 - ny, oh / orig_h))

        results.append(
            {
                "bbox_x": round(nx, 5),
                "bbox_y": round(ny, 5),
                "bbox_w": round(nw, 5),
                "bbox_h": round(nh, 5),
                "confidence": round(conf, 4),
                "embedding": vec_128,
                "crop_bytes": jpg_arr.tobytes(),
                "detector_tier": "tier2_opencv",
            }
        )

    return results


# ---------------------------------------------------------------------------
# Photo & Video-Keyframe Indexing Pipeline + Intra-Video Suppression (T-59.2.2)
# ---------------------------------------------------------------------------


def _resolve_contained_media_path(row: sqlite3.Row) -> tuple[Path, int] | None:
    try:
        root = Path(str(row["root_path"])).resolve(strict=True)
        mpath = Path(str(row["path"])).resolve(strict=True)
        mpath.relative_to(root)
    except (OSError, ValueError):
        return None
    if not mpath.is_file() or mpath.is_symlink():
        return None
    if local_storage_check(root) is not None:
        return None
    try:
        st = mpath.stat()
    except OSError:
        return None
    return mpath, int(st.st_mtime_ns)


def _decode_bgr_from_file(img_path: Path) -> Any:
    if not _ensure_cv2_loaded():
        return None
    try:
        raw = img_path.read_bytes()
        if not raw:
            return None
        arr = np.frombuffer(raw, dtype=np.uint8)
        return cv2.imdecode(arr, cv2.IMREAD_COLOR)
    except Exception:
        return None


def _extract_video_keyframes_bgr(
    conn: sqlite3.Connection,
    media_id: int,
    video_path: Path,
    duration_sec: float | None,
) -> list[tuple[float, Any]]:
    """Load BGR keyframes for `media_id` from existing storyboards first, then VideoCapture / ffmpeg."""
    if not _ensure_cv2_loaded():
        return []

    frames_out: list[tuple[float, Any]] = []

    # 1. Reuse existing multi-thumbnail video storyboards (`media_thumbnails`)!
    sb_rows = conn.execute(
        """SELECT thumbnail_file, frame_sec
           FROM media_thumbnails
           WHERE media_id = ?
           ORDER BY slot_index ASC""",
        (media_id,),
    ).fetchall()
    for sr in sb_rows[:14]:
        tfile = str(sr["thumbnail_file"] or "").strip()
        if not tfile:
            continue
        cand = (config.THUMBNAILS_DIR / tfile).resolve(strict=False)
        try:
            cand.relative_to(config.THUMBNAILS_DIR.resolve(strict=False))
        except ValueError:
            continue
        if cand.is_file():
            bgr = _decode_bgr_from_file(cand)
            if bgr is not None:
                frames_out.append((round(float(sr["frame_sec"] or 0.0), 3), bgr))

    sample_mode = get_setting(conn, "face_video_sample_mode", "storyboards_first").strip().lower()
    if frames_out and sample_mode != "interior_dense":
        return frames_out

    # 2. Direct OpenCV VideoCapture interior sampling (6 standard or 10 dense interior points)
    cap = cv2.VideoCapture(str(video_path))
    try:
        if cap.isOpened():
            fps = float(cap.get(cv2.CAP_PROP_FPS) or 0.0)
            frame_cnt = float(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0.0)
            dur = duration_sec if (duration_sec and duration_sec > 0.2) else (
                (frame_cnt / fps) if (fps > 0.5 and frame_cnt > 1) else 0.0
            )
            dense_fracs = (0.08, 0.17, 0.26, 0.36, 0.45, 0.55, 0.64, 0.74, 0.83, 0.92)
            std_fracs = (0.12, 0.27, 0.42, 0.58, 0.73, 0.88)
            chosen_fracs = dense_fracs if sample_mode == "interior_dense" else std_fracs
            sample_fracs = chosen_fracs if dur > 1.5 else (0.5,)
            for frac in sample_fracs:
                target_sec = round(dur * frac, 3) if dur > 0 else 0.0
                if dur > 0:
                    cap.set(cv2.CAP_PROP_POS_MSEC, target_sec * 1000.0)
                ok, frame_bgr = cap.read()
                if ok and frame_bgr is not None and frame_bgr.size > 0:
                    frames_out.append((target_sec, frame_bgr))
    finally:
        cap.release()

    if frames_out:
        return frames_out

    # 3. Fallback primary cover thumbnail if present
    mrow = conn.execute("SELECT thumbnail_file, thumbnail_frame_sec FROM media WHERE id = ?", (media_id,)).fetchone()
    if mrow and mrow["thumbnail_file"]:
        cpath = (config.THUMBNAILS_DIR / str(mrow["thumbnail_file"])).resolve(strict=False)
        if cpath.is_file():
            bgr = _decode_bgr_from_file(cpath)
            if bgr is not None:
                frames_out.append((round(float(mrow["thumbnail_frame_sec"] or 0.0), 3), bgr))

    return frames_out


def deduplicate_intra_video_faces(
    raw_detections: list[dict[str, Any]],
    similarity_ceiling: float = 0.92,
) -> list[dict[str, Any]]:
    """Collapse near-identical embeddings (`>= 0.92` cosine) from consecutive frames of the same video."""
    accepted: list[dict[str, Any]] = []
    for det in raw_detections:
        vec = det["embedding"]
        dup_idx = -1
        for idx, prev in enumerate(accepted):
            if cosine_similarity_128(vec, prev["embedding"]) >= similarity_ceiling:
                dup_idx = idx
                break
        if dup_idx < 0:
            accepted.append(det)
        else:
            # Keep whichever frame detection has higher confidence / larger bounding box
            prev = accepted[dup_idx]
            cur_area = det["bbox_w"] * det["bbox_h"]
            prev_area = prev["bbox_w"] * prev["bbox_h"]
            if (det["confidence"] + cur_area * 0.25) > (prev["confidence"] + prev_area * 0.25):
                accepted[dup_idx] = det
    return accepted[:24]


def _persist_detected_faces_for_media(
    conn: sqlite3.Connection,
    media_id: int,
    disk_mtime_ns: int,
    detections: list[dict[str, Any]],
) -> dict[str, Any]:
    """Replace unassigned auto-detected faces while preserving any human-confirmed/ignored rows."""
    # Preserve human-reviewed faces (confirmed or ignored) so re-indexing never loses user work
    human_rows = conn.execute(
        """SELECT bbox_x, bbox_y, bbox_w, bbox_h, frame_sec, embedding_blob
           FROM media_faces
           WHERE media_id = ? AND assignment_state IN ('confirmed', 'ignored')""",
        (media_id,),
    ).fetchall()
    human_vecs = [unpack_embedding_128(r["embedding_blob"]) for r in human_rows if len(bytes(r["embedding_blob"])) == EMBEDDING_BYTE_LEN]
    human_boxes = [
        (float(r["bbox_x"]), float(r["bbox_y"]), float(r["bbox_w"]), float(r["bbox_h"]), r["frame_sec"])
        for r in human_rows
    ]

    conn.execute(
        "DELETE FROM media_faces WHERE media_id = ? AND assignment_state = 'unassigned'",
        (media_id,),
    )

    now = utc_now()
    inserted = 0
    for det in detections:
        dbox = (det["bbox_x"], det["bbox_y"], det["bbox_w"], det["bbox_h"])
        fsec = det.get("frame_sec")
        # Skip if overlapping an already human-confirmed/ignored face box or identical video identity
        overlaps_human = False
        for hx, hy, hw, hh, hsec in human_boxes:
            same_time = (fsec is None and hsec is None) or (
                fsec is not None and hsec is not None and abs(float(fsec) - float(hsec)) <= 1.5
            )
            if same_time and _box_iou(dbox, (hx, hy, hw, hh)) >= 0.45:
                overlaps_human = True
                break
        if overlaps_human:
            continue
        if fsec is not None and any(cosine_similarity_128(det["embedding"], hv) >= 0.94 for hv in human_vecs):
            continue

        crop_fname = save_face_crop_bytes(media_id, det["crop_bytes"])
        emb_blob = pack_embedding_128(det["embedding"])
        conn.execute(
            """INSERT INTO media_faces(
                   media_id, person_id, assignment_state, frame_sec,
                   bbox_x, bbox_y, bbox_w, bbox_h, confidence,
                   embedding_dim, embedding_blob, crop_file, detector_tier, created_at
               ) VALUES (?, NULL, 'unassigned', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                media_id,
                round(float(fsec), 3) if fsec is not None else None,
                det["bbox_x"],
                det["bbox_y"],
                det["bbox_w"],
                det["bbox_h"],
                det["confidence"],
                EMBEDDING_DIM,
                emb_blob,
                crop_fname,
                det.get("detector_tier") or "tier2_opencv",
                now,
            ),
        )
        inserted += 1

    conn.execute(
        "UPDATE media SET face_scan_mtime_ns = ? WHERE id = ?",
        (disk_mtime_ns, media_id),
    )
    cleanup_orphan_face_crops_for_media(conn, media_id)
    return {
        "ok": True,
        "media_id": media_id,
        "faces_detected": inserted,
        "preserved_human_faces": len(human_rows),
    }


def scan_faces_for_media_server(
    conn: sqlite3.Connection,
    media_id: int,
    *,
    force: bool = False,
) -> dict[str, Any] | None:
    """Run Tier-1 or Tier-2 server-side face detection + 128-D extraction on `media_id`."""
    if not _ensure_cv2_loaded():
        return None

    row = conn.execute(
        "SELECT * FROM media WHERE id = ? AND missing = 0 AND recycled = 0",
        (media_id,),
    ).fetchone()
    if not row:
        return None

    resolved = _resolve_contained_media_path(row)
    if not resolved:
        return None
    mpath, disk_mtime_ns = resolved

    if not force and row["face_scan_mtime_ns"] == disk_mtime_ns:
        cnt = int(
            conn.execute("SELECT COUNT(*) AS n FROM media_faces WHERE media_id = ?", (media_id,)).fetchone()["n"]
        )
        return {"ok": True, "media_id": media_id, "cached": True, "faces_detected": cnt}

    detections: list[dict[str, Any]] = []
    if row["media_type"] == "image":
        if str(row["extension"]).lower() != ".svg":
            bgr = _decode_bgr_from_file(mpath)
            if bgr is not None:
                for det in detect_and_embed_faces_in_bgr(bgr, max_faces=16):
                    det["frame_sec"] = None
                    detections.append(det)
    elif row["media_type"] == "video":
        dur_val = float(row["duration_sec"]) if row["duration_sec"] else None
        raw_vid_dets: list[dict[str, Any]] = []
        for fsec, frame_bgr in _extract_video_keyframes_bgr(conn, media_id, mpath, dur_val):
            for det in detect_and_embed_faces_in_bgr(frame_bgr, max_faces=10):
                det["frame_sec"] = fsec
                raw_vid_dets.append(det)
        detections = deduplicate_intra_video_faces(raw_vid_dets, similarity_ceiling=0.92)

    res = _persist_detected_faces_for_media(conn, media_id, disk_mtime_ns, detections)
    res["cached"] = False
    return res


# ---------------------------------------------------------------------------
# Tier-3 Browser `<canvas>` / `FaceDetector` Client Endpoint (T-59.2.3)
# ---------------------------------------------------------------------------


def save_client_detected_faces(
    conn: sqlite3.Connection,
    media_id: int,
    faces_payload: list[dict[str, Any]],
) -> dict[str, Any]:
    """Persist Tier-3 browser `<canvas>` / `FaceDetector` crops & 128-D embeddings (T-59.2.3)."""
    row = conn.execute(
        "SELECT * FROM media WHERE id = ? AND missing = 0 AND recycled = 0",
        (media_id,),
    ).fetchone()
    if not row:
        raise LookupError("Active media file was not found.")
    if not isinstance(faces_payload, list):
        raise ValueError("faces must be a JSON array.")

    resolved = _resolve_contained_media_path(row)
    sig_mtime_ns = resolved[1] if resolved else int(row["mtime_ns"])

    parsed_dets: list[dict[str, Any]] = []
    for entry in faces_payload[:24]:
        if not isinstance(entry, dict):
            continue
        bx = max(0.0, min(1.0, float(entry.get("bbox_x", 0.0) or 0.0)))
        by = max(0.0, min(1.0, float(entry.get("bbox_y", 0.0) or 0.0)))
        bw = max(0.01, min(1.0 - bx, float(entry.get("bbox_w", 0.1) or 0.1)))
        bh = max(0.01, min(1.0 - by, float(entry.get("bbox_h", 0.1) or 0.1)))
        conf = max(0.0, min(1.0, float(entry.get("confidence", 0.75) or 0.75)))
        raw_fsec = entry.get("frame_sec")
        fsec = round(max(0.0, float(raw_fsec)), 3) if isinstance(raw_fsec, (int, float)) else None

        data_url = str(entry.get("crop_data_url") or "").strip()
        if "," not in data_url or ";base64" not in data_url.split(",", 1)[0]:
            raise ValueError("Each client face entry requires a base64 crop_data_url.")
        try:
            crop_bytes = base64.b64decode(data_url.split(",", 1)[1], validate=True)
        except (ValueError, binascii.Error) as exc:
            raise ValueError(f"Invalid base64 crop_data_url: {exc}") from exc

        raw_emb = entry.get("embedding")
        if isinstance(raw_emb, list) and len(raw_emb) == EMBEDDING_DIM:
            vec_128 = l2_normalize_128([float(x) for x in raw_emb])
        elif _ensure_cv2_loaded():
            arr = np.frombuffer(crop_bytes, dtype=np.uint8)
            bgr = cv2.imdecode(arr, cv2.IMREAD_COLOR)
            if bgr is None:
                raise ValueError("Could not decode face crop image.")
            resized = cv2.resize(bgr, (FACE_CROP_SIZE, FACE_CROP_SIZE), interpolation=cv2.INTER_AREA)
            vec_128 = compute_tier2_128d_from_gray112(cv2.cvtColor(resized, cv2.COLOR_BGR2GRAY))
        else:
            raise ValueError(f"Each client face entry must supply a {EMBEDDING_DIM}-float embedding array.")

        parsed_dets.append(
            {
                "bbox_x": round(bx, 5),
                "bbox_y": round(by, 5),
                "bbox_w": round(bw, 5),
                "bbox_h": round(bh, 5),
                "confidence": round(conf, 4),
                "frame_sec": fsec if row["media_type"] == "video" else None,
                "embedding": vec_128,
                "crop_bytes": crop_bytes,
                "detector_tier": str(entry.get("detector_tier") or "tier3_browser_canvas")[:32],
            }
        )

    if row["media_type"] == "video" and len(parsed_dets) > 1:
        parsed_dets = deduplicate_intra_video_faces(parsed_dets, similarity_ceiling=0.92)

    return _persist_detected_faces_for_media(conn, media_id, sig_mtime_ns, parsed_dets)


def list_faces_for_media(conn: sqlite3.Connection, media_id: int) -> list[dict[str, Any]]:
    """Return all detected/confirmed faces on `media_id` with crop URLs and Person attribution."""
    rows = conn.execute(
        """SELECT mf.id, mf.media_id, mf.person_id, COALESCE(p.name, '') AS person_name,
                  mf.assignment_state, mf.frame_sec, mf.bbox_x, mf.bbox_y, mf.bbox_w, mf.bbox_h,
                  mf.confidence, mf.embedding_dim, mf.crop_file, mf.detector_tier, mf.created_at
           FROM media_faces mf
           LEFT JOIN persons p ON p.id = mf.person_id
           WHERE mf.media_id = ?
           ORDER BY COALESCE(mf.frame_sec, -1.0) ASC, mf.bbox_x ASC, mf.id ASC""",
        (media_id,),
    ).fetchall()
    out: list[dict[str, Any]] = []
    for r in rows:
        fid = int(r["id"])
        cfile = str(r["crop_file"] or "")
        has_crop = bool(cfile and (config.FACE_CROPS_DIR / cfile).is_file())
        ver = quote(str(r["created_at"] or ""))
        out.append(
            {
                "id": fid,
                "media_id": int(r["media_id"]),
                "person_id": r["person_id"],
                "person_name": r["person_name"] or "",
                "assignment_state": r["assignment_state"],
                "frame_sec": r["frame_sec"],
                "bbox_x": float(r["bbox_x"]),
                "bbox_y": float(r["bbox_y"]),
                "bbox_w": float(r["bbox_w"]),
                "bbox_h": float(r["bbox_h"]),
                "confidence": float(r["confidence"]),
                "embedding_dim": int(r["embedding_dim"]),
                "detector_tier": r["detector_tier"],
                "has_crop": has_crop,
                "crop_url": f"/face-crops/{fid}?v={ver}" if has_crop else None,
            }
        )
    return out


# ---------------------------------------------------------------------------
# Incremental Face Indexer Queue & CS-08 Activity Logging (US-59.3)
# ---------------------------------------------------------------------------


def get_face_index_status(
    conn: sqlite3.Connection,
    *,
    catalog_id: int | None = None,
    include_candidates: bool = False,
) -> dict[str, Any]:
    """Summarize face-indexed vs. unindexed active photos & videos plus live worker status (T-59.3.1)."""
    cat_sql, cat_args = build_catalog_filter_sql(catalog_id, table_alias="m")
    rows = conn.execute(
        f"""SELECT m.id, m.media_type, m.extension, m.filename, m.display_name,
                   m.mtime_ns, m.face_scan_mtime_ns, m.duration_sec,
                   m.thumbnail_file, m.thumbnail_frame_sec, m.thumbnail_is_manual,
                   m.thumbnail_width, m.thumbnail_height, m.thumbnail_updated_at
            FROM media m
            WHERE m.missing = 0 AND m.recycled = 0{cat_sql}
            ORDER BY m.id ASC""",
        cat_args,
    ).fetchall()

    total_media = len(rows)
    indexed_media = 0
    unindexed_rows: list[sqlite3.Row] = []
    for r in rows:
        if r["face_scan_mtime_ns"] is not None and r["face_scan_mtime_ns"] == r["mtime_ns"]:
            indexed_media += 1
        else:
            unindexed_rows.append(r)

    face_totals = conn.execute(
        f"""SELECT COUNT(*) AS total_faces,
                   SUM(CASE WHEN mf.assignment_state = 'confirmed' THEN 1 ELSE 0 END) AS confirmed_faces,
                   SUM(CASE WHEN mf.assignment_state = 'unassigned' THEN 1 ELSE 0 END) AS unassigned_faces
            FROM media_faces mf
            JOIN media m ON m.id = mf.media_id
            WHERE m.missing = 0 AND m.recycled = 0{cat_sql}""",
        cat_args,
    ).fetchone()
    people_cnt = int(conn.execute("SELECT COUNT(*) AS n FROM persons").fetchone()["n"])

    candidates: list[dict[str, Any]] = []
    if include_candidates and unindexed_rows:
        cand_slice = unindexed_rows[:500]
        vid_ids = [int(r["id"]) for r in cand_slice if r["media_type"] == "video"]
        sb_map = load_storyboards_for_media_ids(conn, vid_ids) if vid_ids else {}
        for r in cand_slice:
            mid = int(r["id"])
            tinfo = format_thumbnail_fields(r)
            candidates.append(
                {
                    "id": mid,
                    "media_type": r["media_type"],
                    "extension": r["extension"],
                    "filename": r["filename"],
                    "display_name": r["display_name"] or r["filename"],
                    "duration_sec": r["duration_sec"],
                    "has_thumbnail": tinfo["has_thumbnail"],
                    "thumbnail_url": tinfo["thumbnail_url"],
                    "storyboard_frames": sb_map.get(mid, []),
                }
            )

    engine = detect_face_engine_capabilities()
    with FACE_INDEX_LOCK:
        worker_snap = dict(FACE_INDEX_STATE)

    return {
        "total_media": total_media,
        "indexed_media": indexed_media,
        "unindexed_media": len(unindexed_rows),
        "total_faces": int(face_totals["total_faces"] or 0),
        "confirmed_faces": int(face_totals["confirmed_faces"] or 0),
        "unassigned_faces": int(face_totals["unassigned_faces"] or 0),
        "people_count": people_cnt,
        "engine": engine,
        "worker": worker_snap,
        "candidates": candidates,
    }


def _server_face_index_worker(
    candidate_items: list[tuple[int, str]],
    catalog_id: int | None,
    username: str,
    tier_name: str,
) -> None:
    """Background daemon indexing unindexed photos & video keyframes via Tier-1 or Tier-2 OpenCV."""
    processed = 0
    indexed_media = 0
    faces_found = 0
    failed = 0
    canceled = False
    err_msg: str | None = None

    try:
        for mid, label in candidate_items:
            with FACE_INDEX_LOCK:
                if FACE_INDEX_STATE["cancel_requested"]:
                    canceled = True
                    break
                FACE_INDEX_STATE["current_media_id"] = mid
                FACE_INDEX_STATE["current_filename"] = label

            conn = connect_db()
            try:
                res = scan_faces_for_media_server(conn, mid)
                if res and res.get("ok"):
                    indexed_media += 1
                    faces_found += int(res.get("faces_detected") or 0)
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
            with FACE_INDEX_LOCK:
                FACE_INDEX_STATE["processed"] = processed
                FACE_INDEX_STATE["indexed_media"] = indexed_media
                FACE_INDEX_STATE["faces_found"] = faces_found
                FACE_INDEX_STATE["failed"] = failed

        if indexed_media > 0 or canceled:
            with db_session() as conn:
                status_word = "Paused/canceled" if canceled else "Completed"
                record_user_event(
                    conn,
                    action_type="faces_indexed",
                    category="system",
                    quantity=max(1, faces_found or indexed_media),
                    summary=(
                        f"{status_word} local face indexing ({tier_name}): "
                        f"{faces_found} face(s) detected across {indexed_media}/{len(candidate_items)} file(s)"
                    ),
                    payload={
                        "engine": tier_name,
                        "catalog_id": catalog_id,
                        "indexed_media": indexed_media,
                        "faces_found": faces_found,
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
        with FACE_INDEX_LOCK:
            FACE_INDEX_STATE.update(
                {
                    "running": False,
                    "cancel_requested": False,
                    "processed": processed,
                    "indexed_media": indexed_media,
                    "faces_found": faces_found,
                    "failed": failed,
                    "current_media_id": None,
                    "current_filename": "",
                    "finished_at": utc_now(),
                    "error": err_msg,
                }
            )


def start_face_indexing(
    conn: sqlite3.Connection,
    *,
    catalog_id: int | None = None,
    username: str = "Quix",
) -> dict[str, Any]:
    """Start background Tier-1/Tier-2 face indexing or return Tier-3 browser `<canvas>` queue (T-59.3.1)."""
    with FACE_INDEX_LOCK:
        if FACE_INDEX_STATE["running"]:
            return {
                "started": False,
                "already_running": True,
                "message": "Face indexing is already running.",
                **get_face_index_status(conn, catalog_id=catalog_id, include_candidates=False),
            }

    status_info = get_face_index_status(conn, catalog_id=catalog_id, include_candidates=True)
    cands = status_info["candidates"]
    tier = status_info["engine"]["active_tier"]

    if not cands:
        return {
            "started": False,
            "mode": tier,
            "message": "All active photos and videos are already scanned for faces.",
            **status_info,
        }

    if status_info["engine"]["can_server_detect"]:
        pairs = [(int(c["id"]), str(c["display_name"] or c["filename"])) for c in cands]
        with FACE_INDEX_LOCK:
            FACE_INDEX_STATE.update(
                {
                    "running": True,
                    "cancel_requested": False,
                    "mode": tier,
                    "catalog_id": catalog_id,
                    "username": username,
                    "total": len(pairs),
                    "processed": 0,
                    "indexed_media": 0,
                    "faces_found": 0,
                    "failed": 0,
                    "current_media_id": pairs[0][0],
                    "current_filename": pairs[0][1],
                    "started_at": utc_now(),
                    "finished_at": None,
                    "error": None,
                }
            )
        t = threading.Thread(
            target=_server_face_index_worker,
            args=(pairs, catalog_id, username, tier),
            daemon=True,
        )
        t.start()
        return {
            "started": True,
            "mode": tier,
            "message": f"Scanning {len(pairs)} media file(s) for faces via {status_info['engine']['label']}…",
            **get_face_index_status(conn, catalog_id=catalog_id, include_candidates=False),
        }

    return {
        "started": True,
        "mode": "tier3_browser_canvas",
        "message": f"Scanning {len(cands)} media file(s) locally via browser HTML5 <canvas>…",
        **status_info,
    }


def cancel_face_indexing() -> dict[str, Any]:
    """Signal a running background face indexer daemon to pause/stop cleanly."""
    with FACE_INDEX_LOCK:
        was_running = bool(FACE_INDEX_STATE["running"])
        if was_running:
            FACE_INDEX_STATE["cancel_requested"] = True
        snap = dict(FACE_INDEX_STATE)
    return {"ok": True, "was_running": was_running, "worker": snap}


def record_client_face_index_completion(
    conn: sqlite3.Connection,
    *,
    indexed_media: int,
    faces_found: int,
    total_count: int,
    failed_count: int = 0,
    canceled: bool = False,
) -> dict[str, Any]:
    """Record a `CS-08` `faces_indexed` event after browser Tier-3 `<canvas>` batch indexing (T-59.3.2)."""
    status_word = "Paused/canceled" if canceled else "Completed"
    ev_id = record_user_event(
        conn,
        action_type="faces_indexed",
        category="system",
        quantity=max(1, int(faces_found) or int(indexed_media)),
        summary=(
            f"{status_word} browser HTML5 <canvas> face indexing: "
            f"{int(faces_found)} face(s) detected across {int(indexed_media)}/{int(total_count)} file(s)"
        ),
        payload={
            "engine": "tier3_browser_canvas",
            "indexed_media": int(indexed_media),
            "faces_found": int(faces_found),
            "total_candidates": int(total_count),
            "failed": int(failed_count),
            "canceled": bool(canceled),
        },
    )
    return {"ok": True, "event_id": ev_id}


def seed_manual_face_region(
    conn: sqlite3.Connection,
    media_id: int,
    *,
    bbox_x: float,
    bbox_y: float,
    bbox_w: float,
    bbox_h: float,
    frame_sec: float | None = None,
    crop_data_url: str = "",
    client_embedding: list[float] | None = None,
    person_id: int | None = None,
    new_person_name: str = "",
    create_linked_tag: bool = True,
) -> dict[str, Any]:
    """Create or update a manually drawn face box on a photo or paused video frame (T-61.3.2)."""
    row = conn.execute(
        "SELECT * FROM media WHERE id = ? AND missing = 0 AND recycled = 0",
        (media_id,),
    ).fetchone()
    if not row:
        raise LookupError("Active media file was not found.")

    bx = round(max(0.0, min(0.99, float(bbox_x))), 5)
    by = round(max(0.0, min(0.99, float(bbox_y))), 5)
    bw = round(max(0.015, min(1.0 - bx, float(bbox_w))), 5)
    bh = round(max(0.015, min(1.0 - by, float(bbox_h))), 5)
    fsec = round(max(0.0, float(frame_sec)), 3) if (row["media_type"] == "video" and frame_sec is not None) else None

    crop_bytes: bytes | None = None
    vec_128: list[float] | None = None

    clean_durl = str(crop_data_url or "").strip()
    if clean_durl and "," in clean_durl and ";base64" in clean_durl.split(",", 1)[0]:
        try:
            crop_bytes = base64.b64decode(clean_durl.split(",", 1)[1], validate=True)
        except (ValueError, binascii.Error) as exc:
            raise ValueError(f"Invalid base64 crop_data_url: {exc}") from exc
        if isinstance(client_embedding, list) and len(client_embedding) == EMBEDDING_DIM:
            vec_128 = l2_normalize_128([float(x) for x in client_embedding])
        elif _ensure_cv2_loaded() and crop_bytes:
            arr = np.frombuffer(crop_bytes, dtype=np.uint8)
            bgr = cv2.imdecode(arr, cv2.IMREAD_COLOR)
            if bgr is not None:
                resized = cv2.resize(bgr, (FACE_CROP_SIZE, FACE_CROP_SIZE), interpolation=cv2.INTER_AREA)
                vec_128 = compute_tier2_128d_from_gray112(cv2.cvtColor(resized, cv2.COLOR_BGR2GRAY))

    if (crop_bytes is None or vec_128 is None) and _ensure_cv2_loaded():
        resolved = _resolve_contained_media_path(row)
        if resolved:
            mpath, _ = resolved
            src_bgr = None
            if row["media_type"] == "image":
                src_bgr = _decode_bgr_from_file(mpath)
            else:
                cap = cv2.VideoCapture(str(mpath))
                try:
                    if cap.isOpened():
                        if fsec is not None and fsec > 0:
                            cap.set(cv2.CAP_PROP_POS_MSEC, fsec * 1000.0)
                        ok_r, fr_bgr = cap.read()
                        if ok_r and fr_bgr is not None and fr_bgr.size > 0:
                            src_bgr = fr_bgr
                finally:
                    cap.release()

            if src_bgr is not None and src_bgr.size > 0:
                ih, iw = src_bgr.shape[:2]
                cascades = _get_cv2_cascades()
                crop_112 = _align_and_crop_112_bgr(
                    src_bgr, bx * iw, by * ih, bw * iw, bh * ih, cascades
                )
                _, sface_p = _find_local_onnx_models()
                if sface_p is not None and hasattr(cv2, "FaceRecognizerSF"):
                    try:
                        rec = cv2.FaceRecognizerSF.create(str(sface_p), "")
                        feat = rec.feature(crop_112).flatten().tolist()
                        vec_128 = l2_normalize_128(
                            feat[:EMBEDDING_DIM] if len(feat) >= EMBEDDING_DIM else (feat + [0.0] * (EMBEDDING_DIM - len(feat)))
                        )
                    except Exception:
                        vec_128 = None
                if vec_128 is None:
                    vec_128 = compute_tier2_128d_from_gray112(cv2.cvtColor(crop_112, cv2.COLOR_BGR2GRAY))
                ok_enc, jpg_arr = cv2.imencode(".jpg", crop_112, [int(cv2.IMWRITE_JPEG_QUALITY), 86])
                if ok_enc:
                    crop_bytes = jpg_arr.tobytes()

    if crop_bytes is None or vec_128 is None:
        raise ValueError("Could not extract manual face region crop or 128-D embedding from media.")

    crop_fname = save_face_crop_bytes(media_id, crop_bytes)
    emb_blob = pack_embedding_128(vec_128)
    now = utc_now()
    cur = conn.execute(
        """INSERT INTO media_faces(
               media_id, person_id, assignment_state, frame_sec,
               bbox_x, bbox_y, bbox_w, bbox_h, confidence,
               embedding_dim, embedding_blob, crop_file, detector_tier, created_at
           ) VALUES (?, NULL, 'unassigned', ?, ?, ?, ?, ?, 1.0, ?, ?, ?, 'manual_seed', ?)""",
        (media_id, fsec, bx, by, bw, bh, EMBEDDING_DIM, emb_blob, crop_fname, now),
    )
    face_id = int(cur.lastrowid)

    assigned_person = None
    clean_new_name = " ".join(str(new_person_name or "").splitlines()).strip()
    if (person_id is not None and int(person_id) > 0) or clean_new_name:
        from .face_matching import name_unnamed_face_cluster
        named_res = name_unnamed_face_cluster(
            conn,
            face_ids=[face_id],
            person_id=int(person_id) if (person_id is not None and int(person_id) > 0) else None,
            new_person_name=clean_new_name,
            create_linked_tag=create_linked_tag,
        )
        assigned_person = named_res.get("person")
    else:
        record_user_event(
            conn,
            action_type="manual_face_seeded",
            category="reviews",
            media_id=media_id,
            summary=f"Seeded manual face region #{face_id} on media #{media_id}",
            payload={"face_id": face_id, "bbox": [bx, by, bw, bh], "frame_sec": fsec},
        )

    return {
        "ok": True,
        "face_id": face_id,
        "person": assigned_person,
    }


def stage_local_onnx_model_bytes(
    raw_bytes: bytes,
    original_filename: str = "model.onnx",
    model_role: str = "",
) -> dict[str, Any]:
    """Validate & stage an offline `.onnx` face detector/recognizer weight file into `data/models/` (T-62.1.1)."""
    if not raw_bytes or len(raw_bytes) < 512:
        raise ValueError("Selected .onnx file is too small to be a valid ONNX model (minimum 512 bytes).")
    if len(raw_bytes) > 120 * 1024 * 1024:
        raise ValueError("ONNX model file exceeds the 120 MB local safety cap.")

    head_trim = raw_bytes[:32].lstrip()
    if head_trim.startswith((b"<", b"{", b"[", b"SQLite")):
        raise ValueError("Selected file does not appear to be a binary ONNX protobuf model (.onnx).")
    if raw_bytes[0] != 0x08:
        raise ValueError("Invalid ONNX protobuf header (expected ir_version varint field tag 0x08).")

    import re as _re
    raw_base = Path(original_filename or "model.onnx").name
    safe_base = _re.sub(r"[^A-Za-z0-9._-]+", "_", raw_base).strip("._")
    if not safe_base.lower().endswith(".onnx"):
        safe_base += ".onnx"

    role_clean = str(model_role or "").strip().lower()
    low_name = safe_base.lower()
    if role_clean == "detector" and not any(k in low_name for k in ("yunet", "face_detection", "detector")):
        safe_base = f"face_detection_yunet_{safe_base}"
    elif role_clean == "recognizer" and not any(k in low_name for k in ("sface", "face_recognition", "mobilefacenet", "arcface")):
        safe_base = f"face_recognition_sface_{safe_base}"

    config.MODELS_DIR.mkdir(parents=True, exist_ok=True)
    dest = (config.MODELS_DIR / safe_base).resolve()
    dest.relative_to(config.MODELS_DIR.resolve())

    tmp_path = config.MODELS_DIR / f".tmp_{os.getpid()}_{safe_base}"
    tmp_path.write_bytes(raw_bytes)
    tmp_path.replace(dest)

    return {
        "ok": True,
        "staged_filename": safe_base,
        "staged_path": str(dest),
        "size_bytes": len(raw_bytes),
        "engine": detect_face_engine_capabilities(),
    }


def clear_face_index_cache(
    conn: sqlite3.Connection,
    *,
    preserve_confirmed: bool = True,
) -> dict[str, Any]:
    """Clear auto-detected face cache & reset `face_scan_mtime_ns` for clean re-indexing (T-62.1.2)."""
    with FACE_INDEX_LOCK:
        if FACE_INDEX_STATE["running"]:
            raise ValueError("Pause or cancel the running face indexer before clearing the face cache.")

    if preserve_confirmed:
        del_cur = conn.execute("DELETE FROM media_faces WHERE assignment_state = 'unassigned'")
    else:
        del_cur = conn.execute("DELETE FROM media_faces")
    removed_faces = del_cur.rowcount

    rst_cur = conn.execute("UPDATE media SET face_scan_mtime_ns = NULL WHERE face_scan_mtime_ns IS NOT NULL")
    reset_media = rst_cur.rowcount

    removed_crops = 0
    if config.FACE_CROPS_DIR.is_dir():
        referenced = {
            str(r["crop_file"])
            for r in conn.execute("SELECT crop_file FROM media_faces WHERE crop_file != ''").fetchall()
        }
        for entry in config.FACE_CROPS_DIR.iterdir():
            if entry.is_file() and entry.name not in referenced:
                try:
                    entry.unlink()
                    removed_crops += 1
                except OSError:
                    pass

    from .face_matching import recompute_person_centroids_for_ids
    all_pids = [int(r["id"]) for r in conn.execute("SELECT id FROM persons").fetchall()]
    recompute_person_centroids_for_ids(conn, all_pids)

    record_user_event(
        conn,
        action_type="face_cache_cleared",
        category="system",
        quantity=max(1, removed_faces or reset_media),
        summary=(
            f"Cleared face index cache ({removed_faces} face(s) removed across {reset_media} file(s); "
            f"confirmed faces {'preserved' if preserve_confirmed else 'cleared'})"
        ),
        payload={
            "removed_faces": removed_faces,
            "removed_crops": removed_crops,
            "reset_media": reset_media,
            "preserve_confirmed": preserve_confirmed,
        },
    )
    return {
        "ok": True,
        "removed_faces": removed_faces,
        "removed_crops": removed_crops,
        "reset_media": reset_media,
        "preserve_confirmed": preserve_confirmed,
    }
