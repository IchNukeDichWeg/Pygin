"""NNUE/shims/engine_qslazy.py -- the lazy bound at the qsearch stand-pat.

SINCE v70 THIS SHIM EQUALS cengine.py: QS_LAZY_NNUE is the shipped default
(all four run-4 changes together +43.38 +/- 4.0 vs v69 over a fixed 10,000
games at 50+0.5, 21.12.2026). Kept so the run-4 commands still resolve; it
measures nothing new now.

v69 exactly (cengine defaults, QS_NNUE on), with QS_LAZY_NNUE = True. One
variable. Margin 200, the negamax default (QS_LAZY_MARGIN).

WHAT IT DOES. v69 made the net qsearch's stand-pat, so every evaluated
qsearch node pays a forward pass. When the free incremental eval (material
+ PST + tempo) is already 200 cp past beta or below alpha, the net is
skipped and that value stands pat. A lazy value only answers this window,
so it never enters the FI-03 eval cache, and the node stores no TT entry
except a capture cutoff (a true lower bound): an upper bound or a stand-pat
cutoff built on the cheap value could mislead a later probe at another
window. Negamax's lazy bound never reaches the TT either.

WHY. FI-106 did the same in negamax and measured +13.84 +/- 6.4 (v59). The
qsearch side was left out of the QS_NNUE screen on purpose (one variable).

At depth 12 over startpos and Kiwipete the node total moves 942,244 ->
664,549; bench (QS_LAZY off) stays 862,766.

    python3 match.py NNUE/shims/engine_qslazy.py cengine.py 5000 0 \\
        --workers $(($(nproc)/2)) --tc 10+0.1 --seed 69 \\
        --sprt --sprt-min-pairs 1500

TIMED instrument, 10+0.1 at cores/2 vs cengine: the change is mostly speed,
and a --nodes run would read the speed as zero. A screen ACCEPT still needs
the fixed-budget timed confirm before it ships.
"""

import cengine


class Engine(cengine.Engine):
    QS_LAZY_NNUE = True       # the one variable (v69: False)
