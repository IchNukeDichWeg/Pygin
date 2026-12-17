"""opponents/anchor_ethereal1275.py -- Ethereal 12.75, CCRL Blitz 3425.

Built from source at tag v12.75 of github.com/AndyGrant/Ethereal (GPL), so
what plays is a compile of the version the rating names -- not a downloaded
binary. The last hand-crafted-eval Ethereal (13.00 brought NNUE); its small
pawn-king network is compiled in, so there is no net file. Plain C, built
by hand inside src/ on both machines:

  arm64: cc -O3 -std=gnu11 -DNDEBUG -flto -mcpu=native *.c pyrrhic/tbprobe.c
         -lpthread -lm -o Ethereal
  x86:   gcc -std=gnu11 -DNDEBUG -O3 -flto -DUSE_POPCNT -mpopcnt -mbmi2
         -DUSE_PEXT -msse4.2 *.c pyrrhic/tbprobe.c -lpthread -lm -o Ethereal

On x86 with gcc 15 (17.12.2026, EPYC 7443) every AVX2 build, the stock
`make` included, dies with a general protection fault on its first search;
the build above has no AVX2 and plays. Check it: `--check` must show
d2d4, depth 16, 491,698 nodes, the same as the arm64 build. Without AVX2 it
is likely a little slower than the build CCRL rated, which would put our
placement slightly high; that cost is not measured.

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
