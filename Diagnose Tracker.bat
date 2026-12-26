@echo off
setlocal
cd /d "%~dp0"
echo Connect ONE ZX910 tracker. Close other serial tools.
echo This captures tracker output, checks the Python REPL and records a reboot.
echo Keep the tracker connected until it says Diagnosis finished.
python -B tracker-device\diagnose.py %*
pause
