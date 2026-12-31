"""NNUE/shims/engine_clockfac.py -- time by several factors, strong weights

v72 exactly (cengine defaults) except CLOCK_FACTORS = True.

UNMEASURED.

WHAT IT DOES. The time of a move is a normal move's time multiplied by three
factors: how long the best move has been stable, how far the score fell over
the last three iterations, and the best move's share of the root nodes. The
hard limit is 4 times a normal move, inside the same clamps as before. The
mean time per move is the same as v72's.

WHY. In 1,920 rating games v72 gave a hard move 1.87 times the time of a
normal one (97th percentile over median, moves 15 to 30); the four opponents
gave 2.75 to 5.01 times. On recorded searches this rule stops on the final
move 2.4 +/- 1.9 points more often at equal time.

Time control is the subject, so the screen is timed. The bench is the base's.

    python3 match.py NNUE/shims/engine_clockfac.py cengine.py 5000 0 --tc 10+0.1 --workers $(($(nproc)/2)) --seed 72 --sprt --sprt-min-pairs 1500
"""

import cengine


class Engine(cengine.Engine):
    CLOCK_FACTORS = True      # the one variable (default: False)
