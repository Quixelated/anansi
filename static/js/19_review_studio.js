/* static/js/19_review_studio.js — Zero-Scroll Review Studio, Large Hero / Wide Theater Main Stage Player, Pure-SVG Timeline Scrubber & 3-Tab Inspector Dock (Feature F-65) */
"use strict";

function switchReviewInspectorTab(tabKey, { skipPersist = false } = {}) {
  const next = ["tags", "details", "comments"].includes(tabKey) ? tabKey : "tags";
  state.reviewStudio.inspectorTab = next;

  [
    { key: "tags", btn: el.inspTabTagsBtn, pane: el.inspPaneTags },
    { key: "details", btn: el.inspTabDetailsBtn, pane: el.inspPaneDetails },
    { key: "comments", btn: el.inspTabCommentsBtn, pane: el.inspPaneComments },
  ].forEach(({ key, btn, pane }) => {
    const active = key === next;
    if (pane) pane.hidden = !active;
    if (btn) {
      btn.classList.toggle("is-active", active);
      btn.setAttribute("aria-selected", String(active));
    }
  });

  if (next === "details" && el.mediaDetailsBody) {
    el.mediaDetailsBody.hidden = false;
    state.mediaDetails.expanded = true;
  }
  if (next === "comments" && typeof updateCommentPinTimestampLabel === "function") {
    updateCommentPinTimestampLabel();
  }
  if (!skipPersist && typeof schedulePersistNavState === "function") {
    schedulePersistNavState();
  }
}

function syncReviewInspectorBadges(media = state.currentMedia) {
  const tagsCnt = Array.isArray(media?.tags) ? media.tags.length : 0;
  const detCnt = Number(media?.metadata_details_count || 0);
  const cmtCnt = Array.isArray(media?.comments)
    ? media.comments.length
    : Number(media?.comment_count || 0);
  const hasPendingRename = Boolean(
    media?.rename_plan?.has_tags &&
    media?.rename_plan?.never_renamed &&
    !media?.rename_plan?.already_matches,
  );

  if (el.inspTagsCountBadge) el.inspTagsCountBadge.textContent = String(tagsCnt);
  if (el.inspDetailsCountBadge) {
    el.inspDetailsCountBadge.textContent = hasPendingRename ? `${detCnt}·⇄` : String(detCnt);
    el.inspDetailsCountBadge.classList.toggle("is-pending-badge", hasPendingRename);
  }
  if (el.inspCommentsCountBadge) el.inspCommentsCountBadge.textContent = String(cmtCnt);
}

function applyReviewStudioLayoutState() {
  const rs = state.reviewStudio;
  if (el.assignView) {
    el.assignView.classList.toggle("is-theater-stage", Boolean(rs.theaterMode));
    el.assignView.classList.toggle("is-filmstrip-hidden", !rs.filmstripOpen);
  }
  [el.stageTheaterToggleBtn, el.playerTheaterBtn].forEach((btn) => {
    if (!btn) return;
    btn.classList.toggle("active", Boolean(rs.theaterMode));
    btn.setAttribute("aria-pressed", String(Boolean(rs.theaterMode)));
    btn.textContent = rs.theaterMode ? "⤡ Standard" : "⤢ Theater";
  });
  if (el.stageFilmstripDrawer) el.stageFilmstripDrawer.hidden = !rs.filmstripOpen;
  if (el.stageFilmstripToggleBtn) {
    el.stageFilmstripToggleBtn.classList.toggle("active", Boolean(rs.filmstripOpen));
    el.stageFilmstripToggleBtn.setAttribute("aria-pressed", String(Boolean(rs.filmstripOpen)));
  }
  if (el.assignPresetsBar) el.assignPresetsBar.hidden = !rs.presetsOpen;
  if (el.assignPresetsDrawerToggleBtn) {
    el.assignPresetsDrawerToggleBtn.classList.toggle("active", Boolean(rs.presetsOpen));
    el.assignPresetsDrawerToggleBtn.setAttribute("aria-expanded", String(Boolean(rs.presetsOpen)));
  }
  if (el.queueExtraFiltersRow) el.queueExtraFiltersRow.hidden = !rs.extraFiltersOpen;
  if (el.queueExtraFiltersToggleBtn) {
    el.queueExtraFiltersToggleBtn.classList.toggle("active", Boolean(rs.extraFiltersOpen));
    el.queueExtraFiltersToggleBtn.setAttribute("aria-expanded", String(Boolean(rs.extraFiltersOpen)));
  }
  syncExtraQueueFiltersBadge();
}

function syncExtraQueueFiltersBadge() {
  if (!el.queueExtraFiltersBadge) return;
  let activeCnt = 0;
  if (el.tagFilter?.value) activeCnt += 1;
  if (el.mediaTypeFilter?.value) activeCnt += 1;
  if (el.extensionFilter?.value) activeCnt += 1;
  if (el.queueReactionFilter?.value) activeCnt += 1;
  el.queueExtraFiltersBadge.hidden = activeCnt <= 0;
  el.queueExtraFiltersBadge.textContent = String(activeCnt);
}

function toggleStageTheaterMode(forceVal = null) {
  state.reviewStudio.theaterMode = forceVal !== null
    ? Boolean(forceVal)
    : !Boolean(state.reviewStudio.theaterMode);
  applyReviewStudioLayoutState();
  if (typeof renderStageFacesOverlay === "function") renderStageFacesOverlay();
  if (typeof schedulePersistNavState === "function") schedulePersistNavState();
}

function toggleStageFilmstripDrawer(forceVal = null) {
  state.reviewStudio.filmstripOpen = forceVal !== null
    ? Boolean(forceVal)
    : !Boolean(state.reviewStudio.filmstripOpen);
  applyReviewStudioLayoutState();
  if (typeof renderStageFacesOverlay === "function") renderStageFacesOverlay();
  if (typeof schedulePersistNavState === "function") schedulePersistNavState();
}

function toggleAssignPresetsDrawer(forceVal = null) {
  state.reviewStudio.presetsOpen = forceVal !== null
    ? Boolean(forceVal)
    : !Boolean(state.reviewStudio.presetsOpen);
  applyReviewStudioLayoutState();
  if (typeof schedulePersistNavState === "function") schedulePersistNavState();
}

function toggleQueueExtraFiltersDrawer(forceVal = null) {
  state.reviewStudio.extraFiltersOpen = forceVal !== null
    ? Boolean(forceVal)
    : !Boolean(state.reviewStudio.extraFiltersOpen);
  applyReviewStudioLayoutState();
}

async function clearQueueExtraFacetFilters() {
  if (el.tagFilter) el.tagFilter.value = "";
  if (el.mediaTypeFilter) el.mediaTypeFilter.value = "";
  await loadExtensions("");
  if (el.extensionFilter) el.extensionFilter.value = "";
  if (el.queueReactionFilter) el.queueReactionFilter.value = "";
  syncExtraQueueFiltersBadge();
  await loadQueue(null);
}

function syncStageTopMetaBar(media = state.currentMedia) {
  if (!el.stageTopMetaBar) return;
  if (!media) {
    el.stageTopMetaBar.hidden = true;
    state.reviewStudio.photoZoomed = false;
    if (el.mediaStage) el.mediaStage.classList.remove("is-photo-zoomed");
    return;
  }
  el.stageTopMetaBar.hidden = false;
  const isVid = media.media_type === "video";
  if (el.stageMediaTypeBadge) {
    el.stageMediaTypeBadge.className = `rename-status-pill ${isVid ? "is-synced" : ""}`;
    el.stageMediaTypeBadge.textContent = isVid ? "🎬 VIDEO" : "🖼 PHOTO";
  }
  if (el.stageHeroTitle) {
    el.stageHeroTitle.textContent = media.display_name || media.filename;
    el.stageHeroTitle.title = media.path || media.filename;
  }
  if (el.stageTechSpecsChip) {
    const specParts = [];
    if (media.video_width && media.video_height) specParts.push(`${media.video_width}×${media.video_height}`);
    else if (media.thumbnail_width && media.thumbnail_height && !isVid) specParts.push(`${media.thumbnail_width}×${media.thumbnail_height}`);
    if (media.duration_sec) specParts.push(formatTimecode(media.duration_sec));
    if (media.video_codec) specParts.push(media.video_codec);
    specParts.push(humanBytes(media.size_bytes));
    el.stageTechSpecsChip.textContent = specParts.join(" · ");
    el.stageTechSpecsChip.hidden = specParts.length === 0;
  }
  if (el.stagePhotoZoomBtn) {
    el.stagePhotoZoomBtn.hidden = isVid;
    state.reviewStudio.photoZoomed = false;
    el.mediaStage?.classList.remove("is-photo-zoomed");
    el.stagePhotoZoomBtn.textContent = "🔍 Zoom 2×";
  }
}

function toggleStagePhotoZoom() {
  if (!state.currentMedia || state.currentMedia.media_type !== "image" || !el.mediaStage) return;
  state.reviewStudio.photoZoomed = !state.reviewStudio.photoZoomed;
  el.mediaStage.classList.toggle("is-photo-zoomed", state.reviewStudio.photoZoomed);
  if (el.stagePhotoZoomBtn) {
    el.stagePhotoZoomBtn.textContent = state.reviewStudio.photoZoomed ? "⤡ Fit Stage" : "🔍 Zoom 2×";
  }
  if (typeof renderStageFacesOverlay === "function") renderStageFacesOverlay();
}

function updateMainStageScrubberSvg(currentSec, durationSec) {
  const dur = Number.isFinite(durationSec) && durationSec > 0 ? durationSec : 0;
  const cur = Math.max(0, Math.min(dur || 0, Number(currentSec) || 0));
  const ratio = dur > 0 ? Math.max(0, Math.min(1, cur / dur)) : 0;
  const xPos = Math.round(ratio * 1000);

  if (el.stageTimecodeCurrent) el.stageTimecodeCurrent.textContent = formatTimecode(cur);
  if (el.stageTimecodeTotal) el.stageTimecodeTotal.textContent = formatTimecode(dur);
  if (el.stageScrubFill) el.stageScrubFill.setAttribute("width", String(xPos));
  if (el.stageScrubPlayhead) el.stageScrubPlayhead.setAttribute("cx", String(xPos));
  if (el.stageCustomScrubberWrap) {
    el.stageCustomScrubberWrap.setAttribute("aria-valuenow", String(Math.round(ratio * 100)));
  }

  if (el.videoStoryboardStrip && !el.videoStoryboardStrip.hidden) {
    const btns = [...el.videoStoryboardStrip.querySelectorAll(".storyboard-frame-btn")];
    let bestBtn = null;
    let bestDist = Infinity;
    btns.forEach((b) => {
      const fSec = Number(b.dataset.frameSec);
      if (Number.isFinite(fSec)) {
        const d = Math.abs(fSec - cur);
        if (d < bestDist) {
          bestDist = d;
          bestBtn = b;
        }
      }
    });
    btns.forEach((b) => b.classList.toggle("is-active-frame", b === bestBtn));
  }
}

function syncStagePlayPauseButton() {
  if (!el.stagePlayPauseBtn) return;
  const v = state.currentVideo;
  const playing = Boolean(v && !v.paused && !v.ended);
  el.stagePlayPauseBtn.textContent = playing ? "⏸ Pause" : "▶ Play";
}

function toggleMainStagePlayPause() {
  const v = state.currentVideo;
  if (!v) return;
  if (v.paused || v.ended) v.play().catch(() => {});
  else v.pause();
  syncStagePlayPauseButton();
}

function renderMainStageCodecFallback(media) {
  if (!el.mediaStage || !media) return;
  const wrap = document.createElement("div");
  wrap.className = "stage-codec-fallback";

  const head = document.createElement("div");
  head.className = "vid-cmp-fallback-head";
  const msg = document.createElement("strong");
  msg.textContent = `Browser HTML5 <video> cannot decode “${media.extension || "this codec"}” directly — showing local storyboard frames`;
  const copyBtn = document.createElement("button");
  copyBtn.type = "button";
  copyBtn.className = "button button-subtle";
  copyBtn.textContent = "📋 Copy Local File Path";
  copyBtn.addEventListener("click", () => {
    if (typeof copyLocalFilePathToClipboard === "function") copyLocalFilePathToClipboard(media.path);
  });
  head.append(msg, copyBtn);
  wrap.append(head);

  const grid = document.createElement("div");
  grid.className = "vid-cmp-contact-grid";
  const frames = typeof buildAvailableThumbnailSequence === "function"
    ? buildAvailableThumbnailSequence(media)
    : [];
  if (frames.length === 0) {
    const emp = document.createElement("div");
    emp.className = "tag-list-empty";
    emp.textContent = `No cached storyboard frames yet. Click “🎞 Storyboard” below (uses local ffmpeg if installed) or open ${media.path} in VLC.`;
    grid.append(emp);
  } else {
    frames.forEach((fr, idx) => {
      const tile = document.createElement("div");
      tile.className = "vid-cmp-contact-item";
      const img = document.createElement("img");
      img.src = fr.url;
      img.alt = `Frame ${idx + 1}`;
      img.loading = "lazy";
      const cap = document.createElement("span");
      cap.textContent = fr.frame_sec !== null ? `⏱ ${formatTimecode(fr.frame_sec)}` : `#${idx + 1}`;
      tile.append(img, cap);
      grid.append(tile);
    });
  }
  wrap.append(grid);
  el.mediaStage.replaceChildren(wrap);
}

function bindMainStageVideoEnhancements(media, video) {
  if (!video || !media) return;
  updateMainStageScrubberSvg(0, Number(media.duration_sec) || 0);
  syncStagePlayPauseButton();

  video.addEventListener("loadedmetadata", () => {
    updateMainStageScrubberSvg(video.currentTime || 0, video.duration || Number(media.duration_sec) || 0);
    syncStagePlayPauseButton();
    syncStageTopMetaBar(media);
  });
  video.addEventListener("timeupdate", () => {
    if (!state.reviewStudio.scrubbing) {
      updateMainStageScrubberSvg(video.currentTime || 0, video.duration || Number(media.duration_sec) || 0);
    }
    if (state.reviewStudio.inspectorTab === "comments" && typeof updateCommentPinTimestampLabel === "function") {
      updateCommentPinTimestampLabel();
    }
  });
  video.addEventListener("play", syncStagePlayPauseButton);
  video.addEventListener("pause", syncStagePlayPauseButton);
  video.addEventListener("ended", syncStagePlayPauseButton);
}

function seekMainStageFromClientX(clientX) {
  const v = state.currentVideo;
  const wrap = el.stageCustomScrubberWrap;
  if (!v || !wrap) return;
  const dur = Number.isFinite(v.duration) && v.duration > 0
    ? v.duration
    : (Number(state.currentMedia?.duration_sec) || 0);
  if (dur <= 0) return;
  const rect = wrap.getBoundingClientRect();
  if (rect.width <= 0) return;
  const ratio = Math.max(0, Math.min(1, (clientX - rect.left) / rect.width));
  const targetSec = ratio * dur;
  v.currentTime = Math.min(Math.max(0, dur - 0.02), targetSec);
  updateMainStageScrubberSvg(targetSec, dur);
}

function renderQueueUpNextStrip() {
  if (!el.queueUpNextBar || !el.queueUpNextStrip) return;
  const queue = state.queue || [];
  const curIdx = state.queueIndex;
  if (queue.length <= 1 || curIdx < 0) {
    el.queueUpNextBar.hidden = true;
    el.queueUpNextStrip.replaceChildren();
    return;
  }
  el.queueUpNextBar.hidden = false;
  el.queueUpNextStrip.replaceChildren();

  const startIdx = Math.max(0, curIdx - 2);
  const endIdx = Math.min(queue.length, startIdx + 12);

  for (let idx = startIdx; idx < endIdx; idx += 1) {
    const item = queue[idx];
    const isCurrent = idx === curIdx;
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = `upnext-item-btn${isCurrent ? " is-current" : ""}`;
    btn.title = `#${idx + 1}: ${item.display_name || item.filename}`;

    const box = document.createElement("div");
    box.className = "upnext-thumb-box";
    const sb = Array.isArray(item.storyboard_frames) ? item.storyboard_frames : [];
    const thumbUrl = item.media_type === "image"
      ? `/media/${item.id}`
      : ((item.has_thumbnail && item.thumbnail_url) ? item.thumbnail_url : (sb[0]?.url || ""));

    if (thumbUrl) {
      const img = document.createElement("img");
      img.src = thumbUrl;
      img.alt = "";
      img.loading = "lazy";
      box.append(img);
    } else {
      box.textContent = item.media_type === "video" ? "🎬" : "🖼";
    }

    const cap = document.createElement("span");
    cap.className = "upnext-caption";
    cap.textContent = `${idx + 1}. ${item.display_name || item.filename}`;

    btn.append(box, cap);
    btn.addEventListener("click", async () => {
      if (idx === state.queueIndex) return;
      state.queueIndex = idx;
      await loadMedia(item.id);
    });
    el.queueUpNextStrip.append(btn);
  }
}
