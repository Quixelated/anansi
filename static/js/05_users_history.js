/* static/js/05_users_history.js — User Accounts (F-31), User Activity History (F-33) & DB Import (F-24) */
"use strict";

function syncActiveUserBadge(username) {
  const uname = String(username || state.config.active_username || "Quix").trim() || "Quix";
  state.users.active = uname;
  if (el.activeUserLabel) el.activeUserLabel.textContent = uname;
  const userObj = (state.users.list || []).find((u) => u.username.toLowerCase() === uname.toLowerCase());
  if (el.activeUserDot && userObj && userObj.avatar_color) {
    el.activeUserDot.style.background = userObj.avatar_color;
  }
}

async function loadUsersList() {
  try {
    const res = await api("/api/users");
    state.users.active = res.active_username || "Quix";
    state.users.list = res.users || [];
    syncActiveUserBadge(state.users.active);
    renderPreviousUsersList();
    syncActivityUserDropdown();
    if (typeof syncCommentUsernameControls === "function") syncCommentUsernameControls();
  } catch (err) {
    showToast(err.message, true);
  }
}

function renderPreviousUsersList() {
  if (!el.previousUsersList) return;
  el.previousUsersList.replaceChildren();
  (state.users.list || []).forEach((u) => {
    const btn = document.createElement("button");
    btn.type = "button";
    const isAct = u.username.toLowerCase() === (state.users.active || "").toLowerCase();
    btn.className = `prev-user-row${isAct ? " is-active" : ""}`;
    const left = document.createElement("strong");
    left.textContent = `${isAct ? "✓ " : ""}${u.username}`;
    const right = document.createElement("span");
    right.className = "tag-usage";
    right.textContent = `${Number(u.event_count || 0).toLocaleString()} actions`;
    btn.append(left, right);
    btn.addEventListener("click", () => switchActiveUser(u.username));
    el.previousUsersList.append(btn);
  });
}

async function switchActiveUser(rawUsername) {
  const uname = String(rawUsername || "").trim();
  if (!uname) return;
  try {
    const res = await api("/api/users/active", { method: "POST", body: { username: uname } });
    state.config.active_username = res.user.username;
    el.usernameInput.value = "";
    el.userAccountPopover.hidden = true;
    el.activeUserBtn.setAttribute("aria-expanded", "false");
    await loadUsersList();
    if (state.pageView === "activity") await loadUserActivityDashboard();
    showToast(`Active user: ${res.user.username}`);
  } catch (err) {
    showToast(err.message, true);
  }
}

async function generateFolkloreNameSuggestions() {
  try {
    const res = await api("/api/users/generate-name");
    el.folkloreSuggestionsList.replaceChildren();
    el.folkloreSuggestionsList.hidden = false;
    (res.suggestions || []).forEach((name) => {
      const chip = document.createElement("button");
      chip.type = "button";
      chip.className = "folklore-chip";
      chip.textContent = name;
      chip.title = `Switch active user to ${name}`;
      chip.addEventListener("click", () => switchActiveUser(name));
      el.folkloreSuggestionsList.append(chip);
    });
  } catch (err) {
    showToast(err.message, true);
  }
}

function recordMediaReviewedEvent(mediaId) {
  if (!mediaId) return;
  api("/api/user-history/review", {
    method: "POST",
    body: { media_id: mediaId },
  }).catch(() => {});
}

function syncActivityUserDropdown() {
  if (!el.activityUserFilter) return;
  const prev = el.activityUserFilter.value;
  el.activityUserFilter.replaceChildren();
  const allOpt = document.createElement("option");
  allOpt.value = "";
  allOpt.textContent = "All users";
  el.activityUserFilter.append(allOpt);
  (state.users.list || []).forEach((u) => {
    const opt = document.createElement("option");
    opt.value = u.username;
    opt.textContent = `${u.username} (${u.event_count || 0})`;
    el.activityUserFilter.append(opt);
  });
  if ([...el.activityUserFilter.options].some((o) => o.value === prev)) {
    el.activityUserFilter.value = prev;
  }
}

async function loadUserActivityDashboard() {
  try {
    const uname = el.activityUserFilter ? el.activityUserFilter.value : "";
    const cat = el.activityCategoryFilter ? el.activityCategoryFilter.value : "";
    const q = el.activitySearchInput ? el.activitySearchInput.value.trim() : "";

    const sumQuery = uname ? `?username=${encodeURIComponent(uname)}` : "";
    const evParams = new URLSearchParams();
    if (uname) evParams.set("username", uname);
    if (cat) evParams.set("category", cat);
    if (q) evParams.set("q", q);

    const [summary, evRes] = await Promise.all([
      api(`/api/user-history/summary${sumQuery}`),
      api(`/api/user-history?${evParams.toString()}`),
    ]);

    const m = summary.metrics || {};
    el.actDistinctReviewed.textContent = Number(m.distinct_files_reviewed || 0).toLocaleString();
    el.actTotalReviews.textContent = Number(m.total_review_views || 0).toLocaleString();
    el.actTagsAdded.textContent = Number(m.tags_added || 0).toLocaleString();
    el.actTagsRemoved.textContent = Number(m.tags_removed || 0).toLocaleString();
    el.actHeartsLeft.textContent = Number(m.hearts_left || 0).toLocaleString();
    el.actMediaHearted.textContent = Number(m.media_hearted || 0).toLocaleString();
    el.actEmojisLeft.textContent = Number(m.custom_emojis_left || 0).toLocaleString();
    el.actMediaEmojied.textContent = Number(m.media_emojied || 0).toLocaleString();
    el.actTotalEvents.textContent = Number(m.total_events || 0).toLocaleString();
    el.actFavsAdded.textContent = Number(m.favorites_added || 0).toLocaleString();

    // Render Reacted Videos & Images list
    el.activityReactedMediaList.replaceChildren();
    const reacted = summary.reacted_files || [];
    if (reacted.length === 0) {
      const emp = document.createElement("div");
      emp.className = "tag-list-empty";
      emp.textContent = "No hearts or custom emojis logged yet.";
      el.activityReactedMediaList.append(emp);
    } else {
      reacted.forEach((rm) => {
        const row = document.createElement("div");
        row.className = "activity-item-row";
        const left = document.createElement("div");
        const title = document.createElement("strong");
        title.textContent = `${rm.media_type === "video" ? "🎬" : "🖼"} ${rm.title}`;
        const emojisTxt = (rm.emoji_breakdown || []).map((e) => `${e.emoji}×${e.count}`).join(" ");
        const sub = document.createElement("div");
        sub.className = "media-path";
        sub.textContent = `♥ ${rm.hearts_left} heart(s) · ${rm.emojis_left} emoji(s) ${emojisTxt ? `(${emojisTxt})` : ""}`;
        left.append(title, sub);

        const actGroup = document.createElement("div");
        actGroup.className = "rename-row-actions";
        const tagBtn = document.createElement("button");
        tagBtn.type = "button";
        tagBtn.className = "mini-button";
        tagBtn.textContent = "🏷 Tags";
        tagBtn.disabled = !rm.available;
        tagBtn.addEventListener("click", () => openQuickMediaTagModal(rm.media_id, { source: "activity" }));
        const openBtn = document.createElement("button");
        openBtn.type = "button";
        openBtn.className = "mini-button";
        openBtn.textContent = "▶ Stage";
        openBtn.disabled = !rm.available;
        openBtn.addEventListener("click", () => openMediaOnMainStage(rm.media_id, { autoplay: true }));
        actGroup.append(tagBtn, openBtn);
        row.append(left, actGroup);
        el.activityReactedMediaList.append(row);
      });
    }

    // Render Top Tags Added list
    el.activityTopTagsList.replaceChildren();
    const topTags = summary.top_tags_added || [];
    if (topTags.length === 0) {
      const emp = document.createElement("div");
      emp.className = "tag-list-empty";
      emp.textContent = "No tag additions logged yet.";
      el.activityTopTagsList.append(emp);
    } else {
      topTags.forEach((tt) => {
        const row = document.createElement("div");
        row.className = "activity-item-row";
        const lbl = document.createElement("strong");
        lbl.textContent = `# ${tt.tag_name}`;
        const right = document.createElement("div");
        right.className = "rename-row-actions";
        const cnt = document.createElement("span");
        cnt.className = "rename-status-pill is-synced";
        cnt.textContent = `+${Number(tt.times_added || 0).toLocaleString()}`;
        const browseBtn = document.createElement("button");
        browseBtn.type = "button";
        browseBtn.className = "mini-button";
        browseBtn.textContent = "Browse";
        browseBtn.addEventListener("click", () => navigateToTagInLibrary(tt.tag_id));
        right.append(cnt, browseBtn);
        row.append(lbl, right);
        el.activityTopTagsList.append(row);
      });
    }

    // Render Chronological Activity Timeline
    el.activityTimelineList.replaceChildren();
    const events = evRes.events || [];
    if (events.length === 0) {
      const emp = document.createElement("div");
      emp.className = "tag-list-empty";
      emp.textContent = "No activity events match the active filters.";
      el.activityTimelineList.append(emp);
    } else {
      events.forEach((ev) => {
        const row = document.createElement("div");
        row.className = "activity-item-row";
        const left = document.createElement("div");
        const topLine = document.createElement("div");
        const uBadge = document.createElement("span");
        uBadge.className = "trk-id-code";
        uBadge.textContent = ev.username;
        const cBadge = document.createElement("span");
        cBadge.className = "tag-badge-prio";
        cBadge.textContent = ev.category;
        const sumSpan = document.createElement("span");
        sumSpan.textContent = ` ${ev.summary}`;
        topLine.append(uBadge, document.createTextNode(" "), cBadge, sumSpan);

        const timeLine = document.createElement("div");
        timeLine.className = "media-path";
        timeLine.textContent = ev.created_at;
        left.append(topLine, timeLine);

        row.append(left);
        if (ev.media_id && Number(ev.media_missing) === 0 && Number(ev.media_recycled) === 0) {
          const actGroup = document.createElement("div");
          actGroup.className = "rename-row-actions";
          const tagBtn = document.createElement("button");
          tagBtn.type = "button";
          tagBtn.className = "mini-button";
          tagBtn.textContent = "🏷 Tags";
          tagBtn.addEventListener("click", () => openQuickMediaTagModal(ev.media_id, { source: "activity" }));
          const openBtn = document.createElement("button");
          openBtn.type = "button";
          openBtn.className = "mini-button";
          openBtn.textContent = "▶ Stage";
          openBtn.addEventListener("click", () => openMediaOnMainStage(ev.media_id, { autoplay: true }));
          actGroup.append(tagBtn, openBtn);
          row.append(actGroup);
        }
        el.activityTimelineList.append(row);
      });
    }
  } catch (err) {
    showToast(err.message, true);
  }
}

// -------------------------------------------------------------------------
// Feature F-24, F-47 & B-003: Previous-Version SQLite Database & Thumbnail Import Modal
// -------------------------------------------------------------------------

function setDbImportModalStatusBox(message, mode = "success") {
  if (!el.modalDbImportResult) return;
  if (!message) {
    el.modalDbImportResult.hidden = true;
    el.modalDbImportResult.textContent = "";
    return;
  }
  el.modalDbImportResult.hidden = false;
  el.modalDbImportResult.className = `db-import-result-box${mode === "error" ? " is-error" : (mode === "busy" ? " is-busy" : "")}`;
  el.modalDbImportResult.textContent = message;
}

function formatImportResultSummary(res) {
  const thumbTotal = (Number(res.thumbnails_copied) || 0) + (Number(res.storyboard_frames_copied) || 0);
  const parts = [
    `+${Number(res.media_imported || 0).toLocaleString()} new file(s)`,
  ];
  if (Number(res.media_merged) > 0) {
    parts.push(`${Number(res.media_merged).toLocaleString()} existing merged`);
  }
  parts.push(`+${Number(res.tags_imported || 0).toLocaleString()} tag(s)`);
  if (Number(res.catalogs_imported) > 0) {
    parts.push(`+${Number(res.catalogs_imported).toLocaleString()} catalog(s)`);
  }
  parts.push(`${thumbTotal.toLocaleString()} thumbnail(s) (${res.thumbnails_copied || 0} cover, ${res.storyboard_frames_copied || 0} storyboard)`);
  if (Number(res.comments_imported) > 0) {
    parts.push(`+${Number(res.comments_imported).toLocaleString()} comment(s)`);
  }
  if (Number(res.presets_imported) > 0) {
    parts.push(`+${Number(res.presets_imported).toLocaleString()} preset(s)`);
  }
  return `✓ Import complete: ${parts.join(" · ")}.`;
}

async function openDbImportModal(triggerEl = null) {
  state.dbImportReturnFocus = triggerEl || document.activeElement;
  if (el.dbImportModal) {
    el.dbImportModal.hidden = false;
  }
  setDbImportModalStatusBox("", "success");
  await loadDbImportStatus();
  if (el.modalUploadDbBtn) el.modalUploadDbBtn.focus();
}

function closeDbImportModal() {
  if (el.dbImportModal) {
    el.dbImportModal.hidden = true;
  }
  if (state.dbImportReturnFocus && typeof state.dbImportReturnFocus.focus === "function") {
    state.dbImportReturnFocus.focus();
  }
  state.dbImportReturnFocus = null;
}

function renderDiscoveredCandidatesInto(containerEl, candidates) {
  if (!containerEl) return;
  containerEl.replaceChildren();
  if (!candidates || candidates.length === 0) {
    const emp = document.createElement("div");
    emp.className = "tag-list-empty";
    emp.textContent = "No sibling previous-version SQLite databases auto-detected yet. Use “Browse .sqlite3 File…” above or enter a file path below.";
    containerEl.append(emp);
    return;
  }

  candidates.forEach((cand) => {
    const row = document.createElement("div");
    row.className = "discovered-db-row";
    const left = document.createElement("div");
    left.className = "discovered-db-info";
    const title = document.createElement("strong");
    const countsPart = (cand.media_count || cand.tag_count)
      ? ` — ${Number(cand.media_count || 0).toLocaleString()} files · ${Number(cand.tag_count || 0).toLocaleString()} tags`
      : "";
    title.textContent = `${cand.folder_label} / ${cand.filename}${countsPart}`;
    const sub = document.createElement("div");
    sub.className = "media-path";
    const thumbHint = cand.has_thumbnails_dir
      ? ` · 🖼 ${Number(cand.thumbnail_files_available || 0).toLocaleString()} thumbnail file(s) ready`
      : " · no sibling thumbnails/ folder";
    sub.textContent = `${cand.path} · ${humanBytes(cand.size_bytes)}${thumbHint}`;
    left.append(title, sub);

    const impBtn = document.createElement("button");
    impBtn.type = "button";
    impBtn.className = "button button-primary";
    impBtn.textContent = "Import Now";
    impBtn.addEventListener("click", () => executeSqliteDbImport(cand.path));
    row.append(left, impBtn);
    containerEl.append(row);
  });
}

async function loadDbImportStatus() {
  try {
    const info = await api("/api/db/import-status");
    const importedFrom = info.db_imported_from || "";
    const candidates = info.candidates || [];
    const statusText = importedFrom
      ? `Active DB: ${info.active_db_path} · Last imported from: ${importedFrom}`
      : `Active DB: ${info.active_db_path} · ${candidates.length} previous-version database(s) auto-detected`;

    if (el.dbImportedFromLabel) el.dbImportedFromLabel.textContent = statusText;
    if (el.modalDbStatusBanner) el.modalDbStatusBanner.textContent = statusText;
    if (el.catalogsDbStatusText) el.catalogsDbStatusText.textContent = statusText;

    renderDiscoveredCandidatesInto(el.discoveredDbsList, candidates);
    renderDiscoveredCandidatesInto(el.modalDiscoveredDbsList, candidates);
    renderDiscoveredCandidatesInto(el.catalogsDiscoveredDbsList, candidates);
  } catch (err) {
    setDbImportModalStatusBox(err.message, "error");
    showToast(err.message, true);
  }
}

async function refreshWorkspaceAfterDbImport(res) {
  await Promise.all([
    refreshStats(),
    loadTags(),
    loadExtensions(""),
    loadUsedEmojis(),
    loadCatalogs(),
    loadFilterPresets(),
    loadUsersList(),
    loadDbImportStatus(),
  ]);
  if (state.pageView === "library") await loadLibraryMedia(false);
  else if (state.pageView === "collections") await loadCollections();
  else if (state.pageView === "catalogs") renderCatalogsList();
  else if (state.pageView === "activity") await loadUserActivityDashboard();
  else await loadQueue(null);

  const msg = formatImportResultSummary(res);
  setDbImportModalStatusBox(msg, "success");
  showToast(msg);
}

async function executeSqliteDbImport(sourcePath, thumbnailsDir = "") {
  const target = String(sourcePath || "").trim();
  if (!target) {
    const msg = "Enter a local .sqlite3 file path or use “Browse .sqlite3 File…” above.";
    setDbImportModalStatusBox(msg, "error");
    showToast(msg, true);
    return;
  }
  setDbImportModalStatusBox(`Importing SQLite database from ${target}…`, "busy");
  try {
    const res = await api("/api/db/import", {
      method: "POST",
      body: {
        source_path: target,
        thumbnails_dir: String(thumbnailsDir || "").trim(),
      },
    });
    await refreshWorkspaceAfterDbImport(res);
  } catch (err) {
    setDbImportModalStatusBox(err.message, "error");
    showToast(err.message, true);
  }
}

async function uploadAndImportPickedSqliteFile() {
  const file = el.modalDbFileInput?.files?.[0];
  if (!file) {
    if (el.modalDbFileInput) el.modalDbFileInput.click();
    return;
  }
  const thumbsDir = el.modalDbUploadThumbsInput ? el.modalDbUploadThumbsInput.value.trim() : "";
  setButtonDisabled(el.modalUploadDbBtn, true);
  setDbImportModalStatusBox(`Uploading & importing “${file.name}” (${humanBytes(file.size)})…`, "busy");

  try {
    const resp = await fetch("/api/db/import-upload", {
      method: "POST",
      headers: {
        "Content-Type": "application/octet-stream",
        "X-Filename": encodeURIComponent(file.name),
        "X-Thumbnails-Dir": encodeURIComponent(thumbsDir),
      },
      body: file,
    });
    const text = await resp.text();
    let res;
    try { res = text ? JSON.parse(text) : {}; }
    catch { res = { error: text || `HTTP ${resp.status}` }; }
    if (!resp.ok) {
      throw new Error(res.error || `Import failed (${resp.status})`);
    }
    el.modalDbFileInput.value = "";
    if (el.modalSelectedDbFileLabel) {
      el.modalSelectedDbFileLabel.textContent = `Imported: ${file.name} (${humanBytes(file.size)})`;
    }
    await refreshWorkspaceAfterDbImport(res);
  } catch (err) {
    setDbImportModalStatusBox(err.message, "error");
    showToast(err.message, true);
  } finally {
    setButtonDisabled(el.modalUploadDbBtn, false);
  }
}
