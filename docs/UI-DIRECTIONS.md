# Web 面板 UI 重设计任务书

> 结果：默认采用方向 B「Editorial Ledger」（已复制为 `zjjjzx/webui.html`）。方向 A、C 保留在 `docs/ui-variants/`，可用 `zjjjzx serve --ui` 切换预览。

![三套设计对比](ui-variants/compare.png)

目标：把当前「够用」的面板升级为顶级审美。三个方向独立实现，最终择优整合。

## 共同约束

- 单文件 HTML，CSS/JS 全部内联；不加载任何外部字体、图标库、脚本或图片。
- 完整保留现有功能与接口，不改 `zjjjzx/web.py`：
  - 侧栏概览：需求数、教师数、最新发布、上次抓取。
  - 筛选：城市、科目、授课方式、标签、最低时薪、搜索。
  - 需求单卡片：编号、年级科目、课酬、城市/地址、发布时间、标签、匹配分。
  - 教师页：照片（`/api/media?url=...`）、姓名、学历、学校、科目、意向城市、加载更多。
  - 匹配页：教师/家长双视角、分数下限、评分构成表。
  - 详情抽屉：完整要求、学生情况、地图/站点链接、复制、决策按钮。
  - 明暗主题、Esc 关抽屉、`/` 聚焦搜索、移动端布局。
- 中文优先。字体栈使用系统字体：`-apple-system, "SF Pro Text", "PingFang SC", "Noto Sans CJK SC", "Microsoft YaHei", sans-serif`；衬线方向可用 `"Songti SC", "Noto Serif CJK SC", Georgia, serif`。
- 端到端可用：数据来自 `/api/*`，不得内置假数据；空状态、加载态、错误态必须齐备。
- 可达性：正文对比度 ≥ 4.5:1，焦点环可见，按钮有 `aria-label`，抽屉可键盘关闭。
- 响应式断点：≥1280 三列/双栏，768-1279 两列，≤600 单列 + 抽屉式筛选。
- 性能：不引入动画库；首屏 JS 解析后 1 秒内可交互；照片懒加载。
- 禁止：紫色渐变、满屏玻璃、无意义阴影、过度圆角、emoji 图标、模板化「AI 味」卡片。

## API 契约（保持不变）

```text
GET /api/stats -> {jobs, teachers, latest_publish, last_run, facets:{cities,subjects}, ...}
GET /api/jobs?city=&subject=&mode=&tag=&search=&min_hourly=&limit=
GET /api/jobs/<id>
GET /api/teachers?city=&subject=&education=&gender=&mode=&search=&limit=
GET /api/teachers/<id>
GET /api/matches?role=teacher|parent&min_score=&limit=
GET /api/media?url=<encoded>
POST /api/decision {"id","role","decision"}
```

- 需求单字段：`ext_id, title, grade, subject, subjects, price_text, hourly_text, city, address, teaching_mode, teaching_time, student_gender, requirements, student_situation, service_fee, publish_date, is_pinned, is_fulltime, is_institution, non_zhejiang, match, map_url, source_url`。
- 教师字段：`ext_id, name, gender, education, school, major, subjects, modes, cities, experience, self_intro, certificates, photo_proxy, match, is_pinned`。
- 匹配项：`item_id, role, score, hard_pass, reason, decision, breakdown{dimension:{value,weight,points,note}}, llm_pass, llm_reason, item`。

## 三个方向

### A. Liquid Glass Studio（`docs/ui-variants/liquid-glass.html`）

关键词：Apple 工作室、柔和光色、悬浮层、精密排版。

- 背景：米白与冷雾的柔和网格渐变，低饱和；卡片为半透明磨砂层，1px 高光内描边，阴影极轻。
- 主色：石墨黑文字 + 单一青绿或暖金强调色；不要紫。
- 排版：大标题紧字距，正文 14-15px，行高 1.6；数字使用等宽或特征数字。
- 结构：顶部悬浮命令栏（品牌、标签、搜索、主题），左侧筛选浮层，右侧内容。
- 细节：卡片悬停轻微上浮与高光移动；抽屉从右侧滑入；匹配分用细环或细条。
- 避免：廉价玻璃、过多模糊、全屏半透明导致可读性下降。

### B. Editorial Ledger（`docs/ui-variants/editorial.html`）

关键词：瑞士编辑设计、数据杂志、纸感、强对比。

- 背景：暖纸色 `#f6f2ea`，墨色 `#141414`，朱红或深绿单一强调。
- 排版：衬线大标题（宋体/Georgia），无衬线正文；发丝线分隔；非对称栅格；编号与分数用超大字号。
- 结构：左侧窄栏目录式筛选，主区像报纸版式；卡片不用圆角或仅 2px。
- 细节：标签做成小型印章/索引；匹配分用大号数字 + 细进度线；详情抽屉像档案页。
- 避免：过度装饰、复古噪点滤镜影响阅读。

### C. Obsidian Console（`docs/ui-variants/obsidian.html`）

关键词：Linear / Vercel、深色专业工具、信息密度、冷静。

- 背景：近黑 `#0b0d10`，1px `#1f252d` 边框，极轻径向光晕。
- 主色：冷灰文字 + 电光青或酸性绿单一强调；语义色克制。
- 排版：正文 13-14px，数字等宽；标题紧凑；键盘优先。
- 结构：左侧固定筛选轨 + 右侧卡片流；顶部细状态条；抽屉为右侧面板。
- 细节：焦点/悬停用边框亮起而非大阴影；匹配分用细条与等宽数字；骨架屏低调。
- 避免：霓虹滥用、纯黑 + 高饱和导致疲劳。

## 交付与验证

每个变体只写自己的文件，不修改其他源码，不提交 git。

本机预览：

```bash
cd /home/rap/0_workspace/02_projects/zjjjzx-tool
ZJJJZX_WEBUI=docs/ui-variants/<file>.html .venv/bin/zjjjzx serve --port 78xx
```

验证清单：

1. `node --check` 提取出的脚本无语法错误。
2. 无外部 `http(s)://` 资源引用（链接 href 除外）。
3. 用无头 Chrome 截图：
   - 桌面 1440×1000：`google-chrome --headless=new --no-sandbox --disable-gpu --hide-scrollbars --virtual-time-budget=6000 --window-size=1440,1000 --screenshot=/tmp/ui-<a|b|c>-desktop.png http://127.0.0.1:78xx/`
   - 移动 390×844：同上 `--window-size=390,844`，输出 `/tmp/ui-<a|b|c>-mobile.png`。
4. 检查需求/教师/匹配三个标签可切换，抽屉可打开，搜索与筛选请求正常。
5. 明暗主题（方向 C 可只用深色，但需说明）与空状态。

回报：文件、设计取舍、截图路径、验证命令与结果、已知限制。
