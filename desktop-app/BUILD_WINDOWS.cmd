@echo off
setlocal
cd /d "%~dp0"
set "VERSION=0.2.2.3"
if not exist .build312\Scripts\python.exe (
  echo Missing .build312. Run: py -3.12 -m venv .build312
  exit /b 1
)
rem Keep Nuitka's cached compile objects; it will replace only the requested output.
if not exist dist\release mkdir dist\release
set "PYTHONPATH=%CD%\src;%PYTHONPATH%"
.build312\Scripts\python.exe -m nuitka --assume-yes-for-downloads --onefile --windows-console-mode=attach --product-name="Synbai Nexus Free Forever" --file-description="Synbai Nexus Free Forever" --product-version=%VERSION% --file-version=%VERSION% --include-module=app --include-package=MetaTrader5 --include-package=uvicorn --include-package=fastapi --include-data-dir=src\synbai_nexus\static=synbai_nexus\static --output-dir=dist\nuitka --output-filename=Synbai-Nexus-Free-Forever-%VERSION%-win-x64.exe run_local.py
if errorlevel 1 exit /b 1
"%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe" /DAppVersion=%VERSION% /DAppExe=Synbai-Nexus-Free-Forever-%VERSION%-win-x64.exe installer.iss
if errorlevel 1 exit /b 1
copy /y "dist\nuitka\Synbai-Nexus-Free-Forever-%VERSION%-win-x64.exe" "dist\release\Synbai-Nexus-Free-Forever-%VERSION%-win-x64.exe" >nul
if errorlevel 1 exit /b 1
echo Unsigned build ready in dist\release. Sign both EXE files with SIGN_WINDOWS.ps1 before publishing.
