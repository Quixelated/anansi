/* static/js/02_review.js — Review Queue, Media Player, Reactions & Renames (F-23) */
"use strict";

  // Queue and media preview
  // -----------------------------------------------------------------------

  function currentQueueId() {
    return state.currentMedia ? state.currentMedia.id : null;
  }

  function syncQueueModePills() {
    const cur = el.queueFilter ? el.queueFilter.value : "untagged";
    document.querySelectorAll(".queue-mode-pill[data-queue-mode]").forEach((btn) => {
      const active = btn.dataset.queueMode === cur;
      btn.classList.toggle("is-active", active);
      btn.setAttribute("aria-pressed", String(active));
    });
  }

  function syncQueueSortControls() {
    const sBy = state.config.queue_sort_by || "path";
    const sDir = state.config.queue_sort_dir || "asc";
    if (el.queueSortBy) el.queueSortBy.value = sBy;
    if (el.queueSortDirBtn) {
      el.queueSortDirBtn.textContent = sDir === "desc" ? "↓ Desc" : "↑ Asc";
    }
    if (el.queueReshuffleBtn) {
      el.queueReshuffleBtn.hidden = sBy !== "random";
    }
    syncQueueModePills();
  }

  async function setQueueFilterMode(mode) {
    if (el.queueFilter) el.queueFilter.value = mode;
    syncQueueModePills();
    await loadQueue(null);
  }

  async function updateQueueSort(nextSortBy = null, toggleDir = false) {
    if (nextSortBy) state.config.queue_sort_by = nextSortBy;
    if (toggleDir) {
      state.config.queue_sort_dir = state.config.queue_sort_dir === "desc" ? "asc" : "desc";
    }
    syncQueueSortControls();
    await loadQueue(currentQueueId());
    try {
      await saveSettings({
        queue_sort_by: state.config.queue_sort_by,
        queue_sort_dir: state.config.queue_sort_dir,
      });
    } catch (err) {
      showToast(err.message, true);
    }
  }

  async function reshuffleQueue() {
    state.config.queue_shuffle_seed = Math.floor(Math.random() * 900000) + 17;
    await loadQueue(null);
    showToast("Shuffled review queue order");
  }

  async function loadQueue(preserveId = currentQueueId(), focusId = null) {
    syncQueueModePills();
    const parameters = new URLSearchParams({
      filter: el.queueFilter.value,
      q: el.searchInput.value.trim(),
      sort_by: state.config.queue_sort_by || "path",
      sort_dir: state.config.queue_sort_dir || "asc",
      queue_lite: "1",
    });
    if ((state.config.queue_sort_by || "path") === "random") {
      parameters.set("shuffle_seed", String(state.config.queue_shuffle_seed || 1));
    }
    const cid = activeCatalogQueryParam();
    if (cid) parameters.set("catalog_id", cid);
    if (el.tagFilter.value) parameters.set("tag", el.tagFilter.value);
    if (el.mediaTypeFilter.value) parameters.set("media_type", el.mediaTypeFilter.value);
    if (el.extensionFilter.value) parameters.set("extension", el.extensionFilter.value);
    if (el.queueReactionFilter.value) parameters.set("reaction", el.queueReactionFilter.value);
    if (focusId !== null) parameters.set("focus", String(focusId));

    const response = await api(`/api/media?${parameters.toString()}`);
    state.queue = response.items;

    if (state.queue.length === 0) {
      state.queueIndex = -1;
      state.currentMedia = null;
      state.currentVideo = null;
      renderEmptyQueue();
      return;
    }

    const preservedIndex = preserveId === null
      ? -1
      : state.queue.findIndex((item) => item.id === preserveId);
    if (preservedIndex >= 0) {
      state.queueIndex = preservedIndex;
    } else if (preserveId === null) {
      state.queueIndex = 0;
    } else {
      state.queueIndex = Math.min(Math.max(state.queueIndex, 0), state.queue.length - 1);
      if (state.queueIndex < 0) state.queueIndex = 0;
    }
    await loadMedia(state.queue[state.queueIndex].id);
  }

  function updateNavigation() {
    const count = state.queue.length;
    const index = state.queueIndex;
    el.queuePosition.textContent = count && index >= 0
      ? `${(index + 1).toLocaleString()} of ${count.toLocaleString()}`
      : "No files loaded";
    setButtonDisabled(el.previousBtn, index <= 0 || state.loadingMedia);
    // Keep Next clickable on the final item when "Rename File" is checked and a
    // tagged file still needs its rename applied!
    // US-17.2: Only unrenamed files (`never_renamed`) auto-rename on Next;
    // already-renamed files are strictly protected from automatic re-renaming!
    const canRenameFinalOnNext = Boolean(
      state.config.rename_on_next &&
      index === count - 1 &&
      state.currentMedia?.rename_plan?.has_tags &&
      state.currentMedia?.rename_plan?.never_renamed &&
      !state.currentMedia?.rename_plan?.already_matches,
    );
    setButtonDisabled(
      el.nextBtn,
      index < 0 || state.loadingMedia || (index >= count - 1 && !canRenameFinalOnNext),
    );
    setFooter(count ? `${count.toLocaleString()} files in this queue` : "No media loaded");
  }

  function renderEmptyQueue() {
    state.loadingMedia = false;
    state.currentMedia = null;
    state.currentVideo = null;
    el.mediaStage.replaceChildren();
    closeEmojiPicker();
    const empty = document.createElement("div");
    empty.className = "empty-state";
    const icon = document.createElement("div");
    icon.className = "empty-icon empty-icon-logo";
    const logoImg = document.createElement("img");
    logoImg.src = "/logo.svg";
    logoImg.alt = "";
    logoImg.className = "empty-logo";
    logoImg.width = 58;
    logoImg.height = 58;
    icon.append(logoImg);
    const heading = document.createElement("h2");
    const message = document.createElement("p");
    const isUntaggedMode = el.queueFilter.value === "untagged";
    const hasCatalogFiles = Number(state.stats.total || 0) > 0;
    const noExtraFilters = !el.tagFilter.value && !el.mediaTypeFilter.value && !el.extensionFilter.value && !el.queueReactionFilter.value && !el.searchInput.value.trim();

    if (isUntaggedMode && hasCatalogFiles && noExtraFilters) {
      heading.textContent = "All files in your library are tagged!";
      message.textContent = `Every active file (${Number(state.stats.total).toLocaleString()} total) already has at least one tag.`;
      const showAllBtn = document.createElement("button");
      showAllBtn.type = "button";
      showAllBtn.className = "button button-primary empty-action-btn";
      showAllBtn.textContent = "Show all media";
      showAllBtn.addEventListener("click", () => {
        el.queueFilter.value = "all";
        loadQueue(null);
      });
      empty.append(icon, heading, message, showAllBtn);
    } else {
      heading.textContent = "No files in this queue";
      message.textContent = "Try another queue filter, clear the search, or scan a directory containing images and videos.";
      empty.append(icon, heading, message);
    }
    el.mediaStage.append(empty);
    el.playerToolbar.hidden = true;
    el.videoThumbBar.hidden = true;
    if (el.videoStoryboardStrip) el.videoStoryboardStrip.hidden = true;
    el.heartControls.hidden = true;
    el.mediaCaption.hidden = true;
    el.mediaRenameBar.hidden = true;
    if (el.mediaDetailsPanel) el.mediaDetailsPanel.hidden = true;
    if (el.stageFaceInspectorBar) el.stageFaceInspectorBar.hidden = true;
    if (typeof syncStageTopMetaBar === "function") syncStageTopMetaBar(null);
    if (typeof renderQueueUpNextStrip === "function") renderQueueUpNextStrip();
    if (typeof syncReviewInspectorBadges === "function") syncReviewInspectorBadges(null);
    renderTagList();
    if (typeof renderWeaverRelationshipsPanel === "function") renderWeaverRelationshipsPanel(null);
    if (typeof closeRelatedMiniPlayer === "function") closeRelatedMiniPlayer();
    if (typeof loadRelatedMediaPreview === "function") loadRelatedMediaPreview();
    updateNavigation();
  }

  async function loadMedia(mediaId) {
    state.loadingMedia = true;
    updateNavigation();
    el.mediaStage.replaceChildren();
    const loading = document.createElement("div");
    loading.className = "media-loading";
    loading.textContent = "Loading media…";
    el.mediaStage.append(loading);

    try {
      const media = await api(`/api/media/${mediaId}`);
      state.currentMedia = media;
      state.currentVideo = null;
      el.mediaStage.replaceChildren();

      // Reactions (hearts + custom emojis) are supported on both videos and images (F-01, F-02).
      el.heartControls.hidden = false;
      closeEmojiPicker();
      renderFavoriteButton(media);
      renderHeartCount(media);
      renderCustomReactions(media);

      if (media.media_type === "video") {
        const video = document.createElement("video");
        video.controls = true;
        video.autoplay = true;
        video.playsInline = true;
        video.preload = "metadata";
        video.muted = Boolean(state.config.muted);
        video.volume = 1;
        video.playbackRate = Number(state.config.playback_rate || 1);
        video.src = `/media/${media.id}`;
        video.setAttribute("aria-label", `Video: ${media.filename}`);
        state.currentVideo = video;
        el.mediaStage.append(video);
        el.playerToolbar.hidden = false;
        el.videoThumbBar.hidden = false;
        renderVideoThumbBar(media);
        syncPlayerButtons();
        if (typeof bindMainStageVideoEnhancements === "function") bindMainStageVideoEnhancements(media, video);
        if (typeof reportMainVideoProbeIfNeeded === "function") reportMainVideoProbeIfNeeded(media, video);

        // If navigated here via a Thumbnail quick-link (US-7.1) or Play-on-Main-Stage
        // timestamp jump (US-64.3), seek to the requested frame on metadata load!
        const seekTarget = state.pendingVideoSeekSec;
        const shouldPlayAfterSeek = Boolean(state.pendingSeekShouldPlay || state.pendingStageAutoplay);
        state.pendingVideoSeekSec = null;
        state.pendingSeekShouldPlay = false;
        state.pendingStageAutoplay = false;
        if (seekTarget !== null && Number.isFinite(seekTarget)) {
          video.autoplay = shouldPlayAfterSeek;
          video.addEventListener("loadedmetadata", () => {
            const clamped = Number.isFinite(video.duration)
              ? Math.min(Math.max(0, seekTarget), Math.max(0, video.duration - 0.05))
              : Math.max(0, seekTarget);
            video.currentTime = clamped;
            if (shouldPlayAfterSeek) {
              video.play().catch(() => {});
            } else {
              video.pause();
            }
          }, { once: true });
        }

        // Native controls are included for timeline scrubbing and volume. This
        // listener catches mute changes made through those native controls and
        // persists them for every subsequent video.
        video.addEventListener("volumechange", () => {
          const mutedNow = Boolean(video.muted);
          if (state.config.muted !== mutedNow) {
            state.config.muted = mutedNow;
            saveSettings({ muted: mutedNow }).catch((error) => showToast(error.message, true));
            syncPlayerButtons();
          }
        });
        video.addEventListener("error", () => {
          if (typeof renderMainStageCodecFallback === "function") {
            renderMainStageCodecFallback(media);
          }
        }, { once: true });

        // Muted autoplay is normally permitted by browsers. When the saved
        // preference is unmuted, a browser may require a click before playback.
        if (video.autoplay) {
          const playAttempt = video.play();
          if (playAttempt && typeof playAttempt.catch === "function") {
            playAttempt.catch(() => {
              setFooter("Press Play in the video controls to start playback");
            });
          }
        }
      } else {
        el.videoThumbBar.hidden = true;
        const image = document.createElement("img");
        image.src = `/media/${media.id}`;
        image.alt = media.filename;
        image.addEventListener("error", () => {
          const warning = document.createElement("p");
          warning.className = "media-loading";
          warning.textContent = "This image format may not be supported by the browser.";
          el.mediaStage.append(warning);
        }, { once: true });
        el.mediaStage.append(image);
        el.playerToolbar.hidden = true;
      }

      if (typeof syncStageTopMetaBar === "function") syncStageTopMetaBar(media);
      renderMediaCaptionAndRenameBar(media);
      if (typeof renderMediaDetailsPanel === "function") renderMediaDetailsPanel(media);
      if (typeof syncStageFacesOnMediaLoad === "function") syncStageFacesOnMediaLoad(media);
      if (typeof renderMediaCommentsPanel === "function") renderMediaCommentsPanel(media);
      if (typeof renderQueueUpNextStrip === "function") renderQueueUpNextStrip();
      if (typeof syncReviewInspectorBadges === "function") syncReviewInspectorBadges(media);
      state.relatedMedia.previewTagId = null;
      if (typeof closeRelatedMiniPlayer === "function") closeRelatedMiniPlayer();
      renderTagList();
      if (typeof renderWeaverRelationshipsPanel === "function") renderWeaverRelationshipsPanel(media);
      if (typeof loadRelatedMediaPreview === "function") loadRelatedMediaPreview();
      recordMediaReviewedEvent(media.id);
      updateNavigation();
      if (typeof syncNowPlayingStagePill === "function") syncNowPlayingStagePill();
      setFooter(`${media.media_type === "video" ? "Video" : "Image"} · ${humanBytes(media.size_bytes)}`);
    } catch (error) {
      showToast(error.message, true);
      renderEmptyQueue();
    } finally {
      state.loadingMedia = false;
      updateNavigation();
    }
  }

  // -----------------------------------------------------------------------
  // Confirmation Modal, Heart Reactions (F-01), and Custom Emoji Reactions (F-02)
  // -----------------------------------------------------------------------

  function openConfirmModal({ title, description, confirmLabel = "Reset to 0", onConfirm, triggerEl = null }) {
    state.confirmAction = onConfirm;
    state.confirmReturnFocus = triggerEl instanceof HTMLElement ? triggerEl : document.activeElement;
    el.confirmModalTitle.textContent = title;
    el.confirmModalDesc.textContent = description;
    el.confirmAcceptBtn.textContent = confirmLabel;
    el.confirmModal.hidden = false;
    el.confirmAcceptBtn.focus();
  }

  function closeConfirmModal() {
    if (el.confirmModal.hidden) return;
    el.confirmModal.hidden = true;
    state.confirmAction = null;
    if (state.confirmReturnFocus && typeof state.confirmReturnFocus.focus === "function") {
      state.confirmReturnFocus.focus();
    }
    state.confirmReturnFocus = null;
  }

  async function acceptConfirmModal() {
    const callback = state.confirmAction;
    closeConfirmModal();
    if (typeof callback === "function") {
      await callback();
    }
  }

  function syncQueueItemReactions(mediaId, patch) {
    const qItem = state.queue.find((item) => item.id === mediaId);
    if (qItem) Object.assign(qItem, patch);
  }

  function renderHeartCount(media = state.currentMedia) {
    if (!media) {
      el.heartCount.textContent = "0";
      setButtonDisabled(el.heartDecBtn, true);
      setButtonDisabled(el.heartResetBtn, true);
      return;
    }
    const count = Math.max(0, Number(media.heart_count) || 0);
    el.heartCount.textContent = count.toLocaleString();
    const noun = count === 1 ? "heart" : "hearts";
    el.heartBtn.setAttribute(
      "aria-label",
      `Add one heart to this ${media.media_type}. Current count: ${count.toLocaleString()} ${noun}.`,
    );
    setButtonDisabled(el.heartDecBtn, count <= 0);
    setButtonDisabled(el.heartResetBtn, count <= 0);
  }

  async function adjustHeart(action = "increment") {
    // Hearts work uniformly on both videos and images (F-01: US-1.1 & US-1.2).
    const media = state.currentMedia;
    if (!media) return;
    const mediaId = media.id;
    const currentCount = Math.max(0, Number(media.heart_count) || 0);
    if ((action === "decrement" || action === "reset") && currentCount <= 0) return;

    // Optimistic UI update while serializing network writes per media item.
    if (action === "increment") media.heart_count = currentCount + 1;
    else if (action === "decrement") media.heart_count = Math.max(0, currentCount - 1);
    else media.heart_count = 0;
    renderHeartCount(media);

    let queue = state.heartQueues.get(mediaId);
    if (!queue) {
      queue = { actions: [], running: false };
      state.heartQueues.set(mediaId, queue);
    }
    if (action === "reset") {
      // A confirmed reset supersedes any queued increments/decrements.
      queue.actions = ["reset"];
    } else {
      queue.actions.push(action);
    }
    if (queue.running) return;

    queue.running = true;
    try {
      while (queue.actions.length > 0) {
        const nextAction = queue.actions.shift();
        try {
          const result = await api(`/api/media/${mediaId}/heart`, {
            method: "POST",
            body: { action: nextAction },
          });
          // Recompute optimistic tail on top of authoritative server count.
          let projected = Number(result.heart_count) || 0;
          for (const pendingAct of queue.actions) {
            if (pendingAct === "increment") projected += 1;
            else if (pendingAct === "decrement") projected = Math.max(0, projected - 1);
            else if (pendingAct === "reset") projected = 0;
          }
          syncQueueItemReactions(mediaId, { heart_count: projected });
          if (state.currentMedia?.id === mediaId) {
            state.currentMedia.heart_count = projected;
            renderHeartCount(state.currentMedia);
          }
        } catch (error) {
          showToast(`Could not update heart count: ${error.message}`, true);
        }
      }
      if (state.pageView === "library") await loadLibraryMedia(false);
    } finally {
      queue.running = false;
      if (queue.actions.length === 0) state.heartQueues.delete(mediaId);
    }
  }

  function requestHeartReset() {
    const media = state.currentMedia;
    if (!media) return;
    const count = Math.max(0, Number(media.heart_count) || 0);
    if (count <= 0) return;
    const label = media.display_name || media.filename;
    openConfirmModal({
      title: "Reset heart count?",
      description: `Reset all ${count.toLocaleString()} ${count === 1 ? "heart" : "hearts"} on “${label}” back to 0?`,
      confirmLabel: "Reset hearts",
      triggerEl: el.heartResetBtn,
      onConfirm: async () => {
        await adjustHeart("reset");
        showToast("Heart count reset to 0");
      },
    });
  }

  function populateReactionFilterSelects(heartMediaCount = 0) {
    [el.queueReactionFilter, el.libraryReactionFilter].forEach((sel) => {
      if (!sel) return;
      const prev = sel.value;
      sel.replaceChildren();
      const allOpt = document.createElement("option");
      allOpt.value = "";
      allOpt.textContent = "All reactions";
      sel.append(allOpt);

      const heartOpt = document.createElement("option");
      heartOpt.value = "heart";
      heartOpt.textContent = heartMediaCount > 0 ? `♥ Has hearts (${heartMediaCount})` : "♥ Has hearts";
      sel.append(heartOpt);

      state.usedEmojis.forEach((entry) => {
        const opt = document.createElement("option");
        opt.value = `emoji:${entry.emoji}`;
        opt.textContent = `${entry.emoji} (${entry.media_count})`;
        sel.append(opt);
      });
      if ([...sel.options].some((o) => o.value === prev)) {
        sel.value = prev;
      }
    });
  }

  async function loadUsedEmojis() {
    const summary = await api("/api/reactions");
    state.usedEmojis = Array.isArray(summary.emojis) ? summary.emojis : [];
    populateReactionFilterSelects(Number(summary.heart_media_count || 0));
    if (!el.emojiPickerPopover.hidden) renderEmojiPickerGrids();
  }

  function renderCustomReactions(media = state.currentMedia) {
    el.customReactionList.replaceChildren();
    if (!media || !Array.isArray(media.reactions) || media.reactions.length === 0) {
      return;
    }

    media.reactions.forEach((entry) => {
      const count = Math.max(0, Number(entry.count) || 0);
      if (count <= 0) return;
      const emoji = String(entry.emoji);

      const pill = document.createElement("div");
      pill.className = "reaction-pill";
      pill.setAttribute("role", "group");
      pill.setAttribute("aria-label", `${emoji} reaction (${count.toLocaleString()})`);

      const incBtn = document.createElement("button");
      incBtn.type = "button";
      incBtn.className = "reaction-main-btn";
      incBtn.title = `Add one ${emoji} reaction`;
      incBtn.setAttribute("aria-label", `Add one ${emoji} reaction. Current count: ${count.toLocaleString()}`);
      const glyph = document.createElement("span");
      glyph.className = "reaction-emoji-glyph";
      glyph.textContent = emoji;
      const num = document.createElement("strong");
      num.className = "reaction-count-num";
      num.textContent = count.toLocaleString();
      incBtn.append(glyph, num);
      incBtn.addEventListener("click", () => adjustCustomReaction(emoji, "increment"));

      const decBtn = document.createElement("button");
      decBtn.type = "button";
      decBtn.className = "reaction-step-btn";
      decBtn.textContent = "−";
      decBtn.title = `Remove one ${emoji} reaction`;
      decBtn.setAttribute("aria-label", `Remove one ${emoji} reaction`);
      decBtn.addEventListener("click", () => adjustCustomReaction(emoji, "decrement"));

      const resetBtn = document.createElement("button");
      resetBtn.type = "button";
      resetBtn.className = "reaction-reset-btn";
      resetBtn.textContent = "↺";
      resetBtn.title = `Reset ${emoji} count to 0 (with confirmation)`;
      resetBtn.setAttribute("aria-label", `Reset ${emoji} reaction count`);
      resetBtn.addEventListener("click", () => requestCustomReactionReset(emoji, count, resetBtn));

      const browseBtn = document.createElement("button");
      browseBtn.type = "button";
      browseBtn.className = "reaction-filter-btn";
      browseBtn.textContent = "⌕";
      browseBtn.title = `View all files with ${emoji} reaction in Library`;
      browseBtn.setAttribute("aria-label", `Browse files with ${emoji} reaction`);
      browseBtn.addEventListener("click", () => navigateToReactionInLibrary(`emoji:${emoji}`));

      pill.append(incBtn, decBtn, resetBtn, browseBtn);
      el.customReactionList.append(pill);
    });
  }

  async function adjustCustomReaction(emoji, action = "increment") {
    const media = state.currentMedia;
    if (!media) {
      showToast("Load a media file before adding reactions.", true);
      return;
    }
    const token = String(emoji || "").trim();
    if (!token) return;

    const mediaId = media.id;
    try {
      const result = await api(`/api/media/${mediaId}/reactions`, {
        method: "POST",
        body: { emoji: token, action },
      });
      syncQueueItemReactions(mediaId, { reactions: result.reactions });
      if (state.currentMedia?.id === mediaId) {
        state.currentMedia.reactions = result.reactions;
        renderCustomReactions(state.currentMedia);
      }
      await loadUsedEmojis();
      if (state.pageView === "library") await loadLibraryMedia(false);
    } catch (error) {
      showToast(error.message, true);
    }
  }

  function requestCustomReactionReset(emoji, count, triggerBtn) {
    const media = state.currentMedia;
    if (!media) return;
    const label = media.display_name || media.filename;
    openConfirmModal({
      title: `Reset ${emoji} reactions?`,
      description: `Reset all ${count.toLocaleString()} ${emoji} ${count === 1 ? "reaction" : "reactions"} on “${label}” back to 0?`,
      confirmLabel: `Reset ${emoji}`,
      triggerEl: triggerBtn,
      onConfirm: async () => {
        await adjustCustomReaction(emoji, "reset");
        showToast(`Reset ${emoji} count to 0`);
      },
    });
  }

  function renderEmojiPickerGrids() {
    const query = el.emojiSearchInput.value.trim().toLocaleLowerCase();

    // 1. "Used in Library" quick section
    el.usedEmojiGrid.replaceChildren();
    const usedMatches = state.usedEmojis.filter(
      (entry) => !query || entry.emoji.includes(query),
    );
    if (usedMatches.length > 0) {
      el.usedEmojiSection.hidden = false;
      usedMatches.slice(0, 16).forEach((entry) => {
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = "emoji-choice-btn";
        btn.textContent = entry.emoji;
        btn.title = `Add ${entry.emoji} (used ${entry.total_count.toLocaleString()}× in library)`;
        btn.addEventListener("click", async () => {
          closeEmojiPicker();
          await adjustCustomReaction(entry.emoji, "increment");
        });
        el.usedEmojiGrid.append(btn);
      });
    } else {
      el.usedEmojiSection.hidden = true;
    }

    // 2. Curated searchable offline Unicode palette
    el.emojiCatalogGrid.replaceChildren();
    const paletteMatches = EMOJI_CATALOG.filter(
      (item) => !query || item.keywords.includes(query) || item.emoji.includes(query),
    );
    el.emojiCatalogTitle.textContent = query
      ? `MATCHING EMOJIS (${paletteMatches.length})`
      : "EMOJI PALETTE";

    paletteMatches.forEach((item) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "emoji-choice-btn";
      btn.textContent = item.emoji;
      btn.title = `React with ${item.emoji}`;
      btn.addEventListener("click", async () => {
        closeEmojiPicker();
        await adjustCustomReaction(item.emoji, "increment");
      });
      el.emojiCatalogGrid.append(btn);
    });
  }

  function openEmojiPicker() {
    if (!state.currentMedia) {
      showToast("Load a media file before adding reactions.", true);
      return;
    }
    el.emojiSearchInput.value = "";
    el.customEmojiInput.value = "";
    renderEmojiPickerGrids();
    el.emojiPickerPopover.hidden = false;
    el.addEmojiBtn.setAttribute("aria-expanded", "true");
    el.emojiSearchInput.focus();
  }

  function closeEmojiPicker() {
    if (!el.emojiPickerPopover || el.emojiPickerPopover.hidden) return;
    el.emojiPickerPopover.hidden = true;
    el.addEmojiBtn.setAttribute("aria-expanded", "false");
  }

  function toggleEmojiPicker() {
    if (el.emojiPickerPopover.hidden) openEmojiPicker();
    else closeEmojiPicker();
  }

  function renderMediaCaptionAndRenameBar(media = state.currentMedia) {
    if (!media) {
      el.mediaCaption.hidden = true;
      el.mediaRenameBar.hidden = true;
      if (el.mediaCommentsPanel) el.mediaCommentsPanel.hidden = true;
      return;
    }
    el.mediaCaption.hidden = false;
    el.mediaFilename.textContent = media.display_name || media.filename;
    const origName = media.original_filename || media.filename;
    if (origName !== media.filename || (media.display_name && media.display_name !== media.filename)) {
      el.mediaOriginalName.hidden = false;
      const parts = [];
      if (media.display_name && media.display_name !== media.filename) {
        parts.push(`Current file: ${media.filename}`);
      }
      if (origName !== media.filename) {
        parts.push(`Original file: ${origName}`);
      }
      el.mediaOriginalName.textContent = parts.join(" · ");
    } else {
      el.mediaOriginalName.hidden = true;
      el.mediaOriginalName.textContent = "";
    }
    el.mediaPath.textContent = media.path;
    el.mediaPath.title = media.path;

    // Contextual quick view/edit links for every applied tag on the current file (US-7.1).
    if (el.mediaAppliedTagLinks) {
      el.mediaAppliedTagLinks.replaceChildren();
      const applied = Array.isArray(media.tags) ? media.tags : [];
      el.mediaAppliedTagLinks.hidden = applied.length === 0;
      applied.forEach((t) => {
        el.mediaAppliedTagLinks.append(createContextualTagPill(t));
      });
    }
    const typeLabel = media.media_type === "video" ? "VIDEO" : "IMAGE";
    const catPart = media.catalog_name ? ` · 📚 ${media.catalog_name}` : "";
    const folderPart = media.parent_folder ? ` · 📁 ${media.parent_folder}` : "";
    el.mediaFacts.textContent = `${typeLabel} · ${humanBytes(media.size_bytes)} · ${humanDate(media.mtime_ns / 1_000_000)}${folderPart}${catPart}`;

    // Populate live Tag-Prefixed Rename Preview bar (US-4.1, US-4.3, US-4.4)
    const plan = media.rename_plan;
    el.mediaRenameBar.hidden = false;
    if (!plan) {
      el.mediaProposedFilename.textContent = media.filename;
      el.mediaRenameStatusPill.className = "rename-status-pill";
      el.mediaRenameStatusPill.textContent = "Ready";
      setButtonDisabled(el.renameNowBtn, true);
      return;
    }

    el.mediaProposedFilename.textContent = plan.proposed_filename;
    el.mediaProposedFilename.title = plan.proposed_filename;

    if (el.mediaMoveDestHint) {
      if (plan.needs_location_move && plan.target_directory) {
        el.mediaMoveDestHint.hidden = false;
        el.mediaMoveDestHint.textContent = `→ Move to ${plan.target_directory}`;
        el.mediaMoveDestHint.title = `Will move file to ${plan.target_directory}`;
      } else {
        el.mediaMoveDestHint.hidden = true;
        el.mediaMoveDestHint.textContent = "";
      }
    }

    // US-17.2 & US-17.3: Distinguish never-renamed files (eligible for Rename Now / Next)
    // from already-renamed files (protected from accidental re-rename; show Force Re-Rename!).
    el.forceRenameBtn.hidden = true;
    if (!plan.has_tags) {
      el.mediaRenameStatusPill.className = "rename-status-pill";
      el.mediaRenameStatusPill.textContent = "Add tags to generate prefix";
      setButtonDisabled(el.renameNowBtn, true);
    } else if (plan.is_already_renamed) {
      setButtonDisabled(el.renameNowBtn, true);
      if (plan.already_matches) {
        el.mediaRenameStatusPill.className = "rename-status-pill is-synced";
        el.mediaRenameStatusPill.textContent = "🔒 Renamed & synced (protected)";
      } else {
        el.mediaRenameStatusPill.className = plan.validation && !plan.validation.valid
          ? "rename-status-pill is-invalid"
          : "rename-status-pill is-pending";
        el.mediaRenameStatusPill.textContent = "🔒 Already renamed (tags/folder changed)";
        el.forceRenameBtn.hidden = false;
      }
    } else if (plan.already_matches) {
      el.mediaRenameStatusPill.className = "rename-status-pill is-synced";
      el.mediaRenameStatusPill.textContent = "✓ Matches tags";
      setButtonDisabled(el.renameNowBtn, true);
    } else if (plan.validation && !plan.validation.valid) {
      el.mediaRenameStatusPill.className = "rename-status-pill is-invalid";
      el.mediaRenameStatusPill.textContent = "⚠ Rule violation (override needed)";
      setButtonDisabled(el.renameNowBtn, false);
    } else {
      el.mediaRenameStatusPill.className = "rename-status-pill is-pending";
      el.mediaRenameStatusPill.textContent = plan.needs_location_move ? "Pending rename + move" : "Pending rename";
      setButtonDisabled(el.renameNowBtn, false);
    }

    const histCount = Number(plan.rename_count || 0);
    el.fileRenameHistoryBtn.textContent = histCount > 0 ? `↺ History (${histCount})` : "↺ History";
    if (typeof syncReviewInspectorBadges === "function") syncReviewInspectorBadges(media);
    updateNavigation();
  }

  function applyRenameResultToClientState(result) {
    if (!result || !result.media_id) return;
    const mid = result.media_id;
    const qItem = state.queue.find((it) => it.id === mid);
    if (qItem) {
      qItem.filename = result.new_filename;
      if (result.display_name) qItem.display_name = result.display_name;
      if (result.path) qItem.path = result.path;
      qItem.is_renamed = result.new_filename !== (result.original_filename || result.new_filename);
    }
    if (state.currentMedia && state.currentMedia.id === mid) {
      state.currentMedia.filename = result.new_filename;
      if (result.display_name) state.currentMedia.display_name = result.display_name;
      if (result.path) state.currentMedia.path = result.path;
      if (result.original_filename) state.currentMedia.original_filename = result.original_filename;
      if (result.rename_plan) state.currentMedia.rename_plan = result.rename_plan;
      renderMediaCaptionAndRenameBar(state.currentMedia);
    }
  }

  async function renameCurrentMedia({
    manualFilename = null,
    source = "tag_auto",
    force = false,
    advanceOnSuccess = false,
  } = {}) {
    const media = state.currentMedia;
    if (!media) return false;
    try {
      const body = { source, force: Boolean(force) };
      if (manualFilename !== null) body.manual_filename = manualFilename;
      const result = await api(`/api/media/${media.id}/rename`, { method: "POST", body });
      applyRenameResultToClientState(result);
      await refreshStats();
      if (result.changed) {
        const moveSuffix = result.moved ? " · moved" : "";
        const metaSuffix = result.metadata_write?.written ? ` · ${result.metadata_write.method}` : "";
        showToast(`Renamed to “${result.new_filename}”${moveSuffix}${metaSuffix}`);
      }
      if (advanceOnSuccess) {
        await advanceQueueIndex(1);
      }
      return true;
    } catch (error) {
      if (error.payload && error.payload.code === "INVALID_FILENAME") {
        openRenameOverrideModal({
          mediaId: media.id,
          currentFilename: error.payload.current_filename || media.filename,
          originalFilename: error.payload.original_filename || media.original_filename || media.filename,
          autoFilename: error.payload.candidate_filename || media.rename_plan?.proposed_filename || media.filename,
          proposedOverride: error.payload.proposed_override || media.filename,
          errors: error.payload.errors || [error.message],
          advanceAfterSave: advanceOnSuccess,
        });
      } else if (error.payload && error.payload.code === "ALREADY_RENAMED") {
        showToast("Already renamed — click ⚡ Force Re-Rename to update from new tag hierarchies.", true);
      } else {
        showToast(error.message, true);
      }
      return false;
    }
  }

  async function advanceQueueIndex(delta) {
    const nextIndex = state.queueIndex + delta;
    if (nextIndex < 0 || nextIndex >= state.queue.length) return;
    state.queueIndex = nextIndex;
    await loadMedia(state.queue[nextIndex].id);
  }

  async function navigate(delta, { triggerNextRename = false } = {}) {
    if (state.loadingMedia) return;
    // US-4.2.2 & US-17.2: When "Rename File" is checked and the user clicks Next,
    // rename ONLY never-renamed tagged files; already-renamed files are protected
    // from automatic re-renaming and advance directly!
    if (
      delta > 0 &&
      triggerNextRename &&
      state.config.rename_on_next &&
      state.currentMedia &&
      state.currentMedia.rename_plan?.has_tags &&
      state.currentMedia.rename_plan?.never_renamed &&
      !state.currentMedia.rename_plan?.already_matches
    ) {
      const hasNextFile = state.queueIndex + delta < state.queue.length;
      await renameCurrentMedia({
        source: "next_button",
        force: false,
        advanceOnSuccess: hasNextFile,
      });
      return;
    }
    await advanceQueueIndex(delta);
  }

  // -----------------------------------------------------------------------
  // Manual Filename Override Modal (US-4.1.4) & File History/Revert Modal (US-4.4)
  // -----------------------------------------------------------------------

  function openRenameOverrideModal({
    mediaId,
    currentFilename,
    originalFilename,
    autoFilename,
    proposedOverride = "",
    errors = [],
    advanceAfterSave = false,
    onSaved = null,
  }) {
    state.overrideContext = {
      mediaId,
      proposedOverride: proposedOverride || autoFilename || currentFilename,
      advanceAfterSave,
      onSaved,
    };

    const hasErrors = Array.isArray(errors) && errors.length > 0;
    el.renameOverrideEyebrow.textContent = hasErrors ? "FILESYSTEM RULE VIOLATION" : "MANUAL OVERRIDE";
    el.renameOverrideTitle.textContent = hasErrors
      ? "Filename Needs Manual Override"
      : "Manual Filename Override";
    el.renameOverrideDesc.textContent = hasErrors
      ? "The generated filename violates filesystem rules or collides with an existing file. Review or edit the proposed safe filename below."
      : "Customize the target filename on disk. Keep the media file extension at the end.";

    if (hasErrors) {
      el.renameValidationErrors.hidden = false;
      el.renameValidationErrors.textContent = errors.join(" ");
    } else {
      el.renameValidationErrors.hidden = true;
      el.renameValidationErrors.textContent = "";
    }

    el.overrideOrigName.textContent = originalFilename || currentFilename;
    el.overrideCurrName.textContent = currentFilename;
    el.overrideAutoName.textContent = autoFilename || currentFilename;

    const initialInput = hasErrors
      ? (proposedOverride || autoFilename || currentFilename)
      : (autoFilename || currentFilename);
    el.renameOverrideInput.value = initialInput;

    const showSafeBtn = Boolean(proposedOverride && proposedOverride !== autoFilename);
    el.useProposedSafeNameBtn.hidden = !showSafeBtn;
    el.renameOverrideSubmitBtn.textContent = advanceAfterSave
      ? "Save Override & Next →"
      : "Apply Rename";

    el.renameOverrideModal.hidden = false;
    el.renameOverrideInput.focus();
    el.renameOverrideInput.select();
  }

  function closeRenameOverrideModal() {
    if (el.renameOverrideModal.hidden) return;
    el.renameOverrideModal.hidden = true;
    state.overrideContext = null;
  }

  async function submitRenameOverrideForm(event) {
    event.preventDefault();
    const ctx = state.overrideContext;
    if (!ctx) return;
    const candidate = el.renameOverrideInput.value.trim();
    if (!candidate) {
      el.renameOverrideInput.focus();
      return;
    }

    try {
      const result = await api(`/api/media/${ctx.mediaId}/rename`, {
        method: "POST",
        body: { manual_filename: candidate, source: "manual_override" },
      });
      closeRenameOverrideModal();
      applyRenameResultToClientState(result);
      await refreshStats();
      showToast(result.changed ? `Renamed to “${result.new_filename}”` : "Filename unchanged");
      if (typeof ctx.onSaved === "function") {
        await ctx.onSaved(result);
      }
      if (ctx.advanceAfterSave) {
        await advanceQueueIndex(1);
      }
    } catch (error) {
      if (error.payload && error.payload.code === "INVALID_FILENAME") {
        el.renameValidationErrors.hidden = false;
        el.renameValidationErrors.textContent = (error.payload.errors || [error.message]).join(" ");
        if (error.payload.proposed_override) {
          ctx.proposedOverride = error.payload.proposed_override;
          el.useProposedSafeNameBtn.hidden = false;
        }
      } else {
        showToast(error.message, true);
      }
    }
  }

  async function openFileHistoryModal(mediaId) {
    state.historyMediaId = mediaId;
    try {
      const data = await api(`/api/media/${mediaId}/renames`);
      el.histOrigFilename.textContent = data.original_filename;
      if (el.histOrigPath) el.histOrigPath.textContent = data.original_path || data.path || "—";
      el.histCurrFilename.textContent = data.current_filename;
      setButtonDisabled(
        el.revertToOriginalBtn,
        data.missing || data.current_filename === data.original_filename,
      );

      el.fileHistoryEntries.replaceChildren();
      if (!data.history || data.history.length === 0) {
        const empty = document.createElement("div");
        empty.className = "tag-list-empty";
        empty.textContent = "This file has not been renamed yet.";
        el.fileHistoryEntries.append(empty);
      } else {
        data.history.forEach((entry) => {
          const card = document.createElement("div");
          card.className = "history-entry-card";

          const main = document.createElement("div");
          main.className = "history-entry-main";
          const trans = document.createElement("div");
          trans.className = "history-transition";
          const oldSpan = document.createElement("span");
          oldSpan.textContent = entry.old_filename;
          const arrow = document.createElement("span");
          arrow.className = "history-arrow";
          arrow.textContent = "→";
          const newSpan = document.createElement("strong");
          newSpan.textContent = entry.new_filename;
          trans.append(oldSpan, arrow, newSpan);

          const meta = document.createElement("div");
          meta.className = "history-meta";
          meta.textContent = `${entry.created_at} · source: ${entry.rename_source}`;
          main.append(trans, meta);

          const revBtn = document.createElement("button");
          revBtn.type = "button";
          revBtn.className = "mini-button";
          revBtn.textContent = "↺ Revert";
          revBtn.title = `Revert filename back to “${entry.old_filename}”`;
          revBtn.disabled = Boolean(data.missing || entry.old_filename === data.current_filename);
          revBtn.addEventListener("click", () => revertMediaFilename(mediaId, { history_id: entry.id }));

          card.append(main, revBtn);
          el.fileHistoryEntries.append(card);
        });
      }

      el.fileHistoryModal.hidden = false;
    } catch (error) {
      showToast(error.message, true);
    }
  }

  function closeFileHistoryModal() {
    if (el.fileHistoryModal.hidden) return;
    el.fileHistoryModal.hidden = true;
    state.historyMediaId = null;
  }

  async function revertMediaFilename(mediaId, { to_original = false, history_id = null } = {}) {
    try {
      const body = {};
      if (to_original) body.to_original = true;
      if (history_id !== null) body.history_id = history_id;
      const result = await api(`/api/media/${mediaId}/revert-rename`, {
        method: "POST",
        body,
      });
      applyRenameResultToClientState(result);
      await refreshStats();
      if (!el.fileHistoryModal.hidden && state.historyMediaId === mediaId) {
        await openFileHistoryModal(mediaId);
      }
      if (state.pageView === "rename") {
        if (state.renameTab.mode === "pending") await loadPendingRenames();
        else await loadGlobalRenameHistory();
      }
      if (state.pageView === "library") await loadLibraryMedia(false);
      showToast(result.changed ? `Reverted filename to “${result.new_filename}”` : "Filename already matches target");
    } catch (error) {
      if (error.payload && error.payload.code === "INVALID_FILENAME") {
        closeFileHistoryModal();
        openRenameOverrideModal({
          mediaId,
          currentFilename: error.payload.current_filename || "",
          originalFilename: error.payload.original_filename || "",
          autoFilename: error.payload.candidate_filename || "",
          proposedOverride: error.payload.proposed_override || "",
          errors: error.payload.errors || [error.message],
          onSaved: async () => {
            if (state.pageView === "rename") {
              if (state.renameTab.mode === "pending") await loadPendingRenames();
              else await loadGlobalRenameHistory();
            }
          },
        });
      } else {
        showToast(error.message, true);
      }
    }
  }

  // -----------------------------------------------------------------------
  // Dedicated Rename Tab: Pending Queue, Filters, Batch Rename & Global History (US-4.5)
  // -----------------------------------------------------------------------

  async function loadRenameExtensions(mediaType = "") {
    if (!el.renameExtFilter) return;
    const previous = el.renameExtFilter.value;
    const query = mediaType ? `?media_type=${encodeURIComponent(mediaType)}` : "";
    const response = await api(`/api/extensions${query}`);
    el.renameExtFilter.replaceChildren();
    const all = document.createElement("option");
    all.value = "";
    all.textContent = "All extensions";
    el.renameExtFilter.append(all);
    response.extensions.forEach((entry) => {
      const opt = document.createElement("option");
      opt.value = entry.extension;
      opt.textContent = `${entry.extension} (${entry.media_count.toLocaleString()})`;
      el.renameExtFilter.append(opt);
    });
    if ([...el.renameExtFilter.options].some((o) => o.value === previous)) {
      el.renameExtFilter.value = previous;
    }
  }

  function currentRenameFilterParams() {
    return {
      scope: el.renameScopeSelect.value || "unrenamed",
      tag: el.renameTagFilter.value || "",
      media_type: el.renameTypeFilter.value || "",
      extension: el.renameExtFilter.value || "",
      orig_op: el.renameOrigOpSelect.value || "contains",
      orig_q: el.renameOrigInput.value.trim(),
    };
  }

  function switchRenameSubmode(mode) {
    state.renameTab.mode = mode;
    const showingPending = mode === "pending";
    el.renamePendingSection.hidden = !showingPending;
    el.renameHistorySection.hidden = showingPending;
    el.renameModePendingBtn.className = `button ${showingPending ? "button-primary" : "button-subtle"}`;
    el.renameModeHistoryBtn.className = `button ${!showingPending ? "button-primary" : "button-subtle"}`;
    el.renameModePendingBtn.setAttribute("aria-selected", String(showingPending));
    el.renameModeHistoryBtn.setAttribute("aria-selected", String(!showingPending));
    if (showingPending) loadPendingRenames().catch((err) => showToast(err.message, true));
    else loadGlobalRenameHistory().catch((err) => showToast(err.message, true));
  }

  function isForceRenameScope() {
    const scope = el.renameScopeSelect ? el.renameScopeSelect.value : "unrenamed";
    return scope === "force_out_of_sync" || scope === "out_of_sync" || scope === "all_renamed";
  }

  function syncRenameMoveControls() {
    if (!el.renameMoveEnabledCheck) return;
    const enabled = Boolean(state.config.rename_move_enabled);
    const dest = String(state.config.rename_move_dir || "");
    el.renameMoveEnabledCheck.checked = enabled;
    el.renameMoveDirInput.value = dest;
    if (enabled && dest) {
      el.renameMoveStatusText.textContent = `Active move destination: ${dest}`;
      el.renameMoveStatusText.classList.add("is-active");
    } else if (enabled && !dest) {
      el.renameMoveStatusText.textContent = "Enter & save a local destination folder path to enable moving";
      el.renameMoveStatusText.classList.remove("is-active");
    } else {
      el.renameMoveStatusText.textContent = "In-place: files stay in their current folder";
      el.renameMoveStatusText.classList.remove("is-active");
    }
  }

  async function saveRenameMovePreferences({ enabled = el.renameMoveEnabledCheck.checked, dirText = el.renameMoveDirInput.value.trim() } = {}) {
    try {
      const res = await api("/api/settings", {
        method: "POST",
        body: { rename_move_enabled: Boolean(enabled), rename_move_dir: dirText },
      });
      state.config.rename_move_enabled = Boolean(res.rename_move_enabled);
      state.config.rename_move_dir = String(res.rename_move_dir || "");
      syncRenameMoveControls();
      if (state.currentMedia) await loadMedia(state.currentMedia.id);
      if (state.pageView === "rename" && state.renameTab.mode === "pending") {
        await loadPendingRenames();
      }
      showToast(
        state.config.rename_move_enabled && state.config.rename_move_dir
          ? `Move-on-rename active → ${state.config.rename_move_dir}`
          : "Move-on-rename disabled (renaming in current folder)",
      );
    } catch (error) {
      syncRenameMoveControls();
      showToast(error.message, true);
    }
  }

  function syncRenameSelectionBar() {
    const items = state.renameTab.items;
    const validIds = new Set(items.map((it) => it.id));
    for (const id of [...state.renameTab.selectedIds]) {
      if (!validIds.has(id)) state.renameTab.selectedIds.delete(id);
    }
    const selCount = state.renameTab.selectedIds.size;
    const forceMode = isForceRenameScope();
    el.renameSelectionStatus.textContent = `${selCount.toLocaleString()} of ${items.length.toLocaleString()} selected`;
    el.renameSelectAllCheck.checked = items.length > 0 && selCount === items.length;
    el.renameSelectAllCheck.indeterminate = selCount > 0 && selCount < items.length;
    el.renameSelectedBtn.textContent = forceMode ? "⚡ Force Re-Rename Selected" : "⇄ Rename Selected";
    el.renameAllPendingBtn.replaceChildren();
    const labelPrefix = document.createTextNode(
      forceMode ? "⚡ Force Re-Rename All Filtered (" : "⇄ Rename All Filtered (",
    );
    el.renameAllBtnCount.textContent = items.length.toLocaleString();
    const labelSuffix = document.createTextNode(")");
    el.renameAllPendingBtn.append(labelPrefix, el.renameAllBtnCount, labelSuffix);
    setButtonDisabled(el.renameSelectedBtn, selCount === 0);
    setButtonDisabled(el.renameAllPendingBtn, items.length === 0);
    el.renamePendingCountLabel.textContent = items.length.toLocaleString();
  }

  async function loadPendingRenames() {
    const filters = currentRenameFilterParams();
    const params = new URLSearchParams();
    Object.entries(filters).forEach(([k, v]) => {
      if (v) params.set(k, v);
    });
    const response = await api(`/api/renames/pending?${params.toString()}`);
    state.renameTab.items = response.items || [];
    renderPendingRenamesList();
    syncRenameSelectionBar();
  }

  function renderPendingRenamesList() {
    el.renamePendingList.replaceChildren();
    const items = state.renameTab.items;
    if (items.length === 0) {
      const empty = document.createElement("div");
      empty.className = "tag-list-empty";
      empty.textContent = "No matching tagged files are pending rename. Apply tags in Weaver or adjust the filters above.";
      el.renamePendingList.append(empty);
      return;
    }

    items.forEach((item) => {
      const plan = item.rename_plan;
      const isInvalid = Boolean(plan.validation && !plan.validation.valid);
      const row = document.createElement("div");
      row.className = `rename-item-row${isInvalid ? " has-error" : ""}`;

      // 1. Checkbox
      const check = document.createElement("input");
      check.type = "checkbox";
      check.className = "rename-row-check";
      check.checked = state.renameTab.selectedIds.has(item.id);
      check.setAttribute("aria-label", `Select ${item.original_filename}`);
      check.addEventListener("change", () => {
        if (check.checked) state.renameTab.selectedIds.add(item.id);
        else state.renameTab.selectedIds.delete(item.id);
        syncRenameSelectionBar();
      });

      // 2. Source info (type, immutable original filename, current filename, applied tags)
      const srcCol = document.createElement("div");
      srcCol.className = "rename-source-col";
      const fileLine = document.createElement("div");
      fileLine.className = "rename-file-line";
      const typeBadge = document.createElement("span");
      typeBadge.className = "rename-type-badge";
      typeBadge.textContent = item.media_type === "video" ? "VIDEO" : "IMAGE";
      const origTitle = document.createElement("span");
      origTitle.className = "rename-orig-title";
      origTitle.textContent = item.original_filename;
      origTitle.title = `Original filename: ${item.original_filename}`;
      fileLine.append(typeBadge, origTitle);
      srcCol.append(fileLine);

      if (item.filename !== item.original_filename) {
        const currSub = document.createElement("div");
        currSub.className = "rename-curr-sub";
        currSub.textContent = `Current on disk: ${item.filename}`;
        srcCol.append(currSub);
      }

      if (item.has_thumbnail && item.thumbnail_url) {
        const thumbBtn = document.createElement("button");
        thumbBtn.type = "button";
        thumbBtn.className = "rename-thumb-btn";
        thumbBtn.title = "View or override video thumbnail in Weaver";
        const tImg = document.createElement("img");
        tImg.src = item.thumbnail_url;
        tImg.alt = "";
        thumbBtn.append(tImg);
        if (typeof attachHoverThumbnailScrub === "function") attachHoverThumbnailScrub(thumbBtn, tImg, item, { showOverlay: false });
        thumbBtn.addEventListener("click", () =>
          navigateToMediaInReview(item.id, { seekToThumbSec: item.thumbnail_frame_sec ?? 0 }),
        );
        fileLine.prepend(thumbBtn);
      }

      const chips = document.createElement("div");
      chips.className = "rename-tag-chips";
      (item.tags || []).forEach((t) => {
        chips.append(createContextualTagPill(t));
      });
      srcCol.append(chips);

      // 3. Target proposed filename + validation status + inline manual override
      const targetCol = document.createElement("div");
      targetCol.className = "rename-target-col";
      const propBox = document.createElement("div");
      propBox.className = "rename-proposed-box";
      const codeEl = document.createElement("code");
      codeEl.className = "rename-preview-code";
      const activeOverride = state.renameTab.inlineOverrides.get(item.id);
      codeEl.textContent = activeOverride || plan.proposed_filename;
      codeEl.title = activeOverride || plan.proposed_filename;

      const statusPill = document.createElement("span");
      if (activeOverride) {
        statusPill.className = "rename-status-pill is-pending";
        statusPill.textContent = "✎ Manual override set";
      } else if (isInvalid) {
        statusPill.className = "rename-status-pill is-invalid";
        statusPill.textContent = "⚠ Rule violation";
      } else if (plan.already_matches) {
        statusPill.className = "rename-status-pill is-synced";
        statusPill.textContent = "✓ Matches";
      } else {
        statusPill.className = "rename-status-pill is-pending";
        statusPill.textContent = "Ready";
      }
      propBox.append(codeEl, statusPill);
      targetCol.append(propBox);

      if (isInvalid && !activeOverride) {
        const errDiv = document.createElement("div");
        errDiv.className = "rename-row-error";
        errDiv.textContent = `${plan.validation.errors.join(" ")} Proposed safe override: “${plan.validation.proposed_override}”`;
        targetCol.append(errDiv);
      }

      const inlineWrap = document.createElement("div");
      inlineWrap.className = "rename-inline-override-wrap";
      inlineWrap.hidden = !activeOverride;
      const inlineInput = document.createElement("input");
      inlineInput.type = "text";
      inlineInput.className = "rename-inline-override-input";
      inlineInput.maxLength = 255;
      inlineInput.value = activeOverride || plan.validation?.proposed_override || plan.proposed_filename;
      inlineInput.placeholder = "Enter manual override filename…";
      const applyOvBtn = document.createElement("button");
      applyOvBtn.type = "button";
      applyOvBtn.className = "mini-button";
      applyOvBtn.textContent = "Set";
      const clearOvBtn = document.createElement("button");
      clearOvBtn.type = "button";
      clearOvBtn.className = "mini-button";
      clearOvBtn.textContent = "×";
      clearOvBtn.title = "Clear manual override";

      applyOvBtn.addEventListener("click", () => {
        const val = inlineInput.value.trim();
        if (val) {
          state.renameTab.inlineOverrides.set(item.id, val);
          state.renameTab.selectedIds.add(item.id);
        } else {
          state.renameTab.inlineOverrides.delete(item.id);
        }
        renderPendingRenamesList();
        syncRenameSelectionBar();
      });
      clearOvBtn.addEventListener("click", () => {
        state.renameTab.inlineOverrides.delete(item.id);
        inlineWrap.hidden = true;
        renderPendingRenamesList();
      });
      inlineWrap.append(inlineInput, applyOvBtn, clearOvBtn);
      targetCol.append(inlineWrap);

      // 4. Row quick actions
      const actions = document.createElement("div");
      actions.className = "rename-row-actions";

      if (isInvalid && !activeOverride && plan.validation?.proposed_override) {
        const acceptSafeBtn = document.createElement("button");
        acceptSafeBtn.type = "button";
        acceptSafeBtn.className = "mini-button";
        acceptSafeBtn.textContent = "✓ Use Safe Name";
        acceptSafeBtn.addEventListener("click", () => {
          state.renameTab.inlineOverrides.set(item.id, plan.validation.proposed_override);
          state.renameTab.selectedIds.add(item.id);
          renderPendingRenamesList();
          syncRenameSelectionBar();
        });
        actions.append(acceptSafeBtn);
      }

      const overrideToggleBtn = document.createElement("button");
      overrideToggleBtn.type = "button";
      overrideToggleBtn.className = "mini-button";
      overrideToggleBtn.textContent = "✎ Override";
      overrideToggleBtn.addEventListener("click", () => {
        inlineWrap.hidden = !inlineWrap.hidden;
        if (!inlineWrap.hidden) {
          inlineInput.focus();
          inlineInput.select();
        }
      });

      const rowNeedsForce = Boolean(plan.is_already_renamed && !activeOverride);
      const singleRenameBtn = document.createElement("button");
      singleRenameBtn.type = "button";
      singleRenameBtn.className = `mini-button${rowNeedsForce ? " force-rename-btn" : ""}`;
      singleRenameBtn.textContent = rowNeedsForce ? "⚡ Force Re-Rename" : "⇄ Rename";
      singleRenameBtn.disabled = Boolean(plan.already_matches && !activeOverride);
      singleRenameBtn.addEventListener("click", async () => {
        try {
          const res = await api(`/api/media/${item.id}/rename`, {
            method: "POST",
            body: {
              manual_filename: activeOverride || null,
              force: rowNeedsForce,
              source: activeOverride ? "manual_override" : (rowNeedsForce ? "force_hierarchy" : "batch"),
            },
          });
          state.renameTab.inlineOverrides.delete(item.id);
          state.renameTab.selectedIds.delete(item.id);
          applyRenameResultToClientState(res);
          await Promise.all([refreshStats(), loadPendingRenames()]);
          showToast(`Renamed to “${res.new_filename}”`);
        } catch (error) {
          if (error.payload && error.payload.code === "INVALID_FILENAME") {
            openRenameOverrideModal({
              mediaId: item.id,
              currentFilename: item.filename,
              originalFilename: item.original_filename,
              autoFilename: error.payload.candidate_filename || plan.proposed_filename,
              proposedOverride: error.payload.proposed_override,
              errors: error.payload.errors,
              onSaved: async () => {
                state.renameTab.inlineOverrides.delete(item.id);
                state.renameTab.selectedIds.delete(item.id);
                await loadPendingRenames();
              },
            });
          } else {
            showToast(error.message, true);
          }
        }
      });

      const tagModalBtn = document.createElement("button");
      tagModalBtn.type = "button";
      tagModalBtn.className = "mini-button";
      tagModalBtn.textContent = "🏷 Tags";
      tagModalBtn.title = "Open Quick Player & Add/Remove Tags Popup Modal";
      tagModalBtn.addEventListener("click", () =>
        openQuickMediaTagModal(item, { list: state.renameTab.items, source: "rename" }),
      );

      const openBtn = document.createElement("button");
      openBtn.type = "button";
      openBtn.className = "mini-button";
      openBtn.textContent = "▶ Stage";
      openBtn.title = "Open & play on the Weaver Main Stage";
      openBtn.addEventListener("click", () => openMediaOnMainStage(item.id, { autoplay: true }));

      actions.append(overrideToggleBtn, singleRenameBtn, tagModalBtn, openBtn);
      row.append(check, srcCol, targetCol, actions);
      el.renamePendingList.append(row);
    });
  }

  async function executeBatchRename(renameAll = false) {
    const overridesObj = {};
    for (const [mid, ov] of state.renameTab.inlineOverrides.entries()) {
      overridesObj[String(mid)] = ov;
    }
    const forceMode = isForceRenameScope();
    const payload = renameAll
      ? { rename_all: true, force: forceMode, filters: currentRenameFilterParams(), overrides: overridesObj }
      : { rename_all: false, force: forceMode, media_ids: [...state.renameTab.selectedIds], overrides: overridesObj };

    setButtonDisabled(el.renameSelectedBtn, true);
    setButtonDisabled(el.renameAllPendingBtn, true);
    try {
      const res = await api("/api/renames/batch", { method: "POST", body: payload });
      (res.succeeded || []).forEach((item) => {
        state.renameTab.selectedIds.delete(item.media_id);
        state.renameTab.inlineOverrides.delete(item.media_id);
        applyRenameResultToClientState(item);
      });
      await Promise.all([refreshStats(), loadPendingRenames()]);
      if (res.failed_count > 0) {
        const firstFail = res.failed[0];
        showToast(
          `Renamed ${res.renamed_count} file(s); ${res.failed_count} needed manual override.`,
          true,
        );
        if (firstFail && firstFail.code === "INVALID_FILENAME") {
          openRenameOverrideModal({
            mediaId: firstFail.media_id,
            currentFilename: firstFail.current_filename || "",
            originalFilename: firstFail.original_filename || "",
            autoFilename: firstFail.candidate_filename || "",
            proposedOverride: firstFail.proposed_override || "",
            errors: firstFail.errors || [firstFail.error],
            onSaved: async () => loadPendingRenames(),
          });
        }
      } else {
        showToast(`Renamed ${res.renamed_count.toLocaleString()} ${res.renamed_count === 1 ? "file" : "files"}`);
      }
    } catch (error) {
      showToast(error.message, true);
      syncRenameSelectionBar();
    }
  }

  async function loadGlobalRenameHistory() {
    const q = el.renameHistorySearchInput.value.trim();
    const query = q ? `?q=${encodeURIComponent(q)}` : "";
    const response = await api(`/api/renames/history${query}`);
    el.renameGlobalHistoryList.replaceChildren();
    const history = response.history || [];
    if (history.length === 0) {
      const empty = document.createElement("div");
      empty.className = "tag-list-empty";
      empty.textContent = q
        ? "No rename history entries match your search."
        : "No file renames have been recorded yet.";
      el.renameGlobalHistoryList.append(empty);
      return;
    }

    history.forEach((entry) => {
      const card = document.createElement("div");
      card.className = "history-entry-card";

      const main = document.createElement("div");
      main.className = "history-entry-main";
      const trans = document.createElement("div");
      trans.className = "history-transition";
      const oldSpan = document.createElement("span");
      oldSpan.textContent = entry.old_filename;
      const arrow = document.createElement("span");
      arrow.className = "history-arrow";
      arrow.textContent = "→";
      const newSpan = document.createElement("strong");
      newSpan.textContent = entry.new_filename;
      trans.append(oldSpan, arrow, newSpan);

      const meta = document.createElement("div");
      meta.className = "history-meta";
      meta.textContent = `${entry.created_at} · source: ${entry.rename_source} · Original: ${entry.original_filename} · Current: ${entry.current_filename}`;
      main.append(trans, meta);

      const actions = document.createElement("div");
      actions.className = "rename-row-actions";

      const revStepBtn = document.createElement("button");
      revStepBtn.type = "button";
      revStepBtn.className = "mini-button";
      revStepBtn.textContent = "↺ Revert to Old";
      revStepBtn.disabled = Boolean(entry.missing || entry.current_filename === entry.old_filename);
      revStepBtn.addEventListener("click", () =>
        revertMediaFilename(entry.media_id, { history_id: entry.id }),
      );

      const revOrigBtn = document.createElement("button");
      revOrigBtn.type = "button";
      revOrigBtn.className = "mini-button";
      revOrigBtn.textContent = "↺ Original";
      revOrigBtn.title = `Revert to immutable original filename “${entry.original_filename}”`;
      revOrigBtn.disabled = Boolean(entry.missing || entry.current_filename === entry.original_filename);
      revOrigBtn.addEventListener("click", () =>
        revertMediaFilename(entry.media_id, { to_original: true }),
      );

      const openBtn = document.createElement("button");
      openBtn.type = "button";
      openBtn.className = "mini-button";
      openBtn.textContent = "▶ Stage";
      openBtn.disabled = Boolean(entry.missing);
      openBtn.addEventListener("click", () => openMediaOnMainStage(entry.media_id, { autoplay: true }));

      actions.append(revStepBtn, revOrigBtn, openBtn);
      card.append(main, actions);
      el.renameGlobalHistoryList.append(card);
    });
  }

  // -----------------------------------------------------------------------
