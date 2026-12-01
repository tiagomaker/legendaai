"""Thin, dependency-free wrapper around the ``ffmpeg`` / ``ffprobe`` binaries."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from legendaai.errors import FFmpegError, FFmpegNotFoundError, InputError

ProgressCallback = Callable[[float], None]


def find_binary(name: str) -> str:
    """Resolve ``ffmpeg``/``ffprobe`` from ``LEGENDAAI_<NAME>`` or ``PATH``."""
    override = os.environ.get(f"LEGENDAAI_{name.upper()}")
    if override:
        if Path(override).is_file() or shutil.which(override):
            return override
        raise FFmpegNotFoundError(override)
    found = shutil.which(name)
    if not found:
        raise FFmpegNotFoundError(name)
    return found


@dataclass(frozen=True)
class MediaInfo:
    path: Path
    width: int | None
    height: int | None
    duration: float | None
    has_video: bool
    has_audio: bool
    audio_codec: str | None = None

    @property
    def size(self) -> tuple[int, int] | None:
        if self.width and self.height:
            return self.width, self.height
        return None


def _rotation(stream: dict[str, Any]) -> int:
    for side in stream.get("side_data_list") or []:
        if "rotation" in side:
            try:
                return int(float(side["rotation"])) % 360
            except (TypeError, ValueError):
                pass
    try:
        return int(stream.get("tags", {}).get("rotate", 0)) % 360
    except (TypeError, ValueError):
        return 0


def parse_probe(path: Path, data: dict[str, Any]) -> MediaInfo:
    """Build :class:`MediaInfo` from ``ffprobe -print_format json`` output."""
    streams = data.get("streams") or []
    video = next(
        (
            s
            for s in streams
            if s.get("codec_type") == "video"
            and not (s.get("disposition") or {}).get("attached_pic")
        ),
        None,
    )
    audio = next((s for s in streams if s.get("codec_type") == "audio"), None)
    width = height = None
    if video is not None:
        width, height = video.get("width"), video.get("height")
        if width and height and _rotation(video) in (90, 270):
            width, height = height, width
    duration: float | None = None
    for source in (data.get("format") or {}, video or {}, audio or {}):
        try:
            duration = float(source["duration"])
            break
        except (KeyError, TypeError, ValueError):
            continue
    return MediaInfo(
        path=path,
        width=int(width) if width else None,
        height=int(height) if height else None,
        duration=duration,
        has_video=video is not None,
        has_audio=audio is not None,
        audio_codec=audio.get("codec_name") if audio else None,
    )


def probe(path: Path) -> MediaInfo:
    if not path.is_file():
        raise InputError(f"File not found: {path}")
    cmd = [
        find_binary("ffprobe"),
        "-v",
        "error",
        "-print_format",
        "json",
        "-show_streams",
        "-show_format",
        str(path),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if proc.returncode != 0:
        raise FFmpegError(f"ffprobe could not read {path}", proc.stderr)
    try:
        data = json.loads(proc.stdout or "{}")
    except json.JSONDecodeError as exc:
        raise FFmpegError(f"ffprobe returned invalid JSON for {path}") from exc
    return parse_probe(path, data)


def escape_filter_value(value: str) -> str:
    """Escape a value for use inside an ffmpeg filtergraph option.

    Two levels apply: the filter's option parser (quoting with ``'``) and then the
    filtergraph parser (``\\ ' [ ] , ;`` are special). See
    https://ffmpeg.org/ffmpeg-filters.html#Notes-on-filtergraph-escaping
    """
    level1 = "'" + value.replace("'", "'\\''") + "'"
    out = []
    for ch in level1:
        if ch in "\\'[],;":
            out.append("\\")
        out.append(ch)
    return "".join(out)


def build_burn_command(
    ffmpeg: str,
    source: Path,
    output: Path,
    *,
    ass_name: str,
    info: MediaInfo,
    fonts_dir: Path | None = None,
    crf: int = 20,
    preset: str = "medium",
) -> list[str]:
    vf = f"subtitles={escape_filter_value(ass_name)}"
    if fonts_dir is not None:
        vf += f":fontsdir={escape_filter_value(str(fonts_dir.resolve()))}"
    suffix = output.suffix.lower()
    webm = suffix == ".webm"
    if webm:
        video_args = ["-c:v", "libvpx-vp9", "-crf", str(crf + 12), "-b:v", "0"]
    else:
        video_args = ["-c:v", "libx264", "-preset", preset, "-crf", str(crf)]
    cmd = [
        ffmpeg,
        "-hide_banner",
        "-y",
        "-i",
        str(source.resolve()),
        "-vf",
        vf,
        "-map",
        "0:v:0",
        "-map",
        "0:a:0?",
        *video_args,
        "-pix_fmt",
        "yuv420p",
    ]
    if info.has_audio:
        if webm:
            cmd += ["-c:a", "libopus", "-b:a", "160k"]
        elif info.audio_codec == "aac":
            cmd += ["-c:a", "copy"]
        else:
            cmd += ["-c:a", "aac", "-b:a", "192k"]
    if suffix in {".mp4", ".mov"}:
        cmd += ["-movflags", "+faststart"]
    cmd += ["-progress", "pipe:1", "-nostats", str(output.resolve())]
    return cmd


def burn_subtitles(
    source: Path,
    ass_text: str,
    output: Path,
    *,
    info: MediaInfo | None = None,
    fonts_dir: Path | None = None,
    crf: int = 20,
    on_progress: ProgressCallback | None = None,
) -> Path:
    """Render ``ass_text`` onto ``source`` and write ``output`` (audio is preserved).

    The ``.ass`` file is written to a temporary directory used as ffmpeg's working
    directory, so the subtitles filter only ever sees a plain relative file name —
    no escaping pitfalls with spaces, colons or Windows drive letters.
    """
    info = info or probe(source)
    if not info.has_video:
        raise InputError(f"{source} has no video stream to burn captions into")
    ffmpeg = find_binary("ffmpeg")
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="legendaai-") as tmp:
        tmp_dir = Path(tmp)
        (tmp_dir / "captions.ass").write_text(ass_text, "utf-8")
        cmd = build_burn_command(
            ffmpeg,
            source,
            output,
            ass_name="captions.ass",
            info=info,
            fonts_dir=fonts_dir,
            crf=crf,
        )
        stderr_path = tmp_dir / "ffmpeg.log"
        with stderr_path.open("w", encoding="utf-8", errors="replace") as err:
            proc = subprocess.Popen(
                cmd,
                cwd=tmp_dir,
                stdout=subprocess.PIPE,
                stderr=err,
                stdin=subprocess.DEVNULL,
                text=True,
                encoding="utf-8",
                errors="replace",
            )
            assert proc.stdout is not None
            for line in proc.stdout:
                key, _, value = line.strip().partition("=")
                if key == "out_time_us" and on_progress and info.duration:
                    try:
                        seconds = int(value) / 1_000_000
                    except ValueError:
                        continue
                    on_progress(min(1.0, max(0.0, seconds / info.duration)))
            code = proc.wait()
        if code != 0:
            raise FFmpegError(
                f"ffmpeg failed (exit {code})", stderr_path.read_text("utf-8", errors="replace")
            )
    if on_progress:
        on_progress(1.0)
    return output
