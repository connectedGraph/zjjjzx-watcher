#!/usr/bin/env bash
# 浙江家教网工具安装脚本（幂等）
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
VENV_LINK="$ROOT/.venv"
VENV_DIR="${ZJJJZX_VENV:-/data/venvs/zjjjzx-tool}"

python3 -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)' || {
  echo "需要 Python 3.10 或更高版本" >&2
  exit 1
}

if [[ ! -d "$VENV_DIR" ]]; then
  mkdir -p "$(dirname "$VENV_DIR")"
  python3 -m venv "$VENV_DIR"
  echo "已创建虚拟环境：$VENV_DIR"
fi

if [[ -e "$VENV_LINK" && ! -L "$VENV_LINK" ]]; then
  echo "$VENV_LINK 已存在且不是符号链接，请手动处理" >&2
  exit 1
fi
[[ -L "$VENV_LINK" ]] || ln -s "$VENV_DIR" "$VENV_LINK"

"$VENV_DIR/bin/pip" install --upgrade pip >/dev/null
"$VENV_DIR/bin/pip" install -e "$ROOT" "$@"

cat <<EOF

安装完成。

  激活：source "$VENV_LINK/bin/activate"
  或直接调用：$VENV_LINK/bin/zjjjzx --help

下一步：
  cp config.example.json config.json
  cp .env.example .env          # 填写百度地图 AK 等可选凭据
  $VENV_LINK/bin/zjjjzx fetch
EOF
