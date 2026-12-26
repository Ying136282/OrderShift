@echo off
rem OrderShift 免安装轨：源码兜底双击即用（不依赖 Tauri 安装包；数据零集成·只开静态界面）
rem origin: winner234 治理方法池产品线 · GD-2026-12-27-02 步4 · 双轨之一（另一轨=Tauri 安装包）
setlocal
set ROOT=%~dp0
where python >nul 2>nul
if errorlevel 1 (
  echo [OrderShift] 未找到 Python，请先安装 Python 3.10+ 或改用桌面安装包。
  pause
  exit /b 1
)
echo [OrderShift] 启动本地预览 http://127.0.0.1:8787 （Ctrl+C 停止）
start "" http://127.0.0.1:8787/cockpit_four_grid.html
python -m http.server 8787 --directory "%ROOT%src\ui"
endlocal
