"""图片缓存、终端渲染与本地打开。"""

from __future__ import annotations

import hashlib
import mimetypes
import os
import shutil
import subprocess
import sys
import urllib.parse
from pathlib import Path
from typing import Any

from .fetcher import Fetcher
from .store import Store

RESET = "\x1b[0m"
UPPER = "▀"


def cache_image(store: Store, url: str, directory: str | Path, fetcher: Fetcher | None = None) -> dict[str, Any]:
    """下载并缓存远程图片，命中缓存时直接返回。"""
    cached = store.image_cache_get(url)
    if cached and Path(cached["path"]).is_file():
        return cached
    target_dir = Path(directory)
    target_dir.mkdir(parents=True, exist_ok=True)
    suffix = Path(urllib.parse.urlparse(url).path).suffix or ".img"
    digest = hashlib.sha1(url.encode("utf-8")).hexdigest()[:20]
    path = target_dir / f"{digest}{suffix}"
    if path.is_file():
        content_type = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        size = path.stat().st_size
    else:
        client = fetcher or Fetcher(delay=0.0)
        body, content_type = client.bytes(url)
        path.write_bytes(body)
        content_type = content_type or mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        size = len(body)
    # 无论文件是否已存在都回写缓存表，避免迁移目录后记录仍指向旧绝对路径
    store.image_cache_put(url, str(path), content_type, size)
    cached = store.image_cache_get(url)
    if cached:
        return cached
    return {"url": url, "path": str(path), "content_type": content_type, "size": size}


def render_terminal(path: str | Path, width: int = 48, color: bool = True) -> str:
    """以 Unicode 半块字符渲染图片，兼容大多数终端。"""
    try:
        from PIL import Image
    except ImportError as error:  # pragma: no cover
        raise RuntimeError("终端看图需要 Pillow，请执行 pip install pillow") from error
    image = Image.open(path).convert("RGB")
    source_width, source_height = image.size
    width = max(8, min(width, 160))
    rows = max(1, round(source_height / source_width * width / 2))
    image = image.resize((width, rows * 2), Image.LANCZOS)
    pixels = image.load()
    lines: list[str] = []
    for row in range(rows):
        chunks: list[str] = []
        for column in range(width):
            upper = pixels[column, row * 2]
            lower = pixels[column, row * 2 + 1]
            if color:
                chunks.append(
                    f"\x1b[38;2;{upper[0]};{upper[1]};{upper[2]}m"
                    f"\x1b[48;2;{lower[0]};{lower[1]};{lower[2]}m{UPPER}"
                )
            else:
                gray = sum(upper) / 3
                chunks.append(UPPER if gray > 128 else " ")
        lines.append("".join(chunks) + RESET)
    return "\n".join(lines)


def print_terminal(path: str | Path, width: int = 48, color: bool | None = None) -> None:
    if color is None:
        color = sys.stdout.isatty() and os.environ.get("TERM", "") not in ("dumb", "")
    print(render_terminal(path, width=width, color=bool(color)))


def open_path(path: str | Path) -> bool:
    """用系统默认程序打开本地文件或目录。"""
    target = str(Path(path).expanduser().resolve())
    return _open(target)


def open_url(url: str) -> bool:
    if not url:
        return False
    return _open(url)


def _open(target: str) -> bool:
    opener = shutil.which("xdg-open") or shutil.which("open")
    if not opener:
        return False
    try:
        subprocess.Popen(
            [opener, target],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        return True
    except OSError:
        return False


def gallery_html(items: list[dict[str, Any]], title: str = "浙江家教网工具 · 教师照片") -> str:
    """生成教师照片画廊页面。items 需含 name、school、photo（本地路径）。"""
    cards = []
    for item in items:
        photo = Path(item["photo"]).as_uri() if item.get("photo") else ""
        cards.append(
            f"""
      <figure class="card">
        <img src="{photo}" alt="{item.get('name', '')}">
        <figcaption>
          <strong>{item.get('name', '')}</strong>
          <span>{item.get('education', '')} · {item.get('school', '')}</span>
          <small>{item.get('subjects', '')}</small>
        </figcaption>
      </figure>"""
        )
    return f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title}</title>
<style>
  :root {{ color-scheme: light dark; }}
  body {{ margin: 0; padding: 24px; font: 15px/1.5 system-ui, "PingFang SC", "Microsoft YaHei", sans-serif;
         background: #f4f7fb; color: #17202a; }}
  h1 {{ font-size: 20px; margin: 0 0 18px; }}
  .grid {{ display: grid; grid-template-columns: repeat(auto-fill, minmax(180px, 1fr)); gap: 16px; }}
  .card {{ margin: 0; background: #fff; border: 1px solid #e1e6ed; border-radius: 10px; overflow: hidden; }}
  .card img {{ width: 100%; aspect-ratio: 1; object-fit: cover; display: block; background: #eef2f6; }}
  figcaption {{ padding: 10px 12px; display: grid; gap: 2px; }}
  figcaption strong {{ font-size: 15px; }}
  figcaption span {{ color: #68717d; font-size: 13px; }}
  figcaption small {{ color: #8a96a3; font-size: 12px; }}
  @media (prefers-color-scheme: dark) {{
    body {{ background: #10151b; color: #e6edf5; }}
    .card {{ background: #18212b; border-color: #263241; }}
  }}
</style>
</head>
<body>
  <h1>{title}（{len(items)} 位）</h1>
  <div class="grid">{''.join(cards)}
  </div>
</body>
</html>"""
