# ==============================================================================
# 전주부설초 복무·기안·시간외 통합 위젯 (Wizet) 공식 설치 스크립트
# 저작자: 전주부설초 최상진
# ==============================================================================
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$ErrorActionPreference = "Stop"

$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$SourceAppDir = Join-Path $ScriptDir "app"
$CertPath = Join-Path $ScriptDir "JeonjuBusolWizet.cer"
$InstallDir = Join-Path $env:LOCALAPPDATA "Wizet"
$TargetExe = Join-Path $InstallDir "Wizet.exe"

Write-Host ""
Write-Host "============================================================" -ForegroundColor Cyan
Write-Host "   전주부설초 복무·기안·시간외 통합 위젯 (Wizet) 설치" -ForegroundColor Cyan
Write-Host "   저작자: 전주부설초 최상진" -ForegroundColor Gray
Write-Host "============================================================" -ForegroundColor Cyan
Write-Host ""

if (-not (Test-Path (Join-Path $SourceAppDir "Wizet.exe"))) {
    Write-Host "[오류] 설치 파일(app\Wizet.exe)을 찾을 수 없습니다." -ForegroundColor Red
    Write-Host "압축(ZIP) 파일 내부에서 바로 실행하지 마시고, 먼저 '압축 풀기' 후 실행해 주세요." -ForegroundColor Yellow
    Read-Host "종료하려면 Enter 키를 누르세요"
    exit 1
}

# 1. 다운로드 파일 차단 해제 (Mark-of-the-Web Zone.Identifier 표준 해제)
Write-Host "[1/4] 다운로드 보안 속성(차단 해제) 정리 중..." -ForegroundColor White
try {
    Get-ChildItem -Path $ScriptDir -Recurse -File -ErrorAction SilentlyContinue | ForEach-Object {
        Unblock-File -Path $_.FullName -ErrorAction SilentlyContinue
    }
    Write-Host "      -> 완료!" -ForegroundColor Green
} catch {
    Write-Host "      -> 일부 파일 건너뜀 (설치 계속 진행)" -ForegroundColor Yellow
}

# 2. 학교 코드 서명 공개 인증서 등록 (SmartScreen / 게시자 신뢰 설정)
if (Test-Path $CertPath) {
    Write-Host "[2/4] 전주부설초 코드 서명 인증서 확인 중..." -ForegroundColor White
    try {
        $certObj = New-Object System.Security.Cryptography.X509Certificates.X509Certificate2($CertPath)
        $thumb = $certObj.Thumbprint
        $inRoot = Test-Path "Cert:\CurrentUser\Root\$thumb"
        $inPub = Test-Path "Cert:\CurrentUser\TrustedPublisher\$thumb"

        if (-not $inRoot -or -not $inPub) {
            Write-Host "      -> Windows 보안 확인창이 나타나면 [예(Y)]를 눌러 학교 게시자를 신뢰해 주세요." -ForegroundColor Yellow
            if (-not $inRoot) {
                Import-Certificate -FilePath $CertPath -CertStoreLocation "Cert:\CurrentUser\Root" | Out-Null
            }
            if (-not $inPub) {
                Import-Certificate -FilePath $CertPath -CertStoreLocation "Cert:\CurrentUser\TrustedPublisher" | Out-Null
            }
            Write-Host "      -> 학교 인증서 신뢰 등록 완료!" -ForegroundColor Green
        } else {
            Write-Host "      -> 이미 신뢰된 학교 인증서입니다." -ForegroundColor Green
        }
    } catch {
        Write-Host "      -> 인증서 등록이 취소되었거나 건너뛰었습니다. (프로그램 설치는 정상 진행됩니다)" -ForegroundColor Yellow
    }
} else {
    Write-Host "[2/4] 인증서 파일 없음 - 건너뜀" -ForegroundColor Gray
}

# 3. 기존 실행 중인 Wizet 종료 및 프로그램 설치 (%LOCALAPPDATA%\Wizet)
Write-Host "[3/4] 프로그램 파일 설치 중 ($InstallDir)..." -ForegroundColor White
Get-Process -Name "Wizet" -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue
Start-Sleep -Milliseconds 500

if (Test-Path $InstallDir) {
    Remove-Item -Path $InstallDir -Recurse -Force -ErrorAction SilentlyContinue
}
New-Item -ItemType Directory -Path $InstallDir -Force | Out-Null
Copy-Item -Path (Join-Path $SourceAppDir "*") -Destination $InstallDir -Recurse -Force

# 설치된 폴더 파일도 한번 더 Unblock-File 적용
Get-ChildItem -Path $InstallDir -Recurse -File -ErrorAction SilentlyContinue | ForEach-Object {
    Unblock-File -Path $_.FullName -ErrorAction SilentlyContinue
}
Write-Host "      -> 설치 복사 완료!" -ForegroundColor Green

# 4. 바탕화면 및 시작 메뉴 바로가기 생성
Write-Host "[4/4] 바탕화면 및 시작 메뉴 바로가기 생성 중..." -ForegroundColor White
try {
    $WshShell = New-Object -ComObject WScript.Shell

    $DesktopPath = [Environment]::GetFolderPath("Desktop")
    $DesktopLnk = Join-Path $DesktopPath "Wizet (복무·시간외 위젯).lnk"
    $sc1 = $WshShell.CreateShortcut($DesktopLnk)
    $sc1.TargetPath = $TargetExe
    $sc1.WorkingDirectory = $InstallDir
    $sc1.IconLocation = "$TargetExe,0"
    $sc1.Description = "전주부설초 복무·기안·시간외 통합 위젯"
    $sc1.Save()

    $StartMenuDir = Join-Path $env:APPDATA "Microsoft\Windows\Start Menu\Programs"
    $StartLnk = Join-Path $StartMenuDir "Wizet (복무·시간외 위젯).lnk"
    $sc2 = $WshShell.CreateShortcut($StartLnk)
    $sc2.TargetPath = $TargetExe
    $sc2.WorkingDirectory = $InstallDir
    $sc2.IconLocation = "$TargetExe,0"
    $sc2.Description = "전주부설초 복무·기안·시간외 통합 위젯"
    $sc2.Save()

    Write-Host "      -> 바로가기 생성 완료!" -ForegroundColor Green
} catch {
    Write-Host "      -> 바로가기 생성 중 경고: $_" -ForegroundColor Yellow
}

Write-Host ""
Write-Host "============================================================" -ForegroundColor Green
Write-Host "   설치가 완료되었습니다! 잠시 후 Wizet이 자동 실행됩니다." -ForegroundColor Green
Write-Host "============================================================" -ForegroundColor Green
Write-Host ""

Start-Process -FilePath $TargetExe -WorkingDirectory $InstallDir
Start-Sleep -Seconds 2
