@echo off
cd /d "%~dp0"
if exist ".venv\Scripts\pythonw.exe" (
    start /min .venv\Scripts\pythonw.exe transcriptor_service.py
) else (
    start /min pythonw transcriptor_service.py
)
