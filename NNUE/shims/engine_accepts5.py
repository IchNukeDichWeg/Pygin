"""NNUE/shims/engine_accepts5.py -- the accepted run-5 changes together.

SINCE v71 THIS SHIM EQUALS cengine.py: both changes are the shipped default.
Kept so the old commands still resolve; it measures nothing new now.

v70 exactly (cengine defaults of that time), with TT_CUT_BONUS and every run-5 screen that
accepts or that the cap rule promotes. The rule is in docs/null_bundle.md:
several accepts in one batch share one 50+0.5 confirm.

RESULT. CONFIRMED 23.12.2026 with the pawn-pair net added: +4.45 +/- 3.9 vs
v70 over a fixed 10,000 games at 50+0.5. The arm without the net, which is
this file, was not measured alone.

TT_CUT_BONUS accepted in run 4 (pooled +5.56 +/- 3.7 over 12,211 games at
1.75M nodes, vs v69) and is the first member. KILLER_CLEAR crossed no bound but
the cap rule promoted it (+3.93 +/- 4.0 over 10,000 games, LLR +1.56). The
run-5 confirm also loads the pawn-pair net, which is not in the repo yet. This
shim is the arm without it.

    python3 match.py NNUE/shims/engine_accepts5.py cengine.py 5000 5000 \\
        --workers $(($(nproc)/2)) --tc 50+0.5 --seed 70
"""

import cengine


class Engine(cengine.Engine):
    TT_CUT_BONUS = True       # v70: False
    KILLER_CLEAR = True       # v70: False
