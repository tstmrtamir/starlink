@echo off
setlocal
cd /d "%~dp0"
echo Connect one ZX910 with the Python tracker installed. Close other serial tools.
echo This reads the shared I2C bus to identify the motion sensor. Tracking will pause.
echo Have the device handy - after the scan you may tilt/shake it and re-run to confirm.
pause
python -B tracker-device\bench_motion.py
set "result=%errorlevel%"
pause
exit /b %result%