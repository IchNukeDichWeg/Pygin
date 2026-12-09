"""NNUE/shims/engine_pawnhist.py -- pawn history on the v67 core.

v67 exactly (cengine defaults, v15 net), with PAWN_HIST = True. One variable:
CONT_HIST stays off, so this screen does not depend on that one's verdict.

WHAT IT DOES. Quiet moves get one more ordering score: how well this piece-to
move has done under the CURRENT pawn structure, read from a 512-bucket table
keyed by the pawn hash. Quiet beta cutoffs update it with the butterfly rule.
Ordering only; LMR and pruning do not read it. Other engines report it as a
small STC gain (+3.5 to +4.4); it has never been tried here.

At fixed depth the tree changes: startpos d10/d12/d14 54,954 / 310,489 /
1,271,413 -> 97,473 / 296,912 / 1,251,142 nodes; a QGD middlegame d12
257,471 -> 221,576; a rook ending d14 1,057,280 -> 440,775. Fixed-depth
nodes are not Elo, so games decide.

    python3 match.py NNUE/shims/engine_pawnhist.py cengine.py 5000 0 \\
        --workers $(($(sysctl -n hw.ncpu)/2)) --tc 10+0.1 --seed 67 \\
        --sprt --sprt-min-pairs 1500

TIMED instrument, 10+0.1 on the Mac at cores/2 vs cengine, seed 67: the same
instrument as the CONT_HIST screen. The pawn key is recomputed at every
negamax node and the table is 768 KiB per thread, so NPS drops; a --nodes run
would hide that. A screen ACCEPT still needs the fixed-budget confirm.

RESULT 09.12.2026: NULL. -1.81 +/-4.3 Elo (normalized -2.85) over the full
10,000 games, SPRT LLR -1.61, no decision. Ran to budget, so the number is
unbiased. State: NNUE/campaigns/sprt_pawnhist_tc10+0.1.json.
"""

import cengine


class Engine(cengine.Engine):
    PAWN_HIST = True          # the one variable (v67: False)
