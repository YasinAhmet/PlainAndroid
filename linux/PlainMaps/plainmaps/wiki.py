"""The fishing guide as a wiki: texts whose highlighted words open a page, articles on baits, lures, rigs and skills, and their index."""
from functools import lru_cache

from gi.repository import Adw, Gdk, GLib, Graphene, Gsk, Gtk, Pango

from . import fishing
from .fishing import both, marks, plain
from .lang import tr
from .mapview import rect, rgba
from .store import shared
from .widgets import bar, button, label, note, row, section

KINDS = (("fish", ("Fish", "Balıklar")), ("bait", ("Baits", "Yemler")), ("lure", ("Lures", "Yapay yemler")), ("rig", ("Rigs", "Takımlar")), ("skill", ("Skills", "Teknikler")))


@lru_cache(48)
def _texture(name, width):
    """A picture of shared/maps/fish, or None where it is missing."""
    from PIL import Image
    try:
        with Image.open(shared(f"fish/{name}.webp")) as i:
            i = i.convert("RGBA").resize((width, width * 560 // 1200), Image.LANCZOS)
    except OSError:
        return None
    return Gdk.MemoryTexture.new(i.width, i.height, Gdk.MemoryFormat.R8G8B8A8, GLib.Bytes.new(i.tobytes()), i.width * 4)


class Plate(Gtk.Widget):
    """A drawing on its light plate; [points]: marks (x, y, text) to number."""
    __gtype_name__ = "PlainMapPlate"

    def __init__(self, name, width=0, points=()):
        super().__init__(hexpand=not width, valign=Gtk.Align.CENTER, halign=Gtk.Align.FILL if not width else Gtk.Align.CENTER)
        self.width, self.points, self.pic = width, points, _texture(name, 192 if width else 1000)

    def do_get_request_mode(self):
        return Gtk.SizeRequestMode.HEIGHT_FOR_WIDTH

    def do_measure(self, way, size):
        if way == Gtk.Orientation.HORIZONTAL:
            return self.width or 200, self.width or 320, -1, -1
        n = (self.width or (size if size > 0 else 320)) * 560 // 1200
        return n, n, -1, -1

    def do_snapshot(self, s):
        w, h = self.get_width(), self.get_height()
        whole, shape = rect(0, 0, w, h), Gsk.RoundedRect()
        shape.init_from_rect(whole, 6 if self.width else 11)
        s.push_rounded_clip(shape)
        s.append_color(rgba(0xC8D4DA), whole)
        if self.pic:
            s.append_texture(self.pic, whole)
        s.pop()
        for i, (x, y, _) in enumerate(self.points):
            self._disc(s, x * w, y * h, 10, 0xFFFFFF)
            self._disc(s, x * w, y * h, 8.6, 0x0B3A5C)
            l = self.create_pango_layout(str(i + 1))
            l.set_font_description(Pango.FontDescription("Sans Bold 8"))
            tw, th = l.get_pixel_size()
            s.save()
            s.translate(Graphene.Point().init(x * w - tw / 2, y * h - th / 2))
            s.append_layout(l, rgba(0xFFFFFF))
            s.restore()

    @staticmethod
    def _disc(s, x, y, r, color):
        q, c = rect(x - r, y - r, 2 * r, 2 * r), Gsk.RoundedRect()
        c.init_from_rect(q, r)
        s.push_rounded_clip(c)
        s.append_color(rgba(color), q)
        s.pop()


class Wiki:
    def __init__(self, mode):
        self.mode = mode

    @property
    def g(self):
        return self.mode.g

    @property
    def panel(self):
        return self.mode.win.panel

    def open(self, id):
        """Opens what a link names: a fish, an article, a group of them, or the index ("guide")."""
        p = self.panel
        if id in self.g.fish:
            # a fish is judged for the place the page before it was about
            page, args, _ = p.pages[-1]
            p.show(self.mode.fish, self.g.fish[id], *(args[1:] if page == self.mode.fish else self.mode.view.center))
        elif id in self.g.wiki:
            p.show(self.article, id)
        elif id == "guide":
            p.show(self.index)
        else:
            p.show(self.group, id)
        return True

    # ---- parts of pages
    def text(self, text, *css):
        """A text with its [[id|words]] as links."""
        out, at, ink = [], 0, "#4FD0E0" if Adw.StyleManager.get_default().get_dark() else "#0B7285"
        for m in fishing.LINK.finditer(text):
            out += [GLib.markup_escape_text(text[at:m.start()]), f'<a href="{m[1]}"><span foreground="{ink}" background="{ink}" background_alpha="16%">{GLib.markup_escape_text(m[2])}</span></a>']
            at = m.end()
        w = label("", *(css or ("wiki",)), wrap=True)
        w.set_markup("".join(out) + GLib.markup_escape_text(text[at:]))
        w.connect("activate-link", lambda _, uri: self.open(uri))
        return w

    def path(self, kind, name):
        """ "Guide › Baits › Shrimp": where the page stands. """
        w = self.text(f"[[guide|{tr('Guide', 'Rehber')}]]  ›  [[{kind}|{tr(*dict(KINDS)[kind])}]]  ›  {name}", "sub")
        w.set_margin_top(6)
        w.set_margin_bottom(6)
        return w

    def _picture(self, id):
        name = id if id in self.g.fish else f"b_{id}" if self.g.wiki[id].pic else None
        return Plate(name, 88) if name else Gtk.Image(icon_name="accessories-dictionary-symbolic", width_request=88, height_request=41)

    def cards(self, ids):
        """Pages side by side, each with its picture."""
        def card(i):
            x = self.g.wiki.get(i) or self.g.fish[i]
            v = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
            v.append(self._picture(i))
            v.append(label(x.name.split(" (")[0], "sub", xalign=0.5, max_width_chars=11))
            b = Gtk.Button(child=v, css_classes=["card-link"], tooltip_text=x.name)
            b.connect("clicked", lambda *_: self.open(i))
            return b
        return bar(*map(card, dict.fromkeys(ids))) if ids else None

    def drawing(self, name):
        """A picture with its numbers and what they say; nothing where it is missing."""
        if not _texture(name, 1000):
            return []
        m = marks(name)
        return [Plate(name, 0, m), note("\n".join(f"{i + 1}  {t}" for i, (_, _, t) in enumerate(m)))]

    def hooking(self, f):
        """How a fish's baits go on the hook: what suits it, and the first bait's drawing."""
        t = both(f.hook)
        l = [i for i in fishing.links(t + both(f.bait)) if i in self.g.wiki and self.g.wiki[i].kind in ("bait", "lure") and self.g.wiki[i].pic]
        if not l:
            return [self.text(t)]
        return [self.text(t), *self.drawing("b_" + l[0]), bar(button(self.g.wiki[l[0]].name.split(" (")[0] + tr(": step by step", ": adım adım"), lambda: self.open(l[0])))]

    def _row(self, x):
        return row(x.name, plain(both(x.about)), self._picture(x.id), None, lambda: self.open(x.id), wrap=True)

    def _fish(self, ids):
        la, lo = self.mode.view.center
        l = sorted((self.g.fish[i] for i in ids), key=lambda f: 2 if f.closed_now(la, lo) else 0 if f.in_season() else 1)
        return [self.mode._fish_row(f, la, lo) for f in l]

    # ---- pages
    def _start(self, *head):
        self.panel.head(*head)
        self.mode.view.overlay()
        self.mode.view.set_mark()

    def article(self, id):
        x, p = self.g.wiki[id], self.panel
        kind = {"bait": tr("Bait", "Yem"), "lure": tr("Lure", "Yapay yem"), "rig": tr("Rig", "Takım"), "skill": tr("Skill", "Teknik")}[x.kind]
        steps, keep = {"bait": (tr("Putting it on the hook", "İğneye nasıl takılır?"), tr("Finding and keeping it", "Bulma ve saklama")),
                       "lure": (tr("Tying and working it", "Nasıl bağlanır ve oynatılır?"), tr("Choosing one", "Seçerken")),
                       "rig": (tr("Setting it up", "Nasıl kurulur?"), tr("When to use it", "Ne zaman kullanılır?")),
                       "skill": (tr("Step by step", "Adım adım"), tr("Beware", "Dikkat"))}[x.kind]
        self._start(x.both, kind)
        p.fill(self.path(x.kind, x.name), self.text(both(x.about)), section(steps), *(self.drawing("b_" + id) if x.pic else ()),
               *(self.text(f"{i}.  {t}") for i, t in enumerate(both(x.steps).split(" • "), 1)), section(keep), self.text(both(x.keep)),
               section((tr("Fish it concerns", "İlgili balıklar") if x.kind == "skill" else tr("Fish it is for", "Hangi balıklar için")) + f" ({len(x.fish)})"), *self._fish(x.fish))
        if x.see:
            p.add(section(tr("See also", "Ayrıca bakın")), self.cards(x.see))
        p.add(note(tr("How baits are hooked and rigs are tied is anglers' general knowledge. The drawings are simplified.", "Yem takma ve takım kurma anlatımları genel balıkçılık bilgisidir. Çizimler sadeleştirilmiştir."), "sub"))

    def group(self, kind):
        l = self._fish(self.g.fish) if kind == "fish" else [self._row(x) for x in self.g.wiki.values() if x.kind == kind]
        name = tr(*dict(KINDS)[kind])
        self._start(name, tr(f"{len(l)} pages", f"{len(l)} madde"))
        self.panel.fill(self.text(f"[[guide|{tr('Guide', 'Rehber')}]]  ›  {name}", "sub"), *l)

    def index(self, query=""):
        n, p = len(self.g.fish) + len(self.g.wiki), self.panel
        self._start(tr("Fishing guide", "Balıkçılık rehberi"), tr(f"{n} pages · highlighted words are links", f"{n} madde · renkli sözcükler bağlantıdır"))
        entry = Gtk.SearchEntry(placeholder_text=tr("Search the guide", "Rehberde ara"), text=query, margin_top=6)
        found = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        here = p.pages[-1]

        def fill(*_):
            while c := found.get_first_child():
                found.remove(c)
            here[1] = (entry.get_text(),)  # kept for coming back
            if entry.get_text().strip():
                pages, fish = self.g.search(entry.get_text())
                l = [*map(self._row, pages), *self._fish(f.id for f in fish)] or [note(tr("Nothing found.", "Bir şey bulunamadı."))]
            else:
                l = []
                for k, names in KINDS:
                    ids = ["cipura", "levrek", "lufer", "sazan", "turna", "kalamar"] if k == "fish" else [x.id for x in self.g.wiki.values() if x.kind == k]
                    l += [self.text(f"{tr(*names)} · {len(self.g.fish) if k == 'fish' else len(ids)}   [[{k}|{tr('all', 'tümü')} ›]]", "section"), self.cards(ids[:6])]
            for w in l:
                found.append(w)
        entry.connect("search-changed", fill)
        fill()
        p.fill(entry, found)
