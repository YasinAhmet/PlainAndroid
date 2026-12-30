# Plain FPS for Linux

Graphs the frame rate and frame times of games (Python, GTK 4, libadwaita, and a small C library loaded into the game).

```sh
./install.sh              # for this user only, no root; compiles the C part
./install.sh --uninstall
```

- **Steam** (also Proton): put `~/.local/bin/plainfps %command%` into the game's launch options (the app shows it with the full path), then start the game.
- **Anything else**: *Run…* in the app, or `plainfps COMMAND` in a terminal.

Shows the FPS now, the average, 1% and 0.1% low (from the average time of the slowest frames), the worst frame, and two graphs over the last 10 seconds to 10 minutes. Point at a graph for exact values, freeze it, or save the frames as CSV. It does not draw over the game.

Limits: only games started through it are seen; 64-bit games only; not Flatpak or Snap games. Don't use it with games that have anti-cheat: loading a library into them can be refused or flagged.

## Code

- `plainfps/hook.c`: Vulkan layer and OpenGL hook. Writes the time of each frame to `~/.cache/plainfps/<pid>-<api>.ring`.
- `plainfps/ring.py`: reads those files, works out the numbers.
- `plainfps/graph.py`, `plainfps/app.py`: the window.
- `tests/`: `python3 tests/test_ring.py`; `tests/spin.py` is a program that draws at a known speed.
