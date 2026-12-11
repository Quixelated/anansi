/* static/js/11_hover_scrub.js — Automatic 1.5s Sequential Hover Thumbnail Scrub (Feature F-53) */
"use strict";

const SCRUB_SVG_NS = "http://www.w3.org/2000/svg";
const activeScrubCancels = new Set();

function stopAllActiveThumbnailScrubs() {
  activeScrubCancels.forEach((stopFn) => {
    try { stopFn(); } catch {}
  });
  activeScrubCancels.clear();
}

function buildAvailableThumbnailSequence(item) {
  if (!item) return [];
  const rawSb = Array.isArray(item.storyboard_frames) ? item.storyboard_frames : [];
  const frames = [];
  const seenUrls = new Set();

  const pushUnique = (url, frameSec) => {
    const clean = String(url || "").trim();
    if (!clean || seenUrls.has(clean)) return;
    seenUrls.add(clean);
    frames.push({
      url: clean,
      frame_sec: frameSec !== null && frameSec !== undefined && Number.isFinite(Number(frameSec))
        ? Number(frameSec)
        : null,
    });
  };

  if (item.thumbnail_is_manual && item.has_thumbnail && item.thumbnail_url) {
    pushUnique(item.thumbnail_url, item.thumbnail_frame_sec);
  }
  rawSb.forEach((fr) => {
    if (fr && fr.url) pushUnique(fr.url, fr.frame_sec);
  });
  if (item.has_thumbnail && item.thumbnail_url && frames.length <= 1) {
    pushUnique(item.thumbnail_url, item.thumbnail_frame_sec);
  }
  return frames;
}

function createScrubProgressSvgElement() {
  const svg = document.createElementNS(SCRUB_SVG_NS, "svg");
  svg.setAttribute("viewBox", "0 0 100 3");
  svg.setAttribute("preserveAspectRatio", "none");
  svg.setAttribute("class", "hover-scrub-svg");
  svg.setAttribute("aria-hidden", "true");

  const track = document.createElementNS(SCRUB_SVG_NS, "rect");
  track.setAttribute("x", "0");
  track.setAttribute("y", "0");
  track.setAttribute("width", "100");
  track.setAttribute("height", "3");
  track.setAttribute("fill", "#1a2030");

  const fill = document.createElementNS(SCRUB_SVG_NS, "rect");
  fill.setAttribute("x", "0");
  fill.setAttribute("y", "0");
  fill.setAttribute("width", "0");
  fill.setAttribute("height", "3");
  fill.setAttribute("fill", "#f0b965");

  svg.append(track, fill);
  return { svg, fill };
}

function attachHoverThumbnailScrub(containerEl, imgEl, item, { showOverlay = true, compactBadge = false } = {}) {
  if (!containerEl || !imgEl || !item) return;
  const frames = buildAvailableThumbnailSequence(item);
  if (frames.length <= 1) return;

  const restingUrl = imgEl.getAttribute("src") || frames[0].url;
  let badgeEl = null;
  let progSvg = null;
  let progFill = null;

  if (showOverlay) {
    const countBadge = document.createElement("span");
    countBadge.className = "card-filmstrip-badge";
    countBadge.textContent = `🎞 ${frames.length}`;
    containerEl.append(countBadge);

    badgeEl = document.createElement("span");
    badgeEl.className = "hover-scrub-badge";
    badgeEl.hidden = true;

    const built = createScrubProgressSvgElement();
    progSvg = built.svg;
    progFill = built.fill;
    progSvg.hidden = true;
    containerEl.append(badgeEl, progSvg);
  }

  let timerId = null;
  let curIdx = 0;

  const renderFrame = (idx) => {
    const fr = frames[idx];
    if (!fr) return;
    imgEl.src = fr.url;
    if (badgeEl && progSvg && progFill) {
      badgeEl.hidden = false;
      const tc = !compactBadge && fr.frame_sec !== null ? ` · ⏱ ${formatTimecode(fr.frame_sec)}` : "";
      badgeEl.textContent = `▶ ${idx + 1}/${frames.length}${tc}`;
      progSvg.hidden = false;
      const pct = Math.round(((idx + 1) / frames.length) * 100);
      progFill.setAttribute("width", String(pct));
    }
  };

  const stopScrub = () => {
    if (timerId !== null) {
      clearInterval(timerId);
      timerId = null;
    }
    activeScrubCancels.delete(stopScrub);
    imgEl.src = restingUrl;
    if (badgeEl) badgeEl.hidden = true;
    if (progSvg) progSvg.hidden = true;
  };

  containerEl.addEventListener("pointerenter", () => {
    stopScrub();
    curIdx = 0;
    renderFrame(curIdx);

    const intervalMs = Math.max(300, Math.min(5000, Number(state.config.thumbnail_scrub_interval_ms) || 1500));
    activeScrubCancels.add(stopScrub);
    timerId = setInterval(() => {
      if (!containerEl.isConnected) {
        stopScrub();
        return;
      }
      curIdx = (curIdx + 1) % frames.length;
      renderFrame(curIdx);
    }, intervalMs);
  });

  containerEl.addEventListener("pointerleave", stopScrub);
}
