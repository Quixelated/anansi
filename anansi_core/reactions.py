"""Heart reactions, custom Unicode emoji reactions & single/bulk Favorites."""

from __future__ import annotations

import sqlite3
from typing import Any

from .db import record_action


def validate_emoji_token(raw_emoji: Any) -> str:
    """Validate a user-selected Unicode emoji reaction token (F-02)."""
    if not isinstance(raw_emoji, str):
        raise ValueError("Emoji must be text.")
    emoji = raw_emoji.strip()
    if not emoji:
        raise ValueError("Choose or enter an emoji first.")
    if len(emoji) > 16:
        raise ValueError("Reaction token is too long (maximum 16 characters).")
    if any(ord(ch) < 32 or ch.isspace() for ch in emoji):
        raise ValueError("Reaction must be a single emoji without spaces.")
    return emoji


def load_reactions_for_media_ids(
    conn: sqlite3.Connection, media_ids: list[int]
) -> dict[int, list[dict[str, Any]]]:
    """Batch-load non-zero custom emoji reactions keyed by media_id."""
    if not media_ids:
        return {}
    clean_ids = sorted({int(m) for m in media_ids})
    rows: list[sqlite3.Row] = []
    for off in range(0, len(clean_ids), 800):
        chunk = clean_ids[off: off + 800]
        placeholders = ",".join("?" for _ in chunk)
        rows.extend(
            conn.execute(
                f"SELECT media_id, emoji, count FROM media_reactions "
                f"WHERE count > 0 AND media_id IN ({placeholders}) "
                f"ORDER BY count DESC, emoji ASC",
                chunk,
            ).fetchall()
        )
    grouped: dict[int, list[dict[str, Any]]] = {}
    for row in rows:
        grouped.setdefault(int(row["media_id"]), []).append(
            {"emoji": row["emoji"], "count": int(row["count"])}
        )
    return grouped


def bulk_update_favorites(
    conn: sqlite3.Connection,
    media_ids: list[int],
    is_favorite: bool,
) -> dict[str, Any]:
    """Set or clear Favorite status across multiple media items atomically (Feature F-20)."""
    clean_ids = sorted({int(x) for x in media_ids})
    if not clean_ids:
        raise ValueError("Select at least one media item first.")

    ph = ",".join("?" for _ in clean_ids)
    rows = conn.execute(
        f"SELECT id, is_favorite FROM media WHERE id IN ({ph}) AND missing = 0 AND recycled = 0",
        clean_ids,
    ).fetchall()
    if not rows:
        raise LookupError("None of the selected media items are active in the library.")

    desired_int = 1 if is_favorite else 0
    changes: list[dict[str, Any]] = []
    for row in rows:
        mid = int(row["id"])
        before = bool(row["is_favorite"])
        if before != is_favorite:
            conn.execute("UPDATE media SET is_favorite = ? WHERE id = ?", (desired_int, mid))
            changes.append({"media_id": mid, "before": before, "after": is_favorite})

    if changes:
        record_action(conn, "multi_media_favorites", {"changes": changes})

    return {
        "ok": True,
        "is_favorite": is_favorite,
        "selected_count": len(rows),
        "updated_files_count": len(changes),
    }
