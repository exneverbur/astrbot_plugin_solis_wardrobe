"""Domain constants, configurable slot rules, and formal prompt presets."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Mapping, Sequence

_SLOT_KEY_RE = re.compile(r"^[a-z][a-z0-9_]{0,23}$")
SLOT_ROLES: tuple[str, ...] = ("onepiece", "top_part", "bottom_part", "optional")


@dataclass(frozen=True)
class GarmentSlotDef:
    """Structured garment slot definition."""

    key: str
    label_zh: str
    label_en: str
    badge_en: str
    exclusive_with: tuple[str, ...] = ()
    required_note: str = ""
    role: str = "optional"  # onepiece | top_part | bottom_part | optional

    def to_dict(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "label_zh": self.label_zh,
            "label_en": self.label_en,
            "badge_en": self.badge_en,
            "exclusive_with": list(self.exclusive_with),
            "required_note": self.required_note,
            "role": self.role,
        }


GARMENT_SLOTS: tuple[GarmentSlotDef, ...] = (
    GarmentSlotDef(
        key="dress",
        label_zh="连衣裙 / 套装",
        label_en="Dress / Set",
        badge_en="DRESS",
        exclusive_with=("top", "bottom"),
        required_note="与上衣、下装互斥，单独即可构成主体穿着。",
        role="onepiece",
    ),
    GarmentSlotDef(
        key="top",
        label_zh="上衣",
        label_en="Top",
        badge_en="TOP",
        exclusive_with=("dress",),
        required_note="需与下装搭配方可构成完整主体穿着。",
        role="top_part",
    ),
    GarmentSlotDef(
        key="bottom",
        label_zh="下装",
        label_en="Bottom",
        badge_en="BOTTOM",
        exclusive_with=("dress",),
        required_note="需与上衣搭配方可构成完整主体穿着。",
        role="bottom_part",
    ),
    GarmentSlotDef(
        key="outerwear",
        label_zh="外套",
        label_en="Outerwear",
        badge_en="OUTER",
        role="optional",
    ),
    GarmentSlotDef(
        key="headwear",
        label_zh="帽饰",
        label_en="Headwear",
        badge_en="HAT",
        role="optional",
    ),
    GarmentSlotDef(
        key="legwear",
        label_zh="袜类",
        label_en="Legwear",
        badge_en="LEGWEAR",
        role="optional",
    ),
    GarmentSlotDef(
        key="footwear",
        label_zh="鞋履",
        label_en="Footwear",
        badge_en="SHOES",
        role="optional",
    ),
    GarmentSlotDef(
        key="accessory",
        label_zh="配饰 / 包袋",
        label_en="Accessory",
        badge_en="ACC",
        role="optional",
    ),
)

GARMENT_SLOT_MAP: dict[str, GarmentSlotDef] = {item.key: item for item in GARMENT_SLOTS}
GARMENT_SLOT_ORDER: tuple[str, ...] = tuple(item.key for item in GARMENT_SLOTS)


def default_slot_dicts() -> list[dict[str, Any]]:
    return [item.to_dict() for item in GARMENT_SLOTS]


def normalize_slot_defs(raw: Sequence[Mapping[str, Any]] | None) -> list[dict[str, Any]]:
    """Validate and normalize user-configured garment slot definitions."""
    if not raw:
        return default_slot_dicts()
    cleaned: list[dict[str, Any]] = []
    seen: set[str] = set()
    for item in raw:
        if not isinstance(item, Mapping):
            continue
        key = str(item.get("key") or "").strip().lower()
        if not key or not _SLOT_KEY_RE.match(key) or key in seen:
            continue
        seen.add(key)
        default_def = GARMENT_SLOT_MAP.get(key)
        label_zh = str(item.get("label_zh") or (default_def.label_zh if default_def else key)).strip()[:24]
        label_en = str(item.get("label_en") or (default_def.label_en if default_def else key.title())).strip()[:32]
        badge_en = str(item.get("badge_en") or (default_def.badge_en if default_def else key.upper())).strip()[:16].upper()
        raw_role = str(item.get("role") or "").strip().lower()
        if raw_role in SLOT_ROLES:
            role = raw_role
        elif default_def is not None:
            role = default_def.role
        else:
            role = "optional"
        excl = [
            str(x).strip().lower()
            for x in (item.get("exclusive_with") or [])
            if str(x).strip().lower() and str(x).strip().lower() != key
        ]
        cleaned.append(
            {
                "key": key,
                "label_zh": label_zh,
                "label_en": label_en,
                "badge_en": badge_en,
                "exclusive_with": list(dict.fromkeys(excl)),
                "required_note": str(item.get("required_note") or "").strip()[:120],
                "role": role,
            }
        )
    if not cleaned:
        return default_slot_dicts()
    valid_keys = {it["key"] for it in cleaned}
    for it in cleaned:
        it["exclusive_with"] = [k for k in it["exclusive_with"] if k in valid_keys]
    return cleaned


def slot_map_from_defs(slot_defs: Sequence[Mapping[str, Any]] | None = None) -> dict[str, dict[str, Any]]:
    defs = normalize_slot_defs(slot_defs)
    return {d["key"]: d for d in defs}


SCENE_TYPES: tuple[tuple[str, str], ...] = (
    ("universal", "通用"),
    ("home", "居家"),
    ("outdoor", "外出"),
)

SEASONS: tuple[tuple[str, str], ...] = (
    ("spring", "春"),
    ("summer", "夏"),
    ("autumn", "秋"),
    ("winter", "冬"),
)

CLIMATE_BANDS: tuple[dict[str, Any], ...] = (
    {"key": "all", "label": "四季皆宜", "temp_min": -10.0, "temp_max": 40.0},
    {"key": "freezing", "label": "严寒", "temp_min": -15.0, "temp_max": 5.0},
    {"key": "cold", "label": "寒冷", "temp_min": 0.0, "temp_max": 12.0},
    {"key": "cool", "label": "清凉", "temp_min": 10.0, "temp_max": 20.0},
    {"key": "mild", "label": "温暖", "temp_min": 16.0, "temp_max": 26.0},
    {"key": "hot", "label": "炎热", "temp_min": 24.0, "temp_max": 40.0},
)

REF_MODES: tuple[tuple[str, str], ...] = (
    ("both", "立绘与拼图同传（无立绘降级拼图）"),
    ("tryon_first", "优先试穿立绘"),
    ("collage", "仅动态拼图板"),
)

GARMENT_COLOR_FAMILIES: tuple[dict[str, str], ...] = (
    {"key": "white", "label": "奶白 / 米白", "hex": "#F3EFEA"},
    {"key": "black", "label": "玄黑 / 炭黑", "hex": "#252324"},
    {"key": "gray", "label": "烟灰 / 银灰", "hex": "#9A9B9F"},
    {"key": "pink", "label": "樱粉 / 玫粉", "hex": "#F2B8C6"},
    {"key": "red", "label": "绯红 / 酒红", "hex": "#C84B55"},
    {"key": "orange", "label": "橘杏 / 珊瑚", "hex": "#E88B5A"},
    {"key": "yellow", "label": "鹅黄 / 奶油黄", "hex": "#ECCB6B"},
    {"key": "brown", "label": "焦糖 / 驼咖", "hex": "#9E7356"},
    {"key": "green", "label": "抹茶 / 浅绿", "hex": "#7CA882"},
    {"key": "blue", "label": "雾蓝 / 藏青", "hex": "#6E92B8"},
    {"key": "purple", "label": "香芋 / 浅紫", "hex": "#A990C6"},
)

OWNERSHIP_STATUSES: tuple[str, ...] = ("owned", "wishlist", "locked", "gifted")

PROFILE_ART_STYLES: tuple[dict[str, str], ...] = (
    {"key": "anime", "label": "二次元 / 日系插画风"},
    {"key": "realistic", "label": "三次元 / 真人写实摄影风"},
)

PROFILE_ART_STYLE_DEFAULTS: dict[str, dict[str, str]] = {
    "anime": {
        "style_prompt": "日系二次元插画质感，干净通透的线条与赛璐璐光影，柔和发丝光泽",
        "negative_prompt": "三次元写实照片，真人皮肤纹理，3D渲染，多余肢体，畸变手指，水印，画面文字，低清晰度",
        "medium_hint": "画面表现形式为二次元插画风格（2D Anime Illustration），保持清晰的动漫线条、通透上色质感与角色原有画风，切勿转为真人写实摄影。",
    },
    "realistic": {
        "style_prompt": "日系清透生活摄影质感，自然光线，真实细腻肌肤纹理，柔和阴影",
        "negative_prompt": "二次元动漫，插画线稿，塑料磨皮，多余肢体，畸变手指，水印，画面文字，低清晰度",
        "medium_hint": "画面表现形式为三次元真人写实摄影质感（Photorealistic Live-Action Photography），保持真实自然光影、细腻肌肤与织物纹理，切勿转为二次元动漫。",
    },
}

PROFILE_GENDERS: tuple[dict[str, str], ...] = (
    {"key": "female", "label": "成年女性"},
    {"key": "male", "label": "成年男性"},
)

POSTER_STYLES: tuple[dict[str, str], ...] = (
    {"key": "editorial_bold", "label": "现代锋锐"},
    {"key": "romantic_serif", "label": "梦幻戏剧"},
    {"key": "oriental_ink", "label": "东方诗意"},
)

MAX_AUTHOR_NAME_LEN: int = 20

CARD_STYLES: tuple[dict[str, str], ...] = (
    {"key": "style_1", "label": "风格 1"},
    {"key": "style_2", "label": "风格 2"},
    {"key": "style_3", "label": "风格 3"},
    {"key": "style_4", "label": "风格 4"},
    {"key": "style_5", "label": "风格 5"},
    {"key": "style_6", "label": "风格 6"},
)


def sanitize_author_name(val: Any) -> str:
    """Normalize and truncate card author or model names to ``MAX_AUTHOR_NAME_LEN``."""
    return str(val or "").strip()[:MAX_AUTHOR_NAME_LEN]

IMAGE_ASPECTS: tuple[str, ...] = ("1:1", "2:3", "3:4", "4:3", "9:16", "16:9")

IMAGE_RESOLUTIONS: tuple[dict[str, str], ...] = (
    {"key": "", "label": "自动 / 默认"},
    {"key": "1K", "label": "1K（标准）"},
    {"key": "2K", "label": "2K（高清）"},
    {"key": "4K", "label": "4K（超清）"},
)

IMAGE_QUALITIES: tuple[dict[str, str], ...] = (
    {"key": "", "label": "自动 / 默认"},
    {"key": "low", "label": "Low（快速）"},
    {"key": "medium", "label": "Medium（均衡）"},
    {"key": "high", "label": "High（高精）"},
    {"key": "xhigh", "label": "XHigh（超高精）"},
    {"key": "max", "label": "Max（极致）"},
    {"key": "standard", "label": "Standard（旧版标准）"},
    {"key": "hd", "label": "HD（旧版高清）"},
)

PHOTO_MODES: dict[str, dict[str, Any]] = {
    "selfie": {
        "label": "自拍",
        "aspect_ratio": "3:4",
        "quality": "",
        "enabled": True,
        "builtin": True,
        "system_prompt": (
            "以人物自己单手向前举着手机的自拍视角（Handheld Smartphone Selfie POV）拍摄，呈现真实自然的臂长距离前置广角镜头感。"
            "一只手臂自然向前伸向镜头方向持机（前臂延伸至画面边缘外），略带微俯拍或轻微倾斜的手持透视与近大远小感，人物直视镜头，"
            "另一只手可自然撩发、轻托脸颊、比手势或整理衣领。"
            "严格保持参考图中人物的面部五官、发色发型与画风一致，并严格还原穿搭参考图中的服装款式、配色、袖型、材质与头饰配饰细节。"
            "严禁画成他人站在远处代拍的第三人称全身照、商业棚拍摆拍感或画面文字水印。"
        ),
    },
    "leg_photo": {
        "label": "拍腿",
        "aspect_ratio": "3:4",
        "quality": "",
        "enabled": True,
        "builtin": True,
        "system_prompt": (
            "以拍摄者本人第一人称低头俯拍自己双腿的真实日常视角呈现（Strict First-Person POV looking straight down at own legs, headless lower-body framing only），"
            "画面严格仅取景腰胯以下的双腿、裙摆或裤装下沿、袜饰与鞋履以及脚下床面或地面。"
            "严禁画面中出现人脸、头部、眼睛、头发或上半身正脸自拍，严禁出现镜子、镜面反射、对镜自拍或第三人称全身远景视角。"
            "严格参照穿搭参考图中的下装款式、袜类（棉袜、过膝袜或丝袜材质）及鞋履细节，"
            "保持画风、肤色、光影质感与环境背景协调一致，构图健康得体，避免多余畸变肢体与文字水印。"
        ),
    },
    "take_photo": {
        "label": "拍照",
        "aspect_ratio": "4:3",
        "quality": "",
        "enabled": True,
        "builtin": True,
        "system_prompt": (
            "以自然生活纪实摄影视角拍摄指定场景或人物入镜画面。"
            "若画面中包含人物本人，须严格保持面部五官、发色发型及当前穿搭参考图中的全套服饰细节。"
            "若提供了目标物参考图，须将目标物以自然比例、真实光影融入同一空间画面。避免画面文字与边框。"
        ),
    },
    "photo_with_target": {
        "label": "目标物合影",
        "aspect_ratio": "4:3",
        "quality": "",
        "enabled": True,
        "builtin": True,
        "system_prompt": (
            "生成人物与目标物同框合影的生活纪实照片。"
            "人物须严格参照人物形象参考图保持相貌、发型与气质一致，并严格穿着穿搭参考图中的全套服饰。"
            "同时将目标物参考图中的核心主体自然融入构图互动之中，统一光源、透视与色温。避免生硬拼贴感与水印。"
        ),
    },
}


def normalize_photo_presets(raw_presets: Any) -> dict[str, dict[str, Any]]:
    """Merge built-in photography presets (non-deletable) with user-defined presets."""
    src = raw_presets if isinstance(raw_presets, Mapping) else {}
    out: dict[str, dict[str, Any]] = {}

    for key, base in PHOTO_MODES.items():
        item = dict(base)
        override = src.get(key)
        if isinstance(override, Mapping):
            sp = str(override.get("system_prompt") or "").strip()
            # Migrate earlier generic portrait wording of selfie to handheld arm-extended selfie POV
            if key == "selfie" and sp and (
                "构图以半身或中近景为主，姿态松弛自然，避免商业摄影棚摆拍感与画面文字水印。" in sp
                and "单手向前举着手机" not in sp
            ):
                sp = str(base["system_prompt"])
            # Migrate earlier third-person / non-strict-headless wording of leg_photo to strict headless POV
            if key == "leg_photo" and sp and (
                "Editorial Hosiery" in sp
                or "自然低角度" in sp
                or ("第一人称低头俯拍" in sp and "严禁画面中出现人脸" not in sp)
            ):
                sp = str(base["system_prompt"])
            if sp:
                item["system_prompt"] = sp
            ar = str(override.get("aspect_ratio") or base["aspect_ratio"]).strip()
            item["aspect_ratio"] = ar if ar in IMAGE_ASPECTS else str(base["aspect_ratio"])
            raw_res = str(override.get("resolution") or "").strip().upper()
            raw_q = str(override.get("quality") or "").strip()
            if not raw_res and raw_q.upper() in ("1K", "2K", "4K"):
                raw_res = raw_q.upper()
                raw_q = ""
            item["resolution"] = raw_res if raw_res in ("1K", "2K", "4K") else ""
            item["quality"] = raw_q
            item["enabled"] = bool(override.get("enabled", True))
            desc = str(override.get("action_description") or "").strip()
            if desc:
                item["action_description"] = desc
        else:
            item["resolution"] = str(item.get("resolution") or "").strip()
        item["builtin"] = True
        out[key] = item

    for raw_key, raw_val in src.items():
        if raw_key in PHOTO_MODES or not isinstance(raw_val, Mapping):
            continue
        clean_key = re.sub(r"[^a-z0-9_]+", "_", str(raw_key or "").strip().lower()).strip("_")
        if not clean_key or clean_key in out or clean_key.startswith("__"):
            continue
        ar = str(raw_val.get("aspect_ratio") or "3:4").strip()
        raw_res = str(raw_val.get("resolution") or "").strip().upper()
        raw_q = str(raw_val.get("quality") or "").strip()
        if not raw_res and raw_q.upper() in ("1K", "2K", "4K"):
            raw_res = raw_q.upper()
            raw_q = ""
        out[clean_key] = {
            "label": str(raw_val.get("label") or clean_key).strip()[:24] or clean_key,
            "aspect_ratio": ar if ar in IMAGE_ASPECTS else "3:4",
            "resolution": raw_res if raw_res in ("1K", "2K", "4K") else "",
            "quality": raw_q,
            "enabled": bool(raw_val.get("enabled", True)),
            "builtin": False,
            "system_prompt": str(raw_val.get("system_prompt") or "").strip(),
            "action_description": str(raw_val.get("action_description") or "").strip(),
        }
    return out

DEFAULT_EXTRACTION_PROMPT = (
    "仅提取参考图片中指定的服装单品（{slot_label} / {slot_en}），去除人体、四肢、面部、衣架及杂乱背景。"
    "将其整理为居中展示在纯浅中性灰白背景（#F7F7F8）上的高清棚拍平铺（Flat-Lay）或隐形立体剪裁（Ghost Mannequin）单品图。"
    "完整保留原服装的轮廓版型、颜色、纹理、印花与五金细节，边缘干净清晰，画面中不要出现任何文字标签或多余道具。"
)

DEFAULT_GARMENT_TEXT_PROMPT = (
    "生成一件独立展示的服装单品棚拍参考图（{slot_label} / {slot_en}）：{description}。"
    "采用纯浅中性灰白背景（#F7F7F8）居中构图，平铺或隐形立体展示，无人台、无模特、无衣架、无文字标签，"
    "材质纹理清晰，版型轮廓完整。"
)

DEFAULT_TRYON_PROMPT = (
    "4:3 单人全身立绘，完整呈现发饰到鞋底。按角色参考还原五官、发型和体态，服装只取穿搭拼图，保留剪裁、纹样、配饰与鞋袜。"
    "不画拼版、文字、水印或边框。"
)

# Settings may still contain the entire old default. Match it exactly, not edited copies.
LEGACY_TRYON_PROMPT = (
    "生成一幅横版（4:3）高定时装插画 / 典藏角色全身立绘级「人物 + 华丽多层次局部主题置景」全身展示图：\n"
    "1. 【人物与服饰还原】：人物居中构图、姿态舒展富有电影剧照张力，严格保持人物参考图中的面容五官、发色发型、瞳色与画风一致，"
    "完整穿着穿搭拼图参考板中的全套服饰、配饰、袜饰与鞋履，剪裁、纹理与配色忠实还原；\n"
    "2. 【华丽饱满的多层次置景】：严格依据下方【本次专属置景与光影策划】围绕人物打造富有建筑结构感、材质细节与空间纵深的局部主题群景"
    "（需具备主体空间结构 + 精致呼应道具 + 氛围动态光影/雨丝/涟漪/光斑等前景层次），人物与场景光影深度交融；"
    "严禁只画孤零零一根单薄道具配一块空地板的寒酸敷衍构图，也禁止套用千篇一律的悬浮底座；\n"
    "3. 【自然收束与纯净幕布】：整组人物与华丽局部置景自然收束凝聚在画面中央区域并四边完整入画，外围四周保持绝对纯净平坦的高饱和单色抠像幕布（颜色严格遵照下方【抠像幕布底色要求】），"
    "严禁置景边缘扩散至画布四周边界，严禁背景渐变、外围阴影或环境泛光染色；\n"
    "4. 【零文字纯净画面】：严禁在画面内绘制任何中英文标题、Logo、英文水印、角标标签、边框或分割黑线（所有文字排版将由后期画报引擎叠加）。"
)

TRYON_POSE_VARIATIONS: tuple[str, ...] = (
    "灵动倚靠局部场景元素的侧身回眸姿态，发丝与衣摆随微风轻扬，一手轻触肩侧发丝或手提随身小物，神情舒展有故事感。",
    "轻盈落座于局部道具或台阶边缘，双掌分别撑在左右胯外侧座面，膝上留空，双腿自然错落展示鞋袜剪裁，身体微前倾望向镜头，神态松弛明媚。",
    "自然迈步前行的抓拍动态立绘姿，衣角与裙摆飘动呈现层次感，单手舒展保持平衡，完整呈现全身轮廓与鞋履。",
    "从容站立、微侧肩线回望镜头，单手轻提裙摆或轻扶衣领配饰，展现利落的时装画报气场与服饰细节。",
    "静谧文艺的微仰首或低眉姿态，指尖轻触身侧道具或自然垂落，衣袂线条流畅优雅。",
    "俏皮轻快的半转身姿，一脚轻踮、重心偏于一侧，姿态富有戏剧张力与立体纵深感。",
    "双手轻背身后或插兜的洒脱站姿，微歪头望向镜头，突出整体穿搭廓形与清冷松弛感。",
    "微侧身跨步定格、一手轻抬挡光或轻扶帽檐/发丝，动静结合且富有电影剧照氛围。",
)

TRYON_SCENE_CONCEPTS: tuple[dict[str, Any], ...] = (
    {
        "key": "arch_window",
        "tags": ("vintage", "elegant", "formal", "lolita", "academy", "复古", "学院", "优雅", "礼服"),
        "desc": "【复古雕花拱窗】窗内庭院虚化，发后是垂至窗座的厚丝绒帘与雕花护墙板，烛台和旧书错落在窗边，午后菱形光斑落在弧形拼花地板上。",
    },
    {
        "key": "rainy_street",
        "tags": ("dark", "gothic", "casual", "street", "daily", "雨", "暗黑", "哥特", "日常", "街头"),
        "desc": "【雨夜水边灯影】弯折青石台阶托起独立弧顶候雨亭，发后暖光磨砂亭壁与无字画板相接。短檐下的铜灯照亮长椅与斜雨，阶外一弯浅水漾开蓝金倒影。",
    },
    {
        "key": "editorial_frame",
        "tags": ("commute", "minimal", "techwear", "modern", "通勤", "极简", "机能", "现代", "时尚"),
        "desc": "【高定杂志装置】发后是斜切石台上渐低的浮雕弧墙，长虹玻璃叠在香槟金曲面前，低台雕塑与几何斜影构成高定展厅一角。",
    },
    {
        "key": "seaside_rail",
        "tags": ("summer", "resort", "sweet", "fresh", "海", "度假", "夏日", "清新", "水手"),
        "desc": "【暮色海岸栈道】发后小屋木门与百叶窗衔接垂帆，风把发丝吹向帆面。绳栏旁亮着航海灯，整片深蓝海水横贯短栈桥前沿并包住两侧，白色浪脊绕过木桩，暮色映在波面上。",
    },
    {
        "key": "cafe_corner",
        "tags": ("daily", "sweet", "date", "casual", "咖啡", "约会", "日常", "甜美", "法式"),
        "desc": "【法式街角露台】条纹短篷下，发后雕花店门连着柔焦甜点橱窗，花箱玫瑰簇拥窗台，梧桐叶影斜落在藤椅、茶杯与扇形露台上。",
    },
    {
        "key": "oriental_courtyard",
        "tags": ("oriental", "chinese", "japanese", "hanfu", "中式", "东方", "和风", "古风", "国风"),
        "desc": "【东方庭院一角】折转青砖水榭上，发后山水绢屏与纸窗相接，竹叶和素纱在屏前轻动，灯笼暖影映入茶案边一弯浅池。",
    },
    {
        "key": "velvet_theater",
        "tags": ("gothic", "formal", "party", "dark", "哥特", "礼服", "暗黑", "晚宴", "宫廷"),
        "desc": "【暗夜剧场帷幕】弧形剧院包厢内，发后是垂地内幕，金流苏半挽外层丝绒。鎏金立柱旁壁灯微亮，聚光扫过座椅上的乐谱。",
    },
    {
        "key": "vinyl_music",
        "tags": ("street", "cool", "casual", "y2k", "街头", "潮酷", "音乐", "复古", "摇滚"),
        "desc": "【黑胶音乐角落】发后胡桃木高柜陈列色调柔和的唱片封套，唱机透明盖透见柜体，斜倚的电吉他与音箱沐在低饱和霓虹侧光中。",
    },
    {
        "key": "botanical_glass",
        "tags": ("fresh", "sweet", "spring", "mori", "森系", "田园", "清新", "春日", "植物"),
        "desc": "【阳光玻璃花房】发后磨砂窗透出柔焦花木，与窗下阔叶和花架相接。蕨叶沿架垂下，晨光映亮弧形花台上的白铃兰和黄铜水壶。",
    },
    {
        "key": "urban_transit",
        "tags": ("academy", "daily", "street", "sport", "校园", "日系", "通勤", "运动", "青春"),
        "desc": "【日系晴空站台】老车站短檐下，发后是蓝灰木板亭壁与无字风景画，候车长椅旁靠着旅行箱，日光在一截站台边沿投下清透蓝影。",
    },
    {
        "key": "cozy_window",
        "tags": ("home", "lounge", "pajama", "cozy", "居家", "睡衣", "慵懒", "针织"),
        "desc": "【晨光原木飘窗】发后是暖光百叶窗与木质窗座，轻纱在百叶窗前微动，格纹针织毯垂落一角，晨光照亮陶瓷杯与摊开的画册。",
    },
    {
        "key": "minimal_silhouette",
        "tags": ("minimal", "modern", "editorial", "fashion", "极简", "高定", "画报", "纯色"),
        "desc": "【高定极简建筑光影】发后是一片由高向低折转的哑光大理石曲面，细金属嵌条随轮廓收束，一道斜光切过面料，长影落在浅色台阶上。",
    },
)

DEFAULT_SAFETY_ANCHOR_TEMPLATE: str = (
    "【人物合规与画风锚点】人物主体设定为{gender_desc}；整体视觉基调为{style_desc}；"
    "画面呈现健康积极的全年龄日常时尚穿搭氛围，构图端正得体，禁止任何未成年人物特征、过度暴露着装或不当视角。"
)

DEFAULT_SAFETY_REPLACEMENTS: tuple[dict[str, str], ...] = (
    {"from": "幼态", "to": "精致柔和"},
    {"from": "稚嫩", "to": "清秀柔和"},
    {"from": "幼女", "to": "年轻成年女性"},
    {"from": "幼童", "to": "年轻成年人物"},
    {"from": "儿童", "to": "年轻成年人物"},
    {"from": "未成年", "to": "年轻成年"},
    {"from": "萝莉", "to": "甜美学院风格"},
    {"from": "小女孩", "to": "年轻成年女性"},
    {"from": "小男孩", "to": "年轻成年男性"},
    {"from": "小学生", "to": "成年校园风格人物"},
    {"from": "初中生", "to": "成年校园风格人物"},
    {"from": "贴身内搭", "to": "宽松纯色休闲常服"},
    {"from": "贴身", "to": "合身"},
    {"from": "连体基础打底", "to": "纯色宽松短袖与及膝休闲短裤"},
    {"from": "基础打底", "to": "简约休闲常服"},
    {"from": "低角度", "to": "自然平视穿搭视角"},
)

HOME_LOCATION_KEYWORDS: tuple[str, ...] = (
    "家",
    "卧室",
    "客厅",
    "房间",
    "衣帽间",
    "试衣间",
    "浴室",
    "宿舍",
    "公寓",
    "玄关",
    "书房",
    "窗边",
    "阳台",
    "厨房",
    "home",
    "bedroom",
    "living",
    "room",
    "wardrobe",
    "closet",
    "window",
    "balcony",
    "kitchen",
)

CHANGE_LOCATION_KEYWORDS: tuple[str, ...] = HOME_LOCATION_KEYWORDS + (
    "商场",
    "购物中心",
    "服装店",
    "专卖店",
    "时装店",
    "买手店",
    "百货",
    "mall",
    "shop",
    "store",
    "boutique",
    "fitting",
)


def normalize_slot(
    slot: str, slot_defs: Sequence[Mapping[str, Any]] | None = None
) -> str:
    """Normalize slot key and raise ValueError if unsupported."""
    key = str(slot or "").strip().lower()
    smap = slot_map_from_defs(slot_defs)
    if key not in smap:
        raise ValueError(f"不支持的服装部位：{slot}")
    return key


def apply_slot_assignment(
    current: Mapping[str, str],
    slot: str,
    garment_id: str | None,
    slot_defs: Sequence[Mapping[str, Any]] | None = None,
) -> dict[str, str]:
    """Return updated slot->garment_id mapping respecting configurable mutual exclusivity."""
    smap = slot_map_from_defs(slot_defs)
    norm_slot = normalize_slot(slot, slot_defs)
    next_map = {
        str(k): str(v)
        for k, v in dict(current or {}).items()
        if str(k) in smap and str(v or "").strip()
    }
    gid = str(garment_id or "").strip()
    if not gid:
        next_map.pop(norm_slot, None)
        return next_map
    slot_def = smap[norm_slot]
    for conflict in slot_def.get("exclusive_with") or ():
        next_map.pop(conflict, None)
    # Enforce symmetric exclusivity if another slot lists norm_slot in its exclusive_with
    for other_key, other_def in smap.items():
        if norm_slot in (other_def.get("exclusive_with") or ()):
            next_map.pop(other_key, None)
    next_map[norm_slot] = gid
    return next_map


def validate_outfit_slots(
    slot_map: Mapping[str, str],
    slot_defs: Sequence[Mapping[str, Any]] | None = None,
) -> tuple[bool, str]:
    """Verify whether selected garments form a complete usable outfit based on configured slots."""
    smap = slot_map_from_defs(slot_defs)
    clean = {
        str(k): str(v).strip()
        for k, v in dict(slot_map or {}).items()
        if str(k) in smap and str(v or "").strip()
    }
    if not clean:
        return False, "请选取连衣裙，或同时搭配上衣与下装以构成完整穿搭。"

    # Check declared exclusivity
    for k in clean:
        for conflict in smap[k].get("exclusive_with") or ():
            if conflict in clean:
                return (
                    False,
                    f"「{smap[k]['label_zh']}」与「{smap[conflict]['label_zh']}」不可同时入选。",
                )

    has_onepiece = any(smap[k]["role"] == "onepiece" for k in clean)
    has_top = any(smap[k]["role"] == "top_part" for k in clean)
    has_bottom = any(smap[k]["role"] == "bottom_part" for k in clean)

    has_role_rules = any(
        d["role"] in ("onepiece", "top_part", "bottom_part") for d in smap.values()
    )
    if not has_role_rules:
        return True, "完整穿搭已就绪。"
    if has_onepiece:
        return True, "完整套装（连衣/套装主体）已就绪。"
    if has_top and has_bottom:
        return True, "完整套装（上装与下装主体）已就绪。"
    if has_top and not has_bottom:
        return False, "已选取上装，须继续搭配下装方可构成完整穿搭。"
    if has_bottom and not has_top:
        return False, "已选取下装，须继续搭配上衣方可构成完整穿搭。"
    return False, "请选取连衣裙，或同时搭配上衣与下装以构成完整穿搭。"


def _match_location_rules(
    location_text: str,
    *,
    node_id: str = "",
    rules: Sequence[str] | None = None,
) -> bool:
    nid = str(node_id or "").strip().lower()
    text = str(location_text or "").strip().lower()
    for raw in rules or ():
        token = str(raw or "").strip().lower()
        if not token:
            continue
        if nid and nid == token:
            return True
        if text and (token == text or token in text):
            return True
    return False


def is_home_location(
    location_text: str,
    *,
    node_id: str = "",
    home_locations: Sequence[str] | None = None,
) -> bool:
    """Return True when the location belongs to residential / home spaces."""
    if _match_location_rules(location_text, node_id=node_id, rules=home_locations):
        return True
    text = str(location_text or "").strip().lower()
    if not text:
        return False
    return any(kw in text for kw in HOME_LOCATION_KEYWORDS)


def is_changeable_location(
    location_text: str,
    *,
    node_id: str = "",
    custom_locations: Sequence[str] | None = None,
    home_locations: Sequence[str] | None = None,
) -> bool:
    """Return True when the location supports changing clothes (custom rules or home/mall keywords)."""
    if is_home_location(location_text, node_id=node_id, home_locations=home_locations):
        return True
    if _match_location_rules(location_text, node_id=node_id, rules=custom_locations):
        return True
    text = str(location_text or "").strip().lower()
    if not text and not str(node_id or "").strip():
        return True
    return any(kw in text for kw in CHANGE_LOCATION_KEYWORDS)
