@echo off
chcp 65001 >nul
setlocal EnableExtensions

if "%~1"=="" (
    echo Usage: start_project.bat -Workspace "D:\Dental\workspace-v13" [-Python "D:\Env\python.exe"]
    echo A v13 workspace is required. For legacy Gradio use start_gradio.bat.
    exit /b 2
)

powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\start_workbench.ps1" %*
endlocal & exit /b %ERRORLEVEL%
