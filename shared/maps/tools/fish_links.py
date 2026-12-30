"""The fishing guide as a wiki: puts links into the texts of the fish and of the articles (fish_wiki.txt); for build_fishing.py.

A link is written [[id|words]]; the id is a fish's or an article's. A page links each other page once per text, and never itself."""
from pathlib import Path
import re

HERE = Path(__file__).parent
KINDS = ("bait", "lure", "rig", "skill")
TEXTS = ("bait", "gear", "how", "hook", "life", "why", "tips")

# what a fish is called in the texts besides its names; names that are ordinary words too are left out
MORE = {
    "bluefish": "lufer", "bonito": "palamut", "horse mackerel": "istavrit", "sea bass": "levrek", "gilt-head": "cipura", "pandora": "mercan", "hake": "bakalyaro", "mullet": "kefal",
    "scorpionfish": "iskorpit", "sole": "dil", "flounder": "pisi", "gurnard": "kirlangic", "meagre": "sariagiz", "dentex": "sinarit", "amberjack": "sarikuyruk", "grouper": "lagos", "weever": "trakonya",
    "pufferfish": "balon", "carp": "sazan", "pike": "turna", "perch": "tlevrek", "catfish": "yayin", "trout": "alabalik", "chub mackerel": "kolyoz", "barbel": "biyikli", "khramulya": "siraz", "eel": "yilan"}
MORE_TR = {"mercan": "mercan", "orkinos": "yaziliorkinos", "gökkuşağı": "gokkusagi", "alabalık": "alabalik", "inci kefal": "incikefali", "tatlısu kefal": "tkefal", "tatlısu levreğ": "tlevrek"}
LEAVE = {"tr": {"kalkan", "avcı", "çıplak", "kaya levreği", "israil sazanı", "kadife", "turna", "pisi", "siraz"}, "en": set()}
KEEP = {"tr": {"dil": "dil", "pisi": "pisi", "kadife": "kadife", "turna": "turna", "siraz": "siraz"}, "en": {}}  # only as whole words
END = {"tr": r"(?:['’]?[a-zçğıöşü]+)?", "en": r"(?:e?s)?"}
# the word meant something else there: a float that floats, a fly that flies; (page, word)
OTHER = {("olubalik", "float"), ("ekmek", "floats"), ("sinek", "float"), ("mamun", "flies"), ("kurtcuk", "Fly"), ("kurtcuk", "Sinek"), ("alabalik", "flies"), ("alabalik", "sinek"),
         # the jigs for squid and octopus are not the leaded hook; a lead shaped like a leech is no leech
         ("egi", "zoka"), ("ahtapotzoka", "zoka"), ("ahtapot", "Zokayı"), ("ahtapot", "zokanın"), ("zokali", "sülük"), ("zokali", "leech")}
# endings a Turkish word may have here; anything else is another word that begins alike
SUFFIX = re.compile(r"['’]?(?:s[ıiuü]|y?l[ae]|l[ae]r|l[ıiuü]|s[ıiuü]z|[ıiuüae]|[dt][ae]|[dt][ae]n|n?[ıiuü]n|n[ıiuüae]|y[ıiuüae]|[ıiuü]m|yken|[dt][ıiuü]r|k[ıi]|y?s[ae]|c[ıiuü]|ken|c[ae]|n|l[ae]y[ıi]n)*$")


# "4.2 m surf rod", "surf or boat": words that only show what is meant stay outside the link
ROUND = re.compile(r"((?:c?m |g )?)(.*?)((?: or| ya da| için| off| iğnenin)?)")


def upper(a, lang):
    return ("İ" if a[0] == "i" else "I" if a[0] == "ı" else a[0].upper()) if lang == "tr" else a[0].upper()


def lower(a, lang):
    return (a[0].translate({ord("İ"): "i", ord("I"): "ı"}) if lang == "tr" else a[0]).lower() + a[1:]


def articles():
    out = {}
    for l in (HERE / "fish_wiki.txt").read_text(encoding="utf-8").splitlines():
        if l.strip() and not l.startswith("#"):
            i, kind, tr, en, wt, we, at, ae, st, se, kt, ke, *also = l.split("|")
            assert kind in KINDS and i not in out, i
            out[i] = {"kind": kind, "tr": tr, "en": en, "about": [ae, at], "steps": [se, st], "keep": [ke, kt], "words": {"tr": wt.split(","), "en": we.split(",")},
                      "also": also[0].split(",") if also else []}
    return out


class Linker:
    def __init__(self, fish, wiki, lang):
        self.lang, self.seen, self.odd = lang, {}, set()
        words, bait = {}, {}
        for i, f in fish.items():
            for n in re.split(r"[(),/]", f[lang]):
                n = n.strip()
                n = n and lower(n, lang)
                if n and n not in LEAVE[lang]:
                    words[n] = i
        words |= MORE if lang == "en" else MORE_TR
        words |= KEEP[lang]
        for i, a in wiki.items():
            for n in map(str.strip, a["words"][lang]):
                (bait if n[0] == "*" else words)[n.lstrip("*")] = i
        self.words = {False: self._soft(words), True: self._soft({**words, **bait})}
        self.find = {k: self._regex(w) for k, w in self.words.items()}

    def _soft(self, words):
        """Turkish: a last k or ç softens before a vowel (kaşık, kaşığı)."""
        if self.lang == "tr":
            for n, i in list(words.items()):
                if n[-1] in "kç" and " " not in n[-3:]:
                    words.setdefault(n[:-1] + {"k": "ğ", "ç": "c"}[n[-1]], i)
        return words

    def _regex(self, words):
        one = "|".join(f"[{re.escape(n[0])}{upper(n, self.lang)}]{re.escape(n[1:])}" for n in sorted(words, key=len, reverse=True))
        return re.compile(rf"(?<![\w'’-])({one})({END[self.lang]})(?![\w-])" if self.lang == "tr" else rf"(?<![\w'’-])({one})({END[self.lang]})(?!\w)")

    def __call__(self, text, own, bait=False):
        done = {own}

        def link(m):
            a = m[1]
            low = lower(a, self.lang)
            i = self.words[bait][low]
            if self.lang == "tr" and not SUFFIX.match(m[2]) or low in KEEP[self.lang] and m[2] and len(m[2]) > 3:
                self.odd.add(m[0])
                return m[0]
            if i in done or not bait and (own, m[0]) in OTHER:
                return m[0]
            done.add(i)
            before, word, after = ROUND.fullmatch(m[0]).groups()
            self.seen.setdefault(i, {}).setdefault(word, []).append(own)
            return f"{before}[[{i}|{word}]]{after or ''}"
        return self.find[bait].sub(link, text)


def ids(text):
    return re.findall(r"\[\[(\w+)\|", text)


def weave(fish):
    """Links the texts of [fish] in place and returns the articles for fishing.json."""
    wiki = articles()
    assert not set(wiki) & set(fish)
    hooks = {l.split("|")[0]: l.split("|")[1:] for l in (HERE / "fish_hooks.txt").read_text(encoding="utf-8").splitlines() if l.strip()}
    assert set(hooks) == {i for i, f in fish.items() if f["bait"][1] != "—"}, set(hooks) ^ set(fish)
    linkers = [Linker(fish, wiki, lang) for lang in ("en", "tr")]
    for i, f in fish.items():
        if i in hooks:
            f["hook"] = hooks[i][::-1]
        for k in TEXTS:
            if k in f:
                f[k] = [l(t, i, k == "bait") for l, t in zip(linkers, f[k])]
    pics = HERE.parent / "fish"
    for i, a in wiki.items():
        del a["words"]
        also = a.pop("also")  # fish it is for though their own texts do not name it
        assert set(also) <= set(fish), (i, also)
        for k in ("about", "steps", "keep"):
            a[k] = [l(t, i) for l, t in zip(linkers, a[k])]
        if (pics / f"b_{i}.webp").exists():
            a["pic"] = True  # b_<id>.webp, and its marks in baits.json
        # the fish it is for, by what they are caught with; and the articles it speaks of
        a["fish"] = [n for n, f in fish.items() if any(i in ids(t) for k in (TEXTS if a["kind"] == "skill" else TEXTS[:4]) for t in f.get(k, ())) or n in also]
        see = [n for k in ("about", "steps", "keep") for n in ids(a[k][1]) + ids(a[k][0]) if n in wiki]
        a["see"] = list(dict.fromkeys(see))[:8]
    weave.linkers = linkers
    return wiki
