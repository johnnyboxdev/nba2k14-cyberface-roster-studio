/* ============================================================================
   NBA 2K14 Body Creator — Frontend Controller & Zero-CDN WebGL 3D Body Viewer
   Manages Existing Player Picker, Interactive Tattoo Studio, Body Albedo & Skin
   Shading, .ROS Build Editor, and global.iff 3D Body/Female Sculpting Studio.
   ============================================================================ */
(function () {
  "use strict";

  const $ = (id) => document.getElementById(id);

  const bcState = {
    initialized: false,
    filterMode: "custom", // "custom" | "all"
    surface: "body", // "body" | "neck"
    showGuides: true,
    player: null, // read_player dict
    isCustom: true,
    bodyMeta: null,
    baseBodyImg: null, // HTMLImageElement (raw player body_arms)
    baseFaceImg: null, // HTMLImageElement (raw player face_diffuse)
    renderedBodyImg: null, // HTMLImageElement (latest server-rendered body_arms)
    renderedFaceImg: null, // HTMLImageElement (latest server-rendered face_diffuse)
    renderedBodyDataUrl: null,
    donorCfId: null,
    customBodyB64: null,
    layers: [],
    selectedLayerId: null,
    draggingLayer: null,
    dragOffset: { x: 0, y: 0 },
    flashImages: {},
    renderTimer: null,
    // global.iff 3D state
    globalInfo: null,
    selectedGlobalHash: null,
    sculptSliders: {
      bust_size: 0,
      bust_lift: 0,
      bust_spacing: 0,
      waist_slim: 0,
      shoulder_width: 0,
      hip_curve: 0,
      glute_curve: 0,
      arm_thickness: 0,
      leg_thickness: 0,
    },
    preview3dTimer: null,
    mesh3d: null,
  };

  function getGameDir() {
    return ($("gameDirInput")?.value || $("jbGameDirInput")?.value || "").trim();
  }

  function getRosPath() {
    return ($("rosPathInput")?.value || "").trim();
  }

  function notify(msg) {
    if (typeof window.showToast === "function") window.showToast(msg);
    else console.log("[BodyCreator]", msg);
  }

  function getAppState() {
    try {
      // `state` is declared as a top-level `const` in app.js (global lexical scope, not window.state)
      // eslint-disable-next-line no-undef
      return typeof state !== "undefined" ? state : (window.state || {});
    } catch (_) {
      return window.state || {};
    }
  }

  function getConfig() {
    return getAppState()?.config || {};
  }

  function getAllPlayers() {
    return getAppState()?.scan?.roster?.all_players || [];
  }

  // --------------------------------------------------------------------------
  // 1. EXISTING PLAYER PICKER (CUSTOM / ALL)
  // --------------------------------------------------------------------------
  function populatePlayerDropdown() {
    const sel = $("bcPlayerSelect");
    if (!sel) return;
    const all = getAllPlayers();
    if (!all.length) {
      sel.innerHTML = '<option value="">Scan Game & Roster first (click Rescan)...</option>';
      return;
    }
    const q = ($("bcPlayerSearch")?.value || "").trim().toLowerCase();
    const customOnly = bcState.filterMode === "custom";
    const filterFn = (p) =>
      !q ||
      (p.name || "").toLowerCase().includes(q) ||
      (p.team_label || "").toLowerCase().includes(q) ||
      String(p.cf_id || "").includes(q) ||
      String(p.pid || "").includes(q);

    let list = (customOnly ? all.filter((p) => p.is_custom) : all).filter(filterFn);
    let fellBackToAll = false;

    // If Custom Players filter has 0 matches (either no custom players yet or user searched an NBA player),
    // automatically fall back to searching All Players so the searchbar always finds results!
    if (customOnly && list.length === 0) {
      const allMatches = all.filter(filterFn);
      if (allMatches.length > 0) {
        list = allMatches;
        fellBackToAll = true;
      }
    }

    const prev = sel.value;
    if (!list.length) {
      sel.innerHTML = `<option value="">No existing players matched "${escapeHtml(q)}"</option>`;
      return;
    }

    const headerOpt = fellBackToAll && q
      ? `<option value="" disabled>── Showing All Players matching "${escapeHtml(q)}" (${list.length}) ──</option>`
      : "";

    sel.innerHTML = headerOpt + list.slice(0, 400).map((p) => {
      const badge = p.is_custom ? "⭐ " : "";
      const cf = String(p.cf_id || 0).padStart(4, "0");
      return `<option value="${p.pid}">${badge}${escapeHtml(p.name)} — ${escapeHtml(p.team_label || "FA")} (#${p.jersey}, CF png${cf})</option>`;
    }).join("");

    if (prev && list.some((p) => String(p.pid) === prev)) {
      sel.value = prev;
    } else if (list.length > 0) {
      sel.value = String(list[0].pid);
    }
  }

  async function loadSelectedPlayer() {
    const sel = $("bcPlayerSelect");
    const pid = parseInt(sel?.value || "-1", 10);
    if (Number.isNaN(pid) || pid < 0) {
      notify("Select an existing player first.");
      return;
    }
    const game_dir = getGameDir();
    const ros_path = getRosPath();
    if (!ros_path) {
      notify("Set your .ROS path first and click Rescan.");
      return;
    }

    const btn = $("bcReloadPlayerBtn");
    if (btn) { btn.disabled = true; btn.textContent = "Loading..."; }

    try {
      const res = await fetch("/api/body/inspect-player", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ game_dir, ros_path, pid }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || "Failed to inspect player.");

      bcState.player = data.player;
      bcState.isCustom = Boolean(data.is_custom);
      bcState.bodyMeta = data.body || {};
      bcState.donorCfId = null;
      bcState.customBodyB64 = null;
      bcState.layers = [];
      bcState.selectedLayerId = null;
      resetAlbedoSlidersUI();

      const fullName = `${data.player.first_name || ""} ${data.player.last_name || ""}`.trim() || `PID #${pid}`;
      const cfStr = String(data.player.cf_id || 0).padStart(4, "0");
      const pill = $("bcPlayerPill");
      if (pill) {
        pill.className = data.body?.has_iff ? "pill pill-ok" : "pill pill-err";
        pill.textContent = data.body?.has_iff
          ? `${fullName} (png${cfStr}.iff ✓)`
          : `${fullName} (png${cfStr}.iff missing!)`;
      }

      const warn = $("bcVanillaWarn");
      if (warn) {
        warn.style.display = bcState.isCustom ? "none" : "block";
        if ($("bcVanillaCfLabel")) $("bcVanillaCfLabel").textContent = `png${cfStr}.iff`;
      }

      if ($("bcBodySourceHint")) {
        $("bcBodySourceHint").textContent = `Source: ${fullName}'s own png${cfStr}.iff body_arms`;
      }

      // Populate .ROS Build tab inputs from loaded player
      syncBuildInputsFromPlayer(data.player);

      // Load images into canvas & albedo preview
      if (data.body?.has_iff && data.body.body_preview) {
        bcState.baseBodyImg = await loadImg(data.body.body_preview);
        bcState.renderedBodyImg = bcState.baseBodyImg;
        bcState.renderedBodyDataUrl = data.body.body_preview;
        if ($("bcAlbedoPreviewImg")) $("bcAlbedoPreviewImg").src = data.body.body_preview;
        if ($("bcSkinRgbLabel")) $("bcSkinRgbLabel").textContent = (data.body.body_skin_rgb || []).join(", ");
        if ($("bcNeckRgbLabel")) $("bcNeckRgbLabel").textContent = (data.body.face_neck_rgb || []).join(", ");
      } else {
        bcState.baseBodyImg = null;
        bcState.renderedBodyImg = null;
        bcState.renderedBodyDataUrl = null;
        if (data.body?.error) notify(data.body.error);
      }

      if (data.body?.face_preview) {
        bcState.baseFaceImg = await loadImg(data.body.face_preview);
        bcState.renderedFaceImg = bcState.baseFaceImg;
      } else {
        bcState.baseFaceImg = null;
        bcState.renderedFaceImg = null;
      }

      renderLayerList();
      syncLayerInspector();
      drawTattooCanvas();
      notify(`Loaded ${fullName} (png${cfStr}.iff) into Body Creator!`);
    } catch (err) {
      notify(`Error loading player: ${err.message}`);
    } finally {
      if (btn) { btn.disabled = false; btn.textContent = "Load Player"; }
    }
  }

  function loadImg(src) {
    return new Promise((resolve, reject) => {
      const img = new Image();
      img.onload = () => resolve(img);
      img.onerror = reject;
      img.src = src;
    });
  }

  function syncBuildInputsFromPlayer(p) {
    if (!p) return;
    const totalIn = Math.round((p.height_cm || 195) / 2.54);
    const ft = Math.floor(totalIn / 12);
    const inches = totalIn % 12;
    if ($("bcHeightFt")) $("bcHeightFt").value = String(Math.max(4, Math.min(7, ft)));
    if ($("bcHeightIn")) $("bcHeightIn").value = String(Math.max(0, Math.min(11, inches)));
    if ($("bcWeightLbs")) $("bcWeightLbs").value = String(Math.round(p.weight_lbs || 195));
    if ($("bcBodyTypeSelect")) $("bcBodyTypeSelect").value = String(p.body_type ?? 0);
    if ($("bcMuscleToneSelect")) $("bcMuscleToneSelect").value = String(p.muscle_tone ?? 0);
    if ($("bcSkinToneSelect")) $("bcSkinToneSelect").value = String(p.skin_tone ?? 3);
  }

  function resetAlbedoSlidersUI() {
    if ($("bcSkinFinish")) $("bcSkinFinish").value = "0";
    if ($("bcValSkinFinish")) $("bcValSkinFinish").textContent = "0 (Natural)";
    if ($("bcMatchFaceCheck")) $("bcMatchFaceCheck").checked = false;
    if ($("bcAlbedoBright")) $("bcAlbedoBright").value = "1.0";
    if ($("bcValBright")) $("bcValBright").textContent = "1.00";
    if ($("bcAlbedoWarmth")) $("bcAlbedoWarmth").value = "0.0";
    if ($("bcValWarmth")) $("bcValWarmth").textContent = "0.00";
    if ($("bcAlbedoContrast")) $("bcAlbedoContrast").value = "1.0";
    if ($("bcValContrast")) $("bcValContrast").textContent = "1.00";
    if ($("bcAlbedoSat")) $("bcAlbedoSat").value = "1.0";
    if ($("bcValSat")) $("bcValSat").textContent = "1.00";
    if ($("bcTattooCleanupSelect")) $("bcTattooCleanupSelect").value = "off";
  }

  function readAlbedoConfig() {
    return {
      match_face_skin: Boolean($("bcMatchFaceCheck")?.checked),
      tattoo_cleanup: $("bcTattooCleanupSelect")?.value || "off",
      brightness: parseFloat($("bcAlbedoBright")?.value || "1.0"),
      warmth: parseFloat($("bcAlbedoWarmth")?.value || "0.0"),
      contrast: parseFloat($("bcAlbedoContrast")?.value || "1.0"),
      saturation: parseFloat($("bcAlbedoSat")?.value || "1.0"),
      skin_finish: parseFloat($("bcSkinFinish")?.value || "0"),
    };
  }

  // --------------------------------------------------------------------------
  // 2. TATTOO STUDIO (FLASH, TEXT, UPLOAD, INTERACTIVE 512x512 CANVAS)
  // --------------------------------------------------------------------------
  function buildFlashGallery() {
    const grid = $("bcFlashGrid");
    if (!grid) return;
    const presets = getConfig().tattoo_flash_presets || [];
    grid.innerHTML = presets.map((f) => `
      <button type="button" class="bc-flash-item" data-flash="${f.id}" title="${f.note || f.name}">
        <img src="/api/body/flash?id=${encodeURIComponent(f.id)}&color=%23141c24" alt="${f.name}" loading="lazy" />
        <span>${f.name}</span>
      </button>
    `).join("");

    grid.querySelectorAll(".bc-flash-item").forEach((btn) => {
      btn.addEventListener("click", () => {
        const fid = btn.dataset.flash;
        const meta = presets.find((p) => p.id === fid);
        addTattooLayer({
          kind: "flash",
          flash_id: fid,
          label: meta?.name || fid,
          scale: bcState.surface === "neck" ? 0.24 : 0.34,
          ink_color: "#141c24",
        });
      });
    });
  }

  function defaultPosForSurface(surf) {
    if (surf === "neck") return { x: 256, y: 440 };
    return { x: 100, y: 190 }; // Left upper arm/bicep
  }

  function addTattooLayer(opts) {
    if (!bcState.player) {
      notify("Select and load an existing player first!");
      return;
    }
    const surf = opts.surface || bcState.surface;
    const pos = defaultPosForSurface(surf);
    const id = `tat_${Date.now()}_${Math.floor(Math.random() * 999)}`;
    const layer = {
      id,
      surface: surf,
      kind: opts.kind || "flash",
      label: opts.label || "Tattoo",
      flash_id: opts.flash_id || null,
      text: opts.text || "",
      font_style: opts.font_style || "gothic",
      curve: opts.curve || 0.0,
      image_b64: opts.image_b64 || null,
      remove_white_bg: opts.remove_white_bg !== undefined ? Boolean(opts.remove_white_bg) : true,
      white_thresh: 228,
      x: opts.x ?? pos.x,
      y: opts.y ?? pos.y,
      scale: opts.scale ?? 0.35,
      rotation: opts.rotation ?? 0,
      flip_x: Boolean(opts.flip_x),
      flip_y: Boolean(opts.flip_y),
      opacity: opts.opacity ?? 0.82,
      blur: opts.blur ?? 0.45,
      ink_color: opts.ink_color || "#141c24",
      blend_mode: opts.blend_mode || "realistic_ink",
      hidden: false,
    };
    bcState.layers.push(layer);
    bcState.selectedLayerId = id;
    renderLayerList();
    syncLayerInspector();
    scheduleServerRender(120);
  }

  function getSelectedLayer() {
    return bcState.layers.find((l) => l.id === bcState.selectedLayerId) || null;
  }

  function renderLayerList() {
    const box = $("bcLayerList");
    if ($("bcLayerCount")) $("bcLayerCount").textContent = String(bcState.layers.length);
    if (!box) return;
    if (!bcState.layers.length) {
      box.innerHTML = '<div class="hint">No tattoos added yet. Upload a PNG/JPG, add text, or click a flash icon above!</div>';
      return;
    }
    box.innerHTML = bcState.layers.map((ly, idx) => {
      const selCls = ly.id === bcState.selectedLayerId ? "selected" : "";
      const surfTag = ly.surface === "neck" ? "Neck" : "Body";
      return `
        <div class="bc-layer-row ${selCls}" data-id="${ly.id}">
          <div class="bc-layer-row-title">
            <span class="bc-layer-tag">${surfTag}</span>
            <strong style="overflow:hidden; text-overflow:ellipsis; white-space:nowrap;">${idx + 1}. ${escapeHtml(ly.label)}</strong>
          </div>
          <div style="display:flex; gap:4px;">
            <button type="button" class="btn btn-sm btn-secondary bc-ly-eye" data-id="${ly.id}" title="Toggle visibility">${ly.hidden ? "🚫" : "👁️"}</button>
            <button type="button" class="btn btn-sm btn-secondary bc-ly-del" data-id="${ly.id}" style="color:#f87171;" title="Delete">✕</button>
          </div>
        </div>
      `;
    }).join("");

    box.querySelectorAll(".bc-layer-row").forEach((row) => {
      row.addEventListener("click", (e) => {
        if (e.target.closest("button")) return;
        const id = row.dataset.id;
        bcState.selectedLayerId = id;
        const ly = getSelectedLayer();
        if (ly && ly.surface !== bcState.surface) {
          setTattooSurface(ly.surface);
        }
        renderLayerList();
        syncLayerInspector();
        drawTattooCanvas();
      });
    });

    box.querySelectorAll(".bc-ly-eye").forEach((btn) => {
      btn.addEventListener("click", () => {
        const ly = bcState.layers.find((l) => l.id === btn.dataset.id);
        if (!ly) return;
        ly.hidden = !ly.hidden;
        renderLayerList();
        scheduleServerRender(80);
      });
    });

    box.querySelectorAll(".bc-ly-del").forEach((btn) => {
      btn.addEventListener("click", () => {
        bcState.layers = bcState.layers.filter((l) => l.id !== btn.dataset.id);
        if (bcState.selectedLayerId === btn.dataset.id) {
          bcState.selectedLayerId = bcState.layers[bcState.layers.length - 1]?.id || null;
        }
        renderLayerList();
        syncLayerInspector();
        scheduleServerRender(80);
      });
    });
  }

  function syncLayerInspector() {
    const panel = $("bcLayerInspector");
    const ly = getSelectedLayer();
    if (!panel) return;
    if (!ly) {
      panel.style.display = "none";
      return;
    }
    panel.style.display = "block";
    $("bcLayerScale").value = String(ly.scale);
    $("bcValScale").textContent = `${Math.round(ly.scale * 100)}%`;
    $("bcLayerRot").value = String(ly.rotation);
    $("bcValRot").textContent = `${Math.round(ly.rotation)}°`;
    $("bcLayerOpacity").value = String(ly.opacity);
    $("bcValOpacity").textContent = `${Math.round(ly.opacity * 100)}%`;
    $("bcLayerBlur").value = String(ly.blur);
    $("bcValBlur").textContent = `${Number(ly.blur).toFixed(2)}px`;
    $("bcLayerBlend").value = ly.blend_mode || "realistic_ink";
    const isOrig = ly.ink_color === "original";
    $("bcLayerOriginalColor").checked = isOrig;
    if (!isOrig && /^#[0-9a-f]{6}$/i.test(ly.ink_color)) {
      $("bcLayerColor").value = ly.ink_color;
    }
    const curveWrap = $("bcLayerCurveWrap");
    if (curveWrap) {
      curveWrap.style.display = ly.kind === "text" ? "block" : "none";
      $("bcLayerCurve").value = String(ly.curve || 0);
      $("bcValCurve").textContent = Number(ly.curve || 0).toFixed(2);
    }
    renderSnapButtons(ly.surface);
  }

  function renderSnapButtons(surface) {
    const row = $("bcSnapZoneBtns");
    if (!row) return;
    const zones = surface === "neck" ? (getConfig().neck_uv_zones || []) : (getConfig().body_uv_zones || []);
    row.innerHTML = zones.filter((z) => z.id !== "hands").map((z) => {
      const cx = Math.round((z.box[0] + z.box[2]) / 2);
      const cy = Math.round((z.box[1] + z.box[3]) / 2);
      return `<button type="button" class="bc-snap-btn" data-x="${cx}" data-y="${cy}">📍 ${z.label.split("/")[0].trim()}</button>`;
    }).join("");
    row.querySelectorAll(".bc-snap-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        const ly = getSelectedLayer();
        if (!ly) return;
        ly.x = parseFloat(btn.dataset.x);
        ly.y = parseFloat(btn.dataset.y);
        drawTattooCanvas();
        scheduleServerRender(100);
      });
    });
  }

  function setTattooSurface(surf) {
    bcState.surface = surf === "neck" ? "neck" : "body";
    $("bcSurfBody")?.classList.toggle("active", bcState.surface === "body");
    $("bcSurfBody")?.classList.toggle("btn-primary", bcState.surface === "body");
    $("bcSurfBody")?.classList.toggle("btn-secondary", bcState.surface !== "body");
    $("bcSurfNeck")?.classList.toggle("active", bcState.surface === "neck");
    $("bcSurfNeck")?.classList.toggle("btn-primary", bcState.surface === "neck");
    $("bcSurfNeck")?.classList.toggle("btn-secondary", bcState.surface !== "neck");
    if ($("bcCanvasSurfaceTitle")) {
      $("bcCanvasSurfaceTitle").textContent = bcState.surface === "neck"
        ? "face_diffuse — Neck Area 512×512"
        : "body_arms 512×512";
    }
    drawTattooCanvas();
  }

  function drawTattooCanvas() {
    const canvas = $("bcTattooCanvas");
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    ctx.clearRect(0, 0, 512, 512);
    ctx.fillStyle = "#0f172a";
    ctx.fillRect(0, 0, 512, 512);

    const bgImg = bcState.surface === "neck"
      ? (bcState.renderedFaceImg || bcState.baseFaceImg)
      : (bcState.renderedBodyImg || bcState.baseBodyImg);

    if (bgImg) {
      ctx.drawImage(bgImg, 0, 0, 512, 512);
    } else {
      ctx.fillStyle = "#94a3b8";
      ctx.font = "15px system-ui, sans-serif";
      ctx.textAlign = "center";
      ctx.fillText("Load an existing player above to edit tattoos & body albedo", 256, 256);
    }

    // Draw anatomy UV guide zones
    if (bcState.showGuides) {
      const zones = bcState.surface === "neck"
        ? (getConfig().neck_uv_zones || [])
        : (getConfig().body_uv_zones || []);
      ctx.save();
      for (const z of zones) {
        const [x0, y0, x1, y1] = z.box;
        ctx.strokeStyle = z.color || "#38bdf8";
        ctx.lineWidth = 1.5;
        ctx.setLineDash([5, 4]);
        ctx.strokeRect(x0, y0, x1 - x0, y1 - y0);
        ctx.setLineDash([]);
        ctx.fillStyle = "rgba(9,13,22,0.68)";
        ctx.fillRect(x0 + 3, y0 + 3, Math.min(x1 - x0 - 6, z.label.length * 6.3 + 10), 17);
        ctx.fillStyle = z.color || "#e2e8f0";
        ctx.font = "bold 10px system-ui, sans-serif";
        ctx.textAlign = "left";
        ctx.fillText(z.label, x0 + 7, y0 + 15);
      }
      ctx.restore();
    }

    // Draw interactive selection box / center reticle for layers on current surface
    for (const ly of bcState.layers) {
      if (ly.hidden || ly.surface !== bcState.surface) continue;
      const isSel = ly.id === bcState.selectedLayerId;
      const half = Math.max(18, 120 * ly.scale);
      ctx.save();
      ctx.translate(ly.x, ly.y);
      ctx.rotate((ly.rotation || 0) * Math.PI / 180);
      ctx.strokeStyle = isSel ? "#ec4899" : "rgba(255,255,255,0.45)";
      ctx.lineWidth = isSel ? 2 : 1;
      ctx.setLineDash(isSel ? [6, 3] : [3, 4]);
      ctx.strokeRect(-half, -half, half * 2, half * 2);
      ctx.setLineDash([]);
      if (isSel) {
        ctx.fillStyle = "#ec4899";
        ctx.beginPath();
        ctx.arc(0, 0, 4.5, 0, Math.PI * 2);
        ctx.fill();
      }
      ctx.restore();
    }
  }

  function scheduleServerRender(delayMs = 220) {
    if (bcState.renderTimer) clearTimeout(bcState.renderTimer);
    bcState.renderTimer = setTimeout(() => {
      renderServerPreview();
    }, delayMs);
  }

  async function renderServerPreview() {
    if (!bcState.player) return;
    const game_dir = getGameDir();
    const cf_id = bcState.player.cf_id;
    try {
      const res = await fetch("/api/body/render-preview", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          game_dir,
          cf_id,
          donor_cf_id: bcState.donorCfId,
          custom_body_b64: bcState.customBodyB64,
          albedo_cfg: readAlbedoConfig(),
          tattoo_layers: bcState.layers,
        }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || "Render failed");
      if (data.body_preview) {
        bcState.renderedBodyDataUrl = data.body_preview;
        bcState.renderedBodyImg = await loadImg(data.body_preview);
        if ($("bcAlbedoPreviewImg")) $("bcAlbedoPreviewImg").src = data.body_preview;
      }
      if (data.face_preview) {
        bcState.renderedFaceImg = await loadImg(data.face_preview);
      }
      drawTattooCanvas();
    } catch (err) {
      console.warn("[BodyCreator] render preview error:", err);
    }
  }

  async function savePlayerBodyAndTattoos(resultBoxId) {
    if (!bcState.player) {
      notify("Load an existing player first!");
      return;
    }
    const cfStr = String(bcState.player.cf_id || 0).padStart(4, "0");
    if (!bcState.isCustom) {
      const ok = window.confirm(
        `You are editing a vanilla NBA player's png${cfStr}.iff.\n` +
        `An automatic backup will be saved in backups/.\n\nProceed with saving?`
      );
      if (!ok) return;
    }

    const box = $(resultBoxId);
    if (box) {
      box.style.display = "block";
      box.className = "result-box";
      box.innerHTML = "Encoding DXT1/DXT5 mipmaps & patching player .iff...";
    }

    try {
      const res = await fetch("/api/body/save-player", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          game_dir: getGameDir(),
          ros_path: getRosPath(),
          pid: bcState.player.pid,
          cf_id: bcState.player.cf_id,
          donor_cf_id: bcState.donorCfId,
          custom_body_b64: bcState.customBodyB64,
          albedo_cfg: readAlbedoConfig(),
          tattoo_layers: bcState.layers,
          save_albedo: true,
          save_build: false,
        }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || "Save failed");

      if (data.body_preview) {
        bcState.renderedBodyDataUrl = data.body_preview;
        bcState.renderedBodyImg = await loadImg(data.body_preview);
        if ($("bcAlbedoPreviewImg")) $("bcAlbedoPreviewImg").src = data.body_preview;
        drawTattooCanvas();
      }
      const neckNote = data.iff?.updated_face_neck ? " + Neck tattoos patched into face_diffuse!" : "";
      if (box) {
        box.className = "result-box success";
        box.innerHTML = `✅ Saved <code>${data.iff?.iff_file}</code>!${neckNote}<br><small>Auto-backup: <code>${escapeHtml(data.iff?.backup_path || "saved")}</code></small>`;
      }
      notify(`Saved body & tattoos to ${data.iff?.iff_file}!`);
    } catch (err) {
      if (box) {
        box.className = "result-box error";
        box.textContent = `❌ ${err.message}`;
      }
      notify(`Save failed: ${err.message}`);
    }
  }

  async function savePlayerBuildToRos() {
    if (!bcState.player) {
      notify("Load an existing player first!");
      return;
    }
    const ft = parseInt($("bcHeightFt")?.value || "6", 10);
    const inches = parseInt($("bcHeightIn")?.value || "2", 10);
    const height_cm = Math.round(((ft * 12 + inches) * 2.54) * 100) / 100;
    const weight_lbs = parseFloat($("bcWeightLbs")?.value || "195");
    const body_type = parseInt($("bcBodyTypeSelect")?.value || "0", 10);
    const muscle_tone = parseInt($("bcMuscleToneSelect")?.value || "0", 10);
    const skin_tone = parseInt($("bcSkinToneSelect")?.value || "3", 10);

    const box = $("bcBuildResultBox");
    if (box) {
      box.style.display = "block";
      box.className = "result-box";
      box.textContent = "Updating player build in .ROS & recalculating CRC32...";
    }

    try {
      const res = await fetch("/api/body/save-player", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          game_dir: getGameDir(),
          ros_path: getRosPath(),
          pid: bcState.player.pid,
          cf_id: bcState.player.cf_id,
          build_cfg: { height_cm, weight_lbs, body_type, muscle_tone, skin_tone },
          save_albedo: false,
          save_build: true,
        }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || "Failed to update .ROS build.");
      if (data.ros?.player) {
        bcState.player = data.ros.player;
      }
      if (box) {
        box.className = "result-box success";
        box.innerHTML = `✅ Updated build in <code>.ROS</code> (${ft}'${inches}", ${weight_lbs} lbs, Body Type ${body_type}, Muscle Tone ${muscle_tone}). Auto-backup created!`;
      }
      notify("Saved player physical build to .ROS!");
    } catch (err) {
      if (box) {
        box.className = "result-box error";
        box.textContent = `❌ ${err.message}`;
      }
      notify(`Build save failed: ${err.message}`);
    }
  }

  // --------------------------------------------------------------------------
  // 3. GLOBAL.IFF 3D BODY STUDIO + ZERO-CDN WEBGL 3D BODY VIEWER
  // --------------------------------------------------------------------------
  const viewer3d = {
    gl: null,
    prog: null,
    vbo: null,
    nbo: null,
    ibo: null,
    indexCount: 0,
    vertCount: 0,
    isPoints: false,
    yaw: 0.35,
    pitch: 0.08,
    zoom: 2.55,
    targetY: 0.12,
    dragging: false,
    lastX: 0,
    lastY: 0,
  };

  function initWebGL3D() {
    const canvas = $("bcBody3dCanvas");
    if (!canvas || viewer3d.gl) return;
    const gl = canvas.getContext("webgl", { antialias: true, alpha: true });
    if (!gl) {
      if ($("bc3dStatusBadge")) $("bc3dStatusBadge").textContent = "WebGL unavailable in this browser";
      return;
    }
    const vsSrc = `
      attribute vec3 aPos;
      attribute vec3 aNorm;
      uniform mat4 uMvp;
      uniform mat3 uNormMat;
      varying vec3 vNorm;
      varying float vY;
      void main() {
        vNorm = normalize(uNormMat * aNorm);
        vY = aPos.y;
        gl_Position = uMvp * vec4(aPos, 1.0);
        gl_PointSize = 2.2;
      }
    `;
    const fsSrc = `
      precision mediump float;
      varying vec3 vNorm;
      varying float vY;
      void main() {
        vec3 n = normalize(vNorm);
        vec3 l1 = normalize(vec3(0.55, 0.75, 0.85));
        vec3 l2 = normalize(vec3(-0.7, 0.25, -0.5));
        float d1 = max(dot(n, l1), 0.0);
        float d2 = max(dot(n, l2), 0.0) * 0.35;
        float rim = pow(1.0 - abs(n.z), 2.2) * 0.28;
        vec3 baseCol = mix(vec3(0.58, 0.64, 0.76), vec3(0.86, 0.72, 0.66), smoothstep(-0.35, 0.55, vY));
        vec3 col = baseCol * (0.28 + d1 * 0.78 + d2) + vec3(0.32, 0.62, 0.96) * rim;
        gl_FragColor = vec4(col, 1.0);
      }
    `;
    function compile(type, src) {
      const sh = gl.createShader(type);
      gl.shaderSource(sh, src);
      gl.compileShader(sh);
      return sh;
    }
    const prog = gl.createProgram();
    gl.attachShader(prog, compile(gl.VERTEX_SHADER, vsSrc));
    gl.attachShader(prog, compile(gl.FRAGMENT_SHADER, fsSrc));
    gl.linkProgram(prog);
    viewer3d.gl = gl;
    viewer3d.prog = prog;
    viewer3d.vbo = gl.createBuffer();
    viewer3d.nbo = gl.createBuffer();
    viewer3d.ibo = gl.createBuffer();

    // Pointer orbit + wheel zoom
    canvas.addEventListener("pointerdown", (e) => {
      viewer3d.dragging = true;
      viewer3d.lastX = e.clientX;
      viewer3d.lastY = e.clientY;
      canvas.setPointerCapture(e.pointerId);
    });
    canvas.addEventListener("pointermove", (e) => {
      if (!viewer3d.dragging) return;
      const dx = e.clientX - viewer3d.lastX;
      const dy = e.clientY - viewer3d.lastY;
      viewer3d.lastX = e.clientX;
      viewer3d.lastY = e.clientY;
      viewer3d.yaw += dx * 0.011;
      viewer3d.pitch = Math.max(-1.1, Math.min(1.1, viewer3d.pitch + dy * 0.009));
      drawWebGL3D();
    });
    canvas.addEventListener("pointerup", () => { viewer3d.dragging = false; });
    canvas.addEventListener("wheel", (e) => {
      e.preventDefault();
      viewer3d.zoom = Math.max(0.85, Math.min(4.8, viewer3d.zoom + e.deltaY * 0.0018));
      drawWebGL3D();
    }, { passive: false });
  }

  function uploadMesh3D(mesh) {
    initWebGL3D();
    const gl = viewer3d.gl;
    if (!gl || !mesh) return;
    const pos = new Float32Array(mesh.positions || []);
    const idx = mesh.indices || [];
    const nVerts = pos.length / 3;
    const norms = new Float32Array(pos.length);

    if (idx.length >= 3) {
      for (let i = 0; i < idx.length; i += 3) {
        const a = idx[i] * 3, b = idx[i + 1] * 3, c = idx[i + 2] * 3;
        const ux = pos[b] - pos[a], uy = pos[b + 1] - pos[a + 1], uz = pos[b + 2] - pos[a + 2];
        const vx = pos[c] - pos[a], vy = pos[c + 1] - pos[a + 1], vz = pos[c + 2] - pos[a + 2];
        const nx = uy * vz - uz * vy;
        const ny = uz * vx - ux * vz;
        const nz = ux * vy - uy * vx;
        norms[a] += nx; norms[a + 1] += ny; norms[a + 2] += nz;
        norms[b] += nx; norms[b + 1] += ny; norms[b + 2] += nz;
        norms[c] += nx; norms[c + 1] += ny; norms[c + 2] += nz;
      }
      for (let i = 0; i < pos.length; i += 3) {
        const l = Math.hypot(norms[i], norms[i + 1], norms[i + 2]) || 1;
        norms[i] /= l; norms[i + 1] /= l; norms[i + 2] /= l;
      }
      viewer3d.isPoints = false;
      viewer3d.indexCount = idx.length;
      const extUint = gl.getExtension("OES_element_index_uint");
      gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, viewer3d.ibo);
      if (extUint || nVerts > 65535) {
        viewer3d.idxType = gl.UNSIGNED_INT;
        gl.bufferData(gl.ELEMENT_ARRAY_BUFFER, new Uint32Array(idx), gl.STATIC_DRAW);
      } else {
        viewer3d.idxType = gl.UNSIGNED_SHORT;
        gl.bufferData(gl.ELEMENT_ARRAY_BUFFER, new Uint16Array(idx), gl.STATIC_DRAW);
      }
    } else {
      for (let i = 0; i < pos.length; i += 3) {
        norms[i] = 0; norms[i + 1] = 0; norms[i + 2] = 1;
      }
      viewer3d.isPoints = true;
      viewer3d.indexCount = 0;
    }

    viewer3d.vertCount = nVerts;
    gl.bindBuffer(gl.ARRAY_BUFFER, viewer3d.vbo);
    gl.bufferData(gl.ARRAY_BUFFER, pos, gl.STATIC_DRAW);
    gl.bindBuffer(gl.ARRAY_BUFFER, viewer3d.nbo);
    gl.bufferData(gl.ARRAY_BUFFER, norms, gl.STATIC_DRAW);
    drawWebGL3D();
  }

  function mat4Mul(a, b) {
    const out = new Float32Array(16);
    for (let c = 0; c < 4; c++) {
      for (let r = 0; r < 4; r++) {
        out[c * 4 + r] =
          a[0 * 4 + r] * b[c * 4 + 0] +
          a[1 * 4 + r] * b[c * 4 + 1] +
          a[2 * 4 + r] * b[c * 4 + 2] +
          a[3 * 4 + r] * b[c * 4 + 3];
      }
    }
    return out;
  }

  function drawWebGL3D() {
    const gl = viewer3d.gl;
    if (!gl || !viewer3d.prog || !viewer3d.vertCount) return;
    const canvas = $("bcBody3dCanvas");
    const w = canvas.clientWidth || 540;
    const h = canvas.clientHeight || 440;
    if (canvas.width !== w || canvas.height !== h) {
      canvas.width = w;
      canvas.height = h;
    }
    gl.viewport(0, 0, canvas.width, canvas.height);
    gl.clearColor(0, 0, 0, 0);
    gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
    gl.enable(gl.DEPTH_TEST);

    // Perspective matrix
    const aspect = canvas.width / Math.max(1, canvas.height);
    const fov = (40 * Math.PI) / 180;
    const f = 1.0 / Math.tan(fov / 2);
    const near = 0.05, far = 20.0;
    const proj = new Float32Array([
      f / aspect, 0, 0, 0,
      0, f, 0, 0,
      0, 0, (far + near) / (near - far), -1,
      0, 0, (2 * far * near) / (near - far), 0,
    ]);

    const cy = Math.cos(viewer3d.yaw), sy = Math.sin(viewer3d.yaw);
    const cp = Math.cos(viewer3d.pitch), sp = Math.sin(viewer3d.pitch);
    const rotY = new Float32Array([
      cy, 0, -sy, 0,
      0, 1, 0, 0,
      sy, 0, cy, 0,
      0, 0, 0, 1,
    ]);
    const rotX = new Float32Array([
      1, 0, 0, 0,
      0, cp, sp, 0,
      0, -sp, cp, 0,
      0, 0, 0, 1,
    ]);
    const trans = new Float32Array([
      1, 0, 0, 0,
      0, 1, 0, 0,
      0, 0, 1, 0,
      0, -viewer3d.targetY, -viewer3d.zoom, 1,
    ]);

    const rot = mat4Mul(rotX, rotY);
    const mv = mat4Mul(trans, rot);
    const mvp = mat4Mul(proj, mv);
    const normMat = new Float32Array([
      rot[0], rot[1], rot[2],
      rot[4], rot[5], rot[6],
      rot[8], rot[9], rot[10],
    ]);

    gl.useProgram(viewer3d.prog);
    gl.uniformMatrix4fv(gl.getUniformLocation(viewer3d.prog, "uMvp"), false, mvp);
    gl.uniformMatrix3fv(gl.getUniformLocation(viewer3d.prog, "uNormMat"), false, normMat);

    const aPos = gl.getAttribLocation(viewer3d.prog, "aPos");
    gl.bindBuffer(gl.ARRAY_BUFFER, viewer3d.vbo);
    gl.enableVertexAttribArray(aPos);
    gl.vertexAttribPointer(aPos, 3, gl.FLOAT, false, 0, 0);

    const aNorm = gl.getAttribLocation(viewer3d.prog, "aNorm");
    gl.bindBuffer(gl.ARRAY_BUFFER, viewer3d.nbo);
    gl.enableVertexAttribArray(aNorm);
    gl.vertexAttribPointer(aNorm, 3, gl.FLOAT, false, 0, 0);

    if (!viewer3d.isPoints && viewer3d.indexCount > 0) {
      gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, viewer3d.ibo);
      gl.drawElements(gl.TRIANGLES, viewer3d.indexCount, viewer3d.idxType || gl.UNSIGNED_SHORT, 0);
    } else {
      gl.drawArrays(gl.POINTS, 0, viewer3d.vertCount);
    }
  }

  async function scanGlobalBodies() {
    const game_dir = getGameDir();
    const pill = $("bcGlobalPill");
    if (!game_dir) return;
    if (pill) { pill.className = "pill pill-muted"; pill.textContent = "global.iff: Scanning..."; }
    try {
      const res = await fetch("/api/body/global-inspect", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ game_dir }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || "Scan failed");
      bcState.globalInfo = data;

      if (!data.exists) {
        if (pill) { pill.className = "pill pill-err"; pill.textContent = "global.iff: Not found"; }
        if ($("bcGlobalSlotSelect")) $("bcGlobalSlotSelect").innerHTML = '<option value="">global.iff not found in Game Folder</option>';
        return;
      }

      if (pill) {
        pill.className = "pill pill-ok";
        pill.textContent = `global.iff OK (${data.slots.length} body slots)`;
      }

      const sel = $("bcGlobalSlotSelect");
      if (sel) {
        sel.innerHTML = data.slots.map((s) =>
          `<option value="${s.hash}">Slot #${s.index + 1} (${s.hash}) — ${s.suggested_label}</option>`
        ).join("");
        // Auto-select the widest/Heavy slot (rank 4) as default safe Female slot!
        const heavySlot = data.slots.find((s) => s.size_rank === data.slots.length) || data.slots[0];
        if (heavySlot) {
          sel.value = heavySlot.hash;
          bcState.selectedGlobalHash = heavySlot.hash;
          updateGlobalSlotMetrics();
        }
      }

      renderSculptPresetButtons(data.presets || getConfig().body_sculpt_presets || {});
      renderGlobalProfiles(data.profiles);
      if (bcState.selectedGlobalHash) {
        await loadGlobalPreview3D();
      }
    } catch (err) {
      if (pill) { pill.className = "pill pill-err"; pill.textContent = "global.iff: Error"; }
      notify(`global.iff scan error: ${err.message}`);
    }
  }

  function updateGlobalSlotMetrics() {
    const el = $("bcGlobalSlotMetrics");
    const slot = bcState.globalInfo?.slots?.find((s) => s.hash === bcState.selectedGlobalHash);
    if (!el || !slot) return;
    const ax = slot.axes || {};
    el.textContent = `Vertices: ${slot.verts.toLocaleString()} • Parts: ${slot.draw_calls} • Chest W: ${ax.chest_width} • Waist W: ${ax.waist_width} • Hip W: ${ax.hip_width}`;
  }

  function renderSculptPresetButtons(presets) {
    const box = $("bcSculptPresetBtns");
    if (!box) return;
    box.innerHTML = Object.entries(presets).map(([key, p]) =>
      `<button type="button" class="btn btn-sm btn-secondary bc-sculpt-preset-btn" data-key="${key}" title="${escapeHtml(p.note || "")}">${escapeHtml(p.name)}</button>`
    ).join("");
    box.querySelectorAll(".bc-sculpt-preset-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        const p = presets[btn.dataset.key];
        if (!p?.sliders) return;
        for (const [k, v] of Object.entries(p.sliders)) {
          bcState.sculptSliders[k] = v;
          const inp = document.querySelector(`.bc-sculpt-slider[data-key="${k}"]`);
          if (inp) inp.value = String(v);
        }
        updateSculptSliderLabels();
        schedulePreview3D(60);
        notify(`Applied preset: ${p.name}`);
      });
    });
  }

  function updateSculptSliderLabels() {
    const s = bcState.sculptSliders;
    const pct = (v) => `${Math.round(v * 100)}%`;
    if ($("bcValBust")) $("bcValBust").textContent = pct(s.bust_size);
    if ($("bcValBustLift")) $("bcValBustLift").textContent = Number(s.bust_lift).toFixed(2);
    if ($("bcValBustSpace")) $("bcValBustSpace").textContent = Number(s.bust_spacing).toFixed(2);
    if ($("bcValWaist")) $("bcValWaist").textContent = pct(s.waist_slim);
    if ($("bcValShoulder")) $("bcValShoulder").textContent = pct(s.shoulder_width);
    if ($("bcValHip")) $("bcValHip").textContent = pct(s.hip_curve);
    if ($("bcValGlute")) $("bcValGlute").textContent = pct(s.glute_curve);
    if ($("bcValArm")) $("bcValArm").textContent = pct(s.arm_thickness);
    if ($("bcValLeg")) $("bcValLeg").textContent = pct(s.leg_thickness);
  }

  function schedulePreview3D(delay = 280) {
    if (bcState.preview3dTimer) clearTimeout(bcState.preview3dTimer);
    bcState.preview3dTimer = setTimeout(loadGlobalPreview3D, delay);
  }

  async function loadGlobalPreview3D() {
    if (!bcState.selectedGlobalHash) return;
    const badge = $("bc3dStatusBadge");
    if (badge) badge.textContent = "Computing 3D body preview...";
    try {
      const res = await fetch("/api/body/global-preview-3d", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          game_dir: getGameDir(),
          hash: bcState.selectedGlobalHash,
          sliders: bcState.sculptSliders,
        }),
      });
      const mesh = await res.json();
      if (!res.ok) throw new Error(mesh.error || "Preview failed");
      bcState.mesh3d = mesh;
      uploadMesh3D(mesh);
      if (badge) {
        badge.textContent = `${mesh.hash} • ${mesh.preview_verts.toLocaleString()} verts • ${mesh.preview_tris.toLocaleString()} tris`;
      }
    } catch (err) {
      if (badge) badge.textContent = `Preview error: ${err.message}`;
    }
  }

  async function applySculptSlidersToGlobal() {
    if (!bcState.selectedGlobalHash) {
      notify("Scan global.iff and choose a body slot first.");
      return;
    }
    const applyAll = Boolean($("bcApplyAllSlotsCheck")?.checked);
    const box = $("bcGlobalResultBox");
    if (box) {
      box.style.display = "block";
      box.className = "result-box";
      box.textContent = "Backing up Vanilla global.iff (if needed) & writing 3D body vertices...";
    }
    try {
      const res = await fetch("/api/body/global-apply-sculpt", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          game_dir: getGameDir(),
          hash: bcState.selectedGlobalHash,
          sliders: bcState.sculptSliders,
          apply_to_all_slots: applyAll,
        }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || "Failed to patch global.iff");
      renderGlobalProfiles(data.profiles);
      if (box) {
        box.className = "result-box success";
        box.innerHTML = `✅ Sculpted <strong>${data.modified_slots.length}</strong> body slot(s) (${data.modified_slots.join(", ")}) in <code>global.iff</code>!<br><small>Tip: Save this as a named Profile on the right so you can switch back &amp; forth with Vanilla NBA in 1 click.</small>`;
      }
      notify("3D Body sculpt applied to global.iff!");
      // Reset sliders to 0 since deformation is now baked into the slot
      for (const k of Object.keys(bcState.sculptSliders)) bcState.sculptSliders[k] = 0;
      document.querySelectorAll(".bc-sculpt-slider").forEach((inp) => { inp.value = "0"; });
      updateSculptSliderLabels();
      await loadGlobalPreview3D();
    } catch (err) {
      if (box) {
        box.className = "result-box error";
        box.textContent = `❌ ${err.message}`;
      }
      notify(`Sculpt failed: ${err.message}`);
    }
  }

  async function importBodyObjFile(file) {
    if (!file || !bcState.selectedGlobalHash) return;
    const objText = await file.text();
    const applyAll = Boolean($("bcApplyAllSlotsCheck")?.checked);
    const box = $("bcGlobalResultBox");
    if (box) {
      box.style.display = "block";
      box.className = "result-box";
      box.textContent = `Importing Blender .OBJ (${file.name}) into global.iff...`;
    }
    try {
      const res = await fetch("/api/body/global-apply-sculpt", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          game_dir: getGameDir(),
          hash: bcState.selectedGlobalHash,
          obj_text: objText,
          apply_to_all_slots: applyAll,
        }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || "OBJ import failed");
      renderGlobalProfiles(data.profiles);
      if (box) {
        box.className = "result-box success";
        box.innerHTML = `✅ Imported Blender 3D body <code>${escapeHtml(file.name)}</code> into <code>global.iff</code> (${data.modified_slots.join(", ")})!`;
      }
      notify(`Imported ${file.name} into global.iff!`);
      await loadGlobalPreview3D();
    } catch (err) {
      if (box) {
        box.className = "result-box error";
        box.textContent = `❌ ${err.message}`;
      }
      notify(`OBJ import failed: ${err.message}`);
    }
  }

  function renderGlobalProfiles(profData) {
    const list = $("bcProfileList");
    if (!list) return;
    const profiles = profData?.profiles || [];
    const activeId = profData?.active_id || "";
    if (!profiles.length) {
      list.innerHTML = '<div class="hint">No saved global.iff profiles yet.</div>';
      return;
    }
    list.innerHTML = profiles.map((p) => {
      const isAct = p.id === activeId;
      const mb = ((p.size || 0) / (1024 * 1024)).toFixed(1);
      return `
        <div class="bc-profile-row ${isAct ? "active" : ""}">
          <div style="min-width:0; flex:1;">
            <strong>${p.protected ? "🛡️ " : ""}${escapeHtml(p.name)}</strong>
            ${isAct ? '<span class="bc-layer-tag" style="margin-left:6px; background:rgba(34,197,94,0.22); color:#86efac;">ACTIVE</span>' : ""}
            <div class="hint" style="margin:2px 0 0;">${mb} MB • ${escapeHtml(p.created || "")} ${p.note ? "— " + escapeHtml(p.note) : ""}</div>
          </div>
          <div style="display:flex; gap:5px;">
            <button type="button" class="btn btn-sm ${isAct ? "btn-secondary" : "btn-primary"} bc-prof-act" data-id="${p.id}">Activate</button>
            ${p.protected ? "" : `<button type="button" class="btn btn-sm btn-secondary bc-prof-del" data-id="${p.id}" style="color:#f87171;">🗑️</button>`}
          </div>
        </div>
      `;
    }).join("");

    list.querySelectorAll(".bc-prof-act").forEach((btn) => {
      btn.addEventListener("click", async () => {
        try {
          const res = await fetch("/api/body/global-profile-activate", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ game_dir: getGameDir(), profile_id: btn.dataset.id }),
          });
          const data = await res.json();
          if (!res.ok) throw new Error(data.error || "Activation failed");
          renderGlobalProfiles(data.profiles);
          notify(`Switched global.iff to "${data.activated?.name}"!`);
          await loadGlobalPreview3D();
        } catch (err) {
          notify(`Profile switch failed: ${err.message}`);
        }
      });
    });

    list.querySelectorAll(".bc-prof-del").forEach((btn) => {
      btn.addEventListener("click", async () => {
        if (!window.confirm("Delete this saved global.iff profile?")) return;
        try {
          const res = await fetch("/api/body/global-profile-delete", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ game_dir: getGameDir(), profile_id: btn.dataset.id }),
          });
          const data = await res.json();
          if (!res.ok) throw new Error(data.error || "Delete failed");
          renderGlobalProfiles(data.profiles);
          notify("Deleted body profile.");
        } catch (err) {
          notify(`Delete failed: ${err.message}`);
        }
      });
    });
  }

  function escapeHtml(s) {
    return String(s || "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  // --------------------------------------------------------------------------
  // 4. EVENT BINDINGS & INIT
  // --------------------------------------------------------------------------
  function bindEvents() {
    if (bcState.initialized) return;
    bcState.initialized = true;

    // Sub-tabs
    document.querySelectorAll(".bc-subtabs .tab-btn[data-bctab]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const t = btn.dataset.bctab;
        document.querySelectorAll(".bc-subtabs .tab-btn").forEach((b) => b.classList.toggle("active", b === btn));
        document.querySelectorAll("#page-body .bc-panel").forEach((p) => p.classList.toggle("active", p.id === `bctab-${t}`));
        if (t === "body3d" && !bcState.globalInfo) {
          scanGlobalBodies();
        } else if (t === "body3d" && viewer3d.gl) {
          drawWebGL3D();
        }
      });
    });

    // Roster filter pills
    document.querySelectorAll(".bc-filter-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        bcState.filterMode = btn.dataset.filter;
        document.querySelectorAll(".bc-filter-btn").forEach((b) => {
          const act = b === btn;
          b.classList.toggle("active", act);
          b.classList.toggle("btn-primary", act);
          b.classList.toggle("btn-secondary", !act);
        });
        populatePlayerDropdown();
      });
    });

    $("bcPlayerSearch")?.addEventListener("input", populatePlayerDropdown);
    $("bcPlayerSearch")?.addEventListener("keydown", (e) => {
      if (e.key === "Enter") {
        e.preventDefault();
        populatePlayerDropdown();
        if ($("bcPlayerSelect")?.value) loadSelectedPlayer();
      }
    });
    $("bcReloadPlayerBtn")?.addEventListener("click", loadSelectedPlayer);
    $("bcPlayerSelect")?.addEventListener("change", loadSelectedPlayer);
    $("bcRescanBtn")?.addEventListener("click", async () => {
      if (typeof window.scanFolders === "function") await window.scanFolders();
      else if (typeof scanFolders === "function") await scanFolders();
      populatePlayerDropdown();
      scanGlobalBodies();
    });

    // Surface toggle
    $("bcSurfBody")?.addEventListener("click", () => setTattooSurface("body"));
    $("bcSurfNeck")?.addEventListener("click", () => setTattooSurface("neck"));
    $("bcShowGuidesCheck")?.addEventListener("change", (e) => {
      bcState.showGuides = Boolean(e.target.checked);
      drawTattooCanvas();
    });

    // Upload custom tattoo PNG/JPG
    $("bcTattooUploadInput")?.addEventListener("change", (e) => {
      const f = e.target.files?.[0];
      if (!f) return;
      const reader = new FileReader();
      reader.onload = () => {
        addTattooLayer({
          kind: "image",
          label: f.name.replace(/\.[^.]+$/, "").slice(0, 22),
          image_b64: String(reader.result || ""),
          remove_white_bg: Boolean($("bcRemoveWhiteCheck")?.checked),
          ink_color: "original",
          scale: bcState.surface === "neck" ? 0.24 : 0.36,
        });
      };
      reader.readAsDataURL(f);
      e.target.value = "";
    });

    // Add text tattoo
    $("bcAddTextTatBtn")?.addEventListener("click", () => {
      const txt = ($("bcTextTatInput")?.value || "").trim() || "PILIPINAS";
      const font = $("bcTextTatFont")?.value || "gothic";
      addTattooLayer({
        kind: "text",
        label: `"${txt}"`,
        text: txt,
        font_style: font,
        curve: 0,
        scale: bcState.surface === "neck" ? 0.25 : 0.38,
        ink_color: "#141c24",
      });
    });

    // Clear all layers
    $("bcClearLayersBtn")?.addEventListener("click", () => {
      if (!bcState.layers.length) return;
      bcState.layers = [];
      bcState.selectedLayerId = null;
      renderLayerList();
      syncLayerInspector();
      scheduleServerRender(80);
    });

    // Selected layer controls
    const bindLayerSlider = (id, prop, fmt, valId) => {
      $(id)?.addEventListener("input", (e) => {
        const ly = getSelectedLayer();
        if (!ly) return;
        ly[prop] = parseFloat(e.target.value);
        if (valId && $(valId)) $(valId).textContent = fmt(ly[prop]);
        drawTattooCanvas();
        scheduleServerRender(180);
      });
    };
    bindLayerSlider("bcLayerScale", "scale", (v) => `${Math.round(v * 100)}%`, "bcValScale");
    bindLayerSlider("bcLayerRot", "rotation", (v) => `${Math.round(v)}°`, "bcValRot");
    bindLayerSlider("bcLayerOpacity", "opacity", (v) => `${Math.round(v * 100)}%`, "bcValOpacity");
    bindLayerSlider("bcLayerBlur", "blur", (v) => `${v.toFixed(2)}px`, "bcValBlur");
    bindLayerSlider("bcLayerCurve", "curve", (v) => v.toFixed(2), "bcValCurve");

    $("bcLayerBlend")?.addEventListener("change", (e) => {
      const ly = getSelectedLayer();
      if (!ly) return;
      ly.blend_mode = e.target.value;
      scheduleServerRender(100);
    });
    $("bcLayerColor")?.addEventListener("input", (e) => {
      const ly = getSelectedLayer();
      if (!ly) return;
      ly.ink_color = e.target.value;
      if ($("bcLayerOriginalColor")) $("bcLayerOriginalColor").checked = false;
      scheduleServerRender(160);
    });
    $("bcLayerOriginalColor")?.addEventListener("change", (e) => {
      const ly = getSelectedLayer();
      if (!ly) return;
      ly.ink_color = e.target.checked ? "original" : ($("bcLayerColor")?.value || "#141c24");
      scheduleServerRender(100);
    });
    $("bcFlipXBtn")?.addEventListener("click", () => {
      const ly = getSelectedLayer();
      if (!ly) return;
      ly.flip_x = !ly.flip_x;
      scheduleServerRender(80);
    });
    $("bcFlipYBtn")?.addEventListener("click", () => {
      const ly = getSelectedLayer();
      if (!ly) return;
      ly.flip_y = !ly.flip_y;
      scheduleServerRender(80);
    });
    $("bcDupLayerBtn")?.addEventListener("click", () => {
      const ly = getSelectedLayer();
      if (!ly) return;
      // Smart mirror duplicate across left/right arm!
      addTattooLayer({
        ...ly,
        label: `${ly.label} (Copy)`,
        x: Math.max(30, Math.min(482, 512 - ly.x)),
        flip_x: !ly.flip_x,
      });
    });
    $("bcDelLayerBtn")?.addEventListener("click", () => {
      const ly = getSelectedLayer();
      if (!ly) return;
      bcState.layers = bcState.layers.filter((l) => l.id !== ly.id);
      bcState.selectedLayerId = bcState.layers[bcState.layers.length - 1]?.id || null;
      renderLayerList();
      syncLayerInspector();
      scheduleServerRender(80);
    });

    // Interactive Tattoo Canvas Dragging + Wheel Scaling
    const canvas = $("bcTattooCanvas");
    if (canvas) {
      const getCanvasXY = (e) => {
        const rect = canvas.getBoundingClientRect();
        return {
          x: ((e.clientX - rect.left) / rect.width) * 512,
          y: ((e.clientY - rect.top) / rect.height) * 512,
        };
      };
      canvas.addEventListener("pointerdown", (e) => {
        const pt = getCanvasXY(e);
        // Hit-test topmost layer on current surface
        const candidates = [...bcState.layers].reverse().filter((l) => !l.hidden && l.surface === bcState.surface);
        const hit = candidates.find((l) => {
          const r = Math.max(24, 120 * l.scale);
          return Math.abs(pt.x - l.x) <= r && Math.abs(pt.y - l.y) <= r;
        });
        if (hit) {
          bcState.selectedLayerId = hit.id;
          bcState.draggingLayer = hit;
          bcState.dragOffset = { x: pt.x - hit.x, y: pt.y - hit.y };
          canvas.setPointerCapture(e.pointerId);
          renderLayerList();
          syncLayerInspector();
          drawTattooCanvas();
        }
      });
      canvas.addEventListener("pointermove", (e) => {
        if (!bcState.draggingLayer) return;
        const pt = getCanvasXY(e);
        bcState.draggingLayer.x = Math.max(0, Math.min(512, Math.round(pt.x - bcState.dragOffset.x)));
        bcState.draggingLayer.y = Math.max(0, Math.min(512, Math.round(pt.y - bcState.dragOffset.y)));
        drawTattooCanvas();
      });
      canvas.addEventListener("pointerup", () => {
        if (bcState.draggingLayer) {
          bcState.draggingLayer = null;
          scheduleServerRender(90);
        }
      });
      canvas.addEventListener("wheel", (e) => {
        const ly = getSelectedLayer();
        if (!ly || ly.surface !== bcState.surface) return;
        e.preventDefault();
        const delta = e.deltaY < 0 ? 0.03 : -0.03;
        ly.scale = Math.max(0.08, Math.min(1.6, Number((ly.scale + delta).toFixed(2))));
        syncLayerInspector();
        drawTattooCanvas();
        scheduleServerRender(180);
      }, { passive: false });
    }

    $("bcRenderPreviewBtn")?.addEventListener("click", renderServerPreview);
    $("bcSaveTattoosBtn")?.addEventListener("click", () => savePlayerBodyAndTattoos("bcTattooResultBox"));
    $("bcSaveAlbedoBtn")?.addEventListener("click", () => savePlayerBodyAndTattoos("bcAlbedoResultBox"));
    $("bcApplyAlbedoPreviewBtn")?.addEventListener("click", renderServerPreview);

    const downloadBodyPng = () => {
      if (!bcState.renderedBodyDataUrl) {
        notify("Load a player first!");
        return;
      }
      const a = document.createElement("a");
      const cf = String(bcState.player?.cf_id || 0).padStart(4, "0");
      a.href = bcState.renderedBodyDataUrl;
      a.download = `png${cf}_body_arms.png`;
      a.click();
    };
    $("bcDownloadBodyPngBtn")?.addEventListener("click", downloadBodyPng);
    $("bcDownloadRawAlbedoBtn")?.addEventListener("click", downloadBodyPng);

    // Tab 2: Albedo & Skin Finish sliders
    const updateSkinFinishLabel = (val) => {
      const n = parseInt(val, 10);
      let txt = `${n} (Natural)`;
      if (n <= -50) txt = `${n} (Smooth Female)`;
      else if (n < 0) txt = `${n} (Soft Skin)`;
      else if (n >= 50) txt = `+${n} (Ripped / Defined)`;
      else if (n > 0) txt = `+${n} (Athletic)`;
      if ($("bcValSkinFinish")) $("bcValSkinFinish").textContent = txt;
    };
    $("bcSkinFinish")?.addEventListener("input", (e) => {
      updateSkinFinishLabel(e.target.value);
      scheduleServerRender(220);
    });
    document.querySelectorAll(".bc-finish-preset").forEach((btn) => {
      btn.addEventListener("click", () => {
        const v = btn.dataset.val;
        if ($("bcSkinFinish")) $("bcSkinFinish").value = v;
        updateSkinFinishLabel(v);
        scheduleServerRender(100);
      });
    });

    for (const [id, valId] of [
      ["bcAlbedoBright", "bcValBright"],
      ["bcAlbedoWarmth", "bcValWarmth"],
      ["bcAlbedoContrast", "bcValContrast"],
      ["bcAlbedoSat", "bcValSat"],
    ]) {
      $(id)?.addEventListener("input", (e) => {
        if ($(valId)) $(valId).textContent = Number(e.target.value).toFixed(2);
        scheduleServerRender(220);
      });
    }
    $("bcMatchFaceCheck")?.addEventListener("change", () => scheduleServerRender(100));
    $("bcTattooCleanupSelect")?.addEventListener("change", () => scheduleServerRender(100));

    $("bcUseDonorBtn")?.addEventListener("click", () => {
      const val = parseInt($("bcDonorCfInput")?.value || "", 10);
      if (Number.isNaN(val) || val <= 0) {
        notify("Enter a valid donor CF ID (e.g. 195 for Kobe, 1443 for Glen Davis).");
        return;
      }
      bcState.donorCfId = val;
      bcState.customBodyB64 = null;
      if ($("bcBodySourceHint")) $("bcBodySourceHint").textContent = `Source: Donor png${String(val).padStart(4, "0")}.iff body_arms`;
      renderServerPreview();
      notify(`Loaded donor body from png${String(val).padStart(4, "0")}.iff`);
    });

    $("bcResetDonorBtn")?.addEventListener("click", () => {
      bcState.donorCfId = null;
      bcState.customBodyB64 = null;
      if ($("bcDonorCfInput")) $("bcDonorCfInput").value = "";
      if ($("bcBodySourceHint")) $("bcBodySourceHint").textContent = "Source: Player's own body_arms texture";
      renderServerPreview();
    });

    $("bcCustomBodyPngInput")?.addEventListener("change", (e) => {
      const f = e.target.files?.[0];
      if (!f) return;
      const reader = new FileReader();
      reader.onload = () => {
        bcState.customBodyB64 = String(reader.result || "");
        bcState.donorCfId = null;
        if ($("bcBodySourceHint")) $("bcBodySourceHint").textContent = `Source: Custom PNG (${f.name})`;
        renderServerPreview();
        notify(`Loaded custom body PNG: ${f.name}`);
      };
      reader.readAsDataURL(f);
      e.target.value = "";
    });

    // Tab 3: .ROS Build presets & save
    $("bcPresetFemaleGuardBtn")?.addEventListener("click", () => {
      $("bcHeightFt").value = "5";
      $("bcHeightIn").value = "8";
      $("bcWeightLbs").value = "138";
      $("bcBodyTypeSelect").value = "2";
      $("bcMuscleToneSelect").value = "0";
      notify("Applied Female Guard build (5'8\", 138 lbs, Slot 2) — click Save Build to .ROS!");
    });
    $("bcPresetFemaleWingBtn")?.addEventListener("click", () => {
      $("bcHeightFt").value = "6";
      $("bcHeightIn").value = "0";
      $("bcWeightLbs").value = "155";
      $("bcBodyTypeSelect").value = "2";
      $("bcMuscleToneSelect").value = "0";
      notify("Applied Female Wing build (6'0\", 155 lbs, Slot 2) — click Save Build to .ROS!");
    });
    $("bcSaveBuildBtn")?.addEventListener("click", savePlayerBuildToRos);

    // Tab 3: global.iff 3D Studio
    $("bcScanGlobalBtn")?.addEventListener("click", scanGlobalBodies);
    $("bcGlobalSlotSelect")?.addEventListener("change", (e) => {
      bcState.selectedGlobalHash = e.target.value;
      updateGlobalSlotMetrics();
      loadGlobalPreview3D();
    });

    document.querySelectorAll(".bc-sculpt-slider").forEach((inp) => {
      inp.addEventListener("input", () => {
        bcState.sculptSliders[inp.dataset.key] = parseFloat(inp.value);
        updateSculptSliderLabels();
        schedulePreview3D(260);
      });
    });

    $("bcPreview3dBtn")?.addEventListener("click", loadGlobalPreview3D);
    $("bcApplySlidersBtn")?.addEventListener("click", applySculptSlidersToGlobal);

    $("bcExportBodyObjBtn")?.addEventListener("click", () => {
      if (!bcState.selectedGlobalHash) {
        notify("Scan global.iff and choose a body slot first.");
        return;
      }
      const url = `/api/body/global-export-obj?game_dir=${encodeURIComponent(getGameDir())}&hash=${encodeURIComponent(bcState.selectedGlobalHash)}`;
      window.open(url, "_blank");
    });

    $("bcImportBodyObjInput")?.addEventListener("change", (e) => {
      const f = e.target.files?.[0];
      if (f) importBodyObjFile(f);
      e.target.value = "";
    });

    // Camera preset buttons
    document.querySelectorAll(".bc-cam-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        const mode = btn.dataset.cam;
        if (mode === "front") { viewer3d.yaw = 0.0; viewer3d.pitch = 0.05; viewer3d.zoom = 2.5; viewer3d.targetY = 0.1; }
        else if (mode === "threeq") { viewer3d.yaw = 0.55; viewer3d.pitch = 0.08; viewer3d.zoom = 2.4; viewer3d.targetY = 0.12; }
        else if (mode === "side") { viewer3d.yaw = Math.PI / 2; viewer3d.pitch = 0.05; viewer3d.zoom = 2.3; viewer3d.targetY = 0.15; }
        else if (mode === "back") { viewer3d.yaw = Math.PI; viewer3d.pitch = 0.05; viewer3d.zoom = 2.5; viewer3d.targetY = 0.1; }
        else if (mode === "chest") { viewer3d.yaw = 0.45; viewer3d.pitch = 0.05; viewer3d.zoom = 1.25; viewer3d.targetY = 0.42; }
        drawWebGL3D();
      });
    });

    // Save global.iff Profile
    $("bcSaveProfileBtn")?.addEventListener("click", async () => {
      const name = ($("bcProfileNameInput")?.value || "").trim() || "Custom Body Profile";
      try {
        const res = await fetch("/api/body/global-profile-save", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ game_dir: getGameDir(), name, note: "Saved from Body Creator" }),
        });
        const data = await res.json();
        if (!res.ok) throw new Error(data.error || "Save profile failed");
        renderGlobalProfiles(data.profiles);
        if ($("bcProfileNameInput")) $("bcProfileNameInput").value = "";
        notify(`Saved global.iff profile: "${name}"!`);
      } catch (err) {
        notify(`Save profile failed: ${err.message}`);
      }
    });

    buildFlashGallery();
    updateSculptSliderLabels();
    drawTattooCanvas();
  }

  window.BodyCreatorStudio = {
    onEnterPage() {
      bindEvents();
      buildFlashGallery();
      populatePlayerDropdown();
      // Auto-load first player if none loaded yet and roster exists
      if (!bcState.player && $("bcPlayerSelect")?.value) {
        loadSelectedPlayer();
      }
      if (!bcState.globalInfo && getGameDir()) {
        scanGlobalBodies();
      }
    },
    onRosterScanned() {
      bindEvents();
      populatePlayerDropdown();
    },
  };
})();
