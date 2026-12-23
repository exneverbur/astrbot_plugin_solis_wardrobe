# 自定义分享卡卡面开发指南

魔法衣橱支持零侵入扩展分享卡（装扮卡 / 套装卡）卡面样式。外部卡面模板采用**声明式 JSON + 静态图片素材**，只需放入插件数据目录下的 `card_styles/` 文件夹，重载插件后即可在「卡面工坊」中自动出现，并原生支持 **1:1 实时拖拽缩放、边缘羽化、PNG 隐写导出与导入**。

## 支持的目录形式

插件数据目录路径通常为：`AstrBot/data/plugin_data/astrbot_plugin_solis_wardrobe/card_styles/`

1. **单文件纯 JSON 模板**：直接放置 `card_styles/my_style.json`（用渐变、几何框、动态色板和文字排版即可成卡）。
2. **图文素材包（推荐）**：建立子文件夹 `card_styles/my_style/`，内放 `style.json` 以及自定义底图 `bg.png`、透明前景框 `fg.png` 或贴纸图片（画布固定尺寸为 `900 × 1350`）。

---

## 示例一：单文件纯 JSON 模板（`card_styles/cyber_glass.json`）

```json
{
  "id": "cyber_glass",
  "name": "赛博玻璃",
  "target": "both",
  "description": "冷青暗调玻璃质感卡片",
  "author": "YourName",
  "order": 50,
  "hero_fill": { "portrait": 0.92, "garment": 0.78 },
  "y_bias_px": { "portrait": -70, "garment": -40 },
  "background": {
    "gradient": { "from": "#0E1320", "to": "#1A2238", "direction": "vertical" },
    "elements": [
      { "type": "rect", "box": [36, 36, 864, 1314], "outline": "accent:140", "width": 2 }
    ]
  },
  "foreground": {
    "elements": [
      { "type": "rounded_rect", "box": [54, 1080, 846, 1280], "radius": 18, "fill": "#0E121CDC", "outline": "accent:120", "width": 2 },
      { "type": "text", "text": "{title}", "x": 84, "y": 1110, "font": "bold", "size": 50, "fill": "#F4F8FF", "max_width": 740 },
      { "type": "text", "text": "{subtitle}", "x": 84, "y": 1188, "font": "regular", "size": 18, "fill": "#A0B9D2DC", "uppercase": true, "max_chars": 40 },
      { "type": "text", "text": "{credits}", "x": 84, "y": 1226, "font": "regular", "size": 18, "fill": "accent:240" },
      { "type": "swatches", "x": 740, "y": 1236, "radius": 9, "gap": 26, "max_count": 4, "outline": "#FFFFFFB0" }
    ]
  }
}
```

## 示例二：带自定义底图与透明前景框的素材包

目录结构：
```text
card_styles/
└── sakura_frame/
    ├── style.json
    ├── bg.png        # 900x1350 背景图（位于角色/单品下方）
    └── fg.png        # 900x1350 透明底前景装饰框（位于角色/单品上方）
```

`style.json`：
```json
{
  "id": "sakura_frame",
  "name": "樱花画框",
  "target": "both",
  "description": "自定义底图与前景透明框示例",
  "author": "YourName",
  "hero_fill": { "portrait": 0.90, "garment": 0.76 },
  "y_bias_px": -50,
  "background": {
    "color": "#FFF6F8",
    "image": "bg.png"
  },
  "foreground": {
    "image": "fg.png",
    "elements": [
      { "type": "text", "text": "{title}", "x": 450, "y": 1160, "anchor": "ma", "font": "serif", "size": 48, "fill": "#3D2630", "max_width": 760 },
      { "type": "text", "text": "{credits}", "x": 450, "y": 1235, "anchor": "ma", "font": "regular", "size": 18, "fill": "#8A5E70" }
    ]
  }
}
```

---

## 字段参考

### 顶层元数据
- `id`：样式唯一标识（仅字母、数字、`_`、`-`，不与内置样式冲突）
- `name`：前端卡面工坊展示名称
- `target`：`"both"`（通用） | `"outfit"`（仅套装卡） | `"garment"`（仅装扮卡）
- `description` / `author` / `order`（排序权重，越小越靠前）
- `hero_fill`：主体默认占比（建议 `0.72 ~ 0.96`），可写单个数值或 `{"portrait": 0.92, "garment": 0.78}`
- `y_bias_px`：主体默认垂直偏移像素（负数偏上，正数偏下），可写单个整数或 `{"portrait": -70, "garment": -40}`

### 颜色表示法（所有 `color` / `fill` / `outline` 通用）
- `"#RRGGBB"` 或 `"#RRGGBBAA"`（十六进制）
- `[r, g, b]` 或 `[r, g, b, a]`（数组）
- `"accent"` / `"accent:180"`（自动取当前服装主色，冒号后可指定透明度 `0~255`）
- `"swatch:0"` / `"swatch:1:200"`（取服装第 N 个提取色）

### 图层 (`background` / `foreground`) 与 `elements`
- 图层支持：`color`（纯色底）、`gradient`（`from` / `to` / `direction`: `"vertical"` | `"horizontal"`）、`image`（相对路径 PNG/JPG/WebP，自动裁切适配 `900×1350`）、`elements`（按顺序叠加的绘制元素列表）
- `elements` 支持的 `type`：
  - `rect` / `rounded_rect`：`box: [x1, y1, x2, y2]`、`radius`、`fill`、`outline`、`width`
  - `ellipse`：`box: [x1, y1, x2, y2]`、`fill`、`outline`、`width`
  - `line`：`points: [x1, y1, x2, y2]`、`fill`、`width`
  - `image`：`src`（包内相对路径）、`box: [x1, y1, x2, y2]`（或 `x, y, w, h`）、`opacity`（`0.0 ~ 1.0`）
  - `swatches`：`x, y, radius, gap, max_count, outline`（自动绘制服装色板圆点）
  - `text`：`text`、`x, y`、`font`（`"regular"` | `"bold"` | `"serif"`）、`size`、`fill`、`anchor`（如 `"ma"` 居中）、`max_width`（超长自动省略号）、`uppercase`、`max_chars`、`skip_if_empty`

### `text` 可用动态占位符
- `{title}`：套装名或单品名
- `{subtitle}`：副标题（场景/分类等）
- `{kind_label}`：`"LOOKBOOK"`（套装卡）或 `"GARMENT"`（装扮卡）
- `{author}`：卡片作者署名
- `{model}`：生图模型名称
- `{credits}`：自动拼接的署名信息（如 `BY Author / MODEL xxx`，空项自动省略）
