/* static/js/22_relationships.js — Manual People-Groups & Canonical `Rel-<Group 1>/<Group 2>` Manager (Feature F-73: Zero Facial Recognition) */
"use strict";

function computeCanonicalRelPreviewFromGroupNames(namesList) {
  const uniqueByLower = new Map();
  (namesList || []).forEach((raw) => {
    const clean = String(raw || "").trim().replace(/\s+/g, " ");
    if (!clean) return;
    const key = clean.toLowerCase();
    if (!uniqueByLower.has(key)) uniqueByLower.set(key, clean);
  });
  const sorted = [...uniqueByLower.values()].sort((a, b) => {
    const cmp = a.toLowerCase().localeCompare(b.toLowerCase());
    return cmp !== 0 ? cmp : a.localeCompare(b);
  });
  if (sorted.length < 2) return "";
  return `Rel-${sorted.join("/")}`;
}

function applyRelationshipsPayloadToState(payload) {
  if (!payload) return;
  state.relationships.systemTag = payload.system_tag || null;
  state.relationships.groups = Array.isArray(payload.groups) ? payload.groups : [];
  state.relationships.list = Array.isArray(payload.relationships) ? payload.relationships : [];

  // Prune any deselected/deleted group IDs from all 3 compose selections
  const validGids = new Set(state.relationships.groups.map((g) => Number(g.id)));
  [
    state.relationships.selectedGroupIds,
    state.relationships.weaverSelectedGroupIds,
    state.relationships.modalSelectedGroupIds,
  ].forEach((setObj) => {
    if (!setObj) return;
    [...setObj].forEach((gid) => {
      if (!validGids.has(Number(gid))) setObj.delete(gid);
    });
  });

  renderRelationshipsManagerCard();
  renderWeaverRelationshipsPanel();
  renderMiniPlayerRelationshipsSection();
}

async function loadRelationshipsData() {
  try {
    const data = await api("/api/relationships");
    applyRelationshipsPayloadToState(data);
    return data;
  } catch (err) {
    showToast(err.message, true);
    return null;
  }
}

function syncRelationshipComposePreview() {
  if (!el.relCanonicalPreviewCode || !el.relCreateRelationshipBtn || !el.relClearSelectionBtn) return;
  const byId = new Map((state.relationships.groups || []).map((g) => [Number(g.id), g]));
  const pickedNames = [...state.relationships.selectedGroupIds]
    .map((gid) => byId.get(Number(gid))?.name)
    .filter(Boolean);

  const preview = computeCanonicalRelPreviewFromGroupNames(pickedNames);
  if (preview) {
    el.relCanonicalPreviewCode.textContent = preview;
    setButtonDisabled(el.relCreateRelationshipBtn, false);
  } else {
    el.relCanonicalPreviewCode.textContent = pickedNames.length === 1
      ? `${pickedNames[0]} + pick 1 more group…`
      : "Select 2+ groups…";
    setButtonDisabled(el.relCreateRelationshipBtn, true);
  }
  setButtonDisabled(el.relClearSelectionBtn, state.relationships.selectedGroupIds.size === 0);
}

function resetRelGroupEditForm() {
  state.relationships.editingGroupId = null;
  if (el.relGroupNameInput) {
    el.relGroupNameInput.value = "";
    el.relGroupNameInput.placeholder = "New group (e.g. band, cheerleaders)…";
  }
  if (el.relGroupSaveBtn) el.relGroupSaveBtn.textContent = "+ Group";
  if (el.relGroupCancelEditBtn) el.relGroupCancelEditBtn.hidden = true;
}

function beginEditPeopleGroup(grp) {
  if (!grp || !el.relGroupNameInput) return;
  state.relationships.editingGroupId = Number(grp.id);
  el.relGroupNameInput.value = grp.name;
  el.relGroupSaveBtn.textContent = "Save Group";
  if (el.relGroupCancelEditBtn) el.relGroupCancelEditBtn.hidden = false;
  el.relGroupNameInput.focus();
  el.relGroupNameInput.select();
}

function renderRelationshipsManagerCard() {
  if (!el.relManagerCard) return;
  const groups = state.relationships.groups || [];
  const rels = state.relationships.list || [];
  const sysTag = state.relationships.systemTag;

  if (el.relSystemTagBadge) {
    el.relSystemTagBadge.textContent = sysTag
      ? `🔒 Parent: ${sysTag.name} (${rels.length})`
      : "🔒 Parent: Relationships";
  }
  if (el.relGroupsCountBadge) el.relGroupsCountBadge.textContent = String(groups.length);
  if (el.relDefsCountBadge) el.relDefsCountBadge.textContent = String(rels.length);

  // 1. Render Manual Groups Chips (click chip to select/deselect for composing a relationship!)
  if (el.relGroupsChipsList) {
    el.relGroupsChipsList.replaceChildren();
    if (groups.length === 0) {
      const emp = document.createElement("div");
      emp.className = "tag-list-empty";
      emp.textContent = "Add at least two manual groups above (e.g. band and cheerleaders).";
      el.relGroupsChipsList.append(emp);
    } else {
      groups.forEach((grp) => {
        const gid = Number(grp.id);
        const isSel = state.relationships.selectedGroupIds.has(gid);
        const wrap = document.createElement("div");
        wrap.className = `rel-group-chip-wrap${isSel ? " is-selected" : ""}`;

        const toggleBtn = document.createElement("button");
        toggleBtn.type = "button";
        toggleBtn.className = "rel-group-toggle-btn";
        toggleBtn.setAttribute("aria-pressed", String(isSel));
        toggleBtn.textContent = `${isSel ? "✓ " : "👥 "}${grp.name}`;
        toggleBtn.title = `Click to ${isSel ? "remove" : "include"} “${grp.name}” in relationship (${grp.relationship_count} rels · ${grp.media_count} files)`;
        toggleBtn.addEventListener("click", () => {
          if (state.relationships.selectedGroupIds.has(gid)) {
            state.relationships.selectedGroupIds.delete(gid);
          } else {
            state.relationships.selectedGroupIds.add(gid);
          }
          renderRelationshipsManagerCard();
        });

        const editBtn = document.createElement("button");
        editBtn.type = "button";
        editBtn.className = "rel-group-icon-btn";
        editBtn.textContent = "✎";
        editBtn.title = `Rename group “${grp.name}” (re-sorts all linked Rel-* tags alphabetically)`;
        editBtn.setAttribute("aria-label", `Rename group ${grp.name}`);
        editBtn.addEventListener("click", () => beginEditPeopleGroup(grp));

        const delBtn = document.createElement("button");
        delBtn.type = "button";
        delBtn.className = "rel-group-icon-btn";
        delBtn.textContent = "×";
        delBtn.title = `Delete group “${grp.name}”`;
        delBtn.setAttribute("aria-label", `Delete group ${grp.name}`);
        delBtn.addEventListener("click", () => requestDeletePeopleGroup(grp, delBtn));

        wrap.append(toggleBtn, editBtn, delBtn);
        el.relGroupsChipsList.append(wrap);
      });
    }
  }

  syncRelationshipComposePreview();

  // 2. Render Configured `Rel-*` Relationship Definitions
  if (el.relDefinitionsList) {
    el.relDefinitionsList.replaceChildren();
    if (rels.length === 0) {
      const emp = document.createElement("div");
      emp.className = "media-path";
      emp.textContent = "No relationships created yet. Click 2+ group chips above to create a Rel-* tag.";
      el.relDefinitionsList.append(emp);
    } else {
      rels.forEach((rel) => {
        const row = document.createElement("div");
        row.className = "rel-def-row";

        const main = document.createElement("div");
        main.className = "rel-def-main";
        const nm = document.createElement("div");
        nm.className = "rel-def-name";
        nm.textContent = `🤝 ${rel.canonical_name}`;
        const sub = document.createElement("div");
        sub.className = "rel-def-sub";
        sub.textContent = `Groups: ${(rel.group_names || []).join(" ↔ ")} · ${Number(rel.usage_count || 0).toLocaleString()} file(s)`;
        main.append(nm, sub);

        const actions = document.createElement("div");
        actions.className = "cfg-row-actions";

        const browseBtn = document.createElement("button");
        browseBtn.type = "button";
        browseBtn.className = "mini-button";
        browseBtn.textContent = "▦ Browse";
        browseBtn.title = `Browse media tagged “${rel.canonical_name}” in Library`;
        browseBtn.addEventListener("click", () => navigateToTagInLibrary(rel.tag_id));

        const delBtn = document.createElement("button");
        delBtn.type = "button";
        delBtn.className = "mini-button";
        delBtn.textContent = "×";
        delBtn.title = `Delete relationship tag “${rel.canonical_name}”`;
        delBtn.setAttribute("aria-label", `Delete relationship ${rel.canonical_name}`);
        delBtn.addEventListener("click", () => requestDeleteRelationshipDef(rel, delBtn));

        actions.append(browseBtn, delBtn);
        row.append(main, actions);
        el.relDefinitionsList.append(row);
      });
    }
  }
}

async function submitRelGroupForm(ev) {
  if (ev) ev.preventDefault();
  if (!el.relGroupNameInput) return;
  const rawName = el.relGroupNameInput.value.trim();
  if (!rawName) {
    el.relGroupNameInput.focus();
    return;
  }
  if (el.relManagerMessage) el.relManagerMessage.textContent = "";

  try {
    if (state.relationships.editingGroupId !== null) {
      const gid = state.relationships.editingGroupId;
      const res = await api(`/api/relationships/groups/${gid}/update`, {
        method: "POST",
        body: { name: rawName },
      });
      resetRelGroupEditForm();
      applyRelationshipsPayloadToState(res);
      await Promise.all([loadTags(), refreshStats()]);
      if (state.currentMedia) await loadMedia(state.currentMedia.id);
      const syncNote = Array.isArray(res.updated_relationships) && res.updated_relationships.length > 0
        ? ` (re-sorted ${res.updated_relationships.join(", ")})`
        : "";
      showToast(`Renamed group to “${rawName}”${syncNote}`);
    } else {
      const res = await api("/api/relationships/groups", {
        method: "POST",
        body: { name: rawName },
      });
      resetRelGroupEditForm();
      if (res.group?.id) {
        state.relationships.selectedGroupIds.add(Number(res.group.id));
      }
      applyRelationshipsPayloadToState(res);
      showToast(`Added manual group “${res.group.name}”`);
    }
  } catch (err) {
    if (el.relManagerMessage) el.relManagerMessage.textContent = err.message;
    else showToast(err.message, true);
  }
}

function requestDeletePeopleGroup(grp, triggerEl = null) {
  const relNote = grp.relationship_count > 0
    ? ` It is currently part of ${grp.relationship_count} relationship(s), which will be updated or removed automatically.`
    : "";
  openConfirmModal({
    title: `Delete group “${grp.name}”?`,
    description: `Remove manual group “${grp.name}”?${relNote}`,
    confirmLabel: "Delete Group",
    triggerEl,
    onConfirm: async () => {
      try {
        const res = await api(`/api/relationships/groups/${grp.id}/delete`, {
          method: "POST",
          body: {},
        });
        if (state.relationships.editingGroupId === Number(grp.id)) resetRelGroupEditForm();
        applyRelationshipsPayloadToState(res);
        await Promise.all([loadTags(), refreshStats()]);
        if (state.currentMedia) await loadMedia(state.currentMedia.id);
        showToast(`Deleted group “${grp.name}”`);
      } catch (err) {
        showToast(err.message, true);
      }
    },
  });
}

async function createRelationshipFromSelectedGroups() {
  const gids = [...state.relationships.selectedGroupIds].map(Number);
  if (gids.length < 2) {
    showToast("Select at least 2 groups to create a relationship.", true);
    return;
  }
  if (el.relManagerMessage) el.relManagerMessage.textContent = "";
  setButtonDisabled(el.relCreateRelationshipBtn, true);
  try {
    const res = await api("/api/relationships", {
      method: "POST",
      body: { group_ids: gids },
    });
    state.relationships.selectedGroupIds.clear();
    applyRelationshipsPayloadToState(res);
    await Promise.all([loadTags(), refreshStats(), refreshHistoryButtons()]);
    showToast(
      res.created
        ? `Created relationship tag “${res.relationship.canonical_name}” under Relationships`
        : `Relationship “${res.relationship.canonical_name}” already exists`,
    );
  } catch (err) {
    if (el.relManagerMessage) el.relManagerMessage.textContent = err.message;
    else showToast(err.message, true);
  } finally {
    syncRelationshipComposePreview();
  }
}

function requestDeleteRelationshipDef(rel, triggerEl = null) {
  openConfirmModal({
    title: `Delete relationship “${rel.canonical_name}”?`,
    description: `Remove tag “${rel.canonical_name}” from ${Number(rel.usage_count || 0).toLocaleString()} tagged file(s)? Your manual groups (${(rel.group_names || []).join(", ")}) will remain intact.`,
    confirmLabel: "Delete Relationship",
    triggerEl,
    onConfirm: async () => {
      try {
        const res = await api(`/api/relationships/${rel.id}/delete`, {
          method: "POST",
          body: {},
        });
        applyRelationshipsPayloadToState(res);
        await Promise.all([loadTags(), refreshStats()]);
        if (state.currentMedia) await loadMedia(state.currentMedia.id);
        showToast(`Deleted relationship “${rel.canonical_name}”`);
      } catch (err) {
        showToast(err.message, true);
      }
    },
  });
}


// -------------------------------------------------------------------------
// Feature F-74 (M25B): Multi-Grouping Quick Relationship Builder on `▶ Weaver`
// (`See`) and Quick Tag Popup Modal (`#relatedMiniPlayerPopover`)
// -------------------------------------------------------------------------

function isRelationshipTagObj(tagObj) {
  if (!tagObj) return false;
  return Boolean(tagObj.is_relationship || (String(tagObj.name || "").startsWith("Rel-") && String(tagObj.name || "").includes("/")));
}

function toggleWeaverRelBuilderDrawer(forceOpen = null) {
  state.relationships.weaverBuilderOpen = forceOpen !== null
    ? Boolean(forceOpen)
    : !Boolean(state.relationships.weaverBuilderOpen);
  if (el.weaverRelBody) el.weaverRelBody.hidden = !state.relationships.weaverBuilderOpen;
  if (el.weaverRelToggleBtn) {
    const open = state.relationships.weaverBuilderOpen;
    el.weaverRelToggleBtn.classList.toggle("active", open);
    el.weaverRelToggleBtn.setAttribute("aria-expanded", String(open));
    el.weaverRelToggleBtn.textContent = open ? "▾ Builder" : "▸ Builder";
  }
}

function toggleMiniPlayerRelDrawer(forceOpen = null) {
  state.relationships.modalBuilderOpen = forceOpen !== null
    ? Boolean(forceOpen)
    : !Boolean(state.relationships.modalBuilderOpen);
  if (el.miniPlayerRelBody) el.miniPlayerRelBody.hidden = !state.relationships.modalBuilderOpen;
  if (el.miniPlayerRelToggleBtn) {
    const open = state.relationships.modalBuilderOpen;
    el.miniPlayerRelToggleBtn.classList.toggle("active", open);
    el.miniPlayerRelToggleBtn.setAttribute("aria-expanded", String(open));
    el.miniPlayerRelToggleBtn.textContent = open ? "▾ Compose Rel-*" : "▸ Compose Rel-*";
  }
  if (state.relationships.modalBuilderOpen) {
    renderMiniPlayerRelationshipsSection();
  }
}

async function applyRelationshipGroupingToMedia(targetMediaId, {
  groupIds = null,
  tagId = null,
  assigned = true,
} = {}) {
  const mid = Number(targetMediaId);
  if (!mid) {
    showToast("Load a media file first before adding relationship groupings.", true);
    return null;
  }

  const body = { assigned: Boolean(assigned) };
  if (Array.isArray(groupIds) && groupIds.length >= 2) body.group_ids = groupIds.map(Number);
  if (tagId !== null && tagId !== undefined) body.tag_id = Number(tagId);

  const res = await api(`/api/media/${mid}/relationships`, {
    method: "POST",
    body,
  });

  if (Array.isArray(res.all_tags)) {
    state.tags = res.all_tags;
  }
  applyRelationshipsPayloadToState(res);

  const nextMediaTags = Array.isArray(res.tags) ? res.tags : [];
  if (typeof syncUpdatedTagsAcrossClientCaches === "function") {
    syncUpdatedTagsAcrossClientCaches(mid, nextMediaTags, res.rename_plan || null);
  }

  if (state.currentMedia && Number(state.currentMedia.id) === mid) {
    state.currentMedia.tags = nextMediaTags;
    if (res.rename_plan) state.currentMedia.rename_plan = res.rename_plan;
    if (res.thumbnail) {
      Object.assign(state.currentMedia, res.thumbnail);
      if (typeof renderVideoThumbBar === "function") renderVideoThumbBar(state.currentMedia);
    } else if (res.needs_client_thumbnail && state.currentMedia.media_type === "video") {
      if (typeof generateAutomaticMiddleThumbnail === "function") {
        generateAutomaticMiddleThumbnail(mid).catch(() => {});
      }
    }
    renderMediaCaptionAndRenameBar(state.currentMedia);
    renderTagList();
    if (typeof loadRelatedMediaPreview === "function") loadRelatedMediaPreview();
  }

  await Promise.all([refreshStats(), refreshHistoryButtons()]);
  if (state.pageView === "library") renderLibraryGrid(state.library.items);
  else if (state.pageView === "collections") loadCollections().catch(() => {});
  else if (state.pageView === "weaver" && typeof loadAnansiWeaverGraph === "function") {
    await loadAnansiWeaverGraph({ preserveViewport: true });
  }
  if (typeof refreshOpenMiniPlayerComparison === "function") refreshOpenMiniPlayerComparison();
  renderWeaverRelationshipsPanel();
  renderMiniPlayerRelationshipsSection();

  const relLabel = res.tag?.name || res.relationship?.canonical_name || "Rel-*";
  showToast(assigned ? `Applied “${relLabel}”` : `Removed “${relLabel}”`);
  return res;
}

function renderWeaverRelationshipsPanel(media = state.currentMedia) {
  if (!el.weaverRelPanel) return;
  const groups = state.relationships.groups || [];
  const savedRels = state.relationships.list || [];
  const appliedTags = Array.isArray(media?.tags) ? media.tags : [];
  const appliedRels = appliedTags.filter((t) => isRelationshipTagObj(t));
  const appliedTagIds = new Set(appliedTags.map((t) => Number(t.id)));

  if (el.weaverRelAppliedBadge) {
    el.weaverRelAppliedBadge.textContent = String(appliedRels.length);
  }

  // 1. Currently applied `Rel-*` relationship groupings on the active Weaver file
  if (el.weaverRelAppliedList) {
    el.weaverRelAppliedList.replaceChildren();
    if (!media) {
      const hint = document.createElement("span");
      hint.className = "media-path";
      hint.textContent = "Load a file on Weaver to attach relationship groupings.";
      el.weaverRelAppliedList.append(hint);
    } else if (appliedRels.length === 0) {
      const hint = document.createElement("span");
      hint.className = "media-path";
      hint.textContent = "No relationship groupings on this file yet.";
      el.weaverRelAppliedList.append(hint);
    } else {
      appliedRels.forEach((rt) => {
        const rmBtn = document.createElement("button");
        rmBtn.type = "button";
        rmBtn.className = "mini-remove-tag-btn";
        rmBtn.title = `Remove relationship “${rt.name}” from this file`;
        rmBtn.textContent = `🤝 ${rt.name} ×`;
        rmBtn.addEventListener("click", () => {
          applyRelationshipGroupingToMedia(media.id, { tagId: rt.id, assigned: false }).catch((err) =>
            showToast(err.message, true),
          );
        });
        el.weaverRelAppliedList.append(rmBtn);
      });
    }
  }

  // 2. Toggleable Manual Group Chips for Multi-Grouping Composition
  const selSet = state.relationships.weaverSelectedGroupIds;
  if (el.weaverRelGroupChips) {
    el.weaverRelGroupChips.replaceChildren();
    if (groups.length === 0) {
      const emp = document.createElement("span");
      emp.className = "media-path";
      emp.textContent = "Add 2+ manual groups above (e.g. band, cheerleaders) to compose Rel-* tags.";
      el.weaverRelGroupChips.append(emp);
    } else {
      groups.forEach((grp) => {
        const gid = Number(grp.id);
        const isSel = selSet.has(gid);
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = `weaver-rel-group-pill${isSel ? " is-selected" : ""}`;
        btn.setAttribute("aria-pressed", String(isSel));
        btn.textContent = `${isSel ? "✓ " : "＋ "}${grp.name}`;
        btn.addEventListener("click", () => {
          if (selSet.has(gid)) selSet.delete(gid);
          else selSet.add(gid);
          renderWeaverRelationshipsPanel();
        });
        el.weaverRelGroupChips.append(btn);
      });
    }
  }

  // 3. Live Alphabetical `Rel-<Group 1>/<Group 2>[/...]` Preview & `＋ Add Grouping` Button
  const byId = new Map(groups.map((g) => [Number(g.id), g]));
  const pickedNames = [...selSet].map((gid) => byId.get(Number(gid))?.name).filter(Boolean);
  const previewCanon = computeCanonicalRelPreviewFromGroupNames(pickedNames);

  if (el.weaverRelPreviewCode) {
    el.weaverRelPreviewCode.textContent = previewCanon
      ? previewCanon
      : (pickedNames.length === 1 ? `${pickedNames[0]} + 1 more…` : "Pick 2+ groups…");
  }
  if (el.weaverRelClearBtn) {
    setButtonDisabled(el.weaverRelClearBtn, selSet.size === 0);
  }
  if (el.weaverRelApplyBtn) {
    setButtonDisabled(el.weaverRelApplyBtn, !media || !previewCanon);
  }

  // 4. 1-Click Saved Relationships Toggle Strip
  if (el.weaverRelSavedWrap && el.weaverRelSavedChips) {
    const unassignedSaved = savedRels.filter((r) => !appliedTagIds.has(Number(r.tag_id)));
    el.weaverRelSavedWrap.hidden = unassignedSaved.length === 0 || !media;
    el.weaverRelSavedChips.replaceChildren();
    unassignedSaved.slice(0, 12).forEach((r) => {
      const chip = document.createElement("button");
      chip.type = "button";
      chip.className = "mini-apply-tag-btn";
      chip.textContent = `＋ ${r.canonical_name}`;
      chip.title = `Apply saved relationship “${r.canonical_name}” to this file`;
      chip.addEventListener("click", () => {
        if (!state.currentMedia) return;
        applyRelationshipGroupingToMedia(state.currentMedia.id, {
          tagId: r.tag_id,
          assigned: true,
        }).catch((err) => showToast(err.message, true));
      });
      el.weaverRelSavedChips.append(chip);
    });
  }
}

async function submitWeaverQuickGroupForm(ev) {
  if (ev) ev.preventDefault();
  const raw = (el.weaverRelQuickGroupInput?.value || "").trim();
  if (!raw) {
    el.weaverRelQuickGroupInput?.focus();
    return;
  }
  try {
    const res = await api("/api/relationships/groups", {
      method: "POST",
      body: { name: raw },
    });
    el.weaverRelQuickGroupInput.value = "";
    if (res.group?.id) {
      state.relationships.weaverSelectedGroupIds.add(Number(res.group.id));
    }
    applyRelationshipsPayloadToState(res);
    showToast(`Added manual group “${res.group.name}”`);
  } catch (err) {
    showToast(err.message, true);
  }
}

async function applySelectedWeaverRelGrouping() {
  if (!state.currentMedia) {
    showToast("Load a media file on Weaver first.", true);
    return;
  }
  const gids = [...state.relationships.weaverSelectedGroupIds].map(Number);
  if (gids.length < 2) return;
  setButtonDisabled(el.weaverRelApplyBtn, true);
  try {
    await applyRelationshipGroupingToMedia(state.currentMedia.id, {
      groupIds: gids,
      assigned: true,
    });
    // Reset chip selection immediately so the user can compose a 2nd/3rd grouping on the same video!
    state.relationships.weaverSelectedGroupIds.clear();
    renderWeaverRelationshipsPanel();
  } catch (err) {
    showToast(err.message, true);
    renderWeaverRelationshipsPanel();
  }
}

function renderMiniPlayerRelationshipsSection(targetItem = state.relatedMedia?.quickModalItem) {
  if (!el.miniPlayerRelSection) return;
  if (!targetItem || !targetItem.id) {
    el.miniPlayerRelSection.hidden = true;
    return;
  }
  el.miniPlayerRelSection.hidden = false;
  if (!state.relationships.modalBuilderOpen) return;

  const groups = state.relationships.groups || [];
  const savedRels = state.relationships.list || [];
  const appliedTagIds = new Set((targetItem.tags || []).map((t) => Number(t.id)));
  const selSet = state.relationships.modalSelectedGroupIds;

  if (el.miniPlayerRelGroupChips) {
    el.miniPlayerRelGroupChips.replaceChildren();
    if (groups.length === 0) {
      const emp = document.createElement("span");
      emp.className = "media-path";
      emp.textContent = "Create manual groups on Weaver or Tag (Act) to compose Rel-* tags here.";
      el.miniPlayerRelGroupChips.append(emp);
    } else {
      groups.forEach((grp) => {
        const gid = Number(grp.id);
        const isSel = selSet.has(gid);
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = `weaver-rel-group-pill${isSel ? " is-selected" : ""}`;
        btn.textContent = `${isSel ? "✓ " : "＋ "}${grp.name}`;
        btn.addEventListener("click", () => {
          if (selSet.has(gid)) selSet.delete(gid);
          else selSet.add(gid);
          renderMiniPlayerRelationshipsSection(targetItem);
        });
        el.miniPlayerRelGroupChips.append(btn);
      });
    }
  }

  const byId = new Map(groups.map((g) => [Number(g.id), g]));
  const pickedNames = [...selSet].map((gid) => byId.get(Number(gid))?.name).filter(Boolean);
  const previewCanon = computeCanonicalRelPreviewFromGroupNames(pickedNames);

  if (el.miniPlayerRelPreviewCode) {
    el.miniPlayerRelPreviewCode.textContent = previewCanon
      ? previewCanon
      : (pickedNames.length === 1 ? `${pickedNames[0]} + 1 more…` : "Pick 2+ groups…");
  }
  if (el.miniPlayerRelClearBtn) setButtonDisabled(el.miniPlayerRelClearBtn, selSet.size === 0);
  if (el.miniPlayerRelApplyBtn) setButtonDisabled(el.miniPlayerRelApplyBtn, !previewCanon);

  if (el.miniPlayerRelSavedChips) {
    el.miniPlayerRelSavedChips.replaceChildren();
    savedRels
      .filter((r) => !appliedTagIds.has(Number(r.tag_id)))
      .slice(0, 10)
      .forEach((r) => {
        const chip = document.createElement("button");
        chip.type = "button";
        chip.className = "mini-apply-tag-btn";
        chip.textContent = `＋ ${r.canonical_name}`;
        chip.addEventListener("click", () => {
          applyRelationshipGroupingToMedia(targetItem.id, {
            tagId: r.tag_id,
            assigned: true,
          }).catch((err) => showToast(err.message, true));
        });
        el.miniPlayerRelSavedChips.append(chip);
      });
  }
}

async function applySelectedMiniPlayerRelGrouping() {
  const target = state.relatedMedia?.quickModalItem;
  if (!target || !target.id) return;
  const gids = [...state.relationships.modalSelectedGroupIds].map(Number);
  if (gids.length < 2) return;
  setButtonDisabled(el.miniPlayerRelApplyBtn, true);
  try {
    await applyRelationshipGroupingToMedia(target.id, {
      groupIds: gids,
      assigned: true,
    });
    state.relationships.modalSelectedGroupIds.clear();
    renderMiniPlayerRelationshipsSection(state.relatedMedia.quickModalItem);
  } catch (err) {
    showToast(err.message, true);
    renderMiniPlayerRelationshipsSection(state.relatedMedia.quickModalItem);
  }
}


// -------------------------------------------------------------------------
// Feature F-76 & Feature F-80: Tag Abbreviation Badge Formatter &
// Persisted Single-Line `🤝 Relationships` Tag-List Collapse Toggle
// -------------------------------------------------------------------------

function formatShortAbbrevBadgeText(rawAbbrev) {
  const clean = String(rawAbbrev || "").trim();
  if (!clean) return "";
  return clean.length > 18 ? `⇄ ${clean.slice(0, 17)}…` : `⇄ ${clean}`;
}

function createTagAbbrevBadgeElement(tagObj) {
  const abbr = String(tagObj?.abbreviation || "").trim();
  if (!abbr) return null;
  const badge = document.createElement("span");
  badge.className = "tag-badge-abbrev";
  badge.textContent = formatShortAbbrevBadgeText(abbr);
  badge.title = `File name abbreviation (replaces “${tagObj.name}” when renaming files): ${abbr}`;
  return badge;
}

function syncCollapseRelTagsHeaderBtn() {
  if (!el.toggleCollapseRelTagsBtn) return;
  const relCnt = (state.tags || []).filter((t) => !t.is_system && isRelationshipTagObj(t)).length;
  const hasQuery = Boolean((el.tagOmniInput?.value || "").trim());
  if (relCnt === 0 || hasQuery) {
    el.toggleCollapseRelTagsBtn.hidden = true;
    return;
  }
  el.toggleCollapseRelTagsBtn.hidden = false;
  const collapsed = Boolean(state.config.collapse_relationship_tags);
  el.toggleCollapseRelTagsBtn.textContent = collapsed
    ? `▸ Expand Rel-* (${relCnt})`
    : `▾ Collapse Rel-* (${relCnt})`;
}

async function toggleCollapseRelationshipTags(forceCollapsed = null) {
  const nextVal = forceCollapsed !== null
    ? Boolean(forceCollapsed)
    : !Boolean(state.config.collapse_relationship_tags);
  state.config.collapse_relationship_tags = nextVal;
  syncCollapseRelTagsHeaderBtn();
  rebuildAllTagViews();
  if (
    typeof renderMiniPlayerDirectTagsEditor === "function" &&
    el.relatedMiniPlayerPopover &&
    !el.relatedMiniPlayerPopover.hidden
  ) {
    renderMiniPlayerDirectTagsEditor();
  }
  try {
    await saveSettings({ collapse_relationship_tags: nextVal });
  } catch (err) {
    showToast(err.message, true);
  }
}
