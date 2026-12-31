"""NNUE/shims/engine_clockfacmild.py -- time by several factors, mild weights

v72 exactly (cengine defaults) except CLOCK_FACTORS = True with weaker
weights.

UNMEASURED.

WHAT IT DOES. The time of a move is a normal move's time multiplied by three
factors: how long the best move has been stable, how far the score fell over
the last three iterations, and the best move's share of the root nodes. The
hard limit is 3 times a normal move, inside the same clamps as before. The
mean time per move is the same as v72's.

WHY. In 1,920 rating games v72 gave a hard move 1.87 times the time of a
normal one (97th percentile over median, moves 15 to 30); the four opponents
gave 2.75 to 5.01 times. On recorded searches these weights gain 0.7 +/- 1.3
points at equal time, the strong ones 2.4 +/- 1.9.

Time control is the subject, so the screen is timed. The bench is the base's.

    python3 match.py NNUE/shims/engine_clockfacmild.py cengine.py 5000 5000 --tc 10+0.1 --workers $(($(nproc)/2)) --seed 72 --sprt --sprt-min-pairs 1500
"""

import cengine


class Engine(cengine.Engine):
    CLOCK_FACTORS = True      # the one variable (default: False)
    CLOCK_F_CAP = 3.0
    CLOCK_F_SCALE = 0.857     # same mean time as v72
    CLOCK_F_STAB0 = 1.7
    CLOCK_F_STAB_STEP = 0.1
    CLOCK_F_STAB_MIN = 0.7
    CLOCK_F_DROP_K = 0.7
    CLOCK_F_DROP_MAX = 1.6
    CLOCK_F_NODE_W = 0.7
