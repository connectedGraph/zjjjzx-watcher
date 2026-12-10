"""本地 Web 数据面板。

仅使用标准库 http.server 提供单页工作台与 JSON 接口。每个请求新建
Store 连接，避免 sqlite3 的跨线程限制；未捕获异常统一转为 JSON 500，
服务本身不退出。
"""

from __future__ import annotations

import gzip
import json
import mimetypes
import os
import sys
import threading
import time
import traceback
import urllib.error
import urllib.parse
import urllib.request
import zlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from . import __version__
from .config import profile_scope
from .fetcher import Fetcher, FetchError
from .images import cache_image, open_url
from .maps import map_url
from .store import Store

WEBUI_FILE = "webui.html"
WEBUI_ENV = "ZJJJZX_WEBUI"
ALLOWED_MEDIA_HOSTS = {"zjjjzx.com", "www.zjjjzx.com"}
ALLOWED_MEDIA_SCHEMES = {"http", "https"}
ALLOWED_MEDIA_PORTS = {None, 80, 443}
ALLOWED_DECISIONS = {"pending", "interested", "contacted", "rejected"}
TAG_NAMES = {
    "is_pinned": "置顶",
    "is_fulltime": "专职单",
    "is_institution": "机构单",
    "non_zhejiang": "高端入户",
}
MEDIA_CACHE_CONTROL = "max-age=2592000"


def _resolve_webui() -> Path:
    """返回前端文件路径。ZJJJZX_WEBUI 可指向设计变体，便于本机预览。"""
    override = os.environ.get(WEBUI_ENV, "").strip()
    if not override:
        return Path(__file__).with_name(WEBUI_FILE)
    path = Path(override).expanduser()
    if not path.is_absolute():
        path = Path.cwd() / path
    return path

# 图片下载串行化，避免同一 URL 被并发的多个请求重复写入。
_MEDIA_LOCK = threading.Lock()


def _json_bytes(payload: Any) -> bytes:
    return json.dumps(payload, ensure_ascii=False, default=str).encode("utf-8")


def _clamp(value: int, minimum: int, maximum: int) -> int:
    return max(minimum, min(value, maximum))


def _first(query: dict[str, list[str]], key: str, default: str = "") -> str:
    values = query.get(key)
    return values[0].strip() if values else default


def _int_param(
    query: dict[str, list[str]], key: str, default: int, minimum: int, maximum: int
) -> int:
    try:
        return _clamp(int(_first(query, key)), minimum, maximum)
    except (TypeError, ValueError):
        return default


def _float_param(query: dict[str, list[str]], key: str) -> float | None:
    raw = _first(query, key)
    if not raw:
        return None
    try:
        value = float(raw)
    except ValueError:
        return None
    return max(0.0, value)


def _validate_media_url(raw: str) -> str | None:
    """校验远程图片地址，仅放行站点域名，防止 SSRF。"""
    if not raw or any(ord(ch) < 0x20 for ch in raw):
        return None
    try:
        parsed = urllib.parse.urlsplit(raw.strip())
        host = (parsed.hostname or "").lower().rstrip(".")
        port = parsed.port
    except ValueError:
        return None
    if parsed.scheme not in ALLOWED_MEDIA_SCHEMES:
        return None
    if host not in ALLOWED_MEDIA_HOSTS:
        return None
    if parsed.username or parsed.password:
        return None
    if port not in ALLOWED_MEDIA_PORTS:
        return None
    if not parsed.path:
        return None
    return urllib.parse.urlunsplit(parsed)


class _SafeRedirectHandler(urllib.request.HTTPRedirectHandler):
    """只允许重定向回站点域名，避免借重定向访问内网地址。"""

    def redirect_request(
        self,
        req: urllib.request.Request,
        fp: Any,
        code: int,
        msg: str,
        headers: Any,
        newurl: str,
    ) -> urllib.request.Request | None:
        if _validate_media_url(newurl) is None:
            raise urllib.error.HTTPError(
                req.full_url, 403, "重定向目标不在允许范围", headers, fp
            )
        return super().redirect_request(req, fp, code, msg, headers, newurl)


class _SafeFetcher(Fetcher):
    """下载图片时拒绝跨域重定向，并在读取前复核最终地址。"""

    def _open(self, url: str) -> tuple[bytes, str, str]:
        self._wait()
        request = urllib.request.Request(
            url,
            headers={
                "User-Agent": self.user_agent,
                "Accept": "image/avif,image/webp,image/apng,image/svg+xml,image/*,*/*;q=0.8",
                "Accept-Language": "zh-CN,zh;q=0.9",
                "Accept-Encoding": "gzip, deflate",
                "Referer": "https://www.zjjjzx.com/",
            },
        )
        opener = urllib.request.build_opener(_SafeRedirectHandler())
        last_error: Exception | None = None
        for attempt in range(self.retries + 1):
            try:
                with opener.open(request, timeout=self.timeout) as response:
                    if _validate_media_url(response.geturl()) is None:
                        raise FetchError("图片重定向目标不在允许范围")
                    body = response.read()
                    encoding = response.headers.get("Content-Encoding", "")
                    if encoding == "gzip":
                        body = gzip.decompress(body)
                    elif encoding == "deflate":
                        body = zlib.decompress(body)
                    content_type = response.headers.get("Content-Type", "")
                    charset = response.headers.get_content_charset() or "utf-8"
                    self._last = time.monotonic()
                    return body, charset, content_type
            except FetchError:
                raise
            except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError, OSError) as error:
                last_error = error
                if isinstance(error, urllib.error.HTTPError) and error.code in (403, 404):
                    break
                if attempt < self.retries:
                    time.sleep(1.5 * (attempt + 1))
        raise FetchError(f"抓取失败 {url}: {last_error}") from last_error


def _match_view(match: dict[str, Any] | None) -> dict[str, Any] | None:
    if not match:
        return None
    return {
        "score": float(match.get("score") or 0),
        "hard_pass": bool(match.get("hard_pass")),
        "reason": match.get("reason") or "",
        "decision": match.get("decision") or "pending",
        "breakdown": match.get("breakdown") or {},
        "llm_pass": match.get("llm_pass"),
        "llm_reason": match.get("llm_reason") or "",
    }


def _job_view(job: dict[str, Any], match: dict[str, Any] | None = None, provider: str = "amap") -> dict[str, Any]:
    view = dict(job)
    view["match"] = _match_view(match)
    view["map_url"] = map_url(view, provider=provider) if view.get("address") else ""
    return view


def _teacher_view(teacher: dict[str, Any], match: dict[str, Any] | None = None) -> dict[str, Any]:
    view = dict(teacher)
    view["match"] = _match_view(match)
    photo = view.get("photo_url") or ""
    view["photo_proxy"] = "/api/media?url=" + urllib.parse.quote(photo, safe="") if photo else ""
    return view


class PanelServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, address: tuple[str, int], config: dict[str, Any]) -> None:
        super().__init__(address, PanelHandler)
        self.config = config
        self.scope = profile_scope(config)
        self.database = config["storage"]["database"]
        self.images_dir = config["storage"]["images"]
        self.map_provider = (config.get("maps") or {}).get("provider", "amap")


class PanelHandler(BaseHTTPRequestHandler):
    server_version = f"zjjjzx-web/{__version__}"
    protocol_version = "HTTP/1.1"

    server: PanelServer  # type: ignore[assignment]

    # ---------- HTTP 入口 ----------
    def do_GET(self) -> None:  # noqa: N802
        try:
            self._handle_get()
        except (BrokenPipeError, ConnectionResetError):
            return
        except Exception as error:  # pragma: no cover - 兜底保护
            self._handle_unexpected(error)

    def do_POST(self) -> None:  # noqa: N802
        try:
            self._handle_post()
        except (BrokenPipeError, ConnectionResetError):
            return
        except Exception as error:  # pragma: no cover - 兜底保护
            self._handle_unexpected(error)

    def log_message(self, fmt: str, *args: Any) -> None:
        sys.stderr.write(f"[web] {self.address_string()} {fmt % args}\n")

    # ---------- 路由 ----------
    def _handle_get(self) -> None:
        parsed = urllib.parse.urlsplit(self.path)
        segments = [urllib.parse.unquote(part) for part in parsed.path.split("/") if part]
        query = urllib.parse.parse_qs(parsed.query, keep_blank_values=True)

        if not segments:
            self._serve_webui()
            return
        if segments == ["favicon.ico"]:
            self._send_bytes(b"", "image/x-icon", status=204)
            return
        if segments[0] != "api":
            self._send_json({"ok": False, "error": "not_found", "message": "资源不存在"}, 404)
            return

        route = segments[1:]
        if route == ["health"]:
            self._api_health()
        elif route == ["stats"]:
            self._api_stats()
        elif route == ["jobs"]:
            self._api_jobs(query)
        elif len(route) == 2 and route[0] == "jobs":
            self._api_job(route[1])
        elif route == ["teachers"]:
            self._api_teachers(query)
        elif len(route) == 2 and route[0] == "teachers":
            self._api_teacher(route[1])
        elif route == ["matches"]:
            self._api_matches(query)
        elif route == ["media"]:
            self._api_media(query)
        else:
            self._send_json({"ok": False, "error": "not_found", "message": "接口不存在"}, 404)

    def _handle_post(self) -> None:
        parsed = urllib.parse.urlsplit(self.path)
        segments = [urllib.parse.unquote(part) for part in parsed.path.split("/") if part]
        if segments == ["api", "decision"]:
            self._api_decision()
            return
        self._send_json({"ok": False, "error": "not_found", "message": "接口不存在"}, 404)

    # ---------- 页面 ----------
    def _serve_webui(self) -> None:
        path = _resolve_webui()
        try:
            body = path.read_bytes()
        except OSError as error:
            self._send_json(
                {"ok": False, "error": "webui_missing", "message": f"前端文件不可读：{error}"},
                500,
            )
            return
        self._send_bytes(body, "text/html; charset=utf-8", cache_control="no-cache")

    # ---------- 接口 ----------
    def _api_health(self) -> None:
        with Store(self.server.database) as store:
            store.connection.execute("SELECT 1").fetchone()
        self._send_json(
            {
                "ok": True,
                "version": __version__,
                "database": self.server.database,
                "profile_scope": self.server.scope,
            }
        )

    def _api_stats(self) -> None:
        with Store(self.server.database) as store:
            stats = store.stats()
            jobs = store.list_jobs(limit=5000)
            teachers = store.list_teachers(limit=5000)

        city_counts: dict[str, int] = {}
        subject_counts: dict[str, int] = {}
        education_counts: dict[str, int] = {}
        for job in jobs:
            city = job.get("city") or ""
            if city:
                city_counts[city] = city_counts.get(city, 0) + 1
            for subject in job.get("subjects") or ([job["subject"]] if job.get("subject") else []):
                if subject:
                    subject_counts[subject] = subject_counts.get(subject, 0) + 1
        for teacher in teachers:
            for city in teacher.get("cities") or []:
                if city:
                    city_counts[city] = city_counts.get(city, 0) + 1
            for subject in teacher.get("subjects") or []:
                if subject:
                    subject_counts[subject] = subject_counts.get(subject, 0) + 1
            education = teacher.get("education") or ""
            if education:
                education_counts[education] = education_counts.get(education, 0) + 1

        def ordered(counts: dict[str, int]) -> list[dict[str, Any]]:
            return [
                {"name": name, "count": count}
                for name, count in sorted(counts.items(), key=lambda item: (-item[1], item[0]))
            ]

        tags = [
            {
                "key": key,
                "name": name,
                "count": sum(1 for job in jobs if job.get(key)),
            }
            for key, name in TAG_NAMES.items()
        ]
        modes = [
            {
                "key": "offline",
                "name": "线下",
                "count": sum(1 for job in jobs if "线下" in (job.get("teaching_mode") or "")),
            },
            {
                "key": "online",
                "name": "线上",
                "count": sum(1 for job in jobs if "线上" in (job.get("teaching_mode") or "")),
            },
        ]
        stats["facets"] = {
            "cities": ordered(city_counts),
            "subjects": ordered(subject_counts),
            "educations": ordered(education_counts),
            "tags": tags,
            "modes": modes,
        }
        stats["profile_scope"] = self.server.scope
        self._send_json(stats)

    def _api_jobs(self, query: dict[str, list[str]]) -> None:
        params = {
            "city": _first(query, "city"),
            "subject": _first(query, "subject"),
            "mode": _first(query, "mode"),
            "tag": _first(query, "tag"),
            "search": _first(query, "search"),
            "min_hourly": _float_param(query, "min_hourly"),
            "grade": None,
            "limit": _int_param(query, "limit", 500, 1, 2000),
        }
        raw_grade = _first(query, "grade")
        if raw_grade.isdigit():
            params["grade"] = int(raw_grade)
        with Store(self.server.database) as store:
            jobs = store.list_jobs(**params)
            matches = {row["item_id"]: row for row in store.list_matches(
                self.server.scope, "teacher", min_score=0, only_passed=False, limit=5000
            )}
        result = [
            _job_view(job, matches.get(job["ext_id"]), self.server.map_provider)
            for job in jobs
        ]
        self._send_json(result)

    def _api_job(self, ext_id: str) -> None:
        with Store(self.server.database) as store:
            job = store.get_job(ext_id)
            if not job:
                self._send_json(
                    {"ok": False, "error": "not_found", "message": f"需求单 {ext_id} 不存在"},
                    404,
                )
                return
            match = store.get_match(self.server.scope, "teacher", "job", ext_id)
        self._send_json(_job_view(job, match, self.server.map_provider))

    def _api_teachers(self, query: dict[str, list[str]]) -> None:
        params = {
            "city": _first(query, "city"),
            "subject": _first(query, "subject"),
            "education": _first(query, "education"),
            "gender": _first(query, "gender"),
            "mode": _first(query, "mode"),
            "search": _first(query, "search"),
            "limit": _int_param(query, "limit", 500, 1, 2000),
        }
        with Store(self.server.database) as store:
            teachers = store.list_teachers(**params)
            matches = {row["item_id"]: row for row in store.list_matches(
                self.server.scope, "parent", min_score=0, only_passed=False, limit=5000
            )}
        result = [_teacher_view(teacher, matches.get(teacher["ext_id"])) for teacher in teachers]
        self._send_json(result)

    def _api_teacher(self, ext_id: str) -> None:
        with Store(self.server.database) as store:
            teacher = store.get_teacher(ext_id)
            if not teacher:
                self._send_json(
                    {"ok": False, "error": "not_found", "message": f"教师 {ext_id} 不存在"},
                    404,
                )
                return
            match = store.get_match(self.server.scope, "parent", "teacher", ext_id)
        self._send_json(_teacher_view(teacher, match))

    def _api_matches(self, query: dict[str, list[str]]) -> None:
        role = _first(query, "role", "teacher") or "teacher"
        if role not in ("teacher", "parent"):
            self._send_json(
                {"ok": False, "error": "bad_request", "message": "role 只能为 teacher 或 parent"},
                400,
            )
            return
        limit = _int_param(query, "limit", 500, 1, 2000)
        min_score = _float_param(query, "min_score") or 0
        with Store(self.server.database) as store:
            matches = store.list_matches(
                self.server.scope, role, min_score=min_score, only_passed=True, limit=limit
            )
            result = []
            for match in matches:
                item_type = match.get("item_type") or ("job" if role == "teacher" else "teacher")
                item_id = match.get("item_id") or ""
                item: dict[str, Any] | None
                if item_type == "job":
                    job = store.get_job(item_id)
                    item = _job_view(job, match, self.server.map_provider) if job else None
                else:
                    teacher = store.get_teacher(item_id)
                    item = _teacher_view(teacher, match) if teacher else None
                entry = dict(match)
                entry["score"] = float(match.get("score") or 0)
                entry["hard_pass"] = bool(match.get("hard_pass"))
                entry["llm_pass"] = (
                    None if match.get("llm_pass") is None else bool(match.get("llm_pass"))
                )
                entry["match"] = _match_view(match)
                entry["item"] = item
                entry["item_missing"] = item is None
                result.append(entry)
        self._send_json(result)

    def _api_media(self, query: dict[str, list[str]]) -> None:
        raw_url = _first(query, "url")
        url = _validate_media_url(raw_url)
        if not url:
            self._send_json(
                {"ok": False, "error": "forbidden", "message": "仅允许 zjjjzx.com 与 www.zjjjzx.com 的图片"},
                403,
            )
            return
        try:
            with Store(self.server.database) as store:
                with _MEDIA_LOCK:
                    info = cache_image(
                        store,
                        url,
                        self.server.images_dir,
                        fetcher=_SafeFetcher(delay=0.0, timeout=15.0),
                    )
            path = Path(info.get("path") or "")
            if not path.is_file():
                raise FileNotFoundError("缓存文件不存在")
            body = path.read_bytes()
            content_type = (info.get("content_type") or "").split(";")[0].strip()
            if not content_type or content_type == "application/octet-stream":
                content_type = mimetypes.guess_type(path.name)[0] or ""
            if not content_type.startswith("image/"):
                self._send_json(
                    {"ok": False, "error": "bad_gateway", "message": "远程资源不是图片"},
                    502,
                )
                return
            self._send_bytes(body, content_type, cache_control=MEDIA_CACHE_CONTROL)
        except Exception as error:
            self._send_json(
                {"ok": False, "error": "media_fetch_failed", "message": f"图片获取失败：{error}"},
                502,
            )

    def _api_decision(self) -> None:
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = 0
        if length <= 0 or length > 64 * 1024:
            self._send_json({"ok": False, "error": "bad_request", "message": "请求体无效"}, 400)
            return
        try:
            payload = json.loads(self.rfile.read(length).decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            self._send_json({"ok": False, "error": "bad_request", "message": "JSON 解析失败"}, 400)
            return
        if not isinstance(payload, dict):
            self._send_json({"ok": False, "error": "bad_request", "message": "请求体必须是对象"}, 400)
            return
        item_id = str(payload.get("id") or "").strip()
        role = str(payload.get("role") or "").strip()
        decision = str(payload.get("decision") or "").strip()
        if not item_id or role not in ("teacher", "parent") or decision not in ALLOWED_DECISIONS:
            self._send_json(
                {
                    "ok": False,
                    "error": "bad_request",
                    "message": "id、role、decision 缺失或取值非法",
                },
                400,
            )
            return
        item_type = "job" if role == "teacher" else "teacher"
        with Store(self.server.database) as store:
            if store.get_match(self.server.scope, role, item_type, item_id) is None:
                self._send_json(
                    {"ok": False, "error": "not_found", "message": "匹配记录不存在，请先运行匹配"},
                    404,
                )
                return
            store.set_decision(self.server.scope, role, item_id, decision)
        self._send_json(
            {"ok": True, "id": item_id, "role": role, "decision": decision, "profile_scope": self.server.scope}
        )

    # ---------- 响应 ----------
    def _send_json(self, payload: Any, status: int = 200) -> None:
        self._send_bytes(
            _json_bytes(payload),
            "application/json; charset=utf-8",
            status=status,
            cache_control="no-store",
        )

    def _send_bytes(
        self,
        body: bytes,
        content_type: str,
        *,
        status: int = 200,
        cache_control: str = "",
    ) -> None:
        self._responded = True
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        if cache_control:
            self.send_header("Cache-Control", cache_control)
        self.end_headers()
        if self.command != "HEAD" and body:
            try:
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError):
                # 浏览器取消图片请求时连接已断开，无需再响应。
                pass

    def _handle_unexpected(self, error: Exception) -> None:
        traceback.print_exc()
        if getattr(self, "_responded", False):
            return
        try:
            self._send_json(
                {"ok": False, "error": "internal_error", "message": str(error) or error.__class__.__name__},
                500,
            )
        except Exception:  # pragma: no cover - 连接已断开时放弃响应
            pass


def run_server(config: dict, *, host: str, port: int, open_browser: bool = False) -> None:
    """启动本地 Web 面板，阻塞直到进程被中断。"""
    host = host or config.get("server", {}).get("host", "127.0.0.1")
    if port is None:
        port = int(config.get("server", {}).get("port", 7710))
    server = PanelServer((host, int(port)), config)
    actual_port = server.server_address[1]
    display_host = "127.0.0.1" if host in ("0.0.0.0", "::", "") else host
    if ":" in display_host and not display_host.startswith("["):
        display_host = f"[{display_host}]"
    url = f"http://{display_host}:{actual_port}/"
    print("浙江家教网工具 · 本地数据面板")
    print(f"  访问地址：{url}")
    print(f"  数据文件：{server.database}")
    print("  按 Ctrl-C 停止服务")
    sys.stdout.flush()
    if open_browser:
        timer = threading.Timer(0.6, open_url, args=(url,))
        timer.daemon = True
        timer.start()
    try:
        server.serve_forever(poll_interval=0.3)
    except KeyboardInterrupt:
        print("\n服务已停止")
    finally:
        server.server_close()
