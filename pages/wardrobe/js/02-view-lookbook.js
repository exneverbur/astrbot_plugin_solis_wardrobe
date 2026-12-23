/**
 * SOLIS Atelier Lookbook — Editorial Hero Showcase, Focused Views & Modals
 */

function renderEditorialBadge(keyLabel, valueText, opts = {}) {
  const val = String(valueText || "").trim();
  if (!val) return "";
  const cls = [
    "editorial-badge",
    opts.dark ? "is-dark" : "",
    opts.accent ? "is-accent" : "",
  ]
    .filter(Boolean)
    .join(" ");
  const titleAttr = opts.title ? ` title="${escapeHtml(opts.title)}"` : "";
  return `<span class="${cls}"${titleAttr}><span class="editorial-badge-key">${escapeHtml(keyLabel)}</span><span class="editorial-badge-val">${escapeHtml(val)}</span></span>`;
}

function updateTopbarMeta() {
  const badge = $("solis-link-badge");
  if (badge) {
    if (ui.solis && ui.solis.linked) {
      badge.className = "status-pill status-linked";
      badge.textContent = ui.solis.location_text
        ? `SOLIS 已联动 · ${ui.solis.location_text}`
        : "SOLIS 已联动";
    } else {
      badge.className = "status-pill status-muted";
      badge.textContent = "独立运行模式";
    }
  }
  const activeNameEl = $("topbar-outfit-name");
  if (activeNameEl) {
    activeNameEl.textContent = ui.activeOutfit ? ui.activeOutfit.name : "尚未设定";
  }
}

function renderActiveView() {
  updateTopbarMeta();
  document.querySelectorAll(".nav-btn").forEach((btn) => {
    btn.classList.toggle("active", btn.getAttribute("data-tab") === ui.tab);
  });
  document.querySelectorAll(".view-panel").forEach((panel) => {
    panel.classList.toggle("active", panel.id === `view-${ui.tab}`);
  });

  if (ui.tab === "lookbook") renderLookbookView();
  else if (ui.tab === "atelier") renderAtelierView();
  else if (ui.tab === "wardrobe") renderWardrobeView();
  else if (ui.tab === "journal") renderJournalView();
  else if (ui.tab === "settings") renderSettingsView();
}

/* ---------------- View 1: Collection Lookbook (Hero Showcase & Grid Switch) ---------------- */

function renderLookbookView() {
  const host = $("view-lookbook");
  if (!host) return;
  const activeId = ui.activeOutfit ? ui.activeOutfit.id : "";
  const outfits = ui.outfits || [];
  const validModes = new Set(["poster", "showcase", "grid"]);
  const viewMode = validModes.has(ui.lookbookViewMode) ? ui.lookbookViewMode : "poster";

  const headerHtml = `
    <div class="editorial-header">
      <div>
        <p class="eyebrow">NO. 01 · COLLECTION LOOKBOOK</p>
        <h2>套装画册与今日风尚</h2>
        <p class="editorial-lead">翻阅已搭配成型的完整穿搭套装，在全景时装画报与双栏编排视图间自由切换。</p>
      </div>
      <div class="header-actions">
        <div class="segmented" aria-label="视图切换">
          <button class="seg-btn ${viewMode === "poster" ? "active" : ""}" data-lookbook-mode="poster" type="button">全景画报</button>
          <button class="seg-btn ${viewMode === "showcase" ? "active" : ""}" data-lookbook-mode="showcase" type="button">分栏画报</button>
          <button class="seg-btn ${viewMode === "grid" ? "active" : ""}" data-lookbook-mode="grid" type="button">列表编辑</button>
        </div>
        <button class="btn btn-accent" id="btn-lookbook-daily" type="button">生成每日推荐</button>
        <button class="btn" id="btn-open-outfit-studio" type="button">整套拆解 / 生成</button>
        <button class="btn" id="btn-goto-atelier" type="button">前往搭配工坊</button>
      </div>
    </div>
  `;

  if (!outfits.length) {
    host.innerHTML = `
      ${headerHtml}
      <div class="studio-panel" style="text-align:center;padding:64px 28px;">
        <p class="eyebrow">EMPTY COLLECTION</p>
        <h3 class="serif-title" style="font-size:30px;margin-bottom:10px;">画册尚未收录任何完整穿搭</h3>
        <p class="field-hint" style="max-width:520px;margin:0 auto 24px;">建议先装载内置初始示例衣橱以浏览完整穿搭效果，或前往「搭配工坊」自由组合单品。</p>
        <div style="display:flex;gap:12px;justify-content:center;flex-wrap:wrap;">
          <button class="btn btn-primary" id="btn-empty-init-starter" type="button">装载内置示例衣橱</button>
          <button class="btn" id="btn-goto-atelier" type="button">前往搭配工坊</button>
        </div>
      </div>
    `;
    return;
  }

  if (viewMode === "grid") {
    const gSize = Math.max(1, Number(ui.lookbookGridPageSize || 18));
    const gPages = Math.max(1, Math.ceil(outfits.length / gSize));
    ui.lookbookGridPage = Math.max(1, Math.min(gPages, Number(ui.lookbookGridPage || 1)));
    const pageStart = (ui.lookbookGridPage - 1) * gSize;
    const pageOutfits = outfits.slice(pageStart, pageStart + gSize);
    const cardsHtml = pageOutfits
      .map((o, idx) => {
        const globalIdx = pageStart + idx;
        const coverId = o.tryon_media_id || o.collage_media_id;
        const isCurrent = o.id === activeId;
        const indexStr = String(globalIdx + 1).padStart(2, "0");
        return `
          <article class="lookbook-card" style="--stagger-i:${idx % 10};">
            <div class="card-media-box" data-open-look="${escapeHtml(o.id)}" style="cursor:pointer;">
              <span class="corner-badge">LOOK ${indexStr}</span>
              ${isCurrent ? `<span class="corner-badge-right" style="color:var(--accent-forest);font-weight:600;">今日穿着</span>` : ""}
              <img data-media-id="${escapeHtml(coverId)}" data-sw-thumb-px="640" alt="${escapeHtml(o.name)}" />
            </div>
            <div class="card-body">
              <h3 class="card-title">${escapeHtml(o.name)}</h3>
              <p class="card-desc">${escapeHtml(o.description || "暂无穿搭描述。")}</p>
              <div class="tag-row">
                <span class="tag">${escapeHtml(sceneLabel(o.scene_type))}</span>
                <span class="tag">${escapeHtml(climateLabelFromRange(o.temp_min, o.temp_max))}</span>
                <span class="tag tabular">${(o.items || []).length} 件</span>
              </div>
              <div class="card-actions">
                <button class="btn btn-sm btn-primary" data-wear-look="${escapeHtml(o.id)}" type="button">设为今日穿着</button>
                <button class="btn btn-sm btn-ghost" data-open-look="${escapeHtml(o.id)}" type="button">详情与实拍</button>
                <button class="btn btn-sm btn-ghost" data-edit-look="${escapeHtml(o.id)}" type="button">编辑</button>
              </div>
            </div>
          </article>`;
      })
      .join("");

    host.innerHTML = `${headerHtml}<div class="lookbook-grid">${cardsHtml}</div>${renderPagerBar("lookbook-grid", ui.lookbookGridPage, gSize, outfits.length)}`;
    bindLazyImages(host);
    return;
  }

  // Panoramic Fashion Poster & Dual Showcase Modes
  const safeIdx = Math.max(0, Math.min(outfits.length - 1, Number(ui.lookbookIndex || 0)));
  ui.lookbookIndex = safeIdx;
  const look = outfits[safeIdx];
  const isCurrent = look.id === activeId;
  const hasPortrait = Boolean(look.tryon_media_id);
  const showPortrait = hasPortrait && ui.lookbookStageMedia !== "collage";
  const focusZone = showPortrait ? (ui.lookbookFocusZone || "") : "";
  const dirClass = ui.lookbookDirection === "prev" ? "dir-prev" : "dir-next";
  const numStr = String(safeIdx + 1).padStart(2, "0");
  const indexLabel = `LOOK ${numStr} / ${String(outfits.length).padStart(2, "0")}`;
  const pm = posterMetaForLook(look);
  const detailMap = look.detail_media_ids || {};
  const loupeSpecs = [
    { zone: "face", cn: "面容妆发", en: "FACE" },
    { zone: "attire", cn: "衣装剪裁", en: "ATTIRE" },
    { zone: "lower", cn: "腿部鞋袜", en: "LOWER" },
  ];

  const stylePills = (ui.schema.poster_styles || [
    { key: "editorial_bold", label: "现代锋锐" },
    { key: "romantic_serif", label: "梦幻戏剧" },
    { key: "oriental_ink", label: "东方诗意" },
  ])
    .map(
      (st) =>
        `<button class="poster-style-pill ${pm.poster_style === st.key ? "active" : ""}" data-poster-style="${escapeHtml(st.key)}" data-outfit-id="${escapeHtml(look.id)}" type="button">${escapeHtml(st.label)}</button>`
    )
    .join("");

  const lookPortraits = (ui.photos || []).filter((ph) => ph.outfit_id === look.id && ph.mode === "portrait" && !ph.extra?.cutout_warning);
  const hasPortraitHistory = lookPortraits.length > 0;
  const portraitHistoryTrayHtml =
    showPortrait && ui.lookbookPortraitDrawerOpen && hasPortraitHistory
      ? `<div class="portrait-history-tray" role="region" aria-label="历史立绘切换">
           <div class="portrait-history-head">
             <span class="portrait-history-title">历史立绘 · 共 ${lookPortraits.length} 版</span>
             <div style="display:flex;align-items:center;gap:6px;">
               <button class="poster-edit-pill" data-hero-gen-tryon="${escapeHtml(look.id)}" type="button">+ 生成新版</button>
               <button class="poster-edit-pill" data-toggle-portrait-history="close" type="button" aria-label="收起历史立绘">✕</button>
             </div>
           </div>
           <div class="portrait-history-strip">
             ${lookPortraits
               .map((ph, pi) => {
                 const isCurrent = ph.media_id === look.tryon_media_id;
                 const extraMeta = (ph.extra && ph.extra.poster_meta) || {};
                 const label = extraMeta.theme_zh || ph.intent || `第 ${lookPortraits.length - pi} 版`;
                 return `<button class="portrait-history-card ${isCurrent ? "is-current" : ""}" data-select-outfit-portrait="${escapeHtml(ph.id)}" data-outfit-id="${escapeHtml(look.id)}" type="button" title="${escapeHtml(label)} · ${escapeHtml(formatTime(ph.created_at))}">
                   <div class="portrait-history-thumb">
                     <img data-media-id="${escapeHtml(ph.media_id)}" data-sw-thumb-px="260" alt="${escapeHtml(label)}" />
                     ${isCurrent ? `<span class="portrait-history-badge">当前</span>` : ""}
                   </div>
                   <div class="portrait-history-meta">
                     <span class="portrait-history-name">${escapeHtml(label)}</span>
                     <span class="portrait-history-time tabular">${escapeHtml(formatTime(ph.created_at).slice(5, 16))}</span>
                   </div>
                 </button>`;
               })
               .join("")}
           </div>
         </div>`
      : "";

  const topLeftControls = showPortrait
    ? `<div class="hero-stage-top-left">
         <div class="poster-style-pills" aria-label="画报排版风格">${stylePills}</div>
         <button class="poster-edit-pill" data-edit-poster-meta="${escapeHtml(look.id)}" type="button" title="自定义画报主题名、英文大字与配色">编辑主题字</button>
         ${hasPortrait ? `<button class="poster-edit-pill" data-portrait-detail="${escapeHtml(look.id)}" type="button">立绘详情</button>` : ""}
         ${hasPortraitHistory ? `<button class="poster-edit-pill ${ui.lookbookPortraitDrawerOpen ? "active" : ""}" data-toggle-portrait-history="toggle" type="button" title="查看并切换该套装的历史生成立绘">历史立绘 (${lookPortraits.length})</button>` : ""}
         <button class="poster-edit-pill poster-replay-pill" data-replay-lookbook-intro="1" type="button" title="重放完整三段式分镜开场动画">▸ 重放动画</button>
       </div>
       ${portraitHistoryTrayHtml}`
    : "";

  const mediaToggleHtml = hasPortrait
    ? `<div class="hero-stage-floating">
         <div class="segmented" aria-label="视觉呈现切换">
           <button class="seg-btn ${showPortrait ? "active" : ""}" data-hero-media="portrait" type="button">时装画报</button>
           <button class="seg-btn ${!showPortrait ? "active" : ""}" data-hero-media="collage" type="button">单品拼图</button>
         </div>
       </div>`
    : `<div class="hero-stage-floating">
         <span class="status-pill status-muted">单品拼图板</span>
         <button class="btn btn-sm btn-portrait-cta" data-hero-gen-tryon="${escapeHtml(look.id)}" type="button">生成套装立绘</button>
       </div>`;

  const navArrowsHtml =
    outfits.length > 1
      ? `<button class="hero-arrow-btn prev" data-hero-nav="prev" type="button" aria-label="上一套穿搭">‹</button>
         <button class="hero-arrow-btn next" data-hero-nav="next" type="button" aria-label="下一套穿搭">›</button>`
      : "";

  const enTokens = String(pm.theme_en || "DAILY VOGUE").split(/\s+/).filter(Boolean);
  const enMainLine = enTokens[0] || "ATELIER";
  const enSubLine = enTokens.slice(1).join(" ") || "COLLECTION";
  const faceMediaId = detailMap.face || look.tryon_media_id;
  const kwText = (pm.keywords || []).join(" · ");
  const profileName = (ui.profile && ui.profile.name) || "LOOKBOOK MODEL";

  const stageBodyHtml = showPortrait
    ? `
      <!-- L1: Style Backdrop Layer -->
      <div class="poster-backdrop" aria-hidden="true">
        <div class="poster-backdrop-frame"></div>
        <div class="poster-accent-wedge"></div>
        <div class="poster-ornament"></div>
        <div class="poster-top-tags">
          <span>THEME / ${escapeHtml(pm.theme_en)}</span>
          <span>KEYWORDS / ${escapeHtml(kwText)}</span>
        </div>
      </div>

      <!-- L2: Giant Behind-Character English Typography -->
      <div class="poster-back-type" aria-hidden="true">
        <div class="poster-back-arc">
          <span class="poster-back-main">${escapeHtml(enMainLine)}</span>
          <span class="poster-back-sub">${escapeHtml(enSubLine)}</span>
          <span class="poster-prologue-bar"><span class="poster-prologue-fill"></span></span>
        </div>
      </div>

      <!-- L3: Monochrome Face Vignette / Ghost Layer -->
      <div class="poster-face-vignette ${detailMap.face ? "is-inset" : "is-ghost"}" aria-hidden="true">
        <img data-media-id="${escapeHtml(faceMediaId)}" data-sw-thumb-px="520" alt="" />
        <div class="poster-face-meta">NO.${numStr} · PORTRAIT STUDY</div>
      </div>

      <!-- L4: Foreground Floating Diorama Cutout Figure -->
      <div class="portrait-figure-layer ${focusZone ? `focus-${escapeHtml(focusZone)}` : ""}" data-open-look="${escapeHtml(look.id)}" style="cursor:pointer;" title="${focusZone ? "点击还原全身立绘视野" : "点击查看套装细节与实拍记录"}">
        <div class="portrait-intro-wrap">
          <div class="portrait-cine-sweep">
            <div class="portrait-camera-rig">
              <img class="hero-main-img portrait-main-img" data-media-id="${escapeHtml(look.tryon_media_id)}" data-sw-thumb-px="0" alt="${escapeHtml(look.name)}" />
            </div>
          </div>
        </div>
      </div>

      <!-- Cinematic Full-Intro Viewfinder & 3-Shot Caption HUD -->
      <div class="poster-cine-hud" aria-hidden="true">
        <span class="cine-corner tl"></span>
        <span class="cine-corner tr"></span>
        <span class="cine-corner bl"></span>
        <span class="cine-corner br"></span>
        <div class="cine-hud-shots">
          <span class="cine-hud-shot shot-1"><em>01 // GAZE</em><strong>面容妆发</strong></span>
          <span class="cine-hud-shot shot-2"><em>02 // SILHOUETTE</em><strong>衣装剪裁</strong></span>
          <span class="cine-hud-shot shot-3"><em>03 // FOOTWEAR</em><strong>腿部鞋袜</strong></span>
        </div>
      </div>

      <!-- L5: Foreground Chinese 1-5 Char Lockup & Metadata Plaque -->
      <div class="poster-meta-plaque">
        <div class="poster-plaque-bar"></div>
        <div class="poster-plaque-body">
          <div class="poster-plaque-eyebrow">${escapeHtml(pm.theme_en)}</div>
          <div class="poster-title-zh">${escapeHtml(pm.theme_zh)}</div>
          <span class="poster-seal" aria-hidden="true">${escapeHtml((pm.theme_zh || "雅").slice(0, 1))}</span>
          <div class="poster-plaque-sub">
            <span class="tabular">${numStr} EDITION</span>
            <span>·</span>
            <span>${escapeHtml(profileName)}</span>
          </div>
        </div>
      </div>

      <div class="detail-loupe-rail" aria-label="立绘细节视窗">
        ${loupeSpecs
          .map((sp, spIdx) => {
            const dId = detailMap[sp.zone] || "";
            const imgMid = dId || look.tryon_media_id;
            const boxCls = dId ? "loupe-crop-box is-dedicated" : `loupe-crop-box crop-${sp.zone}`;
            return `
          <button class="detail-loupe-card ${focusZone === sp.zone ? "active" : ""}" style="--loupe-i:${spIdx};" data-hero-focus="${sp.zone}" type="button" title="切换主视觉聚焦：${sp.cn}">
            <div class="${boxCls}">
              <img data-media-id="${escapeHtml(imgMid)}" data-sw-thumb-px="640" alt="${sp.cn}" />
            </div>
            <div class="loupe-caption">
              <span>${sp.cn}</span>
              <span class="loupe-en">${sp.en}</span>
            </div>
          </button>`;
          })
          .join("")}
      </div>
      ${
        focusZone
          ? `<button class="hero-focus-reset" data-hero-focus="${escapeHtml(focusZone)}" type="button">还原全身视野 ✕</button>`
          : ""
      }
    `
    : `<img class="hero-main-img" data-media-id="${escapeHtml(look.collage_media_id)}" data-sw-thumb-px="0" alt="${escapeHtml(look.name)}" style="cursor:pointer;position:relative;z-index:2;" data-open-look="${escapeHtml(look.id)}" />`;

  const forceFull = Boolean(ui.forceFullLookbookIntro);
  if (forceFull) {
    ui.forceFullLookbookIntro = false;
  }
  const runIntro = showPortrait && !focusZone;
  const introMode = runIntro ? (forceFull || !ui.lookbookFullIntroPlayed ? "full" : "brief") : "none";
  if (introMode === "full") {
    ui.lookbookFullIntroPlayed = true;
  }
  const introClass =
    introMode === "full"
      ? "stage-intro-full is-act1"
      : introMode === "brief"
        ? "stage-intro-brief is-waiting-img"
        : "";

  const stageClass = showPortrait
    ? `hero-card-viewport mode-portrait poster-stage poster-style-${escapeHtml(pm.poster_style)} ${dirClass} ${focusZone ? "has-focus" : ""} ${introClass}`
    : `hero-card-viewport mode-collage ${dirClass}`;

  const stageWrapperHtml = `
    <div class="${stageClass}" style="--poster-accent:${escapeHtml(pm.accent_hex)};">
      <div class="stage-grid-bg" aria-hidden="true"></div>
      <div class="stage-watermark-num" aria-hidden="true">${numStr}</div>
      ${topLeftControls}
      ${mediaToggleHtml}
      ${navArrowsHtml}
      ${stageBodyHtml}
    </div>`;

  const filmstripHtml =
    outfits.length > 1
      ? `<div class="hero-filmstrip" aria-label="穿搭快速切换">
           ${outfits
             .map((item, i) => {
               const thumbId = item.tryon_media_id || item.collage_media_id;
               return `<button class="filmstrip-item ${i === safeIdx ? "active" : ""}" data-hero-pick="${i}" type="button" title="${escapeHtml(item.name)}">
                 <img data-media-id="${escapeHtml(thumbId)}" data-sw-thumb-px="180" alt="${escapeHtml(item.name)}" />
               </button>`;
             })
             .join("")}
         </div>`
      : "";

  const pieceChipsHtml = (look.items || [])
    .map(
      (it) => `<span class="hero-piece-mini">
        <img data-media-id="${escapeHtml(it.garment.media_id)}" data-sw-thumb-px="120" alt="${escapeHtml(it.garment.name)}" />
        <span>${escapeHtml(it.garment.name)}</span>
      </span>`
    )
    .join("");

  const lookPhotos = ui.photos.filter((ph) => ph.outfit_id === look.id && ph.mode !== "portrait");
  const deckPreview = lookPhotos.slice(0, 4);
  const deckCardsHtml = deckPreview.length
    ? deckPreview
        .map(
          (ph, di) => `<div class="deck-thumb-card" style="--di:${di};--dn:${deckPreview.length};">
            <img data-media-id="${escapeHtml(ph.media_id)}" data-sw-thumb-px="260" alt="${escapeHtml(ph.intent || "历史实拍")}" />
          </div>`
        )
        .join("")
    : `<div class="deck-empty-card">暂无实拍</div>`;

  const deckBlockHtml = `
    <div class="look-photo-deck-wrap">
      <div class="look-deck-meta">
        <span class="eyebrow" style="margin:0;">OUTFIT PHOTOS</span>
        <span class="field-hint tabular" style="margin:2px 0 0;">${lookPhotos.length ? `已收录 ${lookPhotos.length} 张关联实拍` : "试拍后自动收入本套相册"}</span>
      </div>
      ${
        lookPhotos.length
          ? `<button class="look-photo-deck" data-open-deck="${escapeHtml(look.id)}" type="button" title="点击展开并切换全部历史实拍（共 ${lookPhotos.length} 张）" aria-label="展开历史实拍相册">
               <div class="deck-stack-box">${deckCardsHtml}</div>
               <span class="deck-count-pill tabular">${lookPhotos.length > 4 ? `4/${lookPhotos.length}` : lookPhotos.length} 张 · 展开</span>
             </button>`
          : `<div class="look-photo-deck is-empty">${deckCardsHtml}</div>`
      }
    </div>`;

  if (viewMode === "poster") {
    host.innerHTML = `
      ${headerHtml}
      <div class="hero-panoramic">
        <div class="hero-panoramic-stage-wrap">
          ${stageWrapperHtml}
          ${filmstripHtml}
        </div>

        <div class="hero-panoramic-bar ${dirClass}">
          <div class="hero-panoramic-info">
            <div class="editorial-badge-group" style="margin-bottom:8px;">
              <span class="eyebrow" style="margin:0;">${indexLabel}</span>
              ${isCurrent ? `<span class="status-pill status-linked">今日穿着中</span>` : `<span class="status-pill status-muted">${escapeHtml(sceneLabel(look.scene_type))} · ${escapeHtml(climateLabelFromRange(look.temp_min, look.temp_max))}</span>`}
              ${renderEditorialBadge("PRESENTED BY", profileName, { accent: true })}
              ${renderEditorialBadge("THEME", `${pm.theme_zh} / ${pm.theme_en}`)}
              ${renderEditorialBadge("WORN", `${look.wear_count || 0}×`)}
            </div>
            <h3 class="hero-look-title" style="font-size:30px;margin-bottom:6px;">${escapeHtml(look.name)}</h3>
            <p class="hero-look-desc" style="margin-bottom:10px;">${escapeHtml(look.description || "由衣橱单品精裁组合而成的完整风尚搭配。")}</p>
            <div class="hero-piece-strip" style="padding:10px 0 0;border-bottom:none;">${pieceChipsHtml}</div>
          </div>

          <div class="hero-panoramic-actions">
            <div class="hero-cta-row" style="margin-top:0;justify-content:flex-end;">
              <button class="btn btn-primary btn-wear-fixed" data-wear-look="${escapeHtml(look.id)}" type="button">${isCurrent ? "同步今日穿搭" : "设为今日穿搭"}</button>
              <button class="btn ${hasPortrait ? "" : "btn-portrait-cta"}" data-hero-gen-tryon="${escapeHtml(look.id)}" type="button">${hasPortrait ? "重绘套装立绘" : "生成套装立绘"}</button>
              <button class="btn" data-open-look="${escapeHtml(look.id)}" type="button">套装详情</button>
              <button class="btn" data-open-card-studio="outfit" data-card-target-id="${escapeHtml(look.id)}" type="button">生成套装卡</button>
              <div class="io-dropdown-wrap look-more-wrap">
                <button class="btn btn-ghost" id="btn-look-more-toggle" type="button" aria-expanded="false">更多 ▾</button>
                <div class="io-dropdown-menu hidden" id="look-more-menu">
                  <button class="io-dropdown-item" data-edit-look="${escapeHtml(look.id)}" type="button">赴搭配工坊编辑</button>
                  <div class="io-dropdown-divider"></div>
                  <button class="io-dropdown-item" style="color:var(--accent-crimson);" data-del-look="${escapeHtml(look.id)}" type="button">删除该套装</button>
                </div>
              </div>
            </div>
            ${deckBlockHtml}
          </div>
        </div>
      </div>
    `;
    bindLazyImages(host);
    bindPortraitFocus(host, focusZone);
    orchestrateLookbookStageIntro(host, introMode, outfits, safeIdx);
    return;
  }

  host.innerHTML = `
    ${headerHtml}
    <div class="hero-showcase">
      <div class="hero-visual-stage">
        ${stageWrapperHtml}
        ${filmstripHtml}
      </div>

      <div class="hero-editorial-col ${dirClass}">
        <div style="display:flex;align-items:center;justify-content:space-between;gap:12px;">
          <span class="eyebrow" style="margin:0;">${indexLabel}</span>
          ${isCurrent ? `<span class="status-pill status-linked">今日穿着中</span>` : `<span class="status-pill status-muted">${escapeHtml(sceneLabel(look.scene_type))} · ${escapeHtml(climateLabelFromRange(look.temp_min, look.temp_max))}</span>`}
        </div>

        <h3 class="hero-look-title">${escapeHtml(look.name)}</h3>
        <p class="hero-look-desc">${escapeHtml(look.description || "由衣橱单品精裁组合而成的完整日系风尚搭配。")}</p>

        <div class="editorial-badge-group">
          ${renderEditorialBadge("PRESENTED BY", profileName, { accent: true })}
          ${renderEditorialBadge("THEME", `${pm.theme_zh} / ${pm.theme_en}`)}
          ${renderEditorialBadge("WORN", `${look.wear_count || 0}×`)}
          <span class="tag">策略：${escapeHtml(refModeLabel(look.ref_mode))}</span>
        </div>

        <div class="hero-piece-strip">${pieceChipsHtml}</div>

        <div class="hero-cta-row">
          <button class="btn btn-primary btn-wear-fixed" data-wear-look="${escapeHtml(look.id)}" type="button">${isCurrent ? "同步今日穿搭" : "设为今日穿搭"}</button>
          <button class="btn ${hasPortrait ? "" : "btn-portrait-cta"}" data-hero-gen-tryon="${escapeHtml(look.id)}" type="button">${hasPortrait ? "重绘套装立绘" : "生成套装立绘"}</button>
          <button class="btn" data-open-look="${escapeHtml(look.id)}" type="button">套装详情</button>
          <button class="btn" data-open-card-studio="outfit" data-card-target-id="${escapeHtml(look.id)}" type="button">生成套装卡</button>
          <div class="io-dropdown-wrap look-more-wrap">
            <button class="btn btn-ghost" id="btn-look-more-toggle" type="button" aria-expanded="false">更多 ▾</button>
            <div class="io-dropdown-menu hidden" id="look-more-menu">
              <button class="io-dropdown-item" data-edit-look="${escapeHtml(look.id)}" type="button">赴搭配工坊编辑</button>
              <div class="io-dropdown-divider"></div>
              <button class="io-dropdown-item" style="color:var(--accent-crimson);" data-del-look="${escapeHtml(look.id)}" type="button">删除该套装</button>
            </div>
          </div>
        </div>
        ${deckBlockHtml}
      </div>
    </div>
  `;
  bindLazyImages(host);
  bindPortraitFocus(host, focusZone);
  orchestrateLookbookStageIntro(host, introMode, outfits, safeIdx);
}

// Use the same normalized crop convention as the server, including older 0..1000 boxes.
function portraitFocusFrame(zone, raw, w, h, iw, ih) {
  const defaults = { face: [.39, .02, .61, .3], attire: [.32, .2, .68, .63], lower: [.33, .55, .67, .98] };
  const values = Array.isArray(raw) && raw.length === 4 ? raw.map(Number) : [];
  const divisor = Math.max(...values) > 1.01 ? 1000 : 1;
  const [x, y, r, b] = values.map(n => n / divisor);
  const valid = x >= 0 && y >= 0 && r <= 1 && b <= 1 && r-x >= .08 && b-y >= .08 && r-x <= .95 && b-y <= .95;
  const [l, t, right, bottom] = valid ? [x,y,r,b] : defaults[zone];
  const fit = Math.min(w/iw, h/ih);
  const scale = Math.min(Math.max(fit, h/ih) * (zone === 'face' ? 3.4 : 2.6),
    .78*w / ((right-l)*iw), .81*h / ((bottom-t)*ih));
  const width = Math.round(iw*scale), height = Math.round(ih*scale);
  const top = (h-height*(t+bottom))/2;
  // Avoid centering a large blank strip above a cropped roof or below the feet.
  const offset = height < h ? top : Math.max(h-height, Math.min(0, top));
  return { width, height, left: Math.round((w-width*(l+right))/2), top: Math.round(offset) };
}

let portraitResizeObserver;
function bindPortraitFocus(host, zone) {
  portraitResizeObserver?.disconnect();
  const fig = host.querySelector('.portrait-figure-layer');
  const img = fig?.querySelector('.portrait-main-img');
  if (!img) return;
  const refresh = () => {
    if (fig.isConnected && ui.lookbookFocusZone) updatePortraitFocus(fig, ui.lookbookFocusZone, false);
  };
  img.addEventListener('load', refresh);
  if (typeof ResizeObserver !== 'undefined') {
    portraitResizeObserver = new ResizeObserver(refresh);
    portraitResizeObserver.observe(fig);
  }
  if (zone) refresh();
}

function updatePortraitFocus(fig, zone, animate = true) {
  const img = fig.querySelector('.portrait-main-img');
  if (!img?.complete || img.naturalWidth <= 1 || !fig.clientWidth || !fig.clientHeight) return;
  const prev = img.getBoundingClientRect();
  img._focusMotion?.cancel();
  if (zone) {
    const photo = (ui.photos || []).find(p => p.media_id === img.dataset.mediaId &&
      p.outfit_id === fig.dataset.openLook && p.mode === 'portrait');
    const look = (ui.outfits || []).find(o => o.id === fig.dataset.openLook && o.tryon_media_id === img.dataset.mediaId);
    const box = photo?.extra?.detail_boxes?.[zone] ?? look?.detail_boxes?.[zone];
    const frame = portraitFocusFrame(zone, box, fig.clientWidth,
      fig.clientHeight, img.naturalWidth, img.naturalHeight);
    for (const [key, value] of Object.entries(frame)) img.style[key] = `${value}px`;
    img.classList.add('focus-original');
  } else {
    img.classList.remove('focus-original');
    for (const key of ['width','height','left','top']) img.style.removeProperty(key);
  }
  // Animate from the previous visual bounds. Once finished, the browser paints
  // the full PNG at its final layout size, with no persistent scale transform.
  if (!animate || !img.animate || !prev.width || matchMedia('(prefers-reduced-motion: reduce)').matches) return;
  const next = img.getBoundingClientRect();
  if (!next.width) return;
  const dx = prev.left - next.left + (prev.width - next.width)/2;
  const dy = prev.top - next.top + (prev.height - next.height)/2;
  img._focusMotion = img.animate([
    { transformOrigin: 'center', transform: `translate(${dx}px,${dy}px) scale(${prev.width/next.width})` },
    { transformOrigin: 'center', transform: 'none' },
  ], { duration: 650, easing: 'cubic-bezier(.22,1,.36,1)' });
}

function orchestrateLookbookStageIntro(host, introMode, outfits, currentIdx) {
  if (!host || introMode === "none") return;
  preloadLookbookNeighbors(outfits, currentIdx, introMode === "full");
  const vp = host.querySelector(".hero-card-viewport.mode-portrait");
  if (!vp) return;
  if (window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches) {
    vp.classList.remove("stage-intro-full", "stage-intro-brief", "is-act1", "is-act2");
    return;
  }
  const heroImg = vp.querySelector(".portrait-main-img");
  let imgReady = Boolean(
    heroImg &&
      heroImg.classList.contains("sw-img-ready") &&
      heroImg.complete &&
      heroImg.naturalWidth > 1
  );

  if (introMode === "brief") {
    let briefLaunched = false;
    const launchBrief = () => {
      if (briefLaunched || !vp.isConnected) return;
      briefLaunched = true;
      window.requestAnimationFrame(() => {
        if (!vp.isConnected) return;
        vp.classList.remove("is-waiting-img");
        vp.classList.add("is-act2");
      });
    };
    const onImgReady = () => {
      if (!heroImg || heroImg.naturalWidth <= 1) return;
      if (typeof heroImg.decode === "function") {
        heroImg.decode().catch(() => {}).finally(launchBrief);
      } else {
        launchBrief();
      }
    };
    if (!heroImg || imgReady) {
      launchBrief();
    } else {
      heroImg.addEventListener("load", onImgReady);
      heroImg.addEventListener("error", launchBrief, { once: true });
      window.setTimeout(launchBrief, 6500);
    }
    return;
  }

  // Full two-act reveal: play Act I foreground typography while waiting for portrait decode, then launch Act II orbital arc swap
  let act2Launched = false;
  let minElapsed = false;

  const launchAct2 = () => {
    if (act2Launched || !vp.isConnected) return;
    act2Launched = true;
    vp.classList.remove("is-act1");
    vp.classList.add("is-act2");
  };

  const tryLaunch = () => {
    if (minElapsed && imgReady) launchAct2();
  };

  if (heroImg && !imgReady) {
    const onDone = () => {
      if (heroImg.naturalWidth <= 1) return;
      const mark = () => {
        imgReady = true;
        tryLaunch();
      };
      if (typeof heroImg.decode === "function") {
        heroImg.decode().catch(() => {}).finally(mark);
      } else {
        mark();
      }
    };
    heroImg.addEventListener("load", onDone);
    heroImg.addEventListener("error", () => {
      imgReady = true;
      tryLaunch();
    }, { once: true });
  }

  window.setTimeout(() => {
    minElapsed = true;
    tryLaunch();
  }, 1250);

  window.setTimeout(() => {
    launchAct2();
  }, 6500);
}


/* ---------------- Editorial Lightbox ---------------- */

let previewController;
let portraitBackground = "paper";

function bindPortraitPreview(img, meta, photo) {
  const wrap = img.parentElement;
  const abort = new AbortController();
  previewController = abort;
  const signal = abort.signal;
  const accent = photo.extra?.poster_meta?.accent_hex;
  wrap.style.setProperty("--preview-tone", /^#[0-9a-f]{6}$/i.test(accent) ? accent : "#b29374");
  let zoom = 1, x = 0, y = 0, drag = null;
  const paint = () => {
    const maxX = Math.max(0, (img.clientWidth * zoom - wrap.clientWidth) / 2 + 16);
    const maxY = Math.max(0, (img.clientHeight * zoom - wrap.clientHeight) / 2 + 16);
    x = Math.min(maxX, Math.max(-maxX, x));
    y = Math.min(maxY, Math.max(-maxY, y));
    img.style.transform = `translate(${x}px, ${y}px) scale(${zoom})`;
    wrap.classList.toggle("is-zoomed", zoom > 1);
    meta.querySelector("[data-zoom='reset']").textContent = `${Math.round(zoom * 100)}%`;
  };
  const scale = (factor, cx = 0, cy = 0) => {
    const next = Math.max(1, Math.min(10, zoom * factor));
    x = cx + (x - cx) * next / zoom;
    y = cy + (y - cy) * next / zoom;
    zoom = next;
    if (zoom === 1) x = y = 0;
    paint();
  };
  const background = key => {
    portraitBackground = key;
    wrap.dataset.preview = key;
    meta.querySelectorAll("[data-bg]").forEach(b => b.setAttribute("aria-pressed", String(b.dataset.bg === key)));
  };
  background(portraitBackground);
  paint();
  meta.addEventListener("click", e => {
    const {bg, zoom: action} = e.target.dataset;
    if (bg) background(bg);
    if (action) scale(action === "reset" ? 0 : action === "in" ? 1.4 : 1 / 1.4);
  }, {signal});
  wrap.addEventListener("wheel", e => {
    e.preventDefault();
    const rect = wrap.getBoundingClientRect();
    scale(e.deltaY < 0 ? 1.2 : 1 / 1.2, e.clientX - rect.left - rect.width / 2, e.clientY - rect.top - rect.height / 2);
  }, {passive: false, signal});
  wrap.addEventListener("dblclick", () => scale(zoom > 1 ? 0 : 2), {signal});
  wrap.addEventListener("dragstart", e => e.preventDefault(), {signal});
  wrap.addEventListener("pointerdown", e => {
    if (zoom <= 1 || e.button !== 0) return;
    wrap.setPointerCapture(e.pointerId);
    drag = {id: e.pointerId, dx: e.clientX - x, dy: e.clientY - y};
  }, {signal});
  wrap.addEventListener("pointermove", e => {
    if (drag?.id !== e.pointerId) return;
    x = e.clientX - drag.dx;
    y = e.clientY - drag.dy;
    paint();
  }, {signal});
  wrap.addEventListener("lostpointercapture", () => { drag = null; }, {signal});
  signal.addEventListener("abort", () => {
    delete wrap.dataset.preview;
    wrap.style.removeProperty("--preview-tone");
    wrap.classList.remove("is-zoomed");
    img.style.transform = "";
  });
}

let lightboxRevision = 0;
function portraitQualityInfo(photo, natural, original) {
  const e = photo.extra || {}, request = e.image_request || {}, sizes = e.pixel_sizes || {};
  const dims = pair => pair?.length === 2 ? pair.join(' × ') : '';
  const src = sizes.source || (original || e.cutout_warning ? natural : null);
  const result = sizes.result || (!original && !e.cutout_warning ? natural : null);
  const layout = { center:'中央高背', left:'左高右低', right:'右高左低', wrap:'两侧环抱', steps:'错层叠置' };
  const screen = { green:'绿幕', magenta:'品红幕', blue:'蓝幕', red:'红幕', neutral:'浅灰底', native:'原生透明' };
  const entries = [
    ['请求', [request.resolution, request.quality, request.size].filter(Boolean).join(' · ')],
    ['原图', dims(src)], ['成品', dims(result)],
    ['像素', natural ? `${Math.round(natural[0]*natural[1]/10000)} 万` : ''],
    ['裁剪', ['face','attire','lower'].map((key,i) => sizes.crops?.[key] ? ['头部','服饰','下身'][i]+dims(sizes.crops[key]) : '').filter(Boolean).join(' · ')],
    ['构图', layout[e.layout]], ['指定底色', screen[e.requested_screen]],
    ['去噪', e.timings_seconds?.['去噪'] != null ? `${e.timings_seconds['去噪']} 秒` : ''],
  ].filter(([,v]) => v);
  const [w,h] = String(request.size || '').split('x').map(Number);
  const target = w*h || ({'4K': 8000000, '2K': 3100000}[request.resolution]);
  const warning = src && target && src[0]*src[1] < target*.8;
  return `<details class="portrait-quality"><summary>图片信息 · ${escapeHtml(dims(natural))}</summary>
    <dl>${entries.map(([k,v]) => `<dt>${k}</dt><dd>${escapeHtml(String(v))}</dd>`).join('')}</dl></details>` +
    (warning ? `<p class="portrait-size-notice">返回尺寸 ${escapeHtml(dims(src))}，明显低于请求的 ${escapeHtml(request.resolution || request.size)}，未自动重试。</p>` : '');
}

async function openLightbox(index, original = false) {
  const list = ui.lightboxItems || [];
  if (!list.length) return;
  const idx = (index + list.length) % list.length;
  ui.lightboxIndex = idx;
  const photo = list[idx];
  const box = $("lightbox");
  const img = $("lightbox-img");
  const meta = $("lightbox-meta");
  if (!box || !img || !meta) return;

  previewController?.abort();
  box.classList.remove("hidden");
  img.classList.remove("sw-img-ready");
  img.classList.add("sw-img-loading");
  img.src = _TRANSPARENT_PLACEHOLDER_SRC;
  meta.innerHTML = "";
  const revision = ++lightboxRevision;
  const portrait = photo.mode === "portrait";
  const uncut = portrait && photo.extra?.cutout_warning;
  const source = portrait && photo.extra?.source_backdrop && photo.target_media_id;
  const dataUrl = await loadMediaDataUrl(original && source ? source : photo.media_id, 0);
  if (revision !== lightboxRevision) return;
  if (!dataUrl && original) {
    toast("未找到生图原图。", true);
    return openLightbox(idx);
  }
  if (dataUrl) {
    img.addEventListener("load", () => _markImgReady(img), { once: true });
    img.src = dataUrl;
  }

  const matchedOutfit = photo.outfit_id ? (ui.outfits || []).find((o) => o.id === photo.outfit_id) : null;
  const isCurrentPortrait = Boolean(photo.mode === "portrait" && matchedOutfit && matchedOutfit.tryon_media_id === photo.media_id);
  const portraitApplyBtnHtml =
    photo.mode === "portrait" && photo.outfit_id && !uncut
      ? `<button class="btn btn-sm" style="width:100%;margin-bottom:8px;background:${isCurrentPortrait ? "rgba(215,180,132,0.22)" : "rgba(215,180,132,0.88)"};color:${isCurrentPortrait ? "#e5cca3" : "#1c1917"};border-color:rgba(215,180,132,0.5);" data-select-outfit-portrait="${escapeHtml(photo.id)}" data-outfit-id="${escapeHtml(photo.outfit_id)}" type="button" ${isCurrentPortrait ? "disabled" : ""}>${isCurrentPortrait ? "当前套装使用中" : "设为该套装当前立绘"}</button>`
      : "";

  meta.innerHTML = `
    <p class="eyebrow">${escapeHtml(photoModeLabel(photo.mode))}</p>
    <h3 class="serif-title" style="font-size:24px;color:#faf8f5;">${escapeHtml(photo.outfit_name || "日常摄影作品")}</h3>
    <div class="editorial-badge-group">
      ${renderEditorialBadge("SHOT ON", photo.provider_name || "", { dark: true, accent: true })}
      ${renderEditorialBadge("CAPTURED", formatTime(photo.created_at), { dark: true })}
      ${renderEditorialBadge("LOCATION", photo.location_text || "", { dark: true })}
    </div>
    ${photo.intent ? `<p style="font-size:13px;line-height:1.6;color:#ebe4da;">${escapeHtml(photo.intent)}</p>` : ""}
    <div style="margin-top:6px;">
      ${portrait ? `<div class="preview-controls">
        <div>${[["paper","画报底色"],["grid","棋盘"],["white","白"],["gray","灰"],["black","黑"]].map(([key,label]) => `<button type="button" data-bg="${key}">${label}</button>`).join("")}</div>
        <div><button type="button" data-zoom="out" aria-label="缩小">−</button><button type="button" data-zoom="reset" title="重置缩放">100%</button><button type="button" data-zoom="in" aria-label="放大">＋</button></div>
        <small>滚轮缩放 · 放大后拖动 · 双击复位</small>
      </div>` : ""}
      ${portrait ? `<div data-quality-info></div>` : ""}
      ${portraitApplyBtnHtml}
      ${source ? `<div class="portrait-tools">
        ${uncut ? `<span class="portrait-note">${escapeHtml(uncut)}</span>` : `<button type="button" class="btn btn-sm" data-portrait-source="${original ? "result" : "original"}">${original ? "查看成品" : "查看原图"}</button>`}
        <button type="button" class="btn btn-sm" data-portrait-recut="${escapeHtml(photo.id)}" ${photo.status === "trash" ? "disabled" : ""}>重新抠图</button>
      </div><p class="portrait-note">${original ? "正在预览生图原图。" : ""}按已保存的抠图设置处理，不重新生图。新版需手动设为当前立绘。</p>` : portrait ? `<p class="portrait-note">此版本未保留生图原图，仅可下载成品。</p>` : ""}
      <button class="btn btn-sm" style="width:100%;background:rgba(255,255,255,0.12);color:#faf8f5;border-color:rgba(255,255,255,0.22);" data-dl-media="${escapeHtml(photo.media_id)}" data-dl-name="${escapeHtml((photo.outfit_name || photoModeLabel(photo.mode)) + "_" + String(photo.id || "").slice(0, 6))}" type="button">${portrait && !uncut ? "下载透明立绘" : "下载原图"}</button>
    </div>
    <div style="margin-top:auto;padding-top:16px;border-top:1px solid rgba(255,255,255,0.12);">
      <p style="font-size:11px;color:#b8afa6;margin-bottom:6px;">完整摄影提示词记录</p>
      <p style="font-size:12px;line-height:1.6;color:#dfd8ce;white-space:pre-wrap;">${escapeHtml(photo.prompt_used || "")}</p>
    </div>
  `;
  if (portrait && dataUrl) {
    bindPortraitPreview(img, meta, photo);
    const info = meta.querySelector('[data-quality-info]');
    const update = () => {
      if (revision !== lightboxRevision || !info || img.naturalWidth <= 1) return;
      info.innerHTML = portraitQualityInfo(photo, [img.naturalWidth, img.naturalHeight], original);
    };
    if (img.complete) update();
    else img.addEventListener('load', update, { once: true });
  }
}

function closeLightbox() {
  previewController?.abort();
  ++lightboxRevision;
  const box = $("lightbox");
  if (box) box.classList.add("hidden");
}

function renderPhotoDeckOverlay() {
  let overlay = $("photo-deck-overlay");
  const deck = ui.photoDeck || { open: false, items: [], index: 0 };
  if (!deck.open || !deck.items || !deck.items.length) {
    if (overlay) {
      overlay.classList.add("hidden");
      overlay.dataset.deckSig = "";
    }
    return;
  }
  if (!overlay) {
    overlay = document.createElement("div");
    overlay.id = "photo-deck-overlay";
    overlay.className = "deck-overlay hidden";
    overlay.setAttribute("role", "dialog");
    overlay.setAttribute("aria-modal", "true");
    document.body.appendChild(overlay);
  }
  const total = deck.items.length;
  const idx = ((deck.index % total) + total) % total;
  deck.index = idx;
  const cur = deck.items[idx];
  const deckSig = `${deck.outfitId || ""}|${deck.items.map((x) => x.id).join(",")}`;

  if (overlay.dataset.deckSig !== deckSig) {
    overlay.dataset.deckSig = deckSig;
    const slidesHtml = deck.items
      .map((item, si) => `<div class="deck-slide-card is-hidden-slide" data-slide-idx="${si}" data-deck-jump="${si}" title="${escapeHtml(item.intent || photoModeLabel(item.mode))}">
        <img data-media-id="${escapeHtml(item.media_id)}" data-sw-thumb-px="720" alt="${escapeHtml(item.intent || "实拍卡片")}" />
      </div>`)
      .join("");
    const dotsHtml = deck.items
      .map(
        (item, i) => `<button class="deck-dot-thumb ${i === idx ? "active" : ""}" data-deck-jump="${i}" type="button" title="${escapeHtml(formatTime(item.created_at))}">
          <img data-media-id="${escapeHtml(item.media_id)}" data-sw-thumb-px="120" alt="" />
        </button>`
      )
      .join("");

    overlay.innerHTML = `
      <div class="deck-modal-topbar">
        <div>
          <p class="eyebrow" id="deck-topbar-counter" style="color:#d7b484;margin:0 0 2px;"></p>
          <h3 class="serif-title" id="deck-topbar-title" style="color:#faf8f5;font-size:22px;margin:0;">${escapeHtml(deck.outfitName || "套装历史实拍")}</h3>
        </div>
        <div style="display:flex;align-items:center;gap:10px;">
          <button class="btn btn-sm" id="btn-deck-download" style="background:rgba(255,255,255,0.14);color:#faf8f5;border-color:rgba(255,255,255,0.24);" data-dl-media="${escapeHtml(cur.media_id)}" data-dl-name="${escapeHtml((deck.outfitName || "photo") + "_" + String(cur.id || "").slice(0, 6))}" type="button">下载原图</button>
          <button class="btn btn-sm" style="background:rgba(255,255,255,0.14);color:#faf8f5;border-color:rgba(255,255,255,0.24);" id="btn-deck-close" type="button">关闭 ✕</button>
        </div>
      </div>

      <div class="deck-stage-row">
        ${total > 1 ? `<button class="deck-nav-btn" data-deck-step="-1" type="button" aria-label="上一张">‹</button>` : `<span></span>`}
        <div class="deck-stage">${slidesHtml}</div>
        ${total > 1 ? `<button class="deck-nav-btn" data-deck-step="1" type="button" aria-label="下一张">›</button>` : `<span></span>`}
      </div>

      <div class="deck-caption-bar">
        <div class="deck-caption-text" id="deck-caption-text"></div>
        ${total > 1 ? `<div class="deck-dot-strip">${dotsHtml}</div>` : ""}
      </div>
    `;
    bindLazyImages(overlay);
  }

  overlay.querySelectorAll(".deck-slide-card[data-slide-idx]").forEach((card) => {
    const si = Number(card.getAttribute("data-slide-idx"));
    card.classList.remove("is-active", "is-prev", "is-next", "is-far-left", "is-far-right", "is-hidden-slide");
    if (si === idx) {
      card.classList.add("is-active");
      const img = card.querySelector("img");
      if (img) {
        loadMediaDataUrl(cur.media_id, 0).then((url) => {
          if (url && deck.open && ui.photoDeck.index === idx) img.src = url;
        });
      }
      return;
    }
    let diff = si - idx;
    if (total > 2) {
      if (diff > total / 2) diff -= total;
      if (diff < -total / 2) diff += total;
    }
    if (diff === -1) {
      card.classList.add("is-prev");
    } else if (diff === 1) {
      card.classList.add("is-next");
    } else if (diff < -1) {
      card.classList.add("is-far-left");
    } else if (diff > 1) {
      card.classList.add("is-far-right");
    } else {
      card.classList.add("is-hidden-slide");
    }
  });

  const counterEl = $("deck-topbar-counter");
  if (counterEl) {
    counterEl.textContent = `LOOKBOOK ARCHIVE · ${String(idx + 1).padStart(2, "0")} / ${String(total).padStart(2, "0")}`;
  }
  const dlBtn = $("btn-deck-download");
  if (dlBtn) {
    dlBtn.textContent = cur.mode === "portrait" && !cur.extra?.cutout_warning ? "下载透明立绘" : "下载原图";
    dlBtn.setAttribute("data-dl-media", cur.media_id || "");
    dlBtn.setAttribute("data-dl-name", `${deck.outfitName || "photo"}_${String(cur.id || "").slice(0, 6)}`);
  }
  const capEl = $("deck-caption-text");
  if (capEl) {
    capEl.innerHTML = `
      <span class="tag" style="background:rgba(255,255,255,0.14);color:#f4ede3;border-color:rgba(255,255,255,0.18);">${escapeHtml(photoModeLabel(cur.mode))}</span>
      ${renderEditorialBadge("SHOT ON", cur.provider_name || "", { dark: true, accent: true })}
      ${renderEditorialBadge("CAPTURED", formatTime(cur.created_at), { dark: true })}
      ${renderEditorialBadge("LOCATION", cur.location_text || "", { dark: true })}
      ${cur.intent ? `<span style="color:#faf8f5;font-size:13px;">${escapeHtml(cur.intent)}</span>` : ""}
    `;
  }
  overlay.querySelectorAll(".deck-dot-thumb").forEach((dot, di) => {
    dot.classList.toggle("active", di === idx);
  });
  overlay.classList.remove("hidden");
}

function closePhotoDeck() {
  if (ui.photoDeck) ui.photoDeck.open = false;
  const overlay = $("photo-deck-overlay");
  if (overlay) {
    overlay.classList.add("hidden");
    overlay.dataset.deckSig = "";
  }
}
