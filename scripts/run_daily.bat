@echo off
rem Runs the daily pipeline and appends its output to data\daily.log
cd /d "%~dp0.."
if not exist data mkdir data
echo ---- %date% %time% >> data\daily.log
.venv\Scripts\python.exe -m demand_platform daily >> data\daily.log 2>&1
exit /b %errorlevel%
