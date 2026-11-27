#!/usr/bin/env bash
# M1 setup script: build h3-metal, download MiniMax-H3 weights, and deduplicate shared components via symlinks.
set -euo pipefail

FACTORY_ROOT="${FACTORY_ROOT:-$HOME/ai-video-factory}"
INCLUDE_FL2VA_SYMLINKS="${INCLUDE_FL2VA_SYMLINKS:-1}"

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

echo "==> Downloading MiniMax-H3 Ref2VA (includes shared encoders & VAEs)..."
hf download MiniMaxAI/MiniMax-H3 \
  --local-dir ./MiniMax-H3 \
  --include "Ref2VA/*"

echo "==> Downloading FastH3 4-step distilled transformer..."
hf download FastVideo/FastVideo-FastH3-4-step-Preview-v1-VSA-DataFree \
  --local-dir ./MiniMax-H3/FastH3-4step \
  --include "transformer/*"

if [ "$INCLUDE_FL2VA_SYMLINKS" = "1" ]; then
  echo "==> Creating FL2VA symlinks to deduplicate shared components (~62GB saved)..."
  mkdir -p ./MiniMax-H3/FL2VA
  for item in text_encoder tokenizer processor vae audio_vae scheduler model_index.json; do
    if [ -e "./MiniMax-H3/Ref2VA/$item" ] && [ ! -e "./MiniMax-H3/FL2VA/$item" ]; then
      ln -s "../Ref2VA/$item" "./MiniMax-H3/FL2VA/$item"
    fi
  done
fi

echo "==> Running ./h3 --info verification..."
./h3 --info -d ./MiniMax-H3
echo "==> M1 setup complete."
