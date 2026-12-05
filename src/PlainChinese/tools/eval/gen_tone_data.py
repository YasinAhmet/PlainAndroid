# Makes the training set for the tone classifier: synthesises library entries in many voices, finds each syllable with
# the pinyin recogniser's timestamps, and stores its pitch contour with the tone that was really produced (after sandhi).
#   python gen_tone_data.py <texts per voice> <out.npz> <voice ids...>
import sys, random, os, re
from common import *
import pitch
from accuracy import multi_tts, join_tokens   # noqa (accuracy.main is guarded below)

LIB = r"A:\Projects\PlainChinese\app\src\main\assets\data\library.tsv"
NUM = set("零一二三四五六七八九十百千万两几")


def surface(tokens):
    """tokens: [(word, 'pin1 yin1')] -> per syllable (base 'pin', citation tone, set of acceptable spoken tones)."""
    syl = []
    for w, py in tokens:
        for ch, s in zip(w, py.split()):
            syl.append([ch, s[:-1], int(s[-1])])
        if not py: syl.append([None, None, 0])        # punctuation: a phrase break
    out = []
    for i, (ch, base, t) in enumerate(syl):
        if ch is None: continue
        nxt = syl[i + 1] if i + 1 < len(syl) else [None, None, 0]
        prv = syl[i - 1] if i > 0 else [None, None, 0]
        ok = {t}
        if t == 5: ok = {1, 2, 3, 4, 5}
        elif ch == "不" and nxt[2] == 4: ok = {2}
        elif ch == "一" and t == 1:
            if nxt[0] is None or nxt[0] in NUM or prv[0] in NUM or prv[0] == "第": ok = {1}
            elif nxt[2] == 4 or nxt[0] == "个": ok = {2}
            elif nxt[2] in (1, 2, 3): ok = {4}
            elif nxt[2] == 5: ok = {2, 4}
        elif t == 3 and nxt[2] == 3: ok = {2, 3} if (i + 2 < len(syl) and syl[i + 2][2] == 3) or (prv[2] == 3) else {2}
        out.append((base, t, ok))
    return out


def parse_tokens(seg, py):
    return list(zip(seg.split("|"), py.split("|")))


def syllables_with_times(pr, x):
    s = pr.create_stream()
    s.accept_waveform(16000, x); s.accept_waveform(16000, np.zeros(12800, np.float32)); s.input_finished()
    while pr.is_ready(s): pr.decode_stream(s)
    r = pr.get_result_all(s)
    INI = set("b p m f d t n l g k h j q x zh ch sh r z c s y w".split())
    syl, start = [], None
    for tok, ts in zip(r.tokens, r.timestamps):
        if tok in INI:
            if start is None: start = ts
            ini = tok
            continue
        if start is None: start = ts
        syl.append(start); start = None
    return join_tokens(r.tokens), syl


def features(f0, starts, k, end):
    t0 = max(0.0, starts[k] - 0.06)
    t1 = (starts[k + 1] - 0.02) if k + 1 < len(starts) else min(end, starts[k] + 0.7)
    return pitch.contour(f0, t0, t1)


def align(exp, heard):
    """Edit-distance alignment of two syllable lists -> [(i in exp, j in heard)] for the pairs that are the same."""
    n, m = len(exp), len(heard)
    d = [[0] * (m + 1) for _ in range(n + 1)]
    for i in range(n + 1): d[i][0] = i
    for j in range(m + 1): d[0][j] = j
    for i in range(1, n + 1):
        for j in range(1, m + 1):
            d[i][j] = min(d[i - 1][j] + 1, d[i][j - 1] + 1, d[i - 1][j - 1] + (exp[i - 1] != heard[j - 1]))
    pairs, i, j = [], n, m
    while i > 0 and j > 0:
        if d[i][j] == d[i - 1][j - 1] + (exp[i - 1] != heard[j - 1]):
            if exp[i - 1] == heard[j - 1]: pairs.append((i - 1, j - 1))
            i -= 1; j -= 1
        elif d[i][j] == d[i - 1][j] + 1: i -= 1
        else: j -= 1
    return pairs[::-1]


def main():
    n, out, voices = int(sys.argv[1]), sys.argv[2], [int(v) for v in sys.argv[3:]]
    random.seed(11)
    items = []
    for line in open(LIB, encoding="utf-8"):
        p = line.rstrip("\n").split("\t")
        if p[1] != "hsk" and int(p[0]) <= 4: items.append((p[3], parse_tokens(p[4], p[5])))
        elif p[1] == "hsk" and int(p[0]) <= 3: items.append((p[3], parse_tokens(p[4], p[5])))
    if os.environ.get("SHORT"):      # words said on their own (1-2 syllables), slowly: the quiz's commonest case
        items = [it for it in items if len(it[0]) <= 2 and all("一" <= c <= "鿿" for c in it[0])]
        n = min(n, len(items))
    else:
        items = [it for it in items if len(it[0]) >= 2]
    t, pr = (tts() if voices == [-1] else multi_tts()), pinyin_rec()
    X, Y, V, META = [], [], [], []
    used = skipped = 0
    for v in voices:
        for text, toks in random.sample(items, n):
            a = t.generate(text, sid=max(v, 0), speed=random.choice([0.6, 0.7, 0.85] if os.environ.get("SHORT") else [0.75, 0.85, 1.0]))
            x = resample(np.array(a.samples, dtype=np.float32), a.sample_rate)
            x = np.concatenate([np.zeros(3200, np.float32), x, np.zeros(3200, np.float32)])
            exp = [e for e in surface(toks) if e[0] != "r"]
            heard, starts = syllables_with_times(pr, x)
            pairs = align([e[0] for e in exp], [h[:-1] for h in heard])
            if len(pairs) < max(1, len(exp) - 1):
                skipped += 1; continue
            used += 1
            f0 = pitch.track(x)
            voiced = pitch.semis(f0[f0 > 0])
            if len(voiced) < 8: continue
            med, lo, hi = float(np.median(voiced)), float(np.percentile(voiced, 5)), float(np.percentile(voiced, 95))
            cs = [features(f0, starts, k, len(x) / 16000) for k in range(len(heard))]
            for i, j in pairs:
                base, cit, ok = exp[i]
                c, dur = cs[j]
                if c is None or len(ok) != 1: continue
                tone = next(iter(ok))
                prev = cs[j - 1][0][-1] if j > 0 and cs[j - 1][0] is not None else np.nan
                nxt = cs[j + 1][0][0] if j + 1 < len(cs) and cs[j + 1][0] is not None else np.nan
                X.append(list(c) + [dur, med, lo, hi, prev, nxt, len(exp), i])
                Y.append(tone); V.append(v); META.append(f"{text}:{i}")
        print("voice", v, "samples", len(Y), "used", used, "skipped", skipped, flush=True)
    np.savez(out, X=np.array(X, dtype=np.float32), Y=np.array(Y), V=np.array(V), META=np.array(META))


if __name__ == "__main__":
    main()
