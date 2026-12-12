"""Liftoff: build, sign, notarize, and publish Mac app updates, one product at a time.

The Alfred window (alfred/) runs engine/run.py; every command prints one Alfred UI action.
The modules here know nothing about Alfred except render.py.
"""

NAME = "Liftoff"
VERSION = "1.1.0"
BUNDLE_ID = "io.github.mcwiseman97.liftoff"
# Where Liftoff looks for its own updates (GitHub Releases with a .alfredworkflow asset).
REPO = "mcwiseman97/liftoff"
