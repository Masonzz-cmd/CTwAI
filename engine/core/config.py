"""Configuration resolution, profile listing/loading, deep_merge, and edition parsing."""

from __future__ import annotations

import copy
import json
import os
from pathlib import Path
from typing import Any

from engine.contracts.schemas import Edition, ProfileName

DEFAULT_PROFILES_DIR = Path(__file__).resolve().parents[1] / "profiles"


def deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    """Recursively merge override into base without mutating either input dict."""
    merged: dict[str, Any] = copy.deepcopy(base)
    for key, override_value in override.items():
        base_value = merged.get(key)
        if isinstance(base_value, dict) and isinstance(override_value, dict):
            merged[key] = deep_merge(base_value, override_value)
        else:
            merged[key] = copy.deepcopy(override_value)
    return merged


def recommend_profile_name(vram_gb: float | None) -> ProfileName:
    """Map detected GPU VRAM in GB to the standard hardware profile tier.

    Rules from MASTER.md section 2.4:
      - < 6 GB (or no GPU) -> light
      - 6 GB <= VRAM < 12 GB -> balanced
      - >= 12 GB -> power
    """
    if vram_gb is None or vram_gb < 6.0:
        return ProfileName.LIGHT
    if vram_gb < 12.0:
        return ProfileName.BALANCED
    return ProfileName.POWER


def get_edition(env_value: str | None = None) -> Edition:
    """Parse AUTODUB_EDITION environment variable ('personal' or 'commercial')."""
    raw = env_value if env_value is not None else os.environ.get("AUTODUB_EDITION", "personal")
    normalized = raw.strip().lower()
    if normalized == Edition.PERSONAL.value:
        return Edition.PERSONAL
    if normalized == Edition.COMMERCIAL.value:
        return Edition.COMMERCIAL
    raise ValueError(
        f"Invalid AUTODUB_EDITION='{raw}'. Expected 'personal' or 'commercial'."
    )


def list_profiles(profiles_dir: Path | None = None) -> list[str]:
    """Return sorted profile names available inside engine/profiles/."""
    directory = profiles_dir or DEFAULT_PROFILES_DIR
    if not directory.exists():
        return []
    return sorted(path.stem for path in directory.glob("*.json") if path.is_file())


def load_profile(
    profile_name: ProfileName | str,
    profiles_dir: Path | None = None,
) -> dict[str, Any]:
    """Load a hardware profile JSON file from engine/profiles/ using UTF-8."""
    resolved_enum = (
        profile_name
        if isinstance(profile_name, ProfileName)
        else ProfileName(profile_name.strip().lower())
    )
    directory = profiles_dir or DEFAULT_PROFILES_DIR
    profile_path = directory / f"{resolved_enum.value}.json"
    if not profile_path.exists():
        raise FileNotFoundError(f"Hardware profile not found: {profile_path}")
    return json.loads(profile_path.read_text(encoding="utf-8"))


def resolve_project_config(
    profile_name: ProfileName | str,
    overrides: dict[str, Any] | None = None,
    profiles_dir: Path | None = None,
) -> dict[str, Any]:
    """Load the named hardware profile and apply project-level overrides via deep_merge."""
    base_profile = load_profile(profile_name, profiles_dir=profiles_dir)
    if not overrides:
        return base_profile
    return deep_merge(base_profile, overrides)
