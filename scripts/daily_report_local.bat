@echo off
rem Daily 05:00 HKT snapshot completeness report, fired by Task Scheduler.
rem pythonw.exe keeps it windowless; output goes to logs\daily_report.log.
setlocal
set "PY=C:\Users\Admin\AppData\Local\Python\pythoncore-3.14-64\pythonw.exe"
if not exist "%PY%" set "PY=python"
"%PY%" "%~dp0daily_report_local.py"
