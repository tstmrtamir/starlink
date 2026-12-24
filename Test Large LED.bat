@echo off
setlocal
cd /d "%~dp0"
echo Connect one ZX910 with the Python tracker installed. Close other serial tools.
echo Tracking will pause during the test. Have your camera ready.
pause
python -B tracker-device\bench_rgb.py
set "result=%errorlevel%"
pause
exit /b %result%
