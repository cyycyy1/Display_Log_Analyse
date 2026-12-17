@echo off
setlocal EnableExtensions

set "ROOT=%~dp0"
set "PRODUCT=Display_Log_Analyzer_V2.4_Windows_x64"

cd /d "%ROOT%"

rem ------------------------------------------------------------
rem 1) 检查 Python 环境
rem ------------------------------------------------------------
python --version >nul 2>&1
if errorlevel 1 (
    echo ERROR: Python was not found in PATH.
    exit /b 1
)

rem ------------------------------------------------------------
rem 2) 在运行 PyInstaller 的同一环境中检查依赖，避免漏打包动态导入模块。
rem ------------------------------------------------------------
echo Checking build dependencies...
python -c "import PyInstaller, PyQt5" >nul 2>&1
if errorlevel 1 (
    echo Required dependencies are missing. Installing requirements...
    python -m pip install -r "%ROOT%requirements.txt" pyinstaller
    if errorlevel 1 (
        echo ERROR: Failed to install requirements.
        exit /b 1
    )
)

rem 安装后再次确认依赖齐全。
python -c "import PyInstaller, PyQt5; from utils.seven_zip import executable; print('7-Zip', executable())"
if errorlevel 1 (
    echo ERROR: Required runtime dependency check failed.
    echo Check Python dependencies and the full 7-Zip installation.
    exit /b 1
)

rem ------------------------------------------------------------
rem 3) 清理上次构建输出
rem ------------------------------------------------------------
if exist "%ROOT%build" rmdir /s /q "%ROOT%build"
if exist "%ROOT%dist\Display_Log_Analyzer" rmdir /s /q "%ROOT%dist\Display_Log_Analyzer"
if exist "%ROOT%release\%PRODUCT%" rmdir /s /q "%ROOT%release\%PRODUCT%"

rem ------------------------------------------------------------
rem 4) 构建程序
rem ------------------------------------------------------------
echo Building %PRODUCT%...
python -m PyInstaller --noconfirm --clean "%ROOT%Display_Log_Analyzer.spec"
if errorlevel 1 (
    echo ERROR: PyInstaller build failed.
    exit /b 1
)

rem ------------------------------------------------------------
rem 5) 整理发布目录
rem ------------------------------------------------------------
mkdir "%ROOT%release\%PRODUCT%" 2>nul
xcopy "%ROOT%dist\Display_Log_Analyzer\*" "%ROOT%release\%PRODUCT%\" /e /i /q /y >nul
if errorlevel 1 (
    echo ERROR: Failed to copy build output into release directory.
    exit /b 1
)

copy /y "%ROOT%docs\RELEASE_README.md" "%ROOT%release\%PRODUCT%\README.md" >nul
mkdir "%ROOT%release\%PRODUCT%\output" 2>nul
mkdir "%ROOT%release\%PRODUCT%\logs" 2>nul

if not exist "%ROOT%release\%PRODUCT%\Display_Log_Analyzer.exe" (
    echo ERROR: Release executable was not produced.
    exit /b 1
)

echo.
echo Release ready: %ROOT%release\%PRODUCT%
exit /b 0
