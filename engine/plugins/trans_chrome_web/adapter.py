"""Resilient Chrome persistent-profile web translator (`patchright` + `selectors.json`).

Implements Skill 05 specifications:
  - Strictly locked to `AUTODUB_EDITION=personal` (`commercial_ok=False, license_verified=False`).
  - Uses `patchright` with `launch_persistent_context` rooted ONLY inside
    `runtime/chrome_profiles/{profile_name}/` (NEVER touches the user's system Chrome User Data).
  - Externalizes 100% of DOM selectors to `selectors.json` with ordered fallback arrays
    and supports remote updating via `update_selectors_from_url()`.
  - Provides `open_for_manual_login()` for first-time Google login and consent dismissal.
  - Before each batch: dismisses popups (<= 3.0s) and inspects login/Captcha selectors;
    if logged out or Captcha appears, raises `PauseRequested(..., status_code="WAITING_USER_ACTION")`.
  - Enforces max 2 concurrent tabs per profile, natural jitter delay (2.5-5.0s), and a hard
    90-second per-batch timeout capturing an error screenshot at
    `workspaces/{project_id}/logs/chrome_err_{ts}.png`.
"""

from __future__ import annotations

import importlib.util
import json
import random
import re
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from engine.contracts.plugin_base import (
    HealthcheckResult,
    PluginKind,
    PluginMetadata,
    Translator,
)
from engine.contracts.schemas import GlossaryDocument, GlossaryEntry, Segment
from engine.plugins.trans_llm_api import (
    format_seg_id,
    translate_batch_with_recovery,
)
from engine.stages.base import PauseRequested
from engine.storage.project_store import atomic_write_json

PLUGIN_MANIFEST = {
    "class_name": "ChromeWebTranslator",
    "metadata": {
        "plugin_id": "translate.chrome_web",
        "name": "Browser Web Translator (Patchright)",
        "kind": "translator",
        "version": "1.0.0",
        "code_license_spdx": "Apache-2.0",
        "weights_license_spdx": "Proprietary-Web-Unofficial",
        "commercial_ok": False,
        "license_verified": False,
        "required_packages": ["patchright"],
        "isolated_extension": None,
    },
}

DEFAULT_SELECTORS_PATH = Path(__file__).resolve().parent / "selectors.json"
DEFAULT_PROFILES_ROOT = (
    Path(__file__).resolve().parents[3] / "runtime" / "chrome_profiles"
)
DEFAULT_BATCH_TIMEOUT_S = 90.0
DEFAULT_POPUP_DISMISS_BUDGET_S = 3.0
MAX_TABS_PER_PROFILE = 2
_SAFE_PROFILE_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")


@dataclass(frozen=True)
class SelectorConfig:
    """Validated target selector group loaded from selectors.json."""

    target_name: str
    url: str
    login_check_selectors: tuple[str, ...]
    captcha_selectors: tuple[str, ...]
    dismiss_popups: tuple[str, ...]
    prompt_input: tuple[str, ...]
    submit_button: tuple[str, ...]
    generating_indicator: tuple[str, ...]
    response_blocks: tuple[str, ...]


def resolve_profile_dir(
    profile_name: str,
    *,
    profiles_root: Path | None = None,
) -> Path:
    """Resolve an isolated Chrome profile directory strictly inside runtime/chrome_profiles/."""
    clean_name = profile_name.strip() or "default"
    if not _SAFE_PROFILE_RE.match(clean_name) or ".." in clean_name:
        raise ValueError(
            f"Unsafe Chrome profile name '{profile_name}'. "
            "Use 1-64 alphanumeric, dot, underscore, or hyphen characters."
        )
    root = (profiles_root or DEFAULT_PROFILES_ROOT).resolve()
    profile_dir = (root / clean_name).resolve()
    try:
        profile_dir.relative_to(root)
    except ValueError as exc:
        raise ValueError(
            f"Chrome profile path '{profile_dir}' escapes allowed root '{root}'."
        ) from exc
    profile_dir.mkdir(parents=True, exist_ok=True)
    return profile_dir


def load_selectors(
    target_name: str = "google_ai_studio",
    *,
    selectors_path: Path | None = None,
) -> SelectorConfig:
    """Load target DOM fallback selectors from external selectors.json."""
    path = (selectors_path or DEFAULT_SELECTORS_PATH).resolve()
    if not path.is_file():
        raise FileNotFoundError(f"Chrome selectors file not found: {path}")

    raw = json.loads(path.read_text(encoding="utf-8"))
    targets = raw.get("targets")
    if not isinstance(targets, dict) or target_name not in targets:
        raise KeyError(
            f"Target '{target_name}' not found in {path}. "
            f"Available targets: {list(targets.keys()) if isinstance(targets, dict) else []}"
        )

    entry = targets[target_name]
    if not isinstance(entry, dict):
        raise ValueError(f"Malformed selector entry for target '{target_name}'.")

    def _tuple_of_strings(key: str, *, required: bool = True) -> tuple[str, ...]:
        val = entry.get(key, [])
        if not isinstance(val, list):
            raise ValueError(f"Selector field '{key}' in '{target_name}' must be a list.")
        items = tuple(str(s).strip() for s in val if str(s).strip())
        if required and not items:
            raise ValueError(f"Selector field '{key}' in '{target_name}' cannot be empty.")
        return items

    url = str(entry.get("url", "")).strip()
    if not url:
        raise ValueError(f"Target '{target_name}' is missing required 'url'.")

    return SelectorConfig(
        target_name=target_name,
        url=url,
        login_check_selectors=_tuple_of_strings("login_check_selectors", required=True),
        captcha_selectors=_tuple_of_strings("captcha_selectors", required=False),
        dismiss_popups=_tuple_of_strings("dismiss_popups", required=False),
        prompt_input=_tuple_of_strings("prompt_input", required=True),
        submit_button=_tuple_of_strings("submit_button", required=True),
        generating_indicator=_tuple_of_strings("generating_indicator", required=False),
        response_blocks=_tuple_of_strings("response_blocks", required=True),
    )


def update_selectors_from_url(
    url: str,
    *,
    selectors_path: Path | None = None,
    timeout_s: float = 15.0,
    http_client: Any | None = None,
) -> Path:
    """Download an updated selectors.json schema and persist it atomically."""
    if not url.startswith(("https://", "http://")):
        raise ValueError(f"Selector update URL must be http(s): '{url}'")
    target_path = (selectors_path or DEFAULT_SELECTORS_PATH).resolve()

    if http_client is not None:
        resp = http_client.get(url, timeout=timeout_s)
        resp.raise_for_status()
        payload = resp.json()
    else:
        import httpx

        with httpx.Client(timeout=timeout_s, follow_redirects=True) as client:
            resp = client.get(url)
            resp.raise_for_status()
            payload = resp.json()

    if not isinstance(payload, dict) or not isinstance(payload.get("targets"), dict):
        raise ValueError("Remote selectors.json must contain a root 'targets' dictionary.")

    atomic_write_json(target_path, payload)
    return target_path


class ChromeWebTranslator(Translator):
    """Patchright-based browser translator with persistent profile and PauseRequested recovery."""

    metadata = PluginMetadata.model_validate(PLUGIN_MANIFEST["metadata"])

    def __init__(
        self,
        *,
        selectors_path: Path | None = None,
        profiles_root: Path | None = None,
    ) -> None:
        super().__init__()
        self._selectors_path = (selectors_path or DEFAULT_SELECTORS_PATH).resolve()
        self._profiles_root = (profiles_root or DEFAULT_PROFILES_ROOT).resolve()
        self._playwright_cm: Any = None
        self._context: Any = None

    def healthcheck(self) -> HealthcheckResult:
        """Verify patchright via find_spec and validate selectors.json."""
        missing = self.find_missing_packages()
        if missing:
            return HealthcheckResult(
                ok=False,
                plugin_id=self.metadata.plugin_id,
                detail=(
                    "Missing 'patchright' (personal edition only). "
                    "Install via: pip install patchright && patchright install chrome"
                ),
                missing_packages=missing,
            )
        try:
            load_selectors("google_ai_studio", selectors_path=self._selectors_path)
        except Exception as exc:
            return HealthcheckResult(
                ok=False,
                plugin_id=self.metadata.plugin_id,
                detail=f"Invalid selectors.json: {exc}",
                missing_packages=[],
            )
        return HealthcheckResult(
            ok=True,
            plugin_id=self.metadata.plugin_id,
            detail="Patchright Chrome web translator ready (AUTODUB_EDITION=personal only).",
            missing_packages=[],
        )

    def load(self, device: str = "cpu") -> None:
        """Mark plugin ready; browser context launches lazily per session."""
        self._device = device
        self._loaded = True

    def unload(self) -> None:
        """Close any open persistent browser context cleanly."""
        if self._context is not None:
            try:
                self._context.close()
            except Exception as exc:
                _ = exc
            self._context = None
        if self._playwright_cm is not None:
            try:
                self._playwright_cm.__exit__(None, None, None)
            except Exception as exc:
                _ = exc
            self._playwright_cm = None
        self._loaded = False
        self._device = None

    def _launch_persistent(
        self,
        profile_name: str,
        *,
        headless: bool = False,
        channel: str = "chrome",
        context_factory: Callable[..., Any] | None = None,
    ) -> Any:
        """Open a persistent browser context inside runtime/chrome_profiles/{profile_name}/."""
        profile_dir = resolve_profile_dir(profile_name, profiles_root=self._profiles_root)
        if callable(context_factory):
            self._context = context_factory(
                user_data_dir=str(profile_dir),
                channel=channel,
                headless=headless,
            )
            return self._context

        if importlib.util.find_spec("patchright") is None:
            raise ModuleNotFoundError(
                "Optional package 'patchright' is not installed. "
                "Install via: pip install patchright"
            )

        from patchright.sync_api import sync_playwright

        self._playwright_cm = sync_playwright()
        pw = self._playwright_cm.__enter__()
        self._context = pw.chromium.launch_persistent_context(
            user_data_dir=str(profile_dir),
            channel=channel,
            headless=headless,
            viewport={"width": 1280, "height": 860},
        )
        return self._context

    def open_for_manual_login(
        self,
        profile_name: str = "default",
        *,
        target_name: str = "google_ai_studio",
        target_url: str | None = None,
        wait_for_close: bool = True,
        context_factory: Callable[..., Any] | None = None,
    ) -> Path:
        """Launch visible Chrome persistent profile for one-time manual login & consent."""
        cfg = load_selectors(target_name, selectors_path=self._selectors_path)
        profile_dir = resolve_profile_dir(profile_name, profiles_root=self._profiles_root)
        context = self._launch_persistent(
            profile_name,
            headless=False,
            context_factory=context_factory,
        )
        page = context.pages[0] if getattr(context, "pages", None) else context.new_page()
        page.goto(target_url or cfg.url, wait_until="domcontentloaded")
        if wait_for_close and hasattr(page, "wait_for_event"):
            try:
                page.wait_for_event("close", timeout=0)
            except Exception as exc:
                _ = exc
            finally:
                self.unload()
        return profile_dir

    @staticmethod
    def _find_visible_selector(page: Any, selectors: tuple[str, ...]) -> str | None:
        """Return the first selector from fallback list that matches a visible DOM node."""
        for selector in selectors:
            try:
                locator = page.locator(selector).first
                if locator.is_visible(timeout=250):
                    return selector
            except Exception:
                continue
        return None

    @staticmethod
    def _dismiss_popups(
        page: Any,
        selectors: tuple[str, ...],
        *,
        budget_s: float = DEFAULT_POPUP_DISMISS_BUDGET_S,
    ) -> int:
        """Click any visible popup dismissal button within a bounded 3-second budget."""
        dismissed = 0
        deadline = time.monotonic() + max(0.1, float(budget_s))
        while time.monotonic() < deadline:
            clicked_any = False
            for selector in selectors:
                if time.monotonic() >= deadline:
                    break
                try:
                    locator = page.locator(selector).first
                    if locator.is_visible(timeout=200):
                        locator.click(timeout=500)
                        dismissed += 1
                        clicked_any = True
                except Exception:
                    continue
            if not clicked_any:
                break
        return dismissed

    @staticmethod
    def _ensure_authenticated(page: Any, cfg: SelectorConfig) -> None:
        """Raise PauseRequested(WAITING_USER_ACTION) if logged out or Captcha appears."""
        captcha_hit = ChromeWebTranslator._find_visible_selector(page, cfg.captcha_selectors)
        if captcha_hit is not None:
            raise PauseRequested(
                f"WAITING_USER_ACTION: Captcha detected ({captcha_hit}). "
                "Complete verification in Chrome window and click Resume.",
                status_code="WAITING_USER_ACTION",
            )
        login_hit = ChromeWebTranslator._find_visible_selector(page, cfg.login_check_selectors)
        if login_hit is not None:
            raise PauseRequested(
                f"WAITING_USER_ACTION: Chrome session signed out ({login_hit}). "
                "Log in inside the persistent Chrome window and click Resume.",
                status_code="WAITING_USER_ACTION",
            )

    @staticmethod
    def _capture_error_screenshot(page: Any, project_dir: Path | None) -> Path | None:
        """Capture error screenshot into workspaces/{project_id}/logs/chrome_err_{ts}.png."""
        if project_dir is None:
            return None
        logs_dir = project_dir / "logs"
        logs_dir.mkdir(parents=True, exist_ok=True)
        shot_path = logs_dir / f"chrome_err_{int(time.time())}.png"
        try:
            page.screenshot(path=str(shot_path), full_page=True)
            return shot_path
        except Exception:
            return None

    def _send_prompt_on_page(
        self,
        page: Any,
        cfg: SelectorConfig,
        *,
        combined_prompt: str,
        timeout_s: float = DEFAULT_BATCH_TIMEOUT_S,
        project_dir: Path | None = None,
        popup_budget_s: float = DEFAULT_POPUP_DISMISS_BUDGET_S,
        poll_interval_s: float = 0.25,
    ) -> str:
        """Submit one prompt batch on the active browser page with 90s hard timeout."""
        self._dismiss_popups(page, cfg.dismiss_popups, budget_s=popup_budget_s)
        self._ensure_authenticated(page, cfg)

        input_sel = self._find_visible_selector(page, cfg.prompt_input)
        if input_sel is None:
            shot = self._capture_error_screenshot(page, project_dir)
            raise RuntimeError(
                f"No prompt input matched selectors.json ({cfg.prompt_input}). "
                f"Screenshot: {shot}"
            )

        prev_response_count = 0
        for sel in cfg.response_blocks:
            try:
                cnt = int(page.locator(sel).count())
                if cnt > prev_response_count:
                    prev_response_count = cnt
            except Exception:
                continue

        input_loc = page.locator(input_sel).first
        input_loc.click(timeout=2000)
        input_loc.fill(combined_prompt)

        submit_sel = self._find_visible_selector(page, cfg.submit_button)
        if submit_sel is None:
            shot = self._capture_error_screenshot(page, project_dir)
            raise RuntimeError(
                f"No submit button matched selectors.json ({cfg.submit_button}). "
                f"Screenshot: {shot}"
            )
        page.locator(submit_sel).first.click(timeout=2000)

        deadline = time.monotonic() + max(0.05, float(timeout_s))
        saw_generating = False
        while time.monotonic() < deadline:
            self._ensure_authenticated(page, cfg)
            is_generating = (
                self._find_visible_selector(page, cfg.generating_indicator) is not None
            )
            if is_generating:
                saw_generating = True
                time.sleep(min(poll_interval_s, max(0.01, deadline - time.monotonic())))
                continue

            for sel in cfg.response_blocks:
                try:
                    loc = page.locator(sel)
                    count = int(loc.count())
                    if count > prev_response_count or (saw_generating and count > 0):
                        text = str(loc.nth(count - 1).inner_text()).strip()
                        if text:
                            return text
                except Exception:
                    continue

            time.sleep(min(poll_interval_s, max(0.01, deadline - time.monotonic())))

        shot = self._capture_error_screenshot(page, project_dir)
        raise TimeoutError(
            f"Chrome web translation batch timed out after {timeout_s:.1f}s. "
            f"Error screenshot saved to: {shot}"
        )

    def run_translation_session(
        self,
        segments: list[Segment],
        *,
        source_lang: str,
        target_lang: str,
        glossary: list[GlossaryEntry] | None = None,
        options: dict[str, Any] | None = None,
    ) -> list[Segment]:
        """Run a resilient multi-batch translation session over a persistent Chrome profile."""
        opts = dict(options or {})
        profile_name = str(
            opts.get("profile_name") or opts.get("chrome_profile") or "default"
        )
        target_name = str(opts.get("target_name", "google_ai_studio"))
        batch_size = max(1, int(opts.get("batch_size", 20)))
        max_retries = max(0, int(opts.get("max_retries", 2)))
        batch_timeout_s = float(opts.get("batch_timeout_s", DEFAULT_BATCH_TIMEOUT_S))
        popup_budget_s = float(opts.get("popup_budget_s", DEFAULT_POPUP_DISMISS_BUDGET_S))
        poll_interval_s = float(opts.get("poll_interval_s", 0.25))
        jitter_min_s = float(opts.get("jitter_min_s", 2.5))
        jitter_max_s = float(opts.get("jitter_max_s", 5.0))
        max_tabs = min(MAX_TABS_PER_PROFILE, max(1, int(opts.get("max_tabs", 1))))
        mode = str(opts.get("mode", "standard")).strip().lower()
        project_dir_raw = opts.get("project_dir")
        project_dir = Path(str(project_dir_raw)) if project_dir_raw else None
        context_factory = opts.get("context_factory")

        cfg = load_selectors(target_name, selectors_path=self._selectors_path)
        context = self._launch_persistent(
            profile_name,
            headless=bool(opts.get("headless", False)),
            context_factory=context_factory if callable(context_factory) else None,
        )

        try:
            existing_pages = list(getattr(context, "pages", []) or [])
            while len(existing_pages) > max_tabs:
                extra_page = existing_pages.pop()
                try:
                    extra_page.close()
                except Exception as exc:
                    _ = exc
            page = existing_pages[0] if existing_pages else context.new_page()
            page.goto(cfg.url, wait_until="domcontentloaded")

            glossary_doc = opts.get("glossary_doc")
            glossary_payload: dict[str, Any] = {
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

            ordered = list(segments)
            unlocked_indices = [
                idx
                for idx, seg in enumerate(ordered)
                if not (seg.locked and seg.tgt.strip()) and seg.src.strip()
            ]
            translated_map: dict[int, str] = {}
            call_count = 0

            def _browser_call_llm(system_prompt: str, user_prompt: str) -> str:
                nonlocal call_count
                if call_count > 0 and jitter_max_s > 0:
                    low = max(0.0, min(jitter_min_s, jitter_max_s))
                    high = max(low, jitter_max_s)
                    time.sleep(random.uniform(low, high))
                call_count += 1
                combined = f"{system_prompt}\n\nINPUT JSON:\n{user_prompt}"
                return self._send_prompt_on_page(
                    page,
                    cfg,
                    combined_prompt=combined,
                    timeout_s=batch_timeout_s,
                    project_dir=project_dir,
                    popup_budget_s=popup_budget_s,
                    poll_interval_s=poll_interval_s,
                )

            for start in range(0, len(unlocked_indices), batch_size):
                batch_pos = unlocked_indices[start : start + batch_size]
                first_idx = batch_pos[0]
                last_idx = batch_pos[-1]

                ctx_before = [
                    {"id": format_seg_id(ordered[i].id), "text": ordered[i].src.strip()}
                    for i in range(max(0, first_idx - 3), first_idx)
                    if ordered[i].src.strip()
                ]
                ctx_after = [
                    {"id": format_seg_id(ordered[i].id), "text": ordered[i].src.strip()}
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
                    call_llm=_browser_call_llm,
                    max_retries=max_retries,
                )

                id_to_seg_int = {
                    format_seg_id(ordered[i].id): ordered[i].id for i in batch_pos
                }
                for item in results:
                    seg_int = id_to_seg_int[item["id"]]
                    translated_map[seg_int] = item["text"] if item["keep"] else ""

            return [
                (
                    seg.model_copy(update={"tgt": translated_map[seg.id]})
                    if seg.id in translated_map
                    else seg.model_copy()
                )
                for seg in ordered
            ]
        finally:
            if not bool(opts.get("keep_open_on_exit", False)):
                self.unload()

    def translate(
        self,
        segments: list[Segment],
        *,
        source_lang: str,
        target_lang: str,
        glossary: list[GlossaryEntry] | None = None,
        options: dict[str, Any] | None = None,
    ) -> list[Segment]:
        """Implement Translator interface via resilient Chrome persistent session."""
        return self.run_translation_session(
            segments,
            source_lang=source_lang,
            target_lang=target_lang,
            glossary=glossary,
            options=options,
        )
