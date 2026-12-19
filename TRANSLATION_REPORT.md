# HoN 重生中文资料站：翻译与交付报告

基础快照采集于 2026-11-28。2026-12-19 对照[官网英雄目录](https://heroesofnewerth.com/zh-hans/learnatorium/heroes)补充阿特西娅和 13 篇攻略，更新熔岩巨人的终极技能说明，并恢复属性提示。同步至 0.13.7，补充公平游戏与反作弊说明及 135 篇攻略，保留 122 篇历史攻略。各资料页标明其来源采集日期。

## 交付结果

工程中包含 **3,330 个静态 HTML 页面**，全站检索收录 **3,316 个公开内容页面**。页面、搜索和筛选无需服务端、账号密钥或运行时翻译接口；发布 `dist/` 即可。

| 详情类别 | 已生成页面数 |
|---|---:|
| 英雄详情 | 112 |
| 物品详情 | 196 |
| 机制详情 | 60 |
| 地图详情 | 2 |
| 首领详情 | 2 |
| 小兵 / 野怪详情 | 38 |
| 版本更新公告 | 36 |
| 英雄攻略目录 | 112 |
| 玩家攻略正文 | 2,739 |

另外包含官网首页、学习中心总入口、各分类目录、游戏介绍、回归指南、行为准则、管理与测试申请说明等公开内容，以及搜索页、全站目录、汉化说明和明确的官方服务入口。

站点地图包含 581 条规范路径，其中 4 条账号或交易服务采用中文入口页处理，另有 577 个公开页面已纳入构建。玩家攻略单独记录在 `reports/guide-manifest.json`，当前可用 2,739 / 2,739 篇。数量以采集时的公开快照为准。

## 翻译方式与质量边界

统一词典包含1,370条游戏名称与术语，已有官方简中界面文本单独保存在 `content/original-ui-zh.json`。英雄、物品、技能采用统一译名，并保留英文名称用于搜索；译名不宣称与历史国服官方版本完全一致。

本版已按全站译文清单逐项对照核验，范围包括英雄、技能、物品、机制、地图与单位资料、更新公告、攻略正文与标题，以及界面和文本属性。经上下文确认的译错已修订，原文自身的冲突、旧版信息和含义不明的简称单列记录。这是 AI 辅助对照审校，不是官方中文术语认证，也不等同于逐项游戏客户端实测。

本轮准确性审校的范围、修订示例、验证结果和剩余来源问题见 `TRANSLATION_ACCURACY_REPORT.md`，完整逐项记录位于 `reports/translation-accuracy-*.json`。

玩家昵称、品牌、网址、按键、代码、版本标识和英文检索别名按用途保留。少数含义不明确的自造标题、音译口号或无意义拟声文本保留原文或注明来源，避免编造含义。攻略作者的策略、口吻与版本背景不代表本站推荐，也不视为经过游戏实测的结论。

翻译内容可以通过右上角“中英对照”切换，并有对应官方来源链接。段落的数字、百分比和技能加点保留源数据；中英文数字形式、月份名称等经过明确规则校验。

### 精确校订文件

这些是精确原文映射，`inline-*.json` 另外用于原站已有中文段落中夹杂的皮肤名称和界面短语。公司名、网址、代码及按键依上下文保留，避免被相似的游戏名称或通用词错误替换。条目可以跨页面复用，各文件存在少量重叠，因此不能简单相加当作独立段落数量。

| 文件 | 条目数 |
|---|---:|
| `inline-final-assets.json` | 127 |
| `inline-final-crawler.json` | 127 |
| `inline-final-root.json` | 133 |
| `inline-site-refresh.json` | 26 |
| `overrides-audit-attrs-a.json` | 1 |
| `overrides-audit-attrs-b.json` | 39 |
| `overrides-audit-core.json` | 34 |
| `overrides-audit-guide-tail.json` | 26 |
| `overrides-audit-guides.json` | 89 |
| `overrides-audit-inventory.json` | 12 |
| `overrides-audit-items-patches.json` | 64 |
| `overrides-audit-source-metadata.json` | 13 |
| `overrides-audit-title-tail.json` | 51 |
| `overrides-audit-titles.json` | 107 |
| `overrides-audit-uncertain-labels.json` | 8 |
| `overrides-audit-usage.json` | 2 |
| `overrides-audit-zz-consistency.json` | 52 |
| `overrides-final-polish-inventory.json` | 173 |
| `overrides-final-polish-root.json` | 18 |
| `overrides-final-polish.json` | 120 |
| `overrides-guide-artesia.json` | 18 |
| `overrides-guide-body.json` | 402 |
| `overrides-guide-final-root.json` | 293 |
| `overrides-guide-intros.json` | 219 |
| `overrides-guide-long.json` | 439 |
| `overrides-guide-short-crawler.json` | 292 |
| `overrides-guide-short-review.json` | 1,027 |
| `overrides-guide-titles.json` | 2,708 |
| `overrides-heroes-a.json` | 295 |
| `overrides-heroes-b.json` | 451 |
| `overrides-heroes-c.json` | 630 |
| `overrides-items.json` | 578 |
| `overrides-mechanics.json` | 689 |
| `overrides-mixed-ui.json` | 38 |
| `overrides-patch-quality.json` | 593 |
| `overrides-quality.json` | 28 |
| `overrides-site-refresh.json` | 253 |
| `overrides-ui.json` | 1,728 |
| `overrides-world.json` | 112 |

本次构建实际使用的翻译方式统计见 `reports/build-report.json` 的 `translation_methods`。复核记录包括 `guide-title-review.json`、`patch-quality-review.json`、`foreign-languages.json` 等。

## 静态交互与部署

- 保留原站黑金色视觉、图片、字体和主要内容结构，补充中文导航和窄屏布局。
- 支持中英文全站搜索、英雄定位筛选、物品与机制分类筛选，以及当前攻略列表的排序。
- 英雄、首领和野怪的属性图标支持悬停预览、点击或轻触固定、键盘操作及中英切换。
- 已于 2026-12-19 复核物品目录、价格、数值、配方和图标，详见 [物品核验记录](reports/item-review.json)。金币使用随站点提供的 [Font Awesome Free 字体](content/fontawesome-LICENSE.txt)。
- 攻略目录可叠加地图和定位筛选，再按名称搜索或排序。
- 攻略正文包含25级技能加点表、出装分组、作者、版本与原始更新时间；可点击物品或英雄进入中文详情。
- 站内页面及资源采用相对路径，适用于 `https://用户名.github.io/仓库名/` 这类项目站点地址。
- GitHub Actions 工作流直接发布已构建的 `dist/`，不会在部署时抓取官网或重新翻译。
- 已提供404页面、来源说明与官方服务入口。

恢复了原站 22 个页面中的 26 个视频封面及点击播放功能。使用 HTTP(S) 访问时点击封面加载 YouTube 播放器；直接打开本地 HTML 时点击封面前往原视频，并有明确提示。这些视频由 YouTube 在线提供。首页另有 9 段本地视频，更新公告的 53 段 WebM 演示由官网在线提供。本地直接双击 `dist/index.html` 即可阅读和打开原视频链接，无需安装预览环境或启动服务。

GitHub部署步骤及修改翻译的方法见 `README.md`。

## 核验结果

| 检查 | 结果 |
|---|---:|
| HTML页面 | 3,330 |
| 检索条目 | 3,316 |
| 站内链接检查 | 154,236 |
| 本地资源引用检查 | 131,715 |
| 链接 / 结构错误 | 0 |
| 需处理的数字差异 | 0 |
| 已说明原因的数字表达差异 | 14 |
| 尚未匹配翻译的字符串 | 0 |
| 本地资源文件 | 1,410 |
| 资源下载失败 | 0 |
| 剩余外部图片 / 样式引用 | 0 |

`reports/validation.json` 提供详细的自动检查结果；`reports/browser-review.json` 记录实际浏览验证范围。验证不等同于在所有浏览器、设备和未来游戏版本中进行全面实测。

公开攻略还有独立的数据核对：2,739篇作者与英雄链接、68,475个技能等级、59,014条出装记录均与来源进行比对，结果见 `reports/guide-audit.json`。其中59,007条物品链接可对应现行图鉴；没有独立详情页的旧物品保留名称，不伪造目标页。

数字检查中，少数原文聊天缩写（如b4）、序数范围、分数和损坏的撇号编码含有数字字符；百分比降幅也可能从负号改为中文“降低”。仅对精确原文及精确译文相符的已审查条目采用词法例外，每一条都有说明；这些不代表忽略游戏数值。详情见 `reports/numeric-lexical-review.json` 、`reports/guide-numeric-lexical-review.json` 及 `reports/accuracy-numeric-semantic-review.json`。

## 来源差异与限制

原站部分目录摘要和详情页不一致。7处目录摘要依据同站详情作了中文校订，保留原英文用于对照，详见 `reports/source-corrections.json`。尚有混合伤害免疫规则、元素之书补货时间、幻影行靴效果等来源矛盾，分别保留并记录；没有擅自推定游戏的正确数值。玩家攻略中可能包含旧版技能名称、旧物品或作者复制错误，来源问题单独记录。

相关文件：`source-discrepancies.json`、`item-source-discrepancies.json` 及 `guide-source-discrepancies.json`（若有）。

登录、注册、交易、兑换、举报、客服、投稿、攻略投票/收藏和实时账号资料由官网处理，本地仅提供明确入口。仅采集公开攻略，其中 1 篇复查返回 404，保留原有快照并标注历史状态。图片与影片中的内嵌文字、影片语音没有重新制作；首页的 9 段背景与演示视频随站点提供，其余视频使用官方外链。

## 素材与权利

游戏文字、美术、字体、商标和标识来自原官网及其公开资源服务，权利仍归相应权利人所有。本工程不对第三方游戏素材重新授权，不宣称官方身份。原站署名：Heroes of Newerth © Garena Online；原站运营：Kongor Studios。

## 可重复构建

```bash
python -m pip install -r requirements.txt
python scripts/build.py
python scripts/check.py
python scripts/report.py
```

构建仅使用随工程附带的快照、资源及译文，无需下载翻译模型。需要更新来源时再使用采集脚本；这些脚本限速运行，在HTTP429或鉴权要求出现时停止。原始采集记录也保留曾经遇到的限流情况，当前完成度以最终 `guide-manifest.json` 和构建报告为准。
