"""YouTube's side of the window: search, channels, playlists, the feed, custom feeds and followed channels."""
import time

from gi.repository import Adw, GLib, Gtk

from . import feeds, web
from .lang import tr
from .model import Card, fold
from .pagebase import Page, end, head, pill
from .widgets import Cover, ItemList, Loader, Strip, bg, box, button, filter_button, label, menu_button, toggles, wrap

NOTHING = ("Nothing found.", "Bir şey bulunamadı.")


def texts(rows):
    """[(value, English, Turkish)] -> [(value, text)]"""
    return [(v, tr(e, t)) for v, e, t in rows]


class Paged(Loader):
    """Videos, channels or playlists that arrive page by page.

    [first]() -> (items, token) and [more](token) -> (items, token) run in the background; [view](items) filters and sorts what is shown."""

    def __init__(self, page, first, more=web.more, view=lambda items: items, empty=NOTHING, **kw):
        super().__init__()
        self.page, self.first, self.next, self.view, self.empty = page, first, more, view, empty
        self.list = ItemList(page.win, **kw)
        page.add_list(self.list)
        self.reload()

    def reload(self):
        self.raw, self.token, self.busy = [], None, False
        self.list.on_end = None
        self.load(self.first, self._first)

    def _first(self, r):
        items, self.token = r[:2]
        self._add(items)
        self.list.set_tracks(self.view(self.raw))
        self.list.on_end = self._end
        if not self.list.tracks and self.token:
            self._end()
        return self._body()

    def _body(self):
        return self.list if self.list.tracks or self.token else tr(*self.empty)

    def _add(self, items):
        have = {i.id for i in self.raw}
        fresh = [i for i in items if i.id not in have]
        self.raw += list({i.id: i for i in fresh}.values())
        return len(fresh)

    def refill(self):
        """The filter changed."""
        if self.list.on_end:
            self.list.set_tracks(self.view(self.raw))
            self.show(self._body())

    def _end(self):
        """The next page; with a filter up to five, until there are ten new rows to look at."""
        if self.busy or not self.token or len(self.raw) >= 5000:
            return
        self.busy = True
        token, run, before = self.token, self.run, len(self.view(self.raw))
        have = list(self.raw)

        def work():
            got, t = [], token
            for _ in range(5):
                items, t = self.next(t)
                got += items
                if not t or not items or len(self.view(have + got)) >= before + 10:
                    break
            return got, t

        def done(r, err):
            if run != self.run or not self.get_root():
                return
            self.busy = False
            if err:
                self.token = None
                return
            self.token = r[1] if self._add(r[0]) else None
            shown = self.view(self.raw)
            old = [i.id for i in self.list.tracks]
            if [i.id for i in shown[:len(old)]] == old:
                self.list.append(shown[len(old):])
            else:
                self.list.set_tracks(shown)
            self.show(self._body())
        bg(work, done)


class YtSearch(Gtk.Box):
    """YouTube's own search: videos, channels and playlists, with filters."""

    def __init__(self, page, query):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self.page, self.query, self.win = page, query, page.win
        s = self.win.app.settings
        self.f = {**feeds.SEARCH, **{k: v for k, v in s["search_filters"].items() if k in feeds.SEARCH}}
        rows = [("sort", tr("Sort by", "Sırala"), texts(feeds.SORTS)), ("date", tr("Uploaded", "Yüklenme"), texts(feeds.DATES)), ("dur", tr("Length", "Süre"), texts(feeds.LENGTHS)),
                ("no_shorts", tr("Hide Shorts", "Shorts'ları gizle")), ("no_live", tr("Hide live streams", "Canlı yayınları gizle")), ("no_saved", tr("Hide downloaded", "İndirilenleri gizle")),
                ("music", tr("Only music channels", "Yalnızca müzik kanalları")), ("members", tr("Only members-only", "Yalnızca üyelere özel"))]
        self.kinds = toggles([("video", tr("Videos", "Videolar")), ("channel", tr("Channels", "Kanallar")), ("playlist", tr("Playlists", "Listeler"))], "video", self.show)
        self.append(box(self.kinds, Gtk.Box(hexpand=True), filter_button(rows, self.f, feeds.SEARCH, self.changed), margin_end=10))
        self.stack = Gtk.Stack(vexpand=True)
        self.append(self.stack)
        self.show("video")

    def view(self, items):
        d = self.win.app.downloads
        return feeds.filter_search(items, self.f, lambda k: bool(d.any(k)))

    def changed(self, key):
        self.win.app.settings["search_filters"] = dict(self.f)
        if key in ("sort", "date", "dur"):  # YouTube has to search again
            for c in list(self.stack):
                self.stack.remove(c)
            self.show(self.kinds.get_active_name())
        else:
            for c in list(self.stack):
                c.refill()

    def show(self, kind):
        ld = self.stack.get_child_by_name(kind)
        if not ld:
            q, sp = self.query, feeds.search_sp(kind, self.f)

            def first():
                items, token = web.search(q, sp)
                items = [i for i in items if kind == ("video" if i.is_video else i.kind)]
                if kind == "channel":  # channels YouTube leaves out here are found through their videos
                    vids = web.search(q, feeds.search_sp("video", feeds.SEARCH))[0]
                    items += web.missing_channels(q, vids, {i.id for i in items})
                return items, token

            def more(t):
                items, t = web.search_more(t)
                return [i for i in items if kind == ("video" if i.is_video else i.kind)], t
            ld = Paged(self.page, first, more, self.view)
            self.stack.add_named(ld, kind)
        self.stack.set_visible_child(ld)


def follow_button(page, id_, title):
    b = Gtk.Button(css_classes=["pill"], valign=Gtk.Align.CENTER)

    def show():
        on = page.win.app.follows.has(id_)
        b.set_label(tr("Following", "Takipte") if on else tr("Follow", "Takip et"))
        (b.remove_css_class if on else b.add_css_class)("suggested-action")
    b.connect("clicked", lambda *_: page.win.follow(id_, title()))
    page.shows.append(show)
    show()
    return b


class ChannelPage(Page):
    def __init__(self, win, id_, title=""):
        super().__init__(win, title or tr("Channel", "Kanal"))
        self.id, self.name = id_, title
        self.cover = Cover(84, "avatar-default-symbolic", round_=True)
        self.big, self.sub = label(title, "page-title"), label("", "dim")
        self.body.append(head(self, self.cover, self.big, self.sub, follow_button(self, id_, lambda: self.name),
                              button("folder-download-symbolic", tr("Download all videos…", "Tüm videoları indir…"), self.download_all, "circular"),
                              button("list-add-symbolic", tr("Add to a custom feed", "Özel akışa ekle"), lambda: win.add_to_feed([(id_, self.name)]), "circular"),
                              button("folder-music-symbolic", tr("Music page", "Müzik sayfası"), lambda: win.open_card(Card("artist", id_, self.name)), "circular")))
        self.chips = box(spacing=6)
        members = [("members", tr("Members only", "Üyelere özel"))] if win.app.account.usable else []
        self.body.append(box(toggles([("videos", tr("Videos", "Videolar")), ("shorts", "Shorts"), ("playlists", tr("Playlists", "Listeler"))] + members, "videos", self.show),
                             Gtk.Box(hexpand=True), self.chips, spacing=4, margin_end=10))
        self.stack = Gtk.Stack(vexpand=True)
        self.body.append(self.stack)
        self.sorts, self.tabs = {}, None
        self.show("videos")

    def show(self, tab):
        self.tab = tab
        ld = self.stack.get_child_by_name(tab)
        if not ld:
            def first():
                if tab == "members":
                    return self.mine(self.win.app.account.members_videos(self.id)[0]), None  # the first hundred
                if tab in self.sorts and self.sorts[tab][1]:
                    items, token = web.more(self.sorts[tab][0][self.sorts[tab][1]])
                    return self.mine(items), token
                h, items, token, chips, msg = web.channel(self.id, tab, (self.tabs or {}).get(tab), self.win.app.settings["region"])
                GLib.idle_add(self._head, h, tab, chips)
                if not items and msg:
                    near = [] if tab != "videos" or not (h and h.title or self.name) else [
                        i for i in web.search(h and h.title or self.name, feeds.search_sp("channel", feeds.SEARCH))[0]
                        if i.kind == "channel" and i.id != self.id and web.similar(i.title, h and h.title or self.name)]
                    if near:
                        GLib.idle_add(self.win.toast, tr("This channel is empty here. Did you mean one of these?", "Bu kanal boş görünüyor. Bunlardan biri miydi?"))
                        return near, None
                    raise RuntimeError(msg)
                return self.mine(items), token

            def more(t):
                items, t = web.more(t)
                return self.mine(items), t
            ld = Paged(self, first, more, empty=("Nothing here.", "Burada bir şey yok."))
            self.stack.add_named(ld, tab)
        self.stack.set_visible_child(ld)
        self._chips()

    def mine(self, items):
        for i in items:
            if i.kind != "channel":
                i.channel, i.channel_id = i.channel or self.name, i.channel_id or self.id
        return items

    def _head(self, h, tab, chips):
        if h:
            self.name, self.tabs = h.title or self.name, h.tabs
            self.set_title(self.name)
            self.big.set_label(self.name)
            self.sub.set_label(" • ".join(x for x in (h.handle, feeds.local_info(h.count)) if x))
            self.cover.set(h.thumb)
        self.sorts[tab] = [chips, ""]
        self._chips()
        return GLib.SOURCE_REMOVE

    def _chips(self):
        for c in list(self.chips):
            self.chips.remove(c)
        chips, now = self.sorts.get(self.tab, ({}, ""))
        if len(chips) > 1:
            names = {"latest": tr("Latest", "En yeni"), "popular": tr("Popular", "Popüler"), "oldest": tr("Oldest", "En eski")}
            self.chips.append(toggles([(k, names.get(k, k)) for k in chips], now or next(iter(chips)), self._sort))

    def _sort(self, key):
        self.sorts[self.tab][1] = key
        self.stack.get_child_by_name(self.tab).reload()

    def download_all(self):
        self.win.gather(self.name, lambda say, stop: web.whole_channel(self.id, progress=say, stop=stop, region=self.win.app.settings["region"])[1], self.name)


class YtPlaylistPage(Page):
    """A playlist of YouTube, as videos."""

    def __init__(self, win, id_, title=""):
        super().__init__(win, title or tr("Playlist", "Liste"))
        self.id, self.name = id_, title
        self.big, self.sub = label(title, "page-title"), label("", "dim")
        self.owner = pill("", "avatar-default-symbolic", lambda: win.open_channel(self.head.owner_id, self.head.owner))
        self.owner.set_visible(False)
        self.pages = Paged(self, self.first, self.more_)
        self.body.append(head(self, None, self.big, self.sub, pill(tr("Watch", "İzle"), "media-playback-start-symbolic", lambda: self.whole(lambda ts: win.watch(ts, 0)), "suggested-action"),
                              pill(tr("Listen", "Dinle"), "audio-headphones-symbolic", lambda: self.whole(lambda ts: win.listen(ts, 0))),
                              button("folder-download-symbolic", tr("Download all…", "Tümünü indir…"), lambda: self.whole(lambda ts: win.ask_download([i.track for i in ts], self.name)), "circular"),
                              button("list-add-symbolic", tr("Save as my playlist", "Listelerime kaydet"), lambda: self.whole(lambda ts: win.save_list(self.name, [i.track for i in ts], "yt:" + id_)), "circular"),
                              self.owner))
        self.body.append(self.pages)

    def first(self):
        h, items, token, msg = web.playlist(self.id, self.win.app.settings["region"])
        if not items and msg:
            raise RuntimeError(msg)
        GLib.idle_add(self._head, h)
        return items, token

    @staticmethod
    def more_(t):
        items, t = web.more(t)
        return [i for i in items if i.is_video], t

    def _head(self, h):
        if h:
            self.head, self.name = h, h.title
            self.set_title(h.title)
            self.big.set_label(h.title)
            self.sub.set_label(" • ".join(x for x in (h.owner, feeds.local_info(h.count)) if x))
            self.owner.get_child().set_label(h.owner)
            self.owner.set_visible(bool(h.owner_id))
        return GLib.SOURCE_REMOVE

    def whole(self, then):
        """[then](every video of the list)."""
        if not self.pages.token and self.pages.raw:
            then(self.pages.raw)
        else:
            self.win.gather(self.name, lambda say, stop: web.whole_playlist(self.id, progress=say, stop=stop, region=self.win.app.settings["region"])[1], then=then)


def no_follows(win):
    return box(label(tr("You don't follow any channels yet.\nFollow one from search, or bring your subscriptions:", "Henüz takip ettiğin kanal yok.\nAramadan kanal takip et ya da aboneliklerini getir:"),
                     "dim", wrap=True, justify=Gtk.Justification.CENTER, xalign=0.5),
               pill(tr("Import from Google Takeout…", "Google Takeout'tan aktar…"), "document-open-symbolic", win.ask_takeout),
               pill(tr("Sync with my YouTube account…", "YouTube hesabımla eşitle…"), "avatar-default-symbolic", win.sync_account),
               vertical=True, spacing=12, halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER, vexpand=True)


class FeedPage(Page):
    """The newest videos of the followed channels."""
    root = "feed"

    def __init__(self, win):
        super().__init__(win, tr("Feed", "Akış"))
        app = win.app
        self.f = {**feeds.FEED, **{k: v for k, v in app.settings["feed_filters"].items() if k in feeds.FEED}, "channels": []}
        rows = [("age", tr("Uploaded within", "Yüklenme"), texts(feeds.AGES)), ("unwatched", tr("Hide watched", "İzlenenleri gizle")), ("no_shorts", tr("Hide Shorts", "Shorts'ları gizle")),
                ("no_saved", tr("Hide downloaded", "İndirilenleri gizle")), ("music", tr("Only music channels", "Yalnızca müzik kanalları")),
                ("members", tr("Only members-only", "Yalnızca üyelere özel")), ("by_channel", tr("Group by channel", "Kanala göre grupla")),
                ("channels", tr("Channel", "Kanal"), [([], tr("All", "Tümü"))] + [([f["id"]], f["title"]) for f in app.follows.all])]
        self.state = label("", "label-dim", hexpand=True)
        self.b_new = button("view-refresh-symbolic", tr("Refresh", "Yenile"), lambda: self.update(True), "circular")
        self.body.append(box(label(tr("Feed", "Akış"), "page-title"), self.state, filter_button(rows, self.f, feeds.FEED, self.changed), self.b_new, spacing=10, margin_end=10))
        self.list = ItemList(win)
        self.add_list(self.list)
        self.loader = Loader()
        self.body.append(self.loader)
        self.fill()
        self.update(False)

    def changed(self, _key):
        self.win.app.settings["feed_filters"] = {k: v for k, v in self.f.items() if k != "channels"}
        self.fill()

    def fill(self):
        app = self.win.app
        d, feed = app.downloads, app.feed
        items = feeds.filter_feed(feed.items, self.f, lambda k: bool(d.any(k)), app.resume.watched)
        self.list.set_tracks(items)
        if not feed.running:
            self.state.set_label(tr(f"Updated {feeds.ago(feed.updated)}", f"Güncellendi: {feeds.ago(feed.updated)}") if feed.updated else "")
        if not app.follows.all:
            self.loader.show(no_follows(self.win))
        elif items:
            self.loader.show(self.list)
        elif feed.items:
            self.loader.message(tr("Nothing matches the filter.", "Süzgece uyan video yok."))
        elif feed.running:
            self.loader.set_visible_child_name("wait")
        else:
            self.loader.message(tr("No videos yet.", "Henüz video yok."))

    def update(self, force):
        """Channels read less than half an hour ago are left alone unless [force]."""
        app = self.win.app
        ids = [f["id"] for f in app.follows.all]
        if app.feed.running or not app.feed.due(ids, force):
            return
        app.feed.only(ids)
        app.feed.running = True
        self.b_new.set_sensitive(False)
        last = [0]

        def progress(n, total):
            if time.time() - last[0] > 0.7:
                last[0] = time.time()
                GLib.idle_add(step, n, total)

        def step(n, total):
            self.state.set_label(tr(f"Reading channels {n}/{total}", f"Kanallar okunuyor {n}/{total}"))
            self.fill()
            return GLib.SOURCE_REMOVE

        def done(failed, err):
            self.b_new.set_sensitive(True)
            self.fill()
            if err or failed:
                self.win.toast(err or tr(f"{failed} channels couldn't be read", f"{failed} kanal okunamadı"))
        self.fill()
        bg(lambda: app.feed.refresh(ids, force, progress), done)


class FollowingPage(Page):
    root = "following"

    def __init__(self, win):
        super().__init__(win, tr("Channels", "Kanallar"))
        self.filter = Gtk.SearchEntry(placeholder_text=tr("Filter", "Süz"), width_chars=6, max_width_chars=16)
        self.filter.connect("search-changed", lambda *_: self.fill())
        self.count = label("", "label-dim", hexpand=True)

        def menu(m):
            m.add(tr("Follow by link…", "Bağlantıyla takip et…"), win.ask_follow)
            m.add(tr("Import from Google Takeout…", "Google Takeout'tan aktar…"), win.ask_takeout)
            m.add(tr("Sync with my YouTube account…", "YouTube hesabımla eşitle…"), win.sync_account)
        self.body.append(wrap(box(label(tr("Channels", "Kanallar"), "page-title"), self.count, spacing=10),
                              end(self, self.filter, menu_button("list-add-symbolic", tr("Add channels", "Kanal ekle"), menu)), margin_end=10))
        self.list = ItemList(win, channel_bulk=[("list-add-symbolic", tr("Add to a custom feed", "Özel akışa ekle"), lambda cs, _b: win.add_to_feed([(c.id, c.title) for c in cs])),
                                                ("list-remove-symbolic", tr("Unfollow", "Takibi bırak"), lambda cs, _b: win.unfollow([c.id for c in cs]))])
        self.add_list(self.list)
        self.loader = Loader()
        self.body.append(self.loader)
        self.reload()

    def reload(self):
        self.fill()

    def fill(self):
        app, q = self.win.app, fold(self.filter.get_text())
        empty = {f["id"] for f in app.feed.empty_channels(app.follows.all)}
        cs = [web.Item("channel", f["id"], f["title"], count=tr("No videos: maybe the wrong channel", "Video yok: yanlış kanal olabilir") if f["id"] in empty else "")
              for f in app.follows.all if q in fold(f["title"])]
        if [c.id for c in cs] != [c.id for c in self.list.tracks]:
            self.list.set_tracks(cs)
        self.count.set_label(tr(f"{len(cs)} channels", f"{len(cs)} kanal"))
        if not app.follows.all:
            self.loader.show(no_follows(self.win))
        else:
            self.loader.show(self.list if cs else tr("Nothing matches the filter.", "Süzgece uyan kanal yok."))


class CustomFeedsPage(Page):
    """The user's own groups of channels, each a strip of its newest videos."""
    root = "feeds"

    def __init__(self, win):
        super().__init__(win, tr("Custom feeds", "Özel akışlar"))
        self.state = label("", "label-dim", hexpand=True)
        self.body.append(box(label(tr("Custom feeds", "Özel akışlar"), "page-title"), self.state,
                             button("list-add-symbolic", tr("New feed…", "Yeni akış…"), lambda: win.ask_name(tr("New feed", "Yeni akış"), "", self.new), "circular"),
                             button("view-refresh-symbolic", tr("Refresh", "Yenile"), lambda: self.update(True), "circular"), spacing=10, margin_end=10))
        self.loader = Loader()
        self.body.append(self.loader)
        self.fill()
        self.update(False)

    def new(self, name):
        f = self.win.app.custom.add(name)
        self.fill()
        self.win.edit_feed(f)

    def reload(self):
        self.fill()
        self.update(False)

    def pool(self):
        app = self.win.app
        return app.custom.feed.items + app.feed.items

    def fill(self):
        app = self.win.app
        c = app.custom
        if not c.all:
            self.loader.message(tr("Make a feed for a topic and put any channels in it, followed or not.\nPress + to begin.",
                                   "Bir konu için akış oluştur, içine istediğin kanalları koy; takip etmen gerekmez.\nBaşlamak için + düğmesine bas."))
            return
        b, pool = box(vertical=True, spacing=16, margin_end=10, margin_bottom=16), self.pool()
        for f in c.all:
            items = c.strip(f, pool, app.resume.watched)
            n = len(f["channels"])
            title = Gtk.Button(child=label(f["name"], "heading"), css_classes=["flat"], halign=Gtk.Align.START)
            title.connect("clicked", lambda _b, f_=f: self.win.nav.push(CustomFeedPage(self.win, f_)))
            b.append(box(box(title, label(tr(f"{n} channels", f"{n} kanal"), "label-dim", hexpand=True), menu_button("view-more-symbolic", tr("More", "Diğer"), lambda m, f_=f: self.menu(m, f_)), spacing=6),
                         Strip(self.win, items, self.win.open_item) if items else
                         label(tr("Loading…", "Yükleniyor…") if c.feed.running else tr("No channels yet", "Henüz kanal yok") if not n else tr("Nothing new", "Yeni bir şey yok"), "label-dim", margin_start=10),
                         vertical=True, spacing=4))
        old = self.loader.body
        at = old.get_vadjustment().get_value() if isinstance(old, Gtk.ScrolledWindow) else 0
        sw = Gtk.ScrolledWindow(child=b, vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER)
        self.loader.show(sw)
        if at:
            GLib.idle_add(lambda: sw.get_vadjustment().set_value(at) and False)

    def menu(self, m, f):
        c, win = self.win.app.custom, self.win

        def change(fn):
            fn()
            c.save()
            self.fill()
        m.add(tr("Channels…", "Kanallar…"), lambda: win.edit_feed(f))
        m.add(tr("Rename…", "Yeniden adlandır…"), lambda: win.ask_name(tr("Rename feed", "Akışı yeniden adlandır"), f["name"], lambda n: change(lambda: f.update(name=c.name(n)))))
        m.add(tr("Hide watched", "İzlenenleri gizle"), lambda: change(lambda: f.update(unwatched=not f["unwatched"])), on=f["unwatched"])
        m.section()
        m.add(tr("Move up", "Yukarı taşı"), lambda: change(lambda: c.move(f["id"], -1)))
        m.add(tr("Move down", "Aşağı taşı"), lambda: change(lambda: c.move(f["id"], 1)))
        m.section()
        m.add(tr("Delete…", "Sil…"), lambda: win.confirm(tr(f"Delete “{f['name']}”?", f"“{f['name']}” silinsin mi?"), tr("Followed channels stay followed.", "Takip ettiğin kanallar takipte kalır."),
                                                       tr("Delete", "Sil"), lambda: change(lambda: c.all.remove(f))))

    def update(self, force):
        c = self.win.app.custom
        ids = c.channel_ids()
        if c.feed.running or not c.feed.due(ids, force):
            return
        c.feed.only(ids)
        c.feed.running = True
        self.fill()

        def progress(n, total):
            GLib.idle_add(lambda: self.state.set_label(tr(f"Reading channels {n}/{total}", f"Kanallar okunuyor {n}/{total}")) and False)

        def done(failed, err):
            self.state.set_label("")
            self.fill()
            if err or failed:
                self.win.toast(err or tr(f"{failed} channels couldn't be read", f"{failed} kanal okunamadı"))
        bg(lambda: c.feed.refresh(ids, force, progress), done)


class CustomFeedPage(Page):
    """All videos of one custom feed."""

    def __init__(self, win, f):
        super().__init__(win, f["name"])
        app = win.app
        items = app.custom.strip(f, app.custom.feed.items + app.feed.items, app.resume.watched, 1500)
        lst = ItemList(win, items)
        self.add_list(lst)
        self.body.append(box(label(f["name"], "page-title", hexpand=True), pill(tr("Listen", "Dinle"), "audio-headphones-symbolic", lambda: win.listen(lst.tracks, 0)), margin_end=10))
        self.body.append(lst if items else label(tr("Nothing here yet.", "Henüz bir şey yok."), "dim"))


class FeedChannels(Adw.Dialog):
    """Which channels a custom feed has: its own on top, then the followed ones to tick, and a field for a link."""

    def __init__(self, win, f):
        super().__init__(title=f["name"], content_width=460, content_height=560)
        self.win, self.f = win, f
        self.entry = Gtk.SearchEntry(placeholder_text=tr("Filter, or paste a channel link / @name", "Süz ya da kanal bağlantısı / @ad yapıştır"), hexpand=True)
        self.entry.connect("search-changed", lambda *_: self.fill())
        self.entry.connect("activate", lambda *_: self.add_link())
        self.list = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE, css_classes=["boxed-list"], valign=Gtk.Align.START)
        tv = Adw.ToolbarView(content=box(self.entry, Gtk.ScrolledWindow(child=self.list, vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER), vertical=True, spacing=10,
                                         margin_start=14, margin_end=14, margin_bottom=14, margin_top=6))
        tv.add_top_bar(Adw.HeaderBar())
        self.set_child(tv)
        self.fill()
        self.connect("closed", lambda *_: win.reload_page())

    def fill(self):
        q = self.entry.get_text()
        q = "" if web.target(q)[0] in ("channel", "url") else fold(q)
        self.list.remove_all()
        mine = {c["id"] for c in self.f["channels"]}
        rows = self.f["channels"] + [f for f in self.win.app.follows.all if f["id"] not in mine]
        for c in [c for c in rows if q in fold(c["title"])][:400]:
            r = Adw.SwitchRow(title=GLib.markup_escape_text(c["title"]), active=c["id"] in mine)
            r.connect("notify::active", self.toggled, c)
            self.list.append(r)
        if not rows:
            self.list.append(Adw.ActionRow(title=tr("Paste a channel link above and press Enter", "Yukarıya kanal bağlantısı yapıştırıp Enter'a bas")))

    def toggled(self, r, _p, c):
        cf = self.win.app.custom
        if r.get_active():
            cf.add_channels(self.f, [(c["id"], c["title"])])
        else:
            self.f["channels"] = [x for x in self.f["channels"] if x["id"] != c["id"]]
            cf.save()

    def add_link(self):
        def done(id_, title):
            self.win.app.custom.add_channels(self.f, [(id_, title)])
            self.entry.set_text("")
            self.fill()
        self.win.find_channel(self.entry.get_text(), done)
