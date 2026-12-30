"""What the window can do with videos, channels, downloads, playlists and accounts: the half of Window that isn't its looks."""
import json
import os
import subprocess
import sys
import threading

from gi.repository import Adw, Gio, GLib, Gtk

from . import feeds, helper, remix, spotify, theme, tidy, web, yt
from .account import SignedOut
from .lang import tr
from .libpages import GroupPage
from .model import Card, Track, fold, sort_key
from .syncpages import check_dialog
from .widgets import Menu, bg, box, toggles
from .ytpages import ChannelPage, FeedChannels, YtPlaylistPage


class Actions:
    proc = None         # the video window
    gathering = None    # Event: stops a long list from being read
    bot_shown = 0
    looking = 0         # counts look-ups: only the last one opens its page
    signing = False     # the sign-in window is open

    # ---- opening ----

    def open_item(self, items, i):
        it = items[i]
        if it.kind == "channel":
            self.open_channel(it.id, it.title)
        elif it.kind == "playlist":
            if it.id.startswith(("RD", "UL")):
                self.toast(tr("YouTube mixes can't be opened", "YouTube karışımları açılamıyor"))
            else:
                self.nav.push(YtPlaylistPage(self, it.id, it.title))
        elif self.app.settings["yt_click"] == "listen" and not it.id.startswith("/"):
            self.listen(items, i)
        else:
            self.watch(items, i)

    def open_channel(self, id_, title=""):
        page = self.nav.get_visible_page()
        if not (isinstance(page, ChannelPage) and page.id == id_):
            self.nav.push(ChannelPage(self, id_, title))

    def go_artist(self, t):
        """The page of who made [t]: the artist, the YouTube channel that uploaded it, or the artist in the library for a file."""
        name = tidy.lead(t.artist)
        if t.local:
            self._from_library("artist", name)
        elif t.artist_id and t.album_id:  # surely from YouTube Music
            self.open_card(Card("artist", t.artist_id, name))
        else:
            def done(r, err):
                r = r or {}
                if "artist" in r:
                    self.open_card(r["artist"])
                elif "channel" in r or t.artist_id:
                    c = r.get("channel")
                    self.open_channel(c.id if c else t.artist_id, c.title if c else t.artist)
                elif err:
                    self._from_library("artist", name, err)
                else:
                    self.do_search(t.artist)
            self._look(lambda: remix.about(t.key), done)

    def go_album(self, t):
        """The album of [t]. An upload that belongs to none leads to its uploader instead."""
        if t.local:
            self._from_library("album", t.album)
        elif t.album_id:
            self.open_card(Card("album", t.album_id, t.album, "", t.thumb))
        else:
            def work():
                return remix.about(t.key).get("album") or (remix.find_album(t.album, tidy.lead(t.artist)) if t.album else None)

            def done(card, err):
                if card:
                    self.open_card(card)
                elif t.album:
                    self._from_library("album", t.album, err)
                elif err:
                    self.toast(err)
                else:
                    self.toast(tr("This one is on no album; here is who uploaded it", "Bu parçanın albümü yok, paylaşanın sayfası açıldı"))
                    self.go_artist(t)
            self._look(work, done)

    def _look(self, work, done):
        """[work] in the background, then [done], unless the user went somewhere else in the meantime."""
        self.looking += 1
        n, page = self.looking, self.nav.get_visible_page()
        self.say("look", tr("Opening…", "Açılıyor…"))

        def got(r, err):
            if n == self.looking:
                self.say("look", "")
                if self.nav.get_visible_page() is page:
                    done(r, err)
        bg(work, got)

    def _from_library(self, kind, name, err=None):
        """The songs of an artist or album on this computer. [err]: what to say when there are none."""
        key = tidy.album_key if kind == "album" else lambda s: fold(tidy.lead(s))
        page = self.nav.get_visible_page()
        if isinstance(page, GroupPage) and (page.kind, page.get_title()) == (kind, name):
            return

        def work():
            ts = [t for t, _ in self.app.library.scan() if name and key(getattr(t, kind)) == key(name)]
            return sorted(ts, key=lambda t: (t.no or 1 << 20, sort_key(t.title)) if kind == "album" else (sort_key(t.album), t.no, sort_key(t.title)))

        def done(ts, e):
            if ts:
                c = Card(kind, "", name, tr(f"{len(ts)} songs", f"{len(ts)} şarkı"), next((t.thumb for t in ts if t.thumb), ""))
                c.tracks = ts
                self.nav.push(GroupPage(self, c))
            else:
                self.toast(err or e or (tr("No album is known for this song", "Bu şarkının albümü bilinmiyor") if kind == "album" else tr("No artist is known for this song", "Bu şarkının sanatçısı bilinmiyor")))
        self._look(work, done)

    def listen(self, items, i, at=0):
        vids = [x for x in items if x.is_video and not x.id.startswith("/")]
        if vids:
            self.app.resume.mark(items[i].id)
            self.player.play_list([x.track for x in vids], vids.index(items[i]) if items[i] in vids else 0)
            if at:
                self.player.seek(at)

    def open_links(self, text):
        """What a pasted or opened link means -> True when it was one."""
        sp, (kind, v) = spotify.target(text), web.target(text)
        music = "music.youtube." in text
        if sp:
            self.import_spotify(*sp)
        elif kind == "video":
            def done(i, err):
                if err:
                    self.toast(err)
                    return
                it = web.Item("video", v, i.title or v, i.author, i.channel_id, i.dur)
                if music or self.app.settings["yt_click"] == "listen":
                    t = it.track
                    t.thumb = remix.video_thumb(v)
                    self.player.play_list([t])
                else:
                    self.watch([it], 0)
            bg(lambda: yt.info(v, alt_region=self.app.settings["region"]), done)
        elif kind == "playlist":
            if music or v.startswith("OLAK"):
                self.open_card(Card("playlist", v, tr("Playlist", "Liste")))
            else:
                self.nav.push(YtPlaylistPage(self, v))
        elif kind in ("channel", "url"):
            self.find_channel(text, self.open_channel)
        else:
            return False
        return True

    def find_channel(self, text, done):
        """[done](id, title) for a channel link, an @name or a name."""
        kind, v = web.target(text)
        if kind not in ("channel", "url", "query"):
            self.toast(tr("That isn't a channel", "Bu bir kanal değil"))
            return

        def work():
            if kind == "query":
                c = next((i for i in web.search(v, feeds.search_sp("channel", feeds.SEARCH))[0] if i.kind == "channel" and web.similar(i.title, v)), None)
                return c and (c.id, c.title)
            id_ = v if kind == "channel" else web.resolve(v)
            h = id_ and web.channel(id_, region=self.app.settings["region"])[0]
            return id_ and (id_, h.title if h else id_)

        def got(r, err):
            if r:
                done(*r)
            else:
                self.toast(err or tr("No such channel was found", "Böyle bir kanal bulunamadı"))
        bg(work, got)

    # ---- the video window ----

    def watch(self, items, i):
        app, s = self.app, self.app.settings
        vids = [x for x in items if x.is_video]
        at = vids.index(items[i])
        first = max(0, at - 100)
        vids = vids[first:first + 300]
        self.watching = vids
        self.player.pause()
        rows = [{"id": x.id, "title": x.title, "channel": x.channel, "dur": x.dur, "at": app.resume.get(x.id), "path": x.id if x.id.startswith("/") else app.downloads.video(x.id)} for x in vids]
        job = {"items": rows, "i": at - first, "p": s["video_p"], "volume": s["video_volume"], "speed": 1.0, "region": s["region"], "lang": s["lang"], "accent": theme.video_accent(s), "output": app.outputs.target}
        if self.video_open:
            self._to_video(job)
            return
        env = {k: v for k, v in helper.child_env().items() if k not in ("GSK_RENDERER", "GDK_DISABLE")}
        env["GDK_DISABLE"] = "vulkan"  # OpenGL shows the frames as well, with less memory
        p = self.proc = subprocess.Popen([sys.executable, "-P", "-m", "plainmedia.video"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, env=env)
        self._to_video(job)

        def read():
            for line in p.stdout:
                try:
                    GLib.idle_add(self._from_video, json.loads(line))
                except ValueError:
                    pass
            p.wait()
            GLib.idle_add(self._video_closed)
        threading.Thread(target=read, daemon=True, name="video").start()

    def _video_closed(self):
        self._refresh()
        self.app._watch_idle()
        return GLib.SOURCE_REMOVE

    @property
    def video_open(self):
        return bool(self.proc) and self.proc.poll() is None

    def _to_video(self, msg):
        try:
            self.proc.stdin.write(json.dumps(msg) + "\n")
            self.proc.stdin.flush()
        except (OSError, AttributeError, ValueError):
            pass  # no video window, or it is closing

    def output_changed(self):
        if self.video_open:
            self._to_video({"output": self.app.outputs.target})

    def _from_video(self, m):
        s, r = self.app.settings, self.app.resume
        if "open" in m:
            r.mark(m["open"])
        elif "pos" in m:
            r.put(*m["pos"])
        elif "p" in m:
            s["video_p"] = m["p"]
        elif "volume" in m:
            s["video_volume"] = m["volume"]
        elif "listen" in m:
            self.listen(self.watching, m["listen"][0], m["listen"][1])
        elif "bot" in m:
            self.app.botcheck.video = m["bot"]
            self.bot_toast()
        return GLib.SOURCE_REMOVE

    def close_video(self):
        if self.video_open:
            self.proc.stdin.close()

    # ---- YouTube's "not a bot" page ----

    def bot_toast(self):
        now = GLib.get_monotonic_time()
        if self.bot_shown and now - self.bot_shown < 60_000_000:
            return
        self.bot_shown = now
        t = Adw.Toast(title=tr("YouTube asks to confirm you're not a bot", "YouTube bot olmadığını doğrulamanı istiyor"), button_label=tr("Confirm…", "Doğrula…"), timeout=12)
        t.connect("button-clicked", lambda *_: self.bot_check())
        self.toasts.add_toast(t)

    def bot_check(self):
        def done(r, err):
            if r:
                self.app.botcheck.save(r)
                self.toast(tr("Saved. Try again.", "Kaydedildi. Yeniden dene."))
            elif err:
                self.toast(err)
        bg(lambda: helper.run({"do": "botcheck", "video": self.app.botcheck.video}, 1800), done)

    # ---- menus of rows ----

    def item_menu(self, parent, i, at=None, lst=None, extra=None):
        m, app = Menu(), self.app
        if i.kind == "channel":
            m.add(tr("Open", "Aç"), lambda: self.open_channel(i.id, i.title))
            m.add(tr("Unfollow", "Takibi bırak") if app.follows.has(i.id) else tr("Follow", "Takip et"), lambda: self.follow(i.id, i.title))
            m.add(tr("Add to a custom feed…", "Özel akışa ekle…"), lambda: self.add_to_feed([(i.id, i.title)]))
            if app.account.usable:
                m.add(tr("Unsubscribe on YouTube…", "YouTube aboneliğinden çık…"), lambda: self.unsubscribe(i))
        elif i.kind == "playlist":
            m.add(tr("Open", "Aç"), lambda: self.open_item([i], 0))
        else:
            local, t = i.id.startswith("/"), i.track
            m.add(tr("Watch", "İzle"), lambda: self.watch([i], 0))
            if not local:
                m.add(tr("Listen", "Dinle"), lambda: self.listen([i], 0))
                m.add(tr("Play next", "Sıradaki yap"), lambda: self.player.play_next([t]) or self.toast(tr("Plays next", "Sıradaki şarkı yapıldı")))
                m.add(tr("Add to queue", "Sıraya ekle"), lambda: self.player.add_to_queue([t]) or self.toast(tr("Added to the queue", "Sıraya eklendi")))
                m.section()
                self._playlist_sub(m, [t])
                m.add(tr("Download…", "İndir…"), lambda: self.ask_download([t]))
            f = app.downloads.video(i.id) or (i.id if local else None)
            if f:
                m.add(tr("Delete the video file…", "Video dosyasını sil…"), lambda: self.delete_files([(i.id, f, True)], i.title))
            m.section()
            seen = app.resume.watched(i.id)
            m.add(tr("Mark as not watched", "İzlenmedi yap") if seen else tr("Mark as watched", "İzlendi yap"), lambda: (app.resume.mark(i.id, not seen), self._refresh()))
            if i.channel_id:
                m.add(tr("Go to the channel", "Kanala git"), lambda: self.open_channel(i.channel_id, i.channel))
        if extra:
            extra(m, i)
        m.section()
        if not i.id.startswith("/"):
            m.add(tr("Copy link", "Bağlantıyı kopyala"), lambda: self.get_clipboard().set(i.link))
        if lst:
            m.add(tr("Select", "Seç"), lambda: lst.select(i.id))
        m.popup(parent, at)

    def _playlist_sub(self, m, tracks):
        sub = m.sub(tr("Add to playlist", "Listeye ekle"))
        for p in self.app.playlists.all:
            m.add(p["name"], lambda p_=p: self.add_to(p_["id"], tracks), sub)
        m.add(tr("New playlist…", "Yeni liste…"), lambda: self.ask_name(tr("New playlist", "Yeni liste"), "", lambda n: self.app.playlists.create(n, tracks)), sub)

    def track_menu(self, parent, t, at, playlist=None, queue_pos=None, lst=None, extra=None):
        m, app = Menu(), self.app
        if queue_pos is None:
            m.add(tr("Play next", "Sıradaki yap"), lambda: self.player.play_next([t]) or self.toast(tr("Plays next", "Sıradaki şarkı yapıldı")))
            m.add(tr("Add to queue", "Sıraya ekle"), lambda: self.player.add_to_queue([t]) or self.toast(tr("Added to the queue", "Sıraya eklendi")))
        else:
            m.add(tr("Remove from queue", "Sıradan çıkar"), lambda: self.player.remove_at(queue_pos))
        m.section()
        m.add(tr("Favourite", "Favori"), lambda: self.favourite(t), on=app.playlists.has("fav", t.key))
        self._playlist_sub(m, [t])
        if playlist:
            m.add(tr("Remove from this playlist", "Bu listeden çıkar"), lambda: app.playlists.remove(playlist, t.key))
        if extra:
            extra(m, t)
        m.section()
        f = t.key if t.local else app.downloads.file(t.key)
        if not f:
            m.add(tr("Download", "İndir"), lambda: self.download([t]))
            m.add(tr("Download as…", "Farklı indir…"), lambda: self.ask_download([t]))
        else:
            m.add(tr("Show in its folder", "Klasöründe göster"), lambda: Gtk.FileLauncher(file=Gio.File.new_for_path(f)).open_containing_folder(self, None, None))
            m.add(tr("Delete the file…", "Dosyayı sil…"), lambda: self.delete_files([(t.key, f, False)], t.title))
        m.section()
        if t.artist or not t.local:
            m.add(tr("Go to artist", "Sanatçıya git"), lambda: self.go_artist(t))
        if t.album:
            m.add(tr("Go to album", "Albüme git"), lambda: self.go_album(t))
        if not t.local:
            m.add(tr("Watch the video", "Videosunu izle"), lambda: self.watch([web.Item.of(t)], 0))
            m.add(tr("Copy link", "Bağlantıyı kopyala"), lambda: self.get_clipboard().set(f"https://music.youtube.com/watch?v={t.key}"))
            now = int(self.player.position())
            if self.player.track and self.player.track.key == t.key and now > 5:
                m.add(tr("Copy link at this moment", "Bu andan bağlantı kopyala"), lambda: self.get_clipboard().set(f"https://youtu.be/{t.key}?t={now}"))
        if lst:
            m.add(tr("Select", "Seç"), lambda: lst.select(t.key))
        m.popup(parent, at)

    def bulk_tracks(self, playlist):
        app = self.app

        def lists(ts, b):
            m = Menu()
            for p in app.playlists.all:
                m.add(p["name"], lambda p_=p: self.add_to(p_["id"], ts))
            m.add(tr("New playlist…", "Yeni liste…"), lambda: self.ask_name(tr("New playlist", "Yeni liste"), "", lambda n: app.playlists.create(n, ts)))
            m.popup(b)

        def files(ts, _b):
            fs = [(t.key, f, False) for t in ts if (f := t.key if t.local else app.downloads.file(t.key))]
            if fs:
                self.delete_files(fs, "")
            else:
                self.toast(tr("None of these are on this computer", "Bunların hiçbiri bu bilgisayarda değil"))
        return [("media-playback-start-symbolic", tr("Play", "Çal"), lambda ts, _b: self.player.play_list(ts, 0, False)),
                ("list-add-symbolic", tr("Add to queue", "Sıraya ekle"), lambda ts, _b: self.player.add_to_queue(ts) or self.toast(tr("Added to the queue", "Sıraya eklendi"))),
                ("view-list-symbolic", tr("Add to playlist", "Listeye ekle"), lists),
                ("folder-download-symbolic", tr("Download", "İndir"), lambda ts, _b: self.download(ts)),
                *([("list-remove-symbolic", tr("Remove from this playlist", "Bu listeden çıkar"), lambda ts, _b: app.playlists.remove_many(playlist, {t.key for t in ts}))] if playlist else []),
                ("user-trash-symbolic", tr("Delete the files…", "Dosyaları sil…"), files)]

    def bulk_items(self):
        def tracks(xs):
            return [x.track for x in xs if x.is_video and not x.id.startswith("/")]

        def seen(xs, _b):
            on = not all(self.app.resume.watched(x.id) for x in xs)
            for x in xs:
                self.app.resume.mark(x.id, on)
            self._refresh()
        base = self.bulk_tracks(None)
        return [("media-playback-start-symbolic", tr("Watch", "İzle"), lambda xs, _b: self.watch(xs, 0)),
                ("audio-headphones-symbolic", tr("Listen", "Dinle"), lambda xs, _b: self.listen(xs, 0)),
                *((icon, tip, lambda xs, b, f_=f: f_(tracks(xs), b)) for icon, tip, f in base[1:3]),
                ("folder-download-symbolic", tr("Download…", "İndir…"), lambda xs, _b: self.ask_download(tracks(xs))),
                ("object-select-symbolic", tr("Watched / not watched", "İzlendi / izlenmedi"), seen)]

    def favourite(self, t):
        on = self.app.playlists.toggle("fav", tr("Favourites", "Favoriler"), t)
        self.toast(tr("Added to favourites", "Favorilere eklendi") if on else tr("Removed from favourites", "Favorilerden çıkarıldı"))
        self._heart()

    # ---- following ----

    def follow(self, id_, title):
        if self.app.follows.has(id_):
            self.unfollow([id_])
        else:
            self.app.follows.add([(id_, title)])
            self.toast(tr(f"Following {title}", f"{title} takip ediliyor"))
            self.reload_page()

    def unfollow(self, ids):
        gone = self.app.follows.remove(set(ids))
        if not gone:
            return
        self.reload_page()
        t = Adw.Toast(title=GLib.markup_escape_text(tr(f"Unfollowed {gone[0]['title']}", f"{gone[0]['title']} takipten çıkarıldı") if len(gone) == 1 else tr(f"Unfollowed {len(gone)} channels", f"{len(gone)} kanal takipten çıkarıldı")),
                      button_label=tr("Undo", "Geri al"), timeout=8)
        t.connect("button-clicked", lambda *_: (self.app.follows.restore(gone), self.reload_page()))
        self.toasts.add_toast(t)

    def followed(self, new):
        n = self.app.follows.add(new)
        self.toast(tr(f"{n} new channels followed", f"{n} yeni kanal takip edildi") if n else tr("You follow all of them already", "Hepsini zaten takip ediyorsun"))
        self.reload_page()

    def ask_follow(self):
        self.ask_name(tr("Follow a channel", "Kanal takip et"), "", lambda s: self.find_channel(s, lambda i, t: self.followed([(i, t)])), tr("A channel link or @name.", "Kanal bağlantısı ya da @ad."), tr("Follow", "Takip et"))

    def pick_file(self, title, names, go):
        f = Gtk.FileFilter(name=title)
        for n in names:
            f.add_pattern(n)
        d = Gtk.FileDialog(title=title, default_filter=f)

        def done(_, r):
            try:
                go(d.open_finish(r).get_path())
            except GLib.Error:
                pass  # canceled
        d.open(self, None, done)

    def ask_takeout(self):
        def go(path):
            def done(r, err):
                if err or not r:
                    self.toast(err or tr("No subscriptions in this file", "Bu dosyada abonelik yok"))
                else:
                    self.followed(r)
            bg(lambda: feeds.read_takeout(path), done)
        d = Adw.AlertDialog(heading=tr("Import from Google Takeout", "Google Takeout'tan aktar"),
                            body=tr("On takeout.google.com choose only “YouTube and YouTube Music”, and in it only “subscriptions”. Then pick the downloaded .zip (or the subscriptions.csv in it) here.",
                                    "takeout.google.com adresinde yalnızca “YouTube ve YouTube Music”i, onun içinde de yalnızca “abonelikler”i seç. Sonra inen .zip dosyasını (ya da içindeki subscriptions.csv'yi) buradan seç."))
        d.add_response("no", tr("Cancel", "Vazgeç"))
        d.add_response("yes", tr("Choose the file…", "Dosyayı seç…"))
        d.set_response_appearance("yes", Adw.ResponseAppearance.SUGGESTED)
        d.connect("response", lambda _, r: r == "yes" and self.pick_file("Takeout (.zip, .csv)", ("*.zip", "*.csv"), go))
        d.present(self)

    # ---- the YouTube account ----

    def sync_account(self):
        """Sign in, choose, sync: whichever comes next."""
        a, y = self.app.account, self.app.ytsync
        if not a.usable or a.expired:
            self.ask_sign_in()
        elif not y.chosen:
            self.choose_sync()
        else:
            y.start()

    def ask_sign_in(self):
        d = Adw.AlertDialog(heading=tr("Sign in to YouTube", "YouTube'da oturum aç"),
                            body=tr("Google's own page opens in a window. Your subscriptions and the playlists you choose are then kept in sync, and members-only videos play. Everything else stays without an account.\n\n"
                                    "The app never sees your password. Only YouTube's sign-in cookies are kept, in a file only you can read, and they are sent to youtube.com alone. "
                                    "Using an account outside YouTube's own apps is against its terms and at your own risk.",
                                    "Google'ın kendi sayfası bir pencerede açılır. Sonra aboneliklerin ve seçtiğin listeler eşit tutulur, üyelere özel videolar oynar. Geri kalan her şey hesapsız çalışır.\n\n"
                                    "Uygulama parolanı görmez. Yalnızca YouTube'un oturum çerezleri, sadece senin okuyabildiğin bir dosyada tutulur ve yalnızca youtube.com'a gönderilir. "
                                    "Hesabı YouTube'un kendi uygulamaları dışında kullanmak koşullarına aykırıdır, risk sana aittir."))
        d.add_response("no", tr("Cancel", "Vazgeç"))
        d.add_response("file", tr("Use cookies.txt…", "cookies.txt kullan…"))
        d.add_response("yes", tr("Sign in…", "Oturum aç…"))
        d.set_response_appearance("yes", Adw.ResponseAppearance.SUGGESTED)
        d.set_default_response("yes")
        d.connect("response", lambda _, r: self.sign_in() if r == "yes" else self.pick_cookies() if r == "file" else None)
        d.present(self)

    def sign_in(self):
        if self.signing:
            return
        self.signing = True
        self.say("account", tr("Waiting for the sign-in window…", "Oturum açma penceresi bekleniyor…"))

        def done(ok, err):
            self.signing = False
            self.say("account", "")
            if err:
                self.toast(err)
            elif ok:
                self.signed_in()
            else:
                self.refused()
        # not bg(): the window can stay open for minutes and would hold up one of its few threads
        def work():
            try:
                r = self.app.account.sign_in(), None
            except Exception as e:
                r = None, str(e) or type(e).__name__
            GLib.idle_add(lambda: done(*r) and False)
        threading.Thread(target=work, daemon=True, name="signin").start()

    def refused(self):
        """Google doesn't accept sign-ins from every app. That is its decision: the app doesn't pose as another browser."""
        d = Adw.AlertDialog(heading=tr("Google didn't allow signing in here", "Google burada oturum açmaya izin vermedi"),
                            body=tr("Google decides which apps may show its sign-in page. You can still sign in with a file: in your browser, sign in to youtube.com in a private window, export cookies.txt there with an extension, "
                                    "close that window without signing out, and pick the file here.",
                                    "Oturum sayfasını hangi uygulamaların gösterebileceğine Google karar verir. Yine de bir dosyayla oturum açabilirsin: tarayıcında gizli pencerede youtube.com'da oturum aç, bir eklentiyle cookies.txt dışa aktar, "
                                    "oturumu kapatmadan pencereyi kapat ve dosyayı buradan seç."))
        d.add_response("no", tr("Cancel", "Vazgeç"))
        d.add_response("yes", tr("Choose cookies.txt…", "cookies.txt seç…"))
        d.connect("response", lambda _, r: r == "yes" and self.pick_cookies())
        d.present(self)

    def pick_cookies(self):
        def go(path):
            bg(lambda: self.app.account.load_file(path), lambda _r, err: self.toast(err) if err else self.signed_in())
        self.pick_file("cookies.txt", ("*.txt",), go)

    def signed_in(self):
        """New cookies are there: ask YouTube whose they are, then what to sync."""
        def done(name, err):
            if err:
                self.toast(err)
                self.app.ytsync._tell()
                return
            self.app.ytsync.signed_in(name)
            self.toast(tr(f"Signed in: {name}", f"Oturum açıldı: {name}"))
            self.sync_account()
        bg(self.app.account.check, done)

    def sign_out(self):
        self.app.account.sign_out()
        self.app.ytsync.forget()

    def choose_sync(self):
        y = self.app.ytsync
        self.say("account", tr("Reading your playlists…", "Listelerin okunuyor…"))

        def done(lists, err):
            self.say("account", "")
            if err:
                self.toast(err)
                if self.app.account.expired or not self.app.account.usable:
                    return
            first, names = not y.chosen, {i: n for i, n, _ in lists or [(p["id"], p["name"], "") for p in y.d["playlists"]]}
            rows = [("", tr("Subscriptions", "Abonelikler"), tr("Followed here as channels", "Burada kanal olarak takip edilir"), first or y.d["subs_on"])]
            rows += [(i, n, feeds.local_info(c), y.has(i)) for i, n, c in lists or [(i, n, "") for i, n in names.items()]]

            def go(picked):
                y.choose("" in picked, [(i, names[i]) for i in picked if i])
                y.start()
            check_dialog(self, tr("Sync with YouTube", "YouTube ile eşitle"),
                         tr("These follow your YouTube account from now on. Your account itself is never changed.", "Bunlar artık YouTube hesabını takip eder. Hesabında hiçbir şey değiştirilmez."),
                         rows, tr("Sync", "Eşitle"), go)
        bg(self.app.account.playlists, done)

    def account_changed(self):
        y = self.app.ytsync
        self.say("ytsync", y.progress if y.running else "")

    def account_synced(self, auto, error, new, gone, failed):
        """An automatic sync only speaks up when something changed or the user has to sign in again."""
        if isinstance(error, SignedOut):
            t = Adw.Toast(title=GLib.markup_escape_text(str(error)), button_label=tr("Sign in…", "Oturum aç…"), timeout=12)
            t.connect("button-clicked", lambda *_: self.ask_sign_in())
            self.toasts.add_toast(t)
            return
        page = self.nav.get_visible_page()
        if (new or gone) and page.root == "feed":
            page.fill()
            page.update(False)
        elif new or gone:
            self.reload_page("following")
        parts = [tr(f"{new} new channels followed", f"{new} yeni kanal takip edildi")] if new else []
        if gone:
            parts.append(tr(f"{gone} channels unfollowed", f"{gone} kanal takipten çıkarıldı"))
        if not auto and (error or failed):
            parts.append(self.app.ytsync.error)
        if parts or not auto:
            self.toast(" · ".join(parts) or tr("Up to date with YouTube", "YouTube ile eşit"))

    def unsubscribe(self, i):
        def go():
            def done(_r, err):
                if err:
                    self.toast(err)
                else:
                    self.unfollow([i.id])
            bg(lambda: self.app.account.unsubscribe(i.id), done)
        self.confirm(tr(f"Unsubscribe from {i.title}?", f"{i.title} aboneliğinden çıkılsın mı?"), tr("This changes your YouTube account.", "Bu, YouTube hesabını değiştirir."), tr("Unsubscribe", "Abonelikten çık"), go)

    # ---- custom feeds ----

    def edit_feed(self, f):
        FeedChannels(self, f).present(self)

    def add_to_feed(self, channels):
        c = self.app.custom

        def put(f):
            n = c.add_channels(f, channels)
            self.toast(tr(f"Added to {f['name']}", f"{f['name']} akışına eklendi") if n else tr(f"Already in {f['name']}", f"Zaten {f['name']} akışında"))
        m = Menu()
        for f in c.all:
            m.add(f["name"], lambda f_=f: put(f_))
        m.section()
        m.add(tr("New feed…", "Yeni akış…"), lambda: self.ask_name(tr("New feed", "Yeni akış"), "", lambda n: put(c.add(n))))
        m.popup(self.nav, (self.nav.get_width() // 2, 90))

    # ---- downloads ----

    def download(self, tracks, batch=""):
        """With the default format from the settings."""
        n = self.app.downloader.add(tracks, batch, {"kind": "audio"})
        self.toast(tr(f"Downloading {n} songs", f"{n} şarkı indiriliyor") if n else tr("Already downloaded", "Zaten indirilmiş"))

    def gather(self, name, read, batch="", then=None):
        """Read a long list ([read](progress, stopped) -> videos), then download it or call [then](videos)."""
        if self.gathering:
            self.gathering.set()
        stop = self.gathering = threading.Event()
        self.say("gather", tr(f"Reading {name}…", f"{name} okunuyor…"))

        def done(items, err):
            if stop.is_set():
                return
            self.gathering = None
            self.say("gather", "")
            if err or not items:
                self.toast(err or tr("Nothing found.", "Bir şey bulunamadı."))
            elif then:
                then(items)
            else:
                self.ask_download([i.track for i in items], batch)
        bg(lambda: read(lambda n: GLib.idle_add(self.say, "gather", tr(f"Reading {name}: {n}", f"{name} okunuyor: {n}")), stop.is_set), done)

    def ask_link(self):
        def go(s):
            kind, v = web.target(s, True)
            if kind == "video":
                bg(lambda: yt.info(v, alt_region=self.app.settings["region"]),
                   lambda i, err: self.toast(err) if err else self.ask_download([web.Item("video", v, i.title, i.author, i.channel_id, i.dur).track], info=i))
            elif kind == "playlist":
                self.gather(tr("the playlist", "Liste"), lambda say, stop: web.whole_playlist(v, progress=say, stop=stop, region=self.app.settings["region"])[1])
            elif kind in ("channel", "url"):
                self.find_channel(s, lambda i, t: self.gather(t, lambda say, stop: web.whole_channel(i, progress=say, stop=stop, region=self.app.settings["region"])[1], t))
            else:
                self.toast(tr("That isn't a YouTube link", "Bu bir YouTube bağlantısı değil"))
        self.ask_name(tr("Download from a link", "Bağlantıdan indir"), "", go, tr("A YouTube video, playlist or channel.", "Bir YouTube videosu, listesi ya da kanalı."), tr("Continue", "Devam"))

    def ask_download(self, tracks, batch="", info=None):
        """Music or video, format and quality; sizes and dubs are shown for a single one. The choice is remembered."""
        if not tracks:
            return
        s, one = self.app.settings, len(tracks) == 1
        st = {"info": info, "ps": [], "langs": []}
        fmt = Adw.ComboRow(title=tr("Format", "Biçim"))
        fmts = [("m4a", False, tr("M4A, best", "M4A, en iyi")), ("m4a", True, tr("M4A, small", "M4A, küçük")), ("opus", False, tr("Opus, best", "Opus, en iyi")), ("opus", True, tr("Opus, small", "Opus, küçük"))]
        qual, dub = Adw.ComboRow(title=tr("Quality", "Kalite")), Adw.ComboRow(title=tr("Audio language", "Ses dili"), visible=False)
        g = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE, css_classes=["boxed-list"])
        for r in (fmt, qual, dub):
            g.append(r)

        def mb(n):
            return f"  ·  {n / 1e6:.{int(n < 1e7)}f} MB" if n else ""

        def fill():
            i = st["info"]
            at = fmt.get_selected()
            names = []
            for f, low, name in fmts:
                a = i and yt.pick_audio(i.formats, f, low)
                names.append(name + (mb(int(a.get("contentLength") or 0)) if a else ""))
            fmt.set_model(Gtk.StringList.new(names))
            fmt.set_selected(at if at < len(fmts) else next((k for k, x in enumerate(fmts) if x[:2] == (s["dl_fmt"], s["dl_low"])), 0))
            st["ps"] = yt.video_choices(i.formats) if i else [(p, "avc", 30, 0) for p in (2160, 1440, 1080, 720, 480, 360)]
            qual.set_model(Gtk.StringList.new([f"{p}p{fps if fps > 30 else ''}{' (AV1)' if c == 'av1' else ''}{mb(n)}" for p, c, fps, n in st["ps"]]))
            near = yt.closest(st["ps"], s["dl_p"])
            if near:
                qual.set_selected(st["ps"].index(near))
            st["langs"] = yt.languages(i.formats) if i else []
            dub.set_visible(bool(st["langs"]))
            dub.set_model(Gtk.StringList.new([n + (tr(" (original)", " (özgün)") if o else "") for _, n, o in st["langs"]]))
        fill()

        def kind(k):
            fmt.set_visible(k == "audio")
            qual.set_visible(k == "video")
        kinds = toggles([("audio", tr("Music", "Müzik")), ("video", "Video")], s["dl_kind"], kind)
        kinds.set_halign(Gtk.Align.CENTER)
        kind(s["dl_kind"])
        d = Adw.AlertDialog(heading=tr("Download", "İndir"), body=tracks[0].title if one else tr(f"{len(tracks)} videos", f"{len(tracks)} video") + (f" · {batch}" if batch else ""),
                            extra_child=box(kinds, g, vertical=True, spacing=12), default_response="yes", close_response="no")
        d.add_response("no", tr("Cancel", "Vazgeç"))
        d.add_response("yes", tr("Download", "İndir"))
        d.set_response_appearance("yes", Adw.ResponseAppearance.SUGGESTED)

        def go(_, r):
            st["closed"] = True
            if r != "yes":
                return
            k, f = kinds.get_active_name(), fmts[fmt.get_selected()]
            s["dl_kind"] = k
            if k == "audio":
                s["dl_fmt"], s["dl_low"] = f[:2]
            elif st["ps"]:
                s["dl_p"] = st["ps"][qual.get_selected()][0]
            o = {"kind": k, "fmt": f[0] if k == "audio" else "m4a", "low": f[1] if k == "audio" else False, "p": s["dl_p"]}
            if st["langs"] and not st["langs"][dub.get_selected()][2]:
                o["lang"] = st["langs"][dub.get_selected()][0]
            n = self.app.downloader.add(tracks, batch, o)
            self.toast(tr(f"Downloading {n}", f"{n} öge indiriliyor") if n else tr("Already downloaded", "Zaten indirilmiş"))
        d.connect("response", go)
        d.present(self)
        if one and not info:
            def got(i, err):
                if not err and not st.get("closed"):
                    st["info"] = i
                    fill()
            bg(lambda: yt.info(tracks[0].key, alt_region=s["region"]), got)

    def open_job(self, j):
        if j.state == "done" and os.path.exists(j.path):
            if j.kind == "video":
                self.watch([web.Item.of(j.track)], 0)
            else:
                self.player.play_list([j.track])
        elif j.state in ("failed", "canceled"):
            self.app.downloader.retry([j])

    def delete_files(self, files, title):
        """[files]: [(key, path, video)]"""
        def go():
            gone, err = tidy.trash([f for _, f, _ in files])
            for k, f, v in files:
                if f in gone:
                    self.app.downloads.forget(k, v)
            self.app.playlists.moved({f: None for f in gone if any(k == f for k, _, _ in files)})
            if err:
                self.toast(err)
            self.reload_page("library")
            self._refresh()
        n = len(files)
        self.confirm(tr("Delete the file?", "Dosya silinsin mi?") if n == 1 else tr(f"Delete {n} files?", f"{n} dosya silinsin mi?"),
                     (f"“{title}” " if title else "") + tr("moves to the trash.", "çöp kutusuna taşınır."), tr("Delete", "Sil"), go)

    def files_moved(self, to):
        """{old path: new path or song key}: files the library tools moved or merged."""
        if not to:
            return
        app = self.app
        app.downloads.moved({a: b for a, b in to.items() if b.startswith("/")})
        app.playlists.moved(to)
        app.history.moved(to)
        app.resume.moved(to)
        app.phone.moved(to)
        for t in self.player.q.items:
            t.key = to.get(t.key, t.key)

    def mend(self, what):
        """Covers or albums that saved songs lack."""
        d = self.app.downloader
        self.say("mend", tr("Checking the downloads…", "İndirilenler denetleniyor…"))

        def work():
            from .downloads import find_album
            keys, n = d.without_cover() if what == "cover" else d.without_album(), 0
            for i, k in enumerate(keys):
                GLib.idle_add(self.say, "mend", (tr("Adding covers", "Kapaklar ekleniyor") if what == "cover" else tr("Looking up albums", "Albümler aranıyor")) + f" {i + 1}/{len(keys)}")
                e = self.app.downloads.d.get(k)
                t = Track.from_dict(e["t"]) if e else None
                if not t or self.player.track and self.player.track.key == k:
                    continue  # not the file that is playing
                if what == "album":
                    t.album = find_album(t)
                    if not t.album:
                        continue
                elif not t.thumb.startswith("https://"):
                    t.thumb = remix.video_thumb(k)
                d.rewrite(k, t)
                n += 1
            return n, len(keys)

        def done(r, err):
            self.say("mend", "")
            self.toast(err or tr(f"{r[0]} of {r[1]} songs mended", f"{r[1]} şarkıdan {r[0]} tanesi tamamlandı"))
            self.reload_page("library")
        bg(work, done)

    # ---- playlists that follow a source ----

    def import_spotify(self, kind, id_):
        """A pasted Spotify link: profiles and lists are converted on the Spotify page."""
        self.open_root("spotify")
        page = self.nav.get_visible_page()
        if kind == "artist":
            self.app.spotify.read_artist(id_, "", page.releases)
        else:
            page.find(f"spotify:{kind}:{id_}")

    def update_playlist(self, pid):
        p = self.app.playlists.get(pid)
        src = p["source"]
        if src.startswith("yt:") and self.app.ytsync.has(src[3:]):
            self.sync_account()
            return
        if src.startswith("yt:"):
            self.say("import", tr("Reading the playlist…", "Liste okunuyor…"))

            def done(r, err):
                self.say("import", "")
                if err or not r.tracks:
                    self.toast(err or tr("There are no playable songs here.", "Burada çalınabilir şarkı yok."))
                    return
                self.app.playlists.mirror(src, p["name"], r.tracks)
                self.toast(tr("Up to date", "Güncel"))
            bg(lambda: remix.whole(src[3:]), done)
            return
        _, kind, id_ = src.split(":")
        sp = self.app.spotify
        if not sp.get(id_):
            sp.choose(spotify.Found("", "", []), [(kind, id_, p["name"])])
        self.toast(tr("Updating from Spotify…", "Spotify'dan güncelleniyor…"))
        sp.start(only=id_)

    def spotify_changed(self):
        self.say("spotify", self.app.spotify.progress if self.app.spotify.running else "")

    # ---- the account part of the settings ----

    def account_group(self):
        a, y, s = self.app.account, self.app.ytsync, self.app.settings
        g = Adw.PreferencesGroup(title=tr("YouTube account (optional)", "YouTube hesabı (isteğe bağlı)"),
                                 description=tr("Keeps subscriptions and playlists in sync and plays members-only videos. Everything else works without one.",
                                                "Abonelikleri ve listeleri eşit tutar, üyelere özel videoları oynatır. Geri kalan her şey hesapsız çalışır."))

        def btn(text, go):
            b = Gtk.Button(label=text, valign=Gtk.Align.CENTER)
            b.connect("clicked", lambda *_: go())
            return b
        who, what, when = Adw.ActionRow(), Adw.ActionRow(title=tr("What to sync", "Eşitlenenler")), Adw.ActionRow(title=tr("Last sync", "Son eşitleme"))
        auto = Adw.SwitchRow(title=tr("Sync automatically", "Otomatik eşitle"), subtitle=tr("At the start and every hour while the app is open", "Açılışta ve uygulama açıkken her saat"), active=s["yt_auto"])

        def switched(*_):
            s["yt_auto"] = auto.get_active()
            if y.due():
                y.start(auto=True)
        auto.connect("notify::active", switched)
        in_, out, now = btn(tr("Sign in…", "Oturum aç…"), self.ask_sign_in), btn(tr("Sign out", "Oturumu kapat"), self.sign_out), btn(tr("Sync now", "Şimdi eşitle"), self.sync_account)
        who.add_suffix(in_)
        who.add_suffix(out)
        what.add_suffix(btn(tr("Choose…", "Seç…"), self.choose_sync))
        when.add_suffix(now)

        def show():
            on, n = a.usable, len(y.d["playlists"])
            who.set_title(GLib.markup_escape_text(a.name or tr("Signed in", "Oturum açık")) if on else tr("Not signed in", "Oturum açık değil"))
            who.set_subtitle(tr("YouTube ended the sign-in: sign in again", "YouTube oturumu sonlandırdı: yeniden oturum aç") if on and a.expired else "")
            in_.set_visible(not on or a.expired)
            out.set_visible(on)
            for r in (auto, what, when):
                r.set_visible(on and not a.expired)
            when.set_visible(on and not a.expired and y.chosen)
            what.set_subtitle(", ".join(x for x in (tr("Subscriptions", "Abonelikler") if y.d["subs_on"] else "", tr(f"{n} playlist{'s' if n > 1 else ''}", f"{n} liste") if n else "") if x) or tr("Nothing yet", "Henüz bir şey yok"))
            when.set_subtitle(GLib.markup_escape_text(y.progress if y.running else y.error or feeds.ago(y.d["synced"]) or tr("Never", "Hiç")))
            now.set_sensitive(not y.running)
        g.connect("map", lambda *_: (show(), show in y.listeners or y.listeners.append(show)))
        g.connect("unmap", lambda *_: show in y.listeners and y.listeners.remove(show))
        show()
        for r in (who, auto, what, when):
            g.add(r)
        return g
