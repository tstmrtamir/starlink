@echo off
setlocal
cd /d "%~dp0"
echo Connect one installed ZX910. Keep USB connected until verification finishes.
echo 1. Disable Wi-Fi scanning
echo 2. Enable Wi-Fi scanning
echo 3. Cancel
choice /c 123 /n /m "Select 1, 2 or 3: "
if errorlevel 3 exit /b 0
if errorlevel 2 (set "mode=on") else (set "mode=off")
python -B tracker-device\update_tracker.py --wifi %mode%
set "result=%errorlevel%"
if not "%result%"=="0" echo Change not confirmed. Check the message above.
pause
exit /b %result%
