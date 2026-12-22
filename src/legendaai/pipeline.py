"""High-level orchestration shared by the CLI and the MCP server.

``transcribe -> clean up words -> segment into cues -> write files / burn video``
"""

from __future__ import annotations

import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path

from legendaai.errors import InputError
from legendaai.ffmpeg import MediaInfo, burn_subtitles, probe
from legendaai.models import Cue, Transcript
from legendaai.postprocess import Censor, Glossary, normalize_words
from legendaai.presets import Preset, load_preset
from legendaai.segment import segment
from legendaai.transcribe import TranscribeOptions, transcribe
from legendaai.writers import render_ass, render_srt, render_vtt

SUBTITLE_EXTS = {".srt": "srt", ".vtt": "vtt", ".ass": "ass", ".json": "json"}
VIDEO_EXTS = {".mp4", ".mov", ".mkv", ".webm"}

StageCallback = Callable[[str, float], None]
"""``(stage, fraction)`` with stage in ``transcribe`` / ``render`` / ``burn``."""


def output_kind(path: Path) -> str:
    """``srt`` / ``vtt`` / ``ass`` / ``json`` / ``video`` from the file extension."""
    ext = path.suffix.lower()
    if ext in SUBTITLE_EXTS:
        return SUBTITLE_EXTS[ext]
    if ext in VIDEO_EXTS:
        return "video"
    supported = ", ".join([*SUBTITLE_EXTS, *sorted(VIDEO_EXTS)])
    raise InputError(f"Unsupported output {path.name!r}; use one of: {supported}")


def default_output(source: Path, info: MediaInfo | None) -> Path:
    if info is not None and info.has_video:
        return source.with_name(f"{source.stem}.captioned.mp4")
    return source.with_suffix(".srt")


@dataclass(frozen=True)
class CaptionOptions:
    preset: Preset
    transcribe: TranscribeOptions = field(default_factory=TranscribeOptions)
    glossary: Glossary | None = None
    censor: Censor | None = None
    fonts_dir: Path | None = None
    crf: int = 20
    keep_ass: bool = False


@dataclass(frozen=True)
class CaptionResult:
    transcript: Transcript
    cues: tuple[Cue, ...]
    outputs: tuple[Path, ...]
    seconds: float

    def summary(self) -> dict[str, object]:
        return {
            "language": self.transcript.language,
            "duration": self.transcript.duration,
            "words": len(self.transcript.words),
            "cues": len(self.cues),
            "outputs": [str(p) for p in self.outputs],
            "elapsed_seconds": round(self.seconds, 2),
            "text": self.transcript.text,
        }


def clean_transcript(
    transcript: Transcript, glossary: Glossary | None = None, censor: Censor | None = None
) -> Transcript:
    words = normalize_words(transcript.words)
    if glossary is not None:
        words = glossary.apply(words)
    if censor is not None:
        words = censor.apply(words)
    return transcript.with_words(words)


def build_cues(transcript: Transcript, preset: Preset) -> list[Cue]:
    return segment(transcript.words, preset.layout, total_duration=transcript.duration)


def render_subtitles(
    kind: str,
    cues: Sequence[Cue],
    preset: Preset,
    *,
    size: tuple[int, int] | None = None,
    title: str = "legendaai",
) -> str:
    if kind == "srt":
        return render_srt(cues)
    if kind == "vtt":
        return render_vtt(cues)
    if kind == "ass":
        return render_ass(cues, preset, size=size, title=title)
    raise InputError(f"{kind!r} is not a subtitle format")


def refuse_overwrite(outputs: Sequence[Path], *inputs: Path | None) -> None:
    """Raise if an output is one of the files being read (also through a link)."""
    for source in inputs:
        if source is None or not source.exists():
            continue
        if any(path.exists() and path.samefile(source) for path in outputs):
            raise InputError(f"Refusing to overwrite the input file {source.name}")


def write_outputs(
    transcript: Transcript,
    outputs: Sequence[Path],
    options: CaptionOptions,
    *,
    words: Path | None = None,
    video: Path | None = None,
    info: MediaInfo | None = None,
    size: tuple[int, int] | None = None,
    on_stage: StageCallback | None = None,
) -> tuple[list[Cue], list[Path]]:
    """Write every requested output for an already-cleaned transcript. ``words`` is the file
    the transcript was read from, if any: like ``video``, it is never written to."""
    kinds = [(path, output_kind(path)) for path in outputs]
    refuse_overwrite(outputs, words, video)
    burn = any(kind == "video" for _, kind in kinds)
    if burn and video is None:
        raise InputError("Burning captions needs the source video (use --video)")
    # The video is also what sizes a standalone .ass, so probe it for that too.
    if video is not None and info is None and (burn or any(kind == "ass" for _, kind in kinds)):
        info = probe(video)
    if burn and video is not None and info is not None and not info.has_video:
        raise InputError(f"{video.name} has no video stream; choose .srt/.vtt/.ass instead")
    if size is None and info is not None:
        size = info.size
    cues = build_cues(transcript, options.preset)
    title = transcript.source or "legendaai"
    written: list[Path] = []
    for path, kind in kinds:
        path.parent.mkdir(parents=True, exist_ok=True)
        if kind == "json":
            transcript.save(path)
        elif kind == "video":
            assert video is not None and info is not None
            ass = render_ass(cues, options.preset, size=info.size, title=title)
            if options.keep_ass:
                path.with_suffix(".ass").write_text(ass, "utf-8")
            burn_subtitles(
                video,
                ass,
                path,
                info=info,
                fonts_dir=options.fonts_dir,
                crf=options.crf,
                on_progress=(lambda f: on_stage("burn", f)) if on_stage else None,
            )
        else:
            text = render_subtitles(kind, cues, options.preset, size=size, title=title)
            path.write_text(text, "utf-8")
        written.append(path)
    return cues, written


def caption(
    source: Path,
    outputs: Sequence[Path] = (),
    options: CaptionOptions | None = None,
    *,
    on_stage: StageCallback | None = None,
) -> CaptionResult:
    """Transcribe ``source`` and write captions. Without ``outputs`` a sensible default
    is chosen: ``<name>.captioned.mp4`` for videos, ``<name>.srt`` for audio."""
    if options is None:
        options = CaptionOptions(preset=load_preset("shorts"))
    started = time.perf_counter()
    source = Path(source)
    if not source.is_file():
        raise InputError(f"File not found: {source}")
    info = probe(source)
    targets = [Path(p) for p in outputs] or [default_output(source, info)]
    refuse_overwrite(targets, source)
    for target in targets:
        kind = output_kind(target)  # validate before the (slow) transcription
        if kind == "video" and not info.has_video:
            raise InputError(f"{source.name} has no video stream; choose .srt/.vtt/.ass instead")

    t_opts = options.transcribe
    if options.glossary is not None and options.glossary.terms and not t_opts.hotwords:
        t_opts = replace(t_opts, hotwords=options.glossary.terms)
    raw = transcribe(
        source,
        t_opts,
        on_progress=(lambda f: on_stage("transcribe", f)) if on_stage else None,
    )
    if raw.duration is None and info.duration is not None:
        raw = replace(raw, duration=info.duration)
    transcript = clean_transcript(raw, options.glossary, options.censor)
    if not transcript.words:
        raise InputError(f"No speech was detected in {source.name}")
    cues, written = write_outputs(
        transcript, targets, options, video=source, info=info, on_stage=on_stage
    )
    return CaptionResult(
        transcript=transcript,
        cues=tuple(cues),
        outputs=tuple(written),
        seconds=time.perf_counter() - started,
    )
