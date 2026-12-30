import os
import sys

# Two simple graphs don't need the GPU, and the tracker shouldn't take any of it from the game.
if os.environ.setdefault("GSK_RENDERER", "cairo") == "cairo":
    os.environ.setdefault("GDK_DISABLE", "gl,vulkan")

from plainfps.app import main  # noqa: E402

sys.exit(main(sys.argv))
