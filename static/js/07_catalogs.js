/* static/js/07_catalogs.js — Multi-Catalog Management (F-25) & Cross-Catalog Scope (F-26) */
"use strict";

function syncGlobalCatalogSelect() {
  if (!el.globalCatalogSelect) return;
  const activeId = String(state.config.active_catalog_id || "all");
  el.globalCatalogSelect.replaceChildren();
  const allOpt = document.createElement("option");
  allOpt.value = "all";
  allOpt.textContent = `All Catalogs (${(state.catalogs.list || []).length})`;
  el.globalCatalogSelect.append(allOpt);

  (state.catalogs.list || []).forEach((c) => {
    const opt = document.createElement("option");
    opt.value = String(c.id);
    opt.textContent = `${c.name} (${Number(c.total_files || 0).toLocaleString()})`;
    el.globalCatalogSelect.append(opt);
  });

  if ([...el.globalCatalogSelect.options].some((o) => o.value === activeId)) {
    el.globalCatalogSelect.value = activeId;
  } else {
    el.globalCatalogSelect.value = "all";
    state.config.active_catalog_id = "all";
  }
}

async function setGlobalCatalogScope(nextCatalogId) {
  const clean = String(nextCatalogId || "all").trim() || "all";
  state.config.active_catalog_id = clean;
  syncGlobalCatalogSelect();
  renderCatalogsList();
  try {
    await saveSettings({ active_catalog_id: clean });
    await Promise.all([refreshStats(), loadExtensions("")]);
    if (state.pageView === "assign") await loadQueue(null);
    else if (state.pageView === "weaver" && typeof loadAnansiWeaverGraph === "function") await loadAnansiWeaverGraph();
    else if (state.pageView === "library") await loadLibraryMedia(true);
    else if (state.pageView === "collections") await loadCollections();
    else if (state.pageView === "rename") await loadPendingRenames();
    else if (state.pageView === "duplicates") await loadDuplicates();
    else if (state.pageView === "recycle") await loadRecycleBin();
  } catch (err) {
    showToast(err.message, true);
  }
}

async function loadCatalogs() {
  try {
    const res = await api("/api/catalogs");
    state.catalogs.list = res.catalogs || [];
    syncGlobalCatalogSelect();
    renderCatalogsList();
    if (state.pageView === "catalogs" && typeof loadDbImportStatus === "function") loadDbImportStatus();
  } catch (err) {
    showToast(err.message, true);
  }
}

function resetCatalogForm() {
  state.catalogs.editingId = null;
  el.catalogFormEyebrow.textContent = "CREATE CATALOG";
  el.catalogFormHeading.textContent = "Add Local Catalog";
  el.catalogFormResetBtn.hidden = true;
  el.catalogNameInput.value = "";
  el.catalogDescInput.value = "";
  el.catalogPathInput.value = "";
  el.catalogFormMessage.textContent = "";
  el.catalogSaveBtn.textContent = "Save Catalog";
}

function editCatalogInForm(cat) {
  state.catalogs.editingId = cat.id;
  el.catalogFormEyebrow.textContent = `EDITING CATALOG #${cat.id}`;
  el.catalogFormHeading.textContent = `Edit “${cat.name}”`;
  el.catalogFormResetBtn.hidden = false;
  el.catalogNameInput.value = cat.name;
  el.catalogDescInput.value = cat.description || "";
  el.catalogPathInput.value = cat.root_path || "";
  el.catalogFormMessage.textContent = "";
  el.catalogSaveBtn.textContent = "Update Catalog";
  el.catalogNameInput.focus();
}

async function submitCatalogForm(ev) {
  ev.preventDefault();
  el.catalogFormMessage.textContent = "";
  const payload = {
    name: el.catalogNameInput.value.trim(),
    description: el.catalogDescInput.value.trim(),
    root_path: el.catalogPathInput.value.trim(),
  };
  try {
    if (state.catalogs.editingId !== null) {
      await api(`/api/catalogs/${state.catalogs.editingId}`, { method: "POST", body: payload });
      showToast(`Updated catalog “${payload.name}”`);
    } else {
      const res = await api("/api/catalogs", { method: "POST", body: payload });
      showToast(`Created catalog “${res.catalog.name}”`);
    }
    resetCatalogForm();
    await Promise.all([loadCatalogs(), refreshStats()]);
  } catch (err) {
    el.catalogFormMessage.textContent = err.message;
  }
}

async function scanSingleCatalog(catalogId, catalogName) {
  try {
    const res = await api("/api/scan", { method: "POST", body: { catalog_id: catalogId } });
    showToast(res.message || `Scanning ${catalogName}…`);
    await pollScanStatus();
    await loadCatalogs();
  } catch (err) {
    showToast(err.message, true);
  }
}

async function scanAllCatalogsNow() {
  try {
    const res = await api("/api/catalogs/scan-all", { method: "POST", body: {} });
    showToast(res.message || "Scanning all catalogs…");
    await pollScanStatus();
    await loadCatalogs();
  } catch (err) {
    showToast(err.message, true);
  }
}

function requestRemoveCatalog(cat, triggerEl) {
  openConfirmModal({
    title: `Remove catalog “${cat.name}” from index?`,
    description: "This removes the catalog and its active index rows from SQLite. Your actual media files on disk are NEVER deleted or altered.",
    confirmLabel: "Remove from Index",
    triggerEl,
    onConfirm: async () => {
      try {
        await api(`/api/catalogs/${cat.id}/remove`, { method: "POST", body: {} });
        await Promise.all([loadCatalogs(), refreshStats()]);
        showToast(`Removed catalog “${cat.name}” from index`);
      } catch (err) {
        showToast(err.message, true);
      }
    },
  });
}

function renderCatalogsList() {
  if (!el.catalogsListGrid) return;
  el.catalogsListGrid.replaceChildren();
  const list = state.catalogs.list || [];
  if (list.length === 0) {
    const emp = document.createElement("div");
    emp.className = "library-empty panel";
    emp.textContent = "No catalogs registered yet. Add a local folder on the left or scan a directory above.";
    el.catalogsListGrid.append(emp);
    return;
  }

  const activeScope = String(state.config.active_catalog_id || "all");
  list.forEach((cat) => {
    const isScoped = activeScope === String(cat.id);
    const card = document.createElement("article");
    card.className = `catalog-item-card panel${isScoped ? " is-scoped-active" : ""}`;

    const top = document.createElement("div");
    top.className = "catalog-card-top";
    const title = document.createElement("h3");
    title.className = "catalog-card-title";
    title.textContent = `📚 ${cat.name}`;
    const statusPill = document.createElement("span");
    statusPill.className = `rename-status-pill ${cat.folder_exists ? "is-synced" : "is-invalid"}`;
    statusPill.textContent = cat.folder_exists ? (isScoped ? "● Active Scope" : "Local Ready") : "Folder Missing";
    top.append(title, statusPill);
    card.append(top);

    if (cat.description) {
      const desc = document.createElement("div");
      desc.className = "catalog-card-desc";
      desc.textContent = cat.description;
      card.append(desc);
    }

    const pathDiv = document.createElement("div");
    pathDiv.className = "media-path";
    pathDiv.textContent = cat.root_path;
    card.append(pathDiv);

    const stats = document.createElement("div");
    stats.className = "catalog-card-stats";
    stats.textContent = `${Number(cat.total_files || 0).toLocaleString()} files (${Number(cat.videos || 0).toLocaleString()} videos · ${Number(cat.images || 0).toLocaleString()} images) · ${Number(cat.untagged || 0).toLocaleString()} untagged · ${humanBytes(cat.total_bytes || 0)}`;
    card.append(stats);

    const actions = document.createElement("div");
    actions.className = "catalog-card-actions";

    const scanBtn = document.createElement("button");
    scanBtn.type = "button";
    scanBtn.className = "button button-primary";
    scanBtn.textContent = "⟳ Scan Now";
    scanBtn.addEventListener("click", () => scanSingleCatalog(cat.id, cat.name));

    const libBtn = document.createElement("button");
    libBtn.type = "button";
    libBtn.className = "mini-button";
    libBtn.textContent = "▦ Browse Library";
    libBtn.addEventListener("click", async () => {
      pushNavCheckpoint(`Before ${cat.name}`);
      await setGlobalCatalogScope(String(cat.id));
      switchView("library");
    });

    const revBtn = document.createElement("button");
    revBtn.type = "button";
    revBtn.className = "mini-button";
    revBtn.textContent = "▶ Weaver";
    revBtn.addEventListener("click", async () => {
      pushNavCheckpoint(`Before ${cat.name}`);
      await setGlobalCatalogScope(String(cat.id));
      switchView("assign");
    });

    const editBtn = document.createElement("button");
    editBtn.type = "button";
    editBtn.className = "mini-button";
    editBtn.textContent = "Edit";
    editBtn.addEventListener("click", () => editCatalogInForm(cat));

    const remBtn = document.createElement("button");
    remBtn.type = "button";
    remBtn.className = "mini-button recycle-stage-btn";
    remBtn.textContent = "Remove";
    remBtn.addEventListener("click", () => requestRemoveCatalog(cat, remBtn));

    actions.append(scanBtn, libBtn, revBtn, editBtn, remBtn);
    card.append(actions);
    el.catalogsListGrid.append(card);
  });
}
