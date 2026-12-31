"""NNUE/shims/engine_freshthread.py -- v72 as it played over UCI

v72 exactly (cengine defaults), but every search runs on a new thread.

UNMEASURED. This arm is not a candidate. It gives the cost of a bug.

WHAT IT DOES. The C core keeps the correction history from move to move, per
thread. Until 31.12.2026 cuci.py started a new thread for every `go`, so over
UCI each move of v72 began with an empty one. match.py calls the engine on one
thread, so no match or rating game showed it. This arm brings the bug back
inside match.py: its Elo against cengine.py is what UCI users of v72 lost.

    python3 match.py NNUE/shims/engine_freshthread.py cengine.py 5000 30000 --tc 10+0.1 --workers $(($(nproc)/2)) --seed 72 --sprt --sprt-min-pairs 1500
"""

import threading

import cengine


class Engine(cengine.Engine):
    def _search(self, *args, **kw):
        res = []
        th = threading.Thread(
            target=lambda: res.append(super(Engine, self)._search(*args, **kw)))
        th.start()
        th.join()
        return res[0]      # an error inside prints its own traceback first
