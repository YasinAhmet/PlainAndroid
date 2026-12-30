# Plain Maps (city map + Trekking + Heatmap)

Formerly Plain Istanbul Map. Since 3.0 one app with three tabs. It keeps Plain Istanbul Map's package
(`app.plain.maps`) and paths (files/data.db, prefs "app"), so the synced Istanbul data carries on after the update.

| Module | What | Was |
|---|---|---|
| `app` | Application (tab list, per-process setup), launcher icon | — |
| `citymap` | Map tab (`MainActivity`, main process): one map with a card per city. Every city's sync service has a process of its own (`:istanbul`, `:ankara` …, `CityServices.kt`) | the istanbul/ankara product flavors |
| `trekking` | Trekking tab, `:trail` process ([trekking/README.md](trekking/README.md)) | Plain Trekking (`app.trekmap.trail`) |
| `trekking` (Heat*.kt, Fog.kt) | Heatmap tab and its tracker, `:heat` process | — |
| `:shared` | `../PlainShared` | — |

- **City cards (since 4.0).** `Board.layout` puts the cities' boxes in rows with a gap; `MapView` keeps `cx, cy` in the active
  card's real coordinates and draws the others shifted. `City.id` in the main process is the active card, in a sync's process
  its city. A sync tells the map how far it is through `files/syncstate-<id>` (`SyncState`). Every city but Istanbul keeps its data in files/<id>/,
  cache/<id>/, prefs "app_<id>", log sync-<id>.log. The cities are one table, `City.all` (since 3.6).
- **First visit.** A city without data is an empty card, "Tap to download"; nothing downloads unless the user says so.
- **Trekking data.** The former Plain Trekking hands over plans, tracks, photos, offline map packs and settings once;
  its prefs "app" become "trail" (Istanbul owns "app"). Ankara has nothing to import (it was never released).
- Plain Trekking's photos still go to Plain Camera (IMAGE_CAPTURE named at `app.plain.camera`).

## Since 4.0, also in the desktop app (`linux/PlainMaps`)

- **Names.** Place and station names are no longer baked into the tiles; `Label.choose` lays them out at one constant size.
- **Journeys by the clock** (since 4.1; `TransitPlan.kt`, `Journeys.kt`, `JourneyPages.kt`, `JourneyViews.kt`). Public transport only, leaving now,
  at or arriving by a time, over timetables; metro, trams, trains, ferries and dolmuş have theirs in `times_<city>.json`. Every ride has its
  forks: what to take when it is missed or one is early. Lines without published times are estimated and marked `~`.
- **My places.** `files/places.json` (`Places.kt`): name, note, icon, colour; a point, a stop or a place of the map. Export and
  import use the same file format as the desktop app.
- **Fishing mode.** Depth of the sea (`depth.bin`, EMODnet) and of the lakes (`lakes.bin`, estimates), and a guide of fish, seas, lakes and
  spots (`fishing.json`). Tapping the water lists its fish with how likely each is found today at that depth, in percent and colour. A fish's
  page has a drawing with its marks numbered, and its year in twelve bars. The list of waters begins with the fish that are at their best now. The guide is general knowledge plus the amateur fishing
  communiqué's limits; it is not a legal reference.
- **Fishing guide** (`WikiPages.kt`). The fish and the articles on baits (how each goes on the hook, step by step with a drawing), lures, rigs
  and skills link to each other: highlighted words open a page, *back* and *forward* return to where a page was left, and the index can be searched.
- **Fishing advice** (`Advice.kt`, `Weather.kt`). Where to go, from when to when and for what, for each day of the week and on every water's
  page: from the season, feeding hours, wind, rain, pressure and waves. The weather comes from Open-Meteo (CC BY 4.0) with one button, and
  by itself once a day on Wi-Fi while fishing mode is on (can be switched off). It is asked for the waters' places, never the user's.
- **Dolmuş.** `dolmus_<city>.db`, opened next to the city's own database (`Store`): İstanbul from İBB Open Data, a few lines in
  İzmir and Antalya from OpenStreetMap. No open data was found for Ankara and Kocaeli. No timetables exist.
- **What the map shows.** Map layers › *What the map shows* hides bus lines, rail, ferries, stops, places, street names, district names or
  footpaths (`Style.hidden`, the same ids as the desktop's `details.py`). Search and routes still know them.
- **Search online** (`OnlineSearch.kt`). OpenStreetMap's Nominatim, only when the button is pressed, only over Wi-Fi, asked for the whole city's
  box. Coordinates can be typed too; *Search this area* appears when the map was moved away from the results.
- **Cameras.** İBB's scenic and traffic cameras (`Cameras.kt`, `CamPlayer.kt`), always muted; only with the layer on.

The bundled data, its sources and its build scripts are in [`shared/maps`](../../shared/maps/README.md).

## Heatmap

- **History.** One append-only CSV per local day, `files/heat/days/2026-12-24.csv` (time, UTC offset, lat, lon, accuracy,
  altitude, speed, source). Nothing is ever deleted by the app; ⋮ › Export / Import is the backup, since uninstalling erases it.
- **Tracker** (`HeatService`, a foreground service, only while the switch is on). One check every 5 min while moving: another
  app's fresh fix, else Wi-Fi/cell, else GPS for at most 40 s. After 3 checks on one spot it stops until the significant-motion
  sensor fires (every 20 min on phones without one).
- **Trail recordings.** `Trail` hands its stored points to `HeatRoute` (about one per 25 m) and keeps `files/heat/route` fresh;
  while that is fresh the tracker checks nothing.
- **View.** Streets are openstreetmap.org tiles, shown dark; they load only after "Load streets", over Wi-Fi, for the visible
  part, and stay in `files/heat/streets` (150 MB at most). `Fog` clears 300 m around slow fixes and 120 m around trail points.

## How the tabs work

- The launcher icon opens `HubActivity` (from `../PlainShared`), which forwards to the last used tab (Map first).
- Each tab is its own Activity in its own task; the dropdown header on top switches tabs.
- Resources carry a prefix per module (`map_`, `trail_`) so they don't collide in one APK.

## Build

```powershell
.\gradlew.bat testDebugUnitTest assembleRelease
```

The APK is `app\build\outputs\apk\release\app-release.apk`. Release through `A:\Projects\PlainAndroid\publish.py`.
The city map's own documentation (data sources, real-data tests) is in [citymap/README.md](citymap/README.md).
