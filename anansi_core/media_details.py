"""Per-media extended metadata notes, provenance fields & custom key-value details (Feature F-58).

Manages:
  - Structured & freeform catalog metadata fields stored on `media`:
      `display_name`, `notes`, `creator_credit`, `source_origin`,
      `recorded_date`, `location_label`, and `custom_details_json` (`[{"key", "value"}, ...]`).
  - Atomic validation, reversible `action_log` Undo/Redo snapshots (`media_details`),
    and `CS-08` username-attributed `user_history` logging (`media_details_updated`).
  - Automatic `.xmp` sidecar refresh when `metadata_write_mode == 'xmp_sidecar'` or an
    existing companion `<filename>.xmp` sidecar is already present on disk.
  - Non-destructive detail consolidation when merging duplicate files (`US-58.3`).
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

from .db import get_setting, record_action
from .users import record_user_event


def parse_custom_details_json(raw_value: Any) -> list[dict[str, str]]:
    """Parse `custom_details_json` (JSON string, list, or dict) into clean `[{"key", "value"}, ...]`."""
    parsed: Any = raw_value
    if isinstance(raw_value, str):
        text = raw_value.strip()
        if not text:
            return []
        try:
            parsed = json.loads(text)
        except json.JSONDecodeError:
            return []

    items: list[dict[str, str]] = []
    if isinstance(parsed, dict):
        for k, v in parsed.items():
            ks = str(k or "").strip()[:80]
            vs = str(v if v is not None else "").strip()[:1000]
            if ks:
                items.append({"key": ks, "value": vs})
    elif isinstance(parsed, list):
        for entry in parsed:
            if isinstance(entry, dict):
                ks = str(entry.get("key") or "").strip()[:80]
                vs = str(entry.get("value") if entry.get("value") is not None else "").strip()[:1000]
                if ks:
                    items.append({"key": ks, "value": vs})
    return items[:40]


def normalize_custom_details_input(raw_input: Any) -> list[dict[str, str]]:
    """Validate and normalize user-submitted `custom_details` (max 40 pairs, deduplicated case-insensitively)."""
    if raw_input is None or raw_input == "":
        return []
    if isinstance(raw_input, dict):
        candidates = [{"key": k, "value": v} for k, v in raw_input.items()]
    elif isinstance(raw_input, list):
        candidates = raw_input
    else:
        raise ValueError("custom_details must be a list of {key, value} objects or a key-value object.")

    cleaned: list[dict[str, str]] = []
    seen_lower: dict[str, int] = {}
    for entry in candidates:
        if not isinstance(entry, dict):
            raise ValueError("Each custom detail entry must be an object with 'key' and 'value'.")
        k = str(entry.get("key") or "").strip()
        v = str(entry.get("value") if entry.get("value") is not None else "").strip()
        if not k and not v:
            continue
        if not k:
            raise ValueError("Custom detail fields with a value must also have a field name.")
        if len(k) > 80:
            raise ValueError("Custom detail field names cannot exceed 80 characters.")
        if len(v) > 1000:
            raise ValueError(f"Custom detail value for “{k}” cannot exceed 1,000 characters.")
        low = k.lower()
        if low in seen_lower:
            cleaned[seen_lower[low]] = {"key": k, "value": v}
        else:
            if len(cleaned) >= 40:
                raise ValueError("A media item can store at most 40 custom detail fields.")
            seen_lower[low] = len(cleaned)
            cleaned.append({"key": k, "value": v})
    return cleaned


def format_media_details_fields(row: sqlite3.Row | dict[str, Any]) -> dict[str, Any]:
    """Extract normalized notes & structured/custom metadata detail fields from a `media` row."""
    rdict = dict(row) if not isinstance(row, dict) else row
    notes = str(rdict.get("notes") or "")
    creator = str(rdict.get("creator_credit") or "")
    source = str(rdict.get("source_origin") or "")
    rec_date = str(rdict.get("recorded_date") or "")
    loc = str(rdict.get("location_label") or "")
    custom_list = parse_custom_details_json(rdict.get("custom_details_json"))

    filled_structured = sum(1 for val in (notes.strip(), creator.strip(), source.strip(), rec_date.strip(), loc.strip()) if val)
    total_detail_count = filled_structured + len(custom_list)
    return {
        "notes": notes,
        "creator_credit": creator,
        "source_origin": source,
        "recorded_date": rec_date,
        "location_label": loc,
        "custom_details": custom_list,
        "has_metadata_details": total_detail_count > 0,
        "metadata_details_count": total_detail_count,
    }


def _clean_bounded_text(val: Any, field_label: str, max_len: int, *, single_line: bool = True) -> str:
    text = str(val if val is not None else "")
    if single_line:
        text = " ".join(text.splitlines()).strip()
    else:
        text = text.replace("\r\n", "\n").replace("\r", "\n").strip()
    if len(text) > max_len:
        raise ValueError(f"{field_label} cannot exceed {max_len:,} characters.")
    return text


def update_media_metadata_details(
    conn: sqlite3.Connection,
    media_id: int,
    body: dict[str, Any],
) -> dict[str, Any]:
    """Validate & save notes + structured/custom metadata details with Undo/Redo & CS-08 logging (US-58.1)."""
    row = conn.execute(
        "SELECT * FROM media WHERE id = ? AND missing = 0 AND recycled = 0",
        (media_id,),
    ).fetchone()
    if not row:
        raise LookupError("Active media file was not found.")

    before_custom = parse_custom_details_json(row["custom_details_json"])
    before_snap = {
        "display_name": str(row["display_name"] or row["filename"]),
        "notes": str(row["notes"] or ""),
        "creator_credit": str(row["creator_credit"] or ""),
        "source_origin": str(row["source_origin"] or ""),
        "recorded_date": str(row["recorded_date"] or ""),
        "location_label": str(row["location_label"] or ""),
        "custom_details_json": json.dumps(before_custom, ensure_ascii=False, separators=(",", ":")),
    }

    if "display_name" in body:
        raw_disp = _clean_bounded_text(body.get("display_name"), "Title / display name", 240, single_line=True)
        next_disp = raw_disp or str(row["filename"])
    else:
        next_disp = before_snap["display_name"]

    next_notes = (
        _clean_bounded_text(body.get("notes"), "Notes", 10_000, single_line=False)
        if "notes" in body else before_snap["notes"]
    )
    next_creator = (
        _clean_bounded_text(body.get("creator_credit"), "Creator / credit", 240, single_line=True)
        if "creator_credit" in body else before_snap["creator_credit"]
    )
    next_source = (
        _clean_bounded_text(body.get("source_origin"), "Source / origin", 500, single_line=True)
        if "source_origin" in body else before_snap["source_origin"]
    )
    next_date = (
        _clean_bounded_text(body.get("recorded_date"), "Recorded date", 64, single_line=True)
        if "recorded_date" in body else before_snap["recorded_date"]
    )
    next_loc = (
        _clean_bounded_text(body.get("location_label"), "Location", 240, single_line=True)
        if "location_label" in body else before_snap["location_label"]
    )
    next_custom = (
        normalize_custom_details_input(body.get("custom_details"))
        if "custom_details" in body else before_custom
    )
    next_custom_json = json.dumps(next_custom, ensure_ascii=False, separators=(",", ":"))

    after_snap = {
        "display_name": next_disp,
        "notes": next_notes,
        "creator_credit": next_creator,
        "source_origin": next_source,
        "recorded_date": next_date,
        "location_label": next_loc,
        "custom_details_json": next_custom_json,
    }

    changed = before_snap != after_snap
    sidecar_synced = False

    if changed:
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
                next_disp,
                next_notes,
                next_creator,
                next_source,
                next_date,
                next_loc,
                next_custom_json,
                media_id,
            ),
        )
        record_action(
            conn,
            "media_details",
            {"media_id": media_id, "before": before_snap, "after": after_snap},
        )

        changed_fields = [
            k for k in ("display_name", "notes", "creator_credit", "source_origin", "recorded_date", "location_label")
            if before_snap[k] != after_snap[k]
        ]
        if before_snap["custom_details_json"] != after_snap["custom_details_json"]:
            changed_fields.append(f"custom_details ({len(next_custom)})")

        record_user_event(
            conn,
            action_type="media_details_updated",
            category="reviews",
            media_id=media_id,
            summary=f"Updated metadata details on “{next_disp}” ({', '.join(changed_fields)})",
            payload={"changed_fields": changed_fields, "custom_count": len(next_custom)},
        )

        from .metadata_writer import sidecar_path_for_media, write_media_file_metadata
        write_mode = get_setting(conn, "metadata_write_mode", "off").strip().lower()
        mpath = Path(str(row["path"]))
        if write_mode == "xmp_sidecar" or (mpath.is_file() and sidecar_path_for_media(mpath).is_file()):
            try:
                wres = write_media_file_metadata(conn, media_id, mode_override="xmp_sidecar")
                sidecar_synced = bool(wres.get("written"))
            except Exception:
                sidecar_synced = False

    updated_row = conn.execute("SELECT * FROM media WHERE id = ?", (media_id,)).fetchone()
    return {
        "ok": True,
        "media_id": media_id,
        "changed": changed,
        "sidecar_synced": sidecar_synced,
        "display_name": updated_row["display_name"] or updated_row["filename"],
        **format_media_details_fields(updated_row),
    }


def merge_duplicate_media_details(
    conn: sqlite3.Connection,
    primary_keep_id: int,
    recycle_media_ids: list[int],
) -> bool:
    """Consolidate non-empty notes, structured provenance & custom details from duplicates onto `primary_keep_id`."""
    if not recycle_media_ids:
        return False
    keeper = conn.execute("SELECT * FROM media WHERE id = ?", (primary_keep_id,)).fetchone()
    if not keeper:
        return False

    ph = ",".join("?" for _ in recycle_media_ids)
    dup_rows = conn.execute(
        f"SELECT * FROM media WHERE id IN ({ph}) ORDER BY id ASC",
        recycle_media_ids,
    ).fetchall()
    if not dup_rows:
        return False

    note_blocks: list[str] = []
    seen_notes: set[str] = set()
    for r in [keeper, *dup_rows]:
        nt = str(r["notes"] or "").strip()
        if nt and nt.lower() not in seen_notes:
            seen_notes.add(nt.lower())
            note_blocks.append(nt)
    merged_notes = "\n\n".join(note_blocks)[:10_000]

    def first_non_empty(col: str, cap: int) -> str:
        for r in [keeper, *dup_rows]:
            val = str(r[col] or "").strip()
            if val:
                return val[:cap]
        return ""

    merged_creator = first_non_empty("creator_credit", 240)
    merged_source = first_non_empty("source_origin", 500)
    merged_date = first_non_empty("recorded_date", 64)
    merged_loc = first_non_empty("location_label", 240)

    merged_custom: list[dict[str, str]] = []
    seen_keys: set[str] = set()
    for r in [keeper, *dup_rows]:
        for entry in parse_custom_details_json(r["custom_details_json"]):
            k_low = entry["key"].lower()
            if k_low not in seen_keys and len(merged_custom) < 40:
                seen_keys.add(k_low)
                merged_custom.append(entry)

    merged_custom_json = json.dumps(merged_custom, ensure_ascii=False, separators=(",", ":"))
    did_change = (
        merged_notes != str(keeper["notes"] or "")
        or merged_creator != str(keeper["creator_credit"] or "")
        or merged_source != str(keeper["source_origin"] or "")
        or merged_date != str(keeper["recorded_date"] or "")
        or merged_loc != str(keeper["location_label"] or "")
        or merged_custom_json != str(keeper["custom_details_json"] or "[]")
    )
    if did_change:
        conn.execute(
            """UPDATE media
               SET notes = ?,
                   creator_credit = ?,
                   source_origin = ?,
                   recorded_date = ?,
                   location_label = ?,
                   custom_details_json = ?
               WHERE id = ?""",
            (
                merged_notes,
                merged_creator,
                merged_source,
                merged_date,
                merged_loc,
                merged_custom_json,
                primary_keep_id,
            ),
        )
    return did_change
