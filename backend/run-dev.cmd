@echo off
setlocal
pushd "%~dp0.."
if not exist "local\backend-venv\Scripts\python.exe" (
  echo Khong tim thay local\backend-venv\Scripts\python.exe
  popd
  exit /b 1
)
if not exist ".env" (
  echo Khong tim thay .env
  popd
  exit /b 1
)
set "PORT=%~1"
if "%PORT%"=="" set "PORT=8000"
"local\backend-venv\Scripts\python.exe" -m uvicorn backend.app.api.main:create_app --factory --host 127.0.0.1 --port %PORT%
set "RESULT=%ERRORLEVEL%"
popd
exit /b %RESULT%
