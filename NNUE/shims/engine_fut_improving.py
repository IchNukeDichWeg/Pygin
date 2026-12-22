"""NNUE/shims/engine_fut_improving.py -- the documented sign of the improving term in futility.

v70 exactly (cengine defaults), with FUT_IMPROVING = 1. One variable.

WHAT IT DOES. Frontier futility (depth 1, quiet moves) cuts when eval + margin is
below alpha. At a node whose static eval does not improve on the one two plies
ago the margin becomes 110 instead of 190, so more quiets are cut there.

WHY. Audit of v70, entry B-01. The P-04 rule was written to cut more at a
declining node, but the term was added with the wrong sign and does the
opposite. The wrong sign shipped inside the confirmed v68 bundle, so the fix
is a search trade: -3.6% nodes at depth 12 over 60 positions, Elo unknown.

RESULT. NULL 22.12.2026: +0.49 +/- 4.0 over 9,958 games in two tranches,
LLR -0.42. In null bundle list 2; the toggle stays off.

Search decisions only, so the screen was fixed-node:

    python3 match.py NNUE/shims/engine_fut_improving.py cengine.py 5000 0 \\
        --nodes 1750000 --workers 0 --seed 70 \\
        --sprt --sprt-min-pairs 1500
"""

import cengine


class Engine(cengine.Engine):
    FUT_IMPROVING = 1      # the one variable (v70: 0)
