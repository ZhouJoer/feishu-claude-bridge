@echo off
chcp 65001 >nul
title feishu-bridge MCP Server

cd /d "%~dp0"

echo ========================================
echo   feishu-bridge 启动脚本
echo ========================================
echo.

REM 检查必要的环境变量
if "%FEISHU_APP_ID%"=="" (
    if not exist config.yaml (
        echo ⚠ 未检测到配置！
        echo.
        echo 请通过以下任一方式配置:
        echo.
        echo 方式1: 设置环境变量
        echo   set FEISHU_APP_ID=cli_xxxxxxxxx
        echo   set FEISHU_APP_SECRET=yyyyyyyyyy
        echo   set FEISHU_BRIDGE_MODE=all
        echo.
        echo 方式2: 创建 config.yaml（参考 config.yaml.example）
        echo   copy config.yaml.example config.yaml
        echo   然后编辑 config.yaml 填入凭证
        echo.
        pause
        exit /b 1
    )
)

REM 创建数据目录
if not exist data\downloads mkdir data\downloads
if not exist data\uploads mkdir data\uploads

echo 启动模式: %FEISHU_BRIDGE_MODE%
echo.
echo 按 Ctrl+C 停止服务器
echo ========================================
echo.

python -m src.main
if %errorlevel% neq 0 (
    echo.
    echo ⚠ 启动失败，请检查配置
    pause
)
