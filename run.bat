@echo off
rem Launch Translation Studio Launcher (choose Manga Studio or Novel Studio).
setlocal
cd /d "%~dp0"
set HF_ENDPOINT=https://hf-mirror.com
start "" ".venv\Scripts\pythonw.exe" scripts\run_launcher.py %*
endlocal
