# How often a correctly spoken single word / short phrase would be judged right, per syllable, against a known target.
# Voice: the app's own (Baker). "either" = the sound model or the word model agrees (what the app shows as not-wrong).
import sys, random
from accuracy import *
random.seed(3)
items = []
for n in (1, 2):
    for line in open(rf"A:\Projects\PlainChinese\tools\library\hsk{n}.txt", encoding="utf-8"):
        items.append(line.split("\t")[0])
random.shuffle(items)
words = [w for w in items if all("\u4e00" <= c <= "\u9fff" for c in w)][:int(sys.argv[1])]
phrases = ["你好吗", "我想喝水", "多少钱", "我是学生", "今天星期几", "请再说一遍", "洗手间在哪儿", "我不会说中文", "这个太贵了", "你叫什么名字", "我们明天去北京", "现在几点了"]
t, cs, pr = tts(), ctc_small(), pinyin_rec()
def run(group, name):
    n = snd = wrd = either = 0
    by = {}
    for w in group:
        for sp in (0.8, 1.0):
            a = t.generate(w, sid=0, speed=sp)
            x = resample(np.array(a.samples, dtype=np.float32), a.sample_rate)
            x = np.concatenate([np.zeros(4800, np.float32), x, np.zeros(4800, np.float32)])
            ref = [norm(s) for s in py(w, False)]
            h = "".join(c for c in run_offline(cs, x) if "\u4e00" <= c <= "\u9fff")
            hw = [norm(s) for s in py(h, False)]
            hs = [s[:-1] for s in join_tokens(run_online(pr, x))]
            def hit(hyp):   # per reference syllable: is it in the hypothesis at the aligned place (simple: same index after equal length, else membership)
                return [(hyp[i] == r) if len(hyp) == len(ref) else (r in hyp) for i, r in enumerate(ref)]
            a1, a2 = hit(hs), hit(hw)
            L = len(ref)
            d = by.setdefault(min(L, 3), [0, 0, 0, 0])
            for i in range(L):
                n += 1; snd += a1[i]; wrd += a2[i]; either += (a1[i] or a2[i])
                d[0] += 1; d[1] += a1[i]; d[2] += a2[i]; d[3] += (a1[i] or a2[i])
    print(f"{name}: syllables {n}  sound model right {snd/n:.0%}  word model right {wrd/n:.0%}  either {either/n:.0%}")
    for L, d in sorted(by.items()):
        print(f"   {L}{'+' if L == 3 else ''} syllables: n {d[0]}  sound {d[1]/d[0]:.0%}  word {d[2]/d[0]:.0%}  either {d[3]/d[0]:.0%}")
run(words, "single words")
run(phrases, "phrases")
