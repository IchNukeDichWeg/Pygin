"""NNUE/shims/engine_clockfloor18.py -- more clock kept for moves 40 to 70.

v71 exactly (cengine defaults), with one variable changed.

REJECTED on 30.12.2026: -11.24 +/- 6.0 over 4,266 games at 10+0.1, LLR -2.957.

CLOCK_V2 spends at least 1/13.1 of the clock per move from about move 15 on.
This arm spends 1/18, so the early moves get less and the later ones more.

WHY. In 1,440 games against three engines of 3425 to 3576, moves 50 to 70 were
the one window in which v71 lost ground under all three ways of scoring it. It
had 14 to 16 s left after move 60 at 120+1, two of the opponents 26 to 28 s. A
link between the two is not shown. The v71 tune chose 13.1, so the odds are
against this arm.

Time control is the subject, so the screen is timed. The bench is the base's.

    python3 match.py NNUE/shims/engine_clockfloor18.py cengine.py 5000 0 --tc 10+0.1 --workers $(($(nproc)/2)) --seed 71 --sprt --sprt-min-pairs 1500

A screen ACCEPT is confirmed timed on the fixed 50+0.5 budget.
"""

import cengine


class Engine(cengine.Engine):
    CLOCK_FLOOR = 18.0        # the one variable (default: 13.149)
