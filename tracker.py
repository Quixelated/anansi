#!/usr/bin/env python3
"""tracker.py: silkloom — local git-less change weaver & JSON project tracker CLI for anansi.

Operates strictly on the local `project_tracker.json` ledger and local workspace
files using Python's standard library (zero `git` or network usage).

Examples:
  python tracker.py status
  python tracker.py items --milestone M4
  python tracker.py log --limit 10
  python tracker.py prs
  python tracker.py crs
  python tracker.py comment F-35 --author project_owner --body "Verified JSON ledger!"
  python tracker.py commit -m "Describe change" --author Quix --items F-35
"""

from __future__ import annotations

import argparse
import sys

from anansi_core.project_tracker import (
    add_work_item_comment,
    compute_workspace_status,
    create_change_request,
    create_or_switch_branch,
    load_tracker_data,
    log_work_item_tokens,
    merge_pull_request,
    open_pull_request,
    record_commit,
    review_pull_request,
    run_verification_gates,
)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="silkloom — anansi local JSON project tracker & git-less change weaver CLI."
    )
    sub = parser.add_subparsers(dest="command")

    sub.add_parser("status", help="Compare live workspace SHA-256 manifest against HEAD.")

    p_log = sub.add_parser("log", help="Display chronological commit history.")
    p_log.add_argument("--limit", type=int, default=15, help="Max commits to display.")

    p_items = sub.add_parser("items", help="List tracked Features, User Stories, Tasks & Bugs.")
    p_items.add_argument("--milestone", default="", help="Filter by milestone (e.g. M3B, M4).")
    p_items.add_argument("--status", default="", help="Filter by status (e.g. COMPLETED, GROOMED).")
    p_items.add_argument("--type", default="", help="Filter by type (feature, user_story, task, bug).")

    p_ver = sub.add_parser("verify", help="Run automated static, CSP, DOM & DAG verification gates.")
    p_ver.add_argument("--pr", default="", help="Optional PR ID to stamp results onto.")
    p_gnt = sub.add_parser("gantt", help="Display Story-Point progression intervals & overlap.")
    p_gnt.add_argument("--milestone", default="", help="Optional milestone filter (e.g. SL-M2, M4).")
    sub.add_parser("analytics", help="Display Point Breakdown, Token Spend & Estimate:Actual Ratio Variability over time (F-49).")
    sub.add_parser("cost", help="Display Tokens-per-Point cost breakdown across work item types & milestones (F-45).")
    p_tok = sub.add_parser("tokens", help="Display Token Budget vs. Burn & Point Efficiency summaries.")
    p_tok.add_argument("--milestone", default="", help="Optional milestone filter.")
    p_ltok = sub.add_parser("log-tokens", help="Log token burn against a work item.")
    p_ltok.add_argument("item_id")
    p_ltok.add_argument("tokens", type=int)
    p_ltok.add_argument("--budget", type=int, default=None)
    p_ltok.add_argument("--author", default="Quix")
    p_ltok.add_argument("--note", default="")
    sub.add_parser("prs", help="List Pull Requests and verification checks.")
    sub.add_parser("crs", help="List formal Change Control Requests.")

    p_cmt = sub.add_parser("comment", help="Add an attributed comment to a work item.")
    p_cmt.add_argument("item_id", help="Target work item ID (e.g. F-35).")
    p_cmt.add_argument("--author", default="project_owner", help="Author handle.")
    p_cmt.add_argument("--body", required=True, help="Comment body.")
    p_cmt.add_argument("--status", default="", help="Optional new status.")

    p_br = sub.add_parser("branch", help="Create or switch active logical branch.")
    p_br.add_argument("name", help="Branch name (e.g. feat/F-24-db-import).")
    p_br.add_argument("--author", default="Quix", help="Author handle.")

    p_commit = sub.add_parser("commit", help="Record a commit with live SHA-256 file diffs.")
    p_commit.add_argument("-m", "--message", required=True, help="Commit message.")
    p_commit.add_argument("--author", default="Quix", help="Author handle.")
    p_commit.add_argument("--items", nargs="*", default=[], help="Linked work item IDs.")
    p_commit.add_argument("--pr", default="", help="Optional linked Pull Request ID.")
    p_commit.add_argument("--allow-empty", action="store_true", help="Allow empty file diff.")

    p_cr = sub.add_parser("cr-create", help="Create a formal Change Request.")
    p_cr.add_argument("--title", required=True)
    p_cr.add_argument("--rationale", required=True)
    p_cr.add_argument("--risk", default="low", choices=["low", "medium", "high"])
    p_cr.add_argument("--items", nargs="*", default=[])
    p_cr.add_argument("--requested-by", default="project_owner")

    p_pr = sub.add_parser("pr-open", help="Open a local Pull Request.")
    p_pr.add_argument("--title", required=True)
    p_pr.add_argument("--summary", required=True)
    p_pr.add_argument("--source", required=True)
    p_pr.add_argument("--target", default="main")
    p_pr.add_argument("--author", default="Quix")
    p_pr.add_argument("--cr", default="")
    p_pr.add_argument("--items", nargs="*", default=[])

    p_rev = sub.add_parser("pr-approve", help="Approve a Pull Request.")
    p_rev.add_argument("pr_id")
    p_rev.add_argument("--reviewer", default="project_owner")
    p_rev.add_argument("--comment", default="Approved.")

    p_mrg = sub.add_parser("pr-merge", help="Merge a Pull Request into its target branch.")
    p_mrg.add_argument("pr_id")
    p_mrg.add_argument("--merged-by", default="Quix")

    args = parser.parse_args()
    cmd = args.command or "status"

    if cmd == "verify":
        rep = run_verification_gates(pr_id=args.pr or None)
        verdict = "ALL GATES PASSED" if rep["ok"] else "GATE FAILURE DETECTED"
        print(f"silkloom verify -> {verdict} ({rep['checked_at']})")
        for k, passed in rep["checks"].items():
            mark = "PASS" if passed else "FAIL"
            print(f"  [{mark}] {k:22s} — {rep['details'].get(k, '')}")
        return 0 if rep["ok"] else 1

    if cmd == "analytics":
        dt = load_tracker_data()
        an = dt.get("analytics_summary", {})
        fv = an.get("feature_variability", {})
        print(
            f"silkloom Ratio & Variability Analytics (F-49) | Mean Est:Act Ratio: {fv.get('mean', 0):.3f}x "
            f"(Median: {fv.get('median', 0):.3f}x, StdDev: ±{fv.get('std', 0):.4f}, CV: {fv.get('cv_pct', 0):.2f}%, IQR: {fv.get('iqr', 0):.3f})"
        )
        print(
            f"  Early Half CV: {an.get('early_half_variability', {}).get('cv_pct', 0):.2f}% -> "
            f"Recent Half CV: {an.get('recent_half_variability', {}).get('cv_pct', 0):.2f}% (Delta: {an.get('cv_shift_pct', 0):+.2f}%)"
        )
        for m in an.get("milestone_timeline", []):
            print(
                f"  {m['id']:6s} ({m['version']:5s}) pts={m['points_done']:3d} | tok={m['tokens_spent']:7,d}/{m['token_budget']:7,d} | "
                f"Est:Act={m['estimate_to_actual_ratio']:.3f}x (cum {m['cumulative_estimate_to_actual_ratio']:.3f}x) | CV={m['ratio_cv_pct']:.2f}%"
            )
        return 0

    if cmd == "cost":
        dt = load_tracker_data()
        tsum = dt.get("token_summary", {})
        ov = tsum.get("overall", {})
        print(
            f"silkloom Point Cost (F-45) | Actual: {ov.get('avg_tokens_per_point', 0):,} tok/pt "
            f"(Target: {ov.get('target_tokens_per_point', 1250):,} tok/pt, Delta: {ov.get('cost_delta_per_point', 0):+,} tok/pt, Efficiency: {ov.get('cost_efficiency_pct', 100)}%)"
        )
        for row in tsum.get("by_type", []):
            print(f"  {row['label']:14s} ({row['count']:3d} items, {row['points_done']:3d}/{row['points_total']:3d} pts) -> {row['tokens_per_point']:,} tok/pt ({row['cost_delta_per_point']:+,})")
        return 0

    if cmd == "tokens":
        dt = load_tracker_data()
        ov = dt.get("token_summary", {}).get("overall", {})
        print(f"silkloom Token Burn | Spent: {ov.get('total_spent', 0):,} / {ov.get('total_budget', 0):,} tokens ({ov.get('burn_pct', 0)}%) | Avg: {ov.get('avg_tokens_per_point', 0):,} tok/pt | Projected Remaining: {ov.get('projected_remaining_tokens', 0):,}")
        for m in dt.get("token_summary", {}).get("by_milestone", []):
            if args.milestone and m["id"].upper() != args.milestone.upper():
                continue
            print(f"  {m['id']:6s} ({m['version']:5s}) [{m['status']:10s}] pts {m['points_done']:3d}/{m['points_total']:3d} | tokens {m['tokens_spent']:7,d}/{m['token_budget']:7,d} ({m['burn_pct']:3d}%) | {m['tokens_per_point']:,} tok/pt")
        return 0

    if cmd == "log-tokens":
        up = log_work_item_tokens(
            item_id=args.item_id,
            tokens_delta=args.tokens,
            new_budget=args.budget,
            author=args.author,
            note=args.note,
        )
        print(f"Updated {up['id']}: {up['rolled_up_tokens_spent']:,} / {up['rolled_up_token_budget']:,} tokens ({up['token_burn_pct']}%)")
        return 0

    if cmd == "gantt":
        data_g = load_tracker_data()
        gs = data_g.get("gantt_summary", {}).get("active", {})
        print(f"silkloom Point-Gantt | Active Work: {gs.get('total_work_pts', 0)} pts | Critical Path Span: {gs.get('span_pts', 0)} pts | Parallel Speedup: {gs.get('parallel_speedup', 1)}x")
        for it in data_g.get("work_items", []):
            if it["type"] != "feature":
                continue
            if args.milestone and it.get("milestone", "").upper() != args.milestone.upper():
                continue
            crit = " [CRITICAL]" if it.get("active_is_critical_path") or it.get("is_critical_path") else ""
            print(f"  {it['id']:6s} [{it['milestone']:5s}] pts {it['start_pt']:3d} -> {it['end_pt']:3d} (active {it['active_start_pt']:2d}->{it['active_end_pt']:2d}pt, ov:{it.get('overlap_pts',0)}pt, peers:{it.get('parallel_peers',0)}){crit} {it['name']}")
        return 0

    if cmd == "status":
        st = compute_workspace_status()
        state_str = "CLEAN (matches HEAD)" if st["clean"] else f"DIRTY ({st['changed_count']} file(s) changed)"
        print(f"silkloom | Branch: {st['active_branch']} | Version: {st['current_version']} | HEAD: {st['head_commit_id']}")
        print(f"Tree SHA-256: {st['live_tree_hash'][:16]}… | Tracked files: {st['tracked_file_count']} | State: {state_str}")
        for ch in st["changes"]:
            print(f"  [{ch['action']:8s}] {ch['path']}")
        return 0

    data = load_tracker_data()

    if cmd == "log":
        commits = list(reversed(data.get("commits", [])))[: max(1, args.limit)]
        for c in commits:
            pr_txt = f" ({c['pr_id']})" if c.get("pr_id") else ""
            print(f"* {c['id']} [{c['branch']}]{pr_txt} {c['timestamp']} — {c['author']}")
            print(f"    {c['message']} ({c['files_changed_count']} file(s), tree {c['tree_hash'][:10]})")
        return 0

    if cmd == "items":
        for it in data.get("work_items", []):
            if args.milestone and it.get("milestone", "").upper() != args.milestone.upper():
                continue
            if args.status and it.get("status", "").upper() != args.status.upper():
                continue
            if args.type and it.get("type", "").lower() != args.type.lower():
                continue
            indent = "  " if it["type"] == "user_story" else ("    " if it["type"] in {"task", "bug"} and it.get("parent_id") else "")
            preds_joined = ",".join(it.get("predecessor_ids") or [])
            deps_txt = f" [deps:{preds_joined}]" if preds_joined else ""
            print(f"{indent}[{it['id']}] ({it['type']} · {it['milestone']} · P{it.get('priority', 2)} · {it.get('rolled_up_points', it.get('points', 0))}pts · {it['status']}){deps_txt} {it.get('name', it['title'])}")
        return 0

    if cmd == "prs":
        for p in reversed(data.get("pull_requests", [])):
            print(f"[{p['id']}] [{p['status'].upper()}] {p['title']} ({p['source_branch']} -> {p['target_branch']})")
        return 0

    if cmd == "crs":
        for c in reversed(data.get("change_requests", [])):
            print(f"[{c['id']}] [{c['status'].upper()} · risk:{c['risk_level']}] {c['title']}")
        return 0

    if cmd == "comment":
        updated = add_work_item_comment(
            item_id=args.item_id,
            author=args.author,
            body=args.body,
            new_status=args.status or None,
        )
        print(f"Added comment to {updated['id']} (total comments: {len(updated.get('comments', []))}).")
        return 0

    if cmd == "branch":
        br = create_or_switch_branch(branch_name=args.name, author=args.author, checkout=True)
        print(f"Active branch is now '{br['name']}' (base {br['base_commit_id']}).")
        return 0

    if cmd == "commit":
        c = record_commit(
            message=args.message,
            author=args.author,
            work_item_ids=args.items,
            pr_id=args.pr or None,
            allow_empty=args.allow_empty,
        )
        print(f"Recorded commit {c['id']} on {c['branch']} ({c['files_changed_count']} file(s) changed).")
        return 0

    if cmd == "cr-create":
        cr = create_change_request(
            title=args.title,
            rationale=args.rationale,
            risk_level=args.risk,
            work_item_ids=args.items,
            requested_by=args.requested_by,
        )
        print(f"Created Change Request {cr['id']}: {cr['title']}")
        return 0

    if cmd == "pr-open":
        pr = open_pull_request(
            title=args.title,
            summary=args.summary,
            source_branch=args.source,
            target_branch=args.target,
            author=args.author,
            change_request_id=args.cr or None,
            work_item_ids=args.items,
        )
        print(f"Opened Pull Request {pr['id']}: {pr['title']}")
        return 0

    if cmd == "pr-approve":
        pr = review_pull_request(pr_id=args.pr_id, reviewer=args.reviewer, comment=args.comment)
        print(f"Approved {pr['id']} ({len(pr['reviews'])} review(s)).")
        return 0

    if cmd == "pr-merge":
        pr = merge_pull_request(pr_id=args.pr_id, merged_by=args.merged_by)
        print(f"Merged {pr['id']} -> {pr['target_branch']} (merge commit {pr['merge_commit_id']}).")
        return 0

    return 0


if __name__ == "__main__":
    sys.exit(main())
