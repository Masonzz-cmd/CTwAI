<#
.SYNOPSIS
    Creates an isolated Python .venv inside extensions/ocr_paddle/.venv on Windows 10/11.
.DESCRIPTION
    Enforces MASTER.md and Skill 04 isolation rules: PaddlePaddle, PaddleOCR, OpenCV,
    and RapidFuzz are installed strictly inside extensions/ocr_paddle/.venv and NEVER
    inside the core AutoDub Studio engine environment.
.PARAMETER PythonExe
    Optional path to base Python 3.11+ executable used to create the isolated venv.
.PARAMETER Gpu
    Install GPU-accelerated paddlepaddle-gpu wheel instead of CPU paddlepaddle.
.PARAMETER CudaIndexUrl
    Official PaddlePaddle CUDA wheel index URL when -Gpu is specified.
.EXAMPLE
    .\scripts\setup_ocr_paddle_venv.ps1
.EXAMPLE
    .\scripts\setup_ocr_paddle_venv.ps1 -Gpu
#>

[CmdletBinding()]
param(
    [string]$PythonExe = "",
    [switch]$Gpu,
    [string]$CudaIndexUrl = "https://www.paddlepaddle.org.cn/packages/stable/cu118/"
)

$ErrorActionPreference = "Stop"

$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$ExtDir = Join-Path $RepoRoot "extensions\ocr_paddle"
$VenvDir = Join-Path $ExtDir ".venv"
$VenvPython = Join-Path $VenvDir "Scripts\python.exe"
$RequirementsFile = Join-Path $ExtDir "requirements.txt"
$WorkerScript = Join-Path $ExtDir "worker.py"

if (-not (Test-Path $RequirementsFile)) {
    throw "Missing requirements file: $RequirementsFile"
}

function Resolve-BasePython {
    param([string]$Requested)
    if ($Requested -and (Test-Path $Requested)) {
        return $Requested
    }
    $pyLauncher = Get-Command "py" -ErrorAction SilentlyContinue
    if ($pyLauncher) {
        $detected = & py -3.11 -c "import sys; print(sys.executable)" 2>$null
        if ($LASTEXITCODE -eq 0 -and $detected) {
            return $detected.Trim()
        }
    }
    $pythonCmd = Get-Command "python" -ErrorAction SilentlyContinue
    if ($pythonCmd) {
        return $pythonCmd.Source
    }
    throw "Python 3.11+ was not found on PATH. Install Python 3.11+ or pass -PythonExe."
}

$BasePython = Resolve-BasePython -Requested $PythonExe
Write-Host "[AutoDub M4] Base Python: $BasePython" -ForegroundColor Cyan
Write-Host "[AutoDub M4] Target isolated venv: $VenvDir" -ForegroundColor Cyan

if (-not (Test-Path $VenvPython)) {
    & $BasePython -m venv $VenvDir
    if ($LASTEXITCODE -ne 0) {
        throw "Failed to create isolated venv at $VenvDir"
    }
}

& $VenvPython -m pip install --upgrade pip wheel setuptools
if ($LASTEXITCODE -ne 0) {
    throw "Failed to upgrade pip inside $VenvDir"
}

if ($Gpu) {
    Write-Host "[AutoDub M4] Installing GPU paddlepaddle-gpu from $CudaIndexUrl ..." -ForegroundColor Yellow
    & $VenvPython -m pip install paddlepaddle-gpu -i $CudaIndexUrl
    if ($LASTEXITCODE -ne 0) {
        throw "Failed to install paddlepaddle-gpu from $CudaIndexUrl"
    }
    $FilteredReq = Join-Path $env:TEMP ("ocr_paddle_gpu_req_" + [guid]::NewGuid().ToString("N") + ".txt")
    try {
        Get-Content -Path $RequirementsFile -Encoding UTF8 |
            Where-Object { $_ -notmatch "^\s*paddlepaddle\b" } |
            Set-Content -Path $FilteredReq -Encoding UTF8
        & $VenvPython -m pip install -r $FilteredReq
        if ($LASTEXITCODE -ne 0) {
            throw "Failed to install remaining OCR dependencies."
        }
    }
    finally {
        if (Test-Path $FilteredReq) {
            Remove-Item -Path $FilteredReq -Force -ErrorAction SilentlyContinue
        }
    }
}
else {
    Write-Host "[AutoDub M4] Installing CPU OCR dependencies from $RequirementsFile ..." -ForegroundColor Cyan
    & $VenvPython -m pip install -r $RequirementsFile
    if ($LASTEXITCODE -ne 0) {
        throw "Failed to install requirements from $RequirementsFile"
    }
}

Write-Host "[AutoDub M4] Verifying isolated venv imports & NDJSON shutdown handshake..." -ForegroundColor Cyan
& $VenvPython -c "import cv2, numpy, rapidfuzz, paddleocr; print('OCR_VENV_IMPORTS_OK')"
if ($LASTEXITCODE -ne 0) {
    throw "Isolated OCR venv import verification failed."
}

$ShutdownResult = '{"cmd":"shutdown"}' | & $VenvPython -u $WorkerScript
if ($LASTEXITCODE -ne 0) {
    throw "Worker NDJSON shutdown handshake failed with exit code $LASTEXITCODE."
}

Write-Host "[PASS] Isolated extensions/ocr_paddle/.venv is ready at $VenvPython" -ForegroundColor Green
