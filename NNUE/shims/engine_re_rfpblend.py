"""NNUE/shims/engine_re_rfpblend.py -- second test of RFP_BLEND: a softer score from reverse futility

v72.1 exactly (cengine defaults) except the settings below.

UNMEASURED on v72.1.

WHAT IT DOES. When reverse futility prunes, the node returns (eval + beta) / 2
instead of the eval.

WHY AGAIN. The first test read -2.50 +/- 4.2 over 10,000 games on v67, without
correction history. CORR_FULL (on since v72) learns from the returned scores,
so an eval that is corrected too far can feed the parent's correction.
docs/engine_survey_corr.md planned this test for the case that the correction
history passes. That loop is an inference, nobody measured it.

Changes a value of the FIXED list in csearch.c, so this arm runs on the slow
search copy and its opponent is engine_slowbase.py, which does the same.

    python3 match.py NNUE/shims/engine_re_rfpblend.py NNUE/shims/engine_slowbase.py 5000 45000 --tc 10+0.1 --workers $(($(nproc)/2)) --seed 72 --sprt --sprt-min-pairs 1500
"""

import cengine


class Engine(cengine.Engine):
    RFP_BLEND = True          # default: False
    FAST_SEARCH = False       # default: True; off on both sides
