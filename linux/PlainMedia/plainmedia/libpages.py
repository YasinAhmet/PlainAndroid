"""The library: songs, artists, albums, genres, folders and videos on this computer, and the tools that keep it tidy."""
from collections import Counter
import os
from pathlib import Path

from gi.repository import Gtk

from . import tags, tidy
from .lang import tr
from .model import Card, fold, sort_key
from .pagebase import Page, end, head, list_buttons, pill
from .widgets import CardGrid, Cover, ItemList, Loader, RowList, bg, box, label, menu_button, tick, toggles


SORTS = [("title", "A–Z", lambda x: sort_key(x[0].title)), ("new", None, lambda x: -x[1]), ("artist", None, lambda x: (sort_key(x[0].artist), sort_key(x[0].album))),
         ("album", None, lambda x: (sort_key(x[0].album) or "\uffff", sort_key(x[0].title))), ("long", None, lambda x: -x[0].dur), ("plays", None, None)]


class LibraryPage(Page):
    """Songs and videos on this computer: downloads and everything else in the Music and Videos folders."""
    root = "library"

    def __init__(self, win):
        super().__init__(win, tr("Library", "Kitaplık"))
        self.items, self.kind, self.group = [], "songs", None
        names = {"title": "A–Z", "new": tr("Newest", "En yeni"), "artist": tr("Artist", "Sanatçı"), "album": tr("Album", "Albüm"), "long": tr("Longest", "En uzun"),
                 "plays": tr("Most played", "En çok çalınan")}
        self.sorts = Gtk.DropDown.new_from_strings([names[s[0]] for s in SORTS])
        self.sorts.set_tooltip_text(tr("Sort songs by", "Şarkıları sırala"))
        self.sorts.set_selected(next((i for i, s in enumerate(SORTS) if s[0] == win.app.settings["sort"]), 0))
        self.sorts.connect("notify::selected", self.sorted_)
        self.filter = Gtk.SearchEntry(placeholder_text=tr("Filter", "Süz"), width_chars=6, max_width_chars=16)
        self.filter.connect("search-changed", lambda *_: self.fill())
        self.tg = toggles([("songs", tr("Songs", "Şarkılar")), ("artists", tr("Artists", "Sanatçılar")), ("albums", tr("Albums", "Albümler")),
                           ("genres", tr("Genres", "Türler")), ("folders", tr("Folders", "Klasörler")), ("videos", tr("Videos", "Videolar"))], "songs", self.show)
        self.count = label("", "label-dim", hexpand=True)
        self.body.append(head(self, None, label(tr("Library", "Kitaplık"), "page-title"), self.count,
                              pill(tr("Play", "Çal"), "media-playback-start-symbolic", lambda: win.player.play_list(self.list.tracks, 0, False), "suggested-action"),
                              pill(tr("Shuffle", "Karıştır"), "media-playlist-shuffle-symbolic", lambda: win.player.play_list(self.list.tracks, -1, True)),
                              menu_button("view-more-symbolic", tr("Library tools", "Kitaplık araçları"), self.menu),
                              end(self, self.filter, self.sorts)))
        self.body.append(self.tg)
        self.loader = Loader()
        self.list, self.videos, self.synced = self.songs(()), ItemList(win), []
        self.add_list(self.videos)
        self.body.append(self.loader)
        self.reload()

    def reload(self):
        app = self.win.app

        def build(r):
            self.items, self.vids = r
            self.sync_albums()
            return self.fill(True)
        self.loader.load(lambda: (app.library.scan(), app.library.videos(app.videos)), build)

    def sync_albums(self):
        """The extra albums of tidy.py, when they are switched on; covers are compared in the background."""
        s, ts = self.win.app.settings, [x[0] for x in self.items]
        self.synced = tidy.by_names(ts) if s["sync_names"] else []
        if s["sync_covers"]:
            d = self.win.app.downloads

            def picture(t):
                f = t.key if t.local else d.file(t.key)
                return f and (tags.read(f) or {}).get("thumb")

            def done(r, err):
                if not err and self.get_root():
                    self.synced = (tidy.by_names(ts) if s["sync_names"] else []) + r
                    if self.kind == "albums":
                        self.fill()
            bg(lambda: tidy.by_covers(ts, tidy.cover_hashes(ts, picture)), done)

    def menu(self, m):
        win, s = self.win, self.win.app.settings

        def flip(key):
            s[key] = not s[key]
            self.sync_albums()
            if self.kind == "albums":
                self.fill()
        m.add(tr("Open the Music folder", "Müzik klasörünü aç"), win.open_music_folder)
        m.section()
        m.add(tr("Find duplicates…", "Kopyaları bul…"), lambda: win.nav.push(DuplicatesPage(win)))
        m.add(tr("Tidy up folders…", "Klasörleri düzenle…"), lambda: win.nav.push(OrganisePage(win)))
        m.add(tr("Trash", "Çöp kutusu"), lambda: win.nav.push(TrashPage(win)))
        m.section()
        m.add(tr("Albums from equal covers", "Aynı kapaklılardan albüm yap"), lambda: flip("sync_covers"), on=s["sync_covers"])
        m.add(tr("Albums from shared titles", "Ortak adlılardan albüm yap"), lambda: flip("sync_names"), on=s["sync_names"])
        m.section()
        m.add(tr("Add missing covers to downloads", "İndirilenlerin eksik kapaklarını ekle"), lambda: win.mend("cover"))
        m.add(tr("Find albums of downloads", "İndirilenlerin albümlerini bul"), lambda: win.mend("album"))

    def sorted_(self, *_):
        self.win.app.settings["sort"] = SORTS[self.sorts.get_selected()][0]
        self.fill()

    def show(self, kind):
        self.kind = kind
        self.fill()

    def fill(self, building=False):
        q = fold(self.filter.get_text())
        items = [x for x in self.items if not q or q in fold(x[0].title + x[0].artist + x[0].album)]
        h = self.win.app.history
        items.sort(key=SORTS[self.sorts.get_selected()][2] or (lambda x: -h.plays(x[0].key)))
        ts = [x[0] for x in items]
        self.list.set_tracks(ts)
        self.count.set_label(tr(f"{len(ts)} songs", f"{len(ts)} şarkı"))
        if self.kind == "videos":
            vs = [v for v in self.vids if not q or q in fold(v.title + v.channel)]
            self.videos.set_tracks(vs)
            self.count.set_label(tr(f"{len(vs)} videos", f"{len(vs)} video"))
            w = self.videos if vs else tr("No videos here yet.\nDownload one from YouTube, or put files in your Videos folder.", "Henüz video yok.\nYouTube'dan indir ya da Videolar klasörüne dosya koy.")
        elif not self.items:
            w = tr("No songs here yet.\nDownload some, or put files in your Music folder.", "Henüz şarkı yok.\nŞarkı indir ya da Müzik klasörüne dosya koy.")
        elif not ts:
            w = tr("Nothing matches the filter.", "Süzgece uyan şarkı yok.")
        elif self.kind == "songs":
            w = self.list
        else:
            w = CardGrid(self.groups(ts), self.open_group)
        if building:
            return w
        self.loader.show(w)

    def groups(self, ts):
        kind = self.kind
        unknown = {"artists": tr("Unknown artist", "Bilinmeyen sanatçı"), "genres": tr("No genre", "Türü yok")}.get(kind, "")
        root, d = str(self.win.app.library.root), self.win.app.downloads
        added = {x[0].key: x[1] for x in self.items}
        by = {}
        for t in ts:
            if kind == "folders":
                key = name = os.path.relpath(os.path.dirname(t.key if t.local else d.file(t.key) or root), root)
            else:
                name = {"artists": tidy.lead(t.artist), "albums": t.album, "genres": t.genre}[kind] or unknown
                key = tidy.album_key(name) if kind == "albums" else fold(name) or name
            if name:
                by.setdefault(key, (name, []))[1].append(t)
        rows = list(by.values())
        if kind == "genres":  # a genre with one or two songs isn't worth a card
            small = [t for n, l in rows if len(l) < 3 and n != unknown for t in l]
            rows = [r for r in rows if len(r[1]) >= 3 or r[0] == unknown] + ([(tr("Other", "Diğer"), small)] if small else [])
        if kind == "albums":
            ones = [l[0] for n, l in rows if len(l) == 1]
            if len(ones) > 3:
                rows = [r for r in rows if len(r[1]) > 1]
            shown = {t.key for t in ts}
            rows += [(n, l) for n, l in ((n, [t for t in l if t.key in shown]) for n, l in self.synced) if len(l) > 1]
        newest = self.win.app.settings["sort"] == "new"
        rows.sort(key=lambda r: -max(added.get(t.key, 0) for t in r[1]) if newest else sort_key(r[0]))
        if kind == "albums" and len(ones) > 3:
            rows.append((tr("Single songs", "Tek şarkılar"), ones))
        out = []
        for name, l in rows:
            c = Card(kind[:-1], "", name, tr(f"{len(l)} songs", f"{len(l)} şarkı"), next((t.thumb for t in l if t.thumb), ""))
            if kind == "albums":
                l = sorted(l, key=lambda t: (t.no or 1 << 20, sort_key(t.title)))
                who = Counter(tidy.lead(t.artist) for t in l).most_common(1)[0]
                c.subtitle = who[0] if who[1] == len(l) else who[0] + tr(" & more", " ve diğerleri") if who[1] * 2 >= len(l) else tr("Various artists", "Çeşitli sanatçılar")
            elif kind == "folders":
                c.title = tr("Music", "Müzik") if name == "." else os.path.basename(name)
                c.subtitle = " • ".join(x for x in (os.path.dirname(name), c.subtitle) if x)
            c.tracks = l
            out.append(c)
        return out

    def open_group(self, card):
        self.win.nav.push(GroupPage(self.win, card))


class GroupPage(Page):
    """An artist or album of the library."""

    def __init__(self, win, card):
        super().__init__(win, card.title)
        self.kind = card.kind
        lst = self.songs(card.tracks)
        cover = Cover(110, round_=card.kind == "artist")
        cover.set(card.thumb)
        self.body.append(head(self, cover, label(card.title, "page-title"), label(card.subtitle, "dim"), *list_buttons(win, lambda: lst.tracks, card.title)))
        self.body.append(lst)


class CheckRow:
    def __init__(self, key, title, info, value, on=True):
        self.key, self.title, self.info, self.value, self.on = key, title, info, value, on


class CheckList(RowList):
    """Rows to tick, all ticked at first. [chosen] are the ticked ones."""

    def __init__(self, win, rows):
        super().__init__(win, hexpand=True)
        self.sel, self.on_count = {r.key for r in rows if r.on}, lambda: None
        self.set_tracks(rows)

    def activate_row(self, i):
        pass

    def _count(self):
        self.on_count()

    def _setup(self, _, item):
        r = Gtk.Box(spacing=12, css_classes=["track-row"])
        r.tick, r.title, r.info = tick(), label(""), label("", "label-dim")
        r.append(r.tick)
        r.append(box(r.title, r.info, vertical=True, hexpand=True))
        item.set_child(r)

    def _bind(self, _, item):
        r, r.t = item.get_child(), item.get_item().t
        r.title.set_label(r.t.title)
        r.info.set_label(r.t.info)
        r.info.set_tooltip_text(r.t.info)
        self.rows.add(r)
        self._tick(r)

    def _state(self, r):
        self._tick(r)


class CheckPage(Page):
    """A list to tick and a button that acts on it."""

    def __init__(self, win, title, note, *extra):
        super().__init__(win, title)
        self.sub, self.go = label(note, "dim", wrap=True), Gtk.Button(css_classes=["pill", "suggested-action"], valign=Gtk.Align.CENTER, visible=False)
        self.go.connect("clicked", lambda *_: self.act(self.list.chosen))
        self.all = Gtk.Button(label=tr("All / none", "Tümü / hiçbiri"), css_classes=["pill"], valign=Gtk.Align.CENTER, visible=False)
        self.all.connect("clicked", lambda *_: self.list._all())
        self.body.append(head(self, None, label(title, "page-title"), self.sub, self.go, self.all, *extra))
        self.loader = Loader()
        self.body.append(self.loader)
        self.reload()

    def reload(self):
        self.loader.load(self.find, self.build)

    def build(self, rows):
        self.go.set_visible(bool(rows))
        self.all.set_visible(bool(rows))
        if not rows:
            return self.nothing
        self.list = CheckList(self.win, rows)
        self.list.on_count = self.counted
        self.counted()
        return self.list

    def counted(self):
        ch = self.list.chosen
        self.go.set_label(self.text(ch))
        self.go.set_sensitive(bool(ch))


def mb(n):
    return f"{n / 1e9:.2f} GB" if n >= 1e9 else f"{n / 1e6:.1f} MB"


class DuplicatesPage(CheckPage):
    def __init__(self, win):
        self.nothing = tr("No duplicates found.", "Kopya bulunamadı.")
        super().__init__(win, tr("Duplicates", "Kopyalar"), tr("The same song more than once: equal files, or the same title, artist and length. The best copy stays; ticked ones go to the trash.",
                                                             "Aynı şarkının birden çok kopyası: birebir aynı dosyalar ya da adı, sanatçısı ve süresi aynı olanlar. En iyisi kalır, işaretliler çöp kutusuna gider."))

    def find(self):
        fs = self.win.app.library.files()
        tidy.add_hashes(fs)
        return [CheckRow(f.path, f"{f.t.artist} – {f.t.title}" if f.t.artist else f.t.title,
                         f"{f.rel} ({mb(f.size)})  →  {tr('stays', 'kalan')}: {k.rel} ({mb(k.size)})" + (tr(" · identical", " · birebir aynı") if same else ""), (f, k)) for f, k, same in tidy.duplicates(fs)]

    def text(self, ch):
        return tr(f"Move {len(ch)} to the trash ({mb(sum(r.value[0].size for r in ch))})", f"{len(ch)} dosyayı çöpe taşı ({mb(sum(r.value[0].size for r in ch))})")

    def act(self, ch):
        def go():
            gone, err = tidy.trash([r.value[0].path for r in ch])
            to, gone = {}, set(gone)
            for r in ch:
                f, k = r.value
                if f.path in gone:
                    new = tidy.plain_name(k.path, f.path) if not k.saved else None
                    if new and k.path not in to and not os.path.exists(new):
                        os.rename(k.path, new)
                        to[k.path] = new
                    to[f.path] = k.t.key if k.saved else to.get(k.path, k.path)
            self.win.files_moved(to)
            self.win.toast(err or tr(f"{len(gone)} moved to the trash", f"{len(gone)} dosya çöpe taşındı"))
            self.reload()
        self.win.confirm(tr("Move the ticked copies to the trash?", "İşaretli kopyalar çöpe taşınsın mı?"), tr("Playlists use the kept copy from then on.", "Listeler bundan sonra kalan kopyayı kullanır."), tr("Move", "Taşı"), go)


class OrganisePage(CheckPage):
    def __init__(self, win):
        self.nothing = tr("Everything is in its place.", "Her şey yerli yerinde.")
        self.undo = pill(tr("Undo the last run", "Son düzenlemeyi geri al"), "edit-undo-symbolic", self.back)
        super().__init__(win, tr("Tidy up folders", "Klasörleri düzenle"),
                         tr("Moves your music to Music/LocalMusic/<Artist>/<Album>/. This is the plan: untick what should stay. This app's downloads, recordings and short sounds are left alone.",
                            "Müziklerini Müzik/LocalMusic/<Sanatçı>/<Albüm>/ düzenine taşır. Bu yalnızca plan: yerinde kalacakların işaretini kaldır. Bu uygulamanın indirdikleri, ses kayıtları ve kısa sesler olduğu yerde kalır."), self.undo)

    def find(self):
        moves, _ = tidy.organise(self.win.app.library.files())
        return [CheckRow(f.path, Path(f.rel).name, f"{os.path.dirname(f.rel) or '.'}  →  {rel}", (f, rel)) for f, rel in moves]

    def build(self, rows):
        self.undo.set_visible(bool(tidy.read(tidy.UNDO, [])))
        return super().build(rows)

    def text(self, ch):
        return tr(f"Move {len(ch)} files", f"{len(ch)} dosyayı taşı")

    def act(self, ch):
        def done(r, err):
            self.win.files_moved(r or {})
            self.win.toast(err or tr(f"{len(r)} files moved", f"{len(r)} dosya taşındı"))
            self.reload()
        bg(lambda: tidy.apply_moves(self.win.app.library.root, [r.value for r in ch]), done)

    def back(self):
        def done(r, err):
            self.win.files_moved(r or {})
            self.win.toast(err or tr(f"{len(r)} files moved back", f"{len(r)} dosya geri taşındı"))
            self.reload()
        bg(tidy.undo_moves, done)


class TrashPage(CheckPage):
    def __init__(self, win):
        self.nothing = tr("The trash holds nothing from your music and video folders.", "Çöp kutusunda müzik ve video klasörlerinden bir şey yok.")
        self.erase = pill(tr("Delete for good…", "Kalıcı olarak sil…"), "user-trash-symbolic", self.delete)
        super().__init__(win, tr("Trash", "Çöp kutusu"), tr("Only files that came from your music and video folders.", "Yalnızca müzik ve video klasörlerinden gelen dosyalar."), self.erase)

    def find(self):
        app = self.win.app
        return [CheckRow(e[0], Path(e[1]).name, f"{e[1]} · {e[2].replace('T', ' ')[:16]} · {mb(e[3])}", e, on=False) for e in tidy.trashed([app.library.root, app.videos])]

    def build(self, rows):
        self.erase.set_visible(bool(rows))
        return super().build(rows)

    def counted(self):
        super().counted()
        self.erase.set_sensitive(bool(self.list.chosen))

    def text(self, ch):
        return tr(f"Put {len(ch)} back", f"{len(ch)} dosyayı geri koy")

    def act(self, ch):
        n = tidy.restore([r.value for r in ch])
        self.win.toast(tr(f"{n} files are back", f"{n} dosya geri kondu"))
        self.reload()

    def delete(self):
        ch = self.list.chosen

        def go():
            tidy.erase([r.value for r in ch])
            self.reload()
        self.win.confirm(tr(f"Delete {len(ch)} files for good?", f"{len(ch)} dosya kalıcı olarak silinsin mi?"), tr("This can't be undone.", "Bu geri alınamaz."), tr("Delete", "Sil"), go)
