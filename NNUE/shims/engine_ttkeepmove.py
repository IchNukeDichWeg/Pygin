"""NNUE/shims/engine_ttkeepmove.py -- a fail-low store keeps the old TT move.

SINCE v72 THIS SHIM EQUALS cengine.py: TT_KEEP_MOVE is the shipped default.
Kept so the old commands still resolve; it measures nothing new now.

v71 exactly (cengine defaults of that time), with one variable changed.

A fail-low node proves no move better than another, so its "best" move is only
the one with the highest upper bound. The TT store used to put it over whatever
the position's entry held. Now the entry keeps its move, and gets none when it
had none. Stockfish does the same. A node without a TT move is also reduced by
IIR, so the arm tests both effects together.

    python3 match.py NNUE/shims/engine_ttkeepmove.py cengine.py 5000 0 --nodes 1750000 --workers 0 --seed 71 --sprt --sprt-min-pairs 1500

A screen ACCEPT is confirmed timed on the fixed 50+0.5 budget.
"""

import cengine


class Engine(cengine.Engine):
    TT_KEEP_MOVE = True       # the one variable (default: False)
