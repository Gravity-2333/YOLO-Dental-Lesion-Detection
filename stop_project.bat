@echo off
chcp 65001 >nul
setlocal EnableExtensions

if "%~1"=="" (
    echo Usage: stop_project.bat -Workspace "D:\Dental\workspace-v13" [-Python "D:\Env\python.exe"]
    echo Use the actual running workspace. For legacy Gradio use stop_gradio.bat.
    exit /b 2
)

powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\stop_api.ps1" %*
endlocal & exit /b %ERRORLEVEL%
