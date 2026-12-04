"""Runtime settings helpers: `.env.local` secrets, TTS voice catalog, Chrome profiles & config mapping.

All helpers in this module are pure standard library (zero heavy AI imports) and enforce:
  - Strict allowlisted environment keys for `runtime/.env.local` (never echoing secrets back).
  - Atomic UTF-8 file persistence with newline/control-character injection protection.
  - Strict path confinement for `runtime/chrome_profiles/`.
  - Deterministic mapping from Desktop UI project config options to stage `overrides`.
"""

from __future__ import annotations

import os
import re
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

DEFAULT_REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_RUNTIME_DIR = DEFAULT_REPO_ROOT / "runtime"
DEFAULT_ENV_LOCAL_PATH = DEFAULT_RUNTIME_DIR / ".env.local"
DEFAULT_CHROME_PROFILES_ROOT = DEFAULT_RUNTIME_DIR / "chrome_profiles"

ALLOWED_SECRET_KEYS: tuple[str, ...] = (
    "GEMINI_API_KEY",
    "OPENAI_API_KEY",
    "OPENAI_BASE_URL",
)
_SAFE_PROFILE_NAME_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
_CONTROL_CHAR_RE = re.compile(r"[\r\n\x00]")

_TTS_PLUGIN_ALIASES: dict[str, str] = {
    "tts.vieneu": "tts.vieneu_03b",
}

_EXTRACT_MODE_TO_ENGINE: dict[str, str] = {
    "asr": "asr.faster_whisper",
    "ocr": "ocr.paddle",
    "srt": "transcribe.srt",
}

_PIPELINE_MODE_TO_TRANSLATE_MODE: dict[str, str] = {
    "translate": "standard",
    "standard": "standard",
    "recap": "recap",
    "reaction": "reaction",
}


# ---------------------------------------------------------------------------
# Secrets Persistence (`runtime/.env.local`)
# ---------------------------------------------------------------------------


def _parse_env_file(env_path: Path) -> dict[str, str]:
    """Parse allowlisted `KEY=VALUE` lines from a UTF-8 `.env.local` file."""
    parsed: dict[str, str] = {}
    if not env_path.is_file():
        return parsed

    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        key = key.strip()
        if key not in ALLOWED_SECRET_KEYS:
            continue
        cleaned = val.strip()
        if (
            len(cleaned) >= 2
            and cleaned[0] == cleaned[-1]
            and cleaned[0] in {'"', "'"}
        ):
            cleaned = cleaned[1:-1]
        if cleaned:
            parsed[key] = cleaned
    return parsed


def _write_env_file_atomic(env_path: Path, values: dict[str, str]) -> None:
    """Persist allowlisted secrets atomically to UTF-8 `.env.local`."""
    env_path.parent.mkdir(parents=True, exist_ok=True)
    lines = [
        "# AutoDub Studio local API credentials (managed by Engine — do not commit).",
    ]
    for key in ALLOWED_SECRET_KEYS:
        val = values.get(key, "").strip()
        if val:
            lines.append(f"{key}={val}")

    tmp_path = env_path.parent / f".env.local.{uuid.uuid4().hex}.tmp"
    payload = "\n".join(lines) + "\n"
    try:
        tmp_path.write_text(payload, encoding="utf-8")
        try:
            os.chmod(tmp_path, 0o600)
        except OSError as chmod_err:
            # Windows ACLs do not support POSIX 0600 bitmasks uniformly.
            _ = chmod_err
        os.replace(tmp_path, env_path)
    finally:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError as cleanup_err:
                _ = cleanup_err


def load_local_secrets(env_path: Path | None = None) -> dict[str, bool]:
    """Load `runtime/.env.local` into process `os.environ` without overriding explicit env vars."""
    target = (env_path or DEFAULT_ENV_LOCAL_PATH).resolve()
    stored = _parse_env_file(target)
    for key, val in stored.items():
        if val and not os.environ.get(key):
            os.environ[key] = val
    if os.environ.get("OPENAI_BASE_URL") and not os.environ.get("AUTODUB_LLM_BASE_URL"):
        os.environ["AUTODUB_LLM_BASE_URL"] = os.environ["OPENAI_BASE_URL"]
    return get_secrets_status(env_path=target)


def get_secrets_status(env_path: Path | None = None) -> dict[str, bool]:
    """Return boolean presence flags for API credentials (NEVER returns raw secrets)."""
    target = (env_path or DEFAULT_ENV_LOCAL_PATH).resolve()
    stored = _parse_env_file(target)
    has_gemini = bool(
        (os.environ.get("GEMINI_API_KEY") or stored.get("GEMINI_API_KEY") or "").strip()
    )
    has_openai = bool(
        (os.environ.get("OPENAI_API_KEY") or stored.get("OPENAI_API_KEY") or "").strip()
    )
    has_base_url = bool(
        (
            os.environ.get("OPENAI_BASE_URL")
            or os.environ.get("AUTODUB_LLM_BASE_URL")
            or stored.get("OPENAI_BASE_URL")
            or ""
        ).strip()
    )
    return {
        "has_gemini_key": has_gemini,
        "has_openai_key": has_openai,
        "openai_base_url_set": has_base_url,
    }


def _validate_secret_value(field_name: str, value: str) -> str:
    """Reject control characters/newlines to prevent `.env` line injection."""
    if _CONTROL_CHAR_RE.search(value):
        raise ValueError(
            f"Invalid characters in '{field_name}': newlines and null bytes are forbidden."
        )
    cleaned = value.strip()
    if len(cleaned) > 1024:
        raise ValueError(f"'{field_name}' exceeds maximum allowed length (1024 chars).")
    return cleaned


def update_local_secrets(
    *,
    gemini_api_key: str | None = None,
    openai_api_key: str | None = None,
    openai_base_url: str | None = None,
    env_path: Path | None = None,
) -> dict[str, bool]:
    """Validate, atomically persist to `runtime/.env.local`, and apply to active `os.environ`."""
    target = (env_path or DEFAULT_ENV_LOCAL_PATH).resolve()
    current = _parse_env_file(target)

    updates: list[tuple[str, str | None]] = [
        ("GEMINI_API_KEY", gemini_api_key),
        ("OPENAI_API_KEY", openai_api_key),
        ("OPENAI_BASE_URL", openai_base_url),
    ]

    for env_key, incoming in updates:
        if incoming is None:
            continue
        cleaned = _validate_secret_value(env_key, incoming)
        if env_key == "OPENAI_BASE_URL" and cleaned:
            if not cleaned.startswith(("http://", "https://")):
                raise ValueError(
                    "OPENAI_BASE_URL must start with 'http://' or 'https://'."
                )
        if cleaned:
            current[env_key] = cleaned
            os.environ[env_key] = cleaned
            if env_key == "OPENAI_BASE_URL":
                os.environ["AUTODUB_LLM_BASE_URL"] = cleaned
        else:
            current.pop(env_key, None)
            os.environ.pop(env_key, None)
            if env_key == "OPENAI_BASE_URL":
                os.environ.pop("AUTODUB_LLM_BASE_URL", None)

    _write_env_file_atomic(target, current)
    return get_secrets_status(env_path=target)


# ---------------------------------------------------------------------------
# TTS Voice Catalog
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class TtsVoiceItem:
    """Metadata describing a selectable TTS voice."""

    id: str
    name: str
    lang: str
    gender: str
    plugin_id: str

    def to_dict(self) -> dict[str, str]:
        """Serialize to JSON-compatible dictionary."""
        return {
            "id": self.id,
            "name": self.name,
            "lang": self.lang,
            "gender": self.gender,
            "plugin_id": self.plugin_id,
        }


TTS_VOICE_CATALOG: tuple[TtsVoiceItem, ...] = (
    # tts.edge (Unofficial Edge-TTS — Personal Edition only)
    TtsVoiceItem("vi-VN-HoaiMyNeural", "Hoài My (Tiếng Việt - Nữ)", "vi", "female", "tts.edge"),
    TtsVoiceItem("vi-VN-NamMinhNeural", "Nam Minh (Tiếng Việt - Nam)", "vi", "male", "tts.edge"),
    TtsVoiceItem("en-US-AriaNeural", "Aria (English US - Female)", "en", "female", "tts.edge"),
    TtsVoiceItem("en-US-GuyNeural", "Guy (English US - Male)", "en", "male", "tts.edge"),
    TtsVoiceItem("en-US-JennyNeural", "Jenny (English US - Female)", "en", "female", "tts.edge"),
    TtsVoiceItem("en-GB-SoniaNeural", "Sonia (English UK - Female)", "en", "female", "tts.edge"),
    TtsVoiceItem("zh-CN-XiaoxiaoNeural", "Xiaoxiao (中文 - Female)", "zh", "female", "tts.edge"),
    TtsVoiceItem("zh-CN-YunxiNeural", "Yunxi (中文 - Male)", "zh", "male", "tts.edge"),
    TtsVoiceItem("ja-JP-NanamiNeural", "Nanami (日本語 - Female)", "ja", "female", "tts.edge"),
    TtsVoiceItem("ja-JP-KeitaNeural", "Keita (日本語 - Male)", "ja", "male", "tts.edge"),
    TtsVoiceItem("ko-KR-SunHiNeural", "Sun-Hi (한국어 - Female)", "ko", "female", "tts.edge"),
    TtsVoiceItem("ko-KR-InJoonNeural", "InJoon (한국어 - Male)", "ko", "male", "tts.edge"),
    # tts.supertonic_onnx (Offline ONNX TTS)
    TtsVoiceItem("vi_female_01", "Supertonic Việt Nữ 01", "vi", "female", "tts.supertonic_onnx"),
    TtsVoiceItem("vi_male_01", "Supertonic Việt Nam 01", "vi", "male", "tts.supertonic_onnx"),
    TtsVoiceItem("en_female_01", "Supertonic English Female 01", "en", "female", "tts.supertonic_onnx"),
    TtsVoiceItem("en_male_01", "Supertonic English Male 01", "en", "male", "tts.supertonic_onnx"),
    TtsVoiceItem("zh_female_01", "Supertonic 中文 Female 01", "zh", "female", "tts.supertonic_onnx"),
    TtsVoiceItem("ja_female_01", "Supertonic 日本語 Female 01", "ja", "female", "tts.supertonic_onnx"),
    TtsVoiceItem("ko_female_01", "Supertonic 한국어 Female 01", "ko", "female", "tts.supertonic_onnx"),
    # tts.vieneu_03b (VieNeu-TTS 0.3B — Personal Edition only, CC-BY-NC-4.0)
    TtsVoiceItem("vieneu_vi_female_north", "VieNeu Nữ Miền Bắc", "vi", "female", "tts.vieneu_03b"),
    TtsVoiceItem("vieneu_vi_male_north", "VieNeu Nam Miền Bắc", "vi", "male", "tts.vieneu_03b"),
    TtsVoiceItem("vieneu_vi_female_south", "VieNeu Nữ Miền Nam", "vi", "female", "tts.vieneu_03b"),
    TtsVoiceItem("vieneu_vi_male_south", "VieNeu Nam Miền Nam", "vi", "male", "tts.vieneu_03b"),
    TtsVoiceItem("vieneu_en_neutral", "VieNeu English Neutral", "en", "neutral", "tts.vieneu_03b"),
    # tts.dummy (Built-in offline CI sine-wave synthesizer)
    TtsVoiceItem("dummy_vi_default", "Dummy CI Voice (Tiếng Việt)", "vi", "neutral", "tts.dummy"),
    TtsVoiceItem("dummy_en_default", "Dummy CI Voice (English)", "en", "neutral", "tts.dummy"),
)


def normalize_tts_plugin_id(plugin_id: str) -> str:
    """Resolve supported TTS plugin aliases (e.g. `tts.vieneu` -> `tts.vieneu_03b`)."""
    cleaned = plugin_id.strip()
    return _TTS_PLUGIN_ALIASES.get(cleaned, cleaned)


def list_tts_voices(
    *,
    plugin_id: str | None = None,
    lang: str | None = None,
) -> list[dict[str, str]]:
    """Filter the built-in TTS voice catalog by optional plugin_id and language code."""
    normalized_plugin = normalize_tts_plugin_id(plugin_id) if plugin_id else None
    normalized_lang = lang.strip().lower().split("-")[0] if lang else None

    items: list[dict[str, str]] = []
    for voice in TTS_VOICE_CATALOG:
        if normalized_plugin and voice.plugin_id != normalized_plugin:
            continue
        if normalized_lang and voice.lang != normalized_lang:
            continue
        items.append(voice.to_dict())
    return items


# ---------------------------------------------------------------------------
# Chrome Persistent Profiles (`runtime/chrome_profiles/`)
# ---------------------------------------------------------------------------


def validate_chrome_profile_name(name: str) -> str:
    """Strictly validate a Chrome profile directory name against path traversal."""
    cleaned = name.strip()
    if not _SAFE_PROFILE_NAME_RE.match(cleaned):
        raise ValueError(
            f"Invalid Chrome profile name '{name}'. "
            "Use 1-64 ASCII letters, digits, underscores, or hyphens."
        )
    return cleaned


def resolve_chrome_profile_path(
    name: str,
    *,
    profiles_root: Path | None = None,
) -> Path:
    """Resolve and confine a Chrome profile path strictly inside `runtime/chrome_profiles/`."""
    safe_name = validate_chrome_profile_name(name)
    root = (profiles_root or DEFAULT_CHROME_PROFILES_ROOT).resolve()
    candidate = (root / safe_name).resolve()
    if not candidate.is_relative_to(root) or candidate == root:
        raise ValueError(f"Chrome profile path escapes allowed root '{root}'.")
    return candidate


def list_chrome_profiles(profiles_root: Path | None = None) -> list[dict[str, Any]]:
    """List existing persistent Chrome profiles inside `runtime/chrome_profiles/`."""
    root = (profiles_root or DEFAULT_CHROME_PROFILES_ROOT).resolve()
    if not root.is_dir():
        return []

    profiles: list[dict[str, Any]] = []
    for child in sorted(root.iterdir()):
        if not child.is_dir() or not _SAFE_PROFILE_NAME_RE.match(child.name):
            continue
        stat = child.stat()
        # Persistent Chromium profiles populate Default/ or Local State after first login/launch.
        has_session_data = (
            (child / "Default").is_dir()
            or (child / "Local State").is_file()
            or any(child.iterdir())
        )
        profiles.append(
            {
                "name": child.name,
                "path": str(child),
                "has_session_data": has_session_data,
                "updated_at": datetime.fromtimestamp(
                    stat.st_mtime, tz=timezone.utc
                ).isoformat(),
            }
        )
    return profiles


def create_chrome_profile(
    name: str,
    *,
    profiles_root: Path | None = None,
) -> dict[str, Any]:
    """Create a validated Chrome profile directory inside `runtime/chrome_profiles/`."""
    root = (profiles_root or DEFAULT_CHROME_PROFILES_ROOT).resolve()
    root.mkdir(parents=True, exist_ok=True)
    profile_dir = resolve_chrome_profile_path(name, profiles_root=root)
    already_exists = profile_dir.is_dir()
    profile_dir.mkdir(parents=True, exist_ok=True)
    stat = profile_dir.stat()
    return {
        "name": profile_dir.name,
        "path": str(profile_dir),
        "created": not already_exists,
        "has_session_data": (profile_dir / "Default").is_dir() or (profile_dir / "Local State").is_file(),
        "updated_at": datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc).isoformat(),
    }


# ---------------------------------------------------------------------------
# Project Config -> Stage Overrides Mapper
# ---------------------------------------------------------------------------


def build_config_overrides_patch(
    *,
    extract_mode: str | None = None,
    srt_path: str | None = None,
    pipeline_mode: str | None = None,
    recap_pov: str | None = None,
    translator_engine: str | None = None,
    translator_provider: str | None = None,
    chrome_profile: str | None = None,
    tts_engine: str | None = None,
    tts_voice: str | None = None,
    vocal_separation_enabled: bool | None = None,
    original_volume: float | None = None,
    bgm_volume: float | None = None,
    dub_volume: float | None = None,
    audio_ducking: bool | None = None,
) -> dict[str, Any]:
    """Translate flat Desktop UI project settings into nested stage `overrides`."""
    patch: dict[str, Any] = {}

    if extract_mode is not None:
        key = extract_mode.strip().lower()
        if key not in _EXTRACT_MODE_TO_ENGINE:
            raise ValueError(
                f"Invalid extract_mode '{extract_mode}'. Expected one of: asr, ocr, srt."
            )
        patch.setdefault("asr", {})["engine"] = _EXTRACT_MODE_TO_ENGINE[key]

    if srt_path is not None:
        cleaned_srt = srt_path.strip()
        patch.setdefault("asr", {})["srt_path"] = cleaned_srt or None

    if pipeline_mode is not None:
        key = pipeline_mode.strip().lower()
        if key not in _PIPELINE_MODE_TO_TRANSLATE_MODE:
            raise ValueError(
                f"Invalid pipeline_mode '{pipeline_mode}'. Expected one of: translate, recap, reaction."
            )
        patch.setdefault("translate", {})["mode"] = _PIPELINE_MODE_TO_TRANSLATE_MODE[key]

    if recap_pov is not None:
        pov = recap_pov.strip().lower()
        if pov not in {"first_person", "third_person"}:
            raise ValueError(
                f"Invalid recap_pov '{recap_pov}'. Expected 'first_person' or 'third_person'."
            )
        patch.setdefault("translate", {})["narrator_pov"] = pov

    if translator_engine is not None:
        cleaned_tr = translator_engine.strip()
        if cleaned_tr:
            if cleaned_tr in {"trans.gemini_api", "translate.gemini_api"}:
                patch.setdefault("translate", {})["engine"] = "translate.llm_api"
                patch.setdefault("translate", {})["provider"] = "gemini"
            elif cleaned_tr in {"trans.openai_compat", "translate.openai_compat"}:
                patch.setdefault("translate", {})["engine"] = "translate.llm_api"
                patch.setdefault("translate", {})["provider"] = "openai_compatible"
            elif cleaned_tr in {"trans.freellmapi", "translate.freellmapi"}:
                patch.setdefault("translate", {})["engine"] = "translate.llm_api"
                patch.setdefault("translate", {})["provider"] = "freellmapi"
            elif cleaned_tr == "trans.chrome_web":
                patch.setdefault("translate", {})["engine"] = "translate.chrome_web"
            else:
                patch.setdefault("translate", {})["engine"] = cleaned_tr

    if translator_provider is not None:
        cleaned_provider = translator_provider.strip().lower()
        if cleaned_provider:
            if cleaned_provider not in {
                "gemini",
                "openai",
                "openai_compatible",
                "deepseek",
                "ollama",
                "lmstudio",
                "freellmapi",
            }:
                raise ValueError(
                    f"Invalid translator_provider '{translator_provider}'. "
                    "Expected one of: gemini, openai_compatible, freellmapi."
                )
            patch.setdefault("translate", {})["provider"] = cleaned_provider

    if chrome_profile is not None:
        safe_profile = validate_chrome_profile_name(chrome_profile)
        patch.setdefault("translate", {})["profile_name"] = safe_profile
        patch.setdefault("translate", {})["chrome_profile"] = safe_profile

    if tts_engine is not None:
        cleaned_tts = normalize_tts_plugin_id(tts_engine)
        if cleaned_tts:
            patch.setdefault("tts", {})["engine"] = cleaned_tts

    if tts_voice is not None:
        cleaned_voice = tts_voice.strip()
        patch.setdefault("tts", {})["default_voice"] = cleaned_voice or None

    if vocal_separation_enabled is not None:
        patch.setdefault("separate", {})["enabled"] = bool(vocal_separation_enabled)

    if original_volume is not None:
        patch.setdefault("compose", {})["original_volume"] = max(
            0.0, min(2.0, float(original_volume))
        )

    if bgm_volume is not None:
        patch.setdefault("compose", {})["bgm_volume"] = max(
            0.0, min(2.0, float(bgm_volume))
        )

    if dub_volume is not None:
        patch.setdefault("compose", {})["dub_volume"] = max(
            0.0, min(2.0, float(dub_volume))
        )

    if audio_ducking is not None:
        patch.setdefault("compose", {})["audio_ducking"] = bool(audio_ducking)

    return patch
