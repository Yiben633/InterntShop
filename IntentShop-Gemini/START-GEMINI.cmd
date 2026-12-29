@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  py -3.12 -m venv .venv
  if errorlevel 1 goto pythonerror
)
if not exist ".venv\intentshop-v3.ready" (
  ".venv\Scripts\python.exe" -m pip install -r requirements.txt
  if errorlevel 1 goto installerror
  echo ok>".venv\intentshop-v3.ready"
)
".venv\Scripts\python.exe" run_live.py
goto done
:pythonerror
echo Chưa tìm thấy Python 3.12 và trình khởi chạy py. Xem README.md.
goto done
:installerror
echo Chưa cài được thư viện. Xem kết nối mạng và hướng dẫn README.md.
:done
pause
endlocal
