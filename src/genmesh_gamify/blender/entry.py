"""Script that Blender runs: ``blender -b --python entry.py -- <command> [args]``.

Adds the folder that holds the ``genmesh_gamify`` package to the end of ``sys.path`` (so
Blender's own numpy keeps priority) and dispatches to :mod:`genmesh_gamify.blender.commands`.
"""

import os
import sys

_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if _ROOT not in sys.path:
    sys.path.append(_ROOT)

from genmesh_gamify.blender.commands import main  # noqa: E402

main(sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else [])
