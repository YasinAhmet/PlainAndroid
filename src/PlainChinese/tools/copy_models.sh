#!/bin/sh
# Copies the speech models from ../dl/models into the app's assets (run once after downloading; see README).
set -e
cd "$(dirname "$0")/.."
S=dl/models; D=app/src/main/assets/models
mkdir -p $D/asr $D/py $D/tts
A=$S/sherpa-onnx-zipformer-ctc-small-zh-int8-2025-07-16
cp $A/model.int8.onnx $A/tokens.txt $D/asr/
K=$S/sherpa-onnx-kws-zipformer-wenetspeech-3.3M-2024-01-01
cp $K/encoder-epoch-12-avg-2-chunk-16-left-64.onnx $D/py/encoder.onnx
cp $K/decoder-epoch-12-avg-2-chunk-16-left-64.onnx $D/py/decoder.onnx
cp $K/joiner-epoch-12-avg-2-chunk-16-left-64.onnx $D/py/joiner.onnx
cp $K/tokens.txt $D/py/
T=$S/matcha-icefall-zh-baker
cp $T/model-steps-3.onnx $T/lexicon.txt $T/tokens.txt $T/phone.fst $T/date.fst $T/number.fst $D/tts/
cp $S/vocos-22khz-univ.onnx $D/tts/
du -sh $D
