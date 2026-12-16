@echo off
rem ONE VISION (OA_Vision_1) test build: exe -> ..\(test folder)\ONE_VISION (see packaging\make_test_folder.py)
cd /d %~dp0
if not exist .venv\Scripts\python.exe (
  py -3.14 -m venv .venv
  if errorlevel 1 python -m venv .venv
  if errorlevel 1 goto fail
)
.venv\Scripts\python -m pip install -r requirements-lock.txt
if errorlevel 1 goto fail
.venv\Scripts\python -m pip install -e . --no-deps
if errorlevel 1 goto fail
.venv\Scripts\pyinstaller packaging\onevision.spec --noconfirm
if errorlevel 1 goto fail
set PYTHONUTF8=1
.venv\Scripts\python packaging\make_test_folder.py
if errorlevel 1 goto fail
echo.
echo DONE
pause
exit /b 0
:fail
echo.
echo BUILD FAILED - send a photo of this window
pause
exit /b 1
