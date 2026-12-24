"""NNUE/shims/engine_lazycantwin.py -- LAZY_CANTWIN screen arm.

cengine defaults, with LAZY_CANTWIN = True. One variable.

WHAT. The lazy eval exits of negamax (LAZY_NNUE) and of the qsearch stand-pat
(QS_LAZY_NNUE) are not taken where the CANTWIN clamp would turn the cheap
material value into 0. The net runs there, with its own clamp.

WHY. Audit findings L1b2-01 and L2b2-02 (24.12.2026). The cheap eval has no
CANTWIN clamp, the net it stands in for ends in it. The lazy margin of 200 cp
covers the net's distance from material, not a clamp from +680 to 0, so a
dead-drawn K+N+N v K read as won in every window 200 cp away. Reproduced on
3r3k/8/8/3P4/8/1KN1N3/8/8 b: Rxd5 Nxd5 is a dead draw, but at depth 4 to 12
the search scored the position +103 to +125 for White and never played Rxd5.
With both lazy toggles off, and with this toggle on, it plays Rxd5 with 0.

The case needs the side that is ahead to have no pawn, rook or queen and at
most a lone minor or two knights, so the effect on strength from book openings is expected to be small:
the run is a check for a loss, not a hunt for a gain.

Eval decisions at fixed work, so the run is fixed-node, on a fixed budget of
10,000 games without --sprt (the default bounds test for a gain):

    python3 match.py NNUE/shims/engine_lazycantwin.py cengine.py 5000 0 \\
        --nodes 1750000 --workers 0 --seed 70
"""

import cengine


class Engine(cengine.Engine):
    LAZY_CANTWIN = True      # the one variable (default: False)
