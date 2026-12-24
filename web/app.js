// NBA 2K14 Cyberface & Roster Studio — Frontend Logic

const state = {
  config: null,
  scan: null,
  frontPhotoDataUrl: null,
  frontImgObj: null,
  sidePhotoDataUrl: null,
  baseGhostImgObj: null,
  ratings: {},
  dragging: false,
  dragStartX: 0,
  dragStartY: 0,
  dragOrigOffX: 0,
  dragOrigOffY: 0,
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
}

document.querySelectorAll(".tab-btn").forEach((btn) => {
  btn.addEventListener("click", () => switchTab(btn.dataset.tab));
});

async function init() {
  const res = await fetch("/api/config");
  state.config = await res.json();

  $("gameDirInput").value = state.config.defaults.game_dir;
  $("rosPathInput").value = state.config.defaults.ros_path;

  buildRatingsUI();
  applyArchetype("all_around_star");
  setupCanvasInteraction();
  setupEventListeners();
  drawAlignCanvas();

  // Auto-scan immediately on launch
  await scanFolders();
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

    // Update status pills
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
      pRos.textContent = `Roster OK (${data.roster.teams.length} teams, CRC32 ✓)`;
    } else {
      pRos.className = "pill pill-err";
      pRos.textContent = "Roster Not Found";
    }

    // Populate quick .ROS dropdown if multiple found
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

    // Populate base headshapes
    const baseSel = $("baseIffSelect");
    if (data.available_bases && data.available_bases.length > 0) {
      baseSel.innerHTML = data.available_bases.map((b) => {
        const star = b.recommended ? "★ " : "";
        return `<option value="${b.path}" data-note="${b.note}">${star}${b.name} (${b.file})</option>`;
      }).join("");
      await loadBaseGhost(baseSel.value);
    } else {
      baseSel.innerHTML = `<option value="">No pngXXXX.iff files found in game folder</option>`;
    }

    // Set auto-picked unused CF ID
    $("cfIdInput").value = data.next_cf_id || 9001;
    updateCfFilenamePreview();

    // Populate existing custom players option
    const pidSel = $("targetPidSelect");
    pidSel.innerHTML = `<option value="">Create Brand-New Player (unused slot — zero NBA players replaced)</option>`;
    if (data.roster && data.roster.loaded) {
      for (const cp of data.roster.custom_players) {
        const opt = document.createElement("option");
        opt.value = cp.pid;
        opt.textContent = `Update Existing Custom Player: ${cp.name} (PID ${cp.pid}, CF #${cp.cf_id})`;
        pidSel.appendChild(opt);
      }
      populateTeamsDropdown();
    }
    refreshImportSummary();
  } catch (err) {
    showToast("Scan error: " + err.message);
  } finally {
    $("scanBtn").disabled = false;
    $("scanBtn").textContent = "Scan Game & Roster";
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

  sel.innerHTML = filtered.map((t) => {
    return `<option value="${t.tid}">[${t.category}] ${t.label} (${t.abbr}) — ${t.player_count} players</option>`;
  }).join("");
  refreshImportSummary();
}

function getFaceParams() {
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
    bald_mode: $("baldModeCheck").checked,
    remove_tattoos: $("removeTattoosCheck").checked,
  };
}

function drawAlignCanvas() {
  const canvas = $("alignCanvas");
  const ctx = canvas.getContext("2d");
  ctx.clearRect(0, 0, 512, 512);
  ctx.fillStyle = "#0a0e16";
  ctx.fillRect(0, 0, 512, 512);

  // Draw user's front photo with exact same transform as backend
  if (state.frontImgObj) {
    const p = getFaceParams();
    const img = state.frontImgObj;
    const baseFit = 360.0 / Math.max(1, Math.min(img.width, img.height));
    const dw = img.width * baseFit * p.front_scale_x;
    const dh = img.height * baseFit * p.front_scale_y;
    ctx.save();
    ctx.translate(256 + p.front_offset_x, 232 + p.front_offset_y);
    ctx.rotate((p.front_rotation * Math.PI) / 180);
    ctx.drawImage(img, -dw / 2, -dh / 2, dw, dh);
    ctx.restore();
  }

  if ($("ghostOverlayCheck").checked) {
    // Draw semi-transparent base texture ghost so user sees exact alignment!
    if (state.baseGhostImgObj) {
      ctx.save();
      ctx.globalAlpha = state.frontImgObj ? 0.30 : 0.72;
      ctx.drawImage(state.baseGhostImgObj, 0, 0, 512, 512);
      ctx.restore();
    }

    // Draw exact NBA 2K14 UV landmark guides
    ctx.save();
    ctx.lineWidth = 2;

    // Center symmetry line
    ctx.strokeStyle = "rgba(255,255,255,0.22)";
    ctx.setLineDash([5, 5]);
    ctx.beginPath();
    ctx.moveTo(255.5, 40);
    ctx.lineTo(255.5, 450);
    ctx.stroke();
    ctx.setLineDash([]);

    // Left & Right eye rings (204.5, 184.5) & (306.5, 184.5)
    ctx.strokeStyle = "#38bdf8";
    for (const [ex, ey] of [[204.5, 184.5], [306.5, 184.5]]) {
      ctx.beginPath();
      ctx.ellipse(ex, ey, 22, 13, 0, 0, Math.PI * 2);
      ctx.stroke();
      ctx.beginPath();
      ctx.arc(ex, ey, 2.5, 0, Math.PI * 2);
      ctx.fillStyle = "#38bdf8";
      ctx.fill();
    }

    // Nose crosshair (255, 252)
    ctx.strokeStyle = "#22c55e";
    ctx.beginPath();
    ctx.moveTo(234, 252); ctx.lineTo(276, 252);
    ctx.moveTo(255, 236); ctx.lineTo(255, 264);
    ctx.stroke();

    // Mouth guide (255, 294.5)
    ctx.strokeStyle = "#facc15";
    ctx.beginPath();
    ctx.ellipse(255, 294.5, 32, 13, 0, 0, Math.PI * 2);
    ctx.stroke();

    // Ear markers
    ctx.strokeStyle = "rgba(249,115,22,0.75)";
    ctx.beginPath();
    ctx.ellipse(93.5, 218, 12, 26, 0, 0, Math.PI * 2);
    ctx.stroke();
    ctx.beginPath();
    ctx.ellipse(416, 222, 12, 26, 0, 0, Math.PI * 2);
    ctx.stroke();

    // Outer face blend ellipse
    ctx.strokeStyle = "rgba(255,255,255,0.28)";
    ctx.setLineDash([4, 4]);
    ctx.beginPath();
    ctx.ellipse(256, 239, 136, 147, 0, 0, Math.PI * 2);
    ctx.stroke();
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

  const rows = [
    ["Player", `${name} (#${$("jerseyInput").value}, ${pos1}, ${hFt}'${hIn}", ${w} lbs)`],
    ["Estimated OVR", $("estOvr").textContent],
    ["Photos Loaded", `Front: ${state.frontPhotoDataUrl ? "✓ Ready" : "✗ Missing"} | Side: ${state.sidePhotoDataUrl ? "✓ Ready" : "Optional"}`],
    ["Base 3D Headshape", baseName],
    ["New Cyberface File", `png${String(cfId).padStart(4, "0")}.iff`],
    ["Team Destination", teamText],
    ["Target Roster", $("rosPathInput").value.split(/[\\/]/).pop() || "Not set"],
  ];
  list.innerHTML = rows.map(([k, v]) => `<div class="summary-row"><span>${k}</span><strong>${v}</strong></div>`).join("");
}

async function runImport() {
  if (!state.frontPhotoDataUrl) {
    showToast("Please upload a Front Face photo in Step 1 first!");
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
      cf_id: parseInt($("cfIdInput").value || "9001", 10),
      front_photo: state.frontPhotoDataUrl,
      side_photo: state.sidePhotoDataUrl,
      face_params: getFaceParams(),
      player: {
        first_name: $("firstNameInput").value.trim() || "My",
        last_name: $("lastNameInput").value.trim() || "Player",
        jersey: parseInt($("jerseyInput").value || "23", 10),
        pos1: parseInt($("pos1Select").value, 10),
        pos2: parseInt($("pos2Select").value, 10),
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
        assignment_mode: mode,
        team_id: mode === "free_agent" ? -1 : parseInt($("teamSelect").value, 10),
        make_starter: $("makeStarterCheck").checked,
        custom_team_city: $("customTeamCity").value.trim(),
        custom_team_name: $("customTeamName").value.trim(),
        custom_team_abbr: $("customTeamAbbr").value.trim(),
      },
    };

    const res = await fetch("/api/import", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    const data = await res.json();
    if (!res.ok || data.error) throw new Error(data.error || "Import failed");

    resBox.className = "result-box result-ok";
    resBox.innerHTML = `
      <strong>✅ Imported into NBA 2K14 Successfully!</strong><br/>
      • Cyberface created: <code>${data.iff_path}</code><br/>
      • Roster updated: <code>${data.roster.saved_path}</code> (CRC32: <code>${data.roster.crc32}</code>)<br/>
      • Safety backup: <code>${data.roster.backup_path || "N/A"}</code><br/>
      • Player: <strong>${data.player.name}</strong> (PID ${data.player.pid}, CF #${data.player.cf_id}) → <strong>${data.player.team.label}</strong><br/><br/>
      <strong>How to play in NBA 2K14:</strong>
      <ol style="margin:6px 0 0 18px; padding:0;">
        ${data.next_steps.map((s) => `<li>${s}</li>`).join("")}
      </ol>
    `;
    resBox.style.display = "block";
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

function setupEventListeners() {
  $("scanBtn").addEventListener("click", scanFolders);
  $("rosQuickSelect").addEventListener("change", (e) => {
    $("rosPathInput").value = e.target.value;
    scanFolders();
  });
  $("baseIffSelect").addEventListener("change", (e) => loadBaseGhost(e.target.value));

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
  ];
  for (const [id, valId, fmt, redraw] of sliderBindings) {
    $(id).addEventListener("input", (e) => {
      $(valId).textContent = fmt(e.target.value);
      if (redraw) drawAlignCanvas();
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

  document.querySelectorAll(".btn-chip").forEach((btn) => {
    btn.addEventListener("click", () => {
      applyArchetype(btn.dataset.preset);
      showToast(`Applied ${btn.textContent} archetype`);
    });
  });

  document.querySelectorAll(".mode-card").forEach((card) => {
    card.addEventListener("click", () => {
      document.querySelectorAll(".mode-card").forEach((c) => c.classList.remove("selected"));
      card.classList.add("selected");
      card.querySelector("input").checked = true;
      populateTeamsDropdown();
    });
  });

  $("cfIdInput").addEventListener("input", () => { updateCfFilenamePreview(); refreshImportSummary(); });
  for (const id of ["teamSelect", "customTeamCity", "customTeamName", "customTeamAbbr", "firstNameInput", "lastNameInput", "jerseyInput", "pos1Select", "heightFtInput", "heightInInput", "weightInput"]) {
    $(id).addEventListener("input", refreshImportSummary);
    $(id).addEventListener("change", refreshImportSummary);
  }

  $("importBtn").addEventListener("click", runImport);
}

init();
