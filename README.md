<div align="center">

# legendaai

**Word-by-word animated captions for Shorts, Reels and TikTok, generated 100% locally.**

Local Whisper transcription with word timestamps, smart line breaking and styled ASS karaoke,
burned in with ffmpeg. Use it from the CLI or as an MCP server for Claude Code, Codex and Cursor.

[![CI](https://github.com/tiagomaker/legendaai/actions/workflows/ci.yml/badge.svg)](https://github.com/tiagomaker/legendaai/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/tiagomaker/legendaai?sort=semver)](https://github.com/tiagomaker/legendaai/releases)
[![Python](https://img.shields.io/badge/python-3.10%20%7C%203.11%20%7C%203.12%20%7C%203.13-3776AB?logo=python&logoColor=white)](pyproject.toml)
[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)
[![Ruff](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/astral-sh/ruff/main/assets/badge/v2.json)](https://github.com/astral-sh/ruff)

[Português](README.pt-BR.md) · [Changelog](CHANGELOG.md) · [Contributing](CONTRIBUTING.md)

<img src="docs/demo.gif" width="300" alt="legendaai demo: a 9:16 clip with bold uppercase captions where the spoken word turns yellow">

</div>

```bash
legendaai caption video.mp4            # -> video.captioned.mp4
```

The demo above is a real, unedited run on a synthetic Portuguese clip (an edge-tts voice over an
ffmpeg gradient). The whole job (transcription, layout and burn-in) took **5.8 s** on an
RTX 4070 Ti SUPER with `large-v3-turbo`, and [`scripts/make-demo.sh`](scripts/make-demo.sh)
rebuilds it from scratch.

<p align="center">
  <img src="docs/before-after.png" width="540" alt="The same frame before (left) and after (right) legendaai, preset shorts">
  <br><sub>Same frame, before → after (<code>-p shorts</code>)</sub>
</p>

## Why

Auto-captions in editing apps are either locked behind a subscription, upload your footage to
someone's cloud, or break lines in awkward places. legendaai is a small, scriptable tool that:

- **Runs offline.** It uses [faster-whisper](https://github.com/SYSTRAN/faster-whisper) (CTranslate2)
  on CUDA or CPU, and nothing leaves your machine.
- **Times every word.** Each word is highlighted as it is spoken, with a color change, a karaoke
  fill, or one word at a time with a pop.
- **Breaks lines like a human editor would.** Cues end at pauses and sentence ends, lines are
  balanced and bottom-heavy, and duration, word and character limits are configurable.
- **Separates transcription from styling.** Transcribe once to an editable `words.json`, then
  re-render any style in milliseconds.
- **Plugs into agents.** `legendaai mcp` exposes the pipeline as MCP tools, so an agent can say
  "caption this clip in the karaoke style" and get the file back.

## Install

You need **Python 3.10+** and **ffmpeg** built with libass (most package-manager builds qualify; on
macOS use `brew install ffmpeg-full`, since Homebrew's default `ffmpeg` bottle lacks it).

```bash
# recommended: isolated install from GitHub
pipx install "git+https://github.com/tiagomaker/legendaai"

# with the MCP server
pipx install "legendaai[mcp] @ git+https://github.com/tiagomaker/legendaai"

# or a wheel from the latest release
pip install https://github.com/tiagomaker/legendaai/releases/download/v0.1.0/legendaai-0.1.0-py3-none-any.whl
```

<details>
<summary><b>ffmpeg</b></summary>

| OS | Command |
| --- | --- |
| Ubuntu / Debian / WSL | `sudo apt install ffmpeg` |
| macOS | `brew install ffmpeg-full` |
| Windows | `winget install Gyan.FFmpeg` |

`ffmpeg-full` is keg-only, so Homebrew does not put it on your `PATH`. Add it yourself (in
`~/.zshrc` to keep it): `export PATH="$(brew --prefix ffmpeg-full)/bin:$PATH"`.

A different binary can be used with `LEGENDAAI_FFMPEG=/path/to/ffmpeg` (and `LEGENDAAI_FFPROBE`).
</details>

<details>
<summary><b>GPU (CUDA) notes</b></summary>

legendaai picks the device automatically (`--device auto`):

| Device | Default model | Compute type |
| --- | --- | --- |
| CUDA | `large-v3-turbo` | `float16` |
| CPU | `small` | `int8` |

faster-whisper needs **cuBLAS and cuDNN 9** for CUDA 12. The easiest way to get them is via pip:

```bash
pip install nvidia-cublas-cu12 "nvidia-cudnn-cu12==9.*"
export LD_LIBRARY_PATH="$(python -c 'import nvidia.cublas.lib as b, nvidia.cudnn.lib as c; print(b.__path__[0] + ":" + c.__path__[0])')"
```

If CUDA fails to initialise at runtime (missing libraries, out of memory), legendaai logs a
warning and **falls back to CPU** rather than crashing. Use `--device cuda` to make that an error
instead. Models are downloaded once from Hugging Face into the usual cache
(`~/.cache/huggingface`). Pass any faster-whisper model name or a local path with `--model`.
</details>

## Usage

```bash
# burn captions into a video (the extension picks the container)
legendaai caption clip.mp4 -o clip.final.mp4

# several outputs in one pass: burned video + subtitle files
legendaai caption clip.mp4 -o out.mp4 -o out.srt -o out.vtt -o out.ass

# another preset, forced language, and a single tweak
legendaai caption talk.mov -p karaoke -l en -s font_size=0.08 -s layout.max_lines=1

# fix names and jargon (the terms also bias Whisper as hotwords), and mask profanity
legendaai caption podcast.m4a -o podcast.srt -g glossary.txt --censor

# two-step workflow: transcribe, fix words by hand, then render any style instantly
legendaai transcribe clip.mp4 -o clip.words.json
$EDITOR clip.words.json
legendaai render clip.words.json --video clip.mp4 -o clip.final.mp4 -p pop
```

| Output extension | What you get |
| --- | --- |
| `.mp4` `.mov` `.mkv` `.webm` | Video with captions burned in (H.264/AAC, or VP9/Opus for WebM). Audio is copied when possible. |
| `.ass` | Styled, animated Advanced SubStation subtitles (load in mpv, VLC, Aegisub or an NLE). |
| `.srt` | Plain cues, compatible with everything. |
| `.vtt` | WebVTT with `<00:00:01.200>` karaoke timestamps per word. |
| `.json` | The word-level transcript (the input for `render`). |

Run `legendaai <command> --help` for every option. `caption --json` prints a machine-readable
summary.

### Presets

| Name | Aspect | Highlight | Description |
| --- | --- | --- | --- |
| `shorts` | 9:16 | color | Bold uppercase, one short line, active word in yellow with a pop (the default) |
| `karaoke` | 9:16 | fill | Two lines; words fill with color as they are spoken |
| `pop` | 9:16 | word | One giant word at a time, bouncing in at the center of the screen |
| `minimal` | 9:16 | none | Clean sentence-case captions on a translucent box, no animation |
| `youtube` | 16:9 | color | Landscape, two balanced lines, subtle active-word highlight |

`legendaai presets` prints this list in the terminal.

Presets are small TOML files. Sizes are fractions of the video height, so a style looks the same
at 720p and at 4K. Copy a [built-in preset](src/legendaai/data/presets) as a starting point,
edit it, and pass `-p my.toml`. You can also layer changes with `--style-file` or `-s key=value`.
`legendaai presets --show shorts` prints the fully resolved settings as JSON.

The built-in presets ask for Montserrat, Inter and Roboto, which are not bundled. If a font is
not installed (and not in `--fonts-dir`), libass silently falls back to a system font; a wider
one, such as DejaVu Sans on most Linux systems, can push long lines past the edges of a 9:16
frame. Install the font, or lower `font_size` or `layout.max_chars`.

```toml
[style]
font = "Montserrat"          # any installed font (or use --fonts-dir)
font_size = 0.068            # 6.8% of the video height
primary_color = "#FFFFFF"
highlight_color = "#FFD60A"  # #RRGGBB or #RRGGBBAA
outline = 0.0055
alignment = "bottom"         # bottom | middle | top
margin_v = 0.30
casing = "upper"             # upper | lower | none
highlight = "color"          # color | fill | word | none
pop_scale = 1.12

[layout]
max_chars = 16               # per line
max_lines = 2
max_words = 4                # 0 = unlimited
max_duration = 2.2           # seconds per cue
pause_threshold = 0.5        # a silence this long starts a new cue
```

### Glossary

Write either plain `wrong => right` lines or TOML:

```text
# glossary.txt
pai tom => Python
legenda ai => legendaai
```

```toml
# glossary.toml
[replace]
"pai tom" = "Python"
"fast a p i" = "FastAPI"
```

The right-hand spellings are also passed to Whisper as hotwords. Matching ignores case and accents, works across word boundaries (multi-word phrases are merged
back into single timed words), and keeps surrounding punctuation.

## MCP server

`legendaai mcp` speaks MCP over stdio and exposes four tools:

| Tool | What it does |
| --- | --- |
| `caption` | Transcribe and write or burn captions in one call |
| `transcribe` | Write a word-level JSON transcript |
| `render` | Re-render a transcript with any preset (fast, no model) |
| `list_presets` | Names, descriptions and settings of the built-in presets |

**Claude Code**

```bash
claude mcp add legendaai -- legendaai mcp
```

**Codex** (`~/.codex/config.toml`)

```toml
[mcp_servers.legendaai]
command = "legendaai"
args = ["mcp"]
```

**Cursor / Claude Desktop / others** (`mcp.json`)

```json
{
  "mcpServers": {
    "legendaai": { "command": "legendaai", "args": ["mcp"] }
  }
}
```

Then just ask: *"Add shorts-style captions to ~/Videos/clip.mp4 and give me an .srt too."*

## How it works

```mermaid
flowchart LR
    A[video / audio] -->|faster-whisper<br/>word timestamps| B[Transcript]
    B -->|glossary + censor| C[clean Transcript]
    C -->|segment: pauses,<br/>sentence ends, limits| D[Cues]
    D --> E[ASS writer<br/>karaoke tags]
    D --> F[SRT / VTT writers]
    E -->|ffmpeg + libass| G[captioned video]
```

| Module | Responsibility |
| --- | --- |
| `transcribe.py` | Device and model selection, faster-whisper decoding, CUDA→CPU fallback, progress |
| `postprocess.py` | Glossary replacement (accent-insensitive, multi-word) and profanity masking |
| `segment.py` | Groups words into cues and balances lines; pure functions, no I/O |
| `writers/` | ASS (styles, `\k`/`\kf` karaoke, pop transforms), SRT and VTT renderers |
| `ffmpeg.py` | Probing (rotation, cover art, audio-only), filter escaping, burn command |
| `pipeline.py` | Orchestration shared by the CLI and the MCP server |
| `cli.py` / `mcp_server.py` | Thin front-ends (Typer + Rich / MCP) |

The core is plain immutable data (`Word`, `Transcript`, `Cue`), so everything except the model
call is unit-tested without a GPU. CI runs ruff, mypy (strict) and pytest on Linux, macOS and
Windows with Python 3.10 to 3.13.

## Development

```bash
git clone https://github.com/tiagomaker/legendaai && cd legendaai
python -m venv .venv && . .venv/bin/activate
pip install -e ".[dev,mcp]"

ruff format --check . && ruff check . && mypy && pytest
```

Integration tests run the real model on a media file of your choice:
`LEGENDAAI_TEST_MEDIA=clip.mp4 pytest -m integration`. See [CONTRIBUTING.md](CONTRIBUTING.md).

## Roadmap

- [ ] Speaker-aware colors (diarization)
- [ ] Emoji and keyword emphasis rules (`"money" => 💰`)
- [ ] Auto-reframe 16:9 → 9:16 with face tracking
- [ ] Translation track (`--translate en`)
- [ ] PyPI package and a standalone Windows build
- [ ] Bundled open-licensed fonts

Ideas and PRs are welcome. Open an [issue](https://github.com/tiagomaker/legendaai/issues) first
for anything big.

## License

[MIT](LICENSE) © Tiago Centa. Whisper models are under their own licenses (MIT for OpenAI Whisper).
