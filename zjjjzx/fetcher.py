"""限速 HTTP 抓取。"""

from __future__ import annotations

import gzip
import time
import urllib.error
import urllib.parse
import urllib.request
import zlib
from dataclasses import dataclass

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/131.0.0.0 Safari/537.36"
)


class FetchError(RuntimeError):
    pass


@dataclass
class Fetcher:
    """带重试与最小间隔的抓取器。"""

    timeout: float = 20.0
    retries: int = 2
    delay: float = 0.8
    user_agent: str = USER_AGENT
    _last: float = 0.0

    def _wait(self) -> None:
        if self.delay <= 0:
            return
        elapsed = time.monotonic() - self._last
        if elapsed < self.delay:
            time.sleep(self.delay - elapsed)

    def _open(self, url: str) -> tuple[bytes, str, str]:
        self._wait()
        request = urllib.request.Request(
            url,
            headers={
                "User-Agent": self.user_agent,
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                "Accept-Language": "zh-CN,zh;q=0.9",
                "Accept-Encoding": "gzip, deflate",
                "Referer": "https://www.zjjjzx.com/",
            },
        )
        last_error: Exception | None = None
        for attempt in range(self.retries + 1):
            try:
                with urllib.request.urlopen(request, timeout=self.timeout) as response:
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
            except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError, OSError) as error:
                last_error = error
                if isinstance(error, urllib.error.HTTPError) and error.code in (403, 404):
                    break
                if attempt < self.retries:
                    time.sleep(1.5 * (attempt + 1))
        raise FetchError(f"抓取失败 {url}: {last_error}") from last_error

    def text(self, url: str) -> str:
        body, charset, _ = self._open(url)
        return body.decode(charset, "replace")

    def bytes(self, url: str) -> tuple[bytes, str]:
        body, _, content_type = self._open(url)
        return body, content_type


def build_url(base_url: str, path: str = "", **params: object) -> str:
    """拼接站点地址，忽略空参数。"""
    url = urllib.parse.urljoin(base_url.rstrip("/") + "/", path.lstrip("/"))
    clean = {key: value for key, value in params.items() if value not in (None, "", False)}
    if clean:
        separator = "&" if urllib.parse.urlparse(url).query else "?"
        url = f"{url}{separator}{urllib.parse.urlencode(clean)}"
    return url
