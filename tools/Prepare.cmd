@echo off
powershell.exe -NoLogo -NoProfile -File "%~dp0Prepare.ps1" %*
if errorlevel 1 (
    echo Setup failed. Read the message above before closing this window.
    pause
    exit /b 1
)
echo Ready. Open App\ChenTranslate.exe to start.
pause
