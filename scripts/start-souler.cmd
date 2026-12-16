@echo off
rem Chay Souler ngam (khong cua so). Nhat ky: D:\Souler\souler-data\logs\souler.log
cd /d "%~dp0.."
start "" ".venv\Scripts\pythonw.exe" -m souler run
