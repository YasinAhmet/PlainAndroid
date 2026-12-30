"""The side panel: pages with a way back. A page is a function that fills the panel; the map mode and the trekking mode each
keep their own stack of pages. After going back there is a way forward, until another page is opened."""
import gi
gi.require_version("Gtk", "4.0")
from gi.repository import Graphene, Gtk  # noqa: E402

from .lang import tr  # noqa: E402
from .widgets import bar, button, label  # noqa: E402


class Panel(Gtk.Box):
    def __init__(self, win):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, width_request=340)
        self.win = win
        self.top = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, margin_top=8, margin_start=12, margin_end=12)
        self.body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, margin_start=12, margin_end=12, margin_bottom=16)
        self.scroll = Gtk.ScrolledWindow(vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER, child=self.body)
        self.append(self.top)
        self.append(self.scroll)
        self.pages, self.token, self.refresh = [], 0, None
        self.ahead = []  # the pages "back" was pressed on, the nearest last
        self.on_home = None  # called when the pages start anew
        self.dirty = False  # pages were taken off without drawing the one below

    def _clear(self, box):
        while c := box.get_first_child():
            box.remove(c)

    # ---- for pages
    def head(self, title, sub=None, start=None):
        """The page's title, with a way back unless it is the first page."""
        self._clear(self.top)
        h = Gtk.Box(spacing=8)
        if len(self.pages) > 1:
            h.append(button(icon="go-previous-symbolic", tip=tr("Back", "Geri"), on_click=self.back, css=("flat", "circular")))
        if self.ahead:
            h.append(button(icon="go-next-symbolic", tip=tr("Forward", "İleri"), on_click=self.forward, css=("flat", "circular")))
        if start:
            h.append(start)
        v = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, valign=Gtk.Align.CENTER, hexpand=True)
        t = label(title, "head", wrap=True)
        v.append(t)
        if sub:
            v.append(label(sub, "sub", wrap=True))
        h.append(v)
        self.top.append(h)

    def fill(self, *widgets):
        """Replaces the page's content."""
        self._clear(self.body)
        self.add(*widgets)

    def add(self, *widgets):
        for w in widgets:
            if w:
                self.body.append(w)

    def contents(self, parts):
        """The page's sections, [(name, widget)], as buttons that stay above it."""
        def to(w):
            ok, at = w.compute_point(self.body, Graphene.Point())
            if ok:
                self.scroll.get_vadjustment().set_value(at.y)
        self.top.append(bar(*(button(n, lambda w=w: to(w), css=("chip",)) for n, w in parts if w), spacing=4))

    # ---- moving between pages
    def show(self, page, *args):
        """Opens a page on top of the current one. Every page function gets the panel's token: work that finishes after the
        page was left compares it and gives up."""
        if self.pages:
            self.pages[-1][2] = self.scroll.get_vadjustment().get_value()
        self.pages.append([page, args, 0])
        self.ahead = []
        self._draw(0)

    def find(self, page):
        """Where in the stack a page is, or None."""
        return next((i for i, x in enumerate(self.pages) if x[0] == page), None)

    def cut(self, page):
        """Takes off what is above a page, without drawing it; False when it is not open."""
        i = self.find(page)
        if i is None:
            return False
        self.dirty = self.dirty or i < len(self.pages) - 1
        if i < len(self.pages) - 1:
            self.ahead = []
        del self.pages[i + 1:]
        return True

    def back_to_top(self):
        """Draws the page that is on top now."""
        self._draw(self.pages[-1][2])

    def home(self, page, *args):
        if self.on_home:
            self.on_home()
        self.pages, self.ahead = [[page, args, 0]], []
        self._draw(0)

    def replace(self, page, *args):
        """Shows another page in place of the current one."""
        self.pages.pop()
        self.show(page, *args)

    def back(self):
        if len(self.pages) > 1:
            self.pages[-1][2] = self.scroll.get_vadjustment().get_value()
            self.ahead.append(self.pages.pop())
            self._draw(self.pages[-1][2])
            return True
        return False

    def forward(self):
        if self.ahead:
            self.pages[-1][2] = self.scroll.get_vadjustment().get_value()
            self.pages.append(self.ahead.pop())
            self._draw(self.pages[-1][2])

    def again(self):
        """Draws the page anew (times went on, data changed), keeping its place."""
        if self.pages:
            self._draw(self.scroll.get_vadjustment().get_value())

    def _draw(self, at):
        self.token += 1
        self.refresh, self.dirty = None, False
        page, args, _ = self.pages[-1]
        page(*args)
        t = self.token

        left = [20]  # frames: the new page has its height only after it was laid out

        def scroll(*_):
            v = self.scroll.get_vadjustment()
            left[0] -= 1
            if t != self.token or left[0] < 18 and v.get_value() not in (0, set_to[0]):
                return False  # another page, or the user scrolls already
            v.set_value(at)
            set_to[0] = v.get_value()
            return abs(set_to[0] - at) > 1 and left[0] > 0
        set_to = [0]
        self.scroll.get_vadjustment().set_value(0)
        if at:
            self.add_tick_callback(scroll)
