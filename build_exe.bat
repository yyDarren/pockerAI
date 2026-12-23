@echo off
setlocal EnableExtensions DisableDelayedExpansion
rem Build a folder release; model weights are installed separately.
set "TASK_PYTHON=%NLP_ENV_PYTHON%"
if not defined TASK_PYTHON set "TASK_PYTHON=%USERPROFILE%\nlp_env\Scripts\python.exe"
if not exist "%TASK_PYTHON%" goto python_missing
if not exist "%~dp0scripts\build_exe.py" goto script_missing
pushd "%~dp0"
if errorlevel 1 goto directory_error
"%TASK_PYTHON%" -B -X utf8 "%~dp0scripts\build_exe.py" %*
set "TASK_EXIT=%errorlevel%"
popd
if "%TASK_EXIT%"=="0" goto success
echo Build failed. Exit code: %TASK_EXIT%.
if not defined POCKER_BUILD_NO_PAUSE pause
exit /b %TASK_EXIT%
:success
if not defined POCKER_BUILD_NO_PAUSE pause
exit /b 0
:python_missing
echo Python interpreter not found: "%TASK_PYTHON%"
echo Set NLP_ENV_PYTHON to python.exe inside nlp_env.
if not defined POCKER_BUILD_NO_PAUSE pause
exit /b 1
:script_missing
echo Packaging script not found: "%~dp0scripts\build_exe.py"
if not defined POCKER_BUILD_NO_PAUSE pause
exit /b 1
:directory_error
echo Cannot open the project directory: "%~dp0"
if not defined POCKER_BUILD_NO_PAUSE pause
exit /b 1
