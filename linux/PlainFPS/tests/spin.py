"""A test program: spin.py opengl|vulkan FPS SECONDS   draws at a known speed, with an 80 ms hitch every 5 seconds."""
import ctypes as C
import sys
import time

driver, fps, secs = sys.argv[1], float(sys.argv[2]), float(sys.argv[3])
S = C.CDLL("libSDL3.so.0")
S.SDL_GetError.restype = C.c_char_p
S.SDL_CreateWindow.restype = S.SDL_CreateRenderer.restype = C.c_void_p
S.SDL_CreateRenderer.argtypes = [C.c_void_p, C.c_char_p]
for f in ("SDL_RenderClear", "SDL_RenderPresent"):
    getattr(S, f).argtypes = [C.c_void_p]
S.SDL_SetRenderDrawColor.argtypes = [C.c_void_p] + [C.c_uint8] * 4
if not S.SDL_Init(0x20):
    sys.exit(S.SDL_GetError())
win = S.SDL_CreateWindow(b"spin", 320, 240, C.c_uint64(0))
r = S.SDL_CreateRenderer(win, driver.encode())
if not r:
    sys.exit(S.SDL_GetError())
start = due = time.monotonic()
hitch, n = start + 5, 0
while due < start + secs:
    S.SDL_PumpEvents()
    S.SDL_SetRenderDrawColor(r, n % 256, 90, 60, 255)
    S.SDL_RenderClear(r)
    S.SDL_RenderPresent(r)
    n += 1
    due += 1 / fps
    if due > hitch:
        hitch += 5
        due += 0.08
    time.sleep(max(0, due - time.monotonic()))
print(driver, n, "frames")
