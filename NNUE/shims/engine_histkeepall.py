"""NNUE/shims/engine_histkeepall.py -- keep every history table across moves.

CONT_HIST on (the engine_conthist.py arm) plus HIST_KEEP_ALL = True. Screened
against engine_conthist.py, so the one variable is HIST_KEEP_ALL.

WHAT IT DOES. Main, continuation, capture and pawn history and the
countermove table survive from one game move to the next, unhalved. Killers
are still wiped (ply-indexed). Default v67 wipes all of them every move.

WHY. Engine survey item 4.7: all 22 engines keep their histories. Simbelmyne
+6.85 for dropping its aging, +2.96 for keeping countermoves. FI-12 (halve
the main table only) read null at +1.74 +/-15; the continuation table did
not exist then.

At depth 10 over startpos, a QGD middlegame and Kiwipete searched in one
process (so the 2nd and 3rd start warm), HIST_KEEP_ALL alone moves the node
total 253,130 -> 335,806 (selftest 5i4). Fixed-depth nodes are not Elo.

    python3 match.py NNUE/shims/engine_histkeepall.py NNUE/shims/engine_conthist.py \\
        5000 0 --workers 0 --nodes 1750000 --seed 67 --sprt --sprt-min-pairs 1500

NODES instrument: an ordering change. A screen ACCEPT still needs the
fixed-budget timed confirm before it ships.
"""

import cengine


class Engine(cengine.Engine):
    CONT_HIST = True          # the base arm (engine_conthist.py)
    HIST_KEEP_ALL = True      # the one variable (v67: False)
