"""NNUE/shims/engine_slowbase.py -- the shipped engine without the fast search copy

cengine defaults except FAST_SEARCH = False. Same nodes, about 4% slower on
x86. It is not a candidate: it is the opponent for timed tests of an arm that
changes a value compiled into the fast copy (the FIXED list in csearch.c, for
example RFP_DEPTH). Such an arm runs on the slow copy, so its opponent must
too. The arm sets FAST_SEARCH = False as well.
"""

import cengine


class Engine(cengine.Engine):
    FAST_SEARCH = False       # default: True
