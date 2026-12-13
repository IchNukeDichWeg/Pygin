"""NNUE/shims/engine_priorcm.py -- prior-countermove bonus on fail-low.

v67 exactly (cengine defaults, v15 net), with PRIOR_CM = True. One variable.

WHAT IT DOES. When a node fails low, the opponent's quiet move that led to
it was a good move: its butterfly-history entry gains depth^2. Not after a
null move or a capture, not in a singular exclusion search.

WHY. Engine survey 4.17, Stockfish's prior-countermove bonus. The best prior
of the small history items; the rest of that vein is NULL here.

    python3 match.py NNUE/shims/engine_priorcm.py cengine.py 5000 0 \\
        --workers 0 --nodes 1750000 --seed 67 --sprt --sprt-min-pairs 1500

A screen ACCEPT still needs the fixed-budget timed confirm.
"""

import cengine


class Engine(cengine.Engine):
    PRIOR_CM = True           # the one variable (v67: False)
