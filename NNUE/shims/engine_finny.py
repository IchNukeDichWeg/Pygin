"""NNUE/shims/engine_finny.py -- accumulator refresh cache (Finny table).

v69 exactly (cengine defaults), with NNUE_FINNY = True. One variable.

WHAT IT DOES. A king move that changes a perspective's king bucket or mirror
used to rebuild that perspective's accumulator from the bias plus every
piece. Armed, each thread keeps one cached accumulator per [perspective]
[bucket][mirror] with the piece sets it was built from, and a refresh only
applies the pieces that changed since that view was last used (about 6
column updates instead of ~30 on the selftest positions).

WHY. Engine survey net idea N4: Ethereal +8.60 STC, Seer +10.67 / +5.79.

NODE-IDENTICAL (bit-exact accumulators; selftest 5i3b), so this is a pure
speed change and only a clock can price it:

    python3 match.py NNUE/shims/engine_finny.py cengine.py 5000 0 \\
        --workers $(($(nproc)/2)) --tc 10+0.1 --seed 69 \\
        --sprt --sprt-min-pairs 1500

TIMED instrument; a --nodes run would read exactly zero. A screen ACCEPT
still needs the fixed-budget timed confirm before it ships.
"""

import cengine


class Engine(cengine.Engine):
    NNUE_FINNY = True         # the one variable (v69: False)
