@echo off
setlocal
cd /d "%~dp0"
echo Connect ONE previously installed ZX910. Close other serial tools.
echo Keep USB connected until the update finishes. Device settings WILL be replaced.
python -B tracker-device\update_tracker.py --config
set "result=%errorlevel%"
if not "%result%"=="0" echo Update not confirmed. Read the message above before disconnecting.
pause
exit /b %result%