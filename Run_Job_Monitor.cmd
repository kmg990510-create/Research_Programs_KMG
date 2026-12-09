@echo off
rem Live view of the lab job queue (labkit.jobqueue). Close the window to stop watching;
rem jobs keep running.
cd /d "%~dp0"
mode con cols=150 lines=50
python -m labkit.jobqueue top
if errorlevel 1 pause
