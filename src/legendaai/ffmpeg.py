"""Thin, dependency-free wrapper around the ``ffmpeg`` / ``ffprobe`` binaries."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from functools import lru_cache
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


_SUBTITLES_FILTER = re.compile(r"^\s*\S+\s+subtitles\s", re.MULTILINE)


def lists_subtitles_filter(filters_output: str) -> bool:
    """Whether ``ffmpeg -filters`` output includes the libass-backed ``subtitles`` filter."""
    return _SUBTITLES_FILTER.search(filters_output) is not None


@lru_cache(maxsize=8)
def has_subtitles_filter(ffmpeg: str) -> bool:
    """Whether this ffmpeg build can burn captions (some builds ship without libass)."""
    try:
        proc = subprocess.run(
            [ffmpeg, "-hide_banner", "-filters"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
    except OSError:
        return False
    return lists_subtitles_filter(proc.stdout)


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


_SAFE_FILTER_NAME = re.compile(r"[A-Za-z0-9._-]+")


def check_filter_name(name: str) -> str:
    """Return ``name`` if it can go into a filtergraph verbatim, else raise ``ValueError``.

    ffmpeg's filtergraph quoting rules differ between releases (ffmpeg 6 accepts
    ``\\'name\\'``, ffmpeg 8 rejects it), so instead of escaping user paths we only ever
    hand the filter plain relative names inside a private working directory.
    """
    if not _SAFE_FILTER_NAME.fullmatch(name):
        raise ValueError(f"unsafe name for an ffmpeg filtergraph: {name!r}")
    return name


def build_burn_command(
    ffmpeg: str,
    source: Path,
    output: Path,
    *,
    ass_name: str,
    info: MediaInfo,
    fonts_name: str | None = None,
    crf: int = 20,
    preset: str = "medium",
) -> list[str]:
    """Build the ffmpeg argv; ``ass_name``/``fonts_name`` are relative to its cwd."""
    vf = f"subtitles=filename={check_filter_name(ass_name)}"
    if fonts_name is not None:
        vf += f":fontsdir={check_filter_name(fonts_name)}"
    suffix = output.suffix.lower()
    webm = suffix == ".webm"
    if webm:
        video_args = ["-c:v", "libvpx-vp9", "-crf", str(crf + 12), "-b:v", "0"]
    else:
        video_args = ["-c:v", "libx264", "-preset", preset, "-crf", str(crf)]
        if (info.width or 0) % 2 or (info.height or 0) % 2:
            # libx264 with yuv420p rejects odd sizes: pad one pixel instead of failing.
            vf += ",pad=ceil(iw/2)*2:ceil(ih/2)*2"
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

    The ``.ass`` file (and a copy of ``fonts_dir``, if given) is placed in a temporary
    directory used as ffmpeg's working directory, so the subtitles filter only ever
    sees plain relative names: no escaping pitfalls with spaces, quotes, colons or
    Windows drive letters, and no dependence on ffmpeg's version-specific quoting.
    """
    info = info or probe(source)
    if not info.has_video:
        raise InputError(f"{source} has no video stream to burn captions into")
    ffmpeg = find_binary("ffmpeg")
    if not has_subtitles_filter(ffmpeg):
        raise FFmpegError(
            f"{ffmpeg} was built without libass (no 'subtitles' filter), so it cannot burn "
            "captions; install a full ffmpeg build or point LEGENDAAI_FFMPEG at one"
        )
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="legendaai-") as tmp:
        tmp_dir = Path(tmp)
        (tmp_dir / "captions.ass").write_text(ass_text, "utf-8")
        fonts_name = None
        if fonts_dir is not None:
            if not fonts_dir.is_dir():
                raise InputError(f"fonts directory not found: {fonts_dir}")
            shutil.copytree(fonts_dir, tmp_dir / "fonts")
            fonts_name = "fonts"
        cmd = build_burn_command(
            ffmpeg,
            source,
            output,
            ass_name="captions.ass",
            info=info,
            fonts_name=fonts_name,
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
