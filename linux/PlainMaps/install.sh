#!/bin/bash
# Installs Plain Maps for this user only (no root): ./install.sh        remove it again: ./install.sh --uninstall
set -euo pipefail
cd "$(dirname "$(realpath "$0")")"
data=${XDG_DATA_HOME:-$HOME/.local/share}
lib=$HOME/.local/lib/plainmaps bin=$HOME/.local/bin/plainmaps
desktop=$data/applications/app.plain.Maps.desktop icon=$data/icons/hicolor/scalable/apps/app.plain.Maps.svg

if [[ ${1:-} == --uninstall ]]; then
  rm -rf "$lib"
  rm -f "$bin" "$desktop" "$icon"
  echo "Removed. Downloaded cities, offline areas and trails stay in $data/plainmaps."
  exit
fi

python3 -c 'import gi, PIL, cairo; gi.require_version("Adw", "1"); from gi.repository import Adw; assert (Adw.MAJOR_VERSION, Adw.MINOR_VERSION) >= (1, 8), "libadwaita 1.8 or newer is needed"' &&
  ./build.sh || { echo "Missing packages. On Ubuntu/Debian: sudo apt install python3-gi python3-pil python3-cairo gir1.2-adw-1 gcc libc6-dev libcairo2-dev pkg-config" >&2; exit 1; }

mkdir -p "$lib/plainmaps/plugins" "$lib/plainmaps/data" "$(dirname "$bin")" "$(dirname "$desktop")" "$(dirname "$icon")"
# --remove-destination: an open window keeps the old library instead of crashing on a changed one
cp --remove-destination plainmaps/*.py plainmaps/libplainmaps.so "$lib/plainmaps/"
cp --remove-destination plainmaps/plugins/*.py "$lib/plainmaps/plugins/"
# what both apps share: the sea's depths, the fishing guide, dolmuş lines, rail and ferry times. Without them only those features are missing
shared=../../shared/maps
cp --remove-destination "$shared"/depth.bin "$shared"/lakes.bin "$shared"/fishing.json "$shared"/dolmus_*.db "$shared"/times_*.json "$lib/plainmaps/data/" &&
  rm -rf "$lib/plainmaps/data/fish" && cp -r "$shared/fish" "$lib/plainmaps/data/" || echo "shared/maps is incomplete: no depths, fishing guide, dolmuş lines or rail and ferry times"
# Overture's places are read with pyarrow. Where the system has none, a copy of its own goes next to the app (about 190 MB).
if ! python3 -c 'import pyarrow.fs, pyarrow.parquet' 2>/dev/null && ! PYTHONPATH="$lib/vendor" python3 -c 'import pyarrow.fs, pyarrow.parquet' 2>/dev/null; then
  echo "Getting pyarrow…"
  t=$(mktemp -d)
  trap 'rm -rf "$t"' EXIT
  rm -rf "$lib/vendor"
  python3 -m venv "$t/v" && "$t/v/bin/pip" install -q --disable-pip-version-check --only-binary :all: --target "$lib/vendor" pyarrow ||
    { rm -rf "$lib/vendor"; echo "Without pyarrow, cities have only OpenStreetMap's places. To add it later: sudo apt install python3-pyarrow (or python3-venv, then run this again)"; }
fi
printf '#!/bin/sh\nPYTHONPATH="%s${PYTHONPATH:+:$PYTHONPATH}" exec python3 -P -m plainmaps "$@"\n' "$lib:$lib/vendor" > "$bin"
chmod +x "$bin"
sed "s|@BIN@|$bin|" app.plain.Maps.desktop > "$desktop"
cp app.plain.Maps.svg "$icon"
command -v update-desktop-database >/dev/null && update-desktop-database "$data/applications" || true
echo "Installed. Open \"Plain Maps\" from the app menu or run: plainmaps"
