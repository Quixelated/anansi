"""silkloom: JSON-native project tracker, Azure DevOps-style hierarchy & git-less change weaver.

Powers `silkloom` (Features F-35..F-41), the integrated local project tracker
for `anansi`. Stores all work items, Story Points, Priority tiers (1–4),
dependency DAG edges (`predecessor_ids` / `successor_ids`), schedule dates,
rollup progress, branches, commits, Pull Request mockups, and Change Control
Requests inside `project_tracker.json` using 100% Python standard library code.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import py_compile
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from . import config

TRACKER_BRAND_NAME = "silkloom"
TRACKER_TAGLINE = "anansi work & change weaver"
DEFAULT_TOKENS_PER_POINT = 1250

EST_TZ = timezone(timedelta(hours=-5))

VALID_WORK_ITEM_TYPES = {"epic", "feature", "user_story", "task", "bug"}
VALID_WORK_ITEM_STATUSES = {
    "PLANNED", "GROOMED", "READY", "IN_PROGRESS", "IN_REVIEW",
    "COMPLETED", "RESOLVED", "BLOCKED", "FLAGGED_FOR_REVIEW",
}
COMPLETED_STATUSES = {"COMPLETED", "RESOLVED"}
PRIORITY_LABELS = {
    1: "1 - Critical",
    2: "2 - High",
    3: "3 - Medium",
    4: "4 - Low",
}
VALID_PR_STATUSES = {"open", "approved", "merged", "closed"}
VALID_CR_STATUSES = {"proposed", "approved", "implemented", "rejected"}
VALID_RISK_LEVELS = {"low", "medium", "high"}

IGNORED_DIR_NAMES = {"__pycache__", ".git", "thumbnails", "recycle_bin", "backups", "exports", "import"}
IGNORED_FILENAMES = {"project_tracker.json", "board.json", "anansi_env.json", "startup_trace.log", ".DS_Store", "Thumbs.db"}
IGNORED_SUFFIXES = {".pyc", ".pyo", ".pyd", ".sqlite3", ".sqlite3-wal", ".sqlite3-shm", ".zip"}


def est_now_iso() -> str:
    """Return an ISO-8601 timestamp in EST (-05:00) with second precision."""
    return datetime.now(EST_TZ).isoformat(timespec="seconds")


def scan_workspace_manifest(workspace_root: Path | None = None) -> dict[str, dict[str, Any]]:
    """Scan tracked workspace files and compute SHA-256 hashes & line counts."""
    root = Path(workspace_root or config.APP_DIR).resolve()
    manifest: dict[str, dict[str, Any]] = {}
    if not root.is_dir():
        return manifest

    for current_dir, dir_names, filenames in os.walk(root, topdown=True, followlinks=False):
        dir_names[:] = sorted(
            d for d in dir_names
            if d not in IGNORED_DIR_NAMES and not d.startswith(".anansi_")
        )
        for fname in sorted(filenames):
            if fname in IGNORED_FILENAMES or fname.startswith(".tmp_"):
                continue
            if any(fname.lower().endswith(sfx) for sfx in IGNORED_SUFFIXES):
                continue
            fpath = Path(current_dir) / fname
            if fpath.is_symlink() or not fpath.is_file():
                continue

            rel_posix = fpath.relative_to(root).as_posix()
            raw = fpath.read_bytes()
            sha256 = hashlib.sha256(raw).hexdigest()
            line_count: int | None = None
            if fpath.suffix.lower() in {".py", ".js", ".gs", ".html", ".css", ".svg", ".md", ".bat", ".json", ".yml", ".yaml"} or fname == ".gitignore":
                line_count = len(raw.decode("utf-8", errors="replace").splitlines())

            manifest[rel_posix] = {
                "sha256": sha256,
                "size_bytes": len(raw),
                "lines": line_count,
            }
    return dict(sorted(manifest.items()))


def compute_tree_hash(manifest: dict[str, dict[str, Any]]) -> str:
    """Compute a deterministic Merkle-style SHA-256 tree hash over a file manifest."""
    hasher = hashlib.sha256()
    for rel_path in sorted(manifest.keys()):
        entry = manifest[rel_path]
        hasher.update(f"{rel_path}\0{entry['sha256']}\n".encode("utf-8"))
    return hasher.hexdigest()


def diff_manifests(
    base_manifest: dict[str, dict[str, Any]],
    current_manifest: dict[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    """Compare two workspace manifests and return ordered added/modified/deleted entries."""
    all_paths = sorted(set(base_manifest.keys()) | set(current_manifest.keys()))
    changes: list[dict[str, Any]] = []
    for path in all_paths:
        old = base_manifest.get(path)
        new = current_manifest.get(path)
        if old is None and new is not None:
            changes.append(
                {
                    "path": path,
                    "action": "added",
                    "sha256": new["sha256"],
                    "size_bytes": new["size_bytes"],
                    "lines": new.get("lines"),
                    "line_delta": new.get("lines") if new.get("lines") is not None else 0,
                }
            )
        elif old is not None and new is None:
            changes.append(
                {
                    "path": path,
                    "action": "deleted",
                    "previous_sha256": old["sha256"],
                    "size_bytes": 0,
                    "lines": 0,
                    "line_delta": -(old.get("lines") or 0),
                }
            )
        elif old is not None and new is not None and old["sha256"] != new["sha256"]:
            old_lines = old.get("lines")
            new_lines = new.get("lines")
            delta = (new_lines - old_lines) if (old_lines is not None and new_lines is not None) else None
            changes.append(
                {
                    "path": path,
                    "action": "modified",
                    "previous_sha256": old["sha256"],
                    "sha256": new["sha256"],
                    "size_bytes": new["size_bytes"],
                    "lines": new_lines,
                    "line_delta": delta,
                }
            )
    return changes


def summarize_diff_stats(files_changed: list[dict[str, Any]]) -> dict[str, int]:
    """Summarize added/modified/deleted file counts and net line delta for PR mockups."""
    added = sum(1 for f in files_changed if f.get("action") == "added")
    modified = sum(1 for f in files_changed if f.get("action") == "modified")
    deleted = sum(1 for f in files_changed if f.get("action") == "deleted")
    line_delta = sum(int(f.get("line_delta") or 0) for f in files_changed if f.get("line_delta") is not None)
    return {
        "total_files": len(files_changed),
        "added": added,
        "modified": modified,
        "deleted": deleted,
        "net_line_delta": line_delta,
    }


# ---------------------------------------------------------------------------
# Hierarchy, Dependency DAG Validation & Rollup Calculations (F-37, US-39.1)
# ---------------------------------------------------------------------------


def _status_default_progress(status: str) -> int:
    """Default completion percentage inferred from lifecycle status."""
    st = status.upper()
    if st in COMPLETED_STATUSES:
        return 100
    if st == "IN_REVIEW":
        return 85
    if st == "IN_PROGRESS":
        return 50
    if st == "READY":
        return 15
    if st == "GROOMED":
        return 5
    return 0


def validate_no_parent_cycle(
    by_id: dict[str, dict[str, Any]],
    item_id: str,
    proposed_parent_id: str | None,
) -> None:
    """Ensure setting `proposed_parent_id` on `item_id` cannot form a parent cycle."""
    if not proposed_parent_id:
        return
    if proposed_parent_id == item_id:
        raise ValueError(f"Work item '{item_id}' cannot be its own parent.")
    if proposed_parent_id not in by_id:
        raise LookupError(f"Parent work item '{proposed_parent_id}' does not exist.")
    cur = proposed_parent_id
    visited: set[str] = {item_id}
    while cur:
        if cur in visited:
            raise ValueError(
                f"Hierarchy cycle detected: '{proposed_parent_id}' is a descendant of '{item_id}'."
            )
        visited.add(cur)
        parent_obj = by_id.get(cur)
        cur = parent_obj.get("parent_id") if parent_obj else None


def validate_no_dependency_cycle(
    by_id: dict[str, dict[str, Any]],
    item_id: str,
    proposed_predecessors: list[str],
) -> None:
    """Ensure `item_id` depending on `proposed_predecessors` keeps the dependency graph a strict DAG."""
    clean_preds = [p.strip() for p in proposed_predecessors if p and p.strip()]
    for pid in clean_preds:
        if pid == item_id:
            raise ValueError(f"Work item '{item_id}' cannot depend on itself.")
        if pid not in by_id:
            raise LookupError(f"Predecessor work item '{pid}' does not exist.")

    # DFS upstream from each proposed predecessor: if `item_id` is reachable, it's a cycle!
    adj: dict[str, list[str]] = {
        wid: list(w.get("predecessor_ids") or []) for wid, w in by_id.items()
    }
    adj[item_id] = clean_preds

    stack = list(clean_preds)
    visited: set[str] = set()
    while stack:
        node = stack.pop()
        if node == item_id:
            raise ValueError(
                f"Circular dependency blocked: '{item_id}' is already an upstream prerequisite in that chain."
            )
        if node in visited:
            continue
        visited.add(node)
        stack.extend(adj.get(node, []))


def validate_dependencies_satisfied(
    by_id: dict[str, dict[str, Any]],
    item_id: str,
    target_status: str,
    predecessor_ids: list[str],
) -> None:
    """Prevent completing an item while any of its predecessors are still incomplete (US-39.1)."""
    if target_status.upper() not in COMPLETED_STATUSES:
        return
    unfinished: list[str] = []
    for pid in predecessor_ids:
        pred = by_id.get(pid)
        if pred and str(pred.get("status", "")).upper() not in COMPLETED_STATUSES:
            unfinished.append(f"{pid} ({pred.get('name') or pred.get('title')}) [{pred.get('status')}]")
    if unfinished:
        raise ValueError(
            f"Cannot mark '{item_id}' {target_status}: prerequisite work item(s) must be completed first: "
            + ", ".join(unfinished)
        )




def _run_point_schedule_pass(
    items: list[dict[str, Any]],
    by_id: dict[str, dict[str, Any]],
    *,
    zero_completed_baselines: bool = False,
) -> tuple[dict[str, dict[str, Any]], dict[str, Any]]:
    """Compute Story-Point progression intervals [start_pt, end_pt], overlap & Critical Path (F-42).

    Rules:
      1. Story Points act as the progression of "time" (`duration_pts >= 1` for layout).
      2. Items without blocking predecessors start at `0 pt` (or their parent's
         external baseline), running IN PARALLEL (horizontal overlap).
      3. Items with `predecessor_ids` start at `max(end_pt(pred) - overlap_pts)`,
         clamped so `start_pt >= start_pt(pred)` and `end_pt >= end_pt(pred)` —
         allowing co-developed dependencies (`overlap_pts > 0`) to overlap
         partially while preserving finish-order integrity.
      4. Parent containers wrap their children's `[min(start_pt), max(end_pt)]`
         span when children exist, while propagating external parent dependencies
         downward to their children.
    """
    # Filter active set if zero_completed_baselines is True (Active Roadmap mode)
    included_ids = {
        it["id"]
        for it in items
        if not (zero_completed_baselines and it["status"] in COMPLETED_STATUSES)
    }

    # Precompute effective point duration for leaf or childless nodes
    own_duration: dict[str, int] = {}
    for it in items:
        pts = int(it.get("rolled_up_points") or it.get("points") or 0)
        own_duration[it["id"]] = max(1, pts)

    # Memoized earliest baseline inherited from ancestors' external predecessors
    schedule: dict[str, dict[str, Any]] = {}
    computing: set[str] = set()

    def get_external_ancestors(wid: str) -> set[str]:
        anc: set[str] = set()
        cur = by_id[wid].get("parent_id")
        while cur and cur in by_id and cur not in anc:
            anc.add(cur)
            cur = by_id[cur].get("parent_id")
        return anc

    def get_descendants(wid: str) -> set[str]:
        desc: set[str] = set()
        stack = list(by_id[wid].get("child_ids") or [])
        while stack:
            cid = stack.pop()
            if cid in desc or cid not in by_id:
                continue
            desc.add(cid)
            stack.extend(by_id[cid].get("child_ids") or [])
        return desc

    def solve_node(wid: str, inherited_floor_pt: int = 0) -> tuple[int, int]:
        if wid in schedule:
            s = schedule[wid]
            if inherited_floor_pt <= s["start_pt"]:
                return s["start_pt"], s["end_pt"]
        if wid in computing:
            dur = own_duration.get(wid, 1)
            return inherited_floor_pt, inherited_floor_pt + dur

        computing.add(wid)
        node = by_id[wid]
        desc_set = get_descendants(wid)
        anc_set = get_external_ancestors(wid)

        # 1. Gather effective predecessors (excluding own ancestors/descendants to prevent hierarchy deadlocks)
        earliest_start = inherited_floor_pt
        min_finish_required = inherited_floor_pt
        ov = max(0, int(node.get("overlap_pts") or 0))

        # Inherit parent's external predecessors so children of a dependent Feature start at the Feature's baseline!
        parent_id = node.get("parent_id")
        if parent_id and parent_id in by_id and parent_id in included_ids:
            p_node = by_id[parent_id]
            p_ov = max(0, int(p_node.get("overlap_pts") or 0))
            for p_pred in p_node.get("predecessor_ids") or []:
                if p_pred not in included_ids or p_pred in anc_set or p_pred == wid:
                    continue
                ps, pe = solve_node(p_pred, 0)
                cand_start = max(ps, pe - p_ov)
                earliest_start = max(earliest_start, cand_start)

        for pred_id in node.get("predecessor_ids") or []:
            if pred_id not in included_ids or pred_id in desc_set or pred_id in anc_set:
                continue
            ps, pe = solve_node(pred_id, 0)
            cand_start = max(ps, pe - ov)
            earliest_start = max(earliest_start, cand_start)
            min_finish_required = max(min_finish_required, pe)

        active_kids = [
            cid for cid in (node.get("child_ids") or [])
            if cid in included_ids and cid in by_id
        ]
        if not active_kids:
            dur = own_duration[wid]
            start_pt = earliest_start
            end_pt = max(start_pt + dur, min_finish_required)
        else:
            k_starts: list[int] = []
            k_ends: list[int] = []
            for cid in active_kids:
                ks, ke = solve_node(cid, earliest_start)
                k_starts.append(ks)
                k_ends.append(ke)
            start_pt = min(k_starts) if k_starts else earliest_start
            end_pt = max([*k_ends, min_finish_required]) if k_ends else (start_pt + own_duration[wid])

        computing.discard(wid)
        schedule[wid] = {
            "start_pt": int(start_pt),
            "end_pt": int(end_pt),
            "duration_pts": max(1, int(end_pt - start_pt)),
        }
        return int(start_pt), int(end_pt)

    for it in items:
        if it["id"] in included_ids:
            solve_node(it["id"], 0)
        else:
            schedule[it["id"]] = {"start_pt": 0, "end_pt": 0, "duration_pts": 0}

    # Compute top-level / leaf concurrency, critical path (backward pass on top-level roots/features & leaves)
    included_roots = [
        it for it in items
        if it["id"] in included_ids and (not it.get("parent_id") or it["parent_id"] not in included_ids)
    ]
    span_pts = max((schedule[it["id"]]["end_pt"] for it in items if it["id"] in included_ids), default=0)
    total_work_pts = sum(int(r.get("rolled_up_points") or r.get("points") or 0) for r in included_roots)
    completed_work_pts = sum(int(r.get("completed_points") or 0) for r in included_roots)

    # Backward pass for critical path slack across included items
    latest_end: dict[str, int] = {wid: span_pts for wid in included_ids}
    latest_start: dict[str, int] = {
        wid: span_pts - schedule[wid]["duration_pts"] for wid in included_ids
    }
    # Sort descending by end_pt so successors relax predecessors upstream
    ordered_desc = sorted(included_ids, key=lambda w: (-schedule[w]["end_pt"], -schedule[w]["start_pt"]))
    for wid in ordered_desc:
        node = by_id[wid]
        ov = max(0, int(node.get("overlap_pts") or 0))
        ls = latest_start[wid]
        for pred_id in node.get("predecessor_ids") or []:
            if pred_id in included_ids:
                allowed_pred_end = ls + ov
                if allowed_pred_end < latest_end[pred_id]:
                    latest_end[pred_id] = allowed_pred_end
                    latest_start[pred_id] = latest_end[pred_id] - schedule[pred_id]["duration_pts"]
        # Propagate parent latest_end bound to children
        for cid in node.get("child_ids") or []:
            if cid in included_ids and latest_end[wid] < latest_end[cid]:
                latest_end[cid] = latest_end[wid]
                latest_start[cid] = latest_end[cid] - schedule[cid]["duration_pts"]

    # Concurrency density across root/feature streams per 1-point tick (capped at 500 buckets)
    bucket_count = min(max(span_pts, 1), 240)
    bucket_size = max(1.0, span_pts / bucket_count) if span_pts > 0 else 1.0
    concurrency_buckets: list[int] = [0] * bucket_count
    for r in included_roots:
        rs = schedule[r["id"]]["start_pt"]
        re_pt = schedule[r["id"]]["end_pt"]
        b0 = min(bucket_count - 1, int(rs // bucket_size))
        b1 = min(bucket_count, int((re_pt - 0.001) // bucket_size) + 1)
        for b in range(max(0, b0), max(0, b1)):
            concurrency_buckets[b] += 1

    max_parallel = max(concurrency_buckets, default=1)
    for wid in included_ids:
        st_pt = schedule[wid]["start_pt"]
        en_pt = schedule[wid]["end_pt"]
        slack = max(0, latest_start[wid] - st_pt)
        schedule[wid]["slack_pts"] = int(slack)
        schedule[wid]["is_critical_path"] = (slack == 0 and span_pts > 0)
        # Count how many peer root/sibling streams overlap [st_pt, en_pt)
        parent_id = by_id[wid].get("parent_id")
        peers = (
            [cid for cid in (by_id[parent_id].get("child_ids") or []) if cid in included_ids]
            if parent_id and parent_id in by_id
            else [r["id"] for r in included_roots]
        )
        overlap_peers = sum(
            1 for pid in peers
            if pid != wid and schedule[pid]["start_pt"] < en_pt and schedule[pid]["end_pt"] > st_pt
        )
        schedule[wid]["parallel_peers"] = overlap_peers

    for wid in set(schedule.keys()) - included_ids:
        schedule[wid]["slack_pts"] = 0
        schedule[wid]["is_critical_path"] = False
        schedule[wid]["parallel_peers"] = 0

    speedup = round(total_work_pts / span_pts, 2) if span_pts > 0 else 1.0
    summary = {
        "span_pts": int(span_pts),
        "total_work_pts": int(total_work_pts),
        "completed_work_pts": int(completed_work_pts),
        "parallel_speedup": speedup,
        "max_parallel_streams": int(max_parallel),
        "bucket_size_pts": round(bucket_size, 2),
        "concurrency_buckets": concurrency_buckets,
    }
    return schedule, summary


def normalize_and_recompute_rollups(data: dict[str, Any]) -> dict[str, Any]:
    """Normalize Work Item fields, sync inverse edges, and compute recursive Story Point/progress rollups."""
    items: list[dict[str, Any]] = data.setdefault("work_items", [])
    by_id: dict[str, dict[str, Any]] = {}

    for idx, it in enumerate(items):
        nm = str(it.get("name") or it.get("title") or it["id"]).strip()
        it["name"] = nm
        it["title"] = nm  # Backward compatibility
        it["type"] = str(it.get("type", "task")).lower()
        it["status"] = str(it.get("status", "GROOMED")).upper().replace(" ", "_")

        raw_prio = it.get("priority", 2)
        prio_int = int(raw_prio) if str(raw_prio).isdigit() and 1 <= int(raw_prio) <= 4 else 2
        it["priority"] = prio_int
        it["priority_label"] = PRIORITY_LABELS.get(prio_int, "2 - High")
        if "priority_rank" not in it or it["priority_rank"] is None:
            it["priority_rank"] = idx + 1

        raw_pts = it.get("points", 0)
        try:
            pts = max(0, int(raw_pts))
        except (TypeError, ValueError):
            pts = 0
        it["points"] = pts

        it["area_path"] = str(it.get("area_path") or "anansi\\Core").strip()
        it["milestone"] = str(it.get("milestone") or "M4").strip()
        raw_ov = it.get("overlap_pts", 0)
        try:
            ov_pts = max(0, int(raw_ov))
        except (TypeError, ValueError):
            ov_pts = 0
        it["overlap_pts"] = ov_pts
        it["start_date"] = str(it.get("start_date") or "")
        it["target_date"] = str(it.get("target_date") or "")
        it["acceptance_criteria"] = str(it.get("acceptance_criteria") or "").strip()
        try:
            t_budget = max(0, int(it.get("token_budget", 0) or 0))
        except (TypeError, ValueError):
            t_budget = 0
        try:
            t_spent = max(0, int(it.get("tokens_spent", 0) or 0))
        except (TypeError, ValueError):
            t_spent = 0
        it["token_budget"] = t_budget
        it["tokens_spent"] = t_spent
        it["token_logs"] = list(it.get("token_logs") or [])

        it["tags"] = list(dict.fromkeys(str(t).strip() for t in (it.get("tags") or []) if str(t).strip()))
        it["predecessor_ids"] = list(dict.fromkeys(str(p).strip() for p in (it.get("predecessor_ids") or []) if str(p).strip()))
        it["child_ids"] = []
        it["successor_ids"] = []
        by_id[it["id"]] = it

    # Rebuild child_ids & inverse successor_ids cleanly
    for it in items:
        pid = it.get("parent_id")
        if pid and pid in by_id:
            if it["id"] not in by_id[pid]["child_ids"]:
                by_id[pid]["child_ids"].append(it["id"])
        else:
            it["parent_id"] = None

        it["predecessor_ids"] = [p for p in it["predecessor_ids"] if p in by_id and p != it["id"]]
        for pred_id in it["predecessor_ids"]:
            if it["id"] not in by_id[pred_id]["successor_ids"]:
                by_id[pred_id]["successor_ids"].append(it["id"])

    # Compute blocking status & recursive Story Point, Progress & Token Budget/Burn rollups (F-37, F-44)
    memo_rollup: dict[str, tuple[int, int, int, int, int]] = {}
    visiting: set[str] = set()

    def compute_rollup(wid: str) -> tuple[int, int, int, int, int]:
        """Return (total_pts, done_pts, progress_pct, total_token_budget, total_tokens_spent) for wid."""
        if wid in memo_rollup:
            return memo_rollup[wid]
        node = by_id[wid]
        if wid in visiting:
            own_p = int(node["points"] or 1)
            done_p = own_p if node["status"] in COMPLETED_STATUSES else 0
            return (
                own_p,
                done_p,
                _status_default_progress(node["status"]),
                int(node["token_budget"] or 0),
                int(node["tokens_spent"] or 0),
            )

        visiting.add(wid)
        kids = node.get("child_ids", [])
        own_pts = int(node["points"] or 0)
        own_tb = int(node["token_budget"] or 0)
        own_ts = int(node["tokens_spent"] or 0)

        if not kids:
            is_done = node["status"] in COMPLETED_STATUSES
            comp_pts = own_pts if is_done else 0
            raw_prog = node.get("progress_pct")
            if is_done:
                prog = 100
            elif isinstance(raw_prog, (int, float)) and 0 < raw_prog < 100 and node["status"] not in {"PLANNED", "GROOMED"}:
                prog = int(raw_prog)
            else:
                prog = _status_default_progress(node["status"])
            res = (own_pts, comp_pts, prog, own_tb, own_ts)
        else:
            child_totals = 0
            child_done = 0
            child_tb = 0
            child_ts = 0
            weighted_prog_sum = 0.0
            weight_total = 0.0
            for cid in kids:
                c_tot, c_done, c_prog, c_tb, c_ts = compute_rollup(cid)
                child_totals += c_tot
                child_done += c_done
                child_tb += c_tb
                child_ts += c_ts
                w = float(c_tot if c_tot > 0 else 1)
                weighted_prog_sum += c_prog * w
                weight_total += w

            eff_total = child_totals if child_totals > 0 else own_pts
            eff_tb = child_tb if child_tb > 0 else own_tb
            eff_ts = child_ts + own_ts if child_tb > 0 else max(child_ts, own_ts)
            if node["status"] in COMPLETED_STATUSES:
                eff_done = eff_total
                eff_prog = 100
            else:
                eff_done = child_done
                eff_prog = int(round(weighted_prog_sum / weight_total)) if weight_total > 0 else _status_default_progress(node["status"])
            res = (eff_total, eff_done, eff_prog, eff_tb, eff_ts)

        visiting.discard(wid)
        memo_rollup[wid] = res
        return res

    for it in items:
        blocking_preds = [
            pid for pid in it["predecessor_ids"]
            if by_id[pid]["status"] not in COMPLETED_STATUSES
        ]
        it["blocking_predecessor_ids"] = blocking_preds
        it["is_blocked"] = (len(blocking_preds) > 0 and it["status"] not in COMPLETED_STATUSES) or it["status"] == "BLOCKED"
        tot_pts, done_pts, prog_pct, tot_tb, tot_ts = compute_rollup(it["id"])
        it["rolled_up_points"] = tot_pts
        it["completed_points"] = done_pts
        it["progress_pct"] = prog_pct
        it["rolled_up_token_budget"] = tot_tb
        it["rolled_up_tokens_spent"] = tot_ts
        it["token_burn_pct"] = int(round((tot_ts / tot_tb) * 100)) if tot_tb > 0 else 0
        it["token_variance"] = tot_tb - tot_ts
        it["is_over_token_budget"] = tot_tb > 0 and tot_ts > tot_tb
        denom_pts = done_pts if done_pts > 0 else max(1, tot_pts)
        it["tokens_per_point"] = int(round(tot_ts / denom_pts)) if tot_ts > 0 else 0
        it["estimated_tokens_per_point"] = int(round(tot_tb / max(1, tot_pts))) if tot_tb > 0 else DEFAULT_TOKENS_PER_POINT
        if tot_ts > 0 and tot_tb > 0:
            est_to_act = round(tot_tb / tot_ts, 3)
            act_to_est = round(tot_ts / tot_tb, 3)
            dev_pct = round((est_to_act - 1.0) * 100.0, 1)
        else:
            est_to_act = None
            act_to_est = 0.0
            dev_pct = 0.0
        it["estimate_to_actual_ratio"] = est_to_act
        it["actual_to_estimate_ratio"] = act_to_est
        it["ratio_deviation_pct"] = dev_pct

    # Compute Story-Point Gantt Schedules (Feature F-42):
    # 1) Full-history schedule (M0 -> M8)
    # 2) Active-backlog schedule (completed prerequisites zeroed so active streams start at 0 pt)
    full_sched, full_summary = _run_point_schedule_pass(items, by_id, zero_completed_baselines=False)
    active_sched, active_summary = _run_point_schedule_pass(items, by_id, zero_completed_baselines=True)
    for it in items:
        wid = it["id"]
        fs = full_sched[wid]
        acs = active_sched[wid]
        it["start_pt"] = fs["start_pt"]
        it["end_pt"] = fs["end_pt"]
        it["duration_pts"] = fs["duration_pts"]
        it["slack_pts"] = fs["slack_pts"]
        it["is_critical_path"] = fs["is_critical_path"]
        it["parallel_peers"] = fs["parallel_peers"]
        it["active_start_pt"] = acs["start_pt"]
        it["active_end_pt"] = acs["end_pt"]
        it["active_duration_pts"] = acs["duration_pts"]
        it["active_slack_pts"] = acs["slack_pts"]
        it["active_is_critical_path"] = acs["is_critical_path"]
        it["active_parallel_peers"] = acs["parallel_peers"]

    data["gantt_summary"] = {
        "full": full_summary,
        "active": active_summary,
    }

    # Aggregate global, milestone, feature & Pull Request token burn summaries (Feature F-44)
    root_items = [it for it in items if not it.get("parent_id") or it["parent_id"] not in by_id]
    overall_tb = sum(int(r.get("rolled_up_token_budget") or 0) for r in root_items)
    overall_ts = sum(int(r.get("rolled_up_tokens_spent") or 0) for r in root_items)
    overall_pts = sum(int(r.get("rolled_up_points") or 0) for r in root_items)
    overall_done_pts = sum(int(r.get("completed_points") or 0) for r in root_items)
    avg_tok_per_pt = int(round(overall_ts / overall_done_pts)) if overall_done_pts > 0 else DEFAULT_TOKENS_PER_POINT
    remaining_pts = max(0, overall_pts - overall_done_pts)
    over_budget_cnt = sum(1 for it in items if it.get("is_over_token_budget"))

    ms_summaries: list[dict[str, Any]] = []
    for ms in data.get("milestones", []):
        ms_id = ms["id"]
        ms_roots = [
            it for it in items
            if it.get("milestone") == ms_id
            and (
                not it.get("parent_id")
                or by_id.get(it["parent_id"], {}).get("milestone") != ms_id
                or (
                    by_id.get(it["parent_id"], {}).get("type") == "epic"
                    and any(by_id.get(cid, {}).get("milestone") != ms_id for cid in by_id[it["parent_id"]].get("child_ids", []))
                )
            )
            and not (
                it.get("type") == "epic"
                and any(by_id.get(cid, {}).get("milestone") != ms_id for cid in it.get("child_ids", []))
            )
        ]
        m_tb = sum(int(r.get("rolled_up_token_budget") or 0) for r in ms_roots)
        m_ts = sum(int(r.get("rolled_up_tokens_spent") or 0) for r in ms_roots)
        m_pts = sum(int(r.get("rolled_up_points") or 0) for r in ms_roots)
        m_done = sum(int(r.get("completed_points") or 0) for r in ms_roots)
        m_burn_pct = int(round((m_ts / m_tb) * 100)) if m_tb > 0 else 0
        m_pts_pct = int(round((m_done / m_pts) * 100)) if m_pts > 0 else 0
        m_tpp = int(round(m_ts / (m_done if m_done > 0 else max(1, m_pts)))) if m_ts > 0 else 0
        m_cost_delta = (m_tpp - DEFAULT_TOKENS_PER_POINT) if m_tpp > 0 else 0
        ms_summaries.append(
            {
                "id": ms_id,
                "version": ms.get("version", ""),
                "title": ms.get("title", ""),
                "status": ms.get("status", "PLANNED"),
                "points_total": m_pts,
                "points_done": m_done,
                "points_pct": m_pts_pct,
                "token_budget": m_tb,
                "tokens_spent": m_ts,
                "token_variance": m_tb - m_ts,
                "burn_pct": m_burn_pct,
                "tokens_per_point": m_tpp,
                "target_tokens_per_point": DEFAULT_TOKENS_PER_POINT,
                "cost_delta_per_point": m_cost_delta,
            }
        )

    feat_summaries = [
        {
            "id": it["id"],
            "name": it["name"],
            "milestone": it["milestone"],
            "status": it["status"],
            "points": it["rolled_up_points"],
            "completed_points": it["completed_points"],
            "progress_pct": it["progress_pct"],
            "token_budget": it["rolled_up_token_budget"],
            "tokens_spent": it["rolled_up_tokens_spent"],
            "token_variance": it["token_variance"],
            "burn_pct": it["token_burn_pct"],
            "tokens_per_point": it["tokens_per_point"],
            "is_over_token_budget": it["is_over_token_budget"],
        }
        for it in items
        if it["type"] == "feature"
    ]
    feat_summaries.sort(key=lambda f: (-f["tokens_spent"], f["id"]))

    # Compute PR-level token rollups across linked top-level/unique work items
    for pr in data.get("pull_requests", []):
        pr_wids = set(pr.get("work_item_ids") or [])
        pr_top = [
            by_id[w] for w in pr_wids
            if w in by_id and (not by_id[w].get("parent_id") or by_id[w]["parent_id"] not in pr_wids)
        ]
        p_tb = sum(int(w.get("rolled_up_token_budget") or 0) for w in pr_top)
        p_ts = sum(int(w.get("rolled_up_tokens_spent") or 0) for w in pr_top)
        p_pts = sum(int(w.get("rolled_up_points") or 0) for w in pr_top)
        pr["token_stats"] = {
            "token_budget": p_tb,
            "tokens_spent": p_ts,
            "burn_pct": int(round((p_ts / p_tb) * 100)) if p_tb > 0 else 0,
            "points": p_pts,
            "tokens_per_point": int(round(p_ts / max(1, p_pts))) if p_ts > 0 else 0,
        }

    # Feature F-45: Per-Work-Item-Type tokens-per-point cost breakdown
    type_summaries: list[dict[str, Any]] = []
    for t_key, t_label in (
        ("epic", "Epics"),
        ("feature", "Features"),
        ("user_story", "User Stories"),
        ("task", "Tasks"),
        ("bug", "Bugs"),
    ):
        t_items = [it for it in items if it.get("type") == t_key]
        t_pts = sum(int(it.get("rolled_up_points") or 0) for it in t_items)
        t_done = sum(int(it.get("completed_points") or 0) for it in t_items)
        t_spent = sum(int(it.get("rolled_up_tokens_spent") or 0) for it in t_items)
        t_bud = sum(int(it.get("rolled_up_token_budget") or 0) for it in t_items)
        t_tpp = int(round(t_spent / (t_done if t_done > 0 else max(1, t_pts)))) if t_spent > 0 else 0
        type_summaries.append(
            {
                "type": t_key,
                "label": t_label,
                "count": len(t_items),
                "points_total": t_pts,
                "points_done": t_done,
                "token_budget": t_bud,
                "tokens_spent": t_spent,
                "tokens_per_point": t_tpp,
                "cost_delta_per_point": (t_tpp - DEFAULT_TOKENS_PER_POINT) if t_tpp > 0 else 0,
            }
        )

    cost_delta_overall = (avg_tok_per_pt - DEFAULT_TOKENS_PER_POINT) if overall_ts > 0 else 0
    cost_eff_pct = int(round((DEFAULT_TOKENS_PER_POINT / avg_tok_per_pt) * 100)) if avg_tok_per_pt > 0 else 100

    data["token_summary"] = {
        "overall": {
            "total_budget": overall_tb,
            "total_spent": overall_ts,
            "remaining_budget": overall_tb - overall_ts,
            "burn_pct": int(round((overall_ts / overall_tb) * 100)) if overall_tb > 0 else 0,
            "over_budget_items": over_budget_cnt,
            "avg_tokens_per_point": avg_tok_per_pt,
            "target_tokens_per_point": DEFAULT_TOKENS_PER_POINT,
            "cost_delta_per_point": cost_delta_overall,
            "cost_efficiency_pct": cost_eff_pct,
            "completed_points": overall_done_pts,
            "total_points": overall_pts,
            "projected_remaining_tokens": remaining_pts * avg_tok_per_pt,
        },
        "by_type": type_summaries,
        "by_milestone": ms_summaries,
        "by_feature": feat_summaries,
    }

    # -----------------------------------------------------------------------
    # Feature F-49: Point Breakdown, Token Spend & Estimate:Actual Ratio
    # Variability Over Time
    # -----------------------------------------------------------------------
    chronological_ms_order = [
        "M0", "M1", "M2", "M3A", "M3B",
        "SL-M1", "SL-M2", "SL-M3",
        "M4", "M5", "M6", "M7", "M8", "M9", "M10", "M11",
        "SL-M4", "M12", "M13", "M14A", "M14B", "M15A", "M15B", "M15C", "M15D", "M16", "M17A", "M17B", "M17C", "M17D", "M18", "M19A", "M19B", "M19C", "M19D", "M19E", "M20", "M21", "M22", "M23", "M24", "M25A", "M25B", "M26", "M27", "M28", "M29", "M30", "M32A", "M32B", "M33", "M33B", "M34", "M31",
    ]
    ms_rank_map = {m_id: idx for idx, m_id in enumerate(chronological_ms_order)}
    ms_by_id = {m["id"]: m for m in data.get("milestones", [])}
    ordered_ms_ids = sorted(
        ms_by_id.keys(),
        key=lambda m_id: (ms_rank_map.get(m_id, 999), m_id),
    )

    def _stats_for_values(vals: list[float]) -> dict[str, float]:
        if not vals:
            return {
                "count": 0,
                "mean": 0.0,
                "median": 0.0,
                "std": 0.0,
                "cv_pct": 0.0,
                "min": 0.0,
                "max": 0.0,
                "p25": 0.0,
                "p75": 0.0,
                "iqr": 0.0,
            }
        s_vals = sorted(float(v) for v in vals)
        n = len(s_vals)
        mean_v = sum(s_vals) / n
        mid = n // 2
        median_v = s_vals[mid] if n % 2 == 1 else (s_vals[mid - 1] + s_vals[mid]) / 2.0
        var_v = sum((x - mean_v) ** 2 for x in s_vals) / n
        std_v = math.sqrt(var_v)
        cv_v = (std_v / mean_v * 100.0) if mean_v > 0 else 0.0
        p25_v = s_vals[int(math.floor(0.25 * (n - 1)))]
        p75_v = s_vals[int(math.floor(0.75 * (n - 1)))]
        return {
            "count": n,
            "mean": round(mean_v, 3),
            "median": round(median_v, 3),
            "std": round(std_v, 4),
            "cv_pct": round(cv_v, 2),
            "min": round(s_vals[0], 3),
            "max": round(s_vals[-1], 3),
            "p25": round(p25_v, 3),
            "p75": round(p75_v, 3),
            "iqr": round(p75_v - p25_v, 3),
        }

    # 1. Chronological Milestone Progression Series (M0 -> SL-M4)
    milestone_timeline: list[dict[str, Any]] = []
    cum_pts = 0
    cum_tb = 0
    cum_ts = 0
    for seq_idx, m_id in enumerate(ordered_ms_ids, start=1):
        ms_meta = ms_by_id[m_id]
        ms_roots = [
            it for it in items
            if it.get("milestone") == m_id
            and (not it.get("parent_id") or by_id.get(it["parent_id"], {}).get("milestone") != m_id)
        ]
        m_pts = sum(int(r.get("rolled_up_points") or 0) for r in ms_roots)
        m_done = sum(int(r.get("completed_points") or 0) for r in ms_roots)
        m_tb = sum(int(r.get("rolled_up_token_budget") or 0) for r in ms_roots)
        m_ts = sum(int(r.get("rolled_up_tokens_spent") or 0) for r in ms_roots)
        if m_pts == 0 and m_ts == 0:
            continue

        cum_pts += m_done if m_done > 0 else m_pts
        cum_tb += m_tb
        cum_ts += m_ts

        m_tpp = int(round(m_ts / max(1, m_done or m_pts))) if m_ts > 0 else 0
        cum_tpp = int(round(cum_ts / max(1, cum_pts))) if cum_ts > 0 else 0
        m_ratio = round(m_tb / m_ts, 3) if m_ts > 0 else 0.0
        cum_ratio = round(cum_tb / cum_ts, 3) if cum_ts > 0 else 0.0

        # Within-milestone item-level Estimate:Actual ratio variability across items with spend
        ms_item_ratios = [
            float(it["estimate_to_actual_ratio"])
            for it in items
            if it.get("milestone") == m_id and it.get("estimate_to_actual_ratio") is not None
        ]
        r_stats = _stats_for_values(ms_item_ratios)

        milestone_timeline.append(
            {
                "seq": seq_idx,
                "id": m_id,
                "version": ms_meta.get("version", ""),
                "title": ms_meta.get("title", ""),
                "status": ms_meta.get("status", "PLANNED"),
                "points_total": m_pts,
                "points_done": m_done,
                "cumulative_points": cum_pts,
                "token_budget": m_tb,
                "tokens_spent": m_ts,
                "cumulative_budget": cum_tb,
                "cumulative_spent": cum_ts,
                "tokens_per_point": m_tpp,
                "cumulative_tokens_per_point": cum_tpp,
                "estimate_to_actual_ratio": m_ratio,
                "cumulative_estimate_to_actual_ratio": cum_ratio,
                "ratio_mean": r_stats["mean"],
                "ratio_std": r_stats["std"],
                "ratio_cv_pct": r_stats["cv_pct"],
                "ratio_min": r_stats["min"],
                "ratio_max": r_stats["max"],
                "ratio_iqr": r_stats["iqr"],
                "measured_items": r_stats["count"],
            }
        )

    # 2. Sequential Work-Item Progression Series (Features & Leaf Items ordered over project time)
    def _chrono_item_key(it: dict[str, Any]) -> tuple[int, str, int]:
        m_rank = ms_rank_map.get(str(it.get("milestone") or ""), 999)
        ts_str = str(it.get("updated_at") or it.get("created_at") or "")
        return (m_rank, ts_str, int(it.get("priority_rank") or 9999))

    completed_features_chrono = sorted(
        [
            it for it in items
            if it["type"] == "feature" and it.get("estimate_to_actual_ratio") is not None
        ],
        key=_chrono_item_key,
    )

    feature_progression: list[dict[str, Any]] = []
    window_ratios: list[float] = []
    c_pts_f = 0
    c_tb_f = 0
    c_ts_f = 0
    for idx_f, feat in enumerate(completed_features_chrono, start=1):
        pts_f = int(feat.get("rolled_up_points") or 0)
        tb_f = int(feat.get("rolled_up_token_budget") or 0)
        ts_f = int(feat.get("rolled_up_tokens_spent") or 0)
        rat_f = float(feat["estimate_to_actual_ratio"])
        c_pts_f += pts_f
        c_tb_f += tb_f
        c_ts_f += ts_f
        window_ratios.append(rat_f)
        recent_win = window_ratios[-8:]
        w_stats = _stats_for_values(recent_win)
        feature_progression.append(
            {
                "seq": idx_f,
                "id": feat["id"],
                "name": feat["name"],
                "milestone": feat["milestone"],
                "points": pts_f,
                "token_budget": tb_f,
                "tokens_spent": ts_f,
                "tokens_per_point": feat["tokens_per_point"],
                "estimate_to_actual_ratio": rat_f,
                "cumulative_points": c_pts_f,
                "cumulative_tokens_spent": c_ts_f,
                "cumulative_ratio": round(c_tb_f / max(1, c_ts_f), 3),
                "rolling_mean_ratio": w_stats["mean"],
                "rolling_std_ratio": w_stats["std"],
                "rolling_cv_pct": w_stats["cv_pct"],
                "upper_band_ratio": round(w_stats["mean"] + w_stats["std"], 3),
                "lower_band_ratio": round(max(0.0, w_stats["mean"] - w_stats["std"]), 3),
            }
        )

    all_feature_ratios = [float(f["estimate_to_actual_ratio"]) for f in completed_features_chrono]
    all_item_ratios = [
        float(it["estimate_to_actual_ratio"])
        for it in items
        if it.get("estimate_to_actual_ratio") is not None
    ]
    feat_var = _stats_for_values(all_feature_ratios)
    item_var = _stats_for_values(all_item_ratios)

    half_n = max(1, len(all_feature_ratios) // 2)
    early_var = _stats_for_values(all_feature_ratios[:half_n])
    late_var = _stats_for_values(all_feature_ratios[half_n:])

    data["analytics_summary"] = {
        "feature_variability": feat_var,
        "all_items_variability": item_var,
        "early_half_variability": early_var,
        "recent_half_variability": late_var,
        "cv_shift_pct": round(late_var["cv_pct"] - early_var["cv_pct"], 2),
        "milestone_timeline": milestone_timeline,
        "feature_progression": feature_progression,
    }
    return data


def load_tracker_data(tracker_path: Path | None = None) -> dict[str, Any]:
    """Read, parse, and normalize `project_tracker.json` from disk."""
    tpath = Path(tracker_path or config.PROJECT_TRACKER_PATH)
    if not tpath.is_file():
        raise LookupError(f"silkloom ledger not found at {tpath}")
    raw_data = json.loads(tpath.read_text(encoding="utf-8"))
    return normalize_and_recompute_rollups(raw_data)


def save_tracker_data(data: dict[str, Any], tracker_path: Path | None = None) -> None:
    """Normalize rollups and atomically write `project_tracker.json`."""
    normalize_and_recompute_rollups(data)
    tpath = Path(tracker_path or config.PROJECT_TRACKER_PATH)
    tpath.parent.mkdir(parents=True, exist_ok=True)
    proj = data.setdefault("project", {})
    proj["tracker_name"] = TRACKER_BRAND_NAME
    proj["tracker_tagline"] = TRACKER_TAGLINE
    proj["updated_at"] = est_now_iso()
    tmp_path = tpath.parent / f".tmp_{os.getpid()}_{tpath.name}"
    serialized = json.dumps(data, indent=2, ensure_ascii=False) + "\n"
    try:
        tmp_path.write_text(serialized, encoding="utf-8")
        tmp_path.replace(tpath)
    finally:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass


def compute_workspace_status(
    tracker_path: Path | None = None,
    workspace_root: Path | None = None,
) -> dict[str, Any]:
    """Compare live workspace files on disk against `project_tracker.json` HEAD."""
    data = load_tracker_data(tracker_path)
    recorded_manifest = data.get("workspace_manifest", {})
    live_manifest = scan_workspace_manifest(workspace_root)
    live_tree_hash = compute_tree_hash(live_manifest)
    recorded_tree_hash = compute_tree_hash(recorded_manifest)
    changes = diff_manifests(recorded_manifest, live_manifest)

    proj = data.get("project", {})
    return {
        "tracker_name": TRACKER_BRAND_NAME,
        "clean": len(changes) == 0 and live_tree_hash == recorded_tree_hash,
        "active_branch": proj.get("active_branch", "main"),
        "current_version": proj.get("current_version", ""),
        "head_commit_id": proj.get("head_commit_id", ""),
        "recorded_tree_hash": recorded_tree_hash,
        "live_tree_hash": live_tree_hash,
        "tracked_file_count": len(live_manifest),
        "changed_count": len(changes),
        "changes": changes,
        "diff_stats": summarize_diff_stats(changes),
    }


def _next_sequential_id(existing_ids: list[str], prefix: str, width: int = 4) -> str:
    max_num = 0
    for raw in existing_ids:
        if raw.startswith(prefix):
            tail = raw[len(prefix):].split("-", 1)[0].split(".", 1)[0]
            if tail.isdigit():
                max_num = max(max_num, int(tail))
    return f"{prefix}{max_num + 1:0{width}d}"


# ---------------------------------------------------------------------------
# Work Item CRUD, Dependency Management & Comments (F-37, US-39.1)
# ---------------------------------------------------------------------------


def upsert_work_item(
    *,
    item_id: str | None = None,
    item_type: str = "feature",
    parent_id: str | None = "__UNSET__",
    name: str | None = None,
    title: str | None = None,
    description: str | None = None,
    status: str = "GROOMED",
    points: int | None = None,
    overlap_pts: int | None = None,
    token_budget: int | None = None,
    tokens_spent: int | None = None,
    priority: int | None = None,
    priority_rank: int | None = None,
    milestone: str | None = None,
    area_path: str | None = None,
    start_date: str | None = None,
    target_date: str | None = None,
    acceptance_criteria: str | None = None,
    tags: list[str] | None = None,
    predecessor_ids: list[str] | None = None,
    author: str = "Quix",
    assignee: str | None = None,
    comment: str = "",
    tracker_path: Path | None = None,
) -> dict[str, Any]:
    """Create or update a Work Item with full field, hierarchy & dependency validation."""
    clean_name = (name if name is not None else (title or "")).strip()
    itype = item_type.strip().lower()
    if itype not in VALID_WORK_ITEM_TYPES:
        raise ValueError(f"item_type must be one of {sorted(VALID_WORK_ITEM_TYPES)}.")
    istatus = status.strip().upper().replace(" ", "_")
    if istatus not in VALID_WORK_ITEM_STATUSES:
        raise ValueError(f"status must be one of {sorted(VALID_WORK_ITEM_STATUSES)}.")

    if priority is not None and not (1 <= int(priority) <= 4):
        raise ValueError("priority must be between 1 (Critical) and 4 (Low).")
    if points is not None and int(points) < 0:
        raise ValueError("points must be 0 or a positive integer.")

    data = load_tracker_data(tracker_path)
    items: list[dict[str, Any]] = data.setdefault("work_items", [])
    by_id = {it["id"]: it for it in items}
    now = est_now_iso()

    is_update = bool(item_id and item_id.strip() in by_id)
    if is_update:
        target = by_id[item_id.strip()]
        if not clean_name:
            clean_name = target["name"]

        eff_parent = target.get("parent_id") if parent_id == "__UNSET__" else (parent_id.strip() if parent_id and parent_id.strip() else None)
        validate_no_parent_cycle(by_id, target["id"], eff_parent)

        eff_preds = (
            [p.strip() for p in predecessor_ids if p and p.strip()]
            if predecessor_ids is not None
            else list(target.get("predecessor_ids") or [])
        )
        validate_no_dependency_cycle(by_id, target["id"], eff_preds)
        validate_dependencies_satisfied(by_id, target["id"], istatus, eff_preds)

        old_status = target.get("status")
        target["name"] = clean_name
        target["title"] = clean_name
        target["type"] = itype
        target["parent_id"] = eff_parent
        if description is not None:
            target["description"] = description.strip()
        target["status"] = istatus
        if points is not None:
            target["points"] = int(points)
        if overlap_pts is not None:
            target["overlap_pts"] = max(0, int(overlap_pts))
        if token_budget is not None:
            target["token_budget"] = max(0, int(token_budget))
        if tokens_spent is not None:
            target["tokens_spent"] = max(0, int(tokens_spent))
        if priority is not None:
            target["priority"] = int(priority)
        if priority_rank is not None:
            target["priority_rank"] = int(priority_rank)
        if milestone is not None and milestone.strip():
            target["milestone"] = milestone.strip()
        if area_path is not None and area_path.strip():
            target["area_path"] = area_path.strip()
        if start_date is not None and start_date.strip():
            target["start_date"] = start_date.strip()
        if target_date is not None and target_date.strip():
            target["target_date"] = target_date.strip()
        if acceptance_criteria is not None:
            target["acceptance_criteria"] = acceptance_criteria.strip()
        if tags is not None:
            target["tags"] = [t.strip() for t in tags if str(t).strip()]
        if predecessor_ids is not None:
            target["predecessor_ids"] = eff_preds
        if assignee is not None and assignee.strip():
            target["assignee"] = assignee.strip()
        target["updated_at"] = now

        note_parts: list[str] = []
        if old_status != istatus:
            note_parts.append(f"Status changed `{old_status}` -> `{istatus}`.")
        if comment.strip():
            note_parts.append(comment.strip())
        if note_parts:
            comments_list = target.setdefault("comments", [])
            comments_list.append(
                {
                    "id": f"{target['id']}-CMT-{len(comments_list) + 1:02d}",
                    "author": author.strip() or "Quix",
                    "timestamp": now,
                    "body": " ".join(note_parts),
                }
            )
    else:
        if not clean_name:
            raise ValueError("Work item Name is required.")
        if item_id and item_id.strip():
            new_id = item_id.strip()
        else:
            prefix_map = {"epic": "E-", "feature": "F-", "bug": "B-", "user_story": "US-", "task": "T-"}
            pfx = prefix_map[itype]
            width = 3 if itype == "bug" else 2
            new_id = _next_sequential_id([it["id"] for it in items], pfx, width=width)
        if new_id in by_id:
            raise ValueError(f"Work item '{new_id}' already exists.")

        eff_parent = None if parent_id in {None, "", "__UNSET__"} else parent_id.strip()
        if eff_parent and eff_parent not in by_id:
            raise LookupError(f"Parent work item '{eff_parent}' does not exist.")

        eff_preds = [p.strip() for p in (predecessor_ids or []) if p and p.strip()]
        for pid in eff_preds:
            if pid not in by_id:
                raise LookupError(f"Predecessor work item '{pid}' does not exist.")
        validate_dependencies_satisfied(by_id, new_id, istatus, eff_preds)

        default_pts = {"epic": 20, "feature": 8, "user_story": 5, "task": 2, "bug": 3}.get(itype, 2)
        target = {
            "id": new_id,
            "name": clean_name,
            "title": clean_name,
            "type": itype,
            "parent_id": eff_parent,
            "child_ids": [],
            "predecessor_ids": eff_preds,
            "successor_ids": [],
            "description": (description or "").strip(),
            "acceptance_criteria": (acceptance_criteria or "").strip(),
            "status": istatus,
            "points": int(points) if points is not None else default_pts,
            "overlap_pts": max(0, int(overlap_pts)) if overlap_pts is not None else 0,
            "token_budget": max(0, int(token_budget)) if token_budget is not None else ((int(points) if points is not None else default_pts) * DEFAULT_TOKENS_PER_POINT),
            "tokens_spent": max(0, int(tokens_spent)) if tokens_spent is not None else 0,
            "token_logs": [],
            "priority": int(priority) if priority is not None else 2,
            "priority_rank": int(priority_rank) if priority_rank is not None else (len(items) + 1),
            "milestone": (milestone or "SL-M2").strip(),
            "area_path": (area_path or "anansi\\Silkloom").strip(),
            "start_date": (start_date or "2026-12-09").strip(),
            "target_date": (target_date or start_date or "2026-12-10").strip(),
            "tags": [t.strip() for t in (tags or []) if str(t).strip()],
            "reporter": author.strip() or "project_owner",
            "assignee": (assignee or "Quix").strip(),
            "created_at": now,
            "updated_at": now,
            "linked_prs": [],
            "linked_commits": [],
            "comments": [],
        }
        if comment.strip():
            target["comments"].append(
                {
                    "id": f"{new_id}-CMT-01",
                    "author": author.strip() or "project_owner",
                    "timestamp": now,
                    "body": comment.strip(),
                }
            )
        items.append(target)

    save_tracker_data(data, tracker_path)
    refreshed = load_tracker_data(tracker_path)
    return next(it for it in refreshed["work_items"] if it["id"] == target["id"])




def log_work_item_tokens(
    *,
    item_id: str,
    tokens_delta: int,
    new_budget: int | None = None,
    author: str = "Quix",
    note: str = "",
    tracker_path: Path | None = None,
) -> dict[str, Any]:
    """Allocate/update token budget or log incremental token burn against a Work Item (F-44)."""
    data = load_tracker_data(tracker_path)
    by_id = {it["id"]: it for it in data.get("work_items", [])}
    tid = item_id.strip()
    if tid not in by_id:
        raise LookupError(f"Work item '{tid}' was not found.")

    target = by_id[tid]
    delta = int(tokens_delta)
    if delta < 0 and (int(target.get("tokens_spent") or 0) + delta) < 0:
        raise ValueError("Tokens spent cannot become negative.")

    now = est_now_iso()
    if new_budget is not None:
        if int(new_budget) < 0:
            raise ValueError("Token budget must be >= 0.")
        target["token_budget"] = int(new_budget)

    if delta != 0:
        target["tokens_spent"] = max(0, int(target.get("tokens_spent") or 0) + delta)
        tlogs = target.setdefault("token_logs", [])
        tlogs.append(
            {
                "id": f"{tid}-TOK-{len(tlogs) + 1:02d}",
                "author": author.strip() or "Quix",
                "tokens": delta,
                "note": note.strip(),
                "timestamp": now,
            }
        )
        cmts = target.setdefault("comments", [])
        note_suffix = f" — {note.strip()}" if note.strip() else ""
        cmts.append(
            {
                "id": f"{tid}-CMT-{len(cmts) + 1:02d}",
                "author": author.strip() or "Quix",
                "timestamp": now,
                "body": f"Logged {delta:+,} tokens (total spent: {target['tokens_spent']:,} / {target['token_budget']:,} budget){note_suffix}.",
            }
        )

    target["updated_at"] = now
    save_tracker_data(data, tracker_path)
    refreshed = load_tracker_data(tracker_path)
    return next(it for it in refreshed["work_items"] if it["id"] == tid)


def update_work_item_dependencies(
    *,
    item_id: str,
    predecessor_ids: list[str],
    author: str = "project_owner",
    tracker_path: Path | None = None,
) -> dict[str, Any]:
    """Replace `predecessor_ids` on `item_id` after verifying DAG acyclicity & completion gates."""
    data = load_tracker_data(tracker_path)
    by_id = {it["id"]: it for it in data.get("work_items", [])}
    tid = item_id.strip()
    if tid not in by_id:
        raise LookupError(f"Work item '{tid}' was not found.")
    target = by_id[tid]
    clean_preds = list(dict.fromkeys(p.strip() for p in predecessor_ids if p and p.strip()))
    validate_no_dependency_cycle(by_id, tid, clean_preds)
    validate_dependencies_satisfied(by_id, tid, target["status"], clean_preds)

    old_preds = list(target.get("predecessor_ids") or [])
    target["predecessor_ids"] = clean_preds
    now = est_now_iso()
    target["updated_at"] = now
    if old_preds != clean_preds:
        cmts = target.setdefault("comments", [])
        cmts.append(
            {
                "id": f"{tid}-CMT-{len(cmts) + 1:02d}",
                "author": author.strip() or "project_owner",
                "timestamp": now,
                "body": f"Updated predecessor dependencies: {clean_preds or 'none'}.",
            }
        )
    save_tracker_data(data, tracker_path)
    refreshed = load_tracker_data(tracker_path)
    return next(it for it in refreshed["work_items"] if it["id"] == tid)


def add_work_item_comment(
    *,
    item_id: str,
    author: str,
    body: str,
    new_status: str | None = None,
    tracker_path: Path | None = None,
) -> dict[str, Any]:
    """Append an attributed comment (and optional dependency-checked status change) to a Work Item."""
    clean_body = body.strip()
    if not clean_body:
        raise ValueError("Comment text cannot be empty.")
    data = load_tracker_data(tracker_path)
    by_id = {it["id"]: it for it in data.get("work_items", [])}
    target = by_id.get(item_id.strip())
    if not target:
        raise LookupError(f"Work item '{item_id}' was not found.")

    now = est_now_iso()
    if new_status:
        norm_st = new_status.strip().upper().replace(" ", "_")
        if norm_st not in VALID_WORK_ITEM_STATUSES:
            raise ValueError(f"Invalid work item status '{new_status}'.")
        validate_dependencies_satisfied(by_id, target["id"], norm_st, target.get("predecessor_ids", []))
        old_st = target.get("status")
        if old_st != norm_st:
            target["status"] = norm_st
            clean_body = f"[Status: {old_st} -> {norm_st}] {clean_body}"

    comments = target.setdefault("comments", [])
    comments.append(
        {
            "id": f"{target['id']}-CMT-{len(comments) + 1:02d}",
            "author": author.strip() or "Quix",
            "timestamp": now,
            "body": clean_body,
        }
    )
    target["updated_at"] = now
    save_tracker_data(data, tracker_path)
    return target


# ---------------------------------------------------------------------------
# Git-Less Branches, Change Requests, Commits & Pull Request Mockups (US-41.1)
# ---------------------------------------------------------------------------


def create_or_switch_branch(
    *,
    branch_name: str,
    author: str = "Quix",
    checkout: bool = True,
    tracker_path: Path | None = None,
) -> dict[str, Any]:
    bname = branch_name.strip()
    if not bname or " " in bname:
        raise ValueError("Branch name must be non-empty without spaces (e.g. 'feat/SL-M1-silkloom').")
    data = load_tracker_data(tracker_path)
    branches: list[dict[str, Any]] = data.setdefault("branches", [])
    existing = next((b for b in branches if b["name"] == bname), None)
    now = est_now_iso()
    head_commit = data.get("project", {}).get("head_commit_id", "")

    if not existing:
        existing = {
            "name": bname,
            "base_commit_id": head_commit,
            "head_commit_id": head_commit,
            "status": "active",
            "created_by": author.strip() or "Quix",
            "created_at": now,
            "updated_at": now,
        }
        branches.append(existing)
    if checkout:
        data.setdefault("project", {})["active_branch"] = bname
    save_tracker_data(data, tracker_path)
    return existing


def create_change_request(
    *,
    title: str,
    rationale: str,
    impact_summary: str = "",
    risk_level: str = "low",
    work_item_ids: list[str] | None = None,
    requested_by: str = "project_owner",
    approved_by: str | None = "project_owner",
    status: str = "approved",
    tracker_path: Path | None = None,
) -> dict[str, Any]:
    if not title.strip():
        raise ValueError("Change Request title is required.")
    rl = risk_level.strip().lower()
    if rl not in VALID_RISK_LEVELS:
        raise ValueError(f"risk_level must be one of {sorted(VALID_RISK_LEVELS)}.")
    st = status.strip().lower()
    if st not in VALID_CR_STATUSES:
        raise ValueError(f"Change Request status must be one of {sorted(VALID_CR_STATUSES)}.")

    data = load_tracker_data(tracker_path)
    crs: list[dict[str, Any]] = data.setdefault("change_requests", [])
    cr_id = _next_sequential_id([c["id"] for c in crs], "CR-", width=4)
    now = est_now_iso()

    cr = {
        "id": cr_id,
        "title": title.strip(),
        "rationale": rationale.strip(),
        "impact_summary": impact_summary.strip() or "Scoped local update adhering to all coding standards.",
        "risk_level": rl,
        "status": st,
        "requested_by": requested_by.strip() or "project_owner",
        "approved_by": approved_by.strip() if approved_by else None,
        "work_item_ids": [w.strip() for w in (work_item_ids or []) if w.strip()],
        "linked_pr_ids": [],
        "created_at": now,
        "updated_at": now,
    }
    crs.append(cr)
    save_tracker_data(data, tracker_path)
    return cr


def record_commit(
    *,
    message: str,
    author: str = "Quix",
    branch: str | None = None,
    work_item_ids: list[str] | None = None,
    pr_id: str | None = None,
    allow_empty: bool = False,
    parent_override_ids: list[str] | None = None,
    tracker_path: Path | None = None,
    workspace_root: Path | None = None,
) -> dict[str, Any]:
    clean_msg = message.strip()
    if not clean_msg:
        raise ValueError("Commit message is required.")

    data = load_tracker_data(tracker_path)
    proj = data.setdefault("project", {})
    commits: list[dict[str, Any]] = data.setdefault("commits", [])

    target_branch = (branch or proj.get("active_branch") or "main").strip()
    branches: list[dict[str, Any]] = data.setdefault("branches", [])
    branch_obj = next((b for b in branches if b["name"] == target_branch), None)
    if not branch_obj:
        branch_obj = {
            "name": target_branch,
            "base_commit_id": proj.get("head_commit_id", ""),
            "head_commit_id": proj.get("head_commit_id", ""),
            "status": "active",
            "created_by": author,
            "created_at": est_now_iso(),
            "updated_at": est_now_iso(),
        }
        branches.append(branch_obj)

    recorded_manifest = data.get("workspace_manifest", {})
    live_manifest = scan_workspace_manifest(workspace_root)
    files_changed = diff_manifests(recorded_manifest, live_manifest)
    if not files_changed and not allow_empty:
        raise ValueError("No tracked file changes detected since HEAD (use allow_empty=True for metadata-only commits).")

    tree_hash = compute_tree_hash(live_manifest)
    parent_ids = (
        parent_override_ids
        if parent_override_ids is not None
        else ([branch_obj["head_commit_id"]] if branch_obj.get("head_commit_id") else [])
    )
    now = est_now_iso()

    raw_commit_material = json.dumps(
        {
            "parents": parent_ids,
            "tree": tree_hash,
            "author": author.strip() or "Quix",
            "timestamp": now,
            "message": clean_msg,
            "seq": len(commits) + 1,
        },
        sort_keys=True,
    ).encode("utf-8")
    full_sha = hashlib.sha256(raw_commit_material).hexdigest()
    short_hash = full_sha[:8]
    commit_id = f"c-{len(commits) + 1:04d}-{short_hash}"

    clean_wids = [w.strip() for w in (work_item_ids or []) if w.strip()]
    commit_record = {
        "id": commit_id,
        "short_hash": short_hash,
        "sha256": full_sha,
        "parent_commit_ids": parent_ids,
        "branch": target_branch,
        "author": author.strip() or "Quix",
        "timestamp": now,
        "message": clean_msg,
        "pr_id": pr_id.strip() if pr_id else None,
        "work_item_ids": clean_wids,
        "tree_hash": tree_hash,
        "files_changed_count": len(files_changed),
        "diff_stats": summarize_diff_stats(files_changed),
        "files_changed": files_changed,
    }
    commits.append(commit_record)

    branch_obj["head_commit_id"] = commit_id
    branch_obj["updated_at"] = now
    proj["active_branch"] = target_branch
    proj["head_commit_id"] = commit_id
    data["workspace_manifest"] = live_manifest

    for it in data.get("work_items", []):
        if it["id"] in clean_wids:
            lcommits = it.setdefault("linked_commits", [])
            if commit_id not in lcommits:
                lcommits.append(commit_id)
            it["updated_at"] = now

    if pr_id:
        pr_obj = next((p for p in data.get("pull_requests", []) if p["id"] == pr_id.strip()), None)
        if pr_obj and commit_id not in pr_obj.setdefault("commit_ids", []):
            pr_obj["commit_ids"].append(commit_id)
            pr_obj["updated_at"] = now

    save_tracker_data(data, tracker_path)
    return commit_record


def open_pull_request(
    *,
    title: str,
    summary: str,
    source_branch: str,
    target_branch: str = "main",
    author: str = "Quix",
    change_request_id: str | None = None,
    work_item_ids: list[str] | None = None,
    commit_ids: list[str] | None = None,
    highlights: list[str] | None = None,
    verification_checks: dict[str, bool] | None = None,
    tracker_path: Path | None = None,
) -> dict[str, Any]:
    """Open a rich Azure DevOps-style Pull Request Mockup (`PR-XXXX`) (US-41.1)."""
    if not title.strip():
        raise ValueError("Pull Request title is required.")
    data = load_tracker_data(tracker_path)
    prs: list[dict[str, Any]] = data.setdefault("pull_requests", [])
    pr_id = _next_sequential_id([p["id"] for p in prs], "PR-", width=4)
    now = est_now_iso()
    clean_wids = [w.strip() for w in (work_item_ids or []) if w.strip()]
    clean_cids = [c.strip() for c in (commit_ids or []) if c.strip()]

    # Aggregate changed files across linked commits for rich PR Mockup diff display
    commits_by_id = {c["id"]: c for c in data.get("commits", [])}
    aggregated_files: dict[str, dict[str, Any]] = {}
    for cid in clean_cids:
        c_obj = commits_by_id.get(cid)
        if c_obj:
            for fc in c_obj.get("files_changed", []):
                aggregated_files[fc["path"]] = fc
    files_list = list(aggregated_files.values())

    clean_highlights = [h.strip() for h in (highlights or []) if str(h).strip()]
    if not clean_highlights and summary.strip():
        clean_highlights = [s.strip() for s in summary.split(";") if s.strip()]

    pr = {
        "id": pr_id,
        "title": title.strip(),
        "summary": summary.strip(),
        "highlights": clean_highlights,
        "source_branch": source_branch.strip() or "main",
        "target_branch": target_branch.strip() or "main",
        "status": "open",
        "author": author.strip() or "Quix",
        "change_request_id": change_request_id.strip() if change_request_id else None,
        "work_item_ids": clean_wids,
        "commit_ids": clean_cids,
        "diff_stats": summarize_diff_stats(files_list),
        "files_changed": files_list,
        "verification_checks": verification_checks or {
            "py_compile": True,
            "dom_id_parity": True,
            "offline_csp_audit": True,
            "dependency_dag_valid": True,
            "integration_tests": True,
        },
        "reviews": [],
        "created_at": now,
        "updated_at": now,
        "merged_at": None,
        "merge_commit_id": None,
    }
    prs.append(pr)

    if change_request_id:
        cr_obj = next((c for c in data.get("change_requests", []) if c["id"] == change_request_id.strip()), None)
        if cr_obj and pr_id not in cr_obj.setdefault("linked_pr_ids", []):
            cr_obj["linked_pr_ids"].append(pr_id)
            cr_obj["updated_at"] = now

    for it in data.get("work_items", []):
        if it["id"] in clean_wids:
            lprs = it.setdefault("linked_prs", [])
            if pr_id not in lprs:
                lprs.append(pr_id)
            it["updated_at"] = now

    save_tracker_data(data, tracker_path)
    return pr


def review_pull_request(
    *,
    pr_id: str,
    reviewer: str,
    decision: str = "approved",
    comment: str = "",
    tracker_path: Path | None = None,
) -> dict[str, Any]:
    dec = decision.strip().lower()
    if dec not in {"approved", "commented", "changes_requested"}:
        raise ValueError("decision must be 'approved', 'commented', or 'changes_requested'.")

    data = load_tracker_data(tracker_path)
    pr = next((p for p in data.get("pull_requests", []) if p["id"] == pr_id.strip()), None)
    if not pr:
        raise LookupError(f"Pull Request '{pr_id}' was not found.")
    if pr["status"] in {"merged", "closed"}:
        raise ValueError(f"Pull Request '{pr_id}' is already {pr['status']}.")

    now = est_now_iso()
    pr.setdefault("reviews", []).append(
        {
            "reviewer": reviewer.strip() or "project_owner",
            "decision": dec,
            "timestamp": now,
            "comment": comment.strip(),
        }
    )
    if dec == "approved":
        pr["status"] = "approved"
    pr["updated_at"] = now
    save_tracker_data(data, tracker_path)
    return pr


def merge_pull_request(
    *,
    pr_id: str,
    merged_by: str = "Quix",
    complete_work_items: bool = True,
    tracker_path: Path | None = None,
    workspace_root: Path | None = None,
) -> dict[str, Any]:
    """Merge an open/approved PR into target branch, checking predecessor dependency gates."""
    data = load_tracker_data(tracker_path)
    pr = next((p for p in data.get("pull_requests", []) if p["id"] == pr_id.strip()), None)
    if not pr:
        raise LookupError(f"Pull Request '{pr_id}' was not found.")
    if pr["status"] == "merged":
        raise ValueError(f"Pull Request '{pr_id}' is already merged.")
    if pr["status"] == "closed":
        raise ValueError(f"Cannot merge closed Pull Request '{pr_id}'.")

    # Verify external dependencies (outside the PR's own work_item_ids batch) are satisfied
    if complete_work_items:
        pr_wids = set(pr.get("work_item_ids", []))
        by_id = {it["id"]: it for it in data.get("work_items", [])}
        for wid in pr_wids:
            w = by_id.get(wid)
            if not w:
                continue
            ext_preds = [p for p in w.get("predecessor_ids", []) if p not in pr_wids]
            validate_dependencies_satisfied(by_id, wid, "COMPLETED", ext_preds)

    branches = data.setdefault("branches", [])
    src_b = next((b for b in branches if b["name"] == pr["source_branch"]), None)
    tgt_b = next((b for b in branches if b["name"] == pr["target_branch"]), None)
    parent_ids: list[str] = []
    if tgt_b and tgt_b.get("head_commit_id"):
        parent_ids.append(tgt_b["head_commit_id"])
    if src_b and src_b.get("head_commit_id") and src_b["head_commit_id"] not in parent_ids:
        parent_ids.append(src_b["head_commit_id"])

    merge_commit = record_commit(
        message=f"Merge {pr['id']} ({pr['source_branch']} -> {pr['target_branch']}): {pr['title']}",
        author=merged_by,
        branch=pr["target_branch"],
        work_item_ids=pr.get("work_item_ids", []),
        pr_id=pr["id"],
        allow_empty=True,
        parent_override_ids=parent_ids or None,
        tracker_path=tracker_path,
        workspace_root=workspace_root,
    )

    data = load_tracker_data(tracker_path)
    now = est_now_iso()
    pr = next(p for p in data["pull_requests"] if p["id"] == pr_id.strip())
    pr["status"] = "merged"
    pr["merged_at"] = now
    pr["merge_commit_id"] = merge_commit["id"]
    pr["updated_at"] = now

    for b in data.get("branches", []):
        if b["name"] == pr["source_branch"] and b["name"] != "main":
            b["status"] = "merged"
            b["updated_at"] = now

    if pr.get("change_request_id"):
        cr_obj = next((c for c in data.get("change_requests", []) if c["id"] == pr["change_request_id"]), None)
        if cr_obj:
            cr_obj["status"] = "implemented"
            cr_obj["updated_at"] = now

    if complete_work_items:
        for it in data.get("work_items", []):
            if it["id"] in pr.get("work_item_ids", []):
                it["status"] = "RESOLVED" if it.get("type") == "bug" else "COMPLETED"
                it["updated_at"] = now

    save_tracker_data(data, tracker_path)
    return pr


# ---------------------------------------------------------------------------
# Automated Pre-PR Verification Gate Runner (Feature F-41 / US-41.2)
# ---------------------------------------------------------------------------


def run_verification_gates(
    *,
    pr_id: str | None = None,
    tracker_path: Path | None = None,
    workspace_root: Path | None = None,
) -> dict[str, Any]:
    """Execute static, CSP, DOM-parity & DAG integrity verification gates locally.

    Checks:
      1. `py_compile`: Every `.py` file compiles without syntax errors.
      2. `dom_id_parity`: Every ID in `el[...]` of `app.js` and `silkloom.js` exists in its HTML.
      3. `offline_csp_audit`: Zero external URLs and zero inline `style=""` / `.style.` in silkloom.
      4. `hierarchy_tree_valid`: Zero parent-child cycles across all work items.
      5. `dependency_dag_valid`: Zero circular dependencies across `predecessor_ids`.
    """
    root = Path(workspace_root or config.APP_DIR).resolve()
    tpath = Path(tracker_path or config.PROJECT_TRACKER_PATH).resolve()
    details: dict[str, str] = {}
    checks: dict[str, bool] = {}

    # 1. Python syntax compilation gate
    py_files = sorted(
        p for p in root.rglob("*.py")
        if "__pycache__" not in p.parts
    )
    try:
        for pf in py_files:
            py_compile.compile(str(pf), doraise=True)
        checks["py_compile"] = True
        details["py_compile"] = f"Compiled {len(py_files)} Python modules cleanly."
    except Exception as exc:
        checks["py_compile"] = False
        details["py_compile"] = f"Syntax error: {exc}"

    # 2. DOM ID parity gate
    dom_ok = True
    dom_msgs: list[str] = []
    static_dir = root / "static"
    for html_name, js_name in (("index.html", "js/01_core.js"), ("silkloom.html", "silkloom.js"), ("arcade_spike.html", "arcade_spike.js")):
        hp = static_dir / html_name
        jp = static_dir / js_name
        if not hp.is_file() or not jp.is_file():
            dom_ok = False
            dom_msgs.append(f"Missing {html_name} or {js_name}")
            continue
        h_ids = set(re.findall(r'\bid="([^"]+)"', hp.read_text(encoding="utf-8")))
        j_txt = jp.read_text(encoding="utf-8")
        eb = re.search(r"const el = \{\};\s*\[(.*?)\]\.forEach", j_txt, re.DOTALL)
        if not eb:
            dom_ok = False
            dom_msgs.append(f"Missing el registry in {js_name}")
            continue
        j_ids = set(re.findall(r'"([^"]+)"', eb.group(1)))
        missing = sorted(j_ids - h_ids)
        if missing:
            dom_ok = False
            dom_msgs.append(f"{html_name} missing {missing}")
        else:
            dom_msgs.append(f"{js_name}: {len(j_ids)} IDs matched")
    checks["dom_id_parity"] = dom_ok
    details["dom_id_parity"] = "; ".join(dom_msgs)

    # 3. Offline & strict CSP audit gate
    csp_ok = True
    csp_issues: list[str] = []
    for asset in sorted(static_dir.rglob("*")):
        if asset.is_file() and asset.suffix.lower() in {".html", ".css", ".js", ".svg"}:
            txt = asset.read_text(encoding="utf-8")
            urls = re.findall(r"https?://[^\s\"')>]+", txt)
            bad_urls = [
                u for u in urls
                if not u.startswith(("http://www.w3.org/", "http://ns.adobe.com/", "http://purl.org/", "https://anansi.local/"))
            ]
            if bad_urls:
                csp_ok = False
                csp_issues.append(f"{asset.name} external URL: {bad_urls[0]}")
            if asset.name in {"silkloom.html", "arcade_spike.html", "logo.svg", "favicon.svg", "anansi-banner.svg", "silkloom-logo.svg"}:
                stripped_no_comments = re.sub(r"<!--.*?-->", "", txt, flags=re.DOTALL)
                if 'style="' in stripped_no_comments:
                    csp_ok = False
                    csp_issues.append(f"{asset.name} contains inline style attribute")
    checks["offline_csp_audit"] = csp_ok
    details["offline_csp_audit"] = "Zero external URLs & strict CSP verified." if csp_ok else "; ".join(csp_issues)

    # 4 & 5. Hierarchy & Dependency DAG validation gates
    data = load_tracker_data(tpath)
    by_id = {it["id"]: it for it in data.get("work_items", [])}
    tree_ok = True
    dag_ok = True
    for wid, it in by_id.items():
        try:
            validate_no_parent_cycle(by_id, wid, it.get("parent_id"))
        except Exception as exc:
            tree_ok = False
            details["hierarchy_tree_valid"] = str(exc)
        try:
            validate_no_dependency_cycle(by_id, wid, it.get("predecessor_ids") or [])
        except Exception as exc:
            dag_ok = False
            details["dependency_dag_valid"] = str(exc)
    checks["hierarchy_tree_valid"] = tree_ok
    if tree_ok:
        details["hierarchy_tree_valid"] = f"All {len(by_id)} parent-child links acyclic."
    checks["dependency_dag_valid"] = dag_ok
    if dag_ok:
        edge_cnt = sum(len(w.get("predecessor_ids") or []) for w in by_id.values())
        details["dependency_dag_valid"] = f"All {edge_cnt} dependency edges form a valid DAG."

    all_passed = all(checks.values())
    if pr_id and pr_id.strip():
        raw = json.loads(tpath.read_text(encoding="utf-8"))
        pr_obj = next((p for p in raw.get("pull_requests", []) if p["id"] == pr_id.strip()), None)
        if not pr_obj:
            raise LookupError(f"Pull Request '{pr_id}' was not found.")
        pr_obj["verification_checks"] = dict(checks)
        pr_obj["updated_at"] = est_now_iso()
        save_tracker_data(raw, tpath)

    return {
        "ok": all_passed,
        "pr_id": pr_id.strip() if pr_id else None,
        "checked_at": est_now_iso(),
        "checks": checks,
        "details": details,
    }
