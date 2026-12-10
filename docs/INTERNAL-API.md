# 内部接口约定

本文件约束 `web.py`、`tui.py` 与核心模块之间的调用方式。实现时不得修改核心模块的公开函数签名。

## 配置

`config.py:load_config(path) -> dict`。返回的字典已合并默认值，并包含：

- `config["_config_path"]`、`config["_base_dir"]`
- `config["storage"]["database"]`、`["report"]`、`["images"]`（绝对路径）
- `config["server"]["host"]`、`["port"]`（默认 `127.0.0.1:7710`）
- `config["llm"]`、`config["maps"]`、`config["profile"]`、`config["parent"]`

## 存储

`store.py:Store(path)`，上下文管理器，线程内使用 `sqlite3`（`check_same_thread` 默认 True）。Web 服务每个请求新建 `Store`，或用锁串行化。公开方法：

```python
store.stats() -> dict
store.list_jobs(city="", subject="", grade=None, min_hourly=None, mode="",
                tag="", search="", include_inactive=False, active_only=True,
                limit=500, offset=0, order="publish") -> list[dict]
store.get_job(ext_id) -> dict | None
store.list_teachers(city="", subject="", education="", gender="", mode="",
                    search="", active_only=True, limit=500, offset=0) -> list[dict]
store.get_teacher(ext_id) -> dict | None
store.list_matches(scope, role, min_score=0, only_passed=True, limit=500) -> list[dict]
store.get_match(scope, role, item_type, item_id) -> dict | None
store.set_decision(scope, role, item_id, decision)
```

字典字段与数据库列同名。`subjects`、`modes`、`cities` 已反序列化为 `list[str]`；`is_*` 为 `bool`。

## 匹配

```python
from zjjjzx.config import Profile, ParentProfile, profile_scope
from zjjjzx.match import match_job, match_teacher, MatchResult
```

- `match_job(job: Job, profile: Profile, *, distance_meters=None, weights=None) -> MatchResult`
- `match_teacher(teacher: Teacher, parent: ParentProfile, *, weights=None) -> MatchResult`
- `MatchResult.to_dict()` 含 `hard_pass`、`reason`、`score`、`breakdown`、`llm_pass`、`llm_reason`。
- `breakdown[key] = {"value", "weight", "points", "note"}`。
- 字典转模型：`Job(**{k: d.get(k) for k in Job.__dataclass_fields__ if k in d})`，教师同理。

匹配结果写入 `matches` 表，主键 `(profile_scope, role, item_type, item_id)`：

```python
store.save_match(scope, "teacher", "job", job["ext_id"], result.to_dict())
store.save_match(scope, "parent", "teacher", teacher["ext_id"], result.to_dict())
```

## 地图

```python
from zjjjzx.maps import map_url, BaiduMaps, distance_for_job, resolve_origin
map_url(job_dict_or_Job, provider="amap") -> str
```

## 图片

```python
from zjjjzx.images import cache_image, open_path, open_url, gallery_html, print_terminal
cache_image(store, url, config["storage"]["images"]) -> dict  # {url,path,content_type,size}
```

远程图片仅允许 `www.zjjjzx.com` 与 `zjjjzx.com` 域名，防止 SSRF。

## Web 服务

入口：

```python
def run_server(config: dict, *, host: str, port: int, open_browser: bool = False) -> None
```

要求：

- 仅使用标准库 `http.server`，`ThreadingHTTPServer`。
- 绑定 `127.0.0.1` 默认；不提供目录浏览。
- 单页应用 `GET /`，内联 CSS/JS，无外部 CDN，支持浅色/深色与移动端。
- JSON 接口：
  - `GET /api/stats`
  - `GET /api/jobs?city=&subject=&mode=&tag=&search=&limit=`
  - `GET /api/jobs/<id>`
  - `GET /api/teachers?city=&subject=&education=&gender=&mode=&search=&limit=`
  - `GET /api/teachers/<id>`
  - `GET /api/matches?role=teacher|parent&limit=`
  - `GET /api/media?url=<encoded remote url>` → 图片字节，`Cache-Control: max-age=2592000`
  - `POST /api/decision` body `{"id","role","decision"}` → 写入决策
  - `GET /api/health` → `{"ok":true,"version":...}`
- `run_server` 打印访问地址；`open_browser=True` 时调用 `images.open_url`。
- 前端文件默认 `zjjjzx/webui.html`；环境变量 `ZJJJZX_WEBUI` 或 `zjjjzx serve --ui <path>` 可指向设计变体，便于本机预览。
- 每个请求须容错：缺数据返回 `[]` 或 404 JSON，不得抛出未处理异常。

## TUI

入口：

```python
def run_tui(config: dict) -> None
```

要求：

- 依赖 `textual`，缺失时模块导入失败由 CLI 捕获。
- 三个视图：需求单、教师、匹配结果；支持搜索与筛选；详情面板。
- 快捷键：`o` 打开站点/地图，`p` 查看照片（优先 `cache_image` + `open_path`，否则打印本地路径），`r` 抓取刷新，`q` 退出。
- 抓取在后台线程执行，不阻塞界面。
- 不在导入阶段执行 IO。
