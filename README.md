# 浙江家教网工具

浙江家教信息网（<https://www.zjjjzx.com>）的本地数据工具：抓取补课需求与教师简历，做规则预筛、双向人岗匹配、语义复核，并提供 CLI、TUI、本地 Web 面板与终端看图。

站点当前为服务端渲染页面，没有登录、接口或详情页；全部字段内联在列表 HTML 的 `data-*` 与标签中。本项目据此重建了解析器，并按新版页面补齐了教师简历库。

![Web 面板：Editorial Ledger](docs/web-panel.png)

## 功能

- **需求单抓取**：一次取回全部在架需求（约 80 条），字段含城市、年级、科目、课酬、地址、授课方式、学生性别、授课时间、要求、学生情况、信息服务费，以及专职/机构/高端入户/置顶标签。
- **教师简历抓取**：22 页、约 210 位教师，含照片、学历、学校、专业、可教科目、授课方式、意向城市、教学经验、自我介绍、证书。
- **双向匹配**：教师档案筛需求单（默认），或家长需求推荐教师（`--role parent`）。
- **透明评分**：科目、年级、地点、课酬、方式、新鲜度逐项归一化，输出权重、得分与说明；硬条件单独列出。
- **语义复核**：可选调用本机 LLM 网关，对分数处于临界区间的条目做二次研判。
- **地图测距**：可选百度地图地理编码与驾车距离，结果本地缓存。
- **终端看图**：教师照片以 Unicode 半块字符在终端内渲染，也可用系统看图工具或浏览器画廊查看。
- **三种界面**：Rich CLI、Textual TUI、零依赖本地 Web 面板（含图片代理与详情抽屉）。
- **增量存储**：SQLite 去重，记录首次出现、最后出现、最后变更时间；全量抓取时标记下线。

## 安装

需要 Python 3.10 或更高版本。

```bash
git clone https://github.com/connectedGraph/zjjjzx-watcher.git zjjjzx-tool
cd zjjjzx-tool
./install.sh
```

`install.sh` 在 `/data/venvs/zjjjzx-tool` 创建虚拟环境并软链为 `.venv`，可幂等重复执行；如需换位置，设置 `ZJJJZX_VENV=/path/to/venv`。

TUI 与测试依赖按需安装：

```bash
.venv/bin/pip install -e '.[tui,dev]'
```

## 配置

```bash
cp config.example.json config.json
cp .env.example .env      # 可选，填百度地图 AK 或 LLM 密钥
```

`config.json` 主要字段：

| 字段 | 说明 |
| --- | --- |
| `source.base_url` | 站点根地址 |
| `source.delay_seconds` | 请求间隔，默认 0.8 秒 |
| `source.city` | 只抓某个城市的需求，留空为全部 |
| `profile` | 教师视角档案：科目、年级、城市、区域、授课方式、最低时薪、最大驾车距离、排除词、特殊年级规则、自然语言条件 |
| `parent` | 家长视角档案：城市、科目、年级、授课方式、最低学历、偏好院校 |
| `matching.weights` | 各维度权重，默认合计 100 |
| `maps` | 百度地图 AK 的环境变量名、城市与出发点 |
| `llm` | OpenAI 兼容网关地址、模型、密钥环境变量；默认 `http://127.0.0.1:8787/v1` |
| `storage` | 数据库、报告与图片缓存路径，相对配置文件目录 |
| `server` | Web 面板监听地址，默认 `127.0.0.1:7710` |

密钥只从环境变量读取，不写入配置文件。LLM 默认走本机网关，网关密钥会尝试从 `~/llm.yaml` 读取，因此通常无需额外配置。

## 使用

### 抓取与浏览

```bash
zjjjzx fetch                     # 需求单 + 全部教师页，约 25 次请求
zjjjzx fetch --jobs-only         # 只抓需求单，约 1 次请求
zjjjzx fetch --full              # 全量刷新，并把本次未出现的条目标记为下线
zjjjzx fetch --city 杭州市       # 只抓指定城市的需求

zjjjzx list --city 宁波市 --subject 数学 --limit 20
zjjjzx list --tag fulltime --mode online
zjjjzx show d8552                # 详情 + 地图链接
zjjjzx show d8552 --open --map   # 直接在高德/百度地图打开地址
zjjjzx stats
zjjjzx rejected --limit 20      # 未通过预筛的需求与原因
zjjjzx history                 # 抓取批次
zjjjzx import-legacy ../zjjjzx-watcher/data/watcher.db   # 导入旧版历史条目（可选）
```

### 教师

```bash
zjjjzx teachers --city 宁波市 --subject 数学 --education 硕士
zjjjzx teacher t318              # 简历详情
zjjjzx teacher t318 --photo      # 终端内渲染照片
zjjjzx photo t318 --open         # 用系统看图工具打开
zjjjzx gallery --limit 30 --open # 生成照片画廊并在浏览器打开
zjjjzx image <url|路径>          # 查看任意图片
```

`photo` 使用 24 位色半块字符，适用于绝大多数终端；非 TTY 环境自动降级为灰度。宽高比、缩放由 `--width` 控制，默认 48 列。

### 匹配

```bash
zjjjzx match                     # 教师 → 需求
zjjjzx match --role parent       # 家长 → 教师
zjjjzx match --min-score 70 --limit 10
zjjjzx match --llm               # 对 min-score 到 llm_max 之间的条目做语义复核
zjjjzx match --job d8578         # 为某条需求推荐教师
zjjjzx match --teacher t318      # 为某位教师推荐需求
zjjjzx explain d8578             # 查看评分构成
```

匹配结果写入 `matches` 表，按档案指纹隔离；改动 `profile` 或权重后重新运行即可。评分细节与调参见 [docs/MATCHING.md](docs/MATCHING.md)。

### 看图与链接

`zjjjzx open <编号>` 默认按地址打开高德地图搜索；`--site` 打开站点首页；教师编号会打开照片；`zjjjzx open <url>` 直接打开任意链接。需求单没有独立详情页，地图链接由地址拼接，不调用地图接口。

需要以浏览器方式集中看图时：

```bash
zjjjzx serve --open              # 本地面板，图片经 /api/media 代理并缓存
zjjjzx serve --ui docs/ui-variants/editorial.html --port 7812   # 预览设计变体
zjjjzx gallery --open            # 纯静态照片画廊
```

### 面板与终端界面

```bash
zjjjzx serve --port 7710 --open  # Web 面板：需求 / 教师 / 匹配
zjjjzx tui                       # Textual 终端界面
zjjjzx report --open             # 单文件 HTML 报告
zjjjzx watch --interval 30       # 定时抓取并匹配
```

### 界面主题

默认前端为 **Editorial Ledger**：暖纸底、墨色文字、朱红强调，衬线标题与档案式详情。另保留两套独立设计，可用 `--ui` 切换：

```bash
zjjjzx serve --ui docs/ui-variants/liquid-glass.html --port 7811   # 液态玻璃 / Apple 工作室
zjjjzx serve --ui docs/ui-variants/obsidian.html --port 7812       # 深色专业工具 / Linear 风
```

三套前端共用同一套 `/api/*`，功能与数据完全一致。

![三套设计对比](docs/ui-variants/compare.png)

Web 面板为单页应用，左侧是概览与筛选，主区分为需求单、教师、匹配三个标签；点击卡片打开详情抽屉，可跳转站点原页或地图、复制信息、标记「感兴趣 / 已联系 / 忽略」。教师照片经 `/api/media` 代理并缓存到本地，避免重复下载；页面支持明暗主题与移动端布局。

TUI 快捷键：`/` 搜索，`Enter` 生效，`Esc` 清空筛选，`o` 打开当前条目，`m` 打开地图，`p` 查看照片，`r` 后台抓取，`F5` 重新读取数据，`q` 退出。较窄终端建议至少 100 列。

## 匹配模型

完整说明见 [docs/MATCHING.md](docs/MATCHING.md)。以下为概要。

### 教师 → 需求

硬条件（命中即淘汰）：

- 城市不在意向范围；地址不在意向区域。
- 授课方式不兼容（线上/线下）。
- 专职、机构、高端入户标签与档案不符。
- 命中排除词（如「专职在校老师」「雅思」）。
- 科目不匹配（全科、作业辅导、理科、科学按覆盖关系降级处理）。
- 年级偏离超过一级。
- 课酬低于最低时薪；驾车距离超过上限。
- 特殊年级规则，例如英语不接初三、高三。

评分维度与默认权重：

| 维度 | 权重 | 计算 |
| --- | --- | --- |
| 科目 | 25 | 精确命中 1.0；全科 0.9；科学含物理/化学 0.5；作业辅导 0.6 |
| 年级 | 20 | 命中 1.0；相邻 0.5；继续偏离递减 |
| 地点 | 20 | 城市命中 1.0，叠加驾车距离比例 |
| 课酬 | 15 | 时薪相对最低时薪或 120 元基准归一化 |
| 方式 | 10 | 兼容 1.0 |
| 新鲜度 | 10 | 按发布时间线性衰减，约 20 天归零 |

### 家长 → 教师

硬条件：意向城市、可教科目、授课方式、最低学历。

评分维度：科目 25、地点 20、学历 20、院校 10、经验 15、新鲜度 10。院校按 985/211/双一流与省内重点分层；经验按「提分、中考、高考、竞赛、一对一、机构」等关键词与经历篇幅计分。

### 语义复核

`--llm` 只处理分数位于 `min_score` 与 `llm_max`（默认 85）之间的条目，避免全量调用。提示词要求返回固定 JSON：`pass`、`confidence`、`reason`、`extracted`。接口失败按单条降级，不影响整体。

## 数据结构

SQLite 默认位于 `data/zjjjzx.db`：

| 表 | 用途 |
| --- | --- |
| `jobs` | 需求单，主键为站点编号（如 `d8552`） |
| `teachers` | 教师简历，主键优先取照片文件名中的站点 ID |
| `matches` | 匹配结果，按 `(profile_scope, role, item_type, item_id)` 唯一 |
| `runs` | 抓取批次与统计 |
| `map_cache` | 地址 → 坐标与驾车距离 |
| `image_cache` | 远程图片 → 本地缓存路径 |

需求单的 `content_hash` 覆盖全部公开字段；内容变化时更新 `last_changed_at`，未变化只刷新 `last_seen_at`。

## Web 接口

本地面板同时提供 JSON 接口，便于脚本调用：

```text
GET  /api/stats
GET  /api/jobs?city=&subject=&mode=&tag=&search=&limit=
GET  /api/jobs/<id>
GET  /api/teachers?city=&subject=&education=&gender=&mode=&search=&limit=
GET  /api/teachers/<id>
GET  /api/matches?role=teacher|parent&limit=
GET  /api/media?url=<encoded-url>      # 仅允许 zjjjzx.com 图片，本地缓存
POST /api/decision                     # {"id","role","decision"}
GET  /api/health
```

## 目录

```text
zjjjzx/
  models.py      数据模型、价格/年级/科目/城市解析
  fetcher.py     限速抓取与重试
  parser.py      需求单与教师卡片解析
  crawler.py     抓取编排
  store.py       SQLite 存储
  config.py      配置与档案
  match.py       规则预筛与透明评分
  llm.py         OpenAI 兼容语义研判
  maps.py        百度地理编码、驾车距离、地图链接
  images.py      图片缓存、终端渲染、画廊
  cli.py         命令行
  tui.py         终端界面
  web.py         本地 Web 面板
  report.py      单文件 HTML 报告
docs/
  SITE-PROBE.md  站点结构探测记录
  INTERNAL-API.md 模块与接口约定
tests/
```

## 开发

```bash
.venv/bin/python -m pytest -q
.venv/bin/ruff check .            # 需安装 dev 依赖
```

解析器测试使用 `tests/fixtures/` 中截取的页面片段，不依赖网络。抓取测试请手动执行并控制频率。

## 使用边界

- 只抓取站点公开列表页，不登录、不绕过访问控制、不调用未公开接口。
- 默认 0.8 秒间隔、串行请求；不要缩短间隔或并发抓取。
- 数据仅供个人求职与选师参考；不要批量转载、转售或用于自动化营销。
- 联系方式以站点展示为准，本项目不抓取、不推断、不存储个人联系方式。
- Web 面板默认只监听 `127.0.0.1`；不要绑定 `0.0.0.0` 后暴露到不可信网络，面板没有鉴权。

## 许可

MIT
