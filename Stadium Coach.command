#!/bin/sh
# Double-click on a Mac to talk to the Stadium coach.
cd "$(dirname "$0")" || exit 1
PYTHONPATH=src exec .venv/bin/python -m team_game_coach.cli live
