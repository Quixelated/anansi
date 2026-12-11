"""Local loopback HTTP endpoints for silkloom Project Tracker & Change Weaver (F-35..F-41)."""

from __future__ import annotations

from typing import Any

from .project_tracker import (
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
    update_work_item_dependencies,
    upsert_work_item,
)


def _opt_int(val: Any) -> int | None:
    if val is None or val == "":
        return None
    if isinstance(val, bool):
        return None
    text = str(val).strip()
    if text.lstrip("-").isdigit():
        return int(text)
    return None


class TrackerApiMixin:
    """Mixin providing `/api/tracker*` GET and POST routes for AnansiHandler."""

    def _handle_tracker_get(self, path: str, params: dict[str, list[str]] | None = None) -> bool:
        qparams = params or {}
        if path == "/api/tracker/context-bundle":
            import luum_bridge
            raw_tb = (qparams.get("token_budget", ["12500"])[0] or "12500").strip()
            tb = int(raw_tb) if raw_tb.isdigit() else 12500
            self._send_json(200, luum_bridge.export_drive_context_bundle(round_token_budget=tb))
            return True

        if path == "/api/tracker/agent-queue":
            import luum_bridge
            ag = (qparams.get("agent", ["Yaa"])[0] or "Yaa").strip()
            raw_tb = (qparams.get("token_budget", ["12500"])[0] or "12500").strip()
            tb = int(raw_tb) if raw_tb.isdigit() else 12500
            self._send_json(200, luum_bridge.select_agent_queue(ag, round_token_budget=tb, claim=False))
            return True

        if path == "/api/tracker/sheet-rows":
            import luum_bridge
            self._send_json(200, {"rows": luum_bridge.export_retry_sheet_rows()})
            return True

        if path == "/api/tracker":
            ledger = load_tracker_data()
            ws_status = compute_workspace_status()
            self._send_json(200, {"ledger": ledger, "workspace_status": ws_status})
            return True

        if path == "/api/tracker/status":
            self._send_json(200, compute_workspace_status())
            return True

        return False

    def _handle_tracker_post(self, path: str, body: dict[str, Any]) -> bool:
        if path == "/api/tracker/agent-patch":
            import luum_bridge
            strict_h = bool(body.get("strict_head", False))
            env_obj = body.get("envelope") if isinstance(body.get("envelope"), dict) else body
            res = luum_bridge.apply_agent_envelope(env_obj, strict_head=strict_h)
            self._send_json(200, res)
            return True

        if path == "/api/tracker/verify":
            report = run_verification_gates(
                pr_id=str(body["pr_id"]) if body.get("pr_id") else None,
            )
            self._send_json(200, report)
            return True

        if path == "/api/tracker/work-items":
            raw_tags = body.get("tags")
            tags = [str(x) for x in raw_tags] if isinstance(raw_tags, list) else None
            raw_preds = body.get("predecessor_ids")
            preds = [str(x) for x in raw_preds] if isinstance(raw_preds, list) else None
            parent_arg = body["parent_id"] if "parent_id" in body else "__UNSET__"

            item = upsert_work_item(
                item_id=str(body["id"]) if body.get("id") else None,
                item_type=str(body.get("type", "feature")),
                parent_id=str(parent_arg) if parent_arg not in {None, "__UNSET__"} else (None if parent_arg is None else "__UNSET__"),
                name=str(body["name"]) if "name" in body and body["name"] is not None else None,
                title=str(body["title"]) if "title" in body and body["title"] is not None else None,
                description=str(body["description"]) if "description" in body and body["description"] is not None else None,
                status=str(body.get("status", "GROOMED")),
                points=_opt_int(body.get("points")),
                overlap_pts=_opt_int(body.get("overlap_pts")),
                token_budget=_opt_int(body.get("token_budget")),
                tokens_spent=_opt_int(body.get("tokens_spent")),
                priority=_opt_int(body.get("priority")),
                priority_rank=_opt_int(body.get("priority_rank")),
                milestone=str(body["milestone"]) if body.get("milestone") else None,
                area_path=str(body["area_path"]) if body.get("area_path") else None,
                start_date=str(body["start_date"]) if body.get("start_date") else None,
                target_date=str(body["target_date"]) if body.get("target_date") else None,
                acceptance_criteria=str(body["acceptance_criteria"]) if "acceptance_criteria" in body and body["acceptance_criteria"] is not None else None,
                tags=tags,
                predecessor_ids=preds,
                author=str(body.get("author", "project_owner")),
                assignee=str(body["assignee"]) if body.get("assignee") else None,
                comment=str(body.get("comment", "")),
            )
            self._send_json(200, {"ok": True, "work_item": item})
            return True

        if path == "/api/tracker/work-items/tokens":
            raw_delta = _opt_int(body.get("tokens_delta"))
            if raw_delta is None:
                self._send_json(400, {"error": "tokens_delta integer is required."})
                return True
            updated = log_work_item_tokens(
                item_id=str(body.get("item_id", "")),
                tokens_delta=raw_delta,
                new_budget=_opt_int(body.get("token_budget")),
                author=str(body.get("author", "Quix")),
                note=str(body.get("note", "")),
            )
            self._send_json(200, {"ok": True, "work_item": updated})
            return True

        if path == "/api/tracker/dependencies":
            raw_preds = body.get("predecessor_ids", [])
            if not isinstance(raw_preds, list):
                self._send_json(400, {"error": "predecessor_ids must be a list of work item IDs."})
                return True
            item = update_work_item_dependencies(
                item_id=str(body.get("item_id", "")),
                predecessor_ids=[str(x) for x in raw_preds],
                author=str(body.get("author", "project_owner")),
            )
            self._send_json(200, {"ok": True, "work_item": item})
            return True

        if path == "/api/tracker/work-items/comment":
            updated = add_work_item_comment(
                item_id=str(body.get("item_id", "")),
                author=str(body.get("author", "project_owner")),
                body=str(body.get("body", "")),
                new_status=str(body["new_status"]) if body.get("new_status") else None,
            )
            self._send_json(200, {"ok": True, "work_item": updated})
            return True

        if path == "/api/tracker/branches":
            br = create_or_switch_branch(
                branch_name=str(body.get("branch_name", "")),
                author=str(body.get("author", "Quix")),
                checkout=bool(body.get("checkout", True)),
            )
            self._send_json(201, {"ok": True, "branch": br})
            return True

        if path == "/api/tracker/change-requests":
            raw_wids = body.get("work_item_ids", [])
            wids = [str(x) for x in raw_wids] if isinstance(raw_wids, list) else []
            cr = create_change_request(
                title=str(body.get("title", "")),
                rationale=str(body.get("rationale", "")),
                impact_summary=str(body.get("impact_summary", "")),
                risk_level=str(body.get("risk_level", "low")),
                work_item_ids=wids,
                requested_by=str(body.get("requested_by", "project_owner")),
                approved_by=str(body["approved_by"]) if body.get("approved_by") else None,
                status=str(body.get("status", "approved")),
            )
            self._send_json(201, {"ok": True, "change_request": cr})
            return True

        if path == "/api/tracker/commits":
            raw_wids = body.get("work_item_ids", [])
            wids = [str(x) for x in raw_wids] if isinstance(raw_wids, list) else []
            commit = record_commit(
                message=str(body.get("message", "")),
                author=str(body.get("author", "Quix")),
                branch=str(body["branch"]) if body.get("branch") else None,
                work_item_ids=wids,
                pr_id=str(body["pr_id"]) if body.get("pr_id") else None,
                allow_empty=bool(body.get("allow_empty", False)),
            )
            self._send_json(201, {"ok": True, "commit": commit})
            return True

        if path == "/api/tracker/pull-requests":
            raw_wids = body.get("work_item_ids", [])
            wids = [str(x) for x in raw_wids] if isinstance(raw_wids, list) else []
            raw_cids = body.get("commit_ids", [])
            cids = [str(x) for x in raw_cids] if isinstance(raw_cids, list) else []
            raw_hl = body.get("highlights", [])
            highlights = [str(x) for x in raw_hl] if isinstance(raw_hl, list) else None
            checks = body.get("verification_checks")
            pr = open_pull_request(
                title=str(body.get("title", "")),
                summary=str(body.get("summary", "")),
                source_branch=str(body.get("source_branch", "main")),
                target_branch=str(body.get("target_branch", "main")),
                author=str(body.get("author", "Quix")),
                change_request_id=str(body["change_request_id"]) if body.get("change_request_id") else None,
                work_item_ids=wids,
                commit_ids=cids,
                highlights=highlights,
                verification_checks=checks if isinstance(checks, dict) else None,
            )
            self._send_json(201, {"ok": True, "pull_request": pr})
            return True

        if path == "/api/tracker/pull-requests/review":
            pr = review_pull_request(
                pr_id=str(body.get("pr_id", "")),
                reviewer=str(body.get("reviewer", "project_owner")),
                decision=str(body.get("decision", "approved")),
                comment=str(body.get("comment", "")),
            )
            self._send_json(200, {"ok": True, "pull_request": pr})
            return True

        if path == "/api/tracker/pull-requests/merge":
            pr = merge_pull_request(
                pr_id=str(body.get("pr_id", "")),
                merged_by=str(body.get("merged_by", "Quix")),
                complete_work_items=bool(body.get("complete_work_items", True)),
            )
            self._send_json(200, {"ok": True, "pull_request": pr})
            return True

        return False
