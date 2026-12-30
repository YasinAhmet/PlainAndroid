/* The heavy parts of Plain Maps: reading OpenStreetMap extracts, cutting the map into cells, following streets and
 * drawing tiles. Plain C with a flat interface for ctypes (see native.py). Everything else is Python.
 *
 * Cells are the ones of the Android app (MapData.kt): three levels of detail, each cut into web-mercator tiles of
 * zoom 9, 12 and 14, with varint-packed features sorted by kind. */
#include <cairo.h>
#include <math.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

#define API __attribute__((visibility("default")))

static void *grow(void *p, size_t bytes) {
    void *r = realloc(p, bytes ? bytes : 1);
    if (!r) abort();
    return r;
}

/* ---------------------------------------------------------------- buffers and varints */
typedef struct { uint8_t *p; size_t n, cap; } Buf;

static void need(Buf *b, size_t k) {
    if (b->n + k > b->cap) { b->cap = (b->n + k) * 2 + 64; b->p = grow(b->p, b->cap); }
}
static void put(Buf *b, const void *d, size_t k) { need(b, k); if (k) memcpy(b->p + b->n, d, k); b->n += k; }
static void u8(Buf *b, int v) { need(b, 1); b->p[b->n++] = (uint8_t)v; }
static void uv(Buf *b, uint64_t v) {
    need(b, 10);
    while (v > 0x7F) { b->p[b->n++] = (uint8_t)(v | 0x80); v >>= 7; }
    b->p[b->n++] = (uint8_t)v;
}
static void sv(Buf *b, int64_t v) { uv(b, ((uint64_t)v << 1) ^ (uint64_t)(v >> 63)); }

/* a reader that stops at its end instead of running past it: [bad] marks damaged data */
typedef struct { const uint8_t *p, *end; int bad; } In;

static uint64_t ruv(In *r) {
    uint64_t v = 0;
    for (int s = 0; s < 64; s += 7) {
        if (r->p >= r->end) { r->bad = 1; return 0; }
        uint8_t x = *r->p++;
        v |= (uint64_t)(x & 0x7F) << s;
        if (!(x & 0x80)) return v;
    }
    r->bad = 1;
    return 0;
}
static int64_t rsv(In *r) { uint64_t v = ruv(r); return (int64_t)(v >> 1) ^ -(int64_t)(v & 1); }
static In sub(In *r) {
    uint64_t n = ruv(r);
    if (n > (uint64_t)(r->end - r->p)) { r->bad = 1; n = 0; }
    In s = { r->p, r->p + n, r->bad };
    r->p += n;
    return s;
}
static void skip(In *r, int wire) {
    uint64_t k = 0;
    if (wire == 0) { ruv(r); return; }
    if (wire == 2) k = ruv(r);
    else if (wire == 1) k = 8;
    else if (wire == 5) k = 4;
    else r->bad = 1;
    if (r->bad || k > (uint64_t)(r->end - r->p)) { r->bad = 1; r->p = r->end; return; }
    r->p += k;
}
/* the next field; 0 at the end */
static int field(In *r, int *wire) {
    if (r->bad || r->p >= r->end) return 0;
    uint64_t k = ruv(r);
    *wire = (int)(k & 7);
    return (int)(k >> 3);
}

/* ---------------------------------------------------------------- geometry */
static double merc_x(double lon) { return (lon + 180.0) / 360.0; }
static double merc_y(double lat) {
    if (lat > 85.05112878) lat = 85.05112878;
    if (lat < -85.05112878) lat = -85.05112878;
    double s = sin(lat * M_PI / 180.0);
    return 0.5 - log((1 + s) / (1 - s)) / (4 * M_PI);
}

typedef struct { double *xy; int n; } Pts;          /* n points, x,y pairs */
typedef struct { Pts *v; int n, cap; } Parts;

static void parts_add(Parts *ps, const double *xy, int n) {
    if (ps->n == ps->cap) { ps->cap = ps->cap * 2 + 4; ps->v = grow(ps->v, ps->cap * sizeof(Pts)); }
    double *c = grow(NULL, (size_t)n * 16);
    memcpy(c, xy, (size_t)n * 16);
    ps->v[ps->n++] = (Pts){ c, n };
}
static void parts_free(Parts *ps) {
    for (int i = 0; i < ps->n; i++) free(ps->v[i].xy);
    free(ps->v);
    *ps = (Parts){ 0 };
}
static void bounds(const double *xy, int n, double *b) {
    b[0] = b[1] = INFINITY; b[2] = b[3] = -INFINITY;
    for (int i = 0; i < n; i++) {
        double x = xy[2 * i], y = xy[2 * i + 1];
        if (x < b[0]) b[0] = x;
        if (y < b[1]) b[1] = y;
        if (x > b[2]) b[2] = x;
        if (y > b[3]) b[3] = y;
    }
}

/* Douglas-Peucker; keeps both ends. Returns the number of points written to [out] (room for n). */
API int pm_simplify(const double *xy, int n, double tol, double *out) {
    if (n <= 2 || tol <= 0) { memcpy(out, xy, (size_t)n * 16); return n; }
    uint8_t *keep = calloc((size_t)n, 1);
    int *st = grow(NULL, (size_t)(2 * n + 4) * sizeof(int)), sp = 0, m = 0;
    keep[0] = keep[n - 1] = 1;
    st[sp++] = 0; st[sp++] = n - 1;
    double t2 = tol * tol;
    while (sp > 0) {
        int b = st[--sp], a = st[--sp], bi = -1;
        if (b <= a + 1) continue;
        double ax = xy[2 * a], ay = xy[2 * a + 1], dx = xy[2 * b] - ax, dy = xy[2 * b + 1] - ay, l2 = dx * dx + dy * dy, best = -1;
        for (int i = a + 1; i < b; i++) {
            double px = xy[2 * i] - ax, py = xy[2 * i + 1] - ay;
            if (l2 > 0) {
                double t = (px * dx + py * dy) / l2;
                t = t < 0 ? 0 : t > 1 ? 1 : t;
                px -= t * dx; py -= t * dy;
            }
            double d = px * px + py * py;
            if (d > best) { best = d; bi = i; }
        }
        if (best > t2) { keep[bi] = 1; st[sp++] = a; st[sp++] = bi; st[sp++] = bi; st[sp++] = b; }
    }
    for (int i = 0; i < n; i++) if (keep[i]) { out[2 * m] = xy[2 * i]; out[2 * m + 1] = xy[2 * i + 1]; m++; }
    free(keep); free(st);
    return m;
}

static double ring_area(const double *xy, int n) {
    double s = 0;
    for (int i = 0; i < n; i++) { int j = (i + 1) % n; s += xy[2 * i] * xy[2 * j + 1] - xy[2 * j] * xy[2 * i + 1]; }
    return s / 2;
}

/* the pieces of a line inside r = x0,y0,x1,y1 (Liang-Barsky per segment, joined where continuous) */
static void clip_line(const double *xy, int n, const double *r, Parts *out) {
    double *cur = grow(NULL, (size_t)(n + 1) * 16);
    int m = 0;
    for (int i = 0; i + 1 < n; i++) {
        double ax = xy[2 * i], ay = xy[2 * i + 1], dx = xy[2 * i + 2] - ax, dy = xy[2 * i + 3] - ay, t0 = 0, t1 = 1;
        double p[4] = { -dx, dx, -dy, dy }, q[4] = { ax - r[0], r[2] - ax, ay - r[1], r[3] - ay };
        int ok = 1;
        for (int k = 0; k < 4 && ok; k++) {
            if (p[k] == 0) { if (q[k] < 0) ok = 0; continue; }
            double t = q[k] / p[k];
            if (p[k] < 0) { if (t > t1) ok = 0; else if (t > t0) t0 = t; }
            else { if (t < t0) ok = 0; else if (t < t1) t1 = t; }
        }
        if (!ok) { if (m >= 2) parts_add(out, cur, m); m = 0; continue; }
        if (!(m > 0 && t0 == 0)) {
            if (m >= 2) parts_add(out, cur, m);
            cur[0] = ax + t0 * dx; cur[1] = ay + t0 * dy; m = 1;
        }
        cur[2 * m] = ax + t1 * dx; cur[2 * m + 1] = ay + t1 * dy; m++;
        if (t1 < 1) { if (m >= 2) parts_add(out, cur, m); m = 0; }
    }
    if (m >= 2) parts_add(out, cur, m);
    free(cur);
}

/* Sutherland-Hodgman: the ring inside r, added to [out] unless nothing is left */
static void clip_ring(const double *xy, int n, const double *r, Parts *out) {
    double b[4];
    bounds(xy, n, b);
    if (b[2] < r[0] || b[0] > r[2] || b[3] < r[1] || b[1] > r[3]) return;
    if (b[0] >= r[0] && b[2] <= r[2] && b[1] >= r[1] && b[3] <= r[3]) { parts_add(out, xy, n); return; }
    double *p = grow(NULL, (size_t)n * 16);
    memcpy(p, xy, (size_t)n * 16);
    for (int side = 0; side < 4 && n > 0; side++) {
        double *o = grow(NULL, (size_t)(2 * n + 2) * 16);
        int ax = side & 1, hi = side >> 1, m = 0;       /* axis, and upper or lower limit */
        double lim = r[ax + 2 * hi];
        double px = p[2 * n - 2], py = p[2 * n - 1];
        #define INSIDE(x, y) (hi ? ((ax ? (y) : (x)) <= lim) : ((ax ? (y) : (x)) >= lim))
        int pin = INSIDE(px, py);
        for (int i = 0; i < n; i++) {
            double cx = p[2 * i], cy = p[2 * i + 1];
            int cin = INSIDE(cx, cy);
            if (cin != pin) {
                double t = ax ? (lim - py) / (cy - py) : (lim - px) / (cx - px);
                o[2 * m] = ax ? px + t * (cx - px) : lim; o[2 * m + 1] = ax ? lim : py + t * (cy - py); m++;
            }
            if (cin) { o[2 * m] = cx; o[2 * m + 1] = cy; m++; }
            px = cx; py = cy; pin = cin;
        }
        free(p); p = o; n = m;
    }
    if (n >= 3) parts_add(out, p, n);
    free(p);
}

/* For Python: clips a line (ring = 0) or a ring; returns a handle to read the parts from. */
API void *pm_clip(const double *xy, int n, const double *r, int ring) {
    Parts *ps = calloc(1, sizeof *ps);
    if (ring) clip_ring(xy, n, r, ps); else clip_line(xy, n, r, ps);
    return ps;
}
API int pm_clip_count(void *h) { return ((Parts *)h)->n; }
API int pm_clip_part(void *h, int i, const double **xy) { Pts p = ((Parts *)h)->v[i]; *xy = p.xy; return p.n; }
API void pm_clip_free(void *h) { parts_free(h); free(h); }

/* ---------------------------------------------------------------- map cells */
static const int LZ[3] = { 9, 12, 14 };
static const double TOL[3] = { 0.7 / (256.0 * 1024), 0.7 / (256.0 * 8192), 0.7 / (256.0 * 262144) };
static const double MIN_PX[3] = { 6.0 / (256.0 * 1024), 4.0 / (256.0 * 8192), 0 };
#define UNITS 65536.0
#define PAD (1.0 / 64)
enum { F_NAME = 1, F_POLY = 2, F_COLOR = 4, F_REF = 8, F_POINT = 16 };

typedef struct { int32_t x, y; uint8_t lvl, kind; uint32_t len; uint64_t off; } Rec;
typedef struct { Buf b, cell; Rec *r; size_t n, cap, at; } Pieces;
typedef struct { Pieces *pc; int kind, lvl, poly, has_color, has_ref; uint32_t color; uint64_t ref; const char *name; } Head;

API void *pm_pieces(void) { return calloc(1, sizeof(Pieces)); }
API void pm_pieces_free(void *h) { Pieces *p = h; free(p->b.p); free(p->cell.p); free(p->r); free(p); }

static void piece_begin(const Head *h, int cx, int cy, int point) {
    Pieces *p = h->pc;
    if (p->n == p->cap) { p->cap = p->cap * 2 + 4096; p->r = grow(p->r, p->cap * sizeof(Rec)); }
    p->r[p->n++] = (Rec){ cx, cy, (uint8_t)h->lvl, (uint8_t)h->kind, 0, p->b.n };
    int nm = h->name && *h->name;
    u8(&p->b, h->kind);
    u8(&p->b, (nm ? F_NAME : 0) | (h->poly ? F_POLY : 0) | (h->has_color ? F_COLOR : 0) | (h->has_ref ? F_REF : 0) | (point ? F_POINT : 0));
    if (nm) { size_t k = strlen(h->name); uv(&p->b, k); put(&p->b, h->name, k); }
    if (h->has_color) { uint8_t c[4] = { h->color >> 24, h->color >> 16, h->color >> 8, h->color }; put(&p->b, c, 4); }
    if (h->has_ref) uv(&p->b, h->ref);
}
static void piece_pts(Pieces *p, const double *xy, int n, int z, int cx, int cy) {
    int64_t px = 0, py = 0;
    double k = (double)(1 << z);
    uv(&p->b, (uint64_t)n);
    for (int i = 0; i < n; i++) {
        int64_t x = llround((xy[2 * i] * k - cx) * UNITS), y = llround((xy[2 * i + 1] * k - cy) * UNITS);
        sv(&p->b, x - px); sv(&p->b, y - py);
        px = x; py = y;
    }
}
static void piece_end(Pieces *p) { Rec *r = &p->r[p->n - 1]; r->len = (uint32_t)(p->b.n - r->off); }

/* cuts lines or rings into the cells of the level's grid, quarter by quarter */
static void split(const Head *h, const Parts *in, int cz, int cx, int cy) {
    int z = LZ[h->lvl];
    if (cz == z) {
        if (h->poly) {
            piece_begin(h, cx, cy, 0);
            uv(&h->pc->b, (uint64_t)in->n);
            for (int i = 0; i < in->n; i++) piece_pts(h->pc, in->v[i].xy, in->v[i].n, z, cx, cy);
            piece_end(h->pc);
        } else for (int i = 0; i < in->n; i++) {
            piece_begin(h, cx, cy, 0);
            piece_pts(h->pc, in->v[i].xy, in->v[i].n, z, cx, cy);
            piece_end(h->pc);
        }
        return;
    }
    double n = (double)(1 << (cz + 1)), pad = (h->poly ? PAD / 4 : PAD) / (1 << z);
    for (int q = 0; q < 4; q++) {
        int x = cx * 2 + (q & 1), y = cy * 2 + (q >> 1);
        double r[4] = { x / n - pad, y / n - pad, (x + 1) / n + pad, (y + 1) / n + pad };
        Parts kids = { 0 };
        for (int i = 0; i < in->n; i++) (h->poly ? clip_ring : clip_line)(in->v[i].xy, in->v[i].n, r, &kids);
        if (kids.n) split(h, &kids, cz + 1, x, y);
        parts_free(&kids);
    }
}
static void cut(const Head *h, const Parts *ps) {
    double b[4] = { INFINITY, INFINITY, -INFINITY, -INFINITY };
    for (int i = 0; i < ps->n; i++) {
        double c[4];
        bounds(ps->v[i].xy, ps->v[i].n, c);
        b[0] = fmin(b[0], c[0]); b[1] = fmin(b[1], c[1]); b[2] = fmax(b[2], c[2]); b[3] = fmax(b[3], c[3]);
    }
    if (!(b[0] >= 0 && b[1] >= 0 && b[2] < 1 && b[3] < 1)) return; /* not on the map (or NaN) */
    int z = 0;
    while (z < LZ[h->lvl]) { /* the deepest cell that holds all of it */
        double n = (double)(1 << (z + 1));
        if (floor(b[0] * n) != floor(b[2] * n) || floor(b[1] * n) != floor(b[3] * n)) break;
        z++;
    }
    split(h, ps, z, (int)floor(b[0] * (1 << z)), (int)floor(b[1] * (1 << z)));
}

/* Points come as lon,lat. [color] and [ref] below 0 mean none. */
API void pm_line(void *pc, int kind, const double *ll, int n, int min_lvl, const char *name, int64_t color) {
    if (n < 2) return;
    double *m = grow(NULL, (size_t)n * 16), *s = grow(NULL, (size_t)n * 16);
    for (int i = 0; i < n; i++) { m[2 * i] = merc_x(ll[2 * i]); m[2 * i + 1] = merc_y(ll[2 * i + 1]); }
    for (int lvl = min_lvl; lvl < 3; lvl++) {
        int k = pm_simplify(m, n, TOL[lvl], s);
        Head h = { pc, kind, lvl, 0, color >= 0, 0, (uint32_t)color, 0, lvl == 2 ? name : NULL };
        Parts ps = { 0 };
        parts_add(&ps, s, k);
        cut(&h, &ps);
        parts_free(&ps);
    }
    free(m); free(s);
}
/* [cnt]: points per ring, the rings one after another in [ll] */
API void pm_polygon(void *pc, int kind, const double *ll, const int *cnt, int rings, int min_lvl) {
    for (int lvl = min_lvl; lvl < 3; lvl++) {
        Parts ps = { 0 };
        const double *p = ll;
        for (int r = 0; r < rings; p += 2 * cnt[r], r++) {
            int n = cnt[r];
            double *m = grow(NULL, (size_t)n * 16), *s = grow(NULL, (size_t)n * 16);
            for (int i = 0; i < n; i++) { m[2 * i] = merc_x(p[2 * i]); m[2 * i + 1] = merc_y(p[2 * i + 1]); }
            int k = pm_simplify(m, n, TOL[lvl], s);
            if (k >= 4 && fabs(ring_area(s, k)) >= MIN_PX[lvl] * MIN_PX[lvl]) parts_add(&ps, s, k);
            free(m); free(s);
        }
        Head h = { pc, kind, lvl, 1, 0, 0, 0, 0, NULL };
        if (ps.n) cut(&h, &ps);
        parts_free(&ps);
    }
}
API void pm_point(void *pc, int kind, double lon, double lat, int min_lvl, const char *name, int64_t color, int64_t ref) {
    double p[2] = { merc_x(lon), merc_y(lat) };
    if (!(p[0] >= 0 && p[0] < 1 && p[1] >= 0 && p[1] < 1)) return;
    for (int lvl = min_lvl; lvl < 3; lvl++) {
        int z = LZ[lvl], cx = (int)(p[0] * (1 << z)), cy = (int)(p[1] * (1 << z));
        Head h = { pc, kind, lvl, 0, color >= 0, ref >= 0, (uint32_t)color, (uint64_t)ref, name };
        piece_begin(&h, cx, cy, 1);
        sv(&h.pc->b, llround((p[0] * (1 << z) - cx) * UNITS)); sv(&h.pc->b, llround((p[1] * (1 << z) - cy) * UNITS));
        piece_end(h.pc);
    }
}
static int rec_cmp(const void *a, const void *b) {
    const Rec *p = a, *q = b;
    #define CMP(f) if (p->f != q->f) return p->f < q->f ? -1 : 1
    CMP(lvl); CMP(x); CMP(y); CMP(kind); CMP(off);
    return 0;
}
/* The next finished cell (level, x, y): its bytes, or 0 after the last. Sorts on the first call. */
API size_t pm_next_cell(void *h, int *lxy, const uint8_t **data) {
    Pieces *p = h;
    if (p->at == 0) qsort(p->r, p->n, sizeof(Rec), rec_cmp);
    if (p->at >= p->n) return 0;
    Rec f = p->r[p->at];
    p->cell.n = 0;
    for (; p->at < p->n; p->at++) {
        Rec *r = &p->r[p->at];
        if (r->lvl != f.lvl || r->x != f.x || r->y != f.y) break;
        put(&p->cell, p->b.p + r->off, r->len);
    }
    lxy[0] = f.lvl; lxy[1] = f.x; lxy[2] = f.y;
    *data = p->cell.p;
    return p->cell.n;
}

/* ---------------------------------------------------------------- OpenStreetMap extracts (.osm.pbf blocks) */
typedef struct {
    int64_t *id; int32_t *lat, *lon; size_t n, cap; int sorted;
    int64_t *ways; size_t nways; int *wn; size_t *woff;     /* wanted member ways: points and where they start */
    double *geo; size_t geo_n, geo_cap;
    int64_t *mem; size_t nmem;                              /* member nodes: always handed out */
    double area[4];
    size_t hint;
    Buf out;
} Osm;

API void *pm_osm(void) { Osm *o = calloc(1, sizeof *o); o->sorted = 1; return o; }
API void pm_osm_free(void *h) {
    Osm *o = h;
    free(o->id); free(o->lat); free(o->lon); free(o->ways); free(o->wn); free(o->woff); free(o->geo); free(o->mem); free(o->out.p); free(o);
}
static int cmp64(const void *a, const void *b) { int64_t x = *(const int64_t *)a, y = *(const int64_t *)b; return x < y ? -1 : x > y; }
static int64_t *sorted_ids(const int64_t *v, size_t n, size_t *m) {
    int64_t *a = grow(NULL, n * 8);
    if (n) memcpy(a, v, n * 8);
    qsort(a, n, 8, cmp64);
    *m = 0;
    for (size_t i = 0; i < n; i++) if (!i || a[i] != a[i - 1]) a[(*m)++] = a[i];
    return a;
}
static int64_t find(const int64_t *a, size_t n, int64_t v) {
    size_t lo = 0, hi = n;
    while (lo < hi) { size_t m = (lo + hi) / 2; if (a[m] < v) lo = m + 1; else hi = m; }
    return lo < n && a[lo] == v ? (int64_t)lo : -1;
}
/* nodes of a way usually have neighbouring numbers: search outwards from the last hit */
static int64_t find_node(Osm *o, int64_t v) {
    if (!o->n) return -1;
    size_t lo = o->hint < o->n ? o->hint : 0, hi = lo, step = 1;
    if (o->id[lo] <= v) {
        while (hi < o->n && o->id[hi] <= v) { lo = hi; hi += step; step *= 2; }
        if (hi > o->n) hi = o->n;
    } else {
        while (lo > 0 && o->id[lo] > v) { hi = lo; lo = lo > step ? lo - step : 0; step *= 2; }
    }
    int64_t i = find(o->id + lo, hi - lo, v);
    if (i < 0) return -1;
    return (int64_t)(o->hint = lo + (size_t)i);
}
API void pm_osm_want(void *h, const int64_t *ways, size_t nw, const int64_t *nodes, size_t nn) {
    Osm *o = h;
    o->ways = sorted_ids(ways, nw, &o->nways);
    o->mem = sorted_ids(nodes, nn, &o->nmem);
    o->wn = calloc(o->nways + 1, sizeof(int));
    o->woff = calloc(o->nways + 1, sizeof(size_t));
}
API void pm_osm_area(void *h, double w, double s, double e, double n) { Osm *o = h; o->area[0] = w; o->area[1] = s; o->area[2] = e; o->area[3] = n; }
API int pm_osm_way(void *h, int64_t id, const double **ll) {
    Osm *o = h;
    int64_t i = find(o->ways, o->nways, id);
    if (i < 0 || !o->wn[i]) return 0;
    *ll = o->geo + o->woff[i];
    return o->wn[i];
}
API int pm_osm_node(void *h, int64_t id, double *ll) {
    Osm *o = h;
    int64_t i = find_node(o, id);
    if (i < 0) return 0;
    ll[0] = o->lon[i] / 1e7; ll[1] = o->lat[i] / 1e7;
    return 1;
}
API size_t pm_osm_out(void *h, const uint8_t **p) { Osm *o = h; *p = o->out.p; return o->out.n; }

typedef struct { const uint8_t *p; uint32_t n; } Str;

/* What a block holds: 1 nodes, 2 ways, 4 relations; -1 when it is damaged. */
API int pm_osm_kind(const uint8_t *d, size_t n) {
    In r = { d, d + n, 0 };
    int w, f, k = 0;
    while ((f = field(&r, &w))) {
        if (f != 2 || w != 2) { skip(&r, w); continue; }
        In g = sub(&r);
        int gf, gw;
        while ((gf = field(&g, &gw))) { k |= gf <= 2 ? 1 : gf == 3 ? 2 : gf == 4 ? 4 : 0; skip(&g, gw); }
    }
    return r.bad ? -1 : k;
}

/* One element for Python: type, tag bytes, id, points or members, role bytes; then "key\0value\0…" (and roles). */
typedef struct { uint8_t type, pad[3]; uint32_t tags; int64_t id; uint32_t n, roles; } El;

static void el_tags(Buf *b, const Str *st, int ns, const uint32_t *kv, int n) {
    for (int i = 0; i < 2 * n; i++) { Str s = kv[i] < (uint32_t)ns ? st[kv[i]] : (Str){ 0 }; put(b, s.p, s.n); u8(b, 0); }
}
static void el_align(Buf *b) { while (b->n % 8) u8(b, 0); }

static const char *KEYS[] = { "highway", "railway", "natural", "landuse", "leisure", "shop", "amenity", "tourism", "healthcare", "place", "public_transport" };

/* Reads a block. rels = 1: hands out its routes and multipolygons. rels = 0: keeps its nodes, and hands out the
 * tagged nodes and the ways the map may use inside the area. Returns -1 when the block is damaged. */
API int pm_osm_block(void *h, const uint8_t *d, size_t len, int rels) {
    Osm *o = h;
    o->out.n = 0;
    In r = { d, d + len, 0 };
    In groups[64];
    int ng = 0, w, f, ns = 0, cap = 0, bad = 0;
    Str *st = NULL;
    uint8_t *mark = NULL;
    int64_t gran = 100, lat0 = 0, lon0 = 0;
    while ((f = field(&r, &w))) {
        if (f == 1 && w == 2) {
            In s = sub(&r);
            int sf, sw;
            while ((sf = field(&s, &sw))) {
                if (sf != 1) { skip(&s, sw); continue; }
                In t = sub(&s);
                if (ns == cap) { cap = cap * 2 + 1024; st = grow(st, (size_t)cap * sizeof(Str)); }
                st[ns++] = (Str){ t.p, (uint32_t)(t.end - t.p) };
            }
            bad |= s.bad;
        } else if (f == 2 && w == 2 && ng < 64) groups[ng++] = sub(&r);
        else if (f == 17) gran = (int64_t)ruv(&r);
        else if (f == 19) lat0 = (int64_t)ruv(&r);
        else if (f == 20) lon0 = (int64_t)ruv(&r);
        else skip(&r, w);
    }
    mark = calloc((size_t)ns + 1, 1);
    for (int i = 0; i < ns; i++) for (size_t k = 0; k < sizeof KEYS / sizeof *KEYS; k++)
        if (st[i].n == strlen(KEYS[k]) && !memcmp(st[i].p, KEYS[k], st[i].n)) mark[i] = 1;
    #define MARKED(i) ((i) < (uint32_t)ns && mark[i])
    #define IS(i, s) ((i) < (uint32_t)ns && st[i].n == sizeof(s) - 1 && !memcmp(st[i].p, s, sizeof(s) - 1))
    uint32_t *kv = NULL;
    int kvcap = 0;
    #define KV(i) do { if (2 * (i) + 2 > kvcap) { kvcap = 2 * (i) + 64; kv = grow(kv, (size_t)kvcap * 4); } } while (0)
    double *geo = NULL;
    int geocap = 0;

    for (int gi = 0; gi < ng && !bad; gi++) {
        In g = groups[gi];
        while ((f = field(&g, &w))) {
            if (w != 2 || (rels ? f != 4 : f < 1 || f > 3)) { skip(&g, w); continue; }
            In e = sub(&g);
            int ef, ew;
            if (f == 2) { /* dense nodes */
                In ids = { 0 }, la = { 0 }, lo = { 0 }, tg = { 0 };
                while ((ef = field(&e, &ew))) {
                    if (ef == 1) ids = sub(&e); else if (ef == 8) la = sub(&e); else if (ef == 9) lo = sub(&e); else if (ef == 10) tg = sub(&e);
                    else skip(&e, ew);
                }
                int64_t id = 0, lat = 0, lon = 0;
                while (ids.p < ids.end) {
                    id += rsv(&ids); lat += rsv(&la); lon += rsv(&lo);
                    if (ids.bad || la.bad || lo.bad) { bad = 1; break; }
                    if (o->n == o->cap) {
                        o->cap = o->cap * 2 + (1 << 20);
                        o->id = grow(o->id, o->cap * 8); o->lat = grow(o->lat, o->cap * 4); o->lon = grow(o->lon, o->cap * 4);
                    }
                    if (o->n && id <= o->id[o->n - 1]) o->sorted = 0;
                    double dla = 1e-9 * (double)(lat0 + gran * lat), dlo = 1e-9 * (double)(lon0 + gran * lon);
                    o->id[o->n] = id; o->lat[o->n] = (int32_t)lround(dla * 1e7); o->lon[o->n] = (int32_t)lround(dlo * 1e7); o->n++;
                    int n = 0, use = 0;
                    while (tg.p < tg.end) {
                        uint32_t k = (uint32_t)ruv(&tg);
                        if (!k) break;
                        KV(n);
                        kv[2 * n] = k; kv[2 * n + 1] = (uint32_t)ruv(&tg);
                        use |= MARKED(k); n++;
                    }
                    if (n && use) use = dlo >= o->area[0] && dla >= o->area[1] && dlo <= o->area[2] && dla <= o->area[3];
                    if (n && (use || find(o->mem, o->nmem, id) >= 0)) {
                        El x = { 'n', { 0 }, 0, id, 1, 0 };
                        size_t at = o->out.n;
                        put(&o->out, &x, sizeof x);
                        el_tags(&o->out, st, ns, kv, n);
                        ((El *)(o->out.p + at))->tags = (uint32_t)(o->out.n - at - sizeof x);
                        el_align(&o->out);
                        double p[2] = { dlo, dla };
                        put(&o->out, p, 16);
                    }
                }
                continue;
            }
            if (f == 1) continue; /* single nodes: no extract we use writes them */
            int64_t id = 0;
            int nk = 0, nv = 0, use = 0;
            In refs = { 0 }, roles = { 0 }, types = { 0 };
            while ((ef = field(&e, &ew))) {
                if (ef == 1 && ew == 0) id = (int64_t)ruv(&e);
                else if (ef == 2 && ew == 2) { In k = sub(&e); while (k.p < k.end) { KV(nk); kv[2 * nk] = (uint32_t)ruv(&k); use |= MARKED(kv[2 * nk]); nk++; } }
                else if (ef == 3 && ew == 2) { In v = sub(&e); while (v.p < v.end) { KV(nv); kv[2 * nv + 1] = (uint32_t)ruv(&v); nv++; } }
                else if (ef == 8 && ew == 2) { if (f == 3) refs = sub(&e); else roles = sub(&e); }
                else if (ef == 9 && ew == 2 && f == 4) refs = sub(&e);
                else if (ef == 10 && ew == 2 && f == 4) types = sub(&e);
                else skip(&e, ew);
            }
            if (e.bad || nk != nv) { bad = 1; break; }
            El x = { f == 3 ? 'w' : 'r', { 0 }, 0, id, 0, 0 };
            if (f == 3) {
                int64_t mi = find(o->ways, o->nways, id), ref = 0;
                if (mi < 0 && !use) continue;
                int n = 0;
                while (refs.p < refs.end) {
                    ref += rsv(&refs);
                    int64_t i = find_node(o, ref);
                    if (i < 0) continue; /* outside the extract */
                    if (2 * n + 2 > geocap) { geocap = geocap * 2 + 256; geo = grow(geo, (size_t)geocap * 8); }
                    geo[2 * n] = o->lon[i] / 1e7; geo[2 * n + 1] = o->lat[i] / 1e7; n++;
                }
                if (n < 2) continue;
                if (mi >= 0) {
                    if (o->geo_n + (size_t)n * 2 > o->geo_cap) { o->geo_cap = (o->geo_n + (size_t)n * 2) * 2; o->geo = grow(o->geo, o->geo_cap * 8); }
                    memcpy(o->geo + o->geo_n, geo, (size_t)n * 16);
                    o->woff[mi] = o->geo_n; o->wn[mi] = n; o->geo_n += (size_t)n * 2;
                }
                if (!use) continue;
                double b[4];
                bounds(geo, n, b);
                if (b[2] < o->area[0] || b[0] > o->area[2] || b[3] < o->area[1] || b[1] > o->area[3]) continue;
                x.n = (uint32_t)n;
                size_t at = o->out.n;
                put(&o->out, &x, sizeof x);
                el_tags(&o->out, st, ns, kv, nk);
                ((El *)(o->out.p + at))->tags = (uint32_t)(o->out.n - at - sizeof x);
                el_align(&o->out);
                put(&o->out, geo, (size_t)n * 16);
            } else {
                int keep = 0;
                for (int i = 0; i < nk; i++) if (IS(kv[2 * i], "type") && (IS(kv[2 * i + 1], "route") || IS(kv[2 * i + 1], "multipolygon"))) keep = 1;
                if (!keep) continue;
                size_t at = o->out.n;
                put(&o->out, &x, sizeof x);
                el_tags(&o->out, st, ns, kv, nk);
                size_t t1 = o->out.n;
                uint32_t n = 0;
                In ro = roles;
                while (ro.p < ro.end) { uint32_t s = (uint32_t)ruv(&ro); if (s < (uint32_t)ns) put(&o->out, st[s].p, st[s].n); u8(&o->out, 0); n++; }
                El *y = (El *)(o->out.p + at);
                y->tags = (uint32_t)(t1 - at - sizeof x); y->roles = (uint32_t)(o->out.n - t1); y->n = n;
                el_align(&o->out);
                int64_t ref = 0;
                for (uint32_t i = 0; i < n; i++) { /* member number * 4 + its type */
                    ref += rsv(&refs);
                    int64_t v = ref * 4 + (int64_t)(ruv(&types) & 3);
                    put(&o->out, &v, 8);
                }
                if (refs.bad || types.bad) { bad = 1; break; }
            }
        }
        bad |= g.bad;
    }
    free(st); free(mark); free(kv); free(geo);
    return bad || r.bad ? -1 : 0;
}
API int pm_osm_sorted(void *h) { return ((Osm *)h)->sorted; }

/* ---------------------------------------------------------------- streets as a graph (lines without a route shape) */
#define KLAT 111320.0
#define CELL 150.0
typedef struct { int64_t key; int i; } Key;
typedef struct {
    double *pt; size_t npt, cap;            /* all way points, then the nodes */
    int *way; size_t nway, wcap;
    int n, *off, *to; float *len; double klon;
    Key *cells;
    uint32_t stamp, *seen; float *g; int *from;
    struct { float f; int n; } *heap; int hn, hcap;
} Roads;

API void *pm_roads(void) { return calloc(1, sizeof(Roads)); }
API void pm_roads_add(void *h, const double *ll, int n) {
    Roads *r = h;
    if (r->npt + (size_t)n > r->cap) { r->cap = (r->npt + (size_t)n) * 2; r->pt = grow(r->pt, r->cap * 16); }
    memcpy(r->pt + 2 * r->npt, ll, (size_t)n * 16);
    r->npt += (size_t)n;
    if (r->nway == r->wcap) { r->wcap = r->wcap * 2 + 1024; r->way = grow(r->way, r->wcap * sizeof(int)); }
    r->way[r->nway++] = n;
}
static int key_cmp(const void *a, const void *b) {
    const Key *p = a, *q = b;
    return p->key != q->key ? (p->key < q->key ? -1 : 1) : p->i - q->i;
}
static int64_t road_cell(const Roads *r, double lat, double lon) {
    return ((int64_t)floor(lat * KLAT / CELL) << 32) ^ ((int64_t)floor(lon * r->klon / CELL) & 0xFFFFFFFF);
}
static double road_dist(const Roads *r, int a, double lat, double lon) {
    double dy = (r->pt[2 * a + 1] - lat) * KLAT, dx = (r->pt[2 * a] - lon) * r->klon;
    return sqrt(dx * dx + dy * dy);
}
/* Ways meet where they share a point. One-way rules are ignored: good enough to follow the streets a bus uses. */
API int pm_roads_build(void *h) {
    Roads *r = h;
    size_t np = r->npt;
    Key *k = grow(NULL, np * sizeof(Key));
    int *node = grow(NULL, np * sizeof(int));
    double slat = 0;
    for (size_t i = 0; i < np; i++) {
        k[i] = (Key){ (llround(r->pt[2 * i] * 1e7) << 32) ^ (llround(r->pt[2 * i + 1] * 1e7) & 0xFFFFFFFF), (int)i };
        slat += r->pt[2 * i + 1];
    }
    r->klon = KLAT * cos((np ? slat / (double)np : 40) * M_PI / 180);
    qsort(k, np, sizeof(Key), key_cmp);
    double *nodes = grow(NULL, np * 16);
    int n = 0;
    for (size_t i = 0; i < np; i++) {
        if (!i || k[i].key != k[i - 1].key) { nodes[2 * n] = r->pt[2 * k[i].i]; nodes[2 * n + 1] = r->pt[2 * k[i].i + 1]; n++; }
        node[k[i].i] = n - 1;
    }
    free(k); free(r->pt);
    r->pt = nodes; r->n = n;
    r->off = calloc((size_t)n + 2, sizeof(int));
    #define EACH_EDGE(body) do { size_t at = 0; for (size_t wi = 0; wi < r->nway; at += (size_t)r->way[wi], wi++) \
        for (int j = 1; j < r->way[wi]; j++) { int a = node[at + (size_t)j - 1], b = node[at + (size_t)j]; if (a != b) { body } } } while (0)
    EACH_EDGE(r->off[a + 1]++; r->off[b + 1]++;);
    for (int i = 0; i < n; i++) r->off[i + 1] += r->off[i];
    r->to = grow(NULL, (size_t)r->off[n] * sizeof(int)); r->len = grow(NULL, (size_t)r->off[n] * sizeof(float));
    int *fill = grow(NULL, ((size_t)n + 1) * sizeof(int));
    memcpy(fill, r->off, ((size_t)n + 1) * sizeof(int));
    EACH_EDGE(float d = (float)road_dist(r, a, r->pt[2 * b + 1], r->pt[2 * b]);
              r->to[fill[a]] = b; r->len[fill[a]++] = d; r->to[fill[b]] = a; r->len[fill[b]++] = d;);
    free(fill); free(node); free(r->way); r->way = NULL;
    r->cells = grow(NULL, (size_t)n * sizeof(Key));
    for (int i = 0; i < n; i++) r->cells[i] = (Key){ road_cell(r, r->pt[2 * i + 1], r->pt[2 * i]), i };
    qsort(r->cells, (size_t)n, sizeof(Key), key_cmp);
    r->seen = calloc((size_t)n + 1, 4); r->g = grow(NULL, (size_t)n * 4); r->from = grow(NULL, (size_t)n * sizeof(int));
    return n;
}
API void pm_roads_free(void *h) {
    Roads *r = h;
    free(r->pt); free(r->way); free(r->off); free(r->to); free(r->len); free(r->cells); free(r->seen); free(r->g); free(r->from); free(r->heap); free(r);
}
/* The street point nearest to a place within 300 m, or -1. */
API int pm_roads_near(void *h, double lat, double lon) {
    Roads *r = h;
    int best = -1;
    double bd = 300;
    for (int dy = -2; dy <= 2; dy++) for (int dx = -2; dx <= 2; dx++) {
        int64_t c = road_cell(r, lat + dy * CELL / KLAT, lon + dx * CELL / r->klon);
        int lo = 0, hi = r->n;
        while (lo < hi) { int m = (lo + hi) / 2; if (r->cells[m].key < c) lo = m + 1; else hi = m; }
        for (; lo < r->n && r->cells[lo].key == c; lo++) { double d = road_dist(r, r->cells[lo].i, lat, lon); if (d < bd) { bd = d; best = r->cells[lo].i; } }
    }
    return best;
}
static void heap_push(Roads *r, int n, float f) {
    if (r->hn == r->hcap) { r->hcap = r->hcap * 2 + 1024; r->heap = grow(r->heap, (size_t)r->hcap * sizeof *r->heap); }
    int i = r->hn++;
    while (i > 0 && r->heap[(i - 1) / 2].f > f) { r->heap[i] = r->heap[(i - 1) / 2]; i = (i - 1) / 2; }
    r->heap[i].f = f; r->heap[i].n = n;
}
static int heap_pop(Roads *r) {
    int top = r->heap[0].n, i = 0;
    r->hn--;
    __typeof__(*r->heap) l = r->heap[r->hn];
    for (int c; (c = 2 * i + 1) < r->hn; i = c) {
        if (c + 1 < r->hn && r->heap[c + 1].f < r->heap[c].f) c++;
        if (r->heap[c].f >= l.f) break;
        r->heap[i] = r->heap[c];
    }
    r->heap[i] = l;
    return top;
}
/* The shortest way between two street points (A*), as lon,lat into [out] (room for [max] points).
 * Returns the number of points, 0 when there is none shorter than [limit] metres. */
API int pm_roads_path(void *h, int a, int b, double limit, double *out, int max) {
    Roads *r = h;
    if (a < 0 || b < 0 || max < 1) return 0;
    double blat = r->pt[2 * b + 1], blon = r->pt[2 * b];
    r->stamp++; r->hn = 0;
    r->seen[a] = r->stamp; r->g[a] = 0; r->from[a] = -1;
    heap_push(r, a, (float)road_dist(r, a, blat, blon));
    for (int steps = 0; r->hn > 0; ) {
        int u = heap_pop(r);
        if (u == b) break;
        if (++steps > 200000) return 0;
        float gu = r->g[u];
        if (gu + road_dist(r, u, blat, blon) > limit) continue;
        for (int e = r->off[u]; e < r->off[u + 1]; e++) {
            int v = r->to[e];
            float nv = gu + r->len[e];
            if (r->seen[v] != r->stamp || nv < r->g[v]) {
                r->seen[v] = r->stamp; r->g[v] = nv; r->from[v] = u;
                heap_push(r, v, nv + (float)road_dist(r, v, blat, blon));
            }
        }
    }
    if (r->seen[b] != r->stamp) return 0;
    int n = 0;
    for (int x = b; x >= 0; x = r->from[x]) n++;
    if (n > max) return 0;
    int i = n;
    for (int x = b; x >= 0; x = r->from[x]) { i--; out[2 * i] = r->pt[2 * x]; out[2 * i + 1] = r->pt[2 * x + 1]; }
    return n;
}

/* ---------------------------------------------------------------- drawing a tile */
enum { LAND = 1, WATER, PARK, FOREST, CEMETERY, PATH = 10, SERVICE, MINOR, TERTIARY, SECONDARY, PRIMARY, TRUNK, MOTORWAY,
       RAILWAY = 20, BUS = 30, FERRY, RAIL, DOLMUS, STOP = 40, STATION, POI, PLACE,
       /* more colours of the style */
       C_CASE = 50, C_BIG, C_SMALL, C_HALO, C_DOT, C_STREET, C_EDGE, C_POI = 60, C_SEA = 84, C_CONTOUR = 93, C_LAKE = 96 };
#define DOLMUS_STOP0 20000000u  /* ids of the dolmuş stops, as in db.py */

typedef struct { int kind, n, rings, point; const int *cnt; const float *xy; const char *name; int len; uint32_t color; uint64_t ref; float x0, y0, x1, y1; } Feat;
typedef struct { float x0, y0, x1, y1; } Box;

/* One downloaded region: its cells for this tile, and the rectangles (in tile pixels) it covers. */
typedef struct {
    const uint8_t *const *data; const size_t *size; const double *place;   /* place: x, y and scale of each cell */
    int cells, has_land;
    double area[4], land[4];
    const int64_t *pier; size_t piers;                                      /* the stations that are ferry piers, sorted ids */
} Region;

/* What the viewer switched off (as in details.py). */
enum { HIDE_BUS = 1, HIDE_RAIL = 2, HIDE_FERRY = 4, HIDE_STOPS = 8, HIDE_PLACES = 16, HIDE_STREETS = 32, HIDE_TOWNS = 64, HIDE_PATHS = 128, HIDE_DOLMUS = 256 };

typedef struct { cairo_t *cr; double k; int size, tz; const uint32_t *col; const double *par; Box *box; int nbox, capbox; } Ctx;

static void rgba(cairo_t *cr, uint32_t c) {
    cairo_set_source_rgba(cr, (c >> 16 & 255) / 255.0, (c >> 8 & 255) / 255.0, (c & 255) / 255.0, (c >> 24) / 255.0);
}
static int seen_at(const Feat *f, int tz) {
    switch (f->kind) {
        case PATH: case SERVICE: return tz >= 15;
        case MINOR: return tz >= 13;
        case RAILWAY: return tz >= 12;
        case STOP: return tz >= 15;
        case STATION: return tz >= 12;
        case POI: return tz >= 17;
        case PLACE: switch (f->ref) { case 1: return tz >= 7 && tz <= 11; case 2: return tz >= 11 && tz <= 14; case 3: return tz >= 13 && tz <= 15; case 4: return tz >= 14 && tz <= 16; default: return tz >= 15 && tz <= 17; }
        default: return 1;
    }
}
static int hidden(const Feat *f, const Region *g, int hide) {
    switch (f->kind) {
        case BUS: return hide & HIDE_BUS;
        case RAIL: case RAILWAY: return hide & HIDE_RAIL;
        case FERRY: return hide & HIDE_FERRY;
        case STATION: return (hide & (HIDE_RAIL | HIDE_FERRY)) && hide & (find(g->pier, g->piers, (int64_t)f->ref) >= 0 ? HIDE_FERRY : HIDE_RAIL);
        case DOLMUS: return hide & HIDE_DOLMUS;
        case STOP: return (hide & HIDE_STOPS) || (f->ref >= DOLMUS_STOP0 && hide & HIDE_DOLMUS);
        case POI: return hide & HIDE_PLACES;
        case PLACE: return hide & HIDE_TOWNS;
        case PATH: return hide & HIDE_PATHS;
        default: return 0;
    }
}
static double road_width(int kind, int tz) {
    static const double W[] = { 0.9, 1.6, 3.4, 4.6, 5.4, 6.4, 7.0, 7.6 };
    double w = W[kind - PATH] * pow(2, (tz - 16) * (tz > 16 ? 0.8 : 0.5));
    return fmax(w, kind >= PRIMARY ? 1.1 : 0.7);
}
static void trace(cairo_t *cr, const float *xy, int n) {
    float lx = xy[0], ly = xy[1];
    cairo_move_to(cr, lx, ly);
    for (int i = 1; i < n; i++) {
        float x = xy[2 * i], y = xy[2 * i + 1];
        if (i == n - 1 || fabsf(x - lx) + fabsf(y - ly) >= 0.6f) { cairo_line_to(cr, x, y); lx = x; ly = y; }
    }
}
static void dot(Ctx *c, double x, double y, double r, uint32_t col) {
    cairo_arc(c->cr, x, y, r * c->k, 0, 2 * M_PI);
    rgba(c->cr, col);
    cairo_fill(c->cr);
}
static int taken(const Ctx *c, Box b) {
    for (int i = 0; i < c->nbox; i++) { Box o = c->box[i]; if (b.x0 < o.x1 && b.x1 > o.x0 && b.y0 < o.y1 && b.y1 > o.y0) return 1; }
    return 0;
}
static void take(Ctx *c, Box b) {
    if (c->nbox == c->capbox) { c->capbox = c->capbox * 2 + 64; c->box = grow(c->box, (size_t)c->capbox * sizeof(Box)); }
    c->box[c->nbox++] = b;
}
static void font(Ctx *c, double size) {
    cairo_select_font_face(c->cr, "sans-serif", CAIRO_FONT_SLANT_NORMAL, CAIRO_FONT_WEIGHT_NORMAL);
    cairo_set_font_size(c->cr, size * c->k);
}
static void ink(Ctx *c, uint32_t col, int strong) { /* the current path as text: halo, then letters; [strong]: a little heavier, not bold */
    cairo_set_dash(c->cr, NULL, 0, 0);
    cairo_set_line_width(c->cr, 2.2 * c->k);
    rgba(c->cr, c->col[C_HALO]);
    cairo_stroke_preserve(c->cr);
    rgba(c->cr, col);
    if (strong) { cairo_set_line_width(c->cr, 0.45 * c->k); cairo_stroke_preserve(c->cr); }
    cairo_fill(c->cr);
}
/* [pad]: the room kept free around it */
static int label(Ctx *c, const char *s, double x, double y, double size, int strong, uint32_t col, int center, double pad) {
    cairo_text_extents_t e;
    font(c, size);
    cairo_text_extents(c->cr, s, &e);
    double l = center ? x - e.width / 2 : x, m = 2 * c->k;
    Box b = { (float)(l - m), (float)(y - size * c->k), (float)(l + e.width + m), (float)(y + 3 * c->k) };
    /* a label that would cross the tile's edge is left out: the next tile doesn't know about it */
    Box w = { b.x0 - (float)(pad * c->k), b.y0 - (float)(pad * 0.6 * c->k), b.x1 + (float)(pad * c->k), b.y1 + (float)(pad * 0.6 * c->k) };
    if (b.x0 < m || b.y0 < m || b.x1 > c->size - m || b.y1 > c->size - m || taken(c, w)) return 0;
    take(c, b);
    cairo_move_to(c->cr, l, y);
    cairo_text_path(c->cr, s);
    ink(c, col, strong);
    return 1;
}
static int u8len(const char *s) { unsigned char c = (unsigned char)*s; int n = c < 0x80 ? 1 : c < 0xE0 ? 2 : c < 0xF0 ? 3 : 4; for (int i = 1; i < n; i++) if (!s[i]) return i; return n; }

/* a street's name along the longest fairly straight run of it inside the tile */
static int street(Ctx *c, const char *s, const float *xy, int n) {
    double m = 4 * c->k, best = 0, tw = 0;
    int ba = -1, bb = -1;
    for (int a = 0; a < n - 1; ) {
        double len = 0, h0 = atan2(xy[2 * a + 3] - xy[2 * a + 1], xy[2 * a + 2] - xy[2 * a]);
        int b = a;
        for (; b < n - 1; b++) {
            double x0 = xy[2 * b], y0 = xy[2 * b + 1], x1 = xy[2 * b + 2], y1 = xy[2 * b + 3], z = c->size - m;
            if (x0 < m || y0 < m || x0 > z || y0 > z || x1 < m || y1 < m || x1 > z || y1 > z) break;
            double dh = fabs(atan2(y1 - y0, x1 - x0) - h0);
            if (dh > M_PI) dh = 2 * M_PI - dh;
            if (dh > 0.45) break;
            len += hypot(x1 - x0, y1 - y0);
        }
        if (len > best) { best = len; ba = a; bb = b; }
        a = b > a ? b : a + 1;
    }
    if (ba < 0) return 0;
    font(c, 9.5);
    cairo_text_extents_t e;
    cairo_text_extents(c->cr, s, &e);
    tw = e.x_advance;
    if (best < tw + 12 * c->k) return 0;
    int rev = xy[2 * bb] < xy[2 * ba], i = rev ? bb : ba, step = rev ? -1 : 1, end = rev ? ba : bb;
    /* where the text runs, for the overlap test */
    double at = (best - tw) / 2, done = 0;
    Box box = { 1e9f, 1e9f, -1e9f, -1e9f };
    cairo_new_path(c->cr);
    for (int pass = 0; pass < 2; pass++) {
        const char *p = s;
        double want = at;
        int k = i;
        done = 0;
        while (*p) {
            char ch[5] = { 0 };
            int l = u8len(p);
            memcpy(ch, p, (size_t)l);
            p += l;
            cairo_text_extents(c->cr, ch, &e);
            double mid = want + e.x_advance / 2, x0, y0, x1, y1, d;
            for (;;) {
                x0 = xy[2 * k]; y0 = xy[2 * k + 1]; x1 = xy[2 * (k + step)]; y1 = xy[2 * (k + step) + 1];
                d = hypot(x1 - x0, y1 - y0);
                if (mid <= done + d || k + step == end) break;
                done += d; k += step;
            }
            double t = d > 0 ? (mid - done) / d : 0, x = x0 + (x1 - x0) * t, y = y0 + (y1 - y0) * t;
            if (pass == 0) {
                float r = (float)(6 * c->k);
                box.x0 = fminf(box.x0, (float)x - r); box.y0 = fminf(box.y0, (float)y - r); box.x1 = fmaxf(box.x1, (float)x + r); box.y1 = fmaxf(box.y1, (float)y + r);
            } else {
                cairo_save(c->cr);
                cairo_translate(c->cr, x, y);
                cairo_rotate(c->cr, atan2(y1 - y0, x1 - x0));
                cairo_move_to(c->cr, -e.x_advance / 2, 3.5 * c->k);
                cairo_text_path(c->cr, ch);
                cairo_restore(c->cr);
            }
            want += e.x_advance;
        }
        if (pass == 0) { if (taken(c, box)) return 0; take(c, box); }
    }
    ink(c, c->col[C_STREET], 0);
    return 1;
}
static int rank(const Feat *f) {
    switch (f->kind) {
        case PLACE: return (int)f->ref;
        case STATION: return 7;
        case MOTORWAY: case TRUNK: case PRIMARY: return 8;
        case SECONDARY: case TERTIARY: return 9;
        case POI: return f->ref >= 32 ? 12 : 11;  /* 32: a place that is not from OpenStreetMap */
        default: return 10;
    }
}
static int label_cmp(const void *a, const void *b) {
    const Feat *p = *(Feat *const *)a, *q = *(Feat *const *)b;
    int d = rank(p) - rank(q);
    if (d) return d;
    float x = p->x1 - p->x0 + p->y1 - p->y0, y = q->x1 - q->x0 + q->y1 - q->y0;
    return x > y ? -1 : x < y ? 1 : p < q ? -1 : p > q;
}
static int feat_cmp(const void *a, const void *b) {
    const Feat *p = a, *q = b;
    return p->kind != q->kind ? p->kind - q->kind : p->xy < q->xy ? -1 : p->xy > q->xy;
}

/* ---------------------------------------------------------------- how deep the sea is */
/* One square degree: v² / 20 metres in each cell, the north row first; 0: land. Filled before the first drawing that asks for it. */
typedef struct { int n; uint8_t *v; } Deep;
static Deep deep[90][40];  /* longitudes -10…79, latitudes 25…64 */
static const Deep *deep_tile(int lon, int lat) { return lon < -10 || lon > 79 || lat < 25 || lat > 64 ? NULL : &deep[lon + 10][lat - 25]; }

/* [d]: n rows of n differences to the cell on the left */
API int pm_depth_add(int lon, int lat, int n, const uint8_t *d) {
    Deep *t = (Deep *)deep_tile(lon, lat);
    if (!t || t->v) return 0;
    uint8_t *v = grow(NULL, (size_t)n * (size_t)n);
    for (int y = 0; y < n; y++) { uint8_t p = 0; for (int x = 0; x < n; x++) v[y * n + x] = p = (uint8_t)(p + d[y * n + x]); }
    t->n = n; t->v = v;
    return 1;
}
static int deep_cell(double lat, double lon) {
    int a = (int)floor(lat), o = (int)floor(lon);
    const Deep *t = deep_tile(o, a);
    if (!t || !t->v) return 0;
    int x = (int)((lon - o) * t->n), y = (int)((1 - (lat - a)) * t->n);
    return t->v[(y < t->n ? y : t->n - 1) * t->n + (x < t->n ? x : t->n - 1)];
}
/* Metres at a place, between its cells; 0 where there is no sea. */
API double pm_depth(double lat, double lon) {
    const Deep *t = deep_tile((int)floor(lon), (int)floor(lat));
    if (!t || !t->v || !deep_cell(lat, lon)) return 0;
    double h = 1.0 / t->n, u = lon * t->n - 0.5, w = lat * t->n - 0.5, fx = u - floor(u), fy = w - floor(w), sum = 0, all = 0;
    for (int j = 0; j < 2; j++) for (int i = 0; i < 2; i++) {
        int v = deep_cell((floor(w) + j + 0.5) * h, (floor(u) + i + 0.5) * h);
        double k = (i ? fx : 1 - fx) * (j ? fy : 1 - fy);
        if (v) { sum += k * v; all += k; }
    }
    if (all <= 0) return 0;
    sum /= all;
    return sum * sum / 20;
}
/* The cells reach over the shore so that the map's own coast cuts them: whether there is sea also [cells] further in every direction. */
API int pm_depth_open(double lat, double lon, int cells) {
    const Deep *t = deep_tile((int)floor(lon), (int)floor(lat));
    if (!t || !t->v) return 0;
    for (int j = -cells; j <= cells; j++) for (int i = -cells; i <= cells; i++) if (!deep_cell(lat + (double)j / t->n, lon + (double)i / t->n)) return 0;
    return 1;
}
static int band(double m) {
    static const double B[] = { 5, 10, 20, 50, 100, 200, 500, 1000 };
    int i = 0;
    if (m <= 0) return 0;
    while (i < 8 && m >= B[i]) i++;
    return i + 1;
}
/* The guide's lakes, each in a box of its own: cells like the sea's, reaching a little over the shore. */
typedef struct { double w, n, dx, dy; int cols, rows, measured; uint8_t *v; } Lake;
static Lake lakes[256];
static int nlakes;
API int pm_lake_add(double w, double n, double dx, double dy, int cols, int rows, int measured, const uint8_t *d) {
    if (nlakes == 256 || cols < 1 || rows < 1) return 0;
    uint8_t *v = grow(NULL, (size_t)cols * (size_t)rows);
    for (int y = 0; y < rows; y++) { uint8_t p = 0; for (int x = 0; x < cols; x++) v[y * cols + x] = p = (uint8_t)(p + d[y * cols + x]); }
    lakes[nlakes++] = (Lake){ w, n, dx, dy, cols, rows, measured, v };
    return 1;
}
static double lake_depth(const Lake *l, double lat, double lon) {
    if (lon <= l->w || lat >= l->n || lon >= l->w + l->cols * l->dx || lat <= l->n - l->rows * l->dy) return 0;
    double u = (lon - l->w) / l->dx - 0.5, w = (l->n - lat) / l->dy - 0.5, fx = u - floor(u), fy = w - floor(w), sum = 0, all = 0;
    for (int j = 0; j < 2; j++) for (int i = 0; i < 2; i++) {
        int x = (int)floor(u) + i, y = (int)floor(w) + j;
        int v = l->v[(y < 0 ? 0 : y < l->rows ? y : l->rows - 1) * l->cols + (x < 0 ? 0 : x < l->cols ? x : l->cols - 1)];
        double k = (i ? fx : 1 - fx) * (j ? fy : 1 - fy);
        if (v) { sum += k * v; all += k; }
    }
    if (all < 0.3) return 0;
    sum /= all;
    return sum * sum / 20;
}
/* Metres of water at a place in a lake; 0 outside the lakes. */
API double pm_lake(double lat, double lon) {
    for (int i = 0; i < nlakes; i++) { double m = lake_depth(&lakes[i], lat, lon); if (m > 0) return m; }
    return 0;
}
/* Whether the bed there was measured (before the valley was flooded), not estimated. */
API int pm_lake_measured(double lat, double lon) {
    for (int i = 0; i < nlakes; i++) {
        const Lake *l = &lakes[i];
        if (l->measured && lon > l->w && lat < l->n && lon < l->w + l->cols * l->dx && lat > l->n - l->rows * l->dy) return 1;
    }
    return 0;
}
static int lake_band(double m) { /* finer than the sea's: C_LAKE and the nine after it */
    static const double B[] = { 2, 5, 10, 20, 30, 50, 100, 200, 500 };
    int i = 0;
    while (i < 9 && m >= B[i]) i++;
    return 10 + i;
}
static uint32_t blend(uint32_t a, uint32_t b) { /* [b] with its own strength over [a] */
    uint32_t o = 0xFF000000u, k = b >> 24;
    for (int s = 0; s < 24; s += 8) o |= ((a >> s & 255) * (255 - k) + (b >> s & 255) * k) / 255 << s;
    return o;
}
/* The bands on a tile whose corner is x, y and whose side is [span] of the world: where [wet] is set, or else where the pixel is [water]. */
static void depth_paint(uint8_t *px, int size, int stride, int bpp, const uint8_t *wet, uint32_t water, double x, double y, double span, const uint32_t *col) {
    int n = size + 1;
    uint8_t *b = calloc(2, (size_t)n), *now = b, *next = b + n;
    /* only the few lakes that lie on this tile are asked for every pixel */
    const Lake *on[256];
    int nl = 0;
    double west = x * 360 - 180, east = (x + span * (1 + 1.0 / size)) * 360 - 180;
    double north = atan(sinh(M_PI * (1 - 2 * y))) * 180 / M_PI, south = atan(sinh(M_PI * (1 - 2 * (y + span * (1 + 1.0 / size))))) * 180 / M_PI;
    for (int i = 0; i < nlakes; i++) {
        const Lake *l = &lakes[i];
        if (l->w < east && l->w + l->cols * l->dx > west && l->n > south && l->n - l->rows * l->dy < north) on[nl++] = l;
    }
    #define ROW(to, j) do { double la = atan(sinh(M_PI * (1 - 2 * (y + span * ((j) + 0.5) / size)))) * 180 / M_PI; \
        for (int i = 0; i < n; i++) { \
            double lo = (x + span * (i + 0.5) / size) * 360 - 180, m = 0; \
            for (int k = 0; k < nl && m <= 0; k++) m = lake_depth(on[k], la, lo); \
            (to)[i] = (uint8_t)(m > 0 ? lake_band(m) : band(pm_depth(la, lo))); \
        } } while (0)
    ROW(now, 0);
    for (int j = 0; j < size; j++) {
        ROW(next, j + 1);
        for (int i = 0; i < size; i++) {
            int k = now[i];
            uint8_t *p = px + (size_t)j * (size_t)stride + (size_t)i * (size_t)bpp;
            if (!k || (wet ? !wet[j * size + i] : *(uint32_t *)(void *)p != water)) continue;
            uint32_t c = col[k < 10 ? C_SEA + k - 1 : C_LAKE + k - 10];
            int r = now[i + 1], d = next[i]; /* no line between a lagoon and the sea beside it */
            if ((r && r != k && (r < 10) == (k < 10)) || (d && d != k && (d < 10) == (k < 10))) c = blend(c, col[C_CONTOUR]);
            if (bpp == 4) *(uint32_t *)(void *)p = c; else { p[0] = (uint8_t)(c >> 16); p[1] = (uint8_t)(c >> 8); p[2] = (uint8_t)c; }
        }
        uint8_t *t = now; now = next; next = t;
    }
    #undef ROW
    free(b);
}
/* The topo map's drawing in the city map's colours, three bytes a pixel, so that one goes over into the other: its water becomes the
 * map's water (a little darker where it is drawn deep), its land the map's land with a hint of its green and brown and a faint relief,
 * its lines and letters the map's ink. */
API void pm_tone(uint8_t *px, int n, const uint32_t *col) {
    #define PART(c, s) ((float)((col[c] >> (s)) & 255))
    const float land[3] = { PART(LAND, 16), PART(LAND, 8), PART(LAND, 0) }, water[3] = { PART(WATER, 16), PART(WATER, 8), PART(WATER, 0) };
    const float text[3] = { PART(C_SMALL, 16), PART(C_SMALL, 8), PART(C_SMALL, 0) };
    #undef PART
    #define UNIT(v) fminf(1, fmaxf(0, (v)))
    for (int i = 0; i < n; i++, px += 3) {
        float r = px[0], g = px[1], b = px[2], y = 0.299f * r + 0.587f * g + 0.114f * b;
        float wet = UNIT((b - r - 24) / 20) * UNIT((g - r - 6) / 12), hue = UNIT((fmaxf(r, fmaxf(g, b)) - fminf(r, fminf(g, b))) / 80);
        float ink = UNIT((165 - y) / 125) * (0.88f - 0.75f * hue), shade = fminf(12, fmaxf(-14, (y - (240 - 70 * hue)) * 0.16f)), deep = fmaxf(-7, fminf(0, (y - 170) * 0.06f));
        float name = UNIT((b - fmaxf(r, g) - 20) / 30) * (1 - UNIT((g - r - 4) / 16)); /* the blue names of seas and rivers */
        const float in[3] = { r, g, b };
        for (int k = 0; k < 3; k++) {
            float v = land[k] + shade + (in[k] - y) * 0.1f;
            v += (text[k] - v) * ink;
            v += (water[k] + deep - v) * wet;
            v += ((water[k] + text[k]) / 2 - v) * name;
            px[k] = (uint8_t)(fminf(255, fmaxf(0, v)) + 0.5f);
        }
    }
    #undef UNIT
}
/* The same on a tile of the topo map, three bytes a pixel. [was]: the tile as it came, to see where its sea is; NULL: wherever a depth is known. */
API void pm_sea(uint8_t *px, const uint8_t *was, int size, double x, double y, double span, const uint32_t *col) {
    uint8_t *wet = grow(NULL, (size_t)size * (size_t)size);
    for (int i = 0; i < size * size; i++) wet[i] = !was || (was[3 * i + 2] > 100 && was[3 * i + 2] - was[3 * i] > 38 && was[3 * i + 1] > was[3 * i] + 14);
    depth_paint(px, size, 3 * size, 3, wet, 0, x, y, span, col);
    free(wet);
}

/* [par]: bus web width, bus web strength, rail width, what is hidden (HIDE_… added up); then 1 to paint the sea's depths, and the
 * tile's corner and side in the world. Pixels outside the regions stay transparent. */
API int pm_draw(uint8_t *pixels, int size, int stride, int tz, double scale, const Region *regs, int nreg, const uint32_t *col, const double *par) {
    cairo_surface_t *sf = cairo_image_surface_create_for_data(pixels, CAIRO_FORMAT_ARGB32, size, size, stride);
    cairo_t *cr = cairo_create(sf);
    Ctx c = { cr, scale, size, tz, col, par, NULL, 0, 0 };
    const int hide = (int)par[3];
    cairo_set_line_join(cr, CAIRO_LINE_JOIN_ROUND);
    cairo_set_fill_rule(cr, CAIRO_FILL_RULE_EVEN_ODD);
    struct { Feat *fs; int nf; float *pts; int *cnts; char *names; } *done = calloc((size_t)nreg, sizeof *done);
    for (int ri = 0; ri < nreg; ri++) {
        const Region *g = &regs[ri];
        /* decode what lies on this tile; points and names go to one block sized for the worst case */
        size_t total = 0;
        for (int i = 0; i < g->cells; i++) total += g->size[i];
        float *pts = grow(NULL, total * sizeof(float) + 16), *pp = pts;
        int *cnts = grow(NULL, total * sizeof(int) + 16), *cp = cnts;
        char *names = grow(NULL, total * 2 + 16), *np = names;
        Feat *fs = NULL;
        int nf = 0, cap = 0;
        double m = 24 * scale;
        for (int i = 0; i < g->cells; i++) {
            In r = { g->data[i], g->data[i] + g->size[i], 0 };
            double ox = g->place[3 * i], oy = g->place[3 * i + 1], s = g->place[3 * i + 2] / UNITS;
            while (r.p < r.end && !r.bad) {
                Feat f = { 0 };
                f.kind = *r.p++;
                if (r.p >= r.end) break;
                int fl = *r.p++;
                char *n0 = np;
                float *p0 = pp;
                int *c0 = cp;
                if (fl & F_NAME) { In t = sub(&r); f.len = (int)(t.end - t.p); memcpy(np, t.p, (size_t)f.len); np[f.len] = 0; f.name = np; np += f.len + 1; }
                if (fl & F_COLOR) { if (r.end - r.p < 4) break; f.color = (uint32_t)r.p[0] << 24 | (uint32_t)r.p[1] << 16 | (uint32_t)r.p[2] << 8 | r.p[3]; r.p += 4; }
                if (fl & F_REF) f.ref = ruv(&r);
                f.point = !!(fl & F_POINT);
                uint64_t rings = fl & F_POLY ? ruv(&r) : 1;
                f.rings = fl & F_POLY ? (int)rings : 0;
                f.xy = pp; f.cnt = cp;
                f.x0 = f.y0 = 1e9f; f.x1 = f.y1 = -1e9f;
                for (uint64_t k = 0; k < rings && !r.bad; k++) {
                    uint64_t n = f.point ? 1 : ruv(&r);
                    int64_t x = 0, y = 0;
                    if (n > (uint64_t)(r.end - r.p)) { r.bad = 1; break; }
                    *cp++ = (int)n; f.n += (int)n;
                    for (uint64_t j = 0; j < n; j++) {
                        x += rsv(&r); y += rsv(&r);
                        float px = (float)(ox + (double)x * s), py = (float)(oy + (double)y * s);
                        *pp++ = px; *pp++ = py;
                        f.x0 = fminf(f.x0, px); f.y0 = fminf(f.y0, py); f.x1 = fmaxf(f.x1, px); f.y1 = fmaxf(f.y1, py);
                    }
                }
                if (r.bad || !f.n || f.x1 < -m || f.y1 < -m || f.x0 > size + m || f.y0 > size + m || !seen_at(&f, tz) || (hide && hidden(&f, g, hide))) { np = n0; pp = p0; cp = c0; continue; }
                if (nf == cap) { cap = cap * 2 + 1024; fs = grow(fs, (size_t)cap * sizeof(Feat)); }
                fs[nf++] = f;
            }
        }
        if (g->cells > 1) qsort(fs, (size_t)nf, sizeof(Feat), feat_cmp);

        #define RECT(a) cairo_rectangle(cr, (a)[0], (a)[1], (a)[2] - (a)[0], (a)[3] - (a)[1])
        /* the ground: only where no earlier region has drawn it (İstanbul and Kocaeli overlap) */
        cairo_save(cr);
        RECT(g->area);
        cairo_clip(cr);
        for (int j = 0; j < ri; j++) { cairo_rectangle(cr, -9, -9, size + 18, size + 18); RECT(regs[j].area); cairo_clip(cr); }
        cairo_set_antialias(cr, CAIRO_ANTIALIAS_NONE);
        rgba(cr, col[LAND]);
        cairo_paint(cr);
        if (g->has_land) { RECT(g->land); rgba(cr, col[WATER]); cairo_fill(cr); }
        cairo_set_antialias(cr, CAIRO_ANTIALIAS_DEFAULT);
        int i = 0;
        for (; i < nf && fs[i].kind < PATH; i++) {
            Feat *f = &fs[i];
            if (f->kind == LAND && !g->has_land) continue;
            const float *p = f->xy;
            for (int k = 0; k < f->rings; p += 2 * f->cnt[k], k++) { trace(cr, p, f->cnt[k]); cairo_close_path(cr); }
            rgba(cr, col[f->kind]);
            cairo_fill(cr);
        }
        if (par[4] > 0) {
            cairo_surface_flush(sf);
            depth_paint(pixels, size, stride, 4, NULL, col[WATER], par[5], par[6], par[7], col);
            cairo_surface_mark_dirty(sf);
        }
        cairo_set_line_cap(cr, CAIRO_LINE_CAP_ROUND);
        int r1 = i;
        while (r1 < nf && fs[r1].kind <= RAILWAY) r1++;
        for (int pass = tz >= 14 ? 0 : 1; pass < 2; pass++) for (int j = i; j < r1; ) { /* one stroke per road class */
            int kind = fs[j].kind;
            cairo_new_path(cr);
            for (; j < r1 && fs[j].kind == kind; j++) trace(cr, fs[j].xy, fs[j].n);
            if (pass == 0 && (kind < MINOR || kind == RAILWAY)) continue;
            double dash = 4 * scale;
            cairo_set_dash(cr, &dash, kind == RAILWAY || kind == PATH ? 1 : 0, 0);
            cairo_set_line_cap(cr, kind == RAILWAY || kind == PATH ? CAIRO_LINE_CAP_BUTT : CAIRO_LINE_CAP_ROUND);
            cairo_set_line_width(cr, (kind == RAILWAY ? (tz >= 15 ? 1.6 : 1) : road_width(kind, tz) + (pass ? 0 : 1.6)) * scale);
            rgba(cr, pass ? col[kind] : col[C_CASE]);
            cairo_stroke(cr);
        }
        cairo_set_dash(cr, NULL, 0, 0);
        cairo_restore(cr);

        /* transit, over everything */
        cairo_save(cr);
        int veil = 0; /* buses, then dolmuşes: each kind is a layer of its own */
        #define UNVEIL() do { if (veil) { cairo_pop_group_to_source(cr); cairo_paint_with_alpha(cr, fmin(1, 0.4 + 0.2 * par[1])); veil = 0; } } while (0)
        for (int pass = 0; pass < 2; pass++) for (i = r1; i < nf && fs[i].kind < STOP; i++) { /* what goes by road first */
            Feat *f = &fs[i];
            if ((f->kind == BUS || f->kind == DOLMUS) == pass) continue;
            if (veil != (pass ? 0 : f->kind)) { UNVEIL(); if (!pass) { cairo_push_group(cr); veil = f->kind; } }
            cairo_new_path(cr);
            trace(cr, f->xy, f->n);
            cairo_set_line_cap(cr, f->kind == RAIL ? CAIRO_LINE_CAP_ROUND : CAIRO_LINE_CAP_BUTT);
            if (f->kind == BUS || f->kind == DOLMUS) { /* faint, one by one: busy corridors stand out, but never cover the road */
                double a = (tz <= 10 ? 0.14 : tz <= 13 ? 0.18 : 0.26) * par[1];
                uint32_t b = f->kind == BUS ? col[BUS] : blend(col[BUS], 0x60000000u | (f->color & 0xFFFFFF));
                cairo_set_dash(cr, NULL, 0, 0);
                cairo_set_source_rgba(cr, (b >> 16 & 255) / 255.0, (b >> 8 & 255) / 255.0, (b & 255) / 255.0, a > 1 ? 1 : a);
                cairo_set_line_width(cr, par[0] * scale * (tz <= 10 ? 0.9 : tz <= 13 ? 1.3 : tz <= 15 ? 1.9 : 2.6));
            } else if (f->kind == FERRY) {
                double d[2] = { 5 * scale, 4 * scale };
                cairo_set_dash(cr, d, 2, 0);
                rgba(cr, col[FERRY]);
                cairo_set_line_width(cr, 1.4 * par[2] * scale);
            } else {
                cairo_set_dash(cr, NULL, 0, 0);
                rgba(cr, f->color | 0xFF000000u);
                cairo_set_line_width(cr, par[2] * scale * (tz <= 11 ? 2 : tz <= 14 ? 3 : 4));
            }
            cairo_stroke(cr);
        }
        UNVEIL();
        #undef UNVEIL
        cairo_restore(cr);
        for (int j = i; j < nf; j++) {
            Feat *f = &fs[j];
            double x = f->xy[0], y = f->xy[1];
            if (f->kind == STOP) { double r = tz >= 17 ? 3.4 : tz >= 16 ? 2.8 : 2.2; dot(&c, x, y, r + 1.1, f->ref >= DOLMUS_STOP0 ? f->color | 0xFF000000u : col[STOP]); dot(&c, x, y, r, col[C_DOT]); }
            else if (f->kind == STATION) { double r = tz >= 15 ? 4.2 : 3; dot(&c, x, y, r + 1.6, f->color | 0xFF000000u); dot(&c, x, y, r, 0xFFFFFFFFu); }
            else if (f->kind == POI) { double r = tz >= 18 ? 3.4 : 2.6; dot(&c, x, y, r + 1, col[C_HALO]); dot(&c, x, y, r, col[C_POI + ((f->ref & 31) < 21 ? f->ref & 31 : 0)]); }
        }

        done[ri].fs = fs; done[ri].nf = nf; done[ri].pts = pts; done[ri].cnts = cnts; done[ri].names = names;
    }
    const char *used[128], *town[128];
    int nu = 0, nt = 0;
    for (int ri = 0; ri < nreg; ri++) {
        Feat *fs = done[ri].fs;
        int nf = done[ri].nf;
        /* names, the most important first; after all regions, so that none is drawn over another's */
        Feat **ls = grow(NULL, (size_t)nf * sizeof(Feat *));
        int nl = 0;
        for (int j = 0; j < nf; j++) if (fs[j].name && (fs[j].point || (tz >= (fs[j].kind == MINOR ? 16 : 15) && !(hide & HIDE_STREETS) && fs[j].kind >= MINOR && fs[j].kind <= MOTORWAY))) ls[nl++] = &fs[j];
        qsort(ls, (size_t)nl, sizeof(Feat *), label_cmp);
        for (int j = 0; j < nl; j++) {
            Feat *f = ls[j];
            double x = f->xy[0], y = f->xy[1];
            if (f->kind == PLACE) {
                /* two sizes: towns and what lies in them. The same name (a district and its centre) once */
                double z = f->ref == 1 ? 13 : f->ref == 2 ? 11.5 : 10.5;
                int k = 0;
                while (k < nt && strcmp(town[k], f->name)) k++;
                if (k == nt && label(&c, f->name, x, y + z * 0.35 * scale, z, f->ref <= 2, col[f->ref <= 2 ? C_BIG : C_SMALL], 1, f->ref <= 2 ? (tz <= 11 ? 24 : 14) : tz <= 13 ? 30 : 20) && nt < 128) town[nt++] = f->name;
            } else if (f->kind == STATION) { if (tz >= 14) label(&c, f->name, x + 8 * scale, y + 3.5 * scale, 10, 0, col[C_BIG], 0, 3); }
            else if (f->kind == POI) { if (tz >= 18) label(&c, f->name, x, y + 14 * scale, 9.5, 0, col[C_SMALL], 1, 2); }
            else {
                int k = 0;
                while (k < nu && strcmp(used[k], f->name)) k++;
                if (k == nu && nu < 128 && street(&c, f->name, f->xy, f->n)) used[nu++] = f->name;
            }
        }
        free(ls);
    }
    for (int ri = 0; ri < nreg; ri++) { free(done[ri].fs); free(done[ri].pts); free(done[ri].cnts); free(done[ri].names); }
    free(done);
    free(c.box);
    cairo_destroy(cr);
    cairo_surface_flush(sf);
    int st = (int)cairo_surface_status(sf);
    cairo_surface_destroy(sf);
    return st;
}
