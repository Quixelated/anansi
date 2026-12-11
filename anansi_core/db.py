"""SQLite database management, zero-loss migrations, settings & Undo/Redo stack.

All persistent state for anansi lives in `data/anansi.sqlite3`. Connections use
Write-Ahead Logging (`WAL`) and `synchronous=FULL` for local durability.
"""

from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from . import config


def utc_now() -> str:
    """Return a sortable UTC ISO-8601 timestamp for audit fields."""
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def utc_now_precise() -> str:
    """Return a fixed-width microsecond UTC ISO-8601 timestamp for sub-second tag ordering (F-75)."""
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def connect_db() -> sqlite3.Connection:
    """Open a configured SQLite connection to the active local catalog."""
    config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    config.THUMBNAILS_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(config.DB_PATH, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA busy_timeout = 30000")
    conn.execute("PRAGMA synchronous = FULL")
    return conn


@contextmanager
def db_session():
    """Yield a transactional SQLite connection and always close it cleanly."""
    conn = connect_db()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def migrate_legacy_database_files() -> None:
    """Migrate a pre-rebrand media_catalog.sqlite3 database to anansi.sqlite3 (US-9.1)."""
    config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    if config.DB_PATH.exists() or not config.LEGACY_DB_PATH.exists():
        return
    for suffix in ("", "-wal", "-shm"):
        legacy_file = config.DATA_DIR / f"{config.LEGACY_DB_PATH.name}{suffix}"
        target_file = config.DATA_DIR / f"{config.DB_PATH.name}{suffix}"
        if legacy_file.exists() and not target_file.exists():
            legacy_file.rename(target_file)
    print(f"Migrated local database: {config.LEGACY_DB_PATH.name} -> {config.DB_PATH.name}")


def initialize_database(*, defer_auto_import: bool = False) -> None:
    """Migrate any legacy database file, create tables, and run idempotent migrations."""
    migrate_legacy_database_files()
    with db_session() as conn:
        conn.execute("PRAGMA journal_mode = WAL")
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );

            -- Multi-Catalog registry (Feature F-25: US-25.1).
            CREATE TABLE IF NOT EXISTS catalogs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL COLLATE NOCASE UNIQUE,
                description TEXT NOT NULL DEFAULT '',
                root_path TEXT NOT NULL,
                root_key TEXT NOT NULL UNIQUE,
                created_by TEXT NOT NULL DEFAULT 'Quix',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                last_scanned_at TEXT NULL
            );

            CREATE TABLE IF NOT EXISTS media (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                path TEXT NOT NULL,
                path_key TEXT NOT NULL UNIQUE,
                root_path TEXT NOT NULL,
                root_key TEXT NOT NULL,
                filename TEXT NOT NULL,
                original_filename TEXT NOT NULL DEFAULT '',
                original_path TEXT NOT NULL DEFAULT '',
                display_name TEXT NOT NULL DEFAULT '',
                heart_count INTEGER NOT NULL DEFAULT 0 CHECK (heart_count >= 0),
                is_favorite INTEGER NOT NULL DEFAULT 0 CHECK (is_favorite IN (0, 1)),
                extension TEXT NOT NULL,
                media_type TEXT NOT NULL CHECK (media_type IN ('video', 'image')),
                size_bytes INTEGER NOT NULL,
                mtime_ns INTEGER NOT NULL,
                missing INTEGER NOT NULL DEFAULT 0,
                recycled INTEGER NOT NULL DEFAULT 0 CHECK (recycled IN (0, 1)),
                recycled_at TEXT NULL,
                recycled_from_path TEXT NOT NULL DEFAULT '',
                sha256_hex TEXT NOT NULL DEFAULT '',
                sha256_mtime_ns INTEGER NULL,
                thumbnail_file TEXT NOT NULL DEFAULT '',
                thumbnail_frame_sec REAL NULL,
                thumbnail_is_manual INTEGER NOT NULL DEFAULT 0,
                thumbnail_width INTEGER NULL,
                thumbnail_height INTEGER NULL,
                thumbnail_updated_at TEXT NULL,
                first_seen_at TEXT NOT NULL,
                last_seen_at TEXT NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_media_root_key ON media(root_key);
            CREATE INDEX IF NOT EXISTS idx_media_type ON media(media_type);
            CREATE INDEX IF NOT EXISTS idx_media_missing ON media(missing);
            CREATE INDEX IF NOT EXISTS idx_media_filename ON media(filename COLLATE NOCASE);

            CREATE TABLE IF NOT EXISTS tags (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL COLLATE NOCASE UNIQUE,
                priority INTEGER NULL CHECK (priority IS NULL OR (priority >= 0 AND priority <= 999999)),
                parent_id INTEGER NULL REFERENCES tags(id) ON DELETE SET NULL,
                is_collection INTEGER NOT NULL DEFAULT 0 CHECK (is_collection IN (0, 1)),
                is_system INTEGER NOT NULL DEFAULT 0 CHECK (is_system IN (0, 1)),
                is_relationship INTEGER NOT NULL DEFAULT 0 CHECK (is_relationship IN (0, 1)),
                created_at TEXT NOT NULL,
                last_used_at TEXT NULL,
                abbreviation TEXT NULL
            );

            -- Manual People-Groups & Canonical Rel-* Relationships (Feature F-73: zero facial recognition).
            CREATE TABLE IF NOT EXISTS people_groups (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL COLLATE NOCASE UNIQUE,
                notes TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS relationship_definitions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                tag_id INTEGER NOT NULL UNIQUE REFERENCES tags(id) ON DELETE CASCADE,
                canonical_name TEXT NOT NULL COLLATE NOCASE UNIQUE,
                notes TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS relationship_members (
                relationship_id INTEGER NOT NULL REFERENCES relationship_definitions(id) ON DELETE CASCADE,
                group_id INTEGER NOT NULL REFERENCES people_groups(id) ON DELETE CASCADE,
                PRIMARY KEY (relationship_id, group_id)
            );
            CREATE INDEX IF NOT EXISTS idx_rel_members_group_id ON relationship_members(group_id);

            -- Symmetric bidirectional peer Related Tags (Feature F-77: tag_id_a < tag_id_b).
            CREATE TABLE IF NOT EXISTS tag_relations (
                tag_id_a INTEGER NOT NULL REFERENCES tags(id) ON DELETE CASCADE,
                tag_id_b INTEGER NOT NULL REFERENCES tags(id) ON DELETE CASCADE,
                created_at TEXT NOT NULL,
                PRIMARY KEY (tag_id_a, tag_id_b),
                CHECK (tag_id_a < tag_id_b)
            );
            CREATE INDEX IF NOT EXISTS idx_tag_relations_b ON tag_relations(tag_id_b);

            CREATE TABLE IF NOT EXISTS media_tags (
                media_id INTEGER NOT NULL REFERENCES media(id) ON DELETE CASCADE,
                tag_id INTEGER NOT NULL REFERENCES tags(id) ON DELETE CASCADE,
                assigned_at TEXT NOT NULL,
                PRIMARY KEY (media_id, tag_id)
            );

            CREATE INDEX IF NOT EXISTS idx_media_tags_tag_id ON media_tags(tag_id);

            CREATE TABLE IF NOT EXISTS media_reactions (
                media_id INTEGER NOT NULL REFERENCES media(id) ON DELETE CASCADE,
                emoji TEXT NOT NULL,
                count INTEGER NOT NULL DEFAULT 0 CHECK (count >= 0),
                updated_at TEXT NOT NULL,
                PRIMARY KEY (media_id, emoji)
            );

            CREATE INDEX IF NOT EXISTS idx_media_reactions_emoji ON media_reactions(emoji);

            CREATE TABLE IF NOT EXISTS file_rename_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                media_id INTEGER NOT NULL REFERENCES media(id) ON DELETE CASCADE,
                old_filename TEXT NOT NULL,
                new_filename TEXT NOT NULL,
                old_path TEXT NOT NULL,
                new_path TEXT NOT NULL,
                rename_source TEXT NOT NULL,
                applied_tags_snapshot TEXT NOT NULL DEFAULT '[]',
                created_at TEXT NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_rename_history_media_id
                ON file_rename_history(media_id);

            CREATE TABLE IF NOT EXISTS action_log (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                action_type TEXT NOT NULL,
                payload_json TEXT NOT NULL,
                undone INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL
            );

            -- Passwordless local user accounts (Feature F-31: US-31.1).
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT NOT NULL COLLATE NOCASE UNIQUE,
                avatar_color TEXT NOT NULL DEFAULT '#8b9cff',
                created_at TEXT NOT NULL,
                last_active_at TEXT NOT NULL
            );

            -- Comprehensive username-attributed activity history ledger (Feature F-33 & CS-08).
            CREATE TABLE IF NOT EXISTS user_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT NOT NULL,
                action_type TEXT NOT NULL,
                category TEXT NOT NULL,
                media_id INTEGER NULL,
                tag_id INTEGER NULL,
                reaction_emoji TEXT NOT NULL DEFAULT '',
                quantity INTEGER NOT NULL DEFAULT 1,
                summary TEXT NOT NULL,
                payload_json TEXT NOT NULL DEFAULT '{}',
                created_at TEXT NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_user_history_username ON user_history(username COLLATE NOCASE);
            CREATE INDEX IF NOT EXISTS idx_user_history_category ON user_history(category);
            CREATE INDEX IF NOT EXISTS idx_user_history_media_id ON user_history(media_id);
            CREATE INDEX IF NOT EXISTS idx_user_history_created_at ON user_history(created_at DESC);

            -- Username-attributed media comments & video timestamp notes (Feature F-32).
            CREATE TABLE IF NOT EXISTS media_comments (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                media_id INTEGER NOT NULL REFERENCES media(id) ON DELETE CASCADE,
                username TEXT NOT NULL,
                comment_text TEXT NOT NULL,
                video_time_sec REAL NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_media_comments_media_id ON media_comments(media_id);
            CREATE INDEX IF NOT EXISTS idx_media_comments_username ON media_comments(username COLLATE NOCASE);

            -- Saved Smart Filter Presets (Feature F-21: US-21.1).
            CREATE TABLE IF NOT EXISTS filter_presets (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL COLLATE NOCASE UNIQUE,
                scope TEXT NOT NULL DEFAULT 'all' CHECK (scope IN ('all', 'assign', 'library')),
                pinned INTEGER NOT NULL DEFAULT 1 CHECK (pinned IN (0, 1)),
                config_json TEXT NOT NULL DEFAULT '{}',
                created_by TEXT NOT NULL DEFAULT 'Quix',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_filter_presets_pinned ON filter_presets(pinned DESC, name COLLATE NOCASE ASC);

            -- Multi-thumbnail video storyboard frames with 512 KB per-file cap (Feature F-46).
            CREATE TABLE IF NOT EXISTS media_thumbnails (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                media_id INTEGER NOT NULL REFERENCES media(id) ON DELETE CASCADE,
                slot_index INTEGER NOT NULL,
                thumbnail_file TEXT NOT NULL,
                frame_sec REAL NOT NULL DEFAULT 0,
                width INTEGER NULL,
                height INTEGER NULL,
                size_bytes INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                UNIQUE(media_id, slot_index)
            );

            CREATE INDEX IF NOT EXISTS idx_media_thumbnails_media_id ON media_thumbnails(media_id, slot_index);

            -- Multi-frame 64-bit perceptual video signatures (Feature F-54: US-54.1 & US-54.2).
            CREATE TABLE IF NOT EXISTS media_video_signatures (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                media_id INTEGER NOT NULL REFERENCES media(id) ON DELETE CASCADE,
                sample_kind TEXT NOT NULL DEFAULT 'pct' CHECK (sample_kind IN ('pct', 'interval', 'storyboard')),
                slot_index INTEGER NOT NULL,
                frame_sec REAL NOT NULL DEFAULT 0,
                dhash_hex TEXT NOT NULL,
                phash_hex TEXT NOT NULL,
                luma_mean REAL NOT NULL DEFAULT 0,
                luma_std REAL NOT NULL DEFAULT 0,
                is_dark INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                UNIQUE(media_id, sample_kind, slot_index)
            );

            CREATE INDEX IF NOT EXISTS idx_media_video_sig_media_id
                ON media_video_signatures(media_id, sample_kind, slot_index);
            CREATE INDEX IF NOT EXISTS idx_media_video_sig_dhash
                ON media_video_signatures(dhash_hex);

            -- Persistent 'Not Duplicate' pair dismissal ledger (Feature F-55: US-55.3).
            CREATE TABLE IF NOT EXISTS duplicate_decisions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                media_id_a INTEGER NOT NULL REFERENCES media(id) ON DELETE CASCADE,
                media_id_b INTEGER NOT NULL REFERENCES media(id) ON DELETE CASCADE,
                decision TEXT NOT NULL DEFAULT 'not_duplicate' CHECK (decision IN ('not_duplicate')),
                decided_by TEXT NOT NULL DEFAULT 'Quix',
                created_at TEXT NOT NULL,
                CHECK (media_id_a < media_id_b),
                UNIQUE (media_id_a, media_id_b)
            );

            CREATE INDEX IF NOT EXISTS idx_duplicate_decisions_pair
                ON duplicate_decisions(media_id_a, media_id_b);

            -- Named People & 128-D face centroids (Feature F-59: US-59.1).
            CREATE TABLE IF NOT EXISTS persons (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL COLLATE NOCASE UNIQUE,
                linked_tag_id INTEGER NULL REFERENCES tags(id) ON DELETE SET NULL,
                cover_face_id INTEGER NULL,
                notes TEXT NOT NULL DEFAULT '',
                centroid_blob BLOB NULL,
                confirmed_count INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_persons_linked_tag
                ON persons(linked_tag_id);

            -- Detected photo & video-keyframe faces with 112x112 crops & 128-D float32 embeddings (Feature F-59).
            CREATE TABLE IF NOT EXISTS media_faces (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                media_id INTEGER NOT NULL REFERENCES media(id) ON DELETE CASCADE,
                person_id INTEGER NULL REFERENCES persons(id) ON DELETE SET NULL,
                assignment_state TEXT NOT NULL DEFAULT 'unassigned'
                    CHECK (assignment_state IN ('unassigned', 'confirmed', 'ignored')),
                frame_sec REAL NULL,
                bbox_x REAL NOT NULL,
                bbox_y REAL NOT NULL,
                bbox_w REAL NOT NULL,
                bbox_h REAL NOT NULL,
                confidence REAL NOT NULL DEFAULT 0.0,
                embedding_dim INTEGER NOT NULL DEFAULT 128,
                embedding_blob BLOB NOT NULL,
                crop_file TEXT NOT NULL DEFAULT '',
                detector_tier TEXT NOT NULL DEFAULT 'tier2_opencv',
                created_at TEXT NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_media_faces_media_id
                ON media_faces(media_id);
            CREATE INDEX IF NOT EXISTS idx_media_faces_person_id
                ON media_faces(person_id, assignment_state);
            CREATE INDEX IF NOT EXISTS idx_media_faces_state
                ON media_faces(assignment_state);

            -- Persistent human Confirm / Not-This-Person face decision ledger (Feature F-60: US-60.3).
            CREATE TABLE IF NOT EXISTS face_decisions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                face_id INTEGER NOT NULL REFERENCES media_faces(id) ON DELETE CASCADE,
                person_id INTEGER NOT NULL REFERENCES persons(id) ON DELETE CASCADE,
                decision TEXT NOT NULL DEFAULT 'not_person'
                    CHECK (decision IN ('confirmed', 'not_person')),
                decided_by TEXT NOT NULL DEFAULT 'Quix',
                created_at TEXT NOT NULL,
                UNIQUE(face_id, person_id)
            );

            CREATE INDEX IF NOT EXISTS idx_face_decisions_person
                ON face_decisions(person_id, decision);
            CREATE INDEX IF NOT EXISTS idx_face_decisions_face
                ON face_decisions(face_id, decision);
            """
        )

        # Idempotent schema migrations for pre-existing local databases.
        media_columns = {
            row["name"] for row in conn.execute("PRAGMA table_info(media)").fetchall()
        }
        for col_name, ddl in [
            ("display_name", "ALTER TABLE media ADD COLUMN display_name TEXT NOT NULL DEFAULT ''"),
            ("heart_count", "ALTER TABLE media ADD COLUMN heart_count INTEGER NOT NULL DEFAULT 0"),
            ("original_filename", "ALTER TABLE media ADD COLUMN original_filename TEXT NOT NULL DEFAULT ''"),
            ("original_path", "ALTER TABLE media ADD COLUMN original_path TEXT NOT NULL DEFAULT ''"),
            ("thumbnail_file", "ALTER TABLE media ADD COLUMN thumbnail_file TEXT NOT NULL DEFAULT ''"),
            ("thumbnail_frame_sec", "ALTER TABLE media ADD COLUMN thumbnail_frame_sec REAL NULL"),
            ("thumbnail_is_manual", "ALTER TABLE media ADD COLUMN thumbnail_is_manual INTEGER NOT NULL DEFAULT 0"),
            ("thumbnail_width", "ALTER TABLE media ADD COLUMN thumbnail_width INTEGER NULL"),
            ("thumbnail_height", "ALTER TABLE media ADD COLUMN thumbnail_height INTEGER NULL"),
            ("thumbnail_updated_at", "ALTER TABLE media ADD COLUMN thumbnail_updated_at TEXT NULL"),
            ("is_favorite", "ALTER TABLE media ADD COLUMN is_favorite INTEGER NOT NULL DEFAULT 0"),
            ("recycled", "ALTER TABLE media ADD COLUMN recycled INTEGER NOT NULL DEFAULT 0"),
            ("recycled_at", "ALTER TABLE media ADD COLUMN recycled_at TEXT NULL"),
            ("recycled_from_path", "ALTER TABLE media ADD COLUMN recycled_from_path TEXT NOT NULL DEFAULT ''"),
            ("sha256_hex", "ALTER TABLE media ADD COLUMN sha256_hex TEXT NOT NULL DEFAULT ''"),
            ("sha256_mtime_ns", "ALTER TABLE media ADD COLUMN sha256_mtime_ns INTEGER NULL"),
            ("catalog_id", "ALTER TABLE media ADD COLUMN catalog_id INTEGER NULL REFERENCES catalogs(id) ON DELETE SET NULL"),
            ("ctime_ns", "ALTER TABLE media ADD COLUMN ctime_ns INTEGER NOT NULL DEFAULT 0"),
            ("directory_path", "ALTER TABLE media ADD COLUMN directory_path TEXT NOT NULL DEFAULT ''"),
            ("parent_folder", "ALTER TABLE media ADD COLUMN parent_folder TEXT NOT NULL DEFAULT ''"),
            ("duration_sec", "ALTER TABLE media ADD COLUMN duration_sec REAL NULL"),
            ("video_width", "ALTER TABLE media ADD COLUMN video_width INTEGER NULL"),
            ("video_height", "ALTER TABLE media ADD COLUMN video_height INTEGER NULL"),
            ("video_fps", "ALTER TABLE media ADD COLUMN video_fps REAL NULL"),
            ("video_bitrate_kbps", "ALTER TABLE media ADD COLUMN video_bitrate_kbps INTEGER NULL"),
            ("video_codec", "ALTER TABLE media ADD COLUMN video_codec TEXT NOT NULL DEFAULT ''"),
            ("audio_codec", "ALTER TABLE media ADD COLUMN audio_codec TEXT NOT NULL DEFAULT ''"),
            ("video_sig_mtime_ns", "ALTER TABLE media ADD COLUMN video_sig_mtime_ns INTEGER NULL"),
            ("notes", "ALTER TABLE media ADD COLUMN notes TEXT NOT NULL DEFAULT ''"),
            ("creator_credit", "ALTER TABLE media ADD COLUMN creator_credit TEXT NOT NULL DEFAULT ''"),
            ("source_origin", "ALTER TABLE media ADD COLUMN source_origin TEXT NOT NULL DEFAULT ''"),
            ("recorded_date", "ALTER TABLE media ADD COLUMN recorded_date TEXT NOT NULL DEFAULT ''"),
            ("location_label", "ALTER TABLE media ADD COLUMN location_label TEXT NOT NULL DEFAULT ''"),
            ("custom_details_json", "ALTER TABLE media ADD COLUMN custom_details_json TEXT NOT NULL DEFAULT '[]'"),
            ("face_scan_mtime_ns", "ALTER TABLE media ADD COLUMN face_scan_mtime_ns INTEGER NULL"),
        ]:
            if col_name not in media_columns:
                conn.execute(ddl)

        conn.execute(
            "UPDATE media SET display_name = filename "
            "WHERE display_name IS NULL OR TRIM(display_name) = ''"
        )
        conn.execute(
            "UPDATE media SET original_filename = filename "
            "WHERE original_filename IS NULL OR TRIM(original_filename) = ''"
        )
        conn.execute(
            """UPDATE media
               SET original_path = COALESCE(
                   (SELECT rh.old_path FROM file_rename_history rh
                    WHERE rh.media_id = media.id ORDER BY rh.id ASC LIMIT 1),
                   path
               )
               WHERE original_path IS NULL OR TRIM(original_path) = ''"""
        )
        conn.execute("CREATE INDEX IF NOT EXISTS idx_media_display_name ON media(display_name COLLATE NOCASE)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_media_original_filename ON media(original_filename COLLATE NOCASE)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_media_is_favorite ON media(is_favorite)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_media_recycled ON media(recycled)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_media_size_bytes ON media(size_bytes)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_media_sha256 ON media(sha256_hex)")
        conn.execute("UPDATE media SET ctime_ns = mtime_ns WHERE ctime_ns IS NULL OR ctime_ns = 0")
        missing_loc_rows = conn.execute(
            "SELECT id, path FROM media WHERE TRIM(directory_path) = '' OR TRIM(parent_folder) = ''"
        ).fetchall()
        for lr in missing_loc_rows:
            p_obj = Path(str(lr["path"]))
            conn.execute(
                "UPDATE media SET directory_path = ?, parent_folder = ? WHERE id = ?",
                (str(p_obj.parent), p_obj.parent.name, int(lr["id"])),
            )
        conn.execute("CREATE INDEX IF NOT EXISTS idx_media_catalog_id ON media(catalog_id)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_media_ctime_ns ON media(ctime_ns)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_media_directory_path ON media(directory_path COLLATE NOCASE)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_media_parent_folder ON media(parent_folder COLLATE NOCASE)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_media_video_sig_mtime ON media(video_sig_mtime_ns)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_media_face_scan_mtime ON media(face_scan_mtime_ns)")

        tag_columns = {
            row["name"] for row in conn.execute("PRAGMA table_info(tags)").fetchall()
        }
        if "priority" not in tag_columns:
            conn.execute("ALTER TABLE tags ADD COLUMN priority INTEGER NULL")
        if "parent_id" not in tag_columns:
            conn.execute(
                "ALTER TABLE tags ADD COLUMN parent_id INTEGER NULL REFERENCES tags(id) ON DELETE SET NULL"
            )
        if "is_collection" not in tag_columns:
            conn.execute("ALTER TABLE tags ADD COLUMN is_collection INTEGER NOT NULL DEFAULT 0")
        if "is_system" not in tag_columns:
            conn.execute("ALTER TABLE tags ADD COLUMN is_system INTEGER NOT NULL DEFAULT 0")
        if "is_relationship" not in tag_columns:
            conn.execute("ALTER TABLE tags ADD COLUMN is_relationship INTEGER NOT NULL DEFAULT 0")
        if "last_used_at" not in tag_columns:
            conn.execute("ALTER TABLE tags ADD COLUMN last_used_at TEXT NULL")
        if "abbreviation" not in tag_columns:
            conn.execute("ALTER TABLE tags ADD COLUMN abbreviation TEXT NULL")

        conn.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS idx_tags_priority_unique "
            "ON tags(priority) WHERE priority IS NOT NULL"
        )
        conn.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS idx_tags_abbreviation_unique "
            "ON tags(abbreviation COLLATE NOCASE) "
            "WHERE abbreviation IS NOT NULL AND abbreviation != ''"
        )
        conn.execute("CREATE INDEX IF NOT EXISTS idx_tags_parent_id ON tags(parent_id)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_tags_is_collection ON tags(is_collection)")

        defaults = {
            "muted": "true",
            "playback_rate": "1",
            "auto_advance": "false",
            "library_root": "",
            "rename_on_next": "false",
            "rename_move_enabled": "false",
            "rename_move_dir": "",
            "metadata_write_mode": "off",
            "metadata_preserve_mtime": "true",
            "tag_sort_by": "name",
            "tag_sort_dir": "asc",
            "nav_state_json": "{}",
            "active_username": config.DEFAULT_USERNAME,
            "db_imported_from": "",
            "active_catalog_id": "all",
            "queue_sort_by": "path",
            "queue_sort_dir": "asc",
            "default_queue_filter": "untagged",
            "library_page_size": "80",
            "thumbnail_width_px": "400",
            "thumbnail_quality": "86",
            "thumbnail_auto_generate": "true",
            "thumbnail_sampling_mode": "auto",
            "thumbnail_interval_sec": "30",
            "thumbnail_fixed_count": "8",
            "thumbnail_scrub_interval_ms": "1500",
            "dup_video_min_similarity": "85",
            "dup_video_sample_count": "8",
            "dup_video_subclip_enabled": "true",
            "dup_mode": "exact",
            "dup_video_keeper_pref": "quality_first",
            "face_match_min_similarity": "72",
            "face_cluster_min_similarity": "68",
            "face_auto_apply_linked_tag": "true",
            "face_video_sample_mode": "storyboards_first",
            "studio_rail_collapsed": "false",
            "visual_theme": "obsidian_studio",
            "collapse_relationship_tags": "false",
        }
        for key, value in defaults.items():
            conn.execute(
                "INSERT OR IGNORE INTO settings(key, value) VALUES (?, ?)",
                (key, value),
            )

        # Seed default local user profile ("Quix", F-51), migrate untouched
        # legacy "kwaku_weaver" default, and auto-import any previous-version
        # SQLite database on fresh startup (Features F-31, F-51 & F-24).
        now = utc_now()
        conn.execute(
            "INSERT OR IGNORE INTO users(username, avatar_color, created_at, last_active_at) VALUES (?, ?, ?, ?)",
            (config.DEFAULT_USERNAME, "#8b9cff", now, now),
        )
        if get_setting(conn, "default_user_migrated_quix", "") != "true":
            cur_u = get_setting(conn, "active_username", "").strip()
            explicit_kwaku = conn.execute(
                "SELECT 1 FROM user_history WHERE action_type = 'user_switched' AND username = 'kwaku_weaver' COLLATE NOCASE LIMIT 1"
            ).fetchone()
            if not cur_u or (cur_u.lower() == "kwaku_weaver" and not explicit_kwaku):
                set_setting(conn, "active_username", config.DEFAULT_USERNAME)
            set_setting(conn, "default_user_migrated_quix", "true")

        active_u = get_setting(conn, "active_username", config.DEFAULT_USERNAME).strip() or config.DEFAULT_USERNAME
        conn.execute(
            "INSERT OR IGNORE INTO users(username, avatar_color, created_at, last_active_at) VALUES (?, ?, ?, ?)",
            (active_u, "#8b9cff", now, now),
        )
        if get_setting(conn, "tags_last_used_backfilled_v1", "") != "true":
            conn.execute(
                """UPDATE tags
                   SET last_used_at = (
                       SELECT MAX(mt.assigned_at) FROM media_tags mt WHERE mt.tag_id = tags.id
                   )
                   WHERE last_used_at IS NULL
                     AND EXISTS (SELECT 1 FROM media_tags mt2 WHERE mt2.tag_id = tags.id)"""
            )
            set_setting(conn, "tags_last_used_backfilled_v1", "true")

        if get_setting(conn, "catalogs_roots_migrated_v1", "") != "true":
            from .catalogs import migrate_existing_roots_to_catalogs
            migrate_existing_roots_to_catalogs(conn)
            set_setting(conn, "catalogs_roots_migrated_v1", "true")

        conn.commit()
        if not defer_auto_import:
            from .db_importer import auto_import_previous_database_on_startup
            auto_import_previous_database_on_startup(conn)


def get_setting(conn: sqlite3.Connection, key: str, default: str = "") -> str:
    """Read a persisted key-value preference from SQLite."""
    row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
    return row["value"] if row else default


def set_setting(conn: sqlite3.Connection, key: str, value: str) -> None:
    """Upsert a persisted key-value preference into SQLite."""
    conn.execute(
        "INSERT INTO settings(key, value) VALUES (?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (key, value),
    )


def record_action(conn: sqlite3.Connection, action_type: str, payload: dict[str, Any]) -> None:
    """Append one reversible action and discard any redo branch (capped at 1,000)."""
    conn.execute("DELETE FROM action_log WHERE undone = 1")
    conn.execute(
        "INSERT INTO action_log(action_type, payload_json, undone, created_at) "
        "VALUES (?, ?, 0, ?)",
        (action_type, json.dumps(payload, separators=(",", ":")), utc_now()),
    )
    conn.execute(
        "DELETE FROM action_log WHERE id NOT IN "
        "(SELECT id FROM action_log ORDER BY id DESC LIMIT 1000)"
    )


def apply_logged_action(conn: sqlite3.Connection, row: sqlite3.Row, forward: bool) -> None:
    """Apply or reverse a logged action without writing a new action_log row."""
    payload = json.loads(row["payload_json"])
    action_type = row["action_type"]

    if action_type == "assignment":
        desired = bool(payload["after"] if forward else payload["before"])
        media_id = int(payload["media_id"])
        tag_id = int(payload["tag_id"])
        if desired:
            conn.execute(
                "INSERT OR IGNORE INTO media_tags(media_id, tag_id, assigned_at) VALUES (?, ?, ?)",
                (media_id, tag_id, utc_now()),
            )
        else:
            conn.execute(
                "DELETE FROM media_tags WHERE media_id = ? AND tag_id = ?",
                (media_id, tag_id),
            )

    elif action_type == "batch_assignment":
        media_id = int(payload["media_id"])
        for change in payload.get("changes", []):
            desired = bool(change["after"] if forward else change["before"])
            tag_id = int(change["tag_id"])
            if desired:
                conn.execute(
                    "INSERT OR IGNORE INTO media_tags(media_id, tag_id, assigned_at) VALUES (?, ?, ?)",
                    (media_id, tag_id, utc_now()),
                )
            else:
                conn.execute(
                    "DELETE FROM media_tags WHERE media_id = ? AND tag_id = ?",
                    (media_id, tag_id),
                )

    elif action_type == "multi_media_tags":
        # Feature F-20: Single-step Undo/Redo for bulk multi-select tag assignments!
        now = utc_now()
        for entry in payload.get("changes", []):
            mid = int(entry["media_id"])
            tid = int(entry["tag_id"])
            desired = bool(entry["after"] if forward else entry["before"])
            if desired:
                conn.execute(
                    "INSERT OR IGNORE INTO media_tags(media_id, tag_id, assigned_at) VALUES (?, ?, ?)",
                    (mid, tid, now),
                )
            else:
                conn.execute(
                    "DELETE FROM media_tags WHERE media_id = ? AND tag_id = ?",
                    (mid, tid),
                )

    elif action_type == "multi_media_favorites":
        # Feature F-20: Single-step Undo/Redo for bulk multi-select Favorite updates!
        for entry in payload.get("changes", []):
            mid = int(entry["media_id"])
            desired_fav = 1 if bool(entry["after"] if forward else entry["before"]) else 0
            conn.execute("UPDATE media SET is_favorite = ? WHERE id = ?", (desired_fav, mid))

    elif action_type == "tag_create":
        if forward:
            conn.execute(
                "INSERT OR IGNORE INTO tags(id, name, priority, parent_id, is_collection, is_system, is_relationship, created_at, abbreviation) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    int(payload["tag_id"]),
                    payload["name"],
                    payload.get("priority"),
                    payload.get("parent_id"),
                    int(payload.get("is_collection", 0)),
                    int(payload.get("is_system", 0)),
                    int(payload.get("is_relationship", 0)),
                    payload["created_at"],
                    payload.get("abbreviation"),
                ),
            )
            created_tid = int(payload["tag_id"])
            for raw_rid in payload.get("related_tag_ids") or []:
                rid = int(raw_rid)
                if rid != created_tid and conn.execute("SELECT 1 FROM tags WHERE id = ?", (rid,)).fetchone():
                    ta, tb = (created_tid, rid) if created_tid < rid else (rid, created_tid)
                    conn.execute(
                        "INSERT OR IGNORE INTO tag_relations(tag_id_a, tag_id_b, created_at) VALUES (?, ?, ?)",
                        (ta, tb, payload["created_at"]),
                    )
        else:
            conn.execute("DELETE FROM tags WHERE id = ?", (int(payload["tag_id"]),))

    elif action_type == "tag_relation":
        ta = int(payload["tag_id_a"])
        tb = int(payload["tag_id_b"])
        if ta > tb:
            ta, tb = tb, ta
        desired_link = bool(payload["after"] if forward else payload["before"])
        if desired_link:
            if (
                conn.execute("SELECT 1 FROM tags WHERE id = ?", (ta,)).fetchone()
                and conn.execute("SELECT 1 FROM tags WHERE id = ?", (tb,)).fetchone()
            ):
                conn.execute(
                    "INSERT OR IGNORE INTO tag_relations(tag_id_a, tag_id_b, created_at) VALUES (?, ?, ?)",
                    (ta, tb, utc_now()),
                )
        else:
            conn.execute("DELETE FROM tag_relations WHERE tag_id_a = ? AND tag_id_b = ?", (ta, tb))

    elif action_type == "tag_relations_batch":
        now_rel = utc_now()
        for entry in payload.get("changes", []):
            ta = int(entry["tag_id_a"])
            tb = int(entry["tag_id_b"])
            if ta > tb:
                ta, tb = tb, ta
            desired_link = bool(entry["after"] if forward else entry["before"])
            if desired_link:
                if (
                    conn.execute("SELECT 1 FROM tags WHERE id = ?", (ta,)).fetchone()
                    and conn.execute("SELECT 1 FROM tags WHERE id = ?", (tb,)).fetchone()
                ):
                    conn.execute(
                        "INSERT OR IGNORE INTO tag_relations(tag_id_a, tag_id_b, created_at) VALUES (?, ?, ?)",
                        (ta, tb, now_rel),
                    )
            else:
                conn.execute("DELETE FROM tag_relations WHERE tag_id_a = ? AND tag_id_b = ?", (ta, tb))

    elif action_type == "tag_abbreviation":
        tid = int(payload["tag_id"])
        raw_abbr = payload.get("after") if forward else payload.get("before")
        next_abbr = str(raw_abbr).strip() if raw_abbr else None
        conn.execute("UPDATE tags SET abbreviation = ? WHERE id = ?", (next_abbr, tid))

    elif action_type == "relationship_create":
        from .relationships import cleanup_empty_system_relationships_tag, ensure_system_relationships_tag
        if forward:
            sys_tag = ensure_system_relationships_tag(conn)
            conn.execute(
                "INSERT OR IGNORE INTO tags(id, name, priority, parent_id, is_collection, is_system, is_relationship, created_at) "
                "VALUES (?, ?, ?, ?, 0, 0, 1, ?)",
                (
                    int(payload["tag_id"]),
                    payload["canonical_name"],
                    payload.get("priority"),
                    int(sys_tag["id"]),
                    payload["created_at"],
                ),
            )
            conn.execute(
                "INSERT OR IGNORE INTO relationship_definitions(id, tag_id, canonical_name, notes, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (
                    int(payload["relationship_id"]),
                    int(payload["tag_id"]),
                    payload["canonical_name"],
                    payload.get("notes", ""),
                    payload["created_at"],
                    payload["created_at"],
                ),
            )
            for gid in payload.get("group_ids", []):
                conn.execute(
                    "INSERT OR IGNORE INTO relationship_members(relationship_id, group_id) VALUES (?, ?)",
                    (int(payload["relationship_id"]), int(gid)),
                )
        else:
            conn.execute("DELETE FROM relationship_definitions WHERE id = ?", (int(payload["relationship_id"]),))
            conn.execute("DELETE FROM tags WHERE id = ?", (int(payload["tag_id"]),))
            cleanup_empty_system_relationships_tag(conn)

    elif action_type == "media_name":
        desired_name = str(payload["after"] if forward else payload["before"])
        conn.execute(
            "UPDATE media SET display_name = ? WHERE id = ?",
            (desired_name, int(payload["media_id"])),
        )

    elif action_type == "favorite":
        desired_fav = 1 if bool(payload["after"] if forward else payload["before"]) else 0
        conn.execute(
            "UPDATE media SET is_favorite = ? WHERE id = ?",
            (desired_fav, int(payload["media_id"])),
        )

    elif action_type == "tag_parent":
        # Feature F-27 / F-28: Single-step Undo/Redo for graphical tag reparenting!
        tid = int(payload["tag_id"])
        raw_parent = payload["after"] if forward else payload["before"]
        next_parent = int(raw_parent) if raw_parent is not None else None
        conn.execute("UPDATE tags SET parent_id = ? WHERE id = ?", (next_parent, tid))

    elif action_type == "media_details":
        # Feature F-58 (US-58.1): Single-step Undo/Redo for media notes & custom metadata details!
        snap = payload["after"] if forward else payload["before"]
        conn.execute(
            """UPDATE media
               SET display_name = ?,
                   notes = ?,
                   creator_credit = ?,
                   source_origin = ?,
                   recorded_date = ?,
                   location_label = ?,
                   custom_details_json = ?
               WHERE id = ?""",
            (
                str(snap.get("display_name") or ""),
                str(snap.get("notes") or ""),
                str(snap.get("creator_credit") or ""),
                str(snap.get("source_origin") or ""),
                str(snap.get("recorded_date") or ""),
                str(snap.get("location_label") or ""),
                str(snap.get("custom_details_json") or "[]"),
                int(payload["media_id"]),
            ),
        )

    elif action_type == "face_decisions_batch":
        # Feature F-60 (US-60.3): Single-step Undo/Redo for face Confirm / Reject / Ignore / Cluster-Name actions!
        now = utc_now()
        affected_pids: set[int] = set()

        # 1. If a brand-new Person was created as part of cluster naming, create/remove it on Redo/Undo
        created_person = payload.get("created_person")
        if isinstance(created_person, dict) and created_person.get("id"):
            cp_id = int(created_person["id"])
            if forward:
                conn.execute(
                    """INSERT OR IGNORE INTO persons(
                           id, name, linked_tag_id, cover_face_id, notes, centroid_blob,
                           confirmed_count, created_at, updated_at
                       ) VALUES (?, ?, ?, NULL, ?, NULL, 0, ?, ?)""",
                    (
                        cp_id,
                        str(created_person["name"]),
                        created_person.get("linked_tag_id"),
                        str(created_person.get("notes") or ""),
                        str(created_person.get("created_at") or now),
                        now,
                    ),
                )
            affected_pids.add(cp_id)

        # 2. Restore media_faces assignment states
        for f_chg in payload.get("face_changes", []):
            fid = int(f_chg["face_id"])
            st_obj = f_chg["after"] if forward else f_chg["before"]
            prev_p = f_chg["before"].get("person_id")
            next_p = f_chg["after"].get("person_id")
            if prev_p is not None:
                affected_pids.add(int(prev_p))
            if next_p is not None:
                affected_pids.add(int(next_p))
            target_pid = st_obj.get("person_id")
            if target_pid is not None:
                p_exists = conn.execute("SELECT 1 FROM persons WHERE id = ?", (int(target_pid),)).fetchone()
                if not p_exists:
                    target_pid = None
            target_state = str(st_obj.get("assignment_state") or "unassigned")
            if target_pid is None and target_state == "confirmed":
                target_state = "unassigned"
            conn.execute(
                "UPDATE media_faces SET person_id = ?, assignment_state = ? WHERE id = ?",
                (target_pid, target_state, fid),
            )

        # 3. Restore face_decisions rows
        for d_chg in payload.get("decision_changes", []):
            fid = int(d_chg["face_id"])
            pid = int(d_chg["person_id"])
            affected_pids.add(pid)
            desired_dec = d_chg["after"] if forward else d_chg["before"]
            if desired_dec is None:
                conn.execute(
                    "DELETE FROM face_decisions WHERE face_id = ? AND person_id = ?",
                    (fid, pid),
                )
            else:
                p_exists = conn.execute("SELECT 1 FROM persons WHERE id = ?", (pid,)).fetchone()
                f_exists = conn.execute("SELECT 1 FROM media_faces WHERE id = ?", (fid,)).fetchone()
                if p_exists and f_exists:
                    conn.execute(
                        """INSERT INTO face_decisions(face_id, person_id, decision, decided_by, created_at)
                           VALUES (?, ?, ?, ?, ?)
                           ON CONFLICT(face_id, person_id) DO UPDATE SET
                               decision = excluded.decision,
                               decided_by = excluded.decided_by,
                               created_at = excluded.created_at""",
                        (fid, pid, str(desired_dec), str(d_chg.get("decided_by") or "Quix"), now),
                    )

        # 4. If Undo reverses a newly created Person from cluster naming, remove empty created Person
        if not forward and isinstance(created_person, dict) and created_person.get("id"):
            cp_id = int(created_person["id"])
            rem_cnt = int(
                conn.execute("SELECT COUNT(*) AS n FROM media_faces WHERE person_id = ?", (cp_id,)).fetchone()["n"]
            )
            if rem_cnt == 0:
                conn.execute("DELETE FROM persons WHERE id = ?", (cp_id,))
                affected_pids.discard(cp_id)

        # 5. Restore linked tag auto-assignments on media_tags
        for t_chg in payload.get("tag_changes", []):
            mid = int(t_chg["media_id"])
            tid = int(t_chg["tag_id"])
            want_tag = bool(t_chg["after"] if forward else t_chg["before"])
            if want_tag:
                t_exists = conn.execute("SELECT 1 FROM tags WHERE id = ?", (tid,)).fetchone()
                if t_exists:
                    conn.execute(
                        "INSERT OR IGNORE INTO media_tags(media_id, tag_id, assigned_at) VALUES (?, ?, ?)",
                        (mid, tid, now),
                    )
            else:
                conn.execute("DELETE FROM media_tags WHERE media_id = ? AND tag_id = ?", (mid, tid))

        from .face_matching import recompute_person_centroids_for_ids
        recompute_person_centroids_for_ids(conn, sorted(affected_pids))

    else:
        raise ValueError(f"Unknown history action: {action_type}")


def get_history_state(conn: sqlite3.Connection) -> dict[str, bool]:
    """Return whether Undo and Redo actions are currently available."""
    can_undo = conn.execute("SELECT 1 FROM action_log WHERE undone = 0 LIMIT 1").fetchone() is not None
    can_redo = conn.execute("SELECT 1 FROM action_log WHERE undone = 1 LIMIT 1").fetchone() is not None
    return {"can_undo": can_undo, "can_redo": can_redo}


def get_stats(conn: sqlite3.Connection, catalog_id: int | None = None) -> dict[str, int]:
    """Summarize active catalog(s), favorites, pending renames, duplicates & Recycle Bin counts."""
    cat_clause = " AND m.catalog_id = ?" if catalog_id is not None else ""
    cat_args: list[Any] = [int(catalog_id)] if catalog_id is not None else []

    active = conn.execute(
        f"SELECT COUNT(*) AS n FROM media m WHERE m.missing = 0 AND m.recycled = 0{cat_clause}",
        cat_args,
    ).fetchone()["n"]
    missing = conn.execute(
        f"SELECT COUNT(*) AS n FROM media m WHERE m.missing = 1 AND m.recycled = 0{cat_clause}",
        cat_args,
    ).fetchone()["n"]
    videos = conn.execute(
        f"SELECT COUNT(*) AS n FROM media m WHERE m.missing = 0 AND m.recycled = 0 AND m.media_type = 'video'{cat_clause}",
        cat_args,
    ).fetchone()["n"]
    images = conn.execute(
        f"SELECT COUNT(*) AS n FROM media m WHERE m.missing = 0 AND m.recycled = 0 AND m.media_type = 'image'{cat_clause}",
        cat_args,
    ).fetchone()["n"]
    favorites = conn.execute(
        f"SELECT COUNT(*) AS n FROM media m WHERE m.missing = 0 AND m.recycled = 0 AND m.is_favorite = 1{cat_clause}",
        cat_args,
    ).fetchone()["n"]
    recycled = conn.execute(
        f"SELECT COUNT(*) AS n FROM media m WHERE m.recycled = 1{cat_clause}",
        cat_args,
    ).fetchone()["n"]
    tagged = conn.execute(
        f"""SELECT COUNT(DISTINCT m.id) AS n FROM media m
            JOIN media_tags mt ON mt.media_id = m.id
            WHERE m.missing = 0 AND m.recycled = 0{cat_clause}""",
        cat_args,
    ).fetchone()["n"]
    tag_count = conn.execute("SELECT COUNT(*) AS n FROM tags WHERE COALESCE(is_system, 0) = 0").fetchone()["n"]
    collection_count = conn.execute("SELECT COUNT(*) AS n FROM tags WHERE is_collection = 1").fetchone()["n"]
    catalog_count = conn.execute("SELECT COUNT(*) AS n FROM catalogs").fetchone()["n"]
    pending_renames = conn.execute(
        f"""SELECT COUNT(DISTINCT m.id) AS n
            FROM media m
            JOIN media_tags mt ON mt.media_id = m.id
            WHERE m.missing = 0 AND m.recycled = 0{cat_clause}
              AND m.filename = m.original_filename
              AND NOT EXISTS (
                  SELECT 1 FROM file_rename_history rh WHERE rh.media_id = m.id
              )""",
        cat_args,
    ).fetchone()["n"]
    renamed_files = conn.execute(
        f"""SELECT COUNT(*) AS n FROM media m
            WHERE m.missing = 0 AND m.recycled = 0{cat_clause}
              AND (m.filename != m.original_filename
                   OR EXISTS (SELECT 1 FROM file_rename_history rh WHERE rh.media_id = m.id))""",
        cat_args,
    ).fetchone()["n"]
    thumbnails = conn.execute(
        f"SELECT COUNT(*) AS n FROM media m WHERE m.missing = 0 AND m.recycled = 0 AND m.thumbnail_file != ''{cat_clause}",
        cat_args,
    ).fetchone()["n"]
    potential_duplicates = conn.execute(
        f"""SELECT COALESCE(SUM(cnt - 1), 0) AS n FROM (
                SELECT COUNT(*) AS cnt FROM media m
                WHERE m.missing = 0 AND m.recycled = 0 AND m.size_bytes > 0{cat_clause}
                GROUP BY m.size_bytes HAVING COUNT(*) > 1
            )""",
        cat_args,
    ).fetchone()["n"]
    return {
        "total": int(active),
        "videos": int(videos),
        "images": int(images),
        "favorites": int(favorites),
        "recycled": int(recycled),
        "tagged": int(tagged),
        "untagged": int(active - tagged),
        "missing": int(missing),
        "tags": int(tag_count),
        "collections": int(collection_count),
        "catalogs": int(catalog_count),
        "pending_renames": int(pending_renames),
        "renamed_files": int(renamed_files),
        "thumbnails": int(thumbnails),
        "potential_duplicates": int(potential_duplicates),
        "people": int(conn.execute("SELECT COUNT(*) AS n FROM persons").fetchone()["n"]),
        "detected_faces": int(
            conn.execute(
                f"""SELECT COUNT(*) AS n FROM media_faces mf
                    JOIN media m ON m.id = mf.media_id
                    WHERE m.missing = 0 AND m.recycled = 0{cat_clause}""",
                cat_args,
            ).fetchone()["n"]
        ),
    }
