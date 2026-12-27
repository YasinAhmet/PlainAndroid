"""Keeping subscriptions and playlists the same as in the user's YouTube account: at the start, every hour, and on request.

One way only: YouTube is read, never changed. What the user changed here stays: a channel unfollowed here isn't followed again, one followed
only here isn't dropped, and playlists follow the rules of Playlists.mirror. Nothing is synced before the user picked what to sync.
"""
import threading
import time

from . import yt
from .account import SignedOut
from .lang import tr
from .store import DATA, read, write


def changes(before, now, whole):
    """[before]: the channel ids of the last sync, [now]: [(id, title)] -> (to follow, ids to unfollow, ids to remember).

    An empty or cut-off answer never unfollows anything."""
    ids, old = {i for i, _ in now}, set(before)
    gone = old - ids if whole and ids else set()
    return [(i, t) for i, t in now if i not in old], gone, sorted(ids | old - gone)


class AccountSync:
    EVERY, AGAIN = 3600, 600  # seconds: between syncs, and after one that failed
    EMPTY = {"who": "", "subs_on": False, "subs": [], "playlists": [], "synced": 0}  # playlists: [{id, name, made}]

    def __init__(self, account, follows, playlists, settings, post):
        """[post](fn, *args) runs something on the main thread."""
        self.path = DATA / "account_sync.json"
        self.d = {**self.EMPTY, **read(self.path, {})}
        self.account, self.follows, self.playlists, self.settings, self.post = account, follows, playlists, settings, post
        self.running, self.again, self.tried = False, False, 0
        self.progress, self.error = "", ""
        self.listeners = []  # called on the main thread
        self.done = lambda **result: None  # auto, error (an exception or None), new, gone, failed

    def _tell(self):
        for f in list(self.listeners):
            f()

    def _say(self, text):
        self.progress = text
        self.post(self._tell)

    def _save(self):
        write(self.path, self.d)

    # ---- main thread ----

    @property
    def chosen(self):
        return bool(self.d["subs_on"] or self.d["playlists"])

    def has(self, id_):
        return any(p["id"] == id_ for p in self.d["playlists"])

    def signed_in(self, name):
        """Another account than last time starts anew, so that it doesn't undo what came from the first."""
        if self.d["who"] and self.d["who"] != name:
            self.forget()
        self.d["who"], self.error, self.tried = name, "", 0
        self._save()
        self._tell()

    def forget(self):
        """Channels and playlists stay, they just stop following the account."""
        self.d = {**self.EMPTY, "subs": [], "playlists": []}
        self.error, self.again = "", False
        self._save()
        self._tell()

    def choose(self, subs, playlists):
        """[playlists]: [(id, name)]."""
        have = {p["id"]: p for p in self.d["playlists"]}
        if subs and not self.d["subs_on"]:
            self.d["subs"] = []
        # picked again after it was deleted here: made anew
        self.d.update(subs_on=subs, playlists=[{"id": i, "name": n, "made": bool(have.get(i, {}).get("made") and self._mine(i))} for i, n in playlists])
        self._save()
        self._tell()

    def _mine(self, id_):
        return self.playlists.by_source("yt:" + id_)

    def due(self, now=None):
        now, a = now or time.time(), self.account
        return bool(self.settings["yt_auto"] and self.chosen and a.usable and not a.expired and not self.running
                    and not 0 <= now - self.d["synced"] < self.EVERY and not 0 <= now - self.tried < self.AGAIN)

    def start(self, auto=False):
        if self.running:
            self.again = self.again or not auto  # what the user just chose isn't in the sync that is running
            return
        # a synced playlist the user deleted here must not come back
        self.d["playlists"] = [p for p in self.d["playlists"] if not p.get("made") or self._mine(p["id"])]
        self.running, self.error, self.tried = True, "", time.time()
        self.progress = tr("Syncing with YouTube…", "YouTube ile eşitleniyor…")
        self._tell()
        threading.Thread(target=self._work, args=(self.d, self.d["subs_on"], [(p["id"], p["name"]) for p in self.d["playlists"]], auto), daemon=True, name="ytsync").start()

    def _apply(self, d, subs, lists, failed, error, auto):
        """Everything that was read, in one go. Nothing when the user signed out meanwhile."""
        self.running, self.progress = False, ""
        new = gone = 0
        if d is self.d:
            if subs and d["subs_on"]:
                add, drop, d["subs"] = changes(d["subs"], *subs)
                new = self.follows.add(add) if add else 0
                gone = len(self.follows.remove(drop)) if drop else 0
            by = {p["id"]: p for p in d["playlists"]}
            for id_, tracks, whole in lists:
                p, mine = by.get(id_), self._mine(id_)
                if not p or not tracks or p.get("made") and not mine:
                    continue
                if mine and not whole:  # cut off: what is missing may still be there
                    have, src = {t.key for t in tracks}, set(mine.get("src", ()))
                    tracks += [t for t in self.playlists.tracks(mine["id"]) if t.key in src and t.key not in have]
                self.playlists.mirror("yt:" + id_, p["name"], tracks)
                p["made"] = True
            if error:
                self.error = str(error) or type(error).__name__
            elif failed:
                self.error = tr("Couldn't be read, kept as last synced: ", "Okunamadı, son hâli tutuldu: ") + ", ".join(failed)
            if not error:
                d["synced"] = int(time.time())
            self._save()
            self.done(auto=auto, error=error, new=new, gone=gone, failed=failed)
        self._tell()
        if self.again:
            self.again = False
            self.start()

    # ---- worker thread ----

    def _work(self, d, subs_on, playlists, auto):
        subs, lists, failed, error = None, [], [], None
        try:
            if subs_on:
                text = tr("Reading your subscriptions…", "Aboneliklerin okunuyor…")
                self._say(text)
                try:
                    subs = self.account.subscriptions(lambda n: self._say(f"{text} {n}"))
                except SignedOut:
                    raise
                except yt.YtError:
                    if not playlists:
                        raise
                    failed.append(tr("Subscriptions", "Abonelikler"))
            for n, (id_, name) in enumerate(playlists):
                self._say(tr(f"Reading {name} ({n + 1}/{len(playlists)})…", f"{name} okunuyor ({n + 1}/{len(playlists)})…"))
                try:
                    lists.append((id_, *self.account.playlist(id_)))
                except SignedOut:
                    raise
                except yt.YtError:
                    failed.append(name)
            if failed and not subs and not lists:
                raise yt.YtError(tr("YouTube couldn't be read (connection?)", "YouTube okunamadı (bağlantı?)"))
        except Exception as e:
            error = e
        self.post(self._apply, d, subs, lists, failed, error, auto)
