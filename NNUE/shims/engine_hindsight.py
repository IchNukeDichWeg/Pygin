"""NNUE/shims/engine_hindsight.py -- hindsight depth adjustment.

v67 exactly (cengine defaults, v15 net), with HINDSIGHT = True. One variable.

WHAT IT DOES. When the move into a node was searched with a reduced scout
(R plies), the node compares its static eval with its parent's (both side
to move relative). R >= 3 and a sum <= 0 (the move did not help the
opponent) gets one ply back; R >= 2 and a sum >= 200 cp (both evals favour
the side to move: quiet, likely to cut) takes one more ply off. Needs a
real static eval at both nodes (not in check, not a PV node, not the lazy
bound).

WHY. Engine survey item 4.12 (docs/engine_survey.md): Stormphrax +4.33 STC /
+11.92 LTC (margin 202 there), also in Stockfish, Berserk, PlentyChess,
Alexandria, Integral, Viridithas, Clover and Halogen.

At depth 10 over startpos, a QGD middlegame and Kiwipete the node total
moves 253,130 -> 259,975 (selftest 5i4).

    python3 match.py NNUE/shims/engine_hindsight.py cengine.py 5000 0 \\
        --workers 0 --nodes 1750000 --seed 67 --sprt --sprt-min-pairs 1500

NODES instrument (--nodes 1.75M, NPS-calibrated, all cores): a pure
search-decision change. A screen ACCEPT still needs the fixed-budget timed
confirm before it ships.
"""

import cengine


class Engine(cengine.Engine):
    HINDSIGHT = True          # the one variable (v67: False)
