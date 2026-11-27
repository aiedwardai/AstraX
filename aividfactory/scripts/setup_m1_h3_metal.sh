#!/usr/bin/env bash
# M1 setup script: build h3-metal, download MiniMax-H3 weights (FL2VA base + Ref2VA transformer + FastH3-4step),
# and deduplicate shared components via symlinks.
set -euo pipefail

FACTORY_ROOT="${FACTORY_ROOT:-$HOME/ai-video-factory}"
INCLUDE_REF2VA="${INCLUDE_REF2VA:-1}"
INCLUDE_FASTH3="${INCLUDE_FASTH3:-1}"

echo "==> Creating factory workspace at: $FACTORY_ROOT"
mkdir -p "$FACTORY_ROOT"
cd "$FACTORY_ROOT"

if [ ! -d "h3-metal" ]; then
  echo "==> Cloning zuiho-kai/h3-metal..."
  git clone https://github.com/zuiho-kai/h3-metal.git
fi

cd h3-metal
echo "==> Building h3-metal..."
make -j8

echo "==> Downloading MiniMax-H3 FL2VA (mandatory base: shared encoders/VAEs + FL2VA transformer, ~134 GiB)..."
hf download MiniMaxAI/MiniMax-H3 \
  --local-dir ./MiniMax-H3 \
  --include "FL2VA/*"

if [ "$INCLUDE_REF2VA" = "1" ]; then
  echo "==> Downloading Ref2VA transformer (~62 GiB) and symlinking shared components from FL2VA (~72 GiB saved)..."
  hf download MiniMaxAI/MiniMax-H3 \
    --local-dir ./MiniMax-H3 \
    --include "Ref2VA/transformer/*"

  mkdir -p ./MiniMax-H3/Ref2VA
  for item in text_encoder tokenizer processor video_vae audio_vae model_index.json; do
    if [ -e "./MiniMax-H3/FL2VA/$item" ] && [ ! -e "./MiniMax-H3/Ref2VA/$item" ]; then
      ln -s "../FL2VA/$item" "./MiniMax-H3/Ref2VA/$item"
    fi
  done
fi

if [ "$INCLUDE_FASTH3" = "1" ]; then
  echo "==> Downloading FastH3 4-step distilled transformer (~65 GiB)..."
  hf download FastVideo/FastVideo-FastH3-4-step-Preview-v1-VSA-DataFree \
    --local-dir ./MiniMax-H3/FastH3-4step \
    --include "transformer/*"
fi

echo "==> Running ./h3 --info verification..."
./h3 --info -d ./MiniMax-H3
echo "==> M1 setup complete."
