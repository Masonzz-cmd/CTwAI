"""Verification Gate M0 test suite.

Validates:
  1. Hardware profile listing, loading, VRAM recommendation, and non-mutating deep_merge.
  2. Pydantic v2 data contracts with strict integer millisecond enforcement.
  3. BasePlugin + 5 adapter contracts (Extractor, Translator, TTSEngine, VocalSplitter, HardsubCleaner).
  4. Atomic JSON persistence with UTF-8 Vietnamese text and zero lingering .tmp files.
  5. 2-lock commercial edition gate (LicenseError) + lazy AST discovery with find_spec.
  6. Compliance ledger schema and required legal warnings (pyVideoTrans, VieNeu-TTS, F5-TTS,
     ProPainter, edge-tts, FFmpeg LGPL/GPL).
  7. Hardware probe FFmpeg detection, encoder selection, and commercial libx264 exclusion.
  8. 720x1280 fixture video creation and ffprobe stream verification.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from engine.contracts.plugin_base import (
    BasePlugin,
    Extractor,
    HardsubCleaner,
    HealthcheckResult,
    PluginKind,
    PluginMetadata,
    TTSEngine,
    Translator,
    VocalSplitter,
)
from engine.contracts.plugin_registry import (
    LicenseError,
    PluginRegistry,
)
from engine.contracts.schemas import (
    Edition,
    GlossaryDocument,
    GlossaryEntry,
    LicenseRecord,
    PipelineState,
    ProfileName,
    ProjectConfig,
    RoiBox,
    Segment,
    SegmentFlag,
    SegmentsDocument,
    StageState,
    StageStatus,
    TimelineCut,
)
from engine.core.config import (
    deep_merge,
    get_edition,
    list_profiles,
    load_profile,
    recommend_profile_name,
    resolve_project_config,
)
from engine.core.hardware_probe import (
    get_encoder_quality_args,
    probe_hardware,
)
from engine.storage.project_store import ProjectStore, atomic_write_text
from tests.make_fixture_video import generate_fixture_video

REPO_ROOT = Path(__file__).resolve().parents[1]
COMPLIANCE_PATH = REPO_ROOT / "compliance" / "third_party_licenses.json"


class _EchoTranslatorMock(Translator):
    """Minimal Translator adapter verifying BasePlugin lifecycle and 2-lock gating."""

    metadata = PluginMetadata(
        plugin_id="translate.echo",
        name="Echo Mock Translator (CI)",
        kind=PluginKind.TRANSLATOR,
        code_license_spdx="MIT",
        weights_license_spdx="N/A",
        commercial_ok=True,
        license_verified=True,
        required_packages=[],
    )

    def healthcheck(self) -> HealthcheckResult:
        missing = self.find_missing_packages()
        return HealthcheckResult(
            ok=len(missing) == 0,
            plugin_id=self.metadata.plugin_id,
            detail="ready" if not missing else "missing packages",
            missing_packages=missing,
        )

    def load(self, device: str = "cpu") -> None:
        self._device = device
        self._loaded = True

    def unload(self) -> None:
        self._loaded = False
        self._device = None

    def translate(
        self,
        segments: list[Segment],
        *,
        source_lang: str,
        target_lang: str,
        glossary: list[GlossaryEntry] | None = None,
        options: dict[str, Any] | None = None,
    ) -> list[Segment]:
        return [
            seg.model_copy(update={"tgt": f"[{target_lang}] {seg.src}"})
            for seg in segments
        ]


def test_profiles_list_load_and_deep_merge_preserves_base() -> None:
    """list_profiles, load_profile, and non-mutating deep_merge behave deterministically."""
    available = list_profiles()
    assert available == ["balanced", "light", "power"]

    for name in (ProfileName.LIGHT, ProfileName.BALANCED, ProfileName.POWER):
        profile = load_profile(name)
        assert profile["name"] == name.value
        assert "engine" in profile["asr"]
        assert "engine" in profile["translate"]
        assert "engine" in profile["tts"]

    base = load_profile(ProfileName.LIGHT)
    snapshot = json.dumps(base, sort_keys=True)
    overrides = {
        "translate": {"engine": "translate.echo"},
        "tts": {"engine": "tts.dummy"},
        "compose": {"burn_subtitles": False},
    }
    merged = deep_merge(base, overrides)

    assert merged["translate"]["engine"] == "translate.echo"
    assert merged["translate"]["two_pass"] is True
    assert merged["tts"]["engine"] == "tts.dummy"
    assert merged["compose"]["burn_subtitles"] is False
    assert json.dumps(base, sort_keys=True) == snapshot

    resolved = resolve_project_config("balanced", {"translate": {"batch_size": 8}})
    assert resolved["translate"]["batch_size"] == 8
    assert resolved["translate"]["two_pass"] is True


def test_vram_profile_recommendation_thresholds() -> None:
    """VRAM mapping strictly matches MASTER.md: <6 light, 6-12 balanced, >=12 power."""
    assert recommend_profile_name(None) is ProfileName.LIGHT
    assert recommend_profile_name(0.0) is ProfileName.LIGHT
    assert recommend_profile_name(5.9) is ProfileName.LIGHT
    assert recommend_profile_name(6.0) is ProfileName.BALANCED
    assert recommend_profile_name(8.0) is ProfileName.BALANCED
    assert recommend_profile_name(11.99) is ProfileName.BALANCED
    assert recommend_profile_name(12.0) is ProfileName.POWER
    assert recommend_profile_name(24.0) is ProfileName.POWER


def test_schemas_enforce_strict_int_milliseconds() -> None:
    """Timestamps must be strict int milliseconds; floats, bools, and inverted ranges fail."""
    seg = Segment(
        id=1,
        start_ms=1000,
        end_ms=3500,
        overflow_ms=250,
        src="Hello world",
        tgt="Xin chào thế giới",
        flags=[SegmentFlag.NEEDS_REWRITE],
    )
    assert seg.duration_ms == 2500
    assert seg.overflow_ms == 250

    with pytest.raises(ValidationError):
        Segment(id=2, start_ms=1.5, end_ms=3000)  # type: ignore[arg-type]

    with pytest.raises(ValidationError):
        Segment(id=3, start_ms=True, end_ms=3000)  # type: ignore[arg-type]

    with pytest.raises(ValidationError):
        Segment(id=4, start_ms=4000, end_ms=4000)

    with pytest.raises(ValidationError):
        Segment(id=5, start_ms=0, end_ms=1000, overflow_ms=0.5)  # type: ignore[arg-type]

    with pytest.raises(ValidationError):
        TimelineCut(start_ms=5000, end_ms=4999)

    roi = RoiBox(x=100, y=580, w=520, h=96, label="hardsub", mode="clean")
    assert roi.w == 520


def test_adapter_hierarchy_covers_all_five_groups() -> None:
    """Verify BasePlugin and all 5 required adapter abstract base classes exist."""
    for adapter_cls in (Extractor, Translator, TTSEngine, VocalSplitter, HardsubCleaner):
        assert issubclass(adapter_cls, BasePlugin)

    echo = _EchoTranslatorMock()
    translated = echo.translate(
        [Segment(id=1, start_ms=0, end_ms=1500, src="Hello")],
        source_lang="en",
        target_lang="vi",
    )
    assert translated[0].tgt == "[vi] Hello"


def test_atomic_project_store_utf8_and_no_tmp_leak(tmp_path: Path) -> None:
    """ProjectStore persists UTF-8 Vietnamese JSON atomically with zero lingering .tmp files."""
    store = ProjectStore(tmp_path / "workspaces")
    project = ProjectConfig(
        project_id="demo_vn_01",
        name="Dự án Lồng Tiếng Tiếng Việt",
        source_video=r"C:\Users\Test\Thư mục (mới) #1\Phim Tập 1.mp4",
        profile=ProfileName.BALANCED,
        overrides={"review": {"enabled": True}},
        roi_boxes=[RoiBox(x=40, y=1100, w=640, h=110)],
        timeline_cuts=[TimelineCut(start_ms=0, end_ms=1500, action="cut")],
    )
    proj_dir = store.init_workspace(project)

    assert (proj_dir / "cache" / "04_tts").is_dir()
    assert (proj_dir / "cache" / "05_clean").is_dir()
    assert (proj_dir / "exports").is_dir()

    loaded_proj = store.load_project("demo_vn_01")
    assert loaded_proj.name == "Dự án Lồng Tiếng Tiếng Việt"
    assert loaded_proj.source_video == r"C:\Users\Test\Thư mục (mới) #1\Phim Tập 1.mp4"

    segments_doc = SegmentsDocument(
        project_id="demo_vn_01",
        segments=[
            Segment(
                id=1,
                start_ms=0,
                end_ms=2400,
                src="Welcome to AutoDub Studio",
                tgt="Chào mừng đến với AutoDub Studio",
                flags=[SegmentFlag.MANUAL_EDITED],
            )
        ],
    )
    store.save_segments(segments_doc)
    reloaded_segs = store.load_segments("demo_vn_01")
    assert reloaded_segs.segments[0].tgt == "Chào mừng đến với AutoDub Studio"

    state = PipelineState(
        project_id="demo_vn_01",
        review_approved=False,
        stages={
            "ingest": StageState(
                stage="ingest",
                version=1,
                status=StageStatus.DONE,
                fingerprint="abc123",
            )
        },
    )
    store.save_state(state)
    assert store.load_state("demo_vn_01").stages["ingest"].status is StageStatus.DONE

    glossary = GlossaryDocument(
        project_id="demo_vn_01",
        entries=[GlossaryEntry(source="AutoDub", target="AutoDub Studio")],
    )
    store.save_glossary(glossary)
    assert store.load_glossary("demo_vn_01").entries[0].target == "AutoDub Studio"

    assert list(proj_dir.rglob("*.tmp")) == []

    sample_file = proj_dir / "utf8_check.txt"
    atomic_write_text(sample_file, "Tiếng Việt chuẩn UTF-8\n")
    assert sample_file.read_text(encoding="utf-8") == "Tiếng Việt chuẩn UTF-8\n"


def test_two_lock_commercial_gate_and_lazy_discovery(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """AUTODUB_EDITION=commercial throws LicenseError when license_verified=False or commercial_ok=False."""
    registry = PluginRegistry(compliance_path=COMPLIANCE_PATH)

    # 1. First-party verified plugin passes in commercial mode
    registry.register_lazy(_EchoTranslatorMock.metadata, factory=_EchoTranslatorMock)
    monkeypatch.setenv("AUTODUB_EDITION", "commercial")
    commercial_instance = registry.get_plugin("translate.echo")
    assert commercial_instance.healthcheck().ok is True
    commercial_instance.load("cpu")
    assert commercial_instance.is_loaded is True
    commercial_instance.unload()
    assert commercial_instance.is_loaded is False

    # 2. Third-party plugin with commercial_ok=True & license_verified=False MUST raise LicenseError
    unverified_meta = PluginMetadata(
        plugin_id="asr.faster_whisper",
        name="Faster-Whisper",
        kind=PluginKind.EXTRACTOR,
        code_license_spdx="MIT",
        weights_license_spdx="MIT",
        commercial_ok=True,
        license_verified=False,
        required_packages=["nonexistent_heavy_ai_pkg_xyz"],
    )
    registry.register_lazy(unverified_meta, factory=_EchoTranslatorMock)
    with pytest.raises(LicenseError, match="license_verified=False"):
        registry.get_plugin("asr.faster_whisper")

    # Even if plugin metadata claims license_verified=True, ledger still blocks it
    escalated_meta = unverified_meta.model_copy(update={"license_verified": True})
    registry.register_lazy(escalated_meta, factory=_EchoTranslatorMock)
    with pytest.raises(LicenseError, match="license_verified=False"):
        registry.get_plugin("asr.faster_whisper")

    # Personal edition permits unverified third-party plugins
    assert registry.get_plugin("asr.faster_whisper", edition=Edition.PERSONAL) is not None

    # 3. Non-commercial plugin (tts.edge) raises LicenseError in commercial mode
    edge_meta = PluginMetadata(
        plugin_id="tts.edge",
        name="Edge TTS",
        kind=PluginKind.TTS,
        code_license_spdx="LGPL-3.0-or-later",
        weights_license_spdx="Proprietary-Unofficial",
        commercial_ok=False,
        license_verified=False,
    )
    registry.register_lazy(edge_meta, factory=_EchoTranslatorMock)
    with pytest.raises(LicenseError, match="commercial_ok=False"):
        registry.get_plugin("tts.edge")

    # 4. Prohibited reference (pyVideoTrans GPL-3.0) cannot be registered at all
    pyvt_meta = PluginMetadata(
        plugin_id="reference.pyvideotrans",
        name="pyVideoTrans",
        kind=PluginKind.TRANSLATOR,
        code_license_spdx="GPL-3.0-only",
        weights_license_spdx="N/A",
        commercial_ok=False,
        license_verified=False,
    )
    with pytest.raises(LicenseError, match="prohibited_reference"):
        registry.register_lazy(pyvt_meta, factory=_EchoTranslatorMock)

    # 5. Lazy AST discovery does not crash when heavy AI libraries are missing
    fake_plugins_dir = tmp_path / "plugins"
    fake_plugins_dir.mkdir()
    (fake_plugins_dir / "lazy_heavy_plugin.py").write_text(
        "\n".join(
            [
                "import nonexistent_heavy_ai_runtime_99999  # noqa: F401",
                "PLUGIN_MANIFEST = {",
                "    'class_name': 'HeavyPlugin',",
                "    'metadata': {",
                "        'plugin_id': 'tts.supertonic_onnx',",
                "        'name': 'Supertonic ONNX',",
                "        'kind': 'tts',",
                "        'code_license_spdx': 'MIT',",
                "        'weights_license_spdx': 'MIT',",
                "        'commercial_ok': True,",
                "        'license_verified': False,",
                "        'required_packages': ['nonexistent_heavy_ai_runtime_99999'],",
                "    },",
                "}",
            ]
        ),
        encoding="utf-8",
    )
    discovered = registry.discover_plugin_manifests(fake_plugins_dir)
    assert discovered == ["tts.supertonic_onnx"]
    listed = dict(
        (meta.plugin_id, decision)
        for meta, decision in registry.list_plugins(
            edition=Edition.PERSONAL, include_blocked=True
        )
    )
    assert "nonexistent_heavy_ai_runtime_99999" in listed["tts.supertonic_onnx"].missing_packages


def test_compliance_ledger_warnings_and_default_safe_locks() -> None:
    """Validate all mandatory Skill 06 legal warnings and default license_verified flags."""
    raw = json.loads(COMPLIANCE_PATH.read_text(encoding="utf-8"))
    records = {
        entry["plugin_id"]: LicenseRecord.model_validate(entry)
        for entry in raw["entries"]
    }

    # Only first-party zero-external-dep plugins default to license_verified=True
    for first_party_id in ("transcribe.srt", "translate.echo", "tts.dummy"):
        assert records[first_party_id].commercial_ok is True
        assert records[first_party_id].license_verified is True

    # Mandatory legal warnings per Skill 06 section 1
    assert records["reference.pyvideotrans"].code_license_spdx == "GPL-3.0-only"
    assert records["reference.pyvideotrans"].commercial_ok is False
    assert "GPL-3.0" in records["reference.pyvideotrans"].warning

    assert records["tts.vieneu_03b"].weights_license_spdx == "CC-BY-NC-4.0"
    assert records["tts.vieneu_03b"].commercial_ok is False
    assert records["tts.vieneu_v2_turbo"].license_verified is False

    assert records["tts.f5_clone"].code_license_spdx == "MIT"
    assert records["tts.f5_clone"].weights_license_spdx == "CC-BY-NC-4.0"
    assert records["tts.f5_clone"].commercial_ok is False

    assert records["cleaner.propainter"].code_license_spdx == "NTU-S-Lab-1.0-NC"
    assert records["cleaner.propainter"].commercial_ok is False

    assert records["tts.edge"].commercial_ok is False
    assert records["translate.chrome_web"].commercial_ok is False
    assert records["runtime.ffmpeg_gpl"].commercial_ok is False
    assert records["runtime.ffmpeg_lgpl"].commercial_ok is True
    assert records["runtime.ffmpeg_lgpl"].license_verified is False

    # All third-party plugins default to license_verified == False
    for third_party_id in (
        "asr.faster_whisper",
        "translate.llm_api",
        "tts.supertonic_onnx",
        "vocal.audio_separator",
        "inpaint.ffmpeg",
        "ocr.paddle",
        "cleaner.vsr_inpaint",
    ):
        assert records[third_party_id].license_verified is False


def test_edition_env_parsing(monkeypatch: pytest.MonkeyPatch) -> None:
    """AUTODUB_EDITION accepts personal/commercial and rejects invalid values."""
    monkeypatch.delenv("AUTODUB_EDITION", raising=False)
    assert get_edition() is Edition.PERSONAL
    monkeypatch.setenv("AUTODUB_EDITION", "commercial")
    assert get_edition() is Edition.COMMERCIAL
    monkeypatch.setenv("AUTODUB_EDITION", "invalid_edition")
    with pytest.raises(ValueError):
        get_edition()


def test_hardware_probe_and_fixture_video_generation(tmp_path: Path) -> None:
    """Hardware probe detects FFmpeg, blocks libx264 in commercial, and creates 720x1280 clip."""
    for enc in ("h264_nvenc", "h264_qsv", "h264_amf", "libopenh264", "libx264"):
        args = get_encoder_quality_args(enc, quality="balanced")
        assert len(args) >= 2

    personal_report = probe_hardware(edition=Edition.PERSONAL, verify_encoders=True)
    assert personal_report.ffmpeg_path is not None
    assert personal_report.ffprobe_path is not None
    assert personal_report.selected_encoder is not None

    commercial_report = probe_hardware(edition=Edition.COMMERCIAL, verify_encoders=True)
    assert commercial_report.selected_encoder != "libx264"
    assert all(not enc.gpl_only for enc in commercial_report.encoders)

    fixture_out = tmp_path / "fixture_3s.mp4"
    created = generate_fixture_video(
        fixture_out,
        duration_seconds=3,
        edition=Edition.PERSONAL,
    )
    assert created.is_file() and created.stat().st_size > 1024

    probe_kwargs: dict[str, Any] = {
        "capture_output": True,
        "text": True,
        "encoding": "utf-8",
        "errors": "replace",
        "timeout": 10.0,
    }
    if sys.platform == "win32":
        probe_kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)

    ffprobe_res = subprocess.run(
        [
            personal_report.ffprobe_path,
            "-v",
            "error",
            "-show_entries",
            "stream=codec_type,width,height",
            "-of",
            "json",
            str(created),
        ],
        shell=False,
        **probe_kwargs,
    )
    assert ffprobe_res.returncode == 0
    streams = json.loads(ffprobe_res.stdout).get("streams", [])
    codec_types = {stream["codec_type"] for stream in streams}
    assert "video" in codec_types and "audio" in codec_types
    video_stream = next(stream for stream in streams if stream["codec_type"] == "video")
    assert video_stream["width"] == 720 and video_stream["height"] == 1280
