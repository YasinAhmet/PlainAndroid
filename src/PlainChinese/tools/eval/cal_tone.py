# Leave-one-voice-out check of the tone network, asking the app's real question: "was the TARGET tone said?"
#   false alarm = a correctly said tone that would be called wrong;  caught = a wrongly said tone that would be called wrong.
# Rule tested: call it wrong when the network gives the target tone a chance below eps.
import sys, glob
import numpy as np
src = open("train_tone.py", encoding="utf-8").read().rsplit("main()", 1)[0]
exec(src)
paths = [a for g in sys.argv[1:] for a in glob.glob(g)]
X, Y, V = load(paths)
keep = Y <= 4
X, Y, V = X[keep], Y[keep] - 1, V[keep]
smed = {v: np.median(X[V == v][:, 6]) for v in set(V)}; slo = {v: np.median(X[V == v][:, 7]) for v in set(V)}; shi = {v: np.median(X[V == v][:, 8]) for v in set(V)}
f_utt = feats(X, X[:, 6], X[:, 7], X[:, 8])
f_spk = feats(X, np.array([smed[v] for v in V]), np.array([slo[v] for v in V]), np.array([shi[v] for v in V]))
EPS = (0.02, 0.05, 0.1, 0.2)
allp, ally, alls = [], [], []
for v in sorted(set(V)):
    te = V == v
    p = train(np.concatenate([f_utt[~te], f_spk[~te]]), np.concatenate([Y[~te], Y[~te]]), epochs=150)
    _, pr = forward(p, f_spk[te])
    y = Y[te]
    allp.append(pr); ally.append(y); alls.append(X[te][:, 11] <= 2)
    print(f"voice {int(v):4d} n={te.sum():5d} acc {np.mean(pr.argmax(1) == y):.0%}", flush=True)
pr, y, short = np.concatenate(allp), np.concatenate(ally), np.concatenate(alls)
def table(name, pr, y):
    print(name, "n =", len(y))
    for e in EPS:
        fa = np.mean(pr[np.arange(len(y)), y] < e)
        others = np.array([[pr[i, t] < e for t in range(4) if t != y[i]] for i in range(len(y))])
        print(f"   eps {e}: false alarm {fa:.1%}   caught {others.mean():.0%}")
    conf = pr.max(1); pred = pr.argmax(1)
    for thr in (0.75, 0.9):
        print(f"   old rule conf>={thr}: false alarm {np.mean((conf >= thr) & (pred != y)):.1%}")
table("all", pr, y); table("1-2 syllable items", pr[short], y[short]); table("longer items", pr[~short], y[~short])
