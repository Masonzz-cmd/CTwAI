<#
.SYNOPSIS
    Kich hoat .venv va khoi chay AutoDub Studio Desktop (pywebview + FastAPI).
#>
[CmdletBinding()]
param(
    [ValidateSet("personal", "commercial")]
    [string]$Edition = "personal",
    [int]$Port = 8765,
    [string]$DevUrl = "",
    [switch]$DebugMode
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
$OutputEncoding = [System.Text.UTF8Encoding]::new($false)

$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
Set-Location $RepoRoot

$ActivateScript = Join-Path $RepoRoot ".venv\Scripts\Activate.ps1"
$VenvPython = Join-Path $RepoRoot ".venv\Scripts\python.exe"

if (-not (Test-Path $VenvPython)) {
    Write-Host "[ERROR] Chua tim thay .venv. Hay chay .\scripts\windows_bootstrap.ps1 truoc." -ForegroundColor Red
    exit 1
}

if (-not $DevUrl) {
    $DistIndex = Join-Path $RepoRoot "apps\desktop\dist\index.html"
    if (-not (Test-Path $DistIndex)) {
        Write-Host "[ERROR] Chua thay ban build UI tai $DistIndex. Hay chay .\scripts\windows_bootstrap.ps1 truoc." -ForegroundColor Red
        exit 1
    }
}

if (Test-Path $ActivateScript) {
    . $ActivateScript
}

$env:PYTHONUTF8 = "1"
$env:PYTHONIOENCODING = "utf-8"
$env:AUTODUB_EDITION = $Edition

$LaunchArgs = @("-m", "engine.desktop_launcher", "--port", "$Port")
if ($DevUrl) {
    $LaunchArgs += @("--dev-url", $DevUrl)
}
if ($DebugMode) {
    $LaunchArgs += "--debug"
}

Write-Host "[AutoDub Studio] Dang khoi chay Desktop UI (AUTODUB_EDITION=$Edition, cong uu tien=$Port)..." -ForegroundColor Cyan
& $VenvPython @LaunchArgs
exit $LASTEXITCODE
