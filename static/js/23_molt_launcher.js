/* static/js/23_molt_launcher.js — Epic E-01 (`Molt`): New Version Launcher & App-Folder Data Pre-Loader (F-82, F-83, F-84) */
"use strict";

function setMoltStatusMessage(message, kind = "info") {
  if (!el.moltStatusBox) return;
  if (!message) {
    el.moltStatusBox.hidden = true;
    el.moltStatusBox.textContent = "";
    return;
  }
  el.moltStatusBox.hidden = false;
  el.moltStatusBox.className = `db-import-result-box${kind === "error" ? " is-error" : (kind === "success" ? " is-success" : "")}`;
  el.moltStatusBox.textContent = message;
}

function openMoltUpgradeModal() {
  if (!el.moltUpgradeModal) return;
  el.moltUpgradeModal.hidden = false;
  setMoltStatusMessage("");
  refreshMoltCandidates();
  setTimeout(() => el.moltTargetSpecInput?.focus(), 40);
}

function closeMoltUpgradeModal() {
  if (!el.moltUpgradeModal || state.molt.launching) return;
  el.moltUpgradeModal.hidden = true;
}

function renderMoltCarryoverChecklist(carryover) {
  if (!el.moltCarryoverChecklist) return;
  el.moltCarryoverChecklist.replaceChildren();
  if (!carryover) return;

  const dbc = carryover.db_counts || {};
  if (el.moltCurrentStatusBanner) {
    el.moltCurrentStatusBanner.textContent =
      `Running ${carryover.current_build_label || ""} (v${carryover.current_app_version || "?"}) · ` +
      `${Number(dbc.media || 0).toLocaleString()} media · ${Number(dbc.tags || 0).toLocaleString()} tags · ` +
      `${Number(dbc.relationships || 0).toLocaleString()} Rel-* relationships · ` +
      `${Number(carryover.in_app_total_files || 0).toLocaleString()} app-folder asset file(s) (${humanBytes(carryover.in_app_total_bytes || 0)}) ready to pre-load.`;
  }

  (carryover.assets || []).forEach((asset) => {
    const card = document.createElement("div");
    card.className = "molt-carryover-item";

    const top = document.createElement("div");
    top.className = "molt-carryover-item-top";
    const lbl = document.createElement("strong");
    lbl.textContent = asset.label;
    const badge = document.createElement("span");
    badge.className = `rename-status-pill ${asset.stored_in_app_folder ? "is-synced" : "is-pending"}`;
    badge.textContent = asset.stored_in_app_folder ? "✓ Pre-Load to New App" : "↗ External (Kept Linked)";
    top.append(lbl, badge);

    const sub = document.createElement("div");
    sub.className = "molt-carryover-path";
    const countTxt = `${Number(asset.file_count || 0).toLocaleString()} file(s) · ${humanBytes(asset.size_bytes || 0)}`;
    sub.textContent = asset.stored_in_app_folder
      ? `${asset.relative_to_app || asset.path} (${countTxt})`
      : `${asset.path} (${countTxt})`;

    card.append(top, sub);
    el.moltCarryoverChecklist.append(card);
  });
}

function renderMoltCandidatesList(candidates) {
  if (!el.moltCandidatesList) return;
  el.moltCandidatesList.replaceChildren();
  const list = Array.isArray(candidates) ? candidates : [];

  if (list.length === 0) {
    const emp = document.createElement("div");
    emp.className = "tag-list-empty";
    emp.textContent =
      "No local anansi-v*.zip archives or sibling folders detected yet. Use “Pick .zip File…” above or enter a version/path.";
    el.moltCandidatesList.append(emp);
    return;
  }

  // Pre-fill target input with the newest discovered upgrade if input is currently blank
  if (el.moltTargetSpecInput && !el.moltTargetSpecInput.value.trim()) {
    const firstNewer = list.find((c) => c.is_newer) || list[0];
    if (firstNewer) {
      el.moltTargetSpecInput.value = firstNewer.path;
    }
  }

  list.forEach((cand) => {
    const row = document.createElement("div");
    row.className = "discovered-db-row";

    const info = document.createElement("div");
    info.className = "discovered-db-info";
    const title = document.createElement("strong");
    const kindIcon = cand.kind === "zip" ? "📦" : "📁";
    const newTag = cand.is_newer ? " · ★ NEWER" : "";
    title.textContent = `${kindIcon} ${cand.filename} — ${cand.version_label || "anansi"}${newTag}`;

    const sub = document.createElement("div");
    sub.className = "media-path";
    const sizePart = cand.kind === "zip" ? ` · ${humanBytes(cand.size_bytes || 0)}` : " · Extracted folder";
    sub.textContent = `${cand.path}${sizePart}`;
    info.append(title, sub);

    const actions = document.createElement("div");
    actions.className = "molt-candidate-actions";

    const useBtn = document.createElement("button");
    useBtn.type = "button";
    useBtn.className = "mini-button";
    useBtn.textContent = "Select";
    useBtn.addEventListener("click", () => {
      if (el.moltTargetSpecInput) {
        el.moltTargetSpecInput.value = cand.path;
        el.moltTargetSpecInput.focus();
      }
    });

    const launchBtn = document.createElement("button");
    launchBtn.type = "button";
    launchBtn.className = "button button-primary";
    launchBtn.textContent = "⬆ Molt Now";
    launchBtn.addEventListener("click", () => {
      if (el.moltTargetSpecInput) el.moltTargetSpecInput.value = cand.path;
      executeMoltVersionLaunch();
    });

    actions.append(useBtn, launchBtn);
    row.append(info, actions);
    el.moltCandidatesList.append(row);
  });
}

async function refreshMoltCandidates() {
  const customDir = (el.moltSearchDirInput?.value || "").trim();
  const qs = customDir ? `?search_dir=${encodeURIComponent(customDir)}` : "";
  try {
    const data = await api(`/api/molt/candidates${qs}`);
    state.molt.candidates = data.candidates || [];
    state.molt.carryover = data.carryover || null;
    renderMoltCarryoverChecklist(state.molt.carryover);
    renderMoltCandidatesList(state.molt.candidates);
    return data;
  } catch (err) {
    setMoltStatusMessage(err.message, "error");
    return null;
  }
}

async function stagePickedMoltZipFile(fileObj) {
  if (!fileObj) return;
  setMoltStatusMessage(`Staging “${fileObj.name}” (${humanBytes(fileObj.size)}) locally…`, "info");
  try {
    const resp = await fetch("/api/molt/stage-zip", {
      method: "POST",
      headers: {
        "Content-Type": "application/octet-stream",
        "X-Filename": encodeURIComponent(fileObj.name),
      },
      body: fileObj,
    });
    const data = await resp.json();
    if (!resp.ok) {
      throw new Error(data.error || "Failed to stage .zip package.");
    }
    const cand = data.candidate;
    if (el.moltTargetSpecInput && cand?.path) {
      el.moltTargetSpecInput.value = cand.path;
    }
    setMoltStatusMessage(
      `Staged “${cand.filename}” (${cand.version_label}) — click “⬆ Molt & Launch New Version” to unzip, pre-load data & switch!`,
      "success",
    );
    await refreshMoltCandidates();
  } catch (err) {
    setMoltStatusMessage(err.message, "error");
  }
}

async function pollNewMoltServerAndReload(targetUrl) {
  const deadline = Date.now() + 22_000;
  // Wait briefly for the outgoing server to release the port & spawn the new server
  await new Promise((r) => setTimeout(r, 480));

  while (Date.now() < deadline) {
    try {
      const resp = await fetch(`${targetUrl.replace(/\/$/, "")}/api/config`, {
        method: "GET",
        cache: "no-store",
      });
      if (resp.ok) {
        const cfg = await resp.json();
        setMoltStatusMessage(
          `New version v${cfg.app_version || "ready"} is live! Switching browser now…`,
          "success",
        );
        window.location.href = targetUrl;
        return;
      }
    } catch {
      // Expected briefly while outgoing socket closes and new process binds
    }
    await new Promise((r) => setTimeout(r, 320));
  }

  state.molt.launching = false;
  setButtonDisabled(el.moltLaunchNowBtn, false);
  setMoltStatusMessage(
    `Molt extracted and pre-loaded data cleanly. Refresh or open ${targetUrl} to continue.`,
    "success",
  );
}

async function executeMoltVersionLaunch(ev = null) {
  if (ev) ev.preventDefault();
  if (state.molt.launching) return;

  const target = (el.moltTargetSpecInput?.value || "").trim();
  if (!target) {
    setMoltStatusMessage("Enter a version (e.g. v58) or select a .zip package below.", "error");
    el.moltTargetSpecInput?.focus();
    return;
  }

  const destDir = (el.moltDestDirInput?.value || "").trim();
  const searchDir = (el.moltSearchDirInput?.value || "").trim();

  state.molt.launching = true;
  setButtonDisabled(el.moltLaunchNowBtn, true);
  setMoltStatusMessage(
    `Molting into “${target}”: locating archive, safely unzipping, and pre-loading app-folder database & assets…`,
    "info",
  );

  try {
    const res = await api("/api/molt/launch", {
      method: "POST",
      body: {
        target,
        destination_dir: destDir,
        search_dir: searchDir,
        execute_handoff: true,
        exit_old_process: true,
        open_browser: false,
      },
    });
    const mig = res.migration || {};
    setMoltStatusMessage(
      `Pre-loaded ${Number(mig.total_files_copied || 0).toLocaleString()} file(s) (${humanBytes(mig.total_bytes_copied || 0)}) into ${res.new_app_dir}. ` +
      `Launching ${res.new_version_label} & exiting old server…`,
      "success",
    );
    await pollNewMoltServerAndReload(res.target_url || window.location.origin + "/");
  } catch (err) {
    state.molt.launching = false;
    setButtonDisabled(el.moltLaunchNowBtn, false);
    setMoltStatusMessage(err.message, "error");
  }
}


// -------------------------------------------------------------------------
// Feature F-85 (M32B): Manual-Load Old Version Data in `⚙ Config`
// (Visual Preview of Sample Thumbnails, Tags & Rel-* Relationships -> Confirm)
// -------------------------------------------------------------------------

function setMoltOldStatusMessage(message, kind = "info") {
  if (!el.moltOldStatusBox) return;
  if (!message) {
    el.moltOldStatusBox.hidden = true;
    el.moltOldStatusBox.textContent = "";
    return;
  }
  el.moltOldStatusBox.hidden = false;
  el.moltOldStatusBox.className = `db-import-result-box${kind === "error" ? " is-error" : (kind === "success" ? " is-success" : "")}`;
  el.moltOldStatusBox.textContent = message;
}

function jumpToMoltManualLoadInSettings() {
  if (el.moltUpgradeModal && !el.moltUpgradeModal.hidden) {
    closeMoltUpgradeModal();
  }
  if (state.pageView !== "settings") {
    switchView("settings");
  }
  if (typeof switchSettingsSubtab === "function") {
    switchSettingsSubtab("portability");
  }
  refreshMoltOldVersionSources();
  setTimeout(() => {
    el.settingsMoltManualLoadCard?.scrollIntoView({ behavior: "smooth", block: "start" });
  }, 50);
}

function renderMoltOldVersionSelectOptions(sources) {
  if (!el.moltOldVersionSelect) return;
  const prevVal = el.moltOldVersionSelect.value;
  el.moltOldVersionSelect.replaceChildren();

  const list = Array.isArray(sources) ? sources : [];
  const defOpt = document.createElement("option");
  defOpt.value = "";
  defOpt.textContent = list.length > 0
    ? `Choose a discovered old version (${list.length} found)…`
    : "No sibling old versions auto-detected — pick a file or enter a path below…";
  el.moltOldVersionSelect.append(defOpt);

  list.forEach((src) => {
    const opt = document.createElement("option");
    opt.value = src.path;
    const icon = src.source_kind === "version_zip" ? "📦" : (src.source_kind === "sqlite_file" ? "🗄" : "📁");
    const countsParts = [];
    if (src.media_count !== null && src.media_count !== undefined) {
      countsParts.push(`${Number(src.media_count).toLocaleString()} media`);
    }
    if (src.tag_count !== null && src.tag_count !== undefined) {
      countsParts.push(`${Number(src.tag_count).toLocaleString()} tags`);
    }
    if (src.relationship_count) {
      countsParts.push(`${Number(src.relationship_count).toLocaleString()} Rel-*`);
    }
    if (src.thumbnail_files_available) {
      countsParts.push(`🖼 ${Number(src.thumbnail_files_available).toLocaleString()} thumbs`);
    }
    const suffix = countsParts.length > 0 ? ` — ${countsParts.join(" · ")}` : "";
    opt.textContent = `${icon} ${src.version_label} (${src.filename})${suffix}`;
    el.moltOldVersionSelect.append(opt);
  });

  if (prevVal && [...el.moltOldVersionSelect.options].some((o) => o.value === prevVal)) {
    el.moltOldVersionSelect.value = prevVal;
  } else if (list.length > 0 && !el.moltOldSourceInput?.value.trim()) {
    el.moltOldVersionSelect.value = list[0].path;
  }
}

async function refreshMoltOldVersionSources() {
  if (!el.moltOldVersionSelect) return null;
  try {
    const res = await api("/api/molt/old-versions");
    state.molt.oldSources = res.sources || [];
    renderMoltOldVersionSelectOptions(state.molt.oldSources);
    return res;
  } catch (err) {
    setMoltOldStatusMessage(err.message, "error");
    return null;
  }
}

async function stagePickedOldVersionFile(fileObj) {
  if (!fileObj) return;
  setMoltOldStatusMessage(`Staging “${fileObj.name}” (${humanBytes(fileObj.size)}) for read-only preview…`, "info");
  try {
    const resp = await fetch("/api/molt/stage-old-file", {
      method: "POST",
      headers: {
        "Content-Type": "application/octet-stream",
        "X-Filename": encodeURIComponent(fileObj.name),
      },
      body: fileObj,
    });
    const data = await resp.json();
    if (!resp.ok) {
      throw new Error(data.error || "Failed to stage selected old-version file.");
    }
    const src = data.source;
    if (el.moltOldSourceInput && src?.path) {
      el.moltOldSourceInput.value = src.path;
    }
    await refreshMoltOldVersionSources();
    if (el.moltOldVersionSelect && src?.path && [...el.moltOldVersionSelect.options].some((o) => o.value === src.path)) {
      el.moltOldVersionSelect.value = src.path;
    }
    await requestOldVersionDataPreview();
  } catch (err) {
    setMoltOldStatusMessage(err.message, "error");
  }
}

function getSelectedOldVersionSourceSpec() {
  const manual = (el.moltOldSourceInput?.value || "").trim();
  if (manual) return manual;
  return (el.moltOldVersionSelect?.value || "").trim();
}

function clearOldVersionDataPreview() {
  state.molt.activeOldPreview = null;
  if (el.moltOldPreviewCard) el.moltOldPreviewCard.hidden = true;
}

function renderOldVersionDataPreviewCard(preview) {
  if (!el.moltOldPreviewCard || !preview) return;
  state.molt.activeOldPreview = preview;
  el.moltOldPreviewCard.hidden = false;

  const src = preview.source || {};
  const c = preview.counts || {};

  if (el.moltOldPreviewTitle) {
    el.moltOldPreviewTitle.textContent = `Preview: ${src.version_label || "Old Version"} (${src.source_kind === "version_zip" ? "ZIP Archive" : (src.source_kind === "sqlite_file" ? "SQLite DB" : "Version Folder")})`;
  }
  if (el.moltOldPreviewSourceMeta) {
    const thumbMeta = src.thumbnails_dir ? ` · Thumbnails: ${src.thumbnails_dir}` : " · No companion thumbnails/ folder";
    el.moltOldPreviewSourceMeta.textContent = `DB: ${src.db_path || src.source_path} (${humanBytes(src.db_size_bytes || 0)})${thumbMeta}`;
  }

  // 1. KPI Summary Grid
  if (el.moltOldPreviewCountsGrid) {
    el.moltOldPreviewCountsGrid.replaceChildren();
    const kpis = [
      {
        label: "MEDIA ITEMS",
        val: `${Number(c.media_total || 0).toLocaleString()} total`,
        sub: `+${Number(c.new_media_vs_active || 0).toLocaleString()} new · ${Number(c.merging_media_vs_active || 0).toLocaleString()} merge`,
      },
      {
        label: "STANDARD TAGS",
        val: `${Number(c.standard_tags || 0).toLocaleString()} tags`,
        sub: `+${Number(c.new_tags_vs_active || 0).toLocaleString()} net-new · ${Number(c.abbreviated_tags || 0).toLocaleString()} abbrev`,
      },
      {
        label: "RELATIONSHIPS (Rel-*)",
        val: `${Number(c.relationships || 0).toLocaleString()} Rel-*`,
        sub: `${Number(c.people_groups || 0).toLocaleString()} manual group(s) · ${Number(c.related_tag_links || 0).toLocaleString()} peer link(s)`,
      },
      {
        label: "THUMBNAILS & STORYBOARDS",
        val: `${Number(c.thumbnails_available || 0).toLocaleString()} thumb file(s)`,
        sub: `${Number(c.storyboard_frames || 0).toLocaleString()} storyboard frame row(s)`,
      },
      {
        label: "CATALOGS & PEOPLE",
        val: `${Number(c.catalogs || 0).toLocaleString()} catalog(s)`,
        sub: `${Number(c.persons || 0).toLocaleString()} Koh person(s) · ${Number(c.confirmed_faces || 0).toLocaleString()} face(s)`,
      },
      {
        label: "COMMENTS & PRESETS",
        val: `${Number(c.comments || 0).toLocaleString()} comment(s)`,
        sub: `${Number(c.reactions || 0).toLocaleString()} reaction(s) · ${Number(c.filter_presets || 0).toLocaleString()} preset(s)`,
      },
    ];
    kpis.forEach((k) => {
      const box = document.createElement("div");
      box.className = "molt-preview-kpi";
      const eye = document.createElement("span");
      eye.className = "eyebrow";
      eye.textContent = k.label;
      const val = document.createElement("strong");
      val.textContent = k.val;
      const sub = document.createElement("span");
      sub.className = "media-path";
      sub.textContent = k.sub;
      box.append(eye, val, sub);
      el.moltOldPreviewCountsGrid.append(box);
    });
  }

  // 2. Sample Visual Thumbnails Grid
  const thumbs = Array.isArray(preview.sample_thumbnails) ? preview.sample_thumbnails : [];
  if (el.moltOldPreviewThumbsWrap && el.moltOldPreviewThumbsGrid) {
    el.moltOldPreviewThumbsGrid.replaceChildren();
    if (thumbs.length === 0) {
      const emp = document.createElement("div");
      emp.className = "media-path";
      emp.textContent = "No sample cover/storyboard thumbnail files found in this old version (database metadata & tags will still load cleanly).";
      el.moltOldPreviewThumbsGrid.append(emp);
    } else {
      thumbs.forEach((th) => {
        const card = document.createElement("div");
        card.className = "molt-preview-thumb-card";

        const img = document.createElement("img");
        img.className = "molt-preview-thumb-img";
        img.src = th.image_data_url;
        img.alt = th.display_name || th.filename;

        const meta = document.createElement("div");
        meta.className = "molt-preview-thumb-meta";

        const title = document.createElement("div");
        title.className = "molt-preview-thumb-title";
        const typeGlyph = th.media_type === "image" ? "🖼" : "🎬";
        const favStar = th.is_favorite ? " ★" : "";
        title.textContent = `${typeGlyph} ${th.display_name || th.filename}${favStar}`;
        title.title = th.filename;

        const tLine = document.createElement("div");
        tLine.className = "molt-preview-thumb-tags";
        tLine.textContent = Array.isArray(th.tags) && th.tags.length > 0
          ? th.tags.join(" · ")
          : "Untagged";

        meta.append(title, tLine);
        card.append(img, meta);
        el.moltOldPreviewThumbsGrid.append(card);
      });
    }
  }

  // 3. Sample Standard Tags & Hierarchies
  if (el.moltOldPreviewTagsList) {
    el.moltOldPreviewTagsList.replaceChildren();
    const sTags = Array.isArray(preview.sample_tags) ? preview.sample_tags : [];
    if (sTags.length === 0) {
      const emp = document.createElement("span");
      emp.className = "media-path";
      emp.textContent = "No standard tags in this version.";
      el.moltOldPreviewTagsList.append(emp);
    } else {
      sTags.forEach((t) => {
        const pill = document.createElement("span");
        pill.className = `molt-preview-pill${t.is_new ? " is-new-pill" : ""}`;
        const col = t.is_collection ? "❖ " : "#";
        const parentPart = t.parent_name ? `${t.parent_name} › ` : "";
        const abbrPart = t.abbreviation ? ` [⇄ ${t.abbreviation}]` : "";
        const newPart = t.is_new ? " · NEW" : "";
        pill.textContent = `${col}${parentPart}${t.name}${abbrPart} (${t.usage_count})${newPart}`;
        el.moltOldPreviewTagsList.append(pill);
      });
    }
  }

  // 4. Sample Relationships (`Rel-*`), Manual Groups & Peer Links
  if (el.moltOldPreviewRelsList) {
    el.moltOldPreviewRelsList.replaceChildren();
    const sRels = Array.isArray(preview.sample_relationships) ? preview.sample_relationships : [];
    const sGroups = Array.isArray(preview.sample_people_groups) ? preview.sample_people_groups : [];
    const sPeers = Array.isArray(preview.sample_tag_relations) ? preview.sample_tag_relations : [];

    if (sRels.length === 0 && sGroups.length === 0 && sPeers.length === 0) {
      const emp = document.createElement("span");
      emp.className = "media-path";
      emp.textContent = "No Rel-* relationships, manual people-groups, or peer tag links in this version.";
      el.moltOldPreviewRelsList.append(emp);
    } else {
      sRels.forEach((r) => {
        const pill = document.createElement("span");
        pill.className = `molt-preview-pill${r.is_new ? " is-new-pill" : ""}`;
        pill.textContent = `🤝 ${r.canonical_name} (${r.usage_count})${r.is_new ? " · NEW" : ""}`;
        el.moltOldPreviewRelsList.append(pill);
      });
      sGroups.slice(0, 10).forEach((gname) => {
        const pill = document.createElement("span");
        pill.className = "molt-preview-pill";
        pill.textContent = `👥 ${gname}`;
        el.moltOldPreviewRelsList.append(pill);
      });
      sPeers.slice(0, 8).forEach((pr) => {
        const pill = document.createElement("span");
        pill.className = "molt-preview-pill";
        pill.textContent = `⇄ ${pr.tag_a} ↔ ${pr.tag_b}`;
        el.moltOldPreviewRelsList.append(pill);
      });
    }
  }
}

async function requestOldVersionDataPreview() {
  const sourceSpec = getSelectedOldVersionSourceSpec();
  if (!sourceSpec) {
    setMoltOldStatusMessage("Select a discovered old version above or enter a local folder / .sqlite3 / .zip path.", "error");
    return null;
  }
  const thumbsDir = (el.moltOldThumbsDirInput?.value || "").trim();
  setButtonDisabled(el.moltOldPreviewBtn, true);
  setMoltOldStatusMessage(`Inspecting “${sourceSpec}” (100% read-only preview)…`, "info");

  try {
    const preview = await api("/api/molt/preview-old-version", {
      method: "POST",
      body: {
        source: sourceSpec,
        thumbnails_dir: thumbsDir,
      },
    });
    renderOldVersionDataPreviewCard(preview);
    setMoltOldStatusMessage(
      `Read-only preview ready for ${preview.source?.version_label || sourceSpec}. Review the sample thumbnails, tags, and relationships below, then click “✓ Confirm & Load Old Version Data”.`,
      "success",
    );
    return preview;
  } catch (err) {
    clearOldVersionDataPreview();
    setMoltOldStatusMessage(err.message, "error");
    return null;
  } finally {
    setButtonDisabled(el.moltOldPreviewBtn, false);
  }
}

async function confirmAndExecuteOldVersionDataLoad() {
  const preview = state.molt.activeOldPreview;
  const sourceSpec = preview?.source?.source_path || getSelectedOldVersionSourceSpec();
  if (!sourceSpec || state.molt.loadingOldData) return;

  const thumbsDir = (el.moltOldThumbsDirInput?.value || "").trim();
  state.molt.loadingOldData = true;
  setButtonDisabled(el.moltOldConfirmLoadBtn, true);
  setMoltOldStatusMessage(
    `Creating safety backup in data/backups/ and loading data + thumbnails from “${preview?.source?.version_label || sourceSpec}”…`,
    "info",
  );

  try {
    const res = await api("/api/molt/load-old-version", {
      method: "POST",
      body: {
        source: sourceSpec,
        thumbnails_dir: thumbsDir,
        confirmed: true,
      },
    });
    clearOldVersionDataPreview();
    if (typeof loadRelationshipsData === "function") {
      await loadRelationshipsData();
    }
    if (typeof refreshWorkspaceAfterDbImport === "function") {
      await refreshWorkspaceAfterDbImport(res);
    }
    const bkpNote = res.backup_file ? ` (Safety backup: ${res.backup_file})` : "";
    setMoltOldStatusMessage(
      `Loaded ${res.source?.version_label || "old version"}: +${res.tags_imported || 0} tags, +${res.relationships_imported || 0} Rel-*, ` +
      `+${res.media_imported || 0} new / ${res.media_merged || 0} merged media, ${res.thumbnails_copied || 0} cover(s), ` +
      `${res.storyboard_frames_copied || 0} storyboard frame(s)${bkpNote}.`,
      "success",
    );
  } catch (err) {
    setMoltOldStatusMessage(err.message, "error");
    showToast(err.message, true);
  } finally {
    state.molt.loadingOldData = false;
    setButtonDisabled(el.moltOldConfirmLoadBtn, false);
  }
}
