@echo off
title KYRO
python -m pip install --quiet pillow customtkinter
if errorlevel 1 (
  echo.
  echo Python was not found or pip failed. Install Python 3 from https://python.org
  echo and tick "Add Python to PATH" during setup.
  pause
  exit /b 1
)
python kyro.py
