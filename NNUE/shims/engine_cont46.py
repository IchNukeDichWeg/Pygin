"""NNUE/shims/engine_cont46.py -- continuation history plies 4 and 6.

v69 exactly (cengine defaults), with CONT_HIST_46 = True. One variable.

WHAT IT DOES. CONT_HIST (a v68 default) reads two continuation rows for a
quiet candidate: the opponent's last move and our own previous move. Armed,
two more rows join the ordering sum, our own moves 4 and 6 plies back, and
take the same bonus and malus at a quiet cutoff. LMR_CHIST still reads rows
1 and 2 only. Same table, no new memory.

WHY. Engine survey, matrix row 13: Stockfish reads plies 1, 2, 3, 4 and 6.

It changes move ORDER, not node cost, so the screen is fixed-node:

    python3 match.py NNUE/shims/engine_cont46.py cengine.py 5000 0 \\
        --nodes 1750000 --workers 0 --seed 69 \\
        --sprt --sprt-min-pairs 1500

A screen ACCEPT is confirmed timed on the fixed 50+0.5 budget.
"""

import cengine


class Engine(cengine.Engine):
    CONT_HIST_46 = True       # the one variable (v69: False)
