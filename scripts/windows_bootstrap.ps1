<#
.SYNOPSIS
    Khoi tao moi truong AutoDub Studio v2 tren Windows 10/11 64-bit.
.DESCRIPTION
    Kiem tra Python 3.11+, Node.js/npm, FFmpeg/FFprobe (canh bao ngay neu la ban GPL),
    tao .venv, cai requirements-core.txt + pip install -e ".[dev,desktop]",
    va cai npm + build giao dien apps/desktop/dist.
#>
[CmdletBinding()]
param(
    [switch]$SkipDesktopBuild,
    [switch]$ForceRecreateVenv
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
$OutputEncoding = [System.Text.UTF8Encoding]::new($false)

$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
Set-Location $RepoRoot

function Write-Step([string]$Message) {
    Write-Host ""
    Write-Host "==> $Message" -ForegroundColor Cyan
}

function Write-Ok([string]$Message) {
    Write-Host "  [OK] $Message" -ForegroundColor Green
}

function Write-Warn([string]$Message) {
    Write-Host "  [WARN] $Message" -ForegroundColor Yellow
}

function Write-Fail([string]$Message) {
    Write-Host "  [FAIL] $Message" -ForegroundColor Red
}

function Resolve-Python311 {
    $candidates = @()
    $pyLauncher = Get-Command "py" -ErrorAction SilentlyContinue
    if ($pyLauncher) {
        $candidates += ,@("py", @("-3.11"))
        $candidates += ,@("py", @("-3"))
    }
    $pyExe = Get-Command "python" -ErrorAction SilentlyContinue
    if ($pyExe) {
        $candidates += ,@("python", @())
    }

    foreach ($cand in $candidates) {
        $exe = $cand[0]
        $prefixArgs = $cand[1]
        try {
            $verOutput = & $exe @prefixArgs -c "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}|{sys.executable}')" 2>$null
            if ($LASTEXITCODE -eq 0 -and $verOutput) {
                $parts = ($verOutput.Trim()).Split("|")
                $ver = [Version]$parts[0]
                if ($ver.Major -gt 3 -or ($ver.Major -eq 3 -and $ver.Minor -ge 11)) {
                    return @{
                        Exe = $exe
                        Args = $prefixArgs
                        Version = $parts[0]
                        FullPath = $parts[1]
                    }
                }
            }
        } catch {
            continue
        }
    }
    return $null
}

Write-Host "============================================================" -ForegroundColor White
Write-Host " AutoDub Studio v2 - Windows 10/11 Bootstrap" -ForegroundColor White
Write-Host " Thu muc du an: $RepoRoot" -ForegroundColor Gray
Write-Host "============================================================" -ForegroundColor White

# 1. Kiem tra Python 3.11+
Write-Step "1/5 Kiem tra Python 3.11+ (64-bit)"
$pyInfo = Resolve-Python311
if ($null -eq $pyInfo) {
    Write-Fail "Khong tim thay Python 3.11+ trong PATH hoac Python Launcher (py -3.11)."
    Write-Host "  Hay cai Python 3.11 64-bit tu https://www.python.org/downloads/windows/ va tich 'Add python.exe to PATH'."
    exit 1
}
Write-Ok "Python $($pyInfo.Version) ($($pyInfo.FullPath))"

# 2. Kiem tra Node.js & npm
Write-Step "2/5 Kiem tra Node.js & npm"
$nodeCmd = Get-Command "node" -ErrorAction SilentlyContinue
$npmCmd = Get-Command "npm" -ErrorAction SilentlyContinue
if (-not $nodeCmd -or -not $npmCmd) {
    Write-Fail "Khong tim thay Node.js hoac npm trong PATH."
    Write-Host "  Hay cai Node.js LTS (20+) tu https://nodejs.org/ roi mo lai PowerShell."
    exit 1
}
$nodeVer = (& node -v).Trim()
$npmVer = (& npm -v).Trim()
Write-Ok "Node.js $nodeVer | npm $npmVer"

# 3. Kiem tra FFmpeg & FFprobe (uu tien runtime\bin\, canh bao ngay neu la ban GPL)
Write-Step "3/5 Kiem tra FFmpeg & FFprobe"
$bundledFfmpeg = Join-Path $RepoRoot "runtime\bin\ffmpeg.exe"
$bundledFfprobe = Join-Path $RepoRoot "runtime\bin\ffprobe.exe"

$ffmpegPath = $null
if (Test-Path $bundledFfmpeg) {
    $ffmpegPath = $bundledFfmpeg
} else {
    $cmdFfmpeg = Get-Command "ffmpeg" -ErrorAction SilentlyContinue
    if ($cmdFfmpeg) { $ffmpegPath = $cmdFfmpeg.Source }
}

$ffprobePath = $null
if (Test-Path $bundledFfprobe) {
    $ffprobePath = $bundledFfprobe
} else {
    $cmdFfprobe = Get-Command "ffprobe" -ErrorAction SilentlyContinue
    if ($cmdFfprobe) { $ffprobePath = $cmdFfprobe.Source }
}

if (-not $ffmpegPath -or -not $ffprobePath) {
    Write-Warn "Chua tim thay ffmpeg.exe hoac ffprobe.exe trong runtime\bin\ hoac PATH."
    Write-Warn "Cac test pipeline can FFmpeg se bi skip/fail cho den khi ban cai FFmpeg (uu tien ban LGPL) vao runtime\bin\ hoac PATH."
} else {
    Write-Ok "FFmpeg : $ffmpegPath"
    Write-Ok "FFprobe: $ffprobePath"
    $ffmpegVerLines = & $ffmpegPath -version 2>&1 | Out-String
    $firstLine = ($ffmpegVerLines -split "`r?`n")[0]
    Write-Host "  Version: $firstLine" -ForegroundColor Gray
    if ($ffmpegVerLines -match "--enable-gpl|--enable-libx264|--enable-libx265") {
        Write-Warn "PHAT HIEN FFMPEG BAN GPL (--enable-gpl / libx264 / libx265)!"
        Write-Warn "Ban GPL CHI duoc dung de thu nghiem ca nhan (AUTODUB_EDITION=personal)."
        Write-Warn "Truoc khi phat hanh thuong mai (AUTODUB_EDITION=commercial), BAT BUOC dat ban FFmpeg LGPL vao runtime\bin\ffmpeg.exe."
    } else {
        Write-Ok "FFmpeg khong chua co --enable-gpl (tuong thich LGPL)."
    }
}

# 4. Tao .venv va cai dat loi Python Zero-Heavy-Dependency + dev + desktop
Write-Step "4/5 Tao moi truong ao .venv va cai dat goi Python"
$venvDir = Join-Path $RepoRoot ".venv"
$venvPython = Join-Path $venvDir "Scripts\python.exe"

if ($ForceRecreateVenv -and (Test-Path $venvDir)) {
    Write-Host "  Dang xoa .venv cu theo co -ForceRecreateVenv..." -ForegroundColor Gray
    Remove-Item -Recurse -Force $venvDir
}

if (-not (Test-Path $venvPython)) {
    Write-Host "  Dang tao .venv bang Python $($pyInfo.Version)..." -ForegroundColor Gray
    & $pyInfo.Exe @($pyInfo.Args) -m venv $venvDir
    if ($LASTEXITCODE -ne 0) {
        Write-Fail "Tao .venv that bai (exit $LASTEXITCODE)."
        exit $LASTEXITCODE
    }
}
Write-Ok "Da san sang .venv: $venvPython"

$env:PYTHONUTF8 = "1"
$env:PYTHONIOENCODING = "utf-8"

& $venvPython -m pip install --upgrade pip setuptools wheel
if ($LASTEXITCODE -ne 0) {
    Write-Fail "Cap nhat pip that bai (exit $LASTEXITCODE)."
    exit $LASTEXITCODE
}

$reqCore = Join-Path $RepoRoot "requirements-core.txt"
if (Test-Path $reqCore) {
    & $venvPython -m pip install -r $reqCore
    if ($LASTEXITCODE -ne 0) {
        Write-Fail "Cai requirements-core.txt that bai (exit $LASTEXITCODE)."
        exit $LASTEXITCODE
    }
}

& $venvPython -m pip install -e ".[dev,desktop]"
if ($LASTEXITCODE -ne 0) {
    Write-Fail "Cai pip install -e '.[dev,desktop]' that bai (exit $LASTEXITCODE)."
    exit $LASTEXITCODE
}
Write-Ok "Da cai dat thanh cong loi Engine + pytest (dev) + pywebview (desktop)."

# 5. Cai dat va build giao dien Desktop React (apps\desktop)
Write-Step "5/5 Cai dat va build giao dien Desktop (apps\desktop)"
if ($SkipDesktopBuild) {
    Write-Warn "Bo qua build apps\desktop theo co -SkipDesktopBuild."
} else {
    $desktopDir = Join-Path $RepoRoot "apps\desktop"
    if (-not (Test-Path (Join-Path $desktopDir "package.json"))) {
        Write-Fail "Khong tim thay apps\desktop\package.json."
        exit 1
    }
    Push-Location $desktopDir
    try {
        & npm install
        if ($LASTEXITCODE -ne 0) {
            Write-Fail "npm install trong apps\desktop that bai (exit $LASTEXITCODE)."
            exit $LASTEXITCODE
        }
        & npm run build
        if ($LASTEXITCODE -ne 0) {
            Write-Fail "npm run build trong apps\desktop that bai (exit $LASTEXITCODE)."
            exit $LASTEXITCODE
        }
    } finally {
        Pop-Location
    }
    $distIndex = Join-Path $desktopDir "dist\index.html"
    if (-not (Test-Path $distIndex)) {
        Write-Fail "Build xong nhung khong thay $distIndex."
        exit 1
    }
    Write-Ok "Da build giao dien Desktop thanh cong: $distIndex"
}

Write-Host ""
Write-Host "============================================================" -ForegroundColor Green
Write-Host " HOAN TAT BOOTSTRAP WINDOWS!" -ForegroundColor Green
Write-Host " Buoc tiep theo: chay .\scripts\run_all_gates.ps1" -ForegroundColor White
Write-Host "============================================================" -ForegroundColor Green
exit 0
