/* static/js/17_people_faces.js — People Workspace, Potential-Match Confirmation Queue & Pure-SVG Stage Face Overlays (Feature F-61) */
"use strict";

const FACE_SVG_NS = "http://www.w3.org/2000/svg";

function faceSvgEl(tag, attrs = {}, text = null) {
  const node = document.createElementNS(FACE_SVG_NS, tag);
  Object.entries(attrs).forEach(([k, v]) => {
    if (v !== null && v !== undefined) node.setAttribute(k, String(v));
  });
  if (text !== null) node.textContent = String(text);
  return node;
}

function syncLibraryPersonFacetDropdown(peopleList = state.people.list) {
  if (!el.libraryPersonFacetSelect) return;
  const curVal = state.library.personId !== null ? String(state.library.personId) : "";
  el.libraryPersonFacetSelect.replaceChildren();
  const allOpt = document.createElement("option");
  allOpt.value = "";
  allOpt.textContent = "👤 All People";
  el.libraryPersonFacetSelect.append(allOpt);
  (peopleList || []).forEach((p) => {
    const opt = document.createElement("option");
    opt.value = String(p.id);
    opt.textContent = `👤 ${p.name} (${p.media_count ?? p.confirmed_count ?? 0})`;
    el.libraryPersonFacetSelect.append(opt);
  });
  if ([...el.libraryPersonFacetSelect.options].some((o) => o.value === curVal)) {
    el.libraryPersonFacetSelect.value = curVal;
  } else {
    el.libraryPersonFacetSelect.value = "";
  }
}

function syncPeopleNamesDatalist(peopleList = state.people.list) {
  syncLibraryPersonFacetDropdown(peopleList);
  if (!el.peopleNamesDatalist) return;
  el.peopleNamesDatalist.replaceChildren();
  (peopleList || []).forEach((p) => {
    const opt = document.createElement("option");
    opt.value = p.name;
    el.peopleNamesDatalist.append(opt);
  });
}

async function loadPeopleSummaryForDatalist() {
  try {
    const cid = activeCatalogQueryParam();
    const res = await api(`/api/people${cid ? `?catalog_id=${encodeURIComponent(cid)}` : ""}`);
    state.people.list = res.people || [];
    syncPeopleNamesDatalist(state.people.list);
  } catch {}
}

function switchPeopleSubmode(submode) {
  const next = ["suggestions", "roster", "clusters"].includes(submode) ? submode : "suggestions";
  state.people.submode = next;
  [
    { key: "suggestions", btn: el.peopleSubSuggestionsBtn, sec: el.peopleSuggestionsSection },
    { key: "roster", btn: el.peopleSubRosterBtn, sec: el.peopleRosterSection },
    { key: "clusters", btn: el.peopleSubClustersBtn, sec: el.peopleClustersSection },
  ].forEach(({ key, btn, sec }) => {
    const active = key === next;
    if (sec) sec.hidden = !active;
    if (btn) {
      btn.classList.toggle("is-active", active);
      btn.setAttribute("aria-selected", String(active));
    }
  });
  if (el.peopleFilterPersonSelect) el.peopleFilterPersonSelect.hidden = next !== "suggestions";
  renderPeopleWorkspaceCurrentSubmode();
}

function syncPeopleSelectDropdowns() {
  const people = state.people.list || [];
  if (el.peopleFilterPersonSelect) {
    const prev = state.people.filterPersonId || el.peopleFilterPersonSelect.value || "";
    el.peopleFilterPersonSelect.replaceChildren();
    const allOpt = document.createElement("option");
    allOpt.value = "";
    allOpt.textContent = "All People";
    el.peopleFilterPersonSelect.append(allOpt);
    people.forEach((p) => {
      const opt = document.createElement("option");
      opt.value = String(p.id);
      opt.textContent = `${p.name} (${p.pending_suggestions_count || 0} pending)`;
      el.peopleFilterPersonSelect.append(opt);
    });
    if ([...el.peopleFilterPersonSelect.options].some((o) => o.value === String(prev))) {
      el.peopleFilterPersonSelect.value = String(prev);
      state.people.filterPersonId = String(prev);
    } else {
      el.peopleFilterPersonSelect.value = "";
      state.people.filterPersonId = "";
    }
  }
  [
    { sel: el.personMergeSourceSelect, placeholder: "Merge from…" },
    { sel: el.personMergeTargetSelect, placeholder: "Into target person…" },
  ].forEach(({ sel, placeholder }) => {
    if (!sel) return;
    const prev = sel.value;
    sel.replaceChildren();
    const ph = document.createElement("option");
    ph.value = "";
    ph.textContent = placeholder;
    sel.append(ph);
    people.forEach((p) => {
      const opt = document.createElement("option");
      opt.value = String(p.id);
      opt.textContent = `${p.name} (${p.confirmed_count} faces)`;
      sel.append(opt);
    });
    if ([...sel.options].some((o) => o.value === prev)) sel.value = prev;
  });
}

async function loadPeopleWorkspace() {
  if (state.people.loading) return;
  state.people.loading = true;
  if (typeof refreshFaceIndexStatus === "function") refreshFaceIndexStatus();

  const cid = activeCatalogQueryParam();
  const minSim = Number(state.people.minSimilarity) || 72;
  const baseParams = new URLSearchParams({ min_similarity: String(minSim) });
  if (cid) baseParams.set("catalog_id", cid);

  const sugParams = new URLSearchParams(baseParams);
  if (state.people.filterPersonId) sugParams.set("person_id", String(state.people.filterPersonId));

  const clustParams = new URLSearchParams();
  if (cid) clustParams.set("catalog_id", cid);
  clustParams.set("min_similarity", String(Math.max(50, minSim - 4)));

  try {
    const [peopleRes, sugRes, clustRes] = await Promise.all([
      api(`/api/people?${baseParams.toString()}`),
      api(`/api/people/suggestions?${sugParams.toString()}`),
      api(`/api/people/unnamed-clusters?${clustParams.toString()}`),
    ]);
    state.people.list = peopleRes.people || [];
    state.people.suggestions = sugRes.suggestions || [];
    state.people.clusters = clustRes.clusters || [];

    const validSugFids = new Set(state.people.suggestions.map((s) => Number(s.face_id)));
    state.people.selectedFaceIds = new Set(
      [...state.people.selectedFaceIds].filter((fid) => validSugFids.has(fid)),
    );

    syncPeopleNamesDatalist(state.people.list);
    syncPeopleSelectDropdowns();

    const pCnt = state.people.list.length;
    const sCnt = Number(peopleRes.total_pending_suggestions || state.people.suggestions.length);
    const cCnt = Number(clustRes.total_clusters || state.people.clusters.length);

    if (el.peopleNamedCountPill) el.peopleNamedCountPill.textContent = `${pCnt.toLocaleString()} ${pCnt === 1 ? "person" : "people"}`;
    if (el.peoplePendingMatchesPill) el.peoplePendingMatchesPill.textContent = `${sCnt.toLocaleString()} potential ${sCnt === 1 ? "match" : "matches"}`;
    if (el.peopleUnnamedClustersPill) el.peopleUnnamedClustersPill.textContent = `${cCnt.toLocaleString()} unnamed ${cCnt === 1 ? "cluster" : "clusters"}`;
    if (el.peopleSubSuggestionsBtn) el.peopleSubSuggestionsBtn.textContent = `✓ Potential Matches (${sCnt.toLocaleString()})`;
    if (el.peopleSubRosterBtn) el.peopleSubRosterBtn.textContent = `👤 People Roster (${pCnt.toLocaleString()})`;
    if (el.peopleSubClustersBtn) el.peopleSubClustersBtn.textContent = `🧩 Unnamed Clusters (${cCnt.toLocaleString()})`;
    if (el.peopleTabBadge) {
      el.peopleTabBadge.hidden = pCnt <= 0;
      el.peopleTabBadge.textContent = pCnt.toLocaleString();
    }
    renderPeopleWorkspaceCurrentSubmode();
  } catch (err) {
    showToast(err.message, true);
  } finally {
    state.people.loading = false;
  }
}

function renderPeopleWorkspaceCurrentSubmode() {
  if (state.people.submode === "roster") renderPeopleRosterView();
  else if (state.people.submode === "clusters") renderPeopleClustersView();
  else renderPeopleSuggestionsView();
}

function getFilteredPeopleSuggestions() {
  const q = (el.peopleSearchInput?.value || "").trim().toLocaleLowerCase();
  return (state.people.suggestions || []).filter((s) => {
    if (!q) return true;
    return (
      String(s.person_name || "").toLocaleLowerCase().includes(q) ||
      String(s.display_name || s.filename || "").toLocaleLowerCase().includes(q) ||
      String(s.catalog_name || "").toLocaleLowerCase().includes(q)
    );
  });
}

function syncPeopleBatchBar(visibleSuggestions) {
  const selCount = state.people.selectedFaceIds.size;
  if (el.peopleSelectedCountLabel) el.peopleSelectedCountLabel.textContent = `${selCount.toLocaleString()} selected`;
  setButtonDisabled(el.peopleBatchConfirmBtn, selCount === 0);
  setButtonDisabled(el.peopleBatchRejectBtn, selCount === 0);
  setButtonDisabled(el.peopleBatchIgnoreBtn, selCount === 0);
  if (el.peopleSelectAllCheck) {
    el.peopleSelectAllCheck.checked = visibleSuggestions.length > 0 && visibleSuggestions.every(
      (s) => state.people.selectedFaceIds.has(Number(s.face_id)),
    );
  }
}

function openFaceCandidateContextMiniPlayer(cand) {
  if (!el.relatedMiniPlayerPopover || !cand) return;
  const prevVid = el.miniPlayerStage?.querySelector("video");
  if (prevVid) { prevVid.pause(); prevVid.removeAttribute("src"); prevVid.load(); }
  if (state.currentVideo && !state.currentVideo.paused) state.currentVideo.pause();

  state.relatedMedia.miniIndex = -1;
  state.relatedMedia.quickModalItem = { id: cand.media_id, filename: cand.filename, display_name: cand.display_name || cand.filename, media_type: cand.media_type, frame_sec: cand.frame_sec, tags: [] };
  el.relatedMiniPlayerPopover.hidden = false;
  api(`/api/media/${cand.media_id}`).then((fullM) => {
    if (state.relatedMedia.quickModalItem && Number(state.relatedMedia.quickModalItem.id) === Number(cand.media_id)) {
      Object.assign(state.relatedMedia.quickModalItem, fullM);
      if (typeof renderMiniPlayerDirectTagsEditor === "function") renderMiniPlayerDirectTagsEditor(state.relatedMedia.quickModalItem);
    }
  }).catch(() => {});
  el.miniPlayerMatchBadge.className = "rename-status-pill is-synced";
  el.miniPlayerMatchBadge.textContent = cand.similarity_pct
    ? `${Number(cand.similarity_pct).toFixed(1)}% match · ${cand.person_name || "Candidate"}`
    : (cand.person_name ? `👤 ${cand.person_name}` : "Face Context");
  el.miniPlayerPosLabel.textContent = cand.frame_sec !== null && cand.frame_sec !== undefined
    ? `@ ${formatTimecode(cand.frame_sec)}`
    : "PHOTO";
  el.miniPlayerTitle.textContent = `${cand.media_type === "video" ? "🎬" : "🖼"} ${cand.display_name || cand.filename}`;
  setButtonDisabled(el.miniPlayerPrevBtn, true);
  setButtonDisabled(el.miniPlayerNextBtn, true);

  const catTxt = cand.catalog_name ? `📚 ${cand.catalog_name} · ` : "";
  el.miniPlayerMetaLine.textContent = `${catTxt}${cand.extension || ""} · ${humanBytes(cand.size_bytes || 0)}`;
  el.miniPlayerTagsCompare.replaceChildren();

  if (cand.person_id && cand.face_id) {
    const actRow = document.createElement("div");
    actRow.className = "mini-compare-row";
    const confBtn = document.createElement("button");
    confBtn.type = "button";
    confBtn.className = "button button-primary";
    confBtn.textContent = `✓ Confirm ${cand.person_name}`;
    confBtn.addEventListener("click", async () => {
      await submitSingleFaceDecision("confirm", cand.face_id, cand.person_id);
      closeRelatedMiniPlayer();
    });
    const rejBtn = document.createElement("button");
    rejBtn.type = "button";
    rejBtn.className = "mini-button";
    rejBtn.textContent = `✕ Not ${cand.person_name}`;
    rejBtn.addEventListener("click", async () => {
      await submitSingleFaceDecision("reject", cand.face_id, cand.person_id);
      closeRelatedMiniPlayer();
    });
    const openReviewBtn = document.createElement("button");
    openReviewBtn.type = "button";
    openReviewBtn.className = "mini-button";
    openReviewBtn.textContent = "▶ Play on Main Stage";
    openReviewBtn.addEventListener("click", async () => {
      await openMediaOnMainStage(cand.media_id, {
        seekSec: cand.frame_sec !== null && cand.frame_sec !== undefined ? cand.frame_sec : null,
        autoplay: true,
      });
    });
    actRow.append(confBtn, rejBtn, openReviewBtn);
    el.miniPlayerTagsCompare.append(actRow);
  }

  el.miniPlayerStage.replaceChildren();
  el.miniPlayerStoryboardBar.replaceChildren();
  el.miniPlayerStoryboardBar.hidden = true;

  if (cand.media_type === "video") {
    const vid = document.createElement("video");
    vid.controls = true;
    vid.autoplay = true;
    vid.playsInline = true;
    vid.muted = Boolean(state.config.muted);
    const targetSec = Math.max(0, (Number(cand.frame_sec) || 0) - 0.35);
    vid.addEventListener("loadedmetadata", () => {
      const clamped = Number.isFinite(vid.duration)
        ? Math.min(targetSec, Math.max(0, vid.duration - 0.05))
        : targetSec;
      vid.currentTime = clamped;
    }, { once: true });
    vid.src = `/media/${cand.media_id}`;
    el.miniPlayerStage.append(vid);
    const playAttempt = vid.play();
    if (playAttempt && typeof playAttempt.catch === "function") playAttempt.catch(() => {});

    el.miniPlayerStoryboardBar.hidden = false;
    const seekFaceBtn = document.createElement("button");
    seekFaceBtn.type = "button";
    seekFaceBtn.className = "mini-sb-jump-btn";
    seekFaceBtn.textContent = `🎯 Replay Face Timestamp @ ${formatTimecode(cand.frame_sec || 0)}`;
    seekFaceBtn.addEventListener("click", () => {
      vid.currentTime = Math.max(0, Number(cand.frame_sec) || 0);
      vid.play().catch(() => {});
    });
    el.miniPlayerStoryboardBar.append(seekFaceBtn);
  } else {
    const imgProbe = new Image();
    imgProbe.onload = () => {
      const nw = Math.max(100, Number(imgProbe.naturalWidth) || 800);
      const nh = Math.max(100, Number(imgProbe.naturalHeight) || 600);
      const svg = faceSvgEl("svg", {
        viewBox: `0 0 ${nw} ${nh}`,
        preserveAspectRatio: "xMidYMid meet",
        class: "mini-photo-face-svg",
      });
      svg.append(faceSvgEl("image", { href: `/media/${cand.media_id}`, x: 0, y: 0, width: nw, height: nh }));
      const rx = Math.round((Number(cand.bbox_x) || 0) * nw);
      const ry = Math.round((Number(cand.bbox_y) || 0) * nh);
      const rw = Math.max(12, Math.round((Number(cand.bbox_w) || 0.15) * nw));
      const rh = Math.max(12, Math.round((Number(cand.bbox_h) || 0.15) * nh));
      const strokeW = Math.max(3, Math.round(Math.max(nw, nh) * 0.006));
      svg.append(faceSvgEl("rect", {
        x: rx, y: ry, width: rw, height: rh, rx: Math.max(4, strokeW * 2),
        fill: "none", stroke: "#75d7ae", "stroke-width": strokeW,
      }));
      el.miniPlayerStage.replaceChildren(svg);
    };
    imgProbe.onerror = () => {
      const fallbackImg = document.createElement("img");
      fallbackImg.src = `/media/${cand.media_id}`;
      el.miniPlayerStage.replaceChildren(fallbackImg);
    };
    imgProbe.src = `/media/${cand.media_id}`;
  }
}

async function submitSingleFaceDecision(action, faceId, personId = null) {
  try {
    await api("/api/people/decisions", {
      method: "POST",
      body: { action, face_ids: [Number(faceId)], person_id: personId !== null ? Number(personId) : null },
    });
    await Promise.all([refreshStats(), loadTags(), refreshHistoryButtons(), loadPeopleWorkspace()]);
  } catch (err) {
    showToast(err.message, true);
  }
}

async function runBatchPeopleDecision(action) {
  const selectedIds = [...state.people.selectedFaceIds];
  if (selectedIds.length === 0) return;
  try {
    if (action === "ignore") {
      await api("/api/people/decisions", { method: "POST", body: { action: "ignore", face_ids: selectedIds } });
      showToast(`Ignored ${selectedIds.length} background face(s).`);
    } else {
      const byPid = new Map();
      (state.people.suggestions || []).forEach((s) => {
        const fid = Number(s.face_id);
        if (state.people.selectedFaceIds.has(fid) && s.person_id) {
          const pid = Number(s.person_id);
          if (!byPid.has(pid)) byPid.set(pid, []);
          byPid.get(pid).push(fid);
        }
      });
      for (const [pid, fids] of byPid.entries()) {
        await api("/api/people/decisions", { method: "POST", body: { action, person_id: pid, face_ids: fids } });
      }
      showToast(action === "confirm" ? `Confirmed ${selectedIds.length} face match(es).` : `Marked ${selectedIds.length} candidate(s) as Not Match.`);
    }
    state.people.selectedFaceIds.clear();
    await Promise.all([refreshStats(), loadTags(), refreshHistoryButtons(), loadPeopleWorkspace()]);
  } catch (err) {
    showToast(err.message, true);
  }
}

function renderPeopleSuggestionsView() {
  if (!el.peopleSuggestionsGrid) return;
  el.peopleSuggestionsGrid.replaceChildren();
  const visible = getFilteredPeopleSuggestions();
  syncPeopleBatchBar(visible);

  if (visible.length === 0) {
    const emp = document.createElement("div");
    emp.className = "library-empty panel";
    if ((state.people.list || []).length === 0) {
      emp.textContent = (state.people.clusters || []).length > 0
        ? `No named People yet — open “Unnamed Clusters (${state.people.clusters.length})” above to name recurring faces in 1 click!`
        : "No named People yet. Index your photos/videos above, then name an Unnamed Cluster or use “＋ Seed Face” on any file.";
    } else {
      emp.textContent = `No unconfirmed face matches at ≥${state.people.minSimilarity}% confidence. Try lowering Min confidence or scanning new media.`;
    }
    el.peopleSuggestionsGrid.append(emp);
    return;
  }

  visible.forEach((sug) => {
    const fid = Number(sug.face_id);
    const isChecked = state.people.selectedFaceIds.has(fid);
    const card = document.createElement("article");
    card.className = `face-match-card${isChecked ? " is-selected" : ""}`;

    const top = document.createElement("div");
    top.className = "face-match-top";
    const chkLbl = document.createElement("label");
    chkLbl.className = `dup-keep-check-label${isChecked ? " is-checked" : ""}`;
    const chk = document.createElement("input");
    chk.type = "checkbox";
    chk.checked = isChecked;
    chk.addEventListener("change", () => {
      if (chk.checked) state.people.selectedFaceIds.add(fid);
      else state.people.selectedFaceIds.delete(fid);
      card.classList.toggle("is-selected", chk.checked);
      chkLbl.classList.toggle("is-checked", chk.checked);
      syncPeopleBatchBar(visible);
    });
    const pSpan = document.createElement("span");
    pSpan.textContent = sug.person_name;
    chkLbl.append(chk, pSpan);

    const confPill = document.createElement("span");
    confPill.className = "dup-confidence-pill";
    confPill.textContent = `${Number(sug.similarity_pct).toFixed(1)}% match`;
    top.append(chkLbl, confPill);

    const pairBox = document.createElement("div");
    pairBox.className = "face-match-compare-pair";

    const refSlot = document.createElement("div");
    refSlot.className = "face-crop-slot";
    const refFrame = document.createElement("div");
    refFrame.className = "face-crop-frame";
    if (sug.reference_crop_url) {
      const rImg = document.createElement("img");
      rImg.src = sug.reference_crop_url;
      rImg.alt = `Confirmed ${sug.person_name}`;
      rImg.loading = "lazy";
      refFrame.append(rImg);
    } else { refFrame.textContent = "👤"; }
    const refCap = document.createElement("span");
    refCap.className = "face-crop-caption";
    refCap.textContent = `Confirmed ${sug.person_name}`;
    refSlot.append(refFrame, refCap);

    const arrow = document.createElement("span");
    arrow.className = "face-match-arrow";
    arrow.textContent = "↔";

    const candSlot = document.createElement("div");
    candSlot.className = "face-crop-slot";
    const candFrame = document.createElement("div");
    candFrame.className = "face-crop-frame is-candidate";
    if (sug.crop_url) {
      const cImg = document.createElement("img");
      cImg.src = sug.crop_url;
      cImg.alt = "Candidate face crop";
      cImg.loading = "lazy";
      candFrame.append(cImg);
    } else { candFrame.textContent = "🔍"; }
    const candCap = document.createElement("span");
    candCap.className = "face-crop-caption";
    candCap.textContent = sug.frame_sec !== null && sug.frame_sec !== undefined
      ? `🎬 Video @ ${formatTimecode(sug.frame_sec)}`
      : "🖼 Photo Candidate";
    candSlot.append(candFrame, candCap);
    pairBox.append(refSlot, arrow, candSlot);

    const srcLine = document.createElement("div");
    srcLine.className = "face-match-source";
    const srcTitle = document.createElement("span");
    srcTitle.className = "face-match-source-title";
    srcTitle.textContent = sug.display_name || sug.filename;
    srcTitle.title = sug.filename;
    srcLine.append(srcTitle);
    if (sug.catalog_name) {
      const catPill = document.createElement("span");
      catPill.className = "card-catalog-chip";
      catPill.textContent = `📚 ${sug.catalog_name}`;
      srcLine.append(catPill);
    }

    const actions = document.createElement("div");
    actions.className = "face-match-actions";
    const confirmBtn = document.createElement("button");
    confirmBtn.type = "button";
    confirmBtn.className = "button button-primary";
    confirmBtn.textContent = "✓ Confirm";
    confirmBtn.addEventListener("click", () => submitSingleFaceDecision("confirm", fid, sug.person_id));

    const rejectBtn = document.createElement("button");
    rejectBtn.type = "button";
    rejectBtn.className = "button button-subtle";
    rejectBtn.textContent = `✕ Not ${sug.person_name}`;
    rejectBtn.addEventListener("click", () => submitSingleFaceDecision("reject", fid, sug.person_id));

    const ctxBtn = document.createElement("button");
    ctxBtn.type = "button";
    ctxBtn.className = "mini-button";
    ctxBtn.textContent = sug.media_type === "video" ? "▶ Context" : "🔍 Context";
    ctxBtn.addEventListener("click", () => openFaceCandidateContextMiniPlayer(sug));

    const stageBtn = document.createElement("button");
    stageBtn.type = "button";
    stageBtn.className = "mini-button";
    stageBtn.textContent = "▶ Stage";
    stageBtn.title = "Play full file at this face timestamp on the Weaver Main Stage";
    stageBtn.addEventListener("click", () =>
      openMediaOnMainStage(sug.media_id, {
        seekSec: sug.frame_sec !== null && sug.frame_sec !== undefined ? sug.frame_sec : null,
        autoplay: true,
      }),
    );

    const reassignToggleBtn = document.createElement("button");
    reassignToggleBtn.type = "button";
    reassignToggleBtn.className = "mini-button";
    reassignToggleBtn.textContent = "⇄";
    reassignToggleBtn.title = "Assign to a different Person";

    const ignoreBtn = document.createElement("button");
    ignoreBtn.type = "button";
    ignoreBtn.className = "mini-button";
    ignoreBtn.textContent = "⊘";
    ignoreBtn.title = "Ignore background passerby face";
    ignoreBtn.addEventListener("click", () => submitSingleFaceDecision("ignore", fid));

    actions.append(confirmBtn, rejectBtn, ctxBtn, stageBtn, reassignToggleBtn, ignoreBtn);

    const reassignRow = document.createElement("form");
    reassignRow.className = "face-reassign-row";
    reassignRow.hidden = true;
    const rInput = document.createElement("input");
    rInput.type = "text";
    rInput.setAttribute("list", "peopleNamesDatalist");
    rInput.maxLength = 80;
    rInput.placeholder = sug.runner_up ? `e.g. ${sug.runner_up.person_name}…` : "Different person name…";
    const rSave = document.createElement("button");
    rSave.type = "submit";
    rSave.className = "mini-button";
    rSave.textContent = "Assign";
    reassignRow.append(rInput, rSave);

    reassignToggleBtn.addEventListener("click", () => {
      reassignRow.hidden = !reassignRow.hidden;
      if (!reassignRow.hidden) rInput.focus();
    });
    reassignRow.addEventListener("submit", async (ev) => {
      ev.preventDefault();
      const targetName = rInput.value.trim();
      if (!targetName) return;
      try {
        await api("/api/people/name-cluster", {
          method: "POST",
          body: { face_ids: [fid], new_person_name: targetName },
        });
        showToast(`Assigned face to “${targetName}”.`);
        await Promise.all([refreshStats(), loadTags(), refreshHistoryButtons(), loadPeopleWorkspace()]);
      } catch (err) {
        showToast(err.message, true);
      }
    });

    card.append(top, pairBox, srcLine, actions, reassignRow);
    el.peopleSuggestionsGrid.append(card);
  });
}

function startEditingPersonInRoster(personObj) {
  state.people.editingPersonId = personObj.id;
  el.personEditorHeading.textContent = `✎ EDITING “${personObj.name.toUpperCase()}”`;
  el.personNameInput.value = personObj.name;
  el.personNotesInput.value = personObj.notes || "";
  el.personAutoTagCheck.checked = Boolean(personObj.linked_tag_id);
  el.personCreateSubmitBtn.textContent = "Save Person";
  el.personEditCancelBtn.hidden = false;
  el.personNameInput.focus();
}

function resetPersonRosterForm() {
  state.people.editingPersonId = null;
  if (el.personEditorHeading) el.personEditorHeading.textContent = "＋ CREATE PERSON";
  if (el.personNameInput) el.personNameInput.value = "";
  if (el.personNotesInput) el.personNotesInput.value = "";
  if (el.personAutoTagCheck) el.personAutoTagCheck.checked = true;
  if (el.personCreateSubmitBtn) el.personCreateSubmitBtn.textContent = "+ Create Person";
  if (el.personEditCancelBtn) el.personEditCancelBtn.hidden = true;
}

async function submitPersonRosterForm(ev) {
  if (ev) ev.preventDefault();
  const name = el.personNameInput.value.trim();
  const notes = el.personNotesInput.value.trim();
  const autoTag = Boolean(el.personAutoTagCheck.checked);
  if (!name) return;
  try {
    if (state.people.editingPersonId !== null) {
      await api(`/api/people/${state.people.editingPersonId}/update`, {
        method: "POST",
        body: { name, notes, create_linked_tag: autoTag, ...(autoTag ? {} : { linked_tag_id: null }) },
      });
      showToast(`Updated person “${name}”`);
    } else {
      await api("/api/people", { method: "POST", body: { name, notes, create_linked_tag: autoTag } });
      showToast(`Created person “${name}”`);
    }
    resetPersonRosterForm();
    await Promise.all([refreshStats(), loadTags(), loadPeopleWorkspace()]);
  } catch (err) {
    showToast(err.message, true);
  }
}

async function submitMergePeople() {
  const srcId = Number(el.personMergeSourceSelect?.value || 0);
  const tgtId = Number(el.personMergeTargetSelect?.value || 0);
  if (!srcId || !tgtId || srcId === tgtId) {
    showToast("Choose two different People profiles to merge.", true);
    return;
  }
  const srcObj = (state.people.list || []).find((p) => Number(p.id) === srcId);
  const tgtObj = (state.people.list || []).find((p) => Number(p.id) === tgtId);
  openConfirmModal({
    title: `Merge “${srcObj?.name || srcId}” into “${tgtObj?.name || tgtId}”?`,
    description: `All confirmed faces, decisions, and notes from “${srcObj?.name}” will be consolidated onto “${tgtObj?.name}”, and “${srcObj?.name}” will be removed.`,
    confirmLabel: "Merge People",
    triggerEl: el.personMergeBtn,
    onConfirm: async () => {
      try {
        const res = await api("/api/people/merge", {
          method: "POST",
          body: { source_person_id: srcId, target_person_id: tgtId },
        });
        showToast(`Merged ${res.merged_faces} face(s) into “${res.person.name}”.`);
        await Promise.all([refreshStats(), loadTags(), loadPeopleWorkspace()]);
      } catch (err) {
        showToast(err.message, true);
      }
    },
  });
}

async function navigateToPersonInLibrary(personId, personName = "") {
  pushNavCheckpoint();
  state.library.personId = Number(personId);
  state.library.personName = personName || "";
  state.library.tagId = null;
  state.library.offset = 0;
  switchView("library");
}

function clearLibraryPersonFilter() {
  state.library.personId = null;
  state.library.personName = "";
  state.library.offset = 0;
  loadLibraryMedia(true).catch((err) => showToast(err.message, true));
}

function renderPeopleRosterView() {
  if (!el.peopleRosterGrid) return;
  el.peopleRosterGrid.replaceChildren();
  const q = (el.peopleSearchInput?.value || "").trim().toLocaleLowerCase();
  const people = (state.people.list || []).filter(
    (p) => !q || p.name.toLocaleLowerCase().includes(q) || String(p.notes || "").toLocaleLowerCase().includes(q),
  );
  if (people.length === 0) {
    const emp = document.createElement("div");
    emp.className = "library-empty panel";
    emp.textContent = "No named People match your filter. Use the form above or name an Unnamed Cluster.";
    el.peopleRosterGrid.append(emp);
    return;
  }

  people.forEach((p) => {
    const card = document.createElement("article");
    card.className = "person-roster-card";

    const head = document.createElement("div");
    head.className = "person-roster-head";
    const avatar = document.createElement("div");
    avatar.className = "person-avatar-box";
    if (p.cover_crop_url) {
      const img = document.createElement("img");
      img.src = p.cover_crop_url;
      img.alt = p.name;
      img.loading = "lazy";
      avatar.append(img);
    } else { avatar.textContent = "👤"; }

    const meta = document.createElement("div");
    meta.className = "person-roster-meta";
    const nm = document.createElement("div");
    nm.className = "person-roster-name";
    nm.textContent = p.name;
    const sub = document.createElement("div");
    sub.className = "person-roster-notes";
    sub.textContent = p.notes || `${p.media_count} file(s) · ${p.confirmed_count} confirmed face(s)`;
    meta.append(nm, sub);
    head.append(avatar, meta);

    const badges = document.createElement("div");
    badges.className = "person-roster-badges";
    const fPill = document.createElement("span");
    fPill.className = "rename-status-pill is-synced";
    fPill.textContent = `${p.confirmed_count} face(s) · ${p.media_count} file(s)`;
    badges.append(fPill);

    if (p.linked_tag_name) {
      const tPill = document.createElement("span");
      tPill.className = "dup-reason-pill";
      tPill.textContent = `🏷 ${p.linked_tag_name}`;
      badges.append(tPill);
    }
    if (Number(p.pending_suggestions_count) > 0) {
      const sBtn = document.createElement("button");
      sBtn.type = "button";
      sBtn.className = "mini-button";
      sBtn.textContent = `✓ ${p.pending_suggestions_count} potential`;
      sBtn.addEventListener("click", () => {
        state.people.filterPersonId = String(p.id);
        if (el.peopleFilterPersonSelect) el.peopleFilterPersonSelect.value = String(p.id);
        switchPeopleSubmode("suggestions");
        loadPeopleWorkspace();
      });
      badges.append(sBtn);
    }

    const actions = document.createElement("div");
    actions.className = "person-roster-actions";
    const viewBtn = document.createElement("button");
    viewBtn.type = "button";
    viewBtn.className = "button button-primary";
    viewBtn.textContent = "▦ View Media";
    viewBtn.disabled = Number(p.media_count) === 0;
    viewBtn.addEventListener("click", () => navigateToPersonInLibrary(p.id, p.name));

    const editBtn = document.createElement("button");
    editBtn.type = "button";
    editBtn.className = "mini-button";
    editBtn.textContent = "✎ Edit";
    editBtn.addEventListener("click", () => startEditingPersonInRoster(p));

    const delBtn = document.createElement("button");
    delBtn.type = "button";
    delBtn.className = "mini-button recycle-stage-btn";
    delBtn.textContent = "×";
    delBtn.title = `Delete person profile “${p.name}” (keeps media files untouched)`;
    delBtn.addEventListener("click", () => {
      openConfirmModal({
        title: `Delete person profile “${p.name}”?`,
        description: `Removes “${p.name}” from the People roster and returns their ${p.confirmed_count} face crop(s) to Unassigned. No media files or tags are deleted.`,
        confirmLabel: "Delete Person Profile",
        triggerEl: delBtn,
        onConfirm: async () => {
          try {
            await api(`/api/people/${p.id}/delete`, { method: "POST", body: {} });
            showToast(`Deleted person profile “${p.name}”.`);
            await Promise.all([refreshStats(), loadPeopleWorkspace()]);
          } catch (err) {
            showToast(err.message, true);
          }
        },
      });
    });

    actions.append(viewBtn, editBtn, delBtn);
    card.append(head, badges, actions);
    el.peopleRosterGrid.append(card);
  });
}

function renderPeopleClustersView() {
  if (!el.peopleClustersGrid) return;
  el.peopleClustersGrid.replaceChildren();
  const clusters = state.people.clusters || [];
  if (clusters.length === 0) {
    const emp = document.createElement("div");
    emp.className = "library-empty panel";
    emp.textContent = "No recurring unnamed face clusters (2+ appearances) found at current similarity. Click “Index Photo & Video Faces” above or lower Min confidence.";
    el.peopleClustersGrid.append(emp);
    return;
  }

  clusters.forEach((clust, cIdx) => {
    const card = document.createElement("article");
    card.className = "unnamed-cluster-card";
    const checkedSet = new Set((clust.faces || []).map((f) => Number(f.face_id)));

    const top = document.createElement("div");
    top.className = "face-match-top";
    const title = document.createElement("strong");
    title.textContent = `Unnamed Person #${cIdx + 1}`;
    const pill = document.createElement("span");
    pill.className = "rename-status-pill is-pending";
    pill.textContent = `${clust.face_count} faces · ${clust.media_count} file(s) · ~${clust.avg_similarity_pct}% sim`;
    top.append(title, pill);

    const strip = document.createElement("div");
    strip.className = "cluster-thumbs-strip";
    (clust.faces || []).forEach((f) => {
      const fid = Number(f.face_id);
      const tile = document.createElement("label");
      tile.className = "cluster-face-tile";
      tile.title = `${f.display_name || f.filename}${f.frame_sec !== null && f.frame_sec !== undefined ? ` @ ${formatTimecode(f.frame_sec)}` : ""} — uncheck to exclude`;
      const chk = document.createElement("input");
      chk.type = "checkbox";
      chk.checked = true;
      chk.addEventListener("change", () => {
        if (chk.checked) checkedSet.add(fid);
        else checkedSet.delete(fid);
        tile.classList.toggle("is-unchecked", !chk.checked);
      });
      if (f.crop_url) {
        const img = document.createElement("img");
        img.src = f.crop_url;
        img.alt = "Unnamed cluster face";
        img.loading = "lazy";
        tile.append(img);
      }
      tile.append(chk);
      strip.append(tile);
    });

    const form = document.createElement("form");
    form.className = "cluster-name-form";
    const nameInp = document.createElement("input");
    nameInp.type = "text";
    nameInp.setAttribute("list", "peopleNamesDatalist");
    nameInp.maxLength = 80;
    nameInp.placeholder = clust.suggested_person
      ? `Name person (looks like ${clust.suggested_person.person_name}?)…`
      : "Enter person's name…";
    if (clust.suggested_person) nameInp.value = clust.suggested_person.person_name;

    const saveBtn = document.createElement("button");
    saveBtn.type = "submit";
    saveBtn.className = "button button-primary";
    saveBtn.textContent = "✓ Name Cluster";

    const ignClusterBtn = document.createElement("button");
    ignClusterBtn.type = "button";
    ignClusterBtn.className = "mini-button";
    ignClusterBtn.textContent = "⊘";
    ignClusterBtn.title = "Ignore checked background faces";
    ignClusterBtn.addEventListener("click", async () => {
      if (checkedSet.size === 0) return;
      try {
        await api("/api/people/decisions", { method: "POST", body: { action: "ignore", face_ids: [...checkedSet] } });
        showToast(`Ignored ${checkedSet.size} background face(s).`);
        await Promise.all([refreshHistoryButtons(), loadPeopleWorkspace()]);
      } catch (err) {
        showToast(err.message, true);
      }
    });

    form.append(nameInp, saveBtn, ignClusterBtn);
    form.addEventListener("submit", async (ev) => {
      ev.preventDefault();
      const nm = nameInp.value.trim();
      if (!nm || checkedSet.size === 0) {
        showToast("Enter a name and keep at least one face crop checked.", true);
        return;
      }
      try {
        const res = await api("/api/people/name-cluster", {
          method: "POST",
          body: { face_ids: [...checkedSet], new_person_name: nm },
        });
        showToast(`Named ${checkedSet.size} face(s) as “${res.person.name}”! Checking remaining potential matches…`);
        await Promise.all([refreshStats(), loadTags(), refreshHistoryButtons(), loadPeopleWorkspace()]);
      } catch (err) {
        showToast(err.message, true);
      }
    });

    card.append(top, strip, form);
    el.peopleClustersGrid.append(card);
  });
}

function syncStageFacesOnMediaLoad(media = state.currentMedia) {
  state.stageFaces.selectedFaceId = null;
  state.stageFaces.drawingStart = null;
  if (state.stageFaces.drawMode) state.stageFaces.drawMode = false;
  updateStageFaceButtonsAndInspector(media);
  renderStageFacesOverlay();
}

function updateStageFaceButtonsAndInspector(media = state.currentMedia) {
  const faces = Array.isArray(media?.faces) ? media.faces.filter((f) => f.assignment_state !== "ignored") : [];
  if (el.stageFacesCountSpan) el.stageFacesCountSpan.textContent = String(faces.length);
  if (el.stageFacesToggleBtn) {
    const active = Boolean(state.stageFaces.visible || state.stageFaces.drawMode);
    el.stageFacesToggleBtn.classList.toggle("active", active);
    el.stageFacesToggleBtn.setAttribute("aria-pressed", String(active));
  }
  if (el.stageDrawFaceBtn) {
    el.stageDrawFaceBtn.classList.toggle("active", Boolean(state.stageFaces.drawMode));
    el.stageDrawFaceBtn.setAttribute("aria-pressed", String(Boolean(state.stageFaces.drawMode)));
  }

  if (!el.stageFaceInspectorBar) return;
  if (!media || (!state.stageFaces.visible && !state.stageFaces.drawMode)) {
    el.stageFaceInspectorBar.hidden = true;
    return;
  }
  el.stageFaceInspectorBar.hidden = false;

  const selFace = faces.find((f) => Number(f.id) === Number(state.stageFaces.selectedFaceId)) || faces[0] || null;
  if (!selFace) {
    state.stageFaces.selectedFaceId = null;
    el.stageFaceCropImg.hidden = true;
    el.stageFaceQuickConfirmBtn.hidden = true;
    el.stageFaceQuickRejectBtn.hidden = true;
    el.stageFaceStatusBadge.className = "rename-status-pill";
    el.stageFaceStatusBadge.textContent = state.stageFaces.drawMode
      ? "Drag a box around any face on the photo or paused video frame above…"
      : "0 faces indexed on this file — click “⚡ Scan Faces” or “＋ Seed Face”";
    setButtonDisabled(el.stageFaceAssignBtn, true);
    setButtonDisabled(el.stageFaceIgnoreBtn, true);
    return;
  }

  state.stageFaces.selectedFaceId = selFace.id;
  setButtonDisabled(el.stageFaceAssignBtn, false);
  setButtonDisabled(el.stageFaceIgnoreBtn, false);

  if (selFace.crop_url) {
    el.stageFaceCropImg.src = selFace.crop_url;
    el.stageFaceCropImg.hidden = false;
  } else { el.stageFaceCropImg.hidden = true; }

  if (selFace.assignment_state === "confirmed" && selFace.person_name) {
    el.stageFaceStatusBadge.className = "rename-status-pill is-synced";
    el.stageFaceStatusBadge.textContent = `✓ Confirmed: ${selFace.person_name}`;
    el.stageFacePersonInput.value = selFace.person_name;
    el.stageFaceQuickConfirmBtn.hidden = true;
    el.stageFaceQuickRejectBtn.hidden = true;
  } else if (selFace.suggested_person_id && selFace.suggested_person_name) {
    el.stageFaceStatusBadge.className = "rename-status-pill is-pending";
    el.stageFaceStatusBadge.textContent = `Suggested: ${selFace.suggested_person_name} (${Number(selFace.suggested_similarity_pct).toFixed(1)}%)`;
    el.stageFacePersonInput.value = selFace.suggested_person_name;
    el.stageFaceQuickConfirmBtn.hidden = false;
    el.stageFaceQuickConfirmBtn.textContent = `✓ Confirm ${selFace.suggested_person_name}`;
    el.stageFaceQuickRejectBtn.hidden = false;
    el.stageFaceQuickRejectBtn.textContent = `✕ Not ${selFace.suggested_person_name}`;
  } else {
    el.stageFaceStatusBadge.className = "rename-status-pill";
    el.stageFaceStatusBadge.textContent = `Unnamed Face #${selFace.id}`;
    el.stageFacePersonInput.value = "";
    el.stageFaceQuickConfirmBtn.hidden = true;
    el.stageFaceQuickRejectBtn.hidden = true;
  }
}

function getStageIntrinsicDimensions() {
  if (!state.currentMedia || !el.mediaStage) return null;
  if (state.currentMedia.media_type === "video") {
    const v = state.currentVideo;
    if (!v) return null;
    const vw = Number(v.videoWidth) || Number(state.currentMedia.video_width) || 0;
    const vh = Number(v.videoHeight) || Number(state.currentMedia.video_height) || 0;
    return vw > 16 && vh > 16 ? { width: vw, height: vh, drawable: v } : null;
  }
  const img = el.mediaStage.querySelector("img");
  if (!img) return null;
  const iw = Number(img.naturalWidth) || 0;
  const ih = Number(img.naturalHeight) || 0;
  return iw > 16 && ih > 16 ? { width: iw, height: ih, drawable: img } : null;
}

function clientPointToNormalizedStageCoords(svgNode, dims, clientX, clientY) {
  const rect = svgNode.getBoundingClientRect();
  if (rect.width <= 0 || rect.height <= 0) return { nx: 0.5, ny: 0.5 };
  const scale = Math.min(rect.width / dims.width, rect.height / dims.height);
  const dispW = dims.width * scale;
  const dispH = dims.height * scale;
  const offX = (rect.width - dispW) * 0.5;
  const offY = (rect.height - dispH) * 0.5;
  const nx = Math.max(0, Math.min(1, (clientX - rect.left - offX) / Math.max(1, dispW)));
  const ny = Math.max(0, Math.min(1, (clientY - rect.top - offY) / Math.max(1, dispH)));
  return { nx, ny };
}

function renderStageFacesOverlay() {
  if (!el.mediaStage) return;
  const oldSvg = el.mediaStage.querySelector(".stage-faces-svg");
  if (oldSvg) oldSvg.remove();

  const media = state.currentMedia;
  if (!media || (!state.stageFaces.visible && !state.stageFaces.drawMode)) return;

  const dims = getStageIntrinsicDimensions();
  if (!dims) {
    const mediaNode = el.mediaStage.querySelector("img, video");
    if (mediaNode && !mediaNode.dataset.faceOverlayWait) {
      mediaNode.dataset.faceOverlayWait = "1";
      const evtName = media.media_type === "video" ? "loadedmetadata" : "load";
      mediaNode.addEventListener(evtName, () => {
        delete mediaNode.dataset.faceOverlayWait;
        renderStageFacesOverlay();
      }, { once: true });
    }
    return;
  }

  const W = dims.width;
  const H = dims.height;
  const svg = faceSvgEl("svg", {
    viewBox: `0 0 ${W} ${H}`,
    preserveAspectRatio: "xMidYMid meet",
    class: `stage-faces-svg${state.stageFaces.drawMode ? " is-draw-mode" : ""}`,
  });

  const faces = (Array.isArray(media.faces) ? media.faces : []).filter((f) => f.assignment_state !== "ignored");
  const strokeUnit = Math.max(2, Math.round(Math.max(W, H) * 0.0045));
  const fontSize = Math.max(12, Math.round(Math.max(W, H) * 0.019));

  faces.forEach((f) => {
    const isSelected = Number(f.id) === Number(state.stageFaces.selectedFaceId);
    const isConfirmed = f.assignment_state === "confirmed" && f.person_name;
    const isSuggested = !isConfirmed && f.suggested_person_name;
    const strokeColor = isConfirmed ? "#75d7ae" : (isSuggested ? "#f0b965" : "#8b9cff");

    const rx = Math.round(f.bbox_x * W);
    const ry = Math.round(f.bbox_y * H);
    const rw = Math.max(14, Math.round(f.bbox_w * W));
    const rh = Math.max(14, Math.round(f.bbox_h * H));

    const g = faceSvgEl("g", { class: "stage-face-box-group" });
    g.append(faceSvgEl("rect", {
      x: rx, y: ry, width: rw, height: rh, rx: Math.max(4, strokeUnit * 2),
      fill: isSelected ? "rgba(139,156,255,0.16)" : "rgba(0,0,0,0.02)",
      stroke: strokeColor,
      "stroke-width": isSelected ? strokeUnit * 1.7 : strokeUnit,
      "stroke-dasharray": isConfirmed ? "" : `${strokeUnit * 2.5} ${strokeUnit * 1.5}`,
    }));

    const lblText = isConfirmed
      ? `✓ ${f.person_name}`
      : (isSuggested ? `${f.suggested_person_name}? (${Math.round(f.suggested_similarity_pct)}%)` : `Face #${f.id}`);
    const pillW = Math.min(W - rx, Math.max(rw, Math.round(lblText.length * fontSize * 0.6 + 14)));
    const pillH = Math.round(fontSize * 1.55);
    const pillY = ry >= pillH + 4 ? ry - pillH - 2 : Math.min(H - pillH, ry + rh + 2);

    g.append(faceSvgEl("rect", {
      x: rx, y: pillY, width: pillW, height: pillH, rx: Math.max(4, strokeUnit),
      fill: "rgba(15, 19, 28, 0.88)", stroke: strokeColor,
      "stroke-width": Math.max(1, Math.round(strokeUnit * 0.6)),
    }));
    g.append(faceSvgEl("text", {
      x: rx + 7, y: pillY + Math.round(pillH * 0.73),
      fill: "#f2f6ff", "font-size": fontSize, "font-weight": "700",
    }, lblText));

    g.addEventListener("click", (ev) => {
      ev.stopPropagation();
      state.stageFaces.selectedFaceId = f.id;
      if (media.media_type === "video" && state.currentVideo && f.frame_sec !== null && f.frame_sec !== undefined) {
        state.currentVideo.pause();
        state.currentVideo.currentTime = Number(f.frame_sec) || 0;
      }
      updateStageFaceButtonsAndInspector(media);
      renderStageFacesOverlay();
    });
    svg.append(g);
  });

  if (state.stageFaces.drawMode) {
    let draftRect = null;
    svg.addEventListener("pointerdown", (ev) => {
      if (ev.button !== 0) return;
      ev.preventDefault();
      svg.setPointerCapture(ev.pointerId);
      const pt = clientPointToNormalizedStageCoords(svg, dims, ev.clientX, ev.clientY);
      state.stageFaces.drawingStart = pt;
      draftRect = faceSvgEl("rect", {
        x: Math.round(pt.nx * W), y: Math.round(pt.ny * H), width: 2, height: 2,
        fill: "rgba(117, 215, 174, 0.18)", stroke: "#75d7ae", "stroke-width": strokeUnit * 1.4,
      });
      svg.append(draftRect);
    });
    svg.addEventListener("pointermove", (ev) => {
      if (!state.stageFaces.drawingStart || !draftRect) return;
      const cur = clientPointToNormalizedStageCoords(svg, dims, ev.clientX, ev.clientY);
      const x0 = Math.min(state.stageFaces.drawingStart.nx, cur.nx);
      const y0 = Math.min(state.stageFaces.drawingStart.ny, cur.ny);
      const bw = Math.max(0.01, Math.abs(cur.nx - state.stageFaces.drawingStart.nx));
      const bh = Math.max(0.01, Math.abs(cur.ny - state.stageFaces.drawingStart.ny));
      draftRect.setAttribute("x", String(Math.round(x0 * W)));
      draftRect.setAttribute("y", String(Math.round(y0 * H)));
      draftRect.setAttribute("width", String(Math.round(bw * W)));
      draftRect.setAttribute("height", String(Math.round(bh * H)));
    });
    svg.addEventListener("pointerup", async (ev) => {
      if (!state.stageFaces.drawingStart) return;
      const startPt = state.stageFaces.drawingStart;
      state.stageFaces.drawingStart = null;
      const endPt = clientPointToNormalizedStageCoords(svg, dims, ev.clientX, ev.clientY);
      const bx = Math.min(startPt.nx, endPt.nx);
      const by = Math.min(startPt.ny, endPt.ny);
      const bw = Math.abs(endPt.nx - startPt.nx);
      const bh = Math.abs(endPt.ny - startPt.ny);
      if (draftRect) draftRect.remove();
      draftRect = null;
      if (bw < 0.025 || bh < 0.025) {
        showToast("Drag a slightly larger box around the face to seed it.", true);
        return;
      }
      await submitManualStageFaceSeed({ bbox_x: bx, bbox_y: by, bbox_w: bw, bbox_h: bh }, dims);
    });
  }
  el.mediaStage.append(svg);
}

async function submitManualStageFaceSeed(normBox, dims) {
  if (!state.currentMedia) return;
  const mediaId = state.currentMedia.id;
  const frameSec = (state.currentMedia.media_type === "video" && state.currentVideo)
    ? Number((state.currentVideo.currentTime || 0).toFixed(3))
    : null;
  let clientExtracted = { crop_data_url: "", embedding: null };
  try {
    if (typeof extract112CropAndEmbeddingClient === "function" && dims?.drawable) {
      clientExtracted = extract112CropAndEmbeddingClient(dims.drawable, dims.width, dims.height, normBox);
    }
  } catch {}

  try {
    const res = await api(`/api/media/${mediaId}/faces/manual`, {
      method: "POST",
      body: { ...normBox, frame_sec: frameSec, crop_data_url: clientExtracted.crop_data_url || "", embedding: clientExtracted.embedding || null },
    });
    state.currentMedia.faces = res.faces || [];
    state.stageFaces.drawMode = false;
    state.stageFaces.visible = true;
    state.stageFaces.selectedFaceId = res.face_id;
    updateStageFaceButtonsAndInspector(state.currentMedia);
    renderStageFacesOverlay();
    if (el.stageFacePersonInput) el.stageFacePersonInput.focus();
    showToast("Seeded face region — enter or confirm their name below!");
  } catch (err) {
    showToast(err.message, true);
  }
}

function toggleStageFacesOverlay(forceState = null) {
  state.stageFaces.visible = forceState !== null ? Boolean(forceState) : !state.stageFaces.visible;
  if (!state.stageFaces.visible) state.stageFaces.drawMode = false;
  updateStageFaceButtonsAndInspector(state.currentMedia);
  renderStageFacesOverlay();
}

function toggleStageDrawFaceMode() {
  if (!state.currentMedia) return;
  state.stageFaces.drawMode = !state.stageFaces.drawMode;
  if (state.stageFaces.drawMode) {
    state.stageFaces.visible = true;
    if (state.currentVideo && !state.currentVideo.paused) state.currentVideo.pause();
    showToast("Click and drag a box around any face on the stage.");
  }
  updateStageFaceButtonsAndInspector(state.currentMedia);
  renderStageFacesOverlay();
}

async function scanCurrentStageMediaFacesNow() {
  if (!state.currentMedia) return;
  const mid = state.currentMedia.id;
  setButtonDisabled(el.stageScanFacesNowBtn, true);
  try {
    let res;
    if (state.config.face_engine?.can_server_detect !== false) {
      res = await api(`/api/media/${mid}/faces/scan`, { method: "POST", body: { force: true } });
    } else {
      res = await detectFacesForSingleCandidateClient(state.currentMedia);
    }
    state.currentMedia.faces = res.faces || [];
    state.stageFaces.visible = true;
    updateStageFaceButtonsAndInspector(state.currentMedia);
    renderStageFacesOverlay();
    showToast(`Detected ${(state.currentMedia.faces || []).length} face(s) on this file.`);
  } catch (err) {
    showToast(err.message, true);
  } finally {
    setButtonDisabled(el.stageScanFacesNowBtn, false);
  }
}

async function assignSelectedStageFaceName(ev) {
  if (ev) ev.preventDefault();
  const media = state.currentMedia;
  const fid = state.stageFaces.selectedFaceId;
  const nm = el.stageFacePersonInput?.value.trim() || "";
  if (!media || !fid || !nm) {
    showToast("Select a face box and enter a Person name.", true);
    return;
  }
  try {
    const res = await api("/api/people/name-cluster", {
      method: "POST",
      body: { face_ids: [Number(fid)], new_person_name: nm },
    });
    const freshFaces = await api(`/api/media/${media.id}/faces`);
    media.faces = freshFaces.faces || [];
    await Promise.all([refreshStats(), loadTags(), refreshHistoryButtons(), loadPeopleSummaryForDatalist()]);
    if (typeof loadRelatedMediaPreview === "function") loadRelatedMediaPreview();
    updateStageFaceButtonsAndInspector(media);
    renderStageFacesOverlay();
    showToast(`Confirmed face as “${res.person.name}”! Check 👤 Koh for potential matches across your catalog.`);
  } catch (err) {
    showToast(err.message, true);
  }
}

async function quickDecideSelectedStageFace(action) {
  const media = state.currentMedia;
  const faces = Array.isArray(media?.faces) ? media.faces : [];
  const selFace = faces.find((f) => Number(f.id) === Number(state.stageFaces.selectedFaceId));
  if (!media || !selFace) return;
  try {
    const pid = selFace.suggested_person_id || selFace.person_id || null;
    await api("/api/people/decisions", {
      method: "POST",
      body: { action, face_ids: [Number(selFace.id)], person_id: pid },
    });
    const freshFaces = await api(`/api/media/${media.id}/faces`);
    media.faces = freshFaces.faces || [];
    await Promise.all([refreshStats(), loadTags(), refreshHistoryButtons(), loadPeopleSummaryForDatalist()]);
    updateStageFaceButtonsAndInspector(media);
    renderStageFacesOverlay();
    showToast(action === "confirm" ? "Confirmed face match!" : (action === "ignore" ? "Ignored background face." : "Marked as Not Match."));
  } catch (err) {
    showToast(err.message, true);
  }
}
