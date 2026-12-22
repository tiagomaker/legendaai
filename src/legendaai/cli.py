"""Command-line interface (``legendaai ...``)."""

from __future__ import annotations

import json
import logging
import re
import sys
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Annotated, Optional

import typer
from rich.console import Console
from rich.progress import BarColumn, Progress, TaskID, TextColumn, TimeElapsedColumn
from rich.table import Table
from rich.text import Text

from legendaai import __version__
from legendaai.errors import InputError, LegendaError
from legendaai.models import Transcript
from legendaai.pipeline import (
    CaptionOptions,
    caption,
    clean_transcript,
    refuse_overwrite,
    write_outputs,
)
from legendaai.postprocess import Censor, Glossary
from legendaai.presets import list_presets, load_preset, resolve_preset
from legendaai.transcribe import TranscribeOptions, transcribe

app = typer.Typer(
    name="legendaai",
    help="Word-by-word animated captions for Shorts, Reels and TikTok — 100% local.",
    no_args_is_help=True,
    rich_markup_mode="rich",
    pretty_exceptions_enable=False,
    context_settings={"help_option_names": ["-h", "--help"]},
)
console = Console(stderr=True)
out = Console()

STAGE_LABELS = {"transcribe": "Transcribing", "burn": "Burning captions"}

# ---------------------------------------------------------------------------
# Shared options
# ---------------------------------------------------------------------------

PresetOpt = Annotated[
    str,
    typer.Option("--preset", "-p", help="Built-in preset name or path to a preset .toml."),
]
StyleFileOpt = Annotated[
    Optional[Path],  # noqa: UP045 - typer needs Optional on py3.10
    typer.Option("--style-file", help="TOML file merged on top of the preset.", dir_okay=False),
]
SetOpt = Annotated[
    Optional[list[str]],  # noqa: UP045
    typer.Option(
        "--set",
        "-s",
        help="Override one setting, e.g. [cyan]-s font_size=0.08 -s layout.max_lines=1[/].",
    ),
]
FontsDirOpt = Annotated[
    Optional[Path],  # noqa: UP045
    typer.Option(
        "--fonts-dir", help="Extra directory with .ttf/.otf fonts for burning.", file_okay=False
    ),
]
CrfOpt = Annotated[int, typer.Option("--crf", min=0, max=51, help="x264 quality (lower = better).")]
KeepAssOpt = Annotated[
    bool, typer.Option("--keep-ass", help="Also save the .ass used for burning next to the video.")
]
ModelOpt = Annotated[
    Optional[str],  # noqa: UP045
    typer.Option(
        "--model",
        "-m",
        help="Whisper model (default: large-v3-turbo on GPU, small on CPU).",
    ),
]
LanguageOpt = Annotated[
    Optional[str],  # noqa: UP045
    typer.Option("--language", "-l", help="Spoken language code (pt, en, es…). Default: auto."),
]
DeviceOpt = Annotated[str, typer.Option("--device", help="auto, cuda or cpu.")]
VerboseOpt = Annotated[bool, typer.Option("--verbose", "-v", help="Show debug logs.")]


def _version_callback(value: bool) -> None:
    if value:
        out.print(f"legendaai {__version__}")
        raise typer.Exit()


@app.callback()
def main(
    version: Annotated[
        bool,
        typer.Option(
            "--version", "-V", callback=_version_callback, is_eager=True, help="Show version."
        ),
    ] = False,
) -> None:
    """[bold]legendaai[/] — word-by-word animated captions for short-form video.

    Transcribes locally with Whisper (GPU when available) and writes animated
    .ass/.srt/.vtt subtitles or burns them straight into the video.
    """


def _setup_logging(verbose: bool) -> None:
    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.WARNING,
        format="%(levelname)s %(name)s: %(message)s",
    )


@contextmanager
def _errors() -> Iterator[None]:
    try:
        yield
    except LegendaError as exc:
        # Text, not markup: paths and ffmpeg logs are full of [brackets] and backslashes
        console.print(Text.assemble(("error:", "bold red"), f" {exc}"), soft_wrap=True)
        raise typer.Exit(1) from None
    except KeyboardInterrupt:
        console.print("[yellow]interrupted[/]")
        raise typer.Exit(130) from None


@contextmanager
def _progress(enabled: bool = True) -> Iterator[Callable[[str, float], None]]:
    """Yield an ``on_stage(stage, fraction)`` callback backed by a rich progress bar."""
    if not enabled or not console.is_terminal:
        yield lambda stage, fraction: None
        return
    columns = (
        TextColumn("[bold blue]{task.description}"),
        BarColumn(),
        TextColumn("{task.percentage:>3.0f}%"),
        TimeElapsedColumn(),
    )
    tasks: dict[str, TaskID] = {}
    with Progress(*columns, console=console, transient=True) as progress:

        def on_stage(stage: str, fraction: float) -> None:
            if stage not in tasks:
                tasks[stage] = progress.add_task(STAGE_LABELS.get(stage, stage), total=1.0)
            progress.update(tasks[stage], completed=fraction)

        yield on_stage


def _transcribe_options(
    model: str | None, language: str | None, device: str, glossary: Glossary | None = None
) -> TranscribeOptions:
    return TranscribeOptions(
        model=model,
        language=language,
        device=device,
        hotwords=glossary.terms if glossary and glossary.terms else None,
    )


def _censor(enabled: bool, words_file: Path | None) -> Censor | None:
    if words_file is not None:
        return Censor.from_file(words_file, include_builtin=enabled)
    return Censor.default() if enabled else None


_SIZE_RE = re.compile(r"^(\d{2,5})[x:](\d{2,5})$")


def _parse_size(value: str | None) -> tuple[int, int] | None:
    if value is None:
        return None
    match = _SIZE_RE.match(value.strip().lower())
    if not match:
        raise InputError(f"--size must look like 1080x1920 (got {value!r})")
    return int(match.group(1)), int(match.group(2))


def _report(outputs: list[Path] | tuple[Path, ...]) -> None:
    for path in outputs:
        console.print(Text.assemble(("✓", "green"), f" {path}"), soft_wrap=True)


# ---------------------------------------------------------------------------
# Commands
# ---------------------------------------------------------------------------


@app.command("caption")
def caption_cmd(
    source: Annotated[Path, typer.Argument(help="Video or audio file.", dir_okay=False)],
    output: Annotated[
        Optional[list[Path]],  # noqa: UP045
        typer.Option(
            "--output",
            "-o",
            help="Output file; the extension picks the format (.mp4/.mov/.mkv/.webm burn, "
            ".ass/.srt/.vtt/.json write). Repeatable. Default: <name>.captioned.mp4.",
        ),
    ] = None,
    preset: PresetOpt = "shorts",
    style_file: StyleFileOpt = None,
    set_: SetOpt = None,
    model: ModelOpt = None,
    language: LanguageOpt = None,
    device: DeviceOpt = "auto",
    glossary: Annotated[
        Optional[Path],  # noqa: UP045
        typer.Option(
            "--glossary",
            "-g",
            help="Fix names/jargon: TOML \\[replace] table or 'wrong => right' lines. "
            "Terms are also fed to Whisper as hotwords.",
            dir_okay=False,
        ),
    ] = None,
    censor: Annotated[bool, typer.Option("--censor", help="Mask profanity (f***).")] = False,
    censor_list: Annotated[
        Optional[Path],  # noqa: UP045
        typer.Option("--censor-list", help="Extra words to mask, one per line.", dir_okay=False),
    ] = None,
    fonts_dir: FontsDirOpt = None,
    crf: CrfOpt = 20,
    keep_ass: KeepAssOpt = False,
    json_out: Annotated[
        bool, typer.Option("--json", help="Print a JSON summary to stdout.")
    ] = False,
    verbose: VerboseOpt = False,
) -> None:
    """Transcribe a video/audio file and write animated captions (or burn them in)."""
    _setup_logging(verbose)
    with _errors():
        gloss = Glossary.load(glossary) if glossary else None
        options = CaptionOptions(
            preset=resolve_preset(preset, style_file=style_file, overrides=set_ or ()),
            transcribe=_transcribe_options(model, language, device, gloss),
            glossary=gloss,
            censor=_censor(censor, censor_list),
            fonts_dir=fonts_dir,
            crf=crf,
            keep_ass=keep_ass,
        )
        with _progress(not json_out) as on_stage:
            result = caption(source, output or (), options, on_stage=on_stage)
        if json_out:
            out.print_json(json.dumps(result.summary(), ensure_ascii=False))
        else:
            _report(result.outputs)
            console.print(
                f"[dim]{len(result.transcript.words)} words · {len(result.cues)} cues · "
                f"{result.transcript.language or '?'} · {result.seconds:.1f}s[/]"
            )


@app.command("transcribe")
def transcribe_cmd(
    source: Annotated[Path, typer.Argument(help="Video or audio file.", dir_okay=False)],
    output: Annotated[
        Optional[Path],  # noqa: UP045
        typer.Option("--output", "-o", help="words.json path (default: <name>.words.json)."),
    ] = None,
    model: ModelOpt = None,
    language: LanguageOpt = None,
    device: DeviceOpt = "auto",
    verbose: VerboseOpt = False,
) -> None:
    """Transcribe to a word-level JSON you can edit by hand and then [bold]render[/]."""
    _setup_logging(verbose)
    with _errors():
        if not source.is_file():
            raise InputError(f"File not found: {source}")
        target = output or source.with_name(f"{source.stem}.words.json")
        refuse_overwrite([target], source)
        with _progress() as on_stage:
            transcript = transcribe(
                source,
                _transcribe_options(model, language, device),
                on_progress=lambda f: on_stage("transcribe", f),
            )
        transcript.save(target)
        _report([target])
        console.print(f"[dim]{len(transcript.words)} words · {transcript.language or '?'}[/]")


@app.command("render")
def render_cmd(
    words: Annotated[Path, typer.Argument(help="words.json from `legendaai transcribe`.")],
    output: Annotated[
        list[Path],
        typer.Option("--output", "-o", help="Output file(s): .ass/.srt/.vtt or a video to burn."),
    ],
    video: Annotated[
        Optional[Path],  # noqa: UP045
        typer.Option("--video", help="Source video (required to burn; sets the .ass size)."),
    ] = None,
    size: Annotated[
        Optional[str],  # noqa: UP045
        typer.Option("--size", help="Canvas for .ass without --video, e.g. 1080x1920."),
    ] = None,
    preset: PresetOpt = "shorts",
    style_file: StyleFileOpt = None,
    set_: SetOpt = None,
    glossary: Annotated[
        Optional[Path],  # noqa: UP045
        typer.Option("--glossary", "-g", help="Glossary to apply.", dir_okay=False),
    ] = None,
    censor: Annotated[bool, typer.Option("--censor", help="Mask profanity.")] = False,
    censor_list: Annotated[
        Optional[Path],  # noqa: UP045
        typer.Option("--censor-list", help="Extra words to mask.", dir_okay=False),
    ] = None,
    fonts_dir: FontsDirOpt = None,
    crf: CrfOpt = 20,
    keep_ass: KeepAssOpt = False,
) -> None:
    """Render captions from a words.json — no transcription, instant re-styling."""
    with _errors():
        transcript = Transcript.load(words)
        options = CaptionOptions(
            preset=resolve_preset(preset, style_file=style_file, overrides=set_ or ()),
            glossary=Glossary.load(glossary) if glossary else None,
            censor=_censor(censor, censor_list),
            fonts_dir=fonts_dir,
            crf=crf,
            keep_ass=keep_ass,
        )
        cleaned = clean_transcript(transcript, options.glossary, options.censor)
        with _progress() as on_stage:
            _, written = write_outputs(
                cleaned,
                output,
                options,
                words=words,
                video=video,
                size=_parse_size(size),
                on_stage=on_stage,
            )
        _report(written)


@app.command("presets")
def presets_cmd(
    show: Annotated[
        Optional[str],  # noqa: UP045
        typer.Option("--show", help="Print one preset as TOML-ready JSON."),
    ] = None,
) -> None:
    """List the built-in presets."""
    with _errors():
        if show:
            out.print_json(json.dumps(load_preset(show).to_dict(), ensure_ascii=False))
            return
        table = Table(title="legendaai presets", show_lines=False)
        table.add_column("name", style="bold cyan")
        table.add_column("aspect")
        table.add_column("highlight")
        table.add_column("description")
        for p in list_presets():
            table.add_row(p.name, p.aspect, p.style.highlight, p.description)
        out.print(table)


@app.command("mcp")
def mcp_cmd() -> None:
    """Run the MCP server over stdio (for Claude Code, Codex, Cursor…)."""
    try:
        from legendaai.mcp_server import run
    except ImportError as exc:  # pragma: no cover - optional extra
        console.print(
            "[bold red]error:[/] the MCP server needs the optional extra: "
            "[cyan]pip install 'legendaai\\[mcp]'[/]"
        )
        raise typer.Exit(1) from exc
    run()


if __name__ == "__main__":  # pragma: no cover
    sys.exit(app())
