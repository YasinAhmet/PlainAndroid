# One-syllable words, correctly spoken (the app's voice): how often would each rule call the sound wrong?
import random
from accuracy import *
random.seed(5)
items = []
for n in (1, 2, 3):
    for line in open(rf"A:\Projects\PlainChinese\tools\library\hsk{n}.txt", encoding="utf-8"):
        w = line.split("\t")[0]
        if len(w) == 1 and "\u4e00" <= w <= "\u9fff": items.append(w)
random.shuffle(items); items = items[:150]
t, cs, pr = tts(), ctc_small(), pinyin_rec()
n = old = new = 0
for w in items:
    for sp in (0.8, 1.0):
        a = t.generate(w, sid=0, speed=sp)
        x = resample(np.array(a.samples, dtype=np.float32), a.sample_rate)
        x = np.concatenate([np.zeros(4800, np.float32), x, np.zeros(4800, np.float32)])
        ref = norm(py(w, False)[0])
        h = "".join(c for c in run_offline(cs, x) if "\u4e00" <= c <= "\u9fff")
        hw = [norm(s) for s in py(h, False)]
        hs = [s[:-1] for s in join_tokens(run_online(pr, x))]
        n += 1
        if ref not in hs and ref not in hw:
            old += 1
            if len(hs) == 1 and hs == hw: new += 1
print(f"one-syllable words {n}: called wrong by current rule {old/n:.0%}, by 'both models agree on another syllable' {new/n:.0%}")
