#!/bin/sh
# Builds the map core. Needs: sudo apt install gcc libc6-dev libcairo2-dev pkg-config
cd "$(dirname "$(realpath "$0")")" && exec ${CC:-gcc} -O2 -Wall -Wextra -shared -fPIC -fvisibility=hidden -o plainmaps/libplainmaps.so plainmaps/core.c plainmaps/transit.c $(pkg-config --cflags --libs cairo) -lm
