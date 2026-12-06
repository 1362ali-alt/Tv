@echo off
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0FIELD_DIAG.ps1" %*
echo.
pause
