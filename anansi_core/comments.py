"""Username-attributed media comments & video timestamp notes (Feature F-32)."""

from __future__ import annotations

import sqlite3
from typing import Any

from .db import utc_now
from .users import ensure_user_exists, get_active_username, record_user_event


def _format_ts(sec: float | None) -> str:
    if sec is None:
        return ""
    total = max(0, int(sec))
    return f"{total // 60}:{total % 60:02d}"


def load_comment_counts_for_media_ids(
    conn: sqlite3.Connection, media_ids: list[int]
) -> dict[int, int]:
    """Batch-load comment counts keyed by media_id for Library & Collections cards."""
    if not media_ids:
        return {}
    clean_ids = sorted({int(m) for m in media_ids})
    out: dict[int, int] = {}
    for off in range(0, len(clean_ids), 800):
        chunk = clean_ids[off: off + 800]
        ph = ",".join("?" for _ in chunk)
        for r in conn.execute(
            f"SELECT media_id, COUNT(*) AS cnt FROM media_comments WHERE media_id IN ({ph}) GROUP BY media_id",
            chunk,
        ).fetchall():
            out[int(r["media_id"])] = int(r["cnt"])
    return out


def list_comments_for_media(conn: sqlite3.Connection, media_id: int) -> list[dict[str, Any]]:
    """Return chronological username-attributed comments for `media_id`."""
    rows = conn.execute(
        """SELECT id, media_id, username, comment_text, video_time_sec, created_at, updated_at
           FROM media_comments
           WHERE media_id = ?
           ORDER BY id ASC""",
        (media_id,),
    ).fetchall()
    return [dict(r) for r in rows]


def create_media_comment(
    conn: sqlite3.Connection,
    *,
    media_id: int,
    comment_text: str,
    username: str | None = None,
    video_time_sec: float | None = None,
) -> dict[str, Any]:
    """Create a username-attributed comment (registering new usernames automatically, US-32.1)."""
    clean_text = str(comment_text or "").strip()
    if not clean_text:
        raise ValueError("Comment text cannot be empty.")
    if len(clean_text) > 2000:
        raise ValueError("Comment must be 2,000 characters or fewer.")

    mrow = conn.execute(
        "SELECT id, display_name, filename, media_type FROM media WHERE id = ? AND missing = 0 AND recycled = 0",
        (media_id,),
    ).fetchone()
    if not mrow:
        raise LookupError("Active media file was not found.")

    raw_user = (username or "").strip() or get_active_username(conn)
    user_obj = ensure_user_exists(conn, raw_user)
    author = user_obj["username"]

    clean_sec: float | None = None
    if video_time_sec is not None and mrow["media_type"] == "video":
        val = float(video_time_sec)
        if val >= 0:
            clean_sec = round(val, 2)

    now = utc_now()
    cur = conn.execute(
        """INSERT INTO media_comments(
               media_id, username, comment_text, video_time_sec, created_at, updated_at
           ) VALUES (?, ?, ?, ?, ?, ?)""",
        (media_id, author, clean_text, clean_sec, now, now),
    )
    cid = int(cur.lastrowid)
    ts_note = f" at {_format_ts(clean_sec)}" if clean_sec is not None else ""
    title = mrow["display_name"] or mrow["filename"]
    record_user_event(
        conn,
        action_type="comment_added",
        category="comments",
        media_id=media_id,
        summary=f"Commented on “{title}”{ts_note}: “{clean_text[:72]}”",
        payload={"comment_id": cid, "video_time_sec": clean_sec},
        username_override=author,
    )
    row = conn.execute("SELECT * FROM media_comments WHERE id = ?", (cid,)).fetchone()
    return dict(row)


def update_media_comment(
    conn: sqlite3.Connection,
    *,
    comment_id: int,
    comment_text: str,
    username: str | None = None,
) -> dict[str, Any]:
    """Edit an existing media comment and log to `user_history`."""
    existing = conn.execute("SELECT * FROM media_comments WHERE id = ?", (comment_id,)).fetchone()
    if not existing:
        raise LookupError(f"Comment #{comment_id} was not found.")

    clean_text = str(comment_text or "").strip()
    if not clean_text:
        raise ValueError("Comment text cannot be empty.")
    if len(clean_text) > 2000:
        raise ValueError("Comment must be 2,000 characters or fewer.")

    author = existing["username"]
    if username and username.strip():
        author = ensure_user_exists(conn, username.strip())["username"]

    now = utc_now()
    conn.execute(
        "UPDATE media_comments SET username = ?, comment_text = ?, updated_at = ? WHERE id = ?",
        (author, clean_text, now, comment_id),
    )
    media_id = int(existing["media_id"])
    record_user_event(
        conn,
        action_type="comment_edited",
        category="comments",
        media_id=media_id,
        summary=f"Edited comment #{comment_id} on media #{media_id}",
        payload={"comment_id": comment_id},
        username_override=author,
    )
    row = conn.execute("SELECT * FROM media_comments WHERE id = ?", (comment_id,)).fetchone()
    return dict(row)


def delete_media_comment(conn: sqlite3.Connection, comment_id: int) -> dict[str, Any]:
    """Delete a media comment and log to `user_history`."""
    existing = conn.execute("SELECT * FROM media_comments WHERE id = ?", (comment_id,)).fetchone()
    if not existing:
        raise LookupError(f"Comment #{comment_id} was not found.")

    media_id = int(existing["media_id"])
    author = existing["username"]
    conn.execute("DELETE FROM media_comments WHERE id = ?", (comment_id,))
    record_user_event(
        conn,
        action_type="comment_deleted",
        category="comments",
        media_id=media_id,
        summary=f"Deleted comment #{comment_id} on media #{media_id}",
        payload={"comment_id": comment_id},
        username_override=author,
    )
    return {"ok": True, "deleted_id": comment_id, "media_id": media_id}
