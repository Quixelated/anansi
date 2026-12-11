/* static/js/16_face_indexer.js — Tier-3 Browser <canvas>/FaceDetector Fallback & Incremental Face Indexer Controller (Feature F-59) */
"use strict";

const _FACE_DCT16_COS = Array.from({ length: 5 }, (_, u) =>
  Array.from({ length: 16 }, (__, x) => Math.cos(((2 * x + 1) * u * Math.PI) / 32.0)),
);

function l2Normalize128Client(vec) {
  let normSq = 0;
  for (let i = 0; i < 128; i += 1) {
    const v = Number.isFinite(vec[i]) ? vec[i] : 0;
    normSq += v * v;
  }
  if (normSq <= 1e-12) {
    const inv = 1 / Math.sqrt(128);
    return Array.from({ length: 128 }, () => inv);
  }
  const inv = 1 / Math.sqrt(normSq);
  return vec.map((v) => (Number.isFinite(v) ? Number((v * inv).toFixed(6)) : 0));
}

function cosineSim128Client(a, b) {
  let dot = 0;
  for (let i = 0; i < 128; i += 1) dot += (a[i] || 0) * (b[i] || 0);
  return dot;
}

function computeClient128DEmbeddingFromCtx112(ctx112) {
  const rgba = ctx112.getImageData(0, 0, 112, 112).data;
  const luma = new Float32Array(112 * 112);
  let minL = 1;
  let maxL = 0;
  for (let i = 0; i < 112 * 112; i += 1) {
    const off = i * 4;
    const y = (0.299 * rgba[off] + 0.587 * rgba[off + 1] + 0.114 * rgba[off + 2]) / 255.0;
    luma[i] = y;
    if (y < minL) minL = y;
    if (y > maxL) maxL = y;
  }
  const span = Math.max(0.08, maxL - minL);
  for (let i = 0; i < luma.length; i += 1) {
    luma[i] = Math.max(0, Math.min(1, (luma[i] - minL) / span));
  }

  // Average block helper over interior 96x96 core (offset 8..104)
  const sampleCoreGrid = (gridN) => {
    const out = new Float32Array(gridN * gridN);
    const step = 96 / gridN;
    for (let gy = 0; gy < gridN; gy += 1) {
      const y0 = Math.floor(8 + gy * step);
      const y1 = Math.min(104, Math.max(y0 + 1, Math.floor(8 + (gy + 1) * step)));
      for (let gx = 0; gx < gridN; gx += 1) {
        const x0 = Math.floor(8 + gx * step);
        const x1 = Math.min(104, Math.max(x0 + 1, Math.floor(8 + (gx + 1) * step)));
        let sum = 0;
        let cnt = 0;
        for (let y = y0; y < y1; y += 1) {
          const rowOff = y * 112;
          for (let x = x0; x < x1; x += 1) {
            sum += luma[rowOff + x];
            cnt += 1;
          }
        }
        out[gy * gridN + gx] = cnt > 0 ? sum / cnt : 0;
      }
    }
    return out;
  };

  // Subspace 1 (64 dims): 8x8 elliptical-weighted spatial structure
  const g8 = sampleCoreGrid(8);
  const sub1Raw = [];
  for (let ry = 0; ry < 8; ry += 1) {
    const ny = (ry + 0.5) / 8.0 - 0.5;
    for (let cx = 0; cx < 8; cx += 1) {
      const nx = (cx + 0.5) / 8.0 - 0.5;
      const w = Math.max(0.35, 1.0 - 0.85 * (nx * nx + ny * ny));
      sub1Raw.push(g8[ry * 8 + cx] * w);
    }
  }
  const m1 = sub1Raw.reduce((a, b) => a + b, 0) / 64.0;
  const s1 = Math.sqrt(sub1Raw.reduce((a, b) => a + (b - m1) ** 2, 0)) || 1.0;
  const sub1 = sub1Raw.map((v) => ((v - m1) / s1) * 0.58);

  // Subspace 2 (48 dims): 4x4 grid of Gx, Gy, and gradient magnitude over 32x32 core
  const g32 = sampleCoreGrid(32);
  const sub2Raw = [];
  for (let by = 0; by < 4; by += 1) {
    for (let bx = 0; bx < 4; bx += 1) {
      let sumGx = 0;
      let sumGy = 0;
      let sumMag = 0;
      let cnt = 0;
      for (let y = by * 8; y < (by + 1) * 8; y += 1) {
        const ym = Math.max(0, y - 1);
        const yp = Math.min(31, y + 1);
        for (let x = bx * 8; x < (bx + 1) * 8; x += 1) {
          const xm = Math.max(0, x - 1);
          const xp = Math.min(31, x + 1);
          const dx = g32[y * 32 + xp] - g32[y * 32 + xm];
          const dy = g32[yp * 32 + x] - g32[ym * 32 + x];
          sumGx += dx;
          sumGy += dy;
          sumMag += Math.sqrt(dx * dx + dy * dy + 1e-8);
          cnt += 1;
        }
      }
      const invC = 1 / Math.max(1, cnt);
      sub2Raw.push(sumGx * invC, sumGy * invC, sumMag * invC);
    }
  }
  const s2 = Math.sqrt(sub2Raw.reduce((a, b) => a + b * b, 0)) || 1.0;
  const sub2 = sub2Raw.map((v) => (v / s2) * 0.58);

  // Subspace 3 (16 dims): Low-frequency 2D DCT facial geometry over 16x16 core
  const g16 = sampleCoreGrid(16);
  const dctTerms = [];
  for (let u = 0; u < 5 && dctTerms.length < 16; u += 1) {
    for (let v = 0; v < 5 && dctTerms.length < 16; v += 1) {
      if (u === 0 && v === 0) continue;
      let acc = 0;
      for (let r = 0; r < 16; r += 1) {
        let rowSum = 0;
        const rOff = r * 16;
        for (let c = 0; c < 16; c += 1) rowSum += g16[rOff + c] * _FACE_DCT16_COS[v][c];
        acc += _FACE_DCT16_COS[u][r] * rowSum;
      }
      dctTerms.push(acc);
    }
  }
  const s3 = Math.sqrt(dctTerms.reduce((a, b) => a + b * b, 0)) || 1.0;
  const sub3 = dctTerms.map((v) => (v / s3) * 0.57);

  return l2Normalize128Client([...sub1, ...sub2, ...sub3]);
}

function extract112CropAndEmbeddingClient(drawable, srcW, srcH, normBox) {
  const padX = normBox.bbox_w * 0.12;
  const padY = normBox.bbox_h * 0.12;
  const sx = Math.max(0, Math.round((normBox.bbox_x - padX) * srcW));
  const sy = Math.max(0, Math.round((normBox.bbox_y - padY) * srcH));
  const ex = Math.min(srcW, Math.round((normBox.bbox_x + normBox.bbox_w + padX) * srcW));
  const ey = Math.min(srcH, Math.round((normBox.bbox_y + normBox.bbox_h + padY) * srcH));
  const sw = Math.max(8, ex - sx);
  const sh = Math.max(8, ey - sy);

  const c112 = document.createElement("canvas");
  c112.width = 112;
  c112.height = 112;
  const ctx = c112.getContext("2d", { willReadFrequently: true });
  ctx.drawImage(drawable, sx, sy, sw, sh, 0, 0, 112, 112);

  return {
    crop_data_url: c112.toDataURL("image/jpeg", 0.84),
    embedding: computeClient128DEmbeddingFromCtx112(ctx),
  };
}

async function detectFaceBoxesOnDrawableClient(drawable, srcW, srcH) {
  if (srcW < 24 || srcH < 24) return [];

  // 1. Prefer local Chromium / OS FaceDetector API when available offline in browser
  if (typeof window.FaceDetector === "function") {
    try {
      const fd = new window.FaceDetector({ fastMode: false, maxDetectedFaces: 16 });
      const rawFaces = await fd.detect(drawable);
      return (rawFaces || [])
        .map((f) => {
          const bb = f.boundingBox || {};
          const nx = Math.max(0, Math.min(1, Number(bb.x || 0) / srcW));
          const ny = Math.max(0, Math.min(1, Number(bb.y || 0) / srcH));
          const nw = Math.max(0.02, Math.min(1 - nx, Number(bb.width || 0) / srcW));
          const nh = Math.max(0.02, Math.min(1 - ny, Number(bb.height || 0) / srcH));
          return { bbox_x: nx, bbox_y: ny, bbox_w: nw, bbox_h: nh, confidence: 0.88 };
        })
        .filter((b) => b.bbox_w >= 0.03 && b.bbox_h >= 0.03);
    } catch {
      // Fall through to canvas YCbCr + eye-gradient proposal scan
    }
  }

  // 2. Pure-canvas YCbCr skin-tone + horizontal symmetry / eye-band proposal fallback
  const W = 160;
  const H = Math.max(90, Math.round((srcH / srcW) * W));
  const scanCanvas = document.createElement("canvas");
  scanCanvas.width = W;
  scanCanvas.height = H;
  const sctx = scanCanvas.getContext("2d", { willReadFrequently: true });
  sctx.drawImage(drawable, 0, 0, W, H);
  const rgba = sctx.getImageData(0, 0, W, H).data;

  const skinMask = new Uint8Array(W * H);
  const luma = new Float32Array(W * H);
  for (let i = 0; i < W * H; i += 1) {
    const off = i * 4;
    const r = rgba[off];
    const g = rgba[off + 1];
    const b = rgba[off + 2];
    const y = 0.299 * r + 0.587 * g + 0.114 * b;
    const cb = 128 - 0.168736 * r - 0.331264 * g + 0.5 * b;
    const cr = 128 + 0.5 * r - 0.418688 * g - 0.081312 * b;
    luma[i] = y;
    if (y > 35 && cb >= 77 && cb <= 129 && cr >= 132 && cr <= 176) {
      skinMask[i] = 1;
    }
  }

  const proposals = [];
  for (const winFrac of [0.16, 0.24, 0.36, 0.5]) {
    const bw = Math.max(18, Math.round(W * winFrac));
    const bh = Math.min(H - 2, Math.round(bw * 1.22));
    const step = Math.max(5, Math.round(bw * 0.32));
    for (let y0 = 0; y0 + bh <= H; y0 += step) {
      for (let x0 = 0; x0 + bw <= W; x0 += step) {
        let skinCnt = 0;
        let upperMean = 0;
        let midMean = 0;
        let uCnt = 0;
        let mCnt = 0;
        for (let y = y0; y < y0 + bh; y += 2) {
          const relY = (y - y0) / bh;
          for (let x = x0; x < x0 + bw; x += 2) {
            const idx = y * W + x;
            skinCnt += skinMask[idx];
            if (relY >= 0.22 && relY <= 0.44) { upperMean += luma[idx]; uCnt += 1; }
            else if (relY > 0.46 && relY <= 0.68) { midMean += luma[idx]; mCnt += 1; }
          }
        }
        const totalSamples = Math.max(1, Math.ceil(bh / 2) * Math.ceil(bw / 2));
        const skinRatio = skinCnt / totalSamples;
        const eyeDip = (midMean / Math.max(1, mCnt)) - (upperMean / Math.max(1, uCnt));
        if (skinRatio >= 0.46 && eyeDip >= 5.5) {
          const score = Math.min(0.86, 0.55 + skinRatio * 0.25 + Math.min(0.1, eyeDip / 120));
          proposals.push({
            bbox_x: x0 / W,
            bbox_y: y0 / H,
            bbox_w: bw / W,
            bbox_h: bh / H,
            confidence: Number(score.toFixed(3)),
          });
        }
      }
    }
  }

  proposals.sort((a, b) => b.confidence - a.confidence);
  const kept = [];
  for (const cand of proposals) {
    const overlaps = kept.some((k) => {
      const ix1 = Math.max(cand.bbox_x, k.bbox_x);
      const iy1 = Math.max(cand.bbox_y, k.bbox_y);
      const ix2 = Math.min(cand.bbox_x + cand.bbox_w, k.bbox_x + k.bbox_w);
      const iy2 = Math.min(cand.bbox_y + cand.bbox_h, k.bbox_y + k.bbox_h);
      const inter = Math.max(0, ix2 - ix1) * Math.max(0, iy2 - iy1);
      const union = cand.bbox_w * cand.bbox_h + k.bbox_w * k.bbox_h - inter;
      return union > 0 && inter / union >= 0.34;
    });
    if (!overlaps) kept.push(cand);
    if (kept.length >= 6) break;
  }
  return kept;
}

function loadImageElementFromUrl(url) {
  return new Promise((resolve, reject) => {
    const img = new Image();
    img.onload = () => resolve(img);
    img.onerror = () => reject(new Error(`Could not decode image ${url}`));
    img.src = url;
  });
}

async function detectFacesForSingleCandidateClient(cand) {
  const mediaId = Number(cand.id);
  const collected = [];

  if (cand.media_type === "image") {
    if (String(cand.extension || "").toLowerCase() !== ".svg") {
      const img = await loadImageElementFromUrl(`/media/${mediaId}`);
      const w = Number(img.naturalWidth) || 0;
      const h = Number(img.naturalHeight) || 0;
      const boxes = await detectFaceBoxesOnDrawableClient(img, w, h);
      boxes.forEach((b) => {
        const ext = extract112CropAndEmbeddingClient(img, w, h, b);
        collected.push({ ...b, frame_sec: null, ...ext, detector_tier: "tier3_browser_canvas" });
      });
    }
  } else if (cand.media_type === "video") {
    const sbList = Array.isArray(cand.storyboard_frames) ? cand.storyboard_frames : [];
    if (sbList.length > 0) {
      for (const sb of sbList.slice(0, 10)) {
        if (!sb || !sb.url) continue;
        try {
          const img = await loadImageElementFromUrl(sb.url);
          const w = Number(img.naturalWidth) || 0;
          const h = Number(img.naturalHeight) || 0;
          const boxes = await detectFaceBoxesOnDrawableClient(img, w, h);
          boxes.forEach((b) => {
            const ext = extract112CropAndEmbeddingClient(img, w, h, b);
            if (!collected.some((prev) => cosineSim128Client(prev.embedding, ext.embedding) >= 0.92)) {
              collected.push({
                ...b,
                frame_sec: Number(sb.frame_sec) || 0,
                ...ext,
                detector_tier: "tier3_browser_canvas",
              });
            }
          });
        } catch {
          // Continue across remaining storyboard frames
        }
      }
    } else {
      // Seek offscreen HTML5 <video> across 4 interior timestamps
      await new Promise((resolve) => {
        const vid = document.createElement("video");
        vid.muted = true;
        vid.playsInline = true;
        vid.preload = "metadata";
        let settled = false;
        const cleanup = () => {
          try { vid.pause(); vid.removeAttribute("src"); vid.load(); } catch {}
        };
        const finish = () => {
          if (settled) return;
          settled = true;
          cleanup();
          resolve();
        };
        const timer = setTimeout(finish, 18000);
        vid.addEventListener("error", () => { clearTimeout(timer); finish(); }, { once: true });
        vid.addEventListener("loadedmetadata", async () => {
          try {
            const dur = Number(vid.duration);
            const vw = Number(vid.videoWidth) || 0;
            const vh = Number(vid.videoHeight) || 0;
            const fracs = Number.isFinite(dur) && dur > 1.5 ? [0.15, 0.38, 0.62, 0.85] : [0.0];
            for (const f of fracs) {
              const ts = Number.isFinite(dur) && dur > 0 ? Math.min(dur - 0.04, dur * f) : 0;
              await new Promise((resSeek) => {
                vid.addEventListener("seeked", () => resSeek(), { once: true });
                vid.currentTime = Math.max(0, ts);
              });
              const boxes = await detectFaceBoxesOnDrawableClient(vid, vw, vh);
              boxes.forEach((b) => {
                const ext = extract112CropAndEmbeddingClient(vid, vw, vh, b);
                if (!collected.some((prev) => cosineSim128Client(prev.embedding, ext.embedding) >= 0.92)) {
                  collected.push({
                    ...b,
                    frame_sec: Number(ts.toFixed(3)),
                    ...ext,
                    detector_tier: "tier3_browser_canvas",
                  });
                }
              });
            }
          } finally {
            clearTimeout(timer);
            finish();
          }
        }, { once: true });
        vid.src = `/media/${mediaId}`;
      });
    }
  }

  return api(`/api/media/${mediaId}/faces/client-detect`, {
    method: "POST",
    body: { faces: collected },
  });
}

// -------------------------------------------------------------------------
// Incremental Face Indexer Status, Polling & Pure-SVG Progress Bar (US-59.3)
// -------------------------------------------------------------------------

function renderFaceIndexBanner(payload) {
  if (!payload) return;
  const total = Number(payload.total_media || 0);
  const indexed = Number(payload.indexed_media || 0);
  const unindexed = Number(payload.unindexed_media || 0);
  const totalFaces = Number(payload.total_faces || 0);
  const engine = payload.engine || {};
  const worker = payload.worker || {};
  const isBusy = Boolean(worker.running || state.faceIndex.clientRunning);

  state.faceIndex.totalMedia = total;
  state.faceIndex.indexedMedia = indexed;
  state.faceIndex.unindexedMedia = unindexed;
  state.faceIndex.totalFaces = totalFaces;

  const tierClass = `rename-status-pill ${engine.has_onnx_models ? "is-synced" : (engine.has_cv2 ? "is-synced" : "is-pending")}`;
  const tierText = engine.label || "Local Face Engine";
  const summaryText = total === 0
    ? "No active photos or videos in current catalog scope"
    : `${indexed.toLocaleString()} / ${total.toLocaleString()} files scanned · ${totalFaces.toLocaleString()} face(s) cached`;
  const startLabel = unindexed === 0 && total > 0
    ? "✓ All Files Scanned for Faces"
    : `⚡ Index Photo & Video Faces (${unindexed.toLocaleString()})`;

  [el.setFaceEngineTierBadge, el.peopleEngineTierBadge, el.hubFaceEngineBadge].forEach((b) => {
    if (!b) return;
    b.className = tierClass;
    b.textContent = b === el.hubFaceEngineBadge
      ? (engine.has_onnx_models ? "Tier 1 ONNX" : (engine.has_cv2 ? "Tier 2 OpenCV" : "Tier 3 Canvas"))
      : tierText;
  });
  [el.setFaceIndexSummaryText, el.peopleIndexSummaryText, el.hubFaceSummaryText].forEach((s) => {
    if (s) s.textContent = summaryText;
  });
  [el.setFaceStartIndexBtn, el.peopleRunFaceIndexBtn, el.hubFaceRunBtn].forEach((btn) => {
    if (!btn) return;
    setButtonDisabled(btn, isBusy || unindexed === 0);
    btn.textContent = btn === el.hubFaceRunBtn
      ? (unindexed === 0 && total > 0 ? "✓ Scanned" : `⚡ Scan (${unindexed.toLocaleString()})`)
      : startLabel;
  });
  [el.setFaceCancelIndexBtn, el.peopleStopFaceIndexBtn, el.hubFaceStopBtn].forEach((btn) => {
    if (btn) btn.hidden = !isBusy;
  });

  [
    { wrap: el.setFaceIndexProgressWrap, fill: el.setFaceIndexProgressFill, txt: el.setFaceIndexProgressText },
    { wrap: el.peopleFaceIndexProgressWrap, fill: el.peopleFaceIndexProgressFill, txt: el.peopleFaceIndexProgressText },
    { wrap: el.hubFaceProgressWrap, fill: el.hubFaceProgressFill, txt: el.hubFaceProgressText },
  ].forEach(({ wrap, fill, txt }) => {
    if (!wrap || !fill || !txt) return;
    if (worker.running) {
      wrap.hidden = false;
      const wTot = Math.max(1, Number(worker.total) || 1);
      const wProc = Number(worker.processed) || 0;
      const pct = Math.min(100, Math.round((wProc / wTot) * 100));
      fill.setAttribute("width", String(pct));
      const curFile = worker.current_filename ? ` — ${worker.current_filename}` : "";
      txt.textContent = `Scanning (${worker.mode}): ${wProc}/${wTot} (${pct}%) · ${Number(worker.faces_found || 0).toLocaleString()} face(s) found${curFile}`;
    } else if (!state.faceIndex.clientRunning) {
      if (worker.finished_at && Number(worker.total) > 0) {
        wrap.hidden = false;
        fill.setAttribute("width", "100");
        txt.textContent = worker.error
          ? `Face indexer error: ${worker.error}`
          : `Last scan: detected ${Number(worker.faces_found || 0).toLocaleString()} face(s) across ${Number(worker.indexed_media || 0).toLocaleString()}/${Number(worker.total || 0).toLocaleString()} file(s).`;
      } else {
        wrap.hidden = true;
      }
    }
  });
  if (typeof syncTopBarIndexerBadge === "function") syncTopBarIndexerBadge();
}

async function refreshFaceIndexStatus() {
  const cid = activeCatalogQueryParam();
  const qs = cid ? `?catalog_id=${encodeURIComponent(cid)}` : "";
  try {
    const info = await api(`/api/people/face-index${qs}`);
    renderFaceIndexBanner(info);
    if (info.worker?.running && !state.faceIndex.pollTimer) {
      startServerFaceIndexPolling();
    }
    return info;
  } catch (err) {
    showToast(err.message, true);
    return null;
  }
}

function startServerFaceIndexPolling() {
  clearInterval(state.faceIndex.pollTimer);
  state.faceIndex.pollTimer = setInterval(async () => {
    const cid = activeCatalogQueryParam();
    const qs = cid ? `?catalog_id=${encodeURIComponent(cid)}` : "";
    try {
      const info = await api(`/api/people/face-index${qs}`);
      renderFaceIndexBanner(info);
      if (!info.worker?.running) {
        clearInterval(state.faceIndex.pollTimer);
        state.faceIndex.pollTimer = null;
        showToast(`Face scan complete: ${Number(info.worker?.faces_found || 0).toLocaleString()} face(s) detected`);
        if (state.pageView === "people" && typeof loadPeopleWorkspace === "function") loadPeopleWorkspace();
      }
    } catch {
      clearInterval(state.faceIndex.pollTimer);
      state.faceIndex.pollTimer = null;
    }
  }, 450);
}

async function runClientCanvasFaceIndexQueue(candidates) {
  if (state.faceIndex.clientRunning || !Array.isArray(candidates) || candidates.length === 0) return;
  state.faceIndex.clientRunning = true;
  state.faceIndex.clientCancel = false;
  if (el.setFaceStartIndexBtn) setButtonDisabled(el.setFaceStartIndexBtn, true);
  if (el.setFaceCancelIndexBtn) el.setFaceCancelIndexBtn.hidden = false;
  if (el.setFaceIndexProgressWrap) el.setFaceIndexProgressWrap.hidden = false;

  let processed = 0;
  let indexedMedia = 0;
  let facesFound = 0;
  let failed = 0;

  try {
    for (const cand of candidates) {
      if (state.faceIndex.clientCancel) break;
      const pct = Math.min(100, Math.round((processed / candidates.length) * 100));
      if (el.setFaceIndexProgressFill) el.setFaceIndexProgressFill.setAttribute("width", String(pct));
      if (el.setFaceIndexProgressText) {
        el.setFaceIndexProgressText.textContent = `Scanning via HTML5 <canvas>: ${processed + 1}/${candidates.length} — ${cand.display_name || cand.filename}`;
      }
      try {
        const res = await detectFacesForSingleCandidateClient(cand);
        if (res && res.ok) {
          indexedMedia += 1;
          facesFound += Number(res.faces_detected || 0);
        } else {
          failed += 1;
        }
      } catch {
        failed += 1;
      }
      processed += 1;
    }

    await api("/api/people/face-index", {
      method: "POST",
      body: {
        action: "complete_client",
        indexed_media: indexedMedia,
        faces_found: facesFound,
        total_count: candidates.length,
        failed_count: failed,
        canceled: state.faceIndex.clientCancel,
      },
    });
    if (el.setFaceIndexProgressFill) el.setFaceIndexProgressFill.setAttribute("width", "100");
    if (el.setFaceIndexProgressText) {
      el.setFaceIndexProgressText.textContent = state.faceIndex.clientCancel
        ? `Paused after ${processed}/${candidates.length} (${facesFound} face(s) detected).`
        : `Completed: detected ${facesFound} face(s) across ${indexedMedia}/${candidates.length} file(s).`;
    }
    showToast(`Detected ${facesFound} face(s) across ${indexedMedia} file(s)`);
  } finally {
    state.faceIndex.clientRunning = false;
    state.faceIndex.clientCancel = false;
    await refreshFaceIndexStatus();
    if (state.pageView === "people" && typeof loadPeopleWorkspace === "function") await loadPeopleWorkspace();
  }
}

async function startFaceIndexing() {
  if (state.faceIndex.clientRunning) return;
  const cid = activeCatalogQueryParam();
  try {
    const res = await api("/api/people/face-index", {
      method: "POST",
      body: { action: "start", catalog_id: cid || "all" },
    });
    renderFaceIndexBanner(res);
    if (!res.started) {
      showToast(res.message || "All files already scanned for faces.");
      return;
    }
    if (res.mode === "tier3_browser_canvas") {
      await runClientCanvasFaceIndexQueue(res.candidates || []);
    } else {
      showToast(res.message);
      startServerFaceIndexPolling();
    }
  } catch (err) {
    showToast(err.message, true);
  }
}

async function cancelFaceIndexing() {
  if (state.faceIndex.clientRunning) {
    state.faceIndex.clientCancel = true;
    showToast("Pausing browser face indexing after current file…");
    return;
  }
  try {
    await api("/api/people/face-index", {
      method: "POST",
      body: { action: "cancel" },
    });
    showToast("Stopping background face indexer…");
  } catch (err) {
    showToast(err.message, true);
  }
}
