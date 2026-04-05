@echo off
title TDA Watchdog Service
echo ============================================================
echo  TDA WATCHDOG — starting dashboard service on port 8420
echo ============================================================
cd /d "%~dp0"
.venv\Scripts\python.exe main.py --dashboard-only
pause
