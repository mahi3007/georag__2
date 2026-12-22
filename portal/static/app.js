(() => {
  const VJ_CENTER = [16.51, 80.64];
  const VJ_ZOOM = 12;
  const AOI_BOUNDS = [[16.415993, 80.554896], [16.596285, 80.741656]];
  const FACTOR_BOUNDS = [[16.3895, 80.4895], [16.7145, 80.7705]];

  // SVG icon templates (single 1.5 stroke weight set, zero emojis)
  const ICONS = {
    chevron: '<svg class="group-chevron" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><polyline points="6 9 12 15 18 9"></polyline></svg>',
    info: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="9"></circle><line x1="12" y1="16" x2="12" y2="11.5"></line><circle cx="12" cy="8" r="0.6" fill="currentColor"></circle></svg>',
    check: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><polyline points="5 12.5 10 17.5 19 7"></polyline></svg>',
    alert: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M12 3L2 20h20L12 3z"></path><line x1="12" y1="10" x2="12" y2="14"></line><circle cx="12" cy="17" r="0.6" fill="currentColor"></circle></svg>',
    ext: '<svg width="11" height="11" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="M14 4h6v6"></path><line x1="10" y1="14" x2="20" y2="4"></line><path d="M19 14v5a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V6a1 1 0 0 1 1-1h5"></path></svg>',
  };

  // Preset cartographic combinations (only verified layer IDs)
  const PRESETS = {
    urban: {
      base: "base_osm_terrestris",
      overlays: ["lulc_ml_hybrid", "lulc_urban_exp"],
      year: "2025",
    },
    water: {
      base: "base_osm_terrestris",
      overlays: ["water_local_mapped", "plan_water_prox", "water_bhuvan_krishna_drain"],
      year: "2025",
    },
    terrain: {
      base: "base_osm_terrestris",
      overlays: ["terrain_local_slope", "fac_road_dist_multiyear"],
      year: "2025",
    },
    satellite: {
      base: "base_eox_s2",
      overlays: ["lulc_ml_hybrid"],
      year: "2025",
    },
  };

  const SWIPE_MODES = {
    ml_15_25: {
      left: { url: "/wms", layers: "georag:lulc_2015", label: "ML 2015", format: "image/png", transparent: true, opacity: 0.85 },
      right: { url: "/wms", layers: "georag:lulc_2025", label: "ML 2025", format: "image/png", transparent: true, opacity: 0.85 },
    },
    ml_15_20: {
      left: { url: "/wms", layers: "georag:lulc_2015", label: "ML 2015", format: "image/png", transparent: true, opacity: 0.85 },
      right: { url: "/wms", layers: "georag:lulc_2020", label: "ML 2020", format: "image/png", transparent: true, opacity: 0.85 },
    },
    ml_20_25: {
      left: { url: "/wms", layers: "georag:lulc_2020", label: "ML 2020", format: "image/png", transparent: true, opacity: 0.85 },
      right: { url: "/wms", layers: "georag:lulc_2025", label: "ML 2025", format: "image/png", transparent: true, opacity: 0.85 },
    },
    s2_16_25: {
      left: { url: "https://tiles.maps.eox.at/wms", layers: "s2cloudless_3857", label: "Sentinel-2 2016", format: "image/jpeg", transparent: false, opacity: 1.0 },
      right: { url: "https://tiles.maps.eox.at/wms", layers: "s2cloudless-2025_3857", label: "Sentinel-2 2025", format: "image/jpeg", transparent: false, opacity: 1.0 },
    },
  };

  let catalog = null;
  let currentYear = "2025";
  let activeFilter = "all";
  let searchQuery = "";
  let activeOverlays = new Map(); // id -> { leafletLayer, meta, opacity }
  let activeBaseLayer = null;
  let activeBaseId = null;
  let loadingCount = 0;
  let clickMarker = null;
  let lastAssessment = null;
  let recentPins = [];
  let activePreset = null;

  // Swipe state
  let swipeActive = false;
  let swipePct = 0.5;
  let swipeLeftLayer = null;
  let swipeRightLayer = null;
  let draggingSwipe = false;

  const $ = (id) => document.getElementById(id);

  // Use CSS custom properties dynamically for Leaflet vector outlines
  const cs = getComputedStyle(document.documentElement);
  const cInk = cs.getPropertyValue("--ink-3").trim() || "gray";
  const cAccent = cs.getPropertyValue("--accent").trim() || "teal";

  const map = L.map("map", {
    center: VJ_CENTER,
    zoom: VJ_ZOOM,
    zoomControl: true,
    preferCanvas: true,
  });

  // Subtle archival AOI registration frame
  L.rectangle(FACTOR_BOUNDS, {
    color: cInk, weight: 1, dashArray: "4,4", fill: false, interactive: false,
  }).addTo(map);
  L.rectangle(AOI_BOUNDS, {
    color: cAccent, weight: 1.5, fill: false, interactive: false,
  }).addTo(map);

  function setLoading(delta, text) {
    loadingCount = Math.max(0, loadingCount + delta);
    const toast = $("loading-toast");
    if (loadingCount > 0) {
      $("loading-text").textContent = text || `Loading ${loadingCount} layer request(s)`;
      toast.classList.remove("hidden");
    } else {
      toast.classList.add("hidden");
    }
  }

  function showError(msg) {
    $("error-text").textContent = msg;
    $("error-banner").classList.remove("hidden");
  }

  $("error-dismiss").addEventListener("click", () => $("error-banner").classList.add("hidden"));

  map.on("mousemove", (e) => {
    const lat = e.latlng.lat;
    const lon = e.latlng.lng;
    const ns = lat >= 0 ? "N" : "S";
    const ew = lon >= 0 ? "E" : "W";
    $("cursor-coords").textContent = `${Math.abs(lat).toFixed(4)} ${ns}, ${Math.abs(lon).toFixed(4)} ${ew}`;
  });

  map.on("click", (e) => {
    if (draggingSwipe) return;
    runAssessment(e.latlng.lat, e.latlng.lng);
  });

  // Drawer & control buttons
  $("btn-reset-map").addEventListener("click", () => map.setView(VJ_CENTER, VJ_ZOOM));
  $("btn-toggle-left").addEventListener("click", () => {
    $("workspace").classList.toggle("left-collapsed");
    setTimeout(() => { map.invalidateSize(); updateSwipeClip(); }, 180);
  });
  $("btn-toggle-right").addEventListener("click", () => {
    $("workspace").classList.toggle("right-collapsed");
    setTimeout(() => { map.invalidateSize(); updateSwipeClip(); }, 180);
  });

  // Tabs
  document.querySelectorAll(".tab-btn").forEach((btn) => {
    btn.addEventListener("click", () => switchTab(btn.dataset.tab));
  });
  function switchTab(tab) {
    document.querySelectorAll(".tab-btn").forEach((b) => b.classList.toggle("active", b.dataset.tab === tab));
    document.querySelectorAll(".tab-pane").forEach((p) => p.classList.toggle("active", p.id === `tab-${tab}`));
  }

  // Shareable URL state (?lat=...&lon=...&year=...)
  function syncUrlState(lat, lon) {
    try {
      const url = new URL(window.location.href);
      url.searchParams.set("year", currentYear);
      if (Number.isFinite(lat) && Number.isFinite(lon)) {
        url.searchParams.set("lat", lat.toFixed(5));
        url.searchParams.set("lon", lon.toFixed(5));
      }
      window.history.replaceState({}, "", url.toString());
    } catch (_) { /* ignore history restrictions */ }
  }

  // Year switcher
  function setYear(y) {
    if (y === currentYear) return;
    currentYear = y;
    document.querySelectorAll(".year-btn").forEach((b) => b.classList.toggle("active", b.dataset.year === y));
    refreshYearAwareLayers();
    if (lastAssessment?.coordinates) {
      syncUrlState(lastAssessment.coordinates.lat, lastAssessment.coordinates.lon);
    } else {
      syncUrlState();
    }
  }
  document.querySelectorAll(".year-btn").forEach((btn) => {
    btn.addEventListener("click", () => setYear(btn.dataset.year));
  });

  // Search & filters
  $("layer-search").addEventListener("input", (e) => {
    searchQuery = e.target.value.trim().toLowerCase();
    applyCatalogFilter();
  });
  document.querySelectorAll(".chip-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      activeFilter = btn.dataset.filter;
      document.querySelectorAll(".chip-btn").forEach((b) => b.classList.toggle("active", b.dataset.filter === activeFilter));
      applyCatalogFilter();
    });
  });

  // Presets
  document.querySelectorAll(".preset-btn").forEach((btn) => {
    btn.addEventListener("click", () => applyPreset(btn.dataset.preset));
  });

  function applyPreset(name) {
    const p = PRESETS[name];
    if (!p || !catalog) return;
    activePreset = name;
    document.querySelectorAll(".preset-btn").forEach((b) => b.classList.toggle("active", b.dataset.preset === name));
    if (swipeActive) disableSwipe();

    if (p.year && p.year !== currentYear) setYear(p.year);
    const baseMeta = catalog.layers.find((l) => l.id === p.base);
    if (baseMeta) setBaseLayer(baseMeta);

    // Clear existing overlays cleanly
    for (const [id, entry] of Array.from(activeOverlays.entries())) {
      map.removeLayer(entry.leafletLayer);
      activeOverlays.delete(id);
    }
    p.overlays.forEach((oid) => {
      const m = catalog.layers.find((l) => l.id === oid);
      if (m && m.status === "verified") {
        toggleOverlay(m, true, m.default_opacity ?? 0.78);
      }
    });
    syncCatalogInputs();
    updateActiveUI();
  }

  // Draggable Direct-Manipulation Swipe Comparator
  function updateSwipeClip() {
    if (!swipeActive || !swipeLeftLayer || !swipeRightLayer) return;
    const size = map.getSize();
    const x = Math.round(size.x * swipePct);
    const div = $("swipe-divider");
    div.style.transform = `translateX(${x}px)`;
    div.setAttribute("aria-valuenow", String(Math.round(swipePct * 100)));

    const nw = map.containerPointToLayerPoint([0, 0]);
    const se = map.containerPointToLayerPoint([size.x, size.y]);
    const lc = swipeLeftLayer.getContainer();
    const rc = swipeRightLayer.getContainer();
    if (lc) lc.style.clip = `rect(${nw.y}px, ${nw.x + x}px, ${se.y}px, ${nw.x}px)`;
    if (rc) rc.style.clip = `rect(${nw.y}px, ${se.x}px, ${se.y}px, ${nw.x + x}px)`;
  }

  function disableSwipe() {
    swipeActive = false;
    $("btn-swipe").classList.remove("active");
    $("swipe-toolbar").classList.add("hidden");
    $("swipe-divider").classList.add("hidden");
    $("swipe-label-left").classList.add("hidden");
    $("swipe-label-right").classList.add("hidden");
    if (swipeLeftLayer) { map.removeLayer(swipeLeftLayer); swipeLeftLayer = null; }
    if (swipeRightLayer) { map.removeLayer(swipeRightLayer); swipeRightLayer = null; }
  }

  function enableSwipe(modeKey) {
    const mode = SWIPE_MODES[modeKey] || SWIPE_MODES.ml_15_25;
    if (swipeLeftLayer) map.removeLayer(swipeLeftLayer);
    if (swipeRightLayer) map.removeLayer(swipeRightLayer);
    swipeActive = true;
    $("btn-swipe").classList.add("active");
    $("swipe-toolbar").classList.remove("hidden");
    $("swipe-divider").classList.remove("hidden");
    $("swipe-label-left").classList.remove("hidden");
    $("swipe-label-right").classList.remove("hidden");
    $("swipe-label-left").textContent = mode.left.label;
    $("swipe-label-right").textContent = mode.right.label;

    if (!map.getPane("swipeLeft")) map.createPane("swipeLeft").style.zIndex = "410";
    if (!map.getPane("swipeRight")) map.createPane("swipeRight").style.zIndex = "411";

    swipeLeftLayer = L.tileLayer.wms(mode.left.url, {
      layers: mode.left.layers, format: mode.left.format, transparent: mode.left.transparent,
      version: mode.left.url === "/wms" ? "1.3.0" : "1.1.1",
      opacity: mode.left.opacity, pane: "swipeLeft", uppercase: true,
      tileSize: mode.left.url === "/wms" ? 512 : 256,
      bounds: mode.left.url === "/wms" ? AOI_BOUNDS : undefined,
      updateWhenZooming: false, updateWhenIdle: true, keepBuffer: 4,
    }).addTo(map);

    swipeRightLayer = L.tileLayer.wms(mode.right.url, {
      layers: mode.right.layers, format: mode.right.format, transparent: mode.right.transparent,
      version: mode.right.url === "/wms" ? "1.3.0" : "1.1.1",
      opacity: mode.right.opacity, pane: "swipeRight", uppercase: true,
      tileSize: mode.right.url === "/wms" ? 512 : 256,
      bounds: mode.right.url === "/wms" ? AOI_BOUNDS : undefined,
      updateWhenZooming: false, updateWhenIdle: true, keepBuffer: 4,
    }).addTo(map);

    swipeLeftLayer.on("load", updateSwipeClip);
    swipeRightLayer.on("load", updateSwipeClip);
    updateSwipeClip();
  }

  $("btn-swipe").addEventListener("click", () => {
    if (swipeActive) disableSwipe();
    else enableSwipe($("swipe-mode").value);
  });
  $("swipe-close").addEventListener("click", disableSwipe);
  $("swipe-mode").addEventListener("change", (e) => {
    if (swipeActive) enableSwipe(e.target.value);
  });

  // Pointer drag directly on the vertical divider & handle
  const dividerEl = $("swipe-divider");
  function moveSwipeFromClientX(clientX) {
    const rect = $("map").getBoundingClientRect();
    swipePct = Math.min(0.95, Math.max(0.05, (clientX - rect.left) / Math.max(rect.width, 1)));
    updateSwipeClip();
  }
  dividerEl.addEventListener("pointerdown", (e) => {
    e.stopPropagation();
    draggingSwipe = true;
    map.dragging.disable();
    dividerEl.setPointerCapture(e.pointerId);
  });
  dividerEl.addEventListener("pointermove", (e) => {
    if (!draggingSwipe) return;
    moveSwipeFromClientX(e.clientX);
  });
  dividerEl.addEventListener("pointerup", () => {
    if (!draggingSwipe) return;
    draggingSwipe = false;
    map.dragging.enable();
  });
  dividerEl.addEventListener("keydown", (e) => {
    if (e.key === "ArrowLeft") { swipePct = Math.max(0.05, swipePct - 0.04); updateSwipeClip(); }
    if (e.key === "ArrowRight") { swipePct = Math.min(0.95, swipePct + 0.04); updateSwipeClip(); }
  });
  map.on("move zoom resize", updateSwipeClip);

  // Keyboard shortcuts
  document.addEventListener("keydown", (e) => {
    const tag = (e.target.tagName || "").toLowerCase();
    if (tag === "input" || tag === "textarea" || tag === "select") {
      if (e.key === "Escape") e.target.blur();
      return;
    }
    if (e.key === "1") setYear("2015");
    else if (e.key === "2") setYear("2020");
    else if (e.key === "3") setYear("2025");
    else if (e.key.toLowerCase() === "s") $("btn-swipe").click();
    else if (e.key.toLowerCase() === "r") map.setView(VJ_CENTER, VJ_ZOOM);
    else if (e.key === "[") $("btn-toggle-left").click();
    else if (e.key === "]") $("btn-toggle-right").click();
    else if (e.key === "/") {
      e.preventDefault();
      $("workspace").classList.remove("left-collapsed");
      $("layer-search").focus();
    }
  });

  function resolveLayerName(meta, year) {
    return (meta.layers_by_year && meta.layers_by_year[year]) ? meta.layers_by_year[year] : meta.layer_name;
  }
  function resolveDateLabel(meta, year) {
    return (meta.dates_by_year && meta.dates_by_year[year]) ? meta.dates_by_year[year] : (meta.date || "Undated");
  }

  function buildLeafletLayer(meta, year, opacity) {
    const layerName = resolveLayerName(meta, year);
    const isExternal = meta.source_type === "external_wms";
    const isLocal = !isExternal;
    const baseUrl = isExternal && meta.use_proxy
      ? `/api/proxy/wms?target=${encodeURIComponent(meta.wms_url)}`
      : meta.wms_url;
    const opts = {
      layers: layerName,
      format: meta.format || "image/png",
      transparent: meta.transparent !== false,
      version: meta.wms_version || "1.1.1",
      opacity: opacity ?? meta.default_opacity ?? 0.8,
      attribution: meta.attribution || "",
      uppercase: true,
      tileSize: isLocal ? 512 : 256,
      updateWhenZooming: false,
      updateWhenIdle: true,
      keepBuffer: 4,
    };
    if (isLocal) {
      const isMl = meta.group === "lulc" && meta.id !== "lulc_ref_factors";
      opts.bounds = isMl ? AOI_BOUNDS : FACTOR_BOUNDS;
    }
    if (meta.crs && meta.crs.includes("3857")) opts.crs = L.CRS.EPSG3857;
    else if (meta.crs === "EPSG:4326") opts.crs = L.CRS.EPSG4326;

    const wms = L.tileLayer.wms(baseUrl, opts);
    wms.on("loading", () => setLoading(1, `Loading ${meta.title}`));
    wms.on("load", () => setLoading(-1));
    wms.on("tileerror", () => {
      setLoading(-1);
      showError(`Upstream tile failed for ${meta.title} (${layerName}).`);
    });
    return wms;
  }

  function setBaseLayer(meta) {
    if (activeBaseLayer) {
      map.removeLayer(activeBaseLayer);
      activeBaseLayer = null;
    }
    activeBaseLayer = buildLeafletLayer(meta, currentYear, 1.0);
    activeBaseLayer.addTo(map);
    activeBaseLayer.bringToBack();
    activeBaseId = meta.id;
    updateFooterAttribution();
  }

  function toggleOverlay(meta, checked, opacity) {
    const existing = activeOverlays.get(meta.id);
    if (existing) {
      map.removeLayer(existing.leafletLayer);
      activeOverlays.delete(meta.id);
    }
    if (checked && meta.status !== "planned") {
      const op = opacity ?? meta.default_opacity ?? 0.8;
      const lyr = buildLeafletLayer(meta, currentYear, op);
      lyr.addTo(map);
      activeOverlays.set(meta.id, { leafletLayer: lyr, meta, opacity: op });
    }
    updateActiveUI();
  }

  function refreshYearAwareLayers() {
    if (!catalog) return;
    const baseMeta = catalog.layers.find((l) => l.id === activeBaseId);
    if (baseMeta && baseMeta.layers_by_year) setBaseLayer(baseMeta);
    for (const [id, entry] of Array.from(activeOverlays.entries())) {
      if (entry.meta.layers_by_year) {
        map.removeLayer(entry.leafletLayer);
        const nextLyr = buildLeafletLayer(entry.meta, currentYear, entry.opacity);
        nextLyr.addTo(map);
        activeOverlays.set(id, { ...entry, leafletLayer: nextLyr });
      }
    }
    catalog.layers.forEach((l) => {
      if (l.layers_by_year) {
        const el = document.querySelector(`[data-date-for="${l.id}"]`);
        if (el) el.textContent = resolveDateLabel(l, currentYear);
      }
    });
    updateLegends();
  }

  function syncCatalogInputs() {
    document.querySelectorAll(".layer-row").forEach((row) => {
      const id = row.dataset.layerId;
      const inp = row.querySelector("input[type='radio'], input[type='checkbox']");
      if (!inp) return;
      if (inp.type === "radio") inp.checked = (id === activeBaseId);
      else inp.checked = activeOverlays.has(id);
    });
  }

  function applyCatalogFilter() {
    document.querySelectorAll(".group-section").forEach((sec) => {
      let visibleInGroup = 0;
      sec.querySelectorAll(".layer-row").forEach((row) => {
        const id = row.dataset.layerId;
        const meta = catalog?.layers.find((l) => l.id === id);
        if (!meta) return;
        const textMatch = !searchQuery || `${meta.title} ${meta.description || ""} ${meta.source_label || ""} ${meta.layer_name || ""}`.toLowerCase().includes(searchQuery);
        let filterMatch = true;
        if (activeFilter === "active") filterMatch = activeOverlays.has(id) || activeBaseId === id;
        else if (activeFilter === "verified") filterMatch = meta.status === "verified";
        else if (activeFilter === "multiyear") filterMatch = Boolean(meta.layers_by_year);
        const show = textMatch && filterMatch;
        row.style.display = show ? "" : "none";
        if (show) visibleInGroup++;
      });
      sec.style.display = visibleInGroup > 0 ? "" : "none";
      if ((searchQuery || activeFilter !== "all") && visibleInGroup > 0) {
        sec.classList.remove("collapsed");
      }
    });
  }

  function updateActiveUI() {
    $("active-layer-count").textContent = `${activeOverlays.size} active`;
    document.querySelectorAll(".layer-row").forEach((row) => {
      const id = row.dataset.layerId;
      row.classList.toggle("active", activeOverlays.has(id) || activeBaseId === id);
    });
    updateLegends();
    updateFooterAttribution();
    if (activeFilter === "active") applyCatalogFilter();
  }

  function updateLegends() {
    const box = $("legend-box");
    const items = $("legend-items");
    items.innerHTML = "";
    const active = Array.from(activeOverlays.values()).filter((e) => e.meta.legend_url || e.meta.legend_note);
    if (active.length === 0) {
      box.classList.add("hidden");
      return;
    }
    box.classList.remove("hidden");

    active.forEach(({ meta }) => {
      const div = document.createElement("div");
      div.className = "legend-item";
      const dateLbl = resolveDateLabel(meta, currentYear);
      const t = document.createElement("div");
      t.className = "legend-title";
      t.textContent = meta.title.includes(dateLbl) ? meta.title : `${meta.title} (${dateLbl})`;
      div.appendChild(t);

      // Render crisp native vector legend for primary Track B ML classes
      if (meta.id === "lulc_ml_hybrid") {
        const list = document.createElement("div");
        list.className = "legend-swatch-list";
        [
          ["var(--lulc-builtup)", "Built-up"],
          ["var(--lulc-veg)", "Vegetation"],
          ["var(--lulc-water)", "Water"],
          ["var(--lulc-open)", "Open land"],
        ].forEach(([bg, label]) => {
          const row = document.createElement("div");
          row.className = "legend-swatch-row";
          row.innerHTML = `<span class="swatch" style="background-color:${bg};"></span><span>${label}</span>`;
          list.appendChild(row);
        });
        div.appendChild(list);
      } else if (meta.legend_url) {
        const img = document.createElement("img");
        img.src = meta.legend_url.replace("{LAYER}", encodeURIComponent(resolveLayerName(meta, currentYear)));
        img.alt = `${meta.title} legend`;
        img.onerror = () => {
          img.replaceWith(Object.assign(document.createElement("div"), {
            textContent: "Legend unavailable from server",
            style: "color:var(--ink-3);font-size:10.5px;",
          }));
        };
        div.appendChild(img);
      } else if (meta.legend_note) {
        const note = document.createElement("div");
        note.style.cssText = "color:var(--ink-2);font-size:10.5px;";
        note.textContent = meta.legend_note;
        div.appendChild(note);
      }
      items.appendChild(div);
    });
  }

  function updateFooterAttribution() {
    const names = [];
    const base = catalog?.layers.find((l) => l.id === activeBaseId);
    if (base) names.push(base.attribution_short || base.title);
    for (const { meta } of activeOverlays.values()) {
      const s = meta.attribution_short || meta.source_label;
      if (s && !names.includes(s)) names.push(s);
    }
    $("footer-attr").textContent = names.length ? `Active layers: ${names.join(", ")}` : "No active layers";
  }

  function showLayerInfo(meta) {
    switchTab("info");
    $("workspace").classList.remove("right-collapsed");
    const ln = resolveLayerName(meta, currentYear);
    const dateStr = resolveDateLabel(meta, currentYear);
    const statusTag = meta.status === "verified"
      ? `<span class="meta-tag ok">Verified</span>`
      : `<span class="meta-tag planned">Future slot</span>`;

    $("layer-info-content").innerHTML = `
      <div class="block">
        <div class="block-head">
          <h3 class="block-title">${escapeHtml(meta.title)}</h3>
          ${statusTag}
        </div>
        <p style="font-size:12px;color:var(--ink-2);line-height:1.45;margin:0 0 12px;">${escapeHtml(meta.description || "")}</p>
        <div class="kv-table">
          <div class="kv-k">Group</div><div class="kv-v">${escapeHtml(meta.group_label || meta.group)}</div>
          <div class="kv-k">Source</div><div class="kv-v">${escapeHtml(meta.source_label || meta.source_type)}</div>
          <div class="kv-k">Layer name</div><div class="kv-v">${escapeHtml(ln || "—")}</div>
          <div class="kv-k">Data date</div><div class="kv-v">${escapeHtml(dateStr)}</div>
          <div class="kv-k">CRS</div><div class="kv-v">${escapeHtml(meta.crs_list || meta.crs || "—")}</div>
          <div class="kv-k">Format</div><div class="kv-v">${escapeHtml(meta.format || "—")}</div>
          <div class="kv-k">Transparency</div><div class="kv-v">${meta.transparent === false ? "Opaque" : "Alpha PNG"}</div>
          <div class="kv-k">Temporal</div><div class="kv-v">${meta.layers_by_year ? "Year-specific" : "Static snapshot"}</div>
          <div class="kv-k">Coverage</div><div class="kv-v">${escapeHtml(meta.coverage || "Vijayawada AOI")}</div>
        </div>
      </div>
      <div class="block">
        <h3 class="block-title" style="margin:0 0 8px;">Service endpoint</h3>
        <div style="font-size:11px;color:var(--ink-2);word-break:break-all;margin-bottom:8px;">
          <code>${escapeHtml(meta.wms_url || "N/A")}</code>
        </div>
        ${meta.capabilities_url ? `
        <a style="display:inline-flex;align-items:center;gap:4px;font-size:11.5px;color:var(--accent);text-decoration:none;" href="${escapeHtml(meta.capabilities_url)}" target="_blank" rel="noopener">Open GetCapabilities XML ${ICONS.ext}</a>` : ""}
        <p style="font-size:11.5px;color:var(--ink-2);margin:10px 0 0;">Attribution: ${escapeHtml(meta.attribution || "—")}</p>
      </div>
      ${meta.limitations ? `<div class="note-bar">${escapeHtml(meta.limitations)}</div>` : ""}
    `;
  }

  function renderCatalog(data) {
    catalog = data;
    const container = $("layer-groups");
    container.innerHTML = "";
    const groupMap = new Map(data.groups.map((g) => [g.id, { ...g, layers: [] }]));
    data.layers.forEach((l) => {
      if (groupMap.has(l.group)) {
        l.group_label = groupMap.get(l.group).title;
        groupMap.get(l.group).layers.push(l);
      }
    });

    for (const g of groupMap.values()) {
      const sec = document.createElement("section");
      sec.className = "group-section" + (g.collapsed ? " collapsed" : "");

      const head = document.createElement("button");
      head.className = "group-head";
      head.innerHTML = `<span class="group-head-left">${ICONS.chevron}<span class="group-title">${escapeHtml(g.title)}</span></span><span class="group-count">${g.layers.length}</span>`;
      head.addEventListener("click", () => sec.classList.toggle("collapsed"));
      sec.appendChild(head);

      const body = document.createElement("div");
      body.className = "group-body";

      g.layers.forEach((meta) => {
        const row = document.createElement("div");
        row.className = "layer-row";
        row.dataset.layerId = meta.id;

        const top = document.createElement("div");
        top.className = "layer-row-top";

        const label = document.createElement("label");
        label.className = "layer-check-label";
        const inp = document.createElement("input");
        inp.type = meta.is_basemap ? "radio" : "checkbox";
        if (meta.is_basemap) inp.name = "basemap_choice";
        inp.checked = Boolean(meta.default_on);
        if (meta.status === "planned") inp.disabled = true;
        const txt = document.createElement("span");
        txt.textContent = meta.title;
        label.appendChild(inp);
        label.appendChild(txt);

        const infoBtn = document.createElement("button");
        infoBtn.className = "icon-action";
        infoBtn.title = "Inspect layer metadata";
        infoBtn.setAttribute("aria-label", `Inspect ${meta.title}`);
        infoBtn.innerHTML = ICONS.info;
        infoBtn.addEventListener("click", () => showLayerInfo(meta));

        top.appendChild(label);
        top.appendChild(infoBtn);
        row.appendChild(top);

        const metaLine = document.createElement("div");
        metaLine.className = "layer-meta";
        const statusClass = meta.status === "verified" ? "ok" : "planned";
        const statusText = meta.status === "verified" ? "Verified" : "Planned";
        metaLine.innerHTML = `<span class="meta-tag ${statusClass}">${statusText}</span><span class="meta-tag" data-date-for="${escapeHtml(meta.id)}">${escapeHtml(resolveDateLabel(meta, currentYear))}</span>${meta.source_type === "external_wms" ? '<span class="meta-tag warn">External</span>' : ""}`;
        row.appendChild(metaLine);

        let opacity = meta.default_opacity ?? 0.8;
        if (!meta.is_basemap && meta.status !== "planned") {
          const opRow = document.createElement("div");
          opRow.className = "opacity-row";
          const opLabel = document.createElement("span");
          opLabel.textContent = `${Math.round(opacity * 100)}%`;
          const slider = document.createElement("input");
          slider.type = "range";
          slider.min = "0.1";
          slider.max = "1";
          slider.step = "0.05";
          slider.value = String(opacity);
          slider.setAttribute("aria-label", `Opacity for ${meta.title}`);
          slider.addEventListener("input", () => {
            opacity = parseFloat(slider.value);
            opLabel.textContent = `${Math.round(opacity * 100)}%`;
            const active = activeOverlays.get(meta.id);
            if (active) {
              active.opacity = opacity;
              active.leafletLayer.setOpacity(opacity);
            }
          });
          opRow.appendChild(slider);
          opRow.appendChild(opLabel);
          row.appendChild(opRow);
        }

        inp.addEventListener("change", () => {
          activePreset = null;
          document.querySelectorAll(".preset-btn").forEach((b) => b.classList.remove("active"));
          if (meta.is_basemap) {
            if (inp.checked) { setBaseLayer(meta); updateActiveUI(); }
          } else {
            toggleOverlay(meta, inp.checked, opacity);
          }
        });

        body.appendChild(row);
        if (meta.default_on) {
          if (meta.is_basemap) setBaseLayer(meta);
          else toggleOverlay(meta, true, opacity);
        }
      });

      sec.appendChild(body);
      container.appendChild(sec);
    }
    updateActiveUI();
  }

  function recordPin(lat, lon, label) {
    const key = `${lat.toFixed(4)},${lon.toFixed(4)}`;
    recentPins = [{ key, lat, lon, label }, ...recentPins.filter((p) => p.key !== key)].slice(0, 4);
  }

  async function runAssessment(lat, lon, customQuestion) {
    switchTab("assess");
    $("workspace").classList.remove("right-collapsed");
    if (clickMarker) map.removeLayer(clickMarker);
    clickMarker = L.circleMarker([lat, lon], {
      radius: 6, color: cAccent, weight: 2, fillColor: cAccent, fillOpacity: 0.35,
    }).addTo(map);

    $("assess-body").innerHTML = `
      <div class="block" style="display:flex;align-items:center;gap:8px;font-size:12.5px;color:var(--ink-2);">
        <span>Assessing ${lat.toFixed(4)} N, ${lon.toFixed(4)} E</span>
      </div>`;

    try {
      const qs = new URLSearchParams({ lat: String(lat), lon: String(lon), top_k: "5" });
      if (customQuestion) qs.set("question", customQuestion);
      const res = await fetch(`/api/assess?${qs.toString()}`);
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const d = await res.json();
      recordPin(d.coordinates.lat, d.coordinates.lon, d.ml_model.predictions["2025"].class_name);
      syncUrlState(d.coordinates.lat, d.coordinates.lon);
      renderAssessment(d);
    } catch (err) {
      $("assess-body").innerHTML = `<div class="note-bar">Assessment request failed: ${escapeHtml(err.message)}</div>`;
    }
  }

  function fmt(v, unit = "") {
    return v === null || v === undefined ? "—" : `${v}${unit}`;
  }

  function fmtDelta(v, label) {
    if (v === null || v === undefined) return "—";
    const sign = v > 0 ? "+" : "";
    const dir = v < 0 ? `closer to ${label}` : (v > 0 ? `farther from ${label}` : "unchanged");
    return `${sign}${v} m (${dir})`;
  }

  function renderAssessment(d) {
    lastAssessment = d;
    const ml = d.ml_model;
    const p15 = ml.predictions["2015"];
    const p20 = ml.predictions["2020"];
    const p25 = ml.predictions["2025"];
    const g = d.gis_factors;
    const fd = d.factor_deltas || {};
    const fl = d.screening_flags.flags;
    const syn = d.rag.synthesis || null;
    const grd = syn?.grounding || null;

    const flagTag = (active, lbl) => {
      const safe = escapeHtml(lbl);
      if (active === null || active === undefined) return `<span class="flag-tag">${safe}: N/A</span>`;
      return active
        ? `<span class="flag-tag alert">${ICONS.alert}<span>${safe}</span></span>`
        : `<span class="flag-tag clear">${ICONS.check}<span>No ${safe}</span></span>`;
    };

    const pinsHtml = recentPins.length > 0 ? `
      <div class="pin-strip" style="margin-top:8px;">
        ${recentPins.map((p) => `<button class="pin-btn jump-pin" data-lat="${p.lat}" data-lon="${p.lon}">${p.lat.toFixed(3)}, ${p.lon.toFixed(3)} ${escapeHtml(p.label)}</button>`).join("")}
      </div>` : "";

    const evHtml = (d.rag.evidence || []).map((ev, i) => `
      <div class="ev-item">
        <div class="ev-title">[${i + 1}] ${escapeHtml(ev.title)}</div>
        <div class="ev-meta">
          <span>Page ${escapeHtml(ev.page)}</span>
          <span>${escapeHtml(ev.date || "")}</span>
          <span>${escapeHtml(ev.extraction || "")}</span>
          ${ev.url ? `<a href="${escapeHtml(ev.url)}" target="_blank" rel="noopener">Source PDF ${ICONS.ext}</a>` : ""}
        </div>
        <div class="ev-text">${escapeHtml(ev.text)}${ev.text.length >= 480 ? "..." : ""}</div>
      </div>
    `).join("");

    $("assess-body").innerHTML = `
      <div class="note-bar">
        Prototype assessment combining model predictions, 30 m proxy GIS distances, and archived AP/GoI PDFs. Not a legal approval.
      </div>

      <div class="block">
        <div class="block-head">
          <h3 class="block-title">Selected coordinate</h3>
          <span class="meta-tag ${d.in_study_area ? "ok" : "warn"}">${d.in_study_area ? "Inside AOI" : "Outside AOI"}</span>
        </div>
        <div class="kv-table">
          <div class="kv-k">Position</div><div class="kv-v">${d.coordinates.lat.toFixed(5)} N, ${d.coordinates.lon.toFixed(5)} E</div>
        </div>
        <div class="btn-row">
          <button class="ctrl-btn" id="btn-copy-link" style="flex:1;justify-content:center;">Copy link</button>
          <button class="ctrl-btn" id="btn-export-json" style="flex:1;justify-content:center;">Export JSON</button>
          <button class="ctrl-btn" id="btn-export-print" style="flex:1;justify-content:center;">Print</button>
        </div>
        ${pinsHtml}
      </div>

      <div class="block">
        <div class="block-head">
          <h3 class="block-title">Land-use trajectory</h3>
          <span class="meta-tag">${(ml.benchmark_oa * 100).toFixed(2)}% OA</span>
        </div>
        <div class="tl-grid">
          <div class="tl-cell">
            <div class="tl-year">2015</div>
            <div class="tl-class"><span class="swatch" style="background-color:${escapeHtml(p15.color)};"></span><span>${escapeHtml(p15.class_name)}</span></div>
          </div>
          <div class="tl-cell">
            <div class="tl-year">2020</div>
            <div class="tl-class"><span class="swatch" style="background-color:${escapeHtml(p20.color)};"></span><span>${escapeHtml(p20.class_name)}</span></div>
          </div>
          <div class="tl-cell">
            <div class="tl-year">2025</div>
            <div class="tl-class"><span class="swatch" style="background-color:${escapeHtml(p25.color)};"></span><span>${escapeHtml(p25.class_name)}</span></div>
          </div>
        </div>
        <div class="kv-table">
          <div class="kv-k">2015 to 2025</div><div class="kv-v">${escapeHtml(ml.transition_2015_2025)}</div>
          <div class="kv-k">2025 class recall</div><div class="kv-v">${ml.class_2025_benchmark_recall ? (ml.class_2025_benchmark_recall * 100).toFixed(1) + "%" : "—"}</div>
          <div class="kv-k">Esri/IO 2025 ref.</div><div class="kv-v">${escapeHtml(d.reference_lulc_2025_esri.class_name)}</div>
        </div>
      </div>

      <div class="block">
        <h3 class="block-title" style="margin:0 0 8px;">Spatial factor values</h3>
        <div class="kv-table">
          <div class="kv-k">Elevation</div><div class="kv-v">${fmt(g.elevation_m, " m")}</div>
          <div class="kv-k">Slope</div><div class="kv-v">${fmt(g.slope_deg, " deg")}</div>
          <div class="kv-k">NDVI (Jan-Mar 2015)</div><div class="kv-v">${fmt(g.ndvi_2015)}</div>
          <div class="kv-k">Population (2015)</div><div class="kv-v">${fmt(g.population_density_2015, " /km2")}</div>
          <div class="kv-k">Road dist. (2020 OSM)</div><div class="kv-v">${fmt(g.distance_roads_2020_m, " m")}</div>
          <div class="kv-k">Road dist. (2025 OSM)</div><div class="kv-v">${fmt(g.distance_roads_2025_m, " m")}</div>
          <div class="kv-k">Road dist. (2026 OSM)</div><div class="kv-v">${fmt(g.distance_roads_m_osm2026, " m")}</div>
          <div class="kv-k">Water dist. (2015 GLC)</div><div class="kv-v">${fmt(g.distance_water_2015_m, " m")}</div>
          <div class="kv-k">Water dist. (2020 OSM)</div><div class="kv-v">${fmt(g.distance_water_2020_m, " m")}</div>
          <div class="kv-k">Water dist. (2025 OSM)</div><div class="kv-v">${fmt(g.distance_water_2025_m, " m")}</div>
          <div class="kv-k">River dist. (2026 OSM)</div><div class="kv-v">${fmt(g.distance_rivers_m_osm2026, " m")}</div>
          <div class="kv-k">Built-up dist. (2015)</div><div class="kv-v">${fmt(g.distance_builtup_2015_m, " m")}</div>
          <div class="kv-k">Road Δ (2020 to 2025)</div><div class="kv-v">${escapeHtml(fmtDelta(fd.road_distance_2020_to_2025_m, "roads"))}</div>
          <div class="kv-k">Water Δ (2020 to 2025)</div><div class="kv-v">${escapeHtml(fmtDelta(fd.water_distance_2020_to_2025_m, "water"))}</div>
        </div>
        ${fd.note ? `<p class="stat-note" style="margin:6px 0 0;">${escapeHtml(fd.note)}</p>` : ""}
      </div>

      <div class="block">
        <div class="block-head">
          <h3 class="block-title">Screening flags</h3>
          <span class="meta-tag">Bitmask ${escapeHtml(d.screening_flags.bitmask ?? "—")}</span>
        </div>
        <div class="flag-list">
          ${flagTag(fl.mapped_water, "mapped water")}
          ${flagTag(fl.water_proximity_review_100m, "water <100 m")}
          ${flagTag(fl.steep_slope_review_15deg, "slope >=15 deg")}
          ${flagTag(fl.remote_road_review_500m, "road >500 m")}
        </div>
      </div>

      ${syn ? `
      <div class="block">
        <div class="block-head">
          <h3 class="block-title">Grounded synthesis</h3>
          <span class="meta-tag ok">${escapeHtml(syn.provider)}</span>
        </div>
        ${grd ? `<div style="margin-bottom:6px;font-size:11px;color:var(--ink-3);">Citation check: ${Math.round(grd.grounding_score * 100)}% valid (${(grd.valid_citations || []).length} cited, ${(grd.invalid_citations || []).length} invalid)</div>` : ""}
        <div class="synthesis-body">${renderSimpleMarkdown(syn.answer)}</div>
        ${grd?.ocr_warning ? `<div class="note-bar" style="margin-top:8px;">${escapeHtml(grd.ocr_warning)}</div>` : ""}
      </div>` : ""}

      <div class="block">
        <h3 class="block-title" style="margin:0 0 8px;">Regulatory evidence (${d.rag.evidence_count} chunks)</h3>
        <div class="rag-form">
          <textarea class="rag-textarea" id="rag-question" aria-label="Regulatory question">${escapeHtml(d.rag.question_used)}</textarea>
          <button class="primary-btn" id="rag-rerun">Query regulatory corpus</button>
        </div>
        ${d.rag.status !== "ok" ? `<div class="note-bar">${escapeHtml(d.rag.status)}</div>` : evHtml}
      </div>
    `;

    $("btn-copy-link")?.addEventListener("click", async () => {
      const btn = $("btn-copy-link");
      const url = new URL(window.location.href);
      url.searchParams.set("year", currentYear);
      url.searchParams.set("lat", d.coordinates.lat.toFixed(5));
      url.searchParams.set("lon", d.coordinates.lon.toFixed(5));
      try {
        await navigator.clipboard.writeText(url.toString());
        if (btn) { btn.textContent = "Copied"; setTimeout(() => { btn.textContent = "Copy link"; }, 1400); }
      } catch (_) {
        window.prompt("Copy shareable location link:", url.toString());
      }
    });
    $("btn-export-json")?.addEventListener("click", () => {
      if (!lastAssessment) return;
      const blob = new Blob([JSON.stringify(lastAssessment, null, 2)], { type: "application/json" });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `georag_assess_${lastAssessment.coordinates.lat}_${lastAssessment.coordinates.lon}.json`;
      a.click();
      URL.revokeObjectURL(url);
    });
    $("btn-export-print")?.addEventListener("click", () => window.print());
    $("rag-rerun")?.addEventListener("click", () => runAssessment(d.coordinates.lat, d.coordinates.lon, $("rag-question").value));
    document.querySelectorAll(".jump-pin").forEach((b) => {
      b.addEventListener("click", () => {
        const la = parseFloat(b.dataset.lat);
        const lo = parseFloat(b.dataset.lon);
        map.setView([la, lo], 13);
        runAssessment(la, lo);
      });
    });
  }

  async function loadStats() {
    try {
      const res = await fetch("/api/stats");
      const s = await res.json();

      // Build grouped bar chart data from real urban_growth_summary.csv
      const byClass = new Map();
      let maxKm2 = 1;
      s.urban_growth.forEach((r) => {
        const val = parseFloat(r.area_km2);
        if (val > maxKm2) maxKm2 = val;
        if (!byClass.has(r.class_name)) byClass.set(r.class_name, {});
        byClass.get(r.class_name)[r.year] = val;
      });
      const classColorVar = {
        "Built-up": "var(--lulc-builtup)",
        "Vegetation": "var(--lulc-veg)",
        "Water": "var(--lulc-water)",
        "Open Land": "var(--lulc-open)",
      };
      const chartHtml = Array.from(byClass.entries()).map(([cls, yrs]) => {
        const v15 = yrs["2015"] ?? 0;
        const v20 = yrs["2020"] ?? 0;
        const v25 = yrs["2025"] ?? 0;
        const delta = v25 - v15;
        const sign = delta >= 0 ? "+" : "";
        const col = classColorVar[cls] || "var(--accent)";
        const bar = (yr, v) => `
          <div class="bar-track-row">
            <span>${yr}</span>
            <div class="bar-track"><div class="bar-fill" style="width:${(v / maxKm2) * 100}%;background-color:${col};opacity:${yr === "2025" ? "1" : yr === "2020" ? "0.7" : "0.45"};"></div></div>
            <span class="bar-val">${v.toFixed(2)}</span>
          </div>`;
        return `
          <div>
            <div class="bar-cluster-head">
              <span class="bar-cluster-name">${escapeHtml(cls)}</span>
              <span class="bar-cluster-delta">${sign}${delta.toFixed(2)} km2 vs 2015</span>
            </div>
            ${bar("2015", v15)}${bar("2020", v20)}${bar("2025", v25)}
          </div>`;
      }).join("");

      const compRows = s.comparison.map((r) => `
        <tr class="${r.model === "temporal_residual_hybrid" ? "highlight" : ""}">
          <td>${escapeHtml(r.model.replace(/_/g, " "))}</td>
          <td class="num">${(parseFloat(r.OA) * 100).toFixed(2)}%</td>
          <td class="num">${parseFloat(r["Macro F1"]).toFixed(4)}</td>
          <td class="num">${parseFloat(r.Kappa).toFixed(4)}</td>
        </tr>`).join("");

      const re = s.rag_eval;
      const ragRows = re ? Object.entries(re.modes).map(([m, v]) => `
        <tr class="${m.startsWith("hybrid") ? "highlight" : ""}">
          <td>${escapeHtml(m.replace(/_/g, " "))}</td>
          <td class="num">${(v.doc_hit_rate_at_5 * 100).toFixed(0)}%</td>
          <td class="num">${v.mrr_at_5.toFixed(4)}</td>
          <td class="num">${v.precision_at_5.toFixed(2)}</td>
        </tr>`).join("") : "";

      const dv = s.derived_validation || {};

      // Transformer & Prithvi 20k held-out subset comparison
      const tc = s.transformer_comparison;
      const tcHtml = tc && tc.rows?.length ? `
        <div class="block">
          <div class="block-head">
            <h3 class="block-title">Transformer &amp; Prithvi benchmark</h3>
            <span class="meta-tag">${(tc.subset_pixels || 20000).toLocaleString()} px</span>
          </div>
          <p class="stat-note">${escapeHtml(tc.scope || "")}</p>
          <div class="oa-bars">
            ${tc.rows.map((r) => {
              const oa = parseFloat(r.oa) * 100;
              const isBest = r.model === "Temporal residual hybrid";
              return `
                <div class="oa-bar-row ${isBest ? "is-best" : ""}">
                  <div class="oa-bar-meta">
                    <span class="oa-bar-name">${escapeHtml(r.model)}</span>
                    <span class="oa-bar-val">${oa.toFixed(2)}%</span>
                  </div>
                  <div class="bar-track"><div class="bar-fill" style="width:${oa.toFixed(2)}%;background-color:${isBest ? "var(--accent)" : "var(--ink-3)"};opacity:${isBest ? "1" : "0.55"};"></div></div>
                </div>`;
            }).join("")}
          </div>
          <div class="table-scroll">
            <table class="data-table">
              <thead><tr><th>Model</th><th class="num">OA</th><th class="num">Bal.</th><th class="num">F1</th><th class="num">κ</th></tr></thead>
              <tbody>
                ${tc.rows.map((r) => `
                  <tr class="${r.model === "Temporal residual hybrid" ? "highlight" : ""}">
                    <td>${escapeHtml(r.model)}</td>
                    <td class="num">${(parseFloat(r.oa) * 100).toFixed(2)}%</td>
                    <td class="num">${(parseFloat(r.balanced_accuracy) * 100).toFixed(1)}%</td>
                    <td class="num">${parseFloat(r.macro_f1).toFixed(4)}</td>
                    <td class="num">${parseFloat(r.kappa).toFixed(4)}</td>
                  </tr>`).join("")}
              </tbody>
            </table>
          </div>
        </div>` : "";

      // Agreement-based uncertainty analysis
      const ue = s.uncertainty_evaluation;
      const ueAgreePct = ue ? ue.agreement_rate * 100 : 0;
      const ueDisagreePct = ue ? 100 - ueAgreePct : 0;
      const ueHtml = ue ? `
        <div class="block">
          <div class="block-head">
            <h3 class="block-title">Model-agreement uncertainty</h3>
            <span class="meta-tag">${(ue.rows || 0).toLocaleString()} px</span>
          </div>
          <div class="split-bar" role="img" aria-label="Models agree on ${ueAgreePct.toFixed(1)} percent of held-out pixels">
            <div class="split-agree" style="width:${ueAgreePct.toFixed(2)}%;"></div>
            <div class="split-disagree" style="width:${ueDisagreePct.toFixed(2)}%;"></div>
          </div>
          <div class="kv-table" style="margin-top:8px;">
            <div class="kv-k">Compared models</div><div class="kv-v">${escapeHtml((ue.matching_ids || []).join(" vs "))}</div>
            <div class="kv-k">Agreement rate</div><div class="kv-v">${ueAgreePct.toFixed(2)}% (${(ue.groups?.agree?.n || 0).toLocaleString()} px)</div>
            <div class="kv-k">Accuracy when agreeing</div><div class="kv-v">${((ue.groups?.agree?.reference_accuracy || 0) * 100).toFixed(2)}%</div>
            <div class="kv-k">Disagreement pixels</div><div class="kv-v">${ueDisagreePct.toFixed(2)}% (${(ue.groups?.disagree?.n || 0).toLocaleString()} px)</div>
            <div class="kv-k">Accuracy when disagreeing</div><div class="kv-v">${((ue.groups?.disagree?.reference_accuracy || 0) * 100).toFixed(2)}%</div>
          </div>
          <p class="stat-note" style="margin:8px 0 0;">${escapeHtml(ue.scope || "")}</p>
        </div>` : "";

      // Interactive built-up transition validation matrix
      const ce = s.change_evaluation;
      const cePeriods = ce?.periods ? Object.keys(ce.periods) : [];
      const ceHtml = cePeriods.length ? `
        <div class="block">
          <div class="block-head">
            <h3 class="block-title">Built-up change validation</h3>
            <div class="filter-row" role="group" aria-label="Validation period" id="ce-period-btns">
              ${cePeriods.map((p, idx) => `<button class="chip-btn ${idx === cePeriods.length - 1 ? "active" : ""}" data-period="${escapeHtml(p)}">${escapeHtml(p)}</button>`).join("")}
            </div>
          </div>
          <div id="ce-period-body"></div>
          <p class="stat-note" style="margin:8px 0 0;">${escapeHtml(ce.scope || "")}</p>
        </div>` : "";

      $("stats-content").innerHTML = `
        <div class="block">
          <h3 class="block-title" style="margin:0 0 12px;">Land-cover area (km2, shared 30 m grid)</h3>
          <div class="chart-group">${chartHtml}</div>
        </div>

        <div class="block">
          <h3 class="block-title" style="margin:0 0 8px;">Derived change verification</h3>
          <div class="kv-table">
            <div class="kv-k">Shared valid pixels</div><div class="kv-v">${(dv.shared_valid_pixels_utm30m || 0).toLocaleString()} px</div>
            <div class="kv-k">New built-up (2015-2025)</div><div class="kv-v">${dv.urban_expansion_2015_2025_km2 ?? "—"} km2</div>
            <div class="kv-k">Vegetation loss</div><div class="kv-v">${dv.vegetation_loss_2015_2025_km2 ?? "—"} km2</div>
            <div class="kv-k">Veg to built-up</div><div class="kv-v">${dv.veg_to_urban_2015_2025_km2 ?? "—"} km2</div>
            <div class="kv-k">CSV cross-check</div><div class="kv-v">${dv.transition_csv_checked_rows ?? 0} rows / ${dv.transition_csv_mismatches ?? "?"} err</div>
          </div>
        </div>

        <div class="block">
          <h3 class="block-title" style="margin:0 0 8px;">Model benchmark (298,340 held-out px)</h3>
          <table class="data-table">
            <thead><tr><th>Model</th><th class="num">OA</th><th class="num">Macro F1</th><th class="num">Kappa</th></tr></thead>
            <tbody>${compRows}</tbody>
          </table>
        </div>

        ${tcHtml}
        ${ueHtml}
        ${ceHtml}

        ${re ? `
        <div class="block">
          <h3 class="block-title" style="margin:0 0 8px;">RAG retrieval (${re.benchmark_queries} queries, ${re.corpus_chunks} chunks)</h3>
          <table class="data-table">
            <thead><tr><th>Mode</th><th class="num">Hit@5</th><th class="num">MRR@5</th><th class="num">P@5</th></tr></thead>
            <tbody>${ragRows}</tbody>
          </table>
        </div>` : ""}
      `;

      // Wire interactive period switcher for built-up transition confusion matrix
      if (cePeriods.length) {
        const shortLabel = {
          "stable non-built": "Non-built",
          "built-up gain": "Gain",
          "built-up loss": "Loss",
          "stable built": "Built",
        };
        const renderPeriod = (periodKey) => {
          const pd = ce.periods[periodKey];
          if (!pd) return;
          const order = pd.matrix_order || [];
          const mat = pd.confusion || [];
          const maxCell = Math.max(1, ...mat.flat());
          const bodyEl = $("ce-period-body");
          if (!bodyEl) return;
          bodyEl.innerHTML = `
            <div class="kv-table" style="margin-bottom:8px;">
              <div class="kv-k">Common test pixels</div><div class="kv-v">${(pd.common_test_pixels || 0).toLocaleString()} px</div>
              <div class="kv-k">Transition accuracy</div><div class="kv-v">${(pd.built_up_transition_accuracy * 100).toFixed(2)}%</div>
              <div class="kv-k">Transition macro F1</div><div class="kv-v">${pd.built_up_transition_macro_f1.toFixed(4)}</div>
            </div>
            <div class="table-scroll">
              <table class="cm-table">
                <thead>
                  <tr><th>Ref \\ Pred</th>${order.map((o) => `<th>${escapeHtml(shortLabel[o] || o)}</th>`).join("")}</tr>
                </thead>
                <tbody>
                  ${mat.map((row, rIdx) => `
                    <tr>
                      <th>${escapeHtml(shortLabel[order[rIdx]] || order[rIdx] || "")}</th>
                      ${row.map((val, cIdx) => {
                        const alpha = Math.min(0.42, (Math.sqrt(val / maxCell)) * 0.42).toFixed(2);
                        const bg = rIdx === cIdx
                          ? `rgba(15, 92, 92, ${alpha})`
                          : (val > 0 ? `rgba(140, 90, 8, ${(Math.min(0.26, Math.sqrt(val / maxCell) * 0.28)).toFixed(2)})` : "transparent");
                        return `<td class="num ${rIdx === cIdx ? "diag" : ""}" style="background-color:${bg};">${val.toLocaleString()}</td>`;
                      }).join("")}
                    </tr>`).join("")}
                </tbody>
              </table>
            </div>`;
        };
        renderPeriod(cePeriods[cePeriods.length - 1]);
        document.querySelectorAll("#ce-period-btns .chip-btn").forEach((btn) => {
          btn.addEventListener("click", () => {
            document.querySelectorAll("#ce-period-btns .chip-btn").forEach((b) => b.classList.toggle("active", b === btn));
            renderPeriod(btn.dataset.period);
          });
        });
      }
    } catch (err) {
      $("stats-content").innerHTML = `<div class="note-bar">Could not load statistics: ${escapeHtml(err.message)}</div>`;
    }
  }

  function escapeHtml(s) {
    return String(s ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  // Strict XSS-safe formatter for Gemini synthesis markdown (escapes ALL HTML first)
  function renderSimpleMarkdown(raw) {
    const inline = (line) =>
      escapeHtml(line)
        .replace(/`([^`]+)`/g, '<code class="syn-code">$1</code>')
        .replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>")
        .replace(/\[(\d+(?:\s*,\s*\d+)*)\]/g, '<span class="syn-cite">[$1]</span>');

    const lines = String(raw ?? "").split(/\r?\n/);
    const out = [];
    let inList = false;
    const closeList = () => { if (inList) { out.push("</ul>"); inList = false; } };

    for (const rawLine of lines) {
      const line = rawLine.trim();
      if (!line) { closeList(); continue; }
      const hMatch = line.match(/^#{1,4}\s+(.*)$/);
      if (hMatch) {
        closeList();
        out.push(`<h4 class="syn-h">${inline(hMatch[1])}</h4>`);
        continue;
      }
      const liMatch = line.match(/^(?:[-*]|\d+\.)\s+(.*)$/);
      if (liMatch) {
        if (!inList) { out.push('<ul class="syn-ul">'); inList = true; }
        out.push(`<li>${inline(liMatch[1])}</li>`);
        continue;
      }
      closeList();
      out.push(`<p>${inline(line)}</p>`);
    }
    closeList();
    return out.join("");
  }

  document.querySelectorAll(".sample-pt").forEach((btn) => {
    btn.addEventListener("click", () => {
      const la = parseFloat(btn.dataset.lat);
      const lo = parseFloat(btn.dataset.lon);
      map.setView([la, lo], 13);
      runAssessment(la, lo);
    });
  });

  // Boot
  (async () => {
    try {
      const res = await fetch("/api/catalog");
      renderCatalog(await res.json());
      loadStats();
      const params = new URLSearchParams(window.location.search);
      const urlYear = params.get("year");
      if (urlYear && ["2015", "2020", "2025"].includes(urlYear)) setYear(urlYear);
      const latRaw = params.get("lat");
      const lonRaw = params.get("lon");
      if (latRaw !== null && lonRaw !== null) {
        const la = parseFloat(latRaw);
        const lo = parseFloat(lonRaw);
        if (Number.isFinite(la) && Number.isFinite(lo) && la >= -90 && la <= 90 && lo >= -180 && lo <= 180) {
          map.setView([la, lo], 13);
          runAssessment(la, lo);
        }
      }
    } catch (err) {
      $("layer-groups").innerHTML = `<div class="note-bar">Failed to load catalog: ${escapeHtml(err.message)}</div>`;
    }
  })();
})();
