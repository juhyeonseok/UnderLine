@echo off
rem Windows: creates the virtual environment on first run, then starts the local server.
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (
  python -m venv .venv || goto :error
  .venv\Scripts\python.exe -m pip install -r requirements.txt || goto :error
)
.venv\Scripts\python.exe backend\manage.py migrate --noinput || goto :error
start "" http://127.0.0.1:8000
.venv\Scripts\python.exe backend\manage.py runserver 127.0.0.1:8000 --noreload
goto :eof
:error
echo Setup failed. See the message above.
pause
