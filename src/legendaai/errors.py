"""Exception hierarchy. Every error raised on purpose derives from :class:`LegendaError`."""

from __future__ import annotations


class LegendaError(Exception):
    """Base class for user-facing errors (printed without a traceback by the CLI)."""


class FFmpegNotFoundError(LegendaError):
    def __init__(self, binary: str = "ffmpeg") -> None:
        super().__init__(
            f"`{binary}` was not found on PATH. Install FFmpeg (https://ffmpeg.org/download.html) "
            "or point LEGENDAAI_FFMPEG / LEGENDAAI_FFPROBE to the binaries."
        )


class FFmpegError(LegendaError):
    def __init__(self, message: str, stderr: str = "") -> None:
        tail = "\n".join(stderr.strip().splitlines()[-12:])
        super().__init__(f"{message}\n{tail}" if tail else message)
        self.stderr = stderr


class PresetError(LegendaError):
    pass


class TranscriptionError(LegendaError):
    pass


class InputError(LegendaError):
    pass
