import os

# before GTK is loaded: its default renderer (Vulkan) takes far longer to start and more memory for the same map
os.environ.setdefault("GSK_RENDERER", "gl")

from .app import main  # noqa: E402

main()
