#!/bin/sh
# Builds the frame counter. Needs: sudo apt install gcc libc6-dev libvulkan-dev
cd "$(dirname "$(realpath "$0")")" && exec ${CC:-gcc} -O2 -Wall -Wextra -shared -fPIC -fvisibility=hidden -pthread -o plainfps/libplainfps.so plainfps/hook.c -ldl
