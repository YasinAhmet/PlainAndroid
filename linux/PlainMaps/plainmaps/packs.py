"""Search packs: several place names searched in one go ("Shops - common": a101, migros, bim, şok), and the types of places a search looks for."""
from gi.repository import Adw, Gtk

from . import osm
from .lang import tr
from .widgets import bar, button, label, note, row, section

TYPES = ((osm.FOOD, "Food & drink", "Yeme içme"), (osm.GROCERY, "Groceries & bakeries", "Market ve fırınlar"), (osm.SHOP, "Other shops", "Diğer dükkânlar"), (osm.HEALTH, "Health & pharmacies", "Sağlık ve eczaneler"),
         (osm.MONEY, "Banks & ATMs", "Banka ve ATM'ler"), (osm.TRANSPORT, "Transport & fuel", "Ulaşım ve akaryakıt"), (osm.CULTURE, "Culture & sights", "Kültür ve gezilecek yerler"), (osm.LODGING, "Hotels", "Oteller"),
         (osm.WORSHIP, "Places of worship", "İbadet yerleri"), (osm.EDUCATION, "Schools & libraries", "Okul ve kütüphaneler"), (osm.PUBLIC, "Public services", "Kamu hizmetleri"), (osm.LEISURE, "Parks & sport", "Park ve spor"),
         (osm.SETTLEMENT, "Neighbourhoods & towns", "Mahalle ve ilçeler"), (osm.OTHER, "Other", "Diğer"))


def split(text):
    """The names in a text, one per line or between commas."""
    return list(dict.fromkeys(t for x in text.replace("\n", ",").split(",") if (t := x.strip())))


def put(packs, name, terms, old=None):
    """The packs with one changed ([old]: its name before) or a new one first."""
    at = next((i for i, p in enumerate(packs) if p["name"] == (old or name)), 0)
    l = [p for p in packs if p["name"] not in (name, old)]
    l.insert(min(at, len(l)), {"name": name, "terms": terms})
    return l


class Packs:
    def __init__(self, finder):
        self.finder, self.win = finder, finder.win

    @property
    def all(self):
        l = self.win.settings["searches"]
        if not isinstance(l, list):
            return [{"name": tr("Shops - common", "Marketler - yaygın"), "terms": ["a101", "migros", "bim", "şok"]}]
        return [p for p in l if isinstance(p, dict) and isinstance(p.get("name"), str) and isinstance(p.get("terms"), list) and p["terms"]]

    def save(self, l):
        self.win.settings["searches"] = l

    def home(self, panel):
        """The first page's part: a pack is one click away."""
        panel.add(section(tr("Search packs", "Arama paketleri")),
                  bar(*(button(p["name"], lambda p=p: self.finder.run(p), "system-search-symbolic", tip=", ".join(p["terms"]), css=("chip",)) for p in self.all),
                      button(icon="document-edit-symbolic", tip=tr("New pack, edit or delete", "Yeni paket, düzenle ya da sil"), on_click=lambda: panel.show(self.page), css=("flat", "chip")), spacing=4))

    def page(self):
        p = self.win.panel
        p.head(tr("Search packs", "Arama paketleri"), tr("Several searches in one click", "Tek tıkla birkaç arama"))
        p.fill(bar(button(tr("New pack", "Yeni paket"), lambda: self.edit(), "list-add-symbolic")))
        for x in self.all:
            p.add(row(x["name"], ", ".join(x["terms"]), None, button(icon="document-edit-symbolic", tip=tr("Edit", "Düzenle"), on_click=lambda x=x: self.edit(x), css=("flat", "circular")), lambda x=x: self.finder.run(x)))

    def edit(self, old=None, add=()):
        """Makes a pack or changes [old]."""
        name = Gtk.Entry(text=old["name"] if old else "", placeholder_text=tr("Pack name, e.g. Shops - common", "Paket adı, ör. Marketler - yaygın"))
        text = Gtk.TextView(wrap_mode=Gtk.WrapMode.WORD_CHAR, accepts_tab=False, top_margin=8, bottom_margin=8, left_margin=8, right_margin=8)
        text.get_buffer().set_text("\n".join([*(old["terms"] if old else ()), *add]))
        text.update_property([Gtk.AccessibleProperty.LABEL], [tr("Names to search for", "Aranacak adlar")])
        v = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        for w in (name, label(tr("Names, one per line or with commas:", "Adlar, her satıra bir tane ya da virgülle:"), "sub"), Gtk.ScrolledWindow(child=text, min_content_height=110, css_classes=["card-row", "noteedit"]),
                  note(tr("Whole words in place names and brands: “şok” won't find “sokak”.", "Yer adlarında ve markalarda tam kelime: “şok” “sokak”ı bulmaz."), "sub")):
            v.append(w)
        d = Adw.AlertDialog(heading=tr("Edit pack", "Paketi düzenle") if old else tr("New pack", "Yeni paket"), extra_child=v)
        d.add_response("no", tr("Cancel", "Vazgeç"))
        if old:
            d.add_response("delete", tr("Delete", "Sil"))
            d.set_response_appearance("delete", Adw.ResponseAppearance.DESTRUCTIVE)
        d.add_response("yes", tr("Save", "Kaydet"))
        d.set_response_appearance("yes", Adw.ResponseAppearance.SUGGESTED)
        d.set_default_response("yes")
        name.set_activates_default(True)

        def terms():
            b = text.get_buffer()
            return split(b.get_text(*b.get_bounds(), False))
        text.get_buffer().connect("changed", lambda *_: d.set_response_enabled("yes", bool(terms())))
        d.set_response_enabled("yes", bool(terms()))

        def answer(_, r):
            if r == "yes" and (l := terms()):
                n = name.get_text().strip() or ", ".join(l[:3])
                self.save(put(self.all, n, l, old and old["name"]))
                self.finder.run({"name": n, "terms": l})
            elif r == "delete":
                self.save([p for p in self.all if p["name"] != old["name"]])
                if self.finder.pack and self.finder.pack["name"] == old["name"]:
                    self.finder.close()
                else:
                    self.win.panel.again()
        d.connect("response", answer)
        d.present(self.win)

    def add_button(self, q):
        """Puts a typed search into a pack."""
        v, pop = Gtk.Box(orientation=Gtk.Orientation.VERTICAL), Gtk.Popover()

        def add(p):
            pop.popdown()
            if not p:
                return self.edit(add=(q,))
            self.save(put(self.all, p["name"], list(dict.fromkeys([*p["terms"], q]))))
            self.win.toast(tr(f"Added to {p['name']}", f"{p['name']} paketine eklendi"))
        v.append(label(tr(f"Add “{q}” to…", f"“{q}” şuna eklensin…"), "sub"))
        for p in (*self.all, None):
            v.append(button(p["name"] if p else tr("New pack…", "Yeni paket…"), lambda p=p: add(p), css=("flat",)))
        pop.set_child(v)
        return Gtk.MenuButton(label=tr("+ Pack", "+ Paket"), popover=pop, css_classes=["chip"], tooltip_text=tr("Add this search to a pack", "Bu aramayı bir pakete ekle"))

    def types_button(self):
        """Which types of places are looked for; asked again when the list is closed."""
        f, v, pop = self.finder, Gtk.Box(orientation=Gtk.Orientation.VERTICAL), Gtk.Popover()
        checks = [(c, Gtk.CheckButton(label=tr(en, t), active=f.cats is None or c in f.cats)) for c, en, t in TYPES]

        def all_(on):
            for _, b in checks:
                b.set_active(on)
        v.append(bar(button(tr("All", "Tümü"), lambda: all_(True), css=("flat",)), button(tr("None", "Hiçbiri"), lambda: all_(False), css=("flat",))))
        for _, b in checks:
            v.append(b)

        def closed(*_):
            on = {c for c, b in checks if b.get_active()}
            on = None if len(on) in (0, len(TYPES)) else on
            if on != f.cats:
                f.cats = on
                f.again()
        pop.set_child(v)
        pop.connect("closed", closed)
        n = len(TYPES)
        return Gtk.MenuButton(label=tr("Place types", "Yer türleri") + (f" ({len(f.cats)}/{n})" if f.cats else ""), popover=pop, css_classes=["chip", *(("accent",) if f.cats else ())])
