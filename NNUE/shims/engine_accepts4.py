"""NNUE/shims/engine_accepts4.py -- run 4's accepted screens as ONE arm.

SINCE v70 THIS SHIM EQUALS cengine.py: its three changes are the shipped default
(all four run-4 changes together +43.38 +/- 4.0 vs v69 over a fixed 10,000
games at 50+0.5, 21.12.2026). Kept so the run-4 commands still resolve; it
measures nothing new now.

v69 exactly (cengine defaults), with every run-4 screen that accepted armed
together, per the rule in docs/null_bundle.md ("several screens accept at
once"): one 50+0.5 confirm for the batch instead of one per member.

    TT_EVAL_EARLY   +14.68 +/- 6.6 at 10+0.1 (stopped early)
    QS_LAZY_NNUE     +7.47 +/- 4.5 at 10+0.1 (stopped early)
    CHECK_EXT_BUDGET 0  +15.71 +/- 6.7 at 1.75M nodes (stopped early)

Both sizes come from runs that stopped at the bound, so they are biased
upward and must not be added up.

TT_EVAL_EARLY and QS_LAZY_NNUE overlap: both save net evaluations. The
check extension is a separate search decision. The result
prices the batch, not its members. If it fails, the strongest member gets
one confirm of its own and the rest go to the null bundle.

THREAT_HIST is not in here. Its own confirm started before these screens.

    python3 match.py NNUE/shims/engine_accepts4.py cengine.py 5000 5000 \\
        --workers $(($(nproc)/2)) --tc 50+0.5 --seed 69
"""

import cengine


class Engine(cengine.Engine):
    TT_EVAL_EARLY = True      # v69: False
    QS_LAZY_NNUE = True       # v69: False
    CHECK_EXT_BUDGET = 0      # v69: 5
