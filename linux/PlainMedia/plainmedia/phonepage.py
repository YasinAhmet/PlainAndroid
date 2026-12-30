"""The Phone page: bringing the songs of the phone and of this computer together."""
import time

from gi.repository import Adw, GLib, Gtk

from . import feeds
from .lang import tr
from .pagebase import Page, pill
from .widgets import bg, box, label


class PhonePage(Page):
    root = "phone"

    def __init__(self, win):
        super().__init__(win, tr("Phone", "Telefon"))
        self.ps, s = win.app.phone, win.app.settings
        self.now, self.spin = label("", "dim", wrap=True, hexpand=True), Adw.Spinner(width_request=18, height_request=18)
        self.switch = Adw.SwitchRow(title=tr("Sync with the phone", "Telefonla eşitle"), active=s["phone"],
                                    subtitle=tr("On: Plain Media on your phone finds this computer on the home network while this app is open",
                                                "Açık: bu uygulama açıkken telefonundaki Plain Media bu bilgisayarı ev ağında bulur"))
        self.switch.connect("notify::active", lambda *_: self.turn(self.switch.get_active()))
        opts = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE, css_classes=["boxed-list"])
        opts.append(self.switch)
        self.code, self.hint = label("", "page-title", selectable=True), label("", "dim", wrap=True)
        self.connect_ = pill(tr("Connect a phone", "Telefon bağla"), "list-add-symbolic", self.ps.new_code, "suggested-action")
        self.phones = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE, css_classes=["boxed-list"], valign=Gtk.Align.START)
        self.names = pill(tr("Artists and albums from YouTube", "Sanatçı ve albümleri YouTube'dan al"), "view-refresh-symbolic", self.fix)
        note = label(tr("On the phone: Plain Media → Music → ⋮ → Sync with the computer. Songs only one side has are copied to the other; the same song is not copied twice. "
                        "Your own files are copied as they are and never downloaded from YouTube. Nothing is deleted: a song you delete on one side only comes back with the next sync.\n\n"
                        "Artists and albums are listed as YouTube Music names them, so a file of yours joins the album it belongs to. The files themselves are not changed.",
                        "Telefonda: Plain Media → Müzik → ⋮ → Bilgisayarla eşitle. Yalnızca bir tarafta olan şarkılar öbürüne kopyalanır; aynı şarkı iki kez kopyalanmaz. "
                        "Kendi dosyaların olduğu gibi kopyalanır, YouTube'dan indirilmez. Hiçbir şey silinmez: tek tarafta sildiğin şarkı sonraki eşitlemede geri gelir.\n\n"
                        "Sanatçı ve albümler YouTube Music'teki adlarıyla listelenir; böylece kendi dosyan ait olduğu albüme girer. Dosyaların kendisi değişmez."), "dim", wrap=True)
        inner = box(opts, box(self.spin, self.now, spacing=10), box(self.connect_, self.names, spacing=8), self.code, self.hint, self.phones, note,
                    vertical=True, spacing=14, margin_end=10, margin_bottom=14)
        self.body.append(label(tr("Phone", "Telefon"), "page-title"))
        self.body.append(Gtk.ScrolledWindow(child=inner, vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER))
        self.shape = None
        self.connect("hidden", lambda *_: self.show in self.ps.listeners and self.ps.listeners.remove(self.show))
        self.connect("showing", lambda *_: self.show in self.ps.listeners or self.ps.listeners.append(self.show))
        self.ps.listeners.append(self.show)
        self.show()

    def reload(self):
        self.show()

    def turn(self, on):
        self.win.app.settings["phone"] = on
        self.ps.start() if on else self.ps.stop()
        self.show()

    def show(self):
        ps = self.ps
        on = bool(ps.server)
        self.spin.set_visible(ps.active)
        self.now.set_label(ps.error or ps.text)
        self.now.get_parent().set_visible(bool(ps.error or ps.text))
        self.connect_.set_sensitive(on)
        code = ps.shown_code
        self.code.set_label(code)
        self.code.set_visible(bool(code))
        self.hint.set_label(tr(f"Type this code on the phone. It works for ten minutes. This computer's address: {ps.address}", f"Bu kodu telefona yaz. On dakika geçerlidir. Bu bilgisayarın adresi: {ps.address}"))
        self.hint.set_visible(bool(code))
        if code:
            GLib.timeout_add_seconds(max(1, int(ps.code_until - time.time()) + 1), lambda: self.show() or GLib.SOURCE_REMOVE)
        shape = [(p["id"], p["name"], p["last"]) for p in ps.d["phones"]]
        self.phones.set_visible(bool(shape))
        if shape != self.shape:
            self.shape = shape
            self.phones.remove_all()
            for id_, name, last in shape:
                r = Adw.ActionRow(title=GLib.markup_escape_text(name), subtitle=tr("synced ", "eşitlendi: ") + feeds.ago(last) if last else tr("Not synced yet", "Henüz eşitlenmedi"))
                b = Gtk.Button(icon_name="user-trash-symbolic", css_classes=["flat"], valign=Gtk.Align.CENTER, tooltip_text=tr("Forget this phone", "Bu telefonu unut"))
                b.connect("clicked", lambda _b, i=id_, n=name: self.win.confirm(tr(f"Forget {n}?", f"{n} unutulsun mu?"), tr("The songs stay on both sides.", "Şarkılar iki tarafta da kalır."), tr("Forget", "Unut"), lambda: self.ps.forget(i)))
                r.add_suffix(b)
                self.phones.append(r)

    def fix(self):
        ps = self.ps
        self.names.set_sensitive(False)

        def done(n, err):
            self.names.set_sensitive(True)
            ps._say(err or tr(f"{n} songs are listed under YouTube's names now", f"{n} şarkının adı YouTube'a göre düzeltildi"), False)
            self.win.app._phone_songs()
        ps._say(tr("Comparing covers…", "Kapaklar karşılaştırılıyor…"))
        bg(lambda: ps.fix_names(lambda n, of: ps._say(tr(f"Artists and albums from YouTube: {n}/{of}", f"Sanatçı ve albümler YouTube'dan: {n}/{of}"))), done)
