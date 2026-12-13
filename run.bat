@echo off
setlocal
cd /d "%~dp0"
where py >nul 2>&1
if errorlevel 1 goto use_python
py -3.12 -c "import sys" >nul 2>&1
if errorlevel 1 goto any_py
py -3.12 run.py %*
exit /b %errorlevel%
:any_py
py -3 run.py %*
exit /b %errorlevel%
:use_python
where python >nul 2>&1
if errorlevel 1 goto missing
python run.py %*
exit /b %errorlevel%
:missing
echo Install Python 3.12 from https://www.python.org/downloads/
exit /b 1
