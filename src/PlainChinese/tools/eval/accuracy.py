# Syllable accuracy of each recogniser on short beginner-style utterances, many synthetic voices (AISHELL-3 VITS).
import sys, random, os
from pypinyin import lazy_pinyin, Style
from common import *

random.seed(7)
N_WORDS, N_SPK = (int(sys.argv[1]), int(sys.argv[2])) if __name__ == "__main__" else (0, 0)


def multi_tts():
    d = os.path.join(M, "kokoro-int8-multi-lang-v1_1")
    cfg = sherpa_onnx.OfflineTtsConfig(model=sherpa_onnx.OfflineTtsModelConfig(
        kokoro=sherpa_onnx.OfflineTtsKokoroModelConfig(
            model=os.path.join(d, "model.int8.onnx"), voices=os.path.join(d, "voices.bin"), tokens=os.path.join(d, "tokens.txt"),
            data_dir=os.path.join(d, "espeak-ng-data"), dict_dir=os.path.join(d, "dict"),
            lexicon=os.path.join(d, "lexicon-us-en.txt") + "," + os.path.join(d, "lexicon-zh.txt")), num_threads=6))
    return sherpa_onnx.OfflineTts(cfg)


def py(s, tone=True):
    return lazy_pinyin(s, style=Style.TONE3 if tone else Style.NORMAL, neutral_tone_with_five=True)


def join_tokens(toks):
    """initial + toned final tokens -> syllables written like pypinyin TONE3 (best effort, for comparing)."""
    import unicodedata
    marks = {"\u0304": "1", "\u0301": "2", "\u030c": "3", "\u0300": "4"}
    out, ini = [], ""
    INI = set("b p m f d t n l g k h j q x zh ch sh r z c s y w".split())
    for t in toks:
        if t in INI:
            ini = t
            continue
        tone, base = "5", ""
        for ch in unicodedata.normalize("NFD", t):
            if ch in marks: tone = marks[ch]
            else: base += ch
        base = unicodedata.normalize("NFC", base).replace("ü", "v")
        out.append(ini + base + tone)
        ini = ""
    return out


def norm(sy):
    return sy.replace("ü", "v")


def edit(a, b):
    dp = list(range(len(b) + 1))
    for i in range(1, len(a) + 1):
        prev, dp[0] = dp[0], i
        for j in range(1, len(b) + 1):
            cur = dp[j]
            dp[j] = min(dp[j] + 1, dp[j - 1] + 1, prev + (a[i - 1] != b[j - 1]))
            prev = cur
    return dp[-1]


def main():
    items = []
    for n in (1, 2):
        for line in open(rf"A:\Projects\PlainChinese\tools\library\hsk{n}.txt", encoding="utf-8"):
            items.append(line.split("\t")[0])
    random.shuffle(items)
    items = items[:N_WORDS] + ["你好吗", "我想喝水", "多少钱", "我是学生", "今天星期几", "请再说一遍", "洗手间在哪儿", "我不会说中文",
                               "这个太贵了", "你叫什么名字", "我们明天去北京", "现在几点了"]
    t = multi_tts()
    recs = {"sense": (sense(), run_offline), "ctc-small": (ctc_small(), run_offline)}
    pr = pinyin_rec()
    tot = {k: [0, 0, 0] for k in list(recs) + ["pinyin"]}   # syllables, errors toned, errors toneless
    exact = {k: 0 for k in tot}
    count = 0
    spks = [8, 25, 45, 62, 78, 95, 15, 88][:N_SPK]
    for w in items:
        for sid in spks:
            a = t.generate(w, sid=sid, speed=0.85)
            x = resample(np.array(a.samples, dtype=np.float32), a.sample_rate)
            x = np.concatenate([np.zeros(4800, np.float32), x, np.zeros(4800, np.float32)])
            ref, ref0 = [norm(s) for s in py(w)], [norm(s) for s in py(w, False)]
            count += 1
            outs = {}
            for k, (r, fn) in recs.items():
                h = "".join(c for c in fn(r, x) if "\u4e00" <= c <= "\u9fff")
                outs[k] = ([norm(s) for s in py(h)], [norm(s) for s in py(h, False)])
            ph = join_tokens(run_online(pr, x))
            outs["pinyin"] = (ph, [s[:-1] for s in ph])
            if os.environ.get("SHOW"): print(w, sid, {k: " ".join(v[0]) for k, v in outs.items()})
            for k, (h, h0) in outs.items():
                tot[k][0] += len(ref); tot[k][1] += edit(ref, h); tot[k][2] += edit(ref0, h0)
                exact[k] += (h0 == ref0)
    for k, (n, e, e0) in tot.items():
        print(f"{k:10s} utterances {count}  exact(toneless) {exact[k] / count:.1%}  syllable errors toned {e / n:.1%}  toneless {e0 / n:.1%}")


if __name__ == "__main__":
    main()
