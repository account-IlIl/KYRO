@echo off
rem Builds the portable exe and the Inno Setup installer.
rem Portable: dist\KYRO Cleaner.exe (run it anywhere, nothing to install)
rem Installer: dist\installer\KYRO-Setup.exe (+ KYRO-Cleaner.exe and SHA256SUMS.txt)
cd /d "%~dp0"
python -m pip install --quiet customtkinter pyinstaller pillow
python make_assets.py || exit /b 1
python -m PyInstaller --clean --noconfirm kyro.spec || exit /b 1

set "ISCC=%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe"
if not exist "%ISCC%" set "ISCC=C:\Program Files (x86)\Inno Setup 6\ISCC.exe"
if not exist "%ISCC%" set "ISCC=C:\Program Files\Inno Setup 6\ISCC.exe"
if not exist "%ISCC%" (
  echo.
  echo Inno Setup 6 was not found. Install it with:
  echo   winget install --id JRSoftware.InnoSetup -e
  echo The portable exe was still built: dist\KYRO Cleaner.exe
  pause
  exit /b 1
)
"%ISCC%" kyro.iss || exit /b 1
copy /y "dist\KYRO Cleaner.exe" "dist\installer\KYRO-Cleaner.exe" >nul
powershell -NoProfile -Command "Get-FileHash 'dist\installer\KYRO-Setup.exe','dist\installer\KYRO-Cleaner.exe' -Algorithm SHA256 | ForEach-Object { '{0}  {1}' -f $_.Hash.ToLower(), (Split-Path $_.Path -Leaf) } | Set-Content -Encoding ascii 'dist\installer\SHA256SUMS.txt'"
echo.
echo Portable exe: dist\KYRO Cleaner.exe  (upload copy: dist\installer\KYRO-Cleaner.exe)
echo Installer:    dist\installer\KYRO-Setup.exe
echo Checksums:    dist\installer\SHA256SUMS.txt
pause
