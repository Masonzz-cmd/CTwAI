"""Resilient Chrome persistent-profile translator plugin (Personal Edition ONLY)."""

from __future__ import annotations

from engine.plugins.trans_chrome_web.adapter import (
    DEFAULT_BATCH_TIMEOUT_S,
    DEFAULT_PROFILES_ROOT,
    DEFAULT_SELECTORS_PATH,
    MAX_TABS_PER_PROFILE,
    PLUGIN_MANIFEST,
    ChromeWebTranslator,
    SelectorConfig,
    load_selectors,
    resolve_profile_dir,
    update_selectors_from_url,
)

__all__ = [
    "ChromeWebTranslator",
    "DEFAULT_BATCH_TIMEOUT_S",
    "DEFAULT_PROFILES_ROOT",
    "DEFAULT_SELECTORS_PATH",
    "MAX_TABS_PER_PROFILE",
    "PLUGIN_MANIFEST",
    "SelectorConfig",
    "load_selectors",
    "resolve_profile_dir",
    "update_selectors_from_url",
]
