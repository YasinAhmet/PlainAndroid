#!/usr/bin/env python3
"""Draws how each bait goes on the hook, the lures and the rigs into shared/maps/fish/b_<id>.webp, and the marks on them (fish/baits.json).

  build_bait_art.py [ID…]

Drawn here as SVG; live and dead fish and the squid are the guide's own pictures (build_fish_art.py). On a clear ground of 1200 × 560,
like the fish. Needs rsvg-convert (librsvg2-bin) and python3-pil."""
from io import BytesIO
from multiprocessing import Pool
from math import cos, radians, sin
from pathlib import Path
import json
import subprocess
import sys

from PIL import Image

OUT = Path(__file__).resolve().parent.parent / "fish"
W, H = 1200, 560
INK, LINE, STEEL = "#2b2f33", "#3b6f8f", "#59636b"


def p(d, fill="none", stroke=INK, w=4, more=""):
    return f'<path d="{d}" fill="{fill}" stroke="{stroke}" stroke-width="{w}" stroke-linecap="round" stroke-linejoin="round" {more}/>'


def c(x, y, r, fill, stroke=INK, w=4, ry=None, rot=0):
    return f'<ellipse cx="{x}" cy="{y}" rx="{r}" ry="{ry or r}" fill="{fill}" stroke="{stroke}" stroke-width="{w}" transform="rotate({rot} {x} {y})"/>'


def g(s, x=0, y=0, k=1, rot=0, flip=False):
    return f'<g transform="translate({x} {y}) rotate({rot}) scale({-k if flip else k} {k})">{s}</g>'


def grad(i, a, b, flat=False):
    return f'<linearGradient id="{i}" x1="0" y1="0" x2="{1 if flat else 0}" y2="{0 if flat else 1}"><stop offset="0" stop-color="{a}"/><stop offset="1" stop-color="{b}"/></linearGradient>'


DEFS = "<defs>" + grad("worm", "#d98a78", "#a9524a") + grad("sea", "#c8694e", "#8a3a2c") + grad("shrimp", "#f7c3a6", "#e08d6c") + grad("mud", "#f3e3c8", "#d2b48c") + \
    grad("flesh", "#fffaf0", "#e2d2b6") + grad("mussel", "#f8a94a", "#d9702a") + grad("crab", "#9a8a4a", "#5f5a2c") + grad("silver", "#f4f8fa", "#8fa1ad") + grad("gold", "#ffe08a", "#c08a1e") + \
    grad("bread", "#fff6df", "#e3c48f") + grad("dough", "#fbeecb", "#d9bd80") + grad("corn", "#ffe25a", "#e8a51c") + grad("boil", "#d9764a", "#8f3f22") + grad("leech", "#5a5a3a", "#2c2c1c") + \
    grad("green", "#a9c95a", "#5f8a2a") + grad("berry", "#6a2550", "#2c0a24") + grad("cheese", "#ffe9a0", "#e8bd4c") + grad("red", "#ff7a5a", "#c62f24") + grad("lead", "#9aa3aa", "#59636b") + \
    grad("back", "#3f7f9f", "#eaf3f6") + grad("rubber", "#b8e07a", "#5fa04a") + grad("chick", "#ffe3d6", "#efb9a4") + "</defs>"


def hook(x, y, k=1.0, parts="lsbp", rot=0, line=True):
    """A hook with its eye at x, y, the point up on the right. parts: l(ine), s(hank with the eye), b(end), p(oint)."""
    L, r, s = 250, 68, ""
    if "l" in parts and line:
        s += p("M0,-14 L0,-600", stroke=LINE, w=4)
    path = {"s": f"M0,0 L0,{L}", "b": f"M0,{L} A{r},{r} 0 0 0 {2 * r},{L}", "p": f"M{2 * r},{L} L{2 * r},{L - 92} M{2 * r},{L - 92} l-20,34"}
    for q in "sbp":
        if q in parts:
            s += p(path[q], stroke="#2f363b", w=15) + p(path[q], stroke="#aab6be", w=8)
    if "s" in parts:
        s += c(0, -13, 12, "none", "#2f363b", 8) + c(0, -13, 12, "none", "#aab6be", 3)
    return g(s, x, y, k, rot)


def tube(d, w, fill, rings="#00000030", gap=15):
    """A round body along a path."""
    return p(d, stroke=INK, w=w + 8) + p(d, stroke=fill, w=w) + p(d, stroke="#ffffff50", w=w * .28) + p(d, stroke=rings, w=w, more=f'style="stroke-linecap:butt" stroke-dasharray="3 {gap}"')


def wraps(x, y0, y1, half, n=8):
    """Bait elastic round something upright."""
    s = ""
    for i in range(n):
        a, b = y0 + (y1 - y0) * i / n, y0 + (y1 - y0) * (i + .7) / n
        s += p(f"M{x - half},{a} Q{x},{(a + b) / 2 + 8} {x + half},{b}", stroke="#ffffff", w=5) + p(f"M{x - half},{a} Q{x},{(a + b) / 2 + 8} {x + half},{b}", stroke="#5b8fb0", w=2)
    return s


def shrimp(fill="url(#shrimp)", head=True, claws=False):
    """Lying along x, head left; the tail's tip at 300, 40."""
    s = "".join(p(f"M{60 + i * 34},50 q-10,34 -26,46", stroke="#b5623f", w=5) for i in range(5))
    s += p("M286,34 L352,2 L340,36 L356,66 L290,52 Z", fill, INK, 4)
    for i in reversed(range(6)):
        x, h = 20 + i * 45, 46 - i * 4.6
        s += p(f"M{x},{40 - h} Q{x + 34},{34 - h} {x + 56},{44 - h * .8} L{x + 52},{40 + h * .55} Q{x + 24},{46 + h * .7} {x},{40 + h * .6} Z", fill, INK, 4)
    if head:
        s += p("M30,-8 Q-50,-26 -112,10 L-160,-6 L-118,26 Q-70,74 30,70 Z", fill, INK, 4) + c(-92, 14, 8, "#111", "#111", 1)
        s += p("M-118,20 q-90,-60 -190,-20 M-118,24 q-80,20 -170,60", stroke="#b5623f", w=4) + p("M-50,66 q-10,40 -40,56 M-20,68 q0,40 -24,60", stroke="#b5623f", w=5) + c(-48, 14, 9, "#5b3a2c", "none", 0)
        if claws:
            s += p("M-90,52 q-60,60 -120,40 l-34,-20 m34,20 l-30,16", stroke=INK, w=13) + p("M-90,52 q-60,60 -120,40 l-34,-20 m34,20 l-30,16", stroke="#e9d3ae", w=7)
    return s


def crab():
    s = ""
    for q in (-1, 1):
        for i, (a, l) in enumerate(((-6, 118), (16, 124), (40, 112))):
            x, y = 88 * cos(radians(a)) * q, 40 * sin(radians(a)) + 6
            s += p(f"M{x},{y} l{q * l * .55},{-22 + i * 22} l{q * l * .45},{44 + i * 6}", stroke=INK, w=15) + p(f"M{x},{y} l{q * l * .55},{-22 + i * 22} l{q * l * .45},{44 + i * 6}", stroke="#8f8245", w=9)
    s += p("M-104,-14 Q-70,-74 0,-74 Q70,-74 104,-14 Q86,66 0,74 Q-86,66 -104,-14 Z", "url(#crab)")
    return s + c(-30, -76, 8, "#111") + c(30, -76, 8, "#111") + p("M-34,-34 L-48,14 M34,-34 L48,14 M-16,18 q16,-16 32,0 M0,24 L0,50", stroke="#3f3b1c", w=4)


def ring(x, y, r=9):
    return c(x, y, r, "none", "#2f363b", 6)


def treble(x, y, k=1.0):
    s = ring(0, 0, 8) + p("M0,8 L0,46", stroke="#2f363b", w=8)
    for q in (-1, 1):
        s += p(f"M0,46 Q0,88 {q * 30},84 Q{q * 48},80 {q * 44},50 l{-q * 10},12", stroke="#2f363b", w=7)
    return g(s + p("M0,46 L0,86 q2,10 8,-10", stroke="#2f363b", w=7), x, y, k)


def swivel(x, y, rot=0):
    return g(ring(0, -17, 8) + ring(0, 17, 8) + c(0, 0, 8, "url(#gold)", INK, 3), x, y, 1, rot)


def lead(x, y, k=1.0):
    return g(ring(0, -48, 8) + p("M-8,-38 Q-34,30 0,46 Q34,30 8,-38 Z", "url(#lead)"), x, y, k)


def kernel(x, y, rot=0, k=1.0):
    return g(p("M-22,-24 Q0,-36 22,-24 Q34,8 0,34 Q-34,8 -22,-24 Z", "url(#corn)") + p("M-10,-16 q10,-6 20,0", stroke="#fff6c0", w=5), x, y, k, rot)


def hair(x, y, bait, k=1.0):
    """A hair rig: the bare hook and what hangs from it."""
    s = hook(0, 0, 1, "lsbp") + p("M0,6 L0,120", stroke="#4d7d3a", w=17, more='stroke-dasharray="6 3" style="stroke-linecap:butt"')
    return g(s + p("M4,122 C14,250 34,290 34,352", stroke="#4d7d3a", w=5) + bait + p("M22,498 l24,0", stroke="#d33", w=9), x, y, k)


def fish(name):
    return Image.open(OUT / f"{name}.webp").convert("RGBA").resize((W, H), Image.LANCZOS)


def seabed():
    return p("M0,520 Q200,500 420,520 T840,516 T1200,520 L1200,560 L0,560 Z", "#c9b48a", "#9c8759", 3)


ART = {}


def art(under=None):
    def add(f):
        ART[f.__name__] = f, under
        return f
    return add


# each returns the drawing and its marks: (x, y, Turkish, English) in pixels
@art()
def karides():
    a = hook(250, 90, 1.25) + g(shrimp(head=False), 212, 440, .95, -90) + hook(250, 90, 1.25, "p")
    b = p("M912,-10 L912,132", stroke=LINE) + g(shrimp(), 690, 330, 1, 0) + hook(912, 150, .8, "sbp") + g(p("M176,2 Q208,4 226,14 L222,50 Q196,56 176,58 Z", "url(#shrimp)"), 690, 330)
    return a + b, [(250, 175, "Ölü karides: kuyruktan sokulur, et iğneyi izler", "Dead shrimp: enter at the tail, flesh follows the hook"), (420, 300, "İğne ucu açıkta", "Point left bare"),
                   (920, 345, "Canlı karides: yalnız bir kez, kuyruktan önceki boğum", "Live shrimp: once only, the joint before the tail"), (642, 344, "Beyin: buraya değmeyin", "The brain: keep clear")]


@art()
def mamun():
    return hook(560, 70, 1.35) + g(shrimp("url(#mud)", True, True), 526, 392, .85, -90) + hook(560, 70, 1.35, "p") + wraps(560, 190, 350, 44, 6), \
        [(560, 120, "Kuyruktan sokun", "Enter at the tail"), (560, 270, "Gevşek yem lastiği", "Loose bait elastic"), (744, 300, "Uç bacakların arasından çıkar", "Point comes out between the legs")]


@art()
def borukurdu():
    d = "M560,36 L560,408 A92,92 0 0 0 720,460 C780,400 800,470 860,440 S930,500 990,470"
    return hook(560, 70, 1.35) + tube(d, 40, "#b35a43") + hook(560, 70, 1.35, "p"), \
        [(560, 60, "Kurt misinaya kadar çekilir", "The worm is pulled up onto the line"), (743, 310, "İğne ucu açıkta", "Point left bare"), (940, 466, "1–2 cm kuyruk serbest", "1–2 cm of tail free")]


@art()
def solucan():
    a = hook(260, 80, 1.2) + tube("M260,150 L260,380 A82,82 0 0 0 400,440 C450,400 470,470 520,440", 34, "#c77a6c") + p("M260,230 L260,280", stroke="#e3a596", w=36, more='style="stroke-linecap:butt"') + hook(260, 80, 1.2, "p")
    b = hook(820, 80, 1.2)
    for i in range(5):
        x, y = 822 + (i - 1) * 34, 398 + (30 if 0 < i < 4 else 0)
        b += tube(f"M{x - 60 + i * 8},{y - 130 + i * 14} C{x - 100},{y - 40} {x - 20},{y - 30} {x},{y} S{x + 90},{y + 50} {x + 40 + i * 26},{y + 110 - i * 16}", 25, "#c77a6c")
    return a + b + hook(820, 80, 1.2, "p"), [(260, 190, "Baştan sokup sapa kadar geçirin", "Enter near the head and thread up the shank"), (490, 450, "2–3 cm kuyruk kıvrılsın", "2–3 cm of tail to wriggle"),
                                           (850, 415, "Demet: her solucan ortasından bir kez (yayın)", "Bunch: each worm once through the middle (catfish)")]


@art()
def sulunes():
    b = p("M520,110 Q600,90 606,170 L612,390 Q600,450 556,448 Q512,440 516,380 Z", "url(#flesh)")
    return hook(560, 60, 1.35) + b + hook(560, 60, 1.35, "p") + wraps(562, 150, 390, 48, 9) + p("M840,120 L1010,90 L1040,440 L870,470 Z", "#b79a5e") + p("M856,136 L870,450 M930,110 L952,450", stroke="#7e6636", w=4), \
        [(566, 130, "Sert ayak ucundan başlayın", "Start at the firm foot"), (566, 300, "Lastikle baştan sona", "Elastic from end to end"), (743, 300, "Uç açıkta", "Point bare"), (950, 260, "Sülünesin kabuğu", "The razor clam's shell")]


@art()
def midye():
    b = p("M500,250 Q520,180 580,200 Q660,210 650,320 Q640,420 560,420 Q480,400 500,250 Z", "url(#mussel)") + p("M502,260 Q480,390 560,420 Q640,420 650,320", stroke="#3a2a24", w=14)
    s = p("M850,300 Q880,130 1060,150 Q1130,170 1100,260 Q1040,420 900,400 Q846,380 850,300 Z", "#27364a") + p("M876,300 Q900,170 1050,176 Q1096,190 1076,256 Q1020,380 914,374 Q872,360 876,300 Z", "#cfd8e6", "#6c7b94", 3) + p("M910,300 Q930,220 1030,220 Q1050,260 1000,320 Q930,360 910,300 Z", "url(#mussel)")
    return hook(560, 60, 1.35) + b + hook(560, 60, 1.35, "p") + wraps(574, 225, 400, 74, 8) + s, [(590, 250, "Turuncu et iğnenin çevresinde katlanır", "Orange meat folded round the shank"), (520, 390, "Sert koyu kenardan da geçirin", "Pass through the tough dark rim too"),
                                                                                 (743, 300, "Uç açıkta", "Point bare"), (980, 270, "Et kabuktan bütün çıkarılır", "Take the meat out whole")]


@art()
def yengec():
    return p("M760,-10 L760,90", stroke=LINE) + g(crab(), 560, 290, 1.65) + hook(760, 110, .95, "sbp") + g(p("M80,12 Q92,20 78,40 L52,56 L40,20 Z", "#77703a", "none", 0), 560, 290, 1.65), \
        [(745, 375, "Arka bacağın yuvasından sokun", "Enter at the socket of a back leg"), (890, 270, "Uç yan kenardan çıkar", "Point out at the edge"), (560, 270, "Ortasını delmeyin", "Don't pierce the middle")]


@art()
def yaprak():
    st = "M520,150 Q600,120 640,190 Q700,330 850,400 Q940,440 1020,500 Q880,480 780,440 Q600,380 520,150 Z"
    return hook(560, 70, 1.35) + p(st, "url(#silver)") + p("M560,170 Q640,350 860,430", stroke="#3f7f9f", w=16) + p("M600,170 Q680,330 900,436", stroke="#ffffffa0", w=8) + hook(560, 70, 1.35, "p") + p("M652,499 A92,92 0 0 0 743.6,407.5", stroke="#2f363b", w=20) + p("M652,499 A92,92 0 0 0 743.6,407.5", stroke="#aab6be", w=11), \
        [(566, 170, "Geniş uçtan iki kez geçirin", "Pass twice at the broad end"), (743, 300, "Uç açıkta", "Point bare"), (960, 465, "Sivri uç serbest dalgalanır", "Pointed tip waves freely")]


@art("istavrit")
def canlibalik():
    return hook(28, 160, .6, "lsbp") + hook(255, 55, .5, "lsbp"), \
        [(69, 350, "Sürütmede ve akıntıda: alt ve üst dudaktan", "Trolling or current: through both lips"), (290, 212, "Durarak avlanırken: sırt yüzgecinin önü, omurganın üstü", "Fishing still: in front of the back fin, above the spine")]


@art("sardalya")
def olubalik():
    return p("M1200,170 L890,250 L420,240", stroke="#59636b", w=5) + hook(1010, 196, .6, "sbp", 78) + hook(500, 214, .6, "sbp", 78) + "".join(p(f"M{x},{198 + (x - 560) * .15} q16,{92 - (x - 560) * .16} 0,{184 - (x - 560) * .32}", stroke=k, w=q) for x in range(560, 860, 42) for k, q in (("#ffffff", 5), ("#5b8fb0", 2))), \
        [(960, 270, "Birinci iğne kuyruk kökünde", "First hook at the root of the tail"), (700, 280, "Yumuşak balığı lastikle sarın", "Bind soft fish with elastic"), (430, 280, "İkinci iğne solungacın arkasında", "Second hook behind the gill")]


@art()
def kalamaryem():
    st = "M210,130 L330,130 Q360,300 470,430 L560,510 Q400,470 300,380 Q220,280 210,130 Z"
    return hook(270, 50, 1.2) + p(st, "url(#flesh)") + p("M250,150 Q300,330 470,450", stroke="#e9b9c0", w=6) + hook(270, 50, 1.2, "p") + p("M351.6,431.6 A81.6,81.6 0 0 0 433.2,350", stroke="#2f363b", w=18) + p("M351.6,431.6 A81.6,81.6 0 0 0 433.2,350", stroke="#aab6be", w=10), \
        [(280, 150, "Şerit: geniş uçtan iki kez", "Strip: twice at the broad end"), (520, 480, "Sivri uç dalgalanır", "The tip waves"), (1120, 262, "Canlı kalamar: ön iğne gövdenin sivri ucunda", "Live squid: front hook in the pointed end"), (815, 256, "Arka iğne gözlerin üstünde", "Rear hook above the eyes")]


@art()
def tavuk():
    b = p("M506,150 Q560,120 616,150 L630,240 Q600,300 632,370 L600,440 Q540,450 516,390 Q536,320 510,260 Z", "url(#chick)") + p("M530,170 Q560,300 545,420 M585,160 Q600,300 590,420", stroke="#e0a08a", w=5)
    return hook(560, 60, 1.35) + b + hook(560, 60, 1.35, "p") + p("M880,330 Q950,250 1100,190", stroke=INK, w=34) + p("M880,330 Q950,250 1100,190", stroke="#f6cdbb", w=26), \
        [(566, 220, "Lif yönünde kesilmiş şerit, iki kez geçirilir", "Strip cut along the fibre, passed twice"), (743, 300, "Uç açıkta", "Point bare"), (1000, 235, "Zargana için ince ve uzun", "Thin and long for garfish")]


@art()
def ekmek():
    b = p("M520,170 Q560,150 602,172 Q640,220 690,270 Q730,330 690,400 Q650,470 560,462 Q460,450 450,370 Q450,300 500,250 Q520,220 520,170 Z", "url(#bread)")
    dots = "".join(c(x, y, r, "#d8b57c", "none", 0) for x, y, r in ((520, 330, 9), (570, 290, 6), (620, 350, 10), (560, 400, 8), (640, 420, 6), (490, 390, 6), (660, 320, 6)))
    cr = p("M880,250 L1040,230 L1070,380 L910,410 Z", "url(#bread)") + p("M880,250 L1040,230 L1036,200 L876,222 Z", "#a9692e")
    return hook(560, 60, 1.35) + b + dots + hook(560, 60, 1.35, "p") + cr, [(560, 185, "Yalnız burayı sıkın", "Squeeze only here"), (520, 420, "Alt taraf kabarık kalsın", "Leave the rest fluffy"), (743, 300, "Uç serbest", "Point free"), (960, 215, "Yüzeyde: kabuklu küp", "On the surface: a cube with crust")]


@art()
def hamur():
    b = p("M540,180 Q560,160 582,180 Q600,260 680,320 Q740,400 660,460 Q560,500 480,440 Q440,370 500,300 Q536,250 540,180 Z", "url(#dough)")
    return hook(560, 60, 1.35) + b + p("M510,350 q20,-30 40,-40", stroke="#fffbe8", w=10) + hook(560, 60, 1.35, "p"), [(562, 210, "Sapta ince", "Thin at the shank"), (560, 430, "Kıvrımda kalın: armut biçimi", "Thick at the bend: a pear"), (743, 300, "Uç hafifçe açıkta", "Point just showing")]


@art()
def misir():
    a = hook(270, 60, 1.25) + kernel(290, 420, -30, 1.25) + kernel(355, 455, 0, 1.25) + kernel(420, 415, 35, 1.25) + hook(270, 60, 1.25, "p")
    return a + hair(830, 40, kernel(34, 392, 0, 1.1) + kernel(34, 450, 180, 1.1), .95), [(355, 455, "Tanenin kalın kabuğundan, ucu açık", "Through the thick skin, point bare"), (862, 440, "Saç köstek: taneler ipte, iğne boş", "Hair rig: grains on the hair, hook bare")]


@art()
def boili():
    return hair(540, 30, c(34, 422, 66, "url(#boil)") + c(14, 400, 12, "#f0a888", "none", 0), 1), [(541, 90, "Düğümsüz düğüm", "Knotless knot"), (676, 230, "İğne tamamen boş", "Hook quite bare"), (574, 450, "Delinip ipe dizilen boili", "Boilie drilled and threaded"), (574, 528, "Durdurucu", "Stop")]


@art()
def sackostek():
    return hair(540, 30, kernel(34, 392, 0, 1.15) + kernel(34, 455, 180, 1.15), 1), [(541, 90, "Sapa 7–8 tur sarılan düğümsüz düğüm", "Knotless knot, 7–8 turns round the shank"), (570, 330, "Saç: yemle kıvrım arası yarım santim", "The hair: half a centimetre from bend to bait"), (574, 528, "Durdurucu yemi tutar", "The stop holds the bait")]


@art()
def kurtcuk():
    def m(x, y, r):
        return g(p("M-34,-120 Q-46,20 -28,90 Q0,130 28,90 Q46,20 30,-120 Q0,-140 -34,-120 Z", "url(#flesh)") + "".join(p(f"M-36,{i} q36,14 74,0", stroke="#cdb994", w=4) for i in range(-90, 90, 26)) + c(-8, 100, 4, "#6b4a2a", "none", 0), x, y, 1.1, r)
    return hook(520, 70, 1.3) + m(610, 470, -62) + m(740, 440, -100) + hook(520, 70, 1.3, "p"), [(640, 440, "Yalnız küt uçtaki deriden ince bir tutam", "Just a nip of skin at the blunt end"), (697, 290, "Uç açıkta", "Point bare")]


@art()
def suluk():
    return hook(420, 60, 1.3) + tube("M560,430 C640,380 700,520 800,440 S960,360 1060,430", 52, "#4a4a30", "#00000040", 12) + c(566, 430, 46, "url(#leech)") + c(566, 430, 20, "#6c6c48") + hook(420, 60, 1.3, "p") + p("M508.4,473.4 A88.4,88.4 0 0 0 596.8,385", stroke="#2f363b", w=19) + p("M508.4,473.4 A88.4,88.4 0 0 0 596.8,385", stroke="#aab6be", w=10), \
        [(566, 430, "Büyük arka vantuzdan bir kez", "Once through the large rear sucker"), (597, 280, "Uç açıkta", "Point bare"), (900, 420, "Gövde serbest yüzer", "The body swims freely")]


@art()
def cekirge():
    s = p("M180,-6 L300,-170 L420,60", stroke=INK, w=20) + p("M180,-6 L300,-170 L420,60", stroke="#7fa53a", w=12)
    s += p("M-110,-30 Q-140,30 -90,50 L330,40 Q420,20 340,-6 Q120,-60 -60,-50 Q-96,-54 -110,-30 Z", "url(#green)") + p("M-10,-50 Q200,-80 400,-20 Q200,10 20,0 Z", "#c7d98a") + p("M-52,-52 L-40,46", stroke="#4d6b20", w=6) + p("M6,-46 L10,44", stroke="#4d6b20", w=6)
    s += c(-92, -10, 13, "#1c2410") + p("M-100,-40 q-60,-60 -130,-60 M-96,-44 q-40,-80 -90,-100", stroke=INK, w=4) + p("M-20,46 l-30,60 m60,-60 l10,64 m60,-66 l30,60", stroke="#4d6b20", w=9)
    return g(s, 470, 340, 1.25) + p("M436,-10 L436,106", stroke=LINE) + hook(436, 118, .62, "sbp") + g(p("M-20,-44 L6,-46 L10,10 L-24,10 Z", "#8fb347", "none", 0), 470, 340, 1.25), \
        [(450, 300, "Başın arkasındaki sert yakadan", "At the hard collar behind the head"), (520, 235, "Kanat altından çıkar", "Out under the wings"), (640, 385, "Karnına değmeyin", "Keep clear of the belly")]


@art()
def dut():
    b = "".join(c(x, y, 34, "url(#berry)", "#1c0616", 3) + c(x - 9, y - 10, 7, "#b56a9a", "none", 0) for x, y in ((520, 220), (580, 210), (640, 225), (490, 275), (550, 270), (610, 270), (668, 285), (500, 335), (560, 330), (622, 332), (672, 345), (520, 392), (582, 392), (640, 396), (552, 445), (610, 446)))
    return hook(560, 40, 1.35) + p("M582,190 q10,-60 50,-80", stroke="#6f8f3a", w=12) + b + hook(560, 40, 1.35, "p"), [(575, 190, "Sap tarafından sokun", "Enter at the stalk"), (743, 270, "Uç yandan azıcık çıkar", "Point shows slightly at the side")]


@art()
def peynir():
    b = p("M470,260 L640,230 L680,420 L510,460 Z", "url(#cheese)") + p("M470,260 L520,210 L684,186 L640,230 Z", "#fff3c4") + p("M640,230 L684,186 L722,370 L680,420 Z", "#d6a83a") + c(540, 330, 12, "#d6a83a", "none", 0) + c(600, 390, 9, "#d6a83a", "none", 0)
    return hook(560, 40, 1.35) + b + hook(560, 40, 1.35, "p"), [(560, 220, "1 cm'lik küp, köşesinden", "A 1 cm cube, through a corner"), (743, 270, "Uç açıkta", "Point bare")]


@art()
def yemlastigi():
    b = p("M510,150 Q560,120 612,150 Q640,300 606,430 Q560,460 516,430 Q486,300 510,150 Z", "url(#mussel)")
    return hook(560, 60, 1.35) + b + hook(560, 60, 1.35, "p") + wraps(561, 160, 410, 60, 11) + p("M620,200 Q800,120 930,250", stroke="#5b8fb0", w=3) + c(980, 300, 78, "#e9eef2") + c(980, 300, 52, "#5b8fb0") + c(980, 300, 20, "#e9eef2"), \
        [(561, 180, "Sapın üstünden aşağı, sonra geri", "Down from the top of the shank and back"), (743, 300, "Ucu sarmayın", "Don't wrap the point"), (980, 300, "Düğüm yok: çekip koparın", "No knot: pull until it snaps")]


@art()
def capari():
    s = p("M70,-10 L70,40 M70,80 L70,470", stroke=LINE, w=5) + swivel(70, 60) + lead(70, 505, .9)
    s = p("M-10,110 L1090,110", stroke=LINE, w=5) + swivel(60, 110, 90) + g(lead(0, 0, 1.2), 1118, 112, 1, -90)
    for i in range(5):
        x = 170 + i * 190
        s += p(f"M{x},110 Q{x + 16},160 {x + 10},206", stroke=LINE, w=4) + c(x, 110, 7, "#d33") + g("".join(p(f"M0,0 Q{q},70 {q * 1.6},150", stroke=k, w=7) for q, k in ((-26, "#fff"), (-14, "#ffd9e4"), (0, "#fff"), (12, "#ff9db5"), (24, "#fff"))), x + 10, 222) + hook(x + 10, 220, .62, "sbp") + c(x + 10, 226, 11, "#d33", INK, 3)
    return s, [(60, 110, "Fırdöndü: ana misina buraya", "Swivel: your line goes here"), (370, 170, "Kısa yan köstek", "Short side leader"), (560, 330, "Tüylü iğne", "Feathered hook"), (1118, 112, "En altta kurşun", "Lead at the end")]


@art()
def kasik():
    b = p("M250,280 Q330,170 620,170 Q900,180 950,280 Q900,390 620,392 Q330,390 250,280 Z", "url(#silver)") + p("M320,260 Q500,190 800,210", stroke="#ffffff", w=16) + p("M640,392 Q860,390 950,280 Q900,180 760,174 Q880,280 640,392 Z", "url(#gold)", "none", 0)
    return p("M-10,280 L180,280", stroke=LINE) + swivel(196, 280, 90) + b + ring(262, 280, 14) + ring(940, 280, 14) + g(treble(0, 0, 1.5), 960, 280, 1, -90), \
        [(196, 280, "Fırdöndü misinanın burulmasını önler", "The swivel stops line twist"), (600, 250, "Bükük metal yalpalar ve parlar", "Bent metal wobbles and flashes"), (1050, 280, "Üçlü iğne", "Treble hook")]


@art()
def donerkasik():
    return p("M-10,300 L130,300", stroke=LINE) + swivel(150, 300, 90) + p("M170,300 L900,300", stroke="#59636b", w=7) + p("M270,290 Q360,90 600,130 Q640,190 540,240 Q400,300 270,290 Z", "url(#silver)") + p("M340,240 Q430,150 560,150", stroke="#fff", w=12) + c(660, 300, 24, "url(#red)") + p("M690,270 L820,264 Q850,300 820,336 L690,330 Z", "url(#gold)") + g(treble(0, 0, 1.6), 905, 300, 1, -90) + "".join(p(f"M930,300 Q1010,{300 + q} 1090,{300 + q * 1.5}", stroke=k, w=7) for q, k in ((-40, "#d33"), (-18, "#fff"), (18, "#fff"), (40, "#d33"))), \
        [(150, 300, "Klipsli fırdöndü", "Snap swivel"), (480, 190, "Mil çevresinde dönen levha", "Blade turning round the wire"), (740, 300, "Atış için ağırlık", "Weight for casting")]


@art()
def jig():
    b = p("M300,280 Q420,180 700,200 Q880,220 960,280 Q880,340 700,356 Q420,370 300,280 Z", "url(#back)") + c(370, 270, 17, "#fff") + c(370, 270, 8, "#111") + p("M450,300 Q650,330 880,290", stroke="#ffffffb0", w=12)
    return p("M-10,280 L236,280", stroke=LINE) + ring(262, 280, 18) + b + ring(300, 280, 12) + ring(956, 280, 12) + g(p("M0,0 q30,40 60,66", stroke="#d8c23a", w=9) + hook(60, 66, .6, "sbp", -30), 262, 290), \
        [(262, 280, "Misina üst halkaya", "Line to the top ring"), (330, 400, "Asist iğne: ipte serbest sallanır", "Assist hook: swings on a cord"), (650, 250, "Ağır, balık biçimli gövde", "Heavy, fish-shaped body")]


@art()
def rapala():
    b = p("M280,270 Q400,170 660,190 Q880,210 1000,262 Q880,330 660,350 Q400,360 280,270 Z", "url(#back)") + c(370, 250, 20, "#fff") + c(370, 250, 10, "#111") + p("M470,215 l24,60 M560,204 l24,70 M650,204 l24,70 M740,212 l22,62", stroke="#2f5f7a", w=8)
    return p("M-10,262 L246,266", stroke=LINE) + p("M306,300 L200,410 Q240,430 270,410 L352,322 Z", "#dcecf4c0", INK, 4) + b + ring(262, 268, 12) + treble(520, 352, 1.2) + treble(800, 330, 1.2) + ring(1004, 264, 9), \
        [(262, 268, "İlmekli düğüm: serbest sallansın", "Loop knot: let it swing"), (240, 400, "Dudak: daldırır ve sallar", "Lip: makes it dive and wobble"), (520, 420, "Üçlü iğneler", "Treble hooks")]


@art()
def suustu():
    b = p("M250,200 Q300,250 250,330 Q500,380 760,330 Q920,300 980,262 Q900,220 760,200 Q500,150 250,200 Z", "url(#back)") + p("M250,200 Q300,250 250,330 Q232,264 250,200 Z", "url(#red)") + c(360, 236, 20, "#fff") + c(360, 236, 10, "#111")
    w = p("M0,300 Q60,280 120,300 T240,300 M1000,300 Q1060,280 1120,300 T1240,300", stroke="#4f9dc4", w=8) + "".join(c(x, y, r, "#cfe9f5", "#4f9dc4", 3) for x, y, r in ((200, 190, 12), (160, 230, 9), (215, 140, 8), (130, 170, 7)))
    return p("M-10,180 L240,262", stroke=LINE) + b + w + treble(520, 352, 1.2) + treble(900, 306, 1.1), [(262, 262, "Oyuk ağız su sıçratır", "Hollow mouth throws water"), (1080, 292, "Gövde yüzeyde kalır", "The body stays on the surface")]


@art()
def silikon():
    b = p("M330,250 Q360,190 470,196 Q700,200 860,262 Q960,270 1000,200 Q1060,180 1050,270 Q1040,350 960,350 Q930,310 860,310 Q700,370 470,350 Q350,346 330,250 Z", "url(#rubber)")
    h = p("M300,270 L640,270 Q760,280 756,200 Q748,140 690,130 l10,30", stroke="#2f363b", w=15) + p("M300,270 L640,270 Q760,280 756,200 Q748,140 690,130 l10,30", stroke="#aab6be", w=7)
    return p("M290,-10 L290,190", stroke=LINE) + h + b + p("M640,270 Q700,276 730,262", stroke="#2f363b60", w=9, more='stroke-dasharray="14 10"') + p("M752,222 Q756,140 690,130 l10,30", stroke="#2f363b", w=15) + p("M752,222 Q756,140 690,130 l10,30", stroke="#aab6be", w=7) + c(286, 268, 62, "url(#lead)") + ring(290, 200, 13) + c(262, 256, 14, "#fff") + c(262, 256, 7, "#111"), \
        [(336, 270, "Burnun tam ortasından girer", "Enters the very middle of the nose"), (752, 215, "İşaretli yerde sırttan çıkar", "Comes out of the back at the mark"), (560, 330, "Gövde dümdüz", "Body dead straight"), (1030, 270, "Kuyruk en yavaş sarışta bile oynar", "Tail works on the slowest retrieve")]


@art()
def egi():
    b = p("M250,250 Q360,140 560,190 Q760,240 940,300 Q760,360 560,350 Q340,350 250,250 Z", "url(#red)") + "".join(p(f"M{x},{y} q14,60 0,{h}", stroke="#ffd2a8", w=7) for x, y, h in ((420, 176, 160), (520, 190, 155), (620, 214, 128), (720, 244, 96)))
    pins = "".join(p(f"M940,300 q50,{q} 70,{q * 1.6 - 6} q8,-24 -14,-26", stroke="#2f363b", w=6) for q in (-46, -26, -6, 18, 38, 56))
    return p("M-10,190 L226,240", stroke=LINE) + p("M430,350 L470,430 L560,440 L520,350 Z", "url(#lead)") + p("M520,200 Q600,110 720,140 Q640,170 600,212 Z", "#ffffffc0") + b + pins + c(330, 230, 20, "#ffe08a") + c(330, 230, 10, "#111") + ring(240, 244, 12), \
        [(240, 244, "Klips burundaki halkaya", "Clip to the ring on the nose"), (500, 400, "Kurşun: burnu aşağıda süzülür", "Lead: it glides nose down"), (1000, 300, "Kancasız iğne tacı", "Crown of barbless pins")]


@art()
def ipek():
    s = "".join(p(f"M330,280 C{480},{280 + q * .4} {620 + abs(q)},{280 + q * 1.2} {900 - abs(q) * .6},{280 + q}", stroke=k, w=6) for q, k in zip(range(-150, 151, 20), ["#ffb52e", "#ff8a1e", "#ffd76a", "#fff0b8"] * 5))
    return p("M-10,280 L300,280", stroke=LINE) + s + c(326, 280, 20, "#d33") + ring(296, 280, 11), [(300, 280, "1–2 m köstek", "1–2 m leader"), (700, 230, "İplikler minik dişlere dolanır; iğne yok", "Threads tangle in the tiny teeth; no hook")]


@art()
def sinek():
    s = hook(0, 0, 1.3, "sbp") + p("M0,50 L0,300", stroke="#6b4a2a", w=36) + p("M0,60 L0,300", stroke="#d8a24a", w=36, more='stroke-dasharray="6 22" style="stroke-linecap:butt"')
    s += "".join(p(f"M0,44 Q{q},{20 + abs(q) * .1} {q * 1.5},{70 - abs(q) * .3}", stroke="#8a5a2c", w=5) for q in range(-90, 91, 18)) + p("M-6,60 Q-80,170 -60,300 Q-20,200 0,70 Z", "#e6eef2d0") + p("M6,60 Q90,150 84,270 Q30,190 0,70 Z", "#e6eef2d0") + p("M0,300 l-14,90 m14,-90 l4,96 m-4,-96 l20,88", stroke="#8a5a2c", w=5) + c(0, 34, 18, "#2b2f33")
    return p("M-10,300 L310,300", stroke=LINE) + g(s, 330, 300, 1.15, -90), [(380, 300, "Baş: köstek buraya bağlanır", "Head: tie the leader here"), (400, 210, "Boyun tüyü bacakları andırır", "Hackle looks like legs"), (600, 300, "İplik gövde", "Body of thread")]


@art()
def ahtapotzoka():
    return p("M560,-10 L560,70", stroke=LINE, w=6) + ring(560, 84, 13) + p("M560,96 L560,360", stroke="#59636b", w=12) + g(crab(), 560, 210, 1.15) + p("M500,330 L620,330 L640,400 L480,400 Z", "url(#lead)") + "".join(p(f"M{560 + q * 20},396 Q{560 + q * 40},530 {560 + q * 130},500 Q{560 + q * 170},470 {560 + q * 150},430 l{-q * 8},24", stroke="#2f363b", w=13) for q in (-1, 1)), \
        [(560, 200, "Yengeç ya da taklidi", "Crab or a copy of one"), (560, 370, "Dibe indiren kurşun", "Lead to take it down"), (700, 470, "Büyük çatal iğne", "Large double hooks")]


@art()
def diptakimi():
    s = seabed() + p("M420,-10 L420,60 M420,95 L420,470", stroke=LINE, w=6) + swivel(420, 78)
    for y, b in ((170, 1), (270, 1), (370, 1)):
        s += c(420, y, 8, "#d33") + p(f"M420,{y} Q500,{y - 10} 560,{y + 4}", stroke=LINE, w=4) + g(hook(0, 0, .34, "sbp"), 566, y + 4, 1, -75) + c(650, y + 10, 16, "url(#shrimp)")
    return s + lead(420, 490, .9), [(420, 78, "Fırdöndü: ana misina", "Swivel: main line"), (500, 165, "10–20 cm yan köstek", "10–20 cm side leader"), (420, 320, "Köstek arası 25–30 cm", "25–30 cm between leaders"), (420, 490, "Kurşun dipte", "Lead on the bottom")]


@art()
def gezer():
    s = seabed() + p("M-10,60 Q200,330 330,470 L520,488", stroke=LINE, w=6) + g(p("M-60,0 Q-30,-34 0,-34 Q30,-34 60,0 Q30,34 0,34 Q-30,34 -60,0 Z", "url(#lead)") + p("M-60,0 L60,0", stroke="#cfd6da", w=5), 400, 476, 1, 6) + c(490, 486, 12, "#d33") + swivel(530, 490, 90)
    return s + p("M556,490 Q760,500 900,470", stroke=LINE, w=4) + g(hook(0, 0, .5, "sbp"), 906, 470, 1, -75) + tube("M930,470 L1010,492 Q1060,500 1100,480", 20, "#b35a43"), [(400, 476, "Delikli kurşun misinada kayar", "Drilled lead slides on the line"), (490, 486, "Boncuk düğümü korur", "Bead protects the knot"), (530, 490, "Fırdöndü kurşunu durdurur", "Swivel stops the lead"), (760, 492, "60–150 cm ince köstek", "60–150 cm thin leader")]


@art()
def samandira():
    w = p("M0,150 Q60,130 120,150 T240,150 T360,150 T480,150 T600,150 T720,150 T840,150 T960,150 T1080,150 T1200,150", stroke="#4f9dc4", w=6)
    s = p("M0,20 Q300,20 556,120", stroke=LINE, w=4) + p("M560,240 L560,430", stroke=LINE, w=4) + p("M556,40 L564,40 L566,120 Q600,170 560,240 Q520,170 554,120 Z", "url(#red)") + p("M530,160 Q520,190 560,240 Q600,190 590,160 Z", "#fff") + w
    s += c(560, 290, 15, "url(#lead)") + c(560, 330, 12, "url(#lead)") + c(560, 366, 9, "url(#lead)") + hook(560, 440, .3, "sbp") + c(580, 526, 20, "url(#dough)") + p("M469,83 l18,18 m0,-18 l-18,18", stroke="#d33", w=7)
    return s, [(478, 92, "Durdurucu derinliği belirler", "The stop sets the depth"), (560, 80, "Yalnız renkli uç görünür", "Only the coloured tip shows"), (560, 310, "Saçma kurşunlar: büyük üstte", "Split shot: big ones on top"), (575, 500, "40–60 cm köstek ve yem", "40–60 cm leader and bait")]


@art()
def bombarda():
    w = p("M0,240 Q60,220 120,240 T240,240 T360,240 T480,240 T600,240 T720,240 T840,240 T960,240 T1080,240 T1200,240", stroke="#4f9dc4", w=6)
    b = p("M210,250 Q300,170 420,190 Q520,206 560,250 Q520,294 420,310 Q300,330 210,250 Z", "#e4f3fac0") + p("M232,262 L548,262 Q500,296 420,306 Q310,320 232,262 Z", "#7fc0e0", "none", 0) + p("M210,250 L560,250", stroke="#59636b", w=5)
    return p("M-10,120 L210,250", stroke=LINE) + b + w + c(586, 252, 11, "#d33") + swivel(624, 254, 90) + p("M650,256 Q800,290 940,286", stroke=LINE) + g(hook(0, 0, .42, "sbp"), 946, 286, 1, -75) + p("M960,290 Q1040,330 1120,300 Q1050,300 990,276 Z", "url(#silver)", INK, 3), \
        [(400, 285, "Üçte iki su: ağırlık verir", "Two thirds water: gives weight"), (586, 252, "Boncuk ve fırdöndü", "Bead and swivel"), (800, 284, "1–2 m köstek", "1–2 m leader"), (1040, 305, "Yem yüzeye yakın", "Bait near the surface")]


@art()
def surf():
    s = seabed() + p("M150,520 L330,60", stroke="#3a3f44", w=14) + p("M330,60 L345,20", stroke="#d33", w=8) + p("M345,20 Q700,60 820,470", stroke=LINE, w=5) + lead(826, 482, .8)
    s += p("M826,440 Q940,500 1010,496", stroke=LINE, w=4) + g(hook(0, 0, .35, "sbp"), 1012, 494, 1, -75) + tube("M1030,496 L1090,510", 16, "#b35a43") + p("M400,240 Q460,215 520,240 T640,240 T760,240 T880,240 T1000,240 T1120,240 T1240,240", stroke="#4f9dc4", w=6)
    return s, [(345, 25, "Dik kamış: vuruşu ucundan izleyin", "Rod upright: watch the tip"), (620, 150, "8–10 m şok misina", "8–10 m shock leader"), (826, 470, "80–150 g kurşun", "80–150 g lead"), (930, 490, "1–2 m köstek", "1–2 m leader")]


@art()
def igne():
    s = hook(330, 60, 1.5)
    for i, (k, t) in enumerate(((.3, "No 16"), (.45, "No 8"), (.62, "No 1"), (.85, "4/0"))):
        x = 665 + i * 122
        s += hook(x, 170, k, "sbp") + f'<text x="{x + 30 * k + 14}" y="140" font-family="sans-serif" font-size="30" font-weight="bold" fill="{INK}" text-anchor="middle">{t}</text>'
    return s, [(330, 45, "Göz: misina buraya", "Eye: the line goes here"), (330, 250, "Sap", "Shank"), (430, 535, "Kıvrım", "Bend"), (522, 330, "Tırnak: ezilirse balık kolay bırakılır", "Barb: flatten it for easy release"), (790, 60, "Numara büyüdükçe iğne küçülür; 1/0'dan sonra büyür", "Higher number, smaller hook; from 1/0 it grows")]


def draw(i):
    f, under = ART[i]
    svg, marks = f()
    b = subprocess.run(["rsvg-convert", "-w", str(W), "-h", str(H)], input=f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}">{DEFS}{svg}</svg>'.encode(), capture_output=True, check=True).stdout
    im = Image.open(BytesIO(b)).convert("RGBA")
    if under:
        im = Image.alpha_composite(fish(under), im)
    if i == "kalamaryem":  # a whole live squid beside the strip
        q = fish("kalamar").resize((600, 280), Image.LANCZOS)
        im.alpha_composite(q, (600, 130))
        over = hook(780, 105, .5, "lsbp") + hook(1085, 118, .5, "lsbp")
        b = subprocess.run(["rsvg-convert", "-w", str(W), "-h", str(H)], input=f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}">{over}</svg>'.encode(), capture_output=True, check=True).stdout
        im = Image.alpha_composite(im, Image.open(BytesIO(b)).convert("RGBA"))
    im.save(OUT / f"b_{i}.webp", quality=82, method=6)
    return [[round(x / W, 3), round(y / H, 3), en, tr] for x, y, tr, en in marks]


def main():
    f = OUT / "baits.json"
    out = json.loads(f.read_text(encoding="utf-8")) if len(sys.argv) > 1 and f.exists() else {}
    ids = sys.argv[1:] or list(ART)
    with Pool() as q:
        out.update(zip(ids, q.map(draw, ids)))
    f.write_text("{\n" + ",\n".join(f"{json.dumps(k)}: {json.dumps(v, ensure_ascii=False)}" for k, v in out.items()) + "\n}\n", encoding="utf-8")
    print(len(out), "pictures", sum(x.stat().st_size for x in OUT.glob("b_*.webp")) // 1024, "KB")


if __name__ == "__main__":
    main()
