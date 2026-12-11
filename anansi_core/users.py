"""Passwordless User Accounts, Anansi Folklore Generator & User History Ledger (F-31, F-33)."""

from __future__ import annotations

import json
import random
import sqlite3
from typing import Any

from . import config
from .db import get_setting, set_setting, utc_now

AVATAR_PALETTE = [
    "#8b9cff", "#f0b965", "#75d7ae", "#ef8d93",
    "#58a6ff", "#b67bff", "#e89c6d", "#63d2d6",
]

# 100% local Akan / Ashanti / Caribbean Anansi folkloric motifs for username generation (US-31.2)
FOLKLORE_PREFIXES = [
    "Kwaku", "Anansi", "Nyame", "Osebo", "Onini", "Mmoboro",
    "Mmoatia", "Sankofa", "Adinkra", "Kente", "Ashanti", "Akan",
    "Golden", "Sky", "Silk", "Calabash", "Story", "Wisdom",
]
FOLKLORE_NOUNS = [
    "Weaver", "Spinner", "Thread", "Loom", "Web", "Gourd",
    "Pot", "Trickster", "Storyteller", "Keeper", "Talisman", "Drum",
    "Lantern", "Pathfinder", "Archivist", "Voyager",
]


def _pick_avatar_color(username: str) -> str:
    idx = sum(ord(ch) for ch in username) % len(AVATAR_PALETTE)
    return AVATAR_PALETTE[idx]


def ensure_user_exists(conn: sqlite3.Connection, raw_username: str) -> dict[str, Any]:
    """Ensure `raw_username` exists in `users` and update `last_active_at`."""
    username = str(raw_username or "").strip()
    if not username:
        raise ValueError("Username cannot be empty.")
    if len(username) > 48:
        raise ValueError("Username must be 48 characters or fewer.")
    if any(ord(ch) < 32 for ch in username):
        raise ValueError("Username cannot contain control characters.")

    now = utc_now()
    existing = conn.execute(
        "SELECT id, username, avatar_color, created_at, last_active_at FROM users WHERE username = ? COLLATE NOCASE",
        (username,),
    ).fetchone()
    if existing:
        conn.execute(
            "UPDATE users SET last_active_at = ? WHERE id = ?",
            (now, int(existing["id"])),
        )
        return {
            "id": int(existing["id"]),
            "username": existing["username"],
            "avatar_color": existing["avatar_color"],
            "created_at": existing["created_at"],
            "last_active_at": now,
        }

    color = _pick_avatar_color(username)
    cur = conn.execute(
        "INSERT INTO users(username, avatar_color, created_at, last_active_at) VALUES (?, ?, ?, ?)",
        (username, color, now, now),
    )
    return {
        "id": int(cur.lastrowid),
        "username": username,
        "avatar_color": color,
        "created_at": now,
        "last_active_at": now,
    }


def get_active_username(conn: sqlite3.Connection) -> str:
    """Return the currently authenticated local username."""
    uname = get_setting(conn, "active_username", config.DEFAULT_USERNAME).strip()
    return uname or config.DEFAULT_USERNAME


def set_active_user(conn: sqlite3.Connection, raw_username: str) -> dict[str, Any]:
    """Authenticate/switch the active local username (passwordless, US-31.1)."""
    prev_user = get_active_username(conn)
    user_obj = ensure_user_exists(conn, raw_username)
    set_setting(conn, "active_username", user_obj["username"])
    if prev_user.lower() != user_obj["username"].lower():
        record_user_event(
            conn,
            action_type="user_switched",
            category="account",
            summary=f"Switched active user from “{prev_user}” to “{user_obj['username']}”",
            payload={"from_user": prev_user, "to_user": user_obj["username"]},
            username_override=user_obj["username"],
        )
    return user_obj


def list_users(conn: sqlite3.Connection) -> dict[str, Any]:
    """Return active username and all previously entered usernames with activity counts."""
    active_uname = get_active_username(conn)
    ensure_user_exists(conn, active_uname)
    rows = conn.execute(
        """SELECT u.id, u.username, u.avatar_color, u.created_at, u.last_active_at,
                  (SELECT COUNT(*) FROM user_history uh WHERE uh.username = u.username COLLATE NOCASE) AS event_count
           FROM users u
           ORDER BY u.last_active_at DESC, u.username COLLATE NOCASE ASC"""
    ).fetchall()
    return {
        "active_username": active_uname,
        "users": [dict(r) for r in rows],
    }


def generate_folklore_usernames(conn: sqlite3.Connection, count: int = 5) -> list[str]:
    """Generate unique Anansi/Akan/Caribbean folkloric usernames (US-31.2)."""
    existing = {
        str(r["username"]).lower()
        for r in conn.execute("SELECT username FROM users").fetchall()
    }
    rng = random.SystemRandom()
    results: list[str] = []
    attempts = 0
    while len(results) < count and attempts < 200:
        attempts += 1
        p = rng.choice(FOLKLORE_PREFIXES)
        n = rng.choice(FOLKLORE_NOUNS)
        if p.lower() == n.lower():
            continue
        suffix = rng.randint(10, 99) if attempts > 30 else ""
        cand = f"{p}{n}{suffix}"
        if cand.lower() not in existing and cand.lower() not in {x.lower() for x in results}:
            results.append(cand)
    return results


def record_user_event(
    conn: sqlite3.Connection,
    *,
    action_type: str,
    category: str,
    summary: str,
    media_id: int | None = None,
    tag_id: int | None = None,
    reaction_emoji: str = "",
    quantity: int = 1,
    payload: dict[str, Any] | None = None,
    username_override: str | None = None,
) -> int:
    """Append an attributed activity record to `user_history` (Feature F-33 & CS-08)."""
    uname = (username_override or get_active_username(conn)).strip() or config.DEFAULT_USERNAME
    ensure_user_exists(conn, uname)
    now = utc_now()
    encoded_payload = json.dumps(payload or {}, separators=(",", ":"), ensure_ascii=False)
    cur = conn.execute(
        """INSERT INTO user_history(
               username, action_type, category, media_id, tag_id,
               reaction_emoji, quantity, summary, payload_json, created_at
           ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            uname,
            action_type,
            category,
            media_id,
            tag_id,
            reaction_emoji,
            int(quantity),
            summary,
            encoded_payload,
            now,
        ),
    )
    return int(cur.lastrowid)


def get_user_history_summary(
    conn: sqlite3.Connection,
    username: str | None = None,
) -> dict[str, Any]:
    """Compute comprehensive user activity metrics: files reviewed, tags added,
    and hearts/custom emojis left per video & image (Feature F-33: US-33.1 & US-33.2).
    """
    target_user = (username or "").strip()
    user_clause = " WHERE uh.username = ? COLLATE NOCASE" if target_user else " WHERE 1=1"
    args: list[Any] = [target_user] if target_user else []

    # 1. Files reviewed (distinct files & total review sessions)
    rev_row = conn.execute(
        f"""SELECT COUNT(DISTINCT uh.media_id) AS distinct_files,
                   COALESCE(SUM(uh.quantity), 0) AS total_reviews
            FROM user_history uh{user_clause}
              AND uh.action_type = 'media_reviewed' AND uh.media_id IS NOT NULL""",
        args,
    ).fetchone()

    # 2. Tags added & removed
    tag_add_row = conn.execute(
        f"""SELECT COALESCE(SUM(uh.quantity), 0) AS n
            FROM user_history uh{user_clause} AND uh.action_type = 'tag_added'""",
        args,
    ).fetchone()
    tag_rem_row = conn.execute(
        f"""SELECT COALESCE(SUM(uh.quantity), 0) AS n
            FROM user_history uh{user_clause} AND uh.action_type = 'tag_removed'""",
        args,
    ).fetchone()

    # 3. Reactions left (hearts + custom emojis)
    heart_row = conn.execute(
        f"""SELECT COALESCE(SUM(uh.quantity), 0) AS total_hearts,
                   COUNT(DISTINCT uh.media_id) AS media_hearted
            FROM user_history uh{user_clause} AND uh.action_type = 'heart_added'""",
        args,
    ).fetchone()
    emoji_row = conn.execute(
        f"""SELECT COALESCE(SUM(uh.quantity), 0) AS total_emojis,
                   COUNT(DISTINCT uh.media_id) AS media_emojied
            FROM user_history uh{user_clause} AND uh.action_type = 'emoji_added'""",
        args,
    ).fetchone()

    # 4. Additional tracked actions (favorites, renames, thumbnails, duplicates, recycle)
    fav_row = conn.execute(
        f"""SELECT COALESCE(SUM(uh.quantity), 0) AS n
            FROM user_history uh{user_clause} AND uh.action_type = 'favorite_added'""",
        args,
    ).fetchone()
    ren_row = conn.execute(
        f"""SELECT COALESCE(SUM(uh.quantity), 0) AS n
            FROM user_history uh{user_clause} AND uh.category = 'renames'""",
        args,
    ).fetchone()
    cmt_row = conn.execute(
        f"""SELECT COALESCE(SUM(uh.quantity), 0) AS n
            FROM user_history uh{user_clause} AND uh.action_type = 'comment_added'""",
        args,
    ).fetchone()
    total_events_row = conn.execute(
        f"SELECT COUNT(*) AS n FROM user_history uh{user_clause}",
        args,
    ).fetchone()

    # 5. Per-video & per-image breakdown of reactions left by user(s) (US-33.2)
    reacted_media_rows = conn.execute(
        f"""SELECT uh.media_id,
                   COALESCE(m.display_name, m.filename, 'Deleted media #' || uh.media_id) AS title,
                   COALESCE(m.filename, '') AS filename,
                   COALESCE(m.media_type, 'video') AS media_type,
                   COALESCE(m.missing, 1) AS missing,
                   COALESCE(m.recycled, 0) AS recycled,
                   SUM(CASE WHEN uh.action_type = 'heart_added' THEN uh.quantity ELSE 0 END) AS hearts_left,
                   SUM(CASE WHEN uh.action_type = 'emoji_added' THEN uh.quantity ELSE 0 END) AS emojis_left,
                   MAX(uh.created_at) AS last_reacted_at
            FROM user_history uh
            LEFT JOIN media m ON m.id = uh.media_id
            {user_clause}
              AND uh.action_type IN ('heart_added', 'emoji_added')
              AND uh.media_id IS NOT NULL
            GROUP BY uh.media_id
            HAVING (hearts_left + emojis_left) > 0
            ORDER BY (hearts_left + emojis_left) DESC, last_reacted_at DESC
            LIMIT 100""",
        args,
    ).fetchall()

    # Attach exact emoji breakdown per reacted file
    emoji_detail_rows = conn.execute(
        f"""SELECT uh.media_id, uh.reaction_emoji, SUM(uh.quantity) AS cnt
            FROM user_history uh{user_clause}
              AND uh.action_type = 'emoji_added'
              AND uh.media_id IS NOT NULL
              AND uh.reaction_emoji != ''
            GROUP BY uh.media_id, uh.reaction_emoji
            ORDER BY cnt DESC, uh.reaction_emoji ASC""",
        args,
    ).fetchall()
    emojis_by_mid: dict[int, list[dict[str, Any]]] = {}
    for er in emoji_detail_rows:
        emojis_by_mid.setdefault(int(er["media_id"]), []).append(
            {"emoji": er["reaction_emoji"], "count": int(er["cnt"])}
        )

    reacted_files: list[dict[str, Any]] = []
    for rm in reacted_media_rows:
        mid = int(rm["media_id"])
        reacted_files.append(
            {
                "media_id": mid,
                "title": rm["title"],
                "filename": rm["filename"],
                "media_type": rm["media_type"],
                "available": int(rm["missing"]) == 0 and int(rm["recycled"]) == 0,
                "hearts_left": int(rm["hearts_left"] or 0),
                "emojis_left": int(rm["emojis_left"] or 0),
                "emoji_breakdown": emojis_by_mid.get(mid, []),
                "last_reacted_at": rm["last_reacted_at"],
            }
        )

    # 6. Top tags added breakdown
    top_tags_rows = conn.execute(
        f"""SELECT uh.tag_id,
                   COALESCE(t.name, 'Tag #' || uh.tag_id) AS tag_name,
                   SUM(uh.quantity) AS times_added
            FROM user_history uh
            LEFT JOIN tags t ON t.id = uh.tag_id
            {user_clause}
              AND uh.action_type = 'tag_added'
              AND uh.tag_id IS NOT NULL
            GROUP BY uh.tag_id
            ORDER BY times_added DESC, tag_name COLLATE NOCASE ASC
            LIMIT 25""",
        args,
    ).fetchall()

    return {
        "username": target_user or "All Users",
        "metrics": {
            "distinct_files_reviewed": int(rev_row["distinct_files"] or 0),
            "total_review_views": int(rev_row["total_reviews"] or 0),
            "tags_added": int(tag_add_row["n"] or 0),
            "tags_removed": int(tag_rem_row["n"] or 0),
            "hearts_left": int(heart_row["total_hearts"] or 0),
            "media_hearted": int(heart_row["media_hearted"] or 0),
            "custom_emojis_left": int(emoji_row["total_emojis"] or 0),
            "media_emojied": int(emoji_row["media_emojied"] or 0),
            "favorites_added": int(fav_row["n"] or 0),
            "rename_actions": int(ren_row["n"] or 0),
            "comments_added": int(cmt_row["n"] or 0),
            "total_events": int(total_events_row["n"] or 0),
        },
        "reacted_files": reacted_files,
        "top_tags_added": [dict(r) for r in top_tags_rows],
    }


def query_user_history(
    conn: sqlite3.Connection,
    *,
    username: str = "",
    category: str = "",
    search_q: str = "",
    limit: int = 150,
) -> list[dict[str, Any]]:
    """Query chronological user activity events with optional filters."""
    where_sql = " WHERE 1=1"
    args: list[Any] = []
    if username.strip():
        where_sql += " AND uh.username = ? COLLATE NOCASE"
        args.append(username.strip())
    if category.strip():
        where_sql += " AND uh.category = ?"
        args.append(category.strip())
    if search_q.strip():
        esc = search_q.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        where_sql += " AND (uh.summary LIKE ? ESCAPE '\\' OR uh.username LIKE ? ESCAPE '\\')"
        args.extend([f"%{esc}%", f"%{esc}%"])

    safe_limit = min(max(1, int(limit)), 500)
    rows = conn.execute(
        f"""SELECT uh.*,
                   COALESCE(m.display_name, m.filename, '') AS media_title,
                   COALESCE(m.media_type, '') AS media_type,
                   COALESCE(m.missing, 1) AS media_missing,
                   COALESCE(m.recycled, 0) AS media_recycled,
                   COALESCE(t.name, '') AS tag_name
            FROM user_history uh
            LEFT JOIN media m ON m.id = uh.media_id
            LEFT JOIN tags t ON t.id = uh.tag_id
            {where_sql}
            ORDER BY uh.id DESC
            LIMIT ?""",
        [*args, safe_limit],
    ).fetchall()
    return [dict(r) for r in rows]
