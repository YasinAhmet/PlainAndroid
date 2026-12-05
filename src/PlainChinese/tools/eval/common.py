# Shared helpers for the model evaluation scripts (PC side only; nothing here ships in the app).
import os, sys
import numpy as np
import sherpa_onnx

M = r"A:\Projects\PlainChinese\dl\models"


def tts():
    d = os.path.join(M, "matcha-icefall-zh-baker")
    cfg = sherpa_onnx.OfflineTtsConfig(
        model=sherpa_onnx.OfflineTtsModelConfig(
            matcha=sherpa_onnx.OfflineTtsMatchaModelConfig(
                acoustic_model=os.path.join(d, "model-steps-3.onnx"),
                vocoder=os.path.join(M, "vocos-22khz-univ.onnx"),
                lexicon=os.path.join(d, "lexicon.txt"),
                tokens=os.path.join(d, "tokens.txt"),
                dict_dir=os.path.join(d, "dict"),
            ),
            num_threads=4,
        ),
        rule_fsts=",".join(os.path.join(d, f) for f in ("phone.fst", "date.fst", "number.fst")),
    )
    return sherpa_onnx.OfflineTts(cfg)


def resample(x, sr, to=16000):
    if sr == to:
        return x
    n = int(len(x) * to / sr)
    return np.interp(np.linspace(0, len(x) - 1, n), np.arange(len(x)), x).astype(np.float32)


def sense():
    d = os.path.join(M, "sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2025-09-09")
    return sherpa_onnx.OfflineRecognizer.from_sense_voice(
        model=os.path.join(d, "model.int8.onnx"), tokens=os.path.join(d, "tokens.txt"),
        language="zh", use_itn=False, num_threads=4)


def ctc_small():
    d = os.path.join(M, "sherpa-onnx-zipformer-ctc-small-zh-int8-2025-07-16")
    return sherpa_onnx.OfflineRecognizer.from_zipformer_ctc(
        model=os.path.join(d, "model.int8.onnx"), tokens=os.path.join(d, "tokens.txt"), num_threads=4)


def pinyin_rec(int8=False, method="greedy_search"):
    """The WenetSpeech keyword-spotting transducer, run as a free recogniser: its tokens are initials + toned finals."""
    d = os.path.join(M, "sherpa-onnx-kws-zipformer-wenetspeech-3.3M-2024-01-01")
    s = ".int8" if int8 else ""
    return sherpa_onnx.OnlineRecognizer.from_transducer(
        tokens=os.path.join(d, "tokens.txt"),
        encoder=os.path.join(d, f"encoder-epoch-12-avg-2-chunk-16-left-64{s}.onnx"),
        decoder=os.path.join(d, f"decoder-epoch-12-avg-2-chunk-16-left-64{s}.onnx"),
        joiner=os.path.join(d, f"joiner-epoch-12-avg-2-chunk-16-left-64{s}.onnx"),
        num_threads=2, decoding_method=method)


def run_offline(rec, x, sr=16000):
    s = rec.create_stream()
    s.accept_waveform(sr, x)
    rec.decode_stream(s)
    return s.result.text


def run_online(rec, x, sr=16000):
    s = rec.create_stream()
    s.accept_waveform(sr, x)
    s.accept_waveform(sr, np.zeros(int(sr * 0.8), dtype=np.float32))
    s.input_finished()
    while rec.is_ready(s):
        rec.decode_stream(s)
    r = rec.get_result_all(s) if hasattr(rec, "get_result_all") else None
    return (r.tokens if r is not None else rec.get_result(s))
