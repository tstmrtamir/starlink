@echo off
setlocal
cd /d "%~dp0"
echo Monitoring the ZX910 app port. Press Ctrl+C to stop.
echo Output is logged to tracker-device\device-monitor.log
python -B tracker-device\monitor_device.py
pause
exit /b %errorlevel%
