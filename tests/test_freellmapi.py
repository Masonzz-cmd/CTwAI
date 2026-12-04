"""Offline unit tests for FreeLLMAPI multi-provider fallback chain in LlmApiTranslator."""

from __future__ import annotations

import json
from typing import Any

from engine.contracts.schemas import Segment
from engine.core.runtime_settings import build_config_overrides_patch
from engine.plugins.trans_llm_api import FreeLlmApiFallbackAdapter, LlmApiTranslator


class _Http429Error(RuntimeError):
    status_code = 429


def test_freellmapi_failover_on_429_and_timeout_preserves_explicit_ids() -> None:
    """Provider 'freellmapi' must fail over on HTTP 429 and TimeoutError while preserving seg IDs."""
    called: list[str] = []
    fake_now = [100.0]

    def fake_caller(
        endpoint: dict[str, Any],
        _system: str,
        user_prompt: str,
        _temperature: float,
        _timeout_s: float,
    ) -> str:
        name = endpoint["name"]
        called.append(name)
        if name == "groq_free":
            raise _Http429Error("HTTP 429 Too Many Requests")
        if name == "cerebras_free":
            raise TimeoutError("Upstream read timed out")
        payload = json.loads(user_prompt)
        items = [
            {"id": item["id"], "text": f"[VI] {item['text']}", "keep": True}
            for item in payload["translate_items"]
        ]
        return json.dumps({"items": items}, ensure_ascii=False)

    endpoints = [
        {"name": "groq_free", "base_url": "https://api.groq.com/openai/v1", "api_key": "k1", "model": "m1"},
        {"name": "cerebras_free", "base_url": "https://api.cerebras.ai/v1", "api_key": "k2", "model": "m2"},
        {"name": "openrouter_free", "base_url": "https://openrouter.ai/api/v1", "api_key": "k3", "model": "m3"},
    ]
    segments = [
        Segment(id=1, start_ms=0, end_ms=2500, src="Hello world"),
        Segment(id=2, start_ms=2600, end_ms=5200, src="System ready"),
    ]

    translator = LlmApiTranslator()
    translator.load("cpu")
    try:
        out = translator.translate(
            segments,
            source_lang="en",
            target_lang="vi",
            options={
                "provider": "freellmapi",
                "freellmapi_endpoints": endpoints,
                "endpoint_caller": fake_caller,
                "cooldown_s": 60.0,
                "clock": lambda: fake_now[0],
            },
        )
        assert [s.id for s in out] == [1, 2]
        assert out[0].tgt == "[VI] Hello world"
        assert out[1].tgt == "[VI] System ready"
        assert called == ["groq_free", "cerebras_free", "openrouter_free"]
        assert isinstance(translator._adapter, FreeLlmApiFallbackAdapter)
        assert translator._adapter.active_provider_name == "openrouter_free"
        assert len(translator._adapter.failover_events) == 2

        # Next call within cooldown skips groq_free and cerebras_free directly
        called.clear()
        fake_now[0] = 110.0
        raw = translator._adapter.complete_json("sys", '{"translate_items": [{"id": "seg_0001", "text": "Hi"}]}')
        assert '"seg_0001"' in raw
        assert called == ["openrouter_free"]
    finally:
        translator.unload()


def test_runtime_settings_maps_freellmapi_provider_cleanly() -> None:
    """build_config_overrides_patch maps trans.freellmapi and translator_provider cleanly."""
    patch = build_config_overrides_patch(translator_engine="trans.freellmapi")
    assert patch["translate"]["engine"] == "translate.llm_api"
    assert patch["translate"]["provider"] == "freellmapi"

    patch2 = build_config_overrides_patch(
        translator_engine="translate.llm_api",
        translator_provider="freellmapi",
    )
    assert patch2["translate"]["engine"] == "translate.llm_api"
    assert patch2["translate"]["provider"] == "freellmapi"
