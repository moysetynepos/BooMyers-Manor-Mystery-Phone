#!/usr/bin/env python3
"""Compatibility entry point for the mystery phone game engine."""

import sys

from mystery_phone.engine import *


if __name__ == "__main__":
    handle_dial(sys.argv[1] if len(sys.argv) > 1 else "0000")
