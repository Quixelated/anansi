/* static/js/09_tag_graph.js — Drag-and-Drop Tag Hierarchy Tree (F-27) & Anansi Web View Graph (F-28) */
"use strict";

const TAG_SVG_NS = "http://www.w3.org/2000/svg";

function tagSvgEl(tag, attrs = {}, text = null) {
  const elNode = document.createElementNS(TAG_SVG_NS, tag);
  Object.entries(attrs).forEach(([k, v]) => {
    if (v !== null && v !== undefined) elNode.setAttribute(k, String(v));
  });
  if (text !== null) elNode.textContent = String(text);
  return elNode;
}

function switchTagManagerMode(mode) {
  state.tagGraph.mode = mode;
  const modes = [
    { key: "list", btn: el.tagModeListBtn, panel: el.tagConfigList },
    { key: "tree", btn: el.tagModeTreeBtn, panel: el.tagTreePanel },
    { key: "web", btn: el.tagModeWebBtn, panel: el.tagWebPanel },
  ];
  modes.forEach(({ key, btn, panel }) => {
    const active = key === mode;
    if (panel) panel.hidden = !active;
    if (btn) {
      btn.classList.toggle("is-active", active);
      btn.setAttribute("aria-selected", String(active));
    }
  });
  if (mode === "tree") renderTagHierarchyTree();
  else if (mode === "web") renderTagWebGraph();
  else renderTagConfigList();
}

function isTagDescendantOrSelf(draggedId, candidateTargetId) {
  if (!draggedId || !candidateTargetId) return false;
  if (Number(draggedId) === Number(candidateTargetId)) return true;
  const draggedObj = state.tags.find((t) => Number(t.id) === Number(draggedId));
  if (!draggedObj) return false;
  return Array.isArray(draggedObj.descendant_ids) && draggedObj.descendant_ids.includes(Number(candidateTargetId));
}

async function reparentTagViaGraph(draggedId, newParentId) {
  const tid = Number(draggedId);
  const pid = newParentId === null || newParentId === "" ? null : Number(newParentId);
  const tagObj = state.tags.find((t) => Number(t.id) === tid);
  if (!tagObj) return;
  if (tagObj.is_system || tagObj.is_relationship) {
    showToast("Relationship tags stay nested under the locked system “Relationships” parent tag.", true);
    return;
  }
  const targetParentObj = pid !== null ? state.tags.find((t) => Number(t.id) === pid) : null;
  if (targetParentObj?.is_system) {
    showToast("Only Relationship (Rel-*) tags can be nested under “Relationships”.", true);
    return;
  }
  if ((tagObj.parent_id ?? null) === pid) return;
  if (pid !== null && isTagDescendantOrSelf(tid, pid)) {
    showToast("Cycle blocked: cannot move a tag under itself or one of its descendants.", true);
    return;
  }
  await saveSingleTagPatch(tid, { parent_id: pid });
  await refreshHistoryButtons();
}

async function reorderPriorityViaDrag(draggedId, targetId) {
  const src = state.tags.find((t) => Number(t.id) === Number(draggedId));
  const dst = state.tags.find((t) => Number(t.id) === Number(targetId));
  if (!src || !dst || src.id === dst.id) return;
  if (dst.priority === null || dst.priority === undefined) {
    showToast("Target tag does not have a priority set yet.", true);
    return;
  }
  try {
    await api("/api/tags/priorities", {
      method: "POST",
      body: {
        mode: "insert_shift",
        tag_id: src.id,
        desired_priority: Number(dst.priority),
        direction: "down",
      },
    });
    await Promise.all([loadTags(), refreshStats()]);
    showToast(`Reordered “${src.name}” to priority #${dst.priority}`);
  } catch (err) {
    showToast(err.message, true);
  }
}

// -------------------------------------------------------------------------
// Feature F-27: Drag-and-Drop Hierarchy & Priority Tree
// -------------------------------------------------------------------------

function renderTagHierarchyTree() {
  if (!el.tagHierarchyTreeList) return;
  el.tagHierarchyTreeList.replaceChildren();

  const byId = new Map(state.tags.map((t) => [Number(t.id), t]));
  const query = el.tagConfigSearch ? el.tagConfigSearch.value.trim().toLocaleLowerCase() : "";
  const filterMode = el.tagConfigFilter ? el.tagConfigFilter.value : "all";

  function tagMatches(t) {
    if (query) {
      const hay = `${t.name} ${t.full_path || ""} ${t.abbreviation || ""}`.toLocaleLowerCase();
      if (!hay.includes(query)) return false;
    }
    if (filterMode === "prioritized") return t.priority !== null && t.priority !== undefined;
    if (filterMode === "unprioritized") return t.priority === null || t.priority === undefined;
    if (filterMode === "collections") return Boolean(t.is_collection);
    if (filterMode === "relationships") return Boolean(t.is_relationship || t.is_system);
    if (filterMode === "roots") return t.parent_id === null || t.parent_id === undefined;
    if (filterMode === "children") return t.parent_id !== null && t.parent_id !== undefined;
    return true;
  }

  const childrenByParent = new Map();
  state.tags.forEach((t) => {
    const pid = t.parent_id !== null && t.parent_id !== undefined && byId.has(Number(t.parent_id))
      ? Number(t.parent_id)
      : null;
    if (!childrenByParent.has(pid)) childrenByParent.set(pid, []);
    childrenByParent.get(pid).push(t);
  });

  const keepMemo = new Map();
  function subtreeVisible(tid) {
    if (keepMemo.has(tid)) return keepMemo.get(tid);
    const node = byId.get(tid);
    if (!node) return false;
    let ok = tagMatches(node);
    for (const c of childrenByParent.get(tid) || []) {
      if (subtreeVisible(Number(c.id))) ok = true;
    }
    keepMemo.set(tid, ok);
    return ok;
  }

  const flattened = [];
  function walk(node, depth) {
    const tid = Number(node.id);
    if (!subtreeVisible(tid)) return;
    flattened.push({ node, depth });
    if (state.tagGraph.collapsedIds.has(tid)) return;
    const kids = sortTagsArray(childrenByParent.get(tid) || []);
    kids.forEach((k) => walk(k, Math.min(depth + 1, 4)));
  }

  sortTagsArray(childrenByParent.get(null) || []).forEach((r) => walk(r, 0));

  if (flattened.length === 0) {
    const emp = document.createElement("div");
    emp.className = "tag-list-empty";
    emp.textContent = "No tags match the active filter.";
    el.tagHierarchyTreeList.append(emp);
    return;
  }

  const isPrioritySort = (state.config.tag_sort_by || "name") === "priority";

  flattened.forEach(({ node, depth }) => {
    const tid = Number(node.id);
    const row = document.createElement("div");
    row.className = `tag-tree-node-row tag-tree-depth-${depth}`;
    row.draggable = !Boolean(node.is_system || node.is_relationship);
    row.dataset.tagId = String(tid);

    row.addEventListener("dragstart", (ev) => {
      state.tagGraph.draggedTagId = tid;
      row.classList.add("is-dragging");
      if (ev.dataTransfer) {
        ev.dataTransfer.effectAllowed = "move";
        ev.dataTransfer.setData("text/plain", String(tid));
      }
    });
    row.addEventListener("dragend", () => {
      state.tagGraph.draggedTagId = null;
      row.classList.remove("is-dragging");
      document.querySelectorAll(".is-drop-valid, .is-drop-invalid").forEach((n) => {
        n.classList.remove("is-drop-valid", "is-drop-invalid");
      });
    });
    row.addEventListener("dragover", (ev) => {
      const draggedId = state.tagGraph.draggedTagId;
      if (!draggedId || draggedId === tid) return;
      ev.preventDefault();
      const invalid = isTagDescendantOrSelf(draggedId, tid);
      row.classList.toggle("is-drop-invalid", invalid);
      row.classList.toggle("is-drop-valid", !invalid);
      if (ev.dataTransfer) {
        ev.dataTransfer.dropEffect = invalid ? "none" : "move";
      }
    });
    row.addEventListener("dragleave", () => {
      row.classList.remove("is-drop-valid", "is-drop-invalid");
    });
    row.addEventListener("drop", async (ev) => {
      ev.preventDefault();
      row.classList.remove("is-drop-valid", "is-drop-invalid");
      const draggedId = state.tagGraph.draggedTagId || Number(ev.dataTransfer?.getData("text/plain") || 0);
      if (!draggedId || draggedId === tid) return;
      if (isTagDescendantOrSelf(draggedId, tid)) {
        showToast("Cycle blocked: cannot nest a parent tag inside its own descendant.", true);
        return;
      }
      if (ev.shiftKey && isPrioritySort) {
        await reorderPriorityViaDrag(draggedId, tid);
      } else {
        await reparentTagViaGraph(draggedId, tid);
      }
    });

    const left = document.createElement("div");
    left.className = "tag-tree-left";

    const grip = document.createElement("span");
    grip.className = "tag-drag-grip";
    grip.textContent = "⋮⋮";
    grip.title = "Drag onto another tag to nest as child (or hold Shift in Priority sort to reorder priority)";
    left.append(grip);

    const kids = childrenByParent.get(tid) || [];
    if (kids.length > 0) {
      const twisty = document.createElement("button");
      twisty.type = "button";
      twisty.className = "sl-twisty-btn";
      const collapsed = state.tagGraph.collapsedIds.has(tid);
      twisty.textContent = collapsed ? "▸" : "▾";
      twisty.addEventListener("click", (e) => {
        e.stopPropagation();
        if (state.tagGraph.collapsedIds.has(tid)) state.tagGraph.collapsedIds.delete(tid);
        else state.tagGraph.collapsedIds.add(tid);
        renderTagHierarchyTree();
      });
      left.append(twisty);
    } else {
      const sp = document.createElement("span");
      sp.className = "sl-twisty-spacer";
      left.append(sp);
    }

    const nameEl = document.createElement("strong");
    const prefix = node.is_system ? "🔒 " : (node.is_relationship ? "🤝 " : (node.is_collection ? "❖ " : "# "));
    nameEl.textContent = `${prefix}${node.name}`;
    left.append(nameEl);
    if (node.abbreviation && typeof createTagAbbrevBadgeElement === "function") {
      const abBadge = createTagAbbrevBadgeElement(node);
      if (abBadge) left.append(abBadge);
    }
    if (typeof createTagRelatedBadgeElement === "function") {
      const relPeerBadge = createTagRelatedBadgeElement(node);
      if (relPeerBadge) left.append(relPeerBadge);
    }


    if (kids.length > 0) {
      const kPill = document.createElement("span");
      kPill.className = "rename-status-pill";
      kPill.textContent = `${kids.length} child`;
      left.append(kPill);
    }

    const right = document.createElement("div");
    right.className = "cfg-row-actions";

    if (isPrioritySort && node.priority !== null && node.priority !== undefined) {
      const shiftUpBtn = document.createElement("button");
      shiftUpBtn.type = "button";
      shiftUpBtn.className = "mini-button";
      shiftUpBtn.textContent = "↑ Prio";
      shiftUpBtn.title = "Raise priority (insert earlier)";
      shiftUpBtn.addEventListener("click", async () => {
        const nextP = Math.max(0, Number(node.priority) - 1);
        await api("/api/tags/priorities", {
          method: "POST",
          body: { mode: "insert_shift", tag_id: tid, desired_priority: nextP, direction: "down" },
        });
        await loadTags();
      });
      right.append(shiftUpBtn);
    }

    const filesBtn = document.createElement("button");
    filesBtn.type = "button";
    filesBtn.className = "cfg-files-btn";
    filesBtn.textContent = `${Number(node.usage_count || 0).toLocaleString()} files`;
    filesBtn.addEventListener("click", () => navigateToTagInLibrary(tid));

    const editBtn = document.createElement("button");
    editBtn.type = "button";
    editBtn.className = "mini-button";
    editBtn.textContent = "Edit";
    editBtn.addEventListener("click", () => openTagInEditor(tid));

    if (node.is_system) {
      right.append(filesBtn);
    } else {
      right.append(filesBtn, editBtn);
    }
    if (!node.is_system && !node.is_relationship && node.parent_id !== null && node.parent_id !== undefined) {
      const rootBtn = document.createElement("button");
      rootBtn.type = "button";
      rootBtn.className = "mini-button";
      rootBtn.textContent = "⬆ Root";
      rootBtn.title = "Detach from parent and promote to Top-Level Root";
      rootBtn.addEventListener("click", () => reparentTagViaGraph(tid, null));
      right.append(rootBtn);
    }

    row.append(left, right);
    el.tagHierarchyTreeList.append(row);
  });
}

// -------------------------------------------------------------------------
// Feature F-28: Interactive Local SVG Anansi "Web View" Relationship Graph
// -------------------------------------------------------------------------

function applyWebViewBox() {
  if (!el.tagWebSvg) return;
  const z = Math.max(0.4, Math.min(2.6, Number(state.tagGraph.zoom) || 1));
  const w = 1120 / z;
  const h = 840 / z;
  const x = -w / 2 + (Number(state.tagGraph.panX) || 0);
  const y = -h / 2 + (Number(state.tagGraph.panY) || 0);
  el.tagWebSvg.setAttribute("viewBox", `${x.toFixed(1)} ${y.toFixed(1)} ${w.toFixed(1)} ${h.toFixed(1)}`);
}

function collectTagLineageIds(focusTagId) {
  const lineage = new Set();
  if (!focusTagId) return lineage;
  const obj = state.tags.find((t) => Number(t.id) === Number(focusTagId));
  if (!obj) return lineage;
  lineage.add(Number(obj.id));
  (obj.ancestor_ids || []).forEach((aid) => lineage.add(Number(aid)));
  (obj.descendant_ids || []).forEach((did) => lineage.add(Number(did)));
  if (state.tagGraph.showRelatedEdges !== false) {
    (obj.related_tag_ids || []).forEach((rid) => lineage.add(Number(rid)));
  }
  return lineage;
}

function toggleTagWebRelatedArcs() {
  state.tagGraph.showRelatedEdges = state.tagGraph.showRelatedEdges === false;
  if (el.tagWebShowRelatedBtn) {
    const on = state.tagGraph.showRelatedEdges !== false;
    el.tagWebShowRelatedBtn.classList.toggle("active", on);
    el.tagWebShowRelatedBtn.setAttribute("aria-pressed", String(on));
  }
  renderTagWebGraph();
}

function renderTagWebInspector() {
  if (!el.tagWebInspector) return;
  const selId = state.tagGraph.selectedNodeId;
  const tagObj = selId ? state.tags.find((t) => Number(t.id) === Number(selId)) : null;
  if (!tagObj) {
    el.tagWebInspector.hidden = true;
    if (el.tagWebPromoteRootBtn) el.tagWebPromoteRootBtn.hidden = true;
    return;
  }

  el.tagWebInspector.hidden = false;
  const lockHierarchy = Boolean(tagObj.is_system || tagObj.is_relationship);
  if (el.tagWebPromoteRootBtn) {
    el.tagWebPromoteRootBtn.hidden = lockHierarchy || tagObj.parent_id === null || tagObj.parent_id === undefined;
  }
  el.tagWebInspEyebrow.textContent = tagObj.is_system
    ? "🔒 SYSTEM RELATIONSHIPS PARENT"
    : (tagObj.is_relationship ? "🤝 RELATIONSHIP TAG NODE" : (tagObj.is_collection ? "❖ COLLECTION HUB NODE" : "# TAG NODE"));
  el.tagWebInspTitle.textContent = tagObj.full_path || tagObj.name;
  const prioTxt = tagObj.priority !== null && tagObj.priority !== undefined ? `Priority #${tagObj.priority}` : "Priority unset";
  const relCnt = Array.isArray(tagObj.related_tags) ? tagObj.related_tags.length : 0;
  el.tagWebInspMeta.textContent = `${Number(tagObj.usage_count || 0).toLocaleString()} files · ${prioTxt} · ${tagObj.child_count || 0} child(ren) · ${relCnt} related`;
  if (el.tagWebInspCollectionBtn) el.tagWebInspCollectionBtn.hidden = Boolean(tagObj.is_system);
  if (el.tagWebInspEditBtn) el.tagWebInspEditBtn.hidden = Boolean(tagObj.is_system);
  el.tagWebInspDetachBtn.hidden = lockHierarchy || tagObj.parent_id === null || tagObj.parent_id === undefined;

  if (el.tagWebInspRelatedSection && el.tagWebInspRelatedChips && el.tagWebInspRelatedSelect) {
    el.tagWebInspRelatedSection.hidden = Boolean(tagObj.is_system);
    if (!tagObj.is_system) {
      const linkedIds = new Set((tagObj.related_tag_ids || []).map(Number));
      if (typeof populateRelatedTagSelect === "function") {
        populateRelatedTagSelect(el.tagWebInspRelatedSelect, tagObj.id, linkedIds);
      }
      el.tagWebInspRelatedChips.replaceChildren();
      const peers = Array.isArray(tagObj.related_tags) ? tagObj.related_tags : [];
      if (peers.length === 0) {
        const emp = document.createElement("span");
        emp.className = "media-path";
        emp.textContent = "None linked yet.";
        el.tagWebInspRelatedChips.append(emp);
      } else {
        peers.forEach((peer) => {
          const wrap = document.createElement("span");
          wrap.className = "related-peer-chip-wrap";
          const jumpBtn = document.createElement("button");
          jumpBtn.type = "button";
          jumpBtn.className = "related-peer-jump-btn";
          jumpBtn.textContent = `⇄ ${peer.name}`;
          jumpBtn.title = `Select peer node “${peer.name}” in Web View`;
          jumpBtn.addEventListener("click", () => {
            state.tagGraph.selectedNodeId = Number(peer.id);
            renderTagWebGraph();
          });
          const unlinkBtn = document.createElement("button");
          unlinkBtn.type = "button";
          unlinkBtn.className = "related-peer-unlink-btn";
          unlinkBtn.textContent = "×";
          unlinkBtn.title = `Unlink “${peer.name}”`;
          unlinkBtn.addEventListener("click", () => {
            if (typeof toggleSingleTagRelation === "function") {
              toggleSingleTagRelation(tagObj.id, peer.id, false);
            }
          });
          wrap.append(jumpBtn, unlinkBtn);
          el.tagWebInspRelatedChips.append(wrap);
        });
      }
    }
  }
}

function renderTagWebGraph() {
  const svg = el.tagWebSvg;
  if (!svg) return;
  svg.replaceChildren();
  applyWebViewBox();

  const tags = state.tags || [];
  if (tags.length === 0) {
    svg.append(tagSvgEl("text", { x: 0, y: 0, fill: "#9ba5b5", "font-size": 14, "text-anchor": "middle" }, "Create tags to weave your Anansi relationship web."));
    renderTagWebInspector();
    return;
  }

  // Defs: arrowhead marker for directed parent -> child silk threads
  const defs = tagSvgEl("defs");
  const mk = tagSvgEl("marker", { id: "anansiWebArrow", markerWidth: 7, markerHeight: 7, refX: 6, refY: 3.5, orient: "auto" });
  mk.append(tagSvgEl("polygon", { points: "0,0.5 6.5,3.5 0,6.5", fill: "#8b9cff" }));
  const mkGold = tagSvgEl("marker", { id: "anansiWebArrowGold", markerWidth: 7, markerHeight: 7, refX: 6, refY: 3.5, orient: "auto" });
  mkGold.append(tagSvgEl("polygon", { points: "0,0.5 6.5,3.5 0,6.5", fill: "#f0b965" }));
  defs.append(mk, mkGold);
  svg.append(defs);

  // 1. Spider-web concentric silk rings & radial anchor spokes
  const webBg = tagSvgEl("g");
  [135, 250, 365, 480].forEach((r) => {
    webBg.append(tagSvgEl("circle", {
      cx: 0, cy: 0, r,
      fill: "none",
      stroke: "#232c3e",
      "stroke-width": 1,
      "stroke-dasharray": "4 6",
    }));
  });
  for (let i = 0; i < 12; i += 1) {
    const ang = (i * Math.PI) / 6;
    webBg.append(tagSvgEl("line", {
      x1: 0, y1: 0,
      x2: Math.round(Math.cos(ang) * 510),
      y2: Math.round(Math.sin(ang) * 510),
      stroke: "#1c2333",
      "stroke-width": 1,
    }));
  }
  // Center Anansi weaver medallion
  webBg.append(tagSvgEl("circle", { cx: 0, cy: 0, r: 22, fill: "#161b26", stroke: "#3c4866", "stroke-width": 1.5 }));
  webBg.append(tagSvgEl("text", { x: 0, y: 4, fill: "#8b9cff", "font-size": 10, "font-weight": 800, "text-anchor": "middle" }, "anansi"));
  svg.append(webBg);

  // 2. Deterministic radial layout by hierarchy depth
  const byId = new Map(tags.map((t) => [Number(t.id), t]));
  const childrenMap = new Map();
  tags.forEach((t) => {
    const pid = t.parent_id !== null && t.parent_id !== undefined && byId.has(Number(t.parent_id))
      ? Number(t.parent_id)
      : null;
    if (!childrenMap.has(pid)) childrenMap.set(pid, []);
    childrenMap.get(pid).push(t);
  });

  const positions = new Map();
  const roots = sortTagsArray(childrenMap.get(null) || []);

  function subtreeWeight(tid) {
    const kids = childrenMap.get(tid) || [];
    if (kids.length === 0) return 1;
    return kids.reduce((acc, k) => acc + subtreeWeight(Number(k.id)), 0);
  }

  const totalWeight = Math.max(1, roots.reduce((acc, r) => acc + subtreeWeight(Number(r.id)), 0));
  const RING_RADII = [135, 250, 365, 470];

  function layoutSubtree(node, depth, aStart, aEnd) {
    const tid = Number(node.id);
    const midAngle = (aStart + aEnd) / 2;
    const radius = RING_RADII[Math.min(depth, RING_RADII.length - 1)];
    const x = Math.cos(midAngle) * radius;
    const y = Math.sin(midAngle) * radius;
    const nodeRadius = Math.min(28, Math.max(15, 15 + Math.round(Math.sqrt(Number(node.usage_count) || 0) * 2.2)));
    positions.set(tid, { x, y, r: nodeRadius, node });

    const kids = sortTagsArray(childrenMap.get(tid) || []);
    if (kids.length === 0) return;
    const wSum = kids.reduce((acc, k) => acc + subtreeWeight(Number(k.id)), 0);
    let cursor = aStart;
    kids.forEach((kid) => {
      const kw = subtreeWeight(Number(kid.id));
      const span = ((aEnd - aStart) * kw) / wSum;
      layoutSubtree(kid, depth + 1, cursor, cursor + span);
      cursor += span;
    });
  }

  let angleCursor = -Math.PI / 2;
  roots.forEach((rootNode) => {
    const rw = subtreeWeight(Number(rootNode.id));
    const span = (Math.PI * 2 * rw) / totalWeight;
    layoutSubtree(rootNode, 0, angleCursor, angleCursor + span);
    angleCursor += span;
  });
  state.tagGraph.nodePositions = positions;

  const focusId = state.tagGraph.hoverNodeId || state.tagGraph.selectedNodeId;
  const lineageSet = collectTagLineageIds(focusId);
  const searchQ = el.tagConfigSearch ? el.tagConfigSearch.value.trim().toLocaleLowerCase() : "";

  const edgesGroup = tagSvgEl("g");
  const relatedArcsGroup = tagSvgEl("g", { id: "tagWebRelatedArcsGroup" });
  const nodesGroup = tagSvgEl("g");

  // 3. Draw directed parent -> child silk threads
  positions.forEach(({ x: cx, y: cy, r: cr, node }) => {
    const pid = node.parent_id !== null && node.parent_id !== undefined ? Number(node.parent_id) : null;
    if (pid === null || !positions.has(pid)) return;
    const parentPos = positions.get(pid);
    const dx = cx - parentPos.x;
    const dy = cy - parentPos.y;
    const dist = Math.max(1, Math.hypot(dx, dy));
    const ux = dx / dist;
    const uy = dy / dist;

    const x1 = parentPos.x + ux * parentPos.r;
    const y1 = parentPos.y + uy * parentPos.r;
    const x2 = cx - ux * (cr + 3);
    const y2 = cy - uy * (cr + 3);

    const highlighted = focusId && lineageSet.has(pid) && lineageSet.has(Number(node.id));
    edgesGroup.append(tagSvgEl("line", {
      x1: x1.toFixed(1),
      y1: y1.toFixed(1),
      x2: x2.toFixed(1),
      y2: y2.toFixed(1),
      stroke: highlighted ? "#f0b965" : "#5e72d9",
      "stroke-width": highlighted ? 2.4 : 1.5,
      "stroke-opacity": focusId && !highlighted ? "0.2" : "0.85",
      "marker-end": highlighted ? "url(#anansiWebArrowGold)" : "url(#anansiWebArrow)",
    }));
  });

  // 3b. Draw curved dashed Peer Related-Tag silk arcs (Feature F-77: US-77.2)
  if (state.tagGraph.showRelatedEdges !== false) {
    const drawnPairs = new Set();
    positions.forEach((posA, tidA) => {
      (posA.node.related_tag_ids || []).forEach((rawB) => {
        const tidB = Number(rawB);
        if (!positions.has(tidB) || tidA === tidB) return;
        const pairKey = tidA < tidB ? `${tidA}_${tidB}` : `${tidB}_${tidA}`;
        if (drawnPairs.has(pairKey)) return;
        drawnPairs.add(pairKey);

        const posB = positions.get(tidB);
        const dx = posB.x - posA.x;
        const dy = posB.y - posA.y;
        const dist = Math.max(1, Math.hypot(dx, dy));
        const nx = -dy / dist;
        const ny = dx / dist;
        const midX = (posA.x + posB.x) / 2;
        const midY = (posA.y + posB.y) / 2;
        const bow = Math.min(72, Math.max(24, dist * 0.18));
        const ctrlX = midX + nx * bow;
        const ctrlY = midY + ny * bow;

        const isRelHighlighted = focusId && (Number(focusId) === tidA || Number(focusId) === tidB);
        const cls = `tag-web-related-arc${isRelHighlighted ? " is-highlighted" : (focusId ? " is-dimmed" : "")}`;
        const arcPath = tagSvgEl("path", {
          d: `M ${posA.x.toFixed(1)} ${posA.y.toFixed(1)} Q ${ctrlX.toFixed(1)} ${ctrlY.toFixed(1)} ${posB.x.toFixed(1)} ${posB.y.toFixed(1)}`,
          class: cls,
          "data-pair-key": pairKey,
        });
        arcPath.append(tagSvgEl("title", {}, `Related tags: ${posA.node.name} ↔ ${posB.node.name}`));
        relatedArcsGroup.append(arcPath);
      });
    });
  }

  // 4. Draw interactive Tag & Collection Hub nodes
  positions.forEach(({ x, y, r, node }) => {
    const tid = Number(node.id);
    const inLineage = !focusId || lineageSet.has(tid);
    const matchesSearch = searchQ && (`${node.name} ${node.full_path || ""}`.toLocaleLowerCase().includes(searchQ));
    const isSelected = Number(state.tagGraph.selectedNodeId) === tid;
    const isDropTarget = Number(state.tagGraph.dropTargetNodeId) === tid;
    const draggedId = state.tagGraph.draggingNodeId;
    const dropInvalid = isDropTarget && draggedId && isTagDescendantOrSelf(draggedId, tid);

    let ringStroke = node.is_collection ? "#f0b965" : "#8b9cff";
    if (isDropTarget) ringStroke = dropInvalid ? "#ef8d93" : "#75d7ae";
    else if (isSelected || matchesSearch) ringStroke = "#ffffff";

    const g = tagSvgEl("g", {
      class: "tag-web-node",
      transform: `translate(${x.toFixed(1)}, ${y.toFixed(1)})`,
      opacity: inLineage ? "1" : "0.26",
    });

    g.addEventListener("mouseenter", () => {
      if (!state.tagGraph.draggingNodeId && state.tagGraph.hoverNodeId !== tid) {
        state.tagGraph.hoverNodeId = tid;
        renderTagWebGraph();
      }
    });
    g.addEventListener("mouseleave", () => {
      if (!state.tagGraph.draggingNodeId && state.tagGraph.hoverNodeId === tid) {
        state.tagGraph.hoverNodeId = null;
        renderTagWebGraph();
      }
    });
    g.addEventListener("pointerdown", (ev) => {
      ev.stopPropagation();
      state.tagGraph.selectedNodeId = tid;
      if (ev.shiftKey) {
        // Shift + Drag node onto another node in Web View to reparent!
        state.tagGraph.draggingNodeId = tid;
        el.tagWebStatusLabel.textContent = `Linking “${node.name}” → release over a target parent node…`;
      }
      renderTagWebInspector();
    });
    g.addEventListener("pointerenter", () => {
      if (state.tagGraph.draggingNodeId && state.tagGraph.draggingNodeId !== tid) {
        state.tagGraph.dropTargetNodeId = tid;
        renderTagWebGraph();
      }
    });
    g.addEventListener("pointerup", async (ev) => {
      ev.stopPropagation();
      const srcId = state.tagGraph.draggingNodeId;
      state.tagGraph.draggingNodeId = null;
      state.tagGraph.dropTargetNodeId = null;
      if (srcId && srcId !== tid) {
        el.tagWebStatusLabel.textContent = "Drag background to pan · Scroll to zoom · Shift+Drag node onto another to reparent";
        await reparentTagViaGraph(srcId, tid);
      } else {
        state.tagGraph.selectedNodeId = tid;
        renderTagWebGraph();
      }
    });

    g.append(tagSvgEl("circle", {
      class: "tag-web-node-ring",
      cx: 0, cy: 0, r,
      fill: node.is_collection ? "#262015" : "#182030",
      stroke: ringStroke,
      "stroke-width": isSelected || isDropTarget ? 2.8 : 1.8,
    }));

    const glyph = node.is_system ? "🔒" : (node.is_relationship ? "🤝" : (node.is_collection ? "❖" : "#"));
    g.append(tagSvgEl("text", {
      x: 0, y: 4,
      fill: node.is_collection ? "#ffe1a6" : "#cdd7ff",
      "font-size": 9.5,
      "font-weight": 800,
      "text-anchor": "middle",
    }, glyph));

    const labelText = node.name.length > 18 ? `${node.name.slice(0, 17)}…` : node.name;
    g.append(tagSvgEl("text", {
      x: 0, y: r + 13,
      fill: "#e6ecf8",
      "font-size": 10,
      "font-weight": node.is_collection ? 800 : 650,
      "text-anchor": "middle",
    }, labelText));

    g.append(tagSvgEl("title", {}, `${node.full_path || node.name}\nFiles: ${node.usage_count || 0}\nClick to inspect · Shift+Drag onto another node to reparent`));
    nodesGroup.append(g);
  });

  svg.append(edgesGroup, relatedArcsGroup, nodesGroup);
  renderTagWebInspector();
}
