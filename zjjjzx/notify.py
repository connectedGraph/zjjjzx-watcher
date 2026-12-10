"""桌面通知。"""

from __future__ import annotations

import shutil
import subprocess
from typing import Any


def notify(title: str, message: str, *, url: str = "", timeout: int = 8) -> bool:
    """发送桌面通知；无 notify-send 时返回 False。"""
    binary = shutil.which("notify-send")
    if not binary:
        return False
    command = [binary, "--app-name=浙江家教网工具", f"--expire-time={timeout * 1000}", "--urgency=normal"]
    if url:
        command.extend(["--hint=string:x-canonical-uri:" + url])
    command.extend([title, message])
    try:
        subprocess.run(command, check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5)
        return True
    except (OSError, subprocess.TimeoutExpired):
        return False


def notify_matches(items: list[dict[str, Any]], *, min_score: float = 60, limit: int = 3) -> int:
    count = 0
    for item in items:
        if item.get("score", 0) < min_score:
            continue
        title = f"新匹配 {item.get('score', 0):.0f} 分 · {item.get('item_id', '')}"
        message = (item.get("reason") or "")[:120] or "查看 zjjjzx match"
        notify(title, message)
        count += 1
        if count >= limit:
            break
    return count
