/**
 * SOLIS Atelier Lookbook — Bridge API, Reactive State & Media Cache
 */

function getBridge() {
  return window.AstrBotPluginPage;
}

const ui = {
  tab: "lookbook",
  lookbookViewMode: "poster", // poster | showcase | grid
  lookbookIndex: 0,
  lookbookDirection: "next", // next | prev
  lookbookStageMedia: "auto", // auto | portrait | tryon | collage
  lookbookFocusZone: "", // "" | face | attire | lower
  lookbookPortraitDrawerOpen: false,
  token: "",
  passwordRequired: false,
  solis: { linked: false, location_text: "", is_home: false, location_changeable: true, weather_text: "", nodes: [] },
  schema: {
    slots: [],
    scene_types: [],
    seasons: [],
    climate_bands: [
      { key: "all", label: "四季皆宜", temp_min: -10, temp_max: 40 },
      { key: "freezing", label: "严寒", temp_min: -15, temp_max: 5 },
      { key: "cold", label: "寒冷", temp_min: 0, temp_max: 12 },
      { key: "cool", label: "清凉", temp_min: 10, temp_max: 20 },
      { key: "mild", label: "温暖", temp_min: 16, temp_max: 26 },
      { key: "hot", label: "炎热", temp_min: 24, temp_max: 40 },
    ],
    ref_modes: [],
    photo_modes: {},
    color_families: [],
    profile_art_styles: [
      { key: "anime", label: "二次元 / 日系插画风" },
      { key: "realistic", label: "三次元 / 真人写实摄影风" },
    ],
    profile_genders: [
      { key: "female", label: "成年女性" },
      { key: "male", label: "成年男性" },
    ],
    poster_styles: [
      { key: "editorial_bold", label: "现代锋锐" },
      { key: "romantic_serif", label: "梦幻戏剧" },
      { key: "oriental_ink", label: "东方诗意" },
    ],
  },
  profile: {
    scope_key: "default",
    name: "默认形象档案",
    art_style: "anime",
    gender: "female",
    appearance_text: "",
    style_prompt: "",
    negative_prompt: "",
    ref_media_ids: [],
    primary_ref_media_id: "",
  },
  profiles: [],
  activeProfileScope: "default",
  settings: {},
  astrbotProviders: [],
  fetchedPhotoModels: [
    "gemini-2.5-flash-image",
    "gemini-2.5-flash-image-preview",
    "gemini-3-pro-image-preview",
    "gpt-image-1",
    "grok-2-image",
    "doubao-seedream-3-0-t2i",
  ],
  garments: [],
  outfits: [],
  photos: [],
  activeOutfit: null,
  stats: { garments: 0, outfits: 0, photos: 0 },

  // Atelier composer state
  composer: {
    id: "",
    name: "",
    description: "",
    scene_type: "universal",
    seasons: ["spring", "autumn"],
    temp_min: 10,
    temp_max: 26,
    ref_mode: "both",
    favorite: false,
    in_daily_pool: true,
    slots: {},
    slotOrder: [],
    activeDrawerSlot: "top",
    drawerColorFilter: "",
    stageView: "board", // board | collage | tryon
    collageMediaId: "",
    collageDataUrl: "",
    tryonMediaId: "",
    valid: false,
    validityText: "请选择连衣裙，或同时选择上衣与下装以构成完整穿搭。",
  },

  // Filters & Pagination
  wardrobeFilter: { slot: "", scene_type: "", season: "", color_family: "", q: "" },
  wardrobePage: 1,
  wardrobePageSize: 24,
  lookbookGridPage: 1,
  lookbookGridPageSize: 18,
  wardrobeBatch: { active: false, selectedIds: [] },
  journalFilter: { mode: "", outfit_id: "" },
  journalTab: "active", // active | archived | trash
  journalPage: 1,
  journalPageSize: 24,
  journalTotal: 0,
  journalPhotos: [],
  photoCounts: { active: 0, archived: 0, trash: 0 },

  // Modal editable drafts
  photoPoolDraft: null,
  turnaroundDraft: {
    refs: [], // [{ name, dataUrl, mime }]
    prompt: "",
    resultMediaId: "",
    replaceTarget: "",
    setAsPrimary: true,
    stage: "edit", // edit | result
    sourceMediaIds: [], // selected media_ids from historical asset pool
    assetPickerOpen: false,
    assetCategory: "all",
    assetItems: [],
  },
  cardDraft: {
    kind: "garment", // garment | outfit
    targetId: "",
    title: "",
    subtitle: "",
    style: "style_1",
    visualMode: "tryon", // tryon | collage
    bgUrl: "",
    heroUrl: "",
    fgUrl: "",
    metrics: { base_w_pct: 90, base_h_pct: 90, y_bias_pct: -5 },
    showAuthor: true,
    authorName: "",
    showModel: true,
    modelName: "",
    cropZoom: 1.0,
    cropX: 0.0,
    cropY: 0.0,
    feather: 0,
    layersSeq: 0,
  },
  cardImportDraft: {
    dataUrl: "",
    preview: null,
  },

  // Lightbox & Lookbook Photo Deck
  lookbookFullIntroPlayed: false,
  forceFullLookbookIntro: false,
  lightboxItems: [],
  lightboxIndex: 0,
  photoDeck: { open: false, outfitId: "", outfitName: "", items: [], index: 0 },

  // Global background / generation task dock
  tasks: {
    items: [],
    running: 0,
    expanded: false,
  },

  // Client image data URL cache
  mediaCache: new Map(),
  pendingMedia: new Map(),
};

function $(id) {
  return document.getElementById(id);
}

function el(tag, className, html) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (html !== undefined) node.innerHTML = html;
  return node;
}

function escapeHtml(raw) {
  return String(raw || "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function toast(message, isError = false) {
  const stack = $("toast-stack");
  if (!stack) return;
  const item = el("div", isError ? "toast error" : "toast");
  item.textContent = String(message || "");
  stack.appendChild(item);
  window.setTimeout(() => {
    item.style.opacity = "0";
    item.style.transform = "translateY(8px)";
    item.style.transition = "all 0.25s ease";
    window.setTimeout(() => item.remove(), 260);
  }, 3400);
}

async function apiGet(path, query = {}) {
  const q = { ...query };
  if (ui.token) q.token = ui.token;
  return await getBridge().apiGet(path, q);
}

async function apiPost(path, body = {}) {
  const payload = { ...body };
  if (ui.token) payload.token = ui.token;
  return await getBridge().apiPost(path, payload);
}

const _mediaQueue = [];
let _mediaActiveCount = 0;
const _MEDIA_MAX_CONCURRENCY = 4;

function _enqueueMediaFetch(fn) {
  return new Promise((resolve, reject) => {
    _mediaQueue.push({ fn, resolve, reject });
    _pumpMediaQueue();
  });
}

function _pumpMediaQueue() {
  while (_mediaActiveCount < _MEDIA_MAX_CONCURRENCY && _mediaQueue.length > 0) {
    const job = _mediaQueue.shift();
    _mediaActiveCount += 1;
    Promise.resolve()
      .then(() => job.fn())
      .then(job.resolve, job.reject)
      .finally(() => {
        _mediaActiveCount = Math.max(0, _mediaActiveCount - 1);
        _pumpMediaQueue();
      });
  }
}

function _findReusableCachedMedia(mediaId, thumb = 0) {
  const exactKey = `${mediaId}|${thumb}`;
  if (ui.mediaCache.has(exactKey)) return ui.mediaCache.get(exactKey);
  if (thumb > 0) {
    // Reuse original or any larger cached thumbnail for the same mediaId to avoid redundant network calls
    const origKey = `${mediaId}|0`;
    if (ui.mediaCache.has(origKey)) return ui.mediaCache.get(origKey);
    const prefix = `${mediaId}|`;
    for (const [k, v] of ui.mediaCache.entries()) {
      if (k.startsWith(prefix)) {
        const px = Number(k.slice(prefix.length) || 0);
        if (px === 0 || px >= thumb) return v;
      }
    }
  }
  return "";
}

async function loadMediaDataUrl(mediaId, thumb = 0) {
  if (!mediaId) return "";
  const wantThumb = Math.max(0, Number(thumb || 0));
  const reusable = _findReusableCachedMedia(mediaId, wantThumb);
  if (reusable) return reusable;
  const key = `${mediaId}|${wantThumb}`;
  if (ui.pendingMedia.has(key)) return await ui.pendingMedia.get(key);

  const fetchWithRetry = async () => {
    const delays = [0, 450, 1200];
    for (let attempt = 0; attempt < delays.length; attempt += 1) {
      if (delays[attempt] > 0) {
        await new Promise((r) => window.setTimeout(r, delays[attempt]));
      }
      try {
        const res = await _enqueueMediaFetch(() =>
          apiGet("media/file", { id: mediaId, thumb: String(wantThumb) })
        );
        if (res && res.ok && typeof res.data_url === "string" && res.data_url.startsWith("data:image/")) {
          ui.mediaCache.set(key, res.data_url);
          return res.data_url;
        }
      } catch (_err) {
        /* retry on transient network/proxy error */
      }
    }
    return "";
  };

  const promise = fetchWithRetry().finally(() => {
    ui.pendingMedia.delete(key);
  });
  ui.pendingMedia.set(key, promise);
  return await promise;
}

let _lazyImgObserver = null;
const _TRANSPARENT_PLACEHOLDER_SRC =
  "data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='1' height='1'/%3E";

function _prepareImgLoadingState(img) {
  if (!img) return;
  if (!img.getAttribute("src")) {
    img.src = _TRANSPARENT_PLACEHOLDER_SRC;
  }
  if (!img.classList.contains("sw-img-ready")) {
    img.classList.add("sw-img-loading");
  }
}

function _markImgReady(img) {
  if (!img || !img.isConnected) return;
  img.classList.remove("sw-img-loading");
  img.classList.add("sw-img-ready");
}

function _hydrateMediaImg(img) {
  if (!img || !img.isConnected) return;
  const mid = img.getAttribute("data-media-id");
  if (!mid) return;
  if (img.dataset.swLoadedMid === mid && img.src && img.src.startsWith("data:image/") && img.src !== _TRANSPARENT_PLACEHOLDER_SRC) {
    _markImgReady(img);
    return;
  }
  _prepareImgLoadingState(img);
  const rawThumb = img.getAttribute("data-sw-thumb-px") ?? img.getAttribute("data-thumb") ?? "0";
  const thumb = Math.max(0, Number(rawThumb || 0));
  loadMediaDataUrl(mid, thumb).then((url) => {
    if (!url || !img.isConnected || img.getAttribute("data-media-id") !== mid) return;
    img.dataset.swLoadedMid = mid;
    img.removeAttribute("data-thumb");
    if (thumb > 0 && !img.dataset.swFallbackBound) {
      img.dataset.swFallbackBound = "1";
      img.addEventListener(
        "error",
        () => {
          if (!img.isConnected || img.getAttribute("data-media-id") !== mid) return;
          loadMediaDataUrl(mid, 0).then((origUrl) => {
            if (origUrl && img.isConnected && img.getAttribute("data-media-id") === mid) {
              img.addEventListener("load", () => _markImgReady(img), { once: true });
              img.src = origUrl;
            }
          });
        },
        { once: true }
      );
    }
    img.addEventListener("load", () => _markImgReady(img), { once: true });
    img.src = url;
    if (img.complete && img.naturalWidth > 1) {
      _markImgReady(img);
    }
  });
}

function bindLazyImages(root = document) {
  const imgs = root.querySelectorAll("img[data-media-id]");
  if (!imgs.length) return;
  if (typeof window.IntersectionObserver === "function" && !_lazyImgObserver) {
    _lazyImgObserver = new window.IntersectionObserver(
      (entries) => {
        entries.forEach((entry) => {
          if (entry.isIntersecting) {
            const target = entry.target;
            _lazyImgObserver.unobserve(target);
            _hydrateMediaImg(target);
          }
        });
      },
      { rootMargin: "260px 140px", threshold: 0.01 }
    );
  }
  imgs.forEach((img) => {
    const mid = img.getAttribute("data-media-id");
    if (!mid) return;
    _prepareImgLoadingState(img);
    const rawThumb = img.getAttribute("data-sw-thumb-px") ?? img.getAttribute("data-thumb") ?? "0";
    const thumb = Math.max(0, Number(rawThumb || 0));
    // Immediately apply if already in memory cache or IntersectionObserver is unavailable
    if (_findReusableCachedMedia(mid, thumb) || !_lazyImgObserver) {
      _hydrateMediaImg(img);
    } else {
      _lazyImgObserver.observe(img);
    }
  });
}

function renderPagerBar(kind, page, pageSize, total) {
  const totalCount = Math.max(0, Number(total || 0));
  const size = Math.max(1, Number(pageSize || 24));
  const totalPages = Math.max(1, Math.ceil(totalCount / size));
  if (totalPages <= 1) return "";
  const cur = Math.max(1, Math.min(totalPages, Number(page || 1)));
  return `
    <div class="editorial-pager" role="navigation" aria-label="分页导航">
      <button class="btn btn-sm" type="button" data-pager-kind="${escapeHtml(kind)}" data-pager-page="${cur - 1}" ${cur <= 1 ? "disabled" : ""}>上一页</button>
      <span class="editorial-pager-info tabular">第 ${cur} / ${totalPages} 页 · 共 ${totalCount} 项</span>
      <button class="btn btn-sm" type="button" data-pager-kind="${escapeHtml(kind)}" data-pager-page="${cur + 1}" ${cur >= totalPages ? "disabled" : ""}>下一页</button>
    </div>`;
}

function slotLabel(slotKey) {
  const found = (ui.schema.slots || []).find((s) => s.key === slotKey);
  return found ? found.label_zh : slotKey;
}

function slotBadge(slotKey) {
  const found = (ui.schema.slots || []).find((s) => s.key === slotKey);
  return found ? found.badge_en : String(slotKey || "").toUpperCase();
}

function sceneLabel(key) {
  const map = { universal: "通用", home: "居家", outdoor: "外出" };
  return map[key] || "通用";
}

function refModeLabel(key) {
  const map = {
    both: "立绘与拼图同传",
    tryon_first: "优先试穿立绘",
    collage: "仅动态拼图板",
  };
  return map[key] || "立绘与拼图同传";
}

function resolveGarmentAuthor(garment) {
  const own = String((garment && garment.author_name) || "").trim();
  if (own) return own;
  return String((((ui.settings || {}).card || {}).author_name) || "").trim();
}

function shouldShowAuthorBadge() {
  return (((ui.settings || {}).card || {}).show_author_badge) !== false;
}

function preloadLookbookNeighbors(outfits, currentIdx) {
  const list = Array.isArray(outfits) ? outfits : [];
  if (list.length <= 1) return;
  const run = () => {
    const next = list[(currentIdx + 1) % list.length];
    if (!next) return;
    const mid = next.tryon_media_id || next.collage_media_id;
    if (mid) {
      loadMediaDataUrl(mid, 0).catch(() => {});
    }
  };
  if (typeof window.requestIdleCallback === "function") {
    window.requestIdleCallback(run, { timeout: 1200 });
  } else {
    window.setTimeout(run, 300);
  }
}

function photoModeLabel(key) {
  if (key === "ref") return "人物参考";
  if (key === "portrait") return "套装立绘";
  const found = (ui.schema.photo_modes || {})[key];
  return found ? found.label : key;
}

function posterMetaForLook(look) {
  const pm = (look && look.poster_meta) || {};
  const rawName = String((look && look.name) || "今日风尚").replace(/[·•\s\-_（）()【】\[\]「」]/g, "");
  const tags = ((look && look.style_tags) || []).join(" ") + " " + ((look && look.description) || "");
  let fallbackStyle = "romantic_serif";
  if (/国风|新中式|汉服|古风|水墨|旗袍|和风|刺绣/.test(tags)) fallbackStyle = "oriental_ink";
  else if (/机能|工装|街头|极简|运动|西装|通勤/.test(tags)) fallbackStyle = "editorial_bold";
  const valid = new Set(["editorial_bold", "romantic_serif", "oriental_ink"]);
  return {
    theme_zh: String(pm.theme_zh || rawName.slice(0, 5) || "今日风尚").slice(0, 5),
    theme_en: String(pm.theme_en || (look && look.scene_type === "home" ? "QUIET HOME" : "DAILY VOGUE")).toUpperCase(),
    keywords: Array.isArray(pm.keywords) && pm.keywords.length ? pm.keywords : ["ATELIER", "SIGNATURE"],
    poster_style: valid.has(pm.poster_style) ? pm.poster_style : fallbackStyle,
    accent_hex: /^#[0-9A-Fa-f]{6}$/.test(String(pm.accent_hex || "")) ? pm.accent_hex : "#9A7B56",
  };
}

function climateBandFromRange(tmin, tmax) {
  const lo = Number(tmin ?? -10);
  const hi = Number(tmax ?? 40);
  if (!Number.isFinite(lo) || !Number.isFinite(hi) || hi - lo >= 30) return "all";
  const mid = (lo + hi) / 2;
  if (mid <= 2) return "freezing";
  if (mid <= 10) return "cold";
  if (mid <= 17) return "cool";
  if (mid <= 24) return "mild";
  return "hot";
}

function climateRangeFromBand(bandKey) {
  const bands = ui.schema.climate_bands || [];
  const found = bands.find((b) => b.key === bandKey);
  if (found) return { temp_min: Number(found.temp_min), temp_max: Number(found.temp_max) };
  return { temp_min: -10, temp_max: 40 };
}

function climateLabelFromRange(tmin, tmax) {
  const key = climateBandFromRange(tmin, tmax);
  const bands = ui.schema.climate_bands || [];
  const found = bands.find((b) => b.key === key);
  return found ? found.label : "四季皆宜";
}

function formatTime(ts) {
  if (!ts) return "尚未记录";
  const d = new Date(Number(ts) * 1000);
  const pad = (n) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

function validateComposerLocally() {
  const s = ui.composer.slots || {};
  const defs = ui.schema.slots || [];
  const defMap = new Map(defs.map((d) => [d.key, d]));
  const selectedKeys = Object.keys(s).filter((k) => Boolean(s[k]) && defMap.has(k));
  if (!selectedKeys.length) {
    ui.composer.valid = false;
    ui.composer.validityText = "请选取连衣裙，或同时搭配上衣与下装以构成完整穿搭。";
    return;
  }

  for (const k of selectedKeys) {
    const excl = defMap.get(k).exclusive_with || [];
    for (const conflict of excl) {
      if (selectedKeys.includes(conflict)) {
        ui.composer.valid = false;
        ui.composer.validityText = `「${slotLabel(k)}」与「${slotLabel(conflict)}」不可同时入选。`;
        return;
      }
    }
  }

  const hasRoleRules = defs.some((d) => ["onepiece", "top_part", "bottom_part"].includes(d.role));
  if (!hasRoleRules) {
    ui.composer.valid = true;
    ui.composer.validityText = "完整穿搭已就绪，可保存并生成参考板。";
    return;
  }

  const hasOnepiece = selectedKeys.some((k) => defMap.get(k).role === "onepiece");
  const hasTop = selectedKeys.some((k) => defMap.get(k).role === "top_part");
  const hasBottom = selectedKeys.some((k) => defMap.get(k).role === "bottom_part");

  if (hasOnepiece) {
    ui.composer.valid = true;
    ui.composer.validityText = "完整套装（连衣/套装主体）已就绪，可保存并拼合参考板。";
    return;
  }
  if (hasTop && hasBottom) {
    ui.composer.valid = true;
    ui.composer.validityText = "完整套装（上装与下装主体）已就绪，可保存并拼合参考板。";
    return;
  }
  ui.composer.valid = false;
  if (hasTop) {
    ui.composer.validityText = "已选取上装，须继续搭配下装方可构成完整穿搭。";
  } else if (hasBottom) {
    ui.composer.validityText = "已选取下装，须继续搭配上衣方可构成完整穿搭。";
  } else {
    ui.composer.validityText = "请选取连衣裙，或同时搭配上衣与下装以构成完整穿搭。";
  }
}

function garmentById(id) {
  return ui.garments.find((g) => g.id === id) || null;
}

function _syncSlotOrderWithSlots() {
  const keys = Object.keys(ui.composer.slots || {});
  const cur = (ui.composer.slotOrder || []).filter((k) => keys.includes(k));
  const missing = keys.filter((k) => !cur.includes(k));
  ui.composer.slotOrder = [...cur, ...missing];
  return ui.composer.slotOrder;
}

function assignComposerSlot(slotKey, garmentId, insertAtSlot = "") {
  const next = { ...(ui.composer.slots || {}) };
  const defs = ui.schema.slots || [];
  const defMap = new Map(defs.map((d) => [d.key, d]));

  if (!garmentId || (next[slotKey] === garmentId && !insertAtSlot)) {
    delete next[slotKey];
  } else {
    const slotDef = defMap.get(slotKey);
    if (slotDef && Array.isArray(slotDef.exclusive_with)) {
      slotDef.exclusive_with.forEach((c) => delete next[c]);
    }
    defs.forEach((d) => {
      if (Array.isArray(d.exclusive_with) && d.exclusive_with.includes(slotKey)) {
        delete next[d.key];
      }
    });
    next[slotKey] = garmentId;
  }

  ui.composer.slots = next;
  let order = (ui.composer.slotOrder || []).filter((k) => Boolean(next[k]));
  if (next[slotKey]) {
    order = order.filter((k) => k !== slotKey);
    if (insertAtSlot && order.includes(insertAtSlot)) {
      const idx = order.indexOf(insertAtSlot);
      order.splice(idx, 0, slotKey);
    } else {
      order.push(slotKey);
    }
  }
  ui.composer.slotOrder = order;
  _syncSlotOrderWithSlots();
  validateComposerLocally();
}

function reorderComposerSlot(fromSlot, toSlot) {
  if (!fromSlot || fromSlot === toSlot) return;
  _syncSlotOrderWithSlots();
  const order = [...(ui.composer.slotOrder || [])];
  const i = order.indexOf(fromSlot);
  if (i < 0) return;
  if (!toSlot) {
    order.splice(i, 1);
    order.push(fromSlot);
    ui.composer.slotOrder = order;
    return;
  }
  const j = order.indexOf(toSlot);
  if (j < 0) return;
  [order[i], order[j]] = [order[j], order[i]];
  ui.composer.slotOrder = order;
}

function loadOutfitIntoComposer(outfit) {
  if (!outfit) return;
  ui.composer.id = outfit.id || "";
  ui.composer.name = outfit.name || "";
  ui.composer.description = outfit.description || "";
  ui.composer.scene_type = outfit.scene_type || "universal";
  ui.composer.seasons = Array.isArray(outfit.seasons) ? [...outfit.seasons] : ["spring", "autumn"];
  ui.composer.temp_min = outfit.temp_min ?? 10;
  ui.composer.temp_max = outfit.temp_max ?? 26;
  ui.composer.ref_mode = outfit.ref_mode || "both";
  ui.composer.favorite = Boolean(outfit.favorite);
  ui.composer.in_daily_pool = outfit.in_daily_pool !== false;
  ui.composer.slots = { ...(outfit.slots || {}) };
  const rawOrder = Array.isArray(outfit.slot_order) && outfit.slot_order.length
    ? outfit.slot_order
    : (outfit.items || []).map((it) => it.slot);
  ui.composer.slotOrder = rawOrder.filter((k) => Boolean(ui.composer.slots[k]));
  _syncSlotOrderWithSlots();
  ui.composer.collageMediaId = outfit.collage_media_id || "";
  ui.composer.collageDataUrl = "";
  ui.composer.tryonMediaId = outfit.tryon_media_id || "";
  ui.composer.stageView = "board";
  validateComposerLocally();
}
