/* static/js/03_tags_library.js — Tag Configuration, Conflict Advisor, Undo/Redo & Video Thumbnails (F-23) */
"use strict";

  // Unified Tag Search & Create (F-08), Universal Sorting (F-11) & Tag Config (F-03)
  // -----------------------------------------------------------------------

  function findExactTagByName(rawName) {
    const target = String(rawName || "").trim().toLocaleLowerCase();
    if (!target) return null;
    return state.tags.find((t) => t.name.toLocaleLowerCase() === target) || null;
  }

  function visibleTags() {
    const query = el.tagOmniInput.value.trim().toLocaleLowerCase();
    const sorted = sortTagsArray(state.tags.filter((t) => !t.is_system));
    if (!query) {
      if (state.config.collapse_relationship_tags) {
        return sorted.filter((tag) => !(typeof isRelationshipTagObj === "function" && isRelationshipTagObj(tag)));
      }
      return sorted;
    }
    return sorted.filter(
      (tag) =>
        tag.name.toLocaleLowerCase().includes(query) ||
        String(tag.full_path || "").toLocaleLowerCase().includes(query) ||
        String(tag.abbreviation || "").toLocaleLowerCase().includes(query),
    );
  }

  function renderTagList() {
    el.tagList.replaceChildren();
    const rawQuery = el.tagOmniInput.value.trim();
    const exactMatch = findExactTagByName(rawQuery);
    const visible = visibleTags();
    if (typeof syncCollapseRelTagsHeaderBtn === "function") syncCollapseRelTagsHeaderBtn();
    renderWeaverStageRelatedHints();
    const allRelTags = (state.tags || []).filter((t) => !t.is_system && (typeof isRelationshipTagObj === "function" ? isRelationshipTagObj(t) : Boolean(t.is_relationship)));

    // Update unified submit button tooltip to reflect whether Enter creates or toggles.
    if (exactMatch) {
      el.tagOmniSubmitBtn.textContent = "✓";
      el.tagOmniSubmitBtn.title = `Toggle existing tag “${exactMatch.name}”`;
    } else {
      el.tagOmniSubmitBtn.textContent = "+";
      el.tagOmniSubmitBtn.title = rawQuery
        ? `Create tag “${rawQuery}”`
        : "Type a tag name to search or create";
    }

    // Inline 1-click "Create tag" prompt at top of list whenever query is a new tag name (F-08).
    if (rawQuery && !exactMatch) {
      const createBtn = document.createElement("button");
      createBtn.type = "button";
      createBtn.className = "tag-create-inline-btn";
      const actionVerb = state.currentMedia ? "Create & apply" : "Create tag";
      const delimNote = /[-_]/.test(rawQuery) ? " (contains - or _)" : "";
      createBtn.textContent = `＋ ${actionVerb} “${rawQuery}”${delimNote}`;
      createBtn.addEventListener("click", () => createOrToggleFromOmni());
      el.tagList.append(createBtn);
    }

    const assignedIds = new Set((state.currentMedia?.tags || []).map((tag) => tag.id));

    // Feature F-80: When Relationship tags are collapsed into 1 line (and no active search query),
    // render a single compact expandable `▸ 🤝 Relationships (N)` row showing active-file applied count!
    if (!rawQuery && state.config.collapse_relationship_tags && allRelTags.length > 0) {
      const appliedRelCount = allRelTags.filter((rt) => assignedIds.has(rt.id)).length;
      const collapseBtn = document.createElement("button");
      collapseBtn.type = "button";
      collapseBtn.className = "tag-rel-collapse-row";
      collapseBtn.setAttribute("aria-expanded", "false");
      collapseBtn.title = `Click to expand all ${allRelTags.length} Relationship (Rel-*) tags inline`;

      const leftSpan = document.createElement("span");
      leftSpan.className = "tag-rel-collapse-left";
      leftSpan.textContent = `▸ 🤝 Relationships (${allRelTags.length})`;

      const rightSpan = document.createElement("span");
      rightSpan.className = "tag-rel-collapse-right";
      if (appliedRelCount > 0) {
        const appPill = document.createElement("span");
        appPill.className = "rename-status-pill is-synced";
        appPill.textContent = `✓ ${appliedRelCount} applied`;
        rightSpan.append(appPill);
      } else {
        const hintPill = document.createElement("span");
        hintPill.className = "tag-usage";
        hintPill.textContent = "Expand";
        rightSpan.append(hintPill);
      }

      collapseBtn.append(leftSpan, rightSpan);
      collapseBtn.addEventListener("click", () => {
        if (typeof toggleCollapseRelationshipTags === "function") {
          toggleCollapseRelationshipTags(false);
        }
      });
      el.tagList.append(collapseBtn);
    }

    if (visible.length === 0) {
      if (!rawQuery && !(state.config.collapse_relationship_tags && allRelTags.length > 0)) {
        const empty = document.createElement("div");
        empty.className = "tag-list-empty";
        empty.textContent = "Type a tag name above and press Enter to create your first tag.";
        el.tagList.append(empty);
      }
      return;
    }
    visible.forEach((tag, index) => {
      const selected = assignedIds.has(tag.id);
      const shell = document.createElement("div");
      shell.className = "tag-row-shell";

      const button = document.createElement("button");
      button.type = "button";
      button.className = `tag-row${selected ? " selected" : ""}`;
      const ancestorNote = tag.ancestor_names?.length
        ? ` (also applies ${tag.ancestor_names.join(" › ")})`
        : "";
      button.title = `${selected ? "Remove" : "Add"} tag: ${tag.full_path || tag.name}${ancestorNote}${index < 9 ? ` [shortcut ${index + 1}]` : ""}`;
      button.setAttribute("aria-pressed", String(selected));
      button.dataset.tagId = String(tag.id);

      const check = document.createElement("span");
      check.className = "tag-check";
      check.textContent = selected ? "✓" : "";

      const mainWrap = document.createElement("span");
      mainWrap.className = "tag-row-main";
      if (tag.ancestor_names && tag.ancestor_names.length > 0) {
        const crumb = document.createElement("span");
        crumb.className = "tag-breadcrumb";
        crumb.textContent = `${tag.ancestor_names.join(" › ")} ›`;
        mainWrap.append(crumb);
      }
      const titleLine = document.createElement("span");
      titleLine.className = "tag-title-line";
      const name = document.createElement("span");
      name.className = "tag-name";
      name.textContent = tag.name;
      titleLine.append(name);

      if (tag.is_relationship) {
        const relBadge = document.createElement("span");
        relBadge.className = "tag-badge-rel";
        relBadge.textContent = "🤝";
        relBadge.title = "Manual group relationship tag";
        titleLine.append(relBadge);
      }
      if (tag.is_collection) {
        const colBadge = document.createElement("span");
        colBadge.className = "tag-badge-col";
        colBadge.textContent = "❖";
        colBadge.title = "Collection tag";
        titleLine.append(colBadge);
      }
      if (tag.abbreviation && typeof createTagAbbrevBadgeElement === "function") {
        const abBadge = createTagAbbrevBadgeElement(tag);
        if (abBadge) titleLine.append(abBadge);
      }
      const relPeerBadge = createTagRelatedBadgeElement(tag);
      if (relPeerBadge) titleLine.append(relPeerBadge);

      mainWrap.append(titleLine);

      const usage = document.createElement("span");
      usage.className = "tag-usage";
      usage.textContent = Number(tag.usage_count || 0).toLocaleString();

      button.append(check, mainWrap, usage);
      button.addEventListener("click", () => toggleTag(tag.id));

      const previewEye = document.createElement("button");
      previewEye.type = "button";
      previewEye.className = "tag-preview-eye-btn";
      previewEye.textContent = "👁";
      previewEye.title = `Preview existing media tagged “${tag.name}” below`;
      previewEye.setAttribute("aria-label", `Preview media tagged ${tag.name}`);
      previewEye.addEventListener("click", () => {
        if (typeof previewCandidateTagRelatedMedia === "function") {
          previewCandidateTagRelatedMedia(tag.id);
        }
      });

      const editGear = document.createElement("button");
      editGear.type = "button";
      editGear.className = "tag-quick-edit-btn";
      editGear.textContent = "⚙";
      editGear.title = `Configure “${tag.name}” (priority, hierarchy, collection)`;
      editGear.setAttribute("aria-label", `Configure tag ${tag.name}`);
      editGear.addEventListener("click", () => openTagInEditor(tag.id));

      shell.append(button, previewEye, editGear);
      el.tagList.append(shell);
    });
  }

  async function toggleTag(tagId, forcedAssigned = null) {
    if (!state.currentMedia) {
      showToast("Load a media file before assigning tags.", true);
      return;
    }
    const tag = state.tags.find((item) => item.id === tagId);
    if (!tag) return;
    const currentTags = state.currentMedia.tags || [];
    const alreadyAssigned = currentTags.some((item) => item.id === tagId);
    const assigned = forcedAssigned === null ? !alreadyAssigned : forcedAssigned;
    if (assigned === alreadyAssigned) return;

    try {
      const result = await api(`/api/media/${state.currentMedia.id}/tags`, {
        method: "POST",
        body: { tag_id: tagId, assigned },
      });
      state.currentMedia.tags = Array.isArray(result.tags) ? result.tags : [];
      if (result.rename_plan) {
        state.currentMedia.rename_plan = result.rename_plan;
      }
      if (result.thumbnail) {
        Object.assign(state.currentMedia, result.thumbnail);
        renderVideoThumbBar(state.currentMedia);
      } else if (result.needs_client_thumbnail && state.currentMedia.media_type === "video") {
        // US-5.1–5.3: Automatically generate a ~400px middle-frame thumbnail locally!
        generateAutomaticMiddleThumbnail(state.currentMedia.id).catch(() => {});
      }
      state.relatedMedia.previewTagId = null;
      renderMediaCaptionAndRenameBar(state.currentMedia);
      renderTagList();
      if (typeof renderWeaverRelationshipsPanel === "function") renderWeaverRelationshipsPanel(state.currentMedia);
      if (typeof loadRelatedMediaPreview === "function") loadRelatedMediaPreview();
      if (typeof refreshOpenMiniPlayerComparison === "function") refreshOpenMiniPlayerComparison();

      if (Array.isArray(result.changes) && result.changes.length > 1) {
        const extraCount = result.changes.length - 1;
        if (assigned) {
          showToast(`Applied “${tag.name}” (+${extraCount} parent ${extraCount === 1 ? "tag" : "tags"})`);
        } else {
          showToast(`Removed “${tag.name}” (−${extraCount} child ${extraCount === 1 ? "tag" : "tags"})`);
        }
      }

      await Promise.all([refreshStats(), loadTags(), refreshHistoryButtons()]);
      if (state.pageView === "library") await loadLibraryMedia(false);
      if (assigned && state.config.auto_advance && state.queueIndex < state.queue.length - 1) {
        setTimeout(() => navigate(1), 150);
      }
    } catch (error) {
      showToast(error.message, true);
    }
  }

  async function createOrToggleFromOmni(event = null) {
    if (event) event.preventDefault();
    const name = el.tagOmniInput.value.trim();
    if (!name) {
      el.tagMessage.textContent = "Type a tag name to search or create.";
      el.tagOmniInput.focus();
      return;
    }

    const existing = findExactTagByName(name);
    if (existing) {
      el.tagMessage.textContent = "";
      if (state.currentMedia) {
        await toggleTag(existing.id);
        el.tagOmniInput.select();
      } else {
        openTagInEditor(existing.id);
      }
      return;
    }

    const rawAbbrev = (el.quickNewAbbrevInput?.value || "").trim();
    const rawPrio = el.quickNewPriorityInput.value.trim();
    const rawParent = el.quickNewParentSelect.value;
    const isCollection = el.quickNewCollectionCheck.checked;
    const payload = {
      name,
      abbreviation: rawAbbrev === "" ? null : rawAbbrev,
      priority: rawPrio === "" ? null : rawPrio,
      parent_id: rawParent ? Number(rawParent) : null,
      is_collection: isCollection,
    };

    try {
      const created = await api("/api/tags", { method: "POST", body: payload });
      el.tagOmniInput.value = "";
      if (el.quickNewAbbrevInput) el.quickNewAbbrevInput.value = "";
      el.quickNewPriorityInput.value = "";
      el.quickNewCollectionCheck.checked = false;
      el.tagMessage.textContent = "";
      await loadTags();

      if (state.currentMedia) {
        await toggleTag(created.id, true);
        showToast(`Created and applied “${created.name}”`);
      } else {
        showToast(`Created tag “${created.name}”`);
      }
      await Promise.all([refreshStats(), refreshHistoryButtons()]);
      el.tagOmniInput.focus();
    } catch (error) {
      if (error.payload && error.payload.code === "PRIORITY_CONFLICT") {
        // Jump straight to Tag Configuration pre-filled with this new tag & conflict advisor!
        switchView("tags");
        resetTagEditor();
        el.cfgTagNameInput.value = name;
        if (el.cfgTagAbbrevInput) el.cfgTagAbbrevInput.value = rawAbbrev;
        el.cfgTagPriorityInput.value = rawPrio;
        populateParentSelect(el.cfgTagParentSelect, null, rawParent || null);
        el.cfgTagCollectionToggle.checked = isCollection;
        showPriorityConflictAdvisor(error.payload, {
          mode: "create",
          pendingPayload: payload,
        });
      } else {
        el.tagMessage.textContent = error.message;
      }
    }
  }

  // -----------------------------------------------------------------------
  // Tag Configuration Screen: Editor, Conflict Advisor & Quick Reassign (F-03)
  // -----------------------------------------------------------------------

  function updateDelimiterHint() {
    const val = el.cfgTagNameInput.value;
    el.cfgDelimiterWarning.hidden = !/[-_]/.test(val);
  }

  function resetTagEditor() {
    state.editingTagId = null;
    state.stagedRelatedTagIds = [];
    el.tagEditorHeading.textContent = "Create Tag";
    el.cfgSaveTagBtn.textContent = "Create Tag";
    el.tagEditorResetBtn.hidden = true;
    el.cfgDeleteTagBtn.hidden = true;
    el.cfgTagNameInput.disabled = false;
    el.cfgTagParentSelect.disabled = false;
    if (el.cfgTagAbbrevInput) {
      el.cfgTagAbbrevInput.disabled = false;
      el.cfgTagAbbrevInput.value = "";
    }
    el.cfgTagNameInput.value = "";
    el.cfgTagPriorityInput.value = "";
    el.cfgTagCollectionToggle.checked = false;
    el.cfgFormMessage.textContent = "";
    el.cfgDelimiterWarning.hidden = true;
    populateParentSelect(el.cfgTagParentSelect, null, null);
    renderCfgRelatedTagsControls();
    dismissPriorityConflictAdvisor();
    renderTagConfigList();
  }

  function openTagInEditor(tagId, { recordNav = true } = {}) {
    const tag = state.tags.find((t) => t.id === tagId);
    if (!tag) return;
    if (recordNav && state.pageView !== "tags") {
      pushNavCheckpoint();
    }
    if (state.pageView !== "tags") switchView("tags");
    if (tag.is_system) {
      showToast("“Relationships” is a locked system parent tag — manage groups & Rel-* tags in 🤝 Groups & Relationships.");
      el.relGroupNameInput?.focus();
      return;
    }
    state.editingTagId = tag.id;
    state.stagedRelatedTagIds = Array.isArray(tag.related_tag_ids) ? tag.related_tag_ids.map(Number) : [];
    el.tagEditorHeading.textContent = `Edit “${tag.name}”`;
    el.cfgSaveTagBtn.textContent = "Save Changes";
    el.tagEditorResetBtn.hidden = false;
    el.cfgDeleteTagBtn.hidden = false;
    el.cfgTagNameInput.value = tag.name;
    el.cfgTagNameInput.disabled = Boolean(tag.is_relationship);
    if (el.cfgTagAbbrevInput) {
      el.cfgTagAbbrevInput.disabled = false;
      el.cfgTagAbbrevInput.value = tag.abbreviation || "";
    }
    el.cfgTagPriorityInput.value = tag.priority !== null && tag.priority !== undefined ? String(tag.priority) : "";
    el.cfgTagCollectionToggle.checked = Boolean(tag.is_collection);
    el.cfgFormMessage.textContent = tag.is_relationship
      ? "Rel-* names & Relationships parent are managed automatically from member groups below."
      : "";
    updateDelimiterHint();
    populateParentSelect(el.cfgTagParentSelect, tag.id, tag.parent_id);
    el.cfgTagParentSelect.disabled = Boolean(tag.is_relationship);
    renderCfgRelatedTagsControls();
    dismissPriorityConflictAdvisor();
    renderTagConfigList();
    if (tag.is_relationship) el.cfgTagPriorityInput.focus();
    else el.cfgTagNameInput.focus();
  }

  function dismissPriorityConflictAdvisor() {
    state.activeConflict = null;
    if (el.priorityConflictBox) el.priorityConflictBox.hidden = true;
  }

  function appendSpanChips(container, labelText, items, highlightConflict = false) {
    const group = document.createElement("div");
    group.className = "conflict-span-group";
    const label = document.createElement("div");
    label.className = "conflict-span-label";
    label.textContent = labelText;
    const list = document.createElement("div");
    list.className = "conflict-chip-list";
    items.forEach((item) => {
      const chip = document.createElement("span");
      chip.className = `conflict-tag-chip${highlightConflict ? " is-conflicting" : ""}`;
      chip.textContent = `${item.name} (#${item.priority})`;
      list.append(chip);
    });
    group.append(label, list);
    container.append(group);
  }

  function showPriorityConflictAdvisor(conflictPayload, context) {
    // Implements US-3.1.2 & US-3.1.3: displays conflicting tag, nearest open
    // lower/higher numbers, intervening tags in between, and 1-click shift/swap!
    state.activeConflict = { conflict: conflictPayload, context };
    const p = conflictPayload.requested_priority;
    const cTag = conflictPayload.conflicting_tag;
    const nearLow = conflictPayload.nearest_lower;
    const nearHigh = conflictPayload.nearest_higher;
    const lowSpan = conflictPayload.lower_span_tags || [];
    const highSpan = conflictPayload.higher_span_tags || [];

    el.conflictTitle.textContent = `Priority #${p} is already assigned`;
    el.conflictSummaryText.textContent = conflictPayload.error;

    el.conflictSpansList.replaceChildren();
    appendSpanChips(el.conflictSpansList, "Conflicting tag", [cTag], true);
    if (lowSpan.length > 0) {
      appendSpanChips(
        el.conflictSpansList,
        `Tags between #${nearLow !== null ? nearLow : 0} and #${p}`,
        lowSpan,
      );
    }
    if (highSpan.length > 0) {
      appendSpanChips(
        el.conflictSpansList,
        `Tags between #${p} and #${nearHigh !== null ? nearHigh : 999999}`,
        highSpan,
      );
    }

    el.conflictQuickActions.replaceChildren();

    // 1. Recommended nearest open numbers (1-click apply)
    (conflictPayload.nearest_available || []).forEach((openNum) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "button button-primary";
      const dirText = openNum < p ? "nearest higher-priority open slot" : "nearest lower-priority open slot";
      btn.textContent = `✓ Use nearest open priority #${openNum} (${dirText})`;
      btn.addEventListener("click", () => resolveConflictWithNearest(openNum));
      el.conflictQuickActions.append(btn);
    });

    // 2. Insert at #P & shift contiguous block down (+1) or up (-1)
    if (nearHigh !== null) {
      const shiftedCount = 1 + highSpan.length;
      const shiftDownBtn = document.createElement("button");
      shiftDownBtn.type = "button";
      shiftDownBtn.className = "button button-subtle";
      shiftDownBtn.textContent = `↓ Assign #${p} here & shift ${shiftedCount} conflicting ${shiftedCount === 1 ? "tag" : "tags"} down (+1 → #${nearHigh})`;
      shiftDownBtn.addEventListener("click", () => resolveConflictByShift("down"));
      el.conflictQuickActions.append(shiftDownBtn);
    }
    if (nearLow !== null) {
      const shiftedCount = 1 + lowSpan.length;
      const shiftUpBtn = document.createElement("button");
      shiftUpBtn.type = "button";
      shiftUpBtn.className = "button button-subtle";
      shiftUpBtn.textContent = `↑ Assign #${p} here & shift ${shiftedCount} conflicting ${shiftedCount === 1 ? "tag" : "tags"} up (−1 → #${nearLow})`;
      shiftUpBtn.addEventListener("click", () => resolveConflictByShift("up"));
      el.conflictQuickActions.append(shiftUpBtn);
    }

    // 3. Atomic priority swap when editing an existing tag
    if (context.tagId) {
      const editingObj = state.tags.find((t) => t.id === context.tagId);
      const swapBtn = document.createElement("button");
      swapBtn.type = "button";
      swapBtn.className = "button button-subtle";
      const oldLabel = editingObj && editingObj.priority !== null ? `#${editingObj.priority}` : "Unset";
      swapBtn.textContent = `⇄ Swap priority with “${cTag.name}” (give “${cTag.name}” ${oldLabel})`;
      swapBtn.addEventListener("click", () => resolveConflictBySwap(context.tagId, cTag.id));
      el.conflictQuickActions.append(swapBtn);
    }

    el.priorityConflictBox.hidden = false;
    el.priorityConflictBox.scrollIntoView({ behavior: "smooth", block: "nearest" });
  }

  async function resolveConflictWithNearest(openPriority) {
    if (!state.activeConflict) return;
    const { context } = state.activeConflict;
    if (context.mode === "inline" && context.tagId) {
      state.stagedPriorities.delete(context.tagId);
      await saveSingleTagPatch(context.tagId, { priority: openPriority });
      dismissPriorityConflictAdvisor();
      return;
    }
    el.cfgTagPriorityInput.value = String(openPriority);
    await submitTagConfigForm();
  }

  async function resolveConflictByShift(direction) {
    if (!state.activeConflict) return;
    const { conflict, context } = state.activeConflict;
    const targetPrio = conflict.requested_priority;
    try {
      let targetTagId = context.tagId || null;
      if (context.mode === "create") {
        // Create the tag unprioritized first, then atomically shift & assign #P!
        const created = await api("/api/tags", {
          method: "POST",
          body: {
            ...context.pendingPayload,
            name: el.cfgTagNameInput.value.trim() || context.pendingPayload.name,
            priority: null,
          },
        });
        targetTagId = created.id;
      } else if (context.mode === "edit" && targetTagId) {
        // Save any name/parent/collection edits first while keeping existing priority.
        await api(`/api/tags/${targetTagId}`, {
          method: "POST",
          body: {
            name: el.cfgTagNameInput.value.trim(),
            abbreviation: (el.cfgTagAbbrevInput?.value || "").trim() || null,
            parent_id: el.cfgTagParentSelect.value ? Number(el.cfgTagParentSelect.value) : null,
            is_collection: el.cfgTagCollectionToggle.checked,
          },
        });
      }
      await api("/api/tags/priorities", {
        method: "POST",
        body: { mode: "insert_shift", tag_id: targetTagId, priority: targetPrio, direction },
      });
      if (targetTagId) state.stagedPriorities.delete(targetTagId);
      dismissPriorityConflictAdvisor();
      await Promise.all([
        loadTags(),
        refreshStats(),
        refreshHistoryButtons(),
        typeof loadRelationshipsData === "function" ? loadRelationshipsData() : Promise.resolve(),
      ]);
      if (context.mode === "create") resetTagEditor();
      else if (targetTagId) openTagInEditor(targetTagId);
      showToast(`Assigned priority #${targetPrio} and shifted conflicting priorities`);
    } catch (error) {
      showToast(error.message, true);
    }
  }

  async function resolveConflictBySwap(tagId, otherTagId) {
    try {
      if (state.editingTagId === tagId) {
        await api(`/api/tags/${tagId}`, {
          method: "POST",
          body: {
            name: el.cfgTagNameInput.value.trim(),
            abbreviation: (el.cfgTagAbbrevInput?.value || "").trim() || null,
            parent_id: el.cfgTagParentSelect.value ? Number(el.cfgTagParentSelect.value) : null,
            is_collection: el.cfgTagCollectionToggle.checked,
          },
        });
      }
      await api("/api/tags/priorities", {
        method: "POST",
        body: { mode: "swap", tag_id: tagId, other_tag_id: otherTagId },
      });
      state.stagedPriorities.delete(tagId);
      state.stagedPriorities.delete(otherTagId);
      dismissPriorityConflictAdvisor();
      await loadTags();
      if (state.editingTagId === tagId) openTagInEditor(tagId);
      showToast("Swapped tag priorities");
    } catch (error) {
      showToast(error.message, true);
    }
  }

  async function submitTagConfigForm(event = null) {
    if (event) event.preventDefault();
    const name = el.cfgTagNameInput.value.trim();
    if (!name) {
      el.cfgFormMessage.textContent = "Enter a tag name.";
      el.cfgTagNameInput.focus();
      return;
    }
    const rawAbbrev = (el.cfgTagAbbrevInput?.value || "").trim();
    const rawPrio = el.cfgTagPriorityInput.value.trim();
    const parentVal = el.cfgTagParentSelect.value;
    const payload = {
      name,
      abbreviation: rawAbbrev === "" ? null : rawAbbrev,
      priority: rawPrio === "" ? null : rawPrio,
      parent_id: parentVal ? Number(parentVal) : null,
      is_collection: el.cfgTagCollectionToggle.checked,
      related_tag_ids: [...(state.stagedRelatedTagIds || [])],
    };

    try {
      if (state.editingTagId === null) {
        const created = await api("/api/tags", { method: "POST", body: payload });
        el.cfgFormMessage.textContent = "";
        dismissPriorityConflictAdvisor();
        await Promise.all([loadTags(), refreshStats(), refreshHistoryButtons()]);
        resetTagEditor();
        showToast(`Created tag “${created.name}”`);
      } else {
        const tagId = state.editingTagId;
        const updated = await api(`/api/tags/${tagId}`, { method: "POST", body: payload });
        state.stagedPriorities.delete(tagId);
        el.cfgFormMessage.textContent = "";
        dismissPriorityConflictAdvisor();
        await Promise.all([loadTags(), refreshStats()]);
        if (state.currentMedia) await loadMedia(state.currentMedia.id);
        openTagInEditor(tagId);
        const backfillMsg = updated.ancestors_backfilled > 0
          ? ` (auto-applied new ancestor tags on ${updated.ancestors_backfilled} assignment(s))`
          : "";
        showToast(`Saved “${updated.tag.name}”${backfillMsg}`);
      }
    } catch (error) {
      if (error.payload && error.payload.code === "PRIORITY_CONFLICT") {
        el.cfgFormMessage.textContent = "";
        showPriorityConflictAdvisor(error.payload, {
          mode: state.editingTagId === null ? "create" : "edit",
          tagId: state.editingTagId,
          pendingPayload: payload,
        });
      } else {
        el.cfgFormMessage.textContent = error.message;
      }
    }
  }

  function requestDeleteTag(tagId, triggerBtn = null) {
    const tag = state.tags.find((t) => t.id === tagId);
    if (!tag) return;
    const childNote = tag.child_count > 0
      ? ` Its ${tag.child_count} direct child ${tag.child_count === 1 ? "tag" : "tags"} will be lifted cleanly to ${tag.parent_name ? `“${tag.parent_name}”` : "top-level"}.`
      : "";
    openConfirmModal({
      title: `Delete tag “${tag.name}”?`,
      description: `Remove “${tag.name}” from ${Number(tag.usage_count || 0).toLocaleString()} tagged ${tag.usage_count === 1 ? "file" : "files"}?${childNote}`,
      confirmLabel: "Delete Tag",
      triggerEl: triggerBtn || el.cfgDeleteTagBtn,
      onConfirm: async () => {
        try {
          await api(`/api/tags/${tag.id}/delete`, { method: "POST", body: {} });
          state.stagedPriorities.delete(tag.id);
          if (state.library.tagId === tag.id) state.library.tagId = null;
          if (state.editingTagId === tag.id) resetTagEditor();
          await Promise.all([loadTags(), refreshStats()]);
          if (state.currentMedia) await loadMedia(state.currentMedia.id);
          if (state.pageView === "library") await loadLibraryMedia(true);
          showToast(`Deleted tag “${tag.name}”`);
        } catch (error) {
          showToast(error.message, true);
        }
      },
    });
  }

  async function saveSingleTagPatch(tagId, patch) {
    try {
      const result = await api(`/api/tags/${tagId}`, { method: "POST", body: patch });
      await Promise.all([loadTags(), refreshStats()]);
      if (state.currentMedia) await loadMedia(state.currentMedia.id);
      if (state.editingTagId === tagId) openTagInEditor(tagId);
      const backfillMsg = result.ancestors_backfilled > 0
        ? ` (+${result.ancestors_backfilled} ancestor assignment(s) synced)`
        : "";
      showToast(`Updated “${result.tag.name}”${backfillMsg}`);
    } catch (error) {
      if (error.payload && error.payload.code === "PRIORITY_CONFLICT") {
        showPriorityConflictAdvisor(error.payload, {
          mode: "inline",
          tagId,
          pendingPayload: patch,
        });
      } else {
        showToast(error.message, true);
        await loadTags();
      }
    }
  }

  function updateBatchPriorityBar() {
    if (!el.batchPriorityBar) return;
    const count = state.stagedPriorities.size;
    el.batchPriorityBar.hidden = count === 0;
    if (count > 0) {
      el.batchPriorityStatus.textContent = `${count} priority ${count === 1 ? "change" : "changes"} staged (swaps supported)`;
    }
  }

  async function saveStagedBatchPriorities() {
    if (state.stagedPriorities.size === 0) return;
    // If only 1 tag is staged, run through single-tag patch so any single
    // conflict opens the rich interactive Priority Conflict Advisor!
    if (state.stagedPriorities.size === 1) {
      const [[onlyTagId, rawVal]] = [...state.stagedPriorities.entries()];
      const prioVal = rawVal.trim() === "" ? null : rawVal.trim();
      state.stagedPriorities.clear();
      updateBatchPriorityBar();
      await saveSingleTagPatch(onlyTagId, { priority: prioVal });
      return;
    }

    const assignments = [...state.stagedPriorities.entries()].map(([tag_id, raw]) => ({
      tag_id,
      priority: raw.trim() === "" ? null : raw.trim(),
    }));
    try {
      const res = await api("/api/tags/priorities", {
        method: "POST",
        body: { mode: "batch", assignments },
      });
      state.stagedPriorities.clear();
      updateBatchPriorityBar();
      dismissPriorityConflictAdvisor();
      await loadTags();
      if (state.editingTagId !== null) openTagInEditor(state.editingTagId);
      showToast(`Saved priorities for ${res.updated_count} tags`);
    } catch (error) {
      showToast(error.message, true);
    }
  }

  function discardStagedBatchPriorities() {
    state.stagedPriorities.clear();
    updateBatchPriorityBar();
    renderTagConfigList();
  }

  function renderTagConfigList() {
    renderCfgRelatedTagsControls();
    if (typeof renderTagHierarchyTree === "function") renderTagHierarchyTree();
    if (typeof renderTagWebGraph === "function") renderTagWebGraph();
    if (!el.tagConfigList) return;
    el.tagConfigList.replaceChildren();

    const query = el.tagConfigSearch.value.trim().toLocaleLowerCase();
    const filterMode = el.tagConfigFilter.value;
    const totalRelChildCount = (state.tags || []).filter((t) => !t.is_system && t.is_relationship).length;
    const collapseRelsHere = Boolean(
      state.config.collapse_relationship_tags && !query && filterMode !== "relationships" && filterMode !== "children"
    );
    const sorted = sortTagsArray(state.tags).filter((tag) => {
      if (query) {
        const hay = `${tag.name} ${tag.full_path || ""} ${tag.abbreviation || ""}`.toLocaleLowerCase();
        if (!hay.includes(query)) return false;
      }
      if (collapseRelsHere && tag.is_relationship) return false;
      if (filterMode === "prioritized") return tag.priority !== null && tag.priority !== undefined;
      if (filterMode === "unprioritized") return tag.priority === null || tag.priority === undefined;
      if (filterMode === "collections") return Boolean(tag.is_collection);
      if (filterMode === "relationships") return Boolean(tag.is_relationship || tag.is_system);
      if (filterMode === "roots") return tag.parent_id === null || tag.parent_id === undefined;
      if (filterMode === "children") return tag.parent_id !== null && tag.parent_id !== undefined;
      return true;
    });

    if (sorted.length === 0) {
      const empty = document.createElement("div");
      empty.className = "tag-list-empty";
      empty.textContent = state.tags.length
        ? "No tags match this filter."
        : "No tags yet. Create your first tag in the left panel or while reviewing media.";
      el.tagConfigList.append(empty);
      return;
    }

    sorted.forEach((tag) => {
      const row = document.createElement("div");
      row.className = `cfg-tag-row${state.editingTagId === tag.id ? " editing-active" : ""}`;

      // 1. Identity & hierarchy breadcrumb
      const identity = document.createElement("div");
      identity.className = "cfg-tag-identity";
      if (tag.ancestor_names && tag.ancestor_names.length > 0) {
        const pathEl = document.createElement("div");
        pathEl.className = "cfg-tag-path";
        pathEl.textContent = `${tag.ancestor_names.join(" › ")} ›`;
        identity.append(pathEl);
      }
      const nameWrap = document.createElement("div");
      nameWrap.className = "cfg-tag-name-wrap";
      const nameEl = document.createElement("span");
      nameEl.className = "cfg-tag-name";
      nameEl.textContent = tag.name;
      nameWrap.append(nameEl);
      if (tag.is_system) {
        const sysBadge = document.createElement("span");
        sysBadge.className = "tag-badge-system";
        sysBadge.textContent = "🔒 System Parent";
        sysBadge.title = "System-created parent tag for all Rel-* Relationship tags";
        nameWrap.append(sysBadge);
      } else if (tag.is_relationship) {
        const relBadge = document.createElement("span");
        relBadge.className = "tag-badge-rel";
        relBadge.textContent = "🤝 Relationship";
        relBadge.title = "Alphabetical multi-group Relationship tag";
        nameWrap.append(relBadge);
      }
      if (tag.abbreviation && typeof createTagAbbrevBadgeElement === "function") {
        const abBadge = createTagAbbrevBadgeElement(tag);
        if (abBadge) nameWrap.append(abBadge);
      }
      const relPeerBadge = createTagRelatedBadgeElement(tag);
      if (relPeerBadge) nameWrap.append(relPeerBadge);
      if (tag.has_delimiter_chars) {
        const delimBadge = document.createElement("span");
        delimBadge.className = "cfg-delim-pill";
        delimBadge.textContent = "-/_";
        delimBadge.title = "Contains '-' or '_', which act as hierarchy delimiters in renamed filenames.";
        nameWrap.append(delimBadge);
      }
      identity.append(nameWrap);

      // 2. Inline Priority input (US-3.1.3 rapid priority reassignment)
      const prioCell = document.createElement("div");
      prioCell.className = "cfg-prio-cell";
      const prioInput = document.createElement("input");
      prioInput.type = "number";
      prioInput.min = "0";
      prioInput.max = "999999";
      prioInput.step = "1";
      prioInput.className = "cfg-prio-input";
      prioInput.placeholder = "Priority: Unset";
      prioInput.setAttribute("aria-label", `Priority for ${tag.name}`);
      const origPrioStr = tag.priority !== null && tag.priority !== undefined ? String(tag.priority) : "";
      const stagedVal = state.stagedPriorities.has(tag.id)
        ? state.stagedPriorities.get(tag.id)
        : origPrioStr;
      prioInput.value = stagedVal;
      prioInput.disabled = Boolean(tag.is_system);
      if (state.stagedPriorities.has(tag.id)) prioInput.classList.add("is-dirty");

      prioInput.addEventListener("input", () => {
        const nextVal = prioInput.value.trim();
        if (nextVal === origPrioStr) {
          state.stagedPriorities.delete(tag.id);
          prioInput.classList.remove("is-dirty");
        } else {
          state.stagedPriorities.set(tag.id, nextVal);
          prioInput.classList.add("is-dirty");
        }
        updateBatchPriorityBar();
      });
      prioInput.addEventListener("keydown", (event) => {
        if (event.key === "Enter") {
          event.preventDefault();
          saveStagedBatchPriorities();
        }
      });
      prioCell.append(prioInput);

      // 3. Inline cycle-safe Parent Tag selector (US-3.2)
      const parentSelect = document.createElement("select");
      parentSelect.className = "cfg-parent-select";
      parentSelect.setAttribute("aria-label", `Parent tag for ${tag.name}`);
      parentSelect.title = "Parent tag (hierarchy)";
      populateParentSelect(parentSelect, tag.id, tag.parent_id);
      parentSelect.disabled = Boolean(tag.is_system || tag.is_relationship);
      parentSelect.addEventListener("change", () => {
        const nextParent = parentSelect.value ? Number(parentSelect.value) : null;
        saveSingleTagPatch(tag.id, { parent_id: nextParent });
      });

      // 4. Inline Collection Tag toggle button (US-3.3)
      const colBtn = document.createElement("button");
      colBtn.type = "button";
      colBtn.className = `cfg-col-toggle-btn${tag.is_collection ? " is-active" : ""}`;
      colBtn.textContent = tag.is_collection ? "❖ Collection" : "◇ Standard";
      colBtn.title = tag.is_collection
        ? "Collection tag enabled (click to switch to standard tag)"
        : "Click to designate as a Collection tag";
      colBtn.setAttribute("aria-pressed", String(Boolean(tag.is_collection)));
      colBtn.disabled = Boolean(tag.is_system);
      colBtn.addEventListener("click", () => {
        saveSingleTagPatch(tag.id, { is_collection: !tag.is_collection });
      });

      // 5. Files count deep-link, Edit, and Delete buttons
      const actions = document.createElement("div");
      actions.className = "cfg-row-actions";

      const filesBtn = document.createElement("button");
      filesBtn.type = "button";
      filesBtn.className = "cfg-files-btn";
      filesBtn.textContent = `${Number(tag.usage_count || 0).toLocaleString()} ${tag.usage_count === 1 ? "file" : "files"}`;
      filesBtn.title = `Browse media tagged “${tag.name}” in Library`;
      filesBtn.addEventListener("click", () => {
        navigateToTagInLibrary(tag.id);
      });

      const editBtn = document.createElement("button");
      editBtn.type = "button";
      editBtn.className = "mini-button";
      editBtn.textContent = "Edit";
      editBtn.addEventListener("click", () => openTagInEditor(tag.id));

      const delBtn = document.createElement("button");
      delBtn.type = "button";
      delBtn.className = "mini-button";
      delBtn.textContent = "×";
      delBtn.title = `Delete “${tag.name}”`;
      delBtn.setAttribute("aria-label", `Delete tag ${tag.name}`);
      delBtn.addEventListener("click", () => requestDeleteTag(tag.id, delBtn));

      if (tag.is_system) {
        if (totalRelChildCount > 0 && !query && filterMode !== "relationships") {
          const toggleRelBtn = document.createElement("button");
          toggleRelBtn.type = "button";
          toggleRelBtn.className = "mini-button";
          const isCol = Boolean(state.config.collapse_relationship_tags);
          toggleRelBtn.textContent = isCol
            ? `▸ Expand (${totalRelChildCount})`
            : `▾ Collapse (${totalRelChildCount})`;
          toggleRelBtn.title = isCol
            ? `Expand all ${totalRelChildCount} Relationship (Rel-*) tags`
            : `Collapse all ${totalRelChildCount} Relationship (Rel-*) tags into this single line`;
          toggleRelBtn.addEventListener("click", () => {
            if (typeof toggleCollapseRelationshipTags === "function") {
              toggleCollapseRelationshipTags(!isCol);
            }
          });
          actions.append(toggleRelBtn);
        }
        actions.append(filesBtn);
      } else {
        actions.append(filesBtn, editBtn, delBtn);
      }
      row.append(identity, prioCell, parentSelect, colBtn, actions);
      el.tagConfigList.append(row);
    });
  }

  // -----------------------------------------------------------------------
  // Undo and redo
  // -----------------------------------------------------------------------

  async function runHistoryAction(action) {
    const currentId = currentQueueId();
    try {
      const result = await api(`/api/history/${action}`, { method: "POST", body: {} });
      if (!result.changed) return;
      await Promise.all([loadTags(), refreshStats(), refreshHistoryButtons()]);
      // Refresh the current media so the tags reflect the database after undo
      // or redo. Preserve its queue position whenever possible.
      await loadQueue(currentId);
      if (state.pageView === "library") await loadLibraryMedia(false);
      else if (state.pageView === "collections") await loadCollections();
      else if (state.pageView === "weaver" && typeof loadAnansiWeaverGraph === "function") await loadAnansiWeaverGraph({ preserveViewport: true });
      if (typeof refreshOpenMiniPlayerFromServer === "function") await refreshOpenMiniPlayerFromServer();
      showToast(action === "undo" ? "Change undone" : "Change redone");
    } catch (error) {
      showToast(error.message, true);
    }
  }

  // -----------------------------------------------------------------------
  // Video controls and persisted preferences
  // -----------------------------------------------------------------------

  async function saveSettings(settings) {
    await api("/api/settings", { method: "POST", body: settings });
  }

  function syncPlayerButtons() {
    el.muteBtn.textContent = state.config.muted ? "Muted" : "Sound on";
    el.playbackRateSelect.value = String(Number(state.config.playback_rate || 1));
  }

  function toggleMute() {
    if (!state.currentVideo) return;
    state.currentVideo.muted = !state.currentVideo.muted;
    // The `volumechange` listener also persists native-control changes. Update
    // the state here so the label responds without waiting for that event.
    state.config.muted = state.currentVideo.muted;
    saveSettings({ muted: state.config.muted }).catch((error) => showToast(error.message, true));
    syncPlayerButtons();
  }

  function changeRate() {
    const nextRate = Number(el.playbackRateSelect.value);
    if (!Number.isFinite(nextRate) || nextRate < 0.25 || nextRate > 4) return;
    if (state.currentVideo) state.currentVideo.playbackRate = nextRate;
    state.config.playback_rate = nextRate;
    // The preference is global to the local app, so the next video uses the
    // same speed even after navigating away or restarting the application.
    saveSettings({ playback_rate: nextRate }).catch((error) => showToast(error.message, true));
    syncPlayerButtons();
  }

  function skipVideo(seconds) {
    if (!state.currentVideo || !Number.isFinite(state.currentVideo.duration)) return;
    const video = state.currentVideo;
    video.currentTime = Math.max(0, Math.min(video.duration, video.currentTime + seconds));
  }

  function stepFrame(direction) {
    if (!state.currentVideo) return;
    const video = state.currentVideo;
    video.pause();
    // 1/30 second is a practical frame-step amount for typical video. Exact
    // frame duration varies by source and cannot be inferred without decoding.
    video.currentTime = Math.max(0, video.currentTime + direction / 30);
  }

  async function toggleFullscreen() {
    try {
      if (document.fullscreenElement) await document.exitFullscreen();
      else await el.mediaStage.requestFullscreen();
    } catch (error) {
      showToast(`Fullscreen unavailable: ${error.message}`, true);
    }
  }

  // -----------------------------------------------------------------------
  // Library view: browse by tag and open a selected item in Assign Tags
  // -----------------------------------------------------------------------

  // -----------------------------------------------------------------------
  // Feature F-05: Local ~400px Video Thumbnail Generator & Paused-Frame Override
  // -----------------------------------------------------------------------

  const THUMBNAIL_TARGET_WIDTH = 400;

  function configuredThumbnailDimensionsAndQuality() {
    const w = Math.max(160, Math.min(1280, Number(state.config.thumbnail_width_px) || THUMBNAIL_TARGET_WIDTH));
    const q = Math.max(30, Math.min(100, Number(state.config.thumbnail_quality) || 86)) / 100;
    return { targetWidth: w, jpegQuality: q };
  }

  function captureVideoElementToDataUrl(videoEl) {
    const srcW = Number(videoEl.videoWidth) || 0;
    const srcH = Number(videoEl.videoHeight) || 0;
    if (srcW <= 0 || srcH <= 0) {
      throw new Error("Video frame dimensions are not ready yet.");
    }
    const { targetWidth, jpegQuality } = configuredThumbnailDimensionsAndQuality();
    const width = targetWidth;
    const height = Math.max(1, Math.round((srcH / srcW) * width));
    const canvas = document.createElement("canvas");
    canvas.width = width;
    canvas.height = height;
    const ctx = canvas.getContext("2d");
    if (!ctx) throw new Error("2D canvas context unavailable.");
    ctx.drawImage(videoEl, 0, 0, width, height);
    return canvas.toDataURL("image/jpeg", jpegQuality);
  }

  async function generateImageThumbnailOnCanvas(mediaId, { forceOverwriteManual = false } = {}) {
    if (state.thumbJobs.has(mediaId)) return null;
    state.thumbJobs.add(mediaId);
    try {
      const dataUrl = await new Promise((resolve, reject) => {
        const img = new Image();
        img.onload = () => {
          try {
            const srcW = img.naturalWidth || 1;
            const srcH = img.naturalHeight || 1;
            const { targetWidth, jpegQuality } = configuredThumbnailDimensionsAndQuality();
            const w = Math.min(srcW, targetWidth);
            const h = Math.max(1, Math.round((srcH / srcW) * w));
            const canvas = document.createElement("canvas");
            canvas.width = w;
            canvas.height = h;
            const ctx = canvas.getContext("2d");
            ctx.drawImage(img, 0, 0, w, h);
            resolve(canvas.toDataURL("image/jpeg", jpegQuality));
          } catch (err) {
            reject(err);
          }
        };
        img.onerror = () => reject(new Error("Could not decode image for thumbnail."));
        img.src = `/media/${mediaId}`;
      });
      const res = await api(`/api/media/${mediaId}/thumbnail`, {
        method: "POST",
        body: {
          image_data_url: dataUrl,
          frame_sec: null,
          is_manual: false,
          force_overwrite_manual: Boolean(forceOverwriteManual),
        },
      });
      if (res.thumbnail) applyThumbnailUpdateToClient(mediaId, res.thumbnail);
      return res.thumbnail || null;
    } finally {
      state.thumbJobs.delete(mediaId);
    }
  }

  function renderVideoStoryboardStrip(media = state.currentMedia) {
    if (!el.videoStoryboardStrip) return;
    const frames = media && Array.isArray(media.storyboard_frames) ? media.storyboard_frames : [];
    if (!media || media.media_type !== "video" || frames.length === 0) {
      el.videoStoryboardStrip.hidden = true;
      el.videoStoryboardStrip.replaceChildren();
      return;
    }
    el.videoStoryboardStrip.hidden = false;
    el.videoStoryboardStrip.replaceChildren();
    frames.forEach((fr) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "storyboard-frame-btn";
      btn.dataset.frameSec = String(Number(fr.frame_sec) || 0);
      btn.title = `Jump video to ${formatTimecode(fr.frame_sec)} (${humanBytes(fr.size_bytes)})`;
      const img = document.createElement("img");
      img.src = fr.url;
      img.alt = `Frame at ${formatTimecode(fr.frame_sec)}`;
      img.loading = "lazy";
      const lbl = document.createElement("span");
      lbl.className = "storyboard-frame-time";
      lbl.textContent = `⏱ ${formatTimecode(fr.frame_sec)}`;
      btn.append(img, lbl);
      btn.addEventListener("click", () => {
        if (state.currentVideo) {
          state.currentVideo.currentTime = Number(fr.frame_sec) || 0;
        }
      });
      el.videoStoryboardStrip.append(btn);
    });
  }

  function renderVideoThumbBar(media = state.currentMedia) {
    if (!el.videoThumbBar) return;
    if (!media || media.media_type !== "video") {
      el.videoThumbBar.hidden = true;
      if (el.videoStoryboardStrip) el.videoStoryboardStrip.hidden = true;
      return;
    }
    el.videoThumbBar.hidden = false;
    el.usePausedFrameCheck.checked = Boolean(media.thumbnail_is_manual);
    if (el.videoThumbBudgetBadge) {
      const used = Number(media.storyboard_bytes) || 0;
      const cap = Number(media.storyboard_budget_bytes || state.config.thumbnail_max_bytes_per_file || 524288);
      const cnt = Number(media.storyboard_count || (media.storyboard_frames ? media.storyboard_frames.length : 0));
      el.videoThumbBudgetBadge.textContent = `${cnt} frame(s) · ${humanBytes(used)} / ${humanBytes(cap)}`;
      el.videoThumbBudgetBadge.className = `rename-status-pill ${used > 0 ? "is-synced" : ""}`;
    }
    renderVideoStoryboardStrip(media);

    if (media.has_thumbnail && media.thumbnail_url) {
      el.videoThumbImg.src = media.thumbnail_url;
      el.videoThumbImg.hidden = false;
      el.videoThumbPlaceholder.hidden = true;
      const modeText = media.thumbnail_is_manual ? "Custom paused frame" : "Middle frame (auto)";
      const timeText = media.thumbnail_frame_sec !== null && media.thumbnail_frame_sec !== undefined
        ? ` @ ${formatTimecode(media.thumbnail_frame_sec)}`
        : "";
      const dimText = media.thumbnail_width && media.thumbnail_height
        ? ` · ${media.thumbnail_width}×${media.thumbnail_height}px`
        : "";
      el.videoThumbMeta.textContent = `${modeText}${timeText}${dimText}`;
    } else {
      el.videoThumbImg.hidden = true;
      el.videoThumbPlaceholder.hidden = false;
      el.videoThumbMeta.textContent = (media.tags && media.tags.length > 0)
        ? "Generating middle-frame thumbnail…"
        : "Auto-generates ~400px middle-frame thumbnail when tagged";
    }
  }

  function applyThumbnailUpdateToClient(mediaId, thumbInfo) {
    const qItem = state.queue.find((it) => it.id === mediaId);
    if (qItem) Object.assign(qItem, thumbInfo);
    if (state.currentMedia && state.currentMedia.id === mediaId) {
      Object.assign(state.currentMedia, thumbInfo);
      renderVideoThumbBar(state.currentMedia);
    }
  }


  function computeTargetStoryboardCount(durationSec) {
    const mode = String(state.config.thumbnail_sampling_mode || "auto");
    if (mode === "fixed_count") {
      return Math.max(1, Math.min(60, Math.round(Number(state.config.thumbnail_fixed_count) || 8)));
    }
    if (mode === "interval_sec") {
      const step = Math.max(1, Math.min(3600, Math.round(Number(state.config.thumbnail_interval_sec) || 30)));
      if (!Number.isFinite(Number(durationSec)) || Number(durationSec) <= 0) return 5;
      const dur = Number(durationSec);
      if (dur <= step) return 1;
      return Math.max(1, Math.min(120, Math.floor(dur / step)));
    }
    if (!Number.isFinite(Number(durationSec)) || Number(durationSec) <= 0) return 5;
    const mins = Number(durationSec) / 60;
    if (mins <= 10) return 5;
    if (mins <= 20) return 10;
    return Math.max(1, Math.ceil(mins / 3));
  }

  function computeEvenlySpacedTimestamps(durationSec, count) {
    const n = Math.max(1, Math.round(Number(count) || 1));
    if (!Number.isFinite(Number(durationSec)) || Number(durationSec) <= 0) {
      return n === 1 ? [0] : Array.from({ length: n }, (_, i) => i);
    }
    const dur = Number(durationSec);
    return Array.from({ length: n }, (_, i) => Number((((i + 1) / (n + 1)) * dur).toFixed(3)));
  }

  function computeStoryboardTimestampsForConfig(durationSec, count) {
    const n = Math.max(1, Math.round(Number(count) || 1));
    const mode = String(state.config.thumbnail_sampling_mode || "auto");
    if (mode === "interval_sec" && Number.isFinite(Number(durationSec)) && Number(durationSec) > 0) {
      const dur = Number(durationSec);
      const step = Math.max(1, Math.min(3600, Math.round(Number(state.config.thumbnail_interval_sec) || 30)));
      const naturalN = dur <= step ? 1 : Math.max(1, Math.min(120, Math.floor(dur / step)));
      if (n === naturalN) {
        if (dur <= step) return [Number((dur / 2).toFixed(3))];
        const safeEnd = Math.max(0.05, dur - 0.05);
        return Array.from({ length: n }, (_, i) => Number(Math.min(safeEnd, (i + 1) * step).toFixed(3)));
      }
    }
    return computeEvenlySpacedTimestamps(durationSec, n);
  }

  async function generateVideoStoryboard(mediaId, { notify = false } = {}) {
    const jobKey = `sb_${mediaId}`;
    if (state.thumbJobs.has(jobKey)) return null;
    state.thumbJobs.add(jobKey);
    try {
      const capturedBundle = await new Promise((resolve, reject) => {
        const tempVideo = document.createElement("video");
        tempVideo.muted = true;
        tempVideo.playsInline = true;
        tempVideo.preload = "metadata";
        let settled = false;
        const timer = setTimeout(() => {
          if (!settled) {
            settled = true;
            tempVideo.removeAttribute("src");
            tempVideo.load();
            reject(new Error("Timed out generating video storyboard."));
          }
        }, 25000);

        const finish = (err, val) => {
          if (settled) return;
          settled = true;
          clearTimeout(timer);
          tempVideo.removeAttribute("src");
          tempVideo.load();
          if (err) reject(err);
          else resolve(val);
        };

        tempVideo.addEventListener("error", () => {
          finish(new Error("Browser could not decode this video for storyboard capture."));
        }, { once: true });

        tempVideo.addEventListener("loadedmetadata", async () => {
          try {
            const rawDur = Number(tempVideo.duration);
            const dur = Number.isFinite(rawDur) && rawDur > 0 ? rawDur : 0;
            const plan = await api(`/api/media/${mediaId}/storyboard-plan${dur > 0 ? `?duration_sec=${dur}` : ""}`);
            const availBytes = Number(plan.available_budget_bytes) || 524288;
            let count = Number(plan.target_count) || computeTargetStoryboardCount(dur);

            const seekAndCapture = (targetSec) => new Promise((resFrame, rejFrame) => {
              const clamped = dur > 0 ? Math.max(0, Math.min(dur - 0.02, targetSec)) : 0;
              if (Math.abs((Number(tempVideo.currentTime) || 0) - clamped) < 0.01) {
                try {
                  resFrame({ frame_sec: clamped, image_data_url: captureVideoElementToDataUrl(tempVideo) });
                } catch (e) { rejFrame(e); }
                return;
              }
              tempVideo.addEventListener("seeked", () => {
                try {
                  resFrame({ frame_sec: Number(tempVideo.currentTime) || clamped, image_data_url: captureVideoElementToDataUrl(tempVideo) });
                } catch (e) { rejFrame(e); }
              }, { once: true });
              tempVideo.currentTime = clamped;
            });

            while (count >= 1) {
              const stamps = computeStoryboardTimestampsForConfig(dur, count);
              const frames = [];
              let estBytes = 0;
              for (const ts of stamps) {
                const fr = await seekAndCapture(ts);
                const b64Len = fr.image_data_url.split(",")[1]?.length || 0;
                estBytes += Math.floor((b64Len * 3) / 4);
                frames.push(fr);
              }
              if (estBytes <= availBytes || count === 1) {
                finish(null, { duration_sec: dur > 0 ? dur : null, frames });
                return;
              }
              // Adaptive down-spacing when storyboard would exceed 512 KB limit!
              const avgB = Math.max(1, Math.floor(estBytes / count));
              count = Math.max(1, Math.min(count - 1, Math.floor(availBytes / avgB)));
            }
          } catch (err) {
            finish(err);
          }
        }, { once: true });

        tempVideo.src = `/media/${mediaId}`;
      });

      const resp = await fetch(`/api/media/${mediaId}/storyboard`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(capturedBundle),
      });
      const data = await resp.json();
      if (!resp.ok && data.code === "OVER_BUDGET" && data.recommended_count) {
        // Re-sample using server's exact recommended_count evenly spaced timestamps
        const retryTimestamps = data.recommended_timestamps || computeEvenlySpacedTimestamps(capturedBundle.duration_sec, data.recommended_count);
        const subset = retryTimestamps.map((ts) => {
          return capturedBundle.frames.reduce((best, cur) =>
            Math.abs(cur.frame_sec - ts) < Math.abs(best.frame_sec - ts) ? cur : best,
          );
        });
        const retryRes = await api(`/api/media/${mediaId}/storyboard`, {
          method: "POST",
          body: { duration_sec: capturedBundle.duration_sec, frames: subset },
        });
        applyStoryboardUpdateToClient(mediaId, retryRes);
        if (notify) showToast(`Storyboard saved (${retryRes.storyboard_count} frames · ${humanBytes(retryRes.storyboard_bytes)} / 512 KB)`);
        return retryRes;
      }
      if (!resp.ok) throw new Error(data.error || "Failed to save storyboard.");
      applyStoryboardUpdateToClient(mediaId, data);
      if (notify) showToast(`Storyboard saved (${data.storyboard_count} frames · ${humanBytes(data.storyboard_bytes)} / 512 KB)`);
      return data;
    } finally {
      state.thumbJobs.delete(jobKey);
    }
  }

  function applyStoryboardUpdateToClient(mediaId, sbResult) {
    if (!sbResult) return;
    if (sbResult.thumbnail) applyThumbnailUpdateToClient(mediaId, sbResult.thumbnail);
    const patch = {
      storyboard_frames: sbResult.storyboard_frames || [],
      storyboard_count: sbResult.storyboard_count || 0,
      storyboard_bytes: sbResult.storyboard_bytes || 0,
      storyboard_budget_bytes: sbResult.storyboard_budget_bytes || 524288,
    };
    const qItem = state.queue.find((it) => it.id === mediaId);
    if (qItem) Object.assign(qItem, patch);
    if (state.currentMedia && state.currentMedia.id === mediaId) {
      Object.assign(state.currentMedia, patch);
      renderVideoThumbBar(state.currentMedia);
    }
  }

  async function generateAutomaticMiddleThumbnail(mediaId, { forceOverwriteManual = false } = {}) {
    // US-5.1–5.3: Load an offscreen local <video>, seek to duration / 2, render
    // a ~400px-wide JPEG on an offscreen <canvas>, and store in SQLite + data/thumbnails/.
    if (state.thumbJobs.has(mediaId)) return null;
    state.thumbJobs.add(mediaId);
    try {
      const captured = await new Promise((resolve, reject) => {
        const tempVideo = document.createElement("video");
        tempVideo.muted = true;
        tempVideo.playsInline = true;
        tempVideo.preload = "metadata";
        let settled = false;
        const timer = setTimeout(() => {
          if (!settled) {
            settled = true;
            tempVideo.removeAttribute("src");
            tempVideo.load();
            reject(new Error("Timed out decoding video frame."));
          }
        }, 12000);

        const finish = (err, val) => {
          if (settled) return;
          settled = true;
          clearTimeout(timer);
          tempVideo.removeAttribute("src");
          tempVideo.load();
          if (err) reject(err);
          else resolve(val);
        };

        tempVideo.addEventListener("error", () => {
          finish(new Error("Browser could not decode this video format for thumbnailing."));
        }, { once: true });

        tempVideo.addEventListener("loadedmetadata", () => {
          const dur = Number(tempVideo.duration);
          const midpoint = Number.isFinite(dur) && dur > 0 ? dur / 2 : 0;
          tempVideo.currentTime = midpoint;
        }, { once: true });

        tempVideo.addEventListener("seeked", () => {
          try {
            const dataUrl = captureVideoElementToDataUrl(tempVideo);
            finish(null, { dataUrl, frameSec: Number(tempVideo.currentTime) || 0 });
          } catch (err) {
            finish(err);
          }
        }, { once: true });

        tempVideo.src = `/media/${mediaId}`;
      });

      if (forceOverwriteManual) {
        await api(`/api/media/${mediaId}/thumbnail/clear-manual`, { method: "POST", body: {} });
      }
      const saved = await api(`/api/media/${mediaId}/thumbnail`, {
        method: "POST",
        body: {
          image_data_url: captured.dataUrl,
          frame_sec: captured.frameSec,
          is_manual: false,
        },
      });
      applyThumbnailUpdateToClient(mediaId, saved);
      await refreshStats();
      return saved;
    } finally {
      state.thumbJobs.delete(mediaId);
    }
  }

  async function captureCurrentPausedFrameThumbnail() {
    // US-5.4: Pause the active video (if not already paused) and capture its
    // exact current frame at ~400px width as a manual override thumbnail.
    const media = state.currentMedia;
    const video = state.currentVideo;
    if (!media || media.media_type !== "video" || !video) return;
    if (!video.paused) video.pause();

    try {
      const dataUrl = captureVideoElementToDataUrl(video);
      const frameSec = Number(video.currentTime) || 0;
      const saved = await api(`/api/media/${media.id}/thumbnail`, {
        method: "POST",
        body: {
          image_data_url: dataUrl,
          frame_sec: frameSec,
          is_manual: true,
        },
      });
      applyThumbnailUpdateToClient(media.id, saved);
      await refreshStats();
      showToast(`Thumbnail set to paused frame @ ${formatTimecode(frameSec)} (${saved.thumbnail_width}×${saved.thumbnail_height}px)`);
    } catch (error) {
      el.usePausedFrameCheck.checked = Boolean(media.thumbnail_is_manual);
      showToast(`Could not capture video frame: ${error.message}`, true);
    }
  }

  async function handlePausedFrameCheckboxChange() {
    const media = state.currentMedia;
    if (!media || media.media_type !== "video") return;
    if (el.usePausedFrameCheck.checked) {
      await captureCurrentPausedFrameThumbnail();
    } else {
      try {
        const cleared = await api(`/api/media/${media.id}/thumbnail/clear-manual`, {
          method: "POST",
          body: {},
        });
        applyThumbnailUpdateToClient(media.id, cleared);
        if (media.tags && media.tags.length > 0) {
          await generateAutomaticMiddleThumbnail(media.id, { forceOverwriteManual: false });
          showToast("Restored automatic middle-frame thumbnail");
        } else {
          showToast("Cleared manual thumbnail lock");
        }
      } catch (error) {
        showToast(error.message, true);
      }
    }
  }

  // -----------------------------------------------------------------------


  // -----------------------------------------------------------------------
  // Feature F-77 (M29): Bidirectional Peer Related Tags Helpers
  // -----------------------------------------------------------------------

  function createTagRelatedBadgeElement(tagObj) {
    const peers = Array.isArray(tagObj?.related_tags) ? tagObj.related_tags : [];
    if (peers.length === 0) return null;
    const badge = document.createElement("span");
    badge.className = "tag-badge-related";
    badge.textContent = `⇄ ${peers.length}`;
    badge.title = `Related peer tags: ${peers.map((p) => p.name).join(", ")}`;
    return badge;
  }

  function populateRelatedTagSelect(selectEl, excludeTagId = null, alreadyLinkedIds = new Set()) {
    if (!selectEl) return;
    const prev = selectEl.value;
    selectEl.replaceChildren();
    const defOpt = document.createElement("option");
    defOpt.value = "";
    defOpt.textContent = "Choose a related tag…";
    selectEl.append(defOpt);

    sortTagsArray(state.tags || []).forEach((t) => {
      if (t.is_system) return;
      if (excludeTagId !== null && Number(t.id) === Number(excludeTagId)) return;
      if (alreadyLinkedIds.has(Number(t.id))) return;
      const opt = document.createElement("option");
      opt.value = String(t.id);
      opt.textContent = t.full_path || t.name;
      selectEl.append(opt);
    });

    if (prev && [...selectEl.options].some((o) => o.value === prev)) {
      selectEl.value = prev;
    } else {
      selectEl.value = "";
    }
  }

  async function toggleSingleTagRelation(tagId, relatedTagId, linked = true) {
    const tid = Number(tagId);
    const rid = Number(relatedTagId);
    if (!tid || !rid || tid === rid) return null;
    try {
      const res = await api(`/api/tags/${tid}/related`, {
        method: "POST",
        body: { related_tag_id: rid, linked: Boolean(linked) },
      });
      if (Array.isArray(res.tags)) {
        state.tags = res.tags;
      } else {
        await loadTags();
      }
      if (state.editingTagId === tid && res.tag) {
        state.stagedRelatedTagIds = Array.isArray(res.tag.related_tag_ids)
          ? res.tag.related_tag_ids.map(Number)
          : [];
      } else if (state.editingTagId === rid && res.related_tag) {
        state.stagedRelatedTagIds = Array.isArray(res.related_tag.related_tag_ids)
          ? res.related_tag.related_tag_ids.map(Number)
          : [];
      }
      rebuildAllTagViews();
      await refreshHistoryButtons();
      if (state.pageView === "weaver" && typeof loadAnansiWeaverGraph === "function") {
        await loadAnansiWeaverGraph({ preserveViewport: true });
      }
      if (res.tag && res.related_tag) {
        showToast(
          linked
            ? `Linked related tags “${res.tag.name}” ↔ “${res.related_tag.name}”`
            : `Unlinked “${res.tag.name}” and “${res.related_tag.name}”`,
        );
      }
      return res;
    } catch (err) {
      showToast(err.message, true);
      return null;
    }
  }

  function renderCfgRelatedTagsControls() {
    if (!el.cfgRelatedTagSelect || !el.cfgRelatedTagsChips) return;
    const editingObj = state.editingTagId !== null
      ? state.tags.find((t) => Number(t.id) === Number(state.editingTagId))
      : null;

    if (editingObj) {
      state.stagedRelatedTagIds = Array.isArray(editingObj.related_tag_ids)
        ? editingObj.related_tag_ids.map(Number)
        : [];
    } else {
      const validSet = new Set((state.tags || []).filter((t) => !t.is_system).map((t) => Number(t.id)));
      state.stagedRelatedTagIds = (state.stagedRelatedTagIds || []).filter((id) => validSet.has(Number(id)));
    }

    const linkedSet = new Set((state.stagedRelatedTagIds || []).map(Number));
    populateRelatedTagSelect(el.cfgRelatedTagSelect, state.editingTagId, linkedSet);

    el.cfgRelatedTagsChips.replaceChildren();
    if (linkedSet.size === 0) {
      const hint = document.createElement("span");
      hint.className = "media-path";
      hint.textContent = "No related peer tags linked yet.";
      el.cfgRelatedTagsChips.append(hint);
      return;
    }

    const byId = new Map((state.tags || []).map((t) => [Number(t.id), t]));
    [...linkedSet].forEach((rid) => {
      const peer = byId.get(rid);
      if (!peer) return;
      const wrap = document.createElement("span");
      wrap.className = "related-peer-chip-wrap";

      const jumpBtn = document.createElement("button");
      jumpBtn.type = "button";
      jumpBtn.className = "related-peer-jump-btn";
      jumpBtn.textContent = `⇄ ${peer.name}`;
      jumpBtn.title = `Inspect or edit “${peer.full_path || peer.name}”`;
      jumpBtn.addEventListener("click", () => openTagInEditor(peer.id));

      const unlinkBtn = document.createElement("button");
      unlinkBtn.type = "button";
      unlinkBtn.className = "related-peer-unlink-btn";
      unlinkBtn.textContent = "×";
      unlinkBtn.title = `Unlink related tag “${peer.name}”`;
      unlinkBtn.setAttribute("aria-label", `Unlink related tag ${peer.name}`);
      unlinkBtn.addEventListener("click", async () => {
        if (state.editingTagId !== null) {
          await toggleSingleTagRelation(state.editingTagId, peer.id, false);
        } else {
          state.stagedRelatedTagIds = state.stagedRelatedTagIds.filter((x) => Number(x) !== rid);
          renderCfgRelatedTagsControls();
        }
      });

      wrap.append(jumpBtn, unlinkBtn);
      el.cfgRelatedTagsChips.append(wrap);
    });
  }

  async function addRelatedTagFromCfgEditor() {
    if (!el.cfgRelatedTagSelect) return;
    const rawVal = el.cfgRelatedTagSelect.value;
    if (!rawVal || !/^\d+$/.test(rawVal)) return;
    const rid = Number(rawVal);
    el.cfgRelatedTagSelect.value = "";
    if (state.editingTagId !== null) {
      await toggleSingleTagRelation(state.editingTagId, rid, true);
    } else {
      if (!state.stagedRelatedTagIds.includes(rid)) {
        state.stagedRelatedTagIds.push(rid);
      }
      renderCfgRelatedTagsControls();
    }
  }

  function renderWeaverStageRelatedHints() {
    if (!el.weaverStageRelatedHintsBar || !el.weaverStageRelatedHintsChips) return;
    el.weaverStageRelatedHintsChips.replaceChildren();
    const media = state.currentMedia;
    if (!media || !Array.isArray(media.tags) || media.tags.length === 0) {
      el.weaverStageRelatedHintsBar.hidden = true;
      return;
    }

    const appliedSet = new Set(media.tags.map((t) => Number(t.id)));
    const byId = new Map((state.tags || []).map((t) => [Number(t.id), t]));
    const suggestionsMap = new Map();

    media.tags.forEach((appliedTag) => {
      const fullTag = byId.get(Number(appliedTag.id));
      (fullTag?.related_tag_ids || []).forEach((rid) => {
        const numRid = Number(rid);
        if (appliedSet.has(numRid)) return;
        const peer = byId.get(numRid);
        if (!peer || peer.is_system) return;
        if (!suggestionsMap.has(numRid)) {
          suggestionsMap.set(numRid, { peer, viaNames: [fullTag.name] });
        } else {
          suggestionsMap.get(numRid).viaNames.push(fullTag.name);
        }
      });
    });

    if (suggestionsMap.size === 0) {
      el.weaverStageRelatedHintsBar.hidden = true;
      return;
    }

    el.weaverStageRelatedHintsBar.hidden = false;
    [...suggestionsMap.values()].slice(0, 10).forEach(({ peer, viaNames }) => {
      const chip = document.createElement("button");
      chip.type = "button";
      chip.className = "mini-apply-tag-btn";
      chip.textContent = `＋ ⇄ ${peer.name}`;
      chip.title = `Related to ${viaNames.join(", ")} — click to apply “${peer.name}”`;
      chip.addEventListener("click", () => toggleTag(peer.id, true));
      el.weaverStageRelatedHintsChips.append(chip);
    });
  }
