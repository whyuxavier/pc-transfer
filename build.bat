@echo off
chcp 65001 >nul
cd /d "%~dp0"

echo [1/3] Встановлення PyInstaller...
python -m pip install --upgrade pyinstaller
if errorlevel 1 goto nopython

echo [2/3] Збірка pc-transfer.exe...
python -m PyInstaller --onefile --noconsole --clean --name pc-transfer --icon app.ico --add-data "app.ico;." pc_transfer.py
if errorlevel 1 goto fail
rmdir /s /q build 2>nul
del /q pc-transfer.spec 2>nul

echo [3/3] Збірка інсталятора...
set "ISCC=%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe"
if not exist "%ISCC%" set "ISCC=%LocalAppData%\Programs\Inno Setup 6\ISCC.exe"
if not exist "%ISCC%" set "ISCC=%ProgramFiles%\Inno Setup 6\ISCC.exe"
if not exist "%ISCC%" goto noinno
"%ISCC%" installer.iss
if errorlevel 1 goto fail

echo.
echo Готово:
echo   програма     dist\pc-transfer.exe
echo   інсталятор   Output\PcTransfer-Setup.exe
pause
exit /b 0

:nopython
echo Не вдалося запустити Python. Встанови Python і познач "Add Python to PATH".
pause
exit /b 1

:noinno
echo.
echo pc-transfer.exe зібрано (папка dist), але Inno Setup 6 не знайдено.
echo Встанови його: winget install JRSoftware.InnoSetup
echo або https://jrsoftware.org/isdl.php — і запусти build.bat ще раз.
pause
exit /b 1

:fail
echo Помилка збірки.
pause
exit /b 1
