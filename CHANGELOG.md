# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project uses
[Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [0.1.1] - 2026-12-22

### Fixed

- MCP server: tool errors (file not found, unknown preset, unsupported output…) reach the
  client with their message again. With current `mcp` releases they were reported as a bare
  "Error executing tool <name>".
- `legendaai render --video clip.mp4 -o out.ass` (and the MCP `render` tool with `video_path`)
  sizes the `.ass` to the video, as documented. Without a burned output it silently used the
  preset's default canvas.
- A file or folder named like a built-in preset in the working directory (`shorts/`,
  `youtube/`…) no longer hijacks the preset name and crashes every command.
- Paths and error messages containing square brackets (`Title [id].mp4`, ffmpeg logs) are
  printed verbatim instead of being read as rich markup, which dropped the bracketed part or
  crashed. Error messages and reported output paths are no longer hard-wrapped at 80 columns.
- Burning into `.mp4`/`.mov`/`.mkv` works for videos with an odd width or height (x264
  refused them); the frame is padded by one pixel.
- Clear errors instead of tracebacks for a file without an audio stream, an invalid
  `--language` or `--model` (also when the GPU fails and the CPU retry hits it), and `render`
  pointed at a folder or at a file that is not a words JSON.
- `pop` preset (`highlight = "word"`): zero-length words, which Whisper emits in fast speech,
  are shown together with the next word (at the end of a line, with the previous one) instead
  of being dropped.
- `caption` rejects a video output for an audio-only input before transcribing, not after.
- `style.font` with a comma is rejected; it corrupted the `.ass` style line.
- A words JSON whose `duration` is not a number gets a clear "Invalid words JSON" error
  instead of a traceback.
- Glossaries, censor lists, presets, style files and words JSON saved as "UTF-8 with BOM" (an
  option in Notepad, and what `-Encoding utf8` writes in Windows PowerShell) are read
  correctly. The first glossary or censor entry was silently ignored, and the other files were
  rejected as invalid. Glossaries, lists, presets and style files in another encoding get an
  error that says to save them as UTF-8 instead of a traceback.
- `render` and `transcribe` refuse to write over a file they read, as `caption` already did, in
  the command line and in the MCP tools. `render words.json -o words.json --censor` replaced the
  transcript with the masked one, and `transcribe clip.mp4 -o clip.mp4` replaced the video with
  JSON.

## [0.1.0] - 2026-12-01

First public release.

### Added

- `legendaai caption`: transcribe a video or audio file and burn the captions in, or write
  `.ass` / `.srt` / `.vtt` / `.json`, in one pass with any number of `-o` outputs.
- `legendaai transcribe` and `legendaai render`: a two-step workflow around an editable
  word-level `words.json`. Rendering needs no model and finishes in milliseconds.
- `legendaai presets`: five built-in presets (`shorts`, `karaoke`, `pop`, `minimal`,
  `youtube`), TOML preset files, `--style-file` and `-s key=value` overrides.
- Word-level highlight modes: color change, karaoke fill (`\kf`), one-word-at-a-time and none,
  plus an optional "pop" scale animation on the active word.
- Smart segmentation: cues break at pauses and sentence ends and respect character, word,
  line and duration limits, with balanced, bottom-heavy line breaks.
- Glossary replacement that ignores case and accents and handles multi-word phrases. The
  glossary terms are also passed to Whisper as hotwords.
- Profanity masking (`--censor`) with built-in English and Portuguese word lists.
- Automatic device selection: CUDA with `large-v3-turbo`/float16, or CPU with `small`/int8.
  If CUDA fails at runtime, the run falls back to CPU.
- ffmpeg integration: respects rotation metadata, ignores cover-art streams, copies AAC audio
  untouched, and burns from a private working directory so the filter graph only sees plain
  relative names (any path works, on Windows too, with ffmpeg 6–8).
  Audio-only inputs produce subtitle files.
  ffmpeg builds without libass are detected up front with an actionable error.
- `legendaai mcp`: an MCP server over stdio with the `caption`, `transcribe`, `render` and
  `list_presets` tools.
- `--json` machine-readable summaries, and a progress bar for transcription.

[Unreleased]: https://github.com/tiagomaker/legendaai/compare/v0.1.1...HEAD
[0.1.1]: https://github.com/tiagomaker/legendaai/compare/v0.1.0...v0.1.1
[0.1.0]: https://github.com/tiagomaker/legendaai/releases/tag/v0.1.0
