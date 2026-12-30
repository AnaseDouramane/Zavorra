"""Loaded at start-up by every Python process of a Zavorra run, through PYTHONPATH."""

import os
import sys

_here = os.path.dirname(os.path.abspath(__file__))


def _run_the_one_this_hides():
    from importlib.machinery import PathFinder

    paths = [p for p in sys.path if os.path.abspath(p or ".") != _here]
    spec = PathFinder.find_spec("sitecustomize", paths)
    if spec is not None and spec.loader is not None:
        spec.loader.exec_module(sys.modules["sitecustomize"])


if os.environ.get("ZAVORRA_SPEC"):
    import zavorra_overlay

    zavorra_overlay.install()
_run_the_one_this_hides()
