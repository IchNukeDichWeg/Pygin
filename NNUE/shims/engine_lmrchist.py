"""NNUE/shims/engine_lmrchist.py -- history-driven LMR.

CONT_HIST on (the engine_conthist.py arm) plus LMR_CHIST = True. Screened
against engine_conthist.py, so the one variable is LMR_CHIST.

WHAT IT DOES. A quiet move's late-move reduction moves by its summed history
score (butterfly + both continuation-history rows, the move ordering sum
without PAWN_HIST), divided by 256 and clamped to +-2 ply. Good history reduces
less, bad history more. It overrides LMR_HIST (FI-04) for quiets.

WHY. Engine survey item 4.8: 20 of 22 engines drive LMR from summed history.
FI-04 read the butterfly table alone and moved R by at most one ply (NULL
twice).

    python3 match.py NNUE/shims/engine_lmrchist.py NNUE/shims/engine_conthist.py \\
        5000 0 --workers 0 --nodes 1750000 --seed 67 --sprt --sprt-min-pairs 1500

NODES instrument. Only worth keeping if CONT_HIST itself is confirmed.
"""

import cengine


class Engine(cengine.Engine):
    CONT_HIST = True          # the base arm (engine_conthist.py)
    LMR_CHIST = True          # the one variable
