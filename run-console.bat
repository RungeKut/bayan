@echo off
chcp 65001 >nul
rem Запуск с консолью — видно сообщения об ошибках.
cd /d "%~dp0"
python run.py
if errorlevel 1 pause
