/* static/js/20_visual_themes.js — 100% Local Strict-CSP Visual Themes Engine, Rainbow Pastel & Swatch Pickers (Feature F-69) */
"use strict";

const VISUAL_THEMES_CATALOG = [
  {
    id: "obsidian_studio",
    name: "Obsidian Studio",
    shortLabel: "Obsidian",
    mode: "Dark",
    colorScheme: "dark",
    themeColorHex: "#111318",
    description: "Signature deep slate-indigo dark studio built for high-contrast video & photo review.",
    dotPrefix: "td-obsidian",
  },
  {
    id: "rainbow_pastel",
    name: "🌈 Rainbow Pastel",
    shortLabel: "Rainbow",
    mode: "Prismatic Candy Overdrive",
    colorScheme: "light",
    themeColorHex: "#ffe6f7",
    description: "Unapologetic holographic candy-prism rainbow explosion: animated 360° rainbow borders, spectrum lasers & 7-hue cards.",
    dotPrefix: "td-pastel",
  },
  {
    id: "rgb_overdrive",
    name: "⚡ RGB Chroma Overdrive",
    shortLabel: "RGB Max",
    mode: "240Hz Cyber-RGB Neon",
    colorScheme: "dark",
    themeColorHex: "#05050c",
    description: "Full-throttle 16.8M-color RGB battlestation: animated neon LED borders, quad-corner ambilight & liquid-rainbow lasers.",
    dotPrefix: "td-rgb",
  },
  {
    id: "golden_twilight",
    name: "Golden Twilight",
    shortLabel: "Twilight",
    mode: "Warm Dark",
    colorScheme: "dark",
    themeColorHex: "#14110e",
    description: "Warm espresso-obsidian surfaces paired with Anansi golden silk highlights.",
    dotPrefix: "td-twilight",
  },
  {
    id: "daylight_atelier",
    name: "Daylight Atelier",
    shortLabel: "Daylight",
    mode: "Light",
    colorScheme: "light",
    themeColorHex: "#f3f5f9",
    description: "Crisp editorial alabaster & royal cobalt light theme for bright daytime workspaces.",
    dotPrefix: "td-daylight",
  },
  {
    id: "emerald_canopy",
    name: "Emerald Canopy",
    shortLabel: "Canopy",
    mode: "Dark",
    colorScheme: "dark",
    themeColorHex: "#0d1412",
    description: "Deep forest-jade surfaces with bioluminescent mint & sky accents.",
    dotPrefix: "td-emerald",
  },
];

function getVisualThemeSpec(themeId) {
  const clean = String(themeId || "").trim().toLowerCase();
  return VISUAL_THEMES_CATALOG.find((t) => t.id === clean) || VISUAL_THEMES_CATALOG[0];
}

function buildThemeSwatchDotsElement(dotPrefix) {
  const wrap = document.createElement("span");
  wrap.className = "theme-swatch-dots";
  wrap.setAttribute("aria-hidden", "true");
  for (let i = 1; i <= 5; i += 1) {
    const dot = document.createElement("span");
    dot.className = `theme-dot ${dotPrefix}-${i}`;
    wrap.append(dot);
  }
  return wrap;
}

function applyVisualThemeToDom(themeId) {
  const spec = getVisualThemeSpec(themeId);
  state.config.visual_theme = spec.id;
  document.documentElement.setAttribute("data-theme", spec.id);

  const metaScheme = document.querySelector('meta[name="color-scheme"]');
  if (metaScheme) metaScheme.setAttribute("content", spec.colorScheme);
  const metaThemeCol = document.querySelector('meta[name="theme-color"]');
  if (metaThemeCol) metaThemeCol.setAttribute("content", spec.themeColorHex);

  if (el.themePopoverBtnLabel) {
    el.themePopoverBtnLabel.textContent = spec.shortLabel;
  }
  if (el.settingsActiveThemeBadge) {
    el.settingsActiveThemeBadge.textContent = `${spec.name} · ${spec.mode}`;
  }
  renderVisualThemePickers();
}

async function selectAndPersistVisualTheme(themeId, { closePopover = false } = {}) {
  const spec = getVisualThemeSpec(themeId);
  const changed = state.config.visual_theme !== spec.id;
  applyVisualThemeToDom(spec.id);
  if (closePopover) {
    closeThemePickerPopover({ restoreFocus: true });
  }
  if (!changed) return;
  try {
    await saveSettings({ visual_theme: spec.id });
    showToast(`Switched theme to ${spec.name}`);
  } catch (err) {
    showToast(err.message, true);
  }
}

function renderVisualThemePickers() {
  const activeId = getVisualThemeSpec(state.config.visual_theme).id;

  // 1. Command-bar compact popover list
  if (el.themePopoverList) {
    el.themePopoverList.replaceChildren();
    VISUAL_THEMES_CATALOG.forEach((spec) => {
      const isActive = spec.id === activeId;
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = `theme-popover-item${isActive ? " is-active" : ""}`;
      btn.setAttribute("role", "radio");
      btn.setAttribute("aria-checked", String(isActive));

      const left = document.createElement("div");
      left.className = "theme-popover-item-left";
      const nm = document.createElement("span");
      nm.className = "theme-popover-name";
      nm.textContent = isActive ? `✓ ${spec.name}` : spec.name;
      const sub = document.createElement("span");
      sub.className = "theme-popover-sub";
      sub.textContent = spec.mode;
      left.append(nm, sub);

      btn.append(left, buildThemeSwatchDotsElement(spec.dotPrefix));
      btn.addEventListener("click", () =>
        selectAndPersistVisualTheme(spec.id, { closePopover: true }),
      );
      el.themePopoverList.append(btn);
    });
  }

  // 2. Config workspace full visual swatch cards
  if (el.settingsThemeSwatchesGrid) {
    el.settingsThemeSwatchesGrid.replaceChildren();
    VISUAL_THEMES_CATALOG.forEach((spec) => {
      const isActive = spec.id === activeId;
      const card = document.createElement("button");
      card.type = "button";
      card.className = `theme-swatch-card${isActive ? " is-active" : ""}`;
      card.setAttribute("role", "radio");
      card.setAttribute("aria-checked", String(isActive));
      card.dataset.themeChoice = spec.id;

      const top = document.createElement("div");
      top.className = "theme-swatch-card-top";
      const title = document.createElement("span");
      title.className = "theme-swatch-title";
      title.textContent = spec.name;
      const modeBadge = document.createElement("span");
      modeBadge.className = `rename-status-pill${isActive ? " is-synced" : ""}`;
      modeBadge.textContent = isActive ? "✓ Active" : spec.mode;
      top.append(title, modeBadge);

      const desc = document.createElement("div");
      desc.className = "theme-swatch-desc";
      desc.textContent = spec.description;

      const foot = document.createElement("div");
      foot.className = "theme-swatch-card-foot";
      const modeSub = document.createElement("span");
      modeSub.className = "media-path";
      modeSub.textContent = spec.mode;
      foot.append(buildThemeSwatchDotsElement(spec.dotPrefix), modeSub);

      card.append(top, desc, foot);
      card.addEventListener("click", () => selectAndPersistVisualTheme(spec.id));
      el.settingsThemeSwatchesGrid.append(card);
    });
  }
}

function closeThemePickerPopover({ restoreFocus = false } = {}) {
  if (!el.themePickerPopover || el.themePickerPopover.hidden) return;
  el.themePickerPopover.hidden = true;
  if (el.themePopoverBtn) {
    el.themePopoverBtn.setAttribute("aria-expanded", "false");
    if (restoreFocus) el.themePopoverBtn.focus();
  }
}

function toggleThemePickerPopover() {
  if (!el.themePickerPopover) return;
  const willOpen = el.themePickerPopover.hidden;
  if (typeof closeAllStudioCommandPopovers === "function") {
    closeAllStudioCommandPopovers();
  }
  if (willOpen) {
    renderVisualThemePickers();
    el.themePickerPopover.hidden = false;
    el.themePopoverBtn?.setAttribute("aria-expanded", "true");
  }
}
