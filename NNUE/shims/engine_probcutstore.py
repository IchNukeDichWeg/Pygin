"""NNUE/shims/engine_probcutstore.py -- a ProbCut cut leaves a TT entry.

v70 exactly (cengine defaults), with PROBCUT_STORE = True. One variable.

WHAT IT DOES. A ProbCut cut stores its verified LOWER bound (depth - PROBCUT_RED + 1) with the capture
as TT move. v69 returns without a store, so the next visit has no move and no
eval.

WHY. Engine survey 4.17: JustBot PR 169, +4.32 at 8+0.08.

RESULT. NULL 23.12.2026: +3.40 +/- 4.0 over 10,000 games, LLR +1.24. That is
just under the +1.30 of the cap rule (docs/null_bundle.md), so it went to null
bundle list 2 and not to the confirm. The toggle stays off.

Search decisions only, so the screen was fixed-node:

    python3 match.py NNUE/shims/engine_probcutstore.py cengine.py 5000 0 \\
        --nodes 1750000 --workers 0 --seed 70 \\
        --sprt --sprt-min-pairs 1500
"""

import cengine


class Engine(cengine.Engine):
    PROBCUT_STORE = True      # the one variable (v70: False)
