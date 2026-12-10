"""NNUE/shims/engine_singext.py -- singular extensions, the modern package.

v67 exactly (cengine defaults, v15 net), with SINGULAR_EXT = True. One
variable.

WHAT IT DOES. At a node of depth >= 7 with a deep non-mate LOWER/EXACT TT
entry, every move but the TT move is searched at (depth-1)/2 against
sbeta = tt_value - 2*depth. If all fail low, the TT move gets +1 ply. If the
excluded search still beats beta at a non-PV node, the node returns
(multicut). If the TT move is not singular but its TT score is at or above
beta, it is searched one ply shallower (negative extension).

WHY. Engine survey item 4.6: 19 of 22 engines. Sirius ablation ~81 STC / ~91
LTC for the whole package. P-33 (21.07.2026) built only the +1 and was
closed on a mate-suite drop without a game screen; multicut and the negative
extension are the parts that save nodes. Nodes at depth 14 over 4 positions:
2,838,078 -> 4,025,538 (more nodes per depth is expected).

    python3 match.py NNUE/shims/engine_singext.py cengine.py 5000 0 \\
        --workers 0 --nodes 1750000 --seed 67 --sprt --sprt-min-pairs 1500

NODES instrument. The mate suite runs afterwards as a diagnostic only. A
screen ACCEPT still needs the fixed-budget timed confirm.
"""

import cengine


class Engine(cengine.Engine):
    SINGULAR_EXT = True       # the one variable (v67: False)
