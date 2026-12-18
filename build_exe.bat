@echo off
rem Double-click or run in cmd: builds dist\CodeQL-Validator-<version>-setup.exe
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0build_exe.ps1"
