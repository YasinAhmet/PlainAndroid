import sys, numpy as np
src = open("train_tone.py", encoding="utf-8").read().rsplit("main()", 1)[0]
exec(src)
X, Y, V = load([sys.argv[1]])
k = Y <= 4; X, Y = X[k], Y[k] - 1
print("n", len(Y), "tones", np.bincount(Y), "syllables in item", np.bincount(X[:, 11].astype(int)))
f = feats(X, np.full(len(X), np.median(X[:, 6])), np.full(len(X), np.median(X[:, 7])), np.full(len(X), np.median(X[:, 8])))
idx = rng.permutation(len(Y)); te = idx[:len(Y) // 4]; tr = idx[len(Y) // 4:]
p = train(f[tr], Y[tr], epochs=200)
report("same voice, unseen words", p, f[te], Y[te])
for L in (1, 2):
    s = X[te][:, 11] == L
    _, pr = forward(p, f[te][s]); print(f"  {L}-syllable items: n {s.sum()} acc {np.mean(pr.argmax(1) == Y[te][s]):.0%}")
# mean contour per tone (semitones relative to the voice's median), to see whether the measured shapes look like tones at all
for t in range(4):
    c = (X[Y == t][:, :5] - np.median(X[:, 6]))
    print(f"  tone {t + 1} mean contour", np.round(c.mean(0), 1), " spread", np.round(c.std(0).mean(), 1))
