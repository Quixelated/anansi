"""anansi_core: modular local-only backend package for anansi.

Submodules are split by single responsibility (Feature F-22):
  - config: paths, extension allowlists, MIME types, and filename rules
  - db: SQLite connection management, zero-loss migrations, settings & Undo/Redo
  - scanner: local storage/network-mount guard & background directory walker
  - tags: tag graph, priorities, conflict advisor, deep hierarchies & bulk ops
  - reactions: Unicode emoji validation, reaction queries & bulk favorites
  - metadata_writer: opt-in .xmp sidecar & lossless PNG/JPEG/CLI metadata embedder
  - thumbnails: pure-stdlib PNG/JPEG parser, ~400px storage & local ffmpeg helper
  - recycle: same-drive .anansi_recycle quarantine, restore & manual-only purge
  - renamer: tag-prefixed filename engine, move-on-rename, guard & force sync
  - duplicates: two-stage size + cached SHA-256 & original-filename deduplicator
  - http_server: loopback-only ThreadingHTTPServer handler & Range media streamer
"""

from __future__ import annotations

__version__ = "4.0.0"
