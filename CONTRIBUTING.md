# Contributing to legendaai

Thanks for taking the time to help. Bug reports, presets, docs fixes and code are all welcome.
Issues and PRs can be written in English or Portuguese.

## Ground rules

- For anything bigger than a small fix, **open an issue first** so we can agree on the approach.
- Keep pull requests focused. One change per PR is easier to review and to revert.
- Be kind. Assume good intent.

## Setup

```bash
git clone https://github.com/tiagomaker/legendaai && cd legendaai
python -m venv .venv && . .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -e ".[dev,mcp]"
```

You also need `ffmpeg`/`ffprobe` on your `PATH` for the burn-in test. Without them it is skipped.

## Checks

These are the same checks CI runs on Linux, macOS and Windows with Python 3.10 to 3.13:

```bash
ruff format --check .
ruff check .
mypy
pytest -m "not integration"
```

`ruff format .` and `ruff check --fix .` fix most style issues automatically.

The integration test downloads a Whisper model and transcribes a real file, so it is opt-in:

```bash
LEGENDAAI_TEST_MEDIA=path/to/clip.mp4 pytest -m integration
```

## Code guidelines

- **Pure core, thin edges.** `segment.py`, `postprocess.py` and `writers/` are pure functions
  over immutable dataclasses (`Word`, `Transcript`, `Cue`). Keep I/O in `pipeline.py`,
  `ffmpeg.py`, `transcribe.py` and the front-ends (`cli.py`, `mcp_server.py`).
- **Typed.** mypy runs in strict mode. Avoid `Any` unless a third-party API forces it.
- **Tested.** New behavior needs a unit test that runs without a GPU or network access.
  Prefer small hand-built transcripts (see `tests/conftest.py`) over media fixtures.
- **User-facing errors** derive from `LegendaError` (`errors.py`) and say what to do next.
  The CLI turns them into a one-line message and a non-zero exit code.
- **Sizes in presets** are fractions of the video height, so presets stay
  resolution-independent.

## Adding a preset

1. Add `src/legendaai/data/presets/<name>.toml` with a `description` and a `[style]` and/or
   `[layout]` table. Look at the existing presets to see what's available.
2. Render it on a real clip with `legendaai render words.json --video clip.mp4 -p <name>`
   and attach a screenshot to your PR.
3. Add the preset to the tables in `README.md` and `README.pt-BR.md`.

## Commits and releases

- Write commit messages in the imperative mood (`Add karaoke outline option`). Explain the
  *why* in the body when it isn't obvious.
- Add a line under `## [Unreleased]` in [CHANGELOG.md](CHANGELOG.md) for user-visible changes.
- Maintainers release by bumping `__version__` in `src/legendaai/__init__.py`, moving the
  changelog entries under a new version heading, and pushing a `vX.Y.Z` tag. The release
  workflow builds the sdist and wheel and attaches them to a GitHub Release.

## Reporting security issues

Please don't open a public issue. Use
[GitHub private vulnerability reporting](https://github.com/tiagomaker/legendaai/security/advisories/new)
instead.
