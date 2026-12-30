# Plain Media for Linux

The Android app Plain Media, rewritten for the Linux desktop (Python, GTK 4, libadwaita, GStreamer): music and YouTube without ads and without needing an account, downloads, and playlists that follow Spotify or your YouTube account. About 100 MB of memory while music plays; a video opens in a process of its own (about 350 MB more, most of it the graphics driver) and gives it all back when it is closed.

## Install

```sh
./install.sh              # for this user only, no root
./install.sh --uninstall
```

The script copies the app to `~/.local/lib/plainmedia`, so run it again after changing the code. It names the packages to install if one is missing. To try the code without installing: `python3 -m plainmedia`.

## What it does

- **Music**: search YouTube Music for songs, albums, artists and playlists. Queue with shuffle, repeat, drag to reorder, *play next*; gapless; speed 0.5–2×; sleep timer that fades out; the last queue and position come back at the next start, and long songs resume where they were left.
- **YouTube**: search videos, channels and playlists with filters; channel pages (videos, Shorts, playlists, newest / popular / oldest). Every video can be watched or only listened to.
- **Feed**: follow channels on this computer, or import them from a Google Takeout file (`subscriptions.csv` or the whole zip). New videos of all of them in one list, with filters. **Custom feeds** group channels by topic, followed or not.
- **YouTube account** (optional): *Settings → YouTube account → Sign in…* opens Google's own page in a window. Then choose what to sync: subscriptions, liked videos, watch later and your playlists, private ones too. They are brought up to date at the start and every hour while the app is open (can be switched off), or with *Sync now*. One way only: syncing changes nothing in the account, and what you removed here stays removed. If Google refuses the sign-in window, a `cookies.txt` exported from your browser works too. Only YouTube's sign-in cookies are kept, in a file only you can read, and they are sent only to youtube.com. The account also plays members-only videos.
- **Video**: its own window with quality up to 2160p, dubs, speed, full screen, *listen instead*, and resume.
- **Spotify**: paste a public profile, playlist, album or artist. The chosen playlists are matched to YouTube Music and can be synced again later: songs added there are added here, what you changed here stays. Optionally the songs are downloaded too. *Wrong song* picks another match. No Spotify account; only what is public can be read.
- **Downloads**: music as tagged `.m4a` or Opus with cover and real album, video as `.mp4` up to the chosen quality; whole playlists and channels; parallel, with cancel, retry and continue after a restart.
- **Library** of the Music and Videos folders: songs, artists, albums, genres, folders, videos. Finds duplicates, sorts files into `LocalMusic/<Artist>/<Album>/` (shown first, can be undone), makes albums out of songs with the same cover or shared words, fixes missing covers and albums. Removed files go to the trash.
- **Playlists**, favourites, and history (recently / most played), kept only on this computer.
- **Phone** (*Phone* in the sidebar, off at first): two-way sync with Plain Media on an Android phone in the same network, paired once with a code. Songs only one side has are copied to the other as the files they are, your own too; the same song isn't copied twice; nothing is deleted, so a song removed on one side only comes back. YouTube Music leads for artist and album names, so a file of your own joins the album it belongs to; the files keep their tags. Playlists are not synced.
- **Discord status** (optional, off at first): shows the song, artist, cover and progress as *Listening to* on your Discord profile while music plays; nothing when paused, and not for videos. Needs the Discord app on this computer and an application ID (Settings → Discord says how to make one). A cover that is only on this computer is not sent.
- **Sound output** (*Settings → Sound output*): automatic plays on a connected Bluetooth, USB or wired headphone or speaker, else on the monitor; with neither, music pauses and videos are silent. It moves at once when a device comes or goes. Or choose one device, or the system's own output. A USB microphone with a headphone jack is left out until you switch it on there.
- **Themes** (*Settings → Appearance*): dark grey, slate, night blue, coffee, black, sepia, light, or your own background colour, and any accent colour. They change at once; text is kept readable on whatever you pick. The video window stays black around the picture.
- Media keys and the desktop's player controls (MPRIS); opens audio and video files and pasted links. Closing the window while music plays or something downloads keeps it going; Ctrl+Q quits.

Keys: Space play/pause, Ctrl+←/→ previous/next, Ctrl+↑/↓ volume, Ctrl+F search, Alt+← back, Ctrl+N new playlist, Ctrl+W close, Ctrl+Q quit.

Names are links: the artist or channel opens its page, the album (or the title and cover in the player bar) the album. A video that is on no album leads to its uploader. Names that are cut off show in full in a tooltip.

In the video window: Space, ←/→ 10 s, ↑/↓ volume, F full screen, N/P next and previous, Esc.

Not ported, because they only make sense on a phone or are done differently here: Wi-Fi-only downloads, picture-in-picture, the cache of watched videos, the update check. Live streams don't play.

## Files

| | |
|---|---|
| `~/.local/share/plainmedia/` | settings, playlists, history, follows, feeds, Spotify matches, download list, optional account and what it syncs (JSON) |
| `~/.cache/plainmedia/` | played songs (1 GB limit, see Settings), covers |
| `~/Music/PlainDownload/`, `~/Videos/PlainDownload/` | downloads |

## Code

- `yt.py`: YouTube clients, stream links and formats. **When playback breaks, update this file** together with `Clients.kt` (see the note at its top).
- `web.py`: YouTube search, channels, playlists and RSS. `remix.py`: the same for YouTube Music. `feeds.py`: follows, the feed, custom feeds, filters, resume.
- `spotify.py`, `spotify_js.py`: public Spotify pages, matching and sync. `helper.py`: a short-lived process with a hidden web page that reads what Spotify shows only to browsers.
- `account.py`, `ejs/`: the optional YouTube account. `signin.py`: Google's sign-in page in a window (stock WebKitGTK, never disguised as another browser). `ytsync.py`: the automatic sync. `botcheck.py`: YouTube's "not a bot" page.
- `stream.py`: song cache and the local server that plays a song while it is still arriving. `downloads.py`: the download queue.
- `playqueue.py` (port of `PlayQueue.kt`), `player.py` (GStreamer), `video.py` (the video window, a process of its own), `outputs.py` (which device plays, needs `pactl`), `mpris.py`, `discord.py` (the Discord status).
- `phonesync.py` (the server the phone talks to: TLS, TCP port 47801), `phonepage.py`, `lead.py` (artist and album names from YouTube Music).
- `library.py`, `tags.py`, `tidy.py` (duplicates, folders, albums, trash), `store.py` (settings, playlists, history).
- `window.py`, `actions.py`, `pages.py`, `ytpages.py`, `libpages.py`, `syncpages.py`, `pagebase.py`, `widgets.py`: the interface. `theme.py`: its colours. Every text is `tr("English", "Türkçe")`.

Tests (offline): `python3 -m unittest discover -s tests`
`PLAINMEDIA_SINK="fakesink sync=true"` runs the app without sound. `GSK_RENDERER=gl` draws with the GPU (about twice the memory).
