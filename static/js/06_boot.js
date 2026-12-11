/* static/js/06_boot.js — Event Listeners & Application Bootstrap (F-23) */
"use strict";

  // Wire up the controls and start the app
  // -----------------------------------------------------------------------

  el.scanBtn.addEventListener("click", startScan);
  el.rootPath.addEventListener("keydown", (event) => {
    if (event.key === "Enter") startScan();
  });
  el.previousBtn.addEventListener("click", () => navigate(-1));
  el.nextBtn.addEventListener("click", () => navigate(1, { triggerNextRename: true }));
  el.renameOnNextCheck.addEventListener("change", async () => {
    state.config.rename_on_next = el.renameOnNextCheck.checked;
    updateNavigation();
    try {
      await saveSettings({ rename_on_next: state.config.rename_on_next });
    } catch (error) {
      showToast(error.message, true);
    }
  });
  el.renameNowBtn.addEventListener("click", () => renameCurrentMedia({ source: "tag_auto", force: false }));
  el.forceRenameBtn.addEventListener("click", () =>
    renameCurrentMedia({ source: "force_hierarchy", force: true }),
  );
  el.renameMoveEnabledCheck.addEventListener("change", () =>
    saveRenameMovePreferences({
      enabled: el.renameMoveEnabledCheck.checked,
      dirText: el.renameMoveDirInput.value.trim(),
    }),
  );
  el.renameMoveDirForm.addEventListener("submit", (event) => {
    event.preventDefault();
    saveRenameMovePreferences({
      enabled: el.renameMoveEnabledCheck.checked,
      dirText: el.renameMoveDirInput.value.trim(),
    });
  });

  // Feature F-16: Duplicate Finder & Manual Deduplication Listeners
  el.duplicatesViewTab.addEventListener("click", () => switchView("duplicates"));
  el.scanDuplicatesBtn.addEventListener("click", () => loadDuplicates());
  el.dupRefreshVideoIndexBtn.addEventListener("click", () => refreshVideoFingerprintIndexStatus());
  el.dupStartVideoIndexBtn.addEventListener("click", () => startVideoFingerprintIndexing());
  el.dupCancelVideoIndexBtn.addEventListener("click", () => cancelVideoFingerprintIndexing());
  el.dupModeSelect.addEventListener("change", () => {
    state.config.dup_mode = el.dupModeSelect.value || "exact";
    saveSettings({ dup_mode: state.config.dup_mode }).catch(() => {});
    syncDuplicatesToolbarMode();
    schedulePersistNavState();
    loadDuplicates();
  });
  el.dupTypeFilter.addEventListener("change", () => {
    schedulePersistNavState();
    loadDuplicates();
  });
  el.dupMinSimilarityRange.addEventListener("input", () => {
    state.duplicates.minSimilarity = Number(el.dupMinSimilarityRange.value) || 85;
    el.dupMinSimilarityValue.textContent = `${state.duplicates.minSimilarity}%`;
  });
  el.dupMinSimilarityRange.addEventListener("change", () => {
    state.duplicates.minSimilarity = Number(el.dupMinSimilarityRange.value) || 85;
    schedulePersistNavState();
    loadDuplicates();
  });
  el.dupIncludeSubclipsCheck.addEventListener("change", () => {
    state.duplicates.includeSubclips = Boolean(el.dupIncludeSubclipsCheck.checked);
    schedulePersistNavState();
    loadDuplicates();
  });
  el.dupBulkActionSelect.addEventListener("change", () => syncDuplicatesBulkActionBar());
  el.dupSyncCheckboxesBtn.addEventListener("click", () => syncCardCheckboxesToSelectedBulkRule());
  el.dupApplyAllFilteredBtn.addEventListener("click", () => requestApplyBulkActionToFilteredDuplicates());

  // Feature F-56: Side-by-Side Video Duplicate Review Studio Listeners
  el.vidCmpCloseBtn.addEventListener("click", closeVideoCompareModal);
  el.videoCompareModal.addEventListener("click", (ev) => {
    if (ev.target === el.videoCompareModal) closeVideoCompareModal();
  });
  el.vidCmpPrevGroupBtn.addEventListener("click", () => stepVideoCompareGroup(-1));
  el.vidCmpNextGroupBtn.addEventListener("click", () => stepVideoCompareGroup(1));
  el.vidCmpSelectA.addEventListener("change", () => {
    const grp = getActiveCompareGroup();
    if (!grp) return;
    state.videoCompare.idA = Number(el.vidCmpSelectA.value);
    if (state.videoCompare.idA === state.videoCompare.idB) {
      const alt = grp.items.find((it) => Number(it.id) !== state.videoCompare.idA);
      if (alt) state.videoCompare.idB = Number(alt.id);
    }
    refreshComparePairSelection(grp);
  });
  el.vidCmpSelectB.addEventListener("change", () => {
    const grp = getActiveCompareGroup();
    if (!grp) return;
    state.videoCompare.idB = Number(el.vidCmpSelectB.value);
    if (state.videoCompare.idB === state.videoCompare.idA) {
      const alt = grp.items.find((it) => Number(it.id) !== state.videoCompare.idB);
      if (alt) state.videoCompare.idA = Number(alt.id);
    }
    refreshComparePairSelection(grp);
  });
  el.vidCmpSwapBtn.addEventListener("click", () => {
    const grp = getActiveCompareGroup();
    if (!grp) return;
    const tmpA = state.videoCompare.idA;
    state.videoCompare.idA = state.videoCompare.idB;
    state.videoCompare.idB = tmpA;
    refreshComparePairSelection(grp);
  });
  el.vidCmpPlayBothBtn.addEventListener("click", () => togglePlayPauseBothCompareVideos());
  el.vidCmpBack5Btn.addEventListener("click", () => stepBothCompareVideos(-5));
  el.vidCmpFwd5Btn.addEventListener("click", () => stepBothCompareVideos(5));
  el.vidCmpFrameBackBtn.addEventListener("click", () => stepBothCompareVideos(-1 / 30));
  el.vidCmpFrameFwdBtn.addEventListener("click", () => stepBothCompareVideos(1 / 30));
  el.vidCmpAudioModeSelect.addEventListener("change", () => syncCompareAudioChannels());

  // Synchronized native timeline scrubbing when Offset Lock is checked
  el.vidCmpVideoA.addEventListener("seeking", () => {
    if (state.videoCompare.syncing || !el.vidCmpOffsetLockCheck.checked) return;
    seekBothCompareVideos(el.vidCmpVideoA.currentTime || 0);
  });
  el.vidCmpVideoB.addEventListener("seeking", () => {
    if (state.videoCompare.syncing || !el.vidCmpOffsetLockCheck.checked) return;
    const off = Number(el.vidCmpOffsetInput.value) || 0;
    seekBothCompareVideos(Math.max(0, (el.vidCmpVideoB.currentTime || 0) - off));
  });

  el.vidCmpMergeMetaCheck.addEventListener("change", () => {
    if (el.dupMergeMetaCheck) el.dupMergeMetaCheck.checked = el.vidCmpMergeMetaCheck.checked;
  });
  el.vidCmpKeepABtn.addEventListener("click", () => {
    const grp = getActiveCompareGroup();
    if (!grp || !state.videoCompare.idA || !state.videoCompare.idB) return;
    const recIds = grp.items.length === 2
      ? [state.videoCompare.idB]
      : [state.videoCompare.idB];
    resolveDuplicateMultiKeep({
      keepMediaIds: [state.videoCompare.idA],
      recycleMediaIds: recIds,
      mergeMetadata: Boolean(el.vidCmpMergeMetaCheck.checked),
      groupObj: grp,
      fromModal: true,
    });
  });
  el.vidCmpKeepBBtn.addEventListener("click", () => {
    const grp = getActiveCompareGroup();
    if (!grp || !state.videoCompare.idA || !state.videoCompare.idB) return;
    resolveDuplicateMultiKeep({
      keepMediaIds: [state.videoCompare.idB],
      recycleMediaIds: [state.videoCompare.idA],
      mergeMetadata: Boolean(el.vidCmpMergeMetaCheck.checked),
      groupObj: grp,
      fromModal: true,
    });
  });
  el.vidCmpNotDupBtn.addEventListener("click", () => {
    const grp = getActiveCompareGroup();
    if (!grp || !state.videoCompare.idA || !state.videoCompare.idB) return;
    const pairIds = grp.items.length === 2
      ? [state.videoCompare.idA, state.videoCompare.idB]
      : grp.items.map((it) => Number(it.id));
    dismissDuplicatePairOrGroup(pairIds, { fromModal: true });
  });
  el.vidCmpRecycleBothBtn.addEventListener("click", () => {
    const grp = getActiveCompareGroup();
    if (!grp || !state.videoCompare.idA || !state.videoCompare.idB) return;
    requestRecycleAllInDuplicateGroup(grp, {
      fromModal: true,
      triggerEl: el.vidCmpRecycleBothBtn,
      subsetIds: [state.videoCompare.idA, state.videoCompare.idB],
    });
  });
  el.dupSearchInput.addEventListener("input", () => {
    clearTimeout(state.duplicates.searchTimer);
    state.duplicates.searchTimer = setTimeout(() => loadDuplicates(), 220);
  });
  el.manualRenameBtn.addEventListener("click", () => {
    if (!state.currentMedia) return;
    const plan = state.currentMedia.rename_plan;
    openRenameOverrideModal({
      mediaId: state.currentMedia.id,
      currentFilename: state.currentMedia.filename,
      originalFilename: state.currentMedia.original_filename || state.currentMedia.filename,
      autoFilename: plan ? plan.proposed_filename : state.currentMedia.filename,
      proposedOverride: plan?.validation?.proposed_override || "",
      errors: plan?.validation && !plan.validation.valid ? plan.validation.errors : [],
    });
  });
  el.writeMetaNowBtn.addEventListener("click", () => writeMetadataForCurrentMedia());
  el.metadataWriteModeSelect.addEventListener("change", () => saveMetadataWritePreferences());
  el.metadataPreserveMtimeCheck.addEventListener("change", () => saveMetadataWritePreferences());

  // Feature F-20: Bulk Multi-Select Mode & Action Bar Listeners
  el.libraryBulkModeBtn.addEventListener("click", () => toggleBulkMode());
  el.collectionsBulkModeBtn.addEventListener("click", () => toggleBulkMode());
  el.bulkSelectVisibleBtn.addEventListener("click", () => selectAllVisibleBulkItems());
  el.bulkClearSelectionBtn.addEventListener("click", () => clearBulkSelection());
  el.bulkExitModeBtn.addEventListener("click", () => toggleBulkMode(false));
  el.bulkTagSelect.addEventListener("change", () => syncBulkActionBar());
  el.bulkApplyTagBtn.addEventListener("click", () => runBulkTagOperation(true));
  el.bulkRemoveTagBtn.addEventListener("click", () => runBulkTagOperation(false));
  el.bulkFavBtn.addEventListener("click", () => runBulkFavoriteOperation(true));
  el.bulkUnfavBtn.addEventListener("click", () => runBulkFavoriteOperation(false));
  el.bulkRecycleBtn.addEventListener("click", () => requestBulkRecycleSelected());

  el.fileRenameHistoryBtn.addEventListener("click", () => {
    if (state.currentMedia) openFileHistoryModal(state.currentMedia.id);
  });

  // Override & File History Modals (US-4.1.4 & US-4.4)
  el.useProposedSafeNameBtn.addEventListener("click", () => {
    if (state.overrideContext?.proposedOverride) {
      el.renameOverrideInput.value = state.overrideContext.proposedOverride;
      el.renameOverrideInput.focus();
    }
  });
  el.renameOverrideCancelBtn.addEventListener("click", closeRenameOverrideModal);
  el.renameOverrideForm.addEventListener("submit", submitRenameOverrideForm);
  el.renameOverrideModal.addEventListener("click", (event) => {
    if (event.target === el.renameOverrideModal) closeRenameOverrideModal();
  });
  el.fileHistoryCloseBtn.addEventListener("click", closeFileHistoryModal);
  el.fileHistoryModal.addEventListener("click", (event) => {
    if (event.target === el.fileHistoryModal) closeFileHistoryModal();
  });
  el.revertToOriginalBtn.addEventListener("click", () => {
    if (state.historyMediaId !== null) {
      revertMediaFilename(state.historyMediaId, { to_original: true });
    }
  });

  // Dedicated Rename Tab Listeners (US-4.5)
  el.renameViewTab.addEventListener("click", () => switchView("rename"));
  el.renameModePendingBtn.addEventListener("click", () => switchRenameSubmode("pending"));
  el.renameModeHistoryBtn.addEventListener("click", () => switchRenameSubmode("history"));
  el.renameScopeSelect.addEventListener("change", () => { syncRenameSelectionBar(); loadPendingRenames().catch((e) => showToast(e.message, true)); });
  el.renameTagFilter.addEventListener("change", () => loadPendingRenames().catch((e) => showToast(e.message, true)));
  el.renameTypeFilter.addEventListener("change", async () => {
    try {
      await loadRenameExtensions(el.renameTypeFilter.value);
      await loadPendingRenames();
    } catch (e) { showToast(e.message, true); }
  });
  el.renameExtFilter.addEventListener("change", () => loadPendingRenames().catch((e) => showToast(e.message, true)));
  el.renameOrigOpSelect.addEventListener("change", () => loadPendingRenames().catch((e) => showToast(e.message, true)));
  el.renameOrigInput.addEventListener("input", () => {
    clearTimeout(state.renameTab.searchTimer);
    state.renameTab.searchTimer = setTimeout(
      () => loadPendingRenames().catch((e) => showToast(e.message, true)),
      220,
    );
  });
  el.refreshRenameBtn.addEventListener("click", () => loadPendingRenames().catch((e) => showToast(e.message, true)));
  el.renameSelectAllCheck.addEventListener("change", () => {
    if (el.renameSelectAllCheck.checked) {
      state.renameTab.items.forEach((it) => state.renameTab.selectedIds.add(it.id));
    } else {
      state.renameTab.selectedIds.clear();
    }
    renderPendingRenamesList();
    syncRenameSelectionBar();
  });
  el.renameSelectedBtn.addEventListener("click", () => executeBatchRename(false));
  el.renameAllPendingBtn.addEventListener("click", () => executeBatchRename(true));
  el.renameHistorySearchInput.addEventListener("input", () => {
    clearTimeout(state.renameTab.historyTimer);
    state.renameTab.historyTimer = setTimeout(
      () => loadGlobalRenameHistory().catch((e) => showToast(e.message, true)),
      220,
    );
  });
  el.refreshRenameHistoryBtn.addEventListener("click", () => loadGlobalRenameHistory().catch((e) => showToast(e.message, true)));
  el.refreshQueueBtn.addEventListener("click", () => loadQueue());
  el.queueFilter.addEventListener("change", () => loadQueue(null));
  el.tagFilter.addEventListener("change", () => {
    if (typeof syncExtraQueueFiltersBadge === "function") syncExtraQueueFiltersBadge();
    loadQueue(null);
  });
  el.mediaTypeFilter.addEventListener("change", async () => {
    try {
      await loadExtensions(el.mediaTypeFilter.value);
      if (typeof syncExtraQueueFiltersBadge === "function") syncExtraQueueFiltersBadge();
      await loadQueue(null);
    } catch (error) { showToast(error.message, true); }
  });
  el.extensionFilter.addEventListener("change", () => {
    if (typeof syncExtraQueueFiltersBadge === "function") syncExtraQueueFiltersBadge();
    loadQueue(null);
  });
  el.tagOmniInput.addEventListener("input", () => {
    el.tagMessage.textContent = "";
    renderTagList();
  });
  el.tagOmniForm.addEventListener("submit", createOrToggleFromOmni);
  el.newTagOptionsBtn.addEventListener("click", () => {
    const nextHidden = !el.newTagOptionsPanel.hidden;
    el.newTagOptionsPanel.hidden = nextHidden;
    el.newTagOptionsBtn.setAttribute("aria-expanded", String(!nextHidden));
    el.newTagOptionsBtn.textContent = `${nextHidden ? "▸" : "▾"} New tag options (priority, parent, collection)`;
  });
  el.openTagConfigBtn.addEventListener("click", () => { pushNavCheckpoint(); switchView("tags"); });
  el.searchInput.addEventListener("input", () => {
    clearTimeout(state.searchTimer);
    state.searchTimer = setTimeout(() => loadQueue(null), 250);
  });

  // Universal Tag Sort Controls (F-11 — across Assign, Library, Collections, and Tag Config)
  [el.assignTagSortBy, el.libraryTagSortBy, el.collectionsTagSortBy, el.configTagSortBy].forEach((sel) => {
    sel.addEventListener("change", () => updateTagSort(sel.value, false));
  });
  [el.assignTagSortDirBtn, el.libraryTagSortDirBtn, el.collectionsTagSortDirBtn, el.configTagSortDirBtn].forEach((btn) => {
    btn.addEventListener("click", () => updateTagSort(null, true));
  });

  // Feature F-07: Persistent Back Navigation & Queue/Library Reaction Filters
  el.navBackBtn.addEventListener("click", () => popNavCheckpoint());
  el.queueReactionFilter.addEventListener("change", () => {
    if (typeof syncExtraQueueFiltersBadge === "function") syncExtraQueueFiltersBadge();
    loadQueue(null);
  });
  el.libraryReactionFilter.addEventListener("change", () =>
    loadLibraryMedia(true).catch((err) => showToast(err.message, true)),
  );
  el.libraryEditSelectedTagBtn.addEventListener("click", () => {
    if (state.library.tagId !== null) openTagInEditor(state.library.tagId);
  });

  // Feature F-05: Video Thumbnail Preview & Paused-Frame Manual Override Listeners
  el.usePausedFrameCheck.addEventListener("change", handlePausedFrameCheckboxChange);
  el.captureCurrentFrameBtn.addEventListener("click", async () => {
    el.usePausedFrameCheck.checked = true;
    await captureCurrentPausedFrameThumbnail();
  });
  el.regenMiddleThumbBtn.addEventListener("click", async () => {
    if (!state.currentMedia || state.currentMedia.media_type !== "video") return;
    try {
      const saved = await generateAutomaticMiddleThumbnail(state.currentMedia.id, {
        forceOverwriteManual: true,
      });
      if (saved) showToast(`Generated middle-frame thumbnail (${saved.thumbnail_width}×${saved.thumbnail_height}px)`);
    } catch (error) {
      showToast(error.message, true);
    }
  });
  el.videoThumbPreviewBtn.addEventListener("click", () => {
    if (!state.currentVideo || !state.currentMedia) return;
    state.currentVideo.pause();
    const targetSec = state.currentMedia.thumbnail_frame_sec;
    if (targetSec !== null && targetSec !== undefined && Number.isFinite(Number(targetSec))) {
      state.currentVideo.currentTime = Number(targetSec);
      showToast(`Jumped to thumbnail frame @ ${formatTimecode(targetSec)}`);
    } else if (Number.isFinite(state.currentVideo.duration) && state.currentVideo.duration > 0) {
      state.currentVideo.currentTime = state.currentVideo.duration / 2;
    }
  });

  // Feature F-06: Collections Screen Listeners
  el.collectionsViewTab.addEventListener("click", () => switchView("collections"));
  el.peopleViewTab.addEventListener("click", () => switchView("people"));
  el.collectionsSearchInput.addEventListener("input", renderCollectionsView);
  el.collectionsMediaSearchInput.addEventListener("input", () => {
    clearTimeout(state.collections.mediaSearchTimer);
    state.collections.mediaSearchTimer = setTimeout(renderCollectionsView, 180);
  });
  el.refreshCollectionsBtn.addEventListener("click", () =>
    loadCollections().catch((err) => showToast(err.message, true)),
  );
  el.manageCollectionsBtn.addEventListener("click", () => {
    pushNavCheckpoint();
    el.tagConfigFilter.value = "collections";
    switchView("tags");
  });
  el.collectionEditTagBtn.addEventListener("click", () => {
    if (state.collections.selectedTagId !== null) {
      openTagInEditor(state.collections.selectedTagId);
    }
  });
  el.collectionReviewQueueBtn.addEventListener("click", () => {
    const col = state.collections.list.find((c) => c.tag.id === state.collections.selectedTagId);
    if (col && col.all_items.length > 0) {
      navigateToMediaInReview(col.all_items[0].id, { filterTagId: col.tag.id });
    }
  });

  // Tag Configuration View Listeners (F-03)
  el.tagsViewTab.addEventListener("click", () => switchView("tags"));
  // Feature F-73 (M25A): Manual Groups & Relationships Manager Listeners
  el.relGroupForm.addEventListener("submit", (ev) => submitRelGroupForm(ev));
  el.relGroupCancelEditBtn.addEventListener("click", () => resetRelGroupEditForm());
  el.relClearSelectionBtn.addEventListener("click", () => {
    state.relationships.selectedGroupIds.clear();
    renderRelationshipsManagerCard();
  });
  el.relCreateRelationshipBtn.addEventListener("click", () => createRelationshipFromSelectedGroups());
  // Feature F-74 (M25B): Weaver & Quick Tag Modal Multi-Grouping Relationship Builder Listeners
  el.weaverRelToggleBtn.addEventListener("click", () => toggleWeaverRelBuilderDrawer());
  el.weaverRelManageBtn.addEventListener("click", () => {
    pushNavCheckpoint("Weaver Stage");
    switchView("tags");
    setTimeout(() => el.relManagerCard?.scrollIntoView({ behavior: "smooth", block: "start" }), 60);
  });
  el.weaverRelQuickGroupForm.addEventListener("submit", (ev) => submitWeaverQuickGroupForm(ev));
  el.weaverRelClearBtn.addEventListener("click", () => {
    state.relationships.weaverSelectedGroupIds.clear();
    renderWeaverRelationshipsPanel();
  });
  el.weaverRelApplyBtn.addEventListener("click", () => applySelectedWeaverRelGrouping());

  el.miniPlayerRelToggleBtn.addEventListener("click", () => toggleMiniPlayerRelDrawer());
  el.miniPlayerRelClearBtn.addEventListener("click", () => {
    state.relationships.modalSelectedGroupIds.clear();
    renderMiniPlayerRelationshipsSection();
  });
  el.miniPlayerRelApplyBtn.addEventListener("click", () => applySelectedMiniPlayerRelGrouping());
  // Epic E-01 (M32A): `⬆ Molt` New Version Launcher & App-Folder Data Pre-Loader Listeners
  el.moltTopbarBtn.addEventListener("click", () => openMoltUpgradeModal());
  el.moltModalCloseBtn.addEventListener("click", () => closeMoltUpgradeModal());
  el.moltModalCancelBtn.addEventListener("click", () => closeMoltUpgradeModal());
  el.moltUpgradeModal.addEventListener("click", (ev) => {
    if (ev.target === el.moltUpgradeModal) closeMoltUpgradeModal();
  });
  el.moltRescanCandidatesBtn.addEventListener("click", () => refreshMoltCandidates());
  el.moltScanCustomDirBtn.addEventListener("click", () => refreshMoltCandidates());
  el.moltZipFileInput.addEventListener("change", () => {
    const f = el.moltZipFileInput.files?.[0];
    if (f) {
      stagePickedMoltZipFile(f);
      el.moltZipFileInput.value = "";
    }
  });
  el.moltLaunchForm.addEventListener("submit", (ev) => executeMoltVersionLaunch(ev));
  // Epic E-01 (M32B / Feature F-85): Config Manual-Load Old Version Data Listeners
  el.settingsOpenMoltManualLoadBtn.addEventListener("click", () => jumpToMoltManualLoadInSettings());
  el.moltOpenManualLoadBtn.addEventListener("click", () => jumpToMoltManualLoadInSettings());
  el.moltOldRescanBtn.addEventListener("click", () => refreshMoltOldVersionSources());
  el.moltOldVersionSelect.addEventListener("change", () => {
    if (el.moltOldSourceInput) el.moltOldSourceInput.value = "";
    clearOldVersionDataPreview();
  });
  el.moltOldFileInput.addEventListener("change", () => {
    const f = el.moltOldFileInput.files?.[0];
    if (f) {
      stagePickedOldVersionFile(f);
      el.moltOldFileInput.value = "";
    }
  });
  el.moltOldPreviewBtn.addEventListener("click", () => requestOldVersionDataPreview());
  el.moltOldCancelPreviewBtn.addEventListener("click", () => {
    clearOldVersionDataPreview();
    setMoltOldStatusMessage("");
  });
  el.moltOldConfirmLoadBtn.addEventListener("click", () => confirmAndExecuteOldVersionDataLoad());
  el.cfgTagNameInput.addEventListener("input", updateDelimiterHint);
  el.cfgClearAbbrevBtn.addEventListener("click", () => {
    el.cfgTagAbbrevInput.value = "";
    el.cfgTagAbbrevInput.focus();
  });
  el.toggleCollapseRelTagsBtn.addEventListener("click", () => {
    if (typeof toggleCollapseRelationshipTags === "function") toggleCollapseRelationshipTags();
  });
  el.cfgAddRelatedTagBtn.addEventListener("click", () => addRelatedTagFromCfgEditor());
  el.tagWebShowRelatedBtn.addEventListener("click", () => toggleTagWebRelatedArcs());
  el.tagWebInspAddRelatedBtn.addEventListener("click", async () => {
    const selId = state.tagGraph.selectedNodeId;
    const peerVal = el.tagWebInspRelatedSelect?.value;
    if (selId && peerVal && /^\d+$/.test(peerVal)) {
      el.tagWebInspRelatedSelect.value = "";
      await toggleSingleTagRelation(selId, Number(peerVal), true);
    }
  });
  el.cfgClearPriorityBtn.addEventListener("click", () => {
    el.cfgTagPriorityInput.value = "";
    el.cfgTagPriorityInput.focus();
  });
  el.tagEditorResetBtn.addEventListener("click", resetTagEditor);
  el.tagConfigForm.addEventListener("submit", submitTagConfigForm);
  el.cfgDeleteTagBtn.addEventListener("click", () => {
    if (state.editingTagId !== null) requestDeleteTag(state.editingTagId, el.cfgDeleteTagBtn);
  });
  el.conflictDismissBtn.addEventListener("click", dismissPriorityConflictAdvisor);
  el.tagConfigSearch.addEventListener("input", renderTagConfigList);
  el.tagConfigFilter.addEventListener("change", renderTagConfigList);
  el.batchPrioritySaveBtn.addEventListener("click", saveStagedBatchPriorities);
  el.batchPriorityDiscardBtn.addEventListener("click", discardStagedBatchPriorities);
  el.undoBtn.addEventListener("click", () => runHistoryAction("undo"));
  el.redoBtn.addEventListener("click", () => runHistoryAction("redo"));
  el.favoriteBtn.addEventListener("click", () => toggleFavorite());
  el.recycleCurrentBtn.addEventListener("click", () => {
    if (state.currentMedia) recycleMediaItem(state.currentMedia.id, { advanceQueue: true });
  });
  el.libraryFavFilterBtn.addEventListener("click", () => {
    state.library.favoritesOnly = !state.library.favoritesOnly;
    syncLibraryFavFilterButton();
    loadLibraryMedia(true).catch((err) => showToast(err.message, true));
  });
  // Feature F-31 User Account Switcher & Folklore Generator Listeners
  el.activeUserBtn.addEventListener("click", () => {
    const nextHidden = !el.userAccountPopover.hidden;
    el.userAccountPopover.hidden = nextHidden;
    el.activeUserBtn.setAttribute("aria-expanded", String(!nextHidden));
    if (!nextHidden) {
      loadUsersList();
      el.usernameInput.focus();
    }
  });
  el.userPopoverCloseBtn.addEventListener("click", () => {
    el.userAccountPopover.hidden = true;
    el.activeUserBtn.setAttribute("aria-expanded", "false");
  });
  document.addEventListener("click", (ev) => {
    if (!el.userAccountPopover.hidden && !el.userPickerAnchor.contains(ev.target)) {
      el.userAccountPopover.hidden = true;
      el.activeUserBtn.setAttribute("aria-expanded", "false");
    }
  });
  el.userAccountForm.addEventListener("submit", (ev) => {
    ev.preventDefault();
    switchActiveUser(el.usernameInput.value);
  });
  el.generateFolkloreBtn.addEventListener("click", () => generateFolkloreNameSuggestions());

  // Feature F-24, F-47 & B-003 Previous-Version SQLite Database Import Modal Listeners
  el.dbImportToggleBtn.addEventListener("click", () => openDbImportModal(el.dbImportToggleBtn));
  el.refreshDbCandidatesBtn.addEventListener("click", () => loadDbImportStatus());
  el.manualDbImportForm.addEventListener("submit", (ev) => {
    ev.preventDefault();
    executeSqliteDbImport(el.manualDbPathInput.value, el.manualDbThumbsDirInput ? el.manualDbThumbsDirInput.value : "");
  });
  el.dbImportModalCloseBtn.addEventListener("click", closeDbImportModal);
  el.dbImportModalDoneBtn.addEventListener("click", closeDbImportModal);
  el.dbImportModal.addEventListener("click", (ev) => {
    if (ev.target === el.dbImportModal) closeDbImportModal();
  });
  el.modalRescanDbsBtn.addEventListener("click", () => loadDbImportStatus());
  el.modalDbFileInput.addEventListener("change", () => {
    const f = el.modalDbFileInput.files?.[0];
    el.modalSelectedDbFileLabel.textContent = f
      ? `${f.name} (${humanBytes(f.size)}) — click “Import Selected File”`
      : "No file chosen yet";
    if (f) setDbImportModalStatusBox("", "success");
  });
  el.modalUploadDbBtn.addEventListener("click", () => uploadAndImportPickedSqliteFile());
  el.modalManualDbForm.addEventListener("submit", (ev) => {
    ev.preventDefault();
    executeSqliteDbImport(el.modalDbPathInput.value, el.modalDbThumbsDirInput ? el.modalDbThumbsDirInput.value : "");
  });

  // Feature F-33 User Activity History Dashboard Listeners
  el.activityViewTab.addEventListener("click", () => switchView("activity"));
  el.activityUserFilter.addEventListener("change", () => loadUserActivityDashboard());
  el.activityCategoryFilter.addEventListener("change", () => loadUserActivityDashboard());
  el.activitySearchInput.addEventListener("input", () => {
    clearTimeout(state.activity.searchTimer);
    state.activity.searchTimer = setTimeout(() => loadUserActivityDashboard(), 200);
  });
  el.refreshActivityBtn.addEventListener("click", () => loadUserActivityDashboard());

  // Feature F-25 & F-26 Multi-Catalog Management & Scope Listeners
  el.globalCatalogSelect.addEventListener("change", () => setGlobalCatalogScope(el.globalCatalogSelect.value));
  el.catalogsViewTab.addEventListener("click", () => switchView("catalogs"));
  el.scanAllCatalogsBtn.addEventListener("click", () => scanAllCatalogsNow());
  el.refreshCatalogsBtn.addEventListener("click", () => loadCatalogs());
  el.catalogForm.addEventListener("submit", (ev) => submitCatalogForm(ev));
  el.catalogFormResetBtn.addEventListener("click", () => resetCatalogForm());

  // Feature F-34 Review Queue Untagged/All Segmented Pills & 11-Mode Sorting Listeners
  document.querySelectorAll(".queue-mode-pill[data-queue-mode]").forEach((btn) => {
    btn.addEventListener("click", () => setQueueFilterMode(btn.dataset.queueMode));
  });
  el.queueSortBy.addEventListener("change", () => updateQueueSort(el.queueSortBy.value, false));
  el.queueSortDirBtn.addEventListener("click", () => updateQueueSort(null, true));
  el.queueReshuffleBtn.addEventListener("click", () => reshuffleQueue());

  // Feature F-32 Username-Attributed Media Comments Listeners
  el.commentUsernameInput.addEventListener("input", () => {
    el.commentUsernameInput.dataset.userEdited = "1";
  });
  el.mediaCommentForm.addEventListener("submit", (ev) => submitNewMediaComment(ev));

  // Feature F-58 Extended Media Metadata Notes & Custom Details Listeners
  el.mediaDetailsToggleBtn.addEventListener("click", () => toggleMediaDetailsPanel());
  el.detailAddCustomFieldBtn.addEventListener("click", () => addCustomDetailFieldRow("", "", true));
  el.detailResetBtn.addEventListener("click", () => renderMediaDetailsPanel(state.currentMedia));
  el.mediaDetailsForm.addEventListener("submit", (ev) => submitMediaDetailsForm(ev));
  [
    el.detailDisplayNameInput,
    el.detailCreatorInput,
    el.detailSourceInput,
    el.detailRecordedDateInput,
    el.detailLocationInput,
    el.detailNotesTextarea,
  ].forEach((inp) => inp.addEventListener("input", () => markMediaDetailsDirty(true)));
  setInterval(() => {
    if (!el.commentPinTimeWrap.hidden) updateCommentPinTimestampLabel();
  }, 500);

  // Feature F-29 & F-30 Consolidated Settings Tab & Batch Thumbnail Runner Listeners
  el.settingsViewTab.addEventListener("click", () => switchView("settings"));
  el.thumbBarSettingsBtn.addEventListener("click", () => {
    pushNavCheckpoint("Before Config");
    state.settingsSubtab = "thumbnails";
    switchView("settings");
  });
  el.renameMetaSettingsBtn.addEventListener("click", () => {
    pushNavCheckpoint("Before Config");
    state.settingsSubtab = "playback";
    switchView("settings");
  });
  el.settingsOpenDbImportBtn.addEventListener("click", () => {
    openDbImportModal(el.settingsOpenDbImportBtn);
  });
  el.settingsOpenCatalogsBtn.addEventListener("click", () => switchView("catalogs"));
  // Feature F-67 (M19D): 5-Tab Settings & Consolidated Catalogs + DB Import Hub Listeners
  el.setSubtabPlaybackBtn.addEventListener("click", () => switchSettingsSubtab("playback"));
  el.setSubtabThumbsBtn.addEventListener("click", () => switchSettingsSubtab("thumbnails"));
  el.setSubtabVidDedupBtn.addEventListener("click", () => switchSettingsSubtab("video_dedup"));
  el.setSubtabFacesBtn.addEventListener("click", () => switchSettingsSubtab("faces"));
  el.setSubtabPortabilityBtn.addEventListener("click", () => switchSettingsSubtab("portability"));
  el.setSubtabEnvBtn.addEventListener("click", () => switchSettingsSubtab("environment"));
  el.envRefreshBtn.addEventListener("click", () => loadEnvironmentPathsInSettings());
  el.envResetPathsBtn.addEventListener("click", () => requestResetEnvironmentPaths());
  el.envPathsForm.addEventListener("submit", (ev) => saveEnvironmentPathsFromSettings(ev));
  el.startupRefreshTraceBtn.addEventListener("click", () => loadStartupDiagnosticsInSettings());
  el.startupCopyTraceBtn.addEventListener("click", () => copyStartupDiagnosticsTrace());
  el.setPortabilityOpenDbBtn.addEventListener("click", () => openDbImportModal(el.setPortabilityOpenDbBtn));

  el.catalogsOpenDbModalBtn.addEventListener("click", () => openDbImportModal(el.catalogsOpenDbModalBtn));
  el.catalogsLaunchDbModalBtn.addEventListener("click", () => openDbImportModal(el.catalogsLaunchDbModalBtn));
  el.catalogsRescanDbsBtn.addEventListener("click", () => loadDbImportStatus());

  el.setDefaultMuteCheck.addEventListener("change", async () => {
    state.config.muted = el.setDefaultMuteCheck.checked;
    syncPlayerButtons();
    await saveSettings({ muted: state.config.muted });
  });
  el.setAutoAdvanceCheck.addEventListener("change", async () => {
    state.config.auto_advance = el.setAutoAdvanceCheck.checked;
    el.autoAdvanceToggle.checked = state.config.auto_advance;
    await saveSettings({ auto_advance: state.config.auto_advance });
  });
  el.setRenameOnNextCheck.addEventListener("change", async () => {
    state.config.rename_on_next = el.setRenameOnNextCheck.checked;
    el.renameOnNextCheck.checked = state.config.rename_on_next;
    updateNavigation();
    await saveSettings({ rename_on_next: state.config.rename_on_next });
  });
  el.setPlaybackRateSelect.addEventListener("change", async () => {
    state.config.playback_rate = Number(el.setPlaybackRateSelect.value) || 1;
    syncPlayerButtons();
    await saveSettings({ playback_rate: state.config.playback_rate });
  });
  el.setDefaultQueueFilterSelect.addEventListener("change", async () => {
    state.config.default_queue_filter = el.setDefaultQueueFilterSelect.value;
    await saveSettings({ default_queue_filter: state.config.default_queue_filter });
    await setQueueFilterMode(state.config.default_queue_filter);
  });
  el.setQueueSortBySelect.addEventListener("change", () => updateQueueSort(el.setQueueSortBySelect.value, false));
  el.setQueueSortDirSelect.addEventListener("change", async () => {
    state.config.queue_sort_dir = el.setQueueSortDirSelect.value;
    syncQueueSortControls();
    await saveSettings({ queue_sort_dir: state.config.queue_sort_dir });
  });
  el.setRenameMoveEnabledCheck.addEventListener("change", () =>
    saveRenameMovePreferences({
      enabled: el.setRenameMoveEnabledCheck.checked,
      dirText: el.setRenameMoveDirInput.value.trim(),
    }),
  );
  el.setMoveDirForm.addEventListener("submit", (ev) => {
    ev.preventDefault();
    saveRenameMovePreferences({
      enabled: el.setRenameMoveEnabledCheck.checked,
      dirText: el.setRenameMoveDirInput.value.trim(),
    });
  });
  el.setMetadataWriteModeSelect.addEventListener("change", async () => {
    el.metadataWriteModeSelect.value = el.setMetadataWriteModeSelect.value;
    await saveMetadataWritePreferences();
  });
  el.setMetadataPreserveMtimeCheck.addEventListener("change", async () => {
    el.metadataPreserveMtimeCheck.checked = el.setMetadataPreserveMtimeCheck.checked;
    await saveMetadataWritePreferences();
  });
  el.setTagSortBySelect.addEventListener("change", () => updateTagSort(el.setTagSortBySelect.value, false));
  el.setTagSortDirSelect.addEventListener("change", async () => {
    state.config.tag_sort_dir = el.setTagSortDirSelect.value;
    syncTagSortControls();
    rebuildAllTagViews();
    await saveSettings({ tag_sort_dir: state.config.tag_sort_dir });
  });
  el.setLibraryPageSizeSelect.addEventListener("change", async () => {
    const ps = Number(el.setLibraryPageSizeSelect.value) || 80;
    state.config.library_page_size = ps;
    state.library.limit = ps;
    state.library.offset = 0;
    await saveSettings({ library_page_size: ps });
    showToast(`Library page size set to ${ps} cards`);
  });

  el.setThumbQualityRange.addEventListener("input", () => {
    el.setThumbQualityValue.textContent = `${el.setThumbQualityRange.value}%`;
  });
  el.setThumbSamplingModeSelect.addEventListener("change", () => updateThumbnailSamplingSummaryBadge());
  el.setThumbIntervalSecInput.addEventListener("input", () => updateThumbnailSamplingSummaryBadge());
  el.setThumbFixedCountInput.addEventListener("input", () => updateThumbnailSamplingSummaryBadge());
  el.setSaveThumbConfigBtn.addEventListener("click", () => saveThumbnailEncodingSettings());

  // Feature F-57: Settings Perceptual Video Deduplication & Dismissed Pairs Listeners
  el.setVidDupMinSimRange.addEventListener("input", () => {
    el.setVidDupMinSimValue.textContent = `${el.setVidDupMinSimRange.value}%`;
  });
  el.setSaveVidDupConfigBtn.addEventListener("click", () => saveVideoDedupPreferences());
  el.setClearVidFpCacheBtn.addEventListener("click", () => requestClearVideoFingerprintCache());
  el.setRefreshDismissedPairsBtn.addEventListener("click", () => loadDismissedDuplicatePairsInSettings());

  // Feature F-59: Hybrid Local Face Detector & 128-D Embedding Indexer Listeners
  el.setFaceRefreshBtn.addEventListener("click", () => refreshFaceIndexStatus());
  el.setFaceStartIndexBtn.addEventListener("click", () => startFaceIndexing());
  el.setFaceCancelIndexBtn.addEventListener("click", () => cancelFaceIndexing());
  el.setClearFaceCacheBtn.addEventListener("click", () => requestClearFaceIndexCache());
  el.setFaceMatchMinSimRange.addEventListener("input", () => {
    el.setFaceMatchMinSimValue.textContent = `${el.setFaceMatchMinSimRange.value}%`;
  });
  el.setFaceClusterMinSimRange.addEventListener("input", () => {
    el.setFaceClusterMinSimValue.textContent = `${el.setFaceClusterMinSimRange.value}%`;
  });
  el.setSaveFaceConfigBtn.addEventListener("click", () => saveFaceRecognitionPreferences());
  el.setOnnxFileInput.addEventListener("change", () => {
    const f = el.setOnnxFileInput.files?.[0];
    if (el.setSelectedOnnxLabel) {
      el.setSelectedOnnxLabel.textContent = f
        ? `Selected: ${f.name} (${humanBytes(f.size)}) — click “Stage Model”`
        : "No .onnx file selected";
    }
  });
  el.setUploadOnnxBtn.addEventListener("click", () => uploadAndStageLocalOnnxModel());
  el.setRefreshRejectedFacesBtn.addEventListener("click", () => loadRejectedFaceDecisionsInSettings());

  // Feature F-61: People Workspace, Potential-Match Confirmation Queue & Stage Face Overlays Listeners
  el.peopleRunFaceIndexBtn.addEventListener("click", () => startFaceIndexing());
  el.peopleStopFaceIndexBtn.addEventListener("click", () => cancelFaceIndexing());
  el.peopleSubSuggestionsBtn.addEventListener("click", () => switchPeopleSubmode("suggestions"));
  el.peopleSubRosterBtn.addEventListener("click", () => switchPeopleSubmode("roster"));
  el.peopleSubClustersBtn.addEventListener("click", () => switchPeopleSubmode("clusters"));
  el.peopleFilterPersonSelect.addEventListener("change", () => {
    state.people.filterPersonId = el.peopleFilterPersonSelect.value;
    loadPeopleWorkspace();
  });
  el.peopleMinSimRange.addEventListener("input", () => {
    state.people.minSimilarity = Number(el.peopleMinSimRange.value) || 72;
    el.peopleMinSimValue.textContent = `${state.people.minSimilarity}%`;
  });
  el.peopleMinSimRange.addEventListener("change", () => {
    state.people.minSimilarity = Number(el.peopleMinSimRange.value) || 72;
    loadPeopleWorkspace();
  });
  el.peopleSearchInput.addEventListener("input", () => {
    clearTimeout(state.people.searchTimer);
    state.people.searchTimer = setTimeout(() => renderPeopleWorkspaceCurrentSubmode(), 150);
  });
  el.peopleRefreshBtn.addEventListener("click", () => loadPeopleWorkspace());

  el.peopleSelectAllCheck.addEventListener("change", () => {
    const vis = getFilteredPeopleSuggestions();
    if (el.peopleSelectAllCheck.checked) {
      vis.forEach((s) => state.people.selectedFaceIds.add(Number(s.face_id)));
    } else {
      vis.forEach((s) => state.people.selectedFaceIds.delete(Number(s.face_id)));
    }
    renderPeopleSuggestionsView();
  });
  el.peopleBatchConfirmBtn.addEventListener("click", () => runBatchPeopleDecision("confirm"));
  el.peopleBatchRejectBtn.addEventListener("click", () => runBatchPeopleDecision("reject"));
  el.peopleBatchIgnoreBtn.addEventListener("click", () => runBatchPeopleDecision("ignore"));

  el.personCreateForm.addEventListener("submit", (ev) => submitPersonRosterForm(ev));
  el.personEditCancelBtn.addEventListener("click", () => resetPersonRosterForm());
  el.personMergeBtn.addEventListener("click", () => submitMergePeople());

  el.libraryClearPersonFilterBtn.addEventListener("click", () => clearLibraryPersonFilter());
  el.libraryOpenPeopleTabBtn.addEventListener("click", () => switchView("people"));

  el.stageFacesToggleBtn.addEventListener("click", () => toggleStageFacesOverlay());
  el.stageDrawFaceBtn.addEventListener("click", () => toggleStageDrawFaceMode());
  el.stageFaceCloseBtn.addEventListener("click", () => toggleStageFacesOverlay(false));
  el.stageScanFacesNowBtn.addEventListener("click", () => scanCurrentStageMediaFacesNow());
  el.stageFaceAssignForm.addEventListener("submit", (ev) => assignSelectedStageFaceName(ev));
  el.stageFaceQuickConfirmBtn.addEventListener("click", () => quickDecideSelectedStageFace("confirm"));
  el.stageFaceQuickRejectBtn.addEventListener("click", () => quickDecideSelectedStageFace("reject"));
  el.stageFaceIgnoreBtn.addEventListener("click", () => quickDecideSelectedStageFace("ignore"));

  [
    el.batchThumbScopeSelect, el.batchThumbCatalogSelect, el.batchThumbTagSelect,
    el.batchThumbIncludeChildrenCheck, el.batchThumbTypeSelect, el.batchThumbExtSelect,
    el.batchThumbFavOnlyCheck, el.batchThumbSkipManualCheck,
  ].forEach((ctrl) => ctrl.addEventListener("change", () => refreshBatchThumbnailCandidates()));
  el.batchThumbSearchInput.addEventListener("input", () => refreshBatchThumbnailCandidates());
  el.batchThumbRefreshBtn.addEventListener("click", () => refreshBatchThumbnailCandidates());
  el.batchThumbStartBtn.addEventListener("click", () => runBatchThumbnailGeneration());
  el.batchThumbStopBtn.addEventListener("click", () => {
    state.batchThumb.cancelRequested = true;
  });

  // Feature F-27 & F-28 Graphical Tag Tree & Anansi Web View Listeners
  el.tagModeListBtn.addEventListener("click", () => switchTagManagerMode("list"));
  el.tagModeTreeBtn.addEventListener("click", () => switchTagManagerMode("tree"));
  el.tagModeWebBtn.addEventListener("click", () => switchTagManagerMode("web"));

  el.tagTreeExpandAllBtn.addEventListener("click", () => {
    state.tagGraph.collapsedIds.clear();
    renderTagHierarchyTree();
  });
  el.tagTreeCollapseAllBtn.addEventListener("click", () => {
    state.tags.forEach((t) => {
      if ((t.child_count || 0) > 0) state.tagGraph.collapsedIds.add(Number(t.id));
    });
    renderTagHierarchyTree();
  });
  el.tagRootDropzone.addEventListener("dragover", (ev) => {
    if (!state.tagGraph.draggedTagId) return;
    ev.preventDefault();
    el.tagRootDropzone.classList.add("is-drop-valid");
  });
  el.tagRootDropzone.addEventListener("dragleave", () => {
    el.tagRootDropzone.classList.remove("is-drop-valid");
  });
  el.tagRootDropzone.addEventListener("drop", async (ev) => {
    ev.preventDefault();
    el.tagRootDropzone.classList.remove("is-drop-valid");
    const draggedId = state.tagGraph.draggedTagId || Number(ev.dataTransfer?.getData("text/plain") || 0);
    if (draggedId) await reparentTagViaGraph(draggedId, null);
  });

  el.tagWebZoomInBtn.addEventListener("click", () => {
    state.tagGraph.zoom = Math.min(2.6, (state.tagGraph.zoom || 1) * 1.22);
    applyWebViewBox();
  });
  el.tagWebZoomOutBtn.addEventListener("click", () => {
    state.tagGraph.zoom = Math.max(0.4, (state.tagGraph.zoom || 1) / 1.22);
    applyWebViewBox();
  });
  el.tagWebFitBtn.addEventListener("click", () => {
    state.tagGraph.panX = 0;
    state.tagGraph.panY = 0;
    state.tagGraph.zoom = 1;
    applyWebViewBox();
  });
  el.tagWebPromoteRootBtn.addEventListener("click", async () => {
    if (state.tagGraph.selectedNodeId) {
      await reparentTagViaGraph(state.tagGraph.selectedNodeId, null);
    }
  });
  el.tagWebSvg.addEventListener("wheel", (ev) => {
    ev.preventDefault();
    const factor = ev.deltaY < 0 ? 1.12 : 1 / 1.12;
    state.tagGraph.zoom = Math.max(0.4, Math.min(2.6, (state.tagGraph.zoom || 1) * factor));
    applyWebViewBox();
  }, { passive: false });
  el.tagWebSvg.addEventListener("pointerdown", (ev) => {
    if (ev.target === el.tagWebSvg) {
      state.tagGraph.isPanning = true;
      state.tagGraph.panStartX = ev.clientX;
      state.tagGraph.panStartY = ev.clientY;
    }
  });
  window.addEventListener("pointermove", (ev) => {
    if (!state.tagGraph.isPanning) return;
    const z = Number(state.tagGraph.zoom) || 1;
    state.tagGraph.panX -= (ev.clientX - state.tagGraph.panStartX) / z;
    state.tagGraph.panY -= (ev.clientY - state.tagGraph.panStartY) / z;
    state.tagGraph.panStartX = ev.clientX;
    state.tagGraph.panStartY = ev.clientY;
    applyWebViewBox();
  });
  window.addEventListener("pointerup", () => {
    state.tagGraph.isPanning = false;
    if (state.tagGraph.draggingNodeId) {
      state.tagGraph.draggingNodeId = null;
      state.tagGraph.dropTargetNodeId = null;
      renderTagWebGraph();
    }
  });

  el.tagWebInspCloseBtn.addEventListener("click", () => {
    state.tagGraph.selectedNodeId = null;
    renderTagWebGraph();
  });
  el.tagWebInspBrowseBtn.addEventListener("click", () => {
    if (state.tagGraph.selectedNodeId) navigateToTagInLibrary(state.tagGraph.selectedNodeId);
  });
  el.tagWebInspCollectionBtn.addEventListener("click", async () => {
    const tid = state.tagGraph.selectedNodeId;
    const tObj = state.tags.find((t) => Number(t.id) === Number(tid));
    if (tObj) await saveSingleTagPatch(tid, { is_collection: !tObj.is_collection });
  });
  el.tagWebInspEditBtn.addEventListener("click", () => {
    if (state.tagGraph.selectedNodeId) openTagInEditor(state.tagGraph.selectedNodeId);
  });
  el.tagWebInspDetachBtn.addEventListener("click", async () => {
    if (state.tagGraph.selectedNodeId) await reparentTagViaGraph(state.tagGraph.selectedNodeId, null);
  });

  // Feature F-21 Saved Smart Filter Presets Listeners
  el.assignSavePresetToggleBtn.addEventListener("click", () => {
    el.assignSavePresetForm.hidden = !el.assignSavePresetForm.hidden;
    if (!el.assignSavePresetForm.hidden) el.assignPresetNameInput.focus();
  });
  el.assignPresetCancelBtn.addEventListener("click", () => { el.assignSavePresetForm.hidden = true; });
  el.assignSavePresetForm.addEventListener("submit", (ev) => {
    ev.preventDefault();
    saveSmartFilterPreset("assign");
  });

  el.librarySavePresetToggleBtn.addEventListener("click", () => {
    el.librarySavePresetForm.hidden = !el.librarySavePresetForm.hidden;
    if (!el.librarySavePresetForm.hidden) el.libraryPresetNameInput.focus();
  });
  el.libraryPresetCancelBtn.addEventListener("click", () => { el.librarySavePresetForm.hidden = true; });
  el.librarySavePresetForm.addEventListener("submit", (ev) => {
    ev.preventDefault();
    saveSmartFilterPreset("library");
  });

  // Feature F-19 Local JSON/CSV Snapshot Export & Import Listeners
  el.exportJsonSnapshotBtn.addEventListener("click", () => exportLocalJsonSnapshot());
  el.exportCsvCatalogBtn.addEventListener("click", () => exportLocalCatalogCsv());
  el.refreshExportsListBtn.addEventListener("click", () => loadLocalExportsList());
  el.importSnapshotFileInput.addEventListener("change", async () => {
    const file = el.importSnapshotFileInput.files?.[0];
    if (!file) return;
    el.importSnapshotTextarea.value = await file.text();
    await runSnapshotImportPreview(true);
  });
  el.previewSnapshotImportBtn.addEventListener("click", () => runSnapshotImportPreview(true));
  el.applySnapshotImportBtn.addEventListener("click", () => runSnapshotImportPreview(false));

  // Feature F-52 (M14A) Related Media Preview Listeners
  el.relatedModeAllSomeBtn.addEventListener("click", () => setRelatedMatchMode("all_or_some"));
  el.relatedModeAllBtn.addEventListener("click", () => setRelatedMatchMode("all"));
  el.relatedModeSomeBtn.addEventListener("click", () => setRelatedMatchMode("some_only"));
  el.relatedClearPreviewTagBtn.addEventListener("click", () => clearCandidateTagPreview());

  // Feature F-52 (M14B) Popover Mini-Player Listeners
  el.miniPlayerCloseBtn.addEventListener("click", () => closeRelatedMiniPlayer());
  el.miniPlayerPrevBtn.addEventListener("click", () => stepRelatedMiniPlayer(-1));
  el.miniPlayerNextBtn.addEventListener("click", () => stepRelatedMiniPlayer(1));
  el.miniPlayerOpenQueueBtn.addEventListener("click", async () => {
    const idx = state.relatedMedia.miniIndex;
    const item = state.relatedMedia.quickModalItem || (idx >= 0 ? state.relatedMedia.items?.[idx] : null);
    if (!item) return;
    const activeVid = el.miniPlayerStage?.querySelector("video");
    const curSec = activeVid ? Number(activeVid.currentTime || 0) : null;
    await openMediaOnMainStage(item.id, { seekSec: curSec, autoplay: true });
  });
  el.miniPlayerTagOmniInput.addEventListener("input", () => {
    if (typeof renderMiniPlayerDirectTagsEditor === "function") {
      renderMiniPlayerDirectTagsEditor(state.relatedMedia.quickModalItem);
    }
  });
  el.miniPlayerTagOmniForm.addEventListener("submit", (ev) => submitMiniPlayerTagOmniForm(ev));

  el.recycleViewTab.addEventListener("click", () => switchView("recycle"));
  el.trackerViewTab.addEventListener("click", () => switchView("tracker"));
  el.trackerVerifyBtn.addEventListener("click", () => loadProjectTracker({ verifyOnly: true }));
  el.trackerSubItemsBtn.addEventListener("click", () => switchTrackerSubmode("items"));
  el.trackerSubPrsBtn.addEventListener("click", () => switchTrackerSubmode("prs"));
  el.trackerSubCommitsBtn.addEventListener("click", () => switchTrackerSubmode("commits"));
  el.trackerSubCrsBtn.addEventListener("click", () => switchTrackerSubmode("crs"));

  el.trkFilterMilestone.addEventListener("change", () => renderTrackerAll());
  el.trkFilterType.addEventListener("change", () => renderTrackerAll());
  el.trkFilterStatus.addEventListener("change", () => renderTrackerAll());
  el.trkSearchInput.addEventListener("input", () => {
    clearTimeout(state.tracker.searchTimer);
    state.tracker.searchTimer = setTimeout(() => renderTrackerAll(), 160);
  });

  el.trackerToggleNewItemBtn.addEventListener("click", () => {
    el.trackerNewItemForm.hidden = !el.trackerNewItemForm.hidden;
    if (!el.trackerNewItemForm.hidden) el.trkNewItemTitle.focus();
  });
  el.trkCancelNewItemBtn.addEventListener("click", () => { el.trackerNewItemForm.hidden = true; });
  el.trackerNewItemForm.addEventListener("submit", async (ev) => {
    ev.preventDefault();
    try {
      const res = await api("/api/tracker/work-items", {
        method: "POST",
        body: {
          type: el.trkNewItemType.value,
          id: el.trkNewItemId.value.trim() || null,
          parent_id: el.trkNewItemParent.value.trim() || null,
          milestone: el.trkNewItemMilestone.value.trim() || "M4",
          status: el.trkNewItemStatus.value,
          author: el.trkNewItemAuthor.value,
          title: el.trkNewItemTitle.value.trim(),
          description: el.trkNewItemDesc.value.trim(),
        },
      });
      el.trkNewItemId.value = "";
      el.trkNewItemTitle.value = "";
      el.trkNewItemDesc.value = "";
      el.trackerNewItemForm.hidden = true;
      await loadProjectTracker();
      showToast(`Saved ${res.work_item.id} to project_tracker.json`);
    } catch (err) { showToast(err.message, true); }
  });

  el.trackerToggleCommitBtn.addEventListener("click", () => {
    el.trackerCommitForm.hidden = !el.trackerCommitForm.hidden;
    if (!el.trackerCommitForm.hidden) el.trkCommitMessage.focus();
  });
  el.trkCancelCommitBtn.addEventListener("click", () => { el.trackerCommitForm.hidden = true; });
  el.trackerCommitForm.addEventListener("submit", async (ev) => {
    ev.preventDefault();
    try {
      const res = await api("/api/tracker/commits", {
        method: "POST",
        body: {
          branch: el.trkCommitBranch.value.trim() || null,
          work_item_ids: splitCsvIds(el.trkCommitItems.value),
          author: el.trkCommitAuthor.value,
          allow_empty: el.trkCommitAllowEmpty.checked,
          message: el.trkCommitMessage.value.trim(),
        },
      });
      el.trkCommitMessage.value = "";
      el.trackerCommitForm.hidden = true;
      await loadProjectTracker();
      showToast(`Recorded commit ${res.commit.id}`);
    } catch (err) { showToast(err.message, true); }
  });

  el.trackerToggleNewPrBtn.addEventListener("click", () => {
    el.trackerNewPrForm.hidden = !el.trackerNewPrForm.hidden;
    if (!el.trackerNewPrForm.hidden) el.trkPrTitle.focus();
  });
  el.trkCancelPrBtn.addEventListener("click", () => { el.trackerNewPrForm.hidden = true; });
  el.trackerNewPrForm.addEventListener("submit", async (ev) => {
    ev.preventDefault();
    try {
      const res = await api("/api/tracker/pull-requests", {
        method: "POST",
        body: {
          source_branch: el.trkPrSource.value.trim(),
          target_branch: el.trkPrTarget.value.trim() || "main",
          change_request_id: el.trkPrCrId.value.trim() || null,
          work_item_ids: splitCsvIds(el.trkPrItems.value),
          title: el.trkPrTitle.value.trim(),
          summary: el.trkPrSummary.value.trim(),
        },
      });
      el.trkPrTitle.value = "";
      el.trkPrSummary.value = "";
      el.trackerNewPrForm.hidden = true;
      await loadProjectTracker();
      showToast(`Opened ${res.pull_request.id}`);
    } catch (err) { showToast(err.message, true); }
  });

  el.trackerToggleNewCrBtn.addEventListener("click", () => {
    el.trackerNewCrForm.hidden = !el.trackerNewCrForm.hidden;
    if (!el.trackerNewCrForm.hidden) el.trkCrTitle.focus();
  });
  el.trkCancelCrBtn.addEventListener("click", () => { el.trackerNewCrForm.hidden = true; });
  el.trackerNewCrForm.addEventListener("submit", async (ev) => {
    ev.preventDefault();
    try {
      const res = await api("/api/tracker/change-requests", {
        method: "POST",
        body: {
          risk_level: el.trkCrRisk.value,
          work_item_ids: splitCsvIds(el.trkCrItems.value),
          requested_by: el.trkCrRequester.value,
          title: el.trkCrTitle.value.trim(),
          rationale: el.trkCrRationale.value.trim(),
          impact_summary: el.trkCrImpact.value.trim(),
        },
      });
      el.trkCrTitle.value = "";
      el.trkCrRationale.value = "";
      el.trkCrImpact.value = "";
      el.trackerNewCrForm.hidden = true;
      await loadProjectTracker();
      showToast(`Recorded ${res.change_request.id}`);
    } catch (err) { showToast(err.message, true); }
  });
  el.refreshRecycleBtn.addEventListener("click", () =>
    loadRecycleBin().catch((err) => showToast(err.message, true)),
  );
  el.recycleSearchInput.addEventListener("input", () => {
    clearTimeout(state.recycleBin.searchTimer);
    state.recycleBin.searchTimer = setTimeout(
      () => loadRecycleBin().catch((err) => showToast(err.message, true)),
      220,
    );
  });
  el.recycleSelectAllCheck.addEventListener("change", () => {
    if (el.recycleSelectAllCheck.checked) {
      state.recycleBin.items.forEach((it) => state.recycleBin.selectedIds.add(it.id));
    } else {
      state.recycleBin.selectedIds.clear();
    }
    renderRecycleBinList();
    syncRecycleSelectionBar();
  });
  el.recycleRestoreSelectedBtn.addEventListener("click", () =>
    restoreRecycledItems({ restoreAll: false, mediaIds: [...state.recycleBin.selectedIds] }),
  );
  el.recycleRestoreAllBtn.addEventListener("click", () =>
    restoreRecycledItems({ restoreAll: true }),
  );
  el.recycleDeleteSelectedBtn.addEventListener("click", () =>
    requestPermanentRecycleDelete({
      emptyAll: false,
      mediaIds: [...state.recycleBin.selectedIds],
      triggerEl: el.recycleDeleteSelectedBtn,
    }),
  );
  el.emptyRecycleBinBtn.addEventListener("click", () =>
    requestPermanentRecycleDelete({
      emptyAll: true,
      triggerEl: el.emptyRecycleBinBtn,
    }),
  );
  el.heartBtn.addEventListener("click", () => adjustHeart("increment"));
  el.heartDecBtn.addEventListener("click", () => adjustHeart("decrement"));
  el.heartResetBtn.addEventListener("click", requestHeartReset);
  el.addEmojiBtn.addEventListener("click", toggleEmojiPicker);
  el.emojiPickerCloseBtn.addEventListener("click", closeEmojiPicker);
  el.emojiSearchInput.addEventListener("input", renderEmojiPickerGrids);
  el.customEmojiForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    const token = el.customEmojiInput.value.trim();
    if (!token) {
      el.customEmojiInput.focus();
      return;
    }
    closeEmojiPicker();
    await adjustCustomReaction(token, "increment");
  });
  // Feature F-64: Studio App Shell, Collapsible Left Rail & Command-Bar Popover Listeners
  el.studioRailToggleBtn.addEventListener("click", () => toggleStudioLeftRail());
  el.nowPlayingStageBtn.addEventListener("click", () => returnToMainStageFromPill());
  el.scanPopoverBtn.addEventListener("click", () => toggleScanFolderPopover());
  el.scanPopoverCloseBtn.addEventListener("click", () => closeScanFolderPopover({ restoreFocus: true }));
  el.scanOpenFullDbModalBtn.addEventListener("click", () => {
    closeScanFolderPopover();
    if (typeof openDbImportModal === "function") openDbImportModal(el.scanPopoverBtn);
  });
  el.indexerPopoverBtn.addEventListener("click", () => toggleIndexerHubPopover());
  el.indexerPopoverCloseBtn.addEventListener("click", () => closeIndexerHubPopover({ restoreFocus: true }));
  el.themePopoverBtn.addEventListener("click", () => toggleThemePickerPopover());
  el.themePopoverCloseBtn.addEventListener("click", () => closeThemePickerPopover({ restoreFocus: true }));
  el.hubVidFpRunBtn.addEventListener("click", () => startVideoFingerprintIndexing());
  el.hubVidFpStopBtn.addEventListener("click", () => cancelVideoFingerprintIndexing());
  el.hubFaceRunBtn.addEventListener("click", () => startFaceIndexing());
  el.hubFaceStopBtn.addEventListener("click", () => cancelFaceIndexing());
  el.hubOpenBatchThumbsBtn.addEventListener("click", () => {
    closeIndexerHubPopover();
    state.settingsSubtab = "thumbnails";
    switchView("settings");
    setTimeout(() => el.batchThumbStartBtn?.scrollIntoView({ behavior: "smooth", block: "center" }), 60);
  });

  document.addEventListener("click", (event) => {
    if (!el.emojiPickerPopover.hidden && !el.emojiPickerAnchor.contains(event.target)) {
      closeEmojiPicker();
    }
    if (el.scanFolderPopover && !el.scanFolderPopover.hidden && !el.scanPopoverAnchor.contains(event.target)) {
      closeScanFolderPopover();
    }
    if (el.indexerHubPopover && !el.indexerHubPopover.hidden && !el.indexerPopoverAnchor.contains(event.target)) {
      closeIndexerHubPopover();
    }
    if (el.themePickerPopover && !el.themePickerPopover.hidden && !el.themePopoverAnchor.contains(event.target)) {
      closeThemePickerPopover();
    }
  });
  el.confirmCancelBtn.addEventListener("click", closeConfirmModal);
  el.confirmAcceptBtn.addEventListener("click", acceptConfirmModal);
  el.confirmModal.addEventListener("click", (event) => {
    if (event.target === el.confirmModal) closeConfirmModal();
  });
  el.skipBackBtn.addEventListener("click", () => skipVideo(-5));
  el.skipForwardBtn.addEventListener("click", () => skipVideo(5));
  el.frameBackBtn.addEventListener("click", () => stepFrame(-1));
  el.frameForwardBtn.addEventListener("click", () => stepFrame(1));
  el.muteBtn.addEventListener("click", toggleMute);
  el.playbackRateSelect.addEventListener("change", changeRate);
  el.fullscreenBtn.addEventListener("click", toggleFullscreen);
  // Feature F-65: Zero-Scroll Review Studio, Hero/Theater Main Stage Player & 3-Tab Inspector Listeners
  el.inspTabTagsBtn.addEventListener("click", () => switchReviewInspectorTab("tags"));
  el.inspTabDetailsBtn.addEventListener("click", () => switchReviewInspectorTab("details"));
  el.inspTabCommentsBtn.addEventListener("click", () => switchReviewInspectorTab("comments"));
  el.stageTheaterToggleBtn.addEventListener("click", () => toggleStageTheaterMode());
  el.playerTheaterBtn.addEventListener("click", () => toggleStageTheaterMode());
  el.stageFilmstripToggleBtn.addEventListener("click", () => toggleStageFilmstripDrawer());
  el.assignPresetsDrawerToggleBtn.addEventListener("click", () => toggleAssignPresetsDrawer());
  el.queueExtraFiltersToggleBtn.addEventListener("click", () => toggleQueueExtraFiltersDrawer());
  el.queueClearExtraFiltersBtn.addEventListener("click", () => clearQueueExtraFacetFilters());
  el.stagePlayPauseBtn.addEventListener("click", () => toggleMainStagePlayPause());
  el.stagePhotoZoomBtn.addEventListener("click", () => toggleStagePhotoZoom());
  el.stageCopyPathBtn.addEventListener("click", () => {
    if (state.currentMedia && typeof copyLocalFilePathToClipboard === "function") {
      copyLocalFilePathToClipboard(state.currentMedia.path);
    }
  });

  // Pure-SVG Timeline Scrubber pointer & keyboard seeking
  el.stageCustomScrubberWrap.addEventListener("pointerdown", (ev) => {
    if (ev.button !== 0 || !state.currentVideo) return;
    ev.preventDefault();
    state.reviewStudio.scrubbing = true;
    el.stageCustomScrubberWrap.setPointerCapture(ev.pointerId);
    seekMainStageFromClientX(ev.clientX);
  });
  el.stageCustomScrubberWrap.addEventListener("pointermove", (ev) => {
    if (!state.reviewStudio.scrubbing) return;
    seekMainStageFromClientX(ev.clientX);
  });
  const endStageScrub = () => { state.reviewStudio.scrubbing = false; };
  el.stageCustomScrubberWrap.addEventListener("pointerup", endStageScrub);
  el.stageCustomScrubberWrap.addEventListener("pointercancel", endStageScrub);
  el.stageCustomScrubberWrap.addEventListener("keydown", (ev) => {
    if (!state.currentVideo) return;
    if (ev.key === "ArrowLeft") {
      ev.preventDefault();
      ev.stopPropagation();
      skipVideo(-5);
    } else if (ev.key === "ArrowRight") {
      ev.preventDefault();
      ev.stopPropagation();
      skipVideo(5);
    }
  });
  el.assignViewTab.addEventListener("click", () => switchView("assign"));
  // Feature F-71 (M24): `🕸 Anansi Weaver` Relationship Web Listeners
  el.weaverViewTab.addEventListener("click", () => switchView("weaver"));
  el.openAnansiWeaverBtn.addEventListener("click", () => openAnansiWeaverFromCurrentContext());
  el.weaverJumpStageBtn.addEventListener("click", () => switchView("assign"));
  el.weaverToggleSidebarBtn.addEventListener("click", () => toggleWeaverCanopySidebar());
  el.weaverResetCanopyBtn.addEventListener("click", () => resetAnansiWeaverToTopCanopy());
  el.weaverClearFilterSelectionBtn.addEventListener("click", () => resetAnansiWeaverToTopCanopy());
  el.weaverExpandAllParentsBtn.addEventListener("click", () => setAllWeaverParentTreesExpanded(true));
  el.weaverCollapseAllParentsBtn.addEventListener("click", () => setAllWeaverParentTreesExpanded(false));
  el.weaverRefreshBtn.addEventListener("click", () => loadAnansiWeaverGraph({ preserveViewport: false }));
  el.weaverZoomInBtn.addEventListener("click", () => zoomAnansiWeaver(0.8));
  el.weaverZoomOutBtn.addEventListener("click", () => zoomAnansiWeaver(1.25));
  el.weaverFitBtn.addEventListener("click", () => fitAnansiWeaverViewport());
  el.weaverInspCloseBtn.addEventListener("click", () => {
    el.weaverInspectorCard.hidden = true;
    state.weaver.selectedKind = null;
    state.weaver.selectedKey = null;
    if (state.weaver.graph) renderAnansiWeaverSvg(state.weaver.graph);
  });
  el.weaverMediaTypeSelect.addEventListener("change", () => {
    schedulePersistNavState();
    loadAnansiWeaverGraph({ preserveViewport: false });
  });
  el.weaverMinSharedRange.addEventListener("input", () => {
    state.weaver.minSharedTags = Number(el.weaverMinSharedRange.value) || 1;
    el.weaverMinSharedValue.textContent = `${state.weaver.minSharedTags}+`;
  });
  el.weaverMinSharedRange.addEventListener("change", () => {
    state.weaver.minSharedTags = Number(el.weaverMinSharedRange.value) || 1;
    schedulePersistNavState();
    loadAnansiWeaverGraph({ preserveViewport: true });
  });
  el.weaverMaxMediaRange.addEventListener("input", () => {
    state.weaver.maxMedia = Number(el.weaverMaxMediaRange.value) || 36;
    el.weaverMaxMediaValue.textContent = String(state.weaver.maxMedia);
  });
  el.weaverMaxMediaRange.addEventListener("change", () => {
    state.weaver.maxMedia = Number(el.weaverMaxMediaRange.value) || 36;
    schedulePersistNavState();
    loadAnansiWeaverGraph({ preserveViewport: false });
  });
  el.weaverIncludeDescendantsCheck.addEventListener("change", () => {
    state.weaver.includeDescendants = Boolean(el.weaverIncludeDescendantsCheck.checked);
    schedulePersistNavState();
    loadAnansiWeaverGraph({ preserveViewport: false });
  });
  el.weaverShowCanopyMediaCheck.addEventListener("change", () => {
    state.weaver.showCanopyMedia = Boolean(el.weaverShowCanopyMediaCheck.checked);
    schedulePersistNavState();
    loadAnansiWeaverGraph({ preserveViewport: false });
  });
  el.weaverShowRelatedCheck.addEventListener("change", () => {
    state.weaver.showRelatedEdges = Boolean(el.weaverShowRelatedCheck.checked);
    if (state.weaver.graph) renderAnansiWeaverSvg(state.weaver.graph);
  });
  el.weaverSearchInput.addEventListener("input", () => {
    clearTimeout(state.weaver.searchTimer);
    state.weaver.searchTimer = setTimeout(() => {
      schedulePersistNavState();
      loadAnansiWeaverGraph({ preserveViewport: false });
    }, 200);
  });
  if (typeof initAnansiWeaverCanvasInteractions === "function") {
    initAnansiWeaverCanvasInteractions();
  }
  el.libraryViewTab.addEventListener("click", () => switchView("library"));
  // Feature F-66 (US-66.2): Unified Library & Collections Switcher + Collapsible Facets Listeners
  el.libraryModeGridBtn.addEventListener("click", () => {
    if (state.pageView !== "library") switchView("library");
  });
  el.libraryModeCollectionsBtn.addEventListener("click", () => switchView("collections"));
  el.collectionsModeGridBtn.addEventListener("click", () => switchView("library"));
  el.collectionsModeCollectionsBtn.addEventListener("click", () => {
    if (state.pageView !== "collections") switchView("collections");
  });
  el.libraryFacetToggleBtn.addEventListener("click", () => toggleLibraryFacetsSidebar());
  el.libraryPresetsToggleBtn.addEventListener("click", () => toggleLibraryPresetsDrawer());
  el.libraryResetFacetsBtn.addEventListener("click", () => resetAllLibraryFacets());
  el.libraryPersonFacetSelect.addEventListener("change", () => {
    const rawPid = el.libraryPersonFacetSelect.value;
    if (rawPid && /^\d+$/.test(rawPid)) {
      const pObj = (state.people.list || []).find((p) => Number(p.id) === Number(rawPid));
      state.library.personId = Number(rawPid);
      state.library.personName = pObj ? pObj.name : "";
    } else {
      state.library.personId = null;
      state.library.personName = "";
    }
    state.library.offset = 0;
    loadLibraryMedia(true).catch((err) => showToast(err.message, true));
  });
  el.libraryTagSearch.addEventListener("input", renderLibraryTagList);
  el.libraryTypeFilter.addEventListener("change", () => loadLibraryMedia(true).catch((error) => showToast(error.message, true)));
  el.librarySearchInput.addEventListener("input", () => {
    clearTimeout(state.librarySearchTimer);
    state.librarySearchTimer = setTimeout(() => loadLibraryMedia(true).catch((error) => showToast(error.message, true)), 250);
  });
  el.refreshLibraryBtn.addEventListener("click", () => loadLibraryMedia(false).catch((error) => showToast(error.message, true)));
  el.libraryPrevBtn.addEventListener("click", () => {
    state.library.offset = Math.max(0, state.library.offset - state.library.limit);
    loadLibraryMedia(false).catch((error) => showToast(error.message, true));
  });
  el.libraryNextBtn.addEventListener("click", () => {
    state.library.offset += state.library.limit;
    loadLibraryMedia(false).catch((error) => showToast(error.message, true));
  });
  el.autoAdvanceToggle.addEventListener("change", async () => {
    state.config.auto_advance = el.autoAdvanceToggle.checked;
    try { await saveSettings({ auto_advance: state.config.auto_advance }); }
    catch (error) { showToast(error.message, true); }
  });

  async function initialize() {
    const tBoot0 = performance.now();
    const phasesMs = {};
    try {
      const navEntry = performance.getEntriesByType?.("navigation")?.[0];
      if (navEntry && Number.isFinite(navEntry.domContentLoadedEventEnd)) {
        phasesMs.dom_ready_ms = Math.round(navEntry.domContentLoadedEventEnd);
      }
    } catch {}

    try {
      const tCfg0 = performance.now();
      await loadConfig();
      phasesMs.api_config_ms = Math.round((performance.now() - tCfg0) * 10) / 10;

      const tMeta0 = performance.now();
      await Promise.all([
        refreshStats(),
        loadTags(),
        typeof loadRelationshipsData === "function" ? loadRelationshipsData() : Promise.resolve(),
        loadExtensions(""),
        loadCatalogs(),
      ]);
      phasesMs.essential_meta_ms = Math.round((performance.now() - tMeta0) * 10) / 10;

      syncPlayerButtons();
      if (typeof applyReviewStudioLayoutState === "function") applyReviewStudioLayoutState();
      if (typeof switchReviewInspectorTab === "function") {
        switchReviewInspectorTab(state.reviewStudio.inspectorTab, { skipPersist: true });
      }

      const tView0 = performance.now();
      if (state.config.nav_state && state.config.nav_state.current) {
        await restoreScreenSnapshot(state.config.nav_state.current);
      } else {
        await loadQueue(null);
      }
      phasesMs.first_view_ms = Math.round((performance.now() - tView0) * 10) / 10;
      const totalClientBootMs = Math.round((performance.now() - tBoot0) * 10) / 10;

      api("/api/diagnostics/client-boot", {
        method: "POST",
        body: {
          phases_ms: phasesMs,
          total_client_boot_ms: totalClientBootMs,
          initial_view: state.pageView || "assign",
          queue_items: Array.isArray(state.queue) ? state.queue.length : 0,
          tags_count: Array.isArray(state.tags) ? state.tags.length : 0,
          user_agent: navigator.userAgent || "",
        },
      }).catch(() => {});

      setTimeout(() => {
        Promise.allSettled([
          refreshHistoryButtons(),
          loadUsedEmojis(),
          loadUsersList(),
          loadFilterPresets(),
          typeof loadPeopleSummaryForDatalist === "function" ? loadPeopleSummaryForDatalist() : Promise.resolve(),
          pollScanStatus(),
          typeof refreshVideoFingerprintIndexStatus === "function" ? refreshVideoFingerprintIndexStatus() : Promise.resolve(),
          typeof refreshFaceIndexStatus === "function" ? refreshFaceIndexStatus() : Promise.resolve(),
          loadProjectTracker({ verifyOnly: true }),
        ]);
      }, 40);
    } catch (error) {
      showToast(`Could not initialize the app: ${error.message}`, true);
      setFooter("Initialization error");
    }
  }

  initialize();
