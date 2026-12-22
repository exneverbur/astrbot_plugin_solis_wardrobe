/* View 2 (Styling Studio), View 3 (Wardrobe Archive) & View 4 (Photo Journal) */

/* ---------------- View 2: Styling Studio (Focused Composer) ---------------- */

function renderColorFilterBar(activeColor, attrName) {
  const colors = ui.schema.color_families || [];
  if (!colors.length) return "";
  const dots = colors
    .map(
      (c) =>
        `<button class="color-dot-btn ${activeColor === c.key ? "active" : ""}" ${attrName}="${escapeHtml(c.key)}" type="button" style="background:${escapeHtml(c.hex)};" title="${escapeHtml(c.label)}" aria-label="${escapeHtml(c.label)}"></button>`
    )
    .join("");
  return `<div class="color-filter-bar"><button class="color-dot-all ${!activeColor ? "active" : ""}" ${attrName}="" type="button">全部色系</button>${dots}</div>`;
}

function renderAtelierView() {
  const host = $("view-atelier");
  if (!host) return;
  validateComposerLocally();

  const activeSlot = ui.composer.activeDrawerSlot || ((ui.schema.slots && ui.schema.slots[0] && ui.schema.slots[0].key) || "top");
  const activeColor = ui.composer.drawerColorFilter || "";
  const slotGarments = ui.garments.filter((g) => g.slot === activeSlot && (!activeColor || g.color_family === activeColor));
  const selectedIds = ui.composer.slots || {};
  const orderedSlots = _syncSlotOrderWithSlots();

  const slotTabsHtml = (ui.schema.slots || [])
    .map((s) => {
      const selCls = s.key === activeSlot ? "selected" : "";
      const hasCls = selectedIds[s.key] ? "has-item" : "";
      return `<button class="slot-pill ${selCls} ${hasCls}" data-drawer-slot="${s.key}" type="button">${escapeHtml(s.label_zh)}</button>`;
    })
    .join("");

  const drawerCardsHtml = slotGarments.length
    ? slotGarments
        .map((g) => {
          const isActive = selectedIds[g.slot] === g.id;
          const isLocked = g.ownership_status === "locked";
          return `
            <div class="mini-garment-card ${isActive ? "active" : ""} ${isLocked ? "locked" : ""}" draggable="true" data-drag-garment-id="${escapeHtml(g.id)}" data-drag-garment-slot="${escapeHtml(g.slot)}" data-pick-garment="${escapeHtml(g.id)}" data-pick-slot="${escapeHtml(g.slot)}">
              <div class="mini-thumb-box">
                <img data-media-id="${escapeHtml(g.media_id)}" data-sw-thumb-px="320" alt="${escapeHtml(g.name)}" />
              </div>
              <div class="mini-garment-meta">
                <div class="mini-garment-name" title="${escapeHtml(g.name)}">${g.dominant_hex ? `<span class="garment-color-chip" style="background:${escapeHtml(g.dominant_hex)};"></span>` : ""}${escapeHtml(g.name)}</div>
                <div class="mini-garment-sub">${escapeHtml(sceneLabel(g.scene_type))} · ${escapeHtml(climateLabelFromRange(g.temp_min, g.temp_max))}${isLocked ? " · 未解锁" : ""}</div>
              </div>
            </div>`;
        })
        .join("")
    : `<div class="stage-placeholder" style="grid-column: 1 / -1;"><p>「${escapeHtml(slotLabel(activeSlot))}」分类下尚无单品，可前往衣橱典藏添加。</p></div>`;

  const selectedChipsHtml = orderedSlots
    .map((slot) => {
      const gid = selectedIds[slot];
      const g = garmentById(gid);
      if (!g) return "";
      return `<span class="piece-chip"><strong>${escapeHtml(slotLabel(slot))}</strong> · ${escapeHtml(g.name)} <button type="button" data-remove-slot="${escapeHtml(slot)}" aria-label="移除">✕</button></span>`;
    })
    .join("");

  const boardTilesHtml = orderedSlots
    .map((slotKey) => {
      const g = garmentById(selectedIds[slotKey]);
      if (!g) return "";
      return `
        <div class="board-tile" draggable="true" data-board-slot="${escapeHtml(slotKey)}" data-drag-board-slot="${escapeHtml(slotKey)}">
          <div class="board-tile-top">
            <span class="board-slot-badge">${escapeHtml(slotLabel(slotKey))}</span>
            <button class="board-remove-btn" type="button" data-remove-slot="${escapeHtml(slotKey)}" aria-label="移出画板">✕</button>
          </div>
          <div class="board-tile-media">
            <img data-media-id="${escapeHtml(g.media_id)}" data-sw-thumb-px="320" alt="${escapeHtml(g.name)}" />
          </div>
          <div class="board-tile-name" title="${escapeHtml(g.name)}">${escapeHtml(g.name)}</div>
        </div>`;
    })
    .join("");

  const stageView = ui.composer.stageView || "board";
  let stageImageHtml = "";
  if (stageView === "board") {
    stageImageHtml = `
      <div class="drag-board-wrap">
        <div class="drag-board-head">
          <div>
            <p class="eyebrow">INTERACTIVE COLLAGE BOARD</p>
            <h4 class="serif-title" style="font-size:18px;margin-top:2px;">动态拼图交互画板</h4>
          </div>
          <span class="field-hint">支持由左侧拖入单品置入对应位置，或拖拽卡片调整拼图次序</span>
        </div>
        <div class="drag-board-grid">
          ${boardTilesHtml}
          <div class="board-tile empty-drop-tile" data-board-drop-append="1">
            <div>
              <p class="eyebrow" style="margin-bottom:4px;">DROP ZONE</p>
              <p style="font-size:12px;">${orderedSlots.length ? "拖入单品追加至拼图末端" : "由左侧单品卡片拖拽至此，即可开始交互式拼板排布"}</p>
            </div>
          </div>
        </div>
      </div>`;
  } else if (stageView === "tryon" && ui.composer.tryonMediaId) {
    stageImageHtml = `<img id="stage-preview-img" data-media-id="${escapeHtml(ui.composer.tryonMediaId)}" data-sw-thumb-px="0" alt="试穿定妆照预览" />`;
  } else if (ui.composer.collageDataUrl) {
    stageImageHtml = `<img id="stage-preview-img" src="${ui.composer.collageDataUrl}" alt="动态穿搭参考板预览" />`;
  } else if (ui.composer.collageMediaId) {
    stageImageHtml = `<img id="stage-preview-img" data-media-id="${escapeHtml(ui.composer.collageMediaId)}" data-sw-thumb-px="0" alt="动态穿搭参考板" />`;
  } else {
    stageImageHtml = `<div class="stage-placeholder">
      <p class="eyebrow">STYLING CANVAS</p>
      <p>自左侧挑选或拖入单品以构成完整穿搭。代码引擎将实时排版并生成双语参考板，供摄影功能直接引用。</p>
    </div>`;
  }

  const seasonChecks = (ui.schema.seasons || [])
    .map((se) => {
      const checked = (ui.composer.seasons || []).includes(se.key) ? "checked" : "";
      return `<label style="display:inline-flex;align-items:center;gap:4px;margin-right:10px;font-size:12px;">
        <input type="checkbox" class="comp-season" value="${escapeHtml(se.key)}" ${checked} /> ${escapeHtml(se.label)}
      </label>`;
    })
    .join("");

  const refOptions = (ui.schema.ref_modes || [])
    .map((rm) => `<option value="${escapeHtml(rm.key)}" ${ui.composer.ref_mode === rm.key ? "selected" : ""}>${escapeHtml(rm.label)}</option>`)
    .join("");

  const sceneOptions = (ui.schema.scene_types || [])
    .map((sc) => `<option value="${escapeHtml(sc.key)}" ${ui.composer.scene_type === sc.key ? "selected" : ""}>${escapeHtml(sc.label)}</option>`)
    .join("");
  const currentClimateBand = climateBandFromRange(ui.composer.temp_min, ui.composer.temp_max);
  const climateOptions = (ui.schema.climate_bands || [])
    .map((cb) => `<option value="${escapeHtml(cb.key)}" ${currentClimateBand === cb.key ? "selected" : ""}>${escapeHtml(cb.label)}</option>`)
    .join("");

  host.innerHTML = `
    <div class="editorial-header">
      <div>
        <p class="eyebrow">NO. 02 · STYLING STUDIO</p>
        <h2>搭配工坊</h2>
        <p class="editorial-lead">自由点选分部位单品形成完整穿搭，实时校验并生成拼图参考板与全身试穿定妆照。</p>
      </div>
      <div class="header-actions">
        <button class="btn" id="btn-open-outfit-studio" type="button">整套拆解 / 生成</button>
        <button class="btn" id="btn-new-outfit-reset" type="button">新建空白搭配</button>
      </div>
    </div>

    <div class="atelier-grid">
      <aside class="studio-panel">
        <p class="eyebrow">GARMENT SELECTOR</p>
        <h3 class="serif-title" style="font-size:20px;margin-bottom:12px;">分部位选取单品</h3>
        <div class="slot-pills">${slotTabsHtml}</div>
        <div style="margin-bottom:12px;">${renderColorFilterBar(activeColor, "data-drawer-color")}</div>
        <div class="drawer-garment-list">${drawerCardsHtml}</div>
      </aside>

      <div class="lookbook-stage">
        <div class="stage-toolbar">
          <div class="segmented">
            <button class="seg-btn ${stageView === "board" ? "active" : ""}" data-stage-view="board" type="button">交互拼图画板</button>
            <button class="seg-btn ${stageView === "collage" ? "active" : ""}" data-stage-view="collage" type="button">动态拼图参考板</button>
            <button class="seg-btn ${stageView === "tryon" ? "active" : ""}" data-stage-view="tryon" type="button">AI 试穿定妆照</button>
          </div>
          <div class="header-actions">
            <button class="btn btn-sm" id="btn-refresh-collage" type="button" ${ui.composer.valid ? "" : "disabled"}>预览成片拼图</button>
            <button class="btn btn-sm btn-accent" id="btn-gen-tryon" type="button" ${ui.composer.id ? "" : "disabled"}>生成试穿照</button>
          </div>
        </div>

        <div class="stage-canvas-frame">${stageImageHtml}</div>

        <div class="validity-banner ${ui.composer.valid ? "validity-ok" : "validity-warn"}">
          <span>${escapeHtml(ui.composer.validityText)}</span>
          <span class="tabular">${Object.keys(selectedIds).length} 件单品</span>
        </div>

        <div class="selected-chips">${selectedChipsHtml || '<span class="field-hint">尚未入选任何单品。</span>'}</div>

        <div class="quick-shoot-bar">
          <span class="field-hint" style="align-self:center;margin-right:auto;">实景试拍当前穿着：</span>
          <button class="btn btn-sm" data-quick-shoot="selfie" type="button">自拍试拍</button>
          <button class="btn btn-sm" data-quick-shoot="leg_photo" type="button">腿照试拍</button>
          <button class="btn btn-sm" data-quick-shoot="take_photo" type="button">随手拍试拍</button>
        </div>
      </div>

      <aside class="studio-panel">
        <div style="display:flex;align-items:center;justify-content:space-between;gap:10px;margin-bottom:14px;">
          <div>
            <p class="eyebrow">OUTFIT ARCHIVE</p>
            <h3 class="serif-title" style="font-size:20px;margin:0;">套装命名与保存</h3>
          </div>
          <button class="btn btn-sm btn-accent" id="btn-comp-infer-meta" type="button" ${ui.composer.valid ? "" : "disabled"} title="调用多模态视觉模型分析当前拼图与单品并自动填写名称、描述与穿搭参数">视觉自动填写</button>
        </div>

        <div class="field-group">
          <label class="field-label" for="comp-name">套装名称</label>
          <input id="comp-name" type="text" value="${escapeHtml(ui.composer.name)}" placeholder="例如：秋日书阁学院套装" />
        </div>
        <div class="field-group">
          <label class="field-label" for="comp-desc">穿搭叙事描述</label>
          <textarea id="comp-desc" rows="3" placeholder="简述版型、配色与氛围，可点击上方视觉自动填写。">${escapeHtml(ui.composer.description)}</textarea>
        </div>

        <div class="atelier-params-box">
          <p class="atelier-params-title">套装属性与推荐参数</p>
          <div class="field-group">
            <label class="field-label" for="comp-scene">适用场景属性</label>
            <select id="comp-scene">${sceneOptions}</select>
          </div>
          <div class="field-group">
            <label class="field-label" for="comp-climate">适用季节与体感</label>
            <div>${seasonChecks}</div>
            <select id="comp-climate" style="margin-top:8px;">${climateOptions}</select>
          </div>
          <div class="field-group">
            <label class="field-label" for="comp-ref-mode">摄影参考图策略</label>
            <select id="comp-ref-mode">${refOptions}</select>
          </div>
          <div class="field-group" style="margin-bottom:0;">
            <label class="check-row">
              <input id="comp-daily-pool" type="checkbox" ${ui.composer.in_daily_pool ? "checked" : ""} />
              <span>纳入每日推荐候选池</span>
            </label>
          </div>
        </div>

        <div style="display:flex;flex-direction:column;gap:10px;">
          <button class="btn btn-primary" id="btn-save-outfit" type="button" ${ui.composer.valid ? "" : "disabled"}>
            ${ui.composer.id ? "保存对套装的修订" : "保存为正式套装"}
          </button>
          <button class="btn btn-accent" id="btn-wear-current" type="button" ${ui.composer.valid ? "" : "disabled"}>
            保存并设为今日穿搭
          </button>
        </div>
      </aside>
    </div>
  `;
  bindLazyImages(host);
}

/* ---------------- View 3: Wardrobe Archive ---------------- */

function renderWardrobeView() {
  const host = $("view-wardrobe");
  if (!host) return;
  const wf = ui.wardrobeFilter;
  const filtered = ui.garments.filter((g) => {
    if (wf.slot && g.slot !== wf.slot) return false;
    if (wf.scene_type && g.scene_type !== wf.scene_type) return false;
    if (wf.color_family && g.color_family !== wf.color_family) return false;
    if (wf.season && Array.isArray(g.seasons) && wf.seasons.length && !g.seasons.includes(wf.season)) return false;
    if (wf.q) {
      const q = wf.q.toLowerCase();
      const hay = `${g.name} ${g.description} ${(g.style_tags || []).join(" ")}`.toLowerCase();
      if (!hay.includes(q)) return false;
    }
    return true;
  });

  const slotOpts = `<option value="">全部服装部位</option>` + (ui.schema.slots || [])
    .map((s) => `<option value="${escapeHtml(s.key)}" ${wf.slot === s.key ? "selected" : ""}>${escapeHtml(s.label_zh)}</option>`)
    .join("");
  const sceneOpts = `<option value="">全部场景属性</option>` + (ui.schema.scene_types || [])
    .map((sc) => `<option value="${escapeHtml(sc.key)}" ${wf.scene_type === sc.key ? "selected" : ""}>${escapeHtml(sc.label)}</option>`)
    .join("");
  const seasonOpts = `<option value="">全部季节</option>` + (ui.schema.seasons || [])
    .map((se) => `<option value="${escapeHtml(se.key)}" ${wf.season === se.key ? "selected" : ""}>${escapeHtml(se.label)}</option>`)
    .join("");

  const showAuthor = shouldShowAuthorBadge();
  const batch = ui.wardrobeBatch || { active: false, selectedIds: [] };
  const selectedSet = new Set(batch.selectedIds || []);
  const selCount = selectedSet.size;
  const wSize = Math.max(1, Number(ui.wardrobePageSize || 24));
  const wPages = Math.max(1, Math.ceil(filtered.length / wSize));
  ui.wardrobePage = Math.max(1, Math.min(wPages, Number(ui.wardrobePage || 1)));
  const pageItems = filtered.slice((ui.wardrobePage - 1) * wSize, ui.wardrobePage * wSize);

  const cardsHtml = pageItems.length
    ? pageItems
        .map((g, idx) => {
          const isSelected = batch.active && selectedSet.has(g.id);
          const giftBadge = !batch.active && g.gifted_by ? `<span class="corner-badge-right">赠礼 · ${escapeHtml(g.gifted_by)}</span>` : "";
          const batchCheckHtml = batch.active
            ? `<span class="garment-batch-check ${isSelected ? "checked" : ""}" aria-hidden="true">${isSelected ? "✓" : ""}</span>`
            : "";
          const authorName = resolveGarmentAuthor(g);
          const isImported = Boolean(g.author_name && g.source === "card_import");
          const authorBadgeHtml =
            showAuthor && authorName
              ? `<span class="garment-author-badge ${isImported ? "is-imported" : ""}" title="${isImported ? "导入自创作者" : "当前作者署名"}">${escapeHtml(authorName)}</span>`
              : "";
          return `
            <article class="garment-card ${batch.active ? "is-batch-mode" : ""} ${isSelected ? "is-batch-selected" : ""}" ${batch.active ? `data-batch-toggle="${escapeHtml(g.id)}"` : ""} style="--stagger-i:${idx % 12};">
              <div class="card-media-box">
                <span class="corner-badge">${escapeHtml(slotBadge(g.slot))}</span>
                ${batchCheckHtml}
                ${giftBadge}
                ${authorBadgeHtml}
                <img data-media-id="${escapeHtml(g.media_id)}" data-sw-thumb-px="480" alt="${escapeHtml(g.name)}" />
              </div>
              <div class="card-body">
                <h3 class="card-title">${g.dominant_hex ? `<span class="garment-color-chip" style="background:${escapeHtml(g.dominant_hex)};"></span>` : ""}${escapeHtml(g.name)}</h3>
                <p class="field-hint">${escapeHtml(sceneLabel(g.scene_type))} · ${escapeHtml(climateLabelFromRange(g.temp_min, g.temp_max))}</p>
                ${
                  batch.active
                    ? `<div class="card-actions"><span class="field-hint" style="margin:0;">${isSelected ? "已勾选（点击取消）" : "点击卡片勾选该单品"}</span></div>`
                    : `<div class="card-actions">
                         <button class="btn btn-sm btn-ghost" data-use-in-atelier="${escapeHtml(g.id)}" type="button">加入搭配</button>
                         <button class="btn btn-sm btn-ghost" data-open-card-studio="garment" data-card-target-id="${escapeHtml(g.id)}" type="button">装扮卡</button>
                         ${g.source_media_id ? `<button class="btn btn-sm btn-ghost" data-refine-garment="${escapeHtml(g.id)}" type="button" title="按原图单独重提以提升清晰度">精修</button>` : ""}
                         <button class="btn btn-sm btn-ghost" data-edit-garment="${escapeHtml(g.id)}" type="button">编辑</button>
                         <button class="btn btn-sm btn-ghost" style="color:var(--accent-crimson);" data-del-garment="${escapeHtml(g.id)}" type="button">移除</button>
                       </div>`
                }
              </div>
            </article>`;
        })
        .join("")
    : `<div class="studio-panel" style="grid-column:1 / -1;text-align:center;padding:48px;">
         <p class="eyebrow">EMPTY ARCHIVE</p>
         <h3 class="serif-title" style="font-size:24px;margin-bottom:8px;">衣橱尚无符合条件的单品</h3>
         <p class="field-hint" style="margin-bottom:20px;">可导入内置初始示例衣橱，或通过原图提取与文本生成录入全新单品。</p>
         <button class="btn btn-primary" id="btn-empty-init-starter" type="button">装载内置示例衣橱</button>
       </div>`;

  const batchMenuItems = batch.active
    ? `
        <div class="io-dropdown-label">已选 ${selCount} 件单品</div>
        <button class="io-dropdown-item" id="btn-batch-select-all" type="button" role="menuitem">全选当前筛选（${filtered.length} 件）</button>
        <button class="io-dropdown-item" id="btn-batch-clear-sel" type="button" role="menuitem" ${selCount ? "" : "disabled"}>清空勾选</button>
        <div class="io-dropdown-sep"></div>
        <button class="io-dropdown-item" id="btn-batch-edit-open" type="button" role="menuitem" ${selCount ? "" : "disabled"}>批量修改场景 / 季节 / 温区…</button>
        <button class="io-dropdown-item" id="btn-batch-delete" type="button" role="menuitem" style="color:var(--accent-crimson);" ${selCount ? "" : "disabled"}>批量移出衣橱（删除已选）</button>
        <div class="io-dropdown-sep"></div>
        <button class="io-dropdown-item" id="btn-batch-exit" type="button" role="menuitem">退出多选模式</button>
      `
    : `
        <div class="io-dropdown-label">衣橱批量与结构管理</div>
        <button class="io-dropdown-item" id="btn-batch-enter" type="button" role="menuitem">开启单品多选批量操作</button>
        <div class="io-dropdown-sep"></div>
        <button class="io-dropdown-item" id="btn-open-slots-modal" type="button" role="menuitem">配置服装部位与拼图次序</button>
      `;

  host.innerHTML = `
    <div class="editorial-header">
      <div>
        <p class="eyebrow">NO. 03 · WARDROBE ARCHIVE</p>
        <h2>衣橱典藏</h2>
        <p class="editorial-lead">管理各部位服装单品图，支持人物照自动提取、文本生成、批量编辑与装扮卡交换。</p>
      </div>
      <div class="header-actions">
        <button class="btn" id="btn-open-outfit-studio" type="button">整套拆解 / 生成</button>
        <div class="io-dropdown-wrap">
          <button class="btn ${batch.active ? "btn-accent" : ""}" id="btn-batch-menu-toggle" type="button" aria-haspopup="menu" aria-expanded="false">${batch.active ? `批量操作（${selCount}）▾` : "批量管理 ▾"}</button>
          <div class="io-dropdown-menu hidden" id="batch-dropdown-menu" role="menu">${batchMenuItems}</div>
        </div>
        <div class="io-dropdown-wrap">
          <button class="btn" id="btn-io-menu-toggle" type="button" aria-haspopup="menu" aria-expanded="false">导入 / 导出 ▾</button>
          <div class="io-dropdown-menu hidden" id="io-dropdown-menu" role="menu">
            <div class="io-dropdown-label">导入</div>
            <button class="io-dropdown-item" id="btn-import-card" type="button" role="menuitem">导入装扮卡 / 套装卡（.png）</button>
            <button class="io-dropdown-item" id="btn-import-pack" type="button" role="menuitem">导入服装包（.zip）</button>
            <button class="io-dropdown-item" id="btn-init-starter" type="button" role="menuitem">装载内置示例衣橱</button>
            <div class="io-dropdown-sep"></div>
            <div class="io-dropdown-label">导出</div>
            <button class="io-dropdown-item" id="btn-export-pack" type="button" role="menuitem">导出全部服装包（.zip）</button>
          </div>
        </div>
        <button class="btn btn-primary" id="btn-open-add-garment" type="button">新增单品</button>
      </div>
    </div>

    <div class="filter-bar">
      <div class="search-wrap"><input id="wf-q" type="text" value="${escapeHtml(wf.q)}" placeholder="检索单品名称或标签…" /></div>
      <div style="width:165px;"><select id="wf-slot">${slotOpts}</select></div>
      <div style="width:145px;"><select id="wf-scene">${sceneOpts}</select></div>
      <div style="width:125px;"><select id="wf-season">${seasonOpts}</select></div>
      <label class="check-row" style="margin:0;white-space:nowrap;font-size:12px;">
        <input id="wf-show-author-badge" type="checkbox" ${showAuthor ? "checked" : ""} />
        <span>显示作者徽章</span>
      </label>
      <span class="field-hint tabular">共 ${filtered.length} 件</span>
      <div style="width:100%;padding-top:4px;">${renderColorFilterBar(wf.color_family || "", "data-wardrobe-color")}</div>
    </div>

    <div class="editorial-grid">${cardsHtml}</div>
    ${renderPagerBar("wardrobe", ui.wardrobePage, wSize, filtered.length)}
  `;
  bindLazyImages(host);
}

/* ---------------- View 4: Photo Journal ---------------- */

function renderJournalView() {
  const host = $("view-journal");
  if (!host) return;
  const jf = ui.journalFilter;
  const curTab = ui.journalTab === "archived" ? "archived" : "active";
  const counts = ui.photoCounts || { active: 0, archived: 0 };
  const retentionDays = Number((((ui.settings || {}).runtime || {}).archive_retention_days) || 14);
  const jSize = Math.max(1, Number(ui.journalPageSize || 24));
  const filtered = Array.isArray(ui.journalPhotos) ? ui.journalPhotos : [];
  const totalCount = Number(ui.journalTotal || filtered.length || 0);

  const modeOpts = `<option value="">全部摄影模式</option>`
    + `<option value="portrait" ${jf.mode === "portrait" ? "selected" : ""}>套装立绘</option>`
    + Object.entries(ui.schema.photo_modes || {})
    .map(([k, v]) => `<option value="${escapeHtml(k)}" ${jf.mode === k ? "selected" : ""}>${escapeHtml(v.label)}</option>`)
    .join("");
  const outfitOpts = `<option value="">全部关联穿搭</option>` + ui.outfits
    .map((o) => `<option value="${escapeHtml(o.id)}" ${jf.outfit_id === o.id ? "selected" : ""}>${escapeHtml(o.name)}</option>`)
    .join("");

  const remainDaysText = (p) => {
    const baseTs = Number(p.archived_at || p.created_at || 0);
    if (!baseTs) return `${retentionDays} 天后清理`;
    const elapsedDays = Math.max(0, (Date.now() / 1000 - baseTs) / 86400);
    const left = Math.max(0, Math.ceil(retentionDays - elapsedDays));
    return left <= 0 ? "即将自动清理" : `剩余 ${left} 天清理`;
  };

  const gridHtml = filtered.length
    ? filtered
        .map((p, idx) => `
          <article class="photo-card" style="--stagger-i:${idx % 12};">
            <div class="card-media-box" data-open-photo="${idx}" style="cursor:pointer;">
              <span class="corner-badge">${escapeHtml(photoModeLabel(p.mode))}</span>
              <img data-media-id="${escapeHtml(p.media_id)}" data-sw-thumb-px="520" alt="${escapeHtml(p.intent || "影像记录")}" />
            </div>
            <div class="card-body">
              <div class="meta-label tabular" style="display:flex;justify-content:space-between;gap:6px;align-items:center;">
                <span>${escapeHtml(formatTime(p.created_at))}</span>
                ${curTab !== "active" ? `<span class="tag">${escapeHtml(remainDaysText(p))}</span>` : ""}
              </div>
              <h3 class="card-title" style="font-size:17px;">${escapeHtml(p.outfit_name || "日常摄影")}</h3>
              ${p.provider_name ? `<div style="margin-bottom:8px;">${renderEditorialBadge("SHOT ON", p.provider_name, { accent: true, title: `生成模型：${p.provider_name}` })}</div>` : ""}
              <div class="card-actions">
                ${curTab === "active"
                  ? `${p.mode === "portrait" && p.outfit_id
                      ? (() => {
                          const mo = (ui.outfits || []).find((o) => o.id === p.outfit_id);
                          const isCur = Boolean(mo && mo.tryon_media_id === p.media_id);
                          return `<button class="btn btn-sm ${isCur ? "btn-ghost" : "btn-accent"}" data-select-outfit-portrait="${escapeHtml(p.id)}" data-outfit-id="${escapeHtml(p.outfit_id)}" type="button" ${isCur ? "disabled" : ""}>${isCur ? "当前立绘" : "设为立绘"}</button>`;
                        })()
                      : ""}
                     <button class="btn btn-sm btn-ghost" data-open-photo="${idx}" type="button">精览详情</button>
                     <button class="btn btn-sm btn-ghost" data-dl-media="${escapeHtml(p.media_id)}" data-dl-name="${escapeHtml((p.outfit_name || photoModeLabel(p.mode)) + "_" + String(p.id || "").slice(0, 6))}" type="button">下载原图</button>
                     <button class="btn btn-sm btn-ghost" style="color:var(--accent-crimson);" data-del-photo="${escapeHtml(p.id)}" type="button">删除</button>`
                  : `<button class="btn btn-sm btn-ghost" data-restore-photo="${escapeHtml(p.id)}" type="button">恢复作品</button>
                     <button class="btn btn-sm btn-ghost" data-dl-media="${escapeHtml(p.media_id)}" data-dl-name="${escapeHtml((p.outfit_name || photoModeLabel(p.mode)) + "_" + String(p.id || "").slice(0, 6))}" type="button">下载</button>
                     <button class="btn btn-sm btn-ghost" style="color:var(--accent-crimson);" data-purge-photo="${escapeHtml(p.id)}" type="button">彻底删除</button>`}
              </div>
            </div>
          </article>`)
        .join("")
    : `<div class="studio-panel" style="grid-column:1 / -1;text-align:center;padding:48px;">
         <p class="eyebrow">${curTab === "active" ? "EMPTY JOURNAL" : "EMPTY ARCHIVE"}</p>
         <h3 class="serif-title" style="font-size:24px;margin-bottom:8px;">${curTab === "active" ? "影像志尚无成片记录" : "归档箱为空"}</h3>
         <p class="field-hint">${curTab === "active" ? "在对话或工作台试拍后，摄影作品将自动归档于此。" : `超出留存上限自动移入或手动删除的作品将保留 ${retentionDays} 天后自动彻底清理，释放本地磁盘空间。`}</p>
       </div>`;

  ui.lightboxItems = filtered;

  const archiveBanner = curTab !== "active"
    ? `<div class="journal-archive-banner">
         <span class="field-hint" style="margin:0;">手动删除与超出留存上限（默认 ${Number((((ui.settings || {}).runtime || {}).max_photos) || 500)} 张）的作品统一存放在此；保留 ${retentionDays} 天后自动彻底删除本地原图与缩略图缓存。</span>
         ${filtered.length ? `<button class="btn btn-sm btn-danger" data-purge-status="archived" type="button">立即清空全部归档并释放空间</button>` : ""}
       </div>`
    : "";

  host.innerHTML = `
    <div class="editorial-header">
      <div>
        <p class="eyebrow">NO. 04 · PHOTO JOURNAL</p>
        <h2>影像志</h2>
        <p class="editorial-lead">按时间回溯所有摄影成片，点击卡片可全屏精览并查看完整提示词档案。</p>
      </div>
      <div class="segmented">
        <button class="seg-btn ${curTab === "active" ? "active" : ""}" data-journal-tab="active" type="button">影像作品（${counts.active ?? (curTab === "active" ? ui.photos.length : 0)}）</button>
        <button class="seg-btn ${curTab === "archived" ? "active" : ""}" data-journal-tab="archived" type="button">归档（${counts.archived ?? 0}）</button>
      </div>
    </div>

    ${archiveBanner}

    <div class="filter-bar">
      <div style="width:180px;"><select id="jf-mode">${modeOpts}</select></div>
      <div style="width:220px;"><select id="jf-outfit">${outfitOpts}</select></div>
      <span class="field-hint tabular">本页 ${filtered.length} 幅 / 共 ${totalCount} 幅</span>
    </div>

    <div class="editorial-grid">${gridHtml}</div>
    ${renderPagerBar("journal", ui.journalPage, jSize, totalCount)}
  `;
  bindLazyImages(host);
}

