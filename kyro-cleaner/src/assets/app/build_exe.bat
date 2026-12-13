@echo off
rem Builds a standalone KYRO Cleaner.exe (no Python needed to run it).
rem Pillow is only used here, by make_assets.py, to bake the PNGs.
cd /d "%~dp0"
python -m pip install --quiet customtkinter pyinstaller pillow
python make_assets.py || exit /b 1
python -m PyInstaller --clean --noconfirm kyro.spec
echo.
echo Done! Your exe is dist\KYRO Cleaner.exe
pause
