"""NNUE/shims/engine_qsnnue.py -- the net as qsearch's stand-pat, v68 core.

SINCE v69 THIS SHIM EQUALS cengine.py: QS_NNUE is the shipped default
(+78.05 +/- 7.7 vs v68 over a fixed 3,200 games at 50+0.5, 17.12.2026). Kept
so the run-3 commands still resolve; it measures nothing new now.

The shipped engine (cengine defaults: v15 net, SINGULAR_EXT, CONT_HIST,
LMR_CHIST, IMPROVING), with QS_NNUE = True. One variable. Built on v67; it
subclasses cengine, so it follows the shipped engine.

WHAT IT DOES. Since FI-15 the net has been negamax's static eval only;
qsearch stood pat on the hand-written eval, so the leaves were scored by a
different function than the pruning above them. Armed, qsearch's child sites
record the lazy accumulator delta and the stand-pat comes from nn_eval. The
FI-03 eval cache then holds one scale at every depth. The FI-106 lazy bound
is not used in qsearch yet; that is a later, separate toggle.

Measured on the v67 core: the tree moves a lot, bench 593,598 -> 856,170 nodes (+44%) at about the
same bench NPS; startpos d10/d12 54,954 / 310,489 -> 214,512 / 517,346.
Fixed-depth nodes are not Elo, so games decide.

    python3 match.py NNUE/shims/engine_qsnnue.py cengine.py 5000 0 \\
        --workers $(($(sysctl -n hw.ncpu)/2)) --tc 10+0.1 --seed 67 \\
        --sprt --sprt-min-pairs 1500

TIMED instrument, 10+0.1 on the Mac at cores/2 vs cengine, seed 67: the
same instrument as the CONT_HIST and PAWN_HIST screens. A forward pass per
evaluated qsearch node is the NPS risk, and a --nodes run would hide it. A
screen ACCEPT still needs the fixed-budget confirm.
"""

import cengine


class Engine(cengine.Engine):
    QS_NNUE = True            # the one variable (shipped: True since v69)
