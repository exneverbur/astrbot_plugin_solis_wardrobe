# 自定义分享卡卡面开发指南

魔法衣橱支持零侵入扩展分享卡（装扮卡 / 套装卡）卡面样式。无需修改插件本体代码，只需将 `.py` 卡面脚本放入插件数据目录下的 `card_styles/` 文件夹（例如 `AstrBot/data/plugin_data/astrbot_plugin_solis_wardrobe/card_styles/my_style.py`），重载插件后即可在「卡面工坊」中自动出现，并原生支持 **1:1 实时拖拽缩放、边缘羽化、PNG 隐写导出与导入**。

## 最小示例（40 行）

```python
from PIL import Image, ImageDraw
from astrbot_plugin_solis_wardrobe.core.card_styles import (
    CardRenderContext,
    register_card_style,
)


@register_card_style(
    "cyber_glass",
    name="赛博玻璃",
    target="both",          # "outfit"（仅套装卡）| "garment"（仅装扮卡）| "both"（通用）
    description="冷青暗调玻璃质感卡片",
    author="YourName",
    order=50,
)
def render_cyber_glass(ctx: CardRenderContext):
    w, h = ctx.card_w, ctx.card_h  # 固定 900 x 1350

    # 1. 背景层（位于立绘/单品下方，不透明 RGBA）
    bg = Image.new("RGBA", (w, h), (16, 20, 30, 255))
    bdraw = ImageDraw.Draw(bg)
    bdraw.rectangle([36, 36, w - 36, h - 36], outline=(*ctx.accent_rgb, 140), width=2)

    # 2. 前景层（位于立绘/单品上方，透明底 RGBA，放置标题、署名、装饰框）
    fg = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    fdraw = ImageDraw.Draw(fg)
    fdraw.rounded_rectangle([54, 1080, w - 54, 1280], radius=18, fill=(14, 18, 28, 220))

    f_title = ctx.load_bold_font(50)
    f_sub = ctx.load_font(18)
    title = ctx.ellipsis_text(fdraw, ctx.title, f_title, w - 160)
    fdraw.text((84, 1110), title, fill=(244, 248, 255, 255), font=f_title)
    fdraw.text((84, 1188), ctx.subtitle.upper()[:40], fill=(160, 185, 210, 220), font=f_sub)

    credits = [x for x in (f"BY {ctx.author_name}" if ctx.author_name else "",
                           f"MODEL {ctx.model_name}" if ctx.model_name else "") if x]
    if credits:
        fdraw.text((84, 1226), " / ".join(credits), fill=(*ctx.accent_rgb, 240), font=f_sub)

    # 3. 返回 (bg, fg, hero_fill, y_bias_px)
    #    hero_fill: 主体默认占比（建议 0.72 ~ 0.96）
    #    y_bias_px: 主体默认垂直偏移像素（负数偏上，正数偏下）
    return bg, fg, (0.92 if ctx.is_portrait else 0.78), -70
```

## `CardRenderContext` 可用属性与工具
- `ctx.kind_label`：`"LOOKBOOK"`（套装卡）或 `"GARMENT"`（装扮卡），`ctx.is_garment` 为布尔快捷属性
- `ctx.title` / `ctx.subtitle` / `ctx.author_name` / `ctx.model_name`
- `ctx.swatches`：主色十六进制列表（如 `["#D88CA4", "#F4ECE6"]`），`ctx.accent_rgb` 为提取好的 `(r, g, b)`
- `ctx.is_portrait`：套装卡是否为立绘模式（`False` 表示单品拼图或单品图）
- `ctx.load_font(size)` / `ctx.load_bold_font(size)` / `ctx.load_serif_font(size)`：跨平台中文字体加载器
- `ctx.ellipsis_text(draw, text, font, max_width)`：超长文本自动省略号截断
