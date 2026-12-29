"""NNUE/shims/engine_aspcut.py -- a shallower root re-search after a fail-high.

v71 exactly (cengine defaults), with one variable changed.

When the root score comes in above the aspiration window, the next search runs
one ply shallower, up to three, until a fail-low or the full window. Stockfish,
Obsidian and Weiss do this. The bench uses fixed depths, so a changed node
count shows that the cut is reached.

    python3 match.py NNUE/shims/engine_aspcut.py cengine.py 5000 0 --nodes 1750000 --workers 0 --seed 71 --sprt --sprt-min-pairs 1500

A screen ACCEPT is confirmed timed on the fixed 50+0.5 budget.
"""

import cengine


class Engine(cengine.Engine):
    ASP_DEPTH_CUT = True      # the one variable (default: False)
