/* View 5 (Settings Summary) & Focused Studio Modals */

/* ---------------- View 5: Settings Summary Cards + Focused Edit Modals ---------------- */

function _protocolLabel(proto) {
  const map = {
    openai_chat_image: "OpenAI Chat 多模态出图",
    openai_images: "OpenAI Images 标准接口",
    gemini_native: "Google Gemini 原生转发",
  };
  return map[proto] || proto || "未设定";
}

function renderSettingsView() {
  const host = $("view-settings");
  if (!host) return;
  const p = ui.profile || {};
  const s = ui.settings || {};
  const photoCfg = (s.providers || {}).photo || {};
  const photoPool = Array.isArray((s.providers || {}).photo_pool) && (s.providers || {}).photo_pool.length
    ? (s.providers || {}).photo_pool
    : [photoCfg];
  const enabledPoolCount = photoPool.filter((x) => x && x.enabled !== false).length;
  const visionCfg = (s.providers || {}).vision || {};
  const dailyCfg = s.daily_outfit || {};
  const solisCfg = s.solis_sync || {};
  const runtimeCfg = s.runtime || {};
  const linked = Boolean(ui.solis && ui.solis.linked);

  let visionSummary = "尚未配置（须单独指定）";
  if ((visionCfg.source || "astrbot") === "astrbot") {
    visionSummary = visionCfg.astrbot_provider_id
      ? `AstrBot · ${visionCfg.astrbot_provider_id}`
      : "尚未指定 AstrBot 供应商";
  } else if (visionCfg.model) {
    visionSummary = `自定义 · ${visionCfg.model}`;
  }

  const primaryThumb = p.primary_ref_media_id
    ? `<img data-media-id="${escapeHtml(p.primary_ref_media_id)}" data-sw-thumb-px="180" data-zoom-media="${escapeHtml(p.primary_ref_media_id)}" title="点击放大查看人物参考图" style="width:52px;height:64px;object-fit:cover;border-radius:6px;border:1px solid var(--hairline);" alt="主参考图" />`
    : "";

  const enabledPresetNames = Object.entries((s.photo_presets || ui.schema.photo_modes || {}))
    .filter(([, v]) => v && v.enabled !== false)
    .map(([k, v]) => v.label || (ui.schema.photo_modes[k] || {}).label || k);

  host.innerHTML = `
    <div class="editorial-header">
      <div>
        <p class="eyebrow">NO. 05 · SYSTEM OVERVIEW</p>
        <h2>系统配置</h2>
        <p class="editorial-lead">总览核心运行参数，点击对应卡片操作按钮即可打开专注编辑窗口进行精细调整。</p>
      </div>
    </div>

    <div class="settings-summary-grid">
      <!-- Summary Card 1: Persona -->
      <section class="summary-card" id="card-sum-profile">
        <div style="display:flex;justify-content:space-between;align-items:flex-start;gap:14px;">
          <div>
            <p class="eyebrow">01 · CHARACTER IDENTITY</p>
            <h3 class="serif-title" style="font-size:23px;">人物形象基准</h3>
          </div>
          ${primaryThumb}
        </div>
        <div class="summary-kv-list">
          <div class="summary-kv-row"><span class="summary-kv-key">档案名称</span><span class="summary-kv-val">${escapeHtml(p.name || "默认形象档案")}（共 ${(ui.profiles || [p]).length} 套）</span></div>
          <div class="summary-kv-row"><span class="summary-kv-key">画风与性别</span><span class="summary-kv-val">${p.art_style === "realistic" ? "三次元写实" : "二次元插画"} · ${p.gender === "male" ? "成年男性" : "成年女性"}</span></div>
          <div class="summary-kv-row"><span class="summary-kv-key">参考图片</span><span class="summary-kv-val tabular">${(p.ref_media_ids || []).length} 张</span></div>
          <div class="summary-kv-row"><span class="summary-kv-key">外貌设定</span><span class="summary-kv-val" title="${escapeHtml(p.appearance_text || "")}">${escapeHtml(p.appearance_text || "尚未填写")}</span></div>
        </div>
        <div class="summary-actions">
          <button class="btn btn-primary" id="btn-open-profile-modal" type="button">管理与切换形象档案</button>
        </div>
      </section>

      <!-- Summary Card 2: Providers -->
      <section class="summary-card" id="card-sum-providers">
        <div>
          <p class="eyebrow">02 · IMAGE PROVIDERS</p>
          <h3 class="serif-title" style="font-size:23px;">生图与视觉供应商</h3>
        </div>
        <div class="summary-kv-list">
          <div class="summary-kv-row"><span class="summary-kv-key">优先摄影模型</span><span class="summary-kv-val">${photoCfg.model ? renderEditorialBadge("ENGINE", photoCfg.model, { accent: true }) : "尚未指定"}</span></div>
          <div class="summary-kv-row"><span class="summary-kv-key">生图池规模</span><span class="summary-kv-val">${escapeHtml(_protocolLabel(photoCfg.protocol))} · 启用 ${enabledPoolCount}/${photoPool.length} 路</span></div>
          <div class="summary-kv-row"><span class="summary-kv-key">多模态视觉模型</span><span class="summary-kv-val" style="${visionSummary.includes("尚未") ? "color:var(--accent-crimson);" : ""}">${visionSummary.includes("尚未") ? escapeHtml(visionSummary) : renderEditorialBadge("VISION", visionSummary)}</span></div>
          <div class="summary-kv-row"><span class="summary-kv-key">主接口密钥</span><span class="summary-kv-val">${photoCfg.api_key_configured ? escapeHtml(photoCfg.api_key_masked || "已配置") : "未配置"}</span></div>
        </div>
        <div class="summary-actions">
          <button class="btn btn-primary" id="btn-open-providers-modal" type="button">配置供应商</button>
          <button class="btn" id="btn-quick-test-prov" type="button">测试连通性</button>
        </div>
      </section>

      <!-- Summary Card 3: Presets & Studio Bench -->
      <section class="summary-card" id="card-sum-presets">
        <div>
          <p class="eyebrow">03 · PRESETS &amp; STUDIO</p>
          <h3 class="serif-title" style="font-size:23px;">摄影预设与实景试拍</h3>
        </div>
        <div class="summary-kv-list">
          <div class="summary-kv-row"><span class="summary-kv-key">摄影模式</span><span class="summary-kv-val">${escapeHtml(enabledPresetNames.join(" · ") || "全部已停用")}</span></div>
          <div class="summary-kv-row"><span class="summary-kv-key">默认提衣模式</span><span class="summary-kv-val">纯中性灰底棚拍平铺</span></div>
          <div class="summary-kv-row"><span class="summary-kv-key">相册存档</span><span class="summary-kv-val tabular">${ui.stats ? ui.stats.photos : 0} 幅作品</span></div>
        </div>
        <div class="summary-actions">
          <button class="btn btn-primary" id="btn-open-presets-modal" type="button">编辑提示词模板</button>
          <button class="btn btn-accent" id="btn-open-test-shoot-modal" type="button">打开实景试拍台</button>
        </div>
      </section>

      <!-- Summary Card 4: Daily Policy, SOLIS Sync & Security -->
      <section class="summary-card" id="card-sum-policy">
        <div style="display:flex;justify-content:space-between;align-items:center;">
          <div>
            <p class="eyebrow">04 · POLICY &amp; SECURITY</p>
            <h3 class="serif-title" style="font-size:23px;">日常策略、联动与安全</h3>
          </div>
          <span class="status-pill ${linked ? "status-linked" : "status-muted"}">${linked ? "SOLIS 已联动" : "独立模式"}</span>
        </div>
        <div class="summary-kv-list">
          <div class="summary-kv-row"><span class="summary-kv-key">每日穿搭触发</span><span class="summary-kv-val">${dailyCfg.trigger_mode === "scheduled" ? `定时 ${dailyCfg.schedule_time || "07:30"}` : "手动 / SOLIS 日程管理"}</span></div>
          <div class="summary-kv-row"><span class="summary-kv-key">衣橱不足兜底</span><span class="summary-kv-val">${dailyCfg.auto_generate_when_empty !== false ? "自动生成新穿搭" : "仅从已有衣橱选择"}</span></div>
          <div class="summary-kv-row"><span class="summary-kv-key">服装部位架构</span><span class="summary-kv-val tabular">已启用 ${(ui.schema.slots || []).length} 个部位</span></div>
          <div class="summary-kv-row"><span class="summary-kv-key">相册留存策略</span><span class="summary-kv-val tabular">上限 ${runtimeCfg.max_photos ?? 500} 张 · 归档留存 ${runtimeCfg.archive_retention_days ?? 14} 天</span></div>
          <div class="summary-kv-row"><span class="summary-kv-key">SOLIS 联动细节</span><span class="summary-kv-val">${linked ? `槽位${solisCfg.sync_outfit_slot !== false ? "开" : "关"} · 天气${solisCfg.weather_aware !== false ? "开" : "关"} · 门禁${solisCfg.scene_aware !== false ? "开" : "关"}` : "等待宿主连接"}</span></div>
        </div>
        <div class="summary-actions">
          <button class="btn btn-primary" id="btn-open-policy-modal" type="button">调整策略与安全</button>
          <button class="btn" id="btn-open-slots-modal" type="button">管理服装部位</button>
          <button class="btn" id="btn-cleanup-media" type="button">清理未引用缓存</button>
        </div>
      </section>
    </div>
  `;
  bindLazyImages(host);
}

/* ---------------- Focused Settings Modals ---------------- */

function openProfileModal() {
  const p = ui.profile || {};
  const baseList = (ui.profiles && ui.profiles.length) ? ui.profiles : [p];
  const curScope = p.scope_key || ui.activeProfileScope || "default";
  const list = baseList.some((item) => item.scope_key === curScope) ? baseList : [p, ...baseList];
  const profileOpts = list
    .map(
      (item) =>
        `<option value="${escapeHtml(item.scope_key)}" ${item.scope_key === curScope ? "selected" : ""}>${escapeHtml(item.name || item.scope_key)}${item.scope_key === "default" ? "（默认）" : ""}</option>`
    )
    .join("");
  const rawRefs = Array.isArray(p.ref_media_ids) ? p.ref_media_ids.filter(Boolean) : [];
  const orderedRefs = p.primary_ref_media_id && rawRefs.includes(p.primary_ref_media_id)
    ? [p.primary_ref_media_id, ...rawRefs.filter((x) => x !== p.primary_ref_media_id)]
    : rawRefs;
  const refThumbsHtml = orderedRefs.length
    ? orderedRefs
        .map((mid, idx) => {
          const isPrimary = mid === p.primary_ref_media_id || (idx === 0 && !p.primary_ref_media_id);
          return `<div class="ref-thumb-item ${isPrimary ? "primary" : ""}">
            <img data-media-id="${escapeHtml(mid)}" data-sw-thumb-px="280" data-zoom-media="${escapeHtml(mid)}" title="点击放大查看参考原图" alt="人物参考图" />
            <div class="ref-thumb-actions">
              <button type="button" data-set-primary-ref="${escapeHtml(mid)}">${isPrimary ? "主参考 · #1" : "设为主图"}</button>
              <button type="button" data-del-ref="${escapeHtml(mid)}">移除</button>
            </div>
          </div>`;
        })
        .join("")
    : `<p class="field-hint">尚未上传人物参考图。</p>`;

  const artStyles = (ui.schema && ui.schema.profile_art_styles) || [
    { key: "anime", label: "二次元 / 日系插画风" },
    { key: "realistic", label: "三次元 / 真人写实摄影风" },
  ];
  const genders = (ui.schema && ui.schema.profile_genders) || [
    { key: "female", label: "成年女性" },
    { key: "male", label: "成年男性" },
  ];
  const curArtStyle = p.art_style || "anime";
  const curGender = p.gender || "female";
  const artStyleOpts = artStyles
    .map((s) => `<option value="${escapeHtml(s.key)}" ${s.key === curArtStyle ? "selected" : ""}>${escapeHtml(s.label)}</option>`)
    .join("");
  const genderOpts = genders
    .map((g) => `<option value="${escapeHtml(g.key)}" ${g.key === curGender ? "selected" : ""}>${escapeHtml(g.label)}</option>`)
    .join("");

  openModal(`
    <div class="modal-header">
      <div>
        <p class="eyebrow">CHARACTER IDENTITY</p>
        <h3 class="serif-title" style="font-size:26px;">人物形象档案与多角色切换</h3>
      </div>
      <button class="modal-close" id="btn-modal-close" type="button">✕</button>
    </div>

    <div style="padding:12px 14px;border:1px solid var(--hairline);border-radius:var(--radius-sm);background:var(--bg-studio);margin-bottom:16px;display:flex;gap:8px;align-items:center;flex-wrap:wrap;">
      <span class="field-label" style="margin:0;white-space:nowrap;">当前启用角色</span>
      <select id="prof-scope-select" style="flex:1;min-width:170px;">${profileOpts}</select>
      <button class="btn btn-sm" id="btn-prof-new" type="button">新建角色</button>
      <button class="btn btn-sm btn-ghost" style="color:var(--accent-crimson);" id="btn-prof-del" type="button" ${curScope === "default" ? "disabled" : ""}>删除角色</button>
    </div>

    <div class="field-group">
      <label class="field-label" for="prof-name">角色名</label>
      <input id="prof-name" type="text" value="${escapeHtml(p.name || "")}" />
    </div>
    <div style="display:grid;grid-template-columns:1fr 1fr;gap:12px;margin-bottom:14px;">
      <div class="field-group" style="margin-bottom:0;">
        <label class="field-label" for="prof-art-style">人物表现画风</label>
        <select id="prof-art-style">${artStyleOpts}</select>
      </div>
      <div class="field-group" style="margin-bottom:0;">
        <label class="field-label" for="prof-gender">角色性别</label>
        <select id="prof-gender">${genderOpts}</select>
      </div>
    </div>
    <p class="field-hint" style="margin-top:-6px;margin-bottom:14px;">默认不向生图提示词强加额外合规或画风锚点，按参考图与外貌描述原样生成；如需启用合规锚点或敏感词替换，可在「调整策略与安全」中手动开启。</p>
    <div class="field-group">
      <label class="field-label">人物参考图库（最多保留 3 张）</label>
      <div class="ref-thumbs-row">${refThumbsHtml}</div>
      <div style="display:flex;gap:10px;flex-wrap:wrap;">
        <button class="btn btn-sm" id="btn-upload-ref-img" type="button">上传人物参考图</button>
        <button class="btn btn-sm btn-primary" id="btn-open-turnaround-modal" type="button" title="打开四视图工作台，独立上传参考图或填写补充细节文案">生成角色四视图</button>
        <button class="btn btn-sm btn-accent" id="btn-infer-appearance" type="button">根据参考图反推外貌描述</button>
      </div>
    </div>
    <div class="field-group">
      <div style="display:flex;align-items:center;justify-content:space-between;gap:10px;margin-bottom:6px;">
        <label class="field-label" for="prof-appearance" style="margin:0;">外貌与人设特征描述</label>
        <button class="btn btn-sm btn-ghost" id="btn-import-solis-persona" type="button" ${ui.solis && ui.solis.linked ? "" : "disabled"} title="从已连接的 SOLIS 主系统读取当前角色人设设定">导入 SOLIS 人设</button>
      </div>
      <textarea id="prof-appearance" rows="4" placeholder="例如：银白长发、浅紫眸色、清冷温柔神态；或先导入 SOLIS 人设后点击上方生成人物参考图">${escapeHtml(p.appearance_text || "")}</textarea>
    </div>
    <div class="field-group">
      <label class="field-label" for="prof-style">画风质感锚定词</label>
      <input id="prof-style" type="text" value="${escapeHtml(p.style_prompt || "")}" />
    </div>
    <div class="field-group">
      <label class="field-label" for="prof-negative">负面约束词</label>
      <input id="prof-negative" type="text" value="${escapeHtml(p.negative_prompt || "")}" />
    </div>
  `, `
    <button class="btn btn-ghost" id="btn-modal-close-foot" onclick="document.getElementById('btn-modal-close').click()" type="button">取消</button>
    <button class="btn btn-primary" id="btn-save-profile" type="button">保存形象档案</button>
  `);
}

function openTurnaroundModal() {
  const p = ui.profile || {};
  const draft = ui.turnaroundDraft || (ui.turnaroundDraft = { refs: [], prompt: "", resultMediaId: "", replaceTarget: "", setAsPrimary: true, stage: "edit", sourceMediaIds: [] });
  const rawProfRefs = Array.isArray(p.ref_media_ids) ? p.ref_media_ids.filter(Boolean) : [];
  const orderedProfRefs = p.primary_ref_media_id && rawProfRefs.includes(p.primary_ref_media_id)
    ? [p.primary_ref_media_id, ...rawProfRefs.filter((x) => x !== p.primary_ref_media_id)]
    : rawProfRefs;

  if (draft.stage === "result" && draft.resultMediaId) {
    const isFull = orderedProfRefs.length >= 3;
    if (isFull && (!draft.replaceTarget || !orderedProfRefs.includes(draft.replaceTarget))) {
      draft.replaceTarget = orderedProfRefs[orderedProfRefs.length - 1] || orderedProfRefs[0] || "";
    }
    const replaceGridHtml = isFull
      ? `
        <div class="field-group" style="margin-top:14px;">
          <label class="field-label">当前图库已满 3 张，请选择需要替换的位置</label>
          <div class="ta-replace-grid">
            ${orderedProfRefs
              .map((mid, idx) => {
                const isSelected = draft.replaceTarget === mid;
                const badge = idx === 0 ? "第 1 位 · 主参考" : `第 ${idx + 1} 位`;
                return `
                  <button type="button" class="ta-replace-card ${isSelected ? "selected" : ""}" data-ta-replace-pick="${escapeHtml(mid)}">
                    <div class="ta-replace-thumb">
                      <img data-media-id="${escapeHtml(mid)}" data-sw-thumb-px="280" alt="${badge}" />
                    </div>
                    <div class="ta-replace-meta">
                      <span>${badge}</span>
                      <span class="ta-replace-check">${isSelected ? "将替换此图" : "点击选择"}</span>
                    </div>
                  </button>`;
              })
              .join("")}
          </div>
        </div>`
      : `
        <div class="field-group" style="margin-top:14px;">
          <p class="field-hint" style="margin:0;">当前图库已存放 ${orderedProfRefs.length}/3 张参考图，确认后可直接加入图库，不会覆盖已有图片。</p>
        </div>`;

    openModal(`
      <div class="modal-header">
        <div>
          <p class="eyebrow">TURNAROUND STUDIO · PREVIEW</p>
          <h3 class="serif-title" style="font-size:24px;">四视图生成结果</h3>
        </div>
        <button class="modal-close" id="btn-modal-close" type="button">✕</button>
      </div>

      <div class="ta-result-preview">
        <img data-media-id="${escapeHtml(draft.resultMediaId)}" data-sw-thumb-px="0" data-zoom-media="${escapeHtml(draft.resultMediaId)}" title="点击放大查看四视图原图" alt="生成的角色四视图" />
      </div>

      <div style="display:flex;gap:10px;flex-wrap:wrap;margin-top:12px;">
        <button class="btn btn-sm" id="btn-ta-download" type="button">下载保存原图</button>
        <button class="btn btn-sm btn-ghost" id="btn-ta-back-edit" type="button">返回调整并重新生成</button>
      </div>

      ${replaceGridHtml}

      <label class="check-row" style="margin-top:12px;">
        <input id="ta-set-primary" type="checkbox" ${draft.setAsPrimary !== false ? "checked" : ""} />
        <span>加入或替换后设为主参考图（自动排在第一位）</span>
      </label>
    `, `
      <button class="btn btn-ghost" id="btn-ta-back-profile" type="button">暂不加入，返回档案</button>
      <button class="btn btn-primary" id="btn-ta-apply-ref" type="button">${isFull ? "确认替换选中图片" : "加入人物参考图库"}</button>
    `);
    bindLazyImages($("modal-body"));
    return;
  }

  const uploadedThumbs = (draft.refs || []).map(
    (item, idx) => `
      <div class="ta-ref-item">
        <img src="${item.dataUrl}" alt="${escapeHtml(item.name || `参考图 ${idx + 1}`)}" />
        <button class="ta-ref-del" type="button" data-ta-del-ref="${idx}" title="移除此参考图">✕</button>
      </div>`
  );
  const pickedMidsThumbs = (draft.sourceMediaIds || []).map(
    (mid) => `
      <div class="ta-ref-item is-library">
        <img data-media-id="${escapeHtml(mid)}" data-sw-thumb-px="240" alt="历史资产" />
        <button class="ta-ref-del" type="button" data-ta-del-lib-ref="${escapeHtml(mid)}" title="移除此引用">✕</button>
        <span class="ta-ref-tag">已选</span>
      </div>`
  );
  const totalSelected = uploadedThumbs.length + pickedMidsThumbs.length;
  const thumbsContent = totalSelected
    ? [...uploadedThumbs, ...pickedMidsThumbs].join("")
    : `<p class="field-hint" style="margin:0;">当前未附带参考图。可上传 1～3 张新图、从历史资产选取，或仅填写下方文案生成。</p>`;

  const assetCatLabels = [
    { key: "all", label: "全部" },
    { key: "refs", label: "人物参考" },
    { key: "tryon", label: "试穿立绘" },
    { key: "photos", label: "历史实拍" },
    { key: "original", label: "原始上传" },
  ];
  const assetPickerHtml = draft.assetPickerOpen
    ? `
      <div class="ta-asset-picker">
        <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;margin-bottom:8px;">
          <div style="display:flex;gap:6px;flex-wrap:wrap;">
            ${assetCatLabels
              .map(
                (c) => `<button type="button" class="btn btn-sm ${(draft.assetCategory || "all") === c.key ? "btn-primary" : "btn-ghost"}" data-ta-asset-cat="${c.key}">${c.label}</button>`
              )
              .join("")}
          </div>
          <span class="field-hint" style="margin:0;">点击图片选中 / 取消（最多 3 张）</span>
        </div>
        <div class="ta-asset-grid">
          ${(draft.assetItems || []).length
            ? (draft.assetItems || [])
                .map((it) => {
                  const selected = (draft.sourceMediaIds || []).includes(it.media_id);
                  return `<button type="button" class="ta-asset-tile ${selected ? "selected" : ""}" data-ta-pick-asset="${escapeHtml(it.media_id)}" title="${escapeHtml(it.media_id)}">
                    <img data-media-id="${escapeHtml(it.media_id)}" data-sw-thumb-px="220" alt="历史资产" />
                    ${selected ? `<span class="ta-asset-check">✓</span>` : ""}
                  </button>`;
                })
                .join("")
            : `<p class="field-hint" style="grid-column:1/-1;margin:8px 0;">当前分类暂无历史图片资产。</p>`}
        </div>
      </div>`
    : "";

  openModal(`
    <div class="modal-header">
      <div>
        <p class="eyebrow">TURNAROUND STUDIO</p>
        <h3 class="serif-title" style="font-size:24px;">生成角色四视图</h3>
      </div>
      <button class="modal-close" id="btn-modal-close" type="button">✕</button>
    </div>

    <div class="field-group">
      <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;margin-bottom:8px;">
        <label class="field-label" style="margin:0;">参考图（可选，最多 3 张，不占用角色图库名额）</label>
        <span class="field-hint tabular" style="margin:0;">${totalSelected}/3</span>
      </div>
      <div class="ta-ref-grid">${thumbsContent}</div>
      <div style="display:flex;gap:10px;flex-wrap:wrap;margin-top:10px;">
        <button class="btn btn-sm" id="btn-ta-add-ref" type="button" ${totalSelected >= 3 ? "disabled" : ""}>上传新参考图</button>
        <button class="btn btn-sm btn-ghost" id="btn-ta-toggle-assets" type="button">${draft.assetPickerOpen ? "收起历史资产" : "从历史资产选取"}</button>
      </div>
      ${assetPickerHtml}
    </div>

    <div class="field-group">
      <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;margin-bottom:6px;">
        <label class="field-label" for="ta-prompt" style="margin:0;">补充文案与细节描述（可选）</label>
        ${p.appearance_text ? `<button class="btn btn-sm btn-ghost" id="btn-ta-fill-desc" type="button">代入角色外貌描述</button>` : ""}
      </div>
      <textarea id="ta-prompt" rows="4" placeholder="可单独填写人设外貌，也可配合参考图补充不易察觉的细节（如：右大腿外侧有淡蓝色月牙纹案、背面长发编有细麻花辫、保留原图画风等）。">${escapeHtml(draft.prompt || "")}</textarea>
      <p class="field-hint" style="margin-top:6px;">参考图与文案可任填其一或同时填写；您在此填写的内容将作为最高优先级用户提示，若与默认规范冲突一律以您的提示为准。生成完成后由您决定下载保存或加入/替换角色图库。</p>
    </div>
  `, `
    <button class="btn btn-ghost" id="btn-ta-back-profile" type="button">返回角色设置</button>
    <button class="btn btn-primary" id="btn-ta-generate" type="button">开始生成角色四视图</button>
  `);
  bindLazyImages($("modal-body"));
}

function buildPhotoPoolCardHtml(cfg, idx, total) {
  const modelChoices = Array.from(
    new Set([
      ...(cfg.model ? [cfg.model] : []),
      ...(ui.fetchedPhotoModels || []),
    ])
  );
  const photoModelOpts = [`<option value="">可从列表快速选择常见或已拉取模型…</option>`]
    .concat(
      modelChoices.map(
        (m) => `<option value="${escapeHtml(m)}" ${cfg.model === m ? "selected" : ""}>${escapeHtml(m)}</option>`
      )
    )
    .join("");
  const datalistId = `dl-photo-models-${idx}`;
  const datalistOpts = modelChoices.map((m) => `<option value="${escapeHtml(m)}"></option>`).join("");
  const qualityList = (ui.schema.image_qualities && ui.schema.image_qualities.length)
    ? ui.schema.image_qualities
    : [
        { key: "", label: "自动 / 默认" },
        { key: "1K", label: "标准画质（1K）" },
        { key: "2K", label: "高清画质（2K）" },
        { key: "4K", label: "超清画质（4K）" },
        { key: "standard", label: "Standard（标准）" },
        { key: "hd", label: "HD（高清）" },
      ];
  const enabled = cfg.enabled !== false;
  return `
    <div class="prov-pool-card ${enabled ? "" : "is-disabled-card"}" draggable="true" data-prov-idx="${idx}" data-prov-id="${escapeHtml(cfg.id || `prov_${idx + 1}`)}">
      <div class="prov-pool-head">
        <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;flex:1;min-width:220px;">
          <span class="prov-drag-handle" title="按住拖拽调整供应商优先级顺序">⋮⋮</span>
          <span class="prov-priority-badge ${idx === 0 ? "is-primary" : ""}">${idx === 0 ? "#1 主优先" : `#${idx + 1} 备用`}</span>
          <label class="check-row" style="gap:5px;margin:0;">
            <input class="prov-item-enabled" type="checkbox" ${enabled ? "checked" : ""} />
            <span>启用</span>
          </label>
          <input class="prov-item-name" type="text" value="${escapeHtml(cfg.name || (idx === 0 ? "主生图供应商" : `备用供应商 #${idx + 1}`))}" placeholder="节点名称" style="width:160px;font-weight:600;" />
        </div>
        <div style="display:flex;align-items:center;gap:4px;">
          <button class="btn btn-sm btn-ghost" data-prov-up="${idx}" type="button" ${idx === 0 ? "disabled" : ""} title="上移优先级">↑</button>
          <button class="btn btn-sm btn-ghost" data-prov-down="${idx}" type="button" ${idx >= total - 1 ? "disabled" : ""} title="下移优先级">↓</button>
          <button class="btn btn-sm" data-prov-test="${idx}" type="button">测试连通</button>
          <button class="btn btn-sm btn-ghost" style="color:var(--accent-crimson);" data-prov-del="${idx}" type="button" ${total <= 1 ? "disabled" : ""}>移除</button>
        </div>
      </div>

      <div style="display:grid;grid-template-columns:1fr 1fr;gap:10px;">
        <div class="field-group" style="margin-bottom:8px;">
          <label class="field-label">接口协议</label>
          <select class="prov-item-protocol">
            <option value="openai_chat_image" ${cfg.protocol === "openai_chat_image" ? "selected" : ""}>OpenAI Chat 多模态出图（/v1/chat/completions）</option>
            <option value="openai_images" ${cfg.protocol === "openai_images" ? "selected" : ""}>OpenAI Images 标准接口（/images/generations）</option>
            <option value="gemini_native" ${cfg.protocol === "gemini_native" ? "selected" : ""}>Google Gemini 原生转发（:generateContent）</option>
          </select>
        </div>
        <div class="field-group" style="margin-bottom:8px;">
          <label class="field-label">接口基地址（Base URL）</label>
          <input class="prov-item-url" type="url" value="${escapeHtml(cfg.base_url || "")}" placeholder="https://relay.example.com/v1" />
        </div>
      </div>

      <div style="display:grid;grid-template-columns:1fr 1fr;gap:10px;">
        <div class="field-group" style="margin-bottom:8px;">
          <label class="field-label">访问密钥（API Key）</label>
          <input class="prov-item-key" type="password" value="${escapeHtml(cfg.api_key || "")}" placeholder="${cfg.api_key_configured ? "已配置密钥，留空保持不变" : "请输入 API Key"}" />
        </div>
        <div class="field-group" style="margin-bottom:8px;">
          <label class="field-label">网络代理（可选）</label>
          <input class="prov-item-proxy" type="text" value="${escapeHtml(cfg.proxy || "")}" placeholder="http://127.0.0.1:7890" />
        </div>
      </div>

      <div style="display:grid;grid-template-columns:1fr 165px 96px;gap:10px;">
        <div class="field-group" style="margin-bottom:0;">
          <label class="field-label">生图模型（下拉快速填入或手工输入）</label>
          <div style="display:flex;gap:6px;margin-bottom:6px;">
            <select class="prov-item-model-select" data-prov-model-select="${idx}">${photoModelOpts}</select>
            <button class="btn btn-sm" data-prov-fetch="${idx}" type="button" style="flex-shrink:0;">拉取模型</button>
          </div>
          <input class="prov-item-model" list="${datalistId}" type="text" value="${escapeHtml(cfg.model || "")}" placeholder="输入完整模型标识" />
          <datalist id="${datalistId}">${datalistOpts}</datalist>
        </div>
        <div class="field-group" style="margin-bottom:0;">
          <label class="field-label">默认出图质量</label>
          <select class="prov-item-quality">
            ${qualityList.map((q) => `<option value="${escapeHtml(q.key)}" ${(cfg.default_quality || "") === q.key ? "selected" : ""}>${escapeHtml(q.label)}</option>`).join("")}
          </select>
        </div>
        <div class="field-group" style="margin-bottom:0;">
          <label class="field-label">超时（秒）</label>
          <input class="prov-item-timeout" type="number" min="10" value="${cfg.timeout_seconds || 120}" />
        </div>
      </div>
    </div>`;
}

function openProvidersModal(preserveDraft = false) {
  const providers = (ui.settings || {}).providers || {};
  const photoCfg = providers.photo || {};
  if (!preserveDraft || !Array.isArray(ui.photoPoolDraft) || !ui.photoPoolDraft.length) {
    const rawPool = Array.isArray(providers.photo_pool) && providers.photo_pool.length
      ? providers.photo_pool
      : [{ ...photoCfg, id: "prov_1", name: "主生图供应商", enabled: true }];
    ui.photoPoolDraft = rawPool.map((item, idx) => ({
      id: item.id || `prov_${idx + 1}`,
      name: item.name || (idx === 0 ? "主生图供应商" : `备用供应商 #${idx + 1}`),
      enabled: item.enabled !== false,
      protocol: item.protocol || "openai_chat_image",
      base_url: item.base_url || "",
      api_key: item.api_key || "",
      api_key_configured: Boolean(item.api_key_configured),
      model: item.model || "",
      default_quality: item.default_quality || "",
      timeout_seconds: item.timeout_seconds || 120,
      proxy: item.proxy || "",
    }));
  }
  const extractCfg = providers.extract || {};
  const visionCfg = providers.vision || {};
  const visionSource = visionCfg.source || "astrbot";

  const astrbotOpts = [`<option value="">请选择支持多模态识图的供应商…</option>`]
    .concat(
      (ui.astrbotProviders || []).map(
        (ap) =>
          `<option value="${escapeHtml(ap.id)}" ${visionCfg.astrbot_provider_id === ap.id ? "selected" : ""}>${escapeHtml(ap.label || ap.id)}</option>`
      )
    )
    .join("");

  const poolCardsHtml = ui.photoPoolDraft
    .map((cfg, idx) => buildPhotoPoolCardHtml(cfg, idx, ui.photoPoolDraft.length))
    .join("");

  openModal(`
    <div class="modal-header">
      <div>
        <p class="eyebrow">IMAGE &amp; VISION PROVIDERS</p>
        <h3 class="serif-title" style="font-size:26px;">配置生图与多模态视觉供应商</h3>
      </div>
      <button class="modal-close" id="btn-modal-close" type="button">✕</button>
    </div>

    <div style="display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;margin-bottom:8px;">
      <p class="eyebrow" style="margin:0;">A · 摄影与生图供应商池（拖拽卡片调整故障转移优先级）</p>
      <button class="btn btn-sm" id="btn-add-photo-prov" type="button">+ 新增备用供应商</button>
    </div>
    <p class="field-hint" style="margin-bottom:12px;">系统将按自上而下的优先级顺序尝试已启用的生图供应商；当前方节点调用失败时自动无缝切换至下一顺位备用节点。</p>

    <div class="prov-pool-list" id="prov-pool-list">${poolCardsHtml}</div>

    <div class="field-group">
      <label class="check-row">
        <input id="prov-extract-reuse" type="checkbox" ${extractCfg.reuse_photo !== false ? "checked" : ""} />
        <span>单品提取任务复用上述优先顺位生图池</span>
      </label>
    </div>
    <div id="prov-extract-custom" class="${extractCfg.reuse_photo !== false ? "hidden" : ""}" style="padding-left:12px;border-left:2px solid var(--accent-bronze);margin-bottom:14px;">
      <div class="field-group">
        <label class="field-label" for="prov-extract-url">提衣接口基地址</label>
        <input id="prov-extract-url" type="url" value="${escapeHtml(extractCfg.base_url || "")}" />
      </div>
      <div class="field-group">
        <label class="field-label" for="prov-extract-key">提衣访问密钥</label>
        <input id="prov-extract-key" type="password" value="${escapeHtml(extractCfg.api_key || "")}" />
      </div>
      <div class="field-group">
        <label class="field-label" for="prov-extract-model">提衣模型标识</label>
        <input id="prov-extract-model" type="text" value="${escapeHtml(extractCfg.model || "")}" />
      </div>
    </div>

    <hr style="border:none;border-top:1px solid var(--hairline);margin:18px 0;" />

    <p class="eyebrow">B · 多模态视觉理解模型（必须单独配置）</p>
    <p class="field-hint" style="margin-bottom:12px;">用于识别单品材质颜色与反推人物外貌特征，需选用支持图片理解并返回文本的多模态对话模型，不可复用纯生图模型。</p>

    <div class="field-group">
      <label class="field-label" for="prov-vision-source">视觉模型来源</label>
      <select id="prov-vision-source">
        <option value="astrbot" ${visionSource === "astrbot" ? "selected" : ""}>选用 AstrBot 已配置供应商（推荐）</option>
        <option value="custom" ${visionSource === "custom" ? "selected" : ""}>自定义独立 OpenAI 兼容视觉接口</option>
      </select>
    </div>

    <div id="prov-vision-astrbot-box" class="${visionSource === "astrbot" ? "" : "hidden"}">
      <div class="field-group">
        <label class="field-label" for="prov-vision-astrbot-id">AstrBot 模型供应商</label>
        <select id="prov-vision-astrbot-id">${astrbotOpts}</select>
        ${(ui.astrbotProviders || []).length ? "" : '<p class="form-error">未读取到 AstrBot 聊天供应商列表，请确认已在 AstrBot 主配置中添加模型供应商。</p>'}
      </div>
    </div>

    <div id="prov-vision-custom-box" class="${visionSource === "custom" ? "" : "hidden"}" style="padding-left:12px;border-left:2px solid var(--accent-bronze);margin-bottom:14px;">
      <div class="field-group">
        <label class="field-label" for="prov-vision-url">视觉接口基地址（Base URL）</label>
        <input id="prov-vision-url" type="url" value="${escapeHtml(visionCfg.base_url || "")}" placeholder="https://api.example.com/v1" />
      </div>
      <div class="field-group">
        <label class="field-label" for="prov-vision-key">视觉接口密钥（API Key）</label>
        <input id="prov-vision-key" type="password" value="${escapeHtml(visionCfg.api_key || "")}" placeholder="${visionCfg.api_key_configured ? "已配置密钥，留空保持不变" : "请输入 API Key"}" />
      </div>
      <div class="field-group">
        <label class="field-label" for="prov-vision-model">视觉模型标识</label>
        <input id="prov-vision-model" type="text" value="${escapeHtml(visionCfg.model || "")}" placeholder="例如：gpt-4o-mini / gemini-2.5-flash" />
      </div>
    </div>
  `, `
    <button class="btn" id="btn-test-photo-prov" type="button">测试优先供应商连通性</button>
    <button class="btn btn-primary" id="btn-save-settings" type="button">保存全部供应商配置</button>
  `);
}

const BUILTIN_PRESET_KEYS = ["selfie", "leg_photo", "take_photo", "photo_with_target"];

function buildPresetCardHtml(m, cfg) {
  const aspectList = (ui.schema.image_aspects && ui.schema.image_aspects.length)
    ? ui.schema.image_aspects
    : ["1:1", "2:3", "3:4", "4:3", "9:16", "16:9"];
  const qualityList = (ui.schema.image_qualities && ui.schema.image_qualities.length)
    ? ui.schema.image_qualities
    : [
        { key: "", label: "跟随供应商默认" },
        { key: "1K", label: "1K" },
        { key: "2K", label: "2K" },
        { key: "4K", label: "4K" },
        { key: "standard", label: "Standard" },
        { key: "hd", label: "HD" },
      ];
  const isBuiltin = BUILTIN_PRESET_KEYS.includes(m) || Boolean(cfg.builtin);
  const label = cfg.label || (ui.schema.photo_modes[m] || {}).label || m;
  const curQ = cfg.quality || "";
  const isEnabled = cfg.enabled !== false;
  return `
    <div class="preset-card-item" data-preset-card="${escapeHtml(m)}" style="padding:14px;border:1px solid var(--hairline);border-radius:var(--radius-md);margin-bottom:14px;background:var(--bg-canvas);">
      <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;margin-bottom:8px;">
        <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
          <label class="check-row" style="gap:5px;margin:0;">
            <input class="preset-enabled" data-preset="${escapeHtml(m)}" type="checkbox" ${isEnabled ? "checked" : ""} />
            <span>启用</span>
          </label>
          ${
            isBuiltin
              ? `<span class="field-label" style="margin:0;">${escapeHtml(label)}（${escapeHtml(m)}）</span><span class="tag">内置</span>`
              : `<input class="preset-label" data-preset="${escapeHtml(m)}" type="text" value="${escapeHtml(label)}" placeholder="动作名称" style="width:140px;font-weight:600;" />
                 <span style="font-size:11px;color:var(--ink-muted);font-family:var(--font-mono);">${escapeHtml(m)}</span>`
          }
        </div>
        <div style="display:flex;gap:8px;align-items:center;">
          <select class="preset-aspect" data-preset="${escapeHtml(m)}" style="width:105px;">
            ${aspectList.map((ar) => `<option value="${ar}" ${(cfg.aspect_ratio || "3:4") === ar ? "selected" : ""}>比例 ${ar}</option>`).join("")}
          </select>
          <select class="preset-quality" data-preset="${escapeHtml(m)}" style="width:145px;">
            ${qualityList.map((q) => `<option value="${escapeHtml(q.key)}" ${curQ === q.key ? "selected" : ""}>质量：${escapeHtml(q.key ? q.label : "跟随默认")}</option>`).join("")}
          </select>
          ${isBuiltin ? "" : `<button class="btn btn-sm btn-ghost" style="color:var(--accent-crimson);" data-del-preset="${escapeHtml(m)}" type="button">删除</button>`}
        </div>
      </div>
      <textarea class="preset-prompt" data-preset="${escapeHtml(m)}" rows="3" placeholder="生图系统提示词模板">${escapeHtml(cfg.system_prompt || "")}</textarea>
      ${
        isBuiltin
          ? ""
          : `<div class="field-group" style="margin:8px 0 0;">
               <input class="preset-action-desc" data-preset="${escapeHtml(m)}" type="text" value="${escapeHtml(cfg.action_description || "")}" placeholder="SOLIS 角色行动指引（告诉大模型何时调用此动作、怎么填写画面，选填）" />
             </div>`
      }
    </div>`;
}

function openPresetsModal(useExistingDraft = false) {
  const s = ui.settings || {};
  if (!useExistingDraft || !ui.presetsDraft) {
    const raw = s.photo_presets || {};
    const orderedKeys = [
      ...BUILTIN_PRESET_KEYS,
      ...Object.keys(raw).filter((k) => !BUILTIN_PRESET_KEYS.includes(k)),
    ];
    ui.presetsDraft = {};
    orderedKeys.forEach((k) => {
      if (raw[k] || BUILTIN_PRESET_KEYS.includes(k)) {
        ui.presetsDraft[k] = { ...(raw[k] || {}), builtin: BUILTIN_PRESET_KEYS.includes(k) };
      }
    });
  }
  const aspectList = (ui.schema.image_aspects && ui.schema.image_aspects.length)
    ? ui.schema.image_aspects
    : ["1:1", "2:3", "3:4", "4:3", "9:16", "16:9"];
  const qualityList = (ui.schema.image_qualities && ui.schema.image_qualities.length)
    ? ui.schema.image_qualities
    : [
        { key: "", label: "跟随供应商默认" },
        { key: "1K", label: "1K" },
        { key: "2K", label: "2K" },
        { key: "4K", label: "4K" },
        { key: "standard", label: "Standard" },
        { key: "hd", label: "HD" },
      ];
  const presetBlocks = Object.entries(ui.presetsDraft)
    .map(([m, cfg]) => buildPresetCardHtml(m, cfg))
    .join("");

  openModal(`
    <div class="modal-header">
      <div>
        <p class="eyebrow">PHOTOGRAPHY PRESETS</p>
        <h3 class="serif-title" style="font-size:26px;">编辑摄影与提衣预设模板</h3>
      </div>
      <button class="modal-close" id="btn-modal-close" type="button">✕</button>
    </div>
    <p class="field-hint" style="margin-bottom:14px;">自带摄影模式可单独启用或禁用（不可删除）；新增自定义动作后将同步注册为 SOLIS 扩展动作并可在下方试拍台选择。</p>
    <div id="preset-list-wrap">${presetBlocks}</div>

    <div style="padding:14px;border:1px dashed var(--hairline-strong);border-radius:var(--radius-md);background:var(--bg-studio);margin-bottom:16px;">
      <p class="field-label" style="margin-bottom:10px;">新增自定义摄影动作模板</p>
      <div style="display:grid;grid-template-columns:1fr 1fr 110px 140px;gap:8px;margin-bottom:8px;">
        <input id="new-preset-label" type="text" placeholder="动作名称（如：对镜OOTD）" />
        <input id="new-preset-key" type="text" placeholder="英文标识（选填，如 mirror_ootd）" style="font-family:var(--font-mono);font-size:12px;" />
        <select id="new-preset-aspect">${aspectList.map((ar) => `<option value="${ar}" ${ar === "3:4" ? "selected" : ""}>比例 ${ar}</option>`).join("")}</select>
        <select id="new-preset-quality">${qualityList.map((q) => `<option value="${escapeHtml(q.key)}">质量：${escapeHtml(q.key ? q.label : "跟随默认")}</option>`).join("")}</select>
      </div>
      <textarea id="new-preset-prompt" rows="2" placeholder="输入生图系统提示词（例如：以自然落地全身镜OOTD视角拍摄…）"></textarea>
      <input id="new-preset-desc" type="text" style="margin-top:8px;" placeholder="给角色大模型的行动说明（例如：站在穿衣镜前想给对方展示今日全身搭配时用…）" />
      <div style="margin-top:10px;display:flex;justify-content:flex-end;">
        <button class="btn btn-sm" id="btn-add-custom-preset" type="button">+ 添加到动作列表</button>
      </div>
    </div>

    <div class="field-group">
      <label class="field-label" for="cfg-extract-prompt">单品提取系统提示词模板</label>
      <textarea id="cfg-extract-prompt" rows="2">${escapeHtml(s.extraction_prompt || "")}</textarea>
    </div>
  `, `
    <button class="btn btn-ghost" onclick="document.getElementById('btn-modal-close').click()" type="button">取消</button>
    <button class="btn btn-primary" id="btn-save-presets" type="button">保存预设模板</button>
  `);
}

function openTestShootModal() {
  const modeEntries = Object.entries((ui.settings && ui.settings.photo_presets) || ui.schema.photo_modes || {})
    .filter(([, cfg]) => !cfg || cfg.enabled !== false);
  const modeOpts = modeEntries.length
    ? modeEntries
        .map(([k, cfg]) => `<option value="${escapeHtml(k)}">${escapeHtml((cfg && cfg.label) || k)}</option>`)
        .join("")
    : `<option value="selfie">自拍</option>`;

  openModal(`
    <div class="modal-header">
      <div>
        <p class="eyebrow">TEST SHOOT CONSOLE</p>
        <h3 class="serif-title" style="font-size:26px;">实景试拍调试台</h3>
      </div>
      <button class="modal-close" id="btn-modal-close" type="button">✕</button>
    </div>
    <p class="field-hint" style="margin-bottom:16px;">依据当前穿着、人物形象与预设提示词即时验证摄影成片，作品将同步归档至影像志。</p>
    <div style="display:grid;grid-template-columns:160px 1fr;gap:10px;margin-bottom:12px;">
      <select id="test-shoot-mode">${modeOpts}</select>
      <input id="test-shoot-intent" type="text" placeholder="输入画面意图，例如：在午后窗边回眸微笑" />
    </div>
    <div style="display:flex;gap:10px;align-items:center;flex-wrap:wrap;">
      <button class="btn btn-sm" id="btn-upload-test-target" type="button">附加目标物参考图（合影用）</button>
      <span id="test-target-hint" class="field-hint"></span>
    </div>
    <div id="test-shoot-preview" style="margin-top:16px;"></div>
  `, `
    <button class="btn btn-ghost" onclick="document.getElementById('btn-modal-close').click()" type="button">关闭</button>
    <button class="btn btn-accent" id="btn-run-test-shoot" type="button">执行试拍</button>
  `);
}

function openPolicySecurityModal() {
  const s = ui.settings || {};
  const dailyCfg = s.daily_outfit || {};
  const solisCfg = s.solis_sync || {};
  const runtimeCfg = s.runtime || {};
  const cmds = runtimeCfg.commands || {};
  const linked = Boolean(ui.solis && ui.solis.linked);
  const solisNodes = Array.isArray(ui.solis && ui.solis.nodes) ? ui.solis.nodes : [];
  const nodeIds = new Set(solisNodes.map((n) => String(n.id || "")));
  const savedHome = Array.isArray(solisCfg.home_locations) ? solisCfg.home_locations.map(String) : [];
  const savedChange = Array.isArray(solisCfg.changeable_locations) ? solisCfg.changeable_locations.map(String) : [];
  const homeExtra = savedHome.filter((x) => x && !nodeIds.has(x)).join("，");
  const changeExtra = savedChange.filter((x) => x && !nodeIds.has(x)).join("，");

  const nodesListHtml = solisNodes.length
    ? `<div style="max-height:176px;overflow-y:auto;border:1px solid var(--hairline);border-radius:var(--radius-sm);background:var(--bg-canvas);padding:6px 10px;display:flex;flex-direction:column;gap:6px;">
         ${solisNodes
           .map((n) => {
             const nid = String(n.id || "");
             const isHomeChk = savedHome.includes(nid);
             const isChangeChk = savedChange.includes(nid) || isHomeChk;
             return `<div style="display:flex;align-items:center;justify-content:space-between;gap:10px;padding:4px 2px;border-bottom:1px dashed var(--hairline);">
               <div style="min-width:0;flex:1;">
                 <div style="font-size:13px;font-weight:500;color:var(--ink-primary);overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">${escapeHtml(n.name || nid)}</div>
                 <div style="font-size:11px;color:var(--ink-muted);font-family:var(--font-mono);">${escapeHtml(nid)}</div>
               </div>
               <div style="display:flex;align-items:center;gap:12px;flex-shrink:0;">
                 <label class="check-row ${linked ? "" : "is-disabled"}" style="gap:5px;font-size:12px;margin:0;">
                   <input class="cfg-loc-home-node" data-loc-home="${escapeHtml(nid)}" type="checkbox" ${isHomeChk ? "checked" : ""} ${linked ? "" : "disabled"} />
                   <span>居家</span>
                 </label>
                 <label class="check-row ${linked ? "" : "is-disabled"}" style="gap:5px;font-size:12px;margin:0;">
                   <input class="cfg-loc-change-node" data-loc-change="${escapeHtml(nid)}" type="checkbox" ${isChangeChk ? "checked" : ""} ${linked ? "" : "disabled"} />
                   <span>可换衣</span>
                 </label>
               </div>
             </div>`;
           })
           .join("")}
       </div>`
    : `<p class="field-hint" style="margin:0;">未读取到 SOLIS 地图节点；如修改过地点名称，可在下方手动补充自定义关键词。</p>`;

  openModal(`
    <div class="modal-header">
      <div>
        <p class="eyebrow">DAILY POLICY, SOLIS SYNC &amp; SECURITY</p>
        <h3 class="serif-title" style="font-size:26px;">调整每日策略、指令与安全</h3>
      </div>
      <button class="modal-close" id="btn-modal-close" type="button">✕</button>
    </div>

    <div style="display:grid;grid-template-columns:1fr 130px;gap:12px;">
      <div class="field-group">
        <label class="field-label" for="cfg-daily-trigger">每日穿搭触发方式</label>
        <select id="cfg-daily-trigger">
          <option value="manual" ${dailyCfg.trigger_mode !== "scheduled" ? "selected" : ""}>手动或交由 SOLIS 日程管理（推荐）</option>
          <option value="scheduled" ${dailyCfg.trigger_mode === "scheduled" ? "selected" : ""}>独立定时自动刷新（未联动 SOLIS 时生效）</option>
        </select>
      </div>
      <div class="field-group">
        <label class="field-label" for="cfg-max-concurrency">生图并发上限</label>
        <input id="cfg-max-concurrency" type="number" min="1" max="8" value="${runtimeCfg.max_concurrency || 2}" />
      </div>
    </div>
    <div style="display:grid;grid-template-columns:1fr 1fr 120px 130px;gap:12px;">
      <div class="field-group">
        <label class="field-label" for="cfg-daily-time">独立定时刷新时刻</label>
        <input id="cfg-daily-time" type="time" value="${escapeHtml(dailyCfg.schedule_time || "07:30")}" />
      </div>
      <div class="field-group">
        <label class="field-label" for="cfg-daily-repeat">防撞衫间隔（天）</label>
        <input id="cfg-daily-repeat" type="number" min="0" max="30" value="${dailyCfg.avoid_repeat_days ?? 3}" />
      </div>
      <div class="field-group">
        <label class="field-label" for="cfg-max-photos">影像留存上限</label>
        <input id="cfg-max-photos" type="number" min="1" max="10000" value="${runtimeCfg.max_photos ?? 500}" />
      </div>
      <div class="field-group">
        <label class="field-label" for="cfg-archive-days">归档保留（天）</label>
        <input id="cfg-archive-days" type="number" min="1" max="365" value="${runtimeCfg.archive_retention_days ?? 14}" />
      </div>
    </div>
    <div class="field-group">
      <label class="check-row">
        <input id="cfg-auto-gen-empty" type="checkbox" ${dailyCfg.auto_generate_when_empty !== false ? "checked" : ""} />
        <span>衣橱不足时自动生成全新穿搭（默认开启）</span>
      </label>
    </div>

    <hr style="border:none;border-top:1px solid var(--hairline);margin:16px 0;" />
    <div style="display:grid;grid-template-columns:1fr;gap:10px;margin-bottom:12px;">
      <div class="field-group" style="margin:0;">
        <label class="field-label" for="cfg-card-author">卡片默认作者署名（最多 ${Number((ui.schema && ui.schema.max_author_len) || 20)} 字，导出与导入超出自动截断）</label>
        <input id="cfg-card-author" type="text" maxlength="${Number((ui.schema && ui.schema.max_author_len) || 20)}" placeholder="例如：你的设计师署名" value="${escapeHtml(((s.card || {}).author_name) || "")}" />
      </div>
      <label class="check-row">
        <input id="cfg-card-show-badge" type="checkbox" ${(s.card || {}).show_author_badge !== false ? "checked" : ""} />
        <span>在衣橱典藏图片右下角显示作者徽章</span>
      </label>
    </div>

    <hr style="border:none;border-top:1px solid var(--hairline);margin:16px 0;" />
    ${(() => {
      const cutCfg = s.portrait_cutout || {};
      const cutMode = ["rembg", "remote"].includes(cutCfg.mode) ? cutCfg.mode : "chroma";
      const rembgModel = cutCfg.rembg_model || "isnet-anime";
      const remProto = cutCfg.remote_protocol || "rembg_http";
      const rStat = (ui.schema && ui.schema.rembg_status) || {};
      const statusText = rStat.installed
        ? (rStat.model_ready ? `环境已就绪（本地权重已缓存：${rStat.model_name || rembgModel}）` : "已安装 onnxruntime，点击右侧按钮二次确认后下载模型权重")
        : "尚未安装轻量推理引擎 onnxruntime（约 25MB）；点击右侧按钮二次确认后自动热装并下载权重";
      const badgeText = cutMode === "remote" ? "远程服务" : cutMode === "rembg" ? (rStat.model_ready ? "本机 AI 就绪" : "待下载权重") : "内置算法";
      return `
    <div style="display:flex;align-items:center;justify-content:space-between;gap:10px;margin-bottom:8px;">
      <span class="field-label" style="margin:0;">立绘抠图方式</span>
      <span class="status-pill ${cutMode !== "chroma" ? "status-linked" : "status-muted"}" style="font-size:11px;">${escapeHtml(badgeText)}</span>
    </div>
    <div class="field-group" style="margin-bottom:10px;">
      <label class="field-label" for="cfg-cutout-mode">抠图引擎</label>
      <select id="cfg-cutout-mode">
        <option value="chroma" ${cutMode === "chroma" ? "selected" : ""}>自适应幕布抠图（内置算法 · 零依赖）</option>
        <option value="rembg" ${cutMode === "rembg" ? "selected" : ""}>本机 AI 抠图（ONNX 轻量模型 · 需下载权重）</option>
        <option value="remote" ${cutMode === "remote" ? "selected" : ""}>远程 AI 抠图服务（HTTP API）</option>
      </select>
    </div>
    <div id="cfg-cutout-preserve-wrap" class="field-group ${cutMode === "chroma" ? "hidden" : ""}" style="margin-bottom:10px;">
      <label class="check-row" style="margin:0;">
        <input id="cfg-cutout-preserve-scene" type="checkbox" ${cutCfg.preserve_scene !== false ? "checked" : ""} />
        <span>保留立绘背景（开启保留场景置景，关闭仅留人物主体）</span>
      </label>
    </div>

    <div id="cfg-cutout-rembg-box" class="${cutMode === "rembg" ? "" : "hidden"}" style="padding:10px 12px;border:1px solid var(--hairline);border-radius:var(--radius-sm);background:var(--bg-canvas);margin-bottom:10px;font-size:12px;line-height:1.65;color:var(--ink-secondary);">
      <div style="display:grid;grid-template-columns:1fr 1fr;gap:10px;margin-bottom:8px;">
        <div class="field-group" style="margin:0;">
          <label class="field-label" for="cfg-rembg-model">本机视觉模型</label>
          <select id="cfg-rembg-model">
            <option value="isnet-anime" ${rembgModel === "isnet-anime" ? "selected" : ""}>isnet-anime（推荐二次元 · 约176MB）</option>
            <option value="u2net" ${rembgModel === "u2net" ? "selected" : ""}>u2net（通用写实 · 约176MB）</option>
            <option value="u2netp" ${rembgModel === "u2netp" ? "selected" : ""}>u2netp（轻量低内存 · 约4.7MB）</option>
          </select>
        </div>
        <div class="field-group" style="margin:0;">
          <label class="field-label" for="cfg-rembg-proxy">下载代理（选填，留空自动试国内镜像）</label>
          <input id="cfg-rembg-proxy" type="text" placeholder="如 http://127.0.0.1:7890" value="${escapeHtml(cutCfg.rembg_proxy || "")}" />
        </div>
      </div>
      <div><strong>注意事项：</strong>首次确认启用需下载所选 ONNX 权重（<code>isnet-anime</code> / <code>u2net</code> 约 176MB，<code>u2netp</code> 仅约 4.7MB）；无显卡 CPU 机器单张推理约 <strong>2~6 秒</strong> 并额外占用约 <strong>200~400MB</strong> 内存（异常时自动回退至自适应幕布抠图）。</div>
      ${rStat.model_path ? `<div class="field-hint" style="margin:4px 0 0;word-break:break-all;">手动放置路径：<code>${escapeHtml(rStat.model_path)}</code>（下载后放入此处即自动就绪）</div>` : ""}
      <div style="margin-top:8px;display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;">
        <span id="rembg-env-status" class="field-hint" style="margin:0;flex:1;min-width:200px;word-break:break-word;">${escapeHtml(statusText)}</span>
        <button class="btn btn-sm" id="btn-rembg-prepare" data-model-ready="${rStat.model_ready ? "1" : "0"}" type="button">${rStat.model_ready ? "重新下载权重" : "确认并下载 AI 权重"}</button>
      </div>
    </div>

    <div id="cfg-cutout-remote-box" class="${cutMode === "remote" ? "" : "hidden"}" style="padding:10px 12px;border:1px solid var(--hairline);border-radius:var(--radius-sm);background:var(--bg-canvas);margin-bottom:10px;font-size:12px;line-height:1.65;color:var(--ink-secondary);">
      <div style="margin-bottom:8px;"><strong>说明：</strong>将立绘原图交由云端或异地显卡机上的抠图服务处理（不占本机内存与算力），超时或异常时自动回退至自适应幕布抠图。</div>
      <div style="display:grid;grid-template-columns:1fr 1fr;gap:10px;margin-bottom:8px;">
        <div class="field-group" style="margin:0;">
          <label class="field-label" for="cfg-cutout-remote-proto">远程协议类型</label>
          <select id="cfg-cutout-remote-proto">
            <option value="rembg_http" ${remProto === "rembg_http" ? "selected" : ""}>自建 rembg HTTP（multipart file）</option>
            <option value="removebg" ${remProto === "removebg" ? "selected" : ""}>remove.bg 兼容（X-Api-Key + image_file）</option>
            <option value="custom_json" ${remProto === "custom_json" ? "selected" : ""}>通用 JSON/Base64 接口</option>
          </select>
        </div>
        <div class="field-group" style="margin:0;">
          <label class="field-label" for="cfg-cutout-remote-model">模型名（选填）</label>
          <input id="cfg-cutout-remote-model" type="text" placeholder="如：isnet-anime 或留空" value="${escapeHtml(cutCfg.remote_model || "")}" />
        </div>
      </div>
      <div class="field-group" style="margin-bottom:8px;">
        <label class="field-label" for="cfg-cutout-remote-url">远程接口地址（完整 URL）</label>
        <input id="cfg-cutout-remote-url" type="text" placeholder="例如：http://127.0.0.1:7000/api/remove 或 https://api.remove.bg/v1.0/removebg" value="${escapeHtml(cutCfg.remote_url || "")}" />
      </div>
      <div style="display:grid;grid-template-columns:1fr 1fr 90px;gap:10px;margin-bottom:8px;">
        <div class="field-group" style="margin:0;">
          <label class="field-label" for="cfg-cutout-remote-key">API Key（选填）</label>
          <input id="cfg-cutout-remote-key" type="password" placeholder="${cutCfg.remote_api_key_configured ? escapeHtml(cutCfg.remote_api_key_masked || "已配置，留空保持") : "无鉴权可留空"}" value="" />
        </div>
        <div class="field-group" style="margin:0;">
          <label class="field-label" for="cfg-cutout-remote-proxy">代理地址（选填）</label>
          <input id="cfg-cutout-remote-proxy" type="text" placeholder="如 http://127.0.0.1:7890" value="${escapeHtml(cutCfg.remote_proxy || "")}" />
        </div>
        <div class="field-group" style="margin:0;">
          <label class="field-label" for="cfg-cutout-remote-timeout">超时(秒)</label>
          <input id="cfg-cutout-remote-timeout" type="number" min="5" max="180" value="${Number(cutCfg.remote_timeout || 45)}" />
        </div>
      </div>
      <div style="display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;">
        <span id="remote-cutout-test-status" class="field-hint" style="margin:0;">支持直接返回 PNG 字节流或 JSON Base64 响应。</span>
        <button class="btn btn-sm" id="btn-test-remote-cutout" type="button">测试远程抠图连通性</button>
      </div>
    </div>`;
    })()}

    <hr style="border:none;border-top:1px solid var(--hairline);margin:16px 0;" />
    ${(() => {
      const srCfg = s.standalone_reply || {};
      const srEnabled = srCfg.enabled !== false;
      const srUseLlm = srCfg.use_llm === true;
      const srProvId = String(srCfg.provider_id || "");
      const provOpts = `<option value="">跟随 AstrBot 当前会话默认模型（推荐）</option>` + (ui.astrbotProviders || [])
        .map((p) => `<option value="${escapeHtml(p.id)}" ${p.id === srProvId ? "selected" : ""}>${escapeHtml(p.label || p.id)}</option>`)
        .join("");
      return `
    <div style="display:flex;align-items:center;justify-content:space-between;gap:10px;margin-bottom:8px;">
      <span class="field-label" style="margin:0;">独立模式对话回复（未联动 SOLIS 时生效）</span>
      <span class="status-pill ${linked ? "status-muted" : "status-linked"}" style="font-size:11px;">${linked ? "已由 SOLIS 接管" : "当前生效中"}</span>
    </div>
    <div style="padding:10px 12px;border:1px solid var(--hairline);border-radius:var(--radius-sm);background:var(--bg-canvas);margin-bottom:10px;">
      <div class="field-group" style="margin-bottom:8px;">
        <label class="check-row" style="margin:0;">
          <input id="cfg-standalone-reply-enabled" type="checkbox" ${srEnabled ? "checked" : ""} />
          <span>开启文字回复（关闭后拍照类指令仅发送图片、换装静默完成）</span>
        </label>
      </div>
      <div id="cfg-standalone-llm-wrap" class="${srEnabled ? "" : "hidden"}">
        <div class="field-group" style="margin-bottom:8px;">
          <label class="check-row" style="margin:0;">
            <input id="cfg-standalone-reply-llm" type="checkbox" ${srUseLlm ? "checked" : ""} />
            <span>使用模型按 AstrBot 配置文件人设生成自然语言回复（关闭则发送简洁状态提示）</span>
          </label>
        </div>
        <div id="cfg-standalone-prov-wrap" class="field-group ${srUseLlm ? "" : "hidden"}" style="margin:0;">
          <label class="field-label" for="cfg-standalone-reply-provider">回复所用模型</label>
          <select id="cfg-standalone-reply-provider">${provOpts}</select>
        </div>
      </div>
    </div>`;
    })()}

    <hr style="border:none;border-top:1px solid var(--hairline);margin:16px 0;" />
    <div style="display:flex;align-items:center;justify-content:space-between;gap:10px;margin-bottom:8px;">
      <span class="field-label" style="margin:0;">出图合规与防风控提示词</span>
      <button class="btn btn-sm btn-ghost" id="btn-reset-safety-prompt" type="button">恢复默认词条</button>
    </div>
    <div class="field-group">
      <label class="check-row">
        <input id="cfg-safety-enabled" type="checkbox" ${(s.safety_prompt || {}).enabled === true ? "checked" : ""} />
        <span>启用自定义合规锚点与出图敏感词替换（默认关闭，不强加额外锚点）</span>
      </label>
    </div>
    <div class="field-group">
      <label class="field-label" for="cfg-safety-anchor">合规锚点提示词模板（支持 {gender_desc} 与 {style_desc} 占位符）</label>
      <textarea id="cfg-safety-anchor" rows="3">${escapeHtml((s.safety_prompt || {}).anchor_template || ((ui.schema.safety_defaults || {}).anchor_template) || "")}</textarea>
    </div>
    <div class="field-group">
      <label class="field-label" for="cfg-safety-rules">敏感词汇自动替换规则（每行一条，格式：原词 => 替换词）</label>
      <textarea id="cfg-safety-rules" rows="4" placeholder="幼态 => 精致柔和">${escapeHtml((((s.safety_prompt || {}).replacements || ((ui.schema.safety_defaults || {}).replacements) || [])).map((r) => `${r.from || ""} => ${r.to || ""}`).filter((l) => l !== " => ").join("\n"))}</textarea>
    </div>

    <details class="atelier-advanced" style="margin-top:12px;">
      <summary>自定义对话指令词（默认兼容 SOLIS 内置动作）</summary>
      <div class="atelier-advanced-body" style="display:grid;grid-template-columns:1fr 1fr;gap:10px;">
        <div class="field-group" style="margin:0;"><label class="field-label" for="cfg-cmd-selfie">自拍指令</label><input id="cfg-cmd-selfie" type="text" value="${escapeHtml(cmds.selfie || "自拍")}" /></div>
        <div class="field-group" style="margin:0;"><label class="field-label" for="cfg-cmd-leg">拍腿指令</label><input id="cfg-cmd-leg" type="text" value="${escapeHtml(cmds.leg_photo || "看看腿")}" /></div>
        <div class="field-group" style="margin:0;"><label class="field-label" for="cfg-cmd-take">拍照指令</label><input id="cfg-cmd-take" type="text" value="${escapeHtml(cmds.take_photo || "看看你")}" /></div>
        <div class="field-group" style="margin:0;"><label class="field-label" for="cfg-cmd-group">合影指令</label><input id="cfg-cmd-group" type="text" value="${escapeHtml(cmds.group_photo || "合影")}" /></div>
        <div class="field-group" style="margin:0;"><label class="field-label" for="cfg-cmd-browse">查看衣橱</label><input id="cfg-cmd-browse" type="text" value="${escapeHtml(cmds.browse_wardrobe || "查看衣橱")}" /></div>
        <div class="field-group" style="margin:0;"><label class="field-label" for="cfg-cmd-wear">更换穿搭</label><input id="cfg-cmd-wear" type="text" value="${escapeHtml(cmds.change_outfit || "形象刷新")}" /></div>
      </div>
    </details>

    <hr style="border:none;border-top:1px solid var(--hairline);margin:16px 0;" />
    <div style="display:flex;align-items:center;justify-content:space-between;margin-bottom:10px;">
      <span class="field-label">SOLIS 虚拟世界联动开关（仅联动时可启用）</span>
      <span class="status-pill ${linked ? "status-linked" : "status-muted"}">${linked ? "已连接" : "未检测到 SOLIS（已置灰锁定）"}</span>
    </div>
    <div class="solis-link-section ${linked ? "" : "is-disabled"}">
      <div class="field-group">
        <label class="check-row ${linked ? "" : "is-disabled"}">
          <input id="cfg-solis-slot" type="checkbox" ${solisCfg.sync_outfit_slot !== false ? "checked" : ""} ${linked ? "" : "disabled"} />
          <span>同步今日穿搭至 SOLIS 状态槽位</span>
        </label>
      </div>
      <div class="field-group">
        <label class="check-row ${linked ? "" : "is-disabled"}">
          <input id="cfg-solis-weather" type="checkbox" ${solisCfg.weather_aware !== false ? "checked" : ""} ${linked ? "" : "disabled"} />
          <span>读取 SOLIS 实时天气温度以约束选衣体感</span>
        </label>
      </div>
      <div class="field-group">
        <label class="check-row ${linked ? "" : "is-disabled"}">
          <input id="cfg-solis-scene" type="checkbox" ${(solisCfg.scene_aware !== false && solisCfg.location_gate !== false) ? "checked" : ""} ${linked ? "" : "disabled"} />
          <span>区分居家服与外出服，并对非可更衣地点启用换装门禁</span>
        </label>
      </div>
      <div style="padding:12px 14px;border:1px solid var(--hairline);border-radius:var(--radius-sm);background:var(--bg-studio);margin-bottom:14px;">
        <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;margin-bottom:8px;">
          <span class="field-label" style="margin:0;">允许换衣地点与居家地点标记</span>
          <span class="field-hint" style="margin:0;">当前地点：${escapeHtml((ui.solis && ui.solis.location_text) || "未知")}</span>
        </div>
        ${nodesListHtml}
        <div style="display:grid;grid-template-columns:1fr 1fr;gap:10px;margin-top:10px;">
          <div class="field-group" style="margin:0;">
            <label class="field-label" for="cfg-solis-home-extra">自定义居家地点关键词</label>
            <input id="cfg-solis-home-extra" type="text" placeholder="如：木屋, 阁楼（逗号分隔）" value="${escapeHtml(homeExtra)}" ${linked ? "" : "disabled"} />
          </div>
          <div class="field-group" style="margin:0;">
            <label class="field-label" for="cfg-solis-change-extra">自定义允许换衣地点关键词</label>
            <input id="cfg-solis-change-extra" type="text" placeholder="如：更衣室, 精品店（逗号分隔）" value="${escapeHtml(changeExtra)}" ${linked ? "" : "disabled"} />
          </div>
        </div>
        <p class="field-hint" style="margin:8px 0 0;">标记为「居家」的地点优先选用居家服并同时允许换装；未勾选时仍保留内置常见居家与商场关键词兜底。</p>
      </div>
    </div>

    <hr style="border:none;border-top:1px solid var(--hairline);margin:20px 0;" />
    <p class="field-label" style="margin-bottom:10px;">独立访问密码保护（留空保存即解除，复用 AstrBot 管理端鉴权）</p>
    <div style="display:grid;grid-template-columns:1fr 1fr auto;gap:10px;align-items:center;">
      <input id="sec-old-pw" type="password" placeholder="当前密码（首次留空）" />
      <input id="sec-new-pw" type="password" placeholder="新密码" />
      <button class="btn" id="btn-update-password" type="button">更新密码</button>
    </div>
  `, `
    <button class="btn btn-ghost" onclick="document.getElementById('btn-modal-close').click()" type="button">取消</button>
    <button class="btn btn-primary" id="btn-save-daily-solis" type="button">保存策略、合规与联动设置</button>
  `);
}

function openSlotsModal(preserveDraft = false) {
  const DEFAULT_ROLE_BY_KEY = { dress: "onepiece", top: "top_part", bottom: "bottom_part" };
  if (!preserveDraft || !Array.isArray(ui.slotConfigDraft) || !ui.slotConfigDraft.length) {
    ui.slotConfigDraft = (ui.schema.slots || []).map((s) => ({
      key: s.key,
      label_zh: s.label_zh || s.key,
      badge_en: s.badge_en || String(s.key || "").toUpperCase(),
      role: s.role || DEFAULT_ROLE_BY_KEY[s.key] || "optional",
      exclusive_with: Array.isArray(s.exclusive_with) ? [...s.exclusive_with] : [],
      required: Boolean(s.required),
    }));
  }

  const rowsHtml = ui.slotConfigDraft
    .map((s, idx) => {
      const roleVal = s.role || DEFAULT_ROLE_BY_KEY[s.key] || "optional";
      const exclVal = (s.exclusive_with || []).join(", ");
      return `
        <div class="slot-config-row" data-slot-idx="${idx}">
          <input type="text" class="slot-cfg-key" value="${escapeHtml(s.key)}" readonly title="部位英文标识" style="font-family:var(--font-mono);font-size:12px;background:var(--bg-studio);" />
          <input type="text" class="slot-cfg-zh" value="${escapeHtml(s.label_zh)}" placeholder="中文名称" />
          <input type="text" class="slot-cfg-badge" value="${escapeHtml(s.badge_en)}" placeholder="英文标牌" style="font-size:12px;" />
          <select class="slot-cfg-role">
            <option value="top_part" ${roleVal === "top_part" ? "selected" : ""}>独立上装</option>
            <option value="bottom_part" ${roleVal === "bottom_part" ? "selected" : ""}>独立下装</option>
            <option value="onepiece" ${roleVal === "onepiece" ? "selected" : ""}>连身一体</option>
            <option value="optional" ${roleVal === "optional" ? "selected" : ""}>配饰 / 鞋袜</option>
          </select>
          <input type="text" class="slot-cfg-excl" value="${escapeHtml(exclVal)}" placeholder="互斥部位标识，逗号分隔" style="font-size:12px;" />
          <div style="display:flex;gap:4px;">
            <button class="btn btn-sm btn-ghost" data-slot-up="${idx}" type="button" ${idx === 0 ? "disabled" : ""} title="上移">↑</button>
            <button class="btn btn-sm btn-ghost" data-slot-down="${idx}" type="button" ${idx === ui.slotConfigDraft.length - 1 ? "disabled" : ""} title="下移">↓</button>
            <button class="btn btn-sm btn-ghost" style="color:var(--accent-crimson);" data-slot-del="${idx}" type="button" ${ui.slotConfigDraft.length <= 2 ? "disabled" : ""} title="移除">✕</button>
          </div>
        </div>`;
    })
    .join("");

  openModal(`
    <div class="modal-header">
      <div>
        <p class="eyebrow">CUSTOM GARMENT SLOTS</p>
        <h3 class="serif-title" style="font-size:26px;">配置服装部位与拼图次序</h3>
      </div>
      <button class="modal-close" id="btn-modal-close" type="button">✕</button>
    </div>
    <p class="field-hint" style="margin-bottom:14px;">此处的部位次序将同时作为搭配工坊抽屉导航顺序及动态拼图默认排布参考；亦可通过拖拽画板单独调整各套穿搭的呈现次序。</p>

    <div class="slot-config-row" style="background:transparent;border:none;padding:0 12px 4px;font-size:11px;color:var(--ink-muted);">
      <span>部位标识</span><span>中文名称</span><span>拼图标牌</span><span>套装结构角色</span><span>互斥部位</span><span>顺序 / 操作</span>
    </div>
    <div class="slot-config-list">${rowsHtml}</div>

    <div style="padding:12px;border:1px dashed var(--hairline-strong);border-radius:var(--radius-sm);background:var(--bg-studio);margin-bottom:16px;">
      <p class="field-label" style="margin-bottom:8px;">新增自定义服装部位</p>
      <div class="slot-config-row" style="background:transparent;border:none;padding:0;">
        <input id="slot-new-key" type="text" placeholder="如 scarf" style="font-family:var(--font-mono);font-size:12px;" />
        <input id="slot-new-zh" type="text" placeholder="如 围巾" />
        <input id="slot-new-badge" type="text" placeholder="如 SCARF" style="font-size:12px;" />
        <select id="slot-new-role">
          <option value="optional">配饰 / 鞋袜</option>
          <option value="top_part">独立上装</option>
          <option value="bottom_part">独立下装</option>
          <option value="onepiece">连身一体</option>
        </select>
        <input id="slot-new-excl" type="text" placeholder="互斥部位（选填）" style="font-size:12px;" />
        <button class="btn btn-sm" id="btn-slots-add" type="button">添加部位</button>
      </div>
    </div>
  `, `
    <button class="btn btn-ghost" id="btn-slots-reset" type="button">恢复默认部位配置</button>
    <button class="btn btn-primary" id="btn-slots-save" type="button">保存部位架构</button>
  `);
}

/* ---------------- Modals: Add Garment / Edit Garment / Lookbook Detail ---------------- */

function openModal(bodyHtml, footerHtml = "") {
  const backdrop = $("modal-backdrop");
  const sheet = $("modal-sheet");
  if (!backdrop || !sheet) return;
  sheet.innerHTML = `<div class="modal-scroll-body">${bodyHtml}</div>${footerHtml ? `<div class="modal-footer">${footerHtml}</div>` : ""}`;
  backdrop.classList.remove("hidden");
  bindLazyImages(sheet);
}

function openOutfitStudioModal(defaultMode = "decompose") {
  const isText = defaultMode === "text";
  const linked = Boolean(ui.solis && ui.solis.linked);
  openModal(`
    <div class="modal-header">
      <div>
        <p class="eyebrow">OUTFIT GENERATION &amp; DECOMPOSITION</p>
        <h3 class="serif-title" style="font-size:26px;">整套穿搭生成与拆件工坊</h3>
      </div>
      <button class="modal-close" id="btn-modal-close" type="button">✕</button>
    </div>

    <div class="segmented" style="margin-bottom:18px;">
      <button class="seg-btn ${!isText ? "active" : ""}" data-os-mode="decompose" type="button">发图自动拆解入库</button>
      <button class="seg-btn ${isText ? "active" : ""}" data-os-mode="text" type="button">文字描述生整套散件</button>
    </div>

    <div id="os-panel-decompose" class="${isText ? "hidden" : ""}">
      <p class="field-hint" style="margin-bottom:14px;">上传全身穿搭照片或角色样图，自动识别全部部位并一次性生成标准单品图，本地切格入库后组装成套。</p>
      <div class="field-group">
        <label class="field-label">上传整套参考图</label>
        <div style="display:flex;gap:10px;align-items:center;">
          <button class="btn btn-sm" id="btn-os-pick-img" type="button">选择整套图片</button>
          <span id="os-img-status" class="field-hint">尚未选取图片</span>
        </div>
      </div>
      <div class="field-group">
        <label class="field-label" for="os-decompose-hint">拆解重点提示（选填）</label>
        <input id="os-decompose-hint" type="text" placeholder="例如：包含外层风衣、高领打底与格纹长裙，忽略手持提袋" />
      </div>
    </div>

    <div id="os-panel-text" class="${!isText ? "hidden" : ""}">
      <p class="field-hint" style="margin-bottom:14px;">用一句话描述整套穿搭风格与单品构成，系统将自动拆解为协调一致的分部位散件，单次生成全部单品图并自动成套。</p>
      <div class="field-group">
        <label class="field-label" for="os-text-desc">整套穿搭创意描述</label>
        <textarea id="os-text-desc" rows="4" placeholder="例如：秋日学院风穿搭，米白色绞花针织开衫搭配樱花粉格纹百褶短裙、白棉中筒袜与深棕玛丽珍小皮鞋"></textarea>
      </div>
    </div>

    <div class="field-group">
      <label class="check-row">
        <input id="os-auto-wear" type="checkbox" checked />
        <span>${linked ? "成套后直接设为今日穿搭并同步 SOLIS 状态槽位" : "成套后直接设为当前穿搭（当前未连接 SOLIS，仅本地生效）"}</span>
      </label>
    </div>

    <div id="os-result-box" class="hidden" style="margin-bottom:14px;"></div>
  `, `
    <button class="btn btn-ghost" onclick="document.getElementById('btn-modal-close').click()" type="button">关闭</button>
    <button class="btn btn-primary ${isText ? "hidden" : ""}" id="btn-os-run-decompose" type="button">开始发图拆解入库</button>
    <button class="btn btn-primary ${!isText ? "hidden" : ""}" id="btn-os-run-text" type="button">开始文字生成整套散件</button>
  `);
}

function openPosterMetaModal(outfitId) {
  const look = (ui.outfits || []).find((o) => o.id === outfitId);
  if (!look) return;
  const pm = posterMetaForLook(look);
  const styles = (ui.schema && ui.schema.poster_styles) || [
    { key: "editorial_bold", label: "现代锋锐（几何框线 · 粗体巨字）" },
    { key: "romantic_serif", label: "梦幻戏剧（柔光斜影 · 优雅衬线）" },
    { key: "oriental_ink", label: "东方诗意（宣纸水墨 · 竖排书法）" },
  ];
  const styleOpts = styles
    .map((s) => `<option value="${escapeHtml(s.key)}" ${pm.poster_style === s.key ? "selected" : ""}>${escapeHtml(s.label)}</option>`)
    .join("");
  openModal(`
    <div class="modal-header">
      <div>
        <p class="eyebrow">EDITORIAL POSTER TYPOGRAPHY</p>
        <h3 class="serif-title" style="font-size:26px;">编辑画报主题文案与视觉风格</h3>
      </div>
      <button class="modal-close" id="btn-modal-close" type="button">✕</button>
    </div>
    <p class="field-hint" style="margin-bottom:14px;">调整「${escapeHtml(look.name)}」在全景画报与分栏画报中的主题题字、英文背字与点缀色。</p>
    <div style="display:grid;grid-template-columns:1fr 1fr;gap:12px;">
      <div class="field-group">
        <label class="field-label" for="pm-theme-zh">中文主题短名（1~5 字）</label>
        <input id="pm-theme-zh" type="text" maxlength="5" value="${escapeHtml(pm.theme_zh)}" placeholder="如：莓云眠 / 绣云鹤" />
      </div>
      <div class="field-group">
        <label class="field-label" for="pm-theme-en">英文巨幅主题字（建议 1~3 词）</label>
        <input id="pm-theme-en" type="text" value="${escapeHtml(pm.theme_en)}" placeholder="如：CLOUD BERRY" />
      </div>
    </div>
    <div style="display:grid;grid-template-columns:1fr 160px;gap:12px;">
      <div class="field-group">
        <label class="field-label" for="pm-poster-style">画报排版风格</label>
        <select id="pm-poster-style">${styleOpts}</select>
      </div>
      <div class="field-group">
        <label class="field-label" for="pm-accent-hex">画报点缀主色</label>
        <div style="display:flex;gap:8px;align-items:center;">
          <input id="pm-accent-picker" type="color" value="${escapeHtml(pm.accent_hex)}" style="width:42px;height:38px;padding:2px;border-radius:6px;border:1px solid var(--hairline);cursor:pointer;" />
          <input id="pm-accent-hex" type="text" value="${escapeHtml(pm.accent_hex)}" style="font-family:var(--font-mono);" />
        </div>
      </div>
    </div>
    <div class="field-group">
      <label class="field-label" for="pm-keywords">关键词标牌（逗号分隔，最多 3 词）</label>
      <input id="pm-keywords" type="text" value="${escapeHtml((pm.keywords || []).join(", "))}" placeholder="如：SOFT, COZY, DREAM" />
    </div>
  `, `
    <button class="btn btn-ghost" onclick="document.getElementById('btn-modal-close').click()" type="button">取消</button>
    <button class="btn btn-primary" id="btn-save-poster-meta" data-outfit-id="${escapeHtml(look.id)}" type="button">保存画报文案与风格</button>
  `);
}

function closeModal() {
  const backdrop = $("modal-backdrop");
  if (backdrop) backdrop.classList.add("hidden");
}

function openAddGarmentModal() {
  const slotOptions = (ui.schema.slots || [])
    .map((s) => `<option value="${escapeHtml(s.key)}">${escapeHtml(s.label_zh)}</option>`)
    .join("");
  const sceneOptions = (ui.schema.scene_types || [])
    .map((sc) => `<option value="${escapeHtml(sc.key)}">${escapeHtml(sc.label)}</option>`)
    .join("");

  openModal(`
    <div class="modal-header">
      <div>
        <p class="eyebrow">GARMENT STUDIO</p>
        <h3 class="serif-title" style="font-size:26px;">单品入库工坊</h3>
      </div>
      <button class="modal-close" id="btn-modal-close" type="button">✕</button>
    </div>

    <div class="segmented" style="margin-bottom:20px;">
      <button class="seg-btn active" data-add-mode="extract" type="button">单件原图提衣</button>
      <button class="seg-btn" data-add-mode="decompose" type="button">整套图一键拆解</button>
      <button class="seg-btn" data-add-mode="generate" type="button">文本创意生成</button>
      <button class="seg-btn" data-add-mode="direct" type="button">直接上传标准图</button>
    </div>

    <div id="ag-common-fields">
      <div style="display:grid;grid-template-columns:1fr 1fr;gap:14px;">
        <div class="field-group">
          <label class="field-label" for="ag-slot">所属服装部位</label>
          <select id="ag-slot">${slotOptions}</select>
        </div>
        <div class="field-group">
          <label class="field-label" for="ag-scene">适用场景</label>
          <select id="ag-scene">${sceneOptions}</select>
        </div>
      </div>

      <div class="field-group">
        <label class="field-label" for="ag-name">单品名称（提衣与文生模式留空则自动识别命名）</label>
        <input id="ag-name" type="text" placeholder="例如：米白珍珠扣麻花针织开衫" />
      </div>
    </div>

    <div id="ag-panel-extract">
      <div class="field-group">
        <label class="field-label">上传原始参考图（可含人物、背景或模特穿搭照）</label>
        <div style="display:flex;gap:10px;align-items:center;">
          <button class="btn btn-sm" id="btn-ag-pick-src" type="button">选择原始图片</button>
          <span id="ag-src-status" class="field-hint">尚未选取图片</span>
        </div>
      </div>
      <div class="field-group">
        <label class="field-label" for="ag-extract-note">指定提取补充说明（可选）</label>
        <input id="ag-extract-note" type="text" placeholder="例如：仅提取图中的外层格纹大衣" />
      </div>
      <div id="ag-extract-compare" class="hidden" style="margin-bottom:16px;">
        <p class="field-label" style="margin-bottom:8px;">提取结果对比（拖动滑块比对原图与棚拍纯底单品）</p>
        <div class="compare-box" id="ag-compare-box" style="--split:50%;">
          <div class="compare-layer"><img id="ag-cmp-before" alt="原始图" /></div>
          <div class="compare-layer compare-after"><img id="ag-cmp-after" alt="提取单品图" /></div>
          <div class="compare-divider"></div>
        </div>
        <input class="compare-range" id="ag-compare-slider" type="range" min="0" max="100" value="50" />
      </div>
    </div>

    <div id="ag-panel-decompose" class="hidden">
      <p class="field-hint" style="margin-bottom:14px;">仅消耗 1 次视觉识图与 1 次网格平铺生图，即可自动识别整套穿搭中的全部散件、本地切片居中入库并组装为完整套装。</p>
      <div class="field-group">
        <label class="field-label">上传整身穿搭图或角色服饰参考图</label>
        <div style="display:flex;gap:10px;align-items:center;">
          <button class="btn btn-sm" id="btn-ag-pick-decompose" type="button">选择整套参考图</button>
          <span id="ag-decompose-status" class="field-hint">尚未选取图片</span>
        </div>
      </div>
      <div class="field-group">
        <label class="field-label" for="ag-decompose-hint">拆解重点提示（选填）</label>
        <input id="ag-decompose-hint" type="text" placeholder="例如：重点提取外套、针织衫与格纹短裙，忽略手中饮品" />
      </div>
      <div class="field-group">
        <label class="check-row">
          <input id="ag-decompose-wear" type="checkbox" checked />
          <span>拆解成套后立即设为今日穿搭并同步 SOLIS 槽位</span>
        </label>
      </div>
      <div id="ag-decompose-result" class="hidden" style="margin-bottom:14px;"></div>
    </div>

    <div id="ag-panel-generate" class="hidden">
      <div class="field-group">
        <label class="field-label" for="ag-gen-desc">单品视觉设计描述</label>
        <textarea id="ag-gen-desc" rows="3" placeholder="详述款式、面料、色彩与剪裁细节，例如：浅卡其色双排扣中长款风衣，微落肩牛角扣设计"></textarea>
      </div>
    </div>

    <div id="ag-panel-direct" class="hidden">
      <div class="field-group">
        <label class="field-label">上传纯色背景标准服装单品图</label>
        <div style="display:flex;gap:10px;align-items:center;">
          <button class="btn btn-sm" id="btn-ag-pick-direct" type="button">选择单品图片</button>
          <span id="ag-direct-status" class="field-hint">尚未选取图片</span>
        </div>
      </div>
      <div class="field-group">
        <label class="field-label" for="ag-direct-desc">外观与材质说明</label>
        <textarea id="ag-direct-desc" rows="2" placeholder="简述单品样式与色彩，供穿搭描述与视觉提示词参考"></textarea>
      </div>
    </div>
  `, `
    <button class="btn btn-ghost" onclick="document.getElementById('btn-modal-close').click()" type="button">关闭</button>
    <button class="btn btn-primary" id="btn-ag-run-extract" data-ag-submit="extract" type="button">开始提取并入库</button>
    <button class="btn btn-primary hidden" id="btn-ag-run-decompose" data-ag-submit="decompose" type="button">智能拆解整套散件并入库</button>
    <button class="btn btn-primary hidden" id="btn-ag-run-generate" data-ag-submit="generate" type="button">生成标准单品图并入库</button>
    <button class="btn btn-primary hidden" id="btn-ag-run-direct" data-ag-submit="direct" type="button">保存单品至衣橱</button>
  `);
}

function openEditGarmentModal(garment) {
  if (!garment) return;
  const sceneOptions = (ui.schema.scene_types || [])
    .map((sc) => `<option value="${escapeHtml(sc.key)}" ${garment.scene_type === sc.key ? "selected" : ""}>${escapeHtml(sc.label)}</option>`)
    .join("");
  const currentClimate = climateBandFromRange(garment.temp_min, garment.temp_max);
  const climateOptions = (ui.schema.climate_bands || [])
    .map((cb) => `<option value="${escapeHtml(cb.key)}" ${currentClimate === cb.key ? "selected" : ""}>${escapeHtml(cb.label)}</option>`)
    .join("");

  openModal(`
    <div class="modal-header">
      <div>
        <p class="eyebrow">EDIT GARMENT</p>
        <h3 class="serif-title" style="font-size:24px;">编辑单品档案</h3>
      </div>
      <button class="modal-close" id="btn-modal-close" type="button">✕</button>
    </div>
    <div style="display:grid;grid-template-columns:180px 1fr;gap:22px;align-items:start;">
      <div class="card-media-box" style="aspect-ratio:1/1;border:1px solid var(--hairline);border-radius:var(--radius-md);padding:12px;">
        <img data-media-id="${escapeHtml(garment.media_id)}" data-sw-thumb-px="480" alt="${escapeHtml(garment.name)}" />
      </div>
      <div>
        <div class="field-group">
          <label class="field-label" for="eg-name">单品名称</label>
          <input id="eg-name" type="text" value="${escapeHtml(garment.name)}" />
        </div>
        <div class="field-group">
          <label class="field-label" for="eg-desc">外观说明</label>
          <textarea id="eg-desc" rows="2">${escapeHtml(garment.description || "")}</textarea>
        </div>
        <div class="field-group">
          <label class="field-label" for="eg-visual">英文视觉提示词</label>
          <input id="eg-visual" type="text" value="${escapeHtml(garment.visual_prompt || "")}" />
        </div>
        <div style="display:grid;grid-template-columns:1fr 1fr;gap:10px;">
          <div class="field-group">
            <label class="field-label" for="eg-scene">场景属性</label>
            <select id="eg-scene">${sceneOptions}</select>
          </div>
          <div class="field-group">
            <label class="field-label" for="eg-climate">适宜体感</label>
            <select id="eg-climate">${climateOptions}</select>
          </div>
        </div>
        <div class="field-group">
          <label class="field-label" for="eg-tags">风格标签（逗号分隔）</label>
          <input id="eg-tags" type="text" value="${escapeHtml((garment.style_tags || []).join(", "))}" />
        </div>
      </div>
    </div>
  `, `
    <button class="btn btn-ghost" onclick="document.getElementById('btn-modal-close').click()" type="button">取消</button>
    <button class="btn" data-open-card-studio="garment" data-card-target-id="${escapeHtml(garment.id)}" type="button">生成装扮卡</button>
    <button class="btn btn-primary" id="btn-eg-save" data-garment-id="${escapeHtml(garment.id)}" type="button">保存单品修订</button>
  `);
}

function openBatchGarmentModal() {
  const sel = (ui.wardrobeBatch && ui.wardrobeBatch.selectedIds) || [];
  if (!sel.length) {
    toast("请先勾选至少一件单品。", true);
    return;
  }
  const sceneOpts = `<option value="">保持原场景不变</option>` + (ui.schema.scene_types || [])
    .map((sc) => `<option value="${escapeHtml(sc.key)}">${escapeHtml(sc.label)}</option>`)
    .join("");
  const climateOpts = `<option value="">保持原温区不变</option>` + (ui.schema.climate_bands || [])
    .map((cb) => `<option value="${escapeHtml(cb.key)}">${escapeHtml(cb.label)}</option>`)
    .join("");
  const seasonChecks = (ui.schema.seasons || [])
    .map(
      (se) => `<label class="check-row" style="margin:0;">
        <input class="batch-season-cb" type="checkbox" value="${escapeHtml(se.key)}" />
        <span>${escapeHtml(se.label)}</span>
      </label>`
    )
    .join("");

  openModal(`
    <div class="modal-header">
      <div>
        <p class="eyebrow">BATCH EDIT GARMENTS</p>
        <h3 class="serif-title" style="font-size:24px;">批量修改单品属性（共 ${sel.length} 件）</h3>
      </div>
      <button class="modal-close" id="btn-modal-close" type="button">✕</button>
    </div>
    <p class="field-hint" style="margin-bottom:14px;">仅修改您指定的属性项；留空或未勾选的维度将保留每件单品的原有配置。</p>
    <div class="field-group">
      <label class="field-label" for="batch-scene">穿着场景</label>
      <select id="batch-scene">${sceneOpts}</select>
    </div>
    <div class="field-group">
      <label class="field-label" for="batch-climate">适用温区</label>
      <select id="batch-climate">${climateOpts}</select>
    </div>
    <div class="field-group">
      <label class="field-label">适用季节（勾选任意项将统一覆盖为所选季节）</label>
      <div style="display:flex;gap:14px;flex-wrap:wrap;padding-top:4px;">${seasonChecks}</div>
    </div>
  `, `
    <button class="btn btn-ghost" onclick="document.getElementById('btn-modal-close').click()" type="button">取消</button>
    <button class="btn btn-primary" id="btn-batch-edit-submit" type="button">应用至所选 ${sel.length} 件单品</button>
  `);
}

async function openLookbookDetailModal(outfitId) {
  const outfit = ui.outfits.find((o) => o.id === outfitId);
  if (!outfit) return;
  const res = await apiGet("photos/list", { outfit_id: outfit.id, limit: "60" });
  const outfitPhotos = res && res.ok ? res.items || [] : [];

  const refOpts = (ui.schema.ref_modes || [])
    .map((rm) => `<option value="${escapeHtml(rm.key)}" ${outfit.ref_mode === rm.key ? "selected" : ""}>${escapeHtml(rm.label)}</option>`)
    .join("");

  const itemsHtml = (outfit.items || [])
    .map((it) => `
      <div style="display:flex;align-items:center;gap:10px;padding:8px;border:1px solid var(--hairline);border-radius:var(--radius-sm);background:var(--bg-canvas);">
        <img data-media-id="${escapeHtml(it.garment.media_id)}" data-sw-thumb-px="180" style="width:48px;height:48px;object-fit:contain;background:var(--bg-studio);border-radius:4px;" />
        <div>
          <div style="font-size:12px;font-weight:600;">${escapeHtml(it.garment.name)}</div>
          <div class="field-hint">${escapeHtml(slotLabel(it.slot))}</div>
        </div>
      </div>`)
    .join("");

  const historyHtml = outfitPhotos.length
    ? outfitPhotos
        .map((p, idx) => `
          <div class="per-outfit-thumb" data-open-outfit-photo="${idx}" title="${escapeHtml(p.intent || photoModeLabel(p.mode))}">
            <img data-media-id="${escapeHtml(p.media_id)}" data-sw-thumb-px="360" alt="${escapeHtml(photoModeLabel(p.mode))}" />
          </div>`)
        .join("")
    : `<p class="field-hint">穿着此套穿搭拍摄的照片尚未留档。</p>`;

  ui.lightboxItems = outfitPhotos;

  openModal(`
    <div class="modal-header">
      <div>
        <p class="eyebrow">LOOKBOOK ARCHIVE · ${escapeHtml(sceneLabel(outfit.scene_type))}</p>
        <h3 class="serif-title" style="font-size:28px;">${escapeHtml(outfit.name)}</h3>
      </div>
      <button class="modal-close" id="btn-modal-close" type="button">✕</button>
    </div>

    <div style="display:grid;grid-template-columns:1fr 1fr;gap:22px;align-items:start;">
      <div>
        ${outfit.tryon_media_id
          ? `<p class="field-label" style="margin-bottom:6px;">试穿定妆照</p><img data-media-id="${escapeHtml(outfit.tryon_media_id)}" style="border-radius:var(--radius-md);border:1px solid var(--hairline);margin-bottom:14px;" />`
          : `<p class="field-hint" style="margin-bottom:10px;">尚未生成试穿定妆照，可点击右侧按钮即时生成。</p>`}
        <p class="field-label" style="margin-bottom:6px;">动态穿搭参考板</p>
        <img data-media-id="${escapeHtml(outfit.collage_media_id)}" style="border-radius:var(--radius-md);border:1px solid var(--hairline);" />
      </div>
      <div>
        <p class="field-label">穿搭叙事说明</p>
        <p style="color:var(--ink-secondary);margin-top:4px;">${escapeHtml(outfit.description || "暂无描述。")}</p>

        <div class="field-group">
          <label class="field-label" for="lb-ref-mode">摄影参考图策略</label>
          <select id="lb-ref-mode" data-outfit-id="${escapeHtml(outfit.id)}">${refOpts}</select>
        </div>

        <p class="field-label" style="margin-bottom:8px;">单品构成清单（${(outfit.items || []).length} 件）</p>
        <div class="per-outfit-pieces-list">${itemsHtml}</div>
      </div>
    </div>

    <hr style="border:none;border-top:1px solid var(--hairline);margin:24px 0 18px;" />
    <p class="eyebrow">OUTFIT PHOTOGRAPHY HISTORY</p>
    <h4 class="serif-title" style="font-size:20px;">穿着此套穿搭的历史影像作品（${outfitPhotos.length} 幅）</h4>
    <div class="per-outfit-photos">${historyHtml}</div>
  `, `
    <button class="btn btn-ghost" style="color:var(--accent-crimson);margin-right:auto;" data-del-look="${escapeHtml(outfit.id)}" type="button">删除套装</button>
    <button class="btn btn-ghost" data-edit-look="${escapeHtml(outfit.id)}" type="button">搭配工坊</button>
    <button class="btn" data-open-card-studio="outfit" data-card-target-id="${escapeHtml(outfit.id)}" type="button">套装卡</button>
    <button class="btn btn-accent" data-modal-tryon="${escapeHtml(outfit.id)}" type="button">${outfit.tryon_media_id ? "重绘立绘" : "生成立绘"}</button>
    <button class="btn btn-primary btn-wear-fixed" data-wear-look="${escapeHtml(outfit.id)}" type="button">${ui.activeOutfit && ui.activeOutfit.id === outfit.id ? "同步今日穿搭" : "设为今日穿搭"}</button>
  `);
}

const BUILTIN_TRYON_SCENE_PRESETS = [
  {
    label: "雨夜水边灯影",
    value:
      "临水古旧石砌矮护栏与湿润青石台阶一角，斜倚着雕花复古铸铁路灯，暖金色晕光穿透细密斜织的雨丝，脚下浅浅水洼与河面泛起冷蓝与琥珀交错的倒影涟漪，散落几片濡湿深色落叶与零星水雾光斑，人物可轻倚护栏或执透明长柄雨伞，冷暖双色轮廓光勾勒发丝与衣褶",
  },
  {
    label: "高定杂志光影",
    value:
      "高定时装大片视觉构成，人物身后错落立着拉丝香槟金几何画框、半透明长虹玻璃屏风与斜切建筑光柱，地面投射利落修长的建筑斜影，空气中漂浮极细微的尘埃光粒，构图张力十足、层次丰富且克制高级",
  },
  {
    label: "复古雕花拱窗",
    value:
      "半幅欧式雕花石砌拱形落地窗与暗纹丝绒窗帘一角，金色午后斜阳穿过格子窗棂在人物衣裙与复古拼花木地板上投下菱形光斑，窗台摆放黄铜烛台、精装旧书与垂落常春藤枝蔓，静谧华丽充满电影质感",
  },
  {
    label: "暮色海岸栈道",
    value:
      "一段海边做旧原木栈道与白色系绳护栏一角，脚边轻拍着泛着碎金与淡紫微光的浅海浪花，远景虚化出暮色橘粉与深蓝交界的海平线光晕，海风吹起发丝、缎带与裙摆，飘散细碎水汽与逆光轮廓金边",
  },
  {
    label: "法式街角露台",
    value:
      "欧洲街角露天咖啡馆的大理石圆桌、藤编雕花椅与深绿条纹遮阳篷一角，桌上陈设骨瓷茶具、折页外文报与玻璃花瓶里的浅色玫瑰，斑驳梧桐树影与暖阳柔和洒在身上，浪漫惬意且细节饱满",
  },
  {
    label: "暗夜剧场帷幕",
    value:
      "华丽复古歌剧院一角，厚重深红或深靛垂坠丝绒大幕由金色流苏束带半挽，配以雕花黑铁艺复古灯架、散落的乐谱页与微亮水晶吊灯残影，戏剧性顶侧聚光灯勾勒出明暗对比强烈的立体轮廓与漂浮金粉光尘",
  },
  {
    label: "中式烟雨竹廊",
    value:
      "青瓦飞檐下的曲折木格回廊与一角太湖石小景，廊柱旁探出几竿修长翠竹与垂落水珠的竹叶，湿润青砖地面映出朦胧天光与一盏微亮纸灯笼的暖影，半透明素纱幔随微风轻扬，飘散淡薄水墨山雾与零星竹叶，典雅清逸且东方留白层次分明",
  },
  {
    label: "赛博霓虹天台",
    value:
      "雨后微湿的都市天台一角，工业风铁丝网护栏与错落金属通风管道构成硬朗空间纵深，身旁亮着青紫与洋红双色渐变的全息霓虹灯牌与发光标语灯箱，地面反光水渍倒映赛博霓虹光带，空气中漂浮微亮雨雾粒子与冷冽电光轮廓边，极具街头时尚张力",
  },
  {
    label: "琉璃温室花房",
    value:
      "复古铸铁白色玻璃花房一角，弧形雕花穹顶铁艺框架与爬满藤蔓的玻璃窗棂透进通透日光，错落摆放着青苔陶盆、盛放的绣球与悬垂蕨类绿植，木质花架上陈设黄铜喷水壶与透明玻璃标本瓶，柔和丁达尔光束穿过枝叶洒落斑驳绿影与微光花粉",
  },
  {
    label: "星轨天文穹顶",
    value:
      "古典观测台一角，黄铜打造的立体浑天仪环轨与半幅彩绘星象拱壁在人物身后交错展开，身侧立着雕花实木星图桌与复古黄铜望远镜，几张绘有烫金星座图谱的羊皮纸随微风半浮在空中，深邃钴蓝与香槟金星尘光晕环绕四周，神秘华丽充满幻想仪式感",
  },
  {
    label: "冬日雪境林间",
    value:
      "覆盖厚厚新雪的北欧松枝拱门与古旧木质篱笆一角，枝头垂挂晶莹冰凌与零星红果，脚下踩着微陷的蓬松积雪与一盏散发暖橘烛火的复古铜提灯，细碎雪花在冷冽淡蓝冬日天光中轻舞飞扬，暖灯逆光勾勒发丝与绒边，形成通透冷暖对比",
  },
  {
    label: "复古黑胶唱片角",
    value:
      "暖调复古黑胶听音角，胡桃木格栅墙面与错落摆放的黑胶唱片封面构成丰富纵深，旁侧木质边几上放着旋转中的黑胶唱机、黄铜台灯与半杯折射琥珀光晕的冰镇苏打，百叶窗漏进暖橙黄昏斜光，带有细腻胶片颗粒感与慵懒摩登气息",
  },
];

function _renderTryonCustomPresetsHtml() {
  const custom = Array.isArray((ui.settings || {}).tryon_scene_presets) ? ui.settings.tryon_scene_presets : [];
  if (!custom.length) {
    return `<p class="field-hint" style="margin:4px 0 0;">尚无自定义预设；在上方输入喜欢的提示词后可一键保存复用。</p>`;
  }
  return `<div class="tryon-preset-grid">
    ${custom
      .map(
        (p) => `<span class="tryon-custom-chip">
          <button class="tryon-custom-chip-pick" type="button" data-tryon-preset="${escapeHtml(p.value || "")}" title="${escapeHtml(p.value || "")}">${escapeHtml(p.label || "自定义预设")}</button>
          <button class="tryon-custom-chip-del" type="button" data-del-tryon-preset="${escapeHtml(p.id || "")}" title="删除此预设" aria-label="删除预设">✕</button>
        </span>`
      )
      .join("")}
  </div>`;
}

function openTryonStudioModal(outfitId, source = "lookbook") {
  const outfit = (ui.outfits || []).find((x) => x.id === outfitId) || { id: outfitId, name: "当前套装" };
  const chipsHtml = BUILTIN_TRYON_SCENE_PRESETS
    .map(
      (p) =>
        `<button class="btn btn-sm" type="button" data-tryon-preset="${escapeHtml(p.value)}" title="${escapeHtml(p.value)}" style="font-size:12px;">${escapeHtml(p.label)}</button>`
    )
    .join("");

  openModal(
    `
    <div class="modal-header">
      <div>
        <p class="eyebrow">PORTRAIT ART DIRECTION</p>
        <h3 class="serif-title" style="font-size:24px;">${outfit.tryon_media_id ? "重绘套装立绘" : "生成套装立绘"} · ${escapeHtml(outfit.name || "")}</h3>
      </div>
      <button class="modal-close" id="btn-modal-close" type="button">✕</button>
    </div>
    <p class="field-hint" style="margin-bottom:14px;">
      留空时将由 AI 根据本套穿搭的风格与色系自动策划不重样的专属局部置景与姿态；也可以填写你想看的场景或氛围偏好，并保存为常用预设。
    </p>
    <div class="field-group">
      <label class="field-label" for="tryon-scene-note">场景 / 姿态 / 光影偏好（选填）</label>
      <textarea id="tryon-scene-note" rows="3" placeholder="留空自动智能策划，例如：雨夜路灯与水洼倒影、中式烟雨竹廊、赛博霓虹天台…"></textarea>
      <div class="tryon-save-preset-row">
        <input id="tryon-preset-name" type="text" maxlength="16" placeholder="预设名称（如：樱花神社黄昏，留空自动截取）" />
        <button class="btn btn-sm" id="btn-save-tryon-preset" type="button">保存为预设</button>
      </div>
    </div>
    <div class="field-group">
      <label class="field-label">我的自定义预设</label>
      <div id="tryon-custom-presets-box">${_renderTryonCustomPresetsHtml()}</div>
    </div>
    <div class="field-group" style="margin-bottom:4px;">
      <label class="field-label">内置风格灵感（共 ${BUILTIN_TRYON_SCENE_PRESETS.length} 套 · 点击填入，可再修改）</label>
      <div class="tryon-preset-grid">${chipsHtml}</div>
    </div>
  `,
    `
    <button class="btn btn-ghost" id="btn-modal-close-footer" type="button">取消</button>
    <button class="btn btn-primary" id="btn-confirm-tryon" data-tryon-oid="${escapeHtml(outfitId)}" data-tryon-source="${escapeHtml(source)}" type="button">${outfit.tryon_media_id ? "立即重绘立绘" : "立即生成立绘"}</button>
  `
  );
}

function openCardStudioModal() {
  const d = ui.cardDraft || {};
  const isOutfit = d.kind === "outfit";
  const targetObj = isOutfit
    ? (ui.outfits || []).find((o) => o.id === d.targetId)
    : (ui.garments || []).find((g) => g.id === d.targetId);
  if (!targetObj) {
    toast("未找到要生成卡片的对象。", true);
    return;
  }
  const allStyles = (ui.schema && ui.schema.card_styles) || [
    { key: "style_1", label: "风格 1" },
    { key: "style_2", label: "风格 2" },
    { key: "style_3", label: "风格 3" },
    { key: "style_4", label: "风格 4" },
    { key: "style_5", label: "风格 5" },
    { key: "style_6", label: "风格 6" },
  ];
  const styles = allStyles.filter((st) => !st.target || st.target === "both" || st.target === d.kind);
  const maxLen = Number((ui.schema && ui.schema.max_author_len) || 20);
  const hasTryon = Boolean(isOutfit && targetObj.tryon_media_id);
  const effVisual = isOutfit ? (d.visualMode === "tryon" && hasTryon ? "tryon" : "collage") : "garment";
  const styleBtns = styles
    .map((st) => {
      const tipParts = [];
      if (st.description) tipParts.push(st.description);
      if (st.builtin === false && st.author) tipParts.push(`BY ${st.author}`);
      const tipAttr = tipParts.length ? ` title="${escapeHtml(tipParts.join(" · "))}"` : "";
      return `<button type="button" class="btn btn-sm ${d.style === st.key ? "btn-primary" : ""}" data-card-style="${escapeHtml(st.key)}"${tipAttr}>${escapeHtml(st.label)}</button>`;
    })
    .join("");
  const zoomNum = Math.max(0.75, Math.min(2.8, Number(d.cropZoom || 1.0)));
  const zoomPct = Math.round(zoomNum * 100);
  const featherPx = Math.max(0, Math.min(40, Math.round(Number(d.feather || 0))));
  const m = d.metrics || { base_w_pct: 90, base_h_pct: 90, y_bias_pct: -5 };
  const txPct = (Number(d.cropX || 0) * 45).toFixed(3);
  const tyPct = (Number(d.cropY || 0) * 45 + Number(m.y_bias_pct || 0)).toFixed(3);
  const hasLayers = Boolean(d.bgUrl && d.heroUrl && d.fgUrl);

  const stageInnerHtml = hasLayers
    ? `
        <img id="card-layer-bg" class="card-layer-bg" src="${d.bgUrl}" alt="" draggable="false" />
        <div id="card-layer-hero-pan" class="card-layer-hero-pan" style="transform:translate3d(${txPct}%, ${tyPct}%, 0);">
          <img id="card-layer-hero-img" class="card-layer-hero-img" src="${d.heroUrl}" alt="主体构图" draggable="false" style="width:${Number(m.base_w_pct || 90).toFixed(3)}%;height:${Number(m.base_h_pct || 90).toFixed(3)}%;transform:translate(-50%, -50%) scale(${zoomNum.toFixed(3)});" />
        </div>
        <img id="card-layer-fg" class="card-layer-fg" src="${d.fgUrl}" alt="" draggable="false" />
      `
    : `<div class="card-studio-empty">
         <p class="eyebrow" style="margin:0 0 6px;">COMPOSING</p>
         <p class="field-hint" style="margin:0;">正在载入 1:1 分层卡面…</p>
       </div>`;

  const fontStatus = (ui.schema && ui.schema.font_status) || { ok: true, hint: "" };
  const fontWarnHtml =
    fontStatus && fontStatus.ok === false && fontStatus.hint
      ? `<div class="font-warn-banner">${escapeHtml(fontStatus.hint)}</div>`
      : "";

  openModal(`
    <div class="modal-header">
      <div>
        <p class="eyebrow">${isOutfit ? "OUTFIT CARD STUDIO" : "GARMENT CARD STUDIO"}</p>
        <h3 class="serif-title" style="font-size:24px;">${isOutfit ? "套装典藏卡" : "装扮典藏卡"}</h3>
      </div>
      <button class="modal-close" id="btn-modal-close" type="button">✕</button>
    </div>
    ${fontWarnHtml}

    <div class="card-studio-layout">
      <div>
        <div class="card-live-stage is-draggable" id="card-live-stage" title="直接在卡面内拖拽移动主体，滚轮缩放大小（与最终导出 1:1 对齐）">
          ${stageInnerHtml}
          <span class="card-preview-loading hidden" id="card-preview-loading">更新卡面…</span>
        </div>
        <div class="card-crop-bar">
          <span class="field-hint" style="margin:0;white-space:nowrap;">缩放 <strong id="card-zoom-val" class="tabular">${zoomPct}%</strong></span>
          <input id="card-crop-zoom" type="range" min="75" max="280" step="5" value="${zoomPct}" style="flex:1;" />
          <button class="btn btn-sm btn-ghost" id="btn-card-reset-crop" type="button">重置</button>
        </div>
        <div class="card-crop-bar" style="margin-top:6px;">
          <span class="field-hint" style="margin:0;white-space:nowrap;">边缘羽化 <strong id="card-feather-val" class="tabular">${featherPx}px</strong></span>
          <input id="card-feather" type="range" min="0" max="40" step="2" value="${featherPx}" style="flex:1;" />
        </div>
        <p class="field-hint" style="margin:6px 0 0;font-size:11px;">直接在卡面内拖拽移动、滚轮或滑杆缩放，调节羽化半径可让立绘边缘柔和融入卡面。</p>
      </div>
      <div class="card-studio-controls">
        <div class="field-group">
          <label class="field-label" for="card-title-input">${isOutfit ? "套装名称" : "单品名称"}</label>
          <input id="card-title-input" type="text" maxlength="36" placeholder="输入卡面中文名称" value="${escapeHtml(d.title || targetObj.name || "")}" />
        </div>
        <div class="field-group">
          <label class="field-label" for="card-subtitle-input">英文标题 / 副标题</label>
          <input id="card-subtitle-input" type="text" maxlength="48" placeholder="例如：SAKURA PRELUDE" value="${escapeHtml(d.subtitle || "")}" />
        </div>
        <div class="field-group">
          <label class="field-label">卡面版式</label>
          <div style="display:flex;flex-wrap:wrap;gap:8px;">${styleBtns}</div>
        </div>
        ${
          isOutfit
            ? `<div class="field-group">
                 <label class="field-label">主视觉内容</label>
                 <div style="display:flex;gap:8px;flex-wrap:wrap;">
                   <button type="button" class="btn btn-sm ${effVisual === "tryon" ? "btn-primary" : ""}" data-card-visual="tryon" ${hasTryon ? "" : "disabled"} title="${hasTryon ? "以套装全身立绘作为卡面主图" : "当前套装尚未生成全身立绘"}">全身立绘</button>
                   <button type="button" class="btn btn-sm ${effVisual === "collage" ? "btn-primary" : ""}" data-card-visual="collage">单品散件拼图</button>
                 </div>
               </div>`
            : ""
        }
        <div class="field-group">
          <label class="check-row" style="margin-bottom:6px;">
            <input id="card-show-author" type="checkbox" ${d.showAuthor !== false ? "checked" : ""} />
            <span>显示作者署名（最多 ${maxLen} 字）</span>
          </label>
          <input id="card-author-input" type="text" maxlength="${maxLen}" placeholder="作者署名" value="${escapeHtml(d.authorName || "")}" />
        </div>
        ${
          isOutfit
            ? `<div class="field-group">
                 <label class="check-row" style="margin-bottom:6px;">
                   <input id="card-show-model" type="checkbox" ${d.showModel !== false ? "checked" : ""} />
                   <span>显示模特名（默认当前角色名）</span>
                 </label>
                 <input id="card-model-input" type="text" maxlength="${maxLen}" placeholder="模特名" value="${escapeHtml(d.modelName || "")}" />
               </div>`
            : ""
        }
      </div>
    </div>
  `, `
    <button class="btn btn-ghost" onclick="document.getElementById('btn-modal-close').click()" type="button">关闭</button>
    <button class="btn btn-primary" id="btn-card-download" type="button" ${hasLayers ? "" : "disabled"}>下载 PNG 典藏卡</button>
  `);
}

function openCardImportPreviewModal() {
  const draft = ui.cardImportDraft || {};
  const pv = draft.preview;
  if (!pv) return;
  const isOutfit = pv.card_type === "outfit";
  const itemsHtml = (pv.items || [])
    .map(
      (it) => `
        <div class="card-import-item">
          <div class="card-import-thumb">
            ${it.thumb_url ? `<img src="${it.thumb_url}" alt="${escapeHtml(it.name || "")}" />` : ""}
          </div>
          <div style="min-width:0;">
            <div style="font-size:12px;font-weight:600;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">${escapeHtml(it.name || "单品")}</div>
            <div class="field-hint" style="margin:0;">${escapeHtml(slotLabel(it.slot))}</div>
          </div>
        </div>`
    )
    .join("");

  openModal(`
    <div class="modal-header">
      <div>
        <p class="eyebrow">IMPORT CARD PREVIEW</p>
        <h3 class="serif-title" style="font-size:24px;">确认导入${isOutfit ? "套装卡" : "装扮卡"}</h3>
      </div>
      <button class="modal-close" id="btn-modal-close" type="button">✕</button>
    </div>

    <div style="display:flex;flex-wrap:wrap;gap:8px;margin-bottom:10px;">
      <span class="status-pill status-linked">${isOutfit ? "套装卡" : "装扮卡"}</span>
      ${pv.author_name ? renderEditorialBadge("DESIGNED BY", pv.author_name, { accent: true }) : ""}
      ${pv.model_name ? renderEditorialBadge("MODEL", pv.model_name) : ""}
      <span class="tag">${escapeHtml(sceneLabel(pv.scene_type))} · ${escapeHtml(climateLabelFromRange(pv.temp_min, pv.temp_max))}</span>
    </div>

    <h4 class="serif-title" style="font-size:20px;margin:6px 0;">${escapeHtml(pv.name || "未命名")}</h4>
    <p class="field-hint" style="margin-bottom:14px;">${escapeHtml(pv.description || "无附带描述。")}</p>

    <p class="field-label" style="margin-bottom:8px;">包含单品（${(pv.items || []).length} 件）</p>
    <div class="card-import-pieces">${itemsHtml}</div>
  `, `
    <button class="btn btn-ghost" onclick="document.getElementById('btn-modal-close').click()" type="button">取消</button>
    <button class="btn btn-primary" id="btn-card-confirm-import" type="button">确认导入到我的衣橱</button>
  `);
}

