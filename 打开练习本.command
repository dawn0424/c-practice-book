#!/bin/bash
# ============================================
#  双击本文件即可打开「C 练习本」
# ============================================

cd "$(dirname "$0")" || exit 1

# ---- 找一个可用的 python3 ----
PY=""
for c in /usr/bin/python3 /opt/homebrew/bin/python3 /usr/local/bin/python3 python3; do
    if command -v "$c" >/dev/null 2>&1; then
        PY="$c"
        break
    fi
done

if [ -z "$PY" ]; then
    clear
    echo "这台电脑上没找到 python3，练习本打不开。"
    echo
    echo "解决办法："
    echo "  1. 打开 https://www.python.org/downloads/ 下载安装"
    echo "     或者用 Homebrew：brew install python3"
    echo "  2. 装完重新双击本文件"
    echo
    echo "检查方法：打开「终端」输入 python3 --version，能看到版本号就对了。"
    echo
    read -p "按回车键关闭窗口..." _
    exit 1
fi

# ---- 检查 C 编译器（没有也能打开，只是编不了） ----
CC=""
for c in clang gcc cc; do
    if command -v "$c" >/dev/null 2>&1; then
        CC="$c"
        break
    fi
done

clear
echo "=========================================="
echo "           正在打开 C 练习本"
echo "=========================================="
echo
if [ -z "$CC" ]; then
    echo "⚠️  没找到 C 编译器，练习本能打开但编译不了。"
    echo
    echo "装一下就行（约几百 MB，装完重开本窗口）："
    echo "    xcode-select --install"
    echo
fi
echo "浏览器会自动弹出来。"
echo
echo "注意：这个黑色窗口不要关，关了练习本就停了。"
echo "想结束时，点网页右上角的「退出」，或者直接关掉这个窗口。"
echo
echo "------------------------------------------"
echo

"$PY" app.py

echo
echo "------------------------------------------"
echo "练习本已经关闭。"
sleep 1