# ==============================================================================
# Wizet 빌드 + SHA-256 코드 서명 + 설치패키지 생성 자동화 스크립트
# 저작자: 전주부설초 최상진
# ==============================================================================
param(
    [switch]$SkipBuild,
    [string]$DistDir = ""
)

[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$ErrorActionPreference = "Stop"

$RootDir = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $RootDir

if (-not $DistDir) {
    $DistDir = Join-Path $env:TEMP "wizet_dist_out"
}

$CertSubject = "CN=전주부설초등학교 최상진 (Wizet), O=전주부설초등학교, C=KR"
$StageDir = Join-Path $env:TEMP "wizet_pkg_stage"
$PkgDir = Join-Path $RootDir "Wizet_설치패키지"
$PkgZip = Join-Path $RootDir "Wizet_설치패키지.zip"

Write-Host "[1/5] 코드 서명 인증서 확인/생성..." -ForegroundColor Cyan
$cert = Get-ChildItem Cert:\CurrentUser\My -CodeSigningCert |
    Where-Object { $_.Subject -like "*전주부설초등학교 최상진 (Wizet)*" } |
    Sort-Object NotAfter -Descending |
    Select-Object -First 1

if (-not $cert) {
    $cert = New-SelfSignedCertificate `
        -Type CodeSigningCert `
        -Subject $CertSubject `
        -FriendlyName "전주부설초 Wizet 코드 서명 인증서" `
        -CertStoreLocation "Cert:\CurrentUser\My" `
        -KeyAlgorithm RSA `
        -KeyLength 2048 `
        -HashAlgorithm SHA256 `
        -NotAfter (Get-Date).AddYears(5)
    Write-Host "      -> 새 코드 서명 인증서 생성 완료: $($cert.Thumbprint)" -ForegroundColor Green
} else {
    Write-Host "      -> 기존 코드 서명 인증서 사용: $($cert.Thumbprint)" -ForegroundColor Green
}

if (-not $SkipBuild) {
    Write-Host "[2/5] PyInstaller 폴더형(Wizet_App) 및 단일형(Wizet.exe) 빌드..." -ForegroundColor Cyan
    pyinstaller --clean -y --workpath "$env:TEMP\wizet_build_onedir" --distpath $DistDir Wizet_onedir.spec
    pyinstaller --clean -y --workpath "$env:TEMP\wizet_build_onefile" --distpath $DistDir Wizet.spec
} else {
    Write-Host "[2/5] 기존 빌드 결과물 사용 ($DistDir)" -ForegroundColor Gray
}

Write-Host "[3/5] 배포 패키지 스테이징 ($StageDir)..." -ForegroundColor Cyan
if (Test-Path $StageDir) { Remove-Item $StageDir -Recurse -Force }
New-Item -ItemType Directory -Path (Join-Path $StageDir "app") -Force | Out-Null

Copy-Item -Path (Join-Path $DistDir "Wizet_App\*") -Destination (Join-Path $StageDir "app") -Recurse -Force
Copy-Item -Path (Join-Path $RootDir "installer\Wizet_설치하기.bat") -Destination $StageDir -Force
Copy-Item -Path (Join-Path $RootDir "installer\install_wizet.ps1") -Destination $StageDir -Force
Copy-Item -Path (Join-Path $RootDir "installer\설치_및_보안안내.txt") -Destination $StageDir -Force

# 공개 인증서(.cer)만 내보내기 (개인키는 절대 포함하지 않음)
$CerOut = Join-Path $StageDir "JeonjuBusolWizet.cer"
Export-Certificate -Cert $cert -FilePath $CerOut -Force | Out-Null

Write-Host "[4/5] 실행 파일 및 설치 스크립트 SHA-256 디지털 서명..." -ForegroundColor Cyan
$OneFileExe = Join-Path $DistDir "Wizet.exe"
$signTargets = @(
    (Join-Path $StageDir "app\Wizet.exe"),
    (Join-Path $StageDir "install_wizet.ps1"),
    $OneFileExe
)
foreach ($target in $signTargets) {
    if (Test-Path $target) {
        $sig = Set-AuthenticodeSignature -FilePath $target -Certificate $cert -HashAlgorithm SHA256
        Write-Host "      -> 서명 완료: $target ($($sig.Status))" -ForegroundColor Green
    }
}

# 실행 중인 기존 Wizet 종료 후 dist\Wizet.exe 및 루트 Wizet.exe 동기화
Get-Process -Name "Wizet" -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue
Start-Sleep -Milliseconds 300
if (Test-Path $OneFileExe) {
    New-Item -ItemType Directory -Path (Join-Path $RootDir "dist") -Force | Out-Null
    Copy-Item -Path $OneFileExe -Destination (Join-Path $RootDir "dist\Wizet.exe") -Force
    Copy-Item -Path $OneFileExe -Destination (Join-Path $RootDir "Wizet.exe") -Force
}

Write-Host "[5/5] ZIP 배포 파일 및 폴더 동기화..." -ForegroundColor Cyan
if (Test-Path $PkgZip) { Remove-Item $PkgZip -Force }
Compress-Archive -Path (Join-Path $StageDir "*") -DestinationPath $PkgZip -Force

# OneDrive 잠금에 강한 robocopy로 Wizet_설치패키지 폴더 동기화
New-Item -ItemType Directory -Path $PkgDir -Force | Out-Null
robocopy $StageDir $PkgDir /MIR /R:2 /W:1 /NFL /NDL /NJH /NJS | Out-Null
if ($LASTEXITCODE -ge 8) {
    Write-Host "      -> 경고: Wizet_설치패키지 폴더 일부 동기화 지연 (ZIP 파일은 최신 완료)" -ForegroundColor Yellow
}

Write-Host ""
Write-Host "완료! 배포 패키지: $PkgZip" -ForegroundColor Green
