from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from legendaai.errors import FFmpegError, FFmpegNotFoundError, InputError
from legendaai.ffmpeg import (
    MediaInfo,
    build_burn_command,
    burn_subtitles,
    check_filter_name,
    find_binary,
    has_subtitles_filter,
    lists_subtitles_filter,
    parse_probe,
    probe,
)
from legendaai.models import Cue, Word
from legendaai.presets import resolve_preset
from legendaai.writers.ass import render_ass

HAS_FFMPEG = shutil.which("ffmpeg") is not None and shutil.which("ffprobe") is not None
needs_ffmpeg = pytest.mark.skipif(not HAS_FFMPEG, reason="ffmpeg/ffprobe not installed")
needs_libass = pytest.mark.skipif(
    not HAS_FFMPEG or not has_subtitles_filter(shutil.which("ffmpeg") or "ffmpeg"),
    reason="ffmpeg built without libass (no subtitles filter)",
)

FILTERS_WITH_LIBASS = """Filters:
  T.. = Timeline support
 ... ass               V->V       Render ASS subtitles onto input video using the libass library.
 ... subtitles         V->V       Render text subtitles onto input video using the libass library.
"""
FILTERS_WITHOUT_LIBASS = """Filters:
 ... scale             V->V       Scale the input video size and/or convert the image format.
 ... dvdsub_subtitles  V->V       Not the real thing.
"""


def test_lists_subtitles_filter() -> None:
    assert lists_subtitles_filter(FILTERS_WITH_LIBASS)
    assert not lists_subtitles_filter(FILTERS_WITHOUT_LIBASS)
    assert not lists_subtitles_filter("")


def test_has_subtitles_filter_missing_binary(tmp_path: Path) -> None:
    assert not has_subtitles_filter(str(tmp_path / "no-such-ffmpeg"))


def test_burn_without_libass_explains(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    fake = tmp_path / "ffmpeg"
    fake.write_text("", "utf-8")
    monkeypatch.setenv("LEGENDAAI_FFMPEG", str(fake))
    monkeypatch.setattr("legendaai.ffmpeg.has_subtitles_filter", lambda _ffmpeg: False)
    info = MediaInfo(
        path=tmp_path / "in.mp4",
        width=1080,
        height=1920,
        duration=1.0,
        has_video=True,
        has_audio=False,
    )
    with pytest.raises(FFmpegError, match="libass"):
        burn_subtitles(info.path, "", tmp_path / "out.mp4", info=info)
    assert not (tmp_path / "out.mp4").exists()


def test_find_binary_env_override(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    fake = tmp_path / "my-ffmpeg"
    fake.write_text("", "utf-8")
    monkeypatch.setenv("LEGENDAAI_FFMPEG", str(fake))
    assert find_binary("ffmpeg") == str(fake)


def test_find_binary_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("LEGENDAAI_FFPROBE", raising=False)
    monkeypatch.setenv("PATH", "")
    with pytest.raises(FFmpegNotFoundError):
        find_binary("ffprobe")


def test_parse_probe_rotation_and_cover_art() -> None:
    data = {
        "streams": [
            {
                "codec_type": "video",
                "width": 600,
                "height": 600,
                "disposition": {"attached_pic": 1},
            },
            {
                "codec_type": "video",
                "width": 1920,
                "height": 1080,
                "side_data_list": [{"rotation": -90}],
            },
            {"codec_type": "audio", "codec_name": "aac"},
        ],
        "format": {"duration": "12.5"},
    }
    info = parse_probe(Path("x.mp4"), data)
    assert info.size == (1080, 1920)
    assert info.duration == pytest.approx(12.5)
    assert info.has_audio and info.audio_codec == "aac"


def test_parse_probe_audio_only() -> None:
    info = parse_probe(Path("x.m4a"), {"streams": [{"codec_type": "audio", "duration": "3"}]})
    assert not info.has_video
    assert info.size is None
    assert info.duration == pytest.approx(3)


def test_check_filter_name() -> None:
    assert check_filter_name("captions.ass") == "captions.ass"
    for bad in ["C:/fonts", "a b", "x'y", "[x]", "a,b", "a;b", "a:b", "", "../up"]:
        with pytest.raises(ValueError):
            check_filter_name(bad)


def _info(**kw: object) -> MediaInfo:
    base: dict[str, object] = {
        "path": Path("in.mp4"),
        "width": 1080,
        "height": 1920,
        "duration": 5.0,
        "has_video": True,
        "has_audio": True,
        "audio_codec": "aac",
    }
    base.update(kw)
    return MediaInfo(**base)  # type: ignore[arg-type]


def test_build_burn_command_mp4() -> None:
    cmd = build_burn_command(
        "ffmpeg", Path("in.mp4"), Path("out.mp4"), ass_name="captions.ass", info=_info()
    )
    assert cmd[cmd.index("-c:v") + 1] == "libx264"
    assert cmd[cmd.index("-c:a") + 1] == "copy"
    assert "+faststart" in cmd
    assert cmd[cmd.index("-vf") + 1] == "subtitles=filename=captions.ass"


def test_build_burn_command_webm_and_reencode(tmp_path: Path) -> None:
    cmd = build_burn_command(
        "ffmpeg",
        Path("in.mov"),
        Path("out.webm"),
        ass_name="captions.ass",
        info=_info(audio_codec="pcm_s16le"),
        fonts_name="fonts",
    )
    assert cmd[cmd.index("-c:v") + 1] == "libvpx-vp9"
    assert cmd[cmd.index("-c:a") + 1] == "libopus"
    assert cmd[cmd.index("-vf") + 1] == "subtitles=filename=captions.ass:fontsdir=fonts"
    assert "+faststart" not in cmd
    mkv = build_burn_command(
        "ffmpeg",
        Path("in.mov"),
        Path("out.mkv"),
        ass_name="c.ass",
        info=_info(audio_codec="opus"),
    )
    assert mkv[mkv.index("-c:a") + 1] == "aac"


def test_build_burn_command_pads_odd_sizes_for_x264() -> None:
    odd = _info(width=641, height=361)
    cmd = build_burn_command("ffmpeg", Path("in.mp4"), Path("out.mp4"), ass_name="c.ass", info=odd)
    assert cmd[cmd.index("-vf") + 1] == "subtitles=filename=c.ass,pad=ceil(iw/2)*2:ceil(ih/2)*2"
    webm = build_burn_command(
        "ffmpeg", Path("in.mp4"), Path("out.webm"), ass_name="c.ass", info=odd
    )
    assert webm[webm.index("-vf") + 1] == "subtitles=filename=c.ass"  # VP9 takes odd sizes


def test_probe_missing_file(tmp_path: Path) -> None:
    with pytest.raises(InputError):
        probe(tmp_path / "nope.mp4")


@needs_libass
def test_burn_real_video_with_hostile_path(tmp_path: Path) -> None:
    # ":" is not allowed in Windows file names; everything else is still hostile to the
    # filter-graph parser on every platform.
    name = "pasta com espaço, [colchetes] 'aspas'; vírgula"
    if sys.platform != "win32":
        name += "; dois:pontos"
    folder = tmp_path / name
    folder.mkdir()
    source = folder / "entrada.mp4"
    subprocess.run(
        [
            "ffmpeg",
            "-hide_banner",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            "color=c=0x202040:s=180x320:d=1.2:r=15",
            "-f",
            "lavfi",
            "-i",
            "sine=f=440:d=1.2",
            "-shortest",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            str(source),
        ],
        check=True,
    )
    info = probe(source)
    assert info.size == (180, 320) and info.has_audio
    cue = Cue(lines=((Word("oi", 0.1, 0.5), Word("gente", 0.5, 1.0)),), start=0.1, end=1.1)
    ass = render_ass([cue], resolve_preset("shorts"), size=info.size)
    fonts = folder / "minhas fontes"
    fonts.mkdir()
    seen: list[float] = []
    out = burn_subtitles(
        source,
        ass,
        folder / "saída final.mp4",
        info=info,
        fonts_dir=fonts,
        on_progress=seen.append,
    )
    result = probe(out)
    assert result.has_video and result.has_audio
    assert result.size == (180, 320)
    assert seen and seen[-1] == pytest.approx(1.0)


@needs_libass
def test_burn_real_video_with_odd_size(tmp_path: Path) -> None:
    source = tmp_path / "odd.mkv"
    subprocess.run(
        [
            "ffmpeg",
            "-hide_banner",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            "testsrc=s=181x321:d=1:r=15",  # RGB source: keeps the odd size
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv444p",
            str(source),
        ],
        check=True,
    )
    info = probe(source)
    assert info.size == (181, 321)
    cue = Cue(lines=((Word("oi", 0.1, 0.5),),), start=0.1, end=0.9)
    ass = render_ass([cue], resolve_preset("shorts"), size=info.size)
    out = burn_subtitles(source, ass, tmp_path / "out.mp4", info=info)
    assert probe(out).size == (182, 322)
