@echo off
title TDA Watchdog Experiment
echo ============================================================
echo  TDA WATCHDOG — three-way topological experiment
echo  Pass --quick for a fast test run
echo ============================================================
cd /d "%~dp0"
.venv\Scripts\python.exe main.py %*
pause
