/* static/js/18_studio_shell.js — 100vh Studio App Shell, Collapsible 3-Section Left Rail, Command-Bar Popovers & Universal "▶ Play on Main Stage" Routing (Feature F-64) */
"use strict";

function applyStudioRailCollapsedClass(collapsed) {
  const isCollapsed = Boolean(collapsed);
  state.config.studio_rail_collapsed = isCollapsed;
  if (el.studioAppShell) {
    el.studioAppShell.classList.toggle("is-rail-collapsed", isCollapsed);
  }
  if (el.studioRailToggleBtn) {
    el.studioRailToggleBtn.setAttribute("aria-expanded", String(!isCollapsed));
    el.studioRailToggleBtn.title = isCollapsed
      ? "Expand left navigation rail (Shortcut: [)"
      : "Collapse left navigation rail to icons (Shortcut: [)";
  }
}

async function toggleStudioLeftRail(forceCollapsed = null) {
  const nextCollapsed = forceCollapsed !== null
    ? Boolean(forceCollapsed)
    : !Boolean(state.config.studio_rail_collapsed);
  applyStudioRailCollapsedClass(nextCollapsed);
  try {
    await saveSettings({ studio_rail_collapsed: nextCollapsed });
  } catch {}
}

function closeScanFolderPopover({ restoreFocus = false } = {}) {
  if (!el.scanFolderPopover || el.scanFolderPopover.hidden) return;
  el.scanFolderPopover.hidden = true;
  if (el.scanPopoverBtn) {
    el.scanPopoverBtn.setAttribute("aria-expanded", "false");
    if (restoreFocus) el.scanPopoverBtn.focus();
  }
}

function closeIndexerHubPopover({ restoreFocus = false } = {}) {
  if (!el.indexerHubPopover || el.indexerHubPopover.hidden) return;
  el.indexerHubPopover.hidden = true;
  if (el.indexerPopoverBtn) {
    el.indexerPopoverBtn.setAttribute("aria-expanded", "false");
    if (restoreFocus) el.indexerPopoverBtn.focus();
  }
}

function closeAllStudioCommandPopovers() {
  closeScanFolderPopover();
  closeIndexerHubPopover();
  if (typeof closeThemePickerPopover === "function") closeThemePickerPopover();
  if (typeof closeUserPopover === "function") closeUserPopover();
}

function toggleScanFolderPopover() {
  if (!el.scanFolderPopover) return;
  const willOpen = el.scanFolderPopover.hidden;
  closeAllStudioCommandPopovers();
  if (willOpen) {
    el.scanFolderPopover.hidden = false;
    el.scanPopoverBtn?.setAttribute("aria-expanded", "true");
    el.rootPath?.focus();
  }
}

async function toggleIndexerHubPopover() {
  if (!el.indexerHubPopover) return;
  const willOpen = el.indexerHubPopover.hidden;
  closeAllStudioCommandPopovers();
  if (willOpen) {
    el.indexerHubPopover.hidden = false;
    el.indexerPopoverBtn?.setAttribute("aria-expanded", "true");
    await Promise.all([
      typeof refreshVideoFingerprintIndexStatus === "function" ? refreshVideoFingerprintIndexStatus() : Promise.resolve(),
      typeof refreshFaceIndexStatus === "function" ? refreshFaceIndexStatus() : Promise.resolve(),
    ]);
  }
}

function syncTopBarIndexerBadge() {
  if (!el.indexerActiveBadge || !el.indexerPopoverBtn) return;
  const vidBusy = Boolean(state.videoIndex?.pollTimer || state.videoIndex?.clientRunning);
  const faceBusy = Boolean(state.faceIndex?.pollTimer || state.faceIndex?.clientRunning);
  const runningWorkers = (vidBusy ? 1 : 0) + (faceBusy ? 1 : 0);
  const pendingWork = Number(state.videoIndex?.unindexedVideos || 0) + Number(state.faceIndex?.unindexedMedia || 0);

  el.indexerPopoverBtn.classList.toggle("is-running", runningWorkers > 0);
  if (runningWorkers > 0) {
    el.indexerActiveBadge.hidden = false;
    el.indexerActiveBadge.textContent = `${runningWorkers} active`;
  } else if (pendingWork > 0) {
    el.indexerActiveBadge.hidden = false;
    el.indexerActiveBadge.textContent = pendingWork.toLocaleString();
  } else {
    el.indexerActiveBadge.hidden = true;
  }
}

function syncNowPlayingStagePill() {
  if (!el.nowPlayingStageBtn || !el.nowPlayingStageLabel) return;
  const media = state.currentMedia;
  if (!media || state.pageView === "assign") {
    el.nowPlayingStageBtn.hidden = true;
    return;
  }
  const title = media.display_name || media.filename || `Media #${media.id}`;
  const glyph = el.nowPlayingStageBtn.querySelector(".stage-live-glyph");
  if (glyph) glyph.textContent = media.media_type === "video" ? "▶" : "🖼";
  el.nowPlayingStageLabel.textContent = `Stage: ${title}`;
  el.nowPlayingStageBtn.title = `Return to Weaver Main Stage — ${title}`;
  el.nowPlayingStageBtn.hidden = false;
}

async function returnToMainStageFromPill() {
  closeAllStudioCommandPopovers();
  if (typeof closeRelatedMiniPlayer === "function") closeRelatedMiniPlayer();
  if (state.pageView !== "assign") {
    pushNavCheckpoint();
    switchView("assign");
  }
  if (state.currentVideo) {
    state.currentVideo.focus();
  } else if (el.mediaStage) {
    el.mediaStage.scrollIntoView({ behavior: "smooth", block: "nearest" });
  }
}

async function openMediaOnMainStage(mediaId, {
  filterTagId = null,
  mediaType = "",
  reaction = "",
  searchQ = "",
  seekSec = null,
  autoplay = true,
} = {}) {
  if (!mediaId) return;
  closeAllStudioCommandPopovers();
  if (typeof closeRelatedMiniPlayer === "function") closeRelatedMiniPlayer();
  if (typeof closeVideoCompareModal === "function" && state.videoCompare?.open) {
    closeVideoCompareModal();
  }

  state.pendingStageAutoplay = Boolean(autoplay);
  if (seekSec !== null && seekSec !== undefined && Number.isFinite(Number(seekSec))) {
    state.pendingVideoSeekSec = Number(seekSec);
    state.pendingSeekShouldPlay = Boolean(autoplay);
  } else {
    state.pendingSeekShouldPlay = false;
  }

  await navigateToMediaInReview(Number(mediaId), {
    filterTagId,
    mediaType,
    reaction,
    searchQ,
    seekToThumbSec: (seekSec !== null && seekSec !== undefined && Number.isFinite(Number(seekSec)))
      ? Number(seekSec)
      : null,
  });

  if (el.studioMainViewport) {
    el.studioMainViewport.scrollTo({ top: 0, behavior: "auto" });
  }
  syncNowPlayingStagePill();
}
