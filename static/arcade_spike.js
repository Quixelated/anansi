/* static/arcade_spike.js — Playable Concept Sandbox for Feature Spike F-70 (100% Local, Zero Production Mutations, Strict CSP) */
"use strict";

(() => {
  const el = {};
  [
    "asReturnWeaverLink", "asModeZenBtn", "asModeBlitzBtn", "asSoundToggleBtn",
    "asThemeSelect", "asResetSessionBtn", "asRankTitle", "asXpLabel", "asXpFillRect",
    "asComboMultiplier", "asStreakCountBadge", "asClipsCuratedBadge", "asStreakFillRect",
    "asTempoEyebrow", "asTimerLabel", "asPauseSafeBadge", "asTimerFillRect",
    "asClipBadge", "asClipFilename", "asBountyBadge", "asLuckySpinBtn", "asDeferClipBtn",
    "asBossBarWrap", "asBossFogPct", "asBossFogFillRect", "asBossPinNoteBtn", "asBossCaptureCoverBtn",
    "asStageSvg", "asSceneArtworkGroup", "asCelebrationLayer",
    "asPlayPauseBtn", "asTimecodeLabel", "asScrubSvg", "asScrubFillRect", "asScrubHeadCircle",
    "asCompleteClipBtn", "asFeedbackBanner", "asAppliedCountBadge", "asDepthGuardHint",
    "asTagButtonsList", "asRerollQuestsBtn", "asQuestsList",
    "asBingoLinesBadge", "asNewBingoBtn", "asBingoGrid", "asConstellationLinesSvg",
    "asStarredSummaryText", "asMechanicsMatrixGrid",
  ].forEach((id) => {
    el[id] = document.getElementById(id);
  });

  const SVG_NS = "http://www.w3.org/2000/svg";

  const SAMPLE_CLIPS = [
    { id: 1, name: "01_Neon_Festival_Brass_Parade.mp4", durSec: 42, boss: false, scene: 0, sub: "Short Clip · 1080p · Street Brass & Lanterns" },
    { id: 2, name: "02_Highland_Waterfall_Archive_14m.mkv", durSec: 860, boss: true, scene: 1, sub: "🐉 BOSS CLIP (14m 20s) · Uncurated Multi-Scene Footage" },
    { id: 3, name: "03_Golden_Hour_Skate_Plaza.mp4", durSec: 36, boss: false, scene: 2, sub: "Short Clip · 4K 60fps · Sunset Action" },
    { id: 4, name: "04_Botanical_Glasshouse_Macro.mov", durSec: 54, boss: false, scene: 1, sub: "Medium Clip · Rainforest Orchids & Mist" },
    { id: 5, name: "05_Full_Concert_Backstage_Reel_18m.mp4", durSec: 1100, boss: true, scene: 0, sub: "🐉 BOSS CLIP (18m 20s) · Multi-Chapter Concert Reel" },
    { id: 6, name: "06_Coastal_Lighthouse_Storm_Drone.mp4", durSec: 48, boss: false, scene: 2, sub: "Short Clip · Aerial Waves & Cliffs" },
  ];

  const DEFAULT_TAGS = [
    "Festival", "Waterfall", "Golden Hour", "Music", "Aerial Drone",
    "Architecture", "Nature", "Night Lights", "Slow Motion",
  ];

  const FOLKLORE_RANKS = [
    { minXp: 0, title: "🕷 Apprentice Spinner" },
    { minXp: 120, title: "🕸 Thread Scout" },
    { minXp: 280, title: "✨ Pattern Keeper" },
    { minXp: 500, title: "👑 Master Weaver" },
    { minXp: 800, title: "🌌 Keeper of the Sky-Stories" },
  ];

  const MECHANICS_DOSSIER = [
    {
      id: "M-01",
      title: "M-01 · Silk-Streak Rhythm Combos",
      pts: "4 pts · 0.5 Turn",
      scores: "Fun 9 · Quality 9 · Friction 10",
      body: "Consecutive curated clips build a 1×→5× golden silk multiplier with tactile feedback.",
      guard: "Guardrail: Requires 2+ tags (or child tag) to build streak; timeline scrubbing freezes decay.",
    },
    {
      id: "M-02",
      title: "M-02 · Session Curation Quests",
      pts: "5 pts · 0.5 Turn",
      scores: "Fun 9 · Quality 10 · Friction 9",
      body: "3 bite-sized session bounties generated locally from real SQLite catalog gaps.",
      guard: "Guardrail: Rewards multi-tag specificity, Boss clips, and cover captures rather than raw speed.",
    },
    {
      id: "M-03",
      title: "M-03 · Zen Loom vs. 60s Blitz",
      pts: "5 pts · 0.5 Turn",
      scores: "Fun 9 · Quality 8 · Friction 9",
      body: "Switch between timer-free Zen mandala flow and 60-second short-clip triage bursts.",
      guard: "Guardrail: Pause-Safe timer freezes while scrubbing; ⏭ Defer skips hard clips penalty-free.",
    },
    {
      id: "M-04",
      title: "M-04 · 3×3 Tag Constellation Bingo",
      pts: "5 pts · 0.5 Turn",
      scores: "Fun 9 · Quality 8 · Friction 8",
      body: "Pure-SVG 3×3 star map of 8 taxonomy tags + center wildcard; weaves golden lines on matches.",
      guard: "Guardrail: Counts tags across distinct files; 1-click New Card avoids forcing unnatural tags.",
    },
    {
      id: "M-05",
      title: "M-05 · Boss-Clip Deep-Tagger (>10m)",
      pts: "6 pts · 0.5–1 Turn",
      scores: "Fun 10 · Quality 10 · Friction 8",
      body: "Frames dreaded >10m uncurated videos as Boss Encounters with a depletable Uncurated Fog bar.",
      guard: "Guardrail: Depleted by rich archival work (tags, pinned chapter timestamps, custom cover).",
    },
    {
      id: "M-06",
      title: "M-06 · Anansi Folklore Ranks & Badges",
      pts: "4 pts · 0.5 Turn",
      scores: "Fun 8 · Quality 9 · Friction 10",
      body: "100% local progression from Apprentice Spinner to Keeper of the Sky-Stories via user_history.",
      guard: "Guardrail: Net verified actions (tags added minus removed); zero popups when HUD is off.",
    },
    {
      id: "M-07",
      title: "M-07 · Pure-SVG Bursts & Kora Chimes",
      pts: "3 pts · <0.5 Turn",
      scores: "Fun 9 · Quality 9 · Friction 10",
      body: "Crisp <180ms pure-SVG radial silk bursts + synthesized WebAudio pentatonic kora plucks.",
      guard: "Guardrail: Zero external audio files, 1-click mute, respects OS prefers-reduced-motion.",
    },
    {
      id: "M-08",
      title: "M-08 · 🎲 Lucky Spin Blind-Spot Dealer",
      pts: "3 pts · <0.5 Turn",
      scores: "Fun 8 · Quality 9 · Friction 10",
      body: "Deals a random untouched clip from your oldest uncurated folder with a 2× Silk XP Bounty.",
      guard: "Guardrail: Uses existing SQLite untagged index and saves a ← Back checkpoint automatically.",
    },
  ];

  const BINGO_WIN_LINES = [
    [[0, 1, 2], [15, 30, 285, 30]],
    [[3, 4, 5], [15, 90, 285, 90]],
    [[6, 7, 8], [15, 150, 285, 150]],
    [[0, 3, 6], [50, 15, 50, 165]],
    [[1, 4, 7], [150, 15, 150, 165]],
    [[2, 5, 8], [250, 15, 250, 165]],
    [[0, 4, 8], [25, 20, 275, 160]],
    [[2, 4, 6], [275, 20, 25, 160]],
  ];

  const st = {
    mode: "zen", // "zen" | "blitz"
    soundOn: true,
    audioCtx: null,
    tagsPool: [...DEFAULT_TAGS],
    clipIdx: 0,
    playing: true,
    playheadSec: 8,
    luckyBounty: false,
    appliedTags: new Set(),
    bossNotePinned: false,
    bossCoverCaptured: false,
    xp: 0,
    streak: 0,
    combo: 1,
    curatedCount: 0,
    blitzRemainingSec: 60,
    quests: [],
    questSetIdx: 0,
    bingoTags: [],
    bingoLit: new Set([4]), // Center Free Star
    completedBingoLines: 0,
    starredMechanics: new Set(JSON.parse(localStorage.getItem("anansi_f70_starred") || '["M-01","M-02","M-05"]')),
  };

  function svgEl(tag, attrs = {}) {
    const node = document.createElementNS(SVG_NS, tag);
    Object.entries(attrs).forEach(([k, v]) => node.setAttribute(k, String(v)));
    return node;
  }

  function playPentatonicChime(stepOffset = 0, isChord = false) {
    if (!st.soundOn) return;
    const AudioCtor = window.AudioContext || window.webkitAudioContext;
    if (!AudioCtor) return;
    try {
      if (!st.audioCtx) st.audioCtx = new AudioCtor();
      if (st.audioCtx.state === "suspended") st.audioCtx.resume();
      const scale = [523.25, 587.33, 659.25, 783.99, 880.0, 1046.5, 1174.66];
      const freqs = isChord
        ? [scale[0], scale[2], scale[4], scale[5]]
        : [scale[Math.max(0, Math.min(scale.length - 1, stepOffset))]];
      const now = st.audioCtx.currentTime;
      freqs.forEach((f, idx) => {
        const osc = st.audioCtx.createOscillator();
        const gain = st.audioCtx.createGain();
        osc.type = "triangle";
        osc.frequency.setValueAtTime(f, now + idx * 0.045);
        gain.gain.setValueAtTime(0.001, now + idx * 0.045);
        gain.gain.exponentialRampToValueAtTime(0.09, now + idx * 0.045 + 0.015);
        gain.gain.exponentialRampToValueAtTime(0.0008, now + idx * 0.045 + 0.26);
        osc.connect(gain);
        gain.connect(st.audioCtx.destination);
        osc.start(now + idx * 0.045);
        osc.stop(now + idx * 0.045 + 0.28);
      });
    } catch {
      // Audio blocked or unsupported
    }
  }

  function triggerSvgSilkBurst(cx = 320, cy = 160) {
    if (!el.asCelebrationLayer) return;
    el.asCelebrationLayer.replaceChildren();
    const ring = svgEl("circle", { cx, cy, r: 28, class: "as-burst-ring" });
    el.asCelebrationLayer.append(ring);
    for (let i = 0; i < 10; i += 1) {
      const ang = (Math.PI * 2 * i) / 10;
      const x1 = Math.round(cx + Math.cos(ang) * 16);
      const y1 = Math.round(cy + Math.sin(ang) * 16);
      const x2 = Math.round(cx + Math.cos(ang) * 58);
      const y2 = Math.round(cy + Math.sin(ang) * 58);
      el.asCelebrationLayer.append(svgEl("line", { x1, y1, x2, y2, class: "as-burst-ray" }));
    }
    setTimeout(() => {
      if (el.asCelebrationLayer) el.asCelebrationLayer.replaceChildren();
    }, 320);
  }

  function currentClip() {
    return SAMPLE_CLIPS[st.clipIdx % SAMPLE_CLIPS.length];
  }

  function computeBossFogRemaining() {
    const clip = currentClip();
    if (!clip.boss) return 0;
    let fog = 100;
    fog -= Math.min(50, st.appliedTags.size * 25);
    if (st.bossNotePinned) fog -= 25;
    if (st.bossCoverCaptured) fog -= 25;
    return Math.max(0, fog);
  }

  function buildQuestSet() {
    const sets = [
      [
        { id: "q1", label: "Untangle 3 Clips with 2+ Tags Each", target: 3, progress: 0, rewardXp: 75, kind: "multi_tag_clips" },
        { id: "q2", label: "Defeat 1 Long-Form Boss Clip (0% Fog)", target: 1, progress: 0, rewardXp: 110, kind: "boss_clear" },
        { id: "q3", label: "Weave 1 Constellation Line in 3×3 Bingo", target: 1, progress: 0, rewardXp: 90, kind: "bingo_line" },
      ],
      [
        { id: "q4", label: "Reach a 3× Silk-Streak Resonance", target: 3, progress: 0, rewardXp: 85, kind: "streak_reach" },
        { id: "q5", label: "Curate a 🎲 Lucky Spin Bounty Clip", target: 1, progress: 0, rewardXp: 70, kind: "lucky_clip" },
        { id: "q6", label: "Apply 6 Total Tags Across Session", target: 6, progress: 0, rewardXp: 65, kind: "total_tags" },
      ],
    ];
    st.quests = sets[st.questSetIdx % sets.length].map((q) => ({ ...q, done: false }));
    st.questSetIdx += 1;
    renderQuests();
  }

  function buildBingoBoard() {
    const pool = [...st.tagsPool];
    const picked = pool.slice(0, 8);
    while (picked.length < 8) picked.push(`Tag ${picked.length + 1}`);
    st.bingoTags = [
      picked[0], picked[1], picked[2],
      picked[3], "★ FREE LOOM", picked[4],
      picked[5], picked[6], picked[7],
    ];
    st.bingoLit = new Set([4]);
    st.completedBingoLines = 0;
    renderBingoBoard();
  }

  function renderStageScene() {
    const clip = currentClip();
    el.asClipBadge.textContent = clip.boss
      ? `🐉 BOSS CLIP ${st.clipIdx + 1} / ${SAMPLE_CLIPS.length}`
      : `🎬 CLIP ${st.clipIdx + 1} / ${SAMPLE_CLIPS.length}`;
    el.asClipFilename.textContent = clip.name;
    el.asBountyBadge.hidden = !st.luckyBounty;
    el.asBossBarWrap.hidden = !clip.boss;

    if (clip.boss) {
      const fog = computeBossFogRemaining();
      el.asBossFogPct.textContent = `${fog}% Fog`;
      el.asBossFogFillRect.setAttribute("width", String(Math.round((fog / 100) * 300)));
    }

    el.asSceneArtworkGroup.replaceChildren();
    const skyCls = `as-scene-sky-${(clip.scene % 3) + 1}`;
    el.asSceneArtworkGroup.append(svgEl("rect", { x: 16, y: 16, width: 608, height: 288, rx: 10, class: skyCls }));

    // Decorative pure-SVG geometric motion shapes driven by playheadSec
    const phase = (st.playheadSec % 20) / 20;
    const orbX = Math.round(110 + phase * 420);
    el.asSceneArtworkGroup.append(
      svgEl("circle", { cx: orbX, cy: 112, r: 42, class: clip.boss ? "as-scene-rose" : "as-scene-gold" }),
      svgEl("circle", { cx: 640 - orbX, cy: 175, r: 56, class: "as-scene-accent" }),
      svgEl("rect", { x: 52, y: 222, width: 536, height: 3, rx: 1.5, class: "as-scene-mint" }),
    );

    const titleNode = svgEl("text", { x: 42, y: 256, class: "as-scene-caption" });
    titleNode.textContent = clip.name;
    const subNode = svgEl("text", { x: 42, y: 278, class: "as-scene-sub" });
    subNode.textContent = `${clip.sub} · ${st.playing ? "▶ Playing" : "⏸ Paused / Scrubbing (Timer Frozen)"}`;
    el.asSceneArtworkGroup.append(titleNode, subNode);

    syncScrubberSvg();
  }

  function formatSec(s) {
    const tot = Math.max(0, Math.floor(s));
    const m = Math.floor(tot / 60);
    const rem = tot % 60;
    return `${m}:${String(rem).padStart(2, "0")}`;
  }

  function syncScrubberSvg() {
    const clip = currentClip();
    const ratio = Math.max(0, Math.min(1, st.playheadSec / Math.max(1, clip.durSec)));
    const x = Math.round(ratio * 400);
    el.asScrubFillRect.setAttribute("width", String(x));
    el.asScrubHeadCircle.setAttribute("cx", String(x));
    el.asTimecodeLabel.textContent = `${formatSec(st.playheadSec)} / ${formatSec(clip.durSec)}`;
    el.asPlayPauseBtn.textContent = st.playing ? "⏸ Pause / Scrub (Space)" : "▶ Resume (Space)";
  }

  function renderTagLoom() {
    el.asTagButtonsList.replaceChildren();
    el.asAppliedCountBadge.textContent = String(st.appliedTags.size);
    const tags9 = st.tagsPool.slice(0, 9);
    tags9.forEach((tagName, idx) => {
      const applied = st.appliedTags.has(tagName);
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = `as-tag-btn${applied ? " is-applied" : ""}`;
      const left = document.createElement("span");
      left.textContent = `${applied ? "✓ " : "🏷 "}${tagName}`;
      const kbd = document.createElement("kbd");
      kbd.textContent = String(idx + 1);
      btn.append(left, kbd);
      btn.addEventListener("click", () => toggleClipTag(tagName, idx));
      el.asTagButtonsList.append(btn);
    });
  }

  function toggleClipTag(tagName, slotIdx = 0) {
    if (st.appliedTags.has(tagName)) {
      st.appliedTags.delete(tagName);
    } else {
      st.appliedTags.add(tagName);
      triggerSvgSilkBurst(180 + (slotIdx % 5) * 75, 145);
      playPentatonicChime(Math.min(6, st.appliedTags.size + st.combo - 1));

      // Light matching 3x3 Bingo star immediately!
      st.bingoTags.forEach((bTag, bIdx) => {
        if (bTag.toLowerCase() === tagName.toLowerCase()) {
          st.bingoLit.add(bIdx);
        }
      });
      advanceQuestProgress("total_tags", 1);
    }
    renderTagLoom();
    renderStageScene();
    evaluateBingoLines();
    renderBingoBoard();
  }

  function evaluateBingoLines() {
    let lines = 0;
    BINGO_WIN_LINES.forEach(([cells]) => {
      if (cells.every((c) => st.bingoLit.has(c))) lines += 1;
    });
    if (lines > st.completedBingoLines) {
      const delta = lines - st.completedBingoLines;
      st.completedBingoLines = lines;
      st.xp += delta * 60;
      playPentatonicChime(0, true);
      advanceQuestProgress("bingo_line", delta);
      setFeedback(`✦ Constellation Woven! +${delta * 60} Silk XP bonus!`, true);
      renderHud();
    }
  }

  function renderBingoBoard() {
    el.asBingoGrid.replaceChildren();
    el.asConstellationLinesSvg.replaceChildren();
    el.asBingoLinesBadge.textContent = `${st.completedBingoLines} ${st.completedBingoLines === 1 ? "line" : "lines"}`;

    st.bingoTags.forEach((tName, idx) => {
      const cell = document.createElement("div");
      const lit = st.bingoLit.has(idx);
      cell.className = `as-bingo-cell${lit ? " is-lit" : ""}`;
      const star = document.createElement("span");
      star.textContent = lit ? "✦" : "✧";
      const lbl = document.createElement("span");
      lbl.textContent = tName;
      cell.append(star, lbl);
      el.asBingoGrid.append(cell);
    });

    BINGO_WIN_LINES.forEach(([cells, coords]) => {
      if (cells.every((c) => st.bingoLit.has(c))) {
        const [x1, y1, x2, y2] = coords;
        el.asConstellationLinesSvg.append(svgEl("line", { x1, y1, x2, y2, class: "as-bingo-line" }));
      }
    });
  }

  function advanceQuestProgress(kind, amount) {
    let changed = false;
    st.quests.forEach((q) => {
      if (q.done || q.kind !== kind) return;
      q.progress = Math.min(q.target, q.progress + amount);
      if (q.progress >= q.target) {
        q.done = true;
        st.xp += q.rewardXp;
        playPentatonicChime(0, true);
        setFeedback(`🏆 Quest Complete: “${q.label}” (+${q.rewardXp} Silk XP)!`, true);
      }
      changed = true;
    });
    if (changed) {
      renderQuests();
      renderHud();
    }
  }

  function renderQuests() {
    el.asQuestsList.replaceChildren();
    st.quests.forEach((q) => {
      const row = document.createElement("div");
      row.className = `as-quest-row${q.done ? " is-done" : ""}`;
      const top = document.createElement("div");
      top.className = "as-quest-top";
      const title = document.createElement("span");
      title.textContent = `${q.done ? "✓ " : "🎯 "}${q.label}`;
      const badge = document.createElement("span");
      badge.className = `rename-status-pill${q.done ? " is-synced" : ""}`;
      badge.textContent = q.done ? `+${q.rewardXp} XP` : `${q.progress}/${q.target}`;
      top.append(title, badge);
      row.append(top);
      el.asQuestsList.append(row);
    });
  }

  function renderHud() {
    let currentRank = FOLKLORE_RANKS[0];
    let nextRank = FOLKLORE_RANKS[1];
    for (let i = 0; i < FOLKLORE_RANKS.length; i += 1) {
      if (st.xp >= FOLKLORE_RANKS[i].minXp) {
        currentRank = FOLKLORE_RANKS[i];
        nextRank = FOLKLORE_RANKS[i + 1] || null;
      }
    }
    el.asRankTitle.textContent = currentRank.title;
    el.asXpLabel.textContent = `${st.xp.toLocaleString()} Silk XP`;
    const xpPct = nextRank
      ? Math.min(1, (st.xp - currentRank.minXp) / Math.max(1, nextRank.minXp - currentRank.minXp))
      : 1;
    el.asXpFillRect.setAttribute("width", String(Math.max(8, Math.round(xpPct * 200))));

    el.asComboMultiplier.textContent = `${st.combo}× Flow`;
    el.asStreakCountBadge.textContent = `${st.streak} clip streak`;
    el.asClipsCuratedBadge.textContent = `${st.curatedCount} curated`;
    el.asStreakFillRect.setAttribute("width", String(Math.min(200, st.streak * 40)));

    if (st.mode === "zen") {
      el.asTempoEyebrow.textContent = "ZEN LOOM BREATHING FLOW (M-03)";
      el.asTimerLabel.textContent = "Timer-Free Zen Flow";
      el.asPauseSafeBadge.textContent = "🌿 Zero Pressure";
      el.asTimerFillRect.setAttribute("width", "200");
    } else {
      el.asTempoEyebrow.textContent = "⚡ 60S BLITZ TRIAGE SPRINT (M-03)";
      el.asTimerLabel.textContent = `${Math.ceil(st.blitzRemainingSec)}s remaining`;
      el.asPauseSafeBadge.textContent = st.playing ? "⏱ Running" : "⏸ PAUSE-SAFE FROZEN";
      el.asTimerFillRect.setAttribute("width", String(Math.round((st.blitzRemainingSec / 60) * 200)));
    }
  }

  function setFeedback(msg, celebrate = false) {
    el.asFeedbackBanner.textContent = msg;
    el.asFeedbackBanner.classList.toggle("is-celebrate", celebrate);
  }

  function completeCurrentClipAndAdvance() {
    const clip = currentClip();
    if (st.appliedTags.size === 0) {
      setFeedback("🛡 Guardrail: Apply at least 1 tag (2+ for Silk-Streak bonus), or click ⏭ Defer to skip without guessing!", false);
      return;
    }

    const meetsDepth = st.appliedTags.size >= 2 || (clip.boss && computeBossFogRemaining() === 0);
    if (meetsDepth) {
      st.streak += 1;
      st.combo = Math.min(5, 1 + Math.floor(st.streak / 2));
      advanceQuestProgress("multi_tag_clips", 1);
      if (st.combo >= 3) advanceQuestProgress("streak_reach", 3);
    } else {
      // Single-tag curation still saves cleanly without punishment, just resets high multiplier
      st.streak = 1;
      st.combo = 1;
    }

    let earned = (15 + st.appliedTags.size * 10) * st.combo;
    if (st.luckyBounty) {
      earned *= 2;
      advanceQuestProgress("lucky_clip", 1);
    }
    if (clip.boss && computeBossFogRemaining() === 0) {
      earned += 90;
      advanceQuestProgress("boss_clear", 1);
    }

    st.xp += earned;
    st.curatedCount += 1;
    triggerSvgSilkBurst(320, 160);
    playPentatonicChime(Math.min(6, st.combo + 1), meetsDepth && st.combo >= 3);

    setFeedback(
      `✓ Curated “${clip.name}” (+${earned} Silk XP · ${st.combo}× Flow${meetsDepth ? " · Depth Bonus!" : " — tip: add 2+ tags to grow streak!"})`,
      true,
    );

    // Deal next clip
    st.clipIdx = (st.clipIdx + 1) % SAMPLE_CLIPS.length;
    st.appliedTags.clear();
    st.bossNotePinned = false;
    st.bossCoverCaptured = false;
    st.luckyBounty = false;
    st.playheadSec = 4;
    st.playing = true;
    renderTagLoom();
    renderStageScene();
    renderHud();
  }

  function deferClipPenaltyFree() {
    const clip = currentClip();
    st.clipIdx = (st.clipIdx + 1) % SAMPLE_CLIPS.length;
    st.appliedTags.clear();
    st.bossNotePinned = false;
    st.bossCoverCaptured = false;
    st.luckyBounty = false;
    st.playheadSec = 4;
    setFeedback(`⏭ Deferred “${clip.name}” to Deep Watch — your ${st.streak}-clip Silk-Streak is 100% preserved!`, false);
    renderTagLoom();
    renderStageScene();
    renderHud();
  }

  function dealLuckySpinClip() {
    st.clipIdx = (st.clipIdx + 2) % SAMPLE_CLIPS.length;
    st.appliedTags.clear();
    st.bossNotePinned = false;
    st.bossCoverCaptured = false;
    st.luckyBounty = true;
    st.playheadSec = 6;
    playPentatonicChime(4);
    setFeedback("🎲 Lucky Spin! Dealt an untouched blind-spot clip with a 2× Silk XP Bounty!", true);
    renderTagLoom();
    renderStageScene();
    renderHud();
  }

  function renderMechanicsMatrix() {
    el.asMechanicsMatrixGrid.replaceChildren();
    el.asStarredSummaryText.textContent = `${st.starredMechanics.size} of ${MECHANICS_DOSSIER.length} mechanics starred`;

    MECHANICS_DOSSIER.forEach((m) => {
      const starred = st.starredMechanics.has(m.id);
      const card = document.createElement("article");
      card.className = `as-mech-card${starred ? " is-starred" : ""}`;

      const top = document.createElement("div");
      top.className = "as-mech-top";
      const title = document.createElement("div");
      title.className = "as-mech-title";
      title.textContent = m.title;

      const starBtn = document.createElement("button");
      starBtn.type = "button";
      starBtn.className = "mini-button";
      starBtn.textContent = starred ? "★ Starred" : "☆ Star";
      starBtn.addEventListener("click", () => {
        if (st.starredMechanics.has(m.id)) st.starredMechanics.delete(m.id);
        else st.starredMechanics.add(m.id);
        try {
          localStorage.setItem("anansi_f70_starred", JSON.stringify([...st.starredMechanics]));
        } catch {}
        renderMechanicsMatrix();
      });
      top.append(title, starBtn);

      const body = document.createElement("div");
      body.className = "as-mech-body";
      body.textContent = m.body;

      const guard = document.createElement("div");
      guard.className = "as-mech-guard";
      guard.textContent = m.guard;

      const foot = document.createElement("div");
      foot.className = "as-mech-foot";
      const scPill = document.createElement("span");
      scPill.className = "dup-reason-pill";
      scPill.textContent = m.scores;
      const ptPill = document.createElement("span");
      ptPill.className = "rename-status-pill is-synced";
      ptPill.textContent = m.pts;
      foot.append(scPill, ptPill);

      card.append(top, body, guard, foot);
      el.asMechanicsMatrixGrid.append(card);
    });
  }

  function setTempoMode(nextMode) {
    st.mode = nextMode === "blitz" ? "blitz" : "zen";
    if (st.mode === "blitz") st.blitzRemainingSec = 60;
    el.asModeZenBtn.classList.toggle("is-active", st.mode === "zen");
    el.asModeZenBtn.setAttribute("aria-pressed", String(st.mode === "zen"));
    el.asModeBlitzBtn.classList.toggle("is-active", st.mode === "blitz");
    el.asModeBlitzBtn.setAttribute("aria-pressed", String(st.mode === "blitz"));
    renderHud();
  }

  async function initSandbox() {
    try {
      const cfgResp = await fetch("/api/config");
      if (cfgResp.ok) {
        const cfg = await cfgResp.json();
        if (cfg.visual_theme) {
          document.documentElement.setAttribute("data-theme", cfg.visual_theme);
          el.asThemeSelect.value = cfg.visual_theme;
        }
      }
      const tagsResp = await fetch("/api/tags");
      if (tagsResp.ok) {
        const tData = await tagsResp.json();
        if (Array.isArray(tData.tags) && tData.tags.length >= 4) {
          const names = tData.tags.map((t) => t.name);
          DEFAULT_TAGS.forEach((d) => {
            if (!names.includes(d)) names.push(d);
          });
          st.tagsPool = names.slice(0, 12);
        }
      }
    } catch {
      // Offline / standalone fallback
    }

    buildQuestSet();
    buildBingoBoard();
    renderTagLoom();
    renderStageScene();
    renderHud();
    renderMechanicsMatrix();
  }

  // Event Listeners
  el.asModeZenBtn.addEventListener("click", () => setTempoMode("zen"));
  el.asModeBlitzBtn.addEventListener("click", () => setTempoMode("blitz"));
  el.asSoundToggleBtn.addEventListener("click", () => {
    st.soundOn = !st.soundOn;
    el.asSoundToggleBtn.classList.toggle("active", st.soundOn);
    el.asSoundToggleBtn.setAttribute("aria-pressed", String(st.soundOn));
    el.asSoundToggleBtn.textContent = st.soundOn ? "🔊 Chimes On" : "🔇 Muted";
    if (st.soundOn) playPentatonicChime(2);
  });
  el.asThemeSelect.addEventListener("change", () => {
    document.documentElement.setAttribute("data-theme", el.asThemeSelect.value);
  });
  el.asResetSessionBtn.addEventListener("click", () => {
    st.xp = 0;
    st.streak = 0;
    st.combo = 1;
    st.curatedCount = 0;
    st.appliedTags.clear();
    st.blitzRemainingSec = 60;
    buildQuestSet();
    buildBingoBoard();
    renderTagLoom();
    renderStageScene();
    renderHud();
    setFeedback("↺ Sandbox session reset — press 1–9 to weave tags!");
  });

  el.asPlayPauseBtn.addEventListener("click", () => {
    st.playing = !st.playing;
    renderStageScene();
    renderHud();
  });
  el.asScrubSvg.addEventListener("click", (ev) => {
    const rect = el.asScrubSvg.getBoundingClientRect();
    if (rect.width <= 0) return;
    const ratio = Math.max(0, Math.min(1, (ev.clientX - rect.left) / rect.width));
    st.playheadSec = Math.round(ratio * currentClip().durSec);
    st.playing = false; // Scrubbing activates Pause-Safe Timer Freeze!
    renderStageScene();
    renderHud();
  });
  el.asCompleteClipBtn.addEventListener("click", completeCurrentClipAndAdvance);
  el.asDeferClipBtn.addEventListener("click", deferClipPenaltyFree);
  el.asLuckySpinBtn.addEventListener("click", dealLuckySpinClip);
  el.asRerollQuestsBtn.addEventListener("click", buildQuestSet);
  el.asNewBingoBtn.addEventListener("click", buildBingoBoard);

  el.asBossPinNoteBtn.addEventListener("click", () => {
    if (!currentClip().boss || st.bossNotePinned) return;
    st.bossNotePinned = true;
    st.xp += 25;
    triggerSvgSilkBurst(240, 120);
    playPentatonicChime(3);
    setFeedback(`💬 Pinned timestamp chapter @ ${formatSec(st.playheadSec)} (−25% Boss Fog, +25 XP)!`, true);
    renderStageScene();
    renderHud();
  });
  el.asBossCaptureCoverBtn.addEventListener("click", () => {
    if (!currentClip().boss || st.bossCoverCaptured) return;
    st.bossCoverCaptured = true;
    st.xp += 25;
    triggerSvgSilkBurst(410, 120);
    playPentatonicChime(5);
    setFeedback("📸 Captured custom Boss storyboard cover (−25% Boss Fog, +25 XP)!", true);
    renderStageScene();
    renderHud();
  });

  document.addEventListener("keydown", (ev) => {
    if (ev.target && ["INPUT", "SELECT", "TEXTAREA"].includes(ev.target.tagName)) return;
    if (ev.key >= "1" && ev.key <= "9") {
      const idx = Number(ev.key) - 1;
      const tName = st.tagsPool[idx];
      if (tName) {
        ev.preventDefault();
        toggleClipTag(tName, idx);
      }
    } else if (ev.key === " ") {
      ev.preventDefault();
      st.playing = !st.playing;
      renderStageScene();
      renderHud();
    } else if (ev.key === "Enter" || ev.key === "ArrowRight") {
      ev.preventDefault();
      completeCurrentClipAndAdvance();
    } else if (ev.key.toLowerCase() === "d") {
      ev.preventDefault();
      deferClipPenaltyFree();
    } else if (ev.key.toLowerCase() === "l") {
      ev.preventDefault();
      dealLuckySpinClip();
    }
  });

  // Simulation heartbeat (0.5s tick)
  setInterval(() => {
    if (st.playing) {
      const clip = currentClip();
      st.playheadSec = (st.playheadSec + 1) % Math.max(2, clip.durSec);
      renderStageScene();
      if (st.mode === "blitz") {
        st.blitzRemainingSec = Math.max(0, st.blitzRemainingSec - 0.5);
        if (st.blitzRemainingSec === 0) {
          setFeedback("⚡ 60s Blitz Complete! Great sprint — click ↺ Reset or switch to 🌿 Zen Loom anytime.", true);
          st.mode = "zen";
          setTempoMode("zen");
        } else {
          renderHud();
        }
      }
    }
  }, 500);

  initSandbox();
})();
