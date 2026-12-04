"""2-pass LLM API Translator supporting official `google-genai` SDK and OpenAI-compatible APIs.

Implements Skill 03 specifications:
  - Pass 1: Glossary extraction (`characters`, `pronouns`, `terms`) with 12,000-char sampling.
  - Pass 2: Explicit-ID JSON batch translation (`seg_0001`), 3-before / 3-after context-only lines,
    slot duration budget hints (`slot_duration_ms`), strict ID post-validation, up to 2 retries
    with error feedback, and automatic recursive binary split on persistent ID mismatch.
  - Uses `from google import genai` (never deprecated `google-generativeai`).
  - Defaults to `license_verified=False` per MASTER.md 2-lock rule.
"""

from __future__ import annotations

import importlib.util
import json
import os
import re
from typing import Any, Callable

from engine.contracts.plugin_base import (
    HealthcheckResult,
    PluginKind,
    PluginMetadata,
    Translator,
)
from engine.contracts.schemas import (
    GlossaryDocument,
    GlossaryEntry,
    Segment,
    TimelineCut,
)

PLUGIN_MANIFEST = {
    "class_name": "LlmApiTranslator",
    "metadata": {
        "plugin_id": "translate.llm_api",
        "name": "LLM API Translator (google-genai / OpenAI-compatible)",
        "kind": "translator",
        "version": "1.1.0",
        "code_license_spdx": "Apache-2.0",
        "weights_license_spdx": "Commercial-API",
        "commercial_ok": True,
        "license_verified": False,
        "required_packages": [],
        "isolated_extension": None,
    },
}

DEFAULT_GEMINI_MODEL = "gemini-2.5-flash"
DEFAULT_OPENAI_MODEL = "gpt-4o-mini"
DEFAULT_RECAP_MIN_BLOCK_MS = 15000
DEFAULT_RECAP_MAX_BLOCK_MS = 30000
DEFAULT_REACTION_MIN_GAP_MS = 2000

LLMCallable = Callable[[str, str], str]


def format_seg_id(seg_id: int) -> str:
    """Format integer Segment.id into explicit LLM JSON ID (`seg_0001`)."""
    return f"seg_{seg_id:04d}"


def extract_json_object(raw_text: str) -> dict[str, Any]:
    """Parse a JSON object from raw LLM output, tolerating markdown code fences."""
    cleaned = raw_text.strip()
    fence_match = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", cleaned, flags=re.DOTALL)
    if fence_match:
        cleaned = fence_match.group(1).strip()
    elif not cleaned.startswith("{"):
        first_brace = cleaned.find("{")
        last_brace = cleaned.rfind("}")
        if first_brace != -1 and last_brace > first_brace:
            cleaned = cleaned[first_brace : last_brace + 1]

    parsed = json.loads(cleaned)
    if not isinstance(parsed, dict):
        raise ValueError("LLM JSON response root must be an object.")
    return parsed


def sample_transcript_for_glossary(
    segments: list[Segment],
    *,
    max_chars: int = 12000,
) -> str:
    """Build transcript excerpt for Pass 1 glossary extraction (head/mid/tail if long)."""
    lines = [f"{format_seg_id(seg.id)}: {seg.src.strip()}" for seg in segments if seg.src.strip()]
    full_text = "\n".join(lines)
    if len(full_text) <= max_chars:
        return full_text

    chunk = max_chars // 3
    mid_start = max(0, (len(full_text) - chunk) // 2)
    head = full_text[:chunk]
    mid = full_text[mid_start : mid_start + chunk]
    tail = full_text[-chunk:]
    return f"{head}\n...\n{mid}\n...\n{tail}"


def validate_batch_response(
    expected_ids: list[str],
    payload: dict[str, Any],
) -> tuple[list[dict[str, Any]] | None, str | None]:
    """Validate LLM batch JSON strictly against expected segment IDs and order."""
    items = payload.get("items")
    if not isinstance(items, list):
        return None, "Missing or non-list 'items' field in JSON response."

    actual_ids: list[str] = []
    normalized_items: list[dict[str, Any]] = []
    for item in items:
        if not isinstance(item, dict):
            return None, "Each element inside 'items' must be a JSON object."
        item_id = item.get("id")
        if not isinstance(item_id, str):
            return None, "Every item must include string field 'id'."
        keep = bool(item.get("keep", True))
        text = str(item.get("text", "")).strip()
        if keep and not text:
            return None, f"Item '{item_id}' has keep=true but empty 'text'."
        actual_ids.append(item_id)
        normalized_items.append({"id": item_id, "text": text, "keep": keep})

    if actual_ids != expected_ids:
        return (
            None,
            f"ID sequence mismatch: expected {expected_ids}, got {actual_ids}.",
        )
    return normalized_items, None


def group_segments_into_scene_blocks(
    segments: list[Segment],
    *,
    min_block_ms: int = DEFAULT_RECAP_MIN_BLOCK_MS,
    max_block_ms: int = DEFAULT_RECAP_MAX_BLOCK_MS,
    scene_pause_ms: int = 1500,
) -> list[dict[str, Any]]:
    """Group ordered dialogue segments into 15-30s Recap scene blocks (strict int ms)."""
    ordered = sorted(segments, key=lambda seg: (seg.start_ms, seg.end_ms))
    if not ordered:
        return []

    min_ms = max(1000, int(min_block_ms))
    max_ms = max(min_ms, int(max_block_ms))
    blocks: list[dict[str, Any]] = []

    current: list[Segment] = []
    block_start_ms = ordered[0].start_ms

    def _emit_block(group: list[Segment]) -> None:
        if not group:
            return
        idx = len(blocks) + 1
        start_ms = int(group[0].start_ms)
        end_ms = int(max(s.end_ms for s in group))
        summary = " ".join(s.src.strip() for s in group if s.src.strip()).strip()
        blocks.append(
            {
                "block_id": f"blk_{idx:04d}",
                "start_ms": start_ms,
                "end_ms": end_ms,
                "duration_ms": end_ms - start_ms,
                "segment_ids": [int(s.id) for s in group],
                "summary_text": summary,
            }
        )

    for seg in ordered:
        if not current:
            current = [seg]
            block_start_ms = seg.start_ms
            continue

        prev_end = max(s.end_ms for s in current)
        current_span = prev_end - block_start_ms
        candidate_span = seg.end_ms - block_start_ms
        gap_before = seg.start_ms - prev_end

        should_split = (
            candidate_span > max_ms
            or (current_span >= min_ms and gap_before >= scene_pause_ms)
        )
        if should_split:
            _emit_block(current)
            current = [seg]
            block_start_ms = seg.start_ms
        else:
            current.append(seg)

    _emit_block(current)
    return blocks


def compute_timeline_cuts_from_keep_ranges(
    keep_ranges: list[tuple[int, int]],
    total_duration_ms: int,
    *,
    min_cut_ms: int = 250,
) -> list[TimelineCut]:
    """Invert kept Recap ranges into non-destructive TimelineCut(action='cut') spans."""
    duration = max(0, int(total_duration_ms))
    if duration <= 0:
        return []

    clamped: list[tuple[int, int]] = []
    for raw_start, raw_end in keep_ranges:
        start = max(0, min(duration, int(raw_start)))
        end = max(0, min(duration, int(raw_end)))
        if end > start:
            clamped.append((start, end))

    if not clamped:
        if duration >= min_cut_ms:
            return [TimelineCut(start_ms=0, end_ms=duration, action="cut")]
        return []

    clamped.sort(key=lambda rng: (rng[0], rng[1]))
    merged: list[tuple[int, int]] = [clamped[0]]
    for start, end in clamped[1:]:
        prev_start, prev_end = merged[-1]
        if start <= prev_end:
            merged[-1] = (prev_start, max(prev_end, end))
        else:
            merged.append((start, end))

    cuts: list[TimelineCut] = []
    cursor = 0
    for keep_start, keep_end in merged:
        if keep_start - cursor >= min_cut_ms:
            cuts.append(TimelineCut(start_ms=cursor, end_ms=keep_start, action="cut"))
        cursor = max(cursor, keep_end)

    if duration - cursor >= min_cut_ms:
        cuts.append(TimelineCut(start_ms=cursor, end_ms=duration, action="cut"))
    return cuts


def validate_recap_response(
    valid_block_ids: set[str],
    payload: dict[str, Any],
) -> tuple[list[dict[str, Any]] | None, str | None]:
    """Validate structured Recap JSON ensuring strict integer ms source ranges."""
    items = payload.get("items")
    if not isinstance(items, list) or not items:
        return None, "Recap response must include a non-empty list 'items'."

    normalized: list[dict[str, Any]] = []
    for idx, item in enumerate(items):
        if not isinstance(item, dict):
            return None, f"Recap item #{idx} must be a JSON object."
        block_id = str(item.get("block_id", "")).strip()
        if valid_block_ids and block_id not in valid_block_ids:
            return None, f"Unknown block_id '{block_id}' in Recap response."

        raw_start = item.get("source_start_ms")
        raw_end = item.get("source_end_ms")
        if (
            isinstance(raw_start, bool)
            or isinstance(raw_end, bool)
            or not isinstance(raw_start, int)
            or not isinstance(raw_end, int)
        ):
            return None, (
                f"Recap item '{block_id}' must use integer milliseconds for "
                "'source_start_ms' and 'source_end_ms'."
            )
        if raw_start < 0 or raw_end <= raw_start:
            return None, (
                f"Recap item '{block_id}' has invalid range [{raw_start}, {raw_end}]."
            )

        keep = bool(item.get("keep", True))
        text = str(item.get("text", "")).strip()
        if keep and not text:
            return None, f"Recap item '{block_id}' has keep=true but empty narration 'text'."

        normalized.append(
            {
                "block_id": block_id,
                "source_start_ms": raw_start,
                "source_end_ms": raw_end,
                "text": text,
                "keep": keep,
            }
        )
    return normalized, None


def find_reaction_gaps(
    segments: list[Segment],
    *,
    total_duration_ms: int = 0,
    min_gap_ms: int = DEFAULT_REACTION_MIN_GAP_MS,
    pad_ms: int = 200,
) -> list[dict[str, Any]]:
    """Find dialogue gaps strictly greater than `min_gap_ms` (default > 2000ms) for Reaction."""
    ordered = sorted(segments, key=lambda seg: (seg.start_ms, seg.end_ms))
    if not ordered:
        return []

    threshold = max(500, int(min_gap_ms))
    safe_pad = max(50, int(pad_ms))
    gaps: list[dict[str, Any]] = []

    def _append_gap(
        gap_start: int,
        gap_end: int,
        preceding_text: str,
        following_text: str,
    ) -> None:
        gap_ms = gap_end - gap_start
        if gap_ms <= threshold:
            return
        slot_start = gap_start + safe_pad
        slot_end = gap_end - safe_pad
        if slot_end <= slot_start:
            return
        gaps.append(
            {
                "gap_id": f"gap_{len(gaps) + 1:04d}",
                "gap_start_ms": int(gap_start),
                "gap_end_ms": int(gap_end),
                "gap_ms": int(gap_ms),
                "slot_start_ms": int(slot_start),
                "slot_end_ms": int(slot_end),
                "slot_duration_ms": int(slot_end - slot_start),
                "preceding_text": preceding_text,
                "following_text": following_text,
            }
        )

    for idx in range(len(ordered) - 1):
        curr_seg = ordered[idx]
        next_seg = ordered[idx + 1]
        _append_gap(
            curr_seg.end_ms,
            next_seg.start_ms,
            curr_seg.tgt.strip() or curr_seg.src.strip(),
            next_seg.tgt.strip() or next_seg.src.strip(),
        )

    if total_duration_ms > ordered[-1].end_ms:
        _append_gap(
            ordered[-1].end_ms,
            int(total_duration_ms),
            ordered[-1].tgt.strip() or ordered[-1].src.strip(),
            "",
        )

    return gaps


def validate_reaction_response(
    valid_gap_ids: set[str],
    payload: dict[str, Any],
) -> tuple[list[dict[str, Any]] | None, str | None]:
    """Validate structured Reaction JSON returned for candidate gap slots."""
    items = payload.get("items")
    if not isinstance(items, list):
        return None, "Reaction response must include list field 'items'."

    seen: set[str] = set()
    normalized: list[dict[str, Any]] = []
    for idx, item in enumerate(items):
        if not isinstance(item, dict):
            return None, f"Reaction item #{idx} must be a JSON object."
        gap_id = str(item.get("gap_id", "")).strip()
        if gap_id not in valid_gap_ids:
            return None, f"Unknown gap_id '{gap_id}' in Reaction response."
        if gap_id in seen:
            return None, f"Duplicate gap_id '{gap_id}' in Reaction response."
        seen.add(gap_id)

        insert_flag = bool(item.get("insert", item.get("keep", True)))
        text = str(item.get("text", "")).strip()
        if insert_flag and not text:
            return None, f"Reaction item '{gap_id}' has insert=true but empty 'text'."
        normalized.append({"gap_id": gap_id, "text": text, "insert": insert_flag})
    return normalized, None


def _build_batch_prompts(
    *,
    batch_items: list[dict[str, Any]],
    context_before: list[dict[str, str]],
    context_after: list[dict[str, str]],
    source_lang: str,
    target_lang: str,
    glossary_payload: dict[str, Any],
    mode: str,
    retry_error: str | None = None,
) -> tuple[str, str]:
    """Construct system + user JSON prompts enforcing explicit IDs and duration budget."""
    system_prompt = (
        f"You are a professional subtitle & dubbing translator from '{source_lang}' to '{target_lang}'. "
        "Translate ONLY the entries inside 'translate_items'. Never translate or include 'context_before' "
        "or 'context_after' in the output. Preserve the exact 'id' strings and exact order. "
        "Keep Vietnamese/target phrasing concise enough to be spoken naturally within each item's "
        "'slot_duration_ms' budget (~14-18 Vietnamese characters per second). "
        "Apply glossary terms and pronouns strictly. "
        'Return ONLY valid JSON matching: {"items": [{"id": "seg_0001", "text": "...", "keep": true}]}.'
    )
    if mode == "recap":
        system_prompt += (
            " Recap mode is active: tighten filler lines naturally while preserving story continuity."
        )

    user_obj: dict[str, Any] = {
        "source_lang": source_lang,
        "target_lang": target_lang,
        "mode": mode,
        "glossary": glossary_payload,
        "context_before": context_before,
        "translate_items": batch_items,
        "context_after": context_after,
    }
    if retry_error:
        user_obj["previous_validation_error"] = (
            f"Your previous JSON failed validation: {retry_error}. "
            "Fix it and return the EXACT expected IDs in order."
        )

    user_prompt = json.dumps(user_obj, ensure_ascii=False, indent=2)
    return system_prompt, user_prompt


def translate_batch_with_recovery(
    *,
    batch_items: list[dict[str, Any]],
    context_before: list[dict[str, str]],
    context_after: list[dict[str, str]],
    source_lang: str,
    target_lang: str,
    glossary_payload: dict[str, Any],
    mode: str,
    call_llm: LLMCallable,
    max_retries: int = 2,
) -> list[dict[str, Any]]:
    """Translate one batch with strict ID validation, retry up to 2x, and binary split."""
    expected_ids = [str(item["id"]) for item in batch_items]
    last_error: str | None = None

    for _attempt in range(max_retries + 1):
        system_prompt, user_prompt = _build_batch_prompts(
            batch_items=batch_items,
            context_before=context_before,
            context_after=context_after,
            source_lang=source_lang,
            target_lang=target_lang,
            glossary_payload=glossary_payload,
            mode=mode,
            retry_error=last_error,
        )
        raw_response = call_llm(system_prompt, user_prompt)
        try:
            parsed = extract_json_object(raw_response)
        except Exception as exc:
            last_error = f"Invalid JSON output: {exc}"
            continue

        validated, err = validate_batch_response(expected_ids, parsed)
        if validated is not None:
            return validated
        last_error = err

    if len(batch_items) > 1:
        mid = len(batch_items) // 2
        left_items = batch_items[:mid]
        right_items = batch_items[mid:]
        left_after = [
            {"id": str(it["id"]), "text": str(it["text"])}
            for it in right_items[:3]
        ]
        right_before = [
            {"id": str(it["id"]), "text": str(it["text"])}
            for it in left_items[-3:]
        ]
        left_res = translate_batch_with_recovery(
            batch_items=left_items,
            context_before=context_before,
            context_after=left_after,
            source_lang=source_lang,
            target_lang=target_lang,
            glossary_payload=glossary_payload,
            mode=mode,
            call_llm=call_llm,
            max_retries=max_retries,
        )
        right_res = translate_batch_with_recovery(
            batch_items=right_items,
            context_before=right_before,
            context_after=context_after,
            source_lang=source_lang,
            target_lang=target_lang,
            glossary_payload=glossary_payload,
            mode=mode,
            call_llm=call_llm,
            max_retries=max_retries,
        )
        return [*left_res, *right_res]

    raise RuntimeError(
        f"LLM translation failed validation for single segment {expected_ids[0]}: {last_error}"
    )


class GeminiOfficialAdapter:
    """Adapter calling the official `google-genai` SDK (`from google import genai`)."""

    def __init__(
        self,
        *,
        api_key: str | None = None,
        model: str | None = None,
        temperature: float = 0.2,
    ) -> None:
        self._api_key = api_key or os.environ.get("GEMINI_API_KEY", "")
        self._model = model or os.environ.get("AUTODUB_GEMINI_MODEL", DEFAULT_GEMINI_MODEL)
        self._temperature = float(temperature)
        self._client: Any = None

    def _ensure_client(self) -> Any:
        if self._client is None:
            from google import genai

            if not self._api_key:
                raise RuntimeError(
                    "GEMINI_API_KEY is not set in environment or plugin options."
                )
            self._client = genai.Client(api_key=self._api_key)
        return self._client

    def complete_json(self, system_prompt: str, user_prompt: str) -> str:
        """Request a structured JSON response from Gemini."""
        from google.genai import types

        client = self._ensure_client()
        response = client.models.generate_content(
            model=self._model,
            contents=user_prompt,
            config=types.GenerateContentConfig(
                system_instruction=system_prompt,
                temperature=self._temperature,
                response_mime_type="application/json",
            ),
        )
        return str(response.text or "").strip()

    def close(self) -> None:
        """Release SDK client handle."""
        self._client = None


class OpenAICompatibleAdapter:
    """Adapter for OpenAI, DeepSeek, Groq, Ollama, and LM Studio compatible endpoints."""

    def __init__(
        self,
        *,
        api_key: str | None = None,
        base_url: str | None = None,
        model: str | None = None,
        temperature: float = 0.2,
    ) -> None:
        self._api_key = (
            api_key
            or os.environ.get("OPENAI_API_KEY")
            or os.environ.get("AUTODUB_LLM_API_KEY")
            or "local-no-key"
        )
        self._base_url = (
            base_url
            or os.environ.get("OPENAI_BASE_URL")
            or os.environ.get("AUTODUB_LLM_BASE_URL")
        )
        self._model = model or os.environ.get("AUTODUB_OPENAI_MODEL", DEFAULT_OPENAI_MODEL)
        self._temperature = float(temperature)
        self._client: Any = None

    def _ensure_client(self) -> Any:
        if self._client is None:
            from openai import OpenAI

            kwargs: dict[str, Any] = {"api_key": self._api_key}
            if self._base_url:
                kwargs["base_url"] = self._base_url
            self._client = OpenAI(**kwargs)
        return self._client

    def complete_json(self, system_prompt: str, user_prompt: str) -> str:
        """Request a JSON-object chat completion."""
        client = self._ensure_client()
        response = client.chat.completions.create(
            model=self._model,
            temperature=self._temperature,
            response_format={"type": "json_object"},
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        )
        content = response.choices[0].message.content if response.choices else ""
        return str(content or "").strip()

    def close(self) -> None:
        """Release OpenAI client handle."""
        self._client = None


DEFAULT_FREELLMAPI_TIMEOUT_S = 35.0
DEFAULT_FREELLMAPI_COOLDOWN_S = 60.0


def _is_failover_eligible_error(exc: Exception) -> bool:
    """Return True if an upstream error warrants failing over to the next free LLM provider."""
    status_code = getattr(exc, "status_code", None)
    if isinstance(status_code, int) and (status_code in {408, 429} or 500 <= status_code <= 599):
        return True
    response = getattr(exc, "response", None)
    resp_status = getattr(response, "status_code", None)
    if isinstance(resp_status, int) and (resp_status in {408, 429} or 500 <= resp_status <= 599):
        return True
    if isinstance(exc, (TimeoutError, ConnectionError, OSError)):
        return True
    msg = str(exc).lower()
    failover_tokens = (
        "429",
        "rate limit",
        "rate_limit",
        "too many requests",
        "quota",
        "timeout",
        "timed out",
        "502",
        "503",
        "504",
        "overloaded",
        "connection refused",
        "temporarily unavailable",
    )
    return any(tok in msg for tok in failover_tokens)


def build_default_freellmapi_endpoints() -> list[dict[str, Any]]:
    """Build ordered free-tier OpenAI-compatible provider chain inspired by tashfeenahmed/freellmapi.

    Checks `FREELMAPI_ENDPOINTS` (JSON array), local FreeLLMAPI proxy (`FREELMAPI_BASE_URL`),
    and available free-tier environment keys (Groq, Cerebras, OpenRouter, Gemini OpenAI-compat,
    GitHub Models, Mistral) in priority order.
    """
    raw_json = os.environ.get("FREELMAPI_ENDPOINTS", "").strip()
    if raw_json:
        try:
            parsed = json.loads(raw_json)
            if isinstance(parsed, list) and parsed:
                return [item for item in parsed if isinstance(item, dict)]
        except Exception:
            pass

    chain: list[dict[str, Any]] = []

    proxy_url = os.environ.get("FREELMAPI_BASE_URL", "").strip()
    if proxy_url:
        chain.append(
            {
                "name": "freellmapi_local_proxy",
                "base_url": proxy_url,
                "api_key": os.environ.get("FREELMAPI_API_KEY", "freellmapi-local"),
                "model": os.environ.get("FREELMAPI_MODEL", "auto"),
            }
        )

    env_specs = (
        (
            "groq_free",
            "GROQ_API_KEY",
            "https://api.groq.com/openai/v1",
            os.environ.get("GROQ_MODEL", "llama-3.3-70b-versatile"),
        ),
        (
            "cerebras_free",
            "CEREBRAS_API_KEY",
            "https://api.cerebras.ai/v1",
            os.environ.get("CEREBRAS_MODEL", "llama-3.3-70b"),
        ),
        (
            "openrouter_free",
            "OPENROUTER_API_KEY",
            "https://openrouter.ai/api/v1",
            os.environ.get("OPENROUTER_MODEL", "meta-llama/llama-3.3-70b-instruct:free"),
        ),
        (
            "gemini_openai_free",
            "GEMINI_API_KEY",
            "https://generativelanguage.googleapis.com/v1beta/openai/",
            os.environ.get("AUTODUB_GEMINI_MODEL", DEFAULT_GEMINI_MODEL),
        ),
        (
            "github_models_free",
            "GITHUB_TOKEN",
            "https://models.inference.ai.azure.com",
            os.environ.get("GITHUB_MODELS_MODEL", "gpt-4o-mini"),
        ),
        (
            "mistral_free",
            "MISTRAL_API_KEY",
            "https://api.mistral.ai/v1",
            os.environ.get("MISTRAL_MODEL", "mistral-small-latest"),
        ),
    )

    for name, key_env, base_url, model in env_specs:
        api_key = os.environ.get(key_env, "").strip()
        if api_key:
            chain.append(
                {
                    "name": name,
                    "base_url": base_url,
                    "api_key": api_key,
                    "model": model,
                }
            )

    if not chain:
        # Default fallback to a local FreeLLMAPI proxy on port 4000 when no direct keys exist.
        chain.append(
            {
                "name": "freellmapi_local_proxy",
                "base_url": "http://127.0.0.1:4000/v1",
                "api_key": os.environ.get("FREELMAPI_API_KEY", "freellmapi-local"),
                "model": os.environ.get("FREELMAPI_MODEL", "auto"),
            }
        )
    return chain


class FreeLlmApiFallbackAdapter:
    """Multi-provider free-tier OpenAI-compatible router with automatic 429/timeout failover.

    Inspired by `tashfeenahmed/freellmapi`: iterates through an ordered chain of free
    OpenAI-compatible providers, automatically cooling down and failing over to the next
    healthy provider when encountering HTTP 429 rate-limits, 5xx upstream faults, or timeouts.
    """

    def __init__(
        self,
        *,
        endpoints: list[dict[str, Any]] | None = None,
        temperature: float = 0.2,
        timeout_s: float = DEFAULT_FREELLMAPI_TIMEOUT_S,
        cooldown_s: float = DEFAULT_FREELLMAPI_COOLDOWN_S,
        endpoint_caller: Callable[[dict[str, Any], str, str, float, float], str] | None = None,
        clock: Callable[[], float] | None = None,
    ) -> None:
        raw_endpoints = endpoints if endpoints is not None else build_default_freellmapi_endpoints()
        self._endpoints: list[dict[str, Any]] = [
            {
                "name": str(ep.get("name") or f"provider_{idx + 1}"),
                "base_url": str(ep.get("base_url") or "").strip(),
                "api_key": str(ep.get("api_key") or "freellmapi-local").strip(),
                "model": str(ep.get("model") or DEFAULT_OPENAI_MODEL).strip(),
            }
            for idx, ep in enumerate(raw_endpoints)
            if str(ep.get("base_url") or "").strip()
        ]
        if not self._endpoints:
            raise ValueError("FreeLlmApiFallbackAdapter requires at least one endpoint with 'base_url'.")

        self._temperature = float(temperature)
        self._timeout_s = max(1.0, float(timeout_s))
        self._cooldown_s = max(0.0, float(cooldown_s))
        self._endpoint_caller = endpoint_caller
        self._clock = clock
        self._clients: dict[str, Any] = {}
        self._cooldown_until: dict[str, float] = {}
        self.active_provider_name: str | None = None
        self.failover_events: list[dict[str, str]] = []

    def _now(self) -> float:
        if self._clock is not None:
            return float(self._clock())
        import time

        return time.monotonic()

    def _call_openai_endpoint(
        self,
        endpoint: dict[str, Any],
        system_prompt: str,
        user_prompt: str,
    ) -> str:
        if self._endpoint_caller is not None:
            return self._endpoint_caller(
                endpoint,
                system_prompt,
                user_prompt,
                self._temperature,
                self._timeout_s,
            )

        from openai import OpenAI

        cache_key = f"{endpoint['name']}::{endpoint['base_url']}"
        client = self._clients.get(cache_key)
        if client is None:
            client = OpenAI(
                api_key=endpoint["api_key"],
                base_url=endpoint["base_url"],
                timeout=self._timeout_s,
                max_retries=0,
            )
            self._clients[cache_key] = client

        response = client.chat.completions.create(
            model=endpoint["model"],
            temperature=self._temperature,
            response_format={"type": "json_object"},
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        )
        content = response.choices[0].message.content if response.choices else ""
        return str(content or "").strip()

    def complete_json(self, system_prompt: str, user_prompt: str) -> str:
        """Execute structured JSON completion across free providers with automatic failover."""
        now = self._now()
        healthy = [
            ep for ep in self._endpoints if self._cooldown_until.get(ep["name"], 0.0) <= now
        ]
        # If every provider is currently cooling down, try all in order as a last resort.
        candidates = healthy if healthy else list(self._endpoints)
        errors: list[str] = []

        for endpoint in candidates:
            name = endpoint["name"]
            try:
                result = self._call_openai_endpoint(endpoint, system_prompt, user_prompt)
                self.active_provider_name = name
                return result
            except Exception as exc:
                errors.append(f"{name}: {exc}")
                self.failover_events.append(
                    {
                        "provider": name,
                        "reason": str(exc),
                    }
                )
                if _is_failover_eligible_error(exc):
                    self._cooldown_until[name] = self._now() + self._cooldown_s
                    continue
                # Non-retryable client/schema error still tries next fallback if multiple exist,
                # so one broken free-tier provider cannot halt the translation chain.
                continue

        raise RuntimeError(
            "All FreeLLMAPI fallback providers failed: " + " | ".join(errors)
        )

    def close(self) -> None:
        """Release all cached upstream clients."""
        self._clients.clear()


class LlmApiTranslator(Translator):
    """2-pass LLM translator with glossary, strict ID validator, Recap, and Reaction modes."""

    metadata = PluginMetadata.model_validate(PLUGIN_MANIFEST["metadata"])

    def __init__(self) -> None:
        super().__init__()
        self._adapter: (
            GeminiOfficialAdapter
            | OpenAICompatibleAdapter
            | FreeLlmApiFallbackAdapter
            | None
        ) = None

    def healthcheck(self) -> HealthcheckResult:
        """Verify at least one LLM SDK (`google.genai` or `openai`) is available."""
        has_genai = importlib.util.find_spec("google.genai") is not None
        has_openai = importlib.util.find_spec("openai") is not None
        if not has_genai and not has_openai:
            return HealthcheckResult(
                ok=False,
                plugin_id=self.metadata.plugin_id,
                detail=(
                    "Install at least one LLM SDK via: pip install -e .[translate]"
                ),
                missing_packages=["google.genai", "openai"],
            )
        available = [
            name
            for name, ok in (("google-genai", has_genai), ("openai", has_openai))
            if ok
        ]
        return HealthcheckResult(
            ok=True,
            plugin_id=self.metadata.plugin_id,
            detail=f"Available LLM SDK(s): {', '.join(available)}.",
            missing_packages=[],
        )

    def load(self, device: str = "cpu") -> None:
        """Mark translator ready; SDK clients initialize lazily on demand."""
        self._device = device
        self._loaded = True

    def unload(self) -> None:
        """Release any active API client."""
        if self._adapter is not None:
            self._adapter.close()
            self._adapter = None
        self._loaded = False
        self._device = None

    def _resolve_callable(self, options: dict[str, Any]) -> LLMCallable:
        """Return injected test callable or build the configured Gemini/OpenAI/FreeLLMAPI adapter."""
        custom_callable = options.get("call_llm")
        if callable(custom_callable):
            return custom_callable

        provider = str(options.get("provider", "gemini")).strip().lower()
        temperature = float(options.get("temperature", 0.2))
        if provider in {"gemini", "google", "google-genai"}:
            self._adapter = GeminiOfficialAdapter(
                api_key=options.get("api_key"),
                model=options.get("model"),
                temperature=temperature,
            )
            return self._adapter.complete_json

        if provider in {"openai", "openai_compatible", "deepseek", "ollama", "lmstudio"}:
            self._adapter = OpenAICompatibleAdapter(
                api_key=options.get("api_key"),
                base_url=options.get("base_url"),
                model=options.get("model"),
                temperature=temperature,
            )
            return self._adapter.complete_json

        if provider in {"freellmapi", "free_llm_api", "free-llm-api"}:
            raw_endpoints = options.get("freellmapi_endpoints") or options.get("endpoints")
            if raw_endpoints is None and options.get("base_url"):
                raw_endpoints = [
                    {
                        "name": "freellmapi_custom",
                        "base_url": str(options["base_url"]),
                        "api_key": str(options.get("api_key") or "freellmapi-local"),
                        "model": str(options.get("model") or "auto"),
                    }
                ]
            self._adapter = FreeLlmApiFallbackAdapter(
                endpoints=raw_endpoints,
                temperature=temperature,
                timeout_s=float(options.get("timeout_s", DEFAULT_FREELLMAPI_TIMEOUT_S)),
                cooldown_s=float(options.get("cooldown_s", DEFAULT_FREELLMAPI_COOLDOWN_S)),
                endpoint_caller=options.get("endpoint_caller"),
                clock=options.get("clock"),
            )
            return self._adapter.complete_json

        raise ValueError(f"Unsupported LLM provider '{provider}'.")

    @staticmethod
    def _build_glossary_payload(
        glossary: list[GlossaryEntry] | None,
        options: dict[str, Any],
    ) -> dict[str, Any]:
        glossary_doc = options.get("glossary_doc")
        return {
            "characters": (
                glossary_doc.characters if isinstance(glossary_doc, GlossaryDocument) else {}
            ),
            "pronouns": (
                glossary_doc.pronouns if isinstance(glossary_doc, GlossaryDocument) else {}
            ),
            "terms": (
                glossary_doc.terms if isinstance(glossary_doc, GlossaryDocument) else {}
            ),
            "entries": [
                {"source": e.source, "target": e.target, "notes": e.notes}
                for e in (glossary or [])
            ],
        }

    def extract_glossary(
        self,
        project_id: str,
        segments: list[Segment],
        *,
        source_lang: str,
        target_lang: str,
        existing: GlossaryDocument | None = None,
        options: dict[str, Any] | None = None,
    ) -> GlossaryDocument:
        """Pass 1: Extract consistent character names, pronouns, and domain terms."""
        opts = options or {}
        call_llm = self._resolve_callable(opts)
        transcript = sample_transcript_for_glossary(segments, max_chars=12000)

        system_prompt = (
            f"Analyze this subtitle transcript ({source_lang} -> {target_lang}) and extract a compact "
            "translation glossary for consistent dubbing. Return ONLY valid JSON with keys: "
            '{"characters": {"SourceName": "TargetName"}, '
            '"pronouns": {"PairOrSpeaker": "xưng hô"}, '
            '"terms": {"SourceTerm": "TargetTerm"}}.'
        )
        raw = call_llm(system_prompt, transcript)
        parsed = extract_json_object(raw)

        base = existing.model_copy(deep=True) if existing else GlossaryDocument(project_id=project_id)
        for key in ("characters", "pronouns", "terms"):
            incoming = parsed.get(key)
            if isinstance(incoming, dict):
                current_map = getattr(base, key)
                for src_k, tgt_v in incoming.items():
                    if isinstance(src_k, str) and isinstance(tgt_v, str) and src_k.strip() and tgt_v.strip():
                        current_map.setdefault(src_k.strip(), tgt_v.strip())
        return base

    def generate_recap(
        self,
        segments: list[Segment],
        *,
        source_lang: str,
        target_lang: str,
        glossary: list[GlossaryEntry] | None = None,
        options: dict[str, Any] | None = None,
    ) -> tuple[list[Segment], list[TimelineCut]]:
        """Recap mode: group 15-30s scene blocks, narrate with POV, and generate timeline_cuts."""
        opts = options or {}
        call_llm = self._resolve_callable(opts)
        max_retries = max(0, int(opts.get("max_retries", 2)))
        narrator_pov = str(opts.get("narrator_pov", "third_person")).strip().lower()
        if narrator_pov not in {"first_person", "third_person"}:
            raise ValueError(
                f"Invalid narrator_pov '{narrator_pov}'. Expected 'first_person' or 'third_person'."
            )
        target_ratio = max(0.1, min(1.0, float(opts.get("target_duration_ratio", 0.4))))
        min_block_ms = int(opts.get("recap_min_block_ms", DEFAULT_RECAP_MIN_BLOCK_MS))
        max_block_ms = int(opts.get("recap_max_block_ms", DEFAULT_RECAP_MAX_BLOCK_MS))

        scene_blocks = group_segments_into_scene_blocks(
            segments,
            min_block_ms=min_block_ms,
            max_block_ms=max_block_ms,
        )
        if not scene_blocks:
            return [], []

        total_duration_ms = int(opts.get("duration_ms", 0))
        if total_duration_ms <= 0:
            total_duration_ms = max(int(block["end_ms"]) for block in scene_blocks)

        pov_instruction = (
            "Use FIRST-PERSON storytelling ('tôi' / 'mình') as the protagonist recounting events."
            if narrator_pov == "first_person"
            else "Use THIRD-PERSON storytelling ('anh ta' / 'cô ấy' / character names) as an engaging movie recap narrator."
        )
        glossary_payload = self._build_glossary_payload(glossary, opts)
        valid_block_ids = {str(block["block_id"]) for block in scene_blocks}
        block_by_id = {str(block["block_id"]): block for block in scene_blocks}

        last_error: str | None = None
        validated_items: list[dict[str, Any]] | None = None

        for _attempt in range(max_retries + 1):
            system_prompt = (
                f"You are an expert movie recap scriptwriter translating from '{source_lang}' to '{target_lang}'. "
                f"{pov_instruction} "
                f"Condense the story to roughly {int(round(target_ratio * 100))}% of the original duration. "
                "For each scene block, decide whether to keep (`keep: true`) or drop (`keep: false`). "
                "For kept blocks, provide natural spoken narration in 'text' fitting [source_start_ms, source_end_ms] "
                "using STRICT integer milliseconds. "
                'Return ONLY valid JSON: {"items": [{"block_id": "blk_0001", "source_start_ms": 0, '
                '"source_end_ms": 18000, "text": "...", "keep": true}]}.'
            )
            user_obj: dict[str, Any] = {
                "mode": "recap",
                "narrator_pov": narrator_pov,
                "target_duration_ratio": target_ratio,
                "total_duration_ms": total_duration_ms,
                "glossary": glossary_payload,
                "scene_blocks": scene_blocks,
            }
            if last_error:
                user_obj["previous_validation_error"] = last_error

            raw = call_llm(system_prompt, json.dumps(user_obj, ensure_ascii=False, indent=2))
            try:
                parsed = extract_json_object(raw)
            except Exception as exc:
                last_error = f"Invalid Recap JSON: {exc}"
                continue

            validated, err = validate_recap_response(valid_block_ids, parsed)
            if validated is not None:
                validated_items = validated
                break
            last_error = err

        if validated_items is None:
            raise RuntimeError(f"LLM Recap generation failed validation: {last_error}")

        recap_segments: list[Segment] = []
        keep_ranges: list[tuple[int, int]] = []
        narrator_voice = opts.get("narrator_voice_id")
        next_id = 1
        for item in validated_items:
            if not item["keep"]:
                continue
            start_ms = int(item["source_start_ms"])
            end_ms = int(item["source_end_ms"])
            keep_ranges.append((start_ms, end_ms))
            block_src = str(block_by_id.get(item["block_id"], {}).get("summary_text", ""))
            recap_segments.append(
                Segment(
                    id=next_id,
                    start_ms=start_ms,
                    end_ms=end_ms,
                    src=block_src,
                    tgt=item["text"],
                    speaker="narrator",
                    voice_id=str(narrator_voice) if narrator_voice else None,
                )
            )
            next_id += 1

        timeline_cuts = compute_timeline_cuts_from_keep_ranges(
            keep_ranges,
            total_duration_ms=total_duration_ms,
        )

        mode_artifacts = opts.get("mode_artifacts")
        if isinstance(mode_artifacts, dict):
            mode_artifacts["mode"] = "recap"
            mode_artifacts["narrator_pov"] = narrator_pov
            mode_artifacts["target_duration_ratio"] = target_ratio
            mode_artifacts["scene_blocks"] = scene_blocks
            mode_artifacts["keep_ranges"] = [[s, e] for s, e in keep_ranges]
            mode_artifacts["timeline_cuts"] = [
                cut.model_dump(mode="json") for cut in timeline_cuts
            ]

        return recap_segments, timeline_cuts

    def generate_reactions(
        self,
        segments: list[Segment],
        *,
        source_lang: str,
        target_lang: str,
        glossary: list[GlossaryEntry] | None = None,
        options: dict[str, Any] | None = None,
    ) -> list[Segment]:
        """Reaction mode: keep/translate original lines and insert `speaker='reactor'` comments in >2000ms gaps."""
        opts = options or {}
        call_llm = self._resolve_callable(opts)
        max_retries = max(0, int(opts.get("max_retries", 2)))
        min_gap_ms = int(opts.get("reaction_min_gap_ms", DEFAULT_REACTION_MIN_GAP_MS))
        translate_original = bool(opts.get("translate_original", True))
        reactor_voice = opts.get("reactor_voice_id")
        total_duration_ms = int(opts.get("duration_ms", 0))

        if translate_original:
            standard_opts = dict(opts)
            standard_opts["mode"] = "standard"
            base_segments = self._translate_standard(
                segments,
                source_lang=source_lang,
                target_lang=target_lang,
                glossary=glossary,
                options=standard_opts,
            )
        else:
            base_segments = [
                seg.model_copy(update={"tgt": seg.tgt or seg.src})
                for seg in segments
            ]

        gaps = find_reaction_gaps(
            base_segments,
            total_duration_ms=total_duration_ms,
            min_gap_ms=min_gap_ms,
        )
        reactor_segments: list[Segment] = []

        if gaps:
            glossary_payload = self._build_glossary_payload(glossary, opts)
            valid_gap_ids = {str(g["gap_id"]) for g in gaps}
            gap_by_id = {str(g["gap_id"]): g for g in gaps}
            last_error: str | None = None
            validated_reactions: list[dict[str, Any]] | None = None

            for _attempt in range(max_retries + 1):
                system_prompt = (
                    f"You are an engaging video reaction commentator speaking '{target_lang}'. "
                    "Generate brief, witty commentary ONLY inside the provided silent gaps "
                    "(each gap exceeds 2000ms) so the reactor never talks over original dialogue. "
                    "Keep each commentary short enough to fit 'slot_duration_ms'. "
                    'Return ONLY valid JSON: {"items": [{"gap_id": "gap_0001", "text": "...", "insert": true}]}.'
                )
                user_obj: dict[str, Any] = {
                    "mode": "reaction",
                    "source_lang": source_lang,
                    "target_lang": target_lang,
                    "min_gap_ms": min_gap_ms,
                    "glossary": glossary_payload,
                    "candidate_gaps": gaps,
                }
                if last_error:
                    user_obj["previous_validation_error"] = last_error

                raw = call_llm(
                    system_prompt,
                    json.dumps(user_obj, ensure_ascii=False, indent=2),
                )
                try:
                    parsed = extract_json_object(raw)
                except Exception as exc:
                    last_error = f"Invalid Reaction JSON: {exc}"
                    continue

                validated, err = validate_reaction_response(valid_gap_ids, parsed)
                if validated is not None:
                    validated_reactions = validated
                    break
                last_error = err

            if validated_reactions is None:
                raise RuntimeError(
                    f"LLM Reaction commentary failed validation: {last_error}"
                )

            temp_id = len(base_segments) + 1
            for item in validated_reactions:
                if not item["insert"]:
                    continue
                gap = gap_by_id[item["gap_id"]]
                reactor_segments.append(
                    Segment(
                        id=temp_id,
                        start_ms=int(gap["slot_start_ms"]),
                        end_ms=int(gap["slot_end_ms"]),
                        src="",
                        tgt=item["text"],
                        speaker="reactor",
                        voice_id=str(reactor_voice) if reactor_voice else None,
                    )
                )
                temp_id += 1

        combined = sorted(
            [*base_segments, *reactor_segments],
            key=lambda seg: (seg.start_ms, seg.end_ms),
        )
        renumbered = [
            seg.model_copy(update={"id": idx})
            for idx, seg in enumerate(combined, start=1)
        ]

        mode_artifacts = opts.get("mode_artifacts")
        if isinstance(mode_artifacts, dict):
            mode_artifacts["mode"] = "reaction"
            mode_artifacts["min_gap_ms"] = min_gap_ms
            mode_artifacts["candidate_gap_count"] = len(gaps)
            mode_artifacts["reaction_inserted_count"] = len(reactor_segments)
            mode_artifacts["reactor_segment_ids"] = [
                seg.id for seg in renumbered if seg.speaker == "reactor"
            ]

        return renumbered

    def _translate_standard(
        self,
        segments: list[Segment],
        *,
        source_lang: str,
        target_lang: str,
        glossary: list[GlossaryEntry] | None = None,
        options: dict[str, Any] | None = None,
    ) -> list[Segment]:
        """Standard Pass 2: Translate unlocked segments in batches with context & ID recovery."""
        opts = options or {}
        call_llm = self._resolve_callable(opts)
        batch_size = max(1, int(opts.get("batch_size", 12)))
        max_retries = max(0, int(opts.get("max_retries", 2)))
        mode = str(opts.get("mode", "standard")).strip().lower()
        glossary_payload = self._build_glossary_payload(glossary, opts)

        translated_map: dict[int, str] = {}
        ordered = list(segments)
        unlocked_indices = [
            idx
            for idx, seg in enumerate(ordered)
            if not (seg.locked and seg.tgt.strip()) and seg.src.strip()
        ]

        for start in range(0, len(unlocked_indices), batch_size):
            batch_pos = unlocked_indices[start : start + batch_size]
            first_idx = batch_pos[0]
            last_idx = batch_pos[-1]

            ctx_before = [
                {
                    "id": format_seg_id(ordered[i].id),
                    "text": ordered[i].src.strip(),
                }
                for i in range(max(0, first_idx - 3), first_idx)
                if ordered[i].src.strip()
            ]
            ctx_after = [
                {
                    "id": format_seg_id(ordered[i].id),
                    "text": ordered[i].src.strip(),
                }
                for i in range(last_idx + 1, min(len(ordered), last_idx + 4))
                if ordered[i].src.strip()
            ]
            batch_items = [
                {
                    "id": format_seg_id(ordered[i].id),
                    "text": ordered[i].src.strip(),
                    "slot_duration_ms": ordered[i].duration_ms,
                }
                for i in batch_pos
            ]

            results = translate_batch_with_recovery(
                batch_items=batch_items,
                context_before=ctx_before,
                context_after=ctx_after,
                source_lang=source_lang,
                target_lang=target_lang,
                glossary_payload=glossary_payload,
                mode=mode,
                call_llm=call_llm,
                max_retries=max_retries,
            )

            id_to_seg_int = {format_seg_id(ordered[i].id): ordered[i].id for i in batch_pos}
            for item in results:
                seg_int = id_to_seg_int[item["id"]]
                translated_map[seg_int] = item["text"] if item["keep"] else ""

        output: list[Segment] = []
        for seg in ordered:
            if seg.id in translated_map:
                output.append(seg.model_copy(update={"tgt": translated_map[seg.id]}))
            else:
                output.append(seg.model_copy())
        return output

    def translate(
        self,
        segments: list[Segment],
        *,
        source_lang: str,
        target_lang: str,
        glossary: list[GlossaryEntry] | None = None,
        options: dict[str, Any] | None = None,
    ) -> list[Segment]:
        """Dispatch Pass 2 translation across `standard`, `recap`, and `reaction` modes."""
        opts = options or {}
        mode = str(opts.get("mode", "standard")).strip().lower()
        if mode == "recap":
            recap_segments, _cuts = self.generate_recap(
                segments,
                source_lang=source_lang,
                target_lang=target_lang,
                glossary=glossary,
                options=opts,
            )
            return recap_segments
        if mode == "reaction":
            return self.generate_reactions(
                segments,
                source_lang=source_lang,
                target_lang=target_lang,
                glossary=glossary,
                options=opts,
            )
        return self._translate_standard(
            segments,
            source_lang=source_lang,
            target_lang=target_lang,
            glossary=glossary,
            options=opts,
        )
