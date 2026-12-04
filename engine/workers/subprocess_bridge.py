"""NDJSON stdin/stdout subprocess worker bridge for isolated-venv AI extensions.

Enforces Skill 04 strict isolation invariants:
  - Always executes the extension's declared `venv_python` from `plugin.json`
    and NEVER falls back to the core Engine's `sys.executable`.
  - Communicates strictly via UTF-8 NDJSON lines on `stdin`/`stdout` while
    draining `stderr` in a background daemon thread to avoid pipe deadlocks.
  - Supports `progress`, `result`, and `error` frames.
  - Sends `{"cmd": "shutdown"}` and waits up to `timeout_s` (default 5.0s)
    before calling `terminate()` / `kill()` so Windows reclaims 100% of VRAM.
"""

from __future__ import annotations

import gc
import json
import os
import shutil
import subprocess
import sys
import threading
import uuid
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

ProgressCallback = Callable[[float, str], None]

DEFAULT_SHUTDOWN_TIMEOUT_S = 5.0


class WorkerProtocolError(RuntimeError):
    """Raised when an isolated worker violates the NDJSON bridge contract."""


class WorkerExecutionError(RuntimeError):
    """Raised when an isolated worker reports a structured error frame."""

    def __init__(
        self,
        code: str,
        message: str,
        *,
        worker_traceback: str = "",
        stderr_tail: str = "",
    ) -> None:
        self.code = code
        self.worker_message = message
        self.worker_traceback = worker_traceback
        self.stderr_tail = stderr_tail
        detail = f"[{code}] {message}"
        if stderr_tail:
            detail = f"{detail} | stderr: {stderr_tail[-500:]}"
        super().__init__(detail)


@dataclass(frozen=True)
class ExtensionManifest:
    """Validated descriptor loaded from `extensions/<name>/plugin.json`."""

    extension_dir: Path
    plugin_id: str
    name: str
    version: str
    worker_script: Path
    venv_python: Path
    shutdown_timeout_s: float = DEFAULT_SHUTDOWN_TIMEOUT_S
    env: dict[str, str] = field(default_factory=dict)


def _is_same_executable(path_a: Path, path_b: Path) -> bool:
    """Return True if two interpreter paths point to the exact same binary."""
    try:
        return os.path.samefile(path_a, path_b)
    except OSError:
        return path_a.resolve() == path_b.resolve()


def resolve_venv_python_path(
    extension_dir: Path,
    raw_manifest: dict[str, Any],
    *,
    platform: str | None = None,
) -> Path:
    """Resolve an extension's isolated venv Python path across Windows and POSIX.

    Handles both `.venv/Scripts/python.exe` (Windows) and `.venv/bin/python` (POSIX)
    automatically, converting cross-OS relative venv paths if only one key was supplied,
    while NEVER falling back to the core Engine's `sys.executable`.
    """
    target_platform = platform if platform is not None else sys.platform
    plugin_id = str(raw_manifest.get("plugin_id", "unknown")).strip() or "unknown"

    win_raw = raw_manifest.get("venv_python")
    posix_raw = raw_manifest.get("venv_python_posix")

    if target_platform == "win32":
        chosen_raw = win_raw if isinstance(win_raw, str) and win_raw.strip() else posix_raw
    else:
        chosen_raw = posix_raw if isinstance(posix_raw, str) and posix_raw.strip() else win_raw

    if not isinstance(chosen_raw, str) or not chosen_raw.strip():
        raise WorkerProtocolError(
            f"Extension '{plugin_id}' must declare 'venv_python' in plugin.json."
        )

    normalized_str = chosen_raw.strip().replace("\\", "/")
    if target_platform == "win32":
        if normalized_str.endswith("/bin/python") or normalized_str.endswith("/bin/python3"):
            venv_root = normalized_str.rsplit("/bin/", 1)[0]
            normalized_str = f"{venv_root}/Scripts/python.exe"
    else:
        if normalized_str.lower().endswith("/scripts/python.exe"):
            venv_root = normalized_str[: -len("/Scripts/python.exe")]
            normalized_str = f"{venv_root}/bin/python"

    candidate = Path(normalized_str)
    resolved_candidate = (
        candidate if candidate.is_absolute() else (extension_dir / candidate)
    )

    if not resolved_candidate.is_file():
        alt_candidates: list[Path] = []
        if target_platform == "win32":
            alt_candidates.append(extension_dir / ".venv" / "Scripts" / "python.exe")
        else:
            alt_candidates.append(extension_dir / ".venv" / "bin" / "python")
        for alt in alt_candidates:
            if alt.is_file():
                return alt

    return resolved_candidate


def load_extension_manifest(
    extension_dir: Path,
    *,
    allow_core_python_for_test: bool = False,
) -> ExtensionManifest:
    """Load and validate `plugin.json` from an extension directory.

    Selects `.venv/Scripts/python.exe` on Windows (`win32`) and `.venv/bin/python`
    on POSIX automatically. Never substitutes `sys.executable` of the core engine.
    """
    resolved_dir = extension_dir.resolve()
    manifest_path = resolved_dir / "plugin.json"
    if not manifest_path.is_file():
        raise FileNotFoundError(
            f"Extension manifest not found: {manifest_path}"
        )

    raw = json.loads(manifest_path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise WorkerProtocolError(f"Invalid plugin.json root in {manifest_path}")

    plugin_id = str(raw.get("plugin_id", "")).strip()
    name = str(raw.get("name", plugin_id)).strip()
    version = str(raw.get("version", "0.1.0")).strip()
    worker_rel = str(raw.get("worker_script", "worker.py")).strip()

    if not plugin_id:
        raise WorkerProtocolError(f"Missing 'plugin_id' in {manifest_path}")
    if not worker_rel:
        raise WorkerProtocolError(f"Missing 'worker_script' in {manifest_path}")

    venv_python = resolve_venv_python_path(resolved_dir, raw)
    worker_candidate = Path(worker_rel)
    worker_script = (
        worker_candidate
        if worker_candidate.is_absolute()
        else (resolved_dir / worker_candidate)
    )

    if not allow_core_python_for_test:
        core_python = Path(sys.executable)
        if _is_same_executable(venv_python, core_python):
            raise WorkerProtocolError(
                f"Extension '{plugin_id}' venv_python ({venv_python}) MUST NOT point to "
                f"the core Engine sys.executable ({core_python}). Create an isolated .venv."
            )

    raw_env = raw.get("env", {})
    env_map: dict[str, str] = {}
    if isinstance(raw_env, dict):
        for key, value in raw_env.items():
            env_map[str(key)] = str(value)

    timeout_s = float(raw.get("shutdown_timeout_s", DEFAULT_SHUTDOWN_TIMEOUT_S))
    return ExtensionManifest(
        extension_dir=resolved_dir,
        plugin_id=plugin_id,
        name=name,
        version=version,
        worker_script=worker_script,
        venv_python=venv_python,
        shutdown_timeout_s=max(0.5, timeout_s),
        env=env_map,
    )


def query_nvidia_vram_used_mb() -> int | None:
    """Query current NVIDIA GPU memory usage in MiB via nvidia-smi (shell=False).

    Returns None when no NVIDIA GPU or nvidia-smi binary is available.
    """
    nvidia_smi = shutil.which("nvidia-smi")
    if not nvidia_smi:
        return None

    kwargs: dict[str, Any] = {
        "capture_output": True,
        "text": True,
        "encoding": "utf-8",
        "errors": "replace",
        "timeout": 5.0,
    }
    if sys.platform == "win32":
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)

    try:
        proc = subprocess.run(
            [
                nvidia_smi,
                "--query-gpu=memory.used",
                "--format=csv,noheader,nounits",
            ],
            shell=False,
            **kwargs,
        )
    except OSError:
        return None

    if proc.returncode != 0:
        return None

    total_mb = 0
    found = False
    for line in proc.stdout.splitlines():
        token = line.strip()
        if not token:
            continue
        try:
            total_mb += int(float(token))
            found = True
        except ValueError:
            continue
    return total_mb if found else None


def release_process_vram() -> None:
    """Run garbage collection and clear PyTorch CUDA cache if torch is already loaded."""
    gc.collect()
    torch_mod = sys.modules.get("torch")
    if torch_mod is not None:
        cuda_mod = getattr(torch_mod, "cuda", None)
        if cuda_mod is not None and callable(getattr(cuda_mod, "is_available", None)):
            try:
                if cuda_mod.is_available():
                    if callable(getattr(cuda_mod, "empty_cache", None)):
                        cuda_mod.empty_cache()
                    if callable(getattr(cuda_mod, "ipc_collect", None)):
                        cuda_mod.ipc_collect()
            except Exception as exc:
                _ = exc


class SubprocessWorkerBridge:
    """Manages an isolated extension worker subprocess speaking NDJSON over stdio."""

    def __init__(
        self,
        extension_dir: Path,
        *,
        shutdown_timeout_s: float | None = None,
        allow_core_python_for_test: bool = False,
        max_stderr_lines: int = 200,
    ) -> None:
        self._manifest = load_extension_manifest(
            extension_dir,
            allow_core_python_for_test=allow_core_python_for_test,
        )
        self._shutdown_timeout_s = (
            float(shutdown_timeout_s)
            if shutdown_timeout_s is not None
            else self._manifest.shutdown_timeout_s
        )
        self._proc: subprocess.Popen[str] | None = None
        self._stderr_lines: deque[str] = deque(maxlen=max(10, max_stderr_lines))
        self._stderr_thread: threading.Thread | None = None
        self._stderr_lock = threading.Lock()
        self._last_pid: int | None = None

    @property
    def manifest(self) -> ExtensionManifest:
        """Return the loaded ExtensionManifest for this bridge."""
        return self._manifest

    @property
    def pid(self) -> int | None:
        """Return the active (or last launched) worker PID."""
        if self._proc is not None:
            return self._proc.pid
        return self._last_pid

    @property
    def is_running(self) -> bool:
        """Return True when the worker subprocess is currently alive."""
        return self._proc is not None and self._proc.poll() is None

    def get_stderr_tail(self) -> str:
        """Return captured worker stderr lines joined by newline."""
        with self._stderr_lock:
            return "\n".join(self._stderr_lines)

    def _drain_stderr(self, stream: Any) -> None:
        """Continuously drain stderr in a daemon thread to prevent OS pipe deadlock."""
        try:
            for line in stream:
                cleaned = line.rstrip("\r\n")
                if cleaned:
                    with self._stderr_lock:
                        self._stderr_lines.append(cleaned)
        except Exception as exc:
            _ = exc
        finally:
            try:
                stream.close()
            except Exception as exc:
                _ = exc

    def start(self) -> int:
        """Spawn the isolated worker subprocess using `manifest.venv_python`."""
        if self.is_running and self._proc is not None:
            return self._proc.pid

        if not self._manifest.venv_python.is_file():
            raise FileNotFoundError(
                f"Isolated venv Python for '{self._manifest.plugin_id}' not found at "
                f"'{self._manifest.venv_python}'. Run the extension setup script first."
            )
        if not self._manifest.worker_script.is_file():
            raise FileNotFoundError(
                f"Worker script for '{self._manifest.plugin_id}' not found at "
                f"'{self._manifest.worker_script}'."
            )

        env = os.environ.copy()
        env["PYTHONUTF8"] = "1"
        env["PYTHONIOENCODING"] = "utf-8"
        env.update(self._manifest.env)

        popen_kwargs: dict[str, Any] = {
            "stdin": subprocess.PIPE,
            "stdout": subprocess.PIPE,
            "stderr": subprocess.PIPE,
            "text": True,
            "encoding": "utf-8",
            "errors": "replace",
            "bufsize": 1,
            "cwd": str(self._manifest.extension_dir),
            "env": env,
        }
        if sys.platform == "win32":
            popen_kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)

        with self._stderr_lock:
            self._stderr_lines.clear()

        self._proc = subprocess.Popen(
            [str(self._manifest.venv_python), "-u", str(self._manifest.worker_script)],
            shell=False,
            **popen_kwargs,
        )
        self._last_pid = self._proc.pid

        if self._proc.stderr is not None:
            self._stderr_thread = threading.Thread(
                target=self._drain_stderr,
                args=(self._proc.stderr,),
                name=f"worker-stderr-{self._manifest.plugin_id}",
                daemon=True,
            )
            self._stderr_thread.start()

        return self._proc.pid

    def run_task(
        self,
        payload: dict[str, Any],
        *,
        task_id: str | None = None,
        on_progress: ProgressCallback | None = None,
    ) -> Any:
        """Send one NDJSON `run` command and stream frames until `result` or `error`."""
        if not self.is_running:
            self.start()

        assert self._proc is not None
        assert self._proc.stdin is not None
        assert self._proc.stdout is not None

        resolved_task_id = task_id or f"task_{uuid.uuid4().hex[:8]}"
        request = {
            "cmd": "run",
            "task_id": resolved_task_id,
            "payload": payload,
        }
        line_out = json.dumps(request, ensure_ascii=False) + "\n"
        try:
            self._proc.stdin.write(line_out)
            self._proc.stdin.flush()
        except OSError as exc:
            raise WorkerProtocolError(
                f"Failed to send task '{resolved_task_id}' to worker '{self._manifest.plugin_id}': {exc}"
            ) from exc

        for raw_line in self._proc.stdout:
            stripped = raw_line.strip()
            if not stripped:
                continue
            try:
                frame = json.loads(stripped)
            except json.JSONDecodeError:
                with self._stderr_lock:
                    self._stderr_lines.append(f"[unexpected-stdout] {stripped}")
                continue

            if not isinstance(frame, dict):
                continue

            frame_type = frame.get("type")
            if frame_type == "progress":
                pct = float(frame.get("percent", 0.0))
                msg = str(frame.get("message", ""))
                if on_progress is not None:
                    on_progress(pct, msg)
                continue

            if frame_type == "result":
                if frame.get("ok") is False:
                    raise WorkerExecutionError(
                        code=str(frame.get("code", "WORKER_ERROR")),
                        message=str(frame.get("message", "Worker returned ok=false.")),
                        worker_traceback=str(frame.get("traceback", "")),
                        stderr_tail=self.get_stderr_tail(),
                    )
                return frame.get("data")

            if frame_type == "error":
                raise WorkerExecutionError(
                    code=str(frame.get("code", "WORKER_ERROR")),
                    message=str(frame.get("message", "Unknown worker error.")),
                    worker_traceback=str(frame.get("traceback", "")),
                    stderr_tail=self.get_stderr_tail(),
                )

        exit_code = self._proc.poll()
        if exit_code is None:
            exit_code = self._proc.wait(timeout=1.0)
        raise WorkerProtocolError(
            f"Worker '{self._manifest.plugin_id}' exited prematurely (code={exit_code}) "
            f"without returning a result. stderr: {self.get_stderr_tail()[-500:]}"
        )

    def shutdown(self, *, timeout_s: float | None = None) -> int | None:
        """Request clean shutdown, then force-terminate after timeout_s to free 100% VRAM."""
        proc = self._proc
        if proc is None:
            return None

        wait_limit = (
            float(timeout_s)
            if timeout_s is not None
            else self._shutdown_timeout_s
        )
        try:
            if proc.poll() is None and proc.stdin is not None:
                try:
                    proc.stdin.write(json.dumps({"cmd": "shutdown"}) + "\n")
                    proc.stdin.flush()
                except OSError as exc:
                    _ = exc
                try:
                    proc.stdin.close()
                except OSError as exc:
                    _ = exc

            if proc.poll() is None:
                try:
                    proc.wait(timeout=max(0.1, wait_limit))
                except subprocess.TimeoutExpired:
                    proc.terminate()
                    try:
                        proc.wait(timeout=2.0)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                        proc.wait(timeout=2.0)
        finally:
            if proc.stdout is not None:
                try:
                    proc.stdout.close()
                except OSError as exc:
                    _ = exc
            if self._stderr_thread is not None and self._stderr_thread.is_alive():
                self._stderr_thread.join(timeout=1.0)
            return_code = proc.poll()
            self._proc = None
            self._stderr_thread = None
        return return_code

    def __enter__(self) -> SubprocessWorkerBridge:
        self.start()
        return self

    def __exit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        self.shutdown()
