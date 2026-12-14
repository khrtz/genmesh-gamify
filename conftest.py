import os

import pytest


def pytest_addoption(parser):
    parser.addoption("--blender", action="store", default=None,
                     help="path to Blender; enables the tests marked 'blender' (or set GENMESH_BLENDER)")


def pytest_collection_modifyitems(config, items):
    exe = config.getoption("--blender") or os.environ.get("GENMESH_BLENDER")
    if exe:
        os.environ["GENMESH_BLENDER"] = exe
        return
    skip = pytest.mark.skip(reason="needs Blender: pass --blender PATH or set GENMESH_BLENDER")
    for item in items:
        if "blender" in item.keywords:
            item.add_marker(skip)
