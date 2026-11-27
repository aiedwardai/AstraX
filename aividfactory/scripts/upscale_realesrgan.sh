#!/usr/bin/env bash
# M4 local GPU/Metal frame upscaler using realesrgan-ncnn-vulkan + VideoToolbox H.264.
# Usage: ./upscale_realesrgan.sh <input_480p.mp4> <output_1080p.mp4> [model_name] [scale]
set -euo pipefail

if [ "$#" -lt 2 ]; then
  echo "Usage: $0 <input_480p.mp4> <output_1080p.mp4> [model_name] [scale]"
  exit 1
fi

IN_VID="$1"
OUT_VID="$2"
MODEL="${3:-realesr-animevideov3}"
SCALE="${4:-2}"
BIN="${REALESRGAN_BIN:-realesrgan-ncnn-vulkan}"
BIN_PATH="$(command -v "$BIN")"
while [ -L "$BIN_PATH" ]; do
  TARGET="$(readlink "$BIN_PATH")"
  case "$TARGET" in
    /*) BIN_PATH="$TARGET" ;;
    *) BIN_PATH="$(cd "$(dirname "$BIN_PATH")" && pwd)/$TARGET" ;;
  esac
done
MODELS_DIR="${REALESRGAN_MODELS:-$(cd "$(dirname "$BIN_PATH")" && pwd)/models}"
FPS="${FPS:-24}"

TMP_DIR="$(mktemp -d)"
trap 'rm -rf "$TMP_DIR"' EXIT
mkdir -p "$TMP_DIR/in" "$TMP_DIR/out"

ffmpeg -y -i "$IN_VID" "$TMP_DIR/in/f_%05d.png" 2>/dev/null
"$BIN" -i "$TMP_DIR/in" -o "$TMP_DIR/out" -n "$MODEL" -s "$SCALE" -m "$MODELS_DIR" -f png

HAS_AUDIO="$(ffprobe -v error -select_streams a -show_entries stream=index -of csv=p=0 "$IN_VID" || true)"
if [ -n "$HAS_AUDIO" ]; then
  ffmpeg -y -framerate "$FPS" -i "$TMP_DIR/out/f_%05d.png" -i "$IN_VID" \
    -map 0:v -map 1:a -vf "scale=1920:1080:force_original_aspect_ratio=decrease,pad=1920:1080:(ow-iw)/2:(oh-ih)/2" \
    -c:v h264_videotoolbox -b:v 8M -pix_fmt yuv420p -c:a copy "$OUT_VID"
else
  ffmpeg -y -framerate "$FPS" -i "$TMP_DIR/out/f_%05d.png" \
    -vf "scale=1920:1080:force_original_aspect_ratio=decrease,pad=1920:1080:(ow-iw)/2:(oh-ih)/2" \
    -c:v h264_videotoolbox -b:v 8M -pix_fmt yuv420p "$OUT_VID"
fi
