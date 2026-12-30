#!/bin/bash
# Installs Plain Media for this user only (no root): ./install.sh        remove it again: ./install.sh --uninstall
set -euo pipefail
cd "$(dirname "$(realpath "$0")")"
data=${XDG_DATA_HOME:-$HOME/.local/share}
lib=$HOME/.local/lib/plainmedia bin=$HOME/.local/bin/plainmedia
desktop=$data/applications/app.plain.Media.desktop icon=$data/icons/hicolor/scalable/apps/app.plain.Media.svg

if [[ ${1:-} == --uninstall ]]; then
  rm -rf "$lib"
  rm -f "$bin" "$desktop" "$icon"
  echo "Removed. Playlists and history stay in $data/plainmedia, downloads in your Music folder."
  exit
fi

python3 - <<'PY' || { echo "Missing packages. On Ubuntu/Debian: sudo apt install pulseaudio-utils python3-gi python3-pil gir1.2-adw-1 gir1.2-webkit-6.0 gir1.2-gst-plugins-base-1.0 gstreamer1.0-plugins-good gstreamer1.0-plugins-bad gstreamer1.0-libav" >&2; exit 1; }
import gi
for n, v in (("Gtk", "4.0"), ("Adw", "1"), ("Gst", "1.0"), ("WebKit", "6.0")):
    gi.require_version(n, v)
from gi.repository import Adw, Gst
import PIL
Gst.init(None)
missing = [e for e in ("playbin3", "pulsesink", "scaletempo", "qtdemux", "aacparse", "mp4mux", "souphttpsrc", "dashdemux2", "matroskademux", "oggmux", "opusparse", "h264parse", "capssetter", "videoconvert", "appsink") if not Gst.ElementFactory.find(e)]
if not any(Gst.ElementFactory.find(e) for e in ("avdec_aac", "faad", "fdkaacdec")):
    missing.append("AAC decoder")
if not Gst.ElementFactory.list_filter(Gst.ElementFactory.list_get_elements(Gst.ELEMENT_FACTORY_TYPE_DECODER, Gst.Rank.MARGINAL), Gst.Caps.from_string("video/x-h264"), Gst.PadDirection.SINK, False):
    missing.append("H.264 decoder")
if (Adw.MAJOR_VERSION, Adw.MINOR_VERSION) < (1, 7):
    missing.append("libadwaita 1.7")
if missing:
    raise SystemExit("missing: " + ", ".join(missing))
PY

rm -rf "$lib"
mkdir -p "$lib" "$(dirname "$bin")" "$(dirname "$desktop")" "$(dirname "$icon")"
cp -r plainmedia "$lib/"
find "$lib" -name __pycache__ -prune -exec rm -rf {} +
printf '#!/bin/sh\nPYTHONPATH="%s${PYTHONPATH:+:$PYTHONPATH}" exec python3 -P -m plainmedia "$@"\n' "$lib" > "$bin"
chmod +x "$bin"
sed "s|@BIN@|$bin|" app.plain.Media.desktop > "$desktop"
cp app.plain.Media.svg "$icon"
command -v update-desktop-database >/dev/null && update-desktop-database "$data/applications" || true
echo "Installed. Open \"Plain Media\" from the app menu or run: plainmedia"
