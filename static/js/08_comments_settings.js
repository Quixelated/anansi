/* static/js/08_comments_settings.js — Media Comments (F-32), Settings Tab (F-29) & Batch Thumbnails (F-30) */
"use strict";

function syncCommentUsernameControls() {
  if (el.commentUsernameInput && !el.commentUsernameInput.dataset.userEdited) {
    el.commentUsernameInput.value = state.users.active || state.config.active_username || "Quix";
  }
  if (el.commentUserDatalist) {
    el.commentUserDatalist.replaceChildren();
    (state.users.list || []).forEach((u) => {
      const opt = document.createElement("option");
      opt.value = u.username;
      el.commentUserDatalist.append(opt);
    });
  }
}

function updateCommentPinTimestampLabel() {
  if (!el.commentPinTimeWrap || !el.commentPinTimeLabel) return;
  if (!state.currentMedia || state.currentMedia.media_type !== "video" || !state.currentVideo) {
    el.commentPinTimeWrap.hidden = true;
    return;
  }
  el.commentPinTimeWrap.hidden = false;
  const sec = Number(state.currentVideo.currentTime) || 0;
  el.commentPinTimeLabel.textContent = `Pin to ${formatTimecode(sec)}`;
}

function renderMediaCommentsPanel(media = state.currentMedia) {
  if (!el.mediaCommentsPanel) return;
  if (!media) {
    el.mediaCommentsPanel.hidden = true;
    return;
  }
  el.mediaCommentsPanel.hidden = false;
  syncCommentUsernameControls();
  updateCommentPinTimestampLabel();

  const comments = Array.isArray(media.comments) ? media.comments : [];
  el.mediaCommentsCountBadge.textContent = String(comments.length);
  if (typeof syncReviewInspectorBadges === "function") syncReviewInspectorBadges(media);
  el.mediaCommentsList.replaceChildren();

  if (comments.length === 0) {
    const emp = document.createElement("div");
    emp.className = "tag-list-empty";
    emp.textContent = "No comments on this file yet. Add a note above with your username.";
    el.mediaCommentsList.append(emp);
    return;
  }

  comments.forEach((cmt) => {
    const card = document.createElement("div");
    card.className = "media-comment-card";

    const head = document.createElement("div");
    head.className = "media-comment-head";

    const meta = document.createElement("div");
    meta.className = "media-comment-meta";
    const author = document.createElement("span");
    author.className = "media-comment-author";
    author.textContent = `@${cmt.username}`;
    const time = document.createElement("span");
    time.className = "media-path";
    time.textContent = cmt.created_at;
    meta.append(author, time);

    if (cmt.video_time_sec !== null && cmt.video_time_sec !== undefined && media.media_type === "video") {
      const tsBtn = document.createElement("button");
      tsBtn.type = "button";
      tsBtn.className = "comment-timecode-chip";
      tsBtn.textContent = `⏱ ${formatTimecode(cmt.video_time_sec)}`;
      tsBtn.title = "Jump video player to this timestamp";
      tsBtn.addEventListener("click", () => {
        if (state.currentVideo) {
          state.currentVideo.currentTime = Number(cmt.video_time_sec) || 0;
        }
      });
      meta.append(tsBtn);
    }

    const actions = document.createElement("div");
    actions.className = "rename-row-actions";
    const editBtn = document.createElement("button");
    editBtn.type = "button";
    editBtn.className = "mini-button";
    editBtn.textContent = "Edit";
    editBtn.addEventListener("click", () => {
      renderInlineCommentEditor(card, cmt);
    });

    const delBtn = document.createElement("button");
    delBtn.type = "button";
    delBtn.className = "mini-button";
    delBtn.textContent = "×";
    delBtn.title = "Delete comment";
    delBtn.addEventListener("click", async () => {
      try {
        const res = await api(`/api/comments/${cmt.id}/delete`, { method: "POST", body: {} });
        if (state.currentMedia && state.currentMedia.id === media.id) {
          state.currentMedia.comments = res.comments || [];
          renderMediaCommentsPanel(state.currentMedia);
        }
        showToast("Comment deleted");
      } catch (err) {
        showToast(err.message, true);
      }
    });
    actions.append(editBtn, delBtn);
    head.append(meta, actions);

    const body = document.createElement("div");
    body.className = "media-comment-body";
    body.textContent = cmt.comment_text;

    card.append(head, body);
    el.mediaCommentsList.append(card);
  });
}

function renderInlineCommentEditor(cardEl, cmt) {
  const form = document.createElement("form");
  form.className = "media-comment-form";
  const inp = document.createElement("input");
  inp.type = "text";
  inp.maxLength = 2000;
  inp.value = cmt.comment_text;
  inp.required = true;
  const saveBtn = document.createElement("button");
  saveBtn.type = "submit";
  saveBtn.className = "button button-primary";
  saveBtn.textContent = "Save";
  const cancelBtn = document.createElement("button");
  cancelBtn.type = "button";
  cancelBtn.className = "button button-subtle";
  cancelBtn.textContent = "Cancel";
  cancelBtn.addEventListener("click", () => renderMediaCommentsPanel(state.currentMedia));

  form.append(inp, saveBtn, cancelBtn);
  form.addEventListener("submit", async (ev) => {
    ev.preventDefault();
    try {
      const res = await api(`/api/comments/${cmt.id}/update`, {
        method: "POST",
        body: { comment_text: inp.value.trim(), username: cmt.username },
      });
      if (state.currentMedia) {
        state.currentMedia.comments = res.comments || [];
        renderMediaCommentsPanel(state.currentMedia);
      }
      showToast("Comment updated");
    } catch (err) {
      showToast(err.message, true);
    }
  });
  cardEl.replaceChildren(form);
  inp.focus();
}

async function submitNewMediaComment(ev) {
  ev.preventDefault();
  if (!state.currentMedia) return;
  const text = el.commentTextInput.value.trim();
  if (!text) return;
  const author = el.commentUsernameInput.value.trim() || state.users.active || "Quix";
  let videoTimeSec = null;
  if (
    state.currentMedia.media_type === "video" &&
    state.currentVideo &&
    el.commentPinTimeCheck &&
    el.commentPinTimeCheck.checked
  ) {
    videoTimeSec = Number(state.currentVideo.currentTime) || 0;
  }

  try {
    const res = await api(`/api/media/${state.currentMedia.id}/comments`, {
      method: "POST",
      body: {
        username: author,
        comment_text: text,
        video_time_sec: videoTimeSec,
      },
    });
    state.currentMedia.comments = res.comments || [];
    el.commentTextInput.value = "";
    delete el.commentUsernameInput.dataset.userEdited;
    await loadUsersList();
    renderMediaCommentsPanel(state.currentMedia);
    showToast(`Comment posted as ${res.comment.username}`);
  } catch (err) {
    showToast(err.message, true);
  }
}

function syncSettingsViewControls() {
  const cfg = state.config || {};
  if (!el.setDefaultMuteCheck) return;
  el.setDefaultMuteCheck.checked = Boolean(cfg.muted);
  el.setAutoAdvanceCheck.checked = Boolean(cfg.auto_advance);
  el.setRenameOnNextCheck.checked = Boolean(cfg.rename_on_next);
  el.setPlaybackRateSelect.value = String(Number(cfg.playback_rate || 1));
  el.setDefaultQueueFilterSelect.value = cfg.default_queue_filter || "untagged";
  el.setQueueSortBySelect.value = cfg.queue_sort_by || "path";
  el.setQueueSortDirSelect.value = cfg.queue_sort_dir || "asc";

  el.setRenameMoveEnabledCheck.checked = Boolean(cfg.rename_move_enabled);
  el.setRenameMoveDirInput.value = cfg.rename_move_dir || "";
  el.setMetadataWriteModeSelect.value = cfg.metadata_write_mode || "off";
  el.setMetadataPreserveMtimeCheck.checked = cfg.metadata_preserve_mtime !== false;
  const tools = cfg.local_metadata_tools || {};
  el.setLocalToolsBadge.textContent = `Local CLI tools: ffmpeg=${tools.ffmpeg ? "detected" : "not found"} · exiftool=${tools.exiftool ? "detected" : "not found"}`;

  el.setTagSortBySelect.value = cfg.tag_sort_by || "name";
  el.setTagSortDirSelect.value = cfg.tag_sort_dir || "asc";
  el.setLibraryPageSizeSelect.value = String(Number(cfg.library_page_size || 80));

  const tW = Number(cfg.thumbnail_width_px) || 400;
  const tQ = Number(cfg.thumbnail_quality) || 86;
  const sMode = cfg.thumbnail_sampling_mode || "auto";
  const sInt = Number(cfg.thumbnail_interval_sec) || 30;
  const sCnt = Number(cfg.thumbnail_fixed_count) || 8;
  el.setThumbWidthInput.value = String(tW);
  el.setThumbQualityRange.value = String(tQ);
  el.setThumbQualityValue.textContent = `${tQ}%`;
  if (el.setThumbSamplingModeSelect) el.setThumbSamplingModeSelect.value = sMode;
  if (el.setThumbIntervalSecInput) {
    el.setThumbIntervalSecInput.value = String(sInt);
    el.setThumbIntervalSecInput.disabled = sMode !== "interval_sec";
  }
  if (el.setThumbFixedCountInput) {
    el.setThumbFixedCountInput.value = String(sCnt);
    el.setThumbFixedCountInput.disabled = sMode !== "fixed_count";
  }
  if (el.setThumbScrubSecInput) {
    el.setThumbScrubSecInput.value = ((Number(cfg.thumbnail_scrub_interval_ms) || 1500) / 1000).toFixed(1);
  }
  updateThumbnailSamplingSummaryBadge();
  el.setThumbAutoGenCheck.checked = cfg.thumbnail_auto_generate !== false;

  // Feature F-57: Perceptual Video Deduplication defaults & local CLI detection badge
  if (el.setVidDupMinSimRange) {
    const minSim = Number(cfg.dup_video_min_similarity) || 85;
    el.setVidDupMinSimRange.value = String(minSim);
    if (el.setVidDupMinSimValue) el.setVidDupMinSimValue.textContent = `${minSim}%`;
  }
  if (el.setVidDupSampleCountInput) {
    el.setVidDupSampleCountInput.value = String(Number(cfg.dup_video_sample_count) || 8);
  }
  if (el.setVidDupKeeperPrefSelect) {
    el.setVidDupKeeperPrefSelect.value = cfg.dup_video_keeper_pref || "quality_first";
  }
  if (el.setVidDupSubclipCheck) {
    el.setVidDupSubclipCheck.checked = cfg.dup_video_subclip_enabled !== false;
  }
  if (el.setVidDedupToolsBadge) {
    const vt = cfg.video_fingerprint_tools || {};
    el.setVidDedupToolsBadge.className = `rename-status-pill ${vt.ffmpeg ? "is-synced" : "is-pending"}`;
    el.setVidDedupToolsBadge.textContent = vt.ffmpeg
      ? `⚡ ffmpeg=${vt.ffmpeg ? "yes" : "no"} · ffprobe=${vt.ffprobe ? "yes" : "no"}`
      : "🌐 HTML5 <video>/<canvas> fallback (ffmpeg not on PATH)";
  }

  if (el.setFaceMatchMinSimRange) {
    const fm = Math.round(Number(cfg.face_match_min_similarity) || 72);
    el.setFaceMatchMinSimRange.value = String(fm);
    if (el.setFaceMatchMinSimValue) el.setFaceMatchMinSimValue.textContent = `${fm}%`;
  }
  if (el.setFaceClusterMinSimRange) {
    const fc = Math.round(Number(cfg.face_cluster_min_similarity) || 68);
    el.setFaceClusterMinSimRange.value = String(fc);
    if (el.setFaceClusterMinSimValue) el.setFaceClusterMinSimValue.textContent = `${fc}%`;
  }
  if (el.setFaceVideoSampleModeSelect) {
    el.setFaceVideoSampleModeSelect.value = cfg.face_video_sample_mode || "storyboards_first";
  }
  if (el.setFaceAutoTagCheck) {
    el.setFaceAutoTagCheck.checked = cfg.face_auto_apply_linked_tag !== false;
  }
  syncOnnxModelsStatusLabel(cfg.face_engine);
  if (typeof renderVisualThemePickers === "function") renderVisualThemePickers();
}

function updateThumbnailSamplingSummaryBadge() {
  if (!el.setThumbSamplingSummary || !el.setThumbSamplingModeSelect) return;
  const mode = el.setThumbSamplingModeSelect.value || "auto";
  const iv = Math.max(1, Math.min(3600, Math.round(Number(el.setThumbIntervalSecInput?.value) || 30)));
  const fc = Math.max(1, Math.min(60, Math.round(Number(el.setThumbFixedCountInput?.value) || 8)));
  if (el.setThumbIntervalSecInput) el.setThumbIntervalSecInput.disabled = mode !== "interval_sec";
  if (el.setThumbFixedCountInput) el.setThumbFixedCountInput.disabled = mode !== "fixed_count";

  if (mode === "interval_sec") {
    el.setThumbSamplingSummary.textContent = `Active rule: Every ${iv}s (max 512 KB/file)`;
  } else if (mode === "fixed_count") {
    el.setThumbSamplingSummary.textContent = `Active rule: ${fc} thumbnail(s)/video (max 512 KB/file)`;
  } else {
    el.setThumbSamplingSummary.textContent = "Active rule: Auto (5 / 10 / 1 per 3m)";
  }
}

function populateBatchThumbnailFilterDropdowns() {
  if (el.batchThumbCatalogSelect) {
    const prevC = el.batchThumbCatalogSelect.value;
    el.batchThumbCatalogSelect.replaceChildren();
    const allC = document.createElement("option");
    allC.value = "all";
    allC.textContent = "All catalogs";
    el.batchThumbCatalogSelect.append(allC);
    (state.catalogs.list || []).forEach((c) => {
      const opt = document.createElement("option");
      opt.value = String(c.id);
      opt.textContent = c.name;
      el.batchThumbCatalogSelect.append(opt);
    });
    if ([...el.batchThumbCatalogSelect.options].some((o) => o.value === prevC)) {
      el.batchThumbCatalogSelect.value = prevC;
    }
  }

  if (el.batchThumbTagSelect) {
    const prevT = el.batchThumbTagSelect.value;
    el.batchThumbTagSelect.replaceChildren();
    const allT = document.createElement("option");
    allT.value = "";
    allT.textContent = "All tags";
    el.batchThumbTagSelect.append(allT);
    sortTagsArray(state.tags || []).forEach((t) => {
      const opt = document.createElement("option");
      opt.value = String(t.id);
      opt.textContent = t.full_path || t.name;
      el.batchThumbTagSelect.append(opt);
    });
    if ([...el.batchThumbTagSelect.options].some((o) => o.value === prevT)) {
      el.batchThumbTagSelect.value = prevT;
    }
  }

  if (el.batchThumbExtSelect && el.extensionFilter) {
    const prevE = el.batchThumbExtSelect.value;
    el.batchThumbExtSelect.replaceChildren();
    [...el.extensionFilter.options].forEach((o) => {
      const clone = document.createElement("option");
      clone.value = o.value;
      clone.textContent = o.textContent;
      el.batchThumbExtSelect.append(clone);
    });
    if ([...el.batchThumbExtSelect.options].some((o) => o.value === prevE)) {
      el.batchThumbExtSelect.value = prevE;
    }
  }
}

function switchSettingsSubtab(tabKey, { skipPersist = false } = {}) {
  const valid = ["playback", "thumbnails", "video_dedup", "faces", "portability", "environment"];
  const next = valid.includes(tabKey) ? tabKey : "playback";
  state.settingsSubtab = next;

  [
    { key: "playback", btn: el.setSubtabPlaybackBtn, pane: el.settingsPanePlayback },
    { key: "thumbnails", btn: el.setSubtabThumbsBtn, pane: el.settingsPaneThumbnails },
    { key: "video_dedup", btn: el.setSubtabVidDedupBtn, pane: el.settingsPaneVideoDedup },
    { key: "faces", btn: el.setSubtabFacesBtn, pane: el.settingsPaneFaces },
    { key: "portability", btn: el.setSubtabPortabilityBtn, pane: el.settingsPanePortability },
    { key: "environment", btn: el.setSubtabEnvBtn, pane: el.settingsPaneEnvironment },
  ].forEach(({ key, btn, pane }) => {
    const active = key === next;
    if (pane) pane.hidden = !active;
    if (btn) {
      btn.classList.toggle("is-active", active);
      btn.setAttribute("aria-selected", String(active));
    }
  });

  if (!skipPersist && typeof schedulePersistNavState === "function") {
    schedulePersistNavState();
  }
}

async function openSettingsWorkspace(targetSubtab = null) {
  if (targetSubtab) {
    switchSettingsSubtab(targetSubtab, { skipPersist: true });
  } else {
    switchSettingsSubtab(state.settingsSubtab || "playback", { skipPersist: true });
  }
  syncSettingsViewControls();
  populateBatchThumbnailFilterDropdowns();
  await refreshBatchThumbnailCandidates();
  if (typeof loadLocalExportsList === "function") await loadLocalExportsList();
  await Promise.all([
    refreshSettingsVideoDedupStatus(),
    loadDismissedDuplicatePairsInSettings(),
    typeof refreshFaceIndexStatus === "function" ? refreshFaceIndexStatus() : Promise.resolve(),
    loadRejectedFaceDecisionsInSettings(),
    loadEnvironmentPathsInSettings(),
    loadStartupDiagnosticsInSettings(),
    typeof refreshMoltOldVersionSources === "function" ? refreshMoltOldVersionSources() : Promise.resolve(),
  ]);
}

async function saveThumbnailEncodingSettings() {
  const widthPx = Math.max(160, Math.min(1280, Math.round(Number(el.setThumbWidthInput.value) || 400)));
  const quality = Math.max(30, Math.min(100, Math.round(Number(el.setThumbQualityRange.value) || 86)));
  const samplingMode = el.setThumbSamplingModeSelect ? el.setThumbSamplingModeSelect.value : "auto";
  const intervalSec = Math.max(1, Math.min(3600, Math.round(Number(el.setThumbIntervalSecInput?.value) || 30)));
  const fixedCount = Math.max(1, Math.min(60, Math.round(Number(el.setThumbFixedCountInput?.value) || 8)));
  const scrubSecRaw = Number(el.setThumbScrubSecInput?.value);
  const scrubMs = Math.max(300, Math.min(5000, Math.round((Number.isFinite(scrubSecRaw) && scrubSecRaw > 0 ? scrubSecRaw : 1.5) * 1000)));
  const autoGen = Boolean(el.setThumbAutoGenCheck.checked);
  try {
    await saveSettings({
      thumbnail_width_px: widthPx,
      thumbnail_quality: quality,
      thumbnail_auto_generate: autoGen,
      thumbnail_sampling_mode: samplingMode,
      thumbnail_interval_sec: intervalSec,
      thumbnail_fixed_count: fixedCount,
      thumbnail_scrub_interval_ms: scrubMs,
    });
    state.config.thumbnail_width_px = widthPx;
    state.config.thumbnail_quality = quality;
    state.config.thumbnail_auto_generate = autoGen;
    state.config.thumbnail_sampling_mode = samplingMode;
    state.config.thumbnail_interval_sec = intervalSec;
    state.config.thumbnail_fixed_count = fixedCount;
    state.config.thumbnail_scrub_interval_ms = scrubMs;
    syncSettingsViewControls();
    const modeDesc = samplingMode === "interval_sec"
      ? `every ${intervalSec}s`
      : (samplingMode === "fixed_count" ? `${fixedCount} frames/video` : "auto duration-scaled");
    showToast(`Saved thumbnail parameters (${widthPx}px · ${quality}% · ${modeDesc} · ${(scrubMs / 1000).toFixed(1)}s scrub)`);
  } catch (err) {
    showToast(err.message, true);
  }
}

async function refreshBatchThumbnailCandidates() {
  if (!el.batchThumbScopeSelect) return [];
  const qp = new URLSearchParams({
    scope: el.batchThumbScopeSelect.value || "missing",
    catalog_id: el.batchThumbCatalogSelect.value || "all",
    media_type: el.batchThumbTypeSelect.value || "video",
    include_descendants: el.batchThumbIncludeChildrenCheck.checked ? "1" : "0",
    favorite: el.batchThumbFavOnlyCheck.checked ? "1" : "0",
    skip_manual: el.batchThumbSkipManualCheck.checked ? "1" : "0",
    q: el.batchThumbSearchInput.value.trim(),
  });
  if (el.batchThumbTagSelect.value) qp.set("tag", el.batchThumbTagSelect.value);
  if (el.batchThumbExtSelect.value) qp.set("extension", el.batchThumbExtSelect.value);

  try {
    const res = await api(`/api/thumbnails/candidates?${qp.toString()}`);
    state.batchThumb.candidates = res.items || [];
    el.batchThumbCountLabel.textContent = `${Number(res.count || 0).toLocaleString()} matching file(s)`;
    setButtonDisabled(el.batchThumbStartBtn, state.batchThumb.running || state.batchThumb.candidates.length === 0);
    return state.batchThumb.candidates;
  } catch (err) {
    showToast(err.message, true);
    return [];
  }
}

async function runBatchThumbnailGeneration() {
  if (state.batchThumb.running) return;
  const items = await refreshBatchThumbnailCandidates();
  if (!items.length) {
    showToast("No matching files need thumbnails.");
    return;
  }

  state.batchThumb.running = true;
  state.batchThumb.cancelRequested = false;
  setButtonDisabled(el.batchThumbStartBtn, true);
  el.batchThumbStopBtn.hidden = false;
  el.batchThumbProgressWrap.hidden = false;

  const forceManual = !el.batchThumbSkipManualCheck.checked;
  let processed = 0;
  let generated = 0;

  try {
    for (const item of items) {
      if (state.batchThumb.cancelRequested) break;
      processed += 1;
      const pct = Math.round((processed / items.length) * 100);
      el.batchThumbProgressBar.style.width = `${pct}%`;
      el.batchThumbProgressText.textContent = `Processing ${processed}/${items.length}: ${item.display_name || item.filename}`;

      try {
        if (item.media_type === "video") {
          const stepRes = await api("/api/thumbnails/batch-step", {
            method: "POST",
            body: { media_id: item.id },
          });
          if (stepRes.generated_server) {
            generated += 1;
          } else {
            const sb = await generateVideoStoryboard(item.id, { notify: false }).catch(() => null);
            if (sb && sb.ok) {
              generated += 1;
            } else {
              const thumb = await generateAutomaticMiddleThumbnail(item.id, { forceOverwriteManual: forceManual });
              if (thumb) generated += 1;
            }
          }
        } else {
          const thumb = await generateImageThumbnailOnCanvas(item.id, { forceOverwriteManual: forceManual });
          if (thumb) generated += 1;
        }
      } catch {
        // Continue batch gracefully on unreadable files
      }
    }

    await api("/api/thumbnails/batch-complete", {
      method: "POST",
      body: { generated_count: generated, total_count: processed },
    });
    await refreshStats();
    await refreshBatchThumbnailCandidates();
    el.batchThumbProgressText.textContent = state.batchThumb.cancelRequested
      ? `Stopped after ${processed}/${items.length} (${generated} generated)`
      : `Completed: generated ${generated} thumbnail(s) across ${processed} file(s)`;
    showToast(`Generated ${generated} thumbnail(s)`);
  } finally {
    state.batchThumb.running = false;
    el.batchThumbStopBtn.hidden = true;
    setButtonDisabled(el.batchThumbStartBtn, state.batchThumb.candidates.length === 0);
  }
}


async function refreshSettingsVideoDedupStatus() {
  if (!el.setVidDedupCacheBadge) return;
  try {
    const info = await api("/api/duplicates/video-index");
    const total = Number(info.total_videos || 0);
    const indexed = Number(info.indexed_videos || 0);
    el.setVidDedupCacheBadge.className = `rename-status-pill ${total > 0 && indexed === total ? "is-synced" : ""}`;
    el.setVidDedupCacheBadge.textContent = `${indexed.toLocaleString()} / ${total.toLocaleString()} videos fingerprinted`;
  } catch {
    // Non-fatal
  }
}

async function saveVideoDedupPreferences() {
  const minSim = Math.max(70, Math.min(99, Math.round(Number(el.setVidDupMinSimRange?.value) || 85)));
  const sampleCnt = Math.max(4, Math.min(24, Math.round(Number(el.setVidDupSampleCountInput?.value) || 8)));
  const keeperPref = el.setVidDupKeeperPrefSelect?.value === "metadata_first" ? "metadata_first" : "quality_first";
  const subclipOn = Boolean(el.setVidDupSubclipCheck?.checked);

  try {
    await saveSettings({
      dup_video_min_similarity: minSim,
      dup_video_sample_count: sampleCnt,
      dup_video_keeper_pref: keeperPref,
      dup_video_subclip_enabled: subclipOn,
    });
    state.config.dup_video_min_similarity = minSim;
    state.config.dup_video_sample_count = sampleCnt;
    state.config.dup_video_keeper_pref = keeperPref;
    state.config.dup_video_subclip_enabled = subclipOn;

    state.duplicates.minSimilarity = minSim;
    state.duplicates.includeSubclips = subclipOn;
    state.duplicates.keeperPref = keeperPref;
    if (typeof syncDuplicatesToolbarMode === "function") syncDuplicatesToolbarMode();

    showToast(`Saved video deduplication defaults (${minSim}% · ${sampleCnt} keyframes · ${keeperPref === "quality_first" ? "Quality First" : "Metadata First"})`);
  } catch (err) {
    showToast(err.message, true);
  }
}

function requestClearVideoFingerprintCache() {
  openConfirmModal({
    title: "Clear video perceptual fingerprint cache?",
    description: "This clears cached 64-bit frame hashes from SQLite so your videos can be freshly re-indexed (for example after increasing keyframe sampling density). No media files, tags, or thumbnails are touched.",
    confirmLabel: "Clear Fingerprint Cache",
    triggerEl: el.setClearVidFpCacheBtn,
    onConfirm: async () => {
      try {
        const res = await api("/api/duplicates/video-index", {
          method: "POST",
          body: { action: "clear_cache" },
        });
        await Promise.all([
          refreshSettingsVideoDedupStatus(),
          typeof refreshVideoFingerprintIndexStatus === "function" ? refreshVideoFingerprintIndexStatus() : Promise.resolve(),
        ]);
        showToast(`Cleared ${Number(res.removed_signatures || 0).toLocaleString()} frame hash(es) across ${Number(res.reset_videos || 0).toLocaleString()} video(s).`);
      } catch (err) {
        showToast(err.message, true);
      }
    },
  });
}

async function loadDismissedDuplicatePairsInSettings() {
  if (!el.setDismissedPairsList) return;
  try {
    const res = await api("/api/duplicates/decisions");
    const decisions = res.decisions || [];
    if (el.setDismissedPairsCountBadge) {
      el.setDismissedPairsCountBadge.textContent = String(decisions.length);
    }
    el.setDismissedPairsList.replaceChildren();

    if (decisions.length === 0) {
      const emp = document.createElement("div");
      emp.className = "tag-list-empty";
      emp.textContent = "No dismissed “Not Duplicate” pairs recorded.";
      el.setDismissedPairsList.append(emp);
      return;
    }

    decisions.forEach((dec) => {
      const row = document.createElement("div");
      row.className = "dismissed-pair-row";

      const info = document.createElement("div");
      info.className = "dismissed-pair-info";
      const titles = document.createElement("div");
      titles.className = "dismissed-pair-titles";
      titles.textContent = `${dec.title_a}  ↔  ${dec.title_b}`;
      titles.title = `#${dec.media_id_a} (${dec.filename_a}) ↔ #${dec.media_id_b} (${dec.filename_b})`;

      const sub = document.createElement("div");
      sub.className = "media-path";
      sub.textContent = `Dismissed by ${dec.decided_by || "Quix"} · IDs #${dec.media_id_a} & #${dec.media_id_b}`;
      info.append(titles, sub);

      const restoreBtn = document.createElement("button");
      restoreBtn.type = "button";
      restoreBtn.className = "mini-button";
      restoreBtn.textContent = "↩ Restore Pair";
      restoreBtn.title = "Allow this pair to be evaluated again in future duplicate scans";
      restoreBtn.addEventListener("click", async () => {
        try {
          await api("/api/duplicates/decision", {
            method: "POST",
            body: { action: "restore", decision_id: dec.id },
          });
          showToast(`Restored pair “${dec.title_a}” ↔ “${dec.title_b}” for duplicate evaluation.`);
          await loadDismissedDuplicatePairsInSettings();
        } catch (err) {
          showToast(err.message, true);
        }
      });

      row.append(info, restoreBtn);
      el.setDismissedPairsList.append(row);
    });
  } catch (err) {
    showToast(err.message, true);
  }
}


function syncOnnxModelsStatusLabel(engineInfo) {
  if (!el.setOnnxModelsStatus) return;
  const eng = engineInfo || state.config.face_engine || {};
  const yunetTxt = eng.yunet_model ? `✓ ${eng.yunet_model}` : "not staged";
  const sfaceTxt = eng.sface_model ? `✓ ${eng.sface_model}` : "not staged";
  el.setOnnxModelsStatus.textContent = `Active: ${eng.label || "Local OpenCV"} · Detector: ${yunetTxt} · Recognizer: ${sfaceTxt}`;
}

async function saveFaceRecognitionPreferences() {
  const matchSim = Math.max(45, Math.min(98, Math.round(Number(el.setFaceMatchMinSimRange?.value) || 72)));
  const clustSim = Math.max(45, Math.min(98, Math.round(Number(el.setFaceClusterMinSimRange?.value) || 68)));
  const vMode = el.setFaceVideoSampleModeSelect?.value === "interior_dense" ? "interior_dense" : "storyboards_first";
  const autoTag = Boolean(el.setFaceAutoTagCheck?.checked);

  try {
    await saveSettings({
      face_match_min_similarity: matchSim,
      face_cluster_min_similarity: clustSim,
      face_video_sample_mode: vMode,
      face_auto_apply_linked_tag: autoTag,
    });
    state.config.face_match_min_similarity = matchSim;
    state.config.face_cluster_min_similarity = clustSim;
    state.config.face_video_sample_mode = vMode;
    state.config.face_auto_apply_linked_tag = autoTag;

    state.people.minSimilarity = matchSim;
    if (el.peopleMinSimRange) el.peopleMinSimRange.value = String(matchSim);
    if (el.peopleMinSimValue) el.peopleMinSimValue.textContent = `${matchSim}%`;

    showToast(`Saved face recognition settings (Match ≥${matchSim}% · Cluster ≥${clustSim}%)`);
  } catch (err) {
    showToast(err.message, true);
  }
}

async function uploadAndStageLocalOnnxModel() {
  const file = el.setOnnxFileInput?.files?.[0];
  if (!file) {
    if (el.setOnnxFileInput) el.setOnnxFileInput.click();
    return;
  }
  const role = el.setOnnxRoleSelect ? el.setOnnxRoleSelect.value : "detector";
  setButtonDisabled(el.setUploadOnnxBtn, true);
  if (el.setSelectedOnnxLabel) {
    el.setSelectedOnnxLabel.textContent = `Staging “${file.name}” (${humanBytes(file.size)}) into data/models/…`;
  }

  try {
    const resp = await fetch("/api/people/models-upload", {
      method: "POST",
      headers: {
        "Content-Type": "application/octet-stream",
        "X-Filename": encodeURIComponent(file.name),
        "X-Model-Role": encodeURIComponent(role),
      },
      body: file,
    });
    const text = await resp.text();
    let res;
    try { res = text ? JSON.parse(text) : {}; }
    catch { res = { error: text || `HTTP ${resp.status}` }; }
    if (!resp.ok) {
      throw new Error(res.error || `Model staging failed (${resp.status})`);
    }
    el.setOnnxFileInput.value = "";
    state.config.face_engine = res.engine || state.config.face_engine;
    syncOnnxModelsStatusLabel(res.engine);
    if (el.setSelectedOnnxLabel) {
      el.setSelectedOnnxLabel.textContent = `✓ Staged ${res.staged_filename} (${humanBytes(res.size_bytes)})`;
    }
    if (typeof refreshFaceIndexStatus === "function") await refreshFaceIndexStatus();
    showToast(`Staged ONNX model “${res.staged_filename}” (${res.engine?.label || "Ready"})`);
  } catch (err) {
    if (el.setSelectedOnnxLabel) el.setSelectedOnnxLabel.textContent = err.message;
    showToast(err.message, true);
  } finally {
    setButtonDisabled(el.setUploadOnnxBtn, false);
  }
}

function requestClearFaceIndexCache() {
  openConfirmModal({
    title: "Clear unassigned face index cache?",
    description: "Clears unassigned auto-detected face boxes and resets face scan timestamps so your photos and videos can be freshly re-indexed (e.g. after staging Tier-1 .onnx weights). All confirmed People and confirmed face assignments are preserved.",
    confirmLabel: "Clear Unassigned Face Cache",
    triggerEl: el.setClearFaceCacheBtn,
    onConfirm: async () => {
      try {
        const res = await api("/api/people/face-index", {
          method: "POST",
          body: { action: "clear_cache", preserve_confirmed: true },
        });
        if (typeof refreshFaceIndexStatus === "function") await refreshFaceIndexStatus();
        showToast(`Cleared ${Number(res.removed_faces || 0).toLocaleString()} unassigned face(s) across ${Number(res.reset_media || 0).toLocaleString()} file(s).`);
      } catch (err) {
        showToast(err.message, true);
      }
    },
  });
}

async function loadRejectedFaceDecisionsInSettings() {
  if (!el.setRejectedFacesList) return;
  try {
    const res = await api("/api/people/decisions");
    const decisions = res.decisions || [];
    if (el.setRejectedFacesCountBadge) {
      el.setRejectedFacesCountBadge.textContent = String(decisions.length);
    }
    el.setRejectedFacesList.replaceChildren();

    if (decisions.length === 0) {
      const emp = document.createElement("div");
      emp.className = "tag-list-empty";
      emp.textContent = "No rejected “Not This Person” face candidates recorded.";
      el.setRejectedFacesList.append(emp);
      return;
    }

    decisions.forEach((dec) => {
      const row = document.createElement("div");
      row.className = "dismissed-pair-row";

      const left = document.createElement("div");
      left.className = "rejected-face-row-left";
      if (dec.crop_url) {
        const img = document.createElement("img");
        img.src = dec.crop_url;
        img.alt = "";
        img.className = "rejected-face-mini-thumb";
        img.loading = "lazy";
        left.append(img);
      }

      const info = document.createElement("div");
      info.className = "dismissed-pair-info";
      const titles = document.createElement("div");
      titles.className = "dismissed-pair-titles";
      const timeNote = dec.frame_sec !== null && dec.frame_sec !== undefined ? ` @ ${formatTimecode(dec.frame_sec)}` : "";
      titles.textContent = `Not “${dec.person_name}” — ${dec.media_title}${timeNote}`;
      const sub = document.createElement("div");
      sub.className = "media-path";
      sub.textContent = `Dismissed by ${dec.decided_by || "Quix"} · Face #${dec.face_id}`;
      info.append(titles, sub);
      left.append(info);

      const restoreBtn = document.createElement("button");
      restoreBtn.type = "button";
      restoreBtn.className = "mini-button";
      restoreBtn.textContent = "↩ Restore Candidate";
      restoreBtn.title = `Allow Face #${dec.face_id} to appear in Potential Matches for “${dec.person_name}” again`;
      restoreBtn.addEventListener("click", async () => {
        try {
          await api("/api/people/decisions", {
            method: "POST",
            body: { action: "restore", decision_id: dec.id },
          });
          showToast(`Restored face candidate for “${dec.person_name}”.`);
          await Promise.all([loadRejectedFaceDecisionsInSettings(), refreshHistoryButtons()]);
        } catch (err) {
          showToast(err.message, true);
        }
      });

      row.append(left, restoreBtn);
      el.setRejectedFacesList.append(row);
    });
  } catch (err) {
    showToast(err.message, true);
  }
}


// -------------------------------------------------------------------------
// Feature F-68 (M21): Environment Variables & Custom Asset Storage Paths
// -------------------------------------------------------------------------

const _ENV_INPUT_MAP = [
  ["data_dir", "envDataDirInput"],
  ["db_path", "envDbPathInput"],
  ["thumbnails_dir", "envThumbsDirInput"],
  ["face_crops_dir", "envFaceCropsDirInput"],
  ["models_dir", "envModelsDirInput"],
  ["backups_dir", "envBackupsDirInput"],
  ["exports_dir", "envExportsDirInput"],
  ["import_staging_dir", "envImportDirInput"],
  ["recycle_fallback_dir", "envRecycleDirInput"],
];

function renderEnvironmentStatusInSettings(payload) {
  if (!payload || !Array.isArray(payload.items)) return;

  if (el.envConfigFileBadge) {
    el.envConfigFileBadge.className = `rename-status-pill ${payload.has_saved_config_file ? "is-synced" : ""}`;
    el.envConfigFileBadge.textContent = payload.has_saved_config_file
      ? "● Custom anansi_env.json active"
      : "Default data/ paths";
    el.envConfigFileBadge.title = payload.env_config_file || "";
  }

  const byKey = new Map(payload.items.map((it) => [it.key, it]));
  _ENV_INPUT_MAP.forEach(([key, elName]) => {
    const inp = el[elName];
    const item = byKey.get(key);
    if (!inp || !item) return;
    inp.value = item.active_path || "";
    inp.disabled = item.source === "os_env";
    inp.title = item.source === "os_env"
      ? `Locked by OS environment variable ${item.env_var}=${item.os_env_value}`
      : `Default: ${item.default_path}`;
  });

  if (!el.envResolvedPathsList) return;
  el.envResolvedPathsList.replaceChildren();

  payload.items.forEach((item) => {
    const card = document.createElement("div");
    card.className = "env-resolved-card";

    const top = document.createElement("div");
    top.className = "env-resolved-top";

    const title = document.createElement("span");
    title.className = "env-resolved-title";
    title.textContent = `${item.label} (${item.env_var})`;

    const badges = document.createElement("div");
    badges.className = "env-resolved-badges";

    const srcPill = document.createElement("span");
    if (item.source === "os_env") {
      srcPill.className = "rename-status-pill is-pending";
      srcPill.textContent = `OS Env: ${item.env_var}`;
    } else if (item.source === "config_file" || item.is_custom) {
      srcPill.className = "rename-status-pill is-synced";
      srcPill.textContent = "Custom Path";
    } else {
      srcPill.className = "rename-status-pill";
      srcPill.textContent = "Default";
    }
    badges.append(srcPill);

    const szPill = document.createElement("span");
    szPill.className = "dup-reason-pill";
    szPill.textContent = `${Number(item.file_count || 0).toLocaleString()} file(s) · ${humanBytes(item.total_bytes || 0)}`;
    badges.append(szPill);

    if (Array.isArray(item.excluded_in_catalogs) && item.excluded_in_catalogs.length > 0) {
      const exPill = document.createElement("span");
      exPill.className = "rename-status-pill is-synced";
      exPill.textContent = `⊘ Scan-Excluded in ${item.excluded_in_catalogs.join(", ")}`;
      exPill.title = "This folder resides inside a Catalog directory and is automatically ignored by catalog scans.";
      badges.append(exPill);
    }

    top.append(title, badges);

    const pathLine = document.createElement("code");
    pathLine.className = "env-resolved-path-code";
    pathLine.textContent = item.active_path;

    card.append(top, pathLine);
    el.envResolvedPathsList.append(card);
  });
}

async function loadEnvironmentPathsInSettings() {
  if (!el.envResolvedPathsList) return null;
  try {
    const info = await api("/api/environment");
    renderEnvironmentStatusInSettings(info);
    return info;
  } catch (err) {
    showToast(err.message, true);
    return null;
  }
}

async function saveEnvironmentPathsFromSettings(ev) {
  if (ev) ev.preventDefault();
  const paths = {};
  _ENV_INPUT_MAP.forEach(([key, elName]) => {
    const inp = el[elName];
    if (inp && !inp.disabled) {
      paths[key] = inp.value.trim();
    }
  });
  const copyExisting = Boolean(el.envCopyExistingCheck?.checked);
  setButtonDisabled(el.envSavePathsBtn, true);
  try {
    const res = await api("/api/environment", {
      method: "POST",
      body: { action: "save", copy_existing: copyExisting, paths },
    });
    renderEnvironmentStatusInSettings(res);
    await Promise.all([
      loadConfig(),
      refreshStats(),
      loadTags(),
      loadCatalogs(),
      typeof refreshFaceIndexStatus === "function" ? refreshFaceIndexStatus() : Promise.resolve(),
      typeof refreshVideoFingerprintIndexStatus === "function" ? refreshVideoFingerprintIndexStatus() : Promise.resolve(),
    ]);
    const copyNote = res.copied_files > 0 ? ` · copied ${res.copied_files} asset file(s)` : "";
    const dbNote = res.db_migrated ? " · migrated SQLite DB" : "";
    showToast(`Saved environment storage paths${copyNote}${dbNote}`);
  } catch (err) {
    showToast(err.message, true);
  } finally {
    setButtonDisabled(el.envSavePathsBtn, false);
  }
}

function requestResetEnvironmentPaths() {
  const copyExisting = Boolean(el.envCopyExistingCheck?.checked);
  openConfirmModal({
    title: "Reset environment storage paths to default data/ folder?",
    description: copyExisting
      ? "Removes custom anansi_env.json path overrides and copies any new thumbnails, crops, or SQLite data back into the default data/ folder (unless overridden by OS ANANSI_* variables)."
      : "Removes custom anansi_env.json path overrides and switches back to the default data/ folder without copying files.",
    confirmLabel: "Reset to Default Paths",
    triggerEl: el.envResetPathsBtn,
    onConfirm: async () => {
      try {
        const res = await api("/api/environment", {
          method: "POST",
          body: { action: "reset", copy_existing: copyExisting },
        });
        renderEnvironmentStatusInSettings(res);
        await Promise.all([loadConfig(), refreshStats(), loadTags(), loadCatalogs()]);
        showToast("Reset environment storage paths to defaults.");
      } catch (err) {
        showToast(err.message, true);
      }
    },
  });
}

// -------------------------------------------------------------------------
// Bug Fix B-009: Startup & Webpage First-Paint Diagnostics Viewer & Copier
// -------------------------------------------------------------------------

let _latestStartupDiagPayload = null;

function formatStartupDiagnosticsText(diag) {
  if (!diag) return "No startup trace recorded yet.";
  const sb = diag.server_boot || {};
  const cb = diag.latest_client_boot || null;
  const lines = [];
  lines.push(`Trace Log File: ${diag.trace_log_file || "data/startup_trace.log"}`);
  lines.push(`Platform: ${sb.platform || "local"} · Python ${sb.python_version || "?"}`);
  const sPhases = Object.entries(sb.phases_ms || {}).map(([k, v]) => `${k}=${v}ms`).join(", ");
  lines.push(`Server Ready: ${sb.total_server_ready_ms ?? "?"} ms (${sPhases || "ok"})`);
  if (cb) {
    const cPhases = Object.entries(cb.phases_ms || {}).map(([k, v]) => `${k}=${v}ms`).join(", ");
    lines.push(
      `Client Webpage Interactive: ${cb.total_client_boot_ms} ms [view=${cb.initial_view}, queue=${cb.queue_items}, tags=${cb.tags_count}] (${cPhases})`,
    );
  }
  const reqs = Array.isArray(sb.first_requests_ms) ? sb.first_requests_ms : [];
  if (reqs.length > 0) {
    lines.push("Initial Boot HTTP Requests:");
    reqs.slice(0, 12).forEach((r) => {
      lines.push(`  +${r.since_start_ms}ms  ${String(r.ms).padStart(6, " ")} ms  [${r.status}] ${r.path}`);
    });
  }
  return lines.join("\n");
}

async function loadStartupDiagnosticsInSettings() {
  if (!el.startupTraceDetailsPre) return null;
  try {
    const diag = await api("/api/diagnostics/startup");
    _latestStartupDiagPayload = diag;
    if (el.startupTraceLogPath && diag.trace_log_file) {
      el.startupTraceLogPath.textContent = diag.trace_log_file;
    }
    if (el.startupTraceSummaryPill) {
      const srvMs = diag.server_boot?.total_server_ready_ms;
      const cliMs = diag.latest_client_boot?.total_client_boot_ms;
      const srvPart = srvMs !== null && srvMs !== undefined ? `Server ${Math.round(srvMs)}ms` : "Server ok";
      const cliPart = cliMs !== null && cliMs !== undefined ? ` · Page ${Math.round(cliMs)}ms` : "";
      el.startupTraceSummaryPill.textContent = `${srvPart}${cliPart}`;
    }
    el.startupTraceDetailsPre.textContent = formatStartupDiagnosticsText(diag);
    return diag;
  } catch (err) {
    el.startupTraceDetailsPre.textContent = `Could not load startup diagnostics: ${err.message}`;
    return null;
  }
}

async function copyStartupDiagnosticsTrace() {
  const diag = _latestStartupDiagPayload || (await loadStartupDiagnosticsInSettings());
  const text = JSON.stringify(diag || {}, null, 2);
  try {
    await navigator.clipboard.writeText(text);
    showToast("Copied startup & webpage boot trace JSON to clipboard.");
  } catch {
    showToast("Select and copy the trace text from the box below.", true);
  }
}
