"""opponents/anchor_ethereal1275.py -- Ethereal 12.75, CCRL Blitz 3425.

Built from source at tag v12.75 of github.com/AndyGrant/Ethereal (GPL), so
what plays is a compile of the version the rating names -- not a downloaded
binary. The last hand-crafted-eval Ethereal (13.00 brought NNUE); its small
pawn-king network is compiled in, so there is no net file. Plain C: on x86 the
stock `make` builds it, on arm64 the makefile's x86 flags have to be dropped
(`cc -O3 -std=gnu11 -DNDEBUG -flto -mcpu=native *.c pyrrhic/tbprobe.c
-lpthread -lm -o Ethereal` inside src/).

The upper anchor for the v68 placement: v68 is expected near 3300 from the
self-play ledger, so 3425 sits above it the way Weiss 1.4 (3255) sits below.
3425 +/- 11 over 2,603 games.
"""
import uci_engine

BINARY = "~/engines/bin/ethereal-v12.75"
RATING = 3425
RATING_LIST = ("CCRL Blitz, all engines, list computed 2026-12-12 "
               "(2'+1\" equivalent on an i7-4770K, ponder off, "
               "books to 12 moves, up to 6-piece EGTB)")


class Engine(uci_engine.Engine):
    BINARY = BINARY
    OPTIONS = {}
    THREADS = 1
    HASH_MB = 64
