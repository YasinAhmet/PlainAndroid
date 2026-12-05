# Builds the app's offline data (app/src/main/assets/data) from the downloaded open sources in ../dl/data:
#   dict.tsv     CC-CEDICT (CC BY-SA 4.0) + word frequencies (jieba dictionary, MIT)
#   chars.tsv    Make Me a Hanzi (LGPL / Arphic PL): meaning, parts, origin, stroke medians
#   library.tsv  the levelled library: tools/library/L1..L6.tsv (written for this app) + the HSK 1-6 word lists
# Run:  .venv\Scripts\python -I -X utf8 build_data.py        (-I: the inputs are downloaded files)
import json, math, os, re, sys, unicodedata, collections

HERE = os.path.dirname(os.path.abspath(__file__))
DL = os.path.join(HERE, "..", "dl", "data")
OUT = os.path.join(HERE, "..", "app", "src", "main", "assets", "data")
JIEBA = os.path.join(HERE, "..", "dl", "models", "matcha-icefall-zh-baker", "dict", "jieba.dict.utf8")
sys.path.insert(0, os.path.join(HERE, ".venv", "Lib", "site-packages"))
from pypinyin import lazy_pinyin, Style   # noqa: E402

MARKS = {"̄": "1", "́": "2", "̌": "3", "̀": "4"}


def is_han(c):
    return "一" <= c <= "鿿" or "㐀" <= c <= "䶿"


def marked_to_num(s):
    """'hǎo' -> 'hao3' (ü -> v)."""
    tone, base = "5", ""
    for ch in unicodedata.normalize("NFD", s.lower()):
        if ch in MARKS: tone = MARKS[ch]
        else: base += ch
    return unicodedata.normalize("NFC", base).replace("ü", "v") + tone


def clean_def(d):
    d = re.sub(r"[^\s/|\[\]]+\|([^\s/|\[\]]+)", r"\1", d)          # trad|simp -> simp
    d = re.sub(r"\[([a-zA-Z0-9: ,·]+)\]", "", d)                     # [pin1 yin1]
    return d.replace("\t", " ").strip()


def load_cedict():
    words = collections.OrderedDict()
    for line in open(os.path.join(DL, "cedict_1_0_ts_utf-8_mdbg.txt"), encoding="utf-8"):
        if line.startswith("#"): continue
        m = re.match(r"(\S+) (\S+) \[([^\]]+)\] /(.*)/\s*$", line)
        if not m: continue
        simp, py, defs = m.group(2), m.group(3), m.group(4)
        if not all(is_han(c) for c in simp): continue
        syl = py.replace("u:", "v").split()
        if len(syl) != len(simp) or any(not re.fullmatch(r"[A-Za-z]+[1-5]", s) for s in syl): continue
        senses = [clean_def(x) for x in defs.split("/")]
        senses = [x for x in senses if x]
        proper = py[0].isupper()
        junk = all(re.match(r"(old |archaic |Japanese )?variant of|surname |used in |see ", x) for x in senses)
        words.setdefault(simp, []).append({"py": " ".join(s.lower() for s in syl), "defs": senses, "proper": proper, "junk": junk})
    return words


def main():
    os.makedirs(OUT, exist_ok=True)
    hanzi = {}
    for line in open(os.path.join(DL, "dictionary.txt"), encoding="utf-8"):
        e = json.loads(line); hanzi[e["character"]] = e
    medians = {}
    for line in open(os.path.join(DL, "graphics.txt"), encoding="utf-8"):
        e = json.loads(line); medians[e["character"]] = e["medians"]
    freq = {}
    for line in open(JIEBA, encoding="utf-8"):
        p = line.split()
        if len(p) >= 2 and p[1].isdigit(): freq[p[0]] = int(p[1])

    ce = load_cedict()
    # order each word's readings: best first
    for w, rs in ce.items():
        if len(w) == 1:
            pref = [marked_to_num(p) for p in hanzi.get(w, {}).get("pinyin", [])]
        else:
            pref = [" ".join(lazy_pinyin(w, style=Style.TONE3, neutral_tone_with_five=True)).replace("ü", "v")]

        def key(r):
            toneless = lambda s: re.sub(r"\d", "", s)
            exact = r["py"] in pref
            near = any(toneless(r["py"]) == toneless(p) for p in pref)
            return (r["junk"], r["proper"], not exact, not near)
        rs.sort(key=key)
    FIX_FIRST = {"了": "le5", "的": "de5", "得": "de5", "着": "zhe5", "地": "de5", "还": "hai2", "都": "dou1", "长": "chang2", "行": "xing2",
                 "大夫": "dai4 fu5", "朋友": "peng2 you5", "东西": "dong1 xi5", "便宜": "pian2 yi5", "觉得": "jue2 de5", "睡觉": "shui4 jiao4",
                 "银行": "yin2 hang2", "和": "he2", "会": "hui4", "要": "yao4", "为": "wei4", "只": "zhi3", "好": "hao3", "少": "shao3",
                 "更": "geng4", "重": "zhong4", "教": "jiao1", "乐": "le4", "干": "gan4", "种": "zhong3", "空": "kong1", "数": "shu4",
                 "发": "fa1", "差": "cha4", "假": "jia3", "难": "nan2", "转": "zhuan3", "调": "diao4", "应": "ying1", "兴": "xing4",
                 "看": "kan4", "中": "zhong1", "相": "xiang1", "倒": "dao4", "背": "bei4", "处": "chu4", "当": "dang1", "不": "bu4", "一": "yi1",
                 "儿": "er2", "那": "na4", "哪": "na3", "这": "zhe4", "吗": "ma5", "呢": "ne5", "吧": "ba5", "啊": "a5", "给": "gei3",
                 "累": "lei4", "几": "ji3", "没": "mei2", "谁": "shei2", "什么": "shen2 me5", "怎么": "zen3 me5", "地方": "di4 fang5",
                 "喜欢": "xi3 huan5", "认识": "ren4 shi5", "知道": "zhi1 dao4", "告诉": "gao4 su5", "漂亮": "piao4 liang5", "时候": "shi2 hou5",
                 "先生": "xian1 sheng5", "学生": "xue2 sheng5", "衣服": "yi1 fu5", "名字": "ming2 zi5", "关系": "guan1 xi5", "意思": "yi4 si5"}
    CONTEXT = set("长行会要为只好少更重教乐干种空数发差假难转调应兴看中相倒背处当累几没给")   # let the context decide these
    for w, p in FIX_FIRST.items():
        rs = ce.get(w)
        if rs:
            hit = [r for r in rs if r["py"] == p]
            if hit: rs.remove(hit[0]); rs.insert(0, hit[0])
            else: print("FIX_FIRST: no such reading", w, p, [r["py"] for r in rs])

    with open(os.path.join(OUT, "dict.tsv"), "w", encoding="utf-8", newline="\n") as f:
        for w in sorted(ce):
            rs = ce[w]
            keep = [r for r in rs if not r["junk"]] or rs[:1]
            cols = [w, str(freq.get(w, 0))]
            for r in keep[:4]:
                cols += [r["py"], "; ".join(r["defs"][:6])]
            f.write("\t".join(cols) + "\n")
    print("dict.tsv", len(ce))

    with open(os.path.join(OUT, "chars.tsv"), "w", encoding="utf-8", newline="\n") as f:
        for c in sorted(hanzi):
            e = hanzi[c]; et = e.get("etymology") or {}
            med = ";".join(" ".join(f"{x},{900 - y}" for x, y in st) for st in medians.get(c, []))
            cols = [c, ",".join(e.get("pinyin", [])), e.get("definition") or "", e.get("radical") or "", e.get("decomposition") or "",
                    et.get("type") or "", et.get("hint") or "", et.get("semantic") or "", et.get("phonetic") or "", med]
            f.write("\t".join(x.replace("\t", " ") for x in cols) + "\n")
    print("chars.tsv", len(hanzi))

    # ---- segmentation (the same algorithm as Segment.kt) ----
    total = sum(freq.get(w, 0) + 1 for w in ce)

    def score(w):
        fr = freq.get(w, 0)
        if len(w) > 1 and fr == 0: fr = 2
        return math.log((fr + 1) / total)

    def segment(run):
        n = len(run); best = [0.0] * (n + 1); back = [0] * (n + 1)
        for i in range(n - 1, -1, -1):
            best[i] = -1e18
            for L in range(1, min(8, n - i) + 1):
                w = run[i:i + L]
                if L > 1 and w not in ce: continue
                s = (score(w) if w in ce else math.log(0.5 / total)) + best[i + L]
                if s > best[i]: best[i], back[i] = s, L
        out, i = [], 0
        while i < n:
            out.append(run[i:i + back[i]]); i += back[i]
        return out

    def readings(w):
        return [r["py"] for r in ce.get(w, [])]

    def sentence(h):
        """-> list of (text, pinyin or '') ; pinyin chosen with pypinyin's context reading where the dictionary allows it."""
        ctx = [s.replace("ü", "v") for s in lazy_pinyin(h, style=Style.TONE3, neutral_tone_with_five=True, errors=lambda x: [None] * len(x))]
        toks, i, notes = [], 0, []
        while i < len(h):
            if not is_han(h[i]):
                j = i
                while j < len(h) and not is_han(h[j]): j += 1
                toks.append((h[i:j], "")); i = j; continue
            j = i
            while j < len(h) and is_han(h[j]): j += 1
            pos = i
            for w in segment(h[i:j]):
                cp = " ".join(ctx[pos:pos + len(w)])
                rs = readings(w)
                tl = lambda s: re.sub(r"\d", "", s)
                if not rs: pick = cp; notes.append(f"not in dict: {w} -> {cp}")
                elif w in FIX_FIRST and w not in CONTEXT: pick = rs[0]
                elif cp in rs:
                    pick = cp
                    if cp != rs[0] and len(w) == 1: notes.append(f"{w}: context {cp}, usual {rs[0]}")
                else:
                    same = [r for r in rs if tl(r) == tl(cp)]
                    # only neutral-tone differences -> trust the dictionary; otherwise the dictionary's first reading
                    pick = (same or rs)[0]
                    if not same or any(a != b and "5" not in (a[-1], b[-1]) for a, b in zip(pick.split(), cp.split())):
                        notes.append(f"{w}: dict {rs[:3]} vs context {cp} -> {pick}")
                if w in ("了", "着") and toks and toks[-1][0] in ("不", "得"): pick = "liao3" if w == "了" else "zhao2"
                toks.append((w, pick)); pos += len(w)
            i = j
        return toks, notes

    fixes = collections.defaultdict(dict)       # entry -> {token: reading}; "*" as the entry = everywhere
    fp = os.path.join(HERE, "library", "pinyin_fix.tsv")
    for line in open(fp, encoding="utf-8"):
        p = line.rstrip(chr(10)).split(chr(9))
        if len(p) == 3: fixes[p[0]][p[1]] = p[2]

    hsk = json.load(open(os.path.join(DL, "complete.json"), encoding="utf-8"))
    rows, review, seen, seen_s = [], [], set(), set()
    for n in range(1, 7):
        for line in open(os.path.join(HERE, "library", f"L{n}.tsv"), encoding="utf-8"):
            p = line.rstrip("\n").split("\t")
            if len(p) != 4: continue
            cat, kind, h, en = p
            toks, notes = sentence(h)
            seg = "|".join(t for t, _ in toks)
            py = "|".join(q for _, q in toks)
            fx = dict(fixes.get("*", {})); fx.update(fixes.get(h, {}))
            toks = [(t, fx.get(t, q)) for t, q in toks]
            seg = "|".join(t for t, _ in toks)
            py = "|".join(q for _, q in toks)
            if (cat, kind, h) in seen: continue
            seen.add((cat, kind, h)); 
            if kind == "s" and h in seen_s: print("duplicate sentence dropped:", n, h); continue
            seen_s.add(h)
            if notes: review.append(f"L{n} {h}\n   {seg}\n   {py}\n   " + " // ".join(notes))
            rows.append([str(n), cat, kind, h, seg, py, en])
        cur = {r[3] for r in rows if r[0] == str(n) and r[2] == "w"}
        for e in sorted((e for e in hsk if f"old-{n}" in e["level"]), key=lambda e: e["frequency"]):
            h = e["simplified"]
            if not all(is_han(c) for c in h): continue
            fm = e["forms"][0]
            py = fm["transcriptions"]["numeric"].lower().replace("u:", "v").replace("ü", "v")
            syl = ["r5" if (q in ("er", "r") and c == "儿") else (q if q[-1:].isdigit() else q + "5") for q, c in zip(py.split(), h)] if len(py.split()) == len(h) else py.split()
            py = " ".join(syl)
            if len(syl) != len(h): py = (readings(h) or [" ".join(lazy_pinyin(h, style=Style.TONE3, neutral_tone_with_five=True))])[0]
            if readings(h) and h in FIX_FIRST: py = readings(h)[0]
            en = "; ".join(m for m in fm["meanings"][:3])
            rows.append([str(n), "hsk", "w", h, h, py, en.replace("\t", " ")])
    with open(os.path.join(OUT, "library.tsv"), "w", encoding="utf-8", newline="\n") as f:
        for r in rows: f.write("\t".join(r) + "\n")
    print("library.tsv", len(rows))
    with open(os.path.join(HERE, "library", "review.txt"), "w", encoding="utf-8") as f:
        f.write("\n".join(review))
    print("to review:", len(review))


main()
