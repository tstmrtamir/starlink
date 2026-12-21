@echo off
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0TrackerConfig.ps1"
if errorlevel 1 pause
