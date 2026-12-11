/* -------------------------------------------------------------------------
   silkloom — Azure DevOps-inspired local project tracker & change weaver UI
   Talks strictly to local loopback `/api/tracker*` endpoints. Zero external
   calls, zero inline style mutations (100% `style-src 'self'` CSP compliant).
   ------------------------------------------------------------------------- */

(() => {
  "use strict";

  const SVG_NS = "http://www.w3.org/2000/svg";
  const COMPLETED_SET = new Set(["COMPLETED", "RESOLVED"]);
  const TYPE_META = {
    epic: { icon: "🔶", label: "Epic", childType: "feature" },
    feature: { icon: "🟣", label: "Feature", childType: "user_story" },
    user_story: { icon: "🔵", label: "User Story", childType: "task" },
    task: { icon: "🟢", label: "Task", childType: null },
    bug: { icon: "🔴", label: "Bug", childType: "task" },
  };
  const VALID_STATUSES = [
    "PLANNED", "GROOMED", "READY", "IN_PROGRESS", "IN_REVIEW",
    "COMPLETED", "RESOLVED", "BLOCKED", "FLAGGED_FOR_REVIEW",
  ];

  const state = {
    ledger: null,
    ws: null,
    byId: new Map(),
    view: "analytics", // "analytics" | "gantt" | "tree" | "board" | "deps" | "tokens" | "prs" | "governance"
    dagFocusId: null,
    collapsedIds: new Set(),
    editingItemId: null,
    isCreatingNew: false,
    searchTimer: null,
    toastTimer: null,
  };

  const el = {};
  [
    "slVersionChip", "slBranchBadge", "slHeadBadge", "slCleanBadge",
    "slVerifyBtn", "slRunGatesBtn", "slOpenCommitModalBtn", "slNewWorkItemBtn", "slDirtyBanner",
    "slKpiTotalItems", "slKpiTypeBreakdown", "slKpiPoints", "slKpiPointsPct",
    "slKpiProgressMount", "slKpiDepEdges", "slKpiBlockedCount", "slKpiTokens", "slKpiTokenBurnPct", "slKpiTokenProgressMount",
    "slKpiTokPerPt", "slKpiCostDelta", "slKpiCostProgressMount", "slTypeCostGrid", "slKpiPrs",
    "slKpiCommits", "slClearMilestoneBtn", "slMilestonesStrip", "slTabAnalyticsBtn", "slTabGanttBtn", "slTabTreeBtn",
    "slTabBoardBtn", "slTabDepsBtn", "slTabTokensBtn", "slTokenTabBadge", "slTabPrsBtn", "slPrTabCount",
    "slTabGovernanceBtn", "slSharedFilters", "slExpandAllBtn",
    "slCollapseFeaturesBtn", "slFilterMilestone", "slFilterType",
    "slFilterStatus", "slFilterPriority", "slFilterArea", "slBlockedOnlyCheck",
    "slSearchInput", "slAnalyticsView", "slAnMeanRatioBadge", "slAnStdDevBadge", "slAnIqrBadge",
    "slAnTrendShiftBadge", "slAnItemScopeSelect", "slAnTimeAxisSelect", "slAnSortSelect",
    "slChartRatioOverTimeSvg", "slChartRatioVariabilitySvg", "slChartPointsPerItemSvg",
    "slChartTokensPerItemSvg", "slGanttView", "slGanttSpanBadge", "slGanttTotalWorkBadge",
    "slGanttParallelBadge", "slGanttPeakStreamsBadge", "slGanttBaselineSelect",
    "slGanttZoomSelect", "slGanttArrowsCheck", "slGanttFeaturesOnlyCheck",
    "slGanttScrollWrap", "slGanttSvg", "slTreeView", "slTreeRows", "slBoardView", "slDepsView", "slDagFocusLabel", "slDagInspectBtn", "slDagClearFocusBtn",
    "slDagSvg", "slDepsList", "slTokensView", "slTokAvgRateBadge",
    "slTokRemainingBadge", "slTokProjectedBadge", "slTokOverBudgetBadge",
    "slMilestoneTokenTable", "slFeatureTokenTable", "slPrsView", "slToggleNewPrBtn", "slNewPrForm", "slPrSource",
    "slPrTarget", "slPrCrId", "slPrItems", "slPrTitle", "slPrSummary",
    "slPrHighlights", "slCancelPrBtn", "slPrsList", "slGovernanceView",
    "slToggleNewCrBtn", "slNewCrForm", "slCrRisk", "slCrItems",
    "slCrRequester", "slCrTitle", "slCrRationale", "slCrImpact",
    "slCancelCrBtn", "slStandardsList", "slCrsList", "slCommitsList",
    "slFooterVersion", "slFooterStatus", "slDrawerBackdrop", "slDrawerEyebrow", "slDrawerHeading",
    "slDrawerCloseBtn", "slWorkItemForm", "slFieldId", "slFieldType",
    "slFieldParent", "slFieldName", "slFieldStatus", "slFieldPriority",
    "slFieldPoints", "slFieldMilestone", "slFieldArea", "slFieldAssignee",
    "slFieldOverlapPts", "slFieldPointSpan", "slFieldTokenBudget",
    "slFieldTokensSpent", "slFieldTokenEfficiency", "slFieldTokenVariance",
    "slDrawerTokenLogSection", "slDrawerLogTokensForm", "slLogTokensDeltaInput",
    "slLogTokensNoteInput", "slFieldPredecessors", "slDrawerDepLinks",
    "slFieldTags", "slFieldDesc", "slFieldCriteria", "slDrawerError",
    "slDrawerAddChildBtn", "slDrawerCancelBtn", "slDrawerSaveBtn",
    "slDrawerCommentsSection", "slDrawerCommentsList", "slDrawerCommentForm",
    "slCommentAuthor", "slCommentInput", "slCommitModal", "slCommitForm",
    "slCommitBranch", "slCommitItems", "slCommitAuthor", "slCommitMessage",
    "slCommitAllowEmpty", "slCommitCancelBtn", "slToast",
  ].forEach((id) => { el[id] = document.getElementById(id); });

  async function api(url, options = {}) {
    const opts = { ...options, headers: { ...(options.headers || {}) } };
    if (opts.body && typeof opts.body !== "string") {
      opts.headers["Content-Type"] = "application/json";
      opts.body = JSON.stringify(opts.body);
    }
    const resp = await fetch(url, opts);
    const txt = await resp.text();
    let data;
    try { data = txt ? JSON.parse(txt) : {}; }
    catch { data = { error: txt || `HTTP ${resp.status}` }; }
    if (!resp.ok) throw new Error(data.error || `Request failed (${resp.status})`);
    return data;
  }

  function showToast(msg) {
    el.slToast.textContent = msg;
    el.slToast.classList.add("visible");
    clearTimeout(state.toastTimer);
    state.toastTimer = setTimeout(() => el.slToast.classList.remove("visible"), 2900);
  }

  function splitCsv(raw) {
    return String(raw || "")
      .split(",")
      .map((s) => s.trim())
      .filter(Boolean);
  }

  function formatTokens(val) {
    const n = Number(val) || 0;
    if (Math.abs(n) >= 1000000) return `${(n / 1000000).toFixed(2)}M`;
    if (Math.abs(n) >= 10000) return `${(n / 1000).toFixed(1)}k`;
    return n.toLocaleString();
  }

  // Pure-SVG progress bar helper (zero inline CSS styles -> strict CSP safe!)
  function createProgressSvg(pct, fillColor = "#75d7ae") {
    const clamped = Math.max(0, Math.min(100, Number(pct) || 0));
    const svg = document.createElementNS(SVG_NS, "svg");
    svg.setAttribute("viewBox", "0 0 100 6");
    svg.setAttribute("preserveAspectRatio", "none");
    svg.setAttribute("class", "sl-progress-svg");
    svg.setAttribute("aria-hidden", "true");

    const track = document.createElementNS(SVG_NS, "rect");
    track.setAttribute("x", "0");
    track.setAttribute("y", "0");
    track.setAttribute("width", "100");
    track.setAttribute("height", "6");
    track.setAttribute("rx", "3");
    track.setAttribute("fill", "#222938");

    const bar = document.createElementNS(SVG_NS, "rect");
    bar.setAttribute("x", "0");
    bar.setAttribute("y", "0");
    bar.setAttribute("width", String(clamped));
    bar.setAttribute("height", "6");
    bar.setAttribute("rx", "3");
    bar.setAttribute("fill", clamped >= 100 ? "#75d7ae" : fillColor);

    svg.append(track, bar);
    return svg;
  }

  // -----------------------------------------------------------------------
  // Load & Index Ledger
  // -----------------------------------------------------------------------

  async function loadAll({ verifyOnly = false } = {}) {
    try {
      if (verifyOnly && state.ledger) {
        state.ws = await api("/api/tracker/status");
        renderHeaderStatus();
        return;
      }
      const res = await api("/api/tracker");
      state.ledger = res.ledger;
      state.ws = res.workspace_status;
      state.byId.clear();
      (state.ledger.work_items || []).forEach((it) => state.byId.set(it.id, it));

      populateFilterSelects();
      renderHeaderStatus();
      renderKpis();
      renderMilestonesStrip();
      renderActiveView();

      if (state.editingItemId && state.byId.has(state.editingItemId) && !el.slDrawerBackdrop.hidden) {
        openInspector(state.editingItemId);
      }
    } catch (err) {
      showToast(err.message);
    }
  }

  function populateFilterSelects() {
    const milestones = state.ledger.milestones || [];
    const prevMs = el.slFilterMilestone.value;
    el.slFilterMilestone.replaceChildren();
    const allMs = document.createElement("option");
    allMs.value = "";
    allMs.textContent = "All milestones";
    el.slFilterMilestone.append(allMs);
    milestones.forEach((ms) => {
      const opt = document.createElement("option");
      opt.value = ms.id;
      opt.textContent = `${ms.id} (${ms.version || ""}) · ${ms.status}`;
      el.slFilterMilestone.append(opt);
    });
    if ([...el.slFilterMilestone.options].some((o) => o.value === prevMs)) {
      el.slFilterMilestone.value = prevMs;
    }

    const areas = [...new Set((state.ledger.work_items || []).map((it) => it.area_path).filter(Boolean))].sort();
    const prevArea = el.slFilterArea.value;
    el.slFilterArea.replaceChildren();
    const allArea = document.createElement("option");
    allArea.value = "";
    allArea.textContent = "All areas";
    el.slFilterArea.append(allArea);
    areas.forEach((area) => {
      const opt = document.createElement("option");
      opt.value = area;
      opt.textContent = area;
      el.slFilterArea.append(opt);
    });
    if ([...el.slFilterArea.options].some((o) => o.value === prevArea)) {
      el.slFilterArea.value = prevArea;
    }
  }

  function renderHeaderStatus() {
    const ws = state.ws;
    const proj = state.ledger?.project || {};
    const verTxt = `v${String(proj.current_version || "13.3.0").replace(/^v/i, "")}`;
    el.slVersionChip.textContent = verTxt;
    if (el.slFooterVersion) el.slFooterVersion.textContent = verTxt;
    if (!ws) return;
    el.slBranchBadge.textContent = `⑂ ${ws.active_branch || "main"}`;
    el.slHeadBadge.textContent = `HEAD ${ws.head_commit_id || "—"}`;
    if (ws.clean) {
      el.slCleanBadge.className = "rename-status-pill is-synced";
      el.slCleanBadge.textContent = `✓ Clean (${ws.tracked_file_count} files match HEAD)`;
      el.slDirtyBanner.hidden = true;
      el.slDirtyBanner.replaceChildren();
    } else {
      el.slCleanBadge.className = "rename-status-pill is-pending";
      el.slCleanBadge.textContent = `⚠ ${ws.changed_count} uncommitted file(s)`;
      el.slDirtyBanner.hidden = false;
      el.slDirtyBanner.replaceChildren();
      (ws.changes || []).forEach((ch) => {
        const div = document.createElement("div");
        div.textContent = `[${ch.action.toUpperCase()}] ${ch.path}`;
        el.slDirtyBanner.append(div);
      });
    }
    el.slFooterStatus.textContent = `Tree SHA-256: ${(ws.live_tree_hash || "").slice(0, 16)}… · 100% local`;
  }

  function renderKpis() {
    const items = state.ledger.work_items || [];
    const prs = state.ledger.pull_requests || [];
    const commits = state.ledger.commits || [];

    const feats = items.filter((i) => i.type === "feature");
    const stories = items.filter((i) => i.type === "user_story");
    const tasks = items.filter((i) => i.type === "task");
    const bugs = items.filter((i) => i.type === "bug");

    el.slKpiTotalItems.textContent = items.length.toLocaleString();
    el.slKpiTypeBreakdown.textContent = `${feats.length}F · ${stories.length}US · ${tasks.length}T · ${bugs.length}B`;

    // Roll up story points across top-level roots so we never double-count parent+child
    const roots = items.filter((i) => !i.parent_id || !state.byId.has(i.parent_id));
    const totalPts = roots.reduce((acc, r) => acc + (Number(r.rolled_up_points) || 0), 0);
    const donePts = roots.reduce((acc, r) => acc + (Number(r.completed_points) || 0), 0);
    const pct = totalPts > 0 ? Math.round((donePts / totalPts) * 100) : 0;

    el.slKpiPoints.textContent = `${donePts.toLocaleString()} / ${totalPts.toLocaleString()} pts`;
    el.slKpiPointsPct.textContent = `${pct}% done`;
    el.slKpiProgressMount.replaceChildren(createProgressSvg(pct, "#8b9cff"));

    const depEdges = items.reduce((acc, i) => acc + (i.predecessor_ids ? i.predecessor_ids.length : 0), 0);
    const blockedCnt = items.filter((i) => i.is_blocked).length;
    el.slKpiDepEdges.textContent = `${depEdges.toLocaleString()} links`;
    el.slKpiBlockedCount.textContent = `${blockedCnt.toLocaleString()} blocked`;

    const tokOv = state.ledger?.token_summary?.overall || {};
    const tSpent = Number(tokOv.total_spent) || 0;
    const tBudget = Number(tokOv.total_budget) || 0;
    const tPct = Number(tokOv.burn_pct) || 0;
    el.slKpiTokens.textContent = `${formatTokens(tSpent)} / ${formatTokens(tBudget)}`;
    el.slKpiTokenBurnPct.textContent = `${tPct}% · ${formatTokens(tokOv.avg_tokens_per_point || 0)}/pt`;
    el.slKpiTokenProgressMount.replaceChildren(
      createProgressSvg(Math.min(100, tPct), tPct > 100 ? "#ef8d93" : "#f0b965"),
    );

    const actualTpp = Number(tokOv.avg_tokens_per_point) || 0;
    const targetTpp = Number(tokOv.target_tokens_per_point) || 1250;
    const deltaTpp = Number(tokOv.cost_delta_per_point) || 0;
    const effPct = Number(tokOv.cost_efficiency_pct) || 100;
    el.slKpiTokPerPt.textContent = `${actualTpp.toLocaleString()} tok/pt`;
    el.slKpiCostDelta.textContent = actualTpp > 0
      ? `${deltaTpp <= 0 ? "" : "+"}${deltaTpp.toLocaleString()} vs ${targetTpp.toLocaleString()} (${effPct}% eff)`
      : `Target: ${targetTpp.toLocaleString()} tok/pt`;
    el.slKpiCostProgressMount.replaceChildren(
      createProgressSvg(Math.min(100, Math.round((actualTpp / targetTpp) * 100)), actualTpp > targetTpp ? "#ef8d93" : "#75d7ae"),
    );
    if (el.slTokenTabBadge) el.slTokenTabBadge.textContent = `${tPct}%`;

    el.slKpiPrs.textContent = `${prs.length} PRs`;
    el.slKpiCommits.textContent = `${commits.length} commits`;
    el.slPrTabCount.textContent = String(prs.length);
  }

  function renderMilestonesStrip() {
    el.slMilestonesStrip.replaceChildren();
    const milestones = state.ledger.milestones || [];
    const items = state.ledger.work_items || [];
    const selectedMs = el.slFilterMilestone.value;
    el.slClearMilestoneBtn.hidden = !selectedMs;

    milestones.forEach((ms) => {
      const msRoots = items.filter((it) => it.milestone === ms.id && (!it.parent_id || state.byId.get(it.parent_id)?.milestone !== ms.id));
      const msPts = msRoots.reduce((a, r) => a + (Number(r.rolled_up_points) || 0), 0);
      const msDone = msRoots.reduce((a, r) => a + (Number(r.completed_points) || 0), 0);
      const msFeatCount = items.filter((it) => it.milestone === ms.id && it.type === "feature").length;

      const card = document.createElement("button");
      card.type = "button";
      const isLead = ms.id.startsWith("SL-");
      card.className = `sl-ms-card${selectedMs === ms.id ? " is-active" : ""}${isLead ? " is-silkloom-lead" : ""}`;

      const top = document.createElement("div");
      top.className = "sl-ms-top";
      const code = document.createElement("span");
      code.className = "sl-ms-code";
      code.textContent = `${ms.id} · ${ms.version || ""}`;
      const pill = document.createElement("span");
      pill.className = `rename-status-pill ${ms.status === "COMPLETED" ? "is-synced" : "is-pending"}`;
      pill.textContent = ms.status;
      top.append(code, pill);

      const title = document.createElement("div");
      title.className = "sl-ms-title";
      title.textContent = ms.title;

      const foot = document.createElement("div");
      foot.className = "sl-ms-foot";
      const msTokSpent = msRoots.reduce((a, r) => a + (Number(r.rolled_up_tokens_spent) || 0), 0);
      const msTokBudget = msRoots.reduce((a, r) => a + (Number(r.rolled_up_token_budget) || 0), 0);
      const fLeft = document.createElement("span");
      fLeft.textContent = `${msDone}/${msPts} pts`;
      const fRight = document.createElement("span");
      fRight.textContent = `🔥 ${formatTokens(msTokSpent)}/${formatTokens(msTokBudget)}`;
      foot.append(fLeft, fRight);

      card.append(top, title, foot);
      card.addEventListener("click", () => {
        el.slFilterMilestone.value = el.slFilterMilestone.value === ms.id ? "" : ms.id;
        renderMilestonesStrip();
        renderActiveView();
      });
      el.slMilestonesStrip.append(card);
    });
  }

  // -----------------------------------------------------------------------
  // Filtering & View Switching
  // -----------------------------------------------------------------------

  function itemMatchesSelfFilter(it) {
    const ms = el.slFilterMilestone.value;
    const tp = el.slFilterType.value;
    const st = el.slFilterStatus.value;
    const pr = el.slFilterPriority.value;
    const ar = el.slFilterArea.value;
    const blkOnly = el.slBlockedOnlyCheck.checked;
    const q = el.slSearchInput.value.trim().toLocaleLowerCase();

    if (ms && it.milestone !== ms) return false;
    if (tp && it.type !== tp) return false;
    if (st === "ACTIVE_ONLY") {
      if (COMPLETED_SET.has(it.status)) return false;
    } else if (st && it.status !== st) {
      return false;
    }
    if (pr && String(it.priority) !== pr) return false;
    if (ar && it.area_path !== ar) return false;
    if (blkOnly && !it.is_blocked) return false;

    if (q) {
      const tagsTxt = (it.tags || []).join(" ");
      const hay = `${it.id} ${it.name} ${it.description || ""} ${it.acceptance_criteria || ""} ${it.area_path || ""} ${tagsTxt}`.toLocaleLowerCase();
      if (!hay.includes(q)) return false;
    }
    return true;
  }

  function switchView(nextView) {
    state.view = nextView;
    const tabs = [
      { key: "analytics", btn: el.slTabAnalyticsBtn, panel: el.slAnalyticsView },
      { key: "gantt", btn: el.slTabGanttBtn, panel: el.slGanttView },
      { key: "tree", btn: el.slTabTreeBtn, panel: el.slTreeView },
      { key: "board", btn: el.slTabBoardBtn, panel: el.slBoardView },
      { key: "deps", btn: el.slTabDepsBtn, panel: el.slDepsView },
      { key: "tokens", btn: el.slTabTokensBtn, panel: el.slTokensView },
      { key: "prs", btn: el.slTabPrsBtn, panel: el.slPrsView },
      { key: "governance", btn: el.slTabGovernanceBtn, panel: el.slGovernanceView },
    ];
    tabs.forEach(({ key, btn, panel }) => {
      const active = key === nextView;
      panel.hidden = !active;
      btn.classList.toggle("active", active);
      if (active) btn.setAttribute("aria-current", "page");
      else btn.removeAttribute("aria-current");
    });
    el.slSharedFilters.hidden = !(nextView === "analytics" || nextView === "gantt" || nextView === "tree" || nextView === "board" || nextView === "deps");
    renderActiveView();
  }

  function renderActiveView() {
    if (!state.ledger) return;
    if (state.view === "analytics") renderVisualAnalyticsView();
    else if (state.view === "gantt") renderPointGanttView();
    else if (state.view === "tree") renderTreeView();
    else if (state.view === "board") renderBoardView();
    else if (state.view === "deps") renderDependenciesView();
    else if (state.view === "tokens") renderTokenAnalyticsView();
    else if (state.view === "prs") renderPrMockupsView();
    else if (state.view === "governance") renderGovernanceView();
  }

  // -----------------------------------------------------------------------
  // VIEW A: Point Breakdown, Token Spend & Estimate:Actual Ratio Variability Over Time (F-49)
  // -----------------------------------------------------------------------

  function getFilteredItemsForAnalytics() {
    const scope = el.slAnItemScopeSelect ? el.slAnItemScopeSelect.value : "feature";
    const sortBy = el.slAnSortSelect ? el.slAnSortSelect.value : "chrono";
    const msOrder = new Map(
      (state.ledger?.analytics_summary?.milestone_timeline || []).map((m, i) => [m.id, i]),
    );

    const list = (state.ledger?.work_items || []).filter((it) => {
      if (!itemMatchesSelfFilter(it)) return false;
      if (scope === "epic") return it.type === "epic";
      if (scope === "feature") return it.type === "feature";
      if (scope === "user_story") return it.type === "user_story";
      if (scope === "task") return it.type === "task" || it.type === "bug";
      return true;
    });

    list.sort((a, b) => {
      if (sortBy === "points_desc") {
        return (Number(b.rolled_up_points) || 0) - (Number(a.rolled_up_points) || 0);
      }
      if (sortBy === "tokens_desc") {
        return (Number(b.rolled_up_tokens_spent) || 0) - (Number(a.rolled_up_tokens_spent) || 0);
      }
      if (sortBy === "ratio_dev") {
        const da = a.estimate_to_actual_ratio ? Math.abs(Number(a.estimate_to_actual_ratio) - 1) : -1;
        const db = b.estimate_to_actual_ratio ? Math.abs(Number(b.estimate_to_actual_ratio) - 1) : -1;
        return db - da;
      }
      const ma = msOrder.has(a.milestone) ? msOrder.get(a.milestone) : 999;
      const mb = msOrder.has(b.milestone) ? msOrder.get(b.milestone) : 999;
      if (ma !== mb) return ma - mb;
      return (a.priority_rank || 9999) - (b.priority_rank || 9999);
    });
    return list;
  }

  function renderRatioOverTimeSvg() {
    const svg = el.slChartRatioOverTimeSvg;
    if (!svg) return;
    svg.replaceChildren();
    const an = state.ledger?.analytics_summary || {};
    const axisMode = el.slAnTimeAxisSelect ? el.slAnTimeAxisSelect.value : "milestone";
    const series = axisMode === "feature"
      ? (an.feature_progression || [])
      : (an.milestone_timeline || []);

    const W = 740;
    const H = 310;
    svg.setAttribute("viewBox", `0 0 ${W} ${H}`);

    if (!series.length) {
      svg.append(svgEl("text", { x: 24, y: 50, fill: "#9ba5b5", "font-size": 12 }, "No completed progression points yet."));
      return;
    }

    const PAD_L = 56;
    const PAD_R = 26;
    const PAD_T = 26;
    const PAD_B = 54;
    const plotW = W - PAD_L - PAD_R;
    const plotH = H - PAD_T - PAD_B;

    const getVal = (pt) => Number(pt.estimate_to_actual_ratio) || 1.0;
    const getCum = (pt) => Number(axisMode === "feature" ? pt.cumulative_ratio : pt.cumulative_estimate_to_actual_ratio) || 1.0;
    const getHi = (pt) => {
      if (axisMode === "feature") return Number(pt.upper_band_ratio) || getVal(pt);
      return Number(pt.ratio_mean || getVal(pt)) + Number(pt.ratio_std || 0);
    };
    const getLo = (pt) => {
      if (axisMode === "feature") return Number(pt.lower_band_ratio) || getVal(pt);
      return Math.max(0, Number(pt.ratio_mean || getVal(pt)) - Number(pt.ratio_std || 0));
    };

    const allY = [0.85, 1.0, 1.25, ...series.flatMap((p) => [getVal(p), getCum(p), getHi(p), getLo(p)])];
    const minY = Math.max(0.5, Math.floor((Math.min(...allY) - 0.04) * 20) / 20);
    const maxY = Math.ceil((Math.max(...allY) + 0.04) * 20) / 20;
    const spanY = Math.max(0.1, maxY - minY);

    const xFor = (idx) => (series.length === 1 ? PAD_L + plotW / 2 : PAD_L + (idx / (series.length - 1)) * plotW);
    const yFor = (val) => PAD_T + plotH - ((val - minY) / spanY) * plotH;

    // Horizontal Y-axis gridlines & labels
    for (let step = 0; step <= 4; step += 1) {
      const v = minY + (spanY * step) / 4;
      const y = yFor(v);
      svg.append(svgEl("line", { x1: PAD_L, y1: y.toFixed(1), x2: W - PAD_R, y2: y.toFixed(1), stroke: "#1f2738", "stroke-width": 1 }));
      svg.append(svgEl("text", { x: PAD_L - 8, y: (y + 3.5).toFixed(1), fill: "#8f9bb0", "font-size": 9.5, "text-anchor": "end" }, `${v.toFixed(2)}×`));
    }

    // 1.00x Estimate = Actual Parity Reference Line
    if (1.0 >= minY && 1.0 <= maxY) {
      const yPar = yFor(1.0);
      svg.append(svgEl("line", {
        x1: PAD_L, y1: yPar.toFixed(1), x2: W - PAD_R, y2: yPar.toFixed(1),
        stroke: "#ef8d93", "stroke-width": 1.2, "stroke-dasharray": "4 4",
      }));
      svg.append(svgEl("text", { x: W - PAD_R - 4, y: (yPar - 5).toFixed(1), fill: "#ef8d93", "font-size": 8.5, "text-anchor": "end" }, "1.00× Parity (1,250 tok/pt)"));
    }

    // Shaded ±1σ Variability Envelope Polygon
    if (series.length > 1) {
      const topPts = series.map((p, i) => `${xFor(i).toFixed(1)},${yFor(getHi(p)).toFixed(1)}`);
      const botPts = [...series].reverse().map((p, revI) => {
        const origI = series.length - 1 - revI;
        return `${xFor(origI).toFixed(1)},${yFor(getLo(p)).toFixed(1)}`;
      });
      svg.append(svgEl("polygon", {
        points: [...topPts, ...botPts].join(" "),
        fill: "#75d7ae",
        "fill-opacity": "0.14",
        stroke: "#75d7ae",
        "stroke-opacity": "0.35",
        "stroke-width": 1,
      }));

      // Cumulative Ratio Trend Polyline
      const cumLinePts = series.map((p, i) => `${xFor(i).toFixed(1)},${yFor(getCum(p)).toFixed(1)}`).join(" ");
      svg.append(svgEl("polyline", {
        points: cumLinePts,
        fill: "none",
        stroke: "#8b9cff",
        "stroke-width": 2,
        "stroke-dasharray": "5 3",
      }));

      // Period Estimate:Actual Ratio Polyline
      const valLinePts = series.map((p, i) => `${xFor(i).toFixed(1)},${yFor(getVal(p)).toFixed(1)}`).join(" ");
      svg.append(svgEl("polyline", {
        points: valLinePts,
        fill: "none",
        stroke: "#f0b965",
        "stroke-width": 2.4,
      }));
    }

    // Interactive Data Points & X-axis labels
    const labelEvery = series.length > 20 ? 4 : (series.length > 12 ? 2 : 1);
    series.forEach((p, idx) => {
      const cx = xFor(idx);
      const cy = yFor(getVal(p));
      const grp = svgEl("g", { class: "sl-an-bar-row" });
      if (axisMode === "feature" && p.id) {
        grp.addEventListener("click", () => openInspector(p.id));
      } else if (p.id) {
        grp.addEventListener("click", () => {
          el.slFilterMilestone.value = p.id;
          renderMilestonesStrip();
          renderVisualAnalyticsView();
        });
      }

      grp.append(svgEl("circle", {
        cx: cx.toFixed(1),
        cy: cy.toFixed(1),
        r: axisMode === "feature" ? 3.8 : 4.8,
        fill: "#f0b965",
        stroke: "#11151f",
        "stroke-width": 1.4,
      }));

      const lbl = axisMode === "feature" ? p.id : `${p.id}`;
      const cvTxt = axisMode === "feature" ? p.rolling_cv_pct : p.ratio_cv_pct;
      grp.append(svgEl("title", {}, `${lbl} (${p.version || ""})\nEst:Act Ratio: ${getVal(p).toFixed(3)}× (${p.tokens_per_point} tok/pt)\nCumulative Ratio: ${getCum(p).toFixed(3)}×\nVariability CV: ${Number(cvTxt || 0).toFixed(2)}%`));
      svg.append(grp);

      if (idx % labelEvery === 0 || idx === series.length - 1) {
        svg.append(svgEl("text", {
          x: cx.toFixed(1),
          y: String(H - 24),
          fill: "#9aa5b8",
          "font-size": 8.5,
          "text-anchor": "middle",
        }, lbl));
        if (axisMode === "milestone" && p.version) {
          svg.append(svgEl("text", {
            x: cx.toFixed(1),
            y: String(H - 12),
            fill: "#6c7890",
            "font-size": 8,
            "text-anchor": "middle",
          }, p.version));
        }
      }
    });
  }

  function renderRatioVariabilityPerItemSvg(items) {
    const svg = el.slChartRatioVariabilitySvg;
    if (!svg) return;
    svg.replaceChildren();
    const measured = items.filter((it) => it.estimate_to_actual_ratio !== null && it.estimate_to_actual_ratio !== undefined).slice(0, 60);

    const W = 720;
    const ROW_H = 26;
    const PAD_L = 175;
    const PAD_R = 76;
    const PAD_T = 30;
    const H = Math.max(130, PAD_T + measured.length * ROW_H + 16);
    svg.setAttribute("viewBox", `0 0 ${W} ${H}`);

    if (!measured.length) {
      svg.append(svgEl("text", { x: 24, y: 55, fill: "#9ba5b5", "font-size": 12 }, "No token-spend items in this filter scope."));
      return;
    }

    const ratios = measured.map((m) => Number(m.estimate_to_actual_ratio) || 1.0);
    const meanR = ratios.reduce((a, b) => a + b, 0) / ratios.length;
    const stdR = Math.sqrt(ratios.reduce((a, b) => a + (b - meanR) ** 2, 0) / ratios.length);
    const minX = Math.max(0.5, Math.min(0.85, Math.min(...ratios) - 0.05));
    const maxX = Math.max(1.2, Math.max(...ratios) + 0.05);
    const spanX = Math.max(0.15, maxX - minX);
    const plotW = W - PAD_L - PAD_R;
    const xFor = (v) => PAD_L + ((v - minX) / spanX) * plotW;

    // Shaded ±1σ band around mean
    const xBandLo = xFor(Math.max(minX, meanR - stdR));
    const xBandHi = xFor(Math.min(maxX, meanR + stdR));
    svg.append(svgEl("rect", {
      x: xBandLo.toFixed(1),
      y: String(PAD_T - 6),
      width: Math.max(2, xBandHi - xBandLo).toFixed(1),
      height: String(H - PAD_T),
      fill: "#8b9cff",
      "fill-opacity": "0.12",
    }));

    // 1.00x parity line & Mean μ line
    const xPar = xFor(1.0);
    svg.append(svgEl("line", { x1: xPar.toFixed(1), y1: 18, x2: xPar.toFixed(1), y2: H, stroke: "#ef8d93", "stroke-width": 1.2, "stroke-dasharray": "3 3" }));
    svg.append(svgEl("text", { x: xPar.toFixed(1), y: 14, fill: "#ef8d93", "font-size": 8.5, "text-anchor": "middle" }, "1.00×"));

    const xMean = xFor(meanR);
    svg.append(svgEl("line", { x1: xMean.toFixed(1), y1: 18, x2: xMean.toFixed(1), y2: H, stroke: "#75d7ae", "stroke-width": 1.3 }));
    svg.append(svgEl("text", { x: xMean.toFixed(1), y: 14, fill: "#75d7ae", "font-size": 8.5, "text-anchor": "middle" }, `μ=${meanR.toFixed(2)}×`));

    measured.forEach((it, idx) => {
      const yMid = PAD_T + idx * ROW_H + ROW_H / 2;
      const rVal = Number(it.estimate_to_actual_ratio) || 1.0;
      const cx = xFor(rVal);
      const isFavorable = rVal >= 1.0;
      const col = isFavorable ? "#75d7ae" : "#ef8d93";

      const grp = svgEl("g", { class: "sl-an-bar-row" });
      grp.addEventListener("click", () => openInspector(it.id));

      if (idx % 2 === 1) {
        grp.append(svgEl("rect", { x: 0, y: yMid - ROW_H / 2, width: W, height: ROW_H, fill: "#141925", "fill-opacity": "0.5" }));
      }
      const shortNm = `${it.id} · ${it.name}`;
      grp.append(svgEl("text", {
        x: 10, y: yMid + 3.5, fill: "#cbd4e6", "font-size": 9.5, "font-weight": 650,
      }, shortNm.length > 24 ? `${shortNm.slice(0, 23)}…` : shortNm));

      // Stem from 1.00x parity line to item ratio dot
      grp.append(svgEl("line", {
        x1: Math.min(xPar, cx).toFixed(1),
        y1: yMid.toFixed(1),
        x2: Math.max(xPar, cx).toFixed(1),
        y2: yMid.toFixed(1),
        stroke: col,
        "stroke-width": 2.2,
      }));
      grp.append(svgEl("circle", {
        cx: cx.toFixed(1),
        cy: yMid.toFixed(1),
        r: 4.5,
        fill: col,
      }));
      grp.append(svgEl("text", {
        x: String(W - 8),
        y: yMid + 3.5,
        fill: col,
        "font-size": 9,
        "font-weight": 750,
        "text-anchor": "end",
      }, `${rVal.toFixed(2)}× (${it.tokens_per_point})`));
      grp.append(svgEl("title", {}, `${it.id}: ${it.name}\nEst:Act Ratio: ${rVal.toFixed(3)}× (${it.ratio_deviation_pct >= 0 ? "+" : ""}${it.ratio_deviation_pct}%)\nActual: ${it.tokens_per_point} tok/pt vs Est: ${it.estimated_tokens_per_point} tok/pt`));
      svg.append(grp);
    });
  }

  function renderPointsPerItemSvg(items) {
    const svg = el.slChartPointsPerItemSvg;
    if (!svg) return;
    svg.replaceChildren();
    const subset = items.slice(0, 60);

    const W = 720;
    const ROW_H = 26;
    const PAD_L = 185;
    const PAD_R = 84;
    const PAD_T = 22;
    const H = Math.max(120, PAD_T + subset.length * ROW_H + 14);
    svg.setAttribute("viewBox", `0 0 ${W} ${H}`);

    if (!subset.length) {
      svg.append(svgEl("text", { x: 24, y: 55, fill: "#9ba5b5", "font-size": 12 }, "No work items match the current filter."));
      return;
    }

    const maxPts = Math.max(5, ...subset.map((it) => Number(it.rolled_up_points || it.points) || 0));
    const plotW = W - PAD_L - PAD_R;
    const TYPE_COLORS = {
      epic: "#f0b965",
      feature: "#b67bff",
      user_story: "#58a6ff",
      task: "#75d7ae",
      bug: "#ef8d93",
    };

    subset.forEach((it, idx) => {
      const yMid = PAD_T + idx * ROW_H + ROW_H / 2;
      const totPts = Number(it.rolled_up_points || it.points) || 0;
      const donePts = Number(it.completed_points) || 0;
      const wTot = Math.max(4, (totPts / maxPts) * plotW);
      const wDone = totPts > 0 ? Math.max(0, (donePts / totPts) * wTot) : 0;
      const col = TYPE_COLORS[it.type] || "#8b9cff";

      const grp = svgEl("g", { class: "sl-an-bar-row" });
      grp.addEventListener("click", () => openInspector(it.id));

      if (idx % 2 === 1) {
        grp.append(svgEl("rect", { x: 0, y: yMid - ROW_H / 2, width: W, height: ROW_H, fill: "#141925", "fill-opacity": "0.5" }));
      }
      const lbl = `${it.id} · ${it.name}`;
      grp.append(svgEl("text", {
        x: 10, y: yMid + 3.5, fill: "#cbd4e6", "font-size": 9.5, "font-weight": 650,
      }, lbl.length > 26 ? `${lbl.slice(0, 25)}…` : lbl));

      grp.append(svgEl("rect", {
        x: PAD_L, y: yMid - 7, width: wTot.toFixed(1), height: 14, rx: 3.5,
        fill: col, "fill-opacity": "0.26", stroke: col, "stroke-width": 1,
      }));
      if (wDone > 0) {
        grp.append(svgEl("rect", {
          x: PAD_L, y: yMid - 7, width: wDone.toFixed(1), height: 14, rx: 3.5,
          fill: col, "fill-opacity": "0.85",
        }));
      }
      grp.append(svgEl("text", {
        x: (PAD_L + wTot + 6).toFixed(1),
        y: yMid + 3.5,
        fill: "#dce4f7",
        "font-size": 9,
        "font-weight": 700,
      }, `${donePts}/${totPts} pts`));
      grp.append(svgEl("title", {}, `${it.id}: ${it.name}\nPoints: ${donePts} / ${totPts} pts (${it.progress_pct}%)\nMilestone: ${it.milestone}`));
      svg.append(grp);
    });
  }

  function renderTokensPerItemSvg(items) {
    const svg = el.slChartTokensPerItemSvg;
    if (!svg) return;
    svg.replaceChildren();
    const subset = items.slice(0, 60);

    const W = 720;
    const ROW_H = 26;
    const PAD_L = 185;
    const PAD_R = 104;
    const PAD_T = 22;
    const H = Math.max(120, PAD_T + subset.length * ROW_H + 14);
    svg.setAttribute("viewBox", `0 0 ${W} ${H}`);

    if (!subset.length) {
      svg.append(svgEl("text", { x: 24, y: 55, fill: "#9ba5b5", "font-size": 12 }, "No work items match the current filter."));
      return;
    }

    const maxTok = Math.max(
      1250,
      ...subset.map((it) => Math.max(Number(it.rolled_up_tokens_spent) || 0, Number(it.rolled_up_token_budget) || 0)),
    );
    const plotW = W - PAD_L - PAD_R;

    subset.forEach((it, idx) => {
      const yMid = PAD_T + idx * ROW_H + ROW_H / 2;
      const spent = Number(it.rolled_up_tokens_spent) || 0;
      const budget = Number(it.rolled_up_token_budget) || 0;
      const wBud = Math.max(4, (budget / maxTok) * plotW);
      const wSpent = spent > 0 ? Math.max(4, (spent / maxTok) * plotW) : 0;
      const over = budget > 0 && spent > budget;
      const barCol = over ? "#ef8d93" : "#f0b965";

      const grp = svgEl("g", { class: "sl-an-bar-row" });
      grp.addEventListener("click", () => openInspector(it.id));

      if (idx % 2 === 1) {
        grp.append(svgEl("rect", { x: 0, y: yMid - ROW_H / 2, width: W, height: ROW_H, fill: "#141925", "fill-opacity": "0.5" }));
      }
      const lbl = `${it.id} · ${it.name}`;
      grp.append(svgEl("text", {
        x: 10, y: yMid + 3.5, fill: "#cbd4e6", "font-size": 9.5, "font-weight": 650,
      }, lbl.length > 26 ? `${lbl.slice(0, 25)}…` : lbl));

      // Budget outline bar
      grp.append(svgEl("rect", {
        x: PAD_L, y: yMid - 7, width: wBud.toFixed(1), height: 14, rx: 3.5,
        fill: "#8b9cff", "fill-opacity": "0.14", stroke: "#8b9cff", "stroke-width": 1,
      }));
      // Actual spent bar
      if (wSpent > 0) {
        grp.append(svgEl("rect", {
          x: PAD_L, y: yMid - 5, width: wSpent.toFixed(1), height: 10, rx: 2.5,
          fill: barCol, "fill-opacity": "0.88",
        }));
      }
      const endX = PAD_L + Math.max(wBud, wSpent) + 6;
      grp.append(svgEl("text", {
        x: endX.toFixed(1),
        y: yMid + 3.5,
        fill: over ? "#ffc1c5" : "#dce4f7",
        "font-size": 9,
        "font-weight": 700,
      }, `${formatTokens(spent)}/${formatTokens(budget)}`));
      grp.append(svgEl("title", {}, `${it.id}: ${it.name}\nTokens Spent: ${spent.toLocaleString()} / Budget: ${budget.toLocaleString()} (${it.token_burn_pct}%)\nRate: ${it.tokens_per_point} tok/pt`));
      svg.append(grp);
    });
  }

  function renderVisualAnalyticsView() {
    const an = state.ledger?.analytics_summary || {};
    const fv = an.feature_variability || {};
    if (el.slAnMeanRatioBadge) {
      el.slAnMeanRatioBadge.textContent = `Mean Est:Act Ratio: ${(fv.mean || 0).toFixed(3)}×`;
    }
    if (el.slAnStdDevBadge) {
      el.slAnStdDevBadge.textContent = `StdDev σ: ±${(fv.std || 0).toFixed(4)} · CV: ${(fv.cv_pct || 0).toFixed(2)}%`;
    }
    if (el.slAnIqrBadge) {
      el.slAnIqrBadge.textContent = `IQR (P25–P75): ${(fv.p25 || 0).toFixed(3)}× – ${(fv.p75 || 0).toFixed(3)}×`;
    }
    if (el.slAnTrendShiftBadge) {
      const shift = Number(an.cv_shift_pct) || 0;
      const earlyCv = Number(an.early_half_variability?.cv_pct) || 0;
      const lateCv = Number(an.recent_half_variability?.cv_pct) || 0;
      el.slAnTrendShiftBadge.className = `rename-status-pill ${shift <= 0 ? "is-synced" : "is-pending"}`;
      el.slAnTrendShiftBadge.textContent = `CV Shift: ${earlyCv.toFixed(2)}% → ${lateCv.toFixed(2)}% (${shift >= 0 ? "+" : ""}${shift.toFixed(2)}%)`;
    }

    const filteredItems = getFilteredItemsForAnalytics();
    renderRatioOverTimeSvg();
    renderRatioVariabilityPerItemSvg(filteredItems);
    renderPointsPerItemSvg(filteredItems);
    renderTokensPerItemSvg(filteredItems);
  }

  // -----------------------------------------------------------------------
  // VIEW 0: Story-Point Progression & Parallel Dependency-Overlap SVG Gantt (F-40 & F-42)
  // -----------------------------------------------------------------------

  function svgEl(tag, attrs = {}, text = null) {
    const node = document.createElementNS(SVG_NS, tag);
    Object.entries(attrs).forEach(([k, v]) => {
      if (v !== null && v !== undefined) node.setAttribute(k, String(v));
    });
    if (text !== null) node.textContent = String(text);
    return node;
  }

  function renderPointGanttView() {
    const svg = el.slGanttSvg;
    svg.replaceChildren();
    const items = state.ledger?.work_items || [];
    const baselineMode = el.slGanttBaselineSelect.value || "active";
    const useActive = baselineMode === "active";
    const pxPerPt = Number(el.slGanttZoomSelect.value) || 14;
    const showArrows = el.slGanttArrowsCheck.checked;
    const featuresOnly = el.slGanttFeaturesOnlyCheck.checked;

    const gSummary = state.ledger?.gantt_summary?.[useActive ? "active" : "full"] || {};
    el.slGanttSpanBadge.textContent = `Critical Span: ${(gSummary.span_pts || 0).toLocaleString()} pts`;
    el.slGanttTotalWorkBadge.textContent = `Total Work: ${(gSummary.total_work_pts || 0).toLocaleString()} pts`;
    el.slGanttParallelBadge.textContent = `Parallel Overlap: ${gSummary.parallel_speedup || 1}×`;
    el.slGanttPeakStreamsBadge.textContent = `Peak Parallel: ${gSummary.max_parallel_streams || 1} streams`;

    // Filter visible rows preserving hierarchy
    const visibleMemo = new Map();
    function keepSubtree(wid) {
      if (visibleMemo.has(wid)) return visibleMemo.get(wid);
      const n = state.byId.get(wid);
      if (!n) return false;
      if (useActive && COMPLETED_SET.has(n.status) && !el.slFilterStatus.value && !el.slFilterMilestone.value) {
        visibleMemo.set(wid, false);
        return false;
      }
      let ok = itemMatchesSelfFilter(n);
      if (!featuresOnly) {
        for (const cid of n.child_ids || []) {
          if (keepSubtree(cid)) ok = true;
        }
      }
      visibleMemo.set(wid, ok);
      return ok;
    }

    const roots = items
      .filter((it) => !it.parent_id || !state.byId.has(it.parent_id))
      .sort((a, b) => (a.priority_rank || 9999) - (b.priority_rank || 9999));

    const rows = [];
    function walkGantt(node, depth) {
      if (!keepSubtree(node.id)) return;
      if (featuresOnly && node.type !== "feature") return;
      rows.push({ node, depth });
      if (featuresOnly || state.collapsedIds.has(node.id)) return;
      const kids = (node.child_ids || [])
        .map((cid) => state.byId.get(cid))
        .filter(Boolean)
        .sort((a, b) => (a.priority_rank || 9999) - (b.priority_rank || 9999));
      kids.forEach((c) => walkGantt(c, Math.min(depth + 1, 3)));
    }
    roots.forEach((r) => walkGantt(r, 0));

    if (rows.length === 0) {
      svg.setAttribute("width", "760");
      svg.setAttribute("height", "90");
      svg.setAttribute("viewBox", "0 0 760 90");
      svg.append(
        svgEl("text", { x: 24, y: 50, fill: "#9ba5b5", "font-size": 12 }, "No work items in this Point-Gantt scope (switch to Full Project History or clear filters)."),
      );
      return;
    }

    const getStart = (n) => Number(useActive && !COMPLETED_SET.has(n.status) ? n.active_start_pt : n.start_pt) || 0;
    const getEnd = (n) => {
      const s = getStart(n);
      const rawE = Number(useActive && !COMPLETED_SET.has(n.status) ? n.active_end_pt : n.end_pt) || 0;
      return Math.max(s + 1, rawE);
    };
    const isCrit = (n) => Boolean(useActive && !COMPLETED_SET.has(n.status) ? n.active_is_critical_path : n.is_critical_path);

    const maxPt = Math.max(10, ...rows.map(({ node }) => getEnd(node))) + 4;
    const LEFT_COL_W = 340;
    const HEADER_H = 56;
    const ROW_H = 34;
    const timelineW = Math.max(580, Math.ceil(maxPt * pxPerPt) + 40);
    const totalW = LEFT_COL_W + timelineW;
    const totalH = HEADER_H + rows.length * ROW_H + 18;

    svg.setAttribute("width", String(totalW));
    svg.setAttribute("height", String(totalH));
    svg.setAttribute("viewBox", `0 0 ${totalW} ${totalH}`);

    // Arrowhead markers
    const defs = svgEl("defs");
    [
      { id: "gArrCrit", color: "#f0b965" },
      { id: "gArrBlock", color: "#ef8d93" },
      { id: "gArrOk", color: "#75d7ae" },
    ].forEach(({ id, color }) => {
      const mk = svgEl("marker", {
        id, markerWidth: 7, markerHeight: 7, refX: 6, refY: 3.5, orient: "auto",
      });
      mk.append(svgEl("polygon", { points: "0,0.5 6.5,3.5 0,6.5", fill: color }));
      defs.append(mk);
    });
    svg.append(defs);

    // Header Background & Concurrency Sparkline
    svg.append(svgEl("rect", { x: 0, y: 0, width: totalW, height: HEADER_H, fill: "#151a25" }));
    svg.append(svgEl("line", { x1: 0, y1: HEADER_H, x2: totalW, y2: HEADER_H, stroke: "#2c3547", "stroke-width": 1 }));
    svg.append(svgEl("text", { x: 14, y: 23, fill: "#8b9cff", "font-size": 9.5, "font-weight": 800 }, "WORK ITEM HIERARCHY"));
    svg.append(svgEl("text", { x: 14, y: 41, fill: "#7d889c", "font-size": 9.5 }, "Parallel unblocked streams stack vertically"));

    // Concurrency density mini-bars in top band (y: 6..24)
    const buckets = gSummary.concurrency_buckets || [];
    const bucketSz = Number(gSummary.bucket_size_pts) || 1;
    const peak = Math.max(1, Number(gSummary.max_parallel_streams) || 1);
    buckets.forEach((cnt, idx) => {
      if (cnt <= 0) return;
      const bx = LEFT_COL_W + idx * bucketSz * pxPerPt;
      const bw = Math.max(2, bucketSz * pxPerPt - 1);
      const bh = Math.max(3, Math.round((cnt / peak) * 16));
      svg.append(svgEl("rect", {
        x: bx, y: 22 - bh, width: bw, height: bh, rx: 1.5,
        fill: cnt > 1 ? "#8b9cff" : "#3a455e", "fill-opacity": cnt > 1 ? "0.55" : "0.35",
      }));
    });

    // Point-Axis Grid Lines & Tick Labels (every 5 or 10 pts)
    const tickStep = pxPerPt >= 18 ? 5 : (pxPerPt >= 12 ? 10 : 20);
    for (let pt = 0; pt <= maxPt; pt += tickStep) {
      const x = LEFT_COL_W + pt * pxPerPt;
      svg.append(svgEl("line", {
        x1: x, y1: 26, x2: x, y2: totalH,
        stroke: pt === 0 ? "#4c5b7a" : "#1f2636",
        "stroke-width": pt === 0 ? 1.5 : 1,
      }));
      svg.append(svgEl("text", {
        x: x + 3, y: 44, fill: "#9aa5b8", "font-size": 9.5, "font-weight": 700,
      }, `${pt} pt`));
    }

    // Left divider line
    svg.append(svgEl("line", { x1: LEFT_COL_W, y1: 0, x2: LEFT_COL_W, y2: totalH, stroke: "#2f394d", "stroke-width": 1.2 }));

    const TYPE_COLORS = {
      epic: "#f0b965",
      feature: "#b67bff",
      user_story: "#58a6ff",
      task: "#75d7ae",
      bug: "#ef8d93",
    };

    const rowGeom = new Map();
    const barsLayer = svgEl("g");
    const arrowsLayer = svgEl("g");

    rows.forEach(({ node, depth }, idx) => {
      const yTop = HEADER_H + idx * ROW_H;
      const yMid = yTop + ROW_H / 2;
      const sPt = getStart(node);
      const ePt = getEnd(node);
      const xStart = LEFT_COL_W + sPt * pxPerPt;
      const xEnd = LEFT_COL_W + ePt * pxPerPt;
      const barW = Math.max(10, xEnd - xStart);
      const barH = node.type === "epic" ? 20 : (node.type === "feature" ? 18 : 14);
      const barY = yMid - barH / 2;

      rowGeom.set(node.id, { xStart, xEnd: xStart + barW, yMid, sPt, ePt, node });

      // Zebra row stripe + horizontal separator
      if (idx % 2 === 1) {
        barsLayer.append(svgEl("rect", { x: 0, y: yTop, width: totalW, height: ROW_H, fill: "#141925", "fill-opacity": "0.55" }));
      }
      barsLayer.append(svgEl("line", { x1: 0, y1: yTop + ROW_H, x2: totalW, y2: yTop + ROW_H, stroke: "#1b2230", "stroke-width": 1 }));

      const grp = svgEl("g", { class: "sl-gantt-bar-group" });
      grp.addEventListener("click", () => openInspector(node.id));

      // Left hierarchy label
      const indentX = 12 + depth * 14;
      const rawLabel = `${node.id} · ${node.name}`;
      const maxChars = Math.max(18, 41 - depth * 2);
      const clippedLabel = rawLabel.length > maxChars ? `${rawLabel.slice(0, maxChars - 1)}…` : rawLabel;
      grp.append(svgEl("text", {
        x: indentX, y: yMid + 4,
        fill: node.type === "feature" ? "#f1f4fc" : "#cbd4e6",
        "font-size": node.type === "feature" ? 10.5 : 10,
        "font-weight": node.type === "feature" ? 800 : 600,
      }, clippedLabel));

      // Right-aligned `[sPt–ePt]` badge in left column
      grp.append(svgEl("text", {
        x: LEFT_COL_W - 8, y: yMid + 3.5,
        fill: "#7c879c", "font-size": 9, "text-anchor": "end",
      }, `${sPt}→${ePt}pt`));

      // Gantt Bar Background + Progress Fill + Critical Path / Co-Dev Overlap styling
      const baseColor = TYPE_COLORS[node.type] || "#8b9cff";
      const crit = isCrit(node);
      const progPct = Math.max(0, Math.min(100, Number(node.progress_pct) || 0));

      grp.append(svgEl("rect", {
        class: "sl-gantt-bar-bg",
        x: xStart, y: barY, width: barW, height: barH, rx: 4,
        fill: baseColor, "fill-opacity": "0.26",
        stroke: crit ? "#f0b965" : baseColor,
        "stroke-width": crit ? 2 : 1.2,
      }));

      if (progPct > 0) {
        const fillW = Math.max(4, (barW * progPct) / 100);
        grp.append(svgEl("rect", {
          x: xStart, y: barY, width: fillW, height: barH, rx: 4,
          fill: baseColor, "fill-opacity": "0.82",
        }));
      }

      // Co-Dev Overlap leading highlight cap when overlap_pts > 0
      const ovPts = Number(node.overlap_pts) || 0;
      if (ovPts > 0) {
        const ovW = Math.min(barW, Math.max(6, ovPts * pxPerPt));
        grp.append(svgEl("rect", {
          x: xStart, y: barY - 2, width: ovW, height: 3, rx: 1.5,
          fill: "#75d7ae",
        }));
      }

      // Inline bar label (`13 pts · ⚡` or `⇄ 3pt overlap`)
      const peers = Number(useActive && !COMPLETED_SET.has(node.status) ? node.active_parallel_peers : node.parallel_peers) || 0;
      const barNotes = [`${ePt - sPt}pt`];
      if (crit) barNotes.push("⚡crit");
      if (ovPts > 0) barNotes.push(`⇄${ovPts}pt`);
      else if (peers > 0 && node.type === "feature") barNotes.push(`∥${peers + 1}`);
      grp.append(svgEl("text", {
        x: xStart + barW + 6, y: yMid + 3.5,
        fill: crit ? "#f6d28b" : "#9aa5b8",
        "font-size": 9, "font-weight": crit ? 750 : 600,
      }, barNotes.join(" · ")));

      const tooltip = svgEl("title", {}, `${node.id}: ${node.name}\nSpan: ${sPt} → ${ePt} pts (${ePt - sPt} pts)\nStatus: ${node.status} (${progPct}%)\nCo-Dev Overlap: ${ovPts} pts · Parallel Peers: ${peers}`);
      grp.append(tooltip);
      barsLayer.append(grp);
    });

    // Draw Predecessor -> Successor Orthogonal SVG Dependency Connector Arrows (US-40.2)
    if (showArrows) {
      rows.forEach(({ node }) => {
        const succG = rowGeom.get(node.id);
        if (!succG) return;
        const blkSet = new Set(node.blocking_predecessor_ids || []);
        (node.predecessor_ids || []).forEach((pid) => {
          const predG = rowGeom.get(pid);
          if (!predG) return;
          const x1 = predG.xEnd;
          const y1 = predG.yMid;
          const x2 = succG.xStart;
          const y2 = succG.yMid;
          const bothCrit = isCrit(predG.node) && isCrit(node);
          const isBlocking = blkSet.has(pid) && !COMPLETED_SET.has(node.status);

          const strokeCol = isBlocking ? "#ef8d93" : (bothCrit ? "#f0b965" : "#75d7ae");
          const markerId = isBlocking ? "url(#gArrBlock)" : (bothCrit ? "url(#gArrCrit)" : "url(#gArrOk)");

          let dPath;
          if (x2 >= x1 + 10) {
            const midX = x1 + Math.min(18, (x2 - x1) / 2);
            dPath = `M ${x1} ${y1} L ${midX} ${y1} L ${midX} ${y2} L ${x2 - 2} ${y2}`;
          } else {
            // Co-development overlap or tight vertical step: route via clean S-jog around bar start!
            const jogR = x1 + 10;
            const jogY = y1 < y2 ? (y1 + y2) / 2 : y1 - 15;
            const jogL = x2 - 12;
            dPath = `M ${x1} ${y1} L ${jogR} ${y1} L ${jogR} ${jogY} L ${jogL} ${jogY} L ${jogL} ${y2} L ${x2 - 2} ${y2}`;
          }

          arrowsLayer.append(svgEl("path", {
            d: dPath,
            fill: "none",
            stroke: strokeCol,
            "stroke-width": bothCrit || isBlocking ? 1.75 : 1.3,
            "stroke-opacity": bothCrit || isBlocking ? "0.92" : "0.62",
            "marker-end": markerId,
          }));
        });
      });
    }

    svg.append(barsLayer, arrowsLayer);
  }

  // -----------------------------------------------------------------------
  // VIEW 3: Interactive SVG Topological Dependency Flow Network (US-39.2)
  // -----------------------------------------------------------------------

  function collectLineageSet(focusId) {
    const up = new Set();
    const down = new Set();
    if (!focusId || !state.byId.has(focusId)) return { up, down };

    const qUp = [...(state.byId.get(focusId).predecessor_ids || [])];
    while (qUp.length) {
      const id = qUp.pop();
      if (!up.has(id) && state.byId.has(id)) {
        up.add(id);
        qUp.push(...(state.byId.get(id).predecessor_ids || []));
      }
    }
    const qDown = [...(state.byId.get(focusId).successor_ids || [])];
    while (qDown.length) {
      const id = qDown.pop();
      if (!down.has(id) && state.byId.has(id)) {
        down.add(id);
        qDown.push(...(state.byId.get(id).successor_ids || []));
      }
    }
    return { up, down };
  }

  function renderTopologicalDagSvg() {
    const svg = el.slDagSvg;
    svg.replaceChildren();

    // Include items participating in dependency edges (or matching active filter)
    const candidates = (state.ledger?.work_items || []).filter((it) => {
      const hasEdge = (it.predecessor_ids && it.predecessor_ids.length > 0) || (it.successor_ids && it.successor_ids.length > 0);
      return hasEdge && itemMatchesSelfFilter(it);
    });

    if (candidates.length === 0) {
      svg.setAttribute("width", "680");
      svg.setAttribute("height", "80");
      svg.setAttribute("viewBox", "0 0 680 80");
      svg.append(svgEl("text", { x: 20, y: 45, fill: "#9ba5b5", "font-size": 12 }, "No connected dependency nodes match the current filters."));
      return;
    }

    const candSet = new Set(candidates.map((c) => c.id));
    const layerMemo = new Map();
    const visiting = new Set();

    function getLayer(wid) {
      if (layerMemo.has(wid)) return layerMemo.get(wid);
      if (visiting.has(wid)) return 0;
      visiting.add(wid);
      const node = state.byId.get(wid);
      let maxPredLayer = -1;
      (node?.predecessor_ids || []).forEach((pid) => {
        if (candSet.has(pid)) {
          maxPredLayer = Math.max(maxPredLayer, getLayer(pid));
        }
      });
      visiting.discard(wid);
      const lyr = maxPredLayer + 1;
      layerMemo.set(wid, lyr);
      return lyr;
    }

    const columns = new Map();
    candidates.forEach((it) => {
      const l = getLayer(it.id);
      if (!columns.has(l)) columns.set(l, []);
      columns.get(l).push(it);
    });

    const sortedLayers = [...columns.keys()].sort((a, b) => a - b);
    sortedLayers.forEach((l) => {
      columns.get(l).sort((a, b) => (a.priority_rank || 9999) - (b.priority_rank || 9999));
    });

    const NODE_W = 196;
    const NODE_H = 54;
    const COL_GAP = 64;
    const ROW_GAP = 16;
    const PAD_X = 24;
    const PAD_Y = 36;

    const maxRows = Math.max(1, ...sortedLayers.map((l) => columns.get(l).length));
    const svgW = PAD_X * 2 + sortedLayers.length * NODE_W + Math.max(0, sortedLayers.length - 1) * COL_GAP;
    const svgH = PAD_Y * 2 + maxRows * NODE_H + Math.max(0, maxRows - 1) * ROW_GAP;

    svg.setAttribute("width", String(svgW));
    svg.setAttribute("height", String(svgH));
    svg.setAttribute("viewBox", `0 0 ${svgW} ${svgH}`);

    const defs = svgEl("defs");
    [
      { id: "dagArrNorm", color: "#5f7096" },
      { id: "dagArrHi", color: "#f0b965" },
      { id: "dagArrBlk", color: "#ef8d93" },
    ].forEach(({ id, color }) => {
      const mk = svgEl("marker", { id, markerWidth: 7, markerHeight: 7, refX: 6, refY: 3.5, orient: "auto" });
      mk.append(svgEl("polygon", { points: "0,0.5 6.5,3.5 0,6.5", fill: color }));
      defs.append(mk);
    });
    svg.append(defs);

    const coords = new Map();
    sortedLayers.forEach((layerIdx, colPos) => {
      const x = PAD_X + colPos * (NODE_W + COL_GAP);
      svg.append(svgEl("text", {
        x, y: 20, fill: "#7d889c", "font-size": 9, "font-weight": 800,
      }, `STAGE ${colPos + 1}`));
      columns.get(layerIdx).forEach((it, rowPos) => {
        const y = PAD_Y + rowPos * (NODE_H + ROW_GAP);
        coords.set(it.id, { x, y, it });
      });
    });

    const focusId = state.dagFocusId && candSet.has(state.dagFocusId) ? state.dagFocusId : null;
    const { up, down } = collectLineageSet(focusId);
    el.slDagInspectBtn.hidden = !focusId;
    el.slDagClearFocusBtn.hidden = !focusId;
    el.slDagFocusLabel.textContent = focusId
      ? `Tracing ${focusId} (${up.size} upstream · ${down.size} downstream)`
      : "Click any node to trace prerequisite & unblocked lineage";

    const edgesGroup = svgEl("g");
    const nodesGroup = svgEl("g");

    // Draw curved Bézier dependency threads
    candidates.forEach((succ) => {
      const dst = coords.get(succ.id);
      if (!dst) return;
      const blkSet = new Set(succ.blocking_predecessor_ids || []);
      (succ.predecessor_ids || []).forEach((pid) => {
        const src = coords.get(pid);
        if (!src) return;
        const x1 = src.x + NODE_W;
        const y1 = src.y + NODE_H / 2;
        const x2 = dst.x;
        const y2 = dst.y + NODE_H / 2;
        const c1x = x1 + (x2 - x1) * 0.48;
        const c2x = x2 - (x2 - x1) * 0.48;

        const isTraced = focusId && (
          (pid === focusId && down.has(succ.id)) ||
          (succ.id === focusId && up.has(pid)) ||
          (up.has(pid) && up.has(succ.id)) ||
          (down.has(pid) && down.has(succ.id))
        );
        const isBlk = blkSet.has(pid) && !COMPLETED_SET.has(succ.status);
        const faded = Boolean(focusId && !isTraced);

        edgesGroup.append(svgEl("path", {
          d: `M ${x1} ${y1} C ${c1x} ${y1}, ${c2x} ${y2}, ${x2 - 2} ${y2}`,
          fill: "none",
          stroke: isTraced ? "#f0b965" : (isBlk ? "#ef8d93" : "#5f7096"),
          "stroke-width": isTraced ? 2.3 : 1.4,
          "stroke-opacity": faded ? "0.18" : "0.86",
          "marker-end": isTraced ? "url(#dagArrHi)" : (isBlk ? "url(#dagArrBlk)" : "url(#dagArrNorm)"),
        }));
      });
    });

    // Draw interactive node cards
    coords.forEach(({ x, y, it }) => {
      const inTrace = !focusId || it.id === focusId || up.has(it.id) || down.has(it.id);
      const done = COMPLETED_SET.has(it.status);
      const stroke = it.id === focusId
        ? "#f0b965"
        : (it.is_blocked ? "#ef8d93" : (done ? "#75d7ae" : "#8b9cff"));

      const g = svgEl("g", { class: "sl-dag-node", opacity: inTrace ? "1" : "0.28" });
      g.addEventListener("click", () => {
        state.dagFocusId = state.dagFocusId === it.id ? null : it.id;
        renderTopologicalDagSvg();
      });
      g.addEventListener("dblclick", () => openInspector(it.id));

      g.append(svgEl("rect", {
        class: "sl-dag-node-rect",
        x, y, width: NODE_W, height: NODE_H, rx: 9,
        fill: "#171d29", stroke, "stroke-width": it.id === focusId ? 2.4 : 1.3,
      }));
      const titleClip = it.name.length > 25 ? `${it.name.slice(0, 24)}…` : it.name;
      g.append(svgEl("text", { x: x + 10, y: y + 18, fill: "#eef2fc", "font-size": 10, "font-weight": 800 }, `${it.id} · ${it.milestone}`));
      g.append(svgEl("text", { x: x + NODE_W - 10, y: y + 18, fill: "#a9b6cc", "font-size": 9, "text-anchor": "end" }, `${it.rolled_up_points || it.points}pt`));
      g.append(svgEl("text", { x: x + 10, y: y + 34, fill: "#c7d0e2", "font-size": 9.5 }, titleClip));
      g.append(svgEl("text", { x: x + 10, y: y + 47, fill: done ? "#75d7ae" : (it.is_blocked ? "#ef8d93" : "#9aa5b8"), "font-size": 8.5, "font-weight": 700 }, `${it.status} · pts ${it.start_pt}→${it.end_pt}`));
      nodesGroup.append(g);
    });

    svg.append(edgesGroup, nodesGroup);
  }

  async function runAutomatedGates(prId = null) {
    try {
      const rep = await api("/api/tracker/verify", {
        method: "POST",
        body: prId ? { pr_id: prId } : {},
      });
      await loadAll();
      const summary = Object.entries(rep.checks || {})
        .map(([k, ok]) => `${ok ? "✓" : "✕"} ${k}`)
        .join(" · ");
      showToast(`${rep.ok ? "All 5 gates PASSED" : "Gate failure"}: ${summary}`);
    } catch (err) {
      showToast(err.message);
    }
  }

  // -----------------------------------------------------------------------
  // VIEW 1: Azure DevOps Graphical Hierarchical Backlog Tree Grid (US-38.1)
  // -----------------------------------------------------------------------

  function renderTreeView() {
    el.slTreeRows.replaceChildren();
    const items = state.ledger.work_items || [];

    // Keep any node that matches filter OR has a descendant matching filter
    const visibleMemo = new Map();
    function hasMatchingSubtree(wid) {
      if (visibleMemo.has(wid)) return visibleMemo.get(wid);
      const node = state.byId.get(wid);
      if (!node) return false;
      let ok = itemMatchesSelfFilter(node);
      for (const cid of node.child_ids || []) {
        if (hasMatchingSubtree(cid)) ok = true;
      }
      visibleMemo.set(wid, ok);
      return ok;
    }

    const roots = items
      .filter((it) => !it.parent_id || !state.byId.has(it.parent_id))
      .sort((a, b) => (a.priority_rank || 9999) - (b.priority_rank || 9999));

    const flattened = [];
    function walk(node, depth) {
      if (!hasMatchingSubtree(node.id)) return;
      flattened.push({ node, depth });
      if (state.collapsedIds.has(node.id)) return;
      const kids = (node.child_ids || [])
        .map((cid) => state.byId.get(cid))
        .filter(Boolean)
        .sort((a, b) => (a.priority_rank || 9999) - (b.priority_rank || 9999));
      kids.forEach((child) => walk(child, Math.min(depth + 1, 3)));
    }
    roots.forEach((r) => walk(r, 0));

    if (flattened.length === 0) {
      const emp = document.createElement("div");
      emp.className = "tag-list-empty";
      emp.textContent = "No work items match your filters.";
      el.slTreeRows.append(emp);
      return;
    }

    flattened.forEach(({ node, depth }) => {
      const row = document.createElement("div");
      row.className = `sl-tree-row${(node.type === "feature" || node.type === "epic") ? " is-feature-row" : ""}${node.is_blocked ? " is-blocked-row" : ""}`;
      row.setAttribute("role", "row");

      // Col 1: Indented Hierarchy Tree + Twisty + ID + Name
      const mainCell = document.createElement("div");
      mainCell.className = `sl-tree-cell-main sl-depth-${depth}`;

      const hasKids = (node.child_ids || []).some((cid) => hasMatchingSubtree(cid));
      if (hasKids) {
        const twisty = document.createElement("button");
        twisty.type = "button";
        twisty.className = "sl-twisty-btn";
        const collapsed = state.collapsedIds.has(node.id);
        twisty.textContent = collapsed ? "▸" : "▾";
        twisty.title = collapsed ? "Expand children" : "Collapse children";
        twisty.addEventListener("click", () => {
          if (state.collapsedIds.has(node.id)) state.collapsedIds.delete(node.id);
          else state.collapsedIds.add(node.id);
          renderTreeView();
        });
        mainCell.append(twisty);
      } else {
        const spacer = document.createElement("span");
        spacer.className = "sl-twisty-spacer";
        mainCell.append(spacer);
      }

      const idBtn = document.createElement("button");
      idBtn.type = "button";
      idBtn.className = "sl-id-btn";
      idBtn.textContent = node.id;
      idBtn.addEventListener("click", () => openInspector(node.id));

      const nameBtn = document.createElement("button");
      nameBtn.type = "button";
      nameBtn.className = "sl-name-btn";
      nameBtn.textContent = node.name;
      nameBtn.title = `${node.id}: ${node.name} (${node.area_path || ""})`;
      nameBtn.addEventListener("click", () => openInspector(node.id));

      mainCell.append(idBtn, nameBtn);

      // Col 2: Type Badge
      const typeCell = document.createElement("div");
      const tMeta = TYPE_META[node.type] || TYPE_META.task;
      const tBadge = document.createElement("span");
      tBadge.className = `sl-type-badge sl-type-${node.type}`;
      tBadge.textContent = `${tMeta.icon} ${tMeta.label}`;
      typeCell.append(tBadge);

      // Col 3: Inline Status Dropdown (enforces dependency gate on server!)
      const statusCell = document.createElement("div");
      const stSelect = document.createElement("select");
      stSelect.className = "trk-status-select";
      stSelect.setAttribute("aria-label", `Status for ${node.id}`);
      VALID_STATUSES.forEach((st) => {
        const opt = document.createElement("option");
        opt.value = st;
        opt.textContent = st;
        if (st === node.status) opt.selected = true;
        stSelect.append(opt);
      });
      stSelect.addEventListener("change", async () => {
        try {
          await api("/api/tracker/work-items", {
            method: "POST",
            body: { id: node.id, type: node.type, status: stSelect.value, author: "project_owner" },
          });
          await loadAll();
          showToast(`${node.id} → ${stSelect.value}`);
        } catch (err) {
          stSelect.value = node.status;
          showToast(err.message);
        }
      });
      statusCell.append(stSelect);

      // Col 4: Priority Pill
      const prioCell = document.createElement("div");
      const pPill = document.createElement("span");
      pPill.className = `sl-prio-pill sl-prio-${node.priority || 2}`;
      pPill.textContent = node.priority_label || `P${node.priority || 2}`;
      prioCell.append(pPill);

      // Col 5: Story Points (Own or Rolled-up)
      const ptsCell = document.createElement("div");
      ptsCell.className = "sl-points-cell";
      if (node.child_ids && node.child_ids.length > 0) {
        ptsCell.textContent = `${node.completed_points}/${node.rolled_up_points} `;
        const sub = document.createElement("span");
        sub.className = "sl-points-sub";
        sub.textContent = node.tokens_per_point > 0 ? `pts · ${node.tokens_per_point}/pt` : "pts";
        ptsCell.append(sub);
      } else {
        ptsCell.textContent = node.tokens_per_point > 0 ? `${node.points || 0} pts (${node.tokens_per_point}/pt)` : `${node.points || 0} pts`;
      }

      // Col 5B: Tokens Burned vs. Allocated Token Budget (Feature F-44)
      const tokCell = document.createElement("div");
      tokCell.className = "sl-prog-cell";
      const tBurnPct = Number(node.token_burn_pct) || 0;
      const tBarColor = node.is_over_token_budget ? "#ef8d93" : (tBurnPct >= 85 ? "#f0b965" : "#75d7ae");
      tokCell.append(createProgressSvg(Math.min(100, tBurnPct), tBarColor));
      const tLbl = document.createElement("span");
      tLbl.className = "sl-prog-label";
      tLbl.textContent = `${formatTokens(node.rolled_up_tokens_spent)}/${formatTokens(node.rolled_up_token_budget)} (${tBurnPct}%)`;
      tLbl.title = `Tokens Spent: ${(node.rolled_up_tokens_spent || 0).toLocaleString()} / Budget: ${(node.rolled_up_token_budget || 0).toLocaleString()} (${node.tokens_per_point || 0} tok/pt)`;
      tokCell.append(tLbl);

      // Col 6: Pure-SVG Rollup Progress Bar
      const progCell = document.createElement("div");
      progCell.className = "sl-prog-cell";
      const fillCol = node.is_blocked ? "#ef8d93" : "#8b9cff";
      progCell.append(createProgressSvg(node.progress_pct || 0, fillCol));
      const pLbl = document.createElement("span");
      pLbl.className = "sl-prog-label";
      pLbl.textContent = `${node.progress_pct || 0}%`;
      progCell.append(pLbl);

      // Col 7: Predecessor / Blocker Dependency Chips (US-39.1)
      const depCell = document.createElement("div");
      depCell.className = "sl-dep-cell";
      const preds = node.predecessor_ids || [];
      const blockingSet = new Set(node.blocking_predecessor_ids || []);
      if (preds.length === 0 && (!node.successor_ids || node.successor_ids.length === 0)) {
        const dash = document.createElement("span");
        dash.className = "sl-points-sub";
        dash.textContent = "—";
        depCell.append(dash);
      } else {
        preds.slice(0, 3).forEach((pid) => {
          const isBlk = blockingSet.has(pid);
          const chip = document.createElement("button");
          chip.type = "button";
          chip.className = `sl-dep-chip${isBlk ? " is-blocker" : ""}`;
          chip.textContent = `${isBlk ? "🔒" : "⛓"} ${pid}`;
          chip.title = isBlk
            ? `Blocked by unfinished prerequisite ${pid} (click to inspect)`
            : `Depends on completed ${pid} (click to inspect)`;
          chip.addEventListener("click", () => openInspector(pid));
          depCell.append(chip);
        });
        if (preds.length > 3) {
          const more = document.createElement("span");
          more.className = "sl-points-sub";
          more.textContent = `+${preds.length - 3}`;
          depCell.append(more);
        }
        if (node.successor_ids && node.successor_ids.length > 0 && preds.length === 0) {
          const unb = document.createElement("span");
          unb.className = "sl-points-sub";
          unb.textContent = `→ unblocks ${node.successor_ids.length}`;
          depCell.append(unb);
        }
      }

      // Col 8: Milestone & Computed Point-Progression Span (F-42)
      const msCell = document.createElement("div");
      msCell.className = "sl-ms-target-cell";
      const msSpan = document.createElement("strong");
      msSpan.textContent = node.milestone || "—";
      const dtSpan = document.createElement("span");
      const sPt = COMPLETED_SET.has(node.status) ? node.start_pt : node.active_start_pt;
      const ePt = COMPLETED_SET.has(node.status) ? node.end_pt : node.active_end_pt;
      dtSpan.textContent = `pts ${sPt} → ${ePt}${node.overlap_pts > 0 ? ` (⇄${node.overlap_pts})` : ""}`;
      msCell.append(msSpan, dtSpan);

      // Col 9: Quick Actions (+ Child & Inspect)
      const actCell = document.createElement("div");
      actCell.className = "sl-row-actions";
      if (tMeta.childType) {
        const addKidBtn = document.createElement("button");
        addKidBtn.type = "button";
        addKidBtn.className = "mini-button";
        addKidBtn.textContent = "＋";
        addKidBtn.title = `Add child ${TYPE_META[tMeta.childType].label} under ${node.id}`;
        addKidBtn.addEventListener("click", () => openNewItemDrawer({
          parentId: node.id,
          itemType: tMeta.childType,
          milestone: node.milestone,
          areaPath: node.area_path,
        }));
        actCell.append(addKidBtn);
      }
      const openBtn = document.createElement("button");
      openBtn.type = "button";
      openBtn.className = "mini-button";
      openBtn.textContent = "Edit";
      openBtn.addEventListener("click", () => openInspector(node.id));
      actCell.append(openBtn);

      row.append(mainCell, typeCell, statusCell, prioCell, ptsCell, tokCell, progCell, depCell, msCell, actCell);
      el.slTreeRows.append(row);
    });
  }

  // -----------------------------------------------------------------------
  // VIEW 2: Graphical Kanban Hierarchy Board (US-38.2)
  // -----------------------------------------------------------------------

  function renderBoardView() {
    el.slBoardView.replaceChildren();
    const columns = [
      { title: "Planned & Groomed", statuses: new Set(["PLANNED", "GROOMED"]) },
      { title: "Ready", statuses: new Set(["READY"]) },
      { title: "In Progress / Blocked", statuses: new Set(["IN_PROGRESS", "BLOCKED", "FLAGGED_FOR_REVIEW"]) },
      { title: "In Review", statuses: new Set(["IN_REVIEW"]) },
      { title: "Completed & Resolved", statuses: new Set(["COMPLETED", "RESOLVED"]) },
    ];

    const matching = (state.ledger.work_items || [])
      .filter((it) => itemMatchesSelfFilter(it))
      .sort((a, b) => (a.priority || 2) - (b.priority || 2) || (a.priority_rank || 9999) - (b.priority_rank || 9999));

    columns.forEach((col) => {
      const colItems = matching.filter((it) => col.statuses.has(it.status));
      const colPts = colItems.reduce((a, i) => a + (Number(i.points) || 0), 0);

      const colEl = document.createElement("section");
      colEl.className = "sl-board-col panel";

      const head = document.createElement("div");
      head.className = "sl-board-col-head";
      const title = document.createElement("span");
      title.className = "sl-board-col-title";
      title.textContent = col.title;
      const badge = document.createElement("span");
      badge.className = "rename-status-pill";
      badge.textContent = `${colItems.length} · ${colPts} pts`;
      head.append(title, badge);
      colEl.append(head);

      const stack = document.createElement("div");
      stack.className = "sl-board-cards";

      colItems.slice(0, 60).forEach((it) => {
        const card = document.createElement("article");
        card.className = `sl-board-card card-${it.type}`;
        card.addEventListener("click", () => openInspector(it.id));

        if (it.parent_id && state.byId.has(it.parent_id)) {
          const pObj = state.byId.get(it.parent_id);
          const crumb = document.createElement("div");
          crumb.className = "sl-card-crumb";
          crumb.textContent = `${pObj.id} ▸ ${pObj.name}`;
          card.append(crumb);
        }

        const top = document.createElement("div");
        top.className = "sl-card-top";
        const tMeta = TYPE_META[it.type] || TYPE_META.task;
        const code = document.createElement("span");
        code.className = "trk-id-code";
        code.textContent = `${tMeta.icon} ${it.id}`;
        const pPill = document.createElement("span");
        pPill.className = `sl-prio-pill sl-prio-${it.priority || 2}`;
        pPill.textContent = `P${it.priority || 2}`;
        top.append(code, pPill);

        const nm = document.createElement("div");
        nm.className = "sl-card-title";
        nm.textContent = it.name;

        const foot = document.createElement("div");
        foot.className = "sl-card-foot";
        const fLeft = document.createElement("span");
        fLeft.textContent = `${it.milestone} · ${it.rolled_up_points || it.points || 0} pts`;
        const fRight = document.createElement("span");
        fRight.textContent = it.is_blocked
          ? `🔒 Blocked (${(it.blocking_predecessor_ids || []).join(",")})`
          : (it.assignee || "Quix");
        foot.append(fLeft, fRight);

        card.append(top, nm, foot);
        stack.append(card);
      });

      colEl.append(stack);
      el.slBoardView.append(colEl);
    });
  }

  // -----------------------------------------------------------------------
  // VIEW 3: Dependencies Explorer & Schedule Windows (US-39.1)
  // -----------------------------------------------------------------------

  function renderDependenciesView() {
    renderTopologicalDagSvg();
    el.slDepsList.replaceChildren();
    const edges = [];
    (state.ledger.work_items || []).forEach((succ) => {
      if (!itemMatchesSelfFilter(succ)) return;
      (succ.predecessor_ids || []).forEach((pid) => {
        const pred = state.byId.get(pid);
        if (pred) edges.push({ pred, succ, blocking: !COMPLETED_SET.has(pred.status) && !COMPLETED_SET.has(succ.status) });
      });
    });

    if (edges.length === 0) {
      const emp = document.createElement("div");
      emp.className = "tag-list-empty";
      emp.textContent = "No dependency links match the active filters.";
      el.slDepsList.append(emp);
      return;
    }

    edges.forEach(({ pred, succ, blocking }) => {
      const row = document.createElement("div");
      row.className = "sl-dep-edge-row";

      const pBtn = document.createElement("button");
      pBtn.type = "button";
      pBtn.className = "sl-name-btn";
      pBtn.textContent = `[${pred.id}] ${pred.name} (${pred.milestone} · ${pred.status})`;
      pBtn.addEventListener("click", () => openInspector(pred.id));

      const arr = document.createElement("span");
      arr.className = "sl-dep-arrow";
      arr.textContent = "── must finish before ──▶";

      const sBtn = document.createElement("button");
      sBtn.type = "button";
      sBtn.className = "sl-name-btn";
      sBtn.textContent = `[${succ.id}] ${succ.name} (${succ.milestone} · ${succ.start_date} → ${succ.target_date})`;
      sBtn.addEventListener("click", () => openInspector(succ.id));

      const gate = document.createElement("span");
      gate.className = `rename-status-pill ${blocking ? "is-invalid" : "is-synced"}`;
      gate.textContent = blocking ? "🔒 Gate Active (Blocking)" : "✓ Prerequisite Satisfied";

      row.append(pBtn, arr, sBtn, gate);
      el.slDepsList.append(row);
    });
  }

  // -----------------------------------------------------------------------
  // VIEW 3B: Token Burn vs. Point Budget Analytics & Efficiency Summaries (F-44)
  // -----------------------------------------------------------------------

  function renderTokenAnalyticsView() {
    const tSum = state.ledger?.token_summary || {};
    const ov = tSum.overall || {};
    el.slTokAvgRateBadge.textContent = `Avg: ${(ov.avg_tokens_per_point || 0).toLocaleString()} tok/pt`;
    el.slTokRemainingBadge.textContent = `Remaining: ${(ov.remaining_budget || 0).toLocaleString()} tokens`;
    el.slTokProjectedBadge.textContent = `Projected Rem. Burn: ${(ov.projected_remaining_tokens || 0).toLocaleString()} tokens`;
    const overCnt = Number(ov.over_budget_items) || 0;
    el.slTokOverBudgetBadge.className = `rename-status-pill ${overCnt > 0 ? "is-invalid" : "is-synced"}`;
    el.slTokOverBudgetBadge.textContent = overCnt > 0 ? `⚠ ${overCnt} over budget` : "✓ All items within budget";

    // 0. Per-Type Point Cost Breakdown (Feature F-45)
    el.slTypeCostGrid.replaceChildren();
    (tSum.by_type || []).forEach((tr) => {
      const box = document.createElement("div");
      box.className = "sl-type-cost-card";
      const top = document.createElement("div");
      top.className = "sl-tok-row-top";
      const lbl = document.createElement("span");
      lbl.className = "eyebrow";
      lbl.textContent = `${tr.label} (${tr.count})`;
      const deltaBadge = document.createElement("span");
      const overTarget = tr.tokens_per_point > 1250;
      deltaBadge.className = `rename-status-pill ${tr.tokens_per_point === 0 ? "" : (overTarget ? "is-invalid" : "is-synced")}`;
      deltaBadge.textContent = tr.tokens_per_point > 0
        ? `${tr.cost_delta_per_point <= 0 ? "" : "+"}${tr.cost_delta_per_point.toLocaleString()} tok/pt`
        : "Unstarted";
      top.append(lbl, deltaBadge);

      const val = document.createElement("div");
      val.className = "sl-type-cost-val";
      val.textContent = `${tr.tokens_per_point.toLocaleString()} tok/pt`;

      const sub = document.createElement("div");
      sub.className = "sl-prog-label";
      sub.textContent = `${formatTokens(tr.tokens_spent)} tok across ${tr.points_done}/${tr.points_total} pts`;

      box.append(top, val, sub, createProgressSvg(Math.min(100, Math.round((tr.tokens_per_point / 1250) * 100)), overTarget ? "#ef8d93" : "#75d7ae"));
      el.slTypeCostGrid.append(box);
    });

    // 1. Milestone Burn vs Point Completion Table
    el.slMilestoneTokenTable.replaceChildren();
    (tSum.by_milestone || []).forEach((ms) => {
      const row = document.createElement("div");
      const over = ms.token_budget > 0 && ms.tokens_spent > ms.token_budget;
      row.className = `sl-tok-row is-clickable${over ? " is-over-budget" : ""}`;
      row.addEventListener("click", () => {
        el.slFilterMilestone.value = ms.id;
        renderMilestonesStrip();
        switchView("tree");
      });

      const top = document.createElement("div");
      top.className = "sl-tok-row-top";
      const title = document.createElement("span");
      title.className = "sl-tok-row-title";
      title.textContent = `${ms.id} (${ms.version}) · ${ms.title}`;
      const badge = document.createElement("span");
      badge.className = `rename-status-pill ${over ? "is-invalid" : (ms.status === "COMPLETED" ? "is-synced" : "is-pending")}`;
      badge.textContent = `${ms.burn_pct}% burn`;
      top.append(title, badge);

      const metrics = document.createElement("div");
      metrics.className = "sl-tok-row-metrics";
      const mLeft = document.createElement("span");
      mLeft.textContent = `🔥 ${ms.tokens_spent.toLocaleString()} / ${ms.token_budget.toLocaleString()} tok`;
      const mRight = document.createElement("span");
      mRight.textContent = `Points: ${ms.points_done}/${ms.points_total} (${ms.points_pct}%) · ${ms.tokens_per_point.toLocaleString()} tok/pt`;
      metrics.append(mLeft, mRight);

      const bars = document.createElement("div");
      bars.className = "sl-tok-bars";

      const bPts = document.createElement("div");
      bPts.className = "sl-tok-bar-item";
      bPts.append(document.createTextNode(`Points Done (${ms.points_pct}%)`), createProgressSvg(ms.points_pct, "#8b9cff"));

      const bTok = document.createElement("div");
      bTok.className = "sl-tok-bar-item";
      bTok.append(
        document.createTextNode(`Token Burn (${ms.burn_pct}%)`),
        createProgressSvg(Math.min(100, ms.burn_pct), over ? "#ef8d93" : "#f0b965"),
      );

      bars.append(bPts, bTok);
      row.append(top, metrics, bars);
      el.slMilestoneTokenTable.append(row);
    });

    // 2. Feature Burn vs Point Budget Table
    el.slFeatureTokenTable.replaceChildren();
    (tSum.by_feature || []).forEach((feat) => {
      const row = document.createElement("div");
      row.className = `sl-tok-row is-clickable${feat.is_over_token_budget ? " is-over-budget" : ""}`;
      row.addEventListener("click", () => openInspector(feat.id));

      const top = document.createElement("div");
      top.className = "sl-tok-row-top";
      const title = document.createElement("span");
      title.className = "sl-tok-row-title";
      title.textContent = `${feat.id} [${feat.milestone}] · ${feat.name}`;
      const badge = document.createElement("span");
      badge.className = `rename-status-pill ${feat.is_over_token_budget ? "is-invalid" : (feat.burn_pct > 0 ? "is-synced" : "")}`;
      badge.textContent = `${feat.burn_pct}% (${feat.points} pts)`;
      top.append(title, badge);

      const metrics = document.createElement("div");
      metrics.className = "sl-tok-row-metrics";
      const mLeft = document.createElement("span");
      mLeft.textContent = `🔥 ${feat.tokens_spent.toLocaleString()} / ${feat.token_budget.toLocaleString()} tok`;
      const mRight = document.createElement("span");
      mRight.textContent = `${feat.tokens_per_point.toLocaleString()} tok/pt · Var: ${feat.token_variance >= 0 ? "+" : ""}${feat.token_variance.toLocaleString()}`;
      metrics.append(mLeft, mRight);

      row.append(top, metrics, createProgressSvg(Math.min(100, feat.burn_pct), feat.is_over_token_budget ? "#ef8d93" : "#f0b965"));
      el.slFeatureTokenTable.append(row);
    });
  }

  // -----------------------------------------------------------------------
  // VIEW 4: Pull Request Mockup Studio (US-41.1 & CS-10)
  // -----------------------------------------------------------------------

  function renderPrMockupsView() {
    el.slPrsList.replaceChildren();
    const prs = [...(state.ledger.pull_requests || [])].reverse();
    if (prs.length === 0) {
      const emp = document.createElement("div");
      emp.className = "tag-list-empty panel";
      emp.textContent = "No Pull Requests recorded yet.";
      el.slPrsList.append(emp);
      return;
    }

    prs.forEach((pr) => {
      const card = document.createElement("article");
      card.className = "sl-pr-card panel";

      const head = document.createElement("div");
      head.className = "trk-card-head";
      const left = document.createElement("div");
      left.className = "trk-head-left";
      const idEl = document.createElement("span");
      idEl.className = "trk-id-code";
      idEl.textContent = pr.id;
      const stEl = document.createElement("span");
      stEl.className = `rename-status-pill ${pr.status === "merged" ? "is-synced" : "is-pending"}`;
      stEl.textContent = pr.status.toUpperCase();
      const brEl = document.createElement("span");
      brEl.className = "tag-badge-prio";
      brEl.textContent = `⑂ ${pr.source_branch} → ${pr.target_branch}`;
      const titleEl = document.createElement("span");
      titleEl.className = "trk-title";
      titleEl.textContent = pr.title;
      left.append(idEl, stEl, brEl, titleEl);

      const actions = document.createElement("div");
      actions.className = "rename-row-actions";
      const gateBtn = document.createElement("button");
      gateBtn.type = "button";
      gateBtn.className = "mini-button";
      gateBtn.textContent = "✓ Verify Gates";
      gateBtn.addEventListener("click", () => runAutomatedGates(pr.id));
      actions.append(gateBtn);
      if (pr.status !== "merged" && pr.status !== "closed") {
        const appBtn = document.createElement("button");
        appBtn.type = "button";
        appBtn.className = "mini-button";
        appBtn.textContent = "✓ Approve";
        appBtn.addEventListener("click", async () => {
          try {
            await api("/api/tracker/pull-requests/review", {
              method: "POST",
              body: { pr_id: pr.id, reviewer: "project_owner", decision: "approved", comment: "Approved in silkloom PR Mockup Studio." },
            });
            await loadAll();
            showToast(`Approved ${pr.id}`);
          } catch (err) { showToast(err.message); }
        });
        const mrgBtn = document.createElement("button");
        mrgBtn.type = "button";
        mrgBtn.className = "button button-primary";
        mrgBtn.textContent = "⑂ Complete & Merge PR";
        mrgBtn.addEventListener("click", async () => {
          try {
            await api("/api/tracker/pull-requests/merge", {
              method: "POST",
              body: { pr_id: pr.id, merged_by: "Quix" },
            });
            await loadAll();
            showToast(`Merged ${pr.id} into ${pr.target_branch}`);
          } catch (err) { showToast(err.message); }
        });
        actions.append(appBtn, mrgBtn);
      }
      head.append(left, actions);
      card.append(head);

      if (pr.summary) {
        const sumEl = document.createElement("div");
        sumEl.className = "trk-desc";
        sumEl.textContent = pr.summary;
        card.append(sumEl);
      }

      if (Array.isArray(pr.highlights) && pr.highlights.length > 0) {
        const ul = document.createElement("ul");
        ul.className = "sl-pr-highlights";
        pr.highlights.forEach((hl) => {
          const li = document.createElement("li");
          li.textContent = hl;
          ul.append(li);
        });
        card.append(ul);
      }

      // Linked Work Items with Status & Points
      if (Array.isArray(pr.work_item_ids) && pr.work_item_ids.length > 0) {
        const wiRow = document.createElement("div");
        wiRow.className = "sl-pr-workitems";
        pr.work_item_ids.forEach((wid) => {
          const wObj = state.byId.get(wid);
          const btn = document.createElement("button");
          btn.type = "button";
          btn.className = "sl-dep-chip";
          btn.textContent = wObj
            ? `${wid} · ${wObj.status} (${wObj.rolled_up_points || wObj.points || 0}pts)`
            : wid;
          if (wObj) btn.addEventListener("click", () => openInspector(wid));
          wiRow.append(btn);
        });
        card.append(wiRow);
      }

      // Verification Checks & Diff Stats
      const checksRow = document.createElement("div");
      checksRow.className = "card-context-strip";
      if (pr.token_stats && (pr.token_stats.tokens_spent > 0 || pr.token_stats.token_budget > 0)) {
        const ts = pr.token_stats;
        const tokPill = document.createElement("span");
        tokPill.className = `rename-status-pill ${ts.burn_pct > 100 ? "is-invalid" : "is-pending"}`;
        tokPill.textContent = `🔥 Tokens: ${formatTokens(ts.tokens_spent)} / ${formatTokens(ts.token_budget)} (${ts.burn_pct}% · ${ts.tokens_per_point.toLocaleString()} tok/pt)`;
        checksRow.append(tokPill);
      }
      if (pr.diff_stats && pr.diff_stats.total_files > 0) {
        const ds = pr.diff_stats;
        const diffPill = document.createElement("span");
        diffPill.className = "rename-status-pill";
        diffPill.textContent = `Files: ${ds.total_files} (+${ds.added} ~${ds.modified} -${ds.deleted})`;
        checksRow.append(diffPill);
      }
      Object.entries(pr.verification_checks || {}).forEach(([k, ok]) => {
        const cp = document.createElement("span");
        cp.className = `rename-status-pill ${ok ? "is-synced" : "is-invalid"}`;
        cp.textContent = `${ok ? "✓" : "✕"} ${k}`;
        checksRow.append(cp);
      });
      card.append(checksRow);

      if (Array.isArray(pr.files_changed) && pr.files_changed.length > 0) {
        const det = document.createElement("details");
        det.className = "trk-manifest-details";
        const sm = document.createElement("summary");
        sm.textContent = `Changed Files Manifest (${pr.files_changed.length} files)`;
        det.append(sm);
        const fl = document.createElement("div");
        fl.className = "trk-file-list";
        pr.files_changed.forEach((fc) => {
          const line = document.createElement("div");
          const lnTxt = fc.lines !== null && fc.lines !== undefined ? ` (${fc.lines} lines)` : "";
          line.textContent = `[${fc.action.toUpperCase()}] ${fc.path}${lnTxt}`;
          fl.append(line);
        });
        det.append(fl);
        card.append(det);
      }

      const meta = document.createElement("div");
      meta.className = "trk-meta-line";
      const revs = (pr.reviews || []).map((r) => `${r.reviewer}: ${r.decision}`).join(", ") || "pending";
      meta.textContent = [
        `Author: ${pr.author}`,
        pr.change_request_id ? `Change Request: ${pr.change_request_id}` : "",
        `Reviews: ${revs}`,
        pr.merged_at ? `Merged: ${pr.merged_at} (${pr.merge_commit_id || ""})` : `Created: ${pr.created_at}`,
      ].filter(Boolean).join(" · ");
      card.append(meta);

      el.slPrsList.append(card);
    });
  }

  // -----------------------------------------------------------------------
  // VIEW 5: Governance — Coding Standards, Change Requests & Commits
  // -----------------------------------------------------------------------

  function renderGovernanceView() {
    el.slStandardsList.replaceChildren();
    (state.ledger.project?.coding_standards || []).forEach((cs) => {
      const row = document.createElement("div");
      row.className = "trk-card";
      const h = document.createElement("div");
      h.className = "trk-head-left";
      const c = document.createElement("span");
      c.className = "trk-id-code";
      c.textContent = cs.id;
      const t = document.createElement("span");
      t.className = "trk-title";
      t.textContent = cs.title;
      h.append(c, t);
      const d = document.createElement("div");
      d.className = "trk-desc";
      d.textContent = cs.rule;
      row.append(h, d);
      el.slStandardsList.append(row);
    });

    el.slCrsList.replaceChildren();
    [...(state.ledger.change_requests || [])].reverse().forEach((cr) => {
      const row = document.createElement("div");
      row.className = "trk-card";
      const h = document.createElement("div");
      h.className = "trk-head-left";
      const c = document.createElement("span");
      c.className = "trk-id-code";
      c.textContent = cr.id;
      const st = document.createElement("span");
      st.className = `rename-status-pill ${cr.status === "implemented" ? "is-synced" : "is-pending"}`;
      st.textContent = `${cr.status.toUpperCase()} · RISK:${cr.risk_level.toUpperCase()}`;
      const t = document.createElement("span");
      t.className = "trk-title";
      t.textContent = cr.title;
      h.append(c, st, t);
      const d = document.createElement("div");
      d.className = "trk-desc";
      d.textContent = `${cr.rationale} — Impact: ${cr.impact_summary || "—"}`;
      row.append(h, d);
      el.slCrsList.append(row);
    });

    el.slCommitsList.replaceChildren();
    [...(state.ledger.commits || [])].reverse().forEach((cm) => {
      const row = document.createElement("div");
      row.className = "trk-card";
      const h = document.createElement("div");
      h.className = "trk-head-left";
      const c = document.createElement("span");
      c.className = "trk-id-code";
      c.textContent = cm.id;
      const br = document.createElement("span");
      br.className = "tag-badge-prio";
      br.textContent = `⑂ ${cm.branch}`;
      const t = document.createElement("span");
      t.className = "trk-title";
      t.textContent = cm.message;
      h.append(c, br, t);
      const m = document.createElement("div");
      m.className = "trk-meta-line";
      m.textContent = `${cm.author} · ${cm.timestamp} · ${cm.files_changed_count} file(s) · tree ${(cm.tree_hash || "").slice(0, 12)}…`;
      row.append(h, m);
      el.slCommitsList.append(row);
    });
  }

  // -----------------------------------------------------------------------
  // Slide-Over Work Item Inspector & Editor Drawer (US-37.2)
  // -----------------------------------------------------------------------

  function openNewItemDrawer({
    parentId = "",
    itemType = "feature",
    milestone = "SL-M2",
    areaPath = "anansi\\Silkloom",
  } = {}) {
    state.isCreatingNew = true;
    state.editingItemId = null;
    el.slDrawerEyebrow.textContent = "CREATE WORK ITEM";
    el.slDrawerHeading.textContent = parentId ? `New Child under ${parentId}` : "New Work Item";
    el.slFieldId.disabled = false;
    el.slFieldId.value = "";
    el.slFieldType.value = itemType;
    el.slFieldParent.value = parentId;
    el.slFieldName.value = "";
    el.slFieldStatus.value = "GROOMED";
    el.slFieldPriority.value = "2";
    el.slFieldPoints.value = itemType === "feature" ? "8" : (itemType === "user_story" ? "5" : "2");
    el.slFieldMilestone.value = milestone || el.slFilterMilestone.value || "SL-M2";
    el.slFieldArea.value = areaPath || "anansi\\Silkloom";
    el.slFieldAssignee.value = "Quix";
    el.slFieldOverlapPts.value = "0";
    el.slFieldPointSpan.value = "Auto on save";
    el.slFieldTokenBudget.value = itemType === "feature" ? "10000" : (itemType === "user_story" ? "6250" : "2500");
    el.slFieldTokensSpent.value = "0";
    el.slFieldTokenEfficiency.value = "0% · 0 tok/pt";
    el.slFieldTokenVariance.value = "Auto on save";
    el.slDrawerTokenLogSection.hidden = true;
    el.slFieldPredecessors.value = "";
    el.slDrawerDepLinks.replaceChildren();
    el.slFieldTags.value = "";
    el.slFieldDesc.value = "";
    el.slFieldCriteria.value = "";
    el.slDrawerError.textContent = "";
    el.slDrawerAddChildBtn.hidden = true;
    el.slDrawerCommentsSection.hidden = true;
    el.slDrawerBackdrop.hidden = false;
    el.slFieldName.focus();
  }

  function openInspector(itemId) {
    const it = state.byId.get(itemId);
    if (!it) return;
    state.isCreatingNew = false;
    state.editingItemId = it.id;

    const tMeta = TYPE_META[it.type] || TYPE_META.task;
    el.slDrawerEyebrow.textContent = `${tMeta.icon} ${tMeta.label.toUpperCase()} · ${it.rolled_up_points || it.points || 0} PTS (${it.progress_pct || 0}%)`;
    el.slDrawerHeading.textContent = `${it.id}: ${it.name}`;
    el.slFieldId.value = it.id;
    el.slFieldId.disabled = true;
    el.slFieldType.value = it.type;
    el.slFieldParent.value = it.parent_id || "";
    el.slFieldName.value = it.name;
    el.slFieldStatus.value = it.status;
    el.slFieldPriority.value = String(it.priority || 2);
    el.slFieldPoints.value = String(it.points ?? 0);
    el.slFieldMilestone.value = it.milestone || "";
    el.slFieldArea.value = it.area_path || "anansi\\Core";
    el.slFieldAssignee.value = it.assignee || "Quix";
    el.slFieldOverlapPts.value = String(it.overlap_pts ?? 0);
    el.slFieldPointSpan.value = `Active: ${it.active_start_pt}→${it.active_end_pt} pt · Full: ${it.start_pt}→${it.end_pt} pt (slack ${it.slack_pts}pt)`;
    el.slFieldTokenBudget.value = String(it.token_budget ?? 0);
    el.slFieldTokensSpent.value = String(it.tokens_spent ?? 0);
    el.slFieldTokenEfficiency.value = `${it.token_burn_pct || 0}% · ${(it.tokens_per_point || 0).toLocaleString()} tok/pt (rollup: ${formatTokens(it.rolled_up_tokens_spent)}/${formatTokens(it.rolled_up_token_budget)})`;
    el.slFieldTokenVariance.value = `${(it.token_variance || 0) >= 0 ? "+" : ""}${(it.token_variance || 0).toLocaleString()} tok`;
    el.slDrawerTokenLogSection.hidden = false;
    el.slFieldPredecessors.value = (it.predecessor_ids || []).join(", ");
    el.slFieldTags.value = (it.tags || []).join(", ");
    el.slFieldDesc.value = it.description || "";
    el.slFieldCriteria.value = it.acceptance_criteria || "";
    el.slDrawerError.textContent = "";

    el.slDrawerDepLinks.replaceChildren();
    const blkSet = new Set(it.blocking_predecessor_ids || []);
    (it.predecessor_ids || []).forEach((pid) => {
      const chip = document.createElement("button");
      chip.type = "button";
      chip.className = `sl-dep-chip${blkSet.has(pid) ? " is-blocker" : ""}`;
      chip.textContent = `${blkSet.has(pid) ? "🔒 Predecessor:" : "✓ Predecessor:"} ${pid}`;
      chip.addEventListener("click", () => openInspector(pid));
      el.slDrawerDepLinks.append(chip);
    });
    (it.successor_ids || []).forEach((sid) => {
      const chip = document.createElement("button");
      chip.type = "button";
      chip.className = "sl-dep-chip";
      chip.textContent = `→ Unblocks: ${sid}`;
      chip.addEventListener("click", () => openInspector(sid));
      el.slDrawerDepLinks.append(chip);
    });

    el.slDrawerAddChildBtn.hidden = !tMeta.childType;
    el.slDrawerCommentsSection.hidden = false;
    el.slDrawerCommentsList.replaceChildren();
    const cmts = it.comments || [];
    if (cmts.length === 0) {
      const emp = document.createElement("div");
      emp.className = "trk-meta-line";
      emp.textContent = "No comments yet.";
      el.slDrawerCommentsList.append(emp);
    } else {
      cmts.forEach((c) => {
        const row = document.createElement("div");
        row.className = "trk-comment-row";
        const a = document.createElement("span");
        a.className = "trk-comment-author";
        a.textContent = c.author;
        const tm = document.createElement("span");
        tm.className = "trk-comment-time";
        tm.textContent = `[${c.timestamp}]`;
        const b = document.createElement("span");
        b.textContent = c.body;
        row.append(a, tm, b);
        el.slDrawerCommentsList.append(row);
      });
    }

    el.slDrawerBackdrop.hidden = false;
  }

  function closeDrawer() {
    el.slDrawerBackdrop.hidden = true;
    state.editingItemId = null;
    state.isCreatingNew = false;
  }

  async function submitWorkItemForm(ev) {
    ev.preventDefault();
    el.slDrawerError.textContent = "";
    const payload = {
      id: state.isCreatingNew ? (el.slFieldId.value.trim() || null) : state.editingItemId,
      type: el.slFieldType.value,
      parent_id: el.slFieldParent.value.trim() || null,
      name: el.slFieldName.value.trim(),
      status: el.slFieldStatus.value,
      priority: Number(el.slFieldPriority.value) || 2,
      points: Number(el.slFieldPoints.value) || 0,
      milestone: el.slFieldMilestone.value.trim() || "SL-M2",
      area_path: el.slFieldArea.value.trim() || "anansi\\Silkloom",
      assignee: el.slFieldAssignee.value,
      overlap_pts: Number(el.slFieldOverlapPts.value) || 0,
      token_budget: Number(el.slFieldTokenBudget.value) || 0,
      tokens_spent: Number(el.slFieldTokensSpent.value) || 0,
      predecessor_ids: splitCsv(el.slFieldPredecessors.value),
      tags: splitCsv(el.slFieldTags.value),
      description: el.slFieldDesc.value.trim(),
      acceptance_criteria: el.slFieldCriteria.value.trim(),
      author: "project_owner",
    };

    try {
      const res = await api("/api/tracker/work-items", { method: "POST", body: payload });
      closeDrawer();
      await loadAll();
      showToast(`Saved ${res.work_item.id} (${res.work_item.name})`);
    } catch (err) {
      el.slDrawerError.textContent = err.message;
    }
  }

  // -----------------------------------------------------------------------
  // Wire Event Listeners
  // -----------------------------------------------------------------------

  el.slVerifyBtn.addEventListener("click", () => loadAll({ verifyOnly: true }));
  el.slRunGatesBtn.addEventListener("click", () => runAutomatedGates());
  el.slNewWorkItemBtn.addEventListener("click", () => openNewItemDrawer());

  el.slTabAnalyticsBtn.addEventListener("click", () => switchView("analytics"));
  [el.slAnItemScopeSelect, el.slAnTimeAxisSelect, el.slAnSortSelect].forEach((ctrl) => {
    ctrl.addEventListener("change", () => renderVisualAnalyticsView());
  });
  el.slTabGanttBtn.addEventListener("click", () => switchView("gantt"));
  el.slTabTreeBtn.addEventListener("click", () => switchView("tree"));
  [el.slGanttBaselineSelect, el.slGanttZoomSelect, el.slGanttArrowsCheck, el.slGanttFeaturesOnlyCheck].forEach((c) => {
    c.addEventListener("change", () => renderPointGanttView());
  });
  el.slDagInspectBtn.addEventListener("click", () => {
    if (state.dagFocusId) openInspector(state.dagFocusId);
  });
  el.slDagClearFocusBtn.addEventListener("click", () => {
    state.dagFocusId = null;
    renderTopologicalDagSvg();
  });
  el.slTabBoardBtn.addEventListener("click", () => switchView("board"));
  el.slTabDepsBtn.addEventListener("click", () => switchView("deps"));
  el.slTabPrsBtn.addEventListener("click", () => switchView("prs"));
  el.slTabGovernanceBtn.addEventListener("click", () => switchView("governance"));

  el.slExpandAllBtn.addEventListener("click", () => {
    state.collapsedIds.clear();
    renderActiveView();
  });
  el.slCollapseFeaturesBtn.addEventListener("click", () => {
    (state.ledger?.work_items || []).forEach((it) => {
      if (it.child_ids && it.child_ids.length > 0) state.collapsedIds.add(it.id);
    });
    renderActiveView();
  });

  el.slClearMilestoneBtn.addEventListener("click", () => {
    el.slFilterMilestone.value = "";
    renderMilestonesStrip();
    renderActiveView();
  });
  [el.slFilterMilestone, el.slFilterType, el.slFilterStatus, el.slFilterPriority, el.slFilterArea, el.slBlockedOnlyCheck].forEach((ctrl) => {
    ctrl.addEventListener("change", () => {
      renderMilestonesStrip();
      renderActiveView();
    });
  });
  el.slSearchInput.addEventListener("input", () => {
    clearTimeout(state.searchTimer);
    state.searchTimer = setTimeout(() => renderActiveView(), 140);
  });

  // Drawer listeners
  el.slDrawerCloseBtn.addEventListener("click", closeDrawer);
  el.slDrawerCancelBtn.addEventListener("click", closeDrawer);
  el.slDrawerBackdrop.addEventListener("click", (ev) => {
    if (ev.target === el.slDrawerBackdrop) closeDrawer();
  });
  el.slWorkItemForm.addEventListener("submit", submitWorkItemForm);
  el.slDrawerAddChildBtn.addEventListener("click", () => {
    const cur = state.byId.get(state.editingItemId);
    if (!cur) return;
    const cType = TYPE_META[cur.type]?.childType || "task";
    openNewItemDrawer({
      parentId: cur.id,
      itemType: cType,
      milestone: cur.milestone,
      areaPath: cur.area_path,
    });
  });
  el.slTabTokensBtn.addEventListener("click", () => switchView("tokens"));
  el.slDrawerLogTokensForm.addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const delta = Number(el.slLogTokensDeltaInput.value);
    if (!Number.isFinite(delta) || delta === 0 || !state.editingItemId) return;
    try {
      await api("/api/tracker/work-items/tokens", {
        method: "POST",
        body: {
          item_id: state.editingItemId,
          tokens_delta: Math.round(delta),
          note: el.slLogTokensNoteInput.value.trim(),
          author: "Quix",
        },
      });
      el.slLogTokensDeltaInput.value = "";
      el.slLogTokensNoteInput.value = "";
      await loadAll();
      showToast(`Logged ${delta > 0 ? "+" : ""}${Math.round(delta).toLocaleString()} tokens on ${state.editingItemId}`);
    } catch (err) { showToast(err.message); }
  });

  el.slDrawerCommentForm.addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const txt = el.slCommentInput.value.trim();
    if (!txt || !state.editingItemId) return;
    try {
      await api("/api/tracker/work-items/comment", {
        method: "POST",
        body: { item_id: state.editingItemId, author: el.slCommentAuthor.value, body: txt },
      });
      el.slCommentInput.value = "";
      await loadAll();
      showToast(`Posted comment on ${state.editingItemId}`);
    } catch (err) { showToast(err.message); }
  });

  // Commit Modal listeners
  el.slOpenCommitModalBtn.addEventListener("click", () => {
    el.slCommitModal.hidden = false;
    el.slCommitMessage.focus();
  });
  el.slCommitCancelBtn.addEventListener("click", () => { el.slCommitModal.hidden = true; });
  el.slCommitModal.addEventListener("click", (ev) => {
    if (ev.target === el.slCommitModal) el.slCommitModal.hidden = true;
  });
  el.slCommitForm.addEventListener("submit", async (ev) => {
    ev.preventDefault();
    try {
      const res = await api("/api/tracker/commits", {
        method: "POST",
        body: {
          branch: el.slCommitBranch.value.trim() || null,
          work_item_ids: splitCsv(el.slCommitItems.value),
          author: el.slCommitAuthor.value,
          allow_empty: el.slCommitAllowEmpty.checked,
          message: el.slCommitMessage.value.trim(),
        },
      });
      el.slCommitMessage.value = "";
      el.slCommitModal.hidden = true;
      await loadAll();
      showToast(`Recorded commit ${res.commit.id}`);
    } catch (err) { showToast(err.message); }
  });

  // PR Mockup & Change Request forms
  el.slToggleNewPrBtn.addEventListener("click", () => {
    el.slNewPrForm.hidden = !el.slNewPrForm.hidden;
    if (!el.slNewPrForm.hidden) el.slPrTitle.focus();
  });
  el.slCancelPrBtn.addEventListener("click", () => { el.slNewPrForm.hidden = true; });
  el.slNewPrForm.addEventListener("submit", async (ev) => {
    ev.preventDefault();
    try {
      const highlights = el.slPrHighlights.value
        .split("\n")
        .map((s) => s.replace(/^[-*•]\s*/, "").trim())
        .filter(Boolean);
      const res = await api("/api/tracker/pull-requests", {
        method: "POST",
        body: {
          source_branch: el.slPrSource.value.trim(),
          target_branch: el.slPrTarget.value.trim() || "main",
          change_request_id: el.slPrCrId.value.trim() || null,
          work_item_ids: splitCsv(el.slPrItems.value),
          title: el.slPrTitle.value.trim(),
          summary: el.slPrSummary.value.trim(),
          highlights,
        },
      });
      el.slPrTitle.value = "";
      el.slPrSummary.value = "";
      el.slPrHighlights.value = "";
      el.slNewPrForm.hidden = true;
      await loadAll();
      showToast(`Created Pull Request Mockup ${res.pull_request.id}`);
    } catch (err) { showToast(err.message); }
  });

  el.slToggleNewCrBtn.addEventListener("click", () => {
    el.slNewCrForm.hidden = !el.slNewCrForm.hidden;
    if (!el.slNewCrForm.hidden) el.slCrTitle.focus();
  });
  el.slCancelCrBtn.addEventListener("click", () => { el.slNewCrForm.hidden = true; });
  el.slNewCrForm.addEventListener("submit", async (ev) => {
    ev.preventDefault();
    try {
      const res = await api("/api/tracker/change-requests", {
        method: "POST",
        body: {
          risk_level: el.slCrRisk.value,
          work_item_ids: splitCsv(el.slCrItems.value),
          requested_by: el.slCrRequester.value,
          title: el.slCrTitle.value.trim(),
          rationale: el.slCrRationale.value.trim(),
          impact_summary: el.slCrImpact.value.trim(),
        },
      });
      el.slCrTitle.value = "";
      el.slCrRationale.value = "";
      el.slCrImpact.value = "";
      el.slNewCrForm.hidden = true;
      await loadAll();
      showToast(`Created ${res.change_request.id}`);
    } catch (err) { showToast(err.message); }
  });

  document.addEventListener("keydown", (ev) => {
    if (ev.key === "Escape") {
      if (!el.slDrawerBackdrop.hidden) { closeDrawer(); return; }
      if (!el.slCommitModal.hidden) { el.slCommitModal.hidden = true; return; }
    }
    const inField = ev.target instanceof HTMLElement && ["INPUT", "TEXTAREA", "SELECT"].includes(ev.target.tagName);
    if (!inField && ev.key === "/" && !el.slSharedFilters.hidden) {
      ev.preventDefault();
      el.slSearchInput.focus();
    }
  });

  loadAll();
})();
