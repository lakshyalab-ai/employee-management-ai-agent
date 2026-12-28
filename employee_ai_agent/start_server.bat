
@echo off
cd /d "%~dp0"

echo Starting Employee Management AI...
python -m uvicorn app:app --host 0.0.0.0 --port 8000

pause
