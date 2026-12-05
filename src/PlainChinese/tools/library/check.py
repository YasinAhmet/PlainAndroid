# Checks one library file: python check.py L3.tsv 3
import sys, collections
path, n = sys.argv[1], int(sys.argv[2])
CATS = "greet people time food shop move home health work feel travel social".split()
lvl = {}
for k in range(1, 7):
    for line in open(__import__("os").path.join(__import__("os").path.dirname(__import__("os").path.abspath(__file__)), f"hsk{k}.txt"), encoding="utf-8"):
        lvl[line.split("\t")[0]] = k
seen, cnt, bad = set(), collections.Counter(), 0
for i, line in enumerate(open(path, encoding="utf-8"), 1):
    line = line.rstrip("\n")
    if not line: continue
    p = line.split("\t")
    if len(p) != 4 or p[0] not in CATS or p[1] not in ("w", "s") or not p[2].strip() or not p[3].strip():
        print("BAD LINE", i, line); bad += 1; continue
    if p[2] in seen: print("DUPLICATE", i, p[2]); bad += 1
    seen.add(p[2]); cnt[(p[0], p[1])] += 1
    if p[1] == "w" and lvl.get(p[2]) != n: print("word not new at this level", i, p[2], lvl.get(p[2]))
for c in CATS: print(c, "words", cnt[(c, "w")], "sentences", cnt[(c, "s")])
print("bad lines:", bad)
