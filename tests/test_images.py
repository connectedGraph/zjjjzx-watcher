from __future__ import annotations

from pathlib import Path

from PIL import Image

from zjjjzx.images import render_terminal


def test_render_terminal(tmp_path: Path):
    path = tmp_path / "pixel.png"
    Image.new("RGB", (40, 60), (120, 30, 200)).save(path)
    output = render_terminal(path, width=12, color=True)
    lines = output.splitlines()
    assert len(lines) >= 1
    assert "\x1b[38;2;" in output
    assert "▀" in output


def test_render_terminal_monochrome(tmp_path: Path):
    path = tmp_path / "pixel.png"
    Image.new("RGB", (8, 8), (255, 255, 255)).save(path)
    output = render_terminal(path, width=8, color=False)
    assert "▀" in output
    assert "\x1b[38;2;" not in output


def test_cache_image_repairs_stale_path(tmp_path):
    import hashlib

    from zjjjzx.images import cache_image
    from zjjjzx.store import Store

    url = "https://www.zjjjzx.com/uploads/teacher_photos/teacher_1_x.jpg"
    directory = tmp_path / "images"
    directory.mkdir()
    digest = hashlib.sha1(url.encode("utf-8")).hexdigest()[:20]
    target = directory / f"{digest}.jpg"
    target.write_bytes(b"fake-jpeg")
    store = Store(tmp_path / "test.db")
    store.image_cache_put(url, "/old/project/data/images/moved.jpg", "image/jpeg", 1)

    class FailFetcher:
        def bytes(self, _url):
            raise AssertionError("本地文件存在时不应联网")

    cached = cache_image(store, url, directory, fetcher=FailFetcher())
    assert cached["path"] == str(target)
    assert store.image_cache_get(url)["path"] == str(target)
