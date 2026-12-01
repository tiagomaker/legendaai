#!/usr/bin/env bash
# Rebuilds the README demo assets from scratch:
#   docs/demo.gif          - animated preview of the captioned clip
#   docs/before-after.png  - same frame without / with captions
#
# The clip is 100% synthetic (edge-tts voice over an ffmpeg gradient), so the
# assets can be regenerated and redistributed freely.
#
# Requirements: ffmpeg 6.1+, edge-tts (pip install edge-tts), legendaai.
# Usage: scripts/make-demo.sh [workdir]
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
WORK="${1:-$ROOT/build/demo}"
DOCS="$ROOT/docs"
PRESET="${LEGENDAAI_DEMO_PRESET:-shorts}"
mkdir -p "$WORK" "$DOCS"

TEXT="Fala, pessoal! Esse é o legendaai. Ele transcreve o seu vídeo e cria legendas animadas, palavra por palavra, prontas pro Shorts. Bora testar?"

echo "==> voice-over (edge-tts, pt-BR-AntonioNeural)"
edge-tts --voice pt-BR-AntonioNeural --rate=+6% --text "$TEXT" --write-media "$WORK/voz.mp3"
DUR="$(ffprobe -v error -show_entries format=duration -of csv=p=0 "$WORK/voz.mp3")"
DUR="$(python3 -c "print(round(float('$DUR') + 0.6, 2))")"

echo "==> background video (${DUR}s, 1080x1920)"
ffmpeg -y -hide_banner -loglevel error \
  -f lavfi -i "gradients=s=1080x1920:c0=0x14104a:c1=0x7b1fa2:c2=0xd81b60:n=3:speed=0.015:d=${DUR}:r=30" \
  -i "$WORK/voz.mp3" \
  -filter_complex "[0:v]vignette=PI/5[v];[1:a]apad=pad_dur=0.6[a]" \
  -map "[v]" -map "[a]" -t "$DUR" \
  -c:v libx264 -preset medium -crf 20 -pix_fmt yuv420p -c:a aac -b:a 160k \
  "$WORK/entrada.mp4"

echo "==> legendaai caption (preset: $PRESET)"
legendaai caption "$WORK/entrada.mp4" \
  -o "$WORK/legendado.mp4" -o "$WORK/legendado.srt" -o "$WORK/legendado.json" \
  -p "$PRESET" -l pt -g "$ROOT/scripts/demo-glossary.txt"

echo "==> docs/demo.gif"
ffmpeg -y -hide_banner -loglevel error -i "$WORK/legendado.mp4" \
  -filter_complex "fps=10,scale=320:-2:flags=lanczos,split[a][b];[a]palettegen=max_colors=64:stats_mode=full[p];[b][p]paletteuse=dither=bayer:bayer_scale=5:diff_mode=rectangle" \
  "$DOCS/demo.gif"

echo "==> docs/before-after.png"
AT="${LEGENDAAI_DEMO_FRAME:-3.2}"
ffmpeg -y -hide_banner -loglevel error \
  -ss "$AT" -i "$WORK/entrada.mp4" -ss "$AT" -i "$WORK/legendado.mp4" \
  -filter_complex "[0:v]scale=540:-2[l];[1:v]scale=540:-2[r];[l][r]hstack=inputs=2,drawbox=x=538:y=0:w=4:h=ih:color=white@0.9:t=fill" \
  -frames:v 1 "$DOCS/before-after.png"

ls -lh "$DOCS/demo.gif" "$DOCS/before-after.png"
