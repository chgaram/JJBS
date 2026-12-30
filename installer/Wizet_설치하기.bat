@echo off
chcp 65001 >nul
title 전주부설초 Wizet 설치 도우미
cd /d "%~dp0"

if not exist "%~dp0install_wizet.ps1" (
    echo [오류] install_wizet.ps1 파일을 찾을 수 없습니다.
    echo 압축(ZIP) 파일을 먼저 압축 해제한 폴더에서 실행해 주세요.
    pause
    exit /b 1
)

powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0install_wizet.ps1"
if errorlevel 1 (
    echo.
    echo 설치 중 문제가 발생했습니다. 위 메시지를 확인해 주세요.
    pause
)
