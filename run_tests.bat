@echo off
chcp 65001 >nul
echo ========================================
echo   feishu-bridge 测试运行脚本
echo ========================================
echo.

cd /d "%~dp0"

echo [1/3] 安装依赖...
pip install pytest httpx pyyaml flask pydantic mcp
if %errorlevel% neq 0 (
    echo 安装依赖失败，请检查 Python 和 pip 是否安装
    pause
    exit /b 1
)
echo 依赖安装完成
echo.

echo [2/3] 运行单元测试...
python -m pytest tests/ -v --tb=short
if %errorlevel% neq 0 (
    echo.
    echo ⚠ 部分测试失败，请查看上面的详细信息
) else (
    echo.
    echo ✅ 所有测试通过！
)
echo.

echo [3/3] 检查项目结构...
echo.
echo 项目文件：
dir /b /s src\
echo.
echo 配置文件模板：
dir /b config.yaml.example
echo.
echo ========================================
echo   测试完成
echo ========================================
echo.
echo 后续步骤:
echo 1. 在飞书开放平台创建应用（见 README.md）
echo 2. 复制 config.yaml.example 为 config.yaml
echo 3. 填入 App ID 和 App Secret
echo 4. 运行: python -m src.main --mode all
echo.
pause
