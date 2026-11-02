@echo off
setlocal
where pwsh >nul 2>nul
if errorlevel 1 (
    echo [ERROR] PowerShell 7 ^(pwsh^) was not found. Install it and try again.
    pause
    exit /b 2
)

pwsh -NoLogo -NoProfile -File "%~dp0start.ps1" %*
set "agent_exit_code=%errorlevel%"
if not "%agent_exit_code%"=="0" (
    echo.
    echo [ERROR] Python Agent exited with code %agent_exit_code%.
    pause
)
exit /b %agent_exit_code%
