"""Shell tab-completion generator and dynamic helpers for taranga."""

from __future__ import annotations

import argparse
import re
from pathlib import Path

from .config import load_app_config
from .schedule import load_schedules

SUPPORTED_SHELLS = ("bash", "zsh", "fish")

_DIR_FLAGS = frozenset(
    {
        "--archive",
        "--archive-dir",
        "--dir",
        "--local-dir",
        "--output",
        "--output-dir",
        "--wav-dir",
        "--wav-input",
        "--wav-output",
        "--web-dir",
    }
)


def extract_parser_spec(parser: argparse.ArgumentParser) -> dict[str, list[str]]:
    """Extract {subcommand: [flags...]} dynamically from the CLI ArgumentParser."""
    spec: dict[str, list[str]] = {}
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            for name, subparser in action.choices.items():
                if name.startswith("__"):
                    continue
                opts: list[str] = []
                for sub_action in subparser._actions:
                    for opt in sub_action.option_strings:
                        if opt not in opts:
                            opts.append(opt)
                spec[name] = opts
    return spec


def get_station_candidates(
    schedule_path: Path | None = None,
    config_path: Path | None = None,
) -> list[str]:
    """Return sorted scheduled station names for tab completion."""
    resolved_schedule = schedule_path
    if resolved_schedule is None:
        try:
            app_cfg = load_app_config(config_path)
            resolved_schedule = app_cfg.organizer.schedule_path
        except Exception:
            resolved_schedule = Path("schedule.json")

    if not resolved_schedule.exists():
        return []

    try:
        schedules, _, _ = load_schedules(resolved_schedule)
    except Exception:
        return []
    return sorted(schedules.keys())


def render_bash_completion(spec: dict[str, list[str]]) -> str:
    """Render a self-contained Bash completion script for taranga."""
    subcmds = " ".join(spec.keys())
    case_lines: list[str] = []
    for cmd, opts in spec.items():
        opts_str = " ".join(opts)
        case_lines.append(f'        {cmd})\n            opts="{opts_str}"\n            ;;')
    cases_block = "\n".join(case_lines)
    dir_flags_pattern = "|".join(sorted(_DIR_FLAGS))

    return f"""# Bash completion for taranga
# Enable with: eval "$(taranga completion bash)"

_taranga_completions() {{
    local cur prev subcmd opts
    cur="${{COMP_WORDS[COMP_CWORD]}}"
    prev=""
    if [[ ${{COMP_CWORD}} -gt 0 ]]; then
        prev="${{COMP_WORDS[COMP_CWORD-1]}}"
    fi

    local subcommands="{subcmds}"
    if [[ ${{COMP_CWORD}} -eq 1 ]]; then
        COMPREPLY=( $(compgen -W "${{subcommands}} -h --help" -- "${{cur}}") )
        return 0
    fi

    subcmd="${{COMP_WORDS[1]}}"

    # Check if we are completing values for --station (supports multiple space-separated names)
    local active_flag=""
    local idx=$((COMP_CWORD - 1))
    while [[ ${{idx}} -ge 2 ]]; do
        local w="${{COMP_WORDS[idx]}}"
        if [[ "${{w}}" == -* ]]; then
            active_flag="${{w}}"
            break
        fi
        idx=$((idx - 1))
    done

    if [[ "${{active_flag}}" == "--station" && "${{cur}}" != -* ]]; then
        local extra_args=()
        local i=2
        while [[ ${{i}} -lt ${{COMP_CWORD}} ]]; do
            if [[ "${{COMP_WORDS[i]}}" == "--schedule" || "${{COMP_WORDS[i]}}" == "--config" ]]; then
                if [[ $((i + 1)) -lt ${{COMP_CWORD}} ]]; then
                    extra_args+=("${{COMP_WORDS[i]}}" "${{COMP_WORDS[i+1]}}")
                fi
            fi
            i=$((i + 1))
        done
        local stations
        stations="$(taranga __complete-stations "${{extra_args[@]}}" 2>/dev/null)"
        COMPREPLY=( $(compgen -W "${{stations}}" -- "${{cur}}") )
        return 0
    fi

    if [[ "${{subcmd}}" == "completion" && "${{cur}}" != -* ]]; then
        COMPREPLY=( $(compgen -W "bash zsh fish" -- "${{cur}}") )
        return 0
    fi

    if [[ "${{subcmd}}" == "server" && "${{cur}}" != -* ]]; then
        COMPREPLY=( $(compgen -W "start stop status" -- "${{cur}}") )
        return 0
    fi

    case "${{subcmd}}" in
{cases_block}
        *)
            opts="-h --help"
            ;;
    esac

    if [[ "${{cur}}" == -* ]]; then
        COMPREPLY=( $(compgen -W "${{opts}}" -- "${{cur}}") )
        return 0
    fi

    case "${{prev}}" in
        {dir_flags_pattern})
            COMPREPLY=( $(compgen -d -- "${{cur}}") )
            return 0
            ;;
    esac

    COMPREPLY=( $(compgen -f -- "${{cur}}") )
    return 0
}}

complete -F _taranga_completions taranga
"""


def render_zsh_completion(spec: dict[str, list[str]]) -> str:
    """Render a Zsh completion script for taranga."""
    subcmd_list = " ".join(f"'{cmd}'" for cmd in spec)
    case_lines: list[str] = []
    for cmd, opts in spec.items():
        opts_quoted = " ".join(f"'{opt}'" for opt in opts)
        case_lines.append(
            f"        {cmd})\n"
            f"            if [[ \"${{words[CURRENT-1]}}\" == \"--station\" ]]; then\n"
            f"                local -a stations\n"
            f"                stations=(${{(f)\"$(taranga __complete-stations 2>/dev/null)\"}})\n"
            f"                compadd -a stations\n"
            f"            elif [[ \"${{words[CURRENT]}}\" == -* ]]; then\n"
            f"                compadd -- {opts_quoted}\n"
            f"            else\n"
            f"                _files\n"
            f"            fi\n"
            f"            ;;"
        )
    cases_block = "\n".join(case_lines)

    return f"""#compdef taranga
# Zsh completion for taranga
# Enable with: eval "$(taranga completion zsh)"

_taranga() {{
    local -a subcommands
    subcommands=({subcmd_list})
    if (( CURRENT == 2 )); then
        compadd -a subcommands
        return
    fi

    case "${{words[2]}}" in
        completion)
            compadd -- bash zsh fish
            ;;
{cases_block}
        *)
            _files
            ;;
    esac
}}

compdef _taranga taranga
"""


def render_fish_completion(spec: dict[str, list[str]]) -> str:
    """Render a Fish shell completion script for taranga."""
    lines = [
        "# Fish completion for taranga",
        "# Enable with: taranga completion fish | source",
        "complete -c taranga -e",
    ]
    for cmd in spec:
        lines.append(
            f"complete -c taranga -n '__fish_use_subcommand' -a '{cmd}' -f"
        )
    for cmd, opts in spec.items():
        for opt in opts:
            long_opt = opt.lstrip("-")
            if opt.startswith("--"):
                lines.append(
                    f"complete -c taranga -n '__fish_seen_subcommand_from {cmd}' -l '{long_opt}'"
                )
            elif opt.startswith("-") and len(opt) == 2:
                lines.append(
                    f"complete -c taranga -n '__fish_seen_subcommand_from {cmd}' -s '{long_opt}'"
                )
    lines.append(
        "complete -c taranga -n '__fish_seen_subcommand_from organize extract-schedule pipeline daily; "
        "and __fish_seen_argument -l station' -a '(taranga __complete-stations 2>/dev/null)' -f"
    )
    lines.append(
        "complete -c taranga -n '__fish_seen_subcommand_from completion' -a 'bash zsh fish' -f"
    )
    lines.append(
        "complete -c taranga -n '__fish_seen_subcommand_from server' -a 'start stop status' -f"
    )
    return "\n".join(lines) + "\n"


def generate_completion_script(shell: str, parser: argparse.ArgumentParser) -> str:
    """Generate a shell completion script for the given shell."""
    spec = extract_parser_spec(parser)
    if shell == "bash":
        return render_bash_completion(spec)
    if shell == "zsh":
        return render_zsh_completion(spec)
    if shell == "fish":
        return render_fish_completion(spec)
    raise ValueError(f"Unsupported shell: {shell!r} (expected one of {', '.join(SUPPORTED_SHELLS)})")


def install_completion(shell: str, parser: argparse.ArgumentParser) -> tuple[Path, bool]:
    """Install shell completion into the user's shell rc/completions file.

    Writes the completion script to a static file and sources it from ~/.bashrc
    or ~/.zshrc so completion is registered even when the virtualenv is activated
    after shell startup.

    Returns (target_path, modified).
    """
    home = Path.home()
    if shell == "fish":
        target = home / ".config" / "fish" / "completions" / "taranga.fish"
        target.parent.mkdir(parents=True, exist_ok=True)
        script = generate_completion_script("fish", parser)
        if target.exists() and target.read_text(encoding="utf-8") == script:
            return target, False
        target.write_text(script, encoding="utf-8")
        return target, True

    if shell == "bash":
        target = home / ".bashrc"
        script_path = home / ".taranga-completion.bash"
        script_ref = "$HOME/.taranga-completion.bash"
    elif shell == "zsh":
        target = home / ".zshrc"
        script_path = home / ".taranga-completion.zsh"
        script_ref = "$HOME/.taranga-completion.zsh"
    else:
        raise ValueError(
            f"Unsupported shell: {shell!r} (expected one of {', '.join(SUPPORTED_SHELLS)})"
        )

    script = generate_completion_script(shell, parser)
    script_changed = not script_path.exists() or script_path.read_text(encoding="utf-8") != script
    if script_changed:
        script_path.write_text(script, encoding="utf-8")

    start_marker = "# >>> taranga completion >>>"
    end_marker = "# <<< taranga completion <<<"
    snippet = (
        f"{start_marker}\n"
        f'[ -f "{script_ref}" ] && . "{script_ref}"\n'
        f"{end_marker}\n"
    )

    existing = target.read_text(encoding="utf-8") if target.exists() else ""
    block_re = re.compile(
        re.escape(start_marker) + r".*?" + re.escape(end_marker) + r"\n?",
        re.DOTALL,
    )
    if block_re.search(existing):
        updated = block_re.sub(snippet, existing)
    else:
        base = existing.rstrip("\n")
        updated = (base + "\n\n" + snippet) if base else snippet

    rc_changed = updated != existing
    if rc_changed:
        target.write_text(updated, encoding="utf-8")
    return target, (script_changed or rc_changed)
