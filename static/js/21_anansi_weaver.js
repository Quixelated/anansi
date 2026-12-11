/* static/js/21_anansi_weaver.js — `🕸 Anansi Weaver` Interactive Pure-SVG Tag Canopy, Drill-Down/Across & Per-Shared-Tag Media Relationship Web (Feature F-71) */
"use strict";

const WEAVER_SVG_NS = "http://www.w3.org/2000/svg";
const weaverScrubCleanups = new Set();

function weaverSvgEl(tag, attrs = {}, text = null) {
  const node = document.createElementNS(WEAVER_SVG_NS, tag);
  Object.entries(attrs).forEach(([k, v]) => {
    if (v !== null && v !== undefined) node.setAttribute(k, String(v));
  });
  if (text !== null) node.textContent = String(text);
  return node;
}

function stopAllWeaverSvgScrubs() {
  weaverScrubCleanups.forEach((fn) => {
    try { fn(); } catch {}
  });
  weaverScrubCleanups.clear();
}

function syncWeaverViewBox() {
  if (!el.weaverSvg) return;
  const vb = state.weaver.viewBox;
  el.weaverSvg.setAttribute("viewBox", `${Math.round(vb.x)} ${Math.round(vb.y)} ${Math.round(vb.w)} ${Math.round(vb.h)}`);
}

function fitAnansiWeaverViewport() {
  const positions = [...state.weaver.nodeCoords.values()];
  if (positions.length === 0) {
    state.weaver.viewBox = { x: -640, y: -420, w: 1280, h: 840 };
    syncWeaverViewBox();
    return;
  }
  let minX = Infinity;
  let maxX = -Infinity;
  let minY = Infinity;
  let maxY = -Infinity;
  positions.forEach((pt) => {
    if (pt.x - 110 < minX) minX = pt.x - 110;
    if (pt.x + 110 > maxX) maxX = pt.x + 110;
    if (pt.y - 85 < minY) minY = pt.y - 85;
    if (pt.y + 95 > maxY) maxY = pt.y + 95;
  });
  const pad = 95;
  const w = Math.max(780, (maxX - minX) + pad * 2);
  const h = Math.max(520, (maxY - minY) + pad * 2);
  const cx = (minX + maxX) / 2;
  const cy = (minY + maxY) / 2;
  state.weaver.viewBox = { x: cx - w / 2, y: cy - h / 2, w, h };
  syncWeaverViewBox();
}

function zoomAnansiWeaver(scaleFactor, anchorClientX = null, anchorClientY = null) {
  if (!el.weaverSvg) return;
  const vb = state.weaver.viewBox;
  const nextW = Math.max(380, Math.min(4400, vb.w * scaleFactor));
  const nextH = Math.max(260, Math.min(3000, vb.h * scaleFactor));

  let rx = 0.5;
  let ry = 0.5;
  if (anchorClientX !== null && anchorClientY !== null) {
    const rect = el.weaverSvg.getBoundingClientRect();
    if (rect.width > 0 && rect.height > 0) {
      rx = Math.max(0, Math.min(1, (anchorClientX - rect.left) / rect.width));
      ry = Math.max(0, Math.min(1, (anchorClientY - rect.top) / rect.height));
    }
  }
  vb.x += (vb.w - nextW) * rx;
  vb.y += (vb.h - nextH) * ry;
  vb.w = nextW;
  vb.h = nextH;
  syncWeaverViewBox();
}

// -------------------------------------------------------------------------
// Graph Data Loading, Drill-Down, Multi-Tag Focus & Cross-Tag Pivoting
// -------------------------------------------------------------------------

async function loadAnansiWeaverGraph({ preserveViewport = false } = {}) {
  if (!el.weaverSvg) return null;
  stopAllWeaverSvgScrubs();

  const w = state.weaver;
  const params = new URLSearchParams({
    include_descendants: w.includeDescendants !== false ? "1" : "0",
    include_canopy_media: w.showCanopyMedia !== false ? "1" : "0",
    min_shared_tags: String(w.minSharedTags || 1),
    max_media: String(w.maxMedia || 36),
  });
  const cid = activeCatalogQueryParam();
  if (cid) params.set("catalog_id", cid);
  if (w.focusTagIds.length > 0) params.set("focus_tag_ids", w.focusTagIds.join(","));
  if (w.pivotMediaId) params.set("pivot_media_id", String(w.pivotMediaId));
  if (el.weaverMediaTypeSelect?.value) params.set("media_type", el.weaverMediaTypeSelect.value);
  if (el.weaverSearchInput?.value.trim()) params.set("q", el.weaverSearchInput.value.trim());

  try {
    const graph = await api(`/api/weaver/graph?${params.toString()}`);
    w.graph = graph;
    w.mediaNodes = graph.media_nodes || [];

    if (!preserveViewport) {
      w.nodeCoords.clear();
    }
    renderWeaverHeaderAndSidebars(graph);
    computeWeaverNodeCoordinates(graph, { keepExistingCoords: preserveViewport });
    renderAnansiWeaverSvg(graph);
    if (!preserveViewport) {
      fitAnansiWeaverViewport();
    } else {
      syncWeaverViewBox();
    }
    refreshWeaverInspectorIfOpen(graph);
    return graph;
  } catch (err) {
    showToast(err.message, true);
    return null;
  }
}

async function drillIntoWeaverTag(tagId, { additive = false, recordCheckpoint = true } = {}) {
  const tid = Number(tagId);
  if (!tid) return;
  if (recordCheckpoint && typeof pushNavCheckpoint === "function") {
    pushNavCheckpoint("Before Web Drill");
  }
  state.weaver.pivotMediaId = null;
  const alreadySelected = state.weaver.focusTagIds.includes(tid);
  if (additive) {
    if (alreadySelected) {
      state.weaver.focusTagIds = state.weaver.focusTagIds.filter((x) => x !== tid);
    } else {
      state.weaver.focusTagIds = [...state.weaver.focusTagIds, tid];
    }
  } else if (alreadySelected && state.weaver.focusTagIds.length === 1) {
    state.weaver.focusTagIds = [];
  } else {
    state.weaver.focusTagIds = [tid];
  }
  state.weaver.selectedKind = null;
  state.weaver.selectedKey = null;
  if (el.weaverInspectorCard) el.weaverInspectorCard.hidden = true;
  if (typeof schedulePersistNavState === "function") schedulePersistNavState();
  await loadAnansiWeaverGraph({ preserveViewport: false });
}

function setAllWeaverParentTreesExpanded(expanded) {
  const parents = state.weaver.graph?.canopy?.parent_tags || [];
  const walkIds = (nodes) => {
    (nodes || []).forEach((n) => {
      if (Array.isArray(n.children) && n.children.length > 0) {
        if (expanded) state.weaver.expandedParentIds.add(Number(n.id));
        else state.weaver.expandedParentIds.delete(Number(n.id));
        walkIds(n.children);
      }
    });
  };
  walkIds(parents);
  if (state.weaver.graph) renderWeaverHeaderAndSidebars(state.weaver.graph);
}

async function resetAnansiWeaverToTopCanopy({ recordCheckpoint = true } = {}) {
  if (state.weaver.focusTagIds.length === 0 && !state.weaver.pivotMediaId && !el.weaverSearchInput?.value) {
    fitAnansiWeaverViewport();
    return;
  }
  if (recordCheckpoint && typeof pushNavCheckpoint === "function") {
    pushNavCheckpoint("Before Top Canopy");
  }
  state.weaver.focusTagIds = [];
  state.weaver.pivotMediaId = null;
  state.weaver.selectedKind = null;
  state.weaver.selectedKey = null;
  if (el.weaverSearchInput) el.weaverSearchInput.value = "";
  if (el.weaverInspectorCard) el.weaverInspectorCard.hidden = true;
  if (typeof schedulePersistNavState === "function") schedulePersistNavState();
  await loadAnansiWeaverGraph({ preserveViewport: false });
}

async function pivotAnansiWeaverOnMedia(mediaId, { recordCheckpoint = true } = {}) {
  const mid = Number(mediaId);
  if (!mid) return;
  if (recordCheckpoint && typeof pushNavCheckpoint === "function") {
    pushNavCheckpoint("Before Media Pivot");
  }
  state.weaver.focusTagIds = [];
  state.weaver.pivotMediaId = mid;
  if (state.pageView !== "weaver") {
    switchView("weaver", { skipPersist: true });
  }
  if (typeof schedulePersistNavState === "function") schedulePersistNavState();
  await loadAnansiWeaverGraph({ preserveViewport: false });
}

async function openAnansiWeaverFromCurrentContext() {
  pushNavCheckpoint("Weaver Stage");
  if (state.currentMedia && Array.isArray(state.currentMedia.tags) && state.currentMedia.tags.length > 0) {
    state.weaver.focusTagIds = [];
    state.weaver.pivotMediaId = Number(state.currentMedia.id);
  }
  switchView("weaver");
}

function toggleWeaverCanopySidebar(forceCollapsed = null) {
  state.weaver.sidebarCollapsed = forceCollapsed !== null
    ? Boolean(forceCollapsed)
    : !Boolean(state.weaver.sidebarCollapsed);
  if (el.weaverStageGrid) {
    el.weaverStageGrid.classList.toggle("is-sidebar-collapsed", state.weaver.sidebarCollapsed);
  }
  if (el.weaverToggleSidebarBtn) {
    const open = !state.weaver.sidebarCollapsed;
    el.weaverToggleSidebarBtn.classList.toggle("active", open);
    el.weaverToggleSidebarBtn.setAttribute("aria-pressed", String(open));
  }
}

// -------------------------------------------------------------------------
// Canopy Sidebars, Breadcrumb Trail & Cross-Tag Bridge Chips
// -------------------------------------------------------------------------

function renderWeaverHeaderAndSidebars(graph) {
  const canopy = graph.canopy || { parent_tags: [], orphan_tags: [], counts: {} };
  const counts = canopy.counts || {};
  const stats = graph.stats || {};

  const modeLabels = {
    canopy: "Top Canopy (Parent & Orphaned Tags)",
    tag_drill: `Tag Drill-Down (${(graph.focused_tags || []).map((t) => t.name).join(" + ")})`,
    media_pivot: `Media Pivot (${graph.pivot_media?.display_name || graph.pivot_media?.filename || "File"})`,
  };
  if (el.weaverModeBadge) {
    el.weaverModeBadge.textContent = modeLabels[graph.mode] || "Top Canopy";
  }
  if (el.weaverStatsTagsPill) {
    el.weaverStatsTagsPill.textContent = `${Number(counts.parent_tags || 0)} parent · ${Number(counts.orphan_tags || 0)} orphan`;
  }
  if (el.weaverStatsMediaPill) {
    el.weaverStatsMediaPill.textContent = `${Number(stats.visible_media_count || 0)} media node(s)`;
  }
  if (el.weaverStatsStrandsPill) {
    const relEdgesCnt = Number(stats.related_tag_edges_count || 0);
    const peerPart = relEdgesCnt > 0 ? ` · ${relEdgesCnt} peer link(s)` : "";
    el.weaverStatsStrandsPill.textContent = `${Number(stats.total_shared_strands || 0)} shared strand(s) (${Number(stats.shared_pair_count || 0)} pairs)${peerPart}`;
  }
  if (el.weaverResetCanopyBtn) {
    el.weaverResetCanopyBtn.classList.toggle("is-active", graph.mode === "canopy");
  }

  // Breadcrumbs trail
  if (el.weaverBreadcrumbsTrail) {
    el.weaverBreadcrumbsTrail.replaceChildren();
    if (graph.mode === "media_pivot" && graph.pivot_media) {
      const sep = document.createElement("span");
      sep.className = "weaver-crumb-sep";
      sep.textContent = "▸";
      const pill = document.createElement("span");
      pill.className = "rename-status-pill is-synced";
      pill.textContent = `🎬 Pivot: ${graph.pivot_media.display_name || graph.pivot_media.filename}`;
      el.weaverBreadcrumbsTrail.append(sep, pill);
    } else if (Array.isArray(graph.focused_tags) && graph.focused_tags.length > 0) {
      graph.focused_tags.forEach((ft, fIdx) => {
        const sep = document.createElement("span");
        sep.className = "weaver-crumb-sep";
        sep.textContent = fIdx === 0 ? "▸" : "＋";
        el.weaverBreadcrumbsTrail.append(sep);

        (ft.breadcrumbs || []).forEach((crumb, cIdx) => {
          if (cIdx > 0) {
            const cSep = document.createElement("span");
            cSep.className = "weaver-crumb-sep";
            cSep.textContent = "›";
            el.weaverBreadcrumbsTrail.append(cSep);
          }
          const btn = document.createElement("button");
          btn.type = "button";
          const isLeafFocus = Number(crumb.id) === Number(ft.id);
          btn.className = `mini-button${isLeafFocus ? " active" : ""}`;
          btn.textContent = isLeafFocus ? `${crumb.name} ×` : crumb.name;
          btn.title = isLeafFocus
            ? `Remove “${crumb.name}” from active filter`
            : `Focus “${crumb.name}”`;
          btn.addEventListener("click", () => {
            if (isLeafFocus) {
              drillIntoWeaverTag(crumb.id, { additive: true });
            } else {
              drillIntoWeaverTag(crumb.id, { additive: false });
            }
          });
          el.weaverBreadcrumbsTrail.append(btn);
        });
      });
    }
  }

  // Child Drill-Down, Related Peer Tags & Lateral Cross-Tag Bridge Chips
  if (el.weaverCrossNavRow && el.weaverChildDrillChips && el.weaverBridgePivotChips) {
    el.weaverChildDrillChips.replaceChildren();
    if (el.weaverRelatedPivotChips) el.weaverRelatedPivotChips.replaceChildren();
    el.weaverBridgePivotChips.replaceChildren();

    const childMap = new Map();
    const relatedMap = new Map();
    const focusedIdsNow = new Set((graph.focused_tags || []).map((ft) => Number(ft.id)));
    (graph.focused_tags || []).forEach((ft) => {
      (ft.children || []).forEach((ch) => childMap.set(Number(ch.id), ch));
      (ft.related_tags || []).forEach((rt) => {
        if (!focusedIdsNow.has(Number(rt.id))) relatedMap.set(Number(rt.id), rt);
      });
    });
    const children = [...childMap.values()];
    const relatedPeers = [...relatedMap.values()];
    const bridges = graph.bridge_tags || [];

    if (children.length > 0) {
      const lbl = document.createElement("span");
      lbl.className = "weaver-chip-label";
      lbl.textContent = "▾ DRILL DOWN:";
      el.weaverChildDrillChips.append(lbl);
      children.slice(0, 12).forEach((ch) => {
        const b = document.createElement("button");
        b.type = "button";
        b.className = "mini-button";
        b.textContent = `${ch.name} (${ch.subtree_media_count})`;
        b.title = `Drill down into child tag “${ch.full_path}” (Shift+click to add alongside current focus)`;
        b.addEventListener("click", (ev) => drillIntoWeaverTag(ch.id, { additive: ev.shiftKey }));
        el.weaverChildDrillChips.append(b);
      });
    }

    if (relatedPeers.length > 0 && el.weaverRelatedPivotChips) {
      const lbl = document.createElement("span");
      lbl.className = "weaver-chip-label";
      lbl.textContent = "⇄ RELATED PEERS:";
      el.weaverRelatedPivotChips.append(lbl);
      relatedPeers.slice(0, 10).forEach((rp) => {
        const b = document.createElement("button");
        b.type = "button";
        b.className = "mini-apply-tag-btn";
        b.textContent = `⇄ ${rp.name} (${rp.subtree_media_count})`;
        b.title = `Focus peer related tag “${rp.full_path || rp.name}” (Shift+click to multi-focus both)`;
        b.addEventListener("click", (ev) => drillIntoWeaverTag(rp.id, { additive: ev.shiftKey }));
        el.weaverRelatedPivotChips.append(b);
      });
    }

    if (bridges.length > 0) {
      const lbl = document.createElement("span");
      lbl.className = "weaver-chip-label";
      lbl.textContent = "⇄ DRILL ACROSS:";
      el.weaverBridgePivotChips.append(lbl);
      bridges.slice(0, 10).forEach((br) => {
        const b = document.createElement("button");
        b.type = "button";
        b.className = "mini-apply-tag-btn";
        b.textContent = `⇄ ${br.name} (${br.co_occurrence_count})`;
        b.title = `Hop laterally to co-occurring tag “${br.full_path}” (Shift+click to multi-focus both tags)`;
        b.addEventListener("click", (ev) => drillIntoWeaverTag(br.id, { additive: ev.shiftKey }));
        el.weaverBridgePivotChips.append(b);
      });
    }

    el.weaverCrossNavRow.hidden = children.length === 0 && relatedPeers.length === 0 && bridges.length === 0;
  }

  // Left Canopy Filter Pane: Multiselect by Default (F-78), Click-Again Removal (B-010)
  // & Expandable Parent Tag Hierarchy Tree (F-79)
  const focusedSet = new Set(state.weaver.focusTagIds.map(Number));

  if (el.weaverActiveSelectionPill) {
    const selCnt = focusedSet.size;
    el.weaverActiveSelectionPill.className = `rename-status-pill${selCnt > 0 ? " is-synced" : ""}`;
    el.weaverActiveSelectionPill.textContent = selCnt > 0
      ? `☑ ${selCnt} tag${selCnt === 1 ? "" : "s"} selected`
      : "Multiselect: All Canopy";
  }
  if (el.weaverClearFilterSelectionBtn) {
    el.weaverClearFilterSelectionBtn.hidden = focusedSet.size === 0 && !state.weaver.pivotMediaId;
  }

  const ensureSelectedAncestorsExpanded = (nodes) => {
    let hasSelected = false;
    (nodes || []).forEach((n) => {
      const childSelected = ensureSelectedAncestorsExpanded(n.children || []);
      if (childSelected) {
        state.weaver.expandedParentIds.add(Number(n.id));
      }
      if (focusedSet.has(Number(n.id)) || childSelected) {
        hasSelected = true;
      }
    });
    return hasSelected;
  };
  ensureSelectedAncestorsExpanded(canopy.parent_tags || []);

  const renderHierarchicalParentTree = (container, rootsList, badgeEl, emptyMsg) => {
    if (badgeEl) badgeEl.textContent = String(rootsList.length);
    if (!container) return;
    container.replaceChildren();
    if (rootsList.length === 0) {
      const emp = document.createElement("div");
      emp.className = "media-path";
      emp.textContent = emptyMsg;
      container.append(emp);
      return;
    }

    const appendTreeNode = (t, depth) => {
      const tid = Number(t.id);
      const kids = Array.isArray(t.children) ? t.children : [];
      const hasKids = kids.length > 0;
      const isExpanded = state.weaver.expandedParentIds.has(tid);
      const isSelected = focusedSet.has(tid);

      const shell = document.createElement("div");
      shell.className = `weaver-tree-item-shell${depth > 0 ? ` weaver-tree-depth-${Math.min(depth, 4)}` : ""}`;

      if (hasKids) {
        const twisty = document.createElement("button");
        twisty.type = "button";
        twisty.className = "weaver-tree-twisty";
        twisty.setAttribute("aria-expanded", String(isExpanded));
        twisty.title = isExpanded ? `Collapse “${t.name}” children` : `Expand “${t.name}” (${kids.length} child tags)`;
        twisty.textContent = isExpanded ? "▾" : "▸";
        twisty.addEventListener("click", (ev) => {
          ev.stopPropagation();
          if (state.weaver.expandedParentIds.has(tid)) {
            state.weaver.expandedParentIds.delete(tid);
          } else {
            state.weaver.expandedParentIds.add(tid);
          }
          renderWeaverHeaderAndSidebars(graph);
        });
        shell.append(twisty);
      } else {
        const spacer = document.createElement("span");
        spacer.className = "weaver-tree-twisty-spacer";
        spacer.setAttribute("aria-hidden", "true");
        shell.append(spacer);
      }

      const row = document.createElement("button");
      row.type = "button";
      row.className = `weaver-canopy-row${isSelected ? " is-focused" : ""}`;
      row.setAttribute("aria-pressed", String(isSelected));

      const nm = document.createElement("span");
      nm.className = "weaver-canopy-row-label";
      const typeGlyph = t.is_system ? "🔒 " : (t.is_relationship ? "🤝 " : "");
      nm.textContent = `${isSelected ? "☑ " : "☐ "}${typeGlyph}${t.name}`;

      const meta = document.createElement("span");
      meta.className = "weaver-canopy-row-meta";
      meta.textContent = hasKids
        ? `${kids.length}▾ · ${t.subtree_media_count}`
        : `${t.direct_media_count}`;
      row.append(nm, meta);
      row.title = isSelected
        ? `Click to remove “${t.full_path || t.name}” from active filter (Alt+Click to solo)`
        : `Click to add “${t.full_path || t.name}” to multiselect filter (Alt+Click to solo)`;
      row.addEventListener("click", (ev) => {
        if (hasKids && !isSelected && !state.weaver.expandedParentIds.has(tid)) {
          state.weaver.expandedParentIds.add(tid);
        }
        drillIntoWeaverTag(tid, { additive: !ev.altKey });
      });

      shell.append(row);
      container.append(shell);

      if (hasKids && isExpanded) {
        kids.forEach((childNode) => appendTreeNode(childNode, depth + 1));
      }
    };

    rootsList.forEach((rootNode) => appendTreeNode(rootNode, 0));
  };

  const renderOrphanCanopyList = (container, list, badgeEl, emptyMsg) => {
    if (badgeEl) badgeEl.textContent = String(list.length);
    if (!container) return;
    container.replaceChildren();
    if (list.length === 0) {
      const emp = document.createElement("div");
      emp.className = "media-path";
      emp.textContent = emptyMsg;
      container.append(emp);
      return;
    }
    list.forEach((t) => {
      const tid = Number(t.id);
      const isSelected = focusedSet.has(tid);
      const row = document.createElement("button");
      row.type = "button";
      row.className = `weaver-canopy-row${isSelected ? " is-focused" : ""}`;
      row.setAttribute("aria-pressed", String(isSelected));
      const nm = document.createElement("span");
      nm.className = "weaver-canopy-row-label";
      nm.textContent = `${isSelected ? "☑ " : "☐ "}◇ ${t.name}`;
      const meta = document.createElement("span");
      meta.className = "weaver-canopy-row-meta";
      meta.textContent = `${t.direct_media_count}`;
      row.append(nm, meta);
      row.title = isSelected
        ? `Click to remove “${t.name}” from active filter (Alt+Click to solo)`
        : `Click to add “${t.name}” to multiselect filter (Alt+Click to solo)`;
      row.addEventListener("click", (ev) => drillIntoWeaverTag(tid, { additive: !ev.altKey }));
      container.append(row);
    });
  };

  renderHierarchicalParentTree(
    el.weaverParentTagsList,
    canopy.parent_tags || [],
    el.weaverParentCountBadge,
    "No top-level Parent Tags yet (assign a parent to any tag in Tag).",
  );
  renderOrphanCanopyList(
    el.weaverOrphanTagsList,
    canopy.orphan_tags || [],
    el.weaverOrphanCountBadge,
    "No standalone Orphaned Tags.",
  );
}

// -------------------------------------------------------------------------
// Deterministic Radial Canopy & Branching Media Layout Engine
// -------------------------------------------------------------------------

function computeWeaverNodeCoordinates(graph, { keepExistingCoords = false } = {}) {
  const coords = state.weaver.nodeCoords;
  const tagNodes = graph.visible_tag_nodes || [];
  const mediaNodes = graph.media_nodes || [];

  const placeIfMissing = (key, x, y) => {
    if (keepExistingCoords && coords.has(key)) return;
    coords.set(key, { x: Math.round(x), y: Math.round(y) });
  };

  if (graph.mode === "media_pivot" && graph.pivot_media) {
    // Pivot media sits at (0, 0); its applied tags ring at R=230; sibling media ring at R=430
    placeIfMissing(`media_${graph.pivot_media.id}`, 0, 0);
    const nonBridgeTags = tagNodes.filter((t) => t.role !== "bridge");
    const bridgeTags = tagNodes.filter((t) => t.role === "bridge");

    nonBridgeTags.forEach((t, idx) => {
      const ang = -Math.PI / 2 + (2 * Math.PI * idx) / Math.max(1, nonBridgeTags.length);
      placeIfMissing(`tag_${t.id}`, Math.cos(ang) * 235, Math.sin(ang) * 195);
    });
    bridgeTags.forEach((t, idx) => {
      const ang = -Math.PI / 4 + (2 * Math.PI * idx) / Math.max(1, bridgeTags.length);
      placeIfMissing(`tag_${t.id}`, Math.cos(ang) * 530, Math.sin(ang) * 390);
    });

    const otherMedia = mediaNodes.filter((m) => !m.is_pivot);
    otherMedia.forEach((m, idx) => {
      const firstAnchor = (m.anchor_tag_ids || [])[0];
      const anchorPt = firstAnchor ? coords.get(`tag_${firstAnchor}`) : null;
      const baseAng = anchorPt
        ? Math.atan2(anchorPt.y, anchorPt.x) + ((idx % 5) - 2) * 0.22
        : (-Math.PI / 2 + (2 * Math.PI * idx) / Math.max(1, otherMedia.length));
      const rad = 420 + (idx % 2) * 75;
      placeIfMissing(`media_${m.id}`, Math.cos(baseAng) * rad, Math.sin(baseAng) * (rad * 0.8));
    });
  } else if (graph.mode === "tag_drill") {
    const ancestors = tagNodes.filter((t) => t.role === "ancestor");
    const focused = tagNodes.filter((t) => t.role === "focused");
    const children = tagNodes.filter((t) => t.role === "child");
    const relatedPeers = tagNodes.filter((t) => t.role === "related");
    const bridges = tagNodes.filter((t) => t.role === "bridge");

    // Ancestors above center
    ancestors.forEach((t, idx) => {
      const x = (idx - (ancestors.length - 1) / 2) * 200;
      placeIfMissing(`tag_${t.id}`, x, -330);
    });

    // Focused tag(s) at central hub
    focused.forEach((t, idx) => {
      const x = (idx - (focused.length - 1) / 2) * 230;
      placeIfMissing(`tag_${t.id}`, x, focused.length > 1 ? -35 : -20);
    });

    // Child tags on upper/inner arc for instant drill-down
    children.forEach((t, idx) => {
      const span = Math.min(Math.PI * 1.4, Math.max(0.8, children.length * 0.42));
      const ang = -Math.PI / 2 - span / 2 + (children.length > 1 ? (span * idx) / (children.length - 1) : span / 2);
      placeIfMissing(`tag_${t.id}`, Math.cos(ang) * 265, Math.sin(ang) * 205 - 20);
    });

    // Peer Related Tags on inner left/right wings connected by curved peer arcs (F-77)
    relatedPeers.forEach((t, idx) => {
      const side = idx % 2 === 0 ? -1 : 1;
      const row = Math.floor(idx / 2);
      placeIfMissing(`tag_${t.id}`, side * 365, -130 + row * 115);
    });

    // Lateral bridge tags on left/right outer wings
    bridges.forEach((t, idx) => {
      const side = idx % 2 === 0 ? 1 : -1;
      const row = Math.floor(idx / 2);
      placeIfMissing(`tag_${t.id}`, side * 560, -140 + row * 135);
    });

    // Branching media thumbnail nodes arranged around their anchor tag or lower/full orbital ring
    mediaNodes.forEach((m, idx) => {
      const totalM = Math.max(1, mediaNodes.length);
      const ringIdx = idx < 14 ? 0 : (idx < 34 ? 1 : 2);
      const ringCap = ringIdx === 0 ? Math.min(14, totalM) : (ringIdx === 1 ? Math.min(20, totalM - 14) : totalM - 34);
      const posInRing = ringIdx === 0 ? idx : (ringIdx === 1 ? idx - 14 : idx - 34);
      const ang = Math.PI * 0.08 + (Math.PI * 1.84 * (posInRing + 0.5)) / Math.max(1, ringCap);
      const rx = 355 + ringIdx * 135;
      const ry = 255 + ringIdx * 105;
      placeIfMissing(`media_${m.id}`, Math.cos(ang) * rx, Math.sin(ang) * ry + 35);
    });
  } else {
    // Top Canopy Mode: Parent Tags on inner golden canopy ring, Orphaned Tags on outer emerald canopy arc,
    // and branching media nodes radiating outward from their anchor canopy tag!
    const parents = tagNodes.filter((t) => t.role === "parent_root");
    const orphans = tagNodes.filter((t) => t.role === "orphan_root" || t.role === "child");

    if (parents.length > 0 && orphans.length > 0) {
      parents.forEach((t, idx) => {
        const ang = -Math.PI / 2 + (2 * Math.PI * idx) / parents.length;
        placeIfMissing(`tag_${t.id}`, Math.cos(ang) * 215, Math.sin(ang) * 165);
      });
      orphans.forEach((t, idx) => {
        const ang = -Math.PI / 2 + (Math.PI / Math.max(2, orphans.length)) + (2 * Math.PI * idx) / orphans.length;
        placeIfMissing(`tag_${t.id}`, Math.cos(ang) * 380, Math.sin(ang) * 285);
      });
    } else {
      const allRoots = [...parents, ...orphans];
      allRoots.forEach((t, idx) => {
        const ang = -Math.PI / 2 + (2 * Math.PI * idx) / Math.max(1, allRoots.length);
        const r = allRoots.length <= 4 ? 195 : 275;
        placeIfMissing(`tag_${t.id}`, Math.cos(ang) * r, Math.sin(ang) * (r * 0.76));
      });
    }

    // Group media by primary anchor tag so each tag's media branches off cleanly outward!
    const mediaByAnchor = new Map();
    mediaNodes.forEach((m) => {
      const key = (m.anchor_tag_ids || [])[0] || 0;
      if (!mediaByAnchor.has(key)) mediaByAnchor.set(key, []);
      mediaByAnchor.get(key).push(m);
    });

    let globalIdx = 0;
    mediaByAnchor.forEach((mList, anchorTid) => {
      const anchorPt = coords.get(`tag_${anchorTid}`) || { x: 0, y: 0 };
      const baseAng = (anchorPt.x === 0 && anchorPt.y === 0)
        ? (-Math.PI / 2 + (2 * Math.PI * globalIdx) / Math.max(1, mediaNodes.length))
        : Math.atan2(anchorPt.y, anchorPt.x);
      mList.forEach((m, localIdx) => {
        const spread = (localIdx - (mList.length - 1) / 2) * 0.27;
        const tier = Math.floor(localIdx / 4);
        const dist = 175 + tier * 105;
        const px = anchorPt.x + Math.cos(baseAng + spread) * dist;
        const py = anchorPt.y + Math.sin(baseAng + spread) * (dist * 0.86);
        placeIfMissing(`media_${m.id}`, px, py);
        globalIdx += 1;
      });
    });
  }

  // Light 2-pass collision relaxation on media nodes so thumbnails stay legible
  if (!keepExistingCoords && mediaNodes.length > 1) {
    const mKeys = mediaNodes.map((m) => `media_${m.id}`);
    for (let pass = 0; pass < 3; pass += 1) {
      for (let i = 0; i < mKeys.length; i += 1) {
        for (let j = i + 1; j < mKeys.length; j += 1) {
          const a = coords.get(mKeys[i]);
          const b = coords.get(mKeys[j]);
          if (!a || !b) continue;
          const dx = b.x - a.x;
          const dy = b.y - a.y;
          const minDx = 96;
          const minDy = 82;
          if (Math.abs(dx) < minDx && Math.abs(dy) < minDy) {
            const pushX = ((minDx - Math.abs(dx)) / 2 + 4) * (dx >= 0 ? 1 : -1);
            const pushY = ((minDy - Math.abs(dy)) / 2 + 4) * (dy >= 0 ? 1 : -1);
            a.x = Math.round(a.x - pushX);
            b.x = Math.round(b.x + pushX);
            a.y = Math.round(a.y - pushY);
            b.y = Math.round(b.y + pushY);
          }
        }
      }
    }
  }
}

// -------------------------------------------------------------------------
// Pure-SVG Web Renderer: Hierarchy Threads, Media Branches, Multi-Strand
// Per-Shared-Tag Curves & Hover-Scrub Media Thumbnail Nodes
// -------------------------------------------------------------------------

function attachSvgNodeHoverScrub(nodeGroup, svgImgEl, scrubPillGroup, scrubTextEl, item) {
  if (!nodeGroup || !svgImgEl || !item || typeof buildAvailableThumbnailSequence !== "function") return;
  const frames = buildAvailableThumbnailSequence(item);
  if (frames.length <= 1) return;

  const restingHref = svgImgEl.getAttribute("href") || frames[0].url;
  let timerId = null;
  let idx = 0;

  const showFrame = (fIdx) => {
    const fr = frames[fIdx];
    if (!fr) return;
    svgImgEl.setAttribute("href", fr.url);
    if (scrubPillGroup && scrubTextEl) {
      scrubPillGroup.removeAttribute("hidden");
      scrubTextEl.textContent = `▶ ${fIdx + 1}/${frames.length}`;
    }
  };

  const stop = () => {
    if (timerId !== null) {
      clearInterval(timerId);
      timerId = null;
    }
    weaverScrubCleanups.delete(stop);
    svgImgEl.setAttribute("href", restingHref);
    if (scrubPillGroup) scrubPillGroup.setAttribute("hidden", "hidden");
  };

  nodeGroup.addEventListener("pointerenter", () => {
    stop();
    idx = 0;
    showFrame(idx);
    const ms = Math.max(300, Math.min(5000, Number(state.config.thumbnail_scrub_interval_ms) || 1500));
    weaverScrubCleanups.add(stop);
    timerId = setInterval(() => {
      idx = (idx + 1) % frames.length;
      showFrame(idx);
    }, ms);
  });
  nodeGroup.addEventListener("pointerleave", stop);
}

function renderAnansiWeaverSvg(graph) {
  if (!el.weaverSvg) return;
  stopAllWeaverSvgScrubs();
  el.weaverSvg.replaceChildren();

  const tagNodes = graph.visible_tag_nodes || [];
  const mediaNodes = graph.media_nodes || [];

  if (el.weaverEmptyOverlay) {
    el.weaverEmptyOverlay.hidden = tagNodes.length > 0 || mediaNodes.length > 0;
  }
  if (tagNodes.length === 0 && mediaNodes.length === 0) return;

  const defs = weaverSvgEl("defs");
  const gGuides = weaverSvgEl("g", { id: "weaverLayerGuides" });
  const gHier = weaverSvgEl("g", { id: "weaverLayerHierarchyEdges" });
  const gRelatedTags = weaverSvgEl("g", { id: "weaverLayerRelatedTagArcs" });
  const gBranches = weaverSvgEl("g", { id: "weaverLayerTagMediaBranches" });
  const gStrands = weaverSvgEl("g", { id: "weaverLayerSharedStrands" });
  const gNodes = weaverSvgEl("g", { id: "weaverLayerNodes" });

  // Subtle decorative Anansi concentric silk rings
  [195, 365, 540].forEach((r) => {
    gGuides.append(weaverSvgEl("circle", { cx: 0, cy: 0, r, class: "weaver-guide-ring" }));
  });

  const coords = state.weaver.nodeCoords;

  // 1. Tag-to-Tag Hierarchy Edges
  (graph.tag_hierarchy_edges || []).forEach((he) => {
    const pPt = coords.get(`tag_${he.parent_tag_id}`);
    const cPt = coords.get(`tag_${he.child_tag_id}`);
    if (!pPt || !cPt) return;
    gHier.append(
      weaverSvgEl("line", {
        x1: pPt.x,
        y1: pPt.y,
        x2: cPt.x,
        y2: cPt.y,
        class: "weaver-hier-edge",
      }),
    );
  });

  // 1b. Peer Related-Tag Curved Silk Arcs (`F-77`: `tag_related_edges`)
  if (state.weaver.showRelatedEdges !== false) {
    (graph.tag_related_edges || []).forEach((re) => {
      const ptA = coords.get(`tag_${re.tag_id_a}`);
      const ptB = coords.get(`tag_${re.tag_id_b}`);
      if (!ptA || !ptB) return;
      const dx = ptB.x - ptA.x;
      const dy = ptB.y - ptA.y;
      const dist = Math.max(1, Math.hypot(dx, dy));
      const nx = -dy / dist;
      const ny = dx / dist;
      const midX = (ptA.x + ptB.x) / 2;
      const midY = (ptA.y + ptB.y) / 2;
      const bow = Math.min(82, Math.max(28, dist * 0.18));
      const ctrlX = Math.round(midX + nx * bow);
      const ctrlY = Math.round(midY + ny * bow);

      const arc = weaverSvgEl("path", {
        d: `M ${ptA.x} ${ptA.y} Q ${ctrlX} ${ctrlY} ${ptB.x} ${ptB.y}`,
        class: "weaver-related-tag-arc",
        "data-related-pair": re.pair_key,
      });
      arc.append(
        weaverSvgEl(
          "title",
          {},
          `Related peer tags: “${re.tag_name_a}” ↔ “${re.tag_name_b}” — Click to multi-focus both tags`,
        ),
      );
      arc.addEventListener("click", (ev) => {
        ev.stopPropagation();
        state.weaver.pivotMediaId = null;
        state.weaver.focusTagIds = [Number(re.tag_id_a), Number(re.tag_id_b)];
        if (typeof schedulePersistNavState === "function") schedulePersistNavState();
        loadAnansiWeaverGraph({ preserveViewport: false });
      });
      gRelatedTags.append(arc);
    });
  }

  // 2. Tag-to-Media Branching Threads
  (graph.tag_media_edges || []).forEach((bEdge) => {
    const tPt = coords.get(`tag_${bEdge.tag_id}`);
    const mPt = coords.get(`media_${bEdge.media_id}`);
    if (!tPt || !mPt) return;
    gBranches.append(
      weaverSvgEl("line", {
        x1: tPt.x,
        y1: tPt.y,
        x2: mPt.x,
        y2: mPt.y,
        class: `weaver-branch-edge${bEdge.via_descendant ? " is-descendant" : ""}`,
      }),
    );
  });

  // 3. Per-Shared-Tag Media-to-Media Silk Relationship Strands (`US-71.3`)
  //    Draws one distinct spread curved strand for EACH tag shared in common (up to 5 visible parallel strands + count pill)
  (graph.media_shared_tag_edges || []).forEach((edge) => {
    const ptA = coords.get(`media_${edge.media_id_a}`);
    const ptB = coords.get(`media_${edge.media_id_b}`);
    if (!ptA || !ptB) return;

    const dx = ptB.x - ptA.x;
    const dy = ptB.y - ptA.y;
    const dist = Math.max(1, Math.hypot(dx, dy));
    const nx = -dy / dist;
    const ny = dx / dist;
    const midX = (ptA.x + ptB.x) / 2;
    const midY = (ptA.y + ptB.y) / 2;

    const sharedTags = edge.shared_tags || [];
    const visibleStrands = sharedTags.slice(0, 5);
    const baseBow = Math.min(48, Math.max(16, dist * 0.11));
    const isPairSelected = state.weaver.selectedKind === "strand" && state.weaver.selectedKey === edge.pair_key;

    visibleStrands.forEach((sTag, sIdx) => {
      const spreadOffset = (sIdx - (visibleStrands.length - 1) / 2) * 11;
      const ctrlX = Math.round(midX + nx * (baseBow + spreadOffset));
      const ctrlY = Math.round(midY + ny * (baseBow + spreadOffset));
      const pathEl = weaverSvgEl("path", {
        d: `M ${ptA.x} ${ptA.y} Q ${ctrlX} ${ctrlY} ${ptB.x} ${ptB.y}`,
        class: `weaver-shared-strand weaver-hue-${sTag.color_index ?? 0}${isPairSelected ? " is-highlighted" : ""}`,
        "data-pair-key": edge.pair_key,
        "data-tag-id": sTag.id,
      });
      const titleNode = weaverSvgEl(
        "title",
        {},
        `Shared tag “${sTag.name}” (${edge.shared_tag_count} shared total) — Click to inspect or drill across`,
      );
      pathEl.append(titleNode);
      pathEl.addEventListener("click", (ev) => {
        ev.stopPropagation();
        openWeaverStrandInspector(edge, sTag);
      });
      gStrands.append(pathEl);
    });

    // Midpoint shared-tag count / label pill when >= 2 shared tags (or when selected)
    if (sharedTags.length >= 2 || isPairSelected) {
      const bx = Math.round(midX + nx * (baseBow * 0.5));
      const by = Math.round(midY + ny * (baseBow * 0.5));
      const bGrp = weaverSvgEl("g", {
        class: "weaver-strand-badge-group",
        transform: `translate(${bx}, ${by})`,
      });
      bGrp.append(
        weaverSvgEl("rect", { x: -24, y: -9, width: 48, height: 18, rx: 9, class: "weaver-strand-badge-bg" }),
        weaverSvgEl("text", { x: 0, y: 0, class: "weaver-strand-badge-text" }, `🏷 ×${sharedTags.length}`),
      );
      bGrp.addEventListener("click", (ev) => {
        ev.stopPropagation();
        openWeaverStrandInspector(edge, sharedTags[0]);
      });
      gStrands.append(bGrp);
    }
  });

  // 4A. Render Tag Hub Nodes
  tagNodes.forEach((tNode) => {
    const key = `tag_${tNode.id}`;
    const pt = coords.get(key) || { x: 0, y: 0 };
    const roleCls = tNode.role === "parent_root"
      ? "is-parent-root"
      : (tNode.role === "orphan_root"
        ? "is-orphan-root"
        : (tNode.role === "focused"
          ? "is-focused"
          : (tNode.role === "related" ? "is-related" : (tNode.role === "bridge" ? "is-bridge" : "is-child"))));

    const grp = weaverSvgEl("g", {
      class: `weaver-tag-node ${roleCls}`,
      transform: `translate(${pt.x}, ${pt.y})`,
      "data-tag-id": tNode.id,
    });

    const labelStr = tNode.name.length > 20 ? `${tNode.name.slice(0, 19)}…` : tNode.name;
    const boxW = Math.max(118, Math.min(205, labelStr.length * 7.6 + 38));
    const subLabel = tNode.role === "parent_root"
      ? `▾ ${tNode.child_count} child · ${tNode.subtree_media_count} file(s)`
      : (tNode.role === "orphan_root"
        ? `◇ Orphan · ${tNode.direct_media_count} file(s)`
        : (tNode.role === "related"
          ? `⇄ Peer · ${tNode.subtree_media_count} file(s)`
          : (tNode.role === "bridge"
            ? `⇄ Across · ${tNode.co_occurrence_count} shared`
            : `${tNode.child_count > 0 ? `▾ ${tNode.child_count} · ` : ""}${tNode.subtree_media_count} file(s)`)));

    grp.append(
      weaverSvgEl("rect", {
        x: -Math.round(boxW / 2),
        y: -22,
        width: Math.round(boxW),
        height: 44,
        rx: tNode.role === "orphan_root" ? 12 : 22,
        class: "weaver-tag-pill-bg",
      }),
      weaverSvgEl("text", { x: 0, y: -4, class: "weaver-tag-title" }, labelStr),
      weaverSvgEl("text", { x: 0, y: 12, class: "weaver-tag-sub" }, subLabel),
      weaverSvgEl("title", {}, `${tNode.full_path} — Click to drill in, Shift+Click to multi-focus, or drag to reposition`),
    );

    bindWeaverSvgNodeDragAndClick(grp, key, (ev) => {
      drillIntoWeaverTag(tNode.id, { additive: Boolean(ev.shiftKey) });
    });
    gNodes.append(grp);
  });

  // 4B. Render Branching Media Thumbnail Nodes
  mediaNodes.forEach((mNode) => {
    const key = `media_${mNode.id}`;
    const pt = coords.get(key) || { x: 0, y: 0 };
    const isSel = state.weaver.selectedKind === "media" && Number(state.weaver.selectedKey) === Number(mNode.id);

    const grp = weaverSvgEl("g", {
      class: `weaver-media-node${isSel ? " is-selected" : ""}${mNode.is_pivot ? " is-pivot" : ""}`,
      transform: `translate(${pt.x}, ${pt.y})`,
      "data-media-id": mNode.id,
    });

    const clipId = `weaverThumbClip_${mNode.id}`;
    const cp = weaverSvgEl("clipPath", { id: clipId });
    cp.append(weaverSvgEl("rect", { x: -40, y: -28, width: 80, height: 54, rx: 9 }));
    defs.append(cp);

    grp.append(
      weaverSvgEl("rect", { x: -42, y: -30, width: 84, height: 58, rx: 11, class: "weaver-media-frame" }),
    );

    let svgThumbImg = null;
    if (mNode.preview_url) {
      svgThumbImg = weaverSvgEl("image", {
        href: mNode.preview_url,
        x: -40,
        y: -28,
        width: 80,
        height: 54,
        preserveAspectRatio: "xMidYMid slice",
        "clip-path": `url(#${clipId})`,
      });
      grp.append(svgThumbImg);
    } else {
      grp.append(
        weaverSvgEl("rect", { x: -40, y: -28, width: 80, height: 54, rx: 9, class: "weaver-media-fallback-bg" }),
        weaverSvgEl("text", { x: 0, y: -1, class: "weaver-media-fallback-glyph" }, mNode.media_type === "video" ? "🎬" : "🖼"),
      );
    }

    // Hover scrub indicator pill inside top-right of thumbnail
    const scrubGrp = weaverSvgEl("g", { hidden: "hidden" });
    const scrubTxt = weaverSvgEl("text", { x: 18, y: -16, class: "weaver-media-scrub-text" }, "▶ 1/1");
    scrubGrp.append(
      weaverSvgEl("rect", { x: -2, y: -25, width: 40, height: 14, rx: 5, class: "weaver-media-scrub-pill" }),
      scrubTxt,
    );
    grp.append(scrubGrp);

    if (svgThumbImg && mNode.media_type === "video") {
      attachSvgNodeHoverScrub(grp, svgThumbImg, scrubGrp, scrubTxt, mNode);
    }

    const rawTitle = mNode.display_name || mNode.filename;
    const shortTitle = rawTitle.length > 15 ? `${rawTitle.slice(0, 14)}…` : rawTitle;
    const tCnt = Array.isArray(mNode.tags) ? mNode.tags.length : 0;
    const capLabel = `${mNode.is_favorite ? "★ " : ""}${shortTitle} · 🏷${tCnt}`;

    grp.append(
      weaverSvgEl("rect", { x: -54, y: 31, width: 108, height: 18, rx: 7, class: "weaver-media-caption-bg" }),
      weaverSvgEl("text", { x: 0, y: 43, class: "weaver-media-caption-text" }, capLabel),
      weaverSvgEl("title", {}, `${rawTitle} (${tCnt} tags) — Click to inspect, tag (+/×), or play on Weaver Main Stage`),
    );

    bindWeaverSvgNodeDragAndClick(grp, key, () => {
      openWeaverMediaNodeInspector(mNode);
    });
    gNodes.append(grp);
  });

  el.weaverSvg.append(defs, gGuides, gHier, gRelatedTags, gBranches, gStrands, gNodes);
}

function bindWeaverSvgNodeDragAndClick(groupEl, coordKey, onClickCallback) {
  let dragStart = null;
  let moved = false;

  groupEl.addEventListener("pointerdown", (ev) => {
    if (ev.button !== 0) return;
    ev.stopPropagation();
    const cur = state.weaver.nodeCoords.get(coordKey) || { x: 0, y: 0 };
    dragStart = { clientX: ev.clientX, clientY: ev.clientY, origX: cur.x, origY: cur.y };
    moved = false;
    groupEl.setPointerCapture(ev.pointerId);
  });

  groupEl.addEventListener("pointermove", (ev) => {
    if (!dragStart || !el.weaverSvg) return;
    const dxPx = ev.clientX - dragStart.clientX;
    const dyPx = ev.clientY - dragStart.clientY;
    if (Math.hypot(dxPx, dyPx) > 5) moved = true;
    if (!moved) return;

    const rect = el.weaverSvg.getBoundingClientRect();
    if (rect.width <= 0 || rect.height <= 0) return;
    const vb = state.weaver.viewBox;
    const nextX = Math.round(dragStart.origX + (dxPx / rect.width) * vb.w);
    const nextY = Math.round(dragStart.origY + (dyPx / rect.height) * vb.h);
    state.weaver.nodeCoords.set(coordKey, { x: nextX, y: nextY });
    if (state.weaver.graph) renderAnansiWeaverSvg(state.weaver.graph);
  });

  const finish = (ev) => {
    if (!dragStart) return;
    const wasClick = !moved;
    dragStart = null;
    if (wasClick) onClickCallback(ev);
  };
  groupEl.addEventListener("pointerup", finish);
  groupEl.addEventListener("pointercancel", () => { dragStart = null; });
}

// -------------------------------------------------------------------------
// Floating Media Node & Shared-Tag Strand Inspector (`US-71.3` & `US-71.4`)
// -------------------------------------------------------------------------

function openWeaverMediaNodeInspector(mNode) {
  if (!el.weaverInspectorCard || !mNode) return;
  state.weaver.selectedKind = "media";
  state.weaver.selectedKey = mNode.id;
  if (state.weaver.graph) renderAnansiWeaverSvg(state.weaver.graph);

  el.weaverInspectorCard.hidden = false;
  el.weaverInspEyebrow.textContent = mNode.media_type === "video" ? "🎬 BRANCHING VIDEO NODE" : "🖼 BRANCHING PHOTO NODE";
  el.weaverInspTitle.textContent = mNode.display_name || mNode.filename;
  const durPart = mNode.duration_sec ? ` · ${formatTimecode(mNode.duration_sec)}` : "";
  const catPart = mNode.catalog_name ? `📚 ${mNode.catalog_name} · ` : "";
  el.weaverInspMeta.textContent = `${catPart}${mNode.extension}${durPart} · ${humanBytes(mNode.size_bytes)}`;

  el.weaverInspTagsWrap.replaceChildren();
  (mNode.tags || []).forEach((t) => {
    const chip = document.createElement("button");
    chip.type = "button";
    chip.className = "mini-apply-tag-btn";
    chip.textContent = `⇄ ${t.name}`;
    chip.title = `Drill across to tag “${t.name}”`;
    chip.addEventListener("click", (ev) => drillIntoWeaverTag(t.id, { additive: ev.shiftKey }));
    el.weaverInspTagsWrap.append(chip);
  });

  el.weaverInspActions.replaceChildren();

  const quickTagBtn = document.createElement("button");
  quickTagBtn.type = "button";
  quickTagBtn.className = "button button-subtle";
  quickTagBtn.textContent = "🏷 Quick Preview & Tags (+/×)";
  quickTagBtn.addEventListener("click", () => {
    openQuickMediaTagModal(mNode, {
      list: state.weaver.mediaNodes,
      source: "weaver",
    });
  });

  const stageBtn = document.createElement("button");
  stageBtn.type = "button";
  stageBtn.className = "button button-primary";
  stageBtn.textContent = "▶ Play on Weaver Stage";
  stageBtn.addEventListener("click", () => {
    openMediaOnMainStage(mNode.id, { autoplay: true });
  });

  const pivotBtn = document.createElement("button");
  pivotBtn.type = "button";
  pivotBtn.className = "mini-button";
  pivotBtn.textContent = "🕸 Pivot Web Here";
  pivotBtn.addEventListener("click", () => pivotAnansiWeaverOnMedia(mNode.id));

  el.weaverInspActions.append(quickTagBtn, stageBtn, pivotBtn);
}

function openWeaverStrandInspector(edge, clickedTag = null) {
  if (!el.weaverInspectorCard || !edge || !state.weaver.graph) return;
  state.weaver.selectedKind = "strand";
  state.weaver.selectedKey = edge.pair_key;
  renderAnansiWeaverSvg(state.weaver.graph);

  const byMid = new Map((state.weaver.mediaNodes || []).map((m) => [Number(m.id), m]));
  const mediaA = byMid.get(Number(edge.media_id_a));
  const mediaB = byMid.get(Number(edge.media_id_b));
  const nameA = mediaA ? (mediaA.display_name || mediaA.filename) : `#${edge.media_id_a}`;
  const nameB = mediaB ? (mediaB.display_name || mediaB.filename) : `#${edge.media_id_b}`;

  el.weaverInspectorCard.hidden = false;
  el.weaverInspEyebrow.textContent = `🕸 SHARED-TAG RELATIONSHIP (${edge.shared_tag_count} SHARED)`;
  el.weaverInspTitle.textContent = `${nameA} ↔ ${nameB}`;
  el.weaverInspMeta.textContent = clickedTag
    ? `Clicked “${clickedTag.name}” strand — click any shared tag below to drill across:`
    : "Click any shared tag below to drill across the web:";

  el.weaverInspTagsWrap.replaceChildren();
  (edge.shared_tags || []).forEach((st) => {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "mini-apply-tag-btn";
    btn.textContent = `⇄ #${st.name}`;
    btn.title = `Drill across to “${st.full_path || st.name}”`;
    btn.addEventListener("click", (ev) => drillIntoWeaverTag(st.id, { additive: ev.shiftKey }));
    el.weaverInspTagsWrap.append(btn);
  });

  el.weaverInspActions.replaceChildren();
  if (mediaA) {
    const btnA = document.createElement("button");
    btnA.type = "button";
    btnA.className = "mini-button";
    btnA.textContent = "🏷 Tags A";
    btnA.title = `Quick Preview & Tags for ${nameA}`;
    btnA.addEventListener("click", () => openQuickMediaTagModal(mediaA, { list: state.weaver.mediaNodes, source: "weaver" }));
    const playA = document.createElement("button");
    playA.type = "button";
    playA.className = "mini-button";
    playA.textContent = "▶ Stage A";
    playA.addEventListener("click", () => openMediaOnMainStage(mediaA.id, { autoplay: true }));
    el.weaverInspActions.append(btnA, playA);
  }
  if (mediaB) {
    const btnB = document.createElement("button");
    btnB.type = "button";
    btnB.className = "mini-button";
    btnB.textContent = "🏷 Tags B";
    btnB.title = `Quick Preview & Tags for ${nameB}`;
    btnB.addEventListener("click", () => openQuickMediaTagModal(mediaB, { list: state.weaver.mediaNodes, source: "weaver" }));
    const playB = document.createElement("button");
    playB.type = "button";
    playB.className = "mini-button";
    playB.textContent = "▶ Stage B";
    playB.addEventListener("click", () => openMediaOnMainStage(mediaB.id, { autoplay: true }));
    el.weaverInspActions.append(btnB, playB);
  }
}

function refreshWeaverInspectorIfOpen(graph) {
  if (!el.weaverInspectorCard || el.weaverInspectorCard.hidden) return;
  if (state.weaver.selectedKind === "media") {
    const hit = (graph.media_nodes || []).find((m) => Number(m.id) === Number(state.weaver.selectedKey));
    if (hit) openWeaverMediaNodeInspector(hit);
    else el.weaverInspectorCard.hidden = true;
  } else if (state.weaver.selectedKind === "strand") {
    const hitEdge = (graph.media_shared_tag_edges || []).find((e) => e.pair_key === state.weaver.selectedKey);
    if (hitEdge) openWeaverStrandInspector(hitEdge);
    else el.weaverInspectorCard.hidden = true;
  }
}

function initAnansiWeaverCanvasInteractions() {
  if (!el.weaverSvg) return;
  let panStart = null;

  el.weaverSvg.addEventListener("pointerdown", (ev) => {
    if (ev.button !== 0 || ev.target !== el.weaverSvg) return;
    const vb = state.weaver.viewBox;
    panStart = { clientX: ev.clientX, clientY: ev.clientY, origX: vb.x, origY: vb.y };
    el.weaverSvg.classList.add("is-panning");
    el.weaverSvg.setPointerCapture(ev.pointerId);
  });

  el.weaverSvg.addEventListener("pointermove", (ev) => {
    if (!panStart) return;
    const rect = el.weaverSvg.getBoundingClientRect();
    if (rect.width <= 0 || rect.height <= 0) return;
    const vb = state.weaver.viewBox;
    vb.x = panStart.origX - ((ev.clientX - panStart.clientX) / rect.width) * vb.w;
    vb.y = panStart.origY - ((ev.clientY - panStart.clientY) / rect.height) * vb.h;
    syncWeaverViewBox();
  });

  const stopPan = () => {
    panStart = null;
    el.weaverSvg.classList.remove("is-panning");
  };
  el.weaverSvg.addEventListener("pointerup", stopPan);
  el.weaverSvg.addEventListener("pointercancel", stopPan);

  el.weaverSvg.addEventListener("wheel", (ev) => {
    ev.preventDefault();
    const factor = ev.deltaY > 0 ? 1.13 : 0.88;
    zoomAnansiWeaver(factor, ev.clientX, ev.clientY);
  }, { passive: false });
}
