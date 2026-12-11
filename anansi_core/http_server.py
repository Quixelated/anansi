"""Loopback-only HTTP transport, CSP headers, static/thumbnail serving & Range streaming (F-22)."""

from __future__ import annotations

import errno
import json
import re
import sqlite3
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import quote, unquote, urlsplit

from . import config
from .api_get import GetApiMixin
from .api_post_media import PostMediaMixin
from .api_post_tags import PostTagsSettingsMixin
from .api_tracker import TrackerApiMixin
from .config import resolve_mime_type
from .db import db_session
from .db_importer import import_sqlite_database, stage_uploaded_sqlite_bytes
from .face_engine import stage_local_onnx_model_bytes
from .molt_launcher import stage_uploaded_old_version_file, stage_uploaded_version_zip
from .users import record_user_event
from .recycle import is_inside_recycle_dir


def json_body(handler: BaseHTTPRequestHandler) -> dict[str, Any]:
    """Read a small JSON request body, rejecting unexpectedly large payloads."""
    length_text = handler.headers.get("Content-Length", "0")
    try:
        length = int(length_text)
    except ValueError:
        raise ValueError("Invalid Content-Length header.")
    if length < 0 or length > 15_000_000:
        raise ValueError("Request body is too large.")
    raw = handler.rfile.read(length) if length else b"{}"
    try:
        value = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError("Request body must be valid UTF-8 JSON.") from exc
    if not isinstance(value, dict):
        raise ValueError("Request body must be a JSON object.")
    return value


# ---------------------------------------------------------------------------
# HTTP server: local API, static UI, and safe media streaming
# ---------------------------------------------------------------------------

_DISCONNECT_ERRNOS: set[int] = {
    code
    for name in ("EPIPE", "ECONNRESET", "ECONNABORTED", "ENOTCONN", "ESHUTDOWN")
    for code in (getattr(errno, name, None),)
    if isinstance(code, int)
}
_DISCONNECT_WINERRORS: set[int] = {10053, 10054, 10057, 10058}


def is_client_disconnect_error(exc: BaseException) -> bool:
    """Return True when `exc` is an expected client-side socket abort/reset (Bug B-005).

    During HTML5 `<video>` byte-range seeking and perceptual frame indexing,
    browsers routinely abort in-flight `206 Partial Content` streams as soon as
    the target frame is decoded. On Windows (Python 3.13 Winsock), this raises
    `ConnectionAbortedError` (`[WinError 10053]`) or `ConnectionResetError`
    (`[WinError 10054]`); on POSIX it raises `BrokenPipeError` or `ECONNRESET`.
    """
    if isinstance(exc, ConnectionError):
        return True
    if isinstance(exc, OSError):
        if getattr(exc, "winerror", None) in _DISCONNECT_WINERRORS:
            return True
        if getattr(exc, "errno", None) in _DISCONNECT_ERRNOS:
            return True
    return False


class AnansiThreadingHTTPServer(ThreadingHTTPServer):
    """Loopback ThreadingHTTPServer that silences normal client-aborted socket tracebacks."""

    daemon_threads = True

    def handle_error(self, request: Any, client_address: Any) -> None:
        exc = sys.exc_info()[1]
        if exc is not None and is_client_disconnect_error(exc):
            return
        super().handle_error(request, client_address)




class AnansiHandler(GetApiMixin, PostTagsSettingsMixin, PostMediaMixin, TrackerApiMixin, BaseHTTPRequestHandler):
    """HTTP handler for the local-only anansi application."""

    server_version = f"anansi/{config.APP_VERSION}"
    protocol_version = "HTTP/1.1"

    def handle_one_request(self) -> None:
        """Process one HTTP request while quietly closing client-aborted sockets (Bug B-005)."""
        try:
            super().handle_one_request()
        except OSError as exc:
            if is_client_disconnect_error(exc):
                self.close_connection = True
                return
            raise

    def log_message(self, format_string: str, *args: Any) -> None:
        # Keep a small console log useful for troubleshooting without dumping
        # media contents or request bodies.
        print(f"[{self.log_date_time_string()}] {format_string % args}")

    def _is_local_request(self) -> bool:
        """Reject non-loopback clients and unexpected Host headers."""
        try:
            peer_is_loopback = self.client_address[0] in {"127.0.0.1", "::1"}
            host = self.headers.get("Host", "").split(":", 1)[0].lower()
            host_is_local = host in {"127.0.0.1", "localhost"}
            if not (peer_is_loopback and host_is_local):
                self._send_json(403, {"error": "This application accepts local requests only."})
                return False

            # When the browser supplies an Origin header, require it to match
            # the local application host. No permissive CORS headers are sent.
            origin = self.headers.get("Origin")
            if origin:
                origin_host = urlsplit(origin).hostname
                if origin_host not in {"127.0.0.1", "localhost"}:
                    self._send_json(403, {"error": "Cross-origin requests are not accepted."})
                    return False
            return True
        except Exception:
            self._send_json(403, {"error": "Local request validation failed."})
            return False

    def _send_headers(self, status: int, content_type: str, length: int) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(length))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cache-Control", "no-store")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; img-src 'self' data: blob:; media-src 'self' blob:; "
            "style-src 'self'; script-src 'self'; connect-src 'self'; "
            "object-src 'none'; base-uri 'none'; frame-ancestors 'none'",
        )
        self.end_headers()

    def _send_json(self, status: int, payload: dict[str, Any]) -> None:
        t_start = getattr(self, "_req_t0", None)
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self._send_headers(status, "application/json; charset=utf-8", len(body))
        self.wfile.write(body)
        if t_start is not None:
            import time as _time
            from .startup_profiler import record_boot_api_timing
            record_boot_api_timing(self.path.split("?", 1)[0], (_time.perf_counter() - t_start) * 1000.0, status)

    def _read_path_id(self, path: str, prefix: str, suffix: str = "") -> int | None:
        if not path.startswith(prefix) or not path.endswith(suffix):
            return None
        middle = path[len(prefix): len(path) - len(suffix) if suffix else None]
        if not middle.isdigit():
            return None
        return int(middle)

    def _read_storyboard_thumb_ids(self, path: str) -> tuple[int, int] | None:
        if not path.startswith("/thumbnails/"):
            return None
        tail = path[len("/thumbnails/"):]
        parts = tail.split("/")
        if len(parts) == 2 and parts[0].isdigit() and parts[1].isdigit():
            return int(parts[0]), int(parts[1])
        return None

    def do_HEAD(self) -> None:  # noqa: N802
        if not self._is_local_request():
            return
        parsed = urlsplit(self.path)
        path = unquote(parsed.path)
        sb_ids = self._read_storyboard_thumb_ids(path)
        if sb_ids is not None:
            self._serve_thumbnail(sb_ids[0], slot_index=sb_ids[1], head_only=True)
            return
        face_crop_id = self._read_path_id(path, "/face-crops/")
        if face_crop_id is not None:
            self._serve_face_crop(face_crop_id, head_only=True)
            return
        thumb_media_id = self._read_path_id(path, "/thumbnails/")
        if thumb_media_id is not None:
            self._serve_thumbnail(thumb_media_id, head_only=True)
            return
        media_id = self._read_path_id(path, "/media/")
        if media_id is not None:
            self._stream_media(media_id, head_only=True)
        else:
            rel_head = "index.html" if path in {"", "/"} else ("silkloom.html" if path in {"/luum", "/luum/", "/silkloom", "/silkloom/"} else ("arcade_spike.html" if path in {"/arcade-spike", "/arcade-spike/"} else path.lstrip("/")))
            candidate = (config.STATIC_DIR / rel_head).resolve()
            try:
                candidate.relative_to(config.STATIC_DIR.resolve())
                if candidate.is_file():
                    content_type = resolve_mime_type(candidate.name)
                    if candidate.suffix.lower() in {".html", ".css", ".js", ".svg"}:
                        content_type += "; charset=utf-8"
                    self._send_headers(200, content_type, candidate.stat().st_size)
                    return
            except (ValueError, OSError):
                pass
            self._send_json(404, {"error": "Not found."})

    def do_POST(self) -> None:  # noqa: N802
        """Validate loopback origin, parse JSON or binary upload body, and dispatch POST routes."""
        if not self._is_local_request():
            return
        path = unquote(urlsplit(self.path).path)
        try:
            if path == "/api/molt/stage-old-file":
                length_text = self.headers.get("Content-Length", "0")
                try:
                    length = int(length_text)
                except ValueError as exc:
                    raise ValueError("Invalid Content-Length header.") from exc
                if length < 64 or length > 250 * 1024 * 1024:
                    raise ValueError("Old-version file must be between 64 bytes and 250 MB.")
                raw_old = self.rfile.read(length)
                orig_name = unquote(self.headers.get("X-Filename", "old_version.sqlite3"))
                staged_src = stage_uploaded_old_version_file(raw_old, original_filename=orig_name)
                self._send_json(200, {"ok": True, "source": staged_src})
                return

            if path == "/api/molt/stage-zip":
                length_text = self.headers.get("Content-Length", "0")
                try:
                    length = int(length_text)
                except ValueError as exc:
                    raise ValueError("Invalid Content-Length header.") from exc
                if length < 64 or length > 250 * 1024 * 1024:
                    raise ValueError("Version .zip file must be between 64 bytes and 250 MB.")
                raw_zip = self.rfile.read(length)
                orig_name = unquote(self.headers.get("X-Filename", "anansi-upgrade.zip"))
                staged = stage_uploaded_version_zip(raw_zip, original_filename=orig_name)
                self._send_json(200, {"ok": True, "candidate": staged})
                return

            if path == "/api/people/models-upload":
                length_text = self.headers.get("Content-Length", "0")
                try:
                    length = int(length_text)
                except ValueError as exc:
                    raise ValueError("Invalid Content-Length header.") from exc
                if length < 512 or length > 120 * 1024 * 1024:
                    raise ValueError("ONNX model file must be between 512 bytes and 120 MB.")
                raw_onnx = self.rfile.read(length)
                orig_name = unquote(self.headers.get("X-Filename", "model.onnx"))
                role_hint = unquote(self.headers.get("X-Model-Role", "")).strip()
                res = stage_local_onnx_model_bytes(raw_onnx, original_filename=orig_name, model_role=role_hint)
                with db_session() as conn:
                    record_user_event(
                        conn,
                        action_type="onnx_model_staged",
                        category="system",
                        summary=f"Staged offline ONNX face model “{res['staged_filename']}” ({res['size_bytes']:,} bytes) -> {res['engine']['active_tier']}",
                        payload={"filename": res["staged_filename"], "size_bytes": res["size_bytes"], "active_tier": res["engine"]["active_tier"]},
                    )
                self._send_json(200, res)
                return

            if path == "/api/db/import-upload":
                length_text = self.headers.get("Content-Length", "0")
                try:
                    length = int(length_text)
                except ValueError as exc:
                    raise ValueError("Invalid Content-Length header.") from exc
                if length < 100 or length > 250_000_000:
                    raise ValueError("SQLite database file must be between 100 bytes and 250 MB.")
                raw_db = self.rfile.read(length)
                orig_name = unquote(self.headers.get("X-Filename", "imported.sqlite3"))
                thumbs_dir = unquote(self.headers.get("X-Thumbnails-Dir", "")).strip()
                staged_path = stage_uploaded_sqlite_bytes(raw_db, original_filename=orig_name)
                with db_session() as conn:
                    res = import_sqlite_database(
                        conn,
                        str(staged_path),
                        thumbnails_dir_override=thumbs_dir,
                        is_startup_auto=False,
                    )
                self._send_json(200, res)
                return

            body = json_body(self)
            if path.startswith("/api/tracker") and self._handle_tracker_post(path, body):
                return
            if self._handle_tags_and_settings_post(path, body):
                return
            if self._handle_media_post(path, body):
                return
            self._send_json(404, {"error": "Unknown API endpoint."})
        except LookupError as exc:
            self._send_json(404, {"error": str(exc)})
        except (ValueError, sqlite3.Error) as exc:
            self._send_json(400, {"error": str(exc)})

    def _serve_thumbnail(self, media_id: int, slot_index: int | None = None, head_only: bool = False) -> None:
        """Serve a locally stored primary or storyboard video thumbnail from data/thumbnails/."""
        with db_session() as conn:
            if slot_index is not None:
                row = conn.execute(
                    """SELECT mt.thumbnail_file
                       FROM media_thumbnails mt
                       JOIN media m ON m.id = mt.media_id
                       WHERE mt.media_id = ? AND mt.slot_index = ? AND m.missing = 0""",
                    (media_id, slot_index),
                ).fetchone()
            else:
                row = conn.execute(
                    "SELECT thumbnail_file FROM media WHERE id = ? AND missing = 0",
                    (media_id,),
                ).fetchone()
        if not row or not row["thumbnail_file"]:
            self._send_json(404, {"error": "Thumbnail not found."})
            return

        candidate = (config.THUMBNAILS_DIR / str(row["thumbnail_file"])).resolve()
        try:
            candidate.relative_to(config.THUMBNAILS_DIR.resolve())
        except ValueError:
            self._send_json(404, {"error": "Thumbnail not found."})
            return
        if not candidate.is_file():
            self._send_json(404, {"error": "Thumbnail file is missing on disk."})
            return

        content_type = resolve_mime_type(candidate.name)
        body = candidate.read_bytes()
        self._send_headers(200, content_type, len(body))
        if not head_only:
            self.wfile.write(body)

    def _serve_face_crop(self, face_id: int, head_only: bool = False) -> None:
        """Serve a locally stored 112x112 face crop from data/thumbnails/faces/ (T-59.1.2)."""
        with db_session() as conn:
            row = conn.execute(
                """SELECT mf.crop_file
                   FROM media_faces mf
                   JOIN media m ON m.id = mf.media_id
                   WHERE mf.id = ? AND m.missing = 0""",
                (face_id,),
            ).fetchone()
        if not row or not row["crop_file"]:
            self._send_json(404, {"error": "Face crop not found."})
            return

        candidate = (config.FACE_CROPS_DIR / str(row["crop_file"])).resolve()
        try:
            candidate.relative_to(config.FACE_CROPS_DIR.resolve())
        except ValueError:
            self._send_json(404, {"error": "Face crop not found."})
            return
        if not candidate.is_file():
            self._send_json(404, {"error": "Face crop file is missing on disk."})
            return

        content_type = resolve_mime_type(candidate.name)
        body = candidate.read_bytes()
        self._send_headers(200, content_type, len(body))
        if not head_only:
            self.wfile.write(body)

    def _serve_static(self, request_path: str) -> None:
        """Serve files only from the bundled static directory."""
        relative = "index.html" if request_path in {"", "/"} else ("silkloom.html" if request_path in {"/luum", "/luum/", "/silkloom", "/silkloom/"} else ("arcade_spike.html" if request_path in {"/arcade-spike", "/arcade-spike/"} else request_path.lstrip("/")))
        candidate = (config.STATIC_DIR / relative).resolve()
        try:
            candidate.relative_to(config.STATIC_DIR.resolve())
        except ValueError:
            self._send_json(404, {"error": "Not found."})
            return
        if not candidate.is_file():
            self._send_json(404, {"error": "Not found."})
            return
        content_type = resolve_mime_type(candidate.name)
        if candidate.suffix.lower() in {".html", ".css", ".js", ".svg"}:
            content_type += "; charset=utf-8"
        body = candidate.read_bytes()
        self._send_headers(200, content_type, len(body))
        self.wfile.write(body)

    def _stream_media(self, media_id: int, head_only: bool = False) -> None:
        """Stream a cataloged file, including HTTP byte ranges for video seek.

        The browser cannot ask the server to read an arbitrary path. It can
        request only a numeric media ID already in the SQLite catalog. Before
        opening the file, the server verifies that its resolved path remains
        beneath the root that was scanned (protecting against changed symlinks).
        """
        with db_session() as conn:
            row = conn.execute(
                "SELECT path, root_path, extension, recycled FROM media WHERE id = ? AND missing = 0",
                (media_id,),
            ).fetchone()
        if not row:
            self._send_json(404, {"error": "Media file not found."})
            return

        try:
            file_path = Path(row["path"]).resolve(strict=True)
            if int(row["recycled"] or 0) == 1:
                if not is_inside_recycle_dir(file_path, str(row["root_path"])):
                    raise ValueError("Recycled file outside quarantine directory")
            else:
                root = Path(row["root_path"]).resolve(strict=True)
                file_path.relative_to(root)
            if not file_path.is_file():
                raise OSError("Not a regular file")
            file_size = file_path.stat().st_size
        except (OSError, ValueError, RuntimeError):
            self._send_json(404, {"error": "The file is no longer available inside its scanned folder. Run a scan to refresh the catalog."})
            return

        mime_type = resolve_mime_type(row["extension"].lower())

        range_header = self.headers.get("Range")
        start = 0
        end = max(0, file_size - 1)
        status = 200

        if range_header and file_size:
            match = re.fullmatch(r"bytes=(\d*)-(\d*)", range_header.strip())
            if not match:
                self.send_response(416)
                self.send_header("Content-Range", f"bytes */{file_size}")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            first, last = match.groups()
            if first:
                start = int(first)
                end = int(last) if last else end
            else:
                # Suffix range, e.g. bytes=-500, means the final 500 bytes.
                suffix_length = int(last or 0)
                start = max(0, file_size - suffix_length)
            if start >= file_size or end < start:
                self.send_response(416)
                self.send_header("Content-Range", f"bytes */{file_size}")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            end = min(end, file_size - 1)
            status = 206

        content_length = max(0, end - start + 1)
        try:
            self.send_response(status)
            self.send_header("Content-Type", mime_type)
            self.send_header("Content-Length", str(content_length))
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Cache-Control", "no-store")
            if status == 206:
                self.send_header("Content-Range", f"bytes {start}-{end}/{file_size}")
            self.send_header(
                "Content-Disposition",
                "inline; filename*=UTF-8''" + quote(file_path.name),
            )
            self.end_headers()

            if head_only or content_length == 0:
                return

            with file_path.open("rb") as media_file:
                media_file.seek(start)
                remaining = content_length
                while remaining > 0:
                    chunk = media_file.read(min(64 * 1024, remaining))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    remaining -= len(chunk)
        except OSError as exc:
            if is_client_disconnect_error(exc):
                # Normal when the browser aborts an open-ended 206 Range stream
                # after decoding a sought keyframe (e.g. WinError 10053 on Windows).
                self.close_connection = True
                return
            raise




MediaTaggerHandler = AnansiHandler
