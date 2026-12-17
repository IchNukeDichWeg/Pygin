"""NNUE/shims/engine_corrfull.py -- correction history, full version.

v67 exactly (cengine defaults, v15 net), with CORR_FULL = True. One variable.

WHAT IT DOES. Three correction tables per side to move: pawn structure,
White's non-pawn pieces, Black's non-pawn pieces. Each learns the gap
between what the search proved and the static eval; the correction
(2*pawn + npw + npb)/4, capped at 100 cp, goes onto the pruning eval in the
main search (and onto the qsearch stand-pat only with QS_NNUE on, since the
tables learn the net's gap; the default stand-pat was HCE until v69). Learned at every depth with
Stockfish's rules; wiped once per game.

WHY. Engine survey item 4.5: 18 of 22 engines; Sirius's ablation puts its
full correction set at ~104 Elo. FI-109 (CORR_HIST) was pawn-only and
corrected the pruning eval alone.

COST. -5.1% NPS on the Mac at depth 12 (three table keys per node). The
nodes instrument calibrates each arm's NPS, so the screen charges it.

    python3 match.py NNUE/shims/engine_corrfull.py cengine.py 5000 0 \\
        --workers 0 --nodes 1750000 --seed 67 --sprt --sprt-min-pairs 1500

A screen ACCEPT still needs the fixed-budget timed confirm.
"""

import cengine


class Engine(cengine.Engine):
    CORR_FULL = True          # the one variable (v67: False)
