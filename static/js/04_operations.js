/* static/js/04_operations.js — Navigation Memory, Library, Collections, Duplicates, Recycle & Tracker (F-23) */
"use strict";

  // Feature F-07: Contextual Deep-Links & Persistent Navigation Return Memory
  // -----------------------------------------------------------------------

  // -----------------------------------------------------------------------
  // Feature F-14: Favorites & Feature F-13: Safe Manual-Only Recycle Bin
  // -----------------------------------------------------------------------

  function renderFavoriteButton(media = state.currentMedia) {
    if (!el.favoriteBtn) return;
    const fav = Boolean(media && media.is_favorite);
    el.favoriteBtn.classList.toggle("is-favorited", fav);
    el.favoriteBtn.setAttribute("aria-pressed", String(fav));
    el.favoriteGlyph.textContent = fav ? "★" : "☆";
    el.favoriteLabel.textContent = fav ? "Favorited" : "Favorite";
  }

  async function toggleFavorite(targetMediaId = null, explicitValue = null) {
    const mediaId = targetMediaId !== null ? targetMediaId : (state.currentMedia ? state.currentMedia.id : null);
    if (mediaId === null) return;

    try {
      const body = explicitValue === null ? {} : { is_favorite: Boolean(explicitValue) };
      const res = await api(`/api/media/${mediaId}/favorite`, { method: "POST", body });
      const nextFav = Boolean(res.is_favorite);

      syncQueueItemReactions(mediaId, { is_favorite: nextFav });
      if (state.currentMedia && state.currentMedia.id === mediaId) {
        state.currentMedia.is_favorite = nextFav;
        renderFavoriteButton(state.currentMedia);
      }
      await Promise.all([refreshStats(), refreshHistoryButtons()]);
      if (state.pageView === "library") await loadLibraryMedia(false);
      else if (state.pageView === "collections") await loadCollections();
      else if (state.pageView === "assign" && el.queueFilter.value === "favorites" && !nextFav) {
        await loadQueue(null);
      }
      showToast(nextFav ? "★ Added to Favorites" : "Removed from Favorites");
    } catch (error) {
      showToast(error.message, true);
    }
  }

  function syncLibraryFavFilterButton() {
    if (!el.libraryFavFilterBtn) return;
    const on = Boolean(state.library.favoritesOnly);
    el.libraryFavFilterBtn.classList.toggle("is-active", on);
    el.libraryFavFilterBtn.setAttribute("aria-pressed", String(on));
    el.libraryFavFilterBtn.textContent = on ? "★ Favorites" : "☆ Favorites";
  }

  async function recycleMediaItem(mediaId, { advanceQueue = false } = {}) {
    if (!mediaId) return;
    // Remember neighbor in queue if recycling the currently viewed file
    let nextQueueFocusId = null;
    if (advanceQueue && state.queue.length > 1 && state.queueIndex >= 0) {
      const neighborIdx = state.queueIndex < state.queue.length - 1
        ? state.queueIndex + 1
        : state.queueIndex - 1;
      nextQueueFocusId = state.queue[neighborIdx]?.id ?? null;
    }

    try {
      const res = await api(`/api/media/${mediaId}/recycle`, { method: "POST", body: {} });
      await Promise.all([refreshStats(), loadTags(), loadUsedEmojis()]);

      if (state.pageView === "assign") {
        await loadQueue(nextQueueFocusId);
      } else if (state.pageView === "library") {
        await loadLibraryMedia(false);
      } else if (state.pageView === "collections") {
        await loadCollections();
      } else if (state.pageView === "rename") {
        await loadPendingRenames();
      } else if (state.pageView === "recycle") {
        await loadRecycleBin();
      }
      showToast(`Moved “${res.display_name || res.filename}” to Trash`);
    } catch (error) {
      showToast(error.message, true);
    }
  }

  function syncRecycleSelectionBar() {
    const items = state.recycleBin.items;
    const validIds = new Set(items.map((it) => it.id));
    for (const id of [...state.recycleBin.selectedIds]) {
      if (!validIds.has(id)) state.recycleBin.selectedIds.delete(id);
    }
    const selCount = state.recycleBin.selectedIds.size;
    el.recycleSelectionStatus.textContent = `${selCount.toLocaleString()} of ${items.length.toLocaleString()} selected`;
    el.recycleSelectAllCheck.checked = items.length > 0 && selCount === items.length;
    el.recycleSelectAllCheck.indeterminate = selCount > 0 && selCount < items.length;
    setButtonDisabled(el.recycleRestoreSelectedBtn, selCount === 0);
    setButtonDisabled(el.recycleDeleteSelectedBtn, selCount === 0);
    setButtonDisabled(el.recycleRestoreAllBtn, items.length === 0);
    setButtonDisabled(el.emptyRecycleBinBtn, Number(state.stats.recycled || items.length) === 0);
  }

  async function loadRecycleBin() {
    const q = el.recycleSearchInput.value.trim();
    const query = q ? `?q=${encodeURIComponent(q)}` : "";
    const response = await api(`/api/recycle-bin${query}`);
    state.recycleBin.items = response.items || [];
    state.recycleBin.totalBytes = Number(response.total_recycled_bytes || 0);
    el.recycleTotalCount.textContent = Number(response.total_recycled_count || 0).toLocaleString();
    el.recycleTotalBytes.textContent = humanBytes(state.recycleBin.totalBytes);
    renderRecycleBinList();
    syncRecycleSelectionBar();
  }

  function renderRecycleBinList() {
    el.recycleList.replaceChildren();
    const items = state.recycleBin.items;
    if (items.length === 0) {
      const empty = document.createElement("div");
      empty.className = "tag-list-empty";
      empty.textContent = el.recycleSearchInput.value.trim()
        ? "No recycled items match your search."
        : "Trash is empty.";
      el.recycleList.append(empty);
      return;
    }

    items.forEach((item) => {
      const row = document.createElement("div");
      row.className = "recycle-item-row";

      const check = document.createElement("input");
      check.type = "checkbox";
      check.className = "rename-row-check";
      check.checked = state.recycleBin.selectedIds.has(item.id);
      check.setAttribute("aria-label", `Select ${item.filename}`);
      check.addEventListener("change", () => {
        if (check.checked) state.recycleBin.selectedIds.add(item.id);
        else state.recycleBin.selectedIds.delete(item.id);
        syncRecycleSelectionBar();
      });

      const prevBox = document.createElement("div");
      prevBox.className = "recycle-preview-box";
      if (item.media_type === "image") {
        const img = document.createElement("img");
        img.src = `/media/${item.id}`;
        img.alt = "";
        img.loading = "lazy";
        prevBox.append(img);
      } else if (item.has_thumbnail && item.thumbnail_url) {
        const img = document.createElement("img");
        img.src = item.thumbnail_url;
        img.alt = "";
        img.loading = "lazy";
        prevBox.append(img);
        if (typeof attachHoverThumbnailScrub === "function") attachHoverThumbnailScrub(prevBox, img, item, { showOverlay: true, compactBadge: true });
      } else {
        prevBox.textContent = "▶";
      }

      const infoCol = document.createElement("div");
      infoCol.className = "rename-source-col";
      const fileLine = document.createElement("div");
      fileLine.className = "rename-file-line";
      const typeBadge = document.createElement("span");
      typeBadge.className = "rename-type-badge";
      typeBadge.textContent = item.media_type === "video" ? "VIDEO" : "IMAGE";
      const title = document.createElement("span");
      title.className = "rename-orig-title";
      title.textContent = `${item.is_favorite ? "★ " : ""}${item.display_name || item.filename}`;
      fileLine.append(typeBadge, title);
      infoCol.append(fileLine);

      const metaSub = document.createElement("div");
      metaSub.className = "rename-curr-sub";
      metaSub.textContent = `${humanBytes(item.size_bytes)} · Recycled ${item.recycled_at || ""} · From: ${item.recycled_from_path || item.filename}`;
      metaSub.title = item.recycled_from_path || item.filename;
      infoCol.append(metaSub);

      if ((item.tags && item.tags.length > 0) || item.heart_count > 0 || (item.reactions && item.reactions.length > 0)) {
        const chips = document.createElement("div");
        chips.className = "rename-tag-chips";
        (item.tags || []).forEach((t) => {
          const c = document.createElement("span");
          c.className = "rename-tag-chip";
          c.textContent = t.name;
          chips.append(c);
        });
        if (item.heart_count > 0) {
          const hc = document.createElement("span");
          hc.className = "rename-tag-chip";
          hc.textContent = `♥ ${item.heart_count}`;
          chips.append(hc);
        }
        (item.reactions || []).forEach((r) => {
          const rc = document.createElement("span");
          rc.className = "rename-tag-chip";
          rc.textContent = `${r.emoji} ${r.count}`;
          chips.append(rc);
        });
        infoCol.append(chips);
      }

      const actions = document.createElement("div");
      actions.className = "rename-row-actions";

      const restoreBtn = document.createElement("button");
      restoreBtn.type = "button";
      restoreBtn.className = "mini-button";
      restoreBtn.textContent = "↩ Restore";
      restoreBtn.title = "Restore file and all metadata back to your library";
      restoreBtn.addEventListener("click", () => restoreRecycledItems({ mediaIds: [item.id] }));

      const delPermBtn = document.createElement("button");
      delPermBtn.type = "button";
      delPermBtn.className = "mini-button recycle-stage-btn";
      delPermBtn.textContent = "✕ Delete Permanently";
      delPermBtn.addEventListener("click", () =>
        requestPermanentRecycleDelete({
          emptyAll: false,
          mediaIds: [item.id],
          label: `“${item.display_name || item.filename}”`,
          triggerEl: delPermBtn,
        }),
      );

      actions.append(restoreBtn, delPermBtn);
      row.append(check, prevBox, infoCol, actions);
      el.recycleList.append(row);
    });
  }

  async function restoreRecycledItems({ restoreAll = false, mediaIds = [] } = {}) {
    try {
      const payload = restoreAll
        ? { restore_all: true }
        : { restore_all: false, media_ids: mediaIds };
      const res = await api("/api/recycle-bin/restore", { method: "POST", body: payload });
      mediaIds.forEach((id) => state.recycleBin.selectedIds.delete(id));
      if (restoreAll) state.recycleBin.selectedIds.clear();
      await Promise.all([refreshStats(), loadTags(), loadUsedEmojis(), loadRecycleBin()]);
      await loadQueue(currentQueueId());
      showToast(`Restored ${res.restored_count.toLocaleString()} ${res.restored_count === 1 ? "file" : "files"} to library`);
    } catch (error) {
      showToast(error.message, true);
    }
  }

  function requestPermanentRecycleDelete({ emptyAll = false, mediaIds = [], label = "", triggerEl = null }) {
    // US-13.3: Permanent deletion ONLY happens on explicit confirmed user action.
    const count = emptyAll ? Number(state.stats.recycled || state.recycleBin.items.length) : mediaIds.length;
    if (count <= 0) return;

    const title = emptyAll ? "Empty Trash permanently?" : "Permanently delete from disk?";
    const desc = emptyAll
      ? `Permanently delete all ${count.toLocaleString()} recycled ${count === 1 ? "file" : "files"} (${humanBytes(state.recycleBin.totalBytes)}) from your local disk and catalog? This cannot be undone.`
      : `Permanently delete ${label || `${count.toLocaleString()} selected file(s)`} from your local disk and catalog? This cannot be undone.`;

    openConfirmModal({
      title,
      description: desc,
      confirmLabel: emptyAll ? "Empty Trash" : "Delete Permanently",
      triggerEl,
      onConfirm: async () => {
        try {
          const payload = emptyAll
            ? { confirm: true, empty_all: true }
            : { confirm: true, empty_all: false, media_ids: mediaIds };
          const res = await api("/api/recycle-bin/empty", { method: "POST", body: payload });
          if (emptyAll) state.recycleBin.selectedIds.clear();
          else mediaIds.forEach((id) => state.recycleBin.selectedIds.delete(id));
          await Promise.all([refreshStats(), loadRecycleBin()]);
          showToast(`Permanently deleted ${res.deleted_count.toLocaleString()} ${res.deleted_count === 1 ? "file" : "files"} (${humanBytes(res.freed_bytes)} freed)`);
        } catch (error) {
          showToast(error.message, true);
        }
      },
    });
  }

  // -----------------------------------------------------------------------
  // Feature F-16 & F-56: Local Duplicate Detection, Perceptual Video Similarity & Manual Deduplication UI
  // -----------------------------------------------------------------------

  async function loadDuplicates() {
    if (typeof syncDuplicatesToolbarMode === "function") syncDuplicatesToolbarMode();
    if (typeof refreshVideoFingerprintIndexStatus === "function") refreshVideoFingerprintIndexStatus();
    if (state.duplicates.loading) {
      state.duplicates.reloadQueued = true;
      return;
    }
    state.duplicates.loading = true;
    state.duplicates.reloadQueued = false;
    setButtonDisabled(el.scanDuplicatesBtn, true);
    el.scanDuplicatesBtn.textContent = "Scanning…";
    el.duplicatesList.setAttribute("aria-busy", "true");

    try {
      const modeVal = el.dupModeSelect.value || "exact";
      const params = new URLSearchParams({ mode: modeVal });
      const cid = activeCatalogQueryParam();
      if (cid) params.set("catalog_id", cid);

      if (modeVal === "perceptual_video") {
        params.set("min_similarity", String(state.duplicates.minSimilarity || 85));
        params.set("include_subclips", state.duplicates.includeSubclips !== false ? "1" : "0");
        params.set("keeper_pref", state.duplicates.keeperPref || state.config.dup_video_keeper_pref || "quality_first");
      } else if (el.dupTypeFilter.value) {
        params.set("media_type", el.dupTypeFilter.value);
      }
      if (el.dupSearchInput.value.trim()) params.set("q", el.dupSearchInput.value.trim());

      const report = await api(`/api/duplicates?${params.toString()}`);
      state.duplicates.groups = report.groups || [];
      state.duplicates.groupCount = Number(report.group_count || 0);
      state.duplicates.redundantFiles = Number(report.redundant_files || 0);
      state.duplicates.reclaimableBytes = Number(report.reclaimableBytes ?? report.reclaimable_bytes ?? 0);
      state.duplicates.unindexedVideos = Number(report.unindexed_videos || 0);
      state.duplicates.suppressedDecisions = Number(report.suppressed_decisions_count || 0);

      el.dupGroupCountLabel.textContent = `${state.duplicates.groupCount.toLocaleString()} ${state.duplicates.groupCount === 1 ? "group" : "groups"}`;
      el.dupRedundantCountLabel.textContent = `${state.duplicates.redundantFiles.toLocaleString()} redundant ${state.duplicates.redundantFiles === 1 ? "copy" : "copies"}`;
      el.dupReclaimableBytesLabel.textContent = `${humanBytes(state.duplicates.reclaimableBytes)} reclaimable`;

      renderDuplicateGroups();
    } catch (error) {
      showToast(error.message, true);
    } finally {
      state.duplicates.loading = false;
      setButtonDisabled(el.scanDuplicatesBtn, false);
      el.scanDuplicatesBtn.textContent = "⌕ Scan Duplicates";
      el.duplicatesList.setAttribute("aria-busy", "false");
      if (state.duplicates.reloadQueued) {
        state.duplicates.reloadQueued = false;
        loadDuplicates().catch((err) => showToast(err.message, true));
      }
    }
  }

  function renderDuplicateGroups() {
    el.duplicatesList.replaceChildren();
    const groups = state.duplicates.groups;
    const modeVal = el.dupModeSelect.value || "exact";

    if (!groups || groups.length === 0) {
      const empty = document.createElement("div");
      empty.className = "library-empty panel";
      if (modeVal === "perceptual_video") {
        const p = document.createElement("p");
        const supTxt = state.duplicates.suppressedDecisions > 0
          ? ` (${state.duplicates.suppressedDecisions} dismissed pair(s) hidden)`
          : "";
        p.textContent = state.duplicates.unindexedVideos > 0
          ? `No perceptual video duplicate clusters found at ≥${state.duplicates.minSimilarity}% yet — ${state.duplicates.unindexedVideos.toLocaleString()} active video(s) still need perceptual fingerprinting${supTxt}.`
          : `No perceptual or sub-clip video duplicates found at ≥${state.duplicates.minSimilarity}% threshold${supTxt}. Try lowering Min match or toggling Include sub-clips.`;
        empty.append(p);
        if (state.duplicates.unindexedVideos > 0) {
          const idxBtn = document.createElement("button");
          idxBtn.type = "button";
          idxBtn.className = "button button-primary";
          idxBtn.textContent = `⚡ Index ${state.duplicates.unindexedVideos.toLocaleString()} Unindexed Video(s) Now`;
          idxBtn.addEventListener("click", async () => {
            await startVideoFingerprintIndexing();
            await loadDuplicates();
          });
          empty.append(idxBtn);
        }
      } else {
        empty.textContent = modeVal === "original_filename"
          ? "No active files share the same original filename."
          : "No byte-identical (SHA-256) duplicate files found in your active library.";
      }
      el.duplicatesList.append(empty);
      if (typeof syncDuplicatesBulkActionBar === "function") syncDuplicatesBulkActionBar();
      return;
    }

    groups.forEach((grp) => {
      const groupCard = document.createElement("section");
      groupCard.className = "dup-group-card panel";

      const keepSet = getGroupKeepSet(grp);
      const allGroupIds = (grp.items || []).map((it) => Number(it.id));
      const hasVideos = (grp.items || []).some((it) => it.media_type === "video");
      const winners = computeGroupWinnerStats(grp.items || []);

      const hdr = document.createElement("div");
      hdr.className = "dup-group-header";

      const titleCol = document.createElement("div");
      const titleWrap = document.createElement("div");
      titleWrap.className = "dup-group-title-wrap";
      const titleEl = document.createElement("span");
      titleEl.className = "dup-group-title";
      titleEl.textContent = grp.label;
      titleWrap.append(titleEl);

      if (grp.similarity_pct !== undefined) {
        const confPill = document.createElement("span");
        confPill.className = `dup-confidence-pill${grp.match_kind === "subclip" ? " is-subclip" : ""}`;
        confPill.textContent = `${Number(grp.similarity_pct).toFixed(1)}% ${grp.match_kind === "subclip" ? "Sub-Clip" : "Visual"}`;
        titleWrap.append(confPill);
      }

      const copiesPill = document.createElement("span");
      copiesPill.className = "rename-status-pill";
      copiesPill.textContent = `${grp.copy_count} copies · ${humanBytes(grp.reclaimable_bytes)} redundant`;
      titleWrap.append(copiesPill);
      titleCol.append(titleWrap);

      if (Array.isArray(grp.match_reasons) && grp.match_reasons.length > 0) {
        const reasonsRow = document.createElement("div");
        reasonsRow.className = "dup-reasons-strip";
        grp.match_reasons.forEach((rt) => {
          const rp = document.createElement("span");
          rp.className = "dup-reason-pill";
          rp.textContent = rt;
          reasonsRow.append(rp);
        });
        titleCol.append(reasonsRow);
      }

      const hdrActions = document.createElement("div");
      hdrActions.className = "dup-group-header-actions";

      if (hasVideos) {
        const cmpBtn = document.createElement("button");
        cmpBtn.type = "button";
        cmpBtn.className = "button button-subtle";
        cmpBtn.textContent = "🎬 Compare Side-by-Side";
        cmpBtn.addEventListener("click", () => openVideoCompareModal(grp.group_key, null, null, cmpBtn));
        hdrActions.append(cmpBtn);
      }

      const applyCheckedBtn = document.createElement("button");
      applyCheckedBtn.type = "button";
      applyCheckedBtn.className = "button button-primary";
      const syncCheckedButtonLabel = () => {
        const kCount = keepSet.size;
        const rCount = allGroupIds.length - kCount;
        if (kCount === 0) {
          applyCheckedBtn.textContent = "Select ≥1 to Keep";
          setButtonDisabled(applyCheckedBtn, true);
        } else if (rCount === 0) {
          applyCheckedBtn.textContent = "All Checked (Uncheck ≥1)";
          setButtonDisabled(applyCheckedBtn, true);
        } else {
          applyCheckedBtn.textContent = `✓ Keep ${kCount} Checked & Recycle ${rCount}`;
          setButtonDisabled(applyCheckedBtn, false);
        }
      };
      syncCheckedButtonLabel();
      applyCheckedBtn.addEventListener("click", () => {
        const keepArr = [...keepSet];
        const recArr = allGroupIds.filter((id) => !keepSet.has(id));
        resolveDuplicateMultiKeep({
          keepMediaIds: keepArr,
          recycleMediaIds: recArr,
          groupObj: grp,
        });
      });

      const notDupBtn = document.createElement("button");
      notDupBtn.type = "button";
      notDupBtn.className = "mini-button";
      notDupBtn.textContent = "⊘ Not Duplicate";
      notDupBtn.title = "Keep all copies and permanently suppress this pair/group from future duplicate scans";
      notDupBtn.addEventListener("click", () => dismissDuplicatePairOrGroup(allGroupIds));

      const recAllBtn = document.createElement("button");
      recAllBtn.type = "button";
      recAllBtn.className = "mini-button recycle-stage-btn";
      recAllBtn.textContent = "🗑 Recycle All…";
      recAllBtn.title = "Move every copy in this group safely to local Trash";
      recAllBtn.addEventListener("click", () =>
        requestRecycleAllInDuplicateGroup(grp, { triggerEl: recAllBtn }),
      );

      hdrActions.append(applyCheckedBtn, notDupBtn, recAllBtn);
      hdr.append(titleCol, hdrActions);
      groupCard.append(hdr);

      const grid = document.createElement("div");
      grid.className = "dup-copies-grid";
      const recKeepId = grp.recommended_keep_id;

      grp.items.forEach((item) => {
        const isRec = item.id === recKeepId;
        const copyCard = document.createElement("article");
        copyCard.className = `dup-copy-card${isRec ? " is-recommended" : ""}`;

        // Top selection row: ☑ Keep checkbox + similarity/offset pill
        const topBar = document.createElement("div");
        topBar.className = "dup-card-top-bar";
        const keepLbl = document.createElement("label");
        const isChecked = keepSet.has(Number(item.id));
        keepLbl.className = `dup-keep-check-label${isChecked ? " is-checked" : ""}`;
        const keepChk = document.createElement("input");
        keepChk.type = "checkbox";
        keepChk.checked = isChecked;
        const keepTxt = document.createElement("span");
        keepTxt.textContent = isRec ? "Keep (Suggested)" : "Keep copy";
        keepChk.addEventListener("change", () => {
          if (keepChk.checked) keepSet.add(Number(item.id));
          else keepSet.delete(Number(item.id));
          keepLbl.classList.toggle("is-checked", keepChk.checked);
          syncCheckedButtonLabel();
          if (typeof syncDuplicatesBulkActionBar === "function") syncDuplicatesBulkActionBar();
        });
        keepLbl.append(keepChk, keepTxt);
        topBar.append(keepLbl);

        if (item.catalog_name) {
          const catBadge = document.createElement("span");
          catBadge.className = "card-catalog-chip";
          catBadge.textContent = `📚 ${item.catalog_name}`;
          topBar.append(catBadge);
        }
        copyCard.append(topBar);

        const preview = document.createElement("button");
        preview.type = "button";
        preview.className = "dup-copy-preview";
        preview.title = item.media_type === "video" && hasVideos
          ? `Compare “${item.display_name || item.filename}” side by side`
          : `Open “${item.display_name || item.filename}” in Weaver`;
        preview.addEventListener("click", () => {
          if (item.media_type === "video" && hasVideos) {
            const partnerId = Number(item.id) === Number(recKeepId)
              ? (grp.items.find((o) => Number(o.id) !== Number(recKeepId))?.id ?? item.id)
              : recKeepId;
            openVideoCompareModal(grp.group_key, recKeepId, Number(item.id) === Number(recKeepId) ? partnerId : item.id, preview);
          } else {
            navigateToMediaInReview(item.id);
          }
        });

        const sbFrames = Array.isArray(item.storyboard_frames) ? item.storyboard_frames : [];
        if (item.media_type === "image") {
          const img = document.createElement("img");
          img.src = `/media/${item.id}`;
          img.alt = "";
          img.loading = "lazy";
          preview.append(img);
        } else if ((item.has_thumbnail && item.thumbnail_url) || sbFrames.length > 0) {
          const primaryUrl = (item.has_thumbnail && item.thumbnail_url)
            ? item.thumbnail_url
            : sbFrames[Math.floor(sbFrames.length / 2)].url;
          const img = document.createElement("img");
          img.src = primaryUrl;
          img.alt = "";
          img.loading = "lazy";
          preview.append(img);
          if (typeof attachHoverThumbnailScrub === "function") {
            attachHoverThumbnailScrub(preview, img, item, { showOverlay: true });
          }
        } else {
          const vidPrev = document.createElement("video");
          vidPrev.src = `/media/${item.id}#t=0.5`;
          vidPrev.muted = true;
          vidPrev.playsInline = true;
          vidPrev.preload = "metadata";
          preview.append(vidPrev);
        }

        if (isRec) {
          const badge = document.createElement("span");
          badge.className = "dup-rec-badge";
          badge.textContent = "★ Suggested Keeper";
          preview.append(badge);
        }

        const nameEl = document.createElement("div");
        nameEl.className = "dup-copy-name";
        nameEl.textContent = `${item.is_favorite ? "★ " : ""}${item.display_name || item.filename}`;
        nameEl.title = item.filename;

        const pathEl = document.createElement("div");
        pathEl.className = "dup-copy-path";
        pathEl.textContent = item.path;

        // Technical Specs Strip (T-56.1.2: Resolution, Duration, Bitrate, Codec, Sub-Clip Offset)
        const specsStrip = document.createElement("div");
        specsStrip.className = "dup-specs-strip";

        const szChip = document.createElement("span");
        szChip.className = "dup-spec-chip";
        szChip.textContent = `${humanBytes(item.size_bytes)} · ${item.extension}`;
        specsStrip.append(szChip);

        if (item.video_width && item.video_height) {
          const px = Number(item.video_width) * Number(item.video_height);
          const resChip = document.createElement("span");
          resChip.className = `dup-spec-chip${px > 0 && px === winners.maxPixels ? " is-winner" : ""}`;
          resChip.textContent = `${item.video_width}×${item.video_height}`;
          specsStrip.append(resChip);
        }
        if (item.duration_sec) {
          const dur = Number(item.duration_sec);
          const durChip = document.createElement("span");
          durChip.className = `dup-spec-chip${dur > 0 && Math.abs(dur - winners.maxDuration) < 0.2 ? " is-winner" : ""}`;
          durChip.textContent = `⏱ ${formatTimecode(dur)}`;
          specsStrip.append(durChip);
        }
        if (item.video_bitrate_kbps) {
          const br = Number(item.video_bitrate_kbps);
          const brChip = document.createElement("span");
          brChip.className = `dup-spec-chip${br > 0 && br === winners.maxBitrate ? " is-winner" : ""}`;
          brChip.textContent = formatBitrateLabel(br);
          specsStrip.append(brChip);
        }
        if (item.video_codec) {
          const cChip = document.createElement("span");
          cChip.className = "dup-spec-chip";
          cChip.textContent = item.audio_codec ? `${item.video_codec}/${item.audio_codec}` : item.video_codec;
          specsStrip.append(cChip);
        }
        if (typeof item.time_offset_sec === "number" && Math.abs(item.time_offset_sec) >= 0.5) {
          const offChip = document.createElement("span");
          offChip.className = "dup-spec-chip";
          offChip.textContent = `Offset ${item.time_offset_sec > 0 ? "+" : ""}${item.time_offset_sec.toFixed(1)}s`;
          specsStrip.append(offChip);
        }

        copyCard.append(preview, nameEl, pathEl, specsStrip);

        if (item.keeper_reason && isRec) {
          const ratEl = document.createElement("div");
          ratEl.className = "dup-keeper-rationale";
          ratEl.textContent = `Keeper score: ${item.keeper_reason}`;
          copyCard.append(ratEl);
        }

        // Tags, Reactions & Comments summary strip
        if (
          (item.tags && item.tags.length > 0) ||
          item.heart_count > 0 ||
          (item.reactions && item.reactions.length > 0) ||
          Number(item.comment_count) > 0 ||
          Boolean(item.has_metadata_details)
        ) {
          const metaStrip = document.createElement("div");
          metaStrip.className = "card-context-strip";
          if (Array.isArray(item.people) && item.people.length > 0) {
      item.people.slice(0, 4).forEach((pObj) => {
        const pChip = document.createElement("button");
        pChip.type = "button";
        pChip.className = "card-person-chip";
        pChip.textContent = `👤 ${pObj.name}`;
        pChip.title = `View all photos & videos featuring “${pObj.name}”`;
        pChip.addEventListener("click", () => {
          if (typeof navigateToPersonInLibrary === "function") {
            navigateToPersonInLibrary(pObj.id, pObj.name);
          }
        });
        contextStrip.append(pChip);
      });
    }

    if (item.has_metadata_details) {
            const dc = document.createElement("span");
            dc.className = "card-details-chip";
            const dCnt = Number(item.metadata_details_count || 1);
            dc.textContent = dCnt === 1 && item.notes ? "📝 Notes" : `📝 ${dCnt} details`;
            if (typeof buildMediaDetailsTooltipText === "function") dc.title = buildMediaDetailsTooltipText(item);
            metaStrip.append(dc);
          }
          if (Number(item.comment_count) > 0) {
            const cc = document.createElement("span");
            cc.className = "card-comment-chip";
            cc.textContent = `💬 ${item.comment_count}`;
            metaStrip.append(cc);
          }
          if (item.heart_count > 0) {
            const hc = document.createElement("span");
            hc.className = "card-react-chip is-heart";
            hc.textContent = `♥ ${item.heart_count}`;
            metaStrip.append(hc);
          }
          (item.reactions || []).forEach((r) => {
            const rc = document.createElement("span");
            rc.className = "card-react-chip";
            rc.textContent = `${r.emoji} ${r.count}`;
            metaStrip.append(rc);
          });
          (item.tags || []).forEach((t) => {
            metaStrip.append(createContextualTagPill(t));
          });
          copyCard.append(metaStrip);
        }

        const actions = document.createElement("div");
        actions.className = "dup-copy-actions";

        const otherIds = grp.items.filter((other) => other.id !== item.id).map((other) => other.id);
        const keepThisBtn = document.createElement("button");
        keepThisBtn.type = "button";
        keepThisBtn.className = "button button-primary";
        keepThisBtn.textContent = "Keep Only This";
        keepThisBtn.addEventListener("click", () =>
          resolveDuplicateMultiKeep({
            keepMediaIds: [item.id],
            recycleMediaIds: otherIds,
            groupObj: grp,
          }),
        );
        actions.append(keepThisBtn);

        if (hasVideos && item.media_type === "video" && Number(item.id) !== Number(recKeepId)) {
          const cmpPairBtn = document.createElement("button");
          cmpPairBtn.type = "button";
          cmpPairBtn.className = "mini-button";
          cmpPairBtn.textContent = "🎬 Compare";
          cmpPairBtn.title = "Compare side by side against Suggested Keeper";
          cmpPairBtn.addEventListener("click", () =>
            openVideoCompareModal(grp.group_key, recKeepId, item.id, cmpPairBtn),
          );
          actions.append(cmpPairBtn);
        }

        const recSingleBtn = document.createElement("button");
        recSingleBtn.type = "button";
        recSingleBtn.className = "mini-button recycle-stage-btn";
        recSingleBtn.textContent = "🗑 Recycle";
        recSingleBtn.title = "Send only this copy to local Trash";
        recSingleBtn.addEventListener("click", async () => {
          await recycleMediaItem(item.id);
          await loadDuplicates();
        });

        const quickTagBtn = document.createElement("button");
        quickTagBtn.type = "button";
        quickTagBtn.className = "mini-button";
        quickTagBtn.textContent = "🏷 Tags";
        quickTagBtn.title = "Open Quick Player & Add/Remove Tags Popup Modal";
        quickTagBtn.addEventListener("click", () =>
          openQuickMediaTagModal(item, { list: grp.items, source: "duplicates" }),
        );

        const openBtn = document.createElement("button");
        openBtn.type = "button";
        openBtn.className = "mini-button";
        openBtn.textContent = "▶ Stage";
        openBtn.title = "Open & play on the Weaver Main Stage";
        openBtn.addEventListener("click", () => openMediaOnMainStage(item.id, { autoplay: true }));

        actions.append(recSingleBtn, quickTagBtn, openBtn);
        copyCard.append(actions);
        grid.append(copyCard);
      });

      groupCard.append(grid);
      el.duplicatesList.append(groupCard);
    });
    if (typeof syncDuplicatesBulkActionBar === "function") syncDuplicatesBulkActionBar();
  }

  async function resolveDuplicateKeep(keepMediaId, recycleMediaIds) {
    return resolveDuplicateMultiKeep({
      keepMediaIds: [keepMediaId],
      recycleMediaIds,
    });
  }

  // -----------------------------------------------------------------------
  // Feature F-18: Opt-In File Metadata & XMP Sidecar Controls
  // -----------------------------------------------------------------------

  function syncMetadataWriteControls() {
    if (!el.metadataWriteModeSelect) return;
    el.metadataWriteModeSelect.value = state.config.metadata_write_mode || "off";
    el.metadataPreserveMtimeCheck.checked = state.config.metadata_preserve_mtime !== false;
    const tools = state.config.local_metadata_tools || {};
    const extras = [];
    if (tools.exiftool) extras.push("exiftool");
    if (tools.ffmpeg) extras.push("ffmpeg");
    el.localMetaToolsBadge.textContent = extras.length > 0
      ? `Stdlib PNG/JPEG + XMP + ${extras.join(" & ")} detected`
      : "Stdlib PNG/JPEG + XMP ready";
  }

  async function saveMetadataWritePreferences() {
    const mode = el.metadataWriteModeSelect.value || "off";
    const preserve = Boolean(el.metadataPreserveMtimeCheck.checked);
    try {
      await saveSettings({
        metadata_write_mode: mode,
        metadata_preserve_mtime: preserve,
      });
      state.config.metadata_write_mode = mode;
      state.config.metadata_preserve_mtime = preserve;
      const modeNames = {
        off: "Metadata writing Off (SQLite only)",
        xmp_sidecar: "Writing .xmp Sidecar files on rename/move",
        embed: "Direct Embed enabled on rename/move (with .xmp fallback)",
      };
      showToast(modeNames[mode] || "Saved metadata preference");
    } catch (error) {
      syncMetadataWriteControls();
      showToast(error.message, true);
    }
  }

  async function writeMetadataForCurrentMedia() {
    const media = state.currentMedia;
    if (!media) return;
    try {
      const configuredMode = state.config.metadata_write_mode;
      const modeToUse = configuredMode && configuredMode !== "off" ? configuredMode : "xmp_sidecar";
      const res = await api(`/api/media/${media.id}/write-metadata`, {
        method: "POST",
        body: { mode: modeToUse },
      });
      const detail = res.sidecar_path
        ? `wrote ${res.sidecar_path.split(/[\\/]/).pop()}`
        : `embedded via ${res.method}`;
      showToast(`Metadata saved (${detail})`);
    } catch (error) {
      showToast(error.message, true);
    }
  }

  // -----------------------------------------------------------------------
  // Feature F-20: Bulk Multi-Select Tagging, Favoriting & Recycling
  // -----------------------------------------------------------------------

  function isBulkCapableView(viewName = state.pageView) {
    return viewName === "library" || viewName === "collections";
  }

  function syncBulkActionBar() {
    const showMode = Boolean(state.bulk.active || state.bulk.selectedIds.size > 0) && isBulkCapableView();
    document.body.classList.toggle("bulk-select-active", showMode);
    if (el.bulkActionBar) el.bulkActionBar.hidden = !showMode;

    [el.libraryBulkModeBtn, el.collectionsBulkModeBtn].forEach((btn) => {
      if (!btn) return;
      const on = Boolean(state.bulk.active);
      btn.classList.toggle("is-active", on);
      btn.setAttribute("aria-pressed", String(on));
      btn.textContent = on ? `☑ Selecting (${state.bulk.selectedIds.size})` : "☑ Select";
    });

    const selCount = state.bulk.selectedIds.size;
    if (el.bulkSelectedCount) {
      el.bulkSelectedCount.textContent = `${selCount.toLocaleString()} selected`;
    }
    const hasTag = Boolean(el.bulkTagSelect && el.bulkTagSelect.value);
    setButtonDisabled(el.bulkApplyTagBtn, selCount === 0 || !hasTag);
    setButtonDisabled(el.bulkRemoveTagBtn, selCount === 0 || !hasTag);
    setButtonDisabled(el.bulkFavBtn, selCount === 0);
    setButtonDisabled(el.bulkUnfavBtn, selCount === 0);
    setButtonDisabled(el.bulkRecycleBtn, selCount === 0);
  }

  function toggleBulkMode(forceValue = null) {
    const next = forceValue === null ? !state.bulk.active : Boolean(forceValue);
    state.bulk.active = next;
    if (!next) {
      state.bulk.selectedIds.clear();
    }
    syncBulkActionBar();
    if (typeof syncNowPlayingStagePill === "function") syncNowPlayingStagePill();
    if (el.studioMainViewport && !state.restoringNav) el.studioMainViewport.scrollTo({ top: 0, behavior: "auto" });
    refreshVisibleCardSelectionClasses();
  }

  function toggleBulkMediaSelection(mediaId, forceSelected = null) {
    const has = state.bulk.selectedIds.has(mediaId);
    const shouldSelect = forceSelected === null ? !has : Boolean(forceSelected);
    if (shouldSelect) {
      state.bulk.selectedIds.add(mediaId);
      state.bulk.active = true;
    } else {
      state.bulk.selectedIds.delete(mediaId);
    }
    syncBulkActionBar();
    refreshVisibleCardSelectionClasses();
  }

  function refreshVisibleCardSelectionClasses() {
    document.querySelectorAll(".library-media-card[data-media-id]").forEach((cardEl) => {
      const mid = Number(cardEl.dataset.mediaId);
      const selected = state.bulk.selectedIds.has(mid);
      cardEl.classList.toggle("is-bulk-selected", selected);
      const cb = cardEl.querySelector(".card-bulk-checkbox");
      if (cb) cb.checked = selected;
    });
  }

  function getCurrentlyVisibleBulkIds() {
    if (state.pageView === "library") {
      return (state.library.items || []).map((it) => it.id);
    }
    if (state.pageView === "collections") {
      return [...state.bulk.visibleCollectionIds];
    }
    return [];
  }

  function selectAllVisibleBulkItems() {
    const ids = getCurrentlyVisibleBulkIds();
    if (ids.length === 0) {
      showToast("Open a collection or library page with media cards first.", true);
      return;
    }
    state.bulk.active = true;
    ids.forEach((id) => state.bulk.selectedIds.add(id));
    syncBulkActionBar();
    refreshVisibleCardSelectionClasses();
  }

  function clearBulkSelection() {
    state.bulk.selectedIds.clear();
    syncBulkActionBar();
    refreshVisibleCardSelectionClasses();
  }

  async function runBulkTagOperation(assigned) {
    const tagId = Number(el.bulkTagSelect.value);
    const mids = [...state.bulk.selectedIds];
    if (!tagId || mids.length === 0) return;
    try {
      const res = await api("/api/media/bulk", {
        method: "POST",
        body: {
          operation: "assign_tag",
          tag_id: tagId,
          assigned: Boolean(assigned),
          media_ids: mids,
        },
      });
      await Promise.all([refreshStats(), loadTags(), refreshHistoryButtons()]);
      if (state.pageView === "library") await loadLibraryMedia(false);
      else if (state.pageView === "collections") await loadCollections();

      // Queue offscreen ~400px middle-frame thumbnail generation for up to 6 newly tagged videos
      const needThumbIds = Array.isArray(res.needs_client_thumbnail_ids)
        ? res.needs_client_thumbnail_ids.slice(0, 6)
        : [];
      needThumbIds.forEach((vmid) => {
        generateAutomaticMiddleThumbnail(vmid).catch(() => {});
      });

      const verb = assigned ? "Applied" : "Removed";
      const prep = assigned ? "to" : "from";
      showToast(`${verb} “${res.tag_name}” ${prep} ${res.updated_files_count.toLocaleString()} file(s)`);
    } catch (error) {
      showToast(error.message, true);
    }
  }

  async function runBulkFavoriteOperation(isFavorite) {
    const mids = [...state.bulk.selectedIds];
    if (mids.length === 0) return;
    try {
      const res = await api("/api/media/bulk", {
        method: "POST",
        body: {
          operation: "set_favorite",
          is_favorite: Boolean(isFavorite),
          media_ids: mids,
        },
      });
      await Promise.all([refreshStats(), refreshHistoryButtons()]);
      if (state.pageView === "library") await loadLibraryMedia(false);
      else if (state.pageView === "collections") await loadCollections();
      showToast(
        isFavorite
          ? `★ Marked ${res.updated_files_count.toLocaleString()} file(s) as Favorite`
          : `Removed Favorite from ${res.updated_files_count.toLocaleString()} file(s)`,
      );
    } catch (error) {
      showToast(error.message, true);
    }
  }

  function requestBulkRecycleSelected() {
    const mids = [...state.bulk.selectedIds];
    if (mids.length === 0) return;
    openConfirmModal({
      title: `Move ${mids.length.toLocaleString()} selected ${mids.length === 1 ? "file" : "files"} to Trash?`,
      description: "Selected files will be moved safely to the local Recycle Bin with all tags, favorites, and reactions preserved (never emptied automatically).",
      confirmLabel: "Move to Trash",
      triggerEl: el.bulkRecycleBtn,
      onConfirm: async () => {
        try {
          const res = await api("/api/media/bulk", {
            method: "POST",
            body: { operation: "recycle", media_ids: mids },
          });
          mids.forEach((id) => state.bulk.selectedIds.delete(id));
          syncBulkActionBar();
          await Promise.all([refreshStats(), loadTags(), loadUsedEmojis()]);
          if (state.pageView === "library") await loadLibraryMedia(false);
          else if (state.pageView === "collections") await loadCollections();
          showToast(`Moved ${res.recycled_count.toLocaleString()} file(s) to Trash`);
        } catch (error) {
          showToast(error.message, true);
        }
      },
    });
  }

  // -----------------------------------------------------------------------
  // Feature F-35: JSON Project Tracker & Git-Less Change Control UI
  // -----------------------------------------------------------------------

  function splitCsvIds(raw) {
    return String(raw || "")
      .split(/[\s,]+/)
      .map((s) => s.trim())
      .filter(Boolean);
  }

  async function loadProjectTracker({ verifyOnly = false } = {}) {
    try {
      if (verifyOnly) {
        state.tracker.workspaceStatus = await api("/api/tracker/status");
        renderTrackerBanner();
        return;
      }
      const res = await api("/api/tracker");
      state.tracker.ledger = res.ledger;
      state.tracker.workspaceStatus = res.workspace_status;
      renderTrackerAll();
    } catch (error) {
      showToast(`Tracker error: ${error.message}`, true);
    }
  }

  function renderTrackerBanner() {
    const ws = state.tracker.workspaceStatus;
    if (!ws) return;
    const branch = ws.active_branch || "main";
    if (el.trackerHeadBadge) {
      el.trackerHeadBadge.hidden = false;
      el.trackerHeadBadge.textContent = branch;
    }
    el.trackerBranchPill.textContent = `⑂ ${branch}`;
    el.trackerHeadPill.textContent = `${ws.current_version || "v5.0"} · HEAD ${ws.head_commit_id || "—"}`;
    if (ws.clean) {
      el.trackerCleanPill.className = "rename-status-pill is-synced";
      el.trackerCleanPill.textContent = `✓ Clean (${ws.tracked_file_count} files match HEAD)`;
      el.trackerDirtyFilesBox.hidden = true;
      el.trackerDirtyFilesBox.replaceChildren();
    } else {
      el.trackerCleanPill.className = "rename-status-pill is-pending";
      el.trackerCleanPill.textContent = `⚠ ${ws.changed_count} uncommitted file change(s)`;
      el.trackerDirtyFilesBox.hidden = false;
      el.trackerDirtyFilesBox.replaceChildren();
      (ws.changes || []).forEach((ch) => {
        const line = document.createElement("div");
        line.textContent = `[${ch.action.toUpperCase()}] ${ch.path}`;
        el.trackerDirtyFilesBox.append(line);
      });
    }
  }

  function switchTrackerSubmode(mode) {
    state.tracker.submode = mode;
    const map = [
      { key: "items", btn: el.trackerSubItemsBtn, panel: el.trackerItemsPanel },
      { key: "prs", btn: el.trackerSubPrsBtn, panel: el.trackerPrsPanel },
      { key: "commits", btn: el.trackerSubCommitsBtn, panel: el.trackerCommitsPanel },
      { key: "crs", btn: el.trackerSubCrsBtn, panel: el.trackerCrsPanel },
    ];
    map.forEach(({ key, btn, panel }) => {
      const active = key === mode;
      panel.hidden = !active;
      btn.className = `button ${active ? "button-primary" : "button-subtle"}`;
      btn.setAttribute("aria-selected", String(active));
    });
  }

  function renderTrackerAll() {
    const ledger = state.tracker.ledger;
    if (!ledger) return;
    renderTrackerBanner();

    const items = ledger.work_items || [];
    const prs = ledger.pull_requests || [];
    const commits = ledger.commits || [];
    const crs = ledger.change_requests || [];
    const milestones = ledger.milestones || [];

    el.trkItemsCount.textContent = items.length.toLocaleString();
    el.trkPrsCount.textContent = prs.length.toLocaleString();
    el.trkCommitsCount.textContent = commits.length.toLocaleString();
    el.trkCrsCount.textContent = crs.length.toLocaleString();

    // Populate Milestone dropdown & clickable Roadmap cards
    const prevMs = el.trkFilterMilestone.value;
    el.trkFilterMilestone.replaceChildren();
    const allMsOpt = document.createElement("option");
    allMsOpt.value = "";
    allMsOpt.textContent = "All milestones";
    el.trkFilterMilestone.append(allMsOpt);
    milestones.forEach((ms) => {
      const opt = document.createElement("option");
      opt.value = ms.id;
      opt.textContent = `${ms.id} — ${ms.version || ""} (${ms.status})`;
      el.trkFilterMilestone.append(opt);
    });
    if ([...el.trkFilterMilestone.options].some((o) => o.value === prevMs)) {
      el.trkFilterMilestone.value = prevMs;
    }

    renderTrackerMilestonesStrip(milestones, items);
    renderTrackerWorkItems(items);
    renderTrackerPullRequests(prs);
    renderTrackerCommits(commits);
    renderTrackerCrsAndSessions(crs, ledger.chat_sessions || []);
  }

  function renderTrackerMilestonesStrip(milestones, items) {
    el.trackerMilestonesStrip.replaceChildren();
    const selectedMs = el.trkFilterMilestone.value;
    milestones.forEach((ms) => {
      const count = items.filter((it) => it.milestone === ms.id && (it.type === "feature" || it.type === "epic")).length;
      const card = document.createElement("button");
      card.type = "button";
      card.className = `trk-milestone-card${selectedMs === ms.id ? " is-selected" : ""}`;
      const top = document.createElement("div");
      top.className = "trk-ms-top";
      const idSpan = document.createElement("span");
      idSpan.className = "trk-ms-id";
      idSpan.textContent = `${ms.id} (${ms.version || ""})`;
      const pill = document.createElement("span");
      pill.className = `rename-status-pill ${ms.status === "COMPLETED" ? "is-synced" : "is-pending"}`;
      pill.textContent = ms.status;
      top.append(idSpan, pill);

      const title = document.createElement("div");
      title.className = "trk-ms-title";
      title.textContent = `${ms.title} · ${count} Feature(s)`;
      card.append(top, title);
      card.addEventListener("click", () => {
        el.trkFilterMilestone.value = el.trkFilterMilestone.value === ms.id ? "" : ms.id;
        renderTrackerMilestonesStrip(milestones, items);
        renderTrackerWorkItems(items);
      });
      el.trackerMilestonesStrip.append(card);
    });
  }

  function renderTrackerWorkItems(items) {
    el.trackerWorkItemsList.replaceChildren();
    const msFilter = el.trkFilterMilestone.value;
    const typeFilter = el.trkFilterType.value;
    const statusFilter = el.trkFilterStatus.value;
    const q = el.trkSearchInput.value.trim().toLocaleLowerCase();

    const filtered = items.filter((it) => {
      if (msFilter && it.milestone !== msFilter) return false;
      if (typeFilter && it.type !== typeFilter) return false;
      if (statusFilter && it.status !== statusFilter) return false;
      if (q) {
        const cmtTxt = (it.comments || []).map((c) => `${c.author} ${c.body}`).join(" ");
        const hay = `${it.id} ${it.title} ${it.description || ""} ${it.parent_id || ""} ${cmtTxt}`.toLocaleLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });

    if (filtered.length === 0) {
      const emp = document.createElement("div");
      emp.className = "tag-list-empty";
      emp.textContent = "No work items match the current filters.";
      el.trackerWorkItemsList.append(emp);
      return;
    }

    const validStatuses = [
      "PLANNED", "GROOMED", "READY", "IN_PROGRESS", "IN_REVIEW",
      "COMPLETED", "RESOLVED", "BLOCKED", "FLAGGED_FOR_REVIEW",
    ];

    filtered.forEach((it) => {
      const card = document.createElement("article");
      card.className = `trk-card type-${it.type}`;

      const head = document.createElement("div");
      head.className = "trk-card-head";

      const left = document.createElement("div");
      left.className = "trk-head-left";
      const code = document.createElement("span");
      code.className = "trk-id-code";
      code.textContent = it.id;
      const tpill = document.createElement("span");
      tpill.className = "trk-type-pill";
      tpill.textContent = it.type.replace("_", " ");
      const mspill = document.createElement("span");
      mspill.className = "tag-badge-prio";
      mspill.textContent = it.milestone || "—";
      const title = document.createElement("span");
      title.className = "trk-title";
      title.textContent = it.title;
      left.append(code, tpill, mspill, title);

      const statusSel = document.createElement("select");
      statusSel.className = "trk-status-select";
      statusSel.setAttribute("aria-label", `Status for ${it.id}`);
      validStatuses.forEach((st) => {
        const opt = document.createElement("option");
        opt.value = st;
        opt.textContent = st;
        if (st === it.status) opt.selected = true;
        statusSel.append(opt);
      });
      statusSel.addEventListener("change", async () => {
        try {
          await api("/api/tracker/work-items", {
            method: "POST",
            body: {
              id: it.id,
              type: it.type,
              parent_id: it.parent_id,
              title: it.title,
              description: it.description || "",
              milestone: it.milestone,
              status: statusSel.value,
              author: "project_owner",
            },
          });
          await loadProjectTracker();
          showToast(`Updated ${it.id} → ${statusSel.value}`);
        } catch (err) {
          showToast(err.message, true);
        }
      });

      head.append(left, statusSel);
      card.append(head);

      if (it.description) {
        const desc = document.createElement("div");
        desc.className = "trk-desc";
        desc.textContent = it.description;
        card.append(desc);
      }

      const meta = document.createElement("div");
      meta.className = "trk-meta-line";
      const parts = [
        `Assignee: ${it.assignee || "Quix"}`,
        `Reporter: ${it.reporter || "project_owner"}`,
        `Updated: ${it.updated_at || ""}`,
      ];
      if (it.parent_id) parts.unshift(`Parent: ${it.parent_id}`);
      if (it.child_ids && it.child_ids.length) parts.push(`Children: ${it.child_ids.length}`);
      if (it.linked_prs && it.linked_prs.length) parts.push(`PRs: ${it.linked_prs.join(", ")}`);
      if (it.linked_commits && it.linked_commits.length) parts.push(`Commits: ${it.linked_commits.join(", ")}`);
      meta.textContent = parts.join(" · ");
      card.append(meta);

      // Comment Thread + Inline Comment Form
      const details = document.createElement("details");
      details.className = "trk-comments-box";
      const cList = it.comments || [];
      const sum = document.createElement("summary");
      sum.textContent = `💬 Comments & Activity (${cList.length})`;
      details.append(sum);

      cList.forEach((c) => {
        const row = document.createElement("div");
        row.className = "trk-comment-row";
        const auth = document.createElement("span");
        auth.className = "trk-comment-author";
        auth.textContent = c.author;
        const tm = document.createElement("span");
        tm.className = "trk-comment-time";
        tm.textContent = `[${c.timestamp}]`;
        const body = document.createElement("span");
        body.textContent = c.body;
        row.append(auth, tm, body);
        details.append(row);
      });

      const cForm = document.createElement("form");
      cForm.className = "trk-comment-form";
      const authSel = document.createElement("select");
      ["Quix", "project_owner", "kwaku_weaver"].forEach((h) => {
        const o = document.createElement("option");
        o.value = h;
        o.textContent = h;
        authSel.append(o);
      });
      const cInput = document.createElement("input");
      cInput.type = "text";
      cInput.maxLength = 400;
      cInput.placeholder = `Add comment on ${it.id}…`;
      const cBtn = document.createElement("button");
      cBtn.type = "submit";
      cBtn.className = "mini-button";
      cBtn.textContent = "Comment";
      cForm.append(authSel, cInput, cBtn);
      cForm.addEventListener("submit", async (ev) => {
        ev.preventDefault();
        if (!cInput.value.trim()) return;
        try {
          await api("/api/tracker/work-items/comment", {
            method: "POST",
            body: { item_id: it.id, author: authSel.value, body: cInput.value.trim() },
          });
          cInput.value = "";
          await loadProjectTracker();
          showToast(`Added comment to ${it.id}`);
        } catch (err) {
          showToast(err.message, true);
        }
      });
      details.append(cForm);
      card.append(details);

      el.trackerWorkItemsList.append(card);
    });
  }

  function renderTrackerPullRequests(prs) {
    el.trackerPrsList.replaceChildren();
    if (!prs.length) {
      const emp = document.createElement("div");
      emp.className = "tag-list-empty";
      emp.textContent = "No Pull Requests recorded yet.";
      el.trackerPrsList.append(emp);
      return;
    }

    [...prs].reverse().forEach((pr) => {
      const card = document.createElement("article");
      card.className = "trk-card";

      const head = document.createElement("div");
      head.className = "trk-card-head";
      const left = document.createElement("div");
      left.className = "trk-head-left";
      const code = document.createElement("span");
      code.className = "trk-id-code";
      code.textContent = pr.id;
      const stPill = document.createElement("span");
      stPill.className = `rename-status-pill ${pr.status === "merged" ? "is-synced" : "is-pending"}`;
      stPill.textContent = pr.status.toUpperCase();
      const brPill = document.createElement("span");
      brPill.className = "tag-badge-prio";
      brPill.textContent = `${pr.source_branch} → ${pr.target_branch}`;
      const title = document.createElement("span");
      title.className = "trk-title";
      title.textContent = pr.title;
      left.append(code, stPill, brPill, title);

      const actions = document.createElement("div");
      actions.className = "rename-row-actions";
      if (pr.status !== "merged" && pr.status !== "closed") {
        const appBtn = document.createElement("button");
        appBtn.type = "button";
        appBtn.className = "mini-button";
        appBtn.textContent = "✓ Approve";
        appBtn.addEventListener("click", async () => {
          try {
            await api("/api/tracker/pull-requests/review", {
              method: "POST",
              body: { pr_id: pr.id, reviewer: "project_owner", decision: "approved", comment: "Approved via local Tracker UI." },
            });
            await loadProjectTracker();
            showToast(`Approved ${pr.id}`);
          } catch (err) { showToast(err.message, true); }
        });
        const mrgBtn = document.createElement("button");
        mrgBtn.type = "button";
        mrgBtn.className = "button button-primary";
        mrgBtn.textContent = "⑂ Merge PR";
        mrgBtn.addEventListener("click", async () => {
          try {
            await api("/api/tracker/pull-requests/merge", {
              method: "POST",
              body: { pr_id: pr.id, merged_by: "Quix" },
            });
            await loadProjectTracker();
            showToast(`Merged ${pr.id} into ${pr.target_branch}`);
          } catch (err) { showToast(err.message, true); }
        });
        actions.append(appBtn, mrgBtn);
      }
      head.append(left, actions);
      card.append(head);

      const desc = document.createElement("div");
      desc.className = "trk-desc";
      desc.textContent = pr.summary || "";
      card.append(desc);

      const checksWrap = document.createElement("div");
      checksWrap.className = "card-context-strip";
      Object.entries(pr.verification_checks || {}).forEach(([k, ok]) => {
        const cp = document.createElement("span");
        cp.className = `rename-status-pill ${ok ? "is-synced" : "is-invalid"}`;
        cp.textContent = `${ok ? "✓" : "✕"} ${k}`;
        checksWrap.append(cp);
      });
      card.append(checksWrap);

      const meta = document.createElement("div");
      meta.className = "trk-meta-line";
      const revs = (pr.reviews || []).map((r) => `${r.reviewer} (${r.decision})`).join(", ") || "none";
      meta.textContent = [
        `Author: ${pr.author}`,
        pr.change_request_id ? `Change Control: ${pr.change_request_id}` : "",
        (pr.work_item_ids || []).length ? `Work Items: ${pr.work_item_ids.join(", ")}` : "",
        `Reviews: ${revs}`,
        pr.merged_at ? `Merged: ${pr.merged_at} (${pr.merge_commit_id || ""})` : `Opened: ${pr.created_at}`,
      ].filter(Boolean).join(" · ");
      card.append(meta);

      el.trackerPrsList.append(card);
    });
  }

  function renderTrackerCommits(commits) {
    el.trackerCommitsList.replaceChildren();
    [...commits].reverse().forEach((c) => {
      const card = document.createElement("article");
      card.className = "trk-card";

      const head = document.createElement("div");
      head.className = "trk-card-head";
      const left = document.createElement("div");
      left.className = "trk-head-left";
      const code = document.createElement("span");
      code.className = "trk-id-code";
      code.textContent = c.id;
      const br = document.createElement("span");
      br.className = "tag-badge-prio";
      br.textContent = `⑂ ${c.branch}`;
      const title = document.createElement("span");
      title.className = "trk-title";
      title.textContent = c.message;
      left.append(code, br, title);
      head.append(left);
      card.append(head);

      const meta = document.createElement("div");
      meta.className = "trk-meta-line";
      meta.textContent = [
        `Author: ${c.author}`,
        `Timestamp: ${c.timestamp}`,
        c.pr_id ? `PR: ${c.pr_id}` : "",
        (c.work_item_ids || []).length ? `Items: ${c.work_item_ids.join(", ")}` : "",
        `Tree SHA-256: ${(c.tree_hash || "").slice(0, 14)}…`,
      ].filter(Boolean).join(" · ");
      card.append(meta);

      if (c.files_changed && c.files_changed.length > 0) {
        const det = document.createElement("details");
        det.className = "trk-manifest-details";
        const sum = document.createElement("summary");
        sum.textContent = `${c.files_changed.length} file(s) in commit diff`;
        det.append(sum);
        const list = document.createElement("div");
        list.className = "trk-file-list";
        c.files_changed.forEach((fc) => {
          const row = document.createElement("div");
          const shaTxt = fc.sha256 ? ` · sha256:${fc.sha256.slice(0, 12)}` : "";
          const lnTxt = fc.lines !== null && fc.lines !== undefined ? ` (${fc.lines} lines)` : "";
          row.textContent = `[${fc.action.toUpperCase()}] ${fc.path}${lnTxt}${shaTxt}`;
          list.append(row);
        });
        det.append(list);
        card.append(det);
      }

      el.trackerCommitsList.append(card);
    });
  }

  function renderTrackerCrsAndSessions(crs, sessions) {
    el.trackerCrsList.replaceChildren();
    [...crs].reverse().forEach((cr) => {
      const card = document.createElement("article");
      card.className = "trk-card";
      const head = document.createElement("div");
      head.className = "trk-card-head";
      const left = document.createElement("div");
      left.className = "trk-head-left";
      const code = document.createElement("span");
      code.className = "trk-id-code";
      code.textContent = cr.id;
      const st = document.createElement("span");
      st.className = `rename-status-pill ${cr.status === "implemented" ? "is-synced" : "is-pending"}`;
      st.textContent = `${cr.status.toUpperCase()} · RISK:${cr.risk_level.toUpperCase()}`;
      const title = document.createElement("span");
      title.className = "trk-title";
      title.textContent = cr.title;
      left.append(code, st, title);
      head.append(left);
      card.append(head);

      const desc = document.createElement("div");
      desc.className = "trk-desc";
      desc.textContent = `Rationale: ${cr.rationale} · Impact: ${cr.impact_summary || "—"}`;
      card.append(desc);

      const meta = document.createElement("div");
      meta.className = "trk-meta-line";
      meta.textContent = [
        `Requested by: ${cr.requested_by}`,
        cr.approved_by ? `Approved by: ${cr.approved_by}` : "",
        (cr.work_item_ids || []).length ? `Items: ${cr.work_item_ids.join(", ")}` : "",
        (cr.linked_pr_ids || []).length ? `PRs: ${cr.linked_pr_ids.join(", ")}` : "",
        `Updated: ${cr.updated_at}`,
      ].filter(Boolean).join(" · ");
      card.append(meta);
      el.trackerCrsList.append(card);
    });

    el.trackerSessionsList.replaceChildren();
    [...sessions].reverse().forEach((s) => {
      const card = document.createElement("article");
      card.className = "trk-card";
      const head = document.createElement("div");
      head.className = "trk-head-left";
      const code = document.createElement("span");
      code.className = "trk-id-code";
      code.textContent = s.id;
      const title = document.createElement("span");
      title.className = "trk-title";
      title.textContent = `${s.title} (${s.timestamp})`;
      head.append(code, title);
      const desc = document.createElement("div");
      desc.className = "trk-desc";
      desc.textContent = s.summary;
      card.append(head, desc);
      el.trackerSessionsList.append(card);
    });
  }

  const VIEW_LABELS = {
    assign: "Weaver",
    weaver: "Anansi Weaver",
    library: "Library",
    collections: "Collections",
    people: "Koh",
    rename: "Rename",
    catalogs: "Catalog",
    duplicates: "Dedupe",
    tags: "Tag",
    settings: "Config",
    recycle: "Trash",
    activity: "Activity",
    tracker: "luum",
  };

  function captureCurrentScreenState() {
    return {
      view: state.pageView,
      label: VIEW_LABELS[state.pageView] || "Previous Screen",
      scrollY: Math.round(window.scrollY || 0),
      assign: {
        mediaId: state.currentMedia ? state.currentMedia.id : null,
        filter: el.queueFilter.value,
        tag: el.tagFilter.value,
        mediaType: el.mediaTypeFilter.value,
        extension: el.extensionFilter.value,
        reaction: el.queueReactionFilter.value,
        q: el.searchInput.value,
        inspectorTab: state.reviewStudio?.inspectorTab || "tags",
        theaterMode: Boolean(state.reviewStudio?.theaterMode),
        filmstripOpen: state.reviewStudio?.filmstripOpen !== false,
        presetsOpen: Boolean(state.reviewStudio?.presetsOpen),
      },
      library: {
        tagId: state.library.tagId,
        personId: state.library.personId,
        personName: state.library.personName || "",
        favoritesOnly: Boolean(state.library.favoritesOnly),
        facetsCollapsed: Boolean(state.library.facetsCollapsed),
        presetsOpen: Boolean(state.library.presetsOpen),
        offset: state.library.offset,
        mediaType: el.libraryTypeFilter.value,
        reaction: el.libraryReactionFilter.value,
        q: el.librarySearchInput.value,
      },
      collections: {
        selectedTagId: state.collections.selectedTagId,
        q: el.collectionsMediaSearchInput.value,
      },
      rename: {
        mode: state.renameTab.mode,
        scope: el.renameScopeSelect.value,
        tag: el.renameTagFilter.value,
        mediaType: el.renameTypeFilter.value,
        extension: el.renameExtFilter.value,
        origOp: el.renameOrigOpSelect.value,
        origQ: el.renameOrigInput.value,
        histQ: el.renameHistorySearchInput.value,
      },
      duplicates: {
        mode: el.dupModeSelect.value,
        mediaType: el.dupTypeFilter.value,
        q: el.dupSearchInput.value,
        minSimilarity: Number(state.duplicates.minSimilarity) || 85,
        includeSubclips: state.duplicates.includeSubclips !== false,
        keeperPref: state.duplicates.keeperPref || state.config.dup_video_keeper_pref || "quality_first",
      },
      tags: {
        editingTagId: state.editingTagId,
        filter: el.tagConfigFilter.value,
        q: el.tagConfigSearch.value,
      },
      settings: {
        subtab: state.settingsSubtab || "playback",
      },
      weaver: {
        focusTagIds: [...(state.weaver?.focusTagIds || [])],
        pivotMediaId: state.weaver?.pivotMediaId || null,
        minSharedTags: Number(state.weaver?.minSharedTags || 1),
        maxMedia: Number(state.weaver?.maxMedia || 36),
        includeDescendants: state.weaver?.includeDescendants !== false,
        showCanopyMedia: state.weaver?.showCanopyMedia !== false,
        mediaType: el.weaverMediaTypeSelect ? el.weaverMediaTypeSelect.value : "",
        q: el.weaverSearchInput ? el.weaverSearchInput.value : "",
      },
    };
  }

  function schedulePersistNavState() {
    if (state.restoringNav) return;
    clearTimeout(state.navSaveTimer);
    state.navSaveTimer = setTimeout(() => {
      const payload = {
        current: captureCurrentScreenState(),
        stack: state.navStack.slice(-25),
      };
      saveSettings({ nav_state: payload }).catch(() => {});
    }, 260);
  }

  function renderNavBackButton() {
    if (!el.navBackBtn) return;
    if (state.navStack.length === 0) {
      el.navBackBtn.hidden = true;
      return;
    }
    const top = state.navStack[state.navStack.length - 1];
    el.navBackLabel.textContent = `Back to ${top.label || VIEW_LABELS[top.view] || "Previous"}`;
    el.navBackBtn.hidden = false;
  }

  function pushNavCheckpoint(customLabel = null) {
    if (state.restoringNav) return;
    const snap = captureCurrentScreenState();
    if (customLabel) snap.label = customLabel;
    state.navStack.push(snap);
    if (state.navStack.length > 25) state.navStack.shift();
    renderNavBackButton();
    schedulePersistNavState();
  }

  async function restoreScreenSnapshot(snap) {
    if (!snap || typeof snap !== "object") return;
    state.restoringNav = true;
    try {
      if (snap.assign) {
        el.queueFilter.value = snap.assign.filter || "untagged";
        el.tagFilter.value = snap.assign.tag || "";
        el.mediaTypeFilter.value = snap.assign.mediaType || "";
        await loadExtensions(el.mediaTypeFilter.value);
        el.extensionFilter.value = snap.assign.extension || "";
        if (el.queueReactionFilter) el.queueReactionFilter.value = snap.assign.reaction || "";
        el.searchInput.value = snap.assign.q || "";
        if (state.reviewStudio) {
          if (snap.assign.inspectorTab) state.reviewStudio.inspectorTab = snap.assign.inspectorTab;
          if (snap.assign.theaterMode !== undefined) state.reviewStudio.theaterMode = Boolean(snap.assign.theaterMode);
          if (snap.assign.filmstripOpen !== undefined) state.reviewStudio.filmstripOpen = snap.assign.filmstripOpen !== false;
          if (snap.assign.presetsOpen !== undefined) state.reviewStudio.presetsOpen = Boolean(snap.assign.presetsOpen);
        }
        if (typeof applyReviewStudioLayoutState === "function") applyReviewStudioLayoutState();
        if (typeof switchReviewInspectorTab === "function") {
          switchReviewInspectorTab(state.reviewStudio?.inspectorTab || "tags", { skipPersist: true });
        }
      }
      if (snap.library) {
        state.library.tagId = snap.library.tagId ?? null;
        state.library.personId = snap.library.personId ?? null;
        state.library.personName = snap.library.personName || "";
        state.library.favoritesOnly = Boolean(snap.library.favoritesOnly);
        if (snap.library.facetsCollapsed !== undefined) {
          state.library.facetsCollapsed = Boolean(snap.library.facetsCollapsed);
        }
        if (snap.library.presetsOpen !== undefined) {
          state.library.presetsOpen = Boolean(snap.library.presetsOpen);
        }
        syncLibraryFavFilterButton();
        syncUnifiedLibraryLayoutControls();
        state.library.offset = Number(snap.library.offset) || 0;
        el.libraryTypeFilter.value = snap.library.mediaType || "";
        if (el.libraryReactionFilter) el.libraryReactionFilter.value = snap.library.reaction || "";
        el.librarySearchInput.value = snap.library.q || "";
      }
      if (snap.collections) {
        state.collections.selectedTagId = snap.collections.selectedTagId ?? null;
        el.collectionsMediaSearchInput.value = snap.collections.q || "";
      }
      if (snap.rename) {
        state.renameTab.mode = snap.rename.mode || "pending";
        el.renameScopeSelect.value = snap.rename.scope || "unrenamed";
        el.renameTagFilter.value = snap.rename.tag || "";
        el.renameTypeFilter.value = snap.rename.mediaType || "";
        el.renameOrigOpSelect.value = snap.rename.origOp || "contains";
        el.renameOrigInput.value = snap.rename.origQ || "";
        el.renameHistorySearchInput.value = snap.rename.histQ || "";
      }
      if (snap.duplicates) {
        const restoredMode = snap.duplicates.mode || state.config.dup_mode || "exact";
        el.dupModeSelect.value = ["exact", "perceptual_video", "original_filename"].includes(restoredMode)
          ? restoredMode
          : "exact";
        el.dupTypeFilter.value = snap.duplicates.mediaType || "";
        el.dupSearchInput.value = snap.duplicates.q || "";
        if (snap.duplicates.minSimilarity !== undefined) {
          state.duplicates.minSimilarity = Number(snap.duplicates.minSimilarity) || 85;
        }
        if (snap.duplicates.includeSubclips !== undefined) {
          state.duplicates.includeSubclips = snap.duplicates.includeSubclips !== false;
        }
        if (snap.duplicates.keeperPref) {
          state.duplicates.keeperPref = snap.duplicates.keeperPref;
        }
        if (typeof syncDuplicatesToolbarMode === "function") syncDuplicatesToolbarMode();
      }
      if (snap.tags) {
        el.tagConfigFilter.value = snap.tags.filter || "all";
        el.tagConfigSearch.value = snap.tags.q || "";
      }
      if (snap.settings?.subtab) {
        state.settingsSubtab = snap.settings.subtab;
      }
      if (snap.weaver && state.weaver) {
        state.weaver.focusTagIds = Array.isArray(snap.weaver.focusTagIds)
          ? snap.weaver.focusTagIds.map(Number).filter((n) => n > 0)
          : [];
        state.weaver.pivotMediaId = snap.weaver.pivotMediaId ? Number(snap.weaver.pivotMediaId) : null;
        state.weaver.minSharedTags = Number(snap.weaver.minSharedTags) || 1;
        state.weaver.maxMedia = Number(snap.weaver.maxMedia) || 36;
        state.weaver.includeDescendants = snap.weaver.includeDescendants !== false;
        state.weaver.showCanopyMedia = snap.weaver.showCanopyMedia !== false;
        if (el.weaverMinSharedRange) el.weaverMinSharedRange.value = String(state.weaver.minSharedTags);
        if (el.weaverMinSharedValue) el.weaverMinSharedValue.textContent = `${state.weaver.minSharedTags}+`;
        if (el.weaverMaxMediaRange) el.weaverMaxMediaRange.value = String(state.weaver.maxMedia);
        if (el.weaverMaxMediaValue) el.weaverMaxMediaValue.textContent = String(state.weaver.maxMedia);
        if (el.weaverIncludeDescendantsCheck) el.weaverIncludeDescendantsCheck.checked = state.weaver.includeDescendants;
        if (el.weaverShowCanopyMediaCheck) el.weaverShowCanopyMediaCheck.checked = state.weaver.showCanopyMedia;
        if (el.weaverMediaTypeSelect) el.weaverMediaTypeSelect.value = snap.weaver.mediaType || "";
        if (el.weaverSearchInput) el.weaverSearchInput.value = snap.weaver.q || "";
      }

      const targetView = snap.view || "assign";
      switchView(targetView, { skipPersist: true });

      if (targetView === "assign") {
        await loadQueue(snap.assign?.mediaId ?? null);
      } else if (targetView === "weaver") {
        if (typeof loadAnansiWeaverGraph === "function") await loadAnansiWeaverGraph();
      } else if (targetView === "library") {
        await loadLibraryMedia(false);
      } else if (targetView === "catalogs") {
        await loadCatalogs();
      } else if (targetView === "collections") {
        await loadCollections();
      } else if (targetView === "people") {
        if (typeof loadPeopleWorkspace === "function") await loadPeopleWorkspace();
      } else if (targetView === "rename") {
        await loadRenameExtensions(el.renameTypeFilter.value);
        if (snap.rename?.extension) el.renameExtFilter.value = snap.rename.extension;
        switchRenameSubmode(state.renameTab.mode);
      } else if (targetView === "tags") {
        if (snap.tags?.editingTagId) {
          openTagInEditor(snap.tags.editingTagId, { recordNav: false });
        } else {
          renderTagConfigList();
        }
      } else if (targetView === "duplicates") {
        await loadDuplicates();
      } else if (targetView === "recycle") {
        await loadRecycleBin();
      } else if (targetView === "activity") {
        await loadUserActivityDashboard();
      } else if (targetView === "settings") {
        if (typeof openSettingsWorkspace === "function") await openSettingsWorkspace(state.settingsSubtab);
      } else if (targetView === "tracker") {
        await loadProjectTracker();
      }

      requestAnimationFrame(() => {
        window.scrollTo({ top: Number(snap.scrollY) || 0, behavior: "auto" });
      });
    } finally {
      state.restoringNav = false;
      renderNavBackButton();
      schedulePersistNavState();
    }
  }

  async function popNavCheckpoint() {
    if (state.navStack.length === 0) return;
    const snap = state.navStack.pop();
    renderNavBackButton();
    await restoreScreenSnapshot(snap);
  }

  function createContextualTagPill(tagObj) {
    // Renders a dual-action tag pill: click name to view tag's files (Library
    // or Collections if it's a Collection tag), click ⚙ to edit tag in Tag Config!
    const full = state.tags.find((t) => t.id === tagObj.id) || tagObj;
    const isRelTag = Boolean(full.is_relationship || (String(full.name || "").startsWith("Rel-") && String(full.name || "").includes("/")));
    const pill = document.createElement("span");
    pill.className = `quick-tag-pill${isRelTag ? " is-relationship-pill" : ""}`;

    const viewBtn = document.createElement("button");
    viewBtn.type = "button";
    viewBtn.className = "quick-tag-view-btn";
    const colPrefix = full.is_collection ? "❖ " : (isRelTag ? "🤝 " : "");
    viewBtn.textContent = `${colPrefix}${full.name}`;
    viewBtn.title = full.is_collection
      ? `Open Collection “${full.name}”`
      : `View files tagged “${full.full_path || full.name}” in Library`;
    viewBtn.addEventListener("click", (event) => {
      event.stopPropagation();
      if (full.is_collection) navigateToCollection(full.id);
      else navigateToTagInLibrary(full.id);
    });

    const editBtn = document.createElement("button");
    editBtn.type = "button";
    editBtn.className = "quick-tag-edit-btn";
    editBtn.textContent = "⚙";
    editBtn.title = `Configure tag “${full.name}”`;
    editBtn.setAttribute("aria-label", `Configure tag ${full.name}`);
    editBtn.addEventListener("click", (event) => {
      event.stopPropagation();
      openTagInEditor(full.id);
    });

    pill.append(viewBtn, editBtn);
    return pill;
  }

  async function navigateToTagInLibrary(tagId) {
    pushNavCheckpoint();
    state.library.personId = null;
    state.library.personName = "";
    state.library.tagId = tagId;
    state.library.offset = 0;
    if (el.libraryReactionFilter) el.libraryReactionFilter.value = "";
    switchView("library");
  }

  async function navigateToReactionInLibrary(reactionToken) {
    pushNavCheckpoint();
    state.library.tagId = null;
    state.library.offset = 0;
    if (el.libraryReactionFilter) {
      if (![...el.libraryReactionFilter.options].some((o) => o.value === reactionToken)) {
        const opt = document.createElement("option");
        opt.value = reactionToken;
        opt.textContent = reactionToken.startsWith("emoji:") ? reactionToken.slice(6) : "♥ Has hearts";
        el.libraryReactionFilter.append(opt);
      }
      el.libraryReactionFilter.value = reactionToken;
    }
    switchView("library");
  }

  async function navigateToCollection(collectionTagId, focusSectionTagId = null) {
    pushNavCheckpoint();
    state.collections.selectedTagId = collectionTagId;
    state.collections.focusSectionTagId = focusSectionTagId;
    switchView("collections");
  }

  async function navigateToMediaInReview(mediaId, {
    filterTagId = null,
    mediaType = "",
    reaction = "",
    searchQ = "",
    seekToThumbSec = null,
  } = {}) {
    pushNavCheckpoint();
    el.queueFilter.value = "all";
    el.tagFilter.value = filterTagId !== null ? String(filterTagId) : "";
    el.mediaTypeFilter.value = mediaType || "";
    await loadExtensions(el.mediaTypeFilter.value);
    el.extensionFilter.value = "";
    if (el.queueReactionFilter) el.queueReactionFilter.value = reaction || "";
    el.searchInput.value = searchQ || "";
    if (seekToThumbSec !== null && Number.isFinite(Number(seekToThumbSec))) {
      state.pendingVideoSeekSec = Number(seekToThumbSec);
    }
    switchView("assign");
    await loadQueue(null, mediaId);
  }

  // -----------------------------------------------------------------------
  // Feature F-06: Collections Screen & Child-Tag Sections (US-6.1 & US-6.2)
  // -----------------------------------------------------------------------

  async function loadCollections() {
    if (el.collectionsContent) el.collectionsContent.setAttribute("aria-busy", "true");
    try {
      const cid = activeCatalogQueryParam();
      const response = await api(`/api/collections${cid ? `?catalog_id=${encodeURIComponent(cid)}` : ""}`);
      state.collections.list = response.collections || [];
      if (
        state.collections.selectedTagId !== null &&
        !state.collections.list.some((c) => c.tag.id === state.collections.selectedTagId)
      ) {
        state.collections.selectedTagId = null;
      }
      renderCollectionsView();
    } finally {
      if (el.collectionsContent) el.collectionsContent.setAttribute("aria-busy", "false");
    }
  }

  function renderCollectionsView() {
    if (!el.collectionsSidebarList || !el.collectionsContent) return;

    // Sort collections using Universal Tag Sorting (F-11)!
    const tagToCol = new Map(state.collections.list.map((c) => [c.tag.id, c]));
    const sortedColTags = sortTagsArray(state.collections.list.map((c) => c.tag));
    el.collectionsCountBadge.textContent = String(sortedColTags.length);

    // 1. Sidebar list
    el.collectionsSidebarList.replaceChildren();
    const allRow = document.createElement("button");
    allRow.type = "button";
    allRow.className = `library-tag-row${state.collections.selectedTagId === null ? " active" : ""}`;
    const allSym = document.createElement("span");
    allSym.className = "library-tag-symbol";
    allSym.textContent = "❖";
    const allLbl = document.createElement("span");
    allLbl.className = "library-tag-name";
    allLbl.textContent = "All Collections";
    const allCnt = document.createElement("span");
    allCnt.className = "library-tag-usage";
    allCnt.textContent = String(sortedColTags.length);
    allRow.append(allSym, allLbl, allCnt);
    allRow.addEventListener("click", () => {
      state.collections.selectedTagId = null;
      renderCollectionsView();
      schedulePersistNavState();
    });
    el.collectionsSidebarList.append(allRow);

    const sideQ = el.collectionsSearchInput.value.trim().toLocaleLowerCase();
    sortedColTags
      .filter((t) => !sideQ || t.name.toLocaleLowerCase().includes(sideQ))
      .forEach((ctag) => {
        const colObj = tagToCol.get(ctag.id);
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = `library-tag-row${state.collections.selectedTagId === ctag.id ? " active" : ""}`;
        const sym = document.createElement("span");
        sym.className = "library-tag-symbol";
        sym.textContent = "❖";
        const name = document.createElement("span");
        name.className = "library-tag-name";
        name.textContent = ctag.name;
        btn.append(sym, name);

        const cnt = document.createElement("span");
        cnt.className = "library-tag-usage";
        cnt.textContent = Number(colObj?.total_media_count || 0).toLocaleString();
        btn.append(cnt);
        btn.addEventListener("click", () => {
          state.collections.selectedTagId = ctag.id;
          renderCollectionsView();
          schedulePersistNavState();
        });
        el.collectionsSidebarList.append(btn);
      });

    // 2. Main area
    state.bulk.visibleCollectionIds = [];
    el.collectionsContent.replaceChildren();
    if (sortedColTags.length === 0) {
      el.collectionsHeading.textContent = "All Collections";
      el.collectionsSubheading.textContent = "Designate any tag as a Collection tag to group related media and child-tag Sections.";
      el.collectionEditTagBtn.hidden = true;
      el.collectionReviewQueueBtn.hidden = true;

      const empty = document.createElement("div");
      empty.className = "library-empty panel";
      const wrap = document.createElement("div");
      const p = document.createElement("p");
      p.textContent = "No Collection tags exist yet. Open Tag Configuration and toggle “Collection tag” on any tag (any child tags beneath it automatically appear as Sections!).";
      const goBtn = document.createElement("button");
      goBtn.type = "button";
      goBtn.className = "button button-primary";
      goBtn.textContent = "⚙ Configure Collection Tags";
      goBtn.addEventListener("click", () => {
        pushNavCheckpoint();
        switchView("tags");
      });
      wrap.append(p, goBtn);
      empty.append(wrap);
      el.collectionsContent.append(empty);
      return;
    }

    const mediaQuery = el.collectionsMediaSearchInput.value.trim().toLocaleLowerCase();
    const matchesMediaQuery = (item) => {
      if (!mediaQuery) return true;
      const hay = `${item.display_name || ""} ${item.filename || ""} ${item.original_filename || ""}`.toLocaleLowerCase();
      return hay.includes(mediaQuery);
    };

    if (state.collections.selectedTagId === null) {
      // Overview of all Collections
      el.collectionsHeading.textContent = "All Collections";
      el.collectionsSubheading.textContent = "Select a Collection card to browse its media and child-tag Sections.";
      el.collectionEditTagBtn.hidden = true;
      el.collectionReviewQueueBtn.hidden = true;

      const grid = document.createElement("div");
      grid.className = "collections-overview-grid";

      sortedColTags.forEach((ctag) => {
        const col = tagToCol.get(ctag.id);
        if (!col) return;
        if (mediaQuery && !ctag.name.toLocaleLowerCase().includes(mediaQuery) && !col.all_items.some(matchesMediaQuery)) {
          return;
        }
        const card = document.createElement("article");
        card.className = "collection-overview-card";

        const openBtn = document.createElement("button");
        openBtn.type = "button";
        openBtn.className = "collection-cover-btn";
        openBtn.addEventListener("click", () => {
          state.collections.selectedTagId = ctag.id;
          renderCollectionsView();
          schedulePersistNavState();
        });

        const coverBox = document.createElement("div");
        coverBox.className = "collection-cover-box";
        if (col.cover_item) {
          if (col.cover_item.media_type === "image") {
            const img = document.createElement("img");
            img.src = `/media/${col.cover_item.id}`;
            img.alt = "";
            img.loading = "lazy";
            coverBox.append(img);
          } else if (col.cover_item.has_thumbnail && col.cover_item.thumbnail_url) {
            const img = document.createElement("img");
            img.src = col.cover_item.thumbnail_url;
            img.alt = "";
            img.loading = "lazy";
            coverBox.append(img);
            if (typeof attachHoverThumbnailScrub === "function") attachHoverThumbnailScrub(coverBox, img, col.cover_item, { showOverlay: true });
          } else {
            coverBox.textContent = "▶";
          }
        } else {
          coverBox.textContent = "❖";
        }

        const hdr = document.createElement("div");
        hdr.className = "collection-card-header";
        const title = document.createElement("span");
        title.className = "collection-card-title";
        title.textContent = `❖ ${ctag.name}`;
        hdr.append(title);


        const statsLine = document.createElement("div");
        statsLine.className = "collection-card-stats";
        const secCount = col.sections.length;
        statsLine.textContent = `${col.total_media_count.toLocaleString()} ${col.total_media_count === 1 ? "file" : "files"} · ${secCount} ${secCount === 1 ? "Section" : "Sections"}`;

        openBtn.append(coverBox, hdr, statsLine);
        card.append(openBtn);

        if (col.sections.length > 0) {
          const secPills = document.createElement("div");
          secPills.className = "collection-section-pills";
          sortTagsArray(col.sections.map((s) => s.tag)).forEach((secTag) => {
            const secObj = col.sections.find((s) => s.tag.id === secTag.id);
            const sp = document.createElement("button");
            sp.type = "button";
            sp.className = "collection-sec-pill";
            sp.textContent = `↳ ${secTag.name} (${secObj ? secObj.media_count : 0})`;
            sp.title = `Open Section “${secTag.name}” in ${ctag.name}`;
            sp.addEventListener("click", () => {
              state.collections.selectedTagId = ctag.id;
              state.collections.focusSectionTagId = secTag.id;
              renderCollectionsView();
            });
            secPills.append(sp);
          });
          card.append(secPills);
        }

        const footerActions = document.createElement("div");
        footerActions.className = "card-context-strip";
        const editColBtn = document.createElement("button");
        editColBtn.type = "button";
        editColBtn.className = "mini-button";
        editColBtn.textContent = "⚙ Edit Tag";
        editColBtn.addEventListener("click", () => openTagInEditor(ctag.id));
        const reviewColBtn = document.createElement("button");
        reviewColBtn.type = "button";
        reviewColBtn.className = "mini-button";
        reviewColBtn.textContent = "✎ Review";
        reviewColBtn.disabled = col.all_items.length === 0;
        reviewColBtn.addEventListener("click", () => {
          if (col.all_items.length > 0) {
            navigateToMediaInReview(col.all_items[0].id, { filterTagId: ctag.id });
          }
        });
        footerActions.append(reviewColBtn, editColBtn);
        card.append(footerActions);

        grid.append(card);
      });

      el.collectionsContent.append(grid);
      return;
    }

    // Selected Single Collection Detail View with Child-Tag Sections (US-6.2)
    const activeCol = tagToCol.get(state.collections.selectedTagId);
    if (!activeCol) return;
    const ctag = activeCol.tag;

    el.collectionsHeading.textContent = `❖ ${ctag.name}`;
    el.collectionsSubheading.textContent = activeCol.sections.length > 0
      ? `${activeCol.total_media_count.toLocaleString()} files organized across ${activeCol.sections.length} child-tag ${activeCol.sections.length === 1 ? "Section" : "Sections"}.`
      : `${activeCol.total_media_count.toLocaleString()} files in this Collection. Add child tags under “${ctag.name}” in Tag Configuration to create Sections.`;
    el.collectionEditTagBtn.hidden = false;
    el.collectionReviewQueueBtn.hidden = activeCol.all_items.length === 0;

    // Render each direct child tag as a Section (US-6.2), ordered by Universal Tag Sort!
    const sortedSectionTags = sortTagsArray(activeCol.sections.map((s) => s.tag));
    sortedSectionTags.forEach((secTag) => {
      const sec = activeCol.sections.find((s) => s.tag.id === secTag.id);
      if (!sec) return;
      const filteredItems = sec.items.filter(matchesMediaQuery);

      const block = document.createElement("section");
      block.className = "collection-section-block panel";
      block.id = `collection-section-${secTag.id}`;

      const hdr = document.createElement("div");
      hdr.className = "collection-section-header";

      const titleGrp = document.createElement("div");
      titleGrp.className = "collection-section-title-group";
      const titleLine = document.createElement("div");
      titleLine.className = "collection-section-title-line";
      const h3 = document.createElement("h3");
      h3.textContent = `↳ ${secTag.name}`;
      titleLine.append(h3);

      const cntBadge = document.createElement("span");
      cntBadge.className = "rename-status-pill";
      cntBadge.textContent = `${filteredItems.length.toLocaleString()} ${filteredItems.length === 1 ? "file" : "files"}`;
      titleLine.append(cntBadge);
      titleGrp.append(titleLine);

      if (sec.sub_tags && sec.sub_tags.length > 0) {
        const subStrip = document.createElement("div");
        subStrip.className = "card-context-strip";
        sortTagsArray(sec.sub_tags).forEach((st) => {
          subStrip.append(createContextualTagPill(st));
        });
        titleGrp.append(subStrip);
      }

      const actGrp = document.createElement("div");
      actGrp.className = "collection-section-actions";
      const revSecBtn = document.createElement("button");
      revSecBtn.type = "button";
      revSecBtn.className = "mini-button";
      revSecBtn.textContent = "✎ Review Section";
      revSecBtn.disabled = filteredItems.length === 0;
      revSecBtn.addEventListener("click", () => {
        if (filteredItems.length > 0) {
          navigateToMediaInReview(filteredItems[0].id, { filterTagId: secTag.id });
        }
      });
      const libSecBtn = document.createElement("button");
      libSecBtn.type = "button";
      libSecBtn.className = "mini-button";
      libSecBtn.textContent = "▦ Open in Library";
      libSecBtn.addEventListener("click", () => navigateToTagInLibrary(secTag.id));
      const editSecBtn = document.createElement("button");
      editSecBtn.type = "button";
      editSecBtn.className = "mini-button";
      editSecBtn.textContent = "⚙ Edit Section Tag";
      editSecBtn.addEventListener("click", () => openTagInEditor(secTag.id));

      actGrp.append(revSecBtn, libSecBtn, editSecBtn);
      hdr.append(titleGrp, actGrp);
      block.append(hdr);

      if (filteredItems.length === 0) {
        const emp = document.createElement("div");
        emp.className = "tag-list-empty";
        emp.textContent = mediaQuery
          ? "No files in this Section match the filter."
          : `No media tagged with “${secTag.name}” yet.`;
        block.append(emp);
      } else {
        const secGrid = document.createElement("div");
        secGrid.className = "library-grid";
        filteredItems.forEach((item) => {
          if (!state.bulk.visibleCollectionIds.includes(item.id)) state.bulk.visibleCollectionIds.push(item.id);
          secGrid.append(buildMediaCardElement(item, { contextTagId: secTag.id }));
        });
        block.append(secGrid);
      }
      el.collectionsContent.append(block);
    });

    // Render any items tagged directly with the Collection Tag (outside child Sections)
    const directFiltered = activeCol.unsectioned_items.filter(matchesMediaQuery);
    if (directFiltered.length > 0 || activeCol.sections.length === 0) {
      const directBlock = document.createElement("section");
      directBlock.className = "collection-section-block panel";
      const hdr = document.createElement("div");
      hdr.className = "collection-section-header";
      const h3 = document.createElement("h3");
      h3.textContent = activeCol.sections.length > 0
        ? `General · Directly in “${ctag.name}” (${directFiltered.length.toLocaleString()})`
        : `Media in “${ctag.name}” (${directFiltered.length.toLocaleString()})`;
      hdr.append(h3);
      directBlock.append(hdr);

      if (directFiltered.length === 0) {
        const emp = document.createElement("div");
        emp.className = "tag-list-empty";
        emp.textContent = mediaQuery
          ? "No matching files."
          : `No files have been tagged with “${ctag.name}” yet.`;
        directBlock.append(emp);
      } else {
        const grid = document.createElement("div");
        grid.className = "library-grid";
        directFiltered.forEach((item) => {
          if (!state.bulk.visibleCollectionIds.includes(item.id)) state.bulk.visibleCollectionIds.push(item.id);
          grid.append(buildMediaCardElement(item, { contextTagId: ctag.id }));
        });
        directBlock.append(grid);
      }
      el.collectionsContent.append(directBlock);
    }

    if (state.collections.focusSectionTagId !== null) {
      const targetEl = document.getElementById(`collection-section-${state.collections.focusSectionTagId}`);
      state.collections.focusSectionTagId = null;
      if (targetEl) targetEl.scrollIntoView({ behavior: "smooth", block: "start" });
    }
  }

  function syncUnifiedLibraryLayoutControls() {
    if (el.libraryView) {
      el.libraryView.classList.toggle("is-facets-collapsed", Boolean(state.library.facetsCollapsed));
    }
    if (el.libraryFacetToggleBtn) {
      const open = !state.library.facetsCollapsed;
      el.libraryFacetToggleBtn.classList.toggle("active", open);
      el.libraryFacetToggleBtn.setAttribute("aria-pressed", String(open));
    }
    if (el.libraryPresetsBar) {
      el.libraryPresetsBar.hidden = !state.library.presetsOpen;
    }
    if (el.libraryPresetsToggleBtn) {
      el.libraryPresetsToggleBtn.classList.toggle("active", Boolean(state.library.presetsOpen));
      el.libraryPresetsToggleBtn.setAttribute("aria-expanded", String(Boolean(state.library.presetsOpen)));
    }
    if (typeof syncLibraryPersonFacetDropdown === "function") {
      syncLibraryPersonFacetDropdown(state.people.list);
    }
  }

  function toggleLibraryFacetsSidebar(forceCollapsed = null) {
    state.library.facetsCollapsed = forceCollapsed !== null
      ? Boolean(forceCollapsed)
      : !Boolean(state.library.facetsCollapsed);
    syncUnifiedLibraryLayoutControls();
    schedulePersistNavState();
  }

  function toggleLibraryPresetsDrawer(forceOpen = null) {
    state.library.presetsOpen = forceOpen !== null
      ? Boolean(forceOpen)
      : !Boolean(state.library.presetsOpen);
    syncUnifiedLibraryLayoutControls();
    schedulePersistNavState();
  }

  async function resetAllLibraryFacets() {
    state.library.tagId = null;
    state.library.personId = null;
    state.library.personName = "";
    state.library.favoritesOnly = false;
    state.library.offset = 0;
    syncLibraryFavFilterButton();
    if (el.libraryTypeFilter) el.libraryTypeFilter.value = "";
    if (el.libraryReactionFilter) el.libraryReactionFilter.value = "";
    if (el.libraryPersonFacetSelect) el.libraryPersonFacetSelect.value = "";
    if (el.librarySearchInput) el.librarySearchInput.value = "";
    await loadLibraryMedia(true);
  }

  function switchView(viewName, { skipPersist = false } = {}) {
    if (typeof stopAllActiveThumbnailScrubs === "function") stopAllActiveThumbnailScrubs();
    if (typeof stopAllWeaverSvgScrubs === "function") stopAllWeaverSvgScrubs();
    const keepMiniOpenViews = new Set(["assign", "weaver", "library", "collections", "people", "duplicates"]);
    if (!keepMiniOpenViews.has(viewName) && typeof closeRelatedMiniPlayer === "function") {
      closeRelatedMiniPlayer();
    }
    state.pageView = viewName;
    const views = [
      { key: "assign", section: el.assignView, tab: el.assignViewTab },
      { key: "weaver", section: el.weaverView, tab: el.weaverViewTab },
      { key: "library", section: el.libraryView, tab: el.libraryViewTab },
      { key: "catalogs", section: el.catalogsView, tab: el.catalogsViewTab },
      { key: "collections", section: el.collectionsView, tab: el.collectionsViewTab },
      { key: "people", section: el.peopleView, tab: el.peopleViewTab },
      { key: "rename", section: el.renameView, tab: el.renameViewTab },
      { key: "duplicates", section: el.duplicatesView, tab: el.duplicatesViewTab },
      { key: "tags", section: el.tagsView, tab: el.tagsViewTab },
      { key: "settings", section: el.settingsView, tab: el.settingsViewTab },
      { key: "recycle", section: el.recycleView, tab: el.recycleViewTab },
      { key: "activity", section: el.activityView, tab: el.activityViewTab },
      { key: "tracker", section: el.trackerView, tab: el.trackerViewTab },
    ];
    views.forEach(({ key, section, tab }) => {
      const active = key === viewName;
      section.hidden = !active;
      const tabIsActive = key === "library"
        ? (viewName === "library" || viewName === "collections")
        : active;
      tab.classList.toggle("active", tabIsActive);
      if (tabIsActive) tab.setAttribute("aria-current", "page");
      else tab.removeAttribute("aria-current");
    });
    if (viewName === "library") syncUnifiedLibraryLayoutControls();
    if (typeof refreshOpenMiniPlayerComparison === "function") refreshOpenMiniPlayerComparison();
    syncBulkActionBar();
    if (!skipPersist) {
      if (viewName === "weaver") {
        if (typeof loadAnansiWeaverGraph === "function") loadAnansiWeaverGraph();
      } else if (viewName === "library") {
        loadLibraryMedia(false).catch((error) => showToast(error.message, true));
      } else if (viewName === "catalogs") {
        loadCatalogs();
      } else if (viewName === "collections") {
        loadCollections().catch((error) => showToast(error.message, true));
      } else if (viewName === "people") {
        if (typeof loadPeopleWorkspace === "function") loadPeopleWorkspace();
      } else if (viewName === "rename") {
        loadRenameExtensions(el.renameTypeFilter.value).catch(() => {});
        if (state.renameTab.mode === "pending") {
          loadPendingRenames().catch((error) => showToast(error.message, true));
        } else {
          loadGlobalRenameHistory().catch((error) => showToast(error.message, true));
        }
      } else if (viewName === "duplicates") {
        loadDuplicates().catch((error) => showToast(error.message, true));
      } else if (viewName === "tags") {
        renderTagConfigList();
        if (typeof loadRelationshipsData === "function") loadRelationshipsData();
      } else if (viewName === "settings") {
        if (typeof openSettingsWorkspace === "function") openSettingsWorkspace();
      } else if (viewName === "recycle") {
        loadRecycleBin().catch((error) => showToast(error.message, true));
      } else if (viewName === "activity") {
        loadUserActivityDashboard();
      } else if (viewName === "tracker") {
        loadProjectTracker();
      }
      schedulePersistNavState();
    }
  }

  function renderLibraryTagList() {
    if (!el.libraryTagList) return;
    el.libraryTagCount.textContent = String(state.tags.filter((t) => !t.is_system).length);
    el.libraryTagList.replaceChildren();

    const allButton = document.createElement("button");
    allButton.type = "button";
    allButton.className = `library-tag-row${state.library.tagId === null && !state.library.favoritesOnly ? " active" : ""}`;
    const allSymbol = document.createElement("span");
    allSymbol.className = "library-tag-symbol";
    allSymbol.textContent = "▦";
    const allName = document.createElement("span");
    allName.className = "library-tag-name";
    allName.textContent = "All media";
    const allUsage = document.createElement("span");
    allUsage.className = "library-tag-usage";
    allUsage.textContent = Number(state.stats.total || 0).toLocaleString();
    allButton.append(allSymbol, allName, allUsage);
    allButton.addEventListener("click", () => {
      state.library.favoritesOnly = false;
      syncLibraryFavFilterButton();
      selectLibraryTag(null);
    });
    el.libraryTagList.append(allButton);

    // Pinned Favorites Filter Row in Library Sidebar (Feature F-14: US-14.2)
    const favButton = document.createElement("button");
    favButton.type = "button";
    favButton.className = `library-tag-row is-favorites-row${state.library.tagId === null && state.library.favoritesOnly ? " active" : ""}`;
    const favSymbol = document.createElement("span");
    favSymbol.className = "library-tag-symbol";
    favSymbol.textContent = "★";
    const favName = document.createElement("span");
    favName.className = "library-tag-name";
    favName.textContent = "Favorites";
    const favUsage = document.createElement("span");
    favUsage.className = "library-tag-usage";
    favUsage.textContent = Number(state.stats.favorites || 0).toLocaleString();
    favButton.append(favSymbol, favName, favUsage);
    favButton.addEventListener("click", () => {
      state.library.tagId = null;
      state.library.favoritesOnly = true;
      state.library.offset = 0;
      syncLibraryFavFilterButton();
      renderLibraryTagList();
      loadLibraryMedia(false).catch((err) => showToast(err.message, true));
    });
    el.libraryTagList.append(favButton);

    const query = el.libraryTagSearch.value.trim().toLocaleLowerCase();
    const relChildrenTotal = (state.tags || []).filter((t) => !t.is_system && t.is_relationship).length;
    const hideCollapsedRelChildren = Boolean(state.config.collapse_relationship_tags && !query);

    const matches = sortTagsArray(state.tags).filter((tag) => {
      if (hideCollapsedRelChildren && tag.is_relationship) return false;
      if (!query) return true;
      return (
        tag.name.toLocaleLowerCase().includes(query) ||
        String(tag.full_path || "").toLocaleLowerCase().includes(query) ||
        String(tag.abbreviation || "").toLocaleLowerCase().includes(query)
      );
    });

    matches.forEach((tag) => {
      const button = document.createElement("button");
      button.type = "button";
      button.className = `library-tag-row${state.library.tagId === tag.id ? " active" : ""}`;
      const abbrevNote = tag.abbreviation ? ` (file abbrev: ${tag.abbreviation})` : "";
      button.title = `${tag.full_path || tag.name}${abbrevNote}`;

      const symbol = document.createElement("span");
      symbol.className = "library-tag-symbol";
      symbol.textContent = tag.is_system ? "🔒" : (tag.is_relationship ? "🤝" : (tag.is_collection ? "❖" : "#"));

      const name = document.createElement("span");
      name.className = "library-tag-name";
      const sysCountSuffix = tag.is_system && hideCollapsedRelChildren && relChildrenTotal > 0
        ? ` (${relChildrenTotal})`
        : "";
      name.textContent = (tag.depth > 0 ? `${"↳ ".repeat(Math.min(tag.depth, 3))}${tag.name}` : tag.name) + sysCountSuffix;

      button.append(symbol, name);

      const count = document.createElement("span");
      count.className = "library-tag-usage";
      count.textContent = Number(tag.usage_count || 0).toLocaleString();
      button.append(count);
      button.addEventListener("click", () => selectLibraryTag(tag.id));

      if (tag.is_system && relChildrenTotal > 0 && !query) {
        const shell = document.createElement("div");
        shell.className = "library-tag-row-shell";
        const twisty = document.createElement("button");
        twisty.type = "button";
        twisty.className = "library-rel-collapse-twisty";
        const isCol = Boolean(state.config.collapse_relationship_tags);
        twisty.setAttribute("aria-expanded", String(!isCol));
        twisty.textContent = isCol ? "▸" : "▾";
        twisty.title = isCol
          ? `Expand all ${relChildrenTotal} Relationship (Rel-*) tags`
          : `Collapse all ${relChildrenTotal} Relationship (Rel-*) tags into one line`;
        twisty.addEventListener("click", (ev) => {
          ev.stopPropagation();
          if (typeof toggleCollapseRelationshipTags === "function") {
            toggleCollapseRelationshipTags(!isCol);
          }
        });
        shell.append(twisty, button);
        el.libraryTagList.append(shell);
      } else {
        el.libraryTagList.append(button);
      }
    });

    if (state.tags.length && matches.length === 0) {
      const empty = document.createElement("div");
      empty.className = "tag-list-empty";
      empty.textContent = "No tags match your search.";
      el.libraryTagList.append(empty);
    }
  }

  async function selectLibraryTag(tagId) {
    state.library.tagId = tagId;
    state.library.offset = 0;
    renderLibraryTagList();
    await loadLibraryMedia(false);
  }

  async function loadLibraryMedia(resetOffset = false) {
    if (resetOffset) state.library.offset = 0;
    const parameters = new URLSearchParams({
      filter: "all",
      limit: String(state.library.limit),
      offset: String(state.library.offset),
      q: el.librarySearchInput.value.trim(),
    });
    const cid = activeCatalogQueryParam();
    if (cid) parameters.set("catalog_id", cid);
    if (state.library.tagId !== null) parameters.set("tag", String(state.library.tagId));
    if (state.library.personId !== null) parameters.set("person_id", String(state.library.personId));
    if (state.library.favoritesOnly) parameters.set("favorite", "1");
    if (el.libraryTypeFilter.value) parameters.set("media_type", el.libraryTypeFilter.value);
    if (el.libraryReactionFilter && el.libraryReactionFilter.value) {
      parameters.set("reaction", el.libraryReactionFilter.value);
    }

    el.libraryGrid.setAttribute("aria-busy", "true");
    const response = await api(`/api/media?${parameters.toString()}`);
    state.library.count = response.count;
    state.library.items = response.items || [];
    renderLibraryGrid(response.items);
    renderLibraryTagList();

    const start = response.count ? state.library.offset + 1 : 0;
    const end = Math.min(state.library.offset + response.items.length, response.count);
    el.libraryPageStatus.textContent = response.count
      ? `${start.toLocaleString()}–${end.toLocaleString()} of ${response.count.toLocaleString()} files`
      : "No matching media";
    const selectedTagObj = state.tags.find((tag) => tag.id === state.library.tagId) || null;
    const activePersonObj = state.library.personId !== null
      ? ((state.people.list || []).find((p) => Number(p.id) === Number(state.library.personId)) || { id: state.library.personId, name: state.library.personName || `Person #${state.library.personId}` })
      : null;
    if (el.libraryPersonFilterBanner) {
      el.libraryPersonFilterBanner.hidden = !activePersonObj;
      if (activePersonObj && el.libraryPersonFilterText) {
        el.libraryPersonFilterText.textContent = `👤 Filtering Library to confirmed appearances of “${activePersonObj.name}”`;
      }
    }
    if (el.libraryPersonFacetSelect) {
      const wantP = state.library.personId !== null ? String(state.library.personId) : "";
      if ([...el.libraryPersonFacetSelect.options].some((o) => o.value === wantP)) {
        el.libraryPersonFacetSelect.value = wantP;
      } else {
        el.libraryPersonFacetSelect.value = "";
      }
    }
    el.libraryHeading.textContent = activePersonObj
      ? `👤 ${activePersonObj.name}`
      : (selectedTagObj
        ? (state.library.favoritesOnly ? `★ ${selectedTagObj.name}` : selectedTagObj.name)
        : (state.library.favoritesOnly ? "★ Favorites" : "All media"));
    if (el.libraryEditSelectedTagBtn) {
      el.libraryEditSelectedTagBtn.hidden = !selectedTagObj;
    }
    const reactVal = el.libraryReactionFilter ? el.libraryReactionFilter.value : "";
    const reactSuffix = reactVal
      ? ` · filtered by ${reactVal === "heart" ? "♥ hearts" : reactVal.slice(6)}`
      : "";
    el.librarySubheading.textContent = selectedTagObj
      ? `Showing media tagged “${selectedTagObj.full_path || selectedTagObj.name}”${reactSuffix}.`
      : `Browse all indexed images and videos${reactSuffix}.`;
    setButtonDisabled(el.libraryPrevBtn, state.library.offset <= 0);
    setButtonDisabled(el.libraryNextBtn, state.library.offset + state.library.limit >= response.count);
    el.libraryGrid.setAttribute("aria-busy", "false");
    schedulePersistNavState();
  }

  function buildMediaCardElement(item, { contextTagId = null } = {}) {
    // Reusable media card for Library and Collections screens (F-05, F-06, F-07, F-20).
    const isSelected = state.bulk.selectedIds.has(item.id);
    const card = document.createElement("article");
    card.className = `library-media-card${isSelected ? " is-bulk-selected" : ""}`;
    card.dataset.mediaId = String(item.id);

    // Multi-Select Checkbox Overlay (Feature F-20: US-20.1)
    const bulkWrap = document.createElement("label");
    bulkWrap.className = "card-bulk-check-wrap";
    bulkWrap.title = "Select file for bulk actions";
    bulkWrap.addEventListener("click", (ev) => ev.stopPropagation());
    const bulkCheck = document.createElement("input");
    bulkCheck.type = "checkbox";
    bulkCheck.className = "card-bulk-checkbox";
    bulkCheck.checked = isSelected;
    bulkCheck.setAttribute("aria-label", `Select ${item.display_name || item.filename}`);
    bulkCheck.addEventListener("change", () => {
      toggleBulkMediaSelection(item.id, bulkCheck.checked);
    });
    bulkWrap.append(bulkCheck);
    card.append(bulkWrap);

    const openButton = document.createElement("button");
    openButton.type = "button";
    openButton.className = "library-media-open";
    openButton.title = `Open ${item.display_name || item.filename} in Weaver`;
    openButton.setAttribute("aria-label", `Open ${item.display_name || item.filename} in Weaver`);
    openButton.addEventListener("click", (event) => {
      if (state.bulk.active || event.shiftKey) {
        event.preventDefault();
        toggleBulkMediaSelection(item.id);
        return;
      }
      if (state.pageView === "library") openLibraryItemInReview(item.id);
      else navigateToMediaInReview(item.id, { filterTagId: contextTagId });
    });

    const hasVidThumb = item.media_type === "video" && item.has_thumbnail && item.thumbnail_url;
    const preview = document.createElement("span");
    preview.className = `library-media-preview ${item.media_type}${hasVidThumb ? " has-video-thumb" : ""}`;
    if (item.media_type === "image") {
      const image = document.createElement("img");
      image.src = `/media/${item.id}`;
      image.alt = "";
      image.loading = "lazy";
      image.decoding = "async";
      image.addEventListener("error", () => {
        image.remove();
        preview.classList.add("unsupported-preview");
        preview.textContent = "▧";
      }, { once: true });
      preview.append(image);
    } else {
      const sbFrames = Array.isArray(item.storyboard_frames) ? item.storyboard_frames : [];
      if (hasVidThumb || sbFrames.length > 0) {
        const primaryUrl = hasVidThumb ? item.thumbnail_url : sbFrames[Math.floor(sbFrames.length / 2)].url;
        const thumbImg = document.createElement("img");
        thumbImg.src = primaryUrl;
        thumbImg.alt = "";
        thumbImg.loading = "lazy";
        thumbImg.decoding = "async";
        preview.append(thumbImg);
        if (item.thumbnail_is_manual) {
          const manBadge = document.createElement("span");
          manBadge.className = "library-thumb-manual-badge";
          manBadge.textContent = `📌 ${formatTimecode(item.thumbnail_frame_sec || 0)}`;
          preview.append(manBadge);
        }
        if (typeof attachHoverThumbnailScrub === "function") {
          attachHoverThumbnailScrub(preview, thumbImg, item, { showOverlay: true });
        }
      }
      const playIcon = document.createElement("span");
      playIcon.className = "library-video-icon";
      playIcon.textContent = "▶";
      const videoLabel = document.createElement("span");
      videoLabel.className = "library-video-label";
      videoLabel.textContent = "VIDEO";
      preview.append(playIcon, videoLabel);
    }

    const details = document.createElement("span");
    details.className = "library-card-details";
    const name = document.createElement("span");
    name.className = "library-card-name";
    name.textContent = item.display_name || item.filename;
    const metadata = document.createElement("span");
    metadata.className = "library-card-meta";
    const trueOrig = item.original_filename || item.filename;
    const originalName = (item.display_name || item.filename) !== trueOrig
      ? `Original: ${trueOrig} · ` : "";
    metadata.textContent = `${originalName}${item.extension} · ${humanBytes(item.size_bytes)}`;
    details.append(name, metadata);
    openButton.append(preview, details);
    card.append(openButton);

    // Contextual Quick-Link Strip for Favorite, Reactions, Video Thumbnail, Recycle & Tags (F-14, F-13, F-07)
    const contextStrip = document.createElement("div");
    contextStrip.className = "card-context-strip";

    const stagePlayChip = document.createElement("button");
    stagePlayChip.type = "button";
    stagePlayChip.className = "card-stage-play-chip";
    stagePlayChip.textContent = item.media_type === "video" ? "▶ Stage" : "⤢ Stage";
    stagePlayChip.title = `Open & play “${item.display_name || item.filename}” on the Weaver Main Stage`;
    stagePlayChip.addEventListener("click", () =>
      openMediaOnMainStage(item.id, { filterTagId: contextTagId, autoplay: true }),
    );
    contextStrip.append(stagePlayChip);

    const quickTagsChip = document.createElement("button");
    quickTagsChip.type = "button";
    quickTagsChip.className = "card-quick-tag-chip";
    const tCnt = Array.isArray(item.tags) ? item.tags.length : 0;
    quickTagsChip.textContent = tCnt > 0 ? `🏷 ${tCnt}` : "🏷 Tags";
    quickTagsChip.title = "Open Quick Player & Add/Remove Tags Popup Modal";
    quickTagsChip.addEventListener("click", () => {
      const siblingList = state.pageView === "library" ? state.library.items : [item];
      openQuickMediaTagModal(item, {
        list: siblingList,
        source: state.pageView === "collections" ? "collections" : "library",
      });
    });
    contextStrip.append(quickTagsChip);

    const favChip = document.createElement("button");
    favChip.type = "button";
    favChip.className = `card-fav-btn${item.is_favorite ? " is-favorited" : ""}`;
    favChip.textContent = item.is_favorite ? "★ Fav" : "☆ Fav";
    favChip.title = item.is_favorite ? "Remove from Favorites" : "Mark as Favorite";
    favChip.addEventListener("click", () => toggleFavorite(item.id, !item.is_favorite));
    contextStrip.append(favChip);

    if (item.catalog_id && item.catalog_name) {
      const catChip = document.createElement("button");
      catChip.type = "button";
      catChip.className = "card-catalog-chip";
      catChip.textContent = `📚 ${item.catalog_name}`;
      catChip.title = `Scope workspace to catalog “${item.catalog_name}”`;
      catChip.addEventListener("click", () => {
        pushNavCheckpoint(`Before ${item.catalog_name}`);
        setGlobalCatalogScope(String(item.catalog_id));
      });
      contextStrip.append(catChip);
    }

    if (item.has_metadata_details) {
      const dChip = document.createElement("button");
      dChip.type = "button";
      dChip.className = "card-details-chip";
      const dCnt = Number(item.metadata_details_count || 1);
      dChip.textContent = dCnt === 1 && item.notes ? "📝 Notes" : `📝 ${dCnt} details`;
      dChip.title = (typeof buildMediaDetailsTooltipText === "function" && buildMediaDetailsTooltipText(item))
        || "View or edit metadata notes & custom details";
      dChip.addEventListener("click", () => {
        if (typeof openMediaDetailsFromCard === "function") {
          openMediaDetailsFromCard(item.id, { contextTagId });
        } else {
          navigateToMediaInReview(item.id, { filterTagId: contextTagId });
        }
      });
      contextStrip.append(dChip);
    }

    if (Number(item.comment_count) > 0) {
      const cChip = document.createElement("button");
      cChip.type = "button";
      cChip.className = "card-comment-chip";
      cChip.textContent = `💬 ${Number(item.comment_count).toLocaleString()}`;
      cChip.title = `${item.comment_count} comment(s) — click to view or add notes`;
      cChip.addEventListener("click", async () => {
        if (typeof switchReviewInspectorTab === "function") switchReviewInspectorTab("comments");
        await openMediaOnMainStage(item.id, { filterTagId: contextTagId, autoplay: false });
        if (el.commentTextInput) el.commentTextInput.focus();
      });
      contextStrip.append(cChip);
    }

    if (Number(item.heart_count) > 0) {
      const hChip = document.createElement("button");
      hChip.type = "button";
      hChip.className = "card-react-chip is-heart";
      hChip.textContent = `♥ ${Number(item.heart_count).toLocaleString()}`;
      hChip.title = "Filter Library to all media with hearts";
      hChip.addEventListener("click", () => navigateToReactionInLibrary("heart"));
      contextStrip.append(hChip);
    }
    if (Array.isArray(item.reactions)) {
      item.reactions.slice(0, 3).forEach((r) => {
        if (Number(r.count) > 0) {
          const eChip = document.createElement("button");
          eChip.type = "button";
          eChip.className = "card-react-chip";
          eChip.textContent = `${r.emoji} ${Number(r.count).toLocaleString()}`;
          eChip.title = `Filter Library to all media with ${r.emoji}`;
          eChip.addEventListener("click", () => navigateToReactionInLibrary(`emoji:${r.emoji}`));
          contextStrip.append(eChip);
        }
      });
    }
    if (item.media_type === "video") {
      const tChip = document.createElement("button");
      tChip.type = "button";
      tChip.className = "card-thumb-chip";
      tChip.textContent = item.has_thumbnail ? "🖼 Edit thumb" : "🖼 Set thumb";
      tChip.title = "Open video paused in Weaver to view or override its thumbnail frame";
      tChip.addEventListener("click", () =>
        navigateToMediaInReview(item.id, {
          filterTagId: contextTagId,
          seekToThumbSec: item.thumbnail_frame_sec ?? 0,
        }),
      );
      contextStrip.append(tChip);
    }
    const recChip = document.createElement("button");
    recChip.type = "button";
    recChip.className = "card-recycle-btn";
    recChip.textContent = "🗑";
    recChip.title = `Send “${item.display_name || item.filename}” to Trash`;
    recChip.setAttribute("aria-label", `Send ${item.display_name || item.filename} to Trash`);
    recChip.addEventListener("click", () => recycleMediaItem(item.id));
    contextStrip.append(recChip);

    if (contextStrip.childElementCount > 0) {
      card.append(contextStrip);
    }

    if (Array.isArray(item.tags) && item.tags.length > 0) {
      const tagStrip = document.createElement("div");
      tagStrip.className = "card-context-strip";
      item.tags.slice(0, 4).forEach((t) => {
        tagStrip.append(createContextualTagPill(t));
      });
      card.append(tagStrip);
    }

    // Catalog-only Library name edit control
    const nameActions = document.createElement("div");
    nameActions.className = "library-name-actions";
    const editButton = document.createElement("button");
    editButton.type = "button";
    editButton.className = "library-name-edit";
    editButton.textContent = "✎ Edit name";
    editButton.setAttribute("aria-label", `Edit Library name for ${item.filename}`);

    const nameForm = document.createElement("form");
    nameForm.className = "library-name-form";
    nameForm.hidden = true;
    const nameInput = document.createElement("input");
    nameInput.className = "library-name-input";
    nameInput.type = "text";
    nameInput.maxLength = 255;
    nameInput.value = item.display_name || item.filename;
    nameInput.setAttribute("aria-label", `Library name for ${item.filename}`);
    nameInput.title = "This changes the Library label only, not the original file name.";
    const saveButton = document.createElement("button");
    saveButton.className = "library-name-save";
    saveButton.type = "submit";
    saveButton.textContent = "Save";
    const cancelButton = document.createElement("button");
    cancelButton.className = "library-name-cancel";
    cancelButton.type = "button";
    cancelButton.textContent = "×";
    cancelButton.title = "Cancel editing";
    nameForm.append(nameInput, saveButton, cancelButton);

    editButton.addEventListener("click", () => {
      nameForm.hidden = !nameForm.hidden;
      if (!nameForm.hidden) {
        nameInput.value = item.display_name || item.filename;
        nameInput.focus();
        nameInput.select();
      }
    });
    cancelButton.addEventListener("click", () => { nameForm.hidden = true; });
    nameForm.addEventListener("submit", async (event) => {
      event.preventDefault();
      const displayName = nameInput.value.trim();
      if (!displayName) {
        showToast("A Library name cannot be empty.", true);
        nameInput.focus();
        return;
      }
      saveButton.disabled = true;
      try {
        const result = await api(`/api/media/${item.id}/name`, {
          method: "POST", body: { display_name: displayName },
        });
        item.display_name = result.display_name;
        await refreshHistoryButtons();
        if (state.pageView === "library") await loadLibraryMedia(false);
        else if (state.pageView === "collections") await loadCollections();
        showToast(result.changed
          ? "Library name saved. The original file name was not changed."
          : "Library name is unchanged.");
      } catch (error) {
        showToast(error.message, true);
        saveButton.disabled = false;
      }
    });

    nameActions.append(editButton, nameForm);
    card.append(nameActions);
    return card;
  }

  function renderLibraryGrid(items) {
    el.libraryGrid.replaceChildren();
    if (!items.length) {
      const empty = document.createElement("div");
      empty.className = "library-empty panel";
      empty.textContent = state.library.count
        ? "No files on this page. Use the page controls to browse the collection."
        : "No media matches this selection. Try another tag or clear the search.";
      el.libraryGrid.append(empty);
      return;
    }
    items.forEach((item) => {
      el.libraryGrid.append(buildMediaCardElement(item, { contextTagId: state.library.tagId }));
    });
  }

  async function openLibraryItemInReview(mediaId) {
    await navigateToMediaInReview(mediaId, {
      filterTagId: state.library.tagId,
      mediaType: el.libraryTypeFilter.value,
      reaction: el.libraryReactionFilter ? el.libraryReactionFilter.value : "",
      searchQ: el.librarySearchInput.value.trim(),
    });
  }

  // -----------------------------------------------------------------------
  // Directory scan and progress polling
  // -----------------------------------------------------------------------

  async function startScan() {
    const root = el.rootPath.value.trim();
    if (!root) {
      showToast("Enter the path to a directory on this computer.", true);
      el.rootPath.focus();
      return;
    }
    el.scanBtn.disabled = true;
    el.scanStatus.textContent = "Starting scan…";
    try {
      const result = await api("/api/scan", { method: "POST", body: { root } });
      showToast(result.message);
      el.scanProgressWrap.hidden = false;
      pollScanStatus();
      clearInterval(state.scanTimer);
      state.scanTimer = setInterval(pollScanStatus, 650);
    } catch (error) {
      el.scanStatus.textContent = "Scan could not start";
      showToast(error.message, true);
      el.scanBtn.disabled = false;
    }
  }

  async function pollScanStatus() {
    try {
      const scan = await api("/api/scan/status");
      el.scanBtn.disabled = Boolean(scan.running);
      if (el.scanPopoverBtn) el.scanPopoverBtn.classList.toggle("is-running", Boolean(scan.running));
      if (el.scanPopoverBtnLabel) el.scanPopoverBtnLabel.textContent = scan.running ? "Scanning…" : "Scan Folder";
      if (scan.running) {
        el.scanStatus.textContent = "Scanning directory…";
        el.scanProgressWrap.hidden = false;
        const visualProgress = Math.round(Math.min(92, 12 + Math.log10(scan.visited + 1) * 28));
        if (el.scanProgressFill) el.scanProgressFill.setAttribute("width", String(visualProgress));
        el.scanProgressText.textContent = `${scan.visited.toLocaleString()} files checked · ${scan.indexed.toLocaleString()} media files found`;
      } else if (scan.finished_at) {
        clearInterval(state.scanTimer);
        if (el.scanProgressFill) el.scanProgressFill.setAttribute("width", "100");
        el.scanProgressText.textContent = `${scan.visited.toLocaleString()} files checked · ${scan.indexed.toLocaleString()} media files indexed`;
        el.scanStatus.textContent = scan.error ? "Scan finished with an error" : "Scan complete";
        if (scan.error) showToast(`Scan error: ${scan.error}`, true);
        else if (scan.warnings?.length) showToast(`Scan complete with ${scan.warnings.length} warning(s). See the app console for details.`);
        else showToast(`Scan complete: ${scan.indexed.toLocaleString()} media files found.`);
        await Promise.all([refreshStats(), loadTags(), loadExtensions(el.mediaTypeFilter.value)]);
        await loadQueue(null);
        if (state.pageView === "library") await loadLibraryMedia(true);
        // Keep the completed progress visible briefly; it is useful feedback
        // and does not affect persisted scan results.
        el.scanBtn.disabled = false;
      } else {
        el.scanStatus.textContent = "Ready to scan";
        el.scanBtn.disabled = false;
      }
    } catch (error) {
      clearInterval(state.scanTimer);
      el.scanBtn.disabled = false;
      el.scanStatus.textContent = "Could not read scan status";
      showToast(error.message, true);
    }
  }

  // -----------------------------------------------------------------------
  // Keyboard shortcuts
  // -----------------------------------------------------------------------

  function isEditingField(target) {
    return target instanceof HTMLElement && (
      target.isContentEditable || ["INPUT", "TEXTAREA", "SELECT"].includes(target.tagName)
    );
  }

  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape") {
      if (!el.confirmModal.hidden) {
        event.preventDefault();
        closeConfirmModal();
        return;
      }
      if (!el.renameOverrideModal.hidden) {
        event.preventDefault();
        closeRenameOverrideModal();
        return;
      }
      if (!el.fileHistoryModal.hidden) {
        event.preventDefault();
        closeFileHistoryModal();
        return;
      }
      if (el.dbImportModal && !el.dbImportModal.hidden) {
        event.preventDefault();
        closeDbImportModal();
        return;
      }
      if (el.videoCompareModal && !el.videoCompareModal.hidden) {
        event.preventDefault();
        closeVideoCompareModal();
        return;
      }
      if (el.relatedMiniPlayerPopover && !el.relatedMiniPlayerPopover.hidden) {
        event.preventDefault();
        closeRelatedMiniPlayer();
        return;
      }
      if (el.scanFolderPopover && !el.scanFolderPopover.hidden) {
        event.preventDefault();
        closeScanFolderPopover({ restoreFocus: true });
        return;
      }
      if (el.indexerHubPopover && !el.indexerHubPopover.hidden) {
        event.preventDefault();
        closeIndexerHubPopover({ restoreFocus: true });
        return;
      }
      if (el.themePickerPopover && !el.themePickerPopover.hidden && typeof closeThemePickerPopover === "function") {
        event.preventDefault();
        closeThemePickerPopover({ restoreFocus: true });
        return;
      }
      if (!el.emojiPickerPopover.hidden) {
        event.preventDefault();
        closeEmojiPicker();
        el.addEmojiBtn.focus();
        return;
      }
    }
    if (!el.confirmModal.hidden || !el.renameOverrideModal.hidden || !el.fileHistoryModal.hidden || (el.dbImportModal && !el.dbImportModal.hidden)) return;
    if (el.videoCompareModal && !el.videoCompareModal.hidden) {
      if (!isEditingField(event.target) && !event.ctrlKey && !event.metaKey && !event.altKey) {
        if (event.key === " ") {
          event.preventDefault();
          togglePlayPauseBothCompareVideos();
        } else if (event.key === "ArrowLeft") {
          event.preventDefault();
          stepBothCompareVideos(-5);
        } else if (event.key === "ArrowRight") {
          event.preventDefault();
          stepBothCompareVideos(5);
        } else if (event.key.toLowerCase() === "s") {
          event.preventDefault();
          el.vidCmpSwapBtn?.click();
        }
      }
      return;
    }
    const editing = isEditingField(event.target);

    // Keep normal text-editing undo behavior when the user is typing in a
    // search or tag-name field. Elsewhere Ctrl/Cmd+Z and Ctrl/Cmd+Y operate on
    // the app's persisted action history.
    if (event.altKey && event.key === "ArrowLeft" && !editing && state.navStack.length > 0) {
      event.preventDefault();
      popNavCheckpoint();
      return;
    }
    if ((event.ctrlKey || event.metaKey) && !editing) {
      if (event.key.toLowerCase() === "z") {
        event.preventDefault();
        runHistoryAction(event.shiftKey ? "redo" : "undo");
        return;
      }
      if (event.key.toLowerCase() === "y") {
        event.preventDefault();
        runHistoryAction("redo");
        return;
      }
    }
    // Escape clears the unified tag search/create input and restores 1–9 shortcuts.
    if (event.key === "Escape" && event.target === el.tagOmniInput) {
      if (el.tagOmniInput.value) {
        el.tagOmniInput.value = "";
        el.tagMessage.textContent = "";
        renderTagList();
      }
      el.tagOmniInput.blur();
      return;
    }
    if (editing || event.ctrlKey || event.metaKey || event.altKey) return;

    if (event.key === "[" && typeof toggleStudioLeftRail === "function") {
      event.preventDefault();
      toggleStudioLeftRail();
      return;
    }
    if (event.key === "/") {
      event.preventDefault();
      if (state.pageView === "weaver") el.weaverSearchInput.focus();
      else if (state.pageView === "library") el.libraryTagSearch.focus();
      else if (state.pageView === "collections") el.collectionsSearchInput.focus();
      else if (state.pageView === "rename") {
        if (state.renameTab.mode === "pending") el.renameOrigInput.focus();
        else el.renameHistorySearchInput.focus();
      } else if (state.pageView === "tags") el.tagConfigSearch.focus();
      else if (state.pageView === "duplicates") el.dupSearchInput.focus();
      else if (state.pageView === "recycle") el.recycleSearchInput.focus();
      else if (state.pageView === "tracker") el.trkSearchInput.focus();
      else el.tagOmniInput.focus();
      return;
    }
    if (state.pageView !== "assign") return;
    if (event.key === "ArrowLeft") {
      event.preventDefault();
      navigate(-1);
    } else if (event.key === "ArrowRight") {
      event.preventDefault();
      navigate(1);
    } else if (event.key === " " && state.currentVideo) {
      event.preventDefault();
      if (state.currentVideo.paused) state.currentVideo.play().catch(() => {});
      else state.currentVideo.pause();
    } else if (event.key.toLowerCase() === "m") {
      toggleMute();
    } else if (event.key.toLowerCase() === "t" && typeof toggleStageTheaterMode === "function") {
      event.preventDefault();
      toggleStageTheaterMode();
    } else if (event.key.toLowerCase() === "f") {
      toggleFavorite();
    } else if (event.key === "Delete" && state.currentMedia) {
      event.preventDefault();
      recycleMediaItem(state.currentMedia.id, { advanceQueue: true });
    } else if (event.key.toLowerCase() === "h") {
      adjustHeart(event.shiftKey ? "decrement" : "increment");
    } else if (event.key === "[") {
      navigate(-1);
    } else if (event.key === "]") {
      navigate(1);
    } else if (/^[1-9]$/.test(event.key)) {
      // Number shortcuts act on the currently visible (search-filtered) tags.
      const tag = visibleTags()[Number(event.key) - 1];
      if (tag) toggleTag(tag.id);
    }
  });

  // -----------------------------------------------------------------------
