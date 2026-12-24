/**
 * SOLIS Atelier Lookbook — Interactive Guide Hub & Step-by-Step Actionable Spotlight Tours (v4.1)
 */

const TOUR_STORAGE_KEY = "solis-wardrobe-tour-done-v4";

function _hl(text) {
  return `<mark class="tour-hl">${escapeHtml(text)}</mark>`;
}

function _isVisibleEl(el) {
  if (!el || typeof el.getBoundingClientRect !== "function") return false;
  if (el.closest && el.closest(".hidden, [hidden]")) return false;
  const r = el.getBoundingClientRect();
  return r.width > 2 && r.height > 2;
}

function _pickVisible(...selectors) {
  for (const sel of selectors) {
    if (!sel) continue;
    const nodes = document.querySelectorAll(sel);
    for (const node of nodes) {
      if (_isVisibleEl(node)) return node;
    }
  }
  return null;
}

function _ensureLookbookMode(mode) {
  if (ui.lookbookViewMode !== mode) {
    ui.lookbookViewMode = mode;
    if (ui.tab === "lookbook") renderLookbookView();
  }
}

function _switchPolicyPage(pageKey) {
  const btn = document.querySelector(`#modal-sheet [data-policy-page="${pageKey}"]`);
  if (btn && typeof btn.click === "function") {
    btn.click();
  }
}

function _computeSetupProgress() {
  const providers = (ui.settings || {}).providers || {};
  const pool = Array.isArray(providers.photo_pool) && providers.photo_pool.length
    ? providers.photo_pool
    : (providers.photo ? [providers.photo] : []);
  const hasProvider = pool.some(
    (p) =>
      p &&
      p.enabled !== false &&
      String(p.base_url || "").trim() &&
      String(p.model || "").trim() &&
      (p.api_key_configured || String(p.api_key || "").trim())
  );
  const prof = ui.profile || {};
  const hasProfile = Boolean(
    (Array.isArray(prof.ref_media_ids) && prof.ref_media_ids.length > 0) ||
      String(prof.primary_ref_media_id || "").trim() ||
      String(prof.appearance_text || "").trim()
  );
  const hasOutfit = Array.isArray(ui.outfits) && ui.outfits.length > 0;
  const doneCount = (hasProvider ? 1 : 0) + (hasProfile ? 1 : 0) + (hasOutfit ? 1 : 0);
  return { hasProvider, hasProfile, hasOutfit, doneCount, allDone: doneCount === 3 };
}

const GUIDE_TRACKS = {
  quickstart: {
    id: "quickstart",
    title: "三步快速上手：从零拍出第一张立绘",
    subtitle: "跟着聚光灯点完这 3 步，立刻就能换装与拍照",
    steps: [
      {
        tab: "settings",
        closeModalBefore: true,
        target: () => _pickVisible("#view-settings #btn-open-providers-modal", "#view-settings .settings-summary-grid"),
        title: "第 1 步：打开供应商配置",
        descHtml: `点一下高亮的 ${_hl("配置供应商")} 按钮，进入生图与识图模型配置。`,
        actionHint: "直接点击高亮按钮，聚光灯会自动带你进弹窗下一步。",
        autoAdvanceOnClick: true,
        openTrigger: () => _pickVisible("#view-settings #btn-open-providers-modal"),
      },
      {
        tab: "settings",
        target: () => _pickVisible("#modal-sheet #prov-pool-list .prov-pool-card", "#modal-sheet"),
        title: "填写生图接口与模型",
        descHtml: `填好 ${_hl("Base URL")}、${_hl("API Key")} 与 ${_hl("生图模型")}（可点 ${_hl("测试连通")} 校验），再点右下角 ${_hl("保存")} 即可。`,
        actionHint: "填完后点右下角保存按钮，或点「下一步」去设角色形象。",
        autoAdvanceSelector: "#btn-save-settings",
      },
      {
        tab: "settings",
        closeModalBefore: true,
        target: () =>
          _pickVisible(
            "#view-settings #btn-open-turnaround-modal",
            "#view-settings #btn-open-profile-modal",
            "#view-settings .settings-summary-grid"
          ),
        title: "第 2 步：设定角色形象",
        descHtml: `点击高亮按钮打开 ${_hl("四视图工坊")} 或 ${_hl("形象档案")}，上传角色图或输入外貌自动生成四视图 + 头肩图。`,
        actionHint: "点高亮按钮打开后，聚光灯会继续定位弹窗内的操作区。",
        autoAdvanceOnClick: true,
        openTrigger: () =>
          _pickVisible("#view-settings #btn-open-turnaround-modal", "#view-settings #btn-open-profile-modal"),
      },
      {
        tab: "settings",
        target: () =>
          _pickVisible(
            "#modal-sheet #btn-ta-generate",
            "#modal-sheet #btn-upload-ref-img",
            "#modal-sheet #btn-save-profile",
            "#modal-sheet"
          ),
        title: "上传或生成角色参考图",
        descHtml: `在这里 ${_hl("上传参考图")} 或点 ${_hl("生成四视图")} 并入库，后续立绘与拍照都会按此保持长相一致。`,
        actionHint: "完成设置后点「下一步」，装入第一套衣服。",
      },
      {
        tab: "wardrobe",
        closeModalBefore: true,
        target: () =>
          _pickVisible(
            "#view-wardrobe #btn-empty-init-starter",
            "#view-wardrobe #btn-io-menu-toggle",
            "#view-wardrobe .header-actions"
          ),
        title: "第 3 步：装入第一套衣服",
        descHtml: `点高亮的 ${_hl("导入 / 导出 ▾")}，在菜单里选 ${_hl("装载内置示例衣橱")} 快速体验，或导入别人的服装卡；也可点旁边 ${_hl("整套拆解 / 生成")} 传图拆件。`,
        actionHint: "点高亮按钮展开菜单即可看到「装载内置示例衣橱」！完成后回到指引目录探索更多玩法。",
      },
    ],
  },

  add_clothes: {
    id: "add_clothes",
    group: "添衣与搭配",
    title: "如何快速添新衣服？",
    subtitle: "整套图一键拆解、文字生成整套，或单品入库",
    steps: [
      {
        tab: "lookbook",
        closeModalBefore: true,
        target: () => _pickVisible("#view-lookbook #btn-open-outfit-studio", "#view-lookbook .header-actions"),
        title: "打开「整套拆解 / 生成」",
        descHtml: `点击高亮的 ${_hl("整套拆解 / 生成")} 按钮，传整套穿搭图自动拆件，或用文字一键生成整套协调单品。`,
        actionHint: "点一下高亮按钮，继续看弹窗里的操作。",
        autoAdvanceOnClick: true,
        openTrigger: () => _pickVisible("#view-lookbook #btn-open-outfit-studio"),
      },
      {
        tab: "lookbook",
        target: () => _pickVisible("#modal-sheet #btn-os-pick-img", "#modal-sheet #btn-os-run-decompose", "#modal-sheet"),
        title: "选图拆解或切换文字生成",
        descHtml: `点 ${_hl("选择整套参考图")} 即可自动识别拆件成套；切到上方 ${_hl("文字生成")} 标签可直接描述风格生衣。`,
        actionHint: "如果想只加单件衣服，点「下一步」看单品入库入口。",
      },
      {
        tab: "wardrobe",
        closeModalBefore: true,
        target: () => _pickVisible("#view-wardrobe #btn-open-add-garment", "#view-wardrobe .header-actions"),
        title: "单独入库某一件单品",
        descHtml: `点高亮的 ${_hl("新增单品")}，支持传原图抠件、直传平铺图或纯文字生成单件衣物。`,
        actionHint: "直接点击高亮按钮即可打开单品入库弹窗。",
      },
    ],
  },

  mix_and_tryon: {
    id: "mix_and_tryon",
    group: "添衣与搭配",
    title: "如何混搭新套装、修改已有套装与生成立绘？",
    subtitle: "修改已有套装、搭配工坊混搭、保存与绘制全身立绘",
    steps: [
      {
        tab: "lookbook",
        closeModalBefore: true,
        target: () => _pickVisible('#view-lookbook [data-lookbook-mode="grid"]', "#view-lookbook .header-actions"),
        title: "修改已有套装：切到「列表编辑」",
        descHtml: `想改已有套装时，点首页的 ${_hl("列表编辑")}（或在画报更多菜单点 ${_hl("赴搭配工坊编辑")}），即可挑选套装载入修改。`,
        actionHint: "点一下高亮的「列表编辑」试试，聚光灯会自动带你进下一步。",
        autoAdvanceOnClick: true,
        openTrigger: () => _pickVisible('#view-lookbook [data-lookbook-mode="grid"]'),
      },
      {
        tab: "lookbook",
        beforeEnter: () => _ensureLookbookMode("grid"),
        target: () =>
          _pickVisible(
            "#view-lookbook [data-edit-look]",
            "#view-lookbook #btn-open-outfit-studio",
            "#view-lookbook .editorial-grid"
          ),
        title: "点任意套装的「编辑」载入工坊",
        descHtml: () =>
          ui.outfits && ui.outfits.length
            ? `点击高亮套装卡片的 ${_hl("编辑")} 按钮，会把整套衣服载入搭配工坊，改完单品、名称或季节后保存即覆盖更新。`
            : `当前还没有套装，先点 ${_hl("整套拆解 / 生成")} 或去搭配工坊保存第一套，之后每套都可以点 ${_hl("编辑")} 随时修改。`,
        actionHint: "点「编辑」或直接点「下一步」前往搭配工坊看怎么混搭新套装。",
        autoAdvanceOnClick: true,
      },
      {
        tab: "atelier",
        closeModalBefore: true,
        target: () => _pickVisible("#view-atelier .atelier-grid > aside:first-child", "#view-atelier"),
        title: "搭配工坊：按部位勾选单品",
        descHtml: `勾选 ${_hl("连衣裙")} 或 ${_hl("上衣 + 下装")} 再配鞋袜配饰，右侧拼图板实时预览并支持 ${_hl("拖拽调整顺序")}。`,
        actionHint: "现在就可以直接点左侧单品体验混搭。",
      },
      {
        tab: "atelier",
        target: () => _pickVisible("#view-atelier #btn-save-outfit", "#view-atelier #btn-gen-tryon", "#view-atelier .atelier-actions"),
        title: "保存套装并生成全身立绘",
        descHtml: `搭完点 ${_hl("保存套装")}，再点 ${_hl("生成全身立绘")} 即可选场景出图；历史立绘都会保留在首页随时切换。`,
        actionHint: "可直接点击高亮按钮保存或生成立绘。",
      },
    ],
  },

  share_cards: {
    id: "share_cards",
    group: "添衣与搭配",
    title: "如何分享或导入别人的服装？",
    subtitle: "导入卡片/服装包，以及制作分享单品装扮卡与整套套装卡",
    steps: [
      {
        tab: "wardrobe",
        closeModalBefore: true,
        target: () => _pickVisible("#view-wardrobe #btn-io-menu-toggle", "#view-wardrobe .header-actions"),
        title: "第 1 步：导入别人分享的卡片或服装包",
        descHtml: `点击高亮的 ${_hl("导入 / 导出 ▾")}，即可 ${_hl("导入装扮卡 / 套装卡（.png）")} 或 ${_hl("导入服装包（.zip）")}，新手也可在这里装载示例衣橱。`,
        actionHint: "可以点一下高亮菜单看看导入选项，再点「下一步」学如何分享自己的单品。",
      },
      {
        tab: "wardrobe",
        closeModalBefore: true,
        target: () =>
          _pickVisible(
            '#view-wardrobe [data-open-card-studio="garment"]',
            "#view-wardrobe #btn-open-add-garment",
            "#view-wardrobe .header-actions"
          ),
        title: "第 2 步：分享单品（装扮卡工坊）",
        descHtml: () =>
          ui.garments && ui.garments.length
            ? `点击单品上的 ${_hl("装扮卡")} 按钮，进入 1:1 卡面工坊自由 ${_hl("换版式 / 拖拽缩放 / 调羽化")}，导出的 PNG 自带完整单品数据。`
            : `衣橱里目前还没有单品，先点 ${_hl("新增单品")}（或导入示例衣橱），入库后每件单品下方都会出现 ${_hl("装扮卡")} 分享按钮。`,
        actionHint: "点高亮按钮可直接体验，点「下一步」看如何分享整套套装。",
      },
      {
        tab: "lookbook",
        closeModalBefore: true,
        beforeEnter: () => _ensureLookbookMode("poster"),
        target: () =>
          _pickVisible(
            '#view-lookbook [data-open-card-studio="outfit"]',
            "#view-lookbook #btn-open-outfit-studio",
            "#view-lookbook .header-actions"
          ),
        title: "第 3 步：分享整套穿搭（套装卡）",
        descHtml: () =>
          ui.outfits && ui.outfits.length
            ? `在首页套装下方点 ${_hl("生成套装卡")}，可以把整套穿搭连同所有单品打包进一张精美 PNG 卡片发给别人，对方导入即可穿走全套。`
            : `当前还没有成套穿搭，先用 ${_hl("整套拆解 / 生成")} 创建一套后，首页下方就会出现 ${_hl("生成套装卡")} 一键分享整套。`,
        actionHint: "点击高亮按钮即可打开套装卡工坊体验。",
      },
    ],
  },

  cutout_and_quality: {
    id: "cutout_and_quality",
    group: "立绘与画质",
    title: "如何调整抠图方式与出图画质？",
    subtitle: "立绘抠图引擎、L0 去噪，以及供应商分辨率与渲染画质设置",
    steps: [
      {
        tab: "settings",
        closeModalBefore: true,
        target: () => _pickVisible("#view-settings #btn-open-portrait-settings", "#view-settings #btn-open-policy-modal"),
        title: "第 1 步：打开「立绘与画质」设置",
        descHtml: `点击高亮的 ${_hl("立绘与画质")} 按钮，直达立绘抠图引擎与去噪设置页。`,
        actionHint: "点一下高亮按钮，聚光灯会自动定位到弹窗里的抠图引擎选项。",
        autoAdvanceOnClick: true,
        openTrigger: () => _pickVisible("#view-settings #btn-open-portrait-settings", "#view-settings #btn-open-policy-modal"),
      },
      {
        tab: "settings",
        beforeEnter: () => _switchPolicyPage("portrait"),
        target: () => _pickVisible("#modal-sheet #cfg-cutout-mode", "#modal-sheet"),
        title: "第 2 步：选择抠图引擎与 L0 去噪",
        descHtml: `这里可切换 ${_hl("自适应幕布")} / ${_hl("原生透明底")} / ${_hl("本机 AI")} / ${_hl("远程抠图")}，下方还能开启多档位 ${_hl("L0 平滑去噪")}。`,
        actionHint: "调好后点右下角保存；点「下一步」看如何分别设置分辨率与画质。",
      },
      {
        tab: "settings",
        closeModalBefore: true,
        target: () => _pickVisible("#view-settings #btn-open-providers-modal", "#view-settings .settings-summary-grid"),
        title: "第 3 步：打开供应商配置调分辨率与画质",
        descHtml: `点击高亮的 ${_hl("配置供应商")}，进入节点卡片设置默认分辨率与渲染画质。`,
        actionHint: "点一下高亮按钮，聚光灯会自动定位到分辨率与画质下拉框。",
        autoAdvanceOnClick: true,
        openTrigger: () => _pickVisible("#view-settings #btn-open-providers-modal"),
      },
      {
        tab: "settings",
        target: () => {
          const resEl = _pickVisible("#modal-sheet .prov-item-resolution");
          return (resEl && resEl.parentElement && resEl.parentElement.parentElement) || _pickVisible("#modal-sheet .prov-pool-card", "#modal-sheet");
        },
        title: "第 4 步：分别设置分辨率与渲染画质",
        descHtml: `${_hl("默认分辨率（1K / 2K / 4K）")} 与 ${_hl("默认渲染画质（High / XHigh / Max）")} 已完全拆分，按你的模型能力自由组合后保存即可。`,
        actionHint: "改完记得点右下角「保存全部供应商配置」。",
      },
    ],
  },

  poster_and_scenes: {
    id: "poster_and_scenes",
    group: "立绘与画质",
    title: "如何切换画报风格与场景置景？",
    subtitle: "全景画报 3 种排版、左上历史立绘切换与下方重绘场景预设",
    steps: [
      {
        tab: "lookbook",
        closeModalBefore: true,
        beforeEnter: () => _ensureLookbookMode("poster"),
        target: () =>
          _pickVisible(
            "#view-lookbook .poster-style-pills",
            "#view-lookbook .hero-panoramic",
            "#view-lookbook .studio-panel"
          ),
        title: "第 1 步：切换画报风格与特写视窗",
        descHtml: `在全景画报左上角点 ${_hl("现代锋锐")} / ${_hl("梦幻戏剧")} / ${_hl("东方诗意")} 切换排版；点右侧特写视窗可推近看 ${_hl("面容 / 衣装 / 鞋袜")}。`,
        actionHint: "直接点一点高亮风格按钮体验切换效果。",
      },
      {
        tab: "lookbook",
        beforeEnter: () => _ensureLookbookMode("poster"),
        target: () =>
          _pickVisible(
            "#view-lookbook [data-toggle-portrait-history]",
            "#view-lookbook .poster-style-pills",
            "#view-lookbook .hero-panoramic"
          ),
        title: "第 2 步：在左侧切换「历史立绘」",
        descHtml: () =>
          _pickVisible("#view-lookbook [data-toggle-portrait-history]")
            ? `点击左上高亮的 ${_hl("历史立绘")} 按钮，可展开本套穿搭之前生成过的所有立绘版本并一键切换。`
            : `同一套装多次重绘后，左上角这里会自动出现 ${_hl("历史立绘")} 按钮，随时回看和切换以前生成的版本。`,
        actionHint: "点一下高亮按钮可展开历史立绘托盘，再点「下一步」看重绘入口。",
      },
      {
        tab: "lookbook",
        beforeEnter: () => _ensureLookbookMode("poster"),
        target: () =>
          _pickVisible(
            "#view-lookbook [data-hero-gen-tryon]",
            "#view-lookbook #btn-open-outfit-studio",
            "#view-lookbook .header-actions"
          ),
        title: "第 3 步：在下方「重绘套装立绘」选场景",
        descHtml: `点击下方高亮的 ${_hl("重绘套装立绘")}（或 ${_hl("生成套装立绘")}），可在 ${_hl("12 套内置场景预设")} 中任选，或输入自己的置景描述保存为常用预设。`,
        actionHint: "点击高亮按钮即可打开场景选择弹窗。",
      },
    ],
  },

  chat_photos: {
    id: "chat_photos",
    group: "拍照与聊天",
    title: "如何在聊天里自拍、拍腿或合影？",
    subtitle: "SOLIS 自动联动拍照、独立指令与在线试拍台",
    steps: [
      {
        tab: "settings",
        closeModalBefore: true,
        target: () => _pickVisible("#view-settings #btn-open-test-shoot-modal", "#view-settings .settings-summary-grid"),
        title: "打开「在线试拍台」测试出图",
        descHtml: `点高亮的 ${_hl("打开试拍台")} 实测出图；聊天里联动 SOLIS 会自动触发，未联动可发 ${_hl("/自拍")} ${_hl("/看看腿")} ${_hl("/看看你")} ${_hl("/合影")}。`,
        actionHint: "点击高亮按钮打开试拍台，聚光灯会继续高亮试拍按钮。",
        autoAdvanceOnClick: true,
        openTrigger: () => _pickVisible("#view-settings #btn-open-test-shoot-modal"),
      },
      {
        tab: "settings",
        target: () => _pickVisible("#modal-sheet #btn-run-test-shoot", "#modal-sheet"),
        title: "选择模式并点击「执行试拍」",
        descHtml: `选好拍摄模式并填一句画面意图，点 ${_hl("执行试拍")} 即可看到成片并自动归档到 ${_hl("影像志")}。`,
        actionHint: "点高亮按钮试拍一张，或点「完成指引」退出。",
      },
    ],
  },

  custom_presets: {
    id: "custom_presets",
    group: "拍照与聊天",
    title: "如何新增自定义拍照动作？",
    subtitle: "自定义提示词、画幅比例、分辨率与画质，支持指令与 SOLIS 动作",
    steps: [
      {
        tab: "settings",
        closeModalBefore: true,
        target: () => _pickVisible("#view-settings #btn-open-presets-modal", "#view-settings .settings-summary-grid"),
        title: "打开「摄影与提衣预设」",
        descHtml: `点击高亮的 ${_hl("摄影预设")} 按钮，可启停内置模式或新增专属拍照动作。`,
        actionHint: "点高亮按钮，聚光灯会自动定位到弹窗的新增动作区域。",
        autoAdvanceOnClick: true,
        openTrigger: () => _pickVisible("#view-settings #btn-open-presets-modal"),
      },
      {
        tab: "settings",
        target: () => _pickVisible("#modal-sheet #new-preset-label", "#modal-sheet #btn-add-custom-preset", "#modal-sheet"),
        title: "填写新动作并保存同步",
        descHtml: `填好 ${_hl("动作名称")}、${_hl("比例 / 分辨率 / 画质")} 与 ${_hl("提示词")} 后保存：新动作会 ${_hl("自动注册为聊天指令与 LLM 工具")}（如 /对镜OOTD 与 wardrobe_custom_*）；${_hl("若联动了 SOLIS 会自动加入可用动作")}。`,
        actionHint: "点「+ 添加到动作列表」后，别忘点右下角「保存预设模板」。",
      },
    ],
  },

  solis_and_policy: {
    id: "solis_and_policy",
    group: "联动与日常",
    title: "如何配置 SOLIS 换衣门禁与独立回复？",
    subtitle: "设置住所区域、天气选衣，以及未联动 SOLIS 时的自然语言回复",
    steps: [
      {
        tab: "settings",
        closeModalBefore: true,
        target: () => _pickVisible("#view-settings #btn-open-policy-modal", "#view-settings .settings-summary-grid"),
        title: "第 1 步：打开「衣橱偏好设置」",
        descHtml: `点击高亮的 ${_hl("衣橱偏好设置")} 按钮，弹窗内按功能分成了 6 个分页。`,
        actionHint: "点一下高亮按钮，聚光灯会自动帮你切到「SOLIS 联动」分页。",
        autoAdvanceOnClick: true,
        openTrigger: () => _pickVisible("#view-settings #btn-open-policy-modal"),
      },
      {
        tab: "settings",
        beforeEnter: () => _switchPolicyPage("solis"),
        target: () => _pickVisible("#modal-sheet #cfg-solis-scene", '#modal-sheet [data-policy-panel="solis"]', "#modal-sheet"),
        title: "第 2 步：配置「SOLIS 联动」与换衣门禁",
        descHtml: `在 ${_hl("SOLIS 联动")} 分页中，勾选 ${_hl("场景与地点门禁")} 与住所区域，不在家时她会自动走回家再换装，也能联动天气选衣。`,
        actionHint: "看完点「下一步」，自动切到「对话与指令」分页看独立模式回复。",
      },
      {
        tab: "settings",
        beforeEnter: () => _switchPolicyPage("chat"),
        target: () =>
          _pickVisible(
            "#modal-sheet #cfg-standalone-reply-enabled",
            '#modal-sheet [data-policy-panel="chat"]',
            "#modal-sheet"
          ),
        title: "第 3 步：配置「对话与指令」与独立模式回复",
        descHtml: `在 ${_hl("对话与指令")} 分页中，未联动 SOLIS 时可开启 ${_hl("独立模式自然语言回复")} 并选用 AstrBot 人设模型，同时支持自定义各指令触发词。`,
        actionHint: "调整完成后点右下角「保存」即可生效。",
      },
    ],
  },
};

const HOWTO_IDS = [
  "add_clothes",
  "mix_and_tryon",
  "share_cards",
  "cutout_and_quality",
  "poster_and_scenes",
  "chat_photos",
  "custom_presets",
  "solis_and_policy",
];

const tourState = {
  active: false,
  trackId: "quickstart",
  index: 0,
  repositionTimer: 0,
  autoOpened: false,
  boundTargetEl: null,
  boundClickHandler: null,
};

function _readTourDismissed() {
  if (ui.settings && ui.settings.ui_tour_dismissed) return true;
  try {
    return window.localStorage.getItem(TOUR_STORAGE_KEY) === "1";
  } catch (_e) {
    return false;
  }
}

async function _markTourDismissed(persistServer = true) {
  try {
    window.localStorage.setItem(TOUR_STORAGE_KEY, "1");
  } catch (_e) {
    /* sandboxed iframe fallback */
  }
  if (ui.settings) ui.settings.ui_tour_dismissed = true;
  if (persistServer && typeof apiPost === "function") {
    try {
      await apiPost("settings/save", { settings: { ui_tour_dismissed: true } });
    } catch (_e) {
      /* ignore network hiccup */
    }
  }
}

function openGuideHubModal() {
  finishTour(false);
  const prog = _computeSetupProgress();
  const quick = GUIDE_TRACKS.quickstart;
  const groups = {};
  HOWTO_IDS.forEach((id) => {
    const tr = GUIDE_TRACKS[id];
    if (!tr) return;
    if (!groups[tr.group]) groups[tr.group] = [];
    groups[tr.group].push(tr);
  });

  const groupsHtml = Object.entries(groups)
    .map(
      ([gName, items]) => `
      <div class="guide-section-title">${escapeHtml(gName)}</div>
      <div class="guide-list-grid">
        ${items
          .map(
            (tr) => `
          <button class="guide-item-card" type="button" data-guide-track="${escapeHtml(tr.id)}">
            <span class="guide-item-title">
              <span>${escapeHtml(tr.title)}</span>
              <span style="font-size:12px;color:var(--accent-bronze);">→</span>
            </span>
            <span class="guide-item-desc">${escapeHtml(tr.subtitle)}</span>
          </button>`
          )
          .join("")}
      </div>`
    )
    .join("");

  openModal(
    `
    <div class="modal-header">
      <div>
        <p class="eyebrow">INTERACTIVE GUIDE</p>
        <h3 class="serif-title" style="font-size:26px;">新手引导与功能指引</h3>
      </div>
      <button class="modal-close" id="btn-modal-close" type="button">✕</button>
    </div>
    <p class="field-hint" style="margin-bottom:14px;">点任意一项即可启动交互式聚光灯——高亮区域可直接点击操作，聚光灯会自动跟着带你完成下一步。</p>

    <div class="guide-hero-card" role="button" tabindex="0" data-guide-track="quickstart">
      <div style="display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;">
        <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
          <span class="guide-rec-badge">★ 新手推荐</span>
          <strong style="font-size:15px;color:var(--ink-primary);">${escapeHtml(quick.title)}</strong>
        </div>
        <span style="font-size:12px;font-weight:600;color:${prog.allDone ? "#216e47" : "var(--accent-terracotta)"};">
          ${prog.allDone ? "已完成 3 / 3 · 点击回顾 →" : `已完成 ${prog.doneCount} / 3 · 点击开始 →`}
        </span>
      </div>
      <div style="font-size:12.5px;color:var(--ink-secondary);margin-top:6px;">${escapeHtml(quick.subtitle)}</div>
      <div class="guide-check-pills">
        <span class="guide-check-pill ${prog.hasProvider ? "is-done" : ""}">${prog.hasProvider ? "✓" : "1"} 配置生图模型</span>
        <span class="guide-check-pill ${prog.hasProfile ? "is-done" : ""}">${prog.hasProfile ? "✓" : "2"} 设定角色形象</span>
        <span class="guide-check-pill ${prog.hasOutfit ? "is-done" : ""}">${prog.hasOutfit ? "✓" : "3"} 装入第一套穿搭</span>
      </div>
    </div>

    ${groupsHtml}
    `,
    `
    <button class="btn btn-sm btn-ghost" id="btn-guide-dismiss" type="button">不再自动弹出</button>
    <button class="btn btn-sm" id="btn-modal-close-foot" type="button">关闭</button>
    `
  );
}

function _currentTrack() {
  return GUIDE_TRACKS[tourState.trackId] || GUIDE_TRACKS.quickstart;
}

function _resolveTourTarget(step) {
  if (!step || typeof step.target !== "function") return null;
  try {
    const el = step.target();
    return _isVisibleEl(el) ? el : null;
  } catch (_e) {
    return null;
  }
}

function _unbindStepClickListener() {
  if (tourState.boundTargetEl && tourState.boundClickHandler) {
    tourState.boundTargetEl.removeEventListener("click", tourState.boundClickHandler, true);
  }
  tourState.boundTargetEl = null;
  tourState.boundClickHandler = null;
}

function _bindStepClickListener(step, targetEl) {
  _unbindStepClickListener();
  const track = _currentTrack();
  if (tourState.index >= track.steps.length - 1) return;

  let watchEl = null;
  if (step.autoAdvanceOnClick && targetEl) {
    watchEl = targetEl;
  } else if (step.autoAdvanceSelector) {
    watchEl = _pickVisible(step.autoAdvanceSelector);
  }
  if (!watchEl) return;

  const handler = () => {
    window.setTimeout(() => {
      if (tourState.active) {
        renderTourStep(tourState.index + 1);
      }
    }, 240);
  };
  watchEl.addEventListener("click", handler, true);
  tourState.boundTargetEl = watchEl;
  tourState.boundClickHandler = handler;
}

function _positionTourElements() {
  if (!tourState.active) return;
  const track = _currentTrack();
  const step = track.steps[tourState.index];
  const spotlight = $("tour-spotlight");
  const popover = $("tour-popover");
  if (!step || !spotlight || !popover) return;

  const target = _resolveTourTarget(step);
  const vw = window.innerWidth;
  const vh = window.innerHeight;
  const pad = 8;

  if (!target) {
    spotlight.style.left = `${vw / 2 - 120}px`;
    spotlight.style.top = `${vh / 2 - 60}px`;
    spotlight.style.width = "240px";
    spotlight.style.height = "120px";
    popover.style.left = `${Math.max(16, (vw - popover.offsetWidth) / 2)}px`;
    popover.style.top = `${Math.max(16, (vh - popover.offsetHeight) / 2)}px`;
    return;
  }

  const rect = target.getBoundingClientRect();
  const sLeft = Math.max(8, rect.left - pad);
  const sTop = Math.max(8, rect.top - pad);
  const sWidth = Math.min(vw - 16, Math.max(40, rect.width + pad * 2));
  const sHeight = Math.min(vh - 16, Math.max(32, rect.height + pad * 2));

  spotlight.style.left = `${sLeft}px`;
  spotlight.style.top = `${sTop}px`;
  spotlight.style.width = `${sWidth}px`;
  spotlight.style.height = `${sHeight}px`;

  const popW = popover.offsetWidth || 380;
  const popH = popover.offsetHeight || 220;
  const gap = 16;

  let left = sLeft;
  let top = sTop + sHeight + gap;

  if (top + popH > vh - 16) {
    const aboveTop = sTop - popH - gap;
    if (aboveTop >= 16) {
      top = aboveTop;
    } else if (sLeft + sWidth + gap + popW <= vw - 16) {
      left = sLeft + sWidth + gap;
      top = Math.max(16, Math.min(vh - popH - 16, sTop + 12));
    } else if (sLeft - gap - popW >= 16) {
      left = sLeft - gap - popW;
      top = Math.max(16, Math.min(vh - popH - 16, sTop + 12));
    } else {
      top = Math.max(16, vh - popH - 20);
      left = Math.max(16, (vw - popW) / 2);
    }
  }

  left = Math.max(16, Math.min(vw - popW - 16, left));
  top = Math.max(16, Math.min(vh - popH - 16, top));

  popover.style.left = `${left}px`;
  popover.style.top = `${top}px`;
}

function renderTourStep(idx) {
  const track = _currentTrack();
  tourState.index = Math.max(0, Math.min(track.steps.length - 1, idx));
  const step = track.steps[tourState.index];
  if (!step) return;

  if (step.closeModalBefore) {
    closeModal();
  }
  if (ui.tab !== step.tab) {
    ui.tab = step.tab;
    renderActiveView();
  }
  if (typeof step.beforeEnter === "function") {
    try {
      step.beforeEnter();
    } catch (_e) {
      /* ignore */
    }
  }

  const total = track.steps.length;
  $("tour-step-badge").textContent = `${track.id === "quickstart" ? "★ 新手推荐" : "功能指引"} · ${String(tourState.index + 1).padStart(2, "0")} / ${String(total).padStart(2, "0")}`;
  $("tour-title").textContent = step.title;
  const descEl = $("tour-desc");
  if (descEl) {
    const htmlVal = typeof step.descHtml === "function" ? step.descHtml() : step.descHtml;
    if (htmlVal) descEl.innerHTML = htmlVal;
    else descEl.textContent = step.desc || "";
  }
  const hintEl = $("tour-action-hint");
  if (hintEl) {
    if (step.actionHint) {
      hintEl.textContent = step.actionHint;
      hintEl.classList.remove("hidden");
    } else {
      hintEl.classList.add("hidden");
    }
  }
  $("tour-progress-bar").style.width = `${((tourState.index + 1) / total) * 100}%`;

  const prevBtn = $("tour-prev-btn");
  const nextBtn = $("tour-next-btn");
  if (prevBtn) prevBtn.disabled = tourState.index === 0;
  if (nextBtn) {
    nextBtn.textContent =
      tourState.index === total - 1
        ? (track.id === "quickstart" ? "完成并看更多指引" : "完成指引")
        : "下一步";
  }

  window.requestAnimationFrame(() => {
    const target = _resolveTourTarget(step);
    if (target && typeof target.scrollIntoView === "function") {
      target.scrollIntoView({ behavior: "smooth", block: "center", inline: "nearest" });
    }
    _bindStepClickListener(step, target);
    _positionTourElements();
    window.clearTimeout(tourState.repositionTimer);
    tourState.repositionTimer = window.setTimeout(() => {
      const latestTarget = _resolveTourTarget(step);
      _bindStepClickListener(step, latestTarget);
      _positionTourElements();
    }, 340);
  });
}

function startTour(trackIdOrIdx = "quickstart", stepIdx = 0) {
  closeModal();
  closeLightbox();
  if (typeof trackIdOrIdx === "number") {
    tourState.trackId = "quickstart";
    stepIdx = trackIdOrIdx;
  } else {
    tourState.trackId = GUIDE_TRACKS[trackIdOrIdx] ? trackIdOrIdx : "quickstart";
  }
  tourState.active = true;
  $("tour-overlay").classList.remove("hidden");
  renderTourStep(stepIdx);
}

function finishTour(markDone = false) {
  _unbindStepClickListener();
  tourState.active = false;
  window.clearTimeout(tourState.repositionTimer);
  const overlay = $("tour-overlay");
  if (overlay) overlay.classList.add("hidden");
  if (markDone) {
    _markTourDismissed(true);
  }
}

function maybeStartInitialTour() {
  if (tourState.autoOpened) return;
  if (_readTourDismissed()) return;
  const prog = _computeSetupProgress();
  if (!prog.allDone) {
    tourState.autoOpened = true;
    openGuideHubModal();
  }
}

function _advanceTourStep() {
  const track = _currentTrack();
  const curStep = track.steps[tourState.index];
  if (tourState.index >= track.steps.length - 1) {
    const wasQuickstart = track.id === "quickstart";
    finishTour(wasQuickstart);
    if (wasQuickstart) {
      toast("已完成三步快速上手！可以在这里继续探索更多玩法。");
      openGuideHubModal();
    } else {
      toast(`已完成「${track.title}」指引。`);
    }
    return;
  }
  if (curStep && typeof curStep.openTrigger === "function") {
    const bd = $("modal-backdrop");
    const modalOpen = Boolean(bd && !bd.classList.contains("hidden"));
    if (!modalOpen) {
      const trig = curStep.openTrigger();
      if (trig && typeof trig.click === "function") {
        _unbindStepClickListener();
        trig.click();
        window.setTimeout(() => {
          if (tourState.active) renderTourStep(tourState.index + 1);
        }, 220);
        return;
      }
    }
  }
  renderTourStep(tourState.index + 1);
}

function bindTourControls() {
  const startBtn = $("btn-start-tour");
  if (startBtn) startBtn.addEventListener("click", () => openGuideHubModal());

  const prevBtn = $("tour-prev-btn");
  if (prevBtn) {
    prevBtn.addEventListener("click", () => {
      if (tourState.index > 0) renderTourStep(tourState.index - 1);
    });
  }

  const nextBtn = $("tour-next-btn");
  if (nextBtn) nextBtn.addEventListener("click", () => _advanceTourStep());

  const menuBtn = $("tour-menu-btn");
  if (menuBtn) menuBtn.addEventListener("click", () => openGuideHubModal());

  const skipX = $("tour-skip-x");
  if (skipX) skipX.addEventListener("click", () => finishTour(false));

  document.body.addEventListener("click", (e) => {
    const t = e.target;
    if (!t || !t.closest) return;
    const trackCard = t.closest("[data-guide-track]");
    if (trackCard) {
      const tid = trackCard.getAttribute("data-guide-track") || "quickstart";
      startTour(tid, 0);
      return;
    }
    if (t.id === "btn-guide-dismiss") {
      _markTourDismissed(true);
      closeModal();
      toast("已关闭自动弹出，随时可点击顶部「新手引导」重新打开。");
    }
  });

  window.addEventListener("resize", () => _positionTourElements());
  window.addEventListener("scroll", () => _positionTourElements(), true);
  window.addEventListener("keydown", (e) => {
    if (!tourState.active) return;
    if (e.key === "Escape") {
      finishTour(false);
    } else if (e.key === "ArrowRight") {
      _advanceTourStep();
    } else if (e.key === "ArrowLeft") {
      if (tourState.index > 0) renderTourStep(tourState.index - 1);
    }
  });
}

window.addEventListener("DOMContentLoaded", bindTourControls);
