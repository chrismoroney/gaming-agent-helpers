@echo off
rem Double-click on Windows to talk to the Stadium coach.
cd /d "%~dp0"
set PYTHONPATH=src
.venv\Scripts\python -m team_game_coach.cli live
pause
