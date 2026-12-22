from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("mcp")
anyio = pytest.importorskip("anyio")

from mcp.server.mcpserver.exceptions import ToolError  # noqa: E402

from legendaai import mcp_server  # noqa: E402
from legendaai.models import Transcript  # noqa: E402


def test_list_presets_tool() -> None:
    result: dict[str, Any] = anyio.run(mcp_server.list_presets_tool)
    names = {p["name"] for p in result["presets"]}
    assert {"shorts", "karaoke"} <= names


def test_render_tool(tmp_path: Path, transcript: Transcript) -> None:
    words = tmp_path / "words.json"
    transcript.save(words)
    out = tmp_path / "out.ass"

    async def go() -> dict[str, Any]:
        return await mcp_server.render_tool(str(words), [str(out)], preset="pop")

    result = anyio.run(go)
    assert result["outputs"] == [str(out.resolve())]
    assert result["cues"] > 0
    assert out.is_file()


def test_tools_do_not_overwrite_what_they_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, transcript: Transcript
) -> None:
    words, video = tmp_path / "words.json", tmp_path / "clip.mp4"
    transcript.save(words)
    video.write_bytes(b"video")
    before = words.read_bytes()
    monkeypatch.setattr(mcp_server, "transcribe", lambda *a, **k: transcript)

    async def render() -> object:
        return await mcp_server.render_tool(str(words), [str(words)], censor=True)

    async def transcribe() -> object:
        return await mcp_server.transcribe_tool(str(video), str(video))

    for call in (render, transcribe):
        with pytest.raises(Exception, match="Refusing to overwrite the input file"):
            anyio.run(call)
    assert words.read_bytes() == before
    assert video.read_bytes() == b"video"


def test_render_tool_reports_clean_errors(tmp_path: Path) -> None:
    # Through the server, as a client would call it: only ToolError text reaches the
    # client, anything else is reported as a bare "Error executing tool render".
    async def go() -> Any:
        arguments = {
            "words_path": str(tmp_path / "nope.json"),
            "outputs": [str(tmp_path / "x.srt")],
        }
        return await mcp_server.server.call_tool("render", arguments)

    with pytest.raises(ToolError, match="File not found"):
        anyio.run(go)


def test_tools_are_registered() -> None:
    async def names() -> set[str]:
        tools = await mcp_server.server.list_tools()
        return {t.name for t in tools}

    assert {"caption", "transcribe", "render", "list_presets"} <= anyio.run(names)
