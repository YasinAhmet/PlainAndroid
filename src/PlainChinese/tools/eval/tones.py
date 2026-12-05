# Does each recogniser report what was really said, or what it expects? Synthesises phrases, some with deliberately
# wrong tones/sounds (written with other characters), and prints what every model hears.
import sys
from pypinyin import lazy_pinyin, Style
from common import *

CASES = [
    # (what the learner means, what is actually spoken)
    ("我想喝水", "我想喝水"),
    ("我想喝水", "窝香喝税"),       # tones 1 1 1 4 instead of 3 3 1 3
    ("我想喝水", "我想喝谁"),       # shui3 -> shei2 / shui2
    ("妈", "妈"), ("妈", "麻"), ("妈", "马"), ("妈", "骂"),
    ("买", "买"), ("买", "卖"),
    ("我要买东西", "我要卖东西"),
    ("请问", "请吻"),
    ("睡觉", "水饺"),
    ("我喜欢喝汤", "我喜欢喝糖"),
    ("你好吗", "你好吗"),
    ("你好吗", "泥号妈"),
    ("谢谢你", "谢谢你"),
    ("多少钱", "多少钱"),
    ("多少钱", "夺烧前"),
    ("四十四", "四十四"),
    ("四十四", "十四十"),
    ("我是老师", "我是老师"),
    ("我是老师", "我四老丝"),       # sh -> s (a typical learner slip)
    ("今天很热", "今天很乐"),       # re4 -> le4
    ("我去学校", "我去学校"),
    ("我去学校", "我七学校"),       # qu4 -> qi1
]


def py(s):
    return " ".join(lazy_pinyin(s, style=Style.TONE3, neutral_tone_with_five=True))


def main():
    t = tts()
    recs = [("sense", sense(), run_offline), ("ctc-small", ctc_small(), run_offline)]
    pr = pinyin_rec()
    for meant, spoken in CASES:
        a = t.generate(spoken, sid=0, speed=0.9)
        x = resample(np.array(a.samples, dtype=np.float32), a.sample_rate)
        print(f"\nmeant {meant} ({py(meant)})   SPOKEN {spoken} ({py(spoken)})")
        for name, r, fn in recs:
            out = fn(r, x)
            print(f"   {name:10s} {out}   ({py(out)})")
        print(f"   {'pinyin':10s} {' '.join(run_online(pr, x))}")


main()
