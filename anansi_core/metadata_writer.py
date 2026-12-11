"""Opt-in 100% local file metadata & XMP sidecar writer (Feature F-18).

Implements the owner-approved 3-mode local provenance & tag writer invoked
during Rename/Move (or on demand):
  1. "off" (default): Store metadata strictly in SQLite (`anansi.sqlite3`).
  2. "xmp_sidecar": Write a standards-compliant Adobe/ISO `<filename>.xmp`
     sidecar file alongside the media file (`dc:subject`, `lr:hierarchicalSubject`,
     `xmp:Rating`, `xmpMM:PreservedFileName`, plus `anansi:OriginalFilename`,
     `anansi:OriginalPath`, `anansi:HeartCount`, and `anansi:EmojiReactions`).
     Never modifies media file bytes or SHA-256 hashes.
  3. "embed":
     - For `.png` and `.jpg`/`.jpeg`: Losslessly injects an XMP packet using
       only Python's standard library (`iTXt` chunk with CRC-32 for PNG; `APP1`
       `http://ns.adobe.com/xap/1.0/\x00` segment for JPEG) via atomic temp-file
       swap without recompressing pixels.
     - For video/other containers (`.mp4`, `.mov`, `.m4v`, `.mkv`, `.webp`, etc.):
       Uses locally installed `exiftool` or `ffmpeg -c copy` if found on `PATH`,
       falling back automatically to `.xmp` sidecar when neither local tool is
       installed so metadata is never dropped.

Companion sidecar synchronization (`sync_companion_xmp_sidecar`) ensures any
`<filename>.xmp` file automatically moves, renames, recycles, restores, or
cleans up alongside its parent media file.
"""

from __future__ import annotations

import os
import shutil
import sqlite3
import struct
import subprocess
import zlib
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape as xml_escape, quoteattr as xml_quoteattr

from .db import get_setting, utc_now
from .media_details import parse_custom_details_json
from .reactions import load_reactions_for_media_ids
from .tags import get_ancestor_chain, load_tag_map, load_tags_for_media_ids

XMP_JPEG_HEADER = b"http://ns.adobe.com/xap/1.0/\x00"
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
PNG_XMP_KEYWORD = b"XML:com.adobe.xmp"


def detect_local_metadata_tools() -> dict[str, bool]:
    """Detect optional local CLI tools on PATH without making any network calls (cached, B-009)."""
    from . import config
    return {
        "exiftool": config.which_cached("exiftool"),
        "ffmpeg": config.which_cached("ffmpeg"),
    }


def sidecar_path_for_media(media_path: Path) -> Path:
    """Return `<media_filename>.xmp` in the same folder (e.g. `clip.mp4.xmp`)."""
    return media_path.with_name(f"{media_path.name}.xmp")


def sync_companion_xmp_sidecar(old_media_path: Path, new_media_path: Path | None) -> bool:
    """Move, rename, or delete a companion `<filename>.xmp` sidecar alongside its media file.

    - When `new_media_path` is a Path: moves `<old_name>.xmp` -> `<new_name>.xmp` if present.
    - When `new_media_path` is None: unlinks `<old_name>.xmp` (ONLY invoked during
      confirmed manual Empty Recycle Bin permanent deletion).
    """
    old_xmp = sidecar_path_for_media(old_media_path)
    if not old_xmp.is_file() or old_xmp.is_symlink():
        return False

    try:
        if new_media_path is None:
            old_xmp.unlink()
            return True
        new_xmp = sidecar_path_for_media(new_media_path)
        if os.path.normcase(str(old_xmp)) == os.path.normcase(str(new_xmp)):
            return False
        new_xmp.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(old_xmp), str(new_xmp))
        return True
    except OSError:
        return False


def build_xmp_packet(
    *,
    original_filename: str,
    original_path: str,
    current_filename: str,
    display_name: str = "",
    is_favorite: bool,
    heart_count: int,
    reactions: list[dict[str, Any]],
    flat_tags: list[str],
    hierarchical_tags: list[str],
    notes: str = "",
    creator_credit: str = "",
    source_origin: str = "",
    recorded_date: str = "",
    location_label: str = "",
    custom_details: list[dict[str, str]] | None = None,
    face_regions: list[dict[str, Any]] | None = None,
    image_dimensions: tuple[int | None, int | None] | None = None,
) -> str:
    """Build a standards-compliant UTF-8 Adobe/ISO XMP XML packet including notes & custom details (F-18 & F-58)."""
    rating = "5" if is_favorite else "0"
    reactions_summary = ", ".join(
        f"{r['emoji']}:{r['count']}" for r in reactions if int(r.get("count", 0)) > 0
    )
    exported_at = utc_now()
    clean_title = display_name.strip() if display_name and display_name.strip() != current_filename else ""
    clean_notes = notes.strip()
    clean_creator = creator_credit.strip()
    clean_source = source_origin.strip()
    clean_date = recorded_date.strip()
    clean_loc = location_label.strip()
    clean_custom = custom_details or []

    dc_title_block = (
        "      <dc:title>\n        <rdf:Alt>\n"
        f'          <rdf:li xml:lang="x-default">{xml_escape(clean_title)}</rdf:li>\n'
        "        </rdf:Alt>\n      </dc:title>\n"
        if clean_title else ""
    )
    dc_desc_block = (
        "      <dc:description>\n        <rdf:Alt>\n"
        f'          <rdf:li xml:lang="x-default">{xml_escape(clean_notes)}</rdf:li>\n'
        "        </rdf:Alt>\n      </dc:description>\n"
        if clean_notes else ""
    )
    dc_creator_block = (
        "      <dc:creator>\n        <rdf:Seq>\n"
        f"          <rdf:li>{xml_escape(clean_creator)}</rdf:li>\n"
        "        </rdf:Seq>\n      </dc:creator>\n"
        if clean_creator else ""
    )

    dc_items = "\n".join(
        f"          <rdf:li>{xml_escape(tag)}</rdf:li>" for tag in flat_tags
    )
    lr_items = "\n".join(
        f"          <rdf:li>{xml_escape(htag)}</rdf:li>" for htag in hierarchical_tags
    )
    custom_items = "\n".join(
        f"          <rdf:li>{xml_escape(entry['key'])}: {xml_escape(entry['value'])}</rdf:li>"
        for entry in clean_custom if entry.get("key")
    )

    dc_block = (
        "      <dc:subject>\n        <rdf:Bag>\n"
        f"{dc_items}\n"
        "        </rdf:Bag>\n      </dc:subject>\n"
        if flat_tags else ""
    )
    lr_block = (
        "      <lr:hierarchicalSubject>\n        <rdf:Bag>\n"
        f"{lr_items}\n"
        "        </rdf:Bag>\n      </lr:hierarchicalSubject>\n"
        if hierarchical_tags else ""
    )
    rel_tags_only = [t for t in flat_tags if t.startswith("Rel-") and "/" in t]
    rel_xmp_items = "\n".join(
        f"          <rdf:li>{xml_escape(rt)}</rdf:li>" for rt in rel_tags_only
    )
    rel_xmp_block = (
        "      <anansi:Relationships>\n        <rdf:Bag>\n"
        f"{rel_xmp_items}\n"
        "        </rdf:Bag>\n      </anansi:Relationships>\n"
        if rel_xmp_items else ""
    )
    custom_block = (
        f"{rel_xmp_block}"
        + (
            "      <anansi:CustomDetails>\n        <rdf:Bag>\n"
            f"{custom_items}\n"
            "        </rdf:Bag>\n      </anansi:CustomDetails>\n"
            if custom_items else ""
        )
    )

    clean_regions = [r for r in (face_regions or []) if isinstance(r, dict) and str(r.get("person_name") or "").strip()]
    mwg_ns_attrs = ""
    mwg_regions_block = ""
    if clean_regions:
        mwg_ns_attrs = (
            '        xmlns:mwg-rs="http://www.metadataworkinggroup.com/schemas/regions/"\n'
            '        xmlns:stArea="http://ns.adobe.com/xmp/sType/Area#"\n'
            '        xmlns:stDim="http://ns.adobe.com/xap/1.0/sType/Dimensions#"\n'
        )
        dim_w, dim_h = (image_dimensions or (None, None))
        applied_dims_block = ""
        if dim_w and dim_h and int(dim_w) > 0 and int(dim_h) > 0:
            applied_dims_block = (
                '          <mwg-rs:AppliedToDimensions rdf:parseType="Resource">\n'
                f"            <stDim:w>{int(dim_w)}</stDim:w>\n"
                f"            <stDim:h>{int(dim_h)}</stDim:h>\n"
                "            <stDim:unit>pixel</stDim:unit>\n"
                "          </mwg-rs:AppliedToDimensions>\n"
            )
        reg_li_list: list[str] = []
        for reg in clean_regions:
            pname = str(reg["person_name"]).strip()
            bx = float(reg.get("bbox_x") or 0.0)
            by = float(reg.get("bbox_y") or 0.0)
            bw = float(reg.get("bbox_w") or 0.1)
            bh = float(reg.get("bbox_h") or 0.1)
            cx = max(0.0, min(1.0, bx + bw * 0.5))
            cy = max(0.0, min(1.0, by + bh * 0.5))
            fsec_val = reg.get("frame_sec")
            fsec_line = (
                f"\n                    anansi:FrameSec={xml_quoteattr(f'{float(fsec_val):.3f}')}"
                if fsec_val is not None else ""
            )
            reg_li_list.append(
                "              <rdf:li>\n"
                "                <rdf:Description\n"
                f"                    mwg-rs:Name={xml_quoteattr(pname)}\n"
                f'                    mwg-rs:Type="Face"{fsec_line}>\n'
                '                  <mwg-rs:Area rdf:parseType="Resource">\n'
                f"                    <stArea:x>{cx:.5f}</stArea:x>\n"
                f"                    <stArea:y>{cy:.5f}</stArea:y>\n"
                f"                    <stArea:w>{bw:.5f}</stArea:w>\n"
                f"                    <stArea:h>{bh:.5f}</stArea:h>\n"
                "                    <stArea:unit>normalized</stArea:unit>\n"
                "                  </mwg-rs:Area>\n"
                "                </rdf:Description>\n"
                "              </rdf:li>"
            )
        reg_items_xml = "\n".join(reg_li_list)
        mwg_regions_block = (
            '      <mwg-rs:Regions rdf:parseType="Resource">\n'
            f"{applied_dims_block}"
            "        <mwg-rs:RegionList>\n"
            "          <rdf:Bag>\n"
            f"{reg_items_xml}\n"
            "          </rdf:Bag>\n"
            "        </mwg-rs:RegionList>\n"
            "      </mwg-rs:Regions>\n"
        )

    extra_attrs = ""
    if clean_creator:
        extra_attrs += f"        anansi:CreatorCredit={xml_quoteattr(clean_creator)}\n"
    if clean_source:
        extra_attrs += f"        anansi:SourceOrigin={xml_quoteattr(clean_source)}\n"
    if clean_date:
        extra_attrs += f"        anansi:RecordedDate={xml_quoteattr(clean_date)}\n"
    if clean_loc:
        extra_attrs += f"        anansi:Location={xml_quoteattr(clean_loc)}\n"

    return (
        '<?xpacket begin="\ufeff" id="W5M0MpCehiHzreSzNTczkc9d"?>\n'
        '<x:xmpmeta xmlns:x="adobe:ns:meta/" x:xmptk="anansi local catalog">\n'
        '  <rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">\n'
        '    <rdf:Description rdf:about=""\n'
        '        xmlns:dc="http://purl.org/dc/elements/1.1/"\n'
        '        xmlns:xmp="http://ns.adobe.com/xap/1.0/"\n'
        '        xmlns:xmpMM="http://ns.adobe.com/xap/1.0/mm/"\n'
        '        xmlns:lr="http://ns.adobe.com/lightroom/1.0/"\n'
        '        xmlns:anansi="https://anansi.local/ns/1.0/"\n'
        f"{mwg_ns_attrs}"
        f"        xmp:Rating={xml_quoteattr(rating)}\n"
        f"        xmpMM:PreservedFileName={xml_quoteattr(original_filename)}\n"
        f"        anansi:OriginalFilename={xml_quoteattr(original_filename)}\n"
        f"        anansi:OriginalPath={xml_quoteattr(original_path)}\n"
        f"        anansi:CurrentFilename={xml_quoteattr(current_filename)}\n"
        f"        anansi:Favorite={xml_quoteattr('true' if is_favorite else 'false')}\n"
        f"        anansi:HeartCount={xml_quoteattr(str(heart_count))}\n"
        f"        anansi:EmojiReactions={xml_quoteattr(reactions_summary)}\n"
        f"{extra_attrs}"
        f"        anansi:UpdatedAt={xml_quoteattr(exported_at)}>\n"
        f"{dc_title_block}"
        f"{dc_desc_block}"
        f"{dc_creator_block}"
        f"{dc_block}"
        f"{lr_block}"
        f"{custom_block}"
        f"{mwg_regions_block}"
        "    </rdf:Description>\n"
        "  </rdf:RDF>\n"
        "</x:xmpmeta>\n"
        '<?xpacket end="w"?>\n'
    )


def _make_png_chunk(chunk_type: bytes, chunk_data: bytes) -> bytes:
    """Pack a binary PNG chunk with big-endian length and IEEE CRC-32."""
    crc = zlib.crc32(chunk_type + chunk_data) & 0xFFFFFFFF
    return struct.pack(">I", len(chunk_data)) + chunk_type + chunk_data + struct.pack(">I", crc)


def embed_xmp_in_png_bytes(png_bytes: bytes, xmp_xml: str) -> bytes:
    """Losslessly inject or replace an `iTXt` XMP chunk before `IEND` in a PNG image.

    Zero pixel data (`IDAT`) is decoded or altered. Raises ValueError if the
    input bytes are not a valid PNG stream.
    """
    if len(png_bytes) < 24 or png_bytes[:8] != PNG_SIGNATURE:
        raise ValueError("Not a valid PNG file.")

    # iTXt layout: Keyword\0 + CompressionFlag(0) + CompressionMethod(0) + LangTag\0 + TranslatedKeyword\0 + UTF8Text
    itxt_payload = PNG_XMP_KEYWORD + b"\x00\x00\x00\x00\x00" + xmp_xml.encode("utf-8")
    new_xmp_chunk = _make_png_chunk(b"iTXt", itxt_payload)

    out_chunks: list[bytes] = [PNG_SIGNATURE]
    offset = 8
    size = len(png_bytes)
    inserted = False

    while offset + 8 <= size:
        length = struct.unpack(">I", png_bytes[offset: offset + 4])[0]
        ctype = png_bytes[offset + 4: offset + 8]
        chunk_end = offset + 12 + length
        if chunk_end > size:
            raise ValueError("Truncated PNG chunk encountered.")
        raw_chunk = png_bytes[offset:chunk_end]
        cdata = png_bytes[offset + 8: offset + 8 + length]

        # Skip any previous XMP iTXt chunk so repeated renames replace cleanly
        if ctype == b"iTXt" and cdata.startswith(PNG_XMP_KEYWORD + b"\x00"):
            offset = chunk_end
            continue

        if ctype == b"IEND" and not inserted:
            out_chunks.append(new_xmp_chunk)
            inserted = True

        out_chunks.append(raw_chunk)
        offset = chunk_end
        if ctype == b"IEND":
            break

    if not inserted:
        raise ValueError("PNG file is missing IEND terminator.")
    return b"".join(out_chunks)


def embed_xmp_in_jpeg_bytes(jpeg_bytes: bytes, xmp_xml: str) -> bytes:
    """Losslessly inject or replace a standard XMP `APP1` segment in a JPEG image.

    Leaves compressed entropy scan data completely untouched. Raises ValueError
    if the file is not a standard JPEG or if the XMP payload exceeds 65 KB.
    """
    if len(jpeg_bytes) < 4 or jpeg_bytes[:2] != b"\xff\xd8":
        raise ValueError("Not a valid JPEG file.")

    app1_payload = XMP_JPEG_HEADER + xmp_xml.encode("utf-8")
    if len(app1_payload) + 2 > 65535:
        raise ValueError("XMP packet exceeds single JPEG APP1 segment size limit.")
    new_app1 = b"\xff\xe1" + struct.pack(">H", len(app1_payload) + 2) + app1_payload

    # Walk JPEG segments after SOI (FF D8) up to SOS (FF DA) or EOI (FF D9),
    # stripping any existing XMP APP1 segment so we can place the fresh one cleanly.
    kept_segments: list[bytes] = []
    idx = 2
    size = len(jpeg_bytes)
    tail_from = 2

    while idx + 1 < size:
        if jpeg_bytes[idx] != 0xFF:
            tail_from = idx
            break
        while idx < size and jpeg_bytes[idx] == 0xFF:
            idx += 1
        if idx >= size:
            tail_from = size
            break
        marker = jpeg_bytes[idx]
        idx += 1

        # Start of Scan (0xDA) or End of Image (0xD9): everything from marker start onward is kept verbatim
        if marker in {0xDA, 0xD9} or (0xD0 <= marker <= 0xD7) or marker == 0x01:
            tail_from = idx - 2
            break
        if idx + 2 > size:
            raise ValueError("Truncated JPEG segment header.")
        seg_len = struct.unpack(">H", jpeg_bytes[idx: idx + 2])[0]
        if seg_len < 2 or idx + seg_len > size:
            raise ValueError("Truncated JPEG segment body.")
        seg_data = jpeg_bytes[idx + 2: idx + seg_len]
        full_seg = b"\xff" + bytes([marker]) + jpeg_bytes[idx: idx + seg_len]

        if not (marker == 0xE1 and seg_data.startswith(XMP_JPEG_HEADER)):
            kept_segments.append(full_seg)
        idx += seg_len
        tail_from = idx

    # Keep any leading APP0 (JFIF) or APP1 (Exif) first if present, then insert XMP APP1
    if kept_segments and kept_segments[0][:2] in {b"\xff\xe0", b"\xff\xe1"}:
        return b"\xff\xd8" + kept_segments[0] + new_app1 + b"".join(kept_segments[1:]) + jpeg_bytes[tail_from:]
    return b"\xff\xd8" + new_app1 + b"".join(kept_segments) + jpeg_bytes[tail_from:]


def _atomic_write_bytes(target_path: Path, payload: bytes, preserve_mtime_ns: int | None) -> os.stat_result:
    """Write `payload` to a sibling temp file and atomically replace `target_path`."""
    tmp_path = target_path.parent / f".anansi_meta_tmp_{os.getpid()}_{target_path.name}"
    try:
        tmp_path.write_bytes(payload)
        if preserve_mtime_ns is not None:
            stat_now = tmp_path.stat()
            os.utime(tmp_path, ns=(stat_now.st_atime_ns, preserve_mtime_ns))
        tmp_path.replace(target_path)
        return target_path.stat()
    finally:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass


def _try_local_cli_embed(
    media_path: Path,
    *,
    flat_tags: list[str],
    original_filename: str,
    original_path: str,
    is_favorite: bool,
    heart_count: int,
    notes: str = "",
    creator_credit: str = "",
    source_origin: str = "",
    recorded_date: str = "",
    location_label: str = "",
    custom_details: list[dict[str, str]] | None = None,
    preserve_mtime_ns: int | None,
) -> tuple[bool, str]:
    """Attempt lossless local container metadata writing via `exiftool` or `ffmpeg` if on PATH."""
    detail_kv = "; ".join(
        f"{d['key']}={d['value']}" for d in (custom_details or []) if d.get("key")
    )
    extra_parts = [
        p for p in (
            f"creator={creator_credit}" if creator_credit else "",
            f"source={source_origin}" if source_origin else "",
            f"date={recorded_date}" if recorded_date else "",
            f"location={location_label}" if location_label else "",
            f"details={detail_kv}" if detail_kv else "",
            f"notes={notes}" if notes else "",
        )
        if p
    ]
    extra_str = (" | " + " | ".join(extra_parts)) if extra_parts else ""
    comment_summary = (
        f"anansi | original={original_filename} | origin_path={original_path} | "
        f"favorite={'yes' if is_favorite else 'no'} | hearts={heart_count} | "
        f"tags={', '.join(flat_tags)}{extra_str}"
    )

    exiftool_bin = shutil.which("exiftool")
    if exiftool_bin:
        cmd = [
            exiftool_bin,
            "-overwrite_original",
            "-q",
            f"-XMP-xmpMM:PreservedFileName={original_filename}",
            f"-XMP-xmp:Rating={'5' if is_favorite else '0'}",
            f"-Comment={comment_summary}",
            *([f"-XMP-dc:Description={notes}"] if notes else []),
            *([f"-XMP-dc:Creator={creator_credit}"] if creator_credit else []),
            "-XMP-dc:Subject=",
        ]
        for tname in flat_tags:
            cmd.append(f"-XMP-dc:Subject+={tname}")
        cmd.append(str(media_path))
        try:
            proc = subprocess.run(cmd, capture_output=True, timeout=15, check=False)
            if proc.returncode == 0 and media_path.is_file():
                if preserve_mtime_ns is not None:
                    st = media_path.stat()
                    os.utime(media_path, ns=(st.st_atime_ns, preserve_mtime_ns))
                return True, "embedded_exiftool"
        except (OSError, subprocess.SubprocessError):
            pass

    ffmpeg_bin = shutil.which("ffmpeg")
    suffix = media_path.suffix.lower()
    if ffmpeg_bin and suffix in {".mp4", ".m4v", ".mov", ".mkv"}:
        tmp_out = media_path.parent / f".anansi_ffmeta_{os.getpid()}{suffix}"
        try:
            proc = subprocess.run(
                [
                    ffmpeg_bin, "-hide_banner", "-loglevel", "error", "-y",
                    "-i", str(media_path),
                    "-map", "0",
                    "-c", "copy",
                    "-metadata", f"comment={comment_summary}",
                    "-metadata", f"grouping={', '.join(flat_tags)}",
                    *(["-metadata", f"description={notes}"] if notes else []),
                    *(["-metadata", f"artist={creator_credit}"] if creator_credit else []),
                    *(["-metadata", f"date={recorded_date}"] if recorded_date else []),
                    str(tmp_out),
                ],
                capture_output=True,
                timeout=25,
                check=False,
            )
            if proc.returncode == 0 and tmp_out.is_file() and tmp_out.stat().st_size > 0:
                if preserve_mtime_ns is not None:
                    st = tmp_out.stat()
                    os.utime(tmp_out, ns=(st.st_atime_ns, preserve_mtime_ns))
                tmp_out.replace(media_path)
                return True, "embedded_ffmpeg"
        except (OSError, subprocess.SubprocessError):
            pass
        finally:
            if tmp_out.exists():
                try:
                    tmp_out.unlink()
                except OSError:
                    pass

    return False, ""


def write_media_file_metadata(
    conn: sqlite3.Connection,
    media_id: int,
    mode_override: str | None = None,
) -> dict[str, Any]:
    """Write file provenance & tag metadata according to `metadata_write_mode` (Feature F-18).

    Returns a dictionary summarizing the action taken (`method`, `sidecar_path`,
    `bytes_modified`) and updates `media.size_bytes` / `mtime_ns` / `sha256`
    cache whenever direct embedding alters file bytes.
    """
    mode = (mode_override or get_setting(conn, "metadata_write_mode", "off")).strip().lower()
    if mode not in {"off", "xmp_sidecar", "embed"} or mode == "off":
        return {"written": False, "mode": "off", "method": "none"}

    preserve_mtime = get_setting(conn, "metadata_preserve_mtime", "true") == "true"

    media = conn.execute(
        "SELECT * FROM media WHERE id = ? AND missing = 0 AND recycled = 0",
        (media_id,),
    ).fetchone()
    if not media:
        raise LookupError("Active media file was not found.")

    media_path = Path(str(media["path"]))
    if not media_path.is_file():
        raise LookupError("Media file is missing on disk.")

    before_stat = media_path.stat()
    target_mtime_ns = before_stat.st_mtime_ns if preserve_mtime else None

    tag_map = load_tag_map(conn)
    tags_list = load_tags_for_media_ids(conn, [media_id]).get(media_id, [])
    reactions_list = load_reactions_for_media_ids(conn, [media_id]).get(media_id, [])

    flat_tags: list[str] = [str(t["name"]) for t in tags_list]
    hierarchical_tags: list[str] = []
    for t in tags_list:
        tid = int(t["id"])
        anc_names = [tag_map[aid]["name"] for aid in get_ancestor_chain(tid, tag_map) if aid in tag_map]
        hierarchical_tags.append("|".join([*anc_names, str(t["name"])]))

    orig_filename = str(media["original_filename"] or media["filename"])
    orig_path = str(media["original_path"] or media["path"])

    custom_details_list = parse_custom_details_json(media["custom_details_json"])
    notes_val = str(media["notes"] or "")
    creator_val = str(media["creator_credit"] or "")
    source_val = str(media["source_origin"] or "")
    rec_date_val = str(media["recorded_date"] or "")
    loc_val = str(media["location_label"] or "")

    confirmed_face_rows = conn.execute(
        """SELECT p.name AS person_name, mf.frame_sec, mf.bbox_x, mf.bbox_y, mf.bbox_w, mf.bbox_h
           FROM media_faces mf
           JOIN persons p ON p.id = mf.person_id
           WHERE mf.media_id = ? AND mf.assignment_state = 'confirmed'
           ORDER BY COALESCE(mf.frame_sec, -1.0) ASC, mf.bbox_x ASC, mf.id ASC""",
        (media_id,),
    ).fetchall()
    face_regions_list = [dict(r) for r in confirmed_face_rows]
    dim_pair = (
        media["video_width"] or media["thumbnail_width"],
        media["video_height"] or media["thumbnail_height"],
    )

    xmp_xml = build_xmp_packet(
        original_filename=orig_filename,
        original_path=orig_path,
        current_filename=str(media["filename"]),
        display_name=str(media["display_name"] or media["filename"]),
        is_favorite=bool(media["is_favorite"]),
        heart_count=int(media["heart_count"] or 0),
        reactions=reactions_list,
        flat_tags=flat_tags,
        hierarchical_tags=hierarchical_tags,
        notes=notes_val,
        creator_credit=creator_val,
        source_origin=source_val,
        recorded_date=rec_date_val,
        location_label=loc_val,
        custom_details=custom_details_list,
        face_regions=face_regions_list,
        image_dimensions=dim_pair,
    )

    if mode == "embed":
        suffix = media_path.suffix.lower()
        embedded_method = ""
        try:
            if suffix == ".png":
                updated_bytes = embed_xmp_in_png_bytes(media_path.read_bytes(), xmp_xml)
                _atomic_write_bytes(media_path, updated_bytes, target_mtime_ns)
                embedded_method = "embedded_png_itxt"
            elif suffix in {".jpg", ".jpeg"}:
                updated_bytes = embed_xmp_in_jpeg_bytes(media_path.read_bytes(), xmp_xml)
                _atomic_write_bytes(media_path, updated_bytes, target_mtime_ns)
                embedded_method = "embedded_jpeg_app1"
            else:
                ok_cli, cli_method = _try_local_cli_embed(
                    media_path,
                    flat_tags=flat_tags,
                    original_filename=orig_filename,
                    original_path=orig_path,
                    is_favorite=bool(media["is_favorite"]),
                    heart_count=int(media["heart_count"] or 0),
                    notes=notes_val,
                    creator_credit=creator_val,
                    source_origin=source_val,
                    recorded_date=rec_date_val,
                    location_label=loc_val,
                    custom_details=custom_details_list,
                    preserve_mtime_ns=target_mtime_ns,
                )
                if ok_cli:
                    embedded_method = cli_method
        except (OSError, ValueError):
            embedded_method = ""

        if embedded_method:
            after_stat = media_path.stat()
            # Invalidate cached SHA-256 because embedded metadata intentionally altered file bytes!
            conn.execute(
                """UPDATE media
                   SET size_bytes = ?, mtime_ns = ?, sha256_hex = '', sha256_mtime_ns = NULL
                   WHERE id = ?""",
                (after_stat.st_size, after_stat.st_mtime_ns, media_id),
            )
            return {
                "written": True,
                "mode": "embed",
                "method": embedded_method,
                "bytes_modified": True,
                "sidecar_path": None,
            }

    # Mode == "xmp_sidecar" OR graceful fallback from "embed" for unsupported containers:
    sidecar = sidecar_path_for_media(media_path)
    _atomic_write_bytes(sidecar, xmp_xml.encode("utf-8"), target_mtime_ns)
    return {
        "written": True,
        "mode": mode,
        "method": "xmp_sidecar" if mode == "xmp_sidecar" else "xmp_sidecar_fallback",
        "bytes_modified": False,
        "sidecar_path": str(sidecar),
    }
