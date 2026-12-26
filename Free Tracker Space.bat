@echo off
setlocal
cd /d "%~dp0"
echo Connect ONE ZX910 tracker. Close other serial tools.
echo Lists stale backup files on the tracker and asks before deleting them.
python -B tracker-device\free_space.py
pause
