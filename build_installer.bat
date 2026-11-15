@echo off
setlocal
cd /d "%~dp0"

echo === 1/2 Packaging the application (PyInstaller) ===
python -m PyInstaller --noconfirm --clean NetworkCommandCenter.spec || goto :error

echo.
echo === 2/2 Building the Windows setup (Inno Setup) ===
set "ISCC=%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe"
if not exist "%ISCC%" set "ISCC=%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe"
if not exist "%ISCC%" set "ISCC=%ProgramFiles%\Inno Setup 6\ISCC.exe"
if not exist "%ISCC%" (
    echo Inno Setup 6 not found.
    echo Install it with: winget install --id JRSoftware.InnoSetup -e
    goto :error
)

"%ISCC%" installer.iss || goto :error

echo.
echo Setup created in dist\installer
goto :eof

:error
echo Build failed.
exit /b 1
