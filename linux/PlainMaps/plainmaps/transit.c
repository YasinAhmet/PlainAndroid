/* The journey planner: public transport by the clock, with what to do when a ride is missed or one is early.
   The Android app has the same in TransitPlan.kt; both must give the same answers (tests/test_transit.py, TransitPlanTest.kt).
   Only whole numbers, so that they do. Times are seconds from midnight of the day asked for.

   1. Forward wave from A (RAPTOR: round i = rides taken so far): ready[i][s], the earliest one can stand at stop s.
   2. Backward wave from B: until[k][s], the latest one may stand there and still arrive in time with k more rides. What lies between
      the two waves is all that matters; the rest of the city is never looked at.
   3. Value sweep: for every vehicle at every stop in between, worth[k][event] = when one is expected at B when boarding it here, with
      the best place to get off. "Expected" counts the usual delays: a change that often fails is worth what comes after it. For every
      stop, the departures worth waiting for form a staircase; whoever is there at any time finds the best next step by one look-up.
   Journeys are read out of 3 (pt_plan), and so is every fallback: "what now, at this stop, at this time?" (pt_board). */
#include <math.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define API __attribute__((visibility("default")))
#define INF 1000000000
#define DAY 86400
#define ROUNDS 5     /* rides at most */
#define NEAR_M 250   /* a change on foot, and further to or from rail, metrobüs and ferries */
#define HUB_M 400
#define CHANGE 240   /* a change is felt like this many seconds more */
#define SOON 600     /* being this much later is no harm */
#define LOST 5400    /* what missing the last connection is felt like */

enum { BUS, METRO, TRAM, CABLE, FERRY, TRAIN, METROBUS, DOLMUS, MODES };

/* How late vehicles are, in seconds: the 10, 30, 50, 70 and 90 % points, a fixed part and one in thousandths of the time since the
   first stop. Assumed from general experience, not measured. */
static const int LATE[MODES][5] = {{-60, 0, 60, 150, 330}, {0, 0, 15, 45, 120}, {0, 0, 20, 60, 150}, {0, 0, 10, 30, 90}, {0, 30, 60, 120, 300}, {0, 0, 20, 60, 180}, {-30, 0, 30, 90, 180}, {-60, 0, 60, 150, 300}};
static const int DRAG[MODES][5] = {{-30, 0, 30, 70, 140}, {0, 0, 0, 5, 20}, {0, 0, 10, 20, 50}, {0, 0, 0, 0, 0}, {0, 0, 10, 20, 40}, {0, 0, 0, 10, 30}, {0, 0, 20, 50, 100}, {-30, 0, 30, 70, 140}};

typedef struct { int t, v, e, k; } Step; /* be there by t: worth v, by event e with k rides left */
typedef struct { Step *a; int n; } Stairs;

typedef struct {
  int ns, np;
  double *la, *lo, *kl; /* kl: metres in a degree of longitude there */
  uint8_t *hub;
  int *po, *ps, *pw, *pline, *pmode; /* patterns: stops, weight (how far along in time) */
  int *xo, *xs, *xw;                 /* stop → stops in walking reach, seconds */
  int *so, *sp, *si;                 /* stop → patterns through it, position */
  int nt, *to, *trip;                /* trips by pattern: days, start, duration */
  int nb, *bo, *band;                /* bands by pattern: days, from, to, headway, duration, kind */
  int day;                           /* the day the chains are for */
  int nc, *co, *cs, *ce, *cn;        /* chains of trips in which none overtakes: first trip (or the start of an even one), count */
  int *cp, *cwait, *chead, *ckind, *cstep, *cdur, *pc; /* pattern, wait counted, headway, kind, step and duration of an even one; pattern → chains */
  int *ts, *te;
} Net;

typedef struct {
  Net *n;
  int K, modes, margin, arrive, t0, tmax, first_there, last;
  int *ready, *until, *drop; /* [round * ns + stop]; drop: the latest one may get off */
  int *home, *goal;          /* seconds on foot from A, to B; -1 */
  int *first, *count, *eo;   /* the trips of a chain that matter, and where their events begin */
  int ne, *worth;
  int16_t *off;
  Stairs *stairs[ROUNDS + 1], *change[ROUNDS + 1];
} Plan;

static void *grab(size_t n) {
  void *p = calloc(n ? n : 1, 1);
  if (!p) abort();
  return p;
}

static int by_long(const void *a, const void *b) {
  int64_t x = *(const int64_t *)a, y = *(const int64_t *)b;
  return x < y ? -1 : x > y;
}

/* ---------------------------------------------------------------- the network */
static double metres(const Net *n, int i, double la, double lo) {
  double y = (n->la[i] - la) * 111320.0, x = (n->lo[i] - lo) * n->kl[i];
  return sqrt(x * x + y * y);
}

/* 80 m a minute, the way a third longer than the straight line */
static int walk(double m) { return (int)(m * 0.975); }

typedef struct { int cell[2], s; } Cell;
static int by_cell(const void *a, const void *b) {
  const Cell *x = a, *y = b;
  return x->cell[0] != y->cell[0] ? (x->cell[0] < y->cell[0] ? -1 : 1) : x->cell[1] != y->cell[1] ? (x->cell[1] < y->cell[1] ? -1 : 1) : x->s - y->s;
}

API void pt_free(Net *n);
static void unload(Net *n);

/* trips: 4 numbers each (pattern, days, start, duration); bands: 7 (pattern, days, from, to, headway, duration, kind), both by pattern */
API Net *pt_net(int ns, const double *la, const double *lo, const uint8_t *hub, int np, const int *po, const int *ps, const int *pw, const int *pline, const int *pmode,
                int nt, const int *trips, int nb, const int *bands) {
  Net *n = grab(sizeof *n);
  n->ns = ns, n->np = np, n->nt = nt, n->nb = nb, n->day = -1;
  int len = po[np];
#define COPY(f, src, c) n->f = grab((size_t)(c) * sizeof *n->f), memcpy(n->f, src, (size_t)(c) * sizeof *n->f)
  COPY(la, la, ns), COPY(lo, lo, ns), COPY(hub, hub, ns), COPY(po, po, np + 1), COPY(ps, ps, len), COPY(pw, pw, len), COPY(pline, pline, np), COPY(pmode, pmode, np);
  double narrow = 111320.0;
  n->kl = grab(ns * sizeof(double));
  for (int i = 0; i < ns; i++) {
    n->kl[i] = 111320.0 * cos(la[i] * 0.017453292519943295);
    if (n->kl[i] < narrow) narrow = n->kl[i];
  }
  n->so = grab((ns + 2) * sizeof(int)), n->sp = grab(len * sizeof(int)), n->si = grab(len * sizeof(int));
  for (int i = 0; i < len; i++) n->so[ps[i] + 2]++;
  for (int i = 2; i <= ns; i++) n->so[i] += n->so[i - 1];
  for (int p = 0; p < np; p++)
    for (int i = po[p]; i < po[p + 1]; i++) {
      int at = n->so[ps[i] + 1]++;
      n->sp[at] = p, n->si[at] = i - po[p];
    }
  n->to = grab((np + 1) * sizeof(int)), n->bo = grab((np + 1) * sizeof(int));
  n->trip = grab(nt * 3 * sizeof(int)), n->band = grab(nb * 6 * sizeof(int));
  for (int i = 0; i < nt; i++) n->to[trips[4 * i] + 1]++, memcpy(n->trip + 3 * i, trips + 4 * i + 1, 3 * sizeof(int));
  for (int i = 0; i < nb; i++) n->bo[bands[7 * i] + 1]++, memcpy(n->band + 6 * i, bands + 7 * i + 1, 6 * sizeof(int));
  for (int p = 0; p < np; p++) n->to[p + 1] += n->to[p], n->bo[p + 1] += n->bo[p];

  /* stops in walking reach, by a grid */
  Cell *c = grab(ns * sizeof *c);
  for (int i = 0; i < ns; i++) c[i] = (Cell){{(int)floor(la[i] * 111320.0 / HUB_M), (int)floor(lo[i] * narrow / HUB_M)}, i};
  qsort(c, ns, sizeof *c, by_cell);
  int cap = ns * 8 + 16;
  n->xo = grab((ns + 1) * sizeof(int)), n->xs = grab(cap * sizeof(int)), n->xw = grab(cap * sizeof(int));
  int m = 0;
  for (int i = 0; i < ns; i++) {
    int cy = (int)floor(la[i] * 111320.0 / HUB_M), cx = (int)floor(lo[i] * narrow / HUB_M);
    n->xo[i] = m;
    if (n->so[i + 1] == n->so[i]) continue;
    for (int y = cy - 1; y <= cy + 1; y++) {
      Cell want = {{y, cx - 1}, -1};
      int a = 0, b = ns;
      while (a < b) {
        int h = (a + b) / 2;
        if (by_cell(&c[h], &want) < 0) a = h + 1; else b = h;
      }
      for (; a < ns && c[a].cell[0] == y && c[a].cell[1] <= cx + 1; a++) {
        int j = c[a].s;
        if (n->so[j + 1] == n->so[j]) continue;
        double d = metres(n, i, la[j], lo[j]);
        if (d > (hub[i] || hub[j] ? HUB_M : NEAR_M)) continue;
        if (m == cap) cap *= 2, n->xs = realloc(n->xs, cap * sizeof(int)), n->xw = realloc(n->xw, cap * sizeof(int));
        n->xs[m] = j, n->xw[m++] = walk(d);
      }
    }
  }
  n->xo[ns] = m;
  free(c);
  return n;
}

static void unload(Net *n) {
  free(n->co), free(n->cs), free(n->ce), free(n->cn), free(n->cp), free(n->cwait), free(n->chead), free(n->ckind), free(n->cstep), free(n->cdur), free(n->pc), free(n->ts), free(n->te);
  n->co = n->cs = n->ce = n->cn = n->cp = n->cwait = n->chead = n->ckind = n->cstep = n->cdur = n->pc = n->ts = n->te = NULL;
}

API void pt_free(Net *n) {
  if (!n) return;
  unload(n);
  free(n->la), free(n->lo), free(n->kl), free(n->hub), free(n->po), free(n->ps), free(n->pw), free(n->pline), free(n->pmode), free(n->xo), free(n->xs), free(n->xw), free(n->so), free(n->sp), free(n->si);
  free(n->to), free(n->trip), free(n->bo), free(n->band), free(n);
}

/* The trips of [day] (0 = Monday) and the days next to it. A pattern's trips are split so that none overtakes another in its chain:
   times go evenly with the weights, so it is enough to compare both ends. */
static void load(Net *n, int day) {
  if (n->day == day) return;
  unload(n);
  n->day = day;
  int cap = n->np * 2 + 64, total = n->nt * 3 + 1, nc = 0, m = 0;
#define EACH(X) X(cs) X(cn) X(cp) X(cwait) X(chead) X(ckind) X(cstep) X(cdur)
#define NEW(f) n->f = grab(cap * sizeof(int));
#define MORE(f) n->f = realloc(n->f, cap * sizeof(int));
  EACH(NEW)
  n->pc = grab((n->np + 1) * sizeof(int)), n->ts = grab(total * sizeof(int)), n->te = grab(total * sizeof(int));
  int64_t *l = NULL;
  int *of = NULL, lcap = 0;
  for (int p = 0; p < n->np; p++) {
    n->pc[p] = nc;
    int k = 0, a = n->to[p], b = n->to[p + 1];
    if ((b - a) * 3 > lcap) lcap = (b - a) * 6, l = realloc(l, lcap * sizeof *l), of = realloc(of, lcap * sizeof *of);
    for (int d = -1; d <= 1; d++)
      for (int i = a; i < b; i++)
        if (n->trip[3 * i] >> ((day + d + 7) % 7) & 1) l[k++] = ((int64_t)(n->trip[3 * i + 1] + d * DAY + 4 * DAY) << 32) | (uint32_t)n->trip[3 * i + 2];
    qsort(l, k, sizeof *l, by_long);
    int u = 0;
    for (int i = 0; i < k; i++)
      if (!i || l[i] != l[i - 1]) l[u++] = l[i];
    int first = nc;
    for (int i = 0; i < u; i++) {
      int end = (int)(l[i] >> 32) + (int)(l[i] & 0xFFFFFFFF), c = first;
      while (c < nc && n->cdur[c] > end) c++; /* cdur holds the last end while splitting */
      if (c == nc) {
        if (nc == cap) { cap *= 2; EACH(MORE) }
        n->cp[nc] = p, n->cwait[nc] = n->chead[nc] = n->ckind[nc] = n->cstep[nc] = 0, n->cn[nc++] = 0;
      }
      n->cdur[c] = end, n->cn[c]++, of[i] = c;
    }
    for (int c = first; c < nc; c++) {
      n->cs[c] = m;
      for (int i = 0; i < u; i++)
        if (of[i] == c) n->ts[m] = (int)(l[i] >> 32) - 4 * DAY, n->te[m] = n->ts[m] + (int)(l[i] & 0xFFFFFFFF), m++;
    }
    /* "every 10 minutes": a vehicle at even steps, for which half the headway is waited before it */
    for (int d = -1; d <= 1; d++)
      for (int i = n->bo[p]; i < n->bo[p + 1]; i++) {
        const int *q = n->band + 6 * i;
        if (!(q[0] >> ((day + d + 7) % 7) & 1) || q[2] <= q[1] || q[3] <= 0) continue;
        if (nc == cap) { cap *= 2; EACH(MORE) }
        int step = (q[3] / 4 + 30) / 60 * 60;
        if (step < 60) step = 60;
        int w = (q[3] - step) / 2;
        if (w < 0) w = 0;
        n->cp[nc] = p, n->cwait[nc] = w, n->chead[nc] = q[3], n->ckind[nc] = q[5], n->cstep[nc] = step, n->cdur[nc] = q[4], n->cs[nc] = q[1] + d * DAY;
        n->cn[nc++] = (q[2] - q[1] + step - 1) / step;
      }
  }
  n->pc[n->np] = n->nc = nc;
  free(l), free(of);
}

/* ---------------------------------------------------------------- a trip's times */
static inline int span(const Net *n, int c, int r) { return n->cstep[c] ? n->cdur[c] : n->te[n->cs[c] + r] - n->ts[n->cs[c] + r]; }
static inline int begins(const Net *n, int c, int r) { return n->cstep[c] ? n->cs[c] + r * n->cstep[c] : n->ts[n->cs[c] + r]; }
static inline int at(const Net *n, int c, int r, int j) {
  int p = n->cp[c], o = n->po[p], all = n->pw[n->po[p + 1] - 1];
  return begins(n, c, r) + (all > 0 ? (int)((int64_t)span(n, c, r) * n->pw[o + j] / all) : 0);
}

/* the first trip that is at stop j at t or later (count when none is) */
static int from(const Net *n, int c, int j, int t) {
  int a = 0, b = n->cn[c];
  while (a < b) {
    int h = (a + b) / 2;
    if (at(n, c, h, j) < t) a = h + 1; else b = h;
  }
  return a;
}

/* ---------------------------------------------------------------- the two waves */
static int runs(const Plan *q, int p) { return q->modes >> q->n->pmode[p] & 1; }

/* one round: from where one can stand (was) to where one can stand after one more ride (now) */
static void ride_on(Plan *q, const int *was, int *now, uint8_t *fresh, int *best) {
  Net *n = q->n;
  uint8_t *use = grab(n->np);
  int *got = malloc(n->ns * sizeof(int));
  for (int s = 0; s < n->ns; s++) {
    got[s] = INF;
    if (fresh[s])
      for (int x = n->so[s]; x < n->so[s + 1]; x++) use[n->sp[x]] = 1;
  }
  for (int p = 0; p < n->np; p++) {
    if (!use[p] || !runs(q, p)) continue;
    const int *ps = n->ps + n->po[p];
    int len = n->po[p + 1] - n->po[p];
    for (int c = n->pc[p]; c < n->pc[p + 1]; c++) {
      int r = n->cn[c];
      for (int j = 0; j < len; j++) {
        int t = r < n->cn[c] ? at(n, c, r, j) : INF, s = ps[j];
        if (t < got[s]) got[s] = t;
        if (was[s] < INF && j < len - 1 && was[s] + n->cwait[c] <= t) {
          int x = from(n, c, j, was[s] + n->cwait[c]);
          if (x < r) r = x;
        }
      }
    }
  }
  memcpy(now, was, n->ns * sizeof(int));
  memset(fresh, 0, n->ns);
  for (int s = 0; s < n->ns; s++) {
    if (got[s] >= INF) continue;
    if (q->goal[s] >= 0 && got[s] + q->goal[s] < *best) *best = got[s] + q->goal[s];
    if (got[s] > *best + 3 * 3600) continue;
    for (int x = n->xo[s]; x < n->xo[s + 1]; x++) {
      int t = got[s] + n->xw[x] + q->margin;
      if (t < now[n->xs[x]]) now[n->xs[x]] = t, fresh[n->xs[x]] = 1;
    }
  }
  free(use), free(got);
}

/* the same backwards: from where one must get off by (drop) to where one must stand by (until), and get off before that */
static void ride_back(Plan *q, const int *drop, int *until, int *next) {
  Net *n = q->n;
  uint8_t *use = grab(n->np);
  for (int s = 0; s < n->ns; s++)
    if (drop[s] > -INF)
      for (int x = n->so[s]; x < n->so[s + 1]; x++) use[n->sp[x]] = 1;
  for (int p = 0; p < n->np; p++) {
    if (!use[p] || !runs(q, p)) continue;
    const int *ps = n->ps + n->po[p];
    int len = n->po[p + 1] - n->po[p];
    for (int c = n->pc[p]; c < n->pc[p + 1]; c++) {
      int r = -1;
      for (int j = len - 1; j >= 0; j--) {
        int s = ps[j];
        if (r >= 0) {
          int t = at(n, c, r, j) - n->cwait[c];
          if (t > until[s]) until[s] = t;
        }
        if (drop[s] > -INF && j) {
          int x = from(n, c, j, drop[s] + 1) - 1;
          if (x > r) r = x;
        }
      }
    }
  }
  memcpy(next, drop, n->ns * sizeof(int));
  for (int s = 0; s < n->ns; s++)
    for (int x = n->xo[s]; x < n->xo[s + 1]; x++) {
      int u = until[n->xs[x]];
      if (u > -INF && u - n->xw[x] - q->margin > next[s]) next[s] = u - n->xw[x] - q->margin;
    }
  free(use);
}

static void forward(Plan *q, int t0, int *best) {
  int ns = q->n->ns;
  uint8_t *fresh = grab(ns);
  for (int s = 0; s < ns; s++) q->ready[s] = q->home[s] >= 0 ? (fresh[s] = 1, t0 + q->home[s]) : INF;
  *best = INF;
  for (int i = 1; i <= q->K; i++) ride_on(q, q->ready + (i - 1) * ns, q->ready + i * ns, fresh, best);
  free(fresh);
}

/* the latest one may leave A to be at B by t */
static int backward(Plan *q, int t) {
  int ns = q->n->ns, leave = -INF;
  for (int s = 0; s < ns; s++) q->drop[s] = q->goal[s] >= 0 ? t - q->goal[s] : -INF, q->until[s] = -INF;
  for (int k = 1; k <= q->K; k++) {
    memcpy(q->until + k * ns, q->until + (k - 1) * ns, ns * sizeof(int));
    ride_back(q, q->drop + (k - 1) * ns, q->until + k * ns, q->drop + k * ns);
  }
  for (int s = 0; s < ns; s++)
    if (q->home[s] >= 0 && q->until[q->K * ns + s] - q->home[s] > leave) leave = q->until[q->K * ns + s] - q->home[s];
  return leave;
}

/* ---------------------------------------------------------------- the value sweep */
static inline const Step *look(const Stairs *s, int t) {
  /* sorted by time, worth rising with it: the first one that can still be had is the best */
  int a = 0, b = s->n;
  while (a < b) {
    int h = (a + b) / 2;
    if (s->a[h].t < t) a = h + 1; else b = h;
  }
  return a < s->n ? s->a + a : NULL;
}

/* what is worth waiting for, out of [m] steps */
static Stairs stairs(const Step *a, int m, int64_t *key) {
  for (int i = 0; i < m; i++) key[i] = ((int64_t)a[i].t + 4 * DAY) << 32 | i;
  qsort(key, m, sizeof *key, by_long);
  int best = INF, k = 0;
  for (int i = m - 1; i >= 0; i--) {
    const Step *x = a + (key[i] & 0xFFFFFFFF);
    if (x->v < best) best = x->v, key[m - 1 - k++] = key[i];
  }
  Stairs s = {malloc((k ? k : 1) * sizeof(Step)), k};
  for (int i = 0; i < k; i++) s.a[i] = a[key[m - k + i] & 0xFFFFFFFF];
  return s;
}

static void lateness(const Net *n, int c, int ridden, int *d) {
  int m = n->pmode[n->cp[c]];
  for (int i = 0; i < 5; i++) d[i] = LATE[m][i] + ridden * DRAG[m][i] / 1000 + (i - 2) * n->chead[c] / 5;
}

/* getting off at s at t as planned, with k rides left: when one is expected at B */
static int worth_off(const Plan *q, int k, int s, int t, const int *late) {
  if (t > q->drop[k * q->n->ns + s]) return INF;
  const Stairs *c = k ? &q->change[k][s] : NULL;
  int g = q->goal[s], sum = 0;
  for (int i = 0; i < 5; i++) {
    int x = t + late[i], v = g >= 0 ? x + 2 * g : INF;
    const Step *n = c ? look(c, x) : NULL;
    if (n && n->v < v) v = n->v;
    if (v >= INF) v = (x > q->tmax ? x : q->tmax) + LOST;
    sum += v / 5;
  }
  return sum;
}

static void sweep(Plan *q) {
  Net *n = q->n;
  int ns = n->ns, cap = 1024;
  q->first = grab(n->nc * sizeof(int)), q->count = grab(n->nc * sizeof(int)), q->eo = grab((n->nc + 1) * sizeof(int));
  for (int c = 0; c < n->nc; c++) {
    int p = n->cp[c], len = n->po[p + 1] - n->po[p], lo = INF, hi = -1;
    const int *ps = n->ps + n->po[p];
    q->eo[c] = q->ne;
    if (!runs(q, p)) continue;
    for (int j = 0; j < len - 1; j++) {
      int a = q->ready[(q->K - 1) * ns + ps[j]], b = q->until[q->K * ns + ps[j]];
      if (a > b) continue;
      int x = from(n, c, j, a + n->cwait[c]), y = from(n, c, j, b + n->cwait[c] + 1) - 1;
      if (x > y) continue;
      if (x < lo) lo = x;
      if (y > hi) hi = y;
    }
    if (hi < lo) continue;
    q->first[c] = lo, q->count[c] = hi - lo + 1, q->ne += q->count[c] * len;
  }
  q->eo[n->nc] = q->ne;
  q->worth = malloc(((size_t)q->ne * q->K + 1) * sizeof(int)), q->off = malloc(((size_t)q->ne * q->K + 1) * sizeof(int16_t));
  Step *tmp = malloc(cap * sizeof *tmp);
  int64_t *key = malloc(cap * sizeof *key);
#define ROOM(m) if ((m) >= cap) cap = (m) * 2, tmp = realloc(tmp, cap * sizeof *tmp), key = realloc(key, cap * sizeof *key)
  for (int k = 1; k <= q->K; k++) {
    int *worth = q->worth + (size_t)(k - 1) * q->ne;
    int16_t *off = q->off + (size_t)(k - 1) * q->ne;
    const int *ready = q->ready + (q->K - k) * ns;
    if (k > 1) { /* what a change at a stop is worth: the stairs of all stops around it, less the way there */
      const Stairs *l = q->stairs[k - 1];
      Stairs *o = q->change[k - 1] = grab(ns * sizeof *o);
      for (int s = 0; s < ns; s++) {
        if (q->drop[(k - 1) * ns + s] <= -INF || q->ready[s + q->K * ns] >= INF) continue;
        int m = 0;
        for (int x = n->xo[s]; x < n->xo[s + 1]; x++) {
          const Stairs *f = &l[n->xs[x]];
          ROOM(m + f->n);
          for (int i = 0; i < f->n; i++) tmp[m++] = (Step){f->a[i].t - n->xw[x] - q->margin, f->a[i].v + CHANGE + n->xw[x], f->a[i].e, f->a[i].k};
        }
        if (m) o[s] = stairs(tmp, m, key);
      }
    }
    for (int c = 0; c < n->nc; c++) {
      int p = n->cp[c], len = n->po[p + 1] - n->po[p];
      const int *ps = n->ps + n->po[p];
      for (int i = 0; i < q->count[c]; i++) {
        int r = q->first[c] + i, best = INF, to = -1, b = begins(n, c, r), late[5];
        int *w = worth + q->eo[c] + i * len;
        int16_t *o = off + q->eo[c] + i * len;
        for (int j = len - 1; j >= 0; j--) {
          int t = at(n, c, r, j), s = ps[j];
          w[j] = best < INF && j < len - 1 && ready[s] <= t - n->cwait[c] ? best : INF, o[j] = (int16_t)to;
          if (j) {
            lateness(n, c, t - b, late);
            int v = worth_off(q, k - 1, s, t, late);
            if (v < best) best = v, to = j;
          }
        }
      }
    }
    Stairs *o = q->stairs[k] = grab(ns * sizeof *o);
    for (int s = 0; s < ns; s++) {
      if (ready[s] > q->until[k * ns + s]) continue;
      int m = 0;
      if (k > 1) {
        const Stairs *f = &q->stairs[k - 1][s];
        ROOM(m + f->n);
        for (int i = 0; i < f->n; i++) tmp[m++] = f->a[i];
      }
      for (int x = n->so[s]; x < n->so[s + 1]; x++) {
        int p = n->sp[x], j = n->si[x], len = n->po[p + 1] - n->po[p];
        for (int c = n->pc[p]; c < n->pc[p + 1]; c++) {
          ROOM(m + q->count[c]);
          for (int i = 0; i < q->count[c]; i++) {
            int e = q->eo[c] + i * len + j;
            if (worth[e] < INF) tmp[m++] = (Step){at(n, c, q->first[c] + i, j) - n->cwait[c], worth[e], e, k};
          }
        }
      }
      if (m) o[s] = stairs(tmp, m, key);
    }
  }
  free(tmp), free(key);
}

/* ---------------------------------------------------------------- journeys */
typedef struct { int c, r, i, j, walk, e, k, sure; } Leg; /* walk: seconds on foot to its stop; e, k: the event it is boarded by, rides left then; sure: how often of 100 times it is caught */
typedef struct { Leg leg[ROUNDS + 1]; int n, worth, leave, arrive, walk, end, chance, score; } Journey;

static void where(const Plan *q, int e, int *c, int *r, int *j) {
  int a = 0, b = q->n->nc; /* the last chain that begins at or before e and has events */
  while (b - a > 1) {
    int h = (a + b) / 2;
    if (q->eo[h] <= e) a = h; else b = h;
  }
  int p = q->n->cp[a], len = q->n->po[p + 1] - q->n->po[p];
  *c = a, *r = q->first[a] + (e - q->eo[a]) / len, *j = (e - q->eo[a]) % len;
}

/* rides on from event e with k rides left, as planned, until B */
static int follow(const Plan *q, Journey *o, int e, int k, int foot) {
  Net *n = q->n;
  while (o->n < ROUNDS && k > 0) {
    Leg l;
    where(q, e, &l.c, &l.r, &l.i);
    l.j = q->off[(size_t)(k - 1) * q->ne + e], l.walk = foot, l.e = e, l.k = k;
    if (l.j <= l.i) return 0;
    o->leg[o->n++] = l;
    int s = n->ps[n->po[n->cp[l.c]] + l.j], t = at(n, l.c, l.r, l.j), g = q->goal[s];
    const Step *x = k > 1 ? look(&q->change[k - 1][s], t) : NULL;
    if (g >= 0 && (!x || t + 2 * g <= x->v)) return o->end = g, 1;
    if (!x) return 0;
    int c, r, j;
    where(q, x->e, &c, &r, &j);
    int to = n->ps[n->po[n->cp[c]] + j];
    foot = -1;
    for (int y = n->xo[s]; y < n->xo[s + 1]; y++)
      if (n->xs[y] == to) foot = n->xw[y];
    e = x->e, k = x->k;
  }
  return 0;
}

/* of 100 times, how often a vehicle is late by no more than [slack] */
static int often(const int *late, int slack) {
  static const int P[5] = {10, 30, 50, 70, 90};
  if (slack < late[0]) return slack < late[0] - 60 ? 0 : 5;
  for (int i = 1; i < 5; i++)
    if (slack < late[i]) return P[i - 1] + 20 * (slack - late[i - 1]) / (late[i] - late[i - 1]);
  int tail = late[4] + (late[4] - late[2]) + 60;
  return slack >= tail ? 100 : 90 + 10 * (slack - late[4]) / (tail - late[4]);
}

/* what is known once the rides are */
static void settle(const Plan *q, Journey *o) {
  Net *n = q->n;
  Leg *a = o->leg, *z = o->leg + o->n - 1;
  o->leave = at(n, a->c, a->r, a->i) - n->cwait[a->c] - a->walk;
  o->arrive = at(n, z->c, z->r, z->j) + o->end;
  o->walk = o->end, o->chance = 100, a->sure = 100;
  for (int i = 0; i < o->n; i++) {
    o->walk += o->leg[i].walk;
    if (!i) continue;
    Leg *x = o->leg + i - 1, *y = o->leg + i;
    int late[5], t = at(n, x->c, x->r, x->j);
    lateness(n, x->c, t - begins(n, x->c, x->r), late);
    /* until when something leaves there that is hardly worse: where the next one comes in a few minutes nothing is missed */
    int still = at(n, y->c, y->r, y->i) - y->walk, w = q->worth[(size_t)(y->k - 1) * q->ne + y->e] + CHANGE + y->walk + SOON;
    const Stairs *f = &q->change[x->k - 1][n->ps[n->po[n->cp[x->c]] + x->j]];
    for (int a = f->n - 1; a >= 0 && f->a[a].t + q->margin > still; a--)
      if (f->a[a].v <= w) still = f->a[a].t + q->margin;
    y->sure = often(late, still - t);
    o->chance = o->chance * y->sure / 100;
  }
  /* waiting at home is better than under way: a third of it counts */
  o->score = q->arrive ? o->worth - o->leave + (q->tmax - o->arrive) * 7 / 10 : o->worth - (o->leave - q->t0) * 3 / 10;
}

static int line_of(const Plan *q, const Leg *l) { return q->n->pline[q->n->cp[l->c]]; }

static int same_lines(const Plan *q, const Journey *a, const Journey *b) {
  if (a->n != b->n) return 0;
  for (int i = 0; i < a->n; i++)
    if (line_of(q, a->leg + i) != line_of(q, b->leg + i)) return 0;
  return 1;
}

static int stop_of(const Plan *q, const Leg *l, int j) { return q->n->ps[q->n->po[q->n->cp[l->c]] + j]; }

static double apart(const Plan *q, int a, int b) { return metres(q->n, a, q->n->la[b], q->n->lo[b]); }

/* the same changes at the same places, with other lines */
static int same_way(const Plan *q, const Journey *a, const Journey *b) {
  if (a->n != b->n) return 0;
  for (int i = 0; i < a->n; i++)
    if (apart(q, stop_of(q, a->leg + i, a->leg[i].i), stop_of(q, b->leg + i, b->leg[i].i)) > 260 || apart(q, stop_of(q, a->leg + i, a->leg[i].j), stop_of(q, b->leg + i, b->leg[i].j)) > 320) return 0;
  return 1;
}

/* a change onto the line one came with, or a ride that is a walk */
static int silly(const Plan *q, const Journey *o) {
  for (int i = 0; i < o->n; i++) {
    for (int k = 0; k < i; k++)
      if (line_of(q, o->leg + i) == line_of(q, o->leg + k)) return 1;
    if (apart(q, stop_of(q, o->leg + i, o->leg[i].i), stop_of(q, o->leg + i, o->leg[i].j)) < 350) return 1;
  }
  return 0;
}

/* most of b's way is on a's lines, and it is no better in anything that matters */
static int covers(const Plan *q, const Journey *a, const Journey *b) {
  int all = 0, same = 0;
  for (int i = 0; i < b->n; i++) {
    const Leg *l = b->leg + i;
    int t = at(q->n, l->c, l->r, l->j) - at(q->n, l->c, l->r, l->i), hit = 0;
    for (int k = 0; k < a->n; k++) hit |= line_of(q, a->leg + k) == line_of(q, l);
    all += t, same += hit ? t : 0;
  }
  if (same * 4 < all * 3) return 0;
  int later = q->arrive ? a->leave - b->leave : b->arrive - a->arrive; /* how much worse in time */
  return later > -300 && b->n >= a->n && b->walk > a->walk - 300 && (b->chance < a->chance + 20 || later > 900);
}

typedef struct { Journey *a; int n, cap; } Bag;

/* keeps the best of each sequence of lines */
static void keep(const Plan *q, Bag *b, const Journey *o) {
  for (int i = 0; i < b->n; i++)
    if (same_lines(q, b->a + i, o)) {
      if (o->score < b->a[i].score) b->a[i] = *o;
      return;
    }
  if (b->n == b->cap) b->a = realloc(b->a, (b->cap = b->cap ? b->cap * 2 : 64) * sizeof *b->a);
  b->a[b->n++] = *o;
}

typedef struct { int score, e, k, walk; } Start;
static int by_start(const void *a, const void *b) {
  const Start *x = a, *y = b;
  return x->score != y->score ? (x->score < y->score ? -1 : 1) : x->e != y->e ? (x->e < y->e ? -1 : 1) : x->k - y->k;
}

static int cmp_score(const Journey *x, const Journey *y) {
  if (x->score != y->score) return x->score < y->score ? -1 : 1;
  if (x->n != y->n) return x->n - y->n;
  for (int i = 0; i < x->n; i++)
    if (x->leg[i].c != y->leg[i].c) return x->leg[i].c - y->leg[i].c;
  return 0;
}
static int by_score(const void *a, const void *b) { return cmp_score(a, b); }

/* every line that can be boarded near A, with the best trip for each number of rides; then other ways to go on from the best of them */
static void collect(const Plan *q, Bag *bag) {
  Net *n = q->n;
  Start *l = NULL;
  int m = 0, cap = 0;
  for (int s = 0; s < n->ns; s++) {
    if (q->home[s] < 0) continue;
    for (int x = n->so[s]; x < n->so[s + 1]; x++) {
      int p = n->sp[x], j = n->si[x], len = n->po[p + 1] - n->po[p];
      for (int k = 1; k <= q->K; k++) {
        Start b = {INF, -1, k, q->home[s]};
        for (int c = n->pc[p]; c < n->pc[p + 1]; c++)
          for (int i = 0; i < q->count[c]; i++) {
            int e = q->eo[c] + i * len + j, v = q->worth[(size_t)(k - 1) * q->ne + e], leave = at(n, c, q->first[c] + i, j) - n->cwait[c] - b.walk;
            if (v >= INF || leave < q->t0 || (k > 1 && v == q->worth[(size_t)(k - 2) * q->ne + e])) continue;
            v += b.walk;
            v = q->arrive ? v - leave : v - (leave - q->t0) * 3 / 10;
            if (v < b.score) b.score = v, b.e = e;
          }
        if (b.e < 0) continue;
        if (m == cap) l = realloc(l, (cap = cap ? cap * 2 : 256) * sizeof *l);
        l[m++] = b;
      }
    }
  }
  if (m) qsort(l, m, sizeof *l, by_start);
  for (int i = 0; i < m && i < 400; i++) {
    Journey o = {.worth = q->worth[(size_t)(l[i].k - 1) * q->ne + l[i].e] + l[i].walk};
    if (!follow(q, &o, l[i].e, l[i].k, l[i].walk) || silly(q, &o)) continue;
    settle(q, &o);
    keep(q, bag, &o);
  }
  /* the best first rides of different lines: get off anywhere, go on with anything */
  int seen[24], ns = 0;
  for (int i = 0; i < m && ns < 24; i++) {
    int c, r, j, old = 0;
    where(q, l[i].e, &c, &r, &j);
    int p = n->cp[c], len = n->po[p + 1] - n->po[p], line = n->pline[p];
    for (int k = 0; k < ns; k++) old |= seen[k] == line;
    if (old || q->K < 2) continue;
    seen[ns++] = line;
    int bl[12], bv[12], be[12], bj[12], bw[12], nb = 0, k = q->K - 1;
    for (int to = j + 1; to < len; to++) {
      int s = n->ps[n->po[p] + to], t = at(n, c, r, to);
      if (t > q->drop[k * n->ns + s]) continue;
      for (int y = n->xo[s]; y < n->xo[s + 1]; y++) {
        int z = n->xs[y], tz = t + n->xw[y] + q->margin;
        for (int x = n->so[z]; x < n->so[z + 1]; x++) {
          int p2 = n->sp[x], j2 = n->si[x], len2 = n->po[p2 + 1] - n->po[p2], line2 = n->pline[p2];
          if (line2 == line) continue;
          for (int c2 = n->pc[p2]; c2 < n->pc[p2 + 1]; c2++) {
            if (!q->count[c2]) continue;
            int r2 = from(n, c2, j2, tz + n->cwait[c2]) - q->first[c2];
            if (r2 < 0) r2 = 0;
            for (int u = r2; u < q->count[c2] && u < r2 + 2; u++) {
              int e = q->eo[c2] + u * len2 + j2, v = q->worth[(size_t)(k - 1) * q->ne + e];
              if (v >= INF) continue;
              v += CHANGE + n->xw[y];
              int w = 0;
              while (w < nb && bl[w] != line2) w++;
              if (w == nb && nb == 12) { /* full: the worst one goes */
                for (int g = 0; g < nb; g++) if (w == nb || bv[g] > bv[w]) w = g;
                if (v >= bv[w]) continue;
              } else if (w == nb) nb++, bv[w] = INF;
              if (v < bv[w]) bl[w] = line2, bv[w] = v, be[w] = e, bj[w] = to, bw[w] = n->xw[y];
            }
          }
        }
      }
    }
    for (int w = 0; w < nb; w++) {
      Journey o = {.n = 1, .worth = bv[w] + l[i].walk};
      o.leg[0] = (Leg){c, r, j, bj[w], l[i].walk, l[i].e, q->K, 0};
      if (!follow(q, &o, be[w], k, bw[w]) || silly(q, &o)) continue;
      settle(q, &o);
      keep(q, bag, &o);
    }
  }
  free(l);
}

/* ---------------------------------------------------------------- the answer as text */
typedef struct { char *s; size_t n, cap; } Text;
static void put(Text *t, const char *f, ...) {
  va_list a;
  if (t->cap - t->n < 400) t->s = realloc(t->s, t->cap = t->cap * 2 + 4096);
  va_start(a, f);
  t->n += vsnprintf(t->s + t->n, 400, f, a);
  va_end(a);
}

/* [also]: journeys the same way with other lines; they are listed with the ride they replace */
static void write_journey(const Plan *q, Text *t, const Journey *o, const Bag *all, int me, const int *part) {
  Net *n = q->n;
  put(t, "{\"leave\":%d,\"arrive\":%d,\"walk\":%d,\"end\":%d,\"chance\":%d,\"score\":%d,\"legs\":[", o->leave, o->arrive, o->walk, o->end, o->chance, o->score);
  int t0 = o->leave;
  for (int i = 0; i < o->n; i++) {
    const Leg *l = o->leg + i;
    int dep = at(n, l->c, l->r, l->i), arr = at(n, l->c, l->r, l->j);
    put(t, "%s{\"p\":%d,\"i\":%d,\"j\":%d,\"at\":%d,\"dep\":%d,\"arr\":%d,\"walk\":%d,\"every\":%d,\"wait\":%d,\"kind\":%d,\"sure\":%d,\"also\":[", i ? "," : "", n->cp[l->c], l->i, l->j, t0 + l->walk, dep, arr, l->walk,
        n->chead[l->c], n->cwait[l->c], n->ckind[l->c], l->sure);
    int lines[16], k = 0;
    lines[k++] = line_of(q, l);
    for (int x = 0; all && x < all->n && k < 16; x++) {
      if (part[x] != me || all->a + x == o) continue;
      const Leg *y = all->a[x].leg + i;
      int old = 0;
      for (int z = 0; z < k; z++) old |= lines[z] == line_of(q, y);
      if (old) continue;
      put(t, "%s[%d,%d,%d]", k > 1 ? "," : "", n->cp[y->c], y->i, y->j);
      lines[k++] = line_of(q, y);
    }
    put(t, "]}");
    t0 = arr;
  }
  put(t, "]}");
}

/* ---------------------------------------------------------------- for the apps */
static int *around(const Net *n, double la, double lo, double r) {
  int *o = malloc(n->ns * sizeof(int));
  for (int s = 0; s < n->ns; s++) {
    double d = n->so[s + 1] > n->so[s] ? metres(n, s, la, lo) : 1e12;
    o[s] = d <= r ? walk(d) : -1;
  }
  return o;
}

/* metres to the nearest stop with a line of these modes, or -1 */
API int pt_nearest(const Net *n, double la, double lo, int modes) {
  double best = 1e12;
  for (int s = 0; s < n->ns; s++) {
    double d = metres(n, s, la, lo);
    if (d >= best) continue;
    for (int x = n->so[s]; x < n->so[s + 1]; x++)
      if (modes >> n->pmode[n->sp[x]] & 1) { best = d; break; }
  }
  return best < 1e12 ? (int)best : -1;
}

API void pt_plan_free(Plan *q) {
  if (!q) return;
  for (int k = 0; k <= ROUNDS; k++)
    for (int s = 0; s < q->n->ns; s++) {
      if (q->stairs[k]) free(q->stairs[k][s].a);
      if (q->change[k]) free(q->change[k][s].a);
    }
  for (int k = 0; k <= ROUNDS; k++) free(q->stairs[k]), free(q->change[k]);
  free(q->ready), free(q->until), free(q->drop), free(q->home), free(q->goal), free(q->first), free(q->count), free(q->eo), free(q->worth), free(q->off), free(q);
}

/* From A (stops within ra metres) to B (rb), leaving at t or, with [arrive], being there by t; [tail]: seconds after which it may still be
   there, for a plan that is only asked what happens when something goes wrong. One network may have one plan being made at a time, and
   a plan for another day ends the ones before it. [rides]: how many at most; [margin]: seconds to spare at every change. NULL when nothing goes. */
API Plan *pt_plan(Net *n, int day, double ala, double alo, double bla, double blo, double ra, double rb, int t, int arrive, int tail, int rides, int modes, int margin) {
  load(n, day);
  Plan *q = grab(sizeof *q);
  int ns = n->ns, best;
  q->n = n, q->K = rides < 1 ? 1 : rides > ROUNDS ? ROUNDS : rides, q->modes = modes, q->margin = margin, q->arrive = arrive;
  size_t all = (size_t)(q->K + 1) * ns * sizeof(int);
  q->ready = grab(all), q->until = grab(all), q->drop = grab(all);
  q->home = around(n, ala, alo, ra), q->goal = around(n, bla, blo, rb);
  /* the last way tonight: to be there before the next 04:00 */
  int night = (t < 4 * 3600 ? 4 * 3600 : DAY + 4 * 3600);
  q->last = backward(q, night);
  if (arrive) {
    int leave = backward(q, t);
    if (leave <= -INF) { pt_plan_free(q); return NULL; }
    int more = (t - leave) / 2;
    q->tmax = t + tail, q->t0 = leave - (more < 2700 ? 2700 : more > 6000 ? 6000 : more);
    if (tail) backward(q, q->tmax);
    forward(q, q->t0, &best);
  } else {
    q->t0 = t;
    forward(q, t, &best);
    if (best >= INF) { pt_plan_free(q); return NULL; }
    /* until when it is worth looking: longer for long journeys, and counted from the latest start that is as early there */
    int leave = backward(q, best), more = (best - leave) / 2;
    q->tmax = best + (more < 2700 ? 2700 : more > 6000 ? 6000 : more);
    backward(q, q->tmax);
  }
  q->first_there = best;
  sweep(q);
  return q;
}

API void pt_text_free(char *s) { free(s); }

/* {"t0", "until", "first": the earliest one can be there, "last": the latest one can leave before the night ends, "journeys": [...]}: up to
   [most] of them, best first */
API char *pt_journeys(const Plan *q, int most) {
  Bag bag = {0};
  Text t = {0};
  collect(q, &bag);
  if (bag.n) qsort(bag.a, bag.n, sizeof *bag.a, by_score);
  int *part = malloc((bag.n + 1) * sizeof(int)), pick[64], np = 0;
  if (most > 64) most = 64;
  /* the same way with other lines is one journey; far worse ones are none */
  int limit = INF;
  if (bag.n) {
    int d = (bag.a[0].arrive - bag.a[0].leave) * 45 / 100;
    limit = bag.a[0].score + (d < 1200 ? 1200 : d > 3600 ? 3600 : d);
  }
  int *head = malloc((bag.n + 1) * sizeof(int)), nh = 0;
  for (int i = 0; i < bag.n; i++) {
    part[i] = -1;
    for (int h = 0; h < nh && part[i] < 0; h++)
      if (same_way(q, bag.a + head[h], bag.a + i)) part[i] = head[h];
    int old = part[i] >= 0 || bag.a[i].score > limit;
    for (int h = 0; h < nh && !old; h++) old = covers(q, bag.a + head[h], bag.a + i);
    if (!old) part[i] = i, head[nh++] = i;
  }
  /* the best ones, but the quickest, the one with the fewest changes, the least walking and the surest always */
  int want[4] = {-1, -1, -1, -1};
  for (int h = 0; h < nh; h++) {
    const Journey *o = bag.a + head[h];
#define BETTER(k, x, y) if (want[k] < 0 || (x) < (y)) want[k] = head[h];
    BETTER(0, q->arrive ? -o->leave : o->arrive, q->arrive ? -bag.a[want[0]].leave : bag.a[want[0]].arrive)
    BETTER(1, o->n, bag.a[want[1]].n)
    BETTER(2, o->walk, bag.a[want[2]].walk)
    BETTER(3, -o->chance, -bag.a[want[3]].chance)
  }
  for (int h = 0; h < nh && np < most; h++) {
    int must = 0, left = 0;
    for (int k = 0; k < 4; k++) {
      int first = want[k] >= head[h];
      for (int j = 0; j < k; j++) first &= want[j] != want[k];
      left += first, must |= want[k] == head[h];
    }
    if (must || np + left < most) pick[np++] = head[h];
  }
  put(&t, "{\"t0\":%d,\"until\":%d,\"first\":%d,\"last\":%d,\"events\":%d,\"journeys\":[", q->t0, q->tmax, q->first_there, q->last <= -INF ? -1 : q->last, q->ne);
  for (int i = 0; i < np; i++) {
    if (i) put(&t, ",");
    write_journey(q, &t, bag.a + pick[i], &bag, pick[i], part);
  }
  put(&t, "]}");
  free(bag.a), free(part), free(head);
  return t.s;
}

typedef struct { int dep, e, foot, s; Journey o; } Board;
static int by_dep(const void *a, const void *b) {
  const Board *x = a, *y = b;
  return x->dep != y->dep ? (x->dep < y->dep ? -1 : 1) : x->e != y->e ? (x->e < y->e ? -1 : 1) : x->foot - y->foot;
}

/* Standing at stop s after [taken] rides: the departures around it between t and until that lead to B, each with its journey, by time.
   What to take when one is early, and what when the planned one is gone. Left out is what is no use: something that leaves no sooner is
   there no later with no more rides; but never a ride of pattern [line]'s line. */
API char *pt_board(const Plan *q, int s, int taken, int t, int until, int line) {
  Net *n = q->n;
  int k = q->K - taken, m = 0, cap = 0;
  Board *l = NULL;
  Text out = {0};
  if (k > 0 && s >= 0 && s < n->ns)
    for (int y = n->xo[s]; y < n->xo[s + 1]; y++) {
      int z = n->xs[y], foot = n->xw[y];
      for (int x = n->so[z]; x < n->so[z + 1]; x++) {
        int p = n->sp[x], j = n->si[x], len = n->po[p + 1] - n->po[p];
        for (int c = n->pc[p]; c < n->pc[p + 1]; c++) {
          int even = 0;
          for (int i = 0; i < q->count[c]; i++) {
            int e = q->eo[c] + i * len + j, v = q->worth[(size_t)(k - 1) * q->ne + e], dep = at(n, c, q->first[c] + i, j);
            if (v >= INF || dep - n->cwait[c] - foot < t || dep > until) continue;
            if (n->cstep[c] && even++ % 4) continue; /* one that comes every few minutes: about each of them once */
            int w = 0; /* the same vehicle from another stop: where the walk is shortest */
            while (w < m && !(l[w].o.leg[0].c == c && l[w].o.leg[0].r == q->first[c] + i)) w++;
            if (w < m && l[w].foot <= foot) continue;
            Board b = {dep, e, foot, z, {.worth = v + foot}};
            if (!follow(q, &b.o, e, k, foot) || silly(q, &b.o)) continue;
            settle(q, &b.o);
            if (w == m) {
              if (m == cap) l = realloc(l, (cap = cap ? cap * 2 : 64) * sizeof *l);
              m++;
            }
            l[w] = b;
          }
        }
      }
    }
  if (m) qsort(l, m, sizeof *l, by_dep);
  put(&out, "[");
  for (int i = 0, any = 0; i < m; i++) {
    int no = 0;
    const Journey *a = &l[i].o;
    for (int k = 0; k < m && !no && line_of(q, a->leg) != n->pline[line]; k++) {
      const Journey *b = &l[k].o;
      if (k == i || l[k].dep < l[i].dep || b->arrive > a->arrive || b->n > a->n) continue;
      no = k < i || l[k].dep > l[i].dep || b->arrive < a->arrive || b->n < a->n;
    }
    if (no) continue;
    if (any++) put(&out, ",");
    write_journey(q, &out, a, NULL, 0, NULL);
  }
  put(&out, "]");
  free(l);
  return out.s;
}
