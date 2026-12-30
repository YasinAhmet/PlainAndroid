#!/bin/bash
# Installs Plain FPS for this user only (no root): ./install.sh        remove it again: ./install.sh --uninstall
set -euo pipefail
cd "$(dirname "$(realpath "$0")")"
data=${XDG_DATA_HOME:-$HOME/.local/share}
lib=$HOME/.local/lib/plainfps bin=$HOME/.local/bin/plainfps
desktop=$data/applications/app.plain.Fps.desktop icon=$data/icons/hicolor/scalable/apps/app.plain.Fps.svg
layer=$data/vulkan/implicit_layer.d/VkLayer_plainfps.json

if [[ ${1:-} == --uninstall ]]; then
  rm -rf "$lib"
  rm -f "$bin" "$desktop" "$icon" "$layer"
  echo "Removed. Take \"plainfps %command%\" out of your Steam launch options too, or those games won't start."
  exit
fi

python3 -c 'import gi; gi.require_version("Adw", "1"); from gi.repository import Adw, Gtk; assert not Gtk.check_version(4, 14, 0), "GTK 4.14 or newer is needed"' &&
  ./build.sh || { echo "Missing packages. On Ubuntu/Debian: sudo apt install python3-gi gir1.2-adw-1 gcc libc6-dev libvulkan-dev" >&2; exit 1; }

mkdir -p "$lib/plainfps" "$(dirname "$bin")" "$(dirname "$desktop")" "$(dirname "$icon")" "$(dirname "$layer")"
# --remove-destination: a running game keeps the old library instead of crashing on a changed one
cp --remove-destination plainfps/*.py plainfps/run.sh plainfps/libplainfps.so "$lib/plainfps/"
cat > "$bin" <<EOF
#!/bin/sh
# plainfps            opens the app
# plainfps COMMAND... runs a game with the frame counter in it
[ \$# -gt 0 ] && exec "$lib/plainfps/run.sh" "\$@"
PLAINFPS_BIN="$bin" PYTHONPATH="$lib\${PYTHONPATH:+:\$PYTHONPATH}" exec python3 -P -m plainfps
EOF
chmod +x "$bin"
sed "s|@BIN@|$bin|" app.plain.Fps.desktop > "$desktop"
sed "s|\./libplainfps.so|$lib/plainfps/libplainfps.so|" plainfps/VkLayer_plainfps.json > "$layer"
cp app.plain.Fps.svg "$icon"
command -v update-desktop-database >/dev/null && update-desktop-database "$data/applications" || true
echo "Installed. Open \"Plain FPS\" from the app menu. Steam launch options: $bin %command%"
