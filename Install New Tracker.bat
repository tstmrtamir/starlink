@echo off
setlocal
cd /d "%~dp0"
echo Connect one fresh ZX910 running QuecPython. Keep USB connected until the installer finishes.
python -B tracker-device\install_new.py
if errorlevel 1 echo Installation stopped. Check the message above before trying again.
pause
