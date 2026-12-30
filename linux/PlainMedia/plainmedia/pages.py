"""What the middle of the window shows: search results, home, library, albums, artists and playlists."""
from gi.repository import Gtk

from . import remix
from .lang import tr
from .model import Card, Track, local_words
from .pagebase import Page, head, list_buttons
from .widgets import CardGrid, Cover, Link, Loader, Strip, bg, box, button, label, toggles
from .ytpages import YtSearch


class SearchPage(Page):
    """YouTube Music or YouTube itself; the last used one comes first."""

    def __init__(self, win, query):
        super().__init__(win, query)
        self.query = query
        src = win.app.settings["search_source"]
        self.body.append(box(label(tr(f"Results for “{query}”", f"“{query}” için sonuçlar"), "page-title", hexpand=True),
                             toggles([("music", tr("Music", "Müzik")), ("youtube", "YouTube")], src, self.source), spacing=10, margin_end=10))
        self.both = Gtk.Stack(vexpand=True)
        self.body.append(self.both)
        self.source(src)

    def source(self, src):
        self.win.app.settings["search_source"] = src
        if not self.both.get_child_by_name(src):
            self.both.add_named(self.music() if src == "music" else YtSearch(self, self.query), src)
        self.both.set_visible_child_name(src)

    def music(self):
        self.stack = Gtk.Stack(vexpand=True)
        kinds = [("songs", tr("Songs", "Şarkılar")), ("albums", tr("Albums", "Albümler")), ("artists", tr("Artists", "Sanatçılar")),
                 ("playlists", tr("Playlists", "Listeler")), ("videos", tr("Music videos", "Klipler"), tr("Videos", "Klipler"))]
        self.show("songs")
        return box(toggles(kinds, "songs", self.show), self.stack, vertical=True, spacing=8)

    def show(self, kind):
        ld = self.stack.get_child_by_name(kind)
        if not ld:
            ld = Loader()
            self.stack.add_named(ld, kind)

            def build(r):
                if not r:
                    return tr("Nothing found.", "Bir şey bulunamadı.")
                return self.songs(r) if isinstance(r[0], Track) else CardGrid(r, self.win.open_card)
            ld.load(lambda: remix.search(self.query, kind), build)
        self.stack.set_visible_child(ld)


class ListingPage(Page):
    """An album or a playlist of YouTube Music."""

    def __init__(self, win, card):
        super().__init__(win, card.title)
        self.card = card
        ld = Loader()
        self.body.append(ld)
        ld.load(lambda: remix.listing(card.id), self.build)

    def build(self, p):
        if not p.tracks:
            return tr("There are no playable songs here.", "Burada çalınabilir şarkı yok.")
        self.set_title(p.title or self.card.title)
        lst = self.songs(p.tracks, numbers=True, album=self.card.kind != "album")
        cover = Cover(132, "media-optical-symbolic")
        cover.set(p.thumb or self.card.thumb)
        name = p.title or self.card.title
        bs = list(list_buttons(self.win, lambda: lst.tracks, name))
        bs.append(button("list-add-symbolic", tr("Save as my playlist", "Listelerime kaydet"),
                         lambda: self.win.save_list(name, lst.tracks, "yt:" + self.card.id), "circular"))
        if p.artist_id:
            bs.append(button("avatar-default-symbolic", p.artist, lambda: self.win.open_card(Card("artist", p.artist_id, p.artist)), "circular"))
        sub = Link(lambda: self.win.open_card(Card("artist", p.artist_id, p.artist)), "dim")
        sub.put(" • ".join(x for x in (p.artist, local_words(p.subtitle)) if x), p.artist if p.artist_id else "")
        self.more(p.token, lst)
        return box(head(self, cover, label(name, "page-title"), sub, *bs), lst, vertical=True, spacing=10)

    def more(self, token, lst):
        """Long playlists come 100 songs at a time; the rest follows on its own while the page is open."""
        if not token or len(lst.store) >= 5000:
            return

        def done(r, err):
            if err or not self.get_root():
                return
            have = {t.key for t in lst.tracks}
            fresh = [t for t in r[0] if t.key not in have]
            lst.append(fresh)
            if fresh:
                self.more(r[1], lst)
        bg(lambda: remix.more(token), done)


class ArtistPage(Page):
    def __init__(self, win, card):
        super().__init__(win, card.title)
        self.card = card
        ld = Loader()
        self.body.append(ld)
        ld.load(lambda: remix.artist(card.id), self.build)

    def build(self, a):
        self.a = a
        self.set_title(a.name or self.card.title)
        parts = [(k, t) for k, t, on in (("songs", tr("Songs", "Şarkılar"), a.top), ("albums", tr("Albums", "Albümler"), a.albums),
                                         ("singles", tr("Singles & EPs", "Single ve EP'ler"), a.singles),
                                         ("videos", tr("Videos", "Videolar"), a.videos)) if on]
        if not parts:
            return tr("This artist has no music page.", "Bu sanatçının müzik sayfası yok.")
        cover = Cover(110, "avatar-default-symbolic", round_=True)
        cover.set(self.card.thumb or a.thumb)
        self.stack = Gtk.Stack(vexpand=True)
        self.song_list = None
        self.show(parts[0][0])
        return box(head(self, cover, label(a.name, "page-title"), label(local_words(self.card.subtitle), "dim"), *list_buttons(self.win, self.all_songs, a.name),
                        button("video-x-generic-symbolic", tr("YouTube channel", "YouTube kanalı"), lambda: self.win.open_channel(self.card.id, a.name), "circular")),
                   toggles(parts, parts[0][0], self.show), self.stack, vertical=True, spacing=10)

    def all_songs(self):
        return self.song_list.tracks if self.song_list else self.a.top

    def show(self, kind):
        ld = self.stack.get_child_by_name(kind)
        if not ld:
            ld, a = Loader(), self.a
            self.stack.add_named(ld, kind)
            if kind == "songs":
                def build(ts):
                    self.song_list = self.songs(ts or a.top)
                    return self.song_list
                ld.load(lambda: remix.whole(a.songs_list, 300).tracks if a.songs_list else a.top, build)
            elif kind == "videos":
                ld.show(self.songs(a.videos))
            else:
                few, link = (a.albums, a.albums_more) if kind == "albums" else (a.singles, a.singles_more)
                ld.load(lambda: link and remix.discography(link) or few, lambda cs: CardGrid(cs, self.win.open_card))
        self.stack.set_visible_child(ld)


class HomePage(Page):
    root = "home"

    def __init__(self, win):
        super().__init__(win, tr("Home", "Ana sayfa"))
        self.kind = "recent"
        self.body.append(label(tr("Home", "Ana sayfa"), "page-title"))
        self.news = box(vertical=True, spacing=4, margin_end=10)
        self.body.append(self.news)
        self.body.append(toggles([("recent", tr("Recently played", "Son çalınanlar"), tr("Recent", "Son")), ("most", tr("Most played", "En çok çalınanlar"), tr("Most played", "En çok")),
                                  ("added", tr("Recently downloaded", "Son indirilenler"), tr("Downloaded", "İndirilen"))], "recent", self.show))
        self.loader = Loader()
        self.list = self.songs(())
        self.body.append(self.loader)
        self.shown = None
        self.reload()

    def show(self, kind):
        self.kind = kind
        app = self.win.app
        ts = app.history.recent() if kind == "recent" else app.history.most() if kind == "most" else [t for t, _ in sorted(app.downloads.songs(), key=lambda x: -x[1])[:200]]
        self.list.set_tracks(ts)
        self.loader.show(self.list if ts else {
            "recent": tr("Search for a song at the top to begin.\nWhat you play shows up here.", "Başlamak için yukarıdan bir şarkı ara.\nÇaldıkların burada görünecek."),
            "most": tr("Songs you play at least twice show up here.", "En az iki kez çaldığın şarkılar burada görünecek."),
            "added": tr("Songs you download show up here.", "İndirdiğin şarkılar burada görünecek.")}[kind])

    def reload(self):
        """The newest unwatched videos of the feed on top, once there is one."""
        app = self.win.app
        items = [i for i in app.feed.items if not app.resume.watched(i.id)][:20]
        ids = [i.id for i in items]
        if ids != self.shown:
            self.shown = ids
            for c in list(self.news):
                self.news.remove(c)
            if items:
                self.news.append(label(tr("New in your feed", "Akışında yeni"), "heading"))
                self.news.append(Strip(self.win, items, self.win.open_item))
        self.show(self.kind)


class PlaylistPage(Page):
    """One of the user's own playlists."""

    def __init__(self, win, pid):
        super().__init__(win, win.app.playlists.get(pid)["name"])
        self.pid = pid
        self.name, self.sub = label("", "page-title"), label("", "dim")
        self.cover = Cover(110, "view-list-symbolic")
        self.source = win.app.playlists.get(pid).get("source", "")
        self.list = self.songs((), playlist=pid, numbers=True, extra=self.wrong if self.source.startswith("spotify:") else None)
        self.loader = Loader()
        self.body.append(head(self, self.cover, self.name, self.sub, *list_buttons(win, lambda: self.list.tracks, win.app.playlists.get(pid)["name"]),
                              *([button("view-refresh-symbolic", tr("Update from Spotify", "Spotify'dan güncelle") if self.source.startswith("spotify:") else tr("Update from YouTube", "YouTube'dan güncelle"),
                                        lambda: win.update_playlist(pid), "circular")] if self.source.startswith(("spotify:", "yt:")) else []),
                              button("document-edit-symbolic", tr("Rename", "Yeniden adlandır"), lambda: win.rename_playlist(pid), "circular"),
                              button("user-trash-symbolic", tr("Delete playlist", "Listeyi sil"), lambda: win.delete_playlist(pid), "circular")))
        self.body.append(self.loader)
        self.reload()

    def wrong(self, m, t):
        """"Wrong song" for a song the Spotify match picked."""
        sp = self.win.app.spotify
        p = sp.get(self.source.rsplit(":", 1)[-1])
        if p and sp.track_of(p, t.key):
            m.add(tr("Wrong song: find another version", "Yanlış şarkı: başka sürüm bul"), lambda: sp.reject(p, t.key))

    def reload(self):
        p = self.win.app.playlists.get(self.pid)
        if not p:
            return
        ts = self.win.app.playlists.tracks(self.pid)
        self.set_title(p["name"])
        self.name.set_label(p["name"])
        total = sum(t.dur for t in ts)
        self.sub.set_label(tr(f"{len(ts)} songs · {total // 60} min", f"{len(ts)} şarkı · {total // 60} dk"))
        self.cover.set(next((t.thumb for t in ts if t.thumb), ""))
        if [t.key for t in ts] != [t.key for t in self.list.tracks]:
            self.list.set_tracks(ts)
        self.loader.show(self.list if ts else tr("Empty. Right-click a song and choose “Add to playlist”.", "Boş. Bir şarkıya sağ tıklayıp “Listeye ekle”yi seç."))
