@echo off
chcp 65001 >nul
title C 练习本
cd /d "%~dp0"

echo ==========================================
echo            正在打开 C 练习本
echo ==========================================
echo.

rem ---- 找 python ----
set "PY="
where py >nul 2>nul && set "PY=py"
if not defined PY (
    where python >nul 2>nul && set "PY=python"
)
if not defined PY (
    where python3 >nul 2>nul && set "PY=python3"
)

if not defined PY (
    echo 没找到 Python，练习本打不开。
    echo.
    echo 解决办法：
    echo   1. 打开 https://www.python.org/downloads/
    echo   2. 下载 Windows 安装包，安装时一定要勾选 "Add Python to PATH"
    echo   3. 装完后重新双击本文件
    echo.
    pause
    exit /b 1
)

rem ---- 检查编译器 ----
set "CC="
where gcc >nul 2>nul && set "CC=gcc"
if not defined CC (
    where clang >nul 2>nul && set "CC=clang"
)
if not defined CC (
    echo 注意：没找到 C 编译器（gcc），程序能打开但编译不了。
    echo.
    echo 建议装 MinGW-w64，最简单的办法是：
    echo   1. 打开 https://www.msys2.org/ 下载安装
    echo   2. 装完在 MSYS2 窗口里执行：pacman -S mingw-w64-ucrt-x86_64-gcc
    echo   3. 把 C:\msys64\ucrt64\bin 加进系统环境变量 PATH
    echo   4. 重新双击本文件
    echo.
    echo 也可以直接下载 w64devkit 压缩包解压，把它里面的 bin 目录加进 PATH。
    echo.
    pause
)

echo 浏览器会自动弹出来。
echo.
echo 注意：这个窗口不要关，关了练习本就停了。
echo 想结束时，点网页右上角的「退出」，或者直接关掉这个窗口。
echo.
echo ------------------------------------------
echo.

%PY% app.py

echo.
echo ------------------------------------------
echo 练习本已经关闭。
pause