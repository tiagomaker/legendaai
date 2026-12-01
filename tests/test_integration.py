"""End-to-end test with a real Whisper model.

Skipped unless ``LEGENDAAI_TEST_MEDIA`` points at a short clip with speech (and
ffmpeg is installed). The model is downloaded on first use, so this is opt-in:

    LEGENDAAI_TEST_MEDIA=clip.mp4 pytest -m integration
"""

from __future__ import annotations

import os
import shutil
from pathlib import Path

import pytest

from legendaai.pipeline import CaptionOptions, caption
from legendaai.presets import resolve_preset
from legendaai.transcribe import TranscribeOptions

pytestmark = pytest.mark.integration

MEDIA = os.environ.get("LEGENDAAI_TEST_MEDIA")


@pytest.mark.skipif(not MEDIA, reason="set LEGENDAAI_TEST_MEDIA to run")
@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not installed")
def test_caption_end_to_end(tmp_path: Path) -> None:
    assert MEDIA is not None
    options = CaptionOptions(
        preset=resolve_preset("shorts"),
        transcribe=TranscribeOptions(model=os.environ.get("LEGENDAAI_TEST_MODEL")),
    )
    outputs = [tmp_path / "out.srt", tmp_path / "out.json", tmp_path / "out.mp4"]
    result = caption(Path(MEDIA), outputs, options)
    assert result.transcript.words
    assert all(p.is_file() and p.stat().st_size > 0 for p in outputs)
