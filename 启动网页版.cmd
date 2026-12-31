@echo off
setlocal EnableExtensions DisableDelayedExpansion
pushd "%~dp0" || (pause & exit /b 1)
set "PYTHONUTF8=1"
set "runtime="
for %%P in (".venv\Scripts\python.exe" "py -3" "python.exe") do (
    if not defined runtime (
        %%~P -c "import sys; sys.exit(sys.version_info < (3, 9))" >nul 2>&1
        if not errorlevel 1 set "runtime=%%~P"
    )
)
if not defined runtime (
    echo Please install Python 3.9 or newer from https://www.python.org/downloads/windows/
    popd
    pause
    exit /b 1
)
%runtime% -m desktop.web_windows %*
set "result=%errorlevel%"
popd
if not "%result%"=="0" pause
exit /b %result%
