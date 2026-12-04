"""AutoDub Studio v2 — Commercial & Personal Build Compliance Gate (`scripts/check_compliance.py`).

Implements Skill 06 section 4 using pure Python standard library (zero heavy imports):
  1. Scans all plugin manifests across `engine/plugins/` (top-level modules & packages)
     and isolated extensions under `extensions/*/plugin.json`.
  2. Scans `runtime/model_catalog.json` ensuring every model's `license_id` exists in
     `compliance/third_party_licenses.json` and has a valid 64-char SHA-256.
  3. Verifies every `notice_file` declared in `compliance/third_party_licenses.json`
     exists on disk inside `compliance/notices/`.
  4. Inspects bundled FFmpeg in `runtime/bin/` (or explicit `--ffmpeg-path` / system PATH)
     via `subprocess.run([ffmpeg, "-version"], shell=False)` to detect forbidden
     `--enable-gpl`, `--enable-libx264`, or `--enable-libx265` flags.
  5. In `--edition commercial`, exits with code 1 (blocking build) whenever ANY scanned
     component has `commercial_ok == False`, `license_verified == False`, missing ledger
     or notice file, or GPL FFmpeg.
"""

from __future__ import annotations

import argparse
import ast
import json
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

_SHA256_RE = re.compile(r"^[0-9a-fA-F]{64}$")
_GPL_FLAGS = ("--enable-gpl", "--enable-libx264", "--enable-libx265")


@dataclass
class ComplianceViolation:
    """Single compliance failure discovered during audit."""

    code: str
    target: str
    message: str

    def to_dict(self) -> dict[str, str]:
        return {
            "code": self.code,
            "target": self.target,
            "message": self.message,
        }


@dataclass
class ComplianceReport:
    """Structured audit summary returned by `run_compliance_check()`."""

    edition: str
    repo_root: str
    plugins_checked: list[str] = field(default_factory=list)
    extensions_checked: list[str] = field(default_factory=list)
    models_checked: list[str] = field(default_factory=list)
    ffmpeg_checked: str | None = None
    ffmpeg_is_gpl: bool | None = None
    violations: list[ComplianceViolation] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        """Return True only when zero compliance violations were detected."""
        return len(self.violations) == 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "passed": self.passed,
            "edition": self.edition,
            "repo_root": self.repo_root,
            "plugins_checked": self.plugins_checked,
            "extensions_checked": self.extensions_checked,
            "models_checked": self.models_checked,
            "ffmpeg_checked": self.ffmpeg_checked,
            "ffmpeg_is_gpl": self.ffmpeg_is_gpl,
            "violation_count": len(self.violations),
            "violations": [v.to_dict() for v in self.violations],
            "warnings": self.warnings,
        }


def _extract_literal_manifest(py_file: Path) -> dict[str, Any] | None:
    """Safely AST-parse top-level `PLUGIN_MANIFEST` dict without importing the module."""
    source = py_file.read_text(encoding="utf-8")
    tree = ast.parse(source, filename=str(py_file))
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id == "PLUGIN_MANIFEST":
                    try:
                        value = ast.literal_eval(node.value)
                    except (ValueError, SyntaxError):
                        return None
                    if isinstance(value, dict):
                        return value
    return None


def _extract_builtin_registry_specs(init_file: Path) -> list[dict[str, Any]]:
    """Safely AST-parse `PluginMetadata(...)` calls inside `BUILTIN_PLUGIN_SPECS`."""
    if not init_file.is_file():
        return []
    source = init_file.read_text(encoding="utf-8")
    tree = ast.parse(source, filename=str(init_file))
    results: list[dict[str, Any]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            func_name = ""
            if isinstance(node.func, ast.Name):
                func_name = node.func.id
            elif isinstance(node.func, ast.Attribute):
                func_name = node.func.attr
            if func_name != "PluginMetadata":
                continue
            meta: dict[str, Any] = {}
            for kw in node.keywords:
                if kw.arg is None:
                    continue
                try:
                    meta[kw.arg] = ast.literal_eval(kw.value)
                except (ValueError, SyntaxError):
                    if isinstance(kw.value, ast.Attribute):
                        meta[kw.arg] = kw.value.attr.lower()
            if meta.get("plugin_id"):
                results.append(meta)
    return results


def discover_engine_plugins(plugins_dir: Path) -> list[tuple[Path, dict[str, Any]]]:
    """Discover plugin metadata across PLUGIN_MANIFEST modules and BUILTIN_PLUGIN_SPECS."""
    discovered: list[tuple[Path, dict[str, Any]]] = []
    if not plugins_dir.is_dir():
        return discovered

    candidates: list[Path] = []
    for item in sorted(plugins_dir.iterdir()):
        if item.name.startswith("_"):
            continue
        if item.is_file() and item.suffix == ".py":
            candidates.append(item)
        elif item.is_dir():
            for sub_name in ("plugin.py", "adapter.py", "__init__.py"):
                sub_file = item / sub_name
                if sub_file.is_file():
                    candidates.append(sub_file)

    seen_ids: set[str] = set()
    for py_file in candidates:
        manifest = _extract_literal_manifest(py_file)
        if not manifest:
            continue
        meta = manifest.get("metadata")
        if not isinstance(meta, dict):
            continue
        plugin_id = str(meta.get("plugin_id", "")).strip()
        if plugin_id and plugin_id not in seen_ids:
            seen_ids.add(plugin_id)
            discovered.append((py_file, meta))

    init_file = plugins_dir / "__init__.py"
    for meta in _extract_builtin_registry_specs(init_file):
        plugin_id = str(meta.get("plugin_id", "")).strip()
        if plugin_id and plugin_id not in seen_ids:
            seen_ids.add(plugin_id)
            discovered.append((init_file, meta))

    return discovered


def discover_extensions(extensions_dir: Path) -> list[tuple[Path, dict[str, Any]]]:
    """Load all `extensions/*/plugin.json` manifests."""
    discovered: list[tuple[Path, dict[str, Any]]] = []
    if not extensions_dir.is_dir():
        return discovered
    for ext_dir in sorted(extensions_dir.iterdir()):
        if not ext_dir.is_dir() or ext_dir.name.startswith("_"):
            continue
        manifest_file = ext_dir / "plugin.json"
        if manifest_file.is_file():
            data = json.loads(manifest_file.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                discovered.append((manifest_file, data))
    return discovered


def inspect_ffmpeg_gpl(ffmpeg_path: Path) -> tuple[bool, str]:
    """Run `ffmpeg -version` (shell=False) and check for GPL / x264 / x265 flags."""
    kwargs: dict[str, Any] = {
        "capture_output": True,
        "text": True,
        "encoding": "utf-8",
        "errors": "replace",
        "timeout": 10.0,
    }
    if sys.platform == "win32":
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)

    proc = subprocess.run([str(ffmpeg_path), "-version"], shell=False, **kwargs)
    combined = f"{proc.stdout}\n{proc.stderr}"
    if proc.returncode != 0:
        raise RuntimeError(
            f"FFmpeg probe failed for '{ffmpeg_path}' (code={proc.returncode}): {combined[-300:]}"
        )
    lower = combined.lower()
    found_flags = [flag for flag in _GPL_FLAGS if flag in lower]
    return (len(found_flags) > 0), ", ".join(found_flags)


def _resolve_ffmpeg_for_audit(
    repo_root: Path,
    *,
    explicit_ffmpeg: Path | None,
    check_system_ffmpeg: bool,
) -> Path | None:
    """Prefer explicit path, then bundled runtime/bin/ffmpeg, then optional system PATH."""
    if explicit_ffmpeg is not None:
        return explicit_ffmpeg
    for name in ("ffmpeg.exe", "ffmpeg"):
        bundled = repo_root / "runtime" / "bin" / name
        if bundled.is_file():
            return bundled
    if check_system_ffmpeg:
        found = shutil.which("ffmpeg")
        if found:
            return Path(found)
    return None


def run_compliance_check(
    repo_root: Path,
    *,
    edition: str = "commercial",
    ffmpeg_path: Path | None = None,
    check_system_ffmpeg: bool = True,
    only_plugins: set[str] | None = None,
    skip_catalog: bool = False,
) -> ComplianceReport:
    """Audit plugins, extensions, model_catalog, notices, and FFmpeg against license policy."""
    normalized_edition = edition.strip().lower()
    if normalized_edition not in {"personal", "commercial"}:
        raise ValueError(f"Unsupported edition '{edition}'. Expected 'personal' or 'commercial'.")

    root = repo_root.resolve()
    report = ComplianceReport(edition=normalized_edition, repo_root=str(root))

    ledger_path = root / "compliance" / "third_party_licenses.json"
    if not ledger_path.is_file():
        report.violations.append(
            ComplianceViolation(
                code="MISSING_LEDGER",
                target=str(ledger_path),
                message="compliance/third_party_licenses.json does not exist.",
            )
        )
        return report

    ledger_raw = json.loads(ledger_path.read_text(encoding="utf-8"))
    ledger: dict[str, dict[str, Any]] = {}
    for entry in ledger_raw.get("entries", []):
        if isinstance(entry, dict) and entry.get("plugin_id"):
            pid = str(entry["plugin_id"])
            ledger[pid] = entry

            # Validate every declared notice_file exists under compliance/notices/
            notice_rel = entry.get("notice_file")
            if notice_rel:
                notice_path = (root / str(notice_rel)).resolve()
                if not notice_path.is_file() or notice_path.stat().st_size == 0:
                    report.violations.append(
                        ComplianceViolation(
                            code="MISSING_NOTICE_FILE",
                            target=pid,
                            message=(
                                f"Notice file '{notice_rel}' declared for '{pid}' is missing or empty."
                            ),
                        )
                    )

    # 1. Scan engine/plugins/ manifests
    for py_file, meta in discover_engine_plugins(root / "engine" / "plugins"):
        pid = str(meta.get("plugin_id", "")).strip()
        if only_plugins is not None and pid not in only_plugins:
            continue
        report.plugins_checked.append(pid)

        record = ledger.get(pid)
        if record is None:
            report.violations.append(
                ComplianceViolation(
                    code="UNTRACKED_PLUGIN",
                    target=pid,
                    message=f"Plugin '{pid}' ({py_file.name}) is missing from third_party_licenses.json.",
                )
            )
            continue

        if record.get("category") == "prohibited_reference":
            report.violations.append(
                ComplianceViolation(
                    code="PROHIBITED_REFERENCE",
                    target=pid,
                    message=f"Prohibited GPL reference '{pid}' must never be registered.",
                )
            )
            continue

        if normalized_edition == "commercial":
            effective_commercial = bool(meta.get("commercial_ok")) and bool(
                record.get("commercial_ok")
            )
            effective_verified = bool(meta.get("license_verified")) and bool(
                record.get("license_verified")
            )
            if not effective_commercial:
                report.violations.append(
                    ComplianceViolation(
                        code="COMMERCIAL_NOT_OK",
                        target=pid,
                        message=(
                            f"Plugin '{pid}' has commercial_ok=False "
                            f"(code={record.get('code_license_spdx')}, "
                            f"weights={record.get('weights_license_spdx')})."
                        ),
                    )
                )
            elif not effective_verified:
                report.violations.append(
                    ComplianceViolation(
                        code="LICENSE_UNVERIFIED",
                        target=pid,
                        message=(
                            f"Plugin '{pid}' has license_verified=False and requires legal audit."
                        ),
                    )
                )

    # 2. Scan extensions/*/plugin.json
    for ext_manifest, data in discover_extensions(root / "extensions"):
        pid = str(data.get("plugin_id", "")).strip()
        if only_plugins is not None and pid not in only_plugins:
            continue
        report.extensions_checked.append(pid)

        record = ledger.get(pid)
        if record is None:
            report.violations.append(
                ComplianceViolation(
                    code="UNTRACKED_EXTENSION",
                    target=pid or str(ext_manifest),
                    message=f"Extension '{ext_manifest}' is missing from third_party_licenses.json.",
                )
            )
            continue

        if normalized_edition == "commercial":
            effective_commercial = bool(data.get("commercial_ok")) and bool(
                record.get("commercial_ok")
            )
            effective_verified = bool(data.get("license_verified")) and bool(
                record.get("license_verified")
            )
            if not effective_commercial:
                report.violations.append(
                    ComplianceViolation(
                        code="COMMERCIAL_NOT_OK",
                        target=pid,
                        message=f"Extension '{pid}' has commercial_ok=False.",
                    )
                )
            elif not effective_verified:
                report.violations.append(
                    ComplianceViolation(
                        code="LICENSE_UNVERIFIED",
                        target=pid,
                        message=f"Extension '{pid}' has license_verified=False.",
                    )
                )

    # 3. Scan runtime/model_catalog.json
    catalog_path = root / "runtime" / "model_catalog.json"
    if not skip_catalog:
        if not catalog_path.is_file():
            report.violations.append(
                ComplianceViolation(
                    code="MISSING_MODEL_CATALOG",
                    target=str(catalog_path),
                    message="runtime/model_catalog.json is missing.",
                )
            )
        else:
            catalog_raw = json.loads(catalog_path.read_text(encoding="utf-8"))
            for model in catalog_raw.get("models", []):
                if not isinstance(model, dict):
                    continue
                mid = str(model.get("model_id", "")).strip()
                license_id = str(model.get("license_id", "")).strip()
                sha_raw = model.get("sha256")
                sha = str(sha_raw).strip() if sha_raw is not None else ""
                is_verified = bool(model.get("verified", False))
                if only_plugins is not None and license_id not in only_plugins:
                    continue
                report.models_checked.append(mid)

                if sha and not _SHA256_RE.match(sha):
                    report.violations.append(
                        ComplianceViolation(
                            code="INVALID_MODEL_SHA256",
                            target=mid,
                            message=f"Model '{mid}' has invalid SHA-256 digest '{sha}'.",
                        )
                    )
                elif not sha or not is_verified:
                    if normalized_edition == "commercial":
                        report.violations.append(
                            ComplianceViolation(
                                code="MODEL_SHA256_UNVERIFIED",
                                target=mid,
                                message=(
                                    f"Model '{mid}' has unverified upstream checksum "
                                    f"(sha256={sha_raw!r}, verified={is_verified})."
                                ),
                            )
                        )
                    else:
                        report.warnings.append(
                            f"Model '{mid}' has sha256=null/verified=false in model_catalog.json; "
                            "verify official upstream SHA-256 before downloading."
                        )

                record = ledger.get(license_id)
                if record is None:
                    report.violations.append(
                        ComplianceViolation(
                            code="UNTRACKED_MODEL_LICENSE",
                            target=mid,
                            message=(
                                f"Model '{mid}' references unknown license_id '{license_id}'."
                            ),
                        )
                    )
                    continue

                if normalized_edition == "commercial":
                    if not bool(record.get("commercial_ok")):
                        report.violations.append(
                            ComplianceViolation(
                                code="COMMERCIAL_MODEL_BLOCKED",
                                target=mid,
                                message=(
                                    f"Model '{mid}' ({license_id}) has commercial_ok=False "
                                    f"(weights={record.get('weights_license_spdx')})."
                                ),
                            )
                        )
                    elif not bool(record.get("license_verified")):
                        report.violations.append(
                            ComplianceViolation(
                                code="MODEL_LICENSE_UNVERIFIED",
                                target=mid,
                                message=(
                                    f"Model '{mid}' ({license_id}) has license_verified=False."
                                ),
                            )
                        )

    # 4. Inspect FFmpeg binary for --enable-gpl
    ffmpeg_bin = _resolve_ffmpeg_for_audit(
        root,
        explicit_ffmpeg=ffmpeg_path,
        check_system_ffmpeg=check_system_ffmpeg,
    )
    if ffmpeg_bin is not None:
        report.ffmpeg_checked = str(ffmpeg_bin)
        try:
            is_gpl, flags_str = inspect_ffmpeg_gpl(ffmpeg_bin)
            report.ffmpeg_is_gpl = is_gpl
            if is_gpl and normalized_edition == "commercial":
                report.violations.append(
                    ComplianceViolation(
                        code="FFMPEG_GPL_FORBIDDEN",
                        target=str(ffmpeg_bin),
                        message=(
                            f"FFmpeg binary contains forbidden GPL flags ({flags_str}). "
                            "Commercial builds MUST bundle LGPL FFmpeg only."
                        ),
                    )
                )
        except Exception as exc:
            if normalized_edition == "commercial":
                report.violations.append(
                    ComplianceViolation(
                        code="FFMPEG_PROBE_FAILED",
                        target=str(ffmpeg_bin),
                        message=str(exc),
                    )
                )
            else:
                report.warnings.append(str(exc))
    else:
        report.warnings.append("No FFmpeg binary found in runtime/bin/ or system PATH.")

    return report


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint for CI and Windows release build scripts."""
    parser = argparse.ArgumentParser(
        description="AutoDub Studio v2 compliance gate (plugins, extensions, models, notices, FFmpeg)."
    )
    parser.add_argument(
        "--edition",
        choices=("personal", "commercial"),
        default="commercial",
        help="Target distribution edition to audit (default: commercial).",
    )
    parser.add_argument(
        "--repo-root",
        type=Path,
        default=Path(__file__).resolve().parents[1],
        help="Repository root directory.",
    )
    parser.add_argument(
        "--ffmpeg-path",
        type=Path,
        default=None,
        help="Optional explicit path to ffmpeg binary to inspect for --enable-gpl.",
    )
    parser.add_argument(
        "--no-system-ffmpeg",
        action="store_true",
        help="Only check runtime/bin/ffmpeg and skip system PATH lookup.",
    )
    parser.add_argument(
        "--only-plugins",
        type=str,
        default="",
        help="Optional comma-separated list of plugin/license IDs to scope the audit.",
    )
    parser.add_argument(
        "--skip-catalog",
        action="store_true",
        help="Skip runtime/model_catalog.json checks.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Emit machine-readable JSON compliance report to stdout.",
    )
    args = parser.parse_args(argv)

    only_set = (
        {item.strip() for item in args.only_plugins.split(",") if item.strip()}
        if args.only_plugins.strip()
        else None
    )
    report = run_compliance_check(
        args.repo_root,
        edition=args.edition,
        ffmpeg_path=args.ffmpeg_path,
        check_system_ffmpeg=not args.no_system_ffmpeg,
        only_plugins=only_set,
        skip_catalog=args.skip_catalog,
    )

    if args.json:
        print(json.dumps(report.to_dict(), ensure_ascii=False, indent=2))
    else:
        status_label = "PASS" if report.passed else "FAIL"
        print(
            f"[COMPLIANCE {status_label}] edition={report.edition} "
            f"plugins={len(report.plugins_checked)} "
            f"extensions={len(report.extensions_checked)} "
            f"models={len(report.models_checked)} "
            f"violations={len(report.violations)}"
        )
        for violation in report.violations:
            print(f"  - [{violation.code}] {violation.target}: {violation.message}")
        for warning in report.warnings:
            print(f"  * [WARN] {warning}")

    return 0 if report.passed else 1


if __name__ == "__main__":
    sys.exit(main())
