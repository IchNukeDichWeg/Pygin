"""opponents/anchor_koivisto70.py -- Koivisto 7.0, CCRL Blitz 3530.

Built from source at tag v7.0 of github.com/Luecx/Koivisto (GPL), so what plays is a
compile of the version the rating names, not a downloaded binary.

  x86: make native   (in src_files/, network from its submodule)

Neural-network eval, network compiled in.
3530 +/- 11 over 2,418 games.
"""
import uci_engine

BINARY = "~/engines/bin/koivisto-v7.0"
RATING = 3530
RATING_LIST = ("CCRL Blitz, all engines, list read 27.12.2026 "
               "(2'+1\" equivalent on an i7-4770K, ponder off, "
               "books to 12 moves, up to 6-piece EGTB)")


class Engine(uci_engine.Engine):
    BINARY = BINARY
    OPTIONS = {}
    THREADS = 1
    HASH_MB = 64
