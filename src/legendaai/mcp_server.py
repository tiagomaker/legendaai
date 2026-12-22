"""Model Context Protocol server: lets AI agents (Claude Code, Codex, Cursor…) caption
videos with legendaai. Run it with ``legendaai mcp`` (stdio transport).

Every tool is a thin wrapper around :mod:`legendaai.pipeline`; the blocking work
runs in a worker thread so the event loop stays responsive.
"""

from __future__ import annotations

import functools
from collections.abc import Callable
from pathlib import Path
from typing import Any, TypeVar

import anyio.to_thread
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations

from legendaai import __version__
from legendaai.errors import LegendaError
from legendaai.models import Transcript
from legendaai.pipeline import (
    CaptionOptions,
    caption,
    clean_transcript,
    refuse_overwrite,
    write_outputs,
)
from legendaai.postprocess import Censor, Glossary
from legendaai.presets import list_presets, resolve_preset
from legendaai.transcribe import TranscribeOptions, transcribe

T = TypeVar("T")

INSTRUCTIONS = """\
legendaai turns speech in a video or audio file into word-by-word animated captions
(the bold, highlighted style used on YouTube Shorts, Instagram Reels and TikTok).
Everything runs locally: Whisper for transcription, ffmpeg for burning.

Typical flow:
1. `caption` with a video path -> writes <name>.captioned.mp4 next to it.
   Pass outputs like ["clip.srt", "clip.ass"] to get subtitle files instead.
2. To tweak the look without re-transcribing, call `transcribe` once to get a
   words.json, fix any words in it, then call `render` as often as you like.
Use `list_presets` to see the styles; `overrides` accepts key=value strings such as
"highlight_color=#00E5FF", "font_size=0.08" or "layout.max_lines=1".
Paths may be absolute or relative to the server's working directory.
"""

server: MCPServer = MCPServer(
    name="legendaai",
    title="legendaai — animated captions",
    description="Word-by-word animated captions for short-form video, 100% local.",
    instructions=INSTRUCTIONS,
    version=__version__,
)

_WRITES = ToolAnnotations(read_only_hint=False, destructive_hint=False, open_world_hint=False)


def _path(value: str) -> Path:
    return Path(value).expanduser().resolve()


async def _in_thread(func: Callable[[], T]) -> T:
    return await anyio.to_thread.run_sync(func)


def _wrap_errors(func: Callable[[], T]) -> Callable[[], T]:
    """Re-raise library errors as ToolError so the client sees a clean message.

    The SDK only forwards the text of ``ToolError``; any other exception counts as a
    crash and reaches the client as a bare "Error executing tool <name>".
    """

    @functools.wraps(func)
    def inner() -> T:
        try:
            return func()
        except LegendaError as exc:
            raise ToolError(str(exc)) from exc

    return inner


def _censor(enabled: bool) -> Censor | None:
    return Censor.default() if enabled else None


@server.tool(
    name="caption",
    title="Caption a video",
    description=(
        "Transcribe a video/audio file and write animated captions. Output format is "
        "chosen by extension: .mp4/.mov/.mkv/.webm burn captions into the video, "
        ".ass/.srt/.vtt write subtitle files, .json writes the word timings. Without "
        "outputs, videos get <name>.captioned.mp4 and audio gets <name>.srt."
    ),
    annotations=_WRITES,
)
async def caption_tool(
    input_path: str,
    outputs: list[str] | None = None,
    preset: str = "shorts",
    overrides: list[str] | None = None,
    language: str | None = None,
    model: str | None = None,
    glossary_path: str | None = None,
    censor: bool = False,
) -> dict[str, Any]:
    """Caption ``input_path``; returns the transcript summary and written files."""

    def work() -> dict[str, Any]:
        glossary = Glossary.load(_path(glossary_path)) if glossary_path else None
        options = CaptionOptions(
            preset=resolve_preset(preset, overrides=overrides or ()),
            transcribe=TranscribeOptions(model=model, language=language),
            glossary=glossary,
            censor=_censor(censor),
        )
        result = caption(_path(input_path), [_path(p) for p in outputs or ()], options)
        return result.summary()

    return await _in_thread(_wrap_errors(work))


@server.tool(
    name="transcribe",
    title="Transcribe to words.json",
    description=(
        "Transcribe a video/audio file into an editable JSON with one entry per word "
        "(text, start, end, probability). Feed it to `render` to restyle captions "
        "without transcribing again."
    ),
    annotations=_WRITES,
)
async def transcribe_tool(
    input_path: str,
    output_path: str | None = None,
    language: str | None = None,
    model: str | None = None,
) -> dict[str, Any]:
    """Write ``<name>.words.json`` (or ``output_path``) and return a short summary."""

    def work() -> dict[str, Any]:
        source = _path(input_path)
        target = (
            _path(output_path) if output_path else source.with_name(f"{source.stem}.words.json")
        )
        refuse_overwrite([target], source)
        transcript = transcribe(source, TranscribeOptions(model=model, language=language))
        transcript.save(target)
        return {
            "output": str(target),
            "language": transcript.language,
            "duration": transcript.duration,
            "words": len(transcript.words),
            "text": transcript.text,
        }

    return await _in_thread(_wrap_errors(work))


@server.tool(
    name="render",
    title="Render captions from words.json",
    description=(
        "Render captions from a words.json produced by `transcribe` (possibly edited). "
        "Pass `video_path` to burn into a video or to size .ass files to it; "
        "otherwise the preset's aspect ratio is used."
    ),
    annotations=_WRITES,
)
async def render_tool(
    words_path: str,
    outputs: list[str],
    video_path: str | None = None,
    preset: str = "shorts",
    overrides: list[str] | None = None,
    glossary_path: str | None = None,
    censor: bool = False,
) -> dict[str, Any]:
    """Render ``outputs`` from word timings; no speech model is loaded."""

    def work() -> dict[str, Any]:
        options = CaptionOptions(
            preset=resolve_preset(preset, overrides=overrides or ()),
            glossary=Glossary.load(_path(glossary_path)) if glossary_path else None,
            censor=_censor(censor),
        )
        words = _path(words_path)
        transcript = clean_transcript(Transcript.load(words), options.glossary, options.censor)
        cues, written = write_outputs(
            transcript,
            [_path(p) for p in outputs],
            options,
            words=words,
            video=_path(video_path) if video_path else None,
        )
        return {"outputs": [str(p) for p in written], "cues": len(cues)}

    return await _in_thread(_wrap_errors(work))


@server.tool(
    name="list_presets",
    title="List caption presets",
    description="List the built-in caption presets with their settings.",
    annotations=ToolAnnotations(read_only_hint=True, idempotent_hint=True, open_world_hint=False),
)
async def list_presets_tool() -> dict[str, Any]:
    """Return every built-in preset as a dict (name, description, style, layout)."""
    return {"presets": [p.to_dict() for p in list_presets()]}


def run() -> None:
    """Serve over stdio until the client disconnects."""
    server.run(transport="stdio")
