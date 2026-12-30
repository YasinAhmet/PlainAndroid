# Plain FPS for Linux

Graphs the frame rate and frame times of games (Python, GTK 4, libadwaita). Finds running games by itself: nothing to set up per game, no root, nothing loaded into the game.

```sh
./install.sh              # for this user only, no root; compiles the C part
./install.sh --uninstall
```

Open it before or after the game. It follows Steam and Windows (Proton, Wine) games first, then the program that shows the most frames. Browsers and other desktop programs are only in the list, to be chosen by hand.

Shows the FPS now, the average, 1% and 0.1% low (from the average time of the slowest frames), the worst frame, the load of the graphics card, processor and memory, and two graphs over the last 10 seconds to 10 minutes. Point at a graph for exact values, freeze it, or save the frames as CSV. *Past games* keeps the numbers of each game that ran for half a minute or more while the window was open (`~/.local/share/plainfps/history.jsonl`). It does not draw over the game.

Limits of finding games by itself:

- Only X11 games, which under Wayland means Xwayland: Proton and most Linux games. Native Wayland games and games inside gamescope are not seen.
- Every frame is counted, but its time is known to 1 ms. At 60 FPS that hardly shows; at 300 FPS the 1% low can be a few percent off.

For those, start the game with the counter in it: *Run…* on the start page, `plainfps COMMAND` in a terminal, or `~/.local/bin/plainfps %command%` in the game's launch options in Steam. 64-bit games only; not Flatpak or Snap games. Don't use that with games that have anti-cheat: loading a library into them can be refused or flagged.

## Code

- `plainfps/x11.py`: finds running games: reads the frames from the X server with its RECORD extension.
- `plainfps/proc.py`: the name of a program, and whether it is a game.
- `plainfps/system.py`: load of the graphics card (NVIDIA, AMD), processor, memory.
- `plainfps/history.py`: the past games.
- `plainfps/hook.c`: for games started with the counter. Vulkan layer and OpenGL hook. Writes the time of each frame to `~/.cache/plainfps/<pid>-<api>.ring`.
- `plainfps/ring.py`: reads those files, works out the numbers.
- `plainfps/graph.py`, `plainfps/app.py`: the window.
- `tests/`: `python3 tests/test_ring.py`; `tests/spin.py` is a program that draws at a known speed.
