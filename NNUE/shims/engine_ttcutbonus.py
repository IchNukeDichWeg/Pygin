"""NNUE/shims/engine_ttcutbonus.py -- history bonus on a TT cutoff.

SINCE v71 THIS SHIM EQUALS cengine.py: TT_CUT_BONUS is the shipped default.
Kept so the old commands still resolve; it measures nothing new now.

v70 exactly (cengine defaults of that time), with TT_CUT_BONUS = True. One variable.

WHAT IT DOES. A TT cutoff that fails high on a quiet TT move gives that
move the usual depth^2 main-history bonus. The history otherwise learns
only from cutoffs the search finds by searching, so a move that keeps
cutting through the TT never gains rank as a quiet elsewhere.

WHY. Engine survey, small items: Stockfish does this.

Search decisions only, so the screen is fixed-node:

    python3 match.py NNUE/shims/engine_ttcutbonus.py cengine.py 5000 0 \\
        --nodes 1750000 --workers 0 --seed 70 \\
        --sprt --sprt-min-pairs 1500

A screen ACCEPT is confirmed timed on the fixed 50+0.5 budget.
"""

import cengine


class Engine(cengine.Engine):
    TT_CUT_BONUS = True       # the one variable (v70: False)
