/* static/js/13_video_fingerprints.js — HTML5 <video>/<canvas> Technical Prober, 32x32 Grayscale Extractor & Incremental Fingerprint Indexer UI (Feature F-54) */
"use strict";

function reportMainVideoProbeIfNeeded(media, videoEl) {
  if (!media || media.media_type !== "video" || !videoEl) return;
  const hasSpecs = (
    media.duration_sec !== null &&
    media.duration_sec !== undefined &&
    media.video_width &&
    media.video_height
  );
  if (hasSpecs) return;

  const sendProbe = () => {
    const dur = Number(videoEl.duration);
    const vw = Number(videoEl.videoWidth);
    const vh = Number(videoEl.videoHeight);
    if (!Number.isFinite(dur) || dur <= 0 || vw < 16 || vh < 16) return;
    api(`/api/media/${media.id}/video-probe`, {
      method: "POST",
      body: { duration_sec: dur, video_width: vw, video_height: vh },
    }).then((res) => {
      if (state.currentMedia && state.currentMedia.id === media.id) {
        Object.assign(state.currentMedia, res);
      }
    }).catch(() => {});
  };

  if (videoEl.readyState >= 1) sendProbe();
  else videoEl.addEventListener("loadedmetadata", sendProbe, { once: true });
}

function extractGray32Base64FromDrawable(drawableEl) {
  const canvas = document.createElement("canvas");
  canvas.width = 32;
  canvas.height = 32;
  const ctx = canvas.getContext("2d", { willReadFrequently: true });
  if (!ctx) throw new Error("2D canvas context unavailable for video fingerprinting.");
  ctx.drawImage(drawableEl, 0, 0, 32, 32);
  const rgba = ctx.getImageData(0, 0, 32, 32).data;
  let binary = "";
  for (let i = 0; i < 1024; i += 1) {
    const off = i * 4;
    const r = rgba[off];
    const g = rgba[off + 1];
    const b = rgba[off + 2];
    const luma = Math.max(0, Math.min(255, Math.round(0.299 * r + 0.587 * g + 0.114 * b)));
    binary += String.fromCharCode(luma);
  }
  return btoa(binary);
}

async function bootstrapSignaturesFromStoryboardUrls(mediaId, fallbackList) {
  if (!Array.isArray(fallbackList) || fallbackList.length === 0) return null;
  const samples = [];
  for (let idx = 0; idx < fallbackList.length; idx += 1) {
    const item = fallbackList[idx];
    if (!item || !item.url) continue;
    try {
      const grayB64 = await new Promise((resolve, reject) => {
        const img = new Image();
        img.onload = () => {
          try {
            resolve(extractGray32Base64FromDrawable(img));
          } catch (e) {
            reject(e);
          }
        };
        img.onerror = () => reject(new Error("Could not decode storyboard thumbnail."));
        img.src = item.url;
      });
      samples.push({
        sample_kind: "storyboard",
        slot_index: idx,
        frame_sec: Number(item.frame_sec) || 0,
        gray_b64: grayB64,
      });
    } catch {
      // Skip unreadable frame
    }
  }
  if (samples.length === 0) return null;
  return api(`/api/media/${mediaId}/video-signatures`, {
    method: "POST",
    body: { samples },
  });
}

async function fingerprintSingleVideoOnClient(candidate) {
  const mediaId = Number(candidate.id);
  let planCache = null;

  try {
    const extracted = await new Promise((resolve, reject) => {
      const tempVideo = document.createElement("video");
      tempVideo.muted = true;
      tempVideo.playsInline = true;
      tempVideo.preload = "metadata";
      let settled = false;

      const cleanupVideo = () => {
        try {
          tempVideo.pause();
          tempVideo.removeAttribute("src");
          tempVideo.load();
        } catch {}
      };

      const timer = setTimeout(() => {
        if (!settled) {
          settled = true;
          cleanupVideo();
          reject(new Error("Timed out decoding video frames in browser."));
        }
      }, 22000);

      const finish = (err, val) => {
        if (settled) return;
        settled = true;
        clearTimeout(timer);
        cleanupVideo();
        if (err) reject(err);
        else resolve(val);
      };

      tempVideo.addEventListener("error", () => {
        finish(new Error("Browser HTML5 <video> cannot decode this codec."));
      }, { once: true });

      tempVideo.addEventListener("loadedmetadata", async () => {
        try {
          const rawDur = Number(tempVideo.duration);
          const dur = Number.isFinite(rawDur) && rawDur > 0 ? rawDur : null;
          const vw = Number(tempVideo.videoWidth) || null;
          const vh = Number(tempVideo.videoHeight) || null;

          const plan = await api(
            `/api/media/${mediaId}/video-signature-plan${dur ? `?duration_sec=${encodeURIComponent(dur)}` : ""}`,
          );
          planCache = plan;

          const seekCache = [];
          const seekAndExtract = (targetSec) => new Promise((resGray, rejGray) => {
            const hit = seekCache.find((c) => Math.abs(c.ts - targetSec) <= 0.05);
            if (hit) {
              resGray(hit.grayB64);
              return;
            }
            const clamped = dur ? Math.max(0, Math.min(Math.max(0, dur - 0.04), targetSec)) : 0;
            if (Math.abs((Number(tempVideo.currentTime) || 0) - clamped) < 0.015 && tempVideo.readyState >= 2) {
              try {
                const g = extractGray32Base64FromDrawable(tempVideo);
                seekCache.push({ ts: targetSec, grayB64: g });
                resGray(g);
              } catch (e) { rejGray(e); }
              return;
            }
            const onSeeked = () => {
              try {
                const g = extractGray32Base64FromDrawable(tempVideo);
                seekCache.push({ ts: targetSec, grayB64: g });
                resGray(g);
              } catch (e) { rejGray(e); }
            };
            tempVideo.addEventListener("seeked", onSeeked, { once: true });
            tempVideo.currentTime = clamped;
          });

          const samples = [];
          const pctList = Array.isArray(plan.pct_timestamps) ? plan.pct_timestamps : [0];
          for (let i = 0; i < pctList.length; i += 1) {
            const ts = Number(pctList[i]) || 0;
            const grayB64 = await seekAndExtract(ts);
            samples.push({ sample_kind: "pct", slot_index: i, frame_sec: ts, gray_b64: grayB64 });
          }

          const intList = Array.isArray(plan.interval_timestamps) ? plan.interval_timestamps : [];
          for (let i = 0; i < intList.length; i += 1) {
            const ts = Number(intList[i]) || 0;
            const grayB64 = await seekAndExtract(ts);
            samples.push({ sample_kind: "interval", slot_index: i, frame_sec: ts, gray_b64: grayB64 });
          }

          finish(null, { duration_sec: dur, video_width: vw, video_height: vh, samples });
        } catch (err) {
          finish(err);
        }
      }, { once: true });

      tempVideo.src = `/media/${mediaId}`;
    });

    return await api(`/api/media/${mediaId}/video-signatures`, {
      method: "POST",
      body: extracted,
    });
  } catch (err) {
    // Fallback: bootstrap perceptual hashes from existing storyboard/cover JPEGs if present!
    const fallbacks = planCache?.storyboard_fallbacks || (
      await api(`/api/media/${mediaId}/video-signature-plan`).then((p) => p.storyboard_fallbacks).catch(() => [])
    );
    if (fallbacks && fallbacks.length > 0) {
      return bootstrapSignaturesFromStoryboardUrls(mediaId, fallbacks);
    }
    throw err;
  }
}

function renderVideoIndexStatusBanner(payload) {
  if (!el.dupVideoIndexBar || !payload) return;
  const total = Number(payload.total_videos || 0);
  const indexed = Number(payload.indexed_videos || 0);
  const unindexed = Number(payload.unindexed_videos || 0);
  const tools = payload.tools || {};
  const worker = payload.worker || {};
  const isBusy = Boolean(worker.running || state.videoIndex.clientRunning);

  state.videoIndex.totalVideos = total;
  state.videoIndex.indexedVideos = indexed;
  state.videoIndex.unindexedVideos = unindexed;

  if (tools.ffmpeg) {
    el.dupVideoEngineBadge.className = "rename-status-pill is-synced";
    el.dupVideoEngineBadge.textContent = tools.ffprobe
      ? "⚡ Engine: Local ffmpeg + ffprobe"
      : "⚡ Engine: Local ffmpeg Pipe";
  } else {
    el.dupVideoEngineBadge.className = "rename-status-pill is-pending";
    el.dupVideoEngineBadge.textContent = "🌐 Engine: Browser HTML5 <video>/<canvas>";
  }

  el.dupVideoIndexSummaryText.textContent = total === 0
    ? "No active videos in current catalog scope"
    : `${indexed.toLocaleString()} / ${total.toLocaleString()} videos fingerprinted · ${unindexed.toLocaleString()} unindexed`;

  setButtonDisabled(el.dupStartVideoIndexBtn, isBusy || unindexed === 0);
  el.dupStartVideoIndexBtn.textContent = unindexed === 0 && total > 0
    ? "✓ All Videos Fingerprinted"
    : `⚡ Index Video Fingerprints (${unindexed.toLocaleString()})`;
  el.dupCancelVideoIndexBtn.hidden = !isBusy;

  if (el.hubVidFpEngineBadge) {
    el.hubVidFpEngineBadge.className = el.dupVideoEngineBadge.className;
    el.hubVidFpEngineBadge.textContent = tools.ffmpeg ? "ffmpeg" : "HTML5 <canvas>";
  }
  if (el.hubVidFpSummaryText) el.hubVidFpSummaryText.textContent = el.dupVideoIndexSummaryText.textContent;
  if (el.hubVidFpRunBtn) {
    setButtonDisabled(el.hubVidFpRunBtn, isBusy || unindexed === 0);
    el.hubVidFpRunBtn.textContent = unindexed === 0 && total > 0 ? "✓ Indexed" : `⚡ Index (${unindexed.toLocaleString()})`;
  }
  if (el.hubVidFpStopBtn) el.hubVidFpStopBtn.hidden = !isBusy;

  [
    { wrap: el.dupVideoIndexProgressWrap, fill: el.dupVideoIndexProgressFill, txt: el.dupVideoIndexProgressText },
    { wrap: el.hubVidFpProgressWrap, fill: el.hubVidFpProgressFill, txt: el.hubVidFpProgressText },
  ].forEach(({ wrap, fill, txt }) => {
    if (!wrap || !fill || !txt) return;
    if (worker.running) {
      wrap.hidden = false;
      const wTot = Math.max(1, Number(worker.total) || 1);
      const wProc = Number(worker.processed) || 0;
      const pct = Math.min(100, Math.round((wProc / wTot) * 100));
      fill.setAttribute("width", String(pct));
      const curFile = worker.current_filename ? ` — ${worker.current_filename}` : "";
      txt.textContent = `Indexing via local ffmpeg: ${wProc}/${wTot} (${pct}%)${curFile}`;
    } else if (!state.videoIndex.clientRunning) {
      if (worker.finished_at && Number(worker.total) > 0) {
        wrap.hidden = false;
        fill.setAttribute("width", "100");
        txt.textContent = worker.error
          ? `Indexer error: ${worker.error}`
          : `Last run: indexed ${Number(worker.indexed || 0).toLocaleString()} of ${Number(worker.total || 0).toLocaleString()} video(s).`;
      } else {
        wrap.hidden = true;
      }
    }
  });
  if (typeof syncTopBarIndexerBadge === "function") syncTopBarIndexerBadge();
}

async function refreshVideoFingerprintIndexStatus() {
  if (!el.dupVideoIndexBar) return null;
  const cid = activeCatalogQueryParam();
  const qs = cid ? `?catalog_id=${encodeURIComponent(cid)}` : "";
  try {
    const info = await api(`/api/duplicates/video-index${qs}`);
    renderVideoIndexStatusBanner(info);
    if (info.worker?.running && !state.videoIndex.pollTimer) {
      startServerVideoIndexPolling();
    }
    return info;
  } catch (err) {
    showToast(err.message, true);
    return null;
  }
}

function ensurePerceptualDedupeModeActive() {
  if (el.dupModeSelect && el.dupModeSelect.value !== "perceptual_video") {
    el.dupModeSelect.value = "perceptual_video";
    state.config.dup_mode = "perceptual_video";
    if (typeof saveSettings === "function") {
      saveSettings({ dup_mode: "perceptual_video" }).catch(() => {});
    }
    if (typeof syncDuplicatesToolbarMode === "function") syncDuplicatesToolbarMode();
    if (typeof schedulePersistNavState === "function") schedulePersistNavState();
  }
}

function startServerVideoIndexPolling() {
  clearInterval(state.videoIndex.pollTimer);
  let lastRefreshedIndexed = -1;
  state.videoIndex.pollTimer = setInterval(async () => {
    const cid = activeCatalogQueryParam();
    const qs = cid ? `?catalog_id=${encodeURIComponent(cid)}` : "";
    try {
      const info = await api(`/api/duplicates/video-index${qs}`);
      renderVideoIndexStatusBanner(info);
      const curIndexed = Number(info.worker?.indexed || 0);
      if (!info.worker?.running) {
        clearInterval(state.videoIndex.pollTimer);
        state.videoIndex.pollTimer = null;
        showToast(`Indexed ${curIndexed.toLocaleString()} video fingerprint(s)`);
        if (state.pageView === "duplicates" && typeof loadDuplicates === "function") {
          await loadDuplicates();
        }
      } else if (
        state.pageView === "duplicates" &&
        typeof loadDuplicates === "function" &&
        curIndexed >= lastRefreshedIndexed + 25
      ) {
        lastRefreshedIndexed = curIndexed;
        loadDuplicates().catch(() => {});
      }
    } catch {
      clearInterval(state.videoIndex.pollTimer);
      state.videoIndex.pollTimer = null;
    }
  }, 450);
}

async function runClientCanvasVideoIndexQueue(initialCandidates, totalUnindexedEstimate = null) {
  if (state.videoIndex.clientRunning || !Array.isArray(initialCandidates) || initialCandidates.length === 0) return;
  state.videoIndex.clientRunning = true;
  state.videoIndex.clientCancel = false;
  setButtonDisabled(el.dupStartVideoIndexBtn, true);
  if (el.hubVidFpRunBtn) setButtonDisabled(el.hubVidFpRunBtn, true);
  el.dupCancelVideoIndexBtn.hidden = false;
  if (el.hubVidFpStopBtn) el.hubVidFpStopBtn.hidden = false;
  el.dupVideoIndexProgressWrap.hidden = false;
  if (el.hubVidFpProgressWrap) el.hubVidFpProgressWrap.hidden = false;
  if (typeof syncTopBarIndexerBadge === "function") syncTopBarIndexerBadge();

  let processed = 0;
  let indexed = 0;
  let failed = 0;
  const attemptedIds = new Set();
  const grandTotal = Math.max(initialCandidates.length, Number(totalUnindexedEstimate) || initialCandidates.length);
  let batch = initialCandidates;

  const setBothProgress = (pct, msg) => {
    [
      { fill: el.dupVideoIndexProgressFill, txt: el.dupVideoIndexProgressText },
      { fill: el.hubVidFpProgressFill, txt: el.hubVidFpProgressText },
    ].forEach(({ fill, txt }) => {
      if (fill) fill.setAttribute("width", String(pct));
      if (txt) txt.textContent = msg;
    });
  };

  try {
    while (batch.length > 0 && !state.videoIndex.clientCancel) {
      for (const cand of batch) {
        if (state.videoIndex.clientCancel) break;
        const mid = Number(cand.id);
        if (attemptedIds.has(mid)) continue;
        attemptedIds.add(mid);

        const denom = Math.max(grandTotal, processed + 1);
        const pct = Math.min(99, Math.round((processed / denom) * 100));
        setBothProgress(
          pct,
          `Indexing via HTML5 <canvas>: ${processed + 1}/${denom} — ${cand.display_name || cand.filename}`,
        );

        try {
          const res = await fingerprintSingleVideoOnClient(cand);
          if (res && res.ok) indexed += 1;
          else failed += 1;
        } catch {
          failed += 1;
        }
        processed += 1;

        if (
          indexed > 0 &&
          indexed % 20 === 0 &&
          state.pageView === "duplicates" &&
          typeof loadDuplicates === "function"
        ) {
          loadDuplicates().catch(() => {});
        }
      }

      if (state.videoIndex.clientCancel) break;

      // Check if additional unindexed batches (>250 / >500+ videos) remain in the catalog
      const cid = activeCatalogQueryParam();
      const qs = cid ? `?catalog_id=${encodeURIComponent(cid)}&include_candidates=1` : "?include_candidates=1";
      const nextStatus = await api(`/api/duplicates/video-index${qs}`);
      renderVideoIndexStatusBanner(nextStatus);
      batch = (nextStatus.candidates || []).filter((c) => !attemptedIds.has(Number(c.id)));
    }

    await api("/api/duplicates/video-index", {
      method: "POST",
      body: {
        action: "complete_client",
        indexed_count: indexed,
        total_count: processed,
        failed_count: failed,
        canceled: state.videoIndex.clientCancel,
      },
    });
    setBothProgress(
      100,
      state.videoIndex.clientCancel
        ? `Paused after ${processed} video(s) (${indexed} fingerprinted).`
        : `Completed: fingerprinted ${indexed} of ${processed} video(s).`,
    );
    showToast(`Fingerprinted ${indexed} video(s)`);
  } finally {
    state.videoIndex.clientRunning = false;
    state.videoIndex.clientCancel = false;
    await refreshVideoFingerprintIndexStatus();
    if (state.pageView === "duplicates" && typeof loadDuplicates === "function") {
      await loadDuplicates();
    }
  }
}

async function startVideoFingerprintIndexing() {
  if (state.videoIndex.clientRunning) return;
  if (state.pageView === "duplicates") {
    ensurePerceptualDedupeModeActive();
  }
  const cid = activeCatalogQueryParam();
  try {
    const res = await api("/api/duplicates/video-index", {
      method: "POST",
      body: { action: "start", catalog_id: cid || "all" },
    });
    renderVideoIndexStatusBanner(res);
    if (!res.started) {
      showToast(res.message || "Nothing to index.");
      if (state.pageView === "duplicates" && typeof loadDuplicates === "function") {
        await loadDuplicates();
      }
      return;
    }
    if (res.mode === "ffmpeg") {
      showToast(res.message);
      startServerVideoIndexPolling();
    } else {
      await runClientCanvasVideoIndexQueue(res.candidates || [], res.unindexed_videos);
    }
  } catch (err) {
    showToast(err.message, true);
  }
}

async function cancelVideoFingerprintIndexing() {
  if (state.videoIndex.clientRunning) {
    state.videoIndex.clientCancel = true;
    showToast("Pausing browser video fingerprinting after current frame…");
    return;
  }
  try {
    await api("/api/duplicates/video-index", {
      method: "POST",
      body: { action: "cancel" },
    });
    showToast("Stopping background video fingerprinting…");
  } catch (err) {
    showToast(err.message, true);
  }
}
