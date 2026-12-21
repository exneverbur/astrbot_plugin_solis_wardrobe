/**
 * SOLIS Atelier Lookbook — Seven-Step Editorial Spotlight Guided Tour (v3)
 */

const TOUR_STORAGE_KEY = "solis-wardrobe-tour-done-v3";

const TOUR_STEPS = [
  {
    tab: "lookbook",
    target: () =>
      document.querySelector("#view-lookbook .hero-panoramic") ||
      document.querySelector("#view-lookbook .hero-showcase") ||
      document.querySelector("#view-lookbook .studio-panel"),
    title: "全景时装画报与分镜视窗",
    desc: "首页聚焦展示已成型的穿搭套装。左上角可切换「现代锋锐 / 梦幻戏剧 / 东方诗意」三种画报风格、自定义主题字或重放完整三段分镜开场；点击右侧三张细节视窗可平滑推近聚焦面容、衣装与腿部鞋袜，右下角叠放卡片可直接展开本套穿搭的全部历史实拍。",
  },
  {
    tab: "lookbook",
    target: () => document.querySelector("#view-lookbook .header-actions"),
    title: "画册视图与快捷动作",
    desc: "顶部可在「全景画报」「分栏画报」与「列表编辑」间切换；点击「整套拆解 / 生成」可直接上传整套服装图一键拆解入库或按文字描述生成整套穿搭，亦可由「生成每日推荐」自动挑选契合当下场景与温区的穿着。",
  },
  {
    tab: "settings",
    target: () => document.querySelector("#view-settings .settings-summary-grid"),
    title: "人物四视图、多供应商池与摄影预设",
    desc: "系统配置采用摘要卡片 + 聚焦弹窗结构：支持多角色档案切换、二次元/写实画风联动及无损预览的「四视图生成工坊」；生图端支持拖拽编排多供应商故障转移池；摄影预设可自由启停内置动作或新增自定义摄影动作。",
  },
  {
    tab: "wardrobe",
    target: () => document.querySelector("#view-wardrobe .header-actions"),
    title: "衣橱典藏、批量管理与典藏卡交换",
    desc: "在「导入 / 导出 ▾」中可装载内置示例衣橱，或通过 PNG 装扮卡/套装卡与 .zip 服装包无损分享整套服装；在「批量管理 ▾」中可开启多选模式，一次性批量修改场景、季节、温区或清理单品，以及自定义服装部位次序。",
  },
  {
    tab: "wardrobe",
    target: () => document.querySelector("#view-wardrobe .editorial-grid"),
    title: "1:1 所见即所得典藏卡片工坊",
    desc: "点击任意单品「装扮卡」或套装「生成套装卡」，即可在 6 款专属艺术版式间切换，直接在卡面内拖拽移动、滚轮缩放、调节边缘羽化与中英文标题，导出的 PNG 卡片同时内置可一键导入的完整服装数据。",
  },
  {
    tab: "atelier",
    target: () => document.querySelector("#view-atelier .atelier-grid > aside:first-child"),
    title: "搭配工坊自由组套与拖拽排板",
    desc: "按部位与色系筛选并组合单品（需包含连衣裙，或同时选择上衣与下装），支持拖拽调整动态参考板的拼图次序、一键调用视觉模型自动命名，保存后即可同步为今日穿搭并生成套装立绘。",
  },
  {
    tab: "journal",
    target: () => document.querySelector("#view-journal .editorial-header"),
    title: "影像志、自动归档与对话指令",
    desc: "所有实景试拍与对话成片均自动收录于此，超出留存上限或手动删除的作品会进入「归档」保留 14 天后自动释放磁盘空间。在聊天中可使用 /自拍、/看看腿、/看看你、/合影、/查看衣橱 等指令，右上角或底部悬浮窗可随时查看生图实时进度。",
  },
];

const tourState = {
  active: false,
  index: 0,
  repositionTimer: 0,
};

function _resolveTourTarget(step) {
  if (!step || typeof step.target !== "function") return null;
  try {
    return step.target();
  } catch (_e) {
    return null;
  }
}

function _positionTourElements() {
  if (!tourState.active) return;
  const step = TOUR_STEPS[tourState.index];
  const spotlight = $("tour-spotlight");
  const popover = $("tour-popover");
  if (!step || !spotlight || !popover) return;

  const target = _resolveTourTarget(step);
  const vw = window.innerWidth;
  const vh = window.innerHeight;
  const pad = 10;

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
  const sWidth = Math.min(vw - 16, rect.width + pad * 2);
  const sHeight = Math.min(vh - 16, rect.height + pad * 2);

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
      top = Math.max(16, Math.min(vh - popH - 16, sTop + 20));
    } else if (sLeft - gap - popW >= 16) {
      left = sLeft - gap - popW;
      top = Math.max(16, Math.min(vh - popH - 16, sTop + 20));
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
  tourState.index = Math.max(0, Math.min(TOUR_STEPS.length - 1, idx));
  const step = TOUR_STEPS[tourState.index];
  if (!step) return;

  if (ui.tab !== step.tab) {
    ui.tab = step.tab;
    renderActiveView();
  }

  $("tour-step-badge").textContent = `GUIDE ${String(tourState.index + 1).padStart(2, "0")} / ${String(TOUR_STEPS.length).padStart(2, "0")}`;
  $("tour-title").textContent = step.title;
  $("tour-desc").textContent = step.desc;
  $("tour-progress-bar").style.width = `${((tourState.index + 1) / TOUR_STEPS.length) * 100}%`;

  const prevBtn = $("tour-prev-btn");
  const nextBtn = $("tour-next-btn");
  if (prevBtn) prevBtn.disabled = tourState.index === 0;
  if (nextBtn) {
    nextBtn.textContent = tourState.index === TOUR_STEPS.length - 1 ? "完成引导" : "下一步";
  }

  window.requestAnimationFrame(() => {
    const target = _resolveTourTarget(step);
    if (target && typeof target.scrollIntoView === "function") {
      target.scrollIntoView({ behavior: "smooth", block: "center", inline: "nearest" });
    }
    _positionTourElements();
    window.clearTimeout(tourState.repositionTimer);
    tourState.repositionTimer = window.setTimeout(_positionTourElements, 340);
  });
}

function startTour(idx = 0) {
  closeModal();
  closeLightbox();
  tourState.active = true;
  $("tour-overlay").classList.remove("hidden");
  renderTourStep(idx);
}

function finishTour(markDone = true) {
  tourState.active = false;
  window.clearTimeout(tourState.repositionTimer);
  const overlay = $("tour-overlay");
  if (overlay) overlay.classList.add("hidden");
  if (markDone) {
    try {
      window.localStorage.setItem(TOUR_STORAGE_KEY, "1");
    } catch (_err) {
      /* 忽略隐私模式写入限制 */
    }
  }
}

function maybeStartInitialTour() {
  try {
    if (window.localStorage.getItem(TOUR_STORAGE_KEY) === "1") return;
  } catch (_err) {
    return;
  }
  startTour(0);
}

function bindTourControls() {
  const startBtn = $("btn-start-tour");
  if (startBtn) startBtn.addEventListener("click", () => startTour(0));

  const prevBtn = $("tour-prev-btn");
  if (prevBtn) {
    prevBtn.addEventListener("click", () => {
      if (tourState.index > 0) renderTourStep(tourState.index - 1);
    });
  }

  const nextBtn = $("tour-next-btn");
  if (nextBtn) {
    nextBtn.addEventListener("click", () => {
      if (tourState.index >= TOUR_STEPS.length - 1) {
        finishTour(true);
        ui.tab = "lookbook";
        renderActiveView();
        toast("已完成新手引导，祝使用愉快。");
      } else {
        renderTourStep(tourState.index + 1);
      }
    });
  }

  const skipBtn = $("tour-skip-btn");
  if (skipBtn) skipBtn.addEventListener("click", () => finishTour(true));
  const skipX = $("tour-skip-x");
  if (skipX) skipX.addEventListener("click", () => finishTour(true));

  window.addEventListener("resize", () => _positionTourElements());
  window.addEventListener("scroll", () => _positionTourElements(), true);
  window.addEventListener("keydown", (e) => {
    if (!tourState.active) return;
    if (e.key === "Escape") {
      finishTour(true);
    } else if (e.key === "ArrowRight") {
      const nb = $("tour-next-btn");
      if (nb) nb.click();
    } else if (e.key === "ArrowLeft") {
      if (tourState.index > 0) renderTourStep(tourState.index - 1);
    }
  });
}

window.addEventListener("DOMContentLoaded", bindTourControls);
