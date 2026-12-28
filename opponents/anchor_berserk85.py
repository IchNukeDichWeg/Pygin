"""opponents/anchor_berserk85.py -- Berserk 8.5, CCRL Blitz 3576.

Built from source at tag 8.5 of github.com/jhonnold/berserk (GPL), so what plays is a
compile of the version the rating names, not a downloaded binary.

  x86: make   (in src/)

The binary says "Berserk 9-dev": the 8.5 tag carries that version string.
Neural-network eval, network compiled in.
3576 +/- 12 over 1,959 games.
"""
import uci_engine

BINARY = "~/engines/bin/berserk-v8.5"
RATING = 3576
RATING_LIST = ("CCRL Blitz, all engines, list read 27.12.2026 "
               "(2'+1\" equivalent on an i7-4770K, ponder off, "
               "books to 12 moves, up to 6-piece EGTB)")


class Engine(uci_engine.Engine):
    BINARY = BINARY
    OPTIONS = {}
    THREADS = 1
    HASH_MB = 64
