"""opponents/anchor_berserk11.py -- Berserk 11, CCRL Blitz 3679.

Built from source at tag 11 of github.com/jhonnold/berserk (GPL), so what plays is a
compile of the version the rating names, not a downloaded binary.

  x86: make   (in src/, without -Werror; network from its submodule)

Neural-network eval, network compiled in.
3679 +/- 10 over 3,111 games.
"""
import uci_engine

BINARY = "~/engines/bin/berserk-v11"
RATING = 3679
RATING_LIST = ("CCRL Blitz, all engines, list read 30.12.2026 "
               "(2'+1\" equivalent on an i7-4770K, ponder off, "
               "books to 12 moves, up to 6-piece EGTB)")


class Engine(uci_engine.Engine):
    BINARY = BINARY
    OPTIONS = {}
    THREADS = 1
    HASH_MB = 64
