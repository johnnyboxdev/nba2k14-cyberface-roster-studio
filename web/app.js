// NBA 2K14 Cyberface & Roster Studio v2.0 — Frontend Logic

const state = {
  config: null,
  scan: null,
  frontPhotoDataUrl: null,
  frontImgObj: null,
  sidePhotoDataUrl: null,
  baseGhostImgObj: null,
  ratings: {},
  tendencies: {},
  signatureSkills: [3, 6, 7, 21, 37],
  gear: {},
  dunkPackages: [4, 12, 16, 13, 35, 25, 3, 23, 42, 36, 24, 34, 39, 47, 41],
  dunksEditedManually: false,
  selectedDnaPlayer: null,
  animShooting: { pid: null, label: "Default (Kobe Bryant)" },
  animMoves: { pid: null, label: "Default (Kobe Bryant)" },
  animDunks: { pid: null, label: "Default (Kobe Bryant)" },
  animHotZones: { pid: null, label: "Default (Kobe Bryant)" },
  // Team Studio state
  teamDetails: null,
  pendingAddPids: [],
  pendingRemovePids: [],
  teamLogoDataUrl: null,
  teamLogoImgObj: null,
  jerseyView: "home", // 'home' | 'away'
  jerseys: {
    home: { base: "#f8fafc", accent: "#1c3e56", trim: "#fcb654", text: "#1c3e56", pattern: "side_panels", wordmark: "MANILA", number: "23", logoPlace: "chest_center" },
    away: { base: "#1c3e56", accent: "#fcb654", trim: "#f8fafc", text: "#fcb654", pattern: "side_panels", wordmark: "MANILA", number: "23", logoPlace: "chest_center" },
  },
  // Canvas drag state
  dragging: false,
  dragStartX: 0,
  dragStartY: 0,
  dragOrigOffX: 0,
  dragOrigOffY: 0,
  // Workspace & Jukebox Studio state
  activePage: "roster",
  jukebox: null,
  jukeboxSlotFilter: "all",
  jukeboxVaultFilter: "all",
  jukeboxPendingFile: null,
  // Hairstyle Studio state
  hairColor: "#1f1c1a",
  hairCategory: "all",
  baseHasHair3d: false,
  baseHairCount: 0,
  // Optional 3D Blender (.OBJ) Head Sculpting state
  mesh3d: {
    baseModels: [],
    hiheadObj: null,
    hiheadName: "",
    hiheadInfo: null,
    lowheadObj: null,
    lowheadName: "",
    lowheadInfo: null,
  },
};

const $ = (id) => document.getElementById(id);

function showToast(msg) {
  const el = $("toast");
  el.textContent = msg;
  el.classList.add("show");
  clearTimeout(showToast._t);
  showToast._t = setTimeout(() => el.classList.remove("show"), 3200);
}

function switchTab(tabName) {
  document.querySelectorAll(".tab-btn").forEach((b) => {
    b.classList.toggle("active", b.dataset.tab === tabName);
  });
  document.querySelectorAll(".tab-panel").forEach((p) => {
    p.classList.toggle("active", p.id === `tab-${tabName}`);
  });
  if (tabName === "import") {
    refreshImportSummary();
  }
  if (tabName === "team") {
    drawJerseyCanvas();
  }
}

document.querySelectorAll(".tab-btn").forEach((btn) => {
  btn.addEventListener("click", () => switchTab(btn.dataset.tab));
});

document.querySelectorAll(".subtab-btn[data-subtab]").forEach((btn) => {
  btn.addEventListener("click", () => {
    const target = btn.dataset.subtab;
    document.querySelectorAll(".subtab-btn[data-subtab]").forEach((b) => b.classList.toggle("active", b === btn));
    document.querySelectorAll(".subtab-panel").forEach((p) => p.classList.toggle("active", p.id === `subtab-${target}`));
  });
});

async function init() {
  const res = await fetch("/api/config");
  state.config = await res.json();

  $("gameDirInput").value = state.config.defaults.game_dir;
  if ($("jbGameDirInput")) $("jbGameDirInput").value = state.config.defaults.game_dir;
  $("rosPathInput").value = state.config.defaults.ros_path;

  buildRatingsUI();
  buildTendenciesUI();
  buildSigSkillsUI();
  buildGearUI();
  buildHairstyleStudioUI();
  buildDunkSlotsUI();
  buildStarAnimShortcutsUI();
  applyArchetype("all_around_star");
  applyTendencyPreset("all_around_star");
  applySigSkillPreset("all_around_star");
  applyGearPreset("clean");
  setupCanvasInteraction();
  setupEventListeners();
  setupSidebarAndJukeboxListeners();
  drawAlignCanvas();
  loadJerseyControlsToUI();
  drawJerseyCanvas();

  await scanFolders();
}

const GEAR_SELECT_MAP = [
  ["headband", "headband"],
  ["headband_logo", "headband_logo"],
  ["left_arm_sleeve", "arm_sleeve"],
  ["right_arm_sleeve", "arm_sleeve"],
  ["left_arm_band", "left_arm_band"],
  ["right_arm_band", "right_arm_band"],
  ["compression_shorts", "compression_shorts"],
  ["padded_shorts", "padded_shorts"],
  ["left_leg_sleeve", "left_leg_sleeve"],
  ["right_leg_sleeve", "right_leg_sleeve"],
  ["left_knee", "knee"],
  ["right_knee", "knee"],
  ["socks_length", "socks_length"],
];
const GEAR_CHECK_KEYS = ["left_finger_strap", "right_finger_strap", "left_ankle", "right_ankle"];

function buildGearUI() {
  const opts = state.config?.gear_options || {};
  for (const [key, optGroup] of GEAR_SELECT_MAP) {
    const sel = $(`gear_${key}`);
    if (!sel) continue;
    const list = opts[optGroup] || [];
    sel.innerHTML = list.map((o) => `<option value="${o.value}">${o.label}</option>`).join("");
    sel.addEventListener("change", () => {
      state.gear[key] = parseInt(sel.value, 10);
    });
  }
  for (const key of GEAR_CHECK_KEYS) {
    const cb = $(`gear_${key}`);
    if (!cb) continue;
    cb.addEventListener("change", () => {
      state.gear[key] = cb.checked ? 1 : 0;
    });
  }

  const gBox = $("gogglesHeadshapeChips");
  if (gBox) {
    gBox.innerHTML = "";
    for (const g of state.config?.goggles_headshapes || []) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "btn-chip";
      btn.title = `${g.file} — ${g.style}`;
      btn.textContent = `🥽 ${g.name} — ${g.style}`;
      btn.addEventListener("click", async () => {
        const bases = state.scan?.available_bases || [];
        const match = bases.find((b) => (b.file || "").toLowerCase() === g.file.toLowerCase() || String(b.id) === String(g.id));
        if (!match) {
          showToast(`${g.file} not found in your NBA 2K14 folder. Check your Game Folder path!`);
          return;
        }
        if ($("baseIffFilter")) $("baseIffFilter").value = "";
        renderBaseHeadshapesDropdown("");
        $("baseIffSelect").value = match.path;
        await loadBaseGhost(match.path);
        if (state.frontPhotoDataUrl) generatePreview();
        showToast(`Equipped 3D Goggles/Mask base: ${g.name} (${g.file})!`);
      });
      gBox.appendChild(btn);
    }
  }
}

function applyGear(gearObj) {
  if (!gearObj) return;
  for (const [key] of GEAR_SELECT_MAP) {
    if (gearObj[key] == null) continue;
    const val = parseInt(gearObj[key], 10);
    state.gear[key] = val;
    const sel = $(`gear_${key}`);
    if (sel) {
      // Only select if option exists; otherwise keep closest valid option
      const hasOpt = Array.from(sel.options).some((o) => parseInt(o.value, 10) === val);
      sel.value = hasOpt ? String(val) : sel.options[0]?.value ?? "0";
      state.gear[key] = parseInt(sel.value, 10);
    }
  }
  for (const key of GEAR_CHECK_KEYS) {
    if (gearObj[key] == null) continue;
    const v = gearObj[key] ? 1 : 0;
    state.gear[key] = v;
    const cb = $(`gear_${key}`);
    if (cb) cb.checked = Boolean(v);
  }
}

function applyGearPreset(presetKey) {
  const preset = state.config?.gear_presets?.[presetKey];
  if (!preset) return;
  applyGear(preset);
}

function getGearSummary() {
  const g = state.gear || {};
  const parts = [];
  if (g.headband) parts.push("Headband");
  if (g.left_arm_sleeve || g.right_arm_sleeve) parts.push("Arm Sleeve/Band");
  if (g.left_arm_band || g.right_arm_band) parts.push("Elbow/Forearm Band");
  if (g.left_finger_strap || g.right_finger_strap) parts.push("Finger Strap");
  if (g.padded_shorts) parts.push("Padded Shorts");
  else if (g.compression_shorts === 0) parts.push("Bare Thighs/Retro");
  if (g.left_leg_sleeve || g.right_leg_sleeve) parts.push("Leg Sleeves");
  if (g.left_knee || g.right_knee) parts.push("Knee Pad/Brace");
  if (g.left_ankle || g.right_ankle) parts.push("Ankle Braces");
  const sockNames = { 1: "Short Socks", 2: "Med Socks", 3: "Med-Long Socks", 4: "High Retro Socks" };
  parts.push(sockNames[g.socks_length] || "Short Socks");
  return parts.join(", ");
}

function buildRatingsUI() {
  const container = $("ratingsContainer");
  container.innerHTML = "";
  const groups = {};
  for (const field of state.config.rating_fields) {
    if (!groups[field.group]) groups[field.group] = [];
    groups[field.group].push(field);
  }
  const order = ["Shooting", "Inside", "Playmaking", "Athleticism", "Defense", "Rebounding", "Mental"];
  for (const grp of order) {
    const items = groups[grp];
    if (!items) continue;
    const box = document.createElement("div");
    box.className = "rating-group";
    box.innerHTML = `<div class="rating-group-title">${grp}</div><div class="rating-items"></div>`;
    const grid = box.querySelector(".rating-items");
    for (const f of items) {
      const row = document.createElement("div");
      row.className = "rating-item";
      row.innerHTML = `
        <div class="rating-item-top">
          <span>${f.label}</span>
          <span class="rating-val" id="rval_${f.key}">85</span>
        </div>
        <input type="range" id="r_${f.key}" min="25" max="99" value="85" />
      `;
      const input = row.querySelector("input");
      input.addEventListener("input", () => {
        state.ratings[f.key] = parseInt(input.value, 10);
        $(`rval_${f.key}`).textContent = input.value;
        updateEstOvr();
      });
      grid.appendChild(row);
    }
    container.appendChild(box);
  }
}

function buildTendenciesUI() {
  const container = $("tendenciesContainer");
  container.innerHTML = "";
  const groups = {};
  for (const field of state.config.tendency_fields) {
    if (!groups[field.group]) groups[field.group] = [];
    groups[field.group].push(field);
  }
  const order = ["Scoring", "Driving", "Finishing", "Post Game", "Playmaking", "Defense"];
  for (const grp of order) {
    const items = groups[grp];
    if (!items) continue;
    const box = document.createElement("div");
    box.className = "rating-group";
    box.innerHTML = `<div class="rating-group-title">${grp}</div><div class="rating-items"></div>`;
    const grid = box.querySelector(".rating-items");
    for (const f of items) {
      const row = document.createElement("div");
      row.className = "rating-item";
      row.innerHTML = `
        <div class="rating-item-top">
          <span>${f.label}</span>
          <span class="rating-val" id="tval_${f.key}">50</span>
        </div>
        <input type="range" id="t_${f.key}" min="0" max="99" value="50" />
      `;
      const input = row.querySelector("input");
      input.addEventListener("input", () => {
        state.tendencies[f.key] = parseInt(input.value, 10);
        $(`tval_${f.key}`).textContent = input.value;
      });
      grid.appendChild(row);
    }
    container.appendChild(box);
  }
}

function getSigSkillMeta(id) {
  return (state.config?.signature_skills || []).find((s) => s.id === id) || null;
}

function buildSigSkillsUI() {
  const container = $("sigSkillsContainer");
  if (!container) return;
  container.innerHTML = "";
  const groups = {};
  for (const sk of state.config.signature_skills || []) {
    if (!groups[sk.group]) groups[sk.group] = [];
    groups[sk.group].push(sk);
  }
  const order = ["Scoring", "Playmaking", "Defense", "Physical & Mental"];
  for (const grp of order) {
    const items = groups[grp];
    if (!items) continue;
    const box = document.createElement("div");
    box.className = "rating-group";
    box.innerHTML = `<div class="rating-group-title">${grp}</div><div class="sig-skills-grid"></div>`;
    const grid = box.querySelector(".sig-skills-grid");
    for (const sk of items) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "sig-skill-card";
      btn.dataset.sigId = String(sk.id);
      btn.innerHTML = `
        <div class="sig-skill-top">
          <strong>${sk.name}</strong>
          <span class="badge" data-sig-badge="${sk.id}">Add</span>
        </div>
        <div class="sig-skill-desc">${sk.desc}</div>
      `;
      btn.addEventListener("click", () => toggleSigSkill(sk.id));
      grid.appendChild(btn);
    }
    container.appendChild(box);
  }
  renderSigSkillsUI();
}

function renderSigSkillsUI() {
  const equipped = (state.signatureSkills || []).filter((id) => id > 0).slice(0, 5);
  state.signatureSkills = equipped;

  const cntEl = $("sigSkillsCountTab");
  if (cntEl) cntEl.textContent = String(equipped.length);

  const bar = $("sigSkillSlotsBar");
  if (bar) {
    let html = "";
    for (let i = 0; i < 5; i++) {
      const sid = equipped[i] || 0;
      const meta = sid ? getSigSkillMeta(sid) : null;
      if (meta) {
        html += `
          <div class="sig-slot-pill filled" data-remove-sig="${meta.id}" title="Click to remove ${meta.name}">
            <div class="sig-slot-head"><span>Slot ${i + 1}</span><span>✕</span></div>
            <div class="sig-slot-name">🏅 ${meta.name}</div>
          </div>
        `;
      } else {
        html += `
          <div class="sig-slot-pill">
            <div class="sig-slot-head"><span>Slot ${i + 1}</span><span>Empty</span></div>
            <div class="sig-slot-name" style="opacity:0.45;">— None —</div>
          </div>
        `;
      }
    }
    bar.innerHTML = html;
    bar.querySelectorAll("[data-remove-sig]").forEach((el) => {
      el.addEventListener("click", () => toggleSigSkill(parseInt(el.dataset.removeSig, 10)));
    });
  }

  document.querySelectorAll(".sig-skill-card[data-sig-id]").forEach((card) => {
    const id = parseInt(card.dataset.sigId, 10);
    const idx = equipped.indexOf(id);
    const isEq = idx !== -1;
    card.classList.toggle("equipped", isEq);
    const b = card.querySelector(`[data-sig-badge="${id}"]`);
    if (b) b.textContent = isEq ? `Slot ${idx + 1} ✓` : "+ Equip";
  });

  refreshImportSummary();
}

function toggleSigSkill(id) {
  const idx = state.signatureSkills.indexOf(id);
  if (idx !== -1) {
    state.signatureSkills.splice(idx, 1);
    renderSigSkillsUI();
    return;
  }
  if (state.signatureSkills.length >= 5) {
    showToast("All 5 Signature Skill slots are full! Click an equipped badge to swap it out.");
    return;
  }
  state.signatureSkills.push(id);
  renderSigSkillsUI();
}

function applySigSkillPreset(presetName) {
  const preset = state.config?.signature_skill_presets?.[presetName];
  if (!preset) return;
  state.signatureSkills = preset.slice(0, 5);
  renderSigSkillsUI();
}

function buildDunkSlotsUI() {
  const grid = $("dunkSlotsGrid");
  grid.innerHTML = "";
  for (let i = 0; i < 15; i++) {
    const item = document.createElement("div");
    item.className = "dunk-slot-item";
    item.innerHTML = `
      <label for="dunkSlot_${i}">Slot ${i + 1}</label>
      <input type="number" id="dunkSlot_${i}" min="0" max="63" value="${state.dunkPackages[i] || 0}" />
    `;
    const inp = item.querySelector("input");
    inp.addEventListener("input", () => {
      state.dunkPackages[i] = Math.max(0, Math.min(63, parseInt(inp.value || "0", 10)));
      state.dunksEditedManually = true;
    });
    grid.appendChild(item);
  }
}

function renderDunkSlots() {
  for (let i = 0; i < 15; i++) {
    const inp = $(`dunkSlot_${i}`);
    if (inp) inp.value = state.dunkPackages[i] ?? 0;
  }
}

function buildStarAnimShortcutsUI() {
  const grid = $("starAnimShortcuts");
  grid.innerHTML = "";
  for (const star of state.config.star_animation_shortcuts || []) {
    const btn = document.createElement("button");
    btn.className = "star-pill";
    btn.type = "button";
    const tag = star.group === "unique" ? ` <span class="badge" style="font-size:10px; padding:1px 5px; margin-left:4px;">🎭 Unique</span>` : "";
    btn.innerHTML = `<strong>${star.label}${tag}</strong><small>${star.note}</small>`;
    btn.addEventListener("click", () => applyStarAnimationShortcut(star.query, star.label));
    grid.appendChild(btn);
  }
}

async function applyStarAnimationShortcut(query, label) {
  const players = state.scan?.roster?.all_players || [];
  const q = query.toLowerCase();
  const match = players.find((p) => p.name.toLowerCase() === q) || players.find((p) => p.name.toLowerCase().includes(q));
  if (!match) {
    showToast(`Scan a valid Roster1.ROS first to find ${label}.`);
    return;
  }
  const target = $("animClickTarget").value;
  const tag = `${match.name} (PID ${match.pid})`;
  if (target === "all" || target === "shooting") state.animShooting = { pid: match.pid, label: tag };
  if (target === "all" || target === "moves") state.animMoves = { pid: match.pid, label: tag };
  if (target === "all" || target === "dunks") {
    state.animDunks = { pid: match.pid, label: tag };
    state.dunksEditedManually = false;
    await fetchAndDisplayDunks(match.pid);
  }
  if (target === "all" || target === "hotzones") state.animHotZones = { pid: match.pid, label: tag };
  updateAnimLabels();
  showToast(`Applied ${match.name}'s ${target === "all" ? "full animations & hot zones" : target}!`);
}

async function fetchAndDisplayDunks(pid) {
  try {
    const res = await fetch("/api/player-dna", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ ros_path: $("rosPathInput").value.trim(), pid }),
    });
    const data = await res.json();
    if (data.ok && data.dna && Array.isArray(data.dna.dunk_packages)) {
      state.dunkPackages = data.dna.dunk_packages.slice(0, 15);
      renderDunkSlots();
    }
  } catch (_) {}
}

function updateAnimLabels() {
  $("animShootingLabel").textContent = state.animShooting.label;
  $("animMovesLabel").textContent = state.animMoves.label;
  $("animDunksLabel").textContent = state.animDunks.label;
  $("animHotZonesLabel").textContent = state.animHotZones.label;
  refreshImportSummary();
}

function applyArchetype(presetName) {
  const preset = state.config.archetypes[presetName];
  if (!preset) return;
  for (const [k, v] of Object.entries(preset)) {
    state.ratings[k] = v;
    const inp = $(`r_${k}`);
    if (inp) {
      inp.value = v;
      $(`rval_${k}`).textContent = v;
    }
  }
  updateEstOvr();
}

function applyTendencyPreset(presetName) {
  const preset = state.config.tendency_presets[presetName];
  if (!preset) return;
  for (const [k, v] of Object.entries(preset)) {
    state.tendencies[k] = v;
    const inp = $(`t_${k}`);
    if (inp) {
      inp.value = v;
      $(`tval_${k}`).textContent = v;
    }
  }
}

function updateEstOvr() {
  const keys = ["shot_close", "shot_mid", "shot_3pt", "layup", "dunk", "ball_handle", "pass", "speed", "quickness", "vertical", "on_ball_def", "def_awareness", "off_awareness", "def_rebound", "stamina"];
  let sum = 0;
  let cnt = 0;
  for (const k of keys) {
    if (state.ratings[k] != null) {
      sum += state.ratings[k];
      cnt++;
    }
  }
  const ovr = cnt ? Math.min(99, Math.round(sum / cnt + 3)) : 85;
  $("estOvr").textContent = ovr;
}

// Searchable Player DNA Cloner
function filterPlayers(query) {
  const all = state.scan?.roster?.all_players || [];
  const q = query.trim().toLowerCase();
  if (!q) return all.slice(0, 20);
  return all.filter((p) => p.name.toLowerCase().includes(q) || p.team_label.toLowerCase().includes(q)).slice(0, 25);
}

function renderDnaSearchDropdown(query) {
  const box = $("dnaSearchResults");
  const matches = filterPlayers(query);
  if (!matches.length) {
    box.style.display = "none";
    return;
  }
  box.innerHTML = matches.map((p) => `
    <div class="search-item" data-pid="${p.pid}">
      <div><strong>${p.name}</strong> <small>(${p.pos} #${p.jersey} • ${p.team_label})</small></div>
      <span class="badge">OVR ~${p.ovr}</span>
    </div>
  `).join("");
  box.style.display = "block";
  box.querySelectorAll(".search-item").forEach((el) => {
    el.addEventListener("click", () => {
      const pid = parseInt(el.dataset.pid, 10);
      const pl = (state.scan?.roster?.all_players || []).find((x) => x.pid === pid);
      if (pl) {
        state.selectedDnaPlayer = pl;
        $("dnaSearchInput").value = `${pl.name} (${pl.pos}, ${pl.team_label})`;
        $("copyDnaBtn").disabled = false;
      }
      box.style.display = "none";
    });
  });
}

async function copySelectedPlayerDna() {
  if (!state.selectedDnaPlayer) return;
  const pl = state.selectedDnaPlayer;
  const btn = $("copyDnaBtn");
  btn.disabled = true;
  btn.textContent = "Copying DNA...";
  try {
    const res = await fetch("/api/player-dna", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ ros_path: $("rosPathInput").value.trim(), pid: pl.pid }),
    });
    const data = await res.json();
    if (!res.ok || data.error) throw new Error(data.error || "Failed to load player DNA");
    const dna = data.dna;
    const copiedParts = [];

    if ($("copyAttrCheck").checked && dna.ratings) {
      for (const [k, v] of Object.entries(dna.ratings)) {
        state.ratings[k] = v;
        const inp = $(`r_${k}`);
        if (inp) { inp.value = v; $(`rval_${k}`).textContent = v; }
      }
      updateEstOvr();
      copiedParts.push("Attributes");
    }
    if ($("copyTendCheck").checked && dna.tendencies) {
      for (const [k, v] of Object.entries(dna.tendencies)) {
        state.tendencies[k] = v;
        const inp = $(`t_${k}`);
        if (inp) { inp.value = v; $(`tval_${k}`).textContent = v; }
      }
      copiedParts.push("Tendencies");
    }
    const tag = `${pl.name} (PID ${pl.pid})`;
    if ($("copyShootAnimCheck").checked) {
      state.animShooting = { pid: pl.pid, label: tag };
      copiedParts.push("Jumpshot/FT");
    }
    if ($("copyMovesAnimCheck").checked) {
      state.animMoves = { pid: pl.pid, label: tag };
      copiedParts.push("Moves");
    }
    if ($("copyDunksAnimCheck").checked) {
      state.animDunks = { pid: pl.pid, label: tag };
      state.dunksEditedManually = false;
      if (Array.isArray(dna.dunk_packages)) {
        state.dunkPackages = dna.dunk_packages.slice(0, 15);
        renderDunkSlots();
      }
      copiedParts.push("Dunks");
    }
    if ($("copyHotZonesCheck").checked) {
      state.animHotZones = { pid: pl.pid, label: tag };
      copiedParts.push("Hot Zones");
    }
    if ($("copySigSkillsCheck")?.checked && Array.isArray(dna.signature_skills)) {
      state.signatureSkills = dna.signature_skills.filter((id) => id > 0).slice(0, 5);
      renderSigSkillsUI();
      copiedParts.push(`Badges (${state.signatureSkills.length})`);
    }
    if ($("copyGearCheck")?.checked && dna.gear) {
      applyGear(dna.gear);
      copiedParts.push("Gear");
    }
    $("dnaSourceBadge").textContent = `Copied: ${pl.name}`;
    updateAnimLabels();
    showToast(`Copied ${copiedParts.join(", ")} from ${pl.name}!`);
  } catch (err) {
    showToast("Copy DNA failed: " + err.message);
  } finally {
    btn.disabled = false;
    btn.textContent = "Copy Selected DNA";
  }
}

async function loadExistingCustomPlayer() {
  const pidStr = $("targetPidSelect").value;
  if (!pidStr) return;
  const pid = parseInt(pidStr, 10);
  try {
    const res = await fetch("/api/player-dna", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ ros_path: $("rosPathInput").value.trim(), pid }),
    });
    const data = await res.json();
    if (!data.ok) throw new Error(data.error || "Failed to load player");
    const p = data.dna;
    $("firstNameInput").value = p.first_name || "My";
    $("lastNameInput").value = p.last_name || "Player";
    $("jerseyInput").value = p.jersey ?? 23;
    $("pos1Select").value = String(p.pos1 ?? 1);
    $("pos2Select").value = String(p.pos2 ?? 2);
    const totalIn = Math.round((p.height_cm || 188) / 2.54);
    $("heightFtInput").value = String(Math.max(5, Math.min(7, Math.floor(totalIn / 12))));
    $("heightInInput").value = String(totalIn % 12);
    $("weightInput").value = Math.round(p.weight_lbs || 195);
    $("skinToneSelect").value = String(p.skin_tone ?? 4);
    $("bodyTypeSelect").value = String(p.body_type ?? 1);
    $("muscleToneSelect").value = String(p.muscle_tone ?? 1);
    if ($("handSelect")) $("handSelect").value = String(p.hand ?? 1);
    if ($("dunkHandSelect")) $("dunkHandSelect").value = String(p.dunk_hand ?? (p.hand ?? 1));
    if ($("audioNameFilter")) $("audioNameFilter").value = "";
    renderAudioNamesDropdown("", p.audio_id != null ? p.audio_id : 65535);
    if ($("collegeFilter")) $("collegeFilter").value = "";
    renderCollegesDropdown("", p.college_id != null ? p.college_id : 304);
    if ($("makeRookieCheck")) {
      $("makeRookieCheck").checked = Boolean(p.is_rookie !== false);
    }
    if ($("draftRoundSelect")) {
      $("draftRoundSelect").value = String(p.draft_round ?? 0);
    }
    if ($("draftPickInput")) {
      const dr = parseInt($("draftRoundSelect")?.value || "0", 10);
      $("draftPickInput").disabled = dr === 0;
      $("draftPickInput").value = dr > 0 ? String(p.draft_pick || 1) : "0";
    }
    $("birthYearInput").value = p.birth_year || 1994;
    $("birthMonthInput").value = p.birth_month || 6;
    $("birthDayInput").value = p.birth_day || 15;
    if (p.cf_id && p.cf_id < 65535) {
      $("cfIdInput").value = p.cf_id;
      updateCfFilenamePreview();
    }
    for (const [k, v] of Object.entries(p.ratings || {})) {
      state.ratings[k] = v;
      const inp = $(`r_${k}`);
      if (inp) { inp.value = v; $(`rval_${k}`).textContent = v; }
    }
    for (const [k, v] of Object.entries(p.tendencies || {})) {
      state.tendencies[k] = v;
      const inp = $(`t_${k}`);
      if (inp) { inp.value = v; $(`tval_${k}`).textContent = v; }
    }
    if (Array.isArray(p.dunk_packages)) {
      state.dunkPackages = p.dunk_packages.slice(0, 15);
      state.dunksEditedManually = false;
      renderDunkSlots();
    }
    if (Array.isArray(p.signature_skills)) {
      state.signatureSkills = p.signature_skills.filter((id) => id > 0).slice(0, 5);
      renderSigSkillsUI();
    }
    if (p.gear) {
      applyGear(p.gear);
    }
    updateEstOvr();
    refreshImportSummary();
    showToast(`Loaded ${p.first_name} ${p.last_name}'s full ratings, tendencies, badges, gear & bio!`);
  } catch (err) {
    showToast("Load player failed: " + err.message);
  }
}

async function scanFolders() {
  const game_dir = $("gameDirInput").value.trim();
  const ros_path = $("rosPathInput").value.trim();
  $("scanBtn").disabled = true;
  $("scanBtn").textContent = "Scanning...";
  try {
    const res = await fetch("/api/scan", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ game_dir, ros_path }),
    });
    const data = await res.json();
    state.scan = data;

    const pGame = $("pillGame");
    if (data.game_dir_exists) {
      pGame.className = "pill pill-ok";
      pGame.textContent = `Game Folder OK (${data.available_bases.length} headshapes)`;
    } else {
      pGame.className = "pill pill-err";
      pGame.textContent = "Game Folder Not Found";
    }

    const pRos = $("pillRos");
    if (data.roster && data.roster.loaded) {
      pRos.className = "pill pill-ok";
      pRos.textContent = `Roster OK (${data.roster.all_players.length} players, ${data.roster.teams.length} teams ✓)`;
    } else {
      pRos.className = "pill pill-err";
      pRos.textContent = "Roster Not Found";
    }

    const quick = $("rosQuickSelect");
    if (data.ros_files && data.ros_files.length > 0) {
      quick.style.display = "block";
      quick.style.maxWidth = "180px";
      quick.innerHTML = data.ros_files.map((p) => {
        const name = p.split(/[\\/]/).pop();
        return `<option value="${p}" ${p === data.ros_path ? "selected" : ""}>${name}</option>`;
      }).join("");
      $("rosPathInput").value = data.ros_path;
    } else {
      quick.style.display = "none";
    }

    renderBaseHeadshapesDropdown($("baseIffFilter") ? $("baseIffFilter").value : "");
    renderBodyDonorDropdown($("bodyDonorSearch") ? $("bodyDonorSearch").value : "");
    if ($("baseIffSelect").value) {
      await loadBaseGhost($("baseIffSelect").value);
      if (state.frontPhotoDataUrl) generatePreview();
    }

    $("cfIdInput").value = data.next_cf_id || 9001;
    updateCfFilenamePreview();

    const pidSel = $("targetPidSelect");
    pidSel.innerHTML = `<option value="">Create Brand-New Player (unused slot — zero NBA players replaced)</option>`;
    if (data.roster && data.roster.loaded) {
      for (const cp of data.roster.custom_players) {
        const opt = document.createElement("option");
        opt.value = cp.pid;
        opt.textContent = `Update Existing Custom Player: ${cp.name} (PID ${cp.pid}, CF #${cp.cf_id})`;
        pidSel.appendChild(opt);
      }
      renderAudioNamesDropdown($("audioNameFilter") ? $("audioNameFilter").value : "");
      renderCollegesDropdown($("collegeFilter") ? $("collegeFilter").value : "");
      populateTeamsDropdown();
      populateTeamStudioDropdown();
    }
    refreshImportSummary();
  } catch (err) {
    showToast("Scan error: " + err.message);
  } finally {
    $("scanBtn").disabled = false;
    $("scanBtn").textContent = "Scan Game & Roster";
  }
}

function renderAudioNamesDropdown(query = "", forceSelectId = null) {
  const sel = $("audioIdSelect");
  if (!sel) return;
  const all = state.scan?.roster?.audio_names || [
    { audio_id: 65535, name: "None / Silent (Jersey # Only)", label: "🔇 None / Silent (Jersey # & Position Only — No 'Kobe')" },
  ];
  const prevVal = forceSelectId !== null ? String(forceSelectId) : sel.value || "65535";
  const q = query.trim().toLowerCase();
  const filtered = q
    ? all.filter((a) =>
        (a.label || "").toLowerCase().includes(q) ||
        (a.name || "").toLowerCase().includes(q) ||
        String(a.audio_id).includes(q)
      )
    : all;

  if (!filtered.length) {
    sel.innerHTML = `<option value="65535">No announcer name matched "${query}" (falls back to Silent)</option>`;
    return;
  }

  sel.innerHTML = filtered.map((a) => {
    const suffix = a.audio_id === 65535 ? "" : ` (#${a.audio_id})`;
    return `<option value="${a.audio_id}">${a.label}${suffix}</option>`;
  }).join("");

  if (prevVal && filtered.some((a) => String(a.audio_id) === prevVal)) {
    sel.value = prevVal;
  } else if (forceSelectId !== null && forceSelectId !== 65535 && forceSelectId !== 0) {
    const opt = document.createElement("option");
    opt.value = String(forceSelectId);
    opt.textContent = `Custom Audio ID #${forceSelectId}`;
    sel.prepend(opt);
    sel.value = String(forceSelectId);
  }
}

function renderCollegesDropdown(query = "", forceSelectId = null) {
  const sel = $("collegeSelect");
  if (!sel) return;
  const all = state.scan?.roster?.colleges || [
    { id: 304, name: "None" },
    { id: 349, name: "Philippines" },
    { id: 180, name: "High School" },
  ];
  const prevVal = forceSelectId !== null ? String(forceSelectId) : sel.value || "304";
  const q = query.trim().toLowerCase();
  const filtered = q
    ? all.filter((c) => (c.name || "").toLowerCase().includes(q) || String(c.id).includes(q))
    : all;

  if (!filtered.length) {
    sel.innerHTML = `<option value="304">No school matched "${escapeHtml(query)}" (falls back to None)</option>`;
    return;
  }

  sel.innerHTML = filtered.map((c) => {
    const badge = c.id === 349 ? "🇵🇭 " : (c.id === 304 ? "— " : "");
    return `<option value="${c.id}">${badge}${escapeHtml(c.name)} (#${c.id})</option>`;
  }).join("");

  if (prevVal && filtered.some((c) => String(c.id) === prevVal)) {
    sel.value = prevVal;
  } else if (forceSelectId !== null) {
    const opt = document.createElement("option");
    opt.value = String(forceSelectId);
    opt.textContent = `School ID #${forceSelectId}`;
    sel.prepend(opt);
    sel.value = String(forceSelectId);
  }
}

function renderBaseHeadshapesDropdown(query = "") {
  const baseSel = $("baseIffSelect");
  const all = state.scan?.available_bases || [];
  if (!all.length) {
    baseSel.innerHTML = `<option value="">No pngXXXX.iff files found in game folder</option>`;
    return;
  }
  const prevBase = baseSel.value;
  const q = query.trim().toLowerCase();
  const filtered = q
    ? all.filter((b) =>
        (b.name || "").toLowerCase().includes(q) ||
        (b.file || "").toLowerCase().includes(q) ||
        (b.id || "").toLowerCase().includes(q)
      )
    : all;

  if (!filtered.length) {
    baseSel.innerHTML = `<option value="">No headshape matched "${query}"</option>`;
    return;
  }
  baseSel.innerHTML = filtered.map((b) => {
    const star = b.recommended ? "★ " : "";
    return `<option value="${b.path}" data-note="${b.note || ""}">${star}${b.name} (${b.file})</option>`;
  }).join("");

  if (prevBase && filtered.some((b) => b.path === prevBase)) {
    baseSel.value = prevBase;
  }
}

function renderBodyDonorDropdown(query = "") {
  const donorSel = $("bodyDonorIffSelect");
  if (!donorSel) return;
  const all = state.scan?.available_bases || [];
  const prevVal = donorSel.value;
  const q = query.trim().toLowerCase();
  const filtered = q
    ? all.filter((b) =>
        (b.name || "").toLowerCase().includes(q) ||
        (b.file || "").toLowerCase().includes(q) ||
        (b.id || "").toLowerCase().includes(q)
      )
    : all;

  const opts = [`<option value="">Same as Base Cyberface (Default)</option>`];
  for (const b of filtered) {
    const star = b.recommended ? "★ " : "";
    opts.push(`<option value="${b.path}">${star}${b.name} (${b.file})</option>`);
  }
  donorSel.innerHTML = opts.join("");
  if (prevVal && filtered.some((b) => b.path === prevVal)) {
    donorSel.value = prevVal;
  }
}

async function loadBaseGhost(iffPath) {
  if (!iffPath) return;
  const opt = $("baseIffSelect").selectedOptions[0];
  if (opt && opt.dataset.note) {
    $("baseIffNote").textContent = opt.dataset.note;
  }
  try {
    const res = await fetch("/api/base-preview", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ base_iff_path: iffPath }),
    });
    const data = await res.json();
    state.mesh3d.baseModels = Array.isArray(data.models) ? data.models : [];
    state.baseHasHair3d = Boolean(data.has_hair_3d);
    state.baseHairCount = Number(data.hair_texture_count || 0);
    updateMesh3dUI();
    updateHair3dPreview(data.hair_diffuse || null, state.baseHasHair3d, state.baseHairCount);
    syncHairPaintControls();
    if (state.baseHasHair3d && $("recolor3dHairCheck")?.checked) {
      previewHair3dOnly();
    }
    if (data.face_diffuse_rgb) {
      const img = new Image();
      img.onload = () => {
        state.baseGhostImgObj = img;
        drawAlignCanvas();
      };
      img.src = data.face_diffuse_rgb;
    }
  } catch (_) {}
}

function updateMesh3dUI() {
  const m = state.mesh3d;
  const infoEl = $("mesh3dBaseInfo");
  if (infoEl) {
    if (m.baseModels && m.baseModels.length) {
      const summary = m.baseModels
        .map((md) => `<strong>${md.role === "hihead" ? "Hi-Res Head" : "In-Game LOD"}</strong>: ${md.verts.toLocaleString()} verts (${md.triangles.toLocaleString()} tris)`)
        .join(" &nbsp;·&nbsp; ");
      infoEl.innerHTML = `Selected Base 3D Meshes: ${summary}`;
    } else {
      infoEl.textContent = "Select a Base Headshape above to inspect its 3D Hi-Res & In-Game LOD meshes.";
    }
  }

  const hiSt = $("hiheadObjStatus");
  const hiClr = $("clearHiheadObjBtn");
  if (hiSt) {
    if (m.hiheadObj && m.hiheadInfo) {
      const uvNote = m.hiheadInfo.moved_uvs_pct > 0 ? `, ${m.hiheadInfo.moved_uvs_pct}% UVs aligned` : "";
      hiSt.innerHTML = `<span style="color:#4ade80;">✅ ${escapeHtml(m.hiheadName)} (${m.hiheadInfo.verts.toLocaleString()} verts, max sculpt ${m.hiheadInfo.max_displacement} cm${uvNote})</span>`;
      if (hiClr) hiClr.style.display = "inline-block";
    } else {
      hiSt.textContent = "Optional — close-up, menus & cutscenes";
      if (hiClr) hiClr.style.display = "none";
    }
  }

  const loSt = $("lowheadObjStatus");
  const loClr = $("clearLowheadObjBtn");
  if (loSt) {
    if (m.lowheadObj && m.lowheadInfo) {
      const uvNote = m.lowheadInfo.moved_uvs_pct > 0 ? `, ${m.lowheadInfo.moved_uvs_pct}% UVs aligned` : "";
      loSt.innerHTML = `<span style="color:#4ade80;">✅ ${escapeHtml(m.lowheadName)} (${m.lowheadInfo.verts.toLocaleString()} verts, max sculpt ${m.lowheadInfo.max_displacement} cm${uvNote})</span>`;
      if (loClr) loClr.style.display = "inline-block";
    } else if (m.hiheadObj && $("autoSyncLowheadCheck")?.checked) {
      loSt.innerHTML = `<span style="color:#7dd3fc;">✨ Will auto-sync 3D shape & UVs from Hi-Res Head on import</span>`;
      if (loClr) loClr.style.display = "none";
    } else {
      loSt.textContent = "Optional — auto-synced from Hi-Res if empty";
      if (loClr) loClr.style.display = "none";
    }
  }

  const pill = $("mesh3dStatusPill");
  if (pill) {
    if (m.hiheadObj && m.lowheadObj) {
      pill.className = "pill pill-ok";
      pill.textContent = "✅ Hi-Res + Low-LOD .OBJ loaded";
    } else if (m.hiheadObj) {
      pill.className = "pill pill-ok";
      pill.textContent = $("autoSyncLowheadCheck")?.checked ? "✅ Hi-Res + Auto Low-LOD ready" : "✅ Hi-Res .OBJ loaded";
    } else if (m.lowheadObj) {
      pill.className = "pill pill-ok";
      pill.textContent = "✅ In-Game LOD .OBJ loaded";
    } else {
      pill.className = "pill";
      pill.textContent = "No 3D .OBJ loaded";
    }
  }
}

function clearObjSlot(role) {
  if (role === "hihead") {
    state.mesh3d.hiheadObj = null;
    state.mesh3d.hiheadName = "";
    state.mesh3d.hiheadInfo = null;
    if ($("hiheadObjInput")) $("hiheadObjInput").value = "";
  } else {
    state.mesh3d.lowheadObj = null;
    state.mesh3d.lowheadName = "";
    state.mesh3d.lowheadInfo = null;
    if ($("lowheadObjInput")) $("lowheadObjInput").value = "";
  }
  updateMesh3dUI();
  refreshImportSummary();
}

async function export3dPackForBlender() {
  const basePath = $("baseIffSelect")?.value;
  if (!basePath) {
    showToast("Select a Base Headshape first (scan your game folder if empty)!");
    return;
  }
  const opt = $("baseIffSelect").selectedOptions[0];
  const baseLabel = (opt ? opt.textContent : "nba2k14_head").replace(/[^A-Za-z0-9_-]+/g, "_").slice(0, 48);
  const useCustomTex = Boolean($("export3dUseCustomTexCheck")?.checked && state.frontPhotoDataUrl);
  const btn = $("export3dZipBtn");
  const origTxt = btn.textContent;
  btn.disabled = true;
  btn.textContent = "Packing Blender 3D .ZIP...";
  try {
    const res = await fetch("/api/export-3d-pack", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        base_iff_path: basePath,
        base_label: baseLabel,
        use_custom_face_texture: useCustomTex,
        front_photo: useCustomTex ? state.frontPhotoDataUrl : null,
        side_photo: useCustomTex ? state.sidePhotoDataUrl : null,
        face_params: getFaceParams(),
      }),
    });
    if (!res.ok) {
      const errData = await res.json().catch(() => ({}));
      throw new Error(errData.error || `Export failed (HTTP ${res.status})`);
    }
    const blob = await res.blob();
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `${baseLabel}_blender_3d.zip`;
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 4000);
    showToast("Downloaded Blender 3D Pack (.ZIP with hihead.obj, lowhead.obj, .mtl, face_diffuse.png & hair_diffuse.png)!");
  } catch (err) {
    showToast("3D Export failed: " + err.message);
  } finally {
    btn.disabled = false;
    btn.textContent = origTxt;
  }
}

async function handleObjFileUpload(expectedRole, file) {
  if (!file) return;
  const basePath = $("baseIffSelect")?.value;
  if (!basePath) {
    showToast("Select the matching Base Headshape first before uploading a 3D .OBJ!");
    return;
  }
  try {
    const objText = await file.text();
    const res = await fetch("/api/inspect-3d-obj", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        base_iff_path: basePath,
        obj_text: objText,
        expected_role: expectedRole,
      }),
    });
    const data = await res.json();
    if (!data.ok) {
      // If user accidentally dropped lowhead into hihead (or vice versa), auto-route it!
      if (data.detected_role && data.detected_role !== expectedRole) {
        const res2 = await fetch("/api/inspect-3d-obj", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            base_iff_path: basePath,
            obj_text: objText,
            expected_role: data.detected_role,
          }),
        });
        const data2 = await res2.json();
        if (data2.ok) {
          const targetRole = data2.role;
          if (targetRole === "hihead") {
            state.mesh3d.hiheadObj = objText;
            state.mesh3d.hiheadName = file.name;
            state.mesh3d.hiheadInfo = data2;
          } else {
            state.mesh3d.lowheadObj = objText;
            state.mesh3d.lowheadName = file.name;
            state.mesh3d.lowheadInfo = data2;
          }
          if ($(`${expectedRole}ObjInput`)) $(`${expectedRole}ObjInput`).value = "";
          updateMesh3dUI();
          refreshImportSummary();
          showToast(`Auto-matched ${file.name} into ${targetRole === "hihead" ? "Hi-Res Head" : "In-Game LOD Head"} (${data2.verts.toLocaleString()} verts)!`);
          return;
        }
      }
      if ($(`${expectedRole}ObjInput`)) $(`${expectedRole}ObjInput`).value = "";
      showToast(data.error || "Invalid .OBJ mesh");
      return;
    }

    if (expectedRole === "hihead") {
      state.mesh3d.hiheadObj = objText;
      state.mesh3d.hiheadName = file.name;
      state.mesh3d.hiheadInfo = data;
    } else {
      state.mesh3d.lowheadObj = objText;
      state.mesh3d.lowheadName = file.name;
      state.mesh3d.lowheadInfo = data;
    }
    updateMesh3dUI();
    refreshImportSummary();
    showToast(`Loaded ${file.name} (${data.verts.toLocaleString()} verts, max sculpt ${data.max_displacement} cm)!`);
  } catch (err) {
    showToast("Failed to read .OBJ: " + err.message);
  }
}

function getAssignMode() {
  const checked = document.querySelector('input[name="assignMode"]:checked');
  return checked ? checked.value : "custom_team";
}

function populateTeamsDropdown() {
  const sel = $("teamSelect");
  if (!state.scan || !state.scan.roster || !state.scan.roster.loaded) {
    sel.innerHTML = `<option value="">Scan a valid .ROS roster first</option>`;
    return;
  }
  const mode = getAssignMode();
  const teams = state.scan.roster.teams;
  $("teamPickerBox").style.display = mode === "free_agent" ? "none" : "block";
  $("customTeamRenameBox").style.display = mode === "custom_team" ? "block" : "none";

  let filtered = [];
  if (mode === "nba_team") {
    filtered = teams.filter((t) => t.category === "NBA");
  } else if (mode === "custom_team") {
    filtered = teams.filter((t) => t.category === "Euroleague" || t.category === "Special" || t.category === "Classic");
  }

  const prevTeamVal = sel.value;
  sel.innerHTML = filtered.map((t) => {
    return `<option value="${t.tid}" data-c1="${t.color1}" data-c2="${t.color2}">[${t.category}] ${t.label} (${t.abbr}) — ${t.player_count} players</option>`;
  }).join("");

  if (prevTeamVal && filtered.some((t) => String(t.tid) === prevTeamVal)) {
    sel.value = prevTeamVal;
  }

  const chosen = filtered.find((t) => String(t.tid) === sel.value) || filtered[0];
  if (chosen && mode === "custom_team") {
    $("customTeamColor1").value = chosen.color1 || "#1c3e56";
    $("customTeamColor2").value = chosen.color2 || "#fcb654";
  }
  refreshImportSummary();
}

// =========================================================================
// TEAM STUDIO (Custom Team Colors, Roster Manager, Logo & Jersey Designer)
// =========================================================================

function populateTeamStudioDropdown() {
  const sel = $("teamStudioSelect");
  const teams = state.scan?.roster?.teams || [];
  if (!teams.length) return;
  const ordered = [
    ...teams.filter((t) => t.category === "Euroleague"),
    ...teams.filter((t) => t.category === "Special"),
    ...teams.filter((t) => t.category === "Classic"),
    ...teams.filter((t) => t.category === "NBA"),
  ];
  const prevVal = sel.value;
  sel.innerHTML = ordered.map((t) => `<option value="${t.tid}">[${t.category}] ${t.label} (${t.abbr}) — ${t.player_count} players</option>`).join("");
  if (prevVal && ordered.some((t) => String(t.tid) === prevVal)) {
    sel.value = prevVal;
  }
  loadTeamStudioDetails(parseInt(sel.value, 10));
}

async function loadTeamStudioDetails(tid) {
  if (isNaN(tid)) return;
  state.pendingAddPids = [];
  state.pendingRemovePids = [];
  try {
    const res = await fetch("/api/team-details", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        ros_path: $("rosPathInput").value.trim(),
        game_dir: $("gameDirInput").value.trim(),
        tid,
      }),
    });
    const data = await res.json();
    if (!data.ok) throw new Error(data.error || "Failed to load team");
    const t = data.team;
    state.teamDetails = t;

    $("teamArtIdBadge").textContent = `Art #${t.art_id} (${t.home_jersey_file})`;
    $("tsCityInput").value = t.city || "";
    $("tsNameInput").value = t.name || "";
    $("tsAbbrInput").value = t.abbr || "";
    $("tsColor1Input").value = t.color1 || "#1c3e56";
    $("tsColor1Hex").value = t.color1 || "#1c3e56";
    $("tsColor2Input").value = t.color2 || "#fcb654";
    $("tsColor2Hex").value = t.color2 || "#fcb654";

    const hOk = t.home_jersey_exists ? "✓ found" : "not found";
    const aOk = t.away_jersey_exists ? "✓ found" : "not found";
    const arcs = (t.detected_logo_archives || []).length;
    $("patchHomeLabel").textContent = `${t.home_jersey_file} (${hOk})`;
    $("patchAwayLabel").textContent = `${t.away_jersey_file} (${aOk})`;
    $("jerseyIffInfo").innerHTML = `Team <strong>${t.city} ${t.name}</strong> → <code>${t.home_jersey_file}</code> (${hOk}), <code>${t.away_jersey_file}</code> (${aOk}), and <strong>${arcs}</strong> logo archive(s) ready for one-click in-game import!`;

    if (!state.teamLogoDataUrl && t.current_logo_png) {
      $("teamLogoThumb").src = t.current_logo_png;
      $("teamLogoThumb").style.display = "block";
      $("logoDropInner").style.display = "none";
      const img = new Image();
      img.onload = () => {
        if (!state.teamLogoDataUrl) {
          state.teamLogoImgObj = img;
          drawJerseyCanvas();
        }
      };
      img.src = t.current_logo_png;
    }

    state.jerseys.home.wordmark = (t.city || t.name || "TEAM").toUpperCase().slice(0, 14);
    state.jerseys.away.wordmark = (t.name || t.city || "TEAM").toUpperCase().slice(0, 14);
    syncJerseyWithTeamColors(false);
    renderTeamRosterList();
  } catch (err) {
    showToast("Team load failed: " + err.message);
  }
}

function renderTeamRosterList() {
  const list = $("teamRosterList");
  if (!state.teamDetails) {
    list.innerHTML = `<div class="hint">Scan a roster to manage team players.</div>`;
    return;
  }
  const posLabels = ["PG", "SG", "SF", "PF", "C"];
  const current = state.teamDetails.roster.filter((p) => !state.pendingRemovePids.includes(p.pid));
  const added = state.pendingAddPids.map((pid) => {
    const found = (state.scan?.roster?.all_players || []).find((x) => x.pid === pid);
    return found ? { pid: found.pid, name: found.name, pos: found.pos, jersey: found.jersey, is_starter: false, pendingAdd: true } : null;
  }).filter(Boolean);
  const combined = [...current, ...added];

  list.innerHTML = combined.map((p) => `
    <div class="roster-row">
      <div class="roster-row-left">
        <span class="${p.is_starter ? "starter-tag" : "bench-tag"}">${p.is_starter ? `START ${posLabels[p.starter_slot] || ""}` : (p.pendingAdd ? "+ ADD" : "BENCH")}</span>
        <strong>${p.name}</strong>
        <small style="color:var(--muted);">#${p.jersey} • ${p.pos}</small>
      </div>
      <button class="btn-danger-sm" data-rem-pid="${p.pid}" data-pending="${p.pendingAdd ? "1" : "0"}">${p.pendingAdd ? "Undo" : "Release"}</button>
    </div>
  `).join("");

  list.querySelectorAll("[data-rem-pid]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const pid = parseInt(btn.dataset.remPid, 10);
      if (btn.dataset.pending === "1") {
        state.pendingAddPids = state.pendingAddPids.filter((x) => x !== pid);
      } else {
        if (combined.length <= 8) {
          showToast("Keep at least 8 players on a team for NBA 2K14 stability.");
          return;
        }
        state.pendingRemovePids.push(pid);
      }
      renderTeamRosterList();
    });
  });
}

function renderTeamAddPlayerDropdown(query) {
  const box = $("teamAddPlayerResults");
  const matches = filterPlayers(query);
  if (!query.trim() || !matches.length) {
    box.style.display = "none";
    return;
  }
  box.innerHTML = matches.map((p) => `
    <div class="search-item" data-add-pid="${p.pid}">
      <div><strong>${p.name}</strong> <small>(${p.pos} #${p.jersey} • ${p.team_label})</small></div>
      <span class="badge">+ Draft</span>
    </div>
  `).join("");
  box.style.display = "block";
  box.querySelectorAll("[data-add-pid]").forEach((el) => {
    el.addEventListener("click", () => {
      const pid = parseInt(el.dataset.addPid, 10);
      const alreadyOn = state.teamDetails?.roster.some((r) => r.pid === pid && !state.pendingRemovePids.includes(pid));
      if (!alreadyOn && !state.pendingAddPids.includes(pid)) {
        state.pendingAddPids.push(pid);
        renderTeamRosterList();
        showToast("Player queued to add — click Save Team to write to .ROS!");
      }
      $("teamAddPlayerSearch").value = "";
      box.style.display = "none";
    });
  });
}

async function saveTeamStudioChanges() {
  if (!state.teamDetails) return;
  const btn = $("saveTeamBtn");
  const resBox = $("teamSaveResult");
  btn.disabled = true;
  btn.textContent = "Saving Team to .ROS...";
  resBox.style.display = "none";
  try {
    const res = await fetch("/api/save-team", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        ros_path: $("rosPathInput").value.trim(),
        tid: state.teamDetails.tid,
        city: $("tsCityInput").value.trim(),
        name: $("tsNameInput").value.trim(),
        abbr: $("tsAbbrInput").value.trim(),
        color1: $("tsColor1Hex").value.trim(),
        color2: $("tsColor2Hex").value.trim(),
        add_player_pids: state.pendingAddPids,
        remove_player_pids: state.pendingRemovePids,
      }),
    });
    const data = await res.json();
    if (!res.ok || data.error) throw new Error(data.error || "Team save failed");

    state.teamDetails = data.team;
    state.pendingAddPids = [];
    state.pendingRemovePids = [];
    renderTeamRosterList();

    resBox.className = "result-box result-ok";
    resBox.innerHTML = `<strong>✅ Team Saved to Roster1.ROS!</strong><br/>• ${data.team.city} ${data.team.name} (${data.team.abbr}) • Colors: <code>${data.team.color1}</code> / <code>${data.team.color2}</code> • ${data.team.roster.length} players<br/>• Backup: <code>${data.roster.backup_path || "N/A"}</code>`;
    resBox.style.display = "block";
    showToast("Team saved to .ROS!");
    await scanFolders();
  } catch (err) {
    resBox.className = "result-box result-err";
    resBox.innerHTML = `<strong>❌ Save Failed:</strong> ${err.message}`;
    resBox.style.display = "block";
  } finally {
    btn.disabled = false;
    btn.textContent = "💾 Save Team Name, Colors & Roster to .ROS";
  }
}

function syncJerseyWithTeamColors(notify = true) {
  const c1 = $("tsColor1Input").value || "#1c3e56";
  const c2 = $("tsColor2Input").value || "#fcb654";
  state.jerseys.home.base = "#f8fafc";
  state.jerseys.home.accent = c1;
  state.jerseys.home.trim = c2;
  state.jerseys.home.text = c1;
  state.jerseys.away.base = c1;
  state.jerseys.away.accent = c2;
  state.jerseys.away.trim = "#f8fafc";
  state.jerseys.away.text = c2;
  loadJerseyControlsToUI();
  drawJerseyCanvas();
  if (notify) showToast("Synced Home & Away jerseys with team colors!");
}

function loadJerseyControlsToUI() {
  const j = state.jerseys[state.jerseyView];
  $("jBaseColor").value = j.base;
  $("jAccentColor").value = j.accent;
  $("jTrimColor").value = j.trim;
  $("jTextColor").value = j.text;
  $("jPatternSelect").value = j.pattern;
  $("jWordmarkInput").value = j.wordmark;
  $("jNumberInput").value = j.number;
  $("jLogoPlaceSelect").value = j.logoPlace;
}

function readJerseyControlsFromUI() {
  const j = state.jerseys[state.jerseyView];
  j.base = $("jBaseColor").value;
  j.accent = $("jAccentColor").value;
  j.trim = $("jTrimColor").value;
  j.text = $("jTextColor").value;
  j.pattern = $("jPatternSelect").value;
  j.wordmark = $("jWordmarkInput").value.toUpperCase();
  j.number = $("jNumberInput").value;
  j.logoPlace = $("jLogoPlaceSelect").value;
  drawJerseyCanvas();
}

function drawJerseyCanvas(viewOverride = null) {
  const canvas = $("jerseyCanvas");
  if (!canvas) return;
  const ctx = canvas.getContext("2d");
  const W = canvas.width;
  const H = canvas.height;
  const j = state.jerseys[viewOverride || state.jerseyView];

  ctx.clearRect(0, 0, W, H);
  // Subtle stadium vignette
  const bg = ctx.createRadialGradient(W / 2, H * 0.35, 30, W / 2, H * 0.45, 340);
  bg.addColorStop(0, "#1f2c44");
  bg.addColorStop(1, "#0a0f18");
  ctx.fillStyle = bg;
  ctx.fillRect(0, 0, W, H);

  // Label badge
  ctx.fillStyle = "rgba(255,255,255,0.65)";
  ctx.font = "bold 12px Segoe UI, sans-serif";
  ctx.textAlign = "left";
  ctx.fillText((viewOverride || state.jerseyView).toUpperCase() + " UNIFORM", 16, 26);

  // Jersey Torso Path
  const drawTorsoPath = () => {
    ctx.beginPath();
    ctx.moveTo(148, 42); // left shoulder outer
    ctx.lineTo(188, 42); // left neck
    ctx.quadraticCurveTo(230, 108, 272, 42); // V-neck curve
    ctx.lineTo(312, 42); // right shoulder outer
    ctx.quadraticCurveTo(316, 128, 348, 152); // right armhole
    ctx.lineTo(340, 326); // right hem
    ctx.lineTo(120, 326); // left hem
    ctx.lineTo(112, 152); // left armhole bottom
    ctx.quadraticCurveTo(144, 128, 148, 42);
    ctx.closePath();
  };

  // Fill jersey base & clip patterns inside torso
  ctx.save();
  drawTorsoPath();
  ctx.fillStyle = j.base;
  ctx.fill();
  ctx.clip();

  if (j.pattern === "side_panels") {
    ctx.fillStyle = j.accent;
    ctx.fillRect(108, 142, 34, 190);
    ctx.fillRect(318, 142, 34, 190);
    ctx.fillStyle = j.trim;
    ctx.fillRect(142, 142, 5, 190);
    ctx.fillRect(313, 142, 5, 190);
  } else if (j.pattern === "pinstripes") {
    ctx.fillStyle = j.accent;
    ctx.globalAlpha = 0.45;
    for (let x = 122; x <= 340; x += 14) {
      ctx.fillRect(x, 38, 2.5, 295);
    }
    ctx.globalAlpha = 1;
  } else if (j.pattern === "chest_band") {
    ctx.fillStyle = j.accent;
    ctx.fillRect(108, 118, 250, 56);
    ctx.fillStyle = j.trim;
    ctx.fillRect(108, 114, 250, 5);
    ctx.fillRect(108, 174, 250, 5);
  } else if (j.pattern === "chevron") {
    ctx.fillStyle = j.accent;
    ctx.beginPath();
    ctx.moveTo(108, 128);
    ctx.lineTo(230, 192);
    ctx.lineTo(352, 128);
    ctx.lineTo(352, 162);
    ctx.lineTo(230, 226);
    ctx.lineTo(108, 162);
    ctx.closePath();
    ctx.fill();
    ctx.strokeStyle = j.trim;
    ctx.lineWidth = 4;
    ctx.stroke();
  }

  // Soft fabric shading overlay
  const shade = ctx.createLinearGradient(112, 0, 348, 0);
  shade.addColorStop(0, "rgba(0,0,0,0.22)");
  shade.addColorStop(0.25, "rgba(255,255,255,0.06)");
  shade.addColorStop(0.75, "rgba(255,255,255,0.04)");
  shade.addColorStop(1, "rgba(0,0,0,0.24)");
  ctx.fillStyle = shade;
  ctx.fillRect(108, 38, 250, 295);
  ctx.restore();

  // Jersey Collar & Armhole Trim
  ctx.save();
  drawTorsoPath();
  ctx.strokeStyle = "rgba(0,0,0,0.35)";
  ctx.lineWidth = 2;
  ctx.stroke();

  ctx.strokeStyle = j.trim;
  ctx.lineWidth = 7;
  ctx.beginPath();
  ctx.moveTo(186, 43);
  ctx.quadraticCurveTo(230, 111, 274, 43);
  ctx.stroke();
  ctx.lineWidth = 6;
  ctx.beginPath();
  ctx.moveTo(148, 43);
  ctx.quadraticCurveTo(144, 128, 114, 152);
  ctx.stroke();
  ctx.beginPath();
  ctx.moveTo(312, 43);
  ctx.quadraticCurveTo(316, 128, 346, 152);
  ctx.stroke();
  ctx.restore();

  // Chest Wordmark & Number
  ctx.save();
  ctx.textAlign = "center";
  ctx.textBaseline = "middle";
  const word = j.wordmark || "TEAM";
  ctx.font = `900 ${word.length > 9 ? 22 : 28}px Impact, "Arial Black", sans-serif`;
  ctx.lineWidth = 4;
  ctx.strokeStyle = j.trim;
  ctx.strokeText(word, 230, 146);
  ctx.fillStyle = j.text;
  ctx.fillText(word, 230, 146);

  if (state.teamLogoImgObj && j.logoPlace === "chest_center") {
    ctx.drawImage(state.teamLogoImgObj, 200, 174, 60, 60);
    ctx.font = '900 54px Impact, "Arial Black", sans-serif';
    ctx.lineWidth = 4;
    ctx.strokeStyle = j.trim;
    ctx.strokeText(j.number || "23", 230, 274);
    ctx.fillStyle = j.text;
    ctx.fillText(j.number || "23", 230, 274);
  } else {
    if (state.teamLogoImgObj && j.logoPlace === "left_chest") {
      ctx.drawImage(state.teamLogoImgObj, 268, 92, 34, 34);
    }
    ctx.font = '900 76px Impact, "Arial Black", sans-serif';
    ctx.lineWidth = 5;
    ctx.strokeStyle = j.trim;
    ctx.strokeText(j.number || "23", 230, 235);
    ctx.fillStyle = j.text;
    ctx.fillText(j.number || "23", 230, 235);
  }
  ctx.restore();

  // Matching Shorts below jersey
  const drawShortsPath = () => {
    ctx.beginPath();
    ctx.moveTo(124, 342);
    ctx.lineTo(336, 342);
    ctx.lineTo(354, 492);
    ctx.lineTo(244, 492);
    ctx.lineTo(230, 428);
    ctx.lineTo(216, 492);
    ctx.lineTo(106, 492);
    ctx.closePath();
  };

  ctx.save();
  drawShortsPath();
  ctx.fillStyle = j.base;
  ctx.fill();
  ctx.clip();

  // Waistband
  ctx.fillStyle = j.accent;
  ctx.fillRect(100, 342, 260, 20);
  ctx.fillStyle = j.trim;
  ctx.fillRect(100, 362, 260, 5);

  if (j.pattern === "side_panels" || j.pattern === "chevron") {
    ctx.fillStyle = j.accent;
    ctx.fillRect(104, 367, 26, 130);
    ctx.fillRect(330, 367, 26, 130);
  } else if (j.pattern === "pinstripes") {
    ctx.fillStyle = j.accent;
    ctx.globalAlpha = 0.45;
    for (let x = 114; x <= 350; x += 14) {
      ctx.fillRect(x, 367, 2.5, 130);
    }
    ctx.globalAlpha = 1;
  }
  // Hem trim
  ctx.fillStyle = j.trim;
  ctx.fillRect(100, 484, 260, 8);
  ctx.restore();

  ctx.save();
  drawShortsPath();
  ctx.strokeStyle = "rgba(0,0,0,0.35)";
  ctx.lineWidth = 2;
  ctx.stroke();

  if (state.teamLogoImgObj && j.logoPlace !== "none") {
    ctx.drawImage(state.teamLogoImgObj, 294, 422, 34, 34);
    ctx.drawImage(state.teamLogoImgObj, 132, 422, 34, 34);
  }
  ctx.restore();
}

function handleLogoUpload(file) {
  if (!file) return;
  const reader = new FileReader();
  reader.onload = () => {
    state.teamLogoDataUrl = reader.result;
    $("teamLogoThumb").src = reader.result;
    $("teamLogoThumb").style.display = "block";
    $("logoDropInner").style.display = "none";
    const img = new Image();
    img.onload = () => {
      state.teamLogoImgObj = img;
      drawJerseyCanvas();
    };
    img.src = reader.result;
  };
  reader.readAsDataURL(file);
}

async function saveTeamDesignAssets() {
  const tid = state.teamDetails ? state.teamDetails.tid : 34;
  const curView = state.jerseyView;
  drawJerseyCanvas("home");
  const homePng = $("jerseyCanvas").toDataURL("image/png");
  drawJerseyCanvas("away");
  const awayPng = $("jerseyCanvas").toDataURL("image/png");
  drawJerseyCanvas(curView);

  try {
    const res = await fetch("/api/save-team-design", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        tid,
        logo_png: state.teamLogoDataUrl,
        home_jersey_png: homePng,
        away_jersey_png: awayPng,
      }),
    });
    const data = await res.json();
    if (!res.ok || data.error) throw new Error(data.error || "Save failed");
    $("designSaveNote").innerHTML = `✅ Saved designs to <code>${data.export_dir}</code> (${data.files.length} PNGs).`;
    showToast("Saved custom Logo & Home/Away Jersey PNGs!");
  } catch (err) {
    showToast("Design export failed: " + err.message);
  }
}

async function importTeamArtToGame() {
  if (!state.teamDetails) {
    showToast("Scan your game folder & roster first!");
    return;
  }
  const btn = $("importTeamArtBtn");
  const resBox = $("teamArtResultBox");
  btn.disabled = true;
  btn.textContent = "Packing Jerseys & Logos into NBA 2K14 (with Backups)...";
  resBox.style.display = "none";
  try {
    const res = await fetch("/api/import-team-art", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        game_dir: $("gameDirInput").value.trim(),
        ros_path: $("rosPathInput").value.trim(),
        tid: state.teamDetails.tid,
        art_id: state.teamDetails.art_id,
        city: $("tsCityInput").value.trim(),
        name: $("tsNameInput").value.trim(),
        abbr: $("tsAbbrInput").value.trim(),
        logo_png: state.teamLogoDataUrl || state.teamDetails.current_logo_png || null,
        home_design: state.jerseys.home,
        away_design: state.jerseys.away,
        patch_home: $("patchHomeCheck").checked,
        patch_away: $("patchAwayCheck").checked,
        patch_logos: $("patchLogosCheck").checked && Boolean(state.teamLogoDataUrl),
      }),
    });
    const data = await res.json();
    if (!res.ok || data.error) throw new Error(data.error || "Team art import failed");

    const lines = [];
    if (data.home_jersey) lines.push(`• Home Jersey patched: <code>${data.home_jersey.iff_path}</code>`);
    if (data.away_jersey) lines.push(`• Away Jersey patched: <code>${data.away_jersey.iff_path}</code>`);
    if (data.logos && data.logos.length > 0) {
      lines.push(`• Custom Logo patched into <strong>${data.logos.length}</strong> archive(s): ${data.logos.map((l) => `<code>${l.archive}</code> (${l.size})`).join(", ")}`);
    } else if ($("patchLogosCheck").checked && !state.teamLogoDataUrl) {
      lines.push(`• Logo archives skipped (upload a custom PNG logo to replace the team logo).`);
    }
    if (data.warnings && data.warnings.length > 0) {
      lines.push(`• Note: ${data.warnings.join(" ")}`);
    }

    resBox.className = "result-box result-ok";
    resBox.innerHTML = `<strong>✅ Imported Custom Team Art into NBA 2K14!</strong><br/>${lines.join("<br/>")}<br/><small style="color:#bbf7d0;">Safety backups were created automatically next to every patched file.</small>`;
    resBox.style.display = "block";
    showToast("Jerseys & Logos imported into NBA 2K14!");
  } catch (err) {
    resBox.className = "result-box result-err";
    resBox.innerHTML = `<strong>❌ Team Art Import Failed:</strong> ${err.message}`;
    resBox.style.display = "block";
  } finally {
    btn.disabled = false;
    btn.textContent = "🏀 IMPORT LOGO & JERSEYS TO NBA 2K14";
  }
}

// =========================================================================
// FACE STUDIO CANVAS & PREVIEW
// =========================================================================

function syncFaceToggleStates() {
  const fullUv = $("fullUvModeCheck") ? $("fullUvModeCheck").checked : false;
  const stretchEl = $("autoStretchUvCheck");
  const stretchLbl = $("autoStretchLabel");
  if (stretchEl) stretchEl.disabled = fullUv;
  if (stretchLbl) stretchLbl.style.opacity = fullUv ? "0.48" : "1";
}

function getFaceParams() {
  const tattooMode = $("tattooModeSelect") ? $("tattooModeSelect").value : "auto";
  const hairStyle = $("hairStyleSelect") ? $("hairStyleSelect").value : ($("baldModeCheck").checked ? "bald" : "keep_base");
  return {
    front_scale_x: parseFloat($("frontScaleX").value),
    front_scale_y: parseFloat($("frontScaleY").value),
    front_offset_x: parseFloat($("frontOffX").value),
    front_offset_y: parseFloat($("frontOffY").value),
    front_rotation: parseFloat($("frontRot").value),
    warmth: parseFloat($("warmth").value),
    brightness: parseFloat($("brightness").value),
    contrast: parseFloat($("contrast").value),
    side_scale: parseFloat($("sideScale").value),
    side_blend: parseFloat($("sideBlend").value),
    side_offset_x: parseFloat($("sideOffX").value),
    side_offset_y: parseFloat($("sideOffY").value),
    side_facing_right: $("sideFacingRight").checked,
    auto_stretch_uv: $("autoStretchUvCheck") ? $("autoStretchUvCheck").checked : true,
    seamless_fix: $("seamlessFixCheck") ? $("seamlessFixCheck").checked : true,
    full_uv_mode: $("fullUvModeCheck").checked,
    fresh_normal_map: $("freshNormalMapCheck") ? $("freshNormalMapCheck").checked : true,
    bald_mode: hairStyle === "bald",
    hair_style: hairStyle,
    hair_color: state.hairColor || "#1f1c1a",
    hairline_offset: parseFloat($("hairlineOffset")?.value ?? "0"),
    recolor_3d_hair: Boolean($("recolor3dHairCheck")?.checked),
    hair_3d_brightness: parseFloat($("hair3dBrightness")?.value ?? "1.00"),
    remove_tattoos: tattooMode !== "off",
    tattoo_mode: tattooMode,
    body_brightness: parseFloat($("bodyBrightness")?.value ?? "1.00"),
    body_warmth: parseFloat($("bodyWarmth")?.value ?? "0.00"),
    body_contrast: parseFloat($("bodyContrast")?.value ?? "1.00"),
    body_saturation: parseFloat($("bodySaturation")?.value ?? "1.00"),
  };
}

function drawAlignCanvas() {
  const canvas = $("alignCanvas");
  const ctx = canvas.getContext("2d");
  ctx.clearRect(0, 0, 512, 512);
  ctx.fillStyle = "#0a0e16";
  ctx.fillRect(0, 0, 512, 512);

  if (state.frontImgObj) {
    const p = getFaceParams();
    const img = state.frontImgObj;
    let dw, dh, centerY;
    if (p.full_uv_mode) {
      dw = 512.0 * p.front_scale_x;
      dh = 512.0 * p.front_scale_y;
      centerY = 256;
    } else {
      const baseFit = 360.0 / Math.max(1, Math.min(img.width, img.height));
      dw = img.width * baseFit * p.front_scale_x;
      dh = img.height * baseFit * p.front_scale_y;
      centerY = 232;
    }
    ctx.save();
    ctx.translate(256 + p.front_offset_x, centerY + p.front_offset_y);
    ctx.rotate((p.front_rotation * Math.PI) / 180);
    ctx.drawImage(img, -dw / 2, -dh / 2, dw, dh);
    ctx.restore();
  }

  if ($("ghostOverlayCheck").checked) {
    if (state.baseGhostImgObj) {
      ctx.save();
      ctx.globalAlpha = state.frontImgObj ? 0.30 : 0.72;
      ctx.drawImage(state.baseGhostImgObj, 0, 0, 512, 512);
      ctx.restore();
    }
    ctx.save();
    ctx.lineWidth = 2;
    ctx.strokeStyle = "rgba(255,255,255,0.22)";
    ctx.setLineDash([5, 5]);
    ctx.beginPath();
    ctx.moveTo(255.5, 40); ctx.lineTo(255.5, 450);
    ctx.stroke();
    ctx.setLineDash([]);

    ctx.strokeStyle = "#38bdf8";
    for (const [ex, ey] of [[204.5, 184.5], [306.5, 184.5]]) {
      ctx.beginPath(); ctx.ellipse(ex, ey, 22, 13, 0, 0, Math.PI * 2); ctx.stroke();
      ctx.beginPath(); ctx.arc(ex, ey, 2.5, 0, Math.PI * 2); ctx.fillStyle = "#38bdf8"; ctx.fill();
    }
    ctx.strokeStyle = "#22c55e";
    ctx.beginPath();
    ctx.moveTo(234, 252); ctx.lineTo(276, 252);
    ctx.moveTo(255, 236); ctx.lineTo(255, 264);
    ctx.stroke();

    ctx.strokeStyle = "#facc15";
    ctx.beginPath(); ctx.ellipse(255, 294.5, 32, 13, 0, 0, Math.PI * 2); ctx.stroke();

    ctx.strokeStyle = "rgba(249,115,22,0.75)";
    ctx.beginPath(); ctx.ellipse(93.5, 218, 12, 26, 0, 0, Math.PI * 2); ctx.stroke();
    ctx.beginPath(); ctx.ellipse(416, 222, 12, 26, 0, 0, Math.PI * 2); ctx.stroke();

    ctx.strokeStyle = "rgba(255,255,255,0.28)";
    ctx.setLineDash([4, 4]);
    ctx.beginPath(); ctx.ellipse(256, 239, 136, 147, 0, 0, Math.PI * 2); ctx.stroke();
    ctx.restore();
  }
}

function setupCanvasInteraction() {
  const canvas = $("alignCanvas");
  canvas.addEventListener("pointerdown", (e) => {
    if (!state.frontImgObj) return;
    state.dragging = true;
    canvas.setPointerCapture(e.pointerId);
    const rect = canvas.getBoundingClientRect();
    state.dragStartX = (e.clientX - rect.left) * (512 / rect.width);
    state.dragStartY = (e.clientY - rect.top) * (512 / rect.height);
    state.dragOrigOffX = parseFloat($("frontOffX").value);
    state.dragOrigOffY = parseFloat($("frontOffY").value);
  });

  canvas.addEventListener("pointermove", (e) => {
    if (!state.dragging) return;
    const rect = canvas.getBoundingClientRect();
    const x = (e.clientX - rect.left) * (512 / rect.width);
    const y = (e.clientY - rect.top) * (512 / rect.height);
    const nx = Math.max(-180, Math.min(180, Math.round(state.dragOrigOffX + (x - state.dragStartX))));
    const ny = Math.max(-180, Math.min(180, Math.round(state.dragOrigOffY + (y - state.dragStartY))));
    $("frontOffX").value = nx;
    $("frontOffY").value = ny;
    $("valFrontOffX").textContent = nx;
    $("valFrontOffY").textContent = ny;
    drawAlignCanvas();
  });

  canvas.addEventListener("pointerup", () => { state.dragging = false; });

  canvas.addEventListener("wheel", (e) => {
    if (!state.frontImgObj) return;
    e.preventDefault();
    const delta = e.deltaY < 0 ? 0.04 : -0.04;
    const sx = Math.max(0.4, Math.min(2.4, parseFloat($("frontScaleX").value) + delta));
    const sy = Math.max(0.4, Math.min(2.4, parseFloat($("frontScaleY").value) + delta));
    $("frontScaleX").value = sx.toFixed(2);
    $("frontScaleY").value = sy.toFixed(2);
    $("valFrontScaleX").textContent = sx.toFixed(2);
    $("valFrontScaleY").textContent = sy.toFixed(2);
    drawAlignCanvas();
  }, { passive: false });
}

function handlePhotoUpload(file, kind) {
  if (!file) return;
  const reader = new FileReader();
  reader.onload = () => {
    const dataUrl = reader.result;
    if (kind === "front") {
      state.frontPhotoDataUrl = dataUrl;
      $("frontThumb").src = dataUrl;
      $("frontThumb").style.display = "block";
      $("frontDropInner").style.display = "none";
      const img = new Image();
      img.onload = () => {
        state.frontImgObj = img;
        drawAlignCanvas();
        generatePreview();
      };
      img.src = dataUrl;
    } else {
      state.sidePhotoDataUrl = dataUrl;
      $("sideThumb").src = dataUrl;
      $("sideThumb").style.display = "block";
      $("sideDropInner").style.display = "none";
      $("sideControlsBox").style.display = "block";
      if (state.frontPhotoDataUrl) generatePreview();
    }
  };
  reader.readAsDataURL(file);
}

async function generatePreview() {
  if (!state.frontPhotoDataUrl) {
    showToast("Upload a Front Face photo first!");
    return;
  }
  const btn = $("generatePreviewBtn");
  btn.disabled = true;
  btn.textContent = "Generating...";
  try {
    const res = await fetch("/api/preview-face", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        front_photo: state.frontPhotoDataUrl,
        side_photo: state.sidePhotoDataUrl,
        base_iff_path: $("baseIffSelect").value,
        body_donor_iff_path: $("bodyDonorIffSelect")?.value || "",
        face_params: getFaceParams(),
      }),
    });
    const data = await res.json();
    if (data.error) throw new Error(data.error);

    $("generatedDiffuseImg").src = data.preview_rgb;
    $("generatedDiffuseImg").style.display = "block";
    $("diffusePreviewBox").querySelector(".placeholder-text").style.display = "none";

    if (data.face_normal) {
      $("generatedNormalImg").src = data.face_normal;
      $("generatedNormalImg").style.display = "inline-block";
      $("normalEmpty").style.display = "none";
    }
    if (data.body_arms) {
      $("generatedBodyImg").src = data.body_arms;
      $("generatedBodyImg").style.display = "inline-block";
      $("bodyEmpty").style.display = "none";
    }
    if (data.hair_diffuse !== undefined) {
      updateHair3dPreview(data.hair_diffuse, Boolean(data.hair_diffuse), state.baseHairCount || (data.hair_diffuse ? 1 : 0));
    }
    if (data.recommended_skin_tone != null) {
      $("skinToneBadge").textContent = `Auto Skin Tone: ${data.recommended_skin_tone}`;
      $("skinToneSelect").value = String(data.recommended_skin_tone);
    }
    showToast("Cyberface textures generated!");
  } catch (err) {
    showToast("Preview failed: " + err.message);
  } finally {
    btn.disabled = false;
    btn.textContent = "Generate Cyberface Preview";
  }
}

async function runBodyOnlyAction(savePatch = false) {
  const cfId = parseInt($("cfIdInput")?.value || "0", 10);
  const btn = savePatch ? $("patchBodyOnlyBtn") : $("previewBodyOnlyBtn");
  const origText = btn ? btn.textContent : "";
  if (btn) {
    btn.disabled = true;
    btn.textContent = savePatch ? "Patching .iff..." : "Previewing...";
  }
  try {
    const res = await fetch(savePatch ? "/api/patch-body-only" : "/api/preview-body-only", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        game_dir: $("gameDirInput").value.trim(),
        cf_id: cfId,
        base_iff_path: $("baseIffSelect").value,
        body_donor_iff_path: $("bodyDonorIffSelect")?.value || "",
        face_params: getFaceParams(),
      }),
    });
    const data = await res.json();
    if (data.error) throw new Error(data.error);
    if (data.face_diffuse_rgb && !state.frontPhotoDataUrl) {
      $("generatedDiffuseImg").src = data.face_diffuse_rgb;
      $("generatedDiffuseImg").style.display = "block";
      $("diffusePreviewBox").querySelector(".placeholder-text").style.display = "none";
    }
    if (data.body_arms) {
      $("generatedBodyImg").src = data.body_arms;
      $("generatedBodyImg").style.display = "inline-block";
      $("bodyEmpty").style.display = "none";
    }
    if (savePatch) {
      showToast(`Patched body texture inside ${data.iff_name}!`);
    } else {
      showToast(`Body preview matched to ${data.iff_name}'s face!`);
    }
  } catch (err) {
    showToast((savePatch ? "Body patch failed: " : "Body preview failed: ") + err.message);
  } finally {
    if (btn) {
      btn.disabled = false;
      btn.textContent = origText;
    }
  }
}

function resetBodyControls(triggerRefresh = true) {
  if ($("tattooModeSelect")) $("tattooModeSelect").value = "auto";
  if ($("bodyDonorSearch")) $("bodyDonorSearch").value = "";
  renderBodyDonorDropdown("");
  if ($("bodyDonorIffSelect")) $("bodyDonorIffSelect").value = "";
  const bodyDefaults = [
    ["bodyBrightness", "valBodyBrightness", "1.00", "1.00"],
    ["bodyWarmth", "valBodyWarmth", "0", "0.00"],
    ["bodyContrast", "valBodyContrast", "1.00", "1.00"],
    ["bodySaturation", "valBodySaturation", "1.00", "1.00"],
  ];
  for (const [id, valId, val, label] of bodyDefaults) {
    if ($(id)) $(id).value = val;
    if ($(valId)) $(valId).textContent = label;
  }
  if (triggerRefresh && state.frontPhotoDataUrl) generatePreview();
}

function updateCfFilenamePreview() {
  const n = Math.max(1, Math.min(9999, parseInt($("cfIdInput").value || "9001", 10)));
  $("cfFilenamePreview").textContent = `png${String(n).padStart(4, "0")}.iff`;
}

function refreshImportSummary() {
  const list = $("importSummaryList");
  const name = `${$("firstNameInput").value.trim()} ${$("lastNameInput").value.trim()}`.trim();
  const hFt = $("heightFtInput").value;
  const hIn = $("heightInInput").value;
  const w = $("weightInput").value;
  const pos1 = state.config ? state.config.positions[parseInt($("pos1Select").value, 10)] : "SG";
  const cfId = parseInt($("cfIdInput").value || "9001", 10);
  const mode = getAssignMode();
  const updatingExisting = Boolean($("targetPidSelect").value);

  let teamText = "Free Agents";
  if (mode !== "free_agent") {
    const sel = $("teamSelect");
    const opt = sel.selectedOptions[0];
    teamText = opt ? opt.textContent : "Select a team";
    if (mode === "custom_team") {
      const c = $("customTeamCity").value.trim();
      const n = $("customTeamName").value.trim();
      if (c || n) teamText += ` → Renamed to "${`${c} ${n}`.trim()}"`;
    }
  }
  const baseOpt = $("baseIffSelect").selectedOptions[0];
  const baseName = baseOpt ? baseOpt.textContent : "Not selected";
  const animSummary = `Shot: ${state.animShooting.label.split(" (")[0]} | Moves: ${state.animMoves.label.split(" (")[0]} | Dunks: ${state.animDunks.label.split(" (")[0]}`;
  const sigNames = (state.signatureSkills || [])
    .map((id) => getSigSkillMeta(id)?.name)
    .filter(Boolean);
  const sigSummary = sigNames.length ? sigNames.join(", ") : "None";

  const handText = $("handSelect")?.value === "0" ? "Left-Handed" : "Right-Handed";
  const audioOpt = $("audioIdSelect")?.selectedOptions?.[0];
  const audioLabel = audioOpt ? audioOpt.textContent : "Silent (Jersey # Only)";
  const has3d = Boolean(state.mesh3d.hiheadObj || state.mesh3d.lowheadObj);
  const mesh3dText = state.mesh3d.hiheadObj && state.mesh3d.lowheadObj
    ? `Custom Hi-Res + Low-LOD .OBJ (${state.mesh3d.hiheadName})`
    : state.mesh3d.hiheadObj
      ? `Custom Hi-Res .OBJ (${state.mesh3d.hiheadName})${$("autoSyncLowheadCheck")?.checked ? " + Auto Low-LOD" : ""}`
      : state.mesh3d.lowheadObj
        ? `Custom In-Game LOD .OBJ (${state.mesh3d.lowheadName})`
        : "Using Base 3D Headshape";
  const rows = [
    ["Player", `${name} (#${$("jerseyInput").value}, ${pos1}, ${hFt}'${hIn}", ${w} lbs, ${handText})`],
    ["Announcer Voice", audioLabel],
    ["Estimated OVR", `${$("estOvr").textContent} (42 ratings + 58 tendencies)`],
    [`Badges (${sigNames.length}/5)`, sigSummary],
    ["Gear & Accessories", getGearSummary()],
    ["Signature Animations", animSummary],
    ["Photos Loaded", state.frontPhotoDataUrl ? `Front: ✓ Ready | Side: ${state.sidePhotoDataUrl ? "✓ Ready" : "Optional"}` : (has3d ? "Optional (keeping Base Player's skin with custom 3D head)" : (updatingExisting ? "Keeping existing cyberface (photo optional on update)" : "✗ Upload Front Photo or 3D .OBJ in Step 1"))],
    ["3D Head Model", mesh3dText],
    ["Base 3D Headshape", baseName],
    ["Cyberface File", `png${String(cfId).padStart(4, "0")}.iff`],
    ["Team Destination", teamText],
    ["Target Roster", $("rosPathInput").value.split(/[\\/]/).pop() || "Not set"],
  ];
  list.innerHTML = rows.map(([k, v]) => `<div class="summary-row"><span>${k}</span><strong>${v}</strong></div>`).join("");
}

async function runImport() {
  const updatingExisting = Boolean($("targetPidSelect").value);
  const has3d = Boolean(state.mesh3d.hiheadObj || state.mesh3d.lowheadObj);
  const recolorHair = Boolean($("recolor3dHairCheck")?.checked);
  if (!state.frontPhotoDataUrl && !has3d && !recolorHair && !updatingExisting) {
    showToast("Please upload a Front Face photo or a sculpted 3D .OBJ head in Step 1 first (or select an existing player to update)!");
    switchTab("face");
    return;
  }
  const btn = $("importBtn");
  const resBox = $("importResultBox");
  btn.disabled = true;
  btn.textContent = "Packing .iff & Updating .ROS (with Backup)...";
  resBox.style.display = "none";

  try {
    const mode = getAssignMode();
    const payload = {
      game_dir: $("gameDirInput").value.trim(),
      ros_path: $("rosPathInput").value.trim(),
      base_iff_path: $("baseIffSelect").value,
      body_donor_iff_path: $("bodyDonorIffSelect")?.value || "",
      cf_id: parseInt($("cfIdInput").value || "9001", 10),
      front_photo: state.frontPhotoDataUrl,
      side_photo: state.sidePhotoDataUrl,
      face_params: getFaceParams(),
      mesh_3d: has3d
        ? {
            hihead_obj: state.mesh3d.hiheadObj,
            lowhead_obj: state.mesh3d.lowheadObj,
            auto_sync_lowhead: Boolean($("autoSyncLowheadCheck")?.checked ?? true),
            recompute_normals: Boolean($("recomputeNormalsCheck")?.checked ?? true),
          }
        : null,
      player: {
        first_name: $("firstNameInput").value.trim() || "My",
        last_name: $("lastNameInput").value.trim() || "Player",
        jersey: parseInt($("jerseyInput").value || "23", 10),
        pos1: parseInt($("pos1Select").value, 10),
        pos2: parseInt($("pos2Select").value, 10),
        hand: parseInt($("handSelect")?.value ?? "1", 10),
        dunk_hand: parseInt($("dunkHandSelect")?.value ?? "1", 10),
        audio_id: parseInt($("audioIdSelect")?.value ?? "65535", 10),
        college_id: parseInt($("collegeSelect")?.value ?? "304", 10),
        make_rookie: Boolean($("makeRookieCheck")?.checked ?? true),
        draft_round: parseInt($("draftRoundSelect")?.value ?? "0", 10),
        draft_pick: parseInt($("draftPickInput")?.value ?? "0", 10),
        height_ft: parseInt($("heightFtInput").value, 10),
        height_in: parseInt($("heightInInput").value, 10),
        weight_lbs: parseFloat($("weightInput").value || "195"),
        skin_tone: parseInt($("skinToneSelect").value, 10),
        body_type: parseInt($("bodyTypeSelect").value, 10),
        muscle_tone: parseInt($("muscleToneSelect").value, 10),
        birth_year: parseInt($("birthYearInput").value || "1994", 10),
        birth_month: parseInt($("birthMonthInput").value || "6", 10),
        birth_day: parseInt($("birthDayInput").value || "15", 10),
        target_pid: $("targetPidSelect").value || null,
        ratings: state.ratings,
        tendencies: state.tendencies,
        signature_skills: state.signatureSkills,
        gear: state.gear,
        dunk_packages: state.dunksEditedManually ? state.dunkPackages : null,
        anim_shooting_pid: state.animShooting.pid,
        anim_moves_pid: state.animMoves.pid,
        anim_dunks_pid: state.animDunks.pid,
        copy_hotzones_pid: state.animHotZones.pid,
        assignment_mode: mode,
        team_id: mode === "free_agent" ? -1 : parseInt($("teamSelect").value, 10),
        make_starter: $("makeStarterCheck").checked,
        custom_team_city: $("customTeamCity").value.trim(),
        custom_team_name: $("customTeamName").value.trim(),
        custom_team_abbr: $("customTeamAbbr").value.trim(),
        custom_team_color1: mode === "custom_team" ? $("customTeamColor1").value : "",
        custom_team_color2: mode === "custom_team" ? $("customTeamColor2").value : "",
      },
    };

    const res = await fetch("/api/import", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    const data = await res.json();
    if (!res.ok || data.error) throw new Error(data.error || "Import failed");

    const meshLines = (data.mesh_3d?.applied || [])
      .map((m) => `${m.role === "hihead" ? "Hi-Res Head" : "In-Game LOD Head"} (${m.verts_updated.toLocaleString()} verts${m.auto_synced_from_hihead ? ", auto-synced" : ""})`)
      .join(" + ");
    resBox.className = "result-box result-ok";
    resBox.innerHTML = `
      <strong>✅ Imported into NBA 2K14 Successfully!</strong><br/>
      ${data.iff_path ? `• Cyberface created: <code>${data.iff_path}</code><br/>` : "• Cyberface preserved (updated ratings, tendencies, badges &amp; animations only)<br/>"}
      ${meshLines ? `• Custom 3D Mesh injected: <strong>${meshLines}</strong> (base player's .iff untouched!)<br/>` : ""}
      ${data.recolored_hair_count > 0 ? `• 3D Hair Texture recolored: <strong>${data.recolored_hair_count} texture(s)</strong> → <code>${escapeHtml(state.hairColor)}</code><br/>` : ""}
      • Roster updated: <code>${data.roster.saved_path}</code> (CRC32: <code>${data.roster.crc32}</code>)<br/>
      • Safety backup: <code>${data.roster.backup_path || "N/A"}</code><br/>
      • Player: <strong>${data.player.name}</strong> (PID ${data.player.pid}, CF #${data.player.cf_id}) → <strong>${data.player.team.label}</strong><br/><br/>
      <strong>How to play in NBA 2K14:</strong>
      <ol style="margin:6px 0 0 18px; padding:0;">
        ${data.next_steps.map((s) => `<li>${s}</li>`).join("")}
      </ol>
      <div style="margin-top:14px; display:flex; gap:10px; flex-wrap:wrap;">
        <button type="button" id="nextPlayerAfterImportBtn" class="btn btn-primary">➕ Create Another Player (Reset Form)</button>
      </div>
    `;
    resBox.style.display = "block";
    const nextBtn = $("nextPlayerAfterImportBtn");
    if (nextBtn) nextBtn.addEventListener("click", () => resetPlayerForm(true));
    showToast("Imported into NBA 2K14!");
    await scanFolders();
  } catch (err) {
    resBox.className = "result-box result-err";
    resBox.innerHTML = `<strong>❌ Import Failed:</strong> ${err.message}`;
    resBox.style.display = "block";
  } finally {
    btn.disabled = false;
    btn.textContent = "🏀 IMPORT PLAYER & CYBERFACE TO NBA 2K14";
  }
}

function resetPlayerForm(goToFaceTab = true) {
  // 1. Clear Tab 1 photos & previews
  state.frontPhotoDataUrl = null;
  state.frontImgObj = null;
  state.sidePhotoDataUrl = null;
  if ($("frontPhotoInput")) $("frontPhotoInput").value = "";
  if ($("sidePhotoInput")) $("sidePhotoInput").value = "";
  if ($("frontThumb")) { $("frontThumb").src = ""; $("frontThumb").style.display = "none"; }
  if ($("frontDropInner")) $("frontDropInner").style.display = "";
  if ($("sideThumb")) { $("sideThumb").src = ""; $("sideThumb").style.display = "none"; }
  if ($("sideDropInner")) $("sideDropInner").style.display = "";
  if ($("sideControlsBox")) $("sideControlsBox").style.display = "none";
  if ($("fullUvModeCheck")) $("fullUvModeCheck").checked = false;
  if ($("freshNormalMapCheck")) $("freshNormalMapCheck").checked = true;
  if ($("autoStretchUvCheck")) $("autoStretchUvCheck").checked = true;
  if ($("seamlessFixCheck")) $("seamlessFixCheck").checked = true;
  if ($("recolor3dHairCheck")) $("recolor3dHairCheck").checked = false;
  if ($("hair3dBrightness")) $("hair3dBrightness").value = "1.00";
  if ($("valHair3dBrightness")) $("valHair3dBrightness").textContent = "1.00";
  syncFaceToggleStates();
  syncHairPaintControls();

  // Reset alignment & tone sliders
  const sliderDefaults = [
    ["frontScaleX", "valFrontScaleX", "1.00", "1.00"],
    ["frontScaleY", "valFrontScaleY", "1.00", "1.00"],
    ["frontOffX", "valFrontOffX", "0", "0"],
    ["frontOffY", "valFrontOffY", "0", "0"],
    ["frontRot", "valFrontRot", "0", "0°"],
    ["warmth", "valWarmth", "0", "0.00"],
    ["brightness", "valBrightness", "1.00", "1.00"],
    ["contrast", "valContrast", "1.02", "1.02"],
    ["sideScale", "valSideScale", "1.00", "1.00"],
    ["sideBlend", "valSideBlend", "0.50", "50%"],
    ["sideOffX", "valSideOffX", "0", "0"],
    ["sideOffY", "valSideOffY", "0", "0"],
  ];
  for (const [id, valId, val, label] of sliderDefaults) {
    if ($(id)) $(id).value = val;
    if ($(valId)) $(valId).textContent = label;
  }
  resetBodyControls(false);

  // Clear generated face preview boxes
  if ($("generatedDiffuseImg")) { $("generatedDiffuseImg").src = ""; $("generatedDiffuseImg").style.display = "none"; }
  const diffPh = $("diffusePreviewBox")?.querySelector(".placeholder-text");
  if (diffPh) diffPh.style.display = "";
  if ($("generatedNormalImg")) { $("generatedNormalImg").src = ""; $("generatedNormalImg").style.display = "none"; }
  if ($("normalEmpty")) $("normalEmpty").style.display = "";
  if ($("generatedBodyImg")) { $("generatedBodyImg").src = ""; $("generatedBodyImg").style.display = "none"; }
  if ($("bodyEmpty")) $("bodyEmpty").style.display = "";
  if ($("skinToneBadge")) $("skinToneBadge").textContent = "Auto Skin Tone: —";
  clearObjSlot("hihead");
  clearObjSlot("lowhead");
  drawAlignCanvas();

  // 2. Reset Tab 2 bio, DNA search, ratings, tendencies, badges & animations
  $("firstNameInput").value = "";
  $("lastNameInput").value = "";
  $("jerseyInput").value = "1";
  $("pos1Select").value = "1";
  $("pos2Select").value = "2";
  $("heightFtInput").value = "6";
  $("heightInInput").value = "2";
  $("weightInput").value = "195";
  $("bodyTypeSelect").value = "1";
  $("muscleToneSelect").value = "1";
  $("skinToneSelect").value = "3";
  if ($("handSelect")) $("handSelect").value = "1";
  if ($("dunkHandSelect")) $("dunkHandSelect").value = "1";
  if ($("audioNameFilter")) $("audioNameFilter").value = "";
  renderAudioNamesDropdown("", 65535);
  if ($("collegeFilter")) $("collegeFilter").value = "";
  renderCollegesDropdown("", 304);
  if ($("makeRookieCheck")) $("makeRookieCheck").checked = true;
  if ($("draftRoundSelect")) $("draftRoundSelect").value = "0";
  if ($("draftPickInput")) { $("draftPickInput").value = "0"; $("draftPickInput").disabled = true; }
  state.selectedDnaPlayer = null;
  if ($("dnaSearchInput")) $("dnaSearchInput").value = "";
  if ($("dnaSearchResults")) $("dnaSearchResults").style.display = "none";
  if ($("copyDnaBtn")) $("copyDnaBtn").disabled = true;
  if ($("dnaSourceBadge")) $("dnaSourceBadge").textContent = "Template: Clean 2013 Rookie";
  state.animShooting = { pid: null, label: "Default (Clean Rookie)" };
  state.animMoves = { pid: null, label: "Default (Clean Rookie)" };
  state.animDunks = { pid: null, label: "Default (Clean Rookie)" };
  state.animHotZones = { pid: null, label: "Default (Clean Rookie)" };
  state.dunkPackages = [4, 12, 16, 13, 35, 25, 3, 23, 42, 36, 24, 34, 39, 47, 41];
  state.dunksEditedManually = false;
  renderDunkSlots();
  applyArchetype("all_around_star");
  applyTendencyPreset("all_around_star");
  applySigSkillPreset("all_around_star");
  applyGearPreset("clean");
  updateAnimLabels();

  // 3. Reset Tab 4 one-time fields while keeping your selected team & next CF ID
  $("targetPidSelect").value = "";
  if ($("loadExistingPlayerBtn")) $("loadExistingPlayerBtn").style.display = "none";
  $("customTeamCity").value = "";
  $("customTeamName").value = "";
  $("customTeamAbbr").value = "";
  if (state.scan?.next_cf_id) {
    $("cfIdInput").value = state.scan.next_cf_id;
    updateCfFilenamePreview();
  }
  $("importResultBox").style.display = "none";
  refreshImportSummary();

  if (goToFaceTab) switchTab("face");
  showToast(`Ready for a new player (CF #${$("cfIdInput").value})! Upload a photo in Step 1.`);
}

async function resetAllCustomPlayersToRookies() {
  const rosPath = $("rosPathInput").value.trim();
  if (!rosPath) {
    showToast("Select a .ROS roster file first!");
    return;
  }
  const stripSleeves = Boolean($("resetStripSleevesCheck")?.checked ?? true);
  const btn = $("resetCustomRookiesBtn");
  const origLabel = btn.textContent;
  btn.disabled = true;
  btn.textContent = "Resetting...";
  try {
    const res = await fetch("/api/reset-custom-rookies", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        ros_path: rosPath,
        strip_arm_sleeves: stripSleeves,
      }),
    });
    const data = await res.json();
    if (!res.ok || data.error) throw new Error(data.error || "Rookie reset failed");
    const cnt = data.reset?.count || 0;
    const names = (data.reset?.players || []).map((p) => p.name).slice(0, 5).join(", ");
    if (cnt === 0) {
      showToast("No existing custom players found in this roster yet.");
    } else {
      showToast(
        `Converted ${cnt} custom player${cnt === 1 ? "" : "s"} (${names}${cnt > 5 ? ", ..." : ""}) to 0-Years-Pro Rookies` +
        (stripSleeves ? " & stripped leftover arm sleeves!" : "!")
      );
    }
    await scanFolders();
  } catch (err) {
    showToast("Rookie reset failed: " + err.message);
  } finally {
    btn.disabled = false;
    btn.textContent = origLabel;
  }
}

async function repairRosterFile() {
  const rosPath = $("rosPathInput").value.trim();
  if (!rosPath) {
    showToast("Select a .ROS roster file first!");
    return;
  }
  const btn = $("repairRosBtn");
  btn.disabled = true;
  btn.textContent = "Repairing...";
  try {
    const res = await fetch("/api/repair-roster", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ ros_path: rosPath }),
    });
    const data = await res.json();
    if (!res.ok || data.error) throw new Error(data.error || "Repair failed");
    const rep = data.repaired || {};
    const total = (rep.fixed_player_headers || 0) + (rep.fixed_self_ids || 0) + (rep.fixed_teams || 0);
    if (total > 0) {
      showToast(`✅ Repaired .ROS! Fixed ${rep.fixed_player_headers || 0} player header(s), ${rep.fixed_self_ids || 0} ID(s), ${rep.fixed_teams || 0} team lineup(s).`);
    } else {
      showToast("✅ Roster .ROS verified clean & CRC32 updated!");
    }
    await scanFolders();
  } catch (err) {
    showToast("Repair failed: " + err.message);
  } finally {
    btn.disabled = false;
    btn.textContent = "🔧 Repair .ROS";
  }
}

function setupEventListeners() {
  $("scanBtn").addEventListener("click", scanFolders);
  $("repairRosBtn").addEventListener("click", repairRosterFile);
  $("newPlayerBtn").addEventListener("click", () => resetPlayerForm(true));
  $("rosQuickSelect").addEventListener("change", (e) => {
    $("rosPathInput").value = e.target.value;
    scanFolders();
  });
  $("baseIffFilter").addEventListener("input", async (e) => {
    const prev = $("baseIffSelect").value;
    renderBaseHeadshapesDropdown(e.target.value);
    const next = $("baseIffSelect").value;
    if (next && next !== prev) {
      await loadBaseGhost(next);
      if (state.frontPhotoDataUrl) generatePreview();
    }
  });
  $("baseIffSelect").addEventListener("change", async (e) => {
    await loadBaseGhost(e.target.value);
    if (state.frontPhotoDataUrl) generatePreview();
  });

  for (const id of ["autoStretchUvCheck", "seamlessFixCheck", "fullUvModeCheck", "freshNormalMapCheck", "baldModeCheck"]) {
    const el = $(id);
    if (!el) continue;
    el.addEventListener("change", () => {
      if (id === "fullUvModeCheck" && el.checked) {
        for (const [sid, vid, val, txt] of [
          ["frontScaleX", "valFrontScaleX", "1.00", "1.00"],
          ["frontScaleY", "valFrontScaleY", "1.00", "1.00"],
          ["frontOffX", "valFrontOffX", "0", "0"],
          ["frontOffY", "valFrontOffY", "0", "0"],
          ["frontRot", "valFrontRot", "0", "0°"],
        ]) {
          if ($(sid)) $(sid).value = val;
          if ($(vid)) $(vid).textContent = txt;
        }
      }
      if (id === "baldModeCheck" && $("hairStyleSelect")) {
        $("hairStyleSelect").value = el.checked ? "bald" : "keep_base";
        syncHairPaintControls();
      }
      syncFaceToggleStates();
      drawAlignCanvas();
      if (state.frontPhotoDataUrl) generatePreview();
    });
  }
  syncFaceToggleStates();

  if ($("tattooModeSelect")) {
    $("tattooModeSelect").addEventListener("change", () => {
      if (state.frontPhotoDataUrl) generatePreview();
      else if ($("generatedBodyImg")?.style.display !== "none") runBodyOnlyAction(false);
    });
  }
  if ($("bodyDonorSearch")) {
    $("bodyDonorSearch").addEventListener("input", (e) => {
      renderBodyDonorDropdown(e.target.value);
    });
  }
  if ($("bodyDonorIffSelect")) {
    $("bodyDonorIffSelect").addEventListener("change", () => {
      if (state.frontPhotoDataUrl) generatePreview();
      else if ($("generatedBodyImg")?.style.display !== "none") runBodyOnlyAction(false);
    });
  }
  if ($("resetBodyBtn")) {
    $("resetBodyBtn").addEventListener("click", () => {
      resetBodyControls(true);
      if (!state.frontPhotoDataUrl && $("generatedBodyImg")?.style.display !== "none") {
        runBodyOnlyAction(false);
      }
      showToast("Body texture controls reset to defaults.");
    });
  }
  if ($("previewBodyOnlyBtn")) {
    $("previewBodyOnlyBtn").addEventListener("click", () => runBodyOnlyAction(false));
  }
  if ($("patchBodyOnlyBtn")) {
    $("patchBodyOnlyBtn").addEventListener("click", () => runBodyOnlyAction(true));
  }

  $("frontPhotoInput").addEventListener("change", (e) => handlePhotoUpload(e.target.files[0], "front"));
  $("sidePhotoInput").addEventListener("change", (e) => handlePhotoUpload(e.target.files[0], "side"));

  for (const [boxId, kind] of [["frontDrop", "front"], ["sideDrop", "side"]]) {
    const box = $(boxId);
    box.addEventListener("dragover", (e) => { e.preventDefault(); box.style.borderColor = "#38bdf8"; });
    box.addEventListener("dragleave", () => { box.style.borderColor = ""; });
    box.addEventListener("drop", (e) => {
      e.preventDefault();
      box.style.borderColor = "";
      if (e.dataTransfer.files && e.dataTransfer.files[0]) {
        handlePhotoUpload(e.dataTransfer.files[0], kind);
      }
    });
  }

  const sliderBindings = [
    ["frontScaleX", "valFrontScaleX", (v) => Number(v).toFixed(2), true],
    ["frontScaleY", "valFrontScaleY", (v) => Number(v).toFixed(2), true],
    ["frontOffX", "valFrontOffX", (v) => v, true],
    ["frontOffY", "valFrontOffY", (v) => v, true],
    ["frontRot", "valFrontRot", (v) => `${v}°`, true],
    ["warmth", "valWarmth", (v) => Number(v).toFixed(2), false],
    ["brightness", "valBrightness", (v) => Number(v).toFixed(2), false],
    ["contrast", "valContrast", (v) => Number(v).toFixed(2), false],
    ["sideScale", "valSideScale", (v) => Number(v).toFixed(2), false],
    ["sideBlend", "valSideBlend", (v) => `${Math.round(Number(v) * 100)}%`, false],
    ["sideOffX", "valSideOffX", (v) => v, false],
    ["sideOffY", "valSideOffY", (v) => v, false],
    ["bodyBrightness", "valBodyBrightness", (v) => Number(v).toFixed(2), false],
    ["bodyWarmth", "valBodyWarmth", (v) => Number(v).toFixed(2), false],
    ["bodyContrast", "valBodyContrast", (v) => Number(v).toFixed(2), false],
    ["bodySaturation", "valBodySaturation", (v) => Number(v).toFixed(2), false],
  ];
  for (const [id, valId, fmt, redraw] of sliderBindings) {
    const el = $(id);
    if (!el) continue;
    el.addEventListener("input", (e) => {
      $(valId).textContent = fmt(e.target.value);
      if (redraw) drawAlignCanvas();
    });
  }
  for (const id of ["bodyBrightness", "bodyWarmth", "bodyContrast", "bodySaturation"]) {
    const el = $(id);
    if (!el) continue;
    el.addEventListener("change", () => {
      if (state.frontPhotoDataUrl) generatePreview();
      else if ($("generatedBodyImg")?.style.display !== "none") runBodyOnlyAction(false);
    });
  }

  $("ghostOverlayCheck").addEventListener("change", drawAlignCanvas);
  $("resetAlignBtn").addEventListener("click", () => {
    $("frontScaleX").value = "1.00"; $("valFrontScaleX").textContent = "1.00";
    $("frontScaleY").value = "1.00"; $("valFrontScaleY").textContent = "1.00";
    $("frontOffX").value = "0"; $("valFrontOffX").textContent = "0";
    $("frontOffY").value = "0"; $("valFrontOffY").textContent = "0";
    $("frontRot").value = "0"; $("valFrontRot").textContent = "0°";
    $("warmth").value = "0"; $("valWarmth").textContent = "0.00";
    $("brightness").value = "1.00"; $("valBrightness").textContent = "1.00";
    $("contrast").value = "1.02"; $("valContrast").textContent = "1.02";
    drawAlignCanvas();
  });

  $("generatePreviewBtn").addEventListener("click", generatePreview);

  // Archetype & Tendency presets
  document.querySelectorAll(".btn-chip[data-preset]").forEach((btn) => {
    btn.addEventListener("click", () => {
      applyArchetype(btn.dataset.preset);
      showToast(`Applied ${btn.textContent} attribute archetype`);
    });
  });
  document.querySelectorAll(".btn-chip[data-tend-preset]").forEach((btn) => {
    btn.addEventListener("click", () => {
      applyTendencyPreset(btn.dataset.tendPreset);
      showToast(`Applied ${btn.textContent} tendency preset`);
    });
  });
  document.querySelectorAll(".btn-chip[data-sig-preset]").forEach((btn) => {
    btn.addEventListener("click", () => {
      applySigSkillPreset(btn.dataset.sigPreset);
      showToast(`Equipped ${btn.textContent} Signature Skills!`);
    });
  });
  if ($("clearSigSkillsBtn")) {
    $("clearSigSkillsBtn").addEventListener("click", () => {
      state.signatureSkills = [];
      renderSigSkillsUI();
      showToast("Cleared all 5 Signature Skill slots");
    });
  }
  document.querySelectorAll(".btn-chip[data-gear-preset]").forEach((btn) => {
    btn.addEventListener("click", () => {
      applyGearPreset(btn.dataset.gearPreset);
      showToast(`Equipped ${btn.textContent} gear preset!`);
    });
  });

  // Player DNA Search & Copy
  $("dnaSearchInput").addEventListener("input", (e) => {
    state.selectedDnaPlayer = null;
    $("copyDnaBtn").disabled = true;
    renderDnaSearchDropdown(e.target.value);
  });
  $("dnaSearchInput").addEventListener("focus", (e) => renderDnaSearchDropdown(e.target.value));
  document.addEventListener("click", (e) => {
    if (!e.target.closest(".dna-search-wrap")) {
      $("dnaSearchResults").style.display = "none";
      $("teamAddPlayerResults").style.display = "none";
    }
  });
  $("copyDnaBtn").addEventListener("click", copySelectedPlayerDna);

  // Existing Custom Player loader
  $("targetPidSelect").addEventListener("change", () => {
    $("loadExistingPlayerBtn").style.display = $("targetPidSelect").value ? "inline-block" : "none";
    refreshImportSummary();
  });
  $("loadExistingPlayerBtn").addEventListener("click", loadExistingCustomPlayer);

  // Reset individual animation slots
  $("clearAnimShootingBtn").addEventListener("click", () => { state.animShooting = { pid: null, label: "Default (Kobe Bryant)" }; updateAnimLabels(); });
  $("clearAnimMovesBtn").addEventListener("click", () => { state.animMoves = { pid: null, label: "Default (Kobe Bryant)" }; updateAnimLabels(); });
  $("clearAnimDunksBtn").addEventListener("click", () => { state.animDunks = { pid: null, label: "Default (Kobe Bryant)" }; state.dunksEditedManually = false; updateAnimLabels(); });
  $("clearAnimHotZonesBtn").addEventListener("click", () => { state.animHotZones = { pid: null, label: "Default (Kobe Bryant)" }; updateAnimLabels(); });

  // Team Studio listeners
  $("teamStudioSelect").addEventListener("change", (e) => loadTeamStudioDetails(parseInt(e.target.value, 10)));
  $("tsColor1Input").addEventListener("input", (e) => { $("tsColor1Hex").value = e.target.value; });
  $("tsColor1Hex").addEventListener("input", (e) => { if (/^#[0-9a-f]{6}$/i.test(e.target.value)) $("tsColor1Input").value = e.target.value; });
  $("tsColor2Input").addEventListener("input", (e) => { $("tsColor2Hex").value = e.target.value; });
  $("tsColor2Hex").addEventListener("input", (e) => { if (/^#[0-9a-f]{6}$/i.test(e.target.value)) $("tsColor2Input").value = e.target.value; });
  $("teamAddPlayerSearch").addEventListener("input", (e) => renderTeamAddPlayerDropdown(e.target.value));
  $("saveTeamBtn").addEventListener("click", saveTeamStudioChanges);

  // Jersey & Logo Designer listeners
  $("teamLogoInput").addEventListener("change", (e) => handleLogoUpload(e.target.files[0]));
  $("jerseyViewHome").addEventListener("click", () => {
    state.jerseyView = "home";
    $("jerseyViewHome").classList.add("active");
    $("jerseyViewAway").classList.remove("active");
    loadJerseyControlsToUI();
    drawJerseyCanvas();
  });
  $("jerseyViewAway").addEventListener("click", () => {
    state.jerseyView = "away";
    $("jerseyViewAway").classList.add("active");
    $("jerseyViewHome").classList.remove("active");
    loadJerseyControlsToUI();
    drawJerseyCanvas();
  });
  for (const id of ["jBaseColor", "jAccentColor", "jTrimColor", "jTextColor", "jPatternSelect", "jWordmarkInput", "jNumberInput", "jLogoPlaceSelect"]) {
    $(id).addEventListener("input", readJerseyControlsFromUI);
    $(id).addEventListener("change", readJerseyControlsFromUI);
  }
  $("syncTeamColorsBtn").addEventListener("click", () => syncJerseyWithTeamColors(true));
  $("saveTeamDesignBtn").addEventListener("click", saveTeamDesignAssets);
  $("importTeamArtBtn").addEventListener("click", importTeamArtToGame);
  const logoDrop = $("logoDrop");
  logoDrop.addEventListener("dragover", (e) => { e.preventDefault(); logoDrop.style.borderColor = "#38bdf8"; });
  logoDrop.addEventListener("dragleave", () => { logoDrop.style.borderColor = ""; });
  logoDrop.addEventListener("drop", (e) => {
    e.preventDefault();
    logoDrop.style.borderColor = "";
    if (e.dataTransfer.files && e.dataTransfer.files[0]) handleLogoUpload(e.dataTransfer.files[0]);
  });

  // Import Tab listeners
  document.querySelectorAll(".mode-card").forEach((card) => {
    card.addEventListener("click", () => {
      document.querySelectorAll(".mode-card").forEach((c) => c.classList.remove("selected"));
      card.classList.add("selected");
      card.querySelector("input").checked = true;
      populateTeamsDropdown();
    });
  });

  $("teamSelect").addEventListener("change", () => {
    const opt = $("teamSelect").selectedOptions[0];
    if (opt && opt.dataset.c1) $("customTeamColor1").value = opt.dataset.c1;
    if (opt && opt.dataset.c2) $("customTeamColor2").value = opt.dataset.c2;
    refreshImportSummary();
  });

  $("cfIdInput").addEventListener("input", () => { updateCfFilenamePreview(); refreshImportSummary(); });
  if ($("handSelect")) {
    $("handSelect").addEventListener("change", () => {
      if ($("dunkHandSelect") && $("dunkHandSelect").value !== "2") {
        $("dunkHandSelect").value = $("handSelect").value;
      }
      refreshImportSummary();
    });
  }
  if ($("audioNameFilter")) {
    $("audioNameFilter").addEventListener("input", (e) => {
      renderAudioNamesDropdown(e.target.value);
      refreshImportSummary();
    });
  }
  if ($("audioIdSelect")) {
    $("audioIdSelect").addEventListener("change", refreshImportSummary);
  }
  if ($("collegeFilter")) {
    $("collegeFilter").addEventListener("input", (e) => {
      renderCollegesDropdown(e.target.value);
      refreshImportSummary();
    });
  }
  if ($("collegeSelect")) {
    $("collegeSelect").addEventListener("change", refreshImportSummary);
  }
  if ($("draftRoundSelect")) {
    $("draftRoundSelect").addEventListener("change", () => {
      const dr = parseInt($("draftRoundSelect").value || "0", 10);
      const pickInp = $("draftPickInput");
      if (pickInp) {
        pickInp.disabled = dr === 0;
        if (dr === 0) pickInp.value = "0";
        else if (parseInt(pickInp.value || "0", 10) < 1) pickInp.value = "1";
      }
      refreshImportSummary();
    });
  }
  if ($("makeRookieCheck")) {
    $("makeRookieCheck").addEventListener("change", () => {
      const row = $("rookieDraftRow");
      if (row) row.style.opacity = $("makeRookieCheck").checked ? "1" : "0.45";
      refreshImportSummary();
    });
  }
  if ($("resetCustomRookiesBtn")) {
    $("resetCustomRookiesBtn").addEventListener("click", resetAllCustomPlayersToRookies);
  }
  if ($("export3dZipBtn")) {
    $("export3dZipBtn").addEventListener("click", export3dPackForBlender);
  }
  if ($("hiheadObjInput")) {
    $("hiheadObjInput").addEventListener("change", (e) => handleObjFileUpload("hihead", e.target.files?.[0]));
  }
  if ($("lowheadObjInput")) {
    $("lowheadObjInput").addEventListener("change", (e) => handleObjFileUpload("lowhead", e.target.files?.[0]));
  }
  if ($("clearHiheadObjBtn")) {
    $("clearHiheadObjBtn").addEventListener("click", () => clearObjSlot("hihead"));
  }
  if ($("clearLowheadObjBtn")) {
    $("clearLowheadObjBtn").addEventListener("click", () => clearObjSlot("lowhead"));
  }
  if ($("autoSyncLowheadCheck")) {
    $("autoSyncLowheadCheck").addEventListener("change", () => {
      updateMesh3dUI();
      refreshImportSummary();
    });
  }
  for (const id of ["customTeamCity", "customTeamName", "customTeamAbbr", "firstNameInput", "lastNameInput", "jerseyInput", "pos1Select", "heightFtInput", "heightInInput", "weightInput"]) {
    $(id).addEventListener("input", refreshImportSummary);
    $(id).addEventListener("change", refreshImportSummary);
  }

  $("importBtn").addEventListener("click", runImport);
}

// ============================================================================
// SIDEBAR WORKSPACE NAVIGATION & JUKEBOX / SOUNDTRACK STUDIO
// ============================================================================

function formatDuration(sec) {
  const s = Math.max(0, Math.round(Number(sec) || 0));
  const m = Math.floor(s / 60);
  const rem = s % 60;
  return `${m}:${String(rem).padStart(2, "0")}`;
}

function escapeHtml(str) {
  return String(str ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function uint8ToBase64(bytes) {
  const chunkSize = 0x8000;
  let binary = "";
  for (let i = 0; i < bytes.length; i += chunkSize) {
    const slice = bytes.subarray(i, Math.min(i + chunkSize, bytes.length));
    binary += String.fromCharCode.apply(null, slice);
  }
  return btoa(binary);
}

function encodeAudioBufferToWavBytes(audioBuffer) {
  const numChannels = 2;
  const sampleRate = audioBuffer.sampleRate;
  const length = audioBuffer.length;
  const ch0 = audioBuffer.getChannelData(0);
  const ch1 = audioBuffer.numberOfChannels > 1 ? audioBuffer.getChannelData(1) : ch0;

  const dataBytes = length * numChannels * 2;
  const buffer = new ArrayBuffer(44 + dataBytes);
  const view = new DataView(buffer);

  const writeStr = (off, str) => {
    for (let i = 0; i < str.length; i++) view.setUint8(off + i, str.charCodeAt(i));
  };

  writeStr(0, "RIFF");
  view.setUint32(4, 36 + dataBytes, true);
  writeStr(8, "WAVE");
  writeStr(12, "fmt ");
  view.setUint32(16, 16, true);
  view.setUint16(20, 1, true); // PCM
  view.setUint16(22, numChannels, true);
  view.setUint32(24, sampleRate, true);
  view.setUint32(28, sampleRate * numChannels * 2, true);
  view.setUint16(32, numChannels * 2, true);
  view.setUint16(34, 16, true);
  writeStr(36, "data");
  view.setUint32(40, dataBytes, true);

  let offset = 44;
  for (let i = 0; i < length; i++) {
    const sL = Math.max(-1, Math.min(1, ch0[i]));
    const sR = Math.max(-1, Math.min(1, ch1[i]));
    view.setInt16(offset, sL < 0 ? sL * 0x8000 : sL * 0x7fff, true);
    view.setInt16(offset + 2, sR < 0 ? sR * 0x8000 : sR * 0x7fff, true);
    offset += 4;
  }
  return new Uint8Array(buffer);
}

async function decodeAudioFileTo44100StereoWav(file, targetSampleRate = 44100) {
  const arrBuf = await file.arrayBuffer();
  const AudioCtx = window.AudioContext || window.webkitAudioContext;
  const OfflineCtx = window.OfflineAudioContext || window.webkitOfflineAudioContext;
  if (!AudioCtx || !OfflineCtx) return { wavBytes: null, durationSec: null };

  const ctx = new AudioCtx();
  try {
    const decoded = await ctx.decodeAudioData(arrBuf.slice(0));
    const durationSec = decoded.duration;
    const targetFrames = Math.max(1, Math.ceil(durationSec * targetSampleRate));
    const offline = new OfflineCtx(2, targetFrames, targetSampleRate);
    const src = offline.createBufferSource();
    src.buffer = decoded;
    src.connect(offline.destination);
    src.start(0);
    const rendered = await offline.startRendering();
    const wavBytes = encodeAudioBufferToWavBytes(rendered);
    return { wavBytes, durationSec };
  } finally {
    try { await ctx.close(); } catch (_) {}
  }
}

function switchWorkspacePage(pageName) {
  state.activePage = pageName;
  document.querySelectorAll(".sidebar-nav-btn[data-page]").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.page === pageName);
  });
  document.querySelectorAll(".studio-page").forEach((pg) => {
    pg.classList.toggle("active", pg.id === `page-${pageName}`);
  });

  // Keep game directory input synced between both workspaces
  if (pageName === "jukebox") {
    if ($("gameDirInput") && $("jbGameDirInput") && $("gameDirInput").value.trim()) {
      $("jbGameDirInput").value = $("gameDirInput").value.trim();
    }
    if (!state.jukebox) {
      scanJukebox();
    }
  } else if (pageName === "roster") {
    if ($("jbGameDirInput") && $("gameDirInput") && $("jbGameDirInput").value.trim()) {
      $("gameDirInput").value = $("jbGameDirInput").value.trim();
    }
  }
}

function getJukeboxGameDir() {
  return ($("jbGameDirInput")?.value || $("gameDirInput")?.value || "").trim();
}

function setJukeboxError(msg) {
  const box = $("jbErrorBox");
  if (!box) return;
  if (!msg) {
    box.style.display = "none";
    box.innerHTML = "";
    return;
  }
  box.style.display = "block";
  box.className = "result-box err";
  box.innerHTML = `<strong>⚠️ Jukebox Notice:</strong> ${escapeHtml(msg)}`;
}

async function scanJukebox() {
  const btn = $("jbScanBtn");
  const gameDir = getJukeboxGameDir();
  if (btn) {
    btn.disabled = true;
    btn.textContent = "Scanning...";
  }
  setJukeboxError("");
  try {
    const res = await fetch("/api/jukebox/scan", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ game_dir: gameDir }),
    });
    const data = await res.json();
    if (!res.ok) {
      setJukeboxError(data.error || "Failed to scan jukeboxmusic.bin.");
      return;
    }
    applyJukeboxState(data);
  } catch (err) {
    setJukeboxError(String(err));
  } finally {
    if (btn) {
      btn.disabled = false;
      btn.textContent = "🔄 Scan Jukebox";
    }
  }
}

function applyJukeboxState(data) {
  state.jukebox = data;

  const pillBin = $("jbPillBin");
  const pillCounts = $("jbPillCounts");
  const pillTool = $("jbPillTool");
  const sidebarBadge = $("sidebarJukeboxBadge");
  const banner = $("jbToolBanner");
  const bannerText = $("jbToolBannerText");

  if (!data.found) {
    if (pillBin) {
      pillBin.className = "pill pill-err";
      pillBin.textContent = "jukeboxmusic.bin: Not found";
    }
    if (pillCounts) {
      pillCounts.className = "pill pill-muted";
      pillCounts.textContent = "0 Active · 0 Hidden";
    }
    setJukeboxError(data.error || "jukeboxmusic.bin was not found in your NBA 2K14 folder.");
  } else {
    setJukeboxError("");
    const s = data.summary || {};
    if (pillBin) {
      pillBin.className = "pill pill-ok";
      pillBin.textContent = `jukeboxmusic.bin: ${s.total_slots || 0} slots (${data.bin_size_mb} MB)`;
    }
    if (pillCounts) {
      pillCounts.className = "pill pill-ok";
      pillCounts.textContent = `${s.active_slots || 0} Active · ${s.custom_slots || 0} Custom · ${s.hidden_slots || 0} Hidden`;
    }
    if (sidebarBadge) {
      sidebarBadge.style.display = "inline-block";
      sidebarBadge.textContent = `${s.active_slots || 0}/${s.total_slots || 0}`;
    }
  }

  const tools = data.tools || {};
  const encName = tools.encoder_name || "xWMA Encoder";
  if (pillTool) {
    if (tools.has_xwma_encode) {
      pillTool.className = "pill pill-ok";
      pillTool.textContent = `Encoder: ${encName} Ready`;
    } else {
      pillTool.className = "pill pill-err";
      pillTool.textContent = "xWMA Encoder: Not Installed";
    }
  }

  const autoBtn = $("jbAutoDownloadToolBtn");
  if (autoBtn) {
    autoBtn.style.display = tools.has_xwma_encode ? "none" : "inline-flex";
  }

  if (banner && bannerText) {
    banner.style.display = "flex";
    if (tools.has_xwma_encode) {
      banner.classList.add("ready");
      bannerText.innerHTML = `<strong>✅ Full MP3 / WAV → NBA 2K14 xWMA Conversion Ready!</strong> Using <code>${escapeHtml(encName)}</code>. You can upload any MP3/WAV/M4A/FLAC song, hide/unhide tracks, and preview original 2K14 songs right in the browser.`;
    } else {
      banner.classList.remove("ready");
      bannerText.innerHTML =
        `<strong>🎵 1-Click Setup for Custom MP3/WAV Songs:</strong> Click <strong>⬇️ Auto-Download xWMA Encoder (272 KB)</strong> on the right to automatically install open-source <code>WMAEncodeRS.exe</code> (uses Windows' built-in audio runtime — no 571 MB DirectX SDK needed!). ` +
        `Hiding, restoring &amp; swapping original 2K14 tracks already works right now.`;
    }
  }

  populateJukeboxTargetSlotSelect();
  populateJukeboxMashupPartnerSelect();
  renderJukeboxSlots();
  renderJukeboxVault();

  if (data.patch_note) {
    showToast(data.patch_note);
  }
}

function populateJukeboxMashupPartnerSelect() {
  const sel = $("jbMashupPartnerSelect");
  if (!sel) return;
  const prev = sel.value || "auto";
  const vault = state.jukebox?.vault || [];
  sel.innerHTML = `<option value="auto">✨ Auto-Pick Best Fit Song from Vault</option>`;
  const custom = vault.filter((v) => v.source === "custom");
  const orig = vault.filter((v) => v.source !== "custom");
  if (custom.length) {
    const grp = document.createElement("optgroup");
    grp.label = "⭐ Your Custom Songs";
    for (const v of custom) {
      const opt = document.createElement("option");
      opt.value = v.id;
      opt.textContent = `${v.title} — ${v.artist} (${formatDuration(v.duration_sec)})`;
      grp.appendChild(opt);
    }
    sel.appendChild(grp);
  }
  if (orig.length) {
    const grp = document.createElement("optgroup");
    grp.label = "📀 Original 2K14 Tracks";
    for (const v of orig) {
      const opt = document.createElement("option");
      opt.value = v.id;
      opt.textContent = `${v.title} — ${v.artist} (${formatDuration(v.duration_sec)})`;
      grp.appendChild(opt);
    }
    sel.appendChild(grp);
  }
  sel.value = prev;
  if (!sel.value) sel.value = "auto";
}

function populateJukeboxTargetSlotSelect() {
  const sel = $("jbUploadTargetSlot");
  if (!sel) return;
  const prev = sel.value;
  const slots = state.jukebox?.slots || [];
  sel.innerHTML = `<option value="">Store in Song Vault only (assign to a slot later)</option>`;
  for (const s of slots) {
    const tag = s.is_hidden ? " [HIDDEN]" : (s.status === "custom" ? " [CUSTOM]" : "");
    const opt = document.createElement("option");
    opt.value = String(s.slot_idx);
    opt.textContent = `Immediately assign → Slot #${s.slot_number}: ${s.title} (max ${formatDuration(s.max_duration_sec)})${tag}`;
    sel.appendChild(opt);
  }
  if (prev) sel.value = prev;
}

function renderJukeboxSlots() {
  const list = $("jbSlotList");
  if (!list) return;
  const slots = state.jukebox?.slots || [];
  const vault = state.jukebox?.vault || [];
  if (!slots.length) {
    list.innerHTML = `<p class="hint">No soundtrack slots loaded yet. Verify your NBA 2K14 folder and click <strong>🔄 Scan Jukebox</strong>.</p>`;
    return;
  }

  const filter = state.jukeboxSlotFilter || "all";
  const q = ($("jbSlotSearch")?.value || "").trim().toLowerCase();

  const filtered = slots.filter((s) => {
    if (filter === "active" && s.is_hidden) return false;
    if (filter === "custom" && s.status !== "custom") return false;
    if (filter === "hidden" && !s.is_hidden) return false;
    if (q) {
      const hay = `#${s.slot_number} ${s.title} ${s.artist} ${s.original_title} ${s.original_artist}`.toLowerCase();
      if (!hay.includes(q)) return false;
    }
    return true;
  });

  if (!filtered.length) {
    list.innerHTML = `<p class="hint">No slots match your current filter.</p>`;
    return;
  }

  list.innerHTML = "";
  for (const s of filtered) {
    const row = document.createElement("div");
    row.className = `jb-slot-row ${s.is_hidden ? "is-hidden" : (s.status === "custom" ? "is-custom" : (s.status === "swapped" ? "is-swapped" : ""))}`;

    const badgeClass =
      s.is_hidden ? "jb-status-hidden"
      : s.status === "custom" ? "jb-status-custom"
      : s.status === "swapped" ? "jb-status-swapped"
      : "jb-status-original";
    const badgeLabel =
      s.is_hidden ? "Hidden (Skipped)"
      : s.fill_tag === "mashup" ? "🎛️ 2-Song Mashup"
      : s.fill_tag === "looped" ? "🔁 Looped"
      : s.status === "custom" ? "Custom"
      : s.status === "swapped" ? "Swapped"
      : "Original";

    const durText = s.is_hidden
      ? `Muted · Slot capacity ${formatDuration(s.max_duration_sec)}`
      : `${formatDuration(s.active_duration_sec)} / ${formatDuration(s.max_duration_sec)} max`;

    const origNote = (s.status !== "original" && s.original_title)
      ? `<span>Orig: ${escapeHtml(s.original_title)}</span>`
      : "";

    // Build Swap dropdown options from Vault
    let swapOptions = `<option value="">⇄ Swap with song from Vault...</option>`;
    const customItems = vault.filter((v) => v.source === "custom");
    const hiddenOrigItems = vault.filter((v) => v.is_hidden_original);
    const otherOrigItems = vault.filter((v) => v.source === "original" && !v.is_hidden_original);

    const fmtOpt = (v) => {
      const fits = !v.duration_sec || !s.max_duration_sec || v.duration_sec <= s.max_duration_sec + 0.5;
      const fitIcon = fits ? "✓" : "✂";
      return `<option value="${escapeHtml(v.id)}">${fitIcon} ${escapeHtml(v.title)} — ${escapeHtml(v.artist)} (${formatDuration(v.duration_sec)})</option>`;
    };
    if (customItems.length) {
      swapOptions += `<optgroup label="⭐ Your Custom Songs">${customItems.map(fmtOpt).join("")}</optgroup>`;
    }
    if (hiddenOrigItems.length) {
      swapOptions += `<optgroup label="🙈 Hidden 2K14 Originals">${hiddenOrigItems.map(fmtOpt).join("")}</optgroup>`;
    }
    if (otherOrigItems.length) {
      swapOptions += `<optgroup label="📀 Original 2K14 Tracks">${otherOrigItems.map(fmtOpt).join("")}</optgroup>`;
    }

    row.innerHTML = `
      <div class="jb-slot-top">
        <div class="jb-slot-num">#${s.slot_number}</div>
        <div class="jb-track-meta">
          <div class="jb-track-title">${escapeHtml(s.is_hidden ? `${s.original_title} (Hidden)` : s.title)}</div>
          <div class="jb-track-sub">
            <span>${escapeHtml(s.is_hidden ? s.original_artist : s.artist)}</span>
            <span>·</span>
            <span>${durText}</span>
            ${origNote ? `<span>·</span>${origNote}` : ""}
          </div>
        </div>
        <span class="jb-status-badge ${badgeClass}">${badgeLabel}</span>
      </div>
      <div class="jb-slot-actions">
        ${!s.is_hidden ? `<button class="jb-mini-btn" data-action="play-slot" title="Play audio preview">▶ Preview</button>` : ""}
        <button class="jb-mini-btn" data-action="rename-slot" title="Edit track title &amp; artist label">✏️</button>
        ${s.is_hidden
          ? `<button class="jb-mini-btn btn-restore" data-action="restore-slot" title="Bring original song back from Vault">↩️ Bring Back Original</button>`
          : `<button class="jb-mini-btn btn-hide" data-action="hide-slot" title="Hide song into Vault so NBA 2K14 skips it">🙈 Hide to Vault</button>`}
        <select class="jb-slot-swap-select" data-role="swap-select">${swapOptions}</select>
        <button class="jb-mini-btn btn-apply" data-action="apply-swap">Apply</button>
      </div>
    `;

    row.querySelector('[data-action="play-slot"]')?.addEventListener("click", () => {
      playJukeboxPreview({
        slotIdx: s.slot_idx,
        vaultId: s.assigned_vault_id,
        title: `Slot #${s.slot_number}: ${s.title}`,
        artist: s.artist,
      });
    });

    row.querySelector('[data-action="rename-slot"]')?.addEventListener("click", () => {
      promptRenameJukebox({ slotIdx: s.slot_idx, vaultId: s.assigned_vault_id, title: s.title, artist: s.artist });
    });

    row.querySelector('[data-action="hide-slot"]')?.addEventListener("click", async () => {
      await hideJukeboxSlot(s.slot_idx);
    });

    row.querySelector('[data-action="restore-slot"]')?.addEventListener("click", async () => {
      if (s.original_vault_id) {
        await assignVaultSongToSlot(s.slot_idx, s.original_vault_id);
      }
    });

    row.querySelector('[data-action="apply-swap"]')?.addEventListener("click", async () => {
      const sel = row.querySelector('[data-role="swap-select"]');
      if (!sel || !sel.value) {
        showToast("Pick a song from the Swap dropdown first.");
        return;
      }
      await assignVaultSongToSlot(s.slot_idx, sel.value);
    });

    list.appendChild(row);
  }
}

function renderJukeboxVault() {
  const list = $("jbVaultList");
  if (!list) return;
  const vault = state.jukebox?.vault || [];
  const slots = state.jukebox?.slots || [];

  const filter = state.jukeboxVaultFilter || "all";
  const q = ($("jbVaultSearch")?.value || "").trim().toLowerCase();

  const filtered = vault.filter((v) => {
    if (filter === "custom" && v.source !== "custom") return false;
    if (filter === "hidden_orig" && !v.is_hidden_original) return false;
    if (filter === "original" && v.source !== "original") return false;
    if (q) {
      const hay = `${v.title} ${v.artist} ${v.filename || ""}`.toLowerCase();
      if (!hay.includes(q)) return false;
    }
    return true;
  });

  if (!filtered.length) {
    list.innerHTML = `<p class="hint">No songs in this Vault view yet. Upload your own MP3/WAV above or hide any track on the left!</p>`;
    return;
  }

  list.innerHTML = "";
  for (const v of filtered) {
    const item = document.createElement("div");
    item.className = `jb-vault-item ${v.source === "custom" ? "is-custom" : (v.is_hidden_original ? "is-hidden-orig" : "")}`;

    const typeBadge = v.source === "custom"
      ? `<span class="jb-status-badge jb-status-custom">Custom</span>`
      : (v.is_hidden_original
        ? `<span class="jb-status-badge jb-status-hidden">Hidden Original</span>`
        : `<span class="jb-status-badge jb-status-original">2K14 Original</span>`);

    const activeWhere = (v.active_in_slots && v.active_in_slots.length)
      ? `Playing in Slot ${v.active_in_slots.map((n) => `#${n}`).join(", ")}`
      : (v.source === "original" ? `Stashed (originally Slot #${(v.origin_slot ?? 0) + 1})` : "Stashed in Vault");

    // Build slot destination picker with exact silence-gap / fill hints
    const fillMode = $("jbFillModeSelect")?.value || "loop";
    let slotOpts = `<option value="">Send to Slot #...</option>`;
    for (const s of slots) {
      let fitTag = "✓ Exact fit";
      if (v.duration_sec && s.max_duration_sec) {
        const diff = s.max_duration_sec - v.duration_sec;
        if (diff < -0.5) {
          fitTag = `✂ Trim ${formatDuration(-diff)}`;
        } else if (diff > 3.5) {
          fitTag = fillMode === "mashup"
            ? `🎛️ Mashup +${formatDuration(diff)}`
            : fillMode === "loop"
              ? `🔁 Loop +${formatDuration(diff)}`
              : `⚠ ${formatDuration(diff)} silence`;
        }
      }
      const hiddenTag = s.is_hidden ? " [Hidden]" : "";
      slotOpts += `<option value="${s.slot_idx}">Slot #${s.slot_number} (${formatDuration(s.max_duration_sec)}) · ${fitTag}${hiddenTag}</option>`;
    }

    item.innerHTML = `
      <div class="jb-slot-top">
        <div class="jb-track-meta">
          <div class="jb-track-title">${escapeHtml(v.title)}</div>
          <div class="jb-track-sub">
            <span>${escapeHtml(v.artist || "Unknown Artist")}</span>
            <span>·</span>
            <span>${formatDuration(v.duration_sec)}</span>
            <span>·</span>
            <span>${escapeHtml(activeWhere)}</span>
          </div>
        </div>
        ${typeBadge}
      </div>
      <div class="jb-slot-actions">
        <button class="jb-mini-btn" data-action="play-vault" title="Preview this song">▶ Play</button>
        <button class="jb-mini-btn" data-action="rename-vault" title="Rename song">✏️</button>
        ${v.is_hidden_original && v.origin_slot !== undefined && v.origin_slot !== null
          ? `<button class="jb-mini-btn btn-restore" data-action="quick-restore" title="Return straight to original Slot #${v.origin_slot + 1}">↩️ Slot #${v.origin_slot + 1}</button>`
          : ""}
        ${slots.length ? `<select class="jb-slot-swap-select" data-role="dest-slot">${slotOpts}</select>
        <button class="jb-mini-btn btn-apply" data-action="send-to-slot">Assign</button>` : ""}
        ${v.source === "custom" ? `<button class="jb-mini-btn btn-hide" data-action="delete-vault" title="Delete custom song from Vault">🗑</button>` : ""}
      </div>
    `;

    item.querySelector('[data-action="play-vault"]')?.addEventListener("click", () => {
      playJukeboxPreview({ vaultId: v.id, title: v.title, artist: v.artist });
    });

    item.querySelector('[data-action="rename-vault"]')?.addEventListener("click", () => {
      promptRenameJukebox({ vaultId: v.id, title: v.title, artist: v.artist });
    });

    item.querySelector('[data-action="quick-restore"]')?.addEventListener("click", async () => {
      await assignVaultSongToSlot(v.origin_slot, v.id);
    });

    item.querySelector('[data-action="send-to-slot"]')?.addEventListener("click", async () => {
      const sel = item.querySelector('[data-role="dest-slot"]');
      if (!sel || sel.value === "") {
        showToast("Choose a destination slot first.");
        return;
      }
      await assignVaultSongToSlot(Number(sel.value), v.id);
    });

    item.querySelector('[data-action="delete-vault"]')?.addEventListener("click", async () => {
      if (!confirm(`Delete custom song "${v.title}" from your Song Vault?`)) return;
      await deleteVaultSong(v.id);
    });

    list.appendChild(item);
  }
}

async function hideJukeboxSlot(slotIdx) {
  setJukeboxError("");
  try {
    const res = await fetch("/api/jukebox/hide", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ game_dir: getJukeboxGameDir(), slot_idx: slotIdx }),
    });
    const data = await res.json();
    if (!res.ok) {
      setJukeboxError(data.error || "Failed to hide slot.");
      return;
    }
    applyJukeboxState(data);
  } catch (err) {
    setJukeboxError(String(err));
  }
}

async function assignVaultSongToSlot(slotIdx, vaultId) {
  setJukeboxError("");
  const fillMode = $("jbFillModeSelect")?.value || "loop";
  const secId = fillMode === "mashup" ? ($("jbMashupPartnerSelect")?.value || "auto") : null;
  showToast(
    fillMode === "mashup"
      ? `Building 2-Song Mashup & patching Slot #${slotIdx + 1}...`
      : `Patching Slot #${slotIdx + 1}...`
  );
  try {
    const res = await fetch("/api/jukebox/assign", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        game_dir: getJukeboxGameDir(),
        slot_idx: slotIdx,
        vault_id: vaultId,
        auto_trim_fade: Boolean($("jbAutoTrimCheck")?.checked ?? true),
        fill_mode: fillMode,
        secondary_vault_id: secId,
      }),
    });
    const data = await res.json();
    if (!res.ok) {
      setJukeboxError(data.error || "Failed to assign song to slot.");
      return;
    }
    applyJukeboxState(data);
  } catch (err) {
    setJukeboxError(String(err));
  }
}

async function promptRenameJukebox({ vaultId = null, slotIdx = null, title = "", artist = "" }) {
  const newTitle = prompt("Track Title:", title);
  if (newTitle === null) return;
  const newArtist = prompt("Artist:", artist);
  if (newArtist === null) return;
  try {
    const res = await fetch("/api/jukebox/rename", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        game_dir: getJukeboxGameDir(),
        vault_id: vaultId,
        slot_idx: slotIdx,
        title: newTitle,
        artist: newArtist,
      }),
    });
    const data = await res.json();
    if (res.ok) applyJukeboxState(data);
  } catch (err) {
    setJukeboxError(String(err));
  }
}

async function deleteVaultSong(vaultId) {
  try {
    const res = await fetch("/api/jukebox/delete-vault", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ game_dir: getJukeboxGameDir(), vault_id: vaultId }),
    });
    const data = await res.json();
    if (!res.ok) {
      setJukeboxError(data.error || "Could not delete song.");
      return;
    }
    applyJukeboxState(data);
  } catch (err) {
    setJukeboxError(String(err));
  }
}

async function restoreAllJukebox() {
  if (!confirm("Restore the ENTIRE original NBA 2K14 soundtrack from jukeboxmusic.bin.original.bak?\n\n(Your custom uploaded songs will still stay safely saved inside your Song Vault!)")) {
    return;
  }
  setJukeboxError("");
  try {
    const res = await fetch("/api/jukebox/restore-all", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ game_dir: getJukeboxGameDir() }),
    });
    const data = await res.json();
    if (!res.ok) {
      setJukeboxError(data.error || "Failed to restore soundtrack.");
      return;
    }
    applyJukeboxState(data);
  } catch (err) {
    setJukeboxError(String(err));
  }
}

function handleJukeboxFilePicked(file) {
  if (!file) return;
  state.jukeboxPendingFile = file;
  $("jbUploadFileLabel").textContent = `Selected: ${file.name} (${(file.size / (1024 * 1024)).toFixed(2)} MB)`;
  $("jbAddSongBtn").disabled = false;

  // Smart parse "Artist - Song Title.mp3"
  const stem = file.name.replace(/\.[^.]+$/, "").trim();
  if (stem.includes(" - ")) {
    const parts = stem.split(" - ");
    $("jbSongArtistInput").value = parts[0].trim();
    $("jbSongTitleInput").value = parts.slice(1).join(" - ").trim();
  } else {
    $("jbSongTitleInput").value = stem;
    if (!$("jbSongArtistInput").value.trim()) $("jbSongArtistInput").value = "Custom Song";
  }
}

async function uploadCustomJukeboxSong() {
  const file = state.jukeboxPendingFile;
  if (!file) return;
  const btn = $("jbAddSongBtn");
  const prog = $("jbUploadProgress");
  btn.disabled = true;
  setJukeboxError("");

  try {
    const ext = (file.name.split(".").pop() || "").toLowerCase();
    const rawBuf = new Uint8Array(await file.arrayBuffer());
    let decodedWavB64 = "";
    let durationSec = null;

    if (ext !== "xwma" && ext !== "xwm") {
      if (prog) prog.textContent = "⏳ Decoding audio to 44100 Hz Stereo PCM in browser...";
      try {
        const targetSr = state.jukebox?.slots?.[0]?.sample_rate || 44100;
        const dec = await decodeAudioFileTo44100StereoWav(file, targetSr);
        if (dec.wavBytes) {
          decodedWavB64 = uint8ToBase64(dec.wavBytes);
          durationSec = dec.durationSec;
        }
      } catch (decErr) {
        console.warn("Web Audio decode fallback:", decErr);
      }
    }

    if (prog) prog.textContent = "⏳ Saving song into Vault" + ($("jbUploadTargetSlot")?.value ? " & patching slot..." : "...");
    const targetSlotRaw = $("jbUploadTargetSlot")?.value ?? "";
    const fillMode = $("jbFillModeSelect")?.value || "loop";
    const secId = fillMode === "mashup" ? ($("jbMashupPartnerSelect")?.value || "auto") : null;
    const payload = {
      game_dir: getJukeboxGameDir(),
      filename: file.name,
      title: $("jbSongTitleInput").value.trim() || file.name,
      artist: $("jbSongArtistInput").value.trim() || "Custom Song",
      audio_b64: uint8ToBase64(rawBuf),
      decoded_wav_b64: decodedWavB64 || null,
      duration_sec: durationSec,
      target_slot_idx: targetSlotRaw !== "" ? Number(targetSlotRaw) : null,
      auto_trim_fade: Boolean($("jbAutoTrimCheck")?.checked ?? true),
      fill_mode: fillMode,
      secondary_vault_id: secId,
    };

    const res = await fetch("/api/jukebox/upload", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    const data = await res.json();

    if (!res.ok) {
      if (data.jukebox) applyJukeboxState(data.jukebox);
      setJukeboxError(data.error || "Failed to add song.");
      return;
    }

    // Reset upload form
    state.jukeboxPendingFile = null;
    $("jbSongFileInput").value = "";
    $("jbSongTitleInput").value = "";
    $("jbSongArtistInput").value = "";
    $("jbUploadFileLabel").textContent = "Click or Drop Audio File Here";
    if (prog) prog.textContent = "";

    applyJukeboxState(data);
  } catch (err) {
    setJukeboxError(String(err));
  } finally {
    btn.disabled = !state.jukeboxPendingFile;
    if (prog && prog.textContent.startsWith("⏳")) prog.textContent = "";
  }
}

async function installJukeboxToolFile(file) {
  if (!file) return;
  setJukeboxError("");
  showToast(`Installing ${file.name}...`);
  try {
    const raw = new Uint8Array(await file.arrayBuffer());
    const res = await fetch("/api/jukebox/install-tool", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        filename: file.name,
        binary_b64: uint8ToBase64(raw),
        game_dir: getJukeboxGameDir(),
      }),
    });
    const data = await res.json();
    if (!res.ok) {
      setJukeboxError(data.error || "Could not install tool.");
      return;
    }
    applyJukeboxState(data);
  } catch (err) {
    setJukeboxError(String(err));
  }
}

function playJukeboxPreview({ vaultId = null, slotIdx = null, title = "Track Preview", artist = "" }) {
  const bar = $("jukeboxPlayerBar");
  const audio = $("jukeboxAudioEl");
  if (!bar || !audio) return;

  const params = new URLSearchParams();
  if (vaultId) params.set("vault_id", vaultId);
  if (slotIdx !== null && slotIdx !== undefined) params.set("slot_idx", String(slotIdx));
  const gd = getJukeboxGameDir();
  if (gd) params.set("game_dir", gd);
  params.set("_t", String(Date.now()));

  $("jbPlayerTitle").textContent = title;
  $("jbPlayerSub").textContent = artist || "Audio Preview";
  bar.style.display = "flex";

  audio.onerror = () => {
    showToast("Click 'Auto-Download xWMA Encoder' above to preview original 2K14 xWMA tracks.");
  };
  audio.src = `/api/jukebox/preview?${params.toString()}`;
  audio.play().catch(() => {});
}

async function autoDownloadJukeboxEncoder() {
  const btn = $("jbAutoDownloadToolBtn");
  setJukeboxError("");
  if (btn) {
    btn.disabled = true;
    btn.textContent = "⏳ Downloading WMAEncodeRS (272 KB)...";
  }
  try {
    const res = await fetch("/api/jukebox/download-encoder", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ game_dir: getJukeboxGameDir() }),
    });
    const data = await res.json();
    if (!res.ok) {
      setJukeboxError(data.error || "Failed to download xWMA encoder.");
      return;
    }
    applyJukeboxState(data);
  } catch (err) {
    setJukeboxError(String(err));
  } finally {
    if (btn) {
      btn.disabled = false;
      btn.textContent = "⬇️ Auto-Download xWMA Encoder (272 KB)";
    }
  }
}

function setupSidebarAndJukeboxListeners() {
  document.querySelectorAll(".sidebar-nav-btn[data-page]").forEach((btn) => {
    btn.addEventListener("click", () => switchWorkspacePage(btn.dataset.page));
  });

  if ($("jbScanBtn")) $("jbScanBtn").addEventListener("click", scanJukebox);
  if ($("jbRestoreAllBtn")) $("jbRestoreAllBtn").addEventListener("click", restoreAllJukebox);
  if ($("jbAutoDownloadToolBtn")) $("jbAutoDownloadToolBtn").addEventListener("click", autoDownloadJukeboxEncoder);
  if ($("jbFillModeSelect")) {
    $("jbFillModeSelect").addEventListener("change", () => {
      const isMashup = $("jbFillModeSelect").value === "mashup";
      if ($("jbMashupPartnerBox")) $("jbMashupPartnerBox").style.display = isMashup ? "block" : "none";
      renderJukeboxVault();
    });
  }

  if ($("jbSlotFilters")) {
    $("jbSlotFilters").querySelectorAll(".jb-pill-btn").forEach((b) => {
      b.addEventListener("click", () => {
        $("jbSlotFilters").querySelectorAll(".jb-pill-btn").forEach((x) => x.classList.remove("active"));
        b.classList.add("active");
        state.jukeboxSlotFilter = b.dataset.filter;
        renderJukeboxSlots();
      });
    });
  }
  if ($("jbSlotSearch")) $("jbSlotSearch").addEventListener("input", renderJukeboxSlots);

  if ($("jbVaultFilters")) {
    $("jbVaultFilters").querySelectorAll(".jb-pill-btn").forEach((b) => {
      b.addEventListener("click", () => {
        $("jbVaultFilters").querySelectorAll(".jb-pill-btn").forEach((x) => x.classList.remove("active"));
        b.classList.add("active");
        state.jukeboxVaultFilter = b.dataset.vfilter;
        renderJukeboxVault();
      });
    });
  }
  if ($("jbVaultSearch")) $("jbVaultSearch").addEventListener("input", renderJukeboxVault);

  if ($("jbSongFileInput")) {
    $("jbSongFileInput").addEventListener("change", (e) => handleJukeboxFilePicked(e.target.files[0]));
  }
  const drop = $("jbUploadDrop");
  if (drop) {
    drop.addEventListener("dragover", (e) => { e.preventDefault(); drop.classList.add("dragover"); });
    drop.addEventListener("dragleave", () => drop.classList.remove("dragover"));
    drop.addEventListener("drop", (e) => {
      e.preventDefault();
      drop.classList.remove("dragover");
      if (e.dataTransfer.files && e.dataTransfer.files[0]) handleJukeboxFilePicked(e.dataTransfer.files[0]);
    });
  }

  if ($("jbAddSongBtn")) $("jbAddSongBtn").addEventListener("click", uploadCustomJukeboxSong);

  if ($("jbInstallToolInput")) {
    $("jbInstallToolInput").addEventListener("change", (e) => {
      if (e.target.files && e.target.files[0]) installJukeboxToolFile(e.target.files[0]);
      e.target.value = "";
    });
  }

  if ($("jbPlayerCloseBtn")) {
    $("jbPlayerCloseBtn").addEventListener("click", () => {
      const audio = $("jukeboxAudioEl");
      if (audio) {
        audio.pause();
        audio.removeAttribute("src");
      }
      if ($("jukeboxPlayerBar")) $("jukeboxPlayerBar").style.display = "none";
    });
  }
}

// ============================================================================
// HAIRSTYLE STUDIO (SCALP HAIR PAINTER + 3D HAIR MESH BASE PICKER)
// ============================================================================

function updateHair3dPreview(dataUrl, hasHair, hairCount = 0) {
  const img = $("hair3dPreviewImg");
  const empty = $("hair3dPreviewEmpty");
  const status = $("hair3dStatusText");
  const chk = $("recolor3dHairCheck");
  const brRow = $("hair3dBrightnessRow");
  if (img && empty) {
    if (dataUrl && hasHair) {
      img.src = dataUrl;
      img.style.display = "block";
      empty.style.display = "none";
    } else {
      img.src = "";
      img.style.display = "none";
      empty.style.display = "block";
    }
  }
  if (chk) {
    chk.disabled = !hasHair;
    if (!hasHair) chk.checked = false;
  }
  if (brRow) {
    brRow.style.display = (hasHair && chk?.checked) ? "grid" : "none";
  }
  if (status) {
    if (hasHair) {
      const n = Math.max(1, Number(hairCount || 1));
      const recolored = Boolean(chk?.checked);
      status.innerHTML = recolored
        ? `<span style="color:#4ade80;">✅ Recoloring ${n} 3D hair texture${n > 1 ? "s" : ""} → <code>${escapeHtml(state.hairColor)}</code></span> (live preview on left; exports into both Blender <code>hair_diffuse.png</code> and your custom <code>pngXXXX.iff</code>!)`
        : `<span style="color:#93c5fd;">💇 ${n} separate 3D hair texture${n > 1 ? "s" : ""} detected</span> in this base <code>.iff</code>. Click any Hair Color swatch above (or check the box) to dye it!`;
    } else {
      status.textContent = "This base player has no separate 3D hair texture (bald or painted-on scalp). Pick a 3D Hair Base below (like Steve Nash, Ricky Rubio, Marc Gasol) or use a painted Scalp Hairstyle above.";
    }
  }
}

async function previewHair3dOnly() {
  const basePath = $("baseIffSelect")?.value;
  if (!basePath || !state.baseHasHair3d) return;
  const recolor = Boolean($("recolor3dHairCheck")?.checked);
  const brightness = parseFloat($("hair3dBrightness")?.value ?? "1.00");
  try {
    const res = await fetch("/api/preview-hair", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        base_iff_path: basePath,
        hair_color: state.hairColor || "#1f1c1a",
        recolor_3d_hair: recolor,
        hair_3d_brightness: brightness,
      }),
    });
    const data = await res.json();
    if (res.ok && data.ok) {
      state.baseHasHair3d = Boolean(data.has_hair_3d);
      state.baseHairCount = Number(data.hair_texture_count || 0);
      updateHair3dPreview(data.hair_diffuse || null, state.baseHasHair3d, state.baseHairCount);
    }
  } catch (_) {}
}

function syncHairPaintControls() {
  const sel = $("hairStyleSelect");
  const paintBox = $("hairPaintControls");
  const hairlineRow = $("hairlineOffsetRow");
  const recolorBox = $("recolor3dHairBox");
  const brRow = $("hair3dBrightnessRow");
  const hint = $("hairStyleHint");
  if (!sel) return;
  const val = sel.value;
  if ($("baldModeCheck")) {
    $("baldModeCheck").checked = (val === "bald");
  }
  const isPainted = val !== "bald" && val !== "keep_base";
  const showControls = isPainted || val === "keep_base" || state.baseHasHair3d;
  if (paintBox) paintBox.style.display = showControls ? "block" : "none";
  if (hairlineRow) hairlineRow.style.display = isPainted ? "grid" : "none";
  if (recolorBox) recolorBox.style.display = (val === "keep_base" || state.baseHasHair3d) ? "block" : "none";
  if (brRow) brRow.style.display = (state.baseHasHair3d && $("recolor3dHairCheck")?.checked) ? "grid" : "none";

  const meta = (state.config?.scalp_hairstyles || []).find((h) => h.id === val);
  if (hint && meta) {
    hint.textContent = meta.desc;
  }
}

function renderHair3dBasesGrid() {
  const grid = $("hair3dBasesGrid");
  if (!grid) return;
  const list = state.config?.hairstyle_bases || [];
  const cat = state.hairCategory || "all";
  const currentPath = ($("baseIffSelect")?.value || "").toLowerCase();

  const filtered = cat === "all" ? list : list.filter((item) => item.category === cat);
  grid.innerHTML = "";

  for (const item of filtered) {
    const btn = document.createElement("button");
    btn.type = "button";
    const isSelected = currentPath.endsWith(`png${item.id}.iff`);
    btn.className = `hair-3d-card${isSelected ? " selected" : ""}`;
    btn.title = `${item.name} (png${item.id}.iff) — ${item.note}`;
    btn.innerHTML = `
      <strong>${escapeHtml(item.hair)}</strong>
      <span>${escapeHtml(item.name)} (<code>png${escapeHtml(item.id)}</code>)</span>
    `;
    btn.addEventListener("click", async () => {
      const bases = state.scan?.available_bases || [];
      const match = bases.find((b) => b.id === item.id);
      if (!match) {
        showToast(`png${item.id}.iff (${item.name}) was not found in your NBA 2K14 folder. Click Scan Game & Roster first!`);
        return;
      }
      if ($("baseIffFilter")) $("baseIffFilter").value = "";
      renderBaseHeadshapesDropdown("");
      $("baseIffSelect").value = match.path;
      if ($("baseIffNote")) {
        $("baseIffNote").textContent = `${item.name} (png${item.id}.iff) — ${item.hair}: ${item.note}`;
      }

      if ($("hairStyleSelect") && item.recommended_scalp) {
        $("hairStyleSelect").value = item.recommended_scalp;
        syncHairPaintControls();
      }
      renderHair3dBasesGrid();
      await loadBaseGhost(match.path);
      if (state.frontPhotoDataUrl) generatePreview();
      showToast(`3D Hairstyle Base set to ${item.name} — ${item.hair}!`);
    });
    grid.appendChild(btn);
  }
}

function buildHairstyleStudioUI() {
  const sel = $("hairStyleSelect");
  const styles = state.config?.scalp_hairstyles || [];
  if (sel && styles.length) {
    sel.innerHTML = "";
    for (const s of styles) {
      const opt = document.createElement("option");
      opt.value = s.id;
      opt.textContent = s.label;
      sel.appendChild(opt);
    }
    sel.value = $("baldModeCheck")?.checked ? "bald" : "keep_base";
    sel.addEventListener("change", () => {
      syncHairPaintControls();
      if (state.frontPhotoDataUrl) generatePreview();
    });
  }

  const onHairColorChanged = () => {
    if (state.baseHasHair3d && $("recolor3dHairCheck") && !$("recolor3dHairCheck").checked) {
      const styleVal = $("hairStyleSelect")?.value || "";
      if (styleVal === "keep_base" || styleVal === "bald") {
        $("recolor3dHairCheck").checked = true;
        syncHairPaintControls();
      }
    }
    if (state.baseHasHair3d && $("recolor3dHairCheck")?.checked) {
      previewHair3dOnly();
    }
    if (state.frontPhotoDataUrl) generatePreview();
  };

  // Hair color swatches + custom color picker
  const swBox = $("hairColorSwatches");
  const colors = state.config?.hair_color_presets || [];
  if (swBox && colors.length) {
    swBox.innerHTML = "";
    for (const c of colors) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = `hair-swatch-btn${c.hex.toLowerCase() === state.hairColor.toLowerCase() ? " active" : ""}`;
      btn.style.background = c.hex;
      btn.title = c.label;
      btn.addEventListener("click", () => {
        state.hairColor = c.hex;
        swBox.querySelectorAll(".hair-swatch-btn").forEach((b) => b.classList.toggle("active", b === btn));
        const customInput = $("hairCustomColorInput");
        if (customInput) customInput.value = c.hex;
        onHairColorChanged();
      });
      swBox.appendChild(btn);
    }
    const customPicker = document.createElement("input");
    customPicker.type = "color";
    customPicker.id = "hairCustomColorInput";
    customPicker.value = state.hairColor;
    customPicker.title = "Custom hair color";
    customPicker.style.cssText = "width:28px; height:24px; padding:0; border:1px solid var(--border); border-radius:6px; background:transparent; cursor:pointer;";
    customPicker.addEventListener("input", () => {
      state.hairColor = customPicker.value;
      swBox.querySelectorAll(".hair-swatch-btn").forEach((b) => b.classList.remove("active"));
      clearTimeout(customPicker._t);
      customPicker._t = setTimeout(() => onHairColorChanged(), 120);
    });
    swBox.appendChild(customPicker);
  }

  // 3D Hair recolor toggle & brightness slider
  const recolorChk = $("recolor3dHairCheck");
  if (recolorChk) {
    recolorChk.addEventListener("change", () => {
      syncHairPaintControls();
      if (state.baseHasHair3d) previewHair3dOnly();
    });
  }
  const hairBr = $("hair3dBrightness");
  if (hairBr) {
    hairBr.addEventListener("input", () => {
      if ($("valHair3dBrightness")) $("valHair3dBrightness").textContent = parseFloat(hairBr.value).toFixed(2);
      if (state.baseHasHair3d && $("recolor3dHairCheck")?.checked) {
        clearTimeout(hairBr._t);
        hairBr._t = setTimeout(() => previewHair3dOnly(), 120);
      }
    });
  }

  // Hairline height slider
  const hl = $("hairlineOffset");
  if (hl) {
    hl.addEventListener("input", () => {
      if ($("valHairlineOffset")) $("valHairlineOffset").textContent = hl.value;
      if (state.frontPhotoDataUrl) {
        clearTimeout(hl._t);
        hl._t = setTimeout(() => generatePreview(), 160);
      }
    });
  }

  // Category filter pills for 3D Hair Mesh shortcuts
  const catPills = $("hair3dCategoryPills");
  if (catPills) {
    catPills.querySelectorAll(".jb-pill-btn[data-hcat]").forEach((btn) => {
      btn.addEventListener("click", () => {
        catPills.querySelectorAll(".jb-pill-btn").forEach((b) => b.classList.remove("active"));
        btn.classList.add("active");
        state.hairCategory = btn.dataset.hcat;
        renderHair3dBasesGrid();
      });
    });
  }

  syncHairPaintControls();
  renderHair3dBasesGrid();
}

init();
