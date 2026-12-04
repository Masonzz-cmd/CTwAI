"""Plugin registry with lazy discovery and 2-lock commercial edition gating.

In `AUTODUB_EDITION=commercial`, loading a plugin is ONLY permitted when BOTH:
  1. `commercial_ok is True` AND `license_verified is True` on the plugin metadata, AND
  2. A matching entry exists in `compliance/third_party_licenses.json` with
     `commercial_ok is True` AND `license_verified is True`.
Any violation raises `LicenseError`.
"""

from __future__ import annotations

import ast
import importlib
import importlib.util
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from engine.contracts.plugin_base import BasePlugin, PluginKind, PluginMetadata
from engine.contracts.schemas import Edition, LicenseRecord
from engine.core.config import get_edition

DEFAULT_COMPLIANCE_FILE = (
    Path(__file__).resolve().parents[2] / "compliance" / "third_party_licenses.json"
)


class LicenseError(RuntimeError):
    """Raised when a plugin violates the 2-lock edition or compliance ledger gate."""


class PluginNotFoundError(KeyError):
    """Raised when requesting an unregistered plugin_id."""


@dataclass(frozen=True)
class RegisteredPlugin:
    """Lazy registration record holding plugin metadata and deferred loader."""

    metadata: PluginMetadata
    module_path: str | None = None
    class_name: str | None = None
    factory: Callable[[], BasePlugin] | None = None


@dataclass(frozen=True)
class GateDecision:
    """Result of evaluating a plugin against the active edition gate and packages."""

    allowed: bool
    edition: Edition
    plugin_id: str
    reason: str
    missing_packages: tuple[str, ...] = ()


class PluginRegistry:
    """Central registry enforcing lazy discovery and 2-lock license compliance."""

    def __init__(self, compliance_path: Path | None = None) -> None:
        self._compliance_path: Path = compliance_path or DEFAULT_COMPLIANCE_FILE
        self._ledger: dict[str, LicenseRecord] = {}
        self._entries: dict[str, RegisteredPlugin] = {}
        self.reload_compliance_ledger()

    @property
    def compliance_path(self) -> Path:
        """Return the path to the loaded third_party_licenses.json ledger."""
        return self._compliance_path

    def reload_compliance_ledger(self) -> dict[str, LicenseRecord]:
        """Load and validate compliance/third_party_licenses.json using UTF-8."""
        if not self._compliance_path.exists():
            raise FileNotFoundError(
                f"Compliance ledger not found at {self._compliance_path}"
            )
        raw = json.loads(self._compliance_path.read_text(encoding="utf-8"))
        records: dict[str, LicenseRecord] = {}
        for item in raw.get("entries", []):
            record = LicenseRecord.model_validate(item)
            records[record.plugin_id] = record
        self._ledger = records
        return dict(self._ledger)

    def get_ledger_record(self, plugin_id: str) -> LicenseRecord | None:
        """Return the compliance ledger record for plugin_id if present."""
        return self._ledger.get(plugin_id)

    @staticmethod
    def find_missing_packages(required_packages: list[str]) -> tuple[str, ...]:
        """Inspect optional packages via importlib.util.find_spec without importing them."""
        missing: list[str] = []
        for package_name in required_packages:
            if importlib.util.find_spec(package_name) is None:
                missing.append(package_name)
        return tuple(missing)

    def register_lazy(
        self,
        metadata: PluginMetadata,
        *,
        module_path: str | None = None,
        class_name: str | None = None,
        factory: Callable[[], BasePlugin] | None = None,
        require_ledger_entry: bool = True,
    ) -> None:
        """Register a plugin lazily without importing heavy dependencies.

        Every plugin must exist in compliance/third_party_licenses.json and must
        never belong to the `prohibited_reference` category (such as pyVideoTrans).
        """
        if factory is None and (not module_path or not class_name):
            raise ValueError(
                "register_lazy requires either factory or both module_path and class_name."
            )
        ledger_record = self._ledger.get(metadata.plugin_id)
        if require_ledger_entry and ledger_record is None:
            raise LicenseError(
                f"Plugin '{metadata.plugin_id}' cannot be registered because it is "
                f"missing from {self._compliance_path.name}."
            )
        if ledger_record is not None and ledger_record.category == "prohibited_reference":
            raise LicenseError(
                f"Plugin '{metadata.plugin_id}' is marked as prohibited_reference "
                f"({ledger_record.code_license_spdx}) and cannot be registered."
            )
        self._entries[metadata.plugin_id] = RegisteredPlugin(
            metadata=metadata,
            module_path=module_path,
            class_name=class_name,
            factory=factory,
        )

    def evaluate_gate(
        self,
        metadata: PluginMetadata,
        edition: Edition | None = None,
    ) -> GateDecision:
        """Evaluate whether a plugin is permitted under the active edition."""
        active_edition = edition if edition is not None else get_edition()
        plugin_id = metadata.plugin_id
        missing_pkgs = self.find_missing_packages(metadata.required_packages)

        if active_edition is Edition.PERSONAL:
            return GateDecision(
                allowed=True,
                edition=active_edition,
                plugin_id=plugin_id,
                reason="Allowed in personal edition.",
                missing_packages=missing_pkgs,
            )

        ledger_record = self._ledger.get(plugin_id)
        if ledger_record is None:
            return GateDecision(
                allowed=False,
                edition=active_edition,
                plugin_id=plugin_id,
                reason=(
                    f"Blocked in commercial edition: '{plugin_id}' is missing "
                    "from compliance/third_party_licenses.json."
                ),
                missing_packages=missing_pkgs,
            )

        effective_commercial_ok = (
            metadata.commercial_ok and ledger_record.commercial_ok
        )
        effective_license_verified = (
            metadata.license_verified and ledger_record.license_verified
        )

        if not effective_commercial_ok:
            return GateDecision(
                allowed=False,
                edition=active_edition,
                plugin_id=plugin_id,
                reason=(
                    f"Blocked in commercial edition: '{plugin_id}' is marked "
                    "commercial_ok=False (non-commercial code or weights)."
                ),
                missing_packages=missing_pkgs,
            )

        if not effective_license_verified:
            return GateDecision(
                allowed=False,
                edition=active_edition,
                plugin_id=plugin_id,
                reason=(
                    f"Blocked in commercial edition: '{plugin_id}' has "
                    "license_verified=False and requires legal audit."
                ),
                missing_packages=missing_pkgs,
            )

        return GateDecision(
            allowed=True,
            edition=active_edition,
            plugin_id=plugin_id,
            reason="Allowed in commercial edition (commercial_ok=True and license_verified=True).",
            missing_packages=missing_pkgs,
        )

    def list_plugins(
        self,
        *,
        kind: PluginKind | None = None,
        edition: Edition | None = None,
        include_blocked: bool = False,
    ) -> list[tuple[PluginMetadata, GateDecision]]:
        """List registered plugins with their 2-lock gate decisions and package status."""
        active_edition = edition if edition is not None else get_edition()
        results: list[tuple[PluginMetadata, GateDecision]] = []
        for entry in self._entries.values():
            if kind is not None and entry.metadata.kind is not kind:
                continue
            decision = self.evaluate_gate(entry.metadata, edition=active_edition)
            if include_blocked or decision.allowed:
                results.append((entry.metadata, decision))
        return results

    def get_plugin(
        self,
        plugin_id: str,
        *,
        edition: Edition | None = None,
    ) -> BasePlugin:
        """Enforce the 2-lock edition gate first, then lazily instantiate the plugin."""
        entry = self._entries.get(plugin_id)
        if entry is None:
            raise PluginNotFoundError(f"Plugin '{plugin_id}' is not registered.")

        decision = self.evaluate_gate(entry.metadata, edition=edition)
        if not decision.allowed:
            raise LicenseError(decision.reason)

        if entry.factory is not None:
            instance = entry.factory()
        else:
            assert entry.module_path is not None and entry.class_name is not None
            if decision.missing_packages:
                missing_str = ", ".join(decision.missing_packages)
                raise ModuleNotFoundError(
                    f"Cannot load plugin '{plugin_id}'; missing optional packages: {missing_str}"
                )
            module = importlib.import_module(entry.module_path)
            plugin_cls = getattr(module, entry.class_name)
            instance = plugin_cls()

        if not isinstance(instance, BasePlugin):
            raise TypeError(
                f"Loaded object for '{plugin_id}' does not inherit from BasePlugin."
            )
        return instance

    def discover_plugin_manifests(
        self,
        plugins_dir: Path,
        package_prefix: str = "engine.plugins",
        require_ledger_entry: bool = True,
    ) -> list[str]:
        """Lazily discover plugins by AST-parsing static PLUGIN_MANIFEST dicts.

        Never imports plugin module bodies during discovery, and probes optional
        dependencies safely via importlib.util.find_spec() so missing heavy AI
        libraries cannot crash startup.
        """
        discovered: list[str] = []
        if not plugins_dir.exists():
            return discovered

        for py_file in sorted(plugins_dir.glob("*.py")):
            if py_file.name.startswith("_"):
                continue
            source = py_file.read_text(encoding="utf-8")
            tree = ast.parse(source, filename=str(py_file))
            manifest_dict = _extract_literal_manifest(tree)
            if manifest_dict is None:
                continue
            class_name = manifest_dict.get("class_name")
            meta_raw = manifest_dict.get("metadata")
            if not isinstance(class_name, str) or not isinstance(meta_raw, dict):
                continue
            metadata = PluginMetadata.model_validate(meta_raw)
            module_path = f"{package_prefix}.{py_file.stem}"
            self.register_lazy(
                metadata,
                module_path=module_path,
                class_name=class_name,
                require_ledger_entry=require_ledger_entry,
            )
            discovered.append(metadata.plugin_id)
        return discovered


def _extract_literal_manifest(tree: ast.Module) -> dict | None:
    """Safely extract a top-level literal PLUGIN_MANIFEST dict via AST."""
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id == "PLUGIN_MANIFEST":
                    value = ast.literal_eval(node.value)
                    if isinstance(value, dict):
                        return value
    return None
