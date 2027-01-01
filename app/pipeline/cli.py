"""Click CLI for Taranga data pipeline stages (`sync`, `pull`, `prep`, `extract`, `build-glossary`, `learn-slots`, `completion`)."""

from __future__ import annotations

from datetime import datetime
import json
import logging
from pathlib import Path
import signal
import sys
import threading
from typing import Any

import click
import yaml

from app.core.config import AppConfig
from app.core.console_progress import InlineProgressEmitter
from app.core.exceptions import TarangaError
from app.modules.pipeline import (
    ColabCliStageRunner,
    FfmpegAudioTranscoder,
    PipelineService,
    RsyncSshTransfer,
    YamlOciConfigProvider,
    YamlPipelineConfigProvider,
    audit_kannada_spelling,
    clean_transcripts_spelling,
    load_kannada_spelling_rules,
)


def _build_service(
    *,
    verbose: bool = False,
    emit_to_stderr: bool = False,
) -> tuple[PipelineService, InlineProgressEmitter]:
    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
    )
    app_cfg = AppConfig.from_env()
    cfg_provider = YamlPipelineConfigProvider(app_cfg.pipeline_config_path)
    oci_cfg_provider = YamlOciConfigProvider(app_cfg.oci_config_path)
    emitter = InlineProgressEmitter(stream=sys.stderr if emit_to_stderr else sys.stdout)
    svc = PipelineService(
        config_provider=cfg_provider,
        transfer=RsyncSshTransfer(emit=emitter),
        transcoder=FfmpegAudioTranscoder(),
        colab_runner=ColabCliStageRunner(
            oci_config_provider=oci_cfg_provider,
            station_config_path=app_cfg.station_config_path,
            program_headings_path=app_cfg.program_headings_path,
            pipeline_config_path=app_cfg.pipeline_config_path,
            regular_programs_dir=app_cfg.regular_programs_dir,
            glossary_cache_path=app_cfg.state_dir / "glossary_cache.json",
            emit=emitter,
        ),
        archive_dir=app_cfg.archive_dir,
        transcripts_dir=app_cfg.transcripts_dir,
        web_dir=app_cfg.web_dir,
        station_config_path=app_cfg.station_config_path,
        program_headings_path=app_cfg.program_headings_path,
        regular_programs_dir=app_cfg.regular_programs_dir,
        emit=emitter,
    )
    return svc, emitter


@click.group(name="taranga-pipeline", help="Taranga local/OCI data pipeline CLI.")
@click.option("--json", "as_json", is_flag=True, default=False, help="Output JSON.")
@click.option("-v", "--verbose", is_flag=True, default=False, help="Enable debug logging.")
@click.pass_context
def pipeline_cli(ctx: click.Context, as_json: bool, verbose: bool) -> None:
    ctx.obj = {"as_json": as_json, "verbose": verbose}


@pipeline_cli.command("sync")
@click.option("--stages", default="pull,pull_transcripts,extract", help="Comma-separated stages.")
@click.option("--apply", "apply_flag", is_flag=True, default=False, help="Execute changes (default: dry-run).")
@click.option("--date-mode", type=click.Choice(["all", "last_days", "custom", "today"]), default="all")
@click.option("--last-days", default=2, type=int)
@click.option("--date", "dates", multiple=True, help="Custom DDMMYY date(s).")
@click.option("--station", "stations", multiple=True, help="Filter to specific station ID(s).")
@click.option("--gpu", default=None)
@click.option("--allow-t4-fallback", is_flag=True, default=False)
@click.option("--batch-days", default=None, type=int)
@click.option("--force", is_flag=True, default=False)
@click.option("--recheck-archive", is_flag=True, default=False)
@click.option("--keep-remote", is_flag=True, default=False)
@click.option("--skip-existing", is_flag=True, default=False)
@click.option("--include-today", is_flag=True, default=False)
@click.option("--today-min-age", "today_min_age_min", default=None, type=int)
@click.option("--colab-only-on-bulletin-overlap", is_flag=True, default=False)
@click.option(
    "--colab-include-past-wavs",
    is_flag=True,
    default=False,
    help="Include all older pending WAVs during Colab stage even when date-mode is today/last_days.",
)
@click.option("--keep-wav", is_flag=True, default=False)
@click.option("-v", "--verbose", "cmd_verbose", is_flag=True, default=False)
@click.pass_obj
def sync_cmd(
    obj: dict[str, Any],
    stages: str,
    apply_flag: bool,
    date_mode: str,
    last_days: int,
    dates: tuple[str, ...],
    stations: tuple[str, ...],
    gpu: str | None,
    allow_t4_fallback: bool,
    batch_days: int | None,
    force: bool,
    recheck_archive: bool,
    keep_remote: bool,
    skip_existing: bool,
    include_today: bool,
    today_min_age_min: int | None,
    colab_only_on_bulletin_overlap: bool,
    colab_include_past_wavs: bool,
    keep_wav: bool,
    cmd_verbose: bool,
) -> None:
    """Run selected pipeline stages with smart bulletin-overlap gating for Colab."""
    _ = recheck_archive
    svc, emitter = _build_service(verbose=obj["verbose"] or cmd_verbose, emit_to_stderr=bool(obj["as_json"]))
    prev_sigterm = None
    if threading.current_thread() is threading.main_thread():
        def _handle_sync_sigterm(_signum: int, _frame: object) -> None:
            emitter("Received SIGTERM; stopping any active Colab session...")
            svc.stop_active_colab_sessions(reason="SIGTERM")
            raise SystemExit(143)

        prev_sigterm = signal.signal(signal.SIGTERM, _handle_sync_sigterm)
    try:
        res = svc.run_sync(
            stages=[s.strip() for s in stages.split(",") if s.strip()],
            date_mode=date_mode,
            dates=list(dates),
            last_days=last_days,
            stations=list(stations),
            gpu=gpu,
            allow_t4_fallback=True if allow_t4_fallback else None,
            batch_days=batch_days,
            keep_wav=True if keep_wav else None,
            force=force,
            apply=apply_flag,
            keep_remote=keep_remote,
            skip_existing=skip_existing,
            include_today=include_today,
            today_min_age_min=today_min_age_min,
            colab_only_on_bulletin_overlap=colab_only_on_bulletin_overlap,
            colab_include_past_wavs=colab_include_past_wavs,
        )
    except TarangaError as exc:
        raise click.ClickException(exc.detail) from exc
    finally:
        if prev_sigterm is not None:
            signal.signal(signal.SIGTERM, prev_sigterm)
        svc.stop_active_colab_sessions(reason="sync exit")
        emitter.finish()
    if obj["as_json"]:
        click.echo(json.dumps(res.to_dict(), ensure_ascii=False, indent=2))
    else:
        click.echo(f"Sync finished. Executed={res.stages_executed} Skipped={res.stages_skipped}")


@pipeline_cli.command("pull")
@click.option("--apply", "apply_flag", is_flag=True, default=False)
@click.option("--date-mode", type=click.Choice(["all", "last_days", "custom", "today"]), default="all")
@click.option("--last-days", default=2, type=int)
@click.option("--date", "dates", multiple=True)
@click.option("--station", "stations", multiple=True)
@click.option("--keep-remote", is_flag=True, default=False)
@click.option("--skip-existing", is_flag=True, default=False)
@click.option("--include-today", is_flag=True, default=False)
@click.option("--today-min-age", "today_min_age_min", default=None, type=int)
@click.pass_obj
def pull_cmd(
    obj: dict[str, Any],
    apply_flag: bool,
    date_mode: str,
    last_days: int,
    dates: tuple[str, ...],
    stations: tuple[str, ...],
    keep_remote: bool,
    skip_existing: bool,
    include_today: bool,
    today_min_age_min: int | None,
) -> None:
    """Pull archive recordings from OCI."""
    svc, emitter = _build_service(verbose=obj["verbose"], emit_to_stderr=True)
    try:
        res = svc.run_pull(
            date_mode=date_mode,
            dates=list(dates),
            last_days=last_days,
            stations=list(stations),
            apply=apply_flag,
            keep_remote=keep_remote,
            skip_existing=skip_existing,
            include_today=include_today,
            today_min_age_min=today_min_age_min,
        )
    except TarangaError as exc:
        raise click.ClickException(exc.detail) from exc
    finally:
        emitter.finish()
    click.echo(json.dumps(res.to_dict(), ensure_ascii=False, indent=2))


@pipeline_cli.command("pull-transcripts")
@click.option("--apply", "apply_flag", is_flag=True, default=False)
@click.option("--station", "stations", multiple=True)
@click.pass_obj
def pull_transcripts_cmd(obj: dict[str, Any], apply_flag: bool, stations: tuple[str, ...]) -> None:
    """Pull finished `.txt` transcripts from OCI `remote_transcripts_dir` into local `transcripts_dir`."""
    svc, emitter = _build_service(verbose=obj["verbose"], emit_to_stderr=True)
    try:
        res = svc.run_pull_transcripts(stations=list(stations), apply=apply_flag)
    except TarangaError as exc:
        raise click.ClickException(exc.detail) from exc
    finally:
        emitter.finish()
    click.echo(json.dumps(res.to_dict(), ensure_ascii=False, indent=2))


@pipeline_cli.command("watch")
@click.option("--apply", "apply_flag", is_flag=True, default=False, help="Actually slice WAVs and run Colab.")
@click.option("--gpu", default=None, help="Colab GPU preference override (e.g. L4, T4).")
@click.option("--allow-t4-fallback/--no-t4-fallback", default=None, help="Allow falling back to T4 if L4 fails.")
@click.pass_obj
def watch_cmd(
    obj: dict[str, Any],
    apply_flag: bool,
    gpu: str | None,
    allow_t4_fallback: bool | None,
) -> None:
    """Run the event-driven `inotify` watcher on `archive_dir` for bulletin WAV slicing + debounced Colab dispatch."""
    from app.core.config import AppConfig
    from app.modules.pipeline import run_inotify_watcher

    cfg = AppConfig.from_env()
    svc, emitter = _build_service(verbose=obj["verbose"], emit_to_stderr=False)
    try:
        run_inotify_watcher(
            svc,
            archive_dir=cfg.archive_dir,
            apply=apply_flag,
            gpu=gpu,
            allow_t4_fallback=allow_t4_fallback,
            emit=emitter,
        )
    except TarangaError as exc:
        raise click.ClickException(exc.detail) from exc
    finally:
        emitter.finish()


@pipeline_cli.command("prep")
@click.option("--apply", "apply_flag", is_flag=True, default=False)
@click.pass_obj
def prep_cmd(obj: dict[str, Any], apply_flag: bool) -> None:
    """Prepare 16kHz mono WAVs for bulletin-overlapping archive files."""
    svc, emitter = _build_service(verbose=obj["verbose"], emit_to_stderr=True)
    try:
        res = svc.prepare_pending_wavs(apply=apply_flag)
        delegated, handed_off = svc.handoff_pending_wavs_to_oci(apply=apply_flag)
    finally:
        emitter.finish()
    payload = res.to_dict()
    if delegated:
        payload["oci_queue_handoff"] = {
            "status": "queued_on_oci" if apply_flag else "dry_run",
            "wav_count": len(handed_off),
        }
    click.echo(json.dumps(payload, ensure_ascii=False, indent=2))


@pipeline_cli.command("backfill-wavs")
@click.option(
    "--backfill-new-bulletins",
    is_flag=True,
    required=True,
    help="Explicitly opt into cropping historical bulletin audio that lacks a matching transcript.",
)
@click.option("--apply", "apply_flag", is_flag=True, default=False, help="Crop WAVs and transfer them to OCI.")
@click.option("--station", "stations", multiple=True, help="Limit the backfill to station ID(s).")
@click.option("--date", "dates", multiple=True, help="Limit the backfill to DDMMYY date(s).")
@click.option("--force", is_flag=True, help="Re-create WAVs even when the queue already has a matching file.")
@click.pass_obj
def backfill_wavs_cmd(
    obj: dict[str, Any],
    backfill_new_bulletins: bool,
    apply_flag: bool,
    stations: tuple[str, ...],
    dates: tuple[str, ...],
    force: bool,
) -> None:
    """Crop historical bulletin WAVs from the host archive and hand them to OCI without running Colab locally."""
    _ = backfill_new_bulletins
    for ddmmyy in dates:
        try:
            datetime.strptime(ddmmyy, "%d%m%y")
        except ValueError as exc:
            raise click.BadParameter(f"{ddmmyy!r} is not a valid DDMMYY date", param_hint="--date") from exc

    svc, emitter = _build_service(verbose=obj["verbose"], emit_to_stderr=True)
    date_mode = "custom" if dates else "all"
    try:
        prep_result = svc.run_prep(
            date_mode=date_mode,
            dates=list(dates),
            stations=list(stations),
            force=force,
            apply=apply_flag,
            only_missing_transcripts=True,
        )
        delegated, handed_off = svc.handoff_pending_wavs_to_oci(apply=apply_flag)
    except TarangaError as exc:
        raise click.ClickException(exc.detail) from exc
    finally:
        emitter.finish()

    payload = prep_result.to_dict()
    if delegated:
        if not apply_flag:
            handoff_status = "dry_run"
        elif handed_off:
            handoff_status = "queued_on_oci"
        else:
            handoff_status = "no_new_wavs"
    else:
        handoff_status = "oci_queue_owner"
    payload["handoff"] = {"status": handoff_status, "wav_count": len(handed_off)}
    click.echo(json.dumps(payload, ensure_ascii=False, indent=2))


@pipeline_cli.command("extract")
@click.option("--apply", "apply_flag", is_flag=True, default=False)
@click.option("--station", "stations", multiple=True)
@click.pass_obj
def extract_cmd(obj: dict[str, Any], apply_flag: bool, stations: tuple[str, ...]) -> None:
    """Extract `web/data/*.json` schedules from transcripts + archive files + YAML configs."""
    svc, emitter = _build_service(verbose=obj["verbose"], emit_to_stderr=True)
    try:
        res = svc.run_extract(stations=list(stations), apply=apply_flag)
    except TarangaError as exc:
        raise click.ClickException(exc.detail) from exc
    finally:
        emitter.finish()
    click.echo(json.dumps(res.to_dict(), ensure_ascii=False, indent=2))


@pipeline_cli.command("build-glossary")
@click.option("--out", "out_path", default=None, type=click.Path(path_type=Path), help="Optional YAML output file.")
@click.pass_obj
def build_glossary_cmd(obj: dict[str, Any], out_path: Path | None) -> None:
    """Build canonical Kannada/English heading glossary from YAML configs."""
    svc, _emitter = _build_service(verbose=obj["verbose"])
    glossary = svc.run_build_glossary()
    if out_path is not None:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(yaml.safe_dump(glossary, allow_unicode=True, sort_keys=False), encoding="utf-8")
    click.echo(json.dumps(glossary, ensure_ascii=False, indent=2))


@pipeline_cli.command("learn-slots")
@click.option("--min-days", default=3, type=int, help="Minimum days a slot must appear.")
@click.pass_obj
def learn_slots_cmd(obj: dict[str, Any], min_days: int) -> None:
    """Discover recurring time slots from extracted `web/data/*.json` files."""
    svc, _emitter = _build_service(verbose=obj["verbose"])
    learned = svc.run_learn_slots(min_days=min_days)
    click.echo(json.dumps(learned, ensure_ascii=False, indent=2))


@pipeline_cli.command("spelling-clean")
@click.option("--station", "stations", multiple=True, help="Filter to specific station ID(s).")
@click.option("--apply", "apply_flag", is_flag=True, default=False, help="Apply spelling fixes in place (default: dry-run).")
@click.pass_obj
def spelling_clean_cmd(obj: dict[str, Any], stations: tuple[str, ...], apply_flag: bool) -> None:
    """Apply canonical `config/kannada_spelling.yaml` rules retroactively to `*_combined_clean_kannada.txt`."""
    app_cfg = AppConfig.from_env()
    spelling_yaml = app_cfg.pipeline_config_path.parent / "kannada_spelling.yaml"
    rules = load_kannada_spelling_rules(
        spelling_yaml,
        program_headings_path=app_cfg.program_headings_path,
        regular_programs_dir=app_cfg.regular_programs_dir,
    )
    emitter = InlineProgressEmitter(stream=sys.stderr if obj["as_json"] else sys.stdout)
    try:
        res = clean_transcripts_spelling(
            transcripts_dir=app_cfg.transcripts_dir,
            rules=rules,
            stations=list(stations) or None,
            apply=apply_flag,
            emit=emitter,
        )
    finally:
        emitter.finish()
    if obj["as_json"]:
        click.echo(json.dumps(res, ensure_ascii=False, indent=2))


@pipeline_cli.command("spelling-audit")
@click.option("--min-count", default=2, type=int, help="Minimum occurrences to report.")
@click.option("--max-distance", default=2, type=int, help="Max Levenshtein edit distance (1 or 2).")
@click.option("--limit", default=40, type=int, help="Max candidate rows to return.")
@click.pass_obj
def spelling_audit_cmd(obj: dict[str, Any], min_count: int, max_distance: int, limit: int) -> None:
    """Mine frequent Kannada spelling variants across transcripts to suggest `config/kannada_spelling.yaml` rules."""
    app_cfg = AppConfig.from_env()
    spelling_yaml = app_cfg.pipeline_config_path.parent / "kannada_spelling.yaml"
    rules = load_kannada_spelling_rules(
        spelling_yaml,
        program_headings_path=app_cfg.program_headings_path,
        regular_programs_dir=app_cfg.regular_programs_dir,
    )
    suggestions = audit_kannada_spelling(
        transcripts_dir=app_cfg.transcripts_dir,
        rules=rules,
        min_count=max(1, min_count),
        max_distance=max(1, min(3, max_distance)),
        limit=max(1, limit),
    )
    if obj["as_json"]:
        click.echo(json.dumps({"suggestions": suggestions}, ensure_ascii=False, indent=2))
        return
    if not suggestions:
        click.echo("No new Kannada spelling candidates found.")
        return
    click.echo(f"Found {len(suggestions)} Kannada spelling candidate(s) (add verified ones to config/kannada_spelling.yaml):")
    for item in suggestions:
        click.echo(f"  {item['observed']}: {item['suggested']}   # count={item['count']} dist={item['distance']}")


@pipeline_cli.command("completion")
@click.argument("shell", type=click.Choice(["bash", "zsh", "fish"]), default="bash")
def completion_cmd(shell: str) -> None:
    """Print shell completion activation snippet for `taranga-pipeline`."""
    env_var = "_TARANGA_PIPELINE_COMPLETE"
    snippets = {
        "bash": f'eval "$({env_var}=bash_source python -m app.pipeline)"',
        "zsh": f'eval "$({env_var}=zsh_source python -m app.pipeline)"',
        "fish": f"eval (env {env_var}=fish_source python -m app.pipeline)",
    }
    click.echo(snippets[shell])
