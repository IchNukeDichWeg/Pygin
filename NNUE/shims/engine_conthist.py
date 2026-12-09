"""NNUE/shims/engine_conthist.py -- continuation history on the v67 core.

v67 exactly (cengine defaults, v15 net), with CONT_HIST = True. One variable.

WHAT IT DOES. Quiet moves are ordered by butterfly history plus two
continuation scores: one keyed by the opponent's last move (1-ply) and one by
our own move before it (2-ply), both read from a single table indexed by the
coloured piece-to of the earlier move and of the candidate. Quiet beta cutoffs
update it with the butterfly rule. Ordering only; LMR and pruning do not read
it.

WHY AGAIN. Q-01 (colourless 1+2-ply tables) measured -0.87 +/-6.8 over 10k
games at 50+0.20 against Old Engine/36 and was deleted on 27.07.2026. That
was the HCE engine, ~130 Elo of ledger and a different eval family ago, and
most current engines run continuation history.

At fixed depth the tree changes: startpos d10/d12/d14 54,954 / 310,489 /
1,271,413 -> 70,447 / 286,735 / 959,458 nodes; a QGD middlegame d12
257,471 -> 190,104; a rook ending d14 1,057,280 -> 596,578. Fewer nodes at
fixed depth is not Elo (the FI-12 lesson), so games decide.

    python3 match.py NNUE/shims/engine_conthist.py cengine.py 5000 0 \\
        --workers $(($(sysctl -n hw.ncpu)/2)) --tc 10+0.1 --seed 67 \\
        --sprt --sprt-min-pairs 1500

TIMED instrument, 10+0.1 on the Mac at cores/2 vs cengine, seed 67: the
screen pattern of the recent net screens. The 1.18 MB per-thread table and
the extra reads cost NPS (bench: ~-3%, noisy), and a --nodes run would see
only the tree-quality half. A screen ACCEPT still needs the fixed-budget
confirm before it ships.

RESULT 09.12.2026: SPRT ACCEPT H1 at 3,721 pairs (7,444 games, LLR +2.956),
stopped early. Verdict only: the early stop biases the magnitude upward, so
the fixed-budget confirm owes the number. State:
NNUE/campaigns/sprt_conthist_tc10+0.1.json.
"""

import cengine


class Engine(cengine.Engine):
    CONT_HIST = True          # the one variable (v67: False)
