@echo off
setlocal EnableExtensions DisableDelayedExpansion
rem Keep this file ASCII with Windows CRLF line endings for cmd.exe.
set "TASK_PYTHON=%NLP_ENV_PYTHON%"
if not defined TASK_PYTHON set "TASK_PYTHON=%USERPROFILE%\nlp_env\Scripts\python.exe"
if not exist "%TASK_PYTHON%" goto python_missing
if not exist "%~dp0main.py" goto app_missing

pushd "%~dp0"
if errorlevel 1 goto directory_error
"%TASK_PYTHON%" -X utf8 "%~dp0main.py"
set "TASK_EXIT=%errorlevel%"
popd
if "%TASK_EXIT%"=="0" exit /b 0
echo Application exited with code %TASK_EXIT%.
pause
exit /b %TASK_EXIT%

:python_missing
echo Python interpreter not found: "%TASK_PYTHON%"
echo Set NLP_ENV_PYTHON to the full path of python.exe in nlp_env.
pause
exit /b 1

:app_missing
echo Application entry point not found: "%~dp0main.py"
pause
exit /b 1

:directory_error
echo Cannot open the application directory: "%~dp0"
pause
exit /b 1
