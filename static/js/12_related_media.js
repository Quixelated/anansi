/* static/js/12_related_media.js — Live Related Media Preview & Click-to-Play Popover Mini-Player (Feature F-52) */
"use strict";

function syncRelatedModeButtons() {
  const mode = state.relatedMedia.matchMode || "all_or_some";
  [
    { key: "all_or_some", btn: el.relatedModeAllSomeBtn },
    { key: "all", btn: el.relatedModeAllBtn },
    { key: "some_only", btn: el.relatedModeSomeBtn },
  ].forEach(({ key, btn }) => {
    if (!btn) return;
    const active = key === mode;
    btn.classList.toggle("is-active", active);
    btn.setAttribute("aria-pressed", String(active));
  });
}

async function setRelatedMatchMode(nextMode) {
  state.relatedMedia.matchMode = nextMode;
  syncRelatedModeButtons();
  await loadRelatedMediaPreview();
}

async function previewCandidateTagRelatedMedia(tagId) {
  state.relatedMedia.previewTagId = Number(tagId);
  await loadRelatedMediaPreview();
}

async function clearCandidateTagPreview() {
  state.relatedMedia.previewTagId = null;
  await loadRelatedMediaPreview();
}

function getEffectiveRelatedQueryTagIds() {
  if (state.relatedMedia.previewTagId !== null) {
    return [Number(state.relatedMedia.previewTagId)];
  }
  const applied = Array.isArray(state.currentMedia?.tags) ? state.currentMedia.tags : [];
  return applied.map((t) => Number(t.id)).filter((n) => n > 0);
}

async function loadRelatedMediaPreview() {
  if (!el.relatedMediaPanel || !el.relatedMediaGrid) return;
  syncRelatedModeButtons();

  const previewTid = state.relatedMedia.previewTagId;
  if (previewTid !== null) {
    const pTag = state.tags.find((t) => Number(t.id) === Number(previewTid));
    el.relatedPreviewTagBanner.hidden = false;
    el.relatedPreviewTagText.textContent = pTag
      ? `👁 Previewing tag “${pTag.name}”`
      : `👁 Previewing tag #${previewTid}`;
  } else {
    el.relatedPreviewTagBanner.hidden = true;
  }

  const tagIds = getEffectiveRelatedQueryTagIds();
  if (tagIds.length === 0) {
    state.relatedMedia.items = [];
    state.relatedMedia.exactCount = 0;
    state.relatedMedia.partialCount = 0;
    el.relatedMediaCountBadge.textContent = "0";
    el.relatedMediaSummary.textContent = "Apply a tag above (or click 👁 on any tag) to see existing media with matching tags.";
    el.relatedMediaGrid.replaceChildren();
    return;
  }

  const seq = ++state.relatedMedia.reqSeq;
  const prevOpenId = (
    el.relatedMiniPlayerPopover &&
    !el.relatedMiniPlayerPopover.hidden &&
    state.relatedMedia.miniIndex >= 0 &&
    state.relatedMedia.items[state.relatedMedia.miniIndex]
  ) ? state.relatedMedia.items[state.relatedMedia.miniIndex].id : null;

  const qp = new URLSearchParams({
    tag_ids: tagIds.join(","),
    match_mode: state.relatedMedia.matchMode || "all_or_some",
    limit: "24",
  });
  if (state.currentMedia?.id) {
    qp.set("exclude_id", String(state.currentMedia.id));
  }
  const cid = activeCatalogQueryParam();
  if (cid) qp.set("catalog_id", cid);

  try {
    const res = await api(`/api/media/related?${qp.toString()}`);
    if (seq !== state.relatedMedia.reqSeq) return;

    state.relatedMedia.items = res.items || [];
    state.relatedMedia.exactCount = Number(res.exact_count || 0);
    state.relatedMedia.partialCount = Number(res.partial_count || 0);
    el.relatedMediaCountBadge.textContent = String(res.total_matching || 0);

    if (prevOpenId !== null) {
      const updatedIdx = state.relatedMedia.items.findIndex((it) => it.id === prevOpenId);
      state.relatedMedia.miniIndex = updatedIdx;
      if (updatedIdx >= 0) {
        syncMiniPlayerHeaderAndCompare(state.relatedMedia.items[updatedIdx], updatedIdx);
      }
    }

    if (res.total_matching === 0) {
      el.relatedMediaSummary.textContent = previewTid !== null
        ? "No other active media files have this tag yet."
        : "No other files share these tags yet — this will be the first example.";
    } else if (tagIds.length === 1) {
      el.relatedMediaSummary.textContent = `${res.exact_count.toLocaleString()} sibling file(s) share this tag. Hover to scrub · click to play.`;
    } else {
      el.relatedMediaSummary.textContent = `${res.exact_count.toLocaleString()} meet all ${tagIds.length} tags · ${res.partial_count.toLocaleString()} meet some tags. Hover to scrub · click to play.`;
    }

    renderRelatedMediaGrid();
  } catch (err) {
    if (seq === state.relatedMedia.reqSeq) {
      el.relatedMediaSummary.textContent = err.message;
    }
  }
}

function handleRelatedMediaCardClick(index) {
  openRelatedMiniPlayer(index);
}

function renderRelatedMediaGrid() {
  if (!el.relatedMediaGrid) return;
  el.relatedMediaGrid.replaceChildren();
  const items = state.relatedMedia.items || [];

  if (items.length === 0 && getEffectiveRelatedQueryTagIds().length > 0) {
    const emp = document.createElement("div");
    emp.className = "tag-list-empty";
    emp.textContent = state.relatedMedia.matchMode === "all" && state.relatedMedia.partialCount > 0
      ? `0 files meet all tags (${state.relatedMedia.partialCount} partial match(es) available under “All & Some”).`
      : "No matching sibling media in this filter mode.";
    el.relatedMediaGrid.append(emp);
    return;
  }

  const activeMiniId = (
    el.relatedMiniPlayerPopover &&
    !el.relatedMiniPlayerPopover.hidden &&
    state.relatedMedia.miniIndex >= 0 &&
    items[state.relatedMedia.miniIndex]
  ) ? items[state.relatedMedia.miniIndex].id : null;

  items.forEach((item, idx) => {
    const card = document.createElement("button");
    card.type = "button";
    card.className = `related-media-card${item.meets_all_tags ? " is-exact-match" : ""}${activeMiniId === item.id ? " is-playing-mini" : ""}`;
    card.title = `Click to play “${item.display_name || item.filename}” in Popover Mini-Player (${item.matched_tag_count}/${item.requested_tag_count} tags matched)`;
    card.addEventListener("click", () => handleRelatedMediaCardClick(idx));

    const thumbBox = document.createElement("div");
    thumbBox.className = "related-thumb-box";

    if (item.media_type === "image") {
      const img = document.createElement("img");
      img.src = `/media/${item.id}`;
      img.alt = "";
      img.loading = "lazy";
      thumbBox.append(img);
    } else {
      const sb = Array.isArray(item.storyboard_frames) ? item.storyboard_frames : [];
      const hasThumb = (item.has_thumbnail && item.thumbnail_url) || sb.length > 0;
      if (hasThumb) {
        const primaryUrl = item.has_thumbnail && item.thumbnail_url
          ? item.thumbnail_url
          : sb[Math.floor(sb.length / 2)].url;
        const img = document.createElement("img");
        img.src = primaryUrl;
        img.alt = "";
        img.loading = "lazy";
        thumbBox.append(img);
        if (typeof attachHoverThumbnailScrub === "function") {
          attachHoverThumbnailScrub(thumbBox, img, item, { showOverlay: true, compactBadge: true });
        }
      } else {
        const vid = document.createElement("video");
        vid.src = `/media/${item.id}#t=0.5`;
        vid.muted = true;
        vid.playsInline = true;
        vid.preload = "metadata";
        thumbBox.append(vid);
      }
    }

    const matchPill = document.createElement("span");
    matchPill.className = `related-match-pill${item.meets_all_tags ? " is-all" : ""}`;
    matchPill.textContent = item.meets_all_tags
      ? `✓ All ${item.matched_tag_count}/${item.requested_tag_count}`
      : `${item.matched_tag_count}/${item.requested_tag_count} tags`;
    thumbBox.append(matchPill);

    const playPill = document.createElement("span");
    playPill.className = "related-play-pill";
    playPill.textContent = activeMiniId === item.id
      ? "● Playing"
      : (item.media_type === "video" ? "▶ Play" : "🔍 View");
    thumbBox.append(playPill);

    const body = document.createElement("div");
    body.className = "related-card-body";
    const title = document.createElement("div");
    title.className = "related-card-title";
    title.textContent = item.display_name || item.filename;
    const tagNames = (item.tags || []).map((t) => t.name).join(", ");
    const sub = document.createElement("div");
    sub.className = "related-card-tags";
    sub.textContent = tagNames || "—";
    body.append(title, sub);

    card.append(thumbBox, body);
    el.relatedMediaGrid.append(card);
  });
}

// -------------------------------------------------------------------------
// Feature F-52 Part 2 (US-52.3) & Feature F-66 (US-66.1):
// Universal Quick Preview & Bidirectional Add (＋) / Remove (×) Tag Popup Modal
// -------------------------------------------------------------------------

function mountMediaIntoQuickModalStage(item, { seekSec = null } = {}) {
  const prevVid = el.miniPlayerStage?.querySelector("video");
  if (prevVid) {
    prevVid.pause();
    prevVid.removeAttribute("src");
    prevVid.load();
  }
  if (state.currentVideo && !state.currentVideo.paused) {
    state.currentVideo.pause();
  }

  el.miniPlayerStage.replaceChildren();
  el.miniPlayerStoryboardBar.replaceChildren();
  el.miniPlayerStoryboardBar.hidden = true;

  if (item.media_type === "video") {
    const vid = document.createElement("video");
    vid.controls = true;
    vid.autoplay = true;
    vid.loop = true;
    vid.playsInline = true;
    vid.muted = Boolean(state.config.muted);
    vid.playbackRate = Number(state.config.playback_rate || 1);
    if (seekSec !== null && seekSec !== undefined && Number.isFinite(Number(seekSec))) {
      const targetSec = Math.max(0, Number(seekSec));
      vid.addEventListener("loadedmetadata", () => {
        vid.currentTime = Number.isFinite(vid.duration)
          ? Math.min(targetSec, Math.max(0, vid.duration - 0.05))
          : targetSec;
      }, { once: true });
    }
    vid.src = `/media/${item.id}`;
    vid.setAttribute("aria-label", `Quick video preview: ${item.display_name || item.filename}`);
    el.miniPlayerStage.append(vid);
    const playPromise = vid.play();
    if (playPromise && typeof playPromise.catch === "function") {
      playPromise.catch(() => {});
    }

    const sbFrames = Array.isArray(item.storyboard_frames) ? item.storyboard_frames : [];
    if (sbFrames.length > 1) {
      el.miniPlayerStoryboardBar.hidden = false;
      sbFrames.forEach((fr) => {
        const jumpBtn = document.createElement("button");
        jumpBtn.type = "button";
        jumpBtn.className = "mini-sb-jump-btn";
        jumpBtn.textContent = `⏱ ${formatTimecode(fr.frame_sec)}`;
        jumpBtn.title = `Jump preview to ${formatTimecode(fr.frame_sec)}`;
        jumpBtn.addEventListener("click", () => {
          vid.currentTime = Number(fr.frame_sec) || 0;
        });
        el.miniPlayerStoryboardBar.append(jumpBtn);
      });
    }
  } else {
    const img = document.createElement("img");
    img.src = `/media/${item.id}`;
    img.alt = item.display_name || item.filename;
    el.miniPlayerStage.append(img);
  }
}

function syncMiniPlayerHeaderAndCompare(item, index, listLen = null) {
  const effectiveLen = listLen !== null ? listLen : (state.relatedMedia.quickModalList?.length || state.relatedMedia.items?.length || 1);
  if (item.matched_tag_count !== undefined && item.requested_tag_count !== undefined) {
    el.miniPlayerMatchBadge.className = `rename-status-pill ${item.meets_all_tags ? "is-synced" : "is-pending"}`;
    el.miniPlayerMatchBadge.textContent = item.meets_all_tags
      ? `✓ Meets All (${item.matched_tag_count}/${item.requested_tag_count})`
      : `Partial (${item.matched_tag_count}/${item.requested_tag_count} tags)`;
  } else {
    const tCnt = Array.isArray(item.tags) ? item.tags.length : 0;
    el.miniPlayerMatchBadge.className = `rename-status-pill ${tCnt > 0 ? "is-synced" : ""}`;
    el.miniPlayerMatchBadge.textContent = `🏷 ${tCnt} ${tCnt === 1 ? "tag" : "tags"}`;
  }

  el.miniPlayerPosLabel.textContent = index >= 0 ? `${index + 1} / ${Math.max(1, effectiveLen)}` : "QUICK TAGS";
  el.miniPlayerTitle.textContent = `${item.media_type === "video" ? "🎬" : "🖼"} ${item.display_name || item.filename}`;
  setButtonDisabled(el.miniPlayerPrevBtn, index <= 0);
  setButtonDisabled(el.miniPlayerNextBtn, index < 0 || index >= effectiveLen - 1);

  const catTxt = item.catalog_name ? `📚 ${item.catalog_name} · ` : "";
  const folderTxt = item.parent_folder ? `📁 ${item.parent_folder} · ` : "";
  el.miniPlayerMetaLine.textContent = `${catTxt}${folderTxt}${item.extension || ""} · ${humanBytes(item.size_bytes || 0)}`;

  renderMiniPlayerTagComparison(item);
  renderMiniPlayerDirectTagsEditor(item);
}

function openRelatedMiniPlayer(index) {
  const items = state.relatedMedia.items || [];
  if (!el.relatedMiniPlayerPopover || index < 0 || index >= items.length) return;

  state.relatedMedia.miniIndex = index;
  state.relatedMedia.quickModalList = items;
  state.relatedMedia.quickModalIndex = index;
  state.relatedMedia.quickModalSource = "related";
  const item = items[index];
  state.relatedMedia.quickModalItem = item;

  if (el.miniPlayerDirectTagsSection) el.miniPlayerDirectTagsSection.hidden = false;
  if (el.miniPlayerTagOmniInput) el.miniPlayerTagOmniInput.value = "";
  el.relatedMiniPlayerPopover.hidden = false;
  syncMiniPlayerHeaderAndCompare(item, index, items.length);
  mountMediaIntoQuickModalStage(item);
  renderRelatedMediaGrid();

  api("/api/user-history/related-preview", {
    method: "POST",
    body: {
      media_id: item.id,
      matched_tag_count: item.matched_tag_count,
      requested_tag_count: item.requested_tag_count,
    },
  }).catch(() => {});
}

async function openQuickMediaTagModal(itemOrId, {
  list = null,
  index = -1,
  source = "card",
  seekSec = null,
} = {}) {
  if (!el.relatedMiniPlayerPopover || !itemOrId) return;

  const mediaId = typeof itemOrId === "object" ? Number(itemOrId.id || itemOrId.media_id) : Number(itemOrId);
  if (!mediaId) return;

  state.relatedMedia.miniIndex = -1;
  state.relatedMedia.quickModalSource = source;

  const listArr = Array.isArray(list) && list.length > 0 ? list : (typeof itemOrId === "object" ? [itemOrId] : []);
  const resolvedIdx = index >= 0 ? index : listArr.findIndex((x) => Number(x.id || x.media_id) === mediaId);
  state.relatedMedia.quickModalList = listArr;
  state.relatedMedia.quickModalIndex = resolvedIdx;

  // Mount immediately if object metadata is already available, then fetch authoritative tags & storyboards
  let fullItem = typeof itemOrId === "object" && itemOrId.filename ? { ...itemOrId, id: mediaId } : null;
  if (el.miniPlayerDirectTagsSection) el.miniPlayerDirectTagsSection.hidden = false;
  if (el.miniPlayerTagOmniInput) el.miniPlayerTagOmniInput.value = "";

  try {
    const fetched = await api(`/api/media/${mediaId}`);
    fullItem = { ...(fullItem || {}), ...fetched };
  } catch (err) {
    if (!fullItem) {
      showToast(err.message, true);
      return;
    }
  }

  state.relatedMedia.quickModalItem = fullItem;
  if (resolvedIdx >= 0 && state.relatedMedia.quickModalList[resolvedIdx]) {
    Object.assign(state.relatedMedia.quickModalList[resolvedIdx], { tags: fullItem.tags });
  }

  el.relatedMiniPlayerPopover.hidden = false;
  syncMiniPlayerHeaderAndCompare(fullItem, resolvedIdx, Math.max(1, listArr.length));
  mountMediaIntoQuickModalStage(fullItem, { seekSec });
}

function syncUpdatedTagsAcrossClientCaches(mediaId, updatedTags, renamePlan = null) {
  const mid = Number(mediaId);
  if (state.relatedMedia.quickModalItem && Number(state.relatedMedia.quickModalItem.id) === mid) {
    state.relatedMedia.quickModalItem.tags = updatedTags;
  }
  [
    state.relatedMedia.items,
    state.relatedMedia.quickModalList,
    state.library.items,
    state.queue,
  ].forEach((arr) => {
    if (!Array.isArray(arr)) return;
    arr.forEach((it) => {
      if (it && Number(it.id) === mid) {
        it.tags = updatedTags;
        if (renamePlan) it.rename_plan = renamePlan;
      }
    });
  });

  if (state.currentMedia && Number(state.currentMedia.id) === mid) {
    state.currentMedia.tags = updatedTags;
    if (renamePlan) state.currentMedia.rename_plan = renamePlan;
    renderMediaCaptionAndRenameBar(state.currentMedia);
    renderTagList();
    if (typeof syncReviewInspectorBadges === "function") syncReviewInspectorBadges(state.currentMedia);
  }
}

async function toggleModalTargetMediaTag(targetMediaId, tagId, assigned) {
  const mid = Number(targetMediaId);
  const tid = Number(tagId);
  if (!mid || !tid) return;

  // If editing the active Review Studio file itself, delegate to toggleTag() for full stage sync
  if (state.currentMedia && Number(state.currentMedia.id) === mid) {
    await toggleTag(tid, assigned);
    if (state.relatedMedia.quickModalItem && Number(state.relatedMedia.quickModalItem.id) === mid) {
      state.relatedMedia.quickModalItem.tags = [...(state.currentMedia.tags || [])];
    }
    refreshOpenMiniPlayerComparison();
    return;
  }

  const tagObj = (state.tags || []).find((t) => Number(t.id) === tid);
  try {
    const result = await api(`/api/media/${mid}/tags`, {
      method: "POST",
      body: { tag_id: tid, assigned: Boolean(assigned) },
    });
    const nextTags = Array.isArray(result.tags) ? result.tags : [];
    syncUpdatedTagsAcrossClientCaches(mid, nextTags, result.rename_plan || null);

    const extraCnt = Array.isArray(result.changes) ? Math.max(0, result.changes.length - 1) : 0;
    const tLabel = tagObj ? tagObj.name : `Tag #${tid}`;
    if (assigned) {
      showToast(extraCnt > 0 ? `Added “${tLabel}” (+${extraCnt} parent tag${extraCnt === 1 ? "" : "s"})` : `Added “${tLabel}”`);
    } else {
      showToast(extraCnt > 0 ? `Removed “${tLabel}” (−${extraCnt} child tag${extraCnt === 1 ? "" : "s"})` : `Removed “${tLabel}”`);
    }

    await Promise.all([refreshStats(), loadTags(), refreshHistoryButtons()]);
    if (state.pageView === "library") renderLibraryGrid(state.library.items);
    else if (state.pageView === "collections") loadCollections().catch(() => {});
    else if (state.pageView === "weaver" && typeof loadAnansiWeaverGraph === "function") await loadAnansiWeaverGraph({ preserveViewport: true });
    else if (state.pageView === "assign" && state.currentMedia) loadRelatedMediaPreview();

    refreshOpenMiniPlayerComparison();
  } catch (err) {
    showToast(err.message, true);
  }
}

function renderMiniPlayerTagComparison(siblingItem) {
  if (!el.miniPlayerTagsCompare) return;
  el.miniPlayerTagsCompare.replaceChildren();
  if (!siblingItem || !state.currentMedia || Number(state.currentMedia.id) === Number(siblingItem.id) || state.pageView !== "assign") {
    el.miniPlayerTagsCompare.hidden = true;
    return;
  }

  const currentTags = Array.isArray(state.currentMedia?.tags) ? state.currentMedia.tags : [];
  const currentTagIds = new Set(currentTags.map((t) => Number(t.id)));
  const sibTags = Array.isArray(siblingItem.tags) ? siblingItem.tags : [];
  const sibTagIds = new Set(sibTags.map((t) => Number(t.id)));

  const shared = sibTags.filter((t) => currentTagIds.has(Number(t.id)));
  const extraOnSibling = sibTags.filter((t) => !currentTagIds.has(Number(t.id)));
  const missingOnSibling = currentTags.filter((t) => !sibTagIds.has(Number(t.id)));

  if (shared.length === 0 && extraOnSibling.length === 0 && missingOnSibling.length === 0) {
    el.miniPlayerTagsCompare.hidden = true;
    return;
  }
  el.miniPlayerTagsCompare.hidden = false;

  // 1. Shared on active stage & previewed: interactive button to REMOVE (×) from active stage file!
  if (shared.length > 0) {
    const row = document.createElement("div");
    row.className = "mini-compare-row";
    const lbl = document.createElement("span");
    lbl.className = "mini-compare-label";
    lbl.textContent = "Shared (× remove from stage):";
    row.append(lbl);
    shared.forEach((t) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "mini-shared-remove-btn";
      btn.title = `Remove “${t.name}” from your active stage file`;
      btn.textContent = `✓ ${t.name} ×`;
      btn.addEventListener("click", async () => {
        await toggleTag(t.id, false);
        refreshOpenMiniPlayerComparison();
      });
      row.append(btn);
    });
    el.miniPlayerTagsCompare.append(row);
  }

  // 2. Only on active stage file: interactive button to REMOVE (×) from active stage file!
  if (missingOnSibling.length > 0) {
    const row = document.createElement("div");
    row.className = "mini-compare-row";
    const lbl = document.createElement("span");
    lbl.className = "mini-compare-label";
    lbl.textContent = "Only on stage (× remove):";
    row.append(lbl);
    missingOnSibling.forEach((t) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "mini-remove-tag-btn";
      btn.title = `Remove “${t.name}” from your active stage file`;
      btn.textContent = `${t.name} ×`;
      btn.addEventListener("click", async () => {
        await toggleTag(t.id, false);
        refreshOpenMiniPlayerComparison();
      });
      row.append(btn);
    });
    el.miniPlayerTagsCompare.append(row);
  }

  // 3. Also on previewed sibling: interactive button to ADD (＋) onto active stage file!
  if (extraOnSibling.length > 0) {
    const row = document.createElement("div");
    row.className = "mini-compare-row";
    const lbl = document.createElement("span");
    lbl.className = "mini-compare-label";
    lbl.textContent = "Also here (＋ add to stage):";
    row.append(lbl);
    extraOnSibling.forEach((t) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "mini-apply-tag-btn";
      btn.textContent = `＋ ${t.name}`;
      btn.title = `Apply “${t.name}” to your active stage file`;
      btn.addEventListener("click", async () => {
        await toggleTag(t.id, true);
        refreshOpenMiniPlayerComparison();
      });
      row.append(btn);
    });
    el.miniPlayerTagsCompare.append(row);
  }
}

function renderMiniPlayerDirectTagsEditor(targetItem = state.relatedMedia.quickModalItem) {
  if (!el.miniPlayerDirectTagsSection) return;
  if (!targetItem || !targetItem.id) {
    el.miniPlayerDirectTagsSection.hidden = true;
    return;
  }
  el.miniPlayerDirectTagsSection.hidden = false;

  const applied = Array.isArray(targetItem.tags) ? targetItem.tags : [];
  const appliedIds = new Set(applied.map((t) => Number(t.id)));
  if (el.miniPlayerDirectTagsCount) {
    el.miniPlayerDirectTagsCount.textContent = String(applied.length);
  }
  if (el.miniPlayerDirectTagsHeading) {
    const isCurrentStage = state.currentMedia && Number(state.currentMedia.id) === Number(targetItem.id);
    el.miniPlayerDirectTagsHeading.textContent = isCurrentStage
      ? "TAGS ON ACTIVE STAGE FILE · CLICK × TO REMOVE"
      : "TAGS ON THIS PREVIEWED FILE · CLICK × TO REMOVE";
  }

  if (el.miniPlayerAppliedTagsList) {
    el.miniPlayerAppliedTagsList.replaceChildren();
    if (applied.length === 0) {
      const emp = document.createElement("span");
      emp.className = "media-path";
      emp.textContent = "No tags applied yet — click ＋ below or type a tag name.";
      el.miniPlayerAppliedTagsList.append(emp);
    } else {
      applied.forEach((t) => {
        const rmBtn = document.createElement("button");
        rmBtn.type = "button";
        rmBtn.className = "mini-remove-tag-btn";
        rmBtn.title = `Remove “${t.name}” from ${targetItem.display_name || targetItem.filename}`;
        rmBtn.setAttribute("aria-label", `Remove tag ${t.name}`);
        const txt = document.createElement("span");
        txt.textContent = `🏷 ${t.name}`;
        const xSpan = document.createElement("span");
        xSpan.className = "mini-x-glyph";
        xSpan.setAttribute("aria-hidden", "true");
        xSpan.textContent = "×";
        rmBtn.append(txt, xSpan);
        rmBtn.addEventListener("click", () => toggleModalTargetMediaTag(targetItem.id, t.id, false));
        el.miniPlayerAppliedTagsList.append(rmBtn);
      });
    }
  }

  renderMiniPlayerQuickAddSuggestions(targetItem, appliedIds);
  if (typeof renderMiniPlayerRelationshipsSection === "function") renderMiniPlayerRelationshipsSection(targetItem);
}

function renderMiniPlayerQuickAddSuggestions(
  targetItem = state.relatedMedia.quickModalItem,
  appliedIds = new Set((targetItem?.tags || []).map((t) => Number(t.id))),
) {
  if (!el.miniPlayerQuickAddChips || !targetItem) return;
  el.miniPlayerQuickAddChips.replaceChildren();
  const q = (el.miniPlayerTagOmniInput?.value || "").trim().toLocaleLowerCase();

  const allAvailable = sortTagsArray(state.tags || []).filter((t) => {
    if (t.is_system || appliedIds.has(Number(t.id))) return false;
    if (!q) return true;
    return (
      t.name.toLocaleLowerCase().includes(q) ||
      String(t.full_path || "").toLocaleLowerCase().includes(q) ||
      String(t.abbreviation || "").toLocaleLowerCase().includes(q)
    );
  });

  const availRels = allAvailable.filter((t) => Boolean(t.is_relationship));
  const collapseModalRels = Boolean(state.config.collapse_relationship_tags && !q && availRels.length > 0);
  const available = collapseModalRels
    ? allAvailable.filter((t) => !t.is_relationship)
    : allAvailable;

  if (collapseModalRels) {
    const expandRelChip = document.createElement("button");
    expandRelChip.type = "button";
    expandRelChip.className = "mini-apply-tag-btn";
    expandRelChip.textContent = `▸ 🤝 Relationships (${availRels.length})`;
    expandRelChip.title = `Expand ${availRels.length} Relationship (Rel-*) tags`;
    expandRelChip.addEventListener("click", () => {
      if (typeof toggleCollapseRelationshipTags === "function") {
        toggleCollapseRelationshipTags(false);
      }
    });
    el.miniPlayerQuickAddChips.append(expandRelChip);
  }

  available.slice(0, 14).forEach((t) => {
    const addBtn = document.createElement("button");
    addBtn.type = "button";
    addBtn.className = "mini-apply-tag-btn";
    addBtn.textContent = `＋ ${t.name}`;
    addBtn.title = `Add “${t.full_path || t.name}” to ${targetItem.display_name || targetItem.filename}`;
    addBtn.addEventListener("click", async () => {
      if (el.miniPlayerTagOmniInput) el.miniPlayerTagOmniInput.value = "";
      await toggleModalTargetMediaTag(targetItem.id, t.id, true);
    });
    el.miniPlayerQuickAddChips.append(addBtn);
  });
}

async function submitMiniPlayerTagOmniForm(ev) {
  if (ev) ev.preventDefault();
  const targetItem = state.relatedMedia.quickModalItem;
  if (!targetItem || !targetItem.id) return;
  const rawName = (el.miniPlayerTagOmniInput?.value || "").trim();
  if (!rawName) return;

  const exactMatch = (state.tags || []).find(
    (t) => t.name.toLocaleLowerCase() === rawName.toLocaleLowerCase(),
  );
  if (exactMatch) {
    const isApplied = (targetItem.tags || []).some((t) => Number(t.id) === Number(exactMatch.id));
    el.miniPlayerTagOmniInput.value = "";
    if (isApplied) {
      showToast(`“${exactMatch.name}” is already applied — click × on its pill above to remove.`);
      renderMiniPlayerDirectTagsEditor(targetItem);
      return;
    }
    await toggleModalTargetMediaTag(targetItem.id, exactMatch.id, true);
    return;
  }

  try {
    const created = await api("/api/tags", {
      method: "POST",
      body: { name: rawName },
    });
    el.miniPlayerTagOmniInput.value = "";
    await loadTags();
    await toggleModalTargetMediaTag(targetItem.id, created.id, true);
  } catch (err) {
    showToast(err.message, true);
  }
}

async function refreshOpenMiniPlayerFromServer() {
  if (!el.relatedMiniPlayerPopover || el.relatedMiniPlayerPopover.hidden) return;
  const target = state.relatedMedia.quickModalItem;
  if (!target || !target.id) return;
  try {
    const fresh = await api(`/api/media/${target.id}`);
    Object.assign(target, fresh);
    syncUpdatedTagsAcrossClientCaches(target.id, fresh.tags || [], fresh.rename_plan || null);
    refreshOpenMiniPlayerComparison();
  } catch {
    // Non-fatal
  }
}

function refreshOpenMiniPlayerComparison() {
  if (!el.relatedMiniPlayerPopover || el.relatedMiniPlayerPopover.hidden) return;
  const target = state.relatedMedia.quickModalItem || state.relatedMedia.items?.[state.relatedMedia.miniIndex];
  if (!target) return;
  const idx = state.relatedMedia.miniIndex >= 0
    ? state.relatedMedia.miniIndex
    : state.relatedMedia.quickModalIndex;
  const listLen = state.relatedMedia.miniIndex >= 0
    ? (state.relatedMedia.items?.length || 1)
    : (state.relatedMedia.quickModalList?.length || 1);
  syncMiniPlayerHeaderAndCompare(target, idx, listLen);
}

function stepRelatedMiniPlayer(delta) {
  if (state.relatedMedia.miniIndex >= 0) {
    const items = state.relatedMedia.items || [];
    const next = state.relatedMedia.miniIndex + delta;
    if (next >= 0 && next < items.length) {
      openRelatedMiniPlayer(next);
    }
    return;
  }
  const qList = state.relatedMedia.quickModalList || [];
  const nextIdx = state.relatedMedia.quickModalIndex + delta;
  if (nextIdx >= 0 && nextIdx < qList.length) {
    openQuickMediaTagModal(qList[nextIdx], {
      list: qList,
      index: nextIdx,
      source: state.relatedMedia.quickModalSource,
    });
  }
}

function closeRelatedMiniPlayer() {
  if (!el.relatedMiniPlayerPopover || el.relatedMiniPlayerPopover.hidden) return;
  const activeVid = el.miniPlayerStage?.querySelector("video");
  if (activeVid) {
    activeVid.pause();
    activeVid.removeAttribute("src");
    activeVid.load();
  }
  el.miniPlayerStage.replaceChildren();
  el.miniPlayerStoryboardBar.replaceChildren();
  el.miniPlayerStoryboardBar.hidden = true;
  el.relatedMiniPlayerPopover.hidden = true;
  state.relatedMedia.miniIndex = -1;
  state.relatedMedia.quickModalItem = null;
  state.relatedMedia.quickModalList = [];
  state.relatedMedia.quickModalIndex = -1;
  renderRelatedMediaGrid();
}
