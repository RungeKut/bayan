@echo off
chcp 65001 >nul
rem Запуск без консольного окна: сначала готовая сборка, затем Python.
cd /d "%~dp0"
if exist "%~dp0dist\Bayan\Bayan.exe" (
    start "" "%~dp0dist\Bayan\Bayan.exe"
    exit /b 0
)
where pythonw.exe >nul 2>nul
if errorlevel 1 (
    echo Не найден pythonw.exe. Установите Python 3.11+ и повторите.
    pause
    exit /b 1
)
start "" pythonw.exe "%~dp0run.py"
