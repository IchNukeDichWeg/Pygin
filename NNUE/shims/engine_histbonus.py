"""NNUE/shims/engine_histbonus.py -- HIST_BONUS screen arm.

SINCE v72 THIS SHIM EQUALS cengine.py: HIST_BONUS is the shipped default.
Kept so the old commands still resolve; it measures nothing new now.

cengine defaults of that time, with HIST_BONUS = True. One variable.

WHAT. The bonus of a quiet cutoff is min(170 * depth, 1500) instead of depth^2,
for the main history, the continuation rows and the pawn history, bonus and
malus alike.

    depth          1    3     6     9+
    depth^2        1    9    36    81+
    HIST_BONUS   170  510  1020  1500

Three things move with the bonus, so that the screen tests the bonus and not a
side effect of its size:

    LMR_CHIST      divides the history sum by HIST_BONUS_CHIST_DIV (4096)
                   instead of 256
    TT_CUT_BONUS   credits the new bonus (off in v70, on in v71)
    PRIOR_CM, QUIET_MALUS_ALL   the same (both off)

THREAT_HIST needs no change: its planes are written with the caller's bonus.
Capture history keeps depth^2.

The divisor 4096 was picked by a count, not by games. Share of reduced quiets
that the LMR history term moves, over the bench positions at depth 13:

                   depth^2, 256    4096    6144
    v70 defaults          21.4%   23.5%   12.0%
    v71 toggles            7.7%    9.0%    3.7%

4096 keeps the term about as active as it is today. 6144, the audit's value,
halves it, and LMR_CHIST is a confirmed default. The mix still shifts: mean R
is 0.08 to 0.10 higher at 4096. On the v71 toggles the quiets reduced one ply
more go from 0.4% to 3.9%, and those reduced less go from 7.3% to 5.0%. So a
NULL or a reject can still come partly from the changed LMR term.
HIST_BONUS_CHIST_DIV is a cengine.py class attribute (range 256..32768), so an
arm can try another divisor without a rebuild.

WHY. v70 audit I-08. The update is h += bonus - h * |bonus| / 16384. With
depth^2 the decay term is zero for most updates (19.0% non-zero in the audit's
count), so the tables are close to a plain sum and barely forget. Five engines
read give 113 to 714 at depth 3, against 9 here. Weiss gained +23.19 +/- 10.49
at 8+0.08 and +14.72 +/- 8.05 at 40+0.4 when it left depth^2.

Counter-evidence from the audit: with the LMR history term cut out of both
arms the move ordering is about the same (-6.9% nodes against -6.1%), so most
of the node change comes from LMR. Two constants move together (bonus and
divisor), so a NULL does not clear every pairing.

Tree size over the bench positions at depth 11: 683,814 -> 692,140 nodes. On
top of the v71 toggles (TT_CUT_BONUS, KILLER_CLEAR, LMP_DEEP): 726,943 ->
552,642, and 1,836,192 -> 1,723,043 at depth 13.

Search decisions only, so the screen is fixed-node:

    python3 match.py NNUE/shims/engine_histbonus.py cengine.py 5000 0 --nodes 1750000 --workers 0 --seed 70 --sprt --sprt-min-pairs 1500

BASE. Since v71 cengine.py has TT_CUT_BONUS, KILLER_CLEAR and LMP_FORMULA on,
so that command is the screen that decides, scaled TT credit included. The
node counts above are from the v70 net and the older toggles.

A screen ACCEPT is confirmed timed on the fixed 50+0.5 budget.
"""

import cengine


class Engine(cengine.Engine):
    HIST_BONUS = True      # the one variable (default: False)
