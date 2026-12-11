/* static/js/14_video_duplicates.js — Perceptual Video Duplicate Cards, Side-by-Side Sync Compare Studio & Granular Manual Resolution (Feature F-56) */
"use strict";

function syncDuplicatesToolbarMode() {
  if (!el.dupModeSelect) return;
  const isPerceptual = el.dupModeSelect.value === "perceptual_video";
  if (el.dupPerceptualControlsWrap) {
    el.dupPerceptualControlsWrap.hidden = !isPerceptual;
  }
  if (el.dupTypeFilter) {
    el.dupTypeFilter.hidden = isPerceptual;
  }
  if (el.dupMinSimilarityRange && el.dupMinSimilarityValue) {
    el.dupMinSimilarityRange.value = String(state.duplicates.minSimilarity || 85);
    el.dupMinSimilarityValue.textContent = `${el.dupMinSimilarityRange.value}%`;
  }
  if (el.dupIncludeSubclipsCheck) {
    el.dupIncludeSubclipsCheck.checked = state.duplicates.includeSubclips !== false;
  }
}

function getGroupKeepSet(grp) {
  const key = grp.group_key;
  const validIds = new Set((grp.items || []).map((it) => Number(it.id)));
  let setObj = state.duplicates.selectedKeepByGroup.get(key);
  if (setObj) {
    const pruned = new Set([...setObj].filter((id) => validIds.has(id)));
    if (pruned.size > 0 || setObj.size === 0) {
      state.duplicates.selectedKeepByGroup.set(key, pruned);
      return pruned;
    }
  }
  const initial = new Set();
  if (grp.recommended_keep_id && validIds.has(Number(grp.recommended_keep_id))) {
    initial.add(Number(grp.recommended_keep_id));
  } else if (grp.items && grp.items.length > 0) {
    initial.add(Number(grp.items[0].id));
  }
  state.duplicates.selectedKeepByGroup.set(key, initial);
  return initial;
}

function computeGroupWinnerStats(items) {
  let maxPixels = 0;
  let maxDuration = 0;
  let maxBitrate = 0;
  (items || []).forEach((it) => {
    const px = (Number(it.video_width) || 0) * (Number(it.video_height) || 0);
    if (px > maxPixels) maxPixels = px;
    const dur = Number(it.duration_sec) || 0;
    if (dur > maxDuration) maxDuration = dur;
    const br = Number(it.video_bitrate_kbps) || 0;
    if (br > maxBitrate) maxBitrate = br;
  });
  return { maxPixels, maxDuration, maxBitrate };
}

function formatBitrateLabel(kbps) {
  const n = Number(kbps) || 0;
  if (n <= 0) return "";
  if (n >= 1000) return `${(n / 1000).toFixed(1)} Mbps`;
  return `${Math.round(n)} kbps`;
}

async function copyLocalFilePathToClipboard(filePath) {
  const text = String(filePath || "").trim();
  if (!text) return;
  try {
    if (navigator.clipboard && typeof navigator.clipboard.writeText === "function") {
      await navigator.clipboard.writeText(text);
    } else {
      const ta = document.createElement("textarea");
      ta.value = text;
      ta.setAttribute("readonly", "readonly");
      ta.className = "sr-only";
      document.body.append(ta);
      ta.select();
      document.execCommand("copy");
      ta.remove();
    }
    showToast(`Copied local path: ${text}`);
  } catch {
    showToast("Could not copy path automatically — select path text manually.", true);
  }
}

function buildTimeOffsetsPayloadForGroup(grp) {
  const offsets = {};
  (grp?.items || []).forEach((it) => {
    if (typeof it.time_offset_sec === "number" && Number.isFinite(it.time_offset_sec)) {
      offsets[String(it.id)] = it.time_offset_sec;
    }
  });
  return offsets;
}

async function resolveDuplicateMultiKeep({
  keepMediaIds = [],
  recycleMediaIds = [],
  recycleAll = false,
  mergeMetadata = Boolean(el.dupMergeMetaCheck?.checked),
  groupObj = null,
  fromModal = false,
} = {}) {
  const cleanKeep = [...new Set((keepMediaIds || []).map(Number).filter((n) => n > 0))];
  const keepSet = new Set(cleanKeep);
  const cleanRecycle = [...new Set((recycleMediaIds || []).map(Number).filter((n) => n > 0 && !keepSet.has(n)))];

  if (!recycleAll && cleanKeep.length === 0) {
    showToast("Check at least one copy to keep, or use “Recycle All…”.", true);
    return false;
  }
  if (cleanRecycle.length === 0) {
    showToast("Uncheck at least one duplicate copy to send to the Recycle Bin, or use “Not Duplicate”.", true);
    return false;
  }

  try {
    const res = await api("/api/duplicates/resolve", {
      method: "POST",
      body: {
        keep_media_ids: cleanKeep,
        recycle_media_ids: cleanRecycle,
        recycle_all: Boolean(recycleAll),
        merge_metadata: Boolean(mergeMetadata),
        time_offsets: buildTimeOffsetsPayloadForGroup(groupObj),
        mode: el.dupModeSelect ? el.dupModeSelect.value : "manual",
      },
    });
    const mergeParts = [];
    if (res.merged_tags_added > 0) mergeParts.push(`+${res.merged_tags_added} tag(s)`);
    if (res.merged_comments_added > 0) mergeParts.push(`+${res.merged_comments_added} comment(s)`);
    const mergeNote = mergeParts.length ? ` (merged ${mergeParts.join(", ")})` : "";

    showToast(
      `Moved ${res.recycled_count} copy/copies (${humanBytes(res.freed_active_bytes)}) to Recycle Bin${mergeNote}.`,
    );

    const prevIndex = fromModal ? getActiveCompareGroupIndex() : -1;
    await Promise.all([refreshStats(), loadTags(), loadDuplicates()]);
    if (state.currentMedia && cleanRecycle.includes(state.currentMedia.id)) {
      await loadQueue(null);
    }
    if (fromModal) {
      advanceOrCloseCompareAfterResolution(prevIndex);
    }
    return true;
  } catch (err) {
    showToast(err.message, true);
    return false;
  }
}

function requestRecycleAllInDuplicateGroup(grp, { fromModal = false, triggerEl = null, subsetIds = null } = {}) {
  const targetIds = Array.isArray(subsetIds) && subsetIds.length > 0
    ? subsetIds.map(Number)
    : (grp.items || []).map((it) => Number(it.id));
  if (!targetIds.length) return;

  openConfirmModal({
    title: `Move all ${targetIds.length} copies to the Recycle Bin?`,
    description: `All ${targetIds.length} files will be moved safely to your local Recycle Bin (.anansi_recycle) with tags, favorites, reactions, and comments preserved. Nothing is permanently deleted from disk unless you manually empty the Recycle Bin.`,
    confirmLabel: `Move ${targetIds.length} to Recycle Bin`,
    triggerEl,
    onConfirm: async () => {
      await resolveDuplicateMultiKeep({
        keepMediaIds: [],
        recycleMediaIds: targetIds,
        recycleAll: true,
        mergeMetadata: false,
        groupObj: grp,
        fromModal,
      });
    },
  });
}

async function dismissDuplicatePairOrGroup(mediaIds, { fromModal = false } = {}) {
  const cleanIds = [...new Set((mediaIds || []).map(Number).filter((n) => n > 0))];
  if (cleanIds.length < 2) return;
  try {
    const prevIndex = fromModal ? getActiveCompareGroupIndex() : -1;
    const res = await api("/api/duplicates/decision", {
      method: "POST",
      body: { action: "ignore", media_ids: cleanIds },
    });
    showToast(`Marked as Not Duplicate (${res.saved_count} pair relationship(s) saved).`);
    await loadDuplicates();
    if (fromModal) {
      advanceOrCloseCompareAfterResolution(prevIndex);
    }
  } catch (err) {
    showToast(err.message, true);
  }
}

// -------------------------------------------------------------------------
// Side-by-Side Video Comparison Studio Modal (US-56.2 & US-56.3)
// -------------------------------------------------------------------------

function getActiveCompareGroupIndex() {
  if (!state.videoCompare.groupKey) return -1;
  return (state.duplicates.groups || []).findIndex((g) => g.group_key === state.videoCompare.groupKey);
}

function getActiveCompareGroup() {
  const idx = getActiveCompareGroupIndex();
  return idx >= 0 ? state.duplicates.groups[idx] : null;
}

function getActiveComparePairEdge(grp, idA, idB) {
  if (!grp || !Array.isArray(grp.pair_details)) return null;
  const lo = Math.min(Number(idA), Number(idB));
  const hi = Math.max(Number(idA), Number(idB));
  return grp.pair_details.find((e) => Number(e.media_id_a) === lo && Number(e.media_id_b) === hi) || null;
}

function computeRelativeOffsetBFromA(grp, itemA, itemB) {
  if (!grp || !itemA || !itemB) return 0;
  const edge = getActiveComparePairEdge(grp, itemA.id, itemB.id);
  if (edge && edge.short_media_id) {
    // edge.time_offset_sec > 0 means short clip starts at +offset inside long clip:
    // t_long = t_short + offset -> t_B - t_A:
    // If A is long and B is short: t_B = t_A - offset -> offsetInput = -offset
    // If A is short and B is long: t_B = t_A + offset -> offsetInput = +offset
    const off = Number(edge.time_offset_sec) || 0;
    if (Number(edge.short_media_id) === Number(itemA.id)) return Number(off.toFixed(2));
    if (Number(edge.short_media_id) === Number(itemB.id)) return Number((-off).toFixed(2));
  }
  const offA = Number(itemA.time_offset_sec) || 0;
  const offB = Number(itemB.time_offset_sec) || 0;
  return Number((offA - offB).toFixed(2));
}

function releaseCompareVideoElement(videoEl) {
  if (!videoEl) return;
  try {
    videoEl.pause();
    videoEl.removeAttribute("src");
    videoEl.load();
  } catch {}
}

function closeVideoCompareModal() {
  if (!el.videoCompareModal || el.videoCompareModal.hidden) return;
  releaseCompareVideoElement(el.vidCmpVideoA);
  releaseCompareVideoElement(el.vidCmpVideoB);
  el.videoCompareModal.hidden = true;
  state.videoCompare.open = false;
  state.videoCompare.groupKey = null;
  state.videoCompare.idA = null;
  state.videoCompare.idB = null;
  if (state.videoCompare.returnFocus && typeof state.videoCompare.returnFocus.focus === "function") {
    state.videoCompare.returnFocus.focus();
  }
  state.videoCompare.returnFocus = null;
}

function advanceOrCloseCompareAfterResolution(previousGroupIndex) {
  const groups = state.duplicates.groups || [];
  const videoGroups = groups.filter((g) => (g.items || []).some((it) => it.media_type === "video"));
  if (videoGroups.length === 0) {
    closeVideoCompareModal();
    return;
  }
  const nextIdx = Math.min(Math.max(0, previousGroupIndex), groups.length - 1);
  const candGrp = groups[nextIdx];
  if (candGrp && (candGrp.items || []).some((it) => it.media_type === "video")) {
    openVideoCompareModal(candGrp.group_key);
  } else {
    openVideoCompareModal(videoGroups[0].group_key);
  }
}

function syncCompareAudioChannels() {
  const mode = el.vidCmpAudioModeSelect ? el.vidCmpAudioModeSelect.value : "mute_both";
  if (el.vidCmpVideoA) el.vidCmpVideoA.muted = mode !== "solo_a";
  if (el.vidCmpVideoB) el.vidCmpVideoB.muted = mode !== "solo_b";
}

function updateComparePlayButtonLabel() {
  if (!el.vidCmpPlayBothBtn) return;
  const aPlaying = el.vidCmpVideoA && !el.vidCmpVideoA.hidden && !el.vidCmpVideoA.paused;
  const bPlaying = el.vidCmpVideoB && !el.vidCmpVideoB.hidden && !el.vidCmpVideoB.paused;
  el.vidCmpPlayBothBtn.textContent = (aPlaying || bPlaying) ? "⏸ Pause Both" : "▶ Play Both";
}

function renderCodecFallbackSheet(item, fallbackWrap, contactGrid, copyBtn) {
  fallbackWrap.hidden = false;
  contactGrid.replaceChildren();
  copyBtn.onclick = () => copyLocalFilePathToClipboard(item.path);

  const frames = buildAvailableThumbnailSequence(item);
  if (frames.length === 0) {
    const msg = document.createElement("div");
    msg.className = "tag-list-empty";
    msg.textContent = `No browser codec decoder or cached storyboard frames yet. Local file: ${item.path}`;
    contactGrid.append(msg);
    return;
  }
  frames.forEach((fr, idx) => {
    const box = document.createElement("div");
    box.className = "vid-cmp-contact-item";
    const img = document.createElement("img");
    img.src = fr.url;
    img.alt = `Frame ${idx + 1}`;
    img.loading = "lazy";
    const cap = document.createElement("span");
    cap.textContent = fr.frame_sec !== null ? `⏱ ${formatTimecode(fr.frame_sec)}` : `#${idx + 1}`;
    box.append(img, cap);
    contactGrid.append(box);
  });
}

function mountComparePane(side, item, grp) {
  const isA = side === "A";
  const paneEl = isA ? el.vidCmpPaneA : el.vidCmpPaneB;
  const titleEl = isA ? el.vidCmpTitleA : el.vidCmpTitleB;
  const keeperBadge = isA ? el.vidCmpKeeperBadgeA : el.vidCmpKeeperBadgeB;
  const tcEl = isA ? el.vidCmpTimecodeA : el.vidCmpTimecodeB;
  const videoEl = isA ? el.vidCmpVideoA : el.vidCmpVideoB;
  const fallbackEl = isA ? el.vidCmpFallbackA : el.vidCmpFallbackB;
  const sheetEl = isA ? el.vidCmpContactSheetA : el.vidCmpContactSheetB;
  const copyBtn = isA ? el.vidCmpCopyPathBtnA : el.vidCmpCopyPathBtnB;

  const isKeeper = Number(item.id) === Number(grp.recommended_keep_id);
  paneEl.classList.toggle("is-keeper-pane", isKeeper);
  keeperBadge.hidden = !isKeeper;
  titleEl.textContent = item.display_name || item.filename;
  titleEl.title = item.path;
  tcEl.textContent = item.duration_sec ? `0:00 / ${formatTimecode(item.duration_sec)}` : "0:00";

  releaseCompareVideoElement(videoEl);
  fallbackEl.hidden = true;
  videoEl.hidden = false;

  if (item.media_type !== "video") {
    videoEl.hidden = true;
    renderCodecFallbackSheet(item, fallbackEl, sheetEl, copyBtn);
    return;
  }

  videoEl.onerror = () => {
    videoEl.hidden = true;
    renderCodecFallbackSheet(item, fallbackEl, sheetEl, copyBtn);
  };
  videoEl.ontimeupdate = () => {
    const dur = Number.isFinite(videoEl.duration) && videoEl.duration > 0
      ? videoEl.duration
      : (Number(item.duration_sec) || 0);
    tcEl.textContent = `${formatTimecode(videoEl.currentTime || 0)} / ${formatTimecode(dur)}`;
  };
  videoEl.onplay = () => updateComparePlayButtonLabel();
  videoEl.onpause = () => updateComparePlayButtonLabel();

  videoEl.src = `/media/${item.id}`;
  syncCompareAudioChannels();
}

function seekBothCompareVideos(timeSecA) {
  const vA = el.vidCmpVideoA;
  const vB = el.vidCmpVideoB;
  const targetA = Math.max(0, Number(timeSecA) || 0);
  const lockOn = Boolean(el.vidCmpOffsetLockCheck?.checked);
  const offsetSec = lockOn ? (Number(el.vidCmpOffsetInput?.value) || 0) : 0;
  const targetB = Math.max(0, targetA + offsetSec);

  state.videoCompare.syncing = true;
  try {
    if (vA && !vA.hidden) {
      const maxA = Number.isFinite(vA.duration) && vA.duration > 0 ? Math.max(0, vA.duration - 0.04) : targetA;
      vA.currentTime = Math.min(targetA, maxA);
    }
    if (vB && !vB.hidden) {
      const maxB = Number.isFinite(vB.duration) && vB.duration > 0 ? Math.max(0, vB.duration - 0.04) : targetB;
      vB.currentTime = Math.min(targetB, maxB);
    }
  } finally {
    setTimeout(() => { state.videoCompare.syncing = false; }, 60);
  }
}

function togglePlayPauseBothCompareVideos() {
  const vA = el.vidCmpVideoA;
  const vB = el.vidCmpVideoB;
  const anyPlaying = (vA && !vA.hidden && !vA.paused) || (vB && !vB.hidden && !vB.paused);
  if (anyPlaying) {
    if (vA && !vA.hidden) vA.pause();
    if (vB && !vB.hidden) vB.pause();
  } else {
    if (el.vidCmpOffsetLockCheck?.checked && vA && !vA.hidden) {
      seekBothCompareVideos(vA.currentTime || 0);
    }
    if (vA && !vA.hidden) vA.play().catch(() => {});
    if (vB && !vB.hidden) vB.play().catch(() => {});
  }
  updateComparePlayButtonLabel();
}

function stepBothCompareVideos(deltaSec) {
  const vA = el.vidCmpVideoA;
  const baseA = (vA && !vA.hidden) ? (Number(vA.currentTime) || 0) : 0;
  if (deltaSec !== 5 && deltaSec !== -5) {
    if (vA && !vA.hidden) vA.pause();
    if (el.vidCmpVideoB && !el.vidCmpVideoB.hidden) el.vidCmpVideoB.pause();
  }
  seekBothCompareVideos(Math.max(0, baseA + deltaSec));
  updateComparePlayButtonLabel();
}

function renderCompareKeyframesAndSpecs(grp, itemA, itemB) {
  // 1. Aligned Matched Keyframes Jump Strip (T-56.2.2)
  el.vidCmpKeyframeStrip.replaceChildren();
  const edge = getActiveComparePairEdge(grp, itemA.id, itemB.id);
  const rawPairs = (edge && Array.isArray(edge.matched_frame_pairs) && edge.matched_frame_pairs.length > 0)
    ? edge.matched_frame_pairs
    : (Array.isArray(grp.matched_frame_pairs) ? grp.matched_frame_pairs : []);

  const aIsEdgeFirst = !edge || Number(edge.media_id_a) === Number(itemA.id);
  if (rawPairs.length > 0) {
    el.vidCmpKeyframeSection.hidden = false;
    rawPairs.forEach((fp, idx) => {
      const secA = Number(aIsEdgeFirst ? fp.frame_sec_a : fp.frame_sec_b) || 0;
      const secB = Number(aIsEdgeFirst ? fp.frame_sec_b : fp.frame_sec_a) || 0;
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "vid-cmp-kf-btn";
      btn.textContent = `#${idx + 1} · A ${formatTimecode(secA)} ↔ B ${formatTimecode(secB)} (${Math.round(fp.similarity_pct || 100)}%)`;
      btn.title = `Jump Left (A) to ${formatTimecode(secA)} and Right (B) to ${formatTimecode(secB)}`;
      btn.addEventListener("click", () => {
        state.videoCompare.syncing = true;
        if (el.vidCmpVideoA && !el.vidCmpVideoA.hidden) el.vidCmpVideoA.currentTime = secA;
        if (el.vidCmpVideoB && !el.vidCmpVideoB.hidden) el.vidCmpVideoB.currentTime = secB;
        setTimeout(() => { state.videoCompare.syncing = false; }, 60);
      });
      el.vidCmpKeyframeStrip.append(btn);
    });
  } else {
    el.vidCmpKeyframeSection.hidden = true;
  }

  // 2. Side-by-Side Technical & Metadata Diff Table (T-56.2.2)
  el.vidCmpSpecsTable.replaceChildren();
  const pxA = (Number(itemA.video_width) || 0) * (Number(itemA.video_height) || 0);
  const pxB = (Number(itemB.video_width) || 0) * (Number(itemB.video_height) || 0);
  const durA = Number(itemA.duration_sec) || 0;
  const durB = Number(itemB.duration_sec) || 0;
  const brA = Number(itemA.video_bitrate_kbps) || 0;
  const brB = Number(itemB.video_bitrate_kbps) || 0;
  const szA = Number(itemA.size_bytes) || 0;
  const szB = Number(itemB.size_bytes) || 0;
  const metaA = Number(itemA.metadata_score) || 0;
  const metaB = Number(itemB.metadata_score) || 0;

  const specRows = [
    {
      label: "Resolution",
      valA: itemA.video_width && itemA.video_height ? `${itemA.video_width}×${itemA.video_height}` : "Unprobed",
      valB: itemB.video_width && itemB.video_height ? `${itemB.video_width}×${itemB.video_height}` : "Unprobed",
      winA: pxA > pxB,
      winB: pxB > pxA,
    },
    {
      label: "Duration",
      valA: durA > 0 ? `${formatTimecode(durA)} (${durA.toFixed(1)}s)` : "—",
      valB: durB > 0 ? `${formatTimecode(durB)} (${durB.toFixed(1)}s)` : "—",
      winA: durA > durB + 0.4,
      winB: durB > durA + 0.4,
    },
    {
      label: "Bitrate & Codec",
      valA: [formatBitrateLabel(brA), itemA.video_codec, itemA.audio_codec].filter(Boolean).join(" · ") || itemA.extension,
      valB: [formatBitrateLabel(brB), itemB.video_codec, itemB.audio_codec].filter(Boolean).join(" · ") || itemB.extension,
      winA: brA > brB + 25,
      winB: brB > brA + 25,
    },
    {
      label: "File Size",
      valA: `${humanBytes(szA)} (${itemA.extension})`,
      valB: `${humanBytes(szB)} (${itemB.extension})`,
      winA: false,
      winB: false,
    },
    {
      label: "Tags & Reactions",
      valA: `${(itemA.tags || []).length} tags · ♥ ${itemA.heart_count || 0} · 💬 ${itemA.comment_count || 0}${itemA.is_favorite ? " · ★ Fav" : ""}`,
      valB: `${(itemB.tags || []).length} tags · ♥ ${itemB.heart_count || 0} · 💬 ${itemB.comment_count || 0}${itemB.is_favorite ? " · ★ Fav" : ""}`,
      winA: metaA > metaB,
      winB: metaB > metaA,
    },
    {
      label: "Local Path",
      valA: itemA.path,
      valB: itemB.path,
      winA: false,
      winB: false,
    },
  ];

  specRows.forEach((sr) => {
    const row = document.createElement("div");
    row.className = "vid-cmp-spec-row";
    const k = document.createElement("span");
    k.className = "vid-cmp-spec-k";
    k.textContent = sr.label;

    const vA = document.createElement("span");
    vA.className = `vid-cmp-spec-v${sr.winA ? " is-winner" : ""}`;
    vA.textContent = `A: ${sr.valA}${sr.winA ? " ★" : ""}`;
    vA.title = sr.valA;

    const vB = document.createElement("span");
    vB.className = `vid-cmp-spec-v${sr.winB ? " is-winner" : ""}`;
    vB.textContent = `B: ${sr.valB}${sr.winB ? " ★" : ""}`;
    vB.title = sr.valB;

    row.append(k, vA, vB);
    el.vidCmpSpecsTable.append(row);
  });
}

function refreshComparePairSelection(grp) {
  const items = grp.items || [];
  const itemA = items.find((it) => Number(it.id) === Number(state.videoCompare.idA)) || items[0];
  const itemB = items.find((it) => Number(it.id) === Number(state.videoCompare.idB) && Number(it.id) !== Number(itemA.id))
    || items.find((it) => Number(it.id) !== Number(itemA.id))
    || items[0];

  state.videoCompare.idA = itemA.id;
  state.videoCompare.idB = itemB.id;
  el.vidCmpSelectA.value = String(itemA.id);
  el.vidCmpSelectB.value = String(itemB.id);

  const relOffset = computeRelativeOffsetBFromA(grp, itemA, itemB);
  el.vidCmpOffsetInput.value = String(relOffset);

  const edge = getActiveComparePairEdge(grp, itemA.id, itemB.id);
  const simVal = edge ? edge.similarity_pct : (grp.similarity_pct || 100);
  const kindVal = edge ? edge.match_kind : (grp.match_kind || grp.mode);
  el.vidCmpConfidenceBadge.className = `dup-confidence-pill${kindVal === "subclip" ? " is-subclip" : ""}`;
  el.vidCmpConfidenceBadge.textContent = grp.mode === "perceptual_video"
    ? `${Number(simVal).toFixed(1)}% ${kindVal === "subclip" ? "Sub-Clip Match" : "Visual Match"}`
    : (grp.mode === "exact" ? "100% Exact SHA-256" : "Original Filename Match");

  el.vidCmpReasonsRow.replaceChildren();
  const reasons = (edge && edge.match_reasons) || grp.match_reasons || [];
  reasons.forEach((rt) => {
    const pill = document.createElement("span");
    pill.className = "dup-reason-pill";
    pill.textContent = rt;
    el.vidCmpReasonsRow.append(pill);
  });

  mountComparePane("A", itemA, grp);
  mountComparePane("B", itemB, grp);
  renderCompareKeyframesAndSpecs(grp, itemA, itemB);

  const extraCount = Math.max(0, items.length - 2);
  el.vidCmpKeepABtn.textContent = extraCount > 0
    ? `✓ Keep A (#${itemA.id}) & Recycle B`
    : `✓ Keep Left (A) & Recycle Right (B)`;
  el.vidCmpKeepBBtn.textContent = extraCount > 0
    ? `✓ Keep B (#${itemB.id}) & Recycle A`
    : `✓ Keep Right (B) & Recycle Left (A)`;
}

function openVideoCompareModal(groupKey, preferredIdA = null, preferredIdB = null, triggerEl = null) {
  const groups = state.duplicates.groups || [];
  const gIdx = groups.findIndex((g) => g.group_key === groupKey);
  if (gIdx < 0) return;
  const grp = groups[gIdx];
  const items = grp.items || [];
  if (items.length < 2) return;

  if (state.currentVideo && !state.currentVideo.paused) {
    state.currentVideo.pause();
  }
  if (!state.videoCompare.open) {
    state.videoCompare.returnFocus = triggerEl || document.activeElement;
  }

  state.videoCompare.open = true;
  state.videoCompare.groupKey = groupKey;
  if (el.vidCmpMergeMetaCheck && el.dupMergeMetaCheck) {
    el.vidCmpMergeMetaCheck.checked = el.dupMergeMetaCheck.checked;
  }

  const defaultA = preferredIdA || grp.recommended_keep_id || items[0].id;
  const defaultB = preferredIdB || (items.find((it) => Number(it.id) !== Number(defaultA))?.id ?? items[1].id);
  state.videoCompare.idA = Number(defaultA);
  state.videoCompare.idB = Number(defaultB);

  [el.vidCmpSelectA, el.vidCmpSelectB].forEach((sel, sIdx) => {
    sel.replaceChildren();
    items.forEach((it) => {
      const opt = document.createElement("option");
      opt.value = String(it.id);
      const star = Number(it.id) === Number(grp.recommended_keep_id) ? "★ " : "";
      const res = it.video_width && it.video_height ? ` (${it.video_width}×${it.video_height})` : "";
      opt.textContent = `${sIdx === 0 ? "A: " : "B: "}${star}${it.display_name || it.filename}${res}`;
      sel.append(opt);
    });
  });

  el.vidCmpModalTitle.textContent = grp.label || "Compare Candidate Videos";
  el.vidCmpGroupPosBadge.textContent = `Group ${gIdx + 1} of ${groups.length}`;
  setButtonDisabled(el.vidCmpPrevGroupBtn, gIdx <= 0);
  setButtonDisabled(el.vidCmpNextGroupBtn, gIdx >= groups.length - 1);

  el.videoCompareModal.hidden = false;
  refreshComparePairSelection(grp);
  el.vidCmpPlayBothBtn.focus();
}

function stepVideoCompareGroup(delta) {
  const curIdx = getActiveCompareGroupIndex();
  const groups = state.duplicates.groups || [];
  const nextIdx = curIdx + delta;
  if (nextIdx >= 0 && nextIdx < groups.length) {
    openVideoCompareModal(groups[nextIdx].group_key);
  }
}


// -------------------------------------------------------------------------
// Feature F-63: Bulk Action Execution Across All Filtered Potential Duplicates
// -------------------------------------------------------------------------

const DUP_BULK_ACTION_LABELS = {
  keep_checked: "Keep Checked Copies & Recycle Unchecked",
  keep_suggested: "Keep Suggested Keeper & Recycle Rest",
  keep_largest: "Keep Largest File Size & Recycle Rest",
  keep_highest_meta: "Keep Most Tagged / Favorited & Recycle Rest",
  not_duplicate: "Mark All Filtered as Not Duplicate (Keep All)",
  recycle_all: "Move All Copies in Filtered Groups to Trash",
};

function pickKeeperIdsForRule(grp, action) {
  const items = grp.items || [];
  const allIds = items.map((it) => Number(it.id)).filter((n) => n > 0);
  if (allIds.length === 0) return [];
  if (action === "recycle_all") return [];
  if (action === "not_duplicate") return allIds;
  if (action === "keep_checked") {
    return [...getGroupKeepSet(grp)];
  }
  if (action === "keep_largest") {
    const best = [...items].sort((a, b) => {
      const szDiff = (Number(b.size_bytes) || 0) - (Number(a.size_bytes) || 0);
      if (szDiff !== 0) return szDiff;
      const scDiff = (Number(b.keeper_score ?? b.metadata_score) || 0) - (Number(a.keeper_score ?? a.metadata_score) || 0);
      if (scDiff !== 0) return scDiff;
      return Number(a.id) - Number(b.id);
    })[0];
    return [Number(best.id)];
  }
  if (action === "keep_highest_meta") {
    const best = [...items].sort((a, b) => {
      const mDiff = (Number(b.metadata_score) || 0) - (Number(a.metadata_score) || 0);
      if (mDiff !== 0) return mDiff;
      const kDiff = (Number(b.keeper_score) || 0) - (Number(a.keeper_score) || 0);
      if (kDiff !== 0) return kDiff;
      const szDiff = (Number(b.size_bytes) || 0) - (Number(a.size_bytes) || 0);
      if (szDiff !== 0) return szDiff;
      return Number(a.id) - Number(b.id);
    })[0];
    return [Number(best.id)];
  }
  // Default: keep_suggested
  const rec = Number(grp.recommended_keep_id);
  return [allIds.includes(rec) ? rec : allIds[0]];
}

function buildBulkFilteredDuplicatePlan() {
  const groups = state.duplicates.groups || [];
  const action = el.dupBulkActionSelect ? el.dupBulkActionSelect.value : "keep_checked";

  const payloadGroups = [];
  let actionableGroups = 0;
  let skippedGroups = 0;
  let totalKeepFiles = 0;
  let totalRecycleFiles = 0;
  let totalRecycleBytes = 0;
  let totalPairRules = 0;
  const allRecycleIdsSet = new Set();

  groups.forEach((grp) => {
    const items = grp.items || [];
    const allIds = items.map((it) => Number(it.id)).filter((n) => n > 0);
    if (allIds.length < 2) {
      skippedGroups += 1;
      return;
    }

    if (action === "not_duplicate") {
      actionableGroups += 1;
      totalKeepFiles += allIds.length;
      totalPairRules += (allIds.length * (allIds.length - 1)) / 2;
      payloadGroups.push({
        group_key: grp.group_key,
        keep_media_ids: allIds,
        recycle_media_ids: [],
        all_media_ids: allIds,
        time_offsets: buildTimeOffsetsPayloadForGroup(grp),
      });
      return;
    }

    const keepIds = pickKeeperIdsForRule(grp, action);
    const keepSet = new Set(keepIds);
    const recItems = items.filter((it) => !keepSet.has(Number(it.id)));
    const recIds = recItems.map((it) => Number(it.id));

    if ((action !== "recycle_all" && keepIds.length === 0) || recIds.length === 0) {
      skippedGroups += 1;
      return;
    }

    actionableGroups += 1;
    totalKeepFiles += keepIds.length;
    totalRecycleFiles += recIds.length;
    recItems.forEach((it) => {
      allRecycleIdsSet.add(Number(it.id));
      totalRecycleBytes += Number(it.size_bytes) || 0;
    });

    payloadGroups.push({
      group_key: grp.group_key,
      keep_media_ids: keepIds,
      recycle_media_ids: recIds,
      all_media_ids: allIds,
      time_offsets: buildTimeOffsetsPayloadForGroup(grp),
    });
  });

  return {
    action,
    actionLabel: DUP_BULK_ACTION_LABELS[action] || action,
    totalFilteredGroups: groups.length,
    actionableGroups,
    skippedGroups,
    totalKeepFiles,
    totalRecycleFiles,
    totalRecycleBytes,
    totalPairRules,
    allRecycleIdsSet,
    payloadGroups,
  };
}

function syncDuplicatesBulkActionBar() {
  if (!el.dupBulkActionBar) return;
  const groups = state.duplicates.groups || [];
  if (groups.length === 0) {
    el.dupBulkActionBar.hidden = true;
    return;
  }
  el.dupBulkActionBar.hidden = false;

  const plan = buildBulkFilteredDuplicatePlan();
  if (el.dupBulkAllCount) {
    el.dupBulkAllCount.textContent = plan.actionableGroups.toLocaleString();
  }
  setButtonDisabled(el.dupApplyAllFilteredBtn, plan.actionableGroups === 0 || state.duplicates.loading);

  if (el.dupSyncCheckboxesBtn) {
    el.dupSyncCheckboxesBtn.hidden = !["keep_suggested", "keep_largest", "keep_highest_meta"].includes(plan.action);
  }

  if (!el.dupBulkSummaryText) return;
  if (plan.action === "not_duplicate") {
    el.dupBulkSummaryText.textContent = `${plan.actionableGroups.toLocaleString()} filtered group(s) · keeps all ${plan.totalKeepFiles.toLocaleString()} file(s) · saves ${plan.totalPairRules.toLocaleString()} “Not Duplicate” pair rule(s)`;
  } else if (plan.action === "recycle_all") {
    el.dupBulkSummaryText.textContent = `${plan.actionableGroups.toLocaleString()} filtered group(s) · keeps 0 files · moves all ${plan.totalRecycleFiles.toLocaleString()} file(s) (${humanBytes(plan.totalRecycleBytes)}) to Recycle Bin`;
  } else {
    const skipTxt = plan.skippedGroups > 0
      ? ` · ${plan.skippedGroups} group(s) skipped (adjust checkboxes)`
      : "";
    el.dupBulkSummaryText.textContent = `${plan.actionableGroups.toLocaleString()} actionable of ${plan.totalFilteredGroups.toLocaleString()} filtered group(s) · keeps ${plan.totalKeepFiles.toLocaleString()} file(s) · recycles ${plan.totalRecycleFiles.toLocaleString()} copy/copies (${humanBytes(plan.totalRecycleBytes)})${skipTxt}`;
  }
}

function syncCardCheckboxesToSelectedBulkRule() {
  const action = el.dupBulkActionSelect ? el.dupBulkActionSelect.value : "keep_suggested";
  if (!["keep_suggested", "keep_largest", "keep_highest_meta"].includes(action)) return;
  (state.duplicates.groups || []).forEach((grp) => {
    const keepIds = pickKeeperIdsForRule(grp, action);
    state.duplicates.selectedKeepByGroup.set(grp.group_key, new Set(keepIds));
  });
  if (el.dupBulkActionSelect) {
    el.dupBulkActionSelect.value = "keep_checked";
  }
  if (typeof renderDuplicateGroups === "function") {
    renderDuplicateGroups();
  }
  showToast(`Synced Keep checkboxes across ${(state.duplicates.groups || []).length} group(s). You can fine-tune any card before applying.`);
}

function requestApplyBulkActionToFilteredDuplicates() {
  const plan = buildBulkFilteredDuplicatePlan();
  if (plan.actionableGroups === 0) {
    showToast("No actionable filtered duplicate groups for the selected rule.", true);
    return;
  }

  const mergeMeta = Boolean(el.dupMergeMetaCheck?.checked);
  let title;
  let description;
  let confirmLabel;

  if (plan.action === "not_duplicate") {
    title = `Mark all ${plan.actionableGroups.toLocaleString()} filtered duplicate group(s) as Not Duplicate?`;
    description = `All ${plan.totalKeepFiles.toLocaleString()} files will remain untouched in your library, and ${plan.totalPairRules.toLocaleString()} pair rule(s) will be saved permanently so these pairs do not reappear in future duplicate scans (reversible anytime in ⚙ Settings).`;
    confirmLabel = `Mark ${plan.actionableGroups.toLocaleString()} Group(s) Not Duplicate`;
  } else if (plan.action === "recycle_all") {
    title = `Move all ${plan.totalRecycleFiles.toLocaleString()} files across ${plan.actionableGroups.toLocaleString()} filtered group(s) to the Recycle Bin?`;
    description = `Every copy (${humanBytes(plan.totalRecycleBytes)}) across the ${plan.actionableGroups.toLocaleString()} currently filtered duplicate group(s) will be moved safely to your local Recycle Bin (.anansi_recycle). Nothing is permanently deleted from disk unless you manually empty the Recycle Bin.`;
    confirmLabel = `Move All ${plan.totalRecycleFiles.toLocaleString()} Files to Trash`;
  } else {
    const mergeSentence = mergeMeta
      ? " Tags (with parent hierarchies), Favorite status, hearts, custom emoji reactions, notes/custom details, timestamped comments, and confirmed face assignments from recycled copies will be merged onto each group's primary kept file."
      : " Metadata merging is currently unchecked.";
    const skipSentence = plan.skippedGroups > 0
      ? ` (${plan.skippedGroups} group(s) with 0 or all copies checked will be left untouched.)`
      : "";
    title = `Apply “${plan.actionLabel}” to ${plan.actionableGroups.toLocaleString()} filtered group(s)?`;
    description = `Keeps ${plan.totalKeepFiles.toLocaleString()} file(s) and moves ${plan.totalRecycleFiles.toLocaleString()} redundant copy/copies (${humanBytes(plan.totalRecycleBytes)}) safely to your local Recycle Bin (.anansi_recycle).${mergeSentence}${skipSentence} Nothing is permanently deleted from disk unless you manually empty the Recycle Bin.`;
    confirmLabel = `Apply to ${plan.actionableGroups.toLocaleString()} Filtered Group(s)`;
  }

  openConfirmModal({
    title,
    description,
    confirmLabel,
    triggerEl: el.dupApplyAllFilteredBtn,
    onConfirm: async () => {
      setButtonDisabled(el.dupApplyAllFilteredBtn, true);
      try {
        const res = await api("/api/duplicates/resolve-batch", {
          method: "POST",
          body: {
            action: plan.action,
            merge_metadata: mergeMeta,
            mode: el.dupModeSelect ? el.dupModeSelect.value : "exact",
            groups: plan.payloadGroups,
          },
        });

        if (plan.action === "not_duplicate") {
          showToast(
            `Marked ${Number(res.groups_processed || 0).toLocaleString()} group(s) (${Number(res.saved_pairs_count || 0).toLocaleString()} pair rule(s)) as Not Duplicate.`,
          );
        } else {
          const mergeParts = [];
          if (res.merged_tags_added > 0) mergeParts.push(`+${res.merged_tags_added} tag(s)`);
          if (res.merged_comments_added > 0) mergeParts.push(`+${res.merged_comments_added} comment(s)`);
          if (res.merged_faces_added > 0) mergeParts.push(`+${res.merged_faces_added} face(s)`);
          const mNote = mergeParts.length ? ` (merged ${mergeParts.join(", ")})` : "";
          showToast(
            `Resolved ${Number(res.groups_processed || 0).toLocaleString()} group(s): kept ${Number(res.kept_count || 0).toLocaleString()} file(s) & moved ${Number(res.recycled_count || 0).toLocaleString()} copy/copies (${humanBytes(res.freed_active_bytes)}) to Recycle Bin${mNote}.`,
          );
        }

        await Promise.all([refreshStats(), loadTags(), loadDuplicates()]);
        if (state.currentMedia && plan.allRecycleIdsSet.has(Number(state.currentMedia.id))) {
          await loadQueue(null);
        }
      } catch (err) {
        showToast(err.message, true);
      } finally {
        syncDuplicatesBulkActionBar();
      }
    },
  });
}
