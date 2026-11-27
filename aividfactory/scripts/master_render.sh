#!/usr/bin/env bash
# M4 master render: 3-track audio mix (ambient + TTS + BGM), loudnorm (-16 LUFS), ASS subtitles, VideoToolbox H.264.
# Usage: ./master_render.sh <upscaled_video.mp4> <tts.wav> <bgm.mp3> <subtitles.ass> <final_1080p.mp4>
set -euo pipefail

if [ "$#" -lt 5 ]; then
  echo "Usage: $0 <upscaled_video.mp4> <tts.wav> <bgm.mp3> <subtitles.ass> <final_1080p.mp4>"
  exit 1
fi

VID="$1"
TTS="$2"
BGM="$3"
SUB="$4"
OUT="$5"

SUB_OPT="ass='${SUB}'"
if [ "$(uname -s)" = "Darwin" ] && [ -d /System/Library/Fonts ]; then
  SUB_OPT="ass='${SUB}':fontsdir=/System/Library/Fonts"
fi

ffmpeg -y \
  -i "$VID" -i "$TTS" -stream_loop -1 -i "$BGM" \
  -filter_complex "
    [0:a]volume=0.12[amb];
    [1:a]apad=pad_dur=0.3[vox];
    [2:a]volume=0.08[bgm];
    [amb][vox][bgm]amix=inputs=3:duration=first:dropout_transition=2,loudnorm=I=-15:TP=-1.5:LRA=11[aout];
    [0:v]scale=1920:1080:force_original_aspect_ratio=decrease,pad=1920:1080:(ow-iw)/2:(oh-ih)/2,${SUB_OPT}[vout]
  " \
  -map "[vout]" -map "[aout]" \
  -c:v h264_videotoolbox -b:v 8M -pix_fmt yuv420p \
  -c:a aac -b:a 192k -shortest "$OUT"
