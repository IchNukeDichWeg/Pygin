"""opponents/anchor_weiss20.py -- Weiss 2.0, CCRL Blitz 3319.

Built from source at tag v2.0 of github.com/TerjeKir/weiss (GPL), so what plays
is a compile of the version the rating names -- not a downloaded binary.
Hand-crafted eval, no network file, plain C: it builds unchanged on arm64 and
x86, which is what makes it a portable anchor.
"""
import uci_engine

BINARY = "~/engines/bin/weiss-v2.0"
RATING = 3319
RATING_LIST = ("CCRL Blitz, all engines, list computed 2026-12-12 "
               "(2'+1\" equivalent on an i7-4770K, ponder off, "
               "books to 12 moves, up to 6-piece EGTB)")


class Engine(uci_engine.Engine):
    BINARY = BINARY
    OPTIONS = {}
    THREADS = 1
    HASH_MB = 64
