/* static/js/15_media_details.js — Per-Media Extended Metadata Notes & Custom Details Inspector (Feature F-58) */
"use strict";

function buildMediaDetailsTooltipText(item) {
  if (!item) return "";
  const lines = [];
  if (item.notes && String(item.notes).trim()) {
    const trimmed = String(item.notes).trim();
    lines.push(`Notes: ${trimmed.length > 140 ? trimmed.slice(0, 139) + "…" : trimmed}`);
  }
  if (item.creator_credit) lines.push(`Creator: ${item.creator_credit}`);
  if (item.source_origin) lines.push(`Source: ${item.source_origin}`);
  if (item.recorded_date) lines.push(`Recorded: ${item.recorded_date}`);
  if (item.location_label) lines.push(`Location: ${item.location_label}`);
  const custom = Array.isArray(item.custom_details) ? item.custom_details : [];
  custom.slice(0, 5).forEach((d) => {
    if (d && d.key) lines.push(`${d.key}: ${d.value || ""}`);
  });
  return lines.join("\n");
}

function buildMediaDetailsInlinePreview(media) {
  if (!media) return "No notes or custom details yet";
  const parts = [];
  if (media.notes && String(media.notes).trim()) {
    const oneLine = String(media.notes).replace(/\s+/g, " ").trim();
    parts.push(oneLine.length > 68 ? `${oneLine.slice(0, 67)}…` : oneLine);
  }
  if (media.creator_credit) parts.push(`👤 ${media.creator_credit}`);
  if (media.recorded_date) parts.push(`📅 ${media.recorded_date}`);
  if (media.location_label) parts.push(`📍 ${media.location_label}`);
  if (media.source_origin) parts.push(`🔗 ${media.source_origin}`);
  const custom = Array.isArray(media.custom_details) ? media.custom_details : [];
  custom.slice(0, 2).forEach((d) => {
    if (d && d.key) parts.push(`${d.key}: ${d.value}`);
  });
  return parts.length > 0 ? parts.join(" · ") : "No notes or custom details yet";
}

function markMediaDetailsDirty(isDirty) {
  state.mediaDetails.dirty = Boolean(isDirty);
  setButtonDisabled(el.detailSaveBtn, !state.mediaDetails.dirty);
  setButtonDisabled(el.detailResetBtn, !state.mediaDetails.dirty);
  if (el.mediaDetailsDirtyHint) {
    el.mediaDetailsDirtyHint.textContent = state.mediaDetails.dirty
      ? "Unsaved changes — click Save Notes & Details"
      : "All metadata details saved in SQLite";
  }
}

function addCustomDetailFieldRow(keyText = "", valText = "", focusKey = false) {
  if (!el.detailCustomFieldsList) return;
  const existingEmpty = el.detailCustomFieldsList.querySelector(".tag-list-empty");
  if (existingEmpty) existingEmpty.remove();

  const row = document.createElement("div");
  row.className = "custom-detail-row";

  const keyInput = document.createElement("input");
  keyInput.type = "text";
  keyInput.className = "custom-detail-key-input";
  keyInput.maxLength = 80;
  keyInput.placeholder = "Field name (e.g. Camera, Scene, License)…";
  keyInput.value = keyText;
  keyInput.addEventListener("input", () => markMediaDetailsDirty(true));

  const valInput = document.createElement("input");
  valInput.type = "text";
  valInput.className = "custom-detail-val-input";
  valInput.maxLength = 1000;
  valInput.placeholder = "Detail value…";
  valInput.value = valText;
  valInput.addEventListener("input", () => markMediaDetailsDirty(true));

  const rmBtn = document.createElement("button");
  rmBtn.type = "button";
  rmBtn.className = "custom-detail-remove-btn";
  rmBtn.textContent = "×";
  rmBtn.title = "Remove custom field";
  rmBtn.setAttribute("aria-label", "Remove custom metadata field");
  rmBtn.addEventListener("click", () => {
    row.remove();
    if (el.detailCustomFieldsList.children.length === 0) {
      renderEmptyCustomDetailsPlaceholder();
    }
    markMediaDetailsDirty(true);
  });

  row.append(keyInput, valInput, rmBtn);
  el.detailCustomFieldsList.append(row);
  if (focusKey) keyInput.focus();
}

function renderEmptyCustomDetailsPlaceholder() {
  if (!el.detailCustomFieldsList) return;
  el.detailCustomFieldsList.replaceChildren();
  const emp = document.createElement("div");
  emp.className = "tag-list-empty";
  emp.textContent = "No custom key-value fields yet — click “+ Add Custom Field” above.";
  el.detailCustomFieldsList.append(emp);
}

function toggleMediaDetailsPanel(forceOpen = null) {
  if (!el.mediaDetailsBody || !el.mediaDetailsToggleBtn) return;
  const nextOpen = forceOpen !== null ? Boolean(forceOpen) : el.mediaDetailsBody.hidden;
  state.mediaDetails.expanded = nextOpen;
  el.mediaDetailsBody.hidden = !nextOpen;
  el.mediaDetailsToggleBtn.setAttribute("aria-expanded", String(nextOpen));
  el.mediaDetailsToggleBtn.textContent = nextOpen ? "▾ Hide Notes & Details" : "▸ Edit Notes & Details";
}

function renderMediaDetailsPanel(media = state.currentMedia) {
  if (!el.mediaDetailsPanel) return;
  if (!media) {
    el.mediaDetailsPanel.hidden = true;
    return;
  }
  el.mediaDetailsPanel.hidden = false;

  const cnt = Number(media.metadata_details_count || 0);
  el.mediaDetailsCountBadge.textContent = String(cnt);
  el.mediaDetailsSummaryPreview.textContent = buildMediaDetailsInlinePreview(media);
  el.mediaDetailsSummaryPreview.title = buildMediaDetailsTooltipText(media);

  el.detailDisplayNameInput.value = media.display_name || media.filename || "";
  el.detailCreatorInput.value = media.creator_credit || "";
  el.detailSourceInput.value = media.source_origin || "";
  el.detailRecordedDateInput.value = media.recorded_date || "";
  el.detailLocationInput.value = media.location_label || "";
  el.detailNotesTextarea.value = media.notes || "";

  el.detailCustomFieldsList.replaceChildren();
  const customArr = Array.isArray(media.custom_details) ? media.custom_details : [];
  if (customArr.length === 0) {
    renderEmptyCustomDetailsPlaceholder();
  } else {
    customArr.forEach((entry) => {
      if (entry && entry.key) {
        addCustomDetailFieldRow(entry.key, entry.value || "", false);
      }
    });
  }

  markMediaDetailsDirty(false);
  if (typeof syncReviewInspectorBadges === "function") syncReviewInspectorBadges(media);
  if (state.mediaDetails.openOnNextLoad) {
    state.mediaDetails.openOnNextLoad = false;
    if (typeof switchReviewInspectorTab === "function") switchReviewInspectorTab("details");
    toggleMediaDetailsPanel(true);
    setTimeout(() => el.detailNotesTextarea?.focus(), 40);
  } else {
    toggleMediaDetailsPanel(true);
  }
}

function collectCustomDetailsFromForm() {
  const out = [];
  if (!el.detailCustomFieldsList) return out;
  el.detailCustomFieldsList.querySelectorAll(".custom-detail-row").forEach((row) => {
    const kEl = row.querySelector(".custom-detail-key-input");
    const vEl = row.querySelector(".custom-detail-val-input");
    const k = kEl ? kEl.value.trim() : "";
    const v = vEl ? vEl.value.trim() : "";
    if (!k && !v) return;
    out.push({ key: k, value: v });
  });
  return out;
}

async function submitMediaDetailsForm(ev) {
  if (ev) ev.preventDefault();
  if (!state.currentMedia) return;
  const mediaId = state.currentMedia.id;

  const customList = collectCustomDetailsFromForm();
  const missingKey = customList.find((d) => !d.key && d.value);
  if (missingKey) {
    showToast("Enter a field name for every custom detail value (or remove the row).", true);
    return;
  }

  setButtonDisabled(el.detailSaveBtn, true);
  try {
    const res = await api(`/api/media/${mediaId}/details`, {
      method: "POST",
      body: {
        display_name: el.detailDisplayNameInput.value.trim(),
        creator_credit: el.detailCreatorInput.value.trim(),
        source_origin: el.detailSourceInput.value.trim(),
        recorded_date: el.detailRecordedDateInput.value.trim(),
        location_label: el.detailLocationInput.value.trim(),
        notes: el.detailNotesTextarea.value,
        custom_details: customList,
      },
    });

    if (state.currentMedia && state.currentMedia.id === mediaId) {
      Object.assign(state.currentMedia, res);
      renderMediaCaptionAndRenameBar(state.currentMedia);
      renderMediaDetailsPanel(state.currentMedia);
    }
    const qItem = state.queue.find((it) => it.id === mediaId);
    if (qItem) Object.assign(qItem, res);

    await refreshHistoryButtons();
    const xmpNote = res.sidecar_synced ? " (synced .xmp sidecar)" : "";
    showToast(`Saved metadata notes & details${xmpNote}`);
  } catch (err) {
    setButtonDisabled(el.detailSaveBtn, false);
    showToast(err.message, true);
  }
}

async function openMediaDetailsFromCard(mediaId, { contextTagId = null } = {}) {
  state.mediaDetails.openOnNextLoad = true;
  if (typeof switchReviewInspectorTab === "function") switchReviewInspectorTab("details");
  await openMediaOnMainStage(mediaId, { filterTagId: contextTagId, autoplay: false });
}
