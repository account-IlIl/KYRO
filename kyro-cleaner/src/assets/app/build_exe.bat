@echo off
rem Builds a standalone KYRO Cleaner.exe (no Python needed to run it)
python -m pip install --quiet pillow customtkinter pystray pyinstaller
python -m PyInstaller --noconsole --onefile --uac-admin --add-data "bg.jpg;." --add-data "kyro.ico;." --add-data "logo.png;." --add-data "EULA.txt;." --collect-data customtkinter --collect-submodules pystray --hidden-import kyro_ui --hidden-import kyro_cleaner --hidden-import kyro_settings --exclude-module numpy --exclude-module yaml --exclude-module setuptools --exclude-module pip --icon kyro.ico --name "KYRO Cleaner" kyro.py
echo.
echo Done! Your exe is dist\KYRO Cleaner.exe
pause
