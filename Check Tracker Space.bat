@echo off
setlocal
cd /d "%~dp0"
echo Connect ONE ZX910 tracker. Close other serial tools.
echo The tracker restarts when the check finishes; tracking resumes automatically.
python -B tracker-device\check_space.py
pause
