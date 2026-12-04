"""AutoDub Studio v2 Command-Line Interface (Milestone M1).

Commands:
  - hardware  : Probe GPU VRAM, FFmpeg LGPL/GPL status, and working H.264 encoders.
  - plugins   : List built-in plugins with 2-lock edition gate & optional package status.
  - init      : Initialize a project workspace in workspaces/{project_id}/.
  - run       : Execute the 9-stage pipeline with optional --until / --force.
  - approve   : Mark human Review approved so pipeline can proceed to synthesis & export.
  - re-export : Re-run ComposeStage (optionally updating subtitle/quality overrides).
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Sequence

from engine.contracts.plugin_base import PluginKind
from engine.contracts.schemas import Edition, ProfileName, ProjectConfig, RoiBox
from engine.core.config import deep_merge, get_edition
from engine.core.hardware_probe import probe_hardware
from engine.core.pipeline_runner import PipelineRunner
from engine.plugins import create_default_registry
from engine.stages import STAGE_NAMES
from engine.storage.project_store import ProjectStore

DEFAULT_WORKSPACES_DIR = Path.cwd() / "workspaces"


def _parse_edition(raw: str | None) -> Edition:
    return get_edition(raw)


def _parse_roi_arg(raw: str) -> RoiBox:
    """Parse `--roi x,y,w,h` or `--roi x,y,w,h,mode` into a validated RoiBox."""
    parts = [part.strip() for part in raw.split(",")]
    if len(parts) not in {4, 5}:
        raise argparse.ArgumentTypeError(
            f"Invalid --roi '{raw}'. Expected 'x,y,w,h' or 'x,y,w,h,clean|ocr|logo'."
        )
    try:
        x, y, w, h = (int(parts[0]), int(parts[1]), int(parts[2]), int(parts[3]))
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"ROI coordinates must be integers: '{raw}'") from exc
    mode = parts[4] if len(parts) == 5 else "clean"
    return RoiBox(x=x, y=y, w=w, h=h, mode=mode)  # type: ignore[arg-type]


def _emit_json(payload: Any) -> None:
    print(json.dumps(payload, ensure_ascii=False, indent=2))


def cmd_hardware(args: argparse.Namespace) -> int:
    """Execute `hardware` subcommand."""
    edition = _parse_edition(args.edition)
    report = probe_hardware(edition=edition, verify_encoders=not args.no_verify)
    if args.json:
        _emit_json(report.model_dump(mode="json"))
        return 0

    print(f"Platform            : {report.platform}")
    print(f"Edition             : {report.edition.value}")
    print(f"FFmpeg              : {report.ffmpeg_path or 'NOT FOUND'}")
    print(f"FFprobe             : {report.ffprobe_path or 'NOT FOUND'}")
    print(f"FFmpeg GPL Flag     : {'YES (--enable-gpl)' if report.ffmpeg_is_gpl else 'NO (LGPL-safe)'}")
    print(f"Max GPU VRAM (GB)   : {report.max_vram_gb if report.max_vram_gb is not None else 'None/CPU'}")
    print(f"Recommended Profile : {report.recommended_profile.value}")
    print(f"Selected Encoder    : {report.selected_encoder or 'NONE'}")
    if report.selected_encoder_args:
        print(f"Encoder Quality Args: {' '.join(report.selected_encoder_args)}")
    print("Encoders:")
    for enc in report.encoders:
        status = "OK" if enc.verified_working else ("LISTED-FAIL" if enc.listed_by_ffmpeg else "ABSENT")
        print(f"  - {enc.name:12s} ({enc.kind:8s}, gpl={str(enc.gpl_only):5s}) : {status}")
    return 0


def cmd_plugins(args: argparse.Namespace) -> int:
    """Execute `plugins` subcommand."""
    edition = _parse_edition(args.edition)
    registry = create_default_registry()
    kind_filter = PluginKind(args.kind) if args.kind else None
    rows = registry.list_plugins(
        kind=kind_filter,
        edition=edition,
        include_blocked=args.all,
    )

    if args.json:
        payload = [
            {
                "plugin_id": meta.plugin_id,
                "name": meta.name,
                "kind": meta.kind.value,
                "commercial_ok": meta.commercial_ok,
                "license_verified": meta.license_verified,
                "allowed": decision.allowed,
                "reason": decision.reason,
                "missing_packages": list(decision.missing_packages),
            }
            for meta, decision in rows
        ]
        _emit_json(payload)
        return 0

    print(f"AutoDub Studio Plugins (edition={edition.value}):")
    for meta, decision in rows:
        gate = "ALLOW" if decision.allowed else "BLOCK"
        pkgs = (
            f"missing={','.join(decision.missing_packages)}"
            if decision.missing_packages
            else "packages=OK"
        )
        print(
            f"  [{gate}] {meta.plugin_id:20s} ({meta.kind.value:15s}) | "
            f"commercial_ok={meta.commercial_ok} verified={meta.license_verified} | {pkgs}"
        )
    return 0


def cmd_init(args: argparse.Namespace) -> int:
    """Execute `init` subcommand."""
    store = ProjectStore(Path(args.workspaces_dir))
    video_path = Path(args.video).resolve()
    if not video_path.is_file():
        print(f"ERROR: Source video not found: {video_path}", file=sys.stderr)
        return 1

    if args.profile:
        profile = ProfileName(args.profile.lower())
    else:
        hw = probe_hardware(verify_encoders=False)
        profile = hw.recommended_profile

    overrides: dict[str, Any] = {}
    if args.asr_engine:
        overrides = deep_merge(overrides, {"asr": {"engine": args.asr_engine}})
    if args.srt:
        overrides = deep_merge(
            overrides,
            {"asr": {"engine": args.asr_engine or "transcribe.srt", "srt_path": str(Path(args.srt).resolve())}},
        )
    if args.translate_engine:
        overrides = deep_merge(overrides, {"translate": {"engine": args.translate_engine}})
    if args.tts_engine:
        overrides = deep_merge(overrides, {"tts": {"engine": args.tts_engine}})
    if args.no_review:
        overrides = deep_merge(overrides, {"review": {"enabled": False}})
    if args.no_burn_subtitles:
        overrides = deep_merge(overrides, {"compose": {"burn_subtitles": False}})
    if args.inpaint_method:
        overrides = deep_merge(
            overrides,
            {"inpaint": {"enabled": True, "method": args.inpaint_method}},
        )

    roi_boxes = list(args.roi or [])
    if roi_boxes and any(r.mode in {"clean", "logo"} for r in roi_boxes):
        overrides = deep_merge(overrides, {"inpaint": {"enabled": True}})

    config = ProjectConfig(
        project_id=args.project_id,
        name=args.name or args.project_id,
        source_video=str(video_path),
        profile=profile,
        source_lang=args.source_lang,
        target_lang=args.target_lang,
        overrides=overrides,
        roi_boxes=roi_boxes,
    )
    proj_dir = store.init_workspace(config)

    if args.json:
        _emit_json({"project_id": config.project_id, "workspace": str(proj_dir), "profile": profile.value})
    else:
        print(f"Initialized workspace '{config.project_id}' at {proj_dir} (profile={profile.value})")
    return 0


def cmd_run(args: argparse.Namespace) -> int:
    """Execute `run` subcommand."""
    edition = _parse_edition(args.edition)
    store = ProjectStore(Path(args.workspaces_dir))
    runner = PipelineRunner(store)
    result = runner.run(
        args.project_id,
        until=args.until,
        force=args.force,
        edition=edition,
    )

    if args.json:
        _emit_json(
            {
                "project_id": result.project_id,
                "status": result.status,
                "ran": result.ran,
                "skipped": result.skipped,
                "paused_at": result.paused_at,
                "pause_reason": result.pause_reason,
                "output_mp4": result.output_mp4,
            }
        )
        return 0

    print(f"Project : {result.project_id}")
    print(f"Status  : {result.status.upper()}")
    print(f"Ran     : {', '.join(result.ran) if result.ran else '(none)'}")
    print(f"Skipped : {', '.join(result.skipped) if result.skipped else '(none)'}")
    if result.paused_at:
        print(f"Paused  : {result.paused_at} — {result.pause_reason}")
    if result.output_mp4:
        print(f"Output  : {result.output_mp4}")
    return 0


def cmd_approve(args: argparse.Namespace) -> int:
    """Execute `approve` subcommand."""
    store = ProjectStore(Path(args.workspaces_dir))
    runner = PipelineRunner(store)
    state = runner.approve_review(args.project_id)
    if args.json:
        _emit_json({"project_id": state.project_id, "review_approved": state.review_approved})
    else:
        print(f"Approved review for project '{state.project_id}'. Run `run {state.project_id}` to resume.")
    return 0


def cmd_re_export(args: argparse.Namespace) -> int:
    """Execute `re-export` subcommand to re-render ComposeStage with optional overrides."""
    edition = _parse_edition(args.edition)
    store = ProjectStore(Path(args.workspaces_dir))
    project = store.load_project(args.project_id)

    compose_patch: dict[str, Any] = {}
    if args.burn_subtitles is not None:
        compose_patch["burn_subtitles"] = args.burn_subtitles
    if args.neon:
        compose_patch["neon"] = True
    if args.font_name:
        compose_patch["font_name"] = args.font_name
    if args.quality:
        compose_patch["quality_preset"] = args.quality

    if compose_patch:
        project.overrides = deep_merge(project.overrides, {"compose": compose_patch})
        store.save_project(project)

    runner = PipelineRunner(store)
    result = runner.run(
        args.project_id,
        force_stages={"compose"},
        edition=edition,
    )
    if args.json:
        _emit_json(
            {
                "project_id": result.project_id,
                "status": result.status,
                "ran": result.ran,
                "skipped": result.skipped,
                "output_mp4": result.output_mp4,
            }
        )
        return 0

    print(f"Re-exported project '{result.project_id}': {result.output_mp4}")
    print(f"Ran: {', '.join(result.ran)} | Skipped: {', '.join(result.skipped)}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    """Construct the AutoDub Studio CLI argument parser."""
    parser = argparse.ArgumentParser(
        prog="autodub",
        description="AutoDub Studio v2 — 9-stage video dubbing & translation CLI.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    # hardware
    p_hw = subparsers.add_parser("hardware", help="Probe GPU VRAM, FFmpeg, and H.264 encoders.")
    p_hw.add_argument("--edition", choices=["personal", "commercial"], default=None)
    p_hw.add_argument("--no-verify", action="store_true", help="Skip 1-frame encoder self-test.")
    p_hw.add_argument("--json", action="store_true", help="Print machine-readable JSON.")
    p_hw.set_defaults(func=cmd_hardware)

    # plugins
    p_pl = subparsers.add_parser("plugins", help="List registered plugins and edition gate status.")
    p_pl.add_argument("--kind", choices=[k.value for k in PluginKind], default=None)
    p_pl.add_argument("--edition", choices=["personal", "commercial"], default=None)
    p_pl.add_argument("--all", action="store_true", help="Include blocked plugins in output.")
    p_pl.add_argument("--json", action="store_true", help="Print machine-readable JSON.")
    p_pl.set_defaults(func=cmd_plugins)

    # init
    p_init = subparsers.add_parser("init", help="Initialize a new project workspace.")
    p_init.add_argument("project_id", help="Safe unique workspace folder ID (e.g. demo_15s).")
    p_init.add_argument("--video", required=True, help="Path to source video file.")
    p_init.add_argument("--name", default=None, help="Human-readable project name.")
    p_init.add_argument("--profile", choices=["light", "balanced", "power"], default=None)
    p_init.add_argument("--source-lang", default="auto")
    p_init.add_argument("--target-lang", default="vi")
    p_init.add_argument("--workspaces-dir", default=str(DEFAULT_WORKSPACES_DIR))
    p_init.add_argument("--asr-engine", default=None, help="Override ASR/extractor plugin_id.")
    p_init.add_argument("--translate-engine", default=None, help="Override translator plugin_id.")
    p_init.add_argument("--tts-engine", default=None, help="Override TTS plugin_id.")
    p_init.add_argument("--srt", default=None, help="Path to external .srt file for transcribe.srt.")
    p_init.add_argument("--no-review", action="store_true", help="Disable ReviewStage pause.")
    p_init.add_argument("--no-burn-subtitles", action="store_true", help="Use -c:v copy without ASS burn.")
    p_init.add_argument(
        "--inpaint-method",
        choices=["boxblur", "delogo", "drawbox", "pixelate"],
        default=None,
    )
    p_init.add_argument(
        "--roi",
        type=_parse_roi_arg,
        action="append",
        default=[],
        help="Add ROI box 'x,y,w,h' or 'x,y,w,h,clean|ocr|logo' (repeatable).",
    )
    p_init.add_argument("--json", action="store_true", help="Print machine-readable JSON.")
    p_init.set_defaults(func=cmd_init)

    # run
    p_run = subparsers.add_parser("run", help="Run the 9-stage pipeline for a project.")
    p_run.add_argument("project_id", help="Workspace project_id.")
    p_run.add_argument("--workspaces-dir", default=str(DEFAULT_WORKSPACES_DIR))
    p_run.add_argument("--until", choices=list(STAGE_NAMES), default=None)
    p_run.add_argument("--force", action="store_true", help="Force re-running all stages.")
    p_run.add_argument("--edition", choices=["personal", "commercial"], default=None)
    p_run.add_argument("--json", action="store_true", help="Print machine-readable JSON.")
    p_run.set_defaults(func=cmd_run)

    # approve
    p_app = subparsers.add_parser("approve", help="Approve ReviewStage for a paused project.")
    p_app.add_argument("project_id", help="Workspace project_id.")
    p_app.add_argument("--workspaces-dir", default=str(DEFAULT_WORKSPACES_DIR))
    p_app.add_argument("--json", action="store_true", help="Print machine-readable JSON.")
    p_app.set_defaults(func=cmd_approve)

    # re-export
    p_re = subparsers.add_parser("re-export", help="Force re-execution of ComposeStage.")
    p_re.add_argument("project_id", help="Workspace project_id.")
    p_re.add_argument("--workspaces-dir", default=str(DEFAULT_WORKSPACES_DIR))
    p_re.add_argument("--edition", choices=["personal", "commercial"], default=None)
    burn_group = p_re.add_mutually_exclusive_group()
    burn_group.add_argument("--burn-subtitles", dest="burn_subtitles", action="store_true", default=None)
    burn_group.add_argument("--no-burn-subtitles", dest="burn_subtitles", action="store_false")
    p_re.add_argument("--neon", action="store_true", help="Enable Neon ASS glow style.")
    p_re.add_argument("--font-name", default=None, help="Override ASS font name.")
    p_re.add_argument("--quality", choices=["fast", "balanced", "quality"], default=None)
    p_re.add_argument("--json", action="store_true", help="Print machine-readable JSON.")
    p_re.set_defaults(func=cmd_re_export)

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entry point returning POSIX/Windows process exit code."""
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
