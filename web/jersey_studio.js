// NBA 2K14 Team & Pro Jersey Studio — Interactive 2D Drag Canvas + Zero-CDN WebGL 3D Mannequin
// Works alongside app.js (reads global `state`, `$`, `showToast`, `escapeHtml`).

(function () {
  "use strict";

  const PATCH_SLOTS = [
    { key: "chest_logo", label: "Chest Logo / Custom Script", panel: "front", defaultVis: false, defaultSrc: "custom", uvScale: 0.56, maxW: 112, maxH: 64, baseX: 152, baseY: 162 },
    { key: "left_shoulder", label: "Left Shoulder Sponsor", panel: "front", defaultVis: true, defaultSrc: "team", uvScale: 0.56, maxW: 36, maxH: 36, baseX: 98, baseY: 118 },
    { key: "right_shoulder", label: "Right Shoulder Sponsor", panel: "front", defaultVis: false, defaultSrc: "custom", uvScale: 0.56, maxW: 36, maxH: 36, baseX: 206, baseY: 118 },
    { key: "lower_chest", label: "Lower-Front Sponsor (e.g. Smart)", panel: "front", defaultVis: false, defaultSrc: "custom", uvScale: 0.56, maxW: 78, maxH: 34, baseX: 152, baseY: 300 },
    { key: "back_neck", label: "Back-of-Neck Flag / Crest", panel: "back", defaultVis: true, defaultSrc: "team", uvScale: 0.54, maxW: 32, maxH: 26, baseX: 406, baseY: 84 },
    { key: "shorts_left", label: "Shorts Left Leg Logo", panel: "shorts", defaultVis: true, defaultSrc: "team", uvScale: 0.55, maxW: 38, maxH: 38, baseX: 572, baseY: 312 },
    { key: "shorts_right", label: "Shorts Right Leg Logo", panel: "shorts", defaultVis: true, defaultSrc: "team", uvScale: 0.55, maxW: 38, maxH: 38, baseX: 698, baseY: 312 },
  ];

  function defaultPatches() {
    const out = {};
    for (const s of PATCH_SLOTS) {
      out[s.key] = { visible: s.defaultVis, source: s.defaultSrc, dx: 0, dy: 0, scale: 1.0 };
    }
    return out;
  }

  function makeDefaultSlot(isAway = false) {
    return {
      base: isAway ? "#c8102e" : "#f8fafc",
      base2: isAway ? "#9f0c24" : "#e2e8f0",
      accent: isAway ? "#111318" : "#c8102e",
      trim: isAway ? "#ffffff" : "#c8102e",
      trim2: "#111318",
      text: isAway ? "#ffffff" : "#c8102e",
      outline1: "#111318",
      outline2: isAway ? "#c8102e" : "#ffffff",
      pattern: "shohoku_classic",
      collar_style: "triple_stripe",
      shorts_style: "classic_stripe",
      wordmark: "SHOHOKU",
      wordmark_style: "arched",
      wordmark_font: "athletic_block",
      wordmark_size: 1.05,
      wordmark_y: 0,
      wordmark_outline: "double",
      back_text: "",
      show_back_text: false,
      fabric_mesh: 7,
      fresh_normal: true,
      number: "10",
      preview_name: "SAKURAGI",
      patches: defaultPatches(),
      custom_top_png: null,
      custom_shorts_png: null,
    };
  }

  function normalizeSlot(raw, isAway = false) {
    const d = Object.assign(makeDefaultSlot(isAway), raw || {});
    const p = defaultPatches();
    if (raw && raw.patches && typeof raw.patches === "object") {
      for (const s of PATCH_SLOTS) {
        if (raw.patches[s.key]) {
          p[s.key] = Object.assign({}, p[s.key], raw.patches[s.key]);
        }
      }
    }
    d.patches = p;
    return d;
  }

  const pro = {
    initialized: false,
    slot: "home", // 'home' | 'away' | 'alt'
    viewMode: "2d", // '2d' | '3d' | 'uv'
    activeTemplateId: "shohoku",
    selectedPatch: null,
    patchDataUrls: {}, // slotKey -> dataURL
    patchImgObjs: {},  // slotKey -> HTMLImageElement
    customTopImgObjs: { home: null, away: null, alt: null },
    customShortsImgObjs: { home: null, away: null, alt: null },
    hitBoxes: [],      // [{ kind:'patch'|'wordmark', key, x, y, w, h, uvScale }]
    drag: null,
    uvTimer: null,
    uvFetchSeq: 0,
    lastUvTopImg: null,
    lastUvShortsImg: null,
    savedPresets: [],
    // 3D WebGL Mannequin state
    gl3d: null,
    rotY: 0.28,
    rotX: 0.08,
    zoom: 1.0,
    autoSpin: false,
    rafId: null,
    drag3d: null,
  };

  function getSlotDesign(slotName = null) {
    const k = slotName || pro.slot;
    if (!state.jerseys) state.jerseys = {};
    if (!state.jerseys.home || !state.jerseys.home.patches) state.jerseys.home = normalizeSlot(state.jerseys.home, false);
    if (!state.jerseys.away || !state.jerseys.away.patches) state.jerseys.away = normalizeSlot(state.jerseys.away, true);
    if (!state.jerseys.alt || !state.jerseys.alt.patches) state.jerseys.alt = normalizeSlot(state.jerseys.alt, true);
    return state.jerseys[k] || state.jerseys.home;
  }

  function hexToRgbArr(hex) {
    const s = String(hex || "#ffffff").replace("#", "").trim();
    if (s.length !== 6) return [255, 255, 255];
    return [parseInt(s.slice(0, 2), 16), parseInt(s.slice(2, 4), 16), parseInt(s.slice(4, 6), 16)];
  }

  function blendHex(h1, h2, t) {
    const a = hexToRgbArr(h1);
    const b = hexToRgbArr(h2);
    const r = Math.round(a[0] * (1 - t) + b[0] * t);
    const g = Math.round(a[1] * (1 - t) + b[1] * t);
    const bl = Math.round(a[2] * (1 - t) + b[2] * t);
    return `rgb(${r},${g},${bl})`;
  }

  function getCanvasFont(fontKey, sizePx) {
    const sz = Math.max(10, Math.round(sizePx));
    if (fontKey === "condensed") return `900 ${sz}px "Arial Narrow", Impact, "Bahnschrift", sans-serif`;
    if (fontKey === "classic_serif") return `900 ${sz}px Georgia, "Times New Roman", serif`;
    if (fontKey === "bold_sans") return `800 ${sz}px "Segoe UI", Arial, sans-serif`;
    return `900 ${sz}px Impact, "Arial Black", sans-serif`;
  }

  function getPatchImage(slotKey, cfg) {
    if (!cfg || !cfg.visible) return null;
    if (cfg.source === "custom" && pro.patchImgObjs[slotKey]) return pro.patchImgObjs[slotKey];
    if (cfg.source === "team" && state.teamLogoImgObj) return state.teamLogoImgObj;
    if (pro.patchImgObjs[slotKey]) return pro.patchImgObjs[slotKey];
    return null;
  }

  // =========================================================================
  // 1. UI SYNC (Controls <-> Active Slot)
  // =========================================================================

  function loadControlsToUI() {
    const j = getSlotDesign();
    const setVal = (id, v) => { const el = $(id); if (el) el.value = v; };
    setVal("jBaseColor", j.base);
    setVal("jBase2Color", j.base2 || j.base);
    setVal("jAccentColor", j.accent);
    setVal("jTrimColor", j.trim);
    setVal("jTrim2Color", j.trim2 || j.accent);
    setVal("jTextColor", j.text);
    setVal("jOutline1Color", j.outline1 || j.trim);
    setVal("jOutline2Color", j.outline2 || j.base);
    setVal("jPatternSelect", j.pattern || "shohoku_classic");
    setVal("jCollarStyleSelect", j.collar_style || "triple_stripe");
    setVal("jShortsStyleSelect", j.shorts_style || "classic_stripe");
    setVal("jFabricMeshRange", String(j.fabric_mesh ?? 7));
    if ($("valFabricMesh")) $("valFabricMesh").textContent = String(j.fabric_mesh ?? 7);
    if ($("jFreshNormalCheck")) $("jFreshNormalCheck").checked = j.fresh_normal !== false;

    setVal("jWordmarkInput", j.wordmark || "");
    setVal("jWordmarkStyleSelect", j.wordmark_style || "arched");
    setVal("jWordmarkFontSelect", j.wordmark_font || "athletic_block");
    setVal("jWordmarkOutlineSelect", j.wordmark_outline || "double");
    setVal("jWordmarkSizeRange", String(j.wordmark_size ?? 1.05));
    if ($("valWordmarkSize")) $("valWordmarkSize").textContent = `${Number(j.wordmark_size ?? 1.05).toFixed(2)}x`;
    setVal("jWordmarkYRange", String(j.wordmark_y ?? 0));
    if ($("valWordmarkY")) $("valWordmarkY").textContent = String(j.wordmark_y ?? 0);
    if ($("jShowBackTextCheck")) $("jShowBackTextCheck").checked = Boolean(j.show_back_text);
    setVal("jBackTextInput", j.back_text || "");
    setVal("jNumberInput", j.number || "10");
    setVal("jPreviewNameInput", j.preview_name || "SAKURAGI");

    // Custom Photoshop/Canva PNG status
    if ($("customTopStatus")) {
      $("customTopStatus").textContent = j.custom_top_png ? "✅ Custom 1024×512 Top PNG active" : "Using live procedural designer";
      if ($("clearCustomTopBtn")) $("clearCustomTopBtn").style.display = j.custom_top_png ? "inline-block" : "none";
    }
    if ($("customShortsStatus")) {
      $("customShortsStatus").textContent = j.custom_shorts_png ? "✅ Custom 1024×512 Shorts PNG active" : "Using live procedural designer";
      if ($("clearCustomShortsBtn")) $("clearCustomShortsBtn").style.display = j.custom_shorts_png ? "inline-block" : "none";
    }

    renderPatchCardsUI();
  }

  function readControlsFromUI() {
    const j = getSlotDesign();
    const gv = (id, fb) => ($(id) ? $(id).value : fb);
    j.base = gv("jBaseColor", j.base);
    j.base2 = gv("jBase2Color", j.base2);
    j.accent = gv("jAccentColor", j.accent);
    j.trim = gv("jTrimColor", j.trim);
    j.trim2 = gv("jTrim2Color", j.trim2);
    j.text = gv("jTextColor", j.text);
    j.outline1 = gv("jOutline1Color", j.outline1);
    j.outline2 = gv("jOutline2Color", j.outline2);
    j.pattern = gv("jPatternSelect", j.pattern);
    j.collar_style = gv("jCollarStyleSelect", j.collar_style);
    j.shorts_style = gv("jShortsStyleSelect", j.shorts_style);
    j.fabric_mesh = parseInt(gv("jFabricMeshRange", "7"), 10);
    if ($("valFabricMesh")) $("valFabricMesh").textContent = String(j.fabric_mesh);
    j.fresh_normal = Boolean($("jFreshNormalCheck")?.checked ?? true);

    j.wordmark = gv("jWordmarkInput", "").toUpperCase();
    j.wordmark_style = gv("jWordmarkStyleSelect", "arched");
    j.wordmark_font = gv("jWordmarkFontSelect", "athletic_block");
    j.wordmark_outline = gv("jWordmarkOutlineSelect", "double");
    j.wordmark_size = parseFloat(gv("jWordmarkSizeRange", "1.05"));
    if ($("valWordmarkSize")) $("valWordmarkSize").textContent = `${j.wordmark_size.toFixed(2)}x`;
    j.wordmark_y = parseInt(gv("jWordmarkYRange", "0"), 10);
    if ($("valWordmarkY")) $("valWordmarkY").textContent = String(j.wordmark_y);
    j.show_back_text = Boolean($("jShowBackTextCheck")?.checked);
    j.back_text = gv("jBackTextInput", "").toUpperCase();
    j.number = gv("jNumberInput", "10");
    j.preview_name = gv("jPreviewNameInput", "SAKURAGI").toUpperCase();

    draw2d();
    scheduleUvRefresh();
  }

  function renderPatchCardsUI() {
    const grid = $("jerseyPatchesGrid");
    if (!grid) return;
    const j = getSlotDesign();
    grid.innerHTML = "";

    for (const s of PATCH_SLOTS) {
      const cfg = j.patches[s.key] || { visible: false, source: "team", dx: 0, dy: 0, scale: 1.0 };
      const card = document.createElement("div");
      card.className = `pro-patch-card${pro.selectedPatch === s.key ? " selected" : ""}`;
      const hasCustom = Boolean(pro.patchDataUrls[s.key]);

      card.innerHTML = `
        <div class="pro-patch-head">
          <label class="checkbox-label" style="margin:0;">
            <input type="checkbox" class="patch-vis-chk" ${cfg.visible ? "checked" : ""} />
            <strong>${escapeHtml(s.label)}</strong>
          </label>
          <span class="badge" style="font-size:10px;">${s.panel.toUpperCase()}</span>
        </div>
        <div class="pro-patch-controls">
          <select class="patch-src-sel" style="max-width:118px; padding:4px 6px; font-size:11.5px;">
            <option value="team" ${cfg.source === "team" ? "selected" : ""}>Team Logo</option>
            <option value="custom" ${cfg.source === "custom" ? "selected" : ""}>Custom PNG</option>
          </select>
          <label class="btn btn-secondary btn-sm" style="cursor:pointer; font-size:11px; padding:4px 8px;">
            ${hasCustom ? "Replace PNG" : "Upload PNG"}
            <input type="file" class="patch-file-inp" accept="image/*" hidden />
          </label>
          ${hasCustom ? `<button type="button" class="btn btn-secondary btn-sm patch-clr-btn" style="font-size:11px; padding:4px 7px;">✕</button>` : ""}
        </div>
        <div class="pro-patch-sliders">
          <label>Scale <span>${Number(cfg.scale || 1).toFixed(2)}</span>
            <input type="range" class="patch-sc" min="0.30" max="2.20" step="0.05" value="${cfg.scale ?? 1.0}" />
          </label>
          <label>X <span>${Math.round(cfg.dx || 0)}</span>
            <input type="range" class="patch-dx" min="-90" max="90" step="1" value="${cfg.dx ?? 0}" />
          </label>
          <label>Y <span>${Math.round(cfg.dy || 0)}</span>
            <input type="range" class="patch-dy" min="-90" max="90" step="1" value="${cfg.dy ?? 0}" />
          </label>
        </div>
      `;

      card.addEventListener("click", () => {
        if (pro.selectedPatch !== s.key) {
          pro.selectedPatch = s.key;
          grid.querySelectorAll(".pro-patch-card").forEach((c) => c.classList.remove("selected"));
          card.classList.add("selected");
          draw2d();
        }
      });

      card.querySelector(".patch-vis-chk").addEventListener("change", (e) => {
        cfg.visible = e.target.checked;
        draw2d();
        scheduleUvRefresh();
      });

      card.querySelector(".patch-src-sel").addEventListener("change", (e) => {
        cfg.source = e.target.value;
        draw2d();
        scheduleUvRefresh();
      });

      card.querySelector(".patch-file-inp").addEventListener("change", (e) => {
        const file = e.target.files?.[0];
        if (!file) return;
        const reader = new FileReader();
        reader.onload = () => {
          pro.patchDataUrls[s.key] = reader.result;
          const img = new Image();
          img.onload = () => {
            pro.patchImgObjs[s.key] = img;
            cfg.source = "custom";
            cfg.visible = true;
            pro.selectedPatch = s.key;
            renderPatchCardsUI();
            draw2d();
            scheduleUvRefresh();
            showToast(`Loaded custom patch for ${s.label}!`);
          };
          img.src = reader.result;
        };
        reader.readAsDataURL(file);
      });

      const clrBtn = card.querySelector(".patch-clr-btn");
      if (clrBtn) {
        clrBtn.addEventListener("click", (ev) => {
          ev.stopPropagation();
          delete pro.patchDataUrls[s.key];
          delete pro.patchImgObjs[s.key];
          cfg.source = "team";
          renderPatchCardsUI();
          draw2d();
          scheduleUvRefresh();
        });
      }

      const bindRange = (cls, prop, fmt) => {
        const inp = card.querySelector(cls);
        const span = inp.parentElement.querySelector("span");
        inp.addEventListener("input", () => {
          cfg[prop] = parseFloat(inp.value);
          if (span) span.textContent = fmt(cfg[prop]);
          pro.selectedPatch = s.key;
          draw2d();
          scheduleUvRefresh();
        });
      };
      bindRange(".patch-sc", "scale", (v) => v.toFixed(2));
      bindRange(".patch-dx", "dx", (v) => String(Math.round(v)));
      bindRange(".patch-dy", "dy", (v) => String(Math.round(v)));

      grid.appendChild(card);
    }
  }

  // =========================================================================
  // 2. TEMPLATES, PRESETS, INVERT & COPY SLOT
  // =========================================================================

  function renderTemplateChips() {
    const wrap = $("jerseyTemplateChips");
    if (!wrap) return;
    const templates = state.config?.jersey_templates || [];
    wrap.innerHTML = "";
    for (const tpl of templates) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = `pro-tpl-btn${pro.activeTemplateId === tpl.id ? " active" : ""}`;
      btn.title = tpl.desc || tpl.name;
      btn.innerHTML = `
        <span class="pro-tpl-dot" style="background:${tpl.away?.base || "#c8102e"};"></span>
        <span>${escapeHtml(tpl.name)}</span>
      `;
      btn.addEventListener("click", () => applyTemplate(tpl));
      wrap.appendChild(btn);
    }
  }

  function applyTemplate(tpl) {
    pro.activeTemplateId = tpl.id;
    const keepHomePatches = getSlotDesign("home").patches;
    const keepAwayPatches = getSlotDesign("away").patches;
    const keepAltPatches = getSlotDesign("alt").patches;
    state.jerseys.home = normalizeSlot(Object.assign({}, tpl.home, { patches: JSON.parse(JSON.stringify(keepHomePatches)) }), false);
    state.jerseys.away = normalizeSlot(Object.assign({}, tpl.away, { patches: JSON.parse(JSON.stringify(keepAwayPatches)) }), true);
    if (tpl.alt) {
      state.jerseys.alt = normalizeSlot(Object.assign({}, tpl.alt, { patches: JSON.parse(JSON.stringify(keepAltPatches)) }), true);
    } else {
      state.jerseys.alt = normalizeSlot(Object.assign({}, tpl.away, {
        base: tpl.away.accent || "#111318",
        accent: tpl.away.base || "#c8102e",
        patches: JSON.parse(JSON.stringify(keepAltPatches)),
      }), true);
    }
    renderTemplateChips();
    loadControlsToUI();
    draw2d();
    scheduleUvRefresh();
    showToast(`Applied "${tpl.name}" template to Home, Away & Alternate!`);
  }

  function invertHomeAwayColors() {
    const cur = getSlotDesign();
    const otherKey = pro.slot === "home" ? "away" : "home";
    const inv = JSON.parse(JSON.stringify(cur));
    // Smart dark <-> light inversion (e.g. Shohoku Red Away <-> White Home)
    const isLight = (hex) => {
      const [r, g, b] = hexToRgbArr(hex);
      return (r * 0.299 + g * 0.587 + b * 0.114) > 165;
    };
    if (isLight(cur.base)) {
      inv.base = cur.accent !== "#ffffff" && !isLight(cur.accent) ? cur.accent : cur.trim;
      inv.base2 = blendHex(inv.base, "#000000", 0.28);
      inv.accent = isLight(cur.trim2) ? cur.base : cur.trim2;
      inv.trim = cur.base;
      inv.text = "#ffffff";
      inv.outline2 = inv.base;
    } else {
      inv.base = "#f8fafc";
      inv.base2 = "#e2e8f0";
      inv.accent = cur.base;
      inv.trim = cur.base;
      inv.text = cur.base;
      inv.outline2 = "#ffffff";
    }
    // Convert rgb(...) from blendHex to hex for <input type="color">
    const toHex = (c) => {
      if (c.startsWith("#")) return c;
      const m = c.match(/\d+/g);
      if (!m || m.length < 3) return "#111827";
      return "#" + m.slice(0, 3).map((x) => parseInt(x, 10).toString(16).padStart(2, "0")).join("");
    };
    inv.base2 = toHex(inv.base2);
    state.jerseys[otherKey] = normalizeSlot(inv, otherKey === "away");
    switchSlot(otherKey);
    showToast(`Inverted colors into ${otherKey.toUpperCase()} jersey!`);
  }

  function copyCurrentToOtherSlot() {
    const target = pro.slot === "home" ? "away" : (pro.slot === "away" ? "home" : "away");
    state.jerseys[target] = normalizeSlot(JSON.parse(JSON.stringify(getSlotDesign())), target === "away");
    showToast(`Copied ${pro.slot.toUpperCase()} design → ${target.toUpperCase()}!`);
  }

  async function refreshSavedPresets() {
    const sel = $("jerseyPresetSelect");
    if (!sel) return;
    try {
      const res = await fetch("/api/jersey/presets");
      const data = await res.json();
      pro.savedPresets = data.presets || [];
      sel.innerHTML = `<option value="">Saved Presets (${pro.savedPresets.length})...</option>`;
      for (const p of pro.savedPresets) {
        const opt = document.createElement("option");
        opt.value = p.id;
        opt.textContent = p.name;
        sel.appendChild(opt);
      }
    } catch (_) {}
  }

  async function saveCurrentPreset() {
    const defName = `${$("tsCityInput")?.value || getSlotDesign().wordmark || "Custom"} Uniform`.trim();
    const name = window.prompt("Name for this saved jersey preset:", defName);
    if (!name || !name.trim()) return;
    try {
      const res = await fetch("/api/jersey/presets/save", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          name: name.trim(),
          home: getSlotDesign("home"),
          away: getSlotDesign("away"),
          alt: getSlotDesign("alt"),
        }),
      });
      const data = await res.json();
      if (!data.ok) throw new Error(data.error || "Save failed");
      await refreshSavedPresets();
      if ($("jerseyPresetSelect")) $("jerseyPresetSelect").value = data.id;
      showToast(`Saved uniform preset "${data.name}"!`);
    } catch (err) {
      showToast("Preset save failed: " + err.message);
    }
  }

  async function deleteSelectedPreset() {
    const sel = $("jerseyPresetSelect");
    if (!sel || !sel.value) {
      showToast("Select a saved preset first to delete it.");
      return;
    }
    const id = sel.value;
    try {
      await fetch("/api/jersey/presets/delete", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ id }),
      });
      await refreshSavedPresets();
      showToast("Deleted saved preset.");
    } catch (_) {}
  }

  // =========================================================================
  // 3. INTERACTIVE 2D STUDIO CANVAS (Front + Back + Shorts + Drag Patches)
  // =========================================================================

  function drawStyledText2d(ctx, text, cx, cy, fontKey, baseSize, curveStyle, fillHex, out1Hex, out2Hex, outMode, maxW) {
    const txt = (text || "").trim().toUpperCase();
    if (!txt) return;
    let sz = Math.max(11, Math.round(baseSize));
    ctx.font = getCanvasFont(fontKey, sz);
    const mw = ctx.measureText(txt).width;
    if (mw > maxW) {
      sz = Math.max(10, Math.round(sz * (maxW / mw)));
      ctx.font = getCanvasFont(fontKey, sz);
    }
    const chars = [...txt];
    const widths = chars.map((c) => Math.max(4, ctx.measureText(c).width + 1));
    const totalW = widths.reduce((a, b) => a + b, 0);
    const halfSpan = Math.max(1, totalW / 2);
    let curX = cx - halfSpan;

    ctx.save();
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    ctx.lineJoin = "round";

    for (let i = 0; i < chars.length; i++) {
      const ch = chars[i];
      const w = widths[i];
      const gx = curX + w / 2;
      const norm = (gx - cx) / halfSpan;
      let dy = 0;
      let rot = 0;
      if (curveStyle === "arched") {
        const lift = Math.min(18, totalW * 0.12);
        dy = (norm * norm) * lift - lift * 0.45;
        rot = norm * 0.22;
      } else if (curveStyle === "wave") {
        dy = Math.sin(norm * Math.PI) * 7;
        rot = Math.cos(norm * Math.PI) * 0.12;
      } else if (curveStyle === "slanted") {
        dy = -norm * 4;
      }

      ctx.save();
      ctx.translate(gx, cy + dy);
      if (rot) ctx.rotate(rot);
      if (curveStyle === "slanted") ctx.transform(1, 0, -0.22, 1, 0, 0);

      if (outMode === "shadow") {
        ctx.fillStyle = out1Hex;
        ctx.fillText(ch, 3, 3);
        ctx.strokeStyle = out1Hex;
        ctx.lineWidth = 2;
        ctx.strokeText(ch, 0, 0);
      } else if (outMode === "double") {
        ctx.strokeStyle = out2Hex;
        ctx.lineWidth = 5.5;
        ctx.strokeText(ch, 0, 0);
        ctx.strokeStyle = out1Hex;
        ctx.lineWidth = 3;
        ctx.strokeText(ch, 0, 0);
      } else if (outMode === "single") {
        ctx.strokeStyle = out1Hex;
        ctx.lineWidth = 3;
        ctx.strokeText(ch, 0, 0);
      }
      ctx.fillStyle = fillHex;
      ctx.fillText(ch, 0, 0);
      ctx.restore();
      curX += w;
    }
    ctx.restore();
  }

  function drawSunburst2d(ctx, cx, cy, r, count, colorStr) {
    ctx.save();
    ctx.fillStyle = colorStr;
    const startDeg = -165;
    const endDeg = -15;
    const step = (endDeg - startDeg) / count;
    for (let i = 0; i < count; i++) {
      const a0 = ((startDeg + i * step + step * 0.18) * Math.PI) / 180;
      const a1 = ((startDeg + i * step + step * 0.62) * Math.PI) / 180;
      ctx.beginPath();
      ctx.moveTo(cx, cy);
      ctx.lineTo(cx + Math.cos(a0) * r, cy + Math.sin(a0) * r);
      ctx.lineTo(cx + Math.cos(a1) * r, cy + Math.sin(a1) * r);
      ctx.closePath();
      ctx.fill();
    }
    ctx.restore();
  }

  function drawTorso2d(ctx, j, cx, topY, isBack) {
    const drawPath = () => {
      ctx.beginPath();
      ctx.moveTo(cx - 72, topY);
      ctx.lineTo(cx - 34, topY);
      if (isBack) {
        ctx.quadraticCurveTo(cx, topY + 26, cx + 34, topY);
      } else if (j.collar_style === "wishbone" || j.collar_style === "triple_stripe") {
        ctx.lineTo(cx, topY + 56);
        ctx.lineTo(cx + 34, topY);
      } else {
        ctx.quadraticCurveTo(cx, topY + 58, cx + 34, topY);
      }
      ctx.lineTo(cx + 72, topY);
      ctx.quadraticCurveTo(cx + 74, topY + 76, cx + 104, topY + 100);
      ctx.lineTo(cx + 96, topY + 286);
      ctx.lineTo(cx - 96, topY + 286);
      ctx.lineTo(cx - 104, topY + 100);
      ctx.quadraticCurveTo(cx - 74, topY + 76, cx - 72, topY);
      ctx.closePath();
    };

    ctx.save();
    drawPath();
    const useGrad = ["vertical_fade", "pba_sublimated", "gilas_rays"].includes(j.pattern);
    if (useGrad) {
      const g = ctx.createLinearGradient(cx, topY, cx, topY + 286);
      g.addColorStop(0, j.base);
      g.addColorStop(1, j.base2 || j.base);
      ctx.fillStyle = g;
    } else {
      ctx.fillStyle = j.base;
    }
    ctx.fill();
    ctx.clip();

    // Sublimation & panel patterns
    if (j.pattern === "shohoku_classic") {
      for (const sx of [cx - 102, cx + 88]) {
        ctx.fillStyle = j.trim;
        ctx.fillRect(sx, topY + 100, 14, 190);
        ctx.fillStyle = j.trim2 || j.accent;
        ctx.fillRect(sx + 4, topY + 100, 6, 190);
      }
    } else if (j.pattern === "pba_sublimated") {
      ctx.fillStyle = blendHex(j.base, j.accent, 0.28);
      ctx.beginPath(); ctx.moveTo(cx - 105, topY); ctx.lineTo(cx - 32, topY); ctx.lineTo(cx - 65, topY + 88); ctx.lineTo(cx - 105, topY + 70); ctx.closePath(); ctx.fill();
      ctx.beginPath(); ctx.moveTo(cx + 105, topY); ctx.lineTo(cx + 32, topY); ctx.lineTo(cx + 65, topY + 88); ctx.lineTo(cx + 105, topY + 70); ctx.closePath(); ctx.fill();
      // Sharp diagonal geometric side blades
      for (const dir of [-1, 1]) {
        const edge = cx + dir * 102;
        const inner = cx + dir * 72;
        ctx.fillStyle = j.accent;
        ctx.beginPath(); ctx.moveTo(edge, topY + 98); ctx.lineTo(inner, topY + 125); ctx.lineTo(inner, topY + 286); ctx.lineTo(edge, topY + 286); ctx.closePath(); ctx.fill();
        ctx.fillStyle = j.trim;
        ctx.beginPath(); ctx.moveTo(edge, topY + 115); ctx.lineTo(inner, topY + 160); ctx.lineTo(inner, topY + 190); ctx.lineTo(edge, topY + 145); ctx.closePath(); ctx.fill();
        ctx.fillStyle = j.trim2 || j.trim;
        ctx.beginPath(); ctx.moveTo(edge, topY + 205); ctx.lineTo(inner, topY + 250); ctx.lineTo(inner, topY + 280); ctx.lineTo(edge, topY + 235); ctx.closePath(); ctx.fill();
      }
    } else if (j.pattern === "gilas_flag") {
      // Subtle vertical Philippine flag side edge peeking cleanly on Front & Back flanks
      for (const dir of [-1, 1]) {
        const edgeX = dir < 0 ? cx - 104 : cx + 92;
        ctx.fillStyle = isBack ? (j.trim || "#dc0a14") : (j.accent || "#0022b8");
        ctx.fillRect(edgeX, topY + 126, 12, 165);
        ctx.fillStyle = "#ffffff";
        ctx.beginPath();
        ctx.moveTo(edgeX, topY + 100);
        ctx.lineTo(edgeX + 12, topY + 100);
        ctx.lineTo(edgeX + (dir < 0 ? 12 : 0), topY + 132);
        ctx.closePath();
        ctx.fill();
      }
    } else if (j.pattern === "gilas_rays") {
      drawSunburst2d(ctx, cx, topY + 292, 240, 8, blendHex(j.base, j.trim2 || "#fcd116", 0.25));
      for (const dir of [-1, 1]) {
        const x0 = dir < 0 ? cx - 104 : cx + 76;
        ctx.fillStyle = j.accent; ctx.fillRect(x0, topY + 100, 28, 190);
        ctx.fillStyle = j.trim; ctx.fillRect(dir < 0 ? x0 + 18 : x0, topY + 100, 6, 190);
        ctx.fillStyle = j.trim2 || "#fcd116"; ctx.fillRect(dir < 0 ? x0 + 24 : x0 + 6, topY + 100, 4, 190);
      }
    } else if (j.pattern === "diagonal_sash") {
      ctx.fillStyle = j.accent;
      ctx.beginPath();
      if (!isBack) {
        ctx.moveTo(cx - 108, topY + 12); ctx.lineTo(cx - 48, topY + 12); ctx.lineTo(cx + 108, topY + 198); ctx.lineTo(cx + 108, topY + 252); ctx.lineTo(cx + 58, topY + 252); ctx.lineTo(cx - 108, topY + 62);
      } else {
        ctx.moveTo(cx + 108, topY + 12); ctx.lineTo(cx + 48, topY + 12); ctx.lineTo(cx - 108, topY + 198); ctx.lineTo(cx - 108, topY + 252); ctx.lineTo(cx - 58, topY + 252); ctx.lineTo(cx + 108, topY + 62);
      }
      ctx.closePath(); ctx.fill();
      ctx.strokeStyle = j.trim; ctx.lineWidth = 4; ctx.stroke();
    } else if (j.pattern === "pinstripes") {
      ctx.fillStyle = j.accent;
      ctx.globalAlpha = 0.55;
      for (let x = cx - 96; x <= cx + 96; x += 12) ctx.fillRect(x, topY, 2, 290);
      ctx.globalAlpha = 1;
    } else if (j.pattern === "chest_band") {
      ctx.fillStyle = j.accent; ctx.fillRect(cx - 108, topY + 72, 216, 56);
      ctx.fillStyle = j.trim; ctx.fillRect(cx - 108, topY + 68, 216, 4); ctx.fillRect(cx - 108, topY + 128, 216, 4);
    } else if (j.pattern === "chevron") {
      if (!isBack) {
        ctx.fillStyle = j.accent;
        ctx.beginPath(); ctx.moveTo(cx - 108, topY + 74); ctx.lineTo(cx, topY + 132); ctx.lineTo(cx + 108, topY + 74); ctx.lineTo(cx + 108, topY + 106); ctx.lineTo(cx, topY + 164); ctx.lineTo(cx - 108, topY + 106); ctx.closePath(); ctx.fill();
        ctx.strokeStyle = j.trim; ctx.lineWidth = 3.5; ctx.stroke();
      }
    } else if (j.pattern === "diamond_retro") {
      for (const dir of [-1, 1]) {
        const dx = cx + dir * 88;
        ctx.fillStyle = j.accent;
        ctx.beginPath(); ctx.moveTo(dx, topY + 105); ctx.lineTo(dx + 22, topY + 194); ctx.lineTo(dx, topY + 284); ctx.lineTo(dx - 22, topY + 194); ctx.closePath(); ctx.fill();
        ctx.strokeStyle = j.trim; ctx.lineWidth = 3; ctx.stroke();
      }
    }

    if (["side_panels", "chevron", "vertical_fade"].includes(j.pattern)) {
      ctx.fillStyle = j.accent;
      ctx.fillRect(cx - 104, topY + 100, 26, 190);
      ctx.fillRect(cx + 78, topY + 100, 26, 190);
      ctx.fillStyle = j.trim;
      ctx.fillRect(cx - 78, topY + 100, 4, 190);
      ctx.fillRect(cx + 74, topY + 100, 4, 190);
    }

    // Subtle fabric micromesh dots
    if ((j.fabric_mesh ?? 7) > 0) {
      ctx.fillStyle = `rgba(0,0,0,${Math.min(0.16, (j.fabric_mesh || 7) * 0.011)})`;
      for (let yy = topY + 4; yy < topY + 286; yy += 6) {
        const off = ((yy / 6) & 1) * 3;
        for (let xx = cx - 98 + off; xx < cx + 98; xx += 6) {
          ctx.fillRect(xx, yy, 1.5, 1.5);
        }
      }
    }

    // Soft 3D cylindrical cloth shading
    const sh = ctx.createLinearGradient(cx - 104, 0, cx + 104, 0);
    sh.addColorStop(0, "rgba(0,0,0,0.24)");
    sh.addColorStop(0.25, "rgba(255,255,255,0.06)");
    sh.addColorStop(0.75, "rgba(255,255,255,0.04)");
    sh.addColorStop(1, "rgba(0,0,0,0.26)");
    ctx.fillStyle = sh;
    ctx.fillRect(cx - 106, topY, 212, 290);
    ctx.restore();

    // Collar & Armhole piping (Self-Color, Single, Double, Triple Shohoku Stripe, Wishbone)
    ctx.save();
    drawPath();
    ctx.strokeStyle = "rgba(0,0,0,0.45)";
    ctx.lineWidth = 1.6;
    ctx.stroke();

    const strokeRib = (pathFn) => {
      if (j.collar_style === "match_base") {
        ctx.strokeStyle = blendHex(j.base, "#000000", 0.14); ctx.lineWidth = 6; pathFn(); ctx.stroke();
        ctx.strokeStyle = j.base; ctx.lineWidth = 3.8; pathFn(); ctx.stroke();
      } else if (j.collar_style === "triple_stripe") {
        ctx.strokeStyle = j.trim; ctx.lineWidth = 10; pathFn(); ctx.stroke();
        ctx.strokeStyle = j.trim2 || j.accent; ctx.lineWidth = 4.2; pathFn(); ctx.stroke();
      } else if (j.collar_style === "double_stripe" || j.collar_style === "wishbone") {
        ctx.strokeStyle = j.trim; ctx.lineWidth = 8.5; pathFn(); ctx.stroke();
        ctx.strokeStyle = j.trim2 || j.accent; ctx.lineWidth = 3; pathFn(); ctx.stroke();
      } else {
        ctx.strokeStyle = j.trim; ctx.lineWidth = 6.5; pathFn(); ctx.stroke();
      }
    };

    // Neckline rib
    strokeRib(() => {
      ctx.beginPath();
      ctx.moveTo(cx - 34, topY + 1);
      if (isBack) {
        ctx.quadraticCurveTo(cx, topY + 27, cx + 34, topY + 1);
      } else if (j.collar_style === "wishbone" || j.collar_style === "triple_stripe") {
        ctx.lineTo(cx, topY + 56);
        ctx.lineTo(cx + 34, topY + 1);
      } else {
        ctx.quadraticCurveTo(cx, topY + 58, cx + 34, topY + 1);
      }
    });
    // Left & right armholes
    strokeRib(() => {
      ctx.beginPath(); ctx.moveTo(cx - 72, topY + 1); ctx.quadraticCurveTo(cx - 74, topY + 76, cx - 102, topY + 100);
    });
    strokeRib(() => {
      ctx.beginPath(); ctx.moveTo(cx + 72, topY + 1); ctx.quadraticCurveTo(cx + 74, topY + 76, cx + 102, topY + 100);
    });
    ctx.restore();
  }

  function drawShorts2d(ctx, j, cx, topY) {
    const drawPath = () => {
      ctx.beginPath();
      ctx.moveTo(cx - 78, topY);
      ctx.lineTo(cx + 78, topY);
      ctx.lineTo(cx + 96, topY + 162);
      ctx.lineTo(cx + 12, topY + 162);
      ctx.lineTo(cx, topY + 94);
      ctx.lineTo(cx - 12, topY + 162);
      ctx.lineTo(cx - 96, topY + 162);
      ctx.closePath();
    };

    ctx.save();
    drawPath();
    const useGrad = ["vertical_fade", "pba_sublimated", "gilas_rays"].includes(j.pattern) || j.shorts_style === "pba_geometric";
    if (useGrad) {
      const g = ctx.createLinearGradient(cx, topY, cx, topY + 162);
      g.addColorStop(0, j.base); g.addColorStop(1, j.base2 || j.base);
      ctx.fillStyle = g;
    } else {
      ctx.fillStyle = j.base;
    }
    ctx.fill();
    ctx.clip();

    if (j.pattern === "pinstripes") {
      ctx.fillStyle = j.accent; ctx.globalAlpha = 0.55;
      for (let x = cx - 92; x <= cx + 92; x += 12) ctx.fillRect(x, topY + 20, 2, 145);
      ctx.globalAlpha = 1;
    }

    // Side leg styles
    if (j.shorts_style === "gilas_flag") {
      // Split Royal Blue + Crimson Red vertical stripes running to the bottom hem!
      ctx.fillStyle = j.accent || "#0022b8"; ctx.fillRect(cx - 96, topY + 16, 11, 148);
      ctx.fillStyle = j.trim || "#dc0a14"; ctx.fillRect(cx - 85, topY + 16, 11, 148);
      ctx.fillStyle = j.trim || "#dc0a14"; ctx.fillRect(cx + 74, topY + 16, 11, 148);
      ctx.fillStyle = j.accent || "#0022b8"; ctx.fillRect(cx + 85, topY + 16, 11, 148);
    } else if (j.shorts_style === "diamond_cut") {
      for (const dir of [-1, 1]) {
        const sx = cx + dir * 74;
        ctx.fillStyle = j.accent;
        ctx.beginPath(); ctx.moveTo(sx, topY + 28); ctx.lineTo(sx + 24, topY + 92); ctx.lineTo(sx, topY + 150); ctx.lineTo(sx - 24, topY + 92); ctx.closePath(); ctx.fill();
        ctx.strokeStyle = j.trim; ctx.lineWidth = 3.5; ctx.stroke();
      }
    } else if (j.shorts_style === "pba_geometric") {
      for (const dir of [-1, 1]) {
        const x0 = dir < 0 ? cx - 96 : cx + 66;
        ctx.fillStyle = j.accent; ctx.fillRect(x0, topY + 20, 30, 142);
        ctx.fillStyle = j.trim;
        ctx.beginPath(); ctx.moveTo(x0, topY + 42); ctx.lineTo(x0 + 30, topY + 75); ctx.lineTo(x0 + 30, topY + 95); ctx.lineTo(x0, topY + 62); ctx.closePath(); ctx.fill();
        ctx.fillStyle = j.trim2 || j.trim;
        ctx.beginPath(); ctx.moveTo(x0, topY + 104); ctx.lineTo(x0 + 30, topY + 136); ctx.lineTo(x0 + 30, topY + 152); ctx.lineTo(x0, topY + 120); ctx.closePath(); ctx.fill();
      }
    } else if (j.shorts_style === "gilas_rays") {
      drawSunburst2d(ctx, cx - 64, topY + 164, 130, 5, blendHex(j.base, j.trim2 || "#fcd116", 0.28));
      drawSunburst2d(ctx, cx + 64, topY + 164, 130, 5, blendHex(j.base, j.trim2 || "#fcd116", 0.28));
      for (const dir of [-1, 1]) {
        const x0 = dir < 0 ? cx - 92 : cx + 74;
        ctx.fillStyle = j.trim; ctx.fillRect(x0, topY + 20, 18, 142);
        ctx.fillStyle = j.trim2 || "#fcd116"; ctx.fillRect(x0 + 6, topY + 20, 6, 142);
      }
    } else if (j.shorts_style === "classic_stripe") {
      for (const dir of [-1, 1]) {
        const x0 = dir < 0 ? cx - 94 : cx + 70;
        ctx.fillStyle = j.accent; ctx.fillRect(x0, topY + 20, 24, 142);
        ctx.fillStyle = j.trim; ctx.fillRect(x0, topY + 20, 4, 142); ctx.fillRect(x0 + 20, topY + 20, 4, 142);
        if (j.collar_style === "triple_stripe") {
          ctx.fillStyle = j.trim2 || j.accent; ctx.fillRect(x0 + 8, topY + 20, 8, 142);
        }
      }
    }

    // Waistband & Hem trim
    if (j.shorts_style === "gilas_flag" || j.collar_style === "match_base") {
      ctx.fillStyle = blendHex(j.base, "#000000", 0.05); ctx.fillRect(cx - 100, topY, 200, 16);
      ctx.fillStyle = "rgba(0,0,0,0.16)"; ctx.fillRect(cx - 100, topY + 15, 200, 1.5);
      if (j.shorts_style === "gilas_flag") {
        ctx.fillStyle = j.text;
        ctx.font = '800 10px "Segoe UI", Arial, sans-serif';
        ctx.textAlign = "center";
        ctx.textBaseline = "middle";
        ctx.fillText("PHI", cx, topY + 8);
      }
    } else if (j.collar_style === "triple_stripe") {
      ctx.fillStyle = j.trim; ctx.fillRect(cx - 100, topY, 200, 18);
      ctx.fillStyle = j.trim2 || j.accent; ctx.fillRect(cx - 100, topY + 6, 200, 6);
      ctx.fillStyle = j.trim; ctx.fillRect(cx - 100, topY + 148, 200, 14);
      ctx.fillStyle = j.trim2 || j.accent; ctx.fillRect(cx - 100, topY + 153, 200, 5);
    } else {
      ctx.fillStyle = j.accent; ctx.fillRect(cx - 100, topY, 200, 14);
      ctx.fillStyle = j.trim; ctx.fillRect(cx - 100, topY + 14, 200, 4);
      ctx.fillStyle = j.trim; ctx.fillRect(cx - 100, topY + 153, 200, 9);
    }

    // Cloth shading
    const sh = ctx.createLinearGradient(cx - 96, 0, cx + 96, 0);
    sh.addColorStop(0, "rgba(0,0,0,0.22)");
    sh.addColorStop(0.5, "rgba(255,255,255,0.04)");
    sh.addColorStop(1, "rgba(0,0,0,0.24)");
    ctx.fillStyle = sh; ctx.fillRect(cx - 98, topY, 196, 165);
    ctx.restore();

    ctx.save();
    drawPath();
    ctx.strokeStyle = "rgba(0,0,0,0.45)";
    ctx.lineWidth = 1.6;
    ctx.stroke();
    ctx.restore();
  }

  function draw2d(viewOverride = null) {
    const canvas = $("jerseyCanvas");
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    const W = canvas.width;
    const H = canvas.height;
    const slotKey = viewOverride || pro.slot;
    const j = getSlotDesign(slotKey);
    const showGuide = Boolean($("jShowNumberGuideCheck")?.checked ?? true);

    pro.hitBoxes = [];
    ctx.clearRect(0, 0, W, H);

    // Arena backdrop
    const bg = ctx.createRadialGradient(W * 0.45, H * 0.35, 30, W * 0.5, H * 0.5, 480);
    bg.addColorStop(0, "#1d2942");
    bg.addColorStop(1, "#090d16");
    ctx.fillStyle = bg;
    ctx.fillRect(0, 0, W, H);

    // Panel captions
    ctx.fillStyle = "rgba(148,163,184,0.75)";
    ctx.font = '700 11px "Segoe UI", sans-serif';
    ctx.textAlign = "center";
    ctx.fillText(`FRONT (${slotKey.toUpperCase()})`, 152, 24);
    ctx.fillText("BACK", 406, 24);
    ctx.fillText("MATCHING SHORTS", 635, 198);

    // Draw Front Torso, Back Torso & Shorts
    drawTorso2d(ctx, j, 152, 46, false);
    drawTorso2d(ctx, j, 406, 46, true);
    drawShorts2d(ctx, j, 635, 212);

    // Custom Photoshop/Canva overlay badge if active
    if (j.custom_top_png || j.custom_shorts_png) {
      ctx.fillStyle = "rgba(249,115,22,0.9)";
      ctx.font = '700 11px "Segoe UI", sans-serif';
      ctx.textAlign = "right";
      ctx.fillText("🖌️ Custom UV PNG Active (check 3D / UV tab)", W - 14, 22);
    }

    // Chest Wordmark on Front
    const wmY = 152 + Math.round((j.wordmark_y || 0) * 0.56);
    if (j.wordmark) {
      const baseSz = (j.wordmark.length <= 8 ? 26 : (j.wordmark.length <= 12 ? 21 : 17)) * (j.wordmark_size || 1.0);
      drawStyledText2d(
        ctx,
        j.wordmark,
        152,
        wmY,
        j.wordmark_font,
        baseSz,
        j.wordmark_style,
        j.text,
        j.outline1 || j.trim,
        j.outline2 || j.base,
        j.wordmark_outline || "double",
        162
      );
      pro.hitBoxes.push({ kind: "wordmark", key: "wordmark", x: 74, y: wmY - 20, w: 156, h: 40, uvScale: 0.56 });
    }

    // Lower-back text
    if (j.show_back_text) {
      const bt = (j.back_text || $("tsNameInput")?.value || "").trim().toUpperCase();
      if (bt) {
        drawStyledText2d(ctx, bt, 406, 304, j.wordmark_font, 16, "straight", j.text, j.outline1 || j.trim, j.outline2 || j.base, j.wordmark_outline === "none" ? "none" : "single", 140);
      }
    }

    // Dynamic Number & Back Player Name Guide (visual guide only — never baked onto diffuse!)
    if (showGuide) {
      ctx.save();
      ctx.globalAlpha = 0.92;
      // Front number
      drawStyledText2d(ctx, j.number || "10", 152, 232, j.wordmark_font, 66, "straight", j.text, j.outline1 || j.trim, j.outline2 || j.base, j.wordmark_outline || "double", 120);
      // Back player name + large back number
      drawStyledText2d(ctx, j.preview_name || "SAKURAGI", 406, 122, j.wordmark_font, 20, "arched", j.text, j.outline1 || j.trim, j.outline2 || j.base, "single", 136);
      drawStyledText2d(ctx, j.number || "10", 406, 212, j.wordmark_font, 82, "straight", j.text, j.outline1 || j.trim, j.outline2 || j.base, j.wordmark_outline || "double", 130);
      ctx.restore();
    }

    // Draggable Logo & Sponsor Patches
    for (const s of PATCH_SLOTS) {
      const cfg = j.patches?.[s.key];
      const img = getPatchImage(s.key, cfg);
      if (!img) continue;
      const sc = Number(cfg.scale ?? 1.0);
      const maxW = s.maxW * sc;
      const maxH = s.maxH * sc;
      const fit = Math.min(maxW / Math.max(1, img.width), maxH / Math.max(1, img.height));
      const dw = Math.max(10, img.width * fit);
      const dh = Math.max(10, img.height * fit);
      const cx = s.baseX + (cfg.dx || 0) * s.uvScale;
      const cy = s.baseY + (cfg.dy || 0) * s.uvScale;
      const x0 = cx - dw / 2;
      const y0 = cy - dh / 2;

      ctx.drawImage(img, x0, y0, dw, dh);
      pro.hitBoxes.push({ kind: "patch", key: s.key, x: x0, y: y0, w: dw, h: dh, uvScale: s.uvScale });

      if (!viewOverride && pro.selectedPatch === s.key) {
        ctx.save();
        ctx.strokeStyle = "#f97316";
        ctx.lineWidth = 1.8;
        ctx.setLineDash([4, 3]);
        ctx.strokeRect(x0 - 3, y0 - 3, dw + 6, dh + 6);
        ctx.restore();
      }
    }

    // Subtle color swatch legend (plus live Side-View PH Flag preview when gilas_flag is active!)
    ctx.save();
    ctx.fillStyle = "rgba(15,23,42,0.72)";
    ctx.strokeStyle = "rgba(148,163,184,0.22)";
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.roundRect(542, 46, 186, 124, 10);
    ctx.fill();
    ctx.stroke();

    if (j.pattern === "gilas_flag") {
      ctx.fillStyle = "#e2e8f0";
      ctx.font = '700 11px "Segoe UI", sans-serif';
      ctx.textAlign = "left";
      ctx.fillText("SIDE FLAG PANEL", 554, 65);
      // Mini side-profile silhouette with the vertical PH flag under the armhole!
      const fx = 668, fy = 54, fw = 44, fh = 108;
      ctx.save();
      ctx.beginPath(); ctx.roundRect(fx, fy, fw, fh, 5); ctx.clip();
      ctx.fillStyle = j.accent || "#0022b8"; ctx.fillRect(fx, fy, fw / 2, fh);
      ctx.fillStyle = j.trim || "#dc0a14"; ctx.fillRect(fx + fw / 2, fy, fw / 2, fh);
      ctx.fillStyle = "#ffffff";
      ctx.beginPath(); ctx.moveTo(fx, fy); ctx.lineTo(fx + fw, fy); ctx.lineTo(fx + fw / 2, fy + 40); ctx.closePath(); ctx.fill();
      // 8-ray golden sun
      const scx = fx + fw / 2, scy = fy + 15;
      ctx.fillStyle = j.trim2 || "#fcd116";
      for (let r = 0; r < 8; r++) {
        const a = (r * Math.PI) / 4;
        ctx.beginPath();
        ctx.moveTo(scx + Math.cos(a) * 11, scy + Math.sin(a) * 11);
        ctx.lineTo(scx + Math.cos(a + Math.PI / 2) * 1.8, scy + Math.sin(a + Math.PI / 2) * 1.8);
        ctx.lineTo(scx - Math.cos(a + Math.PI / 2) * 1.8, scy - Math.sin(a + Math.PI / 2) * 1.8);
        ctx.closePath(); ctx.fill();
      }
      ctx.beginPath(); ctx.arc(scx, scy, 4.5, 0, Math.PI * 2); ctx.fill();
      // 3 corner stars
      for (const [sx, sy] of [[fx + 7, fy + 6], [fx + fw - 7, fy + 6], [scx, fy + 31]]) {
        ctx.beginPath(); ctx.arc(sx, sy, 2.0, 0, Math.PI * 2); ctx.fill();
      }
      ctx.restore();
      ctx.strokeStyle = "rgba(255,255,255,0.3)";
      ctx.strokeRect(fx, fy, fw, fh);

      ctx.fillStyle = "#94a3b8";
      ctx.font = '600 10.5px "Segoe UI", sans-serif';
      ctx.fillText("Home: White", 554, 86);
      ctx.fillText("Away: Royal Blue", 554, 102);
      ctx.fillText("Alt: Crimson Red", 554, 118);
      ctx.fillStyle = "#38bdf8";
      ctx.fillText("Spin 3D to inspect!", 554, 138);
      const sw = [j.base, j.accent, j.trim, j.trim2 || "#fcd116"];
      sw.forEach((c, idx) => {
        ctx.fillStyle = c; ctx.fillRect(554 + idx * 26, 146, 20, 14);
        ctx.strokeStyle = "rgba(255,255,255,0.35)"; ctx.strokeRect(554 + idx * 26, 146, 20, 14);
      });
    } else {
      ctx.fillStyle = "#e2e8f0";
      ctx.font = '700 12px "Segoe UI", sans-serif';
      ctx.textAlign = "left";
      ctx.fillText("UNIFORM SPEC", 556, 68);
      ctx.fillStyle = "#94a3b8";
      ctx.font = '600 11px "Segoe UI", sans-serif';
      ctx.fillText(`Pattern: ${j.pattern.replace(/_/g, " ")}`, 556, 88);
      ctx.fillText(`Collar: ${j.collar_style.replace(/_/g, " ")}`, 556, 105);
      ctx.fillText(`Shorts: ${j.shorts_style.replace(/_/g, " ")}`, 556, 122);
      const swatches = [j.base, j.base2 || j.base, j.accent, j.trim, j.trim2 || j.accent];
      swatches.forEach((c, idx) => {
        ctx.fillStyle = c;
        ctx.fillRect(556 + idx * 31, 134, 24, 18);
        ctx.strokeStyle = "rgba(255,255,255,0.35)";
        ctx.strokeRect(556 + idx * 31, 134, 24, 18);
      });
    }
    ctx.restore();
  }

  function bind2dCanvasInteraction() {
    const canvas = $("jerseyCanvas");
    if (!canvas) return;
    const toCanvasPt = (e) => {
      const r = canvas.getBoundingClientRect();
      return {
        x: (e.clientX - r.left) * (canvas.width / Math.max(1, r.width)),
        y: (e.clientY - r.top) * (canvas.height / Math.max(1, r.height)),
      };
    };

    const hitTest = (pt) => {
      // Search top-down (patches take priority over wordmark)
      for (let i = pro.hitBoxes.length - 1; i >= 0; i--) {
        const b = pro.hitBoxes[i];
        if (pt.x >= b.x - 6 && pt.x <= b.x + b.w + 6 && pt.y >= b.y - 6 && pt.y <= b.y + b.h + 6) {
          return b;
        }
      }
      return null;
    };

    canvas.addEventListener("mousedown", (e) => {
      const pt = toCanvasPt(e);
      const hit = hitTest(pt);
      if (!hit) {
        if (pro.selectedPatch) {
          pro.selectedPatch = null;
          renderPatchCardsUI();
          draw2d();
        }
        return;
      }
      const j = getSlotDesign();
      if (hit.kind === "patch") {
        pro.selectedPatch = hit.key;
        const cfg = j.patches[hit.key];
        pro.drag = { kind: "patch", key: hit.key, startX: pt.x, startY: pt.y, origDx: cfg.dx || 0, origDy: cfg.dy || 0, uvScale: hit.uvScale };
        renderPatchCardsUI();
        draw2d();
      } else if (hit.kind === "wordmark") {
        pro.drag = { kind: "wordmark", startY: pt.y, origY: j.wordmark_y || 0, uvScale: hit.uvScale };
      }
    });

    window.addEventListener("mousemove", (e) => {
      if (!pro.drag) return;
      const pt = toCanvasPt(e);
      const j = getSlotDesign();
      if (pro.drag.kind === "patch") {
        const cfg = j.patches[pro.drag.key];
        cfg.dx = Math.max(-95, Math.min(95, Math.round(pro.drag.origDx + (pt.x - pro.drag.startX) / pro.drag.uvScale)));
        cfg.dy = Math.max(-95, Math.min(95, Math.round(pro.drag.origDy + (pt.y - pro.drag.startY) / pro.drag.uvScale)));
        draw2d();
      } else if (pro.drag.kind === "wordmark") {
        j.wordmark_y = Math.max(-45, Math.min(55, Math.round(pro.drag.origY + (pt.y - pro.drag.startY) / pro.drag.uvScale)));
        if ($("jWordmarkYRange")) $("jWordmarkYRange").value = String(j.wordmark_y);
        if ($("valWordmarkY")) $("valWordmarkY").textContent = String(j.wordmark_y);
        draw2d();
      }
    });

    window.addEventListener("mouseup", () => {
      if (!pro.drag) return;
      const wasPatch = pro.drag.kind === "patch";
      pro.drag = null;
      if (wasPatch) renderPatchCardsUI();
      scheduleUvRefresh();
    });

    canvas.addEventListener("wheel", (e) => {
      const pt = toCanvasPt(e);
      const hit = hitTest(pt);
      const key = (hit && hit.kind === "patch") ? hit.key : pro.selectedPatch;
      if (!key) return;
      e.preventDefault();
      const j = getSlotDesign();
      const cfg = j.patches?.[key];
      if (!cfg) return;
      const delta = e.deltaY < 0 ? 0.08 : -0.08;
      cfg.scale = Math.max(0.3, Math.min(2.2, Math.round(((cfg.scale || 1.0) + delta) * 100) / 100));
      pro.selectedPatch = key;
      renderPatchCardsUI();
      draw2d();
      scheduleUvRefresh();
    }, { passive: false });
  }

  // =========================================================================
  // 4. BACKEND 1024x512 UV RENDERER (Feeds UV Tab + 3D WebGL Mannequin)
  // =========================================================================

  function scheduleUvRefresh(immediate = false) {
    if (pro.viewMode === "2d" && !immediate) return;
    clearTimeout(pro.uvTimer);
    pro.uvTimer = setTimeout(fetchBackendUvPreview, immediate ? 10 : 180);
  }

  async function fetchBackendUvPreview() {
    const seq = ++pro.uvFetchSeq;
    const j = getSlotDesign();
    try {
      const res = await fetch("/api/jersey/preview-uv", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          design: j,
          logo_png: state.teamLogoDataUrl || state.teamDetails?.current_logo_png || null,
          patch_images: pro.patchDataUrls,
          custom_top_png: j.custom_top_png || null,
          custom_shorts_png: j.custom_shorts_png || null,
          team_back_label: `${$("tsCityInput")?.value || ""} ${$("tsNameInput")?.value || ""}`.trim(),
        }),
      });
      const data = await res.json();
      if (seq !== pro.uvFetchSeq || !data.ok) return;

      if ($("jerseyUvTopImg")) $("jerseyUvTopImg").src = data.jersey_diffuse_png;
      if ($("jerseyUvShortsImg")) $("jerseyUvShortsImg").src = data.shorts_diffuse_png;

      // Upload fresh 1024x512 textures straight into our WebGL 3D mannequin!
      const loadImg = (src) => new Promise((resolve) => {
        const im = new Image();
        im.onload = () => resolve(im);
        im.onerror = () => resolve(null);
        im.src = src;
      });
      const [topIm, shIm] = await Promise.all([
        loadImg(data.jersey_diffuse_png),
        loadImg(data.shorts_diffuse_png),
      ]);
      if (seq !== pro.uvFetchSeq) return;
      pro.lastUvTopImg = topIm;
      pro.lastUvShortsImg = shIm;
      if (pro.gl3d) {
        if (topIm) uploadGlTexture(pro.gl3d, pro.gl3d.texTop, topIm);
        if (shIm) uploadGlTexture(pro.gl3d, pro.gl3d.texShorts, shIm);
        render3dFrame();
      }
    } catch (_) {}
  }

  // =========================================================================
  // 5. ZERO-CDN WEBGL 3D ROTATABLE JERSEY + SHORTS MANNEQUIN
  // =========================================================================

  function buildTorsoMesh() {
    // Athletic basketball jersey shell: Front maps to u=0..0.347, Left Side 0.347..0.445,
    // Back maps to u=0.445..0.884, Right Side 0.884..0.982 (matching NBA 2K14 uh070.iff!)
    const segU = 48;
    const segV = 22;
    const pos = [];
    const nrm = [];
    const uv = [];
    const idx = [];

    for (let iv = 0; iv <= segV; iv++) {
      const vt = iv / segV; // 0 = top shoulder/collar, 1 = bottom hem
      const y = 0.92 - vt * 1.12; // +0.92 down to -0.20
      // Athletic chest -> slight waist taper -> hip flare
      const rx = 0.44 - Math.sin(vt * Math.PI) * 0.045 + vt * 0.025;
      const rz = 0.25 - Math.sin(vt * Math.PI) * 0.02 + Math.sin(vt * 2.2) * 0.025;

      for (let iu = 0; iu <= segU; iu++) {
        const ut = iu / segU; // 0..1 around torso starting from front-left -> front -> right -> back -> left
        const theta = (ut - 0.175) * Math.PI * 2; // front center at theta = 0 (+Z)
        const sx = Math.sin(theta);
        const cz = Math.cos(theta);

        // Sculpt neckline scoop (front V/U dip + back slight dip) & armhole cutouts on top 32%
        let yAdj = y;
        if (vt < 0.28) {
          const topFactor = 1.0 - vt / 0.28;
          // Front neckline dip near cz > 0.65
          if (cz > 0.45) {
            const neck = Math.pow((cz - 0.45) / 0.55, 1.8);
            yAdj -= neck * 0.24 * topFactor;
          }
          // Back neckline subtle dip
          if (cz < -0.55) {
            const bneck = Math.pow((-cz - 0.55) / 0.45, 1.8);
            yAdj -= bneck * 0.10 * topFactor;
          }
          // Armhole side scoop near |sx| > 0.68
          if (Math.abs(sx) > 0.62) {
            const arm = Math.pow((Math.abs(sx) - 0.62) / 0.38, 1.5);
            yAdj -= arm * 0.34 * topFactor;
          }
        }

        const x = sx * rx;
        const z = cz * rz;
        // Normal pointing outward
        const nx = sx / rx;
        const nz = cz / rz;
        const nl = Math.hypot(nx, nz) || 1;
        pos.push(x, yAdj, z);
        nrm.push(nx / nl, 0.08 * (0.5 - vt), nz / nl);

        // Map angle cleanly onto NBA 2K14's exact 1024x512 Front/Side/Back/Side UV bands!
        // Front: angle [-65..+65] -> u [0.01..0.34]
        // Right side: [+65..+115] -> u [0.89..0.98]
        // Back: [+115..+245] -> u [0.45..0.88]
        // Left side: [-115..-65] -> u [0.35..0.44]
        let deg = (theta * 180) / Math.PI;
        while (deg > 180) deg -= 360;
        while (deg < -180) deg += 360;
        let uCoord = 0.172;
        if (deg >= -65 && deg <= 65) {
          uCoord = 0.005 + ((deg + 65) / 130) * 0.340;
        } else if (deg > 65 && deg <= 115) {
          uCoord = 0.885 + ((deg - 65) / 50) * 0.095;
        } else if (deg < -65 && deg >= -115) {
          uCoord = 0.350 + ((-65 - deg) / 50) * 0.092;
        } else {
          // Back: deg from 115..180 and -180..-115
          const bNorm = deg > 0 ? (deg - 115) / 130 : (deg + 360 - 115) / 130;
          uCoord = 0.448 + bNorm * 0.434;
        }
        // Top rim gets collar band (v=0.0..0.045), body gets v=0.05..0.99
        const vCoord = vt < 0.04 ? (vt / 0.04) * 0.045 : 0.05 + ((vt - 0.04) / 0.96) * 0.94;
        uv.push(uCoord, vCoord);
      }
    }

    const row = segU + 1;
    for (let iv = 0; iv < segV; iv++) {
      for (let iu = 0; iu < segU; iu++) {
        const a = iv * row + iu;
        const b = a + 1;
        const c = a + row;
        const d = c + 1;
        idx.push(a, c, b, b, c, d);
      }
    }
    return { pos: new Float32Array(pos), nrm: new Float32Array(nrm), uv: new Float32Array(uv), idx: new Uint16Array(idx) };
  }

  function buildShortsMesh() {
    // Athletic basketball shorts: waistband + 2 flared legs mapping directly onto 1024x512 shorts diffuse!
    const pos = [];
    const nrm = [];
    const uv = [];
    const idx = [];
    let baseV = 0;

    function addTube(cx, yTop, yBot, rxTop, rzTop, rxBot, rzBot, segU, segV, uStart, uSpan, vStart, vEnd) {
      for (let iv = 0; iv <= segV; iv++) {
        const vt = iv / segV;
        const y = yTop + (yBot - yTop) * vt;
        const rx = rxTop + (rxBot - rxTop) * vt;
        const rz = rzTop + (rzBot - rzTop) * vt;
        for (let iu = 0; iu <= segU; iu++) {
          const ut = iu / segU;
          const th = ut * Math.PI * 2;
          const sx = Math.sin(th);
          const cz = Math.cos(th);
          pos.push(cx + sx * rx, y, cz * rz);
          const nl = Math.hypot(sx / rx, cz / rz) || 1;
          nrm.push((sx / rx) / nl, 0, (cz / rz) / nl);
          uv.push((uStart + ut * uSpan) % 1.0, vStart + vt * (vEnd - vStart));
        }
      }
      const row = segU + 1;
      for (let iv = 0; iv < segV; iv++) {
        for (let iu = 0; iu < segU; iu++) {
          const a = baseV + iv * row + iu;
          const b = a + 1;
          const c = a + row;
          const d = c + 1;
          idx.push(a, c, b, b, c, d);
        }
      }
      baseV += (segV + 1) * row;
    }

    // Waistband + hip pelvis band (y = -0.22 down to -0.46)
    addTube(0, -0.22, -0.46, 0.43, 0.27, 0.46, 0.29, 40, 6, 0.0, 1.0, 0.0, 0.34);
    // Left leg (side stripe centered around x = -0.23, UV centered at 0.36)
    addTube(-0.22, -0.44, -1.04, 0.23, 0.26, 0.25, 0.27, 28, 8, 0.11, 0.50, 0.30, 0.995);
    // Right leg (side stripe centered around x = +0.23, UV centered at 0.78)
    addTube(0.22, -0.44, -1.04, 0.23, 0.26, 0.25, 0.27, 28, 8, 0.53, 0.50, 0.30, 0.995);

    return { pos: new Float32Array(pos), nrm: new Float32Array(nrm), uv: new Float32Array(uv), idx: new Uint16Array(idx) };
  }

  function uploadGlTexture(ctx3d, tex, img) {
    const gl = ctx3d.gl;
    gl.bindTexture(gl.TEXTURE_2D, tex);
    gl.pixelStorei(gl.UNPACK_FLIP_Y_WEBGL, false);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, img);
  }

  function initWebGL3d() {
    if (pro.gl3d) return pro.gl3d;
    const canvas = $("jersey3dCanvas");
    if (!canvas) return null;
    const gl = canvas.getContext("webgl", { antialias: true, alpha: true });
    if (!gl) return null;

    const vsSrc = `
      attribute vec3 aPos;
      attribute vec3 aNrm;
      attribute vec2 aUv;
      uniform mat4 uMvp;
      uniform mat3 uNrmMat;
      varying vec3 vNrm;
      varying vec2 vUv;
      void main() {
        vNrm = normalize(uNrmMat * aNrm);
        vUv = aUv;
        gl_Position = uMvp * vec4(aPos, 1.0);
      }
    `;
    const fsSrc = `
      precision mediump float;
      uniform sampler2D uTex;
      varying vec3 vNrm;
      varying vec2 vUv;
      void main() {
        vec3 n = normalize(gl_FrontFacing ? vNrm : -vNrm);
        vec3 keyL = normalize(vec3(0.45, 0.65, 0.85));
        vec3 fillL = normalize(vec3(-0.65, 0.20, 0.55));
        float diff1 = max(dot(n, keyL), 0.0);
        float diff2 = max(dot(n, fillL), 0.0) * 0.35;
        float rim = pow(1.0 - max(dot(n, vec3(0.0, 0.0, 1.0)), 0.0), 2.5) * 0.22;
        float light = 0.42 + diff1 * 0.58 + diff2 + rim;
        vec4 texel = texture2D(uTex, vUv);
        gl_FragColor = vec4(texel.rgb * light, 1.0);
      }
    `;

    const compile = (type, src) => {
      const sh = gl.createShader(type);
      gl.shaderSource(sh, src);
      gl.compileShader(sh);
      return sh;
    };
    const prog = gl.createProgram();
    gl.attachShader(prog, compile(gl.VERTEX_SHADER, vsSrc));
    gl.attachShader(prog, compile(gl.FRAGMENT_SHADER, fsSrc));
    gl.linkProgram(prog);
    gl.useProgram(prog);

    const makeMeshBuf = (m) => {
      const bPos = gl.createBuffer(); gl.bindBuffer(gl.ARRAY_BUFFER, bPos); gl.bufferData(gl.ARRAY_BUFFER, m.pos, gl.STATIC_DRAW);
      const bNrm = gl.createBuffer(); gl.bindBuffer(gl.ARRAY_BUFFER, bNrm); gl.bufferData(gl.ARRAY_BUFFER, m.nrm, gl.STATIC_DRAW);
      const bUv = gl.createBuffer(); gl.bindBuffer(gl.ARRAY_BUFFER, bUv); gl.bufferData(gl.ARRAY_BUFFER, m.uv, gl.STATIC_DRAW);
      const bIdx = gl.createBuffer(); gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, bIdx); gl.bufferData(gl.ELEMENT_ARRAY_BUFFER, m.idx, gl.STATIC_DRAW);
      return { bPos, bNrm, bUv, bIdx, count: m.idx.length };
    };

    const makeBlankTex = () => {
      const t = gl.createTexture();
      gl.bindTexture(gl.TEXTURE_2D, t);
      gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, 1, 1, 0, gl.RGBA, gl.UNSIGNED_BYTE, new Uint8Array([210, 215, 225, 255]));
      return t;
    };

    pro.gl3d = {
      gl,
      prog,
      aPos: gl.getAttribLocation(prog, "aPos"),
      aNrm: gl.getAttribLocation(prog, "aNrm"),
      aUv: gl.getAttribLocation(prog, "aUv"),
      uMvp: gl.getUniformLocation(prog, "uMvp"),
      uNrmMat: gl.getUniformLocation(prog, "uNrmMat"),
      uTex: gl.getUniformLocation(prog, "uTex"),
      torso: makeMeshBuf(buildTorsoMesh()),
      shorts: makeMeshBuf(buildShortsMesh()),
      texTop: makeBlankTex(),
      texShorts: makeBlankTex(),
    };

    if (pro.lastUvTopImg) uploadGlTexture(pro.gl3d, pro.gl3d.texTop, pro.lastUvTopImg);
    if (pro.lastUvShortsImg) uploadGlTexture(pro.gl3d, pro.gl3d.texShorts, pro.lastUvShortsImg);

    // Mouse drag 360° orbit + zoom
    canvas.addEventListener("mousedown", (e) => {
      pro.autoSpin = false;
      pro.drag3d = { x: e.clientX, y: e.clientY, ry: pro.rotY, rx: pro.rotX };
    });
    window.addEventListener("mousemove", (e) => {
      if (!pro.drag3d) return;
      pro.rotY = pro.drag3d.ry + (e.clientX - pro.drag3d.x) * 0.012;
      pro.rotX = Math.max(-0.65, Math.min(0.65, pro.drag3d.rx + (e.clientY - pro.drag3d.y) * 0.008));
      render3dFrame();
    });
    window.addEventListener("mouseup", () => { pro.drag3d = null; });
    canvas.addEventListener("wheel", (e) => {
      e.preventDefault();
      pro.zoom = Math.max(0.65, Math.min(1.65, pro.zoom + (e.deltaY < 0 ? 0.08 : -0.08)));
      render3dFrame();
    }, { passive: false });

    return pro.gl3d;
  }

  function render3dFrame() {
    const ctx3d = pro.gl3d;
    if (!ctx3d || pro.viewMode !== "3d") return;
    const gl = ctx3d.gl;
    const canvas = $("jersey3dCanvas");
    gl.viewport(0, 0, canvas.width, canvas.height);
    gl.clearColor(0.055, 0.08, 0.135, 1.0);
    gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
    gl.enable(gl.DEPTH_TEST);

    // Build Perspective * Translation * RotX * RotY matrix (column-major WebGL)
    const aspect = canvas.width / Math.max(1, canvas.height);
    const fov = 40 * (Math.PI / 180);
    const f = 1.0 / Math.tan(fov / 2);
    const near = 0.1, far = 20.0;
    const zCam = -3.35 / pro.zoom;
    const cy = Math.cos(pro.rotY), sy = Math.sin(pro.rotY);
    const cx = Math.cos(pro.rotX), sx = Math.sin(pro.rotX);

    // R = Rx * Ry
    const r00 = cy,      r01 = 0,  r02 = sy;
    const r10 = sx * sy, r11 = cx, r12 = -sx * cy;
    const r20 = -cx * sy,r21 = sx, r22 = cx * cy;

    // Model-View (shift vertical center slightly +0.06)
    const tx = 0, ty = 0.06, tz = zCam;
    const a = f / aspect;
    const nf = 1 / (near - far);
    const p22 = (far + near) * nf;
    const p32 = 2 * far * near * nf;

    const mvp = new Float32Array([
      a * r00,  f * r10,  p22 * r20, -r20,
      a * r01,  f * r11,  p22 * r21, -r21,
      a * r02,  f * r12,  p22 * r22, -r22,
      a * tx,   f * ty,   p22 * tz + p32, -tz,
    ]);
    const nrmMat = new Float32Array([r00, r10, r20, r01, r11, r21, r02, r12, r22]);

    gl.useProgram(ctx3d.prog);
    gl.uniformMatrix4fv(ctx3d.uMvp, false, mvp);
    gl.uniformMatrix3fv(ctx3d.uNrmMat, false, nrmMat);
    gl.uniform1i(ctx3d.uTex, 0);

    const drawPart = (buf, tex) => {
      gl.activeTexture(gl.TEXTURE0);
      gl.bindTexture(gl.TEXTURE_2D, tex);
      gl.bindBuffer(gl.ARRAY_BUFFER, buf.bPos);
      gl.enableVertexAttribArray(ctx3d.aPos);
      gl.vertexAttribPointer(ctx3d.aPos, 3, gl.FLOAT, false, 0, 0);
      gl.bindBuffer(gl.ARRAY_BUFFER, buf.bNrm);
      gl.enableVertexAttribArray(ctx3d.aNrm);
      gl.vertexAttribPointer(ctx3d.aNrm, 3, gl.FLOAT, false, 0, 0);
      gl.bindBuffer(gl.ARRAY_BUFFER, buf.bUv);
      gl.enableVertexAttribArray(ctx3d.aUv);
      gl.vertexAttribPointer(ctx3d.aUv, 2, gl.FLOAT, false, 0, 0);
      gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, buf.bIdx);
      gl.drawElements(gl.TRIANGLES, buf.count, gl.UNSIGNED_SHORT, 0);
    };

    drawPart(ctx3d.torso, ctx3d.texTop);
    drawPart(ctx3d.shorts, ctx3d.texShorts);
  }

  function start3dLoop() {
    if (pro.rafId) return;
    const tick = () => {
      if (pro.viewMode !== "3d") {
        pro.rafId = null;
        return;
      }
      if (pro.autoSpin && !pro.drag3d) {
        pro.rotY += 0.012;
        render3dFrame();
      }
      pro.rafId = requestAnimationFrame(tick);
    };
    pro.rafId = requestAnimationFrame(tick);
  }

  // =========================================================================
  // 6. SLOT, VIEWPORT & SUBTAB SWITCHING + EXPORT / IMPORT
  // =========================================================================

  function switchSlot(slotName) {
    pro.slot = slotName;
    state.jerseyView = slotName;
    document.querySelectorAll("#jerseySlotBar .subtab-btn").forEach((b) => {
      b.classList.toggle("active", b.dataset.jslot === slotName);
    });
    loadControlsToUI();
    draw2d();
    scheduleUvRefresh(pro.viewMode !== "2d");
  }

  function switchViewportMode(mode) {
    pro.viewMode = mode;
    document.querySelectorAll("#jerseyViewportTabs .jb-pill-btn").forEach((b) => {
      b.classList.toggle("active", b.dataset.vmode === mode);
    });
    if ($("jerseyCanvas")) $("jerseyCanvas").style.display = mode === "2d" ? "block" : "none";
    if ($("jersey3dWrap")) $("jersey3dWrap").style.display = mode === "3d" ? "block" : "none";
    if ($("jerseyUvWrap")) $("jerseyUvWrap").style.display = mode === "uv" ? "block" : "none";
    if ($("jerseyDragHint")) {
      $("jerseyDragHint").textContent =
        mode === "2d" ? "Drag patches on canvas · Scroll to resize"
          : (mode === "3d" ? "Drag 3D mannequin to rotate 360° · Live game UV texture"
            : "Exact 1024×512 NBA 2K14 DXT5 diffuse sheets");
    }
    if (mode === "3d") {
      initWebGL3d();
      render3dFrame();
      start3dLoop();
      scheduleUvRefresh(true);
    } else if (mode === "uv") {
      scheduleUvRefresh(true);
    } else {
      draw2d();
    }
  }

  async function savePreviewPngs() {
    const tid = state.teamDetails ? state.teamDetails.tid : 34;
    const curSlot = pro.slot;
    draw2d("home");
    const homePng = $("jerseyCanvas").toDataURL("image/png");
    draw2d("away");
    const awayPng = $("jerseyCanvas").toDataURL("image/png");
    draw2d("alt");
    const altPng = $("jerseyCanvas").toDataURL("image/png");
    draw2d(curSlot);

    try {
      const res = await fetch("/api/save-team-design", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          tid,
          logo_png: state.teamLogoDataUrl,
          home_jersey_png: homePng,
          away_jersey_png: awayPng,
          alt_jersey_png: altPng,
        }),
      });
      const data = await res.json();
      if (!res.ok || data.error) throw new Error(data.error || "Save failed");
      if ($("designSaveNote")) {
        $("designSaveNote").innerHTML = `✅ Saved designs to <code>${data.export_dir}</code> (${data.files.length} PNGs).`;
      }
      showToast("Saved Home, Away & Alternate Preview PNGs!");
    } catch (err) {
      showToast("Design export failed: " + err.message);
    }
  }

  async function importToGame() {
    if (!state.teamDetails) {
      showToast("Scan your game folder & roster first!");
      return;
    }
    const btn = $("importTeamArtBtn");
    const resBox = $("teamArtResultBox");
    btn.disabled = true;
    btn.textContent = "Packing Pro Jerseys, Normal Maps & Logos (with Backups)...";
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
          alt_jersey_file: state.teamDetails.alt_jersey_file || "",
          city: $("tsCityInput").value.trim(),
          name: $("tsNameInput").value.trim(),
          abbr: $("tsAbbrInput").value.trim(),
          logo_png: state.teamLogoDataUrl || state.teamDetails.current_logo_png || null,
          patch_images: pro.patchDataUrls,
          home_design: getSlotDesign("home"),
          away_design: getSlotDesign("away"),
          alt_design: getSlotDesign("alt"),
          patch_home: Boolean($("patchHomeCheck")?.checked),
          patch_away: Boolean($("patchAwayCheck")?.checked),
          patch_alt: Boolean($("patchAltCheck")?.checked && state.teamDetails.alt_jersey_exists),
          patch_logos: Boolean($("patchLogosCheck")?.checked && state.teamLogoDataUrl),
        }),
      });
      const data = await res.json();
      if (!res.ok || data.error) throw new Error(data.error || "Team art import failed");

      const lines = [];
      if (data.home_jersey) lines.push(`• Home Jersey patched: <code>${data.home_jersey.iff_path}</code> (${data.home_jersey.textures_patched.join(", ")})`);
      if (data.away_jersey) lines.push(`• Away Jersey patched: <code>${data.away_jersey.iff_path}</code> (${data.away_jersey.textures_patched.join(", ")})`);
      if (data.alt_jersey) lines.push(`• Alternate Jersey patched: <code>${data.alt_jersey.iff_path}</code> (${data.alt_jersey.textures_patched.join(", ")})`);
      if (data.logos && data.logos.length > 0) {
        lines.push(`• Custom Logo patched into <strong>${data.logos.length}</strong> archive(s): ${data.logos.map((l) => `<code>${l.archive}</code>`).join(", ")}`);
      }
      if (data.warnings && data.warnings.length > 0) {
        lines.push(`• Note: ${data.warnings.join(" ")}`);
      }

      resBox.className = "result-box result-ok";
      resBox.innerHTML = `<strong>✅ Imported Pro Team Art into NBA 2K14!</strong><br/>${lines.join("<br/>")}<br/><small style="color:#bbf7d0;">Automatic safety backups were saved next to every patched file.</small>`;
      resBox.style.display = "block";
      showToast("Pro Jerseys & Logos imported into NBA 2K14!");
    } catch (err) {
      resBox.className = "result-box result-err";
      resBox.innerHTML = `<strong>❌ Team Art Import Failed:</strong> ${err.message}`;
      resBox.style.display = "block";
    } finally {
      btn.disabled = false;
      btn.textContent = "🏀 IMPORT LOGOS & PRO JERSEYS TO NBA 2K14";
    }
  }

  function syncWithTeamColors(notify = true) {
    const c1 = $("tsColor1Input")?.value || "#c8102e";
    const c2 = $("tsColor2Input")?.value || "#111318";
    const h = getSlotDesign("home");
    const a = getSlotDesign("away");
    h.base = "#f8fafc"; h.base2 = "#e2e8f0"; h.accent = c1; h.trim = c1; h.trim2 = c2; h.text = c1; h.outline1 = c2; h.outline2 = "#ffffff";
    a.base = c1; a.base2 = c2; a.accent = c2; a.trim = "#ffffff"; a.trim2 = c2; a.text = "#ffffff"; a.outline1 = c2; a.outline2 = c1;
    loadControlsToUI();
    draw2d();
    scheduleUvRefresh();
    if (notify) showToast("Synced Home & Away jerseys with team arena colors!");
  }

  function init() {
    if (pro.initialized) return;
    pro.initialized = true;

    // Ensure rich default slots exist
    getSlotDesign("home");
    getSlotDesign("away");
    getSlotDesign("alt");

    // Slot buttons (Home / Away / Alternate)
    document.querySelectorAll("#jerseySlotBar .subtab-btn[data-jslot]").forEach((btn) => {
      btn.addEventListener("click", () => switchSlot(btn.dataset.jslot));
    });

    // Viewport tabs (2D / 3D / UV)
    document.querySelectorAll("#jerseyViewportTabs .jb-pill-btn[data-vmode]").forEach((btn) => {
      btn.addEventListener("click", () => switchViewportMode(btn.dataset.vmode));
    });

    // Editor subtabs (Colors / Text / Patches / Photoshop-Canva)
    document.querySelectorAll("#jerseyEditorSubtabs .subtab-btn[data-jtab]").forEach((btn) => {
      btn.addEventListener("click", () => {
        document.querySelectorAll("#jerseyEditorSubtabs .subtab-btn").forEach((b) => b.classList.toggle("active", b === btn));
        document.querySelectorAll(".pro-jtab-panel").forEach((p) => p.classList.toggle("active", p.id === `jtab-${btn.dataset.jtab}`));
      });
    });

    // Live control bindings
    const controlIds = [
      "jBaseColor", "jBase2Color", "jAccentColor", "jTrimColor", "jTrim2Color",
      "jTextColor", "jOutline1Color", "jOutline2Color",
      "jPatternSelect", "jCollarStyleSelect", "jShortsStyleSelect",
      "jFabricMeshRange", "jFreshNormalCheck",
      "jWordmarkInput", "jWordmarkStyleSelect", "jWordmarkFontSelect", "jWordmarkOutlineSelect",
      "jWordmarkSizeRange", "jWordmarkYRange", "jShowBackTextCheck", "jBackTextInput",
      "jNumberInput", "jPreviewNameInput",
    ];
    for (const id of controlIds) {
      const el = $(id);
      if (!el) continue;
      el.addEventListener("input", readControlsFromUI);
      el.addEventListener("change", readControlsFromUI);
    }
    if ($("jShowNumberGuideCheck")) $("jShowNumberGuideCheck").addEventListener("change", () => draw2d());

    // Action buttons
    if ($("invertHomeAwayBtn")) $("invertHomeAwayBtn").addEventListener("click", invertHomeAwayColors);
    if ($("copyJerseySlotBtn")) $("copyJerseySlotBtn").addEventListener("click", copyCurrentToOtherSlot);
    if ($("saveJerseyPresetBtn")) $("saveJerseyPresetBtn").addEventListener("click", saveCurrentPreset);
    if ($("deleteJerseyPresetBtn")) $("deleteJerseyPresetBtn").addEventListener("click", deleteSelectedPreset);
    if ($("jerseyPresetSelect")) {
      $("jerseyPresetSelect").addEventListener("change", (e) => {
        const found = pro.savedPresets.find((p) => p.id === e.target.value);
        if (!found) return;
        state.jerseys.home = normalizeSlot(found.home, false);
        state.jerseys.away = normalizeSlot(found.away, true);
        state.jerseys.alt = normalizeSlot(found.alt || found.away, true);
        loadControlsToUI();
        draw2d();
        scheduleUvRefresh();
        showToast(`Loaded preset "${found.name}"!`);
      });
    }

    // 3D Mannequin controls
    if ($("jersey3dSpinBtn")) {
      $("jersey3dSpinBtn").addEventListener("click", () => {
        pro.autoSpin = !pro.autoSpin;
        $("jersey3dSpinBtn").textContent = pro.autoSpin ? "⏸ Pause Spin" : "⏯ Auto-Spin";
      });
    }
    if ($("jersey3dResetBtn")) {
      $("jersey3dResetBtn").addEventListener("click", () => {
        pro.autoSpin = false;
        pro.rotY = 0.0;
        pro.rotX = 0.05;
        pro.zoom = 1.0;
        render3dFrame();
      });
    }

    // Custom Photoshop/Canva PNG uploads
    const wireCustomPng = (inpId, clearId, fieldKey, label) => {
      const inp = $(inpId);
      const clr = $(clearId);
      if (inp) {
        inp.addEventListener("change", (e) => {
          const f = e.target.files?.[0];
          if (!f) return;
          const r = new FileReader();
          r.onload = () => {
            getSlotDesign()[fieldKey] = r.result;
            loadControlsToUI();
            draw2d();
            scheduleUvRefresh(true);
            showToast(`Loaded custom ${label} PNG for ${pro.slot.toUpperCase()} jersey!`);
          };
          r.readAsDataURL(f);
        });
      }
      if (clr) {
        clr.addEventListener("click", () => {
          getSlotDesign()[fieldKey] = null;
          if (inp) inp.value = "";
          loadControlsToUI();
          draw2d();
          scheduleUvRefresh(true);
        });
      }
    };
    wireCustomPng("customTopPngInput", "clearCustomTopBtn", "custom_top_png", "Jersey Top");
    wireCustomPng("customShortsPngInput", "clearCustomShortsBtn", "custom_shorts_png", "Shorts");

    bind2dCanvasInteraction();
    loadControlsToUI();
    renderTemplateChips();
    refreshSavedPresets();
    draw2d();
  }

  window.ProJerseyStudio = {
    init,
    draw2d,
    loadControlsToUI,
    readControlsFromUI,
    syncWithTeamColors,
    savePreviewPngs,
    importToGame,
    onLogoUpdated() {
      draw2d();
      scheduleUvRefresh();
    },
    onTeamLoaded(team) {
      if (!pro.initialized) init();
      renderTemplateChips();
      const wmCity = (team.city || team.name || "TEAM").toUpperCase().slice(0, 16);
      const wmName = (team.name || team.city || "TEAM").toUpperCase().slice(0, 16);
      if (!pro.userCustomizedWordmark) {
        getSlotDesign("home").wordmark = wmCity;
        getSlotDesign("away").wordmark = wmName;
        getSlotDesign("alt").wordmark = wmName;
      }
      loadControlsToUI();
      draw2d();
      scheduleUvRefresh();
    },
    onEnterPage() {
      if (!pro.initialized) init();
      renderTemplateChips();
      refreshSavedPresets();
      draw2d();
      if (pro.viewMode !== "2d") scheduleUvRefresh(true);
    },
  };

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();
