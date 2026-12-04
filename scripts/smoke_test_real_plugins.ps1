<#
.SYNOPSIS
    Smoke test co kiem soat cho tung plugin AI that tren Windows 10/11.
.DESCRIPTION
    Cho phep kiem tra roi tung plugin sau khi bo Gate loi da PASS:
      -Plugin faster_whisper | gemini | edge_tts | audio_separator | ocr_paddle | chrome_web
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)]
    [ValidateSet("faster_whisper", "gemini", "edge_tts", "audio_separator", "ocr_paddle", "chrome_web")]
    [string]$Plugin,

    [string]$VideoPath = "",
    [string]$AudioPath = "",
    [string]$SampleText = "Xin chao, day la ban kiem thu giong doc AutoDub Studio tren Windows.",
    [switch]$ManualLogin
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
$OutputEncoding = [System.Text.UTF8Encoding]::new($false)

$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
Set-Location $RepoRoot

$VenvPython = Join-Path $RepoRoot ".venv\Scripts\python.exe"
if (-not (Test-Path $VenvPython)) {
    Write-Host "[ERROR] Chua tim thay .venv. Hay chay .\scripts\windows_bootstrap.ps1 truoc." -ForegroundColor Red
    exit 1
}

$env:PYTHONUTF8 = "1"
$env:PYTHONIOENCODING = "utf-8"
$env:AUTODUB_EDITION = "personal"

$SmokeOutDir = Join-Path $RepoRoot "logs\smoke_tests\$Plugin"
New-Item -ItemType Directory -Path $SmokeOutDir -Force | Out-Null

function Ensure-FixtureMedia {
    $fixtureVideo = Join-Path $RepoRoot "tests\fixtures\sample_15s.mp4"
    if ($VideoPath -and (Test-Path $VideoPath)) {
        return (Resolve-Path $VideoPath).Path
    }
    if (-not (Test-Path $fixtureVideo)) {
        Write-Host "  Dang tao video fixture 15s tai $fixtureVideo..." -ForegroundColor Gray
        & $VenvPython -m tests.make_fixture_video --output $fixtureVideo
        if ($LASTEXITCODE -ne 0) {
            throw "Khong tao duoc video fixture (can FFmpeg trong PATH hoac runtime\bin\)."
        }
    }
    return (Resolve-Path $fixtureVideo).Path
}

Write-Host "============================================================" -ForegroundColor Cyan
Write-Host " AutoDub Studio - Real Plugin Smoke Test: $Plugin" -ForegroundColor Cyan
Write-Host " Output dir: $SmokeOutDir" -ForegroundColor Gray
Write-Host "============================================================" -ForegroundColor Cyan

switch ($Plugin) {
    "faster_whisper" {
        $video = Ensure-FixtureMedia
        $wavPath = if ($AudioPath -and (Test-Path $AudioPath)) {
            (Resolve-Path $AudioPath).Path
        } else {
            Join-Path $SmokeOutDir "sample.wav"
        }

        $pyCode = @"
import sys
from pathlib import Path
from engine.core.ffmpeg_utils import extract_audio_wav
from engine.plugins.asr_faster_whisper import FasterWhisperExtractor

video = Path(sys.argv[1])
wav = Path(sys.argv[2])
if not wav.is_file():
    extract_audio_wav(video, wav)

plugin = FasterWhisperExtractor()
hc = plugin.healthcheck()
print("Healthcheck:", hc.model_dump())
if not hc.ok:
    print('Cai dat: pip install -e ".[asr]"')
    sys.exit(2)

plugin.load("auto")
try:
    segs = plugin.extract(
        wav,
        language="en",
        options={"model": "tiny", "vad_filter": False},
    )
    print(f"OK: Extracted {len(segs)} segment(s).")
finally:
    plugin.unload()
"@
        $pyCode | & $VenvPython - $video $wavPath
        exit $LASTEXITCODE
    }

    "gemini" {
        if (-not $env:GEMINI_API_KEY) {
            Write-Host "[ERROR] Thieu bien moi truong GEMINI_API_KEY." -ForegroundColor Red
            Write-Host '  Thiet lap truoc: $env:GEMINI_API_KEY = "YOUR_KEY"' -ForegroundColor Yellow
            exit 2
        }
        $pyCode = @"
import sys
from engine.contracts.schemas import GlossaryDocument, Segment
from engine.plugins.trans_llm_api import LlmApiTranslator

plugin = LlmApiTranslator()
hc = plugin.healthcheck()
print("Healthcheck:", hc.model_dump())
if not hc.ok:
    print('Cai dat: pip install -e ".[translate]"')
    sys.exit(2)

plugin.load("cpu")
try:
    segs = [Segment(id=1, start_ms=0, end_ms=2500, src="Hello everyone, welcome back to the studio.")]
    glossary = GlossaryDocument(project_id="smoke_gemini")
    out = plugin.translate(
        segs,
        source_lang="en",
        target_lang="vi",
        glossary=glossary,
        options={"provider": "gemini", "batch_size": 1},
    )
    print("OK: Translated ->", out[0].tgt)
finally:
    plugin.unload()
"@
        $pyCode | & $VenvPython -
        exit $LASTEXITCODE
    }

    "edge_tts" {
        $outWav = Join-Path $SmokeOutDir "edge_smoke.wav"
        $pyCode = @"
import sys
from pathlib import Path
from engine.core.ffmpeg_utils import measure_wav_duration_ms
from engine.plugins.tts_edge import EdgeTTSPlugin

out_wav = Path(sys.argv[1])
text = sys.argv[2]
plugin = EdgeTTSPlugin()
hc = plugin.healthcheck()
print("Healthcheck:", hc.model_dump())
if not hc.ok:
    print('Cai dat: pip install -e ".[tts-edge]"')
    sys.exit(2)

plugin.load("cpu")
try:
    produced = plugin.synthesize(text, out_wav, voice_id="vi-VN-HoaiMyNeural", speed=1.0)
    dur_ms = measure_wav_duration_ms(produced)
    print(f"OK: Synthesized {produced} ({dur_ms} ms).")
finally:
    plugin.unload()
"@
        $pyCode | & $VenvPython - $outWav $SampleText
        exit $LASTEXITCODE
    }

    "audio_separator" {
        $video = Ensure-FixtureMedia
        $wavPath = if ($AudioPath -and (Test-Path $AudioPath)) {
            (Resolve-Path $AudioPath).Path
        } else {
            Join-Path $SmokeOutDir "input.wav"
        }
        $pyCode = @"
import sys
from pathlib import Path
from engine.core.ffmpeg_utils import extract_audio_wav
from engine.plugins.vocal_audio_separator.plugin import AudioSeparatorVocalSplitter

video = Path(sys.argv[1])
wav = Path(sys.argv[2])
out_dir = Path(sys.argv[3])
if not wav.is_file():
    extract_audio_wav(video, wav)

plugin = AudioSeparatorVocalSplitter()
hc = plugin.healthcheck()
print("Healthcheck:", hc.model_dump())
if not hc.ok:
    print('Cai dat: pip install -e ".[vocal]"')
    sys.exit(2)

plugin.load("auto")
try:
    result = plugin.separate(wav, out_dir, options={})
    print("OK: Separated tracks ->", result)
finally:
    plugin.unload()
"@
        $pyCode | & $VenvPython - $video $wavPath $SmokeOutDir
        exit $LASTEXITCODE
    }

    "ocr_paddle" {
        $paddleVenv = Join-Path $RepoRoot "extensions\ocr_paddle\.venv\Scripts\python.exe"
        if (-not (Test-Path $paddleVenv)) {
            Write-Host "[ERROR] Chua thay moi truong cach ly $paddleVenv." -ForegroundColor Red
            Write-Host "  Hay chay truoc: .\scripts\setup_ocr_paddle_venv.ps1" -ForegroundColor Yellow
            exit 2
        }
        $video = Ensure-FixtureMedia
        $pyCode = @"
import sys
from pathlib import Path
from engine.contracts.schemas import RoiBox
from engine.plugins.ocr_paddle import PaddleOcrExtractor

video = Path(sys.argv[1])
plugin = PaddleOcrExtractor()
hc = plugin.healthcheck()
print("Healthcheck:", hc.model_dump())
if not hc.ok:
    sys.exit(2)

plugin.load("auto")
try:
    rois = [RoiBox(x=40, y=1100, w=640, h=110, mode="ocr", label="bottom_sub")]
    segs = plugin.extract(
        video,
        language="en",
        roi_boxes=rois,
        options={"fps_sample": 3},
    )
    print(f"OK: PaddleOCR extracted {len(segs)} subtitle segment(s).")
    for seg in segs[:5]:
        print(f"  [{seg.start_ms}-{seg.end_ms}ms] {seg.src}")
finally:
    plugin.unload()
"@
        $pyCode | & $VenvPython - $video
        exit $LASTEXITCODE
    }

    "chrome_web" {
        $manualFlag = if ($ManualLogin) { "1" } else { "0" }
        $pyCode = @"
import sys
from engine.contracts.schemas import GlossaryDocument, Segment
from engine.plugins.trans_chrome_web.adapter import ChromeWebTranslator

manual_login = sys.argv[1] == "1"
plugin = ChromeWebTranslator()
hc = plugin.healthcheck()
print("Healthcheck:", hc.model_dump())
if not hc.ok:
    print("Cai dat: pip install patchright && patchright install chromium")
    sys.exit(2)

if manual_login:
    print("Dang mo trinh duyet Chromium persistent profile de dang nhap thu cong...")
    plugin.open_for_manual_login(profile_name="default", target_name="gemini")
    print("OK: Da dong phien dang nhap thu cong va luu profile.")
    sys.exit(0)

plugin.load("cpu")
try:
    segs = [Segment(id=1, start_ms=0, end_ms=2500, src="Good morning, this is a Chrome Web smoke test.")]
    glossary = GlossaryDocument(project_id="smoke_chrome_web")
    out = plugin.translate(
        segs,
        source_lang="en",
        target_lang="vi",
        glossary=glossary,
        options={"target_name": "gemini", "timeout_s": 90},
    )
    print("OK: ChromeWeb translated ->", out[0].tgt)
finally:
    plugin.unload()
"@
        $pyCode | & $VenvPython - $manualFlag
        exit $LASTEXITCODE
    }
}
