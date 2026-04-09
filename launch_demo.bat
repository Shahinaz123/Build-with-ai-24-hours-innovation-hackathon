@echo off
echo Starting Smart Forest Control Center...
echo ---------------------------------------

:: Install requirements just in case
pip install -r requirements.txt

:: Start the Flask server in a new window
echo Launching Backend Server...
start "Smart Forest Server" cmd /c "set PYTHONIOENCODING=utf-8 && py app.py"

:: Wait for server to initialize
timeout /t 5 /nobreak > nul

:: Open the dashboard in the default browser
echo Opening Dashboard...
start http://127.0.0.1:5000

echo ---------------------------------------
echo Application is now running.
echo To start the demo, click the "DEMO MODE" button in the top right of the dashboard.
echo ---------------------------------------
pause
