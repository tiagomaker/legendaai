"""Speech-to-text with word timestamps, powered by faster-whisper (CTranslate2).

This is the only module that touches the speech model; everything downstream works
on plain :class:`~legendaai.models.Word` objects. ``faster_whisper`` is imported
lazily so ``legendaai render`` and the test suite never pay for it.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from functools import lru_cache
from pathlib import Path
from typing import Any

from legendaai.errors import InputError, TranscriptionError
from legendaai.models import Transcript, Word

log = logging.getLogger(__name__)

GPU_MODEL = "large-v3-turbo"
CPU_MODEL = "small"

ProgressCallback = Callable[[float], None]


@dataclass(frozen=True)
class TranscribeOptions:
    model: str | None = None  # None = pick by device
    language: str | None = None  # None = auto-detect
    device: str = "auto"  # auto | cuda | cpu
    compute_type: str | None = None  # None = float16 on CUDA, int8 on CPU
    beam_size: int = 5
    vad: bool = True
    hotwords: Sequence[str] | None = None
    initial_prompt: str | None = None


def cuda_available() -> bool:
    try:
        import ctranslate2

        return int(ctranslate2.get_cuda_device_count()) > 0
    except Exception:  # pragma: no cover - depends on the machine
        return False


def resolve_device(options: TranscribeOptions) -> tuple[str, str, str]:
    """Return ``(device, compute_type, model)`` for the given options."""
    device = options.device
    if device == "auto":
        device = "cuda" if cuda_available() else "cpu"
    if device not in {"cuda", "cpu"}:
        raise TranscriptionError(f"device must be auto, cuda or cpu (got {device!r})")
    compute = options.compute_type or ("float16" if device == "cuda" else "int8")
    model = options.model or (GPU_MODEL if device == "cuda" else CPU_MODEL)
    return device, compute, model


@lru_cache(maxsize=2)
def _load_model(model: str, device: str, compute_type: str) -> Any:
    try:
        from faster_whisper import WhisperModel
    except ImportError as exc:  # pragma: no cover - dependency is required
        raise TranscriptionError(
            "faster-whisper is not installed. Run `pip install legendaai`."
        ) from exc
    log.info("loading whisper model %s on %s (%s)", model, device, compute_type)
    return WhisperModel(model, device=device, compute_type=compute_type)


def _is_cuda_runtime_error(exc: BaseException) -> bool:
    text = str(exc).lower()
    return any(k in text for k in ("cuda", "cublas", "cudnn", "libcu", "gpu"))


def _run(
    path: Path,
    options: TranscribeOptions,
    device: str,
    compute: str,
    model_name: str,
    on_progress: ProgressCallback | None,
) -> Transcript:
    model = _load_model(model_name, device, compute)
    kwargs: dict[str, Any] = {
        "language": options.language,
        "beam_size": options.beam_size,
        "word_timestamps": True,
        "vad_filter": options.vad,
        "initial_prompt": options.initial_prompt,
        "condition_on_previous_text": False,
    }
    if options.hotwords:
        kwargs["hotwords"] = " ".join(options.hotwords)
    try:
        segments, info = model.transcribe(str(path), **kwargs)  # decodes the audio up front
    except IndexError as exc:
        # PyAV raises a bare IndexError when asked to decode the audio of a file without any.
        raise InputError(f"{path.name} has no audio stream to transcribe") from exc
    total = float(getattr(info, "duration", 0) or 0)
    words: list[Word] = []
    for seg in segments:  # generator: decoding happens while iterating
        for w in seg.words or ():
            text = w.word.strip()
            if text:
                words.append(Word(text, float(w.start), float(w.end), float(w.probability)))
        if on_progress and total:
            on_progress(min(1.0, float(seg.end) / total))
    if on_progress:
        on_progress(1.0)
    return Transcript(
        words=tuple(words),
        language=getattr(info, "language", None),
        duration=total or None,
        source=path.name,
    )


def transcribe(
    path: Path,
    options: TranscribeOptions | None = None,
    *,
    on_progress: ProgressCallback | None = None,
) -> Transcript:
    """Transcribe ``path`` (any format ffmpeg can decode) into timed words."""
    options = options or TranscribeOptions()
    if not path.is_file():
        raise InputError(f"File not found: {path}")
    device, compute, model_name = resolve_device(options)
    try:
        return _run(path, options, device, compute, model_name, on_progress)
    except (RuntimeError, OSError, ValueError) as exc:
        # ValueError: unknown model name or language code, or a file that is not media.
        if device == "cuda" and options.device == "auto" and _is_cuda_runtime_error(exc):
            log.warning("CUDA failed (%s); falling back to CPU", exc)
            cpu = replace(options, device="cpu", compute_type=None)
            _, compute, model_name = resolve_device(cpu)
            if options.model:
                model_name = options.model
            try:
                return _run(path, cpu, "cpu", compute, model_name, on_progress)
            except (RuntimeError, OSError, ValueError) as cpu_exc:
                raise TranscriptionError(f"Transcription failed: {cpu_exc}") from cpu_exc
        raise TranscriptionError(f"Transcription failed: {exc}") from exc
