#!/bin/bash
# macOS 双击安装：Finder 里双击本文件即可
cd "$(dirname "$0")" || exit 1
./scripts/install.sh "$@"
echo
read -n 1 -s -r -p "按任意键关闭窗口…"
echo
