# HoN 重生中文资料站

**[打开 HoN 中文资料站](https://scc172fly.github.io/noh-chinese-site/)**

Heroes of Newerth Reborn 官网公开资料的中文静态快照。原站入口：
https://heroesofnewerth.com/zh-hans/learnatorium/

**直接部署 `dist/` 即可，不需要数据库、Node.js 服务端、API 密钥或翻译服务。**

## 包含什么

- 英雄目录及 111 位英雄详情，含属性、技能、推荐出装和相关资料链接。
- 物品目录及 196 件展示物品详情，含效果、数值和合成关系。
- 地图、机制、首领、小兵与野怪的公开资料。
- 34 篇版本更新公告，以及官网介绍、规则和相关公开说明。
- 玩家攻略总目录、111 个英雄分类目录，以及公开列表可读取的玩家攻略正文、25 级加点表和出装路线。具体篇数见翻译报告。
- 中文、英文双语检索，定位/物品/机制分类筛选，中英文原文切换。
- 原站主要图片与样式、适配中文的导航、手机布局、完整相对路径。

采集日期：2026-11-28。所有页面都能查看对应官方来源。准确覆盖数量与限制见 `reports/build-report.json` 和 `TRANSLATION_REPORT.md`。

## 最快部署到 GitHub Pages

1. 在仓库的 **Settings → Pages → Build and deployment → Source** 选择 **GitHub Actions**。
2. 将代码推送到 main，或在 **Actions → Deploy Chinese HoN site to GitHub Pages → Run workflow** 手动运行。
3. 部署成功后，在工作流的 github-pages 环境中查看网址。

工作流使用仓库中的快照和译文构建并检查 dist/，然后发布静态文件。构建无需重新抓取官网或调用翻译服务。网页与资源使用相对路径，可部署在 GitHub Pages 的仓库子路径。

[GitHub Pages 自定义工作流](https://docs.github.com/en/pages/getting-started-with-github-pages/using-custom-workflows-with-github-pages)

## 本地双击打开（无需启动服务）

克隆后请先按下文的构建命令生成 dist/，然后用 Chrome 或 Edge 打开：

- 网站首页：`dist/index.html`
- 学习中心：`dist/learnatorium/index.html`
- 截图中的翡翠守望者视频所在公告：`dist/patch-notes/0.10.2/index.html`

网页正文、图片、站内跳转和本地搜索可直接使用。无需安装 Python、Node，也无需启动本地服务；Python 仅在重新构建或修改站点时需要。

视频封面已恢复。直接打开 HTML 时，点击封面或“在 YouTube 观看”会在浏览器新页面打开对应原视频，需要联网且能够访问 YouTube。视频文件没有打包进工程，因此不能离线观看。

YouTube 嵌入播放器需要有效网页来源；本地文件页面无法稳定提供，因此直接双击时使用原视频链接。以后部署到 GitHub Pages 等 HTTP(S) 站点后，点击封面会在当前页面加载播放器。GitHub 并不是本地阅读或打开原视频的前提。

## 工程结构

| 路径 | 用途 |
|---|---|
| `dist/` | 已生成的静态站点，部署这一目录 |
| `content/glossary.json` | 英雄、物品、技能和游戏术语的统一译名 |
| `content/original-ui-zh.json` | 复用的官方简中 UI 文案 |
| `content/overrides-*.json` | 精确原文校订；其中 audit 为本轮准确性审查修订 |
| `content/inline-*.json` | 已有中文段落中夹杂的界面词、皮肤名与短语 |
| `content/translations.json` | 可重复使用的全站翻译记忆 |
| `content/site.css`、`content/site.js` | 中文适配与静态交互 |
| `source/pages/` | 采集的公开原页，供核对与重新构建 |
| `source/assets/` | 本地图片、字体和样式资源 |
| `source/gamedata.json` | 原站公开游戏资料快照 |
| `source/guides/` | 公开玩家攻略内容快照 |
| `scripts/build.py` | 从快照和译文生成静态站 |
| `scripts/check.py` | 站内链接、资源、残留脚本、数值和覆盖验证 |
| `scripts/crawl.py`、`scripts/guides.py`、`scripts/assets.py` | 可恢复、限速的公开内容与资源更新工具 |
| `reports/` | 来源、覆盖、资源与校对记录 |
| `.github/workflows/pages.yml` | GitHub Pages 自动部署工作流 |

## 修改翻译

建议在 `content/overrides-custom.json` 中添加精确的原文 → 中文映射，例如：

```json
{
  "Back to Heroes": "返回英雄列表",
  "Grants the ability to teleport short distances.": "获得短距离传送能力。"
}
```

安装构建依赖后重新生成：

```bash
python -m pip install -r requirements.txt
python -X utf8 scripts/build.py
python -X utf8 scripts/check.py
```

检查发现断链或未解释的数值差异时会返回失败，请先核对 `reports/numeric-final-review.json`。

翻译优先级为：`overrides-custom.json` 中的自定义修订 → 英雄、物品与技能的统一名称 → 本轮 audit 审校覆盖 → 其他既有校订 → 术语/官方 UI → 已保存译文。原始英文与数值来源保留在快照和中英切换字段中。不要在 `dist/` 直接修改需要长期保留的翻译，下一次构建会覆盖生成文件。

## 更新来源

采集工具只读取公开页面。默认限速，并在 HTTP 429 时停止排队；请按原站 `Retry-After` 提示等待。无需为了部署而重新采集。官网的部分攻略 HTML 仅包含搜索引擎元数据；`scripts/guides.py` 使用官网前端实际调用的公开资料接口获取已观察到的攻略 ID，并生成可读正文。它不需要登录，遇到鉴权要求或限流会停止，不读取隐藏或已删除的攻略。

先阅读 `python scripts/crawl.py --help`、`python scripts/guides.py --help` 和 `python scripts/assets.py --help`。更新后的新字符串可通过 `python scripts/content.py` 提取，然后人工补充译文。可选的 `scripts/translate.py` 只用于本地辅助初译，它需要另行安装 CTranslate2、SentencePiece 和 Argos 英中模型；网站运行及 GitHub 部署不依赖这些模型。

## 翻译准确性审查

本轮审校报告见 `TRANSLATION_ACCURACY_REPORT.md`；逐条原文、修订前后译文、理由、页面范围和剩余来源疑点保存在 `reports/translation-accuracy-*.json`。Monkey King 统一采用“美猴王”，技能与物品名保留英文对照。

重新构建会继续采用本轮修订，不会被旧翻译批次覆盖；你的 `overrides-custom.json` 自定义修订仍有最高优先级。

## 已知边界

这是公开资料的中文快照。账号登录、注册、商城交易、兑换、举报、工单、投稿、攻略投票/收藏和实时玩家信息由官方站点处理。已保存的攻略正文在本站阅读，实时变化以官网为准；公开目录快照不等于整个持续变化的投稿数据库。它们以清楚标识的官方入口呈现，不提供仿制登录或支付表单。图片和影片中的内嵌文字、影片语音未重新制作；原始视频保持官方外链。玩家昵称、品牌名、按键、代码与英文检索别名按用途保留。

本版已按全站译文清单逐项对照核验，范围包括英雄、技能、物品、机制、地图与单位资料、更新公告、攻略正文与标题，以及界面和文本属性。经上下文确认的译错已修订，原文自身的冲突、旧版信息和含义不明的简称单列记录。这是 AI 辅助对照审校，不是官方中文术语认证，也不等同于逐项游戏客户端实测。原站自身的机制说明冲突和未解析数值占位符有专门记录；不凭空补写游戏数值。

原始游戏文本、美术、商标与标识归各自权利人所有，原站运营为 Kongor Studios，Heroes of Newerth © Garena Online。本工程不对这些第三方素材重新授权，也不宣称官方身份。
