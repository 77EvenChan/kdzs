@echo off
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0force_update.ps1" %1
pause
