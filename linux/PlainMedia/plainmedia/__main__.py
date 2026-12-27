import ctypes
import os
import sys

# Plain lists and covers don't need the GPU: GTK's software renderer uses about half the memory (71 instead of 139 MB
# for an empty list window on an NVIDIA card). GSK_RENDERER=gl in the environment brings the GPU back.
if os.environ.setdefault("GSK_RENDERER", "cairo") == "cairo":
    os.environ.setdefault("GDK_DISABLE", "gl,vulkan")  # not even loading the drivers saves about 20 MB

# Each thread gets its own malloc arena by default, and freed memory stays in them; two are plenty here.
try:
    ctypes.CDLL("libc.so.6").mallopt(-8, 2)  # M_ARENA_MAX
except (OSError, AttributeError):
    pass

from plainmedia.app import main  # noqa: E402

main(sys.argv)
