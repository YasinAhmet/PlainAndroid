# Plain Manager (Setup + Battery + Uninstaller + Computer)

Formerly Plain Setup. Since 2.0 one app with tabs. It keeps Plain Setup's package (`app.plain.setup`), so
installed copies update in place, and it still answers every Plain app's "Check for updates"
(`app.plain.setup.UPDATE`). Its release asset keeps the name `PlainSetup.apk`, so old links keep working.

| Module | What | Was |
|---|---|---|
| `app` | Application (tab list), launcher icon | — |
| `setup` | Setup tab: install/update/roll back Plain apps (`assets/` holds the bundled APKs and apps.json, written by publish.py) | Plain Setup |
| `battery` | Battery tab (Android 10+, hidden on older phones) | Plain Battery (`app.plain.battery`) |
| `uninstaller` | Uninstaller tab (Shizuku 13.1.5, the one library) | Plain Uninstaller (`app.plain.uninstaller`) |
| `link` | Computer tab (Android 11+, hidden on older phones), since 2.30 | — |
| `:shared` | `../PlainShared` | — |

Notes:
- Battery tracking is off until the Battery tab is opened once (so updating Setup to Manager starts nothing in the
  background). Its adb grants are per package: run them again for `app.plain.setup` (the tab shows the commands).
- apps.json entries with `merged_into` are former apps: listed only while installed, with their one hand-over
  update and a Remove button. The app they moved into is pre-ticked and says which old app it replaces.

## Computer tab

Lets the user's own computer reach the phone through Android's wireless debugging, which Android switches off after a
restart. While *Keep it on at home* is on, `LinkJob` (every 15 minutes on Wi-Fi) and `BootReceiver` switch it back on, but only
behind the home router the computer was last seen at and while that computer answers a ping (`Link.decide`, tested). The computer
introduces itself with a broadcast only adb may send (`PcReceiver`, needs DUMP) and grants `WRITE_SECURE_SETTINGS` once over adb.
Nothing listens on the phone and no data is sent; *Turn off* and *Forget* end it.

## Theme of all Plain apps

⋮ → *Theme* (Setup, Uninstaller) or Battery → Settings: black (the default) or seven dark themes. Manager keeps the choice and
sends it to each installed Plain app (`ThemePicker.push`, a broadcast that `ThemeReceiver` in that app answers). Apps
installed later get it the next time the Setup tab opens. Battery → Now shows roughly what each theme costs on an OLED
screen (`ThemeCost`: the background's light × brightness; an estimate, not a measurement).

## How the tabs work

- The launcher icon opens `HubActivity` (from `../PlainShared`), which forwards to the last used tab.
- Each tab is the former app's Activity, in its own task (`taskAffinity`), so it keeps its own state, background
  work and "Open with" intents. The dropdown header on top (`Hub.wrap`) switches tabs.
- A tab whose former app is still installed shows the import screen first (`Hub.gate` / `ImportActivity`):
  Copy / Start fresh / Not now. The former app's last release carries `MigrateProvider` (see `../PlainShared/bridge`).
- Each tab module's resources carry a prefix (`cam_`, `map_`, …) so they don't collide in one APK.

## Build

```powershell
.\gradlew.bat testDebugUnitTest assembleRelease
```

The APK is `app\build\outputs\apk\release\app-release.apk`, signed with the shared Plain key
(`A:\Projects\PlainSigning`). Release through `A:\Projects\PlainAndroid\publish.py`.

