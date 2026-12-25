"""NNUE/shims/engine_histbonus.py -- HIST_BONUS screen arm.

cengine defaults, with HIST_BONUS = True. One variable.

WHAT. The bonus of a quiet cutoff is min(170 * depth, 1500) instead of depth^2,
for the main history, the continuation rows and the pawn history, bonus and
malus alike.

    depth          1    3     6     9+
    depth^2        1    9    36    81+
    HIST_BONUS   170  510  1020  1500

Three things move with the bonus so that they keep their weight against it:

    LMR_CHIST      divides the history sum by 6144 instead of 256
    TT_CUT_BONUS   credits the new bonus (off in v70, on in v71)
    PRIOR_CM, QUIET_MALUS_ALL   the same (both off)

THREAT_HIST needs no change: its planes are written with the caller's bonus.
Capture history keeps depth^2.

WHY. v70 audit I-08. The update is h += bonus - h * |bonus| / 16384. With
depth^2 the decay term is zero for most updates (19.0% non-zero in the audit's
count), so the tables are close to a plain sum and barely forget. Five engines
read give 113 to 714 at depth 3, against 9 here. Weiss gained +23.19 +/- 10.49
at 8+0.08 and +14.72 +/- 8.05 at 40+0.4 when it left depth^2.

Counter-evidence from the audit: with the LMR history term cut out of both
arms the move ordering is about the same (-6.9% nodes against -6.1%), so most
of the node change comes from LMR. Two constants move together (bonus and
divisor), so a NULL does not clear every pairing; 4096 is the next divisor to
try.

Tree size over the bench positions at depth 11: 683,814 -> 609,438 nodes. On
top of the v71 toggles (TT_CUT_BONUS, KILLER_CLEAR, LMP_DEEP): 726,943 ->
597,144, and 1,836,192 -> 1,617,347 at depth 13.

Search decisions only, so the screen is fixed-node:

    python3 match.py NNUE/shims/engine_histbonus.py cengine.py 5000 0 \\
        --nodes 1750000 --workers 0 --seed 70 \\
        --sprt --sprt-min-pairs 1500

A screen ACCEPT is confirmed timed on the fixed 50+0.5 budget.
"""

import cengine


class Engine(cengine.Engine):
    HIST_BONUS = True      # the one variable (default: False)
