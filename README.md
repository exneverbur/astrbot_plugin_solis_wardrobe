<div align="center">

# 虚拟世界：魔法衣橱 · SOLIS Wardrobe

**专为 AstrBot 打造的模块化 AI 换装、高定时装画册与多场景摄影工坊**

[![AstrBot Plugin](https://img.shields.io/badge/AstrBot-Plugin%20%E2%89%A54.20-1c1e22?style=flat-square)](https://github.com/AstrBotDevs/AstrBot)
[![SOLIS Extension v2](https://img.shields.io/badge/SOLIS-Extension%20v2-9a7b56?style=flat-square)](https://github.com/exneverbur/astrbot_plugin_virtual_world)
[![Dual Mode](https://img.shields.io/badge/Mode-Standalone%20%7C%20SOLIS%20Linked-4a6b5d?style=flat-square)](#双模式运行独立模式-vs-solis-联动)
[![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B-3776ab?style=flat-square)](https://www.python.org/)
[![License: AGPL-3.0](https://img.shields.io/badge/License-AGPL--3.0-blue?style=flat-square)](LICENSE)

*既可零依赖独立运行，也可在检测到 SOLIS 虚拟世界时自动激活深度联动。*

<br />

![魔法衣橱动态预览](docs/images/showcase.gif)

</div>

---

## 核心亮点

- **高定时装画册（Lookbook）**
  全景时装画报首页，内置「现代锋锐 / 梦幻戏剧 / 东方诗意」三大画报主题、3 镜微距开场过场动画、平滑视差切换、智能抠图浮岛立绘与鼠标景深互动，并可随时在全景画报、分栏画报与列表编辑视图间切换。
- **模块化衣橱 × 代码动态拼图板**
  服装部位完全可配置（支持自定义部位与拼图次序），选好单品后由代码自动生成带中英文部位标识的动态穿搭参考板（Outfit Reference Sheet），省去反复生图开销；支持按服装主色调筛选、单品精修与批量管理。
- **来图极速试穿 & 两步自动拆件入库**
  聊天中发送或引用一张服装图，插件会采用「前台极速出试穿照 + 后台 2 次调用自动拆解成散件并组合成套入库」策略，既不让对话久等，又能自动沉淀进衣橱。
- **分场景摄影工坊与自定义摄影预设**
  内置自拍、第一人称拍腿、随手拍照、目标物合影四大摄影模式，支持用户新增自定义摄影预设（自动生成聊天指令与 SOLIS 扩展动作）、按模式独立配置画幅与画质、自定义防风控安全提示词，并在「影像志」中支持归档回收与自动清理。
- **典藏分享卡（装扮卡 / 套装卡）与 `.zip` 服装包**
  内置 6 套套装卡 + 6 套装扮卡精美版式，支持 1:1 实时拖拽缩放、边缘羽化、自定义作者署名与模特名；通过 PNG 隐写无损内嵌完整图片与元数据，发图即可一键预览并导入，同时支持 `.zip` 服装包与官方初始衣橱一键装载。
- **多中转生图供应商池与故障转移**
  原生适配 `OpenAI Chat 多模态出图`、`OpenAI Images`、`Gemini 原生转发` 三大中转协议；支持配置多供应商拖拽编排优先级与自动故障转移，多模态视觉模型可直接下拉复用 AstrBot 已配置供应商。

---

## 界面预览

<table>
  <tr>
    <td width="50%" align="center">
      <img src="docs/images/lookbook.png" alt="全景时装画册" />
      <br /><sub><b>01 · 套装画册</b>（全景画报 / 三大主题 / 部位微距聚焦）</sub>
    </td>
    <td width="50%" align="center">
      <img src="docs/images/card_studio.png" alt="典藏卡面工坊" />
      <br /><sub><b>卡面工坊</b>（6+6 版式 / 1:1 实时拖拽缩放与羽化 / PNG 隐写）</sub>
    </td>
  </tr>
  <tr>
    <td width="50%" align="center">
      <img src="docs/images/atelier.png" alt="搭配工坊" />
      <br /><sub><b>02 · 搭配工坊</b>（拖拽拼装单品 / 动态拼图参考板 / 一键试穿）</sub>
    </td>
    <td width="50%" align="center">
      <img src="docs/images/wardrobe.png" alt="衣橱典藏" />
      <br /><sub><b>03 · 衣橱典藏</b>（主色调筛选 / 批量管理 / 卡片与压缩包导入导出）</sub>
    </td>
  </tr>
  <tr>
    <td width="50%" align="center">
      <img src="docs/images/journal.png" alt="影像志" />
      <br /><sub><b>04 · 影像志</b>（历史成片检索 / 原图下载 / 14 天归档自动清理）</sub>
    </td>
    <td width="50%" align="center">
      <img src="docs/images/settings.png" alt="系统配置" />
      <br /><sub><b>05 · 系统配置</b>（多角色四视图档案 / 供应商池 / 联动与安全策略）</sub>
    </td>
  </tr>
</table>

---

## 双模式运行：独立模式 vs SOLIS 联动

> **推荐搭配安装「虚拟世界：SOLIS」以解锁完整联动体验**
> 可直接在 AstrBot 插件市场搜索 **虚拟世界** / **SOLIS** 安装，或通过 GitHub 仓库安装：[https://github.com/exneverbur/astrbot_plugin_virtual_world](https://github.com/exneverbur/astrbot_plugin_virtual_world)

| 能力模块 | 独立模式（未装 SOLIS） | SOLIS 联动模式（自动检测 `solis_ext`） |
| :--- | :---: | :---: |
| Web 高定工作台、衣橱搭配、动态拼图与分享卡 | 完整支持 | 完整支持 |
| 聊天指令拍照（自拍 / 拍腿 / 拍照 / 合影 / 穿这身） | 完整支持 | 完整支持 + 自动接管 SOLIS 原生拍照与换衣动作 |
| 角色形象档案与四视图参考图生成 | 完整支持 | 支持一键导入 SOLIS 角色人设与性别 |
| `今日穿搭` 状态槽位同步 | 本地记录 | 实时同步至 SOLIS `external_state["outfit"]` |
| 住所区域识别与自动走回家换装 | — | 直接读取地图「设为住所区域」，不在家自动走回家再换 |
| 天气温度 & 居家/外出场景智能选衣 | 手动 / 定时刷新 | 自动感知 SOLIS 天气与场景，由日程与自主决策管理 |
| 翻衣橱无感续接换装 & 拍后情绪连贯回应 | — | `ctx.followup()` 同轮续接换装；结合实时情绪/事件余波说话 |
| SOLIS 事件系统自动出图 | — | 自动兼容事件出图与 `lock_photo` 状态拦截 |

---

## 快速上手（3 分钟）

1. **安装插件**
   在 AstrBot 管理后台插件市场安装（或将本仓库放入 `AstrBot/data/plugins/astrbot_plugin_solis_wardrobe`），重启或重载插件。
2. **打开 Web 工作台**
   进入 AstrBot 管理后台 → 插件详情页 → 打开「**虚拟世界: 魔法衣橱**」（复用 AstrBot 鉴权，亦可在配置中增设独立访问口令）。首次进入会自动弹出 **7 步交互式新手引导**。
3. **配置视觉与生图模型**
   - 在「05 系统配置 → 模型与中转协议」中，**视觉理解模型**可直接下拉选择 AstrBot 已有供应商；
   - **生图模型供应商池**支持配置多个中转接口并拖拽调整故障转移顺序。
4. **建立角色与初始衣橱**
   - 在「角色形象档案」上传参考图或一键生成四视图（联动 SOLIS 时可一键导入人设）；
   - 在「衣橱典藏」点击「装载示例衣橱」快速体验，或通过「整套拆解 / 生成」建立专属衣橱，设为今日穿搭后即可在聊天中随时拍照与换装。

---

## 指令与 SOLIS 扩展动作速查

### 聊天指令

| 指令 | 别名 | 说明 |
| :--- | :--- | :--- |
| `/自拍 [画面描述]` | — | 保持当前角色形象与今日穿搭拍摄自拍 |
| `/看看腿 [画面描述]` | — | 第一人称低头视角俯拍双腿、下装与鞋袜细节 |
| `/看看你 [画面描述]` | — | 随手拍下此刻环境与人物互动生活照 |
| `/合影 [互动描述]` | — | 附带或引用一张图片，与图中的人物/物品同框合影 |
| `/穿这身 [试穿描述]` | `/试穿这身` | 附带或引用服装图，极速出试穿照并后台自动拆件入库 |
| `/查看衣橱` | — | 查看当前衣橱中所有完整穿搭套装 |
| `/形象刷新 [风格/套装名]` | `/换装` | 切换指定穿搭，或按场景与天气重新搭配今日穿搭 |
| `/<自定义预设名> [描述]` | — | 在摄影预设中新增自定义模板后自动注册对应的触发指令 |

### SOLIS 扩展动作（联动时自动注册）

| 动作 ID | 名称 | 触发场景与行为 |
| :--- | :--- | :--- |
| `wardrobe_browse` | 查看可用穿搭 | 查阅衣橱清单并通过 SOLIS 同轮续接（`ctx.followup`）直接选衣换上 |
| `wardrobe_wear` | 更换衣服 | 换上指定套装或按场合选衣；不在住所/试衣间时由 SOLIS 自动走回家再换 |
| `wardrobe_try_image` | 试穿来图穿搭 | 对方发来服装图时，前台速出试穿照并后台自动拆件成套入库 |
| `wardrobe_selfie` | 自拍 | 结合当前穿搭、地点与实时情绪拍摄自拍并自然接话 |
| `wardrobe_leg_photo` | 拍腿 | 第一人称俯拍当前下装与鞋袜细节 |
| `wardrobe_take_photo` | 拍照 | 拍摄眼前环境或人物生活照（同时兼容 SOLIS 事件系统自动出图） |
| `photo_with_target` | 与目标物合影 | 自动抓取会话中对方发来的图片，生成自然同框合影 |
| `wardrobe_custom_*` | 自定义摄影动作 | 用户在 Web 端新增的摄影预设自动同步为 SOLIS 扩展动作 |

---

## 开发者与社区扩展

### 自定义分享卡卡面（热插拔）
分享卡样式采用独立注册表架构（`core/card_styles/`），**无需修改插件源码**即可扩展社区卡面：
- 将自定义 `.json` 模板（或包含 `style.json` 与自定义 `bg.png`/`fg.png` 的文件夹）放入插件数据目录下的 `card_styles/`（如 `AstrBot/data/plugin_data/astrbot_plugin_solis_wardrobe/card_styles/my_style/style.json`），重载插件即可自动生效，前端卡面工坊动态识别并支持 1:1 拖拽缩放与羽化。
- 完整模板示例与字段说明请参阅 [自定义分享卡卡面开发指南 (CARD_STYLE_DEV.md)](CARD_STYLE_DEV.md)。

---

## 常见问题

<details>
<summary><b>1. Linux 服务器生成分享卡或拼图板时中文显示乱码/方块怎么办？</b></summary>

插件已内置跨平台中文字体自动检索，并在缺少中文字体时于卡面工坊顶部弹出提示。若 Linux 宿主机未安装中文字体，只需安装 `fonts-noto-cjk` / `fonts-wqy-zenhei`，或将任意 `.ttf` / `.otf` 中文字体文件放入插件目录的 `assets/fonts/` 文件夹即可立即生效。

</details>

<details>
<summary><b>2. 联动 SOLIS 时，为什么她在咖啡馆/外面不能直接换衣服？</b></summary>

为了保持世界观真实感，换装默认开启「地点合规门禁」：仅允许在 SOLIS 地图勾选了「**设为住所区域**」的全部地点或商场试衣间换衣。当她不在家时，SOLIS 会自动规划路线带她**走回家后再换装**；你也可以在「系统配置 → SOLIS 联动设置」中自定义允许换衣地点或关闭地点门禁。

</details>

<details>
<summary><b>3. 历史拍照图片越积越多占磁盘空间怎么办？</b></summary>

在「系统配置 → 运行与留存策略」中可设置影像志最大保留数量（默认 500 张）与归档留存天数（默认 14 天）。超出上限或手动删除的图片会先进入「归档」标签，到期后自动清理数据库记录并物理删除本地图片文件释放空间，也可随时一键清空归档。

</details>

---

## 开源协议

本项目采用 **[GNU Affero General Public License v3.0 (AGPL-3.0)](LICENSE)** 协议开源。第三方开发者放置在数据目录 `card_styles/` 下的独立声明式分享卡模板与素材可由作者自行选择开源协议。
