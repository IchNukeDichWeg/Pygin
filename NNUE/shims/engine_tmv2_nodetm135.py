"""NNUE/shims/engine_tmv2_nodetm135.py -- ClockV2 plus node-fraction TM, 1.35.

engine_tmv2.py exactly, with NODE_TM = True and NODE_TM_SCALE = 1.35. One
variable on top of ClockV2. Second stage: run it only after ClockV2 itself is
decided, and against engine_tmv2.py, not against cengine.py.

WHAT IT DOES. After each finished iteration from depth 7 on, the soft stop
fraction is multiplied by (1.5 - f) * 1.35 and capped at 0.90 of the budget,
where f is the share of this move's root nodes that went to the best move. A
clear best move stops sooner, a contested one runs longer. The budget and the
hard limit do not move.

EVIDENCE. On the old clock rule, 10,000 games each at 10+0.1 against v67:
scale 1.08 read -0.17 +/- 4.6 and scale 1.35 read +3.58 +/- 4.6 (NULL, but
the better of the two). With the mean f of about 0.57 the factor at 1.35 is
about 1.26, so most of that reading is more time per move and not
better-placed time. 20 of 22 strong engines ship this form (docs/
engine_survey.md, item 4.3). In the two fresh logs 18.4% of all moves at
50+0.5 and 21.0% at 10+0.1 end on the hard limit. This arm sends more moves
there. In a 30-game match against engine_tmv2.py at 1+0.01, on a laptop under
heavy load from other jobs, 40.7% of its 864 moves used at least 98% of the
budget, against 31.6% of 896 for engine_tmv2.py (moves with a budget of 30 ms
or more).

RISK. The arm uses more of every budget, on top of a rule that already hands
out 10% more. The soft stop is capped at 0.90 of the budget and the C
deadline is the budget. So if no move runs past its deadline, the low clock
is bounded by the case where every move uses its whole budget: 0.79 s at
50+0.5 and 0.19 s at 10+0.1 (computed from the rule, see engine_tmv2.py).
The likely case in the allocation model, every share of a budget x1.26,
reads 0.89 s and 0.19 s, with 43 of 6,000 sides under 0.3 s at 10+0.1
(ClockV2 alone: 2.32 s and 0.30 s, none under 0.3 s).

Moves do run past the deadline on a loaded machine, and the model caps every
move at its budget. In the 30-game match above this arm ran up to 87 ms past
its deadline, and 31 of all its 1,366 moves were more than 10 ms late
(engine_tmv2.py in the same match: 67 ms, 21 of 1,369). 87 ms is large
against a 0.19 s clock. On a rented box the largest overshoot in 549,686
logged moves is 3 ms. Check: zero losses on time in the match log.

STATUS. PENDING: screen not run. The command is one line:

    python3 match.py NNUE/shims/engine_tmv2_nodetm135.py NNUE/shims/engine_tmv2.py 5000 0 --tc 10+0.1 --workers $(($(nproc)/2)) --seed 70 --sprt --sprt-min-pairs 1500
"""

import importlib.util
import os

import cengine

# The sibling shim is loaded by path: battle_worker.py imports an engine file
# under one fixed module name and does not put this folder on sys.path.
_p = os.path.join(os.path.dirname(os.path.abspath(__file__)), "engine_tmv2.py")
_s = importlib.util.spec_from_file_location("engine_tmv2", _p)
_m = importlib.util.module_from_spec(_s)
_s.loader.exec_module(_m)


class Engine(_m.ClockV2, cengine.Engine):
    NODE_TM = True            # v70: False
    NODE_TM_SCALE = 1.35      # the common form (engine_nodetm.py: 1.08)
