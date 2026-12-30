#!/bin/sh
# run.sh COMMAND...  runs a game with the frame counter in it. Steam launch options: plainfps %command%
here=$(dirname "$(realpath "$0")")
export PLAINFPS=1 PLAINFPS_DIR="${PLAINFPS_DIR:-${XDG_CACHE_HOME:-$HOME/.cache}/plainfps}"
mkdir -p "$PLAINFPS_DIR"
export LD_PRELOAD="${LD_PRELOAD:+$LD_PRELOAD:}$here/libplainfps.so"
# Not installed (run from the source folder): tell the Vulkan loader where the layer is.
[ -e "${XDG_DATA_HOME:-$HOME/.local/share}/vulkan/implicit_layer.d/VkLayer_plainfps.json" ] ||
  export VK_ADD_IMPLICIT_LAYER_PATH="$here${VK_ADD_IMPLICIT_LAYER_PATH:+:$VK_ADD_IMPLICIT_LAYER_PATH}"
exec "$@"
