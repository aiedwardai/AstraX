#!/usr/bin/env bash
# M1 verification script: disk check, FastH3 4-step throughput & RSS, Ref2VA smoke test, ffprobe & blackdetect.
set -euo pipefail

H3_DIR="${H3_DIR:-.}"
MODEL_DIR="${MODEL_DIR:-$H3_DIR/MiniMax-H3}"
OUT_DIR="${OUT_DIR:-$H3_DIR/m1_verify_out}"
H3_BIN="${H3_BIN:-$H3_DIR/h3}"

mkdir -p "$OUT_DIR"

echo "=========================================="
echo "  M1 验收开始：h3-metal 算力与稳定性检测"
echo "=========================================="

echo -e "\n[1/4] 检查模型目录磁盘占用..."
du -sh "$MODEL_DIR"
"$H3_BIN" --info -d "$MODEL_DIR" > "$OUT_DIR/model_info.log" 2>&1 || {
  echo "❌ FAIL: $H3_BIN --info 失败，请检查模型目录结构或查看 $OUT_DIR/model_info.log"
  exit 1
}
echo "✅ 模型目录识别正常"

ffmpeg -y -f lavfi -i testsrc2=size=512x512:duration=1 -frames:v 1 \
  "$OUT_DIR/ref_test.png" -loglevel error

echo -e "\n[2/4] 运行 FastH3 4 步测试 (768x448, 49 frames)..."
T_START=$(date +%s)
/usr/bin/time -l env H3_VAE_BF16=1 "$H3_BIN" \
  -d "$MODEL_DIR" \
  --fasth3 \
  --use-int8-row-fc2 \
  --width 768 --height 448 --frames 49 --seed 0 \
  -p "A cute 3D clay style little yellow duck walking happily in a sunny green forest, vibrant colors, soft daylight, gentle footsteps and birds chirping." \
  -o "$OUT_DIR/test_fasth3.mp4" \
  2> "$OUT_DIR/fasth3_time.log"
T_END=$(date +%s)
ELAPSED=$((T_END - T_START))

PEAK_BYTES=$(grep "maximum resident set size" "$OUT_DIR/fasth3_time.log" | awk '{print $1}')
PEAK_GB=$(awk "BEGIN {printf \"%.2f\", ${PEAK_BYTES:-0}/1073741824}")
echo "⏱  FastH3 冷启动总耗时: ${ELAPSED}s | 峰值内存 (RSS): ${PEAK_GB} GB"

check_video() {
  local f="$1"
  if [ ! -s "$f" ]; then
    echo "❌ FAIL: 输出文件不存在或为空 ($f)"
    return 1
  fi
  echo "📹 媒体信息 ($f):"
  ffprobe -v error -show_entries stream=codec_type,codec_name,width,height,duration \
    -of default=noprint_wrappers=1 "$f"

  BLACK_HIT=$(ffmpeg -i "$f" -vf "blackdetect=d=1.5:pix_th=0.10" -an -f null - 2>&1 \
    | grep -c "black_start" || true)
  if [ "$BLACK_HIT" -gt 0 ]; then
    echo "❌ FAIL: 检测到黑屏片段 ($f)"
    return 1
  fi
  echo "✅ 画面完整性与防黑屏校验通过"
}

echo -e "\n[3/4] 校验 FastH3 输出视频..."
check_video "$OUT_DIR/test_fasth3.mp4"

echo -e "\n[4/4] 运行 Ref2VA 参考图通道冒烟测试..."
/usr/bin/time -l env H3_VAE_BF16=1 "$H3_BIN" \
  -d "$MODEL_DIR" \
  --ref-image "$OUT_DIR/ref_test.png" \
  --width 768 --height 448 --frames 49 --seed 42 \
  -p "The pattern from the reference image appears on a spinning wooden toy cube on a bright studio desk." \
  -o "$OUT_DIR/test_ref2va.mp4" \
  2> "$OUT_DIR/ref2va_time.log"

REF_PEAK_BYTES=$(grep "maximum resident set size" "$OUT_DIR/ref2va_time.log" | awk '{print $1}')
REF_PEAK_GB=$(awk "BEGIN {printf \"%.2f\", ${REF_PEAK_BYTES:-0}/1073741824}")
echo "📊 Ref2VA 峰值内存 (RSS): ${REF_PEAK_GB} GB"
check_video "$OUT_DIR/test_ref2va.mp4"

echo -e "\n=========================================="
echo "  ✅ M1 基础验收全部通过！"
echo "  请打开 $OUT_DIR/test_fasth3.mp4 肉眼确认画质与声音"
echo "=========================================="
