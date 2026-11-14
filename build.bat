@echo off
setlocal
cd /d "%~dp0"

echo === Network Command Center build ===
python -m pip install --upgrade pyinstaller || goto :error

if not exist icon.ico (
    python tools\make_icon.py
)

python -m PyInstaller --noconfirm --clean --windowed --name NetworkCommandCenter ^
    --icon icon.ico ^
    --add-data "resources;resources" ^
    --collect-submodules psutil ^
    main.py || goto :error

echo.
echo Build finished: dist\NetworkCommandCenter\NetworkCommandCenter.exe
goto :eof

:error
echo Build failed.
exit /b 1
