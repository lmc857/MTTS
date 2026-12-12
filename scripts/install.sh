#!/usr/bin/env bash
# MTTS 一键安装（macOS / Linux）
#
#   ./install.sh                 安装到默认目录并下载模型
#   ./install.sh --mirror auto   国内网络：用 hf-mirror 下载模型
#   ./install.sh --no-models     先不下载模型（之后 mtts models 下载）
#   ./install.sh --no-deps       只更新程序，不重装依赖（升级用）
#   ./install.sh --autostart     额外设置登录自启
#   ./install.sh --home DIR      自定义数据目录
set -euo pipefail

SOURCE_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
APP_NAME="MTTS"
MIRROR=""
SKIP_MODELS=0
SKIP_DEPS=0
AUTOSTART=0
HOME_DIR="${MTTS_HOME:-}"

while [ $# -gt 0 ]; do
  case "$1" in
    --mirror)      MIRROR="${2:-auto}"; shift 2 ;;
    --mirror=*)    MIRROR="${1#*=}"; shift ;;
    --no-models)   SKIP_MODELS=1; shift ;;
    --no-deps)     SKIP_DEPS=1; shift ;;
    --autostart)   AUTOSTART=1; shift ;;
    --home)        HOME_DIR="$2"; shift 2 ;;
    --home=*)      HOME_DIR="${1#*=}"; shift ;;
    -h|--help)     sed -n '3,9p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) echo "未知参数：$1（-h 看用法）"; exit 2 ;;
  esac
done

step() { printf '\n\033[1;36m==> %s\033[0m\n' "$*"; }
warn() { printf '\033[1;33m[注意] %s\033[0m\n' "$*"; }

case "$(uname -s)" in
  Darwin) OS=mac ;;
  Linux)  OS=linux ;;
  *)      echo "此脚本支持 macOS / Linux；Windows 请双击 install.bat"; exit 1 ;;
esac

if [ -z "$HOME_DIR" ]; then
  if [ "$OS" = mac ]; then
    HOME_DIR="$HOME/Library/Application Support/$APP_NAME"
  else
    HOME_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/$APP_NAME"
  fi
fi
export MTTS_HOME="$HOME_DIR"
mkdir -p "$HOME_DIR"/{logs,bin,cache}

echo "MTTS 安装程序"
echo "  系统      $(uname -s) $(uname -m)"
echo "  安装目录  $HOME_DIR"

# ---------------------------------------------------------------- uv
export UV_CACHE_DIR="${UV_CACHE_DIR:-$HOME_DIR/cache/uv}"
export UV_PYTHON_INSTALL_DIR="$HOME_DIR/python"
export UV_HTTP_TIMEOUT="${UV_HTTP_TIMEOUT:-600}"

step "检查 uv（Python 包管理器）"
if ! command -v uv >/dev/null 2>&1; then
  if [ -x "$HOME/.local/bin/uv" ]; then
    export PATH="$HOME/.local/bin:$PATH"
  elif command -v brew >/dev/null 2>&1; then
    brew install uv || true
  fi
fi
if ! command -v uv >/dev/null 2>&1; then
  echo "  正在下载 uv …"
  curl -LsSf https://astral.sh/uv/install.sh | sh || {
    echo "  uv 安装失败。可手动安装：https://docs.astral.sh/uv/getting-started/installation/"
    exit 1
  }
  export PATH="$HOME/.local/bin:$PATH"
fi
echo "  uv $(uv --version | awk '{print $2}')"

# ---------------------------------------------------------------- python
step "准备 Python 3.12"
uv python install 3.12 >/dev/null
VENV="$HOME_DIR/venv"
if [ ! -x "$VENV/bin/python" ]; then
  uv venv --python 3.12 "$VENV"
fi
PY="$VENV/bin/python"
echo "  $("$PY" -V)"

# ---------------------------------------------------------------- 程序
step "安装 MTTS 程序到 $HOME_DIR/app"
APP_DIR="$HOME_DIR/app"
rm -rf "$APP_DIR"
mkdir -p "$APP_DIR"
cp -R "$SOURCE_DIR/mtts" "$APP_DIR/"
for f in pyproject.toml README.md; do
  [ -f "$SOURCE_DIR/$f" ] && cp "$SOURCE_DIR/$f" "$APP_DIR/"
done
rm -rf "$APP_DIR/mtts/__pycache__"

if [ "$SKIP_DEPS" -eq 0 ]; then
  step "安装依赖（torch / kokoro / fastapi …，首次约 1-2 GB）"
  uv pip install --python "$PY" "$APP_DIR" 2>&1 | tail -3
else
  uv pip install --python "$PY" -e "$APP_DIR" --no-deps 2>&1 | tail -2
fi

step "安装 spaCy 英文模型（英文发音必需）"
"$PY" -c "import importlib.util,sys; sys.exit(0 if importlib.util.find_spec('en_core_web_sm') else 1)" \
  || uv pip install --python "$PY" \
     "https://github.com/explosion/spacy-models/releases/download/en_core_web_sm-3.8.0/en_core_web_sm-3.8.0-py3-none-any.whl" \
  || warn "spaCy 模型安装失败，英文合成可能不可用（可用 python -m spacy download en_core_web_sm 手动补装）"

# ---------------------------------------------------------------- 模型
if [ "$SKIP_MODELS" -eq 0 ]; then
  step "下载语音模型（约 700 MB，首次较慢）"
  if [ -n "$MIRROR" ]; then
    "$PY" -m mtts models --mirror "$MIRROR"
  else
    "$PY" -m mtts models
  fi
else
  warn "已跳过模型下载，稍后执行：$VENV/bin/mtts models"
fi

# ---------------------------------------------------------------- 快捷命令
step "生成快捷命令"
cat > "$HOME_DIR/bin/mtts" <<EOF
#!/usr/bin/env bash
exec "$PY" -m mtts "\$@"
EOF
chmod +x "$HOME_DIR/bin/mtts"
ln -sf "$HOME_DIR/bin/mtts" "$VENV/bin/mtts-shim" 2>/dev/null || true

if [ "$OS" = mac ]; then
  APPS="$HOME/Applications"
  if mkdir -p "$APPS" 2>/dev/null && {
    cat > "$APPS/MTTS 启动.command" <<EOF
#!/usr/bin/env bash
"$PY" -m mtts start
open http://127.0.0.1:${MTTS_PORT:-8399}
EOF
    cat > "$APPS/MTTS 停止.command" <<EOF
#!/usr/bin/env bash
"$PY" -m mtts stop
EOF
    chmod +x "$APPS"/MTTS*.command
  } 2>/dev/null; then
    echo "  已创建：~/Applications/MTTS 启动.command"
  else
    warn "未能创建 ~/Applications 启动器（权限不足），可手动执行 $HOME_DIR/bin/mtts start"
  fi
else
  mkdir -p "$HOME/.local/share/applications" 2>/dev/null || true
  cat > "$HOME/.local/share/applications/mtts.desktop" <<EOF 2>/dev/null || warn "未能创建桌面启动器"
[Desktop Entry]
Type=Application
Name=MTTS 语音服务
Comment=本地中英文 TTS 服务
Exec=$PY -m mtts start
Terminal=false
EOF
  echo "  已创建：~/.local/share/applications/mtts.desktop"
fi

if [ "$AUTOSTART" -eq 1 ]; then
  step "设置登录自启"
  "$PY" -m mtts autostart install
fi

# ---------------------------------------------------------------- 自检
step "环境自检"
"$PY" -m mtts doctor || true

cat <<EOF

$(printf '\033[1;32m安装完成\033[0m')

  启动服务     $HOME_DIR/bin/mtts start
  停止服务     $HOME_DIR/bin/mtts stop
  命令行合成   $HOME_DIR/bin/mtts say "你好，世界"
  查看状态     $HOME_DIR/bin/mtts status
  浏览器界面   http://127.0.0.1:${MTTS_PORT:-8399}

  把 $HOME_DIR/bin 加入 PATH 后，可以直接用 mtts 命令：
    echo 'export PATH="$HOME_DIR/bin:\$PATH"' >> ~/.zshrc

EOF
