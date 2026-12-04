<#
.SYNOPSIS
    Chay tuan tu toan bo bo kiem chung (Verification Gates) tren Windows 10/11.
.DESCRIPTION
    Chay tu nhe den nang:
      1. test_m0_contracts.py
      2. test_align.py
      3. test_pipeline_e2e.py
      4. test_queue.py
      5. test_m4_offline_and_vram.py
      6. test_acceptance_suite.py
      7. check_compliance.py --edition personal
      8. check_compliance.py --edition commercial
    Ghi day du log UTF-8 ra logs\windows_gate_report.txt va in bang tong hop PASS/FAIL.
#>
[CmdletBinding()]
param(
    [switch]$StrictCommercial
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Continue"
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
$OutputEncoding = [System.Text.UTF8Encoding]::new($false)

$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
Set-Location $RepoRoot

$VenvPython = Join-Path $RepoRoot ".venv\Scripts\python.exe"
if (-not (Test-Path $VenvPython)) {
    Write-Host "[ERROR] Chua tim thay .venv\Scripts\python.exe. Hay chay .\scripts\windows_bootstrap.ps1 truoc." -ForegroundColor Red
    exit 1
}

$env:PYTHONUTF8 = "1"
$env:PYTHONIOENCODING = "utf-8"

$LogsDir = Join-Path $RepoRoot "logs"
if (-not (Test-Path $LogsDir)) {
    New-Item -ItemType Directory -Path $LogsDir -Force | Out-Null
}
$ReportPath = Join-Path $LogsDir "windows_gate_report.txt"

$Header = @"
========================================================================
AutoDub Studio v2 - Windows 10/11 Gate Verification Report
Timestamp : $(Get-Date -Format "yyyy-MM-dd HH:mm:ss zzz")
Repo Root : $RepoRoot
Python    : $VenvPython
========================================================================
"@
[System.IO.File]::WriteAllText($ReportPath, $Header + "`r`n", [System.Text.UTF8Encoding]::new($false))

$Gates = @(
    @{ Name = "M0 Contracts & Hardware";       Args = @("-m", "pytest", "-v", "tests/test_m0_contracts.py");               Required = $true  },
    @{ Name = "M1 Sync & FFmpeg Align";        Args = @("-m", "pytest", "-v", "tests/test_align.py");                      Required = $true  },
    @{ Name = "M1/M2 Pipeline E2E";            Args = @("-m", "pytest", "-v", "tests/test_pipeline_e2e.py");               Required = $true  },
    @{ Name = "M2 SQLite Queue & CrashRec";    Args = @("-m", "pytest", "-v", "tests/test_queue.py");                      Required = $true  },
    @{ Name = "M4 Offline Workers & VRAM";     Args = @("-m", "pytest", "-v", "tests/test_m4_offline_and_vram.py");        Required = $true  },
    @{ Name = "M5 Acceptance Suite";           Args = @("-m", "pytest", "-v", "tests/test_acceptance_suite.py");           Required = $true  },
    @{ Name = "Compliance (personal)";         Args = @("scripts/check_compliance.py", "--edition", "personal");           Required = $true  },
    @{ Name = "Compliance (commercial)";       Args = @("scripts/check_compliance.py", "--edition", "commercial");         Required = [bool]$StrictCommercial }
)

$Results = New-Object System.Collections.Generic.List[object]

foreach ($gate in $Gates) {
    $name = $gate.Name
    $cmdArgs = $gate.Args
    $cmdDisplay = ".venv\Scripts\python.exe " + ($cmdArgs -join " ")

    Write-Host ""
    Write-Host ">>> [$name] $cmdDisplay" -ForegroundColor Cyan

    $sw = [System.Diagnostics.Stopwatch]::StartNew()
    $outputLines = & $VenvPython @cmdArgs 2>&1
    $exitCode = $LASTEXITCODE
    $sw.Stop()

    $outputText = ($outputLines | ForEach-Object { $_.ToString() }) -join "`r`n"
    Write-Host $outputText

    $status = if ($exitCode -eq 0) { "PASS" } else { "FAIL" }
    $note = ""
    if ($name -eq "Compliance (commercial)" -and $exitCode -ne 0 -and -not $StrictCommercial) {
        $note = "Mac dinh chan plugin/model chua xac minh ban quyen & SHA-256 (dung -StrictCommercial de ep FAIL tong)"
    }

    $section = @"

------------------------------------------------------------------------
GATE    : $name
COMMAND : $cmdDisplay
EXIT    : $exitCode ($status)
DURATION: $([Math]::Round($sw.Elapsed.TotalSeconds, 2))s
NOTE    : $note
------------------------------------------------------------------------
$outputText
"@
    [System.IO.File]::AppendAllText($ReportPath, $section + "`r`n", [System.Text.UTF8Encoding]::new($false))

    $Results.Add([PSCustomObject]@{
        Gate       = $name
        Status     = $status
        ExitCode   = $exitCode
        DurationS  = [Math]::Round($sw.Elapsed.TotalSeconds, 2)
        Required   = $gate.Required
        Note       = $note
    })
}

# In bang tong hop
Write-Host ""
Write-Host "========================================================================" -ForegroundColor White
Write-Host " TONG HOP KET QUA VERIFICATION GATES (WINDOWS)" -ForegroundColor White
Write-Host "========================================================================" -ForegroundColor White

$SummaryLines = New-Object System.Collections.Generic.List[string]
$SummaryLines.Add("")
$SummaryLines.Add("========================================================================")
$SummaryLines.Add("SUMMARY TABLE")
$SummaryLines.Add("========================================================================")

$RequiredFailed = 0
foreach ($row in $Results) {
    $color = if ($row.Status -eq "PASS") {
        "Green"
    } elseif (-not $row.Required) {
        "Yellow"
    } else {
        "Red"
    }
    $line = ("  [{0,-4}] {1,-30} | exit={2,-2} | {3,6}s" -f $row.Status, $row.Gate, $row.ExitCode, $row.DurationS)
    if ($row.Note) {
        $line = "$line | $($row.Note)"
    }
    Write-Host $line -ForegroundColor $color
    $SummaryLines.Add($line)

    if ($row.Required -and $row.ExitCode -ne 0) {
        $RequiredFailed += 1
    }
}

[System.IO.File]::AppendAllText($ReportPath, ($SummaryLines -join "`r`n") + "`r`n", [System.Text.UTF8Encoding]::new($false))

Write-Host ""
Write-Host "Bao cao day du da luu tai: $ReportPath" -ForegroundColor Gray

if ($RequiredFailed -gt 0) {
    Write-Host "KET LUAN: CO $RequiredFailed GATE BAT BUOC BI FAIL." -ForegroundColor Red
    exit 1
}

Write-Host "KET LUAN: TOAN BO GATE LOI DA PASS." -ForegroundColor Green
exit 0
