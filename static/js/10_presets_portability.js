/* static/js/10_presets_portability.js — Saved Smart Filter Presets (F-21) & Local JSON/CSV Snapshot Export/Import (F-19) */
"use strict";

// -------------------------------------------------------------------------
// Feature F-21: Saved Smart Filter Presets
// -------------------------------------------------------------------------

function captureCurrentSmartFilterConfig(originView) {
  if (originView === "library") {
    return {
      catalog_id: String(state.config.active_catalog_id || "all"),
      library_tag_id: state.library.tagId,
      favorites_only: Boolean(state.library.favoritesOnly),
      media_type: el.libraryTypeFilter ? el.libraryTypeFilter.value : "",
      reaction: el.libraryReactionFilter ? el.libraryReactionFilter.value : "",
      search_q: el.librarySearchInput ? el.librarySearchInput.value.trim() : "",
      queue_mode: state.library.favoritesOnly ? "favorites" : (state.library.tagId ? "tagged" : "all"),
      queue_sort_by: state.config.queue_sort_by || "path",
      queue_sort_dir: state.config.queue_sort_dir || "asc",
    };
  }
  return {
    catalog_id: String(state.config.active_catalog_id || "all"),
    queue_mode: el.queueFilter ? el.queueFilter.value : "untagged",
    tag_id: el.tagFilter && el.tagFilter.value ? Number(el.tagFilter.value) : null,
    media_type: el.mediaTypeFilter ? el.mediaTypeFilter.value : "",
    extension: el.extensionFilter ? el.extensionFilter.value : "",
    reaction: el.queueReactionFilter ? el.queueReactionFilter.value : "",
    search_q: el.searchInput ? el.searchInput.value.trim() : "",
    queue_sort_by: state.config.queue_sort_by || "path",
    queue_sort_dir: state.config.queue_sort_dir || "asc",
  };
}

async function loadFilterPresets() {
  try {
    const res = await api("/api/filter-presets");
    state.presets = res.presets || [];
    renderFilterPresetsBars();
  } catch (err) {
    showToast(err.message, true);
  }
}

async function saveSmartFilterPreset(originView) {
  const isLib = originView === "library";
  const nameInp = isLib ? el.libraryPresetNameInput : el.assignPresetNameInput;
  const pinChk = isLib ? el.libraryPresetPinCheck : el.assignPresetPinCheck;
  const formEl = isLib ? el.librarySavePresetForm : el.assignSavePresetForm;
  const name = nameInp.value.trim();
  if (!name) return;

  try {
    await api("/api/filter-presets", {
      method: "POST",
      body: {
        name,
        scope: originView,
        pinned: Boolean(pinChk.checked),
        config: captureCurrentSmartFilterConfig(originView),
      },
    });
    nameInp.value = "";
    formEl.hidden = true;
    await loadFilterPresets();
    showToast(`Saved Smart Preset “${name}”`);
  } catch (err) {
    showToast(err.message, true);
  }
}

async function applySmartFilterPreset(preset, targetView) {
  const cfg = preset.config || {};
  pushNavCheckpoint(`Before Preset: ${preset.name}`);

  if (cfg.catalog_id && String(cfg.catalog_id) !== String(state.config.active_catalog_id || "all")) {
    state.config.active_catalog_id = String(cfg.catalog_id);
    syncGlobalCatalogSelect();
    await saveSettings({ active_catalog_id: state.config.active_catalog_id });
    await Promise.all([refreshStats(), loadExtensions("")]);
  }

  if (targetView === "library") {
    state.library.tagId = cfg.library_tag_id ?? cfg.tag_id ?? null;
    state.library.favoritesOnly = Boolean(cfg.favorites_only || cfg.queue_mode === "favorites");
    syncLibraryFavFilterButton();
    if (el.libraryTypeFilter) el.libraryTypeFilter.value = cfg.media_type || "";
    if (el.libraryReactionFilter) el.libraryReactionFilter.value = cfg.reaction || "";
    if (el.librarySearchInput) el.librarySearchInput.value = cfg.search_q || "";
    await loadLibraryMedia(true);
  } else {
    if (el.queueFilter) el.queueFilter.value = cfg.queue_mode || "untagged";
    syncQueueModePills();
    if (el.tagFilter) el.tagFilter.value = cfg.tag_id ? String(cfg.tag_id) : "";
    if (el.mediaTypeFilter) el.mediaTypeFilter.value = cfg.media_type || "";
    if (el.extensionFilter) el.extensionFilter.value = cfg.extension || "";
    if (el.queueReactionFilter) el.queueReactionFilter.value = cfg.reaction || "";
    if (el.searchInput) el.searchInput.value = cfg.search_q || "";
    if (cfg.queue_sort_by) state.config.queue_sort_by = cfg.queue_sort_by;
    if (cfg.queue_sort_dir) state.config.queue_sort_dir = cfg.queue_sort_dir;
    syncQueueSortControls();
    await loadQueue(null);
  }
  showToast(`Applied Smart Preset “${preset.name}”`);
}

function renderPresetsIntoContainer(containerEl, targetView) {
  if (!containerEl) return;
  containerEl.replaceChildren();
  const visible = (state.presets || []).filter(
    (p) => p.scope === "all" || p.scope === targetView,
  );
  if (visible.length === 0) {
    const empty = document.createElement("span");
    empty.className = "tag-tree-hint";
    empty.textContent = "No saved filter presets yet — save your current filter & sort setup.";
    containerEl.append(empty);
    return;
  }

  visible.forEach((p) => {
    const grp = document.createElement("div");
    grp.className = `smart-preset-chip-group${p.pinned ? " is-pinned" : ""}`;

    const applyBtn = document.createElement("button");
    applyBtn.type = "button";
    applyBtn.className = "smart-preset-apply-btn";
    applyBtn.textContent = `${p.pinned ? "📌 " : ""}${p.name}`;
    applyBtn.title = `Recall Smart Filter Preset “${p.name}”`;
    applyBtn.addEventListener("click", () => applySmartFilterPreset(p, targetView));

    const pinBtn = document.createElement("button");
    pinBtn.type = "button";
    pinBtn.className = "smart-preset-mini-act";
    pinBtn.textContent = p.pinned ? "Unpin" : "Pin";
    pinBtn.title = p.pinned ? "Unpin preset" : "Pin preset";
    pinBtn.addEventListener("click", async () => {
      try {
        await api(`/api/filter-presets/${p.id}/pin`, { method: "POST", body: { pinned: !p.pinned } });
        await loadFilterPresets();
      } catch (err) {
        showToast(err.message, true);
      }
    });

    const delBtn = document.createElement("button");
    delBtn.type = "button";
    delBtn.className = "smart-preset-mini-act";
    delBtn.textContent = "×";
    delBtn.title = `Delete preset “${p.name}”`;
    delBtn.addEventListener("click", async () => {
      try {
        await api(`/api/filter-presets/${p.id}/delete`, { method: "POST", body: {} });
        await loadFilterPresets();
        showToast(`Deleted preset “${p.name}”`);
      } catch (err) {
        showToast(err.message, true);
      }
    });

    grp.append(applyBtn, pinBtn, delBtn);
    containerEl.append(grp);
  });
}

function renderFilterPresetsBars() {
  renderPresetsIntoContainer(el.assignPresetsChips, "assign");
  renderPresetsIntoContainer(el.libraryPresetsChips, "library");
}

// -------------------------------------------------------------------------
// Feature F-19: Local JSON/CSV Taxonomy & Multi-Catalog Snapshot Export/Import
// -------------------------------------------------------------------------

function triggerLocalBlobDownload(filename, contentText, mimeType) {
  const blob = new Blob([contentText], { type: mimeType });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.append(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

async function loadLocalExportsList() {
  if (!el.localExportsList) return;
  try {
    const res = await api("/api/exports");
    state.exportsList = res.exports || [];
    el.localExportsList.replaceChildren();
    if (state.exportsList.length === 0) {
      const emp = document.createElement("div");
      emp.className = "tag-list-empty";
      emp.textContent = "No JSON or CSV exports saved in data/exports/ yet.";
      el.localExportsList.append(emp);
      return;
    }
    state.exportsList.slice(0, 12).forEach((f) => {
      const row = document.createElement("div");
      row.className = "discovered-db-row";
      const left = document.createElement("div");
      left.className = "discovered-db-info";
      const title = document.createElement("strong");
      title.textContent = `${f.format} · ${f.filename}`;
      const sub = document.createElement("div");
      sub.className = "media-path";
      sub.textContent = `${f.path} · ${humanBytes(f.size_bytes)}`;
      left.append(title, sub);
      row.append(left);
      el.localExportsList.append(row);
    });
  } catch (err) {
    showToast(err.message, true);
  }
}

async function exportLocalJsonSnapshot() {
  try {
    const res = await api("/api/export/json", {
      method: "POST",
      body: { include_media: true, include_comments: true, include_presets: true, include_thumbnails: true },
    });
    triggerLocalBlobDownload(res.filename, res.json_text, "application/json;charset=utf-8");
    await loadLocalExportsList();
    showToast(`Exported JSON snapshot (${res.counts.tags} tags, ${res.counts.media} files) → ${res.filename}`);
  } catch (err) {
    showToast(err.message, true);
  }
}

async function exportLocalCatalogCsv() {
  try {
    const res = await api("/api/export/csv", {
      method: "POST",
      body: { catalog_id: activeCatalogQueryParam() || "all" },
    });
    triggerLocalBlobDownload(res.filename, res.csv_text, "text/csv;charset=utf-8");
    await loadLocalExportsList();
    showToast(`Exported CSV (${res.row_count} rows) → ${res.filename}`);
  } catch (err) {
    showToast(err.message, true);
  }
}

async function runSnapshotImportPreview(dryRun = true) {
  const rawText = el.importSnapshotTextarea ? el.importSnapshotTextarea.value.trim() : "";
  if (!rawText) {
    showToast("Load or paste a snapshot JSON payload first.", true);
    return;
  }
  try {
    const endpoint = dryRun ? "/api/import/json-preview" : "/api/import/json-apply";
    const res = await api(endpoint, {
      method: "POST",
      body: { snapshot: rawText },
    });
    const s = res.summary || {};
    el.snapshotImportPreviewBox.hidden = false;
    el.snapshotImportPreviewBox.replaceChildren();

    const line1 = document.createElement("strong");
    line1.textContent = dryRun
      ? `Dry-Run Preview: +${s.tags_to_create} new tag(s) (${s.tags_existing} already exist, ${s.priority_conflicts} priority conflict(s)), +${s.catalogs_to_create} catalog(s) (${s.catalogs_skipped} skipped), +${s.presets_to_create} preset(s), ${s.media_thumbnails_in_snapshot || 0} media thumbnail set(s), ${s.video_signatures_in_snapshot || 0} video frame hash(es), ${s.duplicate_decisions_in_snapshot || 0} duplicate decision(s), ${s.persons_in_snapshot || 0} person profile(s), ${s.faces_in_snapshot || 0} face crop/embedding(s).`
      : `Import Complete: Added +${s.tags_to_create} tag(s), +${s.catalogs_to_create} catalog(s), +${s.presets_to_create} preset(s), and restored ${s.thumbnails_restored || 0} media thumbnail set(s)!`;
    el.snapshotImportPreviewBox.append(line1);

    if (Array.isArray(res.priority_conflicts) && res.priority_conflicts.length > 0) {
      const cLine = document.createElement("div");
      cLine.textContent = `Priority conflicts resolved safely: ${res.priority_conflicts.map((c) => `${c.tag_name} (#${c.priority} vs ${c.conflicts_with})`).join(", ")}`;
      el.snapshotImportPreviewBox.append(cLine);
    }

    setButtonDisabled(el.applySnapshotImportBtn, !dryRun);
    if (!dryRun) {
      await Promise.all([loadTags(), loadCatalogs(), loadFilterPresets(), refreshStats()]);
      showToast(`Imported +${s.tags_to_create} tag(s) & +${s.catalogs_to_create} catalog(s)`);
    }
  } catch (err) {
    showToast(err.message, true);
  }
}
