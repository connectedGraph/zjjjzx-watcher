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
