@echo off
rem HARP: test, build and deploy the current version to the DEV project.
rem Asks before it applies anything.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0deploy.ps1" %*
echo.
pause
