"""NNUE/shims/engine_nmpcut.py -- null move only at expected cut nodes.

v67 exactly (cengine defaults, v15 net), with NMP_CUT = True. One variable.

WHAT IT DOES. The search labels nodes the way Stockfish does: the first move
of a cut node leads to an all node and vice versa, a reduced scout expects a
cut, an unreduced scout or a re-search flips the parent's label, and the
null-move child is an all node. Null move then runs only at expected cut
nodes. v67's labels mark nearly every non-PV node a cut node, so the gate
alone would do nothing; the labels are part of the one idea.

WHY. Engine survey item 4.11 (docs/engine_survey.md): Stockfish and Stash
null-move only at cut nodes; Stash's change was +9.74 STC / +2.99 LTC.

At depth 10 over startpos, a QGD middlegame and Kiwipete the node total
moves 253,130 -> 263,636 (selftest 5i4). ProbCut children get the
Stockfish label too (!cutnode).

    python3 match.py NNUE/shims/engine_nmpcut.py cengine.py 5000 0 \\
        --workers 0 --nodes 1750000 --seed 67 --sprt --sprt-min-pairs 1500

NODES instrument (--nodes 1.75M, NPS-calibrated, all cores): a pure
search-decision change. A screen ACCEPT still needs the fixed-budget timed
confirm before it ships.
"""

import cengine


class Engine(cengine.Engine):
    NMP_CUT = True            # the one variable (v67: False)
