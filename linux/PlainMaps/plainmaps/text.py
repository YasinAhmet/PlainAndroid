"""Text repairs for the open-data files, CSV reading and search normalisation (port of Text.kt)."""
import csv
import html
import re

_FOLD = str.maketrans({**{c: "i" for c in "İIıiÎîÌíì"}, **{c: "s" for c in "Şş"}, **{c: "g" for c in "Ğğ"}, **{c: "u" for c in "ÜüÛû"},
                       **{c: "o" for c in "Öö"}, **{c: "c" for c in "Çç"}, **{c: "a" for c in "ÂâÄäáà"}, **{c: "e" for c in "éèê"}})
_LOWER, _UPPER = str.maketrans({"I": "ı", "İ": "i"}), str.maketrans({"i": "İ", "ı": "I"})


def norm(s):
    """Lower-case, Turkish letters folded to ASCII, punctuation to spaces: used for search."""
    return " ".join("".join(c if c.isalnum() else " " for c in s.translate(_FOLD).lower()).split())


def lower(s):
    """Small letters the Turkish way: I → ı, İ → i."""
    return s.translate(_LOWER).lower()


def title(s):
    """"KADIKÖY - KİRAZLITEPE" → "Kadıköy - Kirazlıtepe" (Turkish casing). Text with small letters is left alone."""
    if any(c.islower() for c in s):
        return s
    out, start = [], True
    for c in s:
        if c.isalpha():
            out.append(c.translate(_UPPER).upper() if start else c.translate(_LOWER).lower())
            start = False
        else:
            out.append(c)
            start = c in " -(/."
    return "".join(out)


def fix_mojibake(s):
    """Some İETT files are UTF-8 that was read as Windows-1252 and saved again ("KADIKÃ–Y"): turn it back."""
    if not any(c in "ÃÄÅÂ" for c in s):
        return s
    out = bytearray()
    for c in s:
        try:
            out += c.encode("cp1252")
        except UnicodeEncodeError:
            if ord(c) > 255:
                return s  # not the pattern we know
            out.append(ord(c))
    try:
        return out.decode("utf-8")
    except UnicodeDecodeError:
        return s


def coord(raw, lo, hi):
    """A coordinate between [lo] and [hi]; also from "410.191.700.005.564", what a spreadsheet made of 41.0191700005564."""
    s = raw.strip()
    try:
        v = float(s.replace(",", "."))
        if lo <= v <= hi:
            return v
    except ValueError:
        pass
    d = "".join(c for c in s if c in "0123456789")
    for k in range(1, min(4, len(d))):
        v = float(f"{d[:k]}.{d[k:]}") * (-1 if s.startswith("-") else 1)
        if lo <= v <= hi:
            return v
    return None


def seconds(s):
    """"06:40:00" (or past midnight, "25:10:00") to seconds; None when it is not a time."""
    p = s.split(":")
    if len(p) < 2:
        return None
    try:
        h, m, x = int(p[0]), int(p[1]), int(p[2]) if len(p) > 2 and p[2].strip() else 0
    except ValueError:
        return None
    return h * 3600 + m * 60 + x if 0 <= h <= 99 and 0 <= m <= 59 and 0 <= x <= 60 else None


def delimiter(header):
    return ";" if header.count(";") > header.count(",") else ","


def rows(path, free=None):
    """Rows of a CSV file as dicts. A stray delimiter inside the free-text column [free] is put back into it."""
    with open(path, encoding="utf-8-sig", errors="replace", newline="") as f:
        d = delimiter(f.readline())
        f.seek(0)
        r = csv.reader(f, delimiter=d)
        head = [h.strip().lstrip("\ufeff").lower() for h in next(r, [])]
        while head and not head[-1]:
            head.pop()
        n = len(head)
        at = head.index(free) if free in head else -1
        for row in r:
            if not any(row):
                continue
            if len(row) == n + 1 and not row[-1]:
                row.pop()
            if len(row) > n and at >= 0:
                k = len(row) - n
                row[at:at + k + 1] = [d.join(row[at:at + k + 1])]
            yield dict(zip(head, (fix_mojibake(x.strip()) for x in row)))


def plain(markup):
    """HTML as text: tags removed, entities decoded, spaces collapsed."""
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", markup)).split())
