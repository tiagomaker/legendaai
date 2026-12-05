from __future__ import annotations

from pathlib import Path

import pytest

from legendaai.errors import InputError, TranscriptionError
from legendaai.transcribe import TranscribeOptions, transcribe

CPU = TranscribeOptions(model="tiny", device="cpu")


def _failing_run(exc: Exception) -> object:
    def run(*args: object, **kwargs: object) -> None:
        raise exc

    return run


def test_missing_file(tmp_path: Path) -> None:
    with pytest.raises(InputError, match="not found"):
        transcribe(tmp_path / "nope.mp4", CPU)


def test_invalid_language_or_model_is_a_clean_error(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # faster-whisper raises ValueError for `-l pt-BR` or an unknown model name.
    media = tmp_path / "clip.mp4"
    media.write_bytes(b"\x00")
    error = ValueError("'pt-BR' is not a valid language code")
    monkeypatch.setattr("legendaai.transcribe._run", _failing_run(error))
    with pytest.raises(TranscriptionError, match="pt-BR"):
        transcribe(media, CPU)


def test_file_without_audio_is_a_clean_error(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # PyAV's reaction to `container.decode(audio=0)` on a video-only file, which
    # faster-whisper lets through from `model.transcribe()`.
    class NoAudioModel:
        def transcribe(self, *args: object, **kwargs: object) -> None:
            raise IndexError("tuple index out of range")

    media = tmp_path / "silent-movie.mp4"
    media.write_bytes(b"\x00")
    monkeypatch.setattr("legendaai.transcribe._load_model", lambda *args: NoAudioModel())
    with pytest.raises(InputError, match="no audio stream"):
        transcribe(media, CPU)


def test_cpu_retry_after_a_cuda_failure_is_a_clean_error_too(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # The GPU attempt runs out of memory, then the CPU retry trips over `-l pt-BR`.
    def run(path: Path, options: TranscribeOptions, device: str, *rest: object) -> None:
        if device == "cuda":
            raise RuntimeError("CUDA failed with error out of memory")
        raise ValueError("'pt-BR' is not a valid language code")

    media = tmp_path / "clip.mp4"
    media.write_bytes(b"\x00")
    monkeypatch.setattr("legendaai.transcribe.cuda_available", lambda: True)
    monkeypatch.setattr("legendaai.transcribe._run", run)
    with pytest.raises(TranscriptionError, match="pt-BR"):
        transcribe(media, TranscribeOptions(language="pt-BR"))
