@echo off
setlocal enabledelayedexpansion
title Medical Clinic Email Outreach Bot

cd /d "%~dp0"

echo ================================================================
echo       B2B Medical Clinic Email Outreach Bot (Windows)
echo ================================================================
echo.

:: 1. Check Python installation
where python >nul 2>nul
if %ERRORLEVEL% neq 0 (
    echo [ERROR] Python was not found on your system!
    echo Please install Python 3.10 or higher from https://www.python.org/downloads/
    echo Make sure to check the box "Add Python to PATH" during installation.
    echo.
    pause
    exit /b 1
)

:: 2. Install dependencies on first run
if not exist ".installed" (
    echo [INFO] First run detected. Checking and installing dependencies...
    python -m pip install --upgrade pip >nul 2>nul
    python -m pip install -r requirements.txt
    if %ERRORLEVEL% equ 0 (
        echo 1 > .installed
        echo [INFO] Dependencies installed successfully.
    ) else (
        echo [WARNING] Dependency installation had warnings, proceeding with standard library...
    )
    echo.
)

:: 3. Interactive Menu
:MENU
echo Please select an option:
echo.
echo   [1] Start Bot (Normal Sending Mode)
echo   [2] Dry Run (Preview emails without sending)
echo   [3] Send Test Email (Send 1 sample to your email)
echo   [4] Check Replies and Generate Report Only
echo   [5] Exit
echo.
set /p choice="Enter choice [1-5] (Default: 1): "

if "%choice%"=="" set choice=1
if "%choice%"=="1" goto RUN_LIVE
if "%choice%"=="2" goto RUN_DRY
if "%choice%"=="3" goto RUN_TEST
if "%choice%"=="4" goto RUN_REPLIES
if "%choice%"=="5" exit /b 0

echo Invalid choice, please try again.
echo.
goto MENU

:RUN_LIVE
echo.
echo [INFO] Starting live outreach...
python email_bot.py
echo.
pause
goto MENU

:RUN_DRY
echo.
echo [INFO] Starting dry-run preview...
python email_bot.py --dry-run
echo.
pause
goto MENU

:RUN_TEST
echo.
set /p test_email="Enter destination email address: "
if "%test_email%"=="" (
    echo No email provided, returning to menu.
    pause
    goto MENU
)
echo.
echo [INFO] Sending single test email to %test_email%...
python email_bot.py --test-to %test_email%
echo.
pause
goto MENU

:RUN_REPLIES
echo.
echo [INFO] Checking replies via IMAP...
python email_bot.py --check-replies
echo.
pause
goto MENU
