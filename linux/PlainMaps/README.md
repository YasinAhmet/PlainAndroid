# Plain Maps for Linux

The Android app Plain Maps, rewritten for the Linux desktop (Python, GTK 4, libadwaita, a small C core): one map for everything, with a switch between **Map** and **Trekking** above it. The place and the zoom stay when you switch. It shows what is saved without a connection and loads the rest as you look at it.

## Install

```sh
./install.sh              # for this user only, no root
./install.sh --uninstall
```

The script builds the C core and copies the app to `~/.local/lib/plainmaps`, so run it again after changing the code. It names the packages to install if one is missing, and gets pyarrow (190 MB, for the additional places) into the app's own folder unless the system has it. To try the code without installing: `./build.sh && GSK_RENDERER=gl python3 -m plainmaps`.

## Map mode

- **Offline cities**: İstanbul, Ankara, İzmir, Kocaeli, Antalya. All downloaded cities are on the one map, and searches and journeys run across all of them. Each has its whole street map, bus, metrobus, metro, tram, rail and ferry lines, stops, timetables and places. *Add more places* brings Overture's into a city that was downloaded before they were part of it.
- **Metrobüs and Marmaray**: the Metrobüs is a line of its own on the map, with its 44 stations and İETT's timetable. Marmaray has its 43 stations from Halkalı to Gebze. Typing *metrobüs* or *marmaray* in the search finds their stations.
- **Search** lines, stops, places and streets offline, addresses online. The search is in the title bar, always; typing starts it wherever the focus is. What it finds are pins on the map (the less important ones dots) and a list in the panel: pointing at one shows the other. Enter goes to the best match, and asks OpenStreetMap when the downloaded cities have none. *Search this area* repeats the search where the map was moved to. While an end of a journey is being picked, the chosen result becomes that end.
- **Click** a stop for its departures, a place for its details, anywhere else for the lines, stops and places around it. Lines have their variants, the other direction and the timetable.
- **Journeys** between two places: fewest changes first, with the lines that could be taken instead. *Now*, *Leave at* or *Arrive by* a day and time: each journey says when to leave, when one is there and how long it takes. Lines without a timetable (metro, ferries, dolmuş) are counted with typical speeds and waiting times; such times have a `~`. Journeys can be saved.
- **Dolmuş** lines and stops of İstanbul (174 lines), and the few that OpenStreetMap has of İzmir and Antalya. They come with the app, without a download. Nobody publishes their times. Settings → Journeys leaves them out of the journeys.
- **My places**: *Save place* on any stop, place or point (also with a right-click), with a name, a note, an icon and a colour. The icons are on the map at every zoom, in both modes; the note is shown whenever the place is opened. The list searches names and notes, and exports and imports a JSON file that the Android app reads too.
- **Fishing mode** (the *Fishing* button), the same as in the Android app: the sea and the lakes in bands of depth with lines between them and numbers, also where no city is downloaded. Click the water, or a fish icon, for its fish: each with its picture and how likely it is found today at that depth, in percent and colour. A fish has its marks numbered on a drawing, its year in twelve bars, limits, closed season, usual length, depth, bait, how to put it on the hook, gear and how to catch it. The guide is a small wiki: highlighted words open the pages of other fish, baits, lures, rigs and skills, with ways back and forward (<kbd>Alt</kbd>+<kbd>←</kbd>, <kbd>Alt</kbd>+<kbd>→</kbd>) and a search. The percentages are rules of thumb and nearly all lake depths are estimates. The depths are not for navigation; check the current communiqué before fishing.
- **What to try** (in fishing mode): where to go, from when to when and for what, for each day of the week and on every water's page, from the season, feeding hours, wind, rain, pressure and waves. The weather comes with one button, and by itself once a day while fishing mode is on (can be switched off; never on a metered connection). It is asked for the guide's waters, never for where you look.
- **Search packs**: several names in one click, such as all common supermarkets; every place found is on the map. *Place types* narrows a search to, say, pharmacies or parks.
- **Lines nearby**: a point's and a place's page list the lines within 100 to 400 m with their next departures; `(last)` marks the day's last.
- **What the map shows**: buttons above the map switch bus lines, rail, ferries, bus stops, places, street names, district names, footpaths, dolmuş lines, saved places and cameras on and off. The eye button puts the buttons themselves away. They work on downloaded cities; search and *What is here?* still find what is hidden.
- **Announcements and times** (İstanbul, Ankara): the operator's announcements and today's planned departures, without downloading the map again.
- **Cameras** (plugin, İstanbul): the public traffic cameras (blue) and live views (red) on the map. Point at one for a small live picture, click for a large one that stays open. Without sound. When a stream is down, the latest still pictures are shown if there are any. While İBB sends nothing from any traffic camera they are hidden; every 5 minutes the app looks whether they are back. The camera button on the map hides them; Settings → Plugins switches the plugin off. Needs `gir1.2-gstreamer-1.0 gstreamer1.0-plugins-good gstreamer1.0-libav`.

## Trekking mode

- **Topo and satellite** maps, elevation under the pointer, daylight.
- **Trails**: draw them by clicking (they follow the paths), or open GPX, KML and KMZ files. Length, climb, walking time and the elevation diagram; save as GPX.
- **Offline areas**: what is visible, or only the strip along a trail. Optionally with *likely private land*: fields, houses, fences, military zones. There is no public ownership map, so this is an estimate.

Keys: Ctrl+1 Map, Ctrl+2 Trekking, Ctrl+F search (Enter the best match, ↓ the list, Esc ends it), Esc back, +/− zoom, arrows move, F9 side panel, Ctrl+Z undo while drawing.

Not ported, because they need a phone: recording a hike with GPS, *my location*, the heat map of places visited, photos on the map. Trekking's dated satellite pictures (Esri Wayback) are only in the Android app. The other way round, the Android app has no map outside the downloaded cities, no Overture places and no light theme.

## Data

| | |
|---|---|
| City maps, places, rail and ferries | OpenStreetMap, extracts of openstreetmap.fr. İstanbul comes out of the Marmara extract it shares with Kocaeli (the Android app asks BBBike and Overpass) |
| More places | Overture Maps (Meta, Foursquare, Microsoft and others): what OpenStreetMap lacks, from a confidence of 0.7, businesses and services only with an address. Seen when zoomed in closely, and in the search. Some are out of date or in the wrong category |
| Buses, Metrobüs | İBB open data / İETT, EGO, ESHOT, Kocaeli open data. Antalya: only the few lines in OpenStreetMap, without times |
| Cameras | The list of İBB's traffic map (uym.ibb.gov.tr), the video servers of its app CepTrafik (plain HTTP), and İstanbul'u Seyret. None is a documented API: İBB can change or close them |
| Dolmuş, depths, fishing guide | `shared/maps` (its README has the sources): İBB open data and OpenStreetMap; EMODnet Bathymetry; lake depths estimated from each lake's shape; general knowledge with the limits of the amateur fishing communiqué 6/2 |
| Weather | Open-Meteo.com (CC BY 4.0) |
| Topo, and the ground of the map mode where no city is downloaded | OpenTopoMap |
| Satellite, elevation | Esri World Imagery, Mapzen terrain tiles |
| Paths, place search, private land | brouter.de, Nominatim, Overpass and ESA WorldCover |

`tile.openstreetmap.org` is not used: its rules exclude apps with offline maps, and it refuses this one.

## Files

| | |
|---|---|
| `~/.local/share/plainmaps/` | cities, offline areas, trails, saved places (`places.json`), settings |
| `~/.cache/plainmaps/` | viewed map tiles (500 MB limit, see Settings) |

## Code

- `core.c`, `native.py`: drawing city tiles, reading OpenStreetMap extracts, the road graph.
- `sync.py` builds a city (`cities.py`, `osm.py`, `gtfs.py`, `ego.py`), in a process of its own. `overture.py`: the additional places. `live.py`: announcements and today's times. `db.py`: the city database, search, departures. `router.py`: journeys.
- `tiles.py`: map tiles, their cache and offline areas. `download.py`: fills the areas. `land.py`: private land. `trek.py`: elevation, trails, files, place search.
- `mapview.py`: the map. `finder.py`: the search, its results in the panel and on the map. `packs.py`: search packs and place types. `details.py`: what can be hidden on it. `window.py`, `panel.py`, `citypanel.py`, `trekpanel.py`, `widgets.py`: the interface. Every text is `tr("English", "Türkçe")`.
- `places.py`, `myplaces.py`: saved places, their file and their pages. `fishing.py`, `depth.py`, `fishmode.py`, `wiki.py`: the fishing guide, the depths, the mode with its pages, and the guide's articles and links. `advice.py`, `weather.py`, `advicepage.py`: what to try, the forecast behind it and its pages; `advice.py` and `Fish.chance` have to give the same numbers as `Advice.kt` and `Fishing.kt`. `fishart.py`: the pictures and the year's bars. They read `shared/maps`, which `install.sh` copies next to the code as `data/`; `db.py` attaches a city's dolmuş file to its database.
- `plugins/`: extras that can be switched off; `cameras.py` is the first. `plugins/__init__.py` says what a plugin has to offer.

Tests (offline, after `./build.sh`): `python3 -m unittest discover -s tests`
