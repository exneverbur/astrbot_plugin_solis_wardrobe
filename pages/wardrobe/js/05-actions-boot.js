/**
 * SOLIS Atelier Lookbook — Event Bindings, Actions & Boot Sequence
 */

let tempExtractSrcId = "";
let tempDirectMediaId = "";
let tempDecomposeDataUrl = "";
let tempTestTargetMediaId = "";

function pickImageFile(onRead) {
  const input = document.createElement("input");
  input.type = "file";
  input.accept = "image/png,image/jpeg,image/webp";
  input.onchange = () => {
    const file = input.files && input.files[0];
    if (!file) return;
    const reader = new FileReader();
    reader.onload = () => onRead(file.name, String(reader.result || ""));
    reader.readAsDataURL(file);
  };
  input.click();
}

function pickZipFile(onRead) {
  const input = document.createElement("input");
  input.type = "file";
  input.accept = ".zip,application/zip";
  input.onchange = () => {
    const file = input.files && input.files[0];
    if (!file) return;
    const reader = new FileReader();
    reader.onload = () => onRead(file.name, String(reader.result || ""));
    reader.readAsDataURL(file);
  };
  input.click();
}

async function fetchJournalPage(page = ui.journalPage || 1) {
  const size = Math.max(1, Number(ui.journalPageSize || 24));
  const safePage = Math.max(1, Number(page || 1));
  const jf = ui.journalFilter || {};
  const query = {
    status: ui.journalTab || "active",
    limit: String(size),
    offset: String((safePage - 1) * size),
  };
  if (jf.mode) query.mode = jf.mode;
  if (jf.outfit_id) query.outfit_id = jf.outfit_id;
  const pRes = await apiGet("photos/list", query);
  if (pRes && pRes.ok) {
    ui.journalPage = safePage;
    ui.journalPhotos = pRes.items || [];
    ui.journalTotal = Number(pRes.total ?? ui.journalPhotos.length);
    if (pRes.counts) ui.photoCounts = pRes.counts;
  }
}

async function refreshPhotos() {
  const [recentRes] = await Promise.all([
    apiGet("photos/list", { status: "active", limit: "80", offset: "0" }),
    fetchJournalPage(ui.journalPage || 1),
  ]);
  if (recentRes && recentRes.ok) {
    ui.photos = recentRes.items || [];
    if (recentRes.counts) ui.photoCounts = recentRes.counts;
  }
}

async function refreshAllData() {
  const jSize = Math.max(1, Number(ui.journalPageSize || 24));
  const jPage = Math.max(1, Number(ui.journalPage || 1));
  const jf = ui.journalFilter || {};
  const jQuery = {
    status: ui.journalTab || "active",
    limit: String(jSize),
    offset: String((jPage - 1) * jSize),
  };
  if (jf.mode) jQuery.mode = jf.mode;
  if (jf.outfit_id) jQuery.outfit_id = jf.outfit_id;

  const [boot, gRes, oRes, pRes, jRes] = await Promise.all([
    apiGet("bootstrap"),
    apiGet("garments/list"),
    apiGet("outfits/list"),
    apiGet("photos/list", { status: "active", limit: "80", offset: "0" }),
    apiGet("photos/list", jQuery),
  ]);
  if (boot && boot.ok) {
    ui.schema = boot.schema || ui.schema;
    ui.profile = boot.profile || ui.profile;
    ui.profiles = boot.profiles || ui.profiles || [];
    ui.activeProfileScope = boot.active_profile_scope || ui.activeProfileScope || "default";
    ui.activeOutfit = boot.active_outfit || null;
    ui.solis = boot.solis || ui.solis;
    ui.astrbotProviders = boot.astrbot_providers || [];
    ui.settings = boot.settings || {};
    ui.stats = boot.stats || ui.stats;
  }
  if (gRes && gRes.ok) ui.garments = gRes.items || [];
  if (oRes && oRes.ok) ui.outfits = oRes.items || [];
  if (pRes && pRes.ok) {
    ui.photos = pRes.items || [];
    if (pRes.counts) ui.photoCounts = pRes.counts;
  }
  if (jRes && jRes.ok) {
    ui.journalPhotos = jRes.items || [];
    ui.journalTotal = Number(jRes.total ?? ui.journalPhotos.length);
    if (jRes.counts) ui.photoCounts = jRes.counts;
  }

  const validSlotKeys = new Set((ui.schema.slots || []).map((s) => s.key));
  if (validSlotKeys.size && !validSlotKeys.has(ui.composer.activeDrawerSlot)) {
    ui.composer.activeDrawerSlot = (ui.schema.slots || [])[0].key;
  }

  if (!ui.composer.id && ui.activeOutfit && !Object.keys(ui.composer.slots || {}).length) {
    loadOutfitIntoComposer(ui.activeOutfit);
  }
  if (ui.activeOutfit && ui.outfits.length) {
    const activePos = ui.outfits.findIndex((o) => o.id === ui.activeOutfit.id);
    if (activePos >= 0 && ui.lookbookIndex === 0) {
      ui.lookbookIndex = activePos;
    }
  }
  renderActiveView();
}

async function syncComposerPreviewCollage(switchToCollage = false) {
  syncComposerFormToState();
  _syncSlotOrderWithSlots();
  validateComposerLocally();
  if (!ui.composer.valid) {
    ui.composer.collageDataUrl = "";
    renderAtelierView();
    return;
  }
  const res = await apiPost("outfits/preview-collage", {
    name: ui.composer.name || "今日穿搭组合",
    slots: ui.composer.slots,
    slot_order: ui.composer.slotOrder,
  });
  if (res && res.ok) {
    ui.composer.collageMediaId = res.collage_media_id || "";
    ui.composer.collageDataUrl = res.data_url || "";
    if (switchToCollage) {
      ui.composer.stageView = "collage";
    }
  } else if (res && res.error) {
    toast(res.error, true);
  }
  renderAtelierView();
}

function syncComposerFormToState() {
  if ($("comp-name")) ui.composer.name = $("comp-name").value.trim();
  if ($("comp-desc")) ui.composer.description = $("comp-desc").value.trim();
  if ($("comp-scene")) ui.composer.scene_type = $("comp-scene").value;
  if ($("comp-climate")) {
    const r = climateRangeFromBand($("comp-climate").value);
    ui.composer.temp_min = r.temp_min;
    ui.composer.temp_max = r.temp_max;
  }
  if ($("comp-ref-mode")) ui.composer.ref_mode = $("comp-ref-mode").value;
  if ($("comp-daily-pool")) ui.composer.in_daily_pool = $("comp-daily-pool").checked;
  const checkedSeasons = Array.from(document.querySelectorAll(".comp-season:checked")).map((c) => c.value);
  if ($("comp-name")) ui.composer.seasons = checkedSeasons;
}

async function saveComposerOutfit(andWear = false) {
  syncComposerFormToState();
  validateComposerLocally();
  if (!ui.composer.valid) {
    toast(ui.composer.validityText, true);
    return;
  }
  const res = await apiPost("outfits/save", {
    id: ui.composer.id || undefined,
    name: ui.composer.name || "私人定制穿搭",
    description: ui.composer.description,
    scene_type: ui.composer.scene_type,
    seasons: ui.composer.seasons,
    temp_min: ui.composer.temp_min,
    temp_max: ui.composer.temp_max,
    ref_mode: ui.composer.ref_mode,
    in_daily_pool: ui.composer.in_daily_pool,
    slots: ui.composer.slots,
    slot_order: _syncSlotOrderWithSlots(),
  });
  if (!res || !res.ok) {
    toast((res && res.error) || "套装保存失败。", true);
    return;
  }
  const saved = res.outfit;
  loadOutfitIntoComposer(saved);
  if (andWear) {
    const wearRes = await apiPost("outfits/wear", { id: saved.id });
    if (wearRes && wearRes.ok) {
      const nSync = Number(wearRes.solis_synced_sessions || 0);
      const syncHint = nSync > 0 ? `（已同步至 ${nSync} 个 SOLIS 对话槽位）` : "";
      toast(`已保存并设为当前穿搭：「${saved.name}」${syncHint}。`);
    } else {
      toast((wearRes && wearRes.error) || "设为当前穿搭未成功。", true);
    }
  } else {
    toast(`套装「${saved.name}」已保存。`);
  }
  await refreshAllData();
}

function syncPhotoPoolDraftFromDom() {
  const list = $("prov-pool-list");
  if (!list) return ui.photoPoolDraft || [];
  const next = [];
  list.querySelectorAll(".prov-pool-card").forEach((card, idx) => {
    const pid = card.getAttribute("data-prov-id") || `prov_${idx + 1}`;
    const existing = (ui.photoPoolDraft || []).find((x) => x.id === pid) || {};
    const enEl = card.querySelector(".prov-item-enabled");
    const nameEl = card.querySelector(".prov-item-name");
    const protoEl = card.querySelector(".prov-item-protocol");
    const urlEl = card.querySelector(".prov-item-url");
    const keyEl = card.querySelector(".prov-item-key");
    const proxyEl = card.querySelector(".prov-item-proxy");
    const modelEl = card.querySelector(".prov-item-model");
    const resEl = card.querySelector(".prov-item-resolution");
    const qualEl = card.querySelector(".prov-item-quality");
    const timeoutEl = card.querySelector(".prov-item-timeout");
    next.push({
      id: pid,
      name: nameEl ? (nameEl.value.trim() || `生图供应商 #${idx + 1}`) : (existing.name || `生图供应商 #${idx + 1}`),
      enabled: enEl ? enEl.checked : true,
      protocol: protoEl ? protoEl.value : (existing.protocol || "openai_chat_image"),
      base_url: urlEl ? urlEl.value.trim() : "",
      api_key: keyEl ? (keyEl.value.trim() || "__KEEP__") : "__KEEP__",
      api_key_configured: Boolean(existing.api_key_configured || (keyEl && keyEl.value.trim())),
      model: modelEl ? modelEl.value.trim() : "",
      default_resolution: resEl ? resEl.value : "",
      default_quality: qualEl ? qualEl.value : "",
      timeout_seconds: Math.max(10, Number((timeoutEl && timeoutEl.value) || 120)),
      proxy: proxyEl ? proxyEl.value.trim() : "",
    });
  });
  ui.photoPoolDraft = next;
  return next;
}

function collectProviderPayload() {
  const pool = syncPhotoPoolDraftFromDom();
  const primary = pool.find((x) => x.enabled !== false) || pool[0] || {};
  return {
    providers: {
      photo: {
        id: primary.id || "prov_1",
        protocol: primary.protocol || "openai_chat_image",
        base_url: primary.base_url || "",
        api_key: primary.api_key || "__KEEP__",
        model: primary.model || "",
        timeout_seconds: Number(primary.timeout_seconds || 120),
        default_resolution: primary.default_resolution || "",
        default_quality: primary.default_quality || "",
        proxy: primary.proxy || "",
      },
      photo_pool: pool.map(({ api_key_configured, ...rest }) => rest),
      extract: {
        reuse_photo: $("prov-extract-reuse").checked,
        base_url: $("prov-extract-url").value.trim(),
        api_key: $("prov-extract-key").value.trim() || "__KEEP__",
        model: $("prov-extract-model").value.trim(),
      },
      vision: {
        source: $("prov-vision-source").value,
        astrbot_provider_id: $("prov-vision-astrbot-id").value,
        base_url: $("prov-vision-url").value.trim(),
        api_key: $("prov-vision-key").value.trim() || "__KEEP__",
        model: $("prov-vision-model").value.trim(),
      },
    },
  };
}

let dragPayload = null;
let taskPollTimer = 0;
let lastRunningTaskCount = 0;
const TASK_DOCK_POS_KEY = "solis_wardrobe_task_dock_pos";

function _syncDockPopoverPlacement(dock) {
  if (!dock) return;
  const rect = dock.getBoundingClientRect();
  dock.classList.toggle("pop-down", rect.top < 280);
  dock.classList.toggle("pop-right", rect.left < 220);
}

function _applySavedDockPos(dock) {
  if (!dock) return;
  try {
    const raw = window.localStorage.getItem(TASK_DOCK_POS_KEY);
    if (!raw) return;
    const pos = JSON.parse(raw);
    if (typeof pos.x === "number" && typeof pos.y === "number") {
      const w = dock.offsetWidth || 230;
      const h = dock.offsetHeight || 48;
      const maxX = Math.max(8, window.innerWidth - w - 8);
      const maxY = Math.max(8, window.innerHeight - h - 8);
      dock.style.left = `${Math.max(8, Math.min(maxX, pos.x))}px`;
      dock.style.top = `${Math.max(8, Math.min(maxY, pos.y))}px`;
      dock.style.right = "auto";
      dock.style.bottom = "auto";
    }
  } catch (_err) {
    /* ignore storage issues */
  }
}

function taskSteps(it) {
  const done = it.timings_seconds || {};
  const live = it.active_steps || {};
  const names = ["策划", "生图等待", "生图", "抠图等待", "抠图", "去噪等待", "去噪", "视觉", "裁剪"];
  const lines = names.filter(k => k in live || (k in done && (!k.endsWith("等待") || done[k] >= .1)));
  return lines.length ? `<div class="task-times">${lines.map(k => `<span class="${k in live ? "live" : ""}">${k in live ? "●" : "·"} ${k} ${Number(live[k] ?? done[k]).toFixed(1)}s</span>`).join("")}</div>` : "";
}

function refreshTaskList(list, html) {
  // Keep the scroll container alive, including while dragging its scrollbar.
  const top = list.scrollTop;
  const atEnd = top > 0 && list.scrollHeight - list.clientHeight - top <= 1;
  const edge = list.getBoundingClientRect().top;
  const anchor = top > 0 && !atEnd
    ? Array.from(list.children).find(row => row.getBoundingClientRect().bottom > edge)
    : null;
  const offset = anchor ? anchor.getBoundingClientRect().top - edge : 0;
  list.innerHTML = html;
  if (atEnd) {
    list.scrollTop = list.scrollHeight;
  } else if (anchor) {
    const row = Array.from(list.children).find(item => item.dataset.taskId === anchor.dataset.taskId);
    list.scrollTop = row ? list.scrollTop + row.getBoundingClientRect().top - list.getBoundingClientRect().top - offset : top;
  } else if (top === 0) {
    list.scrollTop = 0;
  }
}

function renderTaskDock() {
  const dock = $("task-dock");
  if (!dock) return;
  const items = ui.tasks.items || [];
  const running = Number(ui.tasks.running || 0);
  if (!items.length) {
    dock.classList.add("hidden");
    dock.innerHTML = "";
    ui.tasks.expanded = false;
    return;
  }

  dock.classList.remove("hidden");
  _applySavedDockPos(dock);

  const primary = items.find((it) => it.status === "running") || items[0];
  let pct = 100;
  let pillLabel = "";
  let spinnerCls = "idle";
  if (running > 0) {
    const runningItems = items.filter((it) => it.status === "running");
    pct = Math.round(runningItems.reduce((acc, it) => acc + Number(it.progress || 20), 0) / Math.max(1, runningItems.length));
    pillLabel = running > 1 ? `${primary.title} 等 ${running} 项进行中` : `${primary.title} · ${primary.stage || "处理中"}`;
    spinnerCls = "";
  } else if (primary.status === "failed") {
    pct = Number(primary.progress || 100);
    pillLabel = `任务未完成：${primary.title}`;
  } else {
    pillLabel = items.length > 1 ? `已完成 ${items.length} 项任务 · 点击查看` : `${primary.title} · 已完成`;
  }

  const listHtml = items
    .map((it) => {
      const stText = it.status === "running" ? `${it.progress || 0}%` : it.status === "failed" ? "失败" : "完成";
      const stageText = String(it.stage || "").trim();
      const rawRight = it.status === "failed" ? (it.error || "异常") : (it.detail || "");
      const subRight = rawRight && rawRight.trim() !== stageText ? rawRight.trim() : "";
      return `
        <div class="task-item ${escapeHtml(it.status)}" data-task-id="${escapeHtml(it.id)}">
          <div class="task-item-top">
            <span>${escapeHtml(it.title)}</span>
            <span class="tabular" style="color:${it.status === "failed" ? "var(--accent-crimson)" : "var(--ink-secondary)"};">${Number(it.elapsed_seconds || 0).toFixed(0)}s · ${escapeHtml(stText)}</span>
          </div>
          <div class="task-mini-bar" style="background:rgba(28,25,23,0.1);"><div class="task-mini-fill" style="width:${Number(it.progress || 0)}%;background:${it.status === "failed" ? "var(--accent-crimson)" : "var(--accent-bronze)"};"></div></div>
          <div class="task-item-sub">
            <span>${escapeHtml(stageText)}</span>
            ${subRight ? `<span style="max-width:170px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;" title="${escapeHtml(subRight)}">${escapeHtml(subRight)}</span>` : ""}
          </div>
          ${taskSteps(it)}
        </div>`;
    })
    .join("");

  const popHtml = ui.tasks.expanded
    ? `<div class="task-popover" role="region" aria-label="生成任务详情">
         <div class="task-popover-head">
           <span class="task-popover-title">任务队列（${running} 进行中）</span>
           <div class="task-popover-actions">
             <button class="btn btn-sm btn-ghost" id="btn-tasks-clear" type="button">清空已结束</button>
             <button class="btn btn-sm btn-ghost" id="btn-tasks-close" type="button">收起</button>
           </div>
         </div>
         <div class="task-popover-list">${listHtml}</div>
       </div>`
    : "";

  let popSlot = dock.querySelector(":scope > .task-popover-slot");
  let pill = dock.querySelector(":scope > #task-dock-pill");
  if (!popSlot || !pill) {
    dock.innerHTML = `
      <div class="task-popover-slot"></div>
      <div class="task-pill" id="task-dock-pill" title="按住可拖拽调整悬浮位置，轻点展开或收起详情">
        <span class="task-spinner"></span>
        <div class="task-pill-body">
          <div class="task-pill-title"></div>
          <div class="task-mini-bar"><div class="task-mini-fill"></div></div>
        </div>
        <span class="task-pill-pct"></span>
      </div>`;
    popSlot = dock.querySelector(":scope > .task-popover-slot");
    pill = dock.querySelector(":scope > #task-dock-pill");
  }

  if (popSlot) {
    if (popSlot.dataset.lastHtml !== popHtml) {
      const list = popSlot.querySelector(".task-popover-list");
      if (list && ui.tasks.expanded) {
        popSlot.querySelector(".task-popover-title").textContent = `任务队列（${running} 进行中）`;
        refreshTaskList(list, listHtml);
      } else {
        popSlot.innerHTML = popHtml;
      }
      popSlot.dataset.lastHtml = popHtml;
    }
  }
  if (pill) {
    const spinner = pill.querySelector(".task-spinner");
    if (spinner) {
      spinner.classList.toggle("idle", spinnerCls === "idle");
      const failedIdle = primary.status === "failed" && running === 0;
      spinner.style.background = failedIdle ? "var(--accent-crimson)" : "";
      spinner.style.borderColor = failedIdle ? "var(--accent-crimson)" : "";
    }
    const titleEl = pill.querySelector(".task-pill-title");
    if (titleEl && titleEl.textContent !== pillLabel) titleEl.textContent = pillLabel;
    const fillEl = pill.querySelector(".task-mini-fill");
    if (fillEl) fillEl.style.width = `${pct}%`;
    const pctEl = pill.querySelector(".task-pill-pct");
    if (pctEl && pctEl.textContent !== `${pct}%`) pctEl.textContent = `${pct}%`;
  }
  _syncDockPopoverPlacement(dock);
}

async function pollTaskStatus(scheduleNext = true) {
  const res = await apiGet("tasks/status");
  if (res && res.ok) {
    ui.tasks.denoiseSamples = res.denoise_samples || {};
    if ($("cfg-denoise-time") && $("cfg-denoise-level")) $("cfg-denoise-time").textContent = denoiseHint($("cfg-denoise-level").value);
    const prevRunning = lastRunningTaskCount;
    ui.tasks.items = res.items || [];
    ui.tasks.running = Number(res.running || 0);
    lastRunningTaskCount = ui.tasks.running;
    renderTaskDock();
    if (prevRunning > 0 && ui.tasks.running === 0) {
      refreshAllData();
    }
  }
  if (scheduleNext) {
    if (taskPollTimer) window.clearTimeout(taskPollTimer);
    const delay = ui.tasks.running > 0 ? 1200 : 5000;
    taskPollTimer = window.setTimeout(() => pollTaskStatus(true), delay);
  }
}

function kickTaskPoll() {
  window.setTimeout(() => pollTaskStatus(true), 160);
}

function startTaskPolling() {
  if (taskPollTimer) window.clearTimeout(taskPollTimer);
  pollTaskStatus(true);
}

function initTaskDockDrag() {
  const dock = $("task-dock");
  if (!dock) return;
  let dragging = false;
  let moved = false;
  let startX = 0;
  let startY = 0;
  let origLeft = 0;
  let origTop = 0;

  dock.addEventListener("pointerdown", (e) => {
    const pill = e.target && e.target.closest ? e.target.closest("#task-dock-pill") : null;
    if (!pill) return;
    const rect = dock.getBoundingClientRect();
    dragging = true;
    moved = false;
    startX = e.clientX;
    startY = e.clientY;
    origLeft = rect.left;
    origTop = rect.top;
    dock.classList.add("is-dragging");
    try {
      pill.setPointerCapture(e.pointerId);
    } catch (_err) {
      /* ignore */
    }
  });

  window.addEventListener("pointermove", (e) => {
    if (!dragging) return;
    const dx = e.clientX - startX;
    const dy = e.clientY - startY;
    if (!moved && Math.hypot(dx, dy) > 5) {
      moved = true;
    }
    if (!moved) return;
    const maxX = Math.max(8, window.innerWidth - (dock.offsetWidth || 230) - 8);
    const maxY = Math.max(8, window.innerHeight - (dock.offsetHeight || 48) - 8);
    const nx = Math.max(8, Math.min(maxX, origLeft + dx));
    const ny = Math.max(8, Math.min(maxY, origTop + dy));
    dock.style.left = `${nx}px`;
    dock.style.top = `${ny}px`;
    dock.style.right = "auto";
    dock.style.bottom = "auto";
    _syncDockPopoverPlacement(dock);
  });

  window.addEventListener("pointerup", () => {
    if (!dragging) return;
    dragging = false;
    dock.classList.remove("is-dragging");
    if (moved) {
      const rect = dock.getBoundingClientRect();
      try {
        window.localStorage.setItem(TASK_DOCK_POS_KEY, JSON.stringify({ x: rect.left, y: rect.top }));
      } catch (_err) {
        /* ignore */
      }
      _syncDockPopoverPlacement(dock);
    } else {
      ui.tasks.expanded = !ui.tasks.expanded;
      renderTaskDock();
    }
  });
}

async function downloadMediaById(mediaId, nameHint = "wardrobe_photo") {
  const mid = String(mediaId || "").trim();
  if (!mid) return;
  const dataUrl = await loadMediaDataUrl(mid, 0);
  if (!dataUrl) {
    toast("原图读取失败，请稍后重试。", true);
    return;
  }
  const mimeMatch = /^data:image\/([a-z0-9+.-]+);/i.exec(dataUrl);
  let ext = mimeMatch ? mimeMatch[1].toLowerCase() : "png";
  if (ext === "jpeg") ext = "jpg";
  const safeName = String(nameHint || "wardrobe_photo").replace(/[\\/:*?"<>|\s]+/g, "_").replace(/^_+|_+$/g, "") || "wardrobe_photo";
  const link = document.createElement("a");
  link.href = dataUrl;
  link.download = `${safeName}.${ext}`;
  document.body.appendChild(link);
  link.click();
  link.remove();
  toast("已开始下载图片。");
}

function openPhotoDeck(outfitId, startIndex = 0) {
  const look = (ui.outfits || []).find((o) => o.id === outfitId);
  const items = (ui.photos || []).filter((p) => p.outfit_id === outfitId && p.mode !== "portrait");
  if (!items.length) {
    toast("该套穿搭尚无实拍记录。", true);
    return;
  }
  ui.photoDeck = {
    open: true,
    outfitId,
    outfitName: (look && look.name) || items[0].outfit_name || "套装历史实拍",
    items,
    index: startIndex,
  };
  renderPhotoDeckOverlay();
}

function resetPortraitTilt(vp) {
  if (!vp) return;
  vp.classList.remove("is-tilting");
  vp.style.setProperty("--tilt-x", "0deg");
  vp.style.setProperty("--tilt-y", "0deg");
  vp.style.setProperty("--shift-x", "0px");
  vp.style.setProperty("--shift-y", "0px");
  vp.style.setProperty("--ghost-x", "0px");
  vp.style.setProperty("--ghost-y", "0px");
  vp.style.setProperty("--text-x", "0px");
  vp.style.setProperty("--text-y", "0px");
}

function syncSlotDraftFromDom() {
  if (!Array.isArray(ui.slotConfigDraft)) return;
  const rows = document.querySelectorAll(".slot-config-list .slot-config-row[data-slot-idx]");
  rows.forEach((row) => {
    const idx = Number(row.getAttribute("data-slot-idx"));
    const item = ui.slotConfigDraft[idx];
    if (!item) return;
    const zh = row.querySelector(".slot-cfg-zh");
    const badge = row.querySelector(".slot-cfg-badge");
    const role = row.querySelector(".slot-cfg-role");
    const excl = row.querySelector(".slot-cfg-excl");
    if (zh) item.label_zh = zh.value.trim() || item.key;
    if (badge) item.badge_en = (badge.value.trim() || item.key).toUpperCase();
    if (role) item.role = role.value || "optional";
    if (excl) {
      item.exclusive_with = excl.value
        .split(/[,，\s]+/)
        .map((x) => x.trim().toLowerCase())
        .filter((x) => x && x !== item.key);
    }
  });
}

function clearBoardDragStyles() {
  document.querySelectorAll(".drag-over, .drag-over-empty, .is-dragging").forEach((el) => {
    el.classList.remove("drag-over", "drag-over-empty", "is-dragging");
  });
}

function bindGlobalEvents() {
  // Navigation tabs
  $("main-nav").addEventListener("click", (e) => {
    const btn = e.target.closest(".nav-btn");
    if (!btn) return;
    ui.tab = btn.getAttribute("data-tab") || "lookbook";
    renderActiveView();
  });

  // Lightbox controls
  $("lightbox-close").addEventListener("click", closeLightbox);
  $("lightbox-prev").addEventListener("click", () => openLightbox(ui.lightboxIndex - 1));
  $("lightbox-next").addEventListener("click", () => openLightbox(ui.lightboxIndex + 1));
  window.addEventListener("keydown", (e) => {
    if ($("photo-deck-overlay") && !$("photo-deck-overlay").classList.contains("hidden")) {
      if (e.key === "Escape") closePhotoDeck();
      if (e.key === "ArrowLeft" && ui.photoDeck && ui.photoDeck.items.length > 1) {
        ui.photoDeck.index -= 1;
        renderPhotoDeckOverlay();
      }
      if (e.key === "ArrowRight" && ui.photoDeck && ui.photoDeck.items.length > 1) {
        ui.photoDeck.index += 1;
        renderPhotoDeckOverlay();
      }
    } else if ($("lightbox") && !$("lightbox").classList.contains("hidden")) {
      if (e.key === "Escape") closeLightbox();
      if (e.key === "ArrowLeft") openLightbox(ui.lightboxIndex - 1);
      if (e.key === "ArrowRight") openLightbox(ui.lightboxIndex + 1);
    } else if ($("modal-backdrop") && !$("modal-backdrop").classList.contains("hidden")) {
      if (e.key === "Escape") closeModal();
    } else if (
      typeof tourState !== "undefined" &&
      !tourState.active &&
      ui.tab === "lookbook" &&
      ui.lookbookViewMode !== "grid" &&
      ui.outfits.length > 1 &&
      !["INPUT", "TEXTAREA", "SELECT"].includes((document.activeElement || {}).tagName)
    ) {
      if (e.key === "ArrowLeft") {
        ui.lookbookDirection = "prev";
        ui.lookbookIndex = (ui.lookbookIndex - 1 + ui.outfits.length) % ui.outfits.length;
        ui.lookbookStageMedia = "auto";
        ui.lookbookFocusZone = "";
        renderLookbookView();
      } else if (e.key === "ArrowRight") {
        ui.lookbookDirection = "next";
        ui.lookbookIndex = (ui.lookbookIndex + 1) % ui.outfits.length;
        ui.lookbookStageMedia = "auto";
        ui.lookbookFocusZone = "";
        renderLookbookView();
      }
    }
  });

  $("modal-backdrop").addEventListener("click", (e) => {
    if (e.target === $("modal-backdrop")) closeModal();
  });

  // Shared Card Studio state & 1:1 WYSIWYG 60fps layered framing helpers
  let cardStudioDebounce = 0;
  const syncCardDraftFromInputs = () => {
    const d = ui.cardDraft;
    if (!d) return;
    if ($("card-title-input")) d.title = $("card-title-input").value.trim();
    if ($("card-subtitle-input")) d.subtitle = $("card-subtitle-input").value.trim();
    if ($("card-show-author")) d.showAuthor = $("card-show-author").checked;
    if ($("card-author-input")) d.authorName = $("card-author-input").value.trim();
    if ($("card-show-model")) d.showModel = $("card-show-model").checked;
    if ($("card-model-input")) d.modelName = $("card-model-input").value.trim();
    if ($("card-crop-zoom")) d.cropZoom = Math.max(0.75, Math.min(2.8, Number($("card-crop-zoom").value || 100) / 100));
    if ($("card-feather")) d.feather = Math.max(0, Math.min(40, Math.round(Number($("card-feather").value || 0))));
  };
  const applyLiveCardHeroTransform = () => {
    const d = ui.cardDraft;
    if (!d) return;
    const zoomNum = Math.max(0.75, Math.min(2.8, Number(d.cropZoom || 1.0)));
    const pct = Math.round(zoomNum * 100);
    const m = d.metrics || { base_w_pct: 90, base_h_pct: 90, y_bias_pct: -5 };
    const txPct = (Number(d.cropX || 0) * 45).toFixed(3);
    const tyPct = (Number(d.cropY || 0) * 45 + Number(m.y_bias_pct || 0)).toFixed(3);
    const panEl = $("card-layer-hero-pan");
    const imgEl = $("card-layer-hero-img");
    if (panEl) panEl.style.transform = `translate3d(${txPct}%, ${tyPct}%, 0)`;
    if (imgEl) {
      imgEl.style.width = `${Number(m.base_w_pct || 90).toFixed(3)}%`;
      imgEl.style.height = `${Number(m.base_h_pct || 90).toFixed(3)}%`;
      imgEl.style.transform = `translate(-50%, -50%) scale(${zoomNum.toFixed(3)})`;
    }
    if ($("card-crop-zoom")) $("card-crop-zoom").value = String(pct);
    if ($("card-zoom-val")) $("card-zoom-val").textContent = `${pct}%`;
  };
  const refreshCardPreviewLayers = async () => {
    const d = ui.cardDraft;
    if (!d || !d.targetId) return false;
    syncCardDraftFromInputs();
    const seq = (d.layersSeq = (d.layersSeq || 0) + 1);
    const badge = $("card-preview-loading");
    if (badge) badge.classList.remove("hidden");
    const res = await apiPost("cards/layers", {
      kind: d.kind,
      id: d.targetId,
      title: d.title,
      subtitle: d.subtitle,
      style: d.style,
      visual_mode: d.visualMode,
      show_author: d.showAuthor,
      author_name: d.authorName,
      show_model: d.showModel,
      model_name: d.modelName,
      feather: d.feather,
    });
    if (seq !== d.layersSeq) return false;
    if (badge) badge.classList.add("hidden");
    if (res && res.ok && res.bg_url && res.hero_url && res.fg_url) {
      d.bgUrl = res.bg_url;
      d.heroUrl = res.hero_url;
      d.fgUrl = res.fg_url;
      d.metrics = res.metrics || d.metrics;
      const stage = $("card-live-stage");
      if (stage) {
        if (!$("card-layer-bg") || !$("card-layer-hero-img") || !$("card-layer-fg")) {
          stage.innerHTML = `
            <img id="card-layer-bg" class="card-layer-bg" src="${d.bgUrl}" alt="" draggable="false" />
            <div id="card-layer-hero-pan" class="card-layer-hero-pan">
              <img id="card-layer-hero-img" class="card-layer-hero-img" src="${d.heroUrl}" alt="主体构图" draggable="false" />
            </div>
            <img id="card-layer-fg" class="card-layer-fg" src="${d.fgUrl}" alt="" draggable="false" />
            <span class="card-preview-loading hidden" id="card-preview-loading">更新卡面…</span>
          `;
        } else {
          $("card-layer-bg").src = d.bgUrl;
          $("card-layer-hero-img").src = d.heroUrl;
          $("card-layer-fg").src = d.fgUrl;
        }
        applyLiveCardHeroTransform();
      }
      const dl = $("btn-card-download");
      if (dl) dl.disabled = false;
      return true;
    }
    toast((res && res.error) || "卡面图层加载失败。", true);
    return false;
  };
  const triggerCardStudioLive = (delayMs = 200) => {
    if (cardStudioDebounce) window.clearTimeout(cardStudioDebounce);
    cardStudioDebounce = window.setTimeout(() => {
      cardStudioDebounce = 0;
      if ($("card-live-stage")) refreshCardPreviewLayers();
    }, delayMs);
  };

  // Delegated click handler across workspace + modals
  document.body.addEventListener("click", async (e) => {
    const t = e.target;

    if (t.id === "btn-modal-close") {
      closeModal();
      return;
    }

    // ---- Lookbook Hero Showcase & Navigation ----
    const lbModeBtn = t.closest("[data-lookbook-mode]");
    if (lbModeBtn) {
      const m = lbModeBtn.getAttribute("data-lookbook-mode") || "poster";
      ui.lookbookViewMode = ["poster", "showcase", "grid"].includes(m) ? m : "poster";
      renderLookbookView();
      return;
    }
    const posterStyleBtn = t.closest("[data-poster-style]");
    if (posterStyleBtn) {
      const styleKey = posterStyleBtn.getAttribute("data-poster-style") || "romantic_serif";
      const oid = posterStyleBtn.getAttribute("data-outfit-id") || "";
      const target = (ui.outfits || []).find((o) => o.id === oid);
      if (target) {
        target.poster_meta = { ...(target.poster_meta || {}), poster_style: styleKey };
        renderLookbookView();
        const res = await apiPost("outfits/poster-meta", { id: oid, poster_style: styleKey });
        if (res && res.ok && res.outfit) {
          Object.assign(target, res.outfit);
          renderLookbookView();
        }
      }
      return;
    }
    const replayIntroBtn = t.closest("[data-replay-lookbook-intro]");
    if (replayIntroBtn) {
      ui.forceFullLookbookIntro = true;
      ui.lookbookFocusZone = "";
      ui.lookbookPortraitDrawerOpen = false;
      renderLookbookView();
      return;
    }
    const togglePortraitHistoryBtn = t.closest("[data-toggle-portrait-history]");
    if (togglePortraitHistoryBtn) {
      const action = togglePortraitHistoryBtn.getAttribute("data-toggle-portrait-history") || "toggle";
      ui.lookbookPortraitDrawerOpen = action === "close" ? false : !ui.lookbookPortraitDrawerOpen;
      renderLookbookView();
      return;
    }
    const selectPortraitBtn = t.closest("[data-select-outfit-portrait]");
    if (selectPortraitBtn && !selectPortraitBtn.disabled) {
      const pid = selectPortraitBtn.getAttribute("data-select-outfit-portrait") || "";
      const oid = selectPortraitBtn.getAttribute("data-outfit-id") || "";
      if (pid && oid) {
        selectPortraitBtn.disabled = true;
        const res = await apiPost("outfits/select-portrait", { id: oid, photo_id: pid });
        selectPortraitBtn.disabled = false;
        if (res && res.ok && res.outfit) {
          const idx = (ui.outfits || []).findIndex((o) => o.id === oid);
          if (idx >= 0) ui.outfits[idx] = res.outfit;
          if (ui.activeOutfit && ui.activeOutfit.id === oid) ui.activeOutfit = res.outfit;
          ui.lookbookFocusZone = "";
          await refreshPhotos();
          renderActiveView();
          const lb = $("lightbox");
          if (lb && !lb.classList.contains("hidden")) {
            openLightbox(ui.lightboxIndex || 0);
          }
          toast("已切换为所选历史立绘。");
        } else {
          toast((res && res.error) || "切换历史立绘失败。", true);
        }
      }
      return;
    }
    const editPosterBtn = t.closest("[data-edit-poster-meta]");
    if (editPosterBtn) {
      openPosterMetaModal(editPosterBtn.getAttribute("data-edit-poster-meta"));
      return;
    }
    if (t.id === "btn-save-poster-meta") {
      const oid = t.getAttribute("data-outfit-id") || "";
      const res = await apiPost("outfits/poster-meta", {
        id: oid,
        theme_zh: ($("pm-theme-zh") ? $("pm-theme-zh").value : "").trim(),
        theme_en: ($("pm-theme-en") ? $("pm-theme-en").value : "").trim(),
        poster_style: $("pm-poster-style") ? $("pm-poster-style").value : "romantic_serif",
        accent_hex: ($("pm-accent-hex") ? $("pm-accent-hex").value : "#9A7B56").trim(),
        keywords: ($("pm-keywords") ? $("pm-keywords").value : "")
          .split(/[,，、;；\s]+/)
          .map((x) => x.trim())
          .filter(Boolean),
      });
      if (res && res.ok && res.outfit) {
        const idx = (ui.outfits || []).findIndex((o) => o.id === oid);
        if (idx >= 0) ui.outfits[idx] = res.outfit;
        toast("画报主题文案与排版风格已更新。");
        closeModal();
        renderLookbookView();
      } else {
        toast((res && res.error) || "画报主题保存失败。", true);
      }
      return;
    }
    const heroNavBtn = t.closest("[data-hero-nav]");
    if (heroNavBtn && ui.outfits.length > 0) {
      const dir = heroNavBtn.getAttribute("data-hero-nav") === "prev" ? "prev" : "next";
      ui.lookbookDirection = dir;
      ui.lookbookStageMedia = "auto";
      ui.lookbookFocusZone = "";
      ui.lookbookPortraitDrawerOpen = false;
      ui.lookbookIndex =
        dir === "prev"
          ? (ui.lookbookIndex - 1 + ui.outfits.length) % ui.outfits.length
          : (ui.lookbookIndex + 1) % ui.outfits.length;
      renderLookbookView();
      return;
    }
    const heroPickBtn = t.closest("[data-hero-pick]");
    if (heroPickBtn && ui.outfits.length > 0) {
      const nextIdx = Number(heroPickBtn.getAttribute("data-hero-pick") || 0);
      ui.lookbookDirection = nextIdx < ui.lookbookIndex ? "prev" : "next";
      ui.lookbookIndex = Math.max(0, Math.min(ui.outfits.length - 1, nextIdx));
      ui.lookbookStageMedia = "auto";
      ui.lookbookFocusZone = "";
      ui.lookbookPortraitDrawerOpen = false;
      renderLookbookView();
      return;
    }
    const heroMediaBtn = t.closest("[data-hero-media]");
    if (heroMediaBtn) {
      ui.lookbookStageMedia = heroMediaBtn.getAttribute("data-hero-media") || "auto";
      ui.lookbookFocusZone = "";
      ui.lookbookPortraitDrawerOpen = false;
      renderLookbookView();
      return;
    }
    const applyLookbookFocus = (nextZone) => {
      ui.lookbookFocusZone = nextZone || "";
      const fig = document.querySelector(".portrait-figure-layer");
      const vp = document.querySelector(".hero-card-viewport");
      if (!fig || !vp) {
        renderLookbookView();
        return;
      }
      vp.classList.add("intro-interrupted");
      fig.classList.remove("focus-face", "focus-attire", "focus-lower", "is-dimmed");
      if (ui.lookbookFocusZone) {
        fig.classList.add(`focus-${ui.lookbookFocusZone}`);
        fig.setAttribute("title", "点击还原全身立绘视野");
      } else {
        fig.setAttribute("title", "点击查看套装细节与实拍记录");
      }
      vp.classList.toggle("has-focus", Boolean(ui.lookbookFocusZone));
      updatePortraitFocus(fig, ui.lookbookFocusZone);
      document.querySelectorAll(".detail-loupe-card[data-hero-focus]").forEach((btn) => {
        btn.classList.toggle("active", btn.getAttribute("data-hero-focus") === ui.lookbookFocusZone);
      });
      let resetBtn = vp.querySelector(".hero-focus-reset");
      if (ui.lookbookFocusZone) {
        if (!resetBtn) {
          resetBtn = document.createElement("button");
          resetBtn.className = "hero-focus-reset";
          resetBtn.type = "button";
          resetBtn.textContent = "还原全身视野 ✕";
          vp.appendChild(resetBtn);
        }
        resetBtn.setAttribute("data-hero-focus", ui.lookbookFocusZone);
      } else if (resetBtn) {
        resetBtn.remove();
      }
    };

    const heroFocusBtn = t.closest("[data-hero-focus]");
    if (heroFocusBtn) {
      const zone = heroFocusBtn.getAttribute("data-hero-focus") || "";
      applyLookbookFocus(ui.lookbookFocusZone === zone ? "" : zone);
      return;
    }
    const heroGenTryonBtn = t.closest("[data-hero-gen-tryon]");
    if (heroGenTryonBtn) {
      const oid = heroGenTryonBtn.getAttribute("data-hero-gen-tryon");
      openTryonStudioModal(oid, "lookbook");
      return;
    }
    const tryonPresetBtn = t.closest("[data-tryon-preset]");
    if (tryonPresetBtn) {
      const noteEl = $("tryon-scene-note");
      if (noteEl) {
        noteEl.value = tryonPresetBtn.getAttribute("data-tryon-preset") || "";
        noteEl.focus();
      }
      return;
    }
    if (t.id === "btn-save-tryon-preset") {
      const noteVal = ($("tryon-scene-note")?.value || "").trim();
      if (!noteVal) {
        toast("请先输入场景提示词内容后再保存为预设。", true);
        return;
      }
      const rawLabel = ($("tryon-preset-name")?.value || "").trim();
      const label = (rawLabel || noteVal.replace(/\s+/g, "").slice(0, 8)).slice(0, 16) || "自定义场景";
      const prev = Array.isArray((ui.settings || {}).tryon_scene_presets) ? [...ui.settings.tryon_scene_presets] : [];
      const existIdx = prev.findIndex((p) => p && p.label === label);
      const entry = {
        id: existIdx >= 0 && prev[existIdx].id ? prev[existIdx].id : `tp_${Date.now().toString(36)}_${Math.random().toString(36).slice(2, 6)}`,
        label,
        value: noteVal,
      };
      if (existIdx >= 0) prev[existIdx] = entry;
      else prev.unshift(entry);
      t.disabled = true;
      const res = await apiPost("settings/save", { settings: { tryon_scene_presets: prev } });
      t.disabled = false;
      if (res && res.ok) {
        ui.settings = res.settings || { ...(ui.settings || {}), tryon_scene_presets: prev };
        const nameEl = $("tryon-preset-name");
        if (nameEl) nameEl.value = "";
        const box = $("tryon-custom-presets-box");
        if (box) box.innerHTML = _renderTryonCustomPresetsHtml();
        toast(`已保存场景预设「${label}」。`);
      } else {
        toast((res && res.error) || "保存自定义预设失败。", true);
      }
      return;
    }
    const delTryonPresetBtn = t.closest("[data-del-tryon-preset]");
    if (delTryonPresetBtn) {
      const pid = delTryonPresetBtn.getAttribute("data-del-tryon-preset") || "";
      const prev = Array.isArray((ui.settings || {}).tryon_scene_presets) ? [...ui.settings.tryon_scene_presets] : [];
      const target = prev.find((p) => p && p.id === pid);
      const next = prev.filter((p) => p && p.id !== pid);
      const res = await apiPost("settings/save", { settings: { tryon_scene_presets: next } });
      if (res && res.ok) {
        ui.settings = res.settings || { ...(ui.settings || {}), tryon_scene_presets: next };
        const box = $("tryon-custom-presets-box");
        if (box) box.innerHTML = _renderTryonCustomPresetsHtml();
        toast(`已移除预设${target && target.label ? `「${target.label}」` : ""}。`);
      } else {
        toast((res && res.error) || "删除自定义预设失败。", true);
      }
      return;
    }
    if (t.id === "btn-modal-close-footer") {
      closeModal();
      return;
    }
    if (t.id === "btn-confirm-tryon") {
      const oid = t.getAttribute("data-tryon-oid");
      const source = t.getAttribute("data-tryon-source") || "lookbook";
      const extraNote = ($("tryon-scene-note")?.value || "").trim();
      closeModal();
      toast("正在策划专属置景并绘制全身立绘，请稍候…");
      kickTaskPoll();
      const res = await apiPost("outfits/tryon", { id: oid, extra_note: extraNote });
      await pollTaskStatus(true);
      if (res && res.ok) {
        if (source === "atelier") {
          loadOutfitIntoComposer(res.outfit);
          ui.composer.stageView = "tryon";
        } else {
          ui.lookbookStageMedia = "portrait";
          ui.lookbookFocusZone = "";
        }
        toast("全身立绘已绘制完成。");
        await refreshAllData();
        if (source === "modal") {
          await openLookbookDetailModal(oid);
        }
      } else {
        toast((res && res.error) || "全身立绘绘制失败。", true);
      }
      return;
    }
    if (t.id === "btn-goto-atelier") {
      ui.tab = "atelier";
      renderActiveView();
      return;
    }

    // ---- Global Outfit Studio Modal (Photo Decompose & Text Outfit Gen) ----
    if (t.id === "btn-open-outfit-studio") {
      tempDecomposeDataUrl = "";
      openOutfitStudioModal("decompose");
      return;
    }
    const osModeBtn = t.closest("[data-os-mode]");
    if (osModeBtn) {
      const m = osModeBtn.getAttribute("data-os-mode") === "text" ? "text" : "decompose";
      document.querySelectorAll("[data-os-mode]").forEach((b) => b.classList.toggle("active", b === osModeBtn));
      if ($("os-panel-decompose")) $("os-panel-decompose").classList.toggle("hidden", m !== "decompose");
      if ($("os-panel-text")) $("os-panel-text").classList.toggle("hidden", m !== "text");
      if ($("btn-os-run-decompose")) $("btn-os-run-decompose").classList.toggle("hidden", m !== "decompose");
      if ($("btn-os-run-text")) $("btn-os-run-text").classList.toggle("hidden", m !== "text");
      return;
    }
    if (t.id === "btn-os-pick-img") {
      pickImageFile((fname, dataUrl) => {
        tempDecomposeDataUrl = dataUrl;
        if ($("os-img-status")) $("os-img-status").textContent = `已加载整套图：${fname}`;
      });
      return;
    }
    if (t.id === "btn-os-run-decompose" || t.id === "btn-os-run-text") {
      const isText = t.id === "btn-os-run-text";
      let endpoint = "garments/decompose-outfit";
      let body = {};
      if (isText) {
        const desc = ($("os-text-desc") ? $("os-text-desc").value : "").trim();
        if (!desc) {
          toast("请填写整套穿搭创意描述。", true);
          return;
        }
        endpoint = "garments/generate-outfit";
        body = {
          description: desc,
          auto_wear: Boolean($("os-auto-wear") && $("os-auto-wear").checked),
        };
      } else {
        if (!tempDecomposeDataUrl) {
          toast("请先选择整套服装参考图片。", true);
          return;
        }
        body = {
          data: tempDecomposeDataUrl,
          user_hint: ($("os-decompose-hint") ? $("os-decompose-hint").value : "").trim(),
          auto_wear: Boolean($("os-auto-wear") && $("os-auto-wear").checked),
        };
      }
      t.disabled = true;
      toast(isText ? "正在生成整套协调散件并成套，请稍候…" : "正在识别拆解整套散件并成套，请稍候…");
      kickTaskPoll();
      const res = await apiPost(endpoint, body);
      t.disabled = false;
      await pollTaskStatus(true);
      if (res && res.ok) {
        const items = res.garments || [];
        const box = $("os-result-box");
        if (box) {
          box.classList.remove("hidden");
          const thumbs = items
            .map(
              (g) => `<div style="text-align:center;">
                <img data-media-id="${escapeHtml(g.media_id)}" data-sw-thumb-px="180" style="width:76px;height:76px;object-fit:contain;border-radius:8px;border:1px solid var(--hairline);background:#f7f7f8;" alt="${escapeHtml(g.name)}" />
                <div style="font-size:11px;margin-top:4px;">${escapeHtml(slotLabel(g.slot))} · ${escapeHtml(g.name)}</div>
              </div>`
            )
            .join("");
          box.innerHTML = `
            <p class="field-label" style="margin-bottom:8px;">已完成 ${items.length} 件单品入库${res.outfit ? `并组成套装「${escapeHtml(res.outfit.name)}」` : ""}</p>
            <div style="display:flex;gap:10px;flex-wrap:wrap;">${thumbs}</div>`;
          bindLazyImages(box);
        }
        toast(`已完成：收录 ${items.length} 件单品${res.outfit ? `，并生成套装「${res.outfit.name}」` : ""}。`);
        await refreshAllData();
      } else {
        toast((res && res.error) || "整套生成未成功。", true);
      }
      return;
    }

    // ---- Atelier Studio ----
    const drawerSlotBtn = t.closest("[data-drawer-slot]");
    if (drawerSlotBtn) {
      syncComposerFormToState();
      ui.composer.activeDrawerSlot = drawerSlotBtn.getAttribute("data-drawer-slot");
      renderAtelierView();
      return;
    }
    const drawerColorBtn = t.closest("[data-drawer-color]");
    if (drawerColorBtn) {
      syncComposerFormToState();
      ui.composer.drawerColorFilter = drawerColorBtn.getAttribute("data-drawer-color") || "";
      renderAtelierView();
      return;
    }
    const wardrobeColorBtn = t.closest("[data-wardrobe-color]");
    if (wardrobeColorBtn) {
      ui.wardrobeFilter.color_family = wardrobeColorBtn.getAttribute("data-wardrobe-color") || "";
      renderWardrobeView();
      return;
    }
    const pickGarmentCard = t.closest("[data-pick-garment]");
    if (pickGarmentCard) {
      syncComposerFormToState();
      assignComposerSlot(
        pickGarmentCard.getAttribute("data-pick-slot"),
        pickGarmentCard.getAttribute("data-pick-garment")
      );
      await syncComposerPreviewCollage(false);
      return;
    }
    const removeSlotBtn = t.closest("[data-remove-slot]");
    if (removeSlotBtn) {
      syncComposerFormToState();
      assignComposerSlot(removeSlotBtn.getAttribute("data-remove-slot"), "");
      await syncComposerPreviewCollage(false);
      return;
    }
    const stageBtn = t.closest("[data-stage-view]");
    if (stageBtn) {
      syncComposerFormToState();
      ui.composer.stageView = stageBtn.getAttribute("data-stage-view");
      renderAtelierView();
      return;
    }
    if (t.id === "btn-refresh-collage") {
      await syncComposerPreviewCollage(true);
      return;
    }
    if (t.id === "btn-new-outfit-reset") {
      ui.composer = {
        ...ui.composer,
        id: "",
        name: "",
        description: "",
        slots: {},
        slotOrder: [],
        collageMediaId: "",
        collageDataUrl: "",
        tryonMediaId: "",
        stageView: "board",
      };
      validateComposerLocally();
      renderAtelierView();
      return;
    }
    if (t.id === "btn-comp-infer-meta") {
      syncComposerFormToState();
      validateComposerLocally();
      if (!ui.composer.valid) {
        toast(ui.composer.validityText || "请先组合有效穿搭。", true);
        return;
      }
      t.disabled = true;
      toast("正在调用视觉模型分析穿搭并自动填写信息，请稍候…");
      kickTaskPoll();
      const res = await apiPost("outfits/infer-meta", {
        name: ui.composer.name,
        slots: ui.composer.slots,
        slot_order: _syncSlotOrderWithSlots(),
      });
      t.disabled = false;
      await pollTaskStatus(true);
      if (res && res.ok && res.meta) {
        const meta = res.meta;
        if (meta.name) ui.composer.name = meta.name;
        if (meta.description) ui.composer.description = meta.description;
        if (meta.scene_type) ui.composer.scene_type = meta.scene_type;
        if (Array.isArray(meta.seasons) && meta.seasons.length) ui.composer.seasons = meta.seasons;
        if (meta.temp_min !== undefined) ui.composer.temp_min = Number(meta.temp_min);
        if (meta.temp_max !== undefined) ui.composer.temp_max = Number(meta.temp_max);
        if (meta.collage_media_id) ui.composer.collageMediaId = meta.collage_media_id;
        toast(`已自动填写套装「${ui.composer.name}」的名称与穿搭参数。`);
        renderAtelierView();
      } else {
        toast((res && res.error) || "视觉自动填写未成功。", true);
      }
      return;
    }
    if (t.id === "btn-save-outfit") {
      await saveComposerOutfit(false);
      return;
    }
    if (t.id === "btn-wear-current") {
      await saveComposerOutfit(true);
      return;
    }
    if (t.id === "btn-gen-tryon") {
      if (!ui.composer.id) return;
      openTryonStudioModal(ui.composer.id, "atelier");
      return;
    }
    if (t.id === "btn-daily-generate" || t.id === "btn-lookbook-daily") {
      toast("正在编排今日穿搭，请稍候…");
      const res = await apiPost("outfits/daily-generate", {});
      if (res && res.ok) {
        loadOutfitIntoComposer(res.active_outfit);
        toast(`已生成并换上今日穿搭：「${res.active_outfit.name}」。`);
        await refreshAllData();
      } else {
        toast((res && res.error) || "生成今日穿搭未成功。", true);
      }
      return;
    }
    const quickShootBtn = t.closest("[data-quick-shoot]");
    if (quickShootBtn) {
      const mode = quickShootBtn.getAttribute("data-quick-shoot");
      toast("正在执行试拍，请稍候…");
      kickTaskPoll();
      const defaultIntents = {
        leg_photo: "第一人称低头俯拍自己的双腿、裙摆、袜饰与鞋履，画面不包含头部与脸部",
        selfie: "自然展示今日穿搭神态",
        take_photo: "自然记录当前生活场景与今日穿搭",
      };
      const res = await apiPost("photos/test-shoot", {
        mode,
        intent: defaultIntents[mode] || "自然展示今日穿搭",
      });
      await pollTaskStatus(true);
      if (res && res.ok) {
        toast("拍摄完成，已自动归档至影像志。");
        await refreshAllData();
        ui.lightboxItems = [res.photo];
        openLightbox(0);
      } else {
        toast((res && res.error) || "试拍生成未成功。", true);
      }
      return;
    }

    // ---- Wardrobe Archive & Garment Studio ----
    if (t.id === "btn-init-starter" || t.id === "btn-empty-init-starter") {
      const res = await apiPost("packs/init-starter", {});
      if (res && res.ok) {
        toast(`已装载示例衣橱：新增单品 ${res.created_garments} 件、套装 ${res.created_outfits} 套。`);
        await refreshAllData();
      }
      return;
    }
    // ---- Import / Export Dropdown & Collectible Cards ----
    if (t.id === "btn-io-menu-toggle") {
      const menu = $("io-dropdown-menu");
      if (menu) {
        const willOpen = menu.classList.contains("hidden");
        menu.classList.toggle("hidden", !willOpen);
        t.setAttribute("aria-expanded", String(willOpen));
        if (willOpen && $("batch-dropdown-menu")) $("batch-dropdown-menu").classList.add("hidden");
      }
      return;
    }
    if (t.id === "btn-batch-menu-toggle") {
      const menu = $("batch-dropdown-menu");
      if (menu) {
        const willOpen = menu.classList.contains("hidden");
        menu.classList.toggle("hidden", !willOpen);
        t.setAttribute("aria-expanded", String(willOpen));
        if (willOpen && $("io-dropdown-menu")) $("io-dropdown-menu").classList.add("hidden");
      }
      return;
    }
    if (t.id === "btn-look-more-toggle") {
      const menu = $("look-more-menu");
      if (menu) {
        const willOpen = menu.classList.contains("hidden");
        menu.classList.toggle("hidden", !willOpen);
        t.setAttribute("aria-expanded", String(willOpen));
      }
      return;
    }
    if (!t.closest(".io-dropdown-wrap")) {
      const openMenu = $("io-dropdown-menu");
      if (openMenu && !openMenu.classList.contains("hidden")) {
        openMenu.classList.add("hidden");
        const toggle = $("btn-io-menu-toggle");
        if (toggle) toggle.setAttribute("aria-expanded", "false");
      }
      const batchMenu = $("batch-dropdown-menu");
      if (batchMenu && !batchMenu.classList.contains("hidden")) {
        batchMenu.classList.add("hidden");
        const toggle = $("btn-batch-menu-toggle");
        if (toggle) toggle.setAttribute("aria-expanded", "false");
      }
      const lookMenu = $("look-more-menu");
      if (lookMenu && !lookMenu.classList.contains("hidden")) {
        lookMenu.classList.add("hidden");
        const toggle = $("btn-look-more-toggle");
        if (toggle) toggle.setAttribute("aria-expanded", "false");
      }
    }
    // ---- Wardrobe Garment Batch Operations ----
    if (t.id === "btn-batch-enter") {
      ui.wardrobeBatch = { active: true, selectedIds: [] };
      renderWardrobeView();
      return;
    }
    if (t.id === "btn-batch-exit") {
      ui.wardrobeBatch = { active: false, selectedIds: [] };
      renderWardrobeView();
      return;
    }
    if (t.id === "btn-batch-clear-sel") {
      ui.wardrobeBatch.selectedIds = [];
      renderWardrobeView();
      return;
    }
    if (t.id === "btn-batch-select-all") {
      const wf = ui.wardrobeFilter || {};
      const ids = (ui.garments || [])
        .filter((g) => {
          if (wf.slot && g.slot !== wf.slot) return false;
          if (wf.scene_type && g.scene_type !== wf.scene_type) return false;
          if (wf.color_family && g.color_family !== wf.color_family) return false;
          if (wf.season && Array.isArray(g.seasons) && wf.seasons.length && !g.seasons.includes(wf.season)) return false;
          if (wf.q) {
            const q = wf.q.toLowerCase();
            if (!`${g.name} ${g.description} ${(g.style_tags || []).join(" ")}`.toLowerCase().includes(q)) return false;
          }
          return true;
        })
        .map((g) => g.id);
      ui.wardrobeBatch.selectedIds = ids;
      renderWardrobeView();
      return;
    }
    if (t.id === "btn-batch-edit-open") {
      if ($("batch-dropdown-menu")) $("batch-dropdown-menu").classList.add("hidden");
      openBatchGarmentModal();
      return;
    }
    if (t.id === "btn-batch-edit-submit") {
      const ids = (ui.wardrobeBatch && ui.wardrobeBatch.selectedIds) || [];
      if (!ids.length) return;
      const sceneType = ($("batch-scene") ? $("batch-scene").value : "").trim();
      const climateKey = ($("batch-climate") ? $("batch-climate").value : "").trim();
      const seasons = Array.from(document.querySelectorAll(".batch-season-cb:checked")).map((cb) => cb.value);
      const body = { ids };
      if (sceneType) body.scene_type = sceneType;
      if (seasons.length) body.seasons = seasons;
      if (climateKey) {
        const band = (ui.schema.climate_bands || []).find((b) => b.key === climateKey);
        if (band) {
          body.temp_min = band.temp_min;
          body.temp_max = band.temp_max;
        }
      }
      if (!body.scene_type && !body.seasons && body.temp_min === undefined) {
        toast("请至少选择一项要批量修改的属性。", true);
        return;
      }
      t.disabled = true;
      const res = await apiPost("garments/batch-update", body);
      t.disabled = false;
      if (res && res.ok) {
        toast(`已批量更新 ${res.updated || 0} 件单品属性。`);
        ui.wardrobeBatch = { active: false, selectedIds: [] };
        closeModal();
        await refreshAllData();
      } else {
        toast((res && res.error) || "批量更新失败。", true);
      }
      return;
    }
    if (t.id === "btn-batch-delete") {
      if ($("batch-dropdown-menu")) $("batch-dropdown-menu").classList.add("hidden");
      const ids = (ui.wardrobeBatch && ui.wardrobeBatch.selectedIds) || [];
      if (!ids.length) return;
      if (t.dataset.confirmArmed !== "1") {
        t.dataset.confirmArmed = "1";
        const origText = t.textContent;
        t.textContent = `再次点击确认移除已选 ${ids.length} 件`;
        toast(`请再次点击以确认从衣橱中移除已勾选的 ${ids.length} 件单品（不可撤销）。`, true);
        window.setTimeout(() => {
          if (t && t.dataset.confirmArmed === "1") {
            t.dataset.confirmArmed = "";
            t.textContent = origText;
          }
        }, 6000);
        return;
      }
      t.dataset.confirmArmed = "";
      const res = await apiPost("garments/batch-delete", { ids });
      if (res && res.ok) {
        toast(`已批量移出 ${res.deleted || 0} 件单品。`);
        ui.wardrobeBatch = { active: false, selectedIds: [] };
        await refreshAllData();
      } else {
        toast((res && res.error) || "批量移除失败。", true);
      }
      return;
    }
    const batchToggleCard = t.closest("[data-batch-toggle]");
    if (batchToggleCard && ui.wardrobeBatch && ui.wardrobeBatch.active) {
      const gid = batchToggleCard.getAttribute("data-batch-toggle");
      const set = new Set(ui.wardrobeBatch.selectedIds || []);
      if (set.has(gid)) set.delete(gid);
      else set.add(gid);
      ui.wardrobeBatch.selectedIds = Array.from(set);
      renderWardrobeView();
      return;
    }
    if (t.id === "btn-import-card") {
      if ($("io-dropdown-menu")) $("io-dropdown-menu").classList.add("hidden");
      pickImageFile(async (_fname, dataUrl) => {
        toast("正在解析典藏卡片隐藏数据…");
        const res = await apiPost("cards/inspect", { data: dataUrl });
        if (res && res.ok && res.preview) {
          ui.cardImportDraft = { dataUrl, preview: res.preview };
          openCardImportPreviewModal();
        } else {
          toast((res && res.error) || "卡片解析失败。", true);
        }
      });
      return;
    }
    if (t.id === "btn-card-confirm-import") {
      const d = ui.cardImportDraft || {};
      if (!d.dataUrl) return;
      t.disabled = true;
      const res = await apiPost("cards/import", { data: d.dataUrl });
      t.disabled = false;
      if (res && res.ok) {
        toast(`导入成功：新增单品 ${res.garments || 0} 件${res.outfits ? `、套装 ${res.outfits} 套` : ""}。`);
        ui.cardImportDraft = { dataUrl: "", preview: null };
        closeModal();
        await refreshAllData();
      } else {
        toast((res && res.error) || "导入卡片失败。", true);
      }
      return;
    }
    const openCardBtn = t.closest("[data-open-card-studio]");
    if (openCardBtn) {
      const kind = openCardBtn.getAttribute("data-open-card-studio") === "outfit" ? "outfit" : "garment";
      const targetId = openCardBtn.getAttribute("data-card-target-id") || "";
      const targetObj = kind === "outfit"
        ? (ui.outfits || []).find((o) => o.id === targetId)
        : (ui.garments || []).find((g) => g.id === targetId);
      const defaultAuthor = (((ui.settings || {}).card || {}).author_name) || "";
      const authorName = (targetObj && targetObj.author_name) || defaultAuthor;
      const visualMode = kind === "outfit" && targetObj && targetObj.tryon_media_id ? "tryon" : "collage";
      const defaultSub =
        kind === "outfit"
          ? (((targetObj && targetObj.poster_meta) || {}).theme_en || "")
          : (() => {
              const sdef = (ui.schema.slots || []).find((s) => s.key === (targetObj && targetObj.slot));
              return sdef ? `${sdef.label_en} · ${sdef.label_zh}` : "";
            })();
      const defaultTitle =
        kind === "outfit"
          ? ((((targetObj && targetObj.poster_meta) || {}).theme_zh || "").trim() || (targetObj && targetObj.name) || "")
          : (targetObj && targetObj.name) || "";
      ui.cardDraft = {
        kind,
        targetId,
        title: defaultTitle,
        subtitle: defaultSub,
        style: "style_1",
        visualMode,
        bgUrl: "",
        heroUrl: "",
        fgUrl: "",
        metrics: { base_w_pct: 90, base_h_pct: 90, y_bias_pct: -5 },
        showAuthor: true,
        authorName,
        showModel: kind === "outfit",
        modelName: kind === "outfit" ? ((ui.profile && ui.profile.name) || "") : "",
        cropZoom: 1.0,
        cropX: 0.0,
        cropY: 0.0,
        feather: 0,
        layersSeq: 0,
      };
      openCardStudioModal();
      refreshCardPreviewLayers();
      return;
    }
    const cardStyleBtn = t.closest("[data-card-style]");
    if (cardStyleBtn) {
      syncCardDraftFromInputs();
      ui.cardDraft.style = cardStyleBtn.getAttribute("data-card-style") || "style_1";
      document.querySelectorAll("[data-card-style]").forEach((b) => {
        b.classList.toggle("btn-primary", b.getAttribute("data-card-style") === ui.cardDraft.style);
      });
      refreshCardPreviewLayers();
      return;
    }
    const cardVisBtn = t.closest("[data-card-visual]");
    if (cardVisBtn) {
      syncCardDraftFromInputs();
      ui.cardDraft.visualMode = cardVisBtn.getAttribute("data-card-visual") || "collage";
      ui.cardDraft.cropZoom = 1.0;
      ui.cardDraft.cropX = 0.0;
      ui.cardDraft.cropY = 0.0;
      document.querySelectorAll("[data-card-visual]").forEach((b) => {
        b.classList.toggle("btn-primary", b.getAttribute("data-card-visual") === ui.cardDraft.visualMode);
      });
      refreshCardPreviewLayers();
      return;
    }
    if (t.id === "btn-card-reset-crop") {
      ui.cardDraft.cropZoom = 1.0;
      ui.cardDraft.cropX = 0.0;
      ui.cardDraft.cropY = 0.0;
      applyLiveCardHeroTransform();
      return;
    }
    if (t.id === "btn-card-download") {
      const d = ui.cardDraft || {};
      if (!d.targetId) return;
      syncCardDraftFromInputs();
      t.disabled = true;
      const origTxt = t.textContent;
      t.textContent = "正在封装 PNG…";
      const res = await apiPost("cards/render", {
        kind: d.kind,
        id: d.targetId,
        title: d.title,
        subtitle: d.subtitle,
        style: d.style,
        visual_mode: d.visualMode,
        show_author: d.showAuthor,
        author_name: d.authorName,
        show_model: d.showModel,
        model_name: d.modelName,
        crop_zoom: d.cropZoom,
        crop_x: d.cropX,
        crop_y: d.cropY,
        feather: d.feather,
      });
      t.disabled = false;
      t.textContent = origTxt;
      if (res && res.ok && res.data_url) {
        if (d.showAuthor && d.authorName) {
          ui.settings = ui.settings || {};
          ui.settings.card = { ...(ui.settings.card || {}), author_name: d.authorName.slice(0, Number((ui.schema && ui.schema.max_author_len) || 20)) };
        }
        const a = document.createElement("a");
        a.href = res.data_url;
        a.download = res.filename || "wardrobe_card.png";
        document.body.appendChild(a);
        a.click();
        a.remove();
        toast("已生成并下载 PNG 典藏卡片。");
      } else {
        toast((res && res.error) || "典藏卡片导出失败。", true);
      }
      return;
    }
    if (t.id === "btn-export-pack") {
      if ($("io-dropdown-menu")) $("io-dropdown-menu").classList.add("hidden");
      await getBridge().download("packs/export", ui.token ? { token: ui.token } : {}, "solis-wardrobe-pack.zip");
      toast("已启动服装包压缩档下载。");
      return;
    }
    if (t.id === "btn-import-pack") {
      if ($("io-dropdown-menu")) $("io-dropdown-menu").classList.add("hidden");
      pickZipFile(async (_fname, dataUrl) => {
        const res = await apiPost("packs/import", { data: dataUrl });
        if (res && res.ok) {
          toast(`导入完成：新增单品 ${res.garments} 件、套装 ${res.outfits} 套。`);
          await refreshAllData();
        } else {
          toast((res && res.error) || "服装包导入失败。", true);
        }
      });
      return;
    }
    if (t.id === "btn-open-add-garment") {
      tempExtractSrcId = "";
      tempDirectMediaId = "";
      tempDecomposeDataUrl = "";
      openAddGarmentModal();
      return;
    }

    const addModeBtn = t.closest("[data-add-mode]");
    if (addModeBtn) {
      const m = addModeBtn.getAttribute("data-add-mode");
      document.querySelectorAll("[data-add-mode]").forEach((b) => b.classList.toggle("active", b === addModeBtn));
      if ($("ag-common-fields")) $("ag-common-fields").classList.toggle("hidden", m === "decompose");
      ["extract", "decompose", "generate", "direct"].forEach((k) => {
        const pane = $(`ag-panel-${k}`);
        if (pane) pane.classList.toggle("hidden", k !== m);
      });
      document.querySelectorAll("[data-ag-submit]").forEach((btn) => {
        btn.classList.toggle("hidden", btn.getAttribute("data-ag-submit") !== m);
      });
      return;
    }
    if (t.id === "btn-ag-pick-decompose") {
      pickImageFile((fname, dataUrl) => {
        tempDecomposeDataUrl = dataUrl;
        if ($("ag-decompose-status")) $("ag-decompose-status").textContent = `已加载整套图：${fname}`;
      });
      return;
    }
    if (t.id === "btn-ag-run-decompose") {
      if (!tempDecomposeDataUrl) {
        toast("请先选择整套服装参考图片。", true);
        return;
      }
      t.disabled = true;
      toast("正在通过双调用引擎拆解整套散件并成套，请稍候…");
      kickTaskPoll();
      const res = await apiPost("garments/decompose-outfit", {
        data: tempDecomposeDataUrl,
        user_hint: ($("ag-decompose-hint") ? $("ag-decompose-hint").value : "").trim(),
        auto_wear: Boolean($("ag-decompose-wear") && $("ag-decompose-wear").checked),
      });
      t.disabled = false;
      await pollTaskStatus(true);
      if (res && res.ok) {
        const items = res.garments || [];
        const box = $("ag-decompose-result");
        if (box) {
          box.classList.remove("hidden");
          const thumbs = items
            .map(
              (g) => `<div style="text-align:center;">
                <img data-media-id="${escapeHtml(g.media_id)}" data-sw-thumb-px="180" style="width:76px;height:76px;object-fit:contain;border-radius:8px;border:1px solid var(--hairline);background:#f7f7f8;" alt="${escapeHtml(g.name)}" />
                <div style="font-size:11px;margin-top:4px;">${escapeHtml(slotLabel(g.slot))} · ${escapeHtml(g.name)}</div>
              </div>`
            )
            .join("");
          box.innerHTML = `
            <p class="field-label" style="margin-bottom:8px;">已拆解收录 ${items.length} 件单品${res.outfit ? `并组建套装「${escapeHtml(res.outfit.name)}」` : ""}</p>
            <div style="display:flex;gap:10px;flex-wrap:wrap;">${thumbs}</div>`;
          bindLazyImages(box);
        }
        toast(`拆解完成：收录 ${items.length} 件单品${res.outfit ? `，已保存套装「${res.outfit.name}」` : ""}。`);
        await refreshAllData();
      } else {
        toast((res && res.error) || "整套拆解未成功。", true);
      }
      return;
    }
    if (t.id === "btn-ag-pick-src") {
      pickImageFile(async (fname, dataUrl) => {
        const up = await apiPost("media/upload", { category: "original", data: dataUrl });
        if (up && up.ok) {
          tempExtractSrcId = up.media_id;
          $("ag-src-status").textContent = `已上传原始图：${fname}`;
          $("ag-cmp-before").src = dataUrl;
        } else {
          toast((up && up.error) || "图片上传失败。", true);
        }
      });
      return;
    }
    if (t.id === "btn-ag-run-extract") {
      if (!tempExtractSrcId) {
        toast("请先上传需要提取单品的原始参考图。", true);
        return;
      }
      t.disabled = true;
      toast("正在提取服装单品，请稍候…");
      kickTaskPoll();
      const res = await apiPost("garments/extract", {
        source_media_id: tempExtractSrcId,
        slot: $("ag-slot").value,
        scene_type: $("ag-scene").value,
        name: $("ag-name").value.trim(),
        extra_note: $("ag-extract-note").value.trim(),
      });
      t.disabled = false;
      await pollTaskStatus(true);
      if (res && res.ok) {
        const g = res.garment;
        const afterUrl = await loadMediaDataUrl(g.media_id, 0);
        if (afterUrl) {
          $("ag-cmp-after").src = afterUrl;
          $("ag-extract-compare").classList.remove("hidden");
        }
        toast(`单品「${g.name}」已提取并收录至衣橱。`);
        await refreshAllData();
      } else {
        toast((res && res.error) || "单品提取失败。", true);
      }
      return;
    }
    if (t.id === "btn-ag-run-generate") {
      t.disabled = true;
      toast("正在生成标准单品图像，请稍候…");
      kickTaskPoll();
      const res = await apiPost("garments/generate", {
        slot: $("ag-slot").value,
        scene_type: $("ag-scene").value,
        name: $("ag-name").value.trim(),
        description: $("ag-gen-desc").value.trim(),
      });
      t.disabled = false;
      await pollTaskStatus(true);
      if (res && res.ok) {
        toast(`单品「${res.garment.name}」已生成并收录。`);
        closeModal();
        await refreshAllData();
      } else {
        toast((res && res.error) || "单品生成失败。", true);
      }
      return;
    }
    if (t.id === "btn-ag-pick-direct") {
      pickImageFile(async (fname, dataUrl) => {
        const up = await apiPost("media/upload", { category: "garments", data: dataUrl });
        if (up && up.ok) {
          tempDirectMediaId = up.media_id;
          $("ag-direct-status").textContent = `已上传单品图：${fname}`;
        } else {
          toast((up && up.error) || "图片上传失败。", true);
        }
      });
      return;
    }
    if (t.id === "btn-ag-run-direct") {
      if (!tempDirectMediaId) {
        toast("请先选择标准单品图片。", true);
        return;
      }
      const res = await apiPost("garments/save", {
        slot: $("ag-slot").value,
        scene_type: $("ag-scene").value,
        name: $("ag-name").value.trim() || "手动收录单品",
        description: $("ag-direct-desc").value.trim(),
        media_id: tempDirectMediaId,
      });
      if (res && res.ok) {
        toast(`单品「${res.garment.name}」已保存。`);
        closeModal();
        await refreshAllData();
      } else {
        toast((res && res.error) || "保存失败。", true);
      }
      return;
    }

    const useAtelierBtn = t.closest("[data-use-in-atelier]");
    if (useAtelierBtn) {
      const g = garmentById(useAtelierBtn.getAttribute("data-use-in-atelier"));
      if (g) {
        assignComposerSlot(g.slot, g.id);
        ui.composer.activeDrawerSlot = g.slot;
        ui.tab = "atelier";
        await syncComposerPreviewCollage();
        renderActiveView();
      }
      return;
    }
    const editGarmentBtn = t.closest("[data-edit-garment]");
    if (editGarmentBtn) {
      openEditGarmentModal(garmentById(editGarmentBtn.getAttribute("data-edit-garment")));
      return;
    }
    if (t.id === "btn-eg-save") {
      const gid = t.getAttribute("data-garment-id");
      const g = garmentById(gid);
      if (!g) return;
      const tags = $("eg-tags").value.split(/[,，]/).map((x) => x.trim()).filter(Boolean);
      const res = await apiPost("garments/save", {
        ...g,
        name: $("eg-name").value.trim(),
        description: $("eg-desc").value.trim(),
        visual_prompt: $("eg-visual").value.trim(),
        scene_type: $("eg-scene").value,
        ...climateRangeFromBand($("eg-climate").value),
        style_tags: tags,
      });
      if (res && res.ok) {
        toast("单品档案已更新。");
        closeModal();
        await refreshAllData();
      } else {
        toast((res && res.error) || "保存失败。", true);
      }
      return;
    }
    const refineGarmentBtn = t.closest("[data-refine-garment]");
    if (refineGarmentBtn) {
      refineGarmentBtn.disabled = true;
      toast("正在按原图单独精修提取该单品，请稍候…");
      kickTaskPoll();
      const res = await apiPost("garments/refine", { id: refineGarmentBtn.getAttribute("data-refine-garment") });
      refineGarmentBtn.disabled = false;
      await pollTaskStatus(true);
      if (res && res.ok) {
        toast(`单品「${res.garment.name}」精修重提完成，相关拼图将自动更新。`);
        await refreshAllData();
      } else {
        toast((res && res.error) || "单件精修未成功。", true);
      }
      return;
    }
    const delGarmentBtn = t.closest("[data-del-garment]");
    if (delGarmentBtn) {
      const res = await apiPost("garments/delete", { id: delGarmentBtn.getAttribute("data-del-garment") });
      if (res && res.ok) {
        toast("已从衣橱移除该单品。");
        await refreshAllData();
      }
      return;
    }

    // ---- Lookbook ----
    const openLookBtn = t.closest("[data-open-look]");
    if (openLookBtn) {
      if (openLookBtn.classList.contains("portrait-figure-layer") && ui.lookbookFocusZone) {
        applyLookbookFocus("");
        return;
      }
      await openLookbookDetailModal(openLookBtn.getAttribute("data-open-look"));
      return;
    }
    const wearLookBtn = t.closest("[data-wear-look]");
    if (wearLookBtn) {
      const res = await apiPost("outfits/wear", { id: wearLookBtn.getAttribute("data-wear-look") });
      if (res && res.ok) {
        const nSync = Number(res.solis_synced_sessions || 0);
        const syncHint = nSync > 0 ? `（已同步至 ${nSync} 个 SOLIS 对话槽位）` : "";
        toast(`已切换当前穿搭为「${res.active_outfit.name}」${syncHint}。`);
        await refreshAllData();
      } else {
        toast((res && res.error) || "更换穿搭未成功。", true);
      }
      return;
    }
    const editLookBtn = t.closest("[data-edit-look]");
    if (editLookBtn) {
      const outfit = ui.outfits.find((o) => o.id === editLookBtn.getAttribute("data-edit-look"));
      if (outfit) {
        loadOutfitIntoComposer(outfit);
        closeModal();
        ui.tab = "atelier";
        renderActiveView();
      }
      return;
    }
    const modalTryonBtn = t.closest("[data-modal-tryon]");
    if (modalTryonBtn) {
      const oid = modalTryonBtn.getAttribute("data-modal-tryon");
      openTryonStudioModal(oid, "modal");
      return;
    }
    const delLookBtn = t.closest("[data-del-look]");
    if (delLookBtn) {
      const res = await apiPost("outfits/delete", { id: delLookBtn.getAttribute("data-del-look") });
      if (res && res.ok) {
        toast("套装档案已删除。");
        closeModal();
        await refreshAllData();
      }
      return;
    }

    // ---- Journal & Lightbox ----
    const detail = t.closest("[data-portrait-detail]");
    if (detail) {
      const outfit = ui.outfits.find(o => o.id === detail.dataset.portraitDetail);
      if (!outfit) return;
      const records = await apiGet("photos/list", {outfit_id: outfit.id, mode: "portrait", status: "all", limit: "1000"});
      if (!records?.ok) return toast(records?.error || "立绘记录读取失败。", true);
      const items = records.items || [];
      const current = items.findIndex(p => p.media_id === outfit.tryon_media_id);
      const selected = items[current] || {mode: "portrait", media_id: outfit.tryon_media_id, outfit_name: outfit.name};
      ui.lightboxItems = [selected, ...items.filter(p => p.status === "active" && p.id !== selected.id)];
      await openLightbox(0);
      return;
    }
    if (t.dataset.portraitSource) {
      await openLightbox(ui.lightboxIndex, t.dataset.portraitSource === "original");
      return;
    }
    if (t.dataset.portraitRecut) {
      const id = t.dataset.portraitRecut;
      const remote = ui.settings?.portrait_cutout?.mode === "remote";
      if (remote && !window.confirm("将生图原图发送到已配置的远程抠图服务，是否继续？")) return;
      const revision = lightboxRevision;
      const previous = ui.lightboxItems.slice();
      t.disabled = true;
      t.textContent = "抠图中…";
      try {
        const res = await apiPost("portraits/recut", {photo_id: id, allow_remote: remote});
        if (!res?.ok) return toast(res?.error || "重新抠图失败。", true);
        await refreshPhotos();
        renderActiveView();
        if (revision === lightboxRevision) {
          ui.lightboxItems = [res.photo, ...previous.filter(p => p.id !== res.photo.id)];
          await openLightbox(0);
        }
        toast(res.reused ? "已有相同成品，未重复保存。" : "新版已存入影像志，原立绘未被替换。");
      } catch (err) {
        toast("请求或刷新失败，请先到影像志检查是否已保存。", true);
      } finally {
        t.disabled = false;
        t.textContent = "重新抠图";
      }
      return;
    }
    const dlBtn = t.closest("[data-dl-media]");
    if (dlBtn) {
      await downloadMediaById(
        dlBtn.getAttribute("data-dl-media"),
        dlBtn.getAttribute("data-dl-name") || "wardrobe_photo"
      );
      return;
    }
    const openDeckBtn = t.closest("[data-open-deck]");
    if (openDeckBtn) {
      openPhotoDeck(openDeckBtn.getAttribute("data-open-deck"), 0);
      return;
    }
    if (t.id === "btn-deck-close" || t.id === "photo-deck-overlay") {
      closePhotoDeck();
      return;
    }
    const deckStepBtn = t.closest("[data-deck-step]");
    if (deckStepBtn && ui.photoDeck && ui.photoDeck.open) {
      ui.photoDeck.index += Number(deckStepBtn.getAttribute("data-deck-step") || 0);
      renderPhotoDeckOverlay();
      return;
    }
    const deckJumpBtn = t.closest("[data-deck-jump]");
    if (deckJumpBtn && ui.photoDeck && ui.photoDeck.open) {
      ui.photoDeck.index = Number(deckJumpBtn.getAttribute("data-deck-jump") || 0);
      renderPhotoDeckOverlay();
      return;
    }
    const openOutfitPhoto = t.closest("[data-open-outfit-photo]");
    if (openOutfitPhoto) {
      openLightbox(Number(openOutfitPhoto.getAttribute("data-open-outfit-photo") || 0));
      return;
    }
    const openPhoto = t.closest("[data-open-photo]");
    if (openPhoto) {
      openLightbox(Number(openPhoto.getAttribute("data-open-photo") || 0));
      return;
    }
    const zoomMediaEl = t.closest("[data-zoom-media]");
    if (zoomMediaEl) {
      const zMid = zoomMediaEl.getAttribute("data-zoom-media");
      if (zMid) {
        ui.lightboxItems = [
          {
            id: "ref_zoom",
            media_id: zMid,
            mode: "ref",
            outfit_name: "人物形象参考原图",
            intent: "人物核心身份外貌参考图全屏预览",
            created_at: (ui.profile && ui.profile.updated_at) || Date.now() / 1000,
          },
        ];
        openLightbox(0);
      }
      return;
    }
    const pagerBtn = t.closest("[data-pager-kind]");
    if (pagerBtn && !pagerBtn.disabled) {
      const kind = pagerBtn.getAttribute("data-pager-kind") || "";
      const nextPage = Math.max(1, Number(pagerBtn.getAttribute("data-pager-page") || 1));
      if (kind === "wardrobe") {
        ui.wardrobePage = nextPage;
        renderWardrobeView();
        window.scrollTo({ top: 0, behavior: "smooth" });
      } else if (kind === "lookbook-grid") {
        ui.lookbookGridPage = nextPage;
        renderLookbookView();
        window.scrollTo({ top: 0, behavior: "smooth" });
      } else if (kind === "journal") {
        await fetchJournalPage(nextPage);
        renderJournalView();
        window.scrollTo({ top: 0, behavior: "smooth" });
      }
      return;
    }

    const jTabBtn = t.closest("[data-journal-tab]");
    if (jTabBtn) {
      ui.journalTab = jTabBtn.getAttribute("data-journal-tab") || "active";
      ui.journalPage = 1;
      await fetchJournalPage(1);
      renderJournalView();
      return;
    }
    const delPhoto = t.closest("[data-del-photo]");
    if (delPhoto) {
      const res = await apiPost("photos/delete", { id: delPhoto.getAttribute("data-del-photo") });
      if (res && res.ok) {
        if (res.counts) ui.photoCounts = res.counts;
        const retention = Number((((ui.settings || {}).runtime || {}).archive_retention_days) || 14);
        toast(`摄影作品已移入归档（保留 ${retention} 天后自动彻底清理）。`);
        await refreshPhotos();
        renderJournalView();
      }
      return;
    }
    const restorePhoto = t.closest("[data-restore-photo]");
    if (restorePhoto) {
      const res = await apiPost("photos/restore", { id: restorePhoto.getAttribute("data-restore-photo") });
      if (res && res.ok) {
        if (res.counts) ui.photoCounts = res.counts;
        toast("作品已恢复至影像作品列表。");
        await refreshPhotos();
        renderJournalView();
      }
      return;
    }
    const purgePhoto = t.closest("[data-purge-photo]");
    if (purgePhoto) {
      const res = await apiPost("photos/purge", { id: purgePhoto.getAttribute("data-purge-photo") });
      if (res && res.ok) {
        if (res.counts) ui.photoCounts = res.counts;
        toast(`已彻底删除记录并清理本地图片文件 ${res.removed_files || 0} 个。`);
        await refreshAllData();
      }
      return;
    }
    const purgeStatus = t.closest("[data-purge-status]");
    if (purgeStatus) {
      const st = purgeStatus.getAttribute("data-purge-status") || "";
      const res = await apiPost("photos/purge", { status: st });
      if (res && res.ok) {
        if (res.counts) ui.photoCounts = res.counts;
        toast(`已清空 ${res.deleted_records || 0} 条记录并删除本地文件 ${res.removed_files || 0} 个。`);
        await refreshAllData();
      }
      return;
    }

    if (t.id === "btn-rembg-prepare") {
      const modelName = "birefnet-general-lite";
      const isReady = t.dataset.modelReady === "1";
      const statusEl = $("rembg-env-status");
      if (isReady) {
        t.disabled = true;
        t.textContent = "正在删除…";
        const delRes = await apiPost("settings/rembg-delete", { rembg_model: modelName });
        t.disabled = false;
        if (delRes && delRes.ok) {
          if (ui.schema) {
            ui.schema.rembg_status = delRes;
            if (delRes.rembg_statuses) ui.schema.rembg_statuses = delRes.rembg_statuses;
          }
          t.dataset.modelReady = "0";
          t.textContent = "下载 AI 权重";
          if ($("cfg-cutout-badge") && $("cfg-cutout-mode") && $("cfg-cutout-mode").value === "rembg") {
            $("cfg-cutout-badge").textContent = "待下载权重";
          }
          if (statusEl) {
            statusEl.textContent = delRes.installed
              ? "已安装 onnxruntime，点击右侧按钮立即下载模型权重"
              : "尚未安装 onnxruntime（安装包约 25 MB），点击右侧按钮安装并下载权重";
          }
          toast(`已删除本地权重 ${modelName}.onnx。`);
        } else {
          t.textContent = "删除权重";
          const msg = (delRes && delRes.error) || "删除本地权重失败。";
          if (statusEl) statusEl.textContent = msg;
          toast(msg, true);
        }
        return;
      }
      t.textContent = "正在下载权重…";
      t.disabled = true;
      if (statusEl) statusEl.textContent = "已启动后台下载（可在右下角任务球查看实时进度）…";
      toast(`已开始下载 ${modelName} 权重，可先关闭弹窗在任务球查看进度…`);
      kickTaskPoll();
      const rembgProxy = ($("cfg-rembg-proxy") && $("cfg-rembg-proxy").value.trim()) || "";
      const rembgSource = ($("cfg-rembg-source") && $("cfg-rembg-source").value) || "auto";
      const startRes = await apiPost("settings/rembg-prepare", {
        rembg_model: modelName,
        rembg_proxy: rembgProxy,
        rembg_source: rembgSource,
        force_redownload: false,
      });
      if (!startRes || !startRes.ok) {
        t.disabled = false;
        t.textContent = "下载 AI 权重";
        const msg = (startRes && startRes.error) || "启动下载失败。";
        if (statusEl) statusEl.textContent = msg;
        toast(msg, true);
        return;
      }
      const taskId = startRes.task_id || "";
      const pollLoop = async () => {
        for (;;) {
          await new Promise((r) => window.setTimeout(r, 1200));
          const st = await apiGet("tasks/status");
          if (!st || !st.ok) continue;
          if (st.rembg_statuses && ui.schema) {
            ui.schema.rembg_statuses = st.rembg_statuses;
          }
          const items = Array.isArray(st.items) ? st.items : [];
          const tk = taskId
            ? items.find((it) => it && it.id === taskId)
            : items.find((it) => it && it.kind === "rembg_setup");
          const curStatusEl = $("rembg-env-status");
          const curBtn = $("btn-rembg-prepare");
          if (!tk) continue;
          if (tk.status === "running") {
            if (curStatusEl && tk.stage) curStatusEl.textContent = tk.stage;
            continue;
          }
          await pollTaskStatus(true);
          if (tk.status === "done") {
            if (ui.schema && st.rembg_statuses && st.rembg_statuses[modelName]) {
              ui.schema.rembg_status = st.rembg_statuses[modelName];
            }
            if ($("cfg-cutout-mode")) $("cfg-cutout-mode").value = "rembg";
            if (curBtn) {
              curBtn.disabled = false;
              curBtn.dataset.modelReady = "1";
              curBtn.textContent = "删除权重";
            }
            if ($("cfg-cutout-badge")) $("cfg-cutout-badge").textContent = "本机 AI 就绪";
            if (curStatusEl) curStatusEl.textContent = `环境已就绪（本地权重已缓存：${modelName}）`;
            toast("本机 AI 抠图权重已就绪并自动启用。");
          } else {
            if (curBtn) {
              curBtn.disabled = false;
              curBtn.textContent = curBtn.dataset.modelReady === "1" ? "删除权重" : "下载 AI 权重";
            }
            const msg = tk.error || tk.stage || "权重下载失败。";
            if (curStatusEl) curStatusEl.textContent = msg;
            toast(msg, true);
          }
          break;
        }
      };
      pollLoop();
      return;
    }
    if (t.id === "btn-test-remote-cutout") {
      const urlVal = ($("cfg-cutout-remote-url") && $("cfg-cutout-remote-url").value.trim()) || "";
      if (!urlVal) {
        toast("请先填写远程抠图接口地址。", true);
        return;
      }
      t.disabled = true;
      const stEl = $("remote-cutout-test-status");
      if (stEl) stEl.textContent = "正在发送测试图验证远程抠图接口…";
      const keyRaw = ($("cfg-cutout-remote-key") && $("cfg-cutout-remote-key").value.trim()) || "__KEEP__";
      const res = await apiPost("settings/cutout-test", {
        config: {
          remote_protocol: ($("cfg-cutout-remote-proto") && $("cfg-cutout-remote-proto").value) || "rembg_http",
          remote_url: urlVal,
          remote_api_key: keyRaw,
          remote_model: ($("cfg-cutout-remote-model") && $("cfg-cutout-remote-model").value.trim()) || "",
          remote_proxy: ($("cfg-cutout-remote-proxy") && $("cfg-cutout-remote-proxy").value.trim()) || "",
          remote_timeout: Math.max(5, Math.min(180, Number(($("cfg-cutout-remote-timeout") && $("cfg-cutout-remote-timeout").value) || 45))),
        },
      });
      t.disabled = false;
      const msg = (res && res.message) || (res && res.ok ? "连通正常" : "连通失败");
      if (stEl) stEl.textContent = msg;
      toast(msg, !(res && res.ok));
      return;
    }

    // ---- Settings Summary Modals & Actions ----
    if (t.id === "btn-open-profile-modal") {
      openProfileModal();
      return;
    }
    if (t.id === "btn-open-providers-modal") {
      openProvidersModal();
      return;
    }
    if (t.id === "btn-open-presets-modal") {
      openPresetsModal();
      return;
    }
    if (t.id === "btn-open-test-shoot-modal") {
      openTestShootModal();
      return;
    }
    if (t.dataset.policyPage) {
      const page = t.dataset.policyPage;
      document.querySelectorAll("[data-policy-page]").forEach(btn => btn.setAttribute("aria-pressed", String(btn.dataset.policyPage === page)));
      document.querySelectorAll("[data-policy-panel]").forEach(panel => { panel.hidden = panel.dataset.policyPanel !== page; });
      return;
    }
    if (t.id === "btn-open-policy-modal" || t.id === "btn-open-portrait-settings") {
      openPolicySecurityModal(t.id === "btn-open-portrait-settings" ? "portrait" : "daily");
      return;
    }
    if (t.id === "btn-quick-test-prov") {
      const res = await apiPost("providers/test", {
        role: "photo",
        config: (ui.settings.providers || {}).photo || {},
      });
      toast((res && res.message) || "检测完成。", !(res && res.ok));
      return;
    }
    if (t.id === "btn-upload-ref-img") {
      pickImageFile(async (_fname, dataUrl) => {
        const up = await apiPost("media/upload", { category: "refs", data: dataUrl });
        if (up && up.ok) {
          const refs = [...(ui.profile.ref_media_ids || []), up.media_id].slice(-3);
          ui.profile.ref_media_ids = refs;
          if (!ui.profile.primary_ref_media_id) ui.profile.primary_ref_media_id = up.media_id;
          await apiPost("profile/save", ui.profile);
          toast("人物参考图已上传。");
          openProfileModal();
          renderSettingsView();
        } else {
          toast((up && up.error) || "上传失败。", true);
        }
      });
      return;
    }
    const setPrimaryRef = t.closest("[data-set-primary-ref]");
    if (setPrimaryRef) {
      const targetMid = setPrimaryRef.getAttribute("data-set-primary-ref");
      const rawRefs = Array.isArray(ui.profile.ref_media_ids) ? ui.profile.ref_media_ids.filter(Boolean) : [];
      ui.profile.primary_ref_media_id = targetMid;
      ui.profile.ref_media_ids = [targetMid, ...rawRefs.filter((x) => x !== targetMid)];
      const res = await apiPost("profile/save", ui.profile);
      if (res && res.ok && res.profile) ui.profile = res.profile;
      toast("已设为主形象参考图并排至第一位。");
      openProfileModal();
      renderSettingsView();
      return;
    }
    const delRef = t.closest("[data-del-ref]");
    if (delRef) {
      const mid = delRef.getAttribute("data-del-ref");
      ui.profile.ref_media_ids = (ui.profile.ref_media_ids || []).filter((x) => x !== mid);
      if (ui.profile.primary_ref_media_id === mid) {
        ui.profile.primary_ref_media_id = ui.profile.ref_media_ids[0] || "";
      }
      await apiPost("profile/save", ui.profile);
      openProfileModal();
      renderSettingsView();
      return;
    }
    if (t.id === "btn-import-solis-persona") {
      t.disabled = true;
      toast("正在读取 SOLIS 当前人设…");
      const res = await apiPost("profile/import-solis", {});
      t.disabled = false;
      if (res && res.ok) {
        ui.profile.appearance_text = res.appearance_text || "";
        if ($("prof-appearance")) $("prof-appearance").value = ui.profile.appearance_text;
        if (res.gender === "male" || res.gender === "female") {
          ui.profile.gender = res.gender;
          if ($("prof-gender")) $("prof-gender").value = res.gender;
        }
        const gLabel = ui.profile.gender === "male" ? "成年男性" : "成年女性";
        toast(`已导入 SOLIS 人设描述并自动填入性别（${gLabel}）。`);
      } else {
        toast((res && res.error) || "导入 SOLIS 人设失败。", true);
      }
      return;
    }
    if (t.id === "btn-open-turnaround-modal") {
      if (ui.profile?.scope_key && ui.profile.scope_key !== "default" && !ui.profile.id) {
        toast("请先保存新角色档案，再生成配对参考图。", true);
        return;
      }
      // Snapshot unsaved profile field drafts so returning preserves user edits
      if ($("prof-name")) ui.profile.name = $("prof-name").value;
      if ($("prof-art-style")) ui.profile.art_style = $("prof-art-style").value;
      if ($("prof-gender")) ui.profile.gender = $("prof-gender").value;
      if ($("prof-appearance")) ui.profile.appearance_text = $("prof-appearance").value;
      if ($("prof-style")) ui.profile.style_prompt = $("prof-style").value;
      if ($("prof-negative")) ui.profile.negative_prompt = $("prof-negative").value;
      ui.turnaroundDraft = {
        refs: [],
        prompt: "",
        resultMediaId: "",
        replaceTarget: "",
        setAsPrimary: true,
        stage: "edit",
        sourceMediaIds: [],
        assetPickerOpen: false,
        assetCategory: "all",
        assetItems: [],
      };
      openTurnaroundModal();
      return;
    }
    if (t.id === "btn-ta-back-profile") {
      openProfileModal();
      return;
    }
    if (t.id === "btn-ta-back-edit") {
      ui.turnaroundDraft.stage = "edit";
      openTurnaroundModal();
      return;
    }
    if (t.id === "btn-ta-add-ref") {
      const draft = ui.turnaroundDraft;
      if ($("ta-prompt")) draft.prompt = $("ta-prompt").value;
      if ((draft.refs || []).length + (draft.sourceMediaIds || []).length >= 3) {
        toast("最多附带 3 张参考图。", true);
        return;
      }
      pickImageFile(async (fname, dataUrl) => {
        if ((draft.refs || []).length + (draft.sourceMediaIds || []).length >= 3) return;
        const upRes = await apiPost("media/upload", { category: "refs", data: dataUrl });
        if (upRes && upRes.ok && upRes.media_id) {
          draft.sourceMediaIds = [...(draft.sourceMediaIds || []), upRes.media_id];
          if (draft.assetPickerOpen) {
            const cat = draft.assetCategory && draft.assetCategory !== "all" ? draft.assetCategory : "";
            const aRes = await apiGet("media/assets", { category: cat, limit: "60" });
            if (aRes && aRes.ok) draft.assetItems = aRes.items || [];
          }
          toast(`已上传参考图「${fname}」并加入历史资产。`);
          openTurnaroundModal();
        } else {
          toast((upRes && upRes.error) || "参考图上传失败。", true);
        }
      });
      return;
    }
    const taDelRefBtn = t.closest("[data-ta-del-ref]");
    if (taDelRefBtn) {
      const draft = ui.turnaroundDraft;
      if ($("ta-prompt")) draft.prompt = $("ta-prompt").value;
      const idx = Number(taDelRefBtn.getAttribute("data-ta-del-ref"));
      draft.refs = (draft.refs || []).filter((_, i) => i !== idx);
      openTurnaroundModal();
      return;
    }
    const taDelLibBtn = t.closest("[data-ta-del-lib-ref]");
    if (taDelLibBtn) {
      const draft = ui.turnaroundDraft;
      if ($("ta-prompt")) draft.prompt = $("ta-prompt").value;
      const mid = taDelLibBtn.getAttribute("data-ta-del-lib-ref");
      draft.sourceMediaIds = (draft.sourceMediaIds || []).filter((x) => x !== mid);
      openTurnaroundModal();
      return;
    }
    if (t.id === "btn-ta-toggle-assets") {
      const draft = ui.turnaroundDraft;
      if ($("ta-prompt")) draft.prompt = $("ta-prompt").value;
      draft.assetPickerOpen = !draft.assetPickerOpen;
      if (draft.assetPickerOpen) {
        const cat = draft.assetCategory && draft.assetCategory !== "all" ? draft.assetCategory : "";
        const aRes = await apiGet("media/assets", { category: cat, limit: "60" });
        if (aRes && aRes.ok) draft.assetItems = aRes.items || [];
      }
      openTurnaroundModal();
      return;
    }
    const taAssetCatBtn = t.closest("[data-ta-asset-cat]");
    if (taAssetCatBtn) {
      const draft = ui.turnaroundDraft;
      if ($("ta-prompt")) draft.prompt = $("ta-prompt").value;
      draft.assetCategory = taAssetCatBtn.getAttribute("data-ta-asset-cat") || "all";
      const cat = draft.assetCategory !== "all" ? draft.assetCategory : "";
      const aRes = await apiGet("media/assets", { category: cat, limit: "60" });
      if (aRes && aRes.ok) draft.assetItems = aRes.items || [];
      openTurnaroundModal();
      return;
    }
    const taPickAssetBtn = t.closest("[data-ta-pick-asset]");
    if (taPickAssetBtn) {
      const draft = ui.turnaroundDraft;
      if ($("ta-prompt")) draft.prompt = $("ta-prompt").value;
      const mid = taPickAssetBtn.getAttribute("data-ta-pick-asset") || "";
      if (!mid) return;
      const exists = (draft.sourceMediaIds || []).includes(mid);
      if (exists) {
        draft.sourceMediaIds = (draft.sourceMediaIds || []).filter((x) => x !== mid);
      } else {
        if ((draft.refs || []).length + (draft.sourceMediaIds || []).length >= 3) {
          toast("最多附带 3 张参考图。", true);
          return;
        }
        draft.sourceMediaIds = [...(draft.sourceMediaIds || []), mid];
      }
      openTurnaroundModal();
      return;
    }
    if (t.id === "btn-ta-fill-desc") {
      const text = String((ui.profile && ui.profile.appearance_text) || "").trim();
      ui.turnaroundDraft.prompt = text;
      if ($("ta-prompt")) $("ta-prompt").value = text;
      toast("已代入当前档案外貌描述，可继续补充细节。");
      return;
    }
    if (t.id === "btn-ta-generate") {
      const draft = ui.turnaroundDraft;
      const note = ($("ta-prompt") ? $("ta-prompt").value : draft.prompt || "").trim();
      draft.prompt = note;
      const refPayloads = (draft.refs || []).map((r) => ({ data: r.dataUrl, mime: r.mime || "image/png" }));
      const libIds = draft.sourceMediaIds || [];
      if (!refPayloads.length && !libIds.length && !note) {
        toast("请至少上传一张参考图，或填写补充文案与细节描述。", true);
        return;
      }
      t.disabled = true;
      toast("正在生成四视图与正面头肩图…");
      kickTaskPoll();
      const res = await apiPost("profile/generate-ref", {
        scope_key: (ui.profile && ui.profile.scope_key) || "default",
        art_style: (ui.profile && ui.profile.art_style) || "anime",
        gender: (ui.profile && ui.profile.gender) || "female",
        appearance_text: "",
        extra_note: note,
        style_prompt: "",
        negative_prompt: "",
        reference_images: refPayloads,
        source_media_ids: libIds,
        save_to_profile: false,
        include_headshot: true,
      });
      t.disabled = false;
      await pollTaskStatus(true);
      if (res && res.ok && res.media_id) {
        draft.resultMediaId = res.media_id;
        draft.headshotId = res.headshot_media_id || "";
        draft.pair = true;
        draft.stage = "result";
        toast(res.warning || "参考图已生成，请预览后选择下载或加入图库。", !!res.warning);
        openTurnaroundModal();
      } else {
        toast((res && res.error) || "角色四视图生成失败。", true);
      }
      return;
    }
    if (t.id === "btn-ta-download-headshot") {
      const mid = ui.turnaroundDraft?.headshotId;
      if (mid) await downloadMediaById(mid, `${ui.profile?.name || "character"}_headshot`);
      return;
    }
    if (t.id === "btn-ta-download") {
      const mid = ui.turnaroundDraft && ui.turnaroundDraft.resultMediaId;
      if (mid) await downloadMediaById(mid, `${(ui.profile && ui.profile.name) || "character"}_turnaround`);
      return;
    }
    const taReplacePick = t.closest("[data-ta-replace-pick]");
    if (taReplacePick) {
      ui.turnaroundDraft.pair = !!$("ta-pair")?.checked;
      ui.turnaroundDraft.replaceTarget = taReplacePick.getAttribute("data-ta-replace-pick") || "";
      if ($("ta-set-primary")) ui.turnaroundDraft.setAsPrimary = $("ta-set-primary").checked;
      openTurnaroundModal();
      return;
    }
    if (t.id === "btn-ta-apply-ref") {
      const draft = ui.turnaroundDraft;
      const setPrimary = $("ta-set-primary") ? $("ta-set-primary").checked : draft.setAsPrimary !== false;
      const isFull = (ui.profile.ref_media_ids || []).length >= 3;
      const replaceId = isFull ? (draft.replaceTarget || "") : "";
      if (isFull && !replaceId) {
        toast("请选择要替换的已有参考图。", true);
        return;
      }
      t.disabled = true;
      const pairId = ($("ta-pair")?.checked ?? draft.pair) ? draft.headshotId : "";
      const res = await apiPost("profile/apply-ref", {
        scope_key: (ui.profile && ui.profile.scope_key) || "default",
        media_id: draft.resultMediaId,
        headshot_media_id: pairId,
        replace_media_id: replaceId,
        set_as_primary: setPrimary,
      });
      t.disabled = false;
      if (res && res.ok && res.profile) {
        if (!res.profile.ref_media_ids?.includes(draft.resultMediaId) ||
            (pairId && res.profile.headshots?.[draft.resultMediaId] !== pairId)) {
          toast("未确认参考图完整入库，请先下载保留原图，再重试。", true);
          return;
        }
        ui.profile = res.profile;
        toast(pairId ? "四视图与正面头肩图已配对保存，共占 1 个名额。" : "四视图已单独保存。");
        openProfileModal();
        renderSettingsView();
      } else {
        toast((res && res.error) || "更新参考图库失败。", true);
      }
      return;
    }
    if (t.id === "btn-tasks-clear") {
      const res = await apiPost("tasks/clear", {});
      if (res && res.ok) {
        ui.tasks.items = res.items || [];
        ui.tasks.running = Number(res.running || 0);
        renderTaskDock();
      }
      return;
    }
    if (t.id === "btn-tasks-close") {
      ui.tasks.expanded = false;
      renderTaskDock();
      return;
    }
    if (t.id === "btn-infer-appearance") {
      toast("正在分析人物参考图外貌特征…");
      const res = await apiPost("profile/infer", { ref_media_ids: ui.profile.ref_media_ids || [] });
      if (res && res.ok) {
        ui.profile.appearance_text = res.appearance_text;
        if ($("prof-appearance")) $("prof-appearance").value = res.appearance_text;
        toast("已完成外貌特征提炼。");
      } else {
        toast((res && res.error) || "反推失败。", true);
      }
      return;
    }
    if (t.id === "btn-prof-new") {
      const nextIdx = (ui.profiles || []).length + 1;
      const animeDefaults = ((ui.schema && ui.schema.profile_art_style_defaults) || {}).anime || {};
      ui.profile = {
        scope_key: `prof_${Date.now().toString(36)}`,
        name: `角色形象档案 #${nextIdx}`,
        art_style: "anime",
        gender: "female",
        appearance_text: "",
        style_prompt: animeDefaults.style_prompt || "日系二次元插画质感，干净通透的线条与赛璐璐光影，柔和发丝光泽",
        negative_prompt: animeDefaults.negative_prompt || "三次元写实照片，真人皮肤纹理，3D渲染，多余肢体，畸变手指，水印，画面文字，低清晰度",
        ref_media_ids: [],
        primary_ref_media_id: "",
      };
      openProfileModal();
      return;
    }
    if (t.id === "btn-prof-del") {
      const sk = (ui.profile && ui.profile.scope_key) || "default";
      if (sk === "default") return;
      const res = await apiPost("profile/delete", { scope_key: sk });
      if (res && res.ok) {
        ui.profile = res.profile;
        ui.profiles = res.profiles || [];
        ui.activeProfileScope = res.active_profile_scope || "default";
        toast("已删除自定义形象档案，并切回默认档案。");
        openProfileModal();
        renderSettingsView();
      } else {
        toast((res && res.error) || "删除失败。", true);
      }
      return;
    }
    if (t.id === "btn-save-profile") {
      const res = await apiPost("profile/save", {
        ...ui.profile,
        scope_key: (ui.profile && ui.profile.scope_key) || "default",
        name: $("prof-name").value.trim() || "未命名形象档案",
        art_style: ($("prof-art-style") ? $("prof-art-style").value : ui.profile.art_style || "anime"),
        gender: ($("prof-gender") ? $("prof-gender").value : ui.profile.gender || "female"),
        appearance_text: $("prof-appearance").value.trim(),
        style_prompt: $("prof-style").value.trim(),
        negative_prompt: $("prof-negative").value.trim(),
        activate: true,
        preserve_saved_refs: true,
      });
      if (res && res.ok) {
        ui.profile = res.profile;
        if (Array.isArray(res.profiles)) ui.profiles = res.profiles;
        if (res.active_profile_scope) ui.activeProfileScope = res.active_profile_scope;
        toast(`人物形象档案「${res.profile.name}」已保存并启用。`);
        closeModal();
        renderSettingsView();
      }
      return;
    }
    if (t.id === "btn-save-settings") {
      const res = await apiPost("settings/save", { settings: collectProviderPayload() });
      if (res && res.ok) {
        ui.settings = res.settings;
        ui.photoPoolDraft = null;
        toast("生图供应商池与视觉配置已保存。");
        closeModal();
        renderSettingsView();
      }
      return;
    }
    if (t.id === "btn-add-photo-prov") {
      syncPhotoPoolDraftFromDom();
      ui.photoPoolDraft = ui.photoPoolDraft || [];
      const nextNum = ui.photoPoolDraft.length + 1;
      ui.photoPoolDraft.push({
        id: `prov_${Date.now().toString(36)}`,
        name: `备用供应商 #${nextNum}`,
        enabled: true,
        protocol: "openai_chat_image",
        base_url: "",
        api_key: "",
        api_key_configured: false,
        model: "",
        default_resolution: "",
        default_quality: "",
        timeout_seconds: 120,
        proxy: "",
      });
      openProvidersModal(true);
      return;
    }
    const provUpBtn = t.closest("[data-prov-up]");
    if (provUpBtn) {
      syncPhotoPoolDraftFromDom();
      const idx = Number(provUpBtn.getAttribute("data-prov-up"));
      if (idx > 0 && ui.photoPoolDraft && idx < ui.photoPoolDraft.length) {
        [ui.photoPoolDraft[idx - 1], ui.photoPoolDraft[idx]] = [ui.photoPoolDraft[idx], ui.photoPoolDraft[idx - 1]];
        openProvidersModal(true);
      }
      return;
    }
    const provDownBtn = t.closest("[data-prov-down]");
    if (provDownBtn) {
      syncPhotoPoolDraftFromDom();
      const idx = Number(provDownBtn.getAttribute("data-prov-down"));
      if (ui.photoPoolDraft && idx >= 0 && idx < ui.photoPoolDraft.length - 1) {
        [ui.photoPoolDraft[idx], ui.photoPoolDraft[idx + 1]] = [ui.photoPoolDraft[idx + 1], ui.photoPoolDraft[idx]];
        openProvidersModal(true);
      }
      return;
    }
    const provDelBtn = t.closest("[data-prov-del]");
    if (provDelBtn) {
      syncPhotoPoolDraftFromDom();
      const idx = Number(provDelBtn.getAttribute("data-prov-del"));
      if (ui.photoPoolDraft && ui.photoPoolDraft.length > 1) {
        ui.photoPoolDraft.splice(idx, 1);
        openProvidersModal(true);
      }
      return;
    }
    const provTestBtn = t.closest("[data-prov-test]");
    if (provTestBtn) {
      const pool = syncPhotoPoolDraftFromDom();
      const idx = Number(provTestBtn.getAttribute("data-prov-test"));
      const cfg = pool[idx];
      if (!cfg) return;
      provTestBtn.disabled = true;
      const res = await apiPost("providers/test", { role: "photo", config: cfg });
      provTestBtn.disabled = false;
      toast((res && res.message) || "检测完成。", !(res && res.ok));
      return;
    }
    if (t.id === "btn-test-photo-prov") {
      const cfg = collectProviderPayload().providers.photo;
      const res = await apiPost("providers/test", { role: "photo", config: cfg });
      toast((res && res.message) || "检测完成。", !(res && res.ok));
      return;
    }
    const provFetchBtn = t.closest("[data-prov-fetch]");
    if (provFetchBtn) {
      const pool = syncPhotoPoolDraftFromDom();
      const idx = Number(provFetchBtn.getAttribute("data-prov-fetch"));
      const cfg = pool[idx];
      if (!cfg) return;
      provFetchBtn.disabled = true;
      const res = await apiPost("providers/models", { role: "photo", config: cfg });
      provFetchBtn.disabled = false;
      if (res && res.ok && Array.isArray(res.models) && res.models.length) {
        ui.fetchedPhotoModels = Array.from(new Set([...res.models, ...(ui.fetchedPhotoModels || [])]));
        openProvidersModal(true);
        toast(res.message || `已拉取 ${res.models.length} 个模型。`);
      } else {
        toast((res && res.message) || "未能获取模型列表，请检查接口地址与密钥。", true);
      }
      return;
    }
    if (t.id === "btn-reset-safety-prompt") {
      const defs = (ui.schema && ui.schema.safety_defaults) || {};
      if ($("cfg-safety-enabled")) $("cfg-safety-enabled").checked = true;
      if ($("cfg-safety-anchor") && defs.anchor_template) $("cfg-safety-anchor").value = defs.anchor_template;
      if ($("cfg-safety-rules") && Array.isArray(defs.replacements)) {
        $("cfg-safety-rules").value = defs.replacements.map((r) => `${r.from || ""} => ${r.to || ""}`).filter(Boolean).join("\n");
      }
      toast("已填入默认合规锚点与词汇规范模板，点击下方保存生效。");
      return;
    }
    if (t.id === "btn-save-daily-solis") {
      const splitKw = (val) =>
        String(val || "")
          .split(/[,，、;；\n]+/)
          .map((x) => x.trim())
          .filter(Boolean);
      const homeSet = new Set(splitKw($("cfg-solis-home-extra") ? $("cfg-solis-home-extra").value : ""));
      const changeSet = new Set(splitKw($("cfg-solis-change-extra") ? $("cfg-solis-change-extra").value : ""));
      document.querySelectorAll(".cfg-loc-home-node:checked").forEach((el) => {
        const nid = el.getAttribute("data-loc-home");
        if (nid) homeSet.add(nid);
      });
      document.querySelectorAll(".cfg-loc-change-node:checked").forEach((el) => {
        const nid = el.getAttribute("data-loc-change");
        if (nid) changeSet.add(nid);
      });
      homeSet.forEach((h) => changeSet.add(h));
      const sceneOn = $("cfg-solis-scene").checked;
      const safetyRulesRaw = $("cfg-safety-rules") ? $("cfg-safety-rules").value : "";
      const safetyReplacements = safetyRulesRaw
        .split(/\r?\n/)
        .map((line) => line.trim())
        .filter(Boolean)
        .map((line) => {
          const m = line.split(/\s*(?:=>|->|：)\s*/);
          const from = (m[0] || "").trim();
          const to = (m.slice(1).join(" ") || "").trim();
          return from ? { from, to } : null;
        })
        .filter(Boolean);
      const patch = {
        daily_outfit: {
          trigger_mode: $("cfg-daily-trigger").value,
          schedule_time: $("cfg-daily-time").value || "07:30",
          avoid_repeat_days: Number($("cfg-daily-repeat").value || 3),
          auto_generate_when_empty: $("cfg-auto-gen-empty").checked,
        },
        safety_prompt: {
          enabled: $("cfg-safety-enabled") ? $("cfg-safety-enabled").checked : false,
          anchor_template: $("cfg-safety-anchor") ? $("cfg-safety-anchor").value.trim() : "",
          replacements: safetyReplacements,
        },
        card: {
          author_name: $("cfg-card-author") ? $("cfg-card-author").value.trim().slice(0, Number((ui.schema && ui.schema.max_author_len) || 20)) : "",
          show_author_badge: $("cfg-card-show-badge") ? $("cfg-card-show-badge").checked : true,
        },
        solis_sync: {
          sync_outfit_slot: $("cfg-solis-slot").checked,
          weather_aware: $("cfg-solis-weather").checked,
          scene_aware: sceneOn,
          location_gate: sceneOn,
          home_locations: Array.from(homeSet),
          changeable_locations: Array.from(changeSet),
        },
        runtime: {
          max_concurrency: Math.max(1, Math.min(8, Number($("cfg-max-concurrency").value || 2))),
          max_photos: Math.max(1, Math.min(10000, Number(($("cfg-max-photos") && $("cfg-max-photos").value) || 500))),
          archive_retention_days: Math.max(1, Math.min(365, Number(($("cfg-archive-days") && $("cfg-archive-days").value) || 14))),
          commands: {
            selfie: ($("cfg-cmd-selfie").value || "自拍").trim(),
            leg_photo: ($("cfg-cmd-leg").value || "看看腿").trim(),
            take_photo: ($("cfg-cmd-take").value || "看看你").trim(),
            group_photo: ($("cfg-cmd-group").value || "合影").trim(),
            browse_wardrobe: ($("cfg-cmd-browse").value || "查看衣橱").trim(),
            change_outfit: ($("cfg-cmd-wear").value || "形象刷新").trim(),
          },
        },
        portrait_cutout: {
          mode: ($("cfg-cutout-mode") && ["rembg", "remote", "native_transparent"].includes($("cfg-cutout-mode").value)) ? $("cfg-cutout-mode").value : "chroma",
          preserve_scene: $("cfg-cutout-preserve-scene") ? $("cfg-cutout-preserve-scene").checked : true,
          rembg_model: "birefnet-general-lite",
          rembg_proxy: ($("cfg-rembg-proxy") && $("cfg-rembg-proxy").value.trim()) || "",
          rembg_source: ($("cfg-rembg-source") && $("cfg-rembg-source").value) || "auto",
          remote_protocol: ($("cfg-cutout-remote-proto") && $("cfg-cutout-remote-proto").value) || "rembg_http",
          remote_url: ($("cfg-cutout-remote-url") && $("cfg-cutout-remote-url").value.trim()) || "",
          remote_api_key: ($("cfg-cutout-remote-key") && $("cfg-cutout-remote-key").value.trim()) || "__KEEP__",
          remote_model: ($("cfg-cutout-remote-model") && $("cfg-cutout-remote-model").value.trim()) || "",
          remote_proxy: ($("cfg-cutout-remote-proxy") && $("cfg-cutout-remote-proxy").value.trim()) || "",
          remote_timeout: Math.max(5, Math.min(180, Number(($("cfg-cutout-remote-timeout") && $("cfg-cutout-remote-timeout").value) || 45))),
        },
        image_denoise: {
          level: ($("cfg-denoise-level") && ["light", "medium", "strong"].includes($("cfg-denoise-level").value)) ? $("cfg-denoise-level").value : "off",
          apply_tryon: $("cfg-denoise-tryon") ? $("cfg-denoise-tryon").checked : true,
          apply_photos: $("cfg-denoise-photos") ? $("cfg-denoise-photos").checked : false,
        },
        standalone_reply: {
          enabled: $("cfg-standalone-reply-enabled") ? $("cfg-standalone-reply-enabled").checked : true,
          use_llm: $("cfg-standalone-reply-llm") ? $("cfg-standalone-reply-llm").checked : false,
          provider_id: ($("cfg-standalone-reply-provider") && $("cfg-standalone-reply-provider").value) || "",
        },
      };
      const res = await apiPost("settings/save", { settings: patch });
      if (res && res.ok) {
        ui.settings = res.settings;
        toast("衣橱偏好已保存。");
        closeModal();
        await refreshAllData();
      }
      return;
    }
    function collectPresetsFromDom() {
      const next = {};
      document.querySelectorAll(".preset-card-item[data-preset-card]").forEach((card) => {
        const m = card.getAttribute("data-preset-card");
        if (!m) return;
        const base = (ui.presetsDraft && ui.presetsDraft[m]) || {};
        const isBuiltin = BUILTIN_PRESET_KEYS.includes(m) || Boolean(base.builtin);
        const enEl = card.querySelector(`.preset-enabled[data-preset="${m}"]`);
        const lblEl = card.querySelector(`.preset-label[data-preset="${m}"]`);
        const aspectEl = card.querySelector(`.preset-aspect[data-preset="${m}"]`);
        const resEl = card.querySelector(`.preset-resolution[data-preset="${m}"]`);
        const qualityEl = card.querySelector(`.preset-quality[data-preset="${m}"]`);
        const promptEl = card.querySelector(`.preset-prompt[data-preset="${m}"]`);
        const descEl = card.querySelector(`.preset-action-desc[data-preset="${m}"]`);
        next[m] = {
          label: lblEl ? (lblEl.value.trim() || base.label || m) : (base.label || (ui.schema.photo_modes[m] || {}).label || m),
          builtin: isBuiltin,
          enabled: enEl ? enEl.checked : true,
          aspect_ratio: aspectEl ? aspectEl.value : (base.aspect_ratio || "3:4"),
          resolution: resEl ? resEl.value : (base.resolution || ""),
          quality: qualityEl ? qualityEl.value : (base.quality || ""),
          system_prompt: promptEl ? promptEl.value.trim() : "",
          action_description: descEl ? descEl.value.trim() : (base.action_description || ""),
        };
      });
      return next;
    }

    if (t.id === "btn-add-custom-preset") {
      ui.presetsDraft = collectPresetsFromDom();
      const label = ($("new-preset-label") ? $("new-preset-label").value : "").trim();
      const sysPrompt = ($("new-preset-prompt") ? $("new-preset-prompt").value : "").trim();
      if (!label) {
        toast("请先填写新摄影动作的名称。", true);
        return;
      }
      if (!sysPrompt) {
        toast("请填写生图系统提示词。", true);
        return;
      }
      const rawKey = ($("new-preset-key") ? $("new-preset-key").value : "").trim().toLowerCase().replace(/[^a-z0-9_]+/g, "_").replace(/^_+|_+$/g, "");
      const key = rawKey && !ui.presetsDraft[rawKey] ? rawKey : `custom_${Date.now().toString(36).slice(-5)}`;
      ui.presetsDraft[key] = {
        label,
        builtin: false,
        enabled: true,
        aspect_ratio: $("new-preset-aspect") ? $("new-preset-aspect").value : "3:4",
        resolution: $("new-preset-resolution") ? $("new-preset-resolution").value : "",
        quality: $("new-preset-quality") ? $("new-preset-quality").value : "",
        system_prompt: sysPrompt,
        action_description: ($("new-preset-desc") ? $("new-preset-desc").value : "").trim(),
      };
      openPresetsModal(true);
      toast(`已加入自定义动作「${label}」，请点击「保存预设模板」生效。`);
      return;
    }

    const delPresetBtn = t.closest("[data-del-preset]");
    if (delPresetBtn) {
      const m = delPresetBtn.getAttribute("data-del-preset");
      if (!m || BUILTIN_PRESET_KEYS.includes(m)) {
        toast("系统内置摄影模式不可删除，可使用「启用」开关关闭。", true);
        return;
      }
      ui.presetsDraft = collectPresetsFromDom();
      delete ui.presetsDraft[m];
      openPresetsModal(true);
      return;
    }

    if (t.id === "btn-save-presets") {
      const photo_presets = collectPresetsFromDom();
      ui.presetsDraft = photo_presets;
      const res = await apiPost("settings/save", {
        settings: {
          photo_presets,
          extraction_prompt: $("cfg-extract-prompt").value.trim(),
        },
      });
      if (res && res.ok) {
        ui.settings = res.settings;
        if (res.photo_modes) ui.schema.photo_modes = res.photo_modes;
        toast("摄影与提取预设模板已保存，并已同步至扩展动作。");
        closeModal();
        renderSettingsView();
      }
      return;
    }
    if (t.id === "btn-upload-test-target") {
      pickImageFile(async (fname, dataUrl) => {
        const up = await apiPost("media/upload", { category: "original", data: dataUrl });
        if (up && up.ok) {
          tempTestTargetMediaId = up.media_id;
          $("test-target-hint").textContent = `已附加目标参考图：${fname}`;
        }
      });
      return;
    }
    if (t.id === "btn-run-test-shoot") {
      t.disabled = true;
      toast("正在执行试拍，请稍候…");
      kickTaskPoll();
      const res = await apiPost("photos/test-shoot", {
        mode: $("test-shoot-mode").value,
        intent: $("test-shoot-intent").value.trim(),
        target_media_id: tempTestTargetMediaId,
      });
      t.disabled = false;
      await pollTaskStatus(true);
      if (res && res.ok) {
        $("test-shoot-preview").innerHTML = `<img src="${res.data_url}" style="max-height:380px;border-radius:var(--radius-md);border:1px solid var(--hairline);" alt="试拍成片" />`;
        toast("试拍成片已生成并归档至影像志。");
        await refreshAllData();
      } else {
        toast((res && res.error) || "试拍生成失败。", true);
      }
      return;
    }
    if (t.id === "btn-update-password") {
      const res = await apiPost("auth/password", {
        old_password: $("sec-old-pw").value,
        new_password: $("sec-new-pw").value,
      });
      if (res && res.ok) {
        toast(res.password_required ? "独立访问密码已更新。" : "独立访问密码已解除，现复用 AstrBot 管理端鉴权。");
        $("sec-old-pw").value = "";
        $("sec-new-pw").value = "";
      } else {
        toast((res && res.error) || "密码更新未成功。", true);
      }
      return;
    }
    if (t.id === "btn-cleanup-media") {
      if (!window.confirm("将永久删除衣橱媒体目录中未被数据库引用的图片，并清空全部缩略图缓存。已保存的立绘及关联原图会保留，缩略图会按需重建。请等上传和生图任务结束后再操作。继续清理吗？")) return;
      const res = await apiPost("media/cleanup", {});
      if (res && res.ok) {
        toast(`媒体维护完成：已清理孤儿文件 ${res.removed} 项，保留有效资产 ${res.kept} 项。`);
      }
      return;
    }

    // ---- Custom Garment Slots Modal ----
    if (t.id === "btn-open-slots-modal") {
      openSlotsModal(false);
      return;
    }
    const slotUpBtn = t.closest("[data-slot-up]");
    if (slotUpBtn) {
      syncSlotDraftFromDom();
      const idx = Number(slotUpBtn.getAttribute("data-slot-up"));
      if (idx > 0 && ui.slotConfigDraft && idx < ui.slotConfigDraft.length) {
        [ui.slotConfigDraft[idx - 1], ui.slotConfigDraft[idx]] = [ui.slotConfigDraft[idx], ui.slotConfigDraft[idx - 1]];
        openSlotsModal(true);
      }
      return;
    }
    const slotDownBtn = t.closest("[data-slot-down]");
    if (slotDownBtn) {
      syncSlotDraftFromDom();
      const idx = Number(slotDownBtn.getAttribute("data-slot-down"));
      if (ui.slotConfigDraft && idx >= 0 && idx < ui.slotConfigDraft.length - 1) {
        [ui.slotConfigDraft[idx], ui.slotConfigDraft[idx + 1]] = [ui.slotConfigDraft[idx + 1], ui.slotConfigDraft[idx]];
        openSlotsModal(true);
      }
      return;
    }
    const slotDelBtn = t.closest("[data-slot-del]");
    if (slotDelBtn) {
      syncSlotDraftFromDom();
      const idx = Number(slotDelBtn.getAttribute("data-slot-del"));
      if (ui.slotConfigDraft && ui.slotConfigDraft.length > 2) {
        ui.slotConfigDraft.splice(idx, 1);
        openSlotsModal(true);
      }
      return;
    }
    if (t.id === "btn-slots-add") {
      syncSlotDraftFromDom();
      const keyRaw = ($("slot-new-key") ? $("slot-new-key").value : "").trim().toLowerCase();
      if (!/^[a-z][a-z0-9_]{1,23}$/.test(keyRaw)) {
        toast("部位英文标识须以小写字母开头，仅含小写字母、数字或下划线（2～24 位）。", true);
        return;
      }
      if ((ui.slotConfigDraft || []).some((s) => s.key === keyRaw)) {
        toast(`部位标识「${keyRaw}」已存在，请使用其他标识。`, true);
        return;
      }
      const zhRaw = ($("slot-new-zh") ? $("slot-new-zh").value : "").trim() || keyRaw;
      const badgeRaw = (($("slot-new-badge") ? $("slot-new-badge").value : "").trim() || keyRaw).toUpperCase();
      const roleRaw = ($("slot-new-role") ? $("slot-new-role").value : "optional") || "optional";
      const exclRaw = ($("slot-new-excl") ? $("slot-new-excl").value : "")
        .split(/[,，\s]+/)
        .map((x) => x.trim().toLowerCase())
        .filter((x) => x && x !== keyRaw);
      ui.slotConfigDraft = ui.slotConfigDraft || [];
      ui.slotConfigDraft.push({
        key: keyRaw,
        label_zh: zhRaw,
        badge_en: badgeRaw,
        role: roleRaw,
        exclusive_with: exclRaw,
      });
      openSlotsModal(true);
      return;
    }
    if (t.id === "btn-slots-save") {
      syncSlotDraftFromDom();
      const res = await apiPost("settings/save", {
        settings: { custom_slots: ui.slotConfigDraft || [] },
      });
      if (res && res.ok) {
        ui.settings = res.settings || ui.settings;
        if (Array.isArray(res.slots) && res.slots.length) {
          ui.schema.slots = res.slots;
        }
        toast("服装部位架构已保存并生效。");
        closeModal();
        await refreshAllData();
      } else {
        toast((res && res.error) || "部位保存失败。", true);
      }
      return;
    }
    if (t.id === "btn-slots-reset") {
      const res = await apiPost("settings/save", {
        settings: { custom_slots: [] },
      });
      if (res && res.ok) {
        ui.settings = res.settings || ui.settings;
        if (Array.isArray(res.slots) && res.slots.length) {
          ui.schema.slots = res.slots;
        }
        ui.slotConfigDraft = null;
        toast("已恢复系统默认服装部位配置。");
        openSlotsModal(false);
        await refreshAllData();
      } else {
        toast((res && res.error) || "重置部位配置失败。", true);
      }
    }
  });

  // Drag & Drop handlers for Interactive Collage Board
  document.body.addEventListener("dragstart", (e) => {
    const gCard = e.target.closest && e.target.closest("[data-drag-garment-id]");
    if (gCard) {
      dragPayload = {
        kind: "garment",
        id: gCard.getAttribute("data-drag-garment-id"),
        slot: gCard.getAttribute("data-drag-garment-slot"),
      };
      gCard.classList.add("is-dragging");
      if (e.dataTransfer) {
        e.dataTransfer.effectAllowed = "copyMove";
        e.dataTransfer.setData("text/plain", JSON.stringify(dragPayload));
      }
      return;
    }
    const bTile = e.target.closest && e.target.closest("[data-drag-board-slot]");
    if (bTile) {
      dragPayload = {
        kind: "board",
        slot: bTile.getAttribute("data-drag-board-slot"),
      };
      bTile.classList.add("is-dragging");
      if (e.dataTransfer) {
        e.dataTransfer.effectAllowed = "move";
        e.dataTransfer.setData("text/plain", JSON.stringify(dragPayload));
      }
      return;
    }
    const provCard = e.target.closest && e.target.closest(".prov-pool-card[data-prov-idx]");
    if (provCard) {
      const tag = e.target && e.target.tagName ? e.target.tagName.toUpperCase() : "";
      if (["INPUT", "SELECT", "TEXTAREA", "BUTTON"].includes(tag)) {
        e.preventDefault();
        return;
      }
      dragPayload = {
        kind: "provider",
        fromIdx: Number(provCard.getAttribute("data-prov-idx")),
      };
      provCard.classList.add("is-dragging");
      if (e.dataTransfer) {
        e.dataTransfer.effectAllowed = "move";
        e.dataTransfer.setData("text/plain", JSON.stringify(dragPayload));
      }
    }
  });

  document.body.addEventListener("dragover", (e) => {
    const provTarget = e.target.closest && e.target.closest(".prov-pool-card[data-prov-idx]");
    if (provTarget && dragPayload && dragPayload.kind === "provider") {
      e.preventDefault();
      if (e.dataTransfer) e.dataTransfer.dropEffect = "move";
      if (!provTarget.classList.contains("drag-over")) {
        document.querySelectorAll(".prov-pool-card.drag-over").forEach((el) => el.classList.remove("drag-over"));
        provTarget.classList.add("drag-over");
      }
      return;
    }
    const tile = e.target.closest && e.target.closest("[data-board-slot], [data-board-drop-append]");
    const wrap = e.target.closest && e.target.closest(".drag-board-wrap");
    if (!tile && !wrap) return;
    e.preventDefault();
    if (e.dataTransfer) e.dataTransfer.dropEffect = dragPayload && dragPayload.kind === "board" ? "move" : "copy";
    if (tile) {
      if (!tile.classList.contains("drag-over")) {
        document.querySelectorAll(".board-tile.drag-over").forEach((el) => el.classList.remove("drag-over"));
        tile.classList.add("drag-over");
      }
    } else if (wrap) {
      wrap.classList.add("drag-over-empty");
    }
  });

  document.body.addEventListener("dragleave", (e) => {
    const provTarget = e.target.closest && e.target.closest(".prov-pool-card[data-prov-idx]");
    if (provTarget && !provTarget.contains(e.relatedTarget)) {
      provTarget.classList.remove("drag-over");
    }
    const tile = e.target.closest && e.target.closest("[data-board-slot], [data-board-drop-append]");
    if (tile && !tile.contains(e.relatedTarget)) {
      tile.classList.remove("drag-over");
    }
    const wrap = e.target.closest && e.target.closest(".drag-board-wrap");
    if (wrap && !wrap.contains(e.relatedTarget)) {
      wrap.classList.remove("drag-over-empty");
    }
  });

  document.body.addEventListener("drop", async (e) => {
    const provTarget = e.target.closest && e.target.closest(".prov-pool-card[data-prov-idx]");
    if (provTarget && dragPayload && dragPayload.kind === "provider") {
      e.preventDefault();
      document.querySelectorAll(".prov-pool-card.drag-over, .prov-pool-card.is-dragging").forEach((el) => {
        el.classList.remove("drag-over", "is-dragging");
      });
      const fromIdx = Number(dragPayload.fromIdx);
      const toIdx = Number(provTarget.getAttribute("data-prov-idx"));
      dragPayload = null;
      if (!Number.isNaN(fromIdx) && !Number.isNaN(toIdx) && fromIdx !== toIdx) {
        syncPhotoPoolDraftFromDom();
        if (ui.photoPoolDraft && ui.photoPoolDraft[fromIdx] && ui.photoPoolDraft[toIdx]) {
          const [moved] = ui.photoPoolDraft.splice(fromIdx, 1);
          ui.photoPoolDraft.splice(toIdx, 0, moved);
          openProvidersModal(true);
        }
      }
      return;
    }
    const tile = e.target.closest && e.target.closest("[data-board-slot], [data-board-drop-append]");
    const wrap = e.target.closest && e.target.closest(".drag-board-wrap");
    if (!tile && !wrap) return;
    e.preventDefault();
    clearBoardDragStyles();

    let payload = dragPayload;
    if (!payload && e.dataTransfer) {
      try {
        payload = JSON.parse(e.dataTransfer.getData("text/plain") || "null");
      } catch (_err) {
        payload = null;
      }
    }
    dragPayload = null;
    if (!payload) return;

    const targetSlot = tile && tile.hasAttribute("data-board-slot") ? tile.getAttribute("data-board-slot") : "";
    syncComposerFormToState();
    if (payload.kind === "garment" && payload.id && payload.slot) {
      assignComposerSlot(payload.slot, payload.id, targetSlot);
      await syncComposerPreviewCollage(false);
    } else if (payload.kind === "board" && payload.slot) {
      reorderComposerSlot(payload.slot, targetSlot);
      await syncComposerPreviewCollage(false);
    }
  });

  document.body.addEventListener("dragend", () => {
    dragPayload = null;
    clearBoardDragStyles();
    document.querySelectorAll(".prov-pool-card.drag-over, .prov-pool-card.is-dragging").forEach((el) => {
      el.classList.remove("drag-over", "is-dragging");
    });
  });

  // Full-page 3D pointer parallax & slight side-turn tilt on Lookbook portrait stage
  let portraitTiltRaf = 0;
  let lastTiltEvent = null;
  window.addEventListener("pointermove", (e) => {
    if (ui.tab !== "lookbook") return;
    const backdrop = $("modal-backdrop");
    if (backdrop && !backdrop.classList.contains("hidden")) return;
    const vp = document.querySelector(".hero-card-viewport.mode-portrait");
    if (!vp) return;
    lastTiltEvent = e;
    if (portraitTiltRaf) return;
    portraitTiltRaf = window.requestAnimationFrame(() => {
      portraitTiltRaf = 0;
      const ev = lastTiltEvent;
      const activeVp = document.querySelector(".hero-card-viewport.mode-portrait");
      if (!ev || !activeVp || ui.tab !== "lookbook") return;
      const vw = window.innerWidth || 1;
      const vh = window.innerHeight || 1;
      const nx = Math.max(-1, Math.min(1, (ev.clientX / vw - 0.5) * 2));
      const ny = Math.max(-1, Math.min(1, (ev.clientY / vh - 0.5) * 2));
      activeVp.classList.add("is-tilting");
      activeVp.style.setProperty("--tilt-x", `${(nx * 6.5).toFixed(2)}deg`);
      activeVp.style.setProperty("--tilt-y", `${(-ny * 3.0).toFixed(2)}deg`);
      activeVp.style.setProperty("--shift-x", `${(nx * 12).toFixed(2)}px`);
      activeVp.style.setProperty("--shift-y", `${(ny * 6).toFixed(2)}px`);
      activeVp.style.setProperty("--ghost-x", `${(-nx * 28).toFixed(2)}px`);
      activeVp.style.setProperty("--ghost-y", `${(-ny * 14).toFixed(2)}px`);
      activeVp.style.setProperty("--text-x", `${(-nx * 18).toFixed(2)}px`);
      activeVp.style.setProperty("--text-y", `${(-ny * 8).toFixed(2)}px`);
    });
  });

  document.documentElement.addEventListener("pointerleave", () => {
    resetPortraitTilt(document.querySelector(".hero-card-viewport.mode-portrait"));
  });

  window.addEventListener("blur", () => {
    resetPortraitTilt(document.querySelector(".hero-card-viewport.mode-portrait"));
  });

  // Card Studio 1:1 WYSIWYG 60fps direct-on-card drag-to-pan & wheel-to-zoom (zero network redraws)
  let cardDragState = null;
  document.body.addEventListener("pointerdown", (e) => {
    const box = e.target.closest && e.target.closest("#card-live-stage");
    if (!box) return;
    e.preventDefault();
    box.classList.add("is-dragging");
    cardDragState = {
      box,
      startX: e.clientX,
      startY: e.clientY,
      baseX: Number((ui.cardDraft && ui.cardDraft.cropX) || 0),
      baseY: Number((ui.cardDraft && ui.cardDraft.cropY) || 0),
    };
  });
  window.addEventListener("pointermove", (e) => {
    if (!cardDragState) return;
    const rect = cardDragState.box.getBoundingClientRect();
    const dx = e.clientX - cardDragState.startX;
    const dy = e.clientY - cardDragState.startY;
    const normX = Math.max(-1, Math.min(1, cardDragState.baseX + dx / Math.max(80, rect.width * 0.45)));
    const normY = Math.max(-1, Math.min(1, cardDragState.baseY + dy / Math.max(80, rect.height * 0.45)));
    ui.cardDraft.cropX = Number(normX.toFixed(3));
    ui.cardDraft.cropY = Number(normY.toFixed(3));
    applyLiveCardHeroTransform();
  });
  window.addEventListener("pointerup", () => {
    if (!cardDragState) return;
    cardDragState.box.classList.remove("is-dragging");
    cardDragState = null;
  });
  document.body.addEventListener(
    "wheel",
    (e) => {
      const box = e.target.closest && e.target.closest("#card-live-stage");
      if (!box) return;
      e.preventDefault();
      const cur = Number((ui.cardDraft && ui.cardDraft.cropZoom) || 1.0);
      const next = Math.max(0.75, Math.min(2.8, Number((cur + (e.deltaY < 0 ? 0.08 : -0.08)).toFixed(2))));
      ui.cardDraft.cropZoom = next;
      applyLiveCardHeroTransform();
    },
    { passive: false }
  );

  // Input & Change delegated listeners
  document.body.addEventListener("input", (e) => {
    const t = e.target;
    if (
      t.id === "card-title-input" ||
      t.id === "card-subtitle-input" ||
      t.id === "card-author-input" ||
      t.id === "card-model-input"
    ) {
      triggerCardStudioLive(220);
      return;
    }
    if (t.id === "card-crop-zoom") {
      const pct = Number(t.value || 100);
      ui.cardDraft.cropZoom = Math.max(0.75, Math.min(2.8, pct / 100));
      applyLiveCardHeroTransform();
      return;
    }
    if (t.id === "card-feather") {
      const fpx = Math.max(0, Math.min(40, Math.round(Number(t.value || 0))));
      ui.cardDraft.feather = fpx;
      if ($("card-feather-val")) $("card-feather-val").textContent = `${fpx}px`;
      triggerCardStudioLive(120);
      return;
    }
    if (t.id === "pm-accent-picker" && $("pm-accent-hex")) {
      $("pm-accent-hex").value = String(t.value || "#9A7B56").toUpperCase();
    }
    if (t.id === "pm-accent-hex" && $("pm-accent-picker") && /^#[0-9A-Fa-f]{6}$/.test(t.value.trim())) {
      $("pm-accent-picker").value = t.value.trim();
    }
    if (t.id === "ag-compare-slider") {
      const box = $("ag-compare-box");
      if (box) box.style.setProperty("--split", `${t.value}%`);
    }
    if (t.id === "wf-q") {
      ui.wardrobeFilter.q = t.value;
      ui.wardrobePage = 1;
      renderWardrobeView();
      const inp = $("wf-q");
      if (inp) {
        inp.focus();
        inp.setSelectionRange(inp.value.length, inp.value.length);
      }
    }
  });

  document.body.addEventListener("change", async (e) => {
    const t = e.target;
    if (t.id === "wf-slot") {
      ui.wardrobeFilter.slot = t.value;
      ui.wardrobePage = 1;
      renderWardrobeView();
    } else if (t.id === "wf-scene") {
      ui.wardrobeFilter.scene_type = t.value;
      ui.wardrobePage = 1;
      renderWardrobeView();
    } else if (t.id === "wf-season") {
      ui.wardrobeFilter.season = t.value;
      ui.wardrobePage = 1;
      renderWardrobeView();
    } else if (t.id === "jf-mode") {
      ui.journalFilter.mode = t.value;
      ui.journalPage = 1;
      await fetchJournalPage(1);
      renderJournalView();
    } else if (t.id === "card-show-author" || t.id === "card-show-model") {
      triggerCardStudioLive(40);
    } else if (t.id === "wf-show-author-badge") {
      const checked = Boolean(t.checked);
      ui.settings = ui.settings || {};
      ui.settings.card = { ...(ui.settings.card || {}), show_author_badge: checked };
      renderWardrobeView();
      await apiPost("settings/save", { settings: { card: { show_author_badge: checked } } });
    } else if (t.id === "jf-outfit") {
      ui.journalFilter.outfit_id = t.value;
      ui.journalPage = 1;
      await fetchJournalPage(1);
      renderJournalView();
    } else if (t.id === "cfg-cutout-mode") {
      if ($("cfg-cutout-native-box")) $("cfg-cutout-native-box").classList.toggle("hidden", t.value !== "native_transparent");
      if ($("cfg-cutout-preserve-wrap")) $("cfg-cutout-preserve-wrap").classList.toggle("hidden", t.value !== "rembg" && t.value !== "remote");
      if ($("cfg-cutout-rembg-box")) $("cfg-cutout-rembg-box").classList.toggle("hidden", t.value !== "rembg");
      if ($("cfg-cutout-remote-box")) $("cfg-cutout-remote-box").classList.toggle("hidden", t.value !== "remote");
      const badge = $("cfg-cutout-badge");
      if (badge) {
        const selModel = "birefnet-general-lite";
        const rMap = (ui.schema && ui.schema.rembg_statuses) || {};
        const rSt = rMap[selModel] || (ui.schema && ui.schema.rembg_status) || {};
        badge.textContent =
          t.value === "native_transparent"
            ? "原生透明"
            : t.value === "remote"
              ? "远程服务"
              : t.value === "rembg"
                ? (rSt.model_ready ? "本机 AI 就绪" : "待下载权重")
                : "智能幕布";
        badge.className = `status-pill ${t.value !== "chroma" ? "status-linked" : "status-muted"}`;
      }
    } else if (t.id === "cfg-denoise-level") {
      if ($("cfg-denoise-time")) $("cfg-denoise-time").textContent = denoiseHint(t.value);
      if ($("cfg-denoise-scope-wrap")) $("cfg-denoise-scope-wrap").classList.toggle("hidden", t.value === "off");
    } else if (t.id === "cfg-standalone-reply-enabled") {
      if ($("cfg-standalone-llm-wrap")) $("cfg-standalone-llm-wrap").classList.toggle("hidden", !t.checked);
    } else if (t.id === "cfg-standalone-reply-llm") {
      if ($("cfg-standalone-prov-wrap")) $("cfg-standalone-prov-wrap").classList.toggle("hidden", !t.checked);
    } else if (t.id === "prov-extract-reuse") {
      const block = $("prov-extract-custom");
      if (block) block.classList.toggle("hidden", t.checked);
    } else if (t.id === "prov-vision-source") {
      const isAstr = t.value === "astrbot";
      if ($("prov-vision-astrbot-box")) $("prov-vision-astrbot-box").classList.toggle("hidden", !isAstr);
      if ($("prov-vision-custom-box")) $("prov-vision-custom-box").classList.toggle("hidden", isAstr);
    } else if (t.classList && t.classList.contains("prov-item-model-select")) {
      const card = t.closest(".prov-pool-card");
      const inp = card && card.querySelector(".prov-item-model");
      if (t.value && inp) inp.value = t.value;
    } else if (t.classList && t.classList.contains("prov-item-enabled")) {
      const card = t.closest(".prov-pool-card");
      if (card) card.classList.toggle("is-disabled-card", !t.checked);
    } else if (t.id === "prof-art-style") {
      const nextStyle = t.value === "realistic" ? "realistic" : "anime";
      const fallbackDefaults = {
        anime: {
          style_prompt: "日系二次元插画质感，干净通透的线条与赛璐璐光影，柔和发丝光泽",
          negative_prompt: "三次元写实照片，真人皮肤纹理，3D渲染，多余肢体，畸变手指，水印，画面文字，低清晰度",
        },
        realistic: {
          style_prompt: "日系清透生活摄影质感，自然光线，真实细腻肌肤纹理，柔和阴影",
          negative_prompt: "二次元动漫，插画线稿，塑料磨皮，多余肢体，畸变手指，水印，画面文字，低清晰度",
        },
      };
      const defs = ((ui.schema && ui.schema.profile_art_style_defaults) || {})[nextStyle] || fallbackDefaults[nextStyle];
      if (ui.profile) ui.profile.art_style = nextStyle;
      if ($("prof-style") && defs.style_prompt) $("prof-style").value = defs.style_prompt;
      if ($("prof-negative") && defs.negative_prompt) $("prof-negative").value = defs.negative_prompt;
      toast("已切换为对应画风的默认画风质感词与负面约束词。");
    } else if (t.id === "prof-scope-select") {
      const targetScope = t.value || "default";
      const res = await apiPost("profile/switch", { scope_key: targetScope });
      if (res && res.ok) {
        ui.profile = res.profile;
        ui.profiles = res.profiles || ui.profiles;
        ui.activeProfileScope = res.active_profile_scope || targetScope;
        toast(`已切换启用形象档案：「${res.profile.name}」。`);
        openProfileModal();
        renderSettingsView();
      } else {
        toast((res && res.error) || "切换档案未成功。", true);
      }
    } else if (t.id === "lb-ref-mode") {
      const oid = t.getAttribute("data-outfit-id");
      const res = await apiPost("outfits/ref-mode", { id: oid, ref_mode: t.value });
      if (res && res.ok) {
        toast(`已切换参考图策略为「${refModeLabel(t.value)}」。`);
        await refreshAllData();
      } else {
        toast((res && res.error) || "策略切换失败。", true);
      }
    }
  });
}

async function boot() {
  const bridge = getBridge();
  if (!bridge || typeof bridge.apiGet !== "function") {
    $("auth-gate").classList.remove("hidden");
    $("auth-error").classList.remove("hidden");
    $("auth-error").textContent = "未检测到 AstrBot 插件页面通信桥接环境，请在 AstrBot 管理端插件详情页打开本工作台。";
    return;
  }
  try {
    await Promise.race([
      bridge.ready(),
      new Promise((resolve) => window.setTimeout(resolve, 4500)),
    ]);
  } catch (_err) {
    /* 允许继续初始化 */
  }

  bindGlobalEvents();
  initTaskDockDrag();

  const status = await apiGet("auth/status");
  if (status && status.password_required) {
    ui.passwordRequired = true;
    $("auth-gate").classList.remove("hidden");
    $("auth-submit-btn").onclick = async () => {
      const pw = $("auth-password-input").value;
      const res = await apiPost("auth/login", { password: pw });
      if (res && res.ok && res.token) {
        ui.token = res.token;
        $("auth-gate").classList.add("hidden");
        $("app-shell").classList.remove("hidden");
        await refreshAllData();
        startTaskPolling();
        if (typeof maybeStartInitialTour === "function") {
          window.setTimeout(() => maybeStartInitialTour(), 450);
        }
      } else {
        $("auth-error").classList.remove("hidden");
        $("auth-error").textContent = (res && res.error) || "访问密码校验未通过。";
      }
    };
    return;
  }

  $("app-shell").classList.remove("hidden");
  await refreshAllData();
  startTaskPolling();
  if (typeof maybeStartInitialTour === "function") {
    window.setTimeout(() => maybeStartInitialTour(), 450);
  }
}

window.addEventListener("DOMContentLoaded", boot);
