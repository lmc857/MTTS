#!/usr/bin/env bash
# MTTS 卸载（macOS / Linux）
#   ./scripts/uninstall.sh           停止服务、移除自启和快捷方式，保留模型
#   ./scripts/uninstall.sh --purge   连数据目录一起删除（模型约 700MB / 程序 1.5GB）
set -euo pipefail

OS="$(uname -s)"
if [ -n "${MTTS_HOME:-}" ]; then
  HOME_DIR="$MTTS_HOME"
elif [ "$OS" = "Darwin" ]; then
  HOME_DIR="$HOME/Library/Application Support/MTTS"
else
  HOME_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/MTTS"
fi

PURGE=0
[ "${1:-}" = "--purge" ] && PURGE=1

echo "MTTS 卸载"
echo "  目录  $HOME_DIR"

if [ -x "$HOME_DIR/venv/bin/mtts" ]; then
  "$HOME_DIR/venv/bin/mtts" stop || true
  "$HOME_DIR/venv/bin/mtts" autostart uninstall 2>/dev/null || true
fi

rm -f "$HOME"/Applications/MTTS\ 启动.command "$HOME"/Applications/MTTS\ 停止.command 2>/dev/null || true
rm -f "$HOME/.local/share/applications/mtts.desktop" 2>/dev/null || true
echo "  已移除快捷方式与登录自启"

if [ "$PURGE" -eq 1 ]; then
  case "$HOME_DIR" in
    "$HOME"/*) rm -rf "$HOME_DIR"; echo "  已删除 $HOME_DIR" ;;
    *) echo "  拒绝删除非用户目录：$HOME_DIR"; exit 1 ;;
  esac
else
  echo "  程序与模型保留；彻底删除请加 --purge"
fi
